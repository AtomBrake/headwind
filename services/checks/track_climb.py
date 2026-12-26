"""The climb of the track for an activity whose file gives none, put right without asking: as a FIT file is read (services/parser.missing_climb),
and once for what was saved before (services/track_climb.repair). Some devices write no climb, or 0, for a recording that clearly climbs. An
activity from a Strava export takes the climb Strava worked out, when it has one. `before` is 0, for Undo; kept, it's never put right again. On
a day counted as an uplift day, it's the recording under the day that's put right, and put back."""
from services.checks import auto as _auto
from services.checks import gpx_totals

KIND = 'track_climb'
LIST_LABEL = 'Climb that the file did not have'
ASK = False
SHOWN = 96
VERSION = 1
READS = frozenset({'track', 'heights', 'sport'})
WRITES = frozenset({'heights'})
ANSWER_IDS = ('undo',)
COLUMNS = ('totalElevationGain',)
WHAT = 'The climb from the track, because the file had no climb'
WHAT_STRAVA = 'The climb from Strava, because the file had no climb'
DONE = {'undo': 'The climb of 0 is in use again. Headwind will not correct it again.'}


def count_text(n):
    return f"{n:,} climb{'' if n == 1 else 's'} from the track or from Strava, because the file had no climb"


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


can_undo = gpx_totals.can_undo


def _put_back(db, act_id, change):
    from services.gpx_totals import put
    return {'heights'}, put(db, act_id, change['before']), False


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _put_back)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)
