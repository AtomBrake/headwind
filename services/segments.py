import json
import logging
from bisect import bisect_left
from functools import lru_cache
from itertools import islice
from math import atan2, ceil, cos, isfinite, radians, sin, sqrt

from services import batches, tracks
from services.parser import MOVING_MPS
from services.sports import SEGMENT_FAMILIES, class_of, ebike_sql, family_of, segment_family
from services import streams as _streams

log = logging.getLogger(__name__)

TOLERANCE_M = 30  # metres — how close to a segment endpoint counts as a hit
CHECKPOINT_M = 60  # metres — tolerance for interior waypoints (wider to absorb GPS drift)
CHECKPOINT_N = 4   # number of evenly-spaced interior checkpoints to sample
# Slower than MIN is a false match (4.5 mph on a bike; on foot, a steep hike's pace; a swim's breaststroke; a sail or a kite in next to no wind;
# a snowshoe or a nordic ski up a slope). Faster than MAX is a GPS jump, not an effort (67 mph down a mountain pass; a sprinter's top speed; a
# rowing eight's; a kite's speed record; a racer down a piste; a skateboard down a hill).
MIN_SPEED_MPS = {'ride': 2.0, 'foot': 0.5, 'swim': 0.2, 'paddle': 0.4, 'wind': 0.5, 'snow': 0.4, 'skate': 1.0}
MAX_SPEED_MPS = {'ride': 30.0, 'foot': 10.0, 'swim': 3.0, 'paddle': 8.0, 'wind': 35.0, 'snow': 45.0, 'skate': 20.0}
MIN_CLIMB_MPS = 200 / 3600  # on a climb the floor is this rate upward instead, when that's lower (200 m an hour; the slow climbs in a real export
                            # that missed the 2 m/s floor went up at 280-540 m an hour, pushing or crawling up 6-15%)
MAX_GRADE = 0.25            # a segment's gain over its length is taken as no steeper than this (a broken altimeter mustn't drop the floor to nothing)
MIN_SEGMENT_M = 10      # a hand-made segment shorter than this is a start and end picked on the same spot
WAIT_SLACK_M = 5        # a rider waiting at a segment's start or finish stands within this of their nearest point to it, give or take GPS drift
WAIT_MIN_S = 5          # ... for at least this long all told: one slow GPS sample as they roll through isn't a wait
PAUSE_MIN_S = 5         # a stop part way along an effort shows as paused time when it lasts this long (paused_secs)
PAUSED_MPS = {'swim': 0.1}  # slower than this between two points is stopped, where MOVING_MPS is too fast: an easy swim is close to it
MIN_COVERED = 0.7       # an exact effort's own track must be at least this share of the segment's length (a shortcut between the ends isn't it)
CLOSE_TOL_M = 75        # a ride counts as "on the shape" within this many metres (GPS drift, a different lane, a cycle path beside the road)
CLOSE_COVER = 0.85      # share of the segment's length the ride must follow, in order, to count as a close (approximate) match
CLOSE_DETOUR = 1.35     # the ride's own path over that stretch may be at most this much longer than the segment (no loops / wandering)
CLOSE_MIN_PATH = 0.85   # ... and at least this much of it: a straighter line nearby (a road beside a twisty trail) isn't the segment. Exact
                        # efforts on a real export never came under 0.89; the false close ones were 0.70-0.78
CLOSE_MEDIAN_M = 12     # ... and half its points within this of the shape: GPS drift wanders either side, while a road or path running beside
                        # the segment sits a steady 15-50 m off the whole way (exact efforts on a real export: half within 3 m, 9 in 10 within 5)
CLOSE_MIN_LEN_M = 3 * CLOSE_TOL_M   # shorter segments get no close matching: within CLOSE_TOL_M of every sample, any track nearby would do
OFF_ROUTE_M = 40        # an exact effort's track may stray this far from the segment's shape (GPS drift under trees, the far side of a road) ...
OFF_ROUTE_RUN_M = 60    # ... for no more than this far in a row: further, it is another way between the same ends
SIBLING_APART_M = 10    # where a track is further than this from one of two segments with the same ends, it is on one line or the other ...
SIBLING_MIN_M = 20      # ... over at least this far along it ...
SIBLING_NEARER_M = 3    # ... and running this much nearer the other segment's shape there, on average, it is that one's (on a real pair of lines
                        # 25-40 m apart, passes ran 10-26 m nearer the line they took)
ROUTE_NEAR_M = 15       # _offsets looks along the whole shape for a point further than this from the part of it the track was last near
_BATCH = 50             # activities whose streams are read at a time in a full scan (~1 MB each)
MISALIGNED_MAX = 10     # a track whose time stream has more points than its positions (records with no fix, stored before 0.7.7) is timed only
                        # when the gap is this small: at most that many seconds off. More, and an effort could be minutes out: not matched


def seg_sport(seg):
    """A segment's family (services/sports.SEGMENT_FAMILIES). 'run' is what segments on foot were called before 0.7.3, and 'eride' what 0.7.3 called e-bike
    segments; a friend on an older version still sends them."""
    try:
        v = (seg['sport'] if 'sport' in seg.keys() else None) or 'ride'
    except AttributeError:
        v = seg.get('sport') or 'ride'
    return v if v in SEGMENT_FAMILIES else ('foot' if v == 'run' else 'ride')


def sent_family(v):
    """The family a friend's line names (its 'family', else its 'sport'), or None for one this version doesn't know: a newer Headwind's, never to
    be taken for a ride. No family at all, 'ride' and 'eride' are rides, 'run' is on foot (seg_sport)."""
    if v in (None, '', 'eride', 'run') or v in SEGMENT_FAMILIES:
        return seg_sport({'sport': v})
    return None


def min_speed(seg):
    """The slowest believable average speed over a segment, while moving (_moving_secs): MIN_SPEED_MPS for its family, lowered on a climb to
    climbing MIN_CLIMB_MPS. So a 10% climb pushed at walking pace (1 m/s, 360 m an hour) is an effort, while the same pace on the flat isn't."""
    gain = seg['elevationGainM'] if 'elevationGainM' in seg.keys() else None   # a sqlite row or a dict
    dist = seg['distanceM']
    floor = MIN_SPEED_MPS[seg_sport(seg)]
    grade = min((gain or 0) / dist, MAX_GRADE) if dist else 0
    return min(floor, MIN_CLIMB_MPS / grade) if grade > 0 else floor


def _activity_family(db, activity):
    """sports.segment_family for an activity row (or a dict with its id, and its sportType or sport)."""
    try:
        keys = activity.keys()
    except AttributeError:
        keys = []
    st = activity['sportType'] if 'sportType' in keys else (activity['sport'] if 'sport' in keys else None)
    if st is None:
        return family_of(db, activity['id'])
    return segment_family(st)


def _haversine(lat1, lon1, lat2, lon2):
    R = 6_371_000
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl  = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * R * atan2(sqrt(a), sqrt(1 - a))


_M_PER_DEG = 6_371_000 * 3.141592653589793 / 180       # a degree of latitude, on _haversine's sphere


def _window(lat, lng, tol_m):
    """(lat, lng, d_lat, d_lng): a point further than d_lat degrees of latitude or d_lng of longitude from (lat, lng) is more than tol_m metres
    from it by _haversine, so the matchers skip the haversine for it. Exact, not an approximation: the great-circle distance is at least the
    latitude difference, and at least the longitude difference times the cosine of the larger latitude (the 0.99 covers rounding)."""
    d_lat = tol_m / _M_PER_DEG
    c = cos(radians(min(89.9, abs(lat) + d_lat)))
    return lat, lng, d_lat, tol_m / (_M_PER_DEG * c * 0.99)


def _near(win, lat, lng, tol_m):
    """The distance from the window's point to (lat, lng) when it is within tol_m, else None."""
    la, ln, d_lat, d_lng = win
    if abs(lat - la) >= d_lat or abs(lng - ln) >= d_lng:
        return None
    d = _haversine(lat, lng, la, ln)
    return d if d < tol_m else None


def _parsed(streams):
    """An activity's streams as a dict, from JSON text or already parsed, so a scan parses each activity once. {} when it doesn't parse."""
    if isinstance(streams, dict):
        return streams
    try:
        out = json.loads(streams or '{}')
    except Exception:
        return {}
    return out if isinstance(out, dict) else {}


@lru_cache(maxsize=4096)
def _poly(polyline_json):
    """A segment's stored shape, parsed once however many activities it is matched against. Read-only: the list is shared."""
    try:
        pts = json.loads(polyline_json) if polyline_json else []
    except Exception:
        return []
    return pts if isinstance(pts, list) else []


@lru_cache(maxsize=4096)
def _seg_reach(start_lat, start_lng, end_lat, end_lng, polyline_json):
    raw = _poly(polyline_json)
    poly = [p[:2] for p in raw if isinstance(p, list) and len(p) >= 2]
    if len(poly) != len(raw):                           # a shape with a bad point: don't skip anything on its account
        return None, None, None
    try:
        start, end = (float(start_lat), float(start_lng)), (float(end_lat), float(end_lng))
        poly = [(float(a), float(b)) for a, b in poly]
        box = tracks.box_of([start, end] + poly, CLOSE_TOL_M)
        head, tail = [start], [end]
        if len(poly) >= 4:                              # match_segment_close needs a shape this long
            shape, cum = _close_shape(poly)
            length = cum[-1]
            head += [q for q, c in zip(shape, cum) if not length or c <= (1 - CLOSE_COVER + 0.05) * length]
            tail += [q for q, c in zip(shape, cum) if not length or c >= (CLOSE_COVER - 0.05) * length]
        head, tail = tracks.cells_near(head), tracks.cells_near(tail)
        return box, (frozenset(head) if head else None), (frozenset(tail) if tail else None)
    except (TypeError, ValueError, IndexError):
        return None, None, None


def seg_reach(seg):
    """(box, head, tail): where an activity's track must go to have any chance on this segment, by either matcher. Both need GPS points within
    CLOSE_TOL_M (the larger tolerance) of the segment, near both of its ends: match_segment within TOLERANCE_M of the start and of the finish,
    match_segment_close of shape samples in the first and the last 1 - CLOSE_COVER of its length (it must cover CLOSE_COVER of it). So the track's
    box must overlap the segment's, widened by CLOSE_TOL_M, and its points must be in a cell next to one of `head` (around the start) and one
    of `tail` (around the finish; services/tracks.cells_near). Any is None when the segment has no usable position, and then nothing is skipped
    on its account."""
    keys = seg.keys() if hasattr(seg, 'keys') else []
    return _seg_reach(seg['startLat'], seg['startLng'], seg['endLat'], seg['endLng'], seg['polyline'] if 'polyline' in keys else None)


def can_reach(box, cells, reach):
    """Can a track with this box and these cells (a set, or None if unknown) be on the segment with this seg_reach? False only when it can't."""
    sbox, head, tail = reach
    if box and sbox and not tracks.overlaps(box, sbox):
        return False
    if cells is not None and head is not None and tail is not None and (head.isdisjoint(cells) or tail.isdisjoint(cells)):
        return False
    return True


