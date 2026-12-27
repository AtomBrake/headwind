"""A route through segments that the athlete selected (the route planner, routes/route_builder.py): the order to do them in, and the line of each.
Each segment is done from its start to its finish. In a route it is two waypoints, its start and its finish, and the second one names it ({seg: id}):
the leg to it follows the segment (route_planner.plan), and BRouter finds only the ways between segments.

The best order (best) has the least distance and climb between the segments; the segments themselves are the same in any order. A metre of climb
counts as the metres on the flat that take as long, by the typical figures of the sport (route_time.TYPICAL): 35 on a road ride, 8 on foot.
From A's finish to B's start isn't as far as from B's finish to A's start, so this is the travelling salesman's problem one way round:
- shortest() solves it exactly for the costs it is given (Held and Karp's method), in milliseconds for MAX_SEGMENTS.
- BRouter takes up to a second for each way, and there are over 150 between 12 segments. So best() starts with a cost that is never more than the
  real one, the straight line and the rise, solves that, asks BRouter only for the ways in the answer, and solves again with what they cost. When
  all the ways in an answer are real, no other order can be better.
- That stops after SEARCH_S: the answer is then the best of the orders that were tried, and says so (sure is False)."""
import logging
import statistics
import time

import numpy as np

from services import planned_routes, route_library, route_planner, route_time, tracks

log = logging.getLogger(__name__)

MAX_SEGMENTS = 12
SEARCH_S = 25                    # the person waits for it
CLIMB_M = 10                     # metres on the flat for a metre of climb, for a sport with no typical figures
NO_WAY = 1e9                     # what a way that isn't there costs: only in the answer when every order has one


def climb_cost(sport):
    """The metres on the flat that take as long as climbing one metre, for this sport."""
    kmh, up = route_time.TYPICAL.get(sport) or (None, None)
    return kmh * 1000 / up if kmh and up else CLIMB_M


# ── The order ──

def shortest(first, between, last):
    """The order of n places with the least cost: first[i] to get to i from the start, between[i][j] from i to j, last[i] from i to the end."""
    first, between, last = np.asarray(first, float), np.asarray(between, float), np.asarray(last, float)
    n = len(first)
    masks = np.arange(1 << n)
    size = sum((masks >> j) & 1 for j in range(n))
    cost = np.full((1 << n, n), np.inf)                     # cost[done][j]: of the best way to do the set `done`, with j its last
    came = np.zeros((1 << n, n), int)
    cost[1 << np.arange(n), np.arange(n)] = first
    for k in range(2, n + 1):
        for j in range(n):
            these = masks[(size == k) & ((masks >> j) & 1 == 1)]
            ways = cost[these ^ (1 << j)] + between[:, j]
            came[these, j] = ways.argmin(axis=1)
            cost[these, j] = ways.min(axis=1)
    done = (1 << n) - 1
    j = int((cost[done] + last).argmin())
    out = []
    while done:
        out.append(j)
        done, j = done ^ (1 << j), int(came[done, j])
    return out[::-1]


