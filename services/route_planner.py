"""The route planner's routes (routes/route_builder.py): the waypoints a person clicked, joined along roads and paths they may use, on foot or by
bike. BRouter (https://github.com/abrensch/brouter) finds the way, in a container of its own beside Headwind (docker-compose.yml, the "planner"
profile) at BROUTER_URL. Without one the planner joins waypoints with straight lines.

- What the athlete may use, and what each kind of way costs, is Headwind's own BRouter profile (route_profiles/headwind.brf), one for each of on
  foot or by bike, road or off road, and the area's law (services/path_rules.py). BRouter keeps profiles sent to it over HTTP, until its container
  is made again, so one is sent whenever BRouter doesn't have it. Not one profile with profile:name=value in the address: BRouter 1.7 keeps the
  parsed profile by a sum over those, which is the same for by_bike=1, off_road=0 and by_bike=0, off_road=1, and then answers a bike with a
  walker's route.
- Each pair of waypoints is a leg, asked for by itself and remembered, so a moved waypoint asks again only for the legs beside it. A leg over a
  border keeps to the stricter side's law.
- BRouter reads map files, a 5° square each, made from OpenStreetMap every week by brouter.de. Headwind downloads the squares that a route needs
  into <data folder>/brouter/segments4, which BRouter's container reads. That tells brouter.de which squares, and nothing about the route."""
import hashlib
import json
import logging
import math
import os
import re
import threading
from collections import OrderedDict

import requests

from services import dem_tiles, jobs, path_rules, planned_routes

log = logging.getLogger(__name__)

BY = ('foot', 'bike')
SURFACES = ('road', 'offroad')
MAX_WAYPOINTS = 2000             # a track edited as a copy has hundreds, joined by straight lines
MAX_ROUTED = 100                 # legs that BRouter finds, in one route
MAX_LEG_M = 150_000              # BRouter's time grows with the square of a leg's length
MAX_SNAP_M = 500                 # BRouter takes the nearest way that may be used, up to 60 km off: further than this isn't what was clicked
TIMEOUT = (5, 90)
CACHE_LEGS = 500
USER_AGENT = dem_tiles.USER_AGENT
STATUS_NAMES = {path_rules.YES: 'yes', path_rules.PERMISSIVE: 'permissive', path_rules.UNCLEAR: 'unclear', path_rules.PUSH: 'push',
                path_rules.NO: 'no'}

MAP_HOST = 'https://brouter.de/brouter/segments4/'
MAP_JOB = 'route_map'
OLD_DAYS = 60                    # map files older than this are worth getting again
_SQUARE = re.compile(r'^[EW]\d{1,3}_[NS]\d{1,2}$')


TOO_FAR = 'One of these waypoints is too far from a road or path that you may use'


class PlannerError(Exception):
    """No route, with the reason for the page."""


class LegError(PlannerError):
    """One leg has no way: the others may."""


class NeedsMap(PlannerError):
    """BRouter hasn't the map of a square the route needs."""

    def __init__(self, squares):
        self.squares = sorted(squares)
        super().__init__('BRouter does not have the map of this area yet')


def address():
    """BRouter's address (BROUTER_URL), or None: the planner then joins waypoints with straight lines."""
    url = os.environ.get('BROUTER_URL', '').strip().rstrip('/')
    return url or None


# ── The profiles ──

def _profile(bike, off, where):
    """(name, text) of the profile for these: the file with its three values set. The name has a hash of the text, so a new version of Headwind
    never uses the profile an old one sent."""
    with open(os.path.join(os.path.dirname(__file__), 'route_profiles', 'headwind.brf'), encoding='utf-8') as f:
        text = f.read()
    for key, value in (('by_bike', int(bike)), ('off_road', int(off)), ('rules', path_rules.AREAS.index(where))):
        text, n = re.subn(rf'(?m)^(assign {key}\s*=) \d+', rf'\g<1> {value}', text)
        if n != 1:
            raise RuntimeError(f'route profile: {key} is there {n} times')
    return f"headwind-{hashlib.sha256(text.encode()).hexdigest()[:12]}", text


def _send_profile(base, name, text):
    r = requests.post(f'{base}/brouter/profile/custom_{name}', data=text.encode(), timeout=TIMEOUT,
                      headers={'Content-Type': 'text/plain; charset=utf-8', 'User-Agent': USER_AGENT})
    r.raise_for_status()
    try:
        said = r.json().get('error')
    except (ValueError, AttributeError):        # when it can't write the file, its reply is a 200 with a second reply, a 500, as the text
        log.error('BRouter could not save the route profile: %s', r.text.strip()[:200])
        raise PlannerError('BRouter could not save the route profile of Headwind. Make sure that docker-compose.yml sets CUSTOMPROFILESPATH, as in the file of this version') from None
    if said:
        log.error('BRouter refused the route profile: %s', said)
        raise PlannerError('BRouter did not accept the route profile of Headwind. Use the version of BRouter in docker-compose.yml')


