"""The figures of GPX recordings saved before parser._track_totals: the distance followed every rise and fall of the altitude, whose noise made it
too long, and a ride from the apps counted that noise as climb. repair() puts right what is saved, once.

Only an activity whose saved distance is the one the old way gives for its own track, so never one that Strava or Garmin measured, that a crop
scaled or that the athlete typed in. The track is the file kept with it (services/originals), which has the pauses, else its streams, where a
pause is only a gap in the times (GAP_S). Calories stay too: they are an estimate, and the days they
are in are done.

The same pass takes the "speed not known" that Strava's iPhone app writes (parser.FIT_NO_SPEED) out of the saved speed streams."""
import json
import logging
from datetime import datetime, timedelta, timezone

from services import streams as _streams

log = logging.getLogger(__name__)
_BATCH = 50
CLOSE = 0.001               # the saved distance is the old way's within this share of it (the streams' heights are rounded), and...
CLOSE_M = 2                 # ...this many metres
GAP_S = 10                  # a gap this long in the streams' times may be a pause, which the old way left out of the distance
MIN_CLIMB_M = 5             # a climb nearer than this to the saved one isn't worth a change
FOOT_STOPPED = 0.2          # services/workouts.save_from_gpx: what it passes for a recording on foot
APP_SOURCES = ('ios', 'android', 'phone')
_EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)
_NO_SPEED = 64.536          # parser.FIT_NO_SPEED as the streams have it


def _data(streams, key):
    return (streams.get(key) or {}).get('data') or []


def _from_streams(streams, gap=None):
    """The track as gpxpy has one, from an activity's streams, a new segment after each gap of `gap` seconds; or None when they aren't a GPX's: with a device's own speed, or a distance that
    isn't the one measured along the track (a TCX's)."""
    from gpxpy import gpx
    from services.parser import _track_m
    t, ll, alt = _data(streams, 'time'), _data(streams, 'latlng'), _data(streams, 'altitude')
    if len(t) < 2 or len(ll) != len(t) or _data(streams, 'velocity_smooth') or not all(p and None not in p for p in ll):
        return None
    d, along = _data(streams, 'distance'), _track_m(streams)
    if not d or d[-1] is None or abs(d[-1] - along) > max(CLOSE_M, CLOSE * along):
        return None
    alt = alt if len(alt) == len(t) else [None] * len(t)
    track = gpx.GPXTrack()
    last = None
    for s, p, e in zip(t, ll, alt):
        if last is None or (gap and s - last >= gap):
            track.segments.append(gpx.GPXTrackSegment())
        track.segments[-1].points.append(gpx.GPXTrackPoint(p[0], p[1], elevation=e, time=_EPOCH + timedelta(seconds=s)))
        last = s
    return track


def _from_file(db, act_id):
    from services import originals
    from services.parser import read_gpx
    row = originals.get(db, act_id)
    data = originals.read(db, row) if row and row['format'] == 'gpx' else None
    try:
        tracks = read_gpx(data)[0].tracks if data else None
    except Exception:                                    # a file kept that can't be read now: the streams, then
        log.warning('The original of %s could not be read', act_id, exc_info=True)
        return None
    return tracks[0] if tracks else None


def _totals(track, saved, on_foot, exact=True):
    """{'distance', 'movingTime'} to put in place of the saved ones, or {} when the saved distance isn't the old way's, or is right as it is.
    The moving time only where it is the old way's too: on foot it was always judged another way. exact: the track has its pauses for certain
    (a file); else a longer distance than the saved one is a pause taken for a stop, and nothing is changed."""
    from services.parser import _track_totals
    old = track.get_moving_data(stopped_speed_threshold=FOOT_STOPPED if on_foot else None)
    metres, moving = _track_totals(track)
    was = saved['distance'] or 0
    if not old or not was or abs(old.moving_distance - was) > max(CLOSE_M, CLOSE * was) or abs(metres - was) <= max(CLOSE_M, CLOSE * was):
        return {}
    if not exact and metres > was:
        return {}
    out = {'distance': round(metres, 1)}
    if not on_foot and moving >= 1 and abs(old.moving_time - (saved['movingTime'] or 0)) <= 2 and int(moving) != saved['movingTime']:
        out['movingTime'] = int(moving)
    return out


def _climb(streams, saved):
    """{'totalElevationGain'} of a ride from the apps without the noise, or {} when the saved climb isn't the one with it."""
    from gpxpy.geo import calculate_uphill_downhill
    from services.parser import _gain_smoothed
    alts = [a for a in _data(streams, 'altitude') if a is not None]
    was = saved['totalElevationGain'] or 0
    if not alts or abs(calculate_uphill_downhill(alts)[0] - was) > max(1, 0.01 * was):
        return {}
    new = round(_gain_smoothed(alts), 1)
    return {'totalElevationGain': new} if abs(new - was) >= MIN_CLIMB_M else {}


