"""Training plans that change themselves (services/training_auto.py), and the two suggestions they brought: more load for an athlete who adapts
well, and the plan written again after a break (services/training_plan.py). A stand-in for the AI, which never leaves the machine."""
import json
from datetime import datetime

import pytest

import database
from services import ai, health, jobs, news, notify, training_auto, training_load, training_plan, tz
from tests.test_training import HARD, STEADY, activity, app, client, day, db, workout      # noqa: F401  (fixtures)

FORM = {'fitness': 50, 'fatigue': 50, 'form': 0}
SPORTS = ['Ride', 'Run', 'Swim']


@pytest.fixture(autouse=True)
def morning(monkeypatch):
    """Half past eight, whenever the tests run."""
    now = datetime.combine(tz.today(), datetime.min.time(), tz.zone()).replace(hour=8, minute=30)
    monkeypatch.setattr(tz, 'now', lambda: now)
    return lambda hour: monkeypatch.setattr(tz, 'now', lambda: now.replace(hour=hour))


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: out.append(title))
    return out


def night(monkeypatch, readiness):
    monkeypatch.setattr(health, 'latest_recovery', lambda rid: {'date': day(), 'readiness': readiness, 'readiness_reasons': ['HRV is 30% below your usual']})


def switch(db, rules=True, ai=False):
    training_auto.save(db, rules, ai)
    db.commit()


def plan(db, start=-20, end=30, hours=20, goals=(), sports=SPORTS):
    pid = db.execute("INSERT INTO TrainingPlan (riderId, name, goalText, options, goals, weeks, state, startDate, endDate) VALUES (1,'My plan','Ride far',?,?,?,'active',?,?)",
                     [json.dumps({'sports': list(sports), 'days': list(range(7)), 'hours': hours, 'weeks': 8, 'summary': 'The old words.'}), json.dumps(list(goals)),
                      json.dumps([{'start': day(start), 'focus': 'Base', 'hours': 4}, {'start': day(8), 'focus': 'Build', 'hours': 5}]), day(start), day(end)]).lastrowid
    db.commit()
    return pid


def planned(db, pid, on, sport='Ride', steps=STEADY, important=False, title='Session'):
    wid = training_plan.add(db, 1, training_plan.clean_workout({'day': on, 'sport': sport, 'title': title, 'steps': steps, 'important': important}), pid)
    db.commit()
    return wid


def good_weeks(db, sport='Ride', steps=STEADY, **more):
    """A plan with six workouts done in the last two weeks and three to come. Returns (plan id, the ids to come)."""
    pid = plan(db, **more)
    for n in (-12, -10, -8, -6, -4, -2):
        planned(db, pid, day(n), sport, steps)
        activity(db, f'a{n}', day(n), sport=sport, dist=2000 if sport == 'Swim' else 30000)
    return pid, [planned(db, pid, day(n), sport, steps) for n in (2, 4, 6)]


def row(db, wid):
    return training_plan.get(db, 1, wid)


def actions(db, form=None):
    return [s['action'] for s in training_plan.suggestions(db, 1, None, form)]


# ── The rules ───────────────────────────────────────────────────────────────

def test_nothing_changes_until_it_is_switched_on(db, monkeypatch, sent):
    night(monkeypatch, 25)
    wid = workout(db, day(), steps=HARD)
    before = dict(row(db, wid))
    assert training_auto.settings(db) == {'rules': False, 'ai': False}
    assert training_auto.run(db) == [] and dict(row(db, wid)) == before and sent == []


def test_a_bad_night_changes_today_and_says_so_once(db, monkeypatch, sent):
    night(monkeypatch, 25)
    switch(db)
    wid = workout(db, day(), steps=HARD, title='Intervals')
    training_auto.run(db)
    training_auto.run(db)
    assert row(db, wid)['title'] == 'Easy instead of Intervals'
    assert sent == ['Easy session today instead of Intervals']
    kept, = news.listing(db)
    assert kept['kind'] == 'training' and '25 of 100' in kept['body'] and kept['page'] == f'/training/workout/{wid}'


