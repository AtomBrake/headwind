"""The distance, moving time and climb of a GPX recording without the noise of the altitude, put right without asking, once, for what was saved
before the import did it (services/gpx_totals.repair). The figures as they were go in `before`, for Undo; kept, they're never put right again.
On a day counted as an uplift day, it's the recording under the day that's put right, and put back."""
import json

from services.checks import auto as _auto

KIND = 'gpx_totals'
LIST_LABEL = 'Distance and climb without GPS noise'
ASK = False
SHOWN = 95
VERSION = 1
READS = frozenset({'track', 'heights'})
WRITES = frozenset({'figures', 'heights'})
ANSWER_IDS = ('undo',)
COLUMNS = ('distance', 'movingTime', 'totalElevationGain')
WHAT = 'Figures calculated again without the noise in the GPS altitude'
DONE = {'undo': 'The figures from before are in use again. Headwind will not correct them again.'}


def count_text(n):
    return f"{n:,} activit{'y' if n == 1 else 'ies'} with figures calculated again without the noise in the GPS altitude"


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def _read(v):
    return v if isinstance(v, dict) else json.loads(v or '{}') or {}


def can_undo(db, act_id, change):
    """While every figure is still the one put right: on an uplift day, the recorded one."""
    from services import uplift
    r = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    before, after = _read(change['before']), _read(change['after'])
    if not r or not before or not after:
        return False
    rec = uplift.recorded(r)
    return all(rec[c] == v for c, v in after.items())


def _put_back(db, act_id, change):
    from services import gpx_totals
    facets = {'figures', 'heights'} if 'totalElevationGain' in change['before'] else {'figures'}
    return facets, gpx_totals.put(db, act_id, change['before']), False


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _put_back)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)
