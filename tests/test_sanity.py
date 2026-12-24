"""Junk-ride safety rails (flag, never delete; the rider can dismiss) and the on-foot parsing fixes. Throwaway DB."""
import pytest
from flask import Flask

import database
from services import checks
from services import sanity
from services.checks import looks_wrong
from services.parser import _gain_smoothed, parse_gpx
from services import streams as _streams


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider(name,isDefault) VALUES ('Rob',1)")
        d.commit()
        yield d


def ride(db, rid, dist=30000, moving=5400, elapsed=6000, avg=5.5, top=14.0, gain=300, kcal=900, sport='Ride', hr=None, hr_max=None):
    db.execute("INSERT INTO Activity (id,name,type,sportType,startDate,startDateLocal,distance,movingTime,elapsedTime,averageSpeed,maxSpeed,totalElevationGain,calories,"
               "averageHeartrate,maxHeartrate,riderId,rawData,createdAt,updatedAt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,'{}',datetime('now'),datetime('now'))",
               [rid, 'x', sport, sport, '2026-01-01T10:00:00', '2026-01-01T10:00:00', dist, moving, elapsed, avg, top, gain, kcal, hr, hr_max])
    db.commit()


def test_a_normal_hard_ride_is_not_flagged(db):
    ride(db, 'ok', dist=160000, moving=21000, elapsed=25000, avg=7.6, top=22, gain=2800, kcal=4800)    # a 100-mile day
    assert sanity.flag(db, 'ok') is None


@pytest.mark.parametrize('kw,word', [
    (dict(avg=1133.0), 'not possible'),                 # 2,535 mph
    (dict(top=60.0), 'glitch'),
    (dict(dist=40), 'only 40 m'),
    (dict(dist=20000, moving=3, elapsed=3, avg=0.2), 'moving time'),
    (dict(dist=3000, moving=9000, avg=0.3), 'barely moved'),
    (dict(gain=12000), 'climb'),
    (dict(dist=5000, gain=3000), 'climb'),
    (dict(elapsed=80 * 3600), 'hours'),
    (dict(kcal=30000), 'kcal'),
    # other sports
    (dict(sport='Run', dist=11800, moving=9, elapsed=3600, avg=1311.0, top=5.0), 'moving time of 9 s'),          # a lap timer that lost the run
    (dict(sport='Run', dist=10000, moving=1000, elapsed=1000, avg=10.0), 'not possible running'),
    (dict(sport='Walk', dist=8000, moving=1440, elapsed=1500, avg=5.6, top=30.0), 'not possible walking'),      # 20 km/h, 108 km/h top
    (dict(sport='Walk', dist=8000, moving=1440, elapsed=1500, avg=5.6, top=30.0), 'not possible on foot'),
    (dict(sport='Hike', dist=10000, moving=1500, elapsed=1600, avg=None, top=None), 'not possible walking'),    # worked out from the distance
    (dict(sport='Swim', dist=0, moving=0, elapsed=0, avg=0, top=0, gain=0), 'nothing was recorded'),
    (dict(sport='Swim', dist=2000, moving=300, elapsed=300, avg=6.7), 'not possible swimming'),
    (dict(sport='Swim', dist=400000, moving=300000, elapsed=300000, avg=1.3, gain=0), 'beyond any swim'),
    (dict(sport='Run', dist=900000, moving=200000, elapsed=200000, avg=4.5), 'beyond anything on foot'),
    (dict(sport='Run', dist=3000, gain=4000, avg=2.0), 'climb'),
    (dict(sport='VirtualRide', hr=21, hr_max=60), 'average heart rate of 21 bpm'),                       # Zwift with a strap that slipped
    (dict(sport='Yoga', dist=0, avg=0, top=0, hr=90, hr_max=250), 'top heart rate of 250 bpm'),
    (dict(sport='Paddle', dist=12000, moving=40, elapsed=4000, avg=300.0), 'moving time of 40 s'),
    (dict(sport='Row', elapsed=100 * 3600), 'hours'),
])
def test_impossible_activities_are_flagged_with_a_reason(db, kw, word):
    ride(db, 'bad', **kw)
    assert word in sanity.flag(db, 'bad')


