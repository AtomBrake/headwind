"""What tells two Headwinds apart when they run side by side (services/credentials.instance_id, from the signing key): the session cookie's name,
since a browser sends one host's cookies to every port on it, and the MQTT client ids, since a broker drops a connection when another comes
with the same id. The database path is /data/bike.db in every container, so it can't be what tells them apart."""
import os
import subprocess
import sys
from pathlib import Path

import paho.mqtt.publish
import pytest

import app as app_module
import config
import database
from services import credentials, mqtt, mqtt_commands, mqtt_prefix
from tests.mqtt_broker import Broker

ROOT = Path(__file__).resolve().parent.parent


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def _cookie_name(tmp_path, name, key=None):
    """config.Config.SESSION_COOKIE_NAME as a fresh process works it out, for a data folder of its own and SECRET_KEY key (None: generated)."""
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    env_file = folder / 'env'
    env_file.write_text(f'DATABASE_URL={folder / "bike.db"}\n' + (f'SECRET_KEY={key}\n' if key else ''), encoding='utf-8')
    env = {k: v for k, v in os.environ.items() if k not in ('SECRET_KEY', 'DATABASE_URL')}
    env['HEADWIND_ENV'] = str(env_file)
    out = subprocess.run([sys.executable, '-c', 'import config; print(config.Config.SESSION_COOKIE_NAME)'], cwd=str(ROOT), env=env,
                         capture_output=True, encoding='utf-8', check=True)
    return out.stdout.strip()


def test_the_instance_id_comes_from_the_key_and_gives_none_of_it_away():
    a, b = credentials.instance_id('one key'), credentials.instance_id('another key')
    assert a != b and a == credentials.instance_id('one key')
    assert len(a) == 8 and int(a, 16) >= 0
    import hashlib
    assert a != hashlib.sha256(b'one key').hexdigest()[:8], 'labelled, not the bare hash of the key'


def test_two_headwinds_have_cookies_of_their_own_and_keep_them(tmp_path):
    a = _cookie_name(tmp_path, 'a', 'k' * 64)
    b = _cookie_name(tmp_path, 'b', 'j' * 64)
    assert a.startswith('headwind_') and b.startswith('headwind_') and a != b
    assert _cookie_name(tmp_path, 'a', 'k' * 64) == a, 'the same key always gives the same name'
    made = _cookie_name(tmp_path, 'c')                       # no SECRET_KEY: one is made and kept beside the database
    assert (tmp_path / 'c' / '.secret_key').exists()
    assert _cookie_name(tmp_path, 'c') == made, 'after a restart too'
    assert made != _cookie_name(tmp_path, 'd'), 'two containers with nothing set still differ'
    assert credentials.instance_id((tmp_path / 'c' / '.secret_key').read_text(encoding='utf-8').strip()) in made


@pytest.fixture
def signed(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr(credentials, '_unsaved', None)
    monkeypatch.setattr(credentials, '_generated', None)
    monkeypatch.setenv('APP_USERNAME', 'sam')
    monkeypatch.setenv('APP_PASSWORD', 'the-right-password')
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (name, isDefault) VALUES ('Sam', 1)")
        db.commit()
    return a


def test_signing_in_sets_this_headwinds_cookie_and_a_plain_session_cookie_is_not_read(signed):
    name = signed.config['SESSION_COOKIE_NAME']
    assert name == config.Config.SESSION_COOKIE_NAME and name.startswith('headwind_') and name != 'session'
    c = signed.test_client()
    r = c.post('/login', data={'username': 'sam', 'password': 'the-right-password'})
    assert r.status_code == 302
    assert any(h.startswith(name + '=') for h in r.headers.getlist('Set-Cookie'))
    assert not any(h.startswith('session=') for h in r.headers.getlist('Set-Cookie'))
    assert c.get('/settings/').status_code == 200, 'signed in'

    value = c.get_cookie(name).value                         # a good signed session, under Flask's own name: another Headwind's cookie
    other = signed.test_client()
    other.set_cookie('session', value)
    r = other.get('/settings/')
    assert r.status_code == 302 and '/login' in r.headers['Location']
    other.set_cookie(name, value)
    assert other.get('/settings/').status_code == 200


# ── MQTT client ids ─────────────────────────────────────────────────────────────

@pytest.fixture
def broker():
    b = Broker()
    yield b
    b.close()


def test_two_headwinds_with_the_same_database_path_have_different_ids(monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', '/data/bike.db')
    monkeypatch.setattr(config.Config, 'SECRET_KEY', 'first')
    first = (mqtt_commands._client_id(), mqtt_prefix.client_id('test'), mqtt_prefix.client_id('pub-7'))
    monkeypatch.setattr(config.Config, 'SECRET_KEY', 'second')
    second = (mqtt_commands._client_id(), mqtt_prefix.client_id('test'), mqtt_prefix.client_id('pub-7'))
    assert not set(first) & set(second)


def test_the_publisher_listener_and_test_connection_differ(broker, monkeypatch, tmp_path):
    """The ids the broker sees: the publisher's (with the process id), the listener's and Test connection's."""
    seen, getpid = [], os.getpid
    real = paho.mqtt.publish.multiple
    monkeypatch.setattr(paho.mqtt.publish, 'multiple', lambda *a, **kw: (seen.append(kw['client_id']), real(*a, **kw)))
    monkeypatch.setattr(os, 'getpid', lambda: 1111)
    mqtt._broker_send([{'topic': 'x/y', 'payload': '1'}], *broker.conn())
    monkeypatch.setattr(os, 'getpid', lambda: 2222)
    mqtt._broker_send([{'topic': 'x/y', 'payload': '2'}], *broker.conn())
    monkeypatch.setattr(os, 'getpid', getpid)
    pub1, pub2 = seen
    assert pub1 != pub2 and '1111' in pub1 and '2222' in pub2, 'the publisher keeps the process id: several may publish at once'

    listener = mqtt_commands._make_client(object(), 'headwind/cmd/water', *broker.conn())
    try:
        assert broker.wait(lambda: mqtt_commands._client_id() in broker.connected())
    finally:
        listener.loop_stop()
        listener.disconnect()
    test_id = mqtt_prefix.client_id('test')
    ids = {pub1, pub2, mqtt_commands._client_id(), test_id}
    assert len(ids) == 4
    assert all(i.startswith(f'headwind-{credentials.instance_id()}-') for i in ids)
    assert set(broker.client_ids) >= {pub1, pub2, mqtt_commands._client_id()} and not broker.kicked


def test_two_listeners_stay_connected(broker, monkeypatch):
    """Two Headwinds' listeners on one broker: before, both had the id of /data/bike.db and knocked each other off in turn."""
    clients = []
    for key in ('first', 'second'):
        monkeypatch.setattr(config.Config, 'SECRET_KEY', key)
        clients.append((mqtt_commands._client_id(), mqtt_commands._make_client(object(), 'headwind/cmd/water', *broker.conn())))
    try:
        assert broker.wait(lambda: len(broker.connected()) == 2)
        import time
        time.sleep(0.3)
        assert sorted(cid for cid, _ in clients) == broker.connected() and not broker.kicked
    finally:
        for _, c in clients:
            c.loop_stop()
            c.disconnect()
