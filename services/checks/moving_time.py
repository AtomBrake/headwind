"""The moving time from the track, put right without asking (services/parser.pick_moving_time as a file is read; services/moving_time.repair
and repair_paused, once for what was saved before): a device whose timer wrote seconds for the whole ride (a flat battery, a restart) or counted
every stop (auto-pause off). Picking the track's over the device's is routine on many imports, so it's kept in the history only when the two
differ by more than half the device's (logged): a few minutes either way would be noise. The device's goes in `before`, for Undo; kept, the
moving time is never put right again. What the device said before step 5 wasn't kept, so the one-off pass finds none of these.

Strava's own moving time, from its export, is kept as it is unless it counted every stop (parser.strava_counted_stops): the track's is taken
then, as the export is imported and once for what was saved before (services/moving_time.take_stravas, repair_stravas), and always in the
history, with Strava's in `before`. Undone on a day counted as an uplift day, it's the recording under the day that's put back."""
import json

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
WHAT = 'Moving time from the track, because the time from the device was very different'
WHAT_STRAVA = 'Moving time from the track, because the time from Strava included every stop'
DONE = {'undo': 'The recorded moving time is in use again. Headwind will not correct it again.'}


def count_text(n):
    return f"{n:,} moving time{'' if n == 1 else 's'} from the track, because the recorded time was very different"


def logged(device, track):
    """True when a moving time taken from the track differs from the device's by more than half the device's: worth a history entry."""
    from services.parser import moving_time_logged
    return moving_time_logged(device, track)


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def can_undo(db, act_id, change):
    """While the moving time is still the one put right: on an uplift day, the recorded one."""
    r = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if r and 'uplift' in r.keys() and r['uplift'] == 1:
        from services import uplift
        before, after = (v if isinstance(v, dict) else json.loads(v or '{}') or {} for v in (change['before'], change['after']))
        return bool(before) and 'movingTime' in after and uplift.recorded(r)['movingTime'] == after['movingTime']
    return _auto.can_undo(db, act_id, change, COLUMNS)


def undo(db, act_id, rider_id, change):
    from services import moving_time
    _auto.undo(db, act_id, rider_id, change,
               lambda db, act_id, change: ({'figures'}, moving_time.put(db, act_id, change['before']['movingTime']), False))


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)