def valid_coord(lat, lng):
    """(lat, lng) as floats if they are a real position, else None. Friends can supply segments, so never trust stored values."""
    try:
        la, ln = float(lat), float(lng)
    except (TypeError, ValueError, OverflowError):      # OverflowError: a whole number too large for a float
        return None
    if not (isfinite(la) and isfinite(ln)) or abs(la) > 90 or abs(ln) > 180:
        return None
    return [round(la, 6), round(ln, 6)]


def clean_polyline(raw, max_points=1500):
    """Parse + validate a segment shape (JSON text or list of [lat, lng]). Returns a clean list, downsampled if huge, or None if
    it is missing, malformed or contains any impossible point. Rejecting the whole shape beats drawing part of a bad one."""
    try:
        pts = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except ValueError:
        return None
    if not isinstance(pts, list):
        return None
    out = []
    for p in pts:
        try:
            c = valid_coord(p[0], p[1])
        except (TypeError, IndexError, KeyError):
            return None
        if c is None:
            return None
        out.append(c)
    if len(out) < 2:
        return None
    if len(out) > max_points:
        step = ceil(len(out) / max_points)
        out = out[::step] + ([out[-1]] if (len(out) - 1) % step else [])
    return out


def _path_length_m(pts):
    return sum(_haversine(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:]))


def _slice_between(streams_json, seg, tol_m=150, dist_tol=0.35):
    """The part of a ride's GPS trace that runs from the segment's start to its finish, or None if this ride doesn't clearly
    follow it: both ends must be near, in the right order, and the path length must agree with the segment distance."""
    try:
        ll = ((json.loads(streams_json or '{}').get('latlng') or {}).get('data')) or []
    except ValueError:
        return None
    pts = [valid_coord(p[0], p[1]) for p in ll if isinstance(p, (list, tuple)) and len(p) >= 2]
    pts = [p for p in pts if p]
    start, end = valid_coord(seg['startLat'], seg['startLng']), valid_coord(seg['endLat'], seg['endLng'])
    if len(pts) < 2 or not start or not end:
        return None
    si = min(range(len(pts)), key=lambda i: _haversine(start[0], start[1], pts[i][0], pts[i][1]))
    if _haversine(start[0], start[1], pts[si][0], pts[si][1]) > tol_m:
        return None
    after = range(si + 1, len(pts))
    if not after:
        return None
    ei = min(after, key=lambda i: _haversine(end[0], end[1], pts[i][0], pts[i][1]))
    if _haversine(end[0], end[1], pts[ei][0], pts[ei][1]) > tol_m:
        return None
    piece = pts[si:ei + 1]
    if len(piece) < 2:
        return None
    dist = seg['distanceM']
    if dist:
        length = _path_length_m(piece)
        if abs(length - float(dist)) / float(dist) > dist_tol:
            return None
    return clean_polyline(piece, max_points=400)


def recover_polyline(db, seg):
    """Rebuild a missing segment shape from the ride it was drawn on, else from the fastest matching efforts. None if no ride
    verifiably follows the segment — callers should then say the shape is unavailable rather than draw a straight line."""
    tried = set()
    ids = [seg['sourceActivityId']] if seg['sourceActivityId'] else []
    ids += [r[0] for r in db.execute(
        'SELECT activityId FROM SegmentEffort WHERE segmentId=? ORDER BY elapsedSecs ASC LIMIT 6', [seg['id']])]
    for aid in ids:
        if not aid or aid in tried:
            continue
        tried.add(aid)
        row = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [aid]).fetchone()
        if row and row[0]:
            shape = _slice_between(row[0], seg)
            if shape:
                return shape
    return None


def _moving_secs(latlng, times, i0, i1):
    """Seconds of a track from point i0 to i1 spent moving, MOVING_MPS or faster between two points, as services/parser.track_moving_time. The
    speed floor is taken against this, so a stop part way along (waiting for a mate half way down a trail, a breather, a café) doesn't turn away
    an effort that rode the whole segment; its time is still the elapsed time, as on Strava. A ride that leaves the segment and comes back is
    still turned away: the detour is moving time. 0 when nothing counts as moving (a crawl up a steep climb under MOVING_MPS)."""
    moving = 0
    for j in range(i0, i1):
        dt = times[j + 1] - times[j]
        if dt > 0 and _fast_m(latlng[j][0], latlng[j][1], latlng[j + 1][0], latlng[j + 1][1]) / dt >= MOVING_MPS:
            moving += dt
    return moving


def stops(latlng, times, i0, i1, fam='ride', skip=()):
    """The stops of an effort between points i0 and i1 of its track, [(seconds, first point, last point)]: PAUSE_MIN_S or more in a row at under
    the family's PAUSED_MPS. Shorter ones aren't stops: GPS on a slow, twisty trail gives many points of a second or two that look still (28 s of
    them on a 143 s descent of a real export, with no stop). skip: points whose step to the next one says nothing (services/segment_compare)."""
    floor = PAUSED_MPS.get(fam, MOVING_MPS)
    out, run, first = [], 0, i0
    for j in range(i0, i1):
        dt = times[j + 1] - times[j]
        if dt <= 0:
            continue
        if j not in skip and _fast_m(latlng[j][0], latlng[j][1], latlng[j + 1][0], latlng[j + 1][1]) / dt < floor:
            first = j if not run else first
            run += dt
            last = j + 1
            continue
        if run >= PAUSE_MIN_S:
            out.append((run, first, last))
        run = 0
    return out + ([(run, first, last)] if run >= PAUSE_MIN_S else [])


def paused_secs(latlng, times, i0, i1, fam='ride'):
    """Seconds an effort stood still between points i0 and i1 of its track (stops), for the segment page to show beside a time that has them in
    it."""
    return int(sum(s[0] for s in stops(latlng, times, i0, i1, fam)))


def _sample_checkpoints(polyline_json, n=CHECKPOINT_N):
    """Return n evenly-spaced interior points from a segment polyline, skipping endpoints."""
    pts = _poly(polyline_json)
    if len(pts) < 4:
        return []
    interior = pts[1:-1]
    step = max(1, len(interior) // (n + 1))
    return [interior[min(i * step, len(interior) - 1)] for i in range(1, n + 1)]


def _track(streams):
    """(latlng, time) of parsed streams, cut to the same length, or (None, None) when they are too far out of step to time (MISALIGNED_MAX)."""
    ll = (streams.get('latlng') or {}).get('data') or []
    tm = (streams.get('time') or {}).get('data') or []
    if not ll or not tm or abs(len(ll) - len(tm)) > MISALIGNED_MAX:
        return None, None
    n = min(len(ll), len(tm))
    return ll[:n], tm[:n]


def realign(streams):
    """Streams stored before 0.7.7 with records from before the first GPS fix (services/parser.aligned_streams): `time` and the channels recorded
    with it have k more points than `latlng`. Fixed only when it's certain those k are at the start, before any movement (the device's distance
    stays put over them): they're dropped from every stream of time's length. Returns the fixed streams (parsed), or None."""
    ll = (streams.get('latlng') or {}).get('data') or []
    tm = (streams.get('time') or {}).get('data') or []
    ds = (streams.get('distance') or {}).get('data') or []
    k = len(tm) - len(ll)
    if not ll or k <= 0 or len(ds) != len(tm) or len(set(ds[:k + 1])) != 1:
        return None
    out = {}
    for key, v in streams.items():
        data = v.get('data') if isinstance(v, dict) else None
        out[key] = {**v, 'data': data[k:]} if isinstance(data, list) and len(data) == len(tm) else v
    return out


def match_segment(activity_streams_json, seg, siblings=()):
    """Elapsed seconds (int) of the fastest effort on this segment (match_segment_efforts), or None if the activity never rides it."""
    found = match_segment_efforts(activity_streams_json, seg, siblings)
    return min(f[0] for f in found) if found else None


def match_segment_efforts(activity_streams_json, seg, siblings=()):
    """
    Every effort on this segment, in ride order: [(elapsed_secs, start_index, end_index)] into the track's points, [] if the activity never
    rides it. The streams are JSON text or already parsed (_parsed). `siblings`: siblings_of the segment.

    Finds every entry into the start-zone (outside→inside TOLERANCE_M
    transition), tries each as a candidate start, then looks for the closest
    approach to the end *after* that candidate. So:
      - Loop rides (up + back down past start) are handled correctly
      - Direction is enforced (end must follow start in the GPS stream)
      - Each lap of the segment is an effort of its own, as on Strava. Candidates that overlap (rolling into the start zone twice before
        setting off) are one effort: the shortest of them
    """
    latlng, times = _track(_parsed(activity_streams_json))
    if not latlng:
        return []

    dist_m      = seg['distanceM'] or 0
    checkpoints = [_window(cp[0], cp[1], CHECKPOINT_M) for cp in _sample_checkpoints(seg['polyline'])] if seg['polyline'] else []
    start_win   = _window(seg['startLat'], seg['startLng'], TOLERANCE_M)
    end_win     = _window(seg['endLat'], seg['endLng'], TOLERANCE_M)
    found = []
    ends = None                     # the points in the end zone, [(index, metres from the end)]: looked for once, when a start is found
    work = 50 * len(latlng)         # points the candidates may go over between them: a track made to have thousands would take hours

    def _past_wait(i, win, best_d, step, lo=0):
        """Point i is the nearest to a marker; when the rider stood there (at the top of a trail before dropping in, at the bottom after it),
        GPS drift can put it anywhere in the wait, and the effort would take the wait. So walking from i (step 1 at the start, -1 at the
        finish, no further back than lo) while within WAIT_SLACK_M of that nearest distance, if the rider stood still on the way for WAIT_MIN_S
        or more: the far point, where they moved off the start or reached the finish. Else i. A stop further from the marker than that is
        part of the effort, and its time with it: an effort's time is the elapsed time from start to finish."""
        k, waited = i, 0
        while lo <= k + step < len(latlng):
            d = _near(win, latlng[k + step][0], latlng[k + step][1], TOLERANCE_M)
            if d is None or d > best_d + WAIT_SLACK_M:
                break
            j = min(k, k + step)
            dt = times[j + 1] - times[j]
            if dt > 0 and _fast_m(latlng[j][0], latlng[j][1], latlng[j + 1][0], latlng[j + 1][1]) / dt < MOVING_MPS:
                waited += dt
            k += step
        return k if waited >= WAIT_MIN_S else i

    def _try_start(start_idx):
        # Find the first entry into the end zone (mirrors start-zone logic), once the track has covered MIN_COVERED of the segment: on a loop,
        # or a short segment whose ends are close, the start is already in the end zone, and an end found there is only rejected below,
        # with the real one never looked for. Committing to the first crossing after that prevents a later near-miss on the return leg from
        # inflating the elapsed time.
        first = start_idx + 1
        if dist_m:
            covered = 0.0
            while first < len(latlng) and covered < dist_m * MIN_COVERED:
                covered += _haversine(latlng[first - 1][0], latlng[first - 1][1], latlng[first][0], latlng[first][1])
                first += 1
            first -= 1 if first > start_idx + 1 else 0
        nonlocal ends, work
        if ends is None:
            near = ((j, _near(end_win, p[0], p[1], TOLERANCE_M)) for j, p in enumerate(latlng))
            ends = [(j, d) for j, d in near if d is not None]
        end_idx, end_dist, last = None, float('inf'), None
        for j, d in islice(ends, bisect_left(ends, (first,)), None):
            if last is not None and j > last + 1:
                break  # exited end zone — use best point from this visit
            last = j
            if d < end_dist:
                end_dist = d
                end_idx  = j
        work -= (last if last is not None else first) - start_idx
        if end_idx is None or work < 0:
            return
        end_idx = _past_wait(end_idx, end_win, end_dist, -1, lo=first)
        elapsed = times[end_idx] - times[start_idx]
        if elapsed <= 0:
            return
        if dist_m and dist_m / elapsed > MAX_SPEED_MPS[seg_sport(seg)]:
            return  # too fast: a GPS jump, not an effort
        if dist_m and dist_m / (_moving_secs(latlng, times, start_idx, end_idx) or elapsed) < min_speed(seg):
            return  # too slow to be a real effort, even leaving out the stops
        if dist_m:
            # Reject shortcut routes: actual GPS distance must be ≥70% of
            # stored segment distance so riders who take a shorter road between
            # the same start/end coordinates don't appear on the leaderboard.
            actual_dist = sum(
                _haversine(latlng[j][0], latlng[j][1], latlng[j + 1][0], latlng[j + 1][1])
                for j in range(start_idx, end_idx)
            )
            if actual_dist < dist_m * MIN_COVERED:
                return
        # For segments with a polyline, require the activity to pass near each
        # sampled interior checkpoint in order. This catches rides that hit the
        # start and end zones via a completely different route (especially loops
        # where start ≈ end, so the endpoint check alone is not enough).
        if checkpoints:
            cp_cursor = start_idx
            for cp in checkpoints:
                hit = False
                for j in range(cp_cursor + 1, end_idx):
                    if _near(cp, latlng[j][0], latlng[j][1], CHECKPOINT_M) is not None:
                        cp_cursor = j
                        hit = True
                        break
                if not hit:
                    return
        if not _on_route(latlng, start_idx, end_idx, seg, siblings):
            return
        found.append((elapsed, start_idx, end_idx))

    # Walk the stream, detecting each entry into the start zone and tracking
    # the closest approach within that visit.
    starts       = []
    in_zone      = False
    zone_best_i  = None
    zone_best_d  = float('inf')

    for i, (lat, lng) in enumerate(latlng):
        d = _near(start_win, lat, lng, TOLERANCE_M)
        if d is not None:
            if not in_zone:
                in_zone = True
            if d < zone_best_d:
                zone_best_d = d
                zone_best_i = i
        else:
            if in_zone:
                starts.append(_past_wait(zone_best_i, start_win, zone_best_d, 1))
                in_zone = False
                zone_best_i = None
                zone_best_d = float('inf')

    # Ride ends while still inside the start zone
    if in_zone and zone_best_i is not None:
        starts.append(_past_wait(zone_best_i, start_win, zone_best_d, 1))

    # The last first: of the candidates that overlap it is the shortest, which is the one that stays, if the work runs out
    for i in reversed(starts):
        if work < 0:
            log.info('Segment %s: a track goes through its start %d times, not all looked at', seg['id'], len(starts))
            break
        _try_start(i)

    laps = []
    for f in sorted(found, key=lambda f: f[1]):
        if laps and f[1] < laps[-1][2]:                    # starts before the last one ends: the same pass, timed from another entry
            if f[0] < laps[-1][0]:
                laps[-1] = f
            continue
        laps.append(f)
    return laps


def _close_shape(poly):
    """The samples of a segment's shape match_segment_close follows (~120 is plenty for a 75 m margin), and the distance along them to each."""
    step = max(1, len(poly) // 120)
    shape = poly[::step] + ([poly[-1]] if (len(poly) - 1) % step else [])
    cum = [0.0]
    for a, b in zip(shape, shape[1:]):
        cum.append(cum[-1] + _fast_m(a[0], a[1], b[0], b[1]))
    return shape, cum


def _fast_m(lat1, lng1, lat2, lng2):
    """Equirectangular distance in metres: ~0.1% off at these ranges and several times cheaper than haversine."""
    x = radians(lng2 - lng1) * cos(radians((lat1 + lat2) / 2))
    y = radians(lat2 - lat1)
    return 6_371_000 * sqrt(x * x + y * y)


def _off_line(lat, lng, shape):
    """Metres from a point to the nearest part of a shape (a list of [lat, lng]), on a flat local projection."""
    return _nearest_part(lat, lng, shape, 0, len(shape) - 1)[0]


def _nearest_part(lat, lng, shape, lo, hi):
    """(metres, k): the nearest of the shape's lines shape[k] - shape[k + 1], for k from lo to hi - 1, to a point, on a flat local projection."""
    kx, ky = 6_371_000 * radians(1) * cos(radians(lat)), 6_371_000 * radians(1)
    best, at = float('inf'), lo
    for k in range(lo, hi):
        a, b = shape[k], shape[k + 1]
        ax, ay, bx, by = (a[1] - lng) * kx, (a[0] - lat) * ky, (b[1] - lng) * kx, (b[0] - lat) * ky
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L))
        x, y = ax + t * dx, ay + t * dy
        if x * x + y * y < best:
            best, at = x * x + y * y, k
    return sqrt(best), at


