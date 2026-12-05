"""Whose data a request is about: the one place that decides it. A route never picks a rider itself.

rider_id() is the rider the request is about: the owner (the isDefault rider), since each Headwind is one person's. For "is this the owner?"
on screen there's page_facts' ownerId, and for what really belongs to the instance (the feed a friend's Headwind reads, the Home Assistant
sensors) there's owner_rider_id(), the one thing here that also works outside a request.

viewable(want) says whether ?rider=N, or a form's rider, may be shown, and how.

Each Headwind is one person's: another athlete who lives here is a leftover from the mode with several athletes, which
is gone: shown nowhere but their own page, where they can be moved to a Headwind of their own or deleted.

Only inside a request (but owner_rider_id). Background work (the Garmin loops, MQTT, the jobs) is handed its rider as an argument instead, so both raise there: a
caller that was missed fails loudly rather than quietly working on the owner's data."""
from collections import namedtuple

from flask import has_request_context

from database import get_db, query_db
from services import page_facts

OWN, FRIEND, FRIENDS = 'own', 'friend', 'friends'

# id: the rider's id ('friends' for FRIENDS); how: one of the three above; ids: FRIENDS' rider ids, else (id,)
View = namedtuple('View', 'id how ids')


class OutsideRequest(RuntimeError):
    """whose was asked outside a request, where there's nobody it could be about."""


def _in_request():
    if not has_request_context():
        raise OutsideRequest('whose: no request, so no rider to be about. Background work is given its rider as an argument.')


def owner_rider_id():
    """The instance's owner (the isDefault rider), or None before there is one (the setup wizard) or before the tables are made. In a request
    or out of one: the background loops ask it for the Garmin account's, Home Assistant's and the import folder's rider."""
    facts = page_facts.get()
    if facts:
        return facts['ownerId']
    try:
        row = query_db('SELECT id FROM Rider WHERE isDefault=1 ORDER BY id LIMIT 1', one=True)
    except Exception:
        return None
    return row['id'] if row else None


def rider_id():
    """The id of the rider this request is about: the owner's, or None before there is one (the setup wizard)."""
    _in_request()
    return owner_rider_id()


def rider():
    """rider_id()'s Rider row, or None."""
    rid = rider_id()
    return query_db('SELECT * FROM Rider WHERE id=?', [rid], one=True) if rid is not None else None


def viewable(want, friends=False):
    """How ?rider=want (or a form's rider) may be shown: a View, or None when it may not be.
      OWN      the request's own rider, which is also the answer for no want at all ('' or None)
      FRIEND   a friend's rider, made by friend sync: shown, never changed (services/friend_rides)
      FRIENDS  only with friends=True (the dashboard's and Activities' ?rider=friends): every friend's rider together, None until one has synced
    None for anything else: not a number, no such rider, or a leftover athlete who lives here but isn't the owner. The caller decides what that means: most pages
    show the request's own rider instead, the phone's API answers 404."""
    _in_request()
    own = rider_id()
    if want is None or (isinstance(want, str) and not want.strip()):
        return View(own, OWN, (own,))
    db = get_db()
    if friends and want == FRIENDS:
        from services import friend_rides
        ids = tuple(friend_rides.friend_riders(db))
        return View(FRIENDS, FRIENDS, ids) if ids else None
    try:
        rid = int(want)
    except (TypeError, ValueError):
        return None
    if rid == own:
        return View(own, OWN, (own,))
    if not db.execute('SELECT 1 FROM Rider WHERE id=?', [rid]).fetchone():
        return None
    from services import friend_rides
    return View(rid, FRIEND, (rid,)) if friend_rides.is_friend_rider(db, rid) else None
