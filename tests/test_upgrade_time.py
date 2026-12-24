"""The work an update does over every activity, and that making it quick changes no answer: the best-time search and the speed-sensor check
against the plain way of doing each, step 49's findings used by the repair after it, and the best times worked out again in the worker while
pages are open (services/best_times_redo), through a change, a stop and a restored backup."""
import json
import random
import threading

import pytest

import app as app_module
import config
import database
from services import best_efforts, best_times_redo, jobs, sensor_distance, sport_records, streams
from services.best_efforts import AHEAD_M, _dist_from_latlng, _haversine
from services.checks import auto

M_PER_DEG = 111_195.0


# ---------- the plain way ----------
def _plain_series(s, ceiling):
    """effort_series with the GPS measured at every point, as it was written first."""
    t, d, ll = ((s.get(k) or {}).get('data') or [] for k in ('time', 'distance', 'latlng'))
    gps_ok = len(ll) == len(t) and all(p and p[0] is not None and p[1] is not None for p in ll)
    if not d and gps_ok and t:
        d, gps_ok = _dist_from_latlng(ll), False
    if not d or not t or len(d) != len(t) or len(d) < 2:
        return None, None
    out, last, gps = [0.0] * len(d), 0, 0.0
    for i in range(1, len(d)):
        if gps_ok:
            gps += _haversine(ll[i - 1][0], ll[i - 1][1], ll[i][0], ll[i][1])
        if (d[i] is None or d[i] == d[last]) and i < len(d) - 1:
            continue
        step, dt = (d[i] or 0) - (d[last] or 0), t[i] - t[last]
        if gps_ok and step > gps * 1.5 + AHEAD_M:
            step = gps
        if step < 0 or dt <= 0 or step / dt > ceiling:
            step = 0.0
        for k in range(last + 1, i + 1):
            out[k] = out[last] + step * (t[k] - t[last]) / dt if dt > 0 else out[last]
        last, gps = i, 0.0
    return out, t


def _plain_fastest(d, t, target):
    if d[-1] - d[0] < target:
        return None
    best, lo = None, 0
    for hi in range(1, len(d)):
        while lo + 1 < hi and d[hi] - d[lo + 1] >= target:
            lo += 1
        if d[hi] - d[lo] >= target:
            e = t[hi] - t[lo]
            if e > 0 and (best is None or e < best):
                best = e
    return best


def _recording(r):
    """A random one, with what goes wrong in real ones: stops, gaps, a distance written now and then or missing in places, a GPS jump, a speed
    sensor gone wrong, a clock that stands still or goes back."""
    n, every, speed = r.randint(2, 900), r.choice((1, 1, 1, 7, 30)), r.uniform(1, 14)
    t, d, ll, now, dist, at = [], [], [], 0, 0.0, 50.0
    fault = r.randrange(n) if r.random() < 0.4 else None
    for i in range(n):
        now += r.choice((1, 1, 1, 1, 2, 5)) if r.random() < 0.99 else r.randint(20, 600)
        if r.random() < 0.002:
            now -= r.randint(1, 3)
        go = 0 if r.random() < 0.05 else speed * r.uniform(0.5, 1.5)
        at += go / M_PER_DEG + (r.uniform(0.001, 0.02) if r.random() < 0.003 else 0)
        dist += go + (40 if fault is not None and fault <= i < fault + 60 else 0)
        t.append(now)
        d.append(dist if i % every == 0 or not d else d[-1])
        ll.append([at, -3.5])
    if r.random() < 0.2:
        for _ in range(3):
            d[r.randrange(n)] = None
    if r.random() < 0.1:
        ll[r.randrange(n)] = [None, None]
    out = {'time': {'data': t}, 'latlng': {'data': ll}, 'distance': {'data': d}, 'heartrate': {'data': [120] * n}}
    if r.random() < 0.15:
        del out[r.choice(('distance', 'latlng'))]
    return out


