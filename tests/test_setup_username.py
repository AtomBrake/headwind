"""The setup wizard's step 1 replaces the first login's admin with the athlete's own username, made from their name unless they change it,
and the generated password with their own; existing logins carry on. Disposable temp files only."""
import json
import re

import pytest

import database
from services import credentials
from tests.test_restore_and_credentials import _flashes, app_client, creds   # noqa: F401  (fixtures)


@pytest.mark.parametrize('name, username', [
    ('Alex', 'alex'), ("Zoë O'Brien", 'zoeobrien'), ('Mary-Jane Smith', 'mary-janesmith'), ('  José  ', 'jose'),
    ('İsmail', 'ismail'), ('Anne_Marie.', 'anne_marie'), ('李明', '李明'), ('राम', 'राम'),
    ('😀🚴', ''), ('...', ''), ('', ''), (None, ''),
])
def test_username_from_name(name, username):
    assert credentials.username_from_name(name) == username


def test_clean_username_is_the_settings_rule():
    assert credentials.clean_username('  Rob Smith ') == 'Rob Smith' and credentials.clean_username('   ') == '' \
        and credentials.clean_username(None) == ''


def _riders(a):
    with a.app_context():
        return [r[0] for r in database.query_db('SELECT name FROM Rider')]


def test_the_first_login_is_admin_and_step_1_offers_a_username(app_client):
    a, c, env = app_client
    assert credentials.admin_login().username == 'admin' and credentials.admin_login().generated
    page = c.get('/setup').get_data(as_text=True)
    field = re.search(r'<input type="text" name="username"[^>]*>', page, re.S).group(0)
    assert 'autocomplete="username"' in field and 'value=""' in field and 'required' in field    # setup.js fills it from the name
    assert 'You signed in as <strong style="color:var(--text);">admin</strong>' in page


def test_the_generated_password_cant_be_kept(app_client):
    """The console showed it, so it's for the first sign-in only."""
    a, c, env = app_client
    pw = credentials.generated_password()
    r = c.post('/setup', data={'riders[]': 'Alex', 'username': 'alex', 'newPassword': '', 'confirmPassword': ''})
    assert r.status_code == 200 and 'Choose your own password.' in r.get_data(as_text=True) and _riders(a) == []
    r = c.post('/setup', data={'riders[]': 'Alex', 'username': 'alex', 'newPassword': 'my-own-password', 'confirmPassword': 'my-own-password'})
    assert r.headers['Location'].endswith('/setup?step=2')
    login = credentials.admin_login()
    assert login.username == 'alex' and not login.generated and credentials.check('alex', 'my-own-password')
    assert not credentials.check('alex', pw) and credentials.generated_password() is None
    step2 = c.get('/setup?step=2')
    assert step2.status_code == 200                            # this session stays signed in
    text = step2.get_data(as_text=True)
    assert 'Your username is now alex' in text and 'saved your login as admin, change it there' in text


def test_the_username_and_password_are_saved_together(app_client):
    a, c, env = app_client
    c.post('/setup', data={'riders[]': 'Alex', 'username': '  Sam  ', 'newPassword': 'my-own-password', 'confirmPassword': 'my-own-password'})
    assert credentials.check('Sam', 'my-own-password') and not credentials.admin_login().generated
    assert c.get('/setup?step=2').status_code == 200


def test_a_blank_or_missing_username_is_made_from_the_name(app_client):
    a, c, env = app_client
    c.post('/setup', data={'riders[]': "Zoë O'Brien", 'newPassword': 'my-own-password', 'confirmPassword': 'my-own-password'})
    assert credentials.admin_login().username == 'zoeobrien' and _riders(a) == ["Zoë O'Brien"]


