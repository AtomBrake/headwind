"""Uplift days: a bike park day of chairlift, gondola or van uplifts, or a ski day at a resort, where the climbs were done by the lift, not the
athlete. Marked as one, an activity leaves its lift stretches out of its moving time, distance, climb, average and top speed, calories and segment
efforts, and its page shows it as runs instead.

- climbs(streams, sport): every climb of the track with what it looked like (gain, moving time, vertical speed, cadence, heart rate), each
  `lift` when it went up at a speed no rider or skier climbs at, or with the legs or the heart doing nothing. A short climb mid-trail is never
  one: under MIN_GAIN_M it isn't looked at, and pedalling, power or a heart rate well above the day's on the way down mark one as ridden.
- suggest(found, sport): whether the page offers to count the day as an uplift day.
- apply(db, act_id, spans) / clear(db, act_id): count the day so, with the lift stretches the athlete ticked (start and end seconds into the
  activity, robust to the streams being read again), or put the recorded figures back. The figures are scaled by the share of each that came off
  the lifts on the track (shares()), so a device's or Strava's own figure stays its own: a watch that didn't count the lift's distance loses
  none of it here. The figures from before are kept in Activity.upliftRaw.
- refresh(db, act_id, fresh): after something wrote new figures over an uplift day's (an import accepted, a repair), those become the recorded
  ones and the day is worked out again.
- runs(streams, spans, efforts): the day as runs, for the page: which line each took is found as segment efforts are (services/segments),
  and a run that rode a segment is named after it.
- lift_mask(times, spans) for anything that has to skip the lift stretches (services/segments.match_activity).
- note(db, act_id) / fill(db): whether suggest() offers each ride and ski day, kept in UpliftGuess so the activity lists can find the days that
  might be uplift days (services/activity_filters: uplift=maybe) without reading every track."""
import json
import math
import statistics

from services import sports

MIN_GAIN_M = 60             # a climb smaller than this is a rise on a trail, ridden, never a lift
TURN_M = 10                 # hysteresis: the altitude has to fall this far below a climb's top before the climb is over
MOVING_MPS = 0.5            # slower than this between two points is standing still (a lift queue)
GAP_S = 30                  # points further apart than this: the device lost its fix or paused, as phones in a van do
LIFT_VAM = 1800             # metres an hour up: no rider climbs at this for minutes on end (e-bikes in turbo reach ~1500)
LIFT_VAM_EBIKE = 2000
LIFT_WATTS = 600            # the power it would take a 100 kg rider and bike to climb so fast (an e-bike's motor helps: _EBIKE)
LIFT_WATTS_EBIKE = 900
HR_BELOW = 5                # a climb at LIFT_HR_VAM or faster with the heart rate this far below the descents' went up resting
LIFT_HR_VAM = 900
MASS_KG, CRR = 100, 0.02
NO_FIX_GAIN_M = 100         # a climb this big made while the track hardly moved was a vehicle's
SUGGEST_MIN_LIFTS = 2
SUGGEST_MIN_GAIN_M = 300
SUGGEST_SHARE = 0.4         # of the day's climbing, so a ride with two odd altitude jumps among real climbs isn't offered
RUN_MIN_DROP_M = 30         # a run is a descent of at least this between two lifts
SAME_LINE_SHARE = 0.8       # a run is down another's line when that line is at least this share of its length (_same_line)
SEGMENT_SHARE = 0.5         # a run is a segment's trail when the segment is at least this share of it (_segment_of)
GUESS_VERSION = 1           # how UpliftGuess rows are made: bump it when climbs() or suggest() change, and every guess is made again
_GUESS_BATCH = 50           # activities read at a time while filling: streams are large
COLUMNS = ('distance', 'movingTime', 'totalElevationGain', 'averageSpeed', 'maxSpeed', 'calories', 'caloriesRaw')


def applies(sport):
    """The sports uplift days are for: rides outdoors (a bike park day is often saved as a plain Ride) and downhill snow sports."""
    if sports.is_virtual(sport):
        return False
    if sports.is_ride(sport):
        return True
    s = (sport or '').lower()
    return 'alpine' in s or 'snowboard' in s or s in ('ski', 'downhillski', 'resortski', 'resortskiing')


