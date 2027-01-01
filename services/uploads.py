"""Every activity the phone, the Watch or Apple Health sends, through one door (POST /api/v1/activities).

An upload carries a client_id: the iPhone's or the Watch's recording UUID, Apple Health's `ah_<uuid>`, or another app's. It's kept on the
activity (Activity.clientId, and in the row of a copy set aside or deleted), so the same upload sent again is found by it, whatever its sport,
and the phone can ask which of its ids the server has before reading a workout's route (known). An activity uploaded before 0.7.47 has no
clientId: it is found by the id it was given from its client_id (workouts.track_id, manual_activity.session_id), and gets its clientId then.

What it goes through depends on what it is: a ride with a track, the single-file import (best efforts, segments, PRs, the bike, Home Assistant);
another sport with a track, services/workouts (best times, foot segments, weather, calories); a session with no track, services/manual_activity.
Each ends in the same check for the same session from another source (services/duplicates.resolve). An upload with a track whose client_id was
stored without one is a route that reached Apple Health late: the track goes on the activity already here (services/late_track.py). A workout
that an app saved again in Apple Health has a new client_id, which becomes another name of the first one's (services/rewritten.py)."""
import logging
import os
import re
import sqlite3
import tempfile

from services.sports import canonical, is_ride

log = logging.getLogger(__name__)
MAX_KNOWN = 500                 # client ids asked about in one request
NOTHING_RECORDED = 'The recording has no distance and no time: nothing was recorded'
_TAG = re.compile(rb'<(/?)(?:[\w.-]{1,40}:)?(trkpt|time)\b([^<>]*)>')      # one tag at a time: each byte is read once, whatever the file holds


class Refused(Exception):
    """An upload that can't be stored, with the HTTP status the API answers with."""
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def clean_id(client_id):
    if client_id is None:
        return None
    return str(client_id).strip()[:80] or None


def _old_ids(rider_id, client_id):
    """The ids an upload with this client_id was given before clientId was kept: as a track, or as a session with no track (ride or not)."""
    from services import manual_activity, workouts
    return [workouts.track_id(rider_id, client_id), manual_activity.session_id(rider_id, client_id, True),
            manual_activity.session_id(rider_id, client_id, False)]


def find(db, rider_id, client_id):
    """Where an upload with this client_id went: {'id': its own id, 'where': 'live', 'parked' (set aside behind another recording), 'discarded' (set
    aside, then thrown away) or 'deleted', 'stands': the live activity that stands for it (its own, or the one it was set aside behind), or None
    when that's deleted}, or None when it was never sent."""
    from services import duplicates, rewritten
    duplicates.ensure_schema(db)
    client_id = rewritten.first_id(db, rider_id, client_id)
    row = db.execute('SELECT id FROM Activity WHERE riderId=? AND clientId=?', [rider_id, client_id]).fetchone()
    if row:
        return {'id': row['id'], 'where': 'live', 'stands': row['id']}
    old = _old_ids(rider_id, client_id)
    marks = ','.join('?' * len(old))
    row = db.execute(f'SELECT id FROM Activity WHERE riderId=? AND id IN ({marks})', [rider_id, *old]).fetchone()
    if row:
        return {'id': row['id'], 'where': 'live', 'stands': row['id']}
    d = db.execute(f"""SELECT id, primaryId, status FROM ActivityDuplicate WHERE riderId=? AND status IN ('parked', 'discarded', 'deleted')
                       AND (id IN ({marks}) OR json_extract(rowJson, '$.clientId')=?)
                       ORDER BY CASE status WHEN 'parked' THEN 0 WHEN 'discarded' THEN 1 ELSE 2 END LIMIT 1""",
                   [rider_id, *old, client_id]).fetchone()
    if not d:
        return None
    live = d['status'] != 'deleted' and db.execute('SELECT 1 FROM Activity WHERE id=?', [d['primaryId']]).fetchone()
    return {'id': d['id'], 'where': d['status'], 'stands': d['primaryId'] if live else None}


