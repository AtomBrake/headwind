"""Recently deleted: an activity deleted here is kept whole for DAYS, so it can be put back as it was.

The bin is ActivityDuplicate rows with status 'deleted', the same rows that have always remembered a deleted id so no sync brings it back
(duplicates.is_deleted). A row in the bin has the whole Activity row in rowJson and streams, as a copy set aside does (duplicates.park); a
bare tombstone has '{}' (one purged from the bin, one deleted before the bin, a Garmin activity left out on To review). Its photos stay on disk and in
ActivityPhoto under its id, and the copies set aside behind it stay parked behind it, so they come back with it. Its segment times, best times
and the rest are worked out again when it is restored (duplicates.rebuild_derived), as they would be for any activity that arrives.

After DAYS, purge() cuts each one down to the bare tombstone and deletes its photo files then, and its original file (services/originals.sweep).

Its reason says how it was deleted (HOW), so the list can show whether one went on purpose: on its page, picked on a list, with the blips, ... One
put in the bin before that was recorded says 'deleted by you'."""
import logging
from services import streams, whose

log = logging.getLogger(__name__)
DAYS = 30
RESTORE_JOB = 'bin_restore'     # Restore all: a bunch restored in the background (routes/import_rides), its progress polled by its page
TASK = 'bin_restore'            # its TaskLog rows, on Settings → Status and logs
_BINNED = "status='deleted' AND rowJson<>'{}'"
# The ones the list shows, and so the only ones restore() and empty() take by id: a leftover athlete's stay out, as they do from every list
_SHOWN = whose.shown('riderId', or_none=True)
# How an activity was deleted (ActivityDuplicate.reason), as the list says it after "Deleted <when>"
HOW = {'page': 'on its page',
       'phone': 'in the phone app',
       'list': 'selected on an activity list',
       'blips': 'with Delete all blips (under 160 m, or no recorded data)',
       'check': 'from its "looks wrong" question',
       'garmin': 'here after you deleted it in Garmin'}


def put(db, row, how='page'):
    """Put a deleted activity in the bin: `row` is its Activity row as it was, read before the delete; `how` one of HOW's keys. One the rider kept
    apart from another recording ('kept_both') keeps that other id in primaryId, so the two are still kept apart when it is restored. Does not
    commit."""
    from services import duplicates
    duplicates.ensure_schema(db)
    apart = db.execute("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='kept_both'", [row['id']]).fetchone()
    db.execute("INSERT OR REPLACE INTO ActivityDuplicate (id, primaryId, riderId, source, reason, status, rowJson, streams) VALUES (?,?,?,?,?,?,?,?)",
               [row['id'], apart[0] if apart else '', row['riderId'], 'deleted', how if how in HOW else 'page', 'deleted', *streams.apart(row)])
    from services import nudge
    nudge.activities(db, row['riderId'])                # friends drop their copy


def moment(db):
    """Now, as the bin dates a delete: for deleted_at, so a delete of many is one bunch."""
    return db.execute("SELECT datetime('now')").fetchone()[0]


def deleted_at(db, act_id, at):
    """Date a delete as the moment the one of many it's part of began: batches() groups by it, and a big one takes minutes. Does not commit."""
    db.execute("UPDATE ActivityDuplicate SET parkedAt=? WHERE id=? AND status='deleted'", [at, act_id])


