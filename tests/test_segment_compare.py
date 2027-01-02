"""One effort on a segment (services/segment_compare): its stops, the gap to another effort along the line, a friend's track with a place kept
private, hairpins and ways back, and its web page and API. Throwaway DB, synthetic tracks."""
import json
import re

import pytest

import database
from services import features
from services import segment_compare as C
from services import segments as S
from services import streams as _streams
from tests.test_ios_api import add as add_activity, phone  # noqa: F401  (phone is a fixture)
from tests.test_segment_laps import POLY, legs
from tests.test_segment_matching_fixes import at, circle
from tests.test_segment_paused import with_stop

STEADY = legs(([(-100, 0), (1100, 0)], 5))


def faster_then_slower():
    """1000 m: the first half at 10 m/s, the second at 4 m/s."""
    return legs(([(-100, 0), (500, 0)], 10), ([(1100, 0)], 4))


def jumped(st, a, b, metres=None):
    """The track without its points a to b, as a friend's Headwind sends one with a privacy zone in it; metres: with the device's distance."""
    st = json.loads(json.dumps(st))
    n = len(st['time']['data'])
    st['distance'] = {'data': [i * 5.0 if metres is None else (i * 5.0 if i < b else i * 5.0 + metres) for i in range(n)]}
    for v in st.values():
        del v['data'][a:b]
    return st


def put(d, aid, streams, rider=1, sport='Ride', day='2026-10-01'):
    d.execute('UPDATE Activity SET sportType=?, riderId=?, startDateLocal=? WHERE id=?', [sport, rider, day + 'T08:00:00', aid])
    _streams.save(d, aid, json.dumps(streams))


@pytest.fixture
def web(phone):
    """A 1 km segment with Alex's two efforts, 200 s with a stop on top and 187 s, and Sam's, a friend's."""
    for aid, day, rider in (('steady', '2026-10-01', 1), ('stop', '2026-10-05', 1), ('uneven', '2026-10-03', 1), ('sams', '2026-10-04', 2)):
        add_activity(phone, aid, 'Ride', day, dist=20000, rider=rider)
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        d.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport) "
                  "VALUES (1, 'The <Hill>', ?, ?, ?, ?, 1000, 0, ?, 'ride')", [*at(0, 0), *at(1000, 0), json.dumps(POLY)])
        put(d, 'steady', {**STEADY, 'heartrate': {'data': [150] * len(STEADY['time']['data'])}}, day='2026-10-01')
        put(d, 'stop', with_stop(), day='2026-10-05')
        put(d, 'uneven', faster_then_slower(), day='2026-10-03')
        put(d, 'sams', jumped(STEADY, 100, 160), rider=2, day='2026-10-04')
        S.scan_all_activities(d)
        d.commit()
        phone.ids = {r[0]: r[1] for r in d.execute('SELECT activityId, id FROM SegmentEffort')}
    assert set(phone.ids) == {'steady', 'stop', 'uneven', 'sams'}
    return phone


def get(web, a, b=None, code=200):
    r = web.get(f"/api/v1/segments/1/efforts/{web.ids.get(a, a)}" + (f'?with={web.ids.get(b, b)}' if b is not None else ''), headers=web.H)
    assert r.status_code == code, r.get_json()
    return r.get_json()


def test_the_stops_of_an_effort_and_its_time_without_them(web):
    p = get(web, 'stop', 'steady')
    a, b = p['efforts']
    [stop] = a['stops']
    assert stop['secs'] == 90 and stop['at_m'] == pytest.approx(500, abs=5) and stop['from_s'] == pytest.approx(100, abs=2)
    assert stop['point'] == pytest.approx(at(500, 0), abs=1e-4)
    assert a['stopped_s'] == 90 and a['without_stops_s'] == a['elapsed_s'] - 90 and b['stops'] == [] and b['stopped_s'] == 0


def test_the_gap_opens_where_the_athlete_stopped(web):
    p = get(web, 'stop', 'steady')
    at_m = dict(zip(p['grid_m'], p['ahead_s']))
    assert len(p['grid_m']) == len(p['line']) == 101 and p['grid_m'][-1] == 1000
    assert at_m[0] == 0 and at_m[490] == pytest.approx(0, abs=1) and at_m[520] == pytest.approx(-90, abs=1)
    a, b = p['efforts']
    assert at_m[1000] == b['elapsed_s'] - a['elapsed_s']                                # at the finish it is the difference of the two times
    assert p['gained'] is None and p['lost']['secs'] == 90 and p['lost']['text'] == '1:30' and p['lost']['from_m'] <= 500 <= p['lost']['to_m']
    assert p['summary'] == 'You finished 1:30 behind your effort of 1 Oct 2026.'


