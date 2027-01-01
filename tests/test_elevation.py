"""Terrain elevation comparisons and reversible corrections; mocked terrain data, no network."""
import json

import pytest
from flask import Flask

import database
from services import checks, elevation
from services import streams as _streams
from tests.test_planned_routes import app, client      # noqa: F401  (fixtures: an app with a run, 'run1', and a signed-in client)


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 'elevation.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id, elevationCheckOptIn) VALUES (1, 0)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rob', 1)")
        d.commit()
        yield d


def add_activity(db, activity_id='a', altitude=None, gain=550):
    count = 8
    streams = {
        'latlng': {'data': [[51.5, -0.12 + i * 0.0009] for i in range(count)]},
        'distance': {'data': [i * 100.0 for i in range(count)]},
    }
    if altitude is not None:
        streams['altitude'] = {'data': altitude}
    db.execute('''INSERT INTO Activity (id, name, sportType, startDateLocal, totalElevationGain, riderId)
                  VALUES (?, 'Test activity', 'Ride', '2021-04-18T12:00:00', ?, 1)''', [activity_id, gain])
    _streams.save(db, activity_id, streams)
    return streams


def check_row(db, activity_id, ground_gain=40):
    db.execute('''INSERT INTO ActivityCheck (activityId, kind, status, detail)
                  VALUES (?, 'climb', 'open', ?)''',
               [activity_id, json.dumps({'ground_gain_m': ground_gain})])
    streams = _streams.load(db, activity_id)
    streams['altitudeGround'] = {'data': [float(i * 5) for i in range(8)]}
    _streams.save(db, activity_id, streams)
    db.commit()


def test_relative_changes_ignore_constant_height_offset(monkeypatch):
    coords = [[51.5, -0.12 + i * 0.0009] for i in range(8)]
    terrain = [0, 0, 10, 25, 40, 35, 20, 10]
    streams = {'latlng': {'data': coords}, 'distance': {'data': [i * 100 for i in range(8)]},
               'altitude': {'data': [v + 720 for v in terrain]}}

    def dem(points):
        samples = []
        for point in points:
            along = (point['lng'] - coords[0][1]) / (coords[-1][1] - coords[0][1]) * 700
            samples.append(elevation._interpolate(along, list(zip(range(0, 701, 100), terrain))))
        return samples

    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: dem(points))

    result, ground = elevation._terrain_report(streams, None)

    assert result['median_offset_m'] == 720
    assert result['recorded_gain_m'] == result['ground_gain_m']
    assert result['reasons'] == []
    assert len(ground) == len(coords)


def test_smoothing_keeps_a_small_cumulative_climb():
    gain, loss = elevation._gain_loss([i * 0.5 for i in range(17)])
    assert gain == 8 and loss == 0


def test_incomplete_terrain_coverage_is_not_offered_as_a_correction(monkeypatch):
    coords = [[51.5, -0.12 + i * 0.0009] for i in range(8)]
    streams = {'latlng': {'data': coords}, 'distance': {'data': [i * 100 for i in range(8)]},
               'altitude': {'data': [100 + i * 100 for i in range(8)]}}
    monkeypatch.setattr(elevation, 'fetch_elevation_m',
                        lambda points, **kw: [0, 0] + [None] * (len(points) - 2))

    with pytest.raises(elevation.NotComparable, match='The minimum is 80%'):
        elevation._terrain_report(streams, None)


def test_large_relative_climb_mismatch_and_flat_recording_are_flagged(monkeypatch):
    coords = [[51.5, -0.12 + i * 0.0009] for i in range(8)]
    streams = {'latlng': {'data': coords}, 'distance': {'data': [i * 100 for i in range(8)]},
               'altitude': {'data': [100 + i * 100 for i in range(8)]}}
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [0] * len(points))

    result, _ = elevation._terrain_report(streams, None)

    assert result['recorded_gain_m'] > 500
    assert result['ground_gain_m'] == 0
    assert 'large_climb_difference' in result['reasons']

    streams['altitude']['data'] = [0] * 8
    result, _ = elevation._terrain_report(streams, None)
    assert 'recorded_altitude_flat' in result['reasons']
    assert 'recorded_altitude_all_zero' in result['reasons']


