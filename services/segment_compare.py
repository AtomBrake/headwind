"""One effort on a segment, looked at closely: where the athlete stopped, and where they were ahead of or behind another effort, their own or a
friend's. For its page (routes/segments.effort) and the phone apps (GET /api/v1/segments/<id>/efforts/<effort>).

Two recordings never have the same points, and each device measures its own distance. So each track is laid along the segment's line (_along),
and everything is given at the same places on it (grid_m): the seconds since the start, the speed, the heart rate and the power. The gap between
two efforts at a place is the difference of their seconds there.

Nothing of a friend's track is drawn: only the segment's own line, the places on it and their stops. Their Headwind takes the positions in their
privacy zones out before it sends a track (services/privacy_zones.py), which leaves a jump in it, and so does a recording that was paused on the
move. Nothing is known in such a jump (_jumps), so there are no figures there rather than a straight line across it, and it isn't a stop."""
from bisect import bisect_left
from datetime import date
from math import cos, radians, sqrt

from services import segments, sports
from services import streams as _streams
from services.dates import day_month_year

CELLS = (20, 300)       # the grid: a place every 10 m, but at least and at most this many steps
CELL_M = 10
OFF_M = segments.CLOSE_TOL_M            # further than this from the line, the track says nothing about how far along the athlete is
BACK_ON = 0.8           # a track that gets less than this far along the line wasn't followed along it
JUMP_S, JUMP_M = 15, 100    # a step this long in both time and distance is a jump
SECTION = 0.1           # where the most was gained or lost: the stretch of this share of the segment
MIN_CHANGE_S = 1        # ... when it is at least this much
MAX_CHOICES = 100       # efforts to compare with, besides the PRs: the newest


def _data(streams, name, n):
    """A stream's values when it is in step with the track (of n points), else None."""
    d = (streams.get(name) or {}).get('data') if isinstance(streams.get(name), dict) else None
    return d if isinstance(d, list) and len(d) >= n else None


def _jumps(points, times, dist, i0, i1):
    """{j: metres} for the steps j -> j + 1 that are jumps, by the line between the two points or by the device's own distance: in and out of a
    zone at nearly the same place is a short line."""
    out = {}
    for j in range(i0, i1):
        if times[j + 1] - times[j] < JUMP_S:
            continue
        m = segments._fast_m(*points[j][:2], *points[j + 1][:2])
        if dist and isinstance(dist[j], (int, float)) and isinstance(dist[j + 1], (int, float)):
            m = max(m, dist[j + 1] - dist[j])
        if m >= JUMP_M:
            out[j] = m
    return out


def _along(points, i0, i1, shape, cum, jumps, exact):
    """Metres along the line for each point from i0 to i1, never going back; None when the track can't be followed along it. Each point is looked
    for only a little further than the athlete can have got since the last, and nearer to where they should be first: so the way back of an
    out-and-back, or the next turn of a hairpin, isn't taken for this one. Off the line, the place stays until the track is back on it."""
    length = cum[-1]

    def nearest(p, lo, hi, want):
        kx, ky = 111_195 * cos(radians(p[0])), 111_195
        best = None
        k = max(0, bisect_left(cum, lo) - 1)
        while k < len(shape) - 1 and cum[k] <= hi:
            a, b = shape[k], shape[k + 1]
            ax, ay, dx, dy = (a[1] - p[1]) * kx, (a[0] - p[0]) * ky, (b[1] - a[1]) * kx, (b[0] - a[0]) * ky
            sq = dx * dx + dy * dy
            size = cum[k + 1] - cum[k]
            t = 0.0 if not sq else max(0.0, min(1.0, -(ax * dx + ay * dy) / sq))
            if size:                                            # only the part between lo and hi
                t = max((lo - cum[k]) / size, min((hi - cum[k]) / size, t))
            off = sqrt((ax + t * dx) ** 2 + (ay + t * dy) ** 2)
            at = cum[k] + t * size
            cost = off + (min(10, 0.15 * abs(at - want)) if want is not None else 0)
            if best is None or cost < best[0]:
                best = (cost, off, at)
            k += 1
        return best

    cur = 0.0 if exact else nearest(points[i0], 0, length * (1 - segments.CLOSE_COVER), None)[2]
    out, gone = [cur], 0.0
    for j in range(i0, i1):
        gone += jumps.get(j) or segments._fast_m(*points[j][:2], *points[j + 1][:2])
        got = nearest(points[j + 1], cur, min(length, cur + 2 * gone + 25), cur + gone)
        if got and got[1] <= OFF_M:
            cur, gone = max(cur, got[2]), 0.0
        out.append(cur)
    if cur < BACK_ON * length:
        return None
    if exact:
        out[-1] = length
    return out


