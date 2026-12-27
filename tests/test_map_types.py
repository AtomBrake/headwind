"""The shared map types: the optional keys in Settings → Maps, the HD export's tile proxy for every layer (services/map_tiles.py), and the
activity page's chart points carrying their place in the streams for the map. Full app, throwaway DB, no network."""
import io
import json
import sqlite3

import polyline
import pytest
from PIL import Image

import app as app_module
import config
import database
from services import credentials, map_tiles, vault
from services import streams as _streams
from tests.page_data import page_data


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


N = 600
STREAMS = {'latlng': {'data': [[51.5 + i * 0.0001, -0.12] for i in range(N)]}, 'distance': {'data': [i * 11.1 for i in range(N)]},
           'altitude': {'data': [10 + i % 50 for i in range(N)]}, 'time': {'data': list(range(N))},
           'heartrate': {'data': [120] * N}}


INDOOR = {'time': {'data': [100 + 2 * i for i in range(N)]}, 'heartrate': {'data': [130] * N}, 'watts': {'data': [200] * N}}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData) "
                   "VALUES ('gps', 'GPS', 'Ride', 1, '2026-10-01T08:00:00', 6650, 600, '{}')", [])
        _streams.save(db, 'gps', json.dumps(STREAMS))
        # an indoor ride: a time stream and sensors, no distance and no track
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData) "
                   "VALUES ('indoor', 'Trainer', 'VirtualRide', 1, '2026-10-03T08:00:00', 0, 1200, '{}')", [])
        _streams.save(db, 'indoor', json.dumps(INDOOR))
        # an older activity with only the summary polyline for its map
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData, summaryPolyline) "
                   "VALUES ('poly', 'Poly', 'Ride', 1, '2026-10-02T08:00:00', 5000, 600, '{}', ?)",
                   [polyline.encode([(51.5, -0.12), (51.52, -0.12), (51.52, -0.10)])])
        db.commit()
    return a


@pytest.fixture
def client(app):
    c = app.test_client()
    with app.app_context():
        av = credentials.auth_version()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _keys(client):
    return page_data(client.get('/heatmap').get_data(as_text=True), 'mapKeys')


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    """The key check's provider: takes any key unless a test changes the answer. Never the network."""
    answer = {'status': 200, 'type': 'image/png', 'raises': None, 'asked': []}

    def get(url, timeout, headers):
        answer['asked'].append(url)
        if answer['raises']:
            raise answer['raises']
        r = _Resp(b'', answer['status'])
        r.headers = {'Content-Type': answer['type']}
        return r
    monkeypatch.setattr(map_tiles.requests, 'get', get)
    return answer


def _save(client, **data):
    return client.post('/settings/maps', data=data, follow_redirects=True).get_data(as_text=True)


def test_saving_a_map_key_tests_it_and_says_it_works(client, provider):
    html = _save(client, thunderforestKey='tf-123', osMapsKey='os 4&6')
    assert 'Saved. Thunderforest key works' in html and 'Saved. OS Maps key works' in html
    card = html[html.index('id="maps"'):html.index('id="place-search"')]     # in the card the page opens at, and not fading
    assert card.count('class="flash flash-success" role="status"') == 2 and 'key works' not in html.replace(card, '')
    assert provider['asked'] == ['https://tile.thunderforest.com/cycle/10/511/340.png?apikey=tf-123',
                                 'https://api.os.uk/maps/raster/v1/zxy/Outdoor_3857/10/511/340.png?key=os%204%266']
    html = _save(client, thunderforestKey='', osMapsKey='')                 # blank: tests the saved ones
    assert 'Thunderforest key works' in html and 'Saved.' not in html and len(provider['asked']) == 4


@pytest.mark.parametrize('status', [401, 403])
def test_a_refused_map_key_is_not_saved_over_one_that_works(client, provider, status):
    provider.update(status=status, type='text/xml')
    html = _save(client, osMapsKey='the-secret')
    assert 'Not saved. OS Maps did not accept the key' in html and 'not the Project API Secret' in html
    assert _keys(client)['os'] == ''
    provider.update(status=200, type='image/png')
    _save(client, osMapsKey='good')
    provider.update(status=status, type='text/xml')
    assert 'thus Headwind keeps your old key' in _save(client, osMapsKey='bad')
    assert _keys(client)['os'] == 'good'