# ── One leg ──

_lock = threading.Lock()         # BRouter's container finds one route at a time, and stops an older one for a newer
_legs = OrderedDict()            # (from, to, bike, off, map files) -> the leg


def _ask(base, a, b, bike, off, where):
    """BRouter's answer (GeoJSON's one feature) for a leg."""
    name, text = _profile(bike, off, where)
    url = (f'{base}/brouter?lonlats={a[1]:.6f},{a[0]:.6f}|{b[1]:.6f},{b[0]:.6f}&profile=custom_{name}&alternativeidx=0&format=geojson')
    try:
        r = requests.get(url, timeout=TIMEOUT, headers={'User-Agent': USER_AGENT})
        if r.status_code == 500 and not r.text.strip():      # what BRouter says to a profile it hasn't got
            _send_profile(base, name, text)
            r = requests.get(url, timeout=TIMEOUT, headers={'User-Agent': USER_AGENT})
        if r.status_code == 200:
            return r.json()['features'][0]
        said = r.text.strip()
    except requests.Timeout:
        raise LegError('BRouter took too long. Add a waypoint between these two') from None
    except requests.RequestException as e:
        log.warning('BRouter did not answer: %s', type(e).__name__)
        raise PlannerError('Headwind cannot connect to BRouter. Make sure that its container runs') from None
    except (ValueError, KeyError, IndexError, TypeError):
        raise PlannerError('Headwind could not read the reply of BRouter') from None
    m = re.search(r'datafile (\w+)\.rd5 not found', said)
    if m:
        raise NeedsMap({m.group(1)} | set(missing_squares([a, b])))
    if 'not mapped' in said:
        raise LegError(TOO_FAR)
    log.info('BRouter found no route: %s', said[:200] or r.status_code)
    raise LegError('There is no way between these two waypoints that you may use')


def _read(feature, bike, where):
    """{points, spans} of BRouter's answer. points: [[lat, lng, ele or None], ...]. spans: [[i0, i1, status, kind, paved], ...], the points each
    stretch goes from and to, end to end over the whole leg."""
    pts = [[round(c[1], 6), round(c[0], 6), round(c[2], 1) if len(c) > 2 else None] for c in feature['geometry']['coordinates']]
    rows = feature['properties'].get('messages') or [[]]
    col = {name: i for i, name in enumerate(rows[0])}
    rows = rows[1:]
    ends = [(int(r[col['Latitude']]), int(r[col['Longitude']])) for r in rows]
    spans, j, start = [], 0, 0
    for i in range(1, len(pts)):
        if j >= len(rows):
            break
        last = i == len(pts) - 1
        at = (round(pts[i][0] * 1e6), round(pts[i][1] * 1e6))
        if last or (abs(at[0] - ends[j][0]) <= 1 and abs(at[1] - ends[j][1]) <= 1):       # a row ends at the point it names
            t = path_rules.tags(rows[j][col['WayTags']])
            what = [path_rules.status(t, bike, where), path_rules.kind(t), path_rules.paved(t)]
            if spans and spans[-1][2:] == what:
                spans[-1][1] = i
            else:
                spans.append([start, i, *what])
            start, j = i, j + 1
    return {'points': pts, 'spans': spans}


def _areas(points):
    """The areas a line touches, looked at every 500 m or so."""
    out, since = set(), None
    for i, p in enumerate(points):
        if since is None or i == len(points) - 1 or planned_routes.distance_m([since, p]) > 500:
            out.add(path_rules.area(p[0], p[1]))
            since = p
    return out


def _between(a, b):
    n = max(1, int(planned_routes.distance_m([a, b]) / 2000))
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


def leg(a, b, bike, off):
    """The way from a to b ((lat, lng) each): {points, spans, area}. area is whose law it keeps to. Raises PlannerError."""
    base = address()
    if not base:
        raise PlannerError('The route planner has no BRouter')
    if planned_routes.distance_m([a, b]) > MAX_LEG_M:
        raise LegError(f'These two waypoints are more than {MAX_LEG_M // 1000} km apart. Add a waypoint between them')
    key = (a, b, bike, off, _map_stamp())
    with _lock:
        if key in _legs:
            _legs.move_to_end(key)
            return _legs[key]
        areas = {path_rules.area(*a), path_rules.area(*b)}
        for _ in path_rules.AREAS:                          # at most once for each: every turn adds an area, or is the last
            where = path_rules.strictest(areas)
            got = _read(_ask(base, a, b, bike, off, where), bike, where)
            areas |= _areas(got['points'])
            if path_rules.strictest(areas) == where:
                break
        for clicked, on in ((a, got['points'][0]), (b, got['points'][-1])):
            if planned_routes.distance_m([clicked, on]) > MAX_SNAP_M:
                raise LegError(TOO_FAR)
        got['area'] = where
        _legs[key] = got
        while len(_legs) > CACHE_LEGS:
            _legs.popitem(last=False)
        return got


