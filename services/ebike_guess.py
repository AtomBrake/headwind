"""A ride whose rider did less work than the ride took: something else, a motor, did the rest. An e-bike's own app and a bike computer paired
with one write the rider's power at the pedals, but the file says no more than "cycling", so the ride was saved as a pedal ride. No rider can
climb a hill with less power than the hill takes, so the power answers what the speed and the climb alone can't (an e-bike in a low mode is
as slow as a tired rider, and a lift is quicker than either).

share() compares the two over each minute the rider was pedalling: the power at the pedals, and the least the minute could have taken (the
climb, the tyres and the air, with figures at the low end for each, so that a tailwind or a wheel to follow doesn't look like a motor). Power
that Strava or Headwind estimates comes from the same sum, so it never comes out short. A minute with hardly any power (coasting over a rise, a
chairlift, a power meter that dropped out) isn't counted.

Checked on two athletes' real activities (2026-12-26). Of 190 outdoor pedal rides with a power meter, none came under LIMIT (the lowest 0.9,
half over 1.5), nor with a weight 15 kg too high. Of 349 file imports of an athlete with an e-bike, half came under 0.61, and 293 under LIMIT.
Only a ride with measured power is judged. Tried and left out: the heart rate for the climbing done (it found a third of one athlete's e-bike
rides, with no other athlete's to check it on), and the pace of activities whose file does name a sport (all it found was slow, steep mountain
biking and fast 5 km runs, saved as what they were).

It is the power's evidence for the sport check (services/checks/sport.py): asked in the To check card, and nothing changes until the athlete
answers. Rides only: no other sport has a motor to tell apart. New rides are looked at as they are added (note); those already here, in
the worker (queue)."""
import logging

from services import jobs, tasks
from services import streams as _streams

log = logging.getLogger(__name__)

JOB = 'ebike_guess'
VERSION = 1                 # raise it to look at every ride again
LIMIT = 0.8                 # the rider did less than this share of the least the ride took: ask
WINDOW_S = 60
MIN_SECS = 180              # less pedalling than this to go on: no verdict
MIN_WATTS = 20              # a minute below this wasn't pedalled
MIN_MPS = 2                 # nor one slower than this ridden (a push up the steps)
MAX_MPS = 20                # nor one quicker: a jump in the distance, or the drive home
BIKE_KG = 10                # light for any bike, and very light for an e-bike
_G, _CRR, _CDA, _AIR = 9.81, 0.005, 0.35, 1.2       # a road tyre on tarmac, a rider down on the drops
_BATCH = 50


def share(streams, kg):
    """The rider's power as a share of the least the ride took, over the minutes pedalled, or None without enough measured power to say.
    streams: the activity's, parsed; kg: the rider's weight."""
    import numpy as np

    def column(name):
        data = (streams.get(name) or {}).get('data') or []
        return np.array([x if isinstance(x, (int, float)) else np.nan for x in data], float)
    t, d, h, w = (column(k) for k in ('time', 'distance', 'altitude', 'watts'))
    if len(t) < 3 or not len(t) == len(d) == len(h) == len(w):
        return None
    ok = np.isfinite(t) & np.isfinite(d) & np.isfinite(h)
    t, d, h, w = t[ok], d[ok], h[ok], np.nan_to_num(w[ok])
    if len(t) < 3:
        return None
    ok = np.concatenate([[True], np.diff(t) > 0])
    t, d, h, w = t[ok], d[ok], h[ok], w[ok]
    sums = np.concatenate([[0], np.cumsum(h)])          # the altitude over 15 s: a barometer's steps aren't climbs
    lo, hi = np.searchsorted(t, t - 7), np.searchsorted(t, t + 7, side='right')
    h = (sums[hi] - sums[lo]) / (hi - lo)
    work = np.concatenate([[0], np.cumsum(w[1:] * np.diff(t))])
    gaps = np.concatenate([[0], np.cumsum(np.diff(t) > 10)])
    kg, need, did, secs, i = kg + BIKE_KG, 0.0, 0.0, 0.0, 0
    while i < len(t):
        j = int(np.searchsorted(t, t[i] + WINDOW_S))
        if j >= len(t):
            break
        dt, a, i = t[j] - t[i], i, j
        if gaps[j] != gaps[a]:                          # paused, or the recording stopped
            continue
        mps, watts = (d[j] - d[a]) / dt, (work[j] - work[a]) / dt
        least = kg * _G * ((h[j] - h[a]) / dt + _CRR * mps) + 0.5 * _AIR * _CDA * mps ** 3
        if MIN_MPS < mps < MAX_MPS and watts >= MIN_WATTS and least > 0:
            need, did, secs = need + least * dt, did + watts * dt, secs + dt
    return float(did / need) if secs >= MIN_SECS else None


def _pedal(sport):
    """An outdoor ride not known as an e-bike's."""
    from services.sports import is_ebike, is_ride, is_virtual
    return is_ride(sport) and not is_ebike(sport) and not is_virtual(sport)


