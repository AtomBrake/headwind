"""Workouts and training plans: what the athlete plans to do, beside what they did (the Training page, routes/training.py).

A workout is a named list of steps for one sport on one day (PlannedWorkout), its steps kept as JSON in the one shape clean_steps() lets through,
whoever wrote it: the form on the page or an AI. A plan (TrainingPlan) is a set of them that works towards goals the athlete wrote in their own
words. The AI writes one as a draft, which is on no calendar until the athlete says to use it.

Targets are shares of a threshold (services/training_load.THRESHOLDS), never watts or a pace, so a plan stays right when the FTP goes up;
describe() turns them into the athlete's own figures for the day.

What was done is found when it's read, not kept (status): an activity of the same family on the same day, the nearest in time. So an
activity that arrives late, or is deleted, is right the next time anyone looks.

suggestions() are rules, not the AI: today's hard session made easier after a bad night, with much fatigue or after hard training in any
sport that the plan didn't have, an important one that was missed moved to a day with room, and the sessions of the next week a little longer for an athlete who does them all. After a week with no
training, the AI can write the rest of the plan again (_rebuild). Each says why, changes nothing until the athlete accepts it, and can be undone
(PlannedWorkout.was, TrainingPlan.was). services/training_auto.py accepts them for an athlete who asked for that."""
import json
import logging
import re
from datetime import date, timedelta

from services import event_route, exercises, features, jobs, plan_progress, sports, training_load, tz, units
from services.dates import day_month_year

log = logging.getLogger(__name__)

