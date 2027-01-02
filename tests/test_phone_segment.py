"""GET /api/v1/segments/<id>: one segment's page (routes/segments.detail) for the phone app's segment screen, with every shown athlete's
efforts, a friend's segment shown as theirs, ?only= on a ride segment, and the Segments switch."""
import json

import database
from services import features
from tests.test_ios_api import add, phone  # noqa: F401  (phone is a fixture)

DAY, BEFORE = '2026-10-02', '2026-10-01'
LINE = [[51.5, -0.1], [51.505, -0.1], [51.51, -0.1]]


def setup(phone):
    add(phone, 'r0', 'Ride', BEFORE, dist=20000)
    add(phone, 'r1', 'Ride', DAY, dist=20000)
    add(phone, 'e1', 'EBikeRide', DAY, dist=20000)
    add(phone, 's1', 'Ride', DAY, dist=20000, rider=2)                       # Sam's, the same day
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline) "
                  "VALUES (1, 'The Hill', 51.5, -0.1, 51.51, -0.1, 1200.4, 60, ?)", [json.dumps(LINE)])
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, friendId) "
                  "VALUES (2, 'Sam''s Sprint', 51.6, -0.2, 51.61, -0.2, 800, 1)")
        for aid, day, secs, start, pr in (('r0', BEFORE, 140, None, 0), ('r1', DAY, 150, 900, 0), ('r1', DAY, 130, 100, 1),
                                          ('e1', DAY, 90, None, 1), ('s1', DAY, 125, None, 1)):
            d.execute('INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, isPR, startSecs) VALUES (1,?,?,?,?,?,?)',
                      [aid, day, secs, 1200 / secs, pr, start])
        d.execute("INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, isPR) VALUES (2, 's1', ?, 60, 13.3, 1)", [DAY])
        d.commit()


def test_the_segment_with_its_line_numbers_and_everyones_efforts(phone):
    setup(phone)
    s = phone.get('/api/v1/segments/1', headers=phone.H).get_json()
    assert (s['name'], s['sport'], s['sport_label'], s['rate']) == ('The Hill', 'ride', 'Ride', 'speed')
    assert (s['distance_m'], s['elev_gain_m'], s['gradient_pct']) == (1200, 60, 5.0)
    assert s['difficulty'] == 'Hard'                                         # as the web page rates it (routes/segments._base_tier)
    assert s['mine'] is True and s['held_label'] is None and s['friends'] == [] and s['private'] is False and s['matching'] is False
    assert s['line'] == LINE and s['start'] == [51.5, -0.1] and s['end'] == [51.51, -0.1]
    assert s['only'] is None and s['classes'] == {'bike': 4, 'ebike': 1}
    assert s['stats'] == {'total': 5, 'avg_s': round((140 + 150 + 130 + 90 + 125) / 5), 'avg_speed_mps': s['stats']['avg_speed_mps']}
    times = [(e['activity_id'], e['elapsed_s'], e['rider'], e['own'], e['pr'], e['lap'], e['ebike']) for e in s['efforts']]
    assert times == [('e1', 90, 'Tom', True, True, None, True), ('s1', 125, 'Sam', False, True, None, False),
                     ('r1', 130, 'Tom', True, True, 1, False), ('r0', 140, 'Tom', True, False, None, False),
                     ('r1', 150, 'Tom', True, False, 2, False)]
    assert s['efforts'][0]['activity_name'] == 'e1' and s['efforts'][0]['date'] == DAY and s['efforts'][0]['avg_speed_mps'] == round(1200 / 90, 2)


def test_the_paused_time_of_each_effort(phone):
    setup(phone)
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("UPDATE SegmentEffort SET pausedSecs=20 WHERE activityId='s1' AND segmentId=1")
        d.execute("UPDATE SegmentEffort SET pausedSecs=0 WHERE activityId='e1'")
        d.commit()
    got = {e['activity_id']: (e['elapsed_s'], e['paused_s']) for e in phone.get('/api/v1/segments/1', headers=phone.H).get_json()['efforts']}
    assert got['s1'] == (125, 20) and got['e1'] == (90, 0) and got['r0'] == (140, None)      # the time keeps the stop; None: not known
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 26