def ensure_schema(db):
    """Which rides have been looked at, so each is read once, however it came in. Its row goes with the activity, and when its streams change
    (a crop, a new import), so it is looked at again. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS EbikeGuess (    -- the rides with power looked at for a motor's help (services/ebike_guess.py)
        activityId TEXT PRIMARY KEY,
        version    INTEGER NOT NULL,                 -- VERSION when it was looked at
        share      REAL                              -- the rider's power as a share of the least the ride took; NULL: too little to say
    )''')
    db.execute('CREATE TRIGGER IF NOT EXISTS EbikeGuess_gone AFTER DELETE ON Activity BEGIN DELETE FROM EbikeGuess WHERE activityId = OLD.id; END')
    db.execute('CREATE TRIGGER IF NOT EXISTS EbikeGuess_renamed AFTER UPDATE OF id ON Activity WHEN NEW.id IS NOT OLD.id '
               'BEGIN UPDATE EbikeGuess SET activityId = NEW.id WHERE activityId = OLD.id; END')
    db.execute('CREATE TRIGGER IF NOT EXISTS EbikeGuess_stale AFTER UPDATE OF data ON ActivityStream WHEN NEW.data IS NOT OLD.data '
               'BEGIN DELETE FROM EbikeGuess WHERE activityId = NEW.activityId; END')


def _look(db, act_id, kg=None):
    """Look at one ride, and ask about it when its rider did too little of the work. Does not commit. True when it asks."""
    from services.checks import sport as check
    from services.convert import _kg
    from services.sports import canonical
    a = db.execute('SELECT sportType, riderId, averageWatts FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a or not a['averageWatts'] or not _pedal(a['sportType']):
        return False
    s = share(_streams.load(db, act_id), _kg(a['riderId']) if kg is None else kg)
    db.execute('INSERT OR REPLACE INTO EbikeGuess (activityId, version, share) VALUES (?, ?, ?)', [act_id, VERSION, s])
    if s is None or s >= LIMIT:
        return False
    return check.note_power(db, act_id, 'EMountainBikeRide' if canonical(a['sportType'] or '') == 'MountainBikeRide' else 'EBikeRide', round(s, 2))


def note(db, act_id):
    """A ride just added (services/ingest.after_ride_added, an upload): ask about it when its power says e-bike. Never a friend's
    (checks/sport._add). Does not commit. True when it asks."""
    return _look(db, act_id)


# ---------- the rides already here ----------

def waiting(db):
    """[(id, rider id)] of the athletes' own pedal rides with power not looked at yet, newest first."""
    from services.friend_rides import FRIEND_RIDERS_SQL
    return [(r['id'], r['riderId']) for r in
            db.execute(f'''SELECT a.id, a.riderId, a.sportType FROM Activity a LEFT JOIN EbikeGuess g ON g.activityId = a.id AND g.version = ?
                           WHERE a.averageWatts > 0 AND g.activityId IS NULL AND a.riderId NOT IN ({FRIEND_RIDERS_SQL})
                           ORDER BY a.startDateLocal DESC''', [VERSION]) if _pedal(r['sportType'])]


def queue(db):
    """Queue the look at the rides not looked at yet, for the worker: at every start (database._every_start), and by the worker as it starts,
    since a job the last one was stopped in counts as over then. The first time that is every ride with power. Commits."""
    return jobs.enqueue(db, JOB) if waiting(db) else None


def fill(db, on_batch=None):
    """Look at every ride waiting(), a batch at a time. Stopped partway, the rest wait for the next start. Commits. Returns how many it asks
    about."""
    from services.convert import _kg
    rides, n = waiting(db), 0
    kg = {rider: _kg(rider) for rider in {r for _, r in rides}}
    for i in range(0, len(rides), _BATCH):
        n += sum(_look(db, act_id, kg[rider]) for act_id, rider in rides[i:i + _BATCH])
        if on_batch:
            on_batch(min(i + _BATCH, len(rides)), len(rides))
        db.commit()
    return n


@jobs.handler(JOB)
def _job(job):
    from database import get_db
    db = get_db()
    with tasks.run(db, JOB, 'Look for e-bike rides saved as rides') as t:
        n = fill(db, on_batch=lambda done, total: tasks.progress(db, t.id, done, total))
        t.result = f"{n:,} ride{'' if n == 1 else 's'} to check"
    if n:
        tasks.record(db, 'startup:ebike_guess', 'Rides that are possibly e-bike rides',
                     f"In {n:,} ride{'' if n == 1 else 's'}, the power at the pedals was too low for the speed and the climb. Thus a motor "
                     'possibly helped. Headwind did not change anything. Answer the question in To check, on the dashboard or on the page of '
                     f"{'the ride' if n == 1 else 'each ride'}.")
        db.commit()
