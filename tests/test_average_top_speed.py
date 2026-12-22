"""Top speeds an old import saved as the average speed, or not at all, worked out again from the streams once at start-up (services/max_stats.
fix_average_top_speed, Settings.averageTopSpeedDone): which activities it picks, what it writes, uplift days, a friend's, and Undo."""
import json

import pytest

import database
from services import checks, uplift
from services import streams as _streams
from services.checks import top_speed
from services.max_stats import fix_average_top_speed
from tests import test_friend_sync_segments as sync_tests
from tests.test_checks_auto import _ins, db  # noqa: F401  (a fixture)
from tests.test_uplift import UPLIFT_DAY, add

M_LAT = 1 / 111_320.0


def _track(speeds, velocity=True, gps=True, distance=True):
    """Streams at one point a second, moving north at these speeds (m/s)."""
    d = [0.0]
    for v in speeds:
        d.append(d[-1] + v)
    out = {'time': {'data': list(range(len(d)))}}
    if distance:
        out['distance'] = {'data': d}
    if gps:
        out['latlng'] = {'data': [[50.6 + x * M_LAT, -3.5] for x in d]}
    if velocity:
        out['velocity_smooth'] = {'data': [0.0, *speeds]}
    return out


RIDE = [5.0] * 900 + [11.0] * 60 + [0.0] * 600 + [5.0] * 900       # a stop of 10 minutes; 9,660 m, 1,860 s moving, top 11 m/s
DIST, MOVING, ELAPSED = 9660.0, 1860, 2460


def _old(d, aid, top, streams=None, sport='Ride', moving=MOVING):
    _ins(d, aid, sport=sport, dist=DIST, moving=moving, top=top, streams=streams)
    d.execute('UPDATE Activity SET elapsedTime=? WHERE id=?', [ELAPSED, aid])


def _top(d, aid):
    return d.execute('SELECT maxSpeed FROM Activity WHERE id=?', [aid]).fetchone()[0]


def _run(d):
    d.execute('UPDATE Settings SET averageTopSpeedDone=0')
    return [f[0] for f in fix_average_top_speed(d)]


def _fix_of(d, aid):
    return next(h for h in checks.history(d, aid) if h['kind'] == 'top_speed')


def test_the_average_or_nothing_becomes_the_recordings_top_speed(db):  # noqa: F811
    _old(db, 'elapsed', DIST / ELAPSED, _track(RIDE))                  # the average as it was, before its moving time was put right
    _old(db, 'equal', DIST / MOVING, _track(RIDE))                     # ... and where it still is
    _old(db, 'zero', 0, _track(RIDE))
    _old(db, 'none', None, _track(RIDE))
    _old(db, 'window', 0, _track(RIDE, velocity=False))                # no speed stream: from the distance over 10 s
    _old(db, 'right', 9.0, _track(RIDE))                               # the device's own: not the streams' 11, and left
    assert sorted(_run(db)) == ['elapsed', 'equal', 'none', 'window', 'zero']
    assert [round(_top(db, a), 2) for a in ('elapsed', 'equal', 'zero', 'none', 'window', 'right')] == [11, 11, 11, 11, 11, 9]
    h = _fix_of(db, 'elapsed')
    assert h['what'] == top_speed.WHAT_AVERAGE and not h['byAthlete'] and h['can_undo']
    assert h['figures'] == [{'column': 'maxSpeed', 'before': DIST / ELAPSED, 'after': 11.0}]
    assert _fix_of(db, 'zero')['what'] == _fix_of(db, 'none')['what'] == top_speed.WHAT_NONE and _fix_of(db, 'none')['can_undo']
    assert checks.history(db, 'right') == []


def test_what_the_streams_cant_say_is_left(db):  # noqa: F811
    _old(db, 'bare', 0)                                                # no streams
    _old(db, 'heart', 0, {'time': {'data': [0, 1, 2]}, 'heartrate': {'data': [90, 91, 92]}})
    _old(db, 'slow', 3.0, _track([4.0] * 600))                         # the streams' 4 m/s is under the average: the moving time is what's wrong
    _old(db, 'odd', 0, {'time': {'data': [0, 1, 2]}, 'velocity_smooth': {'data': ['a', None, 3]}})
    assert _run(db) == []
    assert [_top(db, a) for a in ('bare', 'heart', 'slow', 'odd')] == [0, 0, 3.0, 0]
    assert db.execute('SELECT COUNT(*) FROM ActivityChange').fetchone()[0] == 0
    assert db.execute('SELECT averageTopSpeedDone FROM Settings').fetchone()[0] == 1


