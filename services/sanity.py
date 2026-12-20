"""Safety rails for junk activities. A bad import (a 3-second moving time against a real distance, a GPS blip, a unit slip) can produce a ride at
2,500 mph that wrecks every chart's axis. Each new activity is checked against generous upper and lower limits; one that breaks them is FLAGGED (not
deleted, not hidden from its own page) with the reason, left out of the speed and weather analytics until the rider looks at it, and the rider can
dismiss the flag ("it is right") or delete it. A dismissed activity is never flagged again.

The limits are deliberately loose: they catch the impossible, not the unusual. Typical hard-but-real rides (a 40 mph average on a descent-heavy club
run, a 7,000 m day) pass, and so do a 2:10 marathon, a race walk and a 25 km open-water swim. Rides, runs, walks, hikes and swims have limits of their
own; every sport, those included, is checked for a heart rate no heart has, a moving time of seconds against a real distance, a recording left
running for days and a day's worth of calories several times over. Other sports (skiing, paddling, golf, ...) have only those: a ski run's speed
or a paddle's distance can be anything. Every sport, a friend's synced ones too, is also checked for a start that hasn't happened yet: a device
whose clock was reset (an Avinox unit back at 1970, which the FIT conversion wrapped round to 2106), and for one before services/dates.
EARLIEST_ACTIVITY (a reset clock that didn't wrap: 1970, or an unset watch's 1999). The rider can give it the real date (set_start).
"""
from services import streams as _streams

MI = 1609.344

# upper / lower limits for a ride
MAX_AVG_MPH = 45          # average speed over the whole ride
MAX_TOP_MPH = 80          # fastest instant (GPS spikes are common, so this is above any real bike speed)
MIN_AVG_MPH = 0.9         # slower than a crawl for a recording this long means it never really moved
MIN_DIST_M = 160          # about 0.1 mile: a start-stop blip, not a ride
MAX_DIST_MI = 1500
MAX_ELEV_M = 9000
MAX_GRADE = 0.35          # climb / distance, once past a kilometre
MAX_HOURS = 72
MAX_KCAL = 15000

# on foot and in the water: above the world records, with room to spare
MAX_RUN_AVG_MPH = 19      # 30 km/h over the whole run (the mile record averages 16 mph)
MAX_WALK_AVG_MPH = 11     # 18 km/h for a walk or hike (the 20 km race-walk record averages under 10 mph)
MAX_FOOT_TOP_MPH = 40     # 64 km/h at any instant on foot (a sprinter's top speed is under 28 mph)
MAX_FOOT_DIST_MI = 400    # in one go on foot
MAX_FOOT_GRADE = 1.0      # climb / distance once past a kilometre: a vertical-kilometre race is steep, but not this steep
MAX_SWIM_AVG_MPH = 8      # 13 km/h (the 50 m freestyle record averages 5.4 mph)
MAX_SWIM_DIST_MI = 150    # 240 km (the longest swims on record are under that)

# every sport
MIN_AVG_HR = 30           # bpm: an average below this is a strap that lost contact, not a heart
MAX_HR = 230              # bpm: above any heart's maximum
FUTURE_GRACE_S = 86400    # a start more than a day after now: no time zone mix-up goes that far

SANE_SQL = "(flagReason IS NULL OR flagDismissed = 1)"      # for charts: activities nobody has flagged, or that the rider cleared
COLS = ('id, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed, maxSpeed, totalElevationGain, calories, '
        'averageHeartrate, maxHeartrate, averageWatts, startLat, flagDismissed')
