"""Terrain-based elevation checks and rider-approved corrections.

Only route builder lookups (planner GPX export, Garmin courses) pass no db and so don't count against MAX_DAILY_REQUESTS: that budget is for
the activity checks, which can ask for thousands of points, and a big check must not leave route exports without heights.

A check that finds nothing keeps nothing but its row. A flagged one keeps the terrain profile in streams['altitudeGround'] until it's applied
(then it's streams['altitude'], and the recording is in streams['altitudeRecorded'] for undo) or dismissed. Applied to the stretches only
(elevationSource 'patched'), the altitude is the recording with those stretches replaced, and altitudeGround stays, so undoing it offers both
again. Neither extra stream goes to
friends (EXTRA_STREAMS, routes/friends.py feed).

What each check found is kept as every kind of check's is (services/checks, kind 'climb', services/checks/climb.py): ActivityCheck's row,
open while it waits for an answer (the dashboard's To check, the activity lists' check=climb, the To check card at the top of the activity's
page), fine, kept (the recorded heights), fixed (from the map), skipped or failed; its detail is the comparison's figures and stretches,
never coordinates. An answer that changes the heights goes in the activity's history (ActivityChange), with the climb before and after.
Once its heights change (apply, revert), the activity is looked at again for an uplift day (services/uplift) and against the "looks wrong"
limits (services/sanity), which both read them: checks.changed."""
import json
import logging
import math
import statistics
import time
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone

import requests

from services import streams as _streams

log = logging.getLogger(__name__)

SAMPLE_M = 90
BATCH_SIZE = 100
NOISE_M = 3
MAX_DAILY_REQUESTS = 500
MIN_TERRAIN_COVERAGE = 0.8

# Stretches where the recording leaves the ground (bad_stretches): a barometer's spike, a wrong height at the start while the device settles, a
# jump. Tuned on 1,800 real activities and a 23 km ride whose recording reached 920 m where the ground stayed under 530 m.
LEAVE_M = 40            # recorded minus ground moves this far from its local level...
REJOIN_M = 10           # ...and the stretch runs out to where it's back within this
BASELINE_M = 2000       # the local level: the median offset this far either side (a barometer drifts slowly with the weather)
MERGE_M = 300           # stretches closer together than this are one
EXTRA_M = 50            # the recording climbs or descends at least this much more than the ground over it (as the whole check's 50 m)
DEEP_M = 100            # mid-activity, a recording below the ground counts only this deep: the map is a surface model, which reads the
                        # tops of trees, and averages over 30-90 m, so it misses a narrow wooded valley the road really drops into


class ElevationLookupError(RuntimeError):
    """Terrain data could not be fetched or did not match the requested points."""


class ElevationQuotaExceeded(ElevationLookupError):
    """The conservative per-day request budget has been reached."""


class NotComparable(ValueError):
    """This activity can't be compared with terrain, and asking again won't change that: it's skipped, not retried."""


EXTRA_STREAMS = ('altitudeGround', 'altitudeRecorded')


def without_extra_streams(streams_json):
    """Streams JSON text without EXTRA_STREAMS, for what leaves this server. The text unchanged when it has neither (the usual case)."""
    if not streams_json or not any(f'"{k}"' in streams_json for k in EXTRA_STREAMS):
        return streams_json
    try:
        streams = json.loads(streams_json)
    except (TypeError, ValueError):
        return streams_json
    if not isinstance(streams, dict):
        return streams_json
    for k in EXTRA_STREAMS:
        streams.pop(k, None)
    return json.dumps(streams, separators=(',', ':'))


KIND = 'climb'                          # its rows in ActivityCheck and ActivityChange (services/checks)


