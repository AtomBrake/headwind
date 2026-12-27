"""Distance a device's speed sensor made up: stretches where the device's distance ran far ahead of the GPS at a speed no one goes in that
sport. An Edge's sensor logged 150 km/h for five minutes of a ride the GPS shows was 33 km and called it 44 km. Those stretches take the GPS's
distance instead, everywhere else the device's stays: on a twisty trail a wheel sensor beats the GPS, and a GPS that lost its fix (held still
in the streams) while the device kept counting at a real pace is the GPS's fault, not the sensor's.

A stretch runs from one change of the device's distance to the next: many watches write it only every 30 seconds or so, held in between, and
a 37 m step in one second on a walk is then 30 seconds of walking, which the GPS path over those 30 seconds shows. Read on import
(services/parser), against Strava's distance on a Strava export (routes/import_rides), for the charts and splits (routes/activities, the API's
activity), and once for what's already saved (services/max_stats.fix_sensor_distance). The streams keep the device's distance as recorded:
services/parser.sensor_fault reads it to keep the faulty sensor's top speed out."""
import json
from bisect import bisect_left

from services import sports
from services import streams as _streams
from services.best_efforts import AHEAD_M, CEILING_MPS, SENSOR_FAULT_M, _gps_ok, _haversine

OTHER_CEILING_MPS = 30.0      # any other sport (a ski, a paddle): 108 km/h, as the top speed's limit


def ceiling(sport):
    g = sports.stat_group(sport)
    return CEILING_MPS['run' if g == 'foot' else g] if g in ('ride', 'foot', 'swim') else OTHER_CEILING_MPS


def checked_stream(streams, sport):
    """The device's cumulative distance with every made-up stretch (from one change of the device's distance to the next: ahead of the GPS
    path over it by more than half as much again plus AHEAD_M, and faster than the sport's ceiling) taking the GPS's distance instead, or None
    when there's nothing to put right: no device distance, no GPS in step with it, or made-up stretches that add up to SENSOR_FAULT_M or less."""
    t = (streams.get('time') or {}).get('data') or []
    d = (streams.get('distance') or {}).get('data') or []
    ll = (streams.get('latlng') or {}).get('data') or []
    if len(d) < 2 or len(d) != len(t) or len(ll) != len(t):
        return None
    top, out, cut, last, gps = ceiling(sport), [d[0]], 0.0, 0, 0.0     # last: where the device's distance last changed; gps: the path since
    for i in range(1, len(d)):
        a, b = ll[i - 1], ll[i]
        if a and b and a[0] is not None and b[0] is not None:
            gps += _haversine(a[0], a[1], b[0], b[1])
        if d[i] is not None and d[last] is not None and d[i] != d[last]:
            step, dt = d[i] - d[last], t[i] - t[last]
            if step > gps * 1.5 + AHEAD_M and (dt <= 0 or step / dt > top):
                cut += step - gps
            last, gps = i, 0.0
        elif d[last] is None:
            last, gps = i, 0.0
        out.append(None if d[i] is None else d[i] - cut)
    return [round(v, 1) if v is not None else None for v in out] if cut > SENSOR_FAULT_M else None


def _over_ceiling_m(streams, sport):
    """The most checked_stream could cut, read without the GPS: every stretch it cuts is over the sport's ceiling and more than AHEAD_M long, and
    is cut by its length less the GPS's (never less than nothing). At SENSOR_FAULT_M or less, as nearly every activity is, it cuts nothing."""
    t = (streams.get('time') or {}).get('data') or []
    d = (streams.get('distance') or {}).get('data') or []
    if len(d) < 2 or len(d) != len(t):
        return 0.0
    top, over, last, was = ceiling(sport), 0.0, 0, d[0]
    for i, now in enumerate(d):
        if now is None or now == was:
            if was is None:
                last = i
            continue
        if was is not None and now - was > AHEAD_M:
            dt = t[i] - t[last]
            if dt <= 0 or (now - was) / dt > top:
                over += now - was
        last, was = i, now
    return over


def made_up_in(text, sport):
    """(made_up_m, the streams parsed, or None when that's 0) from the streams' JSON text, for a repair that reads every activity: the GPS is
    parsed only for one that might have a fault."""
    streams, part = _streams.parse_some(text, ('time', 'distance'))
    if _over_ceiling_m(streams, sport) <= SENSOR_FAULT_M:
        return 0.0, None
    streams = json.loads(text) if part else streams
    cut = made_up_m(streams, sport)
    return cut, streams if cut else None


