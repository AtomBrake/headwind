"""Garmin's type for an activity, where it gives another sport than the one saved. An older Garmin sync turned every Garmin type it did not
know into a ride, so swims, surf sessions, trail and treadmill runs were saved as rides, count in the ride totals and get flagged by the ride
sanity checks; and runs, walks and hikes it did know were still kept with the rides rather than the workouts. The original Garmin type was
never stored, so it is fetched again (the activity list gives 100 per call), and each one whose sport differs is Garmin's evidence for the
sport check (services/checks/sport.py), asked in its To check card: nothing moves until the athlete answers. Mountain bike and gravel rides
the sync saved as a plain Ride are offered their own kind too, so they can follow the athlete's default bike for them (services/gear.pick_bike).
The same evidence is found at every start from the type the sync last read (from_seen), with no call to Garmin.

Also here, with no question: rides and runs from Zwift's made-up worlds saved as outdoor ones (fix_misfiled), since nobody rides out at sea, and
Strava's spellings of sports Headwind has its own name for (fix_spellings)."""
import json
import logging

log = logging.getLogger(__name__)
TASK = 'sport_check'        # its TaskLog rows (the check runs in the background: routes/garmin.py)


def scan(db, api, rider_id):
    """Ask Garmin for the type of every Garmin activity this athlete has, and give each whose sport differs Garmin's evidence for the sport
    check, in place of what an earlier check or start found. Commits. Returns {'checked', 'found', 'proposed'}."""
    rows = {r['id']: r for r in db.execute("SELECT id, name, startDateLocal, distance, sportType FROM Activity WHERE riderId=? AND id LIKE 'garmin\\_%' ESCAPE '\\'",
                                            [rider_id]).fetchall()}
    if not rows:
        return {'checked': 0, 'found': 0, 'proposed': 0}
    oldest = min(str(r['startDateLocal'] or '')[:10] for r in rows.values())
    types, offset = {}, 0
    while len(types) < len(rows):
        page = api.get_activities(start=offset, limit=100) or []
        for a in page:
            aid = f"garmin_{a.get('activityId')}"
            if aid in rows:
                types[aid] = ((a.get('activityType') or {}).get('typeKey') or '').lower()
        if len(page) < 100 or str(page[-1].get('startTimeLocal') or '')[:10] < oldest:
            break
        offset += 100
    from services.checks import sport
    sport.drop(db, 'garmin', rider_id=rider_id)
    _remember_types(db, types)
    proposed = _propose(db, rider_id, rows, types)
    db.commit()
    log.warning('Sport check: %d Garmin rides checked, %d found on Garmin, %d with the wrong sport', len(rows), len(types), proposed)
    return {'checked': len(rows), 'found': len(types), 'proposed': proposed}


def _remember_types(db, types):
    """Keep the type just read from Garmin (`types`: {activity id: typeKey}) in what the sync last saw of each (GarminSeen), which from_seen
    proposes from at every start. Without it, a type changed in Garmin to the sport saved here (walking made hiking) is right in this check
    and wrong again at the next start, until a re-sync reaches that day. Only the type: the rest is garmin_changes.check's to compare."""
    from services import garmin_changes
    garmin_changes.ensure_schema(db)
    for aid, key in types.items():
        r = db.execute('SELECT summary FROM GarminSeen WHERE garminId=?', [aid[7:]]).fetchone()
        try:
            seen = json.loads(r['summary']) if r else None
        except ValueError:
            continue
        if key and isinstance(seen, dict) and (seen.get('typeKey') or '').lower() != key:
            db.execute('UPDATE GarminSeen SET summary=? WHERE garminId=?', [json.dumps({**seen, 'typeKey': key}), aid[7:]])


def _same_sport(saved, new):
    """True when an activity saved as `saved` already has Garmin's sport `new`, under that name or another name for it: Strava's "Stand Up
    Paddling" or "Trail Run" against Garmin's stand_up_paddleboarding_v2 (Paddle) or trail_running (Run). Applying it would change only the name,
    and remove any recording set aside under it."""
    from services.sports import from_type
    return new == saved or new == from_type(saved)