def test_a_map_key_that_cannot_be_tested_is_saved_and_says_so(client, provider, caplog):
    provider['raises'] = map_tiles.requests.ConnectionError('https://api.os.uk/?key=os-456')
    html = _save(client, osMapsKey='os-456')
    assert 'could not connect to' in html and 'key works' not in html
    assert 'os-456' not in html.split('id="mapKeys"')[0] and 'os-456' not in caplog.text
    assert _keys(client)['os'] == 'os-456'
    provider.update(raises=None, status=503)
    assert 'replied with an error (503)' in _save(client, osMapsKey='os-789')
    assert _keys(client)['os'] == 'os-789'


def test_map_keys_are_sealed_kept_when_blank_and_removable(client):
    assert _keys(client) == {'thunderforest': '', 'os': ''}
    client.post('/settings/maps', data={'thunderforestKey': 'tf-123', 'osMapsKey': 'os-456'})
    stored = sqlite3.connect(config.Config.DATABASE).execute('SELECT thunderforestKey, osMapsKey FROM Settings').fetchone()
    assert all(v.startswith(vault.PREFIX) for v in stored)                  # encrypted in the database
    assert _keys(client) == {'thunderforest': 'tf-123', 'os': 'os-456'}     # and given to the maps as they are
    client.post('/settings/maps', data={'thunderforestKey': '', 'osMapsKey': ''})
    assert _keys(client) == {'thunderforest': 'tf-123', 'os': 'os-456'}     # blank keeps them
    client.post('/settings/maps', data={'thunderforestKey': '', 'osMapsKey': '', 'clear_os': 'on'})
    assert _keys(client) == {'thunderforest': 'tf-123', 'os': ''}


def _png(colour):
    out = io.BytesIO()
    Image.new('RGBA', (256, 256), colour).save(out, 'PNG')
    return out.getvalue()


class _Resp:
    def __init__(self, content, status=200):
        self.content, self.status_code, self.headers = content, status, {'Content-Type': 'image/png'}


def test_tile_proxy_covers_the_new_layers(app, client, monkeypatch):
    got = []

    def fake_get(url, timeout, headers):
        got.append((url, headers['User-Agent']))
        return _Resp(_png((200, 0, 0, 255)))
    monkeypatch.setattr(map_tiles.requests, 'get', fake_get)

    assert client.get('/heatmap/tile/14/8186/5448?layer=cyclosm').status_code == 200
    assert got[-1][0] == 'https://a.tile-cyclosm.openstreetmap.fr/cyclosm/14/8186/5448.png'
    assert 'Headwind' in got[-1][1] and 'github.com' in got[-1][1]          # says who's asking, as the OSM-based servers ask

    # past OpenTopoMap's last zoom (17): the parent tile, enlarged, rather than its "max zoom" picture
    r = client.get('/heatmap/tile/19/261989/174358?layer=opentopo')
    assert r.status_code == 200 and r.mimetype == 'image/png'
    assert got[-1][0] == f'https://a.tile.opentopomap.org/17/{261989 >> 2}/{174358 >> 2}.png'
    assert Image.open(io.BytesIO(r.data)).size == (256, 256)

    # Esri's tile URLs are row before column
    client.get('/heatmap/tile/12/1/2?layer=topo')
    assert got[-1][0].endswith('/World_Topo_Map/MapServer/tile/12/2/1')

    # OS: nothing without a key, then with it; never past the free zooms, never below its first
    n = len(got)
    assert client.get('/heatmap/tile/12/2045/1360?layer=os').status_code == 502 and len(got) == n
    client.post('/settings/maps', data={'osMapsKey': 'os-456'})
    assert client.get('/heatmap/tile/12/2045/1360?layer=os').status_code == 200
    assert got[-1][0] == 'https://api.os.uk/maps/raster/v1/zxy/Outdoor_3857/12/2045/1360.png?key=os-456'
    client.get('/heatmap/tile/18/130944/87040?layer=os')
    assert '/Outdoor_3857/16/32736/21760.png' in got[-1][0]
    n = len(got)
    assert client.get('/heatmap/tile/5/15/10?layer=os').status_code == 502 and len(got) == n

    # Thunderforest's terms forbid proxies: not a layer here at all, and nor is anything unknown
    for name in ('tf_cycle', 'thunderforest', 'nope'):
        assert client.get(f'/heatmap/tile/12/1/2?layer={name}').status_code == 502
    assert len(got) == n


