"""The route planner (services/route_planner.py): who may use a way (services/path_rules.py, and BRouter's profile, which must agree), the route
through the waypoints with a pretend BRouter, saving and changing it, and the map downloads. Throwaway DB, no network."""
import itertools
import json
import os
import pathlib
import re

import pytest

from services import jobs, path_rules, planned_routes, route_planner
from services.path_rules import NO, PERMISSIVE, PUSH, UNCLEAR, YES, status
from tests.test_planned_routes import app, client  # noqa: F401  (fixtures)

PROFILE = os.path.join(os.path.dirname(route_planner.__file__), 'route_profiles', 'headwind.brf')


# ---------- the law, and the tags ----------

def test_a_public_footpath_is_for_feet_and_a_bridleway_for_bikes_too_in_england():
    footpath = {'highway': 'footway', 'foot': 'designated'}
    farm_track = {'highway': 'track', 'foot': 'designated'}                    # a public footpath along a farm track
    bridleway = {'highway': 'bridleway'}
    unnamed = {'highway': 'path', 'foot': 'designated', 'horse': 'designated'}  # a bridleway whose bicycle= is missing
    assert [status(t, False, 'ew') for t in (footpath, farm_track, bridleway, unnamed)] == [YES] * 4
    assert [status(t, True, 'ew') for t in (footpath, farm_track, bridleway, unnamed)] == [NO, NO, YES, YES]


def test_scotland_lets_bikes_on_paths_and_northern_ireland_does_not():
    path, bridleway = {'highway': 'path', 'foot': 'designated'}, {'highway': 'bridleway'}
    assert (status(path, True, 'scotland'), status(path, True, 'ni')) == (YES, NO)
    assert (status(bridleway, True, 'scotland'), status(bridleway, True, 'ni')) == (YES, UNCLEAR)
    assert status({'highway': 'footway', 'footway': 'sidewalk'}, True, 'scotland') == NO                 # a pavement
    estate = {'highway': 'track', 'access': 'private'}                                                  # closed to cars; people may be let through
    assert [status(estate, True, a) for a in ('scotland', 'ew')] == [UNCLEAR, NO]


def test_a_path_that_says_nothing_is_not_taken_as_allowed_in_england():
    for bike in (True, False):
        assert status({'highway': 'path'}, bike, 'ew') == status({'highway': 'track'}, bike, 'ew') == UNCLEAR
    assert status({'highway': 'track', 'route_bicycle_ncn': 'yes'}, True, 'ew') == YES                   # a signed cycle route
    assert status({'highway': 'track', 'access': 'private', 'route_bicycle_ncn': 'yes'}, True, 'ew') == NO


def test_what_the_tags_say_goes_before_the_type_of_the_way():
    assert status({'highway': 'footway', 'bicycle': 'yes'}, True, 'ew') == YES
    assert status({'highway': 'footway', 'bicycle': 'permissive'}, True, 'ew') == PERMISSIVE
    assert status({'highway': 'footway', 'bicycle': 'dismount'}, True, 'ew') == PUSH
    assert status({'highway': 'track', 'access': 'private', 'foot': 'designated'}, False, 'ew') == YES
    assert status({'highway': 'unclassified', 'access': 'private'}, True, 'ew') == NO
    assert status({'highway': 'motorway', 'bicycle': 'yes'}, True, 'ew') == NO


@pytest.mark.parametrize('lat, lng, where', [
    (51.5, -0.1, 'ew'), (53.2, -4.0, 'ew'), (54.89, -2.93, 'ew'), (55.77, -2.0, 'ew'),                    # London, Wales, Carlisle, Berwick
    (55.95, -3.19, 'scotland'), (55.42, -2.79, 'scotland'), (60.15, -1.15, 'scotland'), (55.42, -5.6, 'scotland'),
    (54.6, -5.93, 'ni'), (53.35, -6.26, 'other'), (54.15, -4.48, 'other'), (48.85, 2.35, 'other'), (-33.9, 151.2, 'other')])
