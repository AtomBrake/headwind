"""The long-term statistics that old goals and challenges leave in Home Assistant (services/ha_statistics.py), against a small Home Assistant
of the tests' own: a websocket server with an entity registry and statistics. Throwaway DBs."""
import json
import threading
from datetime import date, datetime, timedelta, timezone

import pytest

import database
from services import goal_news, ha_statistics
from tests.test_goal_news import _mqtt
from tests.test_goals import client      # noqa: F401  (a fixture)

_Thread = threading.Thread               # before the client fixture swaps it for one that does nothing


class FakeHA:
    """entities: {unique_id: entity id} now in Home Assistant. statistics: the ids it has statistics for."""

    def __init__(self):
        from websockets.sync.server import serve
        self.entities, self.statistics, self.cleared, self.admin, self.asked = {}, set(), [], True, []
        self.server = serve(self.handle, '127.0.0.1', 0)
        self.url = f'http://127.0.0.1:{self.server.socket.getsockname()[1]}'
        self.thread = _Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def handle(self, ws):
        ws.send(json.dumps({'type': 'auth_required'}))
        if json.loads(ws.recv()).get('access_token') != 'good':
            ws.send(json.dumps({'type': 'auth_invalid'}))
            return
        ws.send(json.dumps({'type': 'auth_ok'}))
        for raw in ws:
            m = json.loads(raw)
            self.asked.append(m['type'])
            reply = {'id': m['id'], 'type': 'result', 'success': True, 'result': None}
            if m['type'] == 'config/entity_registry/list':
                reply['result'] = [{'platform': 'mqtt', 'unique_id': u, 'entity_id': e} for u, e in self.entities.items()]
            elif m['type'] == 'recorder/validate_statistics':
                reply['result'] = {s: [{'type': 'no_state', 'data': {'statistic_id': s}}] for s in self.statistics - set(self.entities.values())}
                reply['result']['sensor.other'] = [{'type': 'units_changed', 'data': {}}]
            elif m['type'] == 'recorder/clear_statistics':
                if self.admin:
                    self.cleared += m['statistic_ids']
                    self.statistics -= set(m['statistic_ids'])
                else:
                    reply = {'id': m['id'], 'type': 'result', 'success': False, 'error': {'code': 'unauthorized', 'message': 'Unauthorized'}}
            ws.send(json.dumps(reply))


@pytest.fixture
def ha(client, monkeypatch):        # noqa: F811
    monkeypatch.setattr(threading, 'Thread', _Thread)
    fake = FakeHA()
    _settings(client, haUrl=fake.url, haToken='good')
    yield fake
    fake.server.shutdown()
    fake.thread.join(5)


def _settings(client, **cols):      # noqa: F811
    with client.application.app_context():
        d = database.get_db()
        d.execute(f"UPDATE Settings SET {', '.join(c + '=?' for c in cols)} WHERE id=1", list(cols.values()))
        d.commit()


def _find(client):                  # noqa: F811
    r = client.post('/settings/home-assistant/statistics', json={})
    return r.status_code, r.get_json()


def _goal_published(client, mqtt):  # noqa: F811
    client.post('/goals/add', data={'metric': 'count', 'period': 'week', 'sports': 'group:ride', 'target': '3'})
    with client.application.app_context():
        mqtt.push_update()
        return database.get_db().execute('SELECT id FROM Goal').fetchone()[0]


def _heartbeat(client, minutes=5):  # noqa: F811
    with client.application.app_context():
        return ha_statistics.clear_gone(database.get_db(), now=datetime.now(timezone.utc) + timedelta(minutes=minutes))


def _noted(client):                 # noqa: F811
    with client.application.app_context():
        return goal_news.notes(database.get_db(), 'ha_gone')


def test_finds_and_deletes_only_what_is_picked(client, ha):     # noqa: F811
    ha.statistics = {'sensor.headwind_goal_3_rides_a_week', 'sensor.headwind_goal_50_km_a_week', 'sensor.headwind_club_miles_place',
                     'sensor.headwind_club_miles_total', 'sensor.headwind_recovery_hrv', 'sensor.kitchen_goal_1', 'sensor.headwind_total_rides'}
    ha.entities = {'bike_tracker_goal_9': 'sensor.headwind_goal_50_km_a_week'}                     # still there: not old
    code, d = _find(client)
    assert code == 200 and d['found'] == [{'id': i, 'off': False} for i in (
        'sensor.headwind_club_miles_place', 'sensor.headwind_club_miles_total', 'sensor.headwind_goal_3_rides_a_week')]
    r = client.post('/settings/home-assistant/statistics/delete', json={'ids': [
        'sensor.headwind_club_miles_place', 'sensor.headwind_goal_50_km_a_week', 'sensor.headwind_recovery_hrv', 'sensor.kitchen_goal_1']})
    assert r.get_json()['deleted'] == ['sensor.headwind_club_miles_place'] == ha.cleared          # the rest aren't old goals or challenges