EMPTY = 'no distance, speed, heart rate, power or GPS track: nothing was recorded'
NOTHING = 'no distance and no time: nothing was recorded'
# What each reason is, for picking every flagged activity with the same one on the dashboard (reason_groups): its key, the words that
# mark it (the start of the reason, or, starting with a space, words after its figure) and the label it's picked by. In reasons() order.
GROUPS = (
    ('speed', 'average speed of ', 'Impossible average speed'),
    ('top', 'top speed of ', 'Impossible top speed'),
    ('short', 'only ', 'Under 160 m'),
    ('barely', 'barely moved', 'Barely moved'),
    ('future', 'starts on ', 'Starts in the future'),
    ('early', 'dated ', 'Dated too early'),
    ('nothing', NOTHING, 'No distance and no time'),
    ('empty', EMPTY, 'Nothing recorded'),
    ('moving', 'moving time of ', 'Moving time of seconds'),
    ('far', ' is beyond ', 'Too far'),
    ('climb', 'climb of ', "Climb doesn't fit"),
    ('long', 'lasts ', 'Lasts days'),
    ('kcal', ' kcal is too many', 'Too many calories'),
    ('hr', ' bpm is a sensor fault', 'Heart rate sensor fault'),
)
FUTURE_SQL = "substr(COALESCE(startDate, startDateLocal), 1, 10) > date('now')"     # a cheap pre-filter for future_start


def _family(sport):
    """'ride', 'run', 'walk' (walks and hikes), 'swim', or None for a sport with no limits of its own."""
    from services.sports import is_ride, stat_group
    if is_ride(sport):
        return 'ride'
    g = stat_group(sport)
    if g == 'foot':
        s = (sport or '').lower()
        return 'walk' if 'walk' in s or 'hik' in s else 'run'
    return 'swim' if g == 'swim' else None


def _get(r, key):
    return r[key] if key in r.keys() else None


def _day(iso):
    """'2106-02-08' as '8 Feb 2106'."""
    from datetime import date
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return f'{d.day} {d:%b %Y}'


def future_start(r):
    """The start (UTC) when it is more than FUTURE_GRACE_S after now, else None. `r` is a mapping with id, startDate and startDateLocal."""
    from datetime import datetime, timedelta, timezone
    from services.duplicates import start_instant
    if not (_get(r, 'startDate') or _get(r, 'startDateLocal')):
        return None
    at = start_instant(r)
    return at if at and at > datetime.now(timezone.utc) + timedelta(seconds=FUTURE_GRACE_S) else None


def early_start(r):
    """The start (UTC) when it is before services/dates.EARLIEST_ACTIVITY (at its local date, which is the one shown), else None. `r` is a
    mapping with id, startDate and startDateLocal."""
    from services.dates import EARLIEST_ACTIVITY
    local = str(_get(r, 'startDateLocal') or _get(r, 'startDate') or '')[:10]
    if not local or local >= EARLIEST_ACTIVITY.isoformat():
        return None
    from services.duplicates import start_instant
    return start_instant(r)


def future_ids(db, where='1=1', args=()):
    """Ids of the activities matching `where` (a condition on Activity's own columns) whose start future_start catches. FUTURE_SQL picks the few
    to look at, and future_start keeps the day's grace, so one started abroad ahead of here (New Zealand's tomorrow) isn't among them."""
    return [r['id'] for r in db.execute(f'SELECT id, startDate, startDateLocal FROM Activity WHERE ({where}) AND {FUTURE_SQL}', list(args))
            if future_start(r)]


def not_future_sql(db, where='1=1', args=(), col='id'):
    """(condition, params) that leaves out the activities matching `where` that future_start catches: for keeping a start that hasn't happened
    off a friend's feed and off the lists of a friend's activities here. ('1=1', []) when there are none."""
    ids = future_ids(db, where, args)
    return (f"{col} NOT IN ({','.join('?' * len(ids))})", ids) if ids else ('1=1', [])


def empty(r):
    """True for a ride, run, walk or swim with time but no distance, no speed, no heart rate, no power and no GPS track (duplicates.is_empty, read
    from the columns: startLat is set whenever there's a track). Only for a mapping that has startLat."""
    if 'startLat' not in r.keys() or _get(r, 'startLat') is not None or not _get(r, 'sportType') or not _family(r['sportType']):
        return False
    return not any(float(_get(r, k) or 0) > 0 for k in ('distance', 'averageSpeed', 'maxSpeed', 'averageHeartrate', 'averageWatts'))


