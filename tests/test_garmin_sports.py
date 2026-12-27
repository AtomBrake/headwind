"""Garmin activities that aren't rides: the type mapping, the repair of ones an older sync saved as rides, Garmin workouts staying deleted, and top
speeds that were one GPS spike. Throwaway DB, Garmin faked."""
import json

import pytest
from flask import Flask

import database
from services import checks, convert, duplicates, origin, sanity, sport_fix, workouts
from services.garmin import _save_workout, garmin_sport
from services.max_stats import fix_spiky_max_speed
from services import streams as _streams

MI = 1609.344


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT INTO Rider(name,isDefault) VALUES ('Tom',1)"); d.commit()
        yield d


def add_ride(db, rid, sport='Ride', name='Activity', dist=20000.0, max_speed=8.0, streams=None, day='2021-07-05', calories=400):
    db.execute("INSERT INTO Activity (id,name,type,sportType,startDate,startDateLocal,distance,movingTime,elapsedTime,totalElevationGain,averageSpeed,maxSpeed,calories,rawData,riderId,createdAt,updatedAt)"
               " VALUES (?,?,?,?,?,?,?,3600,3700,100,?,?,?,'{}',1,'n','n')",
               [rid, name, sport, sport, day + 'T09:00:00', day + 'T10:00:00', dist, dist / 3600, max_speed, calories])
    _streams.save(db, rid, streams or '{}')
    sanity.flag(db, rid)
    db.commit()


@pytest.mark.parametrize('key, sport', [
    ('cycling', 'Ride'), ('road_biking', 'Ride'), ('mountain_biking', 'MountainBikeRide'), ('gravel_cycling', 'GravelRide'), ('downhill_biking', 'MountainBikeRide'), ('e_bike_mountain', 'EMountainBikeRide'), ('e_enduro_mtb', 'EMountainBikeRide'), ('e_bike_fitness', 'EBikeRide'),
    ('indoor_cycling', 'VirtualRide'), ('virtual_ride', 'VirtualRide'),
    ('running', 'Run'), ('trail_running', 'TrailRun'), ('treadmill_running', 'VirtualRun'), ('virtual_run', 'VirtualRun'), ('indoor_running', 'VirtualRun'), ('walking', 'Walk'), ('hiking', 'Hike'),
    ('lap_swimming', 'PoolSwim'), ('open_water_swimming', 'OpenWaterSwim'), ('surfing', 'Surf'), ('kiteboarding', 'Kitesurf'), ('wind_kite_surfing', 'Kitesurf'), ('wingfoiling', 'Wingfoil'), ('kayaking', 'Kayak'), ('stand_up_paddleboarding', 'StandUpPaddle'), ('whitewater_rafting_kayaking', 'Kayak'), ('sailing', 'Sail'), ('windsurfing', 'Windsurf'),
    ('stand_up_paddleboarding_v2', 'StandUpPaddle'), ('indoor_rowing', 'VirtualRow'), ('rowing', 'Row'), ('resort_skiing_snowboarding', 'AlpineSki'), ('resort_skiing', 'AlpineSki'), ('resort_snowboarding', 'Snowboard'), ('backcountry_skiing', 'BackcountrySki'), ('cross_country_skiing_ws', 'NordicSki'), ('cross_country_classic_skiing', 'NordicSki'), ('skate_skiing_ws', 'NordicSki'), ('snowshoeing', 'Snowshoe'), ('tennis', 'Tennis'), ('padel', 'Padel'), ('pickleball', 'Pickleball'), ('platform_tennis', 'Tennis'), ('table_tennis', 'TableTennis'), ('squash', 'Squash'), ('badminton', 'Badminton'), ('pilates', 'Pilates'), ('elliptical', 'Elliptical'), ('stair_climbing', 'StairStepper'), ('inline_skating', 'InlineSkate'), ('ice_skating', 'IceSkate'), ('golf', 'Golf'), ('rock_climbing', 'Climb'),
    ('motorcycling', 'Other'), ('multi_sport', 'Other'), ('', 'Other'),
])
def test_garmin_types_map_to_our_sports_and_unknown_is_never_a_ride(key, sport):
    assert garmin_sport(key) == sport


