"""Activities done together: two athletes' activities of the same sport family that were in the same place at the same time, found from
their GPS tracks, not the day. Shown on the activity page under the title ("With Sam", and "Together for 1 h 10 of 2 h 05" when only part
of it was), with their faces beside it, as a stack of faces on the activity lists, and in GET /api/v1/activities/<id> and the list's items for the apps.
Their tracks are drawn on its map in their colours (tracks(), services/whose.colours), and side_by_side() gives the compare view
(routes/activities.compare_together, GET /api/v1/activities/<id>/together/<other>): where the stretches together start and end, worked
out again from the tracks, and each one's speed and heart rate along them on one clock.

Who: any two athletes this Headwind shows (the owner and friends' athletes, whose.SHOWN_RIDERS_SQL); a leftover athlete's activities are
never compared. Only what a friend shares is here at all, so a ride they stop sharing goes at the next sync and its pairs with it.

What: two activities with a timed GPS track, outdoors (no indoor or virtual ones: a Zwift track is in a game world), neither typed in, of
the same sport family (services/duplicates._sport_family: a ride and an e-bike ride, a run and a trail run; a ride and a run on the same
path at the same time are not together). Their times overlap, and their boxes (services/tracks.py) come within TOGETHER_M of each other.

How: moments STEP_S apart through the time both were out (services/duplicates.span) are looked at. At each one this activity's position
(services/duplicates._timed_track, between the two nearest points) is compared with the other's track from NEAR_S before to NEAR_S after:
within TOGETHER_M, they're together then; a rider 30 s behind on the same road still is, and clocks a little out don't matter. A moment
when either wasn't recording (paused, a café) counts neither way. Together moments make stretches, a short time apart (BRIDGE_S, waiting at
the top of a climb) not ending one. Stretches of at least MIN_STRETCH_S count, and the two were together when those come to MIN_SHARED_S
(met halfway, or split up later) or to MOST of the shorter activity (a short walk together, all of it).

Stored in RodeWith (database step 43), both ways round, with the time together (sharedSecs, the same both ways) and each one's own
distance in it (sharedM). RodeWithChecked says which activities have been compared with everything there was then: a new one is compared
when it arrives (note: services/ingest.after_ride_added, an upload, a friend sync), and once at start-up whatever isn't (fill, from
app._track_summaries): after the update that brought this, everything. Triggers (ensure_schema) take an activity's pairs with it when it
is deleted (services/duplicates.delete_activity, set aside as a duplicate, a friend no longer sharing it or the friend removed) or given a
new id, and mark it to be compared again when its track, times, sport or athlete change; that comparison replaces its pairs."""
import bisect
import logging
from math import cos, radians, sqrt

log = logging.getLogger(__name__)

TOGETHER_M = 150            # this close at the same moment (give or take NEAR_S)...
NEAR_S = 60                 # ...anywhere on the other's track from this long before to this long after it
STEP_S = 15                 # moments looked at this far apart
GAP_S = 60                  # a position is known between two points at most this far apart, or this close to one
BRIDGE_S = 180              # a stretch together goes on through this long apart
MIN_STRETCH_S = 5 * 60      # a stretch together counts from this long
MIN_SHARED_S = 20 * 60      # together when the stretches come to this...
MOST = 0.8                  # ...or to this share of the shorter activity
WHOLE = 0.9                 # together for this share of an activity's own time or more: just "With Sam"
VERSION = 1                 # how pairs are worked out: activities checked another way are checked again (ensure_schema)
_BATCH = 50

_M_PER_DEG = 111_320.0