def settled(db, activity_id, saved, type_key):
    """Drop Garmin's evidence for this activity when Garmin's type (`type_key`) now gives the sport it is saved with (`saved`): the athlete
    changed it in Garmin to what Headwind already had. Does not commit. True when it went."""
    from services.checks import sport
    from services.garmin import garmin_sport
    if not type_key or not _same_sport(saved, garmin_sport(type_key)):
        return False
    return sport.drop(db, 'garmin', act_id=activity_id) > 0


def _propose(db, rider_id, rows, types, only_generic=()):
    """Garmin's evidence for each of `rows` ({id: Activity row}) whose sport isn't the one its Garmin type (`types`: {id: typeKey}) gives,
    unless the athlete has answered its sport already (kept it, or picked one). For the ids in `only_generic`, only when the activity has no
    sport in particular (Other, Workout) and Garmin's type is a sport of its own that isn't a ride. Returns how many are asked."""
    from services.checks import sport
    from services.sports import GENERIC, RIDES, is_ride
    from services.garmin import garmin_sport
    kept = sport.answered(db)
    proposed = 0
    for aid, key in types.items():
        r, new = rows[aid], garmin_sport(key)
        if not key or _same_sport(r['sportType'], new) or aid in kept:
            continue
        if new == 'Ride' and r['sportType'] in RIDES:      # a ride already labelled more closely (indoor, e-bike, mountain, gravel) stays so
            continue
        if new in GENERIC and not is_ride(r['sportType']):   # Garmin's "other" says nothing better than the workout's own sport
            continue
        if aid in only_generic and (r['sportType'] not in GENERIC or is_ride(new)):
            continue
        proposed += sport.note_garmin(db, aid, new, key)
    return proposed


def from_seen(db):
    """Every start, without asking Garmin: what the sync last read from Garmin's list for each activity (GarminSeen, services/garmin_changes)
    already has its type, so a Garmin activity saved with another sport gets Garmin's evidence the way scan gives it. That catches the ones
    saved before Headwind knew their type (e-bike rides saved as rides before 0.7.3) and never mapped again. Evidence made stale by a change of
    sport since goes with the next refresh of the sport check. Friends' activities are left alone. Does not commit. Returns {rider id: how many
    newly asked}.

    A Garmin ride changed into a workout before every sport was a row of Activity has an id of its own, and the Garmin one in originId
    (services/origin.py). Those are matched too, but only proposed when they were given no sport in particular: the older sync saved HIIT,
    yoga and strength sessions as rides, and the type check of the day could only make them Other. A sport picked for one by hand stays."""
    from services import garmin_changes
    from services.checks import sport
    garmin_changes.ensure_schema(db)
    sport.refresh(db, commit=False)                     # evidence that no longer stands goes: its sport changed since to Garmin's
    pending = asked(db)
    by_rider, converted = {}, set()
    cols = 'a.id, a.riderId, a.name, a.startDateLocal, a.distance, a.sportType, s.summary'
    not_friends = 'a.riderId IS NOT NULL AND a.riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)'
    for r in db.execute(rf"""SELECT {cols}, 0 AS conv FROM Activity a JOIN GarminSeen s ON a.id = 'garmin_' || s.garminId WHERE {not_friends}
                             UNION ALL
                             SELECT {cols}, 1 FROM Activity a JOIN GarminSeen s ON a.originId = 'garmin_' || s.garminId
                             WHERE a.id NOT LIKE 'garmin\_%' ESCAPE '\' AND {not_friends}"""):
        try:
            key = (json.loads(r['summary']).get('typeKey') or '').lower()
        except (ValueError, AttributeError):
            continue
        if r['id'] in pending:
            settled(db, r['id'], r['sportType'], key)       # changed in Garmin since to the sport it has here
            continue
        rows, types = by_rider.setdefault(r['riderId'], ({}, {}))
        rows[r['id']], types[r['id']] = r, key
        if r['conv']:
            converted.add(r['id'])
    out = {}
    for rider_id, (rows, types) in by_rider.items():
        n = _propose(db, rider_id, rows, types, only_generic=converted)
        if n:
            out[rider_id] = n
    if out:
        log.warning('Sport check from what Garmin last listed: %s', ', '.join(f'rider {r}: {n}' for r, n in out.items()))
    return out