def _offsets(latlng, i0, i1, shape):
    """(metres along, metres off the shape) for each step of a track from point i0 to i1, measured at the step's end, against a segment's full
    shape (a list of [lat, lng]). The track runs along the shape, so its nearest part is looked for just around the last one, and along the
    whole shape only when that's further than ROUTE_NEAR_M (off the line, or round a loop)."""
    n = len(shape) - 1
    out, k = [], 0
    for j in range(i0 + 1, i1 + 1):
        lat, lng = latlng[j][0], latlng[j][1]
        d, k2 = _nearest_part(lat, lng, shape, max(0, k - 3), min(n, k + 12))
        if d > ROUTE_NEAR_M:
            d, k2 = _nearest_part(lat, lng, shape, 0, n)
        k = k2
        out.append((_fast_m(latlng[j - 1][0], latlng[j - 1][1], lat, lng), d))
    return out


def _off_route(offsets):
    """The longest stretch, in metres along the track, that stays further than OFF_ROUTE_M from the shape: steps with both ends that far off,
    so a single stray GPS point (out and back in one step each) is no stretch at all."""
    run = best = 0.0
    prev = 0.0
    for step, off in offsets:
        run = run + step if off > OFF_ROUTE_M and prev > OFF_ROUTE_M else 0.0
        best = max(best, run)
        prev = off
    return best


def _on_route(latlng, i0, i1, seg, siblings=()):
    """Does the track from point i0 to i1 ride this segment, not another way between the same ends? Not when it strays further than
    OFF_ROUTE_M from the shape for more than OFF_ROUTE_RUN_M (a road round instead of a steep path: the checkpoints are passed within
    CHECKPOINT_M, and a slow climb's speed floor lets the detour in). And not when it runs nearer a sibling's shape (_nearer_other): another
    segment of the same kind with ends at the same places (two lines down one hill that split and join again, 25-40 m apart, which GPS drift
    on either is too close to tell by distance from one alone). A segment with no usable shape is not checked."""
    shape = [p[:2] for p in _poly(seg['polyline'] if 'polyline' in seg.keys() else None) if isinstance(p, list) and len(p) >= 2]
    if len(shape) < 2:
        return True
    offs = _offsets(latlng, i0, i1, shape)
    if _off_route(offs) > OFF_ROUTE_RUN_M:
        return False
    for other in siblings:
        alt = [p[:2] for p in _poly(other) if isinstance(p, list) and len(p) >= 2]
        if len(alt) >= 2 and _nearer_other(offs, _offsets(latlng, i0, i1, alt)) > SIBLING_NEARER_M:
            return False
    return True


def _nearer_other(own, other):
    """How much nearer, on average in metres, a track runs to another shape than to its own (each _offsets of it), over the stretch where
    it is further than SIBLING_APART_M from either: where two lines that share their ends go their own ways. 0 when that stretch is under
    SIBLING_MIN_M (the two shapes are one line drawn twice, or the track drifts the same either way)."""
    num = length = 0.0
    for (step, a), (_, b) in zip(own, other):
        if max(a, b) > SIBLING_APART_M:
            num += step * (a - b)
            length += step
    return num / length if length >= SIBLING_MIN_M else 0.0


def siblings_of(seg, pool):
    """The shapes (polyline JSON) of the other segments in `pool` of the same kind whose start and finish are both within 2 x TOLERANCE_M of
    this one's: a pass by these ends could be either (_on_route)."""
    out = []
    for g in pool:
        if g['id'] == seg['id'] or seg_sport(g) != seg_sport(seg) or not g['polyline']:
            continue
        try:
            if (_haversine(seg['startLat'], seg['startLng'], g['startLat'], g['startLng']) < 2 * TOLERANCE_M
                    and _haversine(seg['endLat'], seg['endLng'], g['endLat'], g['endLng']) < 2 * TOLERANCE_M):
                out.append(g['polyline'])
        except (TypeError, ValueError):
            continue
    return tuple(out)


# ── The same segment ──
# Two copies of one segment: a friend's segment line and ours, or two friends' (both imported the same Strava segments), or a race's shape
# and the segment here (services/segment_race.find_local). The same family, both ends within TOLERANCE_M, lengths within LENGTH_TOL, and one
# line: a sibling with the same ends 25-40 m off the other way down the hill (siblings_of) stays apart.

LENGTH_TOL = 0.05       # b's length within this share of a's
SHAPE_APART_M = 20      # two shapes are one line while neither runs further than this from the other ...
SHAPE_RUN_M = 20        # ... for more than this far in a row. A sibling runs 25-40 m away for hundreds of metres


def _longest_apart(offsets):
    run = best = prev = 0.0
    for step, off in offsets:
        run = run + step if off > SHAPE_APART_M and prev > SHAPE_APART_M else 0.0
        best = max(best, run)
        prev = off
    return best


def _shape_gap(a, b):
    """The mean distance in metres of shape a from shape b (lists of [lat, lng]) when they're one line, else None. One line: a's checkpoints
    within CHECKPOINT_M of b, and neither runs further than SHAPE_APART_M from the other for more than SHAPE_RUN_M (a sibling, the other way
    down the same hill 25-40 m off, passes the checkpoints but not that)."""
    if any(_off_line(p[0], p[1], b) > CHECKPOINT_M for p in _sample_checkpoints(json.dumps(a))):
        return None
    ab, ba = _offsets(a, 0, len(a) - 1, b), _offsets(b, 0, len(b) - 1, a)
    if _longest_apart(ab) > SHAPE_RUN_M or _longest_apart(ba) > SHAPE_RUN_M:
        return None
    length = sum(step for step, _ in ab)
    return sum(step * off for step, off in ab) / length if length else 0.0


def _field(s, key):
    try:
        return s[key]
    except (KeyError, IndexError):
        return None


def family(s):
    """The family of a segment row (its sport), or of a shape as a race or a source keeps it (its 'family')."""
    return seg_sport({'sport': _field(s, 'family') or _field(s, 'sport')})


