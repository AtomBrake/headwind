"""Heights of the ground for saved routes without them (services/route_heights.py): after an import of a GPX file, from the button on the page of
a route, and for the planner's straight lines. Throwaway DB, a pretend Open-Meteo, no terrain squares."""
import io
import json

import pytest

from database import get_db
from services import dem_tiles, elevation, jobs, planned_routes, privacy_zones, route_heights
from tests.test_planned_routes import app, client, trk     # noqa: F401  (fixtures)


def hill(lat):
    """The ground: 100 m, and 1 m up for each 0.0003° north of 52.4."""
    return 100 + (lat - 52.4) / 0.0003


@pytest.fixture
def meteo(monkeypatch, tmp_path):
    """Open-Meteo, pretended: the points that it was asked for."""
    asked = []

    class Reply:
        def __init__(self, heights): self.heights = heights
        def raise_for_status(self): pass
        def json(self): return {'elevation': self.heights}

    def get(url, params=None, **kw):
        points = list(zip(map(float, params['latitude'].split(',')), map(float, params['longitude'].split(','))))
        asked.extend(points)
        return Reply([hill(lat) for lat, _ in points])
    monkeypatch.setattr(elevation.requests, 'get', get)
    monkeypatch.setattr(dem_tiles, '_dir_override', str(tmp_path / 'dem'))
    return asked


def permit(app, on=1):
    with app.app_context():
        db = get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute('UPDATE Settings SET elevationCheckOptIn=?', [on])
        db.commit()


def add(client, data, name='a.gpx'):
    return client.post('/planner/routes/import', data={'files': [(io.BytesIO(data), name)]}, content_type='multipart/form-data').get_json()[0]


def route(client, rid):
    return client.get(f'/planner/routes/{rid}').get_json()


# ---------- after an import ----------

@pytest.mark.parametrize('kind', ['cycling', 'running', 'walking', None])
def test_a_file_without_heights_gets_a_climb_in_the_background(app, client, meteo, kind):
    permit(app)
    rid = add(client, trk(ele=False, kind=kind))['id']
    before = route(client, rid)
    assert before['gainM'] is None and before['heights']['state'] == 'waiting'
    jobs.run_queued(app)
    r = route(client, rid)
    assert r['heights'] is None and client.get(f'/planner/routes/{rid}/heights').get_json() == {'heights': None}
    assert r['gainM'] == pytest.approx(49, abs=1) and [p[:2] for p in r['track']] == [p[:2] for p in before['track']]
    assert r['track'][20][2] == pytest.approx(120, abs=0.2)
    assert 15 < len(meteo) < 25                             # a point each 90 m of 1.6 km, and not each point of the file


def test_a_file_with_heights_sends_nothing(app, client, meteo):
    permit(app)
    assert route(client, add(client, trk())['id'])['heights'] is None
    assert jobs.run_queued(app) == 0 and not meteo


def test_nothing_is_sent_without_permission_until_the_athlete_asks(app, client, meteo):
    permit(app, 0)
    rid = add(client, trk(ele=False))['id']
    assert jobs.run_queued(app) == 0 and not meteo
    h = route(client, rid)['heights']
    assert h['state'] == 'none' and 'Open-Meteo' in h['sends']
    r = client.post(f'/planner/routes/{rid}/heights')
    assert r.status_code == 202 and r.get_json()['heights']['state'] == 'waiting'
    client.post(f'/planner/routes/{rid}/heights')           # a second press while it waits
    assert jobs.run_queued(app) == 1
    assert route(client, rid)['gainM'] == pytest.approx(49, abs=1)


def test_squares_on_this_server_need_no_permission(app, client, meteo, monkeypatch):
    permit(app, 0)
    monkeypatch.setattr(dem_tiles, 'missing', lambda keys: set())
    monkeypatch.setattr(dem_tiles, 'heights', lambda points, fetch=False: [hill(p[0]) for p in points])
    rid = add(client, trk(ele=False))['id']
    jobs.run_queued(app)
    assert route(client, rid)['gainM'] == pytest.approx(49, abs=1) and not meteo


