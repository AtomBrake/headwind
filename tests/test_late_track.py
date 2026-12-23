"""A route that reaches Apple Health after its workout was sent (services/late_track.py): the same client_id comes again with a track, which goes
on the activity already here."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

import database
from services import streams as stream_store
from tests.test_phone_sport_bike import gpx, phone  # noqa: F401  (phone is a fixture)
from tests.test_uploads import known, one_moment, send, sql

_Thread = threading.Thread
START = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)
RIDE = gpx(start=START, seconds=900, step=0.00006)                       # about 6 km in 15 minutes
WALK = gpx('walking', start=START, seconds=900, step=0.00001)            # about 1 km
OTHER = gpx(start=START, seconds=900, step=0.00007)


def session(phone, sport, client_id, distance, **more):
    r = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': sport, 'start': '2026-10-12T10:00:00+01:00', 'duration_s': 905, 'distance_m': distance, 'source': 'ios', 'client_id': client_id,
        'name': 'Morning Ride', **more})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['id']


def act(phone, act_id):
    with phone.app_.app_context():
        d = database.get_db()
        r = d.execute(f'SELECT *, {stream_store.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
        return dict(r) if r else None


def no_track(phone, *ids):
    return phone.post('/api/v1/activities/known', headers=phone.H, json={'client_ids': list(ids), 'no_track': True}).get_json()['no_track']


def points(row):
    return len(json.loads(row['streams'] or '{}').get('latlng', {}).get('data', []))


def segment(phone, sport, step):
    """A segment along the middle of the test track."""
    line = [[51.5 + i * step, -0.1] for i in range(200, 700, 5)]
    with phone.app_.app_context():
        from services import segments
        d = database.get_db()
        cols = {r[1] for r in d.execute('PRAGMA table_info(Segment)')}
        vals = {'name': 'Straight', 'sport': sport, 'startLat': line[0][0], 'startLng': line[0][1], 'endLat': line[-1][0], 'endLng': line[-1][1],
                'distance': segments._haversine(*line[0], *line[-1]) if hasattr(segments, '_haversine') else 500 * step * 111195,
                'polyline': json.dumps(line)}
        vals = {k: v for k, v in vals.items() if k in cols}
        d.execute(f"INSERT INTO Segment ({','.join(vals)}) VALUES ({','.join('?' * len(vals))})", list(vals.values()))
        d.commit()


@pytest.fixture
def weather(monkeypatch):
    got = {'weatherTempC': 12.0, 'weatherWindKph': 10.0, 'weatherGustKph': 15.0, 'weatherWindDir': 90, 'weatherHumidity': 60, 'weatherRainMm': 0.0,
           'weatherCode': 3, 'weatherSummary': 'Cloudy, 12°C', 'weatherWindRel': None}
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: dict(got))


@pytest.mark.parametrize('sport, track, distance', [('Ride', RIDE, 5800), ('Walk', WALK, 950), ('Run', RIDE, 5800)], ids=['ride', 'walk', 'run'])
def test_a_late_route_goes_on_the_activity_and_everything_is_worked_out(phone, weather, sport, track, distance):
    segment(phone, 'ride' if sport == 'Ride' else 'foot', 0.00006 if track is RIDE else 0.00001)
    aid = session(phone, sport, 'ah_late', distance, calories=210)
    assert no_track(phone, 'ah_late') == ['ah_late'] and points(act(phone, aid)) == 0
    r = send(phone, track, sport=sport, client_id='ah_late', calories='210')
    assert r.status_code == 200
    assert r.get_json() == {'status': 'exists', 'created': False, 'id': aid, 'duplicate': None, 'track_added': True}
    a = act(phone, aid)
    assert sql(phone, 'SELECT COUNT(*) FROM Activity') == [(1,)] and sql(phone, 'SELECT COUNT(*) FROM ActivityDuplicate') == [(0,)]
    assert (a['clientId'], a['sportType'], a['source'], points(a)) == ('ah_late', sport, 'ios', 900)
    assert a['startLat'] == pytest.approx(51.5) and a['weatherTempC'] == 12.0 and a['calories'] == 210
    assert a['distance'] != distance and a['elapsedTime'] == 899 and a['startDateLocal'][:19] == '2026-10-12T10:00:00'
    assert a['averageSpeed'] == pytest.approx(a['distance'] / a['movingTime'], rel=0.02)
    assert len(sql(phone, 'SELECT * FROM SegmentEffort WHERE activityId=?', [aid])) == 1
    if sport != 'Walk':
        assert sql(phone, f"SELECT COUNT(*) FROM {'BestEffortKm' if sport == 'Ride' else 'SportEffort'} WHERE activityId=?", [aid])[0][0] > 0
    assert no_track(phone, 'ah_late') == [] and known(phone, 'ah_late') == ['ah_late']
    page = phone.get(f'/activities/{aid}')
    assert page.status_code in (200, 302)
    assert phone.get(f'/api/v1/activities/{aid}', headers=phone.H).get_json()['id'] == aid


def test_it_ends_with_the_figures_an_upload_with_the_track_would_have_had(phone, weather):
    from services import duplicates
    sql(phone, "INSERT INTO WeightLog (riderId, logDate, weightKg, source) VALUES (1, '2026-10-01', 80, 'manual')")
    for sport, track in (('Ride', RIDE), ('Walk', WALK)):
        aid = session(phone, sport, 'ah_a', 1000)
        send(phone, track, sport=sport, client_id='ah_a')
        late = act(phone, aid)
        assert phone.delete(f'/api/v1/activities/{aid}', headers=phone.H).status_code == 200
        fresh = act(phone, send(phone, track, sport=sport, client_id='ah_b').get_json()['id'])
        skip = {'id', 'clientId', 'name', 'createdAt', 'updatedAt', 'rawData'}
        assert {k: v for k, v in late.items() if k not in skip} == {k: v for k, v in fresh.items() if k not in skip}
        assert duplicates.quality(late) == duplicates.quality(fresh)
        phone.delete(f"/api/v1/activities/{fresh['id']}", headers=phone.H)


def test_a_timed_ride_counts_as_typed_in_only_until_it_has_its_track(phone):
    from services import duplicates
    aid = session(phone, 'Ride', 'ah_r', 4800)
    assert aid.startswith('man_') and duplicates.is_manual(act(phone, aid))
    send(phone, RIDE, sport='Ride', client_id='ah_r')
    a = act(phone, aid)
    assert not duplicates.is_manual(a) and duplicates.source_label(a) == 'Phone or file' and 'typed in by hand' not in duplicates.quality(a)[1]
    assert duplicates.is_manual({**a, 'source': 'converted'}) and duplicates.is_manual({**a, 'source': None})


def test_what_the_athlete_changed_is_kept(phone, weather):
    aid = session(phone, 'Ride', 'ah_e', 4800, calories=333)
    sql(phone, """UPDATE Activity SET name='To the sea', notes='Windy', sportType='GravelRide', type='GravelRide', bikeId=2, commute=1,
                  weatherCode=95, weatherSummary='Storm', weatherSource='manual' WHERE id=?""", [aid])
    sql(phone, "INSERT INTO ActivityPhoto (activityId, filename) VALUES (?, 'act_x.jpg')", [aid])
    assert send(phone, RIDE, sport='Ride', name='Another.gpx', client_id='ah_e', bike_id='1').get_json()['track_added']
    a = act(phone, aid)
    assert (a['name'], a['notes'], a['sportType'], a['bikeId'], a['commute'], a['calories']) == ('To the sea', 'Windy', 'GravelRide', 2, 1, 333)
    assert (a['weatherSource'], a['weatherCode'], a['weatherTempC']) == ('manual', 95, 12.0) and points(a) == 900
    assert sql(phone, 'SELECT activityId FROM ActivityPhoto') == [(aid,)]


def test_a_bike_or_kit_taken_off_stays_off(phone):
    ride, walk = session(phone, 'Ride', 'ah_1', 5800), session(phone, 'Walk', 'ah_2', 1000, start='2026-10-13T10:00:00+01:00')
    sql(phone, 'UPDATE Activity SET bikeId=NULL, bikeAuto=1, kitId=NULL, kitAuto=1')
    send(phone, RIDE, sport='Ride', client_id='ah_1')
    send(phone, gpx('walking', start=START.replace(day=13), seconds=900, step=0.00001), sport='Walk', client_id='ah_2')
    assert [(points(a), a['bikeId'], a['kitId']) for a in (act(phone, ride), act(phone, walk))] == [(900, None, None)] * 2


def test_a_sport_changed_from_ride_to_run_keeps_its_id_and_gets_a_runs_times(phone):
    aid = session(phone, 'Ride', 'ah_c', 4800)
    with phone.app_.app_context():
        from services import convert
        d = database.get_db()
        convert.change_sport(d, 'ride', aid, 'Run')
        d.commit()
    send(phone, RIDE, sport='Ride', client_id='ah_c')
    a = act(phone, aid)
    assert (a['sportType'], points(a), a['source']) == ('Run', 900, 'ios')
    assert sql(phone, 'SELECT COUNT(*) FROM BestEffortKm') == [(0,)] and sql(phone, 'SELECT COUNT(*) FROM SportEffort')[0][0] > 0


def test_a_figure_the_athlete_set_by_answering_a_check_is_kept(phone):
    aid = session(phone, 'Walk', 'ah_f', 950)
    with phone.app_.app_context():
        from services import checks
        d = database.get_db()
        checks.record(d, aid, 'looks_wrong', 'The real start', 'set_start', before={'startDateLocal': 'x'}, after={'startDateLocal': 'y'})
        d.execute("UPDATE Activity SET startDate='2026-10-11T09:00:00', startDateLocal='2026-10-11T10:00:00' WHERE id=?", [aid])
        d.commit()
    send(phone, WALK, sport='Walk', client_id='ah_f')
    a = act(phone, aid)
    assert (a['startDate'], a['startDateLocal'], points(a)) == ('2026-10-11T09:00:00', '2026-10-11T10:00:00', 900)


@pytest.mark.parametrize('sport, track', [('Ride', RIDE), ('Walk', WALK)], ids=['ride', 'walk'])
def test_sending_it_again_changes_nothing_and_a_track_is_never_replaced(phone, sport, track):
    aid = session(phone, sport, 'ah_again', 1000)
    send(phone, track, sport=sport, client_id='ah_again')
    before = act(phone, aid)
    for data in (track, OTHER):
        r = send(phone, data, sport=sport, client_id='ah_again').get_json()
        assert r == {'status': 'exists', 'created': False, 'id': aid, 'duplicate': None}
    assert act(phone, aid) == before and sql(phone, 'SELECT COUNT(*) FROM Activity') == [(1,)]
    first = send(phone, gpx(start=START.replace(hour=15), seconds=900), sport='Ride', client_id='ah_whole').get_json()['id']      # came with its track
    before = act(phone, first)
    assert 'track_added' not in send(phone, OTHER, sport='Ride', client_id='ah_whole').get_json() and act(phone, first) == before


def test_a_route_that_is_one_moment_or_unreadable_changes_nothing(phone):
    aid = session(phone, 'Walk', 'ah_bad', 1000)
    before = act(phone, aid)
    assert send(phone, one_moment(), sport='Walk', client_id='ah_bad').get_json()['status'] == 'exists'
    assert send(phone, b'not a gpx', sport='Walk', client_id='ah_bad').status_code == 422
    assert act(phone, aid) == before and no_track(phone, 'ah_bad') == ['ah_bad']


@pytest.mark.parametrize('sport, track', [('Ride', RIDE), ('Walk', WALK)], ids=['ride', 'walk'])
@pytest.mark.parametrize('emptied', [False, True])
def test_a_deleted_activity_stays_deleted(phone, sport, track, emptied):
    aid = session(phone, sport, 'ah_gone', 1000)
    assert phone.delete(f'/api/v1/activities/{aid}', headers=phone.H).status_code == 200
    if emptied:                                                              # its days in Recently deleted are over: only the id is left
        sql(phone, "UPDATE ActivityDuplicate SET rowJson='{}', streams=NULL")
    r = send(phone, track, sport=sport, client_id='ah_gone')
    assert r.status_code == 200 and not r.get_json()['created'] and 'track_added' not in r.get_json()
    assert sql(phone, 'SELECT COUNT(*) FROM Activity') == [(0,)] and sql(phone, 'SELECT id, status FROM ActivityDuplicate') == [(aid, 'deleted')]
    assert known(phone, 'ah_gone') == ['ah_gone'] and no_track(phone, 'ah_gone') == []


def garmin(phone, sport, track=RIDE, hr=140, map=True, **cols):
    """The same session from a Garmin, as its sync stores it."""
    with phone.app_.app_context():
        from services import duplicates
        from services.parser import parse_gpx
        d = database.get_db()
        p = parse_gpx(track, stopped_speed=0.2)
        row = {'id': 'garmin_5', 'riderId': 1, 'type': sport, 'sportType': sport, 'name': 'London Cycling', 'startDate': '2026-10-12T09:00:00',
               'startDateLocal': '2026-10-12T10:00:00', 'distance': p['distance'], 'movingTime': 890, 'elapsedTime': 899, 'averageSpeed': p['distance'] / 890,
               'averageHeartrate': hr, 'rawData': '{}', **cols}
        d.execute(f"INSERT INTO Activity ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        if map:
            stream_store.save(d, row['id'], p['streams'])
        res = duplicates.resolve(d, row['id'])
        d.commit()
        return res


@pytest.mark.parametrize('sport, track, distance', [('Ride', RIDE, 6000), ('Walk', WALK, 1000)], ids=['ride', 'walk'])
def test_one_set_aside_behind_a_better_recording_gets_its_track_there(phone, sport, track, distance):
    aid = session(phone, sport, 'ah_dup', distance)
    assert garmin(phone, sport, track)['parked'] == aid
    kept = act(phone, 'garmin_5')
    assert no_track(phone, 'ah_dup') == ['ah_dup']
    r = send(phone, track, sport=sport, client_id='ah_dup').get_json()
    assert (r['status'], r['id'], r['duplicate']) == ('exists', 'garmin_5', None)
    assert act(phone, 'garmin_5') == kept and sql(phone, 'SELECT id FROM Activity') == [('garmin_5',)]
    assert sql(phone, 'SELECT id, primaryId, status, source FROM ActivityDuplicate') == [(aid, 'garmin_5', 'parked', 'Phone or file')]
    with phone.app_.app_context():
        from services import duplicates
        d = database.get_db()
        copy = duplicates.parked_row(d, aid)
        assert points(copy) == 900 and copy['clientId'] == 'ah_dup'
        assert duplicates.swap(d, aid) == aid                                # chosen by the athlete later, it has its map
        d.commit()
    assert points(act(phone, aid)) == 900 and no_track(phone, 'ah_dup') == []


def test_one_set_aside_takes_the_place_of_a_recording_its_track_now_beats(phone):
    aid = session(phone, 'Ride', 'ah_win', 6000)
    res = garmin(phone, 'Ride', RIDE, hr=None, id='2241486599', name='Box Hill loop', notes='With Sam', bikeId=2, map=False)
    assert res['parked'] == aid                                              # a recording with no track, but typed-in loses to it
    r = send(phone, RIDE, sport='Ride', client_id='ah_win').get_json()
    assert (r['status'], r['id'], r['track_added']) == ('exists', aid, True)
    assert r['duplicate']['kept'] == aid and r['duplicate']['parked'] == '2241486599'
    a = act(phone, aid)
    assert (points(a), a['name'], a['notes'], a['bikeId']) == (900, 'Box Hill loop', 'With Sam', 2)
    assert sql(phone, 'SELECT id FROM Activity') == [(aid,)]                  # one of them, and the other is still there to go back to
    assert sql(phone, 'SELECT id, primaryId, status FROM ActivityDuplicate') == [('2241486599', aid, 'parked')]
    assert sql(phone, 'SELECT COUNT(*) FROM BestEffortKm WHERE activityId=?', [aid])[0][0] > 0
    assert send(phone, RIDE, sport='Ride', client_id='ah_win').get_json()['id'] == aid


def test_the_recording_the_athlete_chose_or_cropped_stays(phone):
    from services import duplicates
    aid = session(phone, 'Ride', 'ah_ch', 6000)
    garmin(phone, 'Ride', RIDE, hr=None, id='2241486599', map=False)
    sql(phone, 'UPDATE ActivityDuplicate SET reason=?', [duplicates.CHOSEN])
    assert send(phone, RIDE, sport='Ride', client_id='ah_ch').get_json()['id'] == '2241486599'
    assert sql(phone, 'SELECT id FROM Activity') == [('2241486599',)]
    assert sql(phone, 'SELECT id, reason FROM ActivityDuplicate') == [(aid, duplicates.CHOSEN)] and no_track(phone, 'ah_ch') == []


def test_one_set_aside_whose_track_measures_another_distance_is_not_brought_back_as_its_own(phone):
    aid = session(phone, 'Walk', 'ah_far', 1000)
    garmin(phone, 'Walk', WALK)
    late = gpx('walking', start=START.replace(minute=5), seconds=500, step=0.00001)       # the route began five minutes in
    assert send(phone, late, sport='Walk', client_id='ah_far').get_json()['id'] == 'garmin_5'
    assert sql(phone, 'SELECT id FROM Activity') == [('garmin_5',)] and sql(phone, 'SELECT id FROM ActivityDuplicate') == [(aid,)]


@pytest.mark.parametrize('sport, track', [('Ride', RIDE), ('Walk', WALK)], ids=['ride', 'walk'])
def test_a_copy_discarded_or_deleted_with_the_one_kept_does_not_come_back(phone, sport, track):
    aid = session(phone, sport, 'ah_dis', 1000 if sport == 'Walk' else 6000)
    garmin(phone, sport, track)
    with phone.app_.app_context():
        from services import duplicates
        d = database.get_db()
        assert duplicates.discard(d, aid)
        d.commit()
    assert known(phone, 'ah_dis') == ['ah_dis'] and no_track(phone, 'ah_dis') == []
    assert send(phone, track, sport=sport, client_id='ah_dis').get_json()['id'] == 'garmin_5'
    assert sql(phone, 'SELECT id FROM Activity') == [('garmin_5',)]
    phone.delete('/api/v1/activities/garmin_5', headers=phone.H)
    assert not send(phone, track, sport=sport, client_id='ah_dis').get_json()['created'] and sql(phone, 'SELECT id FROM Activity') == []


def test_two_kept_apart_stay_apart(phone):
    aid = session(phone, 'Ride', 'ah_both', 6000)
    garmin(phone, 'Ride', RIDE)
    with phone.app_.app_context():
        from services import duplicates
        d = database.get_db()
        duplicates.keep_both(d, aid)
        d.commit()
    assert send(phone, RIDE, sport='Ride', client_id='ah_both').get_json()['track_added']
    assert sorted(sql(phone, 'SELECT id FROM Activity')) == [('garmin_5',), (aid,)] and points(act(phone, aid)) == 900


def test_one_stored_before_client_ids_were_kept_gets_its_track(phone):
    aid = session(phone, 'Ride', 'ah_old', 4800)
    sql(phone, 'UPDATE Activity SET clientId=NULL')
    assert no_track(phone, 'ah_old') == ['ah_old']
    assert send(phone, RIDE, sport='Ride', client_id='ah_old').get_json()['id'] == aid
    assert (act(phone, aid)['clientId'], points(act(phone, aid))) == ('ah_old', 900)


def test_the_track_isnt_added_when_the_activity_went_while_the_weather_was_asked(phone, monkeypatch):
    monkeypatch.setattr(threading, 'Thread', _Thread)                  # the phone fixture's stand-in never starts one
    aid = session(phone, 'Walk', 'ah_race', 1000)

    def ask(*a, **k):                           # another request, in a thread of its own as the server's are: its log id stays its own
        with ThreadPoolExecutor(1) as other:
            gone = other.submit(lambda: phone.app_.test_client().delete(f'/api/v1/activities/{aid}', headers=phone.H))
            assert gone.result().status_code == 200
    monkeypatch.setattr('services.weather.fetch_weather', ask)
    r = send(phone, WALK, sport='Walk', client_id='ah_race')
    assert r.status_code == 200 and not r.get_json()['created'] and sql(phone, 'SELECT id FROM Activity') == []


def test_an_older_app_gets_the_reply_it_knows(phone):
    session(phone, 'Walk', 'ah_o', 1000)
    ask = lambda **b: phone.post('/api/v1/activities/known', headers=phone.H, json={'client_ids': ['ah_o', 'ah_never'], **b}).get_json()
    assert ask() == {'known': ['ah_o']}
    assert ask(no_track=True) == {'known': ['ah_o'], 'no_track': ['ah_o']}
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 15
