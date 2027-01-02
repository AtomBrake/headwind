"""One feed token per friend: each is revoked on its own and shares only what it was given (rides, segments, foods, a date
window). The old shared token carries over as one token that shares everything. Throwaway DB."""
import json

import pytest
from flask import Flask

import database
from services import feed_tokens
from services import streams as _streams
from tests.friend_code import spend


def _app(tmp_path, legacy=None):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    app.secret_key = 'test'
    app.teardown_appcontext(database.close_db)
    from routes.friends import bp
    app.register_blueprint(bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rob', 1)")
        for aid, day in (('r_sep', '2026-09-15'), ('r_oct1', '2026-10-01'), ('r_oct9', '2026-10-09')):
            d.execute("INSERT INTO Activity (id, name, riderId, startDateLocal) VALUES (?, 'ride', 1, ?)", [aid, day + 'T08:00:00'])
            _streams.save(d, aid, '{}')
        d.execute("INSERT INTO Segment (name, startLat, startLng, endLat, endLng) VALUES ('Hill', 51.0, -1.0, 51.01, -1.01)")
        d.execute("INSERT INTO CustomFood (riderId, name, calories) VALUES (1, 'Flapjack', 400)")
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        if legacy:
            d.execute('ALTER TABLE Settings ADD COLUMN feedToken TEXT')     # as an install from before per-friend tokens has it
            d.execute("UPDATE Settings SET feedToken=? WHERE id=1", [legacy])
        d.commit()
        if legacy:
            database.migrate_db()           # the upgrade: the shared token becomes a FeedToken row
    return app


@pytest.fixture
def app(tmp_path):
    return _app(tmp_path)


def _make(app, name='Sam', **scope):
    form = {'shareActivities': '1', 'shareSegments': '1', 'shareFoods': '1'}
    form.update({k: v for k, v in scope.items() if v is not None})
    for k in [k for k, v in scope.items() if v is None]:
        form.pop(k, None)
    resp = app.test_client().post('/friends/tokens', data={'name': name, **form})
    assert resp.status_code == 200
    return spend(app.test_client(), resp.get_json())


def _lines(resp, kind):
    return [o for o in map(json.loads, resp.get_data(as_text=True).splitlines()) if o['type'] == kind]


def _get(app, path, token):
    return app.test_client().get(path, headers={'X-Feed-Token': token})


def test_new_token_works_and_only_its_hash_is_stored(app):
    made = _make(app)
    assert made['token'].startswith('hwf_')
    assert [o['id'] for o in _lines(_get(app, '/api/feed', made['token']), 'ride')] == ['r_oct9', 'r_oct1', 'r_sep']
    with app.app_context():
        row = database.query_db('SELECT * FROM FeedToken WHERE id=?', [made['id']], one=True)
        assert made['token'] not in dict(row).values()
        assert row['lastUsedAt']


def test_revoking_one_friend_leaves_the_other(app):
    sam, alex = _make(app, 'Sam'), _make(app, 'Alex')
    app.test_client().post(f"/friends/tokens/{sam['id']}/revoke")
    for path in ('/api/feed', '/api/riders', '/api/foods-feed'):
        assert _get(app, path, sam['token']).status_code == 403
        assert _get(app, path, alex['token']).status_code == 200


def test_date_window_is_inclusive(app):
    t = _make(app, sinceDate='2026-10-01', untilDate='2026-10-08')['token']
    assert [o['id'] for o in _lines(_get(app, '/api/feed', t), 'ride')] == ['r_oct1']
    # combined with the friend's own incremental ?since=
    assert _lines(_get(app, '/api/feed?since=2026-10-02', t), 'ride') == []


def test_reversed_dates_are_swapped(app):
    t = _make(app, sinceDate='2026-10-08', untilDate='2026-10-01')['token']
    assert [o['id'] for o in _lines(_get(app, '/api/feed', t), 'ride')] == ['r_oct1']


def test_segments_only(app):
    t = _make(app, shareActivities=None, shareFoods=None)['token']
    resp = _get(app, '/api/feed', t)
    assert _lines(resp, 'meta') and _lines(resp, 'segment') and not _lines(resp, 'ride')
    assert _get(app, '/api/riders', t).get_json() == []


def test_rides_without_segments(app):
    t = _make(app, shareSegments=None)['token']
    resp = _get(app, '/api/feed', t)
    assert not _lines(resp, 'segment') and len(_lines(resp, 'ride')) == 3


def test_foods_off_sends_a_complete_empty_feed(app):
    # complete, so the friend's instance replaces (clears) its copy of our foods instead of keeping a stale one
    t = _make(app, shareFoods=None)['token']
    resp = _get(app, '/api/foods-feed', t)
    assert resp.status_code == 200
    assert _lines(resp, 'food') == [] and _lines(resp, 'end') == [{'type': 'end', 'count': 0}]
    assert _get(app, '/api/food-image/0000.jpg', t).status_code == 403
    on = _make(app, 'Alex')['token']
    assert [f['name'] for f in _lines(_get(app, '/api/foods-feed', on), 'food')] == ['Flapjack']


def test_editing_a_token_changes_what_it_shares(app):
    made = _make(app)
    app.test_client().post(f"/friends/tokens/{made['id']}", data={'shareSegments': '1'})
    resp = _get(app, '/api/feed', made['token'])
    assert _lines(resp, 'segment') and not _lines(resp, 'ride')


def test_old_shared_token_carries_over(tmp_path):
    app = _app(tmp_path, legacy='old-shared-token')
    assert len(_lines(_get(app, '/api/feed', 'old-shared-token'), 'ride')) == 3
    with app.app_context():
        assert 'feedToken' not in database.query_db('SELECT * FROM Settings WHERE id=1', one=True).keys()     # moved, then dropped
        rows = database.query_db('SELECT name FROM FeedToken')
        assert [r['name'] for r in rows] == [feed_tokens.LEGACY_NAME]
        database.migrate_db()                                   # a later start-up doesn't add it again
        assert database.query_db('SELECT COUNT(*) FROM FeedToken', one=True)[0] == 1


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def test_friends_page_after_upgrade(tmp_path, monkeypatch):
    """Full app: the old token shows as one row, a new token can be made from the page, and neither is printed on it."""
    import app as app_module
    import config
    from services import credentials
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute('ALTER TABLE Settings ADD COLUMN feedToken TEXT')
        d.execute("UPDATE Settings SET feedToken='old-shared-token' WHERE id=1")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rob', 1)")
        d.commit()
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    made = spend(c, c.post('/friends/tokens', data={'name': 'Sam', 'shareActivities': '1', 'sinceDate': '2026-01-01'}).get_json())
    html = c.get('/friends').get_data(as_text=True)
    assert feed_tokens.LEGACY_NAME in html and 'Sam' in html and '2026-01-01 – now' in html
    assert 'old-shared-token' not in html and made['token'] not in html
    assert c.get('/api/riders', headers={'X-Feed-Token': 'old-shared-token'}).status_code == 200


def _friend_answers(monkeypatch, riders=({'id': 1, 'name': 'Sam', 'isDefault': 1},), error=None):
    """The friend's Headwind, as probe_riders sees it: the (address, token) pairs it was asked with."""
    seen = []
    monkeypatch.setattr('routes.friends.probe_riders', lambda url, token: (seen.append((url, token)), (None, error) if error else (list(riders), None))[1])
    return seen


def _sam(app, rider_name=None):
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token, riderName) VALUES (7, 'Sam', 'https://sam.example', 'hwf_old', ?)", [rider_name])
        d.commit()