def test_dismissing_is_permanent_and_charts_see_the_ride_again(db):
    ride(db, 'bad', avg=1133.0)
    sanity.flag(db, 'bad'); db.commit()
    assert [f['id'] for f in sanity.flagged(db, 1)] == ['bad']
    assert db.execute('SELECT COUNT(*) FROM Activity WHERE ' + sanity.SANE_SQL).fetchone()[0] == 0
    looks_wrong.keep(db, 'bad'); db.commit()
    assert sanity.flagged(db, 1) == [] and sanity.flag(db, 'bad') is None          # never flagged again
    assert db.execute('SELECT COUNT(*) FROM Activity WHERE ' + sanity.SANE_SQL).fetchone()[0] == 1


def test_scan_all_flags_old_data_but_leaves_dismissed_alone(db):
    ride(db, 'a', avg=1133.0); ride(db, 'b', avg=900.0); ride(db, 'c')
    looks_wrong.keep(db, 'b'); db.commit()
    assert sanity.scan_all(db) == 1
    assert [f['id'] for f in sanity.flagged(db, 1)] == ['a']


@pytest.mark.parametrize('kw', [
    dict(sport='Run', dist=42195, moving=7800, elapsed=7800, avg=5.41, top=7.5, gain=200, kcal=2800, hr=168, hr_max=185),    # a 2:10 marathon
    dict(sport='Run', dist=160000, moving=80000, elapsed=86000, avg=2.0, top=5.0, gain=6000, kcal=12000),                      # a 100-mile trail race
    dict(sport='Run', dist=1500, moving=210, elapsed=210, avg=7.1, top=9.0, gain=0),                                            # a 3:30 1500 m
    dict(sport='Walk', dist=20000, moving=4800, elapsed=4800, avg=4.17, top=6.0, gain=50),                                      # a race walk
    dict(sport='Walk', dist=3000, moving=9000, elapsed=9000, avg=0.33, top=1.5, gain=10),                                       # a stroll with the dog
    dict(sport='Hike', dist=6000, moving=14400, elapsed=20000, avg=0.42, top=3.0, gain=1600, kcal=2500),                        # a steep mountain day
    dict(sport='Swim', dist=25000, moving=28000, elapsed=29000, avg=0.9, top=0, gain=0, hr=150),                                # a long open-water swim
    dict(sport='Swim', dist=140, moving=3600, elapsed=3700, avg=0.04, top=0, gain=0),                                           # a few lengths, a long rest
    dict(sport='Ski', dist=60000, moving=14000, elapsed=25000, avg=4.3, top=35.0, gain=0, hr=120),                              # 126 km/h downhill
    dict(sport='Other', dist=0, moving=0, elapsed=0, avg=0, top=0, gain=0, kcal=0),                                             # yoga logged with nothing
])
def test_hard_but_real_activities_of_other_sports_pass(db, kw):
    ride(db, 'ok', **kw)
    assert sanity.flag(db, 'ok') is None


def test_flagged_activities_of_every_sport_are_listed_and_left_out_of_the_charts(db):
    ride(db, 'walk', sport='Walk', dist=8000, moving=1440, avg=5.6, top=30.0)
    ride(db, 'blip', dist=40)
    ride(db, 'swim', sport='Swim', dist=100, moving=0, elapsed=0, avg=0, top=0, hr=12)     # too short to be a blip: only rides are
    assert sanity.scan_all(db) == 3
    listed = {f['id']: f for f in sanity.flagged(db, 1)}
    assert sorted(listed) == ['blip', 'swim', 'walk'] and [i for i, f in listed.items() if f['isBlip']] == ['blip']
    assert sanity.blip_ids(db, 1) == ['blip']
    assert db.execute('SELECT COUNT(*) FROM Activity WHERE ' + sanity.SANE_SQL).fetchone()[0] == 0
    looks_wrong.keep(db, 'walk')
    assert db.execute('SELECT id FROM Activity WHERE ' + sanity.SANE_SQL).fetchall()[0][0] == 'walk'


