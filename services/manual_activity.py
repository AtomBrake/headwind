"""Activities typed in by hand, or timed on the phone or the Watch with no track: a ride you forgot to record, a turbo session, a walk without
GPS, a strength session, a pool swim.

Any sport of services/sports.SPORTS can be one. Each is an Activity row like everything recorded by a device; the ride ones get a bike. A manual ride has no
GPS track, so it has no map or best efforts, but it counts in the totals. If a real recording of the same ride arrives later (Garmin sync, phone
upload) the duplicate logic keeps the recording and parks the typed-in copy.
"""
import hashlib
import json
import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from services import duplicates, nudge
from services import tz
from services.sports import FAMILY_SPORTS, NO_DISTANCE, SPORTS, is_ride

NEEDS_DISTANCE = tuple(s for f in ('ride', 'run', 'walk', 'swim') for s in FAMILY_SPORTS[f])     # the rest (a climb, a surf) can do without one
SOURCES = ('manual', 'ios', 'android')                # who made it: typed in, or timed by a phone app (its own recording, so not "manual")
MAX_DURATION_S, MAX_DISTANCE_M, MAX_ELEV_M = 48 * 3600, 1_500_000, 20_000


def _local_start(local_iso):
    """(local wall-clock start, UTC start, zone name) with the times as naive datetimes. A time with no offset is the server's home zone (the web
    form, older apps); one with an offset (the iPhone sends its own) keeps the wall-clock time where it happened, as a recording's startDateLocal
    does, and its zone is the home zone when that has the same offset then, else a fixed one (Etc/GMT-2 for +02:00), or None for a part hour."""
    s = str(local_iso or '').strip()
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.fromisoformat(s[:19])
        except ValueError:
            raise ValueError('that date and time are not valid')
    if dt.tzinfo:
        local, utc = dt.replace(tzinfo=None), dt.astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
        zone = tz.zone_for(utc, local) or tz.fixed_zone(dt.utcoffset())
    else:
        local = dt.replace(microsecond=0)
        utc = local.replace(tzinfo=tz.zone()).astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
        zone = tz.name()
    local, utc = local.replace(microsecond=0), utc.replace(microsecond=0)
    if utc > datetime.now(ZoneInfo('UTC')).replace(tzinfo=None) + timedelta(days=1):
        raise ValueError('that date and time are in the future')
    from services.dates import EARLIEST_ACTIVITY
    if local.date() < EARLIEST_ACTIVITY:
        raise ValueError(f'that date is too early. The earliest date is in {EARLIEST_ACTIVITY.year}')
    return local, utc, zone


def _num(v, name, lo=0, hi=None, required=False):
    if v in (None, ''):
        if required:
            raise ValueError(f'{name} is required')
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number')
    if not math.isfinite(x) or x < lo or (hi is not None and x > hi):      # JSON's NaN passes every comparison
        raise ValueError(f'{name} is not in the permitted range')
    return x


def session_id(rider_id, key, ride):
    """The id a session with no track gets from its client_id (or, without one, its start, sport, distance and time): the same every time."""
    return ('man_' if ride else 'wk_') + hashlib.sha1(f'{rider_id}|manual|{key}'.encode()).hexdigest()[:16]


