"""The activity page by sport (services/activity_detail.py, routes/activities.detail): splits and pace on foot, a pool swim's sets and SWOLF, a ski day's
runs, the device's laps from a FIT file, and what's hidden where it doesn't fit. Throwaway DB, no network."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from services import activity_detail as ad, parser
from services import streams as stream_store


def streams(speed_mps, secs, alt=None, every=1):
    t = list(range(0, secs + 1, every))
    s = {'time': {'data': t}, 'distance': {'data': [round(speed_mps * x, 2) for x in t]}}
    if alt:
        s['altitude'] = {'data': [alt(x) for x in t]}
    return s


def test_views():
    assert [ad.view(s) for s in ('Ride', 'E-Bike Ride', 'Run', 'Trail Run', 'Walk', 'Hike', 'Swim', 'Alpine Ski', 'Ski', 'Snowboard',
                                 'Backcountry Ski', 'BackcountrySki', 'Nordic Ski', 'NordicSki', 'cross_country_skiing_ws', 'Stand Up Paddling', 'Windsurf', 'Kitesurf', 'Yoga')] == \
        ['ride', 'ride', 'foot', 'foot', 'foot', 'foot', 'swim', 'ski', 'ski', 'ski', 'tour', 'tour', 'nordic', 'nordic', 'nordic', 'water', 'water', 'water', 'other']


def test_splits_per_km_use_moving_time_and_keep_the_part_left_over():
    s = streams(3.0, 2000)                                     # 6 km at 3 m/s: 333 s a km
    t, d = s['time']['data'], s['distance']['data']
    t[1000:] = [x + 600 for x in t[1000:]]                     # a 10-minute stop (the device paused) after 3 km
    out = ad.splits(s, 'foot', 'metric')
    assert [x['n'] for x in out] == [1, 2, 3, 4, 5, 6]
    assert all(abs(x['secs'] - 333) <= 1 for x in out)         # the stop isn't in any split
    s = streams(3.0, 1700)                                     # 5.1 km: five whole km and 100 m
    out = ad.splits(s, 'foot', 'metric')
    assert len(out) == 6 and out[-1]['dist_m'] == pytest.approx(100, abs=1)
    assert len(ad.splits(streams(3.0, 1690), 'foot', 'metric')) == 5    # 70 m left over: under a tenth of a km, not shown


def test_swim_splits_are_per_100_m_and_imperial_foot_splits_per_mile():
    assert len(ad.splits(streams(1.0, 1000), 'swim')) == 10
    assert len(ad.splits(streams(3.0, 1100), 'foot', 'imperial')) == 2  # 3.3 km: two miles and a bit (a bit < a tenth of a mile)


def test_pace_series_is_seconds_per_unit_with_gaps_for_stops():
    s = streams(4.0, 600)
    s['distance']['data'][300:330] = [s['distance']['data'][300]] * 30       # standing still for 30 s
    p = ad.pace_series(s, 'foot', 'metric', points=600)
    assert p['values'][100] == 250 and None in p['values']                  # 4 m/s is 4:10 a km


def test_pace_points_carry_their_time_and_distance():
    s = streams(4.0, 600)
    s['time']['data'] = [t + 50 for t in s['time']['data']]                  # a clock that doesn't start at 0
    p = ad.pace_series(s, 'foot', 'metric', points=100)
    assert p['secs'] == [s['time']['data'][i] - 50 for i in p['idx']]
    assert p['dist'] == p['labels'] == [round(s['distance']['data'][i] / 1000, 2) for i in p['idx']]


def test_pauses_are_the_stops_the_time_stream_jumps_over():
    s = streams(3.0, 2000)
    t, d = s['time']['data'], s['distance']['data']
    t[1000:] = [x + 600 for x in t[1000:]]                     # paused for 10 minutes after 3 km
    d[1500:1560] = [d[1500]] * 60                              # and stood still for a minute later, recording all the while
    assert ad.pauses(s) == [[999, 1600]]                        # only the pause: the recorded stop shows as itself
    t[1800:] = [x + 40 for x in t[1800:]]                      # 40 s with no record but 120 m covered: smart recording, not a stop
    d[1800:] = [x + 120 for x in d[1800:]]
    assert ad.pauses(s) == [[999, 1600]]
    assert ad.pauses({'time': {'data': [0, 1, 2, 60, 61]}}) == [[2, 60]]       # no distance: any jump is a stop
    assert ad.chart_axes({'time': {'data': [0, 1]}, 'distance': {'data': [0, 0]}}) == ['time']    # a distance that goes nowhere isn't one


def test_pool_sets_break_at_each_rest():
    lengths = [{'t': i * 30, 'secs': 30, 'active': True, 'strokes': 15, 'stroke': 'freestyle'} for i in range(4)]
    lengths += [{'t': 120, 'secs': 45, 'active': False}]
    lengths += [{'t': 165 + i * 40, 'secs': 40, 'active': True, 'strokes': 20, 'stroke': 'breaststroke'} for i in range(2)]
    p = ad.pool({'lengths': lengths, 'pool_m': 25.0, 'laps': []})
    assert (p['lengths'], p['dist_m'], p['rest_secs'], p['strokes']) == (6, 150.0, 45, 100)
    assert [(x['lengths'], x['stroke'], x['swolf'], x['rest_after']) for x in p['sets']] == [(4, 'Freestyle', 45, 45), (2, 'Breaststroke', 60, 0)]
    assert p['swolf'] == round((4 * 45 + 2 * 60) / 6)
    assert ad.pool({'laps': []}) is None


def test_ski_runs_come_from_the_descents():
    # up a lift for 10 min (+300 m), down for 5 min (-300 m), twice, with a little rise in the middle of the second run
    def alt(x):
        c = x % 900
        base = 1500 + (c / 600 * 300 if c < 600 else 300 - (c - 600) / 300 * 300)
        return base + (8 if 1650 < x < 1660 else 0)
    s = streams(5.0, 1799, alt)
    s['velocity_smooth'] = {'data': [5.0] * len(s['time']['data'])}
    out = ad.ski_runs(s)
    assert len(out['runs']) == 2 and all(abs(r['drop_m'] - 300) < 20 for r in out['runs'])
    assert out['lift_secs'] >= 1100 and out['top_mps'] == 5.0


def tour():
    """A made-up ski tour: 20 m down to the start, up 400 m in an hour with a dip of 20 m and then 20 minutes at the top, down in 10 minutes, and
    up and down 200 m again."""
    plan = [(120, -20, 1.0, 100), (1800, 200, 0.8, 140), (120, -20, 0.8, 130), (1800, 220, 0.8, 140), (1200, 0, 0.0, 90), (600, -400, 6.0, 120),
            (1800, 200, 0.8, 145), (300, -200, 8.0, 125)]
    s = {k: {'data': []} for k in ('time', 'distance', 'altitude', 'velocity_smooth', 'heartrate')}
    t = d = 0
    alt = 1500.0
    for secs, vert, mps, hr in plan:
        for _ in range(secs):
            for k, v in (('time', t), ('distance', round(d, 2)), ('altitude', alt), ('velocity_smooth', mps), ('heartrate', hr)):
                s[k]['data'].append(v)
            t, d, alt = t + 1, d + mps, alt + vert / secs
    return s


def test_a_ski_tour_is_its_climbs_and_descents():
    out = ad.tour_legs(tour())
    assert [(x['kind'], x['n']) for x in out['legs']] == [('climb', 1), ('descent', 1), ('climb', 2), ('descent', 2)]     # the dip splits nothing
    first, down, second, last = out['legs']
    assert abs(first['vert_m'] - 400) <= 3 and first['hr'] == 140
    assert abs(first['secs'] - 3720) <= 10 and abs(first['rate'] - 387) <= 5      # slow, but moving all the way
    assert first['top_mps'] is None and down['rate'] is None and down['top_mps'] == 6.0
    assert abs(down['secs'] - 600) <= 10                                         # the 20 minutes at the top are in neither
    assert (out['climbs'], out['descents'], out['top_mps']) == (2, 2, 8.0)
    assert out['up_m'] == first['vert_m'] + second['vert_m'] and out['down_secs'] == down['secs'] + last['secs']


def test_a_ski_tour_without_what_it_needs():
    s = tour()
    assert ad.tour_legs({k: v for k, v in s.items() if k != 'altitude'}) is None
    assert ad.tour_legs({}) is None
    assert ad.tour_legs(dict(s, altitude={'data': [1500] * len(s['time']['data'])})) is None      # flat: nothing to list
    bare = ad.tour_legs({k: s[k] for k in ('time', 'altitude')})                                 # no distance, speed or heart rate
    assert len(bare['legs']) == 4 and bare['top_mps'] is None
    assert all(x['dist_m'] is None and x['mps'] is None and x['hr'] is None for x in bare['legs'])


def _fit_msgs():
    start = datetime(2020, 11, 18, 19, 5, 0)
    laps = [{'start_time': start, 'total_timer_time': 600.0, 'total_distance': 1675.0, 'avg_heart_rate': 120, 'swim_stroke': 'mixed'}]
    lengths = [{'start_time': start + timedelta(seconds=30 * i), 'total_timer_time': 30.0, 'total_strokes': 14, 'swim_stroke': 'freestyle',
                'length_type': 'active', 'avg_swimming_cadence': 22} for i in range(3)]
    lengths.append({'start_time': start + timedelta(seconds=90), 'total_timer_time': 20.0, 'length_type': 'idle'})
    return start, laps, lengths


def test_fit_laps_keep_a_pool_swims_lengths_and_drop_a_single_lap():
    start, laps, lengths = _fit_msgs()
    d = json.loads(parser.fit_laps(laps, lengths, {'pool_length': 25.0, 'pool_length_unit': 'metric'}, start))
    assert d['pool_m'] == 25.0 and len(d['lengths']) == 4 and d['lengths'][3] == {'t': 90, 'secs': 20.0, 'active': False}
    assert d['laps'] == []                                     # one lap says nothing the summary doesn't
    assert parser.fit_laps(laps, [], {}, start) is None
    two = laps + [dict(laps[0], start_time=start + timedelta(seconds=600))]
    assert len(json.loads(parser.fit_laps(two, [], {}, start))['laps']) == 2


def test_auto_laps_that_repeat_the_splits_are_not_shown_twice():
    km_laps = json.dumps({'laps': [{'t': 333 * i, 'secs': 333, 'dist': 1000.0} for i in range(5)] + [{'t': 1665, 'secs': 35, 'dist': 100.0}]})
    a = {'sportType': 'Run', 'laps': km_laps}
    assert ad.for_activity(a, streams(3.0, 1700), 'metric')['laps'] == []
    assert len(ad.for_activity(a, streams(3.0, 1700), 'imperial')['laps']) == 6          # per-km laps aren't the mile splits
    pressed = json.dumps({'laps': [{'t': 0, 'secs': 600, 'dist': 2000.0}, {'t': 600, 'secs': 300, 'dist': 1200.0}, {'t': 900, 'secs': 400, 'dist': 1500.0}]})
    assert len(ad.for_activity({'sportType': 'Run', 'laps': pressed}, streams(3.0, 1700), 'metric')['laps']) == 3


HILLS = lambda x: 50 + (x % 600 if x % 600 <= 300 else 600 - x % 600) / 5        # every 10 minutes, 60 m up and down again


def with_gps(s):
    return dict(s, latlng={'data': [[51.0, -1.0 + i / 1e5] for i in range(len(s['time']['data']))]})


@pytest.mark.parametrize('sport', ['VirtualRide', 'Ride', 'Run', 'Hike'])
@pytest.mark.parametrize('up', [{'up': 0}, {}])                 # Zwift's FIT file, and a TCX file, which has no climb for a lap
def test_laps_with_no_climb_in_the_file_get_the_tracks(sport, up):
    s = with_gps(streams(3.0, 1800, HILLS))
    laps = json.dumps({'laps': [{'t': t, 'secs': n, 'dist': 3 * n + 50 * i, **up} for i, (t, n) in enumerate([(0, 150), (150, 150), (300, 300), (600, 1200)])]})
    out = ad.for_activity({'sportType': sport, 'laps': laps}, s)
    assert out['lap_climb'] and [x['up'] for x in out['laps']] == pytest.approx([30, 30, 0, 120], abs=3)
    assert sum(x['up'] for x in out['laps']) == pytest.approx(parser.missing_climb(s, sport), abs=0.3)      # the same climb as the whole


def test_the_climb_of_laps_stays_where_the_device_gave_it_or_the_track_cant_tell():
    s = with_gps(streams(3.0, 1800, HILLS))
    laps = lambda *ups: json.dumps({'laps': [{'t': 600 * i, 'secs': 600, 'dist': 1800 + 90 * i, 'up': u} for i, u in enumerate(ups)]})
    got = lambda sport, st, *ups: (lambda o: (o['lap_climb'], [x['up'] for x in o['laps']]))(ad.for_activity({'sportType': sport, 'laps': laps(*ups)}, st))
    assert got('Ride', s, 55, 0, 60) == (False, [55, 0, 60])                   # its own 0 for a flat lap is right
    for sport, st in (('Ride', with_gps(streams(3.0, 1800, lambda x: 50 + x % 3))),              # flat, with noise
                      ('Ride', streams(3.0, 1800, HILLS)),                                       # indoors: the drift of a barometer
                      ('Ride', with_gps(streams(3.0, 1800))), ('Ride', {}),                      # no altitude, no recording
                      ('Alpine Ski', s), ('Kitesurf', s)):                                       # lifts, and the GPS on the water
        assert got(sport, st, 0, 0, 0) == (False, [0, 0, 0])


def test_a_crop_keeps_the_laps_inside_it_shifted_to_its_start():
    laps = json.dumps({'laps': [{'t': 0, 'secs': 100}, {'t': 100, 'secs': 100}, {'t': 200, 'secs': 100}, {'t': 300, 'secs': 50}]})
    d = json.loads(parser.crop_laps(laps, 100, 150))                    # the laps that start inside the window
    assert [x['t'] for x in d['laps']] == [0, 100]
    assert parser.crop_laps(laps, 290, 100) is None            # one lap left


def test_reimport_fills_in_laps_without_asking(tmp_path):
    from flask import Flask
    import database
    from services import reimport
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, elapsedTime) VALUES ('s', 'Swim', 'Swim', '2020-11-18T19:05:00', 1675, 2550, 2550)")
        saved = db.execute(f"SELECT *, {stream_store.sql()} FROM Activity WHERE id='s'").fetchone()
        start, laps, lengths = _fit_msgs()
        act = {'distance': 1675, 'movingTime': 2550, 'elapsedTime': 2550, 'startDateLocal': '2020-11-18T19:05:00',
               'laps': parser.fit_laps(laps, lengths, {'pool_length': 25.0}, start)}
        assert reimport.propose(db, saved, act, 'Strava export') is False      # the same swim: nothing to choose
        assert json.loads(db.execute("SELECT laps FROM Activity WHERE id='s'").fetchone()[0])['pool_m'] == 25.0


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app as app_module
    import config
    import database
    from services import credentials

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'web.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    start, laps, lengths = _fit_msgs()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("UPDATE Settings SET units='metric' WHERE id=1")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        def ins(aid, *row, st=None):
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime, totalElevationGain, "
                       "averageCadence, laps) VALUES (?,?,?,1,?,?,?,?,?,?,?)", [aid, *row])
            stream_store.save(db, aid, st)
        ins('run', 'Parkrun', 'Run', '2026-10-01T09:00:00', 5000, 1500, 1500, 30, 85, None, st=streams(5000 / 1500, 1500))
        ins('pool', 'Pool', 'Swim', '2026-10-02T09:00:00', 100, 140, 140, 0, 22, parser.fit_laps(laps, lengths, {'pool_length': 25.0}, start))
        ins('sup', 'Paddle', 'Stand Up Paddling', '2026-10-03T09:00:00', 8000, 3600, 3600, 120, None, None, st=streams(2.2, 3600))
        ins('yoga', 'Yoga', 'Yoga', '2026-10-04T09:00:00', 0, 3600, 3600, 0, None, None)
        ins('ride', 'Ride', 'Ride', '2026-10-05T09:00:00', 30000, 3600, 3600, 300, 80, None, st=streams(30000 / 3600, 3600))
        ins('tour', 'Ski tour', 'BackcountrySki', '2026-01-06T09:00:00', 11000, 6500, 7740, 640, None, None, st=tour())
        ins('nordic', 'Loipe', 'NordicSki', '2026-01-07T09:00:00', 11000, 6500, 7740, 640, None, None, st=tour())
        ins('zwift', 'Zwift', 'VirtualRide', '2026-10-06T09:00:00', 5400, 1800, 1800, 180, 80,
            json.dumps({'laps': [{'t': 0, 'secs': 600, 'dist': 1800, 'up': 0}, {'t': 600, 'secs': 1200, 'dist': 3600, 'up': 0}]}),
            st=with_gps(streams(3.0, 1800, HILLS)))
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_each_sport_gets_its_own_page(client):
    run = client.get('/activities/run').get_data(as_text=True)
    assert 'Avg Pace' in run and '5:00 /km' in run and 'id="splitsCard"' in run and 'id="paceChart"' in run and '170 spm' in run
    assert 'id="speedChart"' not in run and 'Avg Speed' not in run
    pool = client.get('/activities/pool').get_data(as_text=True)
    assert 'id="poolCard"' in pool and 'Avg SWOLF' in pool and '3 &times; 25 m pool' in pool and 'Stroke Rate' in pool
    assert 'Elevation Gain' not in pool
    sup = client.get('/activities/sup').get_data(as_text=True)
    assert 'Avg Speed' in sup and 'Elevation Gain' not in sup and 'id="speedChart"' in sup     # speed worked out from distance and time
    yoga = client.get('/activities/yoga').get_data(as_text=True)
    assert '>Distance<' not in yoga and 'Avg Speed' not in yoga and 'Elevation Gain' not in yoga
    tour_page = client.get('/activities/tour').get_data(as_text=True)
    assert 'id="tourCard"' in tour_page and 'Climb&nbsp;2' in tour_page and 'Descent&nbsp;2' in tour_page and 'id="skiCard"' not in tour_page
    assert '>Climbing<' in tour_page and '2 climbs, ' in tour_page and '>Descending<' in tour_page and 'Elevation Gain' in tour_page
    assert 'mostly lifts' not in tour_page
    down = ad.tour_legs(tour())['down_m']
    assert f'↓ {down} m loss' in tour_page                                       # the same as its descents add up to
    ride = client.get('/activities/ride').get_data(as_text=True)
    assert 'Avg Speed' in ride and '80 rpm' in ride and 'id="splitsCard"' not in ride and 'id="kitCard"' not in ride


def test_a_nordic_ski_has_splits_with_its_speed(client):
    page = client.get('/activities/nordic').get_data(as_text=True)
    assert 'id="tourCard"' not in page and 'id="skiCard"' not in page
    assert 'Avg Speed' in page and 'id="speedChart"' in page and 'id="paceChart"' not in page       # speed, as in its lists and segments
    card = page[page.index('id="splitsCard"'):]
    card = card[:card.index('</table>')]
    assert '>Speed</th>' in card and '>Pace</th>' not in card and '>Up</th>' in card and '>HR</th>' in card
    want = ad.splits(tour(), 'nordic', 'metric')
    assert card.count('<tr') == len(want) + 1
    assert re.findall(r'color:var\(--accent\)', card)                                               # the fastest km stands out
    assert f'{want[0]["mps"] * 3.6:.1f} km/h' in card


def test_a_nordic_skis_splits_leave_out_stops_and_replace_the_watchs_lap_each_km():
    s = streams(4.0, 1500)                                     # 6 km at 4 m/s: 250 s a km
    s['time']['data'][600:] = [x + 300 for x in s['time']['data'][600:]]
    km = {'laps': [{'t': i * 250, 'secs': 250, 'dist': 1000} for i in range(6)]}
    own = {'laps': [{'t': 0, 'secs': 500, 'dist': 2000}, {'t': 500, 'secs': 1000, 'dist': 4000}]}
    out = ad.for_activity({'sportType': 'NordicSki', 'laps': json.dumps(km)}, s, 'metric')
    assert [x['n'] for x in out['splits']] == [1, 2, 3, 4, 5, 6] and all(abs(x['secs'] - 250) <= 1 for x in out['splits'])
    assert out['laps'] == [] and out['pace'] is None
    assert len(ad.for_activity({'sportType': 'NordicSki', 'laps': json.dumps(own)}, s, 'metric')['laps']) == 2


def test_a_saved_zwift_rides_laps_show_their_climb(client):
    page = client.get('/activities/zwift').get_data(as_text=True)
    card = page[page.index('id="lapsCard"'):]
    card = card[:card.index('</table>')]
    assert 'with the climb from the track' in card
    ups = [float(v) for v in re.findall(r'data-sort="([\d.]+)">\d+ m</td>', card)]
    assert ups == pytest.approx([60, 120], abs=4)


def test_the_old_ride_addresses_still_lead_to_the_activity(client):
    """The pages were at /rides/<id>: old links, bookmarks and friends' links are sent on, a form's POST as a POST (308), with the query."""
    r = client.get('/rides/run?map=1')
    assert r.status_code == 308 and r.headers['Location'].endswith('/activities/run?map=1')
    assert client.get('/rides/run', follow_redirects=True).status_code == 200
    r = client.post('/rides/run/notes', data={'notes': 'x'})
    assert r.status_code == 308 and r.headers['Location'].endswith('/activities/run/notes')


def test_any_sport_with_a_track_downloads_as_gpx_named_by_its_sport(client):
    import database
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime) "
                   "VALUES ('trail', NULL, 'Trail Run', 1, '2026-10-06T08:00:00Z', '2026-10-06T09:00:00', 200, 60, 60)")
        stream_store.save(db, 'trail', {'latlng': {'data': [[51.5, -0.1], [51.501, -0.1]]}, 'time': {'data': [0, 60]}})
        db.commit()
    assert 'Download GPX' in client.get('/activities/trail').get_data(as_text=True)
    r = client.get('/activities/trail/gpx')
    assert r.status_code == 200 and '<name>Trail Run</name>' in r.get_data(as_text=True)


def test_a_new_segments_charts_have_every_point_of_the_streams(client):
    """GET /activities/<id>/charts: the page's own series have about 300 points for the whole activity, too few for a short segment."""
    import database
    n = 2000
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime) "
                   "VALUES ('long', 'Long', 'Ride', 1, '2026-10-06T08:00:00Z', '2026-10-06T09:00:00', 10000, 2000, 2000)")
        stream_store.save(db, 'long', {'latlng': {'data': [[51.5 + i / 1e5, -0.1] for i in range(n)]}, 'time': {'data': list(range(n))},
                                       'distance': {'data': [5.0 * i for i in range(n)]}, 'altitude': {'data': [100 + i / 100 for i in range(n)]},
                                       'velocity_smooth': {'data': [5.0] * n}})
        db.commit()
    d = client.get('/activities/long/charts').get_json()
    assert set(d['charts']) == {'elevation', 'speed'}
    assert len(d['dist']) == len(d['secs']) == n and all(len(v) == n for v in d['charts'].values())
    assert d['secs'][1234] == 1234 and None not in d['charts']['elevation']
    assert client.get('/activities/nothing/charts').status_code == 404
    pace = client.get('/activities/run/charts').get_json()['charts']
    assert 'speed' not in pace


