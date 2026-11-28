"""One row for one segment, however many have it (services/segment_sources.py): a friend's segment line that is the same as one here is another
source of it, not a second row; removing a friend removes only their sources; a kept segment is ours; database step 21 merges the copies
already here; Not the same splits one back off. Three linked throwaway instances (Tom, Alex and Sam), the feed between them in memory."""
import json

from services import segment_race, segment_sources, segments
from tests.test_segment_race import add_ride, add_segment, fid, on, pair, rows, sync, trio, up     # noqa: F401  (fixtures)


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