def test_a_broken_moving_time_can_take_the_elapsed_time(db):
    import json
    ride(db, 'gpx', sport='Run', dist=11779.9, moving=9, elapsed=4200, avg=1308.8778, top=0, gain=0, kcal=1399)    # timestamps bunched at both ends
    assert 'moving time of 9 s' in sanity.flag(db, 'gpx')
    assert sanity.flagged(db, 1)[0]['elapsedFix'] == 4200
    assert looks_wrong.use_elapsed(db, 'gpx')
    r = db.execute("SELECT movingTime, averageSpeed, flagReason, rawData FROM Activity WHERE id='gpx'").fetchone()
    assert (r['movingTime'], r['averageSpeed'], r['flagReason']) == (4200, 2.8047, None) and 'fileMoving' not in json.loads(r['rawData'])
    assert [f['before'] for f in checks.history(db, 'gpx')[0]['figures'] if f['column'] == 'movingTime'] == [9]     # the file's, to undo to
    assert not looks_wrong.use_elapsed(db, 'gpx')                                  # nothing left to put right


@pytest.mark.parametrize('kw', [
    dict(dist=30000, moving=5400, elapsed=6000, avg=1133.0),                      # the moving time is fine: it's the speed that's wrong
    dict(sport='Run', dist=11000, moving=9, elapsed=200, avg=1222.0),             # 55 m/s from start to finish is no run either
    dict(dist=20000, moving=3, elapsed=50000, avg=6666.0),                        # 0.9 mph over the elapsed time: "barely moved" instead
    dict(dist=20000, moving=3, elapsed=3, avg=6666.0),                            # no elapsed time to go on
])
def test_the_elapsed_time_is_not_offered_when_it_does_not_put_it_right(db, kw):
    ride(db, 'bad', **kw)
    assert sanity.flag(db, 'bad')
    assert sanity.flagged(db, 1)[0]['elapsedFix'] is None and not looks_wrong.use_elapsed(db, 'bad')


def test_changing_the_sport_checks_it_against_the_new_one(db):
    from services import convert
    ride(db, 'car', dist=8000, moving=1440, avg=5.6, top=30.0)                    # 20 km/h, 108 km/h top: a ride, not a walk
    assert sanity.flag(db, 'car') is None
    convert.change_sport(db, 'ride', 'car', 'Walk')
    assert 'not possible walking' in db.execute("SELECT flagReason FROM Activity WHERE id='car'").fetchone()[0]
    convert.change_sport(db, 'workout', 'car', 'Ride')
    assert db.execute("SELECT flagReason FROM Activity WHERE id='car'").fetchone()[0] is None


def dated(db, rid, local, utc=None, **kw):
    ride(db, rid, **kw)
    db.execute('UPDATE Activity SET startDateLocal=?, startDate=? WHERE id=?', [local, utc or local, rid])
    db.commit()


def test_a_start_after_today_is_flagged(db):
    from datetime import datetime, timedelta, timezone
    dated(db, 'avinox', '2106-02-08T23:46:37')                                    # a clock reset to 1970, wrapped round to 2106
    assert 'starts on 8 Feb 2106, which is in the future: the clock of the device was wrong' in sanity.flag(db, 'avinox')
    soon = (datetime.now(timezone.utc) + timedelta(hours=14)).strftime('%Y-%m-%dT%H:%M:%S')
    dated(db, 'kiwi', soon, sport='Run')                                          # New Zealand's evening is still today here
    assert sanity.flag(db, 'kiwi') is None


