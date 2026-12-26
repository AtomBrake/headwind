"""Walks, runs and hikes recorded by the phone app, and the other activities that are not rides. They are Activity rows like every other
activity; what is a ride is services/sports.is_ride. A workout is handed around as a dict with `sport` (Activity's sportType), see COLS.

A workout arrives as a GPX file (the app records the track); we reuse the GPX parser, store our own row, estimate calories when the
phone gave none, and stay idempotent: the same `client_id` (a UUID the app makes per recording) can be re-sent any number of times.
"""
import hashlib
import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from database import get_db, query_db
from services import tz
from services.sports import INDOOR_RUN, NO_DISTANCE, ON_FOOT as SPORTS, RIDE_SQL, WORKOUTS
from services import streams as _streams

log = logging.getLogger(__name__)
# A workout as the phone API and the Workouts page have always seen it (before 0.7 it had a table of its own, with `sport` for sportType)
COLS = ('id, riderId, sportType AS sport, name, startDate, startDateLocal, distance, movingTime, elapsedTime, totalElevationGain, averageSpeed, maxSpeed, '
        f'averageHeartrate, calories, steps, startLat, startLng, {_streams.sql()}, weatherSummary, source, createdAt, caloriesRaw, originId')
_ICON = {'Walk': '🚶', 'Run': '🏃', 'VirtualRun': '🏃', 'Hike': '🥾', 'Swim': '🏊', 'Surf': '🏄', 'Kitesurf': '🪁', 'Wingfoil': '🪽', 'Paddle': '🛶', 'Row': '🚣', 'Ski': '⛷️', 'Skate': '⛸️', 'Golf': '⛳', 'Climb': '🧗',
         'Strength': '🏋️', 'HIIT': '🔥', 'Yoga': '🧘'}
MI = 1609.344


def estimate_calories(sport, distance_m, moving_s, gain_m, kg):
    """Gross kcal from the ACSM walking / running equations (the same "gross" meaning as a watch's activity calories, i.e. it
    includes resting burn; day_burn subtracts that). Returns None when there isn't enough to go on."""
    if sport not in SPORTS + (INDOOR_RUN,) or not (distance_m and moving_s and kg and moving_s > 60):     # walking / running only (not a swim)
        return None
    minutes = moving_s / 60.0
    speed = distance_m / minutes                       # metres per minute
    grade = min(0.15, max(0.0, (gain_m or 0) / distance_m))
    if sport in ('Run', INDOOR_RUN) and speed >= 134:  # running equation from ~5 mph
        vo2 = 0.2 * speed + 0.9 * speed * grade + 3.5
    else:                                              # walking (also slow jogging / hiking)
        vo2 = 0.1 * speed + 1.8 * speed * grade + 3.5
    return round(vo2 * kg / 1000.0 * 5.0 * minutes)


# Metabolic equivalents for the sports estimate_calories can't work out from a distance: roughly the Compendium of Physical Activities'
# moderate figure for each. Used when the device gave no calories (typed in by hand, a phone timer with no heart rate).
METS = {'Strength': 3.5, 'HIIT': 8.0, 'Yoga': 2.5, 'Swim': 7.0, 'VirtualRun': 9.0}


def estimate_met_calories(sport, moving_s, kg):
    """Gross kcal from a MET figure (METS) times weight and time, or None for a sport without one."""
    met = METS.get(sport)
    if not met or not moving_s or not kg or moving_s < 60:
        return None
    return round(met * kg * moving_s / 3600)


def _local(iso, lat=None, lng=None, sport=None):
    """(local, UTC, zone) start strings: the local time where it started (services/tz.zone_at), the home zone without a position, and that zone's
    name. A time with no zone is the clock there, and its UTC instant is worked out in that zone."""
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        z = tz.zone_at(lat, lng, sport)
        return dt.strftime('%Y-%m-%dT%H:%M:%S'), dt.replace(tzinfo=z).astimezone(ZoneInfo('UTC')).strftime('%Y-%m-%dT%H:%M:%SZ'), z.key
    local, zone = tz.local_and_zone(dt, lat, lng, sport)
    return local, dt.astimezone(ZoneInfo('UTC')).strftime('%Y-%m-%dT%H:%M:%SZ'), zone


