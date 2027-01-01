"""Workouts from Apple Health that say nothing new (services/rewritten.py): one that an app saved again, so that it has a new UUID, and one with no
track of an activity that has a track. Recordings made here."""
import json

import pytest

import database
from tests.test_late_track import RIDE, WALK, act, garmin, no_track, points, session, sql
from tests.test_phone_sport_bike import gpx, phone  # noqa: F401  (phone is a fixture)
from tests.test_uploads import known, send


def again(phone, sport, client_id, distance, **more):
    """A session as `session` sends it, which the server need not store."""
    return phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': sport, 'start': '2026-10-12T10:00:00+01:00', 'duration_s': 905, 'distance_m': distance, 'source': 'ios', 'client_id': client_id,
        'name': 'Morning Ride', **more}).get_json()


def copies(phone):
    return sql(phone, 'SELECT id, status FROM ActivityDuplicate ORDER BY id')


@pytest.mark.parametrize('sport, distance, more', [('Ride', 6000, {'calories': 300}), ('Walk', 1000, {'avg_hr': 110}), ('Strength', None, {'calories': 90})])
def test_a_workout_saved_again_in_apple_health_is_the_one_already_here(phone, sport, distance, more):  # noqa: F811
    aid = session(phone, sport, 'ah_1', distance, **more)
    for cid in ('ah_2', 'ah_3', 'ah_2'):
        r = again(phone, sport, cid, distance, **more)
        assert (r['status'], r['created'], r['id']) == ('exists', False, aid)
    assert sql(phone, 'SELECT id, clientId FROM Activity') == [(aid, 'ah_1')] and copies(phone) == []
    assert known(phone, 'ah_1', 'ah_2', 'ah_3', 'ah_4') == ['ah_1', 'ah_2', 'ah_3']


@pytest.mark.parametrize('change', [{'duration_s': 909}, {'distance_m': 1010}, {'start': '2026-10-12T10:00:20+01:00'}, {'avg_hr': 120}, {'calories': 200}])
def test_one_that_differs_is_a_recording_of_its_own(phone, change):  # noqa: F811
    session(phone, 'Walk', 'ah_1', 1000, calories=100)
    again(phone, 'Walk', 'ah_2', 1000, **{'calories': 100, **change})
    assert [s for _, s in copies(phone)] == ['parked'] and sql(phone, 'SELECT COUNT(*) FROM UploadAlias') == [(0,)]


def test_only_apple_healths_own_are_compared(phone):  # noqa: F811
    session(phone, 'Walk', 'rec-1', 1000)
    again(phone, 'Walk', 'ah_1', 1000)
    again(phone, 'Walk', 'rec-2', 1000)
    assert len(copies(phone)) == 2


@pytest.mark.parametrize('sport, track', [('Ride', RIDE), ('Walk', WALK)])
def test_one_with_a_track_is_the_same_only_with_the_same_points(phone, sport, track):  # noqa: F811
    aid = send(phone, track, sport=sport, client_id='ah_1').get_json()['id']
    r = send(phone, track, sport=sport, client_id='ah_2').get_json()
    assert (r['status'], r['id']) == ('exists', aid) and copies(phone) == [] and known(phone, 'ah_2') == ['ah_2']
    if sport == 'Walk':                                 # the import of a ride already finds one by its start and distance
        send(phone, track.replace(b'lon="-0.1', b'lon="-0.1001'), sport=sport, client_id='ah_3')
        assert [s for _, s in copies(phone)] == ['parked']


def test_a_route_that_arrives_under_the_new_id_goes_on_the_activity(phone):  # noqa: F811
    aid = session(phone, 'Walk', 'ah_1', 1000)
    again(phone, 'Walk', 'ah_2', 1000)
    assert no_track(phone, 'ah_2') == ['ah_2']
    r = send(phone, WALK, sport='Walk', client_id='ah_2').get_json()
    assert r['track_added'] and r['id'] == aid and points(act(phone, aid)) == 900
    assert no_track(phone, 'ah_1', 'ah_2') == [] and copies(phone) == []


def test_a_deleted_one_saved_again_stays_deleted(phone):  # noqa: F811
    aid = session(phone, 'Walk', 'ah_1', 1000)
    phone.delete(f'/api/v1/activities/{aid}', headers=phone.H)
    assert again(phone, 'Walk', 'ah_2', 1000)['created'] is False
    assert sql(phone, 'SELECT id FROM Activity') == [] and known(phone, 'ah_2') == ['ah_2']


def test_another_athletes_is_not_this_ones(phone):  # noqa: F811
    session(phone, 'Walk', 'ah_1', 1000)
    sql(phone, 'UPDATE Activity SET riderId=2')
    assert again(phone, 'Walk', 'ah_2', 1000)['created']


