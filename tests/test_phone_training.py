"""The Training tab of the apps: GET /api/v1/training, its changes, and the planned workout an upload was recorded as
(services/phone_training.py, training_plan.link)."""
from datetime import timedelta

import pytest

import database
from services import features, training_load, training_plan, tz
from tests.test_ios_api import add, phone  # noqa: F401  (a fixture)
from tests.test_training import HARD


@pytest.fixture
def plan(phone):
    """plan(day, ...) keeps a workout `day` days from today, and returns its id."""
    def keep(n=0, sport='Ride', steps=HARD, important=False, rider=1):
        with phone.app_.app_context():
            db = database.get_db()
            day = (tz.today() + timedelta(days=n)).isoformat()
            wid = training_plan.add(db, rider, training_plan.clean_workout(
                {'day': day, 'sport': sport, 'title': 'Intervals', 'steps': steps, 'important': important}))
            db.commit()
        return wid
    return keep


def _get(phone):
    r = phone.get('/api/v1/training', headers=phone.H)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _workouts(got):
    return {w['id']: w for week in got['weeks'] for w in week['workouts']}


def _post(phone, path, **body):
    return phone.post(f'/api/v1/training/{path}', headers=phone.H, json=body)


def test_two_weeks_with_the_steps_in_sequence_and_the_targets_in_watts(phone, plan):
    with phone.app_.app_context():
        training_load.set_threshold(database.get_db(), 1, 'ftp', 200, '2020-01-01')
        database.get_db().commit()
    wid = plan()
    plan(21)                                                                # past next week
    plan(rider=2)
    got = _get(phone)
    assert [w['title'] for w in got['weeks']] == ['This week', 'Next week'] and list(_workouts(got)) == [wid]
    assert [w['other'] for w in got['weeks']] == [None, None]
    assert got['pending'] is False and got['plan'] is None
    w = _workouts(got)[wid]
    assert w['status'] == 'today' and w['status_text'] == 'Today' and w['hard']
    assert [s['kind'] for s in w['steps']] == ['warmup'] + ['work', 'recovery'] * 4             # the repeats written out
    assert [x['label'] for x in w['outline']] == ['Warm-up', '4 times', 'Work', 'Recovery']
    work = w['steps'][1]
    assert work['secs'] == 300 and work['metres'] is None
    assert work['target'] == {'metric': 'power', 'text': '190–210 W', 'unit': 'W', 'low': 190, 'high': 210}
    assert w['steps'][0]['target'] is None


def test_a_target_without_a_threshold_or_in_effort_has_words_only(phone, plan):
    wid = plan(steps=[{'kind': 'work', 'secs': 600, 'target': {'metric': 'power', 'low': 90, 'high': 95}},
                      {'kind': 'work', 'metres': 1000, 'target': {'metric': 'effort', 'low': 7, 'high': 8}}])
    power, effort = (s['target'] for s in _workouts(_get(phone))[wid]['steps'])
    assert power == {'metric': 'power', 'text': '90–95% of FTP', 'unit': None, 'low': None, 'high': None}
    assert effort['text'] == 'effort 7–8 of 10' and effort['low'] is None


def test_skip_and_take_it_back(phone, plan):
    wid, theirs = plan(), plan(rider=2)
    for _ in range(2):                                                      # a retry after a lost reply is no second change
        w = _workouts(_post(phone, f'workouts/{wid}/skip').get_json())[wid]
        assert w['skipped'] and w['status'] == 'skipped'
    assert not _workouts(_post(phone, f'workouts/{wid}/unskip').get_json())[wid]['skipped']
    assert _post(phone, f'workouts/{theirs}/skip').status_code == 404


