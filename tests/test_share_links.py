"""Share links (services/share_links.py, routes/share_links.py): a route's or an activity's line, distance, climb, heights and GPX for anyone with
the link, with the sharer's privacy zones cut out of all of it and nothing else about the activity in the page, its data or the file; an
unknown, switched-off or expired link all look the same; only the owner's own tracks can be shared."""
import json
import re
import time

import gpxpy
import pytest

import database
from services import planned_routes, privacy_zones, share_links, vault
from services import streams as _streams
from tests.test_live_share import _make_app
from tests.test_privacy_zones import Fixed, metres

HOME = (51.5, -0.1)
SECRETS = ('Sunrise lap with Priya', 'Alexandra', 'Tempelhof', '2026-07-01', '05:43', '1 Jul 2026', 'Ankle felt sore', 'heartrate', '171', '9183',
           'EBikeRide', 'hidden-photo')


def client_for(app):
    from services import credentials
    c = app.test_client()
    with app.app_context():
        av = credentials.auth_version()
    with c.session_transaction() as s:
        s['logged_in'], s['av'] = True, av
    return c


def ridge(n=60, lat0=HOME[0], lng=HOME[1]):
    """A track heading north from HOME, a point every 22 m or so, climbing 1 m each, with a wiggle so thinning keeps some points."""
    return [[round(lat0 + i * 0.0002, 6), round(lng + (0 if i % 10 < 5 else 0.0001), 6), 50.0 + i] for i in range(n)]


@pytest.fixture
def app(tmp_path, monkeypatch):
    from routes import share_links as pages
    monkeypatch.setattr(pages, '_limiter', type(pages._limiter)(limit=1000, window=60))
    app = _make_app(tmp_path, monkeypatch)
    with app.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alexandra Tempelhof', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam Smith', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://s.example', 'x', 2)")
        track = ridge(300)
        for rid, rider, sport in (('a1', 1, 'EBikeRide'), ('friends', 2, 'Ride'), ('zwift', 1, 'VirtualRide')):
            d.execute('''INSERT INTO Activity (id, name, riderId, sportType, type, startDate, startDateLocal, distance, movingTime, elapsedTime,
                         totalElevationGain, averageHeartrate, maxHeartrate, notes, description)
                         VALUES (?, 'Sunrise lap with Priya', ?, ?, 'Ride', '2026-07-01T04:43:00Z', '2026-07-01T05:43:00', 6700, 9183, 9183, 299, 171, 171,
                                 'Ankle felt sore', 'hidden-photo')''', [rid, rider, sport])
            _streams.save(d, rid, {'latlng': {'data': [p[:2] for p in track]}, 'altitude': {'data': [p[2] for p in track]},
                                   'time': {'data': [i * 31 for i in range(300)]}, 'heartrate': {'data': [171] * 300}})
        d.execute("INSERT INTO Activity (id, name, riderId, sportType, type, startDateLocal) VALUES ('indoor', 'Gym', 1, 'Workout', 'Workout', '2026-07-02')")
        route, _ = planned_routes.save(d, 1, 'Ridge & back', track=track, source='gpx', sport='Ride')
        d.commit()
        app.route = route
    app.web = client_for(app)
    return app


def zone(app, radius=400, lat=HOME[0], lng=HOME[1], shift=0.2):
    with app.app_context():
        return privacy_zones.add(database.get_db(), 1, 'Home', lat, lng, radius, rng=Fixed(180, shift))


def make(app, kind='activity', target='a1', **body):
    r = app.web.post(f'/shares/{kind}/{target}', json={'name': '', 'days': None, **body})
    assert r.status_code == 200, r.get_json()
    link = r.get_json()['link']
    assert link['url'].startswith('https://h.example/share/hws_')
    return link, link['url'][len('https://h.example'):]


def pieces_of(page):
    return json.loads(re.search(r'id="shareData">(.*?)</script>', page.get_data(as_text=True)).group(1))['pieces']


def points(got):
    return [(p.latitude, p.longitude) for t in gpxpy.parse(got.get_data(as_text=True)).tracks for s in t.segments for p in s.points]


# ── What a link shows ──

