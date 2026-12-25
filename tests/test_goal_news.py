"""Goals and challenges beyond their pages (services/goal_news.py, services/mqtt._progress_sensors, /api/v1): a notification when a goal is
reached, once a period, and when a friend overtakes you in a total challenge, once each time; Home Assistant entities for each goal and
each challenge under way, taken down when they go; the phone API's goals and challenges. Throwaway DBs."""
import json
from datetime import date, timedelta

import database
from services import challenges, goal_news, goals, notify, periods
from tests.test_challenges import start
from tests.test_goals import client, on, pair, ride, sync      # noqa: F401  (fixtures)

CAL = periods.CALENDAR
ROLL = periods.ROLLING


def _prefs(app, mode):
    on(app, lambda d: periods.save(d, 1, mode, 0))


def _check(app, day):
    return on(app, lambda d: goal_news.check_goals(d, send=False, today=day))


# ── A goal reached ────────────────────────────────────────────────

def test_a_goal_reached_is_news_once_a_calendar_week(pair):
    tom, _ = pair
    _prefs(tom, CAL)
    on(tom, lambda d: goals.add_goal(d, 1, 'distance', 'week', 'ride', '20'))     # 20 mi
    assert _check(tom, date(2026, 10, 19)) == []                                   # first look: noted, nothing to say
    on(tom, lambda d: ride(d, 'a', '2026-10-20', dist=40000))
    assert _check(tom, date(2026, 10, 21)) == ['Goal reached: 20.0 mi of distance (rides) a week']
    assert _check(tom, date(2026, 10, 21)) == []                                   # once
    on(tom, lambda d: ride(d, 'b', '2026-10-21', dist=40000))
    assert _check(tom, date(2026, 10, 22)) == []                                   # still the same week
    on(tom, lambda d: ride(d, 'c', '2026-10-27', dist=40000))                     # next week, reached on its first ride: no look in between
    assert _check(tom, date(2026, 10, 27)) == ['Goal reached: 20.0 mi of distance (rides) a week']


def test_a_rolling_goal_is_news_when_it_goes_from_short_to_reached(pair):
    tom, _ = pair
    _prefs(tom, ROLL)
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', 'all', '2'))
    assert _check(tom, date(2026, 10, 1)) == []
    on(tom, lambda d: (ride(d, 'a', '2026-10-01'), ride(d, 'b', '2026-10-02')))
    assert _check(tom, date(2026, 10, 2)) == ['Goal reached: 2 activities a week']
    assert _check(tom, date(2026, 10, 3)) == []                                    # the 7 days moved on, still reached: not news again
    assert _check(tom, date(2026, 10, 9)) == []                                    # both out of the past 7 days: short again
    on(tom, lambda d: (ride(d, 'c', '2026-10-09'), ride(d, 'd', '2026-10-10')))
    assert _check(tom, date(2026, 10, 10)) == ['Goal reached: 2 activities a week']


def test_a_goal_added_already_reached_says_nothing(client):
    app = client.application
    assert client.post('/goals/add', data={'metric': 'distance', 'period': 'week', 'sports': 'group:ride', 'target': '5'}).status_code == 302
    with app.app_context():                                                       # today's 12 km ride: reached as it's set
        assert goal_news.check_goals(database.get_db()) == []
        assert list(goal_news.notes(database.get_db(), 'goal').values())[0]['hit'] is True


def test_an_activity_typed_in_by_hand_tells_of_the_goal_it_reaches(client, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append(title))
    client.post('/goals/add', data={'metric': 'distance', 'period': 'year', 'sports': 'group:ride', 'target': '30'})   # 12 km of 30 so far
    assert sent == []
    r = client.post('/activities/new', data={'sport': 'Ride', 'date': date.today().isoformat(), 'time': '07:00', 'hours': '1', 'distance': '20',
                                             'unit': 'km'})
    assert r.status_code == 302 and 'error' not in r.headers['Location']
    assert sent == ['Goal reached: 30.0 km of distance (rides) a year']