# ── A route ──

def waypoints(raw):
    """[{lat, lng}, ...] from what the page sent, with straight: True on one that a straight line goes to. Raises ValueError with the reason."""
    if not isinstance(raw, list) or len(raw) < 2:
        raise ValueError('A route needs a minimum of 2 waypoints')
    if len(raw) > MAX_WAYPOINTS:
        raise ValueError(f'A route can have a maximum of {MAX_WAYPOINTS} waypoints')
    out = []
    try:
        for w in raw:
            lat, lng = round(float(w['lat']), 6), round(float(w['lng']), 6)
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError
            out.append({'lat': lat, 'lng': lng, **({'straight': True} if w.get('straight') else {})})
    except (TypeError, ValueError, KeyError, AttributeError):
        raise ValueError('Waypoints need a lat and lng') from None
    return out


def options(raw):
    """{by, surface} from what the page sent: on foot or by bike, road or off road. Raises ValueError."""
    by, surface = raw.get('by') or 'bike', raw.get('surface') or 'road'
    if by not in BY or surface not in SURFACES:
        raise ValueError('Select on foot or by bike, and road or off road')
    return {'by': by, 'surface': surface}


def plan(wps, by, surface):
    """The route through the waypoints (waypoints()): {legs, track, distM, gainM, status, kinds, surfaces, areas, ok}.
    legs: one for each pair, {points, spans, straight, error}. A leg with an error is a straight line, and ok is False: not a route to follow.
    track: every leg's points as one line, as planned_routes.clean gives it. status, kinds, surfaces: metres of each (STATUS_NAMES, path_rules.kind,
    'paved', 'unpaved' or 'unknown'), for the legs that BRouter found; straight: metres of the straight lines.
    Raises NeedsMap, or PlannerError when BRouter can't be reached at all."""
    bike, off = by == 'bike', surface == 'offroad'
    pts = [(w['lat'], w['lng']) for w in wps]
    straight = [bool(w.get('straight')) or not address() for w in wps]
    if sum(not s for s in straight[1:]) > MAX_ROUTED:
        raise PlannerError(f'A route can have a maximum of {MAX_ROUTED} waypoints that follow roads and paths')
    legs = []
    need = set()
    for i in range(1, len(pts)):
        out = {'points': None, 'spans': [], 'straight': straight[i], 'error': None, 'area': None}
        if not straight[i] and pts[i - 1] != pts[i]:
            try:
                got = leg(pts[i - 1], pts[i], bike, off)
                out.update(points=got['points'], spans=got['spans'], area=got['area'])
            except NeedsMap as e:
                need |= set(e.squares)
            except LegError as e:
                out['error'] = str(e)
        legs.append(out)
    if need:
        raise NeedsMap(need | set(missing_squares(pts)))
    for i, x in enumerate(legs):                            # a straight line starts and ends where the legs beside it do, which is on a way
        if x['points'] is None:
            a = legs[i - 1]['points'][-1] if i and legs[i - 1]['points'] else [*pts[i], None]
            b = legs[i + 1]['points'][0] if i + 1 < len(legs) and legs[i + 1]['points'] else [*pts[i + 1], None]
            x['points'] = [list(a), list(b)]

    status, kinds, surfaces = {}, {}, {}
    straight_m = 0.0
    for x in legs:
        if not x['spans']:
            straight_m += planned_routes.distance_m(x['points'])
        for i0, i1, s, kind, paved in x['spans']:
            m = planned_routes.distance_m(x['points'][i0:i1 + 1])
            for d, k in ((status, STATUS_NAMES[s]), (kinds, kind), (surfaces, {True: 'paved', False: 'unpaved', None: 'unknown'}[paved])):
                d[k] = d.get(k, 0) + m
        x['spans'] = [[i0, i1, STATUS_NAMES[s]] for i0, i1, s, _, _ in x['spans'] if s != path_rules.YES]
    track = planned_routes.clean([p for x in legs for p in x['points']])
    return {'legs': legs, 'track': track, 'distM': round(planned_routes.distance_m(track), 1), 'gainM': planned_routes.gain_m(track),
            'status': _whole(status), 'kinds': _whole(kinds), 'surfaces': _whole(surfaces), 'straightM': round(straight_m),
            'areas': sorted({x['area'] for x in legs if x['area']}), 'ok': not any(x['error'] for x in legs)}


