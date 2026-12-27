"""Strava's moving time when it counted every stop (parser.strava_counted_stops): what the test takes and leaves, the Strava import, the once-only
repair of what's stored (services/moving_time.repair_stravas, Settings.stravaMovingDone), its Undo, and importing the export again."""
import datetime
import json

import pytest

import database
from services import checks, reimport, uplift
from services import streams as _streams
from services.checks.moving_time import WHAT_STRAVA
from services.moving_time import repair_stravas
from services.parser import estimate_ride_calories, strava_counted_stops, track_moving_time
from tests.test_checks_auto import db  # noqa: F401  (a fixture)
from tests.test_reimport import run_import, strava_zip
from tests.test_uplift import UPLIFT_DAY, add

M_LAT = 1 / 111_320.0


def track(*legs):
    """Streams from legs of (seconds, m/s, seconds between points)."""
    t, d = [0], [0.0]
    for secs, mps, every in legs:
        for _ in range(int(secs / every)):
            t.append(t[-1] + every)
            d.append(d[-1] + mps * every)
    return {'time': {'data': t}, 'distance': {'data': d}, 'latlng': {'data': [[52.4 + x * M_LAT, -1.7] for x in d]}, 'altitude': {'data': [50.0] * len(t)}}


STOPPY = track(*[(600, 5.0, 10), (300, 0.01, 300)] * 4)             # 2,400 s moving; four stops of 5 minutes with no points: 3,600 s in all
MOVING, ELAPSED, DIST = 2400, 3600, 12012.0


# ---------- the test ----------

def test_a_whole_elapsed_time_with_long_gaps_standing_still_is_the_tracks():
    assert track_moving_time(STOPPY) == MOVING
    assert strava_counted_stops(ELAPSED, STOPPY, ELAPSED, 'Ride', DIST) == MOVING


@pytest.mark.parametrize('strava, takes', [(3600, True), (3564, True), (3563, False), (3000, False), (0, False), (None, False)])
def test_stravas_must_be_99_percent_of_the_elapsed_time(strava, takes):
    assert bool(strava_counted_stops(strava, STOPPY, ELAPSED, 'Ride', DIST)) == takes


@pytest.mark.parametrize('stop, takes', [(300, False), (301, True)])          # 2,400 x 1.1 + 60 = 2,700: over it, not at it
def test_stravas_must_be_over_the_tracks_by_the_slack(stop, takes):
    s = track((2400, 5.0, 10), (stop, 0.0, stop))
    assert bool(strava_counted_stops(2400 + stop, s, 2400 + stop, 'Ride')) == takes


@pytest.mark.parametrize('every, takes', [(29, False), (30, True)])
def test_only_gaps_of_30_seconds_are_stops(every, takes):
    s = track((2400, 5.0, 10), (every * 30, 0.0, every))
    total = s['time']['data'][-1]
    assert bool(strava_counted_stops(total, s, total, 'Ride')) == takes


@pytest.mark.parametrize('mps, takes', [(0.29, True), (0.31, False)])
def test_a_gap_covered_faster_than_a_standstill_isnt_a_stop(mps, takes):
    s = track((2400, 5.0, 10), (1200, mps, 300))
    assert bool(strava_counted_stops(ELAPSED, s, ELAPSED, 'Ride')) == takes


@pytest.mark.parametrize('gaps, takes', [(600, True), (570, False)])          # 1,200 s over the track's: 600 s of it in gaps is half
def test_the_gaps_must_be_half_the_difference(gaps, takes):
    s = track((2400, 5.0, 10), (gaps, 0.0, 30), (1200 - gaps, 0.2, 10))
    assert bool(strava_counted_stops(ELAPSED, s, ELAPSED, 'Ride')) == takes


def test_slow_movement_is_left_to_strava():
    s = track((2400, 1.2, 10), (1200, 0.25, 10))                       # a walk with a scramble in it: slow, but points all the way
    assert strava_counted_stops(ELAPSED, s, ELAPSED, 'Walk') is None


@pytest.mark.parametrize('sport', ['Swim', 'OpenWaterSwim', 'Kitesurf', 'Surfing', 'StandUpPaddling', 'Rowing', 'Kayaking'])
def test_never_on_the_water(sport):
    assert strava_counted_stops(ELAPSED, STOPPY, ELAPSED, sport, DIST) is None


def test_a_track_that_misses_most_of_the_distance_says_nothing():
    lost = track((60, 3.0, 10), (4140, 0.05, 1380))                    # 11.8 km run, and the GPS found 190 m of it
    assert strava_counted_stops(4200, lost, 4200, 'Run', 11780) is None


