"""Someone in a friend's challenge who isn't linked with us (services/challenges.others), and asking them to link through the friend who started
it (services/connect.py). Three throwaway Headwinds: Alice starts the challenge and is linked with Tom and Carol, who aren't linked with each
other. Peer HTTP goes to the other instances' test clients."""
import io
import json
from datetime import date

import pytest
from flask import Flask

import database
from routes import friends
from services import challenges, connect, feed_tokens, peer_http
from tests.test_goals import on, ride

URLS = {'alice': 'https://alice.example', 'tom': 'https://tom.example', 'carol': 'https://carol.example'}


def waiting_on(app):
    """connect.waiting, which the notices bar's SQL counts and names the newest of."""
    found = on(app, connect.waiting)
    bar = json.loads(on(app, lambda d: d.execute(connect.WAITING_SQL).fetchone()[0]))
    assert (bar['count'], bar['name'], bar['challenge']) == (len(found), *((found[0]['name'], found[0]['challenge']) if found else (None, None)))
    return found


def make(path, rider, links):
    """An instance whose default rider is `rider`, linked with each of links: [(name, token they read us with, token we read them with)]."""
    app = Flask(__name__)
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    app.register_blueprint(friends.bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, ?, 1)", [rider])
        for name, token_in, token_out in links:
            d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES (?, ?)", [name, feed_tokens._hash(token_in)])
            d.execute("INSERT INTO Friend (name, url, token) VALUES (?, ?, ?)", [name, URLS[name.lower()], token_out])
        d.commit()
    return app


@pytest.fixture
def trio(tmp_path, monkeypatch):
    alice = make(tmp_path / 'alice.db', 'Alice', [('Tom', 'a-for-tom', 't-for-alice'), ('Carol', 'a-for-carol', 'c-for-alice')])
    tom = make(tmp_path / 'tom.db', 'Tom', [('Alice', 't-for-alice', 'a-for-tom')])
    carol = make(tmp_path / 'carol.db', 'Carol', [('Alice', 'c-for-alice', 'a-for-carol')])
    apps = {'alice.example': alice, 'tom.example': tom, 'carol.example': carol}
    sent = []

    def get(url, headers, timeout, public_only=False):
        host, path = url.split('://', 1)[1].split('/', 1)
        resp = apps[host].test_client().get('/' + path, headers=headers)
        assert resp.status_code == 200
        return io.BytesIO(resp.data)

    def post(url, headers, payload, timeout=15, public_only=False):
        host, path = url.split('://', 1)[1].split('/', 1)
        sent.append((host, '/' + path, payload.get('action') or payload.get('answer')))
        resp = apps[host].test_client().post('/' + path, json=payload, headers=headers)
        return resp.status_code, resp.get_json(silent=True) or {}
    monkeypatch.setattr(friends, 'open_peer', get)
    monkeypatch.setattr(peer_http, 'post_peer', post)
    return alice, tom, carol, sent


def sync(app, name):
    """`app` reads the feed of its friend called `name`."""
    return on(app, lambda d: friends._do_ride_sync(d.execute('SELECT id FROM Friend WHERE name=?', [name]).fetchone()[0]))


def card(app):
    return on(app, lambda d: challenges.challenges(d, 1, today=date(2026, 10, 20))[0])


def joined_by_all(trio):
    """Alice starts October climbing for Tom and Carol; both join, and each Headwind has read the others it's linked with."""
    alice, tom, carol, _ = trio
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=300))
    on(carol, lambda d: ride(d, 'c1', '2026-10-06', climb=450))
    on(alice, lambda d: ride(d, 'a1', '2026-10-07', climb=200))
    from werkzeug.datastructures import MultiDict
    form = MultiDict([('metric', 'climb'), ('sport', 'ride'), ('startDate', '2026-10-01'), ('endDate', '2026-10-31'), ('name', 'October climbing'),
                      ('tokens', '1'), ('tokens', '2')])
    assert on(alice, lambda d: challenges.start_challenge(d, 1, form)) is None
    for app in (tom, carol):
        sync(app, 'Alice')
        on(app, lambda d: challenges.set_joined(d, d.execute('SELECT id FROM Challenge').fetchone()[0], True))
    sync(alice, 'Tom')
    sync(alice, 'Carol')
    sync(tom, 'Alice')
    sync(carol, 'Alice')


def names(c):
    return [s['name'] for s in c['standings']]


