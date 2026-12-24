"""Gear from Garmin Connect: which bike or shoes Garmin says were used on each activity, and matching them to the athlete's own. The sync's
counterpart of services/strava_gear.py, for bikes and kit alike. Off unless Settings.garminGear is on: then nothing here asks Garmin anything,
nothing it knows is used, and new activities get the default gear as ever.

Each piece of Garmin gear (GarminGearItem) is known by Garmin's own id, so renaming it there asks nothing again. One whose name is that of just
one of the athlete's bikes or kit (or of a Strava bike or shoe matched already) is matched to it by itself; the rest are matched on the Gear page
(/gear/garmin): one of theirs, a new one, or left out. What an activity was on is kept beside it (GarminGearUse).

Which activities are looked at (GarminGearSeen): those the sync saves while this is on, and once **Check past activities** has been pressed
(Settings.garminGearPast) every one. Rules for an activity (apply):
* No gear, or only the default it was given automatically: it gets Garmin's. While its gear waits to be matched a new activity has none.
* Still on what this gave it (GarminGearSeen.given): it follows Garmin, and a change of match.
* On gear chosen by hand (gear.BY_HAND), or by anyone or anything else (gear from before Headwind kept track looks the same): left alone. The match
  page can change the latter (`replace`), never the former.
* On what its Strava export names: left alone, and asked about when Garmin says otherwise (services/merged_gear.py). One whose Strava bike was
  left out, or waits to be matched, isn't given a bike.
* Gear taken off an activity in Garmin stays on it here: a short list looks the same.
Only the live activity is on gear, never a copy set aside behind it, so no distance is counted twice. A new item starts at 0 km: Garmin's own total
is of the same activities.

Requests: one for each new activity (Lookup), or with many at once the list of gear and each item's activities; one a day for the list and one for each
active item's latest activities (recent); and each item's whole list for past activities and a full re-sync (whole), which carries on where it
stopped. A rate limit stops them all for RETRY_MINS. Nothing here ever fails a sync."""
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from services import gear, kit
from services.sports import is_ride
from services.strava_gear import RETIRE_AFTER_DAYS, guess_kind, norm

