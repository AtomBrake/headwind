"""The fixes Headwind makes without asking, as kinds of check (services/checks/auto.py, docs/CHECKS-PLAN.md step 5): the distance a speed
sensor made up, a top speed from a spike or a faulty sensor, Strava's climb in place of an impossible one, the moving time from the track and
a ride in Zwift's made-up worlds made indoor. Each fix comes through with its row (auto) and its history entry, from a file as it's read and
from the start-up repairs; an Undo leaves it kept and it isn't fixed again, from any path; the one-off pass (database step 49) finds those
fixed before where what they replaced survives; none is counted in To check, and the lists find them with check=auto."""
import datetime
import json
import sqlite3

import pytest
from flask import Flask

import database
from routes import import_rides
from services import checks, parser
from services import streams as _streams
from services.activity_filters import ActivityFilters
from services.checks import auto, distance, file_climb
from tests.test_sensor_distance import _ride
from tests.test_uplift import app, client  # noqa: F401  (fixtures)

WATOPIA = (-11.70, 166.95)


@pytest.fixture
def db(tmp_path):
    a = Flask('x')
    a.config['DATABASE'] = str(tmp_path / 't.db')
    with a.app_context():
        database.migrate_db()
        d = database.get_db()
        d.row_factory = sqlite3.Row
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        yield d


def _tcx(s, lap_secs=2000, start='2026-05-01T08:00:00Z'):
    t0 = datetime.datetime.fromisoformat(start.replace('Z', '+00:00'))
    pts = ''.join(f'<Trackpoint><Time>{t0 + datetime.timedelta(seconds=t):%Y-%m-%dT%H:%M:%SZ}</Time><Position><LatitudeDegrees>{ll[0]:.7f}'
                  f'</LatitudeDegrees><LongitudeDegrees>{ll[1]}</LongitudeDegrees></Position><DistanceMeters>{d:.1f}</DistanceMeters></Trackpoint>'
                  for t, ll, d in zip(s['time']['data'], s['latlng']['data'], s['distance']['data']))
    return (f'<?xml version="1.0" encoding="UTF-8"?><TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">'
            f'<Activities><Activity Sport="Biking"><Id>{start}</Id><Lap StartTime="{start}"><TotalTimeSeconds>{lap_secs}</TotalTimeSeconds>'
            f'<DistanceMeters>{s["distance"]["data"][-1]:.1f}</DistanceMeters><Track>{pts}</Track></Lap></Activity></Activities>'
            f'</TrainingCenterDatabase>').encode()


def _save(d, act):
    act['_weather'] = None                              # no weather lookup
    import_rides._insert(d, act, 1)
    d.commit()
    return act['id']


def _one(d, act_id, kind):
    got = [h for h in checks.history(d, act_id) if h['kind'] == kind]
    assert len(got) == 1, got
    return got[0]


def _status(d, act_id, kind):
    r = checks.row(d, act_id, kind)
    return r and r['status']


def _ins(d, aid, sport='Ride', dist=16000, moving=2000, top=8.0, at=(50.6, -3.5), raw=None, created=None, streams=None, gain=100):
    d.execute('''INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed,
                 maxSpeed, totalElevationGain, startLat, startLng, rawData, createdAt, updatedAt)
                 VALUES (?, ?, ?, 1, '2026-05-01T08:00:00Z', '2026-05-01T08:00:00', ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, datetime('now')),
                         datetime('now'))''',
              [aid, aid, sport, dist, moving, moving, dist / moving, top, gain, at[0], at[1], json.dumps(raw or {}), created])
    if streams:
        _streams.save(d, aid, json.dumps(streams))


# ---------- as a file is read ----------

