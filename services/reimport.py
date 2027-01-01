"""Importing a ride that is already saved (same id, e.g. a Strava export imported again). It used to be skipped outright, so a ride that first came in
broken (the 1000x distances, a GPX whose times couldn't be read) could never be repaired by importing again. Now the file is read anyway and
compared with the saved ride. Identical within rounding: skipped as before. Different: nothing is overwritten on the spot; the differences are kept
(ImportChange) and listed on To review, where the rider picks for each ride: keep the saved one, use the import, or fill in only what the
saved ride is missing. The rider's own edits (name, bike, notes, type, a dismissed flag) are never touched.

Reading every file again is most of an import's time (a FIT file is about half a second), so a file that can't give anything new is not read
(ImportSeen). Each one imported is remembered with a fingerprint of everything that decides what comes out of it: the file (the zip's CRC and
size), its row in a Strava export's activities.csv, the rider, and reader_version(), a hash of the code that reads files and compares them with
what's saved (READER_MODULES) and of the file libraries' versions. When all of that is the same and the activity is still saved, the import
skips it. A Headwind release that changes how files are read changes reader_version() by itself, so the next import reads every file again
and picks up what's new (0.7.9-beta's laps and pool lengths, say): nothing has to be remembered to bump."""
import hashlib
import importlib
import inspect
import json
from services import streams as stream_store       # not _streams: that is a function here

# Activity columns an import can supply (calories handled separately, through the burn adjustment)
COLUMNS = ('distance', 'movingTime', 'elapsedTime', 'totalElevationGain', 'averageSpeed', 'maxSpeed', 'averageHeartrate', 'maxHeartrate',
           'averageWatts', 'maxWatts', 'averageCadence', 'startLat', 'startLng', 'streams', 'startDate', 'startDateLocal', 'timezone',
           'rawData')
