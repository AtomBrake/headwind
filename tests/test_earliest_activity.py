"""One earliest date for activities (services/dates.EARLIEST_ACTIVITY), with the same rule on every way in: an activity dated before it is a device
whose clock was wrong, saved and flagged so the rider can give the real date, never dropped without a word; one typed in before it is refused;
and "all" on the body-metrics graph and the assign tool means all, however old."""
import io
import zipfile
from datetime import date

import pytest
from flask import Flask

import database
from routes import import_rides
from services import garmin, manual_activity, sanity, workouts
from services.dates import EARLIEST_ACTIVITY

FLOOR = EARLIEST_ACTIVITY.isoformat()
DAY_BEFORE = date.fromordinal(EARLIEST_ACTIVITY.toordinal() - 1).isoformat()
STARTS = ((FLOOR, False), (DAY_BEFORE, True), ('1970-01-01', True))      # (day, flagged)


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


def _flag(db, act_id):
    return db.execute('SELECT flagReason FROM Activity WHERE id=?', [act_id]).fetchone()[0]


def _early(reason):
    return 'early' in sanity.reason_groups(reason)


def test_the_floor_is_one_date():
    from services import garmin_changes, health
    assert EARLIEST_ACTIVITY == date(2000, 1, 1)
    assert garmin_changes.EARLIEST == FLOOR
    assert health._day(FLOOR) == EARLIEST_ACTIVITY and health._day(DAY_BEFORE) is None
    assert garmin.HISTORY_FLOOR > EARLIEST_ACTIVITY                    # Garmin's health data has nothing older: a name of its own


def test_a_start_before_the_floor_is_a_reason():
    base = {'id': 'x', 'sportType': 'Ride', 'distance': 20000, 'movingTime': 3600, 'elapsedTime': 3600, 'averageSpeed': 5.5, 'maxSpeed': 9,
            'totalElevationGain': 100, 'calories': 500}
    for day, flagged in STARTS:
        why = sanity.reasons(dict(base, startDate=f'{day}T08:00:00', startDateLocal=f'{day}T09:00:00'))
        assert any(r.startswith('dated ') for r in why) == flagged, day
    why = sanity.reasons(dict(base, startDate='1970-01-01T00:00:00', startDateLocal='1970-01-01T01:00:00'))
    assert why == ["dated 1 Jan 1970, before 2000: the clock of the device was wrong"]
    assert sanity.reason_groups(why[0]) == ['early']


def test_a_file_before_the_floor_is_saved_and_flagged(db):
    for day, flagged in STARTS:
        act = {'id': f'imp_{day}', 'name': day, 'sportType': 'Ride', 'startDateLocal': f'{day}T08:00:00+00:00', 'distance': 20000,
               'movingTime': 3600, 'elapsedTime': 3600, 'averageSpeed': 5.5}
        import_rides._insert(db, act, 1)
        sanity.flag(db, act['id'])
        assert _early(_flag(db, act['id'])) == flagged, day


def test_a_phone_recording_before_the_floor_is_saved_and_flagged(db):
    for i, (day, flagged) in enumerate(STARTS):
        gpx = ('<?xml version="1.0"?><gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
               + ''.join(f'<trkpt lat="{50.70 + j * 1e-4}" lon="-3.50"><time>{day}T08:{j // 60:02d}:{j % 60:02d}Z</time></trkpt>'
                         for j in range(0, 1800, 10))
               + '</trkseg></trk></gpx>').encode()
        w, created = workouts.save_from_gpx(1, gpx, sport='Walk', client_id=f'c-{i}')
        assert created
        assert _early(_flag(db, w['id'])) == flagged, day


def test_a_typed_in_activity_before_the_floor_is_refused(db):
    assert manual_activity.create(db, 1, 'Walk', f'{FLOOR}T10:00', 1800, 3000)['created']
    for day in (DAY_BEFORE, '1970-01-01'):
        with pytest.raises(ValueError, match='too early. The earliest date is in 2000'):
            manual_activity.create(db, 1, 'Walk', f'{day}T10:00', 1800, 3000)


