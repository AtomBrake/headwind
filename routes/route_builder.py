import html as _html
import json
import logging

from flask import Blueprint, Response, abort, jsonify, redirect, render_template, request, url_for
from database import get_db, query_db
from services import planned_routes, route_heights, route_planner, route_time, segment_access, segment_route, segments, sports, tracks
from services import whose

log = logging.getLogger(__name__)
bp = Blueprint('route_builder', __name__, url_prefix='/planner')
whose.hide_leftovers(bp, route_id='PlannedRoute', rid='Activity')     # a leftover athlete's route or activity: 404

def _fetch_elevation_m(waypoints):
    """Heights for a GPX export or a Garmin course. Outside the activity checks' daily budget (services/elevation.py): a route is a few
    hundred points at most, and the person is waiting for it. With the checks' source on this server (Settings.terrainSource), a square that isn't
    here is downloaded, and no point goes to Open-Meteo."""
    from services.elevation import ElevationLookupError, fetch_elevation_m, terrain_source
    db = get_db()
    try:
        return fetch_elevation_m(waypoints, db=db) if terrain_source(db) == 'glo30' else fetch_elevation_m(waypoints)
    except ElevationLookupError:
        log.warning('Route elevation lookup failed', exc_info=True)
        return [None] * len(waypoints)


def _build_gpx(name, waypoints, elevations):
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="Headwind" xmlns="http://www.topografix.com/GPX/1/1">',
        '  <rte>',
        f'    <name>{_html.escape(name)}</name>',
    ]
    for i, wp in enumerate(waypoints):
        elev = elevations[i] if i < len(elevations) and elevations[i] is not None else None
        lines.append(f'    <rtept lat="{wp["lat"]}" lon="{wp["lng"]}">')
        if elev is not None:
            lines.append(f'      <ele>{elev:.1f}</ele>')
        lines.append('    </rtept>')
    lines.append('  </rte>')
    lines.append('</gpx>')
    return '\n'.join(lines)


def _gpx_response(name, gpx):
    safe = name.replace(' ', '_').replace('"', '')
    return Response(gpx, mimetype='application/gpx+xml', headers={'Content-Disposition': f'attachment; filename="{safe}.gpx"'})


# The sports a route on foot or by bike can be for, the usual one for road and off road first in each
SPORTS = {'foot': ('Walk', 'Run', 'Hike', 'TrailRun'),
          'bike': ('Ride', 'GravelRide', 'MountainBikeRide', 'EBikeRide', 'EMountainBikeRide')}
USUAL = {'foot': {'road': 'Walk', 'offroad': 'Hike'}, 'bike': {'road': 'Ride', 'offroad': 'MountainBikeRide'}}


@bp.route('/')
def index():
    center = query_db(
        'SELECT AVG(startLat) as lat, AVG(startLng) as lng FROM Activity '
        f'WHERE startLat IS NOT NULL AND startLng IS NOT NULL AND {whose.shown()}',
        one=True,
    )
    default_lat = center['lat'] if center and center['lat'] else 54.0
    default_lng = center['lng'] if center and center['lng'] else -2.0
    # ?route=N: shown on opening. ?edit=N: opened to change (Edit on a route's page). ?segment=N: selected (Plan a route on a segment's page)
    seg = query_db('SELECT id, sport FROM Segment WHERE id=?', [request.args.get('segment', type=int)], one=True)
    segment = {'id': seg['id'], 'by': 'foot' if segments.seg_sport(seg) == 'foot' else 'bike'} if seg else None
    return render_template('route_builder.html', default_lat=default_lat, default_lng=default_lng, open_route=request.args.get('route', type=int),
                           edit_route=request.args.get('edit', type=int), routing=bool(route_planner.address()),
                           sports={by: [(s, sports.label(s)) for s in names] for by, names in SPORTS.items()}, usual=USUAL,
                           segment=segment, max_segments=segment_route.MAX_SEGMENTS)


# ── The route through the waypoints (services/route_planner.py) ──

