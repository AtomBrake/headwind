"""Terrain elevation comparisons and reversible corrections; mocked terrain data, no network."""
import json

import pytest
from flask import Flask

import database
from services import elevation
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
    db.execute('''INSERT INTO ActivityElevationCheck (activityId, status, result)
                  VALUES (?, 'review', ?)''',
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

    with pytest.raises(elevation.NotComparable, match='at least 80%'):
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
    assert db.execute("SELECT status FROM ActivityElevationCheck WHERE activityId='a'").fetchone()[0] == 'review'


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
    assert not db.execute("SELECT 1 FROM ActivityElevationCheck WHERE activityId='a'").fetchone()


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

    assert elevation.inspect(db, 'a', 1)['status'] == 'checked'
    assert 'altitudeGround' not in _streams.load(db, 'a')


def test_a_flagged_check_keeps_its_profile_until_it_is_answered(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [i * 20 for i in range(len(points))])

    assert elevation.inspect(db, 'a', 1)['status'] == 'review'
    assert 'altitudeGround' in _streams.load(db, 'a')
    assert elevation.dismiss(db, 'a', 1)
    assert 'altitudeGround' not in _streams.load(db, 'a')
    assert db.execute("SELECT status FROM ActivityElevationCheck WHERE activityId='a'").fetchone()[0] == 'dismissed'


def test_a_track_that_cant_be_compared_is_skipped_not_retried(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    _opt_in(db)
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [None] * len(points))

    assert elevation.backfill_missing(db, 1, pause=0) == (0, 1)
    assert db.execute("SELECT status FROM ActivityElevationCheck WHERE activityId='a'").fetchone()[0] == 'skipped'
    state = elevation.backfill_state(db, 1)
    assert state['remaining'] == 0 and state['skipped'] == 1


def test_a_failed_lookup_is_tried_again(db, monkeypatch):
    add_activity(db, altitude=[0] * 8)
    _opt_in(db)

    def down(points, **kw):
        raise elevation.ElevationLookupError('Open-Meteo elevation lookup failed: timed out')

    monkeypatch.setattr(elevation, 'fetch_elevation_m', down)
    assert elevation.backfill_missing(db, 1, pause=0) == (0, 1)
    assert db.execute("SELECT status FROM ActivityElevationCheck WHERE activityId='a'").fetchone()[0] == 'error'
    assert elevation.backfill_state(db, 1)['remaining'] == 1


def test_route_exports_dont_use_the_checks_daily_budget(monkeypatch):
    from routes import route_builder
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
        assert elevation.inspect(d, 'run1', 1)['status'] == 'review'

    page = client.get('/import').get_data(as_text=True)
    assert 'Climbs against the map' in page and 'Canal run' in page and "Use the ground's" in page
    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'This climb looks wrong' in page and 'its climb is far from the ground' in page

    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    assert client.post('/activities/run1/elevation/apply').status_code == 302
    page = client.get('/activities/run1').get_data(as_text=True)
    assert 'Heights from the map' in page and '(from the map)' in page
    assert client.post('/activities/run1/elevation/revert').status_code == 302
    assert client.post('/activities/run1/elevation/keep').status_code == 302
    assert 'This climb looks wrong' not in client.get('/activities/run1').get_data(as_text=True)
    assert 'Check climbs against the map' in client.get('/settings/').get_data(as_text=True)
