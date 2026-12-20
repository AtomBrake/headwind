"""Whose data a request is about: the one place that decides it. A route never picks a rider itself.

rider_id() is the rider the request is about: the owner (the isDefault rider), since each Headwind is one person's. For "is this the owner?"
on screen there's page_facts' ownerId, and for what really belongs to the instance (the feed a friend's Headwind reads, the Home Assistant
sensors) there's owner_rider_id(), the one thing here that also works outside a request.

viewable(want) says whether ?rider=N, or a form's rider, may be shown, and how.

Each Headwind is one person's: another athlete who lives here is a leftover from the mode with several athletes, which
is gone: shown nowhere but their own page and the notice on the owner's profile, where they can be moved to a Headwind of their own or
deleted. Every query that reads every Rider, or every athlete's rows, keeps to shown(), which also works outside a request.

Only inside a request (but owner_rider_id). Background work (the Garmin loops, MQTT, the jobs) is handed its rider as an argument instead, so both raise there: a
caller that was missed fails loudly rather than quietly working on the owner's data."""
from collections import namedtuple

from flask import has_request_context, request

from database import get_db, query_db
from services import page_facts

OWN, FRIEND, FRIENDS = 'own', 'friend', 'friends'

# The athletes a page or list may show: the owner and friends' athletes (made by friend sync). A leftover is neither. Plain SQL, so it works
# outside a request too (MQTT, the jobs); shown() is the way to use it.
SHOWN_RIDERS_SQL = ('(SELECT id FROM Rider WHERE id=(SELECT id FROM Rider WHERE isDefault=1 ORDER BY id LIMIT 1) '
                    'OR id IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL))')


def shown(column='riderId', or_none=False):
    """'<column> IN (the owner and friends' athletes)', for a query that reads every Rider, or every athlete's activities, efforts, routes or
    exports: 'WHERE ' + whose.shown('a.riderId'). A row with no rider (NULL) isn't shown, unless or_none (a saved route from before routes
    had athletes is the instance's)."""
    cond = f'{column} IN {SHOWN_RIDERS_SQL}'
    return f'({column} IS NULL OR {cond})' if or_none else cond


def leftovers_row(db, table, row_id):
    """True when this row (an Activity, PlannedRoute, Bike or Kit, by id) is a leftover's."""
    return bool(db.execute(f'SELECT 1 FROM "{table}" WHERE id=? AND riderId IS NOT NULL AND NOT {shown()}', [row_id]).fetchone())


def hide_leftovers(bp, **tables):
    """A blueprint's pages answer 404 for a leftover's row, as for an id that isn't there: whose.hide_leftovers(bp, rid='Activity') checks
    the rid in each of its URLs. No list leads to one, and the athlete's own page says how to move them out."""
    @bp.before_request
    def _not_a_leftovers():
        from flask import abort
        args = request.view_args or {}
        for arg, table in tables.items():
            if args.get(arg) is not None and leftovers_row(get_db(), table, str(args[arg]) if table == 'Activity' else args[arg]):
                abort(404)


def leftovers(db):
    """[{id, name, activities}] of the leftovers (athletes who live here but aren't the owner), by name. [] on every Headwind but one that
    upgraded from the mode with several athletes. For the notice on the owner's profile, the pointer to it and the warning at start-up."""
    return [dict(r) for r in db.execute(f'''SELECT r.id, r.name, (SELECT COUNT(*) FROM Activity a WHERE a.riderId = r.id) AS activities
                                             FROM Rider r WHERE NOT {shown('r.id')} ORDER BY r.name COLLATE NOCASE, r.id''')]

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


# Each person keeps one colour wherever several are drawn (the heatmap, an activity done together and its compare view): the owner the
# accent, everyone else the next of these along, in people()'s order
PERSON_COLOURS = ('--c-blue', '--c-green', '--c-pink', '--c-yellow', '--c-violet', '--c-teal', '--c-sky', '--c-lime', '--c-purple', '--c-red')
_WITH_LINE = f'FROM Activity a JOIN ActivityTrack t ON t.activityId = a.id WHERE t.line IS NOT NULL AND {shown("a.riderId")}'


def people():
    """The athletes whose tracks can be drawn, each with their colour: the request's own rider first, then friends (their activities came in
    by friend sync), each but the first only once they have a line to draw. [{id, name, isDefault, isFriend, colour}]"""
    _in_request()
    everyone = colours()
    rows = query_db(f'''
        SELECT r.id, r.name, r.isDefault, f.id IS NOT NULL AS isFriend
        FROM Rider r LEFT JOIN Friend f ON f.riderId = r.id
        WHERE r.id = ? OR EXISTS (SELECT 1 {_WITH_LINE} AND a.riderId = r.id)
        ORDER BY isFriend, r.isDefault DESC, r.name COLLATE NOCASE
    ''', [rider_id()])
    return [dict(r, colour=everyone.get(r['id'], '--c-grey')) for r in rows]


def colours():
    """{rider id: colour} for everyone shown, a line drawn yet or not, so nobody's changes as tracks arrive: the owner the accent, the
    friends' athletes the next of PERSON_COLOURS in turn, by name."""
    rows = query_db(f'''SELECT r.id, r.isDefault FROM Rider r LEFT JOIN Friend f ON f.riderId = r.id WHERE {shown("r.id")}
                       ORDER BY f.id IS NOT NULL, r.isDefault DESC, r.name COLLATE NOCASE, r.id''')
    out, n = {}, 0
    for r in rows:
        if r['isDefault']:
            out[r['id']] = '--accent'
        else:
            out[r['id']] = PERSON_COLOURS[n % len(PERSON_COLOURS)]
            n += 1
    return out


def colour_of(rider_id_, everyone=None):
    """A rider's colour (people()): '--accent' for the owner, '--c-grey' for anyone not shown. everyone: colours(), read once a request."""
    return (everyone if everyone is not None else colours()).get(rider_id_, '--c-grey')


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
