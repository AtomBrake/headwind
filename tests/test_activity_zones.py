"""Each activity keeps its time zone (Activity.timezone): every way one arrives writes the IANA name of the zone its local start is in, a time with
no zone is saved with a real UTC start, a friend's arrives with its zone, the start-up repair fills the zone of those saved before, and the
activity's page names the zone when it isn't the home one."""
import json
from datetime import timedelta

import pytest
from flask import Flask

import database
from routes import import_rides
from services import manual_activity, start_times, tz, workouts
from services import streams as stream_store

PARIS = (48.86, 2.35)
HOME_AT = (52.62, -1.73)


@pytest.fixture
def db(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        yield d


def _add(db, act_id, start, local, zone=None, sport='Ride', at=None, streams=None):
    lat, lng = at or (None, None)
    db.execute('INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, timezone, distance, movingTime, elapsedTime, startLat, '
               "startLng, riderId, rawData) VALUES (?,?,?,?,?,?,?,20000,3600,3600,?,?,1,'{}')",
               [act_id, act_id, sport, sport, start, local, zone, lat, lng])
    stream_store.save(db, act_id, streams)
    db.commit()


def _zone(db, act_id):
    return db.execute('SELECT timezone FROM Activity WHERE id=?', [act_id]).fetchone()[0]


def _row(db, act_id):
    return db.execute('SELECT startDate, startDateLocal, timezone FROM Activity WHERE id=?', [act_id]).fetchone()


# ---------- the helpers ----------
def test_zone_names_and_stravas_old_form():
    assert tz.zone_name('Europe/Paris') == 'Europe/Paris'
    assert tz.zone_name('(GMT+01:00) Europe/Paris') == 'Europe/Paris'
    assert tz.zone_name('(GMT+00:00) Europe/London') == 'Europe/London'
    assert tz.zone_name('') is None and tz.zone_name(None) is None and tz.zone_name('Mars/Olympus') is None


def test_the_zone_that_gives_the_saved_local_time():
    assert tz.zone_for('2026-07-01T08:00:00', '2026-07-01T10:00:00', *PARIS) == 'Europe/Paris'
    assert tz.zone_for('2026-07-01T08:00:00', '2026-07-01T09:00:00', *PARIS) == 'Europe/London'      # the home zone: a device on home time
    assert tz.zone_for('2026-07-01T08:00:00', '2026-07-01T13:00:00', *PARIS) is None                 # moved by hand: none fits
    assert tz.zone_for('2026-07-01T08:00:00Z', '2026-07-01T09:00:00') == 'Europe/London'             # no position
    assert tz.zone_for(None, '2026-07-01T09:00:00') is None


def test_a_fixed_offset_has_an_etc_name():
    assert tz.fixed_zone(timedelta(hours=2)) == 'Etc/GMT-2'
    assert tz.fixed_zone(timedelta(hours=-5)) == 'Etc/GMT+5'
    assert tz.fixed_zone(timedelta(0)) == 'UTC'
    assert tz.fixed_zone(timedelta(hours=5, minutes=30)) is None


def test_the_away_label_only_away_from_home():
    assert tz.away_label({'startDate': '2026-07-01T08:00:00', 'timezone': 'Europe/Paris'}) == 'CEST'
    assert tz.away_label({'startDate': '2026-01-10T08:00:00', 'timezone': 'Europe/Paris'}) == 'CET'
    assert tz.away_label({'startDate': '2026-07-01T08:00:00', 'timezone': 'Europe/London'}) is None
    assert tz.away_label({'startDate': '2026-07-01T08:00:00', 'timezone': ''}) is None
    assert tz.away_label({'startDate': '2026-07-01T08:00:00'}) is None


# ---------- every way in writes it ----------
def test_a_file_from_another_zone_keeps_its_zone(db):
    act = {'id': 'imp_paris', 'name': 'Paris', 'sportType': 'Ride', 'startDateLocal': '2026-07-01T08:00:00+00:00', 'startLat': PARIS[0],
           'startLng': PARIS[1], 'distance': 20000, 'movingTime': 3600, 'elapsedTime': 3600}
    import_rides._insert(db, act, 1)
    assert tuple(_row(db, 'imp_paris')) == ('2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Europe/Paris')


def test_a_naive_time_is_saved_with_a_real_utc_start(db):
    act = {'id': 'imp_naive', 'name': 'Naive', 'sportType': 'Ride', 'startDateLocal': '2026-07-01T10:00:00', 'startLat': PARIS[0],
           'startLng': PARIS[1], 'distance': 20000, 'movingTime': 3600, 'elapsedTime': 3600}
    import_rides._insert(db, act, 1)
    assert tuple(_row(db, 'imp_naive')) == ('2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Europe/Paris')
    home = dict(act, id='imp_naive_home', startLat=None, startLng=None)
    import_rides._insert(db, home, 1)
    assert tuple(_row(db, 'imp_naive_home')) == ('2026-07-01T09:00:00', '2026-07-01T10:00:00', 'Europe/London')


def test_a_phone_recording_without_a_zone_is_saved_in_utc():
    local, utc, zone = workouts._local('2026-07-01T10:00:00', *PARIS, 'Walk')
    assert (local, utc, zone) == ('2026-07-01T10:00:00', '2026-07-01T08:00:00Z', 'Europe/Paris')
    assert workouts._local('2026-07-01T08:00:00+00:00', *HOME_AT, 'Walk') == ('2026-07-01T09:00:00', '2026-07-01T08:00:00Z', 'Europe/London')


def test_a_typed_in_activity_keeps_its_zone(db):
    home = manual_activity.create(db, 1, 'Walk', '2026-07-01T10:00', 1800, 3000)
    assert _zone(db, home['id']) == 'Europe/London'
    away = manual_activity.create(db, 1, 'Walk', '2026-07-01T10:00:00+02:00', 1800, 3000, client_id='a')
    assert tuple(_row(db, away['id'])) == ('2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Etc/GMT-2')


def test_a_friends_activity_arrives_with_its_zone(db):
    from routes import friends
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    obj = {'id': '77', 'name': 'Lyon', 'sportType': 'Ride', 'startDate': '2026-07-01T08:00:00', 'startDateLocal': '2026-07-01T10:00:00',
           'timezone': 'Europe/Paris', 'distance': 20000, 'movingTime': 3600, 'elapsedTime': 3600}
    local_id, kind = friends._store_ride(db, 5, 2, obj)
    assert kind == 'new' and _zone(db, local_id) == 'Europe/Paris'
    older = dict(obj, id='78')
    older.pop('timezone')                               # a friend on an older Headwind sends none
    local_id, _ = friends._store_ride(db, 5, 2, older)
    assert _zone(db, local_id) is None
    assert 'timezone' in friends._SHARED_COLS


def test_moving_a_start_keeps_the_zone_with_it(db):
    _add(db, 'm1', '2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Europe/Paris', at=PARIS)
    start_times.move_local(db, 'm1', '2026-07-01T10:00:00', '2026-07-01T11:00:00', '2026-07-01T09:00:00')
    assert _zone(db, 'm1') == 'Europe/Paris'
    start_times.move_local(db, 'm1', '2026-07-01T11:00:00', '2026-07-01T15:00:00', '2026-07-01T09:00:00')
    assert _zone(db, 'm1') is None                      # nothing gives that time
    start_times.move_local(db, 'm1', '2026-07-01T15:00:00', '2026-07-01T10:00:00', '2026-07-01T09:00:00', zone='Europe/London')
    assert _zone(db, 'm1') == 'Europe/London'


def test_setting_the_real_start_reads_it_in_the_kept_zone(db):
    """A device whose clock was wrong: the rider's time is read in the zone kept with the activity, not the home zone (no position here)."""
    _add(db, 's1', '2106-02-07T23:40:00', '2106-02-09T00:40:00', 'Europe/Paris')
    from services import sanity
    assert sanity.set_start(db, 's1', '2026-07-01T10:00') is None
    assert tuple(_row(db, 's1')) == ('2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Europe/Paris')


def test_a_naive_start_is_read_in_its_kept_zone():
    from services import duplicates
    row = {'id': 'x', 'startDate': '2026-07-01T10:00:00', 'startDateLocal': '2026-07-01T10:00:00', 'timezone': 'Europe/Paris'}
    assert duplicates.start_instant(row).isoformat() == '2026-07-01T08:00:00+00:00'
    assert duplicates.start_instant(dict(row, timezone=None)).isoformat() == '2026-07-01T09:00:00+00:00'      # the home zone, as before


def test_fill_in_gaps_never_sets_the_zone_on_its_own(db):
    from services import reimport
    _add(db, 'r1', '2026-07-01T08:00:00', '2026-07-01T10:00:00', None, at=PARIS)
    db.execute("INSERT INTO ImportChange (activityId, riderId, activityName, source, diffs, act) VALUES ('r1', 1, 'r1', 'f', '[]', ?)",
               [json.dumps({'timezone': 'Asia/Tokyo', 'startDateLocal': '2026-07-01T17:00:00', 'averageHeartrate': 140})])
    db.commit()
    reimport.resolve(db, 'r1', 'fill')
    assert _zone(db, 'r1') is None


# ---------- the repair ----------
def test_the_repair_fills_the_zone_and_leaves_a_hand_moved_time_alone(db):
    _add(db, 'paris', '2026-07-01T08:00:00', '2026-07-01T10:00:00', at=PARIS)
    _add(db, 'home', '2026-07-01T08:00:00', '2026-07-01T09:00:00', at=HOME_AT)
    _add(db, 'moved', '2026-07-01T08:00:00', '2026-07-01T13:30:00', at=PARIS)                    # a time someone moved by hand
    _add(db, 'upstream', '2026-01-10T08:00:00', '2026-01-10T09:00:00', '(GMT+01:00) Europe/Paris')
    _add(db, 'virtual', '2026-07-01T08:00:00', '2026-07-01T09:00:00', sport='VirtualRide', at=(-11.64, 166.95))     # Watopia: home time
    _add(db, 'track', '2026-07-01T08:00:00', '2026-07-01T10:00:00',
         streams=json.dumps({'latlng': {'data': [list(PARIS)]}, 'time': {'data': [0]}}))           # older imports kept only the track
    _add(db, 'kept', '2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Europe/Paris', at=PARIS)
    res = start_times.fill_zones(db)
    assert res == {'filled': 5, 'unknown': 1}
    got = {r[0]: r[1] for r in db.execute('SELECT id, timezone FROM Activity')}
    assert got == {'paris': 'Europe/Paris', 'home': 'Europe/London', 'moved': '', 'upstream': 'Europe/Paris', 'virtual': 'Europe/London',
                   'track': 'Europe/Paris', 'kept': 'Europe/Paris'}
    assert _row(db, 'moved')['startDateLocal'] == '2026-07-01T13:30:00'                            # its time stays
    assert start_times.fill_zones(db) == {'filled': 0, 'unknown': 0}                              # nothing left: cheap at every start


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def test_the_page_names_the_zone_away_from_home(tmp_path, monkeypatch):
    """The activity's page shows its start time, and the zone's short name beside it when it isn't the home zone."""
    import app as app_module
    import config
    from services import credentials
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'p.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        _add(d, 'p1', '2026-07-01T08:00:00', '2026-07-01T10:00:00', 'Europe/Paris', at=PARIS)
        _add(d, 'p2', '2026-07-01T08:00:00', '2026-07-01T09:00:00', 'Europe/London', at=HOME_AT)
        av = credentials.auth_version()
    c = a.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    away = c.get('/activities/p1').get_data(as_text=True)
    home = c.get('/activities/p2').get_data(as_text=True)
    assert '1 Jul 2026, 10:00 <abbr title="Europe/Paris' in away and '>CEST</abbr>' in away
    assert '1 Jul 2026, 09:00' in home and 'CEST' not in home and '<abbr title="Europe/London' not in home


def test_the_repair_gets_past_streams_it_cannot_read(db):
    """Streams that aren't what Headwind stores (a damaged row) give no start point: the home zone, never a failed start-up."""
    _add(db, 'junk', '2026-07-01T08:00:00', '2026-07-01T09:00:00')
    db.execute("INSERT INTO ActivityStream (activityId, format, data) VALUES ('junk', 1, 'not zlib')")
    db.commit()
    assert start_times.fill_zones(db) == {'filled': 1, 'unknown': 0}
    assert _zone(db, 'junk') == 'Europe/London'
