"""Paused time on a segment effort (SegmentEffort.pausedSecs): stops part way along are counted, waits at its ends and GPS flicker are not; the
efforts stored before it was kept get it from their tracks (database step); and the segment page shows it. Throwaway DB, synthetic tracks."""
import pytest

import database
from services import segments as S
from tests.test_segment_laps import SEG, add_segment, legs
from tests.test_segment_matching_fixes import add, db  # noqa: F401  (db: the fixture)
from tests.test_sortable_tables import client  # noqa: F401  (the fixture)


def with_stop(x=500, secs=90, end=1100):
    """Along the segment at 5 m/s, standing still for secs at x metres."""
    st = legs(([(-100, 0), (x, 0)], 5))
    ll, tm = st['latlng']['data'], st['time']['data']
    ll += [ll[-1]] * secs
    tm += [tm[-1] + i for i in range(1, secs + 1)]
    rest = legs(([(x, 0), (end, 0)], 5))
    last = tm[-1]
    ll += rest['latlng']['data'][1:]
    tm += [last + t for t in rest['time']['data'][1:]]
    return st


def paused(st):
    (_secs, i0, i1), = S.match_segment_efforts(st, SEG)
    return S.paused_secs(st['latlng']['data'], st['time']['data'], i0, i1)


def test_a_stop_part_way_along_is_paused_time_and_stays_in_the_time():
    st = with_stop()
    assert paused(st) == 90
    assert S.match_segment(st, SEG) == pytest.approx(290, abs=5)


def test_no_stop_and_a_wait_at_either_end_are_no_paused_time():
    assert paused(legs(([(-100, 0), (1100, 0)], 5))) == 0
    assert paused(with_stop(x=0)) == 0
    assert paused(with_stop(x=1000)) == 0


def test_points_that_look_still_for_a_moment_are_not_a_stop():
    st = legs(([(-100, 0), (1100, 0)], 5))
    ll = st['latlng']['data']
    for i in range(40, 200, 8):
        ll[i + 1] = ll[i]
    assert paused(st) == 0


def test_a_slow_swim_is_not_a_stop():
    ll, tm = [[50 + i * 0.2 / 111_195, -3.5] for i in range(100)], list(range(100))         # 0.2 m/s
    assert S.paused_secs(ll, tm, 0, 99, 'swim') == 0 and S.paused_secs(ll, tm, 0, 99) == 99


def test_matching_stores_it_and_the_step_fills_in_the_efforts_from_before(db):
    add_segment(db)
    add(db, 'r1', with_stop())
    add(db, 'r2', legs(([(-100, 0), (1100, 0)], 5)))
    add(db, 'r3', with_stop(end=930))                                    # short of the finish: an approximate effort
    S.scan_all_activities(db)
    rows = lambda: {r[0]: (r[1], r[2]) for r in db.execute('SELECT activityId, approx, pausedSecs FROM SegmentEffort')}
    want = {'r1': (0, 90), 'r2': (0, 0), 'r3': (1, 90)}
    assert rows() == want
    db.execute('ALTER TABLE SegmentEffort DROP COLUMN pausedSecs')
    db.execute('ALTER TABLE Settings DROP COLUMN segmentPausedDone')
    steps = [s for s, _ in database.STEPS if 'pausedSecs' in (s.__doc__ or '')]
    for step in steps:                                                   # the column, then the worker's part (services/startup_repairs.py)
        step(db)
    assert {p for _, p in rows().values()} == {None}
    S.fill_paused(db)
    assert rows() == want
    db.execute('UPDATE Settings SET segmentPausedDone=0')
    S.fill_paused(db)                                                    # run again after being stopped: nothing changes
    assert rows() == want


def test_a_database_that_had_it_in_the_step_is_not_read_again(db):
    db.execute('ALTER TABLE Settings DROP COLUMN segmentPausedDone')
    database._step_75(db)
    assert db.execute('SELECT segmentPausedDone FROM Settings').fetchone()[0] == 1


def test_an_effort_whose_track_is_gone_has_none(db):
    add_segment(db)
    db.execute("INSERT INTO SegmentEffort (segmentId, activityId, elapsedSecs, startSecs) VALUES (1, 'gone', 200, 5)")
    db.execute('UPDATE Settings SET segmentPausedDone=0')
    S.fill_paused(db)
    assert db.execute('SELECT pausedSecs FROM SegmentEffort').fetchone()[0] is None


def test_the_leaderboard_shows_it_only_on_an_effort_with_a_stop(client):
    with client.application.app_context():
        conn = database.get_db()
        conn.execute("UPDATE SegmentEffort SET pausedSecs=200 WHERE activityId='r1'")
        conn.execute("UPDATE SegmentEffort SET pausedSecs=0 WHERE activityId='r2'")
        conn.commit()
    html = client.get('/segments/1').get_data(as_text=True)
    assert html.count('class="effort-paused"') == 1 and '3:20 paused' in html