def _late(db, rider_id, client_id, had):
    """Whether an upload with a track is a late route for one stored without: it was a session with no track (by its id, which outlives its data
    in the bin), or what's kept of it has none."""
    from services import late_track, manual_activity
    if had['id'] in (manual_activity.session_id(rider_id, client_id, True), manual_activity.session_id(rider_id, client_id, False)):
        return True
    row = db.execute('SELECT rowJson, streams FROM ActivityDuplicate WHERE id=?', [had['id']]).fetchone()
    from services import streams
    return bool(row) and row['rowJson'] != '{}' and not late_track.has_track(streams.together(row['rowJson'], row['streams']).get('streams'))


def known(db, rider_id, client_ids):
    """Which of these client ids the server has: live, set aside behind another recording (discarded since or not), or deleted (an automatic
    sync mustn't bring a deleted one back). Those uploaded before clientId was kept are found by their old ids."""
    from services import duplicates, rewritten
    duplicates.ensure_schema(db)
    asked = list(dict.fromkeys(c for c in map(clean_id, client_ids) if c))[:MAX_KNOWN]
    if not asked:
        return []
    first = rewritten.first_ids(db, rider_id, asked)
    ids = list(dict.fromkeys(first.get(c, c) for c in asked))
    marks = ','.join('?' * len(ids))
    have = {r[0] for r in db.execute(f'SELECT clientId FROM Activity WHERE riderId=? AND clientId IN ({marks})', [rider_id, *ids])}
    have |= {r[0] for r in db.execute(f"""SELECT json_extract(rowJson, '$.clientId') FROM ActivityDuplicate WHERE riderId=?
                                          AND status IN ('parked', 'deleted') AND json_extract(rowJson, '$.clientId') IN ({marks})""",
                                      [rider_id, *ids])}
    rest = [c for c in ids if c not in have]
    by_old = {o: c for c in rest for o in _old_ids(rider_id, c)}
    if by_old:
        marks = ','.join('?' * len(by_old))
        for r in db.execute(f"""SELECT id FROM Activity WHERE riderId=? AND id IN ({marks})
                                UNION SELECT id FROM ActivityDuplicate WHERE riderId=? AND status IN ('parked', 'discarded', 'deleted') AND id IN ({marks})""",
                            [rider_id, *by_old, rider_id, *by_old]):
            have.add(by_old[r[0]])
    return [c for c in asked if first.get(c, c) in have]


def remember(db, act_id, client_id):
    """Keep the client_id on an activity uploaded before it was kept: the live row, or the row of a copy set aside or deleted. Does not commit."""
    if not db.execute('UPDATE Activity SET clientId=? WHERE id=? AND clientId IS NULL', [client_id, act_id]).rowcount:
        db.execute("""UPDATE ActivityDuplicate SET rowJson=json_set(rowJson, '$.clientId', ?)
                      WHERE id=? AND rowJson<>'{}' AND json_extract(rowJson, '$.clientId') IS NULL""", [client_id, act_id])


def _kind(db, act_id):
    row = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    return 'ride' if row and is_ride(row['sportType']) else 'workout'


def _reply(db, act_id, created, via, duplicate=None, **extra):
    return {'status': 'created' if created else 'exists', 'created': created, 'kind': _kind(db, act_id), 'id': act_id, 'via': via,
            'duplicate': duplicate, **extra}


def receive(db, rider_id, client_id=None, source=None, gpx=None, filename=None, sport=None, name=None, bike_id=None,
            calories=None, steps=None, session=None):
    """Store one upload, or find it if it was sent before. `gpx` is the recording's file (bytes); without one, `session` is the timed session's
    fields (manual_activity.create's: start, duration_s, distance_m, elev_m, calories, avg_hr, notes). The sport decides whether a track is a ride,
    or the file's own sport when none is given; `bike_id` is one of the rider's, already checked. Returns
    {status 'created'|'exists', created, kind, id (the activity that stands for it), via 'ride'|'track'|'session' (None when it was sent
    before), duplicate, ...}: created is False when it was here already or was set aside behind another recording of the same session, and
    track_added is True when it was here without a track and this one was put on it. Raises Refused. Commits.
    The phone and the Watch can send the same recording at the same moment. The one stored second fails on the first's id, which is only
    there once the first is committed, so going through again finds it."""
    args = (rider_id, clean_id(client_id), source, gpx, filename, sport, name, bike_id, calories, steps, session)
    try:
        return _receive(db, *args)
    except sqlite3.IntegrityError:
        db.rollback()
        log.info('Upload stored by another request meanwhile: looking for it (client_id=%s, source=%s)', client_id, source)
        return _receive(db, *args)


