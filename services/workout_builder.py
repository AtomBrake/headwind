"""The workout builder: strength, calisthenics and flexibility workouts from the athlete's goals, time, days and equipment (the Workout builder
page, routes/training.py). Fixed rules and the list in services/exercises.py write them, thus it needs no AI, costs nothing and sends nothing.

If the athlete asks for it, the AI selects the exercises of a week (services/workout_ai.py). options['ai'] then has that week (its design), and the
rules here still do the rest (_designed): the time, the progress from week to week, the easy week, and an exercise that the athlete replaced.

A routine (TrainingRoutine) is the answers of the athlete, and an athlete has one at most that is active. Its workouts are ordinary
PlannedWorkout rows with a routineId, on the calendar beside those of a training plan, thus the apps show and record them as any other. refresh()
keeps the next AHEAD days on the calendar, and writes the coming ones again when something changed. One that the athlete edited, moved, skipped
or did is never touched, and one that they deleted does not come back.

How difficult an exercise is, is a step on the ladder of its pattern (_steps): the level that the athlete selected, how they said that
earlier workouts felt, and one step more for each four weeks of workouts that they did. All of it is worked out from the rows each time.

options is the shared shape for what comes later: a coach that also looks at the food (TODO.md) can read the goals, minutes and days there, and the
load and time of each workout from training_plan.workouts."""
import json
from datetime import date, timedelta
from itertools import permutations

from services import exercises, sports, training_plan, tz

GOALS = {'strength': ('Strength', 'Get stronger. Few repetitions of difficult exercises.'),
         'muscle': ('Muscle', 'Build muscle. More repetitions and shorter rests.'),
         'flexibility': ('Flexibility', 'Move better. More stretches in each workout, and mobility days.'),
         'fitness': ('Fitness', 'Train your heart and lungs. Circuits with short rests.'),
         'sport': ('Support for my other sports', 'Stronger legs, hips and core for runs, rides and other sports.')}
LEVELS = {'new': ('New to it', 2), 'some': ('Some experience', 6), 'experienced': ('Experienced', 8)}      # and the step to start on
STYLES = {'body': 'Calisthenics (body weight)', 'mix': 'Calisthenics and weights', 'weights': 'Weights if possible'}
FEELS = {'easy': 'Too easy', 'right': 'Good', 'hard': 'Too hard'}
MINUTES = (10, 75)
MAX_HELD = 20                    # with 8 exercises and their rests, this is training_plan.MAX_STEPS
AHEAD = 28                       # days with workouts on the calendar
BLOCK = 4                        # weeks: three that get a little more difficult, then an easy one
EFFORT = {'new': (5, 7), 'some': (6, 8), 'experienced': (7, 9)}
LONG_S = 5400                    # another workout this long is hard for the legs at any intensity
LEG_FAMILIES = ('ride', 'run', 'walk', 'snow', 'racket')

FOCUS = {                        # title, what it is for, and its patterns in the order of importance. Two after each other are done in turns
    'full': ('Full body', 'All the large muscles', ('squat', 'push', 'hinge', 'pull', 'core', 'press', 'single', 'row')),
    'upper': ('Upper body', 'Chest, back, shoulders and arms', ('push', 'row', 'press', 'pull', 'arms', 'core')),
    'lower': ('Lower body', 'Legs, hips and core', ('single', 'core', 'hinge', 'calf', 'squat', 'core')),
    'push': ('Push', 'Chest, shoulders and triceps', ('push', 'core', 'press', 'core', 'push', 'arms')),
    'legs': ('Legs', 'Thighs, glutes and hamstrings', ('squat', 'core', 'hinge', 'calf', 'single', 'core')),
    'pull': ('Pull', 'Back and biceps', ('pull', 'core', 'row', 'arms', 'back', 'core')),
    'circuit': ('Circuit', 'Heart, lungs and all the large muscles', ('squat', 'cardio', 'push', 'core', 'cardio', 'hinge')),
    'mobility': ('Mobility and core', 'Hips, back and shoulders, with an easy day for the muscles', ('core', 'back')),
}
SPORT_FULL = ('single', 'pull', 'hinge', 'core', 'calf', 'push', 'squat', 'core')
LOADS = {'full': {'legs', 'push', 'pull'}, 'upper': {'push', 'pull'}, 'lower': {'legs'}, 'push': {'push'}, 'legs': {'legs'}, 'pull': {'pull'},
         'circuit': {'legs', 'push'}, 'mobility': set()}