def test_the_card_names_who_else_is_in_it(trio):
    alice, tom, carol, _ = trio
    joined_by_all(trio)
    assert names(card(alice)) == ['Carol', 'Tom', 'Alice']             # the starter sees everyone
    t = card(tom)
    assert names(t) == ['Tom', 'Alice']                                # Carol isn't on Tom's board...
    assert [(o['name'], o['can_ask'], o['friend']) for o in t['others']] == [('Carol', True, False)]   # ...but he knows she's in it
    assert [o['name'] for o in card(carol)['others']] == ['Tom']
    assert card(alice)['others'] == []


def test_the_starters_line_leaves_its_reader_out_and_keys_match_only_there(trio):
    alice, tom, _, _ = trio
    joined_by_all(trio)
    lines = alice.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 'a-for-tom'}).get_data(as_text=True).splitlines()
    import json
    line = next(json.loads(x) for x in lines if '"challenge"' in x)
    assert [p['name'] for p in line['people']] == ['Carol']
    # Alice matched each member's key to the token they read her with
    assert on(alice, lambda d: sorted(tuple(r) for r in d.execute(
        'SELECT f.name, t.name FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId JOIN FeedToken t ON t.id = m.tokenId'))) == \
        [('Carol', 'Carol'), ('Tom', 'Tom')]
    # Tom's own line carries his key, which is no token's on Tom's side
    tline = next(json.loads(x) for x in tom.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 't-for-alice'})
                 .get_data(as_text=True).splitlines() if '"challenge"' in x)
    assert len(tline['inviteKey']) == 64 and 'people' not in tline


def test_the_code_that_was_passed_on_never_reads_anything_and_its_carrier_cannot_answer(trio):
    alice, tom, carol, sent = trio
    joined_by_all(trio)
    cid, ref = card(tom)['id'], card(tom)['others'][0]['ref']
    assert on(tom, lambda d: connect.ask(d, cid, ref, URLS['tom'])) is None
    rid, code = on(alice, lambda d: d.execute("SELECT rid, shareCode FROM ConnectRequest WHERE kind='relay'").fetchone())
    passed_on = feed_tokens.parse_share_code(code)[1]

    def answers(**kw):
        r = tom.test_client().post('/api/connect/answer', json={'rid': rid, 'answer': 'yes', **kw}, headers={'X-Feed-Token': passed_on})
        return r.status_code, r.get_json()
    status, said = answers(fresh=True, code=feed_tokens.share_code(URLS['alice'], 'hwf_' + 'x' * 43))
    assert status == 400 and 'passed the request on' in said['error']                         # Alice, as Carol
    status, said = answers(code=feed_tokens.share_code(URLS['carol'], 'hwf_' + 'x' * 43))
    assert status == 400 and 'too old' in said['error']                                       # a Headwind that would use the code passed on
    sync(carol, 'Alice')
    assert on(carol, lambda d: connect.approve(d, waiting_on(carol)[0]['id'], URLS['carol'], 'Carol')) == (None, 'Tom')
    assert tom.test_client().get('/api/feed', headers={'X-Feed-Token': passed_on}).status_code == 403
    theirs = on(carol, lambda d: d.execute("SELECT token FROM Friend WHERE name='Tom'").fetchone()[0])
    assert theirs != passed_on and tom.test_client().get('/api/feed', headers={'X-Feed-Token': theirs}).status_code == 200