def test_the_message_says_how_early_and_how_many_in_a_row(pair, monkeypatch):
    tom, _ = pair
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append((title, body)))
    _prefs(tom, CAL)
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', 'ride', '1'))
    on(tom, lambda d: ride(d, 'last', '2026-10-13'))                               # last week: hit
    on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 19)))
    on(tom, lambda d: ride(d, 'now', '2026-10-20'))
    on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 20)))         # a Tuesday: Wednesday to Sunday to spare
    assert sent == [('Goal reached: 1 activity (rides) a week', "1 activity of 1 activity, with 5 days to spare. That's 2 weeks in a row.")]


def test_a_deleted_goal_leaves_no_note(pair):
    tom, _ = pair
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', 'ride', '1'))
    _check(tom, date(2026, 10, 19))
    on(tom, lambda d: goals.delete_goal(d, 1, d.execute('SELECT id FROM Goal').fetchone()[0]))
    _check(tom, date(2026, 10, 19))
    assert on(tom, lambda d: goal_news.notes(d, 'goal')) == {}


def test_a_goal_made_easier_is_no_news_until_it_is_reached_again(client, monkeypatch):
    """An edit that puts the target under what's done already is noted, as a new goal is, and not sent."""
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append(title))
    client.post('/goals/add', data={'metric': 'distance', 'period': 'year', 'target': '100', 'sports': ['group:ride']})
    client.post('/goals/1/edit', data={'metric': 'distance', 'period': 'year', 'target': '10', 'sports': ['group:ride']})        # 12 km done
    with client.application.app_context():
        d = database.get_db()
        assert goal_news.notes(d, 'goal')['1']['hit'] and goal_news.check_goals(d) == [] and sent == []


def test_a_goal_switched_off_is_noted_but_not_sent(pair, monkeypatch):
    from services import features
    tom, _ = pair
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append(title))
    monkeypatch.setattr(features, 'off', lambda rid: {'goals'})
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', 'ride', '1'))
    on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 19)))
    on(tom, lambda d: ride(d, 'a', '2026-10-20'))
    assert on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 20))) and sent == []


# ── A friend overtaking ───────────────────────────────────────────

def _race(tom, alex, **form):
    """A distance challenge on rides this year and the next, which Tom started and Alex joined, each side synced."""
    assert start(tom, metric='distance', sport='ride', startDate='2026-01-01', endDate='2027-12-31', name='Miles', **form) is None
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, d.execute('SELECT id FROM Challenge').fetchone()[0], True))
    sync(tom)


def test_a_friend_overtaking_is_news_once_each_time(pair, monkeypatch):
    tom, alex = pair
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append((title, body)))
    on(tom, lambda d: ride(d, 't1', '2026-10-05', dist=10000))
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', dist=5000))
    _race(tom, alex)                                                              # Tom 10 km, Alex 5: Tom's ahead, noted on the sync
    assert sent == []
    on(alex, lambda d: ride(d, 'a2', '2026-10-07', dist=20000))
    sync(tom)
    assert [t for t, _ in sent] == ['Miles: Alex overtook you']
    assert sent[0][1].startswith('Alex 15.5 mi, you 6.2 mi.') and 'left' in sent[0][1]
    sync(tom)
    assert len(sent) == 1                                                         # once
    on(tom, lambda d: ride(d, 't2', '2026-10-08', dist=30000))
    from services import ingest
    on(tom, lambda d: ingest.after_ride_added(d, 't2'))                           # our own import: ahead again, noted
    assert len(sent) == 1
    on(alex, lambda d: ride(d, 'a3', '2026-10-09', dist=30000))
    sync(tom)
    assert [t for t, _ in sent] == ['Miles: Alex overtook you'] * 2              # and again, passed a second time


def test_level_at_the_start_isnt_behind(pair, monkeypatch):
    tom, alex = pair
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append(title))
    _race(tom, alex)                                                              # nobody has anything
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', dist=5000))
    sync(tom)
    assert sent == []


def test_a_challenge_not_under_way_says_nothing(pair):
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', dist=10000))
    _race(tom, alex)
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', dist=50000))
    sync(tom)
    later = date(2028, 1, 5)                                                      # after it ended: nothing checked, the note goes
    assert on(tom, lambda d: goal_news.check_overtakes(d, send=False, today=later)) == []
    assert on(tom, lambda d: goal_news.notes(d, 'ahead')) == {}