def test_anyone_can_open_a_route_with_its_map_figures_profile_and_gpx(app):
    _, path = make(app, 'route', app.route, name='Ridge & back')
    anyone = app.test_client()
    page = anyone.get(path)
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and 'Ridge &amp; back' in html and '299' in html and 'Set-Cookie' not in page.headers
    assert page.headers['Cache-Control'] == 'no-store' and 'noindex' in page.headers['X-Robots-Tag']
    [piece] = pieces_of(page)
    assert piece[0] == ridge(300)[0] and piece[-1] == ridge(300)[-1]
    file = anyone.get(path + '/route.gpx')
    assert file.status_code == 200 and 'Ridge_back.gpx' in file.headers['Content-Disposition']
    gpx = gpxpy.parse(file.get_data(as_text=True))
    assert gpx.tracks[0].name == 'Ridge & back' and [(p.latitude, p.longitude, p.elevation) for p in gpx.tracks[0].segments[0].points] == \
        [tuple(p) for p in piece]


def test_nothing_else_about_an_activity_is_in_the_page_its_data_or_the_gpx(app):
    zone(app, lat=52.4)                                                   # nowhere near: nothing cut
    _, path = make(app)
    anyone = app.test_client()
    page, file = anyone.get(path), anyone.get(path + '/route.gpx')
    for got in (page, file):
        everything = got.get_data(as_text=True) + str(got.headers)
        # random on each run, so either could hold a short secret such as '171' by chance
        for chance in (path.rsplit('/', 1)[1], got.headers['X-Request-Id']):
            everything = everything.replace(chance, '')
        for secret in SECRETS + ('a1"', '/activities/', '<time', '<extensions', '<type', '<desc'):
            assert secret not in everything, (got.request.path, secret)
    assert 'Shared route' in page.get_data(as_text=True)
    assert gpxpy.parse(file.get_data(as_text=True)).tracks[0].name == 'Shared route'
    assert set(json.loads(re.search(r'id="shareData">(.*?)</script>', page.get_data(as_text=True)).group(1))) == {'pieces'}


def test_the_owners_map_keys_are_not_in_the_page(app):
    with app.app_context():
        d = database.get_db()
        cols = {r[1] for r in d.execute('PRAGMA table_info(Settings)')}
        keys = [c for c in ('thunderforestKey', 'osMapsKey', 'thunderforestApiKey', 'osApiKey', 'osKey') if c in cols]
        assert keys
        for c in keys:
            d.execute(f'UPDATE Settings SET {c}=? WHERE id=1', [vault.seal('map-key-marker')])
        d.commit()
    _, path = make(app)
    html = app.test_client().get(path).get_data(as_text=True)
    assert 'map-key-marker' not in html and 'mapKeys' not in html


def test_the_recordings_spacing_which_gives_the_speed_is_thinned_away(app):
    with app.app_context():
        d = database.get_db()
        # one point a second on a straight road: slow, then fast
        ll = [[51.6 + i * 0.00002, -0.1] for i in range(200)] + [[51.604 + i * 0.0001, -0.1] for i in range(200)]
        _streams.save(d, 'a1', {'latlng': {'data': ll}, 'time': {'data': list(range(400))}})
        d.commit()
    _, path = make(app)
    assert len(pieces_of(app.test_client().get(path))[0]) == 2


# ── Privacy zones ──

@pytest.mark.parametrize('kind', ['route', 'activity'])
def test_privacy_zones_are_cut_from_the_page_and_the_gpx(app, kind):
    zone(app, 400)
    _, path = make(app, kind, app.route if kind == 'route' else 'a1')
    anyone = app.test_client()
    page, file = anyone.get(path), anyone.get(path + '/route.gpx')
    drawn = [p for piece in pieces_of(page) for p in piece]
    assert drawn and all(metres(p, HOME) >= 400 for p in drawn)
    assert points(file) == [(p[0], p[1]) for p in drawn]
    html = page.get_data(as_text=True)
    assert 'in a private place' in html and '51.5,' not in html and '51.5"' not in file.get_data(as_text=True)
    with app.app_context():                                               # the figures are of what's left, not the whole
        d = database.get_db()
        t = share_links.target(d, kind, app.route if kind == 'route' else 'a1')
        got = share_links.shown(d, t)
        assert got['distance'] < t['distance'] - 380 and got['climb'] < 299 - 15
        from services import units
        assert units.fmt_dist(t['distance']) not in html
        assert units.fmt_dist(got['distance']) in html


