"""Training metrics: normalised power, the power curve, time in zones, the load of each activity, and fitness, fatigue and form.

Two halves, so that a change of FTP never has to read a stream again:

  ActivityLoad   what an activity's streams say, whatever the athlete's thresholds are: normalised power, the best average power for each of
                 CURVE_SECS, how long the heart rate was at each beat and the power in each WATT_STEP, and the best 20 minutes of a run. Made
                 once for each activity (fill), and dropped by a trigger when its streams change, as ActivityTrack is (services/tracks.py).
  rated()        the load of each activity, worked out when it is read from ActivityLoad and the thresholds that held on that day.

Load is on the scale of TSS: 100 is one hour at threshold. The best source there is, for each activity (SOURCES):
  power   hours x IF² x 100, IF = NP / FTP. Rides with a power meter, but not e-bikes: how much of their power is the rider's isn't known
  hr      Banister's TRIMP over the time at each heart rate, divided by that of one hour at threshold heart rate
  pace    hours x (speed / threshold pace)² x 100, for a run with no heart rate
  time    the athlete's own usual load an hour for that kind of activity (USUAL without one)

Thresholds (FTP, threshold and maximum heart rate, threshold run pace) are the athlete's own from the day they set them (TrainingThreshold), and
until then an estimate from the activities, which every page calls one.

Fitness (CTL) and fatigue (ATL) are the load's exponentially weighted averages over 42 and 7 days, and form (TSB) is yesterday's fitness less
yesterday's fatigue. All sports count together.

numpy does the sums over the streams, and is imported only there: loading it takes longer than most pages."""
import json
import logging
import math
from bisect import bisect_right
from datetime import date, timedelta
from statistics import median

from services import jobs, sports, tz
from services import streams as _streams

log = logging.getLogger(__name__)

VERSION = 1                       # how ActivityLoad is made: rows made another way are made again
JOB = 'training_load'
INLINE = 20                       # up to this many missing rows are made while the page waits; more are a job
CURVE_SECS = (5, 15, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200)
GAP_S = 10                        # a longer step between two points is a pause, not one long sample
NP_MIN_S = 300                    # normalised power says nothing about less than five minutes
WATT_STEP = 10
MAX_WATTS, MIN_HR, MAX_HR = 2500, 30, 230
FITNESS_DAYS, FATIGUE_DAYS = 42, 7
FTP_WINDOW, FTP_OF_20MIN = 90, 0.95
MAX_HR_WINDOW = 730
LTHR_RESERVE = 0.85               # threshold heart rate, as a share of the reserve between resting and maximum
RUN_MAX_MPS = 7.0                 # a 20 minute average faster than this is a GPS fault
BAD_POWER_IF, BAD_POWER_S = 1.3, 1800     # nobody holds 1.3 x FTP for half an hour: the meter was wrong
USUAL = {'ride': 45, 'run': 60, 'walk': 15, 'swim': 45, 'gym': 30, 'snow': 25, 'water': 25}   # load an hour
USUAL_OTHER = 30
SOURCES = {'power': 'power', 'hr': 'heart rate', 'pace': 'pace', 'time': 'the usual load for this sport'}

# kind: (name, unit, lowest, highest). Pace is kept in m/s.
THRESHOLDS = {
    'ftp':      ('FTP', 'W', 50, 600),
    'lthr':     ('Threshold heart rate', 'bpm', 80, 220),
    'max_hr':   ('Maximum heart rate', 'bpm', 100, 230),
    'run_pace': ('Threshold run pace', 'm/s', 1.0, 7.0),
}

