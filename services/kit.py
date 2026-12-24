"""Kit: the gear that isn't a bike. Shoes first, then wetsuits, skis, boards, boats and anything else an activity is done in or on. Bikes and
their parts stay in services/gear.py; this is the same idea for every other sport, without the parts.

Design rules, as for bikes:
* Distance and time are COMPUTED, never stored: an item's distance is its starting distance plus the distance of the activities it's on, so
  moving an activity to other shoes corrects both pairs at once.
* Each rider has a default item per sport (KitDefault: runs -> road shoes, hikes -> boots), and can have one for commutes (COMMUTE), given to
  a new activity when it arrives (stamp_new_activity, from gear.on_ride_added, which every ingest path calls): the commute one first, then the
  sport's. Changing a default later never rewrites history. An item given that way is remembered (Activity.kitAuto), so ticking Commute or
  changing the sport picks again (regear); one chosen by hand stays. Bikes follow the same rules (gear.pick_bike).
* An item can have a "replace at" distance (running shoes: about 500-800 km). Passing 90% of it, then 100% and 125%, raises an alert once
  each (KitAlert), through the same notifications and Home Assistant push as bike parts (gear.evaluate_alerts). An item with its warnings
  off (Kit.noWarnings, as Bike.noWarnings) keeps its wear but raises no alert and stays off the due lists.
* Retiring an item keeps its history and its activities; it stops being a default and stops alerting, and the pickers list it last, marked retired, for old activities.
* Rides never get kit: they have a bike (Activity.bikeId). Kit is for everything else (services/sports.is_ride says which is which).
"""
import logging
from datetime import date

from services import sports

log = logging.getLogger(__name__)

KINDS = [('shoes', 'Shoes'), ('wetsuit', 'Wetsuit'), ('skis', 'Skis'), ('snowboard', 'Snowboard'), ('board', 'Board'), ('boat', 'Kayak, canoe or boat'),
         ('other', 'Other')]
KIND_ICONS = {'shoes': '👟', 'wetsuit': '🤿', 'skis': '⛷️', 'snowboard': '🏂', 'board': '🏄', 'boat': '🛶', 'other': '🎒'}
REPLACE_DEFAULT_M = {'shoes': 700_000}       # running shoes are usually done somewhere between 500 and 800 km
SOON, DUE, OVERDUE = 0.9, 1.0, 1.25
LEVEL_ORDER = {'ok': 0, 'soon': 1, 'due': 2, 'overdue': 3}
# The sports a default can be set for: every one of the tree but the rides, which have a bike (services/sports.TREE)
DEFAULT_SPORTS = [s for s in sports.SPORTS if not sports.is_ride(s)]
# Families whose sports share their kit: a trail run with no default of its own takes the runs' shoes, a pool swim the swims' goggles. Not the
# others: a kayak isn't a surfboard, nor squash a tennis racket.
SHARED_KIT = ('run', 'walk', 'swim')
COMMUTE = 'Commute'          # a default for commutes (Activity.commute), kept beside the sports' (KitDefault, gear's BikeDefault)


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS Kit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, riderId INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'shoes', name TEXT NOT NULL, brand TEXT, model TEXT,
        boughtOn TEXT, startMeters REAL DEFAULT 0, replaceAtM REAL, notes TEXT, retiredOn TEXT, createdAt TEXT DEFAULT (datetime('now')))''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_kit_rider ON Kit(riderId)')
    db.execute('''CREATE TABLE IF NOT EXISTS KitDefault (
        riderId INTEGER NOT NULL, sport TEXT NOT NULL, kitId INTEGER NOT NULL, PRIMARY KEY (riderId, sport))''')
    db.execute('''CREATE TABLE IF NOT EXISTS KitAlert (
        kitId INTEGER NOT NULL, level TEXT NOT NULL, cycle TEXT NOT NULL, notifiedAt TEXT DEFAULT (datetime('now')), PRIMARY KEY (kitId, level, cycle))''')
    act = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    if 'kitId' not in act:
        db.execute('ALTER TABLE Activity ADD COLUMN kitId INTEGER')
    db.execute('CREATE INDEX IF NOT EXISTS idx_activity_kit ON Activity(kitId)')
    if 'kitAuto' not in act:                    # the item stamp_new_activity gave it (0: it looked and found none), as gear's bikeAuto
        db.execute('ALTER TABLE Activity ADD COLUMN kitAuto INTEGER')
    kit = {r[1] for r in db.execute('PRAGMA table_info(Kit)').fetchall()}
    if 'photo' not in kit:
        db.execute('ALTER TABLE Kit ADD COLUMN photo TEXT')
    if 'noWarnings' not in kit:                 # 1: it still wears against its replace-at, but is left off the due lists and raises no alerts
        db.execute('ALTER TABLE Kit ADD COLUMN noWarnings INTEGER NOT NULL DEFAULT 0')