@pytest.mark.parametrize('streams', [{}, {'time': {'data': [0, 600]}}, {'time': {'data': [0, 600]}, 'distance': {'data': [None, 5]}},
                                     {'time': {'data': [0, 600]}, 'latlng': {'data': [None, [50, 1]]}}])
def test_a_track_that_cant_be_read_leaves_stravas(streams):
    assert strava_counted_stops(600, streams, 600, 'Ride') is None


# ---------- the import ----------

def gpx(s, day=4):
    t0 = datetime.datetime(2026, 7, day, 9)
    return ('<?xml version="1.0"?><gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Tour</name><trkseg>'
            + ''.join(f'<trkpt lat="{ll[0]:.7f}" lon="{ll[1]}"><ele>50</ele><time>{t0 + datetime.timedelta(seconds=t):%Y-%m-%dT%H:%M:%SZ}</time></trkpt>'
                      for t, ll in zip(s['time']['data'], s['latlng']['data'])) + '</trkseg></trk></gpx>')


def export(moving=ELAPSED, sport='Ride', elapsed=ELAPSED, name='Tour'):
    return strava_zip([f'101,"Jul 4, 2026, 9:00:00 AM",{name},{sport},{elapsed},12.01,{moving},{elapsed},{DIST},activities/101.gpx\n'],
                      [('activities/101.gpx', gpx(STOPPY))])


@pytest.fixture(autouse=True)
def no_weather(monkeypatch):
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)


def ride(d, aid='101'):
    return d.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()


def fix_of(d, aid='101'):
    return next((h for h in checks.history(d, aid) if h['kind'] == 'moving_time'), None)


def again(d, z):
    """Import the export again, its files read again, as after a release that reads files differently."""
    d.execute('DELETE FROM ImportSeen')
    d.commit()
    return run_import(d, z)


def test_the_import_takes_the_tracks_and_says_so_in_the_history(db):  # noqa: F811
    assert run_import(db, export())['imported'] == 1
    r = ride(db)
    assert r['movingTime'] == MOVING and r['averageSpeed'] == pytest.approx(DIST / MOVING, abs=0.001)
    assert 'stravaMoving' not in json.loads(r['rawData'])
    h = fix_of(db)
    assert h['what'] == WHAT_STRAVA and h['can_undo'] and not h['byAthlete']
    assert h['figures'] == [{'column': 'movingTime', 'before': ELAPSED, 'after': MOVING}]
    assert again(db, export())['changed'] == 0 and ride(db)['movingTime'] == MOVING


def test_the_import_leaves_the_others_as_strava_has_them(db):  # noqa: F811
    for kw in ({'moving': 3000}, {'sport': 'Kayaking'}):
        run_import(db, export(**kw))
        assert json.loads(ride(db)['rawData'])['stravaMoving'] == ride(db)['movingTime'] == kw.get('moving', ELAPSED) and fix_of(db) is None
        db.execute('DELETE FROM Activity')
        db.commit()


def test_the_import_judges_by_the_elapsed_time_it_saves(db):  # noqa: F811
    """activities.csv's elapsed time can be longer than the file's, which is the one saved and so the one the repair has: they must agree."""
    run_import(db, export(elapsed=ELAPSED + 200))                       # 3,600 of 3,800 s: 95% of Strava's, all of the file's
    assert ride(db)['elapsedTime'] == ELAPSED and ride(db)['movingTime'] == MOVING


# ---------- the repair ----------

def stored(d, aid='101', moving=ELAPSED, elapsed=ELAPSED, sport='Ride', raw=None, streams=STOPPY, kcal=None, rider=1):
    """An activity as an import before this saved it: Strava's moving time, marked as Strava's."""
    d.execute('''INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed,
                 maxSpeed, totalElevationGain, rawData, calories, caloriesRaw, createdAt, updatedAt)
                 VALUES (?, 'Tour', ?, ?, ?, '2026-07-04T09:00:00Z', '2026-07-04T10:00:00', ?, ?, ?, ?, 8, 0, ?, ?, ?, '2026-07-05 08:00:00', 'then')''',
              [aid, sport, sport, rider, DIST, moving, elapsed, DIST / moving,
               json.dumps({'stravaMoving': moving, 'stravaClimb': 5} if raw is None else raw), kcal, kcal])
    _streams.save(d, aid, json.dumps(streams))
    d.commit()


