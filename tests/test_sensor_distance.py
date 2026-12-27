"""Distance a faulty speed sensor made up (services/sensor_distance): steps where the device's distance ran far ahead of the GPS faster than
anyone goes in the sport take the GPS's instead, on import (FIT, TCX, a Strava export), on the activity's page and once for what's saved. A GPS
that lost its fix while the device kept counting at a real pace is left alone, and so is a pool swim."""
import datetime
import io
import json
import sqlite3
import zipfile
from types import SimpleNamespace

import fitdecode
import pytest
from flask import Flask

import database
from services import parser, sensor_distance
from services import streams as _streams

D_LAT = 8.0 / 111_320.0           # 8 m north, in degrees


def _ride(n=2001, fault=range(800, 1100), sensor=37.0, every=1):
    """n points `every` seconds apart at 8 m/s along a straight line; over `fault` the speed sensor says `sensor` m/s while the GPS still
    shows 8."""
    ll = [[52.6 + i * every * D_LAT, -1.5] for i in range(n)]
    d, acc = [0.0], 0.0
    for i in range(1, n):
        acc += (sensor if i in fault else 8.0) * every
        d.append(acc)
    return {'latlng': {'data': ll}, 'time': {'data': [i * every for i in range(n)]}, 'distance': {'data': d}}


def test_the_steps_faster_than_the_sport_goes_take_the_gps_distance():
    s = _ride()
    fixed = sensor_distance.checked_stream(s, 'Ride')
    assert abs(fixed[-1] - 16000) < 5 and abs(s['distance']['data'][-1] - 24700) < 1        # 2,000 s at 8 m/s; the sensor's 37 m/s for 300 s
    assert fixed[700] == s['distance']['data'][700]                                          # before the fault: the device's own
    assert abs(sensor_distance.made_up_m(s, 'Ride') - 8700) < 5
    assert abs(sensor_distance.checked(24700, s, 'Ride') - 16000) < 5


def test_a_sensor_a_little_ahead_or_at_a_possible_speed_is_believed():
    assert sensor_distance.checked_stream(_ride(fault=range(800, 810)), 'Ride') is None       # 290 m made up: under SENSOR_FAULT_M
    assert sensor_distance.checked_stream(_ride(sensor=25.0, every=3), 'Ride') is None        # 90 km/h is a descent, not a fault
    assert sensor_distance.checked_stream(_ride(sensor=25.0, every=3), 'Walk') is not None    # but not on foot
    assert sensor_distance.checked(24700, {}, 'Ride') == 24700


def test_a_gps_that_lost_its_fix_or_a_pool_leaves_the_device_distance_alone():
    walk = _ride(sensor=1.4)                                                                  # 1.4 m/s
    walk['latlng']['data'][800:1100] = [walk['latlng']['data'][799]] * 300                    # the fix held still for 5 minutes
    assert sensor_distance.checked_stream(walk, 'Walk') is None
    pool = {'time': {'data': list(range(1000))}, 'distance': {'data': [i * 1.0 for i in range(1000)]},
            'latlng': {'data': [[52.6, -1.5]] * 1000}}                                         # 1 km of lengths, GPS in one place
    assert sensor_distance.checked_stream(pool, 'Swim') is None


