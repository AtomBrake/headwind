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
does (summary's times, so the route's stop at the café is in the figure)."""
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
    """The route's predicted moving time, or None when there is none to give (no such route, no distance, a sport can_predict refuses, fewer than
    MIN_ACTS activities of it in the window). Otherwise {secs (rounded to the minute), n (how many activities), noun ('road rides', 'runs'),
    since (the window's first day, a date), flatMps (the speed on the flat), climbM (metres climbed for each hour it adds; None when the climb adds
    nothing), style (sports.rate_style: speed or pace), own (how many of the route's own times are weighed in), ownSecs (their median), guessed
    (the route has no climb figure, so it is taken as hilly as the activities are, on the median), longer (the route is LONGER times the longest
    of them)}.
    rider_id: whose activities, when the route has no rider of its own. followed: route_library.summary's activities, when it has them, for the
    route's own times. today: for tests."""
    route = db.execute('SELECT riderId, sportType, distance, elevationGain FROM PlannedRoute WHERE id=?', [route_id]).fetchone()
    if not route or not route['distance'] or not can_predict(route['sportType']):
        return None
    sport = _own(route['sportType'])
    group = _group(sport)
    rider = route['riderId'] if route['riderId'] is not None else rider_id
    today = today or date.today()
    since = today - timedelta(days=WINDOW_DAYS)
    rows = db.execute(f'''SELECT sportType, distance, movingTime, totalElevationGain FROM Activity
                          WHERE riderId IS ? AND startDateLocal >= ? AND startDateLocal < ? AND distance >= ? AND movingTime > 0
                            AND COALESCE(uplift, 0) != 1 AND NOT {sports.virtual_sql()}
                          ORDER BY startDateLocal DESC''', [rider, since.isoformat(), (today + timedelta(days=1)).isoformat(),
                                                            MIN_DISTANCE_M]).fetchall()
    same = [r for r in rows if _own(r['sportType']) == sport]
    if len(same) >= MIN_SAME or group is None:
        acts, noun = same, _plural(sport)
    else:
        acts, noun = [r for r in rows if _group(r['sportType']) == group], _GROUP_NOUNS[group]
    acts = acts[:MAX_ACTS]
    climbs = sports.has_climbing(sport)                   # on the water a track's "climb" is the GPS bobbing
    model = fit([(r['distance'], r['movingTime'], r['totalElevationGain'] if climbs else 0) for r in acts])
    if not model:
        return None
    flat, climb = model
    dist = route['distance']
    gain = route['elevationGain'] if climbs else 0
    guessed = gain is None
    if guessed:
        gain = dist * statistics.median((r['totalElevationGain'] or 0) / r['distance'] for r in acts)
    secs = dist * flat + gain * climb

    own = [a['movingTime'] for a in (followed or []) if not a['part'] and a['movingTime'] and str(a['startDateLocal'])[:10] >= since.isoformat()
           and _own(a['sportType']) in {_own(r['sportType']) for r in acts}]
    own_secs = statistics.median(own) if own else None
    if own:
        secs = (secs + own_secs * len(own)) / (1 + len(own))
    return {
        'secs': max(60, round(secs / 60) * 60),
        'n': len(acts),
        'noun': noun,
        'since': since,
        'flatMps': 1 / flat,
        'climbM': round(3600 / climb, -1) if climb else None,
        'style': sports.rate_style(sport),
        'own': len(own),
        'ownSecs': own_secs,
        'guessed': guessed,
        'longer': dist >= LONGER * max(r['distance'] for r in acts),
    }
