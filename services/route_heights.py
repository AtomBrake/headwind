"""Heights of the ground for the saved routes (PlannedRoute) whose line has none, so that they have a climb, a profile and a better predicted
time: a GPX file without <ele>, and the straight lines of the planner. For all sports but the ones on the water, which have no climb.

A route is saved as it is, and a job (JOB) then fills its heights in (queue), because a long route is thousands of points:
- Only the points without a height get one. Between points that have one, the ground's is moved to meet them at both ends (planned_routes.meet),
  so the step between two sources is not a climb. A file with 0 for all its heights has none (planned_routes.known).
- The ground is looked up about every STEP_M along the line, with the heights between them in proportion. Where the line's own points are further
  apart than that, points go in between, or a straight line over a hill would have no climb.
- The heights come from the terrain squares on this server when they're all here. Else from the source of the climb checks (services/elevation.py),
  which sends points of the line, or the areas it goes through, to somebody else: only when the athlete permitted it, with the checks' own setting
  (Check climbs against the map) or by pressing Calculate the climb (asked). Open-Meteo gets no points inside the athlete's privacy zones, and the
  requests count in the checks' daily limit."""
import json
import logging
import math

from services import dem_tiles, elevation, jobs, planned_routes, privacy_zones, sports

log = logging.getLogger(__name__)

JOB = 'route_heights'
STEP_M = elevation.SAMPLE_M
MAX_SAMPLES = 3000              # for one route: a longer one is looked up at longer steps. 30 requests to Open-Meteo
NO_DATA = 'There is no height data for this route'
IN_ZONES = 'The part of the route without heights is in your privacy zones'
FAILED = 'Headwind could not get the heights of the ground. The log has the cause'
NO_AMAZON = ('Headwind could not download the terrain from Amazon. Make sure that the server can connect to '
             f'{dem_tiles.HOST.split("//")[1]}, and try again in {dem_tiles.RETRY_S // 60} minutes')
NO_FILE = 'Headwind could not save or read the terrain on this server. The log has the cause'
NO_METEO = 'Open-Meteo did not send the heights. Try again later'


def lacks(row):
    """Whether a PlannedRoute row (sportType, track, waypoints) has points without a height, and is for a sport that climbs."""
    if not sports.has_climbing(row['sportType']) or sports.is_virtual(row['sportType']):
        return False
    return any(p[2] is None for p in _line(row))


def _line(row):
    """The row's points with the heights that they have: its track, else its waypoints."""
    try:
        if row['track']:
            return planned_routes.known(json.loads(row['track']))
        got = planned_routes.clean([[w['lat'], w['lng']] for w in json.loads(row['waypoints'] or '[]')])
    except (TypeError, ValueError, KeyError, IndexError):
        return []
    return got if len(got) > 1 else []


def fill(track, look_up):
    """The track ([[lat, lng, height or None], ...]) with a height at each point. look_up(points): the ground at [(lat, lng), ...], None where it
    isn't known. Raises elevation.ElevationLookupError when it's known nowhere."""
    track = planned_routes.known(track)
    parts, i = [], 0                                        # the runs without heights, each with the known point before and after it
    while i < len(track):
        if track[i][2] is not None:
            i += 1
            continue
        j = i
        while j + 1 < len(track) and track[j + 1][2] is None:
            j += 1
        parts.append((max(0, i - 1), min(len(track) - 1, j + 1)))
        i = j + 1
    if not parts:
        return track
    step = max(STEP_M, sum(planned_routes.distance_m(track[a:b + 1]) for a, b in parts) / MAX_SAMPLES)
    runs = []
    for a, b in parts:
        pts = _close(track[a:b + 1], step)
        along = [0.0]
        for p, q in zip(pts, pts[1:]):
            along.append(along[-1] + planned_routes.distance_m([p, q]))
        runs.append((a, b, pts, along, elevation._sample_track([tuple(p[:2]) for p in pts], along, step)))
    ground = look_up([p for *_, samples in runs for _, p in samples])
    out, at, since, found = [], 0, 0, False
    for a, b, pts, along, samples in runs:
        high = [(d, float(z)) for (d, _), z in zip(samples, ground[at:at + len(samples)]) if z is not None and math.isfinite(z)]
        at += len(samples)
        if high:
            found = True
            pts = planned_routes.meet([[p[0], p[1], elevation._interpolate(d, high)] for p, d in zip(pts, along)], pts[0][2], pts[-1][2])
        out += track[since:a] + (pts if a >= since else pts[1:])     # two runs can share the known point between them
        since = b + 1
    if not found:
        raise elevation.ElevationLookupError(NO_DATA)
    return out + track[since:]


def _close(pts, step):
    """The points with others between them where they're more than step apart."""
    out = [pts[0]]
    for p, q in zip(pts, pts[1:]):
        n = math.ceil(planned_routes.distance_m([p, q]) / step)
        turn = (q[1] - p[1] + 180) % 360 - 180              # the short way over the 180° line
        out += [[round(p[0] + (q[0] - p[0]) * k / n, 6), round((p[1] + turn * k / n + 180) % 360 - 180, 6), None] for k in range(1, n)]
        out.append(q)
    return out


