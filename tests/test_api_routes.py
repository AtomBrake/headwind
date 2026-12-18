"""The routes the iPhone and Watch apps follow (GET /api/v1/routes, /api/v1/routes/<id>): only the rider's own, a thumbnail's outline each,
filtered to the sport being recorded, and one route's line as a live link keeps it, with the athlete's pace and the predicted time."""
import math

import database
from services import features, live_share, planned_routes
from tests.test_ios_api import phone  # noqa: F401  (a fixture)

HOME = (51.5, -0.1)


def _route(phone, points, sport=None, rider=1, name='Route'):
    with phone.app_.app_context():
        db = database.get_db()
        rid, _ = planned_routes.save(db, rider, name, track=planned_routes.clean(points), source='gpx', sport=sport)
        db.commit()
    return rid


def _line(km=5, ele=None):
    """A straight route north from HOME, a point every 100 m, its heights from ele(i) if given."""
    n = km * 10
    return [[HOME[0] + i * 0.0009, HOME[1], ele(i) if ele else None] for i in range(n + 1)]


def _list(phone, **query):
    r = phone.get('/api/v1/routes', query_string=query, headers=phone.H)
    assert r.status_code == 200
    return r.get_json()['routes']


def test_the_list_has_the_riders_own_routes_newest_first_with_an_outline(phone):
    first = _route(phone, _line(), sport='Ride', name='Hill loop')
    second = _route(phone, _line(8), sport='Run', name='River run')
    _route(phone, _line(3), sport='Ride', rider=2, name='Not mine')
    got = _list(phone)
    assert [r['id'] for r in got] == [second, first]
    run = got[0]
    assert run['name'] == 'River run' and run['sport'] == 'Run' and abs(run['distance_m'] - 8000) < 50
    assert run['outline'][0] == [round(HOME[0], 5), round(HOME[1], 5)] and len(run['outline']) >= 2


def test_a_wiggly_route_has_a_thumbnails_outline(phone):
    wiggle = [[HOME[0] + i * 0.0005, HOME[1] + (0.002 if i % 2 else 0), None] for i in range(2000)]
    _route(phone, wiggle, sport='Ride')
    assert 2 <= len(_list(phone)[0]['outline']) <= 64


def test_the_list_keeps_the_routes_for_the_sport_being_recorded(phone):
    kinds = ('Ride', 'MountainBikeRide', 'EBikeRide', 'Run', 'TrailRun', 'Hike', 'Swim', 'Kayak', None)
    ids = {s: _route(phone, _line(i + 1), sport=s, name=s or 'none') for i, s in enumerate(kinds)}     # each its own line: one the same is kept once
    names = lambda **q: {r['name'] for r in _list(phone, **q)}                      # noqa: E731
    assert names(sport='Ride') == {'Ride', 'MountainBikeRide', 'EBikeRide', 'none'}
    assert names(sport='EBikeRide') == {'Ride', 'MountainBikeRide', 'EBikeRide', 'none'}
    assert names(sport='Walk') == {'Run', 'TrailRun', 'Hike', 'none'}
    assert names(sport='OpenWaterSwim') == {'Swim', 'none'}
    assert names(sport='VirtualRide') == set()
    assert len(names()) == len(ids)


def test_one_route_is_the_line_a_live_link_keeps_with_pace_and_a_time(phone):
    rid = _route(phone, _line(10, ele=lambda i: 100 + (i if i <= 50 else 50)), sport='Ride', name='Up and along')
    r = phone.get(f'/api/v1/routes/{rid}', headers=phone.H)
    assert r.status_code == 200
    got = r.get_json()
    with phone.app_.app_context():
        line, _ = live_share.route_line(database.get_db(), 1, rid)
    assert got['line'] == line and got['name'] == 'Up and along' and got['sport'] == 'Ride'
    assert got['line'][0][2] == 0 and abs(got['line'][-1][2] - 10_000) < 50
    assert 40 <= got['line'][-1][3] <= 52                                          # metres climbed, as the live link counts them
    flat, climb = got['pace']['flat_s_per_m'], got['pace']['climb_s_per_m']
    assert math.isclose(flat, 3.6 / 23, rel_tol=0.01) and climb > 0                 # no rides yet: route_time's typical figures
    assert got['predicted_s'] and got['predicted_s'] % 60 == 0


def test_another_sport_gets_its_own_pace_and_a_time_from_it(phone):
    rid = _route(phone, _line(5))                                                  # no sport, no heights
    got = phone.get(f'/api/v1/routes/{rid}?sport=Walk', headers=phone.H).get_json()
    assert math.isclose(got['pace']['flat_s_per_m'], 3.6 / 5, rel_tol=0.01)          # Naismith's 5 km/h
    assert len(got['line'][0]) == 3                                                # no heights, no climb on the line
    assert abs(got['predicted_s'] - 3600) <= 60
    assert phone.get(f'/api/v1/routes/{rid}', headers=phone.H).get_json()['pace'] is None     # no sport given or kept: nothing to go on


def test_a_long_track_comes_simplified(phone):
    wiggly = [[HOME[0] + i * 0.0002, HOME[1] + (0.0004 if i % 2 else 0), 100 + i % 7] for i in range(12_000)]
    rid = _route(phone, wiggly, sport='Ride')
    got = phone.get(f'/api/v1/routes/{rid}', headers=phone.H).get_json()
    assert 2 <= len(got['line']) <= live_share.MAX_ROUTE_POINTS


def test_another_riders_route_or_none_at_all_is_a_404(phone):
    theirs = _route(phone, _line(), rider=2)
    assert phone.get(f'/api/v1/routes/{theirs}', headers=phone.H).status_code == 404
    assert phone.get('/api/v1/routes/9999', headers=phone.H).status_code == 404
    assert phone.get('/api/v1/routes').status_code == 401


def test_with_routes_off_both_say_so(phone):
    rid = _route(phone, _line())
    with phone.app_.app_context():
        db = database.get_db()
        features.save(db, 1, {'routes'})
        db.commit()
    for url in ('/api/v1/routes', f'/api/v1/routes/{rid}'):
        r = phone.get(url, headers=phone.H)
        assert r.status_code == 403 and r.get_json()['feature_off'] == 'routes'
