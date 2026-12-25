"""The once-only repair of the figures of GPX recordings saved before parser._track_totals (services/gpx_totals.repair, Settings.gpxTotalsDone): what
it puts right and leaves, its history and Undo. Tracks made here."""
import json

import pytest

import database
from services import checks, gpx_totals, originals, parser, uplift
from services import streams as _streams
from tests.test_checks_auto import _save, db  # noqa: F401  (db is a fixture)
from tests.test_track_totals import NOISY, gpx


def old_figures(data, on_foot=False):
    """What Headwind saved of a file before."""
    track = parser.read_gpx(data)[0].tracks[0]
    m = track.get_moving_data(stopped_speed_threshold=0.2 if on_foot else None)
    return {'distance': round(m.moving_distance, 1), 'movingTime': int(m.moving_time), 'totalElevationGain': round(track.get_uphill_downhill()[0], 1)}


def saved(d, segments=(NOISY,), creator='Headwind watchOS', source='ios', keep=False, **cols):
    """An activity as an upload before this saved it."""
    data = gpx(segments, creator)
    act = parser.parse_gpx(data)
    if keep:
        act = originals.attach(act, 'gpx', data, 'recording.gpx') or act
    act.update(old_figures(data), source=source, **cols)
    act['averageSpeed'] = round(act['distance'] / act['movingTime'], 4)
    return _save(d, act)


def repaired(d):
    d.execute('UPDATE Settings SET gpxTotalsDone=0')
    return gpx_totals.repair(d)


def row(d, aid):
    return d.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()


def test_an_apps_ride_gets_the_figures_a_new_upload_gets_once(db):  # noqa: F811
    aid = saved(db)
    was = row(db, aid)
    assert was['distance'] > 1950 and was['totalElevationGain'] > 50
    assert [f[0] for f in repaired(db)['fixed']] == [aid]
    r, new = row(db, aid), parser.parse_gpx(gpx([NOISY], 'Headwind watchOS'))
    assert (r['distance'], r['movingTime'], r['totalElevationGain']) == (pytest.approx(new['distance'], abs=1), new['movingTime'], new['totalElevationGain'])
    assert r['averageSpeed'] == pytest.approx(3, abs=0.01) and r['calories'] == was['calories']
    assert gpx_totals.repair(db) == {'ran': False} and repaired(db)['fixed'] == []


def test_undo_puts_them_back_for_good(db):  # noqa: F811
    aid = saved(db)
    was = row(db, aid)
    repaired(db)
    [h] = checks.history(db, aid)
    assert h['kind'] == 'gpx_totals' and h['can_undo'] and {f['column'] for f in h['figures']} == {'distance', 'totalElevationGain'}
    checks.undo(db, aid, 1, h['id'])
    r = row(db, aid)
    assert all(r[c] == was[c] for c in ('distance', 'movingTime', 'totalElevationGain', 'averageSpeed'))
    assert repaired(db)['fixed'] == [] and row(db, aid)['distance'] == was['distance']


@pytest.mark.parametrize('keep', [True, False])
@pytest.mark.parametrize('pause', [5000, 1200])                       # across the gap at 0.3 m/s, slower than the old way's limit, and at 2 m/s
def test_the_gap_of_a_pause_stays_out(db, keep, pause):  # noqa: F811
    two = [NOISY, [(s + pause, m + 3000, e) for s, m, e in NOISY]]     # 1,200 m further on
    aid = saved(db, two, creator='t', source=None, keep=keep)
    assert bool(originals.get(db, aid)) == keep and row(db, aid)['distance'] > 3900
    assert len(repaired(db)['fixed']) == 1
    assert row(db, aid)['distance'] == pytest.approx(3600, abs=2)


