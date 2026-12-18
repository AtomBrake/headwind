"""The phone API's kit and same route (api 8): the rider's kit in /ping with the sports each item is the default for, a chosen item on
upload, changing an activity's kit, and GET /api/v1/activities/<id>/matched, the web page's Same route card as JSON."""
from datetime import datetime, timezone

import database
from services import kit
from tests.test_matched_routes import COMMUTE, DETOUR, add as add_track
from tests.test_phone_sport_bike import gpx, phone, upload  # noqa: F401  (phone is a fixture)

LATER = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)      # a ride on another day: at the same time as the run it would be the run's duplicate


def _kit(phone):
    with phone.app_.app_context():
        d = database.get_db()
        road = kit.create(d, 1, 'Road shoes', sports_=['Run'])
        trail = kit.create(d, 1, 'Trail shoes', sports_=['TrailRun'])
        boots = kit.create(d, 1, 'Boots', sports_=['Hike', kit.COMMUTE])
        old = kit.create(d, 1, 'Old pair')
        kit.retire(d, old)
        sams = kit.create(d, 2, "Sam's shoes", sports_=['Run'])
        d.commit()
    return road, trail, boots, old, sams


def test_ping_lists_the_kit_with_what_each_is_the_default_for(phone):
    road, trail, boots, old, sams = _kit(phone)
    got = {k['id']: k for k in phone.get('/api/v1/ping', headers=phone.H).get_json()['kit']}
    assert set(got) == {road, trail, boots}                                  # not the retired pair, nor Sam's
    assert {'Run', 'VirtualRun'} <= set(got[road]['default_for'])           # a treadmill run takes the runs' shoes
    assert 'TrailRun' not in got[road]['default_for'] and got[trail]['default_for'] == ['TrailRun']
    assert got[boots]['default_for'][0] == 'Commute' and 'Hike' in got[boots]['default_for']
    assert got[road]['kind'] == 'shoes' and got[road]['name'] == 'Road shoes'


def test_a_chosen_item_goes_on_the_upload_and_anyone_elses_gets_the_default(phone):
    road, trail, boots, old, sams = _kit(phone)
    mine = upload(phone, gpx('running'), sport='Run', client_id='a', kit_id=str(trail)).get_json()['id']
    other = phone.post('/api/v1/activities', headers=phone.H, json={'sport': 'VirtualRun', 'start': '2026-10-20T18:30:00+01:00', 'duration_s': 1800,
                                                                      'distance_m': 5000, 'client_id': 'b', 'kit_id': sams}).get_json()['id']
    ride = upload(phone, gpx('cycling', step=0.0001, start=LATER), sport='Ride', client_id='c', kit_id=str(road)).get_json()['id']
    with phone.app_.app_context():
        got = {r['id']: r['kitId'] for r in database.get_db().execute('SELECT id, kitId FROM Activity')}
    assert got[mine] == trail and got[other] == road and got[ride] is None   # a ride never gets kit


def test_changing_an_activitys_kit(phone):
    road, trail, boots, old, sams = _kit(phone)
    rid = upload(phone, gpx('running'), sport='Run', client_id='a').get_json()['id']
    path = f'/api/v1/activities/{rid}/kit'
    assert phone.post(path, headers=phone.H, json={'kit_id': trail}).get_json() == {'id': str(rid), 'kit_id': trail}
    assert phone.post(path, headers=phone.H, json={'kit_id': sams}).status_code == 400
    assert phone.post(path, headers=phone.H, json={'kit_id': old}).status_code == 400             # retired
    assert phone.post(path, headers=phone.H, json={'kit_id': None}).status_code == 200
    with phone.app_.app_context():
        assert database.get_db().execute('SELECT kitId FROM Activity WHERE id=?', [rid]).fetchone()[0] is None
    ride = upload(phone, gpx('cycling', step=0.0001, start=LATER), sport='Ride', client_id='c').get_json()['id']
    assert phone.post(f'/api/v1/activities/{ride}/kit', headers=phone.H, json={'kit_id': road}).status_code == 400
    assert phone.post('/api/v1/activities/nope/kit', headers=phone.H, json={'kit_id': road}).status_code == 404


def test_same_route_as_the_web_card_has_it(phone):
    with phone.app_.app_context():
        d = database.get_db()
        for i, secs in enumerate([1500, 1400, 1450]):
            add_track(d, f'c{i}', COMMUTE, f'2026-10-0{i + 1}', secs)
        add_track(d, 'today', COMMUTE, '2026-10-10', 1380)
        add_track(d, 'detour', DETOUR, '2026-10-06', 1700)
        add_track(d, 'sam', COMMUTE, '2026-10-09', 1300, rider=2)
        d.commit()
    m = phone.get('/api/v1/activities/today/matched', headers=phone.H).get_json()['matched']
    assert (m['total'], m['rank'], m['first'], m['recent_count'], m['wins']) == (4, 1, '2026-10-01', 3, 3)   # the quickest, beating all three before it
    assert m['median_s'] == 1450 and m['delta_s'] == -70
    assert m['best'] == {'id': 'c1', 'date': '2026-10-02', 'moving_s': 1400}
    assert [p['id'] for p in m['series']] == ['c0', 'c1', 'c2', 'today'] and [p['current'] for p in m['series']] == [False] * 3 + [True]
    assert [r['id'] for r in m['recent']] == ['c2', 'c1', 'c0']
    first = phone.get('/api/v1/activities/c0/matched', headers=phone.H).get_json()['matched']
    assert first['recent_count'] == 0 and [r['id'] for r in first['recent']] == ['today', 'c2', 'c1']    # the first time: the ones since
    assert phone.get('/api/v1/activities/detour/matched', headers=phone.H).get_json() == {'matched': None}
    assert phone.get('/api/v1/activities/sam/matched', headers=phone.H).status_code == 404               # not a friend's
