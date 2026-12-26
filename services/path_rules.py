"""Who may use a road or path on foot or by bike, from its OpenStreetMap tags and the law of the place: what the route planner
(services/route_planner.py) says about a route. route_profiles/headwind.brf has the same rules for BRouter, which finds the route;
tests/test_route_planner.py checks that the two agree, so change them together.

The law, by place (area), read 2026-12:
- England and Wales ('ew'): a public footpath is for people on foot. A public bridleway, a restricted byway and a byway open to all traffic
  are for bikes too (https://www.gov.uk/right-of-way-open-access-land/use-public-rights-of-way). Open access land is for people on foot.
- Scotland ('scotland'): the Land Reform (Scotland) Act 2003 lets people walk and cycle on most land and paths, if they do it responsibly. It
  leaves out the land around houses, among others (https://www.outdooraccess-scotland.scot).
- Northern Ireland ('ni'): few public rights of way, and no general right to cycle on them
  (https://www.cyclinguk.org/article/where-northern-ireland-can-i-cycle-road).
- Everywhere else ('other'): what the tags say, and OpenStreetMap's usual meaning of a way that has none. The laws differ, and none is here.

What this can't know: OpenStreetMap is made by volunteers and isn't the legal record (in England and Wales, the council's definitive map), some
rights of way aren't on it, and a path can be closed or moved for a time. BRouter's map files also leave out the "designation" tag, the one that
names a public footpath or bridleway, so a right of way with that tag and no foot= or bicycle= counts as not recorded."""
import json
import os
from functools import lru_cache

NO, YES, PERMISSIVE, UNCLEAR, PUSH = 0, 1, 2, 3, 4          # the profile's status figures. UNCLEAR: not recorded. PUSH: on foot, pushing the bike
AREAS = ('other', 'ew', 'scotland', 'ni')                    # in the order of the profile's "rules" figures
AREA_NAMES = {'ew': 'England and Wales', 'scotland': 'Scotland', 'ni': 'Northern Ireland'}
_STRICTEST = ('ni', 'ew', 'other', 'scotland')               # a leg that crosses a border keeps the first of these it touches

_ROADS = {'trunk', 'trunk_link', 'primary', 'primary_link', 'secondary', 'secondary_link', 'tertiary', 'tertiary_link', 'unclassified',
          'residential', 'living_street', 'road'}
_NEVER = {'motorway', 'motorway_link', 'construction', 'proposed', 'abandoned', 'raceway', 'busway', 'via_ferrata'}
_SMALL = {'path', 'footway', 'bridleway', 'track', 'cycleway'}
_BIKE_ROUTES = tuple(f'route_bicycle_{n}' for n in ('icn', 'ncn', 'rcn', 'lcn')) + tuple(f'route_mtb_{n}' for n in ('ncn', 'rcn', 'lcn'))
_FOOT_ROUTES = (tuple(f'route_foot_{n}' for n in ('nwn', 'rwn', 'lwn')) + tuple(f'route_hiking_{n}' for n in ('iwn', 'nwn', 'rwn', 'lwn')))
_PAVED = {'asphalt', 'paved', 'concrete', 'paving_stones', 'sett', 'metal', 'wood'}


# ── Where ──

@lru_cache(maxsize=1)
def _uk():
    with open(os.path.join(os.path.dirname(__file__), 'route_profiles', 'uk_areas.json'), encoding='utf-8') as f:
        d = json.load(f)
    return {k: [(min(p[0] for p in ring), max(p[0] for p in ring), min(p[1] for p in ring), max(p[1] for p in ring), ring) for ring in d[k]]
            for k in ('scotland', 'ni')}


def _inside(lat, lng, ring):
    hit = False
    for (a, b), (c, d) in zip(ring, ring[1:] + ring[:1]):
        if (a > lat) != (c > lat) and lng < (d - b) * (lat - a) / (c - a) + b:
            hit = not hit
    return hit


