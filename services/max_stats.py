"""Backfill true max speed / heart rate / power on already-imported rides.

Before this fix, file imports stored the AVERAGE speed as the max speed and never stored max heart rate. This recomputes them
from each ride's own streams, touching only rows that carry that signature (max missing, zero, or equal to the average), so
anything a device or Garmin sync recorded properly is left alone."""
import json
import logging
import sqlite3

from services.parser import _MAX_PLAUSIBLE, _windowed_max_speed, extremes_from_streams
from services import streams as _streams

log = logging.getLogger(__name__)


def _blank(v):
    return v is None or v == 0


def backfill(db, apply=False, rewind_wind=False):
    """Returns counts. With apply=False nothing is written. Caller commits."""
    counts = {'rides': 0, 'maxSpeed': 0, 'maxHeartrate': 0, 'maxWatts': 0, 'windRel': 0}
    rows = db.execute(f"SELECT id, {_streams.sql('Ride')}, averageSpeed, maxSpeed, maxHeartrate, maxWatts, weatherWindDir, weatherWindKph, weatherWindRel "
                      f"FROM Ride WHERE {_streams.has_sql('Ride')}").fetchall()
    for r in rows:
        counts['rides'] += 1
        try:
            ex = extremes_from_streams(json.loads(r['streams']))
        except (ValueError, TypeError):
            continue
        sets = {}
        avg = r['averageSpeed']
        speed_suspect = _blank(r['maxSpeed']) or (avg is not None and abs(r['maxSpeed'] - avg) < 0.001)
        if 'maxSpeed' in ex and speed_suspect and ex['maxSpeed'] >= (avg or 0) and abs(ex['maxSpeed'] - (r['maxSpeed'] or 0)) > 0.001:
            sets['maxSpeed'] = ex['maxSpeed']
        if 'maxHeartrate' in ex and _blank(r['maxHeartrate']):
            sets['maxHeartrate'] = ex['maxHeartrate']
        if 'maxWatts' in ex and _blank(r['maxWatts']):
            sets['maxWatts'] = ex['maxWatts']
        if rewind_wind and r['weatherWindDir'] is not None and r['weatherWindKph'] is not None:
            from services.weather import _wind_exposure, _wind_relative
            rel = _wind_relative(_wind_exposure(r['streams'], r['weatherWindDir']), r['weatherWindKph'])
            if rel and rel != r['weatherWindRel']:
                sets['weatherWindRel'] = rel
        for k, v in sets.items():
            counts['windRel' if k == 'weatherWindRel' else k] += 1
        if sets and apply:
            cols = ', '.join(f'{k}=?' for k in sets)
            db.execute(f'UPDATE Activity SET {cols} WHERE id=?', [*sets.values(), r['id']])
    return counts


def fix_spiky_max_speed(db):
    """Rides whose top speed is one GPS spike (the Garmin sync used to take the raw max of the speed stream: 86-137 mph mountain-bike rides): recompute it from
    the ride's own streams, ignoring impossible values, and re-run the sanity check so a ride flagged only for that drops off the list. Cheap enough for
    every start-up: it only reads rides over the plausible limit, and writes nothing when there are none. Each is in its history, the spike in
    `before` (services/checks/top_speed.py); one whose top speed the athlete keeps as recorded is left alone. Returns the number fixed. Does
    not commit."""
    from services.parser import _MAX_PLAUSIBLE
    from services import sanity
    from services.checks import auto
    fixed = 0
    try:
        rows = db.execute(f'SELECT id, maxSpeed, {_streams.sql("Ride")} FROM Ride WHERE maxSpeed > ? AND {auto.kept_sql("top_speed")}',
                          [_MAX_PLAUSIBLE['speed']]).fetchall()
    except sqlite3.OperationalError:                    # a bare database with no ActivityCheck table yet
        rows = db.execute(f'SELECT id, maxSpeed, {_streams.sql("Ride")} FROM Ride WHERE maxSpeed > ?', [_MAX_PLAUSIBLE['speed']]).fetchall()
    for r in rows:
        try:
            ex = extremes_from_streams(json.loads(r['streams'] or '{}'))
        except (ValueError, TypeError):
            continue
        if 'maxSpeed' not in ex:                    # no usable speed or GPS data: leave it (still flagged, the rider decides)
            continue
        db.execute('UPDATE Activity SET maxSpeed=? WHERE id=?', [ex['maxSpeed'], r['id']])
        auto.note(db, r['id'], 'top_speed', {'maxSpeed': r['maxSpeed']}, {'maxSpeed': ex['maxSpeed']})
        sanity.flag(db, r['id'])
        fixed += 1
    if fixed:
        log.warning('Top speed recomputed for %d ride(s) whose stored top speed was a GPS spike', fixed)
    return fixed


