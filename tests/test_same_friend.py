"""One friend, one row (services/same_friend.py): someone who is a friend here already can't be added again, at whatever address, and their code
isn't used up by trying; links that are here twice are found after a sync, by an older Headwind's activities too, and Combine makes one friend of
them that keeps what came by either. Throwaway Headwinds, as in test_friend_codes."""
import pytest

import database
from routes import friends
from services import feed_tokens, same_friend, shared_foods, vault
from tests.test_friend_codes import SHARES, add, code_for, friends_of, net, rows  # noqa: F401
from tests.test_goals import on

OTHER = 'https://alice-home.example'          # another address of Alice's Headwind


@pytest.fixture
def two(net, monkeypatch):  # noqa: F811
    """net, where Alice's Headwind answers at OTHER too."""
    net.apps['alice-home.example'] = net.alice
    monkeypatch.setattr(shared_foods, 'sync_friend', lambda f: (0, None))
    return net


def token_of(app, name='Sam'):
    return on(app, lambda d: feed_tokens.create(name, SHARES)[0])


def ride(app, *ids):
    on(app, lambda d: ([d.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, riderId) "
                                  "VALUES (?, 'Loop', 'Ride', 'Ride', '2026-05-01T08:00:00Z', '2026-05-01T09:00:00', 1000, 100, 1)", [i]) for i in ids], d.commit()))


def link(app, url, token, name='Alice'):
    """A Friend row as from before anything stopped a second."""
    return on(app, lambda d: (d.execute('INSERT INTO Friend (name, url, token) VALUES (?,?,?)', [name, url, vault.seal(token)]).lastrowid, d.commit())[0])


def sync(app, fid):
    with app.app_context():
        return friends._do_ride_sync(fid)


def same_as(app):
    return [r['sameAs'] for r in rows(app, 'SELECT sameAs FROM Friend ORDER BY id')]


def at(code, url):
    """A code of Alice's that names another address of hers."""
    return feed_tokens.invite_code(url, feed_tokens.read_code(code)[2])


# ── Adding ──

@pytest.mark.parametrize('url', ['https://alice.example', OTHER])
def test_a_second_code_adds_no_second_friend_and_is_not_used_up(two, url):
    assert add(two.sam, code_for(two.alice)['code'], 'Al') is None
    code = at(code_for(two.alice)['code'], url)
    said = two.sam.test_client().post('/friends/probe', json={'code': code}).get_json()
    assert 'already your friend' in said['error'] and 'Al,' in said['error']                    # said at Connect, by the name they have here
    assert 'already your friend' in add(two.sam, code) and len(friends_of(two.sam)) == 1
    assert rows(two.alice, 'SELECT inviteUsedAt FROM FeedToken ORDER BY id DESC')[0]['inviteUsedAt'] is None
    was = friends_of(two.sam)[0]['token']
    two.sam.test_client().post('/friends/1/connection', data={'code': code})                    # as the message says
    now, = friends_of(two.sam)
    assert now['url'] == url and now['token'] != was


@pytest.mark.parametrize('url', ['https://alice.example', OTHER])
def test_nor_do_an_address_and_a_token(two, url):
    c = two.sam.test_client()
    first, second = token_of(two.alice), token_of(two.alice)
    c.post('/friends/add', data={'name': 'Al', 'url': 'https://alice.example', 'token': first})
    assert 'already your friend' in c.post('/friends/probe', json={'url': url, 'token': second}).get_json()['error']
    c.post('/friends/add', data={'name': 'Alice again', 'url': url, 'token': second})
    assert [f['name'] for f in friends_of(two.sam)] == ['Al']


def test_nor_does_the_app(two):
    from routes import api_v1
    two.sam.register_blueprint(api_v1.bp)
    assert add(two.sam, code_for(two.alice)['code']) is None
    code = at(code_for(two.alice)['code'], OTHER)
    for path in ('friends/probe', 'friends'):
        r = two.sam.test_client().post('/api/v1/' + path, json={'code': code, 'rider': 'Alice', 'name': 'Alice'})
        assert r.status_code == 502 and 'already your friend' in r.get_json()['error']
    assert len(friends_of(two.sam)) == 1