def test_privacy_zone_samples_are_not_sent(monkeypatch):
    coords = [[51.5, -0.12 + i * 0.0009] for i in range(8)]
    streams = {'latlng': {'data': coords}, 'distance': {'data': [i * 100 for i in range(8)]},
               'altitude': {'data': [100 + i for i in range(8)]}}
    requested = []

    class Hider:
        @staticmethod
        def inside(lat, lng):
            return -0.1175 < lng < -0.115

    def terrain(points):
        requested.extend(points)
        return [10] * len(points)

    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: terrain(points))
    elevation._terrain_report(streams, Hider())

    assert requested
    assert all(not Hider.inside(p['lat'], p['lng']) for p in requested)


def test_correction_keeps_recorded_values_and_can_be_undone(db, monkeypatch):
    original = [100, 105, 110, 115, 120, 115, 110, 105]
    add_activity(db, altitude=original, gain=550)
    check_row(db, 'a')
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)

    assert elevation.apply(db, 'a', 1)
    row = db.execute("SELECT totalElevationGain, elevationGainRecorded, elevationSource FROM Activity WHERE id='a'").fetchone()
    streams = _streams.load(db, 'a')
    assert tuple(row) == (40.0, 550.0, 'ground')
    assert streams['altitudeRecorded']['data'] == original
    assert streams['altitude']['data'] == [float(i * 5) for i in range(8)]
    assert 'altitudeGround' not in streams                         # it's the altitude now, not kept twice

    assert elevation.revert(db, 'a', 1)
    row = db.execute("SELECT totalElevationGain, elevationGainRecorded, elevationSource FROM Activity WHERE id='a'").fetchone()
    streams = _streams.load(db, 'a')
    assert tuple(row) == (550.0, None, 'recorded')
    assert streams['altitude']['data'] == original
    assert streams['altitudeGround']['data'] == [float(i * 5) for i in range(8)]     # to apply again
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()[0] == 'open'


def test_undo_restores_absence_of_recorded_altitude(db, monkeypatch):
    add_activity(db, altitude=None, gain=0)
    check_row(db, 'a')
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)

    assert elevation.apply(db, 'a', 1)
    assert _streams.load(db, 'a')['altitude']['data']
    assert elevation.revert(db, 'a', 1)
    assert 'altitude' not in _streams.load(db, 'a')