def ensure_schema(db):
    """What the checks find (services/checks: ActivityCheck, ActivityChange) and the day's request count. Does not commit."""
    from services import checks
    checks.ensure_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS ElevationRequestDay (
        day     TEXT PRIMARY KEY,
        requests INTEGER NOT NULL
    )''')


def _check(db, activity_id):
    """The climb's ActivityCheck row: {status, detail, error, answer}, or None."""
    from services import checks
    return checks.row(db, activity_id, KIND)


def _reserve_request(db):
    if db is None:
        return
    if db.in_transaction:
        raise RuntimeError('Elevation request budget must be reserved outside a database transaction')
    day = datetime.now(timezone.utc).date().isoformat()
    db.execute('BEGIN IMMEDIATE')
    try:
        changed = db.execute('''INSERT INTO ElevationRequestDay (day, requests) VALUES (?, 1)
                                ON CONFLICT(day) DO UPDATE SET requests=requests+1
                                WHERE requests < ?''', [day, MAX_DAILY_REQUESTS]).rowcount
        if not changed:
            db.rollback()
            raise ElevationQuotaExceeded('Headwind reached its daily limit for terrain requests. Try again tomorrow')
        db.commit()
    except Exception:
        if db.in_transaction:
            db.rollback()
        raise


SOURCES = ('open-meteo', 'glo30')     # Settings.terrainSource: Open-Meteo's GLO-90 over the internet, or GLO-30 squares on this server


def terrain_source(db):
    try:
        row = db.execute('SELECT terrainSource FROM Settings WHERE id=1').fetchone()
    except Exception:                   # before the migration
        return SOURCES[0]
    return row['terrainSource'] if row and row['terrainSource'] in SOURCES else SOURCES[0]


KEEP_ALL, KEEP_NONE, KEEP_RECENT = 1, 0, 2     # Settings.terrainKeep
KEEP_RECENT_DEFAULT = 10                        # Settings.terrainKeepRecent's default
KEEP_RECENT_MAX = 1000


def terrain_keep(db):
    """Whether every square stays once its activities are checked (Settings.terrainKeep 1, the default), rather than being deleted then (0),
    or all but those of the latest activities (2, terrain_keep_recent)."""
    try:
        row = db.execute('SELECT terrainKeep FROM Settings WHERE id=1').fetchone()
    except Exception:                   # before the migration
        return True
    return not row or row['terrainKeep'] not in (KEEP_NONE, KEEP_RECENT)


def terrain_keep_recent(db):
    """With Settings.terrainKeep 2, how many of the athlete's latest activities keep their squares (Settings.terrainKeepRecent); else 0."""
    try:
        row = db.execute('SELECT terrainKeep, terrainKeepRecent FROM Settings WHERE id=1').fetchone()
    except Exception:                   # before the migration
        return 0
    if not row or row['terrainKeep'] != KEEP_RECENT:
        return 0
    return min(max(row['terrainKeepRecent'] or 0, 0), KEEP_RECENT_MAX)


def recent_squares(db, rider_id, count=None):
    """The squares the athlete's `count` latest activities that can be checked pass through (default terrain_keep_recent): kept when the
    others are deleted, so checking a new activity in the same places needs no download. Every one of them counts, checked or not; the sea
    has no square to keep."""
    from services import dem_tiles
    if count is None:
        count = terrain_keep_recent(db)
    if count <= 0:
        return set()
    ids = []
    for r in db.execute('''SELECT a.id, a.sportType FROM Activity a
                           WHERE a.riderId=? AND EXISTS (SELECT 1 FROM ActivityTrack t WHERE t.activityId=a.id AND t.minLat IS NOT NULL)
                           ORDER BY a.startDateLocal DESC''', [rider_id]):
        if _eligible_sport(r['sportType']):
            ids.append(r['id'])
            if len(ids) >= count:
                break
    if not ids:
        return set()
    return set().union(*dem_tiles.squares_by_activity(db, rider_id, ids).values()) - dem_tiles.absent()


def fetch_elevation_m(waypoints, db=None):
    """Fetch one elevation per {lat, lng}; raises rather than disguising a failed lookup as missing terrain.

    With db (the activity checks, which run in the background) and the GLO-30 source, the heights come from squares on this server
    (services/dem_tiles.py), any not here yet downloaded first: only which squares leaves the server, and there's no daily budget. Without
    db (a route export), squares already here answer when they cover every point, else Open-Meteo does, as before."""
    from services import dem_tiles
    points = [(float(p['lat']), float(p['lng'])) for p in waypoints]
    if db is not None and terrain_source(db) == 'glo30':
        try:
            return dem_tiles.heights(points, fetch=True)
        except dem_tiles.TileError as exc:
            raise ElevationLookupError(str(exc)) from exc
    if db is None and points:
        try:
            return dem_tiles.heights(points)
        except dem_tiles.TileError:     # not all here (TilesMissing), or unreadable: ask Open-Meteo
            pass
    result = []
    for start in range(0, len(waypoints), BATCH_SIZE):
        batch = waypoints[start:start + BATCH_SIZE]
        _reserve_request(db)
        try:
            response = requests.get(
                'https://api.open-meteo.com/v1/elevation',
                params={
                    'latitude': ','.join(str(p['lat']) for p in batch),
                    'longitude': ','.join(str(p['lng']) for p in batch),
                },
                timeout=15,
            )
            response.raise_for_status()
            elevations = response.json().get('elevation')
        except (requests.RequestException, ValueError, TypeError) as exc:
            raise ElevationLookupError(f'Open-Meteo elevation lookup failed: {exc}') from exc
        if not isinstance(elevations, list) or len(elevations) != len(batch):
            raise ElevationLookupError('Open-Meteo returned an incomplete elevation profile')
        result.extend(elevations)
    return result


def _metres(a, b):
    lat1, lng1 = map(math.radians, a)
    lat2, lng2 = map(math.radians, b)
    dlat, dlng = lat2 - lat1, lng2 - lng1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 12_742_000 * math.asin(min(1, math.sqrt(h)))


def _coordinates(streams):
    return ((streams.get('latlng') or {}).get('data') or [])


def _distances(coords, streams):
    raw = (streams.get('distance') or {}).get('data') or []
    if len(raw) == len(coords) and all(isinstance(d, (int, float)) and math.isfinite(d) for d in raw):
        origin = raw[0]
        values = [max(0.0, d - origin) for d in raw]
        if all(b >= a for a, b in zip(values, values[1:])) and values[-1] > 0:
            return values
    out = [0.0]
    for a, b in zip(coords, coords[1:]):
        out.append(out[-1] + _metres(a, b))
    return out


def _sample_track(coords, distances, step=SAMPLE_M):
    if len(coords) < 2 or len(coords) != len(distances) or distances[-1] <= 0:
        return []
    total = distances[-1]
    targets = [0.0]
    while targets[-1] + step < total:
        targets.append(targets[-1] + step)
    if targets[-1] != total:
        targets.append(total)
    samples = []
    for d in targets:
        hi = bisect_right(distances, d)
        if hi == 0:
            point = coords[0]
        elif hi == len(coords):
            point = coords[-1]
        else:
            lo = hi - 1
            span = distances[hi] - distances[lo]
            fraction = 0 if span <= 0 else (d - distances[lo]) / span
            lat1, lng1 = coords[lo]
            lat2, lng2 = coords[hi]
            lng_delta = (lng2 - lng1 + 180) % 360 - 180
            point = (lat1 + (lat2 - lat1) * fraction, lng1 + lng_delta * fraction)
        samples.append((d, point))
    return samples


def _median_filter(values):
    return [statistics.median((values[max(0, i - 1)], values[i], values[min(len(values) - 1, i + 1)]))
            for i in range(len(values))]


def _gain_loss(values):
    """Median-smooth and count cumulative rises/falls; small point noise must not erase a gradual real climb."""
    smooth = _median_filter(values)
    gain = loss = 0.0
    direction = 0
    turn = extreme = smooth[0]
    for value in smooth[1:]:
        if direction == 0:
            if value - turn >= NOISE_M:
                direction, extreme = 1, value
            elif turn - value >= NOISE_M:
                direction, extreme = -1, value
        elif direction > 0:
            if value > extreme:
                extreme = value
            elif extreme - value >= NOISE_M:
                gain += extreme - turn
                direction, turn, extreme = -1, extreme, value
        else:
            if value < extreme:
                extreme = value
            elif value - extreme >= NOISE_M:
                loss += turn - extreme
                direction, turn, extreme = 1, extreme, value
    if direction > 0:
        gain += extreme - turn
    elif direction < 0:
        loss += turn - extreme
    return round(gain, 1), round(loss, 1)


def _interpolate(x, points):
    """Linear interpolation from sorted (distance, value) points, including safe endpoint extension."""
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid][0] <= x:
            lo = mid
        else:
            hi = mid
    x0, y0 = points[lo]
    x1, y1 = points[hi]
    return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _baseline(sample_d, offsets, trusted):
    """The median offset within BASELINE_M either side, from the trusted samples (all of them where none nearby are)."""
    out = []
    for d in sample_d:
        lo, hi = bisect_left(sample_d, d - BASELINE_M), bisect_right(sample_d, d + BASELINE_M)
        near = [o for o, t in zip(offsets[lo:hi], trusted[lo:hi]) if t]
        out.append(statistics.median(near or offsets[lo:hi]))
    return out


def bad_stretches(sample_d, recorded, ground):
    """Where the recording leaves the ground: [{'start_m', 'end_m', 'peak_m', 'extra_m'}] on the samples (distance along, recorded and ground
    heights at each). start_m and end_m are the trusted samples either side, where a patch meets the recording; peak_m is how far it strays
    (above the ground when positive), extra_m how much more it climbs or descends there than the ground does.

    The level it strays from is local, so a barometer's slow drift with the weather isn't a stretch: first the whole activity's median offset,
    then the median within BASELINE_M of each sample, from the samples within 2 x REJOIN_M of the first (so a spike doesn't lift its own level)."""
    n = len(sample_d)
    if n < 3 or len(recorded) != n or len(ground) != n:
        return []
    offsets = [r - g for r, g in zip(recorded, ground)]
    middle = statistics.median(offsets)
    level = _baseline(sample_d, offsets, [abs(o - middle) <= 2 * REJOIN_M for o in offsets])
    excess = [o - b for o, b in zip(offsets, level)]
    runs, i = [], 0
    while i < n:
        if abs(excess[i]) < LEAVE_M:
            i += 1
            continue
        a = b = i
        while a > 0 and abs(excess[a - 1]) > REJOIN_M:
            a -= 1
        while b < n - 1 and abs(excess[b + 1]) > REJOIN_M:
            b += 1
        if runs and sample_d[a] - sample_d[runs[-1][1]] <= MERGE_M:
            a = runs.pop()[0]
        runs.append((a, b))
        i = b + 1
    out = []
    for a, b in runs:
        lo, hi = max(0, a - 1), min(n - 1, b + 1)
        peak = max(excess[a:b + 1], key=abs)
        if peak < 0 and lo < a and hi > b and -peak < DEEP_M:
            continue                                    # mid-activity and below the ground, not deep: the map is likelier wrong
        rg, rl = _gain_loss(recorded[lo:hi + 1])
        gg, gl = _gain_loss(ground[lo:hi + 1])
        extra = max(rg - gg, rl - gl)
        if extra >= EXTRA_M:
            out.append({'start_m': round(sample_d[lo], 1), 'end_m': round(sample_d[hi], 1), 'peak_m': round(peak, 1), 'extra_m': round(extra, 1)})
    return out


def patch_stretches(distances, recorded, ground, stretches):
    """The recorded heights with each stretch replaced by the ground's, shifted to meet the recording at both ends (moving evenly from the
    offset at one end to the other's). A stretch from the very start or to the very end has no trusted point there: it takes the other end's."""
    out = list(recorded)
    last = len(distances) - 1
    for s in stretches:
        li = min(last, bisect_left(distances, s['start_m']))
        rj = max(li, bisect_right(distances, s['end_m']) - 1)
        from_start, to_end = s['start_m'] <= distances[0], s['end_m'] >= distances[-1]
        i = 0 if from_start else li + 1
        j = last if to_end else rj - 1
        if j < i:
            continue
        o1 = recorded[li] - ground[li]
        o2 = recorded[rj] - ground[rj]
        if from_start:
            o1 = o2
        if to_end:
            o2 = o1
        span = distances[rj] - distances[li]
        for k in range(i, j + 1):
            w = (distances[k] - distances[li]) / span if span > 0 else 0
            out[k] = round(ground[k] + o1 * (1 - w) + o2 * w, 1)
    return out


def _far(climb, ground):
    """Whether a climb (or descent) is far from the ground's: 50 m and more than a quarter apart."""
    return abs(climb - ground) >= 50 and abs(climb - ground) / max(climb, ground, 1) > 0.25


def _patch_falls_short(result):
    """Whether the climb or descent would still be far from the ground's with only the stretches replaced: the ground's heights are then the
    better answer."""
    return any(result.get(f'patched_{k}_m') is not None and result.get(f'ground_{k}_m') is not None
               and _far(result[f'patched_{k}_m'], result[f'ground_{k}_m']) for k in ('gain', 'loss'))


def _terrain_report(streams, hider, db=None, keep_stretches=None):
    """(result, ground): the check's figures, and the ground's height at every point of the track. keep_stretches: those an earlier check
    fixed, used when this one finds none (inspect, checking a patched activity again)."""
    coords = _coordinates(streams)
    if len(coords) < 2 or any(not isinstance(p, (list, tuple)) or len(p) < 2 for p in coords):
        raise NotComparable('No usable GPS track')
    coords = [(float(p[0]), float(p[1])) for p in coords]
    if any(not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180) for lat, lng in coords):
        raise NotComparable('The GPS track has impossible positions')
    distances = _distances(coords, streams)
    samples = _sample_track(coords, distances)
    if len(samples) < 2:
        raise NotComparable('The GPS track is too short to compare')

    visible = [(d, p) for d, p in samples if not hider or not hider.inside(*p)]
    if len(visible) < 2:
        raise NotComparable(IN_ZONES)
    dem = fetch_elevation_m([{'lat': p[0], 'lng': p[1]} for _, p in visible], db=db)
    known = [(d, float(z)) for (d, _), z in zip(visible, dem) if isinstance(z, (int, float)) and math.isfinite(z)]
    if len(known) < 2:
        raise NotComparable('There is no terrain data for this track')
    coverage = len(known) / len(visible)
    if coverage < MIN_TERRAIN_COVERAGE:
        raise NotComparable(f'The terrain data covers only {round(coverage * 100)}% of the track. The minimum is 80%')

    ground = [_interpolate(d, known) for d in distances]
    recorded_raw = (streams.get('altitude') or {}).get('data') or []
    recorded = ([float(v) for v in recorded_raw] if len(recorded_raw) == len(coords)
                and all(isinstance(v, (int, float)) and math.isfinite(v) for v in recorded_raw) else None)
    terrain_at_samples = [_interpolate(d, known) for d, _ in samples]
    ground_gain, ground_loss = _gain_loss(terrain_at_samples)
    recorded_gain = recorded_loss = patched_gain = patched_loss = None
    median_offset = None
    stretches = []
    reasons = []
    if recorded is None:
        reasons.append('missing_recorded_altitude')
    else:
        recorded_points = list(zip(distances, recorded))
        recorded_at_samples = [_interpolate(d, recorded_points) for d, _ in samples]
        recorded_gain, recorded_loss = _gain_loss(recorded_at_samples)
        median_offset = round(statistics.median(r - g for r, g in zip(recorded_at_samples, terrain_at_samples)), 1)
        spread = max(recorded) - min(recorded)
        if spread <= 2:
            reasons.append('recorded_altitude_flat')
        if all(abs(v) <= 1 for v in recorded):
            reasons.append('recorded_altitude_all_zero')
        if recorded_gain is not None and _far(recorded_gain, ground_gain):
            reasons.append('large_climb_difference')
        if recorded_loss is not None and _far(recorded_loss, ground_loss):
            reasons.append('large_descent_difference')
        if not {'recorded_altitude_flat', 'recorded_altitude_all_zero'} & set(reasons):
            # on the samples with terrain only: a gap (a privacy zone) is interpolated on both sides, so it can't be a stretch
            known_d = {d for d, _ in known}
            on = [k for k, (d, _) in enumerate(samples) if d in known_d]
            stretches = bad_stretches([samples[k][0] for k in on], [recorded_at_samples[k] for k in on], [terrain_at_samples[k] for k in on])
            if stretches:
                reasons.append('recording_left_the_ground')
            else:
                stretches = list(keep_stretches or [])
            if stretches:
                patched = patch_stretches(distances, recorded, ground, stretches)
                patched_points = list(zip(distances, patched))
                patched_gain, patched_loss = _gain_loss([_interpolate(d, patched_points) for d, _ in samples])

    result = {
        'stretches': stretches,                          # where the recording left the ground, to replace only those
        'patched_gain_m': patched_gain,
        'patched_loss_m': patched_loss,
        'recorded_gain_m': recorded_gain,
        'recorded_loss_m': recorded_loss,
        'ground_gain_m': ground_gain,
        'ground_loss_m': ground_loss,
        'median_offset_m': median_offset,
        'sample_count': len(samples),
        'zone_sample_count': len(samples) - len(visible),  # left out for the privacy zones: checked again from the squares (_pending_rows)
        'terrain_sample_count': len(known),
        'terrain_coverage_pct': round(coverage * 100),
        'reasons': list(dict.fromkeys(reasons)),
    }
    return result, ground


def _eligible_sport(sport):
    from services import sports
    return sports.family(sport) not in ('water', 'swim') and not sports.is_virtual(sport)


def inspect(db, activity_id, rider_id):
    """Compare one owned activity with terrain; saves the ground profile separately and does not change recorded values."""
    from services import privacy_zones
    row = db.execute(f'''SELECT a.id, a.riderId, a.sportType, a.elevationSource, {_streams.sql('a')}
                         FROM Activity a WHERE a.id=? AND a.riderId=?''', [activity_id, rider_id]).fetchone()
    if not row:
        return None
    if not _eligible_sport(row['sportType']):
        raise NotComparable('Terrain checks are not available for water or virtual activities')
    streams = json.loads(row['streams'] or '{}')
    if terrain_source(db) == 'glo30':      # looked up on this server, so nothing of the track leaves it: the privacy zones are checked too
        hider = None
    else:
        hider = privacy_zones.Hider(db.execute('SELECT lat, lng, radiusM, bearing, shift FROM PrivacyZone WHERE riderId=?', [rider_id]).fetchall())
    before = _check(db, activity_id)
    answered = before['status'] if before and before['status'] in ANSWERED else None
    source = row['elevationSource'] or 'recorded'
    compared = streams
    if source in FROM_THE_MAP:              # heights an earlier check put in: compare the recording, as that check did
        compared = {k: v for k, v in streams.items() if k != 'altitude'}
        if 'altitudeRecorded' in streams:
            compared['altitude'] = streams['altitudeRecorded']
    kept = before['detail'].get('stretches') if answered == 'fixed' and source == 'patched' else None
    try:
        result, ground = _terrain_report(compared, hider, db=db, keep_stretches=kept)
    except ElevationQuotaExceeded:
        raise
    except (ElevationLookupError, NotComparable) as exc:
        # 'failed' (the lookup failed) is tried again by the next check; 'skipped' (this track can't be compared) isn't
        _record_failure(db, activity_id, 'skipped' if isinstance(exc, NotComparable) else 'failed', str(exc))
        raise
    from services import checks
    from services.checks import climb as kind
    ground = [round(v, 1) for v in ground]
    if answered:                                                        # checked again with the privacy zones: the answer stands
        status = answered
        _keep_answer(db, activity_id, rider_id, answered, source, streams, result, ground)
        checks.save_detail(db, activity_id, KIND, result)
    else:
        status = 'open' if result['reasons'] else 'fine'
        if status == 'open':
            streams['altitudeGround'] = {'data': ground}
            _streams.save(db, activity_id, streams)
        elif streams.pop('altitudeGround', None) is not None:              # from an earlier check that flagged it
            _streams.save(db, activity_id, streams)
        _guess_uplift(db, activity_id)
        checks.save(db, activity_id, KIND, status, result, version=kind.VERSION, sport=row['sportType'])
    db.commit()
    return {'status': status, **result}


ANSWERED = ('kept', 'fixed')                    # a check the athlete has answered: kept as recorded, or fixed from the map
FROM_THE_MAP = ('ground', 'patched')            # Activity.elevationSource once fixed: altitudeRecorded holds the recording


def _keep_answer(db, activity_id, rider_id, status, source, streams, result, ground):
    """A check made again (the stretches in the privacy zones an Open-Meteo check left out, _pending_rows) of an activity the athlete has
    answered: the answer stands, with the new ground. Kept as recorded, nothing changes but the figures. Fixed from the map, the heights
    are the new ground's: all of them ('ground'), or the recording with the stretches the new check finds replaced ('patched'; those
    fixed before if it finds none), and the climb with them, the recording still kept for undo. Does not commit."""
    if status == 'kept':
        if streams.pop('altitudeGround', None) is not None:
            _streams.save(db, activity_id, streams)
            _guess_uplift(db, activity_id)
        return
    if source == 'ground':
        heights, climb = ground, result['ground_gain_m']
    elif source == 'patched':
        recorded = (streams.get('altitudeRecorded') or {}).get('data') or []
        coords = _coordinates(streams)
        if not result['stretches'] or result['patched_gain_m'] is None or len(recorded) != len(ground) or len(coords) != len(ground):
            return                                                      # nothing to patch with: the heights fixed before stay
        distances = _distances([(float(p[0]), float(p[1])) for p in coords], streams)
        heights, climb = patch_stretches(distances, [float(v) for v in recorded], ground, result['stretches']), result['patched_gain_m']
        streams['altitudeGround'] = {'data': ground}                    # kept beside a patch, for undo
    else:
        return                                                          # applied to heights that weren't the recording's: left as they are
    streams['altitude'] = {**(streams.get('altitude') or {}), 'data': heights}
    _streams.save(db, activity_id, streams)
    db.execute('UPDATE Activity SET totalElevationGain=? WHERE id=? AND riderId=?', [climb, activity_id, rider_id])
    # the history's fix from the map ends at the new climb: undoing it still goes back to the recording
    db.execute('''UPDATE ActivityChange SET after=json_set(COALESCE(after, '{}'), '$.totalElevationGain', ?)
                  WHERE id=(SELECT MAX(id) FROM ActivityChange WHERE activityId=? AND kind=? AND undoneAt IS NULL AND after IS NOT NULL)''',
               [climb, activity_id, KIND])
    _heights_changed(db, activity_id)
    from services import duplicates
    duplicates.rebuild_derived(db, activity_id)


def _record_failure(db, activity_id, status, error):
    """A check that failed. One made again of an activity checked before (the stretches in the privacy zones, _pending_rows) leaves the
    earlier check standing, answered or not: failed lookups are tried again by the next check, and a track the squares can't compare
    either is marked so it isn't asked again."""
    from services import checks
    before = _check(db, activity_id)
    if before and before['detail'] and before['status'] in ('open', 'fine') + ANSWERED:
        if status == 'skipped':
            detail = dict(before['detail'], zones_not_checked=error)
            db.execute('UPDATE ActivityCheck SET detail=? WHERE activityId=? AND kind=?', [json.dumps(detail), activity_id, KIND])
        db.commit()
        return
    checks.save(db, activity_id, KIND, status, None, error=error)
    db.commit()


IN_ZONES = 'All of the track is in your privacy zones'      # NotComparable for Open-Meteo; checked again with the squares here
# The sentence before 24 December 2026. It is saved in ActivityCheck.error, and _pending_rows finds those rows by it: keep the two.
IN_ZONES_BEFORE = 'The whole track is inside your privacy zones'

# A check whose result left out points in the privacy zones (Open-Meteo's, which drew the ground straight across them): made again from
# the squares here. Those from before zone_sample_count was kept count the points with no terrain instead, the sea's too, so such a check
# is made again once. One the squares can't compare either is marked zones_not_checked (_record_failure), not to be asked again.
ZONES_LEFT_OUT_SQL = '''(c.detail IS NOT NULL AND json_extract(c.detail, '$.zones_not_checked') IS NULL
                         AND COALESCE(json_extract(c.detail, '$.zone_sample_count'),
                                      json_extract(c.detail, '$.sample_count') - json_extract(c.detail, '$.terrain_sample_count')) > 0)'''


def _pending_rows(db, rider_id, new_days=None):
    """The rider's activities still to be checked, newest first; with new_days, only those that started in the last new_days days. From the
    squares here, that includes those Open-Meteo checked without the points in the privacy zones: skipped as all inside them (IN_ZONES), or
    checked without them (ZONES_LEFT_OUT_SQL), answered or not; inspect keeps the answer."""
    retry_zones = 1 if terrain_source(db) == 'glo30' else 0
    since = f"AND a.startDate >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-{int(new_days)} days')" if new_days else ''
    candidates = db.execute(f'''SELECT a.id, a.sportType, a.startDateLocal, a.name, a.riderId
                                FROM Activity a
                                WHERE a.riderId=? AND (EXISTS (SELECT 1 FROM ActivityTrack t WHERE t.activityId=a.id AND t.minLat IS NOT NULL)
                                       OR (NOT EXISTS (SELECT 1 FROM ActivityTrack t WHERE t.activityId=a.id)
                                           AND {_streams.has_sql('a', 'latlng')}))
                                  AND NOT EXISTS (SELECT 1 FROM ActivityCheck c
                                                  WHERE c.activityId=a.id AND c.kind='climb' AND c.status!='failed'
                                                    AND NOT (? AND ((c.status='skipped' AND c.error IN (?, ?)) OR {ZONES_LEFT_OUT_SQL})))
                                  {since}
                                ORDER BY a.startDateLocal DESC''', [rider_id, retry_zones, IN_ZONES, IN_ZONES_BEFORE]).fetchall()
    return [r for r in candidates if _eligible_sport(r['sportType'])]


def backfill_state(db, rider_id):
    from services import jobs
    setting = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
    remaining = len(_pending_rows(db, rider_id)) if setting and setting['elevationCheckOptIn'] else 0
    job = jobs.active(db, 'elevation_backfill') or jobs.last(db, 'elevation_backfill')
    progress = (job or {}).get('progress') or {}
    by_status = dict(db.execute('''SELECT c.status, COUNT(*) FROM ActivityCheck c JOIN Activity a ON a.id=c.activityId
                                   WHERE a.riderId=? AND c.kind='climb' GROUP BY c.status''', [rider_id]).fetchall())
    review, errors, skipped = by_status.get('open', 0), by_status.get('failed', 0), by_status.get('skipped', 0)
    today = datetime.now(timezone.utc).date().isoformat()
    usage = db.execute('SELECT requests FROM ElevationRequestDay WHERE day=?', [today]).fetchone()
    requests_today = usage['requests'] if usage else 0
    local = terrain_source(db) == 'glo30'                               # no daily budget
    again = db.execute(f'''SELECT COUNT(*) FROM ActivityCheck c JOIN Activity a ON a.id=c.activityId
                           WHERE a.riderId=? AND c.kind='climb' AND c.status!='failed' AND {ZONES_LEFT_OUT_SQL}''', [rider_id]).fetchone()[0] if remaining and local else 0
    return {'remaining': remaining, 'zones_again': again, 'review': review, 'errors': errors, 'skipped': skipped, 'done': progress.get('done', 0),
            'requests_today': requests_today, 'quota_reached': not local and requests_today >= MAX_DAILY_REQUESTS, 'source': terrain_source(db),
            'keep': terrain_keep(db), 'keep_recent': terrain_keep_recent(db), 'stopped': job['error'] if job and job['state'] == 'failed' else None,
            'failed': progress.get('failed', 0), 'running': bool(job and job['state'] in ('queued', 'running'))}


def backfill_missing(db, rider_id, pause=0.15, on_each=None, new_days=None):
    """Check all eligible activities that have not completed a check, once the owner has opted in in Settings; with new_days, only those
    that started in the last new_days days (queue_new). From Open-Meteo, newest first, sending no point inside a privacy zone; from the
    squares on this server, square by square (_backfill_by_square), every point."""
    if terrain_source(db) == 'glo30':
        return _backfill_by_square(db, rider_id, on_each, new_days)
    done = failed = 0
    for row in _pending_rows(db, rider_id, new_days):
        if not _opted_in(db):
            break
        try:
            inspect(db, row['id'], rider_id)
            done += 1
        except ElevationQuotaExceeded:
            log.info('Terrain backfill paused after reaching its daily request budget')
            break
        except (NotComparable, ElevationLookupError) as exc:              # inspect has recorded it
            log.warning('Terrain check failed for activity %s: %s', row['id'], exc)
            failed += 1
        if on_each:
            on_each(done, failed)
        if pause:
            time.sleep(pause)
    return done, failed


NEW_DAYS = 7                            # an activity that started longer ago than this is history: Check on To review does those
JOB = 'elevation_backfill'              # routes/tasks.py; one runs at a time, so two checks never share (or delete) the squares at once


def queue_new(db, act_id):
    """From inside an import's transaction (services/ingest.after_ride_added, so after every sync, upload and import): check this new
    activity once the import has committed it, when the check is on. A job checks every activity of the athlete's from the last NEW_DAYS
    still to be checked, so a sync bringing several queues one, and an import of years of them doesn't check (or download) the lot: that's
    To review's Check. Nothing is queued while a check of the athlete's is waiting to start, as that one finds it; one already
    running may not, so another is queued behind it. Never raises; does not commit."""
    from services import jobs
    try:
        if not _opted_in(db):
            return
        row = db.execute(f'''SELECT riderId, sportType FROM Activity
                             WHERE id=? AND startDate >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-{NEW_DAYS} days')''', [act_id]).fetchone()
        if not row or row['riderId'] is None or not _eligible_sport(row['sportType']):
            return
        for job in db.execute("SELECT args FROM Job WHERE kind=? AND state='queued'", [JOB]):
            if json.loads(job['args'] or '{}').get('riderId') == row['riderId']:
                return
        jobs.enqueue(db, JOB, {'riderId': row['riderId'], 'newDays': NEW_DAYS}, once=False)
        log.info('Activity %s queued for a climb check', act_id)
    except Exception:
        log.warning('Queueing a new activity for a climb check failed', exc_info=True)


