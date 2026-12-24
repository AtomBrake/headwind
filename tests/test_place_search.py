"""Finding a typed place (services/place_search.py, /places/search): coordinates read with no lookup, a place name looked up on the Nominatim
Settings names (OpenStreetMap's own by default, a self-hosted one, or none), never in demo mode; and what the race picker's Nearest to box gets
(services/segment_race.route_places, the note beside the box). Nothing here reaches the network: requests.get is replaced."""
import json

import pytest

import database
from services import place_search, segment_race
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    place_search._cache.clear()
    monkeypatch.setattr(place_search, 'GAP_S', 0)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)


class _Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(response=self)

    def json(self):
        return self.data


KESWICK = [{'lat': '54.6013', 'lon': '-3.1347', 'display_name': 'Keswick, Cumberland, England',
            'boundingbox': ['54.58', '54.62', '-3.16', '-3.11']}]


@pytest.fixture
def nominatim(monkeypatch):
    """The calls made: [(url, params, headers)], each answered with KESWICK (or what .reply holds)."""
    class Calls(list):
        reply = None
    calls = Calls()

    def get(url, params=None, headers=None, **kw):
        calls.append((url, params, headers))
        return calls.reply or _Reply(KESWICK)
    monkeypatch.setattr(place_search.requests, 'get', get)
    return calls


def in_app(client, fn):
    with client.application.app_context():
        d = database.get_db()
        out = fn(d)
        d.commit()
        return out


# ── Coordinates ──

@pytest.mark.parametrize('text, want', [
    ('54.6013, -3.1347', (54.6013, -3.1347)),
    ('54.6013 -3.1347', (54.6013, -3.1347)),
    ('  -33.9,18.42 ', (-33.9, 18.42)),
    ('54.6° N, 3.13° W', (54.6, -3.13)),
    ('33.9S 18.4E', (-33.9, 18.4)),
    ('geo:54.6,-3.13', (54.6, -3.13)),
    ('https://www.google.com/maps/@54.6013,-3.1347,14z', (54.6013, -3.1347)),
    ('https://www.openstreetmap.org/#map=13/54.6013/-3.1347', (54.6013, -3.1347)),
])
def test_coordinates_are_read_without_a_lookup(text, want, nominatim):
    assert place_search.coords(text) == want
    assert place_search.lookup(text) == [{'name': f'{want[0]}, {want[1]}', 'lat': want[0], 'lng': want[1], 'box': None}]
    assert nominatim == []


@pytest.mark.parametrize('text', ['Keswick', '95, 200', '54.6', '', 'A66 2', 'route 66, 7'])
def test_what_isnt_coordinates_isnt_taken_for_them(text):
    assert place_search.coords(text) is None


# ── Looking a name up ──

def test_a_name_is_looked_up_on_openstreetmap_by_default_and_remembered(client, nominatim):
    with client.application.app_context():
        got = place_search.lookup('  Keswick ')
        assert got == [{'name': 'Keswick, Cumberland, England', 'lat': 54.6013, 'lng': -3.1347, 'box': [[54.58, -3.16], [54.62, -3.11]]}]
        url, params, headers = nominatim[0]
        assert url == 'https://nominatim.openstreetmap.org/search' and params['q'] == 'Keswick' and params['format'] == 'jsonv2'
        assert 'Headwind' in headers['User-Agent'] and '@' not in headers['User-Agent']         # says what it is, and nobody's address
        assert place_search.lookup('keswick') == got and len(nominatim) == 1                    # asked once


def test_a_self_hosted_nominatim_is_asked_instead(client, nominatim):
    in_app(client, lambda d: d.execute("UPDATE Settings SET placeSearch='https://geo.example.net' WHERE id=1"))
    with client.application.app_context():
        place_search.lookup('Keswick')
        assert nominatim[0][0] == 'https://geo.example.net/search'
        assert place_search.describe() == {'on': True, 'osm': False, 'host': 'geo.example.net', 'demo': False}


def test_off_looks_nothing_up_but_coordinates_still_work(client, nominatim):
    in_app(client, lambda d: d.execute("UPDATE Settings SET placeSearch='off' WHERE id=1"))
    with client.application.app_context():
        with pytest.raises(place_search.Unavailable, match='off'):
            place_search.lookup('Keswick')
        assert place_search.lookup('54.6, -3.13')[0]['lat'] == 54.6
    r = client.get('/places/search?q=Keswick').get_json()
    assert r['places'] == [] and 'off' in r['error'] and nominatim == []


