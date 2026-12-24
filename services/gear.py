"""Gear: bikes, which bike rode which ride, the parts on each bike and how worn they are.

Design rules:
* Mileage is COMPUTED, never stored. A bike's odometer = its starting mileage + the distance of the rides assigned to it; a part's mileage = what it had when
  fitted + the rides on that bike since the day it was fitted. Re-assigning a ride (calendar, ride page) therefore corrects every figure automatically.
* A new ride is stamped with the rider's default bike at that moment, so changing the default later never rewrites history. A rider can have a
  default per kind of ride and one for commutes (BikeDefault, chosen like kit's per-sport defaults), with Rider.defaultBikeId for every other
  ride (pick_bike). A bike given that way is remembered (Activity.bikeAuto), so ticking Commute or changing the sport picks again (regear),
  while a bike chosen by hand stays.
* Alerts are remembered per part/level/cycle, so each one fires once and resets when the part is checked or replaced. A bike with its warnings
  off (Bike.noWarnings) keeps its parts' wear on its page but raises no alert and stays off the due lists; a part's own notify only stops alerts.
* Everything is plain sqlite + Pillow (no new dependencies), and no strftime('%-d'): this module must run unchanged from source on Windows.
"""
import io
import logging
import os
import re
import secrets
from datetime import date, datetime, timedelta

from services import limits
from services.gear_catalog import BY_KIND
from services.sports import RIDE_SQL

log = logging.getLogger(__name__)
MI = 1609.344
BIKE_KINDS = [('road', 'Road'), ('gravel', 'Gravel'), ('mtb', 'Mountain'), ('commuter', 'Commuter / hybrid'), ('tt', 'Time trial / triathlon'),
              ('track', 'Track / fixed'), ('ebike', 'E-bike'), ('turbo', 'Indoor / turbo'), ('other', 'Other')]
ACTIONS = [('replaced', 'Replaced'), ('serviced', 'Serviced'), ('inspected', 'Inspected / measured'), ('cleaned', 'Cleaned / lubed'),
           ('adjusted', 'Adjusted'), ('topped_up', 'Topped up'), ('other', 'Other')]
