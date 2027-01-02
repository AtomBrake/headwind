"""Who has each segment. One Segment row for one segment, however many people have it: ours (made here, imported from our Strava export, or
kept from a friend) and each friend whose feed sends it as a 'segment' line (routes/friends.feed). A friend's line is a SegmentSource: their
segment's id on their instance, the segment here it is, and the shape and name they last sent. So a climb two of you imported from the same
Strava segments is one row, with one set of efforts, one leaderboard and one PR each, listed once ("Yours and Sam's", "From Sam and Alex").

Segment.friendId is NULL on ours. On one that isn't ours it is the friend whose copy the row follows, its lead (their name for it, their
shape), with sourceSegId their id for it; the lead is one of the sources too. An older Headwind opening the database reads those two as it
always did: ours are what it sends, a friend's says "from Sam" and goes when Sam does. It only can't tell the second friend's copy is the
same one, and adds it again.

A friend's line that isn't the same as anything here makes a new row, matched against every activity (matchPending). One that is the same
as a segment here (services/segments.same_segment: same family, ends within TOLERANCE_M, length within 5%, one line) becomes another source
of that one: ours first, then the nearest. When a friend changes their segment's shape, it moves only a segment they're the only source of
and that isn't ours; otherwise their source comes off and is placed again, as a segment of its own or a source of another. **Not the same**
(split) undoes a wrong guess: the source comes off as a segment of its own and is matched from scratch, and stays apart, being found by its
source from then on. **Merge with** (merge_by_hand) is the opposite, for one same_segment misses (a friend drew it longer, or with another
finish): that source has another line than its segment, and stays with it, also when the friend changes theirs a little. Removing a friend removes only their sources: a segment with nobody left that isn't ours goes, with its efforts.

A friend's feed lists every segment they share at every sync, by its id there and a version (a hash of its line, routes/friends._segment_lines),
and only the ones new or different here are fetched (outdated); a friend on a version before that sends every line. SegmentSource.version is
the one we last stored, NULL from such a friend. A change to how a line is read here (clean_line) that the segments already stored need too
has to set it to NULL, or they stay as they were read. One the feed stops listing (they made it private or deleted it, unticked Segments
on our code, or put a privacy zone round it) is taken back after a sync that arrived whole (forget_unsent): their source goes, and the segment
is settled as when they're removed. One we kept is ours and stays; one in a race stays for the race only (challengeOnly), with its efforts.
One deleted here stays away, and isn't fetched again, until the athlete restores it (services/segment_deleted).

Segment.private: one of ours that never goes to friends (routes/friends.feed leaves it out, segment_race.pickable doesn't offer it). Our own
pages, leaderboards and PRs are the same either way.
"""
import json
import sqlite3

from services.segments import (TOLERANCE_M, _haversine, _path_length_m, _refresh_prs, _window, clean_polyline, family, same_segment, sent_family, shared_line,
                               valid_coord)