def test_a_file_with_a_faulty_sensor_comes_in_with_the_fix_in_its_history_and_an_undo_keeps_it(db):
    a = parser.parse_activity_file('a.tcx', _tcx(_ride()))
    assert set(a['autoFixes']) == {'distance', 'top_speed'} and a['autoFixes']['distance']['before']['distance'] == pytest.approx(24700, abs=1)
    assert a['autoFixes']['top_speed']['before']['maxSpeed'] > 20 > a['maxSpeed']        # the sensor's, read off its distance: not the GPS's 8
    aid = _save(db, a)
    assert _status(db, aid, 'distance') == 'auto'
    h = _one(db, aid, 'distance')
    assert not h['byAthlete'] and h['can_undo'] and h['figures'][0]['before'] == pytest.approx(24700, abs=1)
    assert checks.counts(db, 1) == [] and checks.findings(db, aid, 1) == []           # never asked, never counted
    shown = distance.shown_streams(db, aid, _ride(), 'Ride')
    assert shown['distance']['data'][-1] == pytest.approx(16000, abs=5)                # the charts: without what was made up

    m = checks.undo(db, aid, 1, h['id'])
    assert m.KIND == 'distance' and 'will not correct it again' in m.DONE['undo']
    r = db.execute('SELECT distance, averageSpeed FROM Activity WHERE id=?', [aid]).fetchone()
    assert r['distance'] == pytest.approx(24700, abs=1) and r['averageSpeed'] == pytest.approx(24700 / 2000, abs=0.01)
    assert _status(db, aid, 'distance') == 'kept' and _one(db, aid, 'distance')['undone']
    assert distance.shown_streams(db, aid, _ride(), 'Ride')['distance']['data'][-1] == pytest.approx(24700, abs=1)   # the device's, as kept

    again = parser.parse_activity_file('a.tcx', _tcx(_ride()))                         # read again (a re-import): not offered as a change
    assert import_rides._offer_change(db, again, 'a.tcx') is False
    from services.max_stats import fix_sensor_distance                                 # nor put right by the repair
    db.execute('UPDATE Settings SET sensorDistanceDone=0')
    assert fix_sensor_distance(db) == []


def test_a_moving_time_far_off_the_devices_is_in_the_history_and_a_small_one_isnt(db):
    a = parser.parse_activity_file('a.tcx', _tcx(_ride(fault=()), lap_secs=9))          # a flat battery's 9 s for 2,000 s of riding
    assert a['movingTime'] == 2000 and a['autoFixes'] == {'moving_time': {'before': {'movingTime': 9}, 'after': {'movingTime': 2000}}}
    aid = _save(db, a)
    h = _one(db, aid, 'moving_time')
    assert h['can_undo'] and (h['figures'][0]['before'], h['figures'][0]['after']) == (9, 2000)
    small = parser.parse_activity_file('b.tcx', _tcx(_ride(fault=()), lap_secs=2600, start='2026-05-02T08:00:00Z'))   # auto-pause off, a bit
    assert small['movingTime'] == 2000 and 'autoFixes' not in small


def test_the_repairs_moving_time_is_kept_in_history_and_left_once_kept(db):
    from services import moving_time
    _ins(db, 'flat', moving=9, streams=_ride(fault=()))
    db.execute('UPDATE Settings SET movingTimeFixDone=0')
    assert [f[0] for f in moving_time.repair(db)['fixed']] == ['flat']
    h = _one(db, 'flat', 'moving_time')
    checks.undo(db, 'flat', 1, h['id'])
    assert db.execute("SELECT movingTime FROM Activity WHERE id='flat'").fetchone()[0] == 9 and _status(db, 'flat', 'moving_time') == 'kept'
    db.execute('UPDATE Settings SET movingTimeFixDone=0')
    assert moving_time.repair(db)['fixed'] == []                                        # kept: not put right again


def test_a_spike_top_speed_undoes_to_the_spike_and_isnt_fixed_again(db):
    from services.max_stats import fix_spiky_max_speed
    _ins(db, 'spiky', top=60.0, streams=_ride(fault=()))
    assert fix_spiky_max_speed(db) == 1
    h = _one(db, 'spiky', 'top_speed')
    assert (h['figures'][0]['before'], round(h['figures'][0]['after'], 1)) == (60.0, 8.0) and h['can_undo']
    assert fix_spiky_max_speed(db) == 0                                                 # nothing left: cheap at every start
    checks.undo(db, 'spiky', 1, h['id'])
    assert db.execute("SELECT maxSpeed FROM Activity WHERE id='spiky'").fetchone()[0] == 60.0
    assert _status(db, 'spiky', 'top_speed') == 'kept'
    assert _status(db, 'spiky', 'looks_wrong') == 'open'                               # 216 km/h: "looks wrong" asks about it now
    assert fix_spiky_max_speed(db) == 0                                                 # kept: not put right again at the next start