def test_open_dates_are_under_way():
    row = {'startDate': None, 'endDate': None}
    assert goal_news.under_way(row, date(2026, 1, 1))
    assert not goal_news.under_way({'startDate': '2026-02-01', 'endDate': None}, date(2026, 1, 1))
    assert not goal_news.under_way({'startDate': None, 'endDate': '2025-12-31'}, date(2026, 1, 1))


# ── Home Assistant ────────────────────────────────────────────────

def _mqtt(monkeypatch):
    from services import mqtt
    sent = []
    monkeypatch.setattr(mqtt, 'broker', lambda: ('broker', 1883, None, None))
    monkeypatch.setattr(mqtt, '_broker_send', lambda msgs, *conn: sent.extend(msgs))
    monkeypatch.setattr(mqtt, '_last_state', {})
    monkeypatch.setattr(mqtt, '_taken_down', set())
    monkeypatch.setattr(mqtt, '_fail_count', 0)
    monkeypatch.setattr(mqtt, '_next_retry', 0.0)
    return mqtt, sent


def test_home_assistant_has_each_goal_and_challenge(client, monkeypatch):
    app = client.application
    mqtt, sent = _mqtt(monkeypatch)
    today = date.today()
    client.post('/goals/add', data={'metric': 'distance', 'period': 'week', 'sports': 'group:ride', 'target': '50'})
    client.post('/challenges', data={'metric': 'distance', 'sport': 'ride', 'name': 'Club miles', 'startDate': (today - timedelta(days=3)).isoformat(),
                                     'endDate': (today + timedelta(days=10)).isoformat()})

    def push():
        sent.clear()
        with app.app_context():
            mqtt.push_update()
        return {m['topic']: m['payload'] for m in sent}
    got = push()
    with app.app_context():
        gid = database.get_db().execute('SELECT id FROM Goal').fetchone()[0]
        cid = database.get_db().execute('SELECT id FROM Challenge').fetchone()[0]
    p = 'homeassistant/sensor/bike_tracker_'
    cfg = json.loads(got[f'{p}goal_{gid}/config'])
    assert cfg['name'] == 'Goal 50.0 km of distance (rides) a week' and cfg['unit_of_measurement'] == 'mi' and cfg['state_class'] == 'measurement'
    assert got[f'{p}goal_{gid}/state'] == '7.5'                                    # the 12 km ride, in miles as the other sensors are
    attrs = json.loads(got[f'{p}goal_{gid}/attributes'])
    assert attrs['target'] == 31.1 and attrs['text'] == '12.0 km' and attrs['pct'] == 24
    assert got[f'{p}challenge_{cid}_place/state'] == '1' and json.loads(got[f'{p}challenge_{cid}_place/attributes'])['of'] == 1
    assert got[f'{p}challenge_{cid}_total/state'] == '7.5'
    assert got[f'{p}challenge_{cid}_leader/state'] == 'Tom' and json.loads(got[f'{p}challenge_{cid}_leader/config'])['name'] == 'Club miles Leader'
    assert f'{p}goal_{gid}/config' not in push()                                  # unchanged: not sent again

    client.post(f'/goals/{gid}/delete', data={})
    got = push()
    assert got[f'{p}goal_{gid}/config'] == '' and got[f'{p}goal_{gid}/attributes'] == ''         # taken down
    assert f'{p}goal_{gid}/config' not in push()                                                    # once

    from tests.test_challenges import _switch
    _switch(client, 'challenges')
    got = push()
    assert all(got[f'{p}challenge_{cid}_{k}/config'] == '' for k in ('place', 'total', 'leader'))
    with app.app_context():
        assert goal_news.notes(database.get_db(), 'ha') == {}


def test_a_goal_entity_gone_while_stopped_is_taken_down(client, monkeypatch):
    """What was published is kept in the database, so a restart (an empty cache) still takes down an entity whose goal went meanwhile."""
    app = client.application
    mqtt, sent = _mqtt(monkeypatch)
    client.post('/goals/add', data={'metric': 'count', 'period': 'week', 'sports': 'group:ride', 'target': '3'})
    with app.app_context():
        mqtt.push_update()
        d = database.get_db()
        gid = d.execute('SELECT id FROM Goal').fetchone()[0]
        d.execute('DELETE FROM Goal')
        d.commit()
    monkeypatch.setattr(mqtt, '_last_state', {})
    sent.clear()
    with app.app_context():
        mqtt.push_update()
    assert {m['topic']: m['payload'] for m in sent}[f'homeassistant/sensor/bike_tracker_goal_{gid}/config'] == ''


