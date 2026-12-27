"""Picking many activities on a list and acting on them at once (services/bulk.py, /activities/bulk*), and the GPX export's times. Full app, throwaway DB."""
import io
import json
import zipfile

import pytest

import app as app_module
import config
import database
from services import credentials, duplicates
from services.sports import RIDE_SQL
from services import streams as _streams

TRACK = json.dumps({'latlng': {'data': [[51.5 + i * 1e-4, -2.6] for i in range(50)]}, 'time': {'data': list(range(0, 500, 10))},
                    'altitude': {'data': [10.0] * 50}})


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    pushed = []
    monkeypatch.setattr('services.mqtt.push_later', lambda nutrition_only=False: pushed.append('workout' if nutrition_only else 'ride'))
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Sam', 0)")
        db.execute("INSERT INTO Bike (id, riderId, name, kind) VALUES (1, 1, 'Road bike', 'road'), (2, 2, 'Sam''s bike', 'road')")
        for i in range(1, 5):
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, flagReason) "
                       "VALUES (?, 'Ride', 'Ride', 1, ?, ?, 20000, 3600, 3600, ?)",
                       [f'r{i}', f'2026-07-0{i}T07:00:00', f'2026-07-0{i}T08:00:00', 'only 45 m long' if i == 4 else None])
            _streams.save(db, f'r{i}', TRACK)
        db.execute("INSERT INTO Activity (id, riderId, sportType, startDateLocal, distance, movingTime, source) VALUES ('wk1', 1, 'Walk', '2026-07-05T09:00:00', 3000, 1800, 'android')")
        db.execute("INSERT INTO Activity (id, riderId, sportType, startDateLocal, distance, movingTime, source) VALUES ('garmin_9', 1, 'Swim', '2026-07-06T09:00:00', 1500, 1800, 'garmin')")
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    c.pushed = pushed
    return c


def q(client, sql, args=()):
    with client.application.app_context():
        return database.get_db().execute(sql, args).fetchall()


def bulk(client, action, ids, **form):
    return client.post('/activities/bulk', data={'action': action, 'id': ids, 'back': '/dashboard', **form})


def test_delete_mixes_rides_and_workouts_and_refreshes_once(client):
    r = bulk(client, 'delete', ['r1', 'r2', 'wk1', 'garmin_9', 'nope'])
    assert r.status_code == 302 and r.headers['Location'].endswith('/dashboard')
    assert [x[0] for x in q(client, 'SELECT id FROM Activity ORDER BY id')] == ['r3', 'r4']
    assert q(client, f'SELECT COUNT(*) FROM Activity WHERE NOT {RIDE_SQL}')[0][0] == 0
    with client.application.app_context():
        db = database.get_db()
        assert duplicates.is_deleted(db, 'r1') and duplicates.is_deleted(db, 'garmin_9')     # a re-sync won't bring them back
    assert client.pushed == ['ride']                    # once for the batch: the full update covers the workouts' nutrition sensors
    with client.session_transaction() as s:
        assert 'Deleted 4 activities. 1 could not be changed.' in str(s.get('_flashes'))


def test_change_type_bike_rename_and_flags(client):
    bulk(client, 'sport', ['r1', 'wk1'], sport='VirtualRide')
    assert q(client, "SELECT sportType FROM Activity WHERE id='r1'")[0][0] == 'VirtualRide'
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE sportType='VirtualRide'")[0][0] == 2          # the walk became an indoor ride

    bulk(client, 'bike', ['r2', 'r3'], bike='1')
    assert {x[0] for x in q(client, "SELECT bikeId FROM Activity WHERE id IN ('r2','r3')")} == {1}
    bulk(client, 'bike', ['r2'], bike='2')                                                            # Sam's bike: not Tom's ride
    assert q(client, "SELECT bikeId FROM Activity WHERE id='r2'")[0][0] == 1

    bulk(client, 'rider', ['r3'], rider='2')                                                          # Move to athlete is gone
    assert tuple(q(client, "SELECT riderId, bikeId FROM Activity WHERE id='r3'")[0]) == (1, 1)

    bulk(client, 'rename', ['r2', 'r3'], name='  Commute  ')
    assert {x[0] for x in q(client, "SELECT name FROM Activity WHERE id IN ('r2','r3')")} == {'Commute'}

    bulk(client, 'dismiss', ['r4'])                                                                   # an answer now: routes/checks.answer_many
    with client.session_transaction() as s:
        assert 'unknown action' in str(s.get('_flashes'))


