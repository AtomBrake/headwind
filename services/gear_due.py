"""What gear is due, kept small enough for every page to read: how many parts and items of kit need attention and the first few names, without
those that are only due soon. gear.due_items runs several queries a part (20 ms for 45 parts, 70 ms for 180), too many for a page that isn't
about gear.

GearDue holds a row an athlete, good for the day it was worked out and until something it depends on changes:
* Triggers empty the table on any change to a bike, a part, a service entry, an item of kit, or the gear, distance or date of an activity, so
  no way of writing can forget to (services/data_version.py does the same). An activity put back from Recently deleted is a REPLACE, which
  fires no delete trigger, so any new activity empties it, with gear or without.
* The day, since a part checked every 90 days falls due with no activity, and one dated tomorrow counts from tomorrow.

A page reads summary_sql(<its SQL for the athlete>), one value with no parameters, and hands it to from_sql(). When that is
NULL or another day's, from_sql works it out then and keeps it: once after each change, and once a day. It doesn't look at whether Gear maintenance is on
(services/features.py), as due_items doesn't: ask before calling it."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)

NAMES = 4                   # how many are named, as on the dashboard
LOCK_WAIT_MS = 100          # a page doesn't wait longer than this to keep a summary while something else is writing


def summary_sql(rider):
    """The kept summary as one JSON value, its day in it. rider: SQL for the athlete's id."""
    return f"SELECT json_object('day', day, 'count', count, 'items', json(items)) FROM GearDue WHERE riderId={rider}"


def ensure_table(db):
    """The table alone, for its database step: a new database has no gear tables to put triggers on until after the steps. riderId isn't the
    primary key, as deleting an athlete empties it (services/athlete_data.REFERENCES)."""
    db.execute('CREATE TABLE IF NOT EXISTS GearDue (riderId INTEGER UNIQUE, day TEXT NOT NULL, count INTEGER NOT NULL, items TEXT NOT NULL)')


def ensure_schema(db):
    """The table and its triggers. Run after database.heavy_last, as a rebuild of Activity can drop them. Any summary goes, since an update
    can change what counts as due. Does not commit."""
    ensure_table(db)
    clear = 'BEGIN DELETE FROM GearDue; END'
    want = {f'GearDue_{table}_{op.lower()}': f'AFTER {op} ON {table} {clear}'
            for table in ('Bike', 'Part', 'ServiceLog', 'Kit') for op in ('INSERT', 'UPDATE', 'DELETE')}
    cols = ('bikeId', 'kitId', 'distance', 'startDateLocal')
    want['GearDue_Activity_insert'] = f'AFTER INSERT ON Activity {clear}'
    want['GearDue_Activity_update'] = (f"AFTER UPDATE OF {', '.join(cols)} ON Activity "
                                       'WHEN COALESCE(OLD.bikeId, NEW.bikeId, OLD.kitId, NEW.kitId) IS NOT NULL '
                                       f"AND ({' OR '.join(f'NEW.{c} IS NOT OLD.{c}' for c in cols)}) {clear}")
    want['GearDue_Activity_delete'] = f'AFTER DELETE ON Activity WHEN COALESCE(OLD.bikeId, OLD.kitId) IS NOT NULL {clear}'
    have = dict(db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'GearDue%'").fetchall())
    for name, body in want.items():
        sql = f'CREATE TRIGGER {name} {body}'
        if have.get(name) != sql:                           # only write when missing or changed, so start-up never takes a write lock needlessly
            db.execute(f'DROP TRIGGER IF EXISTS {name}')
            db.execute(sql)
    if db.execute('SELECT 1 FROM GearDue LIMIT 1').fetchone():
        db.execute('DELETE FROM GearDue')


def today():
    """The day a summary is good for: gear.today, the day due_items counts to."""
    from services import gear
    return gear.today().isoformat()


def work_out(db, rider_id):
    """{'count', 'items': [{'name', 'bike', 'what'}]} from due_items: kit first, then bike parts, each worst first, as the dashboard has them.
    bike is None for kit; what is 'replace' or 'check'."""
    from services import gear, kit
    items = [{'name': d['kit']['name'], 'bike': None, 'what': 'replace'} for d in kit.due_items(db, rider_id, include_soon=False)]
    items += [{'name': d['part']['name'], 'bike': d['bike']['name'], 'what': d['status']['due']} for d in gear.due_items(db, rider_id, include_soon=False)]
    return {'count': len(items), 'items': items[:NAMES]}


def from_sql(db, rider_id, raw):
    """work_out's answer from summary_sql's value for this athlete, or worked out now when that is None or another day's."""
    kept = json.loads(raw) if raw else None
    if kept and kept.pop('day') == today():
        return kept
    return _refresh(db, rider_id)


def summary(db, rider_id):
    """work_out's answer for any athlete, kept or worked out now, for a caller that hasn't read summary_sql."""
    row = db.execute(summary_sql('?'), [rider_id]).fetchone()
    return from_sql(db, rider_id, row[0] if row else None)


def _refresh(db, rider_id):
    """Work it out and keep it. The write lock is taken before anything is read, so a change by another process can't land between the two and
    leave an old answer behind. When something else holds the lock the answer isn't kept, and the next page tries again. Commits, unless the
    caller is in a transaction of its own."""
    if db.in_transaction:
        return _keep(db, rider_id)
    wait = db.execute('PRAGMA busy_timeout').fetchone()[0]
    db.execute(f'PRAGMA busy_timeout = {LOCK_WAIT_MS}')
    try:
        db.execute('BEGIN IMMEDIATE')
    except sqlite3.OperationalError as e:
        log.debug('Gear summary not kept: %s', e)
        return work_out(db, rider_id)
    finally:
        db.execute(f'PRAGMA busy_timeout = {wait}')
    try:
        out = _keep(db, rider_id)
        db.commit()
        return out
    except Exception:
        db.rollback()
        raise


def _keep(db, rider_id):
    day = today()                                           # before due_items asks, so one worked out across midnight is for the day that's over
    out = work_out(db, rider_id)
    db.execute('INSERT OR REPLACE INTO GearDue (riderId, day, count, items) VALUES (?,?,?,?)', [rider_id, day, out['count'], json.dumps(out['items'])])
    return out