def same_segment(a, b, pool=()):
    """How far apart a and b are (a sort key, lower is nearer) when they are one segment, else None. Each is a Segment row or a shape as
    services/segment_race.clean, SegmentSource or ChallengeSegment have it (its family in 'family'). pool: the segments around, for the
    siblings: where either has no line there's nothing to tell it from a sibling by, so it's only the same when neither has one in the pool."""
    if family(a) != family(b):
        return None
    try:
        if _near(_window(a['startLat'], a['startLng'], TOLERANCE_M), b['startLat'], b['startLng'], TOLERANCE_M) is None \
                or _near(_window(a['endLat'], a['endLng'], TOLERANCE_M), b['endLat'], b['endLng'], TOLERANCE_M) is None:
            return None
    except (TypeError, ValueError):
        return None
    da, db_ = _field(a, 'distanceM'), _field(b, 'distanceM')
    if not da or not db_ or abs(db_ - da) > LENGTH_TOL * da:
        return None
    la, lb = clean_polyline(_field(a, 'polyline')), clean_polyline(_field(b, 'polyline'))
    if la and lb:
        return _shape_gap(la, lb)
    ids = {_field(a, 'id'), _field(b, 'id')} - {None}
    others = [g for g in pool if _field(g, 'id') not in ids]
    for s in (a, b):
        if siblings_of({'id': None, 'sport': family(s), 'startLat': s['startLat'], 'startLng': s['startLng'], 'endLat': s['endLat'],
                        'endLng': s['endLng']}, others):
            return None
    return 0.0


def shared_line(a, b):
    """The share (0 to 1) of the longer of two shapes (lists of [lat, lng]) that runs along the other, within OFF_ROUTE_M of it; 0 when they go
    opposite ways. For two same_segment calls different: one drawn longer, or with another finish (segment_sources.mergeable)."""
    la, lb = _path_length_m(a), _path_length_m(b)
    if la < lb:
        a, b, la = b, a, lb
    if len(b) < 2 or not la:
        return 0.0
    points = _station_points(a, la / 60)
    parts = [k if off <= OFF_ROUTE_M else None for off, k in (_nearest_part(p[0], p[1], b, 0, len(b) - 1) for p in points)]
    steps = [k1 - k0 for k0, k1 in zip(parts, parts[1:]) if k0 is not None and k1 is not None]
    if sum(s > 0 for s in steps) < sum(s < 0 for s in steps):
        return 0.0
    return sum(k is not None for k in parts) / len(parts)


def match_segment_close(activity_streams_json, seg, siblings=()):
    """
    The forgiving second chance for a ride that follows a segment but is not PERFECTLY on it (a stop short of the end marker,
    GPS drift, a lane or path beside the road). Returns (estimated_elapsed_secs, covered_fraction) or None.

    The ride must run along the stored shape in the right order, within CLOSE_TOL_M of it, for at least CLOSE_COVER of its
    length, without wandering (CLOSE_DETOUR) or cutting the bends (CLOSE_MIN_PATH), mostly within CLOSE_MEDIAN_M of the line (not on a road
    beside it), and at a believable speed. The time is the time over the part followed, scaled up
    to the whole segment, so it is an estimate: callers store it with approx=1 and never let it take a PR.
    Segments with no stored shape cannot be matched this way. The streams are JSON text or already parsed (_parsed).
    """
    ll, tm = _track(_parsed(activity_streams_json))
    found = _close_effort(ll, tm, seg, siblings, 0, len(ll)) if ll else None
    return found[:2] if found else None


def match_segment_close_efforts(activity_streams_json, seg, siblings=(), skip=()):
    """Every close match (match_segment_close) on the track, in ride order, as [(estimated_elapsed_secs, covered_fraction, start_index,
    end_index)], each looked for after the one before: a ride round the same loop twice, a little off the line both times, has two. `skip`:
    (start_index, end_index) of the exact efforts (match_segment_efforts), looked for only between them, so a lap is never both."""
    ll, tm = _track(_parsed(activity_streams_json))
    if not ll:
        return []
    out, lo = [], 0
    for s0, s1 in sorted(skip) + [(len(ll), len(ll))]:
        while lo < s0:
            f = _close_effort(ll, tm, seg, siblings, lo, s0)
            if not f:
                break
            out.append(f)
            lo = f[3] + 1
        lo = max(lo, s1 + 1)
    return out


def _close_effort(ll, tm, seg, siblings, lo, hi):
    """match_segment_close on points lo to hi - 1 of a track (_track): (estimated_elapsed_secs, covered_fraction, start_index, end_index) of the
    first stretch there that follows the segment, or None."""
    poly = _poly(seg['polyline'])
    if len(poly) < 4 or hi - lo < 10:
        return None
    seg_len = float(seg['distanceM'] or 0) or _path_length_m(poly)
    if seg_len < CLOSE_MIN_LEN_M:
        return None
    shape, cum = _close_shape(poly)
    shape_len = cum[-1] or 1.0
    cell = 0.0015                                          # ~170 m grid: only ride points near the shape matter
    grid = {(int(q[0] / cell) + di, int(q[1] / cell) + dj) for q in shape for di in (-1, 0, 1) for dj in (-1, 0, 1)}   # each cell and its 8 neighbours
    near = []                                              # (ride index, lat, lng) in ride order
    for i in range(lo, hi):
        la, ln = ll[i][0], ll[i][1]
        if (int(la / cell), int(ln / cell)) in grid:
            near.append((i, la, ln))
    if len(near) < 5:
        return None
    cursor, hits = 0, []                                   # hits: (shape sample k, ride index)
    for k, q in enumerate(shape):
        for pos in range(cursor, len(near)):
            if _fast_m(near[pos][1], near[pos][2], q[0], q[1]) <= CLOSE_TOL_M:
                hits.append((k, near[pos][0]))
                cursor = pos
                break
    if len(hits) < 4:
        return None
    k0, i0 = hits[0]
    k1, i1 = hits[-1]
    span = cum[k1] - cum[k0]
    if span < CLOSE_COVER * shape_len or i1 <= i0:
        return None
    if len(hits) < CLOSE_COVER * (k1 - k0 + 1):            # skipped too much of the stretch it claims to cover
        return None
    path = sum(_fast_m(ll[j][0], ll[j][1], ll[j + 1][0], ll[j + 1][1]) for j in range(i0, i1))
    if not CLOSE_MIN_PATH * span <= path <= CLOSE_DETOUR * span:
        return None
    offs = sorted(_off_line(ll[j][0], ll[j][1], shape) for j in range(i0, i1 + 1))
    if offs[len(offs) // 2] > CLOSE_MEDIAN_M:              # beside the segment, not on it (a road along a trail)
        return None
    if not _on_route(ll, i0, i1, seg, siblings):          # another way between the same ends for part of it
        return None
    secs = tm[i1] - tm[i0]
    if secs <= 0:
        return None
    est = secs * (shape_len / span)
    moving = (_moving_secs(ll, tm, i0, i1) or secs) * (shape_len / span)
    if not (min_speed(seg) <= seg_len / moving and seg_len / est <= MAX_SPEED_MPS[seg_sport(seg)]):
        return None
    return int(round(est)), span / shape_len, i0, i1


def lap_numbers(efforts):
    """{effort id: its lap, 1 for the first time round} for the efforts (rows with id, segmentId, activityId, startSecs) of an activity that
    rode a segment more than once; an activity's only effort on a segment isn't a lap and isn't in it."""
    by = {}
    for e in efforts:
        by.setdefault((e['segmentId'], e['activityId']), []).append(e)
    out = {}
    for laps in by.values():
        if len(laps) > 1:
            for n, e in enumerate(sorted(laps, key=lambda e: (e['startSecs'] is None, e['startSecs'] or 0, e['id'])), 1):
                out[e['id']] = n
    return out


def _refresh_prs(db, segment_id):
    """Mark each rider's personal best. On a ride segment a rider has two, one on a pedal bike and one on an e-bike (services/sports.segment_class),
    so an e-bike ride never takes a pedal PR. An approximate effort never takes one."""
    db.execute('UPDATE SegmentEffort SET isPR=0 WHERE segmentId=?', [segment_id])
    seg = db.execute('SELECT sport FROM Segment WHERE id=?', [segment_id]).fetchone()
    ebike = ebike_sql() if seg and seg_sport(seg) == 'ride' else '0'
    best = {}
    for r in db.execute(f'''
        SELECT e.id, a.riderId, {ebike} AS ebike
        FROM SegmentEffort e
        JOIN SegActivity a ON a.id = e.activityId
        LEFT JOIN Bike b ON b.id = a.bikeId
        WHERE e.segmentId=? AND a.riderId IS NOT NULL AND COALESCE(e.approx, 0) = 0
        ORDER BY e.elapsedSecs ASC, e.id ASC
    ''', [segment_id]):
        best.setdefault((r['riderId'], r['ebike']), r['id'])
    for eid in best.values():
        db.execute('UPDATE SegmentEffort SET isPR=1 WHERE id=?', [eid])


def scan_activity_against_segments(db, activity, segments, track=None, pool=None):
    """Scan one activity against a list of segments (match_activity, then write_matches). Commits nothing. Returns how many segments it is on."""
    return write_matches(db, activity, match_activity(db, activity, segments, track, pool))


def match_activity(db, activity, segments, track=None, pool=None):
    """One activity's laps of each of the segments it rode, as [(segment, [(elapsed, i0, approx, paused), ...], times)], without writing anything (it
    reads the activity's family): write_matches stores them. The streams are parsed once, and a segment the track doesn't reach (seg_reach) is
    skipped without looking at a single point. `track`: (box, cells) when the caller already has them (ActivityTrack). `pool`: every segment,
    when `segments` is only some of them, for their siblings (siblings_of); a dict of segment id to siblings_of will do."""
    found = []
    fam = _activity_family(db, activity)
    if fam is None:                                     # an indoor ride, a swim, ...: no segments
        return found
    segments = [s for s in segments if seg_sport(s) == fam]    # rides (pedal and e-bike) only match ride segments, walks, runs and hikes foot ones
    if not segments:
        return found
    streams = _parsed(activity['streams'])
    if track:
        box, cells = track
    else:
        ll = (streams.get('latlng') or {}).get('data') or []
        try:
            box = tracks.box_of(ll)
        except (TypeError, ValueError, IndexError):
            box = None                                  # a bad point somewhere: no box, so nothing is skipped and the matchers decide as before
        cells = tracks.cells_of(ll) if box and len(segments) > 1 else None   # for one segment, the box alone is cheaper than the cells
    points = times = None
    from services import uplift
    lifts = uplift.spans_of(db, activity['id'])         # an uplift day: an effort partly on a lift or in the van isn't the athlete's
    lift_times = _track(streams)[1] if lifts else None
    for seg in segments:
        if not can_reach(box, cells, seg_reach(seg)):
            continue
        sib = pool.get(seg['id'], ()) if isinstance(pool, dict) else siblings_of(seg, pool if pool is not None else segments)
        exact = match_segment_efforts(streams, seg, sib)
        close = match_segment_close_efforts(streams, seg, sib, skip=[(f[1], f[2]) for f in exact])   # not perfectly on it, but clearly rode it
        if lifts:
            exact = [f for f in exact if not uplift.overlaps(lift_times, f[1], f[2], lifts)]
            close = [f for f in close if not uplift.overlaps(lift_times, f[2], f[3], lifts)]
        if not exact and not close:
            continue
        if times is None:
            points, times = _track(streams)
        laps = [(secs, i0, approx, paused_secs(points, times, i0, i1, fam))
                for secs, i0, i1, approx in [(*f, 0) for f in exact] + [(f[0], f[2], f[3], 1) for f in close]]
        found.append((seg, sorted(laps, key=lambda f: f[1]), times))
    return found


def _to_match(db, act_id):
    """An activity's row, as match_activity wants it."""
    return db.execute(f'SELECT id, startDateLocal, {_streams.sql()}, sportType FROM Activity WHERE id=?', [act_id]).fetchone()


def write_matches(db, activity, found):
    """Store what match_activity found for one activity: each segment's laps replace the ones it had. Does not commit. Returns how many
    segments."""
    for seg, laps, times in found:
        dist_m = seg['distanceM'] or 0
        db.execute('DELETE FROM SegmentEffort WHERE segmentId=? AND activityId=?', [seg['id'], activity['id']])   # its laps as they are now
        db.executemany('''
            INSERT INTO SegmentEffort
              (segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, approx, startSecs, pausedSecs)
            VALUES (?,?,?,?,?,?,?,?)
        ''', [(seg['id'], activity['id'], str(activity['startDateLocal'] or '')[:10], elapsed,
               dist_m / elapsed if dist_m and elapsed else None, approx, times[i0], paused) for elapsed, i0, approx, paused in laps])
    return len(found)


def effort_span(points, times, e, at=None):
    """(first point, last point) of a stored effort on its activity's track, or None when it isn't there. e has its startSecs, elapsedSecs and
    approx, and its segment's sport, distanceM, elevationGainM and polyline. It matches nothing again: an exact effort runs from startSecs for
    elapsedSecs, and an approximate one, whose time is scaled up, to where _close_effort ends it. at: first_points, for more than one effort."""
    if e['startSecs'] is None:
        return None
    at = at or first_points(times)
    i0, i1 = at.get(e['startSecs']), at.get(e['startSecs'] + e['elapsedSecs'])
    if e['approx'] and i0 is not None:
        close = _close_effort(points, times, e, (), i0, len(points))
        i1 = close[3] if close else None
    return (i0, i1) if i0 is not None and i1 is not None else None


def first_points(times):
    """{second: the first point of a track at it}."""
    return {t: i for i, t in reversed(list(enumerate(times)))}


def fill_paused(db):
    """SegmentEffort.pausedSecs for the efforts that have none (stored before it was kept), from their activities' tracks
    (effort_span). One that can't be found on its track stays NULL, and shows no paused time. Reads one activity's streams at a time. Once
    (Settings.segmentPausedDone). Commits."""
    s = db.execute('SELECT segmentPausedDone FROM Settings WHERE id=1').fetchone()
    if not s or s[0]:
        return
    rows = {}
    for e in db.execute('''SELECT e.id, e.activityId, e.elapsedSecs, e.startSecs, e.approx, s.sport, s.distanceM, s.elevationGainM, s.polyline
                           FROM SegmentEffort e JOIN Segment s ON s.id = e.segmentId
                           WHERE e.pausedSecs IS NULL AND e.startSecs IS NOT NULL''').fetchall():
        rows.setdefault(e['activityId'], []).append(e)
    for aid, efforts in batches.each(db, rows.items()):
        r = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [aid]).fetchone()
        points, times = _track(_parsed(r[0])) if r and r[0] else (None, None)
        if not points:
            continue
        at = first_points(times)
        for e in efforts:
            span = effort_span(points, times, e, at)
            if span:
                db.execute('UPDATE SegmentEffort SET pausedSecs=? WHERE id=?', [paused_secs(points, times, *span, seg_sport(e)), e['id']])
    db.execute('UPDATE Settings SET segmentPausedDone=1 WHERE id=1')
    db.commit()


