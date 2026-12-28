"""Signing in, staying signed in and the password again (services/sessions.py, totp.py, signin_limit.py, credentials.py, csrf.py, cookies.py).
Full app, throwaway DB, real sessions."""
import re
import time

import pytest

import app as app_module
import config
import database
from services import credentials, sessions, signin_limit, totp

pytestmark = pytest.mark.real_sessions
PW = 'the-right-password'


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    for name in ('_unsaved', '_generated', '_av', '_sig_checked'):
        monkeypatch.setattr(credentials, name, None)
    monkeypatch.setenv('APP_USERNAME', 'alex')
    monkeypatch.setenv('APP_PASSWORD', PW)
    a = app_module.create_app()
    with a.app_context():
        database.get_db().execute("INSERT INTO Rider (name, isDefault) VALUES ('Alex', 1)")
        database.get_db().commit()
    return a


def _in(app, password=PW, https=False, agent=None, **kw):
    c = app.test_client()
    r = c.post('/login', data={'username': 'alex', 'password': password}, base_url='https://localhost' if https else 'http://localhost',
               headers={'User-Agent': agent} if agent else {}, **kw)
    assert r.status_code == 302, r.get_data(as_text=True)
    return c


def _is_in(c):
    return c.get('/settings/address').status_code == 200


def _sql(app, sql, *args):
    with app.app_context():
        db = database.get_db()
        rows = [tuple(r) for r in db.execute(sql, args)]
        db.commit()
        return rows


def _stale(app):
    """The password was typed a while ago."""
    _sql(app, 'UPDATE WebSession SET confirmedAt = confirmedAt - ?', sessions.FRESH_S + 1)


def _cookie(c, name=None):
    return next(k for k in c._cookies.values() if k.key.endswith(name or c.application.config['SESSION_COOKIE_NAME']) and 'known' not in k.key)


# ── Sessions ──

def test_a_copy_of_the_cookie_is_worth_nothing_after_signing_out(app):
    c = _in(app)
    copy = _cookie(c).value
    thief = app.test_client()
    thief.set_cookie(app.config['SESSION_COOKIE_NAME'], copy)
    assert _is_in(c) and _is_in(thief)
    r = c.post('/logout')
    assert r.headers['Location'].endswith('/login') and r.headers['Clear-Site-Data'] == '"cache"'
    assert not _is_in(c) and not _is_in(thief)


def test_opening_the_address_signs_nobody_out(app):
    c = _in(app)
    assert c.get('/logout').headers['Location'].endswith('/dashboard') and _is_in(c)


def test_a_cookie_with_no_session_is_signed_out(app):
    c = app.test_client()
    with app.app_context():
        av = credentials.auth_version()
    with c.session_transaction() as s:
        s['logged_in'], s['av'] = True, av                          # as a cookie from before sessions were kept
    assert not _is_in(c)


@pytest.mark.parametrize('col, days, still', [('lastSeenAt', sessions.IDLE_DAYS - 1, True), ('lastSeenAt', sessions.IDLE_DAYS + 1, False),
                                              ('createdAt', sessions.MAX_DAYS - 1, True), ('createdAt', sessions.MAX_DAYS + 1, False)])
def test_a_session_ends_unused_and_in_any_case(app, col, days, still):
    c = _in(app)
    _sql(app, f'UPDATE WebSession SET {col} = {col} - ?', days * 86400)
    assert _is_in(c) is still


def test_the_id_is_new_at_each_sign_in_and_only_its_hash_is_kept(app):
    a, b = _in(app), _in(app)
    ids = []
    for c in (a, b):
        with c.session_transaction() as s:
            ids.append(s['sid'])
    kept = [r[0] for r in _sql(app, 'SELECT idHash FROM WebSession')]
    assert ids[0] != ids[1] and len(kept) == 2 and not set(ids) & set(kept)


def test_settings_lists_the_browsers_and_signs_them_out(app):
    here = _in(app, agent='Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605 Version/19.0 Mobile Safari/604.1')
    other = _in(app, agent='Mozilla/5.0 (Windows NT 10.0) Gecko/20100101 Firefox/140.0')
    third = _in(app)
    page = here.get('/settings/address').get_data(as_text=True)
    assert 'Safari on iPhone' in page and 'Firefox on Windows' in page and page.count('(this browser)') == 1
    other_id = _sql(app, "SELECT id FROM WebSession WHERE agent LIKE '%Firefox%'")[0][0]
    here.post('/settings/sessions/end', data={'id': other_id})
    assert _is_in(here) and not _is_in(other) and _is_in(third)
    _stale(app)
    here.post('/settings/sessions/end')                            # without the password: nothing happens
    assert _is_in(third)
    here.post('/settings/sessions/end', data={'password': PW})
    assert _is_in(here) and not _is_in(third)