STREAM_NAMES = {'latlng': 'GPS', 'altitude': 'altitude', 'heartrate': 'heart rate', 'watts': 'power', 'cadence': 'cadence', 'velocity_smooth': 'speed',
                'distance': 'distance'}


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ImportChange (
        activityId    TEXT PRIMARY KEY,
        riderId   INTEGER,
        activityName  TEXT,
        source    TEXT,
        foundAt   TEXT DEFAULT (datetime('now')),
        diffs     TEXT NOT NULL,             -- [{label, old, new}] for the page
        act       TEXT NOT NULL,             -- the imported ride, normalised (startDate / startDateLocal split as _insert stores them), but its streams
        streams   BLOB                       -- its streams, compressed (services/streams.apart): database step 5 adds it
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS ImportProblem (
        activityId    TEXT PRIMARY KEY,
        riderId   INTEGER,
        activityName  TEXT,
        file      TEXT,                      -- the file the import couldn't read
        problem   TEXT NOT NULL,             -- what was saved instead, for the page
        foundAt   TEXT DEFAULT (datetime('now'))
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS ImportSeen (
        sourceKey   TEXT PRIMARY KEY,        -- 'strava:<activity id>' for an export's row, 'file:<crc>:<size>' for a file in a zip
        activityId  TEXT NOT NULL,           -- what it was saved as, or compared with
        fingerprint TEXT NOT NULL,           -- fingerprint(): the file, its activities.csv row, the rider, reader_version()
        seenAt      TEXT
    )''')


# The code that decides what an import makes of a file: reading it (parser, with best_efforts' sensor check and sports' water test), the export's
# own figures and crops (routes.import_rides), and the comparison with what's saved (reimport, with duplicates' time parsing), and the time
# zone an activity's local time is taken in (tz).
# tests/test_import_seen.py checks every module the parser imports is here.
READER_MODULES = ('services.parser', 'services.best_efforts', 'services.sports', 'services.reimport', 'services.duplicates', 'services.tz',
                  'services.sanity', 'services.zwift', 'services.streams', 'services.sensor_distance', 'services.moving_time',
                  'services.gain_loss', 'routes.import_rides')     # sanity: its limits decide when a Strava export's climb replaces the
                                                                                   # file's; zwift: a ride or run in a made-up world is Zwift's
READER_LIBRARIES = ('fitdecode', 'gpxpy', 'tzfpy')       # a FIT library that replaces fitdecode goes here too; tzfpy: the local time where it happened
_reader_version = None


def reader_version():
    """A hash of READER_MODULES' source and READER_LIBRARIES' versions: it changes whenever a release changes how files are read."""
    global _reader_version
    if _reader_version is None:
        h = hashlib.sha1()
        for name in READER_MODULES:
            src = inspect.getsource(importlib.import_module(name))
            h.update(name.encode() + b'\0' + src.encode() + b'\0')
        from importlib import metadata
        for lib in READER_LIBRARIES:
            try:
                h.update(f'{lib}={metadata.version(lib)}\0'.encode())
            except metadata.PackageNotFoundError:
                h.update(f'{lib}=none\0'.encode())
        _reader_version = h.hexdigest()[:16]
    return _reader_version


def fingerprint(*parts):
    """What an import of one activity depends on, with reader_version(): the same fingerprint means reading it again can't find anything new."""
    h = hashlib.sha1(reader_version().encode())
    for p in parts:
        h.update(b'\0' + (p if isinstance(p, str) else json.dumps(p, sort_keys=True, default=str)).encode())
    return h.hexdigest()


def zip_fingerprint(zf, name):
    """The zip's own record of a file (CRC-32 and size), read from its directory: free, without opening the file. '' when it's not there."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        return ''
    return f'{info.CRC:08x}:{info.file_size}'


def unchanged(db, source_key, fp):
    """True when this file was imported with this fingerprint and its activity is still saved, or still set aside as a duplicate of one that is
    (a deleted one isn't: a file you import yourself may bring it back): nothing to read."""
    return bool(db.execute("""SELECT 1 FROM ImportSeen s WHERE s.sourceKey=? AND s.fingerprint=?
                                AND (EXISTS (SELECT 1 FROM Activity a WHERE a.id = s.activityId)
                                     OR EXISTS (SELECT 1 FROM ActivityDuplicate d WHERE d.id = s.activityId AND d.status = 'parked'))""",
                           [source_key, fp]).fetchone())


def remember(db, source_key, act_id, fp):
    """Note that this file was read in full and compared with (or saved as) act_id. Does not commit."""
    db.execute("INSERT OR REPLACE INTO ImportSeen (sourceKey, activityId, fingerprint, seenAt) VALUES (?,?,?,datetime('now'))", [source_key, act_id, fp])


def _empty(v):
    return v is None or v == 0 or (isinstance(v, str) and v.strip() in ('', '{}', 'null', '[]'))


def _streams(v):
    try:
        d = json.loads(v) if isinstance(v, str) else (v or {})
    except ValueError:
        return set()
    return {k for k, s in d.items() if isinstance(s, dict) and s.get('data')}


def _dur(secs):
    secs = int(secs or 0)
    h, r = divmod(secs, 3600)
    return f'{h}:{r // 60:02d}:{r % 60:02d}' if h else f'{r // 60}:{r % 60:02d}'


def _span(v):
    """Seconds from the first point of a track to the last, or None."""
    try:
        t = ((json.loads(v) if isinstance(v, str) else (v or {})).get('time') or {}).get('data') or []
    except (ValueError, AttributeError):
        return None
    return t[-1] - t[0] if len(t) > 1 else None


def _seconds_apart(a, b):
    from services.duplicates import instant
    ia, ib = instant(a), instant(b)
    return abs((ia - ib).total_seconds()) if ia and ib else None


def differences(saved, act):
    """[{label, old, new}] where the import has something different to offer (a value the file doesn't have is not a difference)."""
    from services import units, uplift
    out = []
    if 'uplift' in saved.keys() and saved['uplift'] == 1:      # an uplift day: the file is compared with the figures as recorded, not without the lifts
        saved = {**dict(saved), **uplift.recorded(saved)}

    def num(col, label, tol_abs, tol_rel, fmt):
        new, old = act.get(col), saved[col]
        if _empty(new):
            return
        if _empty(old) or abs(float(new) - float(old)) > max(tol_abs, tol_rel * max(abs(float(old)), abs(float(new)))):
            out.append({'label': label, 'old': fmt(old) if not _empty(old) else '—', 'new': fmt(new)})
    num('distance', 'Distance', 50, 0.01, lambda v: units.fmt_dist(v, places=2))
    num('movingTime', 'Moving time', 60, 0.02, _dur)
    num('elapsedTime', 'Elapsed time', 60, 0.02, _dur)
    num('totalElevationGain', 'Climb', 10, 0.10, units.fmt_elev)
    from services.sanity import early_start, future_start
    if act.get('startDateLocal') and saved['startDateLocal'] and not future_start(act) and not early_start(act):    # a file whose clock was wrong: the rider's date stands
        apart = _seconds_apart(saved['startDateLocal'], act['startDateLocal'])
        if apart is not None and apart > 120:
            out.append({'label': 'Start', 'old': str(saved['startDateLocal'])[:16].replace('T', ' '), 'new': str(act['startDateLocal'])[:16].replace('T', ' ')})
    old_span, new_span = _span(saved['streams']), _span(act.get('streams'))
    if old_span and new_span and abs(old_span - new_span) > 60:          # cropped on Strava (or the file holds more than was saved)
        out.append({'label': 'Track', 'old': _dur(old_span) + ' recorded', 'new': _dur(new_span) + ' recorded'})
    old_s, new_s = _streams(saved['streams']), _streams(act.get('streams'))
    if new_s - old_s:
        name = lambda s: ', '.join(STREAM_NAMES.get(k, k) for k in sorted(s) if k in STREAM_NAMES) or 'none'
        out.append({'label': 'Recorded data', 'old': name(old_s), 'new': name(new_s)})
    return out


def _out_of_step(streams):
    """Streams whose GPS and time have different lengths (stored before 0.7.7: services/parser.aligned_streams), or None if unreadable."""
    try:
        d = json.loads(streams) if isinstance(streams, str) else (streams or {})
    except ValueError:
        return None
    ll, tm = (d.get('latlng') or {}).get('data') or [], (d.get('time') or {}).get('data') or []
    return bool(ll and tm and len(ll) != len(tm))


CHANNELS = ('altitude', 'heartrate', 'cadence', 'watts', 'velocity_smooth', 'distance', 'altimeter', 'pressure', 'phoneNear', 'strideLength',
            'groundContact', 'verticalOscillation')
SHORT_BY = 5                # values: a channel this far short of the times is hardly out, and reading the file again isn't worth it


def short_channels(streams):
    """The channels with fewer values than times (or more), by over SHORT_BY: a parser before 0.7.7 left out each second with no reading, so every
    value after it is against the wrong time and place. [] when the GPS is out too (_out_of_step), as the whole track is then read again."""
    n = {k: len((v or {}).get('data') or []) for k, v in streams.items() if isinstance(v, dict)}
    if not n.get('time') or n.get('latlng', n['time']) not in (0, n['time']):
        return []
    return [k for k in CHANNELS if n.get(k) and abs(n[k] - n['time']) > SHORT_BY]


def fill_channels(db, saved, act):
    """The channels of a saved activity that are out of step (short_channels), from its file read again: each takes the file's value at each
    saved time. The rest stays, such as a track cropped here, or an altitude from the map. Does not commit. Returns the channels put right."""
    from bisect import bisect_right
    from services.duplicates import start_instant
    try:
        streams, new = (json.loads(s or '{}') if isinstance(s, str) else (s or {}) for s in (saved['streams'], act.get('streams')))
    except ValueError:
        return []
    short, t = short_channels(streams), (new.get('time') or {}).get('data') or []
    if not short or not t or short_channels(new) or _out_of_step(new):
        return []
    a, b = start_instant(act), start_instant(saved)
    off = round((b - a).total_seconds()) if a and b else 0      # cropped here: its times count from the new start
    off = off if 0 < off < t[-1] else 0
    at = [max(0, bisect_right(t, s + off) - 1) for s in streams['time']['data']]
    done = [k for k in short if len((new.get(k) or {}).get('data') or []) == len(t)]
    for k in done:
        streams[k] = {'data': [new[k]['data'][i] for i in at]}
    if done:
        stream_store.save(db, saved['id'], json.dumps(streams))
        db.execute("UPDATE Activity SET updatedAt=datetime('now') WHERE id=?", [saved['id']])
    return done


def propose(db, saved, act, source):
    """Compare an import with the ride already saved under its id. Returns True if it differs (and is now waiting on To review). Does not commit.
    Saved streams whose GPS and time are out of step are replaced by the file's straight away, when the file's are in step: that's a repair, not a
    choice, and the rider's own edits are never in the streams. The ride is matched against the segments again, and checked for duplicates
    again (one with only a sensor's readings out of step takes those, fill_channels): a copy kept beside it because its track couldn't be compared is set aside now (a ski app's copy of a watch's day). If the ride itself
    is the one set aside, nothing is offered. `saved` is its Activity row, with its streams (services/streams.sql()) or without, when they're read here."""
    if 'streams' not in saved.keys():
        saved = {**dict(saved), 'streams': stream_store.load_json(db, saved['id'])}
    if _out_of_step(saved['streams']) and _out_of_step(act.get('streams')) is False:
        stream_store.save(db, saved['id'], act['streams'])
        from services import duplicates
        from services.segments import rescan_activity
        rescan_activity(db, saved['id'])
        duplicates.resolve(db, saved['id'])
        saved = db.execute(f'SELECT *, {stream_store.sql()} FROM Activity WHERE id=?', [saved['id']]).fetchone()
        if not saved:
            return False
    elif fill_channels(db, saved, act):
        from services import checks
        checks.changed(db, saved['id'], {'track', 'heights'}, derived=True)
        saved = db.execute(f'SELECT *, {stream_store.sql()} FROM Activity WHERE id=?', [saved['id']]).fetchone()
    if act.get('laps') and _empty(saved['laps'] if 'laps' in saved.keys() else None):     # laps and pool lengths, read from files since 0.7.9:
        db.execute('UPDATE Activity SET laps=? WHERE id=?', [act['laps'], saved['id']])     # nothing the rider edits, so filled in, not offered
    from services import crop
    act = crop.as_here(db, saved, act)                      # cropped here since: compared over the same part
    diffs = differences(saved, act)
    if not diffs:
        return False
    keep = {k: act.get(k) for k in COLUMNS + ('calories', 'name', 'cropped', 'autoFixes') if act.get(k) is not None}
    db.execute('INSERT OR REPLACE INTO ImportChange (activityId, riderId, activityName, source, diffs, act, streams) VALUES (?,?,?,?,?,?,?)',
               [saved['id'], saved['riderId'], saved['name'], source, json.dumps(diffs), *stream_store.apart(keep)])
    return True


def pending(db):
    """The activities waiting on To review, newest found first, with the saved one's date and sport and `fills`: what Fill in gaps would
    add (fill_adds). Only those still saved: one deleted, or set aside behind another recording, since its difference was found isn't listed
    (its link would go nowhere), and comes back if it does. Neither's streams are read, only whether there are any."""
    cols = ', '.join(f'a.{c}' for c in COLUMNS if c not in ('streams', 'rawData'))
    rows = db.execute(f'''SELECT c.activityId, c.riderId, c.activityName, c.source, c.foundAt, c.diffs, c.act, c.streams IS NOT NULL AS importStreams,
                                 a.sportType, a.calories, {cols}, CASE WHEN {stream_store.has_sql('a')} THEN 1 END AS streams
                          FROM ImportChange c JOIN Activity a ON a.id = c.activityId ORDER BY c.foundAt DESC, c.activityId''').fetchall()
    out = []
    for r in rows:
        diffs, act = json.loads(r['diffs']), json.loads(r['act'])
        if r['importStreams']:
            act['streams'] = True                   # all fill_adds asks of them
        out.append(dict(r, diffs=diffs, fills=fill_adds(r, act, diffs)))
    return out


# What Fill in gaps adds, as the page names it (rawData isn't shown anywhere, averageSpeed comes with distance and time)
FILL_LABELS = {'distance': 'distance', 'movingTime': 'moving time', 'elapsedTime': 'elapsed time', 'totalElevationGain': 'climb',
               'maxSpeed': 'top speed', 'averageHeartrate': 'heart rate', 'maxHeartrate': 'heart rate', 'averageWatts': 'power',
               'maxWatts': 'power', 'averageCadence': 'cadence', 'startLat': 'start point', 'startLng': 'start point',
               'streams': 'the recorded track', 'calories': 'calories'}


def fill_adds(saved, act, diffs):
    """What resolve(..., 'fill') would add to the saved activity, as labels for the page: [] when it would change nothing, and the page doesn't
    offer it. `saved` needs FILL_LABELS' columns, with streams only empty or not (reading them is slow): the streams a saved track lacks are in
    the Recorded data difference."""
    out = []
    for col, label in FILL_LABELS.items():
        if not _empty(act.get(col)) and _empty(saved[col]) and label not in out:
            out.append(label)
    for d in diffs:
        if d['label'] == 'Recorded data' and 'the recorded track' not in out:
            out += [s for s in d['new'].split(', ') if s not in d['old'].split(', ') and s not in out]
    return out


def note_problem(db, ride_id, rider_id, ride_name, file, problem):
    """Remember that an import couldn't read an activity's file, for To review (problems). Does not commit."""
    db.execute('INSERT OR REPLACE INTO ImportProblem (activityId, riderId, activityName, file, problem) VALUES (?,?,?,?,?)',
               [ride_id, rider_id, ride_name, file, problem])


def problem_solved(db, ride_id):
    """The file was read this time. Does not commit."""
    db.execute('DELETE FROM ImportProblem WHERE activityId=?', [ride_id])


def problems(db):
    """Files the imports couldn't read, newest first, for activities that are still here."""
    return [dict(r) for r in db.execute('''SELECT p.* FROM ImportProblem p JOIN Activity a ON a.id = p.activityId
                                           ORDER BY p.foundAt DESC, p.activityId''').fetchall()]


def resolve(db, ride_id, choice):
    """choice: 'keep' (the saved ride stays as it is), 'replace' (the import's values wherever it has one), 'fill' (only where the saved ride has
    nothing). Re-checks the ride and rebuilds its best efforts and segment efforts when anything changed. Returns True if the ride changed.
    Raises ValueError for an unknown choice. Does not commit."""
    if choice not in ('keep', 'replace', 'fill'):
        raise ValueError('select keep, replace or fill')
    row = db.execute('SELECT * FROM ImportChange WHERE activityId=?', [ride_id]).fetchone()
    if not row:
        return False
    db.execute('DELETE FROM ImportChange WHERE activityId=?', [ride_id])
    saved = db.execute(f'SELECT *, {stream_store.sql()} FROM Activity WHERE id=?', [ride_id]).fetchone()
    if choice == 'keep' or not saved:
        return False
    from services import crop
    act = crop.as_here(db, saved, stream_store.together(row['act'], row['streams']))     # cropped here while this waited
    sets = {}
    for col in COLUMNS:
        new = act.get(col)
        flat = col == 'totalElevationGain' and new == 0 and act.get('cropped')     # a crop on Strava that kept no climb: 0 is the figure
        if (_empty(new) and not flat) or (choice == 'fill' and not _empty(saved[col])):
            continue
        sets[col] = new
    if 'startDateLocal' not in sets:                    # the zone goes with the local time it was read in, never on its own
        sets.pop('timezone', None)
    if choice == 'fill' and not _empty(saved['streams']) and not _empty(act.get('streams')):     # add the streams the saved ride lacks, keep its own
        try:
            have = json.loads(saved['streams'])
            extra = {k: v for k, v in json.loads(act['streams']).items() if k not in have}
            if extra:
                sets['streams'] = json.dumps({**have, **extra})
        except ValueError:
            pass
    if not _empty(act.get('distance')) and not _empty(act.get('movingTime')) and ('distance' in sets or 'movingTime' in sets) and _empty(act.get('averageSpeed')):
        sets['averageSpeed'] = float(sets.get('distance', saved['distance'])) / float(sets.get('movingTime', saved['movingTime']))
    if not _empty(act.get('calories')) and (choice == 'replace' or _empty(saved['calories'])):
        from services.calorie_adjust import pair
        sets['caloriesRaw'], sets['calories'] = pair(act['calories'])
    if not sets:
        return False
    if choice == 'replace' and saved['elevationSource'] != 'recorded' and sets.keys() & {'streams', 'totalElevationGain'}:
        from services import elevation
        if 'streams' in sets:
            sets['streams'] = elevation.reset_import_correction(db, ride_id, sets['streams'])
        else:
            elevation.reset_import_correction(db, ride_id)
        if 'totalElevationGain' not in sets:
            if sets.get('streams'):
                imported_streams = json.loads(sets['streams'])
                imported_altitude = (imported_streams.get('altitude') or {}).get('data') or []
                if imported_altitude:
                    from gpxpy.geo import calculate_uphill_downhill
                    sets['totalElevationGain'] = round(calculate_uphill_downhill(imported_altitude)[0], 1)
            if 'totalElevationGain' not in sets and saved['elevationGainRecorded'] is not None:
                sets['totalElevationGain'] = saved['elevationGainRecorded']
        sets['elevationSource'], sets['elevationGainRecorded'] = 'recorded', None
    row_sets = {k: v for k, v in sets.items() if k != 'streams'}                  # the streams go in ActivityStream
    db.execute(f"UPDATE Activity SET {''.join(f'{k}=?, ' for k in row_sets)}updatedAt=datetime('now') WHERE id=?", [*row_sets.values(), ride_id])
    if 'streams' in sets:
        stream_store.save(db, ride_id, sets['streams'])
    from services import duplicates, sanity, uplift
    from services.checks import auto
    auto.saved(db, ride_id, act, written=row_sets.keys())            # what reading the file put right without asking, where it was taken
    uplift.refresh(db, ride_id, row_sets.keys())                     # an uplift day's new figures are its recorded ones
    sanity.flag(db, ride_id)                                         # a dismissed flag stays dismissed
    duplicates.rebuild_derived(db, ride_id)                          # best efforts, segment efforts, PRs
    if sets.keys() & {'distance', 'movingTime', 'elapsedTime', 'startDate', 'startDateLocal', 'streams'}:
        duplicates.recheck_parked(db, ride_id)                       # a copy set aside behind it may not be the same ride any more
    return True


# The activity a (its ActivityTrack row t) can still be put right from Garmin: it came from there, isn't deleted there, and its file wasn't read
# again in vain (services/tracks.still_out)
GARMIN_CAN_SQL = """((substr(a.id, 1, 7) = 'garmin_' OR substr(a.originId, 1, 7) = 'garmin_') AND t.garminRead IS NULL
                    AND NOT EXISTS (SELECT 1 FROM GarminChange c WHERE c.activityId = a.id AND c.kind = 'deleted'))"""


def garmin_again_sql(owner_sql):
    """A SELECT of how many of the owner's activities a full re-sync puts right: those out_of_step gives as 'garmin' and 'sensors'."""
    from services.segments import MISALIGNED_MAX
    from services.tracks import OUT_SQL
    return f"""SELECT COUNT(*) FROM ActivityTrack t CROSS JOIN Activity a ON a.id = t.activityId
               WHERE {OUT_SQL} AND (abs(t.outOfStep) > {MISALIGNED_MAX} OR t.sensorsOut > {SHORT_BY}) AND a.riderId = {owner_sql} AND {GARMIN_CAN_SQL}"""


def out_of_step(db):
    """The activities to read again from their files, as a parser before 0.7.7 saved them (propose puts them right).
    Those whose GPS and time streams are too far out of step for segments to time them (services/segments.MISALIGNED_MAX, counted in
    services/tracks.out_of_step): it kept a time for every second the device had no GPS fix. 'garmin': read again by the daily Garmin check
    (services/garmin_changes._put_in_step); 'friend': put right on the friend's Headwind, and back with the next sync; 'files': the rest, whose
    files need importing again.
    'sensors': those with only a sensor's values out of step (services/tracks.sensors_out), which Garmin can put right too. Only Garmin's: for a
    Strava export the Import page asks (services/strava_export.advice).
    Each a list of rows (id, name, startDateLocal, sportType), newest first."""
    from services.friend_rides import FRIEND_RIDERS_SQL
    from services.segments import MISALIGNED_MAX
    from services.tracks import OUT_SQL
    out = {'garmin': [], 'friend': [], 'files': [], 'sensors': []}
    for r in db.execute(f'''SELECT a.id, a.name, a.startDateLocal, a.sportType, a.riderId IN ({FRIEND_RIDERS_SQL}) AS friend,
                                   abs(t.outOfStep) > ? AS gps, {GARMIN_CAN_SQL} AS garmin
                            FROM ActivityTrack t CROSS JOIN Activity a ON a.id = t.activityId
                            WHERE {OUT_SQL} AND (abs(t.outOfStep) > ? OR t.sensorsOut > ?) ORDER BY a.startDateLocal DESC''',
                        [MISALIGNED_MAX, MISALIGNED_MAX, SHORT_BY]):
        if r['gps']:
            out['friend' if r['friend'] else 'garmin' if r['garmin'] else 'files'].append(r)
        elif r['garmin'] and not r['friend']:
            out['sensors'].append(r)
    return out