def test_open_meteo_gets_no_point_in_a_privacy_zone(app, client, meteo):
    permit(app)
    with app.app_context():
        db = get_db()
        privacy_zones.add(db, 1, 'Home', 52.4, -1.7, radius=400)
        db.commit()
        hider = privacy_zones.hider(db, 1)
    rid = add(client, trk(ele=False))['id']
    jobs.run_queued(app)
    assert meteo and not any(hider.inside(*p) for p in meteo)
    assert all(p[2] is not None for p in route(client, rid)['track'])


def test_a_route_on_the_water_has_no_climb_to_find(app, client, meteo):
    permit(app)
    assert route(client, add(client, trk(ele=False, kind='kayaking'))['id'])['heights'] is None
    assert jobs.run_queued(app) == 0


def test_a_lookup_that_fails_says_so_and_can_be_tried_again(app, client, meteo, monkeypatch):
    permit(app)
    works = elevation.requests.get

    def down(*a, **kw):
        raise elevation.requests.ConnectionError('https://api.open-meteo.com/?latitude=52.4')
    monkeypatch.setattr(elevation.requests, 'get', down)
    rid = add(client, trk(ele=False))['id']
    jobs.run_queued(app)
    h = route(client, rid)['heights']
    assert h['state'] == 'failed' and h['error'] == route_heights.NO_METEO
    monkeypatch.setattr(elevation.requests, 'get', works)
    client.post(f'/planner/routes/{rid}/heights')
    jobs.run_queued(app)
    assert route(client, rid)['heights'] is None


@pytest.mark.parametrize('kind, says', [('full', 'Make at least'), ('down', 'Make sure that the server can connect to copernicus'),
                                        ('folder', 'could not save or read the terrain')])
def test_the_page_says_why_the_terrain_did_not_come(app, client, meteo, monkeypatch, tmp_path, kind, says):
    permit(app)
    with app.app_context():
        get_db().execute("UPDATE Settings SET terrainSource='glo30'")
        get_db().commit()
    dem_tiles._failed.clear()

    def down(*a, **kw):
        raise dem_tiles.requests.ConnectionError('https://secret.example/?key=1')
    monkeypatch.setattr(dem_tiles.requests, 'get', down)
    if kind == 'full':
        monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: dem_tiles.room_needed() + 10 * 2**20)
    if kind == 'folder':
        (tmp_path / 'dem').write_text('a file where the folder goes', encoding='utf-8')
    rid = add(client, trk(ele=False))['id']
    for _ in range(2):                                      # the second is refused for some minutes, and has the same cause
        client.post(f'/planner/routes/{rid}/heights')
        jobs.run_queued(app)
        h = route(client, rid)['heights']
        assert h['state'] == 'failed' and says in h['error'] and 'secret' not in h['error'] and str(tmp_path) not in h['error']
    if kind == 'full':
        assert h['error'].endswith('Make at least 40 MB more free')
    dem_tiles._failed.clear()


def test_the_same_file_again_is_the_route_that_has_heights_now(app, client, meteo):
    permit(app)
    sparse = trk(ele=False).replace(b'52.40030', b'52.40000')           # and with points added between its own
    first = add(client, trk(2, ele=False).replace(b'52.40030', b'52.41000'))
    dense = add(client, sparse)
    jobs.run_queued(app)
    assert len(route(client, first['id'])['track']) > 10                # 1.1 km between its two points
    for data, was in ((trk(2, ele=False).replace(b'52.40030', b'52.41000'), first), (sparse, dense)):
        again = add(client, data)
        assert again['status'] == 'exists' and again['id'] == was['id']


def test_another_athletes_route_is_not_looked_up(app, client, meteo):
    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Alex')")
        rid, _ = planned_routes.save(db, 2, 'Theirs', track=planned_routes.clean([[52.4, -1.7], [52.41, -1.7]]), source='gpx')
        db.commit()
    assert client.post(f'/planner/routes/{rid}/heights').status_code == 404 and jobs.run_queued(app) == 0