class FakeGarmin:
    """get_activities pages newest first, like Garmin's list."""
    def __init__(self, acts):
        self.acts, self.calls = acts, 0

    def get_activities(self, start, limit):
        self.calls += 1
        return self.acts[start:start + limit]


def test_check_lists_the_wrong_sports_and_apply_moves_them(db):
    add_ride(db, 'garmin_1', name='Pool Swimming', dist=140, calories=210)        # flagged as a 140 m "ride"
    add_ride(db, 'garmin_2', name='Exeter Mountain Biking')
    add_ride(db, 'garmin_3', name='Trail run', dist=8000)
    add_ride(db, 'garmin_4', name='Zwift', day='2021-07-04')
    add_ride(db, 'garmin_5', name='Surfing', dist=1, day='2021-06-20')
    add_ride(db, 'imp_9')                                                           # not from Garmin: never touched
    assert sanity.flagged(db, 1)[0]['isBlip']
    keys = {'1': 'lap_swimming', '2': 'mountain_biking', '3': 'trail_running', '4': 'indoor_cycling', '5': 'surfing'}
    api = FakeGarmin([{'activityId': int(k), 'activityType': {'typeKey': v}, 'startTimeLocal': '2021-07-05 10:00:00'} for k, v in keys.items()])

    res = sport_fix.scan(db, api, 1)
    assert res == {'checked': 5, 'found': 5, 'proposed': 5}
    assert {p['activityId']: p['newSport'] for p in sport_fix.pending(db, 1)} == {'garmin_1': 'PoolSwim', 'garmin_2': 'MountainBikeRide', 'garmin_3': 'TrailRun',
                                                                            'garmin_4': 'VirtualRide', 'garmin_5': 'Surf'}   # a mountain bike ride gets its kind back

    for aid in ('garmin_1', 'garmin_3', 'garmin_4'):                                # asked in To check (services/checks/sport.py)
        assert checks.answer(db, aid, 1, 'sport', 'garmin')
    checks.answer(db, 'garmin_2', 1, 'sport', 'keep')                              # kept as it is; garmin_5 left for later
    assert [p['activityId'] for p in sport_fix.pending(db, 1)] == ['garmin_5']      # not answered: still asked
    checks.answer(db, 'garmin_5', 1, 'sport', 'keep')
    swim = db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE sportType='PoolSwim'").fetchone()
    assert swim and swim['calories'] == 210                                        # the watch's calories, not a walking estimate
    assert db.execute("SELECT COUNT(*) FROM Activity WHERE sportType='TrailRun'").fetchone()[0] == 1
    assert db.execute("SELECT sportType FROM Activity WHERE id='garmin_4'").fetchone()[0] == 'VirtualRide'
    assert not db.execute("SELECT 1 FROM Ride WHERE id IN ('garmin_1','garmin_3')").fetchone()
    assert swim['id'] == 'garmin_1' and duplicates.exists_anywhere(db, 'garmin_1')  # same id: a Garmin re-sync finds it and won't bring it back as a ride
    assert all(f['id'] != 'garmin_1' for f in sanity.flagged(db, 1))                # and it's off the "looks wrong" list
    assert origin.link(swim['id'], swim['originId'])['url'] == 'https://connect.garmin.com/modern/activity/1'    # still links to Garmin

    sport_fix.scan(db, api, 1)
    assert sport_fix.pending(db, 1) == []                                          # the one left alone isn't suggested again