# (name, from this share of the threshold)
POWER_ZONES = (('Recovery', 0), ('Endurance', 0.55), ('Tempo', 0.75), ('Threshold', 0.90), ('VO2 max', 1.05), ('Anaerobic', 1.20), ('Sprint', 1.50))
HR_ZONES = (('Recovery', 0), ('Endurance', 0.81), ('Tempo', 0.90), ('Threshold', 0.94), ('Maximum', 1.00))
PACE_ZONES = (('Recovery', 0), ('Endurance', 0.78), ('Tempo', 0.88), ('Threshold', 0.95), ('Interval', 1.03))
ZONES = {'power': POWER_ZONES, 'hr': HR_ZONES, 'pace': PACE_ZONES}


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityLoad (
        activityId TEXT PRIMARY KEY,
        version    INTEGER NOT NULL,
        np         REAL,                    -- normalised power, W
        watts      REAL,                    -- average power over the time it was recorded, W
        wattSecs   INTEGER,                 -- that time, without pauses
        curve      TEXT,                    -- JSON {seconds: best average W}
        wattHist   TEXT,                    -- JSON {W, rounded down to WATT_STEP: seconds}
        hrHist     TEXT,                    -- JSON {bpm: seconds}
        run20      REAL                     -- a run's best 20 minutes, m/s
    )''')
    db.execute('DELETE FROM ActivityLoad WHERE version IS NOT ?', [VERSION])
    db.execute('''CREATE TABLE IF NOT EXISTS TrainingThreshold (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        riderId  INTEGER NOT NULL REFERENCES Rider(id),
        kind     TEXT NOT NULL,             -- a key of THRESHOLDS
        fromDate TEXT NOT NULL,             -- it holds from this day to the next one set
        value    REAL NOT NULL,
        UNIQUE(riderId, kind, fromDate)
    )''')
    for name, when, row in (('insert', 'INSERT ON Activity', 'NEW.id'), ('id', 'UPDATE OF id ON Activity', 'OLD.id'),
                            ('delete', 'DELETE ON Activity', 'OLD.id'), ('streams_insert', 'INSERT ON ActivityStream', 'NEW.activityId'),
                            ('streams_update', 'UPDATE ON ActivityStream', 'NEW.activityId'),
                            ('streams_delete', 'DELETE ON ActivityStream', 'OLD.activityId')):
        db.execute(f'CREATE TRIGGER IF NOT EXISTS ActivityLoad_{name} AFTER {when} BEGIN DELETE FROM ActivityLoad WHERE activityId = {row}; END')


# ── What the streams say ────────────────────────────────────────────────────

def _stream(streams, key, n):
    data = (streams.get(key) or {}).get('data') or []
    return data if len(data) == n else None


def _seconds(np, t, values):
    """values as one each second: (the time recorded, with pauses left out; the same with the pauses as zeros). Each sample holds until the
    next, for up to GAP_S."""
    step = np.maximum(np.diff(t, append=t[-1] + 1), 0).astype(int)
    held = np.minimum(step, GAP_S)
    held[step > GAP_S] = 1
    pause = step - held
    whole = np.repeat(np.column_stack([values, np.zeros(len(values))]).ravel(), np.column_stack([held, pause]).ravel())
    return np.repeat(values, held), whole


def _best_mean(np, values, secs):
    if len(values) < secs:
        return None
    total = np.concatenate([[0.0], np.cumsum(values)])
    return float((total[secs:] - total[:-secs]).max() / secs)


def summarise(streams, sport):
    """The row of ActivityLoad for one activity's parsed streams, as a dict. Every value None when there is nothing to say."""
    out = dict.fromkeys(('np', 'watts', 'wattSecs', 'curve', 'wattHist', 'hrHist', 'run20'))
    t = (streams.get('time') or {}).get('data') or []
    if len(t) < 2 or any(x is None for x in t) or t[-1] - t[0] > 7 * 86400:
        return out
    import numpy as np
    t = np.asarray(t, dtype=float)
    number = lambda data: np.nan_to_num(np.asarray([x if isinstance(x, (int, float)) else 0 for x in data], dtype=float))

    hr = _stream(streams, 'heartrate', len(t))
    if hr is not None:
        beats, _ = _seconds(np, t, number(hr))
        beats = beats[(beats >= MIN_HR) & (beats <= MAX_HR)].astype(int)
        if len(beats):
            counts = np.bincount(beats)
            out['hrHist'] = {int(b): int(counts[b]) for b in np.nonzero(counts)[0]}

    watts = _stream(streams, 'watts', len(t))
    if watts is not None:
        w = number(watts)
        w[(w < 0) | (w > MAX_WATTS)] = 0                       # a spike of the meter
        moving, whole = _seconds(np, t, w)
        known, _ = _seconds(np, t, np.asarray([x is not None for x in watts], dtype=float))
        moving = moving[known > 0]                             # a meter that dropped out says nothing: not 0 W
        if moving.any():
            out['watts'], out['wattSecs'] = round(float(moving.mean()), 1), len(moving)
            best = {s: _best_mean(np, whole, s) for s in CURVE_SECS}
            out['curve'] = {s: round(v) for s, v in best.items() if v}
            counts = np.bincount((moving // WATT_STEP).astype(int))
            out['wattHist'] = {int(b) * WATT_STEP: int(counts[b]) for b in np.nonzero(counts)[0]}
            if len(moving) >= NP_MIN_S:
                rolling = np.convolve(moving, np.ones(30) / 30, 'valid')
                out['np'] = round(float((rolling ** 4).mean() ** 0.25), 1)

    if sports.family(sport) == 'run':
        dist = _stream(streams, 'distance', len(t))
        if dist is not None:
            d = np.maximum.accumulate(number(dist))
            grid = np.arange(t[0], t[-1] + 1)
            if len(grid) > 1200:
                along = np.interp(grid, t, d)
                mps = float((along[1200:] - along[:-1200]).max() / 1200)
                out['run20'] = round(mps, 3) if 0 < mps <= RUN_MAX_MPS else None
    return out


_MISSING = 'FROM Activity a WHERE a.riderId IS ? AND NOT EXISTS (SELECT 1 FROM ActivityLoad l WHERE l.activityId = a.id)'
_JSON = ('curve', 'wattHist', 'hrHist')


def missing(db, rider_id):
    return db.execute(f'SELECT COUNT(*) {_MISSING}', [rider_id]).fetchone()[0]


def fill(db, rider_id, on_batch=None):
    """Make the missing rows of the athlete's activities, the newest first. Commits after each batch. Returns how many it made."""
    ids = [r[0] for r in db.execute(f'SELECT a.id {_MISSING} ORDER BY a.startDateLocal DESC', [rider_id])]
    for at in range(0, len(ids), 50):
        batch = ids[at:at + 50]
        rows = []
        for r in db.execute(f"SELECT a.id, a.sportType, s.data FROM Activity a LEFT JOIN ActivityStream s ON s.activityId = a.id "
                            f"WHERE a.id IN ({','.join('?' * len(batch))})", batch).fetchall():
            try:
                parsed = json.loads(_streams.unpack(r[2]) or '{}')
                s = summarise(parsed if isinstance(parsed, dict) else {}, r[1])
            except Exception:
                log.warning('Training load: the streams of %s could not be read', r[0], exc_info=True)
                s = summarise({}, r[1])
            rows.append([r[0], VERSION, s['np'], s['watts'], s['wattSecs'], *(json.dumps(s[k]) if s[k] else None for k in _JSON), s['run20']])
        db.executemany('INSERT OR REPLACE INTO ActivityLoad (activityId, version, np, watts, wattSecs, curve, wattHist, hrHist, run20) '
                       'VALUES (?,?,?,?,?,?,?,?,?)', rows)
        db.commit()
        if on_batch:
            on_batch(at + len(batch), len(ids))
    return len(ids)


def ready(db, rider_id):
    """Whether every activity has its row, making the few that a sync left missing. With many to make (the first time, after an import) it
    queues them for the worker and says no: a page then shows that Headwind still calculates."""
    n = missing(db, rider_id)
    if n > INLINE:
        jobs.enqueue(db, JOB, {'riderId': rider_id})
        return False
    if n:
        fill(db, rider_id)
    return True


@jobs.handler(JOB)
def _job(job):
    from database import get_db
    db = get_db()
    fill(db, job['args']['riderId'], on_batch=lambda done, total: jobs.progress(db, job['id'], done=done, total=total))


# ── Thresholds ──────────────────────────────────────────────────────────────

def set_threshold(db, rider_id, kind, value, from_date):
    """Keep a threshold from a day on. ValueError, in words for the page, when it can't be one. Does not commit."""
    if kind not in THRESHOLDS:
        raise ValueError('Headwind does not know this threshold.')
    name, unit, lo, hi = THRESHOLDS[kind]
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be a number.') from None
    if not lo <= value <= hi:                               # NaN is refused here too
        raise ValueError(f'{name} is not in the permitted range.' if kind == 'run_pace' else f'{name} must be from {lo} to {hi} {unit}.')
    try:
        day = date.fromisoformat(str(from_date))
    except ValueError:
        raise ValueError('The date is not correct.') from None
    if day > tz.today():
        raise ValueError('The date must not be in the future.')
    db.execute('INSERT INTO TrainingThreshold (riderId, kind, fromDate, value) VALUES (?,?,?,?) '
               'ON CONFLICT(riderId, kind, fromDate) DO UPDATE SET value=excluded.value', [rider_id, kind, day.isoformat(), value])


def delete_threshold(db, rider_id, tid):
    """Does not commit."""
    db.execute('DELETE FROM TrainingThreshold WHERE id=? AND riderId=?', [tid, rider_id])


def _resting_hr(db, rider_id):
    """The athlete's usual resting heart rate: the middle one of the last 90 days that Garmin or Apple Health gave, else 60."""
    since = (tz.today() - timedelta(days=90)).isoformat()
    rows = [r[0] for r in db.execute('SELECT restingHR FROM GarminDaily WHERE date>=? AND restingHR>0', [since])] or [
        r[0] for r in db.execute("SELECT value FROM BodyMetric WHERE riderId=? AND metric='resting_hr_apple' AND logDate>=?", [rider_id, since])]
    return median(rows) if rows else 60


def _held_hr(hist, secs=30):
    """The highest heart rate the activity reached for `secs` in all, so a few seconds of a bad reading don't set it."""
    total = 0
    for bpm in sorted(hist, reverse=True):
        total += hist[bpm]
        if total >= secs:
            return bpm
    return None


class Thresholds:
    """The athlete's thresholds on any day: on(kind, day) -> (value, 'set' or 'estimate'), or (None, None)."""

    def __init__(self, db, rider_id, rows):
        self.set = {}
        for r in db.execute('SELECT kind, fromDate, value FROM TrainingThreshold WHERE riderId=? ORDER BY fromDate', [rider_id]):
            self.set.setdefault(r[0], []).append((r[1], r[2]))
        self.rest = _resting_hr(db, rider_id)
        self._power = [(r['day'], r['curve'][1200]) for r in rows if r['curve'].get(1200)]
        self._runs = [(r['day'], r['run20']) for r in rows if r['run20']]
        self._beats = [(r['day'], b) for r in rows if r['hrHist'] and (b := _held_hr(r['hrHist']))]
        s = db.execute('SELECT birthDate, birthYear FROM Settings WHERE id=1').fetchone()
        year = int(str(s[0])[:4]) if s and s[0] else (s[1] if s else None)
        self._by_age = (lambda day: 208 - 0.7 * (int(day[:4]) - year)) if year else (lambda day: None)
        self._memo = {}

    def on(self, kind, day):
        mine = self.set.get(kind)
        if mine:
            i = bisect_right(mine, (day, math.inf)) - 1
            if i >= 0:
                return mine[i][1], 'set'
        if (kind, day) not in self._memo:
            self._memo[kind, day] = self._estimate(kind, day)
        v = self._memo[kind, day]
        if v and not THRESHOLDS[kind][2] <= v <= THRESHOLDS[kind][3]:
            v = None                                    # a run at 0.01 m/s, or 30 W for 20 minutes: a bad recording, or no effort at all
        return (v, 'estimate') if v else (None, None)

    @staticmethod
    def _window(rows, day, days):
        """The values of the `days` days to day, else the latest one before them, else none."""
        since = (date.fromisoformat(day) - timedelta(days=days)).isoformat()
        i = bisect_right(rows, (day, math.inf))         # rows are (day, value), the oldest first
        j = bisect_right(rows, (since, math.inf))
        return [v for _, v in rows[j:i]] or [v for _, v in rows[i - 1:i]]

    def _estimate(self, kind, day):
        if kind == 'ftp':
            best = self._window(self._power, day, FTP_WINDOW)
            return round(max(best) * FTP_OF_20MIN) if best else None
        if kind == 'run_pace':
            best = self._window(self._runs, day, FTP_WINDOW)
            return round(max(best) * FTP_OF_20MIN, 3) if best else None
        if kind == 'max_hr':
            seen = sorted(self._window(self._beats, day, MAX_HR_WINDOW), reverse=True)
            top = seen[min(2, len(seen) - 1)] if seen else None      # the third highest: one activity with a bad sensor doesn't set it
            age = self._by_age(day)
            return round(max(top or 0, age or 0)) or None            # someone who never went hard has a higher one than was seen
        if kind == 'lthr':
            top, _ = self.on('max_hr', day)
            return round(self.rest + LTHR_RESERVE * (top - self.rest)) if top else None
        raise KeyError(kind)


# ── Load ────────────────────────────────────────────────────────────────────

def _trimp_rate(bpm, rest, top, female):
    x = min(max((bpm - rest) / (top - rest), 0), 1)
    return x * math.exp((1.67 if female else 1.92) * x)


def _hr_load(hist, rest, top, lthr, female):
    """(load, seconds with a heart rate): each second's TRIMP, on the scale where an hour at threshold is 100."""
    at_threshold = _trimp_rate(lthr, rest, top, female)
    return sum(s * _trimp_rate(b, rest, top, female) for b, s in hist.items()) / (3600 * at_threshold) * 100, sum(hist.values())


def _rows(db, rider_id, until=None):
    out = []
    for r in db.execute(f'''SELECT a.id, a.name, date(a.startDateLocal) AS day, a.sportType AS sport, a.movingTime, a.elapsedTime, a.distance,
                                   a.averageHeartrate, b.kind AS bikeKind, l.np, l.watts, l.wattSecs, l.curve, l.hrHist, l.run20
                            FROM Activity a LEFT JOIN ActivityLoad l ON l.activityId = a.id LEFT JOIN Bike b ON b.id = a.bikeId
                            WHERE a.riderId IS ? AND a.startDateLocal IS NOT NULL {'AND date(a.startDateLocal) <= ?' if until else ''}
                            ORDER BY day, a.startDateLocal''', [rider_id] + ([until] if until else [])):
        d = dict(r)
        if not d['day']:
            continue
        for k in ('curve', 'hrHist'):
            d[k] = {int(a): b for a, b in json.loads(d[k]).items()} if d[k] else {}
        d['metered'] = sports.segment_class(d['sport'], d['bikeKind']) == 'bike' or (sports.is_ride(d['sport']) and sports.is_virtual(d['sport']))
        best20 = d['curve'].get(1200)
        if best20 and d['np'] and d['wattSecs'] >= BAD_POWER_S and d['np'] > BAD_POWER_IF * best20 * FTP_OF_20MIN:
            d['metered'] = False                     # against its own best 20 minutes, whatever the FTP is
        if not d['metered']:
            d['curve'] = {}
        out.append(d)
    return out


def rated(db, rider_id, until=None):
    """(activities, Thresholds): each of the athlete's activities, the oldest first, with its `load`, the `source` of that (SOURCES), and for
    one by power its intensity factor `if`. `metered`: its power is
    the rider's own and can be right, so it counts for the curve and the FTP. 3,500 activities take about a tenth of a second."""
    rows = _rows(db, rider_id, until)
    th = Thresholds(db, rider_id, rows)
    s = db.execute('SELECT sex FROM Settings WHERE id=1').fetchone()
    female = bool(s and s[0] == 'female')
    known = {}                                       # family -> loads an hour, for the ones with neither power nor heart rate
    for r in rows:
        r['load'] = r['source'] = r['if'] = None
        fam, day = sports.family(r['sport']), r['day']
        secs = r['movingTime'] or r['elapsedTime'] or 0
        if r['np'] and r['metered']:
            ftp, _ = th.on('ftp', day)
            if ftp:
                r['if'] = r['np'] / ftp
                r['load'], r['source'] = r['wattSecs'] / 3600 * r['if'] ** 2 * 100, 'power'
        top, _ = th.on('max_hr', day)
        lthr, _ = th.on('lthr', day)
        if r['load'] is None and top and lthr and th.rest < lthr <= top:
            hist = r['hrHist'] or ({round(r['averageHeartrate']): secs} if r['averageHeartrate'] and secs else {})
            if hist:
                load, seen = _hr_load(hist, th.rest, top, lthr, female)
                if seen >= secs / 3:                 # less of it than that says little about the rest
                    r['load'], r['source'] = load * max(1, secs / seen), 'hr'
        if r['load'] is None and fam == 'run' and secs and r['distance']:
            pace, _ = th.on('run_pace', day)
            mps = r['distance'] / secs
            if pace and mps <= RUN_MAX_MPS:
                r['load'], r['source'] = secs / 3600 * (mps / pace) ** 2 * 100, 'pace'
        if r['load'] is not None and secs >= 600:
            known.setdefault(fam, []).append(r['load'] / secs * 3600)
    usual = {f: median(v) for f, v in known.items() if len(v) >= 5}
    for r in rows:
        if r['load'] is None:
            fam = sports.family(r['sport'])
            secs = min(r['movingTime'] or r['elapsedTime'] or 0, 24 * 3600)
            r['load'], r['source'] = secs / 3600 * usual.get(fam, USUAL.get(fam, USUAL_OTHER)), 'time'
    return rows, th


def form_series(rows, until=None):
    """[{date, load, fitness, fatigue, form}] for each day from the first activity to until (today): form is what the day started with, from the
    day before."""
    if not rows:
        return []
    until = until or tz.today()
    by_day = {}
    for r in rows:
        by_day[r['day']] = by_day.get(r['day'], 0) + r['load']
    d, out, fit, tired = date.fromisoformat(rows[0]['day']), [], 0.0, 0.0
    up, down = 1 - math.exp(-1 / FITNESS_DAYS), 1 - math.exp(-1 / FATIGUE_DAYS)
    while d <= until:
        load, form = by_day.get(d.isoformat(), 0), fit - tired
        fit += (load - fit) * up
        tired += (load - tired) * down
        out.append({'date': d.isoformat(), 'load': round(load, 1), 'fitness': round(fit, 1), 'fatigue': round(tired, 1), 'form': round(form, 1)})
        d += timedelta(days=1)
    return out


def form_words(day):
    """What a day of form_series says, in a few words. Form is judged against fitness: 20 under is much for a beginner and little for a racer."""
    if day['fitness'] < 5:
        return 'Not sufficient training to show your form yet'
    share = day['form'] / day['fitness']
    if share < -0.35:
        return 'Very tired: your load is much higher than usual'
    if share < -0.10:
        return 'Your fitness increases: your load is higher than usual'
    if share <= 0.10:
        return 'Your load is steady'
    if share <= 0.30:
        return 'Fresh: ready for a difficult day or an event'
    return 'Very fresh: your fitness decreases'


# ── Zones and the curve ─────────────────────────────────────────────────────

def zone_ranges(metric, threshold):
    """[(name, from, to)] in the threshold's unit, the last one open (None)."""
    edges = [(name, share * threshold) for name, share in ZONES[metric]]
    return [(name, lo, edges[i + 1][1] if i + 1 < len(edges) else None) for i, (name, lo) in enumerate(edges)]


def time_in_zones(hist, metric, threshold):
    """[{name, from, to, secs, pct}] from a histogram {value: seconds}."""
    total = sum(hist.values())
    out = []
    for name, lo, hi in zone_ranges(metric, threshold):
        secs = sum(s for v, s in hist.items() if v >= lo and (hi is None or v < hi))
        out.append({'name': name, 'from': math.ceil(lo), 'to': math.ceil(hi) - 1 if hi else None, 'secs': secs,
                    'pct': round(100 * secs / total) if total else 0})
    return out


def power_curve(rows, since=None):
    """[{secs, watts, id, day, name}]: the best average power for each time, from the rides on or after `since`. E-bikes don't count."""
    out = []
    for secs in CURVE_SECS:
        best = max((r for r in rows if r['curve'].get(secs) and (not since or r['day'] >= since)), key=lambda r: r['curve'][secs], default=None)
        if best:
            out.append({'secs': secs, 'watts': best['curve'][secs], 'id': best['id'], 'day': best['day'], 'name': best['name']})
    return out


def for_activity(db, activity):
    """What an activity's page shows: {load, source, np, if, ftp, power_zones, hr_zones, estimated}, {'pending': True} while the rows are still
    being made, or None when there's nothing to show."""
    if activity['riderId'] is None:
        return None
    if not ready(db, activity['riderId']):
        return {'pending': True}
    day = str(activity['startDateLocal'] or '')[:10]
    rows, th = rated(db, activity['riderId'], until=day or None)
    r = next((x for x in rows if x['id'] == activity['id']), None)
    if not r or not r['load']:
        return None
    hist = db.execute('SELECT wattHist FROM ActivityLoad WHERE activityId=?', [r['id']]).fetchone()
    watts = {int(k) + WATT_STEP / 2: v for k, v in json.loads(hist[0]).items()} if hist and hist[0] else {}
    ftp, ftp_from = th.on('ftp', day)
    lthr, hr_from = th.on('lthr', day)
    by_power = bool(watts and ftp and r['metered'])
    return {'load': round(r['load']), 'source': r['source'], 'source_label': SOURCES[r['source']], 'np': round(r['np']) if r['np'] and r['metered'] else None,
            'if': round(r['if'], 2) if r['if'] else None, 'ftp': ftp if by_power else None, 'lthr': lthr if r['hrHist'] else None,
            'power_zones': time_in_zones(watts, 'power', ftp) if by_power else [],
            'hr_zones': time_in_zones(r['hrHist'], 'hr', lthr) if r['hrHist'] and lthr else [],
            'estimated': (by_power and ftp_from == 'estimate') or bool(r['hrHist'] and hr_from == 'estimate')}


def coach_lines(db, activity):
    """The training load for the AI coach's prompt, or ''. In the worker as well, so it makes the rows it needs."""
    rid = activity['riderId']
    if rid is None or missing(db, rid) > INLINE:
        return ''
    fill(db, rid)
    day = str(activity['startDateLocal'] or '')[:10]
    rows, th = rated(db, rid, until=day)
    r = next((x for x in rows if x['id'] == str(activity['id'])), None)
    if not r:
        return ''
    now = form_series(rows, date.fromisoformat(day))[-1]
    out = [f"Training load (100 = one hour at threshold): this activity {r['load']:.0f}, from {SOURCES[r['source']]}"
           + (f"; normalised power {r['np']:.0f} W, intensity factor {r['if']:.2f}" if r['if'] else '')]
    ftp, how = th.on('ftp', day)
    if ftp and r['if']:
        out.append(f"  FTP {ftp:.0f} W ({'set by the athlete' if how == 'set' else 'an estimate from their best 20 minutes'})")
    out.append(f"  Fitness {now['fitness']:.0f}, fatigue {now['fatigue']:.0f}, form before it {now['form']:+.0f}: {form_words(now)}")
    return '\n'.join(out)
