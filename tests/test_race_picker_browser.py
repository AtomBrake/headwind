"""The race picker's script in a real browser: the list's search and sorts, Nearest to, and dragging the tray, at desktop and phone widths
(tests/browser/race_picker.py drives it; tests/test_js_syntax.py only parses the script). This starts the whole app on a throwaway database with
three riders' worth of segments and efforts, on a free local port, and runs the driver with a Python that has Playwright and Chromium:
HEADWIND_PLAYWRIGHT_PYTHON, else this one, else python3 on the PATH. With none (CI, most installs) it skips. Nothing leaves the machine: the
driver refuses every request off the test server, and Nominatim is answered here."""
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path

import pytest

import database
from tests.test_segment_race import add_ride, add_segment, at, up

DRIVER = Path(__file__).parent / 'browser' / 'race_picker.py'


def _python_with_playwright():
    seen = set()
    for exe in (os.environ.get('HEADWIND_PLAYWRIGHT_PYTHON'), sys.executable, shutil.which('python3')):
        if not exe or exe in seen:
            continue
        seen.add(exe)
        try:
            r = subprocess.run([exe, '-I', '-c', 'import playwright.sync_api'], capture_output=True, encoding='utf-8', timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0:
            return exe
    return None


@pytest.fixture
def server(tmp_path, monkeypatch):
    """The app on a free local port, signed in as rider Tom with friend Sam invited: (base url, the session cookie as name=value, the segments'
    ids by name)."""
    pw = _python_with_playwright()
    if not pw:
        pytest.skip('no Python with Playwright (set HEADWIND_PLAYWRIGHT_PYTHON)')
    import app as app_module
    import config
    from werkzeug.serving import make_server

    from services import credentials, feed_tokens, place_search

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(credentials, 'must_change', lambda: False)          # the generated password: no page opens before it is replaced
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'web.db'))
    monkeypatch.setattr(credentials, 'must_change', lambda: False)      # or each page is the one that asks for a new password
    with monkeypatch.context() as m:                       # the app's own background threads stay off; the server's below is real
        m.setattr(app_module.threading, 'Thread', _NoThread)
        a = app_module.create_app()
    today = date.today().isoformat()
    with a.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("UPDATE Settings SET units='metric' WHERE id=1")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 'x', 2)")
        d.execute('INSERT INTO FeedToken (name, tokenHash, shareActivities) VALUES (?, ?, 1)', ['Sam', feed_tokens._hash('for-sam')])
        seg = {n: add_segment(d, n, x=x) for n, x in (('Alpha hill', 0), ('Beta lane', 3000), ('Castle climb', 6000),
                                                       ('Dale road', 20000), ('Echo rise', 40000))}
        rides = [('a', 0, '2026-09-20', 1), ('b', 0, '2026-09-25', 1), ('c', 0, '2026-10-01', 1), ('d', 0, '2026-10-05', 2),
                 ('e', 3000, today, 1), ('f', 3000, '2026-10-10', 2)] + [(f'g{i}', 6000, '2026-09-01', 1) for i in range(5)]
        for aid, x, day, rider in rides:
            add_ride(d, aid, day, up(6, x=x), rider=rider)
        track = [[*at(2500, y), 50] for y in range(0, 1601, 100)]
        d.execute("INSERT INTO PlannedRoute (name, waypoints, track, riderId) VALUES ('Beta route', '[]', ?, 1)", [json.dumps(track)])
        d.commit()
        av = credentials.auth_version()
    cookie = f"{a.config['SESSION_COOKIE_NAME']}={a.session_interface.get_signing_serializer(a).dumps({'logged_in': True, 'av': av})}"

    echo = at(40000, 200)

    class _Reply:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return [{'lat': str(echo[0]), 'lon': str(echo[1]), 'display_name': 'Echoville, Somewhere'}]
    monkeypatch.setattr(place_search.requests, 'get', lambda *a, **kw: _Reply())
    monkeypatch.setattr(place_search, 'GAP_S', 0)
    place_search._cache.clear()

    srv = make_server('127.0.0.1', 0, a, threaded=True)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield pw, f'http://127.0.0.1:{srv.server_port}', cookie, seg
    srv.shutdown()


def test_the_race_picker_in_a_browser(server, tmp_path):
    pw, base, cookie, _ = server
    shots = os.environ.get('HEADWIND_SHOTS')                   # a folder to keep the screenshots in, to look at
    r = subprocess.run([pw, '-I', str(DRIVER), base, cookie] + ([shots] if shots else []), capture_output=True, encoding='utf-8',
                       timeout=180, cwd=str(tmp_path))
    if r.returncode == 77:
        pytest.skip(r.stdout.strip() or 'Chromium could not be started')
    assert r.returncode == 0, r.stdout + r.stderr
