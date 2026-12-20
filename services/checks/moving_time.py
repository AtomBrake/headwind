"""The moving time from the track, put right without asking (services/parser.pick_moving_time as a file is read; services/moving_time.repair
and repair_paused, once for what was saved before): a device whose timer wrote seconds for the whole ride (a flat battery, a restart) or counted
every stop (auto-pause off). Picking the track's over the device's is routine on many imports, so it's kept in the history only when the two
differ by more than half the device's (logged): a few minutes either way would be noise. The device's goes in `before`, for Undo; kept, the
moving time is never put right again. What the device said before step 5 wasn't kept, so the one-off pass finds none of these."""
from services.checks import auto as _auto

KIND = 'moving_time'
LIST_LABEL = 'Moving time from the track'
ASK = False
SHOWN = 92
VERSION = 1
READS = frozenset({'track'})
WRITES = frozenset({'figures'})
ANSWER_IDS = ('undo',)
COLUMNS = ('movingTime',)
WHAT = "Moving time from the track, in place of the device's, which was far off it"
DONE = {'undo': "Back to the device's moving time, and kept as recorded: it won't be put right again."}


def count_text(n):
    return f"{n:,} moving time{'' if n == 1 else 's'} far off the track's, taken from the track"


def logged(device, track):
    """True when a moving time taken from the track differs from the device's by more than half the device's: worth a history entry."""
    from services.parser import moving_time_logged
    return moving_time_logged(device, track)


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def can_undo(db, act_id, change):
    return _auto.can_undo(db, act_id, change, COLUMNS)


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _auto.put_columns)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)