def test_news_goes_to_home_assistant_too(pair, monkeypatch):
    from services import mqtt
    tom, _ = pair
    sent = []
    monkeypatch.setattr(mqtt, 'broker', lambda: ('broker', 1883, None, None))
    monkeypatch.setattr(mqtt, '_broker_send', lambda msgs, *conn: sent.extend(msgs))
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', 'ride', '1'))
    _prefs(tom, CAL)
    on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 19)))
    on(tom, lambda d: ride(d, 'a', '2026-10-20'))
    on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 20)))
    news = [json.loads(m['payload']) for m in sent if m['topic'] == 'bike_tracker/new_ride']
    assert news and news[0]['kind'] == 'goal' and news[0]['title'] == 'Goal reached: 1 activity (rides) a week' and news[0]['url'].endswith('/goals')


# ── The phone API ─────────────────────────────────────────────────

def _phone(client):
    with client.application.app_context():
        d = database.get_db()
        d.execute("UPDATE Settings SET externalUrl='https://h.example' WHERE id=1")     # what phones pair with
        d.commit()
    token = client.post('/phones/create', json={'name': 'iPhone', 'server_url': 'https://h.example'}).get_json()['token']
    phone = client.application.test_client()
    return lambda path: phone.get(path, headers={'Authorization': 'Bearer ' + token})


def test_the_phone_gets_goals_and_challenges(client):
    today = date.today()
    client.post('/goals/add', data={'metric': 'distance', 'period': 'week', 'sports': 'group:ride', 'target': '50'})
    client.post('/challenges', data={'metric': 'distance', 'sport': 'ride', 'name': 'Club miles', 'startDate': (today - timedelta(days=3)).isoformat(),
                                     'endDate': (today + timedelta(days=10)).isoformat()})
    get = _phone(client)
    assert get('/api/v1/ping').get_json()['api'] >= 4
    t = get('/api/v1/today').get_json()
    g = t['activity_goals'][0]
    assert g['title'] == '50.0 km of distance (rides) a week' and round(g['done']) == 12000 and g['done_text'] == '12.0 km' and 'history' not in g
    c = t['challenges'][0]
    assert (c['name'], c['place'], c['of'], c['leader'], c['leader_is_me'], c['text']) == ('Club miles', 1, 1, 'Tom', True, '12.0 km')
    assert 'standings' not in c and 'goals' in t                                  # the nutrition goals keep their key
    full = get('/api/v1/goals').get_json()
    assert len(full['goals'][0]['history']) == goals.HISTORY['week'] and full['challenges'][0]['standings'][0]['me'] is True

    from tests.test_challenges import _switch
    _switch(client, 'goals')
    t = get('/api/v1/today').get_json()
    assert t['activity_goals'] is None and t['challenges']
    assert get('/api/v1/goals').get_json()['goals'] is None
    _switch(client, 'goals', 'challenges')
    assert get('/api/v1/goals').status_code == 403
    assert get('/api/v1/today').get_json()['challenges'] is None


# ── Demo mode and ntfy ────────────────────────────────────────────

def test_the_demo_sends_no_notifications(client, monkeypatch):
    import requests
    posted = []
    monkeypatch.setattr(requests, 'post', lambda *a, **kw: posted.append(a))
    with client.application.app_context():
        d = database.get_db()
        d.execute("UPDATE Settings SET ntfyUrl='https://ntfy.example/topic' WHERE id=1")
        d.commit()
        notify.send_notification('Goal reached', 'body')
        assert len(posted) == 1
        monkeypatch.setenv('HEADWIND_DEMO', '1')
        notify.send_notification('Goal reached', 'body')
        assert len(posted) == 1


def test_a_title_that_isnt_latin_1_still_goes():
    assert notify._header('Miles: Zoë overtook you') == 'Miles: Zoë overtook you'
    assert notify._header('Miles: Łukasz overtook you').startswith('=?UTF-8?B?')