def _clean(s, n=80):
    s = (s or '').strip()
    return s[:n] or None


def _num(v, name):
    if v in (None, ''):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number')
    if x < 0:
        raise ValueError(f'{name} is not in the permitted range')
    return x


def _date(v):
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise ValueError('that date is not valid')


def _req_name(v):
    v = _clean(v)
    if not v:
        raise ValueError('enter a name')
    return v


def kind_label(kind):
    return dict(KINDS).get(kind, 'Other')


def sport_key(sport):
    """The sport a default is kept under: Strava's "Trail Run" and Headwind's TrailRun are the same."""
    return ''.join(c for c in (sport or '') if c.isalnum())


# ---------- items ----------
def create(db, rider_id, name, kind='shoes', brand=None, model=None, bought_on=None, start_meters=0, replace_m=None, notes=None, sports_=None):
    """A new item. replace_m None gives shoes the usual 700 km; 0 means never. sports_: the sports it becomes the default for. Returns its id."""
    name = _clean(name)
    if not name:
        raise ValueError('enter a name')
    kind = kind if kind in dict(KINDS) else 'other'
    replace = REPLACE_DEFAULT_M.get(kind) if replace_m is None else (_num(replace_m, 'replace at') or None)
    kid = db.execute('INSERT INTO Kit (riderId, kind, name, brand, model, boughtOn, startMeters, replaceAtM, notes) VALUES (?,?,?,?,?,?,?,?,?)',
                     [rider_id, kind, name, _clean(brand), _clean(model), _date(bought_on), _num(start_meters, 'starting distance') or 0, replace,
                      _clean(notes, 1000)]).lastrowid
    if sports_:
        set_defaults(db, kid, sports_)
    return kid


def update(db, kit_id, **f):
    cols = {'name': _req_name, 'kind': lambda v: v if v in dict(KINDS) else 'other',
            'brand': _clean, 'model': _clean, 'boughtOn': _date, 'startMeters': lambda v: _num(v, 'starting distance') or 0,
            'replaceAtM': lambda v: _num(v, 'replace at') or None, 'notes': lambda v: _clean(v, 1000), 'noWarnings': lambda v: 1 if v else 0}
    sets, args = [], []
    for k, v in f.items():
        if k in cols:
            sets.append(f'{k}=?'); args.append(cols[k](v))
    if sets:
        db.execute(f"UPDATE Kit SET {', '.join(sets)} WHERE id=?", args + [kit_id])


def get(db, kit_id):
    return db.execute('SELECT * FROM Kit WHERE id=?', [kit_id]).fetchone()


def list_kit(db, rider_id, include_retired=False):
    q = 'SELECT * FROM Kit WHERE riderId=?' + ('' if include_retired else ' AND retiredOn IS NULL') + ' ORDER BY retiredOn IS NOT NULL, kind, name COLLATE NOCASE'
    return db.execute(q, [rider_id]).fetchall()


def retire(db, kit_id, retired=True):
    """Retire (or bring back) an item. Retired, it is nobody's default and raises no alerts; its activities keep it."""
    k = get(db, kit_id)
    if not k:
        return
    if retired:
        from services import tz
        db.execute('UPDATE Kit SET retiredOn=? WHERE id=? AND retiredOn IS NULL', [tz.today().isoformat(), kit_id])
        db.execute('DELETE FROM KitDefault WHERE kitId=?', [kit_id])
    else:
        db.execute('UPDATE Kit SET retiredOn=NULL WHERE id=?', [kit_id])