def test_a_change_that_was_undone_is_not_made_again(db, monkeypatch, sent):
    night(monkeypatch, 25)
    switch(db)
    wid = workout(db, day(), steps=HARD, title='Intervals')
    training_auto.run(db)
    training_plan.undo(db, 1, wid)
    db.commit()
    assert training_auto.run(db) == [] and row(db, wid)['title'] == 'Intervals' and actions(db) == []


def test_nothing_happens_in_the_night_or_during_an_import(db, monkeypatch, sent, morning):
    night(monkeypatch, 25)
    switch(db)
    workout(db, day(), steps=HARD)
    morning(0)
    assert training_auto.run(db) == []
    morning(8)
    held = jobs.hold(db, 'import')
    assert training_auto.run(db) == []
    jobs.finish(db, held)
    assert len(training_auto.run(db)) == 1


def test_a_missed_workout_moves_and_only_a_move_to_today_is_news(db, sent):
    switch(db)
    workout(db, day())
    wid = workout(db, day(-1), steps=HARD, important=True, title='Intervals')
    training_auto.run(db)
    assert row(db, wid)['day'] == day(1) and sent == []
    db.execute('DELETE FROM PlannedWorkout')
    workout(db, day(-1), steps=HARD, important=True, title='Hills')
    training_auto.run(db)
    assert sent == ['Hills is now today']


def test_an_activity_that_arrives_late_puts_the_workout_back(db, sent):
    switch(db)
    workout(db, day())
    wid = workout(db, day(-1), sport='Run', steps=HARD, important=True)
    training_auto.run(db)
    assert row(db, wid)['day'] == day(1)
    activity(db, 'ride', day(-1))                                           # a different sport says nothing
    training_auto.run(db)
    assert row(db, wid)['day'] == day(1)
    activity(db, 'late', day(-1), sport='Run')
    training_auto.run(db)
    assert row(db, wid)['day'] == day(-1) and not row(db, wid)['was']


def test_a_workout_that_the_athlete_moved_since_stays(db, sent):
    switch(db)
    workout(db, day())
    wid = workout(db, day(-1), steps=HARD, important=True)
    training_auto.run(db)
    training_plan.move(db, 1, wid, day(3))
    activity(db, 'late', day(-1))
    training_auto.run(db)
    assert row(db, wid)['day'] == day(3)


# ── Hard training in any sport ──────────────────────────────────────────────

def ride_hard(db, on, aid='mtb', sport='MountainBikeRide', secs=5400, share=0.95, **k):
    training_load.set_threshold(db, 1, 'lthr', 160, day(-60))
    training_load.set_threshold(db, 1, 'max_hr', 185, day(-60))
    activity(db, aid, on, sport=sport, secs=secs, hr=round(160 * share), **k)
    training_load.fill(db, 1)


@pytest.mark.parametrize('on, when', [(-1, 'yesterday'), (0, 'today')])
def test_a_hard_ride_makes_the_hard_run_of_the_next_day_easier(db, on, when):
    ride_hard(db, day(on))
    wid = workout(db, day(), sport='Run', steps=HARD)
    s, = training_plan.suggestions(db, 1, None, FORM)
    assert s['id'] == wid and s['action'] == 'ease' and f'Your training {when} was hard: Mountain bike ride, with a load of' in s['reason']


def test_an_important_run_moves_to_a_day_after_the_rest(db):
    ride_hard(db, day())
    workout(db, day(), sport='Run', steps=HARD, important=True)
    s, = training_plan.suggestions(db, 1, None, FORM)
    assert s['action'] == 'move' and s['to'] == day(2)


def test_a_missed_hard_run_does_not_move_to_the_day_after_a_hard_ride(db):
    ride_hard(db, day(-1))
    wid = workout(db, day(-2), sport='Run', steps=HARD, important=True)
    s, = training_plan.suggestions(db, 1, None, FORM)
    assert s['id'] == wid and s['to'] == day(1)


