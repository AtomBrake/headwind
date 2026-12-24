"""A saved route's predicted moving time (services/route_time.py), from the athlete's recent activities of its sport with the route's own distance
and climb, or typical figures scaled by how quick they are, and where its page shows it (routes/saved_routes.activities, _route_activities.html). Full app, throwaway DB."""
from datetime import date, timedelta

import pytest

import app as app_module
import config
import database
from services import credentials, planned_routes, route_time

FLAT = 0.14             # seconds a metre on the flat: about 16 mph
CLIMB = 3.0             # seconds for each metre climbed: an hour for every 1,200 m


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def day(ago):
    return (date.today() - timedelta(days=ago)).isoformat()


def add(db, aid, dist, gain, ago, sport='Ride', secs=None, rider=1):
    secs = secs or round(dist * FLAT + gain * CLIMB)
    db.execute('INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, totalElevationGain, riderId) VALUES (?,?,?,?,?,?,?,?)',
               [aid, aid, sport, f'{day(ago)}T08:00:00', dist, secs, gain, rider])


def route(db, dist, gain, sport='Ride', name=None):
    """A route far from every activity, so none has followed it."""
    rid, _ = planned_routes.save(db, 1, name or f'{sport} {dist} {gain}', track=[[10.0, 10.0], [10.0 + dist / 111_000, 10.0]], source='gpx',
                                 sport=sport)
    db.execute('UPDATE PlannedRoute SET distance=?, elevationGain=? WHERE id=?', [dist, gain, rid])
    return rid


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Sam', 0)")
        for i, (dist, gain) in enumerate([(30000, 100), (50000, 900), (20000, 0), (80000, 1500), (40000, 400), (25000, 250), (60000, 300)]):
            add(db, f'r{i}', dist, gain, 5 + 7 * i)
        add(db, 'gale', 40000, 0, 3, secs=40000 * FLAT * 1.6)        # one slow day doesn't move the figures
        db.commit()
    return a


@pytest.fixture
def client(app):
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_a_hilly_route_takes_longer_than_a_flat_one_of_the_same_length(app):
    with app.app_context():
        db = database.get_db()
        flat = route_time.predict(db, route(db, 40000, 0))
        hilly = route_time.predict(db, route(db, 40000, 800))
    assert abs(flat['secs'] - 40000 * FLAT) <= 60
    assert abs(hilly['secs'] - (40000 * FLAT + 800 * CLIMB)) <= 60
    assert (flat['n'], flat['noun'], flat['since']) == (8, 'road rides', date.today() - timedelta(days=route_time.WINDOW_DAYS))
    assert abs(flat['flatMps'] - 1 / FLAT) < 0.01 and flat['climbM'] == 1200 and flat['style'] == 'speed'
    assert not flat['longer'] and not flat['guessed'] and flat['own'] == 0


def test_no_recent_activities_and_no_typical_figures_gives_no_prediction(app):
    with app.app_context():
        db = database.get_db()
        assert 'Kitesurf' not in route_time.TYPICAL                                       # the wind decides
        assert route_time.predict(db, route(db, 10000, 0, 'Kitesurf')) is None
        for i in range(5):
            add(db, f'old{i}', 10000, 0, route_time.WINDOW_DAYS + 10 + i, 'Kitesurf', secs=3000)  # kitesurfs, but long ago
            add(db, f'sam{i}', 10000, 0, 10 + i, 'Kitesurf', secs=3000, rider=2)                   # someone else's
        assert route_time.predict(db, route(db, 10000, 0, 'Kitesurf', 'again')) is None
        assert route_time.predict(db, route(db, 10000, 50, None)) is None                # no sport: nothing to go on
        assert route_time.predict(db, route(db, 10000, 50, 'VirtualRide')) is None