VARIED = ('core', 'back')         # on many days of a week, thus with more exercises to change between
INSTEAD = {'pull': ('row', 'back'), 'row': ('pull', 'back'), 'press': ('push',), 'push': ('press',), 'single': ('squat', 'hinge'), 'squat': ('single', 'hinge')}
WARM_UPS = {'upper': ('arm_circles', 'cat_cow', 'inchworm', 'light_march'), 'lower': ('light_march', 'hip_circles', 'leg_swings', 'cat_cow'),
            'full': ('light_march', 'arm_circles', 'hip_circles', 'inchworm')}
STRETCHES = {'upper': ('doorway_stretch', 'childs_pose', 'thread_needle', 'triceps_stretch', 'cobra', 'downward_dog'),
             'lower': ('hip_flexor_stretch', 'hamstring_stretch', 'figure_four', 'calf_stretch', 'quad_stretch', 'butterfly', 'deep_squat_hold'),
             'full': ('hip_flexor_stretch', 'doorway_stretch', 'hamstring_stretch', 'thread_needle', 'figure_four', 'childs_pose', 'deep_squat_hold',
                      'downward_dog', 'worlds_greatest', 'butterfly', 'spinal_twist', 'cobra', 'calf_stretch', 'triceps_stretch', 'quad_stretch')}