def test_zwifts_made_up_world_is_made_indoor_and_back_and_kept(db):
    from services import sport_fix
    _ins(db, 'zride', at=WATOPIA)
    assert [m[0] for m in sport_fix.fix_misfiled(db)['moved']] == ['zride']
    h = _one(db, 'zride', 'zwift_sport')
    assert h['figures'][0]['after'] == 'VirtualRide' and h['can_undo']
    checks.undo(db, 'zride', 1, h['id'])
    assert db.execute("SELECT sportType FROM Activity WHERE id='zride'").fetchone()[0] == 'Ride'
    assert _status(db, 'zride', 'zwift_sport') == 'kept'
    assert sport_fix.fix_misfiled(db)['moved'] == []                                    # kept as an outdoor ride


def test_a_zwift_file_is_noted_as_its_read():
    s = _ride(fault=())
    s['latlng']['data'] = [[WATOPIA[0] + i * 1e-6, WATOPIA[1]] for i in range(len(s['latlng']['data']))]
    a = parser.parse_activity_file('z.tcx', _tcx(s))
    assert a['sportType'] == 'VirtualRide' and a['autoFixes']['zwift_sport'] == {'before': {'sportType': 'Ride'}, 'after': {'sportType': 'VirtualRide'}}
    cut = parser.crop(dict(a, elapsedTime=2000), datetime.datetime(2026, 5, 1, 8, 5, tzinfo=datetime.timezone.utc), 600)
    assert cut['cropped'] and set(cut['autoFixes']) == {'zwift_sport'}                  # a crop works the figures out again: only the sport's stays


def test_stravas_figures_drop_the_files_fixes():
    a = parser.parse_activity_file('a.tcx', _tcx(_ride(), lap_secs=9))
    assert set(a['autoFixes']) == {'distance', 'moving_time', 'top_speed'}
    auto.drop(a, 'moving_time', 'distance', 'top_speed')
    assert 'autoFixes' not in a


# ---------- the one-off pass over what was fixed before ----------

def test_the_one_off_pass_finds_what_was_fixed_where_the_original_survives(db):
    s = _ride()
    cut = round(s['distance']['data'][-1] - __import__('services.sensor_distance', fromlist=['x']).made_up_m(s, 'Ride'), 1)
    _ins(db, 'fixed_dist', dist=cut, streams=s)                                         # put right by the import or the once-only repair
    _ins(db, 'stravas', dist=16100, streams=_ride())                                    # put right on Strava: not Headwind's
    fast = _ride()
    fast['velocity_smooth'] = {'data': [29.0 if 800 <= i < 1100 else 8.0 for i in range(len(fast['time']['data']))]}
    _ins(db, 'fixed_top', dist=cut, top=8.0, streams=fast)                              # its top speed taken from the GPS
    _ins(db, 'climb_auto', gain=195, raw={'fileClimb': 41539, 'stravaClimb': 195}, created='2026-11-01 10:00:00')
    _ins(db, 'climb_answer', gain=195, raw={'fileClimb': 41539, 'stravaClimb': 195}, created='2026-09-01 10:00:00')
    db.execute("INSERT INTO ActivityCheck (activityId, kind, status) VALUES ('climb_answer', 'looks_wrong', 'fine')")
    db.commit()
    database._step_49(db)
    db.commit()

    h = _one(db, 'fixed_dist', 'distance')
    assert h['can_undo'] and h['figures'][0]['before'] == pytest.approx(24700, abs=1)
    assert not [x for x in checks.history(db, 'stravas') if x['kind'] == 'distance']
    t = _one(db, 'fixed_top', 'top_speed')
    assert not t['can_undo'] and t['figures'] == [{'column': 'maxSpeed', 'before': None, 'after': 8.0}]   # nothing kept of what it was
    assert _status(db, 'fixed_top', 'top_speed') == 'auto'
    c = _one(db, 'climb_auto', 'file_climb')                                            # saved since 0.7.12: the import's own fix
    assert c['can_undo'] and not c['byAthlete'] and (c['figures'][0]['before'], c['figures'][0]['after']) == (41539, 195)
    a = _one(db, 'climb_answer', 'looks_wrong')                                         # saved before: the athlete's "Use Strava's climb"
    assert a['answer'] == 'strava_climb' and a['byAthlete'] and _status(db, 'climb_answer', 'looks_wrong') == 'fixed'
    assert not db.execute("SELECT 1 FROM Activity WHERE json_extract(rawData, '$.fileClimb') IS NOT NULL").fetchone()

    note = db.execute("SELECT result FROM TaskLog WHERE task=?", [auto.TASK]).fetchone()[0]
    assert '2 activities with distance from the GPS' in note and 'climb from Strava' in note and "cannot undo the correction" in note
    assert auto.migrate(db) == {'distance': 0, 'top_speed': 0} and file_climb.migrate(db) == {'auto': 0, 'answer': 0}   # once

    checks.undo(db, 'climb_auto', 1, c['id'])
    assert db.execute("SELECT totalElevationGain FROM Activity WHERE id='climb_auto'").fetchone()[0] == 41539
    assert _status(db, 'climb_auto', 'file_climb') == 'kept'


