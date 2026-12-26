"""Moving times a device got wrong. A Garmin whose battery went flat, or that restarted mid-ride, can write a lap timer of a few seconds for the
whole ride (9 s for 11 km: 2,766 mph), and a TCX import took it as the moving time. services/parser.parse_tcx now works it out from the track
when the device's is under half of that, as Strava does; repair() puts right the activities stored before 0.7.7, from their streams.

The opposite: a device with auto-pause off counts every stop, so a bike park day spent in the uplift queue came in at 7 hours moving where Strava
says 2. FIT and TCX imports now take the track's then too (parser.pick_moving_time); repair_paused() puts right those already stored.

Neither touches a moving time that is Strava's (stravas()): a Strava export gives its own from activities.csv, which counts slow movement the
track's 0.3 m/s floor doesn't (a bike park day of uplifts), so it can be well over or under the track's and still be right.

But for a few recordings Strava's is the whole elapsed time, every stop counted (parser.strava_counted_stops). Those take the track's too: as an
export is imported (take_stravas) and once for what's stored (repair_stravas). They then have no rawData.stravaMoving, as the moving time isn't
Strava's."""
import json
import logging

from services.parser import LEAD_MIN_S, PAUSED_SLACK, STRAVA_WHOLE, lead_in_time, strava_counted_stops, track_moving_time, within_elapsed
from services import streams as _streams

log = logging.getLogger(__name__)
_BATCH = 50


def stravas(row):
    """True when the activity's moving time is the one a Strava export gave it (rawData.stravaMoving, kept by routes/import_rides since 0.7.13).
    Any repair that works a moving time out again from the track leaves these alone."""
    try:
        strava = json.loads(row['rawData'] or '{}').get('stravaMoving')
    except (TypeError, ValueError, AttributeError):
        return False
    return strava is not None and abs((row['movingTime'] or 0) - strava) <= 1


def take_stravas(act, secs, sport=None, distance=None):
    """Strava's moving time onto a parsed activity, and rawData.stravaMoving to say it's Strava's, so that no repair works it out from the track.
    When it counted every stop, the track's instead, with no stravaMoving, and the fix kept for the history. The activity's elapsed time must be
    the one it's saved with. The average speed is the caller's. Returns True when the track's was taken."""
    from services.checks import auto
    from services.checks.moving_time import WHAT_STRAVA
    secs = int(secs)
    auto.drop(act, 'moving_time')                           # Strava's, not one the file's was put right to
    raw = json.loads(act.get('rawData') or '{}') or {}
    raw.pop('stravaMoving', None)
    try:
        streams = json.loads(act.get('streams') or '{}')
    except ValueError:
        streams = {}
    on_track = strava_counted_stops(secs, streams, act.get('elapsedTime'), sport or act.get('sportType'), distance or act.get('distance'))
    if on_track:
        act['movingTime'] = on_track
        auto.fix(act, 'moving_time', {'movingTime': secs}, {'movingTime': on_track}, what=WHAT_STRAVA)
    else:
        act['movingTime'] = raw['stravaMoving'] = secs
    act['rawData'] = json.dumps(raw)
    return bool(on_track)


def _calories(db, row, rec, secs):
    """{'caloriesRaw', 'calories'} for this moving time, when the saved ones are Headwind's own estimate from the old one (a ride whose file had
    none: import_rides._insert): exactly what estimate_ride_calories gives for the weight on the day it was saved. {} when they're a device's,
    Strava's or typed in, or can't be told."""
    from services.calorie_adjust import pair
    from services.parser import estimate_ride_calories
    from services.sports import RIDES
    was = rec.get('caloriesRaw')
    if not was or row['sportType'] not in RIDES or not row['createdAt']:
        return {}
    logs = db.execute("""SELECT weightKg, logDate >= date(?, '-7 days') FROM WeightLog WHERE riderId=? AND logDate <= date(?)
                         ORDER BY logDate DESC LIMIT 12""", [row['createdAt'], row['riderId'], row['createdAt']]).fetchall()
    if not logs:
        return {}
    recent = [r[0] for r in logs if r[1]]                   # as goal_model.current_weight_kg had it that day
    kg = sum(recent) / len(recent) if recent else logs[0][0]
    if estimate_ride_calories(rec['distance'], rec['movingTime'], kg) != was:
        return {}
    return dict(zip(('caloriesRaw', 'calories'), pair(estimate_ride_calories(rec['distance'], secs, kg))))


