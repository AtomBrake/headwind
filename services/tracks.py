"""Where each activity went, without reading its streams. An activity's streams are its whole recording as JSON (often most of a megabyte for a
ride), so anything that only needs to know where it went keeps a small summary here instead, one ActivityTrack row per activity:

  - its bounding box and the map cells it passes through (CELL degrees square), so a new segment is matched only against the activities that
    went near it (services/segments.scan_all_activities);
  - the simplified lines the heatmap draws (routes/heatmap.py): only the points needed to keep within SIMPLIFY_M of the recorded track, so
    straight roads take a few points and bends keep theirs (services/matched.py spaces them out evenly again to compare routes);
  - how far its GPS and time streams are out of step, and its sensors' (services/reimport.out_of_step: To review lists those to read again);
  - whether its power was measured (has_power), for the lists' Power filter (services/activity_filters.py).

A row is made from the streams the first time it is needed (fill), and triggers drop it when the streams change or the activity is deleted, so it
is never stale. An activity with no GPS gets a row with no box, so it is not read again."""
import json
import logging
import sqlite3
import time
from heapq import heapify, heappop, heappush
from math import cos, isfinite, radians

from services import batches

log = logging.getLogger(__name__)

SIMPLIFY_M = 10     # metres the live heatmap's line may stray from the recorded track
SIMPLIFY_HD_M = 5   # the same for the HD export's
VERSION = 3         # how the summaries are made: rows made another way (1: every nth point, 50 and 250 a track; 2: no sensorsOut) are made again
OUT_SQL = '(outOfStep != 0 OR sensorsOut != 0)'     # what the index ActivityTrack_out covers: a query with this reads no row's lines
# SQL on Activity a: it has measured power. False too for one not looked at yet (fill_power)
POWER_SQL = 'EXISTS (SELECT 1 FROM ActivityTrack t WHERE t.power = 1 AND t.activityId = a.id)'
# SQL on Activity: 1 when Strava's API said that the power is Strava's own estimate, which its streams then hold too
_GUESSED_SQL = "(CASE WHEN json_valid(rawData) THEN json_extract(rawData, '$.device_watts') END IS 0)"
_BATCH = 50       # activities read at a time while filling: streams are large
CELL = 0.005      # degrees: ~550 m north-south, ~350 m east-west in the UK; larger than any matcher tolerance (75 m) below MAX_CELL_LAT
MAX_CELL_LAT = 80 # nearer the poles a cell gets narrower than the tolerances, so cells aren't used there
_M_PER_DEG = 111_320.0


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityTrack (
        activityId TEXT PRIMARY KEY,
        minLat REAL, maxLat REAL, minLng REAL, maxLng REAL,     -- NULL: no GPS track
        line   TEXT,                                            -- JSON [[lat, lng], ...] within SIMPLIFY_M of the track, at 5 places, or NULL
        lineHd TEXT,                                            -- the same within SIMPLIFY_HD_M
        cells  TEXT,                                            -- the cells (cell_of) of every point, space-separated; NULL: unknown
        outOfStep INTEGER,                                      -- how many more times than positions (stored before 0.7.7); 0 in step
        version INTEGER,                                        -- VERSION when it was made
        sensorsOut INTEGER,                                     -- the most values a sensor is away from the times (sensors_out); 0 in step
        garminRead INTEGER,                                     -- 1: out of step after its file was read from Garmin again (still_out)
        power INTEGER                                           -- 1: it has measured power (has_power), 0: none; NULL: not looked at (fill_power)
    )''')
    have = {r[1] for r in db.execute('PRAGMA table_info(ActivityTrack)')}
    for col in ('outOfStep', 'version', 'sensorsOut', 'garminRead', 'power'):
        if col not in have:
            db.execute(f'ALTER TABLE ActivityTrack ADD COLUMN {col} INTEGER')
    # Rows made before a column or another way of making them: made again from the streams (app._track_summaries, or the next fill)
    db.execute('DELETE FROM ActivityTrack WHERE version IS NOT ?', [VERSION])
    # The notices bar counts these on every page, and the lines before them in a row are long
    db.execute(f'CREATE INDEX IF NOT EXISTS ActivityTrack_out ON ActivityTrack(activityId, outOfStep, sensorsOut, garminRead) WHERE {OUT_SQL}')
    db.execute('CREATE INDEX IF NOT EXISTS ActivityTrack_power ON ActivityTrack(power, activityId)')      # POWER_SQL and _no_power, without the lines
    # Any write that can change an activity's track, or its id, drops the summary; fill() makes it again when it's next needed. AFTER INSERT
    # covers INSERT OR REPLACE, whose implicit delete fires no trigger. The streams are in ActivityStream (services/streams.py, made first).
    db.execute('''CREATE TRIGGER IF NOT EXISTS ActivityTrack_insert AFTER INSERT ON Activity
                  BEGIN DELETE FROM ActivityTrack WHERE activityId = NEW.id; END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS ActivityTrack_id AFTER UPDATE OF id ON Activity
                  BEGIN DELETE FROM ActivityTrack WHERE activityId = OLD.id; END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS ActivityTrack_delete AFTER DELETE ON Activity
                  BEGIN DELETE FROM ActivityTrack WHERE activityId = OLD.id; END''')
    for op, row in (('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS ActivityTrack_streams_{op.lower()} AFTER {op} ON ActivityStream
                       BEGIN DELETE FROM ActivityTrack WHERE activityId = {row}.activityId; END''')


