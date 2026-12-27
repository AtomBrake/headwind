"""A predicted moving time for a saved route (PlannedRoute), for its page's Done before card (routes/saved_routes.activities): from the athlete's
activities of the route's sport in the last WINDOW_DAYS, with the route's own distance and climb.

The model: an activity's pace (seconds a metre) is a pace on the flat plus a cost for each metre climbed a metre along,
    secs / distance = flat + climb × (gain / distance),
so its moving time is distance × flat + gain × climb. It is fitted over the window's activities by Theil-Sen: climb is the median of the slopes
between each pair of them (never below 0), and flat the median of what each one's pace leaves once its climb is taken off. Medians, so one ride
in a gale, a stop-start commute or a broken altimeter doesn't move either figure much.

Checked on two real Strava exports (2026-12-17), predicting each activity from the WINDOW_DAYS before it: half the rides came within 11% (one
athlete, 690 rides) and 13% (another, 626) of their moving time, against 21% and 18% for the recent median speed alone; e-bike rides within
13% (15%), walks within 7% (8%), and runs within 10%, no better than the median speed alone (115 runs, mostly on the flat). For the ten times a
route was followed (route_library.find), with the route's own distance and climb, half came within 6%.

The activities are the route's own sport's when there are at least MIN_SAME of them (a mountain bike route goes at a mountain bike's pace), else
its group's (every pedal ride, every e-bike ride, runs and trail runs, walks and hikes). Indoor ones never count, nor an uplift day (the lift did its
climbing), nor anything under MIN_DISTANCE_M. When the route itself was followed in the window, each of those times counts as much as the model
does (summary's times, so the route's stop at the café is in the figure).

With fewer than MIN_ACTS to fit, the time is from TYPICAL figures for the sport, scaled by how fit the athlete is (fitness): by how much quicker or
slower than those figures their activities of the same sport were over FITNESS_DAYS (a sport not done lately, an export that stopped), else, for
rides and runs, half of the way to how their rides or runs were (CROSS_WEIGHT: fitness carries over between sports only in part). Walks don't
count as evidence of fitness for another sport (a stroll goes at a stroll's pace however fit), nor do e-bike rides (the motor evens it out).
Checked on the same two exports, predicting each activity as if none of its sport were in the 90 days before it: typical figures alone put half
the rides within 16% of their moving time (both athletes: one 9% quicker than typical, the other 9% slower), runs within 20% and walks within 6%;
scaled by the same sport up to a year before, rides within 15% and 14%, runs within 11%, walks unchanged; by the other of rides and runs, half
of the way, rides within 14% (from 16%) and runs no better (20%)."""
import statistics
from datetime import date, timedelta

from services import sports

WINDOW_DAYS = 90
MIN_ACTS = 3            # fewer activities than this in the window: no prediction
MIN_SAME = 5            # the route's own sport when it has this many, else its group
MIN_DISTANCE_M = 1000   # shorter: a stroll to the shop, a warm-up
MAX_ACTS = 300          # the newest this many: Theil-Sen looks at every pair
MIN_SPREAD = 0.001      # two activities' climbs a metre must differ by this (1 m a km) for the slope between them to count
LONGER = 1.5            # a route this many times longer than the longest of them says so: pace drops over a distance not tried lately
_GROUP_NOUNS = {'ride': 'rides', 'ebike': 'e-bike rides', 'run': 'runs', 'walk': 'walks and hikes'}

