"""The place in the recording of each point of an activity's charts and track in the phone API (api 42), by which the apps show the same point on
all the charts and on the map. Tracks made here."""
import polyline

import database
from services import activity_detail, device_auth
from services import streams as stream_store
from tests.test_activity_detail import client  # noqa: F401  (a fixture)


def _get(c, aid):
    with c.application.app_context():
        token = device_auth.create('iPhone')[0]
    return c.get(f'/api/v1/activities/{aid}', headers={'Authorization': 'Bearer ' + token}).get_json()


def _save(c, aid, columns, st):
    with c.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime, summaryPolyline) "
                   "VALUES (?, 'Loop', ?, 1, '2026-10-08T09:00:00', ?, 2000, 2000, ?)", [aid, *columns])
        stream_store.save(db, aid, st)
        db.commit()


def test_a_point_of_a_chart_and_of_the_track_have_the_same_place(client):
    # A run that stands still in the middle: the distance cannot tell those points from each other, the place can
    n = 2000
    dist = [min(i, 800) * 3.0 if i < 1200 else (i - 400) * 3.0 for i in range(n)]
    coords = [[51.0 + d / 111_195, -3.0] for d in dist]
    _save(client, 'loop', ('Run', dist[-1], None), {
        'latlng': {'data': coords}, 'distance': {'data': dist}, 'time': {'data': list(range(n))},
        'altitude': {'data': [float(i % 90) for i in range(n)]}, 'heartrate': {'data': [None if 300 <= i < 500 else 120 + i % 40 for i in range(n)]}})
    d = _get(client, 'loop')
    assert len(d['track_i']) == len(d['track']) and d['track_i'][0] == 0 and d['track_i'][-1] == n - 1
    for at, i in zip(d['track'], d['track_i']):
        assert at == [round(coords[i][0], 6), -3.0]
    for key, stream in (('elevation', [float(i % 90) for i in range(n)]), ('heartrate', [120 + i % 40 for i in range(n)])):
        points = d['series'][key]
        assert all(p['v'] == stream[p['i']] and p['d'] == round(dist[p['i']]) for p in points)
        assert [p['i'] for p in points] == sorted({p['i'] for p in points})
    assert not any(300 <= p['i'] < 500 for p in d['series']['heartrate'])


def test_a_track_from_the_summary_is_matched_by_distance(client):
    # 1 km slowly, then 1 km fast: half of the way is at two thirds of the time
    dist = [i * 1000 / 1000 for i in range(1000)] + [1000 + i * 2 for i in range(501)]
    line = polyline.encode([(51.0 + k * 100 / 111_195, -3.0) for k in range(21)])
    _save(client, 'old', ('Ride', 2000, line), {'distance': {'data': dist}, 'time': {'data': list(range(len(dist)))}, 'heartrate': {'data': [130] * len(dist)}})
    d = _get(client, 'old')
    assert len(d['track_i']) == len(d['track']) == 21
    assert d['track_i'][0] == 0 and abs(d['track_i'][10] - 1000) <= 3 and abs(d['track_i'][15] - 1250) <= 3 and d['track_i'][-1] == 1500


def test_places_without_a_distance_or_without_streams():
    line = [(51.0, -3.0), (51.001, -3.0), (51.002, -3.0)]
    assert activity_detail.track_places(line, {'heartrate': {'data': [120] * 101}}) == [0, 50, 100]
    assert activity_detail.track_places(line, {}) == [0, 0, 0]
    assert activity_detail.track_places([], {}) == []
    gap = {'distance': {'data': [0, None, 50, None, 200]}}
    assert activity_detail.track_places(line, gap) == [0, 4, 4]


def test_an_activity_without_a_map_has_places_on_its_charts(client):
    _save(client, 'gym', ('WeightTraining', 0, None), {'time': {'data': list(range(600))}, 'heartrate': {'data': [100 + i % 30 for i in range(600)]}})
    d = _get(client, 'gym')
    assert d['track'] == [] and d['track_i'] == []
    assert d['series']['heartrate'] and all(p['i'] == p['d'] for p in d['series']['heartrate'])       # no distance: by which the apps know it
