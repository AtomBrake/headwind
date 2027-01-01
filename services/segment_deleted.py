"""Segments the athlete deleted, so that importing the Strava export again doesn't quietly bring them back. Deleting one (routes/segments.delete)
notes it here. services/segments.import_strava then makes nothing for a row of segments.csv that is one of these, and keeps what it would have
made in `offer`: To review (/import/review, linked from the import's summary) lists those, and the athlete brings back the ones they want.
One left deleted stays noted, and the next import asks about it again. Segments deleted before this table came aren't in it."""
import json
import logging

from services import segments as S

log = logging.getLogger(__name__)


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


def note(db, seg):
    """Remember a segment (its row) that is being deleted, in place of an earlier one just like it. Does not commit."""
    if seg['challengeOnly']:
        return                                              # a race's, never on the Segments page
    shape = _shape(seg)
    for r in _at(db, (seg['startLat'], seg['startLng']), (seg['endLat'], seg['endLng']), shape):
        if r['sport'] == S.seg_sport(seg):
            db.execute('DELETE FROM SegmentDeleted WHERE id=?', [r['id']])
    db.execute('INSERT INTO SegmentDeleted (name, startLat, startLng, endLat, endLng, polyline, distanceM, sport, private) VALUES (?,?,?,?,?,?,?,?,?)',
               [seg['name'], seg['startLat'], seg['startLng'], seg['endLat'], seg['endLng'], seg['polyline'], seg['distanceM'],
                S.seg_sport(seg), int(bool(seg['private']))])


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
        db.execute('DELETE FROM SegmentDeleted WHERE id=?', [r['id']])
    db.execute('UPDATE SegmentDeleted SET offer=NULL WHERE offer IS NOT NULL')
    log.info('Deleted segments: %d brought back', len(created))
    return created
