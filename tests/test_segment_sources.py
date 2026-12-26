"""One row for one segment, however many have it (services/segment_sources.py): a friend's segment line that is the same as one here is another
source of it, not a second row; removing a friend removes only their sources; a kept segment is ours; database step 21 merges the copies
already here; Merge with makes one of two it takes for different; Not the same splits one back off. Three linked throwaway instances (Tom, Alex and Sam), the feed between them in memory."""
import json

import pytest

from services import segment_race, segment_sources, segments
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)
from tests.test_segment_race import add_ride, add_segment, at, fid, in_app, on, pair, rows, sync, trio, up     # noqa: F401  (fixtures)


def segs(app):
    """(name, friendId) of each segment here, ours with friendId None."""
    return rows(app, 'SELECT name, friendId FROM Segment ORDER BY id')


def sources(app):
    return rows(app, 'SELECT f.name, s.name FROM SegmentSource x JOIN Friend f ON f.id = x.friendId JOIN Segment s ON s.id = x.segmentId '
                     'ORDER BY f.name')


def label(app, sid):
    return on(app, lambda d: segment_sources.holders(d, [sid])[sid]['label'])


def only_id(app):
    return rows(app, 'SELECT id FROM Segment')[0][0]


def feed(app, token):
    lines = app.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': token}).get_data(as_text=True).splitlines()
    return [json.loads(x) for x in lines]


# ── On sync ──────────────────────────────────────────────────────

def test_a_friends_segment_the_same_as_ours_adds_a_source_not_a_row(trio):
    tom, alex = trio['Tom'], trio['Alex']
    hill = on(tom, lambda d: add_segment(d, 'Our hill'))
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None)]                      # still ours, still our name
    assert sources(tom) == [('Alex', 'Our hill')]
    assert label(tom, hill) == 'Yours and Alex’s'
    # one leaderboard: both efforts on the one row, a PR each
    assert rows(tom, 'SELECT activityId, isPR FROM SegmentEffort ORDER BY activityId') == [('f1_a1', 1), ('t1', 1)]


def test_two_friends_sending_the_same_one_make_one_row(trio):
    tom, alex, sam = trio['Tom'], trio['Alex'], trio['Sam']
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    on(sam, lambda d: add_segment(d, 'Sam hill'))
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    sync(tom, 'Alex')
    sync(tom, 'Sam')
    assert segs(tom) == [('Alex hill', fid(tom, 'Alex'))]          # the first in leads: its name
    assert sources(tom) == [('Alex', 'Alex hill'), ('Sam', 'Alex hill')]
    assert label(tom, only_id(tom)) == 'From Alex and Sam'
    assert rows(tom, 'SELECT COUNT(*) FROM SegmentEffort') == [(1,)]
    sync(tom, 'Sam')                                                 # again: nothing changes
    assert len(segs(tom)) == 1


def test_a_sibling_with_the_same_ends_stays_separate(trio):
    tom, alex = trio['Tom'], trio['Alex']
    on(tom, lambda d: add_segment(d, 'Road'))
    on(alex, lambda d: add_segment(d, 'Track', bulge=35))           # the same ends, the other way down the hill 35 m off
    sync(tom, 'Alex')
    assert segs(tom) == [('Road', None), ('Track', fid(tom, 'Alex'))]


def test_a_friend_moving_their_copy_of_ours_takes_their_source_off(trio):
    tom, alex = trio['Tom'], trio['Alex']
    on(tom, lambda d: add_segment(d, 'Our hill'))
    theirs = on(alex, lambda d: add_segment(d, 'Alex hill'))
    sync(tom, 'Alex')
    assert len(segs(tom)) == 1
    moved = [[p[0], p[1] + 0.03] for p in json.loads(rows(alex, 'SELECT polyline FROM Segment')[0][0])]    # 2 km west
    on(alex, lambda d: d.execute('UPDATE Segment SET startLng=startLng+0.03, endLng=endLng+0.03, polyline=? WHERE id=?',
                                 [json.dumps(moved), theirs]))
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None), ('Alex hill', fid(tom, 'Alex'))]   # ours stays; theirs is a segment of its own now
    assert sources(tom) == [('Alex', 'Alex hill')]


# ── Removing a friend, and keeping ───────────────────────────────

