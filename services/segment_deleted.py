"""Segments the athlete deleted, so that importing the Strava export again doesn't quietly bring them back. Deleting one (routes/segments.delete)
notes it here. services/segments.import_strava then makes nothing for a row of segments.csv that is one of these, and keeps what it would have
made in `offer`: To review (/import/review, linked from the import's summary) lists those, and the athlete brings back the ones they want.
One left deleted stays noted, and the next import asks about it again. Segments deleted before this table came aren't in it.

A friend's sync doesn't bring one back either, and doesn't ask: it happens every few hours. A friend's line that is a deleted segment
(stays_deleted, from services/segment_sources.store) makes nothing, and is kept as a SegmentDeletedSource, as SegmentSource has the lines of the
segments here. So the next sync knows it by its id and version and doesn't fetch it again (segment_sources.outdated), and it stays deleted when
the friend changes it a little. Moved elsewhere, it is another segment, and comes. The Deleted segments page (/segments/deleted) lists the
deleted ones that are ours or that a friend still sends (listed), each with Restore (bring_back)."""
import json
import logging

from services import segment_sources, segments as S

log = logging.getLogger(__name__)

SOURCE = ('friendId', 'sourceSegId', 'version', 'createdAt') + segment_sources.FIELDS        # what a SegmentDeletedSource keeps of a SegmentSource


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS SegmentDeleted (
        id        INTEGER PRIMARY KEY,
        name      TEXT NOT NULL,
        startLat  REAL NOT NULL, startLng REAL NOT NULL,
        endLat    REAL NOT NULL, endLng REAL NOT NULL,
        polyline  TEXT, distanceM REAL,
        sport     TEXT,
        private   INTEGER NOT NULL DEFAULT 0,               -- it was never sent to friends, and isn't when it comes back
        deletedAt TEXT DEFAULT CURRENT_TIMESTAMP,
        offer     TEXT                                      -- JSON {sport, polyline, distanceM, elevationGainM, activityId}: the segment an
                                                            -- import would make of it, waiting for an answer; NULL when none waits
    )''')
    have = {r[1] for r in db.execute('PRAGMA table_info(SegmentDeleted)').fetchall()}
    for col, kind in (('elevationGainM', 'REAL'), ('sourceActivityId', 'TEXT'), ('mine', 'INTEGER NOT NULL DEFAULT 1')):      # mine 0: only a friend's
        if col not in have:
            db.execute(f'ALTER TABLE SegmentDeleted ADD COLUMN {col} {kind}')
    db.execute('''CREATE TABLE IF NOT EXISTS SegmentDeletedSource (
        friendId       INTEGER NOT NULL REFERENCES Friend(id),
        sourceSegId    INTEGER NOT NULL,                    -- the segment's id on the friend's instance
        deletedId      INTEGER NOT NULL REFERENCES SegmentDeleted(id),
        version        TEXT,                                -- these as in SegmentSource: what the friend last sent
        createdAt      TEXT DEFAULT (datetime('now')),
        name           TEXT,
        elevationGainM REAL,
        startLat       REAL NOT NULL, startLng REAL NOT NULL,
        endLat         REAL NOT NULL, endLng REAL NOT NULL,
        distanceM      REAL,
        polyline       TEXT,
        family         TEXT NOT NULL,
        PRIMARY KEY (friendId, sourceSegId)
    )''')


def note(db, seg):
    """Remember a segment (its row) that is being deleted, and the friends' lines for it, in place of an earlier one just like it. Call it before
    its sources go. Does not commit."""
    if seg['challengeOnly']:
        return                                              # a race's, never on the Segments page
    shape, earlier = _shape(seg), []
    for r in _at(db, (seg['startLat'], seg['startLng']), (seg['endLat'], seg['endLng']), shape):
        if r['sport'] == S.seg_sport(seg):
            db.execute('DELETE FROM SegmentDeleted WHERE id=?', [r['id']])
            earlier.append(r['id'])
    did = db.execute('''INSERT INTO SegmentDeleted (name, startLat, startLng, endLat, endLng, polyline, distanceM, sport, private, elevationGainM,
                                                    sourceActivityId, mine) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                     [seg['name'], seg['startLat'], seg['startLng'], seg['endLat'], seg['endLng'], seg['polyline'], seg['distanceM'],
                      S.seg_sport(seg), int(bool(seg['private'])), seg['elevationGainM'], seg['sourceActivityId'],
                      int(segment_sources.ours(seg))]).lastrowid
    for old in earlier:
        db.execute('UPDATE SegmentDeletedSource SET deletedId=? WHERE deletedId=?', [did, old])
    cols = ', '.join(SOURCE)
    db.execute(f'INSERT OR REPLACE INTO SegmentDeletedSource (deletedId, {cols}) SELECT ?, {cols} FROM SegmentSource WHERE segmentId=?', [did, seg['id']])


def _shape(row):
    """(polyline, distance_m) of a row, or None without both."""
    line = S.clean_polyline(row['polyline'])
    return (line, row['distanceM']) if line and row['distanceM'] else None