def test_replacement_import_discards_a_stale_terrain_correction(db, monkeypatch):
    add_activity(db, altitude=[100 + i for i in range(8)])
    check_row(db, 'a')
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    assert elevation.apply(db, 'a', 1)
    replacement = json.dumps({'altitude': {'data': [200 + i for i in range(8)]},
                              'altitudeGround': {'data': [0] * 8}, 'altitudeRecorded': {'data': [100] * 8}})

    from services import reimport
    reimport.ensure_schema(db)
    act_json, act_streams = _streams.apart({'totalElevationGain': 640, 'streams': replacement})
    db.execute('''INSERT INTO ImportChange (activityId, riderId, activityName, source, diffs, act, streams)
                  VALUES ('a', 1, 'Test activity', 'FIT', '[]', ?, ?)''', [act_json, act_streams])

    assert reimport.resolve(db, 'a', 'replace')
    streams = _streams.load(db, 'a')
    assert 'altitudeGround' not in streams and 'altitudeRecorded' not in streams
    assert tuple(db.execute("SELECT totalElevationGain, elevationSource, elevationGainRecorded FROM Activity WHERE id='a'").fetchone()) == \
        (640.0, 'recorded', None)
    assert not db.execute("SELECT 1 FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()


def test_backfill_does_not_send_coordinates_without_opt_in(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    monkeypatch.setattr(elevation, 'inspect', lambda *_: pytest.fail('must not inspect without opt-in'))

    assert elevation.backfill_missing(db, 1, pause=0) == (0, 0)


def test_daily_request_budget_stops_before_another_external_call(db, monkeypatch):
    day = elevation.datetime.now(elevation.timezone.utc).date().isoformat()
    db.execute('INSERT INTO ElevationRequestDay (day, requests) VALUES (?, ?)', [day, elevation.MAX_DAILY_REQUESTS])
    db.commit()

    def unexpected(*args, **kwargs):
        pytest.fail('must stop before another request')

    monkeypatch.setattr(elevation.requests, 'get', unexpected)
    with pytest.raises(elevation.ElevationQuotaExceeded):
        elevation.fetch_elevation_m([{'lat': 51.5, 'lng': -0.12}], db=db)


def _opt_in(db):
    db.execute('UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1')
    db.commit()


def test_a_check_that_finds_nothing_keeps_no_terrain_profile(db, monkeypatch):
    add_activity(db, altitude=[100 + i for i in range(8)])
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [100 + i for i in range(len(points))])

    assert elevation.inspect(db, 'a', 1)['status'] == 'fine'
    assert 'altitudeGround' not in _streams.load(db, 'a')


def test_a_flagged_check_keeps_its_profile_until_it_is_answered(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [i * 20 for i in range(len(points))])

    assert elevation.inspect(db, 'a', 1)['status'] == 'open'
    assert 'altitudeGround' in _streams.load(db, 'a')
    assert elevation.dismiss(db, 'a', 1)
    assert 'altitudeGround' not in _streams.load(db, 'a')
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()[0] == 'kept'


def test_a_track_that_cant_be_compared_is_skipped_not_retried(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    _opt_in(db)
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [None] * len(points))

    assert elevation.backfill_missing(db, 1, pause=0) == (0, 1)
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()[0] == 'skipped'
    state = elevation.backfill_state(db, 1)
    assert state['remaining'] == 0 and state['skipped'] == 1


def test_a_failed_lookup_is_tried_again(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    _opt_in(db)

    def down(points, **kw):
        raise elevation.ElevationLookupError('Open-Meteo elevation lookup failed: timed out')

    monkeypatch.setattr(elevation, 'fetch_elevation_m', down)
    assert elevation.backfill_missing(db, 1, pause=0) == (0, 1)
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()[0] == 'failed'
    assert elevation.backfill_state(db, 1)['remaining'] == 1


def test_route_exports_dont_use_the_checks_daily_budget(monkeypatch):
    from routes import route_builder
    monkeypatch.setattr(route_builder, 'get_db', lambda: None)
    monkeypatch.setattr(elevation, 'terrain_source', lambda db: 'open-meteo')
    seen = {}

    def fetch(points, db=None):
        seen['db'] = db
        return [1.0] * len(points)

    monkeypatch.setattr(elevation, 'fetch_elevation_m', fetch)
    assert route_builder._fetch_elevation_m([{'lat': 51.5, 'lng': -0.12}]) == [1.0]
    assert seen['db'] is None


def test_the_spare_profiles_stay_out_of_what_friends_get():
    shared = json.loads(elevation.without_extra_streams(json.dumps(
        {'altitude': {'data': [1, 2]}, 'altitudeGround': {'data': [3, 4]}, 'altitudeRecorded': {'data': [5, 6]}})))
    assert shared == {'altitude': {'data': [1, 2]}}
    plain = '{"altitude":{"data":[1,2]}}'
    assert elevation.without_extra_streams(plain) is plain
    assert elevation.without_extra_streams(None) is None


def test_the_pages_show_a_flagged_climb_and_its_answers(app, client, monkeypatch):
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1')
        d.commit()
        monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [i * 40.0 for i in range(len(points))])
        assert elevation.inspect(d, 'run1', 1)['status'] == 'open'

    page = client.get('/import/review').get_data(as_text=True)
    assert 'Climbs against the map' in page and 'Canal run' in page and "Use the ground's" in page
    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'This climb looks wrong' in page and 'its climb is very different from the climb of the ground' in page

    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    assert client.post('/activities/run1/checks/climb/ground').status_code == 302
    page = client.get('/activities/run1').get_data(as_text=True)
    assert "Heights from the map, in place of the recording" in page and '(from the map)' in page and 'This climb looks wrong' not in page
    changes = page[page.index('id="changesCard"'):]
    assert 'You chose this' in changes and '>Undo<' in changes
    assert client.post('/activities/run1/checks/climb/undo').status_code == 302
    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'This climb looks wrong' in page and 'undone' in page[page.index('id="changesCard"'):]
    assert client.post('/activities/run1/checks/climb/undo').status_code == 409            # nothing from the map to undo now
    assert client.post('/activities/run1/checks/climb/keep').status_code == 302
    assert client.post('/activities/run1/checks/climb/keep').status_code == 409            # answered already
    assert client.post('/activities/run1/checks/climb/shout').status_code == 404
    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'This climb looks wrong' not in page and 'The recorded heights kept' in page
    assert 'Check climbs against the map' in client.get('/settings/maps').get_data(as_text=True)


# --- Where the recording leaves the ground: fix only those stretches ---------------------------------------------------------------------

def _hills(d):
    """A rolling ground: 60 m hills every 3 km."""
    import math
    return 200 + 30 * math.sin(d / 3000 * 2 * math.pi)


def _samples(km=20, step=90.0):
    return [i * step for i in range(int(km * 1000 / step) + 1)]


def test_a_spike_is_a_stretch_and_a_slow_drift_is_not():
    sd = _samples()
    ground = [_hills(d) for d in sd]
    recorded = [g + 5 + d / 1000 * 1.5                              # a barometer drifting 30 m over 20 km with the weather
                + (300 if 8000 <= d <= 9000 else 0) for g, d in zip(ground, sd)]

    stretches = elevation.bad_stretches(sd, recorded, ground)

    assert len(stretches) == 1
    s = stretches[0]
    assert 7800 < s['start_m'] < 8000 and 9000 < s['end_m'] < 9200     # from the trusted sample before to the one after
    assert s['peak_m'] > 250 and s['extra_m'] > 250


def test_a_shallow_dip_below_the_ground_mid_activity_is_left_alone():
    """The map reads tree tops and averages over 30-90 m: a narrow wooded valley the road drops into is lower than the map says."""
    sd = _samples()
    ground = [_hills(d) for d in sd]
    dip = [g - (60 if 8000 <= d <= 8400 else 0) for g, d in zip(ground, sd)]
    deep = [g - (150 if 8000 <= d <= 9000 else 0) for g, d in zip(ground, sd)]

    assert elevation.bad_stretches(sd, dip, ground) == []
    assert len(elevation.bad_stretches(sd, deep, ground)) == 1


def test_a_wrong_height_at_the_start_is_a_stretch_whichever_way():
    """A device starting at the wrong height and settling onto the right one over the first kilometre."""
    sd = _samples()
    ground = [_hills(d) for d in sd]
    low = [g - max(0.0, 120 - d / 1000 * 120) for g, d in zip(ground, sd)]

    stretches = elevation.bad_stretches(sd, low, ground)

    assert len(stretches) == 1 and stretches[0]['start_m'] == 0 and stretches[0]['peak_m'] < -100


def test_patching_meets_the_recording_at_both_ends():
    d = [i * 10.0 for i in range(101)]
    ground = [100.0] * 101
    recorded = [110.0] * 101
    for k in range(40, 61):
        recorded[k] = 500.0
    patched = elevation.patch_stretches(d, recorded, ground, [{'start_m': 390.0, 'end_m': 610.0}])

    assert patched[:40] == recorded[:40] and patched[61:] == recorded[61:]
    assert patched[39] == 110.0 and patched[50] == 110.0 and patched[61] == 110.0

    from_start = elevation.patch_stretches(d, [500.0] * 30 + [110.0] * 71, ground, [{'start_m': 0.0, 'end_m': 300.0}])
    assert from_start[:30] == [110.0] * 30                         # no trusted point before it: the far end's offset


def _spiky_streams(km=20):
    """A track along a straight line, its distance stream every 100 m, recorded = the ground + 8 m with a 300 m spike at 8-9 km."""
    n = km * 10 + 1
    coords = [[51.5, -0.12 + i * 0.0009] for i in range(n)]
    distance = [i * 100.0 for i in range(n)]
    altitude = [round(_hills(d) + 8 + (300 if 8000 <= d <= 9000 else 0), 1) for d in distance]
    return {'latlng': {'data': coords}, 'distance': {'data': distance}, 'altitude': {'data': altitude}}, coords


def _ground_along(monkeypatch, coords):
    span = coords[-1][1] - coords[0][1]
    total = (len(coords) - 1) * 100.0
    monkeypatch.setattr(elevation, 'fetch_elevation_m',
                        lambda points, **kw: [_hills((p['lng'] - coords[0][1]) / span * total) for p in points])


def test_a_spike_flags_an_activity_and_offers_the_patched_climb(monkeypatch):
    streams, coords = _spiky_streams()
    _ground_along(monkeypatch, coords)

    result, _ = elevation._terrain_report(streams, None)

    assert 'recording_left_the_ground' in result['reasons']
    assert len(result['stretches']) == 1
    assert result['recorded_gain_m'] - result['ground_gain_m'] > 250
    assert abs(result['patched_gain_m'] - result['ground_gain_m']) < 10     # the rest of the recording follows the ground here


def test_a_flat_recording_offers_no_stretches(monkeypatch):
    streams, coords = _spiky_streams()
    streams['altitude']['data'] = [0] * len(coords)
    _ground_along(monkeypatch, coords)

    result, _ = elevation._terrain_report(streams, None)

    assert result['stretches'] == [] and result['patched_gain_m'] is None
    assert 'recorded_altitude_flat' in result['reasons']


def test_fixing_only_the_stretches_keeps_the_rest_and_can_be_undone(db, monkeypatch):
    streams, coords = _spiky_streams()
    db.execute('''INSERT INTO Activity (id, name, sportType, startDateLocal, totalElevationGain, riderId)
                  VALUES ('s', 'Spiky ride', 'Ride', '2021-04-18T12:00:00', 900, 1)''')
    _streams.save(db, 's', streams)
    db.commit()
    _ground_along(monkeypatch, coords)
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    check = elevation.inspect(db, 's', 1)
    assert check['status'] == 'open'
    recorded = streams['altitude']['data']

    assert elevation.apply(db, 's', 1, stretches_only=True)
    row = db.execute("SELECT totalElevationGain, elevationGainRecorded, elevationSource FROM Activity WHERE id='s'").fetchone()
    assert tuple(row) == (check['patched_gain_m'], 900.0, 'patched')
    saved = _streams.load(db, 's')
    altitude = saved['altitude']['data']
    assert altitude[:70] == recorded[:70] and altitude[100:] == recorded[100:]      # as recorded outside 7.9-9.1 km
    assert max(altitude[80:91]) < 260                                                # the spike is gone
    assert saved['altitudeRecorded']['data'] == recorded
    assert 'altitudeGround' in saved                                                 # undone, both answers stand again

    assert elevation.revert(db, 's', 1)
    row = db.execute("SELECT totalElevationGain, elevationGainRecorded, elevationSource FROM Activity WHERE id='s'").fetchone()
    assert tuple(row) == (900.0, None, 'recorded')
    saved = _streams.load(db, 's')
    assert saved['altitude']['data'] == recorded and 'altitudeRecorded' not in saved and 'altitudeGround' in saved
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='s' AND kind='climb'").fetchone()[0] == 'open'

    assert elevation.apply(db, 's', 1)                                               # then the ground's heights throughout
    assert db.execute("SELECT elevationSource FROM Activity WHERE id='s'").fetchone()[0] == 'ground'


def test_fixing_stretches_needs_a_check_that_found_some(db, monkeypatch):
    add_activity(db, altitude=[100 + i for i in range(8)])
    check_row(db, 'a')
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)

    with pytest.raises(ValueError, match='no parts'):
        elevation.apply(db, 'a', 1, stretches_only=True)
    assert db.execute("SELECT elevationSource FROM Activity WHERE id='a'").fetchone()[0] == 'recorded'


