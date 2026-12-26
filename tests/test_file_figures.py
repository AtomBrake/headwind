"""Figures a file has wrong, put right by the import and once for what was saved before (services/file_figures.repair): calories that are only the
work at the pedals, a distance of 0 with a GPS track, an average speed that isn't the distance over the moving time, and the heights a device
writes while its barometer gives none. And a sensor's readings out of step with the times, read again (services/reimport.fill_channels). Files
and tracks made here."""
import json

import pytest

import database
from services import startup_repairs, checks, file_figures, garmin, garmin_changes, parser, reimport
from services import streams as stream_store
from tests.test_checks_auto import _ins, db  # noqa: F401  (a fixture)


def track(n=61, step=10, mps=5.0, watts=None, **extra):
    d = [i * step * mps for i in range(n)]
    out = {'time': {'data': [i * step for i in range(n)]}, 'latlng': {'data': [[50.6 + x / 111_195, -3.5] for x in d]}, 'distance': {'data': d}}
    if watts:
        out['watts'] = {'data': [watts] * n}
    return {**out, **{k: {'data': v} for k, v in extra.items()}}


def fit(monkeypatch, records, **session):
    """parse_fit of these messages, without a file."""
    from datetime import datetime, timedelta, timezone
    start = datetime(2026, 5, 1, 9, tzinfo=timezone.utc)
    semi = 2 ** 31 / 180
    msgs = [('record', {'timestamp': start + timedelta(seconds=r.pop('t')), 'position_lat': r.pop('lat') * semi, 'position_long': -3.5 * semi, **r})
            for r in records]
    msgs.append(('session', {'start_time': start, 'sport': 'cycling', **session}))
    monkeypatch.setattr(parser, '_fit_messages', lambda data: iter(msgs))
    return parser.parse_fit(b'fit')


def points(n=61, step=10, mps=5.0, **every):
    return [{'t': i * step, 'lat': 50.6 + i * step * mps / 111_195, 'distance': i * step * mps, **every} for i in range(n)]


SESSION = dict(total_distance=3000.0, total_elapsed_time=600, total_timer_time=600)


# ---------- calories ----------
def test_the_work_at_the_pedals_is_not_the_calories(monkeypatch):
    # 100 W for 10 minutes: 60 kJ, 14 kcal of work, about 60 burned
    act = fit(monkeypatch, points(power=100), avg_power=100, total_calories=14, **SESSION)
    assert act['calories'] == 59 and act['autoFixes']['file_figures'] == {'before': {'calories': 14.0}, 'after': {'calories': 59}}
    act = fit(monkeypatch, points(power=100), avg_power=100, total_calories=62, **SESSION)
    assert act['calories'] == 62 and 'autoFixes' not in act


@pytest.mark.parametrize('kcal, watts, seconds, want', [
    (14, 100, 600, True), (16, 100, 600, True), (12, 100, 600, True),    # as the file rounds it
    (60, 100, 600, False), (35, 100, 600, False),                       # burned; a low estimate, but no more than an estimate
    (30, 100, 1300, True), (31, 100, 600, False),                       # the track misses half of it: the device's average has all of it
    (0, 100, 600, False), (None, 100, 600, False), (14, None, None, True)])
def test_when_the_calories_are_the_work(kcal, watts, seconds, want):
    assert parser.work_as_calories(kcal, track(watts=100), watts, seconds) is want
    assert parser.work_as_calories(kcal, track(), watts, seconds) is False      # no power stream to tell by


# ---------- distance ----------
def test_a_track_with_no_distance_gets_its_own(monkeypatch):
    before = fit(monkeypatch, [{**p, 'distance': 0.0} for p in points()], total_distance=0, total_elapsed_time=600, total_timer_time=600)
    assert before['distance'] == pytest.approx(3000, abs=5) and before['averageSpeed'] == pytest.approx(5, abs=.02)
    assert before['maxSpeed'] == pytest.approx(5, abs=.1)
    assert before['autoFixes']['file_figures']['before'] == {'distance': 0}
    assert before['id'] == parser._stable_id(__import__('datetime').datetime(2026, 5, 1, 9, tzinfo=__import__('datetime').timezone.utc), 0)


@pytest.mark.parametrize('streams, sport, want', [
    (track(distance=[0.0] * 61), 'Run', 3000), (track(distance=[0.0] * 61), 'Yoga', 0), (track(), 'Run', 0),
    (track(mps=0.05, distance=[0.0] * 61), 'Walk', 0),                 # 30 m of GPS noise
    ({'time': {'data': [0, 60]}, 'distance': {'data': [0, 0]}}, 'Run', 0)])
def test_the_distance_of_a_track(streams, sport, want):
    assert parser.distance_of_track(streams, sport) == pytest.approx(want, abs=5)