log = logging.getLogger(__name__)
TASK = 'garmin_gear'            # its TaskLog rows
JOB = 'garmin_gear_past'
NEW, MATCHED, IGNORED = 'new', 'matched', 'ignored'
BIKE, SHOES, OTHER = 'bike', 'shoes', 'other'
BULK = 20                       # more new activities than this at once: read each item's list instead of asking for every activity
RECENT = 100                    # activities the daily check reads for each item
PAGE = 1000                     # the most Garmin gives at once
FAILS = 3                       # lookups failing in a row before the sync stops trying
RETRY_MINS = 60


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS GarminGearItem (
        uuid    TEXT PRIMARY KEY,                 -- Garmin's id, without dashes
        riderId INTEGER NOT NULL,
        name    TEXT NOT NULL,
        makeModel TEXT,
        kind    TEXT NOT NULL,                    -- bike | shoes | other
        retired INTEGER NOT NULL DEFAULT 0,       -- in Garmin
        listed  INTEGER,                          -- in Garmin's list when last read; NULL: seen on an activity only
        bikeId  INTEGER, kitId INTEGER,           -- what it is matched to: a bike, or an item of kit
        status  TEXT NOT NULL DEFAULT 'new',      -- new (not matched yet) | matched | ignored (its activities get no gear)
        readAt  TEXT)                             -- the whole read (Settings.garminGearReadAt) that has read its activities''')
    db.execute('''CREATE TABLE IF NOT EXISTS GarminGearSeen (
        activityId TEXT PRIMARY KEY,              -- 'garmin_<id>', live or set aside: an activity whose gear follows Garmin
        given   INTEGER)                          -- the bike or kit it was put on because Garmin says so''')
    db.execute('''CREATE TABLE IF NOT EXISTS GarminGearUse (
        activityId TEXT NOT NULL,
        uuid    TEXT NOT NULL,
        seenAt  TEXT NOT NULL,
        PRIMARY KEY (activityId, uuid))''')


# ---------- the switch and where the reading has got to ----------
def _state(db):
    try:
        return db.execute('SELECT garminGear, garminGearPast, garminGearReadAt, garminGearRetryAt FROM Settings WHERE id=1').fetchone()
    except Exception:                                       # a bare test database
        return None


def on(db, rider_id=None):
    """The switch is on, and Gear is among the athlete's features."""
    s = _state(db)
    if not s or not s['garminGear']:
        return False
    from services import features
    return features.on('gear', rider_id) if rider_id else True


def switch(db, value):
    """Turn it on or off. Off stops a check of past activities that hasn't finished; matches and the gear given stay. Does not commit."""
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    if value:
        db.execute('UPDATE Settings SET garminGear=1 WHERE id=1')
    else:
        db.execute('''UPDATE Settings SET garminGear=0, garminGearPast=CASE WHEN garminGearReadAt IS NULL THEN garminGearPast ELSE 0 END,
                      garminGearReadAt=NULL WHERE id=1''')


def other_account(db):
    """Signed in to another Garmin account: its past activities haven't been checked, and the old one's gear isn't in its list. Does not commit."""
    db.execute('UPDATE Settings SET garminGearPast=0, garminGearReadAt=NULL, garminGearRetryAt=NULL WHERE id=1')
    db.execute('UPDATE GarminGearItem SET listed=0')


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def retry_at(db):
    """When Garmin may be asked again after a rate limit (a datetime), or None when it may be now."""
    s = _state(db)
    try:
        at = datetime.fromisoformat(s['garminGearRetryAt'])
    except (TypeError, ValueError):
        return None
    return at if at > datetime.now(timezone.utc) else None


def _is_rate_limit(e):
    """By type or whole number: the message can hold an activity's id, with 429 somewhere in it."""
    return type(e).__name__ == 'GarminConnectTooManyRequestsError' or bool(re.search(r'\b429\b', str(e)))


def _failed(db, e, what):
    """Log a failed request, and stop them all for a while when it's a rate limit. Commits. Returns whether it is one."""
    limit = _is_rate_limit(e)
    log.warning('Garmin gear: %s failed%s: %s', what, ' (rate limit)' if limit else '', e)
    if limit:
        at = datetime.now(timezone.utc) + timedelta(minutes=RETRY_MINS)
        db.execute('UPDATE Settings SET garminGearRetryAt=? WHERE id=1', [at.isoformat(timespec='seconds')])
        db.commit()
    return limit


# ---------- what Garmin says ----------
def item(g):
    """One piece of gear from Garmin, in our terms, or None when it has no id. Reads both shapes garminconnect gives: filterGear's (displayName,
    customMakeModel, gearTypeName, gearStatusName) and gear v2's (name, brand, model, gearType, status)."""
    if not isinstance(g, dict):
        return None
    uuid = str(g.get('uuid') or '').replace('-', '').strip().lower()
    if not uuid:
        return None
    text = lambda *keys: next((str(g[k]).strip() for k in keys if g.get(k) and str(g[k]).strip()), '')
    known = lambda s: '' if s.lower() in ('other', 'unknown', 'unknown bike', 'unknown shoes') else s
    model = text('customMakeModel') or ' '.join(x for x in (known(text('gearMakeName', 'brand')), known(text('gearModelName', 'model'))) if x)
    t = text('gearTypeName', 'gearType').lower()
    kind = BIKE if 'bike' in t or 'cycl' in t else SHOES if 'shoe' in t else OTHER
    return {'uuid': uuid, 'name': text('displayName', 'name') or model or f'Garmin {kind}', 'makeModel': model or None, 'kind': kind,
            'retired': int(text('gearStatusName', 'status').lower() == 'retired')}


def _items(answer):
    if answer in (None, {}):
        return []
    if not isinstance(answer, list):
        raise ValueError(f'expected a list of gear, not {type(answer).__name__}')
    return [i for i in map(item, answer) if i]


def _read_list(db, api, rider_id):
    """Garmin's list of the athlete's gear, saved. One request, or two when the sign-in didn't give the profile's number. Commits."""
    profile = getattr(api, 'profile_id', None) or (api.get_device_last_used() or {}).get('userProfileNumber')
    found = _items(api.get_gear(str(profile)))
    db.execute('UPDATE GarminGearItem SET listed=0 WHERE riderId=?', [rider_id])
    for i in found:
        _save_item(db, rider_id, i, listed=1)
    _match_by_name(db, rider_id)
    db.commit()


def _read_activities(api, uuid, whole=False):
    """[activity id] of the activities on one piece of gear: the latest RECENT, or all of them, a page at a time. A full first page that isn't
    newest first is no use as the latest, so all are read then."""
    limit = PAGE if whole else RECENT
    acts = api.get_gear_activities(uuid, limit)
    if not isinstance(acts, list):
        raise ValueError(f'expected a list of activities, not {type(acts).__name__}')
    if len(acts) >= limit and not whole:
        starts = [str(a.get('startTimeLocal') or '') for a in acts]
        return _ids(acts) if starts[0] > starts[-1] else _read_activities(api, uuid, whole=True)
    ids = _ids(acts)
    page = acts
    while len(page) >= PAGE:                                # garminconnect's own call reads the first page only
        page = api.connectapi(f'{api.garmin_connect_activities_baseurl}{uuid}/gear', params={'start': len(ids), 'limit': PAGE}) or []
        more = [i for i in _ids(page) if i not in set(ids)]
        if not more:
            break
        ids += more
    return ids


def _ids(acts):
    return [f"garmin_{a['activityId']}" for a in acts if isinstance(a, dict) and a.get('activityId')]


# ---------- keeping it ----------
def _save_item(db, rider_id, i, listed=None):
    db.execute('INSERT OR IGNORE INTO GarminGearItem (uuid, riderId, name, kind) VALUES (?,?,?,?)', [i['uuid'], rider_id, i['name'], i['kind']])
    db.execute('UPDATE GarminGearItem SET name=?, makeModel=?, kind=?, retired=?, listed=COALESCE(?, listed) WHERE uuid=?',
               [i['name'], i['makeModel'], i['kind'], i['retired'], listed, i['uuid']])


def _mine(db, rider_id, kind):
    """The athlete's bikes, or their kit, retired ones too, that a piece of Garmin gear of this kind can be matched to."""
    return gear.list_bikes(db, rider_id, include_archived=True) if kind == BIKE else kit.list_kit(db, rider_id, include_retired=True)


def _match_by_name(db, rider_id):
    """Match each new item whose name, or make and model, is that of just one of the athlete's bikes (or kit), or of a Strava bike (or shoe)
    matched already. Not when another piece of Garmin gear has that name too, or is matched to it: two pairs of the same shoes are told apart by hand."""
    items = db.execute('SELECT * FROM GarminGearItem WHERE riderId=?', [rider_id]).fetchall()
    fresh = [i for i in items if i['status'] == NEW]
    if not fresh:
        return
    names = {}                                              # {(is a bike, name): {gear ids}}
    for is_bike in (True, False):
        have = _mine(db, rider_id, BIKE if is_bike else OTHER)
        ids = {g['id'] for g in have}
        for g in have:
            for n in (g['name'], f"{g['brand'] or ''} {g['model'] or ''}" if g['brand'] and g['model'] else ''):
                names.setdefault((is_bike, norm(n)), set()).add(g['id'])
        q = "SELECT name, NULL AS label, bikeId AS id FROM StravaBike" if is_bike else 'SELECT name, label, kitId AS id FROM StravaKit'
        for s in db.execute(f"{q} WHERE riderId=? AND status='matched'", [rider_id]):
            if s['id'] in ids:
                for n in (s['name'], s['label']):
                    names.setdefault((is_bike, norm(n)), set()).add(s['id'])
    calls = lambda i: {norm(i['name']), norm(i['makeModel'])} - {''}
    taken = {(i['kind'] == BIKE, i['bikeId'] if i['kind'] == BIKE else i['kitId']) for i in items if i['status'] == MATCHED}
    for i in fresh:
        is_bike = i['kind'] == BIKE
        fits = set().union(*(names.get((is_bike, n), set()) for n in calls(i)))
        if len(fits) != 1 or (is_bike, *fits) in taken or \
                any(o['uuid'] != i['uuid'] and (o['kind'] == BIKE) == is_bike and calls(o) & calls(i) for o in items):
            continue
        _match(db, i, *fits)


def _match(db, i, gear_id, status=MATCHED):
    db.execute('UPDATE GarminGearItem SET bikeId=?, kitId=?, status=? WHERE uuid=?',
               [gear_id if i['kind'] == BIKE else None, None if i['kind'] == BIKE else gear_id, status, i['uuid']])


def _in_scope(db, ids):
    """The activities among these whose gear follows Garmin: every one here once past ones are checked, else those already followed."""
    past = _state(db)['garminGearPast']
    out = set()
    for n in range(0, len(ids), 400):
        chunk = ids[n:n + 400]
        q = ','.join('?' * len(chunk))
        out.update(r[0] for r in db.execute(f'SELECT activityId FROM GarminGearSeen WHERE activityId IN ({q})', chunk))
        if past:
            out.update(r[0] for r in db.execute(f'''SELECT id FROM Activity WHERE id IN ({q}) UNION SELECT originId FROM Activity WHERE originId IN ({q})
                                                    UNION SELECT id FROM ActivityDuplicate WHERE status='parked' AND id IN ({q})''', chunk * 3))
    return out


def _record_list(db, i, ids, since):
    """What one item's list says. An activity new to it has moved there from any other gear of the same kind not itself confirmed since this
    reading began (`since`). Commits."""
    now = _now()
    keep = _in_scope(db, ids)
    for aid in ids:
        if aid not in keep:
            continue
        db.execute('INSERT OR IGNORE INTO GarminGearSeen (activityId) VALUES (?)', [aid])
        if not db.execute('UPDATE GarminGearUse SET seenAt=? WHERE activityId=? AND uuid=?', [now, aid, i['uuid']]).rowcount:
            db.execute('''DELETE FROM GarminGearUse WHERE activityId=? AND seenAt<? AND uuid IN (SELECT uuid FROM GarminGearItem WHERE kind=?)''',
                       [aid, since, i['kind']])
            db.execute('INSERT INTO GarminGearUse (activityId, uuid, seenAt) VALUES (?,?,?)', [aid, i['uuid'], now])
    db.commit()


# ---------- a new activity ----------
class Lookup:
    """Garmin's gear for the activities one sync saves. ask() makes the request, before anything is written; arrived() then uses its answer."""

    def __init__(self, db, api, rider_id):
        self.db, self.api, self.rider_id = db, api, rider_id
        self.fails, self.lists = 0, None                    # lists: {activity id: [items]}, read all at once

    def _may(self):
        return self.fails < FAILS and on(self.db, self.rider_id) and not retry_at(self.db)

    def expect(self, n):
        """n activities are about to be saved: many are cheaper read by gear. If that fails they get the defaults, and a whole read is owed."""
        if self.lists is not None or n <= BULK or not self._may():
            return
        db, lists = self.db, {}
        try:
            _read_list(db, self.api, self.rider_id)
            for r in db.execute('SELECT * FROM GarminGearItem WHERE riderId=? AND listed=1', [self.rider_id]).fetchall():
                i = {k: r[k] for k in ('uuid', 'name', 'makeModel', 'kind', 'retired')}
                for aid in _read_activities(self.api, r['uuid'], whole=True):
                    lists.setdefault(aid, []).append(i)
            self.lists = lists
        except Exception as e:
            db.rollback()
            _failed(db, e, 'reading the gear lists')
            db.execute('UPDATE Settings SET garminGearReadAt=? WHERE id=1', [_now()])
            db.commit()
            self.fails = FAILS

    def ask(self, garmin_id):
        """The gear Garmin has on this activity ([] for none), or None when it isn't known: off, limited or failed. Never raises."""
        try:
            if self.lists is not None:
                return self.lists.get(f'garmin_{garmin_id}', []) if on(self.db, self.rider_id) else None
            if not self._may():
                return None
            found = _items(self.api.get_activity_gear(garmin_id))
            self.fails = 0
            return found
        except Exception as e:
            self.fails += 1
            _failed(self.db, e, f'the gear of activity {garmin_id}')
            return None


def arrived(db, act_id, rider_id, found):
    """An activity from Garmin has just been saved (and perhaps set aside behind another recording): keep what ask() found and put it on that gear.
    Returns whether it should get the default gear (gear.on_ride_added's stamp). Never raises. Does not commit."""
    try:
        if not on(db, rider_id):
            return True
        db.execute('INSERT OR IGNORE INTO GarminGearSeen (activityId) VALUES (?)', [act_id])      # a failed lookup is put right by the daily check
        if not found:
            return True
        db.execute('DELETE FROM GarminGearUse WHERE activityId=?', [act_id])
        for i in found:
            _save_item(db, rider_id, i)
            db.execute('INSERT OR IGNORE INTO GarminGearUse (activityId, uuid, seenAt) VALUES (?,?,?)', [act_id, i['uuid'], _now()])
        _match_by_name(db, rider_id)
        apply(db, rider_id, only=act_id)
        return not any(_says(r['pick']) for r in _followed(db, rider_id, only=act_id))
    except Exception:
        log.warning('Garmin gear for %s failed: it gets the default', act_id, exc_info=True)
        return True


# ---------- the daily check, past activities ----------
def recent(db, api, rider_id):
    """The daily check: the list of gear, and the latest activities of each item in use. Returns a line for the task log, or None when there's nothing
    to say. Never raises. Commits."""
    if not on(db, rider_id):
        return None
    if _state(db)['garminGearReadAt']:
        return whole(db, api, rider_id)                     # one is owed or unfinished: it covers these too
    if retry_at(db):
        return 'Headwind did not check the gear, because Garmin asked it to send fewer requests.'
    since = _now()
    try:
        _read_list(db, api, rider_id)
        for i in _to_read(db, rider_id, 'AND retired=0'):
            if not on(db, rider_id):
                return None
            _record_list(db, i, _read_activities(api, i['uuid']), since)
    except Exception as e:
        db.rollback()
        limit = _failed(db, e, 'the daily check')
        _apply_safely(db, rider_id)
        return f"Headwind did not check the gear. Cause: {'Garmin asked Headwind to send fewer requests' if limit else 'Garmin did not answer'}."
    n = _apply_safely(db, rider_id)
    return _moved_line(n) if n else None


def _moved_line(n):
    return f"{n:,} activit{'y' if n == 1 else 'ies'} now {'has' if n == 1 else 'have'} the gear from Garmin."


def _to_read(db, rider_id, extra=''):
    return db.execute(f'SELECT * FROM GarminGearItem WHERE riderId=? AND COALESCE(listed, 1)=1 {extra} ORDER BY retired, uuid', [rider_id]).fetchall()


def start_past(db):
    """Bring every activity here into it, and owe a whole read: the one under way if it was for past ones too. Does not commit."""
    db.execute('''UPDATE Settings SET garminGearReadAt=CASE WHEN garminGearPast=1 AND garminGearReadAt IS NOT NULL THEN garminGearReadAt ELSE ? END,
                  garminGearPast=1 WHERE id=1''', [_now()])


def whole(db, api, rider_id, begin=False):
    """Read every item's whole list, carrying on from where the last one stopped (Settings.garminGearReadAt: when it began). `begin`: start one if none
    is owed. Returns a line for the task log, or None. Never raises. Commits."""
    if not on(db, rider_id):
        return None
    since = _state(db)['garminGearReadAt']
    if not since:
        if not begin:
            return None
        since = _now()
        db.execute('UPDATE Settings SET garminGearReadAt=? WHERE id=1', [since])
        db.commit()
    done = left = 0
    problem = 'Garmin asked Headwind to slow down' if retry_at(db) else None
    if not problem:
        try:
            _read_list(db, api, rider_id)
            items = _to_read(db, rider_id)
            left = len(items)
            for i in items:
                if i['readAt'] != since:
                    if not on(db, rider_id):
                        return 'Gear from Garmin is off.'
                    _record_list(db, i, _read_activities(api, i['uuid'], whole=True), since)
                    db.execute('UPDATE GarminGearItem SET readAt=? WHERE uuid=?', [since, i['uuid']])
                    db.commit()
                done += 1
        except Exception as e:
            db.rollback()
            problem = 'Garmin asked Headwind to slow down' if _failed(db, e, 'reading the gear lists') else 'Garmin did not answer'
    n = _apply_safely(db, rider_id)
    line = _moved_line(n)
    if problem:
        return f"{problem} after {done} of {left or '?'} pieces of gear. Headwind reads the others at a later sync. {line}"
    db.execute('UPDATE Settings SET garminGearReadAt=NULL WHERE id=1 AND garminGearReadAt=?', [since])
    db.commit()
    wait = pending(db, rider_id)
    return f"Headwind read {done} piece{'' if done == 1 else 's'} of gear in Garmin. {line}" + \
        (f" {wait} to match on the Gear page." if wait else '')


def resume(db, api, rider_id):
    """After a sync: carry on with a whole read that's owed, unless its job is on it or Garmin wants us to wait."""
    from services import jobs, tasks
    if not on(db, rider_id) or not _state(db)['garminGearReadAt'] or retry_at(db) or jobs.active(db, JOB):
        return
    with tasks.run(db, TASK, 'Garmin gear') as t:
        t.result = whole(db, api, rider_id)


# ---------- putting activities on it ----------
def _followed(db, rider_id, only=None):
    """The athlete's live activities whose gear follows Garmin, each with what Garmin says (pick, uses: rows of GarminGearItem) and what Strava does
    (strava: [(status, gear id)]). A Garmin activity set aside stands for the one kept, unless that is from Garmin too."""
    cols = 'a.id, a.sportType, a.bikeId, a.bikeAuto, a.kitId, a.kitAuto, substr(a.startDateLocal,1,10) AS day, s.activityId AS gid, s.given'
    where, args = 'a.riderId=?', [rider_id]
    if only:
        where += ' AND s.activityId=?'; args.append(only)
    acts = {}
    for join in ('Activity a ON a.id = s.activityId', 'Activity a ON a.originId = s.activityId',
                 "ActivityDuplicate d ON d.id = s.activityId AND d.status = 'parked' JOIN Activity a ON a.id = d.primaryId"):
        for r in db.execute(f'SELECT {cols} FROM GarminGearSeen s JOIN {join} WHERE {where}', args):
            acts.setdefault(r['id'], dict(r, uses=[], strava=[], pick=None))
    if not acts:
        return []
    by_gid = {}
    for a in acts.values():
        by_gid.setdefault(a['gid'], []).append(a)
    q, args = 'SELECT u.activityId, u.seenAt, i.* FROM GarminGearUse u JOIN GarminGearItem i ON i.uuid = u.uuid WHERE i.riderId=?', [rider_id]
    if only:
        q += ' AND u.activityId=?'; args.append(only)
    for u in db.execute(q, args):
        for a in by_gid.get(u['activityId'], ()):
            a['uses'].append(u)
    one, args = '', [rider_id]
    if only:
        one = f" AND x.id IN ({','.join('?' * len(acts))})"; args += list(acts)
    for r in db.execute(f'''SELECT x.id, sb.status AS bikeStatus, sb.bikeId, sk.status AS kitStatus, sk.kitId FROM
                              (SELECT id, id AS src, riderId FROM Activity UNION ALL
                               SELECT primaryId, id, riderId FROM ActivityDuplicate WHERE status='parked') x
                            JOIN StravaGear g ON g.activityId = x.src
                            LEFT JOIN StravaBike sb ON sb.riderId = x.riderId AND sb.name = g.gear
                            LEFT JOIN StravaKit sk ON sk.riderId = x.riderId AND sk.name = g.gear
                            WHERE x.riderId=?{one}''', args):
        a = acts.get(r['id'])
        if a:
            a['strava'].append((r['bikeStatus'], r['bikeId']) if is_ride(a['sportType']) else (r['kitStatus'], r['kitId']))
    for a in acts.values():
        a['ride'] = is_ride(a['sportType'])
        a['cur'], a['auto'] = (a['bikeId'], a['bikeAuto']) if a['ride'] else (a['kitId'], a['kitAuto'])
        a['pick'] = _pick(a)
    return list(acts.values())


def _target(i):
    """What a piece of Garmin gear is matched to, or None."""
    return (i['bikeId'] if i['kind'] == BIKE else i['kitId']) if i['status'] == MATCHED else None


def _pick(a):
    """The one of an activity's Garmin gear that counts: a bike for a ride, anything else for the rest. Of several: matched before waiting before
    left out, what it is on already, shoes before other gear, and the latest seen."""
    fits = [i for i in a['uses'] if (i['kind'] == BIKE) == a['ride']]
    fits.sort(key=lambda i: (i['seenAt'], i['uuid']), reverse=True)
    fits.sort(key=lambda i: ((MATCHED, NEW, IGNORED).index(i['status']), a['given'] is None or _target(i) != a['given'], i['kind'] == OTHER))
    return fits[0] if fits else None


def _says(i):
    """Whether this gear answers what the activity was on, so no default belongs there. A bike or shoes do, waiting to be matched or left out too (on
    loan, say); other gear only once matched (a hydration pack says nothing about the shoes)."""
    return i is not None and (i['status'] == MATCHED or i['kind'] != OTHER)


def _verdict(a):
    """What to do with an activity: 'give' or 'adopt' its pick's match, 'clear' what was given; or why it stays: 'strava' (its Strava gear
    differs), 'hand', 'other' (on gear that may have been chosen), None (nothing to do)."""
    i, cur, auto = a['pick'], a['cur'], a['auto']
    ours = a['given'] is not None and cur == a['given'] and auto != gear.BY_HAND
    if i is None or i['status'] == NEW:
        return None
    if i['status'] == IGNORED:
        return 'clear' if ours else None
    want = _target(i)
    if want is None:
        return None
    default = gear._auto(cur, auto)
    if cur == want:
        return 'adopt' if default and not ours else None    # the default was right: it follows Garmin from here
    if auto == gear.BY_HAND:
        return 'hand'
    if cur is not None and any(s == MATCHED and g == cur for s, g in a['strava']):
        return 'strava'
    if cur is None and a['ride'] and any(s in (NEW, IGNORED) for s, _ in a['strava']):
        return None                                         # its Strava bike was left out, or is still to match
    if ours or default or (cur is None and auto is None):
        return 'give'
    return 'hand' if cur is None else 'other'               # had a default and has none: taken off by hand


def apply(db, rider_id, only=None, replace=False):
    """Put the activities that follow Garmin on its gear, by the rules above. replace: those on gear that may have been chosen too ('other').
    Returns how many changed gear. Does not commit."""
    moves, n = {}, 0
    for a in _followed(db, rider_id, only):
        v = _verdict(a)
        if v in ('give', 'adopt', 'clear') or (replace and v == 'other'):
            moves.setdefault((a['ride'], None if v == 'clear' else _target(a['pick'])), []).append((a, v != 'adopt'))
    for (ride, gid), rows in moves.items():
        if gid and not (gear.get_bike(db, gid) if ride else kit.get(db, gid)):
            continue
        col = 'bikeAuto' if ride else 'kitAuto'
        db.executemany(f'UPDATE Activity SET {col}=NULL WHERE id=?', [[a['id']] for a, _ in rows])     # first: no longer a default (gear.ebike_sport)
        db.executemany('UPDATE GarminGearSeen SET given=? WHERE activityId=?', [[gid, a['gid']] for a, _ in rows])
        ids = [a['id'] for a, _ in rows]
        (gear.set_rides_bike if ride else kit.set_activities_kit)(db, ids, gid)
        n += sum(changed for _, changed in rows)
    if n and not only:
        gear.evaluate_alerts(db, rider_id=rider_id)         # for one just arrived, gear.on_ride_added does
    return n


def _apply_safely(db, rider_id):
    try:
        n = apply(db, rider_id)
        db.commit()
        return n
    except Exception:
        db.rollback()
        log.warning('Putting activities on their Garmin gear failed', exc_info=True)
        return 0


def named(db, rider_id):
    """The activities whose gear Garmin says, matched or not: not for a default (gear.apply_defaults). None while it's off."""
    return {a['id'] for a in _followed(db, rider_id) if _says(a['pick'])} if on(db, rider_id) else set()


def disputed(db, rider_id):
    """{activity id: gear id Garmin says} for those on what their Strava export names while Garmin says otherwise (services/merged_gear.py). None
    while it's off."""
    return {a['id']: _target(a['pick']) for a in _followed(db, rider_id) if _verdict(a) == 'strava'} if on(db, rider_id) else {}


def forget(db, what, gear_id):
    """A bike ('bike') or item of kit ('kit') is being deleted: its Garmin gear waits to be matched again. Does not commit."""
    try:
        gone = [r[0] for r in db.execute(f'SELECT uuid FROM GarminGearItem WHERE {what}Id=?', [gear_id])]
        db.execute(f"UPDATE GarminGearItem SET {what}Id=NULL, status='new' WHERE {what}Id=?", [gear_id])
        db.executemany('UPDATE GarminGearSeen SET given=NULL WHERE given=? AND activityId IN (SELECT activityId FROM GarminGearUse WHERE uuid=?)',
                       [[gear_id, u] for u in gone])
    except Exception:                                       # no such table (a bare test database)
        log.debug('Unmatching Garmin gear from deleted gear failed', exc_info=True)


# ---------- the match page ----------
def pending_sql(rider):
    """pending()'s count, for the notices bar (services/notices): 0 with the switch off, but it doesn't look at the Gear feature. rider: SQL for
    the athlete's id."""
    return f"""SELECT COUNT(*) FROM GarminGearItem i WHERE riderId={rider} AND status='new' AND (SELECT garminGear FROM Settings WHERE id=1)
               AND EXISTS (SELECT 1 FROM GarminGearUse u WHERE u.uuid = i.uuid)"""


def pending(db, rider_id):
    """How many pieces of Garmin gear with activities here wait to be matched. 0 while it's off."""
    if not on(db, rider_id):
        return 0
    return db.execute(pending_sql('?'), [rider_id]).fetchone()[0]


def overview(db, rider_id):
    """(rows, strava): every piece of Garmin gear with its activities and what the page should suggest, those to match first; and how many activities
    are on their Strava gear while Garmin says otherwise."""
    acts = _followed(db, rider_id)
    mine = {k: {g['id'] for g in _mine(db, rider_id, k)} for k in (BIKE, OTHER)}
    stale = (gear.today() - timedelta(days=RETIRE_AFTER_DAYS)).isoformat()
    by_item = {}
    for a in acts:
        for i in a['uses']:
            if (i['kind'] == BIKE) == a['ride']:
                by_item.setdefault(i['uuid'], []).append(a)
    out = []
    for i in db.execute("SELECT * FROM GarminGearItem WHERE riderId=? ORDER BY status != 'new', kind, retired, name COLLATE NOCASE", [rider_id]).fetchall():
        rows = by_item.get(i['uuid'], [])
        if not rows and i['listed'] == 0:
            continue                                        # gone from Garmin, and nothing here was on it
        have = mine[BIKE if i['kind'] == BIKE else OTHER]
        on_now = Counter(a['cur'] for a in rows if a['cur'] in have and not gear._auto(a['cur'], a['auto']))
        likely, n = on_now.most_common(1)[0] if on_now else (None, 0)
        if i['status'] == MATCHED and _target(i) in have:
            choice = str(_target(i))
        elif i['status'] == IGNORED:
            choice = 'ignore'
        elif likely and n * 2 > sum(on_now.values()):
            choice = str(likely)
        else:
            choice = 'new' if rows else 'later'
        want = int(choice) if choice.isdigit() else None
        days = [a['day'] for a in rows if a['day']]
        sports = Counter(a['sportType'] or 'Ride' for a in rows)
        out.append({'uuid': i['uuid'], 'name': i['name'], 'makeModel': i['makeModel'] if norm(i['makeModel']) != norm(i['name']) else None,
                    'what': i['kind'], 'status': i['status'], 'choice': choice, 'was': _was(i), 'kind': _guess_kind(sports) if i['kind'] == BIKE else i['kind'],
                    'retire': bool(i['retired'] or (days and max(days) < stale)), 'n': len(rows), 'first': min(days, default=None), 'last': max(days, default=None),
                    'elsewhere': sum(1 for a in rows if a['pick']['uuid'] == i['uuid'] and want and a['cur'] != want
                                     and _verdict(dict(a, pick={**dict(a['pick']), 'status': MATCHED, 'bikeId': want, 'kitId': want})) == 'other')})
    return out, sum(_verdict(a) == 'strava' for a in acts)


def _guess_kind(sports):
    """guess_kind for a bike Garmin has: strava_gear's, from the rides alone, and mountain or gravel when most of them are."""
    for sport, k in (('MountainBikeRide', 'mtb'), ('GravelRide', 'gravel')):
        if sports[sport] * 2 > sum(sports.values()):
            return k
    return guess_kind('', sports)


def _was(i):
    return f"{i['status']}:{_target(i) or ''}"


def save(db, rider_id, choices, replace=False):
    """choices = {uuid: {'match': 'new' | 'ignore' | 'later' | gear id, 'was': the row's as the page showed it, 'kind', 'retired'}}. Makes the new
    gear, remembers each match and moves the activities to follow it. A form sent twice, or from a page since out of date, is refused rather than make
    the same gear again. Returns {'created': [names], 'moved': n}. Raises ValueError. Does not commit."""
    items = {i['uuid']: i for i in db.execute('SELECT * FROM GarminGearItem WHERE riderId=?', [rider_id])}
    created, retire = [], []
    for uuid, c in choices.items():
        i, match = items.get(uuid), str(c.get('match') or 'later')
        if not i or match == 'later':
            continue
        if c.get('was') is not None and c['was'] != _was(i):
            raise ValueError(f"{i['name']} got a match after you opened this page. Check it and save again")
        is_bike = i['kind'] == BIKE
        if match == 'new':
            if is_bike:
                gid = gear.create_bike(db, rider_id, i['name'], c.get('kind') or 'other')
            else:
                gid = kit.create(db, rider_id, i['name'], c.get('kind') or i['kind'])
            created.append(i['name'])
            if c.get('retired'):
                retire.append((is_bike, gid))
        elif match == 'ignore':
            gid = None
        else:
            gid = int(match) if match.isdigit() else None
            if gid not in {g['id'] for g in _mine(db, rider_id, i['kind'])}:
                raise ValueError(f"select {'a bike' if is_bike else 'gear'} for {i['name']}")
        _match(db, i, gid, MATCHED if gid else IGNORED)
    moved = apply(db, rider_id, replace=replace)
    for is_bike, gid in retire:
        (gear.archive_bike if is_bike else kit.retire)(db, gid)
    return {'created': created, 'moved': moved}