def _receive(db, rider_id, client_id, source, gpx, filename, sport, name, bike_id, calories, steps, session):
    from services import rewritten
    sport = canonical(sport) if sport else None
    if client_id:
        client_id = rewritten.first_id(db, rider_id, client_id)
        had = find(db, rider_id, client_id)
        same = None if had else rewritten.match(db, rider_id, client_id, sport, session or {}, gpx, filename, _times(gpx)[0] if gpx is not None else None)
        if same:                                       # the same workout, saved again in Apple Health under a new id
            log.info('Upload %s from Apple Health is the same workout as %s', client_id, same)
            rewritten.remember(db, rider_id, client_id, same)
            had = find(db, rider_id, same)
            db.commit()
            return _reply(db, had['stands'] or had['id'], False, None)
        if had and had['stands']:                      # sent before: a retry after a lost reply, or a sync going over the same workouts again
            added = _add_track(db, rider_id, client_id, source, gpx, filename, calories) if gpx is not None else None
            if added:
                return _reply(db, added['id'], False, None, added['duplicate'], track_added=True)
            had = find(db, rider_id, client_id) or had
            remember(db, had['id'], client_id)
            db.commit()
            return _reply(db, had['stands'] or had['id'], False, None)
        if had and gpx is not None and _late(db, rider_id, client_id, had):
            return _reply(db, had['id'], False, None)   # deleted since it was sent without its route: a sync mustn't bring it back
    if gpx is None:
        return _session(db, rider_id, client_id, source, sport, name, bike_id, session or {})
    if _no_time(gpx):
        log.warning('Upload refused: its track is one moment (client_id=%s, source=%s)', client_id, source)
        raise Refused(NOTHING_RECORDED)
    ride = is_ride(sport) if sport else _file_is_ride(gpx, filename)
    if ride:
        return _ride(db, rider_id, client_id, source, gpx, filename, bike_id)
    return _track(db, rider_id, client_id, source, gpx, sport, name, calories, steps)


def _add_track(db, rider_id, client_id, source, gpx, filename, calories):
    """services/late_track.add for a recording sent again, or None when it has no track to add (_no_time) or the activity has one."""
    from services import late_track
    if _no_time(gpx):
        return None
    try:
        return late_track.add(db, rider_id, client_id, gpx, source, filename, calories)
    except ValueError as e:
        raise Refused(str(e))


def _no_time(data):
    """True when a GPX track's first and last timed points are at the same moment (one point, or one stale location sent over and over, as Apple
    Health has given a workout's route): stored, it would be an activity with no distance and no time. A scan of the <trkpt> times only, not a
    parse, as the ride and workout paths parse the file themselves. A FIT or gzipped file, a track with no times, or a time that can't be read
    is left to them: they refuse those with their own reason."""
    first, last = _times(data)
    if first is None:
        return False
    from gpxpy.gpxfield import parse_time
    try:
        a, b = (parse_time(s.upper()) for s in (first, last))
    except Exception:
        return False
    return a == b


def _times(data):
    """The times of a GPX track's first and last timed points, as the file has them, or (None, None)."""
    from services.parser import sniff
    if sniff(data) != 'gpx':
        return None, None
    first = last = None
    waiting = False                                     # in a track point, its time not seen yet
    for m in _TAG.finditer(data):
        end, tag, rest = m.groups()
        if tag == b'trkpt':
            waiting = not end and not rest.rstrip().endswith(b'/')
        elif waiting and not end:
            stop = data.find(b'<', m.end(), m.end() + 100)
            t = data[m.end():stop].strip() if stop > 0 else b''
            if t:
                first, last, waiting = first or t, t, False
    return (None, None) if first is None else (first.decode('ascii', 'replace'), last.decode('ascii', 'replace'))


