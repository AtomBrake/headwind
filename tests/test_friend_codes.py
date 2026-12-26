"""One-time friend codes (services/friend_codes.py): a code works once, for 15 minutes; the Headwind that used it can ask again when the reply was
lost, and nobody else can; wrong, used and expired ones get one answer; an older Headwind on either side says so. Throwaway Headwinds, each in a
folder of its own (so each has its own secrets key); peer HTTP goes to the other one's test client."""
import io
import json
import threading
import urllib.error

import pytest
from flask import Flask

import database
from routes import friends
from services import feed_tokens, friend_codes, logs, peer_http
from services.demo import RateLimiter
from tests.test_goals import on

SHARES = {'name': 'Sam', 'shareActivities': '1', 'shareSegments': '1'}


def make(folder, rider):
    folder.mkdir()
    app = Flask(__name__, root_path=database.__file__.rsplit('/', 1)[0])
    app.config['DATABASE'] = str(folder / 'bike.db')
    app.secret_key = 'test'
    app.teardown_appcontext(database.close_db)
    app.register_blueprint(friends.bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute('INSERT INTO Rider (id, name, isDefault) VALUES (1, ?, 1)', [rider])
        d.commit()
    return app


class Net:
    """The wire between them: lose counts the replies to an exchange that get lost after the other side has acted; old are hosts with no exchange."""
    def __init__(self, apps):
        self.apps, self.lose, self.old, self.sent = apps, 0, set(), []

    def post(self, url, headers=None, payload=None, timeout=15):
        host, path = url.split('://', 1)[1].split('/', 1)
        self.sent.append(('/' + path, payload))
        if host in self.old:
            return 404, {}
        r = self.apps[host].test_client().post('/' + path, json=payload, headers=headers)
        if self.lose and not (payload or {}).get('check'):
            self.lose -= 1
            raise TimeoutError('the reply was lost')
        return r.status_code, r.get_json(silent=True) or {}

    def get(self, url, headers=None, timeout=30):
        host, path = url.split('://', 1)[1].split('/', 1)
        r = self.apps[host].test_client().get('/' + path, headers=headers)
        if r.status_code != 200:
            raise urllib.error.HTTPError(url, r.status_code, '', {}, None)
        return io.BytesIO(r.data)


@pytest.fixture
def net(tmp_path, monkeypatch):
    n = Net({f'{who}.example': make(tmp_path / who, who.title()) for who in ('alice', 'sam', 'eve')})
    n.apps['alice.example'].config['APP_URL'] = 'https://alice.example'
    monkeypatch.setattr(peer_http, 'post_peer', n.post)
    monkeypatch.setattr(friends, 'open_peer', n.get)
    monkeypatch.setattr(friends, '_code_limiter', RateLimiter(limit=1000, window=60))
    n.alice, n.sam, n.eve = (n.apps[f'{w}.example'] for w in ('alice', 'sam', 'eve'))
    return n


def code_for(app, **form):
    r = app.test_client().post('/friends/tokens', data={**SHARES, **form})
    assert r.status_code == 200
    return r.get_json()


def add(app, code, name='Alice'):
    """Add & Sync: what the page then says went wrong, or None."""
    c = app.test_client()
    c.post('/friends/add', data={'name': name, 'code': code})
    with c.session_transaction() as s:
        said = s.get('_flashes', [])
    return said[0][1] if said else None


def rows(app, sql, args=()):
    return on(app, lambda d: [dict(r) for r in d.execute(sql, args)])


def friends_of(app):
    return rows(app, 'SELECT name, url, token FROM Friend')


def invite_in(code):
    return feed_tokens.read_code(code)[2]


def exchange(app, invite, claim, **more):
    return app.test_client().post('/api/friend-code', json={'invite': invite, 'claim': claim, **more})


def age(app, seconds, col='inviteExpiresAt'):
    on(app, lambda d: (d.execute(f'UPDATE FeedToken SET {col}={col}-?', [seconds]), d.commit()))


def test_a_code_links_and_the_token_is_never_in_it(net):
    made = code_for(net.alice)
    assert 'token' not in made and made['expires_in'] == 900 and made['qr'].startswith('data:image/png')
    url, token, invite = feed_tokens.read_code(made['link'])
    assert (url, token) == ('https://alice.example', None) and invite.startswith('hwfi_')
    stored = json.dumps(rows(net.alice, 'SELECT * FROM FeedToken'))
    assert invite not in stored and feed_tokens.hash_of(invite) in stored
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': invite}).status_code == 403     # no token itself

    looked = net.sam.test_client().post('/friends/probe', json={'code': made['code']}).get_json()
    their_id, = rows(net.alice, 'SELECT headwindId FROM Settings')
    assert looked == {'riders': [{'id': 1, 'name': 'Alice', 'isDefault': 1, 'headwind': their_id['headwindId']}], 'url': 'https://alice.example', 'code': made['code']}
    assert rows(net.alice, 'SELECT inviteUsedAt, pending FROM FeedToken') == [{'inviteUsedAt': None, 'pending': 1}]         # looking uses nothing up

    assert add(net.sam, made['code']) is None
    f, = friends_of(net.sam)
    assert f['url'] == 'https://alice.example' and f['token'].startswith('hwf_')
    assert net.alice.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': f['token']}).status_code == 200
    assert f['token'] not in json.dumps(rows(net.alice, 'SELECT * FROM FeedToken'))
    with net.sam.app_context():
        assert database.get_db().execute("SELECT token || '' AS raw FROM Friend").fetchone()['raw'].startswith('enc:v1:')


def test_a_used_code_is_useless_to_anyone_else(net):
    code = code_for(net.alice)['code']
    assert add(net.sam, code) is None
    assert 'already used' in add(net.eve, code) and friends_of(net.eve) == []
    assert 'already used' in net.eve.test_client().post('/friends/probe', json={'code': code}).get_json()['error']
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': friends_of(net.sam)[0]['token']}).status_code == 200


def test_a_code_runs_out(net):
    code = code_for(net.alice)['code']
    age(net.alice, 899)
    assert net.sam.test_client().post('/friends/probe', json={'code': code}).get_json()['riders']
    age(net.alice, 2)
    assert 'expired' in net.sam.test_client().post('/friends/probe', json={'code': code}).get_json()['error']
    assert 'expired' in add(net.sam, code) and friends_of(net.sam) == []


def test_wrong_used_expired_and_revoked_get_one_answer(net):
    used, expired, revoked = (code_for(net.alice)['code'] for _ in range(3))
    assert add(net.sam, used) is None
    ids = [r['id'] for r in rows(net.alice, 'SELECT id FROM FeedToken ORDER BY id')]
    on(net.alice, lambda d: (d.execute('UPDATE FeedToken SET inviteExpiresAt=1 WHERE id=?', [ids[1]]), d.commit()))
    net.alice.test_client().post(f'/friends/tokens/{ids[2]}/revoke')
    said = set()
    for invite in ('hwfi_never', '', None, 7, *map(invite_in, (used, expired, revoked))):
        for more in ({}, {'check': True}):
            r = exchange(net.alice, invite, 'e' * 64, **more)
            said.add((r.status_code, r.get_data(as_text=True)))
    for claim in (None, 'short', 5):
        r = exchange(net.alice, invite_in(expired), claim)
        said.add((r.status_code, r.get_data(as_text=True)))
    assert len(said) == 1 and said.pop()[0] == 403


def test_two_at_once_only_one_gets_it(net):
    invite, got, gate = invite_in(code_for(net.alice)['code']), {}, threading.Barrier(8)

    def run(i):
        gate.wait()
        got[i] = exchange(net.alice, invite, f'{i}' * 64)
    threads = [threading.Thread(target=run, args=[i]) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(r.status_code for r in got.values()) == [200] + [403] * 7
    token = next(r for r in got.values() if r.status_code == 200).get_json()['token']
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': token}).status_code == 200


def test_the_second_of_two_that_read_the_code_unused_loses(net):
    """The race itself, whatever the threads above happened to do: the code is taken between the other's read and its write."""
    invite = invite_in(code_for(net.alice)['code'])
    with net.alice.app_context():
        db = database.get_db()

        class Late:
            first = True

            def execute(self, sql, args=()):
                if sql.startswith('UPDATE') and self.first:
                    self.first = False
                    assert friend_codes.redeem(db, invite, 'a' * 64)
                return db.execute(sql, args)

            def commit(self):
                db.commit()
        assert friend_codes.redeem(Late(), invite, 'b' * 64) is None
        assert friend_codes.redeem(db, invite, 'a' * 64)


def test_one_lost_reply_is_asked_again_by_itself(net):
    code = code_for(net.alice)['code']
    net.lose = 1
    assert add(net.sam, code) is None
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': friends_of(net.sam)[0]['token']}).status_code == 200


def test_after_lost_replies_the_same_headwind_can_try_again_and_nobody_else(net):
    code = code_for(net.alice)['code']
    net.lose = 2
    assert "did not reply" in add(net.sam, code) and friends_of(net.sam) == []
    assert rows(net.alice, 'SELECT inviteUsedAt FROM FeedToken')[0]['inviteUsedAt']                     # used up over there
    assert 'already used' in add(net.eve, code)
    age(net.alice, 3600)                                                                                # the 15 minutes are long over
    assert net.sam.test_client().post('/friends/probe', json={'code': code}).get_json()['riders'][0]['name'] == 'Alice'
    assert add(net.sam, code) is None
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': friends_of(net.sam)[0]['token']}).status_code == 200
    assert add(net.sam, code) is None and len(friends_of(net.sam)) == 1                                 # a second press adds no second friend
    age(net.alice, friend_codes.RETRY_S + 1, 'inviteUsedAt')
    with net.sam.app_context():
        claim = friend_codes.claim('https://alice.example', invite_in(code))
    assert exchange(net.alice, invite_in(code), claim).status_code == 403                               # and not for ever


def test_a_code_made_up_with_someone_elses_invite_cant_collect_the_claim(net):
    invite = invite_in(code_for(net.alice)['code'])
    with net.sam.app_context():
        ours, theirs = friend_codes.claim('https://alice.example', invite), friend_codes.claim('https://eve.example', invite)
    assert ours != theirs and exchange(net.alice, invite, ours).status_code == 200
    assert exchange(net.alice, invite, theirs).status_code == 403


def test_a_new_code_replaces_one_never_read_with(net):
    old = code_for(net.alice)
    age(net.alice, 1000)
    page = net.alice.test_client().get
    new = net.alice.test_client().post(f"/friends/tokens/{old['id']}/code").get_json()
    assert new['id'] == old['id'] and new['code'] != old['code'] and new['expires_in'] == 900
    assert 'already used' in add(net.eve, old['code'])
    assert add(net.sam, new['code']) is None
    assert rows(net.alice, 'SELECT name, shareFoods, pending FROM FeedToken') == [{'name': 'Sam', 'shareFoods': 0, 'pending': 0}]
    page('/api/riders', headers={'X-Feed-Token': friends_of(net.sam)[0]['token']})                      # now they read with it
    for path in ('code', 'plain'):
        r = net.alice.test_client().post(f"/friends/tokens/{old['id']}/{path}")
        assert r.status_code == 409 and 'already' in r.get_json()['error']
    assert page('/api/riders', headers={'X-Feed-Token': friends_of(net.sam)[0]['token']}).status_code == 200


def test_a_code_used_by_a_headwind_that_lost_it_for_good_can_be_replaced(net):
    made = code_for(net.alice)
    lost = exchange(net.alice, invite_in(made['code']), 'x' * 64).get_json()['token']
    again = net.alice.test_client().post(f"/friends/tokens/{made['id']}/code").get_json()
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': lost}).status_code == 403
    assert add(net.sam, again['code']) is None


def test_a_link_requests_token_has_no_code_to_replace(net):
    tid = on(net.alice, lambda d: feed_tokens.create('Carol', SHARES, pending=True)[1])
    for path in ('code', 'plain'):
        assert net.alice.test_client().post(f'/friends/tokens/{tid}/{path}').status_code == 409


def test_an_existing_friends_connection_takes_a_code(net):
    on(net.sam, lambda d: (d.execute("INSERT INTO Friend (id, name, url, token, riderName) VALUES (3, 'Al', 'https://old.example', 'hwf_old', 'Alice')"),
                           d.execute("INSERT INTO Friend (id, name, url, token, riderName) VALUES (4, 'Bo', 'https://bo.example', 'hwf_bo', 'Bo')"),
                           d.commit()))
    code = code_for(net.alice)['code']
    net.sam.test_client().post('/friends/4/connection', data={'code': code})                            # not Bo's Headwind: the code isn't used up
    assert rows(net.alice, 'SELECT inviteUsedAt FROM FeedToken') == [{'inviteUsedAt': None}]
    net.sam.test_client().post('/friends/3/connection', data={'code': code})
    al, bo = rows(net.sam, 'SELECT url, token FROM Friend ORDER BY id')
    assert al['url'] == 'https://alice.example' and al['token'].startswith('hwf_') and al['token'] != 'hwf_old'
    assert bo == {'url': 'https://bo.example', 'token': 'hwf_bo'}


# ── Older versions ──

def _parse_before(text):
    """parse_share_code as it was up to 1.0.0-beta.3."""
    import base64
    body = text[len('hwfc_'):]
    data = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
    url, token = data.get('u'), data.get('t')
    return (url, token) if isinstance(token, str) and token.startswith('hwf_') else None


def test_an_older_headwind_finds_no_token_in_a_code(net):
    code = code_for(net.alice)['code']
    assert _parse_before(code) is None                          # it says "That isn't a friend code from Headwind"
    assert feed_tokens.parse_share_code(code) is None           # nor does a challenge's link request take one
    assert code.startswith('hwfc_')                             # so an older phone app passes it on to a server that can exchange it


def test_for_an_older_headwind_a_token_is_made_only_when_asked_for(net):
    made = code_for(net.alice)
    got = net.alice.test_client().post(f"/friends/tokens/{made['id']}/plain").get_json()
    assert got['url'] == 'https://alice.example'
    assert net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': got['token']}).get_json()[0]['name'] == 'Alice'
    assert 'already used' in add(net.sam, made['code'])


def test_a_code_from_an_older_headwind_still_works(net):
    token = on(net.alice, lambda d: feed_tokens.create('Sam', SHARES)[0])
    code = feed_tokens.share_code('https://alice.example', token)
    assert add(net.sam, code) is None and friends_of(net.sam)[0]['token'] == token
    assert not [p for p, _ in net.sent if p == friend_codes.PATH]


def test_the_maker_gone_back_to_an_older_version_is_said(net):
    code = code_for(net.alice)['code']
    net.old.add('alice.example')
    assert 'older version' in add(net.sam, code)


def test_friends_off_over_there_is_said(net, monkeypatch):
    monkeypatch.setattr(peer_http, 'post_peer', lambda *a, **k: (403, {'error': 'off', 'feature_off': 'friends'}))
    assert 'set to off' in add(net.sam, code_for(net.alice)['code'])


@pytest.mark.parametrize('answer', [{}, {'riders': []}, {'token': 'x', 'riders': []}, {'token': 'hwf_a', 'riders': 'x'}])
def test_an_answer_that_isnt_one_adds_nobody(net, monkeypatch, answer):
    code = code_for(net.alice)['code']
    monkeypatch.setattr(peer_http, 'post_peer', lambda *a, **k: (200, dict(answer)))
    assert 'it is not a Headwind' in add(net.sam, code) and friends_of(net.sam) == []


def test_tokens_from_before_the_step_keep_working(tmp_path):
    app = make(tmp_path / 'old', 'Alice')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Sam', ?)", [feed_tokens.hash_of('hwf_before')])
        for col in ('inviteHash', 'inviteExpiresAt', 'inviteUsedAt'):
            d.execute(f'ALTER TABLE FeedToken DROP COLUMN {col}')
        step = next(i for i, (fn, _) in enumerate(database.STEPS, 1) if fn.__name__ == '_step_57')
        d.execute(f'PRAGMA user_version = {step - 1}')
        d.commit()
        database.migrate_db()
        assert feed_tokens.lookup('hwf_before')['name'] == 'Sam'
        assert friend_codes.state(feed_tokens.tokens()[0]) is None


# ── Limits and leaks ──

def test_tries_are_limited_by_address(net, monkeypatch):
    monkeypatch.setattr(friends, '_code_limiter', RateLimiter(limit=20, window=60))
    code = code_for(net.alice)['code']
    got = [exchange(net.alice, 'hwfi_guess', 'e' * 64) for _ in range(21)]
    assert [r.status_code for r in got] == [403] * 20 + [429] and int(got[-1].headers['Retry-After']) > 0
    assert 'too many tries' in add(net.sam, code)               # and the code isn't used up by it
    assert rows(net.alice, 'SELECT inviteUsedAt FROM FeedToken') == [{'inviteUsedAt': None}]


def test_the_log_never_shows_a_code():
    code = feed_tokens.invite_code('https://alice.example', 'hwfi_' + 'a' * 43)
    said = logs.redact(f'got {code} and hwfi_{"a" * 43}')
    assert said == 'got hwfc_*** and hwfi_***'


# ── From the phone app ──

def test_the_app_adds_a_friend_with_a_one_time_code(net):
    from routes import api_v1
    code = code_for(net.alice)['code']
    net.sam.register_blueprint(api_v1.bp)
    on(net.sam, lambda d: (d.execute("INSERT INTO Friend (name, url, token) VALUES ('Bo', 'https://bo.example', 'hwf_bo')"), d.commit()))
    phone = net.sam.test_client()
    looked = phone.post('/api/v1/friends/probe', json={'code': 'headwind://friend?c=' + code}).get_json()
    assert looked == {'url': 'https://alice.example', 'riders': [{'name': 'Alice', 'isDefault': True}]}
    for _ in range(2):                                                                                  # pressed again: the same friend
        r = phone.post('/api/v1/friends', json={'code': code, 'rider': 'Alice', 'name': 'Alice A'})
        assert r.status_code == 201 and r.get_json() == {'id': 2, 'name': 'Alice A'}
    net.eve.register_blueprint(api_v1.bp)
    r = net.eve.test_client().post('/api/v1/friends', json={'code': code, 'rider': 'Alice', 'name': 'Alice A'})
    assert r.status_code == 502 and 'already used' in r.get_json()['error'] and friends_of(net.eve) == []


def test_the_app_replaces_a_code_that_ran_out(net):
    from routes import api_v1
    net.alice.register_blueprint(api_v1.bp)
    phone, mine = net.alice.test_client(), {'server_url': 'https://alice.example/'}
    old = phone.post('/api/v1/friends/tokens', json={'name': 'Sam', 'foods': False, 'photos': True, **mine}).get_json()
    assert old['expires_in'] == 900 and len(old['expires']) == 5
    age(net.alice, 1000)
    assert friend_codes.REFUSED in add(net.sam, old['code'])
    r = phone.post(f"/api/v1/friends/tokens/{old['id']}/code", json=mine)
    new = r.get_json()
    assert r.status_code == 201 and new['id'] == old['id'] and new['url'] == 'https://alice.example' and new['expires_in'] == 900
    assert new['code'] != old['code'] and new['link'] == 'headwind://friend?c=' + new['code']
    assert rows(net.alice, 'SELECT name, shareFoods, sharePhotos FROM FeedToken') == [{'name': 'Sam', 'shareFoods': 0, 'sharePhotos': 1}]
    assert friend_codes.REFUSED in add(net.sam, old['code']) and add(net.sam, new['code']) is None
    net.alice.test_client().get('/api/riders', headers={'X-Feed-Token': friends_of(net.sam)[0]['token']})       # now they read with it
    for tid in (old['id'], 999):
        r = phone.post(f'/api/v1/friends/tokens/{tid}/code', json=mine)
        assert r.status_code == 409 and 'already used' in r.get_json()['error']
    assert phone.post(f"/api/v1/friends/tokens/{old['id']}/code", json={'server_url': 5}).status_code == 409