def _secs_at(along, times, i0, jumps, grid):
    """Seconds since the effort's start at each place of the grid: when the athlete first got there. None before the track starts, after it ends
    and in a jump."""
    out, g = [None] * len(grid), 0
    while g < len(grid) and grid[g] < along[0]:
        g += 1
    if g < len(grid) and grid[g] == along[0]:
        out[g], g = 0.0, g + 1
    for k in range(len(along) - 1):
        a, b = along[k], along[k + 1]
        t0, t1 = times[i0 + k] - times[i0], times[i0 + k + 1] - times[i0]
        while g < len(grid) and grid[g] <= b:
            if (i0 + k) not in jumps:
                out[g] = t0 + (t1 - t0) * (grid[g] - a) / (b - a)
            g += 1
    return out


def _values(data, times, i0, i1, secs, reach, zero):
    """A sensor's average around each place of the grid, or None without a reading anywhere. zero: whether 0 is a reading (power)."""
    if not data:
        return None
    out, lo = [], i0
    for g, s in enumerate(secs):
        if s is None:
            out.append(None)
            continue
        a = next((x for x in secs[max(0, g - reach):g + 1] if x is not None), s)
        b = next((x for x in reversed(secs[g:g + reach + 1]) if x is not None), s)
        while lo < i1 and times[lo] - times[i0] < a:
            lo += 1
        got, j = [], lo
        while j <= i1 and (times[j] - times[i0] <= b or j == lo):
            if isinstance(data[j], (int, float)) and (data[j] > 0 or zero and data[j] == 0):
                got.append(data[j])
            j += 1
        out.append(round(sum(got) / len(got)) if got else None)
    return out if any(v is not None for v in out) else None


def _speeds(secs, grid, reach):
    """Metres a second around each place of the grid, along the line."""
    out = []
    for g, s in enumerate(secs):
        a = next((i for i in range(max(0, g - reach), g) if secs[i] is not None), g)
        b = next((i for i in range(min(len(grid) - 1, g + reach), g, -1) if secs[i] is not None), g)
        known = s is not None and all(secs[i] is not None for i in range(a, b + 1))
        out.append(round((grid[b] - grid[a]) / (secs[b] - secs[a]), 2) if known and b > a and secs[b] > secs[a] else None)
    return out


def _mean(data, i0, i1, zero):
    got = [v for v in data[i0:i1 + 1] if isinstance(v, (int, float)) and (v > 0 or zero and v == 0)] if data else []
    return round(sum(got) / len(got)) if got else None


def _analyse(db, seg, effort, shape, cum, grid):
    """What the track of one effort says: {stops, stopped_s, secs, speed, hr, power, avg_hr, avg_power_w, jumps}; secs and what follows from it
    is None without a line, or when the track can't be followed along it. None when the effort isn't on its activity's track."""
    row = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [effort['activityId']]).fetchone()
    streams = segments._parsed(row[0]) if row and row[0] else {}
    points, times = segments._track(streams)
    if not points:
        return None
    span = segments.effort_span(points, times, {**{k: seg[k] for k in ('sport', 'distanceM', 'elevationGainM', 'polyline')},
                                                **{k: effort[k] for k in ('startSecs', 'elapsedSecs', 'approx')}})
    if not span:
        return None
    i0, i1 = span
    n = len(points)
    jumps = _jumps(points, times, _data(streams, 'distance', n), i0, i1)
    along = _along(points, i0, i1, shape, cum, jumps, not effort['approx']) if shape else None
    scale = grid[-1] / cum[-1] if along else None               # the line's own length and the segment's distance differ a little
    along = [a * scale for a in along] if along else None
    if along and not effort['approx']:
        along[-1] = grid[-1]
    hr, power = _data(streams, 'heartrate', n), _data(streams, 'watts', n)
    stops = [{'secs': round(s), 'from_s': round(times[a] - times[i0]), 'at_m': round(along[a - i0]) if along else None,
              'point': [round(x, 6) for x in points[a][:2]]}
             for s, a, _b in segments.stops(points, times, i0, i1, segments.seg_sport(seg), skip=jumps)]
    out = {'stops': stops, 'stopped_s': sum(s['secs'] for s in stops), 'jumps': bool(jumps), 'secs': None, 'speed': None, 'hr': None,
           'power': None, 'avg_hr': _mean(hr, i0, i1, False), 'avg_power_w': _mean(power, i0, i1, True)}
    if along:
        if effort['approx']:                                    # its first points can be short of the start: the time runs from where it sets off
            k = next((k for k, m in enumerate(along) if m > along[0]), 1) - 1
            i0, along = i0 + k, along[k:]
        secs = _secs_at(along, times, i0, jumps, grid)
        reach = max(1, round((len(grid) - 1) / 100))
        out.update(secs=[None if s is None else round(s, 1) for s in secs], speed=_speeds(secs, grid, max(reach, 2)),
                   hr=_values(hr, times, i0, i1, secs, reach, False), power=_values(power, times, i0, i1, secs, max(reach, 2), True))
    return out