def is_snow(sport):
    return applies(sport) and not sports.is_ride(sport)


def _data(streams, key):
    v = (streams or {}).get(key)
    return (v.get('data') if isinstance(v, dict) else v) or []


def _hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(h)))


def _smooth(vals, half=5):
    out, n = [], len(vals)
    for i in range(n):
        w = [v for v in vals[max(0, i - half):i + half + 1] if v is not None]
        out.append(sum(w) / len(w) if w else None)
    return out


class _Track:
    """The streams as the detector reads them: time, smoothed altitude, the step along the ground to each point (GPS, else the distance stream)
    and whether the athlete was moving over it."""

    def __init__(self, streams):
        t, alt = _data(streams, 'time'), _data(streams, 'altitude')
        ll, dist = _data(streams, 'latlng'), _data(streams, 'distance')
        n = min(len(t), len(alt))
        if ll and len(ll) >= n:
            self.ll = ll
        else:
            self.ll = None
            if len(dist) < n:
                n = 0
        self.n = n
        self.t = t[:n]
        self.alt = _smooth(alt[:n])
        self.dt = [0] + [(self.t[i] - self.t[i - 1]) if None not in (self.t[i], self.t[i - 1]) else 0 for i in range(1, n)]
        if self.ll:
            self.step = [0.0] + [_hav(self.ll[i - 1], self.ll[i]) if self.ll[i] and self.ll[i - 1] else 0.0 for i in range(1, n)]
        else:
            self.step = [0.0] + [max(0.0, (dist[i] or 0) - (dist[i - 1] or 0)) for i in range(1, n)]
        self.moving = [0 < self.dt[i] <= 60 and self.step[i] / self.dt[i] > MOVING_MPS for i in range(n)]
        self.hr = _data(streams, 'heartrate')[:n]
        self.cad = _data(streams, 'cadence')[:n]
        self.watts = _data(streams, 'watts')[:n]

    def turns(self):
        """(low, high) index pairs of every climb, with TURN_M of hysteresis."""
        a, out, lo, hi, up = self.alt, [], 0, 0, False
        for i in range(1, self.n):
            if a[i] is None:
                continue
            if a[lo] is None:
                lo = i
            if not up:
                if a[i] < a[lo]:
                    lo = i
                elif a[i] - a[lo] >= TURN_M:
                    up, hi = True, i
            else:
                if a[i] > a[hi]:
                    hi = i
                elif a[hi] - a[i] >= TURN_M:
                    out.append((lo, hi))
                    up, lo = False, i
        if up:
            out.append((lo, hi))
        return out


def climbs(streams, sport=None):
    """Every climb of at least MIN_GAIN_M: [{t0, t1 (seconds into the activity), gain_m, secs (moving), dist_m, vam (m an hour, moving),
    mps, lift (bool), why}], in order. `why`: what said it was a lift ('fast', 'power', 'resting', 'no pedalling', 'no fix'), or for one
    that wasn't, None. [] without time and altitude."""
    tr = _Track(streams)
    if tr.n < 10:
        return []
    ebike = sports.is_ebike(sport) if sport else False
    pairs = tr.turns()
    in_climb = set()
    for lo, hi in pairs:
        in_climb.update(range(lo, hi + 1))
    down_hr = [tr.hr[i] for i in range(len(tr.hr)) if tr.moving[i] and i not in in_climb and tr.hr[i]]
    down_hr = statistics.median(down_hr) if down_hr else None
    out = []
    for lo, hi in pairs:
        gain = tr.alt[hi] - tr.alt[lo]
        if gain < MIN_GAIN_M:
            continue
        mv = [i for i in range(lo + 1, hi + 1) if tr.moving[i]]
        secs = sum(tr.dt[i] for i in mv)
        dist = sum(tr.step[i] for i in mv)
        gap_gain = sum(max(0.0, tr.alt[i] - tr.alt[i - 1]) for i in range(lo + 1, hi + 1)
                       if tr.dt[i] > GAP_S and None not in (tr.alt[i], tr.alt[i - 1]))
        c = {'t0': tr.t[lo], 't1': tr.t[hi], 'gain_m': round(gain), 'secs': secs, 'dist_m': round(dist),
             'vam': round(gain / secs * 3600) if secs else None, 'mps': dist / secs if secs else None, 'lift': False, 'why': None}
        path = sum(tr.step[lo + 1:hi + 1])
        c['why'] = _why(tr, mv, secs, dist, gain, gap_gain, path, down_hr, ebike)
        c['lift'] = c['why'] is not None
        out.append(c)
    return out