def repaired(d):
    d.execute('UPDATE Settings SET stravaMovingDone=0')
    return repair_stravas(d)['fixed']


def test_the_repair_puts_right_what_an_earlier_import_saved_once(db):  # noqa: F811
    stored(db)
    assert repaired(db) == [('101', 'Tour', ELAPSED, MOVING)]
    r = ride(db)
    assert r['movingTime'] == MOVING and r['averageSpeed'] == pytest.approx(DIST / MOVING, abs=0.001) and r['updatedAt'] != 'then'
    assert json.loads(r['rawData']) == {'stravaClimb': 5}
    assert fix_of(db)['what'] == WHAT_STRAVA and checks.row(db, '101', 'moving_time')['status'] == 'auto'
    assert repair_stravas(db) == {'ran': False}
    assert repaired(db) == [] and len(checks.history(db, '101')) == 1
    run_import(db, export())                                            # the same export again: nothing to offer, and no mark of Strava's
    assert ride(db)['movingTime'] == MOVING and json.loads(ride(db)['rawData']).get('stravaMoving') is None
    assert not db.execute('SELECT 1 FROM ImportChange').fetchone()


def test_the_repair_leaves_the_rest(db):  # noqa: F811
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'http://sam.invalid', 't', 2)")
    stored(db, 'partly', moving=3000)
    stored(db, 'water', sport='Kayaking')
    stored(db, 'walk', sport='Walk', streams=track((2400, 5.0, 10), (1200, 0.25, 10)))
    stored(db, 'device', raw={})                                         # not Strava's figure: a device's, or typed in
    stored(db, 'changed', raw={'stravaMoving': 3000})                    # no longer Strava's
    stored(db, 'friend', rider=2)
    before = [tuple(r) for r in db.execute('SELECT * FROM Activity ORDER BY id')]
    assert repaired(db) == [] and [tuple(r) for r in db.execute('SELECT * FROM Activity ORDER BY id')] == before


def test_undo_puts_stravas_back_for_good(db):  # noqa: F811
    stored(db)
    repaired(db)
    checks.undo(db, '101', 1, fix_of(db)['id'])
    r = ride(db)
    assert r['movingTime'] == ELAPSED and r['averageSpeed'] == pytest.approx(DIST / ELAPSED, abs=0.001)
    assert checks.row(db, '101', 'moving_time')['status'] == 'kept'
    assert repaired(db) == [] and ride(db)['movingTime'] == ELAPSED
    assert again(db, export())['changed'] == 0                           # nor offered as a change
    assert ride(db)['movingTime'] == ELAPSED
    from services.moving_time import repair, repair_paused
    db.execute('UPDATE Settings SET movingTimeFixDone=0, movingTimePausedDone=0')
    assert repair(db)['fixed'] == repair_paused(db)['fixed'] == []


def test_undone_a_change_taken_from_the_file_keeps_the_time_and_its_speed(db):  # noqa: F811
    stored(db)
    repaired(db)
    checks.undo(db, '101', 1, fix_of(db)['id'])
    db.execute('UPDATE Activity SET totalElevationGain=900')             # something else differs from the file
    db.execute("UPDATE Activity SET distance=9000")
    assert again(db, export())['changed'] == 1
    assert [x['label'] for x in json.loads(db.execute('SELECT diffs FROM ImportChange').fetchone()[0])] == ['Distance']
    assert reimport.resolve(db, '101', 'replace')
    r = ride(db)
    assert r['movingTime'] == ELAPSED and r['averageSpeed'] == pytest.approx(DIST / ELAPSED, abs=0.001)


def test_a_change_waiting_from_an_earlier_import_cant_bring_it_back(db):  # noqa: F811
    stored(db, moving=MOVING, raw={})                                    # the track's already, and the old import offered Strava's
    act = {'id': '101', 'sportType': 'Ride', 'distance': DIST, 'movingTime': ELAPSED, 'elapsedTime': ELAPSED, 'averageSpeed': DIST / ELAPSED,
           'rawData': json.dumps({'stravaMoving': ELAPSED}), 'streams': json.dumps(STOPPY)}
    assert reimport.propose(db, ride(db), act, 'Strava export')
    assert repaired(db) == [] and not db.execute('SELECT 1 FROM ImportChange').fetchone()
    db.execute('UPDATE Activity SET distance=9000')                      # and with something else to offer, that stays
    assert reimport.propose(db, ride(db), act, 'Strava export')
    repaired(db)
    assert [x['label'] for x in json.loads(db.execute('SELECT diffs FROM ImportChange').fetchone()[0])] == ['Distance']
    assert reimport.resolve(db, '101', 'replace')
    r = ride(db)
    assert r['movingTime'] == MOVING and r['distance'] == DIST and 'stravaMoving' not in json.loads(r['rawData'])


