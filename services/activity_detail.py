"""What an activity's page shows for its sport (routes/activities.detail, templates/activity.html), worked out from what's stored: the streams, and the
device's laps and a pool swim's lengths (Activity.laps, services/parser.fit_laps).

- view(sport): which page an activity gets. 'ride'; 'foot' (walk, run, hike): pace, splits per mile or km, cadence in steps a minute;
  'swim': pace per 100 m, splits per 100 m, and a pool swim's lengths in sets; 'ski' (downhill): runs and lift time read off the altitude;
  'tour' (ski touring): each climb and descent, climbed on skis and not by a lift;
  'nordic' (cross-country ski): splits per mile or km, as speed, which is how every other page shows the sport (sports.rate_style);
  'water' (paddle, surf, kitesurf, wing foil, sail, row, windsurf): speed, no climbing; 'other'.
- splits(): one row per mile, km or 100 m, from the distance and time streams. The time is moving time, as Strava's splits are: a stop (or a
  pause the device skipped over) isn't in it.
- pace_series(): pace along the activity for the chart, for runs and walks that have no speed stream (most don't).
- chart_axes(), axes(), pauses(): what the charts can be drawn against (distance, time), where each chart point is on each, and the stops
  the device paused over, which the charts show as a gap against time.
- track_places(): where the track's points are in the streams, for the apps to show a chart's point on the map.
- pool(): a pool swim's lengths, grouped into sets at each rest.
- ski_runs(): each descent of at least SKI_MIN_DROP_M, and the climbs between them (the lifts).
- tour_legs(): a ski tour's climbs and descents, in order, each of at least TOUR_MIN_M."""
import json
from bisect import bisect_left

from services import sports, units

VIEWS = ('ride', 'foot', 'swim', 'ski', 'tour', 'nordic', 'water', 'other')
_DOWNHILL = {'alpineski', 'ski', 'snowboard', 'downhillski', 'resortskiing', 'resortski'}     # 'Ski' is Garmin's, which a cross-country ski can be
SWIM_SPLIT_M = 100
SKI_MIN_DROP_M = 30          # a descent smaller than this is a dip on a run or a flat bit, not a run of its own
SKI_TURN_M = 15              # hysteresis: the altitude has to turn by this much before a run or a climb counts as over (GPS altitude wanders)
TOUR_MIN_M = 30              # a ski tour's climb or descent is at least this, and the altitude has to turn by this much to end one
TOUR_MOVING_MPS = 0.3        # slower than this is standing: skins on or off, lunch. Lower than on a run, as a steep climb on skins is slow
_MOVING_MPS = {'foot': 0.3, 'swim': 0.1, 'nordic': 0.3}
_MIN_PACE_MPS = {'foot': 0.5, 'swim': 0.2}    # slower than this is standing about: left off the pace chart, which would otherwise be all spike


def view(sport):
    if sports.is_ride(sport):
        return 'ride'
    s = ''.join(c for c in (sport or '').lower() if c.isalpha())
    if sports.stat_group(sport) == 'foot':
        return 'foot'
    if 'swim' in s:
        return 'swim'
    if 'backcountry' in s and 'ski' in s:
        return 'tour'
    if 'ski' in s and ('nordic' in s or 'crosscountry' in s):
        return 'nordic'
    if s in _DOWNHILL or 'alpine' in s or 'snowboard' in s:
        return 'ski'
    if sports.on_water(sport) or 'kite' in s:
        return 'water'
    return 'other'


def _data(streams, key):
    return ((streams or {}).get(key) or {}).get('data') or []


def track_places(coords, streams):
    """The place in the streams of each point of coords, the track on the map: its own place for the latlng stream's. For a track from the summary
    polyline, which has no streams of its own, the place as far along as the point is, by distance where there is one (static/js/activity.js,
    chartToCoord)."""
    if _data(streams, 'latlng') or not coords:
        return list(range(len(coords)))
    from services.segments import _haversine
    far = [0.0]
    for a, b in zip(coords, coords[1:]):
        far.append(far[-1] + _haversine(a[0], a[1], b[0], b[1]))
    n = max((len(_data(streams, k)) for k in ('distance', 'time', 'altitude', 'velocity_smooth', 'heartrate', 'watts')), default=0)
    if not n or not far[-1]:
        return [0] * len(coords)
    dist = []
    for d in _data(streams, 'distance'):                      # a gap keeps the distance before it, so that the list never falls
        dist.append(max(d or 0, dist[-1] if dist else 0))
    if dist and dist[-1] > 0:
        return [min(bisect_left(dist, f / far[-1] * dist[-1]), len(dist) - 1) for f in far]
    return [round(f / far[-1] * (n - 1)) for f in far]


