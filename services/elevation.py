"""Terrain-based elevation checks and rider-approved corrections."""
import json
import logging
import math
import statistics
import time
from bisect import bisect_right
from datetime import datetime, timezone

import requests

from services import streams as _streams

log = logging.getLogger(__name__)

SAMPLE_M = 90
BATCH_SIZE = 100
NOISE_M = 3
MAX_DAILY_REQUESTS = 500
MIN_TERRAIN_COVERAGE = 0.8


class ElevationLookupError(RuntimeError):
    """Terrain data could not be fetched or did not match the requested points."""


class ElevationQuotaExceeded(ElevationLookupError):
    """The conservative per-day request budget has been reached."""


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityElevationCheck (
        activityId TEXT PRIMARY KEY,
        status     TEXT NOT NULL,              -- review | checked | dismissed | applied | error
        result     TEXT,                       -- comparison metrics and reasons, not coordinates
        error      TEXT,
        checkedAt  TEXT DEFAULT (datetime('now'))
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_elevationcheck_status ON ActivityElevationCheck(status)')
    db.execute('''CREATE TABLE IF NOT EXISTS ElevationRequestDay (
        day     TEXT PRIMARY KEY,
        requests INTEGER NOT NULL
    )''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS ActivityElevationCheck_gone AFTER DELETE ON Activity
                  BEGIN DELETE FROM ActivityElevationCheck WHERE activityId=OLD.id; END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS ActivityElevationCheck_renamed AFTER UPDATE OF id ON Activity WHEN NEW.id IS NOT OLD.id
                  BEGIN UPDATE ActivityElevationCheck SET activityId=NEW.id WHERE activityId=OLD.id; END''')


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
            raise ElevationQuotaExceeded('Daily terrain lookup budget reached; try again tomorrow')
        db.commit()
    except Exception:
        if db.in_transaction:
            db.rollback()
        raise


def fetch_elevation_m(waypoints, db=None):
    """Fetch one elevation per {lat, lng}; raises rather than disguising a failed lookup as missing terrain."""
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


def _terrain_report(streams, hider, db=None):
    coords = _coordinates(streams)
    if len(coords) < 2 or any(not isinstance(p, (list, tuple)) or len(p) < 2 for p in coords):
        raise ValueError('This activity has no usable GPS track')
    coords = [(float(p[0]), float(p[1])) for p in coords]
    if any(not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180) for lat, lng in coords):
        raise ValueError('This activity has invalid GPS coordinates')
    distances = _distances(coords, streams)
    samples = _sample_track(coords, distances)
    if len(samples) < 2:
        raise ValueError('This activity’s GPS track is too short to compare')

    visible = [(d, p) for d, p in samples if not hider or not hider.inside(*p)]
    if len(visible) < 2:
        raise ValueError('All terrain sample points fall inside privacy zones')
    dem = fetch_elevation_m([{'lat': p[0], 'lng': p[1]} for _, p in visible], db=db)
    known = [(d, float(z)) for (d, _), z in zip(visible, dem) if isinstance(z, (int, float)) and math.isfinite(z)]
    if len(known) < 2:
        raise ElevationLookupError('Terrain data was available for fewer than two points')
    coverage = len(known) / len(visible)
    if coverage < MIN_TERRAIN_COVERAGE:
        raise ElevationLookupError(f'Terrain data covered only {round(coverage * 100)}% of visible samples; at least 80% is needed')

    ground = [_interpolate(d, known) for d in distances]
    recorded_raw = (streams.get('altitude') or {}).get('data') or []
    recorded = ([float(v) for v in recorded_raw] if len(recorded_raw) == len(coords)
                and all(isinstance(v, (int, float)) and math.isfinite(v) for v in recorded_raw) else None)
    terrain_at_samples = [_interpolate(d, known) for d, _ in samples]
    ground_gain, ground_loss = _gain_loss(terrain_at_samples)
    recorded_gain = recorded_loss = None
    median_offset = None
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
        if recorded_gain is not None and abs(recorded_gain - ground_gain) >= 50 and \
                abs(recorded_gain - ground_gain) / max(recorded_gain, ground_gain, 1) > 0.25:
            reasons.append('large_climb_difference')
        if recorded_loss is not None and abs(recorded_loss - ground_loss) >= 50 and \
                abs(recorded_loss - ground_loss) / max(recorded_loss, ground_loss, 1) > 0.25:
            reasons.append('large_descent_difference')

    result = {
        'recorded_gain_m': recorded_gain,
        'recorded_loss_m': recorded_loss,
        'ground_gain_m': ground_gain,
        'ground_loss_m': ground_loss,
        'median_offset_m': median_offset,
        'sample_count': len(samples),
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
    row = db.execute(f'''SELECT a.id, a.riderId, a.sportType, {_streams.sql('a')}
                         FROM Activity a WHERE a.id=? AND a.riderId=?''', [activity_id, rider_id]).fetchone()
    if not row:
        return None
    if not _eligible_sport(row['sportType']):
        raise ValueError('Terrain checks are not available for water or virtual activities')
    streams = json.loads(row['streams'] or '{}')
    zones = db.execute('SELECT lat, lng, radiusM, bearing, shift FROM PrivacyZone WHERE riderId=?', [rider_id]).fetchall()
    try:
        result, ground = _terrain_report(streams, privacy_zones.Hider(zones), db=db)
    except ElevationQuotaExceeded:
        raise
    except ElevationLookupError as exc:
        db.execute('''INSERT INTO ActivityElevationCheck (activityId, status, result, error, checkedAt)
                      VALUES (?, 'error', NULL, ?, datetime('now'))
                      ON CONFLICT(activityId) DO UPDATE SET status='error', result=NULL, error=excluded.error, checkedAt=excluded.checkedAt''',
                   [activity_id, str(exc)])
        db.commit()
        raise
    streams['altitudeGround'] = {'data': [round(v, 1) for v in ground]}
    _streams.save(db, activity_id, streams)
    status = 'review' if result['reasons'] else 'checked'
    db.execute('''INSERT INTO ActivityElevationCheck (activityId, status, result, error, checkedAt)
                  VALUES (?, ?, ?, NULL, datetime('now'))
                  ON CONFLICT(activityId) DO UPDATE SET status=excluded.status, result=excluded.result, error=NULL, checkedAt=excluded.checkedAt''',
               [activity_id, status, json.dumps(result)])
    db.commit()
    return {'status': status, **result}


def _pending_rows(db, rider_id):
    candidates = db.execute(f'''SELECT a.id, a.sportType, a.startDateLocal, a.name, a.riderId
                                FROM Activity a
                                WHERE a.riderId=? AND {_streams.has_sql('a', 'latlng')}
                                  AND NOT EXISTS (SELECT 1 FROM ActivityElevationCheck c
                                                  WHERE c.activityId=a.id AND c.status!='error')
                                ORDER BY a.startDateLocal DESC''', [rider_id]).fetchall()
    return [r for r in candidates if _eligible_sport(r['sportType'])]


def backfill_state(db, rider_id):
    from services import jobs
    setting = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
    remaining = len(_pending_rows(db, rider_id)) if setting and setting['elevationCheckOptIn'] else 0
    job = jobs.active(db, 'elevation_backfill') or jobs.last(db, 'elevation_backfill')
    progress = (job or {}).get('progress') or {}
    review = db.execute("SELECT COUNT(*) FROM ActivityElevationCheck c JOIN Activity a ON a.id=c.activityId WHERE a.riderId=? AND c.status='review'",
                        [rider_id]).fetchone()[0]
    errors = db.execute("SELECT COUNT(*) FROM ActivityElevationCheck c JOIN Activity a ON a.id=c.activityId WHERE a.riderId=? AND c.status='error'",
                        [rider_id]).fetchone()[0]
    today = datetime.now(timezone.utc).date().isoformat()
    usage = db.execute('SELECT requests FROM ElevationRequestDay WHERE day=?', [today]).fetchone()
    requests_today = usage['requests'] if usage else 0
    return {'remaining': remaining, 'review': review, 'errors': errors, 'done': progress.get('done', 0),
            'requests_today': requests_today, 'quota_reached': requests_today >= MAX_DAILY_REQUESTS,
            'failed': progress.get('failed', 0), 'running': bool(job and job['state'] in ('queued', 'running'))}


def backfill_missing(db, rider_id, pause=0.15, on_each=None):
    """Check all eligible activities that have not completed a check. Coordinates are sent only after Settings opt-in, with privacy zones omitted."""
    done = failed = 0
    for row in _pending_rows(db, rider_id):
        opted_in = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
        if not opted_in or not opted_in['elevationCheckOptIn']:
            break
        try:
            inspect(db, row['id'], rider_id)
            done += 1
        except ElevationQuotaExceeded:
            log.info('Terrain backfill paused after reaching its daily request budget')
            break
        except (ValueError, ElevationLookupError) as exc:
            log.warning('Terrain check failed for activity %s: %s', row['id'], exc)
            if not isinstance(exc, ElevationLookupError):
                db.execute('''INSERT INTO ActivityElevationCheck (activityId, status, error, checkedAt)
                              VALUES (?, 'error', ?, datetime('now'))
                              ON CONFLICT(activityId) DO UPDATE SET status='error', error=excluded.error, checkedAt=excluded.checkedAt''',
                           [row['id'], str(exc)])
                db.commit()
            failed += 1
        if on_each:
            on_each(done, failed)
        if pause:
            time.sleep(pause)
    return done, failed


def pending(db, rider_id):
    rows = db.execute('''SELECT c.activityId, c.status, c.result, c.error, c.checkedAt, a.name, a.sportType, a.startDateLocal,
                                a.totalElevationGain, a.elevationSource
                         FROM ActivityElevationCheck c JOIN Activity a ON a.id=c.activityId
                         WHERE a.riderId=? AND c.status IN ('review', 'error')
                         ORDER BY c.status, a.startDateLocal DESC''', [rider_id]).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item['result'] = json.loads(item['result']) if item['result'] else {}
        out.append(item)
    return out


def for_activity(db, activity_id, rider_id):
    row = db.execute('''SELECT c.status, c.result, c.error, a.elevationSource, a.elevationGainRecorded
                        FROM ActivityElevationCheck c JOIN Activity a ON a.id=c.activityId
                        WHERE c.activityId=? AND a.riderId=?''', [activity_id, rider_id]).fetchone()
    if not row:
        return None
    return {**dict(row), 'result': json.loads(row['result']) if row['result'] else {}}


def dismiss(db, activity_id, rider_id):
    return db.execute("""UPDATE ActivityElevationCheck SET status='dismissed' WHERE activityId=?
                         AND EXISTS (SELECT 1 FROM Activity WHERE id=? AND riderId=?) AND status='review'""",
                      [activity_id, activity_id, rider_id]).rowcount == 1


def apply(db, activity_id, rider_id):
    check = db.execute('''SELECT c.result, c.status, a.totalElevationGain, a.elevationSource
                          FROM ActivityElevationCheck c JOIN Activity a ON a.id=c.activityId
                          WHERE c.activityId=? AND a.riderId=?''', [activity_id, rider_id]).fetchone()
    if not check or check['status'] != 'review':
        return False
    streams = _streams.load(db, activity_id)
    ground = (streams.get('altitudeGround') or {}).get('data') or []
    if not ground or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in ground):
        raise ValueError('The checked terrain profile is missing or invalid')
    result = json.loads(check['result'] or '{}')
    if result.get('ground_gain_m') is None:
        raise ValueError('The checked terrain profile has no climb estimate')
    recorded = (streams.get('altitude') or {}).get('data')
    if check['elevationSource'] != 'ground':
        if recorded is not None:
            streams['altitudeRecorded'] = streams['altitude']
        streams['altitude'] = {**(streams.get('altitude') or {}), 'data': ground}
        _streams.save(db, activity_id, streams)
        db.execute("""UPDATE Activity SET elevationGainRecorded=totalElevationGain, totalElevationGain=?, elevationSource='ground'
                      WHERE id=? AND riderId=?""", [result['ground_gain_m'], activity_id, rider_id])
    db.execute("UPDATE ActivityElevationCheck SET status='applied' WHERE activityId=?", [activity_id])
    from services import duplicates
    duplicates.rebuild_derived(db, activity_id)
    db.commit()
    return True


def revert(db, activity_id, rider_id):
    row = db.execute('''SELECT elevationSource, elevationGainRecorded FROM Activity
                        WHERE id=? AND riderId=?''', [activity_id, rider_id]).fetchone()
    if not row or row['elevationSource'] != 'ground':
        return False
    streams = _streams.load(db, activity_id)
    recorded = streams.pop('altitudeRecorded', None)
    if recorded is None:
        streams.pop('altitude', None)
    else:
        streams['altitude'] = recorded
    _streams.save(db, activity_id, streams)
    db.execute("""UPDATE Activity SET totalElevationGain=elevationGainRecorded, elevationGainRecorded=NULL, elevationSource='recorded'
                  WHERE id=? AND riderId=?""", [activity_id, rider_id])
    db.execute("UPDATE ActivityElevationCheck SET status='review' WHERE activityId=?", [activity_id])
    from services import duplicates
    duplicates.rebuild_derived(db, activity_id)
    db.commit()
    return True


def reset_import_correction(db, activity_id, incoming_streams=None):
    """A rider-approved replacement import makes the file the source again; drop a now-stale terrain profile and review."""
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
    db.execute('DELETE FROM ActivityElevationCheck WHERE activityId=?', [activity_id])
    return incoming_streams