def test_a_new_password_signs_out_the_others(app):
    here, other = _in(app), _in(app)
    here.post('/settings/password', data={'currentPassword': PW, 'newPassword': 'plover-kettle-91', 'confirmPassword': 'plover-kettle-91'})
    assert _is_in(here) and not _is_in(other)
    assert _sql(app, 'SELECT COUNT(*) FROM WebSession') == [(1,)]


def test_a_restore_keeps_this_servers_sessions(app, tmp_path):
    c = _in(app)
    import shutil
    staged = str(tmp_path / 'staged.db')
    _sql(app, 'PRAGMA wal_checkpoint(TRUNCATE)')
    shutil.copy(app.config['DATABASE'], staged)
    c.post('/logout')
    now = _in(app)
    sessions.carry_over(app.config['DATABASE'], staged)
    app.config['DATABASE'] = staged
    assert _is_in(now) and len(_sql(app, 'SELECT id FROM WebSession')) == 1


# ── The second step ──

def _turn_on(app, c):
    page = c.post('/settings/second-step/start', data={'password': PW}).get_data(as_text=True)
    secret = re.search(r'<code[^>]*>([A-Z2-7]{32})</code>', page).group(1)
    assert credentials.second_step() == (None, ())                  # nothing is on before a code proves it
    page = c.post('/settings/second-step/confirm', data={'code': _code(secret)}).get_data(as_text=True)
    codes = re.findall(r'>([a-z2-9]{5}-[a-z2-9]{5})<', page)
    assert len(codes) == totp.RECOVERY
    return secret, codes


