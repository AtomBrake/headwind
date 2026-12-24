"""Share links for the phone apps (/api/v1/shares, api 20): the same links, names, expiries, privacy zones and file as the web's Share dialog
(routes/share_links.py, tests/test_share_links.py), from a device token, and only ever made by a POST."""
import time

import pytest

import database
from services import device_auth, external_url, planned_routes, share_links
from tests.test_share_links import HOME, app, metres, pieces_of, points, ridge, zone  # noqa: F401  (app: a fixture)


@pytest.fixture
def phone(app):  # noqa: F811
    with app.app_context():
        token, _ = device_auth.create('iPhone')
    c = app.test_client()

    def ask(path, method='GET', **kw):
        return c.open(f'/api/v1/{path}', method=method, headers={'Authorization': f'Bearer {token}'}, **kw)
    return ask


def _rows(app):  # noqa: F811
    with app.app_context():
        return database.get_db().execute('SELECT COUNT(*) FROM SharedLink').fetchone()[0]


def _of(app, kind):  # noqa: F811
    return f'shares/{kind}/{app.route if kind == "route" else "a1"}'


@pytest.mark.parametrize('kind', ['route', 'activity'])
def test_a_link_made_listed_and_switched_off(app, phone, kind):  # noqa: F811
    assert phone('ping').get_json()['api'] >= 20
    path = _of(app, kind)
    got = phone(path).get_json()
    assert got == {'links': [], 'name': 'Ridge & back' if kind == 'route' else '', 'days': [1, 7, 30, 90], 'cut': False, 'hidden': False,
                   'why': None, 'settings_url': None, 'zones_url': '/settings/sharing#privacy'}
    phone(f'{path}/route.gpx')
    assert _rows(app) == 0                                                # looking, and the file, make none

    r = phone(path, 'POST', json={'name': '  For   Jo ', 'days': 7})
    link = r.get_json()['link']
    assert r.status_code == 201 and link['name'] == 'For Jo' and link['expires'] > link['created']
    assert link['url'].startswith('https://h.example/share/hws_')
    there = link['url'][len('https://h.example'):]
    assert app.test_client().get(there).status_code == 200
    assert phone(path).get_json()['links'] == [link] == r.get_json()['links']
    assert [x['url'] for x in app.web.get(f'/{path}').get_json()['links']] == [link['url']]          # and on the web

    assert phone(f'shares/{link["id"]}', 'DELETE').get_json() == {'ok': True}
    assert app.test_client().get(there).status_code == 404 and phone(path).get_json()['links'] == []
    assert phone('shares/999', 'DELETE').status_code == 404


def test_a_link_made_on_the_web_can_be_switched_off_from_the_phone(app, phone):  # noqa: F811
    made = app.web.post('/shares/activity/a1', json={'name': 'Web', 'days': None}).get_json()['link']
    [seen] = phone('shares/activity/a1').get_json()['links']
    assert (seen['id'], seen['url'], seen['expires']) == (made['id'], made['url'], None)
    assert phone(f'shares/{seen["id"]}', 'DELETE').status_code == 200
    assert app.web.get('/shares/activity/a1').get_json()['links'] == []


def test_an_expired_link_is_not_listed(app, phone):  # noqa: F811
    with app.app_context():
        share_links.create(database.get_db(), 'activity', 'a1', days=1, now=time.time() - 2 * 86400)
    assert phone('shares/activity/a1').get_json()['links'] == []


@pytest.mark.parametrize('kind', ['route', 'activity'])
def test_privacy_zones_are_cut_as_on_the_web(app, phone, kind):  # noqa: F811
    zone(app, 400)
    path = _of(app, kind)
    assert phone(path).get_json()['cut'] is True
    link = phone(path, 'POST', json={'name': 'Ridge'}).get_json()['link']
    page = app.test_client().get(link['url'][len('https://h.example'):])
    assert all(metres(p, HOME) >= 400 for piece in pieces_of(page) for p in piece)
    file = phone(f'{path}/route.gpx?name=Ridge')
    assert file.mimetype == 'application/gpx+xml' and file.headers['Cache-Control'] == 'no-store'
    assert file.data == app.web.get(f'/{path}/route.gpx?name=Ridge').data and all(metres(p, HOME) >= 400 for p in points(file))


def test_all_of_it_inside_a_zone_leaves_nothing_to_share(app, phone):  # noqa: F811
    with app.app_context():
        d = database.get_db()
        short, _ = planned_routes.save(d, 1, 'Round the block', track=ridge(10))
        d.commit()
    zone(app, 800)
    assert phone(f'shares/route/{short}').get_json()['hidden'] is True
    r = phone(f'shares/route/{short}', 'POST', json={})
    assert r.status_code == 400 and 'privacy zones' in r.get_json()['error'] and _rows(app) == 0
    assert phone(f'shares/route/{short}/route.gpx').status_code == 404


def test_without_an_outside_address_it_says_what_is_needed_and_the_file_still_goes(app, phone, monkeypatch):  # noqa: F811
    monkeypatch.setattr(external_url, 'get', lambda: '')
    got = phone('shares/activity/a1').get_json()
    assert 'no outside address' in got['why'] and got['settings_url'] == '/settings/address#address'
    r = phone('shares/activity/a1', 'POST', json={})
    assert r.status_code == 409 and r.get_json() == {'error': got['why'], 'settings_url': got['settings_url']} and _rows(app) == 0
    assert phone('shares/activity/a1/route.gpx').status_code == 200


def test_only_your_own_real_tracks(app, phone):  # noqa: F811
    assert phone('activities/a1').get_json()['can_share'] is True
    for rid in ('friends', 'zwift', 'indoor'):
        assert phone(f'activities/{rid}').get_json()['can_share'] is False, rid
    for path in ('activity/friends', 'activity/zwift', 'activity/indoor', 'activity/nope', 'route/999'):
        for r in (phone(f'shares/{path}'), phone(f'shares/{path}', 'POST', json={}), phone(f'shares/{path}/route.gpx')):
            assert r.status_code == 404 and r.get_json()['error'], path
    assert _rows(app) == 0


@pytest.mark.parametrize('days', [0, 5, '7', [1]])
def test_an_expiry_not_offered_is_refused(app, phone, days):  # noqa: F811
    r = phone('shares/activity/a1', 'POST', json={'days': days})
    assert r.status_code == 400 and r.get_json()['error'] and _rows(app) == 0


def test_needs_a_token(app):  # noqa: F811
    c = app.test_client()
    for method, path in (('GET', 'activity/a1'), ('POST', 'activity/a1'), ('GET', 'activity/a1/route.gpx'), ('DELETE', '1')):
        assert c.open(f'/api/v1/shares/{path}', method=method).status_code == 401
    assert _rows(app) == 0