def test_asking_carol_links_the_two_headwinds(trio):
    alice, tom, carol, sent = trio
    joined_by_all(trio)
    cid = card(tom)['id']
    ref = card(tom)['others'][0]['ref']
    assert on(tom, lambda d: connect.ask(d, cid, ref, URLS['tom'])) is None
    assert card(tom)['others'][0]['request']['status'] == 'asked'
    assert on(tom, lambda d: connect.ask(d, cid, ref, URLS['tom'])) == 'You already asked Carol.'

    # Tom's token for Carol is pending: it reads nothing yet, not even through Alice, who saw the code go by
    code = on(alice, lambda d: d.execute("SELECT shareCode FROM ConnectRequest WHERE kind='relay'").fetchone()[0])
    url, token = feed_tokens.parse_share_code(code)
    assert url == URLS['tom']
    assert tom.test_client().get('/api/feed', headers={'X-Feed-Token': token}).status_code == 403
    assert on(tom, lambda d: challenges.invitable(d)) == [{'id': 1, 'name': 'Alice'}]       # nor can it be invited to a challenge

    sync(carol, 'Alice')                                               # Alice's feed passes it on to Carol
    waiting = waiting_on(carol)
    assert [(w['name'], w['via'], w['challenge'], w['url']) for w in waiting] == [('Tom', 'Alice', 'October climbing', URLS['tom'])]
    sync(carol, 'Alice')
    assert len(waiting_on(carol)) == 1                        # once, however often it comes

    assert on(carol, lambda d: connect.approve(d, waiting[0]['id'], URLS['carol'], 'Carol')) == (None, 'Tom')
    assert waiting_on(carol) == []
    assert on(tom, lambda d: [tuple(r) for r in d.execute('SELECT name, url FROM Friend ORDER BY id')]) == \
        [('Alice', URLS['alice']), ('Carol', URLS['carol'])]
    assert on(carol, lambda d: [tuple(r) for r in d.execute('SELECT name, url FROM Friend ORDER BY id')]) == \
        [('Alice', URLS['alice']), ('Tom', URLS['tom'])]
    assert on(tom, lambda d: d.execute('SELECT pending FROM FeedToken WHERE name=?', ['Carol']).fetchone()[0]) == 0
    assert ('tom.example', '/api/connect/answer', 'yes') in sent

    sync(tom, 'Carol')
    sync(carol, 'Tom')
    assert names(card(tom)) == ['Carol', 'Tom', 'Alice']               # on each other's boards now
    assert names(card(carol)) == ['Carol', 'Tom', 'Alice']
    assert card(tom)['others'] == [] and card(carol)['others'] == []


def test_a_no_takes_the_pending_token_away(trio):
    alice, tom, carol, sent = trio
    joined_by_all(trio)
    c = card(tom)
    on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom']))
    sync(carol, 'Alice')
    on(carol, lambda d: connect.decline(d, connect.waiting(d)[0]['id']))
    assert waiting_on(carol) == []
    assert card(tom)['others'][0]['request']['status'] == 'declined'
    assert on(tom, lambda d: d.execute("SELECT COUNT(*) FROM FeedToken WHERE name='Carol'").fetchone()[0]) == 0
    assert on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom'])) == 'You already asked Carol.'
    sync(carol, 'Alice')
    assert waiting_on(carol) == []                            # Alice still passing it on doesn't bring it back


def test_a_withdrawn_request_goes_from_carols_list(trio):
    alice, tom, carol, sent = trio
    joined_by_all(trio)
    c = card(tom)
    on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom']))
    sync(carol, 'Alice')
    req = card(tom)['others'][0]['request']['id']
    on(tom, lambda d: connect.withdraw(d, req))
    assert on(tom, lambda d: d.execute("SELECT COUNT(*) FROM FeedToken WHERE name='Carol'").fetchone()[0]) == 0
    # The worker tells Alice's Headwind
    job = on(tom, lambda d: dict(d.execute("SELECT * FROM Job WHERE kind=?", [connect.OVER_JOB]).fetchone()))
    import json
    with tom.app_context():
        connect._over_job({'args': json.loads(job['args'])})
    assert on(alice, lambda d: d.execute("SELECT COUNT(*) FROM ConnectRequest").fetchone()[0]) == 0
    sync(carol, 'Alice')
    assert waiting_on(carol) == []


def test_saying_yes_to_a_withdrawn_request_says_so(trio):
    alice, tom, carol, _ = trio
    joined_by_all(trio)
    c = card(tom)
    on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom']))
    sync(carol, 'Alice')
    on(tom, lambda d: connect.withdraw(d, card(tom)['others'][0]['request']['id']))      # Alice not told yet
    err, _ = on(carol, lambda d: connect.approve(d, connect.waiting(d)[0]['id'], URLS['carol'], 'Carol'))
    assert err == 'Tom withdrew the request.'
    assert on(carol, lambda d: d.execute('SELECT COUNT(*) FROM Friend').fetchone()[0]) == 1
    assert on(carol, lambda d: d.execute("SELECT COUNT(*) FROM FeedToken WHERE name='Tom'").fetchone()[0]) == 0


