"""Cropping an activity: its start, its end or both cut off, for a watch left on in the car home or started before the finish line was in
sight. From the activity's own Crop page (routes/activities.crop_page), or "looks wrong"'s Crop the end, when what is over the limit is there
(services/checks/looks_wrong.py).

- cut() works out what is left: every stream cut at the same points, and each figure scaled by the share of it the track says is kept, so a
  distance corrected from the GPS, a moving time from the device's auto-pause or a climb from the map stays the same kind of figure. A top
  speed or heart rate is only worked out again when its reading went with the part cut off.
- The recording as it was is kept whole in ActivityCrop, one row for each crop, and not in the streams: a crop often takes off the way home,
  and the streams go to friends and the apps. Undo puts it back. The activity's history (services/checks) has an entry of kind 'crop', whose
  streamKey names its row here ('crop:<id>'); while it stands, no fix made before it can be undone (later_crop).
- A crop here isn't undone by the file coming in again: as_here() cuts an import to the same window before it is compared
  (services/reimport.py). Nor by another recording of the same activity: duplicates are matched against the activity as recorded
  (as_recorded), and the cropped one is the one kept.
- An activity counted as an uplift day is refused: its lifts are times into the recording, and its figures leave them out."""
import json
import logging
import sqlite3
import uuid

from services import streams as _streams

log = logging.getLogger(__name__)

KIND = 'crop'
MIN_S = 10                      # what is left must last this long
MIN_POINTS = 2
_WEATHER_BY_HAND = ('manual', 'storm')

# The Activity columns a crop may change, put back as they were by its undo
FIGURES = ('distance', 'movingTime', 'elapsedTime', 'averageSpeed', 'maxSpeed', 'totalElevationGain', 'calories', 'caloriesRaw', 'averageHeartrate',
           'maxHeartrate', 'averageWatts', 'maxWatts', 'weightedAvgWatts', 'kilojoules', 'averageCadence', 'sufferScore', 'steps',
           'elevationGainRecorded', 'startLat', 'startLng', 'summaryPolyline', 'laps')
START = ('startDate', 'startDateLocal', 'timezone')
WEATHER = ('weatherTempC', 'weatherWindKph', 'weatherGustKph', 'weatherWindDir', 'weatherHumidity', 'weatherRainMm', 'weatherCode', 'weatherSummary',
           'weatherWindRel', 'weatherSource')