JOB = 'training_plan'
KINDS = {'warmup': 'Warm-up', 'work': 'Work', 'recovery': 'Recovery', 'cooldown': 'Cool-down'}
METRICS = {'power': 'ftp', 'hr': 'lthr', 'pace': 'run_pace'}
MAX_STEPS, MAX_REPEAT, MAX_STEP_S, MAX_STEP_M = 40, 50, 8 * 3600, 300_000
REST_S = 90                      # between sets, when the step does not say
MAX_WORKOUTS = 60                # from one answer of the AI
BLOCK_WEEKS = 4                  # how far ahead sessions are written in full: a plan's later weeks are an outline until they're near
MAX_WEEKS, MAX_GOAL_TEXT = 52, 2000
DONE_SHARE = 0.8                 # this much of the planned time (or distance) is done; less is partly done
_USUAL_SHARE = {'warmup': 0.60, 'work': 0.85, 'recovery': 0.55, 'cooldown': 0.50}     # of threshold, for a step with no target
_RIDE_MPS = 7.5                  # to put a time on a ride's step that has only a distance
HARD_SHARE, HARD_S = 0.88, 300   # a hard session has this long at this share of threshold or over
LOW_READINESS, POOR_READINESS, TIRED_SHARE = 40, 60, -0.35
BREAK_DAYS, BREAK_MISSED = 7, 2   # days with no training, and planned workouts not done in them, after which the plan is written again
BACK_DAYS = 3                    # a break is over with the first activity after it; how long that is news
EASY_DAYS = 3                    # nothing hard this soon in a plan written again after a break
MORE_SHARE = 0.10                # what a session gets longer by, for an athlete who adapts well
MORE_EVERY = 14                  # days between two of those, and the days that show it
MORE_MOST, MORE_LEAST = 1.15, 0.85   # the next 7 days against a usual week of the last two: never over; under is an easy week, left alone
MORE_FORM = -0.20                # form as a share of fitness: more tired than this isn't adapting well
HARD_LOAD, HARD_RATE = 40, 72     # an activity was hard with this load, at this load an hour or more (0.85 of threshold)
BIG_LOAD, BIG_SHARE = 100, 2.5   # and a day was, at any intensity, with this load and this many usual days of it
NAMED_SHARE = 0.10               # a sport of such a day is named with this share of the load of its biggest sport
AS_PLANNED = 1.25                # a planned workout that took no more than this share of its load is no surprise to the plan
GOAL_KINDS = ('event', 'weight', 'strength', 'fitness', 'habit')


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS TrainingPlan (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        riderId   INTEGER NOT NULL REFERENCES Rider(id),
        name      TEXT NOT NULL,
        goalText  TEXT NOT NULL,             -- the athlete's own words
        options   TEXT NOT NULL,             -- JSON {sports, days (0 Monday), hours, weeks, event (event_route.clean, or not there)}
        goals     TEXT NOT NULL,             -- JSON [{kind, text, date, target_kg, and the figures of plan_progress.clean}]
        weeks     TEXT NOT NULL,             -- JSON [{start, focus, hours}]: the outline
        state     TEXT NOT NULL,             -- draft | active | ended
        startDate TEXT NOT NULL,
        endDate   TEXT NOT NULL,
        was       TEXT,                      -- JSON: what the AI's new version after a break replaced (_rebuild)
        createdAt TEXT NOT NULL DEFAULT (datetime('now'))
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS PlannedWorkout (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        riderId    INTEGER NOT NULL REFERENCES Rider(id),
        planId     INTEGER REFERENCES TrainingPlan(id),     -- NULL: made by hand
        day        TEXT NOT NULL,
        sport      TEXT NOT NULL,
        title      TEXT NOT NULL,
        why        TEXT,                                    -- what it's for
        steps      TEXT NOT NULL,                           -- JSON (clean_steps)
        important  INTEGER NOT NULL DEFAULT 0,
        skipped    INTEGER NOT NULL DEFAULT 0,
        was        TEXT,                                    -- JSON {day, title, steps, important} before an accepted suggestion, and its {action, to, at, auto}
        changed    TEXT,                                    -- and why it changed
        keep       INTEGER NOT NULL DEFAULT 0,              -- 1: the athlete undid an automatic change, so no more suggestions
        activityId TEXT,                                    -- the activity recorded as this workout (link), NULL: found by day and sport
        routineId  INTEGER,                                 -- from the workout builder (services/workout_builder.py)
        feel       TEXT                                     -- how it was, in the words of the athlete: easy | right | hard
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_plannedworkout_day ON PlannedWorkout(riderId, day)')


# ── The shape of a workout ──────────────────────────────────────────────────

def _number(v, name, lo, hi, whole=True):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ValueError(f'{name} must be a number from {lo:,} to {hi:,}.')
    return int(round(v)) if whole else round(float(v), 2)


def _clean_target(t):
    if not isinstance(t, dict):
        raise ValueError('A target must have a metric, a low value and a high value.')
    metric = t.get('metric')
    if metric == 'effort':
        lo, hi = (_number(t.get(k), 'An effort', 1, 10) for k in ('low', 'high'))
    elif metric in METRICS:
        lo, hi = (_number(t.get(k), 'A target', 20, 250) for k in ('low', 'high'))
    else:
        raise ValueError('The metric of a target must be power, hr, pace or effort.')
    return {'metric': metric, 'low': min(lo, hi), 'high': max(lo, hi)}


def _clean_step(s):
    if not isinstance(s, dict):
        raise ValueError('Each step must be an object.')
    kind = s.get('kind')
    if kind not in KINDS:
        raise ValueError(f"The kind of a step must be one of {', '.join(KINDS)}.")
    out = {'kind': kind}
    if s.get('name'):
        out['name'] = ' '.join(str(s['name']).split())[:80]
        if known := exercises.find(out['name']):
            out['exercise'] = known.id
    lengths = [k for k in ('secs', 'metres', 'reps') if s.get(k) is not None]
    if len(lengths) != 1:
        raise ValueError('Each step must have one of these: a time, a distance or repetitions.')
    if lengths[0] == 'secs':
        out['secs'] = _number(s['secs'], 'The time of a step in seconds', 5, MAX_STEP_S)
    elif lengths[0] == 'metres':
        out['metres'] = _number(s['metres'], 'The distance of a step in metres', 10, MAX_STEP_M)
    else:
        out['reps'] = _number(s['reps'], 'Repetitions', 1, 200)
        out['sets'] = _number(s.get('sets') or 1, 'Sets', 1, 20)
        if s.get('kg') is not None:
            out['kg'] = _number(s['kg'], 'A weight in kg', 0, 500, whole=False)
        if s.get('rest') is not None:
            out['rest'] = _number(s['rest'], 'A rest in seconds', 0, 900)
    if s.get('target') is not None:
        out['target'] = _clean_target(s['target'])
    return out


def clean_steps(steps):
    """The steps as they're kept: [step or {'repeat': n, 'steps': [step, ...]}, ...]. A step is {kind (KINDS), one of secs, metres or reps,
    and optionally name, target, and for reps sets, kg and rest}; a target is {metric, low, high}, in % of the threshold (1 to 10 for
    'effort'). Anything else is refused with ValueError, in words for the page (and for the AI to put right)."""
    if not isinstance(steps, list) or not steps:
        raise ValueError('A workout must have one step or more.')
    out, count = [], 0
    for s in steps:
        if isinstance(s, dict) and 'repeat' in s:
            inner = s.get('steps')
            if not isinstance(inner, list) or not inner:
                raise ValueError('A repeat must have one step or more.')
            if any(isinstance(x, dict) and 'repeat' in x for x in inner):
                raise ValueError('A repeat cannot contain a different repeat.')
            out.append({'repeat': _number(s['repeat'], 'A repeat', 1, MAX_REPEAT), 'steps': [_clean_step(x) for x in inner]})
            count += len(inner)
        else:
            out.append(_clean_step(s))
            count += 1
    if count > MAX_STEPS:
        raise ValueError(f'A workout has a maximum of {MAX_STEPS} steps.')
    if estimate(out, None)['secs'] > 24 * 3600:
        raise ValueError('A workout must be shorter than 24 hours.')
    return out


def clean_workout(w):
    """{day, sport, title, why, important, steps} checked, from the form or the AI. ValueError in words."""
    if not isinstance(w, dict):
        raise ValueError('Each workout must be an object.')
    try:
        day = date.fromisoformat(str(w.get('day'))).isoformat()
    except ValueError:
        raise ValueError(f"The date of a workout must be YYYY-MM-DD: {str(w.get('day'))[:20]!r}.") from None
    if w.get('sport') not in sports.SPORTS:
        raise ValueError(f"Headwind does not know the sport {str(w.get('sport'))[:30]!r}.")
    title = ' '.join(str(w.get('title') or '').split())[:80]
    if not title:
        raise ValueError('A workout must have a name.')
    return {'day': day, 'sport': w['sport'], 'title': title, 'why': ' '.join(str(w.get('why') or '').split())[:300] or None,
            'important': 1 if w.get('important') else 0, 'steps': clean_steps(w.get('steps'))}


def flat(steps):
    """The steps in the order done, with the repeats written out."""
    for s in steps:
        if 'repeat' in s:
            for _ in range(s['repeat']):
                yield from s['steps']
        else:
            yield s


def _share(step):
    t = step.get('target')
    if not t:
        return _USUAL_SHARE[step['kind']]
    mid = (t['low'] + t['high']) / 2
    return 0.45 + mid * 0.06 if t['metric'] == 'effort' else mid / 100


def _step_secs(step, run_mps):
    if 'secs' in step:
        return step['secs']
    if 'reps' in step:
        known = exercises.BY_ID.get(step.get('exercise'))
        return step['sets'] * (step['reps'] * (8 if known and known.each_side else 4) + step.get('rest', REST_S))
    return step['metres'] / ((run_mps or 3.0) * _share(step) if run_mps is not False else _RIDE_MPS)


def estimate(steps, sport, th=None, day=None):
    """{secs, metres, load, hard}: how long the workout takes, its distance when every step has one, its load on training_load's scale, and
    whether it's a hard one."""
    run = False if sport and sports.is_ride(sport) else th.on('run_pace', day)[0] if th else None
    secs = metres = load = hard = 0
    for s in flat(steps):
        t = _step_secs(s, run)
        secs, metres = secs + t, metres + s.get('metres', 0)
        load += t / 3600 * _share(s) ** 2 * 100
        hard += t if s['kind'] == 'work' and _share(s) >= HARD_SHARE else 0
    return {'secs': round(secs), 'metres': metres if metres and all('metres' in s for s in flat(steps)) else None, 'load': round(load), 'hard': hard >= HARD_S}


def _span(a, b, unit=''):
    return (f'{a}' if a == b else f'{a}–{b}') + unit


def target_range(target, th, day):
    """(low, high) of a target in W, bpm or m/s on a day, or None when the athlete has no such threshold (or it's an effort)."""
    limit = th.on(METRICS[target['metric']], day)[0] if th and target['metric'] in METRICS else None
    return (limit * target['low'] / 100, limit * target['high'] / 100) if limit else None


def target_text(target, th, day):
    if target['metric'] == 'effort':
        return 'effort ' + _span(target['low'], target['high'], ' of 10')
    r = target_range(target, th, day)
    if not r:
        name = {'power': 'FTP', 'hr': 'threshold heart rate', 'pace': 'threshold pace'}[target['metric']]
        return _span(target['low'], target['high'], f'% of {name}')
    if target['metric'] == 'pace':
        return units.fmt_rate(r[0], 'pace') if r[0] == r[1] else f"{units.fmt_rate(r[0], 'pace')} to {units.fmt_rate(r[1], 'pace')}"
    return _span(round(r[0]), round(r[1]), ' W' if target['metric'] == 'power' else ' bpm')


def _length_text(s):
    if 'secs' in s:
        m, sec = divmod(s['secs'], 60)
        h, mm = divmod(m, 60)
        return f'{h} h {mm:02d} min' if h else f'{m} min {sec} s' if m and sec else f'{m} min' if m else f'{sec} s'
    if 'metres' in s:
        return units.fmt_dist(s['metres']) if s['metres'] >= 1000 else f"{s['metres']} m"
    weight = f" at {s['kg']:g} kg" if s.get('kg') else ''
    if s['sets'] == 1:
        return f"{s['reps']} repetition{'' if s['reps'] == 1 else 's'}{weight}"
    return f"{s['sets']} × {s['reps']}{weight}"


def describe(steps, th=None, day=None):
    """[{kind, label, text, repeat}] for the page: one for each step, a repeat as its own line followed by its steps with inside=True."""
    def line(s, inside):
        text = _length_text(s) + (f", {target_text(s['target'], th, day)}" if s.get('target') else '')
        if s.get('rest'):
            text += f", rest {s['rest']} s"
        return {'kind': s['kind'], 'label': s.get('name') or KINDS[s['kind']], 'text': text, 'inside': inside}
    out = []
    for s in steps:
        if 'repeat' in s:
            out.append({'kind': 'repeat', 'label': f"{s['repeat']} times", 'text': '', 'inside': False})
            out += [line(x, True) for x in s['steps']]
        else:
            out.append(line(s, False))
    return out


# ── Reading ─────────────────────────────────────────────────────────────────

def _load(row, th):
    w = dict(row)
    w['steps'] = json.loads(w['steps'])
    w['was'] = json.loads(w['was']) if w['was'] else None
    w.update(estimate(w['steps'], w['sport'], th, w['day']), icon=sports.icon(w['sport']), sport_label=sports.label(w['sport']))
    return w


def workouts(db, rider_id, since, until, th=None, plan_id=None):
    """The planned workouts between two dates (inclusive), in order, each with its estimate and its status. Those of a draft, or of a plan that
    ended, only when that plan is asked for."""
    where, args = ('w.planId = ?', [plan_id]) if plan_id else ("(w.planId IS NULL OR p.state = 'active')", [])
    rows = [_load(r, th) for r in db.execute(f'''SELECT w.* FROM PlannedWorkout w LEFT JOIN TrainingPlan p ON p.id = w.planId
                                                 WHERE w.riderId = ? AND w.day BETWEEN ? AND ? AND {where} ORDER BY w.day, w.important DESC, w.id''',
                                             [rider_id, since, until, *args])]
    _match(db, rider_id, rows, since, until)
    return rows


def _match(db, rider_id, rows, since, until):
    """status ('done', 'partly', 'missed', 'skipped', 'today' or 'planned') and activity ({id, name, secs}) on each: the activities of its day
    and family, each for one workout only, the closest pairs first."""
    done = {}
    for a in db.execute('SELECT id, name, sportType, date(startDateLocal) AS day, COALESCE(NULLIF(movingTime, 0), elapsedTime, 0) AS secs, distance '
                        'FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ?', [rider_id, since, until]):
        done.setdefault((a['day'], sports.family(a['sportType'])), []).append(dict(a))
    pairs = []
    for w in rows:
        w['activity'] = None
        for a in done.get((w['day'], sports.family(w['sport'])), []) if not w['skipped'] else []:
            pairs.append((a['sportType'] != w['sport'], abs(a['secs'] - w['secs']), w['id'], w, a))
    # A recording that was started as a workout is that workout, whatever its sport or its day.
    linked = _linked(db, rider_id)
    used = {a['id'] for a in linked.values()}
    for w in rows:
        w['activity'] = linked.get(w['id']) if not w['skipped'] else None
    for _, _, _, w, a in sorted(pairs, key=lambda p: p[:3]):
        if w['activity'] is None and a['id'] not in used:
            w['activity'] = a
            used.add(a['id'])
    today = tz.today().isoformat()
    for w in rows:
        a = w['activity']
        if a:
            share = (a['distance'] or 0) / w['metres'] if w['metres'] else a['secs'] / w['secs'] if w['secs'] else 1
            w['status'] = 'done' if share >= DONE_SHARE else 'partly'
        else:
            w['status'] = 'skipped' if w['skipped'] else 'missed' if w['day'] < today else 'today' if w['day'] == today else 'planned'


def link(db, rider_id, wid, activity_id):
    """Say that an activity was recorded as this workout (the phone and the Watch send its id with the upload). A second recording of one workout
    changes nothing: the first stays. Does not commit."""
    if wid not in _linked(db, rider_id):
        db.execute('UPDATE PlannedWorkout SET activityId=?, skipped=0 WHERE id=? AND riderId=?', [activity_id, wid, rider_id])


def _linked(db, rider_id):
    """{workout id: its activity} for the workouts with a link. The link of an activity that was merged with a duplicate goes to the copy that is
    kept. While an activity is deleted, its workout has no link here, and is matched by day and sport; the link works again if it is restored."""
    return {r['wid']: {k: r[k] for k in ('id', 'name', 'sportType', 'day', 'secs', 'distance')} for r in db.execute(
        '''SELECT w.id AS wid, a.id, a.name, a.sportType, date(a.startDateLocal) AS day, COALESCE(NULLIF(a.movingTime, 0), a.elapsedTime, 0) AS secs,
                  a.distance FROM PlannedWorkout w LEFT JOIN ActivityDuplicate d ON d.id = w.activityId
           JOIN Activity a ON a.id IN (w.activityId, d.primaryId) AND a.riderId = w.riderId
           WHERE w.riderId = ? AND w.activityId IS NOT NULL ORDER BY a.id = w.activityId''', [rider_id])}


def get(db, rider_id, wid):
    return db.execute('SELECT * FROM PlannedWorkout WHERE id=? AND riderId=?', [wid, rider_id]).fetchone()


def add(db, rider_id, w, plan_id=None):
    """Keep a workout clean_workout let through. Does not commit."""
    return db.execute('INSERT INTO PlannedWorkout (riderId, planId, day, sport, title, why, steps, important) VALUES (?,?,?,?,?,?,?,?)',
                      [rider_id, plan_id, w['day'], w['sport'], w['title'], w['why'], json.dumps(w['steps']), w['important']]).lastrowid


def edit(db, rider_id, wid, w):
    """Does not commit."""
    db.execute('UPDATE PlannedWorkout SET day=?, sport=?, title=?, why=?, steps=?, important=?, was=NULL, changed=NULL, keep=MAX(keep, routineId IS NOT NULL) WHERE id=? AND riderId=?',
               [w['day'], w['sport'], w['title'], w['why'], json.dumps(w['steps']), w['important'], wid, rider_id])


def move(db, rider_id, wid, day):
    """To a different day, by the athlete. ValueError for one that's no date. Does not commit."""
    try:
        day = date.fromisoformat(str(day)).isoformat()
    except ValueError:
        raise ValueError('The date is not correct.') from None
    db.execute('UPDATE PlannedWorkout SET day=?, keep=MAX(keep, routineId IS NOT NULL) WHERE id=? AND riderId=?', [day, wid, rider_id])


def plans(db, rider_id, state=None):
    out = []
    for r in db.execute(f"SELECT * FROM TrainingPlan WHERE riderId=? {'AND state=?' if state else ''} ORDER BY id DESC", [rider_id] + ([state] if state else [])):
        p = dict(r)
        for k in ('options', 'goals', 'weeks'):
            p[k] = json.loads(p[k])
        p['was'] = json.loads(p['was']) if p['was'] else None
        out.append(p)
    return out


def plan(db, rider_id, pid):
    return next((p for p in plans(db, rider_id) if p['id'] == pid), None)


def _fit_routine(db, rider_id):
    """The workouts of the workout builder go around the hard days of the plan. Does not commit."""
    from services import workout_builder
    workout_builder.refresh(db, rider_id)


def use(db, rider_id, pid):
    """Start a draft: it goes on the calendar, and a plan already there ends (one at a time, or their loads would add up). Does not commit."""
    db.execute("UPDATE TrainingPlan SET state='ended' WHERE riderId=? AND state='active'", [rider_id])
    db.execute("UPDATE TrainingPlan SET state='active' WHERE id=? AND riderId=? AND state='draft'", [pid, rider_id])
    _fit_routine(db, rider_id)


def set_figures(db, rider_id, pid, n, figures):
    """Change the figures of the plan's goal number n (plan_progress.clean). Does not commit."""
    p = plan(db, rider_id, pid)
    goals, options = p['goals'], p['options']
    goals[n].update(figures)
    if goals[n].get('event') and options.get('event'):      # the AI gets these with the next weeks
        options['event'].update({k: figures[k] for k in ('sport', 'distance_km', 'climb_m', 'target_minutes')})
    db.execute('UPDATE TrainingPlan SET goals=?, options=? WHERE id=? AND riderId=?', [json.dumps(goals), json.dumps(options), pid, rider_id])


def end(db, rider_id, pid):
    """Stop an active plan: it leaves the calendar, and is kept. Does not commit."""
    db.execute("UPDATE TrainingPlan SET state='ended' WHERE id=? AND riderId=? AND state='active'", [pid, rider_id])
    _fit_routine(db, rider_id)


def delete(db, rider_id, pid):
    """Does not commit."""
    db.execute('DELETE FROM PlannedWorkout WHERE planId=? AND riderId=?', [pid, rider_id])
    db.execute('DELETE FROM TrainingPlan WHERE id=? AND riderId=?', [pid, rider_id])


def progress(db, rider_id, p, th=None):
    """How an active plan goes: {due, done, load, load_planned, planned_to, days_left, goals: [{text, date, days, weight,
    lines (services/plan_progress.lines)}]}."""
    today = tz.today()
    rows = workouts(db, rider_id, p['startDate'], p['endDate'], th, plan_id=p['id'])
    past = [w for w in rows if w['day'] < today.isoformat() or w['status'] in ('done', 'partly')]
    goals = []
    for g in p['goals']:
        g = dict(g, days=(date.fromisoformat(g['date']) - today).days if g.get('date') else None)
        if g.get('target_kg') and features.on('weight', rider_id):
            from services import goal_model
            from services.weight_trend import format_weight
            unit = (db.execute('SELECT nutritionWeightUnit FROM Settings WHERE id=1').fetchone() or [None])[0] or 'stlb'
            now = goal_model.current_weight_kg(rider_id)
            g['weight'] = {'target': format_weight(g['target_kg'], unit), 'now': format_weight(now, unit) if now else None}
        g['lines'] = plan_progress.lines(db, rider_id, p, g, th)
        goals.append(g)
    ids = [w['activity']['id'] for w in past if w['activity']]
    loads = {r['id']: r['load'] for r in training_load.rated(db, rider_id)[0]} if ids and not training_load.missing(db, rider_id) else {}
    return {'due': len(past), 'done': sum(w['status'] in ('done', 'partly') for w in past), 'load': round(sum(loads.get(i, 0) for i in ids)) if loads else None,
            'load_planned': sum(w['load'] for w in past), 'planned_to': max((w['day'] for w in rows), default=None), 'goals': goals,
            'days_left': (date.fromisoformat(p['endDate']) - today).days,
            'other': other_training(db, rider_id) if p['state'] == 'active' else None}      # the sentence, for this week


def other_training(db, rider_id):
    """What the athlete did this week besides the planned workouts, in one sentence for the page and the apps: "Other training this week:
    Mountain bike ride, 2 × Walk, with a load of 140." None for nothing. Inside a request only (the day the week starts on)."""
    from services import periods
    today = tz.today()
    first = today - timedelta(days=(today.weekday() - periods.for_request().week_start) % 7)
    planned = {w['activity']['id'] for w in workouts(db, rider_id, first.isoformat(), today.isoformat()) if w['activity']}
    planned |= {a['id'] for a in _linked(db, rider_id).values()}
    rows = [r for r in db.execute('SELECT id, sportType FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? ORDER BY startDateLocal',
                                  [rider_id, first.isoformat(), today.isoformat()]) if r['id'] not in planned]
    if not rows:
        return None
    count = {}
    for r in rows:
        name = sports.label(r['sportType'])
        count[name] = count.get(name, 0) + 1
    text = 'Other training this week: ' + ', '.join(name if n == 1 else f'{n} × {name}' for name, n in count.items())
    if training_load.missing(db, rider_id):
        return text + '.'
    ids = {r['id'] for r in rows}
    return text + f", with a load of {sum(r['load'] for r in training_load.rated(db, rider_id)[0] if r['id'] in ids):.0f}."


# ── How well the steps were done ────────────────────────────────────────────

def _in_range(target, th, day, value):
    r = target_range(target, th, day)
    if not r or value is None:
        return None
    room = 0.03 if target['metric'] != 'hr' else 0.02      # a few watts outside the range is no miss
    return r[0] * (1 - room) <= value <= r[1] * (1 + room)


def compliance(steps, streams, th, day):
    """[{label, text, secs, average, pct}] for each step with a target, against an activity's streams, read from its start: the share of the step's
    time in the target range. A step after the recording ended has pct 0. [] without a time stream."""
    t = (streams.get('time') or {}).get('data') or []
    if len(t) < 2 or any(x is None for x in t):
        return []
    dist = (streams.get('distance') or {}).get('data') or []
    dist = dist if len(dist) == len(t) else None
    keys = {'power': 'watts', 'hr': 'heartrate'}
    out, i, clock, along = [], 0, float(t[0]), 0.0
    for s in flat(steps):
        if 'reps' in s or ('metres' in s and not dist):
            return []                                       # no telling where the next step starts
        start = i
        if 'secs' in s:
            clock += s['secs']
            while i < len(t) and t[i] < clock:
                i += 1
        else:
            along = (dist[start] or 0 if start < len(t) else along) + s['metres']
            while i < len(t) and (dist[i] or 0) < along:
                i += 1
            clock = float(t[min(i, len(t) - 1)])
        target = s.get('target')
        if not target or target['metric'] == 'effort':
            continue
        if target['metric'] == 'pace':
            if not dist:
                continue
            values = [(dist[min(k + 10, len(t) - 1)] - dist[max(k - 10, 0)]) / max(t[min(k + 10, len(t) - 1)] - t[max(k - 10, 0)], 1)
                      if None not in (dist[min(k + 10, len(t) - 1)], dist[max(k - 10, 0)]) else None for k in range(start, i)]
        else:
            data = (streams.get(keys[target['metric']]) or {}).get('data') or []
            if len(data) != len(t):
                continue
            values = data[start:i]
        inside = [_in_range(target, th, day, v) for v in values]
        known = [(v, ok) for v, ok in zip(values, inside) if ok is not None]
        if values and not known:
            continue                                        # no threshold to turn the target into figures
        average = sum(v for v, _ in known) / len(known) if known else None
        out.append({'label': s.get('name') or KINDS[s['kind']], 'text': f"{_length_text(s)}, {target_text(target, th, day)}",
                    'average': None if average is None else units.fmt_rate(average, 'pace') if target['metric'] == 'pace'
                    else f"{average:.0f} {'W' if target['metric'] == 'power' else 'bpm'}",
                    'pct': round(100 * sum(ok for _, ok in known) / len(known)) if known else 0})
    return out


def for_activity(db, activity, streams):
    """The planned workout an activity was, for its page: {'workout', 'steps': compliance()}, or None."""
    rid, day = activity['riderId'], str(activity['startDateLocal'] or '')[:10]
    if rid is None or not day:
        return None
    wid = next((w for w, a in _linked(db, rid).items() if a['id'] == activity['id']), None)
    if wid:
        day = get(db, rid, wid)['day']
    elif not db.execute('SELECT 1 FROM PlannedWorkout WHERE riderId=? AND day=? LIMIT 1', [rid, day]).fetchone():
        return None
    th = training_load.rated(db, rid, until=day)[1] if training_load.ready(db, rid) else None
    w = next((w for w in workouts(db, rid, day, day, th) if w['activity'] and w['activity']['id'] == activity['id']), None)
    return {'workout': w, 'steps': compliance(w['steps'], streams, th, day)} if w else None


# ── Suggestions ─────────────────────────────────────────────────────────────

def _fewer_sets(s):
    if 'repeat' in s:
        return {'repeat': (s['repeat'] + 1) // 2, 'steps': [{**_fewer_sets(x), **({'sets': x['sets']} if 'sets' in x else {})} for x in s['steps']]}
    s = dict(s)
    if 'reps' in s:
        s['sets'] = (s['sets'] + 1) // 2
        if s.get('kg'):
            s['kg'] = round(s['kg'] * 0.8, 1)
    if s['kind'] == 'work' and (s.get('target') or {}).get('metric') == 'effort':
        s['target'] = {**s['target'], 'low': max(1, s['target']['low'] - 2), 'high': max(1, s['target']['high'] - 2)}
    return s


def easier(steps):
    """The same session as an easy one: one steady step, 60% as long, well under threshold. Exercises stay, with half of the sets and less effort."""
    if any('reps' in s for s in flat(steps)):
        return [_fewer_sets(s) for s in steps]
    metric = next((s['target']['metric'] for s in flat(steps) if s.get('target')), None)
    low, high = {'power': (55, 70), 'hr': (75, 85), 'pace': (70, 80), 'effort': (2, 4)}.get(metric, (2, 4))
    secs = max(1200, round(estimate(steps, None)['secs'] * 0.6 / 300) * 300)
    return [{'kind': 'work', 'name': 'Easy', 'secs': min(secs, 7200), 'target': {'metric': metric or 'effort', 'low': low, 'high': high}}]


def hard_training(db, rider_id, form):
    """(day, reason) of hard training yesterday or today, in any sport, that the plan didn't have; the latest, or None. One activity at a high
    intensity, which needs power, heart rate or a run's pace to know, or a day with much more load than usual. A planned workout done as
    planned doesn't count: whoever made the plan knew of it."""
    today = tz.today()
    if training_load.missing(db, rider_id):
        return None
    days = [(today, 'today'), (today - timedelta(days=1), 'yesterday')]
    as_planned = {w['activity']['id']: w['load'] * AS_PLANNED for w in workouts(db, rider_id, days[1][0].isoformat(), today.isoformat()) if w['activity']}
    done = [r for r in training_load.rated(db, rider_id)[0] if r['day'] >= days[1][0].isoformat() and r['load'] > as_planned.get(r['id'], 0)]
    for day, when in days:
        rows = [r for r in done if r['day'] == day.isoformat()]
        hard = [r for r in rows if r['source'] != 'time' and r['load'] >= HARD_LOAD
                and r['load'] / ((r['movingTime'] or r['elapsedTime']) / 3600) >= HARD_RATE]
        if not hard and form and sum(r['load'] for r in rows) >= max(BIG_LOAD, BIG_SHARE * form['fitness']):
            hard = rows
        if hard:
            loads = {}
            for r in hard:
                name = sports.label(r['sport'])
                loads[name] = loads.get(name, 0) + r['load']
            names = ', '.join(n for n, load in loads.items() if load >= NAMED_SHARE * max(loads.values()))
            return day, f"Your training {when} was hard: {names}, with a load of {sum(r['load'] for r in hard):.0f}."
    return None


def _free_day(rows, first, days, not_id):
    """The first of the `days` days from `first` with nothing on it and no hard session the day before or after, or None."""
    on = {}
    for w in rows:
        if w['id'] != not_id and not w['skipped'] and w['routineId'] is None:      # a daily routine leaves no day free, and fits around the others
            on.setdefault(w['day'], []).append(w)
    for n in range(days):
        d = first + timedelta(days=n)
        near = [w for k in (-1, 1) for w in on.get((d + timedelta(days=k)).isoformat(), [])]
        if not on.get(d.isoformat()) and not any(w['hard'] for w in near):
            return d.isoformat()
    return None


def _date(iso):
    return day_month_year(date.fromisoformat(iso))


def longer(steps):
    """The same session with each steady step MORE_SHARE longer. Repeats and repetitions stay as they are."""
    out = []
    for s in steps:
        if s.get('kind') == 'work' and 'secs' in s:
            s = {**s, 'secs': min(round(s['secs'] * (1 + MORE_SHARE) / 60) * 60 or s['secs'], MAX_STEP_S)}
        elif s.get('kind') == 'work' and 'metres' in s:
            s = {**s, 'metres': min(round(s['metres'] * (1 + MORE_SHARE) / 50) * 50 or s['metres'], MAX_STEP_M)}
        out.append(s)
    return out


def training_break(db, rider_id, p):
    """A week or more without training during an active plan: {since, until, back, missed} or None. back: an activity has ended it, in the last
    BACK_DAYS. Only the plan's own kinds of sport count, so a walk doesn't end it for a runner. missed: the workouts that weren't done in it.
    None too once the AI has written the plan again for it, or the athlete undid that."""
    today, start = tz.today(), date.fromisoformat(p['startDate'])
    families = {sports.family(s) for s in p['options']['sports']}
    days = sorted({date.fromisoformat(r['day']) for r in db.execute(
        'SELECT DISTINCT date(startDateLocal) AS day, sportType FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ?',
        [rider_id, p['startDate'], today.isoformat()]) if sports.family(r['sportType']) in families})
    marks = [start - timedelta(days=1), *days]
    since = until = None
    if (today - marks[-1]).days > BREAK_DAYS:
        since, until, back = marks[-1] + timedelta(days=1), today - timedelta(days=1), False
    else:
        for a, b in zip(marks, marks[1:]):
            if (b - a).days > BREAK_DAYS and (today - b).days <= BACK_DAYS:
                since, until, back = a + timedelta(days=1), b - timedelta(days=1), True
    if since is None:
        return None
    was = p['was']
    if was and was['since'] == since.isoformat() and (was.get('undone') or (today - date.fromisoformat(was['at'])).days < BREAK_DAYS):
        return None
    missed = [w for w in workouts(db, rider_id, since.isoformat(), until.isoformat(), plan_id=p['id']) if w['status'] in ('missed', 'skipped')]
    return {'since': since.isoformat(), 'until': until.isoformat(), 'back': back, 'missed': missed} if len(missed) >= BREAK_MISSED else None


def _rebuild_suggestion(db, rider_id, p, pause):
    """To let the AI write the rest of the plan again, or None: no AI, one at work now, or too little of the plan left."""
    from services.ai import get_chat
    if (date.fromisoformat(p['endDate']) - tz.today()).days < 7 or jobs.active(db, JOB) or get_chat() is None:
        return None
    return {'id': pause['missed'][0]['id'], 'title': p['name'], 'action': 'rebuild', 'to': None,
            'reason': f"You did no training from {_date(pause['since'])} to {_date(pause['until'])}.",
            'text': 'Let the AI write the remaining workouts again, with an easy start.'}


def _more(db, rider_id, p, th, form):
    """(the suggestion to add load, [the workouts to make longer]), or (None, []). For an athlete who did nearly all of the last two weeks and
    isn't tired. Never when the plan has an easy week next or an event soon, and never past the hours the athlete gave."""
    today, none = tz.today(), (None, [])
    if not form or form['fitness'] < 10 or form['form'] / form['fitness'] < MORE_FORM or (today - date.fromisoformat(p['startDate'])).days < MORE_EVERY:
        return none
    if any(g.get('date') and 0 <= (date.fromisoformat(g['date']) - today).days <= MORE_EVERY for g in p['goals']):
        return none
    past = workouts(db, rider_id, (today - timedelta(days=MORE_EVERY)).isoformat(), (today - timedelta(days=1)).isoformat(), th, plan_id=p['id'])
    coming = workouts(db, rider_id, (today + timedelta(days=1)).isoformat(), (today + timedelta(days=7)).isoformat(), th)
    mine = [w for w in coming if w['planId'] == p['id']]
    done = [w for w in past if w['status'] == 'done']
    if len(past) < 4 or len(done) < 0.9 * len(past) or any(w['keep'] or (w['was'] and w['was'].get('action') in ('more', 'ease')) for w in past + mine):
        return none
    if features.on('recovery', rider_id):
        from services import health
        nights = [d['readiness'] for d in health.recovery_days(rider_id, today.isoformat(), 6) if d['readiness'] is not None]
        if nights and sum(nights) / len(nights) < POOR_READINESS:
            return none
    usual, load = sum(w['load'] for w in done) / (MORE_EVERY / 7), sum(w['load'] for w in mine if not w['skipped'])
    secs, picked = sum(w['secs'] for w in coming if not w['skipped'] and w['routineId'] is None), []
    if load < MORE_LEAST * usual:
        return none
    for w in mine:
        new = estimate(longer(w['steps']), w['sport'], th, w['day'])
        if w['status'] != 'planned' or w['hard'] or w['was'] or new['hard'] or new['secs'] <= w['secs']:
            continue
        if load + new['load'] - w['load'] <= MORE_MOST * usual and secs + new['secs'] - w['secs'] <= p['options']['hours'] * 3600:
            load, secs = load + new['load'] - w['load'], secs + new['secs'] - w['secs']
            picked.append(w)
    if not picked:
        return none
    n = len(picked)
    return {'id': picked[0]['id'], 'title': 'You adapt well to your plan', 'action': 'more', 'to': None,
            'reason': f"You did {f'all {len(past)}' if len(done) == len(past) else f'{len(done)} of the {len(past)}'} planned workouts of the last 2 weeks, "
                      f"and your form is {round(form['form']):+d}.",
            'text': f"Make {n} workout{'' if n == 1 else 's'} of the next 7 days approximately {MORE_SHARE:.0%} longer."}, picked


def suggestions(db, rider_id, th=None, form=None):
    """[{id, action ('ease', 'move', 'more' or 'rebuild'), to, title, text, reason}]: what to change now, at most one for each workout. id is
    a workout's, also for 'more' (the first that gets longer) and 'rebuild' (the first that was missed). form: the latest day of
    training_load.form_series."""
    today = tz.today()
    out, pause = [], None
    p = next(iter(plans(db, rider_id, 'active')), None)
    if p:
        pause = training_break(db, rider_id, p)
        s = _rebuild_suggestion(db, rider_id, p, pause) if pause else _more(db, rider_id, p, th, form)[0]
        if s:
            out.append(s)
    rows = workouts(db, rider_id, (today - timedelta(days=3)).isoformat(), (today + timedelta(days=8)).isoformat(), th)
    if not rows:
        return out
    ready, why = None, []
    if features.on('recovery', rider_id):
        from services import health
        now = health.latest_recovery(rider_id)
        if now and now['date'] == today.isoformat() and now['readiness'] is not None:
            ready, why = now['readiness'], now['readiness_reasons']
    tired = bool(form and form['fitness'] >= 10 and form['form'] / form['fitness'] < TIRED_SHARE)
    hard = hard_training(db, rider_id, form) if any(w['hard'] and w['status'] in ('today', 'missed') for w in rows) else None
    rested = hard[0] + timedelta(days=2) if hard else today       # the first day for a hard workout
    for w in rows:
        fresh = not w['keep'] and (not w['was'] or w['was'].get('action') == 'more')
        if w['status'] == 'today' and w['hard'] and fresh:
            if ready is not None and (ready < LOW_READINESS or (ready < POOR_READINESS and tired)):
                reason = f'Your readiness is {ready} of 100. {why[0]}.' if why else f'Your readiness is {ready} of 100.'
            elif hard:
                reason = hard[1]
            elif tired:
                reason = f"Your form is {form['form']:+.0f}: your load of the last 7 days is much higher than usual."
            else:
                continue
            to = _free_day(rows, max(today + timedelta(days=1), rested), 4, w['id']) if w['important'] else None
            out.append({'id': w['id'], 'title': w['title'], 'reason': reason, 'action': 'move' if to else 'ease', 'to': to,
                        'text': 'Move this workout to a day with more time to recover.' if to else 'Do an easy session today.'})
        elif w['status'] == 'missed' and w['important'] and fresh and not (pause and w['planId'] == p['id']):
            to = _free_day(rows, max(today, rested) if w['hard'] else today, 5, w['id'])
            if to:
                out.append({'id': w['id'], 'title': w['title'], 'action': 'move', 'to': to, 'reason': 'You did not do this important workout.',
                            'text': 'Move it to the next day that has space for it.'})
    return out


def accept(db, rider_id, wid, action, form=None, th=None, auto=False):
    """Make the change that suggestions() offers for a workout now, and return the suggestion. auto: not the athlete but Headwind did
    (services/training_auto.py). 'rebuild' queues the AI's work. ValueError when it offers none any more. Does not commit."""
    s = next((s for s in suggestions(db, rider_id, th, form) if s['id'] == wid and s['action'] == action), None)
    if s is None:
        raise ValueError('This suggestion is no longer applicable.')
    if action == 'rebuild':
        p = next(iter(plans(db, rider_id, 'active')))
        pause = training_break(db, rider_id, p)
        if queue(db, rider_id, what='rebuild', plan=p['id'], since=pause['since'], until=pause['until'], auto=auto) is None:
            raise ValueError('The AI writes a plan now. Try again in some minutes.')
        return s

    def before(r):
        return json.dumps({'day': r['day'], 'title': r['title'], 'steps': json.loads(r['steps']), 'important': r['important'], 'action': action,
                           'to': s['to'], 'at': tz.today().isoformat(), 'auto': auto})
    if action == 'more':
        for w in _more(db, rider_id, next(iter(plans(db, rider_id, 'active'))), th, form)[1]:
            db.execute('UPDATE PlannedWorkout SET steps=?, was=?, changed=? WHERE id=?',
                       [json.dumps(longer(w['steps'])), before(get(db, rider_id, w['id'])), s['reason'], w['id']])
        return s
    r = get(db, rider_id, wid)
    was = before(r)
    if action == 'move':
        db.execute('UPDATE PlannedWorkout SET day=?, was=?, changed=? WHERE id=?', [s['to'], was, s['reason'], wid])
    else:
        db.execute('UPDATE PlannedWorkout SET title=?, steps=?, important=0, was=?, changed=? WHERE id=?',
                   [f"Easy instead of {r['title']}"[:80], json.dumps(easier(json.loads(r['steps']))), was, s['reason'], wid])
    return s


def undo(db, rider_id, wid):
    """Put an accepted suggestion back as it was. After an automatic one, Headwind leaves that workout alone (keep). Does not commit."""
    r = get(db, rider_id, wid)
    if r and r['was']:
        w = json.loads(r['was'])
        db.execute('UPDATE PlannedWorkout SET day=?, title=?, steps=?, important=?, was=NULL, changed=NULL, keep=MAX(keep, ?) WHERE id=?',
                   [w['day'], w['title'], json.dumps(w['steps']), w['important'], bool(w.get('auto')), wid])


# ── Built by the AI ─────────────────────────────────────────────────────────

_SYSTEM = '''You are an experienced coach for all sports. You write training plans as JSON. You answer with one JSON object and nothing else.

Rules for a good plan:
- Start from what the athlete does now, not from what the goal needs. Increase the weekly hours by no more than about 10% a week, with an easier week every third or fourth week, and reduce the load for one to three weeks before an event.
- Balance the load over all the sports together. Never put hard sessions on two days in a row, and do not put heavy leg work the day before intervals or a long session. At least one day a week has nothing.
- Most of the time is easy. One to three sessions a week are hard. Mark only the sessions that matter most to the goal as important.
- If the goal is not safe or not realistic in the time, plan what is realistic and say so in "summary".
- Use only the sports and the weekdays that are permitted.

The JSON object:
{"name": short name of the plan, "summary": 1 to 3 sentences to the athlete,
 "goals": [{"kind": "event" | "weight" | "strength" | "fitness" | "habit", "text": the goal in a few words, "date": "YYYY-MM-DD" or null, "target_kg": body weight in kg for a weight goal, else null,
   "sport": for an event, its sport exactly as written in the permitted sports, or null if it has more than one, "distance_km": number or null, "climb_m": number or null, "target_minutes": the time that the athlete wants for the event or null,
   "target_ftp": the FTP in W that the athlete wants or null, "target_pace_s": the threshold run pace that the athlete wants in seconds for each km or null}],
   Give a figure of a goal only if the athlete wrote it, or if it is the standard distance of the event (a marathon is 42.195 km). Never estimate one.
 "weeks": [{"start": "YYYY-MM-DD" (the first day of the week of the plan), "focus": a few words, "hours": number}] for EVERY week of the plan,
 "workouts": [...] only for the period that the request gives}

A workout: {"day": "YYYY-MM-DD", "sport": one of the permitted sports exactly as written, "title": short, "why": one short sentence on its purpose, "important": true or false, "steps": [...]}
A step: {"kind": "warmup" | "work" | "recovery" | "cooldown", exactly one of "secs", "metres" or "reps", optional "name" and "target"}. With "reps" also "sets", and optional "kg" and "rest" (seconds).
A repeat: {"repeat": number, "steps": [steps]}. A repeat never contains a repeat.
A target: {"metric": "power" | "hr" | "pace" | "effort", "low": number, "high": number}. power, hr and pace are in PERCENT of the athlete's threshold (FTP, threshold heart rate, threshold run pace; a higher pace percentage is faster), never watts, bpm or a pace. effort is 1 to 10. Use power only for rides and pace only for runs, and only if the athlete has that threshold; otherwise use hr or effort.
Write all text in simple British English, in the second person.'''


def _history(db, rider_id):
    """What the athlete has done, for the prompt: the last six weeks by sport, thresholds, form, and the best run and ride times."""
    from services import sport_records
    today = tz.today()
    rows, th = training_load.rated(db, rider_id)
    lines = ['Training of the last 6 weeks, the newest first (hours, load where 100 is one hour at threshold):']
    for n in range(6):
        a, b = today - timedelta(days=7 * n + 6), today - timedelta(days=7 * n)
        by = {}
        for r in rows:
            if a.isoformat() <= r['day'] <= b.isoformat():
                f = by.setdefault(sports.family(r['sport']), [0, 0, 0, 0])
                secs = r['movingTime'] or r['elapsedTime'] or 0
                f[0] += 1; f[1] += secs; f[2] += r['load']; f[3] = max(f[3], secs)
        lines.append(f"  {a.isoformat()} to {b.isoformat()}: " + ('; '.join(
            f'{sports.family_label(k)} {v[0]} ({v[1] / 3600:.1f} h, longest {v[3] / 3600:.1f} h, load {v[2]:.0f})' for k, v in by.items()) or 'nothing'))
    days = training_load.form_series(rows)
    if days:
        lines.append(f"Fitness {days[-1]['fitness']:.0f}, fatigue {days[-1]['fatigue']:.0f}, form {days[-1]['form']:+.0f}.")
    known = []
    for kind, (name, unit, *_r) in training_load.THRESHOLDS.items():
        v, how = th.on(kind, today.isoformat())
        if v:
            known.append(f"{name} {units.fmt_rate(v, 'pace') if kind == 'run_pace' else f'{v:.0f} {unit}'}" + (' (estimate)' if how == 'estimate' else ''))
    lines.append('Thresholds: ' + (', '.join(known) or 'none known: use effort for every target') + '.')
    since = (today - timedelta(days=365)).isoformat()
    names = dict(sport_records.DISTANCES['run'])
    best = sport_records.bests(db, rider_id, 'run', 'date(a.startDateLocal) >= ?', [since])
    if best:
        lines.append('Best run times of the last year: ' + ', '.join(f"{names.get(m, f'{m:g} m')} in {r['elapsedSecs'] // 60}:{r['elapsedSecs'] % 60:02d}"
                                                                     for m, r in sorted(best.items())) + '.')
    if features.on('weight', rider_id):
        from services import goal_model
        kg = goal_model.current_weight_kg(rider_id)
        if kg:
            lines.append(f'Body weight {kg:.1f} kg.')
    from services import workout_builder
    if routine := workout_builder.prompt(db, rider_id):
        lines.append(routine)
    return '\n'.join(lines)


def clean_options(form):
    """{sports, days, hours, weeks} from the form's fields. ValueError in words."""
    chosen = [s for s in form.getlist('sports') if s in sports.SPORTS]
    if not chosen:
        raise ValueError('Select one sport or more.')
    days = sorted({int(d) for d in form.getlist('days') if d in '0123456' and len(d) == 1})
    if not days:
        raise ValueError('Select one day or more on which you can train.')
    try:
        hours, weeks = float(form.get('hours') or 0), int(form.get('weeks') or 0)
    except ValueError:
        raise ValueError('The hours and the weeks must be numbers.') from None
    if not 0.5 <= hours <= 40:
        raise ValueError('The hours each week must be from 0.5 to 40.')
    if not 1 <= weeks <= MAX_WEEKS:
        raise ValueError(f'The number of weeks must be from 1 to {MAX_WEEKS}.')
    return {'sports': chosen, 'days': days, 'hours': hours, 'weeks': weeks}


def _object(text):
    from services.ai import _json_only
    try:
        got = json.loads(_json_only(text or ''))
    except ValueError:
        raise ValueError('The answer is not JSON.') from None
    if not isinstance(got, dict):
        raise ValueError('The answer is not a JSON object.')
    return got


def _check(got, options, first, last, end, outline):
    """The AI's answer as it's kept: (name, summary, goals, weeks, workouts). ValueError says what's wrong, which goes back to the AI."""
    items = got.get('workouts')
    if not isinstance(items, list) or not 0 < len(items) <= MAX_WORKOUTS:
        raise ValueError(f'"workouts" must be a list of 1 to {MAX_WORKOUTS} workouts.')
    out = []
    for i, w in enumerate(items, 1):
        try:
            w = clean_workout(w)
        except ValueError as e:
            raise ValueError(f'Workout {i}: {e}') from None
        if w['sport'] not in options['sports']:
            raise ValueError(f"Workout {i}: the sport {w['sport']} is not permitted.")
        if w['sport'] == 'Strength' and not exercises.guide(w['steps']):
            raise ValueError(f"Workout {i}: a strength workout must have steps with the names of exercises from the list.")
        d = date.fromisoformat(w['day'])
        if not first <= d <= last:
            raise ValueError(f"Workout {i}: {w['day']} is not from {first} to {last}.")
        if d.weekday() not in options['days'] and w['day'] != (options.get('event') or {}).get('date'):
            raise ValueError(f"Workout {i}: {w['day']} is a {d:%A}, on which the athlete cannot train.")
        out.append(w)
    if not outline:
        return None, None, None, None, out
    goals = []
    for g in got.get('goals') if isinstance(got.get('goals'), list) else []:
        if not isinstance(g, dict) or g.get('kind') not in GOAL_KINDS or not g.get('text'):
            continue
        day = str(g.get('date') or '')
        kg = g.get('target_kg')
        goals.append({'kind': g['kind'], 'text': ' '.join(str(g['text']).split())[:120], 'date': day if re.fullmatch(r'\d{4}-\d\d-\d\d', day) and _is_date(day) else None,
                      **plan_progress.clean(g['kind'], g),
                      'target_kg': float(kg) if g['kind'] == 'weight' and isinstance(kg, (int, float)) and not isinstance(kg, bool) and 20 <= kg <= 300 else None})
    weeks = [{'start': str(w['start']), 'focus': ' '.join(str(w.get('focus') or '').split())[:100],
              'hours': round(float(w['hours']), 1) if isinstance(w.get('hours'), (int, float)) and 0 <= w['hours'] <= 100 else None}
             for w in (got.get('weeks') if isinstance(got.get('weeks'), list) else []) if isinstance(w, dict) and _is_date(str(w.get('start')))
             and first <= date.fromisoformat(str(w['start'])) <= end][:MAX_WEEKS]
    name = ' '.join(str(got.get('name') or 'Training plan').split())[:80]
    return name, ' '.join(str(got.get('summary') or '').split())[:600], goals, weeks, out


def _is_date(s):
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _ask(chat, prompt, check, system=_SYSTEM, what='a plan'):
    """The checked answer. One that's refused goes back once with what's wrong; a second is an error for the page."""
    messages = [{'role': 'user', 'content': prompt}]
    for attempt in range(2):
        text = chat(messages, system=system, max_tokens=16000, temperature=0.4, json=True)
        try:
            return check(_object(text))
        except ValueError as e:
            log.warning('The AI gave %s that Headwind refuses (try %d): %s', what, attempt + 1, e)
            if attempt:
                raise ValueError(f'The AI gave {what} that Headwind cannot use: {e} Try again, or use a different model.') from None
            messages += [{'role': 'assistant', 'content': text or '(empty)'}, {'role': 'user', 'content': f'This is not correct: {e} Send the full JSON object again, corrected.'}]


def _wants(db, rider_id, goal, options, first, last, end):
    names = ', '.join(f"{s} ({sports.label(s)})" for s in options['sports'])
    days = ', '.join(('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')[d] for d in options['days'])
    from services import workout_builder
    lifts = f'\n\n{workout_builder.exercise_list(db, rider_id)}' if 'Strength' in options['sports'] else ''
    ev = options.get('event')
    if ev and ev['date']:
        days += f" (and {ev['date']}, for the event only)"
    return (f'The goal, in the words of the athlete: """{goal}"""\n\nPermitted sports: {names}.\nPermitted weekdays: {days}.\n'
            f"Time each week: approximately {options['hours']:g} hours at most.\nThe plan is from {first} to {end}. Today is {tz.today()}, a {tz.today():%A}.\n"
            f'Write the workouts from {first} to {last}.' + (f'\n\n{event_route.prompt(ev)}' if ev else '') + lifts)


def queue(db, rider_id, **args):
    """Queue one thing for the AI to write: draft (goal, options, and what the athlete permitted for the event: line, page), revise (plan, words), extend (plan) or
    rebuild (plan, since, until, auto). None while one is under way."""
    return jobs.enqueue(db, JOB, {'riderId': rider_id, **args})


def _telling(db, job_id, chat, first='The AI reads your goals and writes the workouts.'):
    """chat, which also tells the page that waits what the AI does (progress step, in words)."""
    steps = iter((first, 'The first answer was not correct. The AI corrects it now.'))

    def run(*args, **kw):
        jobs.progress(db, job_id, step=next(steps, 'The AI writes the workouts.'))
        return chat(*args, **kw)
    return run


@jobs.handler(JOB)
def _run(job):
    from database import get_db
    from services import tasks
    from services.ai import AIDeclined, AIError, get_chat, missing_key_message
    db, args = get_db(), job['args']
    try:
        with tasks.run(db, JOB, 'Training plan') as t:
            chat = get_chat()
            if chat is None:
                raise ValueError(missing_key_message('to get a training plan'))
            jobs.progress(db, job['id'], step='Headwind prepares a summary of your training.')
            training_load.fill(db, args['riderId'])
            pid = {'draft': _draft, 'revise': _revise, 'extend': _extend, 'rebuild': _rebuild}[args['what']](db, _telling(db, job['id'], chat), args)
            t.result = 'The AI wrote the workouts.'
        jobs.progress(db, job['id'], plan=pid)
    except (ValueError, AIError, AIDeclined) as e:         # words for the page; anything else is a bug, and the worker logs it
        db.rollback()
        jobs.progress(db, job['id'], error=str(e))


def _keep(db, rider_id, goal, options, first, end, got):
    name, summary, goals, weeks, items = got
    if options.get('event'):
        goals = event_route.as_goal(options['event'], goals)
    pid = db.execute('INSERT INTO TrainingPlan (riderId, name, goalText, options, goals, weeks, state, startDate, endDate) VALUES (?,?,?,?,?,?,?,?,?)',
                     [rider_id, name, goal, json.dumps({**options, 'summary': summary}), json.dumps(goals), json.dumps(weeks), 'draft', first.isoformat(),
                      end.isoformat()]).lastrowid
    for w in items:
        add(db, rider_id, w, pid)
    return pid


def _dates(options, first):
    end = first + timedelta(days=7 * options['weeks'] - 1)
    return min(end, first + timedelta(days=7 * BLOCK_WEEKS - 1)), end


def _check_draft(got, options, first, last, end):
    """_check, and what the AI says about the event goes into options['event']['notes']. Without it, the earlier notes stay."""
    out = _check(got, options, first, last, end, True)
    said = event_route.notes(got.get('event')) if options.get('event') else None
    if said:
        options['event']['notes'] = said
    return out


def _draft(db, chat, args):
    """A new draft. line (True) and page (its text) are what the athlete permitted about the event, for this request only: neither is kept."""
    rid, options, first = args['riderId'], args['options'], tz.today() + timedelta(days=1)
    last, end = _dates(options, first)
    prompt = f"{_history(db, rid)}\n\n{_wants(db, rid, args['goal'], options, first, last, end)}"
    if options.get('event'):
        _, track = event_route.track_of(db, rid, options['event']['route_id']) if args.get('line') else (None, None)
        prompt += '\n\n' + event_route.sources(event_route.line(db, rid, track) if track else None, args.get('page'))
    got = _ask(chat, prompt, lambda g: _check_draft(g, options, first, last, end))
    for p in plans(db, rid, 'draft'):                      # the last draft, which this one takes the place of
        delete(db, rid, p['id'])
    pid = _keep(db, rid, args['goal'], options, first, end, got)
    db.commit()
    return pid


def _as_asked(rows):
    return json.dumps([{**{k: w[k] for k in ('day', 'sport', 'title', 'why', 'steps')}, 'important': bool(w['important'])} for w in rows])


def _revise(db, chat, args):
    """A draft changed as the athlete asked in words: a new one in its place."""
    rid, p = args['riderId'], plan(db, args['riderId'], args['plan'])
    if not p or p['state'] != 'draft':
        raise ValueError('This draft is not there any more.')
    options, first = p['options'], max(date.fromisoformat(p['startDate']), tz.today())
    last, end = _dates(options, date.fromisoformat(p['startDate']))
    rows = workouts(db, rid, p['startDate'], p['endDate'], plan_id=p['id'])
    prompt = (f"{_history(db, rid)}\n\n{_wants(db, rid, p['goalText'], options, first, last, end)}\n\nYour last plan: "
              f"{json.dumps({'name': p['name'], 'goals': p['goals'], 'weeks': p['weeks']})}\nIts workouts: {_as_asked(rows)}\n\n"
              f"The athlete asks for this change: \"\"\"{args['words']}\"\"\"\nSend the full plan again with this change, and keep the rest as it is.")
    got = _ask(chat, prompt, lambda g: _check_draft(g, options, first, last, end))
    delete(db, rid, p['id'])
    pid = _keep(db, rid, p['goalText'], options, date.fromisoformat(p['startDate']), end, got)
    db.commit()
    return pid


def _went(rows):
    return '\n'.join(f"  {w['day']} {w['title']} ({w['sport']}, {w['secs'] // 60} min planned): {w['status']}"
                     + (f", {w['activity']['secs'] // 60} min done" if w['activity'] else '') for w in rows[-40:])


def _extend(db, chat, args):
    """The next BLOCK_WEEKS weeks of an active plan, from its outline and how the last ones went."""
    rid, p = args['riderId'], plan(db, args['riderId'], args['plan'])
    if not p or p['state'] != 'active':
        raise ValueError('This plan is not active.')
    rows = workouts(db, rid, p['startDate'], p['endDate'], plan_id=p['id'])
    first = max(date.fromisoformat(max((w['day'] for w in rows), default=p['startDate'])), tz.today()) + timedelta(days=1)
    end = date.fromisoformat(p['endDate'])
    if first > end:
        raise ValueError('The plan already has all its workouts.')
    last = min(end, first + timedelta(days=7 * BLOCK_WEEKS - 1))
    prompt = (f"{_history(db, rid)}\n\n{_wants(db, rid, p['goalText'], p['options'], first, last, end)}\n\nThe outline of the plan: {json.dumps(p['weeks'])}\n"
              f'How the last workouts went:\n{_went(rows)}\n\nContinue the plan from there, for what the athlete really did. Send "workouts" only.')
    items = _ask(chat, prompt, lambda g: _check(g, p['options'], first, last, end, False))[4]
    for w in items:
        add(db, rid, w, p['id'])
    _fit_routine(db, rid)
    db.commit()
    return p['id']


_KEPT = ('id', 'day', 'sport', 'title', 'why', 'steps', 'important', 'skipped', 'was', 'changed', 'keep')     # of a workout that is replaced


def _replace(db, rider_id, pid, first):
    """Take the plan's workouts from a day on off the calendar, and return them. One with a recording stays."""
    where, args = 'planId=? AND riderId=? AND day>=? AND activityId IS NULL', [pid, rider_id, first]
    rows = [dict(r) for r in db.execute(f"SELECT {', '.join(_KEPT)} FROM PlannedWorkout WHERE {where} ORDER BY day, id", args)]
    db.execute(f'DELETE FROM PlannedWorkout WHERE {where}', args)
    return rows


def _rebuild(db, chat, args):
    """The rest of an active plan written again after a break in training: a new outline and new workouts from tomorrow. What they replace is
    kept in TrainingPlan.was, for undo_rebuild."""
    def current():
        p = plan(db, rid, args['plan'])
        if not p or p['state'] != 'active':
            raise ValueError('This plan is not active.')
        return p
    rid, first = args['riderId'], tz.today() + timedelta(days=1)
    p = current()
    end = date.fromisoformat(p['endDate'])
    if first > end:
        raise ValueError('The plan has no days left.')
    last = min(end, first + timedelta(days=7 * BLOCK_WEEKS - 1))
    past = workouts(db, rid, p['startDate'], tz.today().isoformat(), plan_id=p['id'])

    def check(got):
        out = _check(got, p['options'], first, last, end, True)
        for i, w in enumerate(out[4], 1):
            if date.fromisoformat(w['day']) < first + timedelta(days=EASY_DAYS) and estimate(w['steps'], w['sport'])['hard']:
                raise ValueError(f"Workout {i}: {w['day']} is in the first {EASY_DAYS} days after the break, which must be easy.")
        return out
    prompt = (f"{_history(db, rid)}\n\n{_wants(db, rid, p['goalText'], p['options'], first, last, end)}\n\nThe outline of the plan until now: {json.dumps(p['weeks'])}\n"
              f"How the last workouts went:\n{_went(past)}\n\nThe athlete did no training from {args['since']} to {args['until']}, possibly because of "
              f'illness. Write the remaining part of the plan again. Start with easy, short sessions: no hard session in the first {EASY_DAYS} days, and '
              'approximately half of the usual load in the first week. Then increase the load slowly. Do not try to do the missed work again. '
              'Keep the goals and their dates. If a goal is no longer realistic, say so in "summary". Send the full JSON object, with the weeks from '
              f'{first}.')
    _, summary, _, weeks, items = _ask(chat, prompt, check)
    p = current()                                          # the AI took minutes: the athlete can have changed something
    was = {'since': args['since'], 'until': args['until'], 'at': tz.today().isoformat(), 'from': first.isoformat(), 'weeks': p['weeks'],
           'summary': p['options'].get('summary'), 'workouts': _replace(db, rid, p['id'], first.isoformat())}
    for w in items:
        add(db, rid, w, p['id'])
    db.execute('UPDATE TrainingPlan SET weeks=?, options=?, was=? WHERE id=?',
               [json.dumps([w for w in p['weeks'] if w['start'] < first.isoformat()] + weeks), json.dumps({**p['options'], 'summary': summary}), json.dumps(was), p['id']])
    _fit_routine(db, rid)
    db.commit()
    if args.get('auto'):
        from services import news
        news.tell(db, 'training', f"{p['name']}: new workouts from {_date(first.isoformat())}",
                  f"You did no training from {_date(args['since'])} to {_date(args['until'])}, so the AI wrote the remaining workouts again. "
                  'On the page of the plan, you can go back to the workouts from before.', f"/training/plan/{p['id']}", rid)
        db.commit()
    return p['id']


def can_undo_rebuild(p):
    """Whether any workout that the AI replaced is still to come."""
    tomorrow = (tz.today() + timedelta(days=1)).isoformat()
    return bool(p['state'] == 'active' and p['was'] and any(w['day'] >= tomorrow for w in p['was'].get('workouts', [])))


def undo_rebuild(db, rider_id, p):
    """Put back the workouts to come that the AI replaced, and the outline. Headwind does not suggest it again for that break. Does not commit."""
    if not can_undo_rebuild(p):
        return
    was, cut = p['was'], (tz.today() + timedelta(days=1)).isoformat()
    _replace(db, rider_id, p['id'], cut)
    for w in was['workouts']:
        if w['day'] >= cut:
            db.execute(f"INSERT INTO PlannedWorkout (riderId, planId, {', '.join(_KEPT)}) VALUES (?, ?{', ?' * len(_KEPT)})", [rider_id, p['id'], *(w[k] for k in _KEPT)])
    db.execute('UPDATE TrainingPlan SET weeks=?, options=?, was=? WHERE id=?',
               [json.dumps(was['weeks']), json.dumps({**p['options'], 'summary': was['summary']}), json.dumps({'since': was['since'], 'at': was['at'], 'undone': True}), p['id']])