def test_removing_a_friend_keeps_what_someone_else_sends_and_what_we_kept(trio):
    tom, alex, sam = trio['Tom'], trio['Alex'], trio['Sam']
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    on(sam, lambda d: add_segment(d, 'Sam hill'))
    on(alex, lambda d: add_segment(d, 'Lane', x=2000))
    on(alex, lambda d: add_segment(d, 'Kept', x=4000))
    for x in (0, 2000, 4000):
        on(tom, lambda d: add_ride(d, f't{x}', '2026-10-05', up(6, x=x)))
    sync(tom, 'Alex')
    sync(tom, 'Sam')
    kept = rows(tom, "SELECT id FROM Segment WHERE name='Kept'")[0][0]
    assert on(tom, lambda d: segment_sources.keep(d, kept))
    assert rows(tom, 'SELECT COUNT(*) FROM SegmentEffort') == [(3,)]
    assert on(tom, lambda d: segment_sources.counts(d, 1)) == {'theirs': 2, 'only': 1}
    resp = tom.test_client().post(f"/friends/{fid(tom, 'Alex')}/delete")
    assert resp.status_code == 302
    # the hill Sam sends stays, led by Sam now (with Sam's name for it); the one we kept stays ours; the lane only Alex sent goes, with its effort
    assert segs(tom) == [('Sam hill', fid(tom, 'Sam')), ('Kept', None)]
    assert sources(tom) == [('Sam', 'Sam hill')]
    assert rows(tom, "SELECT e.activityId FROM SegmentEffort e ORDER BY 1") == [('t0',), ('t4000',)]


def test_removing_a_friend_and_keeping_their_segments(trio):
    tom, alex = trio['Tom'], trio['Alex']
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    sync(tom, 'Alex')
    tom.test_client().post(f"/friends/{fid(tom, 'Alex')}/delete", data={'keepSegments': '1'})
    assert segs(tom) == [('Alex hill', None)]
    assert rows(tom, 'SELECT activityId, isPR FROM SegmentEffort') == [('t1', 1)]


def test_a_kept_segment_goes_on_our_feed_and_its_friend_matches_it_to_their_own(trio):
    tom, alex = trio['Tom'], trio['Alex']
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=1'))
    sync(tom, 'Alex')
    assert [x for x in feed(tom, 'tom-for-alex') if x['type'] == 'segment'] == []      # a friend's isn't sent on
    assert on(tom, lambda d: segment_sources.keep_all(d, fid(tom, 'Alex'))) == 1
    assert [x['name'] for x in feed(tom, 'tom-for-alex') if x['type'] == 'segment'] == ['Alex hill']
    sync(alex, 'Tom')
    assert segs(alex) == [('Alex hill', None)]                    # their own, with Tom as a source: not a copy "from Tom"
    assert sources(alex) == [('Tom', 'Alex hill')]
    assert label(alex, only_id(alex)) == 'Yours and Tom’s'


# ── Not the same ─────────────────────────────────────────────────

def test_not_the_same_splits_a_source_off_and_it_stays_apart(trio, monkeypatch):
    tom, alex = trio['Tom'], trio['Alex']
    queued = []
    import routes.segments
    monkeypatch.setattr(routes.segments, 'queue_scan', lambda db, ids=None: queued.append(ids))
    hill = on(tom, lambda d: add_segment(d, 'Our hill'))
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    sync(tom, 'Alex')
    new = on(tom, lambda d: segment_sources.split(d, hill, fid(tom, 'Alex')))
    assert new and queued == [[new]]
    assert segs(tom) == [('Our hill', None), ('Alex hill', fid(tom, 'Alex'))]
    assert sources(tom) == [('Alex', 'Alex hill')]
    sync(tom, 'Alex')
    assert len(segs(tom)) == 2                                      # found by its source: not merged again
    assert on(tom, lambda d: segment_sources.split(d, new, fid(tom, 'Alex'))) is None       # the only copy: nothing to split it from


# ── Merge with ───────────────────────────────────────────────────

def add_line(d, name, y0, y1, x=0, down=False):
    """A segment along the hill (add_segment's is 200 to 1400 m north) from y0 to y1, or back down it."""
    shape = [at(x, y) for y in range(y0, y1 + 1, 50)]
    if down:
        shape.reverse()
    sid = d.execute("INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport) "
                    "VALUES (?,?,?,?,?,?,50,?,'ride')", [name, *shape[0], *shape[-1], y1 - y0, json.dumps(shape)]).lastrowid
    segments.scan_all_activities(d, [sid])
    return sid


def by_name(app, name):
    return rows(app, 'SELECT id FROM Segment WHERE name=?', [name])[0][0]


def offered(app, sid):
    return on(app, lambda d: [m['name'] for m in segment_sources.mergeable(d, d.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone())])


