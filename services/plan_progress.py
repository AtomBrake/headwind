"""How near the athlete is to the goals of a training plan: a predicted time for an event, and the FTP or the threshold run pace against its
target. For the plan's page, the Training page, the dashboard's card and the apps, which all show the same words (lines).

A goal in TrainingPlan.goals can have the FIGURES below. The AI gives them from the athlete's own words, and the athlete can correct them on the
page of the plan. They keep the names and units that the AI uses, because a draft that is revised goes back to it. A plan from before they were
there has none: its goals then show no prediction until the athlete adds them.

The time of a run or a swim comes from the best times of the last WINDOW_DAYS (services/sport_records), with the formula of Riegel ("Athletic
Records and Human Endurance", 1981): T2 = T1 × (D2 / D1) ^ k. His k is 1.05 to 1.08 for runners and 1.03 for swimmers, for efforts of 3.5 minutes
or more. The fastest of the predictions counts, because a training run is seldom an all-out effort. For recreational runners the formula is right
up to the half marathon, but half of them need 10 minutes more than it says for a marathon (Vickers and Vertosick 2016, k = 1.07). Thus the
distance after the half marathon has a larger k: 1.13 adds approximately 10 minutes to a marathon in 3 h 50 min.

Every other event, a trail run, a hilly run, and a run or swim with no best time that is long enough, gets the athlete's usual pace for its distance
and climb (services/route_time): a moving time, which says nothing about a race effort. An event with more than one sport, or with a sport for
which route_time has no pace, gets no prediction."""
import re
from datetime import date, datetime, timedelta, timezone

from services import features, jobs, route_time, sport_records, sports, tz, units

WINDOW_DAYS = 90
RIEGEL = {'run': 1.07, 'swim': 1.03}
HALF_M, LONG_RUN = 21097.5, 1.13
MIN_EFFORT_S = 210               # Riegel's lower limit
MAX_STRETCH = 5                  # a best time says little about an event more than this many times as long, or as short
HILLY = 0.015                    # climb for each metre: from here, a best time on the flat is too fast
TREND_DAYS = 14                  # a plan younger than this has no change to show
# figure: (lowest, highest) that is kept
FIGURES = {'distance_km': (0.1, 2000), 'climb_m': (0, 30000), 'target_minutes': (0.5, 20000), 'target_ftp': (50, 600), 'target_pace_s': (143, 1000)}
_EVENT = ('sport', 'distance_km', 'climb_m', 'target_minutes')


# ── The figures of a goal ───────────────────────────────────────────────────

def clean(kind, g):
    """The sport and FIGURES of a goal from the AI or the form, each None when it is not there or not possible. Only an event has a sport and a
    distance."""
    out = {'sport': g.get('sport') if g.get('sport') in sports.SPORTS else None}
    for k, (lo, hi) in FIGURES.items():
        v = g.get(k)
        out[k] = v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None
    return out if kind == 'event' else {**out, **dict.fromkeys(_EVENT)}


def from_form(g, form):
    """clean() of what the athlete typed for one goal, in their own units. ValueError in words."""
    def number(name, label, factor=1.0):
        text = (form.get(name) or '').strip().replace(',', '.')
        if not text:
            return None
        try:
            return round(float(text) * factor, 3)
        except ValueError:
            raise ValueError(f'{label} must be a number.') from None

    u = units.spec()
    got = {'sport': form.get('sport'), 'distance_km': number('distance', 'The distance', u['distM'] / 1000), 'climb_m': number('climb', 'The climb', 1 / u['elevPerM']),
           'target_minutes': None, 'target_ftp': number('ftp', 'The FTP'), 'target_pace_s': None}
    time, pace = (form.get('time') or '').strip(), (form.get('pace') or '').strip()
    if time:
        if not re.fullmatch(r'\d{1,3}:[0-5]\d(:[0-5]\d)?', time):
            raise ValueError('Write the target time as hours:minutes:seconds, for example 3:45:00.')
        h, m, s = (int(x) for x in (time if time.count(':') == 2 else f'{time}:00').split(':'))
        got['target_minutes'] = round(h * 60 + m + s / 60, 3)
    if pace:
        if not re.fullmatch(r'\d{1,2}:[0-5]\d', pace):
            raise ValueError(f"Write the pace as minutes and seconds, for example 5:30 {u['pace']}.")
        m, s = pace.split(':')
        got['target_pace_s'] = round((int(m) * 60 + int(s)) * 1000 / u['distM'], 3)
    out = clean(g['kind'], got)
    for k, label in (('distance_km', 'The distance'), ('climb_m', 'The climb'), ('target_minutes', 'The target time'), ('target_ftp', 'The FTP'), ('target_pace_s', 'The pace')):
        if got[k] is not None and out[k] is None and (g['kind'] == 'event' or k not in _EVENT):
            raise ValueError(f'{label} is not in the permitted range.')
    return out


