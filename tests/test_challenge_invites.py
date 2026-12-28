"""A friend in a challenge invites a friend of theirs, when the one who started it allows it (services/challenge_invites.py). Four throwaway
Headwinds: Alice starts the challenge, Tom and Sam are in it, and Carol is a friend of Tom's and Sam's but not of Alice's. HTTP between them goes to
their test clients, and each one's queue is run as its worker would. No network."""
import io
import json
import sqlite3
import threading
from datetime import date, timedelta

import pytest
from werkzeug.datastructures import MultiDict

import database
from routes import friends
from services import challenge_invites as invites
from services import challenges, connect, feed_tokens, goal_news, jobs, nudge, peer_http
from tests import test_segment_race as race
from tests import test_trail as trails
from tests.test_goals import client, on, ride      # noqa: F401  (fixture)
from tests.test_segment_race import make_app

DAY = date.today()
THREAD = threading.Thread           # client's fixture swaps it for one that never starts, everywhere
FORM = {'metric': 'climb', 'sport': 'ride', 'startDate': (DAY - timedelta(20)).isoformat(), 'endDate': (DAY + timedelta(20)).isoformat(),
        'name': 'Hills', 'friendsInvite': '1'}
NAMES = ('Alice', 'Tom', 'Sam', 'Carol')


def link(net, a, b):
    """a and b follow each other, each code tied to who holds it."""
    for me, other in ((a, b), (b, a)):
        def go(d):
            tid = d.execute('INSERT INTO FeedToken (name, tokenHash) VALUES (?,?)', [other, feed_tokens._hash(f'hwf_{me}-for-{other}')]).lastrowid
            fid = d.execute('INSERT INTO Friend (name, url, token) VALUES (?,?,?)',
                            [other, f'https://{other.lower()}.example', f'hwf_{other}-for-{me}']).lastrowid
            feed_tokens.belongs_to(d, tid, fid)
        on(net[me], go)


class Net(dict):
    sent, down, old, lose_nudges = (), (), (), False


@pytest.fixture
def net(tmp_path, monkeypatch):
    from services import shared_foods
    monkeypatch.setattr(nudge, 'SETTLE', 0)
    monkeypatch.setattr(shared_foods, 'sync_friend', lambda friend: (0, None))
    apps = Net((n, make_app(tmp_path / f'{n}.db', n)) for n in NAMES)
    apps.sent, apps.down, apps.old = [], set(), set()
    monkeypatch.setattr(goal_news, '_send', lambda *a: apps.told.append(a))
    apps.told = []

    def get(url, headers, timeout, public_only=False):
        host, path = url.split('://', 1)[1].split('/', 1)
        name = host.split('.')[0].title()
        if name in apps.down:
            raise OSError('offline')
        r = apps[name].test_client().get('/' + path, headers=headers)
        if r.status_code != 200:
            raise OSError(f'HTTP {r.status_code}')
        return io.BytesIO(r.data)

    def post(url, headers, payload, timeout=15, public_only=False):
        host, path = url.split('://', 1)[1].split('/', 1)
        name = host.split('.')[0].title()
        if path == 'api/nudge' and apps.lose_nudges:
            raise OSError('lost')
        apps.sent.append((name, '/' + path, json.loads(json.dumps(payload))))
        if name in apps.down:
            raise OSError('offline')
        if name in apps.old and path == 'api/challenge-invite':
            return 404, {}
        r = apps[name].test_client().post('/' + path, json=payload, headers=headers)
        return r.status_code, r.get_json(silent=True) or {}
    monkeypatch.setattr(friends, 'open_peer', get)
    monkeypatch.setattr(peer_http, 'post_peer', post)
    for a, b in (('Alice', 'Tom'), ('Alice', 'Sam'), ('Tom', 'Carol'), ('Sam', 'Carol')):
        link(apps, a, b)
    return apps


def work(net):
    """Run every queue until all are empty, which they must be soon."""
    for _ in range(12):
        if not sum(jobs.run_queued(a) for a in net.values()):
            return
    raise AssertionError('the queues never empty')


def fid(app, name):
    return on(app, lambda d: d.execute('SELECT id FROM Friend WHERE name=?', [name]).fetchone()[0])


def sync(net, me, other):
    return on(net[me], lambda d: friends._do_ride_sync(fid(net[me], other)))


def timed(net, rounds=1):
    """The timed sync of everyone, by everyone."""
    for _ in range(rounds):
        for me in net:
            for f in on(net[me], lambda d: [r[0] for r in d.execute('SELECT id FROM Friend')]):
                on(net[me], lambda d: friends._do_ride_sync(f))


def one(app, sql, args=()):
    r = on(app, lambda d: d.execute(sql, args).fetchone())
    return r[0] if r else None


def cid(app):
    return one(app, 'SELECT id FROM Challenge')


def card(app):
    return next(iter(on(app, lambda d: challenges.challenges(d, 1))), None)


def begin(net, members=('Tom', 'Sam'), **form):
    """Alice's challenge with friends' invitations allowed, `members` in it."""
    def go(d):
        ids = [r[0] for r in d.execute(f"SELECT id FROM FeedToken WHERE name IN ({','.join('?' * len(members))})", members)]
        return challenges.start_challenge(d, 1, MultiDict([*({**FORM, **form}).items(), *(('tokens', str(i)) for i in ids)]))
    assert on(net['Alice'], go) is None
    enter(net, members)


def enter(net, members):
    work(net)
    for m in members:
        on(net[m], lambda d: challenges.set_joined(d, d.execute('SELECT id FROM Challenge').fetchone()[0], True))
        work(net)
    timed(net)
    work(net)
    net.sent.clear()


def invite(net, me='Tom', *who):
    app = net[me]
    ids = {fid(app, w) for w in who or ('Carol',)}
    return on(app, lambda d: invites.invite(d, cid(app), 1, ids))


def accept(net, me='Carol'):
    return on(net[me], lambda d: invites.accept(d, cid(net[me]), 1, f'https://{me.lower()}.example'))


def answer(net, yes=True):
    def go(d):
        rid = connect.waiting(d)[0]['id']
        return connect.approve(d, rid, 'https://alice.example', 'Alice') if yes else connect.decline(d, rid)
    return on(net['Alice'], go)