# What the history entry says it wrote: the figures it shows, and those whose earlier fixes it stands on top of
RECORDED = ('startDateLocal', 'distance', 'movingTime', 'elapsedTime', 'averageSpeed', 'maxSpeed', 'maxHeartrate', 'totalElevationGain', 'calories')


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityCrop (
        id         TEXT PRIMARY KEY,         -- the history entry's streamKey after 'crop:'
        activityId TEXT NOT NULL,
        points     INTEGER NOT NULL,         -- how many points the crop left: the streams have others once something replaced them
        rowJson    TEXT NOT NULL,            -- the Activity columns as they were (FIGURES, START, WEATHER), and its climb check's row
        streams    BLOB NOT NULL,            -- the whole recording, as services/streams stores it
        croppedAt  TEXT DEFAULT (strftime('%Y-%m-%d %H:%M:%f', 'now'))
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_activitycrop_activity ON ActivityCrop(activityId)')


class CantCrop(ValueError):
    """Why an activity, or that part of it, can't be cropped, in words for the page."""


# ---------- working it out ----------

def _data(streams, key):
    st = streams.get(key)
    d = st.get('data') if isinstance(st, dict) else None
    return d if isinstance(d, list) else []


def _num(v):
    return float(v) if isinstance(v, (int, float)) else 0.0


def _climb(vals):
    from gpxpy.geo import calculate_uphill_downhill
    vals = [v for v in vals if v is not None]
    return calculate_uphill_downhill(vals)[0] if len(vals) > 1 else 0.0


def _metres(streams, saved, lo, hi):
    """(metres along the whole track, metres along what is kept), by the measure nearest the saved distance: the device's own, or the GPS's
    where that took its place (a speed sensor that made it up). (0, 0) with neither."""
    from services.parser import _track_m
    ways = []
    d = _data(streams, 'distance')
    if len(d) == len(_data(streams, 'time')):
        def length(vals):
            vals = [v for v in vals if v is not None]
            return max(0.0, vals[-1] - vals[0]) if len(vals) > 1 else 0.0
        ways.append((length(d), length(d[lo:hi])))
    gps = {k: v for k, v in streams.items() if k in ('time', 'latlng')}
    if len(_data(gps, 'latlng')) == len(_data(gps, 'time')):
        whole = _track_m(gps)
        if whole:
            ways.append((whole, _track_m(gps, lo, hi) or 0.0))
    ways = [w for w in ways if w[0] > 0]
    return min(ways, key=lambda w: abs(w[0] - _num(saved))) if ways else (0.0, 0.0)


def _cut_laps(text, off, end, dist):
    """Activity.laps for what is kept, off to end seconds into the recording: a lap the crop goes through is what is left of it, its distance from
    the track (`dist(t0, t1)`); pool lengths are kept whole or not at all. None when no more than one lap and no lengths are left."""
    try:
        d = json.loads(text) if text else None
    except ValueError:
        d = None
    if not isinstance(d, dict):
        return None
    laps = [x for x in d.get('laps') or [] if x.get('t') is not None]
    out = []
    for i, lap in enumerate(laps):
        t0 = lap['t']
        t1 = laps[i + 1]['t'] if i + 1 < len(laps) else max(end, t0 + (lap.get('secs') or 0))
        if t1 <= off or t0 >= end:
            continue
        if t0 >= off - 1 and min(t1, t0 + (lap.get('secs') or 0)) <= end + 1:
            out.append(dict(lap, t=max(0, int(t0 - off))))
            continue
        a, b = max(t0, off), min(t1, end)
        if b - a < 1:
            continue
        m = dist(a, b)
        part = {'t': int(a - off), 'secs': round(b - a, 1)}
        if m:
            part.update(dist=round(m, 1), mps=round(m / (b - a), 3))
        out.append(part)
    d['laps'] = out if len(out) > 1 else []
    if d.get('lengths'):
        d['lengths'] = [dict(x, t=int(x['t'] - off)) for x in d['lengths']
                        if x.get('t') is not None and x['t'] >= off - 1 and x['t'] + (x.get('secs') or 0) <= end + 1]
    return json.dumps(d) if d['laps'] or d.get('lengths') else None


def why_not(row, streams):
    """Why this activity can't be cropped at all, in words, or None."""
    t = _data(streams, 'time')
    if len(t) < MIN_POINTS + 1 or any(v is None for v in t) or t[-1] - t[0] <= MIN_S:
        return 'This activity has no recording to crop.'
    ll = _data(streams, 'latlng')
    if ll and len(ll) != len(t):
        return 'The track and the times do not agree, thus Headwind cannot crop at the correct place. To correct this, import the file again.'
    if 'uplift' in row.keys() and row['uplift'] == 1:
        return ('This activity is an uplift day, and does not count its lifts. First undo that, then crop the activity, then select the lifts '
                'again.')
    return None


def cut(row, streams, start_s, end_s):
    """What is left of an activity (`row`, a mapping with FIGURES and sportType) between start_s and end_s, seconds into its recording:
    (figures {column: value}, streams, off, end), off and end the seconds in where what is left starts and ends. Raises CantCrop."""
    from services import sanity
    from services.parser import extremes_from_streams, track_moving_time
    why = why_not(row, streams)
    if why:
        raise CantCrop(why)
    t = _data(streams, 'time')
    n = len(t)
    keep = [i for i, x in enumerate(t) if start_s <= x <= end_s]
    if len(keep) < MIN_POINTS or t[keep[-1]] - t[keep[0]] < MIN_S:
        raise CantCrop('That crop removes all of the activity.')
    lo, hi = keep[0], keep[-1] + 1
    if lo == 0 and hi == n:
        raise CantCrop('That is the full recording. Select where to crop.')
    col = lambda c: row[c] if c in row.keys() else None
    off = t[lo] if lo else 0
    elapsed = _num(col('elapsedTime'))
    end = t[hi - 1] if hi < n else max(t[-1], elapsed)         # a device's session can run on past its last point

    out = {}
    for key, st in streams.items():
        data = _data(streams, key)
        if len(data) != n:
            continue                                           # out of step with time: nothing says where to cut it
        data = data[lo:hi]
        if key == 'time':
            data = [x - off for x in data]
        elif key == 'distance' and lo:
            base = next((x for x in data if x is not None), 0)
            data = [round(x - base, 1) if x is not None else None for x in data]
        out[key] = {**st, 'data': data}

    new_elapsed = int(round(end - off))
    whole_m, kept_m = _metres(streams, col('distance'), lo, hi)
    far = min(1.0, kept_m / whole_m) if whole_m else None
    moving_all, moving_kept = track_moving_time(streams), track_moving_time(out)
    moved = min(1.0, moving_kept / moving_all) if moving_all else min(1.0, new_elapsed / max(elapsed, t[-1], 1))
    if far is None:
        far = moved
    new = {}

    def scaled(c, share, nd=1):
        if col(c) is not None:
            new[c] = round(_num(col(c)) * share, nd) if nd else int(round(_num(col(c)) * share))
    scaled('distance', far)
    scaled('movingTime', moved, 0)
    if new.get('movingTime') is not None:
        new['movingTime'] = min(new['movingTime'], new_elapsed)
    new['elapsedTime'] = new_elapsed
    if new.get('distance') and new.get('movingTime'):
        new['averageSpeed'] = round(new['distance'] / new['movingTime'], 4)
    for c in ('calories', 'caloriesRaw'):
        scaled(c, moved)
    scaled('steps', moved, 0)
    for c, key in (('totalElevationGain', 'altitude'), ('elevationGainRecorded', 'altitudeRecorded')):
        up = _climb(_data(streams, key))
        scaled(c, min(1.0, _climb(_data(out, key)) / up) if up > 0 else far)

    def mean(s, key, zeros=False):
        vals = [v for v in _data(s, key) if v is not None and (v > 0 or zeros and v == 0)]
        return sum(vals) / len(vals) if vals else 0.0
    for c, key in (('averageHeartrate', 'heartrate'), ('averageWatts', 'watts'), ('averageCadence', 'cadence')):
        was = mean(streams, key, key == 'watts')
        if was:
            scaled(c, mean(out, key, key == 'watts') / was)
    work = sum(_num(v) for v in _data(streams, 'watts'))
    scaled('kilojoules', sum(_num(v) for v in _data(out, 'watts')) / work if work else moved)
    for c in ('weightedAvgWatts', 'sufferScore'):              # the whole recording's, and nothing here works them out again
        if col(c) is not None:
            new[c] = None
    limits = {'hr': sanity.MAX_HR}
    was, now = (extremes_from_streams(s, col('sportType'), limits=limits) for s in (streams, out))
    for c in ('maxSpeed', 'maxHeartrate', 'maxWatts'):
        if col(c) is not None and now.get(c) is not None and (now[c] < was.get(c, 0) or key_over(c, _num(col(c)), row)):
            new[c] = min(_num(col(c)), now[c])
    if lo:
        first = next((p for p in _data(out, 'latlng') if p and p[0] is not None), None)
        if first:
            new['startLat'], new['startLng'] = first[0], first[1]
    if col('summaryPolyline'):
        new['summaryPolyline'] = None                          # drawn only when there's no track, and it would show the part cut off
    if col('laps'):
        dist = lambda a, b: _between(streams, a, b, _num(col('distance')) / whole_m if whole_m else 1.0)
        new['laps'] = _cut_laps(col('laps'), off, end, dist)
    return new, out, off, end


def key_over(column, value, row):
    """A top figure no one reaches (sanity's limits) isn't kept because the streams' own top, which leaves such readings out, stayed the same."""
    from services import sanity
    if column == 'maxSpeed':
        limit = sanity.top_limit(row['sportType'])
        return bool(limit and value > limit)
    return column == 'maxHeartrate' and value > sanity.MAX_HR


def _between(streams, a, b, share):
    t = _data(streams, 'time')
    keep = [i for i, x in enumerate(t) if a <= x <= b]
    if len(keep) < 2:
        return 0
    return _metres(streams, 0, keep[0], keep[-1] + 1)[1] * (share or 1.0)


def _shift(text, secs):
    """An ISO start moved on by some seconds, whatever follows its seconds (a fraction, Z) left on."""
    from datetime import datetime, timedelta
    try:
        return (datetime.fromisoformat(str(text)[:19]) + timedelta(seconds=secs)).strftime('%Y-%m-%dT%H:%M:%S') + str(text)[19:]
    except ValueError:
        return text


def clock(secs):
    secs = int(round(secs or 0))
    h, rem = divmod(secs, 3600)
    return f'{h}:{rem // 60:02d}:{rem % 60:02d}' if h else f'{rem // 60}:{rem % 60:02d}'


# ---------- cropping, and back ----------

def _row(db, act_id):
    return db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()


def _parsed(text):
    try:
        got = json.loads(text or '{}')
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _update(db, act_id, cols):
    if cols:
        db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in cols)}, updatedAt=datetime('now') WHERE id=?", [*cols.values(), act_id])