def _code(secret, off=0):
    return totp.code_at(secret, int(time.time() // totp.STEP_S) + off)


def _forget_used(app):
    _sql(app, 'DELETE FROM UsedCode')


def test_codes_are_as_the_standard_says():
    """RFC 6238, appendix B (SHA-1), the last six digits."""
    import base64
    secret = base64.b32encode(b'12345678901234567890').decode()
    for at, code in ((59, '287082'), (1111111109, '081804'), (1234567890, '005924'), (20000000000, '353130')):
        assert totp.code_at(secret, at // 30) == code and totp.matching_step(secret, code[:3] + ' ' + code[3:], at) == at // 30
    assert totp.matching_step(secret, '287082', 59 + 90) is None and totp.matching_step(secret, '', 59) is None
    assert totp.matching_step(secret, '２８７０８２', 59) is None        # digits of another script


def test_the_second_step_asks_for_a_code_and_takes_it_once(app):
    c = _in(app)
    other = _in(app)
    secret, _ = _turn_on(app, c)
    assert _is_in(c) and not _is_in(other)                          # the others sign in again, with a code
    _forget_used(app)
    new = app.test_client()
    page = new.post('/login', data={'username': 'alex', 'password': PW})
    assert page.status_code == 200 and 'name="code"' in page.get_data(as_text=True) and not _is_in(new)
    code = _code(secret)
    assert new.post('/login', data={'code': '000000' if code != '000000' else '111111'}).status_code == 200 and not _is_in(new)
    assert new.post('/login', data={'code': code}).status_code == 302 and _is_in(new)
    again = app.test_client()
    again.post('/login', data={'username': 'alex', 'password': PW})
    assert again.post('/login', data={'code': code}).status_code == 200 and not _is_in(again)      # the same code, a moment later


def test_a_code_without_the_password_is_nothing(app):
    secret, codes = _turn_on(app, _in(app))
    _forget_used(app)
    new = app.test_client()
    for code in (_code(secret), codes[0]):
        new.post('/login', data={'code': code})
        assert not _is_in(new)


def test_the_code_step_runs_out(app, monkeypatch):
    secret, _ = _turn_on(app, _in(app))
    _forget_used(app)
    new = app.test_client()
    new.post('/login', data={'username': 'alex', 'password': PW})
    now = time.time()
    monkeypatch.setattr('routes.login.time.time', lambda: now + 301)
    r = new.post('/login', data={'code': totp.code_at(secret, int((now + 301) // 30))})
    assert r.status_code == 200 and 'That took too long' in r.get_data(as_text=True)


def test_a_recovery_code_works_once(app):
    _, codes = _turn_on(app, _in(app))
    for typed, works in ((codes[0].upper().replace('-', ' '), True), (codes[0], False), (codes[1], True)):
        new = app.test_client()
        new.post('/login', data={'username': 'alex', 'password': PW})
        new.post('/login', data={'code': typed})
        assert _is_in(new) is works, typed
    assert len(credentials.admin_login().recovery) == totp.RECOVERY - 2


def test_ten_wrong_codes_close_the_second_step(app):
    secret, _ = _turn_on(app, _in(app))
    _forget_used(app)
    new = app.test_client()
    new.post('/login', data={'username': 'alex', 'password': PW})
    for _ in range(signin_limit.MAX_CODE_FAILS):
        assert new.post('/login', data={'code': 'nonsense'}).status_code == 200
    assert new.post('/login', data={'code': _code(secret)}).status_code == 429 and not _is_in(new)


def test_the_secret_is_encrypted_and_a_new_environment_password_resets_it(app, tmp_path, monkeypatch):
    secret, codes = _turn_on(app, _in(app))
    kept = (tmp_path / '.admin_login').read_text(encoding='utf-8')
    assert secret not in kept and codes[0] not in kept and codes[0].replace('-', '') not in kept
    monkeypatch.setenv('APP_PASSWORD', 'a-way-back-in-7')
    assert credentials.second_step() == (None, ())
    c = app.test_client()
    assert c.post('/login', data={'username': 'alex', 'password': 'a-way-back-in-7'}).status_code == 302 and _is_in(c)


def test_turning_it_off_needs_the_password(app):
    c = _in(app)
    _turn_on(app, c)
    _stale(app)
    c.post('/settings/second-step/off')
    assert credentials.admin_login().totp
    c.post('/settings/second-step/off', data={'password': 'wrong'})
    assert credentials.admin_login().totp
    c.post('/settings/second-step/off', data={'password': PW})
    assert credentials.second_step() == (None, ())


# ── Passwords ──

@pytest.mark.parametrize('password, says', [
    ('short', 'at least 10'), ('x' * 257, 'at most 256'), ('1234567890', 'Many people use'), ('Password123', 'Many people use'),
    ('headwind2026', 'easy to guess'), ('alexander1234', 'easy to guess'), ('plover-kettle-91', None), ('         spaces are fine', None)])
def test_what_a_new_password_may_be(password, says):
    problem = credentials.password_problem(password, 'alexander')
    assert (problem is None) if says is None else says in problem


def test_the_generated_password_has_to_go_first(app, monkeypatch):
    monkeypatch.setenv('APP_PASSWORD', '')
    with app.app_context():
        credentials.admin_login()
    pw = credentials.generated_password()
    c = app.test_client()
    assert c.post('/login', data={'username': 'alex', 'password': pw}).status_code == 302
    html = {'Accept': 'text/html'}
    assert c.get('/dashboard', headers=html).headers['Location'].endswith('/settings/address#login')
    assert c.get('/settings/address', headers=html).status_code == 200
    c.post('/settings/password', data={'currentPassword': pw, 'newPassword': 'plover-kettle-91', 'confirmPassword': 'plover-kettle-91'})
    assert c.get('/dashboard', headers=html).status_code == 200


def test_the_password_again_for_what_gives_lasting_access(app):
    c = _in(app)
    _sql(app, "UPDATE Settings SET externalUrl='https://headwind.example.com'")
    for url in ('/phones/new', '/settings/backup/tokens'):
        path = url if url != '/phones/new' else next(r.rule for r in app.url_map.iter_rules() if r.endpoint == 'phones.create')

        def ask(**body):
            return c.post(path, json=body) if 'phones' in path else c.post(path, data=body)
        assert ask(name='x').status_code == 200, path               # typed a moment ago, at the sign-in
        _stale(app)
        r = ask(name='x')
        assert r.status_code == 403 and r.get_json()['need_password'] is True
        assert ask(name='x', password='wrong').status_code == 403
        assert ask(name='x', password=PW).status_code == 200
        assert ask(name='x').status_code == 200                      # and good for a while


def test_a_backup_with_the_key_needs_the_password(app):
    c = _in(app)
    _stale(app)
    queued = "SELECT COUNT(*) FROM Job WHERE kind='download:backup'"
    c.post('/settings/backup/export', data={'secrets': '1'})
    assert _sql(app, queued) == [(0,)]
    c.post('/settings/backup/export', data={'secrets': '1', 'password': PW})
    assert _sql(app, queued) == [(1,)]


def test_wrong_passwords_inside_count_as_sign_ins(app):
    c = _in(app)
    _stale(app)
    for _ in range(signin_limit.MAX_FAILS):
        c.post('/settings/second-step/off', data={'password': 'wrong'})
    c.post('/settings/password', data={'currentPassword': PW, 'newPassword': 'plover-kettle-91', 'confirmPassword': 'plover-kettle-91'})
    assert credentials.check('alex', PW)                              # locked, the right one too


def test_a_stranger_cant_keep_the_owner_out(app):
    """The limit over all addresses closes sign-in for browsers that never signed in, and not for one that did."""
    owner = _in(app)
    owner.post('/logout')
    for i in range(signin_limit.MAX_ALL_FAILS):
        app.test_client().post('/login', data={'username': 'alex', 'password': 'wrong'}, headers={'X-Forwarded-For': f'198.51.100.{i}'},
                               environ_base={'REMOTE_ADDR': '172.17.0.1'})
    data = {'username': 'alex', 'password': PW}
    assert app.test_client().post('/login', data=data).status_code == 429
    forged = app.test_client()
    forged.set_cookie('known_' + app.config['SESSION_COOKIE_NAME'], 'abc.' + '0' * 64)
    assert forged.post('/login', data=data).status_code == 429
    assert owner.post('/login', data=data).status_code == 302


# ── Requests, cookies and caches ──

@pytest.mark.parametrize('headers, ok', [
    ({}, True), ({'Sec-Fetch-Site': 'same-origin', 'Origin': 'http://localhost'}, True), ({'Sec-Fetch-Site': 'none'}, True),
    ({'Sec-Fetch-Site': 'cross-site'}, False), ({'Sec-Fetch-Site': 'same-site'}, False), ({'Origin': 'null'}, False),
    ({'Origin': 'https://other.example'}, False), ({'Origin': 'http://localhost:8123'}, False)])
def test_only_our_own_pages_change_anything(app, headers, ok):
    c = _in(app)
    assert (c.post('/settings/display', data={'card': 'x'}, headers=headers).status_code != 403) is ok
    new = app.test_client()
    assert (new.post('/login', data={'username': 'alex', 'password': PW}, headers=headers).status_code == 302) is ok
    c.post('/logout', headers=headers)
    assert _is_in(c) is not ok


def test_cookies_over_https_and_over_http(app):
    for https in (True, False):
        c = app.test_client()
        r = c.post('/login', data={'username': 'alex', 'password': PW}, base_url='https://localhost' if https else 'http://localhost')
        set_ = r.headers.getlist('Set-Cookie')
        assert len(set_) == 2
        for cookie in set_:
            assert 'HttpOnly' in cookie and 'Path=/' in cookie and 'Domain' not in cookie and 'SameSite' in cookie
            assert cookie.startswith('__Host-') is https and ('Secure' in cookie) is https
        assert c.get('/settings/address', base_url='https://localhost' if https else 'http://localhost').status_code == 200


def test_pages_stay_out_of_caches(app):
    c = _in(app)
    for path in ('/dashboard', '/settings/', '/api/v1/ping'):
        assert 'no-store' in c.get(path).headers['Cache-Control'], path
    assert 'no-store' in app.test_client().get('/login').headers['Cache-Control']
    assert 'no-store' not in c.get('/static/css/style.css').headers.get('Cache-Control', '')


def test_the_log_says_who_got_in_and_never_the_password(app, caplog):
    caplog.set_level('INFO')
    c = _in(app)
    app.test_client().post('/login', data={'username': 'alex', 'password': 'not-this-one'})
    c.post('/logout')
    said = [r.getMessage() for r in caplog.records if r.name == 'headwind.security']
    assert [s.split(' from')[0] for s in said] == ['Security: signed in', 'Security: sign-in failed', 'Security: signed out']
    assert PW not in caplog.text and 'not-this-one' not in caplog.text


def test_wrong_tokens_are_limited(app):
    c = app.test_client()
    got = [c.get('/api/v1/ping', headers={'Authorization': 'Bearer hwd_wrong'}).status_code for _ in range(31)]
    assert got == [401] * 30 + [429]