def _ground(db, rider_id, asked):
    """look_up for fill: from the squares here, else from the climb checks' source if the athlete permits it."""
    def look_up(points):
        try:
            return dem_tiles.heights(points)
        except dem_tiles.TileError:
            pass
        if not (asked or elevation._opted_in(db)):
            raise elevation.ElevationLookupError('Headwind may not ask for the heights of the ground')
        if elevation.terrain_source(db) == 'glo30':
            return _from_squares(db, rider_id, points)
        hider = privacy_zones.hider(db, rider_id)
        sent = [i for i, p in enumerate(points) if not hider.inside(*p)]
        if not sent:
            raise elevation.ElevationLookupError(IN_ZONES)
        got = elevation.fetch_elevation_m([{'lat': round(points[i][0], 6), 'lng': round(points[i][1], 6)} for i in sent], db=db)
        out = [None] * len(points)
        for i, z in zip(sent, got):
            out[i] = z
        return out
    return look_up


def _from_squares(db, rider_id, points):
    """The heights from squares downloaded for them, which go again when the athlete doesn't keep them all."""
    before = dem_tiles.on_disk()
    try:
        return elevation.fetch_elevation_m([{'lat': p[0], 'lng': p[1]} for p in points], db=db)
    finally:
        if not elevation.terrain_keep(db) and not jobs.active(db, elevation.JOB):       # a check that runs deletes them itself
            new = dem_tiles.keys_for(points) & dem_tiles.on_disk() - before
            dem_tiles.remove(new - elevation.recent_squares(db, rider_id))


def queue(db, rider_id, ids, asked=False):
    """Fill in the heights of those of these routes that lack them, in the background. asked: the athlete pressed Calculate the climb. Else only
    when nothing has to leave this server for it, or the athlete permits that. Called after the routes are committed."""
    want = []
    for rid in dict.fromkeys(ids):
        row = db.execute('SELECT sportType, track, waypoints FROM PlannedRoute WHERE id=?', [rid]).fetchone()
        if row and lacks(row) and (asked or elevation._opted_in(db) or not dem_tiles.missing(dem_tiles.keys_for((p[0], p[1]) for p in _line(row)))):
            want.append(rid)
    if want:
        jobs.enqueue(db, JOB, {'rider': rider_id, 'ids': want, 'asked': asked}, once=False)


def queue_from(db, rider_id, source):
    """queue for the athlete's routes from a Strava export or Garmin that have no climb yet, after an import of them."""
    queue(db, rider_id, [r[0] for r in db.execute('SELECT id FROM PlannedRoute WHERE riderId IS ? AND source=? AND elevationGain IS NULL',
                                                  [rider_id, source])])


def state(db, row):
    """For a page with the route (row: id, sportType, track, waypoints): None when it lacks no heights, else {state, error, sends}. state: 'waiting'
    (a job does it), 'failed' (with the error) or 'none'. sends: what a press of Calculate the climb sends, and to whom."""
    if not lacks(row):
        return None
    last = db.execute('''SELECT state, error FROM Job WHERE kind=? AND EXISTS (SELECT 1 FROM json_each(Job.args, '$.ids') WHERE value=?)
                         ORDER BY id DESC LIMIT 1''', [JOB, row['id']]).fetchone()
    now = 'none' if not last or last['state'] == 'done' else 'waiting' if last['state'] in ('queued', 'running') else 'failed'
    if elevation.terrain_source(db) == 'glo30':
        sends = 'Headwind downloads the terrain of this area from Amazon, if it is not here. Amazon sees the area, but not the route.'
    else:
        sends = 'Headwind sends points along the route to Open-Meteo, but no points in your privacy zones.'
    return {'state': now, 'error': last['error'] if now == 'failed' else None, 'sends': sends}


def _why(e):
    """What the page says about a failed lookup. Not the error's own text, which can have addresses and paths: that is for the log. The one for a
    disk that is too full has only sizes."""
    if str(e) in (NO_DATA, IN_ZONES):
        return str(e)
    cause = e.__cause__
    if isinstance(cause, dem_tiles.NoRoom):
        return str(cause)
    if isinstance(cause, dem_tiles.TileError):
        return NO_AMAZON if isinstance(cause, dem_tiles.NoReply) else NO_FILE
    return NO_METEO if isinstance(cause, elevation.requests.RequestException) else FAILED


@jobs.handler(JOB)
def _job(job):
    from database import get_db
    db, args = get_db(), job['args']
    failed = None
    for rid in args['ids']:
        try:
            _fill_route(db, rid, args['rider'], args.get('asked'))
        except elevation.ElevationQuotaExceeded as e:       # the same for the others
            raise RuntimeError(str(e)) from e
        except elevation.ElevationLookupError as e:
            log.warning('Heights of route %s: %s', rid, e)
            failed = _why(e)
    if failed:
        raise RuntimeError(failed)


def _fill_route(db, route_id, rider_id, asked):
    row = db.execute('SELECT sportType, track, waypoints FROM PlannedRoute WHERE id=?', [route_id]).fetchone()
    if not row or not lacks(row):
        return
    track = fill(_line(row), _ground(db, rider_id, asked))
    # Not when the planner changed the route meanwhile: saving it queued it again
    db.execute('UPDATE PlannedRoute SET track=?, elevationGain=? WHERE id=? AND track IS ? AND waypoints IS ?',
               [json.dumps(track, separators=(',', ':')), planned_routes.gain_m(track), route_id, row['track'], row['waypoints']])
    db.commit()