def reasons(r, system=None):
    """List of readable reasons an activity looks wrong (empty = fine), worded in the rider's units. `r` is a mapping with the Activity columns.
    The limits themselves are in mph and miles."""
    from services import units
    fam = _family(r['sportType'])
    dist = float(r['distance'] or 0)
    moving = float(r['movingTime'] or 0)
    elapsed = float(r['elapsedTime'] or 0)
    avg_mps = float(r['averageSpeed'] or 0) or (dist / moving if fam not in (None, 'ride') and dist > 0 and moving > 0 else 0)
    avg = avg_mps * 2.23694
    top = float(r['maxSpeed'] or 0) * 2.23694
    elev = float(r['totalElevationGain'] or 0)
    out = []
    spd = lambda mps: units.fmt_speed(mps, system, places=0)
    if fam == 'ride':
        if avg > MAX_AVG_MPH:
            out.append('average speed of %s is not possible on a bike' % spd(r['averageSpeed']))
        if top > MAX_TOP_MPH:
            out.append('top speed of %s is a GPS glitch' % spd(r['maxSpeed']))
        if 0 < dist < MIN_DIST_M:
            out.append('only %d m long' % round(dist))
        elif dist >= 1000 and 0 < avg < MIN_AVG_MPH:
            out.append('barely moved (%s average over %s)' % (units.fmt_speed(r['averageSpeed'], system), units.fmt_dist(dist, system)))
    elif fam in ('run', 'walk'):
        doing = 'running' if fam == 'run' else 'walking'
        if avg > (MAX_RUN_AVG_MPH if fam == 'run' else MAX_WALK_AVG_MPH):
            out.append('average speed of %s is not possible %s' % (spd(avg_mps), doing))
        if top > MAX_FOOT_TOP_MPH:
            out.append('top speed of %s is not possible on foot' % spd(r['maxSpeed']))
    elif fam == 'swim' and avg > MAX_SWIM_AVG_MPH:
        out.append('average speed of %s is not possible swimming' % spd(avg_mps))
    if future_start(r):
        d = str(_get(r, 'startDateLocal') or _get(r, 'startDate'))[:10]
        out.append('starts on %s, which hasn\'t happened yet: the device\'s clock was wrong' % _day(d))
    elif early_start(r):
        from services.dates import EARLIEST_ACTIVITY
        d = str(_get(r, 'startDateLocal') or _get(r, 'startDate'))[:10]
        out.append('dated %s, before %d: the device\'s clock was wrong' % (_day(d), EARLIEST_ACTIVITY.year))
    if fam and dist <= 0 and moving <= 0 and elapsed <= 0:
        out.append(NOTHING)
    elif empty(r):
        out.append(EMPTY)
    if dist >= 1000 and 0 < moving < 60:
        out.append('moving time of %d s against %s' % (moving, units.fmt_dist(dist, system)))
    max_mi, what = {'ride': (MAX_DIST_MI, 'any ride'), 'run': (MAX_FOOT_DIST_MI, 'anything on foot'), 'walk': (MAX_FOOT_DIST_MI, 'anything on foot'),
                    'swim': (MAX_SWIM_DIST_MI, 'any swim')}.get(fam, (None, None))
    if max_mi and dist / MI > max_mi:
        out.append('%s is beyond %s' % (units.fmt_dist(dist, system, places=0), what))
    grade = {'ride': MAX_GRADE, 'run': MAX_FOOT_GRADE, 'walk': MAX_FOOT_GRADE}.get(fam)
    if grade and (elev > MAX_ELEV_M or (dist >= 1000 and elev / dist > grade)):
        out.append('climb of %s does not fit %s' % (units.fmt_elev(elev, system), units.fmt_dist(dist, system)))
    if elapsed > MAX_HOURS * 3600:
        out.append('lasts %d hours' % round(elapsed / 3600))
    if float(r['calories'] or 0) > MAX_KCAL:
        out.append('%s kcal is too many for one %s' % (f'{float(r["calories"]):,.0f}', 'ride' if fam == 'ride' else 'activity'))
    hr_avg, hr_max = float(_get(r, 'averageHeartrate') or 0), float(_get(r, 'maxHeartrate') or 0)
    if 0 < hr_avg < MIN_AVG_HR or hr_avg > MAX_HR:
        out.append('average heart rate of %d bpm is a sensor fault' % round(hr_avg))
    if hr_max > MAX_HR:
        out.append('top heart rate of %d bpm is a sensor fault' % round(hr_max))
    return out


