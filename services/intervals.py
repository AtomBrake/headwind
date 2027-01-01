"""Interval efforts found in an activity that has no laps for them: three or more hard stretches of about the same length and the same effort, with
easier ones between. By power on a ride with a meter, else by pace on a run. An activity's page lists them (routes/activities.detail).

A hilly ride is full of hard stretches, so alike is the test, not hard: LENGTH_TOL and EFFORT_TOL round the middle one. The search splits the
smoothed series in two at the level that separates it best (Otsu's method), which needs no FTP."""
from statistics import median

from services import sports

SMOOTH_S = 15
MIN_WORK_S, MIN_REST_S = 30, 15
MIN_EFFORTS = 3
LENGTH_TOL, LENGTH_TOL_S, EFFORT_TOL = 0.08, 4, 0.10     # a workout's repeats are within a few seconds; traffic lights and hills are not
MIN_RATIO = 1.25                    # work must be this much harder than the rest between
MAX_S = 6 * 3600


def _split(np, v):
    """The level that best separates v in two groups."""
    counts, edges = np.histogram(v, bins=64)
    p, mids = counts / counts.sum(), (edges[:-1] + edges[1:]) / 2
    w = np.cumsum(p)
    m = np.cumsum(p * mids)
    with np.errstate(divide='ignore', invalid='ignore'):
        between = (m[-1] * w - m) ** 2 / (w * (1 - w))
    return float(mids[int(np.nanargmax(np.where(np.isfinite(between), between, -1)))])


def by_hand(laps):
    """Whether the device's laps are the athlete's own, or a workout's steps, and not one for every mile or five minutes: all but the last of
    those are the same."""
    laps = (laps or [])[:-1]
    if not laps:
        return False
    for key in ('dist', 'secs'):
        values = [lap.get(key) or 0 for lap in laps]
        if min(values) > 0 and max(values) - min(values) <= 0.02 * median(values):
            return False
    return True


def find(streams, sport):
    """[{n, t, secs, value, hr, rest}] in the order done, with `by` ('power' or 'pace') as (by, efforts); (None, []) when there are none.
    t: seconds from the start; value: average W, or m/s; rest: seconds to the next one, None for the last."""
    t = (streams.get('time') or {}).get('data') or []
    if len(t) < 60 or any(x is None for x in t) or not MIN_WORK_S * MIN_EFFORTS < t[-1] - t[0] <= MAX_S:
        return None, []
    def stream(key):
        d = (streams.get(key) or {}).get('data') or []
        return [x if isinstance(x, (int, float)) else 0 for x in d] if len(d) == len(t) else None
    import numpy as np
    at = np.arange(int(t[0]), int(t[-1]) + 1)
    times = np.asarray(t, dtype=float)
    watts, dist = stream('watts'), stream('distance')
    hr = (streams.get('heartrate') or {}).get('data') or []
    beat = [(x, h) for x, h in zip(t, hr) if h] if len(hr) == len(t) else []      # without the gaps
    if sports.is_ride(sport) and watts and any(watts) and not sports.is_ebike(sport):
        by, v = 'power', np.interp(at, times, np.clip(np.asarray(watts, dtype=float), 0, 2500))
    elif sports.family(sport) == 'run' and dist:
        along = np.interp(at, times, np.maximum.accumulate(np.asarray(dist, dtype=float)))
        by, v = 'pace', np.clip(np.gradient(along), 0, 10)
    else:
        return None, []
    s = np.convolve(v, np.ones(SMOOTH_S) / SMOOTH_S, 'same')
    if not s.any():
        return None, []
    on = s >= _split(np, s)
    edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
    runs = [[int(a), int(b)] for a, b in edges.reshape(-1, 2)]
    joined = []
    for a, b in runs:                                   # a dip shorter than MIN_REST_S is in the effort, not after it
        if joined and a - joined[-1][1] < MIN_REST_S:
            joined[-1][1] = b
        else:
            joined.append([a, b])
    work = [(a, b, float(v[a:b].mean())) for a, b in joined if b - a >= MIN_WORK_S]
    best = _alike(work)
    if len(best) < MIN_EFFORTS:
        return None, []
    rests = [v[a1:b0] for (_, a1, _), (b0, _, _) in zip(best, best[1:])]
    easy = float(np.concatenate(rests).mean())
    if median(e[2] for e in best) < MIN_RATIO * easy:
        return None, []
    beats = np.interp(at, [x for x, _ in beat], [float(h) for _, h in beat]) if beat else None
    return by, [{'n': i + 1, 't': int(at[a]), 'secs': b - a, 'value': round(value, 3 if by == 'pace' else 0),
                 'hr': round(float(beats[a:b].mean())) if beats is not None else None,
                 'rest': best[i + 1][0] - b if i + 1 < len(best) else None} for i, (a, b, value) in enumerate(best)]


def _alike(work):
    """The longest run of efforts one after the other that are alike in length and in effort, with no odd one between."""
    best = []
    for i in range(len(work)):
        for j in range(len(work), i + max(len(best), MIN_EFFORTS - 1), -1):
            some = work[i:j]
            length, effort = median(b - a for a, b, _ in some), median(e for _, _, e in some)
            if all(abs(b - a - length) <= max(LENGTH_TOL_S, LENGTH_TOL * length) and abs(e / effort - 1) <= EFFORT_TOL for a, b, e in some):
                best = some
                break
    return best
