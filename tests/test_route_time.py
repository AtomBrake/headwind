"""A saved route's predicted moving time (services/route_time.py), from the athlete's recent activities of its sport with the route's own distance
and climb, and where its page shows it (routes/saved_routes.activities, _route_activities.html). Full app, throwaway DB."""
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


def test_no_recent_activities_of_the_kind_gives_no_prediction(app):
    with app.app_context():
        db = database.get_db()
        assert route_time.predict(db, route(db, 10000, 50, 'Run')) is None              # rides only
        for i in range(5):
            add(db, f'old{i}', 10000, 50, route_time.WINDOW_DAYS + 10 + i, 'Run', secs=3000)     # runs, but long ago
            add(db, f'sam{i}', 10000, 50, 10 + i, 'Run', secs=3000, rider=2)                     # someone else's
        assert route_time.predict(db, route(db, 10000, 50, 'Run', 'again')) is None
        assert route_time.predict(db, route(db, 10000, 50, None)) is None                # no sport: nothing to go on
        assert route_time.predict(db, route(db, 10000, 50, 'VirtualRide')) is None


def test_indoor_rides_dont_count(app):
    with app.app_context():
        db = database.get_db()
        rid = route(db, 40000, 400)
        before = route_time.predict(db, rid)
        for i in range(20):
            add(db, f'zwift{i}', 30000, 600, 2 + i, 'VirtualRide', secs=30000 * FLAT * 0.5)
        assert route_time.predict(db, rid) == before
        db.execute("UPDATE Activity SET sportType='VirtualRide'")
        assert route_time.predict(db, rid) is None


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
        db.commit()
    page = client.get(f'/routes/{rid}/activities').get_data(as_text=True)
    assert 'id="routeActivities"' in page and 'Predicted time' in page and '2h 13m' in page
    assert 'From your 8 road rides since' in page and 'on the flat' in page and 'an hour more for every' in page
    assert 'Done before' in page
    page = client.get(f'/routes/{none}/activities').get_data(as_text=True)
    assert 'Predicted time' not in page and "Choose the route's sport for a predicted time." in page
    page = client.get(f'/routes/{run}/activities').get_data(as_text=True)
    assert 'Predicted time' not in page and 'A predicted time needs at least 3 of your runs from the last 90 days.' in page