def as_typed(g):
    """The figures of a goal for the fields of the form, in the athlete's units."""
    u, out = units.spec(), {'sport': g.get('sport')}
    km, climb, mins, pace = (g.get(k) for k in ('distance_km', 'climb_m', 'target_minutes', 'target_pace_s'))
    out['distance'] = f"{km * 1000 / u['distM']:.2f}".rstrip('0').rstrip('.') if km else ''
    out['climb'] = f"{climb * u['elevPerM']:.0f}" if climb is not None else ''
    secs = round(mins * 60) if mins else 0
    out['time'] = f'{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}' if secs else ''
    secs = round(pace * u['distM'] / 1000) if pace else 0
    out['pace'] = f'{secs // 60}:{secs % 60:02d}' if secs else ''
    out['ftp'] = f"{g['target_ftp']:.0f}" if g.get('target_ftp') else ''
    return out


# ── The predicted time ──────────────────────────────────────────────────────

def riegel(kind, secs, metres, event_m):
    """The time for event_m from an effort of secs over metres. A run past the half marathon slows more (LONG_RUN)."""
    k = RIEGEL[kind]
    if kind != 'run' or max(metres, event_m) <= HALF_M:
        return secs * (event_m / metres) ** k
    if event_m <= HALF_M:                                   # from a longer run to a shorter event
        return secs / (metres / HALF_M) ** LONG_RUN * (event_m / HALF_M) ** k
    return secs * (HALF_M / min(metres, HALF_M)) ** k * (event_m / max(metres, HALF_M)) ** LONG_RUN


def predict(db, rider_id, g, day):
    """{secs, how ('best' or 'usual'), from} for an event goal as the athlete was on `day`, or None. from: the words for what it is based on."""
    sport, km = g.get('sport'), g.get('distance_km')
    if g['kind'] != 'event' or not sport or not km:
        return None
    metres, climb = km * 1000, g.get('climb_m')
    kind = sport_records.kind(sport)
    if kind and not sports.is_virtual(sport) and sports.canonical(sport) != 'TrailRun' and (climb or 0) < HILLY * metres:
        since = (day - timedelta(days=WINDOW_DAYS)).isoformat()
        found = [(riegel(kind, r['elapsedSecs'], d, metres), d) for d, r in sport_records.bests(
                     db, rider_id, kind, 'date(a.startDateLocal) BETWEEN ? AND ?', [since, day.isoformat()]).items()
                 if r['elapsedSecs'] >= MIN_EFFORT_S and 1 / MAX_STRETCH <= metres / d <= MAX_STRETCH]
        if found:
            secs, d = min(found)
            name = dict(sport_records.DISTANCES[kind]).get(d, f'{d:g} m')
            return {'secs': round(secs), 'how': 'best', 'from': f'From your best time for {name[0].lower() + name[1:]} in the last {WINDOW_DAYS} days.'}
    p = route_time.for_distance(db, rider_id, sport, metres, climb, day)
    if not p:
        return None
    basis = f"From your {p['n']} {p['noun']} of the last {route_time.WINDOW_DAYS} days, at your usual pace and without stops." if p['own'] \
        else f"From a typical pace for {p['noun']}, because you have too few of them in the last {route_time.WINDOW_DAYS} days. Without stops."
    if p['guessed']:
        basis += ' Add the climb for a better prediction.'
    return {'secs': p['secs'], 'how': 'usual' if p['own'] else 'typical', 'from': basis}


def _clock(secs):
    """'3 h 05 min', or '48:20' for less than an hour."""
    if secs >= 3570:
        m = round(secs / 60)
        return _whole(f'{m // 60} h {m % 60:02d} min')
    return f'{round(secs) // 60}:{round(secs) % 60:02d}'


def _whole(text):
    """The text with spaces that never break, so that a number stays with its unit on a narrow screen."""
    return text.replace(' ', '\u00a0')


def _gap(secs, word):
    """'2 min faster', on one line."""
    secs = abs(secs)
    return _whole((f'{round(secs / 60)} min ' if secs >= 90 else f'{round(secs)} s ') + word)


