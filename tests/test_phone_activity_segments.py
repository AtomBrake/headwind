"""GET /api/v1/activities/<id>'s segments: the activity page's segment table (routes/activities.segment_table) for the phone app, with its laps,
trends and the other riders' times that day; null where the web shows no table."""
import re

import database
from services import features
from tests.test_ios_api import add, phone  # noqa: F401  (phone is a fixture)

DAY, BEFORE = '2026-10-02', '2026-10-01'


def setup(phone):
    add(phone, 'r0', 'Ride', BEFORE, dist=20000)
    add(phone, 'r1', 'Ride', DAY, dist=20000)
    add(phone, 's1', 'Ride', DAY, dist=20000, rider=2)                       # Sam's, the same day
    add(phone, 'p1', 'Swim', DAY, dist=1500)
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("UPDATE Activity SET summaryPolyline='_p~iF~ps|U_ulLnnqC_mqNvxq`@'")
        d.execute("UPDATE Activity SET sportType='PoolSwim', type='PoolSwim' WHERE id='p1'")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM) VALUES (1, 'The Hill', 1, 1, 2, 2, 1200.4)")
        for aid, day, secs, start, pr in (('r0', BEFORE, 140, None, 0), ('r1', DAY, 150, 900, 0), ('r1', DAY, 130, 100, 1), ('s1', DAY, 125, None, 1)):
            d.execute('INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, isPR, startSecs) VALUES (1,?,?,?,?,?,?)',
                      [aid, day, secs, 1200 / secs, pr, start])
        d.commit()


def test_the_efforts_come_with_laps_trends_and_the_others_that_day(phone):
    setup(phone)
    a = phone.get('/api/v1/activities/r1', headers=phone.H).get_json()
    assert a['segment_rate'] == 'speed'
    fast, slow = a['segments']
    assert fast['name'] == 'The Hill' and fast['segment_id'] == 1 and fast['distance_m'] == 1200
    assert (fast['elapsed_s'], fast['lap'], fast['pr'], fast['approx']) == (130, 1, True, False)
    assert fast['avg_speed_mps'] == round(1200 / 130, 2)
    assert fast['trend'] == {'dir': 'up', 'delta_s': 10}                     # 10 s faster than the day before
    assert (slow['elapsed_s'], slow['lap'], slow['pr']) == (150, 2, False)
    assert slow['trend'] == {'dir': 'down', 'delta_s': 20}                   # the second lap against the first
    assert fast['rivals'] == [{'name': 'Sam', 'elapsed_s': 125, 'pr': True, 'trend': None}]


def test_the_efforts_come_in_the_order_done_not_fastest_first(phone):
    # a slow climb at 300 s, then a quick sprint at 2000 s, then one with no start (matched before startSecs was kept): that order, on the
    # page and in the app
    add(phone, 'r2', 'Ride', DAY, dist=20000)
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("UPDATE Activity SET summaryPolyline='_p~iF~ps|U_ulLnnqC_mqNvxq`@'")
        for sid, name in ((1, 'The Climb'), (2, 'The Sprint'), (3, 'The Old One')):
            d.execute('INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM) VALUES (?, ?, 1, 1, 2, 2, 500)', [sid, name])
        for sid, secs, start in ((3, 10, None), (2, 40, 2000), (1, 600, 300)):
            d.execute("INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, startSecs) VALUES (?, 'r2', ?, ?, 1, ?)",
                      [sid, DAY, secs, start])
        d.commit()
    order = ['The Climb', 'The Sprint', 'The Old One']
    assert [e['name'] for e in phone.get('/api/v1/activities/r2', headers=phone.H).get_json()['segments']] == order
    page = phone.web.get('/activities/r2').get_data(as_text=True)
    assert [page.index(f'>{n}</a>') for n in order] == sorted(page.index(f'>{n}</a>') for n in order)
    # its Started column, the time into the activity, sorts the table back into that order after another column's; no start sorts last
    assert '<th class="num wide-only" aria-sort="ascending" title="The time in the activity when it started">Started</th>' in page
    assert re.search(r'data-sort="300"[^>]*>\+5:00</td>.*data-sort="2000"[^>]*>\+33:20</td>.*data-sort=""[^>]*>—</td>', page, re.S)


def test_a_friends_activity_has_its_efforts_with_the_owners_that_day(phone):
    setup(phone)
    a = phone.get('/api/v1/activities/s1', headers=phone.H).get_json()
    assert a['own'] is False and a['segment_rate'] == 'speed'
    [effort] = a['segments']
    assert (effort['name'], effort['elapsed_s'], effort['pr'], effort['lap'], effort['trend']) == ('The Hill', 125, True, None, None)
    # the owner's fastest lap that day is the rival here, with its change since the day before
    assert effort['rivals'] == [{'name': 'Tom', 'elapsed_s': 130, 'pr': True, 'trend': {'dir': 'up', 'delta_s': 10}}]


def test_null_where_the_web_shows_no_table(phone):
    setup(phone)
    assert phone.get('/api/v1/activities/r0', headers=phone.H).get_json()['segments'][0]['lap'] is None    # one effort: no lap
    assert phone.get('/api/v1/activities/p1', headers=phone.H).get_json()['segments'] is None              # a pool swim has none
    with phone.app_.app_context():
        d = database.get_db()
        features.save(d, 1, ['segments'])
        d.commit()
    a = phone.get('/api/v1/activities/r1', headers=phone.H).get_json()
    assert a['segments'] is None and a['segment_rate'] is None
