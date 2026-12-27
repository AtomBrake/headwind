"""The workout builder (services/workout_builder.py), its exercises (services/exercises.py) and its pages. Throwaway databases."""
import json
from datetime import date, timedelta

import pytest
from werkzeug.datastructures import MultiDict

from services import exercises, training_plan, tz, workout_builder
from tests.test_training import _NoThread, activity, app, client, day, db  # noqa: F401  (the fixtures of the Training pages)

DAILY = {**workout_builder.DEFAULTS}
MONDAY = date(2026, 12, 28)


def options(**kw):
    return {**DAILY, **kw}


def ladder(step):
    return {e.pattern: step for e in exercises.BY_ID.values()}


def week(o, step=6, hard=(), n=0):
    first = MONDAY + timedelta(days=7 * n)
    return workout_builder.schedule(o, MONDAY, first, first + timedelta(days=6), ladder(step), hard)


def used(w):
    return exercises.guide(w['steps'])


def routine(db, **kw):
    workout_builder.save(db, 1, options(**kw))
    db.commit()
    return rows(db)


def rows(db):
    return [w for w in training_plan.workouts(db, 1, day(-30), day(40)) if w['routineId']]


# ── The exercises ───────────────────────────────────────────────────────────

def test_the_list_of_exercises_is_sound():
    assert len(exercises.NAMES) == len(set(n.lower() for n in exercises.NAMES)) == len(exercises.BY_ID)
    for e in exercises.BY_ID.values():
        assert all(o in exercises.EQUIPMENT for w in e.needs for o in w.split('|')), e.id
        assert set(e.strains) <= set(exercises.PROTECT) and 1 <= e.rung <= exercises.MAX_RUNG and 0 < e.low <= e.high and e.how.endswith('.'), e.id
        assert exercises.find(exercises.step_name(e)) is e and len(exercises.step_name(e)) <= 80
    for ids in (*workout_builder.WARM_UPS.values(), *workout_builder.STRETCHES.values()):
        assert set(ids) <= set(exercises.BY_ID)


def test_a_step_gets_its_exercise_from_its_name():
    s, = training_plan.clean_steps([{'kind': 'work', 'name': 'press-up', 'reps': 10, 'sets': 3}])
    assert s['exercise'] == 'press_up'
    assert 'exercise' not in training_plan.clean_steps([{'kind': 'work', 'name': 'My own', 'reps': 10, 'exercise': 'press_up'}])[0]


# ── One week ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('goals', [['strength'], ['flexibility'], ['fitness'], ['strength', 'flexibility'], list(workout_builder.GOALS)])
@pytest.mark.parametrize('level', list(workout_builder.LEVELS))
@pytest.mark.parametrize('kit,style', [([], 'body'), (['dumbbells'], 'weights'), (list(exercises.EQUIPMENT), 'mix')])
def test_each_workout_fits_the_time_the_equipment_and_the_body(goals, level, kit, style):
    for minutes in (10, 20, 45, 75):
        for protect in ([], list(exercises.PROTECT)):
            o = options(goals=goals, level=level, equipment=kit, style=style, minutes=minutes, protect=protect)
            got = week(o, workout_builder.LEVELS[level][1])
            assert len(got) == 7
            for w in got.values():
                assert w['steps'] and training_plan.estimate(w['steps'], w['sport'])['secs'] <= 60 * minutes * 1.1, (minutes, w['title'])
                for e in used(w):
                    assert exercises.possible(e, kit, protect) and (style != 'body' or not e.weighted)


def test_a_daily_routine_changes_the_muscles_each_day():
    order = workout_builder.focuses(options())
    loads = [workout_builder.LOADS[f] for f in order]
    assert not any(a & b for a, b in zip(loads, loads[1:] + loads[:1])) and 'mobility' in order


def test_days_apart_train_the_full_body():
    assert workout_builder.focuses(options(days=[0, 2, 4])) == ['full'] * 3
    assert workout_builder.focuses(options(days=[0, 1])) == ['upper', 'lower']
    assert workout_builder.focuses(options(days=[0, 6])) == ['upper', 'lower']                      # Sunday, then Monday


def test_calisthenics_get_more_difficult_with_the_step():
    def push(step):
        w = next(w for w in week(options(goals=['strength']), step).values() if w['title'] == 'Push')
        return max(e.rung for e in used(w) if e.pattern == 'push')
    assert [push(s) for s in (2, 6, 8, 12)] == [1, 3, 4, 6]


def test_a_block_builds_up_and_its_fourth_week_is_easy():
    load = [sum(training_plan.estimate(w['steps'], w['sport'])['load'] for w in week(options(goals=['strength'], minutes=45), n=n).values()) for n in range(4)]
    assert load[0] <= load[1] <= load[2] and load[3] < 0.85 * load[0]


def test_legs_are_not_trained_the_day_before_a_hard_run():
    hard = {MONDAY + timedelta(days=2), MONDAY + timedelta(days=6)}                                 # Wednesday and Sunday
    o = options(goals=['strength'])
    assert week(o)['2026-12-29']['title'] == 'Legs'
    got = week(o, hard=hard)
    for d in hard:
        assert got[(d - timedelta(days=1)).isoformat()]['title'] not in ('Legs', 'Lower body', 'Full body')
    assert {'Legs', 'Lower body'} & {w['title'] for w in got.values()}