# Typical figures, for a sport with fewer than MIN_ACTS of the athlete's own to go on: (km/h on the flat, metres climbed for each hour it adds,
# None where a track's climb is the water bobbing). A sport not here gets no time without the athlete's own: the wind (sails, kites, surfs) or a
# lift (alpine skiing) decides the pace, or there's no route to speak of (a pool, a court, a gym).
#   Rides: Strava's median ride is 20.9 km/h moving, hills and all (Year in Sport 2023); Cycling UK's touring rule is 20 km/h and an hour for
#   every 600 m, an unloaded day ride 25 km/h and 750 m (Cicerone, "VAM: a Naismith's rule for cyclists"). 23 km/h and 650 m did best on two
#   real exports, one of road rides, one mostly mountain biking. Gravel and mountain bikes are slower on the flat, not on the climbs.
#   E-bikes: pedelecs go 2 to 4 km/h quicker than bikes in naturalistic studies (SWOV; the German Naturalistic Cycling Study), held to 25 km/h,
#   and the motor does most of the climbing.
#   Runs: Strava's median run is 10:15 a mile, 9.4 km/h (2024); a metre climbed costs about 8 m on the flat (Naismith, and Scarf's fell-race
#   records), an hour for every 1,200 m at that pace. Trail runs: rougher going, and ITRA's km-effort, 100 m climbed for 1 km.
#   Walks and hikes: Naismith's rule, 5 km/h and an hour for every 600 m (a real export's walks went 4.5 to 4.9 km/h, its hikes as Naismith).
#   Snowshoes and skinning up: about 3 and 4 km/h, 400 m an hour up (the Swiss Alpine Club's walking figure). Paddling and swimming: touring
#   kayak and canoe planning speeds, a recreational SUP's, a sculling boat's; open water at 2:24 a 100 m.
TYPICAL = {
    'Ride': (23, 650), 'GravelRide': (19, 650), 'MountainBikeRide': (15, 650),
    'EBikeRide': (20, 1200), 'EMountainBikeRide': (15, 1000),
    'Run': (9.5, 1200), 'TrailRun': (8, 800),
    'Walk': (5, 600), 'Hike': (5, 600),
    'NordicSki': (8, 600), 'BackcountrySki': (4, 400), 'Snowshoe': (3, 400),
    'InlineSkate': (15, 500), 'Skate': (15, 500),
    'Kayak': (5.5, None), 'Canoe': (5, None), 'StandUpPaddle': (4, None), 'Paddle': (5, None), 'Row': (8, None),
    'Swim': (2.5, None), 'OpenWaterSwim': (2.5, None),
}
RULES = {'Walk': "Naismith's rule", 'Hike': "Naismith's rule"}       # what the card names, where the typical figures have a name
FITNESS_DAYS = 365      # how far back the athlete's activities say how fit they are, for the typical figures
FITNESS_GROUPS = ('ride', 'run')    # the groups whose pace says how fit an athlete is, for each other
CROSS_WEIGHT = 0.5      # how far another sport's quickness counts: a 20% quicker runner rides about 10% quicker than typical
FACTOR_RANGE = (0.5, 2.0)            # never more than twice as quick or slow as typical: a broken GPS, a mislabelled sport


def _group(sport):
    """Which group a sport's activities predict with: 'ride', 'ebike', 'run', 'walk', else None (only its own). Indoor: None."""
    if sports.is_virtual(sport):
        return None
    if sports.is_ride(sport):
        return 'ebike' if sports.is_ebike(sport) else 'ride'
    s = sports.canonical(sport)
    return {'Run': 'run', 'TrailRun': 'run', 'Walk': 'walk', 'Hike': 'walk'}.get(s)


def _own(sport):
    return sports.canonical(sport or 'Ride')               # an activity with no sport is a ride (sports.is_ride)


def _plural(sport):
    noun = sports.menu_label(sport).lower()              # 'road ride', 'mountain bike ride', 'trail run', 'stand-up paddle'
    return noun if noun.endswith('s') else noun + 's'


def noun(sport):
    """What the activities a route of this sport is predicted from are called, at the widest: 'rides', 'walks and hikes', 'kayaks'."""
    group = _group(_own(sport))
    return _GROUP_NOUNS[group] if group else _plural(_own(sport))


def can_predict(sport):
    """Whether a route of this sport gets a time: not without a sport, indoors, or for a sport with no distance or no sport in particular."""
    s = _own(sport) if sport else None
    return bool(s) and not sports.is_virtual(s) and s not in sports.NO_DISTANCE and s not in sports.GENERIC


def typical(sport):
    """(flat, climb) as fit gives them, seconds a metre on the flat and for each metre climbed, from TYPICAL; None for a sport it hasn't."""
    t = TYPICAL.get(_own(sport))
    if not t:
        return None
    return 3.6 / t[0], (3600 / t[1] if t[1] and sports.has_climbing(_own(sport)) else 0.0)


def _quickness(r):
    """How much quicker than typical an activity was: its typical time over its moving time (2 for twice as quick); None for a sport with none."""
    t = typical(r['sportType'])
    return (r['distance'] * t[0] + (r['totalElevationGain'] or 0) * t[1]) / r['movingTime'] if t else None