def _opted_in(db):
    row = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
    return bool(row and row['elevationCheckOptIn'])


DOWNLOADS_EACH = 3                      # times one run may download the same square (deleted for room, then needed again) before giving up on it
TOO_MANY_SQUARES = 'The disk does not have enough free space for all the terrain squares of this activity'


def _backfill_by_square(db, rider_id, on_each=None, new_days=None):
    """The check from squares on this server (services/dem_tiles.py), square by square: each round checks every waiting activity whose
    squares are all here, newest first, then downloads the square that lets the most more be checked (the busiest; an activity crossing
    into a second square counts once both are here). Not keeping the squares (Settings.terrainKeep off), each is deleted as soon as no
    waiting activity needs it, and all are gone when the run ends, however it ends; keeping those of the latest activities (terrainKeep 2,
    recent_squares), those stay, unless room was needed for another.

    A download never fills the disk (dem_tiles.check_room). Short of room and not keeping, squares not needed alongside the next one are
    deleted, then all of them, an activity that needs one of those beside it being recorded as an error (more squares than fit at once);
    DOWNLOADS_EACH bounds how often one run downloads a square again. When even that leaves no room, or the squares are being kept, the run stops with dem_tiles.NoRoom (the job's error), as every square
    after would fail the same way; the activities still waiting stay waiting."""
    from collections import Counter
    from services import dem_tiles, tracks
    tracks.fill(db)                                                     # the summaries squares_by_activity reads
    keep = terrain_keep(db)
    recent = set() if keep else recent_squares(db, rider_id)           # a cache: made room in like the rest when the disk is short
    rows = _pending_rows(db, rider_id, new_days)
    order = {r['id']: i for i, r in enumerate(rows)}                    # newest first
    needs = dem_tiles.squares_by_activity(db, rider_id, list(order))
    sea = dem_tiles.absent()
    left = {aid: set(needs.get(aid, ())) - sea for aid in order}         # no summary: none known, so checked first, downloading its own
    downloads = Counter()
    done = failed = 0

    def wanted():
        return _opted_in(db) and terrain_source(db) == 'glo30'

    def give_up(aids, error):
        nonlocal failed
        for aid in aids:
            _record_failure(db, aid, 'failed', error)
            left.pop(aid, None)
            failed += 1
        if on_each and aids:
            on_each(done, failed)

    def still_needed():
        return set().union(*left.values()) if left else set()

    def fetch(key, waiting):
        """Download key. Short of room and not keeping: delete the squares not needed alongside it; then, if it still doesn't fit, give up
        on the activities that need it beside a square here (they can't be checked with this much room) and delete the rest. None when
        no activity is left needing it."""
        try:
            return dem_tiles.download(key)
        except dem_tiles.NoRoom:
            if keep:
                raise
        partners = set().union(*(left[a] for a in waiting)) - {key}
        dem_tiles.remove(dem_tiles.on_disk() - partners)
        try:
            return dem_tiles.download(key)
        except dem_tiles.NoRoom:
            pass
        here = dem_tiles.on_disk()
        give_up([a for a in waiting if (left[a] - {key}) & here], TOO_MANY_SQUARES)
        dem_tiles.remove(here)
        if key not in still_needed():
            return None
        return dem_tiles.download(key)                                  # still no room: the disk is too full for even one square

    try:
        while left and wanted():
            here = dem_tiles.on_disk()
            for aid in sorted((a for a, ks in left.items() if ks <= here), key=order.get):
                if not wanted():
                    return done, failed
                try:
                    inspect(db, aid, rider_id)
                    done += 1
                except (NotComparable, ElevationLookupError) as exc:      # inspect has recorded it
                    log.warning('Terrain check failed for activity %s: %s', aid, exc)
                    failed += 1
                del left[aid]
                if on_each:
                    on_each(done, failed)
            if not keep:
                dem_tiles.remove(dem_tiles.on_disk() - still_needed() - recent)
            if not left:
                break
            here = dem_tiles.on_disk()
            touches = Counter(k for ks in left.values() for k in ks - here)
            completes = Counter(next(iter(ks - here)) for ks in left.values() if len(ks - here) == 1)
            key = max(touches, key=lambda k: (completes[k], touches[k], k))
            waiting = [a for a, ks in left.items() if key in ks]
            if downloads[key] >= DOWNLOADS_EACH:
                give_up(waiting, TOO_MANY_SQUARES)
                continue
            try:
                got = fetch(key, waiting)
            except dem_tiles.NoRoom:
                raise
            except dem_tiles.TileError as exc:
                give_up([a for a in waiting if a in left], str(exc))
                continue
            if got is None:
                continue
            downloads[key] += 1
            if got == 'sea':
                for ks in left.values():
                    ks.discard(key)
    finally:
        if not keep:
            dem_tiles.remove(dem_tiles.on_disk() - recent)
    return done, failed