def test_a_different_friend_is_added(two):
    assert add(two.sam, code_for(two.alice)['code']) is None
    two.eve.config['APP_URL'] = 'https://eve.example'
    code = at(code_for(two.eve)['code'], 'https://eve.example')
    assert add(two.sam, code, 'Eve') is None and [f['name'] for f in friends_of(two.sam)] == ['Alice', 'Eve']


def test_an_edit_cant_make_two_of_one(two):
    assert add(two.sam, code_for(two.alice)['code']) is None
    bo = link(two.sam, 'https://bo.example', 'hwf_bo', 'Bo')
    code = at(code_for(two.alice)['code'], OTHER)
    two.sam.test_client().post(f'/friends/{bo}/connection', data={'code': code})
    assert friends_of(two.sam)[1]['url'] == 'https://bo.example'


def test_linking_in_a_challenge_renews_a_friend_who_is_here_already(two):
    fid = link(two.sam, 'https://alice.example', 'hwf_old')
    with two.sam.app_context():
        assert friends.link_friend('Alice', 'https://ALICE.example:443/', 'hwf_new') == fid
        assert friends.link_friend('Bo', 'https://bo.example', 'hwf_bo') != fid
    assert [f['token'] for f in friends_of(two.sam)] == ['hwf_new', 'hwf_bo']


@pytest.mark.parametrize('a, b, same', [
    ('https://sam.example', 'http://SAM.example/', True),
    ('https://sam.example', 'https://sam.example:443', True),
    ('http://192.0.2.1:5001', 'http://192.0.2.1:5002', False),             # two Headwinds on one server
    ('https://sam.example/one', 'https://sam.example/two', False),
    ('https://sam.example', 'https://alex.example', False),
    ('', '', False),
    ('https://sam.example:x', 'https://sam.example:x', False),
])
def test_which_addresses_are_one(a, b, same):
    row = {'riderName': None, 'headwindId': None}
    assert same_friend._same({**row, 'url': a}, {**row, 'url': b}) is same


def test_another_athlete_of_the_same_headwind_is_not_the_same_friend():
    a, b = ({'url': 'https://sam.example', 'headwindId': 'a' * 32, 'riderName': n} for n in ('Sam', 'Kim'))
    assert not same_friend._same(a, b) and same_friend._same(a, {**b, 'riderName': 'sam'}) and same_friend._same(a, {**b, 'riderName': None})


def test_the_id_stays_and_only_a_code_shows_it(two):
    with two.alice.app_context():
        mine = same_friend.own_id(database.get_db())
        assert same_friend.clean(mine) and same_friend.own_id(database.get_db()) == mine
    with two.eve.app_context():
        assert same_friend.own_id(database.get_db()) != mine
    assert [same_friend.clean(x) for x in (None, 5, 'x' * 32, mine + '0')] == [None] * 4
    assert two.alice.test_client().get('/api/riders').status_code == 403


# ── Whose activities ──

def rename(app, name):
    on(app, lambda d: (d.execute('UPDATE Rider SET name=? WHERE id=1', [name]), d.commit()))


def followed(app):
    return [r['riderName'] for r in rows(app, 'SELECT riderName FROM Friend ORDER BY id')]


def test_a_friend_who_changes_their_name_still_syncs(two):
    code = code_for(two.alice)['code']
    two.sam.test_client().post('/friends/add', data={'name': 'Al', 'code': code, 'riderName': 'Alice'})      # as an app still sends it
    assert followed(two.sam) == [None]
    old = link(two.eve, 'https://alice.example', token_of(two.alice))
    on(two.eve, lambda d: (d.execute("UPDATE Friend SET riderName='Alice'"), d.commit()))                     # from before
    assert sync(two.eve, old) == (0, None) and followed(two.eve) == [None]
    rename(two.alice, 'Alicia')
    ride(two.alice, 'garmin_1')
    assert sync(two.sam, 1) == (1, None) and sync(two.eve, old) == (1, None)
    two.sam.test_client().post('/friends/1/connection', data={'code': at(code_for(two.alice)['code'], OTHER)})
    assert friends_of(two.sam)[0]['url'] == OTHER


