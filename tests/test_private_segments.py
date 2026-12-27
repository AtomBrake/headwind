"""Private segments (Segment.private): one of ours that never goes to friends. The feed leaves it out for every token; a race can't be started
on it (segment_race.pickable, picked); and a friend's Headwind drops it at its next complete sync (segment_sources.forget_unsent), with its
efforts, unless they kept it, or a race has it. A sync that stops early drops nothing; made shared again, it goes out again. Linked throwaway
instances (Tom, Alex and Sam), the feed between them in memory, and the whole app for the pages."""
import io
import json
from datetime import date

from routes import friends
from services import segment_race, segment_sources
from tests.test_segment_race import (add_ride, add_segment, cid, fid, in_app, join, on, pair, picker, race, rows, start, sync, ticks, trio,  # noqa: F401
                                     up, walk)
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)


def segment_lines(app, token):
    lines = app.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': token}).get_data(as_text=True).splitlines()
    return [json.loads(x)['name'] for x in lines if json.loads(x)['type'] == 'segment']


def private(app, sid, on_=1):
    on(app, lambda d: d.execute('UPDATE Segment SET private=? WHERE id=?', [on_, sid]))


def segs(app):
    """(name, friendId, challengeOnly) of each segment here."""
    return rows(app, 'SELECT name, friendId, challengeOnly FROM Segment ORDER BY id')


def efforts(app):
    return rows(app, 'SELECT s.name, e.activityId FROM SegmentEffort e JOIN Segment s ON s.id = e.segmentId ORDER BY 1, 2')


# ── Never sent ───────────────────────────────────────────────────

def test_a_private_segment_isnt_in_the_feed_for_any_token(trio):
    tom = trio['Tom']
    hill = on(tom, add_segment)
    on(tom, lambda d: add_segment(d, 'Lane', x=2000))
    assert segment_lines(tom, 'tom-for-alex') == segment_lines(tom, 'tom-for-sam') == ['Hill', 'Lane']
    private(tom, hill)
    assert segment_lines(tom, 'tom-for-alex') == segment_lines(tom, 'tom-for-sam') == ['Lane']


def test_a_private_segment_cant_be_picked_for_a_race(pair):
    tom, _ = pair
    hill = on(tom, add_segment)
    far = on(tom, lambda d: add_segment(d, 'Far', x=5000))
    private(tom, hill)
    assert [s['name'] for s in on(tom, lambda d: segment_race.pickable(d, 1))] == ['Far']
    assert [s['id'] for s in on(tom, lambda d: segment_race.candidates(d, 1))['segments']] == [far]
    assert start(tom, [far, hill]) == '“Hill” is private, thus Headwind cannot send it to friends.'
    assert start(tom, [far]) is None


