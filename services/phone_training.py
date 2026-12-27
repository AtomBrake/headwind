"""The Training page for the phone and the Watch (GET /api/v1/training and its changes, routes/api_v1.py): this week and the next, as
services/training_plan.py and training_load.py have them. The server works out the targets of each step for the day of the workout, so an app
needs no threshold and no rule of its own."""
from datetime import timedelta

from services import exercises, periods, plan_progress, training_load, training_plan, tz

WEEKS = 2
STATUS = {'done': 'Done', 'partly': 'Partly done', 'missed': 'Missed', 'skipped': 'Skipped', 'today': 'Today', 'planned': 'Planned'}
UNITS = {'power': 'W', 'hr': 'bpm', 'pace': 'm/s'}


def figures(db, rid):
    """(rows, thresholds, the latest day of form), or (None, None, None) while a job makes the training figures."""
    if not training_load.ready(db, rid):
        return None, None, None
    rows, th = training_load.rated(db, rid)
    days = training_load.form_series(rows)
    return rows, th, days[-1] if days else None


def page(db, rid):
    """{pending, form, plan, start, suggestions, weeks}. pending is True while Headwind makes the load of past activities: then form is None, and the
    targets are shares of a threshold. weeks: this one and the next, [{start, end, title, planned_load, done_load, other, workouts: [workout()]}].
    start: without an active plan, the words and the links to make one (plan_progress.start), else None.
    other: a sentence about the training of this week that was not planned, or None."""
    rows, th, form = figures(db, rid)
    today = tz.today()
    first = today - timedelta(days=(today.weekday() - periods.for_request().week_start) % 7)
    last = first + timedelta(days=7 * WEEKS - 1)
    planned = training_plan.workouts(db, rid, first.isoformat(), last.isoformat(), th)
    weeks = []
    for n in range(WEEKS):
        a, b = (first + timedelta(days=7 * n + k) for k in (0, 6))
        a, b = a.isoformat(), b.isoformat()
        mine = [w for w in planned if a <= w['day'] <= b]
        weeks.append({'start': a, 'end': b, 'title': ('This week', 'Next week')[n], 'workouts': [workout(w, th) for w in mine],
                      'planned_load': sum(w['load'] for w in mine if not w['skipped']),
                      'done_load': round(sum(r['load'] for r in rows if a <= r['day'] <= b)) if rows is not None else None,
                      'other': training_plan.other_training(db, rid) if n == 0 else None})
    active = next(iter(training_plan.plans(db, rid, 'active')), None)
    how = training_plan.progress(db, rid, active, th) if active else None
    return {'pending': rows is None, 'today': today.isoformat(), 'weeks': weeks,
            'form': {**{k: round(form[k]) for k in ('fitness', 'fatigue', 'form')}, 'words': training_load.form_words(form)} if form else None,
            'plan': {'id': active['id'], 'name': active['name'], 'days_left': how['days_left'], 'due': how['due'], 'done': how['done'],
                     'goals': [_goal(g) for g in how['goals']]} if active else None,
            'start': None if active else plan_progress.start(db, rid),
            'suggestions': training_plan.suggestions(db, rid, th, form)}


def _goal(g):
    """A goal of the plan: {text, days (until its date, None without one), lines: [{label, text, hint, pct}]} (plan_progress.lines), with the
    weight as one more line."""
    w = g.get('weight')
    weight = [{'label': 'Weight', 'text': (f"{w['now']}. " if w['now'] else '') + f"Your target is {w['target']}.", 'hint': None, 'pct': None}] if w else []
    return {'text': g['text'], 'days': g['days'], 'lines': g['lines'] + weight}


def workout(w, th):
    """One row of training_plan.workouts. outline is its steps to read, with a repeat as one line. steps is each step in the sequence to do
    them, for the recording (_step). exercises is how to do each exercise in it, one time: [{id, name, muscles, how}]."""
    a = w['activity']
    return {'id': w['id'], 'day': w['day'], 'sport': w['sport'], 'sport_label': w['sport_label'], 'title': w['title'], 'why': w['why'],
            'important': bool(w['important']), 'hard': w['hard'], 'secs': w['secs'], 'metres': w['metres'], 'load': w['load'],
            'status': w['status'], 'status_text': STATUS[w['status']], 'skipped': bool(w['skipped']), 'changed': w['changed'],
            'can_undo': w['was'] is not None, 'activity': {'id': str(a['id']), 'name': a['name'], 'secs': a['secs']} if a else None,
            'outline': training_plan.describe(w['steps'], th, w['day']),
            'steps': [_step(s, n, of, w['sport'], th, w['day']) for s, n, of in _one_by_one(w['steps'])],
            'exercises': [{'id': e.id, 'name': e.name, 'muscles': e.muscles, 'how': e.how} for e in exercises.guide(w['steps'])]}


def _one_by_one(steps):
    """[(step, number, of)]: the repeats written out, and also the sets of a step, with their rests. number and of: which time it is, or None."""
    out = []
    for s in steps:
        times = s.get('repeat', 1)
        for n in range(1, times + 1):
            for x in s.get('steps', [s]):
                sets = x.get('sets', 1)
                for k in range(1, sets + 1):
                    # Sets in a repeat count through all of it
                    out.append(({**x, 'sets': 1, 'rest': 0} if 'reps' in x else x, (n - 1) * sets + k, times * sets))
                    if 'reps' in x and (rest := x.get('rest', training_plan.REST_S if sets > 1 else 0)):
                        out.append(({'kind': 'recovery', 'name': 'Rest', 'secs': rest}, k, 1))
    if len(out) > 1 and out[-1][0].get('name') == 'Rest':   # nothing comes after it
        out.pop()
    return [(s, n, of) if of > 1 else (s, None, None) for s, n, of in out]


def _step(s, n, of, sport, th, day):
    """{kind, label, text, amount, round, secs, metres, reps, about_secs, halfway, exercise, target}. One of secs, metres and reps is not None.
    text is the amount and the target in words, and amount is without the target. round is 'Set 2 of 3' or None. about_secs is how long the step
    takes, an estimate if it has no secs. halfway: change sides in the middle of its time. exercise: an id in the exercises of the workout, or
    None. target is None, or {metric ('power', 'hr', 'pace' or 'effort'), text, low, high, unit}: low and high in unit (W, bpm or m/s) on the
    day of the workout, or all three None for an effort and for a threshold that Headwind does not know. It has the two limits or none."""
    [line] = training_plan.describe([s], th, day)
    [bare] = training_plan.describe([{k: v for k, v in s.items() if k != 'target'}], th, day)
    t = s.get('target')
    r = training_plan.target_range(t, th, day) if t else None
    places = 3 if t and t['metric'] == 'pace' else None
    known = exercises.BY_ID.get(s.get('exercise'))
    return {'kind': s['kind'], 'label': line['label'], 'text': line['text'], 'amount': bare['text'],
            'round': f"{'Set ' if known or 'reps' in s else ''}{n} of {of}" if n and s['kind'] != 'recovery' else None,
            'secs': s.get('secs'), 'metres': s.get('metres'), 'reps': s.get('reps'),
            'about_secs': training_plan.estimate([s], sport, th, day)['secs'],
            'halfway': bool(known and known.hold and known.each_side and 'secs' in s), 'exercise': known.id if known else None,
            'target': {'metric': t['metric'], 'text': training_plan.target_text(t, th, day), 'unit': UNITS.get(t['metric']) if r else None,
                       'low': round(r[0], places) if r else None, 'high': round(r[1], places) if r else None} if t else None}
