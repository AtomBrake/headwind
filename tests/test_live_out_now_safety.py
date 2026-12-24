"""The last of the live tracking link: friends linked through the feed see you're out now, with the link, when their code is ticked for it
(GET /api/out-now, /friends/out-now, services/live_share.out_now); and a safety alert to the contacts ticked for it when you've stopped
away from home for the time you chose, once per stop, then word when you move on, finish or stop sharing (services/live_share.safety_check)."""
import json
import threading
import time

import pytest
from flask import Flask

import database
from services import contacts, feed_tokens, live, live_share
from tests.test_live_share import HOME, _contact, _email_on, _run_jobs, phone, start     # noqa: F401  (phone: a fixture)
from tests.friend_code import spend

_THREAD = threading.Thread     # the phone fixture stops the app's background threads by replacing this everywhere: /friends/out-now needs it
AWAY = (51.6, -0.1)            # 11 km north of HOME: nowhere near the start or a privacy zone


def _db(phone):
    return database.get_db()


def _feed(phone, ts, lat, lng, state='riding', acc=5, recording='rec-1', **kw):
    """A reading at time ts, given to the rider's share as the phone's would be."""
    with phone.app_.app_context():
        d = database.get_db()
        c = live.clean({'state': state, 'recording': recording, 'lat': lat, 'lng': lng, 'accuracy_m': acc, 'speed_mps': 0.0,
                        'distance_m': 20_000, 'elapsed_s': 3600, 'sport': 'Ride', 'battery_pct': 41, **kw})
        live_share.record(d, 1, c, now=ts)
        d.commit()


def _ride_out(phone, t0):
    """Start a link at HOME and ride north to AWAY over ten minutes."""
    assert start(phone).status_code == 201
    for i in range(11):
        _feed(phone, t0 + i * 60, HOME[0] + (AWAY[0] - HOME[0]) * i / 10, HOME[1])
    return t0 + 600


def _stand(phone, t, minutes, where=AWAY, every=60, wobble=0.0002):
    """Readings at `where` every `every` seconds for `minutes`, wandering a few metres as GPS does. Returns the time after."""
    for k in range(int(minutes * 60 / every) + 1):
        _feed(phone, t + k * every, where[0] + (wobble if k % 2 else 0), where[1])
    return t + minutes * 60


def _check(phone, now):
    with phone.app_.app_context():
        return live_share.safety_check(database.get_db(), now=now)


def _safety_contact(phone, name, email, **kw):
    return _contact_with(phone, name, email, safety_alerts=True, **kw)


def _contact_with(phone, name, email, live_links=True, safety_alerts=False):
    r = phone.post('/api/v1/contacts', json={'name': name, 'email': email, 'live_links': live_links, 'safety_alerts': safety_alerts},
                   headers=phone.H)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def _mails(server, to=None):
    return [m for m in server.sent if to is None or m['To'] == to]


# The safety alert

def test_a_stop_away_from_home_sends_one_alert_then_word_when_moving_on(phone, monkeypatch):
    server = _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com', live_links=False)
    _contact(phone, 'Alex', 'alex@example.com')                                     # links only: no alerts
    t = _ride_out(phone, time.time())
    _run_jobs(phone)                                                                # the link to Alex
    server.sent.clear()
    t = _stand(phone, t, 29)
    assert _check(phone, t) == 0                                                    # 29 minutes: not yet (30 by default)
    t = _stand(phone, t, 2)
    assert _check(phone, t) == 1
    assert _check(phone, t + 15) == 0                                               # once for the stop
    _run_jobs(phone)
    [m] = server.sent
    assert m['To'] == 'sam@example.com' and m['Subject'] == 'Tom has stopped for 31 minutes'
    body = m.get_content()
    assert 'away from home, and has not moved for 31 minutes.' in ' '.join(body.split()) and '/live/hwl_' in body and 'battery was 41%' in body and 'Baker' not in body
    t = _stand(phone, t, 20)                                                        # still there: nothing more
    assert _check(phone, t) == 0
    # A contact ticked after the alert doesn't get word that it's over: only the people who had the alert
    _safety_contact(phone, 'Pat', 'pat@example.com')
    _feed(phone, t + 60, AWAY[0] + 0.01, AWAY[1])                                   # 1 km on
    assert _check(phone, t + 75) == 1
    _run_jobs(phone)
    clear = server.sent[1]
    assert clear['To'] == 'sam@example.com' and clear['Subject'] == 'Tom is moving again' and '/live/hwl_' in clear.get_content()
    assert len(server.sent) == 2
    with phone.app_.app_context():
        [listed] = live_share.listing(database.get_db())
    assert listed['alerts'] == 1 and listed['alerted_to'] == ['Sam']