def test_the_area_of_a_place(lat, lng, where):
    assert path_rules.area(lat, lng) == where


def test_a_leg_that_starts_where_two_ways_meet_has_the_tags_of_its_own_ways():
    """BRouter then begins with a row that ends at the start, for a way that the leg doesn't use."""
    line = [(-1.80, 53.30), (-1.79, 53.30), (-1.78, 53.31), (-1.77, 53.31)]
    rows = [['Longitude', 'Latitude', 'WayTags']] + [[str(round(x * 1e6)), str(round(y * 1e6)), t] for (x, y), t in (
        (line[0], 'highway=track surface=dirt'), (line[1], 'highway=unclassified surface=asphalt'), (line[1], 'highway=path'),
        (line[3], 'highway=track surface=dirt'))]
    got = route_planner._read({'geometry': {'coordinates': [[x, y, 100] for x, y in line]}, 'properties': {'messages': rows}}, True, 'ew')
    assert got['spans'] == [[0, 1, YES, 'road', True], [1, 3, UNCLEAR, 'path', False]]


# ---------- the profile says the same ----------

class Brf:
    """Enough of BRouter's profile language to work out a variable: prefix operators, if/then/else, and tag=value|value."""
    TWO = {'or': lambda a, b: bool(a) or bool(b), 'and': lambda a, b: bool(a) and bool(b), 'equal': lambda a, b: a == b,
           'multiply': lambda a, b: a * b, 'min': min, 'max': max}

    def __init__(self, text, **values):
        self.vars = {}
        self.sections = {}
        section = None
        for line in text.splitlines():
            line = line.split('#')[0].strip()
            if line.startswith('---context:'):
                section = self.sections.setdefault(line[11:], [])
            elif line:
                section += line.replace('(', ' ').replace(')', ' ').split()
        self.values = values

    def run(self, section, tags):
        toks, i = self.sections[section], 0

        def expr():
            nonlocal i
            t = toks[i]
            i += 1
            if t in self.TWO:
                a = expr()
                b = expr()
                return self.TWO[t](a, b)
            if t == 'not':
                return not expr()
            if t == 'if':
                cond = expr()
                assert toks[i] == 'then', toks[i - 5:i + 5]
                i += 1
                yes = expr()
                assert toks[i] == 'else', toks[i - 5:i + 5]
                i += 1
                no = expr()
                return yes if cond else no
            if t in ('true', 'false'):
                return t == 'true'
            if re.fullmatch(r'-?\d+(\.\d+)?', t):
                return float(t)
            if '=' in t:
                key, wanted = t.split('=', 1)
                return tags.get(key, '') in wanted.split('|')
            return self.vars[t]                                    # a KeyError: a name the profile uses before it sets it

        while i < len(toks):
            assert toks[i] == 'assign', toks[i - 3:i + 3]
            name = toks[i + 1]
            i += 2
            if toks[i] == '=':
                i += 1
            self.vars[name] = expr()
            if section == 'global' and name in self.values:
                self.vars[name] = float(self.values[name])
        return self.vars


HIGHWAYS = ('primary', 'unclassified', 'service', 'cycleway', 'pedestrian', 'steps', 'footway', 'bridleway', 'path', 'track', 'motorway', 'construction',
            'platform')
OWN = (None, 'yes', 'designated', 'permissive', 'no', 'private', 'dismount', 'destination', 'use_sidepath', 'unknown')
GENERAL = (None, 'yes', 'permissive', 'no', 'private', 'agricultural', 'destination', 'customers')