def _checked(db, act_id):
    r = db.execute("SELECT * FROM ActivityCheck WHERE activityId=? AND kind='climb'", [act_id]).fetchone()
    return dict(r) if r else None


def apply(db, act_id, start_s, end_s):
    """Crop an activity to start_s..end_s, seconds into its recording as it is now. The recording is kept for the undo, the history says what was cut,
    the checks look again and its best and segment efforts are worked out again. Raises CantCrop. Does not commit."""
    from services import checks, elevation
    row = _row(db, act_id)
    if not row:
        raise CantCrop('There is no such activity.')
    whole = _parsed(row['streams'])
    new, out, off, end = cut(row, whole, start_s, end_s)
    climb = _checked(db, act_id)
    ensure_schema(db)
    token = uuid.uuid4().hex
    was = {c: row[c] for c in FIGURES + START + WEATHER if c in row.keys()}
    db.execute('INSERT INTO ActivityCrop (id, activityId, points, rowJson, streams) VALUES (?, ?, ?, ?, ?)',
               [token, act_id, len(_data(out, 'time')), json.dumps({'row': was, 'climb': climb}), _streams.pack(whole)])
    if climb and climb['status'] not in checks.ANSWERED:       # it compared the whole recording: checked again as one never checked
        db.execute("DELETE FROM ActivityCheck WHERE activityId=? AND kind='climb'", [act_id])
        out.pop('altitudeGround', None)
    elif climb:
        _move_stretches(db, act_id, climb, whole, off, end)
    _update(db, act_id, new)
    _streams.save(db, act_id, out)
    if off:
        _move_start(db, act_id, row, _shift(row['startDateLocal'], off), _shift(row['startDate'], off))
    now = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    last = max(_data(whole, 'time')[-1], _num(row['elapsedTime']))
    parts = ([f'the first {clock(off)}'] if off else []) + ([f'the last {clock(last - end)}'] if last - end >= 0.5 else [])
    checks.record(db, act_id, KIND, 'Cropped: ' + ' and '.join(parts) + ' removed, with the recording kept', KIND,
                  before={c: row[c] for c in RECORDED}, after={c: now[c] for c in RECORDED}, stream_key='crop:' + token)
    _changed(db, act_id)
    if climb and climb['status'] not in checks.ANSWERED:
        elevation.queue_new(db, act_id)