def _at(db, start, end, shape=None):
    """The deleted segments with these ends, newest first, of any family (an import can give a segment another one than it had); given a shape,
    those on its line, as services/segments._segment_here compares them."""
    pairs = [(start, end)]
    if shape:
        pairs.append(S._ends_on_line(start, end, shape[0], S.ON_LINE_M / 2))        # saved with its ends on its line
    out = []
    for r in db.execute('SELECT * FROM SegmentDeleted ORDER BY id DESC').fetchall():
        if not any(S._haversine(*a, r['startLat'], r['startLng']) < S.TOLERANCE_M and S._haversine(*b, r['endLat'], r['endLng']) < S.TOLERANCE_M
                   for a, b in pairs):
            continue
        was = _shape(r)
        if not shape or not was or S._one_line(shape[0], shape[1], *was):
            out.append(r)
    return out


def was_here(db, start, end):
    """True when a segment with these ends was deleted."""
    return bool(_at(db, start, end))


def offer(db, start, end, options):
    """When the segment an import is about to make was deleted, keep it to ask about, and return that row's id; else None. options: {family:
    {polyline, distanceM, elevationGainM, activityId}}, the commonest first; the family it had is the one offered, when it is among them.
    Does not commit."""
    for o in options.values():
        gone = _at(db, start, end, (o['polyline'], o['distanceM']))
        if gone:
            r = next((g for g in gone if g['sport'] in options), gone[0])
            fam = r['sport'] if r['sport'] in options else next(iter(options))
            kept = {k: options[fam][k] for k in ('polyline', 'distanceM', 'elevationGainM', 'activityId')}
            db.execute('UPDATE SegmentDeleted SET offer=? WHERE id=?', [json.dumps({'sport': fam, **kept}), r['id']])
            return r['id']
    return None


def pending(db):
    """The deleted segments an import would bring back, by name: dicts of id, name, deletedAt, private, and the offer's sport and distanceM."""
    out = []
    for r in db.execute('SELECT * FROM SegmentDeleted WHERE offer IS NOT NULL ORDER BY name COLLATE NOCASE, id').fetchall():
        o = json.loads(r['offer'])
        out.append({'id': r['id'], 'name': r['name'], 'deletedAt': r['deletedAt'], 'private': r['private'], 'sport': o['sport'],
                    'distanceM': o['distanceM'], 'elevationGainM': o['elevationGainM']})
    return out


def answer(db, ids):
    """Bring back the offered segments among ids, and leave every other one deleted (the next import asks again). One here again meanwhile isn't
    made twice. Returns the new segments' ids: queue their scan. Does not commit."""
    created, want = [], set(ids)
    for r in db.execute('SELECT * FROM SegmentDeleted WHERE offer IS NOT NULL ORDER BY id').fetchall():
        if r['id'] not in want:
            continue
        o, start, end = json.loads(r['offer']), (r['startLat'], r['startLng']), (r['endLat'], r['endLng'])
        if not S._segment_here(db, start, end, o['sport'], (o['polyline'], o['distanceM'])):
            sid = S.make_strava_segment(db, r['name'], start, end, o['sport'], o['polyline'], o['distanceM'], o['elevationGainM'], o['activityId'])
            if r['private']:
                db.execute('UPDATE Segment SET private=1 WHERE id=?', [sid])
            created.append(sid)
        _forget(db, r['id'])
    db.execute('UPDATE SegmentDeleted SET offer=NULL WHERE offer IS NOT NULL')
    log.info('Deleted segments: %d brought back', len(created))
    return created


def _forget(db, did):
    """A deleted segment is here again: nothing notes it as deleted. Its friends' lines are fetched again at their next sync, and find it."""
    db.execute('DELETE FROM SegmentDeletedSource WHERE deletedId=?', [did])
    db.execute('DELETE FROM SegmentDeleted WHERE id=?', [did])


# ── A friend's sync ──

def _line(r):
    """A SegmentDeleted row as services/segments.same_segment and segment_sources.find_same read a shape. No id: it isn't a Segment's."""
    return {**{k: r[k] for k in ('startLat', 'startLng', 'endLat', 'endLng', 'distanceM', 'polyline')}, 'family': S.family(r)}


def stays_deleted(db, friend_id, s):
    """True when a friend's line (segment_sources.clean_line) that is nothing here is a segment that was deleted here: the one it was when it was
    deleted, unless they have moved it since, or any deleted one with its shape (another friend's copy, or the same one made again). Keeps the
    line with it. False forgets what was kept of that line: the caller makes a segment of it. Does not commit."""
    was = db.execute('SELECT * FROM SegmentDeletedSource WHERE friendId=? AND sourceSegId=?', [friend_id, s['id']]).fetchone()
    did = None
    if was and (all(was[k] == s[k] for k in segment_sources.SHAPE) or S.same_segment(was, s) is not None):
        did = was['deletedId']
    else:
        w = S._window(s['startLat'], s['startLng'], S.TOLERANCE_M)
        rows = db.execute('SELECT * FROM SegmentDeleted WHERE startLat BETWEEN ? AND ? AND startLng BETWEEN ? AND ? ORDER BY id DESC',
                          [w[0] - w[2], w[0] + w[2], w[1] - w[3], w[1] + w[3]]).fetchall()
        # The segments here are the pool: with no line to tell them apart, it may be the sibling of one of them
        near = segment_sources._near(db, s) if rows else []
        did = next((r['id'] for r in rows if S.same_segment({**s, 'id': None}, _line(r), near) is not None), None)
    if did is None:
        forget_line(db, friend_id, s['id'])
        return False
    db.execute(f'''INSERT INTO SegmentDeletedSource (friendId, sourceSegId, deletedId, version, {', '.join(segment_sources.FIELDS)})
                   VALUES (?,?,?,?,{','.join('?' * len(segment_sources.FIELDS))})
                   ON CONFLICT(friendId, sourceSegId) DO UPDATE SET deletedId=excluded.deletedId, version=excluded.version,
                   {', '.join(f'{k}=excluded.{k}' for k in segment_sources.FIELDS)}''',
               [friend_id, s['id'], did, s['version'], *(s[k] for k in segment_sources.FIELDS)])
    return True


