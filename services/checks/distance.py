"""The distance a speed sensor made up (services/sensor_distance.py), put right without asking: the stretches where the device's distance ran far
ahead of the GPS at a speed no one goes in the sport take the GPS's distance. As a file is read (services/parser), once for what was saved
before (services/max_stats.fix_sensor_distance), and on a Strava export whose distance kept what the sensor made up (routes/import_rides).

The streams keep the device's distance as recorded, so the fix can be found again (found) and undone: Undo puts the device's total back and
the charts show its distance (shown_streams); kept, the activity is never put right again."""
from services.checks import auto as _auto

KIND = 'distance'
LIST_LABEL = 'Distance a speed sensor made up'          # the choice inside check=auto (services/activity_filters.WHY)
ASK = False
SHOWN = 90
VERSION = 1
READS = frozenset({'track', 'sport'})
WRITES = frozenset({'figures'})
ANSWER_IDS = ('undo',)
COLUMNS = ('distance',)
WHAT = 'Distance taken from the GPS where the speed sensor made it up'
STREAM_KEY = 'distance'                                  # where the streams keep the device's distance
DONE = {'undo': "Back to the device's distance, and kept as recorded: it won't be put right again."}


def count_text(n):
    return f"{n:,} activit{'y' if n == 1 else 'ies'} whose speed sensor made distance up, taken from the GPS there"


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None                                          # never asked: its Undo is in the Changes card


def can_undo(db, act_id, change):
    return _auto.can_undo(db, act_id, change, COLUMNS)


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _auto.put_columns)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)


def shown_streams(db, act_id, streams, sport):
    """The streams for the charts, splits and map markers: the distance checked (sensor_distance.for_display), unless the athlete keeps this
    activity's distance as recorded."""
    from services import sensor_distance
    if not streams or (act_id is not None and _auto.is_kept(db, act_id, KIND)):
        return streams
    return sensor_distance.for_display(streams, sport)


def device_total(streams):
    d = (streams.get('distance') or {}).get('data') or []
    return next((v for v in reversed(d) if v is not None), None)


def found(db, r, streams, cut):
    """The one-off pass (auto.migrate, database step 49) at one activity whose speed sensor made `cut` metres up: its row and history entry,
    undoable to the device's total, when its saved distance is the device's less what was made up (the fix made as it was read, or by
    fix_sensor_distance). A distance that differs (Strava's, put right there; one typed in) isn't Headwind's fix. Does not commit. True when
    it wrote."""
    device = device_total(streams)
    if not cut or not device or not r['distance'] or abs(r['distance'] - round(device - cut, 1)) > 1:
        return False
    return bool(_auto.note(db, r['id'], KIND, {'distance': round(device, 1)}, {'distance': r['distance']}, stream_key=STREAM_KEY))
