"""A friend who has joined a challenge suggests a change to it, and the one who started it accepts it or turns it down (services/suggestions.py).
The linked instances are tests/test_challenge_connect.py's trio (Alice starts the challenge; Tom and Carol are in it) for a total, and
tests/test_segment_race.py's for a race. Throwaway DBs, no network."""
import json

import pytest
from werkzeug.datastructures import MultiDict

import database
from routes import friends
from services import challenges, feed_tokens, goal_news, jobs, nudge, peer_http, privacy_zones, segment_race, suggestions
from tests import test_segment_race as race
from tests.test_challenge_connect import _new_code, joined_by_all, sync, trio      # noqa: F401  (fixture)
from tests.test_goals import client, on      # noqa: F401  (fixture)

OCTOBER = {'metric': 'climb', 'sport': 'ride', 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'name': 'October climbing'}


@pytest.fixture
def linked(trio, monkeypatch):      # noqa: F811
    """All three in Alice's October climbing, each code tied to its friend."""
    from services import shared_foods
    monkeypatch.setattr(nudge, 'SETTLE', 0)
    monkeypatch.setattr(shared_foods, 'sync_friend', lambda friend: (0, None))
    joined_by_all(trio)
    for app, name in ((trio[0], 'Tom'), (trio[0], 'Carol')):
        sync(app, name)
    for app in trio[:3]:
        on(app, lambda d: d.execute('DELETE FROM Job'))
    trio[3].clear()
    return trio


def cid(app):
    return on(app, lambda d: d.execute('SELECT id FROM Challenge').fetchone()[0])


def suggest(app, **change):
    form = MultiDict([(k, v) for k, v in {**OCTOBER, **change}.items() if v is not None])
    return on(app, lambda d: suggestions.suggest(d, cid(app), 1, form))


def edit(app, **change):
    form = MultiDict(list({**OCTOBER, **change}.items()) + [('tokens', '1'), ('tokens', '2')])
    return on(app, lambda d: challenges.edit_challenge(d, cid(app), 1, form))


def row(app):
    return on(app, lambda d: dict(d.execute('SELECT name, metric, sport, startDate, endDate, target FROM Challenge').fetchone()))


def waiting(app):
    """[(who, {label: (was, now)}, error)] as the starter sees them, which the notices bar's SQL counts and names the newest of."""
    found = on(app, lambda d: suggestions.waiting(d, 1))
    bar = json.loads(on(app, lambda d: d.execute(suggestions.waiting_sql('1')).fetchone()[0]))
    assert (bar['count'], bar['name'], bar['challenge']) == (len(found), *((found[0]['from'], found[0]['challenge']) if found else (None, None)))
    return [(s['from'], {c['label']: (c['was'], c['now']) if 'was' in c else [i['name'] for i in c['items']] for c in s['changes']}, s['error'])
            for s in found]


def mine(app):
    """How the suggestion made here stands, or None."""
    s = on(app, lambda d: suggestions.mine(d, d.execute('SELECT * FROM Challenge').fetchone()))
    return s and s['status']


def answer(app, how='accept', **kw):
    def go(d):
        return getattr(suggestions, how)(d, suggestions.waiting(d, 1)[0]['id'], 1, **kw)
    return on(app, go)


def nudges(app):
    return [json.loads(r[0])['friends'] for r in on(app, lambda d: d.execute("SELECT args FROM Job WHERE kind=? AND state='queued'", [nudge.KIND]).fetchall())]


def offline(monkeypatch):
    def refuse(*a, **kw):
        raise OSError('connection refused')
    monkeypatch.setattr(peer_http, 'post_peer', refuse)


# ── Suggested, answered ──

def test_a_suggestion_changes_nothing_until_its_accepted_then_reaches_everyone(linked):
    alice, tom, carol, sent = linked
    err, notice = suggest(tom, endDate='2026-11-07', name='Autumn climbing')
    assert err is None and 'Sent to Alice' in notice
    assert [p for _, p, _ in sent] == ['/api/challenge-suggestion']
    assert row(alice)['endDate'] == row(tom)['endDate'] == '2026-10-31'
    assert waiting(alice) == [('Tom', {'Name': ('October climbing', 'Autumn climbing'), 'Last day': ('31 Oct 2026', '7 Nov 2026')}, None)]
    assert mine(tom) == 'open' and nudges(tom) == [[1]]
    assert on(carol, lambda d: suggestions.waiting(d, 1)) == [] and mine(carol) is None
    invited = on(alice, lambda d: [r[0] for r in d.execute('SELECT tokenId FROM ChallengeInvite ORDER BY 1')])

    assert answer(alice) == (None, 'Tom')
    assert (row(alice)['name'], row(alice)['endDate']) == ('Autumn climbing', '2026-11-07')
    assert on(alice, lambda d: [r[0] for r in d.execute('SELECT tokenId FROM ChallengeInvite ORDER BY 1')]) == invited == [1, 2]
    assert waiting(alice) == [] and nudges(alice) == [[1, 2]]
    sync(tom, 'Alice')
    sync(carol, 'Alice')
    assert row(tom) == row(carol) == row(alice)
    assert mine(tom) == 'accepted'