def test_ahead_in_the_first_half_and_behind_in_the_second(web):
    p = get(web, 'uneven', 'steady')
    at_m = dict(zip(p['grid_m'], p['ahead_s']))
    assert at_m[500] == pytest.approx(50, abs=2) and at_m[1000] == pytest.approx(25, abs=2)
    assert p['gained']['secs'] == pytest.approx(10, abs=1) and p['gained']['to_m'] <= 510
    assert p['gained']['text'] == f"{p['gained']['secs']} s"                          # as the summary says it, and not 0:10
    assert p['lost']['secs'] == pytest.approx(5, abs=1) and p['lost']['from_m'] >= 490
    speed = dict(zip(p['grid_m'], p['efforts'][0]['speed']))
    assert speed[250] == pytest.approx(10, abs=0.3) and speed[750] == pytest.approx(4, abs=0.2)
    assert p['efforts'][0]['hr'] is None and p['efforts'][1]['hr'][50] == 150 and p['efforts'][1]['avg_hr'] == 150


def test_nothing_shows_where_a_friend_keeps_a_place_private(web):
    p = get(web, 'steady', 'sams')
    sam = p['efforts'][1]
    at_m = dict(zip(p['grid_m'], zip(sam['secs'], sam['speed'], p['ahead_s'])))
    assert at_m[500] == (None, None, None) and at_m[200][0] == pytest.approx(40, abs=1) and at_m[900][0] == pytest.approx(180, abs=1)
    assert sam['stops'] == [] and any('keeps a place private' in n for n in p['notes'])
    assert all(None not in row for row in p['line'])                                    # the line is the segment's, never the friend's track


def test_in_and_out_of_a_private_place_at_the_same_spot_is_not_a_stop():
    st = legs(([(-100, 0), (1100, 0)], 5))
    for v in st.values():
        v['data'] = v['data'][:]
    st['time']['data'] = [t + (600 if i >= 100 else 0) for i, t in enumerate(st['time']['data'])]
    dist = [i * 5.0 + (900 if i >= 100 else 0) for i in range(len(st['time']['data']))]
    jumps = C._jumps(st['latlng']['data'], st['time']['data'], dist, 20, 220)
    assert list(jumps) == [99] and S.stops(st['latlng']['data'], st['time']['data'], 20, 220, skip=jumps) == []
    assert C._jumps(st['latlng']['data'], st['time']['data'], None, 20, 220) == {}      # no distance: nothing says it isn't a stop


def _followed(way, speed=5):
    """(metres along, true metres) of a track on its own line."""
    st = legs((way, speed))
    pts = st['latlng']['data']
    shape = [at(*p) for p in way]
    cum = [0.0]
    for a, b in zip(shape, shape[1:]):
        cum.append(cum[-1] + S._fast_m(*a, *b))
    got = C._along(pts, 0, len(pts) - 1, shape, cum, {}, True)
    return got, [cum[-1] * i / (len(pts) - 1) for i in range(len(pts))]


@pytest.mark.parametrize('way', [
    [(0, 0), (500, 0), (0, 3)],                                          # out and back on the same road
    [(0, 0), (300, 0), (300, 12), (0, 12), (0, 24), (300, 24)],          # hairpins 12 m apart
    circle(150),                                                         # a loop: the start is also the finish
    circle(60, turns=3),                                                 # three times round the same track
], ids=['out and back', 'hairpins', 'loop', 'laps in one segment'])
def test_a_track_is_followed_along_a_line_that_comes_near_itself(way):
    got, want = _followed(way)
    assert got == sorted(got)
    assert max(abs(a - b) for a, b in zip(got, want)) < 30


def test_a_detour_keeps_its_time_and_comes_back_to_the_line():
    way = [(-100, 0), (400, 0), (400, 300), (420, 300), (420, 0), (1100, 0)]
    pts = legs((way, 5))['latlng']['data']
    cum = [0.0]
    for a, b in zip(POLY, POLY[1:]):
        cum.append(cum[-1] + S._fast_m(*a, *b))
    got = C._along(pts, 20, 20 + 325, POLY, cum, {}, True)
    assert got[100] == pytest.approx(400, abs=30) and got[80 + 60 + 4 + 60 + 40] == pytest.approx(620, abs=30)


def test_which_effort_it_is_compared_with(web):
    assert get(web, 'stop')['efforts'][1]['activity_id'] == 'uneven'                    # the athlete's PR
    assert get(web, 'uneven')['efforts'][1]['activity_id'] == 'steady'                  # this is the PR: the next fastest
    p = get(web, 'stop')
    assert [(c['group'], re.sub(r'\d+:\d\d', 'T', c['label'])) for c in p['choices']] == [
        ('PRs', 'Your PR · T · 3 Oct 2026'), ('Your other efforts', 'T · 1 Oct 2026'), ('Other athletes', 'Sam · ≈ T · 4 Oct 2026')]
    assert [e['label'] for e in p['efforts']] == ['5 Oct 2026', '3 Oct 2026']           # one athlete: the dates tell them apart
    assert [e['label'] for e in get(web, 'sams', 'stop')['efforts']] == ['Sam', 'You']
    assert get(web, 'sams', 'stop')['summary'].startswith('Sam finished 1:3')