def versions(db, friend_id):
    """{segment id there: version} of a friend's lines that are deleted segments, for segment_sources.outdated. Not one that is here again some
    other way (drawn again, from a file): fetched again, it becomes a source of that one."""
    return {r['sourceSegId']: r['version'] for r in db.execute('SELECT * FROM SegmentDeletedSource WHERE friendId=?', [friend_id]).fetchall()
            if segment_sources.find_same(db, r) is None}


def forget_line(db, friend_id, source_id):
    db.execute('DELETE FROM SegmentDeletedSource WHERE friendId=? AND sourceSegId=?', [friend_id, source_id])


def forget_unsent(db, friend_id, sent=()):
    """The friend no longer sends these deleted segments (all but the ids in sent), or is removed: nobody's to restore. The segment stays noted,
    so it doesn't come back if they send it again."""
    for r in db.execute('SELECT sourceSegId FROM SegmentDeletedSource WHERE friendId=?', [friend_id]).fetchall():
        if r[0] not in sent:
            forget_line(db, friend_id, r[0])


# ── The Deleted segments page ──

def any_listed(db):
    """Whether the Segments page links to Deleted segments. Cheaper than listed, which also leaves out those here again."""
    return bool(db.execute('SELECT 1 FROM SegmentDeleted WHERE mine=1 OR id IN (SELECT deletedId FROM SegmentDeletedSource) LIMIT 1').fetchone())


def listed(db):
    """The deleted segments that can be restored, the last deleted first: ours, and the ones a friend still sends; not one that is here again.
    Dicts of id, name, sport, distanceM, elevationGainM, private, deletedAt and who ("From Sam", None for one only ours)."""
    who = {}
    for r in db.execute('''SELECT DISTINCT x.deletedId, f.name FROM SegmentDeletedSource x JOIN Friend f ON f.id = x.friendId
                           ORDER BY f.name COLLATE NOCASE''').fetchall():
        who.setdefault(r[0], []).append(r[1])
    return [{**{k: r[k] for k in ('id', 'name', 'distanceM', 'elevationGainM', 'private', 'deletedAt')}, 'sport': S.seg_sport(r),
             'who': segment_sources.label(r['mine'], who.get(r['id'], []))}
            for r in db.execute('SELECT * FROM SegmentDeleted ORDER BY deletedAt DESC, id DESC').fetchall()
            if (r['mine'] or r['id'] in who) and segment_sources.find_same(db, _line(r)) is None]


def bring_back(db, did):
    """Restore: the segment is here again as it was, ours or the friends' who send it. Only a friend's has the name and line they last sent. Its
    efforts are found again: queue its scan. Returns its id, or None for one not listed. Does not commit."""
    r = db.execute('SELECT * FROM SegmentDeleted WHERE id=?', [did]).fetchone()
    srcs = db.execute('SELECT * FROM SegmentDeletedSource WHERE deletedId=? ORDER BY createdAt, rowid', [did]).fetchall() if r else []
    if not r or not (r['mine'] or srcs):
        return None
    line = {**_line(r), 'name': r['name'], 'elevationGainM': r['elevationGainM']}
    sid = segment_sources.find_same(db, line)
    if sid is None:
        lead = None
        if not r['mine']:
            lead = next((x for x in srcs if S.same_segment(x, line) is not None), srcs[0])
            line['name'] = lead['name'] or r['name']
            if len(srcs) == 1:                              # theirs alone: as they have it now (segment_sources.store)
                line = {**{k: lead[k] for k in segment_sources.FIELDS}, 'name': line['name']}
        sid = segment_sources.add_ours(db, line, r['private'])
        db.execute('UPDATE Segment SET friendId=?, sourceSegId=?, sourceActivityId=COALESCE(sourceActivityId, ?) WHERE id=?',
                   [lead and lead['friendId'], lead and lead['sourceSegId'], r['sourceActivityId'], sid])
        cols = ', '.join(SOURCE)
        db.execute(f'INSERT OR REPLACE INTO SegmentSource (segmentId, {cols}) SELECT ?, {cols} FROM SegmentDeletedSource WHERE deletedId=?', [sid, did])
    _forget(db, did)
    return sid