def latlng_of(streams):
    """The [lat, lng] list from an activity's streams: JSON text or already parsed. [] when there is none or it doesn't parse."""
    if isinstance(streams, (str, bytes)):
        try:
            streams = json.loads(streams or '{}')
        except Exception:
            return []
    if not isinstance(streams, dict):
        return []
    return (streams.get('latlng') or {}).get('data') or []


def simplify(points, tol_m):
    """The points of a [lat, lng] track needed to keep the line through them within tol_m metres of every point (Ramer-Douglas-Peucker): the
    first and last, and each bend."""
    if len(points) < 3:
        return list(points)
    kx, ky = _M_PER_DEG * cos(radians(points[0][0])), _M_PER_DEG
    return [points[i] for i in keep_indexes([p[1] * kx for p in points], [p[0] * ky for p in points], tol_m)]


_BLOCK = 16             # keep_indexes: points to a box
_SCAN = 8 * _BLOCK      # and the longest stretch where looking at every point is quicker than using the boxes
_TIE = 1 + 1e-6         # and how much farther (squared) a point must be to be worth looking for


def keep_indexes(xs, ys, tol_m, upright=False):
    """Ramer-Douglas-Peucker on a line of flat x and y in metres: the indexes to keep, first and last included, so that no point left out is
    more than tol_m from the straight line between the kept points either side of it. simplify and planned_routes.simplify are this with their
    own projections. Iterative, so a long track can't overflow the stack.

    upright: measured straight up and down instead, for a profile of heights (ys) against metres along (xs, never falling): live_share._profile.

    Looking at every point for the farthest one, at every split, takes time by the square of the length on a track that zigzags, where each
    split takes off only a point or two. So a long stretch is searched through boxes around each _BLOCK points, around each two of those, and
    so on: no point is farther from a segment than the farthest corner of its box, so most boxes are never opened."""
    n = len(xs)
    if n < 3:
        return list(range(n))
    keep = [False] * n
    keep[0] = keep[-1] = True
    tol2 = tol_m * tol_m
    levels = _boxes(xs, ys) if n > _SCAN else None
    farthest, reach = (_farthest_upright, _reach_upright) if upright else (_farthest, _reach)
    todo = [(0, n - 1)]
    while todo:
        a, b = todo.pop()
        if b - a > _SCAN:
            at = _farthest_boxed(xs, ys, levels, a, b, tol2, farthest, reach(xs, ys, a, b))
        else:
            at = farthest(xs, ys, a, b, a + 1, b, tol2)[1]
        if at is not None:
            keep[at] = True
            todo += [(a, at), (at, b)]
    return [i for i in range(n) if keep[i]]


def _farthest(xs, ys, a, b, lo, hi, worst):
    """(squared distance, index) of the point in lo..hi-1 farthest from the segment a-b, or (worst, None) when none is farther than worst."""
    ax, ay, dx, dy = xs[a], ys[a], xs[b] - xs[a], ys[b] - ys[a]
    ll = dx * dx + dy * dy
    at = None
    for i in range(lo, hi):
        px, py = xs[i] - ax, ys[i] - ay
        t = (px * dx + py * dy) / ll if ll else 0.0     # to the segment, not its line: a track can double back
        if t > 0.0:
            if t > 1.0:
                t = 1.0
            px -= t * dx
            py -= t * dy
        d2 = px * px + py * py
        if d2 > worst:
            worst, at = d2, i
    return worst, at