def _ways():
    def way(**t):
        return {k.replace('__', ':'): v for k, v in t.items() if v}
    for hw in HIGHWAYS:
        for foot, bicycle in itertools.product(OWN, OWN):
            yield way(highway=hw, foot=foot, bicycle=bicycle)
        for access, vehicle, foot, horse in itertools.product(GENERAL, GENERAL, (None, 'designated'), (None, 'designated')):
            yield way(highway=hw, access=access, vehicle=vehicle, foot=foot, horse=horse)
        for route, access in itertools.product(('route_bicycle_ncn', 'route_mtb_lcn', 'route_foot_lwn', 'route_hiking_nwn'), GENERAL):
            yield way(highway=hw, access=access, **{route: 'yes'})
        yield way(highway=hw, motorroad='yes')
    for service in ('driveway', 'parking_aisle', 'emergency_access'):
        yield way(highway='service', service=service)
    yield way(highway='footway', footway='sidewalk')
    yield way(route='ferry')
    yield way(route='ferry', bicycle='no', foot='no')


@pytest.mark.parametrize('where', path_rules.AREAS)
@pytest.mark.parametrize('bike', [True, False])
def test_the_profile_and_the_page_have_the_same_rules(bike, where):
    """BRouter must never be sent down a way that the page would say is allowed when it isn't, nor the other way round."""
    for off in (False, True):
        brf = Brf(route_planner._profile(bike, off, where)[1])
        brf.run('global', {})
        for t in _ways():
            got = brf.run('way', t)
            assert int(got['status']) == status(t, bike, where), (t, bike, where)
            assert (got['costfactor'] >= 10000) == (status(t, bike, where) == NO), t
            assert 1 <= got['costfactor'] <= 10000


def test_what_a_route_prefers():
    def cost(bike, off, **t):
        brf = Brf(route_planner._profile(bike, off, 'ew')[1])
        brf.run('global', {})
        return brf.run('way', t)['costfactor']
    lane, bridleway, main = {'highway': 'unclassified', 'surface': 'asphalt'}, {'highway': 'bridleway'}, {'highway': 'primary'}
    for bike in (True, False):
        assert cost(bike, True, **bridleway) < cost(bike, True, **lane) < cost(bike, True, **main)
        assert cost(bike, False, **lane) < cost(bike, False, **main) and cost(bike, False, **lane) < cost(bike, False, **bridleway)
        assert cost(bike, True, highway='track') > cost(bike, True, highway='track', foot='yes', bicycle='yes')      # not recorded: only with no better way


def test_a_gate_does_not_close_a_right_of_way_and_a_private_one_does():
    def initial(bike, way, node):
        brf = Brf(route_planner._profile(bike, True, 'ew')[1])
        brf.run('global', {})
        granted = brf.run('way', way)['nodeaccessgranted']
        return brf.run('node', dict(node, **({'nodeaccessgranted': 'yes'} if granted else {})))['initialcost']
    gate = {'barrier': 'gate', 'access': 'private'}
    assert initial(False, {'highway': 'track', 'foot': 'designated'}, gate) == 0
    assert initial(False, {'highway': 'track'}, gate) >= 1e6
    assert initial(True, {'highway': 'bridleway', 'horse': 'designated'}, gate) < 1000
    assert initial(True, {'highway': 'path', 'bicycle': 'yes'}, {'barrier': 'stile'}) < 1000
    assert initial(True, {'highway': 'residential'}, {'highway': 'crossing', 'bicycle': 'no'}) < 1000      # a crossing on the road isn't a barrier


# ---------- BRouter, pretended ----------

class Reply:
    def __init__(self, code=200, text='', data=None):
        self.status_code, self.text, self._data = code, text if data is None else json.dumps(data), data

    def json(self):
        return self._data

    def raise_for_status(self):
        assert self.status_code < 400