def switch_off(net):
    a = net['Alice']
    form = MultiDict([(k, v) for k, v in FORM.items() if k != 'friendsInvite'] + [('tokens', str(r)) for r in on(
        a, lambda d: [t[0] for t in d.execute('SELECT tokenId FROM ChallengeInvite')])])
    assert on(a, lambda d: challenges.edit_challenge(d, cid(a), 1, form)) is None


def standing(app):
    return sorted(s['name'] for s in card(app)['standings'])


def note(app):
    """The card's friend_invite. The notices bar has the invitation while its card offers a yes (_challenge_invites.html, answer_buttons)."""
    c = card(app)
    i = c and c['friend_invite']
    asks = c and c['invitation'] and c['status'] != 'finished' and not (i and i['request'] and (i['request']['status'] in ('asked', 'declined') or not i['by']))
    bar = on(app, lambda d: invites.unanswered(d.execute(invites.waiting_sql('1')).fetchone()[0]))
    assert bar == ([(i['by'][0] if i and not i['invited'] else c['creator'], c['name'])] if asks else [])
    return i


def lines(net, me, reader, kind):
    r = net[me].test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': f'hwf_{me}-for-{reader}'})
    return [x for x in map(json.loads, r.get_data(as_text=True).splitlines()) if x['type'] == kind]


def raw(net, me, who, **body):
    """A POST to `me`'s Headwind with the code they gave `who`."""
    r = net[me].test_client().post('/api/challenge-invite', json=body, headers={'X-Feed-Token': f'hwf_{me}-for-{who}'})
    return r.status_code, r.get_json(silent=True) or {}


# ── All the way ──

def finished_well(net):
    """Carol is in it, linked with Alice, and everyone's Headwind agrees."""
    alice, tom, carol = net['Alice'], net['Tom'], net['Carol']
    sync(net, 'Carol', 'Sam')                                              # as her timed sync would: his line says he's in it
    assert card(carol)['joined'] and note(carol) is None
    assert one(carol, "SELECT f.name FROM Challenge c JOIN Friend f ON f.id = c.viaFriendId") == 'Alice'
    assert standing(alice) == ['Alice', 'Carol', 'Sam', 'Tom']
    assert {'Carol', 'Tom'} <= set(standing(tom))
    assert card(carol)['others'] == []                                    # Alice's `people` reached her: Tom and Sam are her friends
    assert one(carol, 'SELECT COUNT(*) FROM ChallengePerson') == 2
    assert [(p['name'], p['by'], p['status']) for p in card(alice)['invited_by_friends']] == [('Carol', 'Tom', 'joined')]
    assert card(tom)['inviting']['sent'] == []
    assert one(alice, "SELECT COUNT(*) FROM ChallengeInvite i JOIN FeedToken t ON t.id = i.tokenId WHERE t.name='Carol'") == 1
    # Alice's edit reaches her
    on(alice, lambda d: d.execute("UPDATE Challenge SET name='Renamed'"))
    sync(net, 'Carol', 'Alice')
    assert card(carol)['name'] == 'Renamed'


@pytest.mark.parametrize('nudged', [True, False])
def test_a_friend_of_a_friend_joins_by_linking_with_the_starter(net, nudged):
    """With nudges, and with none arriving: the timed syncs bring it all."""
    begin(net)
    net.lose_nudges = not nudged

    def settle():
        work(net)
        if not nudged:
            timed(net)
            work(net)
    carol, alice, tom = net['Carol'], net['Alice'], net['Tom']
    assert [f['name'] for f in card(tom)['inviting']['friends']] == ['Carol']
    err, notice = invite(net)
    assert err is None and notice.startswith('Invited Carol.')
    assert [(p['name'], p['by'], p['status']) for p in card(alice)['invited_by_friends']] == [('Carol', 'Tom', 'open')]
    settle()
    assert note(carol) == {'by': ['Tom'], 'starter': 'Alice', 'linked': False, 'invited': False, 'request': None}
    assert 'Carol' not in standing(tom)
    # Nobody has an address or a code yet: Carol doesn't know Alice's, nor Alice hers
    everything = lambda app: ''.join(str(tuple(r)) for t in ('Challenge', 'ChallengeInvitation', 'ConnectRequest', 'ChallengePerson')     # noqa: E731
                                     for r in on(app, lambda d: d.execute(f'SELECT * FROM {t}').fetchall()))
    assert 'alice.example' not in everything(carol) and 'carol.example' not in everything(alice)
    err, notice = accept(net)
    assert err is None and 'through Tom' in notice
    assert note(carol)['request']['status'] == 'asked' and not card(carol)['joined']
    assert accept(net)[0].startswith('You already accepted')
    settle()
    assert [(w['name'], w['via'], w['url'], w['joining']) for w in on(alice, connect.waiting)] == [('Carol', 'Tom', 'https://carol.example', 1)]
    assert card(tom)['inviting']['sent'][0]['status'] == 'asked'
    # The code that went through Tom reads nothing, before the yes and after
    code = feed_tokens.parse_share_code(one(tom, "SELECT shareCode FROM ConnectRequest WHERE kind='relay'"))[1]

    def reads():
        return carol.test_client().get('/api/feed', headers={'X-Feed-Token': code}).status_code
    assert reads() == 403
    assert answer(net) == (None, 'Carol')
    assert card(carol)['joined']
    assert reads() == 403
    settle()
    if not nudged:
        settle()
    finished_well(net)
    assert one(tom, "SELECT COUNT(*) FROM ConnectRequest") == 0
    assert one(carol, "SELECT COUNT(*) FROM FeedToken WHERE pending=1") == 0
    told = [(t[0], t[1]) for t in net.told]
    assert ('Tom invites you to Hills', 'Alice started it, and you are not linked with them. If you accept, Headwind also asks Alice to link '
                                        'with you. The link shares your activities and segments with each other.') in told
    assert [t for t, _ in told].count('Carol wants to join Hills') == 1 and len(told) == 2


def test_someone_linked_with_the_starter_is_in_at_once(net):
    link(net, 'Alice', 'Carol')
    begin(net)
    work(net)
    assert cid(net['Carol']) is None                                    # Alice hasn't invited her
    assert invite(net)[0] is None
    work(net)
    assert note(net['Carol'])['linked'] and note(net['Carol'])['starter'] == 'Alice'
    assert [(t[0], t[1]) for t in net.told] == [('Tom invites you to Hills', 'Alice started it.')]
    assert accept(net) == (None, 'You are now in Hills.')
    work(net)
    timed(net)
    finished_well(net)
    assert one(net['Carol'], 'SELECT COUNT(*) FROM Friend') == 3        # no second Alice
    assert not [p for _, p, _ in net.sent if p.startswith('/api/connect')]


