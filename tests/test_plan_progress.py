"""How near the goals of a training plan are (services/plan_progress.py): the predicted time of an event, the thresholds against their targets,
the form for the figures of a goal, and the dashboard's card."""
import json
from datetime import timedelta

import pytest

from services import features, plan_progress, sport_records, training_load, training_plan, tz
from tests.test_phone_training import _get
from tests.test_ios_api import phone  # noqa: F401  (a fixture)
from tests.test_training import STEADY, activity, app, client, day, db, workout  # noqa: F401  (fixtures)

EVENT = {'kind': 'event', 'text': 'The race', 'date': None, 'target_kg': None}


def plan(db, *goals, start=-60, state='active'):
    pid = db.execute('INSERT INTO TrainingPlan (riderId, name, goalText, options, goals, weeks, state, startDate, endDate) VALUES (1,?,?,?,?,?,?,?,?)',
                     ['Spring plan', 'x', '{"sports": ["Run", "Ride"], "days": [0, 1, 2, 3, 4, 5, 6], "hours": 6, "weeks": 8}', json.dumps([{**EVENT, **g} for g in goals]), '[]', state, day(start), day(40)]).lastrowid
    db.commit()
    return pid


def best(db, aid, on, metres, secs, sport='Run'):
    activity(db, aid, on, sport=sport, secs=secs, dist=metres)
    sport_records.write(db, aid, on, sport, [(metres, secs)])
    db.commit()


def lines(db, pid):
    th = training_load.rated(db, 1)[1]
    return training_plan.progress(db, 1, training_plan.plan(db, 1, pid), th)['goals'][0]['lines']


def test_riegel_has_no_step_at_the_half_marathon():
    half = plan_progress.HALF_M
    assert plan_progress.riegel('run', 2400, 10000, half + 0.01) == pytest.approx(plan_progress.riegel('run', 2400, 10000, half), abs=0.1)
    marathon = plan_progress.riegel('run', 6300, half, 2 * half)
    assert marathon == pytest.approx(6300 * 2 ** 1.13)
    assert plan_progress.riegel('run', marathon, 2 * half, half) == pytest.approx(6300)             # and back
    assert plan_progress.riegel('run', marathon, 2 * half, 10000) == pytest.approx(6300 * (10000 / half) ** 1.07)
    assert plan_progress.riegel('swim', 600, 750, 1500) == pytest.approx(600 * 2 ** 1.03)


def test_a_run_is_predicted_from_the_fastest_best_time(db):
    best(db, 'slow', day(-10), 10000, 3600)                                 # an easy long run
    best(db, 'race', day(-5), 5000, 1200)
    best(db, 'old', day(-200), 10000, 2000)                                 # not from these 90 days
    best(db, 'sprint', day(-5), 1000, 180)                                  # less than 3.5 minutes
    got = plan_progress.predict(db, 1, {**EVENT, 'sport': 'Run', 'distance_km': 10}, tz.today())
    assert got['how'] == 'best' and got['secs'] == round(1200 * 2 ** 1.07) and 'best time for 5 km' in got['from']


def test_a_trail_run_a_hilly_run_and_a_ride_use_the_usual_pace(db):
    for n in range(6):
        best(db, f'r{n}', day(-n - 1), 10000, 3000)
        activity(db, f'b{n}', day(-n - 1), secs=3600, dist=30000)
    for g in ({'sport': 'TrailRun', 'distance_km': 20}, {'sport': 'Run', 'distance_km': 20, 'climb_m': 900}):
        assert plan_progress.predict(db, 1, {**EVENT, **g}, tz.today())['how'] == 'usual'
    ride = plan_progress.predict(db, 1, {**EVENT, 'sport': 'Ride', 'distance_km': 90, 'climb_m': 0}, tz.today())
    assert ride['how'] == 'usual' and ride['secs'] == 3 * 3600 and 'without stops' in ride['from']


@pytest.mark.parametrize('g', [{}, {'sport': 'Run'}, {'distance_km': 10}, {'sport': 'Yoga', 'distance_km': 10}, {'sport': 'VirtualRide', 'distance_km': 10}])
def test_without_a_sport_and_a_distance_there_is_no_prediction(db, g):
    assert plan_progress.predict(db, 1, {**EVENT, **g}, tz.today()) is None


def test_the_event_line_has_the_target_and_the_change_since_the_start(db):
    best(db, 'before', day(-70), 10000, 3000)
    pid = plan(db, {'sport': 'Run', 'distance_km': 10, 'target_minutes': 45, 'date': day(30)})
    assert 'start of the plan' not in lines(db, pid)[0]['text']             # no change: only the first run
    best(db, 'now', day(-1), 10000, 2820)
    line, = lines(db, pid)
    assert line['text'] == '47:00. Your target is 45:00, 2\xa0min\xa0faster. This is 3\xa0min\xa0faster than at the start of the plan.'
    over = plan(db, {'sport': 'Run', 'distance_km': 10, 'date': day(-1)})
    assert lines(db, over) == []                                            # the event was yesterday


