"""The AI in the workout builder (services/workout_builder.py), for an athlete who asks for it: it selects the exercises of one week, from the answers
of the athlete and what they write in their own words. Without it, the fixed rules do this.

The AI sends a design and not finished workouts: for each training day, exercises from the list (services/exercises.py) with sets, an amount and
a rest. check() refuses all other exercises, and those that need equipment that the athlete does not have or that load a part that they protect.
workout_builder._designed then makes the workouts from it, with the same steps as the rules make. Thus the time, the progress, Replace and "How was
it?" work as before, and the apps and the pictures of the exercises need nothing special. One answer of the AI is sufficient for all the weeks.

A design is first a draft: a TrainingRoutine with the state draft, on no calendar until the athlete uses it. Its options are the answers, with
ai = {words, summary, days, at, steps}. days is the design, in the shape of _SYSTEM. steps is where the athlete was on each ladder at that moment."""
import json
import logging
from datetime import timedelta

from services import exercises, jobs, sports, training_plan, tz, workout_builder

log = logging.getLogger(__name__)

JOB = 'workout_ai'
KINDS = ('strength', 'circuit', 'mobility')
MAX_WORDS = 1000
MAX_EXERCISES, MAX_HELD = 8, 4   # of the main part and of the warm-up: with their rests and the stretches, this is training_plan.MAX_STEPS
MAX_STRETCHES = 12
LEAST_WORK = 0.4                 # of the time, for the main part of a day that is not for mobility
DAY_NAMES = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

_SYSTEM = '''You are an experienced strength, calisthenics and mobility coach. You design one training week as JSON. You answer with one JSON object and nothing else.

Rules for a good week:
- Use only the exercises in the list, by their id. The list has only exercises that agree with the athlete's equipment and the parts of the body that they protect.
- Select exercises near the level of the athlete. Do not train the same muscles hard on two days after each other. Balance pushes with pulls, and squats with hinges, unless the athlete asks for something else.
- Put the most important exercises first. Headwind removes sets, and then the last exercises, if a day is too long for the permitted time.
- The athlete repeats this week. Headwind increases the repetitions from week to week, makes each fourth week easier, and changes to more difficult exercises when the athlete is ready. Do not plan this yourself.
- If the athlete has other sports, keep heavy leg work away from the days of their hard sessions and from the day before.
- If a wish is not safe or not possible with the list, do what is possible and say so in "summary". Do not give medical advice.

The JSON object:
{"summary": 1 to 3 sentences to the athlete on what this week does for them, "days": [one day for EACH training day, in the sequence of the request]}
A day: {"title": 1 to 4 words, "why": one short sentence on its purpose, "kind": "strength" | "circuit" | "mobility", "warmup": [1 to 4 ids], "blocks": [blocks], "stretches": [2 to 8 ids]}
A block: {"sets": 1 to 6, "rest": seconds of rest after each exercise (0 to 240), "exercises": [{"id": an id, "amount": number}]}
The athlete does the exercises of a block in turns, one set of each, then starts again. Use blocks of two exercises for different muscles, blocks of one for a very hard exercise, and one large block for a circuit.
"amount" is the repetitions of one set (for each side, if the exercise is for each side), or the seconds of one set for a timed exercise (for the two sides together). Stay near the usual amount in the list.
A day has 1 to 8 exercises in its blocks in total. Only a mobility day can have no blocks. Warm-up ids come from the pattern warm, and stretches from the pattern stretch. Never put these two patterns in a block.
Write all text in simple British English, in the second person.'''


# ── What the AI gets ────────────────────────────────────────────────────────