def _connection(app):
    with app.app_context():
        return tuple(database.query_db('SELECT url, token FROM Friend WHERE id=7', one=True))


def _queued_syncs(app):
    with app.app_context():
        return database.query_db("SELECT COUNT(*) FROM Job WHERE kind='friend_sync'", one=True)[0]


def test_a_friends_new_token_can_be_swapped_in(app, monkeypatch):
    _sam(app)
    seen = _friend_answers(monkeypatch)
    c = app.test_client()
    c.post('/friends/7/connection', data={'url': 'https://sam.example', 'token': ''})     # the same as now: nothing to check or save
    assert seen == [] and _queued_syncs(app) == 0
    c.post('/friends/7/connection', data={'url': 'https://sam.example', 'token': '  hwf_new  '})
    assert seen == [('https://sam.example', 'hwf_new')]
    assert _connection(app) == ('https://sam.example', 'hwf_new') and _queued_syncs(app) == 1


def test_a_friend_who_moved_their_server_gets_the_new_address_and_keeps_the_token(app, monkeypatch):
    _sam(app, 'Sam')
    seen = _friend_answers(monkeypatch)
    resp = app.test_client().post('/friends/7/connection', data={'url': ' https://new.sam.example/ ', 'token': ''})
    assert resp.status_code == 302
    assert seen == [('https://new.sam.example', 'hwf_old')]
    assert _connection(app) == ('https://new.sam.example', 'hwf_old') and _queued_syncs(app) == 1


