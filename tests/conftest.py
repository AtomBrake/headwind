import os

import pytest

from services import tz
from tests.shared_setup import _made_once, pytest_configure  # noqa: F401  (a fixture and a hook: pytest finds them here)

# Warn about text opened without encoding= (pytest.ini turns that into an error). Python reads this only as it starts, so setting it here
# reaches the -n auto workers, not this process: for a run without -n, set it in the environment (CI does).
os.environ.setdefault('PYTHONWARNDEFAULTENCODING', '1')


@pytest.fixture(autouse=True)
def _home_zone(monkeypatch):
    """The tests were written for Europe/London (BST cases and all): make that the server's zone, whatever the machine running them uses."""
    monkeypatch.setenv('TZ', 'Europe/London')
    tz.forget()
    yield
    tz.forget()


@pytest.fixture(autouse=True)
def _signed_in_by_the_cookie(request, monkeypatch):
    """Most tests sign in by putting logged_in and av in the cookie. That counts as a session whose password was typed a moment ago, without a
    WebSession row (services/sessions.py). A test marked real_sessions gets the real rule: no row, no session."""
    if request.node.get_closest_marker('real_sessions'):
        return
    import time

    from flask import session

    from services import sessions
    real = sessions._row

    def row(db):
        if session.get('logged_in') and not session.get('sid'):
            now = time.time()
            return {'id': 0, 'createdAt': now, 'lastSeenAt': now, 'confirmedAt': now}
        return real(db)
    monkeypatch.setattr(sessions, '_row', row)


@pytest.fixture(autouse=True)
def _no_wrong_tokens_counted():
    """The limit on wrong tokens (services/token_limit.py) is kept in the process, so each test starts at none."""
    yield
    import sys
    token_limit = sys.modules.get('services.token_limit')
    if token_limit:
        token_limit._limiter = type(token_limit._limiter)(limit=30, window=60)


@pytest.fixture
def backup_zip(monkeypatch):
    """backup_zip(client, secrets=False) -> the download's response: Make backup on Settings, with the job the worker would run run there and then
    (services/downloads.py)."""
    from services import jobs

    def make(client, secrets=False):
        assert client.post('/settings/backup/export', data={'secrets': '1'} if secrets else {}).status_code == 302
        jobs.run_queued(client.application)
        status = client.get('/settings/backup/status').get_json()
        assert status['state'] == 'ready', status
        return client.get(status['url'])
    return make


@pytest.fixture(autouse=True)
def _no_friend_sync_left_running():
    """A test that starts a friend sync with threads stubbed out (Sync, Add) leaves the friend marked as syncing: free it for the next test."""
    yield
    import sys
    friends = sys.modules.get('routes.friends')
    if friends:
        friends._syncing.clear()


@pytest.fixture(autouse=True)
def _no_broker_reads(monkeypatch):
    """The MQTT prefix's reads from the broker (services/mqtt_prefix.survey: who uses a prefix) find nothing, so no test waits on a broker host
    that isn't there. tests/test_mqtt_prefix.py puts the real one back, against a broker of its own."""
    from services import mqtt_prefix
    monkeypatch.setattr(mqtt_prefix, 'survey', lambda *a, **kw: mqtt_prefix.Survey(None, {}))