def test_a_spike_is_never_the_top_speed(db):  # noqa: F811
    spiky = _track(RIDE)
    spiky['velocity_smooth']['data'][300] = 60.0                       # 216 km/h for a second
    _old(db, 'spiky', 0, spiky)
    jump = [5.0] * 400 + [200.0] + [5.0] * 400                         # a GPS jump: 24.5 m/s over its 10 s, under the limit as a window
    _old(db, 'jump', 0, _track(jump, velocity=False, distance=False), moving=2100)
    foot = _track(RIDE)
    foot['velocity_smooth']['data'][300] = 25.0                        # 90 km/h on foot, which "looks wrong" would flag
    _old(db, 'foot', 0, foot, sport='Run')
    assert sorted(_run(db)) == ['foot', 'jump', 'spiky']
    assert (_top(db, 'spiky'), _top(db, 'foot')) == (11.0, 11.0) and 4.9 < _top(db, 'jump') < 5.5
    assert db.execute('SELECT COUNT(*) FROM Activity WHERE flagReason IS NOT NULL').fetchone()[0] == 0


def test_a_distance_written_now_and_then_isnt_taken_for_jumps(db):  # noqa: F811
    s = _track([6.0] * 900, velocity=False, gps=False)
    s['distance']['data'] = [v - v % 180 for v in s['distance']['data']]       # every 30 s: 180 m in one second
    _old(db, 'steps', 0, s)
    assert _run(db) == ['steps'] and _top(db, 'steps') >= DIST / MOVING


def test_undo_keeps_the_old_one_and_it_isnt_put_right_again(db):  # noqa: F811
    for aid, was in (('elapsed', DIST / ELAPSED), ('none', None)):
        _old(db, aid, was, _track(RIDE))
        assert _run(db) == [aid]
        checks.undo(db, aid, 1, _fix_of(db, aid)['id'])
        assert _top(db, aid) == was and checks.row(db, aid, 'top_speed')['status'] == 'kept'
        assert _run(db) == [] and _top(db, aid) == was                 # kept, whatever the flag says


@pytest.fixture
def park(db, monkeypatch):  # noqa: F811
    """A day of three van uplifts at 15 m/s with runs down at 8, counted as an uplift day after an old import saved its average as the top speed."""
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    monkeypatch.setattr('services.segments.rescan_activity', lambda *_: None)
    s = add(db, 'park', UPLIFT_DAY)
    alt = s['altitude']['data']
    s['velocity_smooth'] = {'data': [0.0] + [15.0 if b > a else 8.0 if b < a else 0.0 for a, b in zip(alt, alt[1:])]}
    _streams.save(db, 'park', s)
    db.execute('UPDATE Activity SET maxSpeed=averageSpeed')
    db.commit()
    checks.answer(db, 'park', 1, 'uplift', 'uplift')
    return db


def _raw_top(d):
    return json.loads(d.execute("SELECT upliftRaw FROM Activity WHERE id='park'").fetchone()[0])['maxSpeed']


def test_an_uplift_day_and_its_recording_are_both_put_right(park):
    was = {c: v for c, v in dict(park.execute("SELECT * FROM Activity WHERE id='park'").fetchone()).items() if c in uplift.COLUMNS}
    assert _run(park) == ['park']
    now = dict(park.execute("SELECT * FROM Activity WHERE id='park'").fetchone())
    assert (now['maxSpeed'], _raw_top(park)) == (8.0, 15.0) and {c: now[c] for c in was if c != 'maxSpeed'} == \
        {c: v for c, v in was.items() if c != 'maxSpeed'}
    fix, day = checks.history(park, 'park')
    assert fix['what'].endswith(top_speed.WITH_LIFTS) and fix['can_undo']
    assert day['kind'] == 'uplift' and day['can_undo'] and not day['blocked_by']       # the fix is under the day, not after it
    checks.undo(park, 'park', 1, day['id'])
    assert _top(park, 'park') == 15.0                                  # the recording's, put right
    fix = _fix_of(park, 'park')
    assert fix['can_undo']
    checks.undo(park, 'park', 1, fix['id'])
    assert _top(park, 'park') == pytest.approx(fix['figures'][0]['before'])


