"""The AI in the workout builder (services/workout_ai.py) and in the strength workouts of a training plan. Throwaway databases, and a stand-in for
the AI."""
import json
from datetime import date, timedelta

import pytest

from services import ai, exercises, jobs, phone_training, training_plan, workout_ai, workout_builder
from tests.test_training import _NoThread, activity, app, client, day, db  # noqa: F401  (the fixtures of the Training pages)
from tests.test_workout_builder import DAILY, MONDAY, ladder, options, rows, used

PUSH = {'title': 'Push', 'why': 'Chest and shoulders.', 'kind': 'strength', 'warmup': ['arm_circles', 'inchworm'],
        'blocks': [{'sets': 3, 'rest': 45, 'exercises': [{'id': 'press_up', 'amount': 8}, {'id': 'dead_bug', 'amount': 8}]},
                   {'sets': 3, 'rest': 45, 'exercises': [{'id': 'pike_press_up', 'amount': 6}, {'id': 'plank', 'amount': 30}]}],
        'stretches': ['doorway_stretch', 'childs_pose']}
LEGS = {**PUSH, 'title': 'Legs', 'why': 'Thighs and hips.', 'blocks': [{'sets': 4, 'rest': 45, 'exercises': [{'id': 'squat', 'amount': 12}, {'id': 'glute_bridge', 'amount': 12}]}]}
EASY = {'title': 'Mobility', 'why': 'Hips and back.', 'kind': 'mobility', 'warmup': ['cat_cow'], 'blocks': [], 'stretches': ['figure_four', 'cobra']}
WEEK = [PUSH, LEGS, EASY, PUSH, LEGS, EASY, PUSH]
FORM = {**{k: [str(x) for x in v] if isinstance(v, list) else str(v) for k, v in DAILY.items()}, 'answers': '1'}


def answer(days=WEEK, **kw):
    return json.dumps({'summary': 'A strong week.', 'days': days, **kw})


def designed(days=WEEK, step=6, **kw):
    return options(**kw, ai={'words': '', 'summary': '', 'days': days, 'at': '2026-12-27', 'steps': ladder(step)})


def schedule(o, step=6, hard=(), n=0):
    first = MONDAY + timedelta(days=7 * n)
    return list(workout_builder.schedule(o, MONDAY, first, first + timedelta(days=6), ladder(step), hard).values())


@pytest.fixture
def coach(app, monkeypatch):      # noqa: F811
    """coach(answer, ...) sets the answers of the AI and returns the list of its prompts. coach.work() runs what is queued."""
    def answers(*texts):
        left, prompts = list(texts), []

        def chat(messages, **kw):
            prompts.append(messages[-1]['content'])
            return left.pop(0)
        monkeypatch.setattr(ai, 'get_chat', lambda: chat)
        return prompts
    answers.work = lambda: jobs.run_queued(app)
    return answers


def permitted(o, step=6):
    return workout_ai._permitted(o, ladder(step))


def refused(day_, match, **kw):
    o = options(days=[0], **kw)
    with pytest.raises(ValueError, match=match):
        workout_ai.check({'days': [day_]}, o, ladder(6), permitted(o))


def block(*items, sets=3, rest=45):
    return {**PUSH, 'blocks': [{'sets': sets, 'rest': rest, 'exercises': [{'id': i, 'amount': n} for i, n in items]}]}


# ── What Headwind accepts ───────────────────────────────────────────────────

def test_an_answer_is_kept_in_the_shape_of_a_design():
    o = options()
    summary, days = workout_ai.check(json.loads(answer()), o, ladder(6), permitted(o))
    assert summary == 'A strong week.' and [d['title'] for d in days] == [d['title'] for d in WEEK]
    named = block(('Press-up', 8), ('Dead bug', 8), ('Plank', 30))                                   # the name and not the id
    _, (d,) = workout_ai.check({'days': [named]}, options(days=[0]), ladder(6), permitted(o))
    assert [x['id'] for x in d['blocks'][0]['exercises']] == ['press_up', 'dead_bug', 'plank']


@pytest.mark.parametrize('bad,said', [
    (block(('moon_walk', 8)), 'Monday: .*not in the list'), (block(('pull_up', 5)), 'pull_up is not permitted'), (block(('one_arm_press_up', 4)), 'not permitted'),
    (block(('press_up', 200)), 'amount of press_up'), (block(('press_up', 8), sets=20), 'sets'), (block(('press_up', 8), rest=2000), 'rest'),
    (block(('cobra', 30)), 'stretches'), (block(*[('press_up', 8)] * 9), 'maximum is 8'), ({**PUSH, 'blocks': []}, 'mobility'), ({**PUSH, 'kind': 'x'}, 'kind'),
    ({**PUSH, 'title': ''}, 'title'), ('x', 'object'), ({**PUSH, 'blocks': ['x']}, 'block'), ({**PUSH, 'blocks': [{'sets': 3, 'exercises': ['press_up']}]}, 'object')])