@pytest.mark.parametrize('change,said', [({'goals': []}, 'goal'), ({'days': []}, 'day'), ({'minutes': '5'}, 'minutes'), ({'minutes': 'x'}, 'minutes'),
                                         ({'style': 'weights'}, 'weights'), ({'level': 'x'}, 'experience')])
def test_wrong_answers_are_refused_in_words(change, said):
    form = {**{k: [str(x) for x in v] if isinstance(v, list) else str(v) for k, v in DAILY.items()}, **change}
    with pytest.raises(ValueError, match=said):
        workout_builder.clean(MultiDict(form))


# ── The routine ─────────────────────────────────────────────────────────────

def test_a_routine_puts_four_weeks_on_the_calendar_and_keeps_them_there(db, monkeypatch):
    got = routine(db)
    assert [w['day'] for w in got] == [day(n) for n in range(28)]
    workout_builder.run(db)
    assert rows(db) == got
    later = tz.today() + timedelta(days=1)
    monkeypatch.setattr(tz, 'today', lambda: later)
    workout_builder.run(db)
    assert len(rows(db)) == 29 and [w['id'] for w in rows(db)][:28] == [w['id'] for w in got]


def test_what_the_athlete_changed_stays(db):
    got = routine(db)
    training_plan.edit(db, 1, got[1]['id'], {**got[1], 'title': 'My own'})
    training_plan.move(db, 1, got[2]['id'], day(3))
    db.execute('DELETE FROM PlannedWorkout WHERE id=?', [got[5]['id']])
    db.execute('UPDATE PlannedWorkout SET skipped=1 WHERE id=?', [got[6]['id']])
    workout_builder.avoid(db, 1, used(got[8])[0].id)                                                 # which writes the other ones again
    now = rows(db)
    assert next(w for w in now if w['id'] == got[1]['id'])['title'] == 'My own'
    assert day(5) not in {w['day'] for w in now} and day(2) not in {w['day'] for w in now} and len([w for w in now if w['day'] == day(3)]) == 2
    workout_builder.end(db, 1)
    assert {w['id'] for w in rows(db)} == {got[1]['id'], got[2]['id'], got[6]['id']}


def test_a_replaced_exercise_does_not_come_back_until_it_is_permitted(db):
    got = routine(db)
    gone = used(got[0])[4].id
    workout_builder.avoid(db, 1, gone)
    assert not any(gone == e.id for w in rows(db) for e in used(w)) and [w['id'] for w in rows(db)] == [w['id'] for w in got]
    workout_builder.save(db, 1, options(minutes=30))                                                 # a change keeps what was said before
    assert not any(gone == e.id for w in rows(db) for e in used(w))
    workout_builder.avoid(db, 1, gone, again=True)
    assert any(gone == e.id for w in rows(db) for e in used(w))


def test_how_a_workout_was_changes_the_next_ones(db):
    got = routine(db)
    r = workout_builder.active(db, 1)
    before = workout_builder._steps(db, 1, r['options'], r['id'])
    workout_builder.felt(db, 1, got[0]['id'], 'easy')
    assert workout_builder._steps(db, 1, r['options'], r['id']) == before                            # not done yet
    activity(db, 'a', day(), sport='Strength', secs=1200, dist=0)
    after = workout_builder._steps(db, 1, r['options'], r['id'])
    mine = {e.pattern for e in used(got[0])}
    assert all(after[p] == before[p] + (p in mine) for p in before)
    workout_builder.felt(db, 1, got[0]['id'], 'hard')                                                # a second thought, and no second step
    after = workout_builder._steps(db, 1, r['options'], r['id'])
    assert all(after[p] == before[p] - (p in mine) for p in before)


def test_the_routine_goes_around_the_plan(db):
    routine(db, goals=['strength'])
    pid = db.execute("INSERT INTO TrainingPlan (riderId, name, goalText, options, goals, weeks, state, startDate, endDate) VALUES "
                     "(1,'Run','Run far',?,'[]','[]','draft',?,?)", [json.dumps({'sports': ['Run'], 'days': list(range(7)), 'hours': 5}), day(), day(27)]).lastrowid
    hard = [{'kind': 'work', 'secs': 1200, 'target': {'metric': 'pace', 'low': 98, 'high': 102}}]
    runs = [n for n in range(3, 27, 3)]
    for n in runs:
        training_plan.add(db, 1, training_plan.clean_workout({'day': day(n), 'sport': 'Run', 'title': 'Fast', 'steps': hard}), pid)
    training_plan.use(db, 1, pid)
    by = {w['day']: w['title'] for w in rows(db)}
    assert not {by[day(n - 1)] for n in runs} & {'Legs', 'Lower body', 'Full body'}
    assert 'separate routine' in training_plan._history(db, 1)