class _Ways:
    """The ways between the places of a route: what each costs, asked for once. Place 0 is the start; place i is segment i - 1."""

    def __init__(self, start, lines, back, by, surface, sport):
        self.leave = [start] + [tuple(x[-1][:2]) for x in lines]
        self.reach = [start] + [tuple(x[0][:2]) for x in lines]
        self.back, self.bike, self.off = back, by == 'bike', surface == 'offroad'
        self.climb = climb_cost(sport)
        self.known = {}                                     # (i, j) -> (metres, climb), or None: no way
        self.high_out, self.high_in = {}, {}                # the height where the way leaves and gets to each place, once one is known

    def at_least(self, i, j):
        if (i, j) in self.known:
            way = self.known[i, j]
            return NO_WAY if way is None else way[0] + self.climb * way[1]
        rise = self.high_in[j] - self.high_out[i] if i in self.high_out and j in self.high_in else 0
        return planned_routes.distance_m([self.leave[i], self.reach[j]]) + self.climb * max(0, rise)

    def ask(self, i, j):
        if (i, j) in self.known:
            return
        a, b = self.leave[i], self.reach[j]
        if a == b or not route_planner.address():
            self.known[i, j] = (planned_routes.distance_m([a, b]), 0)
            return
        try:
            pts = route_planner.leg(a, b, self.bike, self.off)['points']
        except route_planner.LegError:
            self.known[i, j] = None
            return
        self.known[i, j] = (planned_routes.distance_m(pts), planned_routes.gain_m(pts) or 0)
        if pts[0][2] is not None and pts[-1][2] is not None:
            self.high_out.setdefault(i, pts[0][2])
            self.high_in.setdefault(j, pts[-1][2])

    def of(self, order):
        """The ways of an order (places from 1), as pairs."""
        stops = [0, *order] + ([0] if self.back else [])
        return list(zip(stops, stops[1:]))

    def cost(self, order):
        return sum(self.at_least(i, j) for i, j in self.of(order))

    def better(self, order, top):
        """The one that costs less, and top when they cost the same: the athlete's own order stays when no other is better."""
        return order if self.cost(order) < self.cost(top) - 1 else top

    def figures(self, order):
        """{distM, gainM} of an order whose ways are all known, or None when it has one that isn't there."""
        ways = [self.known[w] for w in self.of(order)]
        if None in ways:
            return None
        return {'distM': round(sum(w[0] for w in ways)), 'gainM': round(sum(w[1] for w in ways))}

    def solve(self, scale=1.0):
        """The best order for what is known. scale: how much more than the least it can be an unknown way is taken to cost."""
        n = len(self.leave)

        def c(i, j):
            return 0 if i == j else self.at_least(i, j) * (1 if (i, j) in self.known else scale)
        inside = range(1, n)
        got = shortest([c(0, j) for j in inside], [[c(i, j) for j in inside] for i in inside], [c(i, 0) if self.back else 0 for i in inside])
        return [k + 1 for k in got]


def best(start, lines, back, by, surface, sport, clock=time.monotonic):
    """The order (indexes of lines) with the least distance and climb between the segments, from start ((lat, lng)), and back there with back.
    {order, sure, links, asked}: links {distM, gainM} between the segments in it, asked the same for the order the lines came in; either is None
    when it has a way that isn't there. Raises PlannerError when BRouter can't be reached, or NeedsMap."""
    until = clock() + SEARCH_S
    ways = _Ways(start, lines, back, by, surface, sport)
    given = list(range(1, len(lines) + 1))
    for w in ways.of(given):
        ways.ask(*w)
    top, sure = given, False
    while True:
        order = ways.solve()
        todo = [w for w in ways.of(order) if w not in ways.known]
        if not todo:
            sure = True
            top = ways.better(order, top)
            break
        if clock() > until:
            break
        for w in todo:
            ways.ask(*w)
        top = ways.better(order, top)
    if not sure:                                            # one more, with a likely cost for the ways that nobody asked for
        far = [ways.at_least(*w) / d for w, v in ways.known.items() if v
               for d in [planned_routes.distance_m([ways.leave[w[0]], ways.reach[w[1]]])] if d > 100]
        order = ways.solve(statistics.median(far) if far else 1.0)
        for w in ways.of(order):
            ways.ask(*w)
        top = ways.better(order, top)
    log.info('Segments in the best order: %d segments, %d ways asked for, %s', len(lines), len(ways.known), 'sure' if sure else 'stopped')
    return {'order': [k - 1 for k in top], 'sure': sure, 'links': ways.figures(top), 'asked': ways.figures(given)}


# ── Segments in other segments ──

def inside(lines):
    """{i: j}: the segments (indexes of lines) that a longer one takes in from start to finish, the same way round. The route does them as part of
    that one, and doesn't go there twice."""
    out = {}
    if not lines:
        return out
    lat0 = lines[0][0][0]
    length = [planned_routes.distance_m(x) for x in lines]
    longest = sorted(range(len(lines)), key=lambda i: -length[i])
    for at, i in enumerate(longest):
        for j in longest[:at]:
            if j in out:
                continue
            xy = route_library._xy(lines[j], lat0)
            cum = [0.0]
            for a, b in zip(xy, xy[1:]):
                cum.append(cum[-1] + ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5)
            n = max(5, min(40, int(length[i] / 50) + 1))
            if route_library._follows_segment(xy, cum, route_library._xy(tracks.even(lines[i], n), lat0), length[i] / (n - 1)) is not None:
                out[i] = j
                break
    return out


def waypoints(start, chosen, back):
    """The planner's waypoints for a start and segments ([(id, line), ...]) in their order."""
    def at(p):
        return {'lat': p[0], 'lng': p[1]}
    out = [at(start)]
    for sid, line in chosen:
        out += [at(line[0]), dict(at(line[-1]), seg=sid)]
    return out + ([at(start)] if back else [])
