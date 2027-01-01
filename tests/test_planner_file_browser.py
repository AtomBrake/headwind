"""A route from a GPX file in the route planner, in a real browser (tests/browser/planner_file.py drives it): its climb, and what follows roads and
paths when it is edited as a copy. The whole app on a throwaway database, with a pretend BRouter and pretend heights. With no Playwright it skips."""
import os
import subprocess
import threading
from pathlib import Path

import pytest

from services import credentials, elevation, jobs
from tests.test_planned_routes import app      # noqa: F401  (fixture)
from tests.test_race_picker_browser import _python_with_playwright
from tests.test_route_planner import brouter   # noqa: F401  (fixture)

_Thread = threading.Thread                  # the app fixture puts one that does nothing in its place
DRIVER = Path(__file__).parent / 'browser' / 'planner_file.py'


def test_a_file_in_the_planner(app, brouter, monkeypatch, tmp_path):      # noqa: F811
    pw = _python_with_playwright()
    if not pw:
        pytest.skip('no Python with Playwright (set HEADWIND_PLAYWRIGHT_PYTHON)')
    from werkzeug.serving import make_server
    monkeypatch.setattr(threading, 'Thread', _Thread)
    monkeypatch.setattr(elevation, 'fetch_elevation_m', lambda points, **kw: [100 + (p['lat'] - 53.36) / 0.0003 for p in points])
    monkeypatch.setattr(credentials, 'must_change', lambda: False)
    with app.app_context():
        from database import get_db
        db = get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute("UPDATE Settings SET units='metric'")
        db.commit()
        av = credentials.auth_version()
    cookie = f"{app.config['SESSION_COOKIE_NAME']}={app.session_interface.get_signing_serializer(app).dumps({'logged_in': True, 'av': av})}"
    srv = make_server('127.0.0.1', 0, app, threaded=True)
    stop = threading.Event()

    def work():
        while not stop.wait(0.2):
            jobs.run_queued(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=work, daemon=True).start()
    try:
        shots = os.environ.get('HEADWIND_SHOTS')                   # a folder to keep the screenshots in, to look at
        r = subprocess.run([pw, '-I', str(DRIVER), f'http://127.0.0.1:{srv.server_port}', cookie] + ([shots] if shots else []),
                           capture_output=True, encoding='utf-8', timeout=120, cwd=str(tmp_path))
    finally:
        stop.set()
        srv.shutdown()
    if r.returncode == 77:
        pytest.skip('Chromium cannot be started')
    assert r.returncode == 0, r.stdout + r.stderr