def _guess_uplift(db, activity_id):
    """Saving an activity's streams marks its unanswered uplift check stale (services/checks triggers): work it out again from the streams as
    they are now, so it stays in To check (or comes off it) without waiting for the next pass. Does not commit."""
    from services.checks import uplift
    uplift.note(db, activity_id)


def _heights_changed(db, activity_id):
    """The heights in use are new (apply, revert), and with them the climb (Activity.totalElevationGain, written as the recorded one): every
    check that reads them looks again (services/checks.changed): an uplift day keeps the lifts the athlete ticked, and its figures are worked
    out again from the new heights (uplift.refresh); one not yet answered is guessed again, so a barometer's spike that climbed like a lift no
    longer offers it, and a real lift the spike hid does; and the "looks wrong" limits. Does not commit."""
    from services import checks
    checks.changed(db, activity_id, {'heights'})


def pending(db, rider_id):
    """The rider's climbs waiting for an answer, then those whose check failed (to be tried again), each newest first: To review's list.
    `result` is the check's detail."""
    rows = db.execute('''SELECT c.activityId, c.status, c.detail AS result, c.error, c.checkedAt, a.name, a.sportType, a.startDateLocal,
                                a.totalElevationGain, a.elevationSource
                         FROM ActivityCheck c JOIN Activity a ON a.id=c.activityId
                         WHERE a.riderId=? AND c.kind='climb' AND c.status IN ('open', 'failed')
                         ORDER BY c.status = 'failed', a.startDateLocal DESC''', [rider_id]).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item['result'] = json.loads(item['result']) if item['result'] else {}
        out.append(item)
    return out