def area(lat, lng):
    """'ew', 'scotland', 'ni' or 'other'. The borders are OpenStreetMap's, simplified to about 400 m."""
    for name, rings in _uk().items():
        if any(s <= lat <= n and w <= lng <= e and _inside(lat, lng, ring) for s, n, w, e, ring in rings):
            return name
    if not (49.8 <= lat <= 55.9 and -6.5 <= lng <= 2.0):                     # England and Wales are inside this
        return 'other'
    from tzfpy import get_tz
    return 'ew' if get_tz(lng, lat) == 'Europe/London' else 'other'


def strictest(areas):
    """The one of these whose rules a line that touches them all keeps to."""
    return next((a for a in _STRICTEST if a in areas), 'other')


# ── What the tags say ──

def tags(text):
    """BRouter's WayTags ("highway=path foot=yes") as a dict."""
    return dict(t.split('=', 1) for t in (text or '').split() if '=' in t)


def _by_type(t, bike, where):
    hw = t.get('highway')
    if hw in _ROADS:
        return YES
    if hw == 'service':
        return UNCLEAR if t.get('service') in ('driveway', 'emergency_access') else YES
    if hw == 'cycleway':
        return YES if bike or where != 'other' else UNCLEAR
    if hw in ('pedestrian', 'steps'):
        return PUSH if bike else YES
    if hw == 'footway':
        if not bike:
            return YES
        return YES if where == 'scotland' and t.get('footway') not in ('sidewalk', 'crossing') else NO
    if hw == 'bridleway':
        return YES if not bike or where in ('ew', 'scotland') else UNCLEAR
    if hw in ('path', 'track'):
        if where in ('scotland', 'other'):
            return YES
        return NO if bike and t.get('foot') == 'designated' else UNCLEAR      # a public footpath, as nothing says bikes may use it
    return YES if t.get('route') == 'ferry' else NO


def _general(t, bike, where):
    """What access= says about everybody, and for a bike vehicle=."""
    closed = UNCLEAR if where == 'scotland' and t.get('highway') in _SMALL else NO         # closed to cars; the right of access stays
    kind = _by_type(t, bike, where)
    if t.get('motorroad') == 'yes':
        return NO
    v = t.get('vehicle') if bike else None
    if v:
        return closed if v in ('no', 'private', 'agricultural') else kind if v in ('yes', 'designated') else PERMISSIVE if v == 'permissive' else UNCLEAR
    a = t.get('access')
    if not a:
        return kind
    if a in ('yes', 'designated'):
        return YES if kind == UNCLEAR else kind
    if a == 'permissive':
        return NO if kind == NO else PERMISSIVE
    return closed if a in ('no', 'private', 'agricultural', 'psv', 'hov', 'military') else UNCLEAR


def status(t, bike, where):
    """NO, YES, PERMISSIVE, UNCLEAR or PUSH for a way with these tags, on foot or by bike, in the area."""
    if t.get('highway') in _NEVER:
        return NO
    own = t.get('bicycle' if bike else 'foot')
    if own:
        if own in ('yes', 'designated') or (bike and own == 'mtb'):
            return YES
        if own == 'permissive':
            return PERMISSIVE
        if own in ('no', 'private', 'use_sidepath'):
            return NO
        return PUSH if bike and own == 'dismount' else UNCLEAR
    if bike and where == 'ew' and t.get('highway') in _SMALL and t.get('horse') == 'designated':
        return YES                                                            # a bridleway, though its bicycle= is missing
    got = _general(t, bike, where)
    if got == UNCLEAR and any(t.get(k) == 'yes' for k in (_BIKE_ROUTES if bike else _FOOT_ROUTES)):
        return YES
    return got


def kind(t):
    """'road', 'path' (paths, tracks, footways, bridleways and cycleways) or 'ferry', for the length of each."""
    if t.get('route') == 'ferry':
        return 'ferry'
    return 'path' if t.get('highway') in _SMALL | {'steps', 'pedestrian'} else 'road'


def paved(t):
    """True for a hard surface, False for another, None when the map doesn't say (a road with none given counts as hard)."""
    s = t.get('surface')
    if s:
        return s in _PAVED
    if t.get('highway') in _ROADS or t.get('tracktype') == 'grade1':
        return True
    return False if t.get('tracktype') else None
