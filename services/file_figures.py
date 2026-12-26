"""The figures of files saved before the import corrected them (services/checks/file_figures.py), put right once by repair():

- calories that are only the work at the pedals, about a quarter of what was burned (parser.work_as_calories);
- a distance of 0 on an activity with a GPS track (parser.distance_of_track);
- an average speed that isn't the distance over the moving time (parser.average_disagrees). Where the average was the device's own without the
  stops that its timer counted, the moving time is what's wrong, and becomes the track's;
- heights that a device writes while its barometer gives none (parser.without_stuck_heights), taken out of the altitude. The climb is the
  device's own, which didn't count them."""
import json
import logging

from services import streams as _streams

log = logging.getLogger(__name__)
_BATCH = 50


def _recorded(row):
    """The row's figures as recorded: under an uplift day's, and before the calorie adjustment."""
    from services import uplift
    now = {**dict(row), **uplift.recorded(row)}
    now['calories'] = row['caloriesRaw'] if row['caloriesRaw'] is not None else row['calories']
    return now


def saved(db, act_id):
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    return _recorded(row) if row else None


def put(db, act_id, cols):
    """Write these over the recorded figures: the average speed follows (services/gpx_totals.put), and calories take the athlete's adjustment.
    Does not commit. Returns the Activity columns newly recorded, for checks.changed."""
    from services import calorie_adjust, gpx_totals
    cols = dict(cols)
    kcal = cols.pop('calories', None)
    if kcal is not None:                                 # with no raw figure the adjustment never applied to it (calorie_adjust.reapply_all)
        db.execute("""UPDATE Activity SET calories=CASE WHEN caloriesRaw IS NULL THEN ? ELSE ? END,
                      caloriesRaw=CASE WHEN caloriesRaw IS NULL THEN NULL ELSE ? END, updatedAt=datetime('now') WHERE id=?""",
                   [kcal, calorie_adjust.apply(kcal), kcal, act_id])
    return gpx_totals.put(db, act_id, cols) if cols else ()


def _look(row, streams):
    """({column: new} for the history, {column: new} beside it, whether the streams changed) for one activity."""
    from services import parser
    from services.moving_time import stravas
    rec, sport = _recorded(row), row['sportType']
    new, beside, changed = {}, {}, False
    alt = (streams.get('altitude') or {}).get('data') or []
    clean = parser.without_stuck_heights(alt)
    if clean is not alt:
        changed = True
        if any(v is not None for v in clean):
            streams['altitude'] = {'data': parser._carried(clean)}
        else:
            del streams['altitude']
    if parser.work_as_calories(rec['calories'], streams, row['averageWatts'], row['elapsedTime']):
        new['calories'] = parser.calories_burned(rec['calories'])
    if not rec['distance']:
        metres = parser.distance_of_track(streams, sport)
        if metres:
            changed, new['distance'] = True, metres
            if not row['maxSpeed']:
                beside['maxSpeed'] = parser.extremes_from_streams(streams, sport).get('maxSpeed') or 0
        return new, beside, changed
    times = 0 if stravas(row) else parser.average_disagrees(rec['averageSpeed'], rec['distance'], rec['movingTime'], sport)
    if times:
        on_track = int(parser.track_moving_time(streams) + parser.lead_in_time(streams)) if streams else 0
        moving = parser.moving_without_stops(times, rec['movingTime'], on_track)
        if moving != rec['movingTime']:
            new['movingTime'] = moving
        else:
            beside['averageSpeed'] = round(rec['distance'] / moving, 4)
    return new, beside, changed


def repair(db):
    """Run once (Settings.fileFiguresDone). Not a friend's activities: their own Headwind makes this repair and sends them again. Commits.
    Returns {'ran', 'fixed': [(id, {column: old}, {column: new})], 'averages': how many had only the average speed put right, 'heights': how
    many lost false heights}."""
    from services import checks
    from services.checks import auto
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT fileFiguresDone FROM Settings WHERE id=1').fetchone()
    if not s or s['fileFiguresDone']:
        return {'ran': False}
    fixed, averages, heights = [], 0, 0
    kept = auto.kept_ids(db, 'file_figures')
    # Only those whose figures can be wrong: with power and calories; no distance; an average that disagrees; or from a file, for its heights
    ids = [r[0] for r in db.execute(rf"""SELECT id FROM Activity WHERE COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL}) AND (
                                         (averageWatts > 0 AND calories > 0 AND averageWatts * elapsedTime / 4184.0 >= 0.45 * calories)
                                         OR (COALESCE(distance, 0) = 0 AND startLat IS NOT NULL)
                                         OR (uplift = 1 AND averageSpeed > 0)
                                         OR (distance > 0 AND movingTime > 0 AND averageSpeed > 0 AND abs(averageSpeed * movingTime / distance - 1) > 0.05)
                                         OR id LIKE 'imp\_%' ESCAPE '\')""") if r[0] not in kept]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            act_id, facets = r['id'], set()
            try:
                streams = json.loads(r['streams'] or '{}')
                new, beside, changed = _look(r, streams)
            except (TypeError, ValueError, KeyError, AttributeError, IndexError):
                log.warning('The figures of %s were not looked at', act_id, exc_info=True)
                continue
            if not (new or beside or changed):
                continue
            columns = ()
            if changed:
                _streams.save(db, act_id, json.dumps(streams))
                facets |= {'track', 'heights'}
                heights += 'distance' not in new
            if new:
                rec = _recorded(r)
                before = {c: rec[c] or 0 for c in new}
                columns = put(db, act_id, new)
                auto.note(db, act_id, 'file_figures', before, new)
                fixed.append((act_id, before, new))
            if beside:
                columns += tuple(put(db, act_id, beside))
                averages += 'averageSpeed' in beside
            if new or beside:
                facets.add('figures')
            checks.changed(db, act_id, facets, derived=changed, columns=columns)
        db.commit()
    db.execute('UPDATE Settings SET fileFiguresDone=1 WHERE id=1')
    db.commit()
    if fixed or averages or heights:
        log.warning('Figures of files put right: calories %d, distance %d, moving time %d, only the average speed %d; false heights taken out: %d',
                    *(sum(c in n for _, _, n in fixed) for c in ('calories', 'distance', 'movingTime')), averages, heights)
    return {'ran': True, 'fixed': fixed, 'averages': averages, 'heights': heights}