def put(db, act_id, cols):
    """Write these over the recorded figures, the average speed following. On an uplift day it's the recording under the day that changes, and
    the day's own figures follow (services/uplift.refresh). Does not commit. Returns the Activity columns newly recorded, for checks.changed."""
    from services import uplift
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    rec = {**uplift.recorded(row), **cols}
    new = dict(cols)
    if {'distance', 'movingTime'} & set(cols) and rec['movingTime']:
        new['averageSpeed'] = round((rec['distance'] or 0) / rec['movingTime'], 4)
    if row['uplift'] == 1:
        db.execute("UPDATE Activity SET upliftRaw=?, updatedAt=datetime('now') WHERE id=?", [json.dumps({**rec, **new}), act_id])
        uplift.refresh(db, act_id)
        return ()
    db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in new)}, updatedAt=datetime('now') WHERE id=?", [*new.values(), act_id])
    return tuple(new)


def _without_no_speed(db, act_id, text):
    """The saved streams without the speeds that were none. Does not commit. Returns True when there were any."""
    if str(_NO_SPEED) not in text:
        return False
    from services.parser import _carried
    streams = json.loads(text)
    speeds = _data(streams, 'velocity_smooth')
    kept = [None if v == _NO_SPEED else v for v in speeds]
    if kept == speeds:
        return False
    if any(v is not None for v in kept):
        streams['velocity_smooth']['data'] = _carried(kept)
    else:
        del streams['velocity_smooth']
    _streams.save(db, act_id, json.dumps(streams))
    return True


def repair(db):
    """Run once (Settings.gpxTotalsDone). Each change is in the activity's history, with Undo (services/checks/gpx_totals.py). Not a friend's:
    their own Headwind makes this repair and sends them again. Commits. Returns {'ran', 'fixed': [(id, {column: old}, {column: new})],
    'speeds': how many had speeds that were none}."""
    from services import checks, uplift
    from services.checks import auto
    from services.friend_rides import FRIEND_RIDERS_SQL
    s = db.execute('SELECT gpxTotalsDone FROM Settings WHERE id=1').fetchone()
    if not s or s['gpxTotalsDone']:
        return {'ran': False}
    fixed, speeds = [], 0
    kept = auto.kept_ids(db, 'gpx_totals')
    # From a file (imp_), the apps on foot (wk_) or a Strava export (a number: only its speeds, as its distance is Strava's)
    ids = [r[0] for r in db.execute(rf"""SELECT id FROM Activity WHERE (id LIKE 'imp\_%' ESCAPE '\' OR id LIKE 'wk\_%' ESCAPE '\' OR id NOT GLOB '*[^0-9]*')
                                         AND COALESCE(riderId, 0) NOT IN ({FRIEND_RIDERS_SQL}) AND {_streams.has_sql()}""")]
    for i in range(0, len(ids), _BATCH):
        chunk = ids[i:i + _BATCH]
        for r in db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            act_id, text = r['id'], r['streams'] or '{}'
            try:
                speeds += _without_no_speed(db, act_id, text)
                if act_id in kept or act_id.isdigit():
                    continue
                streams, rec, on_foot = json.loads(text), uplift.recorded(r), act_id.startswith('wk_')
                new, tried = {}, []
                for read in (lambda: _from_file(db, act_id), lambda: _from_streams(streams, GAP_S), lambda: _from_streams(streams)):
                    track = read()
                    new = _totals(track, rec, on_foot, exact=len(tried) == 0) if track else {}
                    tried.append(track)
                    if new:
                        break
                if not on_foot and r['source'] in APP_SOURCES and r['elevationSource'] in (None, 'recorded'):
                    new.update(_climb(streams, rec))
            except (TypeError, ValueError, KeyError, AttributeError):
                log.warning('The figures of %s were not looked at', act_id, exc_info=True)
                continue
            if not new:
                continue
            before = {c: rec[c] for c in new}
            columns = put(db, act_id, new)
            auto.note(db, act_id, 'gpx_totals', before, new)
            checks.changed(db, act_id, {'figures', 'heights'} if 'totalElevationGain' in new else {'figures'}, columns=columns)
            fixed.append((act_id, before, new))
        db.commit()
    db.execute('UPDATE Settings SET gpxTotalsDone=1 WHERE id=1')
    db.commit()
    if fixed or speeds:
        log.warning('GPX figures worked out again: %d activities; speeds that were none taken out: %d', len(fixed), speeds)
    return {'ran': True, 'fixed': fixed, 'speeds': speeds}