def scan_all_activities(db, segment_ids=None, on_batch=None):
    """
    Scan every activity against all (or specific) segments.
    Returns the number of activities with a GPS track (all of them were considered).

    Only the activities whose track box (services/tracks.py) reaches one of the segments, and of a family that has segments among them, have their
    streams read, _BATCH at a time: a new segment on a big history reads a few dozen rides, not all of them. Each batch is matched before anything
    is written (match_activity), then written and committed at once, so the write lock is held for the writes alone: holding it through the
    matching made a page's save wait seconds behind a full scan. The PRs are picked at the end, a segment at a time. on_batch(done, total), with
    the activities read so far of those near enough, before each batch's commit (the Status and logs page's progress bar).
    """
    if segment_ids:
        placeholders = ','.join('?' * len(segment_ids))
        segments = db.execute(
            f'SELECT * FROM Segment WHERE id IN ({placeholders})', segment_ids
        ).fetchall()
    else:
        segments = db.execute('SELECT * FROM Segment').fetchall()

    if not segments:
        return 0

    seg_ids = [s['id'] for s in segments]
    db.commit()
    marks = ','.join('?' * len(seg_ids))
    had = {(r[0], r[1]) for r in db.execute(f'SELECT segmentId, activityId FROM SegmentEffort WHERE segmentId IN ({marks})', seg_ids)}
    tracks.fill(db)                                       # every sport: rides and runs alike are Activity rows
    by_fam = {}
    for seg in segments:
        by_fam.setdefault(seg_sport(seg), []).append(seg_reach(seg))
    with_gps, todo = 0, {}
    for r in db.execute('SELECT t.activityId, t.minLat, t.maxLat, t.minLng, t.maxLng, t.cells, a.sportType FROM ActivityTrack t '
                        'JOIN Activity a ON a.id = t.activityId WHERE t.minLat IS NOT NULL').fetchall():
        with_gps += 1
        reaches = by_fam.get(segment_family(r['sportType']))
        if not reaches:
            continue
        box = (r['minLat'], r['maxLat'], r['minLng'], r['maxLng'])
        cells = set(r['cells'].split()) if r['cells'] else None
        if any(can_reach(box, cells, reach) for reach in reaches):
            todo[r['activityId']] = (box, cells)

    every = db.execute('SELECT * FROM Segment').fetchall() if segment_ids else segments
    sibs = {seg['id']: siblings_of(seg, every) for seg in segments}
    ids_all = list(todo)
    if on_batch:
        on_batch(0, len(ids_all))
        db.commit()
    # Each activity's laps replace its old ones as its batch is written, and the efforts it had that the scan didn't find again (an activity no
    # longer near enough, of another sport since the segment's changed, or matched by looser rules once) go at the end: the leaderboards stay
    # whole while it runs, which a page can now see, as the scan is in the background. Efforts an import adds meanwhile aren't in `had`: kept.
    found_again = set()
    done = 0
    for ids in batches.of(ids_all, _BATCH):
        acts = db.execute(f"SELECT id, startDateLocal, {_streams.sql()}, sportType FROM Activity WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        found = [(act, match_activity(db, act, segments, track=todo[act['id']], pool=sibs)) for act in acts]
        for act, f in found:
            write_matches(db, act, f)
            found_again.update((seg['id'], act['id']) for seg, _laps, _times in f)
        done += len(ids)
        if on_batch:
            on_batch(done, len(ids_all))
        db.commit()

    gone = had - found_again
    for sid in seg_ids:
        db.executemany('DELETE FROM SegmentEffort WHERE segmentId=? AND activityId=?', [g for g in gone if g[0] == sid])
        _refresh_prs(db, sid)
        db.commit()
    log.info('Segment scan complete — %d activities with GPS, %d near enough to read, %d segments', with_gps, len(todo), len(segments))
    return with_gps


def scan_new_ride(db, act_id):
    """Match one freshly stored ride against every segment and refresh PRs. Call after any ingest path; never raises, does not commit."""
    try:
        act = db.execute(f'SELECT id, startDateLocal, {_streams.sql()}, sportType FROM Activity WHERE id=?', [act_id]).fetchone()
        segments = db.execute('SELECT * FROM Segment').fetchall()
        if not act or not act['streams'] or not segments:
            return 0
        n = scan_activity_against_segments(db, act, segments)
        if n:                                           # only the segments it is on can have a new PR
            for (sid,) in db.execute('SELECT segmentId FROM SegmentEffort WHERE activityId=?', [act_id]).fetchall():
                _refresh_prs(db, sid)
        return n
    except Exception:
        return 0


def rescan_activity(db, act_id):
    """Match one activity again from scratch, against the segments of its family as it is now (its sport changed), and re-pick the PRs of every
    segment it was or now is on. Returns how many it matched. Does not commit."""
    old = [r[0] for r in db.execute('SELECT DISTINCT segmentId FROM SegmentEffort WHERE activityId=?', [act_id])]
    db.execute('DELETE FROM SegmentEffort WHERE activityId=?', [act_id])
    act = db.execute(f'SELECT id, startDateLocal, {_streams.sql()}, sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    fam = _activity_family(db, act) if act and act['streams'] else None
    segs = db.execute("SELECT * FROM Segment WHERE COALESCE(sport, 'ride') = ?", [fam]).fetchall() if fam else []
    n = scan_activity_against_segments(db, act, segs) if segs else 0
    new = [r[0] for r in db.execute('SELECT segmentId FROM SegmentEffort WHERE activityId=?', [act_id])]
    for sid in set(old) | set(new):
        _refresh_prs(db, sid)
    return n


def reclassed(db, act_id, before):
    """After an activity's sport or bike changed: `before` is its services/sports.segment_class from before the change. A new family (a ride
    becoming an indoor ride or a walk) means new segments, so it is matched again; a pedal ride becoming an e-bike ride, or back, stays on the same
    segments but races for the other PR, so those are picked again. Does not commit."""
    now = class_of(db, act_id)
    if now == before:
        return
    fam = {'bike': 'ride', 'ebike': 'ride'}
    if fam.get(now, now) != fam.get(before, before):
        rescan_activity(db, act_id)
        return
    for r in db.execute('SELECT DISTINCT segmentId FROM SegmentEffort WHERE activityId=?', [act_id]).fetchall():
        _refresh_prs(db, r[0])


def regroup(db):
    """Run once (Settings.segmentFamiliesDone), when segments went from ride / run to ride / on foot: run segments become foot segments; efforts
    that are now on the wrong family's segments go (walks, hikes, indoor rides, swims, ... on ride segments); every walk, run and hike is matched
    against the foot segments (walks never were, and the slowest efforts were turned away); and every PR is picked again.
    Commits. Returns {'ran', 'removed', 'foot', 'scanned', 'prs_moved'}."""
    s = db.execute('SELECT segmentFamiliesDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentFamiliesDone']:
        return {'ran': False}
    db.execute("UPDATE Segment SET sport='foot' WHERE sport='run'")
    db.execute("UPDATE Segment SET sport='ride' WHERE sport IS NULL OR sport NOT IN ('ride', 'eride', 'foot')")
    prs = {(r[0], r[1]) for r in db.execute('SELECT segmentId, activityId FROM SegmentEffort WHERE isPR=1')}
    seg_fam = {r[0]: r[1] for r in db.execute('SELECT id, sport FROM Segment')}
    fams = {}
    removed = 0
    for e in batches.each(db, db.execute('SELECT id, segmentId, activityId FROM SegmentEffort').fetchall()):
        if e['activityId'] not in fams:
            fams[e['activityId']] = family_of(db, e['activityId'])
        if fams[e['activityId']] != seg_fam.get(e['segmentId']):
            db.execute('DELETE FROM SegmentEffort WHERE id=?', [e['id']])
            removed += 1
    foot = db.execute("SELECT * FROM Segment WHERE sport='foot'").fetchall()
    scanned = found = 0
    if foot:
        before = db.execute("SELECT COUNT(*) FROM SegmentEffort e JOIN Segment s ON s.id=e.segmentId WHERE s.sport='foot'").fetchone()[0]
        sibs = {g['id']: siblings_of(g, foot) for g in foot}
        on_foot = [r[0] for r in db.execute(f"SELECT id, sportType FROM Activity WHERE {_streams.has_sql()}") if segment_family(r[1]) == 'foot']
        for aid in batches.each(db, on_foot):
            scan_activity_against_segments(db, _to_match(db, aid), foot, pool=sibs)
            scanned += 1
        found = db.execute("SELECT COUNT(*) FROM SegmentEffort e JOIN Segment s ON s.id=e.segmentId WHERE s.sport='foot'").fetchone()[0] - before
    for sid in batches.each(db, seg_fam):
        _refresh_prs(db, sid)
    after = {(r[0], r[1]) for r in db.execute('SELECT segmentId, activityId FROM SegmentEffort WHERE isPR=1')}
    moved = len(after - prs)                             # PRs now held by another effort (a rider can hold a pedal and an e-bike PR on one segment)
    db.execute('UPDATE Settings SET segmentFamiliesDone=1 WHERE id=1')
    db.commit()
    if removed or found or moved:
        log.warning('Segment families: %d efforts left segments of another family, %d new efforts on foot segments, %d PRs moved', removed, found, moved)
    return {'ran': True, 'removed': removed, 'foot': found, 'scanned': scanned, 'prs_moved': moved}


def merge_bikes(db):
    """Run once (Settings.segmentBikesMergedDone): 0.7.3's e-bike segments become ride segments. Pedal rides are matched against the segments that
    were e-bike ones, e-bike rides against those that were always ride ones, and every ride segment's PRs are picked again, one pedal and one e-bike
    PR per rider (_refresh_prs). Stopped partway, which segments were e-bike ones is gone: repair_matching, due then too, matches them all.
    Commits. Returns {'ran', 'merged', 'found', 'scanned', 'prs_moved'}."""
    s = db.execute('SELECT segmentBikesMergedDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentBikesMergedDone']:
        return {'ran': False}
    was_e = {r[0] for r in db.execute("SELECT id FROM Segment WHERE sport='eride'")}
    db.execute("UPDATE Segment SET sport='ride' WHERE sport='eride'")
    rides = db.execute("SELECT * FROM Segment WHERE COALESCE(sport, 'ride') = 'ride'").fetchall()
    prs = {r[0] for r in db.execute("SELECT e.id FROM SegmentEffort e JOIN Segment s ON s.id=e.segmentId WHERE e.isPR=1 AND COALESCE(s.sport, 'ride')='ride'")}
    found = scanned = 0
    if rides:
        before = db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]
        sibs = {g['id']: siblings_of(g, rides) for g in rides}
        for (aid,) in batches.each(db, db.execute(f'SELECT id FROM Activity WHERE {_streams.has_sql()}').fetchall()):
            cls = class_of(db, aid)
            if cls not in ('bike', 'ebike'):
                continue
            new_to_it = [g for g in rides if (g['id'] in was_e) == (cls == 'bike')]
            if new_to_it:
                scan_activity_against_segments(db, _to_match(db, aid), new_to_it, pool=sibs)
                scanned += 1
        found = db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0] - before
        for g in batches.each(db, rides):
            _refresh_prs(db, g['id'])
    after = {r[0] for r in db.execute("SELECT e.id FROM SegmentEffort e JOIN Segment s ON s.id=e.segmentId WHERE e.isPR=1 AND COALESCE(s.sport, 'ride')='ride'")}
    moved = len(after - prs)                             # PRs now held by another effort, or held for the first time (an e-bike PR on an old ride segment)
    db.execute('UPDATE Settings SET segmentBikesMergedDone=1 WHERE id=1')
    db.commit()
    if was_e or found or moved:
        log.warning('Segment bikes merged: %d e-bike segments became ride segments, %d new efforts, %d PRs changed', len(was_e), found, moved)
    return {'ran': True, 'merged': len(was_e), 'found': found, 'scanned': scanned, 'prs_moved': moved}