class PretendBRouter:
    """Joins two points with four steps east then north, on the ways it is given; keeps the profiles it was sent."""

    def __init__(self):
        self.profiles, self.asked, self.ways, self.say = {}, [], ['highway=bridleway', 'highway=track'], None

    def post(self, url, data=None, **kw):
        self.profiles[url.rsplit('custom_', 1)[1]] = data.decode()
        return Reply(data={'profileid': 'x'})

    def get(self, url, **kw):
        name = re.search(r'profile=custom_([\w-]+)', url).group(1)
        if name not in self.profiles:
            return Reply(500)
        (lng1, lat1), (lng2, lat2) = ([float(x) for x in p.split(',')] for p in re.search(r'lonlats=([^&]+)', url).group(1).split('|'))
        self.asked.append((name, (lat1, lng1), (lat2, lng2)))
        if self.say:
            return Reply(400, self.say)
        pts = [[lng1, lat1, 100], [(lng1 + lng2) / 2, lat1, 110], [lng2, lat1, 120], [lng2, (lat1 + lat2) / 2, 130], [lng2, lat2, 140]]
        rows = [['Longitude', 'Latitude', 'WayTags']]
        for p, way in ((pts[2], self.ways[0]), (pts[4], self.ways[1])):
            rows.append([str(round(p[0] * 1e6)), str(round(p[1] * 1e6)), way])
        return Reply(data={'features': [{'geometry': {'coordinates': pts}, 'properties': {'messages': rows}}]})


@pytest.fixture
def brouter(monkeypatch):
    fake = PretendBRouter()
    monkeypatch.setenv('BROUTER_URL', 'http://brouter:17777/')
    monkeypatch.setattr(route_planner.requests, 'get', fake.get)
    monkeypatch.setattr(route_planner.requests, 'post', fake.post)
    route_planner._legs.clear()
    yield fake
    route_planner._legs.clear()


WPS = [{'lat': 53.36, 'lng': -1.80}, {'lat': 53.37, 'lng': -1.78}, {'lat': 53.38, 'lng': -1.79}]
BIKE = {'by': 'bike', 'surface': 'offroad'}


def test_a_route_says_how_far_is_allowed_and_where_the_map_does_not_say(client, brouter):
    got = client.post('/planner/plan', json={'waypoints': WPS, **BIKE}).get_json()
    assert got['ok'] and got['areas'] == ['ew'] and len(got['legs']) == 2
    assert got['legs'][0]['spans'] == [[2, 4, 'unclear']]                       # the bridleway needs no colour, the track does
    assert got['status']['yes'] > 1000 and got['status']['unclear'] == pytest.approx(2224, abs=5)
    assert sum(got['status'].values()) == pytest.approx(got['distM'], abs=3)
    assert got['gainM'] > 0 and got['secs'] > 0


def test_only_the_legs_beside_a_moved_waypoint_are_asked_for_again(client, brouter):
    client.post('/planner/plan', json={'waypoints': WPS, **BIKE})
    assert len(brouter.asked) == 2 and len(brouter.profiles) == 1
    client.post('/planner/plan', json={'waypoints': WPS[:2] + [{'lat': 53.39, 'lng': -1.79}], **BIKE})
    assert len(brouter.asked) == 3
    client.post('/planner/plan', json={'waypoints': WPS, 'by': 'foot', 'surface': 'road'})
    assert len(brouter.asked) == 5 and len(brouter.profiles) == 2               # each kind of route has a profile of its own


def test_the_profiles_differ_by_name(brouter):
    """BRouter mixes up settings sent in the address (the module's docstring), so none are."""
    names = {route_planner._profile(b, o, w)[0] for b in (0, 1) for o in (0, 1) for w in path_rules.AREAS}
    assert len(names) == 16


def test_a_route_over_the_border_keeps_to_the_stricter_law(client, brouter):
    brouter.ways = ['highway=footway', 'highway=footway']
    over = [{'lat': 55.60, 'lng': -2.45}, {'lat': 55.60, 'lng': -2.10}]          # Kelso's side to Wooler's
    got = client.post('/planner/plan', json={'waypoints': over, **BIKE}).get_json()
    assert got['areas'] == ['ew']
    in_scotland = [{'lat': 56.60, 'lng': -4.0}, {'lat': 56.61, 'lng': -4.01}]
    assert client.post('/planner/plan', json={'waypoints': in_scotland, **BIKE}).get_json()['areas'] == ['scotland']


