"""The charts of an activity mark the same point together (static/js/chart_link.js): the app runs on a throwaway database with made-up
activities, and tests/browser/chart_link.py points at the charts in a real browser, with a Python that has Playwright and Chromium. With none
(CI, most installs) it skips."""
import json
import math
import os
import subprocess
import threading
from datetime import timedelta
from pathlib import Path

import pytest

import database
from services import duplicates, sensors, together
from tests.test_race_picker_browser import _python_with_playwright
from tests.test_together import START, add, loop_at, row, streams_of

DRIVER = Path(__file__).parent / 'browser' / 'chart_link.py'
SECS = 3600


def _wave(n, middle, by, period):
    return {'data': [round(middle + by * math.sin(i / period)) for i in range(n)]}


def _with_readings(s, hr=140):
    n = len(s['time']['data'])
    s.update(heartrate=_wave(n, hr, 15, 60), watts=_wave(n, 200, 60, 25), cadence=_wave(n, 85, 8, 40),
             altitude=_wave(n, 120, 40, 200), velocity_smooth=_wave(n, 7, 2, 90))
    return s


@pytest.fixture
def server(tmp_path, monkeypatch):
    pw = _python_with_playwright()
    if not pw:
        pytest.skip('no Python with Playwright (set HEADWIND_PLAYWRIGHT_PYTHON)')
    import app as app_module
    import config
    from werkzeug.serving import make_server

    from services import credentials

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(credentials, 'must_change', lambda: False)          # the generated password: no page opens before it is replaced
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'web.db'))
    monkeypatch.setattr(credentials, 'must_change', lambda: False)      # or each page is the one that asks for a new password
    with monkeypatch.context() as m:                       # the app's own background threads stay off; the server's below is real
        m.setattr(app_module.threading, 'Thread', _NoThread)
        a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("UPDATE Settings SET units='metric' WHERE id=1")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 'x', 2)")
        # Outdoors, with a friend, and a phone's sensors for the first half
        add(d, row('outdoor', START, SECS, _with_readings(streams_of(loop_at, SECS))))
        add(d, row('sams', START, SECS, _with_readings(streams_of(loop_at, SECS), hr=120), rider=2))
        together.fill(d)
        ms = sensors._utc_ms(START.strftime('%Y-%m-%dT%H:%M:%SZ'))
        rows = [[ms + s * 1000, 0.4 + s % 10 * 0.05, 1.0, 0.05, 3.0, 1013.0 - s * 0.01, *loop_at(s), 7.0, 50.0] for s in range(0, SECS // 2, 5)]
        res, err = sensors.store(d, 1, {'client_id': 'c1', 'fields': sensors.FIELDS[:10], 'rows': rows, 'mount': 'bars', 'device': 'Phone',
                                        'sensors_only': True})
        assert not err, err
        # Indoors: no track
        inside = _with_readings(streams_of(loop_at, SECS))
        for k in ('latlng', 'distance', 'altitude', 'velocity_smooth'):
            del inside[k]
        r = row('indoor', START + timedelta(days=1), SECS, streams_of(loop_at, SECS), sport='VirtualRide')
        r['streams'] = json.dumps(inside)
        add(d, r)
        # Two recordings of one activity, at different rates
        add(d, row('kept', START + timedelta(days=2), SECS, _with_readings(streams_of(loop_at, SECS))))
        add(d, row('aside', START + timedelta(days=2), SECS, _with_readings(streams_of(loop_at, SECS, every=7), hr=130)))
        duplicates.park(d, 'aside', 'kept', 'Kept the other recording.')
        d.commit()
        av = credentials.auth_version()
    cookie = f"{a.config['SESSION_COOKIE_NAME']}={a.session_interface.get_signing_serializer(a).dumps({'logged_in': True, 'av': av})}"
    srv = make_server('127.0.0.1', 0, a, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield pw, f'http://127.0.0.1:{srv.server_port}', cookie
    srv.shutdown()


def test_pointing_at_one_chart_marks_them_all(server, tmp_path):
    pw, base, cookie = server
    shots = os.environ.get('HEADWIND_SHOTS')                   # a folder to keep the screenshots in, to look at
    r = subprocess.run([pw, '-I', str(DRIVER), base, cookie] + ([shots] if shots else []), capture_output=True, encoding='utf-8',
                       timeout=180, cwd=str(tmp_path))
    if r.returncode == 77:
        pytest.skip('Chromium cannot be started')
    assert r.returncode == 0, r.stdout + r.stderr