def test_the_lists_find_what_was_fixed_by_which_fix(db):
    _ins(db, 'd')
    _ins(db, 't')
    _ins(db, 'plain')
    auto.note(db, 'd', 'distance', {'distance': 24700}, {'distance': 16000})
    auto.note(db, 't', 'top_speed', {'maxSpeed': 60.0}, {'maxSpeed': 8.0})
    assert auto.note(db, 't', 'top_speed', {'maxSpeed': 60.0}, {'maxSpeed': 8.0}) is None     # the same fix twice: once in its history

    def ids(**args):
        conds = ActivityFilters(args).sql()
        return sorted(r[0] for r in db.execute('SELECT id FROM Activity a WHERE ' + ' AND '.join(conds)))
    assert ids(check='auto') == ['d', 't'] and ids(check='auto', why='top_speed') == ['t']
    assert 'distance' not in dict((k, l) for k, l, _ in ActivityFilters({}).check_choices)    # not a question of its own
    checks.undo(db, 't', 1, _one(db, 't', 'top_speed')['id'])
    assert ids(check='auto') == ['d'] and ids(check='kept') == ['t']


def test_kinds_order_and_registration():
    kinds = list(checks.kinds())
    assert kinds[:3] == ['sport', 'merged_gear', 'zwift_sport'] and kinds.index('file_climb') < kinds.index('climb') and kinds[-1] == 'looks_wrong'
    assert list(checks.asked()) == ['sport', 'merged_gear', 'climb', 'uplift', 'looks_wrong']
    assert database.STEPS[48] == (database._step_49, False) and database.LATEST >= 49


# ---------- the page and the Tasks page ----------

def test_the_changes_card_undoes_it_and_the_tasks_page_links_to_the_list(app, client):  # noqa: F811
    with app.app_context():
        d = database.get_db()
        _ins(d, 'spiky', top=60.0, streams=_ride(fault=()))
        since = auto.last_change_id(d)
        from services.max_stats import fix_spiky_max_speed
        fix_spiky_max_speed(d)
        auto.notice(d, since)
        d.commit()
        change = _one(d, 'spiky', 'top_speed')['id']
    page = client.get('/activities/spiky').get_data(as_text=True)
    assert 'Top speed from the GPS' in page and 'Done automatically' in page and f'/changes/{change}/undo' in page
    assert 'spiky' in client.get('/activities?check=auto&why=top_speed').get_data(as_text=True)
    tasks = client.get('/settings/status').get_data(as_text=True)
    assert '1 top speed calculated again from the recording, because of a GPS spike' in tasks and 'check=auto' in tasks and 'See them' in tasks
    r = client.post(f'/activities/spiky/changes/{change}/undo', follow_redirects=True)
    assert "Headwind will not correct it again" in r.get_data(as_text=True)
    with app.app_context():
        assert _status(database.get_db(), 'spiky', 'top_speed') == 'kept'
