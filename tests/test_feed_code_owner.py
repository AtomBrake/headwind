"""A feed code shares the owner and nobody else. Another athlete who lives here (a leftover from the mode with several athletes) is never in
/api/riders, the feed, the foods, their photos or the challenges, whatever a friend's Headwind asks for; nor is a friend's athlete. A
code that didn't share the owner before codes stopped choosing athletes (database step 28) is paused: it reads nothing, and says so on the
Friends page, until the owner shares their own with it. Throwaway DB."""
import json

import pytest

import database
from services import feed_tokens
from services import streams as _streams
from tests.test_feed_tokens import _app, _get
from tests.friend_code import spend

OWNER, LEFT, FRIEND = 1, 2, 3


@pytest.fixture
def app(tmp_path):
    """Rob owns it; Kim is a leftover, with an activity and a food with a photo; Alice is a friend's."""
    app = _app(tmp_path)
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Kim', 0)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (3, 'Alice', 0)")
        d.execute("INSERT INTO Friend (name, url, token, riderId) VALUES ('Alice', 'https://alice.example', 't', 3)")
        for aid, rid in (('kim1', LEFT), ('f1_a1', FRIEND)):
            d.execute("INSERT INTO Activity (id, name, riderId, startDateLocal) VALUES (?, 'ride', ?, '2026-10-02T08:00:00')", [aid, rid])
            _streams.save(d, aid, '{}')
        d.execute("INSERT INTO CustomFood (riderId, name, calories, imageUrl) VALUES (2, 'Kim Stew', 300, ?)", ['local:' + 'a' * 40 + '.jpg'])
        d.commit()
    return app


def _make(app, **form):
    data = {'name': 'Sam', 'shareActivities': '1', 'shareSegments': '1', 'shareFoods': '1', **form}
    return spend(app.test_client(), app.test_client().post('/friends/tokens', data=data).get_json())


def _feed(app, token, query=''):
    resp = _get(app, '/api/feed' + query, token)
    assert resp.status_code == 200
    lines = [json.loads(x) for x in resp.get_data(as_text=True).splitlines()]
    return {k: [o for o in lines if o['type'] == k] for k in ('meta', 'segment', 'challenge', 'ride', 'manifest', 'end')}


def _nothing(got):
    """What a refused athlete or a paused code gets: a meta line with no name and an end, and no manifest, so the friend deletes nothing."""
    return got['meta'] == [{'type': 'meta', 'name': None}] and got['end'] and not any(got[k] for k in ('segment', 'challenge', 'ride', 'manifest'))


def test_a_new_code_shares_the_owner_and_nobody_else(app):
    t = _make(app)['token']
    assert [(r['id'], r['name'], r['isDefault']) for r in _get(app, '/api/riders', t).get_json()] == [(1, 'Rob', 1)]
    got = _feed(app, t, '?manifest=1')
    assert got['meta'][0]['name'] == 'Rob'
    assert sorted(r[0] for r in got['manifest'][0]['rides']) == ['r_oct1', 'r_oct9', 'r_sep']
    assert got['segment']


def test_athletes_ticked_the_old_way_are_ignored(app):
    """The form fields (and the app's `riders`) that chose athletes before: a code made or edited with them still shares the owner alone."""
    from routes import api_v1
    app.register_blueprint(api_v1.bp)
    made = _make(app, ridersChosen='1', rider=['2'])
    assert [r['name'] for r in _get(app, '/api/riders', made['token']).get_json()] == ['Rob']
    app.test_client().post(f"/friends/tokens/{made['id']}", data={'shareActivities': '1', 'ridersChosen': '1', 'rider': ['2', '3']})
    assert [r['name'] for r in _get(app, '/api/riders', made['token']).get_json()] == ['Rob']
    via_app = spend(app.test_client(), app.test_client().post('/api/v1/friends/tokens', json={'name': 'Jo', 'riders': [2], 'server_url': 'https://h.example'}).get_json())
    assert [r['name'] for r in _get(app, '/api/riders', via_app['token']).get_json()] == ['Rob']
    with app.app_context():
        assert database.get_db().execute('SELECT COUNT(*) FROM FeedTokenRider').fetchone()[0] == 0     # no longer written