def test_tile_proxy_passes_on_a_failure(client, monkeypatch):
    monkeypatch.setattr(map_tiles.requests, 'get', lambda url, timeout, headers: _Resp(b'', 404))
    assert client.get('/heatmap/tile/14/8186/5448?layer=wmt_mtb').status_code == 502


def test_chart_points_carry_their_place_in_the_streams(client):
    html = client.get('/activities/gps').get_data(as_text=True)
    ride = page_data(html, 'rideData')
    assert ride['coordsFromStream'] is True
    elev = ride['charts']['elevation']
    assert len(elev['idx']) == len(elev['values']) == len(elev['labels'])
    assert elev['idx'][:3] == [0, 2, 4]                                     # every 2nd of 600 points: at most 300
    assert ride['dist'][:3] == [0.0, 11.1, 22.2]                            # the distance stream, for the distance markers


def test_each_chart_point_has_its_distance_and_time(client):
    html = client.get('/activities/gps').get_data(as_text=True)
    ride = page_data(html, 'rideData')
    assert ride['chartAxes'] == ['distance', 'time'] and 'id="chartAxis"' in html     # both: the Distance / Time choice is offered
    for name in ('elevation', 'heartrate'):
        s = ride['charts'][name]
        assert s['secs'] == [STREAMS['time']['data'][i] for i in s['idx']]      # the time at the same place in the streams
        assert s['dist'] == [round(STREAMS['distance']['data'][i] / 1609.344, 2) for i in s['idx']]
        assert s['labels'] == s['dist']                                         # distance stays the default
    assert ride['pauses'] == []


def test_an_activity_without_distance_is_charted_against_time(client):
    html = client.get('/activities/indoor').get_data(as_text=True)
    ride = page_data(html, 'rideData')
    assert ride['chartAxes'] == ['time'] and 'id="chartAxis"' not in html       # nothing to choose between
    for name in ('heartrate', 'power'):
        s = ride['charts'][name]
        assert s['dist'] is None
        assert s['secs'] == s['labels'] == [INDOOR['time']['data'][i] - 100 for i in s['idx']]    # seconds since the start


def test_a_polyline_track_is_matched_by_distance(client):
    html = client.get('/activities/poly').get_data(as_text=True)
    ride = page_data(html, 'rideData')
    assert ride['coordsFromStream'] is False
    assert ride['dist'] is None and ride['distance'] == 5000                # worked out from the points, stretched to the 5 km (static/js/activity.js)


def test_a_track_recorded_with_no_distance_has_the_choice_too(client, app):
    """As a Zwift run's: its file has the track and the time, and no distance along the way (services/sensor_distance.with_distance)."""
    n = 1200
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData) "
                   "VALUES ('nodist', 'Zwift run', 'VirtualRun', 1, '2026-10-04T08:00:00', 3600, 1200, '{}')")
        _streams.save(db, 'nodist', json.dumps({'time': {'data': list(range(n))}, 'heartrate': {'data': [150] * n},
                                                'latlng': {'data': [[-11.64 + i * 3 / 111_195, 166.95] for i in range(n)]}}))
        db.commit()
    html = client.get('/activities/nodist').get_data(as_text=True)
    ride = page_data(html, 'rideData')
    assert ride['chartAxes'] == ['distance', 'time'] and 'id="chartAxis"' in html
    assert ride['dist'][-1] == 3600 and ride['charts']['pace']                   # the activity's own distance
    assert client.get('/activities/nodist/charts').get_json()['dist'][-1] == round(3600 / 1609.344, 3)
