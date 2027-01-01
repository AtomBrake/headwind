"""Zwift's routes: the ones each virtual ride and run did, with the time of each lap. The Zwift page (routes/zwift_page.py) has them all with your
best times, and an activity's own page says which it was on, "Volcano Flat · 3 laps".

A lap counts when the track follows the whole line of the route, from its start to its end, in its direction. Its time is from the start line to
the finish line, stops included, as Zwift's own is, and without the lead-in (the way from the pens to the start line). Laps are found once for each
activity and kept (ZwiftLap, and ZwiftLooked for the activities looked at): as one's page opens, and in the worker for the rest (queue).

Which route an activity was on (of) is not kept, as its name can change. Two things say it:
  - The name that Zwift gives it, "Zwift - Volcano Flat in Watopia" (or "Zwift - Race: ... on Volcano Flat in Watopia"): the route that was
    picked. It wins over the track, as a ride that stopped early was still on it.
  - Its laps. A ride can have done several routes (a short circuit is part of many longer ones), so it's the one that covers the most of the ride,
    and none when that isn't much of it.

The routes (services/zwift_data/routes.json) are from zwift-data (MIT, Andi Pätzold), made by scripts/zwift_routes.py. The server gets newer ones
itself (services/zwift_update.py). This is not in zwift.py,
which is code that reads files (services/reimport.READER_MODULES): any change there makes the next import read every file again."""
import json
import logging
import os
import re
import zlib
from collections import namedtuple
from functools import lru_cache
from math import cos, hypot, radians
from pathlib import Path

import numpy as np

from services import jobs, sports, tasks, tracks, zwift
from services import streams as _streams

log = logging.getLogger(__name__)

DATA = Path(__file__).parent / 'zwift_data' / 'routes.json'
FILE = 'zwift_routes.json'      # the newer ones that the server got itself, beside the database
FEWEST = 200            # routes in a list, or it isn't whole
JOB = 'zwift_laps'
VERSION = 1             # raise it when the way laps are found changes: every activity is looked at again, as when the routes change (Data.look)
TOL_M = 30              # metres the track may be from the route: a different side of the road, and the package's rounding
SMOOTH_M = 5            # the track without its small wobbles, which make it longer than the road
RIDE_STEP_M = 10        # the track is looked at every this many metres,
ROUTE_STEP_M = 25       # and the route every this many
AHEAD = 9               # steps of the track that the next point of the route can be ahead: 90 m for 25, so it can weave but not leave it
LINE = 7                # steps of the track, from where it comes within TOL_M of a line, in which it crosses it
MISSED = 0.02           # the part of a route that may be off the track (a gap in the recording, a road that Zwift moved)
MISSED_RUN = 4          # and never more of it than this in a row: 100 m
MAX_TRACK_M = 2_000_000  # a virtual ride is not longer than this
MOST = 0.4              # of the activity that a route (all its laps) must cover to be the one it was on
AT_ONCE = 5             # activities not looked at yet that a page looks at itself; more are the worker's
_BATCH = 20
_M_PER_DEG = 111_320.0

_ROUTE_FIELDS = ('slug', 'name', 'world', 'ride', 'event', 'km', 'climb', 'lead', 'line')
Route = namedtuple('Route', (*_ROUTE_FIELDS, 'xp', 'strava', 'insider', 'segments'))   # ride: False for a run-only one; lead: the lead-in, km;
                        # xp: 0 when not known; strava, insider: links or ''; segments: the slugs of the ones on it, in order
Segment = namedtuple('Segment', 'slug name world kind km grade strava line')      # grade: the average, in %, or None
KINDS = {'climb': 'Climb', 'sprint': 'Sprint', 'segment': 'Lap'}                  # Segment.kind, and what the pages call it
SEGMENT = 'segment:'    # before a segment's slug where a lap keeps a route's: a circuit can be both
Data = namedtuple('Data', 'routes segments package look')      # {slug: Route}, {slug: Segment}, zwift-data's version as numbers, and what ZwiftLooked keeps
Lap = namedtuple('Lap', 'route start_s secs')                                     # route: its slug, or SEGMENT and a segment's; start_s: into the activity; both None with no times


def forget_old(db):
    """After the routes changed: every activity waits to be looked at again. Does not commit."""
    look = data().look
    db.execute('DELETE FROM ZwiftLap WHERE activityId IN (SELECT activityId FROM ZwiftLooked WHERE version IS NOT ?)', [look])
    db.execute('DELETE FROM ZwiftLooked WHERE version IS NOT ?', [look])