def merge(app, sid, other):
    return on(app, lambda d: segment_sources.merge_by_hand(d, sid, other))


def efforts(app):
    return rows(app, 'SELECT s.name, e.activityId, e.isPR FROM SegmentEffort e JOIN Segment s ON s.id = e.segmentId ORDER BY 1, 2')


@pytest.fixture
def longer(trio, monkeypatch):
    """Tom's hill, and Alex's of the same hill, drawn 200 m longer: two segments on Tom's Headwind. (tom, alex, hill, theirs, queued)"""
    import routes.segments
    queued = []
    monkeypatch.setattr(routes.segments, 'queue_scan', lambda db, ids=None: queued.append(ids))
    tom, alex = trio['Tom'], trio['Alex']
    hill = on(tom, lambda d: add_segment(d, 'Our hill'))
    on(alex, lambda d: add_line(d, 'Alex hill', 200, 1600))
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None), ('Alex hill', 1)]
    return tom, alex, hill, by_name(tom, 'Alex hill'), queued


def test_merge_with_offers_the_same_hill_drawn_longer_and_nothing_else(longer):
    tom, _, hill, theirs, _ = longer

    def more(d):
        for name, y0, y1, x, down in (('Down', 200, 1400, 0, True), ('Beside', 200, 1400, 300, False), ('Steep bit', 600, 1000, 0, False),
                                      ('Ours too', 200, 1550, 0, False)):
            add_line(d, name, y0, y1, x, down)
        d.execute("UPDATE Segment SET friendId=1, sourceSegId=id+500 WHERE name IN ('Down', 'Beside', 'Steep bit')")
        d.execute("""INSERT INTO SegmentSource (friendId, sourceSegId, segmentId, name, startLat, startLng, endLat, endLng, distanceM, polyline, family)
                     SELECT 1, id+500, id, name, startLat, startLng, endLat, endLng, distanceM, polyline, sport FROM Segment WHERE sourceSegId > 500""")
    on(tom, more)
    assert offered(tom, hill) == ['Alex hill']          # 'Ours too' is only ours: that can be deleted instead
    assert offered(tom, theirs) == ['Ours too', 'Our hill']         # the most alike first
    on(tom, lambda d: d.execute("UPDATE Segment SET sport='foot' WHERE id=?", [theirs]))
    assert offered(tom, hill) == []                     # another sport


@pytest.mark.parametrize('from_theirs', [False, True])
def test_a_merge_keeps_ours_and_its_times_and_the_next_sync_leaves_it(longer, from_theirs):
    tom, alex, hill, theirs, _ = longer
    ours_before = [e for e in efforts(tom) if e[0] == 'Our hill']
    on(tom, lambda d: d.execute("INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, startSecs) VALUES (?, 'x', '2026-10-01', 9, 0)",
                                [theirs]))
    assert merge(tom, *((theirs, hill) if from_theirs else (hill, theirs))) == hill
    assert segs(tom) == [('Our hill', None)] and label(tom, hill) == 'Yours and Alex’s'
    assert efforts(tom) == ours_before == [('Our hill', 't1', 1)]       # a time over another line doesn't come across
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None)]
    # Alex's rename, and a small move of their finish, leave it merged; a move to another place takes it off
    on(alex, lambda d: d.execute("UPDATE Segment SET name='Alex climb', endLat=endLat+0.0001"))
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None)]
    moved = [at(3000, y) for y in range(200, 1601, 50)]
    on(alex, lambda d: d.execute('UPDATE Segment SET startLat=?, startLng=?, endLat=?, endLng=?, polyline=?', [*moved[0], *moved[-1], json.dumps(moved)]))
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None), ('Alex climb', 1)]


def test_not_the_same_undoes_a_merge(longer):
    tom, _, hill, theirs, queued = longer
    merge(tom, hill, theirs)
    new = on(tom, lambda d: segment_sources.split(d, hill, 1))
    assert segs(tom) == [('Our hill', None), ('Alex hill', 1)] and queued == [[new]]
    assert rows(tom, 'SELECT ROUND(distanceM) FROM Segment WHERE id=?', [new]) == [(1400,)]
    sync(tom, 'Alex')
    assert len(segs(tom)) == 2
    assert merge(tom, hill, 999) is None and merge(tom, 999, hill) is None and merge(tom, hill, hill) is None