def put(db, act_id, secs):
    """Write a moving time over the recorded one, with the average speed and any calories estimated from it (_calories). On an uplift day it's the
    recording under the day that changes, and the day's own figures follow (services/uplift.refresh). Does not commit. Returns the Activity
    columns newly recorded, for checks.changed: none on an uplift day, whose recording has them already."""
    from services import uplift
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    rec = uplift.recorded(row)
    new = {'movingTime': secs, 'averageSpeed': round((rec['distance'] or 0) / secs, 4), **_calories(db, row, rec, secs)}
    if row['uplift'] == 1:
        db.execute('UPDATE Activity SET upliftRaw=? WHERE id=?', [json.dumps({**rec, **new}), act_id])
        uplift.refresh(db, act_id)
        return ()
    db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in new)} WHERE id=?", [*new.values(), act_id])
    return tuple(new)


def _note(db, r, on_track):
    """The fix in the activity's history when it's worth one (services/checks/moving_time.logged). Does not commit."""
    from services.checks import auto
    from services.checks.moving_time import logged
    if logged(r['movingTime'], on_track):
        auto.note(db, r['id'], 'moving_time', {'movingTime': r['movingTime']}, {'movingTime': on_track})


def repair(db):
    """Run once (Settings.movingTimeFixDone): every activity whose moving time is under half what its own track shows gets the track's, and the
    average speed that goes with it, in its history (services/checks/moving_time.py). Not one that is Strava's (stravas()), nor one whose moving
    time the athlete keeps as recorded. Commits. Returns {'ran', 'fixed': [(id, name, old secs, new secs)]}."""
    from services.checks import auto
    s = db.execute('SELECT movingTimeFixDone FROM Settings WHERE id=1').fetchone()
    if not s or s['movingTimeFixDone']:
        return {'ran': False}
    fixed = []
    kept = auto.kept_ids(db, 'moving_time')
    ids = [r[0] for r in db.execute(f"SELECT id FROM Activity WHERE {_streams.has_sql()}") if r[0] not in kept]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT id, name, distance, movingTime, {_streams.sql()}, rawData FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            if stravas(r):
                continue
            try:
                on_track = track_moving_time(json.loads(r['streams']))
            except (TypeError, ValueError):
                continue
            if on_track and (r['movingTime'] or 0) < on_track / 2:
                db.execute('UPDATE Activity SET movingTime=?, averageSpeed=? WHERE id=?',
                           [on_track, round(r['distance'] / on_track, 4) if r['distance'] else None, r['id']])
                _note(db, r, on_track)
                fixed.append((r['id'], r['name'], r['movingTime'], on_track))
        db.commit()
    db.execute('UPDATE Settings SET movingTimeFixDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning('Moving times put right from the track: %s', ', '.join(f'{f[0]} ({f[2]} s -> {f[3]} s)' for f in fixed))
    return {'ran': True, 'fixed': fixed}


def repair_paused(db):
    """Run once (Settings.movingTimePausedDone): every activity whose moving time is well over what its own track shows (stopped time counted)
    gets the track's, and the average speed that goes with it, in its history when it's far off (services/checks/moving_time.py). Not on the
    water (parser.pick_moving_time), nor one that is Strava's or kept as recorded. Commits. Returns {'ran', 'fixed': [(id, name, old secs, new
    secs)]}."""
    from services.checks import auto
    from services.sports import on_water
    s = db.execute('SELECT movingTimePausedDone FROM Settings WHERE id=1').fetchone()
    if not s or s['movingTimePausedDone']:
        return {'ran': False}
    fixed = []
    kept = auto.kept_ids(db, 'moving_time')
    ids = [r[0] for r in db.execute(f"SELECT id FROM Activity WHERE {_streams.has_sql()} AND movingTime > 0") if r[0] not in kept]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT id, name, sportType, distance, movingTime, {_streams.sql()}, rawData FROM Activity WHERE id IN ({','.join('?' * len(chunk))})",
                            chunk).fetchall():
            if on_water(r['sportType']) or stravas(r):
                continue
            try:
                on_track = track_moving_time(json.loads(r['streams']))
            except (TypeError, ValueError):
                continue
            if on_track and r['movingTime'] > on_track * PAUSED_SLACK[0] + PAUSED_SLACK[1]:
                db.execute('UPDATE Activity SET movingTime=?, averageSpeed=? WHERE id=?',
                           [on_track, round(r['distance'] / on_track, 4) if r['distance'] else None, r['id']])
                _note(db, r, on_track)
                fixed.append((r['id'], r['name'], r['movingTime'], on_track))
        db.commit()
    db.execute('UPDATE Settings SET movingTimePausedDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.info('Moving times without the stops, from the track: %d activities', len(fixed))
    return {'ran': True, 'fixed': fixed}


def repair_over_elapsed(db):
    """Run once (Settings.movingTimeOverDone): every activity whose moving time is more than its elapsed time gets the elapsed time, as an import
    now gives it (parser.within_elapsed). The average speed stays. The difference is seconds, or a few minutes at most, so it isn't in the
    history (services/checks/moving_time.logged). Not one that is Strava's or kept as recorded, an uplift day, or a friend's: their own Headwind
    makes this repair and sends them again. Commits. Returns {'ran', 'fixed': [(id, name, old secs, new secs)]}."""
    from services.checks import auto
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT movingTimeOverDone FROM Settings WHERE id=1').fetchone()
    if not s or s['movingTimeOverDone']:
        return {'ran': False}
    fixed = []
    kept = auto.kept_ids(db, 'moving_time')
    ids = [r[0] for r in db.execute(f"""SELECT id FROM Activity WHERE elapsedTime > 0 AND movingTime > elapsedTime AND COALESCE(uplift, 0) != 1
                                          AND COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL})""") if r[0] not in kept]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT id, name, movingTime, elapsedTime, {_streams.sql()}, rawData FROM Activity WHERE id IN ({','.join('?' * len(chunk))})",
                            chunk).fetchall():
            if stravas(r):
                continue
            try:
                secs = within_elapsed(r['movingTime'], r['elapsedTime'], track_moving_time(json.loads(r['streams'] or '{}')))
            except (TypeError, ValueError):
                continue
            if secs != r['movingTime']:
                db.execute('UPDATE Activity SET movingTime=? WHERE id=?', [secs, r['id']])
                _note(db, r, secs)
                fixed.append((r['id'], r['name'], r['movingTime'], secs))
        db.commit()
    db.execute('UPDATE Settings SET movingTimeOverDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning('Moving times longer than the elapsed time put right: %d activities', len(fixed))
    return {'ran': True, 'fixed': fixed}


def repair_lead_in(db):
    """Run once (Settings.leadInDone): every activity whose moving time is the one from its track, where the track starts late
    (parser.lead_in_time), gets the time before the track too, as an import now gives it, with what follows from it (put). Its distance was the
    whole activity's all along, so its average speed was too high. In its history when it's far off (services/checks/moving_time.logged). An
    uplift day is judged and put right as recorded. Not one that is Strava's or kept as recorded, nor a friend's: their own Headwind makes this
    repair and sends them again. Commits. Returns {'ran', 'fixed': [(id, name, old secs, new secs)]}, as recorded."""
    from services import checks, sanity, uplift
    from services.checks import auto
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT leadInDone FROM Settings WHERE id=1').fetchone()
    if not s or s['leadInDone']:
        return {'ran': False}
    fixed = []
    kept = auto.kept_ids(db, 'moving_time')
    # Only from a device's own file, read here: never one from the apps (their clock starts with the track) or typed in, nor Strava's figures
    # Most tracks start at once, which the first of their stored bytes tells (streams.first_time): only the others are read
    ids = [r[0] for r in db.execute(rf"""SELECT a.id, s.data FROM Activity a JOIN ActivityStream s ON s.activityId = a.id
                                          WHERE (a.id LIKE 'imp\_%' ESCAPE '\' OR a.id LIKE 'garmin\_%' ESCAPE '\' OR a.id NOT GLOB '*[^0-9]*')
                                          AND a.distance > 0 AND (a.movingTime < a.elapsedTime OR a.uplift = 1)
                                          AND instr(COALESCE(a.rawData, ''), '"stravaMoving"') = 0
                                          AND COALESCE(a.riderId, 0) NOT IN ({FRIEND_RIDERS_SQL})""")
           if r[0] not in kept and ((first := _streams.first_time(r[1])) is None or first >= LEAD_MIN_S)]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            rec = uplift.recorded(r)
            try:
                streams = json.loads(r['streams'] or '{}')
                lead = lead_in_time(streams)
                on_track = int(track_moving_time(streams)) if lead else 0
            except (TypeError, ValueError, AttributeError, IndexError):
                continue
            if not on_track or abs((rec['movingTime'] or 0) - on_track) > 1:      # the device's own time, which counts it already
                continue
            secs = within_elapsed(on_track + lead, r['elapsedTime'], on_track)
            if secs <= on_track:
                continue
            columns = put(db, r['id'], secs)
            _note(db, {'id': r['id'], 'movingTime': rec['movingTime']}, secs)
            checks.changed(db, r['id'], {'figures'}, columns=columns)
            sanity.flag(db, r['id'])
            fixed.append((r['id'], r['name'], rec['movingTime'], secs))
        db.commit()
    db.execute('UPDATE Settings SET leadInDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning('Moving times that left out the time before the track: %d activities', len(fixed))
    return {'ran': True, 'fixed': fixed}


def repair_stravas(db):
    """Run once (Settings.stravaMovingDone): every activity whose moving time is Strava's (stravas()) and counted every stop
    (parser.strava_counted_stops) gets the track's, as an import now gives it, with what follows from it (put), and loses rawData.stravaMoving. Each
    is in its history, with Undo. An uplift day is judged and put right as recorded. Not one kept as recorded, nor a friend's: their own
    Headwind makes this repair and sends them again. Changes from an earlier import still waiting on To review are put right too, or
    accepting one would bring Strava's time back. Commits. Returns {'ran', 'fixed': [(id, name, old secs, new secs)]}, as recorded."""
    from services import checks, uplift
    from services.checks import auto
    from services.checks.moving_time import WHAT_STRAVA
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT stravaMovingDone FROM Settings WHERE id=1').fetchone()
    if not s or s['stravaMovingDone']:
        return {'ran': False}
    fixed = []
    kept = auto.kept_ids(db, 'moving_time')
    ids = [r[0] for r in db.execute(f"""SELECT id FROM Activity WHERE instr(rawData, '"stravaMoving"') > 0
                                          AND (movingTime >= ? * elapsedTime OR uplift = 1)
                                          AND COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL}) AND {_streams.has_sql()}""", [STRAVA_WHOLE])
           if r[0] not in kept]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            rec = uplift.recorded(r)
            if not stravas({'rawData': r['rawData'], 'movingTime': rec['movingTime']}):
                continue
            try:
                streams = json.loads(r['streams'] or '{}')
            except ValueError:
                continue
            on_track = strava_counted_stops(rec['movingTime'], streams, r['elapsedTime'], r['sportType'], rec['distance'])
            if not on_track:
                continue
            raw = json.loads(r['rawData'])
            del raw['stravaMoving']
            db.execute('UPDATE Activity SET rawData=? WHERE id=?', [json.dumps(raw), r['id']])
            columns = put(db, r['id'], on_track)
            auto.note(db, r['id'], 'moving_time', {'movingTime': rec['movingTime']}, {'movingTime': on_track}, what=WHAT_STRAVA)
            checks.changed(db, r['id'], {'figures'}, columns=columns)
            fixed.append((r['id'], r['name'], rec['movingTime'], on_track))
        db.commit()
    _repair_waiting(db, kept)
    db.execute('UPDATE Settings SET stravaMovingDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning("Strava's moving times that counted every stop, now the track's: %s", ', '.join(f'{f[0]} ({f[2]} s -> {f[3]} s)' for f in fixed))
    return {'ran': True, 'fixed': fixed}


def _repair_waiting(db, kept):
    """The changes an earlier import left waiting on To review (ImportChange) that hold a moving time of Strava's that counted every stop:
    compared again with the track's, and gone when nothing else differs. Does not commit."""
    from services import reimport
    rows = db.execute("""SELECT activityId, source, act, streams FROM ImportChange WHERE instr(act, 'stravaMoving') > 0""").fetchall()
    for c in rows:
        saved = db.execute('SELECT * FROM Activity WHERE id=?', [c['activityId']]).fetchone()
        try:
            act = _streams.together(c['act'], c['streams'])
        except ValueError:
            continue
        if not saved or saved['id'] in kept or not stravas({'rawData': act.get('rawData'), 'movingTime': act.get('movingTime')}):
            continue
        if take_stravas(act, act['movingTime'], sport=saved['sportType']):
            act['averageSpeed'] = round((act.get('distance') or 0) / act['movingTime'], 4)
            db.execute('DELETE FROM ImportChange WHERE activityId=?', [saved['id']])
            reimport.propose(db, saved, act, c['source'])