_SIDE = {'push': 'upper', 'pull': 'upper', 'upper': 'upper', 'legs': 'lower', 'lower': 'lower'}


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS TrainingRoutine (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        riderId   INTEGER NOT NULL REFERENCES Rider(id),
        options   TEXT NOT NULL,             -- JSON (clean), with avoid ([exercise id]) and levelFrom (the day the level was selected)
        state     TEXT NOT NULL,             -- active | ended | draft (from the AI, on no calendar yet)
        startDate TEXT NOT NULL,             -- the first day of its first block
        madeTo    TEXT NOT NULL,             -- the last day that got a workout: one missing before it was deleted by the athlete
        createdAt TEXT NOT NULL DEFAULT (datetime('now'))
    )''')


# ── What the athlete wants ──────────────────────────────────────────────────

DEFAULTS = {'goals': ['strength', 'flexibility'], 'style': 'body', 'equipment': [], 'level': 'some', 'minutes': 20, 'days': [0, 1, 2, 3, 4, 5, 6], 'protect': []}


def clean(form):
    """{goals, style, equipment, level, minutes, days (0 Monday), protect} from the fields of the form. ValueError in words."""
    def some(name, of):
        got = form.getlist(name)
        return [k for k in of if k in got]
    out = {'goals': some('goals', GOALS), 'equipment': some('equipment', exercises.EQUIPMENT), 'protect': some('protect', exercises.PROTECT),
           'style': form.get('style'), 'level': form.get('level'), 'days': sorted({int(d) for d in form.getlist('days') if d in tuple('0123456')})}
    if not out['goals']:
        raise ValueError('Select one goal or more.')
    if out['style'] not in STYLES or out['level'] not in LEVELS:
        raise ValueError('Select the type of exercises and your experience.')
    if out['style'] == 'weights' and not set(out['equipment']) & set(exercises.WEIGHTS):
        raise ValueError('Select the weights that you have, or select calisthenics.')
    try:
        out['minutes'] = int(form.get('minutes') or 0)
    except ValueError:
        out['minutes'] = 0
    if not MINUTES[0] <= out['minutes'] <= MINUTES[1]:
        raise ValueError(f'The time for each workout must be from {MINUTES[0]} to {MINUTES[1]} minutes.')
    if not out['days']:
        raise ValueError('Select one day or more.')
    return out


# ── One workout ─────────────────────────────────────────────────────────────

def _pick(pattern, options, steps, used, turn, nth):
    """The exercise for a pattern, or None. turn changes the choice, where there is one: from one workout of a kind to the next in the week, and in a
    new block. nth, the number of the day in the week, does that for the VARIED ones."""
    for p in (pattern, *INSTEAD.get(pattern, ())):
        rung = min(max(steps[p] // 2, 1), exercises.MAX_RUNG)
        can = [e for e in exercises.of(p, options['equipment'], options['protect'], options.get('avoid', ())) if e.rung <= rung and e.id not in used]
        weights = sorted((e for e in can if e.weighted), key=lambda e: -e.rung)[:3]
        body = [e for e in can if not e.weighted]
        top = max((e.rung for e in body), default=0)
        body = [e for e in body if e.rung >= top - (p in VARIED)]
        if options['style'] == 'body' or not weights:
            choice = body
        elif options['style'] == 'weights' or not body:
            choice = weights
        else:
            choice = (weights, body)[(turn + len(used)) % 2]
        if choice:
            return choice[(nth if p in VARIED else turn) % len(choice)]
    return None


def _work(e, options, steps, week):
    """The step of one set: more repetitions or time in each week of a block, and the first figure again in the easy week."""
    share = (week % BLOCK) / 6 if week % BLOCK < BLOCK - 1 else 0
    share += 0.35 if 'muscle' in options['goals'] else 0.5 if 'fitness' in options['goals'] and 'strength' not in options['goals'] else 0
    if not e.weighted:
        share += 0.5 * (steps[e.pattern] % 2) + 0.4 * max(0, steps[e.pattern] // 2 - e.rung)
    return _set(e, options, e.low + (e.high - e.low) * min(share, 1), week)


def _set(e, options, n, week):
    """The step of one set with n repetitions, or n seconds."""
    low, high = EFFORT[options['level']]
    if week % BLOCK == BLOCK - 1:
        low, high = low - 1, high - 1
    out = {'kind': 'work', 'name': exercises.step_name(e), 'exercise': e.id, 'target': {'metric': 'effort', 'low': low, 'high': high}}
    if e.hold:
        step = 10 if e.each_side else 5                      # the same whole time for each side
        return {**out, 'secs': round(n / step) * step}
    return {**out, 'reps': round(n), 'sets': 1, 'rest': 0}


def _secs(steps):
    return training_plan.estimate(steps, 'Strength')['secs']


def _held(ids, options, secs, kind, turn=0):
    """Warm-up movements or stretches that fill approximately this time, one or more."""
    can = [exercises.BY_ID[i] for i in ids]
    can = [e for e in can if exercises.possible(e, options['equipment'], options['protect'], options.get('avoid', ()))]
    can = can[turn % len(can):] + can[:turn % len(can)] if can else []
    out = []
    for e in can * (2 if kind == 'cooldown' else 1):         # a long mobility day does each stretch two times
        if out and (secs < e.low or len(out) == MAX_HELD):
            break
        out.append({'kind': kind, 'name': exercises.step_name(e), 'exercise': e.id, 'secs': e.low})
        secs -= e.low
    for s in out:                                            # what is left makes them longer
        more = min(exercises.BY_ID[s['exercise']].high - s['secs'], max(0, int(secs) // 10 * 10))
        s['secs'], secs = s['secs'] + more, secs - more
    return out


def _blocks(picked, sets, rest, together, even=False):
    """The exercises as repeats, `together` of them in turns, thus one muscle rests while the other works. One alone gets a longer rest, unless even."""
    out = []
    for i in range(0, len(picked), together):
        group = picked[i:i + together]
        pause = [{'kind': 'recovery', 'name': 'Rest', 'secs': rest if even or len(group) > 1 else round(rest * 1.5)}] if rest else []
        out.append({'repeat': sets, 'steps': [s for w in group for s in (w, *map(dict, pause))]})
    return out


def workout(options, focus, steps, week, turn, nth=0):
    """{sport, title, why, steps} for one day. steps: {pattern: where the athlete is on its ladder}. week: of the routine, from 0."""
    title, purpose, patterns = FOCUS[focus]
    goals, total, easy = set(options['goals']), options['minutes'] * 60, week % BLOCK == BLOCK - 1
    if 'sport' in goals and focus == 'full':
        patterns = SPORT_FULL
    side = _SIDE.get(focus, 'full')
    warm = _held(WARM_UPS[side], options, min(300, max(60, total * 0.12)), 'warmup')
    share = 0.7 if focus == 'mobility' else 0.25 if 'flexibility' in goals else 0.1
    if focus == 'mobility' and not goals & {'strength', 'muscle', 'sport', 'fitness'}:
        title, purpose, patterns, share = 'Mobility', 'Hips, back and shoulders', (), 1
    cool = _held(STRETCHES[side], options, max(60, (total - _secs(warm)) * share), 'cooldown', turn * 4 if side == 'full' else turn)
    used, picked = set(), []
    for p in patterns:
        e = _pick(p, options, steps, used, turn, nth)
        if e:
            used.add(e.id)
            picked.append(_work(e, options, steps, week))
    room = total - _secs(warm) - _secs(cool)
    circuit = focus == 'circuit'
    rest = 15 if circuit else 30 if focus == 'mobility' else 40 if 'muscle' in goals or total < 1500 else 60
    if options['level'] == 'new' and circuit:
        rest = 25
    main, least = [], 3 if total >= 1800 and not circuit else 2
    for n in range(len(picked), 0, -1):                      # as many exercises as there is time for, then as many sets
        fits = [s for s in range(least, 7 if circuit else 5) if _secs(_blocks(picked[:n], s, rest, n if circuit else 2)) <= room]
        if fits or n <= 2:
            sets = max(fits, default=1)
            if easy and sets > 1:
                sets -= 1
            main = _blocks(picked[:n], sets, rest, n if circuit else 2)
            break
    return _finish(options, title, purpose, 'HIIT' if circuit else 'Strength', warm, main, cool, week)


def _finish(options, title, purpose, sport, warm, main, cool, week):
    """The workout from its parts, with what the athlete must know as `why`."""
    why, easy = f'{purpose}. ', week % BLOCK == BLOCK - 1
    if main:
        spare = {'new': '3 or 4', 'some': '2 to 4', 'experienced': '1 to 3'}[options['level']]
        why += f"This is week {week % BLOCK + 1} of {BLOCK}{', the easy one' if easy else ''}. "
        why += f'Stop each set when you could do {spare} more repetitions.'
        if any(exercises.BY_ID[s['exercise']].weighted for b in main for s in b['steps'] if 'exercise' in s):
            why += ' Select a weight that agrees with this.'
    else:
        why += 'Breathe slowly, and stop before it hurts.'
    return {'sport': sport, 'title': title, 'why': why, 'steps': training_plan.clean_steps(warm + main + cool)}


# ── A workout that the AI designed ──────────────────────────────────────────

def _today_as(x, options, steps, base, used):
    """(exercise, amount) for one exercise of a design, now. base: the steps when the AI made it. An athlete who is two steps further gets the next
    exercise of the ladder, and one step is more repetitions. None if nothing can replace an exercise that the athlete does not want."""
    e = exercises.BY_ID.get(x['id'])
    if e is None:
        return None
    if not exercises.possible(e, options['equipment'], options['protect'], options.get('avoid', ())):
        e = _pick(e.pattern, options, steps, used, 0, 0)
        return (e, e.low) if e else None
    more, amount = steps[e.pattern] - base.get(e.pattern, steps[e.pattern]), x['amount']
    if e.weighted:                                           # the athlete selects the weight, thus the exercise stays
        return e, amount
    rungs = int(more / 2)
    if rungs:
        can = [o for o in exercises.of(e.pattern, options['equipment'], options['protect'], options.get('avoid', ()))
               if not o.weighted and o.id not in used and (0 < o.rung - e.rung <= rungs or rungs <= o.rung - e.rung < 0)]
        if can:
            new = max(can, key=lambda o: abs(o.rung - e.rung))
            more -= 2 * (new.rung - e.rung)
            e, amount = new, new.low
    return e, min(max(amount + 0.4 * (e.high - e.low) * more, e.low / 2), e.high * 2)


def _designed(options, d, steps, week):
    """The workout of a day that the AI designed (workout_ai.check). The sets, and at last the exercises, agree with the time of the athlete."""
    total, base, easy = options['minutes'] * 60, options['ai']['steps'], week % BLOCK == BLOCK - 1
    warm_s = min(300, max(60, total * 0.12))
    warm = _held(d['warmup'], options, warm_s, 'warmup') or _held(WARM_UPS['full'], options, warm_s, 'warmup')
    blocks, used = [], {x['id'] for b in d['blocks'] for x in b['exercises']}
    for b in d['blocks']:
        work = []
        for x in b['exercises']:
            if got := _today_as(x, options, steps, base, used):
                e, amount = got
                used.add(e.id)
                share = 0 if easy else (week % BLOCK) / 6    # as _work: a little more in each week, then the first figure again
                work.append(_set(e, options, amount + (e.high - e.low) * share, week))
        if work:
            blocks.append({'sets': b['sets'], 'most': min(b['sets'] + 2, 8), 'rest': b['rest'], 'work': work})

    def main():
        return [s for b in blocks for s in _blocks(b['work'], b['sets'], b['rest'], len(b['work']), even=True)]
    share = 0.7 if d['kind'] == 'mobility' else 0.25 if 'flexibility' in options['goals'] else 0.1
    room = (total - _secs(warm)) * (1 - share)
    while blocks and _secs(main()) > room:
        big = max(reversed(blocks), key=lambda b: b['sets'])
        if big['sets'] > 2:
            big['sets'] -= 1
        elif sum(len(b['work']) for b in blocks) > 1:        # the last ones are the least important
            blocks[-1]['work'].pop()
            blocks = [b for b in blocks if b['work']]
        elif big['sets'] > 1:
            big['sets'] -= 1
        else:
            break
    while blocks and _secs(main()) < 0.8 * room:
        small = min((b for b in blocks if b['sets'] < b['most']), key=lambda b: b['sets'], default=None)
        if small is None:
            break
        small['sets'] += 1
        if _secs(main()) > room:
            small['sets'] -= 1
            break
    left = total - _secs(warm) - (_secs(main()) if blocks else 0)
    if easy:
        for b in blocks:
            b['sets'] = max(1, b['sets'] - 1)
    cool = _held([*d['stretches'] * 2, *(i for i in STRETCHES['full'] if i not in d['stretches'])], options, max(60, left), 'cooldown')
    return _finish(options, d['title'], d['why'].rstrip('.'), 'HIIT' if d['kind'] == 'circuit' else 'Strength', warm, main() if blocks else [], cool, week)


_MUSCLES = {'squat': 'legs', 'hinge': 'legs', 'single': 'legs', 'push': 'push', 'press': 'push', 'pull': 'pull', 'row': 'pull'}


def _design_loads(d):
    """As LOADS, for a day that the AI designed."""
    patterns = {exercises.BY_ID[x['id']].pattern for b in d['blocks'] for x in b['exercises'] if x['id'] in exercises.BY_ID}
    return {_MUSCLES[p] for p in patterns if p in _MUSCLES}


# ── The week ────────────────────────────────────────────────────────────────

def _side_by_side(days):
    return any((d + 1) % 7 in days for d in days)


def focuses(options):
    """What each training day of a week is for, in their sequence. No two days after each other train the same muscles hard."""
    n, goals, close = len(options['days']), set(options['goals']), _side_by_side(options['days'])
    if not goals & {'strength', 'muscle', 'sport'}:
        turns = [f for f, g in (('circuit', 'fitness'), ('mobility', 'flexibility')) if g in goals]
        if turns == ['circuit'] and close:
            turns.append('mobility')
        return [turns[i % len(turns)] for i in range(n)]
    if n <= 3 and not close:
        out = ['full'] * n
        if 'fitness' in goals and n > 1:
            out[-1] = 'circuit'
        return out
    out = {2: ['upper', 'lower'], 3: ['push', 'legs', 'pull'], 4: ['upper', 'lower', 'upper', 'lower'], 5: ['upper', 'lower', 'mobility', 'upper', 'lower'],
           6: ['push', 'legs', 'pull', 'mobility', 'upper', 'lower'], 7: ['push', 'legs', 'pull', 'mobility', 'upper', 'lower', 'mobility']}[n]
    if 'fitness' in goals and 'mobility' in out:
        out[out.index('mobility')] = 'circuit'
    return out


def _cost(days, order, hard, loads=LOADS, close=3):
    """How badly the days of a week fit: leg work on the day before or on the day of hard work for the legs, and (close) the same muscles two days
    after each other."""
    cost = 0
    for i, (d, f) in enumerate(zip(days, order)):
        if 'legs' in loads[f]:
            cost += 10 * (d + timedelta(days=1) in hard) + 5 * (d in hard)
        if i + 1 < len(days) and (days[i + 1] - d).days == 1:
            cost += close * len(loads[f] & loads[order[i + 1]])
    return cost


def arrange(days, order, hard, loads=LOADS, close=3):
    """The focuses of a week on its days, thus the legs are fresh for the hard workouts of other sports. A day that still does not fit gets work for the
    upper body, or an easy one."""
    if _cost(days, order, hard, loads, close):
        order = min(dict.fromkeys(permutations(order)), key=lambda o: _cost(days, o, hard, loads, close))
    out = list(order)
    for i, d in enumerate(days):
        if 'legs' in loads[out[i]] and d + timedelta(days=1) in hard:
            near = {f for j in (i - 1, i + 1) if 0 <= j < len(days) and abs((days[j] - d).days) == 1 for f in loads[out[j]]}
            out[i] = 'mobility' if near & {'push', 'pull'} else 'upper'
    return out


def schedule(options, start, first, last, steps, hard=()):
    """{day: workout} from first to last. start is the first day of the routine: its blocks of four weeks count from the Monday of that week.
    From a Thursday on, the first days are extra ones, in week 1 with the week after them."""
    order, out, loads, close = focuses(options), {}, LOADS, 3
    ai = {f'ai{i}': d for i, d in enumerate(options['ai']['days'])} if options.get('ai') else {}
    if ai:                                                   # its days stay in their sequence, unless a hard day of another sport is in the way
        order, loads, close = list(ai), {**LOADS, **{k: _design_loads(d) for k, d in ai.items()}}, 0
    monday = start - timedelta(days=start.weekday())
    week, late = (first - monday).days // 7, start.weekday() >= 3
    while (begin := monday + timedelta(days=7 * week)) <= last:
        days = [begin + timedelta(days=d) for d in options['days']]
        seen, nth = {}, max(0, week - late)
        for i, (d, f) in enumerate(zip(days, arrange(days, order, set(hard), loads, close))):
            seen[f] = seen.get(f, -1) + 1
            if first <= d <= last:
                out[d.isoformat()] = _designed(options, ai[f], steps, nth) if f in ai else workout(options, f, steps, nth, nth // BLOCK + seen[f], nth // BLOCK + i)
        week += 1
    return out


# ── The routine of an athlete ───────────────────────────────────────────────

def active(db, rider_id):
    r = db.execute("SELECT * FROM TrainingRoutine WHERE riderId=? AND state='active' ORDER BY id DESC LIMIT 1", [rider_id]).fetchone()
    return dict(r, options=json.loads(r['options'])) if r else None


def _rows(db, rider_id, routine_id, since, until):
    return [w for w in training_plan.workouts(db, rider_id, since, until) if w['routineId'] == routine_id]


def _steps(db, rider_id, options, routine_id=None):
    """{pattern: the step on its ladder} for this athlete now."""
    base = LEVELS[options['level']][1]
    steps = {e.pattern: base for e in exercises.BY_ID.values()}
    if routine_id is None:
        return steps
    done = [w for w in _rows(db, rider_id, routine_id, options['levelFrom'], tz.today().isoformat()) if w['status'] in ('done', 'partly')]
    more = len(done) // (BLOCK * len(options['days']))
    for p in steps:
        steps[p] += more
    for w in done:
        by = {'easy': 1, 'hard': -1}.get(w['feel'], 0)
        for p in {e.pattern for e in exercises.guide(w['steps'])}:
            steps[p] += by
    return {p: min(max(n, 2), 2 * exercises.MAX_RUNG + 1) for p, n in steps.items()}


def _hard_days(db, rider_id, first, last):
    """The days with a planned workout of another sport that needs fresh legs."""
    return {date.fromisoformat(w['day']) for w in training_plan.workouts(db, rider_id, first.isoformat(), (last + timedelta(days=1)).isoformat())
            if w['routineId'] is None and not w['skipped'] and sports.family(w['sport']) in LEG_FAMILIES and (w['hard'] or w['secs'] >= LONG_S)}


def preview(db, rider_id, options):
    """[{day, ...workout}] of the first 7 days, with nothing saved."""
    r = active(db, rider_id)
    options, today = _carry(options, r), tz.today()
    last = today + timedelta(days=6)
    got = schedule(options, today, today, last, _steps(db, rider_id, options, r['id'] if r else None), _hard_days(db, rider_id, today, last))
    return [{'day': d, **w, 'secs': _secs(w['steps'])} for d, w in got.items()]


def _carry(options, r):
    """New answers, with what the athlete said before: the exercises to avoid, and the day from which results count."""
    old = r['options'] if r else {}
    return {**options, 'avoid': old.get('avoid', []),
            'levelFrom': old['levelFrom'] if old.get('level') == options['level'] else tz.today().isoformat()}


def save(db, rider_id, options):
    """Start a routine, or change the active one, and put its workouts on the calendar. Does not commit."""
    r, today = active(db, rider_id), tz.today()
    options = _carry(options, r)
    if options.get('ai'):                                    # the progress of the athlete counts from here
        options['ai'] = {**options['ai'], 'steps': _steps(db, rider_id, options, r['id'] if r else None)}
    text, start, made = json.dumps(options), today.isoformat(), (today - timedelta(days=1)).isoformat()
    if r:
        _clear(db, rider_id, r['id'])
        db.execute('UPDATE TrainingRoutine SET options=?, madeTo=? WHERE id=?', [text, made, r['id']])
    else:
        db.execute("INSERT INTO TrainingRoutine (riderId, options, state, startDate, madeTo) VALUES (?,?,'active',?,?)", [rider_id, text, start, made])
    refresh(db, rider_id, today=True)


def without_ai(db, rider_id):
    """Let the rules select the exercises again. Does not commit."""
    if r := active(db, rider_id):
        save(db, rider_id, {k: v for k, v in r['options'].items() if k != 'ai'})


def _untouched(w):
    return not (w['keep'] or w['was'] or w['skipped'] or w['feel'] or w['activityId']) and w['status'] in ('today', 'planned')


def _clear(db, rider_id, routine_id):
    for w in _rows(db, rider_id, routine_id, tz.today().isoformat(), '9999-12-31'):
        if _untouched(w):
            db.execute('DELETE FROM PlannedWorkout WHERE id=?', [w['id']])


def refresh(db, rider_id, today=False):
    """Bring the coming workouts of the active routine up to date, from tomorrow on, or from today when the athlete asked for the change. A
    workout keeps its id. Does not commit."""
    r = active(db, rider_id)
    if not r:
        return
    first = tz.today() + timedelta(days=0 if today else 1)
    last, made = tz.today() + timedelta(days=AHEAD - 1), date.fromisoformat(r['madeTo'])
    first = min(first, max(made + timedelta(days=1), tz.today()))      # today too, when nothing has made it yet
    new = schedule(r['options'], date.fromisoformat(r['startDate']), first, last, _steps(db, rider_id, r['options'], r['id']), _hard_days(db, rider_id, first, last))
    have = {}
    for w in _rows(db, rider_id, r['id'], first.isoformat(), last.isoformat()):
        have.setdefault(w['day'], []).append(w)
    for day, w in new.items():
        old = have.get(day)
        if not old:
            if day > r['madeTo']:
                wid = training_plan.add(db, rider_id, {'day': day, 'important': 0, **w})
                db.execute('UPDATE PlannedWorkout SET routineId=? WHERE id=?', [r['id'], wid])
        elif len(old) == 1 and _untouched(old[0]) and any(old[0][k] != w[k] for k in w):
            db.execute('UPDATE PlannedWorkout SET sport=?, title=?, why=?, steps=? WHERE id=?', [w['sport'], w['title'], w['why'], json.dumps(w['steps']), old[0]['id']])
    db.execute('UPDATE TrainingRoutine SET madeTo=MAX(madeTo, ?) WHERE id=?', [last.isoformat(), r['id']])


def run(db):
    """Each quarter of an hour, in the worker: the days that have come into reach. Commits."""
    last = (tz.today() + timedelta(days=AHEAD - 1)).isoformat()
    for r in db.execute("SELECT riderId FROM TrainingRoutine WHERE state='active' AND madeTo < ?", [last]).fetchall():
        refresh(db, r['riderId'])
        db.commit()


def end(db, rider_id):
    """Stop the routine. What was done, and what the athlete changed by hand, stays on the calendar. Does not commit."""
    r = active(db, rider_id)
    if r:
        _clear(db, rider_id, r['id'])
        db.execute("UPDATE TrainingRoutine SET state='ended' WHERE id=?", [r['id']])


def avoid(db, rider_id, exercise_id, again=False):
    """Never give an exercise, or (again) permit it. ValueError when there is no routine or no such exercise. Does not commit."""
    r = active(db, rider_id)
    if not r or exercise_id not in exercises.BY_ID:
        raise ValueError('Headwind cannot change this exercise.')
    left = [i for i in r['options']['avoid'] if i != exercise_id] + ([] if again else [exercise_id])
    db.execute('UPDATE TrainingRoutine SET options=? WHERE id=?', [json.dumps({**r['options'], 'avoid': left}), r['id']])
    refresh(db, rider_id, today=True)


def felt(db, rider_id, wid, feel):
    """How a workout was, for the ones after it. Does not commit."""
    if feel not in FEELS:
        raise ValueError('Select how the workout was.')
    db.execute('UPDATE PlannedWorkout SET feel=? WHERE id=? AND riderId=?', [feel, wid, rider_id])
    refresh(db, rider_id)


def summary(options):
    """The answers in words, for the page."""
    n, kit = len(options['days']), [exercises.EQUIPMENT[k] for k in options['equipment']]
    return {'ai': options.get('ai'), 'goals': ', '.join(GOALS[g][0] for g in options['goals']), 'time': f"{options['minutes']} minutes, " + ('each day' if n == 7 else f"{n} day{'' if n == 1 else 's'} each week"),
            'style': STYLES[options['style']], 'equipment': ', '.join(kit) or 'None', 'level': LEVELS[options['level']][0],
            'protect': ', '.join(exercises.PROTECT[p] for p in options['protect']), 'avoid': [exercises.BY_ID[i] for i in options.get('avoid', []) if i in exercises.BY_ID]}


def prompt(db, rider_id):
    """What the AI that writes a training plan gets about the routine: a sentence, or ''."""
    r = active(db, rider_id)
    if not r:
        return ''
    names = [('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')[d] for d in r['options']['days']]
    return (f"The athlete also does strength and flexibility workouts of {r['options']['minutes']} minutes from a separate routine, on {', '.join(names)}. "
            'Headwind plans them around your hard sessions and they do not count in the permitted hours. Do not add strength sessions, unless the goal asks for a specific lift.')


def exercise_list(db, rider_id):
    """What the AI that writes a training plan gets for its strength workouts: the names that Headwind knows. An active routine says what equipment
    the athlete has and which parts they protect. Without one, the exercises with equipment say what they need."""
    r = active(db, rider_id)
    o = r['options'] if r else {'equipment': list(exercises.EQUIPMENT), 'protect': []}
    can = [e for e in exercises.BY_ID.values() if exercises.possible(e, o['equipment'], o['protect'], o.get('avoid', ()))]
    names = '; '.join(e.name + (f" ({' + '.join(w.replace('|', ' or ') for w in e.needs)})" if e.needs and not r else '') for e in can)
    return (f'Exercises for strength workouts, by their exact names: {names}.\n'
            'In a workout of the sport Strength, make one step for each exercise, with its exact name from this list as "name" and with "reps" and "sets", or "secs" for a hold. '
            + ('' if r else 'The text in brackets is the equipment. Use an exercise with equipment only if the goal says that the athlete has it, or trains in a gym.'))


def nothing_to_pull(options):
    """Whether the athlete has nothing for a real pull: the exercises for the back are then easy ones on the floor."""
    return not any(exercises.of(p, options['equipment'], options['protect']) for p in ('pull', 'row'))


def set_up(options):
    """A form with nothing in it yet starts with these."""
    return {**DEFAULTS, **(options or {})}