def test_an_edit_refuses_someone_elses_headwind(two):
    fid = link(two.sam, 'https://alice.example', token_of(two.alice))
    sync(two.sam, fid)
    two.sam.test_client().post(f'/friends/{fid}/connection', data={'code': at(code_for(two.eve)['code'], 'https://eve.example')})
    assert friends_of(two.sam)[0]['url'] == 'https://alice.example'


def test_an_older_headwind_with_several_athletes_is_followed_by_name(two, monkeypatch):
    several = [{'id': 1, 'name': 'Sam', 'isDefault': 1}, {'id': 2, 'name': 'Kim', 'isDefault': 0}]
    monkeypatch.setattr(friends, 'probe_riders', lambda url, token: (several, None))
    two.sam.test_client().post('/friends/add', data={'name': 'Kim', 'url': 'https://old.example', 'token': 'hwf_kim', 'riderName': 'Kim'})
    assert followed(two.sam) == ['Kim']
    assert friends._follow([several[1]], 'Kim') == 'Kim'               # a code that shares only an athlete who isn't its default


# ── Here twice already ──

def test_two_links_are_found_by_the_sync_and_combined(two):
    ride(two.alice, *(f'garmin_{i}' for i in range(3)))
    one, second = link(two.sam, 'https://alice.example', token_of(two.alice)), link(two.sam, OTHER, token_of(two.alice), 'Alice (home)')
    bo = link(two.sam, 'https://bo.example', 'hwf_bo', 'Bo')
    page = two.sam.test_client()
    assert sync(two.sam, one) == (3, None) and same_as(two.sam) == [None] * 3
    assert sync(two.sam, second) == (3, None) and same_as(two.sam) == [None, one, None]

    def set_up(d):
        d.execute("INSERT INTO Challenge (uid, riderId, name, metric, sport, joined, viaFriendId) VALUES ('c1', 1, 'Race', 'distance', 'all', 1, ?)", [second])
        d.execute('UPDATE FeedToken SET friendId=?', [one])
        for f in (one, second):
            d.execute('INSERT INTO ChallengeMember (challengeId, friendId) VALUES (1, ?)', [f])
            d.execute("INSERT INTO SharedFood (friendId, origin, kind, key, name) VALUES (?, 'x', 'custom', 'oats', 'Oats')", [f])
        # a segment only the link that goes had sent, with a time of ours
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, friendId, sourceSegId) VALUES (5, 'Hill', 1, 1, 2, 2, ?, 9)", [one])
        d.execute("INSERT INTO SegmentSource (friendId, sourceSegId, segmentId, startLat, startLng, endLat, endLng, family) VALUES (?, 9, 5, 1, 1, 2, 2, 'ride')", [one])
        # and one that Sam deleted
        d.execute("INSERT INTO SegmentDeletedSource (friendId, sourceSegId, deletedId, startLat, startLng, endLat, endLng, family) VALUES (?, 8, 1, 3, 3, 4, 4, 'ride')", [one])
        d.commit()
    on(two.sam, set_up)
    assert [f['id'] for f in on(two.sam, same_friend.groups)[0]] == [second, one]                # the one a challenge came by
    page.post(f'/friends/{bo}/combine')
    assert len(friends_of(two.sam)) == 3                                                         # Bo is nobody else
    page.post(f'/friends/{one}/combine')
    assert [(f['name'], f['url']) for f in friends_of(two.sam)] == [('Alice (home)', OTHER), ('Bo', 'https://bo.example')]
    assert same_as(two.sam) == [None, None]
    assert [r['id'] for r in rows(two.sam, 'SELECT id FROM Activity ORDER BY id')] == [f'f{second}_garmin_{i}' for i in range(3)]
    assert rows(two.sam, 'SELECT viaFriendId, joined FROM Challenge') == [{'viaFriendId': second, 'joined': 1}]
    assert rows(two.sam, 'SELECT friendId FROM ChallengeMember') == [{'friendId': second}]
    assert rows(two.sam, 'SELECT friendId, sourceSegId FROM Segment') == [{'friendId': second, 'sourceSegId': 9}]
    assert rows(two.sam, 'SELECT friendId FROM SegmentSource') == rows(two.sam, 'SELECT friendId FROM SharedFood') \
        == rows(two.sam, 'SELECT friendId FROM SegmentDeletedSource') == [{'friendId': second}]
    assert len(rows(two.sam, 'SELECT id FROM Rider')) == 2                                       # Sam and one Alice