def _segments(ids):
    """{id: {id, name, distM, gainM, family, line}} of these segments. line: [[lat, lng], ...] from start to finish, or None when Headwind has
    none (segments.recover_polyline)."""
    from routes.segments import load_segment
    out = {}
    for sid in dict.fromkeys(ids):
        seg, shape = load_segment(get_db(), sid)
        if seg:
            out[sid] = {'id': sid, 'name': seg['name'], 'distM': seg['distanceM'], 'gainM': seg['elevationGainM'], 'family': segments.seg_sport(seg),
                        'line': shape['shape']}
    return out


def _on_segments(wps, opts):
    """The segments that the waypoints name, with how to get to each and away from it (services/segment_access.py)."""
    segs = _segments([w['seg'] for w in wps if 'seg' in w])
    segment_access.add(get_db(), whose.rider_id(), segs, (wps[0]['lat'], wps[0]['lng']), **opts)
    return segs


def _planned(data):
    """(waypoints, options, plan) from what the page sent; plan is None when every line is straight. Raises ValueError or PlannerError."""
    wps, opts = route_planner.waypoints(data.get('waypoints')), route_planner.options(data)
    segs = _on_segments(wps, opts)
    if not segs and not any(w.get('line') for w in wps) and (not route_planner.address() or all(w.get('straight') for w in wps[1:])):
        return wps, opts, None
    return wps, opts, route_planner.plan(wps, **opts, segs=segs)


def _refused(e):
    """The answer to a page whose route can't be found: the squares of the map to download, or the reason."""
    if isinstance(e, route_planner.NeedsMap):
        return jsonify(error=str(e), needsMap=e.squares), 409
    return jsonify(error=str(e)), 400 if isinstance(e, ValueError) else 502


def _sport(data, opts):
    """The sport the page sent, when it's one for this route on foot or by bike, else the usual one."""
    s = sports.canonical(data.get('sportType')) if data.get('sportType') else None
    return s if s in SPORTS[opts['by']] else USUAL[opts['by']][opts['surface']]


@bp.route('/plan', methods=['POST'])
def plan_route():
    """{waypoints: [{lat, lng, straight?, seg?, line?}], by ('foot', 'bike'), surface ('road', 'offroad'), sportType} -> the route as route_planner.plan gives it,
    without its track, and secs, the time it would take the athlete. 409 {needsMap: [square]} when BRouter needs a map first."""
    data = request.get_json(silent=True) or {}
    try:
        wps, opts = route_planner.waypoints(data.get('waypoints')), route_planner.options(data)
        got = route_planner.plan(wps, **opts, segs=_on_segments(wps, opts))
    except (ValueError, route_planner.PlannerError) as e:
        return _refused(e)
    got.pop('track')
    got['secs'] = route_time.estimate(get_db(), whose.rider_id(), _sport(data, opts), got['distM'], got['gainM'])
    return jsonify(got)


# ── Segments in a route (services/segment_route.py) ──

@bp.route('/segments')
def segment_list():
    """[{id, name, distM, gainM, family, line}] of the segments to select from, by name: the ones for ?by=foot or bike, or with neither (a planner
    without BRouter) all of them. line: simplified, for the map; None when Headwind has none yet."""
    fam = {'foot': 'foot', 'bike': 'ride'}.get(request.args.get('by'))
    rows = query_db("SELECT id, name, sport, distanceM, elevationGainM, polyline FROM Segment WHERE COALESCE(challengeOnly, 0) = 0 "
                    'ORDER BY name COLLATE NOCASE, id')
    out = []
    for r in rows:
        if fam and segments.seg_sport(r) != fam:
            continue
        line = segments.clean_polyline(r['polyline']) if r['polyline'] else None
        out.append({'id': r['id'], 'name': r['name'], 'distM': r['distanceM'], 'gainM': r['elevationGainM'], 'family': segments.seg_sport(r),
                    'line': [[round(p[0], 5), round(p[1], 5)] for p in tracks.simplify(line, 4)] if line else None})
    return jsonify(out)