def test_the_one_gear_picker_sets_a_bike_on_rides_and_kit_on_the_rest(client):
    with client.application.app_context():
        from services import kit
        db = database.get_db()
        shoes = kit.create(db, 1, 'Trail shoes')
        db.commit()
    bulk(client, 'gear', ['r1', 'wk1'], gear='bike:1')
    assert [tuple(x) for x in q(client, "SELECT bikeId FROM Activity WHERE id IN ('r1','wk1') ORDER BY id")] == [(1,), (None,)]
    with client.session_transaction() as s:
        assert 'Set the bike on 1 activity. 1 could not be changed (only rides take a bike).' in str(s.get('_flashes'))
    bulk(client, 'gear', ['r1', 'wk1'], gear=f'kit:{shoes}')
    assert [tuple(x) for x in q(client, "SELECT bikeId, kitId FROM Activity WHERE id IN ('r1','wk1') ORDER BY id")] == [(1, None), (None, shoes)]
    bulk(client, 'gear', ['r2'], gear='boat:1')                                                        # neither: nothing changes
    bulk(client, 'gear', ['r2'], gear='')
    assert q(client, "SELECT bikeId FROM Activity WHERE id='r2'")[0][0] is None
    html = client.get('/activities').get_data(as_text=True)
    assert 'name="gear"' in html and 'name="bike"' not in html and 'name="kit"' not in html
    assert 'data-pick="r1" data-kind="ride"' in html and 'data-pick="wk1" data-kind="workout"' in html


def test_bad_input_changes_nothing(client):
    bulk(client, 'sport', ['r1'], sport='Quidditch')
    bulk(client, 'rider', ['r1'], rider='99')
    bulk(client, 'rename', ['r1'], name='  ')
    bulk(client, 'explode', ['r1'])
    assert tuple(q(client, "SELECT sportType, riderId, name FROM Activity WHERE id='r1'")[0]) == ('Ride', 1, 'Ride')


def test_download_is_a_zip_of_gpx_files_in_utc(client):
    r = client.post('/activities/bulk/download', data={'id': ['r1', 'r2', 'wk1']})
    assert r.status_code == 200 and r.mimetype == 'application/zip'
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == ['2026-07-01_Ride.gpx', '2026-07-02_Ride.gpx', 'activities.csv']     # the walk has no recording: only listed
    gpx = z.read('2026-07-01_Ride.gpx').decode()
    assert '<time>2026-07-01T07:00:00Z</time>' in gpx                                     # 08:00 BST is 07:00 UTC, not 08:00Z


def test_options_and_the_lists_offer_select_mode(client):
    d = client.get('/activities/bulk/options').get_json()
    assert 'riders' not in d and d['bikes'] == [{'id': 1, 'name': 'Road bike'}]          # yours alone: Sam's bike isn't offered
    assert {'value': 'VirtualRide', 'label': 'Indoor ride', 'family': 'Rides'} in d['sports']
    for url, row in (('/dashboard', 'data-pick="r1"'), ('/activities', 'data-pick="wk1"'), ('/athletes/1', 'data-pick="r1"')):
        html = client.get(url).get_data(as_text=True)
        assert 'data-pick-toggle' in html and row in html and 'id="bulkBar"' in html, url
    # The dashboard draws only the open month (July, the newest); another month's rows come from /dashboard/history when it is opened, ready to pick.
    html = client.get('/dashboard/history?from=2026-07-01&to=2026-07-31').get_data(as_text=True)
    assert 'data-pick="r1"' in html and 'data-pick="wk1"' in html