def fix_sensor_top_speed(db):
    """Run once (Settings.sensorTopSpeedDone): every activity whose speed sensor made distance up (parser.sensor_fault) gets a top speed no
    faster than its GPS shows, which is what imports now do, each in its history with the top speed it had (services/checks/top_speed.py).
    Commits. Returns [(id, name, old, new)] in m/s."""
    from services.checks import auto
    from services.sensor_distance import made_up_in
    s = db.execute('SELECT sensorTopSpeedDone FROM Settings WHERE id=1').fetchone()
    if not s or s['sensorTopSpeedDone']:
        return None
    fixed = []
    kept = auto.kept_ids(db, 'top_speed')
    ids = [r[0] for r in db.execute(f"SELECT id FROM Activity WHERE {_streams.has_sql()}")
           if r[0] not in kept]
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        for r in db.execute(f"SELECT id, name, sportType, maxSpeed, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            try:
                cut, streams = made_up_in(r['streams'] or '{}', r['sportType'])
            except (TypeError, ValueError):
                continue
            if not cut:                                                         # parser.sensor_fault
                continue
            new = extremes_from_streams(streams, r['sportType']).get('maxSpeed')
            if new and new < (r['maxSpeed'] or 0) - 0.01:                       # only ever lower: a noisy GPS can overstate
                db.execute('UPDATE Activity SET maxSpeed=? WHERE id=?', [new, r['id']])
                auto.note(db, r['id'], 'top_speed', {'maxSpeed': r['maxSpeed']}, {'maxSpeed': new})
                fixed.append((r['id'], r['name'], r['maxSpeed'], new))
    db.execute('UPDATE Settings SET sensorTopSpeedDone=1 WHERE id=1')
    db.commit()
    return fixed


def fix_sensor_distance(db, faults=None):
    """Run once (Settings.sensorDistanceDone): every activity whose speed sensor made up distance (services/sensor_distance) gets the distance
    its track shows, which is what imports now do: its device's total less what was made up, when the distance saved still has that in it
    (kept_by; Strava's, cropped or put right there, is left). Average speed follows; the "looks wrong" check runs again. Each is in its
    history with the distance it had (services/checks/distance.py). faults: the ids of those with a fault, when every activity has just been
    looked at (checks/auto.faults_found); without it, each is read here. Commits. Returns [(id, name, old metres, new metres)], or None when it
    has run before."""
    from services import sanity
    from services.checks import auto
    from services.sensor_distance import kept_by, made_up_in
    s = db.execute('SELECT sensorDistanceDone FROM Settings WHERE id=1').fetchone()
    if not s or s['sensorDistanceDone']:
        return None
    fixed = []
    kept = auto.kept_ids(db, 'distance')
    ids = [r[0] for r in db.execute(f"SELECT id FROM Activity WHERE {_streams.has_sql()}")
           if r[0] not in kept and (faults is None or r[0] in faults)]
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        for r in db.execute(f"SELECT id, name, sportType, distance, movingTime, {_streams.sql()} FROM Activity "
                            f"WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            try:
                cut, streams = made_up_in(r['streams'] or '{}', r['sportType'])
            except (TypeError, ValueError):
                continue
            if not cut or not r['distance']:
                continue
            d = (streams.get('distance') or {}).get('data') or []
            device = next((v for v in reversed(d) if v is not None), 0)
            new = round(device - cut, 1)
            if new <= 0 or not kept_by(r['distance'], new, cut):
                continue
            avg = round(new / r['movingTime'], 4) if r['movingTime'] else None
            db.execute("UPDATE Activity SET distance=?, averageSpeed=COALESCE(?, averageSpeed), updatedAt=datetime('now') WHERE id=?",
                       [new, avg, r['id']])
            auto.note(db, r['id'], 'distance', {'distance': r['distance']}, {'distance': new}, stream_key='distance')
            sanity.flag(db, r['id'])
            fixed.append((r['id'], r['name'], r['distance'], new))
    db.execute('UPDATE Settings SET sensorDistanceDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning('Distance taken from the GPS for %d activit%s whose speed sensor made some up', len(fixed), 'y' if len(fixed) == 1 else 'ies')
    return fixed


_SAME_MPS = 0.001            # a top speed no more than this above the average is the average


def _is_average(top, avg):
    """True for a top speed that can't be one: none, or no higher than the average speed."""
    return not top or top <= 0 or top <= (avg or 0) + _SAME_MPS


def _top_from_streams(streams, sport, avg):
    """The top speed the streams show, as an import reads it, but no faster than the sport's limit ("looks wrong" would only flag it), and with
    no speed stream, not from a stretch with a GPS jump in it. None when there's none, or it's under the average speed."""
    from services.sanity import top_limit
    cap = min(top_limit(sport) or _MAX_PLAUSIBLE['speed'], _MAX_PLAUSIBLE['speed'])
    top = extremes_from_streams(streams, sport, limits={'speed': cap}).get('maxSpeed')
    if top is None or top < (avg or 0):
        return None
    if not any((streams.get('velocity_smooth') or {}).get('data') or []):
        smooth = _windowed_max_speed(streams, cap=cap, skip_jumps=True)
        if smooth and smooth >= (avg or 0):          # else the device wrote its distance now and then, and every update looks like a jump
            top = min(top, round(smooth, 3))
    return top


def fix_average_top_speed(db):
    """Run once (Settings.averageTopSpeedDone): every activity here with no top speed, or one no higher than its average speed, gets the one its
    streams show. File imports from before ef4ca33 saved the average as the top speed; the average has often gone up since, as moving times
    were put right, so it's now below it. Only a top speed at least the average is written; one with no streams that show a speed, or that the
    athlete keeps as recorded, is left. Each is in its history (services/checks/top_speed.py). An uplift day is judged and put right as
    recorded, and its own top speed follows (uplift.put_top_speed).

    Not a friend's activities: their own Headwind makes this repair and sends them again, and until it does, the next change to one there would
    write the old figure over ours. Streams are read only for the activities picked, a batch at a time. Commits. Returns [(id, name, old, new)]
    in m/s (the recorded ones), or None when it has run before."""
    from services import sanity, uplift
    from services.checks import auto, top_speed
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT averageTopSpeedDone FROM Settings WHERE id=1').fetchone()
    if not s or s['averageTopSpeedDone']:
        return None
    kept = auto.kept_ids(db, 'top_speed')
    todo = {}                                            # id -> (name, sport, uplift day, top speed, average speed), as recorded
    for r in db.execute(f"""SELECT id, name, sportType, uplift, upliftRaw, {', '.join(uplift.COLUMNS)} FROM Activity
                            WHERE (maxSpeed IS NULL OR maxSpeed <= COALESCE(averageSpeed, 0) + ? OR uplift = 1)
                              AND COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL}) AND {_streams.has_sql()}""", [_SAME_MPS]).fetchall():
        rec = uplift.recorded(r)
        if r['id'] not in kept and _is_average(rec.get('maxSpeed'), rec.get('averageSpeed')):
            todo[r['id']] = (r['name'], r['sportType'], r['uplift'] == 1, rec.get('maxSpeed'), rec.get('averageSpeed'))
    fixed = []
    ids = list(todo)
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        for r in db.execute(f"SELECT id, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            name, sport, day, old, avg = todo[r['id']]
            try:
                streams = json.loads(r['streams'] or '{}')
                new = _top_from_streams(streams, sport, avg)
            except (TypeError, ValueError, AttributeError, IndexError):      # streams too odd to read
                log.info('No top speed worked out for %s', r['id'], exc_info=True)
                continue
            if new is None or new <= (old or 0) + _SAME_MPS:
                continue
            what = top_speed.WHAT_AVERAGE if old else top_speed.WHAT_NONE
            if day:
                if uplift.put_top_speed(db, r['id'], new, streams) != new:
                    what += top_speed.WITH_LIFTS
            else:
                db.execute('UPDATE Activity SET maxSpeed=? WHERE id=?', [new, r['id']])
            auto.note(db, r['id'], 'top_speed', {'maxSpeed': old}, {'maxSpeed': new}, what=what)
            sanity.flag(db, r['id'])
            fixed.append((r['id'], name, old, new))
        db.commit()
    db.execute('UPDATE Settings SET averageTopSpeedDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning('Top speed worked out from the recording for %d activit%s that had none, or the average', len(fixed),
                    'y' if len(fixed) == 1 else 'ies')
    return fixed


_TOPS = (('maxHeartrate', 'averageHeartrate'), ('maxWatts', 'averageWatts'))


def fill_tops(db):
    """Run once (Settings.topsFilledDone): every activity here, of any sport, with an average heart rate or power and no top one gets the top one its
    streams show. The Garmin sync, and recordings on foot from the phone and the Watch, saved only the average. Nothing recorded is replaced, so
    there's nothing to undo. A reading no heart has (sanity.MAX_HR) is left out, and so is a top figure under the average. Not a friend's: their
    own Headwind does this and sends them again. Commits. Returns {'maxHeartrate': n, 'maxWatts': n}, or None when it has run before."""
    from services import sanity
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT topsFilledDone FROM Settings WHERE id=1').fetchone()
    if not s or s['topsFilledDone']:
        return None
    done = {top: 0 for top, _ in _TOPS}
    missing = ' OR '.join(f'(COALESCE({top}, 0) = 0 AND {avg} > 0)' for top, avg in _TOPS)
    ids = [r[0] for r in db.execute(f"""SELECT id FROM Activity WHERE ({missing}) AND COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL})
                                          AND {_streams.has_sql()}""")]
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        for r in db.execute(f"""SELECT id, sportType, averageHeartrate, maxHeartrate, averageWatts, maxWatts, {_streams.sql()} FROM Activity
                                WHERE id IN ({','.join('?' * len(chunk))})""", chunk).fetchall():
            try:
                streams = json.loads(r['streams'] or '{}')
                ex = {top: max((v for v in (streams.get(key) or {}).get('data') or [] if v is not None and 0 < v <= cap), default=0)
                      for top, key, cap in (('maxHeartrate', 'heartrate', sanity.MAX_HR), ('maxWatts', 'watts', _MAX_PLAUSIBLE['watts']))}
            except (TypeError, ValueError, AttributeError, IndexError):      # streams too odd to read
                log.info('No top heart rate or power worked out for %s', r['id'], exc_info=True)
                continue
            sets = {top: round(float(ex[top]), 1) for top, avg in _TOPS if _blank(r[top]) and (r[avg] or 0) > 0 and ex[top] >= r[avg]}
            if sets:
                db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in sets)} WHERE id=?", [*sets.values(), r['id']])
                for c in sets:
                    done[c] += 1
        db.commit()
    db.execute('UPDATE Settings SET topsFilledDone=1 WHERE id=1')
    db.commit()
    if any(done.values()):
        log.warning('Top figures filled in from the recording: heart rate for %d activities, power for %d', *(done[t] for t, _ in _TOPS))
    return done