def test_a_second_stop_sends_a_second_alert(phone, monkeypatch):
    server = _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com')
    t = _ride_out(phone, time.time())
    _check(phone, _stand(phone, t, 31))
    t = _stand(phone, t + 32 * 60, 1, where=(AWAY[0] + 0.02, AWAY[1]))             # moved on
    _check(phone, t)
    t = _stand(phone, t, 31, where=(AWAY[0] + 0.02, AWAY[1]))
    assert _check(phone, t) == 1
    _run_jobs(phone)
    subjects = [m['Subject'] for m in _mails(server, 'sam@example.com')]
    assert subjects == ["Follow Tom's ride live", 'Tom has stopped for 31 minutes', 'Tom is moving again', 'Tom has stopped for 32 minutes']


def test_no_alert_at_home_near_the_start_or_without_readings(phone, monkeypatch):
    server = _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com', live_links=False)
    with phone.app_.app_context():
        from services import privacy_zones
        privacy_zones.add(database.get_db(), 1, 'Work', AWAY[0], AWAY[1], radius=400)
    t0 = time.time()
    assert start(phone).status_code == 201
    t = _stand(phone, t0, 45, where=(HOME[0] + 0.001, HOME[1]))                    # 111 m from where the track began
    assert _check(phone, t) == 0
    t = _stand(phone, t + 600, 45, where=AWAY)                                     # in the privacy zone
    assert _check(phone, t) == 0
    t = _stand(phone, t + 600, 5, where=(AWAY[0] + 0.05, AWAY[1]))                 # away, then no more readings: paused, or no signal
    assert _check(phone, t + 3 * 3600) == 0
    _run_jobs(phone)
    assert server.sent == []


def test_a_vague_reading_doesnt_end_a_stop(phone, monkeypatch):
    server = _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com', live_links=False)
    t = _ride_out(phone, time.time())
    t = _stand(phone, t, 15)
    _feed(phone, t + 30, AWAY[0] + 0.003, AWAY[1], acc=200)                         # 330 m off, but its accuracy is 200 m
    t = _stand(phone, t + 60, 16)
    assert _check(phone, t) == 1
    _run_jobs(phone)
    assert [m['Subject'] for m in server.sent] == ['Tom has stopped for 32 minutes']        # one stop all along


def test_the_time_chosen_and_nobody_ticked(phone, monkeypatch):
    server = _email_on(phone, monkeypatch)
    sam = _contact(phone, 'Sam', 'sam@example.com')
    assert sam['safety_alerts'] is False                                            # off until ticked
    got = phone.get('/api/v1/contacts', headers=phone.H).get_json()
    assert got['safety'] == {'after_min': 30, 'choices': [15, 20, 30, 45, 60, 90]}
    assert phone.put('/api/v1/contacts/safety', json={'after_min': 17}, headers=phone.H).status_code == 400
    assert phone.put('/api/v1/contacts/safety', json={'after_min': 15}, headers=phone.H).get_json()['after_min'] == 15
    t = _ride_out(phone, time.time())
    t = _stand(phone, t, 16)
    assert _check(phone, t) == 0                                                    # nobody ticked
    assert phone.patch(f"/api/v1/contacts/{sam['id']}", json={'safety_alerts': True}, headers=phone.H).get_json()['safety_alerts'] is True
    assert _check(phone, t) == 1
    _run_jobs(phone)
    assert _mails(server)[-1]['Subject'] == 'Tom has stopped for 16 minutes'


@pytest.mark.parametrize('how, subject', [('idle', 'Tom finished the ride'), ('stop', 'Tom stopped the live link of the ride')])
def test_finishing_or_stopping_after_an_alert_says_so(phone, monkeypatch, how, subject):
    server = _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com', live_links=False)
    t = _ride_out(phone, time.time())
    t = _stand(phone, t, 31)
    _check(phone, t)
    _run_jobs(phone)
    if how == 'idle':
        _feed(phone, t + 30, AWAY[0], AWAY[1], state='idle')
    else:
        assert phone.delete('/api/v1/live/share', json={'recording': 'rec-1'}, headers=phone.H).status_code == 200
    assert _check(phone, t + 45) == 1
    assert _check(phone, t + 60) == 0
    _run_jobs(phone)
    assert [m['Subject'] for m in server.sent] == ['Tom has stopped for 31 minutes', subject]


def test_an_alert_for_a_link_stopped_before_it_went_is_not_sent_nor_its_all_clear(phone, monkeypatch):
    server = _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com', live_links=False)
    t = _ride_out(phone, time.time())
    assert _check(phone, _stand(phone, t, 31)) == 1
    phone.delete('/api/v1/live/share', json={'recording': 'rec-1'}, headers=phone.H)
    _run_jobs(phone)                                                                # the alert: the link was stopped
    assert _check(phone, t + 32 * 60) == 0                                          # so nobody had it, and nobody hears it's over
    _run_jobs(phone)
    assert server.sent == []
    with phone.app_.app_context():
        assert [c['state'] for c in live_share.safety_sent(database.get_db(), 1, 1)] == ['failed']