def test_setting_the_real_start_refuses_a_date_before_the_floor(db):
    db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, riderId, rawData) "
               "VALUES ('c', 'c', 'Ride', 'Ride', '1970-01-01T00:00:00', '1970-01-01T01:00:00', 20000, 3600, 3600, 1, '{}')")
    sanity.flag(db, 'c')
    assert _early(_flag(db, 'c'))
    assert sanity.set_start(db, 'c', f'{DAY_BEFORE}T10:00') == 'That date is also before 2000.'
    assert sanity.set_start(db, 'c', '2026-07-01T10:00') is None
    assert _flag(db, 'c') is None


# ---------- Garmin: saved and flagged, not skipped ----------
class _FakeAPI:
    class ActivityDownloadFormat:
        ORIGINAL = 'orig'

    def __init__(self, acts):
        self.acts = acts

    def get_activities(self, start=0, limit=100):
        return self.acts[start:start + limit]

    def download_activity(self, aid, dl_fmt=None):
        b = io.BytesIO()
        with zipfile.ZipFile(b, 'w') as z:
            z.writestr('x_ACTIVITY.fit', b'fit')
        return b.getvalue()


def test_a_garmin_activity_before_the_floor_is_saved_and_flagged(db, monkeypatch):
    monkeypatch.setattr('services.parser.parse_fit', lambda b: {'distance': 10000, 'movingTime': 1800, 'elapsedTime': 1800, 'streams': None,
                                                                'averageSpeed': 5.5})
    acts = [{'activityId': i, 'activityType': {'typeKey': 'cycling'}, 'startTimeLocal': f'{day} 08:00:00', 'startTimeGMT': f'{day} 08:00:00',
             'distance': 10000 + i * 1000, 'activityName': day} for i, (day, _) in enumerate(STARTS, 1)]
    monkeypatch.setattr(garmin, '_client', lambda: _FakeAPI(acts))
    list(garmin.sync_garmin_activities(1))
    for i, (day, flagged) in enumerate(STARTS, 1):
        assert _early(_flag(db, f'garmin_{i}')) == flagged, day


# ---------- saved before the check: flagged at start-up ----------
def test_activities_saved_before_are_flagged_at_start(db):
    for day, _ in STARTS:
        db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed, "
                   "riderId, rawData) VALUES (?, ?, 'Ride', 'Ride', ?, ?, 20000, 3600, 3600, 5.5, 1, '{}')", [day, day, f'{day}T08:00:00', f'{day}T08:00:00'])
    db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed, riderId, "
               "rawData, flagDismissed) VALUES ('kept', 'kept', 'Ride', 'Ride', '1999-06-01T08:00:00', '1999-06-01T08:00:00', 20000, 3600, 3600, 5.5, "
               "1, '{}', 1)")
    assert sorted(sanity.flag_early(db)) == sorted([DAY_BEFORE, '1970-01-01'])
    assert _flag(db, FLOOR) is None and _flag(db, 'kept') is None                    # "it's right" stands
    assert sanity.flag_early(db) == []                                                # cheap at every start


# ---------- "all" means all ----------
def test_all_on_the_body_metrics_graph_starts_at_the_first_measurement(tmp_path, monkeypatch):
    import app as app_module
    import config
    from services import credentials

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'p.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.execute("INSERT INTO BodyMetric (riderId, logDate, metric, value, unit) VALUES (1, '1998-05-01', 'body_fat', 21.0, '%'), "
                  "(1, '2026-05-01', 'body_fat', 18.0, '%')")
        d.commit()
        av = credentials.auth_version()
    c = a.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    got = c.get('/nutrition/api/metrics?period=ALL&end=2026-06-01').get_json()
    assert [p['date'] for p in got[0]['points']] == ['1998-05-01', '2026-05-01']


def test_the_assign_tools_all_button_sets_no_start():
    with open('static/js/gear_assign_range.js', encoding='utf-8') as f:
        js = f.read()
    assert "'2000-01-01'" not in js and "if (q === 'all') { $('bFrom').value = '';" in js


def test_a_range_with_no_start_takes_every_activity(db):
    from services import gear
    db.execute("INSERT INTO Bike (id, riderId, name) VALUES (9, 1, 'Road bike')")
    for aid, day in (('old', '1970-01-01'), ('new', '2026-07-01')):
        db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, riderId, rawData) "
                   "VALUES (?, ?, 'Ride', 'Ride', ?, ?, 20000, 3600, 3600, 1, '{}')", [aid, aid, f'{day}T08:00:00', f'{day}T08:00:00'])
    res = gear.assign_rides(db, 1, 9, None, None, '2026-12-19', True, True)
    assert res['matched'] == 2