def test_a_sport_never_done_gets_the_typical_time_and_three_of_its_own_replace_it(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 10000, 600, 'Walk')                                             # Naismith: 2 hours for 10 km, 1 for 600 m up
        got = route_time.predict(db, rid)
        assert (got['secs'], got['source'], got['rule'], got['fitBasis'], got['factor']) == (10800, 'typical', "Naismith's rule", None, 1.0)
        assert (got['n'], got['noun'], got['typicalNoun'], got['climbM']) == (0, 'walks and hikes', 'walks', 600)   # rides say nothing of walks
        for i in range(route_time.MIN_ACTS):
            add(db, f'walk{i}', 5000 + 1000 * i, 100 * i, 3 + i, 'Walk', secs=(5000 + 1000 * i) * 0.9 + 100 * i * 5)
        got = route_time.predict(db, rid)
        assert (got['source'], got['n']) == ('own', route_time.MIN_ACTS) and 'factor' not in got
        assert got['secs'] == round((10000 * 0.9 + 600 * 5) / 60) * 60


def test_the_same_sport_a_while_ago_says_how_quick_the_athlete_is(app):
    with app.app_context():
        db = database.get_db()
        flat, _ = route_time.typical('Run')                                              # 9.5 km/h
        for i in range(4):
            add(db, f'old-run{i}', 10000, 0, route_time.WINDOW_DAYS + 20 + 30 * i, 'Run', secs=10000 * flat / 1.25)    # a quarter quicker
        add(db, 'older-run', 10000, 0, route_time.FITNESS_DAYS + 5, 'Run', secs=10000 * flat * 3)                     # over a year ago
        got = route_time.predict(db, route(db, 8000, 0, 'Run'))
    assert (got['source'], got['fitBasis'], got['fitN'], got['fitNoun']) == ('typical', 'same', 4, 'runs')
    assert abs(got['factor'] - 1.25) < 1e-9 and abs(got['flatMps'] - 1.25 / flat) < 1e-9
    assert got['secs'] == round(8000 * flat / 1.25 / 60) * 60


def test_rides_say_half_of_how_quick_a_runner_is_but_nothing_of_a_walker(app):
    with app.app_context():
        db = database.get_db()
        run = route_time.predict(db, route(db, 10000, 100, 'Run'))
        walk = route_time.predict(db, route(db, 11000, 100, 'Walk'))                    # another line: the same one is the same route
    rflat, rclimb = route_time.typical('Ride')
    rides = sorted((d * rflat + g * rclimb) / (d * FLAT + g * CLIMB) for d, g in
                   [(30000, 100), (50000, 900), (20000, 0), (80000, 1500), (40000, 400), (25000, 250), (60000, 300)])
    gale = 40000 * rflat / (40000 * FLAT * 1.6)
    cross = sorted(rides + [gale])[3:5]                                                  # the median of the 8
    assert (run['fitBasis'], run['fitNoun'], run['fitN']) == ('cross', 'rides', 8)
    assert abs(run['crossFactor'] - sum(cross) / 2) < 1e-9 and abs(run['factor'] - (sum(cross) / 2) ** route_time.CROSS_WEIGHT) < 1e-9
    flat, climb = route_time.typical('Run')
    assert run['secs'] == round((10000 * flat + 100 * climb) / run['factor'] / 60) * 60
    assert (walk['fitBasis'], walk['factor']) == (None, 1.0)


def test_how_quick_is_kept_within_bounds(app):
    with app.app_context():
        db = database.get_db()
        flat, _ = route_time.typical('Run')
        for i in range(3):
            add(db, f'gps-glitch{i}', 10000, 0, route_time.WINDOW_DAYS + 5 + i, 'Run', secs=10000 * flat / 10)
        got = route_time.predict(db, route(db, 10000, 0, 'Run'))
    assert got['factor'] == route_time.FACTOR_RANGE[1]


def test_a_typical_time_with_no_climb_figure_is_taken_as_flat(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 10000, 0, 'Hike')
        db.execute('UPDATE PlannedRoute SET elevationGain=NULL WHERE id=?', [rid])
        got = route_time.predict(db, rid)
    assert (got['guessed'], got['secs'], got['longer']) == ('flat', 7200, False)