def for_activity(db, activity_id, rider_id):
    row = db.execute('''SELECT c.status, c.detail AS result, c.error, a.elevationSource, a.elevationGainRecorded
                        FROM ActivityCheck c JOIN Activity a ON a.id=c.activityId
                        WHERE c.activityId=? AND c.kind='climb' AND a.riderId=?''', [activity_id, rider_id]).fetchone()
    if not row:
        return None
    return {**dict(row), 'result': json.loads(row['result']) if row['result'] else {}}


REASON_TEXT = {                                # why a climb was flagged, as the To check card and the phone apps say it (finding)
    'missing_recorded_altitude': 'it recorded no heights',
    'recorded_altitude_flat': 'its heights almost do not change',
    'recorded_altitude_all_zero': 'its heights are all zero',
    'large_climb_difference': 'its climb is very different from the climb of the ground',
    'large_descent_difference': 'its descent is very different from the descent of the ground',
    'recording_left_the_ground': 'the recording leaves the ground',
}


def _one_or_all(count):
    return 'that stretch' if count == 1 else 'those stretches'


def finding(db, activity_id, rider_id):
    """The climb check as one of an activity's findings, for the phone API (routes/api_v1 _findings): {kind: 'climb', waiting, can_revert,
    title, text, answers: [{id, label, confirm}], climb: {recorded_m, map_m, patched_m, source, stretches}}, the same words and choices as
    the activity page's card. None when there's nothing to show or answer: never checked, checked and fine, kept as recorded, or not the
    rider's. An answer's id is the path's last part (POST /api/v1/activities/<id>/findings/climb/<answer>): 'stretches', 'ground' and 'keep'
    while it waits (ANSWERS, as To review's), the one suggested first ('ground' before 'stretches' when fixing only those would leave the
    climb far from the ground's: _patch_falls_short), 'revert' once fixed. recorded_m is the recording's climb: as the check measured it while
    it waits, as it was saved once fixed (elevationGainRecorded). stretches are where the recording left the ground, by distance."""
    check = for_activity(db, activity_id, rider_id)
    if not check or check['status'] not in ('open', 'fixed'):
        return None
    result, source = check['result'], check['elevationSource'] or 'recorded'
    waiting, can_revert = check['status'] == 'open', source in ('ground', 'patched')
    stretches = [{k: s.get(k) for k in ('start_m', 'end_m', 'peak_m', 'extra_m')} for s in result.get('stretches') or []]
    if waiting:
        reasons = [REASON_TEXT.get(r, r) for r in result.get('reasons') or []]
        title = 'This climb looks wrong'
        text = (f"Headwind asks because {' and '.join(reasons)}. " if reasons else '') + 'Nothing changes until you answer.'
        answers = []
        if stretches and result.get('patched_gain_m') is not None:
            answers.append({'id': 'stretches', 'label': f'Fix {_one_or_all(len(stretches))}',
                            'confirm': ("Use the ground's heights where the recording left it? Headwind keeps the recorded heights, and you can "
                                        'use them again later.')})
        answers += [{'id': 'ground', 'label': "Use the ground's heights",
                     'confirm': ("Use the ground's heights for this activity? Headwind keeps the recorded heights, and you can use them again "
                                 'later.')},
                    {'id': 'keep', 'label': 'Keep what was recorded', 'confirm': None}]
        if answers[0]['id'] == 'stretches' and _patch_falls_short(result):
            answers[0], answers[1] = answers[1], answers[0]         # the first is the one suggested
        recorded = result.get('recorded_gain_m')
    elif can_revert:
        title = f"Heights {'partly ' if source == 'patched' else ''}from the map"
        text = ('Where the recording left the ground, the heights are those of the ground, from the map. In all other places, they are the '
                'recorded heights.' if source == 'patched' else
                'The heights and climb of this activity are those of the ground, from the map, and not the recorded heights.')
        answers = [{'id': 'revert', 'label': 'Use the recorded heights', 'confirm': None}]
        recorded = check['elevationGainRecorded']
    else:
        return None                                    # applied to heights that weren't the recording's: nothing to undo
    return {'kind': 'climb', 'waiting': waiting, 'can_revert': can_revert, 'title': title, 'text': text, 'answers': answers,
            'climb': {'recorded_m': recorded, 'map_m': result.get('ground_gain_m'), 'patched_m': result.get('patched_gain_m'),
                      'source': source, 'stretches': stretches}}


