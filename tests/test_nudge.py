"""Instant sync between friends (services/nudge.py): a change here a friend is waiting on tells their Headwind to sync us now (POST /api/nudge),
which queues their normal sync and nothing else. The linked instances are tests/test_challenge_connect.py's (trio: Alice, linked with Tom and
Carol, who aren't linked with each other). Throwaway DBs, no network; the tests run each instance's queue as its worker would."""
import json

import pytest
from werkzeug.datastructures import MultiDict

import database
from routes import friends
from services import challenges, connect, feed_tokens, jobs, nudge, peer_http, privacy_zones, recently_deleted
from tests.test_challenge_connect import URLS, card, sync, trio      # noqa: F401  (fixture)
from tests.test_goals import on, ride


@pytest.fixture
def linked(trio, monkeypatch):      # noqa: F811
    """The trio, each code tied to the friend who holds it, by the syncs they'd have done anyway."""
    from services import shared_foods
    monkeypatch.setattr(nudge, 'SETTLE', 0)
    monkeypatch.setattr(shared_foods, 'sync_friend', lambda friend: (0, None))
    alice, tom, carol, sent = trio
    for app, name in ((alice, 'Tom'), (alice, 'Carol'), (tom, 'Alice'), (carol, 'Alice')):
        sync(app, name)
    return alice, tom, carol, sent


def nudged(sent):
    """Who has been nudged since last asked, in order."""
    out = [host.split('.')[0] for host, path, _ in sent if path == '/api/nudge']
    sent.clear()
    return sorted(out)


def queued(app, kind):
    return on(app, lambda d: [json.loads(r[0]) for r in d.execute("SELECT args FROM Job WHERE kind=? AND state='queued' ORDER BY id", [kind])])


def start(app, tokens=(1, 2)):
    form = MultiDict([('metric', 'climb'), ('sport', 'ride'), ('startDate', '2026-10-01'), ('endDate', '2026-10-31'), ('name', 'Climbing')]
                     + [('tokens', str(t)) for t in tokens])
    assert on(app, lambda d: challenges.start_challenge(d, 1, form)) is None


def cid(app):
    return on(app, lambda d: d.execute('SELECT id FROM Challenge').fetchone()[0])


def work(*apps):
    """Run every queue until all are empty."""
    while sum(jobs.run_queued(a) for a in apps):
        pass


def post(app, token):
    return app.test_client().post('/api/nudge', json={}, headers={'X-Feed-Token': token}).status_code


# ── Whose code is whose ──

def tied(app):
    return on(app, lambda d: [tuple(r) for r in d.execute('SELECT t.name, f.name FROM FeedToken t LEFT JOIN Friend f ON f.id = t.friendId ORDER BY t.id')])


def test_a_sync_ties_each_code_to_the_friend_who_holds_it(trio):      # noqa: F811
    alice, tom, carol, _ = trio
    on(alice, lambda d: d.execute("UPDATE FeedToken SET name='Somebody'"))            # names play no part
    assert tied(alice) == [('Somebody', None)] * 2
    sync(alice, 'Tom')
    assert tied(alice) == [('Somebody', 'Tom'), ('Somebody', None)]
    sync(alice, 'Carol')
    assert tied(alice) == [('Somebody', 'Tom'), ('Somebody', 'Carol')]
    assert tied(tom) == [('Alice', None)]                              # Tom learns it from his own sync
    sync(tom, 'Alice')
    assert tied(tom) == [('Alice', 'Alice')]


def _links(app, token):
    first = app.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': token}).get_data(as_text=True).splitlines()[0]
    return json.loads(first).get('links')


def test_the_keys_differ_for_each_reader_and_a_tied_one_gets_only_its_own(trio):      # noqa: F811
    alice, _, _, _ = trio
    for_tom, for_carol = _links(alice, 'a-for-tom'), _links(alice, 'a-for-carol')
    assert len(for_tom) == len(for_carol) == 2 and not set(for_tom) & set(for_carol)
    sync(alice, 'Tom')
    assert _links(alice, 'a-for-tom') == [feed_tokens.link_key(feed_tokens.hash_of('t-for-alice'), feed_tokens.hash_of('a-for-tom'))]
    on(alice, lambda d: d.execute('UPDATE FeedToken SET paused=1 WHERE id=1'))
    assert _links(alice, 'a-for-tom') is None