@pytest.mark.parametrize('why', ['easy ride', 'two days ago', 'short', 'easy workout today', 'done as planned', 'another athlete'])
def test_no_suggestion_after_training_that_is_no_reason(db, why):
    more = {'easy ride': {'share': 0.7}, 'short': {'secs': 900}, 'another athlete': {'rider': 2}}.get(why, {})
    if why == 'done as planned':
        workout(db, day(-1), sport='MountainBikeRide', steps=[{'kind': 'work', 'secs': 5400, 'target': {'metric': 'hr', 'low': 95, 'high': 95}}])
    ride_hard(db, day(-2 if why == 'two days ago' else -1), **more)
    workout(db, day(), sport='Run', steps=STEADY if why == 'easy workout today' else HARD)
    assert training_plan.suggestions(db, 1, None, FORM) == []


@pytest.mark.parametrize('fitness, said', [(30, True), (80, False)])
def test_a_very_long_day_without_any_sensor_is_hard_for_some(db, fitness, said):
    activity(db, 'long', day(-1), sport='Hike', secs=8 * 3600)
    training_load.fill(db, 1)
    workout(db, day(), sport='Run', steps=HARD)
    assert bool(training_plan.suggestions(db, 1, None, {**FORM, 'fitness': fitness})) == said


def test_a_hard_day_does_not_name_a_very_short_ride(db):
    activity(db, 'hike', day(-1), sport='Hike', secs=8 * 3600)
    activity(db, 'walk', day(-1), sport='Walk', secs=2 * 3600)
    activity(db, 'tiny', day(-1), sport='Ride', secs=15)
    training_load.fill(db, 1)
    workout(db, day(), sport='Run', steps=HARD)
    s, = training_plan.suggestions(db, 1, None, {**FORM, 'fitness': 30})
    assert 'Your training yesterday was hard: Hike, Walk, with a load of' in s['reason']


def test_the_plan_shows_the_other_training_of_the_week(db):
    pid = plan(db, sports=['Run'])
    planned(db, pid, day(), sport='Run')
    activity(db, 'run', day(), sport='Run')
    assert training_plan.progress(db, 1, training_plan.plan(db, 1, pid))['other'] is None
    ride_hard(db, day())
    activity(db, 'w1', day(), sport='Walk')
    activity(db, 'w2', day(), sport='Walk')
    training_load.fill(db, 1)
    said = training_plan.progress(db, 1, training_plan.plan(db, 1, pid))['other']
    assert said.startswith('Other training this week: Mountain bike ride, 2 × Walk, with a load of ')


# ── More load ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize('sport, steps, longer', [
    ('Ride', STEADY, [{'kind': 'work', 'secs': 3960}]),
    ('Run', [{'kind': 'warmup', 'secs': 600}, {'kind': 'work', 'secs': 2400}], [{'kind': 'warmup', 'secs': 600}, {'kind': 'work', 'secs': 2640}]),
    ('Swim', [{'kind': 'work', 'metres': 2000}], [{'kind': 'work', 'metres': 2200}]),
])
def test_an_athlete_who_does_every_workout_gets_longer_ones(db, sport, steps, longer):
    _, ids = good_weeks(db, sport, steps)
    s, = training_plan.suggestions(db, 1, None, FORM)
    assert s['action'] == 'more' and s['id'] == ids[0] and 'You did all 6 planned' in s['reason']
    training_plan.accept(db, 1, s['id'], 'more', FORM)
    assert all(json.loads(row(db, w)['steps']) == longer for w in ids)
    assert actions(db, FORM) == []                                          # not again for two weeks
    training_plan.undo(db, 1, ids[0])
    assert json.loads(row(db, ids[0])['steps']) == steps