def listing(db):
    """What's in the bin, most recently deleted first: id, riderId, riderName, deletedAt, until, how (HOW's words, '' when not recorded), and
    what it had, enough to tell whether it was meant to go: start, name, sport, distance, times, climb, heart rate, power, calories, steps,
    where it started, where it came from (source, originId, link), whether it had a GPS track (indoor: none to have) or any streams, and why it was flagged. Only these
    are read out of rowJson, not its streams. One that is live again (imported from a file since) isn't listed, nor a leftover athlete's."""
    from services import duplicates, origin
    from services.sports import is_virtual
    duplicates.ensure_schema(db)
    out = []
    for r in db.execute(f"""
        SELECT d.id, d.riderId, r.name AS riderName, d.parkedAt AS deletedAt, date(d.parkedAt, '+{DAYS} days') AS until, d.reason,
               d.streams IS NOT NULL AS hasStreams,
               json_extract(d.rowJson, '$.startDateLocal') AS startDateLocal, json_extract(d.rowJson, '$.name') AS name,
               json_extract(d.rowJson, '$.sportType') AS sportType, json_extract(d.rowJson, '$.distance') AS distance,
               json_extract(d.rowJson, '$.movingTime') AS movingTime, json_extract(d.rowJson, '$.elapsedTime') AS elapsedTime,
               json_extract(d.rowJson, '$.totalElevationGain') AS climb, json_extract(d.rowJson, '$.averageHeartrate') AS heartRate,
               json_extract(d.rowJson, '$.averageWatts') AS watts, json_extract(d.rowJson, '$.calories') AS calories,
               json_extract(d.rowJson, '$.steps') AS steps, json_extract(d.rowJson, '$.city') AS city,
               json_extract(d.rowJson, '$.source') AS source, json_extract(d.rowJson, '$.originId') AS originId,
               COALESCE(json_extract(d.rowJson, '$.summaryPolyline'), '') <> '' AS hasRoute,
               CASE WHEN COALESCE(json_extract(d.rowJson, '$.flagDismissed'), 0) THEN NULL ELSE json_extract(d.rowJson, '$.flagReason') END AS flag,
               COALESCE(json_extract(d.rowJson, '$.notes'), '') <> '' AS hasNotes,
               (SELECT COUNT(*) FROM ActivityPhoto p WHERE p.activityId = d.id) AS photos
        FROM ActivityDuplicate d LEFT JOIN Rider r ON r.id = d.riderId
        WHERE d.{_BINNED} AND d.id NOT IN (SELECT id FROM Activity) AND {whose.shown('d.riderId', or_none=True)}
        ORDER BY d.parkedAt DESC, d.id"""):
        b = dict(r)
        b['how'] = HOW.get(b.pop('reason'), '')
        b['came_from'] = came_from(b)
        b['link'] = origin.link(b['id'], b['originId'])
        b['indoor'] = is_virtual(b['sportType'])           # no GPS track to miss
        out.append(b)
    return out


def ids_of(db, rid):
    """The ids in the bin of this athlete, the list's or not (deleting a leftover empties theirs)."""
    return [r[0] for r in db.execute(f'SELECT id FROM ActivityDuplicate WHERE {_BINNED} AND riderId=?', [rid])]


def came_from(b):
    """Where a binned activity came from, in words: 'Garmin', 'Strava', 'Phone app', 'Typed in', 'File import' or ''."""
    from services import origin
    l = origin.link(b['id'], b.get('originId'))
    if l:
        return l['name']
    src, aid = b.get('source') or '', str(b['id'])
    if src in ('android', 'ios', 'phone', 'sensor-recovery'):
        return 'Phone app'
    if src == 'manual' or aid.startswith('man_'):
        return 'Typed in'
    if aid.startswith('imp_'):
        return 'File import'
    return ''


def batches(binned):
    """listing() in the bunches they were deleted in: one delete of many (a list's pick, the blips) puts them in the bin in the same second and
    the same way. [{'deletedAt', 'until', 'how', 'items'}], most recent first."""
    out = []
    for b in binned:
        if out and (out[-1]['deletedAt'], out[-1]['how']) == (b['deletedAt'], b['how']):
            out[-1]['items'].append(b)
        else:
            out.append({'deletedAt': b['deletedAt'], 'until': b['until'], 'how': b['how'], 'items': [b]})
    return out