def _permitted(options, steps):
    """{id: exercise} that the AI can use: possible for the athlete, and not much too difficult."""
    return {e.id: e for e in exercises.BY_ID.values() if exercises.possible(e, options['equipment'], options['protect'], options.get('avoid', ()))
            and (e.weighted or e.pattern in ('warm', 'stretch') or e.rung <= steps[e.pattern] // 2 + 2)}


def _list(permitted):
    lines = ['The exercises (id | name | pattern | muscles | level 1 to 6 | usual amount):']
    for e in permitted.values():
        sides = (' in total for the two sides' if e.hold else ' for each side') if e.each_side else ''
        amount = f"{e.low}-{e.high} {'seconds' if e.hold else 'repetitions'}{sides}"
        lines.append(f"{e.id} | {e.name} | {e.pattern} | {e.muscles} | {'with a weight' if e.weighted else e.rung} | {amount}")
    return '\n'.join(lines)


def _other_training(db, rider_id):
    """The other sports of the athlete, in lines for the prompt: what they did in 6 weeks, and the hard planned days of the next 4."""
    today = tz.today()
    count = {}
    for r in db.execute('SELECT sportType, COUNT(*) AS n FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? GROUP BY sportType ORDER BY n DESC',
                        [rider_id, (today - timedelta(days=41)).isoformat(), today.isoformat()]):
        if sports.family(r['sportType']) != 'gym':
            count[sports.label(r['sportType'])] = r['n']
    hard = {}
    for d in workout_builder._hard_days(db, rider_id, today, today + timedelta(days=27)):
        hard[d.weekday()] = hard.get(d.weekday(), 0) + 1
    out = 'Other sports in the last 6 weeks: ' + (', '.join(f"{name} {n} time{'' if n == 1 else 's'}" for name, n in count.items()) or 'none') + '.'
    if hard:
        out += ' Hard sessions of other sports that are planned in the next 4 weeks: ' + ', '.join(f'{DAY_NAMES[d]} ({n})' for d, n in sorted(hard.items())) + '.'
    return out


def _went(db, rider_id, routine):
    """How the last workouts of the routine went, or ''."""
    today = tz.today()
    rows = [w for w in workout_builder._rows(db, rider_id, routine['id'], (today - timedelta(days=27)).isoformat(), today.isoformat())
            if w['status'] != 'today'] if routine else []
    if not rows:
        return ''
    return 'The last workouts, and what the athlete said about them:\n' + '\n'.join(
        f"  {w['day']} {w['title']}: {w['status']}" + (f", {workout_builder.FEELS[w['feel']].lower()}" if w['feel'] in workout_builder.FEELS else '') for w in rows[-14:])


def _prompt(db, rider_id, options, steps, permitted, routine, words, week=None):
    levels = ', '.join(f'{p} {min(max(steps[p] // 2, 1), exercises.MAX_RUNG)}' for p in dict.fromkeys(e.pattern for e in permitted.values()) if p not in ('warm', 'stretch'))
    parts = [f"Goals: {', '.join(f'{workout_builder.GOALS[g][0]} ({workout_builder.GOALS[g][1]})' for g in options['goals'])}",
             f"Type of exercises: {workout_builder.STYLES[options['style']]}. Experience: {workout_builder.LEVELS[options['level']][0]}.",
             f"Level of the athlete now, for each pattern: {levels}.",
             f"Training days, {len(options['days'])} in total: {', '.join(DAY_NAMES[d] for d in options['days'])}.",
             f"Time for each day: {options['minutes']} minutes, with the warm-up and the stretches.",
             _other_training(db, rider_id), _went(db, rider_id, routine), _list(permitted)]
    if week:
        parts.append(f'The week of the athlete now, in the same shape: {json.dumps(week)}')
        parts.append(f'The athlete asks for this change: """{words}"""\nSend the full week again with this change, and keep the rest as it is.')
    elif words:
        parts.append(f'What the athlete wants, in their own words: """{words}"""\nDesign the week.')
    else:
        parts.append('Design the week.')
    return '\n\n'.join(p for p in parts if p)


def _as_design(w):
    """A workout that the rules made, in the shape of a design, thus the AI can change it."""
    def ids(kind):
        return list(dict.fromkeys(s['exercise'] for s in w['steps'] if s.get('kind') == kind and s.get('exercise')))
    blocks = [{'sets': s['repeat'], 'rest': next((x['secs'] for x in s['steps'] if x['kind'] == 'recovery'), 0),
               'exercises': [{'id': x['exercise'], 'amount': x.get('reps') or x['secs']} for x in s['steps'] if x.get('exercise')]} for s in w['steps'] if 'repeat' in s]
    kind = 'circuit' if w['sport'] == 'HIIT' else 'strength' if workout_builder._design_loads({'blocks': blocks}) else 'mobility'
    return {'title': w['title'], 'why': w['why'].split('. ')[0] + '.', 'kind': kind, 'warmup': ids('warmup'), 'blocks': blocks, 'stretches': ids('cooldown')}


def week_of(options, steps):
    """The design that the athlete has now: from the AI, or the first week of the rules in the same shape."""
    if options.get('ai'):
        return options['ai']['days']
    monday = tz.today() - timedelta(days=tz.today().weekday())
    return [_as_design(w) for w in workout_builder.schedule(options, monday, monday, monday + timedelta(days=6), steps).values()]


# ── What the AI answers ─────────────────────────────────────────────────────

def _text(v, most):
    return ' '.join(str(v or '').split())[:most]


def _whole(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ValueError(f'{what} must be a number from {lo} to {hi}.')
    return round(v)


def _exercise(v, permitted):
    known = exercises.BY_ID.get(v) if isinstance(v, str) else None
    known = known or exercises.find(v)                      # some models write the name
    if known is None:
        raise ValueError(f'{str(v)[:40]!r} is not in the list of exercises.')
    if known.id not in permitted:
        raise ValueError(f'the exercise {known.id} is not permitted for this athlete.')
    return known


def _ids(v, permitted, patterns, most):
    """Warm-up movements or stretches. One in the wrong place is left out, because the rules can fill these parts."""
    got = [_exercise(x.get('id') if isinstance(x, dict) else x, permitted) for x in v] if isinstance(v, list) else []
    return list(dict.fromkeys(e.id for e in got if e.pattern in patterns))[:most]


def _day(d, permitted):
    if not isinstance(d, dict):
        raise ValueError('a day must be an object.')
    if d.get('kind') not in KINDS:
        raise ValueError(f"the kind must be one of {', '.join(KINDS)}.")
    title = _text(d.get('title'), 60)
    if not title:
        raise ValueError('a day must have a title.')
    blocks = []
    for b in d.get('blocks') if isinstance(d.get('blocks'), list) else []:
        if not isinstance(b, dict) or not isinstance(b.get('exercises'), list) or not b['exercises']:
            raise ValueError('a block must have one exercise or more.')
        items = []
        for x in b['exercises']:
            if not isinstance(x, dict):
                raise ValueError('an exercise must be an object with "id" and "amount".')
            e = _exercise(x.get('id'), permitted)
            if e.pattern in ('warm', 'stretch'):
                raise ValueError(f'the exercise {e.id} is for the warm-up or the stretches, and not for a block.')
            items.append({'id': e.id, 'amount': _whole(x.get('amount'), max(1, e.low // 2), e.high * 2, f'the amount of {e.id}')})
        blocks.append({'sets': _whole(b.get('sets'), 1, 6, 'the sets'), 'rest': _whole(b.get('rest') or 0, 0, 240, 'the rest'), 'exercises': items})
    count = sum(len(b['exercises']) for b in blocks)
    if count > MAX_EXERCISES:
        raise ValueError(f'there are {count} exercises in the blocks, and the maximum is {MAX_EXERCISES}.')
    if not blocks and d['kind'] != 'mobility':
        raise ValueError('only a mobility day can have no blocks.')
    return {'title': title, 'why': _text(d.get('why'), 160) or title, 'kind': d['kind'], 'warmup': _ids(d.get('warmup'), permitted, ('warm', 'stretch'), MAX_HELD),
            'blocks': blocks, 'stretches': _ids(d.get('stretches'), permitted, ('stretch', 'warm'), MAX_STRETCHES)}


def check(got, options, steps, permitted):
    """(summary, days) of the AI's answer. ValueError says what is wrong, which goes back to the AI."""
    days = got.get('days')
    if not isinstance(days, list) or len(days) != len(options['days']):
        raise ValueError(f"\"days\" must be a list of {len(options['days'])} days, one for each training day.")
    out = []
    for n, d in zip(options['days'], days):
        try:
            d = _day(d, permitted)
            w = workout_builder._designed({**options, 'ai': {'steps': steps}}, d, steps, 0)
            work = workout_builder._secs([s for s in w['steps'] if 'repeat' in s] or [{'kind': 'work', 'secs': 0}])
            if d['kind'] != 'mobility' and work < LEAST_WORK * options['minutes'] * 60:
                raise ValueError(f"the blocks take only {work // 60} of the {options['minutes']} minutes. Add exercises or sets.")
        except ValueError as e:
            raise ValueError(f'{DAY_NAMES[n]}: {e}') from None
        out.append(d)
    return _text(got.get('summary'), 600), out


# ── The draft ───────────────────────────────────────────────────────────────

def draft(db, rider_id):
    r = db.execute("SELECT * FROM TrainingRoutine WHERE riderId=? AND state='draft' ORDER BY id DESC LIMIT 1", [rider_id]).fetchone()
    return dict(r, options=json.loads(r['options'])) if r else None


def discard(db, rider_id):
    """Does not commit."""
    db.execute("DELETE FROM TrainingRoutine WHERE riderId=? AND state='draft'", [rider_id])


def use(db, rider_id):
    """Put the draft on the calendar, as the routine of the athlete. False if there is none. Does not commit."""
    d = draft(db, rider_id)
    if not d:
        return False
    discard(db, rider_id)
    workout_builder.save(db, rider_id, d['options'])
    return True


def queue(db, rider_id, words, options=None):
    """Let the AI design a week for these answers, or (options None) change the draft, or the routine if there is no draft, as the words ask. None
    while the AI does this already."""
    return jobs.enqueue(db, JOB, {'riderId': rider_id, 'words': words, 'options': options})


@jobs.handler(JOB)
def _run(job):
    from database import get_db
    from services import tasks
    from services.ai import AIDeclined, AIError, get_chat, missing_key_message
    db, args = get_db(), job['args']
    try:
        with tasks.run(db, JOB, 'Workouts from the AI') as t:
            chat = get_chat()
            if chat is None:
                raise ValueError(missing_key_message('to let the AI make your workouts'))
            _write(db, training_plan._telling(db, job['id'], chat, 'The AI reads your answers and selects the exercises.'), args)
            t.result = 'The AI made a week of workouts.'
        jobs.progress(db, job['id'], ready=True)
    except (ValueError, AIError, AIDeclined) as e:         # words for the page; anything else is a bug, and the worker logs it
        db.rollback()
        jobs.progress(db, job['id'], error=str(e))


def _write(db, chat, args):
    """Commits."""
    rid, routine = args['riderId'], workout_builder.active(db, args['riderId'])
    source = {'options': args['options']} if args.get('options') else draft(db, rid) or routine
    if not source:
        raise ValueError('There are no workouts to change. Answer the questions first.')
    options = workout_builder._carry(source['options'], routine)
    steps = workout_builder._steps(db, rid, options, routine['id'] if routine else None)
    permitted = _permitted(options, steps)
    week = None if args.get('options') else week_of(options, steps)
    prompt = _prompt(db, rid, options, steps, permitted, routine, args['words'], week)
    summary, days = training_plan._ask(chat, prompt, lambda g: check(g, options, steps, permitted), _SYSTEM, 'workouts')
    options['ai'] = {'words': args['words'], 'summary': summary, 'days': days, 'at': tz.today().isoformat(), 'steps': steps}
    discard(db, rid)
    today = tz.today()
    db.execute("INSERT INTO TrainingRoutine (riderId, options, state, startDate, madeTo) VALUES (?,?,'draft',?,?)",
               [rid, json.dumps(options), today.isoformat(), (today - timedelta(days=1)).isoformat()])
    db.commit()