def test_a_wrong_day_is_refused_in_words(bad, said):
    refused(bad, said)


def test_what_the_athlete_protects_and_has_no_time_for():
    refused(PUSH, 'not permitted', protect=['wrists'])
    refused(block(('press_up', 8), sets=1), 'Add exercises or sets', minutes=60)
    with pytest.raises(ValueError, match='list of 7 days'):
        workout_ai.check({'days': WEEK[:3]}, options(), ladder(6), permitted(options()))


# ── The workouts of a design ────────────────────────────────────────────────

@pytest.mark.parametrize('minutes', [10, 20, 45, 75])
def test_the_workouts_agree_with_the_time_and_have_only_known_exercises(minutes):
    long = [{**d, 'blocks': d['blocks'] * 2} for d in WEEK] if minutes == 75 else WEEK           # two exercises cannot fill it, and check refuses that
    for n in range(4):
        for w in schedule(designed(long, minutes=minutes), n=n):
            assert w['steps'] == training_plan.clean_steps(w['steps'])
            assert all(s.get('exercise') for s in training_plan.flat(w['steps']) if s['kind'] != 'recovery')      # for the pictures and the timers
            secs = workout_builder._secs(w['steps'])
            assert secs <= minutes * 60 * 1.1 and (n == 3 or w['title'] == 'Mobility' or secs >= minutes * 60 * 0.7), (w['title'], secs)


def first_set(w):
    return next(s for s in training_plan.flat(w['steps']) if s['kind'] == 'work')


def test_the_design_becomes_more_difficult_with_the_athlete():
    o = designed(minutes=30)
    assert first_set(schedule(o)[0])['reps'] == 8 and first_set(schedule(o, n=2)[0])['reps'] > 8 and first_set(schedule(o, n=3)[0])['reps'] == 8
    assert (first_set(schedule(o, step=7)[0])['exercise'], first_set(schedule(o, step=7)[0])['reps'] > 8) == ('press_up', True)
    assert exercises.BY_ID[first_set(schedule(o, step=8)[0])['exercise']].rung == 4
    assert exercises.BY_ID[first_set(schedule(o, step=4)[0])['exercise']].rung == 2


def test_an_exercise_that_the_athlete_does_not_want_is_replaced():
    w = schedule({**designed(), 'avoid': ['press_up', 'arm_circles']})[0]
    ids = [e.id for e in used(w)]
    assert not {'press_up', 'arm_circles'} & set(ids) and exercises.BY_ID[first_set(w)['exercise']].pattern == 'push'


def test_the_days_stay_in_their_sequence_unless_a_hard_day_is_in_the_way():
    assert [w['title'] for w in schedule(designed())] == [d['title'] for d in WEEK]
    hard = {MONDAY + timedelta(days=2)}
    got = [w['title'] for w in schedule(designed(), hard=hard)]
    assert got[1] != 'Legs' and got[2] != 'Legs' and sorted(got) == sorted(d['title'] for d in WEEK)


# ── From the questions to the calendar ──────────────────────────────────────

def test_the_ai_makes_a_draft_and_the_athlete_puts_it_on_the_calendar(client, db, coach):
    activity(db, 'run', day(-3), sport='Run')
    prompts = coach(answer())
    assert client.post('/training/builder/ai', data={**FORM, 'words': 'My first pull-up'}).status_code == 302
    waits = client.get('/training/builder/ai').data
    assert b'data-secs="' in waits and b'Headwind starts the work.' in waits and b'when your plan is ready' not in waits
    assert b'The AI makes your workouts' in client.get('/training/builder/ai').data and b'The AI makes your workouts now' in client.get('/training/builder').data
    coach.work()
    assert 'My first pull-up' in prompts[0] and 'press_up | Press-up' in prompts[0] and 'pull_up |' not in prompts[0] and 'Run 1 time' in prompts[0]
    page = client.get('/training/builder/ai').data
    assert b'A strong week.' in page and b'Press-up' in page and rows(db) == []
    assert b'Look at them' in client.get('/training/builder').data

    client.post('/training/builder/ai/use')
    got = rows(db)
    assert len(got) == 28 and {w['title'] for w in got} == {'Push', 'Legs', 'Mobility'} and workout_ai.draft(db, 1) is None
    page = client.get('/training/builder').data
    assert b'The AI selected these exercises' in page and b'Change the workouts with the AI' in page
    sent = phone_training.page(db, 1)['weeks'][0]['workouts'][0]
    assert any(s['kind'] == 'work' and s['reps'] for w in phone_training.page(db, 1)['weeks'] for x in w['workouts'] for s in x['steps']) and sent['outline']

    workout_builder.avoid(db, 1, 'press_up')                                                         # Replace, as with the rules
    db.commit()
    assert not any(e.id == 'press_up' for w in rows(db) for e in used(w)) and [w['id'] for w in rows(db)] == [w['id'] for w in got]
    client.post('/training/builder/ai/rules')
    r = workout_builder.active(db, 1)
    assert 'ai' not in r['options'] and r['options']['avoid'] == ['press_up'] and len(rows(db)) == 28