def save_from_gpx(rider_id, data, sport=None, name=None, client_id=None, steps=None, source='android', calories=None):
    """Parse a GPX recording and store it. Returns (workout dict, created: bool) or raises ValueError with a readable reason. `sport` is any sport
    with a track that isn't a ride (an open-water swim from the Watch, say); `calories` the device's own figure, kept as it is, else an estimate."""
    from services.parser import parse_gpx
    try:
        act = parse_gpx(data, stopped_speed=0.2, smooth_gain=True)     # on foot: a slow stroll is still moving, and phone GPS altitude is noisy
    except Exception as e:                             # not XML / not GPX / truncated upload
        raise ValueError(f'Headwind cannot read that GPX file ({type(e).__name__})')
    if not act or not act.get('startDateLocal'):
        raise ValueError('Headwind could not find a track with times in that GPX file')
    tracked = tuple(s for s in WORKOUTS if s not in NO_DISTANCE)
    sport = sport if sport in tracked else (act.get('sportType') if act.get('sportType') in tracked else 'Walk')
    local, utc, zone = _local(act['startDateLocal'], act.get('startLat'), act.get('startLng'), sport)
    wid = track_id(rider_id, client_id or f"{local}|{round(act.get('idDistance') or 0)}")     # not the distance shown: the id must not change
    existing = _get(wid)
    if existing:                                       # sent again (or since changed to another sport: it is still that recording)
        return existing, False
    kept = _kept_instead(wid)
    if kept:                                           # set aside as a copy of another recording: a retried upload gets that one back
        return kept, False
    from services import goal_model
    kg = goal_model.current_weight_kg(rider_id) or 70.0
    dist, secs, gain = act.get('distance') or 0, int(act.get('movingTime') or 0), act.get('totalElevationGain') or 0
    from services.calorie_adjust import pair as _kcal_pair
    if calories is not None and 0 < calories <= 20_000:
        kcal_raw, kcal = None, round(calories)         # the Watch measured it: not adjusted, as a figure typed in isn't
    else:
        kcal_raw, kcal = _kcal_pair(estimate_calories(sport, dist, secs, gain, kg) or estimate_met_calories(sport, secs, kg))     # global burn adjustment, applied as the figure is made
    weather = w = None
    if act.get('startLat') is not None:
        try:
            from services.weather import fetch_weather
            w = fetch_weather(act['startLat'], act['startLng'], local, act.get('streams'), sport)
            weather = (w or {}).get('summary') or (w or {}).get('weatherSummary')
        except Exception:
            log.warning('Weather for a workout failed', exc_info=True)
    db = get_db()
    db.execute('''INSERT INTO Activity (id, riderId, type, sportType, name, startDate, startDateLocal, timezone, distance, movingTime, elapsedTime,
                                        totalElevationGain, averageSpeed, averageHeartrate, maxHeartrate, calories, steps, startLat, startLng,
                                        weatherSummary, source, caloriesRaw, clientId, rawData)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'{}')''',
               [wid, rider_id, sport, sport, (name or '').strip() or None, utc, local, zone, dist, secs, int(act.get('elapsedTime') or secs), gain,
                act.get('averageSpeed'), act.get('averageHeartrate'), act.get('maxHeartrate'), kcal, steps, act.get('startLat'), act.get('startLng'),
                weather, source, kcal_raw, client_id])
    _streams.save(db, wid, act.get('streams'))
    from services import originals
    originals.keep(db, wid, originals.attach(act, 'gpx', data, 'recording.gpx'))     # the GPX the phone sent, when that's kept (Settings)
    if w and w.get('weatherTempC') is not None:          # the numbers too, for the activity page's weather card, not only the summary line
        from services.weather import save_weather
        save_weather(db, wid, w)
    refresh_derived(db, wid)
    from services import duplicates
    dup = duplicates.resolve(db, wid)                  # the same session from Garmin, Strava or a file: keep the better recording
    from services import gear
    gear.on_ride_added(db, (dup or {}).get('kept', wid))  # attaches waiting phone sensors; the rider's default shoes for the sport
    from services import sanity
    sanity.flag(db, (dup or {}).get('kept', wid))        # a walk with a car journey in it
    from services import segment_race
    segment_race.notify_leaders(db)                      # a race on foot's top spot taken by this one
    from services import elevation
    elevation.queue_new(db, (dup or {}).get('kept', wid))  # its climb checked against the map, when that's on
    from services import together
    together.note(db, (dup or {}).get('kept', wid))      # done with a friend: their activity at the same time and place
    from services import nudge
    nudge.activities(db, rider_id)
    db.commit()
    if dup and dup['parked'] == wid:
        return _kept_instead(wid), False
    return _get(wid), True


def track_id(rider_id, key):
    """The id a recording with a track gets from its client_id (or, without one, its start and distance): the same every time it's sent."""
    return 'wk_' + hashlib.sha1(f'{rider_id}|{key}'.encode()).hexdigest()[:16]


def _get(act_id):
    """One activity shaped like a workout (COLS), whatever its sport, or None."""
    row = query_db(f'SELECT {COLS} FROM Activity WHERE id=?', [act_id], one=True)
    return dict(row) if row else None


def _kept_instead(wid):
    """The activity a set-aside recording was a copy of, shaped like a workout (sport, ...), or None."""
    d = query_db("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='parked'", [wid], one=True)
    return _get(d['primaryId']) if d else None