@bp.route('/segments/route', methods=['POST'])
def route_segments():
    """A route through segments: {start: {lat, lng}, segments: [id, ...], order ('mine': as they are sent, or 'best'), back (true: finish at the
    start), by, surface, sportType} -> {waypoints, segments (the ids in the order of the route), inside ({id: the id of the segment that it is
    part of}, which the route does as part of that one), sure, links, asked (segment_route.best)}. 409 {needsMap} as plan_route."""
    data = request.get_json(silent=True) or {}
    try:
        opts = route_planner.options(data)
        start = segments.valid_coord(*((data.get('start') or {}).get(k) for k in ('lat', 'lng')))
        if not start:
            raise ValueError('First click the map where the route starts')
        ids = data.get('segments')
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            raise ValueError('Select a minimum of one segment')
        ids = list(dict.fromkeys(ids))
        if len(ids) > segment_route.MAX_SEGMENTS:
            raise ValueError(f'A route can have a maximum of {segment_route.MAX_SEGMENTS} segments')
        segs = _segments(ids)
        for i in ids:
            if i not in segs:
                raise ValueError('One of these segments is no longer in Headwind. Load this page again')
            if not segs[i]['line']:
                raise ValueError(f"Headwind has no line for the segment {segs[i]['name']}, thus it cannot be in a route")
        part = segment_route.inside([segs[i]['line'] for i in ids])
        inside = {ids[i]: ids[j] for i, j in part.items()}
        ids, back = [i for i in ids if i not in inside], bool(data.get('back'))
        segs = {i: segs[i] for i in ids}
        segment_access.add(get_db(), whose.rider_id(), segs, start, **opts)
        lines = {i: route_planner.whole_line(segs[i]) for i in ids}
        got = {'sure': True, 'links': None, 'asked': None}
        if data.get('order') == 'best' and len(ids) > 1:
            got = segment_route.best(tuple(start), [lines[i] for i in ids], back, **opts, sport=_sport(data, opts))
            ids = [ids[k] for k in got.pop('order')]
    except (ValueError, route_planner.PlannerError) as e:
        return _refused(e)
    return jsonify(waypoints=segment_route.waypoints(start, [(i, lines[i]) for i in ids], back), segments=ids, inside=inside, **got)


@bp.route('/map')
def map_state():
    """The map files here and how a download goes (route_planner.map_status)."""
    return jsonify(route_planner.map_status(get_db()))


@bp.route('/map', methods=['POST'])
def map_get():
    """Download these squares ({squares}), or with none, the ones here again."""
    squares = (request.get_json(silent=True) or {}).get('squares') or []
    if not route_planner.get_map(get_db(), squares if isinstance(squares, list) else []):
        return jsonify(error='There is no map to download'), 400
    return jsonify(route_planner.map_status(get_db())), 202


def _points(col):
    return f'CASE WHEN json_valid({col}) THEN json_array_length({col}) END'


@bp.route('/routes', methods=['GET'])
def list_routes():
    rows = query_db(f'''
        SELECT p.id, p.name, p.createdAt, p.source, p.sportType, p.distance, p.elevationGain, p.track IS NOT NULL AS hasTrack,
               COALESCE({_points('p.track')}, {_points('p.waypoints')}, 0) AS count
        FROM PlannedRoute p
        WHERE {whose.shown('p.riderId', or_none=True)}
        ORDER BY p.createdAt DESC, p.id DESC''')
    return jsonify([{
        'id':        row['id'],
        'name':      row['name'],
        'createdAt': row['createdAt'],
        'source':    row['source'] or 'planner',
        'sportType': row['sportType'],
        'hasTrack':  bool(row['hasTrack']),
        'count':     row['count'],
        'distM':     row['distance'] or 0,
        'gainM':     row['elevationGain'],
    } for row in rows])


@bp.route('/routes/<int:route_id>', methods=['GET'])
def get_route(route_id):
    row = query_db('SELECT * FROM PlannedRoute WHERE id=?', [route_id], one=True)
    if not row:
        abort(404)
    return jsonify({
        'id':        row['id'],
        'name':      row['name'],
        'createdAt': row['createdAt'],
        'source':    row['source'] or 'planner',
        'sourceId':  row['sourceId'],
        'sportType': row['sportType'],
        'waypoints': json.loads(row['waypoints'] or '[]'),
        'track':     json.loads(row['track']) if row['track'] else None,
        'distM':     row['distance'] or 0,
        'gainM':     row['elevationGain'],
        'plan':      json.loads(row['plan']) if row['plan'] else None,
        'heights':   route_heights.state(get_db(), row),
    })