def _reach(xs, ys, a, b):
    """A function giving the squared distance from the segment a-b to the farthest corner of a box: no point in it is farther."""
    ax, ay, dx, dy = xs[a], ys[a], xs[b] - xs[a], ys[b] - ys[a]
    ll = dx * dx + dy * dy

    def reach(box):
        x0, x1, y0, y1 = box
        most = 0.0
        for x, y in ((x0, y0), (x0, y1), (x1, y0), (x1, y1)):
            px, py = x - ax, y - ay
            t = (px * dx + py * dy) / ll if ll else 0.0
            if t > 0.0:
                if t > 1.0:
                    t = 1.0
                px -= t * dx
                py -= t * dy
            d2 = px * px + py * py
            if d2 > most:
                most = d2
        return most
    return reach


def _farthest_upright(xs, ys, a, b, lo, hi, worst):
    """_farthest, measured straight up and down to the line through a and b; from a's height when there is no distance between them."""
    ax, ay, dx, dy = xs[a], ys[a], xs[b] - xs[a], ys[b] - ys[a]
    if not dx:
        dx, dy = 1.0, 0.0
    at = None
    for i in range(lo, hi):
        d = ys[i] - ay - (xs[i] - ax) / dx * dy
        d2 = d * d
        if d2 > worst:
            worst, at = d2, i
    return worst, at


def _reach_upright(xs, ys, a, b):
    """_reach, measured as _farthest_upright does."""
    ax, ay, dx, dy = xs[a], ys[a], xs[b] - xs[a], ys[b] - ys[a]
    if not dx:
        dx, dy = 1.0, 0.0

    def reach(box):
        x0, x1, y0, y1 = box
        u0, u1 = (x0 - ax) / dx * dy, (x1 - ax) / dx * dy       # how far the line has climbed at either side of the box
        if u0 > u1:
            u0, u1 = u1, u0
        d = max(y1 - ay - u0, u1 - (y0 - ay))
        return d * d
    return reach


def _boxes(xs, ys):
    """[[(min x, max x, min y, max y), ...], ...]: the boxes around each _BLOCK points, then around each two boxes of the level before."""
    level = []
    for i in range(0, len(xs), _BLOCK):
        x, y = xs[i:i + _BLOCK], ys[i:i + _BLOCK]
        level.append((min(x), max(x), min(y), max(y)))
    levels = [level]
    while len(level) > 1:
        level = [(min(p[0], q[0]), max(p[1], q[1]), min(p[2], q[2]), max(p[3], q[3]))
                 for p, q in zip(level[::2], level[1::2] + level[-1:])]         # an odd one out is paired with itself
        levels.append(level)
    return levels


def _farthest_boxed(xs, ys, levels, a, b, tol2, farthest, reach):
    """The index of the point between a and b farthest from the segment a-b, or None when all are within the tolerance. Of points as far as each
    other to a millionth, any one: on an even zigzag half the points are, and telling them apart would mean looking at them all.
    farthest and reach (for a-b) say how distance is measured."""
    lo, hi = a // _BLOCK + 1, b // _BLOCK               # the whole blocks between them; the points either side are looked at one by one
    worst, at = farthest(xs, ys, a, b, a + 1, lo * _BLOCK, tol2)
    worst, i = farthest(xs, ys, a, b, hi * _BLOCK, b, worst)
    at = at if i is None else i
    heap, level = [], 0
    while lo < hi:                                      # the fewest boxes that cover the blocks
        if lo & 1:
            heap.append((-reach(levels[level][lo]), level, lo))
            lo += 1
        if hi & 1:
            hi -= 1
            heap.append((-reach(levels[level][hi]), level, hi))
        lo, hi, level = lo // 2, hi // 2, level + 1
    heapify(heap)
    while heap:                                         # the box that reaches farthest first, until none can hold a farther point
        far, level, k = heappop(heap)
        if -far <= (worst if at is None else worst * _TIE):
            break
        if level:
            for c in (2 * k, 2 * k + 1):
                heappush(heap, (-reach(levels[level - 1][c]), level - 1, c))
        else:
            worst, i = farthest(xs, ys, a, b, k * _BLOCK, (k + 1) * _BLOCK, worst)
            at = at if i is None else i
    return at