def test_a_straight_line_joins_the_legs_beside_it_and_is_not_checked(client, brouter):
    wps = [WPS[0], WPS[1], dict(WPS[2], straight=True)]
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    assert len(brouter.asked) == 1
    assert got['legs'][1]['straight'] and got['legs'][1]['points'][0][:2] == got['legs'][0]['points'][-1][:2]
    assert got['straightM'] == pytest.approx(1296, abs=5)


def test_a_leg_with_no_way_is_named_and_the_route_cannot_be_saved(client, brouter):
    brouter.say = 'target island detected for section 0'
    got = client.post('/planner/plan', json={'waypoints': WPS[:2], **BIKE}).get_json()
    assert not got['ok'] and 'no way between' in got['legs'][0]['error']
    r = client.post('/planner/routes', json={'name': 'Nowhere', 'waypoints': WPS[:2], **BIKE})
    assert r.status_code == 400 and client.get('/planner/routes').get_json() == []


def test_a_way_far_from_the_click_is_no_answer(client, brouter, monkeypatch):
    real = route_planner._read
    monkeypatch.setattr(route_planner, '_read', lambda *a: (lambda got: got['points'].insert(0, [53.5, -1.8, 1]) or got)(real(*a)))
    assert 'too far' in client.post('/planner/plan', json={'waypoints': WPS[:2], **BIKE}).get_json()['legs'][0]['error']


def test_brouter_out_of_reach_says_so(client, brouter, monkeypatch):
    def down(*a, **kw):
        raise route_planner.requests.ConnectionError('no')
    monkeypatch.setattr(route_planner.requests, 'get', down)
    r = client.post('/planner/plan', json={'waypoints': WPS, **BIKE})
    assert r.status_code == 502 and 'BRouter' in r.get_json()['error']


def test_a_brouter_that_cannot_save_the_profile_says_so(client, brouter, monkeypatch):
    """Its reply then, seen from the image of 1.7.11: 200, and a 500 as the text. It is not a connection fault."""
    class NotJson(Reply):
        def json(self):
            raise route_planner.requests.exceptions.JSONDecodeError('Expecting value', self.text, 0)
    monkeypatch.setattr(route_planner.requests, 'post', lambda *a, **kw: NotJson(200, 'HTTP/1.1 500 Internal Server Error'))
    r = client.post('/planner/plan', json={'waypoints': WPS, **BIKE})
    assert r.status_code == 502 and 'CUSTOMPROFILESPATH' in r.get_json()['error']


def test_compose_gives_brouter_a_profile_folder_it_can_write():
    """BRouter puts CUSTOMPROFILESPATH after its /profiles2, so the image's own value, /customprofiles, is a folder that isn't there."""
    text = (pathlib.Path(__file__).resolve().parent.parent / 'docker-compose.yml').read_text(encoding='utf-8')
    path = re.search(r'^\s*- CUSTOMPROFILESPATH=(\S+)', text, re.M).group(1)
    assert os.path.normpath('/profiles2/' + path) == '/customprofiles'


@pytest.mark.parametrize('bad', [{'waypoints': WPS[:1]}, {'waypoints': [{'lat': 'x'}, {}]}, {'waypoints': [{'lat': 95, 'lng': 0}, WPS[0]]},
                                 {'waypoints': WPS, 'by': 'car'}, {}])
def test_a_wrong_question_is_refused(client, brouter, bad):
    assert client.post('/planner/plan', json=bad).status_code == 400


# ---------- saving, changing, exporting ----------

