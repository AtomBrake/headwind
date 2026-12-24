"""A track that arrives after its activity. An app has to save a workout to Apple Health before it can attach the route, so the iPhone may see one
with no route and send it as a timed session, and find the route there later. The phone then sends it again with the track, under the same
client_id (services/uploads.receive), and add() puts it on the activity already here:

- Its id and clientId stay, with everything the athlete gave it: name, notes, sport, bike or kit, commute, photos, a chosen weather condition,
  answers to checks, and any figure one of those answers set. Its start, distance, times, climb, speeds and heart rate become the track's, and
  what an upload with a track gets is worked out: weather, best efforts or best times, segments, the checks, the climb, who it was done with.
  Calories that were measured or typed in stay; an estimate is made again.
- One that has a track keeps it, so the same route sent twice changes nothing.
- One set aside behind another recording is given the track where it is, and the two are compared again by the usual rules
  (duplicates.pick_winner): it takes the other's place only if it's now the better one, and the other is then the one set aside. It never comes
  back as an activity of its own beside the one kept, nor when the athlete chose the other or cropped it.
- One deleted, or set aside and then discarded, is left alone (receive doesn't ask)."""
import json
import logging

from services import streams as _streams
from services.sports import is_ride

log = logging.getLogger(__name__)
PHONE_SOURCES = ('ios', 'android')


def has_track(streams):
    """Whether an activity's streams (JSON text, or None) have a GPS track."""
    try:
        return bool(((json.loads(streams) if streams else {}).get('latlng') or {}).get('data'))
    except (ValueError, TypeError, AttributeError):
        return False


def trackless(db, rider_id, client_ids):
    """Which of these client ids (cleaned, at most uploads.MAX_KNOWN) are activities a track can still be added to: live, or set aside behind a
    live one, with none."""
    from services import uploads
    out = []
    for c in client_ids:
        had = uploads.find(db, rider_id, c)
        if not had or not had['stands'] or had['where'] == 'discarded':
            continue
        if had['where'] == 'live':
            q = f"SELECT {_streams.has_sql('a', 'latlng')} FROM Activity a WHERE a.id=?"
        else:
            q = """SELECT COALESCE(instr(streams_json(streams), '"latlng"'), 0) > 0 FROM ActivityDuplicate WHERE id=?"""
        if not db.execute(q, [had['id']]).fetchone()[0]:
            out.append(c)
    return out


def _parse(data, filename, sport):
    """The recording, read as an upload of this sport is (routes/import_rides, services/workouts.save_from_gpx), with its start as the Activity
    row has it. Raises ValueError with a readable reason."""
    from services import originals
    from services.parser import ACTIVITY_EXTENSIONS, parse_activity_file, parse_gpx
    name = (filename or '').lower()
    try:
        if is_ride(sport):
            act = parse_activity_file(name if name.endswith(ACTIVITY_EXTENSIONS) and not name.endswith('.gz') else 'upload.gpx', data)
        else:
            act = parse_gpx(data, stopped_speed=0.2, smooth_gain=True)
    except Exception as e:
        raise ValueError(f'Headwind cannot read that recording ({type(e).__name__})')
    if not act or not act.get('startDateLocal'):
        raise ValueError('Headwind could not find a track with times in that file')
    if is_ride(sport):
        from routes.import_rides import _start_parts
        start = _start_parts(act)
    else:
        from services.workouts import _local
        originals.attach(act, 'gpx', data, 'recording.gpx')
        local, utc, zone = _local(act['startDateLocal'], act.get('startLat'), act.get('startLng'), sport)
        start = (utc, local, zone)
    act['_start'] = dict(zip(('startDate', 'startDateLocal', 'timezone'), start))
    return act


def _calories(row, act, given):
    """{column: value} for the calories. A figure measured or typed in (caloriesRaw NULL) stays; an estimate gives way to the device's own when
    it came with the track, else is made again from the track."""
    from services import calorie_adjust, goal_model
    if row['calories'] and row['caloriesRaw'] is None:
        return {}
    if given and 0 < given <= 20_000:
        if row['caloriesRaw'] is not None and round(row['caloriesRaw']) == round(given):
            return {}                                   # the same figure, brought under the adjustment in Settings since
        return {'calories': round(given), 'caloriesRaw': None}
    kg = goal_model.current_weight_kg(row['riderId']) or 70.0
    dist, secs, sport = act.get('distance') or 0, int(act.get('movingTime') or 0), row['sportType']
    if is_ride(sport):
        from services.parser import estimate_ride_calories
        kcal = estimate_ride_calories(dist, secs, kg)
    else:
        from services.workouts import estimate_calories, estimate_met_calories
        kcal = estimate_calories(sport, dist, secs, act.get('totalElevationGain') or 0, kg) or estimate_met_calories(sport, secs, kg)
    if kcal is None:
        return {}
    raw, kcal = calorie_adjust.pair(kcal)
    return {'calories': kcal, 'caloriesRaw': raw}