def noisy_loop(gain=300, n=3600):
    """An hour up a hill and back down to the start, a point each second, the altitude 0.6 m up and down on the way."""
    return {'time': {'data': list(range(n))}, 'distance': {'data': [i * 3.0 for i in range(n)]},
            'altitude': {'data': [20 + gain * (1 - abs(2 * i / (n - 1) - 1)) + 0.6 * (i % 2) for i in range(n)]}}


@pytest.mark.parametrize('way', ['app', 'device', 'other gpx', 'none', 'uplift'])
def test_a_loop_goes_down_as_much_as_it_went_up(way):
    from gpxpy.geo import calculate_uphill_downhill
    alt = noisy_loop()['altitude']['data']
    saved = {'app': parser._gain_smoothed(alt), 'device': 300, 'other gpx': calculate_uphill_downhill(alt)[0], 'none': None, 'uplift': 40}[way]
    raw = sum(max(0, a - b) for a, b in zip(alt, alt[1:]))
    assert raw > 1000                                                            # what the page showed before
    assert ad.elevation_loss(noisy_loop(), saved) == pytest.approx(saved if way == 'other gpx' else 300, abs=5)


def test_a_loss_without_times_or_heights():
    alt = [100, None, 90, 80, 80.5, 60]
    assert ad.elevation_loss({'altitude': {'data': alt}}, None) == pytest.approx(40, abs=1)
    assert ad.elevation_loss({'altitude': {'data': alt}, 'time': {'data': list(range(0, 180, 30))}}, 0) == pytest.approx(40, abs=1)
    assert ad.elevation_loss({}, 100) == 0 and ad.elevation_loss({'altitude': {'data': [None, 5]}}, 100) == 0