def test_a_planned_route_is_saved_with_its_line_and_can_be_changed(client, brouter):
    new = client.post('/planner/routes', json={'name': 'Moor', 'waypoints': WPS, 'sportType': 'GravelRide', **BIKE}).get_json()
    route = client.get(f"/planner/routes/{new['id']}").get_json()
    assert len(route['track']) == 9 and route['waypoints'] == WPS and route['plan'] == BIKE and route['sportType'] == 'GravelRide'
    assert route['gainM'] > 0
    line = client.get('/routes/lines').get_json()['lines'][str(new['id'])]

    moved = [WPS[0], dict(WPS[1], lng=-1.77), WPS[2]]
    r = client.post(f"/planner/routes/{new['id']}", json={'name': 'Moor again', 'waypoints': moved, 'by': 'foot', 'surface': 'offroad'})
    assert r.status_code == 200
    route = client.get(f"/planner/routes/{new['id']}").get_json()
    assert (route['name'], route['sportType'], route['plan']['by']) == ('Moor again', 'Hike', 'foot')      # a gravel ride isn't on foot
    assert client.get('/routes/lines').get_json()['lines'][str(new['id'])] != line                          # not the remembered one
    assert len(client.get('/planner/routes').get_json()) == 1
    assert client.get(f"/routes/{new['id']}").status_code == 200


def test_the_same_line_under_a_new_name_is_refused_with_the_name_it_has(client, brouter):
    """Save as new with nothing changed: the new name would be lost without a word."""
    client.post('/planner/routes', json={'name': 'Moor', 'waypoints': WPS, **BIKE})
    r = client.post('/planner/routes', json={'name': 'Moor on Sunday', 'waypoints': WPS, **BIKE})
    assert r.status_code == 409 and 'this line: Moor.' in r.get_json()['error']
    assert [x['name'] for x in client.get('/planner/routes').get_json()] == ['Moor']


def test_only_a_route_of_the_planners_is_changed_in_place(client, brouter):
    client.post('/planner/routes/from-activity/run1')
    rid = client.get('/planner/routes').get_json()[0]['id']
    assert client.post(f'/planner/routes/{rid}', json={'name': 'x', 'waypoints': WPS, **BIKE}).status_code == 400
    assert client.post('/planner/routes/999', json={'name': 'x', 'waypoints': WPS, **BIKE}).status_code == 404
    wps = client.get(f'/planner/routes/{rid}/waypoints').get_json()['waypoints']
    assert all(w['line'] for w in wps[1:])                                      # a copy keeps to the line it came from


def test_the_export_is_the_line_with_its_heights(client, brouter):
    gpx = client.post('/planner/export', json={'name': 'Moor', 'waypoints': WPS, **BIKE}).data.decode()
    assert gpx.count('<trkpt') == 9 and '<ele>110.0</ele>' in gpx


def test_without_brouter_the_planner_draws_straight_lines(client, monkeypatch):
    monkeypatch.delenv('BROUTER_URL', raising=False)
    page = client.get('/planner/').data.decode()
    assert 'joined by straight lines' in page and 'data-by=' not in page
    got = client.post('/planner/plan', json={'waypoints': WPS}).get_json()
    assert got['ok'] and got['straightM'] == pytest.approx(got['distM'], abs=2)
    new = client.post('/planner/routes', json={'name': 'Lake', 'waypoints': WPS}).get_json()
    route = client.get(f"/planner/routes/{new['id']}").get_json()
    assert route['track'] is None and route['plan'] is None and route['sportType'] is None


def test_the_map_has_a_button_for_your_location(client):
    """In the page also without BRouter. The answers of the browser (allowed, refused, not https) are tried by hand."""
    page = client.get('/planner/').data.decode()
    assert re.search(r'<button[^>]*id="btnHere"[^>]*aria-label="Go to your location"', page)
    script = (pathlib.Path(__file__).resolve().parent.parent / 'static' / 'js' / 'route_builder.js').read_text(encoding='utf-8')
    assert 'isSecureContext' in script and 'getCurrentPosition' in script


# ---------- the map files ----------