def test_only_keeps_the_pedal_or_e_bike_efforts(phone):
    setup(phone)
    bike = phone.get('/api/v1/segments/1?only=bike', headers=phone.H).get_json()
    assert bike['only'] == 'bike' and [e['elapsed_s'] for e in bike['efforts']] == [125, 130, 140, 150] and bike['stats']['total'] == 4
    assert bike['classes'] == {'bike': 4, 'ebike': 1}                       # the counts are for the chips, whichever is picked
    ebike = phone.get('/api/v1/segments/1?only=ebike', headers=phone.H).get_json()
    assert [e['activity_id'] for e in ebike['efforts']] == ['e1']
    assert phone.get('/api/v1/segments/1?only=nonsense', headers=phone.H).get_json()['only'] is None


def test_a_friends_segment_is_theirs(phone):
    setup(phone)
    s = phone.get('/api/v1/segments/2', headers=phone.H).get_json()
    assert s['mine'] is False and s['held_label'] == 'From Sam' and s['friends'] == ['Sam']
    assert s['line'] is None and s['classes'] == {'bike': 1}                # no line stored or to be had: the app says so, as the web does
    [e] = s['efforts']
    assert (e['rider'], e['own'], e['activity_id']) == ('Sam', False, 's1')


def test_the_same_as_the_web_page_and_missing_or_switched_off(phone):
    setup(phone)
    page = phone.web.get('/segments/1').get_data(as_text=True)
    assert 'The Hill' in page and page.count('class="effort-rank"') == len(phone.get('/api/v1/segments/1', headers=phone.H).get_json()['efforts'])
    assert phone.get('/api/v1/segments/99', headers=phone.H).status_code == 404
    with phone.app_.app_context():
        d = database.get_db()
        features.save(d, 1, ['segments'])
        d.commit()
    r = phone.get('/api/v1/segments/1', headers=phone.H)
    assert r.status_code == 403 and r.get_json()['feature_off'] == 'segments'


def listed(phone, query=''):
    r = phone.get('/api/v1/segments' + query, headers=phone.H)
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def test_the_list_has_the_segments_of_one_sport_with_your_own_efforts(phone):
    setup(phone)
    page = listed(phone)
    assert page['sport'] == 'ride' and page['only'] is None
    assert [(s['key'], s['label'], s['count']) for s in page['sports']] == [('ride', 'Ride', 2), ('foot', 'On foot', 0)]
    by = {s['name']: s for s in page['segments']}
    hill, sprint = by['The Hill'], by["Sam's Sprint"]
    assert (hill['distance_m'], hill['efforts'], hill['best_s'], hill['pr_date'], hill['held_label']) == (1200, 4, 90, DAY, None)
    assert hill['fastest'] == ['Tom'] and hill['private'] is False
    assert (sprint['efforts'], sprint['best_s'], sprint['fastest'], sprint['held_label']) == (0, None, ['Sam'], 'From Sam')
    bike = {s['name']: s for s in listed(phone, '?only=bike')['segments']}['The Hill']
    assert (bike['efforts'], bike['best_s'], bike['fastest']) == (3, 130, ['Sam'])


def test_the_list_opens_on_a_sport_that_has_segments_and_takes_each_sport(phone):
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, sport) VALUES (3, 'Parkrun', 51.5, -0.1, 51.51, -0.1, 1000, 'foot')")
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, sport, challengeOnly) "
                  "VALUES (4, 'Only in a race', 51.5, -0.1, 51.51, -0.1, 1000, 'swim', 1)")
        d.commit()
    page = listed(phone)
    assert page['sport'] == 'foot' and [s['name'] for s in page['segments']] == ['Parkrun'] and page['segments'][0]['efforts'] == 0
    assert listed(phone, '?sport=run')['sport'] == 'foot' and listed(phone, '?sport=foot&only=bike')['only'] is None
    swim = listed(phone, '?sport=swim')
    assert swim['segments'] == [] and [s['key'] for s in swim['sports']] == ['ride', 'foot', 'swim']
    assert listed(phone, '?sport=nonsense')['sport'] == 'foot'


def test_the_list_needs_the_token_and_the_segments_switch(phone):
    assert phone.get('/api/v1/segments').status_code == 401
    with phone.app_.app_context():
        d = database.get_db()
        features.save(d, 1, ['segments'])
        d.commit()
    r = phone.get('/api/v1/segments', headers=phone.H)
    assert r.status_code == 403 and r.get_json()['feature_off'] == 'segments'
