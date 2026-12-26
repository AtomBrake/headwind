"""The climb and the descent of a list of heights without their noise: for the check against the map (services/elevation) and for a file with no
climb (services/parser.missing_climb). It imports nothing of Headwind's, as the parser reads it."""
import statistics

NOISE_M = 3


def _median_filter(values):
    return [statistics.median((values[max(0, i - 1)], values[i], values[min(len(values) - 1, i + 1)]))
            for i in range(len(values))]


def gain_loss(values):
    """Median-smooth and count cumulative rises/falls; small point noise must not erase a gradual real climb."""
    smooth = _median_filter(values)
    gain = loss = 0.0
    direction = 0
    turn = extreme = smooth[0]
    for value in smooth[1:]:
        if direction == 0:
            if value - turn >= NOISE_M:
                direction, extreme = 1, value
            elif turn - value >= NOISE_M:
                direction, extreme = -1, value
        elif direction > 0:
            if value > extreme:
                extreme = value
            elif extreme - value >= NOISE_M:
                gain += extreme - turn
                direction, turn, extreme = -1, extreme, value
        else:
            if value < extreme:
                extreme = value
            elif value - extreme >= NOISE_M:
                loss += turn - extreme
                direction, turn, extreme = 1, extreme, value
    if direction > 0:
        gain += extreme - turn
    elif direction < 0:
        loss += turn - extreme
    return round(gain, 1), round(loss, 1)