def test_the_keys_say_who_the_starter_is_and_nothing_else(net):
    link(net, 'Alice', 'Carol')
    begin(net)
    invite(net)
    line = next(x for x in lines(net, 'Tom', 'Carol', 'challenge'))
    keys = line['invite']['keys']
    assert len(keys) == invites.PAD and len(set(keys)) == invites.PAD   # three codes among random ones
    tom = net['Tom']
    fake = {'rid': line['invite']['rid'], 'keys': json.dumps(['a' * 32])}
    assert on(net['Carol'], lambda d: invites._starter(d, fake)) is None
    assert on(net['Carol'], lambda d: invites._starter(d, {'rid': 'b' * 24, 'keys': json.dumps(keys)})) is None     # another invitation's
    assert 'invite' not in lines(net, 'Tom', 'Alice', 'challenge')[0]
    assert one(tom, "SELECT COUNT(*) FROM ChallengeInvitation WHERE kind='out'") == 1


@pytest.mark.parametrize('linked', [False, True])
def test_switched_off_after_inviting(net, linked):
    """New ones stop, on Tom's page and on Alice's Headwind; the one sent can be accepted."""
    if linked:
        link(net, 'Alice', 'Carol')
    link(net, 'Tom', 'Sam')
    begin(net, members=('Tom',))
    invite(net)
    switch_off(net)
    # Tom's hasn't heard yet: Alice's refuses
    assert invite(net, 'Tom', 'Sam')[0] == 'The friend who started the challenge does not permit other athletes to invite friends now.'
    assert one(net['Tom'], "SELECT COUNT(*) FROM ChallengeInvitation WHERE name='Sam'") == 0
    work(net)
    assert card(net['Tom'])['inviting']['can'] is False
    assert invite(net, 'Tom', 'Sam')[0].startswith('You can invite friends to')
    timed(net)
    assert accept(net)[0] is None
    work(net)
    if not linked:
        assert answer(net)[0] is None
    work(net)
    timed(net)
    assert standing(net['Alice']) == ['Alice', 'Carol', 'Tom']