def _event_line(db, rider_id, g, start, today):
    now = predict(db, rider_id, g, today)
    if not now:
        return None
    text, target = _clock(now['secs']), g.get('target_minutes')
    if target:
        off = now['secs'] - target * 60
        text += f'. Your target is {_clock(target * 60)}' + (f", {_gap(off, 'faster' if off > 0 else 'slower')}." if abs(off) >= 30 else '.')
    else:
        text += '.'
    then = predict(db, rider_id, g, start) if (today - start).days >= TREND_DAYS else None
    if then and then['how'] == now['how'] and now['how'] != 'typical' and abs(then['secs'] - now['secs']) >= 30:
        better = then['secs'] > now['secs']
        text += f" This is {_gap(then['secs'] - now['secs'], 'faster' if better else 'slower')} than at the start of the plan."
    return {'label': 'Predicted time', 'text': text, 'hint': now['from'], 'pct': None}


# ── A threshold against its target ──────────────────────────────────────────

def _threshold_line(th, kind, label, target, say, step, start, today):
    """target and the thresholds in the unit of training_load.THRESHOLDS, where more is better. step: the least change that is worth a word."""
    now, how = th.on(kind, today.isoformat())
    if not now:
        return {'label': label, 'text': f'Your target is {say(target)}. Headwind does not know your {label if label.isupper() else label.lower()} yet.', 'hint': None, 'pct': None}
    then = th.on(kind, start.isoformat())[0]
    text = f'{say(now)}. ' + (f'You reached your target of {say(target)}.' if now >= target else f'Your target is {say(target)}.')
    if then and (today - start).days >= TREND_DAYS and abs(now - then) >= step:
        text += f' It was {say(then)} at the start of the plan.'
    pct = 100 if now >= target else round(100 * max(now - then, 0) / (target - then)) if then and then < target else None
    return {'label': label, 'text': text, 'hint': 'This is an estimate from your best efforts.' if how == 'estimate' else None, 'pct': pct}


def lines(db, rider_id, p, g, th):
    """[{label, text, hint, pct}]: what to show under a goal of plan p. pct is how much of the way from the start of the plan to the target is
    done, or None. th: training_load.Thresholds, or None while a job makes the training figures."""
    today, start, out = tz.today(), date.fromisoformat(p['startDate']), []
    if g['kind'] == 'event' and (not g.get('date') or g['date'] >= today.isoformat()):
        out.append(_event_line(db, rider_id, g, start, today))
    if th and g.get('target_ftp'):
        out.append(_threshold_line(th, 'ftp', 'FTP', g['target_ftp'], lambda v: _whole(f'{v:.0f} W'), 1, start, today))
    if th and g.get('target_pace_s'):
        out.append(_threshold_line(th, 'run_pace', 'Threshold run pace', 1000 / g['target_pace_s'], lambda v: _whole(units.fmt_pace(v)), 0.01, start, today))
    return [x for x in out if x]


# ── The way to a first plan ─────────────────────────────────────────────────

def _latest(db, rider_id, kind=None):
    """The last job in which the AI writes a plan (or of another kind, such as workout_ai.JOB), if it is this athlete's, else None."""
    from services import training_plan
    job = jobs.last(db, kind or training_plan.JOB)
    return job if job and job['args'].get('riderId') == rider_id else None


def _failed(job, words='Headwind could not make the plan. The log has the cause.'):
    """Why a finished job made no plan, in words, or None. words: for a fault that the job did not explain."""
    return (job['progress'] or {}).get('error') or (job['error'] and words)


def _recent(job):
    return (job['finishedAt'] or '') >= (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec='seconds')


def waiting(job):
    """A queued or running job (jobs.get) for the macro plan_job: {id, secs since the start, step: what it does now, in words}."""
    secs = (datetime.now(timezone.utc) - datetime.fromisoformat(job['createdAt'])).total_seconds()
    return {'id': job['id'], 'secs': max(0, round(secs)), 'step': (job['progress'] or {}).get('step') or 'Headwind starts the work.'}


def writing(db, rider_id, kind=None, *failed):
    """(job, None) while the AI writes a plan for this athlete, (None, error) after a try that failed and nothing since, else (None, None). job is
    waiting(). kind and failed: for another kind of job (_latest), and the words for its fault (_failed)."""
    job = _latest(db, rider_id, kind)
    if job and job['state'] in ('queued', 'running'):
        return waiting(job), None
    return None, _failed(job, *failed) if job and _recent(job) else None         # yesterday's failure is no news


def asked(db, rider_id):
    """{goal, options} of the last new plan that the AI could not make, so that the athlete does not have to write it again, or None."""
    job = _latest(db, rider_id)
    if job and job['state'] in ('done', 'failed') and job['args'].get('what') == 'draft' and _recent(job) and _failed(job):
        return {k: job['args'][k] for k in ('goal', 'options')}
    return None