def test_two_copies_from_one_friend_come_off_one_at_a_time(longer):
    tom, alex, hill, theirs, _ = longer
    on(alex, lambda d: add_segment(d, 'Alex short'))
    sync(tom, 'Alex')                                               # the same as ours: merged without asking
    merge(tom, hill, theirs)
    parts = on(tom, lambda d: segment_sources.separable(d, d.execute('SELECT * FROM Segment WHERE id=?', [hill]).fetchone()))
    assert sorted((p['who'], p['name'], p['by_hand']) for p in parts) == [('Alex', 'Alex hill', True), ('Alex', 'Alex short', False)]
    source = next(p['source'] for p in parts if p['by_hand'])
    on(tom, lambda d: segment_sources.split(d, hill, 1, source))
    assert segs(tom) == [('Our hill', None), ('Alex hill', 1)]


def test_the_page_it_was_asked_from_stays_when_both_are_from_friends_and_the_other_leads_with_its_own_line_after(longer, trio):
    tom, _, hill, theirs, queued = longer
    on(tom, lambda d: d.execute('DELETE FROM Segment WHERE id=?', [hill]))
    on(trio['Sam'], lambda d: add_segment(d, 'Sam hill'))
    sync(tom, 'Sam')
    sams = by_name(tom, 'Sam hill')
    assert merge(tom, sams, theirs) == sams
    assert segs(tom) == [('Sam hill', 2)] and label(tom, sams) == 'From Alex and Sam'
    on(tom, lambda d: segment_sources.forget_friend(d, 2))          # only Alex's is left: with Alex's line, matched again
    assert rows(tom, 'SELECT id, name, friendId, ROUND(distanceM) FROM Segment') == [(sams, 'Alex hill', 1, 1400)]
    assert queued == [[sams]]


def test_a_race_keeps_the_line_it_was_started_with(longer):
    tom, _, hill, theirs, _ = longer
    before = [e for e in efforts(tom) if e[0] == 'Alex hill']

    def race(d):
        d.execute("INSERT INTO Challenge (id, uid, name, metric, sport, startDate, endDate, segClass) VALUES (1, 'u1', 'Hills', 'segments', 'ride', "
                  "'2026-10-01', '2026-10-31', 'bike')")
        d.execute("""INSERT INTO ChallengeSegment (challengeId, position, segmentId, name, startLat, startLng, endLat, endLng, distanceM, polyline, family)
                     SELECT 1, 1, id, name, startLat, startLng, endLat, endLng, distanceM, polyline, sport FROM Segment WHERE id=?""", [theirs])
    on(tom, race)
    assert merge(tom, hill, theirs) == hill
    assert rows(tom, 'SELECT segmentId FROM ChallengeSegment') == [(theirs,)]
    assert rows(tom, 'SELECT id, challengeOnly FROM Segment') == [(hill, 0), (theirs, 1)]
    assert before and [e for e in efforts(tom) if e[0] == 'Alex hill'] == before
    sync(tom, 'Alex')
    assert rows(tom, 'SELECT id, challengeOnly FROM Segment') == [(hill, 0), (theirs, 1)]


def test_the_page_offers_merge_with_and_then_not_the_same(client):
    def two(d):
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Alex', 'https://alex.example', 'x')")
        hill = add_segment(d, 'Our hill')
        shape = [at(0, y) for y in range(200, 1601, 50)]
        theirs = segment_sources.store(d, 1, {'id': 7, 'name': 'Alex hill', 'startLat': shape[0][0], 'startLng': shape[0][1], 'endLat': shape[-1][0],
                                              'endLng': shape[-1][1], 'distanceM': 1400, 'polyline': shape, 'family': 'ride'})
        return hill, theirs
    hill, theirs = in_app(client, two)
    for sid in (hill, theirs):
        page = client.get(f'/segments/{sid}').get_data(as_text=True)
        assert 'Merge with…' in page and 'Our hill (1.20 km) stays' in page and 'Alex hill (1.40 km) goes' in page
    for bad in ({}, {'other': 'x'}, {'other': hill}, {'other': 999}):
        assert client.post(f'/segments/{hill}/merge', data=bad).status_code == 400
    resp = client.post(f'/segments/{theirs}/merge', data={'other': hill})
    assert resp.status_code == 302 and resp.location.endswith(f'/segments/{hill}')
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'Merge with…' not in page and 'You merged the copy from Alex by hand' in page and 'Not the same as Alex’s' in page
    resp = client.post(f'/segments/{hill}/split', data={'friend': 1, 'source': 7})
    assert resp.status_code == 302 and 'Alex hill' in client.get(resp.location).get_data(as_text=True)