def _move_stretches(db, act_id, climb, whole, off, end):
    """An answered climb check's stretches, metres along the track, moved to the cropped track; one cut off whole goes."""
    from services import checks
    detail = _parsed(climb['detail'])
    if not detail.get('stretches'):
        return
    along = [(x, d) for x, d in zip(_data(whole, 'time'), _data(whole, 'distance')) if d is not None and off <= x <= end]
    if not along:
        return
    a, b = along[0][1], along[-1][1]
    detail['stretches'] = [dict(s, start_m=round(max(s['start_m'], a) - a, 1), end_m=round(min(s['end_m'], b) - a, 1))
                           for s in detail['stretches'] if s['end_m'] > a and s['start_m'] < b]
    checks.save_detail(db, act_id, 'climb', detail)


def _changed(db, act_id):
    from services import checks
    checks.changed(db, act_id, {'track', 'heights', 'figures', 'start', 'body'}, derived=True, by=KIND)
    from services import nudge
    nudge.activities(db, db.execute('SELECT riderId FROM Activity WHERE id=?', [act_id]).fetchone()[0])


def _move_start(db, act_id, row, local, utc):
    """The start moved within the activity. The weather was looked up for the hour it started in, so it stays while that is the same."""
    from services.start_times import move_local
    kept = {c: row[c] for c in WEATHER if c in row.keys()}
    move_local(db, act_id, row['startDateLocal'], local, utc or None, row['timezone'])
    if str(row['startDateLocal'])[:13] == str(local)[:13]:
        _update(db, act_id, kept)


