"""Workouts from Apple Health that say nothing new: the same one again, and one with no track of an activity that has a track.

One workout can have more than one id in Apple Health. An app can delete its workout and save the same one again (after an edit, or at each
of its own syncs), and HealthKit then gives it a new UUID. The iPhone sends it as `ah_<new uuid>`, so by its client_id (services/uploads.py) it is a
new upload. Each one became one more copy behind the recording that was kept.

A new `ah_` upload that says nothing that an earlier `ah_` upload doesn't (match) is not stored. Its client_id goes in UploadAlias, as another name
of the first one's, so it's known from then on, a route that arrives under the new id goes on the activity already here, and one that the athlete
deleted stays deleted. Any difference in the start, the length, the distance, the track, the calories or the heart rate makes it a recording of its
own, which services/duplicates then compares as always.

One with no track, which services/duplicates sets aside behind an activity that has one, is only a start, a length, a distance and calories. Its data
is not kept (drop_bare), as after 'Delete the other recording', unless it has the only heart rate. tidy() sets right, once, what was saved before."""
import json
import logging

log = logging.getLogger(__name__)
PREFIX = 'ah_'
SAME_S = 1                      # the start and the length agree to this, as both are whole seconds here
SAME_M = 1
_LIKE = r"'ah\_%' ESCAPE '\'"
# What two saved copies must agree on to be one (tidy), and the streams
_FIGURES = ('distance', 'movingTime', 'elapsedTime', 'totalElevationGain', 'averageSpeed', 'averageHeartrate', 'maxHeartrate', 'averageWatts',
            'averageCadence', 'calories', 'steps', 'sportType', 'name', 'notes', 'description', 'commute')


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS UploadAlias (
        riderId  INTEGER NOT NULL,
        clientId TEXT NOT NULL,                     -- the id that the same workout came under later
        sameAs   TEXT NOT NULL,                     -- the client_id it was stored with
        PRIMARY KEY (riderId, clientId)
    ) WITHOUT ROWID''')


def first_ids(db, rider_id, client_ids):
    """{client id: the one its workout was stored with}, for those that are another name of it."""
    ids = [c for c in client_ids if c and c.startswith(PREFIX)]
    if not ids:
        return {}
    return dict(db.execute(f"SELECT clientId, sameAs FROM UploadAlias WHERE riderId=? AND clientId IN ({','.join('?' * len(ids))})",
                           [rider_id, *ids]).fetchall())


def first_id(db, rider_id, client_id):
    return first_ids(db, rider_id, [client_id]).get(client_id, client_id)


def remember(db, rider_id, client_id, same_as):
    """Does not commit."""
    db.execute('INSERT OR REPLACE INTO UploadAlias (riderId, clientId, sameAs) VALUES (?,?,?)', [rider_id, client_id, same_as])
    db.execute('UPDATE UploadAlias SET sameAs=? WHERE riderId=? AND sameAs=?', [same_as, rider_id, client_id])


def _stored(db, rider_id, start):
    """The uploads from Apple Health that start at this moment, whole, oldest first: live, set aside or in Recently deleted."""
    from datetime import timedelta
    from services import duplicates, streams
    lo, hi = ((start + timedelta(days=d)).strftime('%Y-%m-%d') for d in (-1, 2))      # the local date, in any zone
    rows = [dict(r) for r in db.execute(f"""SELECT *, {streams.sql()} FROM Activity WHERE riderId=? AND startDateLocal >= ? AND startDateLocal < ?
                                            AND clientId LIKE {_LIKE}""", [rider_id, lo, hi])]
    rows += [streams.together(d['rowJson'], d['streams']) for d in db.execute(f"""
        SELECT rowJson, streams FROM ActivityDuplicate WHERE riderId=? AND status IN ('parked', 'deleted')
        AND json_extract(rowJson, '$.startDateLocal') >= ? AND json_extract(rowJson, '$.startDateLocal') < ?
        AND json_extract(rowJson, '$.clientId') LIKE {_LIKE}""", [rider_id, lo, hi])]
    at = lambda r: duplicates.start_instant(r)
    return sorted((r for r in rows if at(r) and abs((at(r) - start).total_seconds()) <= SAME_S), key=lambda r: str(r.get('createdAt') or ''))


def _points(streams):
    try:
        st = json.loads(streams) if isinstance(streams, str) else streams or {}
        return (st.get('latlng') or {}).get('data') or []
    except (ValueError, TypeError, AttributeError):
        return []


def _adds(value, had, tolerance=1):
    """Whether an upload's figure is one that the stored activity doesn't have."""
    return value is not None and (had is None or abs(value - had) > tolerance)


def _same_session(row, new):
    """A timed session (new) against a stored one with no track."""
    from services.sports import is_ride
    if _points(row.get('streams')):
        return False
    if abs((row['elapsedTime'] or 0) - new['seconds']) > SAME_S or abs((row['distance'] or 0) - new['distance']) > SAME_M:
        return False
    measured = row['calories'] if row.get('caloriesRaw') is None else None             # an estimate is not what the workout said
    return not (_adds(new['calories'], measured) or not is_ride(row['sportType']) and _adds(new['hr'], row['averageHeartrate']))    # a ride keeps no heart rate here


def match(db, rider_id, client_id, sport, session=None, gpx=None, filename=None, started=None):
    """The client_id of the stored upload that this new one from Apple Health says nothing more than, or None. started: the time of the first point
    of its track, as its file has it. What can't be read is None: the upload then says why."""
    if not (client_id or '').startswith(PREFIX):
        return None
    from services import duplicates, manual_activity as manual
    try:
        if gpx is None:
            start = manual._local_start(session.get('start'))[1]
            far = None if sport in manual.NO_DISTANCE else manual._num(session.get('distance_m'), 'distance')
            new = {'seconds': int(manual._num(session.get('duration_s'), 'duration', required=True)), 'distance': far or 0,
                   'calories': manual._num(session.get('calories'), 'calories'), 'hr': manual._num(session.get('avg_hr'), 'heart rate')}
            start = duplicates.instant(start.isoformat() + '+00:00')
        else:
            start = duplicates.instant(started)
    except (ValueError, TypeError, AttributeError):
        return None
    if start is None:
        return None
    rows = _stored(db, rider_id, start)
    if gpx is not None and rows:
        from services import late_track
        try:
            act = late_track._parse(gpx, filename, sport or rows[0]['sportType'])
        except ValueError:
            return None
        points = _points(act.get('streams'))
        beats = act.get('averageHeartrate')
        rows = [r for r in rows if points and _points(r.get('streams')) == points and not _adds(beats, r['averageHeartrate'])]
    elif gpx is None:
        rows = [r for r in rows if _same_session(r, new)]
    return rows[0]['clientId'] if rows else None


def _bare(row, live):
    """Whether a copy from Apple Health has nothing for the activity it was set aside behind: no streams, no heart rate that the activity lacks, and
    the activity has a GPS track."""
    return (str(row.get('clientId') or '').startswith(PREFIX) and not row.get('streams') and bool(_points(live['streams']))
            and not (row.get('averageHeartrate') and not live['averageHeartrate']))


def _live(db, act_id):
    from services import streams
    return db.execute(f'SELECT *, {streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()


def drop_bare(db, dup_id):
    """After an upload was set aside: its data goes when it's _bare. Its id stays known, so no sync sends it again. Does not commit."""
    from services import duplicates
    d = db.execute("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='parked'", [dup_id]).fetchone()
    live = _live(db, d['primaryId']) if d else None
    if not live or not _bare(duplicates.parked_row(db, dup_id), live):
        return False
    log.info('%s from Apple Health has no track, and %s has one: its data is not kept', dup_id, d['primaryId'])
    return duplicates.discard(db, dup_id)


def _equal(a, b):
    """Whether two saved uploads from Apple Health have nothing that tells them apart but their ids and when they came."""
    from services import duplicates
    if duplicates.start_instant(a) != duplicates.start_instant(b) or any((a.get(c) or None) != (b.get(c) or None) for c in _FIGURES):
        return False
    load = lambda r: json.loads(r['streams']) if r.get('streams') else {}
    return load(a) == load(b)


def tidy(db):
    """Run once (Settings.healthCopiesDone): the copies set aside that drop_bare would not have kept go, but for one the athlete set aside
    (duplicates.CHOSEN). Of the equal copies of one workout from Apple Health set aside behind an activity, the first stays, or
    none when the activity is itself one of them. The data of the others goes, as 'Delete the other recording' does, and each one's id becomes
    another name of the one that stays. Any other copy stays. Commits. Returns {'ran', 'removed': [(id, the activity's id)]}."""
    from services import batches, duplicates, streams
    s = db.execute('SELECT healthCopiesDone FROM Settings WHERE id=1').fetchone()
    if not s or s['healthCopiesDone']:
        return {'ran': False, 'removed': []}
    behind = [r[0] for r in db.execute(f"""SELECT primaryId FROM ActivityDuplicate WHERE status='parked' AND json_valid(rowJson)
                                           AND json_extract(rowJson, '$.clientId') LIKE {_LIKE} GROUP BY primaryId""")]
    removed = []
    for primary_id in batches.each(db, behind):
        live = _live(db, primary_id)
        if not live:
            continue                                    # its activity is in Recently deleted, and the copies go with it
        kept = [dict(live)] if str(live['clientId'] or '').startswith(PREFIX) else []
        for d in db.execute(f"""SELECT id, reason, rowJson, streams FROM ActivityDuplicate WHERE status='parked' AND primaryId=?
                                AND json_valid(rowJson) AND json_extract(rowJson, '$.clientId') LIKE {_LIKE}
                                ORDER BY json_extract(rowJson, '$.createdAt'), id""", [primary_id]).fetchall():
            row = streams.together(d['rowJson'], d['streams'])
            if d['reason'] != duplicates.CHOSEN and _bare(row, live):
                duplicates.discard(db, d['id'])
                removed.append((d['id'], primary_id))
                continue
            same = next((k for k in kept if _equal(k, row)), None)
            if same is None:
                kept.append(row)
                continue
            remember(db, row['riderId'], row['clientId'], same['clientId'])
            duplicates.discard(db, d['id'])
            removed.append((d['id'], primary_id))
    db.execute('UPDATE Settings SET healthCopiesDone=1 WHERE id=1')
    db.commit()
    if removed:
        log.warning('Apple Health: %d cop%s with nothing new removed: %s', len(removed), 'y' if len(removed) == 1 else 'ies',
                    ', '.join(f'{a} behind {b}' for a, b in removed))
    return {'ran': True, 'removed': removed}