# ── The merge step (database step 21) ────────────────────────────

def test_the_merge_step_moves_efforts_and_race_links_without_repeating_one(trio):
    tom = trio['Tom']
    ours = on(tom, lambda d: add_segment(d, 'Our hill'))
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    alex = fid(tom, 'Alex')

    def before(d):          # as a database from before sources has it: Alex's copy a second row, with efforts of its own
        shape = d.execute('SELECT * FROM Segment WHERE id=?', [ours]).fetchone()
        theirs = d.execute('''INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport,
                                                   friendId, sourceSegId) VALUES ('Alex hill',?,?,?,?,?,40,?,'ride',?,77)''',
                           [shape['startLat'], shape['startLng'], shape['endLat'], shape['endLng'], shape['distanceM'], shape['polyline'],
                            alex]).lastrowid
        segments.scan_all_activities(d, [theirs])
        d.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, rawData, riderId) VALUES "
                  "('old', 'old', 'Ride', 'Ride', '2026-09-01', '2026-09-01', '{}', 1)")
        d.execute("INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, startSecs) VALUES (?, 'old', '2026-09-01', 400, 0)",
                  [theirs])
        d.execute("INSERT INTO Challenge (uid, name, metric, sport, startDate, endDate, segClass) VALUES ('u1', 'Hills', 'segments', 'ride', "
                  "'2026-10-01', '2026-10-31', 'bike')")
        cid = d.execute('SELECT last_insert_rowid()').fetchone()[0]
        d.execute("INSERT INTO ChallengeSegment (challengeId, position, segmentId, name, startLat, startLng, endLat, endLng, distanceM, family) "
                  "VALUES (?, 1, ?, 'Alex hill', ?, ?, ?, ?, ?, 'ride')",
                  [cid, theirs, shape['startLat'], shape['startLng'], shape['endLat'], shape['endLng'], shape['distanceM']])
        d.execute('DELETE FROM SegmentSource')
        return theirs
    theirs = on(tom, before)
    assert rows(tom, 'SELECT segmentId, activityId FROM SegmentEffort ORDER BY segmentId, activityId') == \
        [(ours, 't1'), (theirs, 'old'), (theirs, 't1')]
    assert on(tom, segment_sources.merge_all) == 1
    assert segs(tom) == [('Our hill', None)]
    assert sources(tom) == [('Alex', 'Our hill')]
    assert rows(tom, 'SELECT segmentId FROM ChallengeSegment') == [(ours,)]
    # t1 once (the copy's repeat dropped); 'old', only on theirs, moved across and the PR picked again
    assert rows(tom, 'SELECT activityId, isPR FROM SegmentEffort ORDER BY activityId') == [('old', 0), ('t1', 1)]
    assert on(tom, segment_sources.merge_all) == 0                  # run again: nothing more
    # and Alex's line is found by the source the step made, so it stays one
    on(trio['Alex'], lambda d: add_segment(d, 'Alex hill'))
    on(tom, lambda d: d.execute('UPDATE SegmentSource SET sourceSegId=(SELECT 1) WHERE friendId=?', [alex]))
    sync(tom, 'Alex')
    assert segs(tom) == [('Our hill', None)]


def test_the_merge_step_never_merges_two_of_ours(trio):
    tom = trio['Tom']
    on(tom, lambda d: add_segment(d, 'One'))
    on(tom, lambda d: add_segment(d, 'Two'))
    assert on(tom, segment_sources.merge_all) == 0
    assert segs(tom) == [('One', None), ('Two', None)]


# ── Who has it ───────────────────────────────────────────────────

def test_the_label_says_who_has_it():
    assert segment_sources.label(True, []) is None
    assert segment_sources.label(True, ['Sam']) == 'Yours and Sam’s'
    assert segment_sources.label(True, ['Sam', 'Alex']) == 'Yours, Sam’s and Alex’s'
    assert segment_sources.label(False, ['Sam']) == 'From Sam'
    assert segment_sources.label(False, ['Sam', 'Alex', 'Jo']) == 'From Sam, Alex and Jo'


def test_the_race_picker_offers_one_row_with_who_has_it(trio):
    tom, alex = trio['Tom'], trio['Alex']
    on(tom, lambda d: add_segment(d, 'Our hill'))
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    sync(tom, 'Alex')
    assert [(s['name'], s['holders']) for s in on(tom, lambda d: segment_race.pickable(d, 1))] == [('Our hill', 'Yours and Alex’s')]