def test_a_type_check_keeps_what_garmin_says_so_the_next_start_does_not_propose_the_old_one(db):
    """Walking in Garmin when it came in, a Hike here, then made hiking in Garmin. Check with Garmin finds nothing wrong; the start-up check
    (from_seen) reads the type kept from the sync, so that must be Garmin's new one too, or every restart lists it again."""
    from services import garmin_changes
    add_ride(db, 'garmin_1', sport='Hike', name='Haytor Walk')
    garmin_changes.remember(db, {'activityId': 1, 'activityName': 'Teignbridge Walking', 'activityType': {'typeKey': 'walking'},
                                 'distance': 6417, 'duration': 7939, 'startTimeGMT': '2021-07-05 09:00:00'})
    assert sport_fix.from_seen(db) == {1: 1}
    api = FakeGarmin([{'activityId': 1, 'activityName': 'Teignbridge Walking', 'activityType': {'typeKey': 'hiking'}, 'startTimeLocal': '2021-07-05 10:00:00'}])
    assert sport_fix.scan(db, api, 1)['proposed'] == 0 and sport_fix.pending(db, 1) == []
    seen = json.loads(db.execute("SELECT summary FROM GarminSeen WHERE garminId='1'").fetchone()[0])
    assert (seen['typeKey'], seen['name'], seen['distance']) == ('hiking', 'Teignbridge Walking', 6417)     # only the type taken
    assert sport_fix.from_seen(db) == {} and sport_fix.pending(db, 1) == []


def test_check_stops_paging_once_past_the_oldest_garmin_ride(db):
    add_ride(db, 'garmin_7', day='2026-10-01')
    from datetime import date, timedelta
    acts = [{'activityId': 1000 + i, 'activityType': {'typeKey': 'cycling'}, 'startTimeLocal': f'{date(2026, 10, 30) - timedelta(days=i // 3)} 10:00:00'}
            for i in range(300)]                                                   # three a day, newest first: the 100th is 27 September
    api = FakeGarmin(acts)
    sport_fix.scan(db, api, 1)
    assert api.calls == 1                                                          # the first page already reaches back before 1 October


def test_a_garmin_workout_saves_with_its_own_sport_and_stays_deleted(db):
    parsed = {'distance': 1500.0, 'movingTime': 1800, 'elapsedTime': 2000, 'calories': 300, 'averageSpeed': 0.8, 'streams': '{}'}
    _save_workout(db, 'garmin_42', 1, 'Swim', 'Pool Swimming', '2026-10-01T07:00:00Z', '2026-10-01T08:00:00', parsed, 1.2)
    w = db.execute("SELECT sportType, calories, source FROM Activity WHERE id='garmin_42'").fetchone()
    assert tuple(w) == ('Swim', 300, 'garmin')
    assert workouts.delete(db, 'garmin_42', 1)
    assert duplicates.is_deleted(db, 'garmin_42')


def test_top_speed_spike_is_recomputed_and_the_flag_cleared(db):
    speeds = [5.0 + (i % 7) for i in range(600)]
    speeds[300] = 61.0                                                             # one GPS jump: 137 mph
    streams = json.dumps({'velocity_smooth': {'data': speeds}, 'time': {'data': list(range(600))}})
    add_ride(db, 'garmin_8', name='Forest of Dean Mountain Biking', max_speed=61.0, streams=streams)
    add_ride(db, 'garmin_9', max_speed=55.0)                                       # no streams to recompute from: left alone
    assert 'GPS glitch' in (db.execute("SELECT flagReason FROM Activity WHERE id='garmin_8'").fetchone()[0] or '')
    assert fix_spiky_max_speed(db) == 1
    r = db.execute("SELECT maxSpeed, flagReason FROM Activity WHERE id='garmin_8'").fetchone()
    assert r['maxSpeed'] == 11.0 and r['flagReason'] is None
    assert db.execute("SELECT maxSpeed FROM Activity WHERE id='garmin_9'").fetchone()[0] == 55.0