def fitness(rows, sport):
    """How quick the athlete is against TYPICAL, for a sport they haven't MIN_ACTS of lately: (factor, basis, the activities it's from, their
    noun). From rows, their activities of the last FITNESS_DAYS. basis 'same': the median quickness of those of the sport (its group's when it
    has fewer than MIN_SAME), at least MIN_ACTS. 'cross': for a ride or run, the median of the other's, CROSS_WEIGHT of the way. Else None, 1."""
    group = _group(sport)
    same = [r for r in rows if _own(r['sportType']) == sport]
    if len(same) < MIN_SAME and group:
        same, noun = [r for r in rows if _group(r['sportType']) == group], _GROUP_NOUNS[group]
    else:
        noun = _plural(sport)
    q = [x for x in map(_quickness, same) if x]
    if len(q) >= MIN_ACTS:
        return min(max(statistics.median(q), FACTOR_RANGE[0]), FACTOR_RANGE[1]), 'same', same, noun
    if group in FITNESS_GROUPS:
        other = [r for r in rows if _group(r['sportType']) in FITNESS_GROUPS and _group(r['sportType']) != group]
        q = [x for x in map(_quickness, other) if x]
        if len(q) >= MIN_ACTS:
            f = min(max(statistics.median(q), FACTOR_RANGE[0]), FACTOR_RANGE[1])
            return f ** CROSS_WEIGHT, 'cross', other, ' and '.join(_GROUP_NOUNS[g] for g in FITNESS_GROUPS if g != group)
    return 1.0, None, [], None


def fit(acts):
    """(flat, climb): seconds a metre on the flat and seconds for each metre climbed, from [(distance m, moving secs, gain m)]. None for fewer than
    MIN_ACTS."""
    if len(acts) < MIN_ACTS:
        return None
    pts = [((g or 0) / d, t / d) for d, t, g in acts]
    slopes = [(y2 - y1) / (x2 - x1) for i, (x1, y1) in enumerate(pts) for x2, y2 in pts[i + 1:] if abs(x2 - x1) >= MIN_SPREAD]
    climb = max(0.0, statistics.median(slopes)) if slopes else 0.0
    flat = statistics.median(y - climb * x for x, y in pts)
    return (flat, climb) if flat > 0 else None


def predict(db, route_id, rider_id=None, followed=None, today=None):
    """The route's predicted moving time, or None when there is none to give (no such route, no distance, a sport can_predict refuses, or fewer
    than MIN_ACTS activities of it in the window and no TYPICAL figures for it). Otherwise {secs (rounded to the minute), source ('own': fitted
    to the athlete's activities, 'typical': TYPICAL scaled by fitness), n (how many activities it's fitted to, or with 'typical', the fewer than MIN_ACTS there were), noun ('road rides', 'runs': what
    they are, or would be), since (the window's first day, a date), flatMps (the speed on the flat), climbM (metres climbed for each hour it adds;
    None when the climb adds nothing), style (sports.rate_style: speed or pace), own (how many of the route's own times are weighed in), ownSecs
    (their median), guessed (the route has no climb figure, so it is taken as hilly as the activities are, on the median; 'flat' when there are
    none to go by), longer (the route is LONGER times the longest of them)}. With source 'typical', also typicalNoun ('road rides', the sport's),
    rule ("Naismith's rule", or None), factor (how much quicker than typical it takes the athlete to be), fitBasis ('same', 'cross' or None, as
    fitness), fitN, fitNoun, fitSince (what the factor is from), and crossFactor (with 'cross', the other sport's own quickness, before
    CROSS_WEIGHT).
    rider_id: whose activities, when the route has no rider of its own. followed: route_library.summary's activities, when it has them, for the
    route's own times. today: for tests."""
    route = db.execute('SELECT riderId, sportType, distance, elevationGain FROM PlannedRoute WHERE id=?', [route_id]).fetchone()
    if not route or not route['distance'] or not can_predict(route['sportType']):
        return None
    sport = _own(route['sportType'])
    m = _model(db, route['riderId'] if route['riderId'] is not None else rider_id, sport, today or date.today())
    if not m:
        return None
    flat, climb, acts, like, since = m['flat'], m['climb'], m['acts'], m['like'], m['since']
    dist = route['distance']
    gain = route['elevationGain'] if m['climbs'] else 0
    guessed = gain is None
    if guessed:
        gain = dist * statistics.median((r['totalElevationGain'] or 0) / r['distance'] for r in like) if like else 0
        guessed = guessed if like else 'flat'
    secs = dist * flat + gain * climb

    kinds = {_own(r['sportType']) for r in acts} if m['own'] else {sport}
    own = [a['movingTime'] for a in (followed or []) if not a['part'] and a['movingTime'] and str(a['startDateLocal'])[:10] >= since.isoformat()
           and _own(a['sportType']) in kinds]
    own_secs = statistics.median(own) if own else None
    if own:
        secs = (secs + own_secs * len(own)) / (1 + len(own))
    return {
        'secs': max(60, round(secs / 60) * 60),
        'source': 'own' if m['own'] else 'typical',
        'n': len(acts),
        'noun': m['noun'],
        'since': since,
        'flatMps': 1 / flat,
        'climbM': round(3600 / climb, -1) if climb else None,
        'style': sports.rate_style(sport),
        'own': len(own),
        'ownSecs': own_secs,
        'guessed': guessed,
        'longer': bool(like) and dist >= LONGER * max(r['distance'] for r in like),
        **m['extra'],
    }