def _stands(db, change):
    """The ActivityCrop row of a history entry of this kind while the activity still has the streams the crop left, else None."""
    key = str(change['streamKey'] or '')
    try:
        r = db.execute('SELECT * FROM ActivityCrop WHERE id=? AND activityId=?', [key.removeprefix('crop:'), change['activityId']]).fetchone()
    except sqlite3.OperationalError:
        return None
    if not r or len(_data(_streams.load(db, change['activityId']), 'time')) != r['points']:
        return None
    return r


def undo(db, act_id, change):
    """Put the whole recording back, with the figures it had. False when it can't be any more. Does not commit."""
    from services import calorie_adjust, checks
    kept = _stands(db, change)
    now = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if not kept or not now:
        return False
    d = json.loads(kept['rowJson'])
    was = d['row']
    if was.get('caloriesRaw') is not None:                     # the adjustment in Settings may have changed since
        was['calories'] = calorie_adjust.apply(was['caloriesRaw'])
    if str(now['startDateLocal']) != str(was['startDateLocal']):
        _move_start(db, act_id, now, was['startDateLocal'], was['startDate'])
    by_hand = (now['weatherSource'] or '') in _WEATHER_BY_HAND
    if by_hand or not was.get('weatherSummary'):
        was = {c: v for c, v in was.items() if c not in WEATHER}
    _update(db, act_id, {c: v for c, v in was.items() if c in now.keys()})
    _streams.save(db, act_id, _streams.unpack(kept['streams']))
    if d.get('climb'):                                         # as it was found on the whole recording, an answer included
        c = dict(d['climb'], activityId=act_id)
        db.execute(f"INSERT OR REPLACE INTO ActivityCheck ({', '.join(c)}) VALUES ({', '.join('?' * len(c))})", list(c.values()))
    db.execute('DELETE FROM ActivityCrop WHERE id=?', [kept['id']])
    db.execute("UPDATE ActivityChange SET undoneAt=datetime('now') WHERE id=?", [change['id']])
    _changed(db, act_id)
    return True


# ---------- what the rest of Headwind asks ----------

def first(db, act_id):
    """The oldest crop that stands (the recording before any of them), or None."""
    try:
        return db.execute('SELECT * FROM ActivityCrop WHERE activityId=? ORDER BY croppedAt, rowid LIMIT 1', [act_id]).fetchone()
    except sqlite3.OperationalError:                           # a bare database with no such table yet
        return None


def later_crop(db, act_id, kind_name):
    """What the crop made after this kind's newest fix says, while both stand: the fix's undo would put back a part of the whole recording into
    the cropped one, so the crop goes first. None when there's none."""
    try:
        r = db.execute('''SELECT c.what FROM ActivityChange c WHERE c.activityId=? AND c.kind=? AND c.undoneAt IS NULL AND c.id >
                          (SELECT MAX(id) FROM ActivityChange WHERE activityId=c.activityId AND kind=? AND undoneAt IS NULL AND after IS NOT NULL)
                          ORDER BY c.id DESC LIMIT 1''', [act_id, KIND, kind_name]).fetchone()
    except sqlite3.OperationalError:
        return None
    return r['what'] if r else None