def _page(app, monkeypatch):
    """The whole app on the same database, signed in: the Friends page as the owner sees it."""
    import app as app_module
    import config
    from services import credentials
    from tests.test_feed_tokens import _NoThread
    monkeypatch.setattr(config.Config, 'DATABASE', app.config['DATABASE'])
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    full = app_module.create_app()
    with full.app_context():
        av = credentials.auth_version()
    c = full.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _friends_page(c):
    r = c.get('/friends')
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_the_friends_page_has_no_whose_activities(app, monkeypatch):
    _make(app)
    html = _friends_page(_page(app, monkeypatch))
    assert 'Whose activities' not in html and 'name="rider"' not in html and 'Kim' not in html
    assert 'Paused' not in html


@pytest.mark.parametrize('query', ['?rider=Kim', '?rider=kim&manifest=1', '?rider=Kim&ids=kim1', '?rider=Alice&manifest=1',
                                   '?rider=Nobody&manifest=1', '?rider=Kim&since=2026-01-01'])
def test_a_peer_asking_for_anyone_but_the_owner_gets_nothing(app, query):
    assert _nothing(_feed(app, _make(app)['token'], query))


def test_the_owners_feed_never_carries_anyone_elses_activity(app):
    t = _make(app)['token']
    assert [o['id'] for o in _feed(app, t, '?ids=kim1,f1_a1,r_sep')['ride']] == ['r_sep']
    assert [o['id'] for o in _feed(app, t, '?rider=ROB')['ride']] == ['r_oct9', 'r_oct1', 'r_sep']     # the owner's name, any case


def test_a_leftovers_food_and_its_photo_are_not_shared(app, tmp_path, monkeypatch):
    t = _make(app)['token']
    names = [json.loads(x).get('name') for x in _get(app, '/api/foods-feed', t).get_data(as_text=True).splitlines()]
    assert 'Flapjack' in names and 'Kim Stew' not in names
    from services import food_cache
    monkeypatch.setattr(food_cache, '_image_dir', lambda: str(tmp_path))
    (tmp_path / ('a' * 40 + '.jpg')).write_bytes(b'\xff\xd8kim')
    assert _get(app, '/api/food-image/' + 'a' * 40 + '.jpg', t).status_code == 404
    with app.app_context():                                         # the same photo on one of the owner's foods: it goes out
        d = database.get_db()
        d.execute("UPDATE CustomFood SET imageUrl=? WHERE name='Flapjack'", ['local:' + 'a' * 40 + '.jpg'])
        d.commit()
    assert _get(app, '/api/food-image/' + 'a' * 40 + '.jpg', t).status_code == 200


def _challenge(app, rider, uid, token_id):
    with app.app_context():
        d = database.get_db()
        cid = d.execute("INSERT INTO Challenge (uid, riderId, name, metric, startDate, endDate, mine, joined) "
                        "VALUES (?, ?, ?, 'distance', '2026-10-01', '2026-10-31', 1, 1)", [uid, rider, f'{uid} race']).lastrowid
        d.execute('INSERT INTO ChallengeInvite (challengeId, tokenId) VALUES (?, ?)', [cid, token_id])
        d.commit()


def test_only_the_owners_challenges_go_out_and_can_be_asked_about(app):
    made = _make(app)
    _challenge(app, OWNER, 'robs', made['id'])
    _challenge(app, LEFT, 'kims', made['id'])
    assert [c['uid'] for c in _feed(app, made['token'])['challenge']] == ['robs']
    asked = app.test_client().post('/api/connect', headers={'X-Feed-Token': made['token']},
                                   json={'action': 'ask', 'rid': 'b' * 16, 'uid': 'kims', 'ref': 'c' * 8,
                                         'code': feed_tokens.share_code('https://x.example', 'hwf_x')})
    assert asked.status_code == 404


# ── The upgrade: codes that chose athletes ─────────────────────────────────

def _before_step_28(app, codes, table=True):
    """The database as it was at step 27, with these codes: {name: [athletes ticked], or 'revoked'}. Then the upgrade. Returns their tokens."""
    tokens = {}
    with app.app_context():
        d = database.get_db()
        d.execute('ALTER TABLE FeedToken DROP COLUMN paused')
        if not table:
            d.execute('DROP TABLE FeedTokenRider')                 # from before codes chose athletes
        for name, ticked in codes.items():
            tokens[name] = feed_tokens.PREFIX + name
            tid = d.execute('INSERT INTO FeedToken (name, tokenHash, revokedAt) VALUES (?, ?, ?)',
                            [name, feed_tokens._hash(tokens[name]), '2026-11-01 10:00:00' if ticked == 'revoked' else None]).lastrowid
            for rid in (([LEFT] if ticked == 'revoked' else ticked) if table else []):
                d.execute('INSERT INTO FeedTokenRider (tokenId, riderId) VALUES (?, ?)', [tid, rid])
        d.execute('PRAGMA user_version = 27')
        d.commit()
        database.migrate_db()
        assert database.schema_version(database.get_db()) == database.LATEST
    return tokens