def test_the_picker_race_these_and_the_segment_page_leave_a_private_one_out(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    far = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    in_app(client, lambda d: add_ride(d, 'loop', today, walk([(5000, 0, 5), (5000, 1600, 5), (0, 1600, 20), (0, 0, 20), (0, 1600, 9)])))
    assert ticks(client.get('/activities/loop').get_data(as_text=True)) == [(far, 1), (hill, 2)]     # the order ridden
    assert client.post(f'/segments/{hill}/private', data={'private': '1'}).status_code == 302
    assert ticks(client.get('/activities/loop').get_data(as_text=True)) == [(far, 1)]
    assert [s['id'] for s in picker(client)['segments']] == [far]
    assert picker(client, f'segment={hill}')['picks'] == []
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'raceDraftData' not in page and f'segment={hill}"' not in page.replace(f'/planner/?segment={hill}"', '')     # the planner is the athlete's own
    assert 'disabled\n     title="This segment is private, and a race sends its segments to all people in it' in page
    assert '<b>🔒 Private.</b>' in page and 'Share with friends' in page
    assert '🔒' in client.get('/segments').get_data(as_text=True).split('Hill</a>', 1)[1].split('</div>', 1)[0]
    assert client.post(f'/segments/{hill}/private', data={'private': '0'}).status_code == 302
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'raceDraftData' in page and '🔒 Make private' in page and '<b>🔒 Private.</b>' not in page


def test_only_our_own_can_be_made_private(client):
    hill = in_app(client, add_segment)
    assert client.post(f'/segments/{hill}/private', data={'private': 'yes'}).status_code == 400
    in_app(client, lambda d: d.execute("INSERT INTO Friend (id, name, url) VALUES (7, 'Sam', 'https://sam.example')"))
    in_app(client, lambda d: d.execute('UPDATE Segment SET friendId=7, sourceSegId=3 WHERE id=?', [hill]))
    assert client.post(f'/segments/{hill}/private', data={'private': '1'}).status_code == 400
    assert 'Make private' not in client.get(f'/segments/{hill}').get_data(as_text=True)


def test_the_toggle_says_who_has_it_as_their_own_and_asks_first_for_one_in_a_race(client):
    hill = in_app(client, add_segment)
    in_app(client, lambda d: d.execute("INSERT INTO Friend (id, name, url) VALUES (7, 'Sam', 'https://sam.example')"))
    in_app(client, lambda d: d.execute("INSERT INTO SegmentSource (friendId, sourceSegId, segmentId, name, startLat, startLng, endLat, endLng, "
                                       "family) SELECT 7, 3, id, 'Sam hill', startLat, startLng, endLat, endLng, 'ride' FROM Segment WHERE id=?",
                                       [hill]))
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'except Sam, who has it as their own' in page
    assert 'they keep it if you make it private' in ' '.join(page.split())
    assert 'is in the race' not in page                               # nothing to ask yet
    today = date.today().isoformat()
    assert client.post('/challenges', data={'metric': 'segments', 'segClass': 'bike', 'segments': str(hill), 'startDate': today,
                                            'endDate': today, 'name': 'Spring hills'}).status_code == 302
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'data-confirm="This segment is in the race Spring hills. Make it private? The race keeps it, because the friends in the race already have it.' in page
    client.post(f'/segments/{hill}/private', data={'private': '1'})
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'Sam already has it as their own, thus it stays on their Headwind.' in ' '.join(page.split())


# ── Taken back from friends ──────────────────────────────────────

def test_making_it_private_takes_it_off_a_friend_at_their_next_complete_sync_with_its_efforts(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_segment(d, 'Lane', x=2000))
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    on(alex, lambda d: add_ride(d, 'a2', '2026-10-07', up(8, x=2000)))
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', 1, 0), ('Lane', 1, 0)]
    assert efforts(alex) == [('Hill', 'a1'), ('Lane', 'a2')]
    private(tom, hill)
    sync(alex, 'Tom')
    assert segs(alex) == [('Lane', 1, 0)]
    assert efforts(alex) == [('Lane', 'a2')]
    assert rows(alex, 'SELECT s.name FROM SegmentSource x JOIN Segment s ON s.id = x.segmentId') == [('Lane',)]
    assert efforts(tom) == []                                       # Tom's own are as they were: none here, Alex's rides aren't synced


def test_a_sync_that_stops_early_removes_nothing(pair, monkeypatch):
    tom, alex = pair
    hill = on(tom, add_segment)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(alex, 'Tom')
    private(tom, hill)
    whole = friends.open_peer

    def cut(url, headers, timeout):                                # the feed stops before its 'end' line
        return io.BytesIO(b''.join(x for x in whole(url, headers, timeout).readlines() if b'"type": "end"' not in x))
    monkeypatch.setattr(friends, 'open_peer', cut)
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', 1, 0)] and efforts(alex) == [('Hill', 'a1')]

    def broken(url, headers, timeout):                             # and one that breaks part-way
        raise OSError('connection reset')
    monkeypatch.setattr(friends, 'open_peer', broken)
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', 1, 0)] and efforts(alex) == [('Hill', 'a1')]
    monkeypatch.setattr(friends, 'open_peer', whole)
    sync(alex, 'Tom')
    assert segs(alex) == []


def test_a_kept_copy_stays_and_making_it_public_sends_it_again(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    lane = on(tom, lambda d: add_segment(d, 'Lane', x=2000))
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    on(alex, lambda d: add_ride(d, 'a2', '2026-10-07', up(8, x=2000)))
    sync(alex, 'Tom')
    kept = rows(alex, "SELECT id FROM Segment WHERE name='Hill'")[0][0]
    assert on(alex, lambda d: segment_sources.keep(d, kept))
    private(tom, hill)
    private(tom, lane)
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', None, 0)]                         # theirs to keep; the lane they didn't keep goes
    assert efforts(alex) == [('Hill', 'a1')]
    assert rows(alex, 'SELECT COUNT(*) FROM SegmentSource') == [(0,)]
    # Tom follows Alex too: Alex's kept copy comes back to Tom as Alex's, so Tom's page can say Alex has it
    sync(tom, 'Alex')
    assert on(tom, lambda d: segment_sources.holders(d, [hill])[hill]['label']) == 'Yours and Alex’s'

    private(tom, hill, 0)
    private(tom, lane, 0)
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', None, 0), ('Lane', 1, 0)]          # the lane is sent again, and matched again
    assert efforts(alex) == [('Hill', 'a1'), ('Lane', 'a2')]
    assert rows(alex, 'SELECT s.name FROM SegmentSource x JOIN Segment s ON s.id = x.segmentId ORDER BY 1') == [('Hill',), ('Lane',)]


def test_unticking_segments_on_the_code_takes_them_back_and_another_friend_who_sends_it_keeps_it(trio):
    tom, alex, sam = trio['Tom'], trio['Alex'], trio['Sam']
    on(tom, add_segment)
    on(tom, lambda d: add_segment(d, 'Lane', x=2000))
    on(sam, lambda d: add_segment(d, 'Sam hill'))
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(alex, 'Tom')
    sync(alex, 'Sam')
    assert segs(alex) == [('Hill', fid(alex, 'Tom'), 0), ('Lane', fid(alex, 'Tom'), 0)]
    on(tom, lambda d: d.execute("UPDATE FeedToken SET shareSegments=0 WHERE name='Alex'"))
    sync(alex, 'Tom')
    assert segs(alex) == [('Sam hill', fid(alex, 'Sam'), 0)]           # Sam still sends the hill: it stays, led by Sam
    assert efforts(alex) == [('Sam hill', 'a1')]


def test_one_in_a_race_stays_for_the_race_with_its_efforts(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    assert start(tom, [hill]) is None
    sync(alex, 'Tom')
    join(alex)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(alex, 'Tom')
    before = race(alex)
    private(tom, hill)
    assert segment_lines(tom, 'tom-for-alex') == []
    line = next(json.loads(x) for x in tom.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 'tom-for-alex'})
                .get_data(as_text=True).splitlines() if json.loads(x)['type'] == 'challenge')
    assert [s['name'] for s in line['segments']] == ['Hill']       # the race keeps the shape it was started with
    # and editing the race keeps it (it isn't pickable for a new one)
    kept = on(tom, lambda d: segment_race.picked(d, 1, [hill], 'bike', kept=segment_race.race_shapes(d, cid(tom))))
    assert [s['name'] for s in kept] == ['Hill']
    assert on(tom, lambda d: segment_race.picked(d, 1, [hill], 'bike')) == '“Hill” is private, thus Headwind cannot send it to friends.'
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', 1, 1)]                            # off Alex's Segments page, still in the race
    assert race(alex) == before
    private(tom, hill, 0)
    sync(alex, 'Tom')
    assert segs(alex) == [('Hill', 1, 0)] and race(alex) == before
    assert cid(alex)


# ── New segments start private ───────────────────────────────────

def test_new_segments_start_private_when_set(client):
    assert client.post('/settings/segment-privacy', data={'newSegmentsPrivate': '1'}).status_code == 302
    assert 'name="newSegmentsPrivate" value="1"\n    checked' in client.get('/settings/sharing').get_data(as_text=True)
    from tests.test_segment_race import line_shape
    shape = line_shape()
    r = client.post('/segments/create', data={'name': 'Made', 'startLat': shape[0][0], 'startLng': shape[0][1], 'endLat': shape[-1][0],
                                              'endLng': shape[-1][1], 'distanceM': 1200, 'sport': 'ride', 'polyline': json.dumps(shape)})
    assert r.status_code == 302
    assert in_app(client, lambda d: d.execute("SELECT private FROM Segment WHERE name='Made'").fetchone()[0]) == 1
    # one kept from a friend starts private too
    in_app(client, lambda d: d.execute("INSERT INTO Friend (id, name, url) VALUES (7, 'Sam', 'https://sam.example')"))
    theirs = in_app(client, lambda d: add_segment(d, 'Theirs', x=3000))
    in_app(client, lambda d: d.execute('UPDATE Segment SET friendId=7, sourceSegId=3 WHERE id=?', [theirs]))
    assert in_app(client, lambda d: segment_sources.keep(d, theirs))
    assert in_app(client, lambda d: d.execute('SELECT private FROM Segment WHERE id=?', [theirs]).fetchone()[0]) == 1
    # and off again: the ones here stay as they are
    client.post('/settings/segment-privacy', data={})
    assert in_app(client, segment_sources.starts_private) == 0
    assert in_app(client, lambda d: d.execute('SELECT COUNT(*) FROM Segment WHERE private=1').fetchone()[0]) == 2


def test_a_strava_import_starts_private_when_set(client):
    from services import segments
    from tests.test_segment_race import at
    in_app(client, lambda d: d.execute('UPDATE Settings SET newSegmentsPrivate=1 WHERE id=1'))
    in_app(client, lambda d: add_ride(d, 'r1', '2026-10-05', up(6)))
    made = in_app(client, lambda d: segments.import_strava(d, [{'Segment Name': 'Imported', 'Activity ID': 'r1',
                                                                'Starting Latitude': at(0, 200)[0], 'Starting Longitude': at(0, 200)[1],
                                                                'Ending Latitude': at(0, 1400)[0], 'Ending Longitude': at(0, 1400)[1]}]))
    assert len(made['created']) == 1
    assert in_app(client, lambda d: d.execute('SELECT private FROM Segment WHERE id=?', [made['created'][0]]).fetchone()[0]) == 1
