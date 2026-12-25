"""Headwind's own readiness figure, 0 to 100, for each morning, and which of a night's vitals are unusual for the athlete (services/health.py reads
the days, and has the figure in what it gives: latest_recovery and recovery_days).

Readiness compares the morning with the athlete's own last BASELINE_DAYS days, never with other people: HRV (higher is better), resting heart
rate (lower is better) and the night's sleep (longer is better), each as how many of its usual swings it is from its usual value. A usual morning
is USUAL_SCORE. It is a different thing from Garmin's Body Battery and is never shown as Garmin's.

Each source has a baseline of its own. Garmin's HRV is RMSSD through the night and Apple's SDNN, and their resting heart rates and nights aren't
worked out alike either, so a morning with Garmin's figure is compared with Garmin mornings and one with Apple's with Apple's. Apple's HRV comes in
two kinds: the night's (hrv_sdnn_night_apple), and for days from before the app sent that, the whole day's average, which for today is an average
of only the hours so far and so is never used for today."""
from datetime import date, timedelta
from math import log
from statistics import mean, pstdev

BASELINE_DAYS, MIN_DAYS = 30, 14
USUAL_SCORE = 70
# How much each counts, and the smallest swing it can have: someone whose resting heart rate hardly moves isn't unwell at 1 bpm more
WEIGHTS = {'hrv': 0.45, 'rhr': 0.30, 'sleep': 0.25}
_MIN_SWING = {'hrv': 0.06, 'rhr': 1.5, 'sleep': 0.5}      # hrv in its natural logarithm, bpm, hours
_CAP = 3                                                  # swings: past this a reading says no more, and may be a bad one

# key: (label, unit, decimals, GarminDaily column, Apple metric, smallest swing)
VITALS = {
    'respiration': ('Breathing rate', 'breaths/min', 1, 'sleepRespiration', 'respiratory_rate_apple', 0.4),
    'spo2':        ('Blood oxygen', '%', 0, 'sleepSpo2', 'spo2_night_apple', 1.0),
    'wrist_temp':  ('Wrist temperature', '°C', 1, 'sleepTempDelta', 'wrist_temp_apple', 0.2),
    'breathing':   ('Breathing disturbances', '', 1, None, 'breathing_disturbances_apple', 1.0),
}


def gather(garmin, apple, today):
    """{date: {'hrv' | 'rhr' | 'sleep' | a vital: (source, value)}} from {date: GarminDaily row} and {date: {metric: value}}."""
    out = {}
    for d in set(garmin) | set(apple):
        g, a = dict(garmin.get(d) or {}), apple.get(d) or {}
        r = {}
        for key, col, metric in (('rhr', 'restingHR', 'resting_hr_apple'), ('sleep', 'sleepHours', 'sleep_apple'),
                                 *((k, v[3], v[4]) for k, v in VITALS.items())):
            if col and g.get(col) is not None and (g[col] or key == 'wrist_temp'):       # no change at all is a wrist temperature too
                r[key] = ('garmin', g[col])
            elif a.get(metric) is not None:
                r[key] = ('apple', a[metric])
        if g.get('hrv'):
            r['hrv'] = ('garmin', g['hrv'])
        elif a.get('hrv_sdnn_night_apple'):
            r['hrv'] = ('apple night', a['hrv_sdnn_night_apple'])
        elif a.get('hrv_sdnn_apple') and d != today:
            r['hrv'] = ('apple day', a['hrv_sdnn_apple'])
        out[d] = r
    return out


def _usual(readings, day, key):
    """The same source's readings of the BASELINE_DAYS days before `day`, or None when there are fewer than MIN_DAYS."""
    if key not in readings.get(day, {}):
        return None
    source, d = readings[day][key][0], date.fromisoformat(day)
    before = [readings.get((d - timedelta(days=n)).isoformat(), {}).get(key) for n in range(1, BASELINE_DAYS + 1)]
    values = [r[1] for r in before if r and r[0] == source]
    return values if len(values) >= MIN_DAYS else None


def _hours(h):
    m = round(h * 60)
    return f'{m // 60} h {m % 60:02d}'


def _reason(key, value, usual):
    if key == 'hrv':
        pct = round(100 * (value / usual - 1))
        return 'HRV is as usual' if abs(pct) < 3 else f"HRV is {abs(pct)}% {'above' if pct > 0 else 'below'} your usual"
    if key == 'rhr':
        diff = round(value - usual)
        return 'Resting heart rate is as usual' if not diff else f"Resting heart rate is {abs(diff)} bpm {'above' if diff > 0 else 'below'} your usual"
    return f'You slept {_hours(value)}, and your usual is {_hours(usual)}'


def score(readings, day):
    """{'score', 'reasons': [what moved it, the most first]} for the day, or None: not sufficient days before it, or neither HRV nor resting
    heart rate that morning (a night's sleep alone says too little)."""
    parts = {}
    for key in WEIGHTS:
        before = _usual(readings, day, key)
        if not before:
            continue
        value = readings[day][key][1]
        scale = log if key == 'hrv' else float
        usual = mean(scale(v) for v in before)
        swing = max(pstdev([scale(v) for v in before]), _MIN_SWING[key])
        z = (scale(value) - usual) / swing * (-1 if key == 'rhr' else 1)
        z = max(-_CAP, min(_CAP, z))
        if key == 'sleep':
            z = min(z, 1)                                 # a very long night isn't a sign of being fit
        parts[key] = (z, _reason(key, value, 2.718281828459045 ** usual if key == 'hrv' else usual))
    if not {'hrv', 'rhr'} & set(parts):
        return None
    total = sum(WEIGHTS[k] for k in parts)
    z = sum(WEIGHTS[k] * p[0] for k, p in parts.items()) / total
    figure = USUAL_SCORE + z * (20 if z < 0 else 15)
    order = sorted(parts, key=lambda k: -abs(parts[k][0] * WEIGHTS[k]))
    return {'score': round(max(0, min(100, figure))), 'reasons': [parts[k][1] for k in order]}


def words(figure):
    return 'Low' if figure < 40 else 'Below usual' if figure < 60 else 'Usual' if figure < 80 else 'High'


def vitals(readings, day):
    """[{key, label, unit, value, text, low, high, unusual}] for the vitals of one night. low and high are the athlete's usual range (two swings
    round the usual value), None until there are MIN_DAYS nights to know it from."""
    out = []
    for key, (label, unit, places, _, _, least) in VITALS.items():
        if key not in readings.get(day, {}):
            continue
        value, before = readings[day][key][1], _usual(readings, day, key)
        lo = hi = None
        if before:
            usual, swing = mean(before), max(pstdev(before), least)
            lo, hi = usual - 2 * swing, usual + 2 * swing
            if key == 'spo2':
                hi = 100                                  # it can't be too high
            elif key == 'breathing':
                lo = 0
        sign = '+' if key == 'wrist_temp' and value > 0 else ''
        out.append({'key': key, 'label': label, 'unit': unit, 'value': round(value, places), 'text': f'{sign}{value:.{places}f}' + (f' {unit}' if unit else ''),
                    'low': None if lo is None else round(lo, 2), 'high': None if hi is None else round(hi, 2),
                    'unusual': 'high' if hi is not None and value > hi else 'low' if lo is not None and value < lo else None})
    return out