def test_turned_down_the_friend_sees_it_and_nothing_changes(linked):
    alice, tom, _, _ = linked
    suggest(tom, target='1000')
    before = row(alice)
    assert answer(alice, 'decline') == (None, 'Tom')
    assert row(alice) == before and waiting(alice) == [] and nudges(alice) == [[1]]           # only the one who suggested it
    sync(tom, 'Alice')
    assert mine(tom) == 'declined'
    assert answer_gone(alice) == (suggestions.GONE, None)


def answer_gone(app):
    return on(app, lambda d: suggestions.accept(d, d.execute('SELECT id FROM ChallengeSuggestion').fetchone()[0], 1))


def test_accepting_leaves_what_wasnt_suggested(linked):
    """Tom suggests the last day; Alice has since changed the name and the target, which stay."""
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    assert edit(alice, name='Up and up', target='500') is None
    target = row(alice)['target']
    assert waiting(alice) == [('Tom', {'Last day': ('31 Oct 2026', '7 Nov 2026')}, None)]
    answer(alice)
    assert (row(alice)['name'], row(alice)['target'], row(alice)['endDate']) == ('Up and up', target, '2026-11-07')


# ── The starter edits first (decided 2026-12-22) ──

def test_the_starter_making_the_same_change_completes_it(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07', name='Autumn climbing')
    edit(alice, endDate='2026-11-07', name='Autumn climbing', target='900')
    assert waiting(alice) == []
    sync(tom, 'Alice')
    assert mine(tom) == 'made'


def test_part_of_it_made_leaves_the_rest_and_only_that(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07', name='Autumn climbing')
    edit(alice, endDate='2026-11-07')
    assert waiting(alice) == [('Tom', {'Name': ('October climbing', 'Autumn climbing')}, None)]
    sync(tom, 'Alice')
    assert mine(tom) == 'open'
    edit(alice, endDate='2026-11-14')                                    # what was made is hers to change again: accepting doesn't undo it
    assert waiting(alice) == [('Tom', {'Name': ('October climbing', 'Autumn climbing')}, None)]
    answer(alice)
    assert (row(alice)['name'], row(alice)['endDate']) == ('Autumn climbing', '2026-11-14')


def test_any_other_edit_shows_it_against_the_challenge_as_it_is(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    edit(alice, endDate='2026-11-30')
    assert waiting(alice) == [('Tom', {'Last day': ('30 Nov 2026', '7 Nov 2026')}, None)]


def test_accepting_one_settles_the_others(linked):
    alice, tom, carol, _ = linked
    suggest(tom, endDate='2026-11-07')
    suggest(carol, endDate='2026-11-07', name='Carol’s')
    suggest_ids = on(alice, lambda d: {s['from']: s['id'] for s in suggestions.waiting(d, 1)})
    on(alice, lambda d: suggestions.accept(d, suggest_ids['Tom'], 1))
    assert waiting(alice) == [('Carol', {'Name': ('October climbing', 'Carol’s')}, None)]


def test_something_else_to_count_takes_its_target_with_it(linked):
    alice, tom, _, _ = linked
    edit(alice, target='5000')
    sync(tom, 'Alice')
    suggest(tom, metric='distance', target='')
    assert waiting(alice)[0][1]['What'] == ('Climbing', 'Distance')
    answer(alice)
    assert (row(alice)['metric'], row(alice)['target']) == ('distance', None)


def test_a_target_for_something_no_longer_counted_cant_be_accepted(linked):
    alice, tom, _, _ = linked
    suggest(tom, target='5000')
    edit(alice, metric='distance')
    before = row(alice)
    assert 'suggested target is for climbing, but the challenge now counts distance' in waiting(alice)[0][2]
    assert 'suggested target is for climbing' in answer(alice)[0]
    assert row(alice) == before and len(waiting(alice)) == 1
    edit(alice, metric='climb')
    assert waiting(alice)[0][2] is None


def test_what_no_longer_fits_together_cant_be_accepted(linked):
    alice, tom, _, _ = linked
    suggest(tom, startDate='2026-10-20')
    edit(alice, endDate='2026-10-10')
    assert waiting(alice)[0][2] == 'The challenge cannot end before it starts.'


def test_a_target_left_alone_isnt_a_change_in_other_units(linked):
    """Alice's target is in miles; Tom's page shows it in km, rounded."""
    alice, tom, _, _ = linked
    on(alice, lambda d: d.execute("UPDATE Challenge SET metric='distance', target=160934.4"))
    sync(tom, 'Alice')
    on(tom, lambda d: d.execute("UPDATE Settings SET units='metric'"))
    from services import goals
    with tom.app_context():
        typed = goals.to_typed('distance', 160934.4)
    assert suggest(tom, metric='distance', target=str(typed)) == ('You did not change anything, thus there is no suggestion to send.', None)
    assert suggest(tom, metric='distance', target=str(typed), endDate='2026-11-07')[0] is None
    assert list(waiting(alice)[0][1]) == ['Last day']


def test_the_page_shown_against_another_challenge_isnt_accepted(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    seen = on(alice, lambda d: suggestions.waiting(d, 1)[0]['seen'])
    edit(alice, endDate='2026-11-30')
    assert 'changed after you opened' in answer(alice, seen=seen)[0]
    assert row(alice)['endDate'] == '2026-11-30'


# ── Delivery ──

def test_with_the_starter_offline_the_timed_sync_brings_it(linked, monkeypatch):
    alice, tom, _, _ = linked
    post = peer_http.post_peer
    offline(monkeypatch)
    err, notice = suggest(tom, endDate='2026-11-07')
    assert err is None and "did not reply" in notice and mine(tom) == 'unsent' and waiting(alice) == []
    monkeypatch.setattr(peer_http, 'post_peer', post)
    sync(alice, 'Tom')
    assert len(waiting(alice)) == 1
    sync(alice, 'Tom')                                                    # still on Tom's feed: once
    assert len(waiting(alice)) == 1 and mine(tom) == 'unsent'
    sync(tom, 'Alice')
    assert mine(tom) == 'open'
    lines = tom.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 't-for-alice'}).get_data(as_text=True).splitlines()
    kinds = [json.loads(x)['type'] for x in lines]
    assert 'suggestions' in kinds and 'suggestion' not in kinds               # delivered: only its id goes now
    answer(alice)
    sync(tom, 'Alice')
    assert mine(tom) == 'accepted' and row(tom)['endDate'] == '2026-11-07'


def test_the_answer_to_the_post_lost_it_isnt_there_twice(linked, monkeypatch):
    alice, tom, _, _ = linked
    post = peer_http.post_peer

    def lost(*a, **kw):
        post(*a, **kw)
        raise TimeoutError
    monkeypatch.setattr(peer_http, 'post_peer', lost)
    suggest(tom, endDate='2026-11-07')
    assert mine(tom) == 'unsent' and len(waiting(alice)) == 1
    sync(alice, 'Tom')
    assert len(waiting(alice)) == 1


def test_an_older_headwind_cant_take_it_and_tom_is_told(linked, monkeypatch):
    _, tom, _, _ = linked
    monkeypatch.setattr(peer_http, 'post_peer', lambda *a, **kw: (404, {}))
    err, notice = suggest(tom, endDate='2026-11-07')
    assert err == "Alice's Headwind is too old to get suggestions for a challenge." and notice is None
    assert mine(tom) is None and nudges(tom) == []


def test_a_refusal_keeps_the_one_already_waiting(linked, monkeypatch):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    monkeypatch.setattr(peer_http, 'post_peer', lambda *a, **kw: (429, {'error': 'Too many.'}))
    assert suggest(tom, endDate='2026-11-08') == ('Too many.', None)
    assert mine(tom) == 'open' and len(waiting(alice)) == 1


def test_the_lines_are_for_the_starter_and_the_suggester_alone(linked, monkeypatch):
    alice, tom, carol, _ = linked
    offline(monkeypatch)
    suggest(tom, endDate='2026-11-07')

    def kinds(app, token):
        lines = app.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': token}).get_data(as_text=True).splitlines()
        return {json.loads(x)['type'] for x in lines} & {'suggestions', 'suggestion', 'suggestionStatus'}
    assert kinds(tom, 't-for-alice') == {'suggestions', 'suggestion'}
    on(tom, lambda d: d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Sam', ?)", [feed_tokens._hash('t-for-sam')]))
    assert kinds(tom, 't-for-sam') == set()                                 # a code not known to be Alice's
    sync(alice, 'Tom')
    assert kinds(alice, 'a-for-tom') == {'suggestionStatus'} and kinds(alice, 'a-for-carol') == set()


def test_a_friend_whose_code_isnt_known_yet_withdraws_nothing(linked):
    """Tom's Headwind hasn't tied Alice's code, so its feed doesn't say which suggestions wait: hers keeps the one it has."""
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    on(tom, lambda d: d.execute('UPDATE FeedToken SET friendId=NULL'))
    sync(alice, 'Tom')
    assert len(waiting(alice)) == 1


def test_a_sync_that_began_before_it_doesnt_take_it_away(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    began = '2026-01-01 00:00:00.000'
    on(alice, lambda d: suggestions.forget_missing(d, 1, set(), set(), began))
    on(tom, lambda d: suggestions.forget_missing(d, 1, None, set(), began))
    assert len(waiting(alice)) == 1 and mine(tom) == 'open'


def test_no_sync_sends_a_nudge(linked, monkeypatch):
    alice, tom, carol, _ = linked
    post = peer_http.post_peer
    offline(monkeypatch)
    suggest(tom, endDate='2026-11-07')
    monkeypatch.setattr(peer_http, 'post_peer', post)
    suggest(carol, name='Carol’s')
    for app in (alice, tom, carol):
        on(app, lambda d: d.execute('DELETE FROM Job'))
    for _ in range(2):
        for app, name in ((alice, 'Tom'), (alice, 'Carol'), (tom, 'Alice'), (carol, 'Alice')):
            sync(app, name)
    on(tom, lambda d: d.execute('DELETE FROM ChallengeSuggestion'))
    sync(alice, 'Tom')
    assert [nudges(a) for a in (alice, tom, carol)] == [[], [], []]


# ── Again, withdrawn, left, deleted, ended, removed ──

def test_another_from_the_same_friend_replaces_it(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    old = on(alice, lambda d: suggestions.waiting(d, 1)[0]['id'])
    suggest(tom, name='Second thoughts')
    assert waiting(alice) == [('Tom', {'Name': ('October climbing', 'Second thoughts')}, None)]
    assert on(alice, lambda d: suggestions.accept(d, old, 1)) == (suggestions.GONE, None)         # a page still showing the first
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeSuggestion').fetchone()[0]) == 1


def test_withdrawn_it_goes_with_the_next_sync(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    on(tom, lambda d: d.execute('DELETE FROM Job'))
    on(tom, lambda d: suggestions.withdraw(d, d.execute('SELECT id FROM ChallengeSuggestion').fetchone()[0], 1))
    assert mine(tom) is None and nudges(tom) == [[1]]
    sync(alice, 'Tom')
    assert waiting(alice) == []


def test_leaving_takes_it_back(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    on(tom, lambda d: challenges.set_joined(d, cid(tom), False))
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeSuggestion').fetchone()[0]) == 0
    sync(alice, 'Tom')
    assert waiting(alice) == []


def test_a_deleted_challenge_leaves_nobody_to_answer(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    on(alice, lambda d: challenges.delete_challenge(d, cid(alice)))
    assert on(alice, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeSuggestion').fetchone()[0]) == 0
    sync(tom, 'Alice')
    assert mine(tom) == 'gone'
    assert on(tom, lambda d: suggestions.can_suggest(d, d.execute('SELECT * FROM Challenge').fetchone())) is False
    assert suggest(tom, endDate='2026-11-09')[0].startswith('You can suggest a change only if')


def test_an_ended_challenge_can_still_be_answered(linked):
    """Its starter can still edit it (a later last day brings it back), so a suggestion of that can be made and accepted."""
    alice, tom, _, _ = linked
    for app in (alice, tom):
        on(app, lambda d: d.execute("UPDATE Challenge SET startDate='2020-01-01', endDate='2020-01-31'"))
    assert on(tom, lambda d: challenges.challenges(d, 1)[0]['status']) == 'finished'
    assert suggest(tom, startDate='2020-01-01', endDate='2020-02-29')[0] is None
    assert answer(alice) == (None, 'Tom') and row(alice)['endDate'] == '2020-02-29'


def test_a_removed_friend_takes_their_suggestions(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    on(alice, lambda d: challenges.forget_friend(d, 1))
    assert waiting(alice) == []
    sync(tom, 'Alice')
    assert mine(tom) == 'gone'
    on(tom, lambda d: challenges.forget_friend(d, 1))
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeSuggestion').fetchone()[0]) == 0


def test_one_marked_gone_by_mistake_comes_back(linked):
    """Alice gave Tom a new code: until her next sync of him, her feed can't tell the suggestion is his."""
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    _new_code(tom, 'Tom', alice, 'a-for-tom-2')
    sync(tom, 'Alice')
    assert mine(tom) == 'gone'
    sync(alice, 'Tom')
    sync(tom, 'Alice')
    assert mine(tom) == 'open' and len(waiting(alice)) == 1


def test_a_member_with_a_new_code_can_suggest_at_once(linked):
    """Alice knows the new code is Tom's (FeedToken.friendId) before his line in the challenge says so."""
    alice, tom, _, _ = linked
    _new_code(tom, 'Tom', alice, 'a-for-tom-2')
    on(alice, lambda d: d.execute('UPDATE FeedToken SET friendId=1 WHERE revokedAt IS NULL AND name=?', ['Tom']))
    assert suggest(tom, endDate='2026-11-07')[0] is None
    assert [w[0] for w in waiting(alice)] == ['Tom']
    sync(tom, 'Alice')
    assert mine(tom) == 'open'


def test_answered_ones_go_in_time(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    answer(alice)
    sync(tom, 'Alice')
    for app in (alice, tom):
        on(app, lambda d: d.execute("UPDATE ChallengeSuggestion SET answeredAt=datetime('now', '-31 days')"))
    assert mine(tom) is None
    on(alice, suggestions.tidy)
    assert on(alice, lambda d: d.execute('SELECT COUNT(*) FROM ChallengeSuggestion').fetchone()[0]) == 0


# ── Refused ──

def post(app, token, **body):
    r = app.test_client().post('/api/challenge-suggestion', json=body, headers={'X-Feed-Token': token})
    return r.status_code


def good(app, **kw):
    was = on(app, lambda d: suggestions.details(d, d.execute('SELECT * FROM Challenge').fetchone()))
    return {'rid': 'ab' * 12, 'uid': on(app, lambda d: d.execute('SELECT uid FROM Challenge').fetchone()[0]), 'was': was,
            'now': {**was, 'name': 'New name'}, **kw}


def test_only_someone_in_the_challenge(linked):
    alice, tom, _, _ = linked
    body = good(alice)
    assert post(alice, 'nobody', **body) == 403
    on(alice, lambda d: d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Sam', ?)", [feed_tokens._hash('a-for-sam')]))
    assert post(alice, 'a-for-sam', **body) == 404                        # a friend, but not in it
    assert post(alice, 'a-for-tom', **{**body, 'uid': '0' * 16}) == 404
    assert post(tom, 't-for-alice', **body) == 404                       # Tom's in it, but didn't start it
    on(alice, lambda d: d.execute('UPDATE FeedToken SET paused=1 WHERE id=1'))
    assert post(alice, 'a-for-tom', **body) == 403
    on(alice, lambda d: d.execute('UPDATE FeedToken SET paused=0, shareActivities=0 WHERE id=1'))
    assert post(alice, 'a-for-tom', **body) == 403
    assert waiting(alice) == []
    on(alice, lambda d: d.execute('UPDATE FeedToken SET shareActivities=1 WHERE id=1'))
    assert post(alice, 'a-for-tom', **body) == 200
    assert [w[0] for w in waiting(alice)] == ['Tom']


def test_the_feed_is_no_way_round_it(linked):
    """Someone not in the challenge can't suggest through a line on their own feed either."""
    alice, _, _, _ = linked
    on(alice, lambda d: d.execute('DELETE FROM ChallengeMember WHERE friendId=1'))
    on(alice, lambda d: suggestions.store_from_friend(d, 1, good(alice)))
    assert waiting(alice) == []


@pytest.mark.parametrize('bad', [
    {'rid': 'nope'}, {'rid': None}, {'rid': ['a']}, {'was': None}, {'now': 'text'}, {'now': []},
    {'now': {'metric': 'speed'}}, {'now': {'metric': ['climb']}}, {'now': {'sport': {'a': 1}}}, {'now': {'endDate': 'soon'}},
    {'now': {'endDate': '2020-01-01'}}, {'now': {'target': -1}}, {'now': {'target': 'lots'}}, {'now': {'target': float('nan')}},
    {'now': {'name': ''}}, {'now': {'metric': 'segments', 'segClass': 'bike', 'sport': 'ride', 'segments': []}},
    {'now': {'metric': 'segments', 'segClass': 'bike', 'sport': 'ride', 'segments': [{'startLat': 999}]}},
    {'now': {'metric': 'trail', 'sports': None}},
])
def test_malformed_ones_are_refused(linked, bad):
    alice, _, _, _ = linked
    body = good(alice)
    for k, v in bad.items():
        body[k] = {**body['now'], **v} if isinstance(v, dict) else v
    assert post(alice, 'a-for-tom', **body) == 400
    on(alice, lambda d: suggestions.store_from_friend(d, 1, body))
    assert waiting(alice) == []


def test_bad_feed_lines_are_ignored(linked):
    alice, tom, _, _ = linked
    suggest(tom, endDate='2026-11-07')
    rid = on(tom, lambda d: d.execute('SELECT rid FROM ChallengeSuggestion').fetchone()[0])
    for line in ({}, {'rid': 1, 'status': 'open'}, {'rid': rid, 'status': 'whatever'}, {'rid': rid, 'status': ['accepted']}):
        assert on(tom, lambda d: suggestions.store_status(d, 1, line)) is None
    on(tom, lambda d: d.execute("INSERT INTO Friend (id, name, url) VALUES (9, 'Mallory', 'https://m.example')"))
    on(tom, lambda d: suggestions.store_status(d, 9, {'rid': rid, 'status': 'accepted'}))        # not the friend it was sent to
    assert mine(tom) == 'open'
    assert suggestions.listed({'rids': [rid, 5, None, 'x']}) == {rid} and suggestions.listed({'rids': 'x'}) == set()


def test_a_friend_has_a_limit_a_day(linked):
    alice, tom, _, _ = linked
    for n in range(suggestions.MAX_A_DAY):
        assert suggest(tom, name=f'Name {n}')[0] is None
    assert 'Try again tomorrow' in suggest(tom, name='One more')[0]
    assert waiting(alice) == [('Tom', {'Name': ('October climbing', f'Name {suggestions.MAX_A_DAY - 1}')}, None)]


def test_nothing_changed_or_an_old_page_is_refused_here(linked):
    alice, tom, _, sent = linked
    assert suggest(tom) == ('You did not change anything, thus there is no suggestion to send.', None)
    seen = on(tom, lambda d: suggestions.print_of(suggestions.details(d, d.execute('SELECT * FROM Challenge').fetchone())))
    edit(alice, name='Up and up')
    sync(tom, 'Alice')
    assert suggest(tom, endDate='2026-11-07', seen=seen) == (suggestions.CHANGED, None)
    assert suggest(alice, endDate='2026-11-07')[0].startswith('You can suggest a change only if')          # her own
    on(tom, lambda d: d.execute('UPDATE Challenge SET joined=0'))
    assert suggest(tom, endDate='2026-11-07')[0].startswith('You can suggest a change only if')            # not joined
    assert sent == []


def test_already_so_when_it_arrives(linked):
    """Alice made the change, and Tom's Headwind hasn't synced it yet."""
    alice, tom, _, _ = linked
    edit(alice, endDate='2026-11-07')
    on(alice, lambda d: d.execute('DELETE FROM Job'))
    err, notice = suggest(tom, endDate='2026-11-07')
    assert err is None and 'already made that change' in notice and mine(tom) == 'made' and waiting(alice) == []
    assert on(alice, lambda d: d.execute('SELECT COUNT(*) FROM Job').fetchone()[0]) == 0        # no news


def test_the_starter_is_notified_once(linked, monkeypatch):
    alice, tom, _, _ = linked
    told = []
    monkeypatch.setattr(goal_news, '_send', lambda *a: told.append(a))
    suggest(tom, endDate='2026-11-07')

    def run(d):
        for r in d.execute('SELECT args FROM Job WHERE kind=?', [suggestions.NEWS_JOB]).fetchall():
            jobs.HANDLERS[suggestions.NEWS_JOB]({'args': json.loads(r[0])})
    on(alice, run)
    assert told == [('Tom suggests a change to October climbing', 'Last day: 31 Oct 2026 → 7 Nov 2026', '/challenges', 1, 'challenge')]
    answer(alice)
    on(alice, run)                                                        # answered before it went out: nothing to say
    assert len(told) == 1


# ── A segment race ──

@pytest.fixture
def pair(tmp_path, monkeypatch):
    """Tom's race on one hill, Alex in it, and the POST between them."""
    make = race.trio.__wrapped__(tmp_path, monkeypatch)
    tom, alex = make['Tom'], make['Alex']

    def post_(url, headers, payload, timeout=15):
        host, path = url.split('://', 1)[1].split('/', 1)
        r = {'tom.example': tom, 'alex.example': alex}[host].test_client().post('/' + path, json=payload, headers=headers)
        return r.status_code, r.get_json(silent=True) or {}
    monkeypatch.setattr(peer_http, 'post_peer', post_)
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    on(alex, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    for n, x in (('Hill', 0), ('Bank', 3000), ('Climb', 6000)):
        on(tom, lambda d: race.add_segment(d, n, x=x))
    assert race.start(tom, [1, 2]) is None
    race.sync(alex, 'Tom')
    race.join(alex)
    race.sync(tom, 'Alex')
    return tom, alex


def names(app):
    return [r[0] for r in race.rows(app, 'SELECT name FROM ChallengeSegment ORDER BY position')]


def here(app, name):
    return on(app, lambda d: d.execute('SELECT id FROM Segment WHERE name=?', [name]).fetchone()[0])


def suggest_race(app, segs, **change):
    form = MultiDict(list({'metric': 'segments', 'segClass': 'bike', 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'name': 'October hills',
                           **change}.items()) + [('segments', str(here(app, s))) for s in segs])
    return on(app, lambda d: suggestions.suggest(d, race.cid(app), 1, form))


def edit_race(app, segs, **change):
    form = MultiDict(list({'metric': 'segments', 'segClass': 'bike', 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'name': 'October hills',
                           **change}.items()) + [('segments', str(here(app, s))) for s in segs] + [('tokens', '1')])
    return on(app, lambda d: challenges.edit_challenge(d, race.cid(app), 1, form))


def test_a_segment_the_starter_hasnt_got_comes_with_its_shape(pair):
    tom, alex = pair
    on(alex, lambda d: race.add_segment(d, 'Alex’s wall', x=9000))
    on(tom, lambda d: race.add_ride(d, 't1', '2026-10-05', race.up(6, x=9000)))
    assert suggest_race(alex, ['Hill', 'Alex’s wall', 'Bank'])[0] is None
    assert waiting(tom) == [('Alex', {'Add': ['Alex’s wall']}, None)]
    assert race.rows(tom, "SELECT COUNT(*) FROM Segment WHERE name='Alex’s wall'") == [(0,)]        # not one here unless he accepts
    assert answer(tom) == (None, 'Alex')
    assert names(tom) == ['Hill', 'Alex’s wall', 'Bank']
    seg = on(tom, lambda d: dict(d.execute("SELECT * FROM Segment WHERE name='Alex’s wall'").fetchone()))
    assert seg['challengeOnly'] == 1 and len(json.loads(seg['polyline'])) == 25
    assert on(tom, lambda d: d.execute("SELECT COUNT(*) FROM Job WHERE kind LIKE '%scan%'").fetchone()[0]) == 1     # matched in the worker
    race.sync(alex, 'Tom')
    assert names(alex) == ['Hill', 'Alex’s wall', 'Bank']
    assert race.rows(alex, "SELECT COUNT(*) FROM Segment WHERE name='Alex’s wall'") == [(1,)]       # his own, not another copy
    assert mine(alex) == 'accepted'


def test_turned_down_the_segment_isnt_kept(pair):
    tom, alex = pair
    on(alex, lambda d: race.add_segment(d, 'Alex’s wall', x=9000))
    suggest_race(alex, ['Hill', 'Bank', 'Alex’s wall'])
    answer(tom, 'decline')
    assert names(tom) == ['Hill', 'Bank'] and race.rows(tom, 'SELECT COUNT(*) FROM Segment') == [(3,)]


def test_only_the_new_segments_have_their_lines_sent(pair, monkeypatch):
    tom, alex = pair
    on(alex, lambda d: race.add_segment(d, 'Alex’s wall', x=9000))
    sent, post_ = [], peer_http.post_peer
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, h, payload, timeout=15: sent.append(payload) or post_(url, h, payload))
    suggest_race(alex, ['Hill', 'Bank', 'Alex’s wall'])
    assert ['polyline' in s for s in sent[0]['now']['segments']] == [False, False, True]
    monkeypatch.setattr(suggestions, 'MAX_BYTES', 500)
    assert 'too many new segments' in suggest_race(alex, ['Hill', 'Alex’s wall'])[0]


def test_a_race_the_starter_changed_keeps_her_changes(pair):
    """Alex takes Bank out; Tom adds Climb meanwhile. Accepting takes Bank out and leaves Climb."""
    tom, alex = pair
    suggest_race(alex, ['Hill'], name='One hill')
    edit_race(tom, ['Climb', 'Hill', 'Bank'])
    assert waiting(tom) == [('Alex', {'Name': ('October hills', 'One hill'), 'Take out': ['Bank']}, None)]
    answer(tom)
    assert names(tom) == ['Climb', 'Hill']


def test_part_of_a_race_change_made_leaves_the_rest(pair):
    """Alex adds two walls; Tom has his own copy of one, a little different, and adds that himself."""
    tom, alex = pair
    for n, x in (('Wall', 9000), ('Ramp', 12000)):
        on(alex, lambda d: race.add_segment(d, n, x=x))
    suggest_race(alex, ['Hill', 'Bank', 'Wall', 'Ramp'])
    on(tom, lambda d: race.add_segment(d, 'Tom’s wall', x=9003))
    edit_race(tom, ['Hill', 'Bank', 'Tom’s wall'])
    assert waiting(tom) == [('Alex', {'Add': ['Ramp']}, None)]
    edit_race(tom, ['Hill', 'Bank'])                                     # taken out again: that part was done, and isn't asked again
    assert waiting(tom) == [('Alex', {'Add': ['Ramp']}, None)]
    answer(tom)
    assert names(tom) == ['Hill', 'Bank', 'Ramp']


def test_an_order_suggested(pair):
    tom, alex = pair
    suggest_race(alex, ['Bank', 'Hill'])
    assert waiting(tom) == [('Alex', {'New order': ['Bank', 'Hill']}, None)]
    edit_race(tom, ['Hill', 'Climb', 'Bank'])
    assert waiting(tom) == [('Alex', {'New order': ['Bank', 'Climb', 'Hill']}, None)]
    edit_race(tom, ['Bank', 'Hill', 'Climb'])
    assert waiting(tom) == []                                            # made
    race.sync(alex, 'Tom')
    assert mine(alex) == 'made'


def test_a_race_cant_be_left_with_no_segments_or_another_familys(pair):
    tom, alex = pair
    suggest_race(alex, ['Hill'])
    edit_race(tom, ['Bank'])
    assert waiting(tom)[0][2] == 'The race needs at least one segment.' and answer(tom)[0] == waiting(tom)[0][2]
    assert names(tom) == ['Bank']


def test_the_starters_privacy_holds_for_a_suggested_segment(pair, monkeypatch):
    tom, alex = pair
    on(alex, lambda d: race.add_segment(d, 'Alex’s wall', x=9000))
    on(tom, lambda d: race.add_segment(d, 'Tom’s wall', x=9000))
    on(tom, lambda d: d.execute("UPDATE Segment SET private=1 WHERE name='Tom’s wall'"))
    suggest_race(alex, ['Hill', 'Bank', 'Alex’s wall'])
    assert 'is private here' in answer(tom)[0]
    on(tom, lambda d: d.execute('UPDATE Segment SET private=0'))
    on(tom, lambda d: privacy_zones.add(d, 1, 'Home', *race.at(9000, 200)))
    assert 'privacy zones' in answer(tom)[0] and names(tom) == ['Hill', 'Bank']


def test_an_unsent_segment_in_a_zone_made_since_stays_here(pair, monkeypatch):
    tom, alex = pair
    race.sync(alex, 'Tom')
    on(alex, lambda d: race.add_segment(d, 'Alex’s wall', x=9000))
    offline(monkeypatch)
    suggest_race(alex, ['Hill', 'Bank', 'Alex’s wall'])

    def kinds():
        lines = alex.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 'alex-for-tom'}).get_data(as_text=True).splitlines()
        return [json.loads(x)['type'] for x in lines]
    assert 'suggestion' in kinds()
    on(alex, lambda d: privacy_zones.add(d, 1, 'Home', *race.at(9000, 200)))
    assert 'suggestion' not in kinds()


def test_new_dates_restart_the_leaders_and_the_same_ones_dont(pair):
    tom, alex = pair
    marks = []
    restart = segment_race.restart_marks
    segment_race.restart_marks = lambda d, c: marks.append(c) or restart(d, c)
    try:
        suggest_race(alex, ['Hill', 'Bank'], name='Renamed')
        answer(tom)
        assert marks == []
        suggest_race(alex, ['Hill', 'Bank'], endDate='2026-11-07')
        answer(tom)
        assert len(marks) == 1
    finally:
        segment_race.restart_marks = restart


# ── A trail ──

def test_a_trails_sports_and_dates_not_its_line(linked, monkeypatch):
    from services import trail
    alice, tom, _, _ = linked
    line = [[51.5 + i / 1000, -0.1] for i in range(60)]

    def as_trail(d):
        d.execute("UPDATE Challenge SET metric='trail', sport='all', startDate=NULL, endDate=NULL, name='The Way', sports=NULL")
        trail.set_trail(d, 1, 'The Way', trail.clean_line(line))
    for app in (alice, tom):
        on(app, as_trail)
    before = on(alice, lambda d: d.execute('SELECT line FROM ChallengeTrail').fetchone()[0])
    queued = []
    monkeypatch.setattr(trail, 'queue', lambda d, c, riders=None: queued.append(c))
    form = MultiDict([('metric', 'trail'), ('sports', 'group:walk'), ('sports', 'group:run'), ('name', 'The Way'), ('endDate', '2027-06-30'), ('route', '5')])
    assert on(tom, lambda d: suggestions.suggest(d, cid(tom), 1, form))[0] is None
    changes = waiting(alice)[0][1]
    assert set(changes) == {'Sports that count', 'Last day'} and changes['Last day'][1] == '30 Jun 2027'
    answer(alice)
    got = on(alice, lambda d: dict(d.execute('SELECT * FROM Challenge').fetchone()))
    assert json.loads(got['sports']) == ['group:walk', 'group:run'] and got['endDate'] == '2027-06-30' and queued == [1]
    assert on(alice, lambda d: d.execute('SELECT line FROM ChallengeTrail').fetchone()[0]) == before


def test_a_challenge_keeps_its_kind(linked):
    alice, tom, _, _ = linked
    assert suggest(tom, metric='trail', every='1')[0].startswith('You cannot change the type of a challenge')
    was = good(alice)['was']
    kind = {**was, 'metric': 'trail', 'sports': None}
    assert post(alice, 'a-for-tom', **good(alice, was=kind, now={**kind, 'name': 'x'})) == 400


# ── The pages ──

def _friends_challenge(client, **cols):      # noqa: F811
    """Alice's challenge, joined here; or with mine=1, one of ours with Sam in it and a suggestion from them."""
    with client.application.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Alice', 'https://alice.example', 'a-for-tom')")
        c = {'uid': '0123456789abcdef', 'riderId': 1, 'metric': 'climb', 'sport': 'ride', 'startDate': '2026-10-01', 'endDate': '2036-10-31',
             'name': 'October climbing', 'joined': 1, 'creatorName': 'Alice', 'viaFriendId': 1, **cols}
        d.execute(f"INSERT INTO Challenge ({','.join(c)}) VALUES ({','.join('?' * len(c))})", list(c.values()))
        d.execute('INSERT INTO ChallengeMember (challengeId, friendId) VALUES (1, 1)')
        d.commit()


def test_the_member_suggests_from_the_page(client, monkeypatch):      # noqa: F811
    _friends_challenge(client)
    sent = []
    monkeypatch.setattr(peer_http, 'post_peer', lambda url, h, payload, timeout=15: sent.append(payload) or (200, {'ok': True, 'status': 'open'}))
    assert '/challenges/1/suggest' in client.get('/challenges').get_data(as_text=True)
    html = client.get('/challenges/1/suggest').get_data(as_text=True)
    assert 'Suggest a change to October climbing' in html and 'name="tokens"' not in html and 'value="2036-10-31"' in html
    seen = html.split('name="seen" value="')[1].split('"')[0]
    r = client.post('/challenges/1/suggest', data={**OCTOBER, 'endDate': '2036-11-07', 'rider': '1', 'seen': seen})
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Sent to Alice' in html and 'Alice can accept or turn down the change' in html and 'Withdraw' in html and '7 Nov 2036' in html
    assert sent[0]['now']['endDate'] == '2036-11-07' and sent[0]['was']['endDate'] == '2036-10-31'
    client.post('/challenges/suggestions/1/withdraw', data={'rider': '1'})
    assert 'for Alice to accept' not in client.get('/challenges').get_data(as_text=True)
    assert client.get('/challenges/1/edit').status_code == 404                                    # Edit is still the starter's


def test_a_failed_suggestion_says_why_on_the_form(client, monkeypatch):      # noqa: F811
    _friends_challenge(client)
    monkeypatch.setattr(peer_http, 'post_peer', lambda *a, **kw: (404, {}))
    r = client.post('/challenges/1/suggest', data={**OCTOBER, 'endDate': '2036-11-07', 'rider': '1'})
    assert 'too old to get suggestions' in client.get(r.headers['Location']).get_data(as_text=True)


def test_no_button_or_page_for_an_invitation(client):      # noqa: F811
    _friends_challenge(client, joined=0)
    assert '/challenges/1/suggest' not in client.get('/challenges').get_data(as_text=True)
    assert client.get('/challenges/1/suggest').status_code == 302
    assert client.get('/challenges/7/suggest').status_code == 404


def test_the_starter_answers_from_the_page(client):      # noqa: F811
    _friends_challenge(client, mine=1, viaFriendId=None, creatorName=None)
    with client.application.app_context():
        d = database.get_db()
        body = {'rid': 'ab' * 12, 'uid': '0123456789abcdef'}
        body['was'] = suggestions.details(d, d.execute('SELECT * FROM Challenge').fetchone())
        body['now'] = {**body['was'], 'name': '<b>Bold</b>', 'endDate': '2036-11-07'}
        assert suggestions.receive(d, 1, body)[0] == 200
        d.commit()
    html = client.get('/challenges').get_data(as_text=True)
    assert 'Alice suggests a change to October climbing' in html and '&lt;b&gt;Bold&lt;/b&gt;' in html and '<b>Bold' not in html
    seen = html.split('name="seen" value="')[1].split('"')[0]
    r = client.post('/challenges/suggestions/1/accept', data={'rider': '1', 'seen': seen})
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Changed, as Alice suggested' in html and '7 Nov 2036' in html
    r = client.post('/challenges/suggestions/1/decline', data={'rider': '1'})
    assert 'That suggestion does not exist now' in client.get(r.headers['Location']).get_data(as_text=True)
    assert client.post('/challenges/suggestions/1/other', data={'rider': '1'}).status_code == 404


# ── The step ──

def test_step_53_adds_the_table_and_touches_nothing_else(tmp_path):
    import sqlite3
    from flask import Flask
    path = tmp_path / 'h.db'
    app = Flask('t')
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()
    conn = sqlite3.connect(path)
    conn.execute('DROP TABLE ChallengeSuggestion')
    conn.execute("INSERT INTO Challenge (id, uid, name, metric) VALUES (1, 'aa', 'Kept', 'climb')")
    conn.execute('PRAGMA user_version = 52')
    conn.commit()
    conn.close()
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        assert d.execute('SELECT COUNT(*) FROM ChallengeSuggestion').fetchone()[0] == 0
        assert d.execute('SELECT name FROM Challenge').fetchone()[0] == 'Kept'
    assert database.STEPS[52] == (database._step_53, False) and database.LATEST >= 53