def asked(db, rider_id=None):
    """The ids of the activities asked about now with Garmin's evidence (the athlete's, or everyone's)."""
    from services.checks import sport
    if rider_id is not None:
        return {r['activityId'] for r in sport.waiting(db, rider_id, 'garmin')}
    try:
        return {r[0] for r in db.execute("""SELECT DISTINCT c.activityId FROM ActivityCheck c, json_each(c.detail, '$.says') e
                                            WHERE c.kind = 'sport' AND c.status = 'open' AND json_extract(e.value, '$.by') = 'garmin'""")}
    except Exception:                                   # a bare database with no ActivityCheck table yet
        return set()


def count(db, rider_id):
    """How many of this athlete's activities are asked about with Garmin's evidence (the Activity types page)."""
    if rider_id is None:
        return 0
    return len(asked(db, rider_id))


def pending(db, rider_id):
    """The athlete's activities asked about with Garmin's evidence, newest first: {activityId, name, startDateLocal, distance, oldSport (as
    saved), newSport (Garmin's), typeKey, parked (how many other recordings are set aside under it)}."""
    from services.checks import sport
    return [{'activityId': r['activityId'], 'name': r['name'], 'startDateLocal': r['startDateLocal'], 'distance': r['distance'],
             'oldSport': r['sportType'], 'newSport': e['sport'], 'typeKey': e.get('typeKey'), 'parked': r['parked']}
            for r in sport.waiting(db, rider_id, 'garmin') for e in r['says'][:1]]


def what_changes(old, new):
    """What changing an activity saved as `old` to `new` does besides the name of its sport, in a few words for the review list."""
    from services.sports import is_ride, label
    if is_ride(old) and not is_ride(new):
        return (f'If you change it to {label(new)}, your rides and their totals do not include it, and it loses its bike and its ride segment '
                'times.')
    if is_ride(old):
        return (f'If you change it to {label(new)}, it is still a ride. If Headwind gave it a default bike, it gets your default bike for '
                f'{label(new).lower()}s, if you have one (Gear page).')
    if is_ride(new):
        return f'If you change it to {label(new)}, your rides and their totals include it, and it gets your default bike, if you have one.'
    return f'If you change it to {label(new)}, your totals and filters count it as {label(new)}, and not as {label(old)}.'


def _made_up_sql():
    from services.zwift import SLACK, WORLDS
    boxes = [w['box'] for w in WORLDS if w['madeUp']]
    return '(' + ' OR '.join('(startLat BETWEEN ? AND ? AND startLng BETWEEN ? AND ?)' for _ in boxes) + ')', \
        [v for s, n, west, east in boxes for v in (s - SLACK, n + SLACK, west - SLACK, east + SLACK)]


