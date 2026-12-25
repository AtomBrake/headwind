"""The turns of a saved route, for the phone and the Watch to announce while they follow it (GET /api/v1/routes/<id>). They come from the bends
of the line only: Headwind does not know the junctions or the names of the roads. Thus a sharp bend with no junction is also a turn."""
import bisect
import math

REACH_M = 25        # the direction before and after a point is measured over this distance
LEAST_DEG = 45      # a smaller change of direction is a bend of the road
APART_M = 30        # points nearer than this to each other are one turn: the sharpest of them
SHARP_DEG = 120     # from here a turn is sharp
AROUND_DEG = 160    # from here it goes back the way it came

TEXT = {'left': 'Turn left', 'right': 'Turn right', 'sharp_left': 'Turn sharp left', 'sharp_right': 'Turn sharp right', 'around': 'Turn around'}


def turns(line):
    """[{at, lat, lng, way, text}] in sequence, for a line as live_share.route_line gives it. at is the distance along that line in metres, and
    lat and lng are its position. way is one of TEXT: 'left', 'right', 'sharp_left', 'sharp_right' or 'around'. text is its words. [] if the
    route has no turns."""
    if len(line) < 3:
        return []
    along = [p[2] for p in line]
    found = []                                                      # (the point, metres along, degrees: right is more than 0)
    for i in range(1, len(line) - 1):
        s = along[i]
        if s < REACH_M or s > along[-1] - REACH_M:
            continue
        here = line[i]
        before = _direction(_point(line, along, s - REACH_M), here)
        after = _direction(here, _point(line, along, s + REACH_M))
        change = (after - before + 180) % 360 - 180
        if abs(change) < LEAST_DEG:
            continue
        if found and s - found[-1][1] < APART_M:
            if abs(change) > abs(found[-1][2]):
                found[-1] = (here, s, change)
        else:
            found.append((here, s, change))
    return [{'at': round(s), 'lat': p[0], 'lng': p[1], 'way': _way(change), 'text': TEXT[_way(change)]} for p, s, change in found]


def _way(change):
    if abs(change) >= AROUND_DEG:
        return 'around'
    return ('sharp_' if abs(change) >= SHARP_DEG else '') + ('right' if change > 0 else 'left')


def _point(line, along, s):
    i = min(max(bisect.bisect_right(along, s) - 1, 0), len(line) - 2)
    a, b = line[i], line[i + 1]
    t = (s - a[2]) / (b[2] - a[2]) if b[2] > a[2] else 0
    return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])


def _direction(p, q):
    return math.degrees(math.atan2((q[1] - p[1]) * math.cos(math.radians(p[0])), q[0] - p[0]))
