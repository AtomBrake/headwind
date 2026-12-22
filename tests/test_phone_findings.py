"""The phone API's findings (api 9): the climb checked against the map in GET /api/v1/activities/<id>, for the athlete's own activities only,
and its answers at POST /api/v1/activities/<id>/findings/climb/<answer>, with the web page's 409s."""
import pytest

import database
from services import elevation
from services import streams as _streams
from tests.test_elevation import _ground_along, _spiky_streams
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)


@pytest.fixture
def flagged(phone, monkeypatch):
    """The phone's rider's ride 's' and their friend Sam's 'sam', each with a 300 m spike the check flagged."""
    streams, coords = _spiky_streams()
    _ground_along(monkeypatch, coords)
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        for aid, rider in (('s', 1), ('sam', 2)):
            d.execute('''INSERT INTO Activity (id, name, sportType, startDateLocal, totalElevationGain, riderId, distance, movingTime, elapsedTime)
                         VALUES (?, 'Spiky ride', 'Ride', '2021-04-18T12:00:00', 900, ?, 30000, 5400, 6000)''', [aid, rider])
            _streams.save(d, aid, streams)
        d.commit()
        checks = {aid: elevation.inspect(d, aid, rider) for aid, rider in (('s', 1), ('sam', 2))}
    assert checks['s']['status'] == checks['sam']['status'] == 'open'
    return checks['s']


def _detail(phone, rid):
    return phone.get(f'/api/v1/activities/{rid}', headers=phone.H).get_json()


def _answer(phone, rid, answer, kind='climb'):
    return phone.post(f'/api/v1/activities/{rid}/findings/{kind}/{answer}', headers=phone.H)


def test_the_ping_says_api_9(phone):
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 9


def test_a_flagged_climb_is_a_finding_on_your_own_activity(phone, flagged):
    got = _detail(phone, 's')['findings']
    assert len(got) == 1
    f = got[0]
    assert (f['kind'], f['waiting'], f['can_revert'], f['title']) == ('climb', True, False, 'This climb looks wrong')
    assert 'the recording leaves the ground' in f['text']
    assert [a['id'] for a in f['answers']] == ['stretches', 'ground', 'keep']
    assert f['answers'][0]['label'] == 'Fix that stretch' and f['answers'][0]['confirm'] and f['answers'][2]['confirm'] is None
    climb = f['climb']
    assert (climb['recorded_m'], climb['map_m'], climb['patched_m'], climb['source']) == \
        (flagged['recorded_gain_m'], flagged['ground_gain_m'], flagged['patched_gain_m'], 'recorded')
    assert len(climb['stretches']) == 1 and 7800 < climb['stretches'][0]['start_m'] < 8000 and climb['stretches'][0]['peak_m'] > 250


def test_a_friends_activity_has_none_and_cant_be_answered(phone, flagged):
    d = _detail(phone, 'sam')
    assert d['own'] is False and d['findings'] == []
    for answer in ('stretches', 'ground', 'keep', 'revert'):
        assert _answer(phone, 'sam', answer).status_code == 404
    with phone.app_.app_context():
        assert database.get_db().execute("SELECT status FROM ActivityCheck WHERE activityId='sam' AND kind='climb'").fetchone()[0] == 'open'


def test_an_activity_with_nothing_checked_has_an_empty_list(phone, flagged):
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("DELETE FROM ActivityCheck WHERE activityId='s' AND kind='climb'")
        d.commit()
    assert _detail(phone, 's')['findings'] == []


def test_fix_the_stretches_then_revert(phone, flagged):
    r = _answer(phone, 's', 'stretches')
    assert r.status_code == 200
    body = r.get_json()
    assert body['id'] == 's' and body['elev_m'] == round(flagged['patched_gain_m'])
    f = body['findings'][0]
    assert (f['waiting'], f['can_revert'], f['title'], f['climb']['source']) == (False, True, 'Heights partly from the map', 'patched')
    assert [a['id'] for a in f['answers']] == ['revert'] and f['climb']['recorded_m'] == 900
    assert _detail(phone, 's')['elev_m'] == round(flagged['patched_gain_m'])          # the stats follow

    assert _answer(phone, 's', 'stretches').status_code == 409                       # answered already
    r = _answer(phone, 's', 'revert')
    assert r.status_code == 200 and r.get_json()['elev_m'] == 900
    assert r.get_json()['findings'][0]['waiting'] is True                            # the question stands again
    again = _answer(phone, 's', 'revert')
    assert again.status_code == 409 and again.get_json()['error'] == 'This activity already has its recorded heights'


