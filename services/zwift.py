"""Zwift's worlds, so a virtual ride can be drawn over the world it was ridden in rather than over the real map at the same spot. Watopia,
Makuri Islands, France and Crit City sit on open sea near the Solomon Islands and New Caledonia; the others copy a real place (London,
New York, Richmond, ...) and land roughly where it is.

A run or ride that starts in a made-up world is a Zwift one whatever its file says (indoor_sport; services/sport_fix.fix_misfiled for those
saved before): nobody rides out there.

Each world is a fixed box of latitude and longitude. The boxes are from zwift-data (https://github.com/andipaetzold/zwift-data, MIT, Andi Pätzold).
services/zwift_maps.py has Zwift's picture of each. This file is in services/reimport.READER_MODULES, so a change here makes the next import read
every file again: keep out what doesn't decide the sport of an activity.
"""

# slug, name, (south, north, west, east), made up (on open sea: never a real ride's map)
WORLDS = [
    {'slug': 'watopia',        'name': 'Watopia',        'box': (-11.74087, -11.62597, 166.87747, 167.03255), 'madeUp': True},
    {'slug': 'richmond',       'name': 'Richmond',       'box': (37.5014, 37.5774, -77.48954, -77.394), 'madeUp': False},
    {'slug': 'london',         'name': 'London',         'box': (51.4601, 51.5362, -0.1776, -0.0555), 'madeUp': False},
    {'slug': 'new-york',       'name': 'New York',       'box': (40.587913, 40.817257, -74.022655, -73.922165), 'madeUp': False},
    {'slug': 'innsbruck',      'name': 'Innsbruck',      'box': (47.2055, 47.2947, 11.3501, 11.4822), 'madeUp': False},
    {'slug': 'bologna',        'name': 'Bologna',        'box': (44.45463821, 44.5308037, 11.26261748, 11.36991729), 'madeUp': False},
    {'slug': 'yorkshire',      'name': 'Yorkshire',      'box': (53.9491, 54.0254, -1.632, -1.5022), 'madeUp': False},
    {'slug': 'crit-city',      'name': 'Crit City',      'box': (-10.4038, -10.3657, 165.7824, 165.8207), 'madeUp': True},
    {'slug': 'makuri-islands', 'name': 'Makuri Islands', 'box': (-10.85234, -10.73746, 165.76591, 165.88222), 'madeUp': True},
    {'slug': 'france',         'name': 'France',         'box': (-21.7564, -21.64155, 166.1384, 166.26125), 'madeUp': True},
    {'slug': 'paris',          'name': 'Paris',          'box': (48.82945, 48.9058, 2.2561, 2.3722), 'madeUp': False},
    {'slug': 'scotland',       'name': 'Scotland',       'box': (55.61845, 55.67595, -5.2802, -5.17798), 'madeUp': False},
]
BY_SLUG = {w['slug']: w for w in WORLDS}
SLACK = 0.01            # degrees (about 1 km) a track may stray past its world's box: a GPS point or two, or a box drawn a little tight


def world_of(min_lat, max_lat, min_lng, max_lng):
    """The world whose box holds a track's box (services/tracks: ActivityTrack's minLat ... maxLng), or None. Only ask this of a virtual
    ride (sports.is_virtual): a real ride in London is inside Zwift's London too."""
    if None in (min_lat, max_lat, min_lng, max_lng):
        return None
    for w in WORLDS:
        s, n, west, east = w['box']
        if min_lat >= s - SLACK and max_lat <= n + SLACK and min_lng >= west - SLACK and max_lng <= east + SLACK:
            return w
    return None


def _in_box(lat, lng, box):
    s, n, west, east = box
    return s - SLACK <= lat <= n + SLACK and west - SLACK <= lng <= east + SLACK


def in_made_up_world(lat, lng):
    """True for a point in Watopia, Makuri Islands, France or Crit City: out at sea, so no real ride or run starts there."""
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    return any(w['madeUp'] and _in_box(lat, lng, w['box']) for w in WORLDS)


def indoor_sport(sport, lat, lng):
    """The sport to save an activity under, given where it starts: a ride or run in a made-up world is Zwift's (VirtualRide, VirtualRun) though
    its file called it a ride or a run (a FIT or GPX with no sub-sport, a third party's export). Any other sport, or place, stays as it is."""
    from services import sports
    if sports.is_virtual(sport) or not in_made_up_world(lat, lng):
        return sport
    if sports.is_ride(sport):
        return 'VirtualRide'
    if 'run' in sport.lower():                           # Run, Trail Run: Zwift has no trails
        return sports.INDOOR_RUN
    return sport