def _chosen(db, act_id):
    """The Activity columns an answer of the athlete's set (services/checks' history) and that still stand: theirs, not the track's."""
    out = set()
    for r in db.execute('SELECT after FROM ActivityChange WHERE activityId=? AND byAthlete=1 AND undoneAt IS NULL AND after IS NOT NULL', [act_id]):
        out |= set(json.loads(r['after']) or {})
    if 'startDateLocal' in out:
        out |= {'startDate', 'timezone'}
    return out


def _columns(db, row, act, source, given):
    """The Activity columns the track gives the stored `row`. One the track has nothing for (heart rate, power) isn't among them."""
    cols = {**act['_start'], 'distance': act.get('distance') or 0, 'movingTime': int(act.get('movingTime') or 0),
            'elapsedTime': int(act.get('elapsedTime') or act.get('movingTime') or 0), 'totalElevationGain': act.get('totalElevationGain') or 0,
            'averageSpeed': act.get('averageSpeed') or 0}
    more = ('averageHeartrate', 'startLat', 'startLng')
    if is_ride(row['sportType']):                      # what the import of a ride stores too
        more += ('maxSpeed', 'maxHeartrate', 'averageWatts', 'maxWatts', 'averageCadence')
    cols.update({c: act[c] for c in more if act.get(c) is not None})
    cols.update(_calories(row, act, given))
    if row['source'] not in PHONE_SOURCES:             # a recording from now on, not typed in (duplicates.is_manual)
        cols['source'] = source if source in PHONE_SOURCES else 'phone'
    chosen = _chosen(db, row['id'])
    return {c: v for c, v in cols.items() if c not in chosen}


def _weather(act, cols, row):
    from services.weather import fetch_weather
    if act.get('startLat') is None:
        return None
    try:
        return fetch_weather(act['startLat'], act['startLng'], cols.get('startDateLocal') or row['startDateLocal'], act.get('streams'), row['sportType'])
    except Exception:
        log.warning('Weather for a late track failed', exc_info=True)
        return None


def _live(db, act_id):
    return db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()


def _parked(db, act_id):
    """The whole row of a copy set aside, streams and all, with what the ActivityDuplicate row says of it, or (None, None)."""
    d = db.execute("SELECT primaryId, reason, rowJson, streams FROM ActivityDuplicate WHERE id=? AND status='parked'", [act_id]).fetchone()
    row = _streams.together(d['rowJson'], d['streams']) if d else None
    return ({'streams': None, **row}, d) if row else (None, None)


def _stored(db, had):
    """(the row, the ActivityDuplicate row when it's set aside) of what uploads.find found, while it has no track; else (None, None)."""
    row, d = _parked(db, had['id']) if had['where'] == 'parked' else (_live(db, had['id']), None)
    return (None, None) if row is None or has_track(row['streams']) else (row, d)


def _verdict(db, d, new):
    """(whether the copy set aside, now with a track, takes the place of the one kept; the reason to show) by the rules every import uses."""
    from services import crop, duplicates
    kept = _live(db, d['primaryId'])
    if d['reason'] == duplicates.CHOSEN or kept is None or not duplicates.same_ride(new, crop.as_recorded(db, kept)):
        return False, d['reason']
    winner, _, reason = duplicates._cropped_wins(db, kept, new) or duplicates.pick_winner(kept, new)
    return winner is new, reason