@pytest.mark.parametrize('why', ['tired', 'no form', 'missed one', 'event soon', 'hours full', 'easy week next', 'low readiness', 'new plan'])
def test_no_more_load_when_it_would_not_help(db, monkeypatch, why):
    more = {'event soon': {'goals': [{'kind': 'event', 'text': 'Race', 'date': day(10), 'target_kg': None}]}, 'hours full': {'hours': 3}, 'new plan': {'start': -13}}
    pid, ids = good_weeks(db, **more.get(why, {}))
    if why == 'missed one':
        db.execute("DELETE FROM Activity WHERE id='a-4'")
    if why == 'easy week next':
        db.execute('DELETE FROM PlannedWorkout WHERE id=?', [ids[0]])
    if why == 'low readiness':
        monkeypatch.setattr(health, 'recovery_days', lambda *a: [{'readiness': 45}, {'readiness': None}, {'readiness': 55}])
    db.commit()
    form = {'tired': {**FORM, 'form': -15}, 'no form': None}.get(why, FORM)
    assert 'more' not in actions(db, form)


def test_a_hard_workout_does_not_get_longer(db):
    pid, ids = good_weeks(db)
    hard = planned(db, pid, day(5), steps=HARD)
    db.execute('DELETE FROM PlannedWorkout WHERE id=?', [ids[1]])
    training_plan.accept(db, 1, ids[0], 'more', FORM)
    assert json.loads(row(db, hard)['steps']) == HARD and row(db, ids[0])['was']


def test_a_longer_workout_that_is_missed_can_still_move(db):
    wid = workout(db, day(-1), important=True)
    db.execute('UPDATE PlannedWorkout SET was=? WHERE id=?', [json.dumps({'day': day(-1), 'title': 'Session', 'steps': STEADY, 'important': 1, 'action': 'more'}), wid])
    assert actions(db) == ['move']


# ── After a break ───────────────────────────────────────────────────────────

def ill(db, back=True, **more):
    """A plan whose athlete trained until 11 days ago, and again today if back."""
    pid = plan(db, **more)
    activity(db, 'last', day(-11))
    for n in (-9, -7, -5, -3):
        planned(db, pid, day(n), important=True)
    old = [planned(db, pid, day(n), steps=HARD, title='Old') for n in (1, 3, 5)]
    if back:
        activity(db, 'back', day())
    return pid, old


def new_plan(first=2, steps=STEADY):
    return json.dumps({'name': 'Other', 'summary': 'An easy start.', 'goals': [], 'weeks': [{'start': day(1), 'focus': 'Easy', 'hours': 2}],
                       'workouts': [{'day': day(first), 'sport': 'Ride', 'title': 'New', 'steps': steps}]})


@pytest.fixture
def coach(monkeypatch):
    """coach(answer, ...) sets the AI's answers, and returns the list of its prompts."""
    def answers(*texts):
        left, prompts = list(texts), []

        def chat(messages, **kw):
            prompts.append(messages[-1]['content'])
            return left.pop(0)
        monkeypatch.setattr(ai, 'get_chat', lambda: chat)
        return prompts
    return answers


def titles(db):
    return [(w['title'], w['day']) for w in training_plan.workouts(db, 1, day(1), day(30))]


def test_the_plan_is_written_again_when_the_athlete_is_back(app, db, coach, sent):      # noqa: F811
    prompts = coach(new_plan())
    switch(db, rules=False, ai=True)
    pid, old = ill(db)
    before = titles(db)
    assert [s['action'] for s in training_auto.run(db)] == ['rebuild']
    jobs.run_queued(app)
    assert day(-10) in prompts[0] and day(-1) in prompts[0] and 'Ride far' in prompts[0] and len(prompts) == 1
    assert titles(db) == [('New', day(2))] and len(sent) == 1
    p = training_plan.plan(db, 1, pid)
    assert p['name'] == 'My plan' and p['options']['summary'] == 'An easy start.' and [w['focus'] for w in p['weeks']] == ['Base', 'Easy']
    assert training_auto.run(db) == []                                      # once for each break
    training_plan.undo_rebuild(db, 1, p)
    db.commit()
    p = training_plan.plan(db, 1, pid)
    assert titles(db) == before and [w['focus'] for w in p['weeks']] == ['Base', 'Build'] and p['options']['summary'] == 'The old words.'
    assert training_auto.run(db) == [] and actions(db) == [] and not training_plan.can_undo_rebuild(p)