def test_the_activity_page_offers_to_fix_the_stretches(app, client, monkeypatch):
    streams, coords = _spiky_streams()
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1')
        _streams.save(d, 'run1', streams)
        d.commit()
        _ground_along(monkeypatch, coords)
        assert elevation.inspect(d, 'run1', 1)['status'] == 'open'

    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'the recording leaves the ground' in page and 'Fix that stretch' in page
    assert 'Fix the stretches' in client.get('/import/review').get_data(as_text=True)

    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    assert client.post('/activities/run1/checks/climb/stretches').status_code == 302
    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'Heights from the map where the recording left the ground' in page and '(partly from the map)' in page
    change = int(page.split('data-change-id="')[1].split('"')[0])
    assert client.post(f'/activities/run1/changes/{change}/undo').status_code == 302      # the Changes card's Undo
    assert 'Fix that stretch' in client.get('/activities/run1').get_data(as_text=True)
    assert client.post(f'/activities/run1/changes/{change}/undo').status_code == 409      # undone already


# --- Warned of as uplift days are, and looked at again for one once the heights change ----------------------------------------------------

def _guess(db, activity_id):
    """1 when the uplift check offers the day, 0 when it doesn't, None when it hasn't worked it out (no row, or a stale one)."""
    row = checks.row(db, activity_id, 'uplift')
    return None if not row or row['version'] is None else int(row['status'] == 'open')