def even(line, n):
    """n points evenly spaced along a [lat, lng] line by distance, first and last included (a simplified line has few points on straight roads
    and many on bends; something that counts points, like services/matched.py, wants them spread by distance)."""
    if len(line) < 2 or n < 2:
        return list(line)
    kx = cos(radians(line[0][0]))
    run = [0.0]
    for p, q in zip(line, line[1:]):
        run.append(run[-1] + ((q[0] - p[0]) ** 2 + ((q[1] - p[1]) * kx) ** 2) ** 0.5)
    if not run[-1]:
        return [line[0]] * n
    out, j = [], 0
    for k in range(n):
        at = run[-1] * k / (n - 1)
        while j < len(line) - 2 and run[j + 1] < at:
            j += 1
        seg = run[j + 1] - run[j]
        f = (at - run[j]) / seg if seg else 0.0
        out.append([line[j][0] + (line[j + 1][0] - line[j][0]) * f, line[j][1] + (line[j + 1][1] - line[j][1]) * f])
    return out


def _line_json(pts, tol_m):
    line = [[round(p[0], 5), round(p[1], 5)] for p in simplify(pts, tol_m)]
    return json.dumps(line, separators=(',', ':')) if len(line) >= 2 else None


def cell_of(lat, lng):
    return f'{int(lat // CELL)}:{int(lng // CELL)}'


