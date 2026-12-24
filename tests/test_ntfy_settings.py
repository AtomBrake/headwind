"""Settings → Notifications (ntfy) (services/notify.py, routes/settings.save_ntfy and test_ntfy): the topic's address is checked and saved,
the access token is sealed and kept when left blank, the test sends to what's typed, and a notification carries the token. Nothing here
reaches the network: requests.post is replaced."""
import pytest
import requests

import database
from services import notify, vault
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)


class _Reply:
    def __init__(self, status=200):
        self.status_code = status


@pytest.fixture
def posts(monkeypatch):
    """The posts made: [(url, data, headers, kw)], each answered with .status (200 unless set)."""
    class Calls(list):
        status = 200
        fail = None
    calls = Calls()

    def post(url, data=None, headers=None, **kw):
        if calls.fail:
            raise calls.fail
        calls.append((url, data, headers, kw))
        return _Reply(calls.status)
    monkeypatch.setattr(notify.requests, 'post', post)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    monkeypatch.delenv('DEMO_MODE', raising=False)
    return calls


def stored(client):
    with client.application.app_context():
        return dict(database.get_db().execute('SELECT ntfyUrl, ntfyToken FROM Settings WHERE id=1').fetchone())


def raw_token(client):
    """As it's stored: get_db's row factory opens sealed columns, so straight from the file."""
    import sqlite3
    conn = sqlite3.connect(client.application.config['DATABASE'])
    try:
        return conn.execute('SELECT ntfyToken FROM Settings WHERE id=1').fetchone()[0]
    finally:
        conn.close()


@pytest.mark.parametrize('typed, why', [
    ('ntfy.sh/topic', 'starts with https://'),
    ('https://ntfy.sh', 'end with the topic'),
    ('https://ntfy.sh/ my topic', 'cannot contain spaces'),
    ('https://ntfy.sh/topic?auth=x', 'without a ?'),
    ('https://me:pw@ntfy.example.net/topic', 'its own box'),
])
def test_an_address_that_wont_work_says_why(typed, why):
    with pytest.raises(ValueError, match=why):
        notify.clean_url(typed)


def test_an_address_is_kept_tidy():
    assert notify.clean_url('  https://ntfy.sh/headwind-x7q/ ') == 'https://ntfy.sh/headwind-x7q'
    assert notify.clean_url('') == '' and notify.clean_url(None) == ''


def test_the_card_saves_the_topic_and_seals_the_token(client, posts):
    page = client.get('/settings/notifications').get_data(as_text=True)
    assert 'id="ntfy"' in page and 'Notifications (ntfy)' in page and 'Remove the saved token' not in page

    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.example.net/headwind/', 'ntfyToken': 'tk_secret'})
    assert stored(client) == {'ntfyUrl': 'https://ntfy.example.net/headwind', 'ntfyToken': 'tk_secret'}
    assert raw_token(client).startswith(vault.PREFIX)                       # encrypted in the database
    page = client.get('/settings/notifications').get_data(as_text=True)
    assert 'value="https://ntfy.example.net/headwind"' in page and 'Saved: leave blank to keep it' in page
    assert 'tk_secret' not in page and 'Remove the saved token' in page

    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.example.net/other', 'ntfyToken': ''})
    assert stored(client) == {'ntfyUrl': 'https://ntfy.example.net/other', 'ntfyToken': 'tk_secret'}     # blank keeps it

    r = client.post('/settings/ntfy', data={'ntfyUrl': 'ntfy.example.net/other'})
    assert r.status_code == 302 and stored(client)['ntfyUrl'] == 'https://ntfy.example.net/other'      # not saved

    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.example.net/other', 'clear_ntfyToken': 'on'})
    assert stored(client) == {'ntfyUrl': 'https://ntfy.example.net/other', 'ntfyToken': None}
    client.post('/settings/ntfy', data={'ntfyUrl': ''})
    assert stored(client) == {'ntfyUrl': None, 'ntfyToken': None}


def test_a_notification_goes_to_the_saved_topic_with_its_token(client, posts):
    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.example.net/headwind', 'ntfyToken': 'tk_secret'})
    with client.application.app_context():
        notify.send_notification('Coast to Coast: Sam overtook you', 'Sam is 2 km ahead.', 'https://hw.example/challenges')
    url, data, headers, kw = posts[0]
    assert url == 'https://ntfy.example.net/headwind' and data == 'Sam is 2 km ahead.'.encode()
    assert headers == {'Title': 'Coast to Coast: Sam overtook you', 'Click': 'https://hw.example/challenges',
                       'Authorization': 'Bearer tk_secret'}
    assert kw['allow_redirects'] is False


def test_nothing_is_sent_with_no_topic_or_in_the_demo(client, posts, monkeypatch):
    with client.application.app_context():
        notify.send_notification('A title', 'A body')
    assert posts == []
    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.sh/headwind-x7q'})
    from services import demo
    monkeypatch.setattr(demo, 'enabled', lambda: True)
    with client.application.app_context():
        notify.send_notification('A title', 'A body')
    assert posts == []


def test_a_failed_send_is_logged_not_raised(client, posts, caplog):
    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.sh/headwind-x7q'})
    posts.fail = requests.ConnectionError('down')
    with client.application.app_context():
        notify.send_notification('A title', 'A body')
    assert 'ntfy notification failed: could not connect to ntfy.sh' in caplog.text


def test_the_test_button_sends_to_what_is_typed_and_says_what_went_wrong(client, posts):
    r = client.post('/settings/test-ntfy', data={'ntfyUrl': 'https://ntfy.sh/headwind-x7q'})
    assert r.status_code == 200 and r.get_json()['ok'] and posts[0][0] == 'https://ntfy.sh/headwind-x7q'
    assert 'Authorization' not in posts[0][2]
    assert stored(client)['ntfyUrl'] is None                                # a test saves nothing

    assert client.post('/settings/test-ntfy', data={'ntfyUrl': ''}).get_json()['error'] == 'Give the address of your topic first'
    assert 'end with the topic' in client.post('/settings/test-ntfy', data={'ntfyUrl': 'https://ntfy.sh'}).get_json()['error']

    posts.status = 403
    r = client.post('/settings/test-ntfy', data={'ntfyUrl': 'https://ntfy.example.net/locked'})
    assert r.status_code == 400 and r.get_json()['error'] == 'This topic needs an access token'
    r = client.post('/settings/test-ntfy', data={'ntfyUrl': 'https://ntfy.example.net/locked', 'ntfyToken': 'tk_wrong'})
    assert 'did not accept the access token' in r.get_json()['error'] and posts[-1][2]['Authorization'] == 'Bearer tk_wrong'

    posts.status = 200
    client.post('/settings/ntfy', data={'ntfyUrl': 'https://ntfy.example.net/locked', 'ntfyToken': 'tk_saved'})
    client.post('/settings/test-ntfy', data={'ntfyUrl': 'https://ntfy.example.net/locked'})
    assert posts[-1][2]['Authorization'] == 'Bearer tk_saved'              # a blank token tests with the saved one


def test_the_demo_refuses_both(client):
    from services import demo
    assert demo.decide('POST', 'settings.save_ntfy') and demo.decide('POST', 'settings.test_ntfy')
