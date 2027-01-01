"""Saved routes (PlannedRoute): listed, renamed and given a sport on the Routes page (routes/saved_routes.py), drawn in the planner
(routes/route_builder.py). One that holds a followed line comes from a GPX file, an activity, a Strava export or a Garmin Connect course.

A route has waypoints, a track or both. A track is [[lat, lng, ele], ...] with ele None where the source had no height: hundreds or thousands of
points, drawn as one line and exported with its own heights.
- From the planner: the waypoints clicked ([{lat, lng, straight?}]), and the track along roads and paths that BRouter found through them, with how
  in plan (services/route_planner.py). Editing it changes the route. With no BRouter, waypoints alone, joined by straight lines.
- From elsewhere: a track alone. Editing it makes a new route, so the one it came from stays: waypoints along the line, each with the part of the
  line that leads to it (line_waypoints: {lat, lng, line}), which stays as it is until somebody moves one of its two ends.
Points without a height get the ground's in the background (services/route_heights.py).

Each route belongs to a rider and says where it came from (source: planner, gpx, activity, strava, garmin; sourceId the activity's id or the
Garmin course's). Saving the same rider's route again with the same points keeps the one already here, whatever either is called (save), so a
Strava export imported twice, a GPX file chosen twice or a route renamed since makes no copies."""
import html
import json
import math

from services import garmin_courses, tracks

SOURCES = ('planner', 'gpx', 'activity', 'strava', 'garmin')
MAX_NAME = 100
EDIT_M = 500            # line_waypoints: the waypoints of a line to edit are at least this far apart ...
EDIT_PARTS = 40         # ... and the line has no more than about this many parts
SIMPLIFY_M = 5          # as_waypoints: how far the straight lines between waypoints may stray from the line they replace
_R = 6371008.8          # metres


def _m(lat1, lng1, lat2, lng2):
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return _R * 2 * math.asin(math.sqrt(min(1.0, a)))


def distance_m(points):
    """Metres along [[lat, lng, ...], ...] or [{lat, lng}, ...]."""
    pts = [(p['lat'], p['lng']) if isinstance(p, dict) else (p[0], p[1]) for p in points or ()]
    return sum(_m(*pts[i - 1], *pts[i]) for i in range(1, len(pts)))


def gain_m(track):
    """Metres climbed along a track, as gpxpy works it out for a GPX ride (services/parser.py); None when it has no heights."""
    from gpxpy.geo import calculate_uphill_downhill
    eles = [p[2] for p in track if len(p) > 2 and p[2] is not None]
    return round(calculate_uphill_downhill(eles)[0], 1) if len(eles) > 1 else None


def climbed(track):
    """The metres climbed from the start to each point of a track, worked out as gain_m does (gpxpy's: each height smoothed with its
    neighbours, 0.3, 0.4, 0.3, then the rises added up), so the last is gain_m's figure. A point with no height has the figure before it.
    None when the track has fewer than two heights."""
    idx = [i for i, p in enumerate(track) if len(p) > 2 and p[2] is not None]
    if len(idx) < 2:
        return None
    eles = [track[i][2] for i in idx]
    n = len(eles)
    smooth = [eles[k - 1] * .3 + eles[k] * .4 + eles[k + 1] * .3 if 0 < k < n - 1 else eles[k] for k in range(n)]
    out, up, k = [], 0.0, 0
    for i in range(len(track)):
        while k < n and idx[k] <= i:
            if k:
                up += max(0.0, smooth[k] - smooth[k - 1])
            k += 1
        out.append(round(up, 1))
    return out