def test_the_ai_is_not_asked_before_the_athlete_is_back(db, coach):
    coach()
    switch(db, ai=True)
    ill(db, back=False)
    assert training_auto.run(db) == []
    assert actions(db) == ['rebuild']                                       # but the athlete can ask


def test_the_rules_alone_never_ask_the_ai(db, coach, sent):
    coach()
    switch(db, rules=True, ai=False)
    ill(db)
    assert training_auto.run(db) == [] and jobs.last(db, training_plan.JOB) is None


def test_a_failed_try_is_not_paid_for_again(app, db, coach, sent):                       # noqa: F811
    hard = new_plan(1, HARD)
    prompts = coach(hard, hard)
    switch(db, ai=True)
    ill(db)
    before = titles(db)
    training_auto.run(db)
    jobs.run_queued(app)
    assert 'must be easy' in prompts[1] and titles(db) == before and sent == []
    assert 'cannot use' in jobs.last(db, training_plan.JOB)['progress']['error']
    assert training_auto.run(db) == [] and actions(db) == ['rebuild']


@pytest.mark.parametrize('why', ['no AI', 'six days', 'another sport', 'nothing planned', 'plan ends'])
def test_no_new_plan_without_a_reason(db, coach, monkeypatch, why):
    coach()
    if why == 'no AI':
        monkeypatch.setattr(ai, 'get_chat', lambda: None)
    pid, _ = ill(db, **({'end': 5} if why == 'plan ends' else {}))
    if why == 'six days':
        activity(db, 'mid', day(-7))
    if why == 'nothing planned':
        db.execute('DELETE FROM PlannedWorkout WHERE day < ?', [day()])
    if why == 'another sport':                                              # a walk isn't training for this plan: still a break
        activity(db, 'walk', day(-5), sport='Walk')
        assert 'rebuild' in actions(db)
        return
    assert 'rebuild' not in actions(db)


# ── The pages ───────────────────────────────────────────────────────────────

def test_the_card_saves_the_two_switches(client, db):                                    # noqa: F811
    page = client.get('/training').get_data(as_text=True)
    assert 'id="automatic"' in page and 'name="rules" value="1">' in page
    client.post('/training/automatic', data={'ai': '1'})
    assert training_auto.settings(db) == {'rules': False, 'ai': True}
    client.post('/training/automatic', data={'rules': '1'})
    assert training_auto.settings(db) == {'rules': True, 'ai': False}


def test_the_plan_page_goes_back_to_the_workouts_from_before(app, client, db, coach):     # noqa: F811
    coach(new_plan())
    pid, old = ill(db)
    wid = training_plan.suggestions(db, 1)[0]['id']
    assert 'Write it again' in client.get('/training').get_data(as_text=True)
    client.post('/training/suggestion', data={'id': wid, 'action': 'rebuild'})
    jobs.run_queued(app)
    assert 'Go back to the workouts from before' in client.get(f'/training/plan/{pid}').get_data(as_text=True)
    client.post(f'/training/plan/{pid}/restore')
    assert [t for t, _ in titles(db)] == ['Old'] * 3
    assert 'Go back to the workouts from before' not in client.get(f'/training/plan/{pid}').get_data(as_text=True)


def test_news_of_a_workout_that_is_gone_opens_training(db):
    db.execute("INSERT INTO News (kind, title, body, page) VALUES ('training', 'T', 'B', '/training/workout/99')")
    assert news.open_item(db, 1) == '/training'