def pill(db, rider_id):
    """The AI's work on a plan for the top of every page (routes/tasks.background), and how it ended until the athlete saw it (seen), or None."""
    job = _latest(db, rider_id)
    if not job or not features.on('training', rider_id):
        return None
    item, said = {'id': f"plan:{job['id']}", 'pct': None}, job['progress'] or {}
    if job['state'] in ('queued', 'running'):
        return {**item, 'state': 'running', 'url': '/training', 'text': 'The AI writes your plan…'}
    if said.get('seen') or not _recent(job) or job['args'].get('auto'):         # a plan that Headwind had written again by itself is in the news
        return None
    if _failed(job):
        return {**item, 'state': 'failed', 'text': 'The AI could not write your plan',
                'url': '/training/plan' if job['args'].get('what') == 'draft' else f"/training/plan/{job['args'].get('plan')}"}
    return {**item, 'state': 'done', 'url': f"/training/plan/{said['plan']}", 'text': '✓ Your plan is ready'} if said.get('plan') else None


def seen(db, rider_id):
    """The athlete saw how the last job ended. Commits."""
    job = _latest(db, rider_id)
    if job and job['state'] in ('done', 'failed') and not (job['progress'] or {}).get('seen'):
        jobs.progress(db, job['id'], seen=True)


def start(db, rider_id):
    """What to show an athlete who has no active plan, on the dashboard, the Training page and in the apps: {state ('new', 'writing', 'draft' or
    'failed'), title, text, actions [{label, url}]}, with the main action first. url is a path of the web, because plans are made there only."""
    from services import training_plan, workout_builder
    from services.ai import get_chat
    job, failed = writing(db, rider_id)
    if job:
        return {'state': 'writing', 'title': 'The AI writes your plan', 'text': 'This can take some minutes.',
                'actions': [{'label': 'See the progress', 'url': '/training'}]}
    draft = next(iter(training_plan.plans(db, rider_id, 'draft')), None)
    if draft:
        return {'state': 'draft', 'title': 'Your training plan is ready to read', 'text': f"“{draft['name']}” is a draft. It goes on your calendar when you use it.",
                'actions': [{'label': 'Read the plan', 'url': f"/training/plan/{draft['id']}"}]}
    make = {'label': 'Make a plan', 'url': '/training/plan'}
    if failed:
        return {'state': 'failed', 'title': 'You have no training plan yet', 'text': failed, 'actions': [make]}
    text = 'Write your goals in your own words, for one sport or more, and the AI writes a plan for you.'
    if get_chat() is None:
        text += ' This needs an AI provider, which you set in Settings.'
    if workout_builder.active(db, rider_id):
        return {'state': 'new', 'title': 'Make a training plan', 'text': text, 'actions': [make]}
    return {'state': 'new', 'title': 'Make a training plan', 'text': f'{text} The Workout builder makes strength, calisthenics and flexibility workouts without an AI.',
            'actions': [make, {'label': 'Workout builder', 'url': '/training/builder'}]}


# ── The card on the dashboard ───────────────────────────────────────────────

def card(db, rider_id):
    """{plan, progress, next, is_today, start}: the active plan, and the next workouts (those of today, else the first day that has one in a week),
    for the dashboard. Without an active plan, start has the way to one (start()). None with Training off."""
    from services import training_load, training_plan
    if rider_id is None or not features.on('training', rider_id):
        return None
    today = tz.today()
    until = (today + timedelta(days=7)).isoformat()
    active = next(iter(training_plan.plans(db, rider_id, 'active')), None)
    if not active and not db.execute('SELECT 1 FROM PlannedWorkout WHERE riderId=? AND planId IS NULL AND skipped=0 AND day BETWEEN ? AND ? LIMIT 1',
                                     [rider_id, today.isoformat(), until]).fetchone():
        return {'plan': None, 'progress': None, 'next': [], 'is_today': False, 'start': start(db, rider_id)}      # without the training figures
    th = training_load.rated(db, rider_id)[1] if training_load.ready(db, rider_id) else None
    coming = [w for w in training_plan.workouts(db, rider_id, today.isoformat(), until, th) if not w['skipped']]
    first = [w for w in coming if w['day'] == coming[0]['day']] if coming else []
    return {'plan': active, 'progress': training_plan.progress(db, rider_id, active, th) if active else None, 'next': first,
            'is_today': bool(first) and first[0]['day'] == today.isoformat(), 'start': None if active else start(db, rider_id)}