def _ahead(a, b):
    """Seconds the first effort is ahead of the second at each place (behind: less than 0), from the first place that both have. None where
    either has nothing, and for all of it when they share no place."""
    both = [x is not None and y is not None for x, y in zip(a, b)]
    if not any(both):
        return None
    s = both.index(True)
    return [round((y - b[s]) - (x - a[s]), 1) if ok else None for x, y, ok in zip(a, b, both)]


def _sections(ahead, grid):
    """(gained, lost): the stretch of SECTION of the segment where the gap changed most each way, {from_m, to_m, secs, text ('12 s'), i0, i1}, or
    None."""
    w = max(1, round((len(grid) - 1) * SECTION))
    found = [(ahead[i + w] - ahead[i], i) for i in range(len(grid) - w) if ahead[i] is not None and ahead[i + w] is not None]

    def section(best):
        change, i = best
        return {'from_m': round(grid[i]), 'to_m': round(grid[i + w]), 'secs': round(abs(change)), 'text': _gap(round(abs(change))), 'i0': i, 'i1': i + w}
    top, low = (max(found), min(found)) if found else ((0, 0), (0, 0))
    return section(top) if top[0] >= MIN_CHANGE_S else None, section(low) if low[0] <= -MIN_CHANGE_S else None


def _day(e):
    try:
        return day_month_year(date.fromisoformat((e['activityDate'] or '')[:10]))
    except ValueError:
        return 'no date'


def _who(e, me):
    return 'You' if e['rider_id'] == me else (e['rider_name'] or 'Unknown')


def _clock(s):
    h, m = divmod(int(s), 3600)
    return f'{h}:{m // 60:02d}:{m % 60:02d}' if h else f'{m // 60}:{m % 60:02d}'


def _gap(s):
    """The seconds between two efforts: '12 s', and '1:30' from a minute."""
    return f'{s} s' if s < 60 else _clock(s)


def choices(efforts, effort, me, laps):
    """The efforts to compare this one with, [{id, group, label}]: the PR of each athlete (one for the bike and one for the e-bike), then this
    athlete's other efforts and then the others', newest first."""
    rest = [e for e in efforts if e['id'] != effort['id']]
    newest = sorted((e for e in rest if not e['isPR']), key=lambda e: (e['activityDate'] or '', e['id']), reverse=True)[:MAX_CHOICES]

    def label(e, who):
        lap = f" · lap {laps[e['id']]}" if laps.get(e['id']) else ''
        return (who + ' · ' if who else '') + f"{'≈ ' if e['approx'] else ''}{_clock(e['elapsedSecs'])} · {_day(e)}{lap}" \
            + (' · e-bike' if e['cls'] == 'ebike' else '')
    prs = sorted((e for e in rest if e['isPR']), key=lambda e: (e['rider_id'] != effort['rider_id'], e['elapsedSecs']))
    own = [e for e in newest if e['rider_id'] == effort['rider_id']]
    mine = 'Your other efforts' if effort['rider_id'] == me else f"Other efforts of {effort['rider_name'] or 'Unknown'}"
    return ([{'id': e['id'], 'group': 'PRs', 'label': label(e, 'Your PR' if e['rider_id'] == me else f"PR of {_who(e, me)}")} for e in prs]
            + [{'id': e['id'], 'group': mine, 'label': label(e, None)} for e in own]
            + [{'id': e['id'], 'group': 'Other athletes', 'label': label(e, _who(e, me))} for e in newest if e['rider_id'] != effort['rider_id']])


def _usual(efforts, effort):
    """The effort to compare with when none is asked for: the athlete's PR, else (this is the PR) their next fastest, else the fastest of anyone,
    of the same class (bike or e-bike) first."""
    rest = [e for e in efforts if e['id'] != effort['id']]
    return min(rest, default=None, key=lambda e: (e['rider_id'] != effort['rider_id'], e['cls'] != effort['cls'], not e['isPR'], e['elapsedSecs']))


def _summary(a, b, me):
    """'You finished 12 s behind your PR of 3 Oct 2026.'"""
    d = a['elapsedSecs'] - b['elapsedSecs']
    gap = _gap(abs(d))
    day = _day(b)
    if b['rider_id'] == a['rider_id']:
        other = ('your ' if a['rider_id'] == me else 'their ') + ('PR' if b['isPR'] else 'effort') + f' of {day}'
    else:
        other = f"{'your' if b['rider_id'] == me else 'the'} {'PR' if b['isPR'] else 'effort'} of {day if b['rider_id'] == me else _who(b, me) + ', ' + day}"
    return f"{_who(a, me)} finished {'in the same time as' if not d else gap + (' behind' if d > 0 else ' ahead of')} {other}."