def test_only_an_effort_on_this_segment_of_an_athlete_who_is_shown(web):
    for bad in ('99999', '-1', 'x', '1e3', '²', '9' * 30, web.ids['stop']):
        get(web, 'stop', bad, code=404)
    get(web, 99999, code=404)
    with web.app_.app_context():
        d = database.get_db()
        d.execute('DELETE FROM Friend')                                                 # no longer a friend: a leftover athlete is shown nowhere
        d.commit()
    get(web, 'sams', code=404)
    get(web, 'steady', 'sams', code=404)
    assert web.get(f"/api/v1/segments/1/efforts/{web.ids['stop']}").status_code == 401


def test_an_effort_without_its_track_or_a_segment_without_its_line(web):
    with web.app_.app_context():
        d = database.get_db()
        d.execute("DELETE FROM ActivityStream WHERE activityId='steady'")
        d.commit()
    p = get(web, 'stop', 'steady')
    assert p['ahead_s'] is None and p['efforts'][1]['stopped_s'] is None and p['efforts'][0]['stopped_s'] == 90
    assert p['notes'] == ['Headwind could not find the track of the other effort in its activity.']
    web.get(f"/segments/1/efforts/{web.ids['stop']}?with={web.ids['steady']}")
    with web.app_.app_context():
        d = database.get_db()
        efforts = [dict(r, rider_id=1, rider_name='Alex', cls='bike', ride_name='x', sportType='Ride')
                   for r in d.execute("SELECT * FROM SegmentEffort WHERE activityId IN ('stop', 'uneven')")]
        p = C.compare(d, d.execute('SELECT * FROM Segment').fetchone(), None, efforts, web.ids['stop'], None, 1)
    assert p['line'] is None and p['ahead_s'] is None and p['efforts'][0]['stops'][0]['at_m'] is None and 'is not known' in p['notes'][0]


def test_the_only_effort_has_nothing_to_compare_with(web):
    with web.app_.app_context():
        d = database.get_db()
        d.execute("DELETE FROM SegmentEffort WHERE activityId != 'stop'")
        d.commit()
    p = get(web, 'stop')
    assert len(p['efforts']) == 1 and p['summary'] is None and p['choices'] == [] and p['efforts'][0]['stops'][0]['secs'] == 90


def test_an_approximate_effort_is_compared_over_the_part_it_has(web):
    add_activity(web, 'short', 'Ride', '2026-10-06', dist=20000)
    with web.app_.app_context():
        d = database.get_db()
        put(d, 'short', legs(([(-100, 0), (930, 0), (930, 300)], 5)), day='2026-10-06')
        S.scan_all_activities(d)
        d.commit()
        ids = {r[0]: r[1] for r in d.execute('SELECT activityId, id FROM SegmentEffort')}
    p = web.get(f"/api/v1/segments/1/efforts/{ids['short']}?with={ids['steady']}", headers=web.H).get_json()
    known = [g for g, a in zip(p['grid_m'], p['ahead_s']) if a is not None]
    assert p['efforts'][0]['approx'] and max(known) < 1000 and all(abs(a) <= 2 for a in p['ahead_s'] if a is not None)
    assert any('≈' in n for n in p['notes'])


def test_the_web_page_and_the_ways_to_it(web):
    with web.session_transaction() as s:
        from services import credentials
        with web.app_.app_context():
            s['logged_in'], s['av'] = True, credentials.auth_version()
    html = web.get(f"/segments/1/efforts/{web.ids['stop']}").get_data(as_text=True)
    assert 'The &lt;Hill&gt;' in html and 'The <Hill>' not in html
    assert 'You finished' in html and 'id="effortGap"' in html and '1:30' in html
    assert f'<option value="{web.ids["uneven"]}" selected>' in html
    link = f"/segments/1/efforts/{web.ids['stop']}"
    assert f'href="{link}"' in web.get('/segments/1').get_data(as_text=True)
    assert f'href="{link}"' in web.get('/activities/stop').get_data(as_text=True)
    assert web.get('/segments/1/efforts/99999').status_code == 404


def test_segments_switched_off(web):
    with web.app_.app_context():
        d = database.get_db()
        features.save(d, 1, ['segments'])
        d.commit()
    assert web.get(f"/api/v1/segments/1/efforts/{web.ids['stop']}", headers=web.H).status_code == 403