def fix_misfiled(db):
    """Every start, cheap when there is nothing to do. 1. A ride or run of the rider's own saved as an outdoor one though it starts in a made-up
    world (services/zwift.indoor_sport: a file that didn't say, a Garmin sync from before VirtualRun) becomes an indoor one: its bike or shoes
    are picked again for that, and a local time taken at the world's spot on the globe (Watopia keeps the Solomon Islands' clock, 11 hours
    ahead of London) goes back to the home clock. Its weather is cleared by the startup step after this one. Its best times stay: they are now
    the indoor ones'. Each is in its history, the sport (and the start, when it moved) it had in `before` (services/checks/zwift_sport.py);
    one the athlete keeps as an outdoor one is left. 2. Every indoor activity's segment efforts go (Strava's "Virtual Run"s were matched
    against the foot segments, and a ride just made indoor has its ride segments' efforts), and those segments' PRs are picked again.
    Does not commit. Returns {'moved': [(id, name, old sport, new sport)], 'efforts': segment efforts removed}."""
    import sqlite3
    from services import duplicates, gear, sports, tz
    from services.checks import auto
    from services.segments import _refresh_prs
    from services.start_times import move_local
    from services.zwift import indoor_sport
    where, params = _made_up_sql()
    sql = f"""SELECT id, name, sportType, startDate, startDateLocal, timezone, startLat, startLng FROM Activity
              WHERE {where} AND NOT {sports.virtual_sql()}
              AND riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)"""
    try:
        rows = db.execute(f"{sql} AND {auto.kept_sql('zwift_sport')}", params).fetchall()
    except sqlite3.OperationalError:                    # a bare database with no ActivityCheck table yet
        rows = db.execute(sql, params).fetchall()
    moved = []
    for r in rows:
        new = indoor_sport(r['sportType'], r['startLat'], r['startLng'])
        if new == r['sportType']:
            continue
        db.execute('UPDATE Activity SET sportType=?, type=? WHERE id=?', [new, new, r['id']])
        gear.regear(db, r['id'])                        # the indoor bike, or the treadmill shoes
        before, after = {'sportType': r['sportType']}, {'sportType': new}
        at = duplicates.start_instant(r)
        if at:
            there = tz.local_at(at, r['startLat'], r['startLng'], r['sportType'])
            home = tz.local_at(at, r['startLat'], r['startLng'], new)
            if str(r['startDateLocal'] or '')[:19] == there and home != there:      # not a time the device gave from its own clock
                zone = tz.zone_at(r['startLat'], r['startLng'], new).key
                move_local(db, r['id'], r['startDateLocal'], home, zone=zone)
                before.update(startDateLocal=r['startDateLocal'], timezone=r['timezone'])
                after.update(startDateLocal=home, timezone=zone)
        auto.note(db, r['id'], 'zwift_sport', before, after)
        moved.append((r['id'], r['name'], r['sportType'], new))
    segs = [x[0] for x in db.execute(f"""SELECT DISTINCT e.segmentId FROM SegmentEffort e JOIN Activity a ON a.id = e.activityId
                                         WHERE {sports.virtual_sql('a.sportType')}""")]
    n = 0
    if segs:
        n = db.execute(f"DELETE FROM SegmentEffort WHERE activityId IN (SELECT id FROM Activity WHERE {sports.virtual_sql()})").rowcount
        for sid in segs:
            _refresh_prs(db, sid)
    if moved or n:
        log.warning('Sport fix: %d activit%s from a made-up world made indoor ones; %d segment effort(s) on indoor activities removed',
                    len(moved), 'y' if len(moved) == 1 else 'ies', n)
    return {'moved': moved, 'efforts': n}


def fix_spellings(db):
    """Every start, cheap when there is nothing to do: activities saved under Strava's name for a sport Headwind has a name of its own for
    (sports.STRAVA_NAMES: an older Strava import's "Virtual Ride" beside the Garmin sync's VirtualRide) take Headwind's, so the sport filter
    shows the sport once. Every sport test reads a spelling and Headwind's name alike, and gear defaults are kept under a key that does
    (kit.sport_key), except for the sports that are more than a spelling: Strava's "Weight Training" is Strength here, so a default for it
    moves to Strength's key (one Strength already has stays). Does not commit. Returns {Strava's name: activities renamed}."""
    import sqlite3
    from services.kit import sport_key
    from services.sports import STRAVA_NAMES
    out = {}
    for strava, ours in STRAVA_NAMES.items():
        n = db.execute('UPDATE Activity SET sportType=? WHERE sportType=?', [ours, strava]).rowcount
        db.execute('UPDATE Activity SET type=? WHERE type=?', [ours, strava])
        if n:
            out[strava] = n
        if sport_key(strava) != sport_key(ours):
            for table in ('KitDefault', 'BikeDefault'):
                try:
                    db.execute(f'UPDATE OR IGNORE {table} SET sport=? WHERE sport=?', [sport_key(ours), sport_key(strava)])
                    db.execute(f'DELETE FROM {table} WHERE sport=?', [sport_key(strava)])
                except sqlite3.OperationalError:        # a bare database: no gear tables yet
                    pass
    if out:
        log.warning('Sport fix: Strava spellings renamed: %s', ', '.join(f'{s} ({n})' for s, n in out.items()))
    return out
