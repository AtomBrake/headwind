"""Trail challenges: a challenge (services/challenges.py) of metric 'trail', the whole of a long route (the Coast to Coast, about 300 km) covered
bit by bit over months. Every activity of the challenge's sports in its dates counts for the stretches of the trail it follows, however it got
there and wherever it went after: two linear days one weekend, a circular walk the next that follows the trail one way and comes back another.
On your own, or with friends invited as for any challenge; each instance works out everyone's coverage from the activities it can see.

The trail is the line of a saved route (PlannedRoute.track, services/planned_routes.py), thinned (make_line) and kept on the challenge as it was
sent (ChallengeTrail), so it travels on the 'challenge' line and every instance in it cuts the same pieces from the same points. At 5 m of
thinning a route takes about 9 points a kilometre: the Coast to Coast's line is some 2,700 points, about 60 KB on the feed.

Coverage. The line is cut into PIECE_M pieces by distance along it. Each GPS point of an activity is matched to the nearest place on the trail
within NEAR_M, and to the place on each other pass of it nearly as near (where the trail goes the same way twice: out and back, a loop's start
and finish on one road), and two points in a row that both are mark the stretch of trail between their places as covered, when that stretch is
about as long as the step between them: a track crossing the trail at right angles matches the same place twice and covers nothing, a lone
stray point has no partner, and walking it the other way covers the same.

Long trails are walked with small diversions: a path closed by a landslip and sent round inland, the line drawn on the far side of a river
or kinked where the route was drawn, bad GPS under trees, a road on the way through a town. So a gap of up to DIVERT_M in one activity's
own coverage, between two stretches it followed, counts too when the way it went between them kept within DIVERT_NEAR_M of the trail (or,
for a longer gap, half its length, up to DIVERT_FAR_M), and every bit of the trail in the gap is as near the way it went and no further from
it than the distance it went: a detour round a field or a closed cliff path counts, a short cut across the neck of a big headland doesn't.
A gap between where one activity left off and another began isn't filled: no one track shows the way between. A piece is done when one activity covers COVER_SHARE of it. Each counting activity's done pieces are TrailCoverage rows; a
rider's are the union of theirs, so a stretch done twice counts once.

When. Triggers queue an activity (TrailPending) whenever its streams are stored or changed, or its sport, date or rider changes: our own
import and sync, a re-import, a trim, and each friend's activity in routes/friends._store_ride, whatever the path. settle() works the queue:
a few at once in place (services/ingest.after_ride_added, the end of a friend sync), more in the worker. A challenge started, joined or
changed, and a friend new to one, has its activities already here worked out in the worker (queue), only those whose ActivityTrack box and
cells reach the trail.

Leaving one out. The activity page lists the trail challenges an activity counts for, with an untick (TrailExclude): a dog walk along the trail
that shouldn't count. Unticks are applied when the standings are worked out, so ticking it back is immediate. Each rider's own go out on their
'challenge' line (`excluded`: their activity ids), so every instance in it leaves the same ones out.
"""
import json
import logging
from bisect import bisect_left, bisect_right
from datetime import date
from functools import lru_cache
from math import cos, hypot, radians

from services import favourites, jobs, ranking, sports

log = logging.getLogger(__name__)

TRAIL = 'trail'          # Challenge.metric
PIECE_M = 100            # the trail is done piece by piece
NEAR_M = 50              # a GPS point this near the trail is on it
MAX_LENGTH_M = 5_000_000  # of a line: its samples are all kept in memory
SAMPLE_M = 10            # where on the trail a point is, to this
COVER_SHARE = 0.6        # a piece is done when one activity covers this much of it
SHORT_END = 0.2          # a trail's last bit shorter than this share of a piece is part of the piece before
STEP_SLACK = 1.5         # two points in a row cover the trail between their places when that is no more than this times their step ...
STEP_PLUS_M = 2 * SAMPLE_M   # ... plus this, for where each place was rounded to a sample
CONTINUE_M = 15          # a point is put on the part of the trail nearest the last point's place when that is within this of its nearest
LEG_GAP_M = 3 * SAMPLE_M     # ... places in reach further apart than this along the trail are two passes of it, not one
DIVERT_M = 3000          # a gap this long or shorter in one activity's coverage, between two stretches it followed, is covered ...
DIVERT_NEAR_M = 300      # ... when the way it went there kept within this of the trail, or half the gap's length when that's more ...
DIVERT_FAR_M = 600       # ... up to this, and every bit of the trail in the gap is as near the way it went and no further than its length,
DIVERT_CUT = 1.25        # ... and the gap is no longer than this times the way it went ...
DIVERT_CUT_M = 100       # ... plus this (where the line was drawn with a kink or a spike the walk didn't follow): not a short cut
DIVERT_THIN_M = 25       # (the way it went is checked a point at least this far from the last one checked)
TWIN_M = 12              # two passes of the trail this close are one path walked twice (a spur out and back): covering one covers both
SIMPLIFY_M = 5           # the line as kept and sent: within this of the route's own points
MAX_POINTS = 10_000      # a line with more is thinned further: 230 KB at most on a 'challenge' line
MAX_EXCLUDED = 5_000     # unticks on one rider's line
INLINE_MAX = 5           # settle() works this many queued activities in place; more go to the worker
_K = 6_371_000 * 3.141592653589793 / 180       # metres in a degree of latitude
JOB = 'trail_cover'
MATCHER = 3              # how covered() works: a trail worked out another way is worked out again (rework). 2: every pass, bridging;
                         # 3: diversions of up to DIVERT_M in place of bridging