def test_the_stop_goes_with_the_link_and_the_outbox_a_day_later(phone, monkeypatch):
    _email_on(phone, monkeypatch)
    _safety_contact(phone, 'Sam', 'sam@example.com', live_links=False)
    t = _ride_out(phone, time.time())
    t = _stand(phone, t, 31)
    _check(phone, t)
    _run_jobs(phone)
    _feed(phone, t + 30, AWAY[0], AWAY[1], state='idle')
    with phone.app_.app_context():
        d = database.get_db()
        live_share.safety_check(d, now=t + 40)
        _run_jobs(phone)
        live_share.sweep(d, now=t + 30 + live_share.AFTER_END_S + 1)
        assert d.execute('SELECT stopLat, stopLng FROM LiveShare').fetchone()[:] == (None, None)
        assert d.execute('SELECT COUNT(*) FROM ContactSend').fetchone()[0] == 2
        live_share.sweep(d, now=t + 30 + live_share.AFTER_END_S + 86401)
        assert d.execute('SELECT COUNT(*) FROM ContactSend').fetchone()[0] == 0


def test_the_web_settings_tick_and_time(phone):
    from services import credentials
    web = phone.app_.test_client()
    with phone.app_.app_context():
        av = credentials.auth_version()
    with web.session_transaction() as s:
        s['logged_in'], s['av'] = True, av
    assert web.post('/settings/contacts', data={'name': 'Sam', 'email': 'sam@example.com', 'safetyAlerts': '1'}).status_code == 302
    assert web.post('/settings/contacts/safety', data={'minutes': '45'}).status_code == 302
    page = web.get('/settings/sharing').get_data(as_text=True)
    assert 'name="safetyAlerts" value="1" checked' in page and '<option value="45" selected>45 minutes</option>' in page
    with phone.app_.app_context():
        d = database.get_db()
        assert contacts.listing(d, 1)[0]['safety_alerts'] is True and contacts.listing(d, 1)[0]['live_links'] is False
        assert contacts.safety_after_min(d, 1) == 45


# Out now, for friends linked through the feed

def _code(phone, out_now=True, paused=False):
    with phone.app_.app_context():
        token, tid = feed_tokens.create('Sam', {'shareActivities': '1', **({'shareOutNow': '1'} if out_now else {})})
        if paused:
            d = database.get_db()
            d.execute('UPDATE FeedToken SET paused=1 WHERE id=?', [tid])
            d.commit()
    return token


def _out(phone, token):
    r = phone.app_.test_client().get('/api/out-now', headers={'X-Feed-Token': token})
    assert r.status_code == 200 and r.headers['Cache-Control'] == 'no-store'
    return r.get_json()['out']


def test_a_code_ticked_for_it_is_told_youre_out_with_the_link(phone):
    ticked, unticked, paused = _code(phone), _code(phone, out_now=False), _code(phone, paused=True)
    assert _out(phone, ticked) == []
    share = start(phone).get_json()
    _feed(phone, time.time(), AWAY[0], AWAY[1])
    [o] = _out(phone, ticked)
    assert o['sport'] == 'Ride' and o['url'] == share['url'] and abs(o['since'] - time.time()) < 60
    assert _out(phone, unticked) == [] and _out(phone, paused) == []                # the same answer as not out
    assert phone.app_.test_client().get('/api/out-now').status_code == 403
    assert phone.app_.test_client().get('/api/out-now', headers={'X-Feed-Token': 'hwf_nope'}).status_code == 403
    phone.delete('/api/v1/live/share', json={'recording': 'rec-1'}, headers=phone.H)
    assert _out(phone, ticked) == []


def test_a_finished_or_long_quiet_link_isnt_out_now(phone):
    ticked = _code(phone)
    start(phone)
    t = time.time()
    _feed(phone, t, AWAY[0], AWAY[1])
    with phone.app_.app_context():
        d = database.get_db()
        assert len(live_share.out_now(d, 1, now=t + 60)) == 1
        assert live_share.out_now(d, 1, now=t + live_share.OUT_QUIET_S + 1) == []   # a phone that died
    _feed(phone, t + 5, AWAY[0], AWAY[1], state='idle')
    assert _out(phone, ticked) == []


