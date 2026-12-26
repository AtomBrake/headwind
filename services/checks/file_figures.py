"""Figures of a file that can't be right, put right without asking: calories that are only the work at the pedals (parser.work_as_calories), a
distance of 0 with a GPS track (parser.distance_of_track), and a moving time that counts the stops the device's own average speed leaves out
(parser.average_disagrees). By the import, and once for what was saved before (services/file_figures.repair). The figures as they were go in
`before`, for Undo; kept, they're never put right again."""
from services.checks import auto as _auto
from services.checks import gpx_totals

KIND = 'file_figures'
LIST_LABEL = 'Calories, distance and moving time from the recording'
ASK = False
SHOWN = 97
VERSION = 1
READS = frozenset({'track'})
WRITES = frozenset({'figures'})
ANSWER_IDS = ('undo',)
COLUMNS = ('calories', 'distance', 'movingTime')
WHAT = 'Figures of the file corrected from the recording'
DONE = gpx_totals.DONE


def count_text(n):
    return f"{n:,} activit{'y' if n == 1 else 'ies'} with figures of the file corrected from the recording"


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def can_undo(db, act_id, change):
    """While every figure is still the one put right."""
    from services import file_figures
    now, before, after = file_figures.saved(db, act_id), gpx_totals._read(change['before']), gpx_totals._read(change['after'])
    return bool(now and before and after) and all(now[c] == v for c, v in after.items())


def _put_back(db, act_id, change):
    from services import file_figures
    return {'figures'}, file_figures.put(db, act_id, gpx_totals._read(change['before'])), False


def put_back_parsed(db, act_id, fix):
    from services import file_figures
    file_figures.put(db, act_id, fix['before'])


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _put_back)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)