def cells_near(points):
    """The cells any point within the matchers' tolerances of these points can be in: each point's cell and the eight around it. None when a point
    is too near a pole for cells to be safe."""
    out = set()
    for lat, lng in points:
        if abs(lat) > MAX_CELL_LAT:
            return None
        i, j = int(lat // CELL), int(lng // CELL)
        out.update(f'{i + di}:{j + dj}' for di in (-1, 0, 1) for dj in (-1, 0, 1))
    return out


def cells_of(latlng):
    """The set of cells a track's points are in, or None when that can't be trusted: a point that isn't a number pair (the box leaves it out,
    but a matcher could still see it), or one too near a pole."""
    try:
        if any(abs(p[0]) > MAX_CELL_LAT for p in latlng):
            return None
        return {f'{int(p[0] // CELL)}:{int(p[1] // CELL)}' for p in latlng}
    except (TypeError, IndexError, KeyError, ValueError, OverflowError):
        return None


def summarize(latlng):
    """(minLat, maxLat, minLng, maxLng, line, lineHd, cells) for a list of [lat, lng]; all None when there are fewer than two good points."""
    pts = [p for p in latlng if isinstance(p, (list, tuple)) and len(p) >= 2 and isinstance(p[0], (int, float)) and isinstance(p[1], (int, float))
           and isfinite(p[0]) and isfinite(p[1])]           # a point that isn't can never be within a tolerance of anything
    if len(pts) < 2:
        return None, None, None, None, None, None, None
    lats = [p[0] for p in pts]
    lngs = [p[1] for p in pts]
    line, line_hd = _line_json(pts, SIMPLIFY_M), _line_json(pts, SIMPLIFY_HD_M)
    cells = cells_of(latlng) if len(pts) == len(latlng) else None
    cells = ' '.join(sorted(cells)) if cells is not None else None
    return min(lats), max(lats), min(lngs), max(lngs), line, line_hd, cells


def out_of_step(streams):
    """How many more points the time stream has than the GPS (records with no fix, kept by a parser before 0.7.7), or fewer as a negative; 0
    with no GPS. Streams as JSON text or parsed."""
    if isinstance(streams, (str, bytes)):
        try:
            streams = json.loads(streams or '{}')
        except Exception:
            return 0
    if not isinstance(streams, dict):
        return 0
    ll, tm = latlng_of(streams), (streams.get('time') or {}).get('data') or []
    return len(tm) - len(ll) if ll and tm else 0


def sensors_out(streams):
    """The most values any sensor's stream (services/reimport.CHANNELS) has fewer, or more, than the time stream; 0 with no times. Parsed streams."""
    from services.reimport import CHANNELS
    count = lambda k: len((streams.get(k) or {}).get('data') or [])      # noqa: E731
    n = count('time') if isinstance(streams, dict) else 0
    return max((abs(count(k) - n) for k in CHANNELS if count(k)), default=0) if n else 0


def has_power(streams, guessed=False):
    """1 when the parsed streams have power that a device measured (a power meter, a smart trainer, a watch), else 0. Strava gives almost every
    ride an average power that it estimates, so averageWatts can't tell. guessed: Strava's API said that this one's is an estimate."""
    data = ((streams.get('watts') or {}).get('data') or []) if isinstance(streams, dict) else []
    return int(not guessed and any(isinstance(w, (int, float)) and w > 0 for w in data))


def _parsed(streams):
    if isinstance(streams, (str, bytes)):
        try:
            return json.loads(streams or '{}')
        except Exception:
            return {}
    return streams


def _row(activity_id, streams, guessed=False):
    """The ActivityTrack values for streams (JSON text, parsed, or None), in _INSERT's order."""
    streams = _parsed(streams)
    return [activity_id, *summarize(latlng_of(streams)), out_of_step(streams), VERSION, sensors_out(streams), has_power(streams, guessed)]


def _safe_row(activity_id, streams, guessed):
    """_row, or that of an activity without a track for one whose streams can't be read: one bad activity must not stop every page that fills."""
    try:
        return _row(activity_id, streams, guessed)
    except Exception:
        log.warning('The track of %s could not be read', activity_id, exc_info=True)
        return _row(activity_id, None, guessed)


_INSERT = ('INSERT OR REPLACE INTO ActivityTrack (activityId, minLat, maxLat, minLng, maxLng, line, lineHd, cells, outOfStep, version, sensorsOut, '
           'power) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')


def store(db, activity_id, streams):
    """Summarize streams (JSON text, parsed, or None) we already have in hand for an activity. Does not commit."""
    r = db.execute(f'SELECT {_GUESSED_SQL} FROM Activity WHERE id=?', [activity_id]).fetchone()
    db.execute(_INSERT, _row(activity_id, streams, bool(r and r[0])))


def still_out(db, activity_id):
    """An activity's file was read from Garmin again and its streams are out of step all the same: nothing asks for a full re-sync for it any
    more (services/reimport.GARMIN_CAN_SQL), until its streams change, which drops the row. Does not commit."""
    from services import streams as stream_store
    store(db, activity_id, stream_store.load_json(db, activity_id))
    db.execute('UPDATE ActivityTrack SET garminRead=1 WHERE activityId=?', [activity_id])


def _no_summary(db, where='1'):
    """[ids] of the activities without a summary. where: SQL on Activity a."""
    return [r[0] for r in db.execute('SELECT a.id FROM Activity a LEFT JOIN ActivityTrack t ON t.activityId = a.id '
                                     f'WHERE t.activityId IS NULL AND {where}')]


def _rows(db, ids, streams_sql):
    """The ActivityTrack values of these activities, from their streams."""
    return [_safe_row(aid, streams, guessed) for aid, streams, guessed in
            db.execute(f"SELECT id, {streams_sql}, {_GUESSED_SQL} FROM Activity WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()]


def fill(db, on_batch=None, where='1'):
    """Make the missing summaries, reading those activities' streams once. Returns how many it made. Commits. on_batch(done, total) is called
    before each batch's commit (app._track_summaries: the Status and logs page's progress bar). where: SQL on Activity a, to make only some of them.
    Each batch is worked out before anything is written (about 12 ms a track), so the write lock is held only for the
    inserts: holding it through the work made every other write, a page's included, wait up to seconds while all were made again."""
    from services.streams import sql as streams_sql
    todo = _no_summary(db, where)
    done = 0
    for ids in batches.of(todo, _BATCH):
        rows = _rows(db, ids, streams_sql())
        db.executemany(_INSERT, rows)
        done += len(ids)
        if on_batch:
            on_batch(done, len(todo))
        db.commit()
    return len(todo)


PAGE_WAIT_S = 3     # the most a page spends on summaries, or on its turn to write, before it opens without the rest


def fill_for_page(db, where='1'):
    """fill for a page that opens: it stops after PAGE_WAIT_S, and returns how many summaries are still missing. While the corrections after
    an update run (services/startup_repairs.py), it makes none. They write almost all the time, so each batch here had to wait for them, and
    they can change the streams again before a summary is saved. app._track_summaries makes the rest when they are complete. Commits."""
    from services import startup_repairs
    from services.streams import sql as streams_sql
    todo = _no_summary(db, where)
    if not todo or startup_repairs.active(db):
        return len(todo)
    stop, done = time.monotonic() + PAGE_WAIT_S, 0
    was = db.execute('PRAGMA busy_timeout').fetchone()[0]
    try:
        for ids in batches.of(todo, _BATCH):
            if time.monotonic() >= stop:
                break
            rows = _rows(db, ids, streams_sql())
            db.execute(f'PRAGMA busy_timeout = {max(100, int((stop - time.monotonic()) * 1000))}')
            db.executemany(_INSERT, rows)
            db.commit()
            done += len(ids)
    except sqlite3.OperationalError as e:
        if 'locked' not in str(e):
            raise
        db.rollback()                           # something else writes for a long time, such as an import: the page opens without the rest
    finally:
        db.execute(f'PRAGMA busy_timeout = {was}')
    return len(todo) - done


def _no_power(db):
    """[ids] of the activities not looked at for measured power: those with an average power first, then the newest."""
    return [r[0] for r in db.execute('''SELECT a.id FROM Activity a WHERE a.id IN (SELECT activityId FROM ActivityTrack WHERE power IS NULL)
                                          OR NOT EXISTS (SELECT 1 FROM ActivityTrack t WHERE t.activityId = a.id)
                                        ORDER BY COALESCE(a.averageWatts, 0) > 0 DESC, a.startDateLocal DESC''')]


def power_missing(db):
    return len(_no_power(db))


def fill_power(db, on_batch=None, seconds=None):
    """Look for measured power in the activities not looked at: every one once after the update that brought the column, whose summaries are
    otherwise kept, and later only what arrived without a summary (made here). Returns how many are left: 0 unless `seconds` ran out first (a
    list that can't wait for every one). As in fill, each batch is worked out before anything is written. Commits."""
    from services.streams import sql as streams_sql
    todo = _no_power(db)
    stop = time.monotonic() + seconds if seconds is not None else None
    for i in range(0, len(todo), _BATCH):
        if stop is not None and time.monotonic() >= stop:
            return len(todo) - i
        ids = todo[i:i + _BATCH]
        marks = ','.join('?' * len(ids))
        have = {r[0] for r in db.execute(f'SELECT activityId FROM ActivityTrack WHERE activityId IN ({marks})', ids)}
        new, old = [], []
        for aid, streams, guessed in db.execute(f'SELECT id, {streams_sql()}, {_GUESSED_SQL} FROM Activity WHERE id IN ({marks})', ids).fetchall():
            if aid in have:
                old.append((has_power(_parsed(streams), guessed), aid))
            else:
                new.append(_row(aid, streams, guessed))
        db.executemany(_INSERT, new)
        db.executemany('UPDATE ActivityTrack SET power=? WHERE activityId=? AND power IS NULL', old)
        if on_batch:
            on_batch(i + len(ids), len(todo))
        db.commit()
    return 0


def box_of(points, margin_m=0.0):
    """(minLat, maxLat, minLng, maxLng) around [lat, lng] points, widened by margin_m on every side, or None. None too when any point isn't a
    finite number pair, so a box is never smaller than what the matchers would look at."""
    if not points:
        return None
    lats, lngs = [float(p[0]) for p in points], [float(p[1]) for p in points]
    if not all(map(isfinite, lats)) or not all(map(isfinite, lngs)):
        return None
    d_lat = margin_m / 111_000.0
    d_lng = margin_m / (111_000.0 * max(0.01, cos(radians(max(abs(min(lats)), abs(max(lats))) + d_lat))))
    return min(lats) - d_lat, max(lats) + d_lat, min(lngs) - d_lng, max(lngs) + d_lng


def overlaps(a, b):
    """Do two (minLat, maxLat, minLng, maxLng) boxes overlap? A missing box overlaps nothing."""
    if not a or not b or None in a or None in b:
        return False
    return a[0] <= b[1] and b[0] <= a[1] and a[2] <= b[3] and b[2] <= a[3]