def flag(db, act_id):
    """Check one activity and record the verdict: its "looks wrong" finding and flagReason with it (services/checks/looks_wrong.note). One the
    rider kept as it is keeps its all-clear. Returns the reason text or None. Does not commit."""
    from services.checks import looks_wrong
    return looks_wrong.note(db, act_id)


def scan_all(db, riders=None):
    """Check every activity of every sport (new limits, old data). Returns the number flagged. Safe to repeat. Commits."""
    n = 0
    for (rid,) in db.execute('SELECT id FROM Activity WHERE flagDismissed IS NULL OR flagDismissed = 0').fetchall():
        if flag(db, rid):
            n += 1
    db.commit()
    return n


def flag_early(db):
    """Every start, cheap when there is nothing to do: activities saved before early_start's check was made (a Strava export's 1970 ride, a
    Garmin activity of an unset watch) are checked again, so they're flagged with the rest. Dismissed ones are left alone. Does not commit.
    Returns the ids flagged."""
    from services.dates import EARLIEST_ACTIVITY
    rows = db.execute("SELECT id FROM Activity WHERE substr(COALESCE(startDateLocal, startDate), 1, 10) < ? AND COALESCE(flagDismissed, 0) = 0 "
                      "AND (flagReason IS NULL OR flagReason NOT LIKE '%dated %')", [EARLIEST_ACTIVITY.isoformat()]).fetchall()
    return [r[0] for r in rows if flag(db, r[0])]


def scan_every_sport(db):
    """Run once (Settings.sanityAllSportsDone): the limits for runs, walks, hikes and swims, and the heart-rate and moving-time checks for every
    sport, are new, and only rides were ever checked. Every activity is checked once against today's limits, a ride already flagged included (its
    reason may now say more); dismissed ones are left alone. Commits. Returns {'flagged': [(id, name, sport, reason)], 'ran'}: those flagged by
    this run that weren't before."""
    s = db.execute('SELECT sanityAllSportsDone FROM Settings WHERE id=1').fetchone()
    if not s or s['sanityAllSportsDone']:
        return {'flagged': [], 'ran': False}
    before = {r[0] for r in db.execute('SELECT id FROM Activity WHERE flagReason IS NOT NULL')}
    scan_all(db)
    new = [tuple(r) for r in db.execute('SELECT id, name, sportType, flagReason FROM Activity WHERE flagReason IS NOT NULL '
                                        'AND COALESCE(flagDismissed, 0) = 0 ORDER BY startDateLocal DESC') if r[0] not in before]
    db.execute('UPDATE Settings SET sanityAllSportsDone=1 WHERE id=1')
    db.commit()
    return {'flagged': new, 'ran': True}


def elapsed_fix(r):
    """The elapsed time, in seconds, when it can stand in for a moving time a broken file made seconds, or None. A GPX whose timestamps bunch at
    the start and the end (11.8 km "moving" for 9 s of a 70-minute run) leaves the track no use, so the moving-time repairs (services/moving_time)
    can't put it right. Offered only when the moving time is what's wrong and the elapsed time cures it: none of the activity's figures newly look
    wrong with it. `r` is a mapping with the COLS columns."""
    dist, moving, elapsed = float(r['distance'] or 0), float(r['movingTime'] or 0), float(r['elapsedTime'] or 0)
    if not (dist >= 1000 and 0 < moving < 60 and elapsed >= 60):
        return None
    now = reasons(r)
    fixed = reasons({**{k: r[k] for k in r.keys()}, 'movingTime': elapsed, 'averageSpeed': dist / elapsed})
    return int(elapsed) if all(x in now for x in fixed) else None


def use_elapsed_time(db, act_id):
    """"Use the elapsed time" on a flagged activity (elapsed_fix): the elapsed time as its moving time, and the average speed that goes with it.
    Returns (before, after), the two columns as they were and are, for its history (services/checks/looks_wrong.use_elapsed, which checks it
    again), or None when it isn't offered. Does not commit."""
    r = db.execute(f'SELECT {COLS} FROM Activity WHERE id=?', [act_id]).fetchone()
    secs = elapsed_fix(r) if r else None
    if secs is None:
        return None
    before = {'movingTime': r['movingTime'], 'averageSpeed': r['averageSpeed']}
    after = {'movingTime': secs, 'averageSpeed': round(float(r['distance']) / secs, 4)}
    db.execute("UPDATE Activity SET movingTime=?, averageSpeed=?, updatedAt=datetime('now') WHERE id=?", [*after.values(), act_id])
    return before, after