def test_a_distance_written_every_30_seconds_is_not_a_fault():
    s = _ride(n=1200, fault=(), sensor=1.4)
    s['distance']['data'] = [(i // 30) * 30 * 8.0 for i in range(1200)]                      # 240 m at once, every 30 s: held in between
    assert sensor_distance.checked_stream(s, 'Ride') is None
    s['distance']['data'] = [(i // 30) * 30 * 1.4 for i in range(1200)]
    s['latlng']['data'] = [[52.6 + i * 1.4 / 111_320.0, -1.5] for i in range(1200)]
    assert sensor_distance.checked_stream(s, 'Walk') is None                                 # 42 m in a second on a walk, after 29 s of nothing


def test_a_watch_that_jumped_a_kilometre_on_a_walk():
    s = _ride(n=600, fault=())
    s['distance']['data'] = [i * 1.4 + (1100 if i >= 300 else 0) for i in range(600)]
    s['latlng']['data'] = [[52.6 + i * 1.4 / 111_320.0, -1.5] for i in range(600)]
    assert abs(sensor_distance.checked(s['distance']['data'][-1], s, 'Walk') - 599 * 1.4) < 5


def test_the_page_gets_the_checked_distance_and_the_streams_keep_the_recording():
    s = _ride()
    shown = sensor_distance.for_display(s, 'Ride')
    assert abs(shown['distance']['data'][-1] - 16000) < 5 and abs(s['distance']['data'][-1] - 24700) < 1
    ok = _ride(fault=())
    assert sensor_distance.for_display(ok, 'Ride') is ok and sensor_distance.for_display({}, 'Ride') == {}


# ---------- FIT (fitdecode stubbed) and TCX ----------
class _Msg:
    frame_type = fitdecode.FIT_FRAME_DATA
    def __init__(self, name, **fields):
        self.name = name; self._f = fields
    @property
    def fields(self):
        return [SimpleNamespace(name=k, value=v) for k, v in self._f.items()]


def test_a_fit_ride_saves_the_distance_without_the_fault_and_keeps_its_id(monkeypatch):
    s, t0 = _ride(), datetime.datetime(2026, 5, 1, 8, 0, 0)
    recs = [_Msg('record', timestamp=t0 + datetime.timedelta(seconds=i), position_lat=int(lat * 2 ** 31 / 180),
                 position_long=int(lng * 2 ** 31 / 180), distance=s['distance']['data'][i]) for i, (lat, lng) in enumerate(s['latlng']['data'])]
    session = _Msg('session', start_time=t0, total_distance=24700.0, total_timer_time=2000, avg_speed=12.35, sport='cycling')
    monkeypatch.setattr(fitdecode, 'FitReader', lambda f, **kw: iter(recs + [session]))
    a = parser.parse_fit(b'x')
    assert abs(a['distance'] - 16000) < 5 and abs(a['averageSpeed'] - 8.0) < 0.05
    monkeypatch.setattr(sensor_distance, 'checked', lambda d, s, sport: d)
    assert a['id'] == parser.parse_fit(b'x')['id']                                           # the id it had before: a re-import finds the one saved
    assert abs(json.loads(a['streams'])['distance']['data'][-1] - 24700) < 1                 # the recording as it was


def _tcx(s, start='2026-05-01T08:00:00Z'):
    t0 = datetime.datetime.fromisoformat(start.replace('Z', '+00:00'))
    pts = ''.join(f'<Trackpoint><Time>{t0 + datetime.timedelta(seconds=t):%Y-%m-%dT%H:%M:%SZ}</Time><Position><LatitudeDegrees>{ll[0]:.7f}'
                  f'</LatitudeDegrees><LongitudeDegrees>{ll[1]}</LongitudeDegrees></Position><DistanceMeters>{d:.1f}</DistanceMeters></Trackpoint>'
                  for t, ll, d in zip(s['time']['data'], s['latlng']['data'], s['distance']['data']))
    return (f'<?xml version="1.0" encoding="UTF-8"?><TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">'
            f'<Activities><Activity Sport="Biking"><Id>{start}</Id><Lap StartTime="{start}"><TotalTimeSeconds>2000</TotalTimeSeconds>'
            f'<DistanceMeters>{s["distance"]["data"][-1]:.1f}</DistanceMeters><Track>{pts}</Track></Lap></Activity></Activities>'
            f'</TrainingCenterDatabase>').encode()


def test_a_tcx_ride_saves_the_distance_without_the_fault():
    a = parser.parse_activity_file('a.tcx', _tcx(_ride()))
    assert abs(a['distance'] - 16000) < 5 and abs(a['averageSpeed'] - 8.0) < 0.05
    assert a['id'] == parser._stable_id(datetime.datetime(2026, 5, 1, 8, tzinfo=datetime.timezone.utc), 24700.0)


# ---------- what's saved: once at start-up ----------
@pytest.fixture
def db(tmp_path):
    app = Flask('x'); app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db(); d = database.get_db(); d.row_factory = sqlite3.Row
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        yield d


def _ins(d, id, dist, streams, sport='Ride'):
    d.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, averageSpeed) VALUES (?, ?, ?, ?, ?, 2000, ?)",
              [id, id, sport, '2026-05-01T08:00:00', dist, dist / 2000])
    _streams.save(d, id, json.dumps(streams))


def test_saved_activities_are_put_right_once(db):
    _ins(db, 'paddle', 24700, _ride())                     # Strava's distance: the device's, fault and all
    _ins(db, 'corrected', 16100, _ride())                  # put right on Strava already (or cropped): never made longer
    _ins(db, 'fine', 16000, _ride(fault=()))
    db.execute('UPDATE Settings SET sensorDistanceDone=0')
    db.commit()
    from services.max_stats import fix_sensor_distance
    fixed = fix_sensor_distance(db)
    assert [f[0] for f in fixed] == ['paddle']
    row = db.execute("SELECT distance, averageSpeed FROM Activity WHERE id='paddle'").fetchone()
    assert abs(row['distance'] - 16000) < 5 and abs(row['averageSpeed'] - 8.0) < 0.01
    assert {r['id']: r['distance'] for r in db.execute("SELECT id, distance FROM Activity WHERE id != 'paddle'")} == {'corrected': 16100, 'fine': 16000}
    assert fix_sensor_distance(db) is None


# ---------- a Strava export: Strava kept the made-up distance ----------
class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def test_a_strava_export_takes_the_files_checked_distance_over_stravas(tmp_path, monkeypatch):
    import app as app_module
    import config
    from routes import import_rides
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    head = 'Activity ID,Activity Date,Activity Name,Activity Type,Elapsed Time,Distance,Moving Time,Elapsed Time,Distance,Filename\n'
    rows = ('201,"May 1, 2026, 8:00:00 AM",Morning Paddle,Ride,2000,24.7,2000,2000,24700,activities/201.tcx\n'
            '202,"May 2, 2026, 8:00:00 AM",Corrected on Strava,Ride,2000,16.1,2000,2000,16100,activities/202.tcx\n')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('activities.csv', head + rows)
        z.writestr('activities/201.tcx', _tcx(_ride()))
        z.writestr('activities/202.tcx', _tcx(_ride(), start='2026-05-02T08:00:00Z'))
    buf.seek(0)
    z = zipfile.ZipFile(buf)
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.commit()
        list(import_rides._process_strava_export(z, z.namelist(), 1))
        db.commit()
        got = {r['name']: r['distance'] for r in db.execute('SELECT name, distance FROM Activity')}
        from services import checks                     # put right from Strava's 24.7 km without asking, in its history (services/checks/distance.py)
        fixed = [h for h in checks.history(db, '201') if h['kind'] == 'distance']
        assert [(h['figures'][0]['before'], h['can_undo']) for h in fixed] == [(24700.0, True)]
        assert not [h for h in checks.history(db, '202') if h['kind'] == 'distance']     # Strava's own, put right there: not ours
    assert abs(got['Morning Paddle'] - 16000) < 5 and got['Corrected on Strava'] == 16100


def test_each_lap_loses_only_what_was_made_up_in_it():
    s = _ride()                                                                              # made up between 800 and 1100 s
    laps = [{'t': 0, 'secs': 700, 'dist': 5600.0, 'mps': 8.0}, {'t': 700, 'secs': 500, 'dist': 12700.0, 'mps': 25.4},
            {'t': 1200, 'secs': 800, 'dist': 6400.0, 'mps': 8.0}]
    got = sensor_distance.checked_laps(laps, s, sensor_distance.for_display(s, 'Ride'))
    assert got[0] == laps[0] and got[2] == laps[2]
    assert abs(got[1]['dist'] - 4000) < 5 and abs(got[1]['mps'] - 8.0) < 0.02                  # 500 s at 8 m/s
    ok = _ride(fault=())
    assert sensor_distance.checked_laps(laps, ok, sensor_distance.for_display(ok, 'Ride')) is laps


def test_the_top_speed_check_reads_the_same_way():
    """parser.sensor_fault, which keeps a faulty sensor's top speed out, is made_up_m: a watch's distance written every 30 seconds, and a pause
    the device's distance went round while the GPS jumped straight across, are not faults; the Edge's 37 m/s is."""
    from services.parser import extremes_from_streams, sensor_fault
    assert sensor_fault(_ride(), 'Ride') and sensor_fault(_ride())
    walk = _ride(n=1200, fault=(), sensor=1.4)
    walk['latlng']['data'] = [[52.6 + i * 1.4 / 111_320.0, -1.5] for i in range(1200)]
    walk['distance']['data'] = [(i // 30) * 30 * 1.4 for i in range(1200)]
    walk['velocity_smooth'] = {'data': [1.6] * 1200}
    assert not sensor_fault(walk, 'Walk') and extremes_from_streams(walk, 'Walk')['maxSpeed'] == 1.6
    paused = {'time': {'data': [0, 1, 1801, 1802]}, 'latlng': {'data': [[52.6, -1.5], [52.6, -1.5], [52.6 + 200 / 111_320.0, -1.5]] * 1 + [[52.6 + 201 / 111_320.0, -1.5]]},
              'distance': {'data': [0.0, 1.0, 1200.0, 1201.0]}}                              # 1.2 km round a lake in 30 min, 200 m as the crow flies
    assert not sensor_fault(paused, 'Walk')


# ---------- a recording with no distance along the way ----------

def _no_distance(n=600):
    return {'time': {'data': list(range(n))}, 'latlng': {'data': [[51.0 + i * 5 / 111_195, -1.0] for i in range(n)]}}


def test_a_track_with_no_distance_gets_one_for_the_charts():
    s = _no_distance()
    d = sensor_distance.with_distance(s, 'VirtualRide', 3300)['distance']['data']             # 2,995 m of track, for a ride of 3,300 m
    assert len(d) == 600 and d[0] == 0 and d[-1] == 3300 and abs(d[300] - 3300 * 300 / 599) < 1
    assert 'distance' not in s                                                    # a copy: what was recorded stays
    assert abs(sensor_distance.with_distance(s, 'Run', 9000)['distance']['data'][-1] - 2995) < 5     # the track is of a part: as measured
    assert abs(sensor_distance.with_distance(s, 'Run', None)['distance']['data'][-1] - 2995) < 5


def test_with_no_track_it_comes_from_the_speed():
    s = {'time': {'data': [0, 1, 2, 600, 601]}, 'velocity_smooth': {'data': [5, 5, 5, 5, 5]}}
    assert sensor_distance.with_distance(s, 'VirtualRide', 0)['distance']['data'] == [0, 5, 10, 10, 15]       # nothing over the stop
    assert sensor_distance.with_distance(s, 'Swim', 0) is s                                                    # a pool swim has its lengths


def test_what_has_a_distance_or_nothing_to_go_by_stays():
    for s, sport in (({'time': {'data': [0, 1]}, 'distance': {'data': [0, 5]}, 'velocity_smooth': {'data': [9, 9]}}, 'Ride'),
                     ({'time': {'data': [0, 1]}, 'heartrate': {'data': [90, 91]}}, 'VirtualRide'), (_no_distance(), 'Yoga'),
                     ({'time': {'data': [0, 1]}, 'latlng': {'data': [[51.0, -1.0]] * 2}}, 'Ride'), ({}, 'Ride')):
        assert sensor_distance.with_distance(s, sport, 1000) is s