def _uplift_waiting(db):
    return sum(c['n'] for c in checks.counts(db, 1) if c['kind'] == 'uplift')


def _with_ground(db, activity_id, ground, ground_gain):
    streams = _streams.load(db, activity_id)
    streams['altitudeGround'] = {'data': ground}
    _streams.save(db, activity_id, streams)
    db.execute("INSERT INTO ActivityCheck (activityId, kind, status, detail) VALUES (?, 'climb', 'open', ?)",
               [activity_id, json.dumps({'ground_gain_m': ground_gain})])
    db.commit()


def test_spikes_that_climbed_like_lifts_stop_offering_an_uplift_day_once_fixed(db, monkeypatch):
    from services.checks import uplift
    from tests.test_uplift import UPLIFT_DAY, add
    add(db, 'spiky', UPLIFT_DAY)                          # a barometer's jumps: 300 m up in minutes, three times, where the ground is flat
    uplift.note(db, 'spiky')
    db.commit()
    assert _uplift_waiting(db) == 1
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [100.0] * len(points))
    assert elevation.inspect(db, 'spiky', 1)['status'] == 'open'
    assert _guess(db, 'spiky') == 1                       # saving the ground's profile didn't lose the guess
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)

    assert elevation.apply(db, 'spiky', 1)
    assert _guess(db, 'spiky') == 0 and _uplift_waiting(db) == 0
    assert elevation.revert(db, 'spiky', 1)
    assert _guess(db, 'spiky') == 1 and _uplift_waiting(db) == 1
    assert elevation.dismiss(db, 'spiky', 1)              # kept as recorded: still offered
    assert _guess(db, 'spiky') == 1