def test_indoor_rides_dont_count(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 40000, 400)
        before = route_time.predict(db, rid)
        for i in range(20):
            add(db, f'zwift{i}', 30000, 600, 2 + i, 'VirtualRide', secs=30000 * FLAT * 0.5)
        assert route_time.predict(db, rid) == before
        db.execute("UPDATE Activity SET sportType='VirtualRide'")
        got = route_time.predict(db, rid)
    assert (got['source'], got['n'], got['fitBasis']) == ('typical', 0, None)                 # nothing outdoors: a typical rider's time


def test_its_own_sport_when_there_are_enough_else_the_group(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 30000, 600, 'MountainBikeRide')
        for i in range(route_time.MIN_SAME - 1):
            add(db, f'mtb{i}', 20000, 200 * i, 4 + i, 'MountainBikeRide', secs=20000 * 0.25 + 200 * i * CLIMB)
        got = route_time.predict(db, rid)
        assert (got['noun'], got['n']) == ('rides', 8 + route_time.MIN_SAME - 1)
        add(db, 'mtb-last', 20000, 500, 20, 'MountainBikeRide', secs=20000 * 0.25 + 500 * CLIMB)
        got = route_time.predict(db, rid)
        assert (got['noun'], got['n']) == ('mountain bike rides', route_time.MIN_SAME)
        assert abs(got['flatMps'] - 4) < 0.01                                          # 0.25 s a metre: a mountain bike's pace


def test_the_routes_own_recent_times_are_weighed_in(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 40000, 0)
        assert route_time.predict(db, rid)['secs'] == 5580                               # 40 km at 0.14 s a metre: 5,600 s, to the minute
        times = [{'part': False, 'movingTime': 6200, 'startDateLocal': day(10), 'sportType': 'Ride'},
                 {'part': False, 'movingTime': 6200, 'startDateLocal': day(20), 'sportType': 'Ride'},
                 {'part': True, 'movingTime': 99999, 'startDateLocal': day(5), 'sportType': 'Ride'},        # as part of a longer one
                 {'part': False, 'movingTime': 99999, 'startDateLocal': day(200), 'sportType': 'Ride'}]     # long ago
        got = route_time.predict(db, rid, followed=times)
    assert (got['own'], got['ownSecs']) == (2, 6200)
    assert got['secs'] == 6000                                                         # (5,600 + 2 × 6,200) / 3: each counts as much as the model


def test_a_route_with_no_climb_figure_or_longer_than_any_says_so(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 200000, 0)
        db.execute('UPDATE PlannedRoute SET elevationGain=NULL WHERE id=?', [rid])
        got = route_time.predict(db, rid)
    assert got['guessed'] and got['longer']
    assert got['secs'] > 200000 * FLAT                                                 # as hilly as the rides were


def test_the_route_page_shows_the_prediction_in_a_card_of_its_own(client, app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 40000, 800)
        none = route(db, 41000, 800, None, 'No sport')
        run = route(db, 10000, 0, 'Run')
        kite = route(db, 12000, 0, 'Kitesurf')
        walk = route(db, 15000, 600, 'Walk')
        db.commit()
    page = client.get(f'/routes/{rid}/activities').get_data(as_text=True)
    assert 'id="routeActivities"' in page and 'Predicted time' in page and '2h 13m' in page
    assert 'From your 8 road rides since' in page and 'on the flat' in page and 'one more hour for each' in page
    assert 'Done before' in page
    page = client.get(f'/routes/{none}/activities').get_data(as_text=True)
    assert 'Predicted time' not in page and "To see a predicted time, select the sport of the route." in page
    page = client.get(f'/routes/{run}/activities').get_data(as_text=True)
    assert 'Predicted time' in page and 'None of your runs from the last 90 days. The time is' in page and 'from typical figures for runs' in page
    assert 'adjusted for your fitness: your 8 rides since' in page and 'thus Headwind uses half of that for runs' in page
    page = client.get(f'/routes/{kite}/activities').get_data(as_text=True)
    assert 'Predicted time' not in page and 'A predicted time needs a minimum of 3 of your kitesurfs from the last 90 days.' in page
    page = client.get(f'/routes/{walk}/activities').get_data(as_text=True)
    assert 'from typical figures for walks (Naismith&#39;s rule):' in page and '4h 00m' in page