def test_the_planners_straight_lines_get_a_climb_when_they_are_saved(app, client, meteo, monkeypatch):
    monkeypatch.delenv('BROUTER_URL', raising=False)
    permit(app)
    rid = client.post('/planner/routes', json={'name': 'Over the hill', 'waypoints': [{'lat': 52.4, 'lng': -1.7}, {'lat': 52.41, 'lng': -1.7}]}).get_json()['id']
    jobs.run_queued(app)
    r = route(client, rid)
    assert r['gainM'] == pytest.approx(33, abs=1) and len(r['waypoints']) == 2 and len(r['track']) > 10


def test_a_route_changed_meanwhile_is_left_alone(app, client, meteo, monkeypatch):
    permit(app)
    rid = add(client, trk(ele=False))['id']
    with app.app_context():
        db = get_db()
        other = json.dumps([[52.4, -1.7, 5.0], [52.5, -1.7, 6.0]])

        def changed(points):
            db.execute('UPDATE PlannedRoute SET track=? WHERE id=?', [other, rid])
            db.commit()
            return [1.0] * len(points)
        monkeypatch.setattr(route_heights, '_ground', lambda *a: changed)
        route_heights._fill_route(db, rid, 1, False)
        assert db.execute('SELECT track FROM PlannedRoute WHERE id=?', [rid]).fetchone()[0] == other


@pytest.mark.parametrize('on', [0, 1])
def test_with_the_terrain_on_this_server_nothing_goes_to_open_meteo(app, client, meteo, monkeypatch, on):
    permit(app, on)
    with app.app_context():
        db = get_db()
        db.execute("UPDATE Settings SET terrainSource='glo30'")
        rid, _ = planned_routes.save(db, 1, 'Drawn', waypoints=[{'lat': 52.4, 'lng': -1.7}, {'lat': 52.41, 'lng': -1.7}])
        db.commit()
    downloaded = []

    def heights(points, fetch=False):                       # the square isn't here yet
        if not fetch:
            raise dem_tiles.TilesMissing({'N52_00_W002_00'})
        downloaded.append(len(points))
        return [hill(p[0]) for p in points]
    monkeypatch.setattr(dem_tiles, 'heights', heights)
    assert b'<ele>100.0</ele>' in client.get(f'/planner/routes/{rid}/export.gpx').data
    new = add(client, trk(ele=False))['id']
    assert 'Amazon' in route(client, new)['heights']['sends']
    if not on:
        client.post(f'/planner/routes/{new}/heights')
    jobs.run_queued(app)
    assert route(client, new)['gainM'] == pytest.approx(49, abs=1) and len(downloaded) == 2 and not meteo


# ---------- which points ----------

def test_a_gap_in_the_heights_meets_the_files_own_at_both_ends():
    track = [[52.4 + i * 0.0003, -1.7, None if 10 <= i < 20 else 130.0 + i] for i in range(30)]      # 30 m above the map's ground
    got = route_heights.fill(track, lambda points: [hill(p[0]) for p in points])
    assert [p[2] for p in got] == pytest.approx([130 + i for i in range(30)], abs=0.2)
    assert planned_routes.gain_m(got) == pytest.approx(29, abs=1)


def test_two_gaps_with_one_known_point_between_them():
    track = [[52.4 + i * 0.0003, -1.7, None if i in (1, 2, 4, 5) else 100.0 + i] for i in range(7)]
    got = route_heights.fill(track, lambda points: [hill(p[0]) for p in points])
    assert [p[:2] for p in got] == [p[:2] for p in track] and [p[2] for p in got] == pytest.approx([100 + i for i in range(7)], abs=0.2)


def test_a_file_with_0_for_all_its_heights_has_none():
    track = [[52.4 + i * 0.0003, -1.7, 0.0] for i in range(30)]
    got = route_heights.fill(track, lambda points: [hill(p[0]) for p in points])
    assert planned_routes.gain_m(got) == pytest.approx(29, abs=1)


def test_a_long_route_asks_for_a_limited_number_of_points():
    asked = []
    route_heights.fill([[52.0, -1.7, None], [60.0, -1.7, None]], lambda points: asked.extend(points) or [1.0] * len(points))
    assert len(asked) <= route_heights.MAX_SAMPLES + 2


def test_a_place_without_data_is_an_error():
    with pytest.raises(elevation.ElevationLookupError, match='no height data'):
        route_heights.fill([[52.0, -1.7, None], [52.01, -1.7, None]], lambda points: [None] * len(points))