def repair_matching(db):
    """Run once (Settings.segmentMatchFixDone), for 0.7.7's matching fixes: loop segments a Strava import collapsed to a few metres are cut again
    from the activity they were made on (shape_from_streams); streams with records from before the first GPS fix are realigned where that's
    certain (realign); then every segment is matched again from scratch (scan_all_activities) under the new rules: the end looked for only after
    MIN_COVERED of the length, no close matching of short segments or of a straighter line nearby, and MAX_SPEED_MPS. Commits.
    Returns {'ran', 'loops', 'realigned', 'misaligned', 'before', 'after', 'prs_moved'}."""
    s = db.execute('SELECT segmentMatchFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentMatchFixDone']:
        return {'ran': False}
    loops = 0
    for seg in db.execute('SELECT * FROM Segment WHERE friendId IS NULL AND sourceActivityId IS NOT NULL AND COALESCE(distanceM, 0) < ?',
                          [3 * TOLERANCE_M]).fetchall():
        if _haversine(seg['startLat'], seg['startLng'], seg['endLat'], seg['endLng']) >= LOOP_GAP_M:
            continue
        r = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [seg['sourceActivityId']]).fetchone()
        shape = shape_from_streams(r[0], (seg['startLat'], seg['startLng']), (seg['endLat'], seg['endLng'])) if r and r[0] else None
        if shape and shape[1] > (seg['distanceM'] or 0) * 2:
            db.execute('UPDATE Segment SET polyline=?, distanceM=?, elevationGainM=? WHERE id=?', [json.dumps(shape[0]), shape[1], shape[2], seg['id']])
            loops += 1
    db.commit()
    realigned = misaligned = 0
    ids = [r[0] for r in db.execute(f"SELECT id FROM Activity WHERE {_streams.has_sql()}")]
    for chunk in batches.of(ids, _BATCH):
        for aid, raw in db.execute(f"SELECT id, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            st = _parsed(raw)
            ll, tm = (st.get('latlng') or {}).get('data') or [], (st.get('time') or {}).get('data') or []
            if not ll or not tm or len(ll) == len(tm):
                continue
            fixed = realign(st)
            if fixed:
                _streams.save(db, aid, fixed)
                realigned += 1
            elif abs(len(ll) - len(tm)) > MISALIGNED_MAX:
                misaligned += 1
        db.commit()
    held = lambda: {(r[0], r[1]) for r in db.execute('SELECT segmentId, activityId FROM SegmentEffort WHERE isPR=1')}   # efforts get new ids
    prs = held()
    before = db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]
    scan_all_activities(db)
    after = db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]
    moved = len(held() - prs)                            # PRs now held by another activity, or held for the first time
    db.execute('UPDATE Settings SET segmentMatchFixDone=1 WHERE id=1')
    db.commit()
    log.warning('Segment matching repaired: %d loop segments cut again, %d tracks realigned, %d left out of step, efforts %d -> %d',
                loops, realigned, misaligned, before, after)
    return {'ran': True, 'loops': loops, 'realigned': realigned, 'misaligned': misaligned, 'before': before, 'after': after, 'prs_moved': moved}



def rematch_climbs(db):
    """Run once (Settings.segmentClimbFloorDone), when the speed floor started to drop on a climb (min_speed): the segments steep enough for that
    are matched again, so the slow efforts up them MIN_SPEED_MPS turned away are found (pushing up a steep climb). The floor only went down, so
    efforts are only added. Commits. Returns {'ran', 'segments', 'found'}."""
    s = db.execute('SELECT segmentClimbFloorDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentClimbFloorDone']:
        return {'ran': False}
    ids = [g['id'] for g in db.execute('SELECT * FROM Segment').fetchall() if min_speed(g) < MIN_SPEED_MPS[seg_sport(g)]]
    found = 0
    if ids:
        before = db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]
        scan_all_activities(db, ids)
        found = db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0] - before
    db.execute('UPDATE Settings SET segmentClimbFloorDone=1 WHERE id=1')
    db.commit()
    if found:
        log.warning('Slow climbs: %d steep segments matched again, %d new efforts', len(ids), found)
    return {'ran': True, 'segments': len(ids), 'found': found}


def _rematch_every(db):
    """Match every segment again from scratch (scan_all_activities) and count what changed, by segment and activity: {'segments', 'found' (new
    ones), 'removed', 'shorter' (best times), 'laps' (more efforts on one activity than before), 'prs_moved'}. Commits."""
    n = db.execute('SELECT COUNT(*) FROM Segment').fetchone()[0]
    out = {'segments': n, 'found': 0, 'removed': 0, 'shorter': 0, 'laps': 0, 'prs_moved': 0}
    if not n:
        return out
    held = lambda: {(r[0], r[1]) for r in db.execute('SELECT segmentId, activityId FROM SegmentEffort WHERE isPR=1')}   # efforts get new ids
    efforts = lambda: {(r[0], r[1]): (r[2], r[3]) for r in db.execute('SELECT segmentId, activityId, MIN(elapsedSecs), COUNT(*) FROM SegmentEffort '
                                                                     'GROUP BY segmentId, activityId')}
    was = efforts()
    prs = held()
    scan_all_activities(db)
    now = efforts()
    out['found'] = len(now.keys() - was.keys())
    out['removed'] = len(was.keys() - now.keys())
    out['shorter'] = sum(1 for k, t in now.items() if k in was and t[0] < was[k][0])
    out['laps'] = sum(t[1] - was.get(k, (0, 1))[1] for k, t in now.items() if t[1] > was.get(k, (0, 1))[1])
    out['prs_moved'] = len(held() - prs)
    return out


def rematch_stops(db):
    """Run once (Settings.segmentStopsDone), when the speed floor started to leave out the stops (_moving_secs) and an effort stopped taking a
    wait at the start or finish (_past_wait): every segment is matched again from scratch. Stops part way along (half way down a trail) had
    turned efforts away, even on the ride a segment was made on; waits at the top or bottom had made times too long. Efforts are only added;
    times with a wait at a marker get shorter, and an approximate effort with a stop on it becomes an exact one, the stop in its time. Commits.
    Returns {'ran', 'segments', 'found', 'shorter', 'prs_moved'}. rematch_routes does this too, when it runs first."""
    s = db.execute('SELECT segmentStopsDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentStopsDone']:
        return {'ran': False}
    res = _rematch_every(db)
    db.execute('UPDATE Settings SET segmentStopsDone=1 WHERE id=1')
    db.commit()
    if res['found'] or res['shorter']:
        log.warning('Segment stops: %d segments matched again, %d new efforts, %d shorter times, %d PRs changed',
                    res['segments'], res['found'], res['shorter'], res['prs_moved'])
    return {'ran': True, **{k: res[k] for k in ('segments', 'found', 'shorter', 'prs_moved')}}


