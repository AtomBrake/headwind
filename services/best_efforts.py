import json
import logging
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
    gps_ok = len(ll) == len(t) and all(isinstance(p, (list, tuple)) and len(p) >= 2 and p[0] is not None and p[1] is not None for p in ll)
    if not d and gps_ok and t:
        d = _dist_from_latlng(ll)
        gps_ok = False                                    # it is the GPS already
    if not d or not t or len(d) != len(t) or len(d) < 2:
        return None, None
    out, last, gps = [0.0] * len(d), 0, 0.0              # last: where the device's distance last changed; gps: the path since
    for i in range(1, len(d)):
        if gps_ok:
            gps += _haversine(ll[i - 1][0], ll[i - 1][1], ll[i][0], ll[i][1])
        if (d[i] is None or d[i] == d[last]) and i < len(d) - 1:
            continue
        step, dt = (d[i] or 0) - (d[last] or 0), t[i] - t[last]
        if gps_ok and step > gps * 1.5 + AHEAD_M:
            step = gps
        if step < 0 or dt <= 0 or step / dt > ceiling:
            step = 0.0
        for k in range(last + 1, i + 1):
            out[k] = out[last] + step * (t[k] - t[last]) / dt if dt > 0 else out[last]
        last, gps = i, 0.0
    return out, t


def fastest(d, t, target):
    """The fewest seconds any continuous stretch of `target` metres took, or None. A two-pointer sliding window over cumulative distance."""
    if d[-1] - d[0] < target:
        return None
    best, lo = None, 0
    for hi in range(1, len(d)):
        while lo + 1 < hi and d[hi] - d[lo + 1] >= target:
            lo += 1
        if d[hi] - d[lo] >= target:
            e = t[hi] - t[lo]
            if e > 0 and (best is None or e < best):
                best = e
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
    for k in (out if d else ()):
        es = SETS[k]
        for dist in es.brackets:
            target_m = es.metres(dist)
            best_secs = fastest(d, t, target_m)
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
    """Every ride in ids worked out again in `sets`, _BATCH at a time: each batch's streams read and its efforts worked out before anything is
    written, then written and committed at once, so the write lock is held for the writes alone (holding it through the work made a page's
    save wait seconds). on_batch(done, total) before each commit. Returns how many efforts there are in miles (km when only those)."""
    total = 0
    if on_batch:
        on_batch(0, len(ids))
        db.commit()
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        found = [(r['id'], r['startDateLocal'], compute_best_efforts(r['streams'], tuple(sets))) for r in
                 db.execute(f"SELECT id, startDateLocal, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall()]
        for aid, day, f in found:
            total += write_best_efforts(db, aid, day, f)
        if on_batch:
            on_batch(i + len(chunk), len(ids))
        db.commit()
    return total


def fill_km(db, on_batch=None):
    """Once (Settings.bestEffortsKmDone), in the background after start-up: every ride's best efforts in kilometres, which rides saved before
    there were any lack (_in_batches). Returns how many rides were read, or None when it has been done. on_batch(done, total) is called before
    each commit (the Tasks page's progress bar)."""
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


def rescan_clean(db, rider_id, flag='bestEffortsCleanDone'):
    """Run once (Settings.bestEffortsCleanDone): every ride's best times worked out again with the impossible stretches left out (effort_series),
    and every run's and swim's left to be worked out again (services/sport_records.ensure, which runs next). Commits. Run once more under
    Settings.bestEffortsSpreadDone, when effort_series came to read the device's distance from one change to the next.
    Returns {'ran', 'scanned', 'changed': [(miles, old secs, new secs)]}: rider_id's records that moved, per bracket (the start-up step gives the
    owner: friends' riders have their own records, not news here)."""
    assert flag in ('bestEffortsCleanDone', 'bestEffortsSpreadDone')
    s = db.execute('SELECT bestEffortsCleanDone, bestEffortsSpreadDone FROM Settings WHERE id=1').fetchone()
    if not s or s[flag]:
        return {'ran': False}
    before = {(r[2], r[0]): r[1] for r in db.execute(
        'SELECT e.distanceMi, MIN(e.elapsedSecs), a.riderId FROM BestEffort e JOIN Ride a ON a.id = e.activityId GROUP BY a.riderId, e.distanceMi')}
    ids = [r[0] for r in db.execute(f"SELECT id FROM Ride WHERE {_streams.has_sql('Ride')}")]
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        for r in db.execute(f"SELECT id, startDateLocal, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            save_best_efforts(db, r['id'], r['startDateLocal'], r['streams'])
        db.commit()
    after = {(r[2], r[0]): r[1] for r in db.execute(
        'SELECT e.distanceMi, MIN(e.elapsedSecs), a.riderId FROM BestEffort e JOIN Ride a ON a.id = e.activityId GROUP BY a.riderId, e.distanceMi')}
    db.execute('DELETE FROM SportEffort')
    db.execute(f'UPDATE Settings SET {flag}=1, bestEffortsSpreadDone=1 WHERE id=1')     # either way, worked out as effort_series reads now
    db.commit()
    changed = sorted(((k[1], before.get(k), after.get(k)) for k in set(before) | set(after)
                      if before.get(k) != after.get(k) and (rider_id is None or k[0] == rider_id)),
                     key=lambda c: c[0])            # by distance alone: a bracket new to a rider has no old time, and None can't be compared
    return {'ran': True, 'scanned': len(ids), 'changed': changed}