def ensure_schema(db):
    """At every start after the Activity table's last rebuild (database._every_start), as the triggers are on it. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ZwiftLap (
        activityId TEXT NOT NULL,
        route      TEXT NOT NULL,           -- its slug in routes.json, or 'segment:' and a segment's
        startSecs  REAL,                    -- seconds into the activity; NULL, as elapsedSecs, for a track with no times
        elapsedSecs REAL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_zwiftlap_activity ON ZwiftLap(activityId)')
    db.execute('CREATE INDEX IF NOT EXISTS idx_zwiftlap_route ON ZwiftLap(route)')
    db.execute('''CREATE TABLE IF NOT EXISTS ZwiftLooked (
        activityId TEXT PRIMARY KEY,
        world      TEXT,                    -- the slug of the world its track is in (services/zwift.WORLDS), or NULL for none
        trackM     REAL,                    -- the length of its track
        version    TEXT                     -- Data.look then
    )''')
    forget_old(db)
    # Each page asks whether the owner has a Zwift activity (services/features): from this index alone when there is no virtual one
    db.execute('CREATE INDEX IF NOT EXISTS idx_activity_rider_sport ON Activity(riderId, sportType)')
    from services import zwift_update
    zwift_update.ensure_schema(db)
    # Looked at again after its track changes; gone with the activity. AFTER INSERT covers INSERT OR REPLACE, whose delete fires no trigger
    for name, on, row in (('insert', 'INSERT ON Activity', 'NEW.id'), ('id', 'UPDATE OF id ON Activity', 'OLD.id'),
                          ('delete', 'DELETE ON Activity', 'OLD.id'), ('streams_insert', 'INSERT ON ActivityStream', 'NEW.activityId'),
                          ('streams_update', 'UPDATE ON ActivityStream', 'NEW.activityId'),
                          ('streams_delete', 'DELETE ON ActivityStream', 'OLD.activityId')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS ZwiftLap_{name} AFTER {on} BEGIN
                       DELETE FROM ZwiftLap WHERE activityId = {row}; DELETE FROM ZwiftLooked WHERE activityId = {row}; END''')


# ---------- the routes ----------

def _is(v, kind):
    return isinstance(v, kind) and (kind is bool or not isinstance(v, bool)) and v == v and abs(v if kind != str else 0) < 1e6


_NUM = (int, float)
_ROUTE = dict(slug=str, name=str, world=str, line=str, ride=bool, event=bool, km=_NUM, climb=_NUM, lead=_NUM)
_SEGMENT = dict(slug=str, name=str, world=str, line=str, kind=str, km=_NUM)
_LINKS = {'strava': 'https://www.strava.com/', 'insider': 'https://zwiftinsider.com/'}      # the only places a link from the list can go


def _rows(rows, kinds):
    """The rows of a list, checked, without those in a world that this version of Headwind has no map of."""
    import polyline
    if not isinstance(rows, list):
        raise ValueError('it is not a list of routes')
    for r in rows:
        if not isinstance(r, dict) or not all(k in r and _is(r[k], kind) for k, kind in kinds.items()):
            raise ValueError('a route is not complete')
        if not re.fullmatch(r'[a-z0-9-]{1,100}', r['slug']) or not 0 < len(r['name']) <= 100 or r['km'] <= 0:
            raise ValueError('a route has a wrong value')
        try:
            points = polyline.decode(r['line'])
        except Exception as e:
            raise ValueError(f"the line of {r['slug']} is damaged") from e
        if r['world'] not in zwift.BY_SLUG:
            continue
        at = zwift.world_of(*(f(p[i] for p in points) for i in (0, 1) for f in (min, max))) if len(points) > 1 else None
        if points and (not at or at['slug'] != r['world']):
            raise ValueError(f"the line of {r['slug']} is not in its world")
        links = {k: r[k] if isinstance(r.get(k), str) and re.fullmatch(re.escape(at) + r'[\w/-]*', r[k]) else '' for k, at in _LINKS.items()}
        yield {**r, **links}


def read(raw):
    """The Data of a routes.json (bytes). Raises ValueError for one that isn't whole, as it can come from the internet (services/zwift_update.py).
    The segments, and what only some routes have, came later: a list without them is read too."""
    said = json.loads(raw)                      # a JSONDecodeError and a UnicodeDecodeError are ValueErrors
    if not isinstance(said, dict) or not re.fullmatch(r'\d+(\.\d+)+', str(said.get('version'))):
        raise ValueError('it is not a list of routes')
    segments = {r['slug']: Segment(r['slug'], r['name'], r['world'], r['kind'] if r['kind'] in KINDS else 'segment', r['km'],
                                   r['grade'] if _is(r.get('grade'), _NUM) else None, r['strava'], r['line'])
                for r in _rows(said.get('segments') or [], _SEGMENT)}
    routes = {r['slug']: Route(*(r[k] for k in _ROUTE_FIELDS), r['xp'] if _is(r.get('xp'), int) else 0, r['strava'], r['insider'],
                               tuple(s for s in r.get('segments') or () if isinstance(s, str) and s in segments))
              for r in _rows(said.get('routes'), _ROUTE)}
    if len(routes) < FEWEST:
        raise ValueError(f'it has only {len(routes)} routes')
    by_name = [dict(sorted(d.items(), key=lambda kv: kv[1].name.casefold())) for d in (routes, segments)]
    # without the first line, which only names the package: newer data with the same routes needs no new look at the activities
    return Data(*by_name, tuple(int(n) for n in said['version'].split('.')), f"{VERSION}-{zlib.crc32(raw.partition(b'\n')[2]):08x}")


def saved_path():
    """Where the routes that this server got itself are (services/zwift_update.py), beside the database."""
    from config import Config
    return os.path.join(os.path.dirname(os.path.abspath(Config.DATABASE)), FILE)


@lru_cache(maxsize=4)
def _load(path, stamp):
    """read() of a file as it was at `stamp`, or None for a damaged one."""
    try:
        return read(Path(path).read_bytes())
    except (OSError, ValueError) as e:
        log.warning('Headwind could not read the Zwift routes in %s: %s', path, e)
        return None


def data():
    """The newest routes here: the ones this version of Headwind came with, or the ones the server got since. Looks at the file's date each time,
    as the worker writes it and the web server reads it."""
    ours = _load(str(DATA), 0)
    path = saved_path()
    try:
        at = os.stat(path)
    except OSError:
        return ours
    got = _load(path, (at.st_mtime_ns, at.st_size))
    return got if got and got.segments and got.package > ours.package else ours       # (a list from before the segments is not newer)


def routes():
    """{slug: Route}, by name."""
    return data().routes


def segments():
    """{slug: Segment}, by name."""
    return data().segments


def line(route):
    """A Route's or Segment's [[lat, lng], ...], from its start line to its finish; [] for the few that the package has no line of."""
    import polyline
    return polyline.decode(route.line)


def _flat(points, world):
    """[lat, lng] points in a world as x and y in metres."""
    a = np.array(points, dtype=float)
    return np.column_stack((a[:, 1] * _M_PER_DEG * cos(radians(zwift.BY_SLUG[world]['box'][0])), a[:, 0] * _M_PER_DEG))


def _along(xy):
    """Metres along a line at each of its points."""
    return np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))))


def _spaced(xy, step):
    """(the line as points `step` metres apart, its last point kept, and how far along each is)."""
    along = _along(xy)
    at = np.append(np.arange(0, along[-1], step), along[-1])
    return np.column_stack((np.interp(at, along, xy[:, 0]), np.interp(at, along, xy[:, 1]))), at


def _lines(world):
    """[(its key in ZwiftLap, its points every ROUTE_STEP_M)] of a world's routes and segments that have a line."""
    return _spaced_lines(world, data().look)