def create(db, rider_id, sport, local_iso, duration_s, distance_m, elev_m=None, calories=None, name=None, notes=None, client_id=None,
           source='manual', avg_hr=None):
    """Store one manual activity. Returns {'kind', 'id', 'created', 'duplicate'}: id is the activity that stands for it, and created is False when it
    was here already or was set aside behind another recording of it. Raises ValueError with a readable reason. Commits.
    Only NEEDS_DISTANCE must have a distance, and NO_DISTANCE never keeps one. `source` is SOURCES; a phone's timed session also gives its average heart rate."""
    if sport not in SPORTS:
        raise ValueError('sport must be one of ' + ', '.join(SPORTS))
    if source not in SOURCES:
        source = 'manual'
    start, start_utc, zone = _local_start(local_iso)
    secs = int(_num(duration_s, 'duration', 60, MAX_DURATION_S, required=True))
    dist = (0.0 if sport in NO_DISTANCE else _num(distance_m, 'distance', 0, MAX_DISTANCE_M, required=sport in NEEDS_DISTANCE)) or 0.0
    hr = _num(avg_hr, 'heart rate', 25, 250)
    gain = _num(elev_m, 'elevation', 0, MAX_ELEV_M) or 0
    kcal = _num(calories, 'calories', 0, 20_000)
    name = (name or '').strip()[:80] or None
    notes = (notes or '').strip()[:1000] or None
    local = start.strftime('%Y-%m-%dT%H:%M:%S')
    utc = start_utc.strftime('%Y-%m-%dT%H:%M:%S')
    aid = session_id(rider_id, client_id or f'{local}|{sport}|{round(dist)}|{secs}', is_ride(sport))
    avg = dist / secs if secs else 0
    from services import goal_model
    kg = goal_model.current_weight_kg(rider_id) or 70.0

    if not is_ride(sport):
        if duplicates.exists_anywhere(db, aid):
            return {'kind': 'workout', 'id': aid, 'created': False, 'duplicate': None}
        from services.workouts import estimate_calories, estimate_met_calories
        from services.calorie_adjust import pair as _kcal_pair
        kcal_raw = None                                  # a number the user typed (or the Watch measured) is theirs: never adjusted
        if kcal is None:
            kcal_raw, kcal = _kcal_pair(estimate_calories(sport, dist, secs, gain, kg) or estimate_met_calories(sport, secs, kg))
        db.execute('''INSERT INTO Activity (id, riderId, type, sportType, name, startDate, startDateLocal, timezone, distance, movingTime, elapsedTime,
                                            totalElevationGain, averageSpeed, averageHeartrate, calories, source, caloriesRaw, clientId, rawData)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'{}')''',
                   [aid, rider_id, sport, sport, name, utc, local, zone, dist, secs, secs, gain, avg, hr, kcal, source, kcal_raw, client_id])
        dup = duplicates.resolve(db, aid)                # already recorded by a device? the recording wins over typed-in numbers
        from services import gear
        gear.on_ride_added(db, (dup or {}).get('kept', aid))     # the rider's default shoes or other kit for the sport, as for a ride's bike
        nudge.activities(db, rider_id)
        db.commit()
        return {'kind': 'workout', 'id': (dup or {}).get('kept', aid), 'created': (dup or {}).get('parked') != aid, 'duplicate': dup}

    if duplicates.exists_anywhere(db, aid):
        return {'kind': 'ride', 'id': aid, 'created': False, 'duplicate': None}
    kcal_raw = None                                      # a number the user typed is theirs: never adjusted
    if kcal is None:
        from services.parser import estimate_ride_calories
        from services.calorie_adjust import pair as _kcal_pair
        kcal_raw, kcal = _kcal_pair(estimate_ride_calories(dist, secs, kg))
    db.execute('''INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, timezone, distance, movingTime, elapsedTime, totalElevationGain,
                                        averageSpeed, maxSpeed, calories, notes, rawData, riderId, caloriesRaw, clientId, createdAt, updatedAt)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'),datetime('now'))''',
               [aid, name or ('Indoor ride' if sport == 'VirtualRide' else 'Ride'), sport, sport, utc, local, zone, dist, secs, secs, gain, avg, 0, kcal, notes, '{}', rider_id, kcal_raw,
                client_id])
    dup = None
    try:
        dup = duplicates.resolve(db, aid)
        from services import gear
        gear.on_ride_added(db, (dup or {}).get('kept', aid))
    except Exception:
        db.rollback()
        raise
    nudge.activities(db, rider_id)
    db.commit()
    return {'kind': 'ride', 'id': (dup or {}).get('kept', aid), 'created': (dup or {}).get('parked') != aid, 'duplicate': dup}
