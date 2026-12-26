"""A moving time longer than the elapsed time, from a device whose timer ran on: limited as a file or Garmin's list is read (parser.within_elapsed),
and once for what was saved before (services/moving_time.repair_over_elapsed). Files made here."""
import struct

import pytest

import database
from services import checks, garmin, moving_time, parser
from tests.test_checks_auto import _ins, _ride, _save, _tcx, db  # noqa: F401  (db is a fixture)
from tests.test_unread_files import _crc, fit_file, track


def fit(timer):
    """600 s of riding whose session has this timer, in seconds."""
    data = fit_file(track())
    body = data[14:-2]
    was = struct.pack('<II', 600000, 600000)                   # elapsed and timer, one after the other
    assert body.count(was) == 1
    body = body.replace(was, struct.pack('<II', 600000, timer * 1000))
    out = data[:14] + body
    return out + struct.pack('<H', _crc(out))


def moving(d, aid):
    return d.execute('SELECT movingTime FROM Activity WHERE id=?', [aid]).fetchone()[0]


@pytest.mark.parametrize('moving_s, elapsed, on_track, want', [
    (2423, 2363, 2300, 2363), (2300, 2363, 2300, 2300), (2423, 2363, 0, 2363), (2423, 0, 2300, 2423),
    (2423, 60, 2300, 2423)])                                   # the last: the elapsed time is the wrong one
def test_the_limit(moving_s, elapsed, on_track, want):
    assert parser.within_elapsed(moving_s, elapsed, on_track) == want


def test_a_fit_and_a_tcx_and_garmins_list():
    act = parser.parse_fit(fit(630))
    assert (act['movingTime'], act['elapsedTime']) == (600, 600) and 'moving_time' not in act.get('autoFixes', {})
    tcx = parser.parse_activity_file('a.tcx', _tcx(_ride(fault=()), lap_secs=2060))
    assert tcx['movingTime'] <= tcx['elapsedTime']
    a = garmin._from_summary({'duration': 1900, 'movingDuration': 1900, 'elapsedDuration': 1800})
    assert (a['movingTime'], a['elapsedTime']) == (1800, 1800)
    assert garmin._from_summary({'duration': 1900})['movingTime'] == 1900


def test_the_repair_once_keeps_the_average_speed(db):  # noqa: F811
    act = parser.parse_fit(fit(600))
    act.update(movingTime=630, averageSpeed=3.5)
    aid = _save(db, act)
    _ins(db, 'typed', moving=100)
    db.execute("UPDATE Activity SET elapsedTime=90 WHERE id='typed'")
    _ins(db, 'fine', moving=100)
    _ins(db, 'wrong_elapsed', moving=2000, streams=_ride(fault=()))
    db.execute("UPDATE Activity SET elapsedTime=60 WHERE id='wrong_elapsed'")
    _ins(db, 'stravas', moving=100, raw={'stravaMoving': 100})
    db.execute("UPDATE Activity SET elapsedTime=90 WHERE id='stravas'")
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
    _ins(db, 'friends', moving=100)
    db.execute("UPDATE Activity SET elapsedTime=90, riderId=2 WHERE id='friends'")
    db.execute('UPDATE Settings SET movingTimeOverDone=0')
    assert {f[0]: f[2:] for f in moving_time.repair_over_elapsed(db)['fixed']} == {aid: (630, 600), 'typed': (100, 90)}
    assert moving(db, aid) == 600 and db.execute('SELECT averageSpeed FROM Activity WHERE id=?', [aid]).fetchone()[0] == 3.5
    assert not [h for h in checks.history(db, aid) if h['kind'] == 'moving_time']
    assert moving_time.repair_over_elapsed(db) == {'ran': False}


def test_the_step_marks_an_empty_database_done(db):  # noqa: F811
    assert database.STEPS[68] == (database._step_69, False)
    db.execute('UPDATE Settings SET movingTimeOverDone=0')
    database._step_69(db)
    assert db.execute('SELECT movingTimeOverDone FROM Settings').fetchone()[0] == 1