def test_segment_race_all_the_way(net):
    on(net['Alice'], lambda d: race.add_segment(d))
    for app in net.values():
        on(app, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    assert race.start(net['Alice'], [1], tokens=[1], startDate=FORM['startDate'], endDate=FORM['endDate'], friendsInvite='1') is None
    enter(net, ('Tom',))
    assert invite(net)[0] is None
    work(net)
    assert [s['name'] for s in card(net['Carol'])['race']['segments']] == ['Hill']
    assert accept(net)[0] is None
    work(net)
    assert answer(net)[0] is None
    work(net)
    timed(net)
    assert sorted(o['name'] for o in card(net['Alice'])['race']['overall']) == ['Alice', 'Carol', 'Tom']


def test_a_race_wholly_in_a_privacy_zone_cant_be_passed_on(net, monkeypatch):
    on(net['Alice'], lambda d: race.add_segment(d))
    assert race.start(net['Alice'], [1], tokens=[1], startDate=FORM['startDate'], endDate=FORM['endDate'], friendsInvite='1') is None
    enter(net, ('Tom',))
    monkeypatch.setattr(challenges.segment_race, 'line_segments', lambda *a: [])
    assert 'privacy zones' in invite(net)[0]


def test_trail_all_the_way(net):
    assert trails.start(net['Alice'], tokens=[1], friendsInvite='1') is None
    enter(net, ('Tom',))
    assert invite(net)[0] is None
    work(net)
    assert card(net['Carol'])['trail']['name'] == 'Lakes Way' and card(net['Carol'])['invitation']
    assert accept(net)[0] is None
    work(net)
    assert answer(net)[0] is None
    work(net)
    timed(net)
    assert sorted(o['name'] for o in card(net['Alice'])['trail']['riders']) == ['Alice', 'Carol', 'Tom']


# ── The answers no ──

def test_the_starter_says_no(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    answer(net, yes=False)
    work(net)
    timed(net)
    carol = net['Carol']
    assert note(carol)['request']['status'] == 'declined' and not card(carol)['joined']
    assert accept(net)[0] == 'Alice did not accept the link, thus you cannot join this challenge.'
    assert one(carol, "SELECT COUNT(*) FROM FeedToken WHERE name='Alice'") == 0
    assert card(net['Tom'])['inviting']['sent'][0]['status'] == 'declined'      # which doesn't say whose no it was
    assert card(net['Alice'])['invited_by_friends'][0]['status'] == 'declined'
    assert one(net['Alice'], 'SELECT COUNT(*) FROM Friend') == 2
    on(carol, lambda d: challenges.set_joined(d, cid(carol), False))              # Remove it
    work(net)
    timed(net)
    assert cid(carol) is None


def test_not_this_time(net):
    begin(net)
    invite(net)
    work(net)
    carol = net['Carol']
    on(carol, lambda d: challenges.set_joined(d, cid(carol), False))
    assert card(carol) is None
    work(net)
    assert card(net['Tom'])['inviting']['sent'][0]['status'] == 'declined'
    assert card(net['Tom'])['inviting']['friends'] == []                   # no asking again
    timed(net, 2)
    assert cid(carol) is None and card(net['Alice'])['invited_by_friends'] == []


def test_a_yes_withdrawn_is_an_invitation_again(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    carol = net['Carol']
    on(carol, lambda d: connect.withdraw(d, note(carol)['request']['id']))
    assert note(carol)['request'] is None
    err, _ = answer(net)                                                     # Alice hasn't heard
    assert err == 'Carol withdrew the request.'
    assert card(net['Alice'])['invited_by_friends'][0]['status'] == 'open'
    assert one(net['Alice'], "SELECT COUNT(*) FROM ChallengeInvite") == 2 and one(net['Alice'], 'SELECT COUNT(*) FROM FeedToken') == 2
    work(net)
    timed(net)
    assert on(net['Alice'], connect.waiting) == []
    assert accept(net)[0] is None
    work(net)
    assert answer(net)[0] is None
    work(net)
    timed(net)
    assert 'Carol' in standing(net['Alice'])


def test_withdrawn_before_the_starter_heard_goes_from_their_list(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    on(net['Carol'], lambda d: connect.withdraw(d, note(net['Carol'])['request']['id']))
    work(net)
    sync(net, 'Alice', 'Tom')
    assert on(net['Alice'], connect.waiting) == []


def test_the_waiting_code_revoked_on_the_friends_page(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    carol = net['Carol']
    on(carol, lambda d: connect.forget_token(d, d.execute('SELECT id FROM FeedToken WHERE pending=1').fetchone()[0]))
    assert note(carol)['request'] is None and note(carol)['by'] == ['Tom']


# ── Two who invite ──

def test_two_friends_make_one_invitation(net):
    begin(net)
    invite(net, 'Tom')
    invite(net, 'Sam')
    work(net)
    carol = net['Carol']
    assert one(carol, 'SELECT COUNT(*) FROM Challenge') == 1 and sorted(note(carol)['by']) == ['Sam', 'Tom']
    assert len(net.told) == 1
    first = note(carol)['by'][0]
    net.down.add(first)                                                       # the first can't pass it on: the other does
    assert accept(net)[0] is None
    net.down.clear()
    work(net)
    timed(net)
    assert [w['via'] for w in on(net['Alice'], connect.waiting)] == [{'Tom': 'Sam', 'Sam': 'Tom'}[first]]
    answer(net)
    work(net)
    timed(net, 2)
    assert [p['status'] for p in card(net['Alice'])['invited_by_friends']] == ['joined']      # the other's place is free again
    assert card(net['Tom'])['inviting']['sent'] == card(net['Sam'])['inviting']['sent'] == []


def test_turning_down_tells_both(net):
    begin(net)
    invite(net, 'Tom')
    invite(net, 'Sam')
    work(net)
    on(net['Carol'], lambda d: challenges.set_joined(d, cid(net['Carol']), False))
    work(net)
    assert [card(net[n])['inviting']['sent'][0]['status'] for n in ('Tom', 'Sam')] == ['declined'] * 2


def test_another_friend_can_ask_after_a_no(net):
    begin(net)
    invite(net, 'Tom')
    work(net)
    on(net['Carol'], lambda d: challenges.set_joined(d, cid(net['Carol']), False))
    invite(net, 'Sam')
    work(net)
    assert note(net['Carol'])['by'] == ['Sam'] and len(net.told) == 2


@pytest.mark.parametrize('starter_first', [True, False])
def test_the_starter_invites_too(net, starter_first):
    """One invitation, joined as the starter's; and when Alice takes hers back, Tom's still stands."""
    link(net, 'Alice', 'Carol')
    begin(net)
    alice, carol = net['Alice'], net['Carol']

    def alice_invites():
        on(alice, lambda d: d.execute("INSERT INTO ChallengeInvite SELECT ?, id FROM FeedToken WHERE name='Carol'", [cid(alice)]))
        sync(net, 'Carol', 'Alice')
    for step in (alice_invites, lambda: invite(net))[::1 if starter_first else -1]:
        step()
        work(net)
    n = note(carol)
    assert one(carol, 'SELECT COUNT(*) FROM Challenge') == 1 and n['invited'] and n['by'] == ['Tom']
    assert len(net.told) == (0 if starter_first else 1)
    assert not on(carol, lambda d: invites.by_a_friend(d, cid(carol)))
    on(alice, lambda d: d.execute("DELETE FROM ChallengeInvite WHERE tokenId=(SELECT id FROM FeedToken WHERE name='Carol')"))
    sync(net, 'Carol', 'Alice')
    assert note(carol)['invited'] is False and note(carol)['linked']
    alice_invites()
    on(carol, lambda d: challenges.set_joined(d, cid(carol), True))
    work(net)
    timed(net, 2)
    assert card(carol)['joined'] and 'Carol' in standing(alice)
    assert card(net['Tom'])['inviting']['sent'] == [] and card(alice)['invited_by_friends'] == []


def test_linked_with_the_starter_since_the_invitation(net):
    """The invitation says they aren't linked. The yes doesn't make a second link: the challenge goes to the code Carol has."""
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    link(net, 'Alice', 'Carol')
    assert answer(net) == (None, 'Carol')
    assert one(net['Alice'], "SELECT COUNT(*) FROM Friend WHERE name='Carol'") == 1
    work(net)
    timed(net)
    carol = net['Carol']
    assert note(carol)['invited'] and note(carol)['request'] is None
    assert one(carol, 'SELECT COUNT(*) FROM FeedToken WHERE pending=1') == 0
    on(carol, lambda d: challenges.set_joined(d, cid(carol), True))
    work(net)
    timed(net)
    assert 'Carol' in standing(net['Alice'])


def test_linked_already_with_a_code_that_shares_no_activities(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    link(net, 'Alice', 'Carol')
    on(net['Alice'], lambda d: d.execute("UPDATE FeedToken SET shareActivities=0 WHERE name='Carol'"))
    assert 'select Activities' in answer(net)[0]
    assert len(on(net['Alice'], connect.waiting)) == 1


# ── The inviter leaves, or is removed ──

def leave(net, who):
    on(net[who], lambda d: challenges.set_joined(d, cid(net[who]), False))


def remove(net, me, other):
    """What removing a friend on the Friends page does to challenges."""
    def go(d):
        f = d.execute('SELECT id FROM Friend WHERE name=?', [other]).fetchone()[0]
        feed_tokens.forget_friend(d, f)
        challenges.forget_friend(d, f)
        d.execute('DELETE FROM Friend WHERE id=?', [f])
    on(net[me], go)


def test_the_inviter_leaves_before_the_yes(net):
    link(net, 'Alice', 'Carol')
    begin(net)
    invite(net)
    work(net)
    leave(net, 'Tom')
    work(net)
    assert cid(net['Carol']) is None                                          # nudged: the invitation is gone from her page
    assert card(net['Alice'])['invited_by_friends'] == []


def test_accepting_before_hearing_the_inviter_left(net):
    begin(net)
    invite(net)
    work(net)
    leave(net, 'Tom')
    assert accept(net) == (invites.GONE, None)
    assert one(net['Carol'], 'SELECT COUNT(*) FROM FeedToken') == 2              # and no code left lying about


def test_a_linked_yes_after_the_starter_heard_the_inviter_left(net):
    link(net, 'Alice', 'Carol')
    begin(net)
    invite(net)
    work(net)
    leave(net, 'Tom')
    sync(net, 'Alice', 'Tom')
    assert accept(net) == (invites.GONE, None)


@pytest.mark.parametrize('how', ['leaves', 'removed by the starter', 'removed by the invited', 'removes the invited'])
@pytest.mark.parametrize('heard', [True, False])
def test_the_inviter_goes_after_the_yes(net, how, heard):
    """Alice can still answer Carol: they need Tom no more. Heard: her Headwind has the request before Tom goes."""
    begin(net)
    invite(net)
    work(net)
    accept(net)
    if heard or how == 'removed by the starter':
        work(net)
    if how == 'leaves':
        leave(net, 'Tom')
    else:
        remove(net, *{'removed by the starter': ('Alice', 'Tom'), 'removed by the invited': ('Carol', 'Tom'), 'removes the invited': ('Tom', 'Carol')}[how])
    work(net)
    timed(net)
    assert [w['via'] for w in on(net['Alice'], connect.waiting)] == ['Tom']
    assert note(net['Carol'])['request']['status'] == 'asked'
    assert answer(net)[0] is None
    work(net)
    timed(net)
    assert 'Carol' in standing(net['Alice']) and card(net['Carol'])['joined']
    assert card(net['Alice'])['invited_by_friends'][0]['by'] == 'Tom'


@pytest.mark.parametrize('who', [('Alice', 'Tom'), ('Carol', 'Tom'), ('Tom', 'Carol'), ('Tom', 'Alice')])
def test_the_inviter_is_removed_before_the_yes(net, who):
    link(net, 'Alice', 'Carol')
    begin(net)
    invite(net)
    work(net)
    remove(net, *who)
    work(net)
    timed(net, 2)
    carol = net['Carol']
    if who == ('Alice', 'Tom'):                                                # Tom doesn't know: Alice's Headwind refuses
        assert accept(net) == (invites.GONE, None)
    else:
        assert cid(carol) is None
        # When Carol drops Tom, or Tom drops Alice, no Headwind can tell Alice's: hers says "no answer yet", and nobody has it to accept
        left = [p['status'] for p in card(net['Alice'])['invited_by_friends']]
        assert left == ([] if who == ('Tom', 'Carol') else ['open'])


# ── The challenge goes, or ends ──

def test_deleted_before_the_yes(net):
    begin(net)
    invite(net)
    work(net)
    on(net['Alice'], lambda d: challenges.delete_challenge(d, cid(net['Alice'])))
    work(net)
    assert accept(net) == (invites.GONE, None)                                    # Tom's has heard, Carol's hasn't
    timed(net, 2)
    assert cid(net['Carol']) is None
    assert all(one(a, 'SELECT COUNT(*) FROM ChallengeInvitation') == 0 for a in net.values())


def test_deleted_while_waiting(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    on(net['Alice'], lambda d: challenges.delete_challenge(d, cid(net['Alice'])))
    work(net)
    timed(net, 2)
    carol = net['Carol']
    assert on(net['Alice'], connect.waiting) == []
    assert note(carol)['request']['status'] == 'gone' and note(carol)['by'] == []
    assert one(carol, 'SELECT COUNT(*) FROM FeedToken WHERE pending=1') == 0
    on(carol, lambda d: challenges.set_joined(d, cid(carol), False))
    assert cid(carol) is None


def end(app, days=-1):
    on(app, lambda d: d.execute('UPDATE Challenge SET endDate=?', [(DAY + timedelta(days)).isoformat()]))


def test_ended(net):
    link(net, 'Tom', 'Sam')
    begin(net, members=('Tom',))
    invite(net)
    work(net)
    end(net['Alice'])
    assert invite(net, 'Tom', 'Sam')[0] == invites.ENDED                            # Tom's hasn't heard: Alice's says so
    timed(net, 2)
    assert card(net['Tom'])['inviting']['can'] is False
    assert accept(net) == (invites.ENDED, None)
    end(net['Alice'], 5)                                                             # she moves its end
    timed(net, 2)
    assert accept(net)[0] is None
    work(net)
    end(net['Alice'])
    timed(net, 2)
    assert answer(net)[0] is None                                                    # a request she has can still be answered
    assert card(net['Carol'])['joined']


# ── Refused ──

def test_an_ordinary_members_line_still_invites_nobody(net):
    begin(net)
    timed(net, 2)
    assert cid(net['Carol']) is None
    assert all('invite' not in x for x in lines(net, 'Tom', 'Carol', 'challenge'))


def test_the_switch_is_off_unless_ticked(net):
    begin(net, friendsInvite='')
    assert lines(net, 'Alice', 'Tom', 'challenge')[0]['friendsInvite'] is False
    assert card(net['Tom'])['inviting'] is None
    assert invite(net)[0].startswith('You can invite friends to')
    uid = one(net['Alice'], 'SELECT uid FROM Challenge')
    assert raw(net, 'Alice', 'Tom', action='invite', rid='a' * 24, uid=uid, name='Carol')[0] == 403


def test_only_the_starters_line_turns_the_switch_on(net):
    begin(net, friendsInvite='')
    line = lines(net, 'Alice', 'Tom', 'challenge')[0]
    for own in (False, True):
        on(net['Carol'], lambda d: challenges.store_from_friend(d, 1, {**line, 'own': True, 'friendsInvite': 1}, 1))     # not a bool
        assert one(net['Carol'], 'SELECT friendsInvite FROM Challenge') == 0
        on(net['Carol'], lambda d: challenges.store_from_friend(d, 2, {**line, 'own': own, 'friendsInvite': True}, 1))    # not the starter there
        assert one(net['Carol'], 'SELECT friendsInvite FROM Challenge') == 0


def test_what_alices_headwind_refuses(net):
    link(net, 'Alice', 'Carol')
    begin(net, members=('Tom',))
    uid = one(net['Alice'], 'SELECT uid FROM Challenge')
    ok = {'action': 'invite', 'rid': 'a' * 24, 'uid': uid, 'name': 'Carol'}

    def vouch(who='Tom', **kw):
        return raw(net, 'Alice', who, **{**ok, **kw})[0]
    assert vouch('Sam') == 404                                                       # not in it
    assert vouch(uid='f' * 16) == 404 and vouch(uid=5) == 404 and vouch(uid=None) == 404
    assert vouch(rid='zz') == 400 and vouch(rid=7) == 400 and vouch(name='') == 400 and vouch(name=[1]) == 400
    assert vouch(action='x') == 400 and vouch(action=['invite']) == 400
    assert net['Alice'].test_client().post('/api/challenge-invite', json=ok).status_code == 403
    assert net['Alice'].test_client().post('/api/challenge-invite', data='[]', content_type='application/json',
                                           headers={'X-Feed-Token': 'hwf_Alice-for-Tom'}).status_code == 400
    join = {'action': 'join', 'rid': 'a' * 24, 'uid': uid}
    assert raw(net, 'Alice', 'Carol', **join)[0] == 404                              # a made-up invitation
    assert vouch() == 200 and vouch() == 409
    assert raw(net, 'Alice', 'Carol', **{**join, 'uid': 'f' * 16})[0] == 404
    assert raw(net, 'Alice', 'Tom', **join)[0] == 404                                # the inviter's own
    assert raw(net, 'Alice', 'Carol', **join)[0] == 200 and raw(net, 'Alice', 'Carol', **join)[0] == 200      # sent again
    assert raw(net, 'Alice', 'Sam', **join)[0] == 404                                # used
    on(net['Alice'], lambda d: d.execute("UPDATE FeedToken SET shareActivities=0 WHERE name='Tom'"))
    assert vouch(rid='b' * 24) == 403


def test_a_made_up_join_line_is_ignored(net):
    begin(net)
    invite(net)
    alice = net['Alice']
    uid, rid = one(alice, 'SELECT uid FROM Challenge'), one(alice, 'SELECT rid FROM ChallengeInvitation')
    good = {'rid': 'c' * 24, 'invite': rid, 'uid': uid, 'code': feed_tokens.share_code('https://x.example', 'hwf_x')}
    tom, sam = fid(alice, 'Tom'), fid(alice, 'Sam')

    def store(friend=tom, **kw):
        return on(alice, lambda d: invites.store_join(d, friend, {**good, **kw}))
    assert store(invite='d' * 24) is store(friend=sam) is store(uid='f' * 16) is store(code='x') is store(rid=[1]) is store(code=None) is None
    assert on(alice, connect.waiting) == []
    assert store() == 'c' * 24 and store() == 'c' * 24
    assert len(on(alice, connect.waiting)) == 1


def test_what_toms_headwind_refuses(net):
    begin(net)
    invite(net)
    tom = net['Tom']
    rid, uid = one(tom, 'SELECT rid FROM ChallengeInvitation'), one(tom, 'SELECT uid FROM Challenge')
    good = {'action': 'accept', 'rid': rid, 'uid': uid, 'request': 'c' * 24, 'code': feed_tokens.share_code('https://carol.example', 'hwf_x')}
    assert raw(net, 'Tom', 'Alice', **good)[0] == 404                                 # not the one invited
    assert raw(net, 'Tom', 'Carol', **{**good, 'rid': 'e' * 24})[0] == 404
    assert raw(net, 'Tom', 'Carol', **{**good, 'code': 'x'})[0] == raw(net, 'Tom', 'Carol', **{**good, 'code': 5})[0] == 400
    assert raw(net, 'Tom', 'Carol', **{**good, 'request': None})[0] == 400
    assert raw(net, 'Tom', 'Alice', action='decline', rid=rid)[0] == 200
    assert card(tom)['inviting']['sent'][0]['status'] == 'open'                       # nor can anyone else turn it down
    assert raw(net, 'Tom', 'Carol', **good)[0] == 200


def test_a_malformed_invite_invites_nobody(net):
    begin(net)
    line = lines(net, 'Alice', 'Tom', 'challenge')[0]
    carol = net['Carol']
    for bad in (True, 'x', {}, {'rid': 'x'}, {'rid': 5, 'keys': []}, [1]):
        assert on(carol, lambda d: challenges.store_from_friend(d, 1, {**line, 'own': False, 'invite': bad}, 1)) is None
    assert cid(carol) is None
    on(carol, lambda d: challenges.store_from_friend(d, 1, {**line, 'own': False, 'invite': {'rid': 'a' * 24, 'keys': 'x'}}, 1))
    assert note(carol)['linked'] is False
    assert invites.listed({'rids': ['a' * 24, 5, 'x']}) == {'a' * 24} and invites.listed({'rids': 'x'}) == set()


def test_an_invite_to_our_own_challenge_or_one_were_in_does_nothing(net):
    begin(net)
    line = {**lines(net, 'Alice', 'Tom', 'challenge')[0], 'own': False, 'invite': {'rid': 'a' * 24, 'keys': []}, 'name': 'Hijacked'}
    for who in ('Alice', 'Sam'):
        on(net[who], lambda d: challenges.store_from_friend(d, 1, line, 1))
        assert one(net[who], 'SELECT COUNT(*) FROM ChallengeInvitation') == 0 and card(net[who])['name'] == 'Hills'


def test_nobody_else_can_claim_to_have_started_it(net):
    """The keys prove Alice did: Sam's Headwind saying `own` doesn't make him the starter on Carol's."""
    link(net, 'Alice', 'Carol')
    begin(net)
    invite(net)
    work(net)
    carol = net['Carol']
    line = {**lines(net, 'Alice', 'Tom', 'challenge')[0]}
    on(carol, lambda d: challenges.store_from_friend(d, fid(carol, 'Sam'), line, 1))
    assert one(carol, 'SELECT viaFriendId FROM Challenge') is None
    assert accept(net)[0] is None


def test_limits(net, monkeypatch):
    begin(net, members=('Tom',))
    uid = one(net['Alice'], 'SELECT uid FROM Challenge')

    def vouch(n):
        return raw(net, 'Alice', 'Tom', action='invite', rid=f'{n:024x}', uid=uid, name=f'P{n}')
    monkeypatch.setattr(invites, 'MAX_OPEN', 2)
    assert [vouch(n)[0] for n in range(3)] == [200, 200, 429]
    monkeypatch.setattr(invites, 'MAX_OPEN', 20)
    monkeypatch.setattr(challenges, 'MAX_PEOPLE', 4)                                  # Tom, and the two invited
    assert vouch(5)[0] == 200
    status, said = vouch(6)
    assert status == 409 and 'full: 4 people' in said['error']
    monkeypatch.setattr(invites, 'MAX_HELD', 1)
    line = {**lines(net, 'Alice', 'Tom', 'challenge')[0], 'own': False}
    got = [on(net['Carol'], lambda d: challenges.store_from_friend(d, 1, {**line, 'uid': u * 16, 'invite': {'rid': u * 24, 'keys': []}}, 1)) for u in 'ab']
    assert got == ['a' * 16, None]


def test_notifications_from_one_friend_are_limited(net, monkeypatch):
    begin(net)
    monkeypatch.setattr(invites, 'NEWS_A_DAY', 2)
    line = {**lines(net, 'Alice', 'Tom', 'challenge')[0], 'own': False}
    for u in 'abcd':
        on(net['Carol'], lambda d: challenges.store_from_friend(d, 1, {**line, 'uid': u * 16, 'invite': {'rid': u * 24, 'keys': []}}, 1))
    work(net)
    assert len(net.told) == 2


# ── Older and offline Headwinds ──

def test_an_older_starter(net):
    begin(net)
    net.old.add('Alice')
    assert invite(net) == ("Alice's Headwind is too old to accept an invitation from you for a different friend.", None)
    assert one(net['Tom'], 'SELECT COUNT(*) FROM ChallengeInvitation') == 0


def test_an_older_friend_invited(net):
    begin(net)
    net.old.add('Carol')
    err, notice = invite(net)
    assert notice is None and err == "Carol's Headwind is too old to show an invitation from a friend in a challenge."
    assert one(net['Alice'], 'SELECT COUNT(*) FROM ChallengeInvitation') == 0


@pytest.mark.parametrize('linked', [False, True])
def test_gone_back_to_an_older_one_before_the_yes(net, linked):
    if linked:
        link(net, 'Alice', 'Carol')
    begin(net)
    invite(net)
    work(net)
    net.old.add('Alice' if linked else 'Tom')
    err, _ = accept(net)
    assert err.startswith(("Alice's" if linked else "Tom's") + ' Headwind is too old') and not card(net['Carol'])['joined']


def test_offline(net):
    begin(net)
    net.down.add('Alice')
    assert invite(net) == ("Alice's Headwind did not reply. Try again later.", None)
    net.down = {'Carol'}
    err, notice = invite(net)
    assert err is None and "but their Headwind did not reply" in notice
    work(net)
    net.down = set()
    sync(net, 'Carol', 'Tom')
    assert note(net['Carol'])['by'] == ['Tom']
    net.down = {'Tom'}
    assert accept(net)[0] == "Tom's Headwind did not reply. Try again later."
    assert one(net['Carol'], 'SELECT COUNT(*) FROM FeedToken WHERE pending=1') == 0


def test_the_starter_answers_while_the_invited_is_offline(net):
    begin(net)
    invite(net)
    work(net)
    accept(net)
    work(net)
    net.down.add('Carol')
    assert "did not reply" in answer(net)[0]
    alice = net['Alice']
    assert len(on(alice, connect.waiting)) == 1 and one(alice, 'SELECT COUNT(*) FROM FeedToken') == 2 and one(alice, 'SELECT COUNT(*) FROM ChallengeInvite') == 2
    net.down.clear()
    assert answer(net)[0] is None


def test_a_code_the_starter_doesnt_read(net):
    begin(net)
    on(net['Tom'], lambda d: d.execute("UPDATE FeedToken SET shareActivities=0 WHERE name='Alice'"))
    assert "possibly does not read your activities" in invite(net)[0]


def test_an_older_headwinds_reader_ignores_the_new_lines(net):
    """Every new line has a type of its own, and the field is on a line it knows not to be an invitation (`own` false)."""
    begin(net)
    invite(net)
    line = lines(net, 'Tom', 'Carol', 'challenge')[0]
    assert line['own'] is False and line['invite']
    work(net)
    accept(net)
    assert lines(net, 'Tom', 'Alice', 'challengeInvites') and lines(net, 'Tom', 'Alice', 'challengeJoin') and lines(net, 'Tom', 'Carol', 'joinRequests')
    assert not lines(net, 'Tom', 'Carol', 'challengeJoin') and not lines(net, 'Alice', 'Tom', 'challengeInvites')


# ── Taking back, nudges ──

def test_taking_one_back(net):
    begin(net)
    invite(net)
    work(net)
    tom = net['Tom']
    iid = card(tom)['inviting']['sent'][0]['id']
    assert on(tom, lambda d: invites.take_back(d, iid, 1)) is None
    work(net)
    assert cid(net['Carol']) is None and card(net['Alice'])['invited_by_friends'] == []
    assert invite(net)[0] is None                                                     # and she can be asked again
    work(net)
    accept(net)
    iid = card(tom)['inviting']['sent'][0]['id']
    assert on(tom, lambda d: invites.take_back(d, iid, 1)) == 'Carol already accepted.'


def test_a_sync_never_sends_a_nudge(net):
    link(net, 'Alice', 'Carol')
    begin(net)
    invite(net, 'Tom')
    invite(net, 'Sam')
    count = lambda: sum(one(a, 'SELECT COUNT(*) FROM Job WHERE kind IN (?,?)', [nudge.KIND, nudge.ACTIVITIES]) for a in net.values())     # noqa: E731
    before = count()
    timed(net, 2)
    assert count() == before
    leave(net, 'Tom')
    before = count()
    timed(net, 2)
    assert count() == before
    on(net['Alice'], lambda d: challenges.delete_challenge(d, cid(net['Alice'])))
    before = count()
    timed(net, 2)
    assert count() == before


def test_who_is_nudged(net):
    begin(net)

    def nudged():
        work(net)
        out = sorted({h for h, p, _ in net.sent if p == '/api/nudge'})
        assert all(b == {} for _, p, b in net.sent if p == '/api/nudge')
        net.sent.clear()
        return out
    invite(net)
    assert nudged() == ['Carol']
    accept(net)
    assert nudged() == ['Alice']


# ── The pages ──

def _web(client, joined=1, mine=0, switch=1):      # noqa: F811
    with client.application.app_context():
        d = database.get_db()
        for i, n in ((1, 'Alice'), (2, 'Carol')):
            d.execute("INSERT INTO Friend (id, name, url, token) VALUES (?,?,?,?)", [i, n, f'https://{n.lower()}.example', f'hwf_{n}'])
            d.execute('INSERT INTO FeedToken (id, name, tokenHash, friendId) VALUES (?,?,?,?)', [i, n, f'hash{i}', i])
        d.execute("""INSERT INTO Challenge (id, uid, riderId, name, metric, sport, startDate, endDate, joined, mine, creatorName, viaFriendId, friendsInvite)
                     VALUES (1, '0123456789abcdef', 1, 'Hills', 'climb', 'ride', ?, ?, ?, ?, 'Alice', ?, ?)""",
                  [FORM['startDate'], FORM['endDate'], joined, mine, 1 if joined and not mine else None, switch])
        if not mine:
            d.execute('INSERT INTO ChallengeMember (challengeId, friendId) VALUES (1, ?)', [1 if joined else 2])
        d.commit()


def _get(client, page='/challenges'):      # noqa: F811
    return client.get(page).get_data(as_text=True)


def test_inviting_from_the_page(client, monkeypatch):      # noqa: F811
    monkeypatch.setattr(threading, 'Thread', THREAD)
    _web(client)
    html = _get(client)
    assert 'Invite friends' in html and 'name="friends" value="2"> Carol' in html and 'name="friends" value="1"' not in html
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: (200, {'ok': True, 'keys': []}))
    r = client.post('/challenges/1/invite', data={'rider': '1', 'friends': '2'})
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Invited Carol.' in html and 'no answer yet' in html
    r = client.post('/challenges/invitations/1/take-back', data={'rider': '1'})
    assert 'Taken back.' in client.get(r.headers['Location']).get_data(as_text=True)


def test_the_invitation_on_the_page_names_everyone(client, monkeypatch):      # noqa: F811
    _web(client, joined=0)
    with client.application.app_context():
        d = database.get_db()
        d.execute("INSERT INTO ChallengeInvitation (rid, kind, challengeId, friendId, keys, status, createdAt) VALUES (?,'in',1,2,'[]','open','2026-01-01')",
                  ['a' * 24])
        d.commit()
    html = _get(client)
    assert '<strong>Carol</strong> invited you. <strong>Alice</strong> started it.' in html
    assert 'If you accept, Headwind also asks Alice to link with you' in html and 'Accept and ask to link' in html
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, headers, payload, timeout=15: (200, {'ok': True}))
    r = client.post('/challenges/1/join', data={'rider': '1'})
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Headwind asked Alice to link with you, through Carol.' in html and 'You join when Alice agrees' in html and 'Withdraw' in html
    with client.application.app_context():
        assert database.get_db().execute('SELECT joined FROM Challenge').fetchone()[0] == 0


def test_the_request_and_the_switch_on_the_starters_pages(client):      # noqa: F811
    _web(client, mine=1)
    with client.application.app_context():
        d = database.get_db()
        d.execute("INSERT INTO ChallengeInvitation (rid, kind, challengeId, friendId, name, byName, status, createdAt) "
                  "VALUES (?,'vouched',1,2,'Dana','Carol','open','2026-01-01')", ['a' * 24])
        d.execute("INSERT INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId, shareCode, url, joining, invite) VALUES (?,'in',1,'Dana',2,?,?,1,?)",
                  ['b' * 24, feed_tokens.share_code('https://dana.example', 'hwf_x'), 'https://dana.example', 'a' * 24])
        d.commit()
    html = _get(client)
    assert '<b>Dana</b>, invited by Carol, wants to join your challenge <b>Hills</b>' in html and 'https://dana.example' in html
    assert 'said yes, waits for you to link' in html
    assert 'name="friendsInvite" value="1" checked' in _get(client, '/challenges/1/edit')
    assert 'name="friendsInvite" value="1">' in html                                    # the start form: off
    assert 'name="friendsInvite" value="1">' in _get(client, '/challenges/new?kind=segments')
    assert 'name="friendsInvite" value="1">' in _get(client, '/challenges/new?kind=trail')
    client.post('/challenges/1/edit', data={**{k: v for k, v in FORM.items() if k != 'friendsInvite'}, 'rider': '1', 'tokens': '1'})
    assert 'name="friendsInvite" value="1">' in _get(client, '/challenges/1/edit')


def test_a_suggested_change_leaves_the_switch_alone(net):
    from services import suggestions
    begin(net)
    tom, alice = net['Tom'], net['Alice']
    form = MultiDict({**{k: v for k, v in FORM.items() if k != 'friendsInvite'}, 'name': 'Bigger hills'})
    assert on(tom, lambda d: suggestions.suggest(d, cid(tom), 1, form))[0] is None
    on(alice, lambda d: suggestions.accept(d, suggestions.waiting(d, 1)[0]['id'], 1))
    assert on(alice, lambda d: tuple(d.execute('SELECT name, friendsInvite FROM Challenge').fetchone())) == ('Bigger hills', 1)


# ── The step ──

def test_step_54_leaves_challenges_and_requests_as_they_were_with_the_switch_off(tmp_path):
    from flask import Flask
    path = tmp_path / 'h.db'
    app = Flask('t')
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()
    conn = sqlite3.connect(path)
    conn.execute('DROP TABLE ChallengeInvitation')
    conn.execute('ALTER TABLE Challenge DROP COLUMN friendsInvite')
    conn.execute('ALTER TABLE ConnectRequest DROP COLUMN joining')
    conn.execute('ALTER TABLE ConnectRequest DROP COLUMN invite')
    conn.execute("INSERT INTO Challenge (id, uid, name, metric, mine, joined) VALUES (1, 'aa', 'Kept', 'climb', 1, 1)")
    conn.execute("INSERT INTO ConnectRequest (rid, kind, challengeId, name) VALUES ('bb', 'in', 1, 'Sam')")
    conn.execute('PRAGMA user_version = 53')
    conn.commit()
    conn.close()
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        assert tuple(d.execute('SELECT name, friendsInvite FROM Challenge').fetchone()) == ('Kept', 0)
        assert tuple(d.execute('SELECT name, joining, invite FROM ConnectRequest').fetchone()) == ('Sam', 0, None)
        assert d.execute('SELECT COUNT(*) FROM ChallengeInvitation').fetchone()[0] == 0
    assert database.STEPS[53] == (database._step_54, False) and database.LATEST >= 54