def _whole(d):
    return {k: round(v) for k, v in d.items()}


# ── The map files ──

def _folder():
    return os.path.join(os.path.dirname(dem_tiles._database_path()), 'brouter', 'segments4')


def square(lat, lng):
    """'W5_N50': the 5° square with the point in, by its south-west corner, as brouter.de names its file."""
    la = min(math.floor(lat / 5) * 5, 85)
    lo = math.floor((((lng + 180) % 360) - 180) / 5) * 5
    return f"{'W' if lo < 0 else 'E'}{abs(lo)}_{'S' if la < 0 else 'N'}{abs(la)}"


def _here():
    try:
        return {n[:-4]: os.stat(os.path.join(_folder(), n)) for n in os.listdir(_folder()) if n.endswith('.rd5')}
    except OSError:
        return {}


def _map_stamp():
    return max((int(s.st_mtime) for s in _here().values()), default=0)


def _sea():
    """The squares brouter.de has no file for."""
    try:
        with open(os.path.join(_folder(), 'none.json'), encoding='utf-8') as f:
            return set(json.load(f))
    except (OSError, ValueError, TypeError):
        return set()


def missing_squares(points):
    """The squares the straight lines between the points go through that aren't downloaded."""
    need = set()
    for a, b in zip(points, points[1:]):
        need |= {square(*p) for p in _between(a, b)}
    return sorted(need - set(_here()) - _sea())


def map_status(db):
    """For the page: {squares, bytes, updated (a time stamp or None), old, job (what jobs.last says, or None)}."""
    here = _here()
    import time
    oldest = min((s.st_mtime for s in here.values()), default=None)
    last = jobs.last(db, MAP_JOB)
    return {'squares': sorted(here), 'bytes': sum(s.st_size for s in here.values()), 'updated': oldest,
            'old': oldest is not None and time.time() - oldest > OLD_DAYS * 86400,
            'job': {'state': last['state'], 'progress': last['progress'] or {}, 'error': last['error']} if last else None}


def get_map(db, squares):
    """Queue the download of these squares, or with none, of the ones here again. False when there is nothing to get."""
    want = sorted({s for s in squares if isinstance(s, str) and _SQUARE.match(s)}) or sorted(_here())
    if not want:
        return False
    jobs.enqueue(db, MAP_JOB, {'squares': want})
    return True


@jobs.handler(MAP_JOB)
def _map_job(job):
    from database import get_db
    db = get_db()
    squares = job['args']['squares']
    for i, s in enumerate(squares):
        _download(s, lambda done, total, i=i: jobs.progress(db, job['id'], done=done, total=total, square=i + 1, squares=len(squares)))


def _download(name, progress):
    """One square into the folder, in place of the one there. Raises RuntimeError with the reason."""
    if not _SQUARE.match(name):
        raise RuntimeError('Not the name of a map file')
    folder = _folder()
    final, part = os.path.join(folder, f'{name}.rd5'), os.path.join(folder, f'{name}.part')
    try:
        os.makedirs(folder, exist_ok=True)
        with requests.get(f'{MAP_HOST}{name}.rd5', stream=True, timeout=(15, 60), headers={'User-Agent': USER_AGENT}) as r:
            if r.status_code == 404:                         # sea
                with open(os.path.join(folder, 'none.json'), 'w', encoding='utf-8') as f:
                    json.dump(sorted(_sea() | {name}), f)
                return
            if r.status_code != 200:
                raise RuntimeError(f'brouter.de replied with status {r.status_code}')
            total = int(r.headers.get('Content-Length') or 0)
            dem_tiles.check_room(total or 250 << 20)
            done = said = 0
            with open(part, 'wb') as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    if done - said >= 5 << 20:
                        said = done
                        progress(done, total)
        if total and done != total:
            raise RuntimeError('The download of the map stopped before the end. Try again')
        os.replace(part, final)
        progress(done, total or done)
        log.info('Route planner: map %s downloaded (%d MB)', name, done >> 20)
    except dem_tiles.TileError as e:
        raise RuntimeError('There is not enough free space on the disk for the map') from e
    except requests.RequestException as e:
        raise RuntimeError(f'Headwind could not download the map from brouter.de ({type(e).__name__})') from e
    except OSError as e:
        raise RuntimeError(f'Headwind could not write the map to {folder}: {e.strerror}') from e
    finally:
        if os.path.exists(part):
            os.remove(part)