def _up_down(alt, time):
    """(the climb, the descent) up to each point, in metres, without the noise in the altitude, as an activity's laps have them (with_climb);
    ([], []) when the heights or the times are not complete."""
    from services.gain_loss import climbed
    from services.parser import heights_without_noise
    if not alt or len(alt) != len(time) or None in alt or None in time:
        return [], []
    smooth = heights_without_noise(alt, time)
    return climbed(smooth), climbed([-a for a in smooth])


MAX_SPLITS = 10_000      # a distance with more is a fault in the file, or of another Headwind: each split is a row of the page


def splits(streams, view_, system=None):
    """[{n, dist_m, secs, mps, up_m, down_m, hr}] per mile or km (per 100 m swimming), from the distance and time streams. The last split
    is the part left over, shown when it's at least a tenth of one. [] when the streams don't have both."""
    dist, time = _data(streams, 'distance'), _data(streams, 'time')
    n = min(len(dist), len(time))
    if n < 2:
        return []
    unit = SWIM_SPLIT_M if view_ == 'swim' else units.spec(system)['distM']
    alt, hr = _data(streams, 'altitude'), _data(streams, 'heartrate')
    floor = _MOVING_MPS.get(view_, 0.5)
    up, down = _up_down(alt[:n], time[:n])
    out, cur = [], None

    def fresh(start_m):
        return {'start': start_m, 'secs': 0.0, 'up': 0.0, 'down': 0.0, 'hr_sum': 0.0, 'hr_n': 0}

    prev = 0
    while prev < n and dist[prev] is None:
        prev += 1
    if prev >= n or max(d for d in dist[:n] if d is not None) - dist[prev] > MAX_SPLITS * unit:
        return []
    cur = fresh(dist[prev])
    for i in range(prev + 1, n):
        d0, d1, t0, t1 = dist[prev], dist[i], time[prev], time[i]
        if d1 is None or t1 is None or t0 is None:
            continue
        dd, dt = d1 - d0, t1 - t0
        moving = dt if dt > 0 and dd / dt >= floor else 0      # a stop, or a gap the device paused over, isn't moving time
        cur['secs'] += moving
        if up:
            cur['up'] += up[i] - up[prev]
            cur['down'] += down[i] - down[prev]
        if i < len(hr) and hr[i]:
            cur['hr_sum'] += hr[i]; cur['hr_n'] += 1
        while d1 - cur['start'] >= unit:                   # crossed a split line: the time for the metres past it goes to the next split
            carry = min(cur['secs'], moving * (d1 - cur['start'] - unit) / dd) if dd > 0 else 0
            cur['secs'] -= carry
            out.append(_split_row(len(out) + 1, unit, cur))
            cur = fresh(cur['start'] + unit)
            cur['secs'] = carry
        prev = i
    left = dist[prev] - cur['start'] if dist[prev] is not None else 0
    if left >= unit / 10:
        out.append(_split_row(len(out) + 1, left, cur))
    return out


def _split_row(n, dist_m, cur):
    secs = cur['secs']
    return {'n': n, 'dist_m': round(dist_m, 1), 'secs': round(secs), 'mps': dist_m / secs if secs > 0 else None,
            'up_m': round(cur['up'], 1), 'down_m': round(cur['down'], 1), 'hr': round(cur['hr_sum'] / cur['hr_n']) if cur['hr_n'] else None}