def delete(db, kit_id):
    """Removes the item. Its activities simply have no kit any more; a Strava shoe matched to it is left out of later imports."""
    db.execute('UPDATE Activity SET kitId=NULL, kitAuto=NULL WHERE kitId=?', [kit_id])      # not taken off by hand
    db.execute('DELETE FROM KitDefault WHERE kitId=?', [kit_id])
    db.execute('DELETE FROM KitAlert WHERE kitId=?', [kit_id])
    try:
        db.execute("UPDATE StravaKit SET kitId=NULL, status='ignored' WHERE kitId=?", [kit_id])
    except Exception:                                       # no StravaKit table (a bare test database)
        log.debug('Unmatching Strava shoes from deleted kit failed', exc_info=True)
    from services import garmin_gear
    garmin_gear.forget(db, 'kit', kit_id)
    db.execute('DELETE FROM Kit WHERE id=?', [kit_id])


# ---------- defaults ----------
def defaults(db, rider_id):
    """{sport key: kit id} for this rider."""
    return {r['sport']: r['kitId'] for r in db.execute('SELECT sport, kitId FROM KitDefault WHERE riderId=?', [rider_id]).fetchall()}


def defaults_of(db, kit_id):
    """The sports this item is the default for, commutes (COMMUTE) first."""
    return sorted((r[0] for r in db.execute('SELECT sport FROM KitDefault WHERE kitId=?', [kit_id]).fetchall()), key=lambda k: (k != COMMUTE, k))


def set_defaults(db, kit_id, sports_):
    """Make this item the default for exactly these sports (taking them from whatever had them), and for no others."""
    k = get(db, kit_id)
    if not k:
        raise ValueError('that kit is not available')
    keys = sorted({sport_key(s) for s in sports_ or [] if sport_key(s)})
    if keys and k['retiredOn']:
        raise ValueError('a retired item cannot be a default')
    db.execute('DELETE FROM KitDefault WHERE kitId=?', [kit_id])
    for s in keys:
        db.execute('INSERT OR REPLACE INTO KitDefault (riderId, sport, kitId) VALUES (?,?,?)', [k['riderId'], s, kit_id])


def default_for(db, rider_id, sport, commute=False):
    """The item a new activity of this sport gets: the rider's one for commutes when it is one, else the sport's, and for a sport with no
    default of its own, its family's first sport's where the family shares its kit (SHARED_KIT: an indoor or trail run takes the runs', a pool
    swim the swims'). Retired items are never picked. None for none."""
    for key in _default_keys(sport, commute):
        r = db.execute('SELECT d.kitId FROM KitDefault d JOIN Kit k ON k.id = d.kitId WHERE d.riderId=? AND d.sport=? AND k.retiredOn IS NULL',
                       [rider_id, key]).fetchone()
        if r:
            return r[0]
    return None


def _default_keys(sport, commute=False):
    """The defaults default_for looks at, in order: commutes', the sport's, then its family's first sport's where the family shares its kit."""
    fam = sports.family(sport)
    first = [sport_key(sports.FAMILY_SPORTS[fam][0])] if fam in SHARED_KIT else []
    return list(dict.fromkeys(([COMMUTE] if commute else []) + [sport_key(sport)] + first))


def picks(db, rider_id):
    """{kit id: [sport keys]}: the sports (DEFAULT_SPORTS) whose new activities default_for gives each item, the family's shared default
    worked out, plus COMMUTE for the commutes' item. For the phone's kit picker (routes/api_v1._kit), which starts on the sport's item."""
    d = {r[0]: r[1] for r in db.execute('SELECT d.sport, d.kitId FROM KitDefault d JOIN Kit k ON k.id = d.kitId WHERE d.riderId=? AND k.retiredOn IS NULL',
                                        [rider_id]).fetchall()}
    out = {}
    if COMMUTE in d:
        out.setdefault(d[COMMUTE], []).append(COMMUTE)
    for s in DEFAULT_SPORTS:
        kid = next((d[k] for k in _default_keys(s) if k in d), None)
        if kid:
            out.setdefault(kid, []).append(sport_key(s))
    return out


def set_default_for(db, rider_id, sport, kit_id):
    """One line of the Gear page's defaults: activities of this sport (or commutes) get this item, or none. Does not commit."""
    key = sport_key(sport)
    if not key:
        raise ValueError('pick a sport')
    if kit_id is None:
        db.execute('DELETE FROM KitDefault WHERE riderId=? AND sport=?', [rider_id, key])
        return
    k = get(db, kit_id)
    if not k or k['riderId'] != rider_id or k['retiredOn']:
        raise ValueError('that kit is not available')
    db.execute('INSERT OR REPLACE INTO KitDefault (riderId, sport, kitId) VALUES (?,?,?)', [rider_id, key, kit_id])


