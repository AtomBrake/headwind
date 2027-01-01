"""What the apps write on each point besides the position (ios/Shared/GPXWriter.swift): parts of a second, the GPS speed, the Watch's other heights
and its running form; a sensor's long gaps, which stay gaps; and the activity page and the API with them. Tracks made here."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import database
from services import activity_detail, altitudes, device_auth, elevation, parser, sanity, training_load
from services import streams as stream_store
from tests.test_activity_detail import client  # noqa: F401  (a fixture)

START = datetime(2026, 1, 10, 9, 0, 0, 250_000, tzinfo=timezone.utc)
M = 1 / 111_194.93                          # degrees of latitude in a metre, on _haversine's sphere


def gpx(points, creator='Headwind watchOS', kind='cycling'):
    """points: dicts of s, m (metres north), ele, hr, power, and the elements of the hw namespace by name."""
    out = []
    for p in points:
        at = (START + timedelta(seconds=p['s'])).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        tpx = ''.join(f'<gpxtpx:{k}>{p[k]}</gpxtpx:{k}>' for k in ('hr', 'cad', 'speed') if p.get(k) is not None)
        own = ''.join(f'<hw:{k}>{p[k]}</hw:{k}>' for k in ('altimeter', 'pressure', 'phone', 'stride', 'contact', 'oscillation', 'hacc') if p.get(k) is not None)
        power = f'<power>{p["power"]}</power>' if p.get('power') is not None else ''
        out.append(f'<trkpt lat="{50 + p["m"] * M:.9f}" lon="0"><ele>{p.get("ele", 100)}</ele><time>{at}</time><extensions>{power}'
                   f'<gpxtpx:TrackPointExtension>{tpx}</gpxtpx:TrackPointExtension>{own}</extensions></trkpt>')
    return (f'<?xml version="1.0"?><gpx version="1.1" creator="{creator}" xmlns="http://www.topografix.com/GPX/1/1" '
            'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v2" xmlns:hw="https://github.com/AtomBrake/headwind">'
            f'<trk><name>t</name><type>{kind}</type><trkseg>{"".join(out)}</trkseg></trk></gpx>').encode()


def ride(secs=600, **more):
    """5 m/s north; each of `more` is a value, or a function of the second that may give None."""
    return [{'s': s, 'm': s * 5, **{k: v(s) if callable(v) else v for k, v in more.items()}} for s in range(secs + 1)]


def streams(act):
    return {k: v['data'] for k, v in json.loads(act['streams']).items()}


# ---------- times and speed ----------

def test_a_start_has_no_parts_of_a_second():
    act = parser.parse_gpx(gpx(ride()))
    assert act['startDateLocal'] == '2026-01-10T09:00:00+00:00'
    assert act['distance'] == pytest.approx(3000, abs=1) and act['movingTime'] == 600


def test_two_points_in_one_second_both_count():
    pts = ride()
    pts.insert(2, {'s': 1.5, 'm': 7.5})
    act = parser.parse_gpx(gpx(pts))
    s = streams(act)
    assert s['time'][:5] == [0, 1, 1, 2, 3] and len(s['latlng']) == 602
    assert act['maxSpeed'] <= 5.6                                               # no false peak


def test_the_speed_of_the_gps_gives_the_top_speed():
    act = parser.parse_gpx(gpx(ride(speed=lambda s: 12.5 if 300 <= s < 315 else 5)))
    assert streams(act)['velocity_smooth'][305] == 12.5
    assert act['maxSpeed'] == pytest.approx(12.5)


def test_a_speed_that_most_points_lack_is_left_out():
    assert 'velocity_smooth' not in streams(parser.parse_gpx(gpx(ride(speed=lambda s: 5 if s % 2 else None))))


def test_only_the_apps_own_files_are_read_so():
    s = streams(parser.parse_gpx(gpx(ride(speed=9, altimeter=120), creator='Another app')))
    assert 'velocity_smooth' not in s and 'altimeter' not in s


# ---------- gaps ----------

def test_a_long_gap_stays_empty_and_a_short_one_is_filled():
    act = parser.parse_gpx(gpx(ride(hr=lambda s: None if 100 < s < 120 or 200 < s < 400 else 140)))
    hr = streams(act)['heartrate']
    assert set(hr[:201]) == {140} and set(hr[201:400]) == {None} and hr[400] == 140
    assert act['averageHeartrate'] == 140


def test_a_sensor_that_stops_or_starts_late_leaves_the_ends_empty():
    hr = streams(parser.parse_gpx(gpx(ride(hr=lambda s: 140 if 100 <= s <= 400 else None))))['heartrate']
    assert set(hr[:100]) == set(hr[401:]) == {None} and set(hr[100:401]) == {140}


def test_a_device_that_writes_one_reading_a_minute_has_no_gaps():
    hr = streams(parser.parse_gpx(gpx(ride(hr=lambda s: 120 + s // 60 if s % 60 == 0 else None))))['heartrate']
    assert None not in hr and hr[59] == 120 and hr[60] == 121


def test_the_load_leaves_out_the_time_without_a_power_reading():
    t = list(range(1201))
    s = {'time': {'data': t}, 'watts': {'data': [200 if x < 600 else None for x in t]}}
    out = training_load.summarise(s, 'Ride')
    assert out['watts'] == pytest.approx(200, abs=1) and out['wattSecs'] == pytest.approx(600, abs=2)
    s['watts']['data'] = [200 if x < 600 else 0 for x in t]
    assert training_load.summarise(s, 'Ride')['watts'] == pytest.approx(100, abs=1)      # coasting is 0 W, and counts


def test_a_spike_taken_out_keeps_the_gaps():
    hr = [140] * 50 + [None] * 100 + [140] * 50
    hr[10] = 250
    out = sanity._without({'time': {'data': list(range(200))}, 'heartrate': {'data': hr}}, {'stream': 'heartrate', 'runs': [{'i0': 10, 'i1': 10}]})
    assert out['heartrate']['data'] == [140] * 50 + [None] * 100 + [140] * 50


def test_a_friends_older_headwind_gets_no_gaps_and_no_extra_heights():
    s = {'time': {'data': [0, 1, 2]}, 'heartrate': {'data': [140, None, None]}, 'altitude': {'data': [1, 2, 3]}, 'altimeter': {'data': [1, None, 3]},
         'pressure': {'data': [1000, 1000, 1000]}, 'phoneNear': {'data': [1, 1, 1]}}
    out = json.loads(elevation.without_extra_streams(json.dumps(s)))
    assert out.keys() == {'time', 'heartrate', 'altitude'} and out['heartrate']['data'] == [140, 140, 140]


# ---------- the heights ----------

def hill(s):
    return 100 + (s if s <= 300 else 600 - s) * 0.2                              # 60 m up and down


def pressure(metres):
    return round(altitudes.SEA_LEVEL_HPA * (1 - metres / 44330.0) ** 5.255, 3)


HEIGHTS = {'ele': hill, 'altimeter': lambda s: round(hill(s) + 4, 1), 'pressure': lambda s: pressure(hill(s) + 35), 'phone': lambda s: int(s < 150)}


def test_the_heights_are_kept_beside_the_gps_and_compared():
    act = parser.parse_gpx(gpx(ride(**HEIGHTS)))
    s = json.loads(act['streams'])
    assert s['altitude']['data'][300] == 160 and s['altimeter']['data'][300] == 164
    assert act['totalElevationGain'] == pytest.approx(60, abs=4)                 # still the GPS's
    out = altitudes.compare(s, (55, 56))
    rows = {r['key']: r for r in out['rows']}
    assert list(rows) == ['gps', 'altimeter', 'pressure', 'map']
    assert all(rows[k]['climb_m'] == pytest.approx(60, abs=4) and rows[k]['loss_m'] == pytest.approx(60, abs=4) for k in ('gps', 'altimeter', 'pressure'))
    assert rows['pressure']['high_m'] == pytest.approx(164, abs=1)               # at the level of the altimeter
    assert rows['map']['climb_m'] == 55 and out['phone'] == pytest.approx(0.25, abs=0.01)


def test_there_is_nothing_to_compare_with_the_gps_alone():
    s = json.loads(parser.parse_gpx(gpx(ride(ele=hill)))['streams'])
    assert altitudes.compare(s) is None and altitudes.compare({}) is None


def test_the_recorded_heights_are_compared_where_the_activity_has_the_maps():
    s = json.loads(parser.parse_gpx(gpx(ride(**HEIGHTS)))['streams'])
    s['altitudeRecorded'], s['altitude'] = s['altitude'], {'data': [0] * 601}
    assert altitudes.compare(s)['rows'][0]['high_m'] == 160


@pytest.mark.parametrize('bad', ['nan', 'inf', '-inf', '1e300', '-9999'])
def test_a_value_that_no_sensor_can_give_is_left_out(bad):
    names = {'speed': 'velocity_smooth', 'altimeter': 'altimeter', 'pressure': 'pressure', 'phone': 'phoneNear', 'stride': 'strideLength',
             'contact': 'groundContact', 'oscillation': 'verticalOscillation'}
    act = parser.parse_gpx(gpx(ride(**{k: bad for k in names})))
    json.dumps(json.loads(act['streams']), allow_nan=False)
    assert not set(names.values()) & streams(act).keys() and act['maxSpeed'] < 6                     # the speed is the track's
    good = streams(parser.parse_gpx(gpx(ride(**{**HEIGHTS, 'pressure': lambda q: bad if q == 300 else pressure(hill(q))}))))
    assert all(v is None or 300 <= v <= 1150 for v in good['pressure'])


def test_a_pressure_below_zero_from_a_backup_does_not_stop_the_page():
    s = json.loads(parser.parse_gpx(gpx(ride(**HEIGHTS)))['streams'])
    s['pressure']['data'][10] = -5
    assert altitudes.series(s)['pressure'][10] is None and altitudes.compare(s)


# ---------- running form ----------

def test_running_form_is_for_runs():
    s = json.loads(parser.parse_gpx(gpx(ride(stride=1.1, contact=lambda s: 240 + s % 2 * 10, oscillation=None), kind='running'))['streams'])
    assert activity_detail.running_form(s, 'Run') == {'stride_m': 1.1, 'contact_ms': 245, 'oscillation_cm': None}
    assert activity_detail.running_form(s, 'Ride') is None and activity_detail.running_form({}, 'Run') is None


# ---------- the page and the API ----------

@pytest.fixture
def watched(client):  # noqa: F811
    """A run and a ride from the Watch with every reading, a long gap in the heart rate, and two points in one second."""
    more = dict(HEIGHTS, speed=5, hr=lambda s: None if 100 < s < 300 else 150, power=lambda s: None if s > 400 else 210,
                stride=1.12, contact=250, oscillation=9.1)
    pts = ride(**more)
    pts.insert(11, {**pts[10], 's': 10.5, 'm': 52.5})
    with client.application.app_context():
        db = database.get_db()
        for aid, sport, kind in (('w-run', 'Run', 'running'), ('w-ride', 'Ride', 'cycling')):
            act = parser.parse_gpx(gpx(pts, kind=kind))
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime, totalElevationGain, "
                       "averageHeartrate) VALUES (?,'From the Watch',?,1,'2026-10-05T09:00:00',?,?,?,?,?)",
                       [aid, sport, act['distance'], act['movingTime'], act['elapsedTime'], act['totalElevationGain'], act['averageHeartrate']])
            stream_store.save(db, aid, json.loads(act['streams']))
        db.commit()
    return client


@pytest.mark.parametrize('aid', ['w-run', 'w-ride'])
def test_the_page_opens_and_shows_the_heights(watched, aid):
    r = watched.get(f'/activities/{aid}')
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and 'id="heightsCard"' in page
    assert 'The iPhone was near the Watch for 25% of the recording' in page
    data = json.loads(page.split('id="rideData">')[1].split('</script>')[0])
    assert data['heights'].keys() == {'gps', 'altimeter', 'pressure'}
    assert ('Avg Stride Length' in page) == (aid == 'w-run')
    assert watched.get(f'/activities/{aid}/charts').status_code == 200


def test_the_page_of_another_activity_has_no_heights(watched):
    assert 'heightsCard' not in watched.get('/activities/run').get_data(as_text=True)


def test_the_api_gives_the_running_form_and_no_empty_points(watched):
    with watched.application.app_context():
        token = device_auth.create('iPhone')[0]
    H = {'Authorization': 'Bearer ' + token}
    run, a_ride = (watched.get(f'/api/v1/activities/{aid}', headers=H).get_json() for aid in ('w-run', 'w-ride'))
    assert run['running_form'] == {'stride_m': 1.12, 'contact_ms': 250, 'oscillation_cm': 9.1} and a_ride['running_form'] is None
    for d in (run, a_ride):
        assert d['series']['heartrate'] and all(p['v'] is not None for points in d['series'].values() for p in points or [])
