"""The phone API's checks beyond a finding's own words (api 17, services/phone_checks): a finding's show, the activity's changes and their undo,
and the To check list."""
import json

import pytest

import database
from services import checks
from services import streams as _streams
from tests.test_phone_findings import _answer, _detail, _page, flagged  # noqa: F401  (flagged is a fixture)
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)


def _get(phone, path):
    return phone.get('/api/v1/' + path, headers=phone.H)


def _undo(phone, rid, change):
    return phone.post(f'/api/v1/activities/{rid}/changes/{change}/undo', headers=phone.H)


@pytest.fixture
def spiked(phone):
    """The phone's rider's walk 'w' of 600 readings, one of them 40 m/s at 0:03, which its distance never counted."""
    n = 600
    v = [1.4] * n
    v[3] = 40.0
    streams = {'time': {'data': list(range(n))}, 'distance': {'data': [round(i * 1.4, 1) for i in range(n)]}, 'velocity_smooth': {'data': v},
               'latlng': {'data': [[51.5 + i * 1.25e-5, -0.1] for i in range(n)]}}
    with phone.app_.app_context():
        d = database.get_db()
        d.execute('''INSERT INTO Activity (id, name, sportType, startDateLocal, startDate, riderId, distance, movingTime, elapsedTime, maxSpeed, averageSpeed)
                     VALUES ('w', 'Walk', 'Walk', '2022-04-18T12:00:00', '2022-04-18T11:00:00', 1, 840, 600, 600, 40.0, 1.4)''')
        _streams.save(d, 'w', streams)
        checks.kind('looks_wrong').note(d, 'w')
        d.commit()


def test_the_ping_says_api_16(phone):
    assert _get(phone, 'ping').get_json()['api'] >= 17


def test_a_climbs_stretches_have_their_place_on_the_map_and_charts(phone, flagged):
    d = _detail(phone, 's')
    st, (place,) = flagged['stretches'][0], d['findings'][0]['show']
    assert abs(place['from_d'] - st['start_m']) < 101 and abs(place['to_d'] - st['end_m']) < 101
    assert 2 <= len(place['line']) <= 201 and 'to' in place['label']
    assert place['from_d'] <= max(p['d'] for p in d['series']['elevation'])
    _answer(phone, 's', 'stretches')
    assert _detail(phone, 's')['findings'][0]['show'] == []                     # answered: nothing to look at


def test_a_spike_is_shown_and_stays_in_the_thinned_chart(phone, spiked):
    d = _detail(phone, 'w')
    f = d['findings'][0]
    assert f['kind'] == 'looks_wrong' and len(f['show']) == 1
    place = f['show'][0]
    assert place['from_d'] == 4 and place['line'][0][0] == pytest.approx(51.5 + 3 * 1.25e-5, abs=1e-6)
    speeds = d['series']['speed']
    assert {'d': 4, 'v': 40.0, 'i': 3} in speeds and len(speeds) < 200                 # every 4th reading, which leaves out the 4th
    assert [p['d'] for p in speeds] == sorted(p['d'] for p in speeds)


def test_an_activity_with_no_streams_has_nothing_to_show(phone, spiked):
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("DELETE FROM ActivityStream WHERE activityId='w'")
        d.commit()
    assert _detail(phone, 'w')['findings'][0]['show'] == []


def test_the_changes_are_the_web_cards_and_can_be_undone(phone, flagged):
    assert _detail(phone, 's')['changes'] == []
    _answer(phone, 's', 'stretches')
    (c,) = _detail(phone, 's')['changes']
    assert (c['kind'], c['by_athlete'], c['undone'], c['can_undo'], c['blocked_by']) == ('climb', True, False, True, None)
    assert c['what'] == 'Heights from the map where the recording left the ground' and c['note'].startswith('You chose this, ')
    (fig,) = c['figures']
    assert fig['label'] == 'Climb' and fig['before'] == '2,953 ft' and fig['after'].endswith(' ft')          # words, in the athlete's units
    html, _ = _page(phone, 's')
    assert f"{c['what']}: {fig['label']} {fig['before']} → {fig['after']}" in html and c['note'] in html      # the same on the page

    r = _undo(phone, 's', c['id'])
    assert r.status_code == 200 and r.get_json()['elev_m'] == 900 and r.get_json()['findings'][0]['waiting']
    (c,) = _detail(phone, 's')['changes']
    assert c['undone'] and not c['can_undo'] and ' · undone ' in c['note']
    again = _undo(phone, 's', c['id'])
    assert again.status_code == 409 and 'already undone' in again.get_json()['error']


def test_a_friends_changes_are_not_shown_or_undone(phone, flagged):
    with phone.app_.app_context():
        d = database.get_db()
        cid = checks.record(d, 'sam', 'climb', 'x', 'ground', before={'totalElevationGain': 1}, after={'totalElevationGain': 2})
        d.commit()
    assert _detail(phone, 'sam')['changes'] == []
    assert _undo(phone, 'sam', cid).status_code == 404
    assert _undo(phone, 's', cid).status_code == 409                             # another activity's change
    assert phone.post(f'/api/v1/activities/s/changes/{cid}/undo').status_code == 401


def test_the_to_check_list(phone, flagged, spiked):
    got = _get(phone, 'findings').get_json()
    assert got['total'] == 2 and [i['id'] for i in got['items']] == ['w', 's']                 # newest first, never the friend's
    assert {c['kind']: c['n'] for c in got['counts']} == {'looks_wrong': 1, 'climb': 1} and all(c['text'] for c in got['counts'])
    (f,) = got['items'][1]['findings']
    assert f['title'] == 'This climb looks wrong' and 'by the map' in f['says']
    assert got['items'][0]['findings'][0]['says']

    only = _get(phone, 'findings?kind=climb').get_json()
    assert only['total'] == 1 and only['items'][0]['id'] == 's' and len(only['counts']) == 2
    page = _get(phone, 'findings?limit=1&offset=1').get_json()
    assert page['total'] == 2 and [i['id'] for i in page['items']] == ['s']
    none = _get(phone, 'findings?limit=0').get_json()
    assert none['total'] == 2 and none['items'] == []

    _answer(phone, 's', 'keep')
    assert _get(phone, 'findings').get_json()['total'] == 1
    kept = _get(phone, 'findings?status=kept').get_json()
    assert [i['id'] for i in kept['items']] == ['s'] and kept['items'][0]['findings'] == []


def test_the_list_refuses_what_it_doesnt_know(phone):
    for bad in ('status=fine', 'kind=nope', 'kind=top_speed', 'limit=x'):         # top_speed is never asked
        assert _get(phone, 'findings?' + bad).status_code == 400, bad
    assert _get(phone, 'findings?status=auto&kind=top_speed').status_code == 200
    assert phone.get('/api/v1/findings').status_code == 401


def test_an_uplift_days_climbs_are_shown_in_order(phone):
    from services import phone_checks
    from routes.api_v1 import _downsample
    streams = {'time': {'data': [0, 10, 20, 30, 40]}, 'distance': {'data': [0, 50, 100, 150, 200]},
               'latlng': {'data': [[51 + i / 100, 0] for i in range(5)]}}
    f = {'kind': 'uplift', 'waiting': True, 'uplift': {'climbs': [{'t0': 0, 't1': 10}, {'t0': 20, 't1': 3700}]}}
    (got,) = phone_checks.add_places([f], streams, _downsample)
    assert [(s['label'], s['from_d'], s['to_d'], len(s['line'])) for s in got['show']] == [('+0:00', 0, 50, 2), ('+0:20', 100, 200, 3)]
    assert json.dumps(got)
