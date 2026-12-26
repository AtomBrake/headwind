"""Activities stored with GPS and time streams out of step (a parser before 0.7.7 kept a time for every second with no GPS fix): counted in the track
summaries, grouped by how they get put right (Garmin's daily check, a friend's own Headwind, importing the file again), listed on the Import page,
and off the list once a file read again puts them right. Throwaway DB."""
import json

import pytest
from flask import Flask

import database
from services import reimport, tracks
from services import streams as _streams
from tests.test_request_cost import app, client  # noqa: F401  (fixtures)


def streams(n, extra=0, **sensors):
    """sensors: how many values each has, such as heartrate=80."""
    return json.dumps({'latlng': {'data': [[50.5 + i / 100_000, -3.5] for i in range(n)]}, 'time': {'data': list(range(n + extra))},
                       **{k: {'data': [100] * m} for k, m in sensors.items()}})


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Martin', 0)")
        d.execute("INSERT INTO Friend (name, url, token, riderId) VALUES ('Martin', 'http://127.0.0.1:9', 't', 2)")
        d.commit()
        yield d


def add(db, aid, st, rider=1, origin=None, day='2026-09-20'):
    db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData, riderId, "
               "originId) VALUES (?, ?, 'Ride', 'Ride', ?, ?, 1000, 600, 600, '{}', ?, ?)",
               [aid, f'Ride {aid}', f'{day}T10:00:00', f'{day}T10:00:00', rider, origin])
    _streams.save(db, aid, st)
    db.commit()


def test_the_track_summary_counts_how_far_out_of_step_it_is(db):
    assert tracks.out_of_step(streams(100, 34)) == 34 and tracks.out_of_step(streams(100)) == 0
    assert tracks.out_of_step({'time': {'data': [0, 1]}}) == 0 and tracks.out_of_step('not json') == 0     # no GPS: nothing to be out of step with
    add(db, 'imp_1', streams(100, 34))
    tracks.fill(db)
    assert db.execute("SELECT outOfStep FROM ActivityTrack WHERE activityId='imp_1'").fetchone()[0] == 34


def test_summaries_from_before_the_count_are_made_again(db):
    add(db, 'imp_1', streams(100, 34))
    db.execute('DROP TABLE ActivityTrack')
    db.execute('CREATE TABLE ActivityTrack (activityId TEXT PRIMARY KEY, minLat REAL, maxLat REAL, minLng REAL, maxLng REAL, line TEXT, '
               'lineHd TEXT, cells TEXT)')
    db.execute("INSERT INTO ActivityTrack (activityId) VALUES ('imp_1')")     # summarised before
    tracks.ensure_schema(db)
    assert db.execute('SELECT COUNT(*) FROM ActivityTrack').fetchone()[0] == 0
    assert tracks.fill(db) == 1 and db.execute('SELECT outOfStep FROM ActivityTrack').fetchone()[0] == 34


def test_they_are_grouped_by_how_they_get_put_right(db):
    add(db, 'garmin_1', streams(100, 40))
    add(db, 'wk_1', streams(100, 40), origin='garmin_2')                      # a Garmin workout under the id the old Workout table gave it
    add(db, 'f1_imp_1', streams(100, 40), rider=2)                            # a friend's
    add(db, 'imp_1', streams(100, 973), day='2026-09-21')
    add(db, 'imp_2', streams(100, 5))                                         # timed all the same: a few seconds out at most
    add(db, 'imp_3', streams(100))
    tracks.fill(db)
    got = reimport.out_of_step(db)
    assert {k: [r['id'] for r in v] for k, v in got.items()} == {'garmin': ['garmin_1', 'wk_1'], 'friend': ['f1_imp_1'], 'files': ['imp_1'], 'sensors': []}