CHECK_ACTIONS = {a for a, _ in ACTIONS if a != 'replaced'}          # anything except a replacement counts as "looked after it"
SOON, DUE, OVERDUE = 0.9, 1.0, 1.25
LEVEL_ORDER = {'ok': 0, 'soon': 1, 'due': 2, 'overdue': 3}


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS Bike (
        id INTEGER PRIMARY KEY AUTOINCREMENT, riderId INTEGER NOT NULL, name TEXT NOT NULL, kind TEXT DEFAULT 'road', brand TEXT, model TEXT, year INTEGER,
        photo TEXT, boughtOn TEXT, startMeters REAL DEFAULT 0, notes TEXT, archived INTEGER DEFAULT 0, createdAt TEXT DEFAULT (datetime('now')))''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_bike_rider ON Bike(riderId)')
    db.execute('''CREATE TABLE IF NOT EXISTS Part (
        id INTEGER PRIMARY KEY AUTOINCREMENT, bikeId INTEGER NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, installedOn TEXT NOT NULL, retiredOn TEXT,
        initialMeters REAL DEFAULT 0, checkEveryM REAL, replaceEveryM REAL, checkEveryDays INTEGER, replaceEveryDays INTEGER, notify INTEGER DEFAULT 1,
        cost REAL, notes TEXT, createdAt TEXT DEFAULT (datetime('now')))''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_part_bike ON Part(bikeId)')
    db.execute('''CREATE TABLE IF NOT EXISTS ServiceLog (
        id INTEGER PRIMARY KEY AUTOINCREMENT, bikeId INTEGER NOT NULL, partId INTEGER, date TEXT NOT NULL, action TEXT NOT NULL, odometerM REAL, cost REAL,
        notes TEXT, createdAt TEXT DEFAULT (datetime('now')))''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_svc_bike ON ServiceLog(bikeId, date)')
    db.execute('''CREATE TABLE IF NOT EXISTS PartAlert (
        partId INTEGER NOT NULL, what TEXT NOT NULL, level TEXT NOT NULL, cycle TEXT NOT NULL, notifiedAt TEXT DEFAULT (datetime('now')),
        PRIMARY KEY (partId, what, level, cycle))''')
    act = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    if 'bikeId' not in act:
        db.execute('ALTER TABLE Activity ADD COLUMN bikeId INTEGER')
    db.execute('CREATE INDEX IF NOT EXISTS idx_activity_bike ON Activity(bikeId)')
    if 'bikeAuto' not in act:                   # the bike stamp_new_ride gave it (0: it looked and found none), so a change of sport or commute can pick again
        db.execute('ALTER TABLE Activity ADD COLUMN bikeAuto INTEGER')
    if 'sportBeforeBike' not in act:            # the sport a ride had before its e-bike made it an e-bike ride (ebike_sport), to go back to off it
        db.execute('ALTER TABLE Activity ADD COLUMN sportBeforeBike TEXT')
    rider = {r[1] for r in db.execute('PRAGMA table_info(Rider)').fetchall()}
    if 'defaultBikeId' not in rider:
        db.execute('ALTER TABLE Rider ADD COLUMN defaultBikeId INTEGER')
    db.execute('''CREATE TABLE IF NOT EXISTS BikeDefault (
        riderId INTEGER NOT NULL, sport TEXT NOT NULL, bikeId INTEGER NOT NULL, PRIMARY KEY (riderId, sport))''')
    bike = {r[1] for r in db.execute('PRAGMA table_info(Bike)').fetchall()}
    if 'retiredOn' not in bike:                 # when it was retired (Bike.archived says whether), as kit keeps it
        db.execute('ALTER TABLE Bike ADD COLUMN retiredOn TEXT')
    if 'noWarnings' not in bike:                # 1: its parts still wear, but are left off the due lists and raise no alerts (a turbo bike, a museum piece)
        db.execute('ALTER TABLE Bike ADD COLUMN noWarnings INTEGER NOT NULL DEFAULT 0')


# ---------- small helpers ----------
def today():
    from services import tz
    return tz.today()


def parse_date(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        raise ValueError('that date is not valid')


def to_meters(value, units):
    """A distance typed by the user in their display units (miles or km) -> metres."""
    return float(value) * (1000.0 if units == 'metric' else MI)


def _num(v, name, lo=0, hi=None):
    if v in (None, ''):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number')
    if x < lo or (hi is not None and x > hi):
        raise ValueError(f'{name} is not in the permitted range')
    return x


def _clean(s, n=80):
    s = (s or '').strip()
    return s[:n] or None


# ---------- bikes ----------
def create_bike(db, rider_id, name, kind='road', brand=None, model=None, year=None, bought_on=None, start_meters=0, notes=None):
    name = _clean(name)
    if not name:
        raise ValueError('enter a name for the bike')
    if kind not in {k for k, _ in BIKE_KINDS}:
        kind = 'other'
    yr = int(_num(year, 'year', 1900, 2100)) if year not in (None, '') else None
    if bought_on:
        parse_date(bought_on)
    cur = db.execute('INSERT INTO Bike (riderId, name, kind, brand, model, year, boughtOn, startMeters, notes) VALUES (?,?,?,?,?,?,?,?,?)',
                     [rider_id, name, kind, _clean(brand), _clean(model), yr, (bought_on or None), _num(start_meters, 'starting mileage') or 0, _clean(notes, 1000)])
    bid = cur.lastrowid
    if not db.execute('SELECT defaultBikeId FROM Rider WHERE id=?', [rider_id]).fetchone()[0]:      # the first bike becomes the default
        db.execute('UPDATE Rider SET defaultBikeId=? WHERE id=?', [bid, rider_id])
    return bid


def _req_name(v):
    v = _clean(v)
    if not v:
        raise ValueError('enter a name for the bike')
    return v


def update_bike(db, bike_id, **f):
    cols = {'name': _req_name, 'kind': lambda v: v if v in {k for k, _ in BIKE_KINDS} else 'other',
            'brand': _clean, 'model': _clean, 'year': lambda v: int(_num(v, 'year', 1900, 2100)) if v not in (None, '') else None,
            'boughtOn': lambda v: (parse_date(v).isoformat() if v else None), 'startMeters': lambda v: _num(v, 'starting mileage') or 0, 'notes': lambda v: _clean(v, 1000),
            'noWarnings': lambda v: 1 if v else 0}
    sets, args = [], []
    for k, v in f.items():
        if k in cols:
            sets.append(f'{k}=?'); args.append(cols[k](v))
    if sets:
        before = _classes(db, _ids_on(db, bike_id)) if 'kind' in f else {}       # becoming (or no longer) an e-bike moves its rides' PRs
        db.execute(f"UPDATE Bike SET {', '.join(sets)} WHERE id=?", args + [bike_id])
        _repick_moved(db, before)


def get_bike(db, bike_id):
    return db.execute('SELECT * FROM Bike WHERE id=?', [bike_id]).fetchone()


def list_bikes(db, rider_id, include_archived=False):
    q = 'SELECT * FROM Bike WHERE riderId=?' + ('' if include_archived else ' AND archived=0') + ' ORDER BY archived, name COLLATE NOCASE'
    return db.execute(q, [rider_id]).fetchall()


def set_default(db, rider_id, bike_id):
    if bike_id is not None:
        b = get_bike(db, bike_id)
        if not b or b['riderId'] != rider_id or b['archived']:
            raise ValueError('that bike is not available')
    db.execute('UPDATE Rider SET defaultBikeId=? WHERE id=?', [bike_id, rider_id])


# ---------- defaults: which bike a new ride gets ----------
ANY = '*'                                          # in a bike's defaults: every other ride, i.e. it is the rider's default bike (Rider.defaultBikeId)
RIDE_DEFAULT_SPORTS = ('MountainBikeRide', 'GravelRide', 'EBikeRide', 'EMountainBikeRide', 'VirtualRide')      # offered whether or not the rider has any yet
_BIKE_FALLBACK = {'EMountainBikeRide': 'EBikeRide'}     # an e-MTB ride with no default of its own goes on the e-bike rides' bike, not the road bike


def ride_sport_choices(db, rider_id, have=()):
    """The kinds of ride a bike can be the default for, as [(key, sport)]: the rider's own, most ridden first, then the usual ones, then any
    already set (have). A plain Ride isn't one: the rider's default bike covers every ride without a default of its own."""
    from services.kit import sport_key
    seen, out = {'', 'Ride'}, []
    rows = db.execute('SELECT sportType, COUNT(*) n FROM Ride WHERE riderId=? GROUP BY sportType ORDER BY n DESC', [rider_id]).fetchall()
    for s in [r[0] for r in rows] + list(RIDE_DEFAULT_SPORTS) + list(have):
        key = sport_key(s)
        if key not in seen:
            seen.add(key)
            out.append((key, s))
    return out


def bike_defaults(db, rider_id):
    """{sport key or kit.COMMUTE: bike id} for this rider, retired bikes left out. Rider.defaultBikeId is every other ride's."""
    return {r[0]: r[1] for r in db.execute('SELECT d.sport, d.bikeId FROM BikeDefault d JOIN Bike b ON b.id = d.bikeId WHERE d.riderId=? AND b.archived=0',
                                           [rider_id]).fetchall()}


def bike_defaults_of(db, bike_id):
    """What this bike is the default for: commutes (kit.COMMUTE) first, then sport keys, then ANY when it is the rider's default bike."""
    from services.kit import COMMUTE
    keys = sorted((r[0] for r in db.execute('SELECT sport FROM BikeDefault WHERE bikeId=?', [bike_id]).fetchall()), key=lambda k: (k != COMMUTE, k))
    if db.execute('SELECT 1 FROM Rider r JOIN Bike b ON b.riderId = r.id WHERE b.id=? AND r.defaultBikeId = b.id', [bike_id]).fetchone():
        keys.append(ANY)
    return keys


def set_bike_defaults(db, bike_id, keys):
    """Make this bike the default for exactly these (sport keys, kit.COMMUTE, ANY for every other ride), taking each from whichever bike had
    it, and for nothing else. Does not commit."""
    from services.kit import sport_key
    b = get_bike(db, bike_id)
    if not b:
        raise ValueError('that bike is not available')
    keys = {ANY if k == ANY else sport_key(k) for k in keys or []} - {''}
    if keys and b['archived']:
        raise ValueError('a retired bike cannot be a default')
    db.execute('DELETE FROM BikeDefault WHERE bikeId=?', [bike_id])
    for k in sorted(keys - {ANY}):
        db.execute('INSERT OR REPLACE INTO BikeDefault (riderId, sport, bikeId) VALUES (?,?,?)', [b['riderId'], k, bike_id])
    if ANY in keys:
        db.execute('UPDATE Rider SET defaultBikeId=? WHERE id=?', [bike_id, b['riderId']])
    else:
        db.execute('UPDATE Rider SET defaultBikeId=NULL WHERE id=? AND defaultBikeId=?', [b['riderId'], bike_id])


def set_default_for(db, rider_id, key, bike_id):
    """One line of the Gear page's defaults: rides of this sport (or commutes, or ANY: every other ride) go on this bike, or on none.
    Does not commit."""
    from services.kit import sport_key
    if key == ANY:
        return set_default(db, rider_id, bike_id)
    key = sport_key(key)
    if not key:
        raise ValueError('select a type of ride')
    if bike_id is None:
        db.execute('DELETE FROM BikeDefault WHERE riderId=? AND sport=?', [rider_id, key])
        return
    b = get_bike(db, bike_id)
    if not b or b['riderId'] != rider_id or b['archived']:
        raise ValueError('that bike is not available')
    db.execute('INSERT OR REPLACE INTO BikeDefault (riderId, sport, bikeId) VALUES (?,?,?)', [rider_id, key, bike_id])


def _picker(db, rider_id):
    """pick_bike for one rider, reading their defaults once: a function (sport, commute) -> bike id or None."""
    from services.kit import COMMUTE, sport_key
    d = bike_defaults(db, rider_id)
    r = db.execute('SELECT r.defaultBikeId FROM Rider r JOIN Bike b ON b.id = r.defaultBikeId WHERE r.id=? AND b.archived=0', [rider_id]).fetchone()
    fallback = r[0] if r else None

    def pick(sport, commute=False):
        if commute and COMMUTE in d:
            return d[COMMUTE]
        key = sport_key(sport)
        return d.get(key) or d.get(_BIKE_FALLBACK.get(key), fallback)
    return pick


def pick_bike(db, rider_id, sport, commute=False):
    """The bike a new ride gets: the rider's default for commutes when it is one (whatever its sport: it says what the ride was for), else the
    one for its kind of ride (mountain, gravel, e-bike, indoor, ...), else their default bike. Retired bikes are never picked. None for none."""
    return _picker(db, rider_id)(sport, commute)


def archive_bike(db, bike_id, archived=True):
    """Retire a bike (or bring it back). Retired, it keeps its rides and history, is nobody's default and raises no alerts."""
    b = get_bike(db, bike_id)
    if archived:
        db.execute('UPDATE Bike SET archived=1, retiredOn=COALESCE(retiredOn, ?) WHERE id=?', [today().isoformat(), bike_id])
    else:
        db.execute('UPDATE Bike SET archived=0, retiredOn=NULL WHERE id=?', [bike_id])
    if b and archived:
        db.execute('UPDATE Rider SET defaultBikeId=NULL WHERE id=? AND defaultBikeId=?', [b['riderId'], bike_id])
        db.execute('DELETE FROM BikeDefault WHERE bikeId=?', [bike_id])


def delete_bike(db, bike_id):
    """Removes the bike, its parts and its service log. Rides that were on it simply become unassigned."""
    b = get_bike(db, bike_id)
    if not b:
        return
    before = _classes(db, _ids_on(db, bike_id))
    db.execute('UPDATE Activity SET bikeId=NULL, bikeAuto=NULL WHERE bikeId=?', [bike_id])      # not taken off by hand
    _repick_moved(db, before)
    db.execute('DELETE FROM PartAlert WHERE partId IN (SELECT id FROM Part WHERE bikeId=?)', [bike_id])
    db.execute('DELETE FROM Part WHERE bikeId=?', [bike_id])
    db.execute('DELETE FROM ServiceLog WHERE bikeId=?', [bike_id])
    db.execute('UPDATE Rider SET defaultBikeId=NULL WHERE defaultBikeId=?', [bike_id])
    db.execute('DELETE FROM BikeDefault WHERE bikeId=?', [bike_id])
    try:                                                    # a Strava bike matched to it waits to be matched again (services/strava_gear.py)
        db.execute("UPDATE StravaBike SET bikeId=NULL, status='new' WHERE bikeId=?", [bike_id])
    except Exception:                                       # no StravaBike table (a bare test database)
        log.debug('Unmatching Strava bikes from a deleted bike failed', exc_info=True)
    from services import garmin_gear
    garmin_gear.forget(db, 'bike', bike_id)
    db.execute('DELETE FROM Bike WHERE id=?', [bike_id])


def distance_on(db, bike_id, since=None, until=None):
    """Metres ridden on a bike (optionally from `since` to `until`, inclusive local dates)."""
    q, a = 'SELECT COALESCE(SUM(distance),0) FROM Activity WHERE bikeId=?', [bike_id]
    if since:
        q += ' AND substr(startDateLocal,1,10) >= ?'; a.append(str(since)[:10])
    if until:
        q += ' AND substr(startDateLocal,1,10) <= ?'; a.append(str(until)[:10])
    return db.execute(q, a).fetchone()[0] or 0.0


def odometer(db, bike):
    return (bike['startMeters'] or 0) + distance_on(db, bike['id'])


def bike_stats(db, bike_id):
    r = db.execute('''SELECT COUNT(*) n, COALESCE(SUM(distance),0) dist, COALESCE(SUM(movingTime),0) moving, COALESCE(SUM(totalElevationGain),0) gain,
                             MAX(distance) longest, MIN(substr(startDateLocal,1,10)) first, MAX(substr(startDateLocal,1,10)) last
                      FROM Activity WHERE bikeId=?''', [bike_id]).fetchone()
    years = db.execute('''SELECT substr(startDateLocal,1,4) y, COUNT(*) n, SUM(distance) d, SUM(totalElevationGain) g
                          FROM Activity WHERE bikeId=? GROUP BY y ORDER BY y''', [bike_id]).fetchall()
    by_sport = db.execute('SELECT sportType, COUNT(*) n, COALESCE(SUM(distance),0) d FROM Activity WHERE bikeId=? GROUP BY sportType ORDER BY n DESC',
                          [bike_id]).fetchall()
    return {'rides': r['n'], 'n': r['n'], 'distance': r['dist'], 'moving': r['moving'], 'gain': r['gain'], 'longest': r['longest'], 'first': r['first'], 'last': r['last'],
            'avg_speed': (r['dist'] / r['moving']) if r['moving'] else None,
            'by_sport': [{'sport': s['sportType'], 'n': s['n'], 'distance': s['d']} for s in by_sport],
            'by_year': [{'year': y['y'], 'rides': y['n'], 'n': y['n'], 'distance': y['d'] or 0, 'gain': y['g'] or 0} for y in years]}


# ---------- which bike rode which ride ----------
def _repick_moved(db, before):
    """A ride ridden on an e-bike races for e-bike PRs (services/sports.segment_class), so a change of bike or of a bike's kind can move it between
    pedal and e-bike PRs. `before` is {ride id: class} from before the change; the PRs of the rides whose class is now different are picked again.
    The rides' sport follows their bike first (ebike_sport). Does not commit."""
    from services.segments import reclassed
    ebike_sport(db, list(before))
    for act_id, cls in before.items():
        reclassed(db, act_id, cls)


def ebike_sport(db, ids):
    """Anything ridden on an e-bike is an e-bike ride: each of these rides that is on a bike of kind 'ebike' chosen for it (by hand, by the phone,
    a Strava export, Assign by date: not a default given automatically, gear._auto, which is only a guess) becomes an EBikeRide, so it shows
    (an EMountainBikeRide when it was a MountainBikeRide), so it shows
    and counts as one in the lists, the sport filter and the totals. Its sport before is kept (Activity.sportBeforeBike), and it goes back to that
    once it is no longer on an e-bike, unless its sport was changed since. Indoor rides stay indoor ones. Friends' rides are left alone.
    Does not commit. Returns the ids changed."""
    from services.sports import canonical, is_ebike, is_ride, is_virtual
    changed = []
    ids = list(ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        rows = db.execute(f'''SELECT a.id, a.sportType, a.bikeId, a.bikeAuto, a.sportBeforeBike, b.kind FROM Activity a LEFT JOIN Bike b ON b.id = a.bikeId
                              WHERE a.id IN ({','.join('?' * len(chunk))})
                              AND a.riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)''', chunk).fetchall()
        for r in rows:
            sport = r['sportType']
            if r['kind'] == 'ebike':
                if is_ride(sport) and not is_ebike(sport) and not is_virtual(sport) and not _auto(r['bikeId'], r['bikeAuto']):
                    new = 'EMountainBikeRide' if canonical(sport) == 'MountainBikeRide' else 'EBikeRide'
                    db.execute('UPDATE Activity SET sportType=?, type=?, sportBeforeBike=? WHERE id=?', [new, new, sport or 'Ride', r['id']])
                    changed.append(r['id'])
            elif r['sportBeforeBike']:
                if is_ebike(sport):
                    db.execute('UPDATE Activity SET sportType=?, type=?, sportBeforeBike=NULL WHERE id=?', [r['sportBeforeBike'], r['sportBeforeBike'], r['id']])
                    changed.append(r['id'])
                else:
                    db.execute('UPDATE Activity SET sportBeforeBike=NULL WHERE id=?', [r['id']])
    return changed


def ebike_rides(db):
    """Run once (Settings.ebikeSportDone), when a ride's e-bike started to make it an e-bike ride: ebike_sport for every ride already on an
    e-bike. Rides from before Headwind told a default bike from a chosen one count as chosen. Commits. Returns {'ran', 'changed': [(id, name,
    old sport, start)]}, newest first."""
    s = db.execute('SELECT ebikeSportDone FROM Settings WHERE id=1').fetchone()
    if not s or s['ebikeSportDone']:
        return {'ran': False, 'changed': []}
    old = {r['id']: (r['name'], r['sportType'], r['startDateLocal']) for r in
           db.execute(f"SELECT a.id, a.name, a.sportType, a.startDateLocal FROM Activity a JOIN Bike b ON b.id = a.bikeId WHERE b.kind='ebike' AND {RIDE_SQL}")}
    changed = ebike_sport(db, list(old))                # the PRs stay: the e-bike made these e-bike efforts already (sports.segment_class)
    db.execute('UPDATE Settings SET ebikeSportDone=1 WHERE id=1')
    db.commit()
    if changed:
        log.warning('E-bike rides: %d ride(s) on an e-bike made e-bike rides', len(changed))
    return {'ran': True, 'changed': [(i, *old[i]) for i in sorted(changed, key=lambda i: old[i][2] or '', reverse=True)]}


def _classes(db, ids):
    from services.sports import class_of
    return {i: class_of(db, i) for i in ids}


def _ids_on(db, bike_id):
    return [r[0] for r in db.execute('SELECT id FROM Activity WHERE bikeId=?', [bike_id]).fetchall()]


def set_ride_bike(db, act_id, bike_id, by_hand=True):
    """Set (or clear, with None) the bike on one ride. The bike must belong to the ride's rider. by_hand: the athlete chose it (BY_HAND), even if
    it's the bike it was on by default; False for an undo putting back what was there."""
    a = db.execute('SELECT id, riderId, sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a:
        raise ValueError('Headwind could not find that ride')
    from services import friend_rides
    friend_rides.refuse(db, act_id)
    if bike_id is not None:
        b = get_bike(db, bike_id)
        if not b or b['riderId'] != a['riderId']:
            raise ValueError('that bike is the bike of a different athlete')
    before = _classes(db, [act_id])
    db.execute(f"UPDATE Activity SET bikeId=?{', bikeAuto=?' if by_hand else ''} WHERE id=?", [bike_id, *([BY_HAND] if by_hand else []), act_id])
    _repick_moved(db, before)
    return True


def set_rides_bike(db, act_ids, bike_id):
    """Put many rides on one bike (or clear them, with None) at once, picking again the PRs of any that moved between pedal and e-bike.
    The caller checks the rides and the bike belong to the same rider. Does not commit."""
    ids = list(act_ids)
    before = _classes(db, ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        db.execute(f"UPDATE Activity SET bikeId=? WHERE id IN ({','.join('?' * len(chunk))})", [bike_id] + chunk)
    _repick_moved(db, before)
    return len(ids)


def stamp_new_ride(db, act_id):
    """Called when a ride is added by any route: give it the bike pick_bike says, if the ride has none, and remember that it was given
    automatically (Activity.bikeAuto, 0 when there was none to give) so regear can pick again. Returns the bike id, or None."""
    a = db.execute('SELECT id, riderId, sportType, commute, bikeId FROM Activity WHERE id=?', [act_id]).fetchone()
    from services.sports import is_ride
    if not a or a['bikeId'] or not a['riderId'] or not is_ride(a['sportType']):
        return None
    bid = pick_bike(db, a['riderId'], a['sportType'], a['commute'] == 1)
    db.execute('UPDATE Activity SET bikeId=?, bikeAuto=? WHERE id=?', [bid, bid or 0, act_id])
    return bid


BY_HAND = -1       # in bikeAuto / kitAuto: the athlete chose its gear, or chose none, so nothing automatic changes it (services/garmin_gear.py)


def _auto(gear_id, auto):
    """Whether an activity's bike or kit is the one it was given automatically (0 in *Auto: it was given none), so the rules may change it."""
    return auto is not None and (gear_id or 0) == auto


def regear(db, act_id):
    """After an activity's sport or commute tick changes: a bike (or shoes or other kit: kit.regear) it was given automatically is picked again
    by the same rules, as if it had just arrived. One chosen since, by hand, by the phone or from a Strava export, is left alone. Returns True
    when it changed. Never raises: gear must not break a change of sport. Does not commit."""
    from services.sports import is_ride
    try:
        a = db.execute('SELECT riderId, sportType, commute, bikeId, bikeAuto FROM Activity WHERE id=?', [act_id]).fetchone()
        if not a or not a['riderId']:
            return False
        if not is_ride(a['sportType']):
            from services import kit
            return kit.regear(db, act_id)
        if not _auto(a['bikeId'], a['bikeAuto']):
            return False
        new = pick_bike(db, a['riderId'], a['sportType'], a['commute'] == 1)
        if new == a['bikeId']:
            return False
        before = _classes(db, [act_id])
        db.execute('UPDATE Activity SET bikeId=?, bikeAuto=? WHERE id=?', [new, new or 0, act_id])
        _repick_moved(db, before)
        if new:
            evaluate_alerts(db, rider_id=a['riderId'])
        return True
    except Exception as e:
        log.warning('picking the gear again for %s failed (non-fatal): %s', act_id, e)
        return False


def apply_defaults(db, rider_id, include_chosen=False, dry_run=True):
    """Put the rider's past rides on the bike their defaults give now (pick_bike), as if each had just arrived. A ride with no bike, or still on
    the one it was given automatically, moves. One on another bike moves only with include_chosen: it may have been picked by hand (rides
    from before Headwind kept track look the same). A ride whose bike a Strava export named (services/strava_gear.py) or Garmin did (garmin_gear.py), or left out, is never
    moved, and no ride loses its bike. Returns {bike id: {'none': n, 'auto': n, 'other': n}}: how many would move from no bike, from an
    automatic one, from another. Does not commit."""
    pick = _picker(db, rider_id)
    try:
        strava = {r[0] for r in db.execute('SELECT g.activityId FROM StravaGear g JOIN Activity a ON a.id = g.activityId WHERE a.riderId=?', [rider_id]).fetchall()}
    except Exception:                                       # no StravaGear table (a bare test database)
        strava = set()
    from services import garmin_gear
    strava |= garmin_gear.named(db, rider_id)
    plan, moves = {}, {}
    for r in db.execute('SELECT a.id, a.sportType, a.commute, a.bikeId, a.bikeAuto FROM Ride a WHERE a.riderId=?', [rider_id]).fetchall():
        new = pick(r['sportType'], r['commute'] == 1)
        if not new or new == r['bikeId'] or r['id'] in strava:
            continue
        how = 'none' if r['bikeId'] is None else 'auto' if _auto(r['bikeId'], r['bikeAuto']) else 'other'
        plan.setdefault(new, {'none': 0, 'auto': 0, 'other': 0})[how] += 1
        if how != 'other' or include_chosen:
            moves.setdefault(new, []).append(r['id'])
    if not dry_run:
        for bid, ids in moves.items():
            for i in range(0, len(ids), 500):            # first, so the default reads as one given automatically (ebike_sport)
                chunk = ids[i:i + 500]
                db.execute(f"UPDATE Activity SET bikeAuto=? WHERE id IN ({','.join('?' * len(chunk))})", [bid] + chunk)
            set_rides_bike(db, ids, bid)
    return plan


def _selection_sql(dates, date_from, date_to):
    parts, args = [], []
    if dates:
        ds = sorted({str(d)[:10] for d in dates})
        for d in ds:
            parse_date(d)
        parts.append('substr(a.startDateLocal,1,10) IN (' + ','.join('?' * len(ds)) + ')'); args += ds
    if date_from or date_to:
        lo, hi = (parse_date(date_from).isoformat() if date_from else '0000-01-01'), (parse_date(date_to).isoformat() if date_to else '9999-12-31')
        parts.append('(substr(a.startDateLocal,1,10) BETWEEN ? AND ?)'); args += [lo, hi]
    if not parts:
        raise ValueError('select at least one date or a range')
    return '(' + ' OR '.join(parts) + ')', args


def assign_rides(db, rider_id, bike_id, dates=None, date_from=None, date_to=None, only_unassigned=True, dry_run=False):
    """Put a bike (or None to clear) on every ride of this rider on the picked dates and/or inside a date range.
    only_unassigned leaves rides that already have a bike alone. dry_run reports what WOULD change. Returns counts."""
    if bike_id is not None:
        b = get_bike(db, bike_id)
        if not b or b['riderId'] != rider_id:
            raise ValueError('that bike is not available')
    sel, args = _selection_sql(dates, date_from, date_to)
    base = f'FROM Ride a WHERE a.riderId=? AND {sel}'
    matched = db.execute(f'SELECT COUNT(*) {base}', [rider_id] + args).fetchone()[0]
    skip = ' AND a.bikeId IS NULL' if only_unassigned and bike_id is not None else ''
    already = ' AND (a.bikeId IS NOT ?)'
    changing = db.execute(f'SELECT COUNT(*) {base}{skip}{already}', [rider_id] + args + [bike_id]).fetchone()[0]
    prev = db.execute(f'SELECT a.bikeId, COUNT(*) FROM Ride a WHERE a.riderId=? AND {sel}{skip}{already} GROUP BY a.bikeId', [rider_id] + args + [bike_id]).fetchall()
    out = {'matched': matched, 'changed': changing, 'previous': {str(r[0]) if r[0] is not None else 'none': r[1] for r in prev}}
    if not dry_run:
        ids = [r[0] for r in db.execute(f'SELECT a.id {base}{skip}', [rider_id] + args).fetchall()]     # those already on it too: now by choice
        before = _classes(db, ids)
        db.executemany('UPDATE Activity SET bikeId=?, bikeAuto=? WHERE id=?', [[bike_id, BY_HAND, i] for i in ids])
        _repick_moved(db, before)
    return out


def calendar_month(db, rider_id, year, month):
    """{ 'YYYY-MM-DD': {'n': rides, 'unassigned': n, 'bikes': {bikeId: n}} } for one month (rides only)."""
    first = date(year, month, 1)
    last = (date(year + (month == 12), (month % 12) + 1, 1) - timedelta(days=1))
    rows = db.execute('''SELECT substr(a.startDateLocal,1,10) d, a.bikeId b, COUNT(*) n FROM Ride a
                          WHERE a.riderId=? AND substr(a.startDateLocal,1,10) BETWEEN ? AND ? GROUP BY d, b''', [rider_id, first.isoformat(), last.isoformat()]).fetchall()
    out = {}
    for r in rows:
        d = out.setdefault(r['d'], {'n': 0, 'unassigned': 0, 'bikes': {}})
        d['n'] += r['n']
        if r['b'] is None:
            d['unassigned'] += r['n']
        else:
            d['bikes'][str(r['b'])] = d['bikes'].get(str(r['b']), 0) + r['n']
    return out


# Activities with no gear: a ride with no bike, or anything else with no shoes or other kit (services/kit.py) in a sport the rider has some for
# (kit_sports). These are the activity lists' ?gear= values for them (routes/dashboard._gear_filter): every sport, rides, the rest.
NO_GEAR = ('none', 'bike-none', 'kit-none')
_A_RIDE = RIDE_SQL.replace('sportType', 'a.sportType')


def kit_sports(db, rider_id):
    """The rider's sports, spelt as their activities have them, that they have shoes or other kit for: an item that isn't retired is the
    default for the sport or is on one of its activities. Only these sports' activities can be missing kit; a yoga session needn't have any."""
    from services.kit import sport_key
    keys = {r[0] for r in db.execute('SELECT d.sport FROM KitDefault d JOIN Kit k ON k.id = d.kitId WHERE d.riderId=? AND k.retiredOn IS NULL',
                                     [rider_id]).fetchall()}
    keys |= {sport_key(r[0]) for r in db.execute('SELECT DISTINCT a.sportType FROM Activity a JOIN Kit k ON k.id = a.kitId '
                                                 'WHERE a.riderId=? AND k.retiredOn IS NULL', [rider_id]).fetchall()}
    return [r[0] for r in db.execute(f'SELECT DISTINCT a.sportType FROM Activity a WHERE a.riderId=? AND NOT {_A_RIDE}', [rider_id]).fetchall()
            if sport_key(r[0]) in keys]


def no_gear_sql(db, rider_id, which):
    """(SQL on Activity a, params) for one of NO_GEAR: the rider's rides with no bike ('bike-none'), the activities of their kit_sports with no
    kit ('kit-none'), or both ('none'). (None, []) for anything else."""
    if which not in NO_GEAR:
        return None, []
    sports_ = kit_sports(db, rider_id) if which != 'bike-none' else []
    bike = f'(a.bikeId IS NULL AND {_A_RIDE})'
    kit_ = f"(a.kitId IS NULL AND a.sportType IN ({','.join('?' * len(sports_))}))" if sports_ else '0'
    return {'none': f'({bike} OR {kit_})', 'bike-none': bike, 'kit-none': kit_}[which], sports_


def no_gear_kind(db, rider_id):
    """Which activities with no gear are worth pointing out: rides once the rider has a bike, the rest once they have kit ('none' for both),
    or None when they have neither, since there's nothing to put them on."""
    bikes = db.execute('SELECT 1 FROM Bike WHERE riderId=? AND COALESCE(archived, 0)=0', [rider_id]).fetchone()
    items = db.execute('SELECT 1 FROM Kit WHERE riderId=? AND retiredOn IS NULL', [rider_id]).fetchone()
    return 'none' if bikes and items else 'bike-none' if bikes else 'kit-none' if items else None


def no_gear_counts(db, rider_id, which):
    """[(sport, n)] of the rider's activities with no gear (no_gear_sql), most first. A row with no sport counts as a Ride, as the sport
    filter has it (services/sport_filter.COL_SQL)."""
    from services.sport_filter import COL_SQL
    sql, params = no_gear_sql(db, rider_id, which)
    if not sql:
        return []
    col = COL_SQL.format(col='a.sportType')
    return [(r[0], r[1]) for r in db.execute(f'SELECT {col} AS s, COUNT(*) AS n FROM Activity a WHERE a.riderId=? AND {sql} '
                                             f'GROUP BY s ORDER BY n DESC, s', [rider_id] + params).fetchall()]


DAY_RIDES_MAX = 40       # the calendar lists this many of the picked days' rides; more days than that are better done by range


def day_rides(db, rider_id, dates):
    """The rider's rides on these days, oldest first, for the calendar to list with a bike picker each: ([{id, name, sport, when, distance,
    bike, bike_name}], how many in all). Raises ValueError on a date that isn't one."""
    ds = sorted({str(d)[:10] for d in dates})[:400]
    for d in ds:
        parse_date(d)
    if not ds:
        return [], 0
    where = f"a.riderId=? AND substr(a.startDateLocal,1,10) IN ({','.join('?' * len(ds))})"
    total = db.execute(f'SELECT COUNT(*) FROM Ride a WHERE {where}', [rider_id] + ds).fetchone()[0]
    rows = db.execute(f'SELECT a.id, a.name, a.sportType, a.startDateLocal, a.distance, a.bikeId, b.name AS bikeName FROM Ride a '
                      f'LEFT JOIN Bike b ON b.id = a.bikeId WHERE {where} ORDER BY a.startDateLocal LIMIT {DAY_RIDES_MAX}', [rider_id] + ds).fetchall()
    from services.dates import day_month
    from services.sports import label
    out = []
    for r in rows:
        start = str(r['startDateLocal'] or '')
        out.append({'id': r['id'], 'name': r['name'] or label(r['sportType']), 'sport': label(r['sportType']), 'distance': r['distance'] or 0,
                    'when': f"{day_month(date.fromisoformat(start[:10]))} {start[11:16]}".strip(), 'bike': r['bikeId'], 'bike_name': r['bikeName']})
    return out, total


def ride_span(db, rider_id):
    """First / last ride date, how many rides have no bike, the oldest such ride, and the total, so the calendar can open somewhere useful."""
    r = db.execute("SELECT MIN(substr(a.startDateLocal,1,10)), MAX(substr(a.startDateLocal,1,10)), SUM(a.bikeId IS NULL), COUNT(*) FROM Ride a WHERE a.riderId=?", [rider_id]).fetchone()
    fu = db.execute("SELECT MIN(substr(a.startDateLocal,1,10)) FROM Ride a WHERE a.riderId=? AND a.bikeId IS NULL", [rider_id]).fetchone()[0]
    return {'first': r[0], 'last': r[1], 'unassigned': r[2] or 0, 'total': r[3] or 0, 'first_unassigned': fu}


def on_ride_added(db, act_id, stamp=True):
    """One call for every place an activity can arrive (Garmin sync, file / zip import, phone upload, typed in): give a ride the default bike, and
    anything else the default kit for its sport (services/kit.py), then see whether that pushed any part or kit over a threshold. stamp=False
    leaves the bike and kit alone (a Strava export activity that names its own gear: services/strava_gear.py).
    Never raises: gear must not be able to break an import. Does not commit."""
    try:
        from services import sensors            # a waiting phone-sensor sidecar that overlaps this ride attaches to it, whichever arrived first
        sensors.attach_for_ride(db, act_id)
    except Exception as e:
        log.warning('sensor attach for ride %s failed (non-fatal): %s', act_id, e)
    try:
        before = _classes(db, [act_id])
        if stamp and stamp_new_ride(db, act_id):
            _repick_moved(db, before)           # its PRs may have been picked before it had its bike: an e-bike makes it an e-bike effort
        from services import kit
        if stamp:
            kit.stamp_new_activity(db, act_id)  # a run, walk, swim, ...: the rider's default shoes (or other kit) for the sport
        a = db.execute('SELECT bikeId, kitId, riderId FROM Activity WHERE id=?', [act_id]).fetchone()
        if a and (a['bikeId'] or a['kitId']):
            evaluate_alerts(db, rider_id=a['riderId'])
    except Exception as e:
        log.warning('gear update after ride %s failed (non-fatal): %s', act_id, e)


# ---------- parts ----------
def add_part(db, bike_id, kind, name=None, installed_on=None, initial_meters=0, check_m=None, replace_m=None, check_days=None, replace_days=None, notify=True, cost=None, notes=None):
    b = get_bike(db, bike_id)
    if not b:
        raise ValueError('Headwind could not find that bike')
    cat = BY_KIND.get(kind) or BY_KIND['custom']
    nm = _clean(name) or cat['label']
    inst = parse_date(installed_on).isoformat() if installed_on else today().isoformat()
    cur = db.execute('''INSERT INTO Part (bikeId, kind, name, installedOn, initialMeters, checkEveryM, replaceEveryM, checkEveryDays, replaceEveryDays, notify, cost, notes)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                     [bike_id, kind if kind in BY_KIND else 'custom', nm, inst, _num(initial_meters, 'starting mileage') or 0, _num(check_m, 'check interval'), _num(replace_m, 'replace interval'),
                      int(_num(check_days, 'check days')) if check_days not in (None, '') else None, int(_num(replace_days, 'replace days')) if replace_days not in (None, '') else None,
                      1 if notify else 0, _num(cost, 'cost'), _clean(notes, 500)])
    return cur.lastrowid


def update_part(db, part_id, **f):
    allowed = {'name': _clean, 'installedOn': lambda v: parse_date(v).isoformat(), 'initialMeters': lambda v: _num(v, 'starting mileage') or 0,
               'checkEveryM': lambda v: _num(v, 'check interval'), 'replaceEveryM': lambda v: _num(v, 'replace interval'),
               'checkEveryDays': lambda v: int(_num(v, 'days')) if v not in (None, '') else None, 'replaceEveryDays': lambda v: int(_num(v, 'days')) if v not in (None, '') else None,
               'notify': lambda v: 1 if v else 0, 'cost': lambda v: _num(v, 'cost'), 'notes': lambda v: _clean(v, 500)}
    sets, args = [], []
    for k, v in f.items():
        if k in allowed:
            sets.append(f'{k}=?'); args.append(allowed[k](v))
    if sets:
        db.execute(f"UPDATE Part SET {', '.join(sets)} WHERE id=?", args + [part_id])


def part_rows(db, bike_id, include_retired=False):
    q = 'SELECT * FROM Part WHERE bikeId=?' + ('' if include_retired else ' AND retiredOn IS NULL') + ' ORDER BY retiredOn IS NOT NULL, kind, installedOn'
    return db.execute(q, [bike_id]).fetchall()


def _last_check_date(db, part):
    r = db.execute("SELECT MAX(date) FROM ServiceLog WHERE partId=? AND action<>'replaced'", [part['id']]).fetchone()[0]
    return max(r, part['installedOn']) if r else part['installedOn']


def _level(ratio):
    return 'overdue' if ratio >= OVERDUE else 'due' if ratio >= DUE else 'soon' if ratio >= SOON else 'ok'


def part_status(db, part, on=None):
    """How worn / how overdue a part is. Distance and time intervals are both honoured (whichever is further along wins)."""
    on = on or today()
    end = part['retiredOn'] or on.isoformat()
    installed = part['installedOn']
    since_install = (part['initialMeters'] or 0) + distance_on(db, part['bikeId'], since=installed, until=end)
    last_check = _last_check_date(db, part)
    checked = db.execute("SELECT 1 FROM ServiceLog WHERE partId=? AND action<>'replaced' LIMIT 1", [part['id']]).fetchone()
    since_check = distance_on(db, part['bikeId'], since=last_check, until=end) + (0 if checked else (part['initialMeters'] or 0))
    d_install = (date.fromisoformat(end[:10]) - date.fromisoformat(installed)).days
    d_check = (date.fromisoformat(end[:10]) - date.fromisoformat(last_check)).days

    def ratio(dist, days, every_m, every_d):
        rs = []
        if every_m:
            rs.append(dist / every_m)
        if every_d:
            rs.append(days / every_d)
        return max(rs) if rs else None

    rc = ratio(since_check, d_check, part['checkEveryM'], part['checkEveryDays'])
    rr = ratio(since_install, d_install, part['replaceEveryM'], part['replaceEveryDays'])
    check = {'ratio': rc, 'level': _level(rc) if rc is not None else 'ok'}
    replace = {'ratio': rr, 'level': _level(rr) if rr is not None else 'ok'}
    worst = max((check['level'], replace['level']), key=lambda x: LEVEL_ORDER[x])
    due = 'replace' if LEVEL_ORDER[replace['level']] >= LEVEL_ORDER[check['level']] and replace['level'] != 'ok' else ('check' if check['level'] != 'ok' else None)
    return {'meters': since_install, 'meters_since_check': since_check, 'days': d_install, 'days_since_check': d_check, 'last_check': last_check,
            'check': check, 'replace': replace, 'level': worst, 'due': due, 'retired': bool(part['retiredOn'])}


def bike_health(db, bike_id):
    """Worst part level on a bike (for the card badge) and how many parts need attention."""
    levels = [part_status(db, p)['level'] for p in part_rows(db, bike_id)]
    return {'level': max(levels, key=lambda x: LEVEL_ORDER[x]) if levels else 'ok', 'attention': sum(1 for l in levels if l in ('due', 'overdue')), 'soon': sum(1 for l in levels if l == 'soon')}


# ---------- service log ----------
def log_service(db, bike_id, action, on=None, part_id=None, cost=None, notes=None, new_part=None):
    """Record work done. action 'replaced' retires `part_id` on that date and (unless new_part is False) fits a fresh one with the same intervals.
    new_part = optional dict(name=..., cost=..., initial_meters=...) to describe the replacement. Returns {'log': id, 'new_part': id|None}."""
    if action not in {a for a, _ in ACTIONS}:
        raise ValueError('select what you did')
    when = parse_date(on).isoformat() if on else today().isoformat()
    if parse_date(when) > today() + timedelta(days=1):
        raise ValueError('that date is in the future')
    b = get_bike(db, bike_id)
    if not b:
        raise ValueError('Headwind could not find that bike')
    part = None
    if part_id:
        part = db.execute('SELECT * FROM Part WHERE id=? AND bikeId=?', [part_id, bike_id]).fetchone()
        if not part:
            raise ValueError('that part is not on this bike')
    odo = (b['startMeters'] or 0) + distance_on(db, bike_id, until=when)
    cur = db.execute('INSERT INTO ServiceLog (bikeId, partId, date, action, odometerM, cost, notes) VALUES (?,?,?,?,?,?,?)', [bike_id, part_id, when, action, odo, _num(cost, 'cost'), _clean(notes, 500)])
    new_id = None
    if action == 'replaced' and part:
        db.execute('UPDATE Part SET retiredOn=? WHERE id=?', [when, part['id']])
        if new_part is not False:
            np_ = new_part or {}
            new_id = add_part(db, bike_id, part['kind'], name=np_.get('name') or part['name'], installed_on=when, initial_meters=np_.get('initial_meters') or 0, check_m=part['checkEveryM'],
                              replace_m=part['replaceEveryM'], check_days=part['checkEveryDays'], replace_days=part['replaceEveryDays'], notify=bool(part['notify']), cost=np_.get('cost'))
    return {'log': cur.lastrowid, 'new_part': new_id}


def delete_log(db, log_id):
    db.execute('DELETE FROM ServiceLog WHERE id=?', [log_id])


def service_log(db, bike_id, limit=200):
    return db.execute('''SELECT s.*, p.name AS partName FROM ServiceLog s LEFT JOIN Part p ON p.id=s.partId WHERE s.bikeId=? ORDER BY s.date DESC, s.id DESC LIMIT ?''', [bike_id, limit]).fetchall()


# ---------- alerts ----------
def _headline(bike, part, st, what, level):
    from services import units
    unit_m = lambda m: units.fmt_dist(m, places=0)
    iv_m = part['replaceEveryM'] if what == 'replace' else part['checkEveryM']
    iv_d = part['replaceEveryDays'] if what == 'replace' else part['checkEveryDays']
    done = st['meters'] if what == 'replace' else st['meters_since_check']
    days = st['days'] if what == 'replace' else st['days_since_check']
    bits = []
    if iv_m:
        bits.append(f'{unit_m(done)} of {unit_m(iv_m)}')
    if iv_d:
        bits.append(f'{days} of {iv_d} days')
    verb = {'check': 'check', 'replace': 'replacement'}[what]
    state = {'soon': 'is nearly due for', 'due': 'is due for', 'overdue': 'is overdue for'}[level]
    return f"{part['name']} on {bike['name']} {state} {verb} ({', '.join(bits)})"


def evaluate_alerts(db, rider_id=None, send=True):
    """Finds parts (and kit: services/kit.evaluate_alerts) that have newly crossed a threshold, remembers them (so each fires once per cycle) and optionally notifies.
    Returns the list of new alerts [{part, bike, what, level, text}]. Does not commit."""
    from services import features
    quiet = features.riders_without('maintenance', db)     # Gear maintenance off: nothing is checked or remembered, so it all comes when it's on
    if rider_id and rider_id in quiet:
        return []
    from services import whose
    q = f'''SELECT p.*, b.name AS bikeName, b.riderId AS riderId FROM Part p JOIN Bike b ON b.id=p.bikeId
           WHERE p.retiredOn IS NULL AND p.notify=1 AND b.archived=0 AND b.noWarnings=0 AND {whose.shown('b.riderId')}'''   # never a leftover's
    args = []
    if rider_id:
        q += ' AND b.riderId=?'; args.append(rider_id)
    if quiet:
        q += f" AND b.riderId NOT IN ({','.join('?' * len(quiet))})"; args += sorted(quiet)
    new = []
    for p in db.execute(q, args).fetchall():
        st = part_status(db, p)
        for what in ('check', 'replace'):
            lvl = st[what]['level']
            if lvl == 'ok':
                continue
            cycle = st['last_check'] if what == 'check' else p['installedOn']
            have = {r[0] for r in db.execute('SELECT level FROM PartAlert WHERE partId=? AND what=? AND cycle=?', [p['id'], what, cycle])}
            if lvl in have:
                continue
            for l in LEVEL_ORDER:                       # mark this and every lower level as announced; only the current one is sent
                if l != 'ok' and LEVEL_ORDER[l] <= LEVEL_ORDER[lvl]:
                    db.execute('INSERT OR IGNORE INTO PartAlert (partId, what, level, cycle) VALUES (?,?,?,?)', [p['id'], what, l, cycle])
            bike = {'name': p['bikeName']}
            new.append({'part': p['id'], 'bikeId': p['bikeId'], 'riderId': p['riderId'], 'what': what, 'level': lvl, 'text': _headline(bike, p, st, what, lvl)})
    try:
        from services import kit
        new += kit.evaluate_alerts(db, rider_id, skip=quiet)    # shoes and other kit past their replace-at distance, in the same message
    except Exception as e:
        log.warning('kit alerts failed (non-fatal): %s', e)
    if send and new:
        _notify(new)
    return new


def _notify(alerts):
    try:
        from services.notify import send_notification
        title = 'Gear: ' + (f'{len(alerts)} things need attention' if len(alerts) > 1 else 'something needs attention')
        send_notification(title, '\n'.join(a['text'] for a in alerts))
    except Exception as e:
        log.warning('gear notification failed (non-fatal): %s', e)
    try:
        from services.mqtt import push_gear_alert
        push_gear_alert(alerts)
    except Exception as e:
        log.warning('gear MQTT push failed (non-fatal): %s', e)


def due_items(db, rider_id, include_soon=True):
    """Every active part of the rider's bikes that needs attention, worst first (for the Gear page and the gear notice: services/gear_due.py). A bike with its
    warnings off (Bike.noWarnings) is left out."""
    out = []
    for b in list_bikes(db, rider_id):
        if b['noWarnings']:
            continue
        for p in part_rows(db, b['id']):
            st = part_status(db, p)
            if st['level'] == 'ok' or (st['level'] == 'soon' and not include_soon):
                continue
            out.append({'bike': b, 'part': p, 'status': st})
    out.sort(key=lambda x: -LEVEL_ORDER[x['status']['level']])
    return out


# ---------- photos ----------
_PHOTO_RE = re.compile(r'^(bike|kit)_\d+_[a-f0-9]{8}\.jpg$')
_PHOTO_TABLES = {'bike': 'Bike', 'kit': 'Kit'}             # a bike's picture, or shoes' and other kit's (services/kit.py), in the same folder
MAX_PHOTO_BYTES = 12 * 1024 * 1024


def photo_dir(db_path):
    d = os.path.join(os.path.dirname(os.path.abspath(db_path)), 'bikeimg')
    os.makedirs(d, exist_ok=True)
    return d


def valid_photo_name(name):
    return bool(_PHOTO_RE.match(name or ''))


def save_photo(db, bike_id, data, db_path, what='bike'):
    """Store an uploaded picture (any common format) as a resized JPEG; returns the new filename. The old picture is removed. what='kit' for
    an item of kit (bike_id is then its id)."""
    from PIL import Image
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError('that picture is too large. The maximum is 12 MB')
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as e:
        raise ValueError(limits.IMAGE_TOO_LARGE if limits.image_too_large(e) else 'that file is not a picture')
    img = img.convert('RGB')                                     # also drops EXIF (location etc.)
    img.thumbnail((1400, 1400), Image.LANCZOS)
    table = _PHOTO_TABLES[what]
    name = f'{what}_{bike_id}_{secrets.token_hex(4)}.jpg'
    d = photo_dir(db_path)
    img.save(os.path.join(d, name), 'JPEG', quality=85, optimize=True)
    old = db.execute(f'SELECT photo FROM {table} WHERE id=?', [bike_id]).fetchone()
    db.execute(f'UPDATE {table} SET photo=? WHERE id=?', [name, bike_id])
    if old and old[0] and valid_photo_name(old[0]):
        try:
            os.remove(os.path.join(d, old[0]))
        except OSError:
            pass
    return name


def remove_photo(db, bike_id, db_path, what='bike'):
    table = _PHOTO_TABLES[what]
    old = db.execute(f'SELECT photo FROM {table} WHERE id=?', [bike_id]).fetchone()
    db.execute(f'UPDATE {table} SET photo=NULL WHERE id=?', [bike_id])
    if old and old[0] and valid_photo_name(old[0]):
        try:
            os.remove(os.path.join(photo_dir(db_path), old[0]))
        except OSError:
            pass
