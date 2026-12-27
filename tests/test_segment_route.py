"""A route through segments (services/segment_route.py, and the leg along one in services/route_planner.py): the best order, the direction and the line
of each segment, and saving it. With a pretend BRouter, on made-up lines. Throwaway DB, no network."""
import itertools
import json
import random

import pytest

from services import dem_tiles, planned_routes, route_planner, segment_route
from tests.test_planned_routes import app, client  # noqa: F401  (fixtures)
from tests.test_route_planner import BIKE, PretendBRouter, Reply

START = (53.30, -1.80)


def _line(lat, lng, dlat=0.0, dlng=0.01, n=11):
    return [[round(lat + dlat * i / (n - 1), 6), round(lng + dlng * i / (n - 1), 6)] for i in range(n)]


class Roads(PretendBRouter):
    """Straight ways through all the points it is given, with a climb that depends on the direction: up to the north, down to the south."""

    def get(self, url, **kw):
        import re
        name = re.search(r'profile=custom_([\w-]+)', url).group(1)
        if name not in self.profiles:
            return Reply(500)
        pts = [[float(x) for x in p.split(',')] for p in re.search(r'lonlats=([^&]+)', url).group(1).split('|')]
        self.asked.append((name, *(tuple(p[::-1]) for p in pts)))
        if self.say:
            return Reply(400, self.say)
        pts = [[lng, lat, round((lat - 53) * 1000, 1)] for lng, lat in pts]
        if len(pts) == 2:
            pts.insert(1, [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2 + 0.002, (pts[0][2] + pts[1][2]) / 2 + 5])     # a hill in between
        rows = [['Longitude', 'Latitude', 'WayTags'], [str(round(pts[-1][0] * 1e6)), str(round(pts[-1][1] * 1e6)), self.ways[0]]]
        return Reply(data={'features': [{'geometry': {'coordinates': pts}, 'properties': {'messages': rows}}]})


@pytest.fixture
def brouter(monkeypatch):
    fake = Roads()
    monkeypatch.setenv('BROUTER_URL', 'http://brouter:17777')
    monkeypatch.setattr(route_planner.requests, 'get', fake.get)
    monkeypatch.setattr(route_planner.requests, 'post', fake.post)
    route_planner._legs.clear()
    yield fake
    route_planner._legs.clear()


@pytest.fixture
def segs(app):
    """Four segments going east, one beside the other, in an order that isn't theirs on the ground; one on foot; one with no line."""
    from database import get_db
    ids = {}
    with app.app_context():
        db = get_db()
        for name, line, sport in (('Third', _line(53.32, -1.76), 'ride'), ('First', _line(53.32, -1.80), 'ride'), ('Second', _line(53.32, -1.78), 'ride'),
                                  ('Path', _line(53.31, -1.80), 'foot'), ('Lost', None, 'ride')):
            ends = line or _line(53.35, -1.80)
            ids[name] = db.execute('INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport) '
                                   'VALUES (?,?,?,?,?,?,?,?,?)', [name, *ends[0], *ends[-1], planned_routes.distance_m(ends), 5,
                                                                  json.dumps(line) if line else None, sport]).lastrowid
        db.commit()
    return ids


def _ask(client, ids, **more):
    return client.post('/planner/segments/route', json={'start': {'lat': START[0], 'lng': START[1]}, 'segments': ids, 'back': True, **BIKE, **more})


# ---------- the order ----------

def test_the_shortest_order_is_the_one_that_trying_them_all_finds():
    rnd = random.Random(3)
    for n in (1, 2, 5, 6):
        for _ in range(8):
            first, last = [rnd.random() for _ in range(n)], [rnd.random() for _ in range(n)]
            between = [[rnd.random() for _ in range(n)] for _ in range(n)]           # not the same both ways

            def cost(o):
                return first[o[0]] + sum(between[a][b] for a, b in zip(o, o[1:])) + last[o[-1]]
            got = segment_route.shortest(first, between, last)
            assert sorted(got) == list(range(n)) and cost(got) == pytest.approx(min(map(cost, itertools.permutations(range(n)))))


@pytest.mark.parametrize('back', [True, False])
def test_the_best_order_needs_only_some_of_the_ways_and_is_still_the_best(brouter, back):
    rnd = random.Random(5)
    lines = [_line(53.3 + rnd.random() / 10, -1.8 + rnd.random() / 10, rnd.uniform(-.01, .01), rnd.uniform(-.01, .01)) for _ in range(6)]
    got = segment_route.best(START, lines, back, 'bike', 'road', 'Ride')
    asked = len([a for a in brouter.asked if len(a) == 3])
    ways = segment_route._Ways(START, lines, back, 'bike', 'road', 'Ride')
    for i, j in itertools.product(range(7), range(7)):
        if i != j:
            ways.ask(i, j)
    least = min(itertools.permutations(range(1, 7)), key=ways.cost)
    assert got['sure'] and ways.cost([k + 1 for k in got['order']]) == pytest.approx(ways.cost(least), abs=1)
    assert asked < 42 and got['links']['distM'] <= got['asked']['distM'] + 35 * got['asked']['gainM']


