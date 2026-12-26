"""The climb and the descent of a list of heights without their noise: for the check against the map (services/elevation) and for a file with no
climb (services/parser.missing_climb), or none for its laps (services/activity_detail.with_climb). It imports nothing of Headwind's, as the parser reads it."""
import statistics

NOISE_M = 3


def _median_filter(values):
    return [statistics.median((values[max(0, i - 1)], values[i], values[min(len(values) - 1, i + 1)]))
            for i in range(len(values))]


def _turns(smooth):
    """The rises and falls of heights without their noise, in order: [(first index, last index)], each to where the next one begins. What moves
    less than NOISE_M before it turns is no rise or fall."""
    out = []
    direction = turn = extreme = 0                       # the last two: where this rise or fall began, and its furthest point so far
    for i, value in enumerate(smooth):
        if direction == 0:
            if abs(value - smooth[turn]) >= NOISE_M:
                direction, extreme = 1 if value > smooth[turn] else -1, i
        elif (value - smooth[extreme]) * direction > 0:
            extreme = i
        elif (smooth[extreme] - value) * direction >= NOISE_M:
            out.append((turn, extreme))
            direction, turn, extreme = -direction, extreme, i
    if direction:
        out.append((turn, extreme))
    return out


def gain_loss(values):
    """Median-smooth and count cumulative rises/falls; small point noise must not erase a gradual real climb."""
    smooth = _median_filter(values)
    steps = [smooth[hi] - smooth[lo] for lo, hi in _turns(smooth)]
    return round(sum((s for s in steps if s > 0), 0.0), 1), round(-sum((s for s in steps if s < 0), 0.0), 1)


def climbed(values):
    """The climb up to each of the values, in metres. The last is gain_loss's, so the climbs of an activity's laps add up to its climb."""
    smooth = _median_filter(values)
    out, total, at = [], 0.0, 0
    for lo, hi in _turns(smooth):
        if smooth[hi] <= smooth[lo]:
            continue
        out += [total] * (lo - at)
        top = smooth[lo]
        for v in smooth[lo:hi]:
            top = max(top, v)                            # a dip on the way up is made up for before it counts again
            out.append(total + top - smooth[lo])
        total += smooth[hi] - smooth[lo]
        at = hi
    return out + [total] * (len(smooth) - at)