@lru_cache(maxsize=2 * len(zwift.WORLDS))
def _spaced_lines(world, look):
    keyed = [*((slug, r) for slug, r in routes().items()), *((SEGMENT + slug, s) for slug, s in segments().items())]
    return [(key, _spaced(_flat(line(r), world), ROUTE_STEP_M)[0]) for key, r in keyed if r.world == world and r.line]


# ---------- finding the laps (pure) ----------

def _follow(ride, route, start):
    """The index in `ride` where it first reaches the end of `route`, followed from index `start`; None when it leaves the route. Keeps every place
    on the track that can be this far along the route, not only the nearest: where a road comes back on itself, the nearest can be the way back."""
    at, missed, run, allowed = [start], 0, 0, max(MISSED * len(route), 1)
    for x, y in route:
        here, k = [], 0
        for i in range(at[0], min(at[-1] + AHEAD + 1, len(ride))):
            while k + 1 < len(at) and at[k + 1] <= i:
                k += 1
            if i - at[k] <= AHEAD and hypot(ride[i][0] - x, ride[i][1] - y) < TOL_M:
                here.append(i)
        if here:
            at, run = here, 0
            continue
        missed, run = missed + 1, run + 1
        if missed > allowed or run > MISSED_RUN:
            return None
    return at[0]


