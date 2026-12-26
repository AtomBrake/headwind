"""Activities saved with a climb of 0 because their file gave none, before parser.parse_fit took it from the track. repair() puts right what is
saved, once."""
import json
import logging

from services import streams as _streams

log = logging.getLogger(__name__)
_BATCH = 50


def _stravas(row):
    """The climb Strava worked out, from its export (rawData.stravaClimb), or 0."""
    try:
        return float(json.loads(row['rawData'] or '{}').get('stravaClimb') or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0


def repair(db):
    """Run once (Settings.trackClimbDone): every activity with a climb of 0 whose track climbs (parser.missing_climb) gets the climb an import now
    gives it. Each is in its history, with Undo (services/checks/track_climb.py). An uplift day is judged and put right as recorded. Not one that
    uses heights from the map, nor one kept as recorded, nor a friend's: their own Headwind makes this repair and sends them again. Commits.
    Returns {'ran', 'fixed': [(id, new climb)]}."""
    from services import checks, uplift
    from services.checks import auto
    from services.checks.track_climb import WHAT_STRAVA
    from services.friend_rides import FRIEND_RIDERS_SQL
    from services.gpx_totals import put
    from services.parser import missing_climb
    s = db.execute('SELECT trackClimbDone FROM Settings WHERE id=1').fetchone()
    if not s or s['trackClimbDone']:
        return {'ran': False}
    fixed = []
    kept = auto.kept_ids(db, 'track_climb')
    ids = [r[0] for r in db.execute(f"""SELECT id FROM Activity WHERE (COALESCE(totalElevationGain, 0) = 0 OR uplift = 1) AND startLat IS NOT NULL
                                          AND COALESCE(elevationSource, 'recorded') = 'recorded'
                                          AND COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL}) AND {_streams.has_sql()}""") if r[0] not in kept]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            if uplift.recorded(r)['totalElevationGain']:
                continue
            try:
                climb = missing_climb(json.loads(r['streams'] or '{}'), r['sportType'])
            except (TypeError, ValueError, AttributeError):
                log.warning('The climb of %s was not looked at', r['id'], exc_info=True)
                continue
            if not climb:
                continue
            strava = _stravas(r)
            after = {'totalElevationGain': strava or climb}
            columns = put(db, r['id'], after)
            auto.note(db, r['id'], 'track_climb', {'totalElevationGain': 0}, after, what=WHAT_STRAVA if strava else None)
            checks.changed(db, r['id'], {'heights'}, columns=columns)
            fixed.append((r['id'], after['totalElevationGain']))
        db.commit()
    db.execute('UPDATE Settings SET trackClimbDone=1 WHERE id=1')
    db.commit()
    if fixed:
        log.warning('Climbs of 0 put right: %d activities', len(fixed))
    return {'ran': True, 'fixed': fixed}