def compare(db, seg, shape, efforts, effort_id, with_id, me):
    """The page of one effort, compared with another (with_id, None for the usual one), as the web page draws it and the API sends it. seg: the
    Segment row; shape: its line (routes/segments.load_segment) or None; efforts: every one shown, as routes/segments.segment_efforts gives
    them; me: the owner's athlete. None when effort_id or with_id isn't one of them."""
    by_id = {e['id']: e for e in efforts}
    effort = by_id.get(effort_id)
    other = by_id.get(with_id) if with_id is not None else (_usual(efforts, effort) if effort else None)
    if not effort or (with_id is not None and (not other or other is effort)):
        return None
    laps = segments.lap_numbers(efforts)
    cum = [0.0]
    for p, q in zip(shape or [], (shape or [])[1:]):
        cum.append(cum[-1] + segments._fast_m(*p, *q))
    length = seg['distanceM'] or cum[-1]
    shape = shape if cum[-1] > 0 else None
    n = max(CELLS[0], min(CELLS[1], round(length / CELL_M)))
    grid = [length * i / n for i in range(n + 1)]
    pair = [effort] + ([other] if other else [])
    got = [_analyse(db, seg, e, shape, cum, grid) for e in pair]
    notes = []
    ahead = gained = lost = None
    if len(got) == 2 and all(g and g['secs'] for g in got):
        ahead = _ahead(got[0]['secs'], got[1]['secs'])
        if ahead:
            gained, lost = _sections(ahead, grid)
    if not all(got):
        notes.append('Headwind could not find the track of this effort in its activity. Scan the activities again on the Segments page.' if not got[0]
                     else 'Headwind could not find the track of the other effort in its activity.')
    elif not shape:
        notes.append('The line of this segment is not known. Thus Headwind cannot show where you were on it.')
    elif other and not ahead:
        notes.append('Headwind cannot compare the two, because a track does not follow the line of the segment closely enough.')
    if any(g and g['jumps'] for g in got):
        notes.append('The charts have a gap where a recording has no positions. For example, the athlete paused the recording, or keeps a place private.')
    if any(e['approx'] for e in pair):
        notes.append('A time with ≈ is an estimate, because the activity did not go exactly through the start and the finish.')
    same_rider = other and other['rider_id'] == effort['rider_id']
    same_day = same_rider and other['activityDate'] == effort['activityDate']

    def label(e):
        if not same_rider:
            return _who(e, me)
        if same_day:
            return f"Lap {laps[e['id']]}" if laps.get(e['id']) and other['activityId'] == effort['activityId'] else _clock(e['elapsedSecs'])
        return _day(e)

    def one(e, g):
        g = g or {'stops': [], 'stopped_s': None, 'secs': None, 'speed': None, 'hr': None, 'power': None, 'avg_hr': None, 'avg_power_w': None}
        return {'id': e['id'], 'activity_id': str(e['activityId']), 'activity_name': e['ride_name'], 'sport': e['sportType'], 'date': e['activityDate'],
                'rider': e['rider_name'], 'own': e['rider_id'] == me, 'label': label(e), 'elapsed_s': e['elapsedSecs'],
                'approx': bool(e['approx']), 'pr': bool(e['isPR']), 'ebike': e['cls'] == 'ebike', 'lap': laps.get(e['id']),
                'avg_speed_mps': e['avgSpeedMps'] and round(e['avgSpeedMps'], 2),
                'without_stops_s': e['elapsedSecs'] - g['stopped_s'] if g['stopped_s'] is not None else None,
                **{k: v for k, v in g.items() if k != 'jumps'}}

    line = [[round(x, 6) for x in _point(shape, cum, m / length * cum[-1])] for m in grid] if shape else None
    return {'segment': {'id': seg['id'], 'name': seg['name'], 'sport': segments.seg_sport(seg), 'rate': sports.rate_style(group=segments.seg_sport(seg)),
                        'distance_m': round(length)},
            'line': line, 'grid_m': [round(m, 1) for m in grid], 'efforts': [one(e, g) for e, g in zip(pair, got)],
            'ahead_s': ahead, 'gained': gained, 'lost': lost, 'summary': _summary(effort, other, me) if other else None, 'notes': notes,
            'choices': choices(efforts, effort, me, laps)}


def _point(shape, cum, m):
    """The place m metres along the line."""
    k = max(0, min(len(shape) - 2, bisect_left(cum, m) - 1))
    size = cum[k + 1] - cum[k]
    t = max(0.0, min(1.0, (m - cum[k]) / size)) if size else 0.0
    return [shape[k][i] + (shape[k + 1][i] - shape[k][i]) * t for i in (0, 1)]