def _zone(r):
    from services import tz
    from services.weather import origin
    lat, lng = origin(r)
    return tz.of(r) or tz.zone_at(lat, lng, r['sportType'])          # the zone kept with it, else where it started


def set_start(db, act_id, local, on_moved=None):
    """The real start for an activity whose device clock was wrong (future_start, early_start): `local` is the rider's 'YYYY-MM-DDTHH:MM', the clock where it
    started. Its UTC start follows from the time zone there, and the day kept with its best and segment times goes with it (start_times.move_local);
    the streams and laps are seconds from the start, so they need nothing. on_moved(before, after), the start's columns as they were and are,
    once it has moved (its history: services/checks/looks_wrong.set_start). Then checked again, and for duplicates: on the right day it may meet
    a copy that had it right. Returns an error text, or None when done. Does not commit."""
    from datetime import datetime, timezone
    from services import duplicates
    from services.start_times import move_local
    try:
        when = datetime.fromisoformat(str(local or '').strip()[:16])
    except ValueError:
        return 'Give the date and time it started.'
    r = db.execute(f'SELECT id, startDate, startDateLocal, timezone, startLat, startLng, sportType, {_streams.sql()} FROM Activity WHERE id=?',
                   [act_id]).fetchone()
    if not r:
        return 'No such activity.'
    zone = _zone(r)
    utc = when.replace(tzinfo=zone).astimezone(timezone.utc)
    if future_start({'id': r['id'], 'startDate': utc.strftime('%Y-%m-%dT%H:%M:%S'), 'startDateLocal': None}):
        return "That's in the future too."
    from services.dates import EARLIEST_ACTIVITY
    if when.date() < EARLIEST_ACTIVITY:
        return f"That's before {EARLIEST_ACTIVITY.year} too."
    before = {'startDateLocal': r['startDateLocal'], 'startDate': r['startDate'], 'timezone': r['timezone']}
    move_local(db, act_id, r['startDateLocal'], when.strftime('%Y-%m-%dT%H:%M:%S'), utc.strftime('%Y-%m-%dT%H:%M:%S'), zone.key)
    db.execute("UPDATE Activity SET updatedAt=datetime('now') WHERE id=?", [act_id])
    if on_moved:
        now = db.execute('SELECT startDateLocal, startDate, timezone FROM Activity WHERE id=?', [act_id]).fetchone()
        on_moved(before, dict(now))
    res = duplicates.resolve(db, act_id)
    flag(db, (res or {}).get('kept', act_id))
    return None


def move_start(db, act_id, before):
    """Undo set_start: back to the start the file said (`before`: its startDateLocal, and its startDate and timezone when kept; an answer from
    before they were has only the local start, so the UTC one is worked out from the zone as set_start does). Does not commit."""
    from datetime import datetime, timezone
    from services.start_times import move_local
    r = db.execute(f'SELECT id, startDate, startDateLocal, timezone, startLat, startLng, sportType, {_streams.sql()} FROM Activity WHERE id=?',
                   [act_id]).fetchone()
    if not r or not before.get('startDateLocal'):
        return
    local = str(before['startDateLocal'])[:19]
    utc = before.get('startDate')
    zone = before.get('timezone') or r['timezone']
    if not utc:
        z = _zone(r)
        utc = datetime.fromisoformat(local).replace(tzinfo=z).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        zone = zone or z.key
    move_local(db, act_id, r['startDateLocal'], local, utc, zone)
    db.execute("UPDATE Activity SET updatedAt=datetime('now') WHERE id=?", [act_id])


