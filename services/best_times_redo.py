"""Every best time worked out again, once after an update that changed how they're read, in the worker while pages are open: rides' best efforts
(services/best_efforts) and runs' and swims' best times (services/sport_records) in one pass over the streams. Start-up only queues it
(database._every_start), since a small server took minutes over it and nothing else there needs it."""
from services import best_efforts, jobs, sport_records, tasks, units, whose
from services import streams as _streams

JOB = 'best_efforts_redo'
_RECORDS = ('SELECT e.distanceMi, MIN(e.elapsedSecs) FROM BestEffort e JOIN Ride a ON a.id = e.activityId WHERE a.riderId IS ? '
            'GROUP BY e.distanceMi')


def due(db):
    """Which of the two once-only passes over the best times is still to do, as {'clean', 'spread'}, or None for neither. clean
    (Settings.bestEffortsCleanDone): the impossible stretches left out. spread (bestEffortsSpreadDone): the device's distance read from one
    change to the next. redo() does both at once, working each time out as effort_series reads now."""
    s = db.execute('SELECT bestEffortsCleanDone, bestEffortsSpreadDone FROM Settings WHERE id=1').fetchone()
    todo = {'clean': not s[0], 'spread': not s[1]} if s else {}
    return todo if any(todo.values()) else None


def queue(db, stopped=False):
    """Queue redo() for the worker when it's due and not queued already: at every start (database._every_start), and by the worker as it
    starts, since it's then that a run the last one was stopped in counts as over (jobs.fail_orphans). stopped: nothing can be running (a
    backup being restored), so a run under way when it was made is over too. Commits."""
    if not due(db):
        return None
    if stopped:
        db.execute("UPDATE Job SET state='failed', error='stopped when the backup was made', finishedAt=? WHERE kind=? AND state='running'",
                   [jobs.now(), JOB])
        db.commit()
    return jobs.enqueue(db, JOB)


def redo(db, rider_id, on_batch=None):
    """Every ride's best efforts, in miles and km, and every run's and swim's best times, worked out again from the streams, a batch at a time
    (best_efforts.redo_batches): rider_id's own first (the owner's), then friends', the newest first. In the worker, while pages are open:
    they show each activity's old times until its batch is written, never none. Stopped partway, it starts again from the beginning at the
    next start, which comes to the same. Commits. Returns None when it isn't due, else {'scanned': rides read, 'changed': [(kind, distance, old secs, new secs)]}:
    rider_id's records that moved, kind 'ride' (miles), 'run' or 'swim' (metres)."""
    if not due(db):
        return None

    def records():
        out = {('ride', r[0]): r[1] for r in db.execute(_RECORDS, [rider_id])}
        for k in sport_records.DISTANCES:
            out.update({(k, m): r['elapsedSecs'] for m, r in sport_records.bests(db, rider_id, k).items()})
        return out

    def work(r):
        text = _streams.unpack(r[3])
        return (best_efforts.compute_best_efforts(text, tuple(best_efforts.SETS)) if r[4] and text else None,
                sport_records.compute(text, sport_records.kind(r[2])) if sport_records.kind(r[2]) else None)

    def write(r, found):
        if found[0] is not None:
            best_efforts.write_best_efforts(db, r[0], r[1], found[0])
        sport_records.write(db, r[0], r[1], r[2], found[1])
        return found[0] is not None

    before, kind = records(), sport_records.kind_sql('a.sportType')
    ids = [r[0] for r in db.execute(f"""SELECT a.id FROM Activity a WHERE (EXISTS (SELECT 1 FROM Ride r WHERE r.id = a.id) AND {_streams.has_sql('a')})
                                        OR {kind} IS NOT NULL ORDER BY a.riderId IS NOT ?, a.startDateLocal DESC""", [rider_id])]
    scanned = best_efforts.redo_batches(db, ids, work, write, on_batch)
    db.execute(f'DELETE FROM SportEffort WHERE NOT EXISTS (SELECT 1 FROM Activity a WHERE a.id = SportEffort.activityId AND {kind} = SportEffort.kind)')
    db.execute('UPDATE Settings SET bestEffortsCleanDone=1, bestEffortsSpreadDone=1, bestEffortsKmDone=1 WHERE id=1')     # km: fill_km's, done here too
    db.commit()
    after = records()
    return {'scanned': scanned, 'changed': [(*k, before.get(k), after.get(k)) for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]}


@jobs.handler(JOB)
def _redo_job(job):
    """redo() with its progress on Settings → Status and logs, and what it did in the list of what an update changed."""
    from database import _mmss, get_db
    db = get_db()
    todo = due(db)
    if not todo:
        return
    cut_short = db.execute("SELECT 1 FROM TaskLog WHERE task=? AND status='failed' LIMIT 1", [JOB]).fetchone()
    with tasks.run(db, JOB, 'Best times worked out again') as t:
        res = redo(db, whose.owner_rider_id(), on_batch=lambda done, total: tasks.progress(db, t.id, done, total))
        n = res['scanned']
        t.result = f"Calculated for {n:,} ride{'' if n == 1 else 's'} and every run and swim"
    labels = {k: dict(sport_records.DISTANCES[k]) for k in sport_records.DISTANCES}
    moved = [(units.localise(f'{d:g} miles') if k == 'ride' else labels[k].get(d, f'{d:g} m')) + f' {k}: {_mmss(old)} → {_mmss(new)}'
             for k, d, old, new in res['changed'] if old and new]
    tasks.record(db, 'startup:best_efforts_spread', 'Best times worked out again',
                 f'Best times worked out again for {n:,} rides and every run and swim, because the old method had two errors. It lost most of '
                 'the distance from watches that record it only every 30 seconds. It also let a best time in a pool include a length that was '
                 'not complete. '
                 + ('Headwind does not include parts that are not possible (faster than 108 km/h on a bike, or a distance from the speed sensor '
                    'that is much more than the GPS distance). ' if todo['clean'] else '')
                 + (f"Records that changed: {'; '.join(moved[:8])}{'…' if len(moved) > 8 else ''}." if moved else 'No record changed.')
                 + (' This job stopped and started again, thus the list does not show the records that changed before that.' if cut_short else ''))
    db.commit()