def test_a_metre_of_climb_counts_by_the_sport():
    assert segment_route.climb_cost('Ride') == pytest.approx(35.4, abs=.1) and segment_route.climb_cost('Run') == pytest.approx(7.9, abs=.1)
    assert segment_route.climb_cost('Kitesurf') == segment_route.CLIMB_M


def test_climb_can_beat_distance(monkeypatch):
    """Two segments: the shorter way round goes over a hill."""
    monkeypatch.setenv('BROUTER_URL', 'http://brouter:17777')
    lines = [_line(53.32, -1.80, dlng=.001), _line(53.32, -1.79, dlng=.001)]

    def leg(a, b, bike, off):
        over = a == START and b == tuple(lines[0][0])
        return {'points': [[*a, 100], [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 400 if over else 100], [*b, 100]]}
    monkeypatch.setattr(route_planner, 'leg', leg)
    assert segment_route.best(START, lines, False, 'bike', 'road', 'Ride')['order'] == [1, 0]


def test_out_of_time_gives_the_best_so_far_and_says_so(brouter):
    lines = [_line(53.32, -1.8 + i / 50) for i in (3, 0, 2, 1)]
    now = iter(range(0, 10_000, 100))
    got = segment_route.best(START, lines, True, 'bike', 'road', 'Ride', clock=lambda: next(now))
    assert not got['sure'] and sorted(got['order']) == [0, 1, 2, 3] and got['links']['distM'] <= got['asked']['distM']


def test_a_way_that_is_not_there_is_left_out(brouter, monkeypatch):
    lines = [_line(53.32, -1.80), _line(53.32, -1.78), _line(53.32, -1.76)]
    real = route_planner.leg

    def leg(a, b, *how):
        if a == tuple(lines[0][-1]) and b == tuple(lines[1][0]):
            raise route_planner.LegError('no way')
        return real(a, b, *how)
    monkeypatch.setattr(route_planner, 'leg', leg)
    got = segment_route.best(START, lines, True, 'bike', 'road', 'Ride')
    assert (0, 1) not in zip(got['order'], got['order'][1:]) and got['asked'] is None and got['links']


# ---------- the page's questions ----------

def test_segments_in_the_athletes_order_or_the_best(client, brouter, segs):
    ids = [segs[n] for n in ('Third', 'First', 'Second')]
    mine = _ask(client, ids, order='mine').get_json()
    assert mine['segments'] == ids and mine['links'] is None
    assert [w.get('seg') for w in mine['waypoints']] == [None, None, ids[0], None, ids[1], None, ids[2], None]
    assert mine['waypoints'][0] == mine['waypoints'][-1] == {'lat': START[0], 'lng': START[1]}
    best = _ask(client, ids, order='best').get_json()
    assert best['segments'] == [segs[n] for n in ('First', 'Second', 'Third')] and best['sure']
    assert best['links']['distM'] < best['asked']['distM']
    assert 'seg' in _ask(client, ids, order='best', back=False).get_json()['waypoints'][-1]


def test_each_segment_is_followed_from_its_start_to_its_finish(client, brouter, segs):
    wps = _ask(client, [segs['Third'], segs['First']]).get_json()['waypoints']
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    assert got['ok'] and [x['segment'] and x['segment']['name'] for x in got['legs']] == [None, 'Third', None, 'First', None]
    leg = got['legs'][1]
    assert leg['segment']['checked'] and leg['points'][0][:2] == [53.32, -1.76] and leg['points'][-1][:2] == [53.32, -1.75]
    assert got['segmentsM'] == pytest.approx(2 * 664, abs=5) and got['uncheckedM'] == 0


def test_a_segment_that_brouter_cannot_follow_keeps_its_own_line(client, brouter, segs, monkeypatch):
    wps = _ask(client, [segs['First']]).get_json()['waypoints']
    monkeypatch.setattr(dem_tiles, 'heights', lambda points, fetch=False: [200.0] * len(points))
    monkeypatch.setattr(route_planner, '_same_line', lambda points, line: False)
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    leg = got['legs'][1]
    assert not leg['segment']['checked'] and [p[:2] for p in leg['points']] == _line(53.32, -1.80) and leg['points'][0][2] == 200
    assert got['ok'] and got['uncheckedM'] == got['segmentsM'] > 600


