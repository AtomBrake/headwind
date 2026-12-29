"""Addresses and values that another Headwind sends (services/addresses.py, peer_http.py, routes/friends.py), and the AI's daily limit."""
import http.server
import threading

import pytest
from flask import Flask

import database
from routes import friends
from services import addresses, ai, ai_budget, external_url, logs, peer_http


@pytest.mark.parametrize('ip, public', [('93.184.216.34', True), ('2606:2800:220:1::1', True), ('10.0.0.1', False), ('127.0.0.1', False),
                                        ('169.254.169.254', False), ('100.64.0.1', False), ('::1', False), ('fd00::1', False),
                                        ('::ffff:192.168.1.1', False), ('64:ff9b::a00:1', False), ('224.0.0.1', False), ('0.0.0.0', False)])
def test_what_is_public(ip, public):
    assert addresses.is_public(ip) is public


@pytest.mark.parametrize('url, readable', [('http://sam.example.com', True), ('http://93.184.216.34:5001', True), ('https://sam.example.com', False),
                                           ('http://192.168.1.4:5001', False), ('http://headwind:5001', False), ('http://pi.local', False), (None, False)])
def test_which_friend_addresses_others_can_read(url, readable):
    assert addresses.plain_on_the_internet(url) is readable


@pytest.fixture
def server():
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{}')
        do_POST = do_GET

        def log_message(self, *a): pass
    s = http.server.HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{s.server_port}', hits
    s.shutdown()


def test_an_address_that_must_be_public_isnt_opened_at_home(server):
    url, hits = server
    with pytest.raises(ValueError, match='private network'):
        peer_http.open_peer(url + '/a', public_only=True)
    with pytest.raises(ValueError, match='private network'):
        peer_http.post_peer(url + '/a', {}, {}, public_only=True)
    assert hits == []
    assert peer_http.open_peer(url + '/b').read() == b'{}' and hits == ['/b']       # the owner's own choice


def test_the_connection_goes_to_the_address_that_was_checked(server, monkeypatch):
    """A name that answers a public address first and one at home the next time: it's looked up once."""
    url, hits = server
    answers = [['93.184.216.34'], ['127.0.0.1']]
    monkeypatch.setattr(addresses, 'resolve', lambda host, port: answers.pop(0))
    went = []

    def connect(address, *a):
        went.append(address)
        raise OSError('no network here')
    monkeypatch.setattr(peer_http.socket, 'create_connection', connect)
    with pytest.raises(OSError):
        peer_http.open_peer('http://sam.example/feed', public_only=True)
    assert went == [('93.184.216.34', 80)] and len(answers) == 1


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = Flask('x')
    a.config['DATABASE'] = str(tmp_path / 't.db')
    monkeypatch.setattr(friends, 'start_sync', lambda *a, **kw: None)
    with a.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        db.commit()
        yield a


@pytest.mark.parametrize('ours, must', [('https://headwind.example.com', True), ('http://192.168.1.5:5001', False), (None, True)])
def test_a_headwind_on_a_home_network_takes_addresses_there(app, monkeypatch, ours, must):
    monkeypatch.setattr(external_url, 'get', lambda *a: ours or '')
    monkeypatch.setattr(addresses, 'resolve', lambda host, port: [host if host[0].isdigit() else '93.184.216.34'])
    assert peer_http.others_must_be_public() is must
    problem = friends.link_problem('Sam', 'http://192.168.1.9:5001', 'tok')
    assert (problem == peer_http.NOT_PUBLIC) is must


def test_a_friends_token_is_replaced_only_by_one_that_works(app, monkeypatch):
    monkeypatch.setattr(peer_http, 'others_must_be_public', lambda: False)
    db = database.get_db()
    friends.add_friend('Sam', 'https://sam.example', 'old', None)
    monkeypatch.setattr(friends, 'probe_riders', lambda url, token, public=False: ([], None) if token == 'works' else (None, 'refused'))
    assert friends.link_problem('Sam', 'https://sam.example', 'made-up') == 'refused'
    assert friends.link_problem('Sam', 'https://sam.example', 'works') is None
    assert friends.link_problem('Pat', 'https://pat.example', 'anything') is None        # nobody's to replace
    assert db.execute('SELECT publicOnly FROM Friend').fetchone()[0] == 0


def test_a_linked_friend_stays_on_public_addresses(app, monkeypatch):
    monkeypatch.setattr(peer_http, 'others_must_be_public', lambda: True)
    fid = friends.link_friend('Sam', 'https://sam.example', 'tok')
    row = database.get_db().execute('SELECT * FROM Friend WHERE id=?', [fid]).fetchone()
    assert peer_http.only(row) == {'public_only': True}
    assert peer_http.only({'publicOnly': 0}) == {} == peer_http.only({'url': 'x'})


def test_a_friends_activity_is_stored_as_what_it_should_be(app):
    db = database.get_db()
    db.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'https://sam.example', 'x')")
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    aid, kind = friends._store_ride(db, 1, 2, {
        'id': 'abc', 'name': 'x' * 900, 'sportType': 'Ride', 'startDate': '2026-10-05T08:00:00Z', 'startDateLocal': '2026-10-05T09:00:00',
        'distance': '<img src=x>', 'movingTime': 3600, 'totalElevationGain': {'a': 1}, 'averageHeartrate': [1], 'startLat': 51.5,
        'streams': 'not json'})
    r = db.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()
    assert (aid, kind) == ('f1_abc', 'new') and len(r['name']) == 500 and r['movingTime'] == 3600 and r['startLat'] == 51.5
    assert not r['distance'] and not r['totalElevationGain'] and r['averageHeartrate'] is None
    assert db.execute('SELECT COUNT(*) FROM ActivityStream').fetchone()[0] == 0


@pytest.mark.parametrize('bad', ["1');alert(1)//", '<b>', '', None, 'x' * 101, {'a': 1}, '../x'])
def test_an_id_that_is_no_id_is_left_out(app, bad):
    assert friends._store_ride(database.get_db(), 1, 2, {'id': bad, 'name': 'x'}) == (None, None)


# ── The AI's daily limit ──

def test_the_ai_stops_at_the_days_limit(app, monkeypatch):
    db = database.get_db()
    monkeypatch.setattr(ai.Chat, '_ask', lambda self, *a: 'hello')
    chat = ai.make_chat('openai', 'sk-x', None, None, None, None, None)
    chat.take = ai_budget.taker(app.config['DATABASE'], 2)
    assert [chat([{'role': 'user', 'content': 'x'}]) for _ in range(2)] == ['hello'] * 2
    with pytest.raises(ai.AILimit, match='limit of requests'):
        chat([{'role': 'user', 'content': 'x'}])
    assert ai_budget.used(db) == 2
    assert ai_budget.taker(app.config['DATABASE'], 0)() is True and ai_budget.used(db) == 2      # 0: no limit


def test_the_limit_is_300_until_one_is_chosen(app):
    row = database.get_db().execute('SELECT * FROM Settings').fetchone()
    assert ai_budget.limit(row) == 300 and ai_budget.limit({'aiDailyLimit': 0}) == 0


def test_share_links_stay_out_of_the_log():
    text = 'GET /live/hwl_abcdefghijklmnop and /s/hws_abcdefghijklmnop'
    for rx, to in logs._REDACT:
        text = rx.sub(to, text)
    assert 'abcdefgh' not in text