def ensure_schema(db):
    """The trail tables, and the triggers that queue an activity whose track, sport, date or rider changed. Run again after
    database.heavy_last, which drops Activity's triggers when it rebuilds the table. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ChallengeTrail (
        challengeId INTEGER PRIMARY KEY REFERENCES Challenge(id) ON DELETE CASCADE,
        name        TEXT NOT NULL,
        distanceM   REAL NOT NULL,                -- worked out here from the line, not taken from a friend's line
        line        TEXT NOT NULL,                -- [[lat, lng, ele or null], ...] as sent: every instance cuts the same pieces from it
        routeId     INTEGER,                      -- the saved route it was made from, on the instance that started it
        finishers   TEXT,                         -- JSON: the riders here noted as having finished (note_news); NULL: not looked yet
        matcher     INTEGER                       -- MATCHER its coverage was worked out with; another (NULL: before 0.7.71) is worked out again
    )''')
    if 'matcher' not in {r[1] for r in db.execute('PRAGMA table_info(ChallengeTrail)')}:
        db.execute('ALTER TABLE ChallengeTrail ADD COLUMN matcher INTEGER')
    db.execute('''CREATE TABLE IF NOT EXISTS TrailCoverage (
        challengeId INTEGER NOT NULL,
        activityId  TEXT NOT NULL,
        pieceIndex  INTEGER NOT NULL,
        PRIMARY KEY (challengeId, activityId, pieceIndex)
    ) WITHOUT ROWID''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_trail_coverage_activity ON TrailCoverage(activityId)')
    db.execute('''CREATE TABLE IF NOT EXISTS TrailExclude (           -- an activity left out of a trail challenge
        challengeId INTEGER NOT NULL,
        activityId  TEXT NOT NULL,
        friendId    INTEGER,                      -- the friend whose line left it out; NULL: left out here, by its own rider
        PRIMARY KEY (challengeId, activityId)
    )''')
    db.execute('CREATE TABLE IF NOT EXISTS TrailPending (activityId TEXT PRIMARY KEY)')     # activities to work out again (settle)
    # Not INSERT OR IGNORE: a trigger's conflict clause gives way to the statement's that fired it (an upsert, an INSERT OR REPLACE)
    queue = 'INSERT INTO TrailPending (activityId) SELECT {0} WHERE NOT EXISTS (SELECT 1 FROM TrailPending WHERE activityId = {0})'
    for name, sql in (
        ('TrailPending_streams_insert', f'AFTER INSERT ON ActivityStream BEGIN {queue.format("NEW.activityId")}; END'),
        ('TrailPending_streams_update', f'AFTER UPDATE OF data ON ActivityStream BEGIN {queue.format("NEW.activityId")}; END'),
        ('TrailPending_streams_delete', 'AFTER DELETE ON ActivityStream BEGIN DELETE FROM TrailCoverage WHERE activityId = OLD.activityId; END'),
        ('TrailPending_insert', f'AFTER INSERT ON Activity BEGIN {queue.format("NEW.id")}; END'),     # INSERT OR REPLACE too
        ('TrailPending_update', 'AFTER UPDATE OF sportType, startDateLocal, riderId ON Activity WHEN NEW.sportType IS NOT OLD.sportType '
                                'OR NEW.startDateLocal IS NOT OLD.startDateLocal OR NEW.riderId IS NOT OLD.riderId '
                                f'BEGIN {queue.format("NEW.id")}; END'),
        ('TrailPending_id', 'AFTER UPDATE OF id ON Activity WHEN NEW.id IS NOT OLD.id BEGIN '
                            'UPDATE TrailCoverage SET activityId = NEW.id WHERE activityId = OLD.id; '
                            'UPDATE TrailExclude SET activityId = NEW.id WHERE activityId = OLD.id; END'),
        ('TrailPending_delete', 'AFTER DELETE ON Activity BEGIN DELETE FROM TrailCoverage WHERE activityId = OLD.id; '
                                'DELETE FROM TrailPending WHERE activityId = OLD.id; END'),
    ):
        want = f'CREATE TRIGGER {name} {sql}'
        cur = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", [name]).fetchone()
        if not cur or ' '.join((cur[0] or '').split()) != ' '.join(want.split()):     # written only when missing or changed
            db.execute(f'DROP TRIGGER IF EXISTS {name}')
            db.execute(want)


# ── The line ──

def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) < 1e6 else None


def make_line(track):
    """A route's track ([[lat, lng, ele], ...], planned_routes.clean) as a trail's line: thinned to SIMPLIFY_M (more, while it has more than
    MAX_POINTS), lat and lng to 5 places (about a metre), heights to a metre. None when it has no length."""
    from services import planned_routes
    pts = planned_routes.clean(track)
    if len(pts) < 2:
        return None
    tol = SIMPLIFY_M
    keep = planned_routes.simplify(pts, tol)
    while len(keep) > MAX_POINTS:
        tol *= 2
        keep = planned_routes.simplify(pts, tol)
    return clean_line([pts[i] for i in keep])


def clean_line(raw):
    """A line as a friend's line or a route gives it, checked: [[lat, lng, ele or None], ...] rounded as make_line rounds, 2 to MAX_POINTS
    points of real positions, with a length up to MAX_LENGTH_M. None for anything else: a line with one impossible point is refused whole, as segment shapes are."""
    from services.segments import valid_coord
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_POINTS:
        return None
    out = []
    for p in raw:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            return None
        c = valid_coord(p[0], p[1])
        if c is None:
            return None
        ele = _num(p[2]) if len(p) > 2 and p[2] is not None else None
        pt = [round(c[0], 5), round(c[1], 5), round(ele) if ele is not None else None]
        if out and out[-1][:2] == pt[:2]:
            continue
        out.append(pt)
    if len(out) < 2 or not 1 <= _length(out) <= MAX_LENGTH_M:
        return None
    return out


def _length(line):
    from services.segments import _haversine
    return sum(_haversine(a[0], a[1], b[0], b[1]) for a, b in zip(line, line[1:]))


class Geometry:
    """A line's pieces and the lookups coverage needs, made once per line (geometry()).

    cum: metres along the line at each of its points; length; n: pieces; samples: (s, x, y) every SAMPLE_M along it and its end, on a flat
    projection about the line's middle longitude (x = metres east of it at the point's own latitude, y = metres north of the equator), and
    grid: those samples by NEAR_M square, with near: every square within one of a sample, so a point outside it is at once off the trail.
    box (minLat, maxLat, minLng, maxLng) and cells (services/tracks cells near it), for which activities can reach it."""

    def __init__(self, line):
        from services import tracks
        from services.segments import _haversine
        self.line = line
        self.cum = [0.0]
        for a, b in zip(line, line[1:]):
            self.cum.append(self.cum[-1] + _haversine(a[0], a[1], b[0], b[1]))
        self.length = self.cum[-1]
        whole, rest = divmod(self.length, PIECE_M)          # a short end (under SHORT_END of a piece) goes on the last piece: a 0.4 m piece
        self.n = max(1, int(whole) + (1 if rest >= SHORT_END * PIECE_M else 0))     # at the finish would want a point within it
        lngs = [p[1] for p in line]
        self.lng0 = (min(lngs) + max(lngs)) / 2
        self.samples = []
        steps = int(self.length // SAMPLE_M)
        at = [k * SAMPLE_M for k in range(steps + 1)] + ([self.length] if self.length > steps * SAMPLE_M else [])
        for s in at:
            lat, lng = self.point_at(s)
            self.samples.append((s, *self.xy(lat, lng)))
        self.grid, self.near = {}, set()
        for smp in self.samples:
            key = (int(smp[1] // NEAR_M), int(smp[2] // NEAR_M))
            self.grid.setdefault(key, []).append(smp)
        for gx, gy in self.grid:
            self.near.update((gx + i, gy + j) for i in (-1, 0, 1) for j in (-1, 0, 1))
        self.wide = {}                                      # the samples by DIVERT_FAR_M square, for within()
        for smp in self.samples:
            self.wide.setdefault((int(smp[1] // DIVERT_FAR_M), int(smp[2] // DIVERT_FAR_M)), []).append(smp)
        self.twins = self._twins()
        self.box = tracks.box_of([p[:2] for p in line], NEAR_M)
        spaced = [self.point_at(s) for s in range(0, int(self.length) + 1, PIECE_M)] + [tuple(line[-1][:2])]
        self.cells = tracks.cells_near(spaced)

    def _twins(self):
        """{piece: [(s, [s2, ...]), ...]}: where the trail goes the same way twice (out along a spur and back the same way), each sample s of
        one pass with the places s2 on the other pass within TWIN_M of it. An activity covering s2 covers s too (covered): going out and back
        is all the spur is. Pieces on no other pass aren't in it."""
        out = {}
        t2 = TWIN_M * TWIN_M
        for s, x, y in self.samples:
            gx, gy = int(x // NEAR_M), int(y // NEAR_M)
            hits = [s2 for a in (-1, 0, 1) for b in (-1, 0, 1) for s2, x2, y2 in self.grid.get((gx + a, gy + b), ())
                    if abs(s2 - s) > 2 * NEAR_M and (x2 - x) ** 2 + (y2 - y) ** 2 <= t2]
            if hits:
                out.setdefault(self.piece_of(s), []).append((s, hits))
        return out

    def within(self, x, y, m):
        """Is the point x, y within m metres (DIVERT_FAR_M at most) of the trail?"""
        if (int(x // NEAR_M), int(y // NEAR_M)) in self.grid and m >= 2 * NEAR_M:
            return True                                     # a sample in its own NEAR_M square: within 71 m
        gx, gy, m2 = int(x // DIVERT_FAR_M), int(y // DIVERT_FAR_M), m * m
        return any((sx - x) ** 2 + (sy - y) ** 2 <= m2 for i in (-1, 0, 1) for j in (-1, 0, 1)
                   for _, sx, sy in self.wide.get((gx + i, gy + j), ()))

    def piece_of(self, s):
        return min(self.n - 1, int(s // PIECE_M))

    def xy(self, lat, lng):
        return (lng - self.lng0) * _K * cos(radians(lat)), lat * _K

    def point_at(self, s):
        """(lat, lng) at s metres along the line."""
        j = max(0, min(len(self.cum) - 2, bisect_right(self.cum, s) - 1))
        seg = self.cum[j + 1] - self.cum[j]
        f = 0.0 if not seg else max(0.0, min(1.0, (s - self.cum[j]) / seg))
        a, b = self.line[j], self.line[j + 1]
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f

    def bounds(self, k):
        """(from, to): metres along the line of piece k. The last runs to the end."""
        return k * PIECE_M, (self.length if k >= self.n - 1 else (k + 1) * PIECE_M)

    def piece_m(self, k):
        lo, hi = self.bounds(k)
        return max(0.0, hi - lo) if 0 <= k < self.n else 0.0


@lru_cache(maxsize=16)
def _geometry(text):
    return Geometry(json.loads(text))


def geometry(line_text):
    """The Geometry of a ChallengeTrail.line (its JSON text, which is the cache's key)."""
    return _geometry(line_text)


def _places(geom, x, y):
    """Where on the trail a point at x, y is: the place on each pass of it in reach (NEAR_M) that is nearly as near (CONTINUE_M) as the
    nearest, as a list of metres along it; [] off the trail. More than one is the trail passing here twice (out and back, a path doubling
    back, a loop's start and finish on the same road): the point is on each, and which one the activity is following is for the steps either
    side of it to say (covered). Places in reach run along the trail in passes; within a pass, the nearest (round a hairpin the passes are
    one, and the place moves on with the point)."""
    gx, gy = int(x // NEAR_M), int(y // NEAR_M)
    if (gx, gy) not in geom.near:
        return []
    near2 = NEAR_M * NEAR_M
    cands = []
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for s, sx, sy in geom.grid.get((gx + i, gy + j), ()):
                d2 = (sx - x) ** 2 + (sy - y) ** 2
                if d2 <= near2:
                    cands.append((s, d2))
    if len(cands) < 2:
        return [c[0] for c in cands]
    cands.sort()
    passes = [[cands[0]]]
    for c in cands[1:]:
        if c[0] - passes[-1][-1][0] > LEG_GAP_M:
            passes.append([c])
        else:
            passes[-1].append(c)
    nearest = [min(p, key=lambda c: c[1]) for p in passes]
    lim = (min(c[1] for c in nearest) ** 0.5 + CONTINUE_M) ** 2
    return [c[0] for c in nearest if c[1] <= lim]


def _steps(was, now, step):
    """The stretches of trail between two points' places (_places) that a move of `step` metres covers: from each place now, back to the
    nearest place before, when that's about as far along the trail as the move (STEP_SLACK, STEP_PLUS_M). [(place before, place now)]"""
    out = []
    for s in now:
        s0 = min(was, key=lambda w: abs(w - s))
        if abs(s - s0) <= STEP_SLACK * step + STEP_PLUS_M:
            out.append((s0, s))
    return out


def _merge(spans):
    """Stretches [(from_m, to_m), ...] joined where they meet or overlap: [[from_m, to_m], ...] in order."""
    out = []
    for a, b in sorted(map(tuple, spans)):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _diverted(geom, pts, cum, a, b, at_a, at_b):
    """Does the way a track went between the end of one stretch it covered (a, metres along the trail) and the start of the next (b) cover
    the gap between (see the module's docstring)? pts: its points (x, y, or None for one that couldn't be read), cum: metres travelled at
    each, at_a / at_b: the indexes of its points at a and at b. Of those, the two nearest in the track are taken: the way between them."""
    at_b = sorted(set(at_b))
    i, j = min(((i, at_b[k]) for i in set(at_a) for k in (bisect_left(at_b, i) - 1, bisect_left(at_b, i)) if 0 <= k < len(at_b)),
               key=lambda t: abs(t[0] - t[1]))
    lo, hi = min(i, j), max(i, j)
    if b - a > DIVERT_CUT * (cum[hi] - cum[lo]) + DIVERT_CUT_M:
        return False
    far = max(DIVERT_NEAR_M, min(DIVERT_FAR_M, (b - a) / 2))
    reach = min(far, max(DIVERT_NEAR_M, cum[hi] - cum[lo]))     # the trail's furthest from the way it went: not a short cut
    way, last = [], None
    for p in pts[lo:hi + 1]:
        if p is not None and (last is None or hypot(p[0] - last[0], p[1] - last[1]) >= DIVERT_THIN_M):
            if not geom.within(p[0], p[1], far):
                return False
            way.append(p)
            last = p
    grid = {}
    for x, y in way:
        grid.setdefault((int(x // far), int(y // far)), []).append((x, y))
    r2 = reach * reach
    for s, x, y in geom.samples[bisect_left(geom.samples, (a,)):]:
        if s > b:
            break
        gx, gy = int(x // far), int(y // far)
        if not any((px - x) ** 2 + (py - y) ** 2 <= r2 for i in (-1, 0, 1) for j in (-1, 0, 1) for px, py in grid.get((gx + i, gy + j), ())):
            return False
    return True


def covered(geom, latlng):
    """The pieces of the trail one track covers (see the module's docstring): a set of piece indexes."""
    lng0 = geom.lng0
    pts = []
    for p in latlng:
        try:
            lat, lng = float(p[0]), float(p[1])
            pts.append(((lng - lng0) * _K * cos(radians(lat)), lat * _K))
        except (TypeError, ValueError, IndexError):
            pts.append(None)
    cum, went, last = [], 0.0, None     # metres travelled at each point
    for p in pts:
        if p is not None:
            if last is not None:
                went += hypot(p[0] - last[0], p[1] - last[1])
            last = p
        cum.append(went)
    spans, ends = [], {}                # ends: the indexes of the points at each place a stretch starts or ends
    prev = None                         # (places, x, y, index) of the last point, when it was on the trail
    for i, p in enumerate(pts):
        here = _places(geom, p[0], p[1]) if p is not None else []
        if not here:
            prev = None
            continue
        if prev is not None:
            for s0, s in _steps(prev[0], here, hypot(p[0] - prev[1], p[1] - prev[2])):
                spans.append((min(s, s0), max(s, s0)))
                ends.setdefault(s0, []).append(prev[3])
                ends.setdefault(s, []).append(i)
        prev = (here, p[0], p[1], i)
    if not spans:
        return set()
    merged = _merge(spans)
    gaps = [(a, b) for (_, a), (b, _) in zip(merged, merged[1:]) if b - a <= DIVERT_M]
    fill = [(a, b) for a, b in gaps if _diverted(geom, pts, cum, a, b, ends[a], ends[b])]
    if fill:
        merged = _merge(merged + fill)
    got = {}
    for a, b in merged:
        for k in range(min(geom.n - 1, int(a // PIECE_M)), min(geom.n - 1, int(b // PIECE_M)) + 1):
            lo, hi = geom.bounds(k)
            lo, hi = max(a, lo), min(b, hi)
            if hi > lo:
                got[k] = got.get(k, 0.0) + hi - lo
    done = {k for k, m in got.items() if m >= COVER_SHARE * geom.piece_m(k) and geom.piece_m(k) > 0}
    # Where the trail goes the same way twice: a piece of one pass whose samples, or the places on the other pass beside them, are covered
    starts = [a for a, _ in merged]

    def on(s):
        i = bisect_right(starts, s) - 1
        return i >= 0 and merged[i][1] >= s
    for k, twins in geom.twins.items():
        if k in done:
            continue
        per = max(1, round(geom.piece_m(k) / SAMPLE_M))
        if sum(1 for s, others in twins if on(s) or any(on(s2) for s2 in others)) >= COVER_SHARE * per:
            done.add(k)
    return done


# ── Which activities count ──

def keys_of(c):
    """A challenge's sports: favourites keys, or None for every sport."""
    return favourites.parse_set(c['sports']) if 'sports' in c.keys() else None


def group_for(keys):
    """Challenge.sport for a trail of these sports, what an older Headwind would read: their one group, else 'all'."""
    groups = {favourites.group_of(k) for k in keys or ()}
    return groups.pop() if len(groups) == 1 and keys and next(iter(groups)) in ('ride', 'foot', 'swim') else 'all'


def counts(c, keys, sport, day):
    """Does an activity of this sport on this day (YYYY-MM-DD) count for the challenge c? Any sport with GPS of the ones picked, not a virtual
    one (a Zwift ride in London is on a map of London, not in it), between its first and last days where it has them."""
    if sports.is_virtual(sport) or not favourites.covers(keys, sport):
        return False
    day = str(day or '')[:10]
    return (not c['startDate'] or day >= c['startDate']) and (not c['endDate'] or day <= c['endDate'])


def _trail_rows(db):
    return db.execute("SELECT c.*, t.line FROM Challenge c JOIN ChallengeTrail t ON t.challengeId = c.id WHERE c.metric=? AND c.dismissed=0",
                      [TRAIL]).fetchall()


def _riders(db, c):
    from services import challenges
    return {p[0] for p in challenges.people(db, c) if p[0]}


def cover_activity(db, act_id, rows=None):
    """Work one activity out again for every trail challenge it can count for (rows: those challenges with their line, _trail_rows). Its old
    coverage goes first. Does not commit."""
    from services import streams as _streams, tracks
    db.execute('DELETE FROM TrailCoverage WHERE activityId=?', [act_id])
    act = db.execute('SELECT id, riderId, sportType, startDateLocal FROM Activity WHERE id=?', [act_id]).fetchone()
    if act is None:
        return
    rows = _trail_rows(db) if rows is None else rows
    todo = [c for c in rows if counts(c, keys_of(c), act['sportType'], act['startDateLocal']) and act['riderId'] in _riders(db, c)]
    if not todo:
        return
    latlng = tracks.latlng_of(_streams.load_json(db, act_id))
    if len(latlng) < 2:
        return
    try:
        box = tracks.box_of(latlng)
    except (TypeError, ValueError, IndexError):
        box = None
    for c in todo:
        geom = geometry(c['line'])
        if box and geom.box and not tracks.overlaps(box, geom.box):
            continue
        _write(db, c['id'], act_id, covered(geom, latlng))


def _write(db, cid, act_id, pieces):
    db.execute('DELETE FROM TrailCoverage WHERE challengeId=? AND activityId=?', [cid, act_id])
    db.executemany('INSERT INTO TrailCoverage (challengeId, activityId, pieceIndex) VALUES (?,?,?)', [(cid, act_id, k) for k in sorted(pieces)])


def settle(db, send=True):
    """Work out the queued activities (TrailPending): INLINE_MAX or fewer in place, more in the worker. With no trail challenge here the queue
    is simply emptied. Then what's news is noted and sent (note_news). Never raises; does not commit."""
    try:
        pend = [r[0] for r in db.execute('SELECT activityId FROM TrailPending LIMIT ?', [INLINE_MAX + 1])]
        if not pend:
            return
        rows = _trail_rows(db)
        if not rows:
            db.execute('DELETE FROM TrailPending')
            return
        if len(pend) > INLINE_MAX:
            if not _queued(db, {'pending': True}):
                jobs.enqueue(db, JOB, {'pending': True}, once=False)
            return
        for aid in pend:
            cover_activity(db, aid, rows)
            db.execute('DELETE FROM TrailPending WHERE activityId=?', [aid])
        note_news(db, send=send)
    except Exception:
        log.warning('Working out trail coverage failed', exc_info=True)


def drain(db, on_batch=None):
    """Every queued activity, worked out a batch at a time (the worker). Commits."""
    rows = _trail_rows(db)
    if not rows:
        db.execute('DELETE FROM TrailPending')
        db.commit()
        return 0
    done = 0
    total = db.execute('SELECT COUNT(*) FROM TrailPending').fetchone()[0]
    while True:
        pend = [r[0] for r in db.execute('SELECT activityId FROM TrailPending LIMIT 50')]
        if not pend:
            break
        for aid in pend:
            cover_activity(db, aid, rows)
            db.execute('DELETE FROM TrailPending WHERE activityId=?', [aid])
        done += len(pend)
        if on_batch:
            on_batch(done, max(total, done))
        db.commit()
    note_news(db)
    db.commit()
    return done


def _queued(db, args):
    want = json.dumps(args, sort_keys=True)
    return any(json.dumps(json.loads(r[0]), sort_keys=True) == want
               for r in db.execute("SELECT args FROM Job WHERE kind=? AND state='queued'", [JOB]))


def queue(db, cid, riders=None):
    """Work out a trail challenge's coverage from the activities already here, in the worker (backfill): every rider in it, or only these
    rider ids (a friend new to it). Commits unless inside a transaction, as jobs.enqueue does."""
    args = {'challenge': cid, **({'riders': sorted(riders)} if riders else {})}
    if _queued(db, args) or _queued(db, {'challenge': cid}):
        return None
    return jobs.enqueue(db, JOB, args, once=False)


def rework(db):
    """At start: every trail challenge whose coverage was worked out by an older covered() (ChallengeTrail.matcher) is worked out again in the
    worker, as when it was started. Returns how many were queued. Never raises."""
    try:
        stale = [r[0] for r in db.execute('SELECT challengeId FROM ChallengeTrail WHERE matcher IS NOT ?', [MATCHER])]
        return sum(1 for cid in stale if queue(db, cid) is not None)
    except Exception:
        log.warning('Queueing the trail challenges to work out again failed', exc_info=True)
        return 0


def busy(db, cid):
    """Is a challenge's coverage being worked out, or about to be?"""
    for r in db.execute("SELECT args FROM Job WHERE kind=? AND state IN ('queued', 'running')", [JOB]):
        args = json.loads(r[0] or '{}')
        if args.get('challenge') == cid or args.get('pending'):
            return True
    return False


def backfill(db, cid, riders=None, on_batch=None):
    """A trail challenge's coverage from every activity here of the riders in it (or of `riders`, ids): only those that count, with a
    track whose box and cells reach the trail, are read, 50 at a time; each one's coverage is replaced as its batch is written, and any they
    had that no longer counts goes at the end. Returns how many were read. Commits."""
    from services import streams as _streams, tracks
    c = db.execute('SELECT c.*, t.line FROM Challenge c JOIN ChallengeTrail t ON t.challengeId = c.id WHERE c.id=?', [cid]).fetchone()
    if c is None:
        return 0
    geom = geometry(c['line'])
    keys = keys_of(c)
    who = _riders(db, c)
    if riders:
        who &= set(riders)
    if not who:
        return 0
    db.commit()
    tracks.fill(db)
    marks = ','.join('?' * len(who))
    had = {r[0] for r in db.execute(f'''SELECT DISTINCT tc.activityId FROM TrailCoverage tc JOIN Activity a ON a.id = tc.activityId
                                        WHERE tc.challengeId=? AND a.riderId IN ({marks})''', [cid, *who])}
    todo = []
    for r in db.execute(f'''SELECT t.activityId, t.minLat, t.maxLat, t.minLng, t.maxLng, t.cells, a.sportType, a.startDateLocal
                            FROM ActivityTrack t JOIN Activity a ON a.id = t.activityId
                            WHERE t.minLat IS NOT NULL AND a.riderId IN ({marks})''', list(who)):
        if not counts(c, keys, r['sportType'], r['startDateLocal']):
            continue
        if geom.box and not tracks.overlaps((r['minLat'], r['maxLat'], r['minLng'], r['maxLng']), geom.box):
            continue
        if r['cells'] and geom.cells is not None and geom.cells.isdisjoint(r['cells'].split()):
            continue
        todo.append(r['activityId'])
    if on_batch:
        on_batch(0, len(todo))
    for i in range(0, len(todo), 50):
        ids = todo[i:i + 50]
        found = [(aid, covered(geom, tracks.latlng_of(s))) for aid, s in
                 db.execute(f"SELECT id, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()]
        for aid, pieces in found:
            _write(db, cid, aid, pieces)
        if on_batch:
            on_batch(i + len(ids), len(todo))
        db.commit()
    for aid in had - set(todo):
        db.execute('DELETE FROM TrailCoverage WHERE challengeId=? AND activityId=?', [cid, aid])
    if not riders:
        db.execute('UPDATE ChallengeTrail SET matcher=? WHERE challengeId=?', [MATCHER, cid])
    note_news(db, challenge_id=cid, passes=False)         # a friend put ahead by activities they had already hasn't passed us
    db.commit()
    return len(todo)


@jobs.handler(JOB)
def _job(job):
    """backfill for a challenge (args: challenge, riders), or drain the queue (args: pending), with its progress on Settings → Status and logs."""
    from database import get_db
    from services import tasks
    db = get_db()
    args = job['args']
    if args.get('pending'):
        with tasks.run(db, JOB, 'Trail challenges: new and changed activities') as t:
            n = drain(db, on_batch=lambda done, total: tasks.progress(db, t.id, done, total))
            t.result = f"{n:,} activit{'y' if n == 1 else 'ies'} calculated"
        return
    row = db.execute('SELECT name FROM Challenge WHERE id=?', [args.get('challenge')]).fetchone()
    if row is None:
        return                                          # deleted before its turn came
    with tasks.run(db, JOB, f'Trail challenge "{row["name"]}": the activities already here') as t:
        n = backfill(db, args['challenge'], args.get('riders'), on_batch=lambda done, total: tasks.progress(db, t.id, done, total))
        t.result = f"{n:,} activit{'y' if n == 1 else 'ies'} near the trail read"


# ── Unticks ──

def excluded_ids(db, cid):
    return {r[0] for r in db.execute('SELECT activityId FROM TrailExclude WHERE challengeId=?', [cid])}


def set_excluded(db, cid, act_id, out):
    """Leave one of the rider's own activities out of a trail challenge (out True), or put it back. Only an activity of the challenge's own
    rider. Who that puts ahead is noted, not sent: nobody passed anybody. Returns an error text or None. Commits."""
    c = db.execute('SELECT riderId, metric FROM Challenge WHERE id=?', [cid]).fetchone()
    act = db.execute('SELECT riderId FROM Activity WHERE id=?', [act_id]).fetchone()
    if c is None or c['metric'] != TRAIL or act is None:
        return 'That activity or challenge does not exist now.'
    if act['riderId'] != c['riderId']:
        return 'You can only exclude your own activities.'
    if out:
        db.execute('INSERT OR REPLACE INTO TrailExclude (challengeId, activityId, friendId) VALUES (?,?,NULL)', [cid, act_id])
    else:
        db.execute('DELETE FROM TrailExclude WHERE challengeId=? AND activityId=? AND friendId IS NULL', [cid, act_id])
    note_news(db, challenge_id=cid, passes=False)
    db.commit()
    return None


def line_excluded(db, cid):
    """The ids of the activities the rider here left out, for their 'challenge' line."""
    return [r[0] for r in db.execute('SELECT activityId FROM TrailExclude WHERE challengeId=? AND friendId IS NULL ORDER BY activityId LIMIT ?',
                                     [cid, MAX_EXCLUDED])]


def store_excluded(db, cid, friend_id, sent):
    """A friend's unticks, from their line: their activity ids as this instance stores them (f<friend>_<id>, routes/friends._store_ride), in
    place of the last ones. One left out or counted again is queued, so the sync's settle() looks at who's ahead even when no activity came with
    it. Does not commit."""
    was = {r[0] for r in db.execute('SELECT activityId FROM TrailExclude WHERE challengeId=? AND friendId=?', [cid, friend_id])}
    db.execute('DELETE FROM TrailExclude WHERE challengeId=? AND friendId=?', [cid, friend_id])
    ids = {f'f{friend_id}_{i}' for i in (sent[:MAX_EXCLUDED] if isinstance(sent, list) else ())
           if isinstance(i, (str, int)) and not isinstance(i, bool) and len(str(i)) <= 64}
    db.executemany('INSERT OR IGNORE INTO TrailExclude (challengeId, activityId, friendId) VALUES (?,?,?)', [(cid, i, friend_id) for i in sorted(ids)])
    db.executemany('INSERT OR IGNORE INTO TrailPending (activityId) SELECT id FROM Activity WHERE id=?', [(i,) for i in sorted(was ^ ids)])


# ── Setting one up ──

def set_trail(db, cid, name, line, route_id=None):
    """The challenge's trail, its line as clean_line or make_line made it. Its coverage is worked out from here on with this covered(). Does
    not commit."""
    db.execute('INSERT OR REPLACE INTO ChallengeTrail (challengeId, name, distanceM, line, routeId, matcher) VALUES (?,?,?,?,?,?)',
               [cid, name[:80], round(_length(line), 1), json.dumps(line, separators=(',', ':')), route_id, MATCHER])


def from_route(db, rider_id, route_id):
    """(name, line, route id) for a trail from one of the rider's saved routes with a track, or an error text: one that goes into the rider's
    privacy zones can't go to friends."""
    from services import privacy_zones
    r = db.execute('SELECT id, name, track FROM PlannedRoute WHERE id=? AND (riderId IS ? OR riderId IS NULL) AND track IS NOT NULL',
                   [route_id, rider_id]).fetchone() if route_id else None
    if r is None:
        return 'Select a saved route that follows a line (from a GPX file, an activity or a Strava export).'
    try:
        line = make_line(json.loads(r['track']))
    except ValueError:
        line = None
    if not line:
        return f'“{r["name"]}” has no line to follow.'
    if _length(line) < PIECE_M:
        return 'That route is too short for a trail.'
    zones = privacy_zones.hider(db, rider_id)
    if zones.touches(line):
        return f'“{r["name"]}” goes into one of your privacy zones, thus Headwind cannot send it to friends.'
    return r['name'] or 'Trail', line, r['id']


def in_a_zone(db, rider_id, cid):
    """Whether a trail started here goes into one of the rider's privacy zones now: one made, or made larger, after the trail was."""
    from services import privacy_zones
    zones = privacy_zones.hider(db, rider_id)
    t = db.execute('SELECT line FROM ChallengeTrail WHERE challengeId=?', [cid]).fetchone() if zones else None
    return bool(t) and zones.touches(json.loads(t['line']))


def routes(db, rider_id):
    """The saved routes a trail can be made from: the rider's (and the ones of nobody) that follow a line, longest first.
    [{id, name, distance, sportType, line (thinned, for the picker's map)}]"""
    from services.segment_race import _thin
    out = []
    for r in db.execute('''SELECT id, name, distance, sportType, track FROM PlannedRoute WHERE (riderId IS ? OR riderId IS NULL) AND track IS NOT NULL
                           ORDER BY distance DESC, id''', [rider_id]):
        try:
            pts = [p[:2] for p in json.loads(r['track']) if isinstance(p, list) and len(p) >= 2]
        except ValueError:
            continue
        if len(pts) < 2:
            continue
        out.append({'id': r['id'], 'name': r['name'] or 'Route', 'distance': r['distance'], 'sportType': r['sportType'], 'line': _thin(pts, 300)})
    return out


# ── Standings ──

def _fmt_km(m):
    from services import units
    return units.fmt_dist(m, places=1)


def progress(db, c, people_in, today=None):
    """Each rider's progress along a trail challenge's trail. c: its Challenge row; people_in: [(riderId, name, avatar, me)].
    {name, distanceM, pieces, line ([[lat, lng], ...]), cum (metres along at each point), ele (the height at each in metres, None
    where it isn't known; None for a line with none at all), riders: [{rider_id, name, avatar, me, covered_m, pct,
    left_m, finished (date or None), runs ([[from_m, to_m], ...] done), gaps ([{from_m, to_m, m}]), activities [{id, name, date, sport,
    distance, added_m, trail_m}] oldest first (the ones that added to it), covers [{id, name, date, sport (its label), distance, runs}]
    oldest first (every one that counts, with the stretches it followed, for the map's click), place}], all_finished, excluded (the rider
    here's unticked activities)}. A rider with no riderId yet isn't on it. Only the activities that count now count (the sports and dates may have changed since their coverage was worked out)."""
    t = db.execute('SELECT * FROM ChallengeTrail WHERE challengeId=?', [c['id']]).fetchone()
    if t is None:
        return None
    geom = geometry(t['line'])
    keys = keys_of(c)
    riders = {p[0]: p for p in people_in if p[0]}
    out_ids = excluded_ids(db, c['id'])
    per = {rid: {'done': set(), 'acts': [], 'covers': [], 'finished': None} for rid in riders}
    rows = db.execute('''SELECT tc.activityId, tc.pieceIndex, a.riderId, a.name, a.sportType, a.distance, a.startDateLocal
                         FROM TrailCoverage tc JOIN Activity a ON a.id = tc.activityId
                         WHERE tc.challengeId=? ORDER BY a.startDateLocal, a.id, tc.pieceIndex''', [c['id']]).fetchall()
    acts = {}
    for r in rows:
        if r['riderId'] not in riders or r['pieceIndex'] >= geom.n:
            continue
        a = acts.get(r['activityId'])
        if a is None:
            a = acts[r['activityId']] = {'id': r['activityId'], 'rider': r['riderId'], 'name': r['name'], 'sport': r['sportType'],
                                         'distance': r['distance'], 'date': str(r['startDateLocal'] or '')[:10], 'pieces': [],
                                         'excluded': r['activityId'] in out_ids,
                                         'counts': counts(c, keys, r['sportType'], r['startDateLocal'])}
        a['pieces'].append(r['pieceIndex'])
    mine_out = []
    for a in acts.values():
        if not a['counts']:
            continue
        p = per[a['rider']]
        if a['excluded']:
            if riders[a['rider']][3]:
                mine_out.append({k: a[k] for k in ('id', 'name', 'date', 'sport', 'distance')})
            continue
        p['covers'].append({'id': a['id'], 'name': a['name'], 'date': a['date'], 'sport': sports.label(a['sport']),
                            'distance': round(a['distance']) if a['distance'] is not None else None, 'runs': _runs_of(geom, a['pieces'])})
        new = [k for k in a['pieces'] if k not in p['done']]
        p['done'].update(new)
        if new:
            p['acts'].append({**{k: a[k] for k in ('id', 'name', 'date', 'sport', 'distance')}, 'added_m': sum(geom.piece_m(k) for k in new),
                              'trail_m': sum(geom.piece_m(k) for k in a['pieces'])})
            if p['finished'] is None and len(p['done']) >= geom.n:
                p['finished'] = a['date']
    table = []
    for rid, (_, name, avatar, me) in riders.items():
        p = per[rid]
        done = p['done']
        got = sum(geom.piece_m(k) for k in done)
        runs, gaps = _stretches(geom, done)
        table.append({'rider_id': rid, 'name': name, 'avatar': avatar, 'me': me, 'covered_m': got, 'left_m': max(0.0, geom.length - got),
                      'pct': min(100, int(100 * got / geom.length)) if geom.length else 0, 'finished': p['finished'],
                      'runs': runs, 'gaps': [{'from_m': a, 'to_m': b, 'm': b - a} for a, b in gaps], 'activities': p['acts'], 'covers': p['covers'],
                      'note': _note(c['name'], p['acts']) if p['finished'] else None})
    table.sort(key=lambda o: (o['name'] or '').casefold())       # the order of those who share a place, by the day they finished or the metre
    ranking.give_places(table, lambda o: (o['finished'] is None, o['finished'] or '', -round(o['covered_m'])))
    return {'name': t['name'], 'distanceM': geom.length, 'pieces': geom.n, 'riders': table,
            'line': [[p[0], p[1]] for p in geom.line], 'cum': [round(m) for m in geom.cum], 'ele': _heights(geom.line),
            'all_finished': bool(table) and all(o['finished'] for o in table), 'excluded': mine_out}


def _heights(line):
    """The height at each of a line's points, None where it isn't known; None when it's known at none of them."""
    ele = [p[2] if len(p) > 2 else None for p in line]
    return ele if any(e is not None for e in ele) else None


def _stretches(geom, done):
    """(runs, gaps): the stretches of the trail in the pieces `done` and the ones not, each [from_m, to_m] in order along it."""
    runs, gaps, k = [], [], 0
    while k < geom.n:
        j = k
        while j + 1 < geom.n and ((j + 1) in done) == (k in done):
            j += 1
        lo, hi = geom.bounds(k)[0], geom.bounds(j)[1]
        (runs if k in done else gaps).append([round(lo), round(hi)])
        k = j + 1
    return runs, gaps


def _runs_of(geom, pieces):
    """The stretches of the trail in some pieces, each [from_m, to_m]: _stretches' runs, from the pieces alone (one activity's few)."""
    runs = []
    for k in sorted(set(pieces)):
        lo, hi = geom.bounds(k)
        if runs and k == last + 1:
            runs[-1][1] = round(hi)
        else:
            runs.append([round(lo), round(hi)])
        last = k
    return runs


def _note(name, acts):
    """'Coast to Coast finished: 14 walks, 11 March to 19 November.' The activities that added to it, in the sport's own word when they're all
    one sport."""
    from services.dates import day_month, day_month_year
    kinds = {sports.canonical(a['sport'] or 'Ride') for a in acts}
    n = len(acts)
    word = favourites.noun(f'sport:{kinds.pop()}') if len(kinds) == 1 else 'activities'
    if n == 1:
        word = {'activities': 'activity'}.get(word, word[:-1] if word.endswith('s') else word)
    first, last = date.fromisoformat(acts[0]['date']), date.fromisoformat(acts[-1]['date'])
    when = day_month_year(first) if first == last else \
        f'{(day_month if first.year == last.year else day_month_year)(first)} to {day_month_year(last)}'
    return f'{name} finished: {n} {word}, {when}.'


def standings(race):
    """progress() as a card's standings, best first: [{name, avatar, value (metres covered), fmt, pct, me, place, done (finished), finished}]."""
    return [{'name': o['name'], 'avatar': o['avatar'], 'value': o['covered_m'], 'me': o['me'], 'place': o['place'], 'done': bool(o['finished']),
             'finished': o['finished'], 'pct': o['pct'], 'fmt': f"{_fmt_km(o['covered_m'])} · {o['pct']}%"} for o in race['riders']]


def for_activity(db, act_id):
    """The trail challenges an activity counts for, for its page: [{id, name, trail_m (metres of the trail it covers), excluded, can_toggle
    (it's the challenge's own rider's), by (who left it out, a friend's name)}]. One that covers nothing isn't listed."""
    from services import challenges
    act = db.execute('SELECT id, riderId, sportType, startDateLocal FROM Activity WHERE id=?', [act_id]).fetchone()
    if act is None:
        return []
    out = []
    for c in db.execute('''SELECT c.*, t.line, (SELECT COUNT(*) FROM TrailCoverage tc WHERE tc.challengeId = c.id AND tc.activityId=?) AS n,
                                  x.friendId AS exFriend, x.activityId AS exId
                           FROM Challenge c JOIN ChallengeTrail t ON t.challengeId = c.id
                           LEFT JOIN TrailExclude x ON x.challengeId = c.id AND x.activityId=?
                           WHERE c.metric=? AND c.dismissed=0 ORDER BY c.name''', [act_id, act_id, TRAIL]).fetchall():
        if not c['n'] or not counts(c, keys_of(c), act['sportType'], act['startDateLocal']):
            continue
        if act['riderId'] not in {p[0] for p in challenges.people(db, c) if p[0]}:
            continue
        geom = geometry(c['line'])
        pieces = [r[0] for r in db.execute('SELECT pieceIndex FROM TrailCoverage WHERE challengeId=? AND activityId=?', [c['id'], act_id])]
        by = None
        if c['exId'] and c['exFriend']:
            f = db.execute('SELECT COALESCE(r.name, f.name) FROM Friend f LEFT JOIN Rider r ON r.id = f.riderId WHERE f.id=?', [c['exFriend']]).fetchone()
            by = f[0] if f else 'A friend'
        out.append({'id': c['id'], 'name': c['name'], 'trail_m': sum(geom.piece_m(k) for k in pieces if k < geom.n),
                    'excluded': bool(c['exId']), 'by': by, 'can_toggle': act['riderId'] == c['riderId'] and not c['exFriend']})
    return out


def track_of(db, cid, act_id):
    """The whole track of an activity that covers some of a trail challenge's trail, for its map (hovering over it in a done stretch's list):
    its line as the heatmap draws it (ActivityTrack.line, JSON text of [[lat, lng], ...]), made now if it isn't yet. None for an activity
    that covers none of it: the map shows only those, ours and the friends' in it, from their synced streams."""
    from services import streams as _streams, tracks, whose
    if not db.execute(f'''SELECT 1 FROM TrailCoverage tc JOIN Activity a ON a.id = tc.activityId
                          WHERE tc.challengeId=? AND tc.activityId=? AND {whose.shown('a.riderId')} LIMIT 1''', [cid, act_id]).fetchone():
        return None
    row = db.execute('SELECT line FROM ActivityTrack WHERE activityId=?', [act_id]).fetchone()
    if row is None:
        tracks.store(db, act_id, _streams.load_json(db, act_id))
        db.commit()
        row = db.execute('SELECT line FROM ActivityTrack WHERE activityId=?', [act_id]).fetchone()
    return row['line'] if row and row['line'] else None


# ── News: finishing, and a friend passing ──

AHEAD = 'trail_ahead'      # the GoalNews kind of the notes of who we're ahead of (services/goal_news.py)


def note_news(db, send=True, challenge_id=None, passes=True):
    """For each trail challenge the rider here is in (or only this one), once its coverage is up to date: anyone who has finished since last
    looked (_finished), and any friend who has passed us (_passed), each sent once, and the notes of both brought up to date. send False only
    notes; passes False notes who's ahead without a word, sending only finishes. A friend who passes us by finishing is told of as finishing.
    Returns the titles of what there was to say. Never raises; does not commit."""
    said = []
    try:
        from services import challenges, tz, whose
        today = tz.today()
        rows = db.execute(f"""SELECT c.*, t.finishers, {whose.shown('c.riderId')} AS isShown
                              FROM Challenge c JOIN ChallengeTrail t ON t.challengeId = c.id
                              WHERE c.metric=? AND c.joined=1 AND c.dismissed=0""", [TRAIL]).fetchall()
        from services import goal_news, news
        racing = {c['id'] for c in rows if c['isShown'] and goal_news.under_way(c, today)}       # never a leftover athlete's
        behind = goal_news.notes(db, AHEAD)
        for c in rows:
            if challenge_id is not None and c['id'] != challenge_id:
                continue
            race = progress(db, c, challenges.people(db, c))
            if race is None:
                continue
            done, told = _finished(db, c, race)
            if c['id'] in racing:
                told += _passed(db, c, race, behind.get(str(c['id'])), done, today, passes and not _filling(db, c['id']))
            for title, body in told:
                said.append(title)
                if send and goal_news._on(c['riderId'], 'challenges'):     # noted, but nothing sent with the feature off
                    news.tell(db, 'challenge', title, body, f'/challenges/{c["id"]}', c['riderId'])       # kept, then ntfy and Home Assistant
        goal_news.forget(db, AHEAD, set(behind) - {str(cid) for cid in racing})      # challenges over, left or gone
    except Exception:
        log.warning('Checking the trail challenges for news failed', exc_info=True)
    return said


def _finished(db, c, race):
    """(the riders who have finished since last looked: {riderId}, what to say of them: [(title, body)]), noted in ChallengeTrail.finishers.
    The first look at a challenge says nothing."""
    now = {o['rider_id']: o for o in race['riders'] if o['finished']}
    try:
        was = set(json.loads(c['finishers'])) if c['finishers'] else None
    except ValueError:
        was = None
    if was is not None and set(now) <= was:
        return set(), []
    db.execute('UPDATE ChallengeTrail SET finishers=? WHERE challengeId=?', [json.dumps(sorted(now)), c['id']])
    if was is None:
        return set(now), []
    new = set(now) - was
    news = []
    for rid in new:
        who = 'You' if now[rid]['me'] else now[rid]['name']
        news.append((f'{c["name"]}: {who} finished the trail', now[rid]['note'] or f'{who} finished {c["name"]}.'))
    return new, news


def _passed(db, c, race, was, finished, today, tell):
    """What to say ([(title, body)]) of the friends who have passed the rider here on distance covered since last looked: strictly behind then,
    strictly ahead now. The note is {riderId: metres they had covered} of the friends behind us. Their distance is in it for when ours has
    dropped since (an activity deleted, cropped or left out): one who was already further than we are now didn't pass us, we fell behind.
    Not one who has just finished (`finished`), nor anyone with tell False, nor one whose first sync hasn't finished: their old activities
    are still arriving, and they're noted from the first look after it."""
    from services import goal_news
    me = next((o for o in race['riders'] if o['me']), None)
    if me is None:
        return []
    coming = {r[0] for r in db.execute('SELECT riderId FROM Friend WHERE riderId IS NOT NULL AND lastSynced IS NULL')}
    mine = round(me['covered_m'])
    others = {o['rider_id']: (round(o['covered_m']), o) for o in race['riders'] if not o['me'] and o['rider_id'] not in coming}
    now = {str(rid): m for rid, (m, _) in others.items() if m < mine}
    if was != now:
        goal_news.note(db, AHEAD, c['id'], now)
    if not tell or not isinstance(was, dict):
        return []                                # the first look at a challenge says nothing
    news = []
    for rid, (m, o) in others.items():
        if m <= mine or rid in finished or was.get(str(rid), mine) >= mine:
            continue
        theirs, ours = _fmt_km(m), _fmt_km(mine)
        if theirs == ours:                       # a few hundred metres apart: enough places to tell them apart
            from services import units
            theirs, ours = units.fmt_dist(m, places=2), units.fmt_dist(mine, places=2)
        body = f'{o["name"]} {theirs}, you {ours}.'
        if c['endDate']:
            left = (date.fromisoformat(c['endDate']) - today).days + 1
            body += f" {left} day{'s' if left != 1 else ''} left."
        news.append((f"{goal_news._who(db, c['riderId'], goal_news._owner())}{c['name']}: {o['name']} overtook you", body))
    return news


def _filling(db, cid):
    """Is a challenge's coverage being worked out from the activities already here (backfill), or about to be? Who's ahead then is no news."""
    return any(json.loads(r[0] or '{}').get('challenge') == cid
               for r in db.execute("SELECT args FROM Job WHERE kind=? AND state IN ('queued', 'running')", [JOB]))


def forget(db):
    """The trail parts of challenges that have gone. Does not commit."""
    from services import goal_news
    for table in ('ChallengeTrail', 'TrailCoverage', 'TrailExclude'):
        db.execute(f'DELETE FROM {table} WHERE challengeId NOT IN (SELECT id FROM Challenge)')
    goal_news.forget(db, AHEAD, set(goal_news.notes(db, AHEAD)) - {str(r[0]) for r in db.execute('SELECT id FROM Challenge')})