# ---------- which kit did which activity ----------
def _check(db, act_ids, kit_id):
    """The activities, if the kit belongs to their rider and none of them is a ride or a friend's. Raises ValueError otherwise."""
    rows = []
    for i in range(0, len(act_ids), 500):
        chunk = act_ids[i:i + 500]
        rows += db.execute(f"SELECT id, riderId, sportType FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall()
    from services import friend_rides
    friends = {r[0] for r in db.execute(friend_rides.FRIEND_RIDERS_SQL)}
    if any(r['riderId'] in friends for r in rows):
        raise ValueError(friend_rides.REFUSED)
    if kit_id is not None:
        k = get(db, kit_id)
        if not k or any(r['riderId'] != k['riderId'] for r in rows):
            raise ValueError('that kit is the kit of a different athlete')
    if any(sports.is_ride(r['sportType']) for r in rows):
        raise ValueError('a ride has a bike, not kit')
    return [r['id'] for r in rows]


def set_activity_kit(db, act_id, kit_id, by_hand=True):
    """Set (or clear, with None) the kit on one activity. by_hand as gear.set_ride_bike's. Does not commit."""
    ids = _check(db, [act_id], kit_id)
    if not ids:
        raise ValueError('Headwind could not find that activity')
    db.execute('UPDATE Activity SET kitId=? WHERE id=?', [kit_id, act_id])
    if by_hand:
        from services.gear import BY_HAND
        db.execute('UPDATE Activity SET kitAuto=? WHERE id=?', [BY_HAND, act_id])
    evaluate_alerts_for(db, kit_id)


def set_activities_kit(db, act_ids, kit_id):
    """Put many activities on one item (or clear them). Rides are refused. Returns how many. Does not commit."""
    ids = _check(db, list(act_ids), kit_id)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        db.execute(f"UPDATE Activity SET kitId=? WHERE id IN ({','.join('?' * len(chunk))})", [kit_id] + chunk)
    evaluate_alerts_for(db, kit_id)
    return len(ids)


def stamp_new_activity(db, act_id):
    """A new activity that isn't a ride and has no kit gets the rider's default (default_for), remembered as given automatically
    (Activity.kitAuto, 0 for none) so regear can pick again. Returns the kit id given, or None."""
    a = db.execute('SELECT riderId, sportType, commute, kitId FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a or a['kitId'] or not a['riderId'] or sports.is_ride(a['sportType']):
        return None
    kid = default_for(db, a['riderId'], a['sportType'], a['commute'] == 1)
    db.execute('UPDATE Activity SET kitId=?, kitAuto=? WHERE id=?', [kid, kid or 0, act_id])
    return kid


def regear(db, act_id):
    """gear.regear for an activity that isn't a ride: the item it was given automatically is picked again for its sport and commute tick; one
    chosen since is left alone. Returns True when it changed. Does not commit."""
    from services.gear import _auto
    a = db.execute('SELECT riderId, sportType, commute, kitId, kitAuto FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a or not a['riderId'] or sports.is_ride(a['sportType']) or not _auto(a['kitId'], a['kitAuto']):
        return False
    new = default_for(db, a['riderId'], a['sportType'], a['commute'] == 1)
    if new == a['kitId']:
        return False
    db.execute('UPDATE Activity SET kitId=?, kitAuto=? WHERE id=?', [new, new or 0, act_id])
    evaluate_alerts_for(db, new)
    return True


def apply_defaults(db, rider_id, include_chosen=False, dry_run=True):
    """gear.apply_defaults for everything that isn't a ride: put past activities on the item their sport and commute tick give now. One with
    no kit, or still on the item it was given automatically, moves; one on another item only with include_chosen. One whose shoes Garmin
    names (services/garmin_gear.py) is never moved, and nothing loses its kit.
    Returns {kit id: {'none': n, 'auto': n, 'other': n}}. Does not commit."""
    from services.gear import _auto
    d = {r[0]: r[1] for r in db.execute('SELECT d.sport, d.kitId FROM KitDefault d JOIN Kit k ON k.id = d.kitId WHERE d.riderId=? AND k.retiredOn IS NULL',
                                         [rider_id]).fetchall()}
    if not d:
        return {}
    from services import garmin_gear
    garmin = garmin_gear.named(db, rider_id)
    plan, moves = {}, {}
    for r in db.execute(f'SELECT id, sportType, commute, kitId, kitAuto FROM Activity WHERE riderId=? AND NOT {sports.RIDE_SQL}', [rider_id]).fetchall():
        new = (r['commute'] == 1 and d.get(COMMUTE)) or d.get(sport_key(r['sportType']))
        if not new or new == r['kitId'] or r['id'] in garmin:
            continue
        how = 'none' if r['kitId'] is None else 'auto' if _auto(r['kitId'], r['kitAuto']) else 'other'
        plan.setdefault(new, {'none': 0, 'auto': 0, 'other': 0})[how] += 1
        if how != 'other' or include_chosen:
            moves.setdefault(new, []).append(r['id'])
    if not dry_run:
        for kid, ids in moves.items():
            set_activities_kit(db, ids, kid)
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                db.execute(f"UPDATE Activity SET kitAuto=? WHERE id IN ({','.join('?' * len(chunk))})", [kid] + chunk)
    return plan


def assign(db, rider_id, kit_id, sports_, date_from=None, date_to=None, only_unassigned=True, dry_run=False):
    """Put this item on every activity of these sports (keys or names) between two dates, as gear.assign_rides does for a bike. only_unassigned
    leaves activities that have other kit alone; dry_run only counts. Returns {'matched', 'changed'}. Does not commit."""
    from services.gear import BY_HAND, _selection_sql
    k = get(db, kit_id)
    if not k or k['riderId'] != rider_id:
        raise ValueError('that kit is not available')
    keys = {sport_key(s) for s in sports_ or []} - {''}
    if not keys:
        raise ValueError('select at least one sport')
    sel, args = _selection_sql(None, date_from, date_to)
    rows = db.execute(f'SELECT a.id, a.sportType, a.kitId FROM Activity a WHERE a.riderId=? AND {sel} AND NOT {sports.RIDE_SQL.replace("sportType", "a.sportType")}',
                      [rider_id] + args).fetchall()
    rows = [r for r in rows if sport_key(r['sportType']) in keys]
    ids = [r['id'] for r in rows if r['kitId'] != kit_id and not (only_unassigned and r['kitId'] is not None)]
    if ids and not dry_run:
        set_activities_kit(db, ids, kit_id)
    if not dry_run:                                         # those on it already too: now by choice
        db.executemany('UPDATE Activity SET kitAuto=? WHERE id=?', [[BY_HAND, i] for i in ids + [r['id'] for r in rows if r['kitId'] == kit_id]])
    return {'matched': len(rows), 'changed': len(ids)}


def choices_for(db, activity):
    """The items the activity page offers: all the rider's kit, the retired items last, since an old activity may have been in them."""
    return list_kit(db, activity['riderId'], include_retired=True) if activity['riderId'] else []


# ---------- distance, time, wear ----------
def stats(db, kit_id):
    r = db.execute('''SELECT COUNT(*) n, COALESCE(SUM(distance),0) dist, COALESCE(SUM(movingTime),0) moving, COALESCE(SUM(totalElevationGain),0) gain,
                             MAX(distance) longest, MIN(substr(startDateLocal,1,10)) first, MAX(substr(startDateLocal,1,10)) last
                      FROM Activity WHERE kitId=?''', [kit_id]).fetchone()
    by_sport = db.execute('SELECT sportType, COUNT(*) n, COALESCE(SUM(distance),0) d FROM Activity WHERE kitId=? GROUP BY sportType ORDER BY n DESC',
                          [kit_id]).fetchall()
    years = db.execute('SELECT substr(startDateLocal,1,4) y, COUNT(*) n, SUM(distance) d FROM Activity WHERE kitId=? GROUP BY y ORDER BY y', [kit_id]).fetchall()
    return {'n': r['n'], 'distance': r['dist'], 'moving': r['moving'], 'gain': r['gain'], 'longest': r['longest'], 'first': r['first'], 'last': r['last'],
            'avg_speed': (r['dist'] / r['moving']) if r['moving'] else None,
            'by_sport': [{'sport': s['sportType'], 'n': s['n'], 'distance': s['d']} for s in by_sport],
            'by_year': [{'year': y['y'], 'n': y['n'], 'distance': y['d'] or 0} for y in years]}


def all_stats(db, rider_id):
    """{kit id: {'n', 'distance', 'moving', 'first', 'last'}} for every item of the rider in one query, for the Gear page."""
    rows = db.execute('''SELECT k.id, COUNT(a.id) n, COALESCE(SUM(a.distance),0) dist, COALESCE(SUM(a.movingTime),0) moving,
                                MIN(substr(a.startDateLocal,1,10)) first, MAX(substr(a.startDateLocal,1,10)) last
                         FROM Kit k LEFT JOIN Activity a ON a.kitId = k.id WHERE k.riderId=? GROUP BY k.id''', [rider_id]).fetchall()
    return {r['id']: {'n': r['n'], 'distance': r['dist'], 'moving': r['moving'], 'first': r['first'], 'last': r['last']} for r in rows}


def odometer(db, k, used_m=None):
    if used_m is None:
        used_m = db.execute('SELECT COALESCE(SUM(distance),0) FROM Activity WHERE kitId=?', [k['id']]).fetchone()[0]
    return (k['startMeters'] or 0) + (used_m or 0)


def _level(ratio):
    if ratio is None:
        return 'ok'
    return 'overdue' if ratio >= OVERDUE else 'due' if ratio >= DUE else 'soon' if ratio >= SOON else 'ok'


def status(db, k, used_m=None):
    """{'meters', 'ratio', 'level'}: how far the item has gone against its replace-at distance. A retired item is always 'ok'."""
    m = odometer(db, k, used_m)
    ratio = m / k['replaceAtM'] if k['replaceAtM'] else None
    return {'meters': m, 'ratio': ratio, 'level': 'ok' if k['retiredOn'] else _level(ratio)}


def due_items(db, rider_id, include_soon=True):
    """The rider's kit that needs replacing (or soon will), worst first: [{'kit', 'status'}]. An item with its warnings off (Kit.noWarnings)
    is left out."""
    used = all_stats(db, rider_id)
    out = []
    for k in list_kit(db, rider_id):
        if k['noWarnings']:
            continue
        st = status(db, k, used.get(k['id'], {}).get('distance', 0))
        if st['level'] == 'ok' or (st['level'] == 'soon' and not include_soon):
            continue
        out.append({'kit': k, 'status': st})
    out.sort(key=lambda x: -LEVEL_ORDER[x['status']['level']])
    return out


def _headline(k, st, level):
    from services import units
    state = {'soon': 'is nearly due for', 'due': 'is due for', 'overdue': 'is overdue for'}[level]
    return f"{k['name']} {state} replacement ({units.fmt_dist(st['meters'], places=0)} of {units.fmt_dist(k['replaceAtM'], places=0)})"


def evaluate_alerts(db, rider_id=None, skip=()):
    """Items that have newly passed a level, remembered so each fires once per item (KitAlert). Returns them in gear.evaluate_alerts' shape
    ({'kitId', 'riderId', 'what', 'level', 'text'}); gear.evaluate_alerts sends them with the bike parts'. skip: riders left out (Gear
    maintenance off, services/features.py). Does not commit."""
    from services import whose
    q, args = f'SELECT * FROM Kit WHERE retiredOn IS NULL AND replaceAtM > 0 AND noWarnings=0 AND {whose.shown()}', []   # never a leftover's
    if rider_id:
        q += ' AND riderId=?'; args.append(rider_id)
    if skip:
        q += f" AND riderId NOT IN ({','.join('?' * len(skip))})"; args += sorted(skip)
    new = []
    for k in db.execute(q, args).fetchall():
        st = status(db, k)
        lvl = st['level']
        if lvl == 'ok':
            continue
        cycle = k['boughtOn'] or k['createdAt'] or ''
        if db.execute('SELECT 1 FROM KitAlert WHERE kitId=? AND level=? AND cycle=?', [k['id'], lvl, cycle]).fetchone():
            continue
        for l in LEVEL_ORDER:                             # this and every lower level count as announced; only the current one is sent
            if l != 'ok' and LEVEL_ORDER[l] <= LEVEL_ORDER[lvl]:
                db.execute('INSERT OR IGNORE INTO KitAlert (kitId, level, cycle) VALUES (?,?,?)', [k['id'], l, cycle])
        new.append({'kitId': k['id'], 'riderId': k['riderId'], 'what': 'replace', 'level': lvl, 'text': _headline(k, st, lvl)})
    return new


def evaluate_alerts_for(db, kit_id):
    """After activities move onto an item: alert (with the bike parts) if that pushed it over a level."""
    k = get(db, kit_id) if kit_id else None
    if k:
        from services import gear
        gear.evaluate_alerts(db, rider_id=k['riderId'])