def test_a_name_that_leaves_no_username_asks_for_one(app_client):
    a, c, env = app_client
    pw = credentials.generated_password()
    r = c.post('/setup', data={'riders[]': '🚴🚴', 'username': ' ', 'newPassword': 'my-own-password', 'confirmPassword': 'my-own-password'})
    assert r.status_code == 200 and 'Choose a username' in r.get_data(as_text=True)
    assert 'value="🚴🚴"' in r.get_data(as_text=True)          # what they typed comes back
    assert _riders(a) == [] and credentials.check('admin', pw)                         # nothing half-done
    r = c.post('/setup', data={'riders[]': '🚴🚴', 'username': 'cyclist', 'newPassword': 'my-own-password', 'confirmPassword': 'my-own-password'})
    assert r.headers['Location'].endswith('/setup?step=2') and credentials.check('cyclist', 'my-own-password')


def test_a_password_problem_changes_neither(app_client):
    a, c, env = app_client
    pw = credentials.generated_password()
    r = c.post('/setup', data={'riders[]': 'Alex', 'username': 'alex', 'newPassword': 'my-own-password', 'confirmPassword': 'another-one'})
    text = r.get_data(as_text=True)
    assert 'The passwords do not match.' in text and 'name="username"' in text and 'value="alex"' in text
    assert credentials.check('admin', pw) and _riders(a) == []


def test_a_username_that_cant_be_saved_says_so(app_client, monkeypatch):
    a, c, env = app_client
    pw = credentials.generated_password()

    def refuse(*a, **kw):
        raise OSError('read-only')
    with monkeypatch.context() as m:
        m.setattr(credentials, 'save_login', refuse)
        r = c.post('/setup', data={'riders[]': 'Alex', 'username': 'alex', 'newPassword': 'my-own-password', 'confirmPassword': 'my-own-password'})
    assert 'Headwind could not save your login' in r.get_data(as_text=True) and _riders(a) == []
    assert credentials.check('admin', pw)


def test_the_operators_own_username_is_kept(app_client, monkeypatch, tmp_path):
    """APP_USERNAME and APP_PASSWORD from .env: the field starts with that username, and keeping it writes no login file."""
    a, c, env = app_client
    monkeypatch.setenv('APP_USERNAME', 'rob')
    monkeypatch.setenv('APP_PASSWORD', 'a-real-env-password')
    with c.session_transaction() as s:
        s['av'] = credentials.auth_version()
    page = c.get('/setup').get_data(as_text=True)
    assert 'value="rob"' in page and 'name="newPassword"' not in page
    before = (tmp_path / '.admin_login').read_text(encoding='utf-8')
    r = c.post('/setup', data={'riders[]': 'Robin', 'username': 'rob'})
    assert r.headers['Location'].endswith('/setup?step=2')
    assert (tmp_path / '.admin_login').read_text(encoding='utf-8') == before    # still the environment's login
    assert credentials.admin_login().env_password == 'a-real-env-password' and credentials.check('rob', 'a-real-env-password')
    assert 'Your username is now' not in c.get('/setup?step=2').get_data(as_text=True)


def test_a_username_chosen_in_the_wizard_survives_compose_resupplying_admin(creds, tmp_path):
    """The login saved with APP_USERNAME unset keeps winning under docker-compose.yml's APP_USERNAME=admin, and the other way round."""
    credentials.admin_login()                                  # first start: admin and a generated password
    pw = credentials.generated_password()
    credentials.save_login('alex', None)
    for user in ('admin', '', '  ', None):
        if user is None:
            creds.delenv('APP_USERNAME', raising=False)
        else:
            creds.setenv('APP_USERNAME', user)
        creds.setattr(credentials, '_sig_checked', None)
        assert credentials.check('alex', pw) and credentials.admin_login().username == 'alex'
    saved = json.loads((tmp_path / '.admin_login').read_text(encoding='utf-8'))
    assert saved['username'] == 'alex' and saved['generated'] is True


def test_an_existing_admin_login_is_untouched(creds, tmp_path):
    """An install from before the wizard asked: nothing renames its admin login."""
    creds.setenv('APP_USERNAME', 'admin')
    credentials.admin_login()
    pw = credentials.generated_password()
    credentials.save_login(None, 'chosen-in-settings')
    creds.delenv('APP_USERNAME')
    creds.setattr(credentials, '_sig_checked', None)
    assert credentials.check('admin', 'chosen-in-settings') and not credentials.check('admin', pw)