def _paused(app):
    with app.app_context():
        return {r['name']: r['paused'] for r in feed_tokens.tokens()}


def test_a_code_that_shared_the_owner_carries_on_as_it_was(app):
    t = _before_step_28(app, {'Both': [OWNER, LEFT], 'Owner': [OWNER]})
    assert _paused(app) == {'Both': 0, 'Owner': 0}
    for token in t.values():
        assert [(r['id'], r['name'], r['isDefault']) for r in _get(app, '/api/riders', token).get_json()] == [(1, 'Rob', 1)]
        got = _feed(app, token, '?manifest=1')
        assert got['meta'][0]['name'] == 'Rob' and len(got['manifest'][0]['rides']) == 3 and got['segment']
        assert _nothing(_feed(app, token, '?rider=Kim&manifest=1'))        # the leftover it also shared: no longer
        assert 'Flapjack' in _get(app, '/api/foods-feed', token).get_data(as_text=True)


def test_a_code_that_didnt_share_the_owner_is_paused_and_shares_nothing(app):
    t = _before_step_28(app, {'KimOnly': [LEFT], 'Nobody': [], 'FriendOnly': [FRIEND], 'Gone': 'revoked'})
    assert _paused(app) == {'KimOnly': 1, 'Nobody': 1, 'FriendOnly': 1, 'Gone': 0}
    for name in ('KimOnly', 'Nobody', 'FriendOnly'):
        token = t[name]
        assert _get(app, '/api/riders', token).get_json() == []
        for query in ('', '?manifest=1', '?rider=Kim&manifest=1', '?rider=Rob&manifest=1', '?ids=r_sep', '?since=2026-01-01'):
            assert _nothing(_feed(app, token, query)), (name, query)
        foods = [json.loads(x) for x in _get(app, '/api/foods-feed', token).get_data(as_text=True).splitlines()]
        assert [o['type'] for o in foods] == ['meta', 'end']
        assert _get(app, '/api/food-image/' + 'a' * 40 + '.jpg', token).status_code == 403
    assert _get(app, '/api/feed', t['Gone']).status_code == 403          # still revoked


def test_the_friends_page_says_what_happened_to_a_paused_code_and_it_can_share_the_owner(app, monkeypatch):
    t = _before_step_28(app, {'KimOnly': [LEFT], 'Both': [OWNER, LEFT]})
    c = _page(app, monkeypatch)
    html = _friends_page(c)
    assert html.count('Paused: this code shares nothing') == 1
    assert 'it shared a different athlete in this Headwind, or no athlete, and not you' in html and 'Share mine' in html
    assert 'shares your activities, segments and foods with KimOnly' in ' '.join(html.split())
    with app.app_context():
        tid = database.get_db().execute("SELECT id FROM FeedToken WHERE name='KimOnly'").fetchone()[0]
    assert f'/friends/tokens/{tid}/resume' in html
    c.post(f'/friends/tokens/{tid}/resume')
    assert _paused(app)['KimOnly'] == 0
    assert 'Paused: this code shares nothing' not in _friends_page(c)
    assert [r['name'] for r in _get(app, '/api/riders', t['KimOnly']).get_json()] == ['Rob']
    assert _feed(app, t['KimOnly'])['meta'][0]['name'] == 'Rob'


def test_codes_from_before_athletes_were_chosen_shared_everyone_and_carry_on(app):
    t = _before_step_28(app, {'Old': None}, table=False)
    assert _paused(app) == {'Old': 0}
    assert [r['name'] for r in _get(app, '/api/riders', t['Old']).get_json()] == ['Rob']
    with app.app_context():                                         # made again, empty, for an older Headwind after a downgrade
        assert database.get_db().execute('SELECT COUNT(*) FROM FeedTokenRider').fetchone()[0] == 0
