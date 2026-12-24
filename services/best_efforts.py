import json
import logging
from bisect import bisect_left
from math import atan2, cos, radians, sin, sqrt
from services import streams as _streams

log = logging.getLogger(__name__)

BRACKETS_MI = [5, 10, 20, 30, 50, 75, 100]
BRACKETS_M  = [mi * 1609.344 for mi in BRACKETS_MI]
BRACKETS_KM = [5, 10, 20, 40, 50, 100, 160]              # a metric rider's: round kilometres, kept beside the miles (BestEffortKm)


class EffortSet:
    """One set of ride best efforts: the table, its distance column, the brackets in that unit and the metres in one."""
    def __init__(self, table, col, brackets, unit_m):
        self.table, self.col, self.brackets, self.unit_m = table, col, brackets, unit_m

    def metres(self, d):
        return d * self.unit_m


SETS = {'imperial': EffortSet('BestEffort', 'distanceMi', BRACKETS_MI, 1609.344), 'metric': EffortSet('BestEffortKm', 'distanceKm', BRACKETS_KM, 1000.0)}
TABLES = tuple(s.table for s in SETS.values())             # every table an activity's ride best efforts are in: delete from each


def effort_set(system):
    """The set the rider's units pick (services/units.current(), passed in: the file reader imports this module and shouldn't need units)."""
    return SETS.get(system, SETS['imperial'])


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS BestEffortKm (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        activityId   TEXT NOT NULL,
        activityDate TEXT NOT NULL,
        distanceKm   REAL NOT NULL,
        elapsedSecs  INTEGER NOT NULL,
        avgSpeedMps  REAL,
        UNIQUE(activityId, distanceKm)
    )''')


def delete_for(db, where, params=()):
    """Remove the ride best efforts of the activities `where` picks (SQL on activityId) from every set. Does not commit."""
    for table in TABLES:
        db.execute(f'DELETE FROM {table} WHERE {where}', list(params))


def _haversine(lat1, lon1, lat2, lon2):
    R = 6_371_000
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl  = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * R * atan2(sqrt(a), sqrt(1 - a))


def _dist_from_latlng(latlng):
    """Build cumulative distance array (metres) from latlng stream data."""
    out = [0.0]
    for i in range(1, len(latlng)):
        out.append(out[-1] + _haversine(
            latlng[i-1][0], latlng[i-1][1],
            latlng[i][0],   latlng[i][1],
        ))
    return out


# The quickest a best time can go, in m/s, one sample to the next: 30 for a ride (108 km/h), 10 on foot, 2.5 in the water. Anything faster is a
# GPS jump or a speed sensor gone wrong, never a real effort.
CEILING_MPS = {'ride': 30.0, 'run': 10.0, 'swim': 2.5}
AHEAD_M = 20            # the device's distance may run this far ahead of the GPS in one step (and half as much again) before the GPS is believed


SENSOR_FAULT_M = 500   # this much distance a speed sensor made up, over the whole activity, is one gone wrong (services/sensor_distance)


def effort_series(streams, ceiling):
    """(distance, time) for the best-time search, or (None, None): the cumulative distance with the stretches that can't be real taken out.

    The distance is the device's (a wheel sensor, or the watch's own), else measured along the GPS. It's read from one change of the device's
    distance to the next, spread evenly over the time between: many watches write it only every 30 seconds or so, held in between, and a pool
    swim's goes up a length at a time. Read point by point, a walk's 37 m in one second after 29 of nothing was a GPS-checked 1 m (a 5.4 km
    walk counted 4.3 km), and a window could start just before a length was written and end just after another (a 100 m of 73 s that took 82).
    A stretch where the device's distance runs well ahead of the GPS takes the GPS's path instead: an Edge's speed sensor that went wrong logged
    134 km/h for five minutes, adding 10 km and a 5-mile best of 3:35 to a ride the GPS shows was 33 km. Then any stretch faster than `ceiling`
    counts for nothing, so a GPS jump can't make a best time."""
    t = (streams.get('time') or {}).get('data') or []
    d = (streams.get('distance') or {}).get('data') or []
    ll = (streams.get('latlng') or {}).get('data') or []
    if not d and t and _gps_ok(ll, t):
        d, ll = _dist_from_latlng(ll), []                 # it is the GPS already
    if not d or not t or len(d) != len(t) or len(d) < 2:
        return None, None
    ok = None                                             # whether the GPS can be used: looked at when a step first needs it
    out, last, was, t0, base, end = [0.0] * len(d), 0, d[0], t[0], 0.0, len(d) - 1    # last: where the device's distance last changed, was
    for i in range(1, len(d)):
        if (d[i] is None or d[i] == was) and i < end:
            continue
        step, dt = (d[i] or 0) - (was or 0), t[i] - t0
        if step > AHEAD_M:                                # no shorter step can be ahead of the GPS, whose path is never under 0
            if ok is None:
                ok = _gps_ok(ll, t)
            if ok:
                gps = 0.0
                for k in range(last + 1, i + 1):
                    gps += _haversine(ll[k - 1][0], ll[k - 1][1], ll[k][0], ll[k][1])
                if step > gps * 1.5 + AHEAD_M:
                    step = gps
        if step < 0 or dt <= 0 or step / dt > ceiling:
            step = 0.0
        for k in range(last + 1, i + 1):
            out[k] = base + step * (t[k] - t0) / dt if dt > 0 else base
        last, was, t0, base = i, d[i], t[i], out[i]
    return out, t


def _gps_ok(ll, t):
    return len(ll) == len(t) and all(isinstance(p, (list, tuple)) and len(p) >= 2 and p[0] is not None and p[1] is not None for p in ll)


def rising(t):
    """True when each time is later than the one before, which lets fastest() skip what can't win."""
    return all(a < b for a, b in zip(t, t[1:]))


_BLOCK = 32


def _last_start(d, hi, target, lo):
    """The last point the stretch ending at hi can start from and still be `target` long, looking from lo, which is one."""
    end = hi - 1
    while lo < end:
        mid = (lo + end + 1) // 2
        if d[hi] - d[mid] >= target:
            lo = mid
        else:
            end = mid - 1
    return lo


def fastest(d, t, target, skip=None):
    """The fewest seconds any continuous stretch of `target` metres took, or None. A two-pointer sliding window over cumulative distance (never
    falling, as effort_series gives it).

    skip (rising(t), worked out here when not given): a first time comes from every _BLOCK-th point, then a block of points is passed over
    when even the ground covered from `best` seconds before its first point to its last is short of the target: no stretch ending in it can
    be quicker. The same answer as looking at every point, in about a third of the time."""
    if d[-1] - d[0] < target:
        return None
    n, best, lo = len(d), None, 0
    if rising(t) if skip is None else skip:
        for hi in range(_BLOCK, n, _BLOCK):
            if d[hi] - d[lo] >= target:
                lo = _last_start(d, hi, target, lo)
                if best is None or t[hi] - t[lo] < best:
                    best = t[hi] - t[lo]
        lo = 0
        skip = True
    first = 1
    while first < n:
        stop = min(first + _BLOCK, n)
        if skip and best is not None:
            since = bisect_left(t, t[first] - best)
            if d[stop - 1] - d[since] < target:
                first = stop
                continue
            if since > lo and d[first] - d[since] >= target:
                lo = since
        for hi in range(first, stop):
            if d[hi] - d[lo] < target:
                continue
            while lo + 1 < hi and d[hi] - d[lo + 1] >= target:
                lo += 1
            e = t[hi] - t[lo]
            if e > 0 and (best is None or e < best):
                best = e
        first = stop
    return best


def compute_best_efforts(streams_json, sets='imperial'):
    """{system: [{distance, elapsedSecs, avgSpeedMps}]} for each bracket of each set the ride is long enough to contain (effort_series: impossible
    stretches left out); distance is in the set's unit. One set given as a string gives its list alone, with the miles as distanceMi."""
    one = isinstance(sets, str)
    out = {k: [] for k in ([sets] if one else sets)}
    try:
        streams = json.loads(streams_json or '{}')
    except Exception:
        streams = {}
    d, t = effort_series(streams, CEILING_MPS['ride']) if streams else ([], [])
    skip = rising(t) if d else None
    for k in (out if d else ()):
        es = SETS[k]
        for dist in es.brackets:
            target_m = es.metres(dist)
            best_secs = fastest(d, t, target_m, skip)
            if best_secs is None:
                if d[-1] - d[0] < target_m:
                    break
                continue
            out[k].append({'distance': dist, 'elapsedSecs': best_secs, 'avgSpeedMps': target_m / best_secs})
    if one:
        return [dict(e, distanceMi=e['distance']) for e in out[sets]] if sets == 'imperial' else out[sets]
    return out


def save_best_efforts(db, activity_id, activity_date, streams_json, sets=tuple(SETS)):
    """Compute and store one activity's best efforts, in miles and in kilometres (or the `sets` given). Does not commit. Returns how many there
    are in miles (in km when only those were asked for)."""
    return write_best_efforts(db, activity_id, activity_date, compute_best_efforts(streams_json, tuple(sets)))


def write_best_efforts(db, activity_id, activity_date, found):
    """Store what compute_best_efforts found for one activity ({system: [...]}): only writes, so a caller working through many can work them
    all out first and hold the write lock just for this. Does not commit. Returns how many there are in miles (in km when only those)."""
    date_str = str(activity_date or '')[:10]
    for k, efforts in found.items():
        es = SETS[k]
        db.execute(f'DELETE FROM {es.table} WHERE activityId=?', [activity_id])      # a bracket it no longer reaches must not keep an old time
        db.executemany(f'''
            INSERT INTO {es.table} (activityId, activityDate, {es.col}, elapsedSecs, avgSpeedMps)
            VALUES (?,?,?,?,?)
            ON CONFLICT(activityId, {es.col}) DO UPDATE SET
                elapsedSecs=excluded.elapsedSecs,
                avgSpeedMps=excluded.avgSpeedMps,
                activityDate=excluded.activityDate
        ''', [(activity_id, date_str, e['distance'], e['elapsedSecs'], e['avgSpeedMps']) for e in efforts])
    return len(found.get('imperial', found.get('metric', [])))


_BATCH = 50


def _in_batches(db, ids, sets, on_batch=None):
    """Every ride in ids worked out again in `sets`, _BATCH at a time. Each batch's streams are read and worked out before anything is written,
    then written and committed at once, so the write lock is held for the writes alone (holding it through the work made a page's save wait
    seconds). One that was changed meanwhile (cropped, imported again, another sport or day) is worked out again from what's there now, and
    one deleted is left.
    on_batch(done, total) before each commit. Returns how many efforts there are in miles (km when only those)."""
    return redo_batches(db, ids, lambda r: compute_best_efforts(_streams.unpack(r[3]), tuple(sets)),
                         lambda r, found: write_best_efforts(db, r[0], r[1], found), on_batch)


def redo_batches(db, ids, work, write, on_batch=None):
    """_in_batches' loop, and services/best_times_redo's: work(row) for each activity, then write(row, what work gave) for the batch in one
    transaction. A row is (id, startDateLocal, sportType, streams as stored, whether it's a ride). Returns the sum of what write returned."""
    def read(chunk):
        return {r[0]: tuple(r) for r in db.execute(
            f"""SELECT a.id, a.startDateLocal, a.sportType, s.data, EXISTS (SELECT 1 FROM Ride r WHERE r.id = a.id)
                FROM Activity a LEFT JOIN ActivityStream s ON s.activityId = a.id WHERE a.id IN ({','.join('?' * len(chunk))})""", chunk)}
    total = 0
    if on_batch:
        on_batch(0, len(ids))
    db.commit()
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        rows = read(chunk)
        found = {aid: work(r) for aid, r in rows.items()}
        db.execute('BEGIN IMMEDIATE')
        for aid, r in read(chunk).items():
            total += write(r, found[aid] if rows.get(aid) == r else work(r)) or 0
        if on_batch:
            on_batch(i + len(chunk), len(ids))
        db.commit()
    return total


def fill_km(db, on_batch=None):
    """Once (Settings.bestEffortsKmDone), in the background after start-up: every ride's best efforts in kilometres, which rides saved before
    there were any lack (_in_batches). Returns how many rides were read, or None when it has been done. on_batch(done, total) is called before
    each commit (the Status and logs page's progress bar)."""
    s = db.execute('SELECT bestEffortsKmDone FROM Settings WHERE id=1').fetchone()
    if not s or s['bestEffortsKmDone']:
        return None
    ids = [r[0] for r in db.execute(f"SELECT id FROM Ride WHERE {_streams.has_sql('Ride')}")]
    _in_batches(db, ids, ('metric',), on_batch)
    db.execute('UPDATE Settings SET bestEffortsKmDone=1 WHERE id=1')
    db.commit()
    return len(ids)


def scan_all_best_efforts(db, on_batch=None):
    """Every ride's best efforts worked out again (_in_batches; the Data page's button queues it for the worker, routes/data.py). Returns how
    many rides were read."""
    ids = [r[0] for r in db.execute(f"SELECT id FROM Ride WHERE {_streams.has_sql('Ride')}")]
    total = _in_batches(db, ids, tuple(SETS), on_batch)
    log.warning('Best efforts scan — %d efforts across %d activities', total, len(ids))
    return len(ids)