def test_not_while_one_of_them_syncs(two, monkeypatch):
    one, second = link(two.sam, 'https://alice.example', 'hwf_a'), link(two.sam, 'https://alice.example', 'hwf_b')
    on(two.sam, lambda d: (same_friend.mark(d), d.commit()))
    monkeypatch.setattr(friends, 'syncing_now', lambda d: {second})
    two.sam.test_client().post(f'/friends/{one}/combine')
    assert len(friends_of(two.sam)) == 2


def _older(monkeypatch):
    """Alice's Headwind from before it sent an id."""
    monkeypatch.setattr(same_friend, 'own_id', lambda d: None)


def test_an_older_headwind_is_known_by_its_activities(two, monkeypatch):
    _older(monkeypatch)
    ride(two.alice, *(f'garmin_{i}' for i in range(6)))
    one, second = link(two.sam, 'https://alice.example', token_of(two.alice)), link(two.sam, OTHER, token_of(two.alice))
    sync(two.sam, one), sync(two.sam, second)
    assert rows(two.sam, 'SELECT headwindId FROM Friend') == [{'headwindId': None}] * 2 and same_as(two.sam) == [None, one]


def test_a_few_files_in_common_make_nobody_the_same(two, monkeypatch):
    _older(monkeypatch)
    ride(two.alice, *(f'imp_{i}' for i in range(12)))
    ride(two.eve, *(f'imp_{i}' for i in range(6)), *(f'garmin_{i}' for i in range(6)))
    for url, app in (('https://alice.example', two.alice), ('https://eve.example', two.eve)):
        sync(two.sam, link(two.sam, url, token_of(app)))
    assert same_as(two.sam) == [None, None]


def test_a_name_alone_makes_nobody_the_same(two):
    ride(two.alice, *(f'garmin_{i}' for i in range(6)))
    ride(two.eve, *(f'garmin_{i}' for i in range(10, 16)))
    on(two.eve, lambda d: (d.execute("UPDATE Rider SET name='Alice'"), d.commit()))
    for url, app in (('https://alice.example', two.alice), ('https://eve.example', two.eve)):
        c = two.sam.test_client()
        c.post('/friends/add', data={'name': 'Alice', 'url': url, 'token': token_of(app), 'riderName': 'Alice'})
        sync(two.sam, len(friends_of(two.sam)))
    assert [f['name'] for f in friends_of(two.sam)] == ['Alice', 'Alice'] and same_as(two.sam) == [None, None]


def test_removing_one_of_them_ends_it(two):
    link(two.sam, 'https://alice.example', 'hwf_a')
    second = link(two.sam, 'https://alice.example', 'hwf_b')
    on(two.sam, lambda d: (same_friend.mark(d), d.commit()))
    assert same_as(two.sam) == [None, 1]
    two.sam.test_client().post('/friends/1/delete')
    assert rows(two.sam, 'SELECT id, sameAs FROM Friend') == [{'id': second, 'sameAs': None}]