def rematch_routes(db):
    """Run once (Settings.segmentRouteDone), when an effort had to follow the segment's shape, not only pass its ends and checkpoints
    (_on_route): every segment is matched again from scratch, and efforts that took another way between the same ends go. When rematch_stops
    hadn't run yet, this one scan does its work too and marks it done, and rematch_laps' the same way. Commits. Returns {'ran', 'stops',
    'segments', 'found', 'removed', 'shorter', 'laps', 'prs_moved'}: `stops` when it did rematch_stops' work."""
    s = db.execute('SELECT segmentRouteDone, segmentStopsDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentRouteDone']:
        return {'ran': False}
    res = _rematch_every(db)
    db.execute('UPDATE Settings SET segmentRouteDone=1, segmentStopsDone=1, segmentLapsDone=1 WHERE id=1')
    db.commit()
    if res['found'] or res['removed'] or res['shorter'] or res['laps']:
        log.warning('Segment routes: %d segments matched again, %d efforts on another way removed, %d new, %d more laps, %d shorter times, '
                    '%d PRs changed', res['segments'], res['removed'], res['found'], res['laps'], res['shorter'], res['prs_moved'])
    return {'ran': True, 'stops': not s['segmentStopsDone'], **res}


def rematch_laps(db):
    """Run once (Settings.segmentLapsDone), when every lap of a segment on one activity became an effort of its own (match_segment_efforts),
    where only the fastest was kept: every segment is matched again from scratch, so the other laps are found. rematch_routes does this too,
    when it runs first. Commits. Returns {'ran', 'segments', 'found', 'laps', 'prs_moved'}."""
    s = db.execute('SELECT segmentLapsDone FROM Settings WHERE id=1').fetchone()
    if not s or s['segmentLapsDone']:
        return {'ran': False}
    res = _rematch_every(db)
    db.execute('UPDATE Settings SET segmentLapsDone=1 WHERE id=1')
    db.commit()
    if res['laps'] or res['found']:
        log.warning('Segment laps: %d segments matched again, %d more laps, %d new efforts, %d PRs changed',
                    res['segments'], res['laps'], res['found'], res['prs_moved'])
    return {'ran': True, **{k: res[k] for k in ('segments', 'found', 'laps', 'prs_moved')}}

# ---------- segments from a Strava export (segments.csv) ----------
IMPORT_TOL_M = 50       # a Strava segment's ends sit on the track it was drawn on; allow for a different recording of the same road
ON_LINE_M = 20          # ... and an end further than this from its line goes onto it (_ends_on_line), well within TOLERANCE_M, so the passes match
LOOP_GAP_M = 20         # a segment whose ends are closer than this is a loop: it ends where it started, after going round


def shape_from_streams(streams, start, end, tol_m=IMPORT_TOL_M, rise=False):
    """(polyline, distance_m, elevation_gain_m) of the stretch of a track from near `start` to near `end` after it, or None if the track doesn't
    go from one to the other. Of every pass by the start, the one that comes closest to both ends is taken (a Strava segment's ends are points
    of the track it was drawn on, so another pass that only skirts them is a different line); of passes as close as that, the shortest, so a
    loop that passes the start twice gives the segment, not the loop. A loop segment (ends within LOOP_GAP_M) starts inside its own end zone,
    so its end is looked for only once the track has left that zone: otherwise it is the next point, and the segment a few metres long.
    rise: a fourth item, the altitude at its end less that at its start (None without altitudes), for average_shape."""
    s = _parsed(streams)
    ll = (s.get('latlng') or {}).get('data') or []
    alt = (s.get('altitude') or {}).get('data') or []
    pts, els = [], []
    for i, p in enumerate(ll):
        c = valid_coord(p[0], p[1]) if isinstance(p, (list, tuple)) and len(p) >= 2 else None
        if c:
            pts.append(c)
            els.append(alt[i] if i < len(alt) and isinstance(alt[i], (int, float)) else None)
    if len(pts) < 2:
        return None
    sw, ew = _window(start[0], start[1], tol_m), _window(end[0], end[1], tol_m)
    loop = _haversine(start[0], start[1], end[0], end[1]) < LOOP_GAP_M
    ds = [_near(sw, la, ln, tol_m) for la, ln in pts]
    de = [_near(ew, la, ln, tol_m) for la, ln in pts]
    found = []                                          # (how far from the two ends, length, si, ei) of each pass
    i, n = 0, len(pts)
    while i < n:
        if ds[i] is None:
            i += 1
            continue
        j = i                                           # one pass through the start zone: its closest point
        while j + 1 < n and ds[j + 1] is not None:
            j += 1
        si = min(range(i, j + 1), key=lambda k: ds[k])
        k = si + 1
        if loop:
            while k < n and de[k] is not None:        # still where it started: go round first
                k += 1
        while k < n and de[k] is None:
            k += 1
        if k < n:
            m = k
            while m + 1 < n and de[m + 1] is not None:
                m += 1
            ei = min(range(k, m + 1), key=lambda q: de[q])
            if ei > si:
                found.append((ds[si] + de[ei], _path_length_m(pts[si:ei + 1]), si, ei))
        i = j + 1
    if not found:
        return None
    closest = min(f[0] for f in found)
    _, length, si, ei = min((f for f in found if f[0] <= closest + 10), key=lambda f: f[1])
    shape = clean_polyline(pts[si:ei + 1], max_points=400)
    if not shape:
        return None
    gain, last = 0.0, None
    for e in els[si:ei + 1]:
        if e is None:
            continue
        if last is not None and e > last:
            gain += e - last
        last = e
    out = shape, round(length, 1), (round(gain, 1) if last is not None else None)
    if rise:
        known = [e for e in els[si:ei + 1] if e is not None]
        out += (round(known[-1] - known[0], 1) if known else None,)
    return out


def _tracks_through(db, start, end, limit=40):
    """Ids of activities that go by both points, newest first: the ones worth reading to find a segment's shape. Their track box holds both,
    give or take IMPORT_TOL_M (shape_from_streams takes a pass that near: a track just to one side of a straight segment's ends), and their
    simplified line (ActivityTrack.lineHd, within tracks.SIMPLIFY_HD_M of the track) comes that near both, so a track that only crosses the
    box isn't read (its streams are most of a megabyte)."""
    tracks.fill(db)
    pad_lat = IMPORT_TOL_M / _M_PER_DEG
    pad_lng = pad_lat / max(0.01, cos(radians(max(abs(start[0]), abs(end[0])))))
    lo_lat, hi_lat = min(start[0], end[0]) + pad_lat, max(start[0], end[0]) - pad_lat
    lo_lng, hi_lng = min(start[1], end[1]) + pad_lng, max(start[1], end[1]) - pad_lng
    near = IMPORT_TOL_M + tracks.SIMPLIFY_HD_M
    out = []
    for aid, line in db.execute(
            'SELECT t.activityId, t.lineHd FROM ActivityTrack t JOIN Activity a ON a.id = t.activityId '
            'WHERE t.minLat <= ? AND t.maxLat >= ? AND t.minLng <= ? AND t.maxLng >= ? ORDER BY a.startDateLocal DESC',
            [lo_lat, hi_lat, lo_lng, hi_lng]):
        pts = clean_polyline(line, max_points=10 ** 6) if line else None
        if pts and (_off_line(start[0], start[1], pts) > near or _off_line(end[0], end[1], pts) > near):
            continue                                    # no line (an old row): read it, as before
        out.append(aid)
        if len(out) >= limit:
            break
    return out


AVERAGE_PASSES = 9      # an imported segment's shape is the median of up to this many passes of it (the one it was made on and the newest)
AVERAGE_STEP_M = 5      # ... taken at stations this far apart along the reference pass (further on a long segment: at most 400 of them)
AVERAGE_LENGTH_TOL = 0.15   # a pass is averaged in only when its length is within this share of the reference's (on a short segment whose
                            # ends are closer than 2 x IMPORT_TOL_M, a track can go from one end zone to the other in a few metres) ...
AVERAGE_OFF_M = 8           # ... and half of it is within this of the reference. GPS wander strays from a line for a stretch, while another
                            # line beside it (a trail centre's left and right lines, a path beside a road) runs a steady distance off; in two
                            # real exports, passes of one line ran a median 0.5-8 m from each other, and a line beside it 11-30 m off, often
                            # never far enough for long enough for _shape_gap to call it another line


def _station_points(shape, step):
    """Points every `step` metres along a shape, its two ends included."""
    out, need = [shape[0]], step                       # need: metres still to go to the next station
    for a, b in zip(shape, shape[1:]):
        d, pos = _fast_m(a[0], a[1], b[0], b[1]), 0.0
        while need <= d - pos:
            pos += need
            out.append([a[0] + (b[0] - a[0]) * pos / d, a[1] + (b[1] - a[1]) * pos / d])
            need = step
        need -= d - pos
    if _fast_m(out[-1][0], out[-1][1], shape[-1][0], shape[-1][1]) > step / 4:
        out.append(shape[-1])
    else:
        out[-1] = shape[-1]
    return out


def _foot_of(lat, lng, shape, k):
    """The nearest point to (lat, lng) on the shape's line shape[k] - shape[k + 1]."""
    kx, ky = cos(radians(lat)), 1.0
    a, b = shape[k], shape[k + 1]
    ax, ay, bx, by = (a[1] - lng) * kx, (a[0] - lat) * ky, (b[1] - lng) * kx, (b[0] - lat) * ky
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L))
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]


def _typical_off(a, b):
    """How far shape a typically runs from shape b: the median, by distance along a, of its distance from b."""
    offs = sorted((off, step) for step, off in _offsets(a, 0, len(a) - 1, b))
    half, run = sum(step for _, step in offs) / 2, 0.0
    for off, step in offs:
        run += step
        if run >= half:
            return off
    return 0.0