def test_a_runs_splits_climb_without_the_noise():
    got = ad.splits(noisy_loop(), 'foot', 'metric')
    assert sum(x['up_m'] for x in got) == pytest.approx(300, abs=5) and sum(x['down_m'] for x in got) == pytest.approx(300, abs=5)


def test_the_lap_strava_adds_after_the_end_is_left_out():
    start = datetime(2026, 5, 1, 9, tzinfo=timezone.utc)
    lap = lambda t, secs, dist: {'start_time': start + timedelta(seconds=t), 'total_timer_time': secs, 'total_distance': dist}
    twice = [lap(0, 3000.4, 20000.0), lap(3604, 3000.4, 20000.0)]
    assert parser.fit_laps(twice, [], {}, start, 3600) is None                              # only the one lap is left
    saved = parser.fit_laps(twice, [], {}, start)                                           # as a version before this saved it
    for elapsed, n in ((3600, 0), (7300, 2), (None, 2)):                                    # two equal laps inside the activity stay
        assert len(ad.for_activity({'sportType': 'Ride', 'laps': saved, 'elapsedTime': elapsed}, {})['laps']) == n
    three = [lap(0, 1000, 5000.0), lap(1000, 1000, 5000.0), lap(2004, 1000, 5000.0)]
    assert len(json.loads(parser.fit_laps(three, [], {}, start, 2000))['laps']) == 2
    other = [lap(0, 3000.4, 20000.0), lap(3604, 2, 10.0)]
    assert len(json.loads(parser.fit_laps(other, [], {}, start, 3600))['laps']) == 2        # a lap of its own