def ensure_schema(db):
    """The triggers, at every start after the Activity table's last rebuild (database._every_start), as they are on it. The tables are made
    by database step 43. Activities checked by an older VERSION are checked again. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS RodeWith (
        activityId      TEXT NOT NULL,
        otherActivityId TEXT NOT NULL,
        sharedSecs      INTEGER NOT NULL,
        sharedM         REAL,
        PRIMARY KEY (activityId, otherActivityId)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_rodewith_other ON RodeWith(otherActivityId)')
    db.execute('CREATE TABLE IF NOT EXISTS RodeWithChecked (activityId TEXT PRIMARY KEY, version INTEGER)')
    db.execute('DELETE FROM RodeWithChecked WHERE version IS NOT ?', [VERSION])
    gone = 'DELETE FROM RodeWith WHERE activityId = OLD.id OR otherActivityId = OLD.id; DELETE FROM RodeWithChecked WHERE activityId = OLD.id;'
    db.execute(f'CREATE TRIGGER IF NOT EXISTS RodeWith_delete AFTER DELETE ON Activity BEGIN {gone} END')
    db.execute(f'CREATE TRIGGER IF NOT EXISTS RodeWith_id AFTER UPDATE OF id ON Activity WHEN NEW.id IS NOT OLD.id BEGIN {gone} END')
    # Compared again: a new row (INSERT OR REPLACE's implicit delete fires no trigger), and a change to what the comparison reads
    db.execute('CREATE TRIGGER IF NOT EXISTS RodeWith_insert AFTER INSERT ON Activity '
               'BEGIN DELETE FROM RodeWithChecked WHERE activityId = NEW.id; END')
    db.execute('CREATE TRIGGER IF NOT EXISTS RodeWith_changed AFTER UPDATE OF startDate, startDateLocal, elapsedTime, movingTime, sportType, '
               'riderId, source ON Activity BEGIN DELETE FROM RodeWithChecked WHERE activityId = NEW.id; END')
    for op, row in (('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS RodeWith_streams_{op.lower()} AFTER {op} ON ActivityStream
                       BEGIN DELETE FROM RodeWithChecked WHERE activityId = {row}.activityId; END''')


# ---------- comparing two tracks (pure) ----------

def _dist_m(p, q):
    """Metres between two [lat, lng] points close together (equirectangular: well within a metre at these distances)."""
    dlat = (q[0] - p[0]) * _M_PER_DEG
    dlng = (q[1] - p[1]) * _M_PER_DEG * cos(radians((p[0] + q[0]) / 2))
    return sqrt(dlat * dlat + dlng * dlng)


def _at(times, points, t):
    """[lat, lng] at second t of a timed track, between the points either side when they are at most GAP_S apart, else the nearest within
    GAP_S / 2; None when it wasn't recording then."""
    i = bisect.bisect_left(times, t)
    if i < len(times) and times[i] == t:
        return points[i]
    if 0 < i < len(times) and times[i] - times[i - 1] <= GAP_S:
        f = (t - times[i - 1]) / (times[i] - times[i - 1])
        p, q = points[i - 1], points[i]
        return [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]
    near = [k for k in (i - 1, i) if 0 <= k < len(times) and abs(times[k] - t) <= GAP_S / 2]
    return points[min(near, key=lambda k: abs(times[k] - t))] if near else None