def test_a_short_pause_that_cannot_be_told_from_a_stop_changes_nothing(db):  # noqa: F811
    two = [NOISY, [(s + 609, m + 3802, e) for s, m, e in NOISY]]       # 9 s, and 2 km further on: a lift, say
    aid = saved(db, two, creator='t', source=None)
    was = row(db, aid)['distance']
    assert repaired(db)['fixed'] == [] and row(db, aid)['distance'] == was


def test_the_climb_of_another_apps_file_stays(db):  # noqa: F811
    aid = saved(db, creator='t', source=None)
    [(_, _, new)] = repaired(db)['fixed']
    assert 'totalElevationGain' not in new and row(db, aid)['totalElevationGain'] > 50


def test_figures_from_elsewhere_stay(db):  # noqa: F811
    aid = saved(db)
    for sql in ('distance=1900, totalElevationGain=30',                               # typed in, or measured by another service
                'riderId=2'):                                                         # a friend's
        db.execute(f'UPDATE Activity SET {sql} WHERE id=?', [aid])
        if 'riderId' in sql:
            db.execute("UPDATE Activity SET distance=?, totalElevationGain=? WHERE id=?", [*(old_figures(gpx([NOISY]))[c] for c in ('distance', 'totalElevationGain')), aid])
            db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
            db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
        assert repaired(db)['fixed'] == [], sql


def test_a_devices_own_distance_stays(db):  # noqa: F811
    aid = saved(db, creator='t', source=None)
    st = _streams.load(db, aid)
    st['distance']['data'] = [round(x * 1.085, 1) for x in st['distance']['data']]    # a TCX's wheel sensor, close to the old figure
    _streams.save(db, aid, json.dumps(st))
    assert repaired(db)['fixed'] == []


def test_an_uplift_days_recording_changes_under_the_day(db):  # noqa: F811
    aid = saved(db)
    was = row(db, aid)
    uplift.apply(db, aid, [[100, 200]])
    db.commit()
    day = row(db, aid)['distance']
    repaired(db)
    r = row(db, aid)
    assert r['uplift'] == 1 and uplift.recorded(r)['distance'] == pytest.approx(1800, abs=1) and r['distance'] < day
    [h] = [h for h in checks.history(db, aid) if h['kind'] == 'gpx_totals']
    checks.undo(db, aid, 1, h['id'])
    assert uplift.recorded(row(db, aid))['distance'] == was['distance'] and row(db, aid)['distance'] == day


def test_a_recording_on_foot_keeps_its_moving_time(db):  # noqa: F811
    aid = saved(db)
    foot = old_figures(gpx([NOISY]), on_foot=True)
    db.execute("UPDATE Activity SET id='wk_1', sportType='Walk', distance=?, movingTime=599, totalElevationGain=0 WHERE id=?", [foot['distance'], aid])
    [(_, _, new)] = repaired(db)['fixed']
    assert new == {'distance': pytest.approx(1800, abs=1)} and row(db, 'wk_1')['movingTime'] == 599


def test_speeds_that_were_none_leave_the_saved_streams(db):  # noqa: F811
    aid = saved(db, creator='t', source=None)
    st = _streams.load(db, aid)
    st['velocity_smooth'] = {'data': [64.536, 64.536] + [3.0] * 300 + [64.536] + [4.0] * (len(st['time']['data']) - 303)}
    _streams.save(db, aid, json.dumps(st))
    db.execute("UPDATE Activity SET id='12345' WHERE id=?", [aid])                     # a Strava export's
    res = repaired(db)
    assert res['speeds'] == 1 and res['fixed'] == []
    assert set(_streams.load(db, '12345')['velocity_smooth']['data']) == {3.0, 4.0}


def test_the_step_marks_an_empty_database_done(db):  # noqa: F811
    assert db.execute('SELECT gpxTotalsDone FROM Settings').fetchone()[0] in (0, 1) and database.STEPS[66] == (database._step_67, False)
    db.execute('UPDATE Settings SET gpxTotalsDone=0')
    database._step_67(db)
    assert db.execute('SELECT gpxTotalsDone FROM Settings').fetchone()[0] == 1