def test_the_squares_of_a_place():
    assert route_planner.square(53.36, -1.8) == 'W5_N50'
    assert route_planner.square(51.5, 0.1) == 'E0_N50'
    assert route_planner.square(-33.9, 151.2) == 'E150_S35'
    assert route_planner.square(55.0, -5.0) == 'W5_N55'


def test_a_missing_map_is_asked_for_and_downloaded(client, app, brouter, monkeypatch, tmp_path):
    brouter.say = 'datafile W5_N50.rd5 not found'
    r = client.post('/planner/plan', json={'waypoints': [WPS[0], {'lat': 53.36, 'lng': 0.3}], **BIKE})
    assert r.status_code == 409 and r.get_json()['needsMap'] == ['E0_N50', 'W5_N50']

    files = {'W5_N50': b'm' * 3000}
    seen = []

    class Download:
        def __init__(self, name):
            self.body = files.get(name)
            self.status_code = 200 if self.body else 404
            self.headers = {'Content-Length': str(len(self.body or b''))}
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def iter_content(self, n): yield self.body

    def get(url, **kw):
        seen.append(url)
        return Download(re.search(r'segments4/(\w+)\.rd5$', url).group(1))
    monkeypatch.setattr(route_planner.requests, 'get', get)
    monkeypatch.setattr(route_planner.dem_tiles, 'check_room', lambda n=0: None)
    assert client.post('/planner/map', json={'squares': ['W5_N50', 'E0_N50', '../../etc/passwd']}).status_code == 202
    jobs.run_queued(app)
    assert seen == [route_planner.MAP_HOST + 'E0_N50.rd5', route_planner.MAP_HOST + 'W5_N50.rd5']
    got = client.get('/planner/map').get_json()
    assert got['squares'] == ['W5_N50'] and got['bytes'] == 3000 and got['job']['state'] == 'done' and not got['old']
    assert os.listdir(tmp_path / 'brouter' / 'segments4').count('W5_N50.part') == 0
    with app.app_context():
        assert route_planner.missing_squares([(53.36, -1.8), (53.36, 0.3)]) == []        # the other one is sea


def test_a_download_cut_short_leaves_the_map_that_was_there(client, app, monkeypatch, tmp_path):
    folder = tmp_path / 'brouter' / 'segments4'
    folder.mkdir(parents=True)
    (folder / 'W5_N50.rd5').write_bytes(b'old')

    class Short:
        status_code, headers = 200, {'Content-Length': '100'}
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def iter_content(self, n): yield b'half'
    monkeypatch.setattr(route_planner.requests, 'get', lambda *a, **kw: Short())
    monkeypatch.setattr(route_planner.dem_tiles, 'check_room', lambda n=0: None)
    assert client.post('/planner/map', json={}).status_code == 202               # none named: the ones here, again
    jobs.run_queued(app)
    assert client.get('/planner/map').get_json()['job']['state'] == 'failed'
    assert (folder / 'W5_N50.rd5').read_bytes() == b'old' and len(list(folder.iterdir())) == 1


def test_a_route_from_before_the_planner_worked_still_opens(client, app):
    with app.app_context():
        from database import get_db
        db = get_db()
        rid, _ = planned_routes.save(db, 1, 'Old', waypoints=[{'lat': 52.4, 'lng': -1.7}, {'lat': 52.5, 'lng': -1.8}])
        db.commit()
    got = client.get(f'/planner/routes/{rid}').get_json()
    assert got['plan'] is None and len(got['waypoints']) == 2


def test_brouter_busy_with_another_route_is_asked_again(client, brouter, monkeypatch):
    """It stops a search older than two seconds for a newer one, which doesn't mean that there is no way."""
    real, killed = brouter.get, []

    def get(url, **kw):
        if brouter.profiles and len(killed) < 2:
            killed.append(url)
            return Reply(400, 'operation killed by thread-priority-watchdog after 2 seconds')
        return real(url, **kw)
    monkeypatch.setattr(route_planner.requests, 'get', get)
    assert client.post('/planner/plan', json={'waypoints': WPS[:2], **BIKE}).get_json()['ok'] and len(killed) == 2
    route_planner._legs.clear()
    monkeypatch.setattr(route_planner.requests, 'get', lambda url, **kw: Reply(400, 'operation killed by thread-priority-watchdog after 2 seconds'))
    assert 'busy' in client.post('/planner/plan', json={'waypoints': WPS[:2], **BIKE}).get_json()['legs'][0]['error']