def test_a_sport_changed_here_is_the_one_judged(db):  # noqa: F811
    stored(db, sport='Kayaking')                                         # a ride on Strava: the import and the repair both leave it
    assert repaired(db) == [] and again(db, export())['changed'] == 0 and ride(db)['movingTime'] == ELAPSED


def test_calories_estimated_from_the_moving_time_follow_it(db):  # noqa: F811
    db.execute("INSERT INTO WeightLog (riderId, logDate, weightKg) VALUES (1, '2026-07-03', 80), (1, '2026-07-04', 82), (1, '2026-12-01', 70)")
    old, new = estimate_ride_calories(DIST, ELAPSED, 81), estimate_ride_calories(DIST, MOVING, 81)
    stored(db, 'estimated', kcal=old)
    stored(db, 'measured', kcal=old + 7)
    repaired(db)
    kcal = {r['id']: (r['calories'], r['caloriesRaw']) for r in db.execute('SELECT id, calories, caloriesRaw FROM Activity')}
    assert old != new and kcal == {'estimated': (new, new), 'measured': (old + 7, old + 7)}
    checks.undo(db, 'estimated', 1, fix_of(db, 'estimated')['id'])
    assert ride(db, 'estimated')['calories'] == old


def test_an_uplift_day_is_put_right_as_recorded(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    monkeypatch.setattr('services.segments.rescan_activity', lambda *_: None)
    s = add(db, 'park', UPLIFT_DAY)
    t, d = s['time']['data'], s['distance']['data']                      # and an hour at the café at the end, with no points
    for k, v in s.items():
        v['data'] = v['data'] + [v['data'][-1]]
    t[-1:] = [t[-1]]
    s['time']['data'][-1] = t[-1] + 3600
    _streams.save(db, 'park', s)
    whole, on_track = s['time']['data'][-1], track_moving_time(s)
    db.execute('UPDATE Activity SET movingTime=?, elapsedTime=?, averageSpeed=distance/?, rawData=?, createdAt=?',
               [whole, whole, whole, json.dumps({'stravaMoving': whole}), '2026-08-02'])
    db.commit()
    checks.answer(db, 'park', 1, 'uplift', 'uplift')
    day = ride(db, 'park')['movingTime']
    assert repaired(db) == [('park', 'park', whole, on_track)]
    r = ride(db, 'park')
    rec = uplift.recorded(r)
    assert rec['movingTime'] == on_track and rec['averageSpeed'] == pytest.approx(d[-1] / on_track, abs=0.001)
    assert r['movingTime'] == day                                        # the track's off the lifts all along (services/uplift.shares)
    assert r['averageSpeed'] == pytest.approx(r['distance'] / r['movingTime'], abs=0.001)
    assert fix_of(db, 'park')['can_undo']
    checks.undo(db, 'park', 1, fix_of(db, 'park')['id'])
    r = ride(db, 'park')
    assert uplift.recorded(r)['movingTime'] == whole and r['movingTime'] == day
    assert uplift.recorded(r)['averageSpeed'] == pytest.approx(d[-1] / whole, abs=0.001)


def test_the_start_up_repair_runs_once_and_says_so(db):  # noqa: F811
    stored(db)
    db.execute('UPDATE Settings SET stravaMovingDone=0')
    db.commit()
    database.migrate_db()
    said = db.execute("SELECT result FROM TaskLog WHERE task='startup:fixed_without_asking'").fetchall()
    assert len(said) == 1 and 'counted every stop' in said[0][0]
    assert ride(db)['movingTime'] == MOVING
    database.migrate_db()
    assert len(checks.history(db, '101')) == 1


def test_the_step_that_adds_the_flag(db):  # noqa: F811
    step = next(f for f, _ in database.STEPS if 'stravaMovingDone' in (f.__doc__ or ''))     # by what it does: its number may move
    for rows, want in ((0, 1), (1, 0)):
        db.execute('ALTER TABLE Settings DROP COLUMN stravaMovingDone')
        if rows:
            stored(db)
        step(db)
        step(db)
        assert db.execute('SELECT stravaMovingDone FROM Settings WHERE id=1').fetchone()[0] == want
