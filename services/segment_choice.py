"""A Strava segment done on foot and by bike: segments.csv doesn't say which kind of segment it is, and when the activity it was made on isn't
here, the activities along it are all there is to go on. When they are of more than one family (rides and runs down the same lane, a road
walked as often as ridden), services/segments.import_strava doesn't pick one: it keeps the segment each family's passes make here, and the
Import page asks (its "To review" list, linked from the import's summary) whether to make a ride segment, an on-foot one, both or neither.
services/segments._segment_here already lets a ride segment and a foot one share their ends. Once answered, importing the export again
counts the row as already here and doesn't ask again, whatever was chosen."""
import json
import logging

log = logging.getLogger(__name__)

# How a pass of each family went along it, for "ridden 12 times, on foot 3 times"
DONE = {'ride': 'ridden', 'foot': 'on foot', 'swim': 'swum', 'paddle': 'paddled', 'wind': 'sailed', 'snow': 'on snow', 'skate': 'skated'}


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS SegmentChoice (
        id       INTEGER PRIMARY KEY,
        name     TEXT NOT NULL,                             -- the segment's name in segments.csv
        startLat REAL NOT NULL, startLng REAL NOT NULL,     -- its ends there, to 6 places: with the name, which row it is
        endLat   REAL NOT NULL, endLng REAL NOT NULL,
        options  TEXT NOT NULL,                             -- JSON {family: {n, polyline, distanceM, elevationGainM, activityId}}, the
                                                            -- commonest first: the segment that family's passes make (average_shape)
        status   TEXT NOT NULL DEFAULT 'pending',           -- pending | answered
        chosen   TEXT,                                      -- JSON [families made], [] for neither
        askedAt  TEXT DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_segment_choice_row ON SegmentChoice(name, startLat, startLng, endLat, endLng)')


def _key(name, start, end):
    return [name, round(start[0], 6), round(start[1], 6), round(end[0], 6), round(end[1], 6)]


_WHERE = 'name=? AND startLat=? AND startLng=? AND endLat=? AND endLng=?'


def answered(db, name, start, end):
    """True when this segments.csv row was asked about and answered: an import again counts it as already here."""
    return db.execute(f"SELECT 1 FROM SegmentChoice WHERE {_WHERE} AND status='answered'", _key(name, start, end)).fetchone() is not None


def ask(db, name, start, end, options):
    """Ask about this row (options as SegmentChoice.options has them), or bring the question already open up to date: more activities along it
    since. Does not commit."""
    db.execute(f'INSERT INTO SegmentChoice (name, startLat, startLng, endLat, endLng, options) VALUES (?,?,?,?,?,?) '
               f"ON CONFLICT(name, startLat, startLng, endLat, endLng) DO UPDATE SET options=excluded.options WHERE status='pending'",
               _key(name, start, end) + [json.dumps(options)])


def drop(db, name, start, end):
    """The row no longer needs asking about (its segment was made after all: the activity it was made on is here now). Does not commit."""
    db.execute(f"DELETE FROM SegmentChoice WHERE {_WHERE} AND status='pending'", _key(name, start, end))


def times(n):
    return 'once' if n == 1 else 'twice' if n == 2 else f'{n:,} times'


def pending(db):
    """The questions still open, by name: dicts with their options parsed, and `done`, how each family went along it, in the options' order
    (["ridden 12 times", "on foot 3 times"])."""
    try:
        rows = db.execute("SELECT * FROM SegmentChoice WHERE status='pending' ORDER BY name COLLATE NOCASE, id").fetchall()
    except Exception:                                   # no SegmentChoice table yet (a bare database)
        return []
    out = []
    for r in rows:
        d = dict(r)
        d['options'] = json.loads(d['options'])
        d['done'] = [f"{DONE.get(f, f)} {times(o['n'])}" for f, o in d['options'].items()]
        out.append(d)
    return out


def count(db):
    try:
        return db.execute("SELECT COUNT(*) FROM SegmentChoice WHERE status='pending'").fetchone()[0]
    except Exception:
        return 0


def answer(db, ids, choice):
    """Answer the open questions among ids: choice a family (make that segment), 'all' (one of each family), 'most' (the commonest family's,
    as an import used to pick) or 'none'. A family's segment already here (made since, or a friend's) isn't made twice. Does not commit, and
    matches nothing (queue the scan of the ids returned). Returns (how many were answered, [new segment ids])."""
    from services.segments import _segment_here, make_strava_segment
    done, created, want = 0, [], set(ids)
    for q in (q for q in pending(db) if q['id'] in want):
        opts = q['options']
        fams = (list(opts) if choice == 'all' else list(opts)[:1] if choice == 'most' else [] if choice == 'none'
                else [choice] if choice in opts else None)
        if fams is None:
            continue
        start, end = (q['startLat'], q['startLng']), (q['endLat'], q['endLng'])
        for f in fams:
            o = opts[f]
            if not _segment_here(db, start, end, f, (o['polyline'], o['distanceM'])):
                created.append(make_strava_segment(db, q['name'], start, end, f, o['polyline'], o['distanceM'], o['elevationGainM'],
                                                   o['activityId']))
        db.execute("UPDATE SegmentChoice SET status='answered', chosen=? WHERE id=?", [json.dumps(fams), q['id']])
        done += 1
    if done:
        log.info('Strava segments: %d answered (%s), %d segments made', done, choice, len(created))
    return done, created