def test_one_with_no_track_is_not_kept_behind_a_recording_that_has_one(phone):  # noqa: F811
    aid = send(phone, RIDE, sport='Ride', client_id='rec-1').get_json()['id']
    far = act(phone, aid)['distance']
    for n, start in enumerate(('10:00:30', '10:00:30', '10:00:00')):
        r = again(phone, 'Ride', f'ah_{n}', far, start=f'2026-10-12T{start}+01:00', duration_s=880)
        assert (r['status'], r['id']) == ('exists', aid)
    assert {s for _, s in copies(phone)} == {'discarded'} and known(phone, 'ah_0', 'ah_1', 'ah_2') == ['ah_0', 'ah_1', 'ah_2']
    assert b'was also recorded by another device' not in phone.get(f'/activities/{aid}').data


def test_the_only_heart_rate_is_kept(phone):  # noqa: F811
    aid = send(phone, WALK, sport='Walk', client_id='rec-1').get_json()['id']
    assert act(phone, aid)['averageHeartrate'] is None
    again(phone, 'Walk', 'ah_1', act(phone, aid)['distance'], avg_hr=110)
    assert [s for _, s in copies(phone)] == ['parked']


def _put(d, dup_id, primary, client_id, created, reason='r', streams=None, **more):
    from services import streams as store
    row = {'id': dup_id, 'riderId': 1, 'clientId': client_id, 'sportType': 'Ride', 'startDate': '2026-10-12T09:00:00', 'startDateLocal': '2026-10-12T10:00:00',
           'distance': 6000.0, 'movingTime': 905, 'elapsedTime': 905, 'calories': 300, 'createdAt': created, 'streams': streams, **more}
    text, packed = store.apart(row)
    d.execute("INSERT INTO ActivityDuplicate (id, primaryId, riderId, source, reason, status, rowJson, streams) VALUES (?,?,1,'Manual entry',?,'parked',?,?)",
              [dup_id, primary, reason, text, packed])


def test_the_saved_copies_are_set_right_once(phone):  # noqa: F811
    from services import duplicates, rewritten
    with_track = send(phone, RIDE, sport='Ride', client_id='rec-1').get_json()['id']
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Activity (id, riderId, type, sportType, name, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData) "
                  "VALUES ('garmin_9', 1, 'Ride', 'Ride', 'Ride', '2026-09-01T09:00:00', '2026-09-01T10:00:00', 6000, 900, 905, '{}')")
        _put(d, 'man_a', with_track, 'ah_a', '2026-10-12 11:00:00')
        _put(d, 'man_b', with_track, 'ah_b', '2026-10-12 12:00:00', reason=duplicates.CHOSEN)
        _put(d, 'man_c', with_track, 'rec-c', '2026-10-12 12:00:00')
        track = json.dumps({'time': {'data': [0, 1]}, 'latlng': {'data': [[51.5, -0.1], [51.6, -0.1]]}})
        _put(d, 'man_d', with_track, 'ah_d', '2026-10-12 12:00:00', streams=track)
        _put(d, 'man_g2', 'garmin_9', 'ah_g2', '2026-10-12 12:00:00')          # no track on the one kept: one of the equal ones stays
        _put(d, 'man_g1', 'garmin_9', 'ah_g1', '2026-10-12 11:00:00')
        _put(d, 'man_g3', 'garmin_9', 'ah_g3', '2026-10-12 13:00:00', distance=6100.0)
        d.execute('UPDATE Settings SET healthCopiesDone=0')
        d.commit()
        res = rewritten.tidy(d)
        assert res['ran'] and sorted(a for a, _ in res['removed']) == ['man_a', 'man_g2']
        assert rewritten.tidy(d) == {'ran': False, 'removed': []}
    assert [i for i, s in copies(phone) if s == 'parked'] == ['man_b', 'man_c', 'man_d', 'man_g1', 'man_g3']
    assert known(phone, 'ah_g1', 'ah_g2') == ['ah_g1', 'ah_g2'] and sql(phone, 'SELECT clientId, sameAs FROM UploadAlias') == [('ah_g2', 'ah_g1')]


def test_where_a_recording_came_from():
    from services.duplicates import source_label
    said = lambda i, **k: source_label({'id': i, 'source': None, 'clientId': None, **k})
    assert [said('garmin_1'), said('123'), said('imp_1'), said('man_1'), said('man_1', clientId='ah_x'), said('wk_1', source='ios', clientId='ah_x'),
            said('imp_1', source='ios'), said('wk_1', source='android'), said('wk_1', source='phone')] == [
        'Garmin', 'Strava', 'File', 'Manual entry', 'Apple Health', 'Apple Health', 'iPhone or Apple Watch', 'Android phone', 'Phone']