def _one_line(a, len_a, b, len_b):
    """Are shapes a and b (lists of [lat, lng], len_* their lengths in metres) one line, as far as GPS can tell? Their lengths within
    AVERAGE_LENGTH_TOL, no long stretch apart (_shape_gap), and a running a median of no more than AVERAGE_OFF_M from b: a line beside it, the
    other way down the same hill from the same start, isn't."""
    return (abs(len_a - len_b) <= AVERAGE_LENGTH_TOL * max(len_a, len_b) and _shape_gap(a, b) is not None
            and _typical_off(a, b) <= AVERAGE_OFF_M)


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def average_shape(passes, ref=None):
    """(polyline, distance_m, elevation_gain_m) of a segment from several passes along it (each as shape_from_streams gives it with rise),
    so that one pass's GPS wander, a detour or the drift of a pause isn't the segment's line. The reference pass is `ref` (an index: the
    activity the segment was made on, whose line Strava drew it from), else the one most others agree with (on a tie, the first). A pass agrees
    when it is one line with the other (_shape_gap: no stretch further than SHAPE_APART_M apart) and its length within AVERAGE_LENGTH_TOL of
    it, and it runs a median of no more than AVERAGE_OFF_M from it; one that doesn't, a detour, another line beside it or the other way round,
    is left out. At each station along the reference, every pass left gives its nearest point, and the shape is their median, point by point,
    its length the shape's own. Altitude noise only ever adds climb (on a real export,
    2011's phone tracks climb 35-45 m down a hill a newer one climbs 6 m on, and a median of those is still noise), so the climb is the least
    of theirs, though no less than the median of their rises from start to end (a track whose altimeter read flat). With only the reference
    left, it is that pass as it was. Returns (shape, the reference's index)."""
    shapes = [p[0] for p in passes]

    def agrees(i, j):
        return _one_line(shapes[i], passes[i][1], shapes[j], passes[j][1])
    if ref is None:
        agree = [[False] * len(passes) for _ in passes]
        for i in range(len(passes)):
            for j in range(i + 1, len(passes)):
                agree[i][j] = agree[j][i] = agrees(i, j)
        ref = max(range(len(passes)), key=lambda i: (sum(agree[i]), -i))
        kept = [i for i in range(len(passes)) if i == ref or agree[ref][i]]
    else:
        kept = [i for i in range(len(passes)) if i == ref or agrees(i, ref)]
    if len(kept) < 2:
        return passes[ref][:3], ref
    stations = _station_points(shapes[ref], max(AVERAGE_STEP_M, passes[ref][1] / 400))
    columns = []
    for i in kept:                                      # each pass runs along the reference: look near where it was last, then all of it
        other, n, k, col = shapes[i], len(shapes[i]) - 1, 0, []
        for lat, lng in stations:
            d, k2 = _nearest_part(lat, lng, other, max(0, k - 3), min(n, k + 12))
            if d > ROUTE_NEAR_M:
                d, k2 = _nearest_part(lat, lng, other, 0, n)
            k = k2
            col.append(_foot_of(lat, lng, other, k))
        columns.append(col)
    line = [[_median([c[s][0] for c in columns]), _median([c[s][1] for c in columns])] for s in range(len(stations))]
    shape = clean_polyline([[round(la, 6), round(ln, 6)] for la, ln in line], max_points=400)
    if not shape:
        return passes[ref][:3], ref
    gains = [passes[i][2] for i in kept if passes[i][2] is not None]
    rises = [passes[i][3] for i in kept if len(passes[i]) > 3 and passes[i][3] is not None]
    gain = max(min(gains), _median(rises) if rises else 0.0) if gains else None
    return (shape, round(_path_length_m(shape), 1), None if gain is None else round(gain, 1)), ref


def _ends_on_line(start, end, poly, tol_m=ON_LINE_M):
    """A Strava segment's ends, each moved to the end of its line here (poly) when it is further than tol_m from it. The import takes a track
    within IMPORT_TOL_M of the ends, but an exact effort must come within TOLERANCE_M: left where Strava had them, no activity matched a short
    segment (under CLOSE_MIN_LEN_M), not even the one it was cut from."""
    return tuple(tuple(q) if _haversine(p[0], p[1], q[0], q[1]) > tol_m else tuple(p) for p, q in ((start, poly[0]), (end, poly[-1])))


def _segment_here(db, start, end, fam, shape=None, tol_m=TOLERANCE_M):
    """True if a segment of this family (a ride segment and a foot one can start and end in the same places) with both ends within tol_m of
    these is already saved, and, given a shape (polyline, distance_m), on the same line (_one_line): two Strava segments down a hill from the
    same start to the same finish by different lines are two segments. One saved with no line, or no length, is taken to be the same.
    Given a shape, one saved with its ends on its line (_ends_on_line) is found too."""
    if shape:
        moved = _ends_on_line(start, end, shape[0], ON_LINE_M / 2)      # half: the line can be a few metres off the one saved then
        if moved != (tuple(start), tuple(end)) and _segment_at(db, *moved, fam, shape, tol_m):
            return True
    return _segment_at(db, start, end, fam, shape, tol_m)


def _segment_at(db, start, end, fam, shape, tol_m):
    """_segment_here for these very ends."""
    sw, ew = _window(start[0], start[1], tol_m), _window(end[0], end[1], tol_m)
    for r in db.execute("SELECT startLat, startLng, endLat, endLng, polyline, distanceM FROM Segment WHERE startLat BETWEEN ? AND ? "
                        "AND startLng BETWEEN ? AND ? AND COALESCE(sport, 'ride') = ? AND COALESCE(challengeOnly, 0) = 0",
                        [sw[0] - sw[2], sw[0] + sw[2], sw[1] - sw[3], sw[1] + sw[3], fam]):
        if _near(sw, r[0], r[1], tol_m) is None or _near(ew, r[2], r[3], tol_m) is None:
            continue
        line = clean_polyline(r[4]) if shape else None
        if not shape or not line or not r[5] or _one_line(shape[0], shape[1], line, r[5]):
            return True
    return False


def import_strava(db, rows):
    """Make a segment for each row of a Strava export's segments.csv (Segment Name, Activity ID, Starting/Ending Latitude/Longitude) that isn't
    here yet. The csv doesn't say whether it's a ride or a foot segment: the activity it was made on does, and without that (it isn't here, or
    the row names none), the family of the activities along it here. When they are all of one family, it's that one's; when they are of more
    than one down the same line (rides and runs down the same lane: _family_options), the row waits for the athlete to choose a ride segment, a foot one, both or neither
    (services/segment_choice.py, asked on To review), with the segment each family's passes make kept for it. Its shape, length and climb
    are the average (average_shape) of up to AVERAGE_PASSES passes of that family: the one it was made on, when it's here, whose line the others
    must follow, and the newest. A row with no position, one already saved (a segment of its family with both ends within TOLERANCE_M on the
    same line, _segment_here), one already asked about and answered, or one no activity here went along, is skipped. When the activity it was
    made on is here, its own pass settles whether it's saved already, so importing an export again reads one track a row.
    One the athlete deleted isn't made either, but listed on To review to bring back (services/segment_deleted.py).
    Returns {'created': [ids], 'existing': n, 'unridden': n, 'invalid': n, 'asked': n, 'deleted': n}. Matches nothing yet (scan_all_activities with the new
    ids does) and does not commit."""
    from services import segment_choice, segment_deleted
    segment_choice.ensure_schema(db)
    segment_deleted.ensure_schema(db)
    out = {'created': [], 'existing': 0, 'unridden': 0, 'invalid': 0, 'asked': 0, 'deleted': 0}
    offered = set()                                         # two rows can be the same deleted segment: asked about once
    for row in rows:
        start = valid_coord(row.get('Starting Latitude'), row.get('Starting Longitude'))
        end = valid_coord(row.get('Ending Latitude'), row.get('Ending Longitude'))
        if not start or not end:
            out['invalid'] += 1
            continue
        name = (row.get('Segment Name') or '').strip()[:200] or 'Strava segment'
        if segment_choice.answered(db, name, start, end) and not segment_deleted.was_here(db, start, end):
            out['existing'] += 1                            # asked about at an earlier import, and answered
            continue
        source = str(row.get('Activity ID') or '').strip()
        tried, mine, along, saved = set(), None, [], False   # along: (activity, family, shape) of each activity here along it, newest first
        for aid in ([source] if source else []) + _tracks_through(db, start, end):
            if aid in tried:
                continue
            tried.add(aid)
            fam = family_of(db, aid)
            if fam is None:                                 # not here, or an indoor ride / swim: no segments
                continue
            if mine and fam != mine[1]:                     # the one it was made on is here: only its family's passes count
                continue
            r = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [aid]).fetchone()
            shape = shape_from_streams(r[0], start, end, rise=True) if r and r[0] else None
            if not shape:
                continue
            if aid == source:                               # the activity it was made on: its family, and its line
                if _segment_here(db, start, end, fam, shape):
                    saved = True                            # saved already (a second import): no need to read the others
                    break
                mine = (aid, fam, shape)
            else:
                along.append((aid, fam, shape))
            if mine and len(along) >= AVERAGE_PASSES - 1:
                break
        if saved:
            out['existing'] += 1
            continue
        if mine:
            fam, passes = mine[1], [mine] + [a for a in along if a[1] == mine[1]][:AVERAGE_PASSES - 1]
        elif along:
            counts = {}
            for a in along:                                 # newest first: on a tie, the newest one's family comes first
                counts[a[1]] = counts.get(a[1], 0) + 1
            fams = sorted(counts, key=lambda f: -counts[f])
            options = _family_options(along, fams, counts) if len(fams) > 1 else {}
            if len(options) > 1:                            # done on foot and by bike: the athlete chooses (services/segment_choice.py)
                if any(_segment_here(db, start, end, f, (o['polyline'], o['distanceM'])) for f, o in options.items()):
                    out['existing'] += 1
                elif back := segment_deleted.offer(db, start, end, options):
                    offered.add(back)
                else:
                    segment_choice.ask(db, name, start, end, options)
                    out['asked'] += 1
                continue
            fam = fams[0]
            passes = [a for a in along if a[1] == fam][:AVERAGE_PASSES]
        else:
            out['unridden'] += 1
            continue
        (poly, dist, gain), ref = average_shape([p[2] for p in passes], 0 if mine else None)
        segment_choice.drop(db, name, start, end)           # asked about at an earlier import: the activity it was made on is here now
        if _segment_here(db, start, end, fam, (poly, dist)):
            out['existing'] += 1
            continue
        back = segment_deleted.offer(db, start, end, {fam: {'polyline': poly, 'distanceM': dist, 'elevationGainM': gain, 'activityId': passes[ref][0]}})
        if back:
            offered.add(back)
            continue
        out['created'].append(make_strava_segment(db, name, start, end, fam, poly, dist, gain, passes[ref][0]))
    out['deleted'] = len(offered)
    return out


def _family_options(along, fams, counts):
    """The segment each family's passes along a Strava segment make (average_shape), for services/segment_choice: {family: {n, polyline,
    distanceM, elevationGainM, activityId}}, the commonest family (fams[0]) first. Another family's is left out unless it is the same line as
    the commonest's, its length within AVERAGE_LENGTH_TOL and no long stretch apart (_shape_gap): a walk through both end zones of a ride
    loop, a ski day between the ends of a road climb, a run up half a hill, isn't the segment done on foot."""
    out = {}
    for f in fams:
        ps = [a for a in along if a[1] == f][:AVERAGE_PASSES]
        (poly, dist, gain), ref = average_shape([p[2] for p in ps])
        if out:
            top = next(iter(out.values()))
            if abs(dist - top['distanceM']) > AVERAGE_LENGTH_TOL * max(dist, top['distanceM']) or _shape_gap(poly, top['polyline']) is None:
                continue
        out[f] = {'n': counts[f], 'polyline': poly, 'distanceM': dist, 'elevationGainM': gain, 'activityId': ps[ref][0]}
    return out


def make_strava_segment(db, name, start, end, fam, poly, dist, gain, aid):
    """Save a segment from a Strava export (import_strava, services/segment_choice.answer): aid is the pass its line follows, where a lost
    shape is cut again (recover_polyline). Its ends go onto its line (_ends_on_line). Returns its id. Does not commit."""
    from services.segment_sources import starts_private
    start, end = _ends_on_line(start, end, poly)
    db.execute('INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, sourceActivityId, polyline, elevationGainM, sport, '
               'private) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
               [name, start[0], start[1], end[0], end[1], dist, aid, json.dumps(poly), gain, fam, starts_private(db)])
    return db.execute('SELECT last_insert_rowid()').fetchone()[0]
