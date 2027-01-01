"""The same ride recorded twice (e.g. phone app AND a Garmin head unit): find it, keep the better recording, park the other.

Parked rides are NOT deleted. They move to the ActivityDuplicate table (full row as JSON) and can be restored: swapped in as the main
ride, kept as a separate ride, or discarded for good. Keeping the parking lot outside Activity means every existing query (stats,
charts, badges, HA sensors, segments) keeps seeing exactly one ride, with no filtering to remember.

Matching is on the real instant (UTC), never on a local-time string: a phone GPX is UTC, Garmin gives local time, and comparing the raw
strings during British Summer Time is how a 1-hour gap hid the first duplicate ever seen here.
"""
import json
import logging
from datetime import datetime, timedelta, timezone
from services import tz
from services import batches, streams as _streams

log = logging.getLogger(__name__)
UTC = timezone.utc

OVERLAP_MIN = 0.60          # the two recordings must overlap for at least this share of the shorter one
DIST_TOL = 0.15             # ...and agree on distance within 15% (different devices measure a ride a little differently)
SEARCH_DAYS = 1
CHOSEN = 'You chose to use the other recording.'     # the reason on a copy the rider set aside (swap), which nothing puts back by itself


def ensure_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS ActivityDuplicate (
            id        TEXT PRIMARY KEY,                 -- the parked activity's own id
            primaryId TEXT NOT NULL,                    -- the ride kept in its place
            riderId   INTEGER,
            source    TEXT,                             -- source_label when it was set aside (display only)
            reason    TEXT,                             -- why it lost, shown to the user
            status    TEXT NOT NULL DEFAULT 'parked',   -- parked | kept_both
            rowJson   TEXT NOT NULL,                    -- the full Activity row but its streams
            parkedAt  TEXT DEFAULT (datetime('now')),
            streams   BLOB                              -- its streams, compressed (services/streams.apart): database step 5 adds it
        )''')
    cols = {r[1] for r in db.execute('PRAGMA table_info(ActivityDuplicate)').fetchall()}
    if 'bikeId' not in cols:                            # the gear chosen on the copy (chosen_gear), checked against the one kept (services/merged_gear.py)
        db.execute('ALTER TABLE ActivityDuplicate ADD COLUMN bikeId INTEGER')
        db.execute('ALTER TABLE ActivityDuplicate ADD COLUMN kitId INTEGER')
        db.execute('ALTER TABLE ActivityDuplicate ADD COLUMN gearChecked INTEGER')     # read no more: the answer is ActivityCheck's (merged_gear, step 48)
        chosen = lambda col: f"""CASE WHEN json_extract(rowJson, '$.{col}Auto') IS NOT NULL
                                          AND COALESCE(json_extract(rowJson, '$.{col}Id'), 0) = json_extract(rowJson, '$.{col}Auto') THEN NULL
                                     ELSE NULLIF(json_extract(rowJson, '$.{col}Id'), 0) END"""
        # chosen_gear for the copies already set aside, in SQL: a whole row each (streams and all) is too much to load into Python at start-up
        db.execute(f"UPDATE ActivityDuplicate SET bikeId = {chosen('bike')}, kitId = {chosen('kit')} WHERE status='parked' AND json_valid(rowJson)")
    if 'sportType' not in cols:                         # the copy's sport, checked against the one kept (services/merged_sport.py), read once from the row
        db.execute('ALTER TABLE ActivityDuplicate ADD COLUMN sportType TEXT')
        db.execute('ALTER TABLE ActivityDuplicate ADD COLUMN sportChecked INTEGER')    # read no more: the answer is ActivityCheck's (sport, step 48)
        db.execute("UPDATE ActivityDuplicate SET sportType = json_extract(rowJson, '$.sportType') WHERE status='parked' AND json_valid(rowJson)")
    # Everything but rowJson, by primaryId. The columns added since sit after rowJson (a whole activity, streams and all), so reading one from the
    # table reads every copy's streams too: 650 MB of them for the dashboard's counts of merged activities to check (merged_gear, merged_sport).
    db.execute('CREATE INDEX IF NOT EXISTS idx_actdup_cover ON ActivityDuplicate'
               '(primaryId, status, id, source, sportType, sportChecked, bikeId, kitId, gearChecked)')
    db.execute('DROP INDEX IF EXISTS idx_actdup_primary')      # the one above starts with primaryId too


# ---------- time + matching (pure) ----------
def instant(value):
    """A timezone-aware UTC datetime from an ISO string. Naive strings are the home timezone's local time (what Garmin gives us)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return (dt if dt.tzinfo else dt.replace(tzinfo=tz.zone())).astimezone(UTC)
    except (ValueError, OverflowError):            # OverflowError: the first or the last day there is, in another zone
        return None


def start_instant(row):
    """The real start of an activity row/dict (UTC), or None. Every path that knows it stores the UTC instant in startDate and the local time in
    startDateLocal (Garmin's startTimeGMT, FIT and Strava export times, a GPX with a 'Z', the phone app, manual entries), so startDate is the one
    to trust: Garmin's local time is the clock where the ride happened, which on a trip abroad is not the home zone (a Vancouver walk read as
    London time is 8 hours out and never overlaps its Strava copy). When the two are the same string it is a naive time saved in both (a file
    with no zone): read that as local in the zone kept with it, else the home zone, which is also what a UTC time means whenever the home zone is on UTC. Except from Garmin:
    startTimeGMT is always UTC, and Garmin puts that same time in startTimeLocal too when it had no zone for the activity (old uploads, phone
    apps), so a Garmin row's two equal strings are UTC (read as UK time, a summer ride sat an hour before its Strava copy and both were kept)."""
    keys = row.keys()
    utc = row['startDate'] if 'startDate' in keys else None
    local = row['startDateLocal'] if 'startDateLocal' in keys else None
    if utc and (str(utc)[:19] != str(local or '')[:19] or str(row['id'] if 'id' in keys else '').startswith('garmin_')):
        try:
            dt = datetime.fromisoformat(str(utc).replace('Z', '+00:00'))
            return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(UTC)
        except (ValueError, OverflowError):
            pass
    zone = tz.of(row) if local else None               # the zone the local time was kept in, rather than the home zone
    if zone:
        try:
            dt = datetime.fromisoformat(str(local).replace('Z', '+00:00'))
            return (dt if dt.tzinfo else dt.replace(tzinfo=zone)).astimezone(UTC)
        except (ValueError, OverflowError):
            pass
    return instant(local or utc)


def span(row):
    """(start, end) instants of an activity row/dict, or None if it has no usable start."""
    start = start_instant(row)
    if not start:
        return None
    secs = max(int(row['elapsedTime'] or 0), int(row['movingTime'] or 0))
    try:
        return start, start + timedelta(seconds=secs)
    except OverflowError:
        return None


FRAGMENT_SLACK_S = 120     # a fragment starts no earlier than this before the whole ride (and no later than its end)
FRAGMENT_MAX = 0.5          # ...lasts at most this share of it, and has at least this share of itself inside it
TRACK_AGREE_M = 1000        # two GPS tracks of one ride are this close at the same moment
OUT_OF_STEP_S = 60          # a track with more times than positions is compared where each position's moment is known this closely (_timed_track)
VIRTUAL_START_S = 600       # two virtual rides (a watch's "Indoor Cycling" and its Zwift copy) start this close...
VIRTUAL_LENGTH_TOL = 0.20   # ...and last this nearly as long, whatever distance each made up
SAME_START_S = 5            # two recordings that start this close are one activity, whatever distance each measured
CLOCK_STEP_S = 900          # a clock or time zone mistake moves a start by a whole number of quarter hours (Nepal's is 5:45)...
CLOCK_MAX_S = 14 * 3600     # ...14 hours at most...
CLOCK_SLACK_S = 60          # ...give or take a minute, and leaves the length as it was within this...
CLOCK_DIST_TOL = 0.01       # ...and the distance within 1%...
CLOCK_TRACK_M = 100         # ...and the track: the same file, on two services
SAME_POINTS = 20            # two tracks of this many points or more, every one the same, are one recording...
SAME_POINTS_S = 1800        # ...when they start this close: an app that wrote its own start time, minutes out (hours are clock_shift's)


def _get(row, key, default=None):
    return row[key] if key in row.keys() else default


def _virtual(row):
    return 'virtual' in str(_get(row, 'sportType') or '').lower()


def _secs(s):
    return (s[1] - s[0]).total_seconds()


def _haversine_m(p, q):
    from math import asin, cos, radians, sin, sqrt
    dlat, dlng = radians(q[0] - p[0]), radians(q[1] - p[1])
    h = sin(dlat / 2) ** 2 + cos(radians(p[0])) * cos(radians(q[0])) * sin(dlng / 2) ** 2
    return 2 * 6371000 * asin(min(1.0, sqrt(h)))


def _timed_track(row):
    """([seconds from the start], [[lat, lng]]) for the points with a position, or None when the row has no timed GPS track. A track stored
    before 0.7.7 with more times than positions (a record kept for each moment the device had no fix: services/parser.aligned_streams) no
    longer says which time each position had: the i-th was at one of time[i] .. time[i + the excess]. It is given the middle of those, and
    left out where they are more than OUT_OF_STEP_S apart: a few records out, nearly every position still compares; two hundred out (minutes
    with no fix in a lift), almost none do. Garmin's are put in step by reading the file again (services/garmin_changes._put_in_step)."""
    try:
        st = json.loads(row['streams']) if _get(row, 'streams') else {}
        t, ll = (st.get('time') or {}).get('data') or [], (st.get('latlng') or {}).get('data') or []
    except (ValueError, TypeError, AttributeError):
        return None
    k = len(t) - len(ll)
    if not t or not ll or k < 0:
        return None
    if k:
        if None in t:
            return None
        t = [(t[i] + t[i + k]) / 2 if t[i + k] - t[i] <= OUT_OF_STEP_S else None for i in range(len(ll))]
    pts = [(x, p) for x, p in zip(t, ll) if x is not None and p and p[0] is not None and p[1] is not None]
    return ([x for x, _ in pts], [p for _, p in pts]) if len(pts) > 1 else None


def _tracks_agree(part, whole, sp, sw, strict=False):
    """For a fragment with a GPS track inside a ride with one: True when, sampled at the same moments, the two are mostly in the same place. Two
    tracks of one ride are; a ride that only seems to contain another (a device left recording, paused, until the next day's ride) is not.
    True when either has no track to compare (a phone's speed-sensor recording, an indoor ride), unless strict: then only when both have one, or
    when a row was read without its streams (find_duplicates' first pass), which is asked again whole."""
    from bisect import bisect_left
    a, b = _timed_track(part), _timed_track(whole)
    if not a or not b:
        return not strict or 'streams' not in part.keys() or 'streams' not in whole.keys()
    off = (sp[0] - sw[0]).total_seconds()                # the fragment's second 0 is the whole ride's second `off`
    n = len(a[0])
    checked = agree = 0
    for i in sorted({round(k * (n - 1) / 8) for k in range(9)}):
        when = a[0][i] + off
        j = bisect_left(b[0], when)
        j = min((k for k in (j - 1, j) if 0 <= k < len(b[0])), key=lambda k: abs(b[0][k] - when))
        if abs(b[0][j] - when) > FRAGMENT_SLACK_S:
            continue                                     # the whole ride was paused then
        checked += 1
        agree += _haversine_m(a[1][i], b[1][j]) <= TRACK_AGREE_M
    return checked > 0 and agree * 2 >= checked


def is_manual(row):
    """Typed in by hand: Headwind's own manual entries ('man_' ids), and a Strava export's rows with no file (stored with source 'manual'). A ride
    timed on the phone has a 'man_' id too, which it keeps when its track arrives later: its source says it is the phone's recording from then on
    (services/late_track.py)."""
    if _get(row, 'source') == 'manual':
        return True
    return str(_get(row, 'id', '')).startswith('man_') and _get(row, 'source') not in ('ios', 'android', 'phone')


def _sport_family(row):
    from services.sports import coarse_sport, is_ride
    sport = _get(row, 'sportType')
    return 'ride' if is_ride(sport) else coarse_sport(sport)           # Strava's "Alpine Ski" and a watch's "Ski" are one sport


def _long_piece(part, whole, sp, sw):
    """For a piece lasting more than FRAGMENT_MAX of the activity it starts in: True when it lies wholly inside it, is the same sport, and either
    both have a GPS track and they agree (strictly: a track on only one side proves nothing at this length), or it is Zwift's recording inside
    a watch's indoor session with no track (a warm-up and a race in one session). A second Garmin recording of part of a day's ride ("Forest day 2",
    68% of it), a ski app's morning inside the watch's (its lifts left out)."""
    if sp[1] > sw[1] + timedelta(seconds=FRAGMENT_SLACK_S) or _sport_family(part) != _sport_family(whole):
        return False
    if _virtual(part) and _virtual(whole) and _gps_points(part) > 0 and 'streams' in whole.keys() and _gps_points(whole) == 0:
        return True
    return _tracks_agree(part, whole, sp, sw, strict=True)


def fragment_of(part, whole):
    """True if `part` is a piece of the ride `whole`: both rides, `part` starts during it (FRAGMENT_SLACK_S early at most), at least half of it
    lies inside it, it lasts at most half as long, and where both have a GPS track they were in the same place. A phone app with a Garmin speed
    sensor recorded bits of rides like this (0 m or only the wheel's distance, no GPS), often running on for a few minutes after the ride's
    own device was stopped; a Zwift session inside the watch's "Indoor Cycling" is one too. A longer piece, of any sport, only as _long_piece
    says. Never inside a manual entry: its elapsed time is whatever was typed (a 2.5 km top-up on Strava "lasting" 15 hours held that evening's
    24 km ride)."""
    from services.sports import is_ride
    if is_manual(whole):
        return False
    sp, sw = span(part), span(whole)
    if not sp or not sw or _secs(sw) <= 0:
        return False
    slack = timedelta(seconds=FRAGMENT_SLACK_S)
    if sp[0] < sw[0] - slack or sp[0] > sw[1]:
        return False
    if (min(sp[1], sw[1]) - max(sp[0], sw[0])).total_seconds() < FRAGMENT_MAX * _secs(sp):
        return False                                     # mostly before or after it (a short ride just after another): not a piece of it
    if _secs(sp) > FRAGMENT_MAX * _secs(sw):
        return _long_piece(part, whole, sp, sw)
    if not (is_ride(_get(part, 'sportType')) and is_ride(_get(whole, 'sportType'))):
        return False
    return _tracks_agree(part, whole, sp, sw)


def is_empty(row):
    """Nothing was recorded: a ride, run, walk or swim with no distance, no speed, no heart rate, no power and no GPS track (75 Garmin "Cycling"
    recordings put on Garmin, most beside a real ride). Never a manual entry, nor a sport with no distance to record (strength,
    yoga, Other). A row read without its streams counts as having no track, and is asked again whole (find_duplicates)."""
    from services.sanity import _family
    if is_manual(row) or not _get(row, 'sportType') or not _family(_get(row, 'sportType')):
        return False
    if any(float(_get(row, k) or 0) > 0 for k in ('distance', 'averageSpeed', 'maxSpeed', 'averageHeartrate', 'averageWatts')):
        return False
    return _gps_points(row) == 0


def _zone_known(row):
    """True when an activity's UTC start is known for sure: Garmin's startTimeGMT, or a UTC start saved apart from its local one (start_instant)."""
    utc, local = _get(row, 'startDate'), _get(row, 'startDateLocal')
    return str(_get(row, 'id', '')).startswith('garmin_') or bool(utc and str(utc)[:19] != str(local or '')[:19])


def _same_track(a, b):
    """True when two GPS tracks are one recording: sampled at the same second from each one's start, nearly every sample within CLOCK_TRACK_M.
    Two rides of one commute at one pace agree to TRACK_AGREE_M, not to this. True for a row read without its streams (find_duplicates' first
    pass), which is asked again whole; False when either has no timed track."""
    from bisect import bisect_left
    if 'streams' not in a.keys() or 'streams' not in b.keys():
        return True
    ta, tb = _timed_track(a), _timed_track(b)
    if not ta or not tb:
        return False
    n = len(ta[0])
    checked = agree = 0
    for i in sorted({round(k * (n - 1) / 8) for k in range(9)}):
        when = ta[0][i] - ta[0][0] + tb[0][0]
        j = bisect_left(tb[0], when)
        j = min((k for k in (j - 1, j) if 0 <= k < len(tb[0])), key=lambda k: abs(tb[0][k] - when))
        if abs(tb[0][j] - when) > CLOCK_SLACK_S:
            continue
        checked += 1
        agree += _haversine_m(ta[1][i], tb[1][j]) <= CLOCK_TRACK_M
    return checked >= 5 and agree >= 0.8 * checked


def clock_shift(a, b):
    """Seconds b's start is after a's, when the two are one recording with one start a whole number of quarter hours out (a time zone or summer
    time mistake, or RunKeeper's clock): the same distance within CLOCK_DIST_TOL, the same length within CLOCK_SLACK_S, and the same GPS track
    second for second (_same_track). Else None. Never for two Garmin recordings (startTimeGMT is the device's own UTC), nor for virtual rides
    (the app's clock, and a route that can be ridden twice in a day). "Lake loop" and its Strava copy, 10,800 m and 6,384 s each, an hour apart;
    RunKeeper runs on Strava, hours out from their Garmin copies. Not the 07:15 and 16:59 rides of one commute, at one pace."""
    sa, sb = span(a), span(b)
    if not sa or not sb or _virtual(a) or _virtual(b):
        return None
    if str(_get(a, 'id', '')).startswith('garmin_') and str(_get(b, 'id', '')).startswith('garmin_'):
        return None
    off = (sb[0] - sa[0]).total_seconds()
    steps = round(off / CLOCK_STEP_S)
    if steps == 0 or abs(off) > CLOCK_MAX_S + CLOCK_SLACK_S or abs(off - steps * CLOCK_STEP_S) > CLOCK_SLACK_S:
        return None
    da, db_ = float(_get(a, 'distance') or 0), float(_get(b, 'distance') or 0)
    la, lb = _secs(sa), _secs(sb)
    if da <= 0 or db_ <= 0 or abs(da - db_) > CLOCK_DIST_TOL * max(da, db_) or la <= 0 or lb <= 0 or abs(la - lb) > CLOCK_SLACK_S:
        return None
    return steps * CLOCK_STEP_S if _same_track(a, b) else None


def _same_points(a, b, sa, sb):
    """True when two GPS tracks are the same points, one for one: a copy that an app saved with its own start time, minutes out, and its own
    distance. No two sessions give the same positions to the last digit, so the sport and the distance don't matter. They start within
    SAME_POINTS_S and are as long as each other (CLOCK_SLACK_S). True for a row read without its streams (find_duplicates' first pass)."""
    if abs((sa[0] - sb[0]).total_seconds()) > SAME_POINTS_S or abs(_secs(sa) - _secs(sb)) > CLOCK_SLACK_S or _secs(sa) <= 0:
        return False
    if 'streams' not in a.keys() or 'streams' not in b.keys():
        return True
    ta, tb = _timed_track(a), _timed_track(b)
    return bool(ta and tb and len(ta[1]) >= SAME_POINTS and ta[1] == tb[1] and len({tuple(p) for p in ta[1]}) >= SAME_POINTS / 2)


def _recorded_twice(a, b, sa, sb):
    """True for two whole recordings of one session that measured very different distances (a ski day: one counts lifts that the other leaves
    out): the same sport, OVERLAP_MIN of the longer one recorded at the same time as the other, and in the same place at the same moments
    (_tracks_agree, both with a track). Nobody is on two ski days at once."""
    both = (min(sa[1], sb[1]) - max(sa[0], sb[0])).total_seconds()
    if both <= 0 or both < OVERLAP_MIN * max(_secs(sa), _secs(sb)) or _sport_family(a) != _sport_family(b):
        return False
    return _tracks_agree(a, b, sa, sb, strict=True) and _tracks_agree(b, a, sb, sa, strict=True)


def same_ride(a, b, fragments=True):
    """True if two activity rows are probably one ride captured by two devices. fragments=False leaves out fragment_of."""
    sa, sb = span(a), span(b)
    if not sa or not sb:
        return False
    for e, se, so in ((a, sa, sb), (b, sb, sa)) if fragments else ():
        if is_empty(e) and (so[0] <= se[0] <= so[1] if _secs(se) <= 0       # nothing recorded: the same activity as one it mostly overlaps
                            else (min(se[1], so[1]) - max(se[0], so[0])).total_seconds() >= OVERLAP_MIN * _secs(se)):
            return True
    if fragments and (fragment_of(a, b) or fragment_of(b, a)):          # a piece of the other: distance and start can't agree, and needn't
        return True
    if _virtual(a) and _virtual(b):                     # a watch's indoor ride and Zwift's: each makes up its own distance, so only time counts
        la, lb = _secs(sa), _secs(sb)
        return (abs((sa[0] - sb[0]).total_seconds()) <= VIRTUAL_START_S and la > 0 and lb > 0
                and abs(la - lb) <= VIRTUAL_LENGTH_TOL * max(la, lb))
    if (not _virtual(a) and not _virtual(b) and abs((sa[0] - sb[0]).total_seconds()) <= SAME_START_S
            and _secs(sa) > 0 and _secs(sb) > 0):         # started the same second: one activity, however far apart the distances (GPS drift, lifts)
        return True
    if clock_shift(a, b) or _same_points(a, b, sa, sb) or _recorded_twice(a, b, sa, sb):
        return True
    overlap = (min(sa[1], sb[1]) - max(sa[0], sb[0])).total_seconds()
    shorter = min((sa[1] - sa[0]).total_seconds(), (sb[1] - sb[0]).total_seconds())
    da, db_ = float(a['distance'] or 0), float(b['distance'] or 0)
    if da > 0 and db_ > 0 and abs(da - db_) > DIST_TOL * max(da, db_):
        return False
    if da <= 0 or db_ <= 0:                             # no distance to compare (indoor / no GPS): demand an almost identical start and length
        la, lb = (sa[1] - sa[0]).total_seconds(), (sb[1] - sb[0]).total_seconds()
        return abs((sa[0] - sb[0]).total_seconds()) <= 120 and la > 0 and lb > 0 and abs(la - lb) <= 0.2 * max(la, lb)
    if shorter <= 0:                                    # no durations at all: fall back to "started within a minute"
        return abs((sa[0] - sb[0]).total_seconds()) <= 60 and da > 0 and db_ > 0
    return overlap >= OVERLAP_MIN * shorter


# Names nobody chose: what Strava ("Morning Ride", "Lunch Weight Training"), Garmin ("London Cycling", "Indoor Rowing") and the importers
# ("Imported Ride", "Ride Activity", "Garmin Activity") give an activity on their own, and Headwind's own "Morning walk" label.
_PARTS_OF_DAY = {'morning', 'lunch', 'afternoon', 'evening', 'night'}
_STRAVA_SPORTS = {'ride', 'run', 'walk', 'hike', 'swim', 'workout', 'training', 'yoga', 'pilates', 'row', 'ski', 'skate', 'paddling', 'climbing',
                  'stepper', 'stair-stepper', 'elliptical', 'kayaking', 'canoeing', 'surfing', 'golf', 'crossfit', 'activity'}
_GARMIN_SPORTS = {'cycling', 'biking', 'e-bike', 'running', 'walking', 'hiking', 'swimming', 'strength', 'cardio', 'yoga', 'pilates', 'rowing',
                  'elliptical', 'stepper', 'hiit', 'breathwork', 'multisport', 'kayaking', 'paddling', 'climbing', 'skiing', 'snowboarding', 'training',
                  'activity'}
_BARE_SPORTS = {'ride', 'run', 'walk', 'hike', 'swim', 'workout', 'virtualride', 'new ride', 'imported ride'}


def default_name(name):
    """True if an activity's name is one a device, a service or an importer made up, not one the user chose."""
    n = ' '.join(str(name or '').lower().split())
    if not n or n in _BARE_SPORTS:
        return True
    words = n.split(' ')
    if words[0] in _PARTS_OF_DAY and 2 <= len(words) <= 5 and words[-1] in _STRAVA_SPORTS:
        return True
    return len(words) <= 5 and words[-1] in _GARMIN_SPORTS          # "<where> <sport>", or the sport alone


def _name_rank(name):
    """2 = a name someone chose, 1 = a made-up one, 0 = none at all."""
    return 0 if not str(name or '').strip() else (1 if default_name(name) else 2)


def _take_better_name(db, primary_id, kept_name, other_name):
    """Give the kept activity the other copy's name if that one ranks higher ("Box Hill loop" on the phone copy beats Garmin's "London Cycling").
    True if it changed. Does not commit."""
    if _name_rank(other_name) <= _name_rank(kept_name):
        return False
    db.execute('UPDATE Activity SET name=? WHERE id=?', [other_name, primary_id])
    return True


def chosen_gear(row):
    """(bikeId, kitId) an activity was put on by the rider, the phone, a file upload or a Strava export: not the default it was given (gear._auto),
    which says nothing about what was used. What a copy set aside is checked by against the activity kept (services/merged_gear.py)."""
    from services.gear import _auto
    keys = row.keys()
    pick = lambda col: row[col + 'Id'] if col + 'Id' in keys and row[col + 'Id'] and not _auto(row[col + 'Id'], _get(row, col + 'Auto')) else None
    return pick('bike'), pick('kit')


def source_label(row):
    """Where a recording came from, in words. The apps send the same for the iPhone and the Watch, so the two can't be told apart."""
    rid, source = str(row['id']), _get(row, 'source')
    if rid.startswith('garmin_'):
        return 'Garmin'
    if str(_get(row, 'clientId') or '').startswith('ah_'):
        return 'Apple Health'
    if is_manual(row):
        return 'Manual entry'
    return {'ios': 'iPhone or Apple Watch', 'android': 'Android phone', 'phone': 'Phone'}.get(source) or ('Strava' if rid.isdigit() else 'File')


def quality(row):
    """(score, reasons) for how much a recording is worth keeping. Higher wins; a tie keeps the one already stored."""
    s, why = 0, []
    rid = str(row['id'])
    manual = is_manual(row)
    if rid.startswith('garmin_'):
        s += 40; why.append('recorded on a Garmin device')
    if manual:
        s -= 50; why.append('no GPS track' if source_label(row) == 'Apple Health' else 'typed in by hand')
    if row['averageHeartrate']:
        s += 20; why.append('has heart rate')
    if row['averageWatts']:
        s += 10; why.append('has power')
    if row['averageCadence']:
        s += 5; why.append('has cadence')
    pts, alt = 0, False
    try:
        st = json.loads(row['streams']) if row['streams'] else {}
        pts = len((st.get('latlng') or {}).get('data') or [])
        alt = any(a is not None for a in (st.get('altitude') or {}).get('data') or [])
    except (ValueError, TypeError, AttributeError):
        pass
    s += min(10, pts // 500)
    if pts == 0 and not manual:
        s -= 5; why.append('no GPS track')
    if alt:                                             # an old Garmin copy of a run kept no elevation; the file re-uploaded later did
        s += 3; why.append('has elevation')
    return s, why


def _gps_points(row):
    try:
        return len(((json.loads(_get(row, 'streams')) if _get(row, 'streams') else {}).get('latlng') or {}).get('data') or [])
    except (ValueError, TypeError, AttributeError):
        return 0


def _whole_beats_fragment(existing, new):
    """(whole, fragment, reason) when one is a fragment of the other (fragment_of) with no GPS track, or well short of its distance (more than
    DIST_TOL): the whole ride is kept whatever recorded the piece, or the totals would lose the rest of the ride. None otherwise: two recordings
    of the same distance (a ride inside one whose stops ran its time on) and the better recording wins as usual. (Zwift inside a watch's
    indoor ride is settled before this, by _app_beats_watch.)"""
    for part, whole in ((new, existing), (existing, new)):
        if not fragment_of(part, whole):
            continue
        dp, dw = float(part['distance'] or 0), float(whole['distance'] or 0)
        no_gps, short = _gps_points(part) == 0, dw > 0 and dp < (1 - DIST_TOL) * dw
        if no_gps or short:
            mins = max(1, round(_secs(span(part)) / 60))
            what = 'with no GPS track' if no_gps else f'with {round(100 * dp / dw)}% of its distance'
            reason = (f'Kept the whole activity: the other recording is only a {mins}-minute piece of it, {what} (from a phone app or sensor '
                      'that recorded a part of it, or from a device that stopped too early).')
            if _gps_points(whole) == 0 and not no_gps:  # the totals need the whole ride, but the map, profile and segments are on the piece
                reason += (' This activity has no GPS track, but the piece has one. Thus the map, elevation profile and segment efforts are on '
                           'the other recording. You can view that recording. If the track is more important to you than correct totals, keep '
                           'the two recordings.')
            return whole, part, reason
    return None


def _app_beats_watch(existing, new):
    """(app copy, watch copy, reason) for two virtual rides where one has the app's route (Zwift's track) and the other has none (a watch's
    "Indoor Cycling"): the app's recording is kept, whatever the watch scores, unless it has no distance or no length. A Zwift ride inside a
    longer watch session (a warm-up, then a race) is kept too; the watch session goes. None for any other pair."""
    for app, watch in ((new, existing), (existing, new)):
        s = span(app)
        if (_virtual(app) and _virtual(watch) and _gps_points(app) > 0 and _gps_points(watch) == 0
                and float(app['distance'] or 0) > 0 and s and _secs(s) > 0):
            return app, watch, ('Kept the recording from Zwift (or a different app), because it has the route and the distance from the app. A '
                                'watch calculates the distance of an indoor ride or a treadmill run in a different way.')
    return None


def _tie_break(a, b):
    """(winner, loser, why) for two recordings of equal quality, the same whichever was saved first, so an upgraded database and a fresh import
    of the same activities keep the same one: the longer distance (what the totals count; the shorter one usually missed part of the ride, and
    distance is the figure an upstream database and a Strava export agree on), then the more GPS points, then the earlier upload (the lower id:
    the original, not a copy uploaded again)."""
    da, db_ = round(float(a['distance'] or 0)), round(float(b['distance'] or 0))
    if da != db_:
        return (a, b, 'the longer of the two') if da > db_ else (b, a, 'the longer of the two')
    pa, pb = _gps_points(a), _gps_points(b)
    if pa != pb:
        return (a, b, 'the more detailed track') if pa > pb else (b, a, 'the more detailed track')
    ia, ib = str(a['id']), str(b['id'])
    older = (len(ia), ia) < (len(ib), ib) if ia.isdigit() and ib.isdigit() else ia < ib
    return (a, b, 'the first one uploaded') if older else (b, a, 'the first one uploaded')


def _real_beats_empty(existing, new):
    """(real, empty, reason) when one of the two recorded nothing (is_empty), else None."""
    for real, empty in ((existing, new), (new, existing)):
        if is_empty(empty) and not is_empty(real):
            return real, empty, ('Kept the ' + source_label(real) + ' recording: the other recording has no data (no distance, speed, heart '
                                                                    'rate, power or GPS track).')
    return None


def _looks_wrong(row):
    """sanity.reasons for the figures the totals count (distance, time, average speed, climb, the start), [] once the rider has said it is
    right. A top-speed spike is left out (one bad GPS point, which both copies often have: Strava's of that walk said 115 km/h), and so are
    heart-rate and calorie faults: none of them makes the distance wrong, and a Garmin with a flaky strap still has the better track."""
    from services import sanity
    if _get(row, 'flagDismissed'):
        return []
    cols = [c.strip() for c in sanity.COLS.split(',')]
    r = {c: _get(row, c) for c in cols if c != 'startLat'}  # emptiness is _real_beats_empty's
    r.update(maxSpeed=None, averageHeartrate=None, maxHeartrate=None, calories=None)
    return sanity.reasons(r)


def _sane_beats_wrong(existing, new):
    """(sane, wrong, reason) when one copy's figures are impossible (_looks_wrong) and the other's aren't, whatever recorded them: a Garmin walk
    whose GPS made 1.7 km into 31 km (33 km/h on foot) loses to Strava's 1.7 km. None when both pass or both fail."""
    for sane, wrong in ((existing, new), (new, existing)):
        bad = _looks_wrong(wrong)
        if bad and not _looks_wrong(sane):
            other = 'other' if source_label(wrong) == source_label(sane) else source_label(wrong)
            return sane, wrong, ('Kept the ' + source_label(sane) + ' recording: the ' + other + ' one looks wrong (' + '; '.join(bad) + ').')
    return None


def pick_winner(existing, new):
    """Returns (winner, loser, reason_text). A tie in quality is broken by _tie_break, not by which came first."""
    piece = (_real_beats_empty(existing, new) or _sane_beats_wrong(existing, new) or _app_beats_watch(existing, new)
             or _whole_beats_fragment(existing, new))
    if piece:
        return piece
    se, we = quality(existing)
    sn, wn = quality(new)
    if sn != se:
        winner, loser, why = (new, existing, wn) if sn > se else (existing, new, we)
    else:
        winner, loser, tie = _tie_break(existing, new)
        why = (we if winner is existing else wn) + [tie]
    reason = 'Kept the ' + source_label(winner) + ' recording (' + ', '.join(why) + ').'
    return winner, loser, reason


# ---------- database ----------
def _kept_both_partners(db, act_id):
    rows = db.execute("SELECT id, primaryId FROM ActivityDuplicate WHERE status='kept_both' AND (id=? OR primaryId=?)", [act_id, act_id]).fetchall()
    return {r['id'] for r in rows} | {r['primaryId'] for r in rows}


# What same_ride reads, but for the streams, which only _tracks_agree and is_empty need
_MATCH_COLUMNS = ('id, startDate, startDateLocal, elapsedTime, movingTime, distance, sportType, source, averageSpeed, maxSpeed, averageHeartrate, '
                  'averageWatts')


def find_duplicates(db, row, exclude_ids=(), fragments=True):
    """Other activities by the same rider that look like the same ride (fragments: see same_ride), as full rows. The days around it are read
    without their streams first: with no track, same_ride can only say yes more often (_tracks_agree passes), so a row it turns down then is
    turned down for good, and only the rest are read whole and asked again."""
    s = span(row)
    if not s:
        return []
    day = s[0].astimezone(tz.zone()).date()
    lo, hi = (day - timedelta(days=SEARCH_DAYS)).isoformat(), (day + timedelta(days=SEARCH_DAYS + 2)).isoformat()
    # a plain range on startDateLocal, so the (riderId, startDateLocal) index narrows it by date: the start day is lo to the day before hi
    cands = db.execute(f'SELECT {_MATCH_COLUMNS} FROM Activity WHERE riderId=? AND startDateLocal >= ? AND startDateLocal < ? AND id<>?',
                       [row['riderId'], lo, hi, row['id']]).fetchall()
    skip = set(exclude_ids) | _kept_both_partners(db, row['id'])
    found = []
    from services import crop
    row = crop.as_recorded(db, row)                      # one cropped here is still the recording it was
    for c in cands:
        if c['id'] in skip or not same_ride(row, crop.as_recorded(db, c), fragments):
            continue
        full = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [c['id']]).fetchone()
        if full and same_ride(row, crop.as_recorded(db, full), fragments):
            found.append(full)
    return found


def _drop_derived(db, act_id):
    from services.segments import _refresh_prs
    seg_ids = [r[0] for r in db.execute('SELECT DISTINCT segmentId FROM SegmentEffort WHERE activityId=?', [act_id])]
    db.execute('DELETE FROM SegmentEffort WHERE activityId=?', [act_id])
    from services import best_efforts
    best_efforts.delete_for(db, 'activityId=?', [act_id])
    db.execute('DELETE FROM SportEffort WHERE activityId=?', [act_id])
    return seg_ids


def rebuild_derived(db, act_id):
    """Best efforts + segment efforts + PRs for one activity (after it has been restored as the main recording). A run, walk, ... gets its own
    (run best times, run segments) instead."""
    from services.best_efforts import save_best_efforts
    from services.segments import scan_activity_against_segments, _refresh_prs
    from services.sports import is_ride
    row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row:
        return
    if not is_ride(row['sportType']):
        from services import workouts
        workouts.refresh_derived(db, act_id)
        return
    seg_ids = _drop_derived(db, act_id)
    save_best_efforts(db, row['id'], row['startDateLocal'], row['streams'])
    segments = db.execute('SELECT * FROM Segment').fetchall()
    if segments:
        scan_activity_against_segments(db, row, segments)
        seg_ids = list({*seg_ids, *[s['id'] for s in segments]})
    for sid in seg_ids:
        _refresh_prs(db, sid)


def park(db, loser_id, primary_id, reason):
    """Move an activity out of Activity into ActivityDuplicate. Does not commit."""
    from services.segments import _refresh_prs
    row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [loser_id]).fetchone()
    if not row:
        return False
    ensure_schema(db)
    winner = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [primary_id]).fetchone()
    if winner:                                          # never lose something the user typed / chose on the ride that is being parked
        from services.sports import is_ride
        for col in ('notes', 'description') + (('bikeId',) if is_ride(winner['sportType']) else ('kitId',)):      # a ride has a bike, the rest kit
            if col in row.keys() and col in winner.keys() and row[col] and not winner[col]:
                db.execute(f'UPDATE Activity SET {col}=? WHERE id=?', [row[col], primary_id])
                from services.gear import BY_HAND
                auto = col[:-2] + 'Auto'
                if col in ('bikeId', 'kitId') and _get(row, auto) == BY_HAND:
                    db.execute(f'UPDATE Activity SET {auto}=? WHERE id=?', [BY_HAND, primary_id])
        if 'commute' in row.keys() and row['commute'] is not None and winner['commute'] is None:
            db.execute('UPDATE Activity SET commute=? WHERE id=?', [row['commute'], primary_id])
            from services import gear
            gear.regear(db, primary_id)
        _take_better_name(db, primary_id, winner['name'], row['name'])
        from services import photos
        photos.move(db, loser_id, primary_id)
    db.execute('INSERT OR REPLACE INTO ActivityDuplicate (id, primaryId, riderId, source, reason, status, rowJson, streams, bikeId, kitId, sportType) '
               'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
               [loser_id, primary_id, row['riderId'], source_label(row), reason, 'parked', *_streams.apart(row), *chosen_gear(row), row['sportType']])
    # Copies set aside under this one now hang off the one kept: a copy set aside under a copy that is itself set aside was lost to everything
    # that follows primaryId to a live activity (the Strava bike or shoes of the copy, services/strava_gear._rides)
    moved = [r[0] for r in db.execute("SELECT id FROM ActivityDuplicate WHERE primaryId=? AND status='parked' AND id<>?", [loser_id, primary_id])]
    db.execute("UPDATE ActivityDuplicate SET primaryId=? WHERE primaryId=? AND status='parked' AND id<>?", [primary_id, loser_id, primary_id])
    seg_ids = _drop_derived(db, loser_id)
    db.execute('DELETE FROM Activity WHERE id=?', [loser_id])
    for sid in seg_ids:
        _refresh_prs(db, sid)
    log.warning('Duplicate ride: parked %s, kept %s (%s)', loser_id, primary_id, reason)
    # ...but only those that are the same ride as the one kept: a Zwift race set aside behind the watch session that held it and its warm-up
    # is not the warm-up, kept in the session's place
    for back_id, name in recheck_parked(db, primary_id, only=moved):
        log.warning('Duplicate ride: %s (%s), set aside behind %s, is not the same ride as %s: back as its own', back_id, name, loser_id, primary_id)
    return True


def _cropped_wins(db, existing, new):
    """pick_winner's answer when the athlete cropped one of the two here (services/crop.py): that one stays, or None."""
    from services import crop
    a, b = bool(crop.first(db, existing['id'])), bool(crop.first(db, new['id']))
    if a == b:
        return None
    winner, loser = (existing, new) if a else (new, existing)
    return winner, loser, 'Kept the ' + source_label(winner) + ' recording, because you cropped it here.'


def resolve(db, new_id):
    """Call after a ride (and its best efforts / segments) has been stored. If it duplicates an existing ride, keeps the better recording
    and parks the other. Returns {'kept': id, 'parked': id, 'reason': text} or None. Does not commit."""
    ensure_schema(db)
    db.execute("DELETE FROM ActivityDuplicate WHERE id=? AND status='deleted'", [new_id])     # brought back on purpose
    new = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [new_id]).fetchone()
    if not new:
        return None
    dups = find_duplicates(db, new)
    if not dups:
        return None
    current = new
    result = None
    for other in dups:                                  # normally exactly one
        winner, loser, reason = _cropped_wins(db, other, current) or pick_winner(other, current)
        take_start = clock_shift(winner, loser) and not _zone_known(winner) and _zone_known(loser)
        if take_start:
            reason += (' Its start time was wrong because of the time zone or the clock. It now has the start time of the other recording, which '
                       'has a known time zone.')
        if not park(db, loser['id'], winner['id'], reason):
            continue
        if take_start:
            from services.start_times import move_local
            kept_zone = {'zone': loser['timezone']} if 'timezone' in loser.keys() and loser['timezone'] else {}     # else move_local finds it
            move_local(db, winner['id'], winner['startDateLocal'], loser['startDateLocal'], loser['startDate'], **kept_zone)
        result = {'kept': winner['id'], 'parked': loser['id'], 'reason': reason}
        if loser['id'] == current['id']:
            break                                       # the new ride lost; nothing more to compare
        current = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [winner['id']]).fetchone() or current
    if result and result['kept'] == new_id:
        rebuild_derived(db, new_id)                     # it displaced an older row that had its own derived data
    return result


def exists_anywhere(db, act_id):
    """True if the id is a live activity OR one parked as a duplicate, so a re-sync never re-adds a ride the user already resolved.
    (Deleted rides are tombstones, see is_deleted: a file you upload yourself may bring a deleted ride back, an automatic sync may not.)"""
    ensure_schema(db)
    return bool(db.execute("SELECT 1 FROM Activity WHERE id=? UNION SELECT 1 FROM ActivityDuplicate WHERE id=? AND status<>'deleted'", [act_id, act_id]).fetchone())


def is_deleted(db, act_id):
    ensure_schema(db)
    return bool(db.execute("SELECT 1 FROM ActivityDuplicate WHERE id=? AND status='deleted'", [act_id]).fetchone())


def tombstone(db, act_id, rider_id):
    """Remember that the user doesn't want this activity (only the id, none of its data): one left out on To review. One deleted here goes in
    the bin instead (services/recently_deleted.put), whole, and is cut down to this after its days there. Does not commit."""
    ensure_schema(db)
    db.execute("INSERT OR REPLACE INTO ActivityDuplicate (id, primaryId, riderId, source, reason, status, rowJson) VALUES (?,?,?,?,?,?,?)",
               [act_id, '', rider_id, 'deleted', 'deleted by you', 'deleted', '{}'])


def _overlap_s(a, b):
    sa, sb = span(a), span(b)
    return (min(sa[1], sb[1]) - max(sa[0], sb[0])).total_seconds() if sa and sb else 0


def _match_for(db, row, exclude_ids=()):
    """The live activity a copy set aside is the same ride as (same_ride), the one it overlaps most when there are several, or None."""
    cands = find_duplicates(db, row, exclude_ids)
    return max(cands, key=lambda c: _overlap_s(row, c)) if cands else None


def settle_parked(db, act_id, by_garmin=False):
    """Before an activity is deleted: the copies set aside behind it, which nothing would show any more. One that is the same ride as another live
    activity moves behind that one. Otherwise, when the activity was deleted in Garmin (by_garmin: only Garmin's record went, not the session), the
    copy comes back as its own activity, as an import of it alone would have saved it; when the rider deleted it, the copy stays set aside behind
    it and goes in the bin with it (services/recently_deleted.py): restored with it, or discarded when the bin is emptied (its id stays remembered,
    so no sync brings it back). Returns the id now standing for the session when one does (where the photos can go), else None. Does not commit."""
    ensure_schema(db)
    stands = None
    for d in db.execute("SELECT id, rowJson, streams FROM ActivityDuplicate WHERE primaryId=? AND status='parked' AND id<>? ORDER BY parkedAt",
                        [act_id, act_id]).fetchall():
        try:
            row = _streams.together(d['rowJson'], d['streams'])
        except (TypeError, ValueError):
            row = {}
        other = _match_for(db, row, (act_id,)) if row else None
        if other:
            db.execute('UPDATE ActivityDuplicate SET primaryId=? WHERE id=?', [other['id'], d['id']])
            log.warning('Delete of %s: its copy %s moved behind %s, the same ride', act_id, d['id'], other['id'])
            stands = stands or other['id']
        elif by_garmin and row:
            _restore(db, d['id'])
            db.execute('DELETE FROM ActivityDuplicate WHERE id=?', [d['id']])
            rebuild_derived(db, d['id'])
            log.warning('Delete of %s (deleted in Garmin): its copy %s is back as its own activity', act_id, d['id'])
            stands = stands or d['id']
        else:
            log.warning('Delete of %s: its copy %s goes in the bin with it', act_id, d['id'])
    return stands


def delete_activity(db, act_id, by_garmin=False, how=None):
    """The one place a ride is deleted (web button, phone app, deleted in Garmin): derived data, the copies set aside behind it (settle_parked),
    then into the bin, whole, with its photos (services/recently_deleted.py); its id is remembered as deleted from then on. by_garmin: deleted
    because Garmin deleted it, so its photos go to the copy that now stands for the session. An activity kept apart from this one ('kept_both')
    still points at it, so the pair stays apart if it is restored. how: how it was deleted, for the bin's list (recently_deleted.HOW); 'garmin'
    when by_garmin, else 'page'. Does not commit."""
    from services.segments import _refresh_prs
    from services import recently_deleted
    row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row:
        return False
    stands = settle_parked(db, act_id, by_garmin)
    seg_ids = _drop_derived(db, act_id)
    db.execute('DELETE FROM Activity WHERE id=?', [act_id])
    if by_garmin and stands:
        from services import photos
        photos.move(db, act_id, stands)                 # most came from the copy set aside behind it, when it was merged
    db.execute('UPDATE ActivitySensor SET activityKind=NULL, activityId=NULL WHERE activityId=?', [act_id])      # the phone's sensor recording stays, waiting for another ride
    for sid in seg_ids:
        _refresh_prs(db, sid)
    recently_deleted.put(db, row, how or ('garmin' if by_garmin else 'page'))
    return True


def parked_for(db, primary_id):
    """The copies set aside behind this activity, their rowJson without the streams (parked_row has those)."""
    ensure_schema(db)
    return db.execute("SELECT id, source, reason, status, parkedAt, rowJson FROM ActivityDuplicate WHERE primaryId=? AND status='parked' ORDER BY parkedAt", [primary_id]).fetchall()


def parked_row(db, dup_id):
    """A copy's whole row as a dict, streams and all: {} for one discarded or not there. Raises ValueError for rowJson that isn't JSON."""
    d = db.execute('SELECT rowJson, streams FROM ActivityDuplicate WHERE id=?', [dup_id]).fetchone()
    return _streams.together(d['rowJson'], d['streams']) if d else {}


def _insert_row(db, row):
    """A whole activity kept as a dict (a parked copy's rowJson) back into Activity, its streams into ActivityStream. A column it has that Activity
    no longer does is left out."""
    row, streams = _streams.split(row)
    have = {r[1] for r in db.execute('PRAGMA table_info(Activity)')}
    cols = [c for c in row if c in have]
    db.execute(f"INSERT OR REPLACE INTO Activity ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
    _streams.save(db, row['id'], streams)


def _restore(db, dup_id):
    d = db.execute('SELECT * FROM ActivityDuplicate WHERE id=?', [dup_id]).fetchone()
    if not d:
        return None, None
    row = _streams.together(d['rowJson'], d['streams'])
    if not row:                                         # discarded: the data is gone
        return None, None
    _insert_row(db, row)
    return d, row


def swap(db, dup_id, reason=CHOSEN):
    """Make the parked recording the main one; the current main one is parked in its place, with reason (the rider's choice, unless a repair
    decided it: repair_app_routes). Returns the new main id (or None)."""
    d = db.execute('SELECT * FROM ActivityDuplicate WHERE id=?', [dup_id]).fetchone()
    if not d or d['status'] != 'parked':
        return None
    old_primary = d['primaryId']
    row = _streams.together(d['rowJson'], d['streams'])
    if not row:
        return None
    db.execute('DELETE FROM ActivityDuplicate WHERE id=?', [dup_id])
    _insert_row(db, row)                                # live first: park() hands the bike, kit, commute, notes and photos to the one kept
    if db.execute('SELECT 1 FROM Activity WHERE id=?', [old_primary]).fetchone():
        park(db, old_primary, dup_id, reason)
    others = db.execute("SELECT id FROM ActivityDuplicate WHERE primaryId=? AND id<>?", [old_primary, old_primary]).fetchall()
    for o in others:                                    # anything else parked under the old main now hangs off the new one
        db.execute('UPDATE ActivityDuplicate SET primaryId=? WHERE id=?', [dup_id, o['id']])
    rebuild_derived(db, dup_id)
    return dup_id


def keep_both(db, dup_id):
    """Restore the parked ride as its own ride and remember never to merge this pair again."""
    d, _ = _restore(db, dup_id)
    if not d:
        return None
    db.execute("UPDATE ActivityDuplicate SET status='kept_both', streams=NULL WHERE id=?", [dup_id])     # live: its streams are its own now
    rebuild_derived(db, dup_id)
    return dup_id


def recheck_parked(db, primary_id, only=None):
    """After an activity's times or distance change (an import's figures taken on To review, reimport.resolve): every copy set aside
    behind it is checked against it again, and one that is no longer the same ride comes back as its own activity, as an import of both would
    have kept it. Strava's elapsed time for a ride trimmed on Strava, say, takes away the hour a device ran on that held the next ride. A copy
    the rider set aside (CHOSEN) stays where it is. only: just these copies (the ones park has just moved behind it). Returns [(id, name)]
    brought back. Does not commit."""
    kept = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [primary_id]).fetchone()
    if not kept or only is not None and not only:
        return []
    from services import crop
    kept = crop.as_recorded(db, kept)
    back = []
    for d in db.execute("SELECT id, reason, rowJson, streams FROM ActivityDuplicate WHERE primaryId=? AND status='parked'", [primary_id]).fetchall():
        if d['reason'] == CHOSEN or only is not None and d['id'] not in only:
            continue
        try:
            row = _streams.together(d['rowJson'], d['streams'])
        except (TypeError, ValueError):
            continue
        if not row or not span(row) or same_ride(row, kept) or same_ride(row, {**dict(kept), 'sportType': row.get('sportType')}):
            continue                                    # (a row with no start can't be checked: it stays. Nor is a sport that the athlete
                                                        # changed since a reason to part them: the copy keeps the one it was recorded with)
        _restore(db, d['id'])
        db.execute('DELETE FROM ActivityDuplicate WHERE id=?', [d['id']])     # never a duplicate after all: as if both had been imported
        rebuild_derived(db, d['id'])
        back.append((d['id'], row.get('name')))
    if back:
        rebuild_derived(db, primary_id)                 # PRs are worked out across both again
    return back


def discard(db, dup_id):
    """Delete a parked recording for good. Its id stays remembered (so a Garmin re-sync does not bring it back)."""
    n = db.execute("UPDATE ActivityDuplicate SET rowJson='{}', streams=NULL, status='discarded' WHERE id=? AND status='parked'", [dup_id]).rowcount
    return bool(n)


def recover_names(db):
    """Run once (Settings.dupNameFixDone): before park() looked at names, a merge kept the kept recording's own name even when it was made up
    (Garmin's "London Cycling") and the copy set aside had one the user chose. That copy is still whole in rowJson, so its name is taken back by
    the same rule. Discarded copies have no data left; friends' activities are left alone. Commits. Returns {'checked', 'renamed', 'ran'}."""
    ensure_schema(db)
    s = db.execute('SELECT dupNameFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['dupNameFixDone']:
        return {'checked': 0, 'renamed': 0, 'ran': False}
    # Only the ids go through the sort: rowJson is a whole activity with its streams, and sorting every parked copy at once filled the disk
    # (SQLite's temporary sort) on a large install. Each copy is read on its own below.
    rows = db.execute("""SELECT d.id, d.primaryId FROM ActivityDuplicate d JOIN Activity a ON a.id=d.primaryId
                          WHERE d.status='parked' AND a.riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)
                          ORDER BY d.parkedAt""").fetchall()
    renamed = set()
    for r in batches.each(db, rows):
        row_json = db.execute('SELECT rowJson FROM ActivityDuplicate WHERE id=?', [r['id']]).fetchone()
        try:
            other = json.loads(row_json['rowJson']).get('name')
        except (ValueError, TypeError, AttributeError):
            continue
        kept = db.execute('SELECT name FROM Activity WHERE id=?', [r['primaryId']]).fetchone()
        if _take_better_name(db, r['primaryId'], kept['name'], other):
            renamed.add(r['primaryId'])
    db.execute('UPDATE Settings SET dupNameFixDone=1 WHERE id=1')
    db.commit()
    if renamed:
        log.warning('Duplicates: %d merged activit%s took back the name chosen on the copy set aside', len(renamed), 'y' if len(renamed) == 1 else 'ies')
    return {'checked': len(rows), 'renamed': len(renamed), 'ran': True}


def repair_live_parked(db):
    """Run once (Settings.liveParkedFixDone): a Strava export imported before 0.7.11 saved again an activity already set aside as a copy of another
    (routes/import_rides now skips those), so the copy is live AND parked, and the session counts twice in every total. Each such pair is decided
    again, by the rule an import uses (pick_winner, and the better name with it), between the two live rows as they are now: the loser is set aside
    with its row as it is today (rowJson from before the import is older than the live row), its photos, commute, bike, kit and notes go to the one
    kept (park), and the one kept gets its best and segment efforts again. A copy the rider chose to set aside (CHOSEN) stays behind the one they
    chose; a pair that is no longer the same ride (same_ride) is kept apart, as an import of both would have. A copy live while the activity it was
    parked behind is gone just loses its parked row. Also drops the 'discarded' rows of activities live again since (re-imported): their data was
    already gone ('{}'), and an import skips only an id that isn't live. Friends' activities are left alone. Commits.
    Returns {'ran', 'decided': [(kept, set aside, reason)], 'apart': [(id, id)], 'orphans': n, 'discarded': n}."""
    ensure_schema(db)
    s = db.execute('SELECT liveParkedFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['liveParkedFixDone']:
        return {'ran': False, 'decided': [], 'apart': [], 'orphans': 0, 'discarded': 0}
    from services import origin
    origin.backfill(db)                                 # matches a converted activity to its first id through every remembered id: before any go
    friends = 'SELECT riderId FROM Friend WHERE riderId IS NOT NULL'
    ids = [r[0] for r in db.execute(f"""SELECT d.id FROM ActivityDuplicate d JOIN Activity a ON a.id = d.id
                                         WHERE d.status='parked' AND a.riderId NOT IN ({friends}) ORDER BY d.parkedAt""").fetchall()]
    decided, apart, orphans = [], [], 0
    for dup_id in batches.each(db, ids):
        d = db.execute("SELECT primaryId, reason FROM ActivityDuplicate WHERE id=? AND status='parked'", [dup_id]).fetchone()
        live = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [dup_id]).fetchone()
        if not d or not live:                           # set aside again by an earlier pair: decided already
            continue
        kept = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [d['primaryId']]).fetchone() if d['primaryId'] != dup_id else None
        db.execute('DELETE FROM ActivityDuplicate WHERE id=?', [dup_id])       # live: decided again below, as if both had just come in
        if not kept:
            orphans += 1
            continue
        if d['reason'] == CHOSEN:
            winner, loser, reason = kept, live, CHOSEN
        elif not same_ride(live, kept):
            apart.append((dup_id, kept['id']))
            continue
        else:
            winner, loser, reason = pick_winner(kept, live)
        name = winner['name']
        park(db, loser['id'], winner['id'], reason)    # takes the better name, the photos, commute, bike or kit and notes; fresh rowJson
        rebuild_derived(db, winner['id'])
        now = db.execute('SELECT name FROM Activity WHERE id=?', [winner['id']]).fetchone()['name']
        decided.append((winner['id'], loser['id'], reason))
        log.warning('Duplicates: %s was live and set aside as a copy of %s; kept %s%s, set aside %s (%s)', dup_id, kept['id'], winner['id'],
                    f' (renamed "{name}" to "{now}")' if now != name else '', loser['id'], reason)
    for a, b in apart:
        log.warning('Duplicates: %s was live and set aside as a copy of %s, which it no longer matches: both kept', a, b)
    if orphans:
        log.warning('Duplicates: %d live activit%s had a parked row behind an activity that is gone: the row dropped', orphans, 'y' if orphans == 1 else 'ies')
    discarded = db.execute(f"""DELETE FROM ActivityDuplicate WHERE status='discarded' AND id IN (SELECT id FROM Activity
                                WHERE riderId NOT IN ({friends}))""").rowcount
    if discarded:
        log.warning('Duplicates: %d discarded cop%s live again since: the stale rows dropped', discarded, 'y' if discarded == 1 else 'ies')
    db.execute('UPDATE Settings SET liveParkedFixDone=1 WHERE id=1')
    db.commit()
    return {'ran': True, 'decided': decided, 'apart': apart, 'orphans': orphans, 'discarded': discarded}


def repair_stranded_parked(db):
    """Run once (Settings.strandedParkedFixDone), after repair_live_parked: before settle_parked, a delete (most often Import's "delete everything
    deleted in Garmin") left the copies set aside behind the activity pointing at an id that's gone, where nothing shows them. Each moves behind the live
    activity it is the same ride as (same_ride; the one it overlaps most, if several). One that matches nothing is left as it is and listed: nothing
    is guessed. Friends' activities are left alone. Commits. Returns {'ran', 'moved': [(id, new primary)], 'unmatched': [(id, name, old primary)]}."""
    ensure_schema(db)
    s = db.execute('SELECT strandedParkedFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['strandedParkedFixDone']:
        return {'ran': False, 'moved': [], 'unmatched': []}
    ids = [r[0] for r in db.execute("""SELECT id FROM ActivityDuplicate WHERE status='parked'
                                        AND id NOT IN (SELECT id FROM Activity) AND primaryId NOT IN (SELECT id FROM Activity)
                                        AND COALESCE(riderId, -1) NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL) ORDER BY parkedAt""")]
    moved, unmatched = [], []
    for dup_id in batches.each(db, ids):                # one at a time: rowJson is a whole activity with its streams
        d = db.execute('SELECT primaryId, rowJson, streams FROM ActivityDuplicate WHERE id=?', [dup_id]).fetchone()
        try:
            row = _streams.together(d['rowJson'], d['streams'])
        except (TypeError, ValueError):
            row = {}
        other = _match_for(db, row) if row.get('riderId') is not None else None
        if other:
            db.execute('UPDATE ActivityDuplicate SET primaryId=? WHERE id=?', [other['id'], dup_id])
            moved.append((dup_id, other['id']))
        else:
            unmatched.append((dup_id, row.get('name'), d['primaryId']))
    db.execute('UPDATE Settings SET strandedParkedFixDone=1 WHERE id=1')
    db.commit()
    if moved:
        log.warning('Duplicates: %d cop%s set aside behind a deleted activity moved behind the live one of the same ride: %s', len(moved),
                    'y' if len(moved) == 1 else 'ies', ', '.join(f'{a} -> {b}' for a, b in moved))
    for a, name, was in unmatched:
        log.warning('Duplicates: %s (%s), set aside behind %s, which is gone, matches no live activity: left as it is', a, name, was)
    return {'ran': True, 'moved': moved, 'unmatched': unmatched}


def recheck_matching(db):
    """Run once (Settings.dupMatchFixDone), after the matching rules of 0.7.41 (empty recordings, the same start, a start out by a time zone,
    longer pieces) and park's check of the copies it moves. Every copy set aside is checked against the activity it sits behind, and one that
    isn't the same ride comes back as its own (recheck_parked: five Zwift races set aside behind their warm-ups); then every activity is checked
    for duplicates again (resolve), and every one with no distance against the "looks wrong" limits (an empty recording that overlaps nothing).
    Friends' activities are left alone. Commits. Returns {'ran', 'back': [(id, name)], 'merged': [(kept, set aside)], 'empty': n}."""
    from services import sanity
    ensure_schema(db)
    s = db.execute('SELECT dupMatchFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['dupMatchFixDone']:
        return {'ran': False, 'back': [], 'merged': [], 'empty': 0}
    own = 'riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)'
    back = []
    for (pid,) in batches.each(db, db.execute(f"""SELECT DISTINCT primaryId FROM ActivityDuplicate WHERE status='parked'
                                                  AND primaryId IN (SELECT id FROM Activity WHERE {own})""").fetchall()):
        back += recheck_parked(db, pid)
    merged = []
    for (act_id,) in batches.each(db, db.execute(f'SELECT id FROM Activity WHERE {own} ORDER BY startDateLocal').fetchall()):
        if db.execute('SELECT 1 FROM Activity WHERE id=?', [act_id]).fetchone():      # may have been set aside already as another's twin
            res = resolve(db, act_id)
            if res:
                merged.append((res['kept'], res['parked']))
    empty = 0
    for (act_id,) in batches.each(db, db.execute(f'SELECT id FROM Activity WHERE COALESCE(distance, 0) <= 0 AND {own}').fetchall()):
        empty += sanity.EMPTY in (sanity.flag(db, act_id) or '')
    db.execute('UPDATE Settings SET dupMatchFixDone=1 WHERE id=1')
    db.commit()
    for a, name in back:
        log.warning('Duplicates: %s (%s) was set aside behind an activity it is not the same ride as: back as its own', a, name)
    if merged:
        log.warning('Duplicates: %d more found by the new rules: %s', len(merged), ', '.join(f'kept {k}, set aside {p}' for k, p in merged))
    return {'ran': True, 'back': back, 'merged': merged, 'empty': empty}


def recheck_tracks(db):
    """Run once (Settings.dupTracksDone), after the rules that go by the track (_same_points, _recorded_twice): the saved activities that may be
    one session, checked again (resolve). The pairs are picked without their streams, so only a few are read whole. The weaker copy is set aside,
    not deleted. Friends' activities are left alone. Commits. Returns {'ran', 'merged': [(kept, set aside)]}."""
    from services.friend_rides import FRIEND_RIDERS_SQL
    ensure_schema(db)
    s = db.execute('SELECT dupTracksDone FROM Settings WHERE id=1').fetchone()
    if not s or s['dupTracksDone']:
        return {'ran': False, 'merged': []}
    rows = [(span(r), r) for r in db.execute(f"""SELECT riderId, {_MATCH_COLUMNS} FROM Activity
                                                 WHERE COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL})""").fetchall()]
    rows = sorted(((s, r) for s, r in rows if s), key=lambda x: (x[1]['riderId'] or 0, x[0][0]))
    ids = []
    for i, (sa, a) in enumerate(rows):
        for sb, b in rows[i + 1:]:
            if b['riderId'] != a['riderId'] or (sb[0] - sa[0]).total_seconds() > max(SAME_POINTS_S, _secs(sa)):
                break
            if _same_points(a, b, sa, sb) or _recorded_twice(a, b, sa, sb):
                ids.append(b['id'])
    merged = []
    for act_id in batches.each(db, dict.fromkeys(ids)):
        res = resolve(db, act_id)                       # None for one already set aside as another's twin, or deleted since
        if res:
            merged.append((res['kept'], res['parked']))
    db.execute('UPDATE Settings SET dupTracksDone=1 WHERE id=1')
    db.commit()
    if merged:
        log.warning('Duplicates: %d more found by their tracks: %s', len(merged), ', '.join(f'kept {k}, set aside {p}' for k, p in merged))
    return {'ran': True, 'merged': merged}


def repair_app_routes(db):
    """Run once (Settings.appRouteFixDone): merges made before _app_beats_watch (0.7.11) were decided on quality alone, and a watch's Garmin
    copy of a Zwift ride, with no track, beat Zwift's own (Strava's, a file's) and its route on Garmin's +40. Nothing decided them again. Each
    virtual copy set aside behind a virtual activity with no track is put to _app_beats_watch now, and swapped in where it wins: its row as it
    was set aside, the bike, kit, commute, notes, photos and the better name carried over (swap, park). A copy the rider set aside (CHOSEN)
    stays where it is. Friends' activities are left alone. Commits. Returns {'ran', 'swapped': [(kept now, set aside now)]}."""
    ensure_schema(db)
    s = db.execute('SELECT appRouteFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['appRouteFixDone']:
        return {'ran': False, 'swapped': []}
    friends = 'SELECT riderId FROM Friend WHERE riderId IS NOT NULL'
    pairs = db.execute(f"""SELECT d.id, d.primaryId FROM ActivityDuplicate d JOIN Activity a ON a.id = d.primaryId
                            WHERE d.status='parked' AND COALESCE(d.reason, '') <> ? AND lower(a.sportType) LIKE '%virtual%'
                            AND lower(COALESCE(d.sportType, '')) LIKE '%virtual%' AND a.riderId NOT IN ({friends})
                            ORDER BY d.parkedAt""", [CHOSEN]).fetchall()
    swapped = []
    for p in batches.each(db, pairs):                   # one at a time: rowJson is a whole activity with its streams
        d = db.execute("SELECT primaryId, rowJson, streams FROM ActivityDuplicate WHERE id=? AND status='parked'", [p['id']]).fetchone()
        kept = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [d['primaryId']]).fetchone() if d else None
        if not kept or _gps_points(kept) > 0:           # moved behind another by an earlier swap, or the one kept has the route
            continue
        try:
            row = _streams.together(d['rowJson'], d['streams'])
        except (TypeError, ValueError):
            continue
        won = _app_beats_watch(kept, row) if row else None
        if not won or won[0] is not row:
            continue
        if swap(db, p['id'], won[2]):
            swapped.append((p['id'], kept['id']))
    db.execute('UPDATE Settings SET appRouteFixDone=1 WHERE id=1')
    db.commit()
    for a, b in swapped:
        log.warning('Duplicates: %s, the app\'s recording with the route, now kept in place of %s', a, b)
    return {'ran': True, 'swapped': swapped}


def recheck_workouts(db):
    """Run once (Settings.workoutDupCheckDone), after walks, runs, ... moved in with the rides: the duplicate check never compared a workout with
    anything, so a Garmin run and its Strava copy were both kept. Checks every non-ride activity once; the weaker copy is set aside (not deleted).
    Friends' activities are left alone. Commits. Returns {'checked', 'duplicates', 'ran'}."""
    from services.sports import RIDE_SQL
    s = db.execute('SELECT workoutDupCheckDone FROM Settings WHERE id=1').fetchone()
    if not s or s['workoutDupCheckDone']:
        return {'checked': 0, 'duplicates': 0, 'ran': False}
    ids = [r[0] for r in db.execute(f"""SELECT id FROM Activity WHERE NOT {RIDE_SQL}
                                         AND riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL) ORDER BY startDateLocal""").fetchall()]
    found = 0
    for act_id in batches.each(db, ids):
        if db.execute('SELECT 1 FROM Activity WHERE id=?', [act_id]).fetchone():      # may have been set aside already as another's twin
            if resolve(db, act_id):
                found += 1
    db.execute('UPDATE Settings SET workoutDupCheckDone=1 WHERE id=1')
    db.commit()
    if found:
        log.warning('Duplicates: %d walk(s), run(s), ... turned out to be an activity already here', found)
    return {'checked': len(ids), 'duplicates': found, 'ran': True}