def test_the_ftp_and_the_run_pace_against_their_targets(db):
    training_load.set_threshold(db, 1, 'ftp', 200, day(-100))
    training_load.set_threshold(db, 1, 'ftp', 225, day(-3))
    pid = plan(db, {'kind': 'fitness', 'target_ftp': 250, 'target_pace_s': 240})
    ftp, pace = lines(db, pid)
    assert ftp['pct'] == 50 and ftp['text'] == '225\xa0W. Your target is 250\xa0W. It was 200\xa0W at the start of the plan.' and ftp['hint'] is None
    assert pace['pct'] is None and 'does not know your threshold run pace' in pace['text']
    training_load.set_threshold(db, 1, 'ftp', 255, day())
    assert lines(db, pid)[0]['pct'] == 100 and 'You reached' in lines(db, pid)[0]['text']


def test_figures_from_the_ai_that_are_not_possible_are_left_out():
    got = plan_progress.clean('event', {'sport': 'Triathlon!', 'distance_km': '10', 'climb_m': -5, 'target_minutes': True, 'target_ftp': 9000})
    assert set(got.values()) == {None}
    assert plan_progress.clean('fitness', {'sport': 'Ride', 'distance_km': 10, 'target_ftp': 250}) == {
        'sport': None, 'distance_km': None, 'climb_m': None, 'target_minutes': None, 'target_ftp': 250, 'target_pace_s': None}


@pytest.mark.parametrize('system', ['metric', 'imperial'])
def test_the_form_keeps_what_was_typed_in_the_athletes_units(client, db, system):
    db.execute('UPDATE Settings SET units=?', [system])
    pid = plan(db, {}, state='draft')
    typed = {'sport': 'Ride', 'distance': '100', 'climb': '1500', 'time': '5:30', 'ftp': '260', 'pace': '7:15'}
    assert client.post(f'/training/plan/{pid}/goal/0', data=typed).headers['Location'].endswith(f'/training/plan/{pid}')
    g, = training_plan.plan(db, 1, pid)['goals']
    assert g['distance_km'] == pytest.approx(100 if system == 'metric' else 160.934, abs=0.01) and g['target_minutes'] == 330 and g['text'] == 'The race'
    page = client.get(f'/training/plan/{pid}').get_data(as_text=True)
    for v in ('value="100"', 'value="1500"', 'value="5:30:00"', 'value="260"', 'value="7:15"'):
        assert v in page, v
    for bad in ({'distance': 'far'}, {'distance': '99999'}, {'time': '90'}, {'pace': '7'}, {'ftp': 'nan'}):
        assert 'error=' in client.post(f'/training/plan/{pid}/goal/0', data=bad).headers['Location'], bad
    assert training_plan.plan(db, 1, pid)['goals'] == [g]
    assert client.post(f'/training/plan/{pid}/goal/1', data=typed).status_code == 404


def test_the_card_is_on_the_dashboard_with_a_plan_or_a_workout_only(client, db):
    def shown(url='/dashboard'):
        return 'id="trainingCard"' in client.get(url).get_data(as_text=True)
    activity(db, 'a', day(-1))
    assert not shown()
    workout(db, day(20))
    assert not shown()                                                      # too far away
    workout(db, day(2), title='Tempo')
    assert shown() and not shown('/dashboard?rider=friends') or features.on('friends', 1)
    best(db, 'r', day(-1), 10000, 3000)
    plan(db, {'sport': 'Run', 'distance_km': 10, 'date': day(30)})
    page = client.get('/dashboard').get_data(as_text=True)
    assert 'Spring plan' in page and 'Predicted time' in page and 'Tempo' in page
    features.save(db, 1, {'training'})
    db.commit()
    assert not shown()


def test_the_card_has_the_workouts_of_the_next_day_that_has_one(db):
    workout(db, day(2), title='Later')
    workout(db, day(1), title='First', steps=STEADY)
    got = plan_progress.card(db, 1)
    assert [w['title'] for w in got['next']] == ['First'] and not got['is_today'] and got['plan'] is None
    assert plan_progress.card(db, 2) is None


def test_the_apps_get_the_same_lines(phone):  # noqa: F811
    import database
    with phone.app_.app_context():
        db = database.get_db()
        training_load.set_threshold(db, 1, 'ftp', 225, day(-3))
        plan(db, {'kind': 'fitness', 'target_ftp': 250}, start=-2)
    g, = _get(phone)['plan']['goals']
    assert g == {'text': 'The race', 'days': None, 'lines': [{'label': 'FTP', 'text': '225\xa0W. Your target is 250\xa0W.', 'hint': None, 'pct': 0}]}