def dismiss(db, activity_id, rider_id):
    """Keep the recorded elevation: the check is answered (kept), its terrain profile dropped, and the answer goes in the activity's history.
    Commits."""
    from services import checks
    from services.checks import climb as kind
    if not db.execute('SELECT 1 FROM Activity WHERE id=? AND riderId=?', [activity_id, rider_id]).fetchone() or \
            not checks.set_status(db, activity_id, KIND, checks.KEPT, 'keep', only_from=(checks.OPEN,)):
        return False
    checks.record(db, activity_id, KIND, kind.WHAT['keep'], 'keep')
    streams = _streams.load(db, activity_id)
    if streams.pop('altitudeGround', None) is not None:
        _streams.save(db, activity_id, streams)
        _guess_uplift(db, activity_id)
    db.commit()
    return True


def apply(db, activity_id, rider_id, stretches_only=False):
    """Use the ground's heights: all of them ('ground'), or with stretches_only only where the recording left the ground ('patched', the rest
    as recorded). What was recorded is kept in altitudeRecorded, and its climb in elevationGainRecorded, for revert. Commits."""
    from services import checks
    from services.checks import climb as kind
    check = db.execute('''SELECT c.detail AS result, c.status, a.totalElevationGain, a.elevationSource
                          FROM ActivityCheck c JOIN Activity a ON a.id=c.activityId
                          WHERE c.activityId=? AND c.kind='climb' AND a.riderId=?''', [activity_id, rider_id]).fetchone()
    if not check or check['status'] != 'open':
        return False
    streams = _streams.load(db, activity_id)
    ground = (streams.get('altitudeGround') or {}).get('data') or []
    if not ground or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in ground):
        raise ValueError('The terrain profile from the check is missing or not valid')
    result = json.loads(check['result'] or '{}')
    if result.get('ground_gain_m') is None:
        raise ValueError('The terrain profile from the check has no climb estimate')
    recorded = (streams.get('altitude') or {}).get('data')
    if stretches_only:
        if not result.get('stretches') or result.get('patched_gain_m') is None:
            raise ValueError('This check found no parts to replace')
        coords = _coordinates(streams)
        if not recorded or len(recorded) != len(ground) or len(coords) != len(ground):
            raise ValueError('The recorded heights do not agree with the track from the check now')
        distances = _distances([(float(p[0]), float(p[1])) for p in coords], streams)
        heights, climb, source = patch_stretches(distances, [float(v) for v in recorded], ground, result['stretches']), \
            result['patched_gain_m'], 'patched'
    else:
        heights, climb, source = ground, result['ground_gain_m'], 'ground'
    if check['elevationSource'] == 'recorded':
        if recorded is not None:
            streams['altitudeRecorded'] = streams['altitude']
        streams['altitude'] = {**(streams.get('altitude') or {}), 'data': heights}
        if source == 'ground':
            streams.pop('altitudeGround', None)                          # it's the altitude now; revert puts it back
        _streams.save(db, activity_id, streams)                          # a patch keeps it: undone, both choices stand again
        from services import uplift
        was = uplift.recorded(db.execute('SELECT * FROM Activity WHERE id=?', [activity_id]).fetchone())['totalElevationGain']
        db.execute("""UPDATE Activity SET elevationGainRecorded=?, totalElevationGain=?, elevationSource=?
                      WHERE id=? AND riderId=?""", [was, climb, source, activity_id, rider_id])     # an uplift day's as recorded, lifts and all
        answer_id = 'ground' if source == 'ground' else 'stretches'
        checks.record(db, activity_id, KIND, kind.WHAT[answer_id], answer_id, before={'totalElevationGain': was},
                      after={'totalElevationGain': climb}, stream_key='altitudeRecorded')
        _heights_changed(db, activity_id)
    checks.set_status(db, activity_id, KIND, checks.FIXED, 'stretches' if stretches_only else 'ground')
    from services import duplicates
    duplicates.rebuild_derived(db, activity_id)
    db.commit()
    return True