def test_the_starter_passes_on_only_between_people_in_its_challenge(trio):
    alice, tom, _, _ = trio
    joined_by_all(trio)
    uid = card(alice)['uid']
    c = alice.test_client()
    code = feed_tokens.share_code(URLS['tom'], 'hwf_x')
    carol_ref = card(tom)['others'][0]['ref']

    def ask(token, **kw):
        body = {'action': 'ask', 'rid': 'ab' * 12, 'uid': uid, 'ref': carol_ref, 'code': code, **kw}
        return c.post('/api/connect', json=body, headers={'X-Feed-Token': token}).status_code
    assert ask('nobody') == 403
    assert ask('a-for-tom', uid='0123456789abcdef') == 404             # not a challenge here
    assert ask('a-for-tom', ref='0123456789abcdef') == 404             # nobody in it
    assert ask('a-for-tom', code='not a code') == 400
    tom_ref = on(alice, lambda d: d.execute("SELECT m.ref FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId WHERE f.name='Tom'").fetchone()[0])
    assert ask('a-for-tom', ref=tom_ref) == 404                        # himself
    assert ask('a-for-tom') == 200
    assert on(alice, lambda d: d.execute("SELECT name FROM ConnectRequest").fetchone()[0]) == 'Tom'   # as Alice knows him


def test_a_starter_on_an_older_headwind_cant_pass_it_on(trio, monkeypatch):
    alice, tom, _, _ = trio
    joined_by_all(trio)
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: (404, {}))
    c = card(tom)
    err = on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom']))
    assert err == "Alice's Headwind is too old to link from a challenge, thus it cannot send the request on."
    assert on(tom, lambda d: d.execute("SELECT COUNT(*) FROM FeedToken WHERE name='Carol'").fetchone()[0]) == 0
    assert card(tom)['others'][0]['request'] is None


def test_the_starters_own_404_says_why(trio, monkeypatch):
    """relay answers 404 with its own error when it can't match the asker or the one asked: that's what Tom sees, not "older"."""
    alice, tom, _, _ = trio
    joined_by_all(trio)
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: (404, {'error': 'They are not in the challenge now.'}))
    c = card(tom)
    assert on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom'])) == 'They are not in the challenge now.'
    assert on(tom, lambda d: d.execute("SELECT COUNT(*) FROM FeedToken WHERE name='Carol'").fetchone()[0]) == 0


def _new_code(app, friend, starter_app, token):
    """The starter makes `friend` a new code (the old one revoked), and the friend's Headwind reads the starter with it from now on."""
    def make_(d):
        d.execute("UPDATE FeedToken SET revokedAt=datetime('now') WHERE name=?", [friend])
        d.execute('INSERT INTO FeedToken (name, tokenHash) VALUES (?, ?)', [friend, feed_tokens._hash(token)])
        d.commit()
    on(starter_app, make_)
    on(app, lambda d: (d.execute("UPDATE Friend SET token=? WHERE name='Alice'", [token]), d.commit()))


def test_the_invitation_follows_a_member_to_a_new_code(trio):
    """Alice made Tom and Carol new codes after they joined: their keys match none of the challenge's invite tokens now. Each was a member
    through an invited one, so the invitation follows them, the challenge still reaches them, and Tom can still ask Carol to link."""
    alice, tom, carol, _ = trio
    joined_by_all(trio)
    _new_code(tom, 'Tom', alice, 'a-for-tom-2')
    _new_code(carol, 'Carol', alice, 'a-for-carol-2')
    sync(alice, 'Tom')
    sync(alice, 'Carol')
    assert on(alice, lambda d: sorted(tuple(r) for r in d.execute(
        'SELECT f.name, t.tokenHash = ? OR t.tokenHash = ? FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId '
        'JOIN FeedToken t ON t.id = m.tokenId', [feed_tokens._hash('a-for-tom-2'), feed_tokens._hash('a-for-carol-2')]))) == \
        [('Carol', 1), ('Tom', 1)]
    sync(tom, 'Alice')
    sync(carol, 'Alice')
    assert names(card(tom)) == ['Tom', 'Alice']                        # still in it, read with the new code
    c = card(tom)
    assert on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom'])) is None
    sync(carol, 'Alice')
    assert [w['name'] for w in waiting_on(carol)] == ['Tom']


