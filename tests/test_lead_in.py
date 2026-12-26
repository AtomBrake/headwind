"""A track that starts late: the device wrote its distance from the start, and found GPS some minutes in. The moving time taken from the track
counts the time before it (parser.lead_in_time), as a file is read and once for what was saved before (services/moving_time.repair_lead_in).
Files made here."""
import struct

import pytest

import database
from services import checks, moving_time, parser
from services import streams as stream_store
from tests.test_checks_auto import _ins, _save, _tcx, db  # noqa: F401  (db is a fixture)
from tests.test_unread_files import _crc, fit_file, track


def late(first=20, n=61, timer=None):
    """A FIT of 600 s at 3.3 m/s, then 600 s stopped, whose first `first` records have no position. The timer counted the stop."""
    pts = [(s, None if i < first else lat, None if i < first else lng, alt, d) for i, (s, lat, lng, alt, d) in enumerate(track(n))]
    pts.append((1200, *pts[-1][1:]))
    data = fit_file(pts)
    if timer is None:
        return data
    was = struct.pack('<II', 1200000, 1200000)                 # elapsed and timer, one after the other
    body = data[14:-2]
    assert body.count(was) == 1
    out = data[:14] + body.replace(was, struct.pack('<II', 1200000, timer * 1000))
    return out + struct.pack('<H', _crc(out))


def streams(t, d):
    return {'time': {'data': t}, 'distance': {'data': d}, 'latlng': {'data': [[50.6 + x / 111_000, -3.5] for x in d]}}


@pytest.mark.parametrize('t0, d0, want', [
    (0, 0, 0), (200, 667, 200), (200, 20, 0), (5, 60, 0),      # from the start; late; hardly moved; a few seconds
    (600, 100, 0), (7, 2098, 0)])                              # stood still waiting for GPS; a counter that did not start at 0
def test_the_time_before_the_track(t0, d0, want):
    assert parser.lead_in_time(streams([t0, t0 + 10], [d0, d0 + 40])) == want
    assert parser.lead_in_time({'time': {'data': [t0]}}) == parser.lead_in_time({}) == 0


def test_a_fit_counts_all_of_the_ride():
    act = parser.parse_fit(late())
    assert act['movingTime'] == 600 and act['averageSpeed'] == pytest.approx(3.336, abs=0.01)
    assert parser.parse_fit(late(first=0))['movingTime'] == 600                   # the same ride with GPS from the start
    assert parser.parse_fit(late(timer=610))['movingTime'] == 610                 # the device's own, near enough


def test_a_tcx_counts_all_of_the_ride():
    s = streams([200 + 10 * i for i in range(41)] + [1200], [667 + 33.3 * i for i in range(41)] + [1999])
    data = _tcx(s, lap_secs=1200)
    act = parser.parse_activity_file('a.tcx', data)
    assert act['movingTime'] == 600


def test_the_repair_once(db):  # noqa: F811
    act = parser.parse_fit(late())
    act.update(movingTime=400, averageSpeed=5.0)               # as an import saved it before
    aid = _save(db, act)
    s = streams([200 + 10 * i for i in range(41)] + [1200], [667 + 33.3 * i for i in range(41)] + [1999])

    def add(name, moving, **kw):
        _ins(db, name, dist=1999, moving=moving, streams=s, **kw)
        db.execute('UPDATE Activity SET elapsedTime=1200 WHERE id=?', [name])
    add('garmin_1', 400)
    add('garmin_2', 590)                                       # the device's own time
    add('garmin_3', 400, raw={'stravaMoving': 400})
    add('garmin_4', 400)
    add('imp_order', 400)
    stream_store.save(db, 'imp_order', dict(reversed(s.items())))      # its time stream isn't first
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
    db.execute("UPDATE Activity SET riderId=2 WHERE id='garmin_4'")
    db.execute('UPDATE Settings SET leadInDone=0')
    assert {f[0]: f[2:] for f in moving_time.repair_lead_in(db)['fixed']} == {aid: (400, 600), 'garmin_1': (400, 600), 'imp_order': (400, 600)}
    got = {r[0]: (r[1], r[2]) for r in db.execute('SELECT id, movingTime, averageSpeed FROM Activity')}
    assert got['garmin_1'] == (600, round(1999 / 600, 4)) and [got[f'garmin_{i}'][0] for i in (2, 3, 4)] == [590, 400, 400]
    assert not [h for h in checks.history(db, aid) if h['kind'] == 'moving_time']          # not far enough off for the history
    assert moving_time.repair_lead_in(db) == {'ran': False}


def test_the_first_time_from_the_stored_bytes():
    f = lambda s: stream_store.first_time(stream_store.pack(s))
    assert f({'time': {'data': [687, 690]}, 'latlng': {'data': []}}) == 687 and f({'time': {'data': [0]}}) == 0
    assert f({'latlng': {'data': [[50.0, -3.0]] * 90}, 'time': {'data': [12]}}) is None and f({'time': {'data': []}}) is None
    assert stream_store.first_time(None) is None


def test_a_large_change_can_be_undone(db):  # noqa: F811
    s = streams([700 + 10 * i for i in range(41)] + [1200], [3500 + 50 * i for i in range(41)] + [5500])
    _ins(db, 'garmin_1', dist=5500, moving=400, streams=s)
    db.execute("UPDATE Activity SET elapsedTime=1200 WHERE id='garmin_1'")
    db.execute('UPDATE Settings SET leadInDone=0')
    assert [f[2:] for f in moving_time.repair_lead_in(db)['fixed']] == [(400, 1100)]
    assert [h['kind'] for h in checks.history(db, 'garmin_1') if h['kind'] == 'moving_time'] == ['moving_time']


def test_the_step_marks_an_empty_database_done(db):  # noqa: F811
    assert database.STEPS[71] == (database._step_72, False)
    db.execute('UPDATE Settings SET leadInDone=0')
    database._step_72(db)
    assert db.execute('SELECT leadInDone FROM Settings').fetchone()[0] == 1