SHAPE = ('startLat', 'startLng', 'endLat', 'endLng', 'distanceM', 'polyline', 'family')     # a change in any of these is a move
FIELDS = ('name', 'elevationGainM') + SHAPE
MERGE_SHARE = 0.5       # Merge with offers a segment when at least this share of the longer line runs along the other (segments.shared_line)
MERGE_MAX = 5           # ... and at most this many, the most alike first


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS SegmentSource (
        friendId       INTEGER NOT NULL REFERENCES Friend(id),
        sourceSegId    INTEGER NOT NULL,            -- the segment's id on the friend's instance
        segmentId      INTEGER NOT NULL REFERENCES Segment(id),
        name           TEXT,                        -- what they last sent: their name and shape for it
        startLat       REAL NOT NULL,
        startLng       REAL NOT NULL,
        endLat         REAL NOT NULL,
        endLng         REAL NOT NULL,
        distanceM      REAL,
        elevationGainM REAL,
        polyline       TEXT,
        family         TEXT NOT NULL,
        createdAt      TEXT DEFAULT (datetime('now')),
        version        TEXT,                        -- the version their feed gave that line (outdated); NULL: not known, so fetched again
        PRIMARY KEY (friendId, sourceSegId)
    )''')
    if 'version' not in {r[1] for r in db.execute('PRAGMA table_info(SegmentSource)').fetchall()}:
        db.execute('ALTER TABLE SegmentSource ADD COLUMN version TEXT')
    db.execute('CREATE INDEX IF NOT EXISTS idx_segsource_segment ON SegmentSource(segmentId)')


def ours(seg):
    return seg['friendId'] is None and not seg['challengeOnly']


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if f == f and abs(f) < 1e9 else None


def clean_line(obj):
    """A friend's 'segment' line, checked: the FIELDS and its 'id' there, or None for one with impossible ends or no id."""
    s = valid_coord(obj.get('startLat'), obj.get('startLng'))
    e = valid_coord(obj.get('endLat'), obj.get('endLng'))
    src = obj.get('id')
    fam = sent_family(obj.get('family') or obj.get('sport'))     # 0.7.3 sent 'eride' for e-bike segments, older versions 'run' for foot
    if not s or not e or not isinstance(src, int) or isinstance(src, bool) or fam is None:
        return None                                     # fam None: a family a newer Headwind has and this one doesn't
    shape = clean_polyline(obj.get('polyline'))
    name, version = obj.get('name'), obj.get('version')
    return {'id': src, 'version': version if isinstance(version, str) else None,
            'name': str(name)[:200] if name is not None else None, 'startLat': s[0], 'startLng': s[1], 'endLat': e[0], 'endLng': e[1], 'distanceM': _num(obj.get('distanceM')), 'elevationGainM': _num(obj.get('elevationGainM')),
            'polyline': json.dumps(shape) if shape else None, 'family': fam}


def _near(db, s, challenge_only=False):
    """The segments of s's family starting near s, wide enough for the siblings (siblings_of looks 2 x TOLERANCE_M out)."""
    w = _window(s['startLat'], s['startLng'], 2 * TOLERANCE_M)
    return db.execute("""SELECT * FROM Segment WHERE startLat BETWEEN ? AND ? AND startLng BETWEEN ? AND ? AND COALESCE(sport, 'ride') = ?
                          AND COALESCE(challengeOnly, 0) = ?""",
                      [w[0] - w[2], w[0] + w[2], w[1] - w[3], w[1] + w[3], s['family'], int(challenge_only)]).fetchall()


MAX_SAME_ENDS = 25      # segments of a kind with the same start and finish (siblings: a hill has a few lines down it)


def crowded(db, s):
    """Whether MAX_SAME_ENDS segments of its kind already go from its start to its finish. No more are taken from a friend or a file: comparing two
    long lines takes tens of milliseconds, and each new one is compared with them all."""
    near = sum(_haversine(s['startLat'], s['startLng'], g['startLat'], g['startLng']) < 2 * TOLERANCE_M
               and _haversine(s['endLat'], s['endLng'], g['endLat'], g['endLng']) < 2 * TOLERANCE_M for g in _near(db, s))
    return near >= MAX_SAME_ENDS


def find_same(db, s, skip=()):
    """The id of the segment here (not one only for a race, not one in skip) that is s, or None: ours first, then the nearest shape."""
    near = _near(db, s)
    best = None
    for g in near:
        if g['id'] in skip:
            continue
        gap = same_segment(s, g, near)
        if gap is not None:
            key = (0 if ours(g) else 1, gap, g['id'])
            best = key if best is None or key < best else best
    return best[2] if best else None


def _save_source(db, friend_id, s, segment_id):
    db.execute(f'''INSERT INTO SegmentSource (friendId, sourceSegId, segmentId, version, {', '.join(FIELDS)}) VALUES (?,?,?,?,{','.join('?' * len(FIELDS))})
                   ON CONFLICT(friendId, sourceSegId) DO UPDATE SET segmentId=excluded.segmentId, version=excluded.version,
                   {', '.join(f'{k}=excluded.{k}' for k in FIELDS)}''', [friend_id, s['id'], segment_id, s['version'], *(s[k] for k in FIELDS)])


def _new_segment(db, friend_id, s):
    """A row of the friend's for s, to be matched against every activity (the friend sync's pending pass)."""
    return db.execute('''INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport, friendId,
                                              sourceSegId, matchPending) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)''',
                      [s['name'] or 'Segment', s['startLat'], s['startLng'], s['endLat'], s['endLng'], s['distanceM'], s['elevationGainM'],
                       s['polyline'], s['family'], friend_id, s['id']]).lastrowid


def add_ours(db, s, private):
    """Make s (the FIELDS, checked) a segment of ours, from a file (services/segment_file). One here only for a race that is the same becomes it,
    not a second copy. Returns its id: matching it is the caller's. Does not commit."""
    near = _near(db, s, challenge_only=True)
    gaps = sorted((gap, g['id']) for g in near for gap in [same_segment(s, g, near)] if gap is not None)
    if gaps:
        db.execute('UPDATE Segment SET name=?, private=?, friendId=NULL, sourceSegId=NULL, challengeOnly=0, matchPending=0 WHERE id=?',
                   [s['name'], private, gaps[0][1]])
        return gaps[0][1]
    return db.execute('''INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport, private)
                         VALUES (?,?,?,?,?,?,?,?,?,?)''',
                      [s['name'], s['startLat'], s['startLng'], s['endLat'], s['endLng'], s['distanceM'], s['elevationGainM'], s['polyline'],
                       s['family'], private]).lastrowid


def _lead_on(db, sid):
    """Segment sid lost its lead (or its last source): the friend first in with it leads now, taking their name for it. One whose line is the
    segment's goes before one merged by hand; with only those left, it takes the line of the first and is matched again. With nobody left one
    that isn't ours goes, with its efforts (a race on it finds or adds its segment again: segment_race.resolve). Ours stays as it is.
    Returns True when it went. Does not commit."""
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
    if not seg or seg['challengeOnly'] or ours(seg):
        return False
    srcs = db.execute('SELECT * FROM SegmentSource WHERE segmentId=? ORDER BY createdAt, rowid', [sid]).fetchall()
    if any(r['friendId'] == seg['friendId'] and r['sourceSegId'] == seg['sourceSegId'] for r in srcs):
        return False                                    # its lead is still there
    if srcs:
        n = next((r for r in srcs if same_segment(r, seg) is not None), None)
        moves = n is None
        n = n or srcs[0]
        db.execute('UPDATE Segment SET friendId=?, sourceSegId=?, name=COALESCE(?, name) WHERE id=?', [n['friendId'], n['sourceSegId'], n['name'], sid])
        if moves:
            db.execute('''UPDATE Segment SET elevationGainM=?, startLat=?, startLng=?, endLat=?, endLng=?, distanceM=?, polyline=?, matchPending=0
                          WHERE id=?''', [n['elevationGainM'], n['startLat'], n['startLng'], n['endLat'], n['endLng'], n['distanceM'], n['polyline'], sid])
            for cs in db.execute('SELECT * FROM ChallengeSegment WHERE segmentId=?', [sid]).fetchall():
                if same_segment(cs, n) is None:         # a race keeps the line it was started with (segment_race.resolve)
                    db.execute('UPDATE ChallengeSegment SET segmentId=NULL WHERE challengeId=? AND position=?', [cs['challengeId'], cs['position']])
            from routes.segments import queue_scan
            queue_scan(db, [sid])
        return False
    db.execute('DELETE FROM SegmentEffort WHERE segmentId=?', [sid])
    db.execute('UPDATE ChallengeSegment SET segmentId=NULL WHERE segmentId=?', [sid])
    db.execute('DELETE FROM Segment WHERE id=?', [sid])
    return True


def outdated(db, friend_id, listed):
    """Which of the segments a friend's manifest lists ({id there: version}) to fetch: the ones with no source here (new), whose segment
    here has gone, or whose version isn't the one stored. One that was deleted here has its version too (segment_deleted.versions)."""
    from services import segment_deleted
    have = {r[0]: r[1] for r in db.execute('SELECT x.sourceSegId, x.version FROM SegmentSource x JOIN Segment s ON s.id = x.segmentId '
                                           'WHERE x.friendId=?', [friend_id])}
    have.update(segment_deleted.versions(db, friend_id))
    return [i for i, v in listed.items() if have.get(i) is None or have[i] != v]


def store(db, friend_id, obj):
    """routes/friends._store_segment: one of the friend's 'segment' lines. Returns the id of the segment here it
    is, or None for one that is ignored, or that was deleted here. A row that is new or moved is marked matchPending, and only those are
    matched again; a source added to a segment already here needs nothing matched. Does not commit."""
    from services import segment_deleted
    s = clean_line(obj)
    if not s:
        return None
    src = db.execute('SELECT * FROM SegmentSource WHERE friendId=? AND sourceSegId=?', [friend_id, s['id']]).fetchone()
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [src['segmentId']]).fetchone() if src else None
    if src and seg:
        moved = any(src[k] != s[k] for k in SHAPE)
        _save_source(db, friend_id, s, seg['id'])
        leads = not ours(seg) and seg['friendId'] == friend_id
        alone = not db.execute('SELECT 1 FROM SegmentSource WHERE segmentId=? AND NOT (friendId=? AND sourceSegId=?)',
                               [seg['id'], friend_id, s['id']]).fetchone()
        if moved and not ours(seg) and alone:           # theirs alone: it moves with them, and is matched again
            db.execute('''UPDATE Segment SET name=COALESCE(?, name), elevationGainM=?, startLat=?, startLng=?, endLat=?, endLng=?, distanceM=?,
                              polyline=?, sport=?, friendId=?, sourceSegId=?, challengeOnly=0, matchPending=1 WHERE id=?''',
                       [s['name'], s['elevationGainM'], s['startLat'], s['startLng'], s['endLat'], s['endLng'], s['distanceM'], s['polyline'],
                        s['family'], friend_id, s['id'], seg['id']])
            return seg['id']
        # Merged by hand (its line was already another than the segment's): it stays while it's still the line that was merged
        by_hand = moved and same_segment(src, seg) is None and same_segment(s, src) is not None
        if not moved or by_hand or same_segment(s, seg, _near(db, s)) is not None:
            if leads:
                db.execute('UPDATE Segment SET name=COALESCE(?, name), elevationGainM=? WHERE id=?', [s['name'], s['elevationGainM'], seg['id']])
            return seg['id']
        # Moved off a segment someone else has too, or ours: their source comes off it, and is placed again below
        db.execute('DELETE FROM SegmentSource WHERE friendId=? AND sourceSegId=?', [friend_id, s['id']])
        _lead_on(db, seg['id'])
        skip = {seg['id']}
    else:
        if src:                                         # its segment was deleted here: placed again
            db.execute('DELETE FROM SegmentSource WHERE friendId=? AND sourceSegId=?', [friend_id, s['id']])
        skip = set()
    # A row of theirs from before sources (a database the merge step missed it in): theirs again
    row = db.execute('SELECT id FROM Segment WHERE friendId=? AND sourceSegId=? AND COALESCE(challengeOnly, 0) = 0', [friend_id, s['id']]).fetchone()
    sid = row[0] if row and row[0] not in skip else None
    here = find_same(db, s, skip) if sid is None else None
    if sid is None and here is None and segment_deleted.stays_deleted(db, friend_id, s):    # before the race's, which stays for the race only
        return None
    if sid is None:
        # One added for a race from someone's challenge line (services/segment_race): this is it, so it becomes theirs, not a second copy
        from services import segment_race
        sent = segment_race.clean(s)
        if sent:
            sid = segment_race.take_over(db, friend_id, sent, s['id'])
    if sid is None:
        sid = here
    if sid is None:
        if crowded(db, s):
            return None
        sid = _new_segment(db, friend_id, s)
    _save_source(db, friend_id, s, sid)
    segment_deleted.forget_line(db, friend_id, s['id'])
    return sid


def forget_friend(db, friend_id, keep=False):
    """A friend removed: their sources go. A segment someone else still sends, or ours, stays; the rest go with their efforts. keep: theirs
    become ours first (keep_all), so all of them stay. Then anything still theirs (one here only for a race, a row from before sources) goes
    too. Returns how many segments went. Does not commit."""
    from services import segment_deleted
    if keep:
        keep_all(db, friend_id)
    segment_deleted.forget_unsent(db, friend_id)
    ids = [r[0] for r in db.execute('SELECT DISTINCT segmentId FROM SegmentSource WHERE friendId=?', [friend_id])]
    db.execute('DELETE FROM SegmentSource WHERE friendId=?', [friend_id])
    gone = sum(_lead_on(db, sid) for sid in ids)
    # nothing turns SQLite's foreign keys on, so ON DELETE CASCADE never runs
    left = [r[0] for r in db.execute('SELECT id FROM Segment WHERE friendId=?', [friend_id])]
    for sid in left:
        db.execute('DELETE FROM SegmentEffort WHERE segmentId=?', [sid])
        db.execute('UPDATE ChallengeSegment SET segmentId=NULL WHERE segmentId=?', [sid])
        db.execute('DELETE FROM Segment WHERE id=?', [sid])
    return gone + len(left)


def forget_unsent(db, friend_id, sent):
    """After a sync whose feed arrived whole (its 'end' line): the friend's segments it didn't send are theirs no longer. sent: the ids (on
    their instance) of every segment it listed, or of every line from a friend that sends them all. Their sources for the
    rest go, and each segment is settled as when the friend is removed (_lead_on): another friend who sends it leads it now, one we kept is ours and stays, and one with nobody left goes with its efforts, unless
    a race still has it: then it stays for the race only (challengeOnly), with its efforts, as the race keeps the shape it was started with.
    Never call it after a sync that stopped early: a segment line not reached isn't one taken back. Returns the ids of the segments that
    went. Does not commit."""
    from services import segment_deleted
    sent = {i for i in sent if isinstance(i, int) and not isinstance(i, bool)}
    segment_deleted.forget_unsent(db, friend_id, sent)
    dropped = [r for r in db.execute('SELECT sourceSegId, segmentId FROM SegmentSource WHERE friendId=?', [friend_id]).fetchall()
               if r['sourceSegId'] not in sent]
    ids = {r['segmentId'] for r in dropped}
    db.executemany('DELETE FROM SegmentSource WHERE friendId=? AND sourceSegId=?', [(friend_id, r['sourceSegId']) for r in dropped])
    # A row of theirs from before sources has none to drop: one their feed didn't send is taken back the same way
    ids.update(r[0] for r in db.execute('''SELECT id FROM Segment s WHERE friendId=? AND COALESCE(challengeOnly, 0) = 0
                                           AND NOT EXISTS (SELECT 1 FROM SegmentSource x WHERE x.segmentId = s.id)''', [friend_id]))
    gone = []
    for sid in sorted(ids):
        seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
        if not seg or seg['challengeOnly'] or ours(seg):
            continue                                    # one we kept is ours: theirs to keep, whatever the friend does
        alone = not db.execute('SELECT 1 FROM SegmentSource WHERE segmentId=?', [sid]).fetchone()
        raced = db.execute('''SELECT 1 FROM ChallengeSegment cs JOIN Challenge c ON c.id = cs.challengeId
                              WHERE cs.segmentId=? AND c.dismissed=0''', [sid]).fetchone()
        if alone and raced:
            db.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [sid])     # still the friend's, so their sync matches it
            continue
        if _lead_on(db, sid):
            gone.append(sid)
    return gone


def starts_private(db):
    """Settings → Privacy and sharing: whether a segment we make, import (from Strava or a file) or keep from a friend starts private. 1 or 0, for Segment.private."""
    try:
        row = db.execute('SELECT newSegmentsPrivate FROM Settings WHERE id=1').fetchone()
    except sqlite3.OperationalError:                    # a database before step 22
        return 0
    return 1 if row and row[0] else 0


def keep(db, sid):
    """Add a friend's segment to ours: it stays when they go or stop sending it, can be renamed and goes out on our feed (with the privacy
    zone check ours have), unless new segments start private (starts_private). Their source stays, so it's still theirs as well. Returns
    False for one that is ours already or only for a race. Does not commit."""
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
    if not seg or seg['challengeOnly'] or ours(seg):
        return False
    db.execute('UPDATE Segment SET friendId=NULL, sourceSegId=NULL, private=? WHERE id=?', [starts_private(db), sid])
    if seg['matchPending']:                             # the friend sync matches only its friend's: the worker does this one
        db.execute('UPDATE Segment SET matchPending=0 WHERE id=?', [sid])
        from routes.segments import queue_scan
        queue_scan(db, [sid])
    return True


def theirs(db, friend_id):
    """The ids of the segments a friend sends that aren't ours: what keep_all would keep."""
    return [r[0] for r in db.execute('''SELECT DISTINCT s.id FROM SegmentSource x JOIN Segment s ON s.id = x.segmentId
                                        WHERE x.friendId=? AND s.friendId IS NOT NULL AND COALESCE(s.challengeOnly, 0) = 0''', [friend_id])]


def keep_all(db, friend_id):
    """keep() every segment the friend sends. Returns how many. Does not commit."""
    return sum(keep(db, sid) for sid in theirs(db, friend_id))


def split(db, sid, friend_id, source_id=None):
    """**Not the same**: the friend's source (source_id: which, when they have more than one here; else the first) comes off segment sid as a segment of its own, from the shape they last sent, matched from
    scratch in the worker. From then on their line finds it by its source, so it stays apart. Returns the new segment's id, or None when
    there's nothing to split it from (theirs is the only copy). Does not commit."""
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
    src = db.execute('SELECT * FROM SegmentSource WHERE segmentId=? AND friendId=? AND sourceSegId=COALESCE(?, sourceSegId) ORDER BY createdAt, rowid',
                     [sid, friend_id, source_id]).fetchone()
    if not seg or not src:
        return None
    n = db.execute('SELECT COUNT(*) FROM SegmentSource WHERE segmentId=?', [sid]).fetchone()[0]
    if not ours(seg) and n < 2:
        return None
    new = _new_segment(db, friend_id, {**dict(src), 'id': src['sourceSegId']})
    db.execute('UPDATE Segment SET matchPending=0 WHERE id=?', [new])
    db.execute('UPDATE SegmentSource SET segmentId=? WHERE friendId=? AND sourceSegId=?', [new, friend_id, src['sourceSegId']])
    _lead_on(db, sid)
    from routes.segments import queue_scan
    queue_scan(db, [new])
    return new


def separable(db, seg):
    """The sources split() can take off segment seg, for its page: [{'friend', 'source', 'who', 'name' (theirs for it, only when that friend has
    more than one here), 'by_hand' (its line isn't the segment's, so it was merged by hand)}]."""
    rows = db.execute('''SELECT x.*, f.name AS who FROM SegmentSource x JOIN Friend f ON f.id = x.friendId WHERE x.segmentId=?
                         ORDER BY f.name COLLATE NOCASE, x.createdAt, x.rowid''', [seg['id']]).fetchall()
    if not ours(seg) and len(rows) < 2:
        return []
    several = {r['friendId'] for i, r in enumerate(rows) for q in rows[:i] if q['friendId'] == r['friendId']}
    return [{'friend': r['friendId'], 'source': r['sourceSegId'], 'who': r['who'], 'name': r['name'] if r['friendId'] in several else None,
             'by_hand': same_segment(r, seg) is None} for r in rows]


# ── Merge with ──

def _stays(a, b, sourced):
    """Of segment a (whose page it is) and b, (the one that stays, the one that goes): ours stays, else a. The one that goes must have a
    friend's source (sourced: the ids that have), so that Not the same can bring it back. None when neither can go."""
    order = (b, a) if ours(b) and not ours(a) else (a, b)
    for stay, go in (order, order[::-1]):
        if go['id'] in sourced and (ours(stay) or not ours(go)):
            return stay, go
    return None


def mergeable(db, seg):
    """The segments that seg's page offers to merge it with, the most alike first: of its family, most of the longer line along the other in
    the same direction (MERGE_SHARE), and one of the two from a friend. Two only of ours aren't offered: one can be deleted instead.
    [{'id', 'name', 'distanceM', 'label' (holders), 'stay', 'go' (_stays, the rows)}]."""
    line = clean_polyline(seg['polyline'])
    if seg['challengeOnly'] or not line:
        return []
    length = _path_length_m(line)
    # The longer is at most twice the shorter, with half of it shared: so one starts no further from the other than this one's length
    w = _window(seg['startLat'], seg['startLng'], length / MERGE_SHARE)
    near = db.execute("""SELECT * FROM Segment WHERE id != ? AND startLat BETWEEN ? AND ? AND startLng BETWEEN ? AND ? AND COALESCE(sport, 'ride') = ?
                          AND COALESCE(challengeOnly, 0) = 0 AND polyline IS NOT NULL""",
                      [seg['id'], w[0] - w[2], w[0] + w[2], w[1] - w[3], w[1] + w[3], family(seg)]).fetchall()
    if not near:
        return []
    ids = [seg['id'], *(g['id'] for g in near)]
    sourced = {r[0] for r in db.execute(f"SELECT DISTINCT segmentId FROM SegmentSource WHERE segmentId IN ({','.join('?' * len(ids))})", ids)}
    found = []
    for g in near:
        pair, other = _stays(seg, g, sourced), clean_polyline(g['polyline'])
        if not pair or not other or not MERGE_SHARE <= _path_length_m(other) / length <= 1 / MERGE_SHARE:
            continue
        share = shared_line(line, other)
        if share >= MERGE_SHARE:
            found.append((-share, g['id'], g, pair))
    found = sorted(found, key=lambda f: f[:2])[:MERGE_MAX]
    held = holders(db, [f[1] for f in found])
    return [{'id': g['id'], 'name': g['name'], 'distanceM': g['distanceM'], 'label': held[g['id']]['label'], 'stay': stay, 'go': go}
            for _, _, g, (stay, go) in found]


def merge_by_hand(db, sid, other_id):
    """**Merge with**: segments sid and other_id are one, though same_segment says not. The one that goes (_stays) gives its sources to the one
    that stays, and they stay there at the next sync (store). Its efforts don't move, as they do in merge_into: they are times over another
    line, and would take PRs they shouldn't. The one that stays has its own efforts on the same activities. A race keeps the line it was
    started with: one that goes and is in a race stays for the race only (challengeOnly), with its efforts. Returns the id of the one that
    stays, or None when the page wouldn't offer this. Does not commit."""
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
    found = next((m for m in mergeable(db, seg) if m['id'] == other_id), None) if seg else None
    if not found:
        return None
    stay, go = found['stay'], found['go']
    db.execute('UPDATE SegmentSource SET segmentId=? WHERE segmentId=?', [stay['id'], go['id']])
    for cs in db.execute('SELECT * FROM ChallengeSegment WHERE segmentId=?', [go['id']]).fetchall():
        if same_segment(cs, stay) is not None:
            db.execute('UPDATE ChallengeSegment SET segmentId=? WHERE challengeId=? AND position=?', [stay['id'], cs['challengeId'], cs['position']])
    if db.execute('SELECT 1 FROM ChallengeSegment cs JOIN Challenge c ON c.id = cs.challengeId WHERE cs.segmentId=? AND c.dismissed=0',
                  [go['id']]).fetchone():
        db.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [go['id']])
    else:
        db.execute('DELETE FROM SegmentEffort WHERE segmentId=?', [go['id']])
        db.execute('UPDATE ChallengeSegment SET segmentId=NULL WHERE segmentId=?', [go['id']])
        db.execute('DELETE FROM Segment WHERE id=?', [go['id']])
    return stay['id']


# ── Who has it ──

def names(xs):
    """'Sam', 'Sam and Alex', 'Sam, Alex and Jo'."""
    return xs[0] if len(xs) == 1 else ', '.join(xs[:-1]) + ' and ' + xs[-1]


def label(mine, who):
    """'Yours and Sam's', 'Yours, Sam's and Alex's', 'From Sam', 'From Sam and Alex'; None for one that is only ours."""
    if mine:
        return names(['Yours'] + [f'{n}’s' for n in who]) if who else None
    return f'From {names(who)}' if who else None


def holders(db, ids=None):
    """{segment id: {'mine': bool, 'friends': [(friendId, name)], 'label': label()}} for the segments (ids, or all of them). A row of a
    friend's from before sources counts that friend."""
    where = f" WHERE s.id IN ({','.join('?' * len(ids))})" if ids is not None else ''
    if ids is not None and not ids:
        return {}
    out = {}
    for s in db.execute(f'SELECT s.id, s.friendId, s.challengeOnly FROM Segment s{where}', list(ids or [])):
        out[s['id']] = {'mine': ours(s), 'friends': [], 'lead': s['friendId']}
    for r in db.execute(f'''SELECT DISTINCT x.segmentId, f.id, f.name FROM SegmentSource x JOIN Friend f ON f.id = x.friendId
                            JOIN Segment s ON s.id = x.segmentId{where} ORDER BY f.name COLLATE NOCASE''', list(ids or [])):
        h = out.get(r[0])
        if h is not None and r[1] not in [f[0] for f in h['friends']]:
            h['friends'].append((r[1], r[2]))
    lead_names = {r[0]: r[1] for r in db.execute('SELECT id, name FROM Friend')}
    for h in out.values():
        if not h['mine'] and h['lead'] and h['lead'] not in [f[0] for f in h['friends']] and h['lead'] in lead_names:
            h['friends'].insert(0, (h['lead'], lead_names[h['lead']]))
        h['label'] = label(h['mine'], [f[1] for f in h['friends']])
    return out


# ── The step that merges the ones already here ──

def _cell(lat, lng):
    return int(lat // 0.002), int(lng // 0.002)          # about 220 m by 140 m: a segment's same copy starts in this cell or one beside it


def merge_into(db, gone, keep_id):
    """Segment gone is keep_id: its sources, race links and efforts move across, then it goes and keep_id's PRs are picked again. An effort on
    an activity keep_id has efforts on already is dropped (the same pass, timed on another copy of the shape). Does not commit."""
    db.execute('UPDATE SegmentSource SET segmentId=? WHERE segmentId=?', [keep_id, gone])
    db.execute('UPDATE ChallengeSegment SET segmentId=? WHERE segmentId=?', [keep_id, gone])
    db.execute('''DELETE FROM SegmentEffort WHERE segmentId=? AND activityId IN (SELECT activityId FROM SegmentEffort WHERE segmentId=?)''',
               [gone, keep_id])
    db.execute('UPDATE OR IGNORE SegmentEffort SET segmentId=?, isPR=0 WHERE segmentId=?', [keep_id, gone])
    db.execute('DELETE FROM SegmentEffort WHERE segmentId=?', [gone])
    db.execute('DELETE FROM Segment WHERE id=?', [gone])
    _refresh_prs(db, keep_id)


def merge_all(db):
    """Database step 21: a source for every friend's segment here, then each one that is the same as another merged into it (merge_into):
    into ours, else into the oldest. Two of ours are never merged: each was made on purpose. Returns how many went. Does not commit."""
    ensure_schema(db)
    db.execute(f'''INSERT OR IGNORE INTO SegmentSource (friendId, sourceSegId, segmentId, {', '.join(FIELDS)})
                   SELECT s.friendId, s.sourceSegId, s.id, {', '.join("COALESCE(s.sport, 'ride')" if k == 'family' else f's.{k}' for k in FIELDS)}
                   FROM Segment s JOIN Friend f ON f.id = s.friendId
                   WHERE s.sourceSegId IS NOT NULL AND COALESCE(s.challengeOnly, 0) = 0 ORDER BY s.id''')
    rows = db.execute('''SELECT * FROM Segment WHERE COALESCE(challengeOnly, 0) = 0
                         ORDER BY friendId IS NOT NULL, id''').fetchall()
    every, kept = {}, {}
    for s in rows:
        every.setdefault(_cell(s['startLat'], s['startLng']), []).append(s)
    gone = 0
    for s in rows:
        ci, cj = _cell(s['startLat'], s['startLng'])
        cells = [(ci + i, cj + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
        if not ours(s):
            pool = [g for c in cells for g in every.get(c, ())]
            best = None
            for g in (g for c in cells for g in kept.get(c, ())):
                gap = same_segment(s, g, pool)
                if gap is not None:
                    key = (0 if ours(g) else 1, gap, g['id'])
                    best = key if best is None or key < best else best
            if best:
                merge_into(db, s['id'], best[2])
                gone += 1
                continue
        kept.setdefault((ci, cj), []).append(s)
    return gone


def counts(db, friend_id):
    """What removing a friend would do to their segments: {'theirs': not ours (what keeping would keep), 'only': of those, the ones nobody
    else sends (what removing them deletes)}."""
    ids = theirs(db, friend_id)
    if not ids:
        return {'theirs': 0, 'only': 0}
    marks = ','.join('?' * len(ids))
    shared = {r[0] for r in db.execute(f'SELECT DISTINCT segmentId FROM SegmentSource WHERE segmentId IN ({marks}) AND friendId != ?',
                                       [*ids, friend_id])}
    return {'theirs': len(ids), 'only': len(ids) - len(shared)}