def test_a_key_alone_invites_nobody(trio):
    """A member whose row names no invited token (on an older Headwind once, or matched before this) isn't invited by a key that matches some
    other code of ours: holding a code and the uid isn't an invitation."""
    alice, tom, carol, _ = trio
    joined_by_all(trio)
    on(alice, lambda d: (d.execute('UPDATE ChallengeMember SET tokenId=NULL WHERE friendId=2'), d.commit()))
    _new_code(carol, 'Carol', alice, 'a-for-carol-2')
    sync(alice, 'Carol')
    assert on(alice, lambda d: d.execute('SELECT tokenId FROM ChallengeMember WHERE friendId=2').fetchone()[0]) is None
    assert on(alice, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeInvite').fetchone()[0]) == 2


def test_someone_on_an_older_headwind_is_named_but_cant_be_asked(trio):
    alice, tom, carol, _ = trio
    joined_by_all(trio)
    on(alice, lambda d: d.execute("UPDATE ChallengeMember SET inviteKey=NULL, tokenId=NULL WHERE friendId=2"))    # as if Carol sent no key
    sync(tom, 'Alice')
    assert [(o['name'], o['can_ask']) for o in card(tom)['others']] == [('Carol', False)]


def test_removing_the_starter_drops_the_list_and_the_requests(trio):
    alice, tom, carol, _ = trio
    joined_by_all(trio)
    c = card(tom)
    on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom']))
    sync(carol, 'Alice')
    on(tom, lambda d: challenges.forget_friend(d, 1))
    on(carol, lambda d: challenges.forget_friend(d, 1))
    assert card(tom)['others'] == []
    assert on(tom, lambda d: d.execute("SELECT COUNT(*) FROM FeedToken WHERE name='Carol'").fetchone()[0]) == 0
    assert waiting_on(carol) == []


# ── The pages ──────────────────────────────────────────────────────────

from tests.test_goals import client      # noqa: E402,F401  (fixture)


def _a_friends_challenge(client):
    """A challenge Alice started, joined here, with Carol in it (not linked), and a request to link from Sam in it."""
    with client.application.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Alice', 'https://alice.example', 'a-for-tom')")
        cid = d.execute("""INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, joined, creatorName, viaFriendId)
                           VALUES ('0123456789abcdef', 1, 'October climbing', 'climb', 'ride', ?, ?, 1, 'Alice', 1)""",
                        [date.today().isoformat(), date.today().isoformat()]).lastrowid
        d.execute("INSERT INTO ChallengePerson (challengeId, ref, name, inviteKey) VALUES (?, 'aaaaaaaaaaaaaaaa', 'Carol', ?)", [cid, 'c' * 64])
        d.execute("""INSERT INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId, shareCode, url) VALUES (?, 'in', ?, 'Sam', 1, ?, ?)""",
                  ['d' * 24, cid, feed_tokens.share_code('https://sam.example', 'hwf_sam'), 'https://sam.example'])
        d.commit()
        return cid


def test_the_pages_show_who_else_is_in_it_and_the_requests(client):
    cid = _a_friends_challenge(client)
    html = client.get('/challenges').get_data(as_text=True)
    assert 'Also in it, but not on this board' in html and 'Carol' in html and 'Ask to link' in html
    assert "<b>Sam</b>, also in Alice's challenge <b>October climbing</b>, asks to link your Headwinds" in html
    assert 'https://sam.example' in html
    assert 'asks to link your Headwinds' in client.get('/friends').get_data(as_text=True)
    assert f'action="/challenges/{cid}/link"' in html


def test_asking_from_the_page_says_why_it_couldnt(client, monkeypatch):
    cid = _a_friends_challenge(client)
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: (404, {}))
    r = client.post(f'/challenges/{cid}/link', data={'ref': 'aaaaaaaaaaaaaaaa', 'rider': '1'})
    assert r.status_code == 302
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'too old to link from a challenge' in html


def test_no_thanks_from_the_page(client, monkeypatch):
    _a_friends_challenge(client)
    calls = []
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: calls.append((url, payload)) or (200, {'ok': True}))
    with client.application.app_context():
        rid = database.get_db().execute("SELECT id FROM ConnectRequest").fetchone()[0]
    r = client.post(f'/friends/connect/{rid}/decline', data={'next': '/challenges'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/challenges')
    assert calls == [('https://sam.example/api/connect/answer', {'rid': 'd' * 24, 'answer': 'no'})]
    assert 'asks to link' not in client.get('/challenges').get_data(as_text=True)


def test_a_reply_goes_back_only_to_a_page_here(client, monkeypatch):
    _a_friends_challenge(client)
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: (200, {}))
    with client.application.app_context():
        rid = database.get_db().execute("SELECT id FROM ConnectRequest").fetchone()[0]
    r = client.post(f'/friends/connect/{rid}/decline', data={'next': '//evil.example/'})
    assert r.headers['Location'].endswith('/friends')