def test_an_easier_strength_workout_keeps_its_exercises(db):
    got = routine(db, level='experienced', goals=['strength'], minutes=45)
    hard = next(w for w in got if w['hard'])
    easy = training_plan.easier(hard['steps'])
    assert exercises.guide(easy) == used(hard)
    now, was = (training_plan.estimate(s, 'Strength') for s in (easy, hard['steps']))
    assert not now['hard'] and now['secs'] < was['secs']
    training_plan.clean_steps(easy)


def test_a_daily_routine_does_not_stop_a_missed_workout_from_moving(db):
    routine(db)
    training_plan.add(db, 1, training_plan.clean_workout({'day': day(-1), 'sport': 'Run', 'title': 'Long', 'steps': [{'kind': 'work', 'secs': 3600}], 'important': True}))
    s, = training_plan.suggestions(db, 1)
    assert (s['action'], s['to']) == ('move', day())


# ── The pages ───────────────────────────────────────────────────────────────

def test_the_pages_from_the_questions_to_the_end(client, db):
    form = {k: [str(x) for x in v] if isinstance(v, list) else str(v) for k, v in DAILY.items()}
    assert b'What are your goals?' in client.get('/training/builder').data
    page = client.post('/training/builder/edit', data={**form, 'do': 'show'})
    assert page.status_code == 200 and b'Your first 7 days' in page.data and rows(db) == []
    bad = client.post('/training/builder/edit', data={**form, 'goals': [], 'do': 'save'})
    assert bad.status_code == 400 and b'Select one goal or more.' in bad.data and rows(db) == []

    client.post('/training/builder/edit', data={**form, 'do': 'one'})
    assert db.execute('SELECT COUNT(*) FROM PlannedWorkout WHERE routineId IS NULL').fetchone()[0] == 1
    db.execute('DELETE FROM PlannedWorkout')
    db.commit()

    assert client.post('/training/builder/edit', data={**form, 'do': 'save'}).status_code == 302
    assert b'The next 7 days' in client.get('/training/builder').data and b'Save the changes' not in client.get('/training/builder/edit').data
    first = rows(db)[0]
    page = client.get(f"/training/workout/{first['id']}")
    assert b'How to do the exercises' in page.data and b'Did you do it?' in page.data and b'Replace' in page.data
    assert client.get('/training').status_code == 200

    client.post(f"/training/workout/{first['id']}/done", data={'feel': 'easy'})
    client.post(f"/training/workout/{first['id']}/done", data={'feel': 'right'})
    a, = db.execute("SELECT id, sportType, name FROM Activity").fetchall()
    now = rows(db)[0]
    assert a['sportType'] == first['sport'] and now['activity']['id'] == a['id'] and (now['status'], now['feel']) == ('done', 'right')
    assert client.post(f"/training/workout/{rows(db)[3]['id']}/done", data={'feel': 'easy'}).status_code == 400          # not yet
    assert client.post('/training/builder/exercise', data={'exercise': 'nothing'}).status_code == 302

    client.post('/training/builder/end')
    assert [w['id'] for w in rows(db)] == [first['id']] and b'What are your goals?' in client.get('/training/builder').data


def test_nobody_answers_for_another_athlete(client, db):
    workout_builder.save(db, 2, options())
    db.commit()
    wid = db.execute('SELECT id FROM PlannedWorkout WHERE riderId=2 LIMIT 1').fetchone()[0]
    assert client.post(f'/training/workout/{wid}/done', data={'feel': 'easy'}).status_code == 404
    client.post('/training/builder/end')
    assert workout_builder.active(db, 2) and workout_builder.active(db, 1) is None


def test_the_apps_get_one_set_at_a_time(db):
    from services import phone_training
    routine(db)
    w = phone_training.page(db, 1)['weeks'][0]['workouts'][0]
    work = [s for s in w['steps'] if s['kind'] == 'work']
    assert all((s['reps'] is None) != (s['secs'] is None) for s in work) and any(s['label'] == 'Rest' and s['secs'] for s in w['steps'])


def test_a_ride_with_an_exercise_in_it_is_not_added_by_an_answer(client, db):
    """An activity with a distance cannot come from the planned time alone."""
    steps = [{'kind': 'warmup', 'name': 'Leg swings', 'secs': 60}, {'kind': 'work', 'secs': 3600}]
    wid = training_plan.add(db, 1, training_plan.clean_workout({'day': day(), 'sport': 'Run', 'title': 'Run', 'steps': steps}))
    db.commit()
    assert client.get(f'/training/workout/{wid}').status_code == 200
    assert client.post(f'/training/workout/{wid}/done', data={'feel': 'easy'}).status_code == 400


@pytest.mark.parametrize('start,number', [(MONDAY, 2), (MONDAY + timedelta(days=2), 2), (MONDAY + timedelta(days=3), 1), (MONDAY + timedelta(days=6), 1)])
def test_a_late_start_in_the_week_does_not_use_up_week_1(start, number):
    monday = MONDAY + timedelta(days=7)
    got = workout_builder.schedule(options(), start, start, monday, ladder(6))
    assert 'week 1 of 4' in got[start.isoformat()]['why'] and f'week {number} of 4' in got[monday.isoformat()]['why']