def rates(db, rider_id, sport, today=None):
    """(flat, climb) for the athlete and sport, as predict works them out: seconds a metre on the flat and for each metre climbed (climb 0 on
    the water, or with nothing to go on). None when predict would give no time. For a live link's finish time (services/live_share.py)."""
    sport = _own(sport)
    if not can_predict(sport):
        return None
    m = _model(db, rider_id, sport, today or date.today())
    return (m['flat'], m['climb']) if m else None


def estimate(db, rider_id, sport, distance_m, gain_m):
    """Seconds, to the minute, for a route that isn't saved (the planner's): its distance and climb at rates' pace. None when there's none."""
    r = rates(db, rider_id, sport) if sport and distance_m else None
    return max(60, round((distance_m * r[0] + (gain_m or 0) * r[1]) / 60) * 60) if r else None


def for_distance(db, rider_id, sport, distance_m, gain_m=None, today=None):
    """{secs (to the minute), own (from the athlete's activities, else TYPICAL), n and noun (which those are), guessed (gain_m is None, so it is as
    hilly as those activities)} for an event that is no saved route, as the athlete was on the day `today`. None where predict has no time."""
    sport = _own(sport)
    m = _model(db, rider_id, sport, today or date.today()) if can_predict(sport) else None
    if not m:
        return None
    guessed = gain_m is None and m['climbs']
    if guessed:
        gain_m = distance_m * statistics.median((r['totalElevationGain'] or 0) / r['distance'] for r in m['like']) if m['like'] else 0
    secs = distance_m * m['flat'] + (gain_m or 0) * m['climb']
    return {'secs': max(60, round(secs / 60) * 60), 'own': m['own'], 'n': len(m['acts']), 'noun': m['noun'], 'guessed': guessed}


def _model(db, rider, sport, today):
    """predict's figures for a sport: {flat, climb, own (fitted to the athlete's activities, else TYPICAL), acts (what it's fitted to), noun,
    since, like (the activities a route's missing climb is guessed from, and its length set against), climbs (sports.has_climbing), extra
    (predict's typical-only keys)}. None with too few activities and no TYPICAL figures."""
    group = _group(sport)
    since = today - timedelta(days=WINDOW_DAYS)
    fit_since = today - timedelta(days=FITNESS_DAYS)
    rows = db.execute(f'''SELECT sportType, distance, movingTime, totalElevationGain, startDateLocal FROM Activity
                          WHERE riderId IS ? AND startDateLocal >= ? AND startDateLocal < ? AND distance >= ? AND movingTime > 0
                            AND COALESCE(uplift, 0) != 1 AND NOT {sports.virtual_sql()}
                          ORDER BY startDateLocal DESC''', [rider, fit_since.isoformat(), (today + timedelta(days=1)).isoformat(),
                                                            MIN_DISTANCE_M]).fetchall()
    recent = [r for r in rows if str(r['startDateLocal']) >= since.isoformat()]
    same = [r for r in recent if _own(r['sportType']) == sport]
    if len(same) >= MIN_SAME or group is None:
        acts, noun = same, _plural(sport)
    else:
        acts, noun = [r for r in recent if _group(r['sportType']) == group], _GROUP_NOUNS[group]
    acts = acts[:MAX_ACTS]
    climbs = sports.has_climbing(sport)                   # on the water a track's "climb" is the GPS bobbing
    model = fit([(r['distance'], r['movingTime'], r['totalElevationGain'] if climbs else 0) for r in acts])
    extra = {}
    if model:
        flat, climb = model
        like = acts                                       # what the route's climb is guessed from, and its length is set against
    else:
        t = typical(sport)
        if not t:
            return None
        factor, basis, fit_acts, fit_noun = fitness(rows, sport)
        flat, climb = t[0] / factor, t[1] / factor
        like = fit_acts if basis == 'same' else []
        extra = {'typicalNoun': _plural(sport), 'rule': RULES.get(sport), 'factor': factor, 'fitBasis': basis, 'fitN': len(fit_acts),
                 'fitNoun': fit_noun, 'fitSince': fit_since,
                 'crossFactor': factor ** (1 / CROSS_WEIGHT) if basis == 'cross' else None}
    return {'flat': flat, 'climb': climb, 'own': bool(model), 'acts': acts, 'noun': noun, 'since': since, 'like': like, 'climbs': climbs,
            'extra': extra}