def _near(times, points, t, p):
    """True when the track comes within TOGETHER_M of p between NEAR_S before t and NEAR_S after, False when it doesn't, None when it has no
    point within GAP_S / 2 of t (it wasn't recording then). At most about 60 points are looked at."""
    i = bisect.bisect_left(times, t - GAP_S / 2)
    if i >= len(times) or times[i] > t + GAP_S / 2:
        return None
    lo, hi = bisect.bisect_left(times, t - NEAR_S), bisect.bisect_right(times, t + NEAR_S)
    step = max(1, (hi - lo) // 60)
    return any(_dist_m(p, points[k]) <= TOGETHER_M for k in range(lo, hi, step)) or \
        _dist_m(p, points[hi - 1]) <= TOGETHER_M


def stretches(a, b, offset_s, start_s, end_s):
    """The stretches two timed tracks ((times, points), as duplicates._timed_track gives them) were together: [(first, last, together_s)] in
    a's seconds, of at least MIN_STRETCH_S each. offset_s: b's second 0 is a's second offset_s. start_s, end_s: the seconds of a both were
    out (their spans' overlap)."""
    bt = [x + offset_s for x in b[0]]
    marks = []                                       # (second, together?) for each moment both were recording
    t = start_s
    while t <= end_s:
        p = _at(a[0], a[1], t)
        if p is not None:
            near = _near(bt, b[1], t, p)
            if near is not None:
                marks.append((t, near))
        t += STEP_S
    out, cur = [], None                              # cur: [first, last together, together moments]
    for t, ok in marks:
        if ok:
            if cur and t - cur[1] <= BRIDGE_S + STEP_S:
                cur[1] = t
                cur[2] += 1
            else:
                if cur:
                    out.append(cur)
                cur = [t, t, 1]
    if cur:
        out.append(cur)
    return [(f, l, n * STEP_S) for f, l, n in out if n * STEP_S >= MIN_STRETCH_S]


def _metres_in(track, dist, windows, offset_s=0):
    """How far a track went in these windows ([(first, last)] in seconds of the other activity; offset_s: this one's second 0 is that one's
    second offset_s): from its distance stream when it has one point for each, else along its points."""
    times, points = track
    total = 0.0
    for f, l in windows:
        i, j = bisect.bisect_left(times, f - offset_s), bisect.bisect_right(times, l - offset_s) - 1
        if j <= i:
            continue
        if dist and len(dist) == len(times) and dist[i] is not None and dist[j] is not None:
            total += max(0.0, dist[j] - dist[i])
        else:
            total += sum(_dist_m(points[k], points[k + 1]) for k in range(i, j))
    return total


def compare(a_row, b_row, a_track=None, b_track=None):
    """{'shared_s', 'a_m', 'b_m'} when two activities (rows with startDate, startDateLocal, elapsedTime, movingTime, timezone, id and streams
    unless the tracks are given) were done together, else None. Doesn't look at their sports or athletes: candidates() does."""
    from services import duplicates
    sa, sb = duplicates.span(a_row), duplicates.span(b_row)
    if not sa or not sb:
        return None
    first, last = max(sa[0], sb[0]), min(sa[1], sb[1])
    if (last - first).total_seconds() < MIN_STRETCH_S:
        return None
    a = a_track or duplicates._timed_track(a_row)
    b = b_track or duplicates._timed_track(b_row)
    if not a or not b:
        return None
    offset = (sb[0] - sa[0]).total_seconds()
    found = stretches(a, b, offset, (first - sa[0]).total_seconds(), (last - sa[0]).total_seconds())
    shared = sum(n for _, _, n in found)
    shorter = min(_own_secs(a_row, sa), _own_secs(b_row, sb))
    if not found or shared < min(MIN_SHARED_S, MOST * shorter):
        return None
    windows = [(f, l) for f, l, _ in found]
    return {'shared_s': int(shared), 'a_m': round(_metres_in(a, _dist_of(a_row), windows)),
            'b_m': round(_metres_in(b, _dist_of(b_row), windows, offset))}


def _own_secs(row, sp):
    """An activity's own time: moving, else elapsed."""
    return int(row['movingTime'] or 0) or (sp[1] - sp[0]).total_seconds()


def _dist_of(row):
    """The distance stream lined up with _timed_track's points: only when every point has a position, so they are one for one."""
    import json
    try:
        st = json.loads(row['streams']) if 'streams' in row.keys() and row['streams'] else {}
        t, ll, d = ((st.get(k) or {}).get('data') or [] for k in ('time', 'latlng', 'distance'))
    except (ValueError, TypeError, AttributeError):
        return None
    if len(t) == len(ll) == len(d) and all(p and p[0] is not None and p[1] is not None for p in ll):
        return d
    return None


# ---------- finding and storing ----------

_COLS = 'id, riderId, sportType, source, startDate, startDateLocal, elapsedTime, movingTime, timezone'


def _shown():
    from services.whose import SHOWN_RIDERS_SQL
    return f'riderId IN {SHOWN_RIDERS_SQL}'


def _eligible(row):
    """An outdoor activity of a shown athlete that could have a track: not typed in, not indoors."""
    from services import duplicates, sports
    return not sports.is_virtual(row['sportType']) and not duplicates.is_manual(row)


def candidates(db, row):
    """Other athletes' activities that could have been done with this one: the same sport family, times that overlap, boxes that meet (when
    both have one). Rows of _COLS."""
    from services import duplicates, tracks
    sp = duplicates.span(row)
    if not sp or row['riderId'] is None or not _eligible(row):
        return []
    day = str(row['startDateLocal'] or row['startDate'] or '')[:10]
    rows = db.execute(f"SELECT {_COLS} FROM Activity WHERE id <> ? AND riderId IS NOT NULL AND riderId <> ? AND {_shown()} "
                      "AND date(startDateLocal) BETWEEN date(?, '-1 day') AND date(?, '+1 day')",
                      [row['id'], row['riderId'], day, day]).fetchall()
    family = duplicates._sport_family(row)
    out = []
    for r in rows:
        if not _eligible(r) or duplicates._sport_family(r) != family:
            continue
        so = duplicates.span(r)
        if not so or (min(sp[1], so[1]) - max(sp[0], so[0])).total_seconds() < MIN_STRETCH_S:
            continue
        out.append(r)
    if out:
        boxes = {b[0]: b[1:] for b in db.execute(
            f"SELECT activityId, minLat, maxLat, minLng, maxLng FROM ActivityTrack WHERE activityId IN ({','.join('?' * (len(out) + 1))})",
            [row['id'], *(r['id'] for r in out)])}
        mine = boxes.get(row['id'])
        if mine is not None and mine[0] is None:
            return []                                    # a summary with no box: no GPS
        if mine is not None:
            grow = TOGETHER_M / _M_PER_DEG * 2           # the boxes are of the points; the comparison allows TOGETHER_M and a little more
            mine = (mine[0] - grow, mine[1] + grow, mine[2] - grow * 2, mine[3] + grow * 2)
            out = [r for r in out if r['id'] not in boxes or tracks.overlaps(mine, boxes[r['id']])]
    return out


def _streams_of(db, ids):
    from services import streams as _streams
    if not ids:
        return {}
    return {r[0]: r for r in db.execute(f"SELECT {_COLS}, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(ids))})",
                                        list(ids)).fetchall()}


def _find(db, act_id, skip=()):
    """What check() writes, worked out with reads only: (act_id, [(other id, compare()'s result)]) or None when there's no such activity."""
    from services import duplicates
    row = db.execute(f'SELECT {_COLS} FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row:
        return None
    others = [r for r in candidates(db, row) if r['id'] not in skip]
    found = []
    if others:
        got = _streams_of(db, [act_id, *(r['id'] for r in others)])
        me = got.get(act_id)
        mine = duplicates._timed_track(me) if me else None
        if mine:
            for r in others:
                o = got.get(r['id'])
                res = compare(me, o, mine) if o else None
                if res:
                    found.append((r['id'], res))
    return act_id, found


def _store(db, found, skip=()):
    """Write what _find found: the activity's pairs replaced (but those with skip's, which were compared from their side), and it marked
    checked. Returns how many pairs it has now, not counting skip's. Does not commit."""
    if found is None:
        return 0
    act_id, pairs = found
    old = {r[0] for r in db.execute('SELECT otherActivityId FROM RodeWith WHERE activityId=?', [act_id])}
    old = {o for o in old if o not in skip}
    for other in old:
        db.execute('DELETE FROM RodeWith WHERE (activityId=? AND otherActivityId=?) OR (activityId=? AND otherActivityId=?)',
                   [act_id, other, other, act_id])
    for other, res in pairs:
        db.executemany('INSERT OR REPLACE INTO RodeWith (activityId, otherActivityId, sharedSecs, sharedM) VALUES (?,?,?,?)',
                       [(act_id, other, res['shared_s'], res['a_m']), (other, act_id, res['shared_s'], res['b_m'])])
    db.execute('INSERT OR REPLACE INTO RodeWithChecked (activityId, version) VALUES (?, ?)', [act_id, VERSION])
    return len(pairs)


def check(db, act_id, skip=()):
    """Compare one activity with every candidate (but those in skip, already compared with it), replace its pairs with what's found, and mark
    it checked. Returns how many pairs it has now (not counting skip's). Does not commit."""
    return _store(db, _find(db, act_id, skip), skip)


def note(db, act_id):
    """A new activity (an import, a sync, an upload): compare it now, so its page and the other's say so at once. Never raises. Does not
    commit."""
    try:
        check(db, act_id)
    except Exception:
        log.warning('Looking for who %s was done with failed', act_id, exc_info=True)


def _todo(db):
    return [r[0] for r in db.execute(f'SELECT id FROM Activity a WHERE {_shown()} AND NOT EXISTS '
                                     '(SELECT 1 FROM RodeWithChecked c WHERE c.activityId = a.id) ORDER BY startDateLocal DESC')]


def missing(db):
    """How many activities haven't been compared yet."""
    return len(_todo(db))


class _Before:
    """The activities fill() compared before the n-th, which the n-th needn't be compared with again: `id in _Before(order, n)`."""
    def __init__(self, order, n):
        self.order, self.n = order, n

    def __contains__(self, aid):
        return self.order.get(aid, self.n) < self.n


def fill(db, on_batch=None):
    """Compare every activity not yet compared, newest first, each pair once. Returns how many pairs were found. on_batch(done, total)
    before each batch's commit (the Status and logs page's progress). Commits."""
    todo = _todo(db)
    order, pairs = {aid: n for n, aid in enumerate(todo)}, 0
    for i in range(0, len(todo), _BATCH):
        # Each batch is worked out before anything is written, so the write lock is held only for the writes: holding it through the
        # comparisons kept the worker and the page's writes waiting seconds at a time, and some gave up ("database is locked")
        found = [(_find(db, aid, skip=_Before(order, n)), n) for n, aid in enumerate(todo[i:i + _BATCH], i)]
        for f, n in found:
            pairs += _store(db, f, skip=_Before(order, n))
        if on_batch:
            on_batch(min(i + _BATCH, len(todo)), len(todo))
        db.commit()
    return pairs


# ---------- reading ----------

def when_text(secs):
    """'1 h 10', '30 min'."""
    m = int(round((secs or 0) / 60))
    h, m = divmod(m, 60)
    return f'{h} h {m:02d}' if h else f'{m} min'


def text(shared_s, own_s):
    """'Together for 1 h 10 of 2 h 05', or None when that's all of it (or near enough, WHOLE): then "With Sam" says it."""
    if not own_s or shared_s >= WHOLE * own_s:
        return None
    return f'Together for {when_text(shared_s)} of {when_text(own_s)}'


def for_activity(db, act_id, own_s=None):
    """Who this activity was done with: [{activity_id, rider_id, name, avatar, own, shared_s, shared_m, text}], longest together first. An
    activity not yet compared (one that arrived by a way that doesn't call note) is compared first. Only athletes shown here."""
    from services.whose import SHOWN_RIDERS_SQL
    if not db.execute('SELECT 1 FROM RodeWithChecked WHERE activityId=?', [str(act_id)]).fetchone():
        try:
            check(db, str(act_id))
            db.commit()
        except Exception:
            db.rollback()
            log.warning('Looking for who %s was done with failed', act_id, exc_info=True)
    from services.whose import owner_rider_id
    owner = owner_rider_id()
    if own_s is None:
        got = db.execute('SELECT movingTime, elapsedTime FROM Activity WHERE id=?', [str(act_id)]).fetchone()
        own_s = (got[0] or got[1]) if got else None
    rows = db.execute(f'''SELECT w.otherActivityId, w.sharedSecs, w.sharedM, a.riderId, r.name, r.avatarPath
                          FROM RodeWith w JOIN Activity a ON a.id = w.otherActivityId JOIN Rider r ON r.id = a.riderId
                          WHERE w.activityId = ? AND a.riderId IN {SHOWN_RIDERS_SQL}
                          ORDER BY w.sharedSecs DESC, r.name''', [str(act_id)]).fetchall()
    return [{'activity_id': str(r[0]), 'rider_id': r[3], 'name': r[4], 'avatar': r[5], 'own': owner is not None and r[3] == owner,
             'shared_s': r[1], 'shared_m': r[2], 'text': text(r[1], own_s)} for r in rows]


def tracks(db, ids):
    """{activity id: [[lat, lng]]}, at most TRACK_POINTS each: the tracks of the activities this one was done with, drawn on its map."""
    from services import duplicates
    out = {}
    for aid, row in _streams_of(db, [str(i) for i in ids]).items():
        tr = duplicates._timed_track(row)
        if tr:
            keep = max(1, -(-len(tr[1]) // TRACK_POINTS))
            out[str(aid)] = [[round(p[0], 6), round(p[1], 6)] for p in tr[1][::keep]]
    return out


def with_sql(rider_id=None):
    """SQL on Activity a: done with someone shown here (rider_id None), or with that athlete (an int): the lists' with= filter."""
    from services.whose import SHOWN_RIDERS_SQL
    who = f'o.riderId = {int(rider_id)}' if rider_id is not None else f'o.riderId IN {SHOWN_RIDERS_SQL}'
    return f'EXISTS (SELECT 1 FROM RodeWith w JOIN Activity o ON o.id = w.otherActivityId WHERE w.activityId = a.id AND {who})'


def people(db, where='1', params=()):
    """[(rider id, name)] of everyone shown here that an activity matching where (SQL on Activity a) was done with, by name: the with= filter's
    choices."""
    from services.whose import SHOWN_RIDERS_SQL
    return [(r[0], r[1]) for r in db.execute(f'''SELECT DISTINCT o.riderId, r.name FROM RodeWith w JOIN Activity a ON a.id = w.activityId
                                                JOIN Activity o ON o.id = w.otherActivityId JOIN Rider r ON r.id = o.riderId
                                                WHERE {where} AND o.riderId IN {SHOWN_RIDERS_SQL} ORDER BY r.name, o.riderId''', list(params))]


def by_activity(db):
    """{activity id: [{rider_id, name, avatar}]} for every activity done with someone: what the lists' rows show, read once a request."""
    from services.whose import SHOWN_RIDERS_SQL
    out = {}
    for aid, rid, name, avatar in db.execute(f'''SELECT w.activityId, a.riderId, r.name, r.avatarPath
                                                 FROM RodeWith w JOIN Activity a ON a.id = w.otherActivityId JOIN Rider r ON r.id = a.riderId
                                                 WHERE a.riderId IN {SHOWN_RIDERS_SQL}
                                                 ORDER BY w.activityId, w.sharedSecs DESC'''):
        people = out.setdefault(str(aid), [])
        if not any(p['rider_id'] == rid for p in people):
            people.append({'rider_id': rid, 'name': name, 'avatar': avatar})
    return out


# ---------- side by side (the compare view) ----------

SERIES_POINTS = 600         # the compare view's charts: at most this many moments...
SERIES_STEP_S = 5           # ...this far apart at least
SPEED_WINDOW_S = 30         # speed at a moment: the distance gone in this long round it
TRACK_POINTS = 1500         # each track on the map: at most this many points
EDGE_S = 60                 # the charts start this long before the first stretch together and end this long after the last


def _value_at(times, values, t):
    """A stream's value at second t: between the samples either side when they are at most GAP_S apart, else the nearest within GAP_S / 2;
    None when it wasn't recording then."""
    i = bisect.bisect_left(times, t)
    if i < len(times) and times[i] == t:
        return values[i]
    if 0 < i < len(times) and times[i] - times[i - 1] <= GAP_S:
        f = (t - times[i - 1]) / (times[i] - times[i - 1])
        return values[i - 1] + (values[i] - values[i - 1]) * f
    near = [k for k in (i - 1, i) if 0 <= k < len(times) and abs(times[k] - t) <= GAP_S / 2]
    return values[min(near, key=lambda k: abs(times[k] - t))] if near else None


def _stream(row, key):
    """(times, values) of one stream, the samples with both, or None."""
    import json
    try:
        st = json.loads(row['streams']) if row['streams'] else {}
        t, v = ((st.get(k) or {}).get('data') or [] for k in ('time', key))
    except (ValueError, TypeError, AttributeError):
        return None
    pts = [(x, y) for x, y in zip(t, v) if x is not None and y is not None]
    return ([x for x, _ in pts], [y for _, y in pts]) if len(pts) > 1 else None


def _along(track, dist):
    """Metres along a timed track at each of its points: its distance stream when that has one for each point (_dist_of), else along the
    points. Never going back (GPS wander, a gap in the stream)."""
    times, points = track
    if dist and len(dist) == len(times):
        out, last = [], 0.0
        for d in dist:
            last = max(last, d if d is not None else last)
            out.append(last)
        return out
    out = [0.0]
    for k in range(1, len(points)):
        out.append(out[-1] + _dist_m(points[k - 1], points[k]))
    return out


def _speed_at(times, along, t):
    d1, d0 = _value_at(times, along, t + SPEED_WINDOW_S / 2), _value_at(times, along, t - SPEED_WINDOW_S / 2)
    return None if d0 is None or d1 is None else max(0.0, (d1 - d0) / SPEED_WINDOW_S)


def _local_secs(row):
    """Seconds into the local day the activity started at, for the compare view's clock."""
    s = str(row['startDateLocal'] or row['startDate'] or '')
    try:
        h, m, sec = (int(float(x)) for x in s[11:19].split(':'))
        return h * 3600 + m * 60 + sec
    except ValueError:
        return 0


def side_by_side(db, act_id, other_id):
    """Two activities done together, for the compare view (routes/activities.together, GET /api/v1/activities/<id>/together/<other>):
    {'stretches': [{'from_s', 'to_s', 'secs'}], 'clock_s', 'grid': [seconds], 'style', 'people': [this activity's athlete, the other's]},
    every second on this activity's clock (0 at its start; clock_s is that start's second of the local day). Each person:
    {activity_id, activity_name, sport, rider_id, name, avatar, track [[lat, lng]], track_s [seconds], speed [m/s or None at each grid
    moment], hr [bpm or None] or None without a heart rate, and over the stretches together: dist_m, secs, avg_mps, avg_hr, max_hr}. None
    when the two weren't found together (RodeWith), either athlete isn't shown here, or a track has gone."""
    from services import duplicates, sports
    from services.whose import SHOWN_RIDERS_SQL
    act_id, other_id = str(act_id), str(other_id)
    if not db.execute(f'''SELECT 1 FROM RodeWith w JOIN Activity a ON a.id = w.activityId JOIN Activity o ON o.id = w.otherActivityId
                          WHERE w.activityId=? AND w.otherActivityId=? AND a.riderId IN {SHOWN_RIDERS_SQL} AND o.riderId IN {SHOWN_RIDERS_SQL}''',
                      [act_id, other_id]).fetchone():
        return None
    got = _streams_of(db, [act_id, other_id])
    a_row, b_row = got.get(act_id), got.get(other_id)
    if not a_row or not b_row:
        return None
    sa, sb = duplicates.span(a_row), duplicates.span(b_row)
    a, b = duplicates._timed_track(a_row), duplicates._timed_track(b_row)
    if not sa or not sb or not a or not b:
        return None
    offset = (sb[0] - sa[0]).total_seconds()
    first, last = max(sa[0], sb[0]), min(sa[1], sb[1])
    start_s, end_s = (first - sa[0]).total_seconds(), (last - sa[0]).total_seconds()
    found = stretches(a, b, offset, start_s, end_s)
    if not found:
        return None
    lo, hi = max(start_s, found[0][0] - EDGE_S), min(end_s, found[-1][1] + EDGE_S)
    step = max(SERIES_STEP_S, -(-(hi - lo) // SERIES_POINTS))
    grid = []
    t = lo
    while t <= hi:
        grid.append(int(t))
        t += step
    windows = [(f, l) for f, l, _ in found]

    def person(row, track, off):
        times = [x + off for x in track[0]]
        along = _along(track, _dist_of(row))
        hr = _stream(row, 'heartrate')
        hr_t = [x + off for x in hr[0]] if hr else None
        speed = [_speed_at(times, along, s) for s in grid]
        hr_at = [_value_at(hr_t, hr[1], s) for s in grid] if hr else None
        dist_m = _metres_in(track, _dist_of(row), windows, off)
        secs = sum(l - f for f, l in windows)
        inside = [s for s in grid if any(f <= s <= l for f, l in windows)]
        hrs = [v for v in ((_value_at(hr_t, hr[1], s) for s in inside) if hr else ()) if v]
        peak = [v for x, v in zip(hr_t, hr[1]) if v and any(f <= x <= l for f, l in windows)] if hr else []
        keep = max(1, -(-len(times) // TRACK_POINTS))
        info = db.execute('SELECT a.name, a.sportType, a.riderId, r.name, r.avatarPath FROM Activity a LEFT JOIN Rider r ON r.id = a.riderId '
                          'WHERE a.id=?', [row['id']]).fetchone()
        return {'activity_id': str(row['id']), 'activity_name': info[0] or sports.label(info[1]), 'sport': info[1], 'rider_id': info[2],
                'name': info[3], 'avatar': info[4],
                'track': [[round(p[0], 6), round(p[1], 6)] for p in track[1][::keep]], 'track_s': [round(x) for x in times[::keep]],
                'speed': [round(v, 2) if v is not None else None for v in speed],
                'hr': [round(v) if v is not None else None for v in hr_at] if hr else None,
                'dist_m': round(dist_m), 'secs': int(secs), 'avg_mps': round(dist_m / secs, 3) if secs else None,
                'avg_hr': round(sum(hrs) / len(hrs)) if hrs else None, 'max_hr': round(max(peak)) if peak else None}

    return {'stretches': [{'from_s': int(f), 'to_s': int(l), 'secs': int(n)} for f, l, n in found], 'clock_s': _local_secs(a_row),
            'grid': grid, 'style': sports.rate_style(a_row['sportType']),
            'people': [person(a_row, a, 0), person(b_row, b, offset)]}