def test_a_new_code_sets_the_address_and_the_token_at_once(app, monkeypatch):
    _sam(app)
    seen = _friend_answers(monkeypatch)
    c = app.test_client()
    c.post('/friends/7/connection', data={'code': 'hwf_notacode'})
    assert seen == [] and _connection(app) == ('https://sam.example', 'hwf_old')
    c.post('/friends/7/connection', data={'code': feed_tokens.share_code('https://moved.example/', 'hwf_fresh')})
    assert _connection(app) == ('https://moved.example', 'hwf_fresh')


@pytest.mark.parametrize('answer', [
    {'error': 'Could not connect to that address'},                          # nothing there, or the token is refused
    {'riders': [{'id': 3, 'name': 'Someone else', 'isDefault': 1}]},         # a Headwind, but not one with the rider we follow
])
def test_a_new_address_that_doesnt_work_changes_nothing(app, monkeypatch, answer):
    _sam(app, 'Sam')
    _friend_answers(monkeypatch, **answer)
    resp = app.test_client().post('/friends/7/connection', data={'url': 'https://typo.example', 'token': ''})
    assert resp.status_code == 302
    assert _connection(app) == ('https://sam.example', 'hwf_old') and _queued_syncs(app) == 0


def test_changing_a_friend_who_isnt_there_is_a_404(app, monkeypatch):
    _friend_answers(monkeypatch)
    assert app.test_client().post('/friends/99/connection', data={'url': 'https://x.example'}).status_code == 404


# ── share codes: the address and the token in one string, and as a headwind://friend link in a QR code ──

def test_a_new_token_comes_with_a_share_code_and_qr(app):
    made = _make(app)
    assert made['code'].startswith('hwfc_') and made['link'] == made['code']
    assert made['qr'].startswith('data:image/png;base64,')
    assert made['url'] == 'http://localhost'
    url, token, invite = feed_tokens.read_code(made['code'])
    assert (url, token) == ('http://localhost', None) and invite.startswith('hwfi_')
    assert feed_tokens.read_code('headwind://friend?c=' + made['code']) == (url, None, invite)      # as an older Headwind shows it
    with app.app_context():
        assert feed_tokens.lookup(made['token'])['name'] == 'Sam'


def test_the_code_carries_an_https_app_url_and_not_a_plain_http_one(app):
    app.config['APP_URL'] = 'https://bike.example.com/'
    assert _make(app)['url'] == 'https://bike.example.com'
    app.config['APP_URL'] = 'http://localhost:5000'
    assert _make(app)['url'] == 'http://localhost'


@pytest.mark.parametrize('text', [
    '', 'hwf_justatoken', 'hwfc_', 'hwfc_!!!notbase64', 'hwfc_' + 'bm90IGpzb24',         # 'not json'
    feed_tokens.share_code('ftp://x.example', 'hwf_abc'),                                # not http(s)
    feed_tokens.share_code('https://x.example', 'hw_phonetoken'),                        # a phone token, not a feed token
    'headwind://pair?c=' + feed_tokens.share_code('https://x.example', 'hwf_abc'),       # a pairing link
])
def test_what_isnt_a_share_code(text):
    assert feed_tokens.parse_share_code(text) is None


def test_probing_with_a_code_returns_its_address_and_token(app, monkeypatch):
    seen = []
    monkeypatch.setattr('routes.friends.probe_riders', lambda url, token: (seen.append((url, token)), ([{'name': 'Sam', 'isDefault': 1}], None))[1])
    code = feed_tokens.share_code('https://sam.example/', 'hwf_samstoken')
    got = app.test_client().post('/friends/probe', json={'code': code}).get_json()
    assert got == {'riders': [{'name': 'Sam', 'isDefault': 1}], 'url': 'https://sam.example', 'token': 'hwf_samstoken'}
    assert seen == [('https://sam.example', 'hwf_samstoken')]
    assert 'error' in app.test_client().post('/friends/probe', json={'code': 'hwf_samstoken'}).get_json()


def test_a_paused_code_gets_no_name_with_the_foods(app):
    made = _make(app)
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE FeedToken SET paused=1 WHERE id=?', [made['id']])
        d.commit()
    assert _lines(_get(app, '/api/foods-feed', made['token']), 'meta') == [{'type': 'meta', 'name': None}]


def test_a_food_photo_is_not_for_a_cache(app, monkeypatch):
    from services import food_cache, shared_foods
    monkeypatch.setattr(shared_foods, 'in_feed', lambda *a: True)
    monkeypatch.setattr(food_cache, 'local_image', lambda ref: (b'x', 'image/jpeg'))
    r = _get(app, '/api/food-image/' + 'a' * 40 + '.jpg', _make(app)['token'])
    assert r.status_code == 200 and r.headers['Cache-Control'] == 'no-store'