@bp.route('/routes/<int:route_id>/heights')
def heights_state(route_id):
    """{heights}: route_heights.state, for a page that waits for the climb."""
    row = query_db('SELECT id, sportType, track, waypoints FROM PlannedRoute WHERE id=?', [route_id], one=True)
    if not row:
        abort(404)
    return jsonify(heights=route_heights.state(get_db(), row))


@bp.route('/routes/<int:route_id>/heights', methods=['POST'])
def get_heights(route_id):
    """Calculate the climb of a route without heights, in the background. {heights}, as heights_state gives it."""
    db = get_db()
    sql = 'SELECT id, sportType, track, waypoints FROM PlannedRoute WHERE id=? AND (riderId=? OR riderId IS NULL)'
    row = db.execute(sql, [route_id, whose.rider_id()]).fetchone()
    if not row:
        abort(404)
    now = route_heights.state(db, row)
    if now and now['state'] != 'waiting':
        route_heights.queue(db, whose.rider_id(), [route_id], asked=True)
        now = route_heights.state(db, row)
    return jsonify(heights=now), 202


@bp.route('/routes/<int:route_id>/waypoints', methods=['GET'])
def route_waypoints(route_id):
    """A route as waypoints to edit: the planner's own, or a line's (services/planned_routes.line_waypoints), whose saving makes a new route."""
    row = query_db('SELECT name, sportType, waypoints, track FROM PlannedRoute WHERE id=?', [route_id], one=True)
    if not row:
        abort(404)
    wps = json.loads(row['waypoints'] or '[]')
    if row['track'] and not wps:
        wps = planned_routes.line_waypoints(json.loads(row['track']), close=not route_planner.address())
    return jsonify({'name': row['name'], 'sportType': row['sportType'], 'waypoints': wps})


def _to_save(data):
    """What planned_routes.save and replan keep of a route from the page: {waypoints, track, sport, plan}. Raises ValueError or PlannerError."""
    wps, opts, got = _planned(data)
    if got and not got['ok']:
        raise ValueError(next(x['error'] for x in got['legs'] if x['error']))
    asked = data.get('by') or data.get('sportType')
    return {'waypoints': wps, 'track': got['track'] if got else None, 'sport': _sport(data, opts) if asked else None, 'plan': opts if got and route_planner.address() else None}


def _saved(route_id):
    row = query_db('SELECT name, distance FROM PlannedRoute WHERE id=?', [route_id], one=True)
    return {'id': route_id, 'name': row['name'], 'distM': row['distance']}


@bp.route('/routes', methods=['POST'])
def save_route():
    """The planner's route ({name}, and as plan_route takes it) as a new one, found again here, so what's saved is what the rules allow. 409 when
    a route with the same line is here already, as the new name would be lost."""
    data = request.get_json(silent=True) or {}
    try:
        keep = _to_save(data)
    except (ValueError, route_planner.PlannerError) as e:
        return _refused(e)
    db = get_db()
    route_id, new = planned_routes.save(db, whose.rider_id(), data.get('name'), **keep)
    if not new:
        return jsonify(error=f"You already have a route with this line: {_saved(route_id)['name']}. Change the line, or rename that route"), 409
    db.commit()
    route_heights.queue(db, whose.rider_id(), [route_id])
    return jsonify(**_saved(route_id), count=len(keep['waypoints'])), 201


