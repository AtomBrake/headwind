"""A top speed put right without asking: one GPS spike (services/max_stats.fix_spiky_max_speed, every start, rides over 108 km/h), or a speed
sensor that made distance up (services/parser.sensor_fault: the top speed no faster than the GPS shows, as a file is read, and once for what was
saved before, max_stats.fix_sensor_top_speed), or none at all, or the average speed, which is what imports once saved as the top speed (once,
max_stats.fix_average_top_speed). What was replaced goes in the history entry's `before`, for Undo; kept, the top speed is never put right again.

On an uplift day the last of these is a fix to the recording under the day: its entry has the recorded top speeds, lifts included, so it can be
undone whether or not the day still counts as one, and doesn't stand in the way of undoing the day (services/checks/uplift.under).

A top speed fixed before step 5 kept nothing of what it replaced: the one-off pass (found) finds those a faulty sensor's were taken from, from
the streams, and their history says what was done, with no Undo."""
import json

from services.checks import auto as _auto

KIND = 'top_speed'
LIST_LABEL = 'Top speed from a spike, a faulty sensor or an old import'
ASK = False
SHOWN = 91
VERSION = 1
READS = frozenset({'track', 'sport'})
WRITES = frozenset({'figures'})
ANSWER_IDS = ('undo',)
COLUMNS = ('maxSpeed',)
WHAT = 'Top speed from the GPS, because of a spike or a faulty speed sensor'
WHAT_AVERAGE = 'Top speed from the recording, because an old import saved the average speed as the top speed'
WHAT_NONE = 'Top speed from the recording, because there was no saved top speed'
WITH_LIFTS = ' (with the lifts: the uplift day does not count them)'
WHAT_BEFORE = 'Top speed from the GPS, because the speed sensor was wrong (from before Headwind kept the old value)'
DONE = {'undo': 'The recorded top speed is in use again. Headwind will not correct it again.'}


def count_text(n):
    return (f"{n:,} top speed{'' if n == 1 else 's'} calculated again from the recording, because of a GPS spike, a faulty speed sensor or an "
            'old import')


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def can_undo(db, act_id, change):
    """While the top speed is still the one put right: on an uplift day, the recorded one."""
    r = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if r and 'uplift' in r.keys() and r['uplift'] == 1:
        from services import uplift
        before, after = (json.loads(v or '{}') or {} if not isinstance(v, dict) else v for v in (change['before'], change['after']))
        return bool(before) and 'maxSpeed' in after and uplift.recorded(r)['maxSpeed'] == after['maxSpeed']
    return _auto.can_undo(db, act_id, change, COLUMNS)


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _auto.put_columns)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)


def found(db, r, streams, cut):
    """The one-off pass (auto.migrate, database step 49) at one activity whose speed sensor made distance up (`cut` metres: parser.
    sensor_fault): when its top speed is under the fastest its speed stream logged, it was taken from the GPS, and gets its row and a history
    entry that says so. What the top speed was isn't known (the device's own figure wasn't kept), so it has no Undo. Does not commit. True
    when it wrote."""
    from services.parser import _MAX_PLAUSIBLE
    if not cut or not r['maxSpeed']:
        return False
    logged = [v for v in (streams.get('velocity_smooth') or {}).get('data') or [] if v is not None and 0 < v <= _MAX_PLAUSIBLE['speed']]
    if logged and max(logged) <= r['maxSpeed'] + 0.01:
        return False                                     # the sensor's own top speed was no faster: nothing was taken out
    return bool(_auto.note(db, r['id'], KIND, None, {'maxSpeed': r['maxSpeed']}, what=WHAT_BEFORE))