def _file_is_ride(data, filename):
    from services.parser import parse_activity_file
    try:
        act = parse_activity_file((filename or 'upload.gpx').lower(), data)
    except Exception:
        return False                                   # the workout path says why it can't be read
    return bool(act) and is_ride(act.get('sportType'))


def _ride(db, rider_id, client_id, source, data, filename, bike_id):
    """A ride with a track, through the web's single-file import."""
    import json
    from routes.import_rides import _process_single_file
    from services.parser import ACTIVITY_EXTENSIONS
    name = filename if (filename or '').lower().endswith(ACTIVITY_EXTENSIONS) else 'upload.gpx'
    with tempfile.NamedTemporaryFile(delete=False, suffix='.gpx') as tmp:
        tmp.write(data)
    done = {}
    try:
        for ev in _process_single_file(tmp.name, name, rider_id, bike_id=bike_id, client_id=client_id):
            payload = json.loads(ev[len('data: '):]) if ev.startswith('data: ') else {}
            if payload.get('error'):
                raise Refused(payload['error'])
            if payload.get('complete'):
                done = payload
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
    if done.get('errors') or not (done.get('activity') or {}).get('id'):
        raise Refused('Headwind could not read that recording', 500)
    act_id = str(done['activity']['id'])
    if done.get('imported'):                           # recorded on a phone, not a file imported on the web (the list's source filter)
        db.execute(r"UPDATE Activity SET source=? WHERE id=? AND source IS NULL AND id LIKE 'imp\_%' ESCAPE '\'",
                   [source if source in ('android', 'ios') else 'phone', act_id])
    elif client_id:                                    # this ride was here already (sent before clientId was kept, or from a file)
        remember(db, act_id, client_id)
    dup = done.get('duplicate')
    stands = (dup or {}).get('kept') or _standing(db, act_id)
    db.commit()
    extra = {'sport_guess': done['sport_guess']} if done.get('sport_guess') else {}
    return _reply(db, stands, bool(done.get('imported')), 'ride', dup, activity=dict(done['activity'], id=stands), **extra)


def _standing(db, act_id):
    """The live activity standing for this id: itself, or the one it was set aside behind."""
    if db.execute('SELECT 1 FROM Activity WHERE id=?', [act_id]).fetchone():
        return act_id
    d = db.execute("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='parked'", [act_id]).fetchone()
    return d['primaryId'] if d else act_id


def _track(db, rider_id, client_id, source, data, sport, name, calories, steps):
    """Any other sport with a track (services/workouts.save_from_gpx)."""
    from services import workouts
    try:
        w, created = workouts.save_from_gpx(rider_id, data, sport=sport, name=(name or '')[:80] or None, client_id=client_id, steps=steps,
                                            source=source if source in ('android', 'ios') else 'phone', calories=calories)
    except ValueError as e:
        raise Refused(str(e))
    if not created and client_id:                      # sent before clientId was kept: its id is the one its client_id gives
        remember(db, workouts.track_id(rider_id, client_id), client_id)
        db.commit()
    return _reply(db, w['id'], created, 'track', workout=w)


def _session(db, rider_id, client_id, source, sport, name, bike_id, s):
    """A session with no track (services/manual_activity.create): typed in, or timed on the phone or the Watch."""
    from services import manual_activity
    try:
        res = manual_activity.create(db, rider_id, sport, s.get('start'), s.get('duration_s'), s.get('distance_m'), s.get('elev_m'),
                                     s.get('calories'), name, s.get('notes'), client_id, source=source or 'manual', avg_hr=s.get('avg_hr'))
    except ValueError as e:
        raise Refused(str(e), 400)
    if res['created'] and res['kind'] == 'ride' and bike_id:     # an indoor ride on the bike chosen on the phone
        from services import gear
        gear.set_ride_bike(db, res['id'], bike_id)
    elif not res['created'] and client_id:
        remember(db, res['id'], client_id)
    parked = (res.get('duplicate') or {}).get('parked')
    if parked:
        from services import rewritten
        rewritten.drop_bare(db, parked)
    db.commit()
    return _reply(db, _standing(db, res['id']), res['created'], 'session', res.get('duplicate'))