def test_the_athlete_changes_the_routine_of_the_rules_in_words(client, db, coach):
    workout_builder.save(db, 1, options())
    db.commit()
    before = rows(db)
    prompts = coach(answer(), answer([LEGS, *WEEK[1:]]))
    client.post('/training/builder/ai', data={'words': 'No jumps'})
    coach.work()
    assert 'No jumps' in prompts[0] and '"blocks"' in prompts[0] and rows(db) == before                # the week of now, in the same shape
    client.post('/training/builder/ai', data={'words': 'Legs first'})
    coach.work()
    assert '"Push"' in prompts[1] and workout_ai.draft(db, 1)['options']['ai']['days'][0]['title'] == 'Legs'
    client.post('/training/builder/ai/discard')
    assert rows(db) == before and workout_ai.draft(db, 1) is None


@pytest.mark.parametrize('goals', [['strength'], ['flexibility'], ['fitness'], list(workout_builder.GOALS)])
@pytest.mark.parametrize('minutes', [10, 20, 75])
def test_a_week_of_the_rules_is_a_correct_design(goals, minutes):
    """Thus the AI can send back what it did not change."""
    o = options(goals=goals, minutes=minutes)
    days = workout_ai.week_of(o, ladder(6))
    assert len(days) == 7 and len(workout_ai.check({'days': days}, o, ladder(6), permitted(o))[1]) == 7


def test_a_wrong_answer_goes_back_one_time_and_the_answers_stay(client, db, coach):
    prompts = coach(answer(WEEK[:2]), answer())
    client.post('/training/builder/ai', data={**FORM, 'words': 'x'})
    coach.work()
    assert 'list of 7 days' in prompts[1] and workout_ai.draft(db, 1)

    workout_ai.discard(db, 1)
    db.commit()
    coach('no', 'no')
    client.post('/training/builder/ai', data={**FORM, 'minutes': '35', 'words': 'My own words'})
    coach.work()
    page = client.get('/training/builder/ai')
    assert page.status_code == 200 and b'cannot use' in page.data and b'My own words' in page.data and b'value="35"' in page.data


def test_without_an_ai_the_builder_works_and_sends_nothing(client, db):
    page = client.get('/training/builder').data
    assert b'The workouts from the fixed rules do not need this' in page and b'>Ask the AI</button>' not in page
    bad = client.post('/training/builder/ai', data={**FORM, 'words': 'Keep this'})
    assert bad.status_code == 400 and 'Set up an AI provider in Settings → AI to let the AI make your workouts.' in bad.get_data(as_text=True) and jobs.last(db, workout_ai.JOB) is None
    assert client.get('/training/builder/ai').status_code == 302


def test_nobody_uses_the_draft_of_another_athlete(client, db):
    db.execute("INSERT INTO TrainingRoutine (riderId, options, state, startDate, madeTo) VALUES (2, ?, 'draft', ?, ?)", [json.dumps(designed()), day(), day(-1)])
    db.commit()
    client.post('/training/builder/ai/use')
    client.post('/training/builder/ai/discard')
    assert workout_ai.draft(db, 2) and workout_builder.active(db, 1) is None


# ── The strength workouts of a training plan ────────────────────────────────

def test_a_plan_with_strength_uses_the_exercises_of_headwind(db):
    o = {'sports': ['Strength'], 'days': list(range(7)), 'hours': 3, 'weeks': 1}
    first, last = date.fromisoformat(day(1)), date.fromisoformat(day(7))
    said = training_plan._wants(db, 1, 'Get strong', o, first, last, last)
    assert 'Barbell deadlift (barbell)' in said and 'Exercises for' not in training_plan._wants(db, 1, 'Run', {**o, 'sports': ['Run']}, first, last, last)
    workout_builder.save(db, 1, options(protect=['wrists']))
    said = training_plan._wants(db, 1, 'Get strong', o, first, last, last)
    assert 'Barbell deadlift' not in said and '; Press-up;' not in said and 'Squat' in said                # what the routine says

    def plan(steps):
        return training_plan._check({'workouts': [{'day': day(1), 'sport': 'Strength', 'title': 'Strong', 'steps': steps}]}, o, first, last, last, False)
    with pytest.raises(ValueError, match='names of exercises'):
        plan([{'kind': 'work', 'secs': 2400}])
    assert plan([{'kind': 'work', 'name': 'Squat', 'reps': 10, 'sets': 3}])[4][0]['steps'][0]['exercise'] == 'squat'
