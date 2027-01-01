"""Manual entries an older Strava import saved unmarked (services/strava_manual): told from the row once at start-up, so an upgraded database
and a fresh import of the same export keep the same activities. Full app, throwaway DB."""
import json

import pytest

import app as app_module
import config
import database
from services import duplicates, strava_manual
from services import streams as _streams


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
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        db.commit()
    return a


def _track(secs, speed):
    return json.dumps({'time': {'data': list(range(0, secs + 1, 10))}, 'distance': {'data': [i * speed for i in range(0, secs + 1, 10)]}})


def _add(db, aid, start, dist, elapsed, moving, streams=None):
    db.execute('INSERT INTO Activity (id, name, riderId, sportType, type, startDate, startDateLocal, distance, elapsedTime, movingTime) '
               "VALUES (?, ?, 1, 'Ride', 'Ride', ?, ?, ?, ?, ?)", [aid, f'Ride {aid}', start, start, dist, elapsed, moving])
    _streams.save(db, aid, streams)


def _evening(db):
    """13 February 2019: a 2.5 km top-up typed in on Strava "lasting" 15 hours, and the evening's 24 km ride recorded inside it."""
    _add(db, '2000000005', '2019-02-13T19:30:00', 2500.0, 54000, 54000)
    _add(db, '2000000003', '2019-02-13T19:49:18', 24100.0, 7890, 6726, _track(7890, 3.06))


def test_a_manual_entry_is_marked_and_the_ride_inside_it_is_not_a_piece_of_it(app):
    with app.app_context():
        db = database.get_db()
        _evening(db)
        _add(db, '7000000022', '2022-07-13T10:48:51', 46000.0, 21054, 10554)          # a recording Headwind couldn't read: no track, with stops
        db.execute('UPDATE Settings SET stravaManualDone=0')
        db.commit()
        rows = lambda: {r['id']: dict(r) for r in db.execute(f'SELECT *, {_streams.sql()} FROM Activity')}
        assert duplicates.same_ride(rows()['2000000003'], rows()['2000000005'])     # unmarked, the ride looks like a piece of the entry
        res = strava_manual.fix(db)
        assert res == {'marked': 1, 'restored': []}
        assert {i: r['source'] for i, r in rows().items()} == {'2000000005': 'manual', '2000000003': None, '7000000022': None}
        assert not duplicates.same_ride(rows()['2000000003'], rows()['2000000005'])
        assert strava_manual.fix(db) is None                                           # once only


def test_a_manual_entry_set_aside_behind_a_ride_comes_back(app):
    with app.app_context():
        db = database.get_db()
        _evening(db)
        duplicates.park(db, '2000000005', '2000000003', 'Kept the Phone or file recording (has power, has elevation).')
        db.execute('UPDATE Settings SET stravaManualDone=0')
        db.commit()
        res = strava_manual.fix(db)
        assert res['restored'] == [('2000000005', 'Ride 2000000005')]
        assert db.execute("SELECT source FROM Activity WHERE id='2000000005'").fetchone()[0] == 'manual'
        assert db.execute("SELECT status FROM ActivityDuplicate WHERE id='2000000005'").fetchone()[0] == 'kept_both'


def test_a_recording_set_aside_stays_set_aside(app):
    with app.app_context():
        db = database.get_db()
        _add(db, 'whole', '2022-07-13T10:48:51', 46000.0, 21054, 10554)
        _add(db, 'piece', '2022-07-13T10:49:48', 11500.0, 9152, 9152)                  # one duration and no track, but not a Strava id
        duplicates.park(db, 'piece', 'whole', 'a piece of the ride')
        db.execute('UPDATE Settings SET stravaManualDone=0')
        db.commit()
        db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, elapsedTime, movingTime) "
                   "VALUES ('555', 'Zwift', 1, 'VirtualRide', '2026-08-03T06:15:00', 20000, 1800, 1800)")       # never stops, so one duration
        db.commit()
        assert strava_manual.fix(db) == {'marked': 0, 'restored': []}
        assert db.execute("SELECT status FROM ActivityDuplicate WHERE id='piece'").fetchone()[0] == 'parked'
        assert db.execute("SELECT source FROM Activity WHERE id='555'").fetchone()[0] is None