def _cells(points):
    """The TOL_M squares that the points are in."""
    return set(map(tuple, (points // TOL_M).astype(int).tolist()))


def _crossed(xy, times, lo, hi, point, last=False):
    """When the track, between its points lo and hi, was nearest to a line's point: between two points, the time between theirs. last: the last
    such moment, for someone who waited on the start line. None with no time there."""
    a, b = xy[lo:hi], xy[lo + 1:hi + 1]
    if not len(a):
        return None
    d = b - a
    f = np.clip(((point - a) * d).sum(axis=1) / np.maximum((d * d).sum(axis=1), 1e-9), 0, 1)
    off = np.hypot(*(a + d * f[:, None] - point).T)
    near = np.flatnonzero(off <= off.min() + 0.5)
    i = int(near[-1] if last else near[0])
    t = times[lo + i] + (times[lo + i + 1] - times[lo + i]) * f[i]
    return float(t) if np.isfinite(t) else None


def find(coords, times=None):
    """(world slug, metres of track, [Lap]) for a track of [lat, lng] (None or [None, None] where there was no fix), with the seconds at each point
    when known; (None, None, []) for one in no Zwift world."""
    keep = [i for i, p in enumerate(coords) if p and len(p) >= 2 and p[0] is not None and p[1] is not None]
    if len(keep) < 2:
        return None, None, []
    pts = [(coords[i][0], coords[i][1]) for i in keep]
    lats, lngs = zip(*pts)
    world = zwift.world_of(min(lats), max(lats), min(lngs), max(lngs))
    if not world:
        return None, None, []
    world = world['slug']
    if times is not None and len(times) == len(coords):
        times = np.array([times[i] for i in keep], dtype=float)
    else:
        times = None
    xy = _flat(pts, world)
    raw = _along(xy)
    if not 0 < raw[-1] <= MAX_TRACK_M:          # never moved, or a track that jumps about: it's followed a step at a time
        return world, 0.0, []
    bends = tracks.keep_indexes(xy[:, 0].tolist(), xy[:, 1].tolist(), SMOOTH_M)
    ride, at = _spaced(xy[bends], RIDE_STEP_M)
    index = np.searchsorted(raw, np.interp(at, _along(xy[bends]), raw[bends]))        # the recorded point at each step of `ride`
    cells = _cells(ride)
    near = {(x + i, y + j) for x, y in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    track, laps = ride.tolist(), []

    def when(step, point, last=False):
        return _crossed(xy, times, max(index[step] - 1, 0), index[min(step + LINE, len(index) - 1)], point, last) if times is not None else None

    for key, points in _lines(world):
        own = _cells(points)
        if len(own & near) < 0.9 * len(own):    # a quick no for most of them
            continue
        line_xy, after, last = points.tolist(), 0, None
        for i in np.flatnonzero(np.hypot(*(ride - points[0]).T) < TOL_M).tolist():
            end = _follow(track, line_xy, i) if i >= after else None
            if end is None:
                continue
            after = max(end - AHEAD, i + 1)     # a lap's end is the next one's start
            t0, t1 = when(i, points[0], last=True), when(end, points[-1])
            timed = t0 is not None and t1 is not None
            if timed and (t1 <= t0 or last and t0 - last.start_s < last.secs / 2):      # the same one again: a sprint can be as short as the
                continue                                                                # steps from which its start is in reach
            laps.append(Lap(key, t0 if timed else None, t1 - t0 if timed else None))
            last = laps[-1] if timed else last
    return world, float(at[-1]), laps


# ---------- keeping them ----------

def _waiting_sql(where='1'):
    return (f"FROM Activity a WHERE {sports.virtual_sql('a.sportType')} AND {where} "
            'AND NOT EXISTS (SELECT 1 FROM ZwiftLooked z WHERE z.activityId = a.id)')


def waiting(db, rider_id=None):
    """The ids of the virtual activities (a rider's, or everyone's) not looked at yet, newest first."""
    where, params = ('1', []) if rider_id is None else ('a.riderId = ?', [rider_id])
    return [r[0] for r in db.execute(f'SELECT a.id {_waiting_sql(where)} ORDER BY a.startDateLocal DESC', params)]


def _look(db, act_id):
    """What find() gives for an activity's saved track, or for the line of its summary when that's all there is. Reads only."""
    row = db.execute('SELECT a.summaryPolyline, s.data FROM Activity a LEFT JOIN ActivityStream s ON s.activityId = a.id WHERE a.id=?',
                     [act_id]).fetchone()
    try:
        streams = json.loads((row and _streams.unpack(row[1])) or '{}') or {}
        coords, times = ((streams.get(k) or {}).get('data') or [] for k in ('latlng', 'time'))
        if not coords and row and row[0]:
            import polyline
            coords, times = polyline.decode(row[0]), None
        return find(coords, times)
    except Exception:                           # marked as looked at all the same, or every page would try again
        log.warning('Finding the Zwift routes of %s failed', act_id, exc_info=True)
        return None, None, []


def _keep(db, act_id, found):
    world, track_m, laps = found
    db.execute('DELETE FROM ZwiftLap WHERE activityId=?', [act_id])
    db.executemany('INSERT INTO ZwiftLap (activityId, route, startSecs, elapsedSecs) VALUES (?, ?, ?, ?)', [(act_id, *lap) for lap in laps])
    db.execute('INSERT OR REPLACE INTO ZwiftLooked (activityId, world, trackM, version) VALUES (?, ?, ?, ?)', [act_id, world, track_m, data().look])


def fill(db, on_batch=None, ids=None):
    """Look at every activity waiting() (or these ids). Each batch is worked out before anything is written, so the write lock is held for the
    writes alone. Commits. Returns how many."""
    ids = waiting(db) if ids is None else ids
    for i in range(0, len(ids), _BATCH):
        batch = [(aid, _look(db, aid)) for aid in ids[i:i + _BATCH]]
        for aid, found in batch:
            _keep(db, aid, found)
        if on_batch:
            on_batch(min(i + _BATCH, len(ids)), len(ids))
        db.commit()
    return len(ids)


def queue(db):
    """Queue fill() for the worker when something waits: after an update, as the worker starts, and from the Zwift page. Commits."""
    return jobs.enqueue(db, JOB) if db.execute(f'SELECT 1 {_waiting_sql()} LIMIT 1').fetchone() else None


@jobs.handler(JOB)
def _job(job):
    from database import get_db
    db = get_db()
    with tasks.run(db, JOB, 'Find the routes of Zwift activities') as t:
        n = fill(db, on_batch=lambda done, total: tasks.progress(db, t.id, done, total))
        t.result = f"{n:,} activit{'y' if n == 1 else 'ies'} compared with the routes of Zwift"


def catch_up(db, rider_id):
    """For the Zwift page: look at a few new activities now, or leave many to the worker. Returns how many are still waiting."""
    ids = waiting(db, rider_id)
    if len(ids) <= AT_ONCE:
        fill(db, ids=ids)
        return 0
    queue(db)
    return len(ids)


# ---------- the route an activity was on ----------

def _plain(text):
    return ' '.join(text.replace('\u2019', "'").casefold().split())


def named(name, world):
    """The Route that an activity's name says, "Zwift - Volcano Flat in Watopia", or None. Only one of the world its track is in."""
    said = re.fullmatch(rf"(.+) in {re.escape(_plain(zwift.BY_SLUG[world]['name']))}", _plain(name or ''))
    if not said:
        return None
    found = [r for r in routes().values() if r.world == world and re.search(rf"(^|- |: | on ){re.escape(_plain(r.name))}$", said[1])]
    return max(found, key=lambda r: len(r.name), default=None)


def of(db, act_id, name, sport):
    """The route a virtual activity was on, {slug, name, laps, text}, or None: for a real one, and when nothing says which. laps is 0 when only its
    name says it. Looks at the activity first when nobody has, and commits that."""
    if not sports.is_virtual(sport):
        return None
    looked = db.execute('SELECT world, trackM FROM ZwiftLooked WHERE activityId=?', [act_id]).fetchone()
    if not looked:
        fill(db, ids=[act_id])
        looked = db.execute('SELECT world, trackM FROM ZwiftLooked WHERE activityId=?', [act_id]).fetchone()
    if not looked or not looked[0]:
        return None
    laps = {r[0]: r[1] for r in db.execute('SELECT route, COUNT(*) FROM ZwiftLap WHERE activityId=? GROUP BY route', [act_id])}
    route = named(name, looked[0]) or _main(laps, sports.is_ride(sport), looked[1])
    if not route:
        return None
    n = laps.get(route.slug, 0)
    return {'slug': route.slug, 'name': route.name, 'laps': n, 'text': route.name + (f' · {n} laps' if n > 1 else '')}


def _main(laps, is_ride, track_m):
    """The Route of {slug: laps} that covers the most of the activity, or None."""
    done = [(n * routes()[slug].km * 1000, routes()[slug], n) for slug, n in laps.items() if slug in routes()]
    done = [d for d in done if (d[1].ride or not is_ride) and d[0] >= MOST * track_m]
    if not done:
        return None
    most = max(d[0] for d in done)          # the same roads can have two names: a run's own for a run, then one that isn't for events only
    return max((d for d in done if d[0] >= 0.97 * most), key=lambda d: (d[1].ride == is_ride, not d[1].event, -d[2], d[0]))[1]


# ---------- your times ----------

SPORTS = (('ride', 'Rides', '🚴'), ('run', 'Runs', '🏃'))


def _sport_sql(sport):
    """SQL on Activity a: a virtual activity that is a ride, or one that isn't. A real one never has laps that count (its sport was changed)."""
    ride = "(lower(a.sportType) LIKE '%ride%' OR lower(a.sportType) LIKE '%cycl%')"         # sports.is_ride
    return f"{sports.virtual_sql('a.sportType')} AND {ride if sport == 'ride' else f'NOT {ride}'}"


def for_sport(sport):
    """The routes that Zwift has for a sport: a ride can't do the run-only ones."""
    return [r for r in routes().values() if r.ride or sport != 'ride']


def bests(db, rider_id, sport):
    """{key: {best, activity, times, last, last_activity}} of a rider's laps in a sport ('ride' or 'run'): the fastest, in seconds, and the activity that has it,
    how many there are, and the day of the newest and its activity."""
    out = {}
    for slug, secs, day, act_id in db.execute(f'''SELECT z.route, z.elapsedSecs, a.startDateLocal, a.id FROM ZwiftLap z JOIN Activity a
            ON a.id = z.activityId WHERE a.riderId = ? AND z.elapsedSecs IS NOT NULL AND {_sport_sql(sport)}
            ORDER BY z.elapsedSecs, a.startDateLocal''', [rider_id]):
        b = out.setdefault(slug, {'best': secs, 'times': 0, 'last': day, 'activity': act_id, 'last_activity': act_id})
        b['times'] += 1
        if day > b['last']:
            b['last'], b['last_activity'] = day, act_id
    return out


def times(db, rider_id, slug, sport):
    """Every lap of a route (or a segment, by SEGMENT and its slug) by a rider in a sport, the fastest first: [{secs, start_s, activity, name, sport, day, behind}]."""
    rows = db.execute(f'''SELECT z.elapsedSecs, z.startSecs, a.id, a.name, a.sportType, a.startDateLocal FROM ZwiftLap z JOIN Activity a
        ON a.id = z.activityId WHERE z.route = ? AND a.riderId = ? AND z.elapsedSecs IS NOT NULL AND {_sport_sql(sport)}
        ORDER BY z.elapsedSecs, a.startDateLocal''', [slug, rider_id]).fetchall()
    return [{'secs': r[0], 'start_s': r[1], 'activity': r[2], 'name': r[3] or r[4], 'sport': r[4], 'day': r[5], 'behind': r[0] - rows[0][0]}
            for r in rows]


def on_activity(db, act_id, rider_id, sport):
    """The segments done in an activity, in order: [{segment, secs, start_s, best, behind}], best: whether it is the rider's fastest in the sport,
    and behind that one in seconds."""
    kind = 'ride' if sports.is_ride(sport) else 'run'
    rows = db.execute("SELECT route, startSecs, elapsedSecs FROM ZwiftLap WHERE activityId = ? AND route LIKE 'segment:%' AND elapsedSecs IS NOT NULL "
                      'ORDER BY startSecs, elapsedSecs', [act_id]).fetchall()
    known, fastest = segments(), bests(db, rider_id, kind) if rows else {}
    out = []
    for key, start, secs in rows:
        s = known.get(key[len(SEGMENT):])
        if s and key in fastest:
            behind = secs - fastest[key]['best']
            out.append({'segment': s, 'secs': secs, 'start_s': start, 'best': behind < 0.5, 'behind': behind})
    return out
