"""The page of one effort on a segment (static/js/segment_effort.js): the app runs on a throwaway database with made-up activities, and
tests/browser/segment_effort.py points at its charts and selects its parts in a real browser, with a Python that has Playwright and Chromium.
With none (CI, most installs) it skips."""
import json
import math
import os
import subprocess
import threading
from pathlib import Path

import pytest

import database
from services import segments as S
from services import streams as _streams
from tests.test_race_picker_browser import _python_with_playwright
from tests.test_segment_matching_fixes import at

DRIVER = Path(__file__).parent / 'browser' / 'segment_effort.py'
LENGTH = 1500                       # metres of the segment, from 200 m into each track


def _place(m):
    """A winding lane: the point m metres along (about)."""
    return at(m * 0.9, 120 * math.sin(m / 260) + 40 * math.sin(m / 90))


def _ride(speed, stop_at=None, stop_s=0, hr=150, private=None):
    """Streams of one way along the lane at speed(m) m/s. stop_at, stop_s: a stop. private: a stretch whose points a friend's Headwind left out."""
    ll, tm, hrs, power, dist, m, t = [], [], [], [], [], 0.0, 0
    while m < 1900:
        if not private or not private[0] < m < private[1]:
            ll.append(_place(m)), tm.append(t), dist.append(round(m, 1))
            hrs.append(round(hr + 12 * math.sin(m / 300))), power.append(round(190 + 60 * math.sin(m / 70)))
        if stop_at and m >= stop_at:
            for _ in range(stop_s):
                t += 1
                ll.append(ll[-1]), tm.append(t), dist.append(dist[-1]), hrs.append(max(95, hrs[-1] - 1)), power.append(0)
            stop_at = None
        m, t = m + speed(m), t + 1
    return {'time': {'data': tm}, 'latlng': {'data': ll}, 'distance': {'data': dist}, 'heartrate': {'data': hrs}, 'watts': {'data': power}}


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
    with monkeypatch.context() as m:                       # the app's own background threads stay off; the server's below is real
        m.setattr(app_module.threading, 'Thread', _NoThread)
        a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("UPDATE Settings SET units='metric' WHERE id=1")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam <b>', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam <b>', 'https://sam.example', 'x', 2)")
        for sid, name, sport in ((1, 'Winding Lane', 'ride'), (2, 'Lane on foot', 'foot')):
            d.execute('INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport) '
                      'VALUES (?,?,?,?,?,?,?,20,?,?)', [sid, name, *_place(200), *_place(200 + LENGTH), LENGTH,
                                                        json.dumps([_place(200 + i * 10) for i in range(LENGTH // 10 + 1)]), sport])
        for aid, name, sport, rider, day, st in (
                ('today', 'Evening loop', 'Ride', 1, '2026-10-08', _ride(lambda m: 9 - 3 * (m > 1200), stop_at=900, stop_s=45, hr=152)),
                ('pr', 'Club ride', 'Ride', 1, '2026-09-20', _ride(lambda m: 7.5 + math.sin(m / 200), hr=158)),
                ('sams', 'Out with the dog', 'Ride', 2, '2026-10-01', _ride(lambda m: 6.5, hr=140, private=(1150, 1400))),
                ('run', 'Lunch run', 'Run', 1, '2026-10-02', _ride(lambda m: 3.2 + 0.4 * math.sin(m / 150), stop_at=700, stop_s=20)),
                ('run2', 'Easy run', 'Run', 1, '2026-10-06', _ride(lambda m: 2.9))):
            d.execute('INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData) '
                      "VALUES (?,?,?,?,?,?,?,1900,300,300,'{}')", [aid, name, sport, sport, rider, day + 'T17:00:00', day + 'T17:00:00'])
            _streams.save(d, aid, json.dumps(st))
        S.scan_all_activities(d)
        d.commit()
        ids = {r[0]: r[1] for r in d.execute('SELECT activityId, id FROM SegmentEffort')}
        assert set(ids) == {'today', 'pr', 'sams', 'run', 'run2'}
        av = credentials.auth_version()
    cookie = f"{a.config['SESSION_COOKIE_NAME']}={a.session_interface.get_signing_serializer(a).dumps({'logged_in': True, 'av': av})}"
    srv = make_server('127.0.0.1', 0, a, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield pw, f'http://127.0.0.1:{srv.server_port}', cookie, ids
    srv.shutdown()


def test_the_charts_the_map_and_the_choice_of_effort(server, tmp_path):
    pw, base, cookie, ids = server
    shots = os.environ.get('HEADWIND_SHOTS')                   # a folder to keep the screenshots in, to look at
    r = subprocess.run([pw, '-I', str(DRIVER), base, cookie, json.dumps(ids)] + ([shots] if shots else []), capture_output=True, encoding='utf-8',
                       timeout=180, cwd=str(tmp_path))
    if r.returncode == 77:
        pytest.skip('Chromium cannot be started')
    assert r.returncode == 0, r.stdout + r.stderr