def test_sync_puts_a_swim_in_workouts_and_a_ride_in_rides_with_a_sane_top_speed(db, monkeypatch):
    import io
    import zipfile
    from services import garmin, parser, weather
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('1_ACTIVITY.fit', b'fit')

    class Api(FakeGarmin):
        class ActivityDownloadFormat:
            ORIGINAL = 'original'
        def download_activity(self, aid, dl_fmt=None):
            return buf.getvalue()

    acts = [{'activityId': 11, 'activityName': 'Pool Swimming', 'activityType': {'typeKey': 'lap_swimming'}, 'startTimeLocal': '2026-10-02 08:00:00', 'distance': 1500},
            {'activityId': 12, 'activityName': 'Forest of Dean Mountain Biking', 'activityType': {'typeKey': 'mountain_biking'}, 'startTimeLocal': '2026-10-01 10:00:00', 'distance': 30000}]
    monkeypatch.setattr(garmin, '_client', lambda: Api(acts))
    parsed = {'distance': 30000.0, 'movingTime': 7200, 'elapsedTime': 7500, 'averageSpeed': 4.2, 'maxSpeed': 14.0, 'calories': 900,
              'streams': json.dumps({'velocity_smooth': {'data': [4.0, 61.0, 5.0]}})}         # the stream has a spike; the parser's max doesn't
    monkeypatch.setattr(parser, 'parse_fit', lambda b: dict(parsed))
    monkeypatch.setattr(weather, 'fetch_weather', lambda *a, **k: None)
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)'); db.commit()

    events = list(garmin.sync_garmin_activities(1))
    assert events[-1]['imported'] == 2
    assert db.execute("SELECT sportType FROM Activity WHERE id='garmin_11'").fetchone()[0] == 'PoolSwim'
    assert not db.execute("SELECT 1 FROM Ride WHERE id='garmin_11'").fetchone()
    assert db.execute("SELECT maxSpeed FROM Activity WHERE id='garmin_12'").fetchone()[0] == 14.0

    db.execute('UPDATE Settings SET garminActivitySyncDate=NULL WHERE id=1'); db.commit()
    assert list(garmin.sync_garmin_activities(1))[-1]['imported'] == 0          # a full re-sync adds neither again


def _park_phone_copy(db, under, day='2024-05-30'):
    """The same session arriving again from a phone / file import, set aside under the Garmin one."""
    add_ride(db, 'imp_hiit', dist=0.0, day=day)
    duplicates.park(db, 'imp_hiit', under, 'Kept the Garmin recording.')
    db.commit()


def test_apply_moves_a_ride_with_a_copy_set_aside_and_throws_the_copy_away(db):
    add_ride(db, 'garmin_20', name='HIIT', dist=0.0, day='2024-05-30')
    _park_phone_copy(db, 'garmin_20')
    api = FakeGarmin([{'activityId': 20, 'activityType': {'typeKey': 'hiit'}, 'startTimeLocal': '2024-05-30 10:00:00'}])
    sport_fix.scan(db, api, 1)
    assert [p['parked'] for p in sport_fix.pending(db, 1)] == [1]
    [f] = checks.findings(db, 'garmin_20', 1)
    assert 'deletes that recording when you change the sport' in f['answers'][0]['confirm']                 # the question says a copy goes with it

    assert checks.answer(db, 'garmin_20', 1, 'sport', 'use')
    assert db.execute("SELECT sportType FROM Activity").fetchone()[0] == 'HIIT'                 # a sport of its own since Strength, HIIT and Yoga
    assert not db.execute("SELECT 1 FROM Ride").fetchone()
    d = db.execute("SELECT status, rowJson FROM ActivityDuplicate WHERE id='imp_hiit'").fetchone()
    assert tuple(d) == ('discarded', '{}')
    assert duplicates.exists_anywhere(db, 'imp_hiit')                              # a re-import can't bring the copy back as a ride