def test_the_real_start_can_be_given(db):
    import json
    dated(db, 'avinox', '2106-02-08T23:46:37', utc='2106-02-08T23:46:37+00:00')
    db.execute("UPDATE Activity SET startLat=51.5, startLng=-0.12, weatherSummary='Sunny', weatherTempC=9 WHERE id='avinox'")
    db.execute("INSERT INTO BestEffort (activityId, activityDate, distanceMi, elapsedSecs) VALUES ('avinox', '2106-02-08', 1, 180)")
    sanity.flag(db, 'avinox')
    for refused in ('not a date', '2107-01-01T10:00'):
        with pytest.raises(ValueError):
            looks_wrong.set_start(db, 'avinox', refused)
    assert looks_wrong.set_start(db, 'avinox', '2025-04-21T14:30') == 'avinox'
    r = db.execute("SELECT startDate, startDateLocal, flagReason, weatherSummary, rawData FROM Activity WHERE id='avinox'").fetchone()
    assert (r['startDateLocal'], r['startDate']) == ('2025-04-21T14:30:00', '2025-04-21T13:30:00')       # London in summer time
    assert r['flagReason'] is None and r['weatherSummary'] is None                                       # looked up again for the real hour
    assert 'fileStart' not in json.loads(r['rawData'])
    assert [(f['before'], f['after']) for f in checks.history(db, 'avinox')[0]['figures']] == [('2106-02-08T23:46:37', '2025-04-21T14:30:00')]
    assert db.execute("SELECT activityDate FROM BestEffort WHERE activityId='avinox'").fetchone()[0] == '2025-04-21'


def test_a_reimport_does_not_offer_the_wrong_date_back(db):
    from services import reimport
    dated(db, 'r', '2025-04-21T14:30:00')
    saved = db.execute(f"SELECT *, {_streams.sql()} FROM Activity WHERE id='r'").fetchone()
    assert reimport.differences(saved, {'startDateLocal': '2106-02-08T23:46:37'}) == []
    assert [d['label'] for d in reimport.differences(saved, {'startDateLocal': '2025-04-21T16:30:00'})] == ['Start']


def test_gps_altitude_noise_is_not_counted_as_climbing():
    flat_noisy = [100 + (1.5 if i % 2 else -1.5) for i in range(200)]
    assert _gain_smoothed(flat_noisy) < 3
    hill = [100 + i * 0.5 for i in range(100)] + [150 - i * 0.5 for i in range(100)]
    assert 45 < _gain_smoothed(hill) < 52