ANSWERS = ('stretches', 'ground', 'keep')


def answer_many(db, activity_ids, rider_id, how, on_each=None):
    """To review's answer for several flagged climbs at once. how: 'stretches' (fix only where the recording left the ground),
    'ground' (the ground's heights throughout) or 'keep' (what was recorded). Each is done and committed on its own, as apply and dismiss
    do one. Returns {'done', 'no_stretches' (for 'stretches': nothing found to fix, left as it is), 'not_waiting' (answered already, or not
    this athlete's), 'failed' (a profile that no longer fits the track)}."""
    from services.checks import each
    if how not in ANSWERS:
        raise ValueError(f'unknown answer {how!r}')
    counts = {'done': 0, 'no_stretches': 0, 'not_waiting': 0, 'failed': 0}
    for activity_id in each(activity_ids, on_each):                     # each once, in the order given
        if how == 'stretches':
            row = db.execute('''SELECT c.detail AS result FROM ActivityCheck c JOIN Activity a ON a.id=c.activityId
                                WHERE c.activityId=? AND c.kind='climb' AND a.riderId=? AND c.status='open' ''', [activity_id, rider_id]).fetchone()
            if row and not json.loads(row['result'] or '{}').get('stretches'):
                counts['no_stretches'] += 1
                continue
        try:
            ok = dismiss(db, activity_id, rider_id) if how == 'keep' else \
                apply(db, activity_id, rider_id, stretches_only=how == 'stretches')
        except ValueError:
            log.warning('Map climb for %s not applied', activity_id, exc_info=True)
            db.rollback()
            counts['failed'] += 1
            continue
        counts['done' if ok else 'not_waiting'] += 1
    return counts


