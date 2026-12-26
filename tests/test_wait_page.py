"""The page with the progress while the tables of the database change, before Gunicorn listens (services/wait_page.py)."""
import json
import socket
import time
import urllib.error
import urllib.request

import pytest

import docker_entrypoint
from services import wait_page


@pytest.fixture
def address():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return f'127.0.0.1:{s.getsockname()[1]}'


def _get(address, path, tries=50, **kw):
    for _ in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(f'http://{address}{path}', **kw), timeout=5)
        except urllib.error.HTTPError as e:
            r = e
        except urllib.error.URLError:
            time.sleep(0.05)
            continue
        with r:
            return r.status, r.headers, r.read().decode()
    raise AssertionError('nothing answered')


def test_every_page_says_how_far_it_is_and_the_address_is_free_after(address):
    with wait_page.WaitPage(address, after=0):
        wait_page.tell('Recordings', 30, 120)
        status, headers, text = _get(address, '/activities?page=2')
        assert status == 503 and headers['X-Headwind-Update'] == '1' and headers['Cache-Control'] == 'no-store' and headers['Retry-After']
        assert 'Recordings: 25%.' in text and 'width:25%' in text and '<script>' not in text
        assert _get(address, '/login', method='POST', data=b'username=sam')[0] == 503
        status, _, text = _get(address, '/api/v1/ping')
        assert status == 503 and json.loads(text)['error']
        assert json.loads(_get(address, '/update-status')[2])['pct'] == 25
        assert _get(address, '/static/js/wait.js')[0] == 200
        assert _get(address, '/static/../config.py')[0] == 503                  # three files only, never a path
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('127.0.0.1', int(address.rpartition(':')[2])))


def test_a_quick_update_shows_none(address):
    with wait_page.WaitPage(address, after=30) as w:
        with pytest.raises(AssertionError):
            _get(address, '/', tries=3)
    assert not w._thread.is_alive()


@pytest.mark.parametrize('bad', [None, 'unix:/tmp/headwind.sock', '5001', '256.0.0.1:80'])
def test_an_address_it_cant_have_never_stops_the_update(bad):
    with wait_page.WaitPage(bad, after=0):
        time.sleep(0.05)


def test_the_entrypoint_passes_gunicorns_address_on():
    assert docker_entrypoint.bind_address(['gunicorn', '--threads', '8', '--bind', '0.0.0.0:5001', 'app:create_app()']) == ['0.0.0.0:5001']
    assert docker_entrypoint.bind_address(['gunicorn', '--bind=0.0.0.0:80']) == ['0.0.0.0:80']
    assert docker_entrypoint.bind_address(['gunicorn', 'app:create_app()']) == []