def as_recorded(db, row):
    """An activity's row with its figures, start and streams as recorded, before any crop here: what another recording of it is matched against
    (services/duplicates). The row itself when it was never cropped."""
    kept = first(db, row['id'])
    if not kept:
        return row
    was = json.loads(kept['rowJson'])['row']
    out = {**dict(row), **{c: v for c, v in was.items() if c in row.keys()}}
    if 'streams' in out:
        out['streams'] = _streams.unpack(kept['streams'])
    return out


def as_here(db, saved, act):
    """An import of an activity cropped here (`act`, as parsed) cut to the same window, so that it isn't offered as different, nor takes the crop's
    place when taken. The act as it is when nothing was cropped, or the window doesn't fall inside it (its clock is out, or it was cropped where it
    came from too)."""
    if not first(db, saved['id']):
        return act
    from services.duplicates import start_instant
    streams = _parsed(act.get('streams'))
    a, b = start_instant(act), start_instant(saved)
    t = _data(streams, 'time')
    if not a or not b or not t:
        return act
    off = (b - a).total_seconds()
    end = off + _num(saved['elapsedTime'])
    if off < -1 or end > max(t[-1], _num(act.get('elapsedTime'))) + 1:
        return act
    try:
        new, out, _, _ = cut(act, streams, off - 0.5, end + 0.5)
    except CantCrop:
        return act
    return {**{k: v for k, v in act.items() if k != 'autoFixes'}, **new, 'startDate': saved['startDate'], 'startDateLocal': saved['startDateLocal'],
            'streams': json.dumps(out)}


# ---------- the Crop page ----------

PAGE_POINTS = 4000


def page(row, streams, start=None, end=None, points=PAGE_POINTS):
    """What the Crop page draws (templates/crop.html, static/js/crop.js), and the apps' Crop screen (routes/api_v1.crop_screen): {t: seconds in, ll: [[lat, lng] or null] (null altogether without a track, or
    in a made-up world), d: metres along (the saved distance's measure), v: speed in m/s, hr, first, last (the recording's ends), start, end (the
    sliders to begin with), min_s (the least that can be kept), clock_s (the time of day it starts, in seconds)}, thinned to `points`."""
    from services.parser import _haversine
    from services.sports import is_virtual
    t = _data(streams, 'time')
    n = len(t)
    in_step = lambda key: _data(streams, key) if len(_data(streams, key)) == n else None
    ll = in_step('latlng')
    d = in_step('distance')
    if d is None and ll:
        d, acc = [0.0], 0.0
        for a, b in zip(ll, ll[1:]):
            acc += _haversine(a[0], a[1], b[0], b[1]) if a and b and None not in (a[0], b[0]) else 0
            d.append(acc)
    if d is not None:
        whole = _metres(streams, row['distance'], 0, n)[0]
        vals = [x for x in d if x is not None]
        length = vals[-1] - vals[0] if vals else 0
        share = _num(row['distance']) / length if length and whole and row['distance'] else 1.0
        d = [round((x - vals[0]) * share, 1) if x is not None else None for x in d]
    v = in_step('velocity_smooth')
    if v is None and d is not None:
        v = [0.0] + [(d[i] - d[i - 1]) / (t[i] - t[i - 1]) if t[i] > t[i - 1] and None not in (d[i], d[i - 1]) else 0.0 for i in range(1, n)]
    step = -(-n // points)
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    thin = lambda vals, nd: None if vals is None else [round(vals[i], nd) if vals[i] is not None else None for i in idx]
    first, last = t[0], t[-1]
    inside = lambda x, other: other if x is None or not first <= x <= last else x
    start, end = inside(start, first), inside(end, last)
    if end - start < MIN_S:
        start, end = first, last
    at = str(row['startDateLocal'] or '')[11:19]
    try:
        h, m, s = (int(x) for x in at.split(':'))
    except ValueError:
        h = m = s = 0
    return {'t': [t[i] for i in idx], 'd': thin(d, 1), 'v': thin(v, 2), 'hr': thin(in_step('heartrate'), 0),
            'll': None if not ll or is_virtual(row['sportType']) else
            [[round(ll[i][0], 6), round(ll[i][1], 6)] if ll[i] and ll[i][0] is not None else None for i in idx],
            'first': first, 'last': last, 'start': start, 'end': end, 'min_s': MIN_S, 'clock_s': h * 3600 + m * 60 + s}
