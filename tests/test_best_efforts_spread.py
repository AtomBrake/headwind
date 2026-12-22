"""Best times read the device's distance from one change to the next (services/best_efforts.effort_series): a watch that writes it every 30
seconds or so, and a pool swim's that goes up a length at a time. Worked out again once after an update, in the worker (best_times_redo)."""
import json

import pytest

import app as app_module
import config
import database
from services import best_efforts, best_times_redo, jobs, sport_records
from services import streams as _streams
from services.best_efforts import CEILING_MPS, effort_series, fastest

M_PER_DEG = 111_195.0             # the haversine's, along a meridian


def _run(secs=1800, mps=3.0, every=30):
    """A run at `mps` along a straight line, one point a second, its distance written only every `every` seconds and held in between."""
    return {'time': {'data': list(range(secs + 1))},
            'latlng': {'data': [[50.6 + i * mps / M_PER_DEG, -3.5] for i in range(secs + 1)]},
            'distance': {'data': [(i // every) * every * mps for i in range(secs + 1)]}}


def test_a_distance_written_every_30_seconds_counts_in_full():
    d, t = effort_series(_run(), CEILING_MPS['run'])
    assert abs(d[-1] - 5400) < 5                                     # it counted 1 m of each 90 m: the GPS check took it for a jump
    assert abs(fastest(d, t, 1000) - 333) <= 2                      # 1 km at 3 m/s
    assert abs(d[15] - 45) < 1                                       # spread over the 30 s it took, not all at once


def test_a_pool_swims_lengths_make_no_quicker_best_than_was_swum():
    """25 m lengths of 30 s each, no GPS: read a length at a time, 100 m could take in five lengths in four lengths' time."""
    secs = 600
    s = {'time': {'data': list(range(secs + 1))}, 'distance': {'data': [(i // 30) * 25.0 for i in range(secs + 1)]}}
    d, t = effort_series(s, CEILING_MPS['swim'])
    assert fastest(d, t, 100) == 120


def test_a_device_distance_written_every_second_is_read_as_before():
    s = _run(every=1)
    d, _ = effort_series(s, CEILING_MPS['run'])
    assert d == [x - s['distance']['data'][0] for x in s['distance']['data']]


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime) "
                   "VALUES ('run1', 'Run', 1, 'Run', '2026-05-01T08:00:00', 5400, 1800)")
        _streams.save(db, 'run1', json.dumps(_run()))
        db.commit()
    yield a


def test_saved_best_times_are_worked_out_again_once(app, monkeypatch):
    with app.app_context():
        db = database.get_db()
        with monkeypatch.context() as m:                             # as the old reading saved it: 1 m of each 90
            m.setattr(sport_records, 'effort_series', lambda s, c: ([x / 90 for x in effort_series(s, c)[0]], s['time']['data']))
            db.execute('DELETE FROM SportEffort')
            sport_records.ensure(db)
        assert not sport_records.bests(db, 1, 'run')                 # 60 m: too short for any best time
        db.execute('UPDATE Settings SET bestEffortsSpreadDone=0')
        db.commit()
        database.migrate_db()
        assert not sport_records.bests(db, 1, 'run') and jobs.active(db, best_times_redo.JOB)       # start-up only queues it
    assert jobs.run_queued(app) == 1
    with app.app_context():
        db = database.get_db()
        assert abs(sport_records.bests(db, 1, 'run')[5000.0]['elapsedSecs'] - 1667) <= 2
        row = db.execute("SELECT result FROM TaskLog WHERE task='startup:best_efforts_spread'").fetchone()
        assert row and 'rides and every run and swim' in row[0]
        assert db.execute('SELECT bestEffortsSpreadDone FROM Settings').fetchone()[0] == 1
        assert best_times_redo.redo(db, 1) is None and best_times_redo.queue(db) is None