def test_use_the_grounds_heights(phone, flagged):
    r = _answer(phone, 's', 'ground')
    assert r.status_code == 200 and r.get_json()['elev_m'] == round(flagged['ground_gain_m'])
    f = r.get_json()['findings'][0]
    assert (f['title'], f['climb']['source'], f['can_revert']) == ('Heights from the map', 'ground', True)


def test_keep_what_was_recorded(phone, flagged):
    r = _answer(phone, 's', 'keep')
    assert r.status_code == 200 and r.get_json() == {'id': 's', 'elev_m': 900, 'findings': []}
    nothing = _answer(phone, 's', 'keep')
    assert nothing.status_code == 409 and nothing.get_json()['error'] == 'There is no map climb waiting for an answer'
    assert _answer(phone, 's', 'ground').status_code == 409
    assert _answer(phone, 's', 'revert').status_code == 409


def test_no_stretches_to_fix_is_a_409(phone, flagged):
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("""UPDATE ActivityCheck SET detail=json_set(detail, '$.stretches', json('[]')) WHERE activityId='s' AND kind='climb'""")
        d.commit()
    assert [a['id'] for a in _detail(phone, 's')['findings'][0]['answers']] == ['ground', 'keep']
    r = _answer(phone, 's', 'stretches')
    assert r.status_code == 409 and 'no stretches' in r.get_json()['error']


def test_unknown_kinds_answers_and_activities_are_404(phone, flagged):
    assert _answer(phone, 's', 'ground', kind='sport').status_code == 404
    assert _answer(phone, 's', 'delete').status_code == 404
    assert _answer(phone, 'nope', 'keep').status_code == 404
    assert phone.post('/api/v1/activities/s/findings/climb/keep').status_code == 401                   # the device token is needed


def _page(phone, rid):
    """The activity page's HTML and its page data, as its owner sees it."""
    import json
    import re

    from services import credentials
    web = phone.app_.test_client()
    with phone.app_.app_context():
        av = credentials.auth_version()
    with web.session_transaction() as sess:
        sess['logged_in'], sess['av'] = True, av
    html = web.get(f'/activities/{rid}').get_data(as_text=True)
    return html, json.loads(re.search(r'id="rideData">(.*?)</script>', html, re.S).group(1))


def test_the_page_shows_each_stretch_on_the_map_and_the_ground_on_the_chart_while_it_waits(phone, flagged):
    html, data = _page(phone, 's')
    st = flagged['stretches'][0]
    assert f'showStretch({st["start_m"]}, {st["end_m"]}, this)' in html
    ground, elevation_ = data['charts']['ground'], data['charts']['elevation']
    assert ground['idx'] == elevation_['idx'] and max(elevation_['values']) > max(ground['values'])
    assert 'key-ground' in html
    _answer(phone, 's', 'stretches')
    html, data = _page(phone, 's')
    assert not data['charts'].get('ground') and 'showStretch(' not in html and 'key-ground' not in html


@pytest.mark.parametrize('figures, first', [
    ({}, 'stretches'),
    ({'patched_gain_m': 278.0, 'ground_gain_m': 33.0}, 'ground'),
    ({'patched_loss_m': 278.0, 'ground_loss_m': 33.0}, 'ground'),
    ({'patched_gain_m': 278.0, 'ground_gain_m': 250.0}, 'stretches'),
])
def test_the_grounds_heights_are_suggested_first_when_fixing_the_stretches_leaves_the_climb_far_out(phone, flagged, figures, first):
    from services import checks
    with phone.app_.app_context():
        d = database.get_db()
        checks.save_detail(d, 's', 'climb', {**{k: v for k, v in flagged.items() if k != 'status'}, **figures})
        d.commit()
    answers = [a['id'] for a in _detail(phone, 's')['findings'][0]['answers']]
    assert answers[0] == first and sorted(answers) == ['ground', 'keep', 'stretches'] and answers[-1] == 'keep'