# ---------- average speed ----------
def test_an_average_without_the_stops_gives_the_moving_time_of_the_track(monkeypatch):
    stopped = points() + [{'t': 640, 'lat': 50.6 + 3000 / 111_195, 'distance': 3000.0}]
    s = dict(total_distance=3000.0, total_elapsed_time=640, total_timer_time=640)
    act = fit(monkeypatch, stopped, avg_speed=5.0, **s)                   # its timer counted the 40 s stop, its average did not
    assert (act['movingTime'], act['averageSpeed']) == (600, 5.0)
    act = fit(monkeypatch, [dict(p) for p in points()] + [{'t': 640, 'lat': 50.6 + 3000 / 111_195, 'distance': 3000.0}], avg_speed=4.69, **s)
    assert (act['movingTime'], act['averageSpeed']) == (640, 4.69)     # near enough: the device's own
    act = fit(monkeypatch, points(), avg_speed=2.0, **SESSION)          # over a longer time than it moved
    assert (act['movingTime'], act['averageSpeed']) == (600, 5.0)


def test_a_pool_swim_keeps_its_own_average():
    assert parser.average_disagrees(0.9, 1000, 1500, 'PoolSwim') == 0 and parser.average_disagrees(0.9, 1000, 1500, 'Run') == pytest.approx(1.35)


def test_garmins_average_over_its_timer():
    a = {'activityType': {'typeKey': 'walking'}, 'distance': 2400, 'duration': 4800, 'movingDuration': 2000, 'elapsedDuration': 4800, 'averageSpeed': 0.5}
    assert garmin._from_summary(a)['averageSpeed'] == pytest.approx(1.2)
    assert garmin._from_summary({**a, 'averageSpeed': 1.21})['averageSpeed'] == 1.21
    assert garmin._from_summary({**a, 'activityType': {'typeKey': 'lap_swimming'}})['averageSpeed'] == 0.5


# ---------- heights ----------
@pytest.mark.parametrize('was, now', [
    ([10508.0, 10508.0, 12.0, 13.0], [None, None, 12.0, 13.0]), ([12.0, 13.0], [12.0, 13.0]), ([], []),
    ([12.0, 9100.0, 9200.0, 9300.0, 9400.0, 9500.0, 9600.0], [12.0, 9100.0, 9200.0, 9300.0, 9400.0, 9500.0, 9600.0])])   # a barometer that swings
def test_heights_a_barometer_did_not_give(was, now):
    assert parser.without_stuck_heights(was) == now


def test_a_file_without_the_false_heights(monkeypatch):
    pts = [{**p, 'altitude': 10508.0 if i < 20 else 100.0 + i} for i, p in enumerate(points())]
    assert json.loads(fit(monkeypatch, pts, **SESSION)['streams'])['altitude']['data'][:22] == [120.0] * 21 + [121.0]
    assert 'altitude' not in json.loads(fit(monkeypatch, [{**p, 'altitude': 10508.0} for p in points()], **SESSION)['streams'])


# ---------- what was saved before ----------
def _saved(db, act_id):
    r = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    return {k: r[k] for k in ('distance', 'movingTime', 'averageSpeed', 'maxSpeed', 'calories', 'caloriesRaw')}


def test_the_repair_once_with_undo(db):  # noqa: F811
    def add(name, st, dist=3000, moving=600, elapsed=600, **cols):
        _ins(db, name, dist=dist, moving=moving, streams=st)
        cols = {'elapsedTime': elapsed, 'startLat': 50.6, **cols}
        db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in cols)} WHERE id=?", [*cols.values(), name])
    stop = track()
    for k, v in (('time', 640), ('distance', 3000.0), ('latlng', stop['latlng']['data'][-1])):
        stop[k]['data'] = stop[k]['data'] + [v]
    db.execute('UPDATE Settings SET calorieAdjustPct=10')
    add('imp_kcal', track(watts=100), averageWatts=100, calories=14, averageSpeed=5)
    add('imp_raw', track(watts=100), averageWatts=100, calories=12.6, caloriesRaw=14, averageSpeed=5)
    add('imp_fine', track(watts=100), averageWatts=100, calories=60, averageSpeed=5)
    add('garmin_0km', track(distance=[0.0] * 61), dist=0, averageSpeed=0, maxSpeed=0)
    add('garmin_stops', stop, moving=640, elapsed=640, averageSpeed=5)
    add('garmin_avg', track(), averageSpeed=2)
    add('garmin_swim', track(), averageSpeed=7, sportType='PoolSwim')
    add('imp_high', track(altitude=[10508.0] * 20 + [100.0] * 41), averageSpeed=5)
    add('f1_kcal', track(watts=100), averageWatts=100, calories=14, averageSpeed=5, riderId=2)
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
    db.execute('UPDATE Settings SET fileFiguresDone=0')
    was = {r['id']: _saved(db, r['id']) for r in db.execute('SELECT id FROM Activity').fetchall()}
    res = file_figures.repair(db)
    assert {f[0]: f[2] for f in res['fixed']} == {'imp_kcal': {'calories': 59}, 'imp_raw': {'calories': 59}, 'garmin_stops': {'movingTime': 600},
                                                  'garmin_0km': {'distance': pytest.approx(3000, abs=5)}}
    assert res['averages'] == res['heights'] == 1
    now = {i: _saved(db, i) for i in was}
    assert (now['imp_kcal']['calories'], now['imp_kcal']['caloriesRaw']) == (59, None)         # from before the adjustment: not adjusted
    assert (now['imp_raw']['calories'], now['imp_raw']['caloriesRaw']) == (53.1, 59)
    assert now['garmin_avg']['averageSpeed'] == now['garmin_stops']['averageSpeed'] == 5 and now['garmin_0km']['maxSpeed'] == pytest.approx(5, abs=.1)
    assert all(now[i] == was[i] for i in ('imp_fine', 'garmin_swim', 'f1_kcal', 'imp_high'))
    assert stream_store.load(db, 'imp_high')['altitude']['data'] == [100.0] * 61
    assert file_figures.repair(db) == {'ran': False}
    for i in ('imp_raw', 'garmin_stops', 'garmin_0km'):
        [h] = [h for h in checks.history(db, i) if h['kind'] == 'file_figures']
        assert h['can_undo']
        checks.undo(db, i, 1, h['id'])
        back = _saved(db, i)
        assert {k: back[k] for k in ('distance', 'movingTime', 'calories', 'caloriesRaw')} == {k: was[i][k] for k in ('distance', 'movingTime', 'calories', 'caloriesRaw')}
    db.execute('UPDATE Settings SET fileFiguresDone=0')
    assert file_figures.repair(db)['fixed'] == []                 # kept as recorded