def reason_groups(flag_reason):
    """The GROUPS keys of a stored flagReason, one per reason it gives, in its order; a reason no group knows (worded by an older version) is left
    out. Words that start with a space come after a figure, so are looked for anywhere; the rest begin the reason."""
    out = []
    for part in (flag_reason or '').split('; '):
        for key, words, _ in GROUPS:
            if words in part if words.startswith(' ') else part.startswith(words):
                if key not in out:
                    out.append(key)
                break
    return out


def group_counts(rows):
    """[(key, label, n)] for the reasons among the dashboard's flagged rows (flagged), in GROUPS order."""
    n = {}
    for r in rows:
        for k in r['groups']:
            n[k] = n.get(k, 0) + 1
    return [(k, label, n[k]) for k, _, label in GROUPS if k in n]


def strava_climb(row):
    """Strava's climb for an activity from a Strava export (kept in rawData at import), or None."""
    import json
    try:
        v = json.loads(row['rawData'] or '{}').get('stravaClimb')
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        return None
    return float(v) if isinstance(v, (int, float)) else None


def flagged(db, rider_id):
    """The rider's flagged activities of every sport, newest first. `isBlip`: a ride shorter than MIN_DIST_M, a start-stop by mistake, or a recording
    of any sport with nothing in it (EMPTY, or NOTHING: no distance and no time): the dashboard offers to delete them all. `groups`: what its reasons
    are (reason_groups), to pick every one with the same reason. `stravaClimb`: Strava's climb, when the activity came from a Strava export and Strava's differs from the one saved
    (offered in its place). `elapsedFix`: the elapsed time, when it can stand in for a broken moving time (elapsed_fix)."""
    from services.sports import is_ride, label
    out = []
    for r in db.execute(f'SELECT {COLS}, name, flagReason, rawData FROM Activity '
                        'WHERE riderId=? AND flagReason IS NOT NULL AND COALESCE(flagDismissed,0)=0 ORDER BY startDateLocal DESC', [rider_id]).fetchall():
        sc = strava_climb(r)
        d = {k: r[k] for k in r.keys() if k != 'rawData'}
        d['isRide'] = is_ride(r['sportType'])
        d['sportLabel'] = label(r['sportType'])
        d['isBlip'] = (bool(d['isRide'] and r['distance'] is not None and 0 < r['distance'] < MIN_DIST_M)
                       or EMPTY in (r['flagReason'] or '') or NOTHING in (r['flagReason'] or ''))
        d['groups'] = reason_groups(r['flagReason'])
        d['stravaClimb'] = sc if sc is not None and abs(sc - float(r['totalElevationGain'] or 0)) > 1 else None
        d['elapsedFix'] = elapsed_fix(r)
        d['future'] = bool(future_start(r))          # held back from friends' feeds until its date is fixed (routes/friends.feed)
        out.append(d)
    return out


def use_strava_climb(db, act_id, keep_as=None):
    """"Use Strava's climb" on a flagged activity: Strava's figure in place of the file's, and the altitude stream dropped when it can't be
    real (services/parser.altitude_broken), so no profile or segment climb is read from it (kept under the streams' `keep_as` key, for an
    undo, when given). Returns (before, after, dropped): the climb as it was and is, and whether the altitude went, for its history
    (services/checks/looks_wrong.use_strava_climb, which checks it again and rebuilds its efforts); None when there's no Strava figure. Does
    not commit."""
    import json
    from services.parser import altitude_broken
    r = db.execute(f'SELECT id, totalElevationGain, {_streams.sql()}, rawData FROM Activity WHERE id=?', [act_id]).fetchone()
    sc = strava_climb(r) if r else None
    if sc is None:
        return None
    try:
        streams = json.loads(r['streams'] or '{}')
    except ValueError:
        streams = {}
    dropped = bool(streams.get('altitude')) and altitude_broken(streams)
    if dropped:
        alt = streams.pop('altitude')
        if keep_as:
            streams[keep_as] = alt
        _streams.save(db, act_id, streams)
    db.execute("UPDATE Activity SET totalElevationGain=?, updatedAt=datetime('now') WHERE id=?", [sc, act_id])
    return {'totalElevationGain': r['totalElevationGain']}, {'totalElevationGain': sc}, dropped


def blip_ids(db, rider_id):
    return [f['id'] for f in flagged(db, rider_id) if f['isBlip']]
