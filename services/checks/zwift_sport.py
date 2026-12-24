"""A ride or run in one of Zwift's made-up worlds made an indoor one, without asking: nobody rides out at sea (services/zwift.indoor_sport). As a
file is read (services/parser.parse_activity_file, the Garmin sync, a Strava export's activities.csv) and at every start for one saved as an
outdoor one before (services/sport_fix.fix_misfiled, which also puts a local time taken at the world's spot on the globe back on the home
clock). The sport it had goes in `before` (and the start, when that moved), for Undo, which changes it back through services/convert, as a
change of sport by hand would; kept, it's never made indoor again. The sport a file gave wasn't kept before step 5, so the one-off pass finds
none of these."""
from services.checks import auto as _auto

KIND = 'zwift_sport'
LIST_LABEL = 'Activities in the virtual worlds of Zwift changed to indoor'
ASK = False
SHOWN = 94
VERSION = 1
READS = frozenset({'sport', 'track'})
WRITES = frozenset({'sport'})
ANSWER_IDS = ('undo',)
COLUMNS = ('sportType',)
WHAT = 'Changed to an indoor activity, because it starts in a virtual world of Zwift'
DONE = {'undo': 'The activity has its old sport again. Headwind will not change it to indoor again.'}


def count_text(n):
    return f"{n:,} ride{'' if n == 1 else 's'} or run{'' if n == 1 else 's'} in the virtual worlds of Zwift changed to indoor"


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def can_undo(db, act_id, change):
    return _auto.can_undo(db, act_id, change, COLUMNS)


def _put_back(db, act_id, change):
    """The sport it had, through convert (its gear, calories and segments follow, as a change of sport does), and the start it had when the fix
    moved it. Returns what convert's change re-ran nothing of: the start, when it moved."""
    from services import convert
    from services.start_times import move_local
    before = change['before']
    convert.change_sport(db, None, act_id, before['sportType'], keep_parked=True, any_sport=True, by=KIND)
    if before.get('startDateLocal') and change['after'].get('startDateLocal'):
        move_local(db, act_id, change['after']['startDateLocal'], before['startDateLocal'], zone=before.get('timezone'))
        return {'start'}, None, False
    return set(), None, False


def put_back_parsed(db, act_id, f):
    """A file read again for an activity kept as an outdoor one (auto.saved): its sport back."""
    from services import convert
    convert.change_sport(db, None, act_id, (f.get('before') or {}).get('sportType'), keep_parked=True, any_sport=True, by=KIND)


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _put_back)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)


def fix(act, sport):
    """A parsed activity's sport as indoor_sport has it (a file's, Garmin's type, activities.csv's): the sport, the fix kept in the act when it
    changed it, any earlier one dropped (the sport it fixed was replaced): services/parser.indoor."""
    from services.parser import indoor
    return indoor(act, sport)