def made_up_m(streams, sport):
    """Metres the sensor made up (checked_stream), or 0."""
    if _over_ceiling_m(streams, sport) <= SENSOR_FAULT_M:
        return 0.0
    fixed = checked_stream(streams, sport)
    if not fixed:
        return 0.0
    d = (streams.get('distance') or {}).get('data') or []
    last = next((v for v in reversed(d) if v is not None), 0)
    return max(0.0, last - next((v for v in reversed(fixed) if v is not None), last))


def checked(distance, streams, sport):
    """The activity's distance without what the sensor made up: `distance` (the device's total) less made_up_m. Unchanged when that would
    leave nothing."""
    cut = made_up_m(streams, sport)
    return distance - cut if cut and distance and cut < distance else distance


def kept_by(other_m, checked_m, cut):
    """True when another figure for the distance (Strava's, or the one saved) still has what the sensor made up in it: more than half of
    `cut` above the checked distance. One put right on Strava, or cropped there, is near or below it and kept."""
    return bool(cut) and other_m is not None and other_m - checked_m > cut / 2


def for_display(streams, sport):
    """The streams with the distance channel checked (checked_stream), for the charts, splits and the map's distance markers. The same dict
    when there's nothing to put right; a copy otherwise."""
    fixed = checked_stream(streams, sport) if streams else None
    return dict(streams, distance=dict(streams['distance'], data=fixed)) if fixed else streams


STOP_S = 30               # with_distance: a step in time this long is a stop, or a gap in the recording: the speed isn't carried over it
TOTAL_WITHIN = 0.2        # ... and the distance worked out is stretched to the activity's own when it's within a fifth of it


def with_distance(streams, sport, total_m):
    """The streams with a distance channel for the charts, splits and map markers of an activity recorded without one (Zwift's files have none, nor
    do many trainers'): along the GPS track, or from the speed when there's no track, and stretched to the activity's distance (`total_m`), as
    the two cut corners. Further from it than TOTAL_WITHIN, the track is of only a part, or the total is wrong, so it stays as measured. The same
    dict when there's a distance, or nothing to work one out from; a copy otherwise. Not saved: the streams keep what was recorded."""
    from services.parser import distance_of_track
    if not streams or sport in sports.NO_DISTANCE or any((streams.get('distance') or {}).get('data') or []):
        return streams
    t = (streams.get('time') or {}).get('data') or []
    ll = (streams.get('latlng') or {}).get('data') or []
    if ll:
        if not _gps_ok(ll, t):
            return streams
        out = {'latlng': {'data': ll}}
        distance_of_track(out, sport)
        d = (out.get('distance') or {}).get('data')
    else:
        d = None if sports.stat_group(sport) == 'swim' else _from_speed(streams, t)       # a pool swim has its lengths
    if not d or not d[-1]:
        return streams
    if total_m and abs(d[-1] / total_m - 1) <= TOTAL_WITHIN:
        d = [round(v * total_m / d[-1], 1) for v in d]
    return dict(streams, distance={'data': d})


def _from_speed(streams, t):
    v = (streams.get('velocity_smooth') or {}).get('data') or []
    if len(v) != len(t) or len(t) < 2 or None in t:
        return None
    d, acc = [0.0], 0.0
    for i in range(1, len(t)):
        dt = t[i] - t[i - 1]
        if 0 < dt < STOP_S:
            acc += (v[i] or 0) * dt
        d.append(round(acc, 1))
    return d


def checked_laps(laps, recorded, shown):
    """The device's laps (services/activity_detail.device_laps) with what the sensor made up in each taken out: its distance, and its speed
    from that. `recorded` and `shown` are the streams before and after for_display; the laps as they were when it changed nothing. A lap
    runs from its start (`t`, seconds into the time stream) to the next one's, the last to the end."""
    if not laps or shown is recorded:
        return laps
    t = (recorded.get('time') or {}).get('data') or []
    raw, chk = recorded['distance']['data'], shown['distance']['data']

    def made_up_before(sec):                       # metres made up before the first point at or after `sec`
        i = bisect_left(t, sec) - 1
        while i >= 0 and (raw[i] is None or chk[i] is None):
            i -= 1
        return raw[i] - chk[i] if i >= 0 else 0.0

    out = []
    for n, x in enumerate(laps):
        end = laps[n + 1].get('t') if n + 1 < len(laps) else float('inf')
        cut = made_up_before(end) - made_up_before(x['t']) if x.get('t') is not None and end is not None and x.get('dist') else 0
        if cut > 0.5:
            dist = max(x['dist'] - cut, 0.0)
            x = dict(x, dist=round(dist, 1), mps=dist / x['secs'] if x.get('secs') else None)
        out.append(x)
    return out