@pytest.mark.parametrize('seed', range(8))
def test_the_quick_way_gives_the_same_answers_as_the_plain_one(seed):
    r, faults, found = random.Random(seed), 0, 0
    for _ in range(60):
        s = _recording(r)
        for ceiling in (30.0, 10.0, 2.5):
            d, t = best_efforts.effort_series(s, ceiling)
            assert (d, t) == _plain_series(s, ceiling)
            for target in (100, 400, 1000, 5000) if d else ():
                got = best_efforts.fastest(d, t, target)
                assert got == _plain_fastest(d, t, target)
                found += got is not None
        for sport in ('Ride', 'Run', 'Swim', 'AlpineSki'):
            fixed = sensor_distance.checked_stream(s, sport)                 # without the quick look first
            assert (sensor_distance.made_up_m(s, sport) > 0) == (fixed is not None)
            cut, got = sensor_distance.made_up_in(json.dumps(s), sport)
            assert cut == sensor_distance.made_up_m(s, sport) and (got == s if cut else got is None)
            faults += bool(cut)
    assert faults and found                                                  # or it proves nothing


def test_a_stream_read_alone_is_the_one_parsing_everything_gives():
    s = {'time': {'data': [0, 1, 2]}, 'latlng': {'data': [[1.0, 2.0]] * 3}, 'distance': {'data': [0.0, None, 5.5]}}
    want = {k: s[k] for k in ('time', 'distance')}
    assert streams.parse_some(json.dumps(s), ('time', 'distance')) == (want, True)
    assert streams.parse_some('{}', ('time', 'distance')) == ({}, True)
    for odd in (json.dumps(s, separators=(',', ':')), json.dumps({**s, 'distance': {'type': 'x', 'data': [1]}}), json.dumps({**s, 'distance': None}),
                json.dumps({**s, 'laps': [{'distance': {'data': [9]}}]}), json.dumps({**s, 'time': {'data': [[1], [2]]}})):
        assert streams.parse_some(odd, ('time', 'distance')) == (json.loads(odd), False)


# ---------- in the app ----------
class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def _run(mps, secs=1800):
    return {'time': {'data': list(range(secs + 1))}, 'distance': {'data': [i * mps for i in range(secs + 1)]}}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Sam', 0)")
        for aid, rider, sport, day, mps in (('friends', 2, 'Ride', '2026-05-09', 8.0), ('ride', 1, 'Ride', '2026-05-01', 8.0),
                                            ('run', 1, 'Run', '2026-05-02', 3.0)):
            db.execute('INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime) VALUES (?, ?, ?, ?, ?, ?, 1800)',
                       [aid, aid, rider, sport, f'{day}T08:00:00', mps * 1800])
            streams.save(db, aid, _run(mps))
        db.execute("INSERT INTO SportEffort (activityId, activityDate, kind, distanceM, elapsedSecs) VALUES ('run', '2026-05-02', 'run', 1000, 999), "
                   "('gone', '2026-05-02', 'run', 1000, 1)")
        db.execute('UPDATE Settings SET bestEffortsSpreadDone=0, bestEffortsKmDone=0')
        db.commit()
    yield a


def _state(db):
    r = db.execute('SELECT state FROM Job WHERE kind=? ORDER BY id DESC LIMIT 1', [best_times_redo.JOB]).fetchone()
    return r[0] if r else None


def test_old_times_stay_until_the_new_ones_are_written_and_the_owners_come_first(app, monkeypatch):
    monkeypatch.setattr(best_efforts, '_BATCH', 1)
    seen = []
    with app.app_context():
        db = database.get_db()

        def look(done, total):
            db.commit()
            seen.append(({r[0] for r in db.execute('SELECT activityId FROM BestEffort')}, sport_records.bests(db, 1, 'run')[1000.0]['elapsedSecs']))
        res = best_times_redo.redo(db, 1, on_batch=look)
        assert [s[1] for s in seen] == [999, 334, 334, 334] and seen[2][0] == {'ride'} and seen[3][0] == {'ride', 'friends'}
        assert res['scanned'] == 2 and ('run', 1000.0, 999, 334) in res['changed']
        assert not db.execute("SELECT 1 FROM SportEffort WHERE activityId='gone'").fetchone()
        assert tuple(db.execute('SELECT bestEffortsSpreadDone, bestEffortsKmDone FROM Settings').fetchone()) == (1, 1)
        assert db.execute('SELECT COUNT(DISTINCT activityId) FROM BestEffortKm').fetchone()[0] == 2          # so fill_km has nothing to do