def test_a_climb_of_0_with_false_heights_is_put_right_at_the_same_start(db):  # noqa: F811
    hills = [100.0 + 30 * abs((i / 15) % 2 - 1) for i in range(61)]
    _ins(db, 'imp_hills', dist=3000, moving=600, streams=track(altitude=[10508.0] * 5 + hills[5:]))
    db.execute("UPDATE Activity SET elapsedTime=600, startLat=50.6, averageSpeed=5, totalElevationGain=0 WHERE id='imp_hills'")
    db.execute('UPDATE Settings SET fileFiguresDone=0, trackClimbDone=0')
    db.commit()
    startup_repairs.run(db)
    clean = stream_store.load(db, 'imp_hills')
    assert max(clean['altitude']['data']) <= 130
    climb = db.execute("SELECT totalElevationGain FROM Activity WHERE id='imp_hills'").fetchone()[0]
    assert climb == parser.missing_climb(clean, 'Ride') > 40              # as an import of the file gives it now


def test_the_step_marks_an_empty_database_done(db):  # noqa: F811
    assert database.STEPS[73] == (database._step_74, False)
    db.execute('UPDATE Settings SET fileFiguresDone=0')
    database._step_74(db)
    assert db.execute('SELECT fileFiguresDone FROM Settings').fetchone()[0] == 1


# ---------- readings out of step ----------
def test_a_heart_rate_out_of_step_is_read_again(db):  # noqa: F811
    full = track(heartrate=[100 + i for i in range(61)], cadence=[80] * 61)
    late = dict(full, heartrate={'data': full['heartrate']['data'][20:]}, cadence={'data': [80] * 58}, altitude={'data': [7.0] * 61})
    _ins(db, 'garmin_1', dist=3000, moving=600, streams=late)
    _ins(db, 'garmin_2', dist=3000, moving=600, streams=full)
    assert garmin_changes._out_of_step(db, ['garmin_1', 'garmin_2']) == {'garmin_1'}
    assert reimport.short_channels(late) == ['heartrate'] and reimport.short_channels(full) == []
    saved = db.execute("SELECT * FROM Activity WHERE id='garmin_1'").fetchone()
    act = {'streams': json.dumps(dict(full, altitude={'data': [9.0] * 61})), 'startDate': saved['startDate'], 'startDateLocal': saved['startDateLocal'],
           'distance': saved['distance'], 'movingTime': saved['movingTime'], 'elapsedTime': saved['elapsedTime']}
    assert reimport.propose(db, saved, act, 'Garmin') is False
    now = stream_store.load(db, 'garmin_1')
    assert now['heartrate'] == full['heartrate'] and now['altitude'] == late['altitude'] and now['cadence'] == late['cadence']
    assert garmin_changes._out_of_step(db, ['garmin_1']) == set()


def test_a_part_cropped_here_takes_the_readings_of_that_part(db):  # noqa: F811
    full = track(heartrate=[100 + i for i in range(61)])
    part = {k: {'data': v['data'][30:]} for k, v in full.items()}
    part['time']['data'] = [t - 300 for t in part['time']['data']]
    part['heartrate']['data'] = part['heartrate']['data'][10:]
    _ins(db, 'garmin_1', dist=1500, moving=300, streams=part)
    db.execute("UPDATE Activity SET startDate='2026-05-01T09:05:00', startDateLocal='2026-05-01T10:05:00' WHERE id='garmin_1'")
    saved = db.execute(f"SELECT *, {stream_store.sql()} FROM Activity WHERE id='garmin_1'").fetchone()
    assert reimport.fill_channels(db, saved, {'streams': json.dumps(full), 'startDate': '2026-05-01T09:00:00', 'startDateLocal': '2026-05-01T10:00:00'}) == ['heartrate']
    assert stream_store.load(db, 'garmin_1')['heartrate']['data'] == [130 + i for i in range(31)]
