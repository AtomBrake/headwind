"""Scan QR code on the Friends page (static/js/friends.js) in a real browser whose camera shows a QR code: tests/browser/friend_scan.py drives it,
with a Python that has Playwright and Chromium. With none (CI, most installs) it skips. Nothing leaves the machine: the driver answers the
probe itself."""
import subprocess
import threading
from pathlib import Path

import pytest
import qrcode

import database
from services import feed_tokens
from tests.test_race_picker_browser import _python_with_playwright

DRIVER = Path(__file__).parent / 'browser' / 'friend_scan.py'


def camera(path, text):
    """A film of a QR code for Chromium's pretend camera: 640 × 480 grey frames in Y4M."""
    qr = qrcode.make(text, box_size=6, border=4).convert('L')
    assert qr.width <= 480
    from PIL import Image
    frame = Image.new('L', (640, 480), 255)
    frame.paste(qr, ((640 - qr.width) // 2, (480 - qr.height) // 2))
    one = b'FRAME\n' + frame.tobytes() + b'\x80' * (320 * 240 * 2)
    path.write_bytes(b'YUV4MPEG2 W640 H480 F10:1 Ip A1:1 C420jpeg\n' + one * 10)
    return str(path)


def test_scan_a_friends_qr_code(tmp_path, monkeypatch):
    pw = _python_with_playwright()
    if not pw:
        pytest.skip('no Python with Playwright (set HEADWIND_PLAYWRIGHT_PYTHON)')
    from werkzeug.serving import make_server

    import app as app_module
    import config
    from services import credentials

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(credentials, 'must_change', lambda: False)          # the generated password: no page opens before it is replaced
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'web.db'))
    monkeypatch.setattr(credentials, 'must_change', lambda: False)      # or each page is the one that asks for a new password
    with monkeypatch.context() as m:
        m.setattr(app_module.threading, 'Thread', _NoThread)
        a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        av = credentials.auth_version()
    cookie = f"{a.config['SESSION_COOKIE_NAME']}={a.session_interface.get_signing_serializer(a).dumps({'logged_in': True, 'av': av})}"
    link = 'headwind://friend?c=' + feed_tokens.CODE_PREFIX + 'eyJ1IjoiaHR0cHM6Ly9hbGljZS5leGFtcGxlIiwiaSI6Imh3ZmlfMDEyMzQ1Njc4OSJ9'
    films = [camera(tmp_path / 'friend.y4m', link), camera(tmp_path / 'other.y4m', 'https://example.com/menu')]
    srv = make_server('127.0.0.1', 0, a, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = subprocess.run([pw, '-I', str(DRIVER), f'http://127.0.0.1:{srv.server_port}', cookie, link, *films],
                           capture_output=True, encoding='utf-8', timeout=180, cwd=str(tmp_path))
    finally:
        srv.shutdown()
    if r.returncode == 77:
        pytest.skip('Chromium cannot be started')
    assert r.returncode == 0, r.stdout + r.stderr