def test_an_activity_changed_or_deleted_while_its_batch_is_worked_out(app, monkeypatch):
    """A crop, a new import or a deletion between the read and the write: the new recording's times, and none for one that's gone."""
    real, done = best_efforts.compute_best_efforts, []

    def meanwhile(text, sets='imperial'):
        if not done:
            done.append(1)
            with app.app_context():
                other = database.get_db()
                streams.save(other, 'run', _run(5.0))
                other.execute("DELETE FROM Activity WHERE id='friends'")
                other.commit()
        return real(text, sets)
    monkeypatch.setattr(best_efforts, 'compute_best_efforts', meanwhile)
    with app.app_context():
        db = database.get_db()
        best_times_redo.redo(db, 1)
        assert done and sport_records.bests(db, 1, 'run')[1000.0]['elapsedSecs'] == 200
        assert {r[0] for r in db.execute('SELECT activityId FROM BestEffort')} == {'ride'}


def test_a_worker_stopped_partway_does_it_again(app, monkeypatch):
    from services import worker
    with app.app_context():
        db = database.get_db()
        database.migrate_db()
        assert _state(db) == 'queued' and jobs.claim(db)['kind'] == best_times_redo.JOB
        db.execute("INSERT INTO TaskLog (task, label, startedAt, status) VALUES (?, 'x', '2026-12-22', 'running')", [best_times_redo.JOB])
        db.commit()
        database.migrate_db()                                          # a web server starting again leaves the worker's job alone
        assert db.execute('SELECT COUNT(*) FROM Job WHERE kind=?', [best_times_redo.JOB]).fetchone()[0] == 1 and _state(db) == 'running'
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(app_module, 'start_loops', lambda a: None)
    worker.serve(app, stop)
    with app.app_context():
        assert _state(database.get_db()) == 'queued'
    jobs.run_queued(app)
    with app.app_context():
        db = database.get_db()
        assert _state(db) == 'done' and best_times_redo.due(db) is None
        assert 'stopped and started again' in db.execute("SELECT result FROM TaskLog WHERE task='startup:best_efforts_spread'").fetchone()[0]


def test_a_backup_made_while_it_ran_starts_it_again_when_restored(app):
    from services import backup
    with app.app_context():
        db = database.get_db()
        database.migrate_db()
        jobs.claim(db)
        path = config.Config.DATABASE
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    backup.prepare(path)
    with app.app_context():
        assert [r[0] for r in database.get_db().execute('SELECT state FROM Job WHERE kind=? ORDER BY id', [best_times_redo.JOB])] == ['failed', 'queued']


def test_the_repair_after_step_49_uses_what_it_found_once(app, monkeypatch):
    from services import max_stats
    with app.app_context():
        db = database.get_db()
        bad = _run(8.0)
        bad['latlng'] = {'data': [[50 + i * 8.0 / M_PER_DEG, -3.5] for i in range(1801)]}
        bad['distance']['data'] = [i * 8.0 + max(0, min(i - 600, 200)) * 40.0 for i in range(1801)]
        streams.save(db, 'ride', bad)
        db.execute("UPDATE Activity SET distance=22400 WHERE id='ride'")
        db.execute('UPDATE Settings SET sensorDistanceDone=0')
        assert auto.faults_found(db) is None
        auto.migrate(db)
        read, real = [], sensor_distance.made_up_in
        monkeypatch.setattr(sensor_distance, 'made_up_in', lambda *a: read.append(1) or real(*a))
        assert [f[0] for f in max_stats.fix_sensor_distance(db, auto.faults_found(db))] == ['ride'] and len(read) == 1
        assert auto.faults_found(db) is None                           # never used again, when something may have changed
        assert abs(db.execute("SELECT distance FROM Activity WHERE id='ride'").fetchone()[0] - 14400) < 5