def gpx(points):
    pts = ''.join('<trkpt lat="%.6f" lon="-0.12"><ele>10</ele><time>2026-01-01T10:%02d:%02dZ</time></trkpt>' % (lat, t // 60, t % 60) for t, lat in points)
    return ('<gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><type>walking</type><trkseg>%s</trkseg></trk></gpx>' % pts).encode()


def test_a_slow_walk_with_repeating_gps_fixes_still_counts_as_moving():
    # 1.2 m/s walk (about 2.7 mph) where the phone repeats each position for two seconds before jumping
    pts = [(t, 51.5 + (t // 2) * 2.4 / 111320) for t in range(0, 600)]
    asphalt = parse_gpx(gpx(pts))
    on_foot = parse_gpx(gpx(pts), stopped_speed=0.5)
    assert on_foot['movingTime'] > 550
    assert on_foot['movingTime'] > asphalt['movingTime']


def test_no_distance_and_no_time_is_a_blip_and_each_reason_has_a_group(db):
    ride(db, 'empty', sport='Walk', dist=0, moving=0, elapsed=0, avg=0, top=0)       # Apple Health's route of one stale location
    ride(db, 'fast', avg=30.0, top=40.0, hr_max=260)
    for a in ('empty', 'fast'):
        sanity.flag(db, a)
    listed = {f['id']: f for f in sanity.flagged(db, 1)}
    assert listed['empty']['isBlip'] and listed['empty']['groups'] == ['nothing'] and not listed['fast']['isBlip']
    assert listed['fast']['groups'] == ['speed', 'top', 'hr']                 # "top heart rate of ..." isn't taken for a top speed
    assert sanity.group_counts(listed.values()) == [('speed', 'Impossible average speed', 1), ('top', 'Impossible top speed', 1),
                                                    ('nothing', 'No distance and no time', 1), ('hr', 'Heart rate sensor fault', 1)]
    assert sanity.reason_groups('lasts 80 hours; a reason an older version gave') == ['long']


# ---------- where a top speed or heart rate came from (spikes), and leaving out a spike ----------

def track(n=600, mps=3.0, hr=None):
    """Streams of an activity going north at `mps`, one reading a second: time, distance, latlng, velocity_smooth (and heartrate)."""
    out = {'time': {'data': list(range(n))}, 'distance': {'data': [round(i * mps, 1) for i in range(n)]},
           'latlng': {'data': [[51.5 + i * mps / 111320, -0.12] for i in range(n)]}, 'velocity_smooth': {'data': [mps] * n}}
    if hr:
        out['heartrate'] = {'data': [hr] * n}
    return out


def act_row(sport='Run', top=28.33, hr_max=None):
    return {'sportType': sport, 'maxSpeed': top, 'maxHeartrate': hr_max}


def test_the_top_speed_limit_is_the_sports_own():
    assert round(sanity.top_limit('Run'), 2) == round(sanity.top_limit('Hike'), 2) == 17.88       # 64 km/h on foot
    assert round(sanity.top_limit('MountainBikeRide'), 2) == 35.76                                  # 129 km/h on a bike
    assert sanity.top_limit('Swim') is None and sanity.top_limit('AlpineSki') is None


def test_a_spike_as_the_gps_settles_is_found_where_it_is_and_can_be_left_out():
    """A real run's: 102 km/h at 0:01 and 39 km/h after it, while the distance moved 3 m a second."""
    s = track()
    s['velocity_smooth']['data'][1:3] = [28.33, 10.8]
    s['velocity_smooth']['data'][300] = 4.5                                 # its real fastest, at 15 km
    (sp,) = sanity.spikes(act_row(), s, 'metric')
    assert sp['kind'] == 'speed' and sp['stream'] == 'velocity_smooth' and sp['fixable']
    assert [(r['i0'], r['i1'], r['t'], r['n']) for r in sp['runs']] == [(1, 2, 1, 2)]     # the 39 km/h is the same spike settling
    assert sp['top_after'] == 4.5 and sp['counted_m'] == 6
    assert sp['text'] == ('The 102 km/h is 2 readings at the start, 0:01 in, but the distance changed only 6 m then. Thus this is a GPS error, '
                          'and not real speed.')


def test_a_spike_mid_way_says_how_far_and_how_long_in():
    s = track(n=2000)
    s['velocity_smooth']['data'][1400] = 28.33
    (sp,) = sanity.spikes(act_row(), s, 'metric')
    assert sp['fixable'] and sp['text'].startswith('The 102 km/h is one reading at 4.2 km, 23:20 in, but')


def test_a_walk_that_ends_in_a_car_is_not_a_spike():
    """A real walk's last 25 s: the watch left on in the car, 45 to 76 km/h, and the distance counted it."""
    s = track(n=600, mps=1.4)
    for k, i in enumerate(range(575, 600)):
        v = 12.5 + k * 0.33
        s['velocity_smooth']['data'][i] = v
        s['distance']['data'][i] = s['distance']['data'][i - 1] + v
    (sp,) = sanity.spikes(act_row('Walk', top=21.1), s, 'metric')
    assert not sp['fixable'] and sp['runs'][0]['i0'] == 575 and sp['runs'][0]['end']    # from where the car set off, to the end
    assert "This is real movement, faster than anyone on foot, and not a GPS spike. Thus Headwind cannot remove it" in sp['text']


def test_minutes_over_the_limit_are_more_than_a_spike():
    s = track()
    s['velocity_smooth']['data'][100:300] = [28.0] * 200
    (sp,) = sanity.spikes(act_row(top=28.0), s, 'metric')
    assert not sp['fixable'] and 'over 3:20 in total. This is more than a spike' in sp['text']


def test_a_heart_rate_spike_is_found_and_left_out_below_the_limit():
    """A real ride's: 237 to 239 bpm for 4 readings at 6:36, strap contact."""
    s = track(n=1200, mps=6.0, hr=150)
    s['heartrate']['data'][396:400] = [239, 237, 237, 237]
    s['heartrate']['data'][800] = 182
    got = sanity.spikes(act_row('Ride', top=12.0, hr_max=243), s, 'metric')
    assert [g['kind'] for g in got] == ['hr']                                # its top speed is fine
    (sp,) = got
    assert sp['fixable'] and sp['stream'] == 'heartrate' and sp['top_after'] == 182
    assert sp['text'] == ('The 243 bpm is 4 readings at 2.4 km, 6:36 in, of up to 239 bpm. The strap lost contact, thus this is not your heart '
                          'rate.')


def test_with_nothing_to_look_in_it_says_so_and_offers_nothing():
    got = sanity.spikes(act_row('Ride', top=60.0, hr_max=260), {}, 'metric')
    assert [(g['kind'], g['fixable']) for g in got] == [('speed', False), ('hr', False)]
    assert got[0]['text'] == 'There is no recorded speed or track that shows where the 216 km/h is from, thus Headwind cannot remove it.'
    assert got[1]['text'] == 'There is no recorded heart rate that shows where the 260 bpm is from, thus Headwind cannot remove it.'


def test_a_device_top_speed_that_is_not_in_the_recording_takes_the_recordings():
    (sp,) = sanity.spikes(act_row(top=28.33), track(), 'metric')
    assert sp['fixable'] and sp['runs'] == [] and sp['top_after'] == 3.0
    assert sp['text'] == "The top speed in the recording is 11 km/h, but the 102 km/h from the device is not in it."


def test_a_gps_jump_the_distance_counted_is_not_left_out():
    """No speed stream (a GPX): the speeds between points, from the distance, which counted the jump."""
    s = track()
    del s['velocity_smooth']
    for i in range(300, 600):
        s['distance']['data'][i] += 600                                     # one point 300 m out and back
    (sp,) = sanity.spikes(act_row(top=30.0), s, 'metric')
    assert sp['stream'] is None and not sp['fixable'] and 'the distance counted' in sp['text']


def test_leaving_out_a_spike_keeps_the_recording_and_puts_it_back(db):
    ride(db, 'run', sport='Run', dist=1797, moving=600, elapsed=600, avg=3.0, top=28.33)
    s = track()
    s['velocity_smooth']['data'][1:3] = [28.33, 10.8]
    _streams.save(db, 'run', s)
    before, after, kept = sanity.leave_out_spikes(db, 'run')
    assert before == {'maxSpeed': 28.33} and after == {'maxSpeed': 3.0} and kept == ['velocity_smoothRecorded']
    now = _streams.load(db, 'run')
    assert now['velocity_smooth']['data'][:4] == [3.0, 3.0, 3.0, 3.0]        # filled as a dropout is: the reading before
    assert now['velocity_smoothRecorded'] == s['velocity_smooth'] and now['distance'] == s['distance']
    assert db.execute("SELECT maxSpeed, distance, movingTime FROM Activity WHERE id='run'").fetchone()[:] == (3.0, 1797, 600)
    sanity.put_back_spikes(db, 'run', before, kept)
    assert _streams.load(db, 'run') == s and db.execute("SELECT maxSpeed FROM Activity WHERE id='run'").fetchone()[0] == 28.33
    ride(db, 'none', sport='Run', top=28.33)
    assert sanity.leave_out_spikes(db, 'none') is None                       # no streams: nothing to leave out