def label(w):
    """'Morning walk' style label for a workout without a name of its own."""
    hour = int(str(w.get('startDateLocal') or 'T12')[11:13] or 12)
    from services.sports import label as sport_label
    return (w.get('name') or '').strip() or f"{'Morning' if hour < 12 else 'Afternoon' if hour < 17 else 'Evening'} {sport_label(w['sport']).lower()}"


def summary(w, rider_name):
    """(title, message) for the push notification when a workout is saved."""
    from services import units
    dist = units.fmt_dist(w.get('distance'))
    secs = int(w.get('movingTime') or 0)
    h, r = divmod(secs, 3600)
    dur = f"{h}h {r // 60:02d}m" if h else f"{r // 60}m"
    title = f"{_ICON.get(w['sport'], '🏃')} {rider_name}: {label(w)} · {dist}"
    line1 = f"{dist} · {dur}"
    if secs and w.get('distance'):
        line1 += f" · {units.fmt_pace(w['distance'] / secs)}"
    lines = [line1]
    extras = []
    if w.get('totalElevationGain'):
        extras.append(f"⛰ {units.fmt_elev(w['totalElevationGain'])}")
    if w.get('calories'):
        extras.append(f"🔥 {round(w['calories']):,} kcal")
    if w.get('steps'):
        extras.append(f"👣 {w['steps']:,} steps")
    if extras:
        lines.append(' · '.join(extras))
    if w.get('averageHeartrate'):
        lines.append(f"❤️ {round(w['averageHeartrate'])} bpm")
    if w.get('weatherSummary'):
        lines.append(f"☁️ {w['weatherSummary']}")
    return title, '\n'.join(lines)


def recent(rider_id, days=30):
    since = (tz.today() - timedelta(days=days)).isoformat()
    rows = query_db(f'''SELECT id, sportType AS sport, name, startDateLocal, distance, movingTime, totalElevationGain, calories, steps, weatherSummary, source
                        FROM Activity WHERE riderId=? AND NOT {RIDE_SQL} AND date(startDateLocal)>=? ORDER BY startDateLocal DESC''', [rider_id, since])
    return [dict(r) for r in rows]


def forget(db, wid):
    """A workout is going away: drop its best-time cache and any segment efforts, and re-pick each affected segment's PRs. Does not commit."""
    from services.segments import _refresh_prs
    seg_ids = [r[0] for r in db.execute('SELECT DISTINCT segmentId FROM SegmentEffort WHERE activityId=?', [wid]).fetchall()]
    db.execute('DELETE FROM SegmentEffort WHERE activityId=?', [wid])
    db.execute('DELETE FROM SportEffort WHERE activityId=?', [wid])
    db.execute('UPDATE ActivitySensor SET activityKind=NULL, activityId=NULL WHERE activityId=?', [wid])
    for sid in seg_ids:
        _refresh_prs(db, sid)


def delete(db, wid, rider_id, how='page'):
    """Delete one of this rider's workouts with everything derived from it. It goes in the bin, whole, with its photos (services/recently_deleted.py),
    and its id is remembered, so the next sync does not bring it back. how: how it was deleted (recently_deleted.HOW). Returns True if it
    existed. Does not commit."""
    row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=? AND riderId=? AND NOT {RIDE_SQL}', [wid, rider_id]).fetchone()
    if not row:
        return False
    from services import duplicates, recently_deleted
    duplicates.settle_parked(db, wid)                  # the copies set aside behind it: behind another recording of it, or in the bin with it
    forget(db, wid)
    db.execute('DELETE FROM Activity WHERE id=?', [wid])
    recently_deleted.put(db, row, how)
    return True


def refresh_derived(db, wid):
    """(Re)build everything derived from one workout: best times (runs and swims) and segment efforts on its family's segments (on foot, snow,
    paddle, ...: services/sports.segment_family). Safe to call after any change. Does not commit."""
    from services import sport_records
    from services.segments import scan_activity_against_segments, _refresh_prs
    from services.sports import segment_family
    forget(db, wid)
    w = db.execute(f'SELECT id, sportType AS sport, startDateLocal, {_streams.sql()} FROM Activity WHERE id=?', [wid]).fetchone()
    if not w or not w['streams']:
        return
    sport_records.index(db, wid, w['startDateLocal'], w['sport'], w['streams'])
    fam = segment_family(w['sport'])
    if fam is None or fam == 'ride':                    # a ride isn't a workout; an indoor run, a pool swim, a gym session: no segments
        return
    try:
        segs = db.execute('SELECT * FROM Segment WHERE sport=?', [fam]).fetchall()
        if segs and scan_activity_against_segments(db, {'id': wid, 'startDateLocal': w['startDateLocal'], 'streams': w['streams'], 'sportType': w['sport']}, segs):
            for s in segs:
                _refresh_prs(db, s['id'])
    except Exception:
        log.warning('Segment scan of a workout failed: its segment efforts are missing', exc_info=True)
