"""A crop (services/crop.py) in an activity's history: its entry in the Changes card and its undo. Not a check: nothing is found or asked, so
it's in no list of kinds (services/checks.kinds), only looked up by name (services/checks.kind) for an entry of its own."""
from services import crop

KIND = crop.KIND
READS = frozenset()
ANSWER_IDS = ()                      # nothing to answer
DONE = {'undo': 'The whole recording is back.'}


def can_undo(db, act_id, change):
    """While the activity still has the streams the crop left (an import taken since brings others)."""
    return crop._stands(db, {**dict(change), 'activityId': act_id}) is not None


def undo(db, act_id, rider_id, change):
    """The Changes card's Undo (services/checks.undo). Commits."""
    from services import friend_rides
    from services.checks import NotWaiting
    r = db.execute('SELECT * FROM ActivityChange WHERE id=? AND activityId=? AND kind=?', [change['id'], act_id, KIND]).fetchone()
    if not r or r['undoneAt'] or friend_rides.friend_of(db, act_id) or \
            not db.execute('SELECT 1 FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone():
        raise NotWaiting('There is no such change to this activity')
    if not crop.undo(db, act_id, r):
        raise NotWaiting("That change can't be undone")
    db.commit()