def test_an_uplift_days_figures_are_worked_out_again_from_the_new_heights(db, monkeypatch):
    from services import uplift
    from tests.test_uplift import UPLIFT_DAY, add
    s = add(db, 'park', UPLIFT_DAY)                       # recorded climb 900 m, all of it on the lifts
    spans = [(c['t0'], c['t1']) for c in uplift.climbs(s, 'MountainBikeRide') if c['lift']]
    uplift.apply(db, 'park', spans)
    before = dict(db.execute("SELECT * FROM Activity WHERE id='park'").fetchone())
    ground = [v * 2 / 3 for v in s['altitude']['data']]                # the map's lifts climb 200 m, not 300
    _with_ground(db, 'park', ground, 600)
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)

    assert elevation.apply(db, 'park', 1)
    r = db.execute("SELECT * FROM Activity WHERE id='park'").fetchone()
    assert r['uplift'] == 1 and json.loads(r['upliftSpans']) == [list(x) for x in spans]      # the athlete's lifts stand
    assert r['elevationGainRecorded'] == 900.0                          # what was recorded, lifts and all, not the figure without them
    assert json.loads(r['upliftRaw'])['totalElevationGain'] == 600      # the map's climb is the one the lifts come off now
    assert r['totalElevationGain'] < 20 and r['movingTime'] == before['movingTime']

    assert elevation.revert(db, 'park', 1)
    r = db.execute("SELECT * FROM Activity WHERE id='park'").fetchone()
    assert {c: r[c] for c in uplift.COLUMNS} == {c: before[c] for c in uplift.COLUMNS}
    assert json.loads(r['upliftRaw'])['totalElevationGain'] == 900.0