def test_a_new_code_is_tied_and_a_removed_friend_untied(linked):
    alice, tom, _, _ = linked
    on(tom, lambda d: d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('New', ?)", [feed_tokens._hash('t-for-alice-2')]))
    on(alice, lambda d: d.execute("UPDATE Friend SET token='t-for-alice-2' WHERE name='Tom'"))
    sync(tom, 'Alice')
    assert tied(tom)[1] == ('New', 'Alice')
    assert tom.test_client().post('/friends/1/delete').status_code == 302
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM FeedToken WHERE friendId IS NOT NULL').fetchone()[0]) == 0


def test_bad_links_are_ignored(linked):
    alice, _, _, _ = linked
    for bad in (None, 'x', 5, {'a': 1}, [None, 5, {}, 'nonsense']):
        on(alice, lambda d: feed_tokens.tie(d, d.execute('SELECT * FROM Friend WHERE id=1').fetchone(), bad))
    assert tied(alice) == [('Tom', 'Tom'), ('Carol', 'Carol')]


# ── Challenges ──

def test_an_invitation_arrives_without_a_timed_sync_and_the_answer_goes_back(linked):
    alice, tom, carol, sent = linked
    start(alice, tokens=(1,))
    assert nudged(sent) == []                                          # nothing sent while the page is made
    jobs.run_queued(alice)
    assert nudged(sent) == ['tom']                                     # Carol wasn't invited
    jobs.run_queued(tom)
    assert card(tom)['invitation']
    on(tom, lambda d: challenges.set_joined(d, cid(tom), True))
    jobs.run_queued(tom)
    assert nudged(sent) == ['alice']
    jobs.run_queued(alice)
    assert sorted(s['name'] for s in card(alice)['standings']) == ['Alice', 'Tom']


def _all_in(linked):
    alice, tom, carol, sent = linked
    start(alice)
    work(alice, tom, carol)
    for app in (tom, carol):
        on(app, lambda d: challenges.set_joined(d, cid(app), True))
    work(alice, tom, carol)
    sent.clear()
    for app in (alice, tom, carol):
        on(app, lambda d: d.execute('DELETE FROM Job'))                # the syncs so far don't count against the limit


def test_an_edit_reaches_those_in_it_and_one_whose_invitation_it_takes_back(linked):
    alice, tom, carol, sent = linked
    start(alice)
    work(alice, tom, carol)
    on(tom, lambda d: challenges.set_joined(d, cid(tom), True))
    work(alice, tom, carol)
    sent.clear()
    form = MultiDict([('metric', 'climb'), ('sport', 'ride'), ('startDate', '2026-10-01'), ('endDate', '2026-11-30'), ('name', 'Longer'), ('tokens', '1')])
    assert on(alice, lambda d: challenges.edit_challenge(d, cid(alice), 1, form)) is None
    work(alice, tom, carol)
    assert nudged(sent) == ['carol', 'tom']
    assert card(tom)['name'] == 'Longer'
    assert on(carol, lambda d: d.execute('SELECT COUNT(*) FROM Challenge').fetchone()[0]) == 0


def test_deleting_reaches_everyone_though_the_rows_have_gone(linked):
    _all_in(linked)
    alice, tom, carol, sent = linked
    on(alice, lambda d: challenges.delete_challenge(d, cid(alice)))
    assert on(alice, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeInvite').fetchone()[0]) == 0
    work(alice, tom, carol)
    assert nudged(sent) == ['carol', 'tom']
    assert [s['name'] for s in card(tom)['standings']] == ['Tom']       # Alice is out of it


def test_leaving_reaches_the_starter(linked):
    _all_in(linked)
    alice, tom, carol, sent = linked
    on(tom, lambda d: challenges.set_joined(d, cid(tom), False))
    work(alice, tom, carol)
    assert nudged(sent) == ['alice']
    assert sorted(s['name'] for s in card(alice)['standings']) == ['Alice', 'Carol']


def test_turning_an_invitation_down_tells_the_starter(linked):
    alice, tom, carol, sent = linked
    start(alice)
    work(alice, tom, carol)
    sent.clear()
    on(tom, lambda d: challenges.set_joined(d, cid(tom), False))
    work(alice, tom, carol)
    assert nudged(sent) == ['alice']


def test_a_friends_challenge_deleted_here_by_id_nudges_nobody(linked):
    alice, tom, carol, sent = linked
    start(alice)
    work(alice, tom, carol)
    on(tom, lambda d: challenges.delete_challenge(d, cid(tom)))          # not Tom's: nothing happens
    assert queued(tom, nudge.KIND) == []


def test_a_change_that_isnt_saved_sends_nothing(linked):
    alice, _, _, _ = linked
    with alice.app_context():
        db = database.get_db()
        db.execute("UPDATE Segment SET name=name")                       # inside a transaction
        db.execute("INSERT INTO Challenge (uid, name, metric) VALUES ('abcdef0123', 'x', 'climb')")
        nudge.send(db, [1])
        db.rollback()
    assert queued(alice, nudge.KIND) == []


# ── Friend requests ──

def test_a_link_request_reaches_the_one_asked_through_the_starter(linked):
    _all_in(linked)
    alice, tom, carol, sent = linked
    sync(tom, 'Alice')
    c = card(tom)
    assert on(tom, lambda d: connect.ask(d, c['id'], c['others'][0]['ref'], URLS['tom'])) is None
    sent.clear()
    jobs.run_queued(alice)
    assert nudged(sent) == ['carol']
    jobs.run_queued(carol)
    assert [w['name'] for w in on(carol, connect.waiting)] == ['Tom']
    assert on(carol, lambda d: connect.approve(d, connect.waiting(d)[0]['id'], URLS['carol'], 'Carol')) == (None, 'Tom')
    assert ('Carol', 'Carol') in tied(tom) and ('Tom', 'Tom') in tied(carol)       # known at once: no sync needed to tell
    work(alice, tom, carol)


# ── Activities and privacy ──

def test_a_new_activity_and_a_deleted_one_reach_every_friend(linked):
    from services import duplicates, manual_activity
    alice, tom, carol, sent = linked
    made = on(alice, lambda d: manual_activity.create(d, 1, 'Ride', '2026-10-05T08:00:00', 3600, 20000))
    work(alice, tom, carol)
    assert nudged(sent) == ['carol', 'tom']
    have = lambda app: on(app, lambda d: d.execute('SELECT COUNT(*) FROM Activity').fetchone()[0])      # noqa: E731
    assert have(tom) == 1
    on(alice, lambda d: duplicates.delete_activity(d, made['id']))
    work(alice, tom, carol)
    assert nudged(sent) == ['carol', 'tom'] and have(tom) == 0
    assert on(alice, lambda d: recently_deleted.restore(d, made['id']))
    work(alice, tom, carol)
    assert nudged(sent) == ['carol', 'tom'] and have(tom) == 1


def test_only_friends_we_share_activities_with(linked):
    alice, tom, carol, sent = linked
    on(alice, lambda d: d.execute('UPDATE FeedToken SET shareActivities=0 WHERE id=1'))
    on(alice, lambda d: nudge.activities(d, 1))
    on(alice, lambda d: nudge.activities(d, 2))                          # a friend's athlete here: not ours to tell of
    work(alice)
    assert nudged(sent) == ['carol']


def test_a_crop_and_its_undo_nudge(linked):
    from services import crop
    from services import streams as store
    alice, _, _, _ = linked
    n = 600

    def recorded(d):
        ride(d, 'long', '2026-10-05')
        d.execute("UPDATE Activity SET elapsedTime=?, startDate='2026-10-05T07:00:00Z' WHERE id='long'", [n - 1])
        store.save(d, 'long', json.dumps({'time': {'data': list(range(n))}, 'distance': {'data': [i * 5.0 for i in range(n)]},
                                          'latlng': {'data': [[51 + i * 4.5e-5, 0.0] for i in range(n)]}, 'velocity_smooth': {'data': [5.0] * n}}))
    on(alice, recorded)
    on(alice, lambda d: crop.apply(d, 'long', 60, 500))
    assert queued(alice, nudge.ACTIVITIES) == [{'friends': [1, 2]}]
    work(alice)
    change = on(alice, lambda d: dict(d.execute('SELECT * FROM ActivityChange WHERE kind=?', [crop.KIND]).fetchone()))
    assert on(alice, lambda d: crop.undo(d, 'long', change))
    assert queued(alice, nudge.ACTIVITIES) == [{'friends': [1, 2]}]


def test_an_import_of_many_makes_one_nudge_when_its_over(linked):
    alice, _, _, sent = linked

    def importing(d):
        jobs.hold(d, 'import_folder')                                  # as the auto-import folder does while it reads
        for i in range(5):
            ride(d, f'i{i}', f'2026-10-0{i + 1}')
            nudge.activities(d, 1)
            d.commit()
    on(alice, importing)
    assert len(queued(alice, nudge.ACTIVITIES)) == 1
    assert jobs.run_queued(alice) == 0 and nudged(sent) == []          # still importing
    start(alice)                                                       # an invitation doesn't wait for it
    assert jobs.run_queued(alice) == 1 and nudged(sent) == ['carol', 'tom']
    on(alice, lambda d: d.execute("UPDATE Job SET state='done' WHERE kind='import_folder'"))
    assert jobs.run_queued(alice) == 1 and nudged(sent) == ['carol', 'tom']


def test_a_garmin_sync_nudges_once(linked, monkeypatch):
    from services import garmin
    alice, _, _, _ = linked
    saved = []

    def save(db, api, a, rider_id, look=None):
        saved.append(a['activityId'])
        ride(db, f"garmin_{a['activityId']}", a['startTimeLocal'][:10])
    monkeypatch.setattr(garmin, 'save_activity', save)
    monkeypatch.setattr(garmin, '_notify_new', lambda db, ids: None)

    class Api:
        def get_activities(self, start, limit):
            return [{'activityId': i, 'startTimeLocal': f'2026-10-0{i} 08:00:00', 'activityName': 'x'} for i in (3, 2, 1)] if not start else []
    on(alice, lambda d: list(garmin.sync_garmin_activities(1, api=Api())))
    assert len(saved) == 3 and queued(alice, nudge.ACTIVITIES) == [{'friends': [1, 2]}]
    work(alice)
    on(alice, lambda d: list(garmin.sync_garmin_activities(1, api=Api())))         # nothing new
    assert queued(alice, nudge.ACTIVITIES) == []


def test_a_privacy_zone_nudges_when_it_hides_more(linked):
    alice, _, _, sent = linked
    zone = on(alice, lambda d: privacy_zones.add(d, 1, 'Home', 51.5, -0.1, 400))
    work(alice)
    assert nudged(sent) == ['carol', 'tom']
    on(alice, lambda d: privacy_zones.update(d, 1, zone['id'], radius=800))
    work(alice)
    assert nudged(sent) == ['carol', 'tom']
    on(alice, lambda d: privacy_zones.remove(d, 1, zone['id']))
    work(alice)
    assert nudged(sent) == []


def test_a_segment_made_private_nudges_the_friends_who_get_segments(linked, monkeypatch):
    from routes import segments
    alice, _, _, sent = linked
    on(alice, lambda d: d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, polyline) "
                                  "VALUES (9, 'Hill', 51.5, -0.1, 51.6, -0.1, 11000, '[]')"))
    on(alice, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0 WHERE id=2'))
    monkeypatch.setattr(segments, 'url_for', lambda *a, **k: '/segments/9')

    def press(private):
        with alice.test_request_context(method='POST', data={'private': private}):
            segments.set_private(9)
    press('1')
    work(alice)
    assert nudged(sent) == ['tom']
    press('0')
    work(alice)
    assert nudged(sent) == []


# ── One nudge for a burst, and nothing missed ──

def test_changes_close_together_make_one_nudge(linked):
    alice, _, _, sent = linked
    for _ in range(5):
        start(alice, tokens=(1,))
    assert queued(alice, nudge.KIND) == [{'friends': [1]}]
    start(alice)                                                       # someone else too: only they need another
    assert queued(alice, nudge.KIND) == [{'friends': [1]}, {'friends': [2]}]
    work(alice)
    assert nudged(sent) == ['carol', 'tom']


def test_a_change_while_a_nudge_settles_goes_with_it_and_one_while_it_sends_gets_its_own(linked, monkeypatch):
    alice, _, _, sent = linked
    seen = []

    def settling(_):
        start(alice, tokens=(1,))
        seen.append(len(queued(alice, nudge.KIND)))
    monkeypatch.setattr(nudge.time, 'sleep', settling)
    real = peer_http.post_peer

    def sending(url, headers, payload, timeout=15):
        if len(seen) == 1:
            start(alice, tokens=(1,))
            seen.append(len(queued(alice, nudge.KIND)))
        return real(url, headers, payload, timeout)
    monkeypatch.setattr(peer_http, 'post_peer', sending)
    start(alice, tokens=(1,))
    jobs.run_queued(alice)
    assert seen[:2] == [0, 1]
    assert nudged(sent) == ['tom', 'tom']


def test_a_nudge_during_a_sync_queues_another_behind_it(linked, monkeypatch):
    """Tom is reading Alice's feed when she starts a challenge: that sync has read past where it would be, so a second one brings it."""
    alice, tom, _, sent = linked
    real, ran = friends._do_ride_sync, []

    def slow(friend_id):
        out = real(friend_id)
        ran.append(friend_id)
        if len(ran) == 1:                                              # her feed has been read; the sync isn't over
            start(alice, tokens=(1,))
            jobs.run_queued(alice)
            assert post(tom, 't-for-alice') == 200                     # and once more: one already waits
            assert len(queued(tom, 'friend_sync')) == 1
        return out
    monkeypatch.setattr(friends, '_do_ride_sync', slow)
    on(tom, lambda d: friends.start_sync(1, 'Alice'))
    jobs.run_queued(tom)
    assert len(ran) == 2 and card(tom)['invitation']


def test_the_timed_sync_meeting_a_nudged_one_is_no_failure(linked):
    _, tom, _, _ = linked
    friends._claim(1)
    on(tom, lambda d: jobs.enqueue(d, 'friends_autosync'))
    jobs.run_queued(tom)
    row = on(tom, lambda d: d.execute("SELECT status, result FROM TaskLog WHERE task='friend_sync' ORDER BY id DESC").fetchone())
    assert (row['status'], row['result']) == ('done', '1 of 1 friend synced, nothing new.')


# ── What the receiver takes ──

def test_a_nudge_queues_the_normal_sync_of_that_friend(linked):
    alice, _, _, _ = linked
    assert post(alice, 'a-for-carol') == 200
    assert queued(alice, 'friend_sync') == [{'friend': 2, 'name': 'Carol', 'nudged': True}]
    assert post(alice, 'a-for-carol') == 200
    assert len(queued(alice, 'friend_sync')) == 1                      # that one will do


def test_a_friend_has_a_limit_of_their_own(linked):
    alice, _, _, _ = linked
    for _ in range(nudge.LIMIT):
        assert post(alice, 'a-for-tom') == 200
        jobs.run_queued(alice)
    assert post(alice, 'a-for-tom') == 429
    assert post(alice, 'a-for-carol') == 200
    on(alice, lambda d: d.execute("UPDATE Job SET createdAt='2026-01-01T00:00:00+00:00'"))
    assert post(alice, 'a-for-tom') == 200


@pytest.mark.parametrize('state', ["revokedAt=datetime('now')", 'pending=1', 'paused=1'])
def test_only_a_live_code_counts(linked, state):
    alice, _, _, sent = linked
    on(alice, lambda d: d.execute(f'UPDATE FeedToken SET {state} WHERE id=1'))
    assert post(alice, 'a-for-tom') == 403
    assert queued(alice, 'friend_sync') == []
    on(alice, lambda d: nudge.activities(d, 1))                          # nor is its holder told of anything
    work(alice)
    assert nudged(sent) == ['carol']


def test_no_code_or_a_wrong_one(linked):
    alice, _, _, _ = linked
    assert post(alice, '') == 403 and post(alice, 'nobody') == 403


def test_timed_sync_off_isnt_made_to_sync(linked):
    alice, _, _, _ = linked
    on(alice, lambda d: d.execute('UPDATE Settings SET friendSyncInterval=0'))
    assert post(alice, 'a-for-tom') == 200
    assert queued(alice, 'friend_sync') == []


def test_a_code_not_tied_to_a_friend_syncs_nobody(trio):      # noqa: F811
    alice, _, _, _ = trio
    assert post(alice, 'a-for-tom') == 200
    assert queued(alice, 'friend_sync') == []


# ── Friends who can't be told ──

def test_an_old_or_offline_friend_costs_nothing_and_holds_nobody_up(linked, monkeypatch):
    alice, tom, carol, sent = linked
    real = peer_http.post_peer

    def answer(url, headers, payload, timeout=15):
        if 'tom.example' in url:
            raise OSError('no route to host')
        return real(url, headers, payload, timeout)
    monkeypatch.setattr(peer_http, 'post_peer', answer)
    start(alice)
    jobs.run_queued(alice)
    assert nudged(sent) == ['carol']
    monkeypatch.setattr(peer_http, 'post_peer', lambda *a, **k: (404, {}))
    start(alice)
    jobs.run_queued(alice)
    assert on(alice, lambda d: d.execute("SELECT COUNT(*) FROM Job WHERE state='failed'").fetchone()[0]) == 0
    sync(tom, 'Alice')                                                 # the timed sync brings both
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM Challenge').fetchone()[0]) == 2


def test_friends_off_or_the_demo_sends_nothing(linked, monkeypatch):
    from services import demo, features
    alice, _, _, _ = linked
    monkeypatch.setattr(features, 'on', lambda name, rider=None: name != 'friends')
    start(alice)
    monkeypatch.undo()
    assert queued(alice, nudge.KIND) == []
    monkeypatch.setattr(demo, 'enabled', lambda: True)
    start(alice)
    assert queued(alice, nudge.KIND) == []


# ── No loop ──

def test_a_sync_never_sets_off_a_nudge(linked):
    """Everything a sync can bring (a challenge, its edit, who is in it, activities new and gone), and no nudge goes back or on."""
    _all_in(linked)
    alice, tom, carol, sent = linked
    on(alice, lambda d: ride(d, 'a1', '2026-10-05', climb=300))
    on(alice, lambda d: d.execute("UPDATE Challenge SET name='Renamed'"))
    for app, name in ((tom, 'Alice'), (carol, 'Alice'), (alice, 'Tom'), (alice, 'Carol')):
        sync(app, name)
    on(alice, lambda d: d.execute("DELETE FROM Activity WHERE id='a1'"))
    sync(tom, 'Alice')
    for app in (alice, tom, carol):
        assert queued(app, nudge.KIND) == queued(app, nudge.ACTIVITIES) == []


def test_two_headwinds_settle_after_one_change(linked):
    alice, tom, carol, sent = linked
    start(alice, tokens=(1,))
    work(alice, tom, carol)                                            # ends: a loop would never empty the queues
    assert nudged(sent) == ['tom']