def _share(vals, idx, test):
    vals = [vals[i] for i in idx if i < len(vals)]
    return sum(1 for v in vals if test(v or 0)) / len(vals) if vals else None


def _why(tr, mv, secs, dist, gain, gap_gain, path, down_hr, ebike):
    pedal = _share(tr.cad, mv, lambda v: v > 20) if tr.cad else None
    power = _share(tr.watts, mv, lambda v: v > 30) if tr.watts else None
    if (pedal is not None and pedal > 0.5) or (power is not None and power > 0.5):
        return None                                  # the legs were turning: ridden, motor or not
    if gain >= NO_FIX_GAIN_M and (gap_gain > gain / 2 or secs < 120 or path < gain * 2.5):
        return 'no fix'          # climbed while the track hardly moved: no fix in a van, or a frozen one, as no ridden climb (over 40%) is
    if secs < 120:
        return None
    vam = gain / secs * 3600
    if vam >= (LIFT_VAM_EBIKE if ebike else LIFT_VAM):
        return 'fast'
    watts = MASS_KG * 9.81 * (gain / secs + CRR * dist / secs)
    if watts >= (LIFT_WATTS_EBIKE if ebike else LIFT_WATTS) and secs >= 180:
        return 'power'
    if down_hr and tr.hr and vam >= LIFT_HR_VAM:
        late = [tr.hr[i] for i in mv[len(mv) // 2:] if i < len(tr.hr) and tr.hr[i]]
        if late and statistics.median(late) <= down_hr - HR_BELOW:
            return 'resting'
    if pedal is not None and pedal < 0.15 and vam >= 500:
        return 'no pedalling'
    return None


def suggest(found, sport=None):
    """True when the climbs look like an uplift day: on snow one lift will do; on a bike SUGGEST_MIN_LIFTS of them, with SUGGEST_MIN_GAIN_M
    between them, that are at least SUGGEST_SHARE of the day's climbing."""
    lifts = [c for c in found if c['lift']]
    if not lifts:
        return False
    if is_snow(sport):
        return True
    up = sum(c['gain_m'] for c in lifts)
    return len(lifts) >= SUGGEST_MIN_LIFTS and up >= SUGGEST_MIN_GAIN_M and up >= SUGGEST_SHARE * sum(c['gain_m'] for c in found)


def load_spans(text):
    """Activity.upliftSpans as [(t0, t1)], [] for none or nonsense."""
    try:
        return [(float(a), float(b)) for a, b in json.loads(text or '[]') if b > a]
    except (TypeError, ValueError):
        return []


def spans_of(db, act_id):
    """The lift stretches of an activity counted as an uplift day, [] for any other."""
    import sqlite3
    try:
        row = db.execute('SELECT uplift, upliftSpans FROM Activity WHERE id=?', [act_id]).fetchone()
    except sqlite3.OperationalError:                   # a database not yet past step 32 (a script on an old copy): none are
        return []
    return load_spans(row[1]) if row and row[0] == 1 else []


def lift_mask(times, spans):
    """[bool] per point: on a lift. A step to a point is the lift's when the point is."""
    if not spans:
        return [False] * len(times)
    return [t is not None and any(a < t <= b for a, b in spans) for t in times]


def overlaps(times, i0, i1, spans):
    """True when points i0..i1 (a segment effort) are partly on a lift."""
    if not spans or not times or i0 >= len(times) or i1 >= len(times) or times[i0] is None or times[i1] is None:
        return False
    return any(times[i0] < b and times[i1] > a for a, b in spans)


def shares(streams, spans):
    """What part of each figure was off the lifts, on the track: {'distance', 'moving', 'climb', 'calories'} each 0..1, and 'max_mps', the
    top speed off them (None without a speed stream). None when the track can't say."""
    t = _data(streams, 'time')
    if len(t) < 2 or not spans:
        return None
    on = lift_mask(t, spans)
    dist = _data(streams, 'distance')
    if len(dist) < len(t):
        ll = _data(streams, 'latlng')
        if len(ll) < len(t):
            return None
        dist, acc = [0.0], 0.0
        for a, b in zip(ll, ll[1:]):
            acc += _hav(a, b) if a and b else 0.0
            dist.append(acc)
    hr = _data(streams, 'heartrate')
    rest = None
    if len(hr) >= len(t):
        beats = sorted(h for h in hr if h)
        rest = beats[len(beats) // 20] - 5 if beats else None
    tot = {'distance': 0.0, 'moving': 0.0, 'calories': 0.0}
    off = dict(tot)
    for i in range(1, len(t)):
        if None in (t[i], t[i - 1], dist[i], dist[i - 1]):
            continue
        dt, dd = t[i] - t[i - 1], max(0.0, dist[i] - dist[i - 1])
        moving = dt > 0 and dd / dt >= 0.3                  # services/parser.MOVING_MPS: as moving times are worked out from a track
        kcal = (max((hr[i] or 0) - rest, 10) if rest is not None else 1) * dt if moving else 0
        for k, v in (('distance', dd), ('moving', dt if moving else 0), ('calories', kcal)):
            tot[k] += v
            if not on[i]:
                off[k] += v
    out = {k: (off[k] / tot[k] if tot[k] else 1.0) for k in tot}
    alt = _smooth(_data(streams, 'altitude')[:len(t)])
    up_all = up_off = 0.0
    low = None
    for i, a in enumerate(alt):                             # the climb counted as services/parser._gain_smoothed counts it, step by step
        if a is None:
            continue
        if low is None or a < low:
            low = a
        elif a - low >= 3.0:
            up_all += a - low
            if not on[i]:
                up_off += a - low
            low = a
    out['climb'] = up_off / up_all if up_all else 1.0
    vel = _data(streams, 'velocity_smooth')
    out['max_mps'] = max((v for v, o in zip(vel, on) if v is not None and not o), default=None) if len(vel) >= len(t) else None
    return out


def _raw(row):
    """The figures as recorded: those from before the day was counted as an uplift day, or the row's own."""
    try:
        kept = json.loads(row['upliftRaw'] or 'null')
    except (TypeError, ValueError):
        kept = None
    return kept if isinstance(kept, dict) else {c: row[c] for c in COLUMNS}


def recorded(row):
    """An activity's figures as recorded (dict of COLUMNS), whether or not it is counted as an uplift day: what an import compares with."""
    return _raw(row) if row['uplift'] == 1 else {c: row[c] for c in COLUMNS}


def _figures(raw, sh):
    out = dict(raw)
    if not sh:
        return out
    for col, key in (('distance', 'distance'), ('movingTime', 'moving'), ('totalElevationGain', 'climb'),
                     ('calories', 'calories'), ('caloriesRaw', 'calories')):
        if raw.get(col) is not None:
            v = raw[col] * sh[key]
            out[col] = int(round(v)) if col == 'movingTime' else round(v, 1)
    if out.get('distance') and out.get('movingTime'):
        out['averageSpeed'] = round(out['distance'] / out['movingTime'], 4)
    if sh.get('max_mps') is not None and raw.get('maxSpeed') is not None and sh['max_mps'] < raw['maxSpeed']:
        out['maxSpeed'] = round(sh['max_mps'], 3)            # the van's 50 km/h on the road up wasn't the athlete's
    return out


def _write(db, act_id, figures, **cols):
    sets = {**{c: figures[c] for c in COLUMNS}, **cols}
    db.execute(f"UPDATE Activity SET {', '.join(f'{k}=?' for k in sets)}, updatedAt=datetime('now') WHERE id=?", [*sets.values(), act_id])


def _derived(db, act_id):
    from services.segments import rescan_activity
    rescan_activity(db, act_id)


def apply(db, act_id, spans):
    """Count an activity as an uplift day, with these lift stretches [(t0, t1)] (seconds into it). An empty list counts it as one with no
    lifts (the athlete unticked them all), which leaves its figures as recorded. Rematches its segments. Does not commit. Returns the new
    figures, or None when there's no such activity."""
    from services import streams as stream_store
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row:
        return None
    raw = recorded(row)
    spans = sorted((float(a), float(b)) for a, b in spans if b > a)
    figures = _figures(raw, shares(stream_store.load(db, act_id), spans))
    _write(db, act_id, figures, uplift=1, upliftSpans=json.dumps(spans), upliftRaw=json.dumps(raw))
    _derived(db, act_id)
    return figures


def clear(db, act_id, said=0, derived=True):
    """Not an uplift day: the recorded figures back, and it is never offered again (uplift 0; `said` None forgets it was ever said, for a sport
    uplift days aren't for). Rematches its segments unless not `derived`. Does not commit."""
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row:
        return
    _write(db, act_id, recorded(row), uplift=said, upliftSpans=None, upliftRaw=None)
    if derived:
        _derived(db, act_id)


def refresh(db, act_id, fresh=None):
    """After new figures were written over an uplift day's (an import's accepted, a moving time put right): `fresh` the columns written, which are
    now the recorded ones; the rest keep theirs. Works the day out again (its streams may be new too). Nothing for any other activity. Does
    not commit."""
    from services import streams as stream_store
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row or row['uplift'] != 1:
        return
    raw = _raw(row)
    for c in (fresh or ()):
        if c in COLUMNS:
            raw[c] = row[c]
    if 'calories' in (fresh or ()) and 'caloriesRaw' not in (fresh or ()):
        raw['caloriesRaw'] = row['caloriesRaw']
    spans = load_spans(row['upliftSpans'])
    _write(db, act_id, _figures(raw, shares(stream_store.load(db, act_id), spans)), upliftRaw=json.dumps(raw))


def runs(streams, spans, efforts=()):
    """The day between its lifts: {'runs': [{n, t, secs (moving), drop_m, dist_m, mps, top_mps, i0, i1, trail, segment, best}], 'lift_secs'
    (on the lifts, from the bottom of each to its top), 'ride_secs' (moving off them), 'drop_m', 'lifts'}. A run is the stretch between two
    lifts (or before the first, after the last) that drops RUN_MIN_DROP_M or more; i0 and i1 are its first and last points in the streams,
    without the standing about at the top and the bottom (what a segment made from it would cover). `trail` and `segment` say which line it
    took (_trails): a segment's name, or a letter shared with the runs down the same line; `best` marks the fastest of a line ridden more than
    once. `efforts`: the activity's segment efforts ({segmentId, name, distanceM, startSecs, elapsedSecs}), for the names. None without a
    track or lifts."""
    t = _data(streams, 'time')
    alt = _smooth(_data(streams, 'altitude')[:len(t)])
    if len(t) < 10 or len(alt) < len(t) or not spans:
        return None
    tr = _Track(streams)
    ll = tr.ll
    vel = _data(streams, 'velocity_smooth')
    on = lift_mask(t, spans)
    pieces, start = [], None
    for i in range(len(t)):
        if not on[i] and start is None:
            start = i
        elif on[i] and start is not None:
            pieces.append((start, i - 1))
            start = None
    if start is not None:
        pieces.append((start, len(t) - 1))
    out = []
    for lo, hi in pieces:
        if hi - lo < 2:
            continue
        drop, top = 0.0, None
        for i in range(lo + 1, hi + 1):
            if alt[i] is not None and alt[i - 1] is not None and alt[i] < alt[i - 1]:
                drop += alt[i - 1] - alt[i]
        if drop < RUN_MIN_DROP_M:
            continue
        mv = [i for i in range(lo + 1, hi + 1) if i < tr.n and tr.moving[i]]
        secs = sum(tr.dt[i] for i in mv)
        dist = sum(tr.step[i] for i in mv)
        if len(vel) >= len(t):
            top = max((v for v in vel[lo:hi + 1] if v is not None), default=None)
        i0, i1 = (mv[0] - 1, mv[-1]) if mv else (lo, hi)
        out.append({'n': len(out) + 1, 't': t[lo] - t[0], 'secs': secs, 'drop_m': round(drop), 'dist_m': round(dist),
                    'mps': dist / secs if secs else None, 'top_mps': top, 'i0': i0, 'i1': i1, 'trail': None, 'segment': None,
                    'best': False, '_window': (t[lo], t[hi])})
    if not out:
        return None
    _trails(out, ll, t, efforts)
    lift_secs = sum(b - a for a, b in spans)
    return {'runs': out, 'lift_secs': lift_secs, 'ride_secs': sum(r['secs'] for r in out), 'drop_m': sum(r['drop_m'] for r in out),
            'lifts': len(spans)}


def _run_track(ll, t, r):
    """Run r's points with a place and a time: (latlng, time), as services/segments reads a track."""
    pts = [(p, s) for p, s in zip(ll[r['i0']:r['i1'] + 1], t[r['i0']:r['i1'] + 1])
           if isinstance(p, (list, tuple)) and len(p) >= 2 and None not in (p[0], p[1], s)]
    return [p for p, _ in pts], [s for _, s in pts]


def _run_line(n, pts):
    """A run as services/segments matches a track against a segment: its ends, length and shape. None for one too short to have a line."""
    from services import segments
    shape = segments.clean_polyline([list(p[:2]) for p in pts]) if len(pts) >= 10 else None
    if not shape:
        return None
    return {'id': n, 'startLat': shape[0][0], 'startLng': shape[0][1], 'endLat': shape[-1][0], 'endLng': shape[-1][1], 'sport': 'ride',
            'distanceM': sum(segments._fast_m(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:])), 'elevationGainM': None,
            'polyline': json.dumps(shape)}


def _same_line(track, own, line, pool):
    """Did a run (its _run_track and _run_line) go down this line, another run's, as a ride goes along a segment: services/segments' exact
    matcher, else its close one (each run starts and stops where the lifts put it, never quite where the other did), with the other lines
    between the same ends as its siblings. The line must also be most of the run (SAME_LINE_SHARE of its length), so a run that only shared a
    stretch of it isn't on it."""
    from services import segments
    if line['distanceM'] < SAME_LINE_SHARE * own['distanceM']:
        return False
    streams = {'latlng': {'data': track[0]}, 'time': {'data': track[1]}}
    sib = segments.siblings_of(line, pool)
    return bool(segments.match_segment_efforts(streams, line, sib) or segments.match_segment_close_efforts(streams, line, sib))


def _segment_of(r, efforts):
    """The segment run r rode, when one of its efforts lies in the run and is at least SEGMENT_SHARE of it (the longest such): the run is
    then that trail. None for none."""
    a, b = r.pop('_window')
    best = None
    for e in efforts or ():
        s, secs = e['startSecs'], e['elapsedSecs']
        if s is None or not secs or not e['distanceM'] or e['distanceM'] < SEGMENT_SHARE * (r['dist_m'] or 0):
            continue
        inside = min(b, s + secs) - max(a, s)            # an estimated time (a close match) can run on a little past the run's end
        if inside >= 0.9 * secs and (best is None or e['distanceM'] > best['distanceM']):
            best = e
    return best


def _trails(out, ll, t, efforts=()):
    """Which line each run took. Runs are grouped as services/segments matches rides to a segment (_same_line): each run against the first
    run of each line so far, so two trails off one lift to one bottom station stay apart, and runs down the same one with a different wait
    at the top or ride to the queue are one. A run that rode a segment (_segment_of) takes its name, and so do the others down its line;
    runs on one segment are one line, whatever they did before and after it. A line ridden more than once without a segment gets a letter.
    The fastest run of a line is its `best`: by the segment's time where it has one, else by moving time."""
    lines = []                                          # [(first run's line, [runs])]
    for r in out:
        r['_own'] = _segment_of(r, efforts)
        track = _run_track(ll, t, r) if ll else ([], [])
        line = _run_line(r['n'], track[0])
        hit = None
        if line:
            pool = [ln for ln, _ in lines if ln]
            hit = next((g for g in lines if g[0] and _same_line(track, line, g[0], pool)), None)
        if hit:
            hit[1].append(r)
        else:
            lines.append((line, [r]))                   # a run with no track to compare is a line of its own
    groups = {}
    for k, (_, rs) in enumerate(lines):
        own = [r['_own'] for r in rs if r['_own']]
        common = max(own, key=lambda e: sum(1 for x in own if x['segmentId'] == e['segmentId'])) if own else None
        for r in rs:
            seg = r['_own'] or common
            groups.setdefault(('segment', seg['segmentId']) if seg else ('line', k), []).append((r, seg))
    letter = 0
    for key, rs in sorted(groups.items(), key=lambda kv: kv[1][0][0]['n']):
        if key[0] == 'segment':
            for r, seg in rs:
                r['trail'], r['segment'] = seg['name'], seg['segmentId']
        elif len(rs) > 1:
            name = chr(ord('A') + letter) if letter < 26 else str(letter + 1)
            letter += 1
            for r, _ in rs:
                r['trail'] = name
        if len(rs) < 2:
            continue
        if key[0] == 'segment':                         # the segment's own times, where the run has one
            timed = [(r['_own']['elapsedSecs'], r) for r, _ in rs if r['_own'] and r['_own']['segmentId'] == key[1]]
        else:
            timed = [(r['secs'], r) for r, _ in rs if r['secs']]
        if timed:
            min(timed, key=lambda x: x[0])[1]['best'] = True
    for r in out:
        r.pop('_own', None)


def page(db, activity, streams):
    """What the activity page's uplift card needs, or None for a sport it isn't for or a track it can't read: {'state' (None never said, 1, 0),
    'suggest', 'climbs' (each with `ticked`: counted as a lift now), 'runs' (runs() for an uplift day, its runs named after the segments
    they rode), 'raw' (the recorded figures, on one)}."""
    if not applies(activity['sportType']) or not streams:
        return None
    found = climbs(streams, activity['sportType'])
    state = activity['uplift'] if 'uplift' in activity.keys() else None
    spans = load_spans(activity['upliftSpans']) if state == 1 else []
    for c in found:
        c['ticked'] = any(a <= c['t0'] + 1 and c['t1'] - 1 <= b for a, b in spans) if state == 1 else c['lift']
    if not found and state != 1:
        return None
    return {'state': state, 'suggest': state is None and suggest(found, activity['sportType']), 'climbs': found,
            'runs': runs(streams, spans, efforts(db, activity['id'])) if state == 1 else None, 'raw': _raw(activity) if state == 1 else None}


def efforts(db, act_id):
    """An activity's segment efforts, as runs() names its runs after them: [{segmentId, name, distanceM, startSecs, elapsedSecs}]."""
    import sqlite3
    try:
        return [dict(segmentId=r[0], name=r[1], distanceM=r[2], startSecs=r[3], elapsedSecs=r[4]) for r in db.execute(
            'SELECT e.segmentId, s.name, s.distanceM, e.startSecs, e.elapsedSecs FROM SegmentEffort e JOIN Segment s ON s.id = e.segmentId '
            'WHERE e.activityId = ? ORDER BY e.startSecs', [act_id])]
    except sqlite3.OperationalError:                   # a bare test database with no segment tables
        return []


# ---------- which activities might be uplift days, for the activity lists ----------

def ensure_schema(db):
    """UpliftGuess: whether suggest() offers an activity, one row per ride or ski day it has been worked out for. Triggers drop a row when its
    activity's streams change, it is deleted or given a new id, so it is never stale; one whose sport has changed since doesn't count (the
    filter compares `sport`). Made after the Activity table's last rebuild (database._every_start), as its triggers are on it. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS UpliftGuess (
        activityId TEXT PRIMARY KEY,
        sport      TEXT,                    -- the activity's sportType when it was worked out
        suggest    INTEGER NOT NULL,        -- 1: the activity page offers "An uplift day?"
        version    INTEGER                  -- GUESS_VERSION when it was made
    )''')
    db.execute('DELETE FROM UpliftGuess WHERE version IS NOT ?', [GUESS_VERSION])
    db.execute('''CREATE TRIGGER IF NOT EXISTS UpliftGuess_insert AFTER INSERT ON Activity
                  BEGIN DELETE FROM UpliftGuess WHERE activityId = NEW.id; END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS UpliftGuess_id AFTER UPDATE OF id ON Activity
                  BEGIN DELETE FROM UpliftGuess WHERE activityId = OLD.id; END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS UpliftGuess_delete AFTER DELETE ON Activity
                  BEGIN DELETE FROM UpliftGuess WHERE activityId = OLD.id; END''')
    for op, row in (('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS UpliftGuess_streams_{op.lower()} AFTER {op} ON ActivityStream
                       BEGIN DELETE FROM UpliftGuess WHERE activityId = {row}.activityId; END''')


def maybe_sql(alias='a'):
    """SQL true for an activity that might be an uplift day: the activity page would offer it, and the athlete hasn't said either way."""
    return (f'{alias}.uplift IS NULL AND EXISTS (SELECT 1 FROM UpliftGuess g WHERE g.activityId = {alias}.id AND g.suggest = 1 '
            f'AND g.sport IS {alias}.sportType)')


def pending(db, rider_id=None):
    """How many of the rider's activities (everyone's with None) might be uplift days and haven't been answered: the dashboard's "Uplift days to
    check". Only the guesses made so far count (fill: the start-up pass and imports make them)."""
    import sqlite3
    try:
        return db.execute(f'SELECT COUNT(*) FROM Activity a WHERE {maybe_sql("a")}' + (' AND a.riderId = ?' if rider_id is not None else ''),
                          [rider_id] if rider_id is not None else []).fetchone()[0]
    except sqlite3.OperationalError:                   # a bare database with no UpliftGuess table yet
        return 0


_GUESS_INSERT = 'INSERT OR REPLACE INTO UpliftGuess (activityId, sport, suggest, version) VALUES (?,?,?,?)'


def _guess(act_id, sport, streams):
    if isinstance(streams, (str, bytes)):
        try:
            streams = json.loads(streams or '{}')
        except ValueError:
            streams = {}
    try:
        found = climbs(streams if isinstance(streams, dict) else {}, sport)
    except (TypeError, ValueError, IndexError, ZeroDivisionError):     # a track too odd to read is no uplift day
        found = []
    return [act_id, sport, int(suggest(found, sport)), GUESS_VERSION]


def _todo(db):
    """The ids of the rides and ski days with no guess for their sport as it is now, newest first."""
    rows = db.execute('SELECT a.id, a.sportType FROM Activity a LEFT JOIN UpliftGuess g ON g.activityId = a.id '
                      'WHERE g.activityId IS NULL OR g.sport IS NOT a.sportType ORDER BY a.startDateLocal DESC').fetchall()
    return [r[0] for r in rows if applies(r[1])]


def missing(db):
    """How many rides and ski days have no guess yet."""
    return len(_todo(db))


def note(db, act_id):
    """Work out whether a new activity might be an uplift day (services/ingest.after_ride_added). Nothing for a sport uplift days aren't for.
    Does not commit."""
    from services import streams as stream_store
    row = db.execute(f'SELECT id, sportType, {stream_store.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
    if row and applies(row[1]):
        db.execute(_GUESS_INSERT, _guess(row[0], row[1], row[2]))


def fill(db, on_batch=None, seconds=None):
    """Work out the guesses missing, newest activities first, reading each one's streams once (about 6 ms a ride). Returns how many are still
    missing: 0 unless `seconds` ran out first (a page that can't wait for every one). on_batch(done, total) before each batch's commit (the Tasks
    page's progress). Each batch is worked out before anything is written, so the write lock is held only for the inserts. Commits."""
    import time
    from services.streams import sql as streams_sql
    todo = _todo(db)
    stop = time.monotonic() + seconds if seconds is not None else None
    for i in range(0, len(todo), _GUESS_BATCH):
        if stop is not None and time.monotonic() >= stop:
            return len(todo) - i
        ids = todo[i:i + _GUESS_BATCH]
        rows = [_guess(aid, sport, streams) for aid, sport, streams in
                db.execute(f"SELECT id, sportType, {streams_sql()} FROM Activity WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()]
        db.executemany(_GUESS_INSERT, rows)
        if on_batch:
            on_batch(i + len(ids), len(todo))
        db.commit()
    db.execute('DELETE FROM UpliftGuess WHERE activityId IN (SELECT g.activityId FROM UpliftGuess g JOIN Activity a ON a.id = g.activityId '
               'WHERE g.sport IS NOT a.sportType)')            # changed to a sport uplift days aren't for: _todo never makes these again
    db.commit()
    return 0
