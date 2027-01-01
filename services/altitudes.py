"""The heights that the Watch recorded in more than one way, side by side: GPS, the altimeter of the Watch (Core Motion's absolute altitude) and its
air pressure. It is there to find out which one is the best, before the climb uses anything but the GPS. The app writes them on each point
(ios/Shared/GPXWriter.swift), and services/parser keeps them as the streams altimeter, pressure and phoneNear.

Apple does not say which device measured the pressure when the iPhone is near, and a developer saw the values of the iPhone. Thus the Watch also
writes if the iPhone was near, and the page tells how much of the recording that was."""
from services.parser import _gain_smoothed

LABELS = {'gps': 'GPS', 'altimeter': 'Altimeter', 'pressure': 'Air pressure'}
MIN_POINTS = 30
SEA_LEVEL_HPA = 1013.25


def _data(streams, key):
    return (streams.get(key) or {}).get('data') or []


def height_of(hpa):
    """Metres in the standard atmosphere. The weather moves all of them by the same amount, so only the differences mean something."""
    return 44330.0 * (1 - (hpa / SEA_LEVEL_HPA) ** (1 / 5.255))


def series(streams):
    """{'gps', 'altimeter', 'pressure': the heights in metres, one for each point, None in a gap}, without those that were not recorded; {} when
    there is only the GPS. The heights from the pressure are moved to the level of the altimeter, or else of the GPS, as they have none of
    their own. The GPS's are the recorded ones, also where the activity now has the map's."""
    n = len(_data(streams, 'time'))
    alt, hpa = _data(streams, 'altimeter'), _data(streams, 'pressure')
    out = {'gps': _data(streams, 'altitudeRecorded') or _data(streams, 'altitude'), 'altimeter': alt,
           'pressure': [height_of(p) if p and p > 0 else None for p in hpa]}
    out = {k: v for k, v in out.items() if n and len(v) == n and sum(x is not None for x in v) >= MIN_POINTS}
    if not out.keys() - {'gps'}:
        return {}
    level = out.get('altimeter') or out.get('gps')
    if 'pressure' in out and level:
        off = [a - p for a, p in zip(level, out['pressure']) if a is not None and p is not None]
        shift = sum(off) / len(off) if off else 0
        out['pressure'] = [round(p + shift, 1) if p is not None else None for p in out['pressure']]
    return out


def compare(streams, ground=None):
    """{'rows': [{key, label, climb_m, loss_m, low_m, high_m, share}], 'series', 'phone'} or None with only one kind of height. share: how much of
    the points has a height; phone: how much of the recording had the iPhone near, None when it isn't known. The climbs are counted as the
    climb of a recording from the apps (parser._gain_smoothed). ground: (climb, loss) of the map, from its check (services/elevation)."""
    heights = series(streams)
    if not heights:
        return None
    rows = []
    for key, vals in heights.items():
        known = [v for v in vals if v is not None]
        rows.append({'key': key, 'label': LABELS[key], 'climb_m': _gain_smoothed(known), 'loss_m': _gain_smoothed(known[::-1]),
                     'low_m': min(known), 'high_m': max(known), 'share': len(known) / len(vals)})
    if ground and None not in ground:
        rows.append({'key': 'map', 'label': 'Map', 'climb_m': ground[0], 'loss_m': ground[1], 'low_m': None, 'high_m': None, 'share': 1})
    near = [v for v in _data(streams, 'phoneNear') if v is not None]
    return {'rows': rows, 'series': heights, 'phone': sum(1 for v in near if v) / len(near) if near else None}