def test_bulk_commute(client):
    r = bulk(client, 'commute', ['r1', 'wk1', 'nope'], commute='1')
    assert r.status_code == 302
    assert dict(q(client, "SELECT id, commute FROM Activity WHERE id IN ('r1', 'r2', 'wk1')")) == {'r1': 1, 'r2': None, 'wk1': 1}
    with client.session_transaction() as s:
        assert ('success', 'Marked 2 activities as a commute. 1 could not be changed.') in s['_flashes']
    bulk(client, 'commute', ['r1'], commute='0')
    assert q(client, "SELECT commute FROM Activity WHERE id='r1'")[0][0] == 0          # 0, not NULL: an import won't tick it again
    bulk(client, 'commute', ['r2'])
    assert q(client, "SELECT commute FROM Activity WHERE id='r2'")[0][0] is None       # no choice made: nothing changes
    assert 'aria-label="Commutes"' in client.get('/dashboard').get_data(as_text=True)


def test_use_the_other_recording(client):
    """Each activity with one other recording changes to it and sets its own aside; the message counts those with none or several."""
    assert client.get('/activities/bulk/options').get_json()['others'] is False
    with client.application.app_context():
        db = database.get_db()
        for aid, kept, sport, watts in (('s1', 'r1', 'Ride', 150), ('s3a', 'r3', 'Ride', 150), ('s3b', 'r3', 'Ride', 160), ('s9', 'garmin_9', 'Swim', None)):
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, averageWatts) "
                       "SELECT ?, 'Copy', ?, 1, startDate, startDateLocal, distance, movingTime, elapsedTime, ? FROM Activity WHERE id=?",
                       [aid, sport, watts, kept])
            duplicates.park(db, aid, kept, 'Kept the better one.')
        db.execute("UPDATE Activity SET averageWatts=900, bikeId=1, notes='Windy' WHERE id='r1'")
        db.commit()
    assert client.get('/activities/bulk/options').get_json()['others'] is True
    r = bulk(client, 'recording', ['r1', 'r2', 'r3', 'garmin_9', 'nope'])
    assert r.status_code == 302
    assert flashes(client) == ['Changed to the other recording for 2 activities. 1 could not be changed. 1 did not change, because it has no other '
                               'recording. 1 did not change, because it has more than one other recording. Open it to select the recording.']
    assert tuple(q(client, "SELECT averageWatts, bikeId, notes FROM Activity WHERE id='s1'")[0]) == (150, 1, 'Windy')
    assert {r[0] for r in q(client, 'SELECT id FROM Activity')} == {'s1', 'r2', 'r3', 'r4', 'wk1', 's9'}
    assert [tuple(r) for r in q(client, "SELECT primaryId, reason FROM ActivityDuplicate WHERE id='r1'")] == [('s1', duplicates.CHOSEN)]
    bulk(client, 'recording', ['s1'])                                                    # and back
    assert q(client, "SELECT averageWatts FROM Activity WHERE id='r1'")[0][0] == 900


def flag_some(client):
    """r4 (only 45 m long) and two more flagged, of other sports: a run whose file made its moving time seconds, and an empty walk."""
    from services import sanity
    with client.application.app_context():
        db = database.get_db()
        db.execute("UPDATE Activity SET distance=45 WHERE id='r4'")
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime, averageSpeed) "
                   "VALUES ('run1', 'Run', 'Run', 1, '2026-07-07T09:00:00', 11779.9, 9, 4200, 1308.8778)")
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime) "
                   "VALUES ('wk2', 'Walk', 'Walk', 1, '2026-07-08T09:00:00', 0, 0, 0)")
        for a in ('r4', 'run1', 'wk2'):
            sanity.flag(db, a)
        db.commit()


def flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.pop('_flashes', [])]


def many(client, kind, answer, ids, back='/activities'):
    """The selection bar's answer for one kind of check (routes/checks.answer_many)."""
    return client.post(f'/checks/{kind}/{answer}', data={'id': ids, 'back': back})


def test_its_right_keeps_those_that_look_wrong_of_any_sport(client):
    flag_some(client)
    r = many(client, 'looks_wrong', 'keep', ['r4', 'run1', 'wk2', 'r1'])
    assert r.status_code == 302 and r.headers['Location'].endswith('/activities')
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE flagReason IS NOT NULL")[0][0] == 0
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE flagDismissed=1")[0][0] == 3
    assert q(client, "SELECT COUNT(*) FROM ActivityCheck WHERE kind='looks_wrong' AND status='kept'")[0][0] == 3
    assert flashes(client) == ["It's right: 3 activities. 1 did not change, because the answer does not apply to it, or it already had an answer."]


def test_the_fixes_go_on_those_they_fit_and_count_the_rest(client):
    flag_some(client)
    many(client, 'looks_wrong', 'elapsed', ['run1', 'r4', 'wk2'])
    assert tuple(q(client, "SELECT movingTime, flagReason FROM Activity WHERE id='run1'")[0]) == (4200, None)
    assert flashes(client) == ["Use the elapsed time: 1 activity. 2 did not change, because the answer does not apply to them, or they "
                               "already had an answer."]
    many(client, 'looks_wrong', 'strava_climb', ['r4'])
    assert flashes(client) == ["Use Strava's climb: 0 activities. 1 did not change, because the answer does not apply to it, or it already had an answer."]
    assert many(client, 'looks_wrong', 'delete', ['r4']).status_code == 404         # not given to many: the bar has Delete
    assert many(client, 'looks_wrong', 'set_start', ['r4']).status_code == 404      # nor one that needs a date for each


def test_a_list_filtered_to_one_kind_has_its_answers_in_the_bar(client):
    """check=looks_wrong lists those waiting, each with why, and the bar has that kind's answers in place of the plain "It's right"; why=
    picks by reason, as the dashboard's card did."""
    from services import sanity
    flag_some(client)
    plain = client.get('/activities').get_data(as_text=True)
    assert 'data-check="looks_wrong" data-answer="keep"' in plain and 'data-answer="elapsed"' not in plain
    html = client.get('/activities?check=looks_wrong').get_data(as_text=True)
    for a in ('keep', 'elapsed', 'strava_climb'):
        assert f'data-check="looks_wrong" data-answer="{a}"' in html
    assert 'data-pick="run1"' in html and 'data-pick="r1"' not in html and 'Looks wrong: only 45 m long' in html
    assert 'name="why"' in html and '>Moving time of seconds</option>' in html
    picked = client.get('/activities?check=looks_wrong&why=nothing').get_data(as_text=True)
    assert 'data-pick="wk2"' in picked and 'data-pick="run1"' not in picked
    assert 'name="why"' not in client.get('/activities?check=climb').get_data(as_text=True)
    assert 'data-check="climb" data-answer="ground"' in client.get('/activities?check=climb').get_data(as_text=True)
    with client.application.app_context():
        assert sorted(sanity.blip_ids(database.get_db(), 1)) == ['r4', 'wk2']


def test_delete_all_blips_takes_an_empty_walk_into_recently_deleted(client):
    flag_some(client)
    assert client.post('/activities/flagged/delete-blips').status_code == 302
    assert {x[0] for x in q(client, "SELECT id FROM Activity WHERE flagReason IS NOT NULL")} == {'run1'}
    assert {x[0] for x in q(client, "SELECT id FROM ActivityDuplicate WHERE status='deleted'")} == {'r4', 'wk2'}
    assert client.pushed == ['ride']                    # every sensor once: the walk's calories leave the day's burn
