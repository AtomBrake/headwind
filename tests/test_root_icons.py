"""Browsers ask for /favicon.ico and /apple-touch-icon*.png at the site root, before anyone signs in: they get the files in
static/, not a 404 or a redirect to the login page."""
import pathlib

import pytest

import app as app_module
import config

STATIC = pathlib.Path(__file__).resolve().parent.parent / 'static'


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    return app_module.create_app().test_client()


@pytest.mark.parametrize('path, file', [
    ('/favicon.ico', 'favicon.ico'),
    ('/apple-touch-icon.png', 'apple-touch-icon.png'),
    ('/apple-touch-icon-precomposed.png', 'apple-touch-icon.png'),
])
def test_root_icon_served_without_login(client, path, file):
    resp = client.get(path)
    assert resp.status_code == 200
    assert resp.data == (STATIC / file).read_bytes()


def test_other_root_files_still_404(client):
    assert client.get('/apple-touch-icon-120x120.png').status_code in (302, 404)