def test_changing_one_ride_by_hand_keeps_its_copy_and_asks_nothing(db):
    add_ride(db, 'garmin_21', dist=0.0, day='2024-05-30')
    _park_phone_copy(db, 'garmin_21')
    assert checks.sport.change(db, 'garmin_21', 'Other')['changed']                             # the type card, the selection bar, the phone
    db.commit()
    assert [d['id'] for d in duplicates.parked_for(db, 'garmin_21')] == ['imp_hiit']
    assert checks.findings(db, 'garmin_21', 1) == []                                            # the copy's old sport is no new question


@pytest.mark.parametrize('aid, origin_id, url', [
    ('garmin_123', None, 'https://connect.garmin.com/modern/activity/123'),
    ('4567890', None, 'https://www.strava.com/activities/4567890'),                 # a Strava export keeps Strava's id
    ('conv_garmin_123', None, 'https://connect.garmin.com/modern/activity/123'),
    ('wk_0123456789abcdef', '4567890', 'https://www.strava.com/activities/4567890'),
    ('imp_0123456789abcd', None, None), ('f2_99', None, None), ('man_abc', None, None), ('garmin_x', None, None),
])
def test_link_to_where_it_came_from(aid, origin_id, url):
    assert (origin.link(aid, origin_id) or {}).get('url') == url


def test_a_ride_from_garmin_and_strava_links_to_both(db):
    add_ride(db, 'garmin_123')
    add_ride(db, '4567890')
    add_ride(db, 'imp_0123456789abcd')
    duplicates.park(db, '4567890', 'garmin_123', 'same ride')
    duplicates.park(db, 'imp_0123456789abcd', 'garmin_123', 'same ride')
    assert [l['name'] for l in origin.links(db, 'garmin_123')] == ['Garmin', 'Strava']
    duplicates.discard(db, '4567890')                                              # gone from here, still on Strava
    assert [l['url'] for l in origin.links(db, 'garmin_123')] == ['https://connect.garmin.com/modern/activity/123', 'https://www.strava.com/activities/4567890']
    assert duplicates.swap(db, 'imp_0123456789abcd')
    assert sorted(l['name'] for l in origin.links(db, 'imp_0123456789abcd')) == ['Garmin', 'Strava']     # the merged ones follow the main recording


def test_a_ride_changed_to_a_run_and_back_keeps_its_strava_link(db):
    add_ride(db, '4567890', dist=8000)
    wid = convert.change_sport(db, 'ride', '4567890', 'Run')['id']
    assert wid == '4567890' and [l['name'] for l in origin.links(db, wid)] == ['Strava']          # the id no longer changes: it is its own link
    aid = convert.change_sport(db, 'workout', wid, 'Ride')['id']
    assert aid == '4567890' and [l['name'] for l in origin.links(db, aid)] == ['Strava']


def test_workouts_converted_before_the_origin_was_kept_are_matched_up(db):
    import hashlib
    wid = 'wk_' + hashlib.sha1(b'1|conv|garmin_7').hexdigest()[:16]          # what changing a ride to a run used to make, with no originId
    db.execute("INSERT INTO Activity (id, riderId, type, sportType, startDateLocal, distance, movingTime, source) VALUES (?, 1, 'Run', 'Run', '2026-10-01T08:00:00', 8000, 2400, 'converted')", [wid])
    duplicates.tombstone(db, 'garmin_7', 1); db.commit()                       # the ride's id, remembered when it was removed
    assert origin.backfill(db) == 1
    assert db.execute('SELECT originId FROM Activity WHERE id=?', [wid]).fetchone()[0] == 'garmin_7'


def test_the_review_list_says_what_a_change_does():
    assert 'your rides and their totals do not include it' in sport_fix.what_changes('Ride', 'Swim')
    assert 'it is still a ride' in sport_fix.what_changes('Ride', 'MountainBikeRide')
    assert 'your rides and their totals include it' in sport_fix.what_changes('Other', 'Ride')
    assert sport_fix.what_changes('Yoga', 'Pilates') == ('If you change it to Pilates, your totals and filters count it as Pilates, and not as '
                                                         'Yoga.')