def pace_series(streams, view_, system=None, window_s=30, points=300):
    """{'values': seconds per mile / km (per 100 m swimming), 'idx': each point's place in the streams, and where each is along it (axes())}
    for the pace chart, from a speed averaged over about window_s seconds. None for a gap (standing still). None when the streams have no distance
    and time."""
    dist, time = _data(streams, 'distance'), _data(streams, 'time')
    n = min(len(dist), len(time))
    if n < 2:
        return None
    unit = SWIM_SPLIT_M if view_ == 'swim' else units.spec(system)['distM']
    slow = _MIN_PACE_MPS.get(view_, 0.5)
    step = max(1, n // points)
    values, idx, j = [], [], 0
    for i in range(0, n, step):
        if dist[i] is None or time[i] is None:
            continue
        while j < i and (time[j] is None or dist[j] is None or time[i] - time[j] > window_s):
            j += 1
        dt = time[i] - time[j] if j < i else 0
        mps = (dist[i] - dist[j]) / dt if dt > 0 else None
        values.append(round(unit / mps) if mps and mps >= slow else None)
        idx.append(i)
    return dict(axes(streams, idx, system), values=values, idx=idx) if any(v for v in values) else None


def speed_series(streams, system=None, window_s=10, points=300):
    """{'values': speed in mph or km/h, 'idx': each point's place in the streams, and where each is along it (axes())} from the distance and time
    streams, for an activity with no speed stream (a GPX from Strava has none). None without distance and time."""
    dist, time = _data(streams, 'distance'), _data(streams, 'time')
    n = min(len(dist), len(time))
    if n < 2:
        return None
    step = max(1, n // points)
    values, idx, j = [], [], 0
    for i in range(0, n, step):
        if dist[i] is None or time[i] is None:
            continue
        while j < i and (time[j] is None or dist[j] is None or time[i] - time[j] > window_s):
            j += 1
        dt = time[i] - time[j] if j < i else 0
        values.append(round(units.speed((dist[i] - dist[j]) / dt, system), 1) if dt > 0 else 0)
        idx.append(i)
    return dict(axes(streams, idx, system), values=values, idx=idx) if any(values) else None


SAME_CLIMB = 0.1        # elevation_loss: a way of counting that gives a climb this close to the saved one (a share of it) is the way it was counted
PAUSE_S = 30            # a jump in the time stream at least this long, while hardly moving, is a stop: the device paused, or barely recorded
PAUSE_MPS = 0.3


def chart_axes(streams):
    """What the activity's charts can be drawn against: 'distance' when it has a distance stream that goes somewhere, 'time' when it has a
    time stream. The first is the default; with only one (a pool swim or an indoor session has no distance) the page offers no choice."""
    out = []
    if any(_data(streams, 'distance')):
        out.append('distance')
    if sum(1 for t in _data(streams, 'time') if t is not None) >= 2:
        out.append('time')
    return out


def axes(streams, idx, system=None, places=2):
    """Where each chart point (idx: its place in the streams) is on each x-axis: {'dist': along the activity in the rider's unit, 'secs':
    seconds since the start, 'labels': the distance, or the time without one (else the place itself)}. 'dist' or 'secs' is None when the
    activity has no such stream, and a point the stream has nothing for is None."""
    have = chart_axes(streams)
    dist, time = _data(streams, 'distance'), _data(streams, 'time')
    t0 = next((t for t in time if t is not None), 0)
    d = [round(units.dist(dist[i], system), places) if i < len(dist) and dist[i] is not None else None for i in idx] if 'distance' in have else None
    t = [round(time[i] - t0) if i < len(time) and time[i] is not None else None for i in idx] if 'time' in have else None
    return {'dist': d, 'secs': t, 'labels': d if d is not None else t if t is not None else list(idx)}


def pause_points(streams):
    """[(the last point before it, the first after it), ...]: the places in the streams of each stop that pauses() describes."""
    dist, time = _data(streams, 'distance'), _data(streams, 'time')
    out, prev = [], None
    for i, t in enumerate(time):
        if t is None:
            continue
        if prev is not None and t - time[prev] >= PAUSE_S:
            d0 = dist[prev] if prev < len(dist) else None
            d1 = dist[i] if i < len(dist) else None
            if d0 is None or d1 is None or (d1 - d0) / (t - time[prev]) < PAUSE_MPS:
                out.append((prev, i))
        prev = i
    return out


def pauses(streams):
    """[[from, to], ...] seconds since the start: each stop the time stream jumps over (PAUSE_S or more with under PAUSE_MPS covered), which
    the charts leave a gap for when drawn against time. A stop the device went on recording through isn't one: it shows as itself."""
    time = _data(streams, 'time')
    t0 = next((t for t in time if t is not None), 0)
    return [[round(time[lo] - t0), round(time[hi] - t0)] for lo, hi in pause_points(streams)]


def load_laps(laps_json, elapsed=None):
    """Activity.laps as a dict, or None. elapsed: the activity's elapsed time, to leave out a lap after its end (parser.without_repeat)."""
    from services.parser import without_repeat
    try:
        d = json.loads(laps_json) if laps_json else None
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    return dict(d, laps=without_repeat(d['laps'], elapsed)) if d.get('laps') else d


def elevation_loss(streams, gain):
    """The metres down, without the noise in the altitude, counted the way that the activity's climb (gain) was: a file from the apps, another GPX
    and a device each count it differently, and a loop must not go down much more than it went up. Where no way gives that climb (an uplift
    day, whose lifts are left out of it, or no climb at all), the way of a file without one (parser.missing_climb). 0 with no altitude."""
    from gpxpy.geo import calculate_uphill_downhill
    from services.gain_loss import gain_loss
    from services.parser import _gain_smoothed, heights_without_noise
    alt, time = _data(streams, 'altitude'), _data(streams, 'time')
    if len(time) == len(alt) and None not in time:
        pairs = [(a, t) for a, t in zip(alt, time) if a is not None]
        alt = [a for a, _ in pairs]
        smooth = heights_without_noise(alt, [t for _, t in pairs])
    else:
        alt = smooth = [a for a in alt if a is not None]
    if len(alt) < 2:
        return 0
    usual = gain_loss(smooth)
    if not gain:
        return usual[1]
    ways = [usual, (_gain_smoothed(alt), _gain_smoothed(alt[::-1])), calculate_uphill_downhill(alt)]
    up, down = min(ways, key=lambda w: abs(w[0] - gain))
    return down if abs(up - gain) <= SAME_CLIMB * gain else usual[1]


STROKES = {'freestyle': 'Freestyle', 'backstroke': 'Backstroke', 'breaststroke': 'Breaststroke', 'butterfly': 'Butterfly', 'drill': 'Drill',
           'mixed': 'Mixed', 'im': 'IM'}


def pool(laps):
    """A pool swim's lengths: {'pool_m', 'pool_unit', 'lengths', 'secs', 'rest_secs', 'strokes', 'swolf', 'by_stroke': [(stroke, lengths)],
    'sets': [{n, lengths, dist_m, secs, mps, stroke, strokes_per_length, swolf, rest_after}]}. A set is the lengths swum between two rests.
    SWOLF is a length's seconds plus its strokes (lower is better). None without lengths."""
    lengths = (laps or {}).get('lengths') or []
    pool_m = (laps or {}).get('pool_m')
    active = [x for x in lengths if x.get('active')]
    if not active or not pool_m:
        return None
    sets, cur = [], []
    def close(rest):
        if cur:
            secs = sum(x.get('secs') or 0 for x in cur)
            with_strokes = [x for x in cur if x.get('strokes')]
            kinds = {x.get('stroke') for x in cur if x.get('stroke')}
            spl = sum(x['strokes'] for x in with_strokes) / len(with_strokes) if with_strokes else None
            sets.append({'n': len(sets) + 1, 'lengths': len(cur), 'dist_m': len(cur) * pool_m, 'secs': round(secs),
                         'mps': len(cur) * pool_m / secs if secs else None,
                         'stroke': STROKES.get(kinds.pop(), None) if len(kinds) == 1 else ('Mixed' if kinds else None),
                         'strokes_per_length': round(spl, 1) if spl else None,
                         'swolf': round(secs / len(cur) + spl) if spl else None, 'rest_after': round(rest) if rest else 0})
    for x in lengths:
        if x.get('active'):
            cur.append(x)
        else:
            close(x.get('secs') or 0)
            cur = []
    close(0)
    by = {}
    for x in active:
        k = STROKES.get(x.get('stroke'), 'Unknown')
        by[k] = by.get(k, 0) + 1
    secs = sum(x.get('secs') or 0 for x in active)
    with_strokes = [x for x in active if x.get('strokes')]
    strokes = sum(x['strokes'] for x in with_strokes)
    return {'pool_m': pool_m, 'pool_unit': laps.get('pool_unit') or 'm', 'lengths': len(active), 'dist_m': len(active) * pool_m,
            'secs': round(secs), 'rest_secs': round(sum(x.get('secs') or 0 for x in lengths if not x.get('active'))),
            'strokes': int(strokes) if strokes else None,
            'swolf': round(sum((x.get('secs') or 0) + x['strokes'] for x in with_strokes) / len(with_strokes)) if with_strokes else None,
            'by_stroke': sorted(by.items(), key=lambda kv: -kv[1]), 'sets': sets}


def device_laps(laps):
    """The device's laps (two or more), as stored: [{n, t, secs, dist, mps, hr, maxHr, cad, watts, up, down, strokes, stroke}]."""
    rows = (laps or {}).get('laps') or []
    if len(rows) < 2:
        return []
    out = []
    for i, x in enumerate(rows):
        mps = x.get('mps') or (x['dist'] / x['secs'] if x.get('dist') and x.get('secs') else None)
        out.append(dict(x, n=i + 1, mps=mps, stroke=STROKES.get(x.get('stroke'), x.get('stroke'))))
    return out


def with_climb(laps, streams, sport):
    """(device_laps' laps, True) with the climb of the track in each, where the file gives none: Zwift writes 0 for every lap, and a TCX or GPX
    file has no climb for a lap. (the laps as they are, False) where the device gave one for any lap, as its 0 for a flat one is then right,
    and where the track can't tell or climbs too little (parser.climb_heights, TRACK_CLIMB_MIN_M). A lap runs from its start to the next
    one's, the last to the end."""
    from services.gain_loss import climbed
    from services.parser import TRACK_CLIMB_MIN_M, climb_heights
    starts = [x.get('t') for x in laps]
    if not laps or any(x.get('up') for x in laps) or None in starts or starts != sorted(starts):
        return laps, False
    heights = climb_heights(streams, sport)
    if not heights:
        return laps, False
    so_far = climbed(heights)
    if so_far[-1] < TRACK_CLIMB_MIN_M:
        return laps, False
    time = _data(streams, 'time')
    at = [so_far[min(bisect_left(time, s), len(time) - 1)] for s in starts] + [so_far[-1]]
    return [dict(x, up=round(at[i + 1] - at[i], 1)) for i, x in enumerate(laps)], True


def _auto_laps(laps, unit_m):
    """True when every lap but the last is the split distance, within 1%: a device's auto-lap, not laps pressed by hand."""
    return all(abs((x.get('dist') or 0) - unit_m) <= unit_m / 100 for x in laps[:-1])


def _smooth(vals, half=5):
    """A running mean over 2*half+1 points, skipping gaps: GPS altitude jitters by metres from one second to the next."""
    out, n = [], len(vals)
    for i in range(n):
        w = [v for v in vals[max(0, i - half):i + half + 1] if v is not None]
        out.append(sum(w) / len(w) if w else None)
    return out


def _moving_secs(time, dist, lo, hi, floor=1.0):
    total = 0
    for i in range(lo + 1, hi + 1):
        if None in (time[i], time[i - 1], dist[i], dist[i - 1]):
            continue
        dt = time[i] - time[i - 1]
        if dt > 0 and (dist[i] - dist[i - 1]) / dt >= floor:
            total += dt
    return total


def _turns(a, idx, turn_m):
    """The turning points of a smoothed altitude: places in it, from the first of idx (the points with an altitude and a time) through each high
    and low to the last. The altitude has to turn by turn_m before one counts."""
    turns, direction = [idx[0]], 0
    hi = lo = ext = idx[0]
    for i in idx[1:]:
        if direction == 0:                                           # not yet moving either way: wait for the first turn
            hi = i if a[i] > a[hi] else hi
            lo = i if a[i] < a[lo] else lo
            if a[hi] - a[i] >= turn_m:
                direction, ext = -1, i
                if hi != idx[0]:
                    turns.append(hi)
            elif a[i] - a[lo] >= turn_m:
                direction, ext = 1, i
                if lo != idx[0]:
                    turns.append(lo)
        elif direction > 0:                                          # climbing: ext is the highest point so far
            if a[i] > a[ext]:
                ext = i
            elif a[ext] - a[i] >= turn_m:
                turns.append(ext)
                direction, ext = -1, i
        else:                                                        # descending: ext is the lowest point so far
            if a[i] < a[ext]:
                ext = i
            elif a[i] - a[ext] >= turn_m:
                turns.append(ext)
                direction, ext = 1, i
    if ext != turns[-1]:
        turns.append(ext)
    return turns


def ski_runs(streams):
    """A downhill ski day split into runs and the climbs between them: {'runs': [{n, t, secs (moving), drop_m, dist_m, top_mps, mps}], 'run_secs',
    'lift_secs', 'drop_m', 'longest_m', 'top_mps'}. A run is a descent of at least SKI_MIN_DROP_M; the altitude has to turn by SKI_TURN_M before a
    run or a climb ends, so a short rise mid-run doesn't split it. None without altitude and time, or with no run."""
    alt, time, dist = _data(streams, 'altitude'), _data(streams, 'time'), _data(streams, 'distance')
    n = min(len(alt), len(time))
    if n < 10:
        return None
    vel = _data(streams, 'velocity_smooth')
    a = _smooth(alt[:n])
    idx = [i for i in range(n) if a[i] is not None and time[i] is not None]
    if len(idx) < 10:
        return None
    turns = _turns(a, idx, SKI_TURN_M)
    runs, lift_secs = [], 0
    for lo, hi in zip(turns, turns[1:]):
        secs = time[hi] - time[lo]
        drop = a[lo] - a[hi]
        if drop >= SKI_MIN_DROP_M:
            d = (dist[hi] - dist[lo]) if hi < len(dist) and lo < len(dist) and dist[hi] is not None and dist[lo] is not None else None
            top = max((v for v in vel[lo:hi + 1] if v is not None), default=None) if vel else None
            moving = _moving_secs(time, dist, lo, hi) if d else secs      # a stop on the way down (a lunch, a fall, waiting for friends) isn't skiing
            runs.append({'n': len(runs) + 1, 't': time[lo], 'secs': moving, 'drop_m': round(drop), 'dist_m': d,
                         'top_mps': top, 'mps': d / moving if d and moving else None})
        elif drop < 0:
            lift_secs += secs
    if not runs:
        return None
    return {'runs': runs, 'run_secs': sum(r['secs'] for r in runs), 'lift_secs': lift_secs, 'drop_m': sum(r['drop_m'] for r in runs),
            'longest_m': max((r['dist_m'] or 0) for r in runs), 'top_mps': max((r['top_mps'] or 0) for r in runs) or None}


def tour_legs(streams):
    """A ski tour as climbs and descents: {'legs': [{kind ('climb' or 'descent'), n (counted for each kind), t, end, secs (moving), vert_m, dist_m,
    mps, rate (a climb's metres up an hour, moving), top_mps (a descent's), hr}], in order, 'climbs', 'descents' (how many), 'up_m', 'up_secs',
    'rate' (of all the climbs), 'down_m', 'down_secs', 'top_mps'}. A leg is at least TOUR_MIN_M, so a dip on the way up or a rise on the way down
    doesn't split it. None without altitude and time, or with no leg."""
    alt, time, dist = _data(streams, 'altitude'), _data(streams, 'time'), _data(streams, 'distance')
    n = min(len(alt), len(time))
    a = _smooth(alt[:n])
    idx = [i for i in range(n) if a[i] is not None and time[i] is not None]
    if len(idx) < 10:
        return None
    vel, hr = _data(streams, 'velocity_smooth'), _data(streams, 'heartrate')
    turns = _turns(a, idx, TOUR_MIN_M)
    legs, count = [], {'climb': 0, 'descent': 0}
    for lo, hi in zip(turns, turns[1:]):
        vert = a[hi] - a[lo]
        if abs(vert) < TOUR_MIN_M:                                   # the bit before the first turn, or after the last
            continue
        kind = 'climb' if vert > 0 else 'descent'
        count[kind] += 1
        d = dist[hi] - dist[lo] if hi < len(dist) and dist[hi] is not None and dist[lo] is not None else None
        secs = _moving_secs(time, dist, lo, hi, TOUR_MOVING_MPS) if d else time[hi] - time[lo]
        beats = [h for h in hr[lo:hi + 1] if h]
        legs.append({'kind': kind, 'n': count[kind], 't': time[lo], 'end': time[hi], 'secs': secs, 'vert_m': round(abs(vert)), 'dist_m': d,
                     'mps': d / secs if d and secs else None, 'rate': vert / secs * 3600 if kind == 'climb' and secs else None,
                     'top_mps': max((v for v in vel[lo:hi + 1] if v is not None), default=None) if kind == 'descent' else None,
                     'hr': round(sum(beats) / len(beats)) if beats else None})
    if not legs:
        return None
    up, down = [x for x in legs if x['kind'] == 'climb'], [x for x in legs if x['kind'] == 'descent']
    up_m, up_secs = sum(x['vert_m'] for x in up), sum(x['secs'] for x in up)
    return {'legs': legs, 'climbs': len(up), 'descents': len(down), 'up_m': up_m, 'up_secs': up_secs, 'rate': up_m / up_secs * 3600 if up_secs else None,
            'down_m': sum(x['vert_m'] for x in down), 'down_secs': sum(x['secs'] for x in down),
            'top_mps': max((x['top_mps'] or 0 for x in down), default=0) or None}


def running_form(streams, sport):
    """The averages of what the Watch measures about the steps of a run: {'stride_m', 'contact_ms', 'oscillation_cm'}, each None without it.
    None for another sport, or with none of them."""
    if sports.family(sport) != 'run':
        return None
    out = {}
    for name, key, places in (('stride_m', 'strideLength', 2), ('contact_ms', 'groundContact', 0), ('oscillation_cm', 'verticalOscillation', 1)):
        vals = [v for v in _data(streams, key) if v]
        out[name] = round(sum(vals) / len(vals), places) if vals else None
    return out if any(v is not None for v in out.values()) else None


def for_activity(activity, streams, system=None):
    """Everything the activity page adds for the sport: {'view', 'splits', 'best_split', 'pace', 'pool', 'laps', 'lap_climb'
    (the laps' climb is the track's, not the device's), 'ski', 'tour', 'form'}."""
    v = view(activity['sportType'])
    laps = load_laps(activity['laps'] if 'laps' in activity.keys() else None, activity['elapsedTime'] if 'elapsedTime' in activity.keys() else None)
    out = {'view': v, 'splits': [], 'pace': None, 'pool': None, 'laps': device_laps(laps), 'lap_climb': False, 'ski': None, 'tour': None,
           'form': running_form(streams, activity['sportType'])}
    if v == 'foot':
        out['splits'] = splits(streams, v, system)
        out['pace'] = pace_series(streams, v, system)
    elif v == 'swim':
        out['pool'] = pool(laps)
        if not out['pool']:                                   # open water: splits off the GPS (a pool swim's are its sets)
            out['splits'] = splits(streams, v, system)
        out['pace'] = pace_series(streams, v, system)
    elif v == 'ski':
        out['ski'] = ski_runs(streams)
    elif v == 'nordic':
        out['splits'] = splits(streams, v, system)
    elif v == 'tour':
        out['tour'] = tour_legs(streams)
    if out['splits'] and out['laps'] and _auto_laps(out['laps'], out['splits'][0]['dist_m']):
        out['laps'] = []                                      # the watch's lap every km (or mile) says what the splits already do
    out['laps'], out['lap_climb'] = with_climb(out['laps'], streams, activity['sportType'])
    whole = [x for x in out['splits'] if x['mps'] and out['splits'] and x['dist_m'] >= out['splits'][0]['dist_m']]
    out['best_split'] = max(whole, key=lambda x: x['mps']) if len(whole) > 1 else None     # the fastest whole mile or km
    return out