def test_a_sensor_out_of_step_is_listed_while_garmin_can_put_it_right(db):
    add(db, 'garmin_1', streams(100, heartrate=80, cadence=100))
    add(db, 'garmin_2', streams(100, altitude=96))                            # a few values: hardly out, and not read again
    add(db, 'garmin_3', streams(100, heartrate=80))                           # deleted in Garmin, and kept here
    add(db, 'garmin_4', streams(100, 40, heartrate=100))                      # the same, with its GPS out: only a file can correct it
    add(db, 'garmin_5', json.dumps({'time': {'data': list(range(100))}, 'heartrate': {'data': [100] * 80}}))       # indoors: no GPS
    add(db, 'imp_1', streams(100, heartrate=80))                              # the Import page asks for these
    add(db, 'f1_garmin_9', streams(100, heartrate=80), rider=2)
    for i in (3, 4):
        db.execute("INSERT INTO GarminChange (activityId, garminId, riderId, kind, status) VALUES (?, ?, 1, 'deleted', 'kept')", [f'garmin_{i}', str(i)])
    tracks.fill(db)
    ids = lambda: {k: sorted(r['id'] for r in v) for k, v in reimport.out_of_step(db).items()}      # noqa: E731
    count = lambda: db.execute(reimport.garmin_again_sql('1')).fetchone()[0]                        # noqa: E731
    assert ids() == {'garmin': [], 'friend': [], 'files': ['garmin_4'], 'sensors': ['garmin_1', 'garmin_5']} and count() == 2
    tracks.still_out(db, 'garmin_5')                                          # read again, and Garmin's file has it so too
    assert ids()['sensors'] == ['garmin_1'] and count() == 1
    _streams.save(db, 'garmin_1', streams(100, heartrate=100))
    tracks.fill(db)
    assert ids()['sensors'] == [] and count() == 0


def test_the_count_on_every_page_reads_only_its_index(db):
    plan = ' '.join(r[3] for r in db.execute('EXPLAIN QUERY PLAN ' + reimport.garmin_again_sql('1')))
    assert 'COVERING INDEX ActivityTrack_out' in plan and 'SCAN a' not in plan.replace('SCAN t', '')


def test_a_file_read_again_takes_it_off_the_list(db):
    add(db, 'imp_1', streams(100, 40))
    tracks.fill(db)
    reimport.ensure_schema(db)
    reimport.propose(db, db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id='imp_1'").fetchone(), {'id': 'imp_1', 'streams': streams(100)}, 'test')
    tracks.fill(db)
    assert reimport.out_of_step(db)['files'] == []


def test_the_import_page_says_which_and_how(tmp_path, monkeypatch):
    import app as app_module
    import config
    from services import credentials

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'app.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        add(db, 'garmin_1', streams(100, 40))
        add(db, 'imp_1', streams(100, 40))
        tracks.fill(db)
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    html = c.get('/import/review').get_data(as_text=True)
    assert '2 activities have data at the wrong time' in html and 'cannot calculate segment times for\n      them' in html and 'href="/activities/imp_1"' in html
    assert 'href="/activities/garmin_1"' in html and 'Full re-sync' not in html.split('id="out-of-step"')[1].split('</div>')[0]   # no Garmin set up


def test_with_garmin_the_card_has_the_full_resync(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr('services.garmin.signed_in', lambda: True)
    with app.app_context():
        db = database.get_db()
        db.execute("UPDATE Settings SET garminSyncMode='full', garminEmail='e' WHERE id=1")
        add(db, 'garmin_1', streams(100, 40))
        add(db, 'garmin_2', streams(100, heartrate=80))
        add(db, 'garmin_3', streams(100, cadence=80))
        tracks.fill(db)
    card = lambda: client.get('/import/review').get_data(as_text=True).split('id="out-of-step"')[1].split('id="garmin-changes"')[0]      # noqa: E731
    html = card()
    assert '3 activities have data at the wrong time' in html and '<li>1 with GPS points' in html and '<li>2 with data from a sensor' in html
    assert '/garmin/changes/check?whole=1' in html and '>Full re-sync</button>' in html
    with app.app_context():
        db = database.get_db()
        db.execute("UPDATE Settings SET garminSyncMode='health' WHERE id=1")            # no activities from Garmin: only the segments' one, by its file
        db.commit()
    html = card()
    assert '1 activity has data at the wrong time' in html and 'whole=1' not in html and 'href="/activities/garmin_1"' in html