@bp.route('/routes/<int:route_id>', methods=['POST'])
def change_route(route_id):
    """A route of the planner's, changed in it: as save_route takes it, in place of what it was."""
    db = get_db()
    row = db.execute("SELECT COALESCE(source, 'planner') FROM PlannedRoute WHERE id=? AND (riderId=? OR riderId IS NULL)",
                     [route_id, whose.rider_id()]).fetchone()
    if not row:
        abort(404)
    if row[0] != 'planner':
        return jsonify(error='This route did not come from the planner. Save a copy of it'), 400
    data = request.get_json(silent=True) or {}
    try:
        keep = _to_save(data)
    except (ValueError, route_planner.PlannerError) as e:
        return _refused(e)
    planned_routes.replan(db, route_id, data.get('name'), **keep)
    db.commit()
    route_heights.queue(db, whose.rider_id(), [route_id])
    return jsonify(_saved(route_id))


@bp.route('/routes/import', methods=['POST'])
def import_gpx():
    """GPX files (one route each) saved as routes, source 'gpx'. [{file, status, id, name}], status: saved, exists (the same name and points
    are here already), empty (no points) or unreadable."""
    db = get_db()
    rider_id = whose.rider_id()
    out = []
    for f in request.files.getlist('files'):
        res = {'file': f.filename}
        try:
            got = planned_routes.from_gpx(f.read(), f.filename)
        except Exception as e:
            log.info('Route import: %s could not be read (%s)', f.filename, e)
            out.append({**res, 'status': 'unreadable'})
            continue
        if not got:
            out.append({**res, 'status': 'empty'})
            continue
        route_id, new = planned_routes.save(db, rider_id, got['name'], track=got['track'], source='gpx', sport=got['sportType'])
        out.append({**res, 'status': 'saved' if new else 'exists', 'id': route_id, 'name': got['name']})
    db.commit()
    route_heights.queue(db, rider_id, [r['id'] for r in out if r['status'] == 'saved'])
    return jsonify(out)


@bp.route('/routes/from-activity/<rid>', methods=['POST'])
def from_activity(rid):
    """Save as route on an activity's page: a route from its own points, the activity's rider's (yours, whose.rider_id, for a friend's activity),
    then the Routes page showing it (routes/saved_routes.py)."""
    db = get_db()
    act = db.execute('SELECT riderId, sportType FROM Activity WHERE id=?', [rid]).fetchone()
    if not act:
        abort(404)
    from services import sports
    if sports.is_virtual(act['sportType']):
        abort(400)                                      # a game world, not a place
    rider_id = act['riderId']
    if rider_id is None or db.execute('SELECT 1 FROM Friend WHERE riderId=?', [rider_id]).fetchone():
        rider_id = whose.rider_id()
    got = planned_routes.from_activity(db, rid, rider_id)
    if not got:
        abort(400)                                      # no GPS track
    db.commit()
    route_heights.queue(db, rider_id, [got[0]])
    return redirect(url_for('saved_routes.route', route_id=got[0]))


@bp.route('/routes/<int:route_id>', methods=['DELETE'])
def delete_route(route_id):
    db = get_db()
    owned = db.execute('SELECT 1 FROM PlannedRoute WHERE id=? AND (riderId=? OR riderId IS NULL)',     # no rider: the owner's, as
                       [route_id, whose.rider_id()]).fetchone()                                         # in the lists
    if not owned:
        abort(404)
    db.execute('DELETE FROM PlannedRoute WHERE id=?', [route_id])
    db.commit()
    return '', 204


@bp.route('/export', methods=['POST'])
def export_current():
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or 'Route').strip()[:100]
    try:
        wps, _, got = _planned(data)
    except (ValueError, route_planner.PlannerError) as e:
        return _refused(e)
    if got:
        return _gpx_response(name, planned_routes.track_gpx(name, [got['track']]))
    return _gpx_response(name, _build_gpx(name, wps, _fetch_elevation_m(wps)))


@bp.route('/routes/<int:route_id>/export.gpx')
def export_saved(route_id):
    row = query_db('SELECT name, waypoints, track FROM PlannedRoute WHERE id=?', [route_id], one=True)
    if not row:
        abort(404)
    if row['track']:
        return _gpx_response(row['name'], planned_routes.track_gpx(row['name'], [json.loads(row['track'])]))
    waypoints = json.loads(row['waypoints'] or '[]')
    elevations = _fetch_elevation_m(waypoints)
    return _gpx_response(row['name'], _build_gpx(row['name'], waypoints, elevations))