def restore(db, act_id):
    """Put an activity in the bin back as it was: its row (notes, gear, commute, AI analysis), photos and the copies set aside behind it; then
    what's derived from it is worked out again. A bike or kit deleted since is taken off it, and it gets the default instead, as a new activity
    would. If another recording of the same session arrived while it was in the bin, the better of the two is kept and the other set aside
    (duplicates.resolve). Returns the id that now stands for it (its own, or the one it was set aside behind), or None when there is nothing to
    restore (a leftover athlete's too: see _SHOWN). Commits."""
    from services import duplicates, gear, ingest
    d = db.execute(f'SELECT primaryId FROM ActivityDuplicate WHERE id=? AND {_BINNED} AND {_SHOWN}', [act_id]).fetchone()
    if not d or db.execute('SELECT 1 FROM Activity WHERE id=?', [act_id]).fetchone():
        return None
    _, row = duplicates._restore(db, act_id)
    if d['primaryId']:                                  # kept apart from another recording before it was deleted: still kept apart
        db.execute("UPDATE ActivityDuplicate SET status='kept_both', streams=NULL WHERE id=?", [act_id])
    else:
        db.execute('DELETE FROM ActivityDuplicate WHERE id=?', [act_id])
    lost = False
    for col, table in (('bikeId', 'Bike'), ('kitId', 'Kit')):
        if row.get(col) and not db.execute(f'SELECT 1 FROM {table} WHERE id=?', [row[col]]).fetchone():
            db.execute(f'UPDATE Activity SET {col}=NULL WHERE id=?', [act_id])
            lost = True
    duplicates.rebuild_derived(db, act_id)
    dup = duplicates.resolve(db, act_id)
    kept = (dup or {}).get('kept', act_id)
    gear.on_ride_added(db, kept, stamp=lost)            # also attaches a phone's sensor recording, let go of when it was deleted
    ingest.after_ride_added(db, kept)
    from services import nudge
    nudge.activities(db, row.get('riderId'))
    db.commit()
    log.warning('Recently deleted: %s restored%s', act_id, f', set aside behind {kept}, the same session' if kept != act_id else '')
    return kept


def restore_many(db, ids, on_each=None):
    """restore() each of ids, for Restore all. Each commits, so a run cut short leaves the rest in the bin, to restore again. on_each(done) after
    each one. Returns how many came back."""
    n = 0
    for i, act_id in enumerate(ids, 1):
        if restore(db, act_id):
            n += 1
        if on_each:
            on_each(i)
    return n


def empty(db, ids, db_path, everyone=False, files=True):
    """Cut these bin entries down to the bare tombstone now: their photos (files too) and the copies set aside behind them go; the id stays
    remembered, so no sync brings it back. Only the ones the list shows (_SHOWN), unless everyone (purge: a leftover athlete's expire too).
    files=False: their photos' rows only, as photos.delete_for. Returns how many. Does not commit."""
    from services import best_efforts, photos
    done = []
    which = _BINNED if everyone else f'{_BINNED} AND {_SHOWN}'
    for act_id in ids:
        if not db.execute(f'SELECT 1 FROM ActivityDuplicate WHERE id=? AND {which}', [act_id]).fetchone():
            continue
        if not db.execute('SELECT 1 FROM Activity WHERE id=?', [act_id]).fetchone():     # one live again (a file imported since) keeps its own
            db.execute("UPDATE ActivityDuplicate SET rowJson='{}', streams=NULL, status='discarded' WHERE primaryId=? AND status='parked' AND id<>?", [act_id, act_id])
            db.execute("UPDATE ActivityDuplicate SET primaryId='' WHERE primaryId=? AND status='kept_both'", [act_id])
            photos.delete_for(db, [act_id], db_path, files=files)
            best_efforts.delete_for(db, 'activityId=?', [act_id])     # a run's from a Strava export, which workouts.forget leaves
        db.execute("UPDATE ActivityDuplicate SET rowJson='{}', streams=NULL, primaryId='' WHERE id=? AND status='deleted'", [act_id])
        done.append(act_id)
    return len(done)


def purge(db, db_path):
    """Everything deleted more than DAYS ago: emptied (empty). Run at start-up and hourly. Commits. Returns how many."""
    from services import duplicates
    duplicates.ensure_schema(db)
    ids = [r[0] for r in db.execute(f"SELECT id FROM ActivityDuplicate WHERE {_BINNED} AND parkedAt < datetime('now', '-{DAYS} days')")]
    n = empty(db, ids, db_path, everyone=True)
    db.commit()
    try:
        from services import originals
        originals.ensure_schema(db)
        originals.sweep(db)                             # the files of activities gone for good, this way or any other
    except Exception:
        log.warning('Clearing up the original files failed', exc_info=True)
    if n:
        log.warning('Recently deleted: %d activit%s deleted more than %d days ago emptied from the bin', n, 'y' if n == 1 else 'ies', DAYS)
    return n