def test_a_climb_that_looked_wrong_is_checked_again_once_fixed(db, monkeypatch):
    add_activity(db, altitude=[100.0 + i * 200 for i in range(8)], gain=1400)
    db.execute("UPDATE Activity SET distance=2000, movingTime=600, elapsedTime=600, averageSpeed=3.33, maxSpeed=6 WHERE id='a'")
    from services import sanity
    assert 'climb of' in sanity.flag(db, 'a')
    check_row(db, 'a', ground_gain=40)
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)

    assert elevation.apply(db, 'a', 1)
    assert db.execute("SELECT flagReason FROM Activity WHERE id='a'").fetchone()[0] is None


def test_the_dashboard_and_the_lists_warn_of_a_climb_to_check(app, client, monkeypatch):
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1')
        d.commit()
        assert checks.counts(d, 1) == []
        monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [i * 40.0 for i in range(len(points))])
        assert elevation.inspect(d, 'run1', 1)['status'] == 'open'
        assert [c['n'] for c in checks.counts(d, 1)] == [1]

    page = client.get('/dashboard').get_data(as_text=True)
    assert 'id="notices"' in page and '1 activity has a climb that is very different from the ground' in page and 'check=climb' in page
    old = client.get('/activities?climb=check')                                         # the old link is sent on to the new one
    assert old.status_code == 302 and old.headers['Location'].endswith('/activities?check=climb')
    for url in ('/activities?check=climb', '/activities?climb=check'):
        page = client.get(url, follow_redirects=True).get_data(as_text=True)
        assert 'Canal run' in page and "The climb of these activities is very different" in page
    page = client.get('/activities/run1').get_data(as_text=True)
    card = page[page.index('id="checksCard"'):]
    assert 'var(--warning-soft)' in card[:200] and 'id="check-climb"' in card
    assert page.index('id="checksCard"') < page.index('id="friendCard"' if 'friendCard' in page else '<!-- Weather -->')

    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    client.post('/activities/run1/checks/climb/ground')
    assert 'id="notices"' not in client.get('/dashboard').get_data(as_text=True)
    assert 'Canal run' not in client.get('/activities?check=climb').get_data(as_text=True)
    assert 'Canal run' in client.get('/activities?check=fixed').get_data(as_text=True)
    assert 'Canal run' in client.get('/activities?climb=map').get_data(as_text=True)


# --- The Import page's card: one answer for several flagged climbs ------------------------------------------------------------------------

def _stretch_row(db, activity_id):
    check_row(db, activity_id)
    db.execute("UPDATE ActivityCheck SET detail=? WHERE activityId=? AND kind='climb'",
               [json.dumps({'ground_gain_m': 40, 'patched_gain_m': 120,
                            'stretches': [{'start_m': 200.0, 'end_m': 400.0, 'peak_m': 30.0, 'extra_m': 60.0}]}), activity_id])
    db.commit()