def test_a_zone_in_the_middle_leaves_two_pieces_not_joined_up(app):
    middle = ridge(300)[150]
    zone(app, 200, lat=middle[0], lng=middle[1])
    _, path = make(app)
    file = app.test_client().get(path + '/route.gpx')
    [track] = gpxpy.parse(file.get_data(as_text=True)).tracks
    assert len(track.segments) == 2 and metres(points(file)[0], HOME) < 1
    assert all(metres(p, middle) >= 200 for p in points(file))


def test_a_zone_added_later_is_cut_from_links_already_sent(app):
    _, path = make(app)
    anyone = app.test_client()
    assert metres(pieces_of(anyone.get(path))[0][0], HOME) < 1
    zone(app, 400)
    assert metres(pieces_of(anyone.get(path))[0][0], HOME) >= 400


def test_a_track_all_inside_a_zone_cannot_be_shared_and_ends_a_link_already_sent(app):
    with app.app_context():
        d = database.get_db()
        short, _ = planned_routes.save(d, 1, 'Round the block', track=ridge(10))
        d.commit()
    _, path = make(app, 'route', short)
    zone(app, 800)
    assert app.test_client().get(path).status_code == 404 and app.test_client().get(path + '/route.gpx').status_code == 404
    r = app.web.post(f'/shares/route/{short}', json={'name': 'x'})
    assert r.status_code == 400 and 'privacy zones' in r.get_json()['error']
    assert app.web.get(f'/shares/route/{short}').get_json()['hidden'] is True
    assert app.web.get(f'/shares/route/{short}/route.gpx').status_code == 404


def test_a_route_from_before_routes_had_athletes_gets_the_owners_zones(app):
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE PlannedRoute SET riderId=NULL')
        d.commit()
    zone(app, 400)
    _, path = make(app, 'route', app.route)
    assert all(metres(p, HOME) >= 400 for p in pieces_of(app.test_client().get(path))[0])


def test_the_file_for_the_phones_share_sheet_is_the_same_as_the_links(app):
    zone(app, 400)
    _, path = make(app, name='Ridge')
    file = app.web.get('/shares/activity/a1/route.gpx?name=Ridge')
    assert file.data == app.test_client().get(path + '/route.gpx').data


def test_waypoints_with_no_heights_can_be_shared_without_looking_any_up(app, monkeypatch):
    from services import elevation
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda *a, **k: pytest.fail('a visitor set off a lookup'))
    with app.app_context():
        d = database.get_db()
        rid, _ = planned_routes.save(d, 1, 'Drawn', waypoints=[{'lat': 51.6, 'lng': -0.1}, {'lat': 51.61, 'lng': -0.11}])
        d.commit()
    _, path = make(app, 'route', rid)
    html = app.test_client().get(path).get_data(as_text=True)
    assert 'Climb' not in html and len(points(app.test_client().get(path + '/route.gpx'))) == 2


# ── Ending ──

def test_unknown_switched_off_and_expired_links_look_the_same(app):
    link, off = make(app)
    _, old = make(app, days=1)
    anyone = app.test_client()
    assert anyone.get(off).status_code == anyone.get(old).status_code == 200
    assert app.web.post(f'/shares/{link["id"]}/off', json={}).get_json() == {'ok': True}
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE SharedLink SET expiresAt=? WHERE expiresAt IS NOT NULL', [time.time() - 1])
        d.commit()
    never = '/share/hws_' + 'x' * 32
    for tail in ('', '/route.gpx'):
        got = [anyone.get(p + tail) for p in (off, old, never, '/share/rubbish')]
        assert {r.status_code for r in got} == {404} and len({r.data for r in got}) == 1
        assert len({str(sorted((k, v) for k, v in r.headers.items() if k != 'X-Request-Id')) for r in got}) == 1
    assert b'This link has ended' in got[0].data