# ---------- a route from a file, edited ----------

def _file(client, n=160):
    """A route from a GPX file of 5 km, 1 m up at each point, as waypoints to edit."""
    import io

    from tests.test_planned_routes import trk
    rid = client.post('/planner/routes/import', data={'files': [(io.BytesIO(trk(n)), 'a.gpx')]}, content_type='multipart/form-data').get_json()[0]['id']
    return client.get(f'/planner/routes/{rid}').get_json()['track'], client.get(f'/planner/routes/{rid}/waypoints').get_json()['waypoints']


def test_an_edited_file_has_few_waypoints_and_keeps_its_line_and_heights(client, brouter):
    track, wps = _file(client)
    assert 8 <= len(wps) <= 12 and 'line' not in wps[0]
    assert [p for w in wps[1:] for p in w['line'][1:]] == track[1:]
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    assert not brouter.asked and got['ok'] and got['lineM'] == round(got['distM']) and not got['straightM']
    assert got['gainM'] == pytest.approx(159, abs=1)
    new = client.post('/planner/routes', json={'name': 'Copy', 'waypoints': wps, **BIKE})
    assert new.status_code == 409                           # the line didn't change


def test_only_the_legs_beside_a_moved_waypoint_of_a_file_follow_ways(client, brouter):
    track, wps = _file(client)
    wps[4] = {'lat': wps[4]['lat'], 'lng': -1.69}           # as the page sends a moved one
    del wps[5]['line']
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    assert len(brouter.asked) == 2 and [i for i, x in enumerate(got['legs']) if not x['line']] == [3, 4]
    rid = client.post('/planner/routes', json={'name': 'Copy', 'waypoints': wps, **BIKE}).get_json()['id']
    saved = client.get(f'/planner/routes/{rid}').get_json()
    assert saved['waypoints'] == wps and saved['gainM'] == got['gainM']
    assert saved['track'][:40] == track[:40] and saved['track'][-40:] == track[-40:]


def test_the_heights_of_a_new_part_meet_those_of_the_file(client, brouter):
    _, wps = _file(client)
    wps[4] = {'lat': wps[4]['lat'], 'lng': -1.69}
    del wps[5]['line']
    legs = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()['legs']
    assert legs[3]['points'][0][2] == legs[2]['points'][-1][2] and legs[4]['points'][-1][2] == legs[5]['points'][0][2]
    kept = next(iter(route_planner._legs.values()))
    assert [p[2] for p in kept['points']] == [100, 110, 120, 130, 140]         # the remembered leg is as BRouter gave it


def test_a_line_that_does_not_join_its_waypoints_is_not_used(client, brouter):
    wps = [WPS[0], dict(WPS[1], line=[[53.36, -1.80, 1], [53.0, -1.0, 2]])]
    assert route_planner.waypoints(wps) == WPS[:2]
    for bad in ('x', [1, 2], [[53.36, -1.8]], [['a', 'b'], ['c', 'd']]):
        assert route_planner.waypoints([WPS[0], dict(WPS[1], line=bad)]) == WPS[:2]


def test_a_file_can_be_edited_without_brouter(client, monkeypatch):
    monkeypatch.delenv('BROUTER_URL', raising=False)
    _, wps = _file(client)
    wps.insert(1, {'lat': 52.41, 'lng': -1.69})
    del wps[2]['line']
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    assert got['ok'] and [x['straight'] for x in got['legs']] == [True, True]