def add(db, rider_id, client_id, data, source=None, filename=None, calories=None):
    """Add a recording's track (`data`, the file's bytes) to the activity this client_id was stored as, live or set aside, when it has none.
    Returns {'id': the live activity standing for it, 'duplicate': as duplicates.resolve's or None}, or None when there was nothing to add it to.
    Raises ValueError when the file can't be read. Commits."""
    from services import duplicates, uploads
    had = uploads.find(db, rider_id, client_id)
    if not had or not had['stands'] or had['where'] not in ('live', 'parked'):
        return None
    row, d = _stored(db, had)
    if row is None:
        return None
    act = _parse(data, filename, row['sportType'])
    if not has_track(act.get('streams')):
        return None
    cols = _columns(db, row, act, source, calories)
    whole = {**dict(row), **cols, 'streams': act['streams']}
    wins = _verdict(db, d, whole)[0] if d else True
    weather = _weather(act, cols, row) if wins else None    # asked before anything is written: the weather service is slow
    uploads.remember(db, had['id'], client_id)               # the first write: from here no other request changes it
    if uploads.find(db, rider_id, client_id) != had or _stored(db, had)[0] is None:
        db.rollback()                                       # the same route from another request, or deleted or merged while the weather was asked
        return None
    swapped = None
    if d:
        wins, reason = _verdict(db, d, whole)
        if wins:
            _keep_gear(db, d['primaryId'], whole)
        text, packed = _streams.apart(whole)
        db.execute('UPDATE ActivityDuplicate SET rowJson=?, streams=?, source=?, reason=? WHERE id=?',
                   [text, packed, duplicates.source_label(whole), reason, had['id']])
        if not wins:
            db.commit()
            log.info('A late track added to %s, set aside behind %s, which is still the better recording', had['id'], d['primaryId'])
            return {'id': d['primaryId'], 'duplicate': None}
        duplicates.swap(db, had['id'], reason)
        swapped = {'kept': had['id'], 'parked': d['primaryId'], 'reason': reason}
        log.warning('Duplicate ride: %s has a track now and takes the place of %s (%s)', had['id'], d['primaryId'], reason)
    else:
        db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in cols)}, updatedAt=datetime('now') WHERE id=?", [*cols.values(), had['id']])
        _streams.save(db, had['id'], act['streams'])
        log.info('A late track added to %s', had['id'])
    dup = _work_out(db, had['id'], act, cols, weather) or swapped
    kept = (dup or {}).get('kept', had['id'])
    db.commit()
    from services.mqtt import push_later
    push_later()                                            # Home Assistant's totals, by the worker; no second "saved" notification
    return {'id': kept, 'duplicate': dup}


def _keep_gear(db, kept_id, row):
    """The bike or kit the athlete chose on the recording about to be set aside goes on the one taking its place, unless that has a chosen one."""
    from services import duplicates
    col = 'bikeId' if is_ride(row['sportType']) else 'kitId'
    i = 0 if col == 'bikeId' else 1
    kept = db.execute('SELECT * FROM Activity WHERE id=?', [kept_id]).fetchone()
    if duplicates.chosen_gear(kept)[i] and not duplicates.chosen_gear(row)[i]:
        row[col], row[col[:-2] + 'Auto'] = kept[col], kept[col[:-2] + 'Auto']      # and that it was chosen by hand (gear.BY_HAND)


def _work_out(db, act_id, act, cols, weather):
    """What a new upload with a track gets, for one that has just been given its own. Returns duplicates.resolve's answer. Does not commit."""
    from services import (auto_analyse, checks, duplicates, elevation, gear, goal_news, nudge, originals, segment_race, together, trail)
    from services.checks import auto
    originals.keep(db, act_id, act)
    if weather and weather.get('weatherTempC') is not None:
        from services.weather import save_weather
        save_weather(db, act_id, weather)                   # a condition the athlete picked stays
    auto.saved(db, act_id, act, written=cols)
    db.execute(f"DELETE FROM ActivityCheck WHERE activityId=? AND kind='climb' AND status NOT IN ({','.join('?' * len(checks.ANSWERED))})",
               [act_id, *checks.ANSWERED])                  # "no track to check" isn't so any more
    checks.changed(db, act_id, {'track', 'heights', 'figures', 'start', 'body'}, derived=True, columns=tuple(cols))
    dup = duplicates.resolve(db, act_id)                    # it may now match one it couldn't be compared with
    kept = (dup or {}).get('kept', act_id)
    gear.on_ride_added(db, kept, stamp=False)               # it had its bike or kit when it was stored, or the athlete took it off
    segment_race.notify_leaders(db)
    trail.settle(db)
    goal_news.check(db)
    row = db.execute('SELECT riderId, sportType FROM Activity WHERE id=?', [kept]).fetchone()
    if is_ride(row['sportType']):
        auto_analyse.queue_ride(db, kept)                   # not one analysed already
    elevation.queue_new(db, kept)
    together.note(db, kept)
    nudge.activities(db, row['riderId'])
    return dup