def test_a_link_works_right_up_to_its_expiry(app):
    with app.app_context():
        d = database.get_db()
        row, token = share_links.create(d, 'activity', 'a1', days=7, now=1000)
        assert row['expiresAt'] == 1000 + 7 * 86400
        assert share_links.view(d, token, now=row['expiresAt'] - 1) and not share_links.view(d, token, now=row['expiresAt'])
        forever, token = share_links.create(d, 'activity', 'a1', now=1000)
        assert forever['expiresAt'] is None and share_links.view(d, token, now=1e10)


@pytest.mark.parametrize('days', [0, -1, 5, '7', 1e9])
def test_an_expiry_not_offered_is_refused(app, days):
    r = app.web.post('/shares/activity/a1', json={'days': days})
    assert r.status_code == 400


def test_deleting_the_route_ends_its_links(app):
    _, path = make(app, 'route', app.route)
    assert app.web.delete(f'/planner/routes/{app.route}').status_code == 204
    assert app.test_client().get(path).status_code == 404
    assert 'Route, deleted' in app.web.get('/settings/sharing').get_data(as_text=True)


# ── Listing, and who can share what ──

def test_links_are_listed_on_their_own_page_and_in_settings_until_30_days_after_they_end(app):
    a, _ = make(app, name='For Jo')
    b, _ = make(app, 'route', app.route, name='For Kim', days=7)
    assert [x['name'] for x in app.web.get('/shares/activity/a1').get_json()['links']] == ['For Jo']
    html = app.web.get('/settings/sharing').get_data(as_text=True)
    assert a['url'] in html and b['url'] in html
    r = app.web.post(f'/shares/{a["id"]}/off')                            # the form in Settings
    assert r.status_code == 302 and r.headers['Location'].endswith('/settings/sharing#shared-links')
    html = app.web.get('/settings/sharing').get_data(as_text=True)
    assert a['url'] not in html and 'For Jo' in html and 'Switched off' in html
    assert app.web.get('/shares/activity/a1').get_json()['links'] == []
    with app.app_context():
        d = database.get_db()
        assert d.execute('SELECT sealedToken FROM SharedLink WHERE id=?', [a['id']]).fetchone()[0] is None
        assert [x['name'] for x in share_links.listing(d, now=time.time() + share_links.KEEP_ENDED_S + 60)] == ['For Kim']


def test_only_your_own_real_tracks_can_be_shared(app):
    for rid in ('friends', 'zwift', 'indoor', 'nope'):
        assert app.web.get(f'/shares/activity/{rid}').status_code == 404, rid
        assert app.web.post(f'/shares/activity/{rid}', json={}).status_code == 404, rid
        assert app.web.get(f'/shares/activity/{rid}/route.gpx').status_code == 404, rid
    assert app.web.get('/shares/segment/1').status_code == 404
    for rid, there in (('a1', True), ('friends', False), ('zwift', False), ('indoor', False)):
        assert ('openShare()' in app.web.get(f'/activities/{rid}').get_data(as_text=True)) is there, rid
    assert 'openShare()' in app.web.get(f'/routes/{app.route}').get_data(as_text=True)


def test_making_listing_and_switching_off_need_a_login(app):
    link, path = make(app)
    anyone = app.test_client()
    for r in (anyone.get('/shares/activity/a1'), anyone.post('/shares/activity/a1', json={}), anyone.post(f'/shares/{link["id"]}/off', json={}),
              anyone.get('/shares/activity/a1/route.gpx')):
        assert r.status_code == 302 and r.headers['Location'].endswith('/login')
    assert anyone.get(path).status_code == 200


def test_without_an_outside_address_there_is_a_reason_and_still_the_file(tmp_path, app, monkeypatch):
    from services import external_url
    monkeypatch.setattr(external_url, 'get', lambda: 'http://h.example')
    got = app.web.get('/shares/activity/a1').get_json()
    assert 'sends the route without encryption' in got['why']
    assert app.web.post('/shares/activity/a1', json={}).status_code == 409
    assert app.web.get('/shares/activity/a1/route.gpx').status_code == 200


def test_opening_links_too_fast_is_slowed_down(app, monkeypatch):
    from routes import share_links as pages
    monkeypatch.setattr(pages, '_limiter', type(pages._limiter)(limit=2, window=60))
    codes = [app.test_client().get('/share/hws_guess').status_code for _ in range(3)]
    assert codes == [404, 404, 429]
