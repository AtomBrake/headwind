"""How to get to the start of a segment, and away from its finish, when it isn't on a way that may be used (the route planner,
services/route_planner.py). BRouter goes only to the nearest such way, which can be hundreds of metres off, or finds none.

The athlete got there before. So the part between comes from their own activities: from where one was last on a way that BRouter can use, to the
start, and the same after the finish, always in the direction that they went. The shortest one found is the one. With no such activity the part is a
straight line, when a way is near (route_planner.MAX_SNAP_M). The page names the two, as neither says that the athlete may go there."""
import logging
import time
from collections import OrderedDict

from services import planned_routes, route_planner, segments, sports

log = logging.getLogger(__name__)

ON_WAY_M = 25                    # a place is on a way when BRouter starts or stops this near it: GPS is that far off under trees
PASS_M = 40                      # an activity goes by an end of a segment when it comes this near (segments.OFF_ROUTE_M)
MAX_M = 3000                     # how far along an activity to look for a way
STEP_M = 40                      # the first place to look, then twice as far each time
ACTIVITIES = 8                   # the newest this many, for each end
SEARCH_S = 15                    # for all the segments of a route: the person waits for it
_known = OrderedDict()           # what was found for an end
_KEEP = 200


def _passes(track, at):
    """Where (indexes) a track goes by a place: the nearest point of each time that it is near."""
    near = segments._window(at[0], at[1], PASS_M)
    out, best = [], None
    for i, p in enumerate(track):
        d = segments._near(near, p[0], p[1], PASS_M)
        if d is None:
            if best:
                out.append(best[1])
            best = None
        elif best is None or d < best[0]:
            best = (d, i)
    return out + ([best[1]] if best else [])


def _away(track, i, before):
    """The points from i on, away from the segment, for MAX_M: back along the track before a start, on along it after a finish. With the metres
    to each."""
    part = track[i::-1] if before else track[i:]
    out, far = [part[0]], [0.0]
    for p in part[1:]:
        m = far[-1] + planned_routes.distance_m([out[-1], p])
        if m > MAX_M:
            break
        out.append(p)
        far.append(m)
    return out, far


def _activities(db, rider_id, sid, at, family):
    """Ids of the athlete's activities that go by a place, the ones with a time on the segment first."""
    ids = [r[0] for r in db.execute('SELECT DISTINCT e.activityId FROM SegmentEffort e JOIN Activity a ON a.id = e.activityId '
                                    'WHERE e.segmentId=? AND a.riderId=? ORDER BY a.startDateLocal DESC LIMIT ?', [sid, rider_id, ACTIVITIES])]
    for aid in segments._tracks_through(db, at, at):
        if len(ids) >= ACTIVITIES:
            break
        row = db.execute('SELECT riderId, sportType FROM Activity WHERE id=?', [aid]).fetchone()
        if aid not in ids and row['riderId'] == rider_id and sports.segment_family(row['sportType']) == family:
            ids.append(aid)
    return ids


def _end(db, rider_id, seg, before, hub, bike, off, until):
    """One end of a segment: None when it is on a way, else {points, how}: the part between a way and the end, in the direction of the route. how is
    'track' (an activity's), 'straight', or 'none' with no points."""
    at = tuple(seg['line'][0 if before else -1][:2])

    def way(p):                                             # where BRouter gets on the way to p from the start of the route (or leaves it for there)
        p = tuple(p[:2])
        if p == hub:
            return [*p, None]
        try:
            pts = route_planner.leg(*((hub, p) if before else (p, hub)), bike, off)['points']
        except route_planner.LegError:
            return None
        return pts[-1 if before else 0]

    def on_way(p):
        w = way(p)
        return w is not None and planned_routes.distance_m([w, p]) <= ON_WAY_M

    near = way(at)
    if near and planned_routes.distance_m([near, at]) <= ON_WAY_M:
        return None
    best, least = None, MAX_M
    for aid in _activities(db, rider_id, seg['id'], at, seg['family']):
        track = planned_routes.activity_track(db, aid)
        for i in _passes(track, at)[:4]:
            pts, far = _away(track, i, before)
            lo, hi, step = 0, None, STEP_M
            while hi is None and time.monotonic() < until:
                k = next((k for k, m in enumerate(far) if m >= step), len(far) - 1)
                if far[k] >= least or k <= lo:
                    break
                if on_way(pts[k]):
                    hi = k
                else:
                    lo, step = k, step * 2
            while hi is not None and far[hi] - far[lo] > ON_WAY_M and hi - lo > 1 and time.monotonic() < until:
                k = (lo + hi) // 2
                lo, hi = (lo, k) if on_way(pts[k]) else (k, hi)
            if hi is not None and far[hi] < least:
                best, least = pts[:hi + 1], far[hi]
    if best:
        out, how = [[*at, None], *best], 'track'
    elif near:
        out, how = [[*at, None], list(near)], 'straight'
    else:
        return {'points': [], 'how': 'none'}
    return {'points': [list(p) for p in (out[::-1] if before else out)], 'how': how}


def add(db, rider_id, segs, start, by, surface):
    """Put lead (before the start) and tail (after the finish) in each of these segments (as route_planner.plan takes them), for a route from
    start (lat, lng): None, or what _end gives. Does nothing without BRouter. Raises PlannerError."""
    if not route_planner.address():
        return
    bike, off, until = by == 'bike', surface == 'offroad', time.monotonic() + SEARCH_S
    news = tuple(db.execute('SELECT COUNT(*), MAX(rowid) FROM Activity WHERE riderId=?', [rider_id]).fetchone())
    for seg in segs.values():
        if not seg['line']:
            continue
        for name, before in (('lead', True), ('tail', False)):
            key = (seg['id'], tuple(map(tuple, seg['line'])), before, bike, off, rider_id, news, route_planner._map_stamp())
            if key not in _known:
                got = _end(db, rider_id, seg, before, tuple(start), bike, off, until)
                if got and got['how'] != 'track':           # another start, or more time, can have a better answer
                    seg[name] = got
                    continue
                _known[key] = got
                while len(_known) > _KEEP:
                    _known.popitem(last=False)
            seg[name] = _known[key]