def test_a_suggestion_is_accepted_and_undone(phone, plan, monkeypatch):
    from services import health
    monkeypatch.setattr(health, 'latest_recovery', lambda rid: {'date': tz.today().isoformat(), 'readiness': 20, 'readiness_reasons': ['HRV is low']})
    wid = plan()
    s, = _get(phone)['suggestions']
    assert s['id'] == wid and s['action'] == 'ease'
    w = _workouts(_post(phone, 'suggestion', id=wid, action='ease').get_json())[wid]
    assert w['can_undo'] and w['title'] == 'Easy instead of Intervals' and w['changed'] == s['reason']
    assert _post(phone, 'suggestion', id=wid, action='ease').status_code == 409
    w = _workouts(_post(phone, f'workouts/{wid}/undo').get_json())[wid]
    assert w['title'] == 'Intervals' and not w['can_undo']


def _session(phone, client_id, **more):
    r = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': 'Yoga', 'start': f'{tz.today().isoformat()}T0{len(client_id)}:00:00+00:00', 'duration_s': 1800, 'client_id': client_id, 'source': 'ios', **more})
    assert r.status_code == 201, r.get_json()
    return str(r.get_json()['id'])


def test_an_upload_says_which_workout_it_was(phone, plan):
    first, second = plan(), plan(1, sport='Run')
    aid = _session(phone, 'a', workout_id=second)                           # another sport and another day
    got = _workouts(_get(phone))
    assert got[first]['activity'] is None and got[second]['activity']['id'] == aid
    _session(phone, 'bb', workout_id=second)                                # done a second time: the first stays
    assert _workouts(_get(phone))[second]['activity']['id'] == aid
    with phone.app_.app_context():
        db = database.get_db()
        a = db.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()
        assert training_plan.for_activity(db, a, {})['workout']['id'] == second
        db.execute('DELETE FROM Activity WHERE id=?', [aid])
        db.commit()
    assert _workouts(_get(phone))[second]['activity'] is None
    again = _session(phone, 'ccc', workout_id=second)
    assert _workouts(_get(phone))[second]['activity']['id'] == again


def test_the_link_follows_a_merged_copy_and_a_restored_activity(phone, plan):
    wid = plan(1, sport='Run')                                              # planned for tomorrow, thus only the link finds it
    aid = _session(phone, 'a', workout_id=wid)
    add(phone, 'garmin_1', 'Yoga', (tz.today() - timedelta(days=9)).isoformat())
    with phone.app_.app_context():
        db = database.get_db()
        row = dict(db.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone())
        db.execute('DELETE FROM Activity WHERE id=?', [aid])
        db.commit()
    assert _workouts(_get(phone))[wid]['activity'] is None                  # deleted
    with phone.app_.app_context():
        db = database.get_db()
        db.execute("INSERT INTO ActivityDuplicate (id, primaryId, source, reason, status, rowJson) VALUES (?,'garmin_1','ios','x','parked','{}')", [aid])
        db.commit()
    assert _workouts(_get(phone))[wid]['activity']['id'] == 'garmin_1'      # merged with the watch's own recording
    with phone.app_.app_context():
        db = database.get_db()
        db.execute('DELETE FROM ActivityDuplicate')
        db.execute(f"INSERT INTO Activity ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        db.commit()
    assert _workouts(_get(phone))[wid]['activity']['id'] == aid             # restored


def test_an_upload_with_another_athletes_workout_or_none_still_arrives(phone, plan):
    theirs = plan(rider=2)
    _session(phone, 'a', workout_id=theirs)
    _session(phone, 'bb', workout_id='x')
    with phone.app_.app_context():
        assert database.get_db().execute('SELECT activityId FROM PlannedWorkout WHERE id=?', [theirs]).fetchone()[0] is None


def test_a_linked_activity_is_not_a_second_workout_of_its_day(phone, plan):
    done, other = plan(sport='Run'), plan(sport='Yoga')
    _session(phone, 'a', workout_id=done)
    got = _workouts(_get(phone))
    assert got[done]['activity'] and got[other]['activity'] is None


def test_with_training_off_it_is_refused(phone, plan):
    wid = plan()
    with phone.app_.app_context():
        features.save(database.get_db(), 1, {'training'})
        database.get_db().commit()
    r = phone.get('/api/v1/training', headers=phone.H)
    assert r.status_code == 403 and r.get_json()['feature_off'] == 'training'
    assert _post(phone, f'workouts/{wid}/skip').status_code == 403