def test_the_tick_on_the_friends_page(phone):
    from services import credentials
    web = phone.app_.test_client()
    with phone.app_.app_context():
        av = credentials.auth_version()
    with web.session_transaction() as s:
        s['logged_in'], s['av'] = True, av
    made = spend(web, web.post('/friends/tokens', data={'name': 'Sam', 'shareActivities': '1'}).get_json())
    with phone.app_.app_context():
        assert feed_tokens.lookup(made['token'])['shareOutNow'] == 0                 # off unless ticked
    web.post(f"/friends/tokens/{made['id']}", data={'shareActivities': '1', 'shareOutNow': '1'})
    with phone.app_.app_context():
        assert feed_tokens.lookup(made['token'])['shareOutNow'] == 1
    page = web.get('/friends').get_data(as_text=True)
    assert 'name="shareOutNow" value="1" checked' in page and 'Activities, Out now' in page


# The friend's side: their Friends page asks each friend's Headwind

def _viewer(tmp_path, friends):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 'viewer.db')
    app.secret_key = 'test'
    app.teardown_appcontext(database.close_db)
    from routes.friends import bp
    app.register_blueprint(bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        for fid, url, token in friends:
            d.execute('INSERT INTO Friend (id, name, url, token) VALUES (?, ?, ?, ?)', [fid, f'Friend {fid}', url, token])
        d.commit()
    return app


class _Answer:
    def __init__(self, body):
        self.body = body

    def read(self, n=-1):
        return self.body

    def close(self):
        pass


@pytest.fixture
def no_cache():
    from routes import friends
    friends._out_cache.clear()
    yield
    friends._out_cache.clear()


def test_the_friends_page_shows_who_is_out_from_their_own_headwind(phone, tmp_path, monkeypatch, no_cache):
    import urllib.error
    from routes import friends
    monkeypatch.setattr(threading, 'Thread', _THREAD)              # its answers are asked for at once, in threads
    token = _code(phone)
    share = start(phone).get_json()
    _feed(phone, time.time(), AWAY[0], AWAY[1])
    asked = []

    def peer(url, headers=None, timeout=30):
        asked.append(url)
        if url.startswith('https://tom.example/'):                      # the sharer's Headwind, answering as it would
            r = phone.app_.test_client().get('/api/out-now', headers={'X-Feed-Token': headers['X-Feed-Token']})
            return _Answer(r.get_data())
        if url.startswith('https://old.example/'):
            raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
        if url.startswith('https://odd.example/'):                      # a server sending what no Headwind would
            return _Answer(json.dumps({'out': [{'sport': '<b>Ride</b>', 'since': 'x', 'url': 'javascript:alert(1)'}, 'junk']}).encode())
        raise OSError('unreachable')
    monkeypatch.setattr(friends, 'open_peer', peer)
    viewer = _viewer(tmp_path, [(1, 'https://tom.example', token), (2, 'https://old.example', 'hwf_x'), (3, 'https://odd.example', 'hwf_y'),
                                (4, 'https://down.example', 'hwf_z')])
    got = viewer.test_client().get('/friends/out-now').get_json()['friends']
    assert set(got) == {'1', '3'}
    [o] = got['1']
    assert o['sport'] == 'Ride' and o['icon'] == '🚴' and o['url'] == share['url'] and len(o['since']) == 5
    assert got['3'] == [{'sport': '<b>Ride</b>', 'icon': '🚴', 'since': None, 'url': None}]     # escaped by the page; no such link
    assert len(asked) == 4
    viewer.test_client().get('/friends/out-now')
    assert len(asked) == 4                                              # each answer kept a while: a 404 and no answer for longer
    with friends._out_lock:
        until = {k: v[0] for k, v in friends._out_cache.items()}
    assert until[2] - until[1] > 3600 and until[4] - until[1] >= friends.OUT_UNREACHABLE_S - friends.OUT_FRESH_S


def test_the_page_script_builds_the_out_now_notes_with_text_only():
    from pathlib import Path
    js = Path(__file__).resolve().parent.parent.joinpath('static', 'js', 'friends.js').read_text(encoding='utf-8')
    part = js[js.index('function showOutNow'):js.index('function askOutNow')]
    assert 'innerHTML' not in part and 'textContent' in part


def test_a_code_made_in_the_app_can_share_out_now(phone):
    off = phone.post('/api/v1/friends/tokens', json={'name': 'Sam', 'server_url': 'https://h.example'}, headers=phone.H).get_json()
    on = phone.post('/api/v1/friends/tokens', json={'name': 'Alex', 'out_now': True, 'server_url': 'https://h.example'},
                    headers=phone.H).get_json()
    off, on = spend(phone, off), spend(phone, on)
    with phone.app_.app_context():
        assert feed_tokens.lookup(off['token'])['shareOutNow'] == 0 and feed_tokens.lookup(on['token'])['shareOutNow'] == 1