def test_demo_mode_never_looks_up_whatever_the_setting(client, nominatim, monkeypatch):
    monkeypatch.setenv('HEADWIND_DEMO', '1')
    with client.application.app_context():
        assert place_search.base() is None and place_search.describe()['demo'] is True
        with pytest.raises(place_search.Unavailable, match='demo'):
            place_search.lookup('Keswick')
    from services import demo
    assert demo.decide('GET', 'places.search') is not None                      # and the endpoint is shut
    assert nominatim == []


def test_a_nominatim_that_fails_says_so(client, nominatim):
    nominatim.reply = _Reply({'error': 'busy'}, status=503)
    r = client.get('/places/search?q=Keswick').get_json()
    assert r['places'] == [] and '503' in r['error']
    nominatim.reply = _Reply({'not': 'a list'})
    assert client.get('/places/search?q=Ambleside').get_json()['places'] == []


def test_the_endpoint_gives_places(client, nominatim):
    assert client.get('/places/search?q=Keswick').get_json() == {'places': [
        {'name': 'Keswick, Cumberland, England', 'lat': 54.6013, 'lng': -3.1347, 'box': [[54.58, -3.16], [54.62, -3.11]]}]}
    assert client.get('/places/search?q=').get_json() == {'places': []}


# ── The setting ──

def saved(client):
    return in_app(client, lambda d: d.execute('SELECT placeSearch FROM Settings WHERE id=1').fetchone()[0])


def test_settings_choose_where_names_are_looked_up(client):
    page = client.get('/settings/maps').get_data(as_text=True)
    assert 'id="place-search"' in page and 'value="osm" checked' in page
    client.post('/settings/place-search', data={'placeSearch': 'own', 'placeSearchUrl': 'https://geo.example.net/'})
    assert saved(client) == 'https://geo.example.net'
    assert 'value="https://geo.example.net"' in client.get('/settings/maps').get_data(as_text=True)
    r = client.post('/settings/place-search', data={'placeSearch': 'own', 'placeSearchUrl': 'geo.example.net'})
    assert r.status_code == 302 and saved(client) == 'https://geo.example.net'                  # not an address: kept as it was
    client.post('/settings/place-search', data={'placeSearch': 'off'})
    assert saved(client) == 'off' and 'value="off" checked' in client.get('/settings/maps').get_data(as_text=True)
    client.post('/settings/place-search', data={'placeSearch': 'osm'})
    assert saved(client) is None


# ── The race picker's Nearest to ──

def picker(client):
    page = client.get('/challenges/new?kind=segments').get_data(as_text=True)
    return page, json.loads(page.split('<script type="application/json" id="rpData">', 1)[1].split('</script>', 1)[0])


def test_the_picker_offers_saved_routes_and_says_where_names_go(client):
    def add(d):
        track = [[54.6 + i * 0.001, -3.13, 100] for i in range(300)]
        d.execute("INSERT INTO PlannedRoute (name, waypoints, track, riderId) VALUES ('Lakes loop', '[]', ?, 1)", [json.dumps(track)])
        d.execute("INSERT INTO PlannedRoute (name, waypoints, riderId) VALUES ('One point', ?, 1)", [json.dumps([{'lat': 54, 'lng': -3}])])
    in_app(client, add)
    page, data = picker(client)
    assert [r['name'] for r in data['routes']] == ['Lakes loop']                        # one with a single point can't be near anything
    line = data['routes'][0]['line']
    assert len(line) <= segment_race.MAP_POINTS and line[0] == [54.6, -3.13] and line[-1] == [54.899, -3.13]
    assert data['lookup'] is True and 'Headwind sends the text of a place name to the Nominatim of OpenStreetMap' in ' '.join(page.split()) and '>Find</button>' in page

    in_app(client, lambda d: d.execute("UPDATE Settings SET placeSearch='off' WHERE id=1"))
    page, data = picker(client)
    assert data['lookup'] is False and 'Place names are off' in page and '>Find</button>' not in page