def revert(db, activity_id, rider_id):
    """Back to the recorded heights and climb; the suggestion stands again (open), to apply either way or keep, and the fix is marked undone in
    the activity's history. Commits."""
    from services import checks
    row = db.execute('''SELECT elevationSource, elevationGainRecorded FROM Activity
                        WHERE id=? AND riderId=?''', [activity_id, rider_id]).fetchone()
    if not row or row['elevationSource'] not in ('ground', 'patched'):
        return False
    streams = _streams.load(db, activity_id)
    recorded = streams.pop('altitudeRecorded', None)
    in_use = streams.pop('altitude', None)
    if row['elevationSource'] == 'ground' and in_use and (in_use.get('data') if isinstance(in_use, dict) else None):
        streams['altitudeGround'] = {'data': in_use['data']}             # a patch left altitudeGround where it was
    if recorded is not None:
        streams['altitude'] = recorded
    _streams.save(db, activity_id, streams)
    db.execute("""UPDATE Activity SET totalElevationGain=elevationGainRecorded, elevationGainRecorded=NULL, elevationSource='recorded'
                  WHERE id=? AND riderId=?""", [activity_id, rider_id])
    checks.mark_undone(db, activity_id, KIND)
    _heights_changed(db, activity_id)
    checks.set_status(db, activity_id, KIND, checks.OPEN)
    from services import duplicates
    duplicates.rebuild_derived(db, activity_id)
    db.commit()
    return True


def reset_import_correction(db, activity_id, incoming_streams=None):
    """A rider-approved replacement import makes the file the source again; drop a now-stale terrain profile and check (the history stays: a
    fix from the map there can't be undone any more, as the heights aren't the map's)."""
    if incoming_streams is not None:
        replacement = json.loads(incoming_streams) if isinstance(incoming_streams, str) else dict(incoming_streams)
        replacement.pop('altitudeGround', None)
        replacement.pop('altitudeRecorded', None)
        incoming_streams = json.dumps(replacement)
    else:
        streams = _streams.load(db, activity_id)
        recorded = streams.pop('altitudeRecorded', None)
        if recorded is None:
            streams.pop('altitude', None)
        else:
            streams['altitude'] = recorded
        streams.pop('altitudeGround', None)
        _streams.save(db, activity_id, streams)
    db.execute("UPDATE Activity SET elevationSource='recorded', elevationGainRecorded=NULL WHERE id=?", [activity_id])
    db.execute("DELETE FROM ActivityCheck WHERE activityId=? AND kind='climb'", [activity_id])
    return incoming_streams