def test_a_fix_under_an_uplift_day_undoes_in_both(park):
    bad = _raw_top(park)
    _run(park)
    checks.undo(park, 'park', 1, _fix_of(park, 'park')['id'])
    assert _top(park, 'park') == _raw_top(park) == bad
    assert park.execute("SELECT uplift FROM Activity WHERE id='park'").fetchone()[0] == 1 and _run(park) == []


def test_an_uplift_day_whose_own_average_is_lower_is_still_found(park):
    """Its lifts were faster than its runs, so the saved top speed (the whole day's average) is above the day's own average."""
    park.execute("UPDATE Activity SET averageSpeed=1.0 WHERE id='park'")
    assert _run(park) == ['park'] and _raw_top(park) == 15.0


def test_a_friends_activity_is_left_to_their_headwind(db):  # noqa: F811
    db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0), (3, 'Alex', 0)")
    db.execute("INSERT INTO Friend (id, name, url, riderId) VALUES (1, 'Sam', 'http://127.0.0.1:9/x', 2)")
    for aid, rider in (('mine', 1), ('f1_theirs', 2), ('local', 3), ('nobody', None)):
        _old(db, aid, 0, _track(RIDE))
        db.execute('UPDATE Activity SET riderId=? WHERE id=?', [rider, aid])
    assert sorted(_run(db)) == ['local', 'mine', 'nobody'] and _top(db, 'f1_theirs') == 0


def test_it_runs_once_at_start_up_and_says_so_on_the_tasks_page(db):  # noqa: F811
    _old(db, 'zero', 0, _track(RIDE))
    _old(db, 'elapsed', DIST / ELAPSED, _track(RIDE))
    db.execute('UPDATE Settings SET averageTopSpeedDone=0')
    db.commit()
    database.migrate_db()
    assert _top(db, 'zero') == _top(db, 'elapsed') == 11.0
    said = db.execute("SELECT result FROM TaskLog WHERE task='startup:fixed_without_asking'").fetchall()
    assert len(said) == 1 and '2 top speeds' in said[0][0] and '(1 had none)' in said[0][0]
    before = [tuple(r) for r in db.execute('SELECT id, maxSpeed, updatedAt FROM Activity ORDER BY id')]
    _old(db, 'later', 0, _track(RIDE))
    db.commit()
    database.migrate_db()                                              # the second start
    assert [tuple(r) for r in db.execute("SELECT id, maxSpeed, updatedAt FROM Activity WHERE id<>'later' ORDER BY id")] == before
    assert _top(db, 'later') == 0 and fix_average_top_speed(db) is None
    assert db.execute('SELECT COUNT(*) FROM ActivityChange').fetchone()[0] == 2


# ---------- what a friend gets ----------

tom = sync_tests.tom                                                   # the friend's instance, and the one syncing from it
alex = sync_tests.db


def test_a_friend_fetches_a_repaired_activity_once_and_only_its_top_speed_changes(alex, tom):
    sync_tests.on_tom(tom, sync_tests.add_seg)
    sync_tests.on_tom(tom, lambda d: sync_tests.add_ride(d, 'r1'))
    sync_tests.on_tom(tom, lambda d: sync_tests.add_ride(d, 'r2', speed=5.0))
    sync_tests.on_tom(tom, lambda d: d.execute("UPDATE Activity SET averageSpeed=6.0, maxSpeed=CASE id WHEN 'r1' THEN 0 ELSE 9 END, "
                                               "updatedAt='2026-10-02 10:00:00'"))
    sync_tests.sync(alex)
    rows = lambda: {r['id']: {k: r[k] for k in r.keys() if k not in ('maxSpeed', 'updatedAt', 'srcUpdatedAt')}
                    for r in alex.execute('SELECT * FROM Activity')}
    was, efforts = rows(), sync_tests.efforts(alex)
    assert _top(alex, 'f1_r1') == 0
    assert sync_tests.on_tom(tom, _run) == ['r1']
    assert sync_tests.sync(alex) == (1, None) and sync_tests.fetched(alex) == ['/api/feed?ids=r1']
    assert _top(alex, 'f1_r1') == 6.0 and rows() == was and sync_tests.efforts(alex) == efforts
    assert alex.execute('SELECT newFrom FROM Friend').fetchone()[0] is None           # not announced as a new activity
    assert sync_tests.sync(alex) == (0, None) and sync_tests.fetched(alex) == []      # and once only