def test_one_answer_for_several_flagged_climbs(db, monkeypatch):
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    for aid in ('a', 'b', 'c'):
        add_activity(db, aid, altitude=[100.0 + i for i in range(8)])
    _stretch_row(db, 'a')
    check_row(db, 'b')                                                                  # nothing to fix in stretches
    _stretch_row(db, 'c')
    streams = _streams.load(db, 'c')
    streams['altitude']['data'] = streams['altitude']['data'][:5]                        # no longer fits the checked track
    _streams.save(db, 'c', streams)
    db.commit()

    with pytest.raises(ValueError):
        elevation.answer_many(db, ['a'], 1, 'all')
    counts = elevation.answer_many(db, ['a', 'b', 'c', 'gone', 'a'], 1, 'stretches')
    assert counts == {'done': 1, 'no_stretches': 1, 'not_waiting': 1, 'failed': 1}
    status = dict(db.execute("SELECT activityId, status FROM ActivityCheck WHERE kind='climb'").fetchall())
    assert status == {'a': 'fixed', 'b': 'open', 'c': 'open'}
    assert db.execute("SELECT elevationSource FROM Activity WHERE id='a'").fetchone()[0] == 'patched'

    assert elevation.answer_many(db, ['b', 'a'], 1, 'ground') == {'done': 1, 'no_stretches': 0, 'not_waiting': 1, 'failed': 0}
    assert db.execute("SELECT elevationSource, totalElevationGain FROM Activity WHERE id='b'").fetchone()[:] == ('ground', 40)
    assert elevation.answer_many(db, ['c'], 2, 'keep')['not_waiting'] == 1                # another athlete's answer can't touch it
    assert elevation.answer_many(db, ['c'], 1, 'keep')['done'] == 1
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='c' AND kind='climb'").fetchone()[0] == 'kept'
    assert 'altitudeGround' not in _streams.load(db, 'c')
    assert elevation.revert(db, 'a', 1)                                                   # each still goes back on its own
    assert db.execute("SELECT elevationSource FROM Activity WHERE id='a'").fetchone()[0] == 'recorded'


def test_the_import_card_answers_the_ticked_climbs(app, client, monkeypatch):
    with app.app_context():
        d = database.get_db()
        d.execute('UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1')
        d.commit()
        monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [i * 40.0 for i in range(len(points))])
        assert elevation.inspect(d, 'run1', 1)['status'] == 'open'
    assert 'id="terrainBatch"' not in client.get('/import/review').get_data(as_text=True)      # one flagged: its own buttons are enough

    with app.app_context():
        d = database.get_db()
        d.execute("""INSERT INTO Activity (id, name, sportType, type, riderId, startDateLocal, distance, movingTime, elapsedTime)
                     VALUES ('run2', 'Hill run', 'Run', 'Run', 1, '2026-10-03T08:00:00', 3000, 900, 900)""")
        _streams.save(d, 'run2', _streams.load(d, 'run1'))
        d.commit()
        assert elevation.inspect(d, 'run2', 1)['status'] == 'open'
    page = client.get('/import/review').get_data(as_text=True)
    assert 'id="terrainBatch"' in page and 'Tick all 2' in page
    assert page.count('form="terrainBatch"') == 2 and 'value="run1" form="terrainBatch"' in page

    assert client.post('/import/elevation/answer', data={'how': 'ground'}).status_code == 302   # nothing ticked
    assert 'First select the activities.' in client.get('/import/review').get_data(as_text=True)

    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    r = client.post('/import/elevation/answer', data={'how': 'ground', 'id': ['run1', 'run2']})
    assert r.status_code == 302 and r.headers['Location'].endswith('/import/review#terrain-elevation')
    page = client.get('/import/review').get_data(as_text=True)
    assert 'The ground&#39;s heights are now in use on 2 activities.' in page and 'id="terrainBatch"' not in page
    with app.app_context():
        rows = database.get_db().execute("SELECT status FROM ActivityCheck WHERE kind='climb' ORDER BY activityId").fetchall()
        assert [r[0] for r in rows] == ['fixed', 'fixed']