def clean(points):
    """[[lat, lng, ele], ...] rounded (lat and lng to 6 places, about 10 cm; ele to 0.1 m), without points the same as the one before (a
    recording standing still) or out of range. points: [[lat, lng], ...] or [[lat, lng, ele], ...]."""
    out = []
    for p in points or ():
        try:
            lat, lng = round(float(p[0]), 6), round(float(p[1]), 6)
            ele = round(float(p[2]), 1) if len(p) > 2 and p[2] is not None else None
        except (TypeError, ValueError, IndexError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
            continue
        if out and out[-1][0] == lat and out[-1][1] == lng:
            continue
        out.append([lat, lng, ele])
    return out


def simplify(track, tol_m=SIMPLIFY_M):
    """Douglas-Peucker: the indexes of the points to keep so that no point left out is more than tol_m from the straight line between the kept
    points either side of it (tracks.keep_indexes). Measured on a flat projection about the track's middle, near enough over a
    route's few tens of km."""
    n = len(track)
    if n < 3:
        return list(range(n))
    lat0 = math.radians(sum(p[0] for p in track) / n)
    k = math.pi / 180 * _R
    kx = k * math.cos(lat0)
    return tracks.keep_indexes([p[1] * kx for p in track], [p[0] * k for p in track], tol_m)


def as_waypoints(track, tol_m=SIMPLIFY_M):
    """A track as planner waypoints [{lat, lng}], simplified (simplify)."""
    return [{'lat': track[i][0], 'lng': track[i][1]} for i in simplify(track, tol_m)]


def line_waypoints(track, close=False):
    """A track as waypoints to edit: [{lat, lng, line}], line the part of the track from the waypoint before to this one, with its heights (not on
    the first). They're spread evenly, as a change finds a new way between the waypoints beside it and nowhere else. close: as near each other
    as as_waypoints puts them, for a planner that can only join them with straight lines."""
    track = known(track)
    at = simplify(track) if close else []
    if not 2 <= len(at) <= 2000:                            # route_planner.MAX_WAYPOINTS
        apart = max(EDIT_M, distance_m(track) / EDIT_PARTS)
        at, since = [0], 0.0
        for i in range(1, len(track)):
            since += _m(*track[i - 1][:2], *track[i][:2])
            if since >= apart:
                at.append(i)
                since = 0.0
        if at[-1] != len(track) - 1:
            if since < apart / 2 and len(at) > 1:           # no short part at the end
                at.pop()
            at.append(len(track) - 1)
    return [{'lat': track[at[0]][0], 'lng': track[at[0]][1]}] + [{'lat': track[b][0], 'lng': track[b][1], 'line': track[a:b + 1]}
                                                                 for a, b in zip(at, at[1:])]


def known(track):
    """The track with the heights that it really has, [[lat, lng, height or None], ...]: a file with 0 for all of them has none."""
    none = not any(len(p) > 2 and p[2] for p in track)
    return [[p[0], p[1], None if none or len(p) < 3 else p[2]] for p in track]


def meet(points, first, last):
    """The points with their heights moved so that they start at the height first and end at last, and in proportion between: two sources of heights
    are some metres apart, and where one line goes on from another, that step is no climb. None: no height to meet at that end. New lists."""
    have = [p[2] for p in points if p[2] is not None]
    if not have:
        return [list(p) for p in points]
    a = None if first is None else first - have[0]
    b = None if last is None else last - have[-1]
    a, b = (b or 0 if a is None else a), (a or 0 if b is None else b)
    along, total = [0.0], 0.0
    for p, q in zip(points, points[1:]):
        total += _m(p[0], p[1], q[0], q[1])
        along.append(total)
    return [[p[0], p[1], None if p[2] is None else round(p[2] + a + (b - a) * (d / total if total else 0), 1)] for p, d in zip(points, along)]


def _same_line(track, filled):
    """Whether filled is this track after services/route_heights.py: its points in order, with perhaps others between them."""
    rest = iter((p[0], p[1]) for p in filled)
    return all((p[0], p[1]) in rest for p in track)


def from_gpx(data, filename=''):
    """{name, sportType, track} from a GPX file's bytes, or None when it holds no points. The points of its tracks (<trk>), else of its routes
    (<rte>: what the planner's own export writes, so a route goes round trip). The name: <metadata><name>, else the first track's or route's,
    else the file's name. sportType from <trk><type> (Strava's routes say mountain_biking, cycling, running), else None. Raises on a file that
    isn't GPX at all."""
    import os
    from services.parser import _map_sport, read_gpx
    gpx, _ = read_gpx(data)
    pts = [[p.latitude, p.longitude, p.elevation] for t in gpx.tracks for s in t.segments for p in s.points]
    if not pts:
        pts = [[p.latitude, p.longitude, p.elevation] for r in gpx.routes for p in r.points]
    track = clean(pts)
    if len(track) < 2:
        return None
    first = (gpx.tracks or gpx.routes or [None])[0]
    name = (gpx.name or (first.name if first else None) or os.path.splitext(os.path.basename(filename or ''))[0] or 'Route').strip()
    kind = next((t.type for t in gpx.tracks if t.type), None)
    return {'name': name[:100], 'sportType': _map_sport(kind) if kind else None, 'track': track}


def save(db, rider_id, name, *, track=None, waypoints=None, source='planner', source_id=None, sport=None, plan=None):
    """(id, True) for a new PlannedRoute, or (id, False) when the rider has one already with these points, under any name (it may have been
    renamed since). track: as clean() gives it; waypoints: [{lat, lng}]. plan: the planner's
    options. Does not commit."""
    name = (name or 'Unnamed Route').strip()[:MAX_NAME] or 'Unnamed Route'
    track_json = json.dumps(track, separators=(',', ':')) if track else None
    wps_json = json.dumps(waypoints or [])
    if track_json:
        same = db.execute('SELECT id FROM PlannedRoute WHERE riderId IS ? AND track=?', [rider_id, track_json]).fetchone()
        if same:
            return same[0], False
        if any(p[2] is None for p in known(track)):         # here already, with the heights that Headwind found for it since
            for row in db.execute('SELECT id, track FROM PlannedRoute WHERE riderId IS ? AND distance=? AND track IS NOT NULL',
                                  [rider_id, round(distance_m(track), 1)]).fetchall():
                if _same_line(track, json.loads(row[1])):
                    return row[0], False
    cur = db.execute('''INSERT INTO PlannedRoute (name, waypoints, track, source, sourceId, sportType, riderId, distance, elevationGain, plan)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                     [name, wps_json, track_json, source, source_id, sport, rider_id,
                      round(distance_m(track or waypoints or []), 1), gain_m(track) if track else None, json.dumps(plan) if plan else None])
    return cur.lastrowid, True


def replan(db, route_id, name, *, waypoints, track=None, sport=None, plan=None):
    """Put a route changed in the planner in place of what it was: its points, figures, name, sport and plan. Does not commit."""
    db.execute('UPDATE PlannedRoute SET name=?, waypoints=?, track=?, sportType=?, distance=?, elevationGain=?, plan=? WHERE id=?',
               [(name or 'Unnamed Route').strip()[:MAX_NAME] or 'Unnamed Route', json.dumps(waypoints),
                json.dumps(track, separators=(',', ':')) if track else None, sport, round(distance_m(track or waypoints), 1),
                gain_m(track) if track else None, json.dumps(plan) if plan else None, route_id])


def activity_track(db, activity_id):
    """An activity's own points (its streams, not the track summary cut to a few hundred) as clean() gives them; [] without a GPS track."""
    from services import streams as _streams
    s = _streams.load(db, activity_id) or {}
    latlng = (s.get('latlng') or {}).get('data') or []
    alt = (s.get('altitude') or {}).get('data') or []
    return clean([[p[0], p[1], alt[i] if i < len(alt) else None] for i, p in enumerate(latlng) if p and len(p) >= 2])


def track_gpx(name, pieces):
    """Lines that follow on ([[[lat, lng, ele], ...], ...]) as one GPX <trk>, a <trkseg> each, with the heights they came with. No times."""
    name = html.escape(name)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="Headwind" xmlns="http://www.topografix.com/GPX/1/1">',
        f'  <metadata><name>{name}</name></metadata>',
        '  <trk>',
        f'    <name>{name}</name>',
    ]
    for piece in pieces:
        lines.append('    <trkseg>')
        for lat, lng, ele in piece:
            lines.append(f'      <trkpt lat="{lat}" lon="{lng}">' + (f'<ele>{ele:.1f}</ele>' if ele is not None else '') + '</trkpt>')
        lines.append('    </trkseg>')
    lines += ['  </trk>', '</gpx>']
    return '\n'.join(lines)


def from_activity(db, activity_id, rider_id):
    """A route from an activity's own points (its streams, not the track summary cut to a few hundred) for rider_id: (id, created), or None
    when it has no GPS track. Does not commit."""
    row = db.execute('SELECT name, sportType FROM Activity WHERE id=?', [activity_id]).fetchone()
    if not row:
        return None
    track = activity_track(db, activity_id)
    if len(track) < 2:
        return None
    return save(db, rider_id, row['name'] or row['sportType'] or 'Route', track=track, source='activity', source_id=str(activity_id),
                sport=row['sportType'])


def import_strava(db, zf, names, rider_id):
    """The routes in a Strava export (routes.csv: Route Name, Route Filename -> routes/<n>.gpx) saved for the rider, source 'strava'. Matched on
    the points (save), as the file numbers change between exports and the route may have been renamed here. {routes_created, routes_existing, routes_unread}. Does not commit."""
    import csv
    import logging
    from services.limits import safe_zip_read, zip_csv
    log = logging.getLogger(__name__)
    rows = list(csv.DictReader(zip_csv(zf, 'routes.csv')))
    created = existing = unread = 0
    for r in rows:
        path = (r.get('Route Filename') or '').strip()
        if path not in names:
            unread += 1
            continue
        try:
            got = from_gpx(safe_zip_read(zf, path), path)
        except Exception as e:
            log.warning('Strava import: route %s could not be read (%s)', path, e)
            got = None
        if not got:
            unread += 1
            continue
        _, new = save(db, rider_id, (r.get('Route Name') or '').strip() or got['name'], track=got['track'], source='strava',
                      sport=got['sportType'])
        created += new
        existing += not new
    return {'routes_created': created, 'routes_existing': existing, 'routes_unread': unread}


def rename(db, route_id, name):
    """The route's new name, trimmed, or None when it's blank or there's no such route. Does not commit."""
    name = (name or '').strip()[:MAX_NAME]
    if not name:
        return None
    return name if db.execute('UPDATE PlannedRoute SET name=? WHERE id=?', [name, route_id]).rowcount else None


def set_sport(db, route_id, sport):
    """Give the route a sport (one of services/sports.SPORTS), or none with '' or None. False for a sport not in the list or no such route.
    Does not commit."""
    from services import sports
    sport = sports.canonical(sport) or None
    if sport is not None and sport not in sports.SPORTS:
        return False
    return bool(db.execute('UPDATE PlannedRoute SET sportType=? WHERE id=?', [sport, route_id]).rowcount)


def _garmin_courses(raw):
    """The list of courses in what Garmin's /course-service/course/owner/<name> sends: a list, or (in case) an object holding one."""
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, dict):
        for v in raw.values():
            if isinstance(v, list) and all(isinstance(c, dict) for c in v):
                return v
    return []


def _garmin_sport(course):
    from services import sports
    t = course.get('activityType')
    key = t.get('typeKey') if isinstance(t, dict) else course.get('activityTypeKey')
    return sports.from_type(key) if key else None


def _garmin_number(course, *keys):
    for k in keys:
        v = course.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def _garmin_created(course):
    """When the course was made on Garmin, as an ISO date: Garmin sends milliseconds since 1970, or (in case) a date string."""
    from datetime import datetime, timezone
    for k in ('createdDate', 'createDate', 'updatedDate'):
        v = course.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            try:
                return datetime.fromtimestamp(v / 1000, timezone.utc).date().isoformat()
            except (OverflowError, OSError, ValueError):
                continue
        if isinstance(v, str) and len(v) >= 10 and v[4] == '-' and v[7] == '-':
            return v[:10]
    return None


def _garmin_id(course):
    cid = course.get('courseId') or course.get('id')
    return None if cid is None else str(cid)


def garmin_course_list(db, api, rider_id):
    """The rider's Garmin Connect courses as the Routes page lists them to choose from, newest first: [{id, name, sport, distM, gainM,
    created, here}], here when the course was brought in before or sent from here. One call to Garmin; nothing is downloaded or saved."""
    have = {r[0] for r in db.execute("SELECT sourceId FROM PlannedRoute WHERE riderId IS ? AND source='garmin'", [rider_id])}
    have |= garmin_courses.sent_ids(db, rider_id)       # a route sent from here is that course
    out = []
    for c in _garmin_courses(api.get_courses()):
        cid = _garmin_id(c)
        if cid is None:
            continue
        out.append({'id': cid, 'name': (c.get('courseName') or c.get('name') or '').strip() or f'Course {cid}',
                    'sport': _garmin_sport(c), 'distM': _garmin_number(c, 'distanceInMeters', 'distanceMeters', 'distance'),
                    'gainM': _garmin_number(c, 'elevationGainInMeters', 'elevationGainMeters', 'elevationGain'),
                    'created': _garmin_created(c), 'here': cid in have})
    out.sort(key=lambda x: x['created'] or '', reverse=True)
    return out


def import_garmin(db, api, rider_id, progress=None, ids=None):
    """The rider's Garmin Connect courses (garminconnect's get_courses, then each one's GPX) saved as routes, source 'garmin' with the course id
    in sourceId: all of them, or with ids only those (the ones chosen on the Routes page). A course brought in before, or sent from here
    (services/garmin_courses.py), is skipped without downloading it again, and one with the same points as a route here is kept once (save).
    A course deleted on Garmin stays here.
    progress(done, total): after each course. {created, existing, unread, total}. Commits after each course, so a run that fails part way
    keeps what it got."""
    import logging
    log = logging.getLogger(__name__)
    courses = _garmin_courses(api.get_courses())
    if ids is not None:
        wanted = {str(i) for i in ids}
        courses = [c for c in courses if _garmin_id(c) in wanted]
    have = {r[0] for r in db.execute("SELECT sourceId FROM PlannedRoute WHERE riderId IS ? AND source='garmin'", [rider_id])}
    have |= garmin_courses.sent_ids(db, rider_id)       # a route sent from here is that course
    out = {'created': 0, 'existing': 0, 'unread': 0, 'total': len(courses)}
    for i, c in enumerate(courses):
        cid = _garmin_id(c)
        if cid is None:
            out['unread'] += 1
        elif cid in have:
            out['existing'] += 1
        else:
            try:
                got = from_gpx(api.download_course(c.get('courseId') or c.get('id'), 'gpx'), f'{cid}.gpx')
            except Exception as e:
                log.warning('Garmin courses: course %s could not be read (%s)', cid, e)
                got = None
            if not got:
                out['unread'] += 1
            else:
                _, new = save(db, rider_id, (c.get('courseName') or c.get('name') or '').strip() or got['name'], track=got['track'],
                              source='garmin', source_id=cid, sport=_garmin_sport(c) or got['sportType'])
                out['created' if new else 'existing'] += 1
                db.commit()
        if progress:
            progress(i + 1, len(courses))
    return out