def test_ids_under_a_chosen_prefix_and_not_those_of_another_headwind():
    ours = ha_statistics._ours
    assert ours('sensor.headwind_sam_goal_3', 'headwind_sam', 'headwind_sam') == 'goals'
    assert ours('sensor.headwind_sam_challenge_3_total', 'headwind_sam', 'headwind_sam') == 'challenges'
    for other in ('sensor.headwind_sam_goal_3', 'sensor.headwind_sam_challenge_3_place'):
        assert ours(other, 'headwind_alex', 'headwind_alex') is None
        assert ours(other, 'bike_tracker', 'headwind') is None                                  # the legacy one's device is just "Headwind"
    assert ours('binary_sensor.headwind_goal_3', 'bike_tracker', 'headwind') is None


def test_no_fixed_sensor_looks_like_one_of_a_goal_or_challenge():
    from services import mqtt, mqtt_prefix
    for uid, name, *_ in mqtt.SENSORS + mqtt.GARMIN_SENSORS + mqtt.NUTRITION_SENSORS:
        for entity in (f'sensor.headwind_{mqtt_prefix.slug(name)}', f'sensor.headwind_{uid}'):
            assert ha_statistics._ours(entity, 'headwind', 'headwind') is None, entity


def test_a_feature_that_is_off_is_marked(client, ha):           # noqa: F811
    from tests.test_challenges import _switch
    ha.statistics = {'sensor.headwind_goal_3_rides_a_week', 'sensor.headwind_club_miles_place'}
    _switch(client, 'challenges')
    assert _find(client)[1]['found'] == [{'id': 'sensor.headwind_club_miles_place', 'off': True},
                                         {'id': 'sensor.headwind_goal_3_rides_a_week', 'off': False}]


def test_deleted_by_itself_only_when_switched_on(client, ha, monkeypatch):      # noqa: F811
    mqtt, _ = _mqtt(monkeypatch)
    gid = _goal_published(client, mqtt)
    ha.entities = {f'bike_tracker_goal_{gid}': 'sensor.my_own_name'}                            # renamed in Home Assistant
    ha.statistics = {'sensor.my_own_name', 'sensor.headwind_goal_from_before'}
    client.post(f'/goals/{gid}/delete', data={})
    with client.application.app_context():
        mqtt.push_update()
    ha.entities = {}
    assert _noted(client)['sensor.my_own_name']['uid'] == f'goal_{gid}'
    assert _heartbeat(client) == [] == ha.cleared                                               # off by default
    assert 'sensor.my_own_name' in [f['id'] for f in _find(client)[1]['found']]                 # but the list has it, by its new name
    assert client.post('/settings/home-assistant/statistics/automatic', json={'on': True}).status_code == 200
    assert 'id="haStatsAuto" checked' in client.get('/settings/home-assistant/').get_data(as_text=True)
    assert _heartbeat(client, minutes=0) == []                                                  # too soon after the removal
    assert _heartbeat(client) == ['sensor.my_own_name'] == ha.cleared                           # never one that only looks like ours
    assert _noted(client) == {}


def _challenge(client, ends):       # noqa: F811
    today = date.today()
    client.post('/challenges', data={'metric': 'time', 'sport': 'all', 'name': 'Club miles', 'startDate': (today - timedelta(days=9)).isoformat(),
                                     'endDate': (today + timedelta(days=ends)).isoformat()})
    with client.application.app_context():
        return database.get_db().execute('SELECT id FROM Challenge').fetchone()[0]


def _push(client, mqtt, sent, ends=None, force=False):      # noqa: F811
    """{uid: its discovery config, or None when taken down} of what a push sends, after the challenge's end is moved to `ends` days from now."""
    sent.clear()
    with client.application.app_context():
        d = database.get_db()
        if ends is not None:
            d.execute('UPDATE Challenge SET endDate=?', [(date.today() + timedelta(days=ends)).isoformat()])
            d.commit()
        if force:
            mqtt._last_state.clear()                        # as after a restart
        mqtt.push_update()
    p = 'homeassistant/sensor/bike_tracker_'
    return {m['topic'][len(p):-len('/config')]: json.loads(m['payload'] or 'null') for m in sent
            if m['topic'].startswith(p + 'challenge_') and m['topic'].endswith('/config')}