def test_what_counts_as_along_the_segment():
    line = _line(53.32, -1.80)
    assert route_planner._same_line([[p[0] + 0.0002, p[1], 100] for p in line], line)              # 22 m beside it: GPS
    assert not route_planner._same_line(line[:8], line) and not route_planner._same_line(line[::-1] + line, line)
    assert not route_planner._same_line(line[:5] + [[53.3208, -1.796]] + line[5:], line)           # there and back, 90 m off


def test_the_list_has_the_segments_of_the_sport(client, segs):
    assert [s['name'] for s in client.get('/planner/segments?by=bike').get_json()] == ['First', 'Lost', 'Second', 'Third']
    assert [s['name'] for s in client.get('/planner/segments?by=foot').get_json()] == ['Path']
    every = {s['name']: s for s in client.get('/planner/segments').get_json()}
    assert len(every) == 5 and every['Lost']['line'] is None and every['First']['line'][0] == [53.32, -1.8]


def test_a_segment_that_is_part_of_another_is_done_with_it(client, app, brouter, segs):
    from database import get_db
    with app.app_context():
        db = get_db()
        long, other_way = _line(53.32, -1.81, dlng=0.03, n=31), _line(53.32, -1.79, dlng=-0.01)
        for name, line in (('Long', long), ('Back again', other_way)):
            segs[name] = db.execute('INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, polyline, sport) '
                                    "VALUES (?,?,?,?,?,?,?,'ride')", [name, *line[0], *line[-1], planned_routes.distance_m(line), json.dumps(line)]).lastrowid
        db.commit()
    got = _ask(client, [segs['First'], segs['Long'], segs['Back again']]).get_json()
    assert got['segments'] == [segs['Long'], segs['Back again']] and got['inside'] == {str(segs['First']): segs['Long']}


@pytest.mark.parametrize('wrong, says', [({'start': None}, 'where the route starts'), ({'segments': []}, 'minimum of one'), ({'segments': ['x']}, 'minimum'),
                                         ({'segments': list(range(1, 14))}, 'maximum of 12'), ({'segments': [999]}, 'no longer')])
def test_a_wrong_question_says_why(client, brouter, segs, wrong, says):
    r = client.post('/planner/segments/route', json={'start': {'lat': 53.3, 'lng': -1.8}, 'segments': [segs['First']], **BIKE, **wrong})
    assert r.status_code == 400 and says in r.get_json()['error']


def test_a_segment_with_no_line_is_named(client, brouter, segs):
    r = _ask(client, [segs['Lost']])
    assert r.status_code == 400 and 'Lost' in r.get_json()['error']


def test_a_missing_map_is_asked_for(client, brouter, segs):
    brouter.say = 'datafile W5_N50.rd5 not found'
    r = _ask(client, [segs['First'], segs['Second']], order='best')
    assert r.status_code == 409 and r.get_json()['needsMap'] == ['W5_N50']


# ---------- saving ----------

def test_a_saved_route_keeps_its_segments_and_tells_when_one_is_gone(client, app, brouter, segs):
    wps = _ask(client, [segs['First'], segs['Second']]).get_json()['waypoints']
    new = client.post('/planner/routes', json={'name': 'Two', 'waypoints': wps, **BIKE}).get_json()
    route = client.get(f"/planner/routes/{new['id']}").get_json()
    assert route['waypoints'] == wps and route['track'] and route['plan'] == BIKE
    with app.app_context():
        from database import get_db
        get_db().execute('DELETE FROM Segment WHERE id=?', [segs['Second']])
        get_db().commit()
    got = client.post('/planner/plan', json={'waypoints': wps, **BIKE}).get_json()
    assert not got['ok'] and 'no longer in Headwind' in next(x['error'] for x in got['legs'] if x['error'])


def test_without_brouter_the_segments_are_joined_by_straight_lines(client, segs, monkeypatch):
    monkeypatch.delenv('BROUTER_URL', raising=False)
    route_planner._legs.clear()
    ids = [segs[n] for n in ('Third', 'First', 'Second')]
    got = _ask(client, ids, order='best').get_json()
    assert got['segments'] == [segs[n] for n in ('First', 'Second', 'Third')]
    plan = client.post('/planner/plan', json={'waypoints': got['waypoints']}).get_json()
    assert plan['ok'] and len(plan['legs'][1]['points']) == 11 and plan['legs'][0]['straight']
    new = client.post('/planner/routes', json={'name': 'Straight', 'waypoints': got['waypoints']}).get_json()
    route = client.get(f"/planner/routes/{new['id']}").get_json()
    assert len(route['track']) > 30 and route['plan'] is None


def test_the_page_of_a_segment_opens_the_planner_with_it(client, segs):
    assert f'/planner/?segment={segs["Path"]}' in client.get(f"/segments/{segs['Path']}").data.decode()
    page = client.get(f"/planner/?segment={segs['Path']}").data.decode()
    assert '"by": "foot"' in page and 'id="segBox"' in page