def test_a_challenge_leaves_no_statistics(client, ha, monkeypatch):             # noqa: F811
    """Home Assistant records long-term statistics only for a sensor with a state_class: without one, nothing is left when the challenge ends."""
    mqtt, sent = _mqtt(monkeypatch)
    cid = _challenge(client, 9)
    for force in (False, True):                             # published, and published again after a restart
        got = _push(client, mqtt, sent, force=force)
        assert set(got) == {f'challenge_{cid}_{k}' for k in ('place', 'total', 'leader')}
        assert not any('state_class' in c for c in got.values())
    assert got[f'challenge_{cid}_total']['unit_of_measurement'] == 'h'
    ha.entities = {f'bike_tracker_challenge_{cid}_{k}': f'sensor.headwind_club_miles_{k}' for k in ('place', 'total', 'leader')}
    assert set(_push(client, mqtt, sent, ends=-1).values()) == {None}
    assert _noted(client) == {} and ha.asked == []          # nothing to delete


def test_a_challenge_from_before_keeps_its_statistics_until_it_ends(client, ha, monkeypatch):       # noqa: F811
    """One that an older Headwind published with a state_class: Home Assistant would show an error if that went while it has statistics."""
    mqtt, sent = _mqtt(monkeypatch)
    cid = _challenge(client, 9)
    place, total, leader = (f'challenge_{cid}_{k}' for k in ('place', 'total', 'leader'))
    with client.application.app_context():
        d = database.get_db()
        for uid in (place, total, leader):
            goal_news.note(d, 'ha', uid, 1)
        d.commit()
    got = _push(client, mqtt, sent)
    assert got[place]['state_class'] == got[total]['state_class'] == 'measurement' and 'state_class' not in got[leader]
    ha.entities = {f'bike_tracker_challenge_{cid}_{k}': f'sensor.headwind_club_miles_{k}' for k in ('place', 'total', 'leader')}
    _push(client, mqtt, sent, ends=-1)
    assert set(_noted(client)) == {'sensor.headwind_club_miles_place', 'sensor.headwind_club_miles_total'}      # the leader is text
    got = _push(client, mqtt, sent, ends=5)                 # its end was moved: the same entity again, with its statistics still there
    assert got[total]['state_class'] == 'measurement' and _noted(client) == {}


def test_a_feature_turned_off_deletes_nothing(client, ha, monkeypatch):         # noqa: F811
    from tests.test_challenges import _switch
    mqtt, _ = _mqtt(monkeypatch)
    _settings(client, haClearStats=1)
    gid = _goal_published(client, mqtt)
    ha.entities = {f'bike_tracker_goal_{gid}': 'sensor.headwind_goal_3_rides_a_week'}
    _switch(client, 'goals')
    with client.application.app_context():
        mqtt.push_update()
    assert _noted(client) == {}


def test_one_that_is_back_is_left_alone_and_old_notes_go(client, ha):           # noqa: F811
    _settings(client, haClearStats=1)
    with client.application.app_context():
        d = database.get_db()
        ha_statistics.note_gone(d, {'goal_1': 'sensor.a', 'goal_2': 'sensor.b'})
        ha_statistics.note_gone(d, {}, back={'goal_1'})                                         # published again
        d.commit()
    ha.entities, ha.statistics = {'x': 'sensor.b'}, {'sensor.a', 'sensor.b'}
    assert _heartbeat(client) == [] and set(_noted(client)) == {'sensor.b'}
    assert _heartbeat(client, minutes=8 * 24 * 60) == [] and _noted(client) == {}


def test_what_goes_wrong_is_said(client, ha):                   # noqa: F811
    ha.statistics = {'sensor.headwind_goal_1_ride_a_week'}
    ha.admin = False
    r = client.post('/settings/home-assistant/statistics/delete', json={'ids': list(ha.statistics)})
    assert r.status_code == 400 and 'administrator' in r.get_json()['error']
    assert client.post('/settings/home-assistant/statistics/delete', json={'ids': 'x'}).status_code == 400
    _settings(client, haToken='bad')
    assert _find(client)[0] == 400 and 'token' in _find(client)[1]['error']
    _settings(client, haUrl='http://127.0.0.1:1')
    assert _find(client)[0] == 400 and 'could not connect' in _find(client)[1]['error']
    _settings(client, haUrl='')
    assert _find(client)[0] == 400


def test_a_goal_still_goes_when_home_assistant_does_not_answer(client, monkeypatch):            # noqa: F811
    mqtt, sent = _mqtt(monkeypatch)
    gid = _goal_published(client, mqtt)
    _settings(client, haUrl='http://127.0.0.1:1', haToken='good')
    client.post(f'/goals/{gid}/delete', data={})
    sent.clear()
    with client.application.app_context():
        mqtt.push_update()
    assert {m['topic']: m['payload'] for m in sent}[f'homeassistant/sensor/bike_tracker_goal_{gid}/config'] == ''
