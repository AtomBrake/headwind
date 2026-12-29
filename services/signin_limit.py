"""The limits on wrong passwords and codes. Each failure is a SignInFail row and not this process's memory: with more than one web process, a
limit kept in each would multiply.

8 failures in 5 minutes from one address lock that address. 30 from all addresses together lock every sign-in, which no header can get
around. So that a stranger can't use that second lock to keep the owner out, a browser that signed in before is counted by itself: it holds a
signed cookie (remember), and has 8 failures of its own whatever the others do. The cookie opens nothing: the password is still needed."""
import hashlib
import hmac
import logging
import secrets
import time

from flask import current_app, request

log = logging.getLogger(__name__)

MAX_FAILS, WINDOW = 8, 300
MAX_ALL_FAILS = 30
MAX_CODE_FAILS, CODE_WINDOW = 10, 3600      # wrong codes at the second step, from everyone: only someone with the password gets that far
MESSAGE = 'Too many attempts. Try again in 5 minutes'
CODE_MESSAGE = 'Too many incorrect codes. Try again in one hour'
_CODE = 'code'                              # SignInFail.ip of a wrong code
KNOWN_DAYS = 365


def _cookie_name():
    from services.cookies import name
    return name('known_' + current_app.config['SESSION_COOKIE_NAME'])


def _sign(nonce):
    """Tied to the login in force, so a new password makes strangers of the browsers that knew the old one."""
    from services import credentials
    key = str(current_app.config['SECRET_KEY']).encode()
    return hmac.new(key, f'known browser\0{nonce}\0{credentials.auth_version()}'.encode(), hashlib.sha256).hexdigest()


def who():
    """Whose failures these are: 'known:<id>' for a browser that signed in before, else the address."""
    nonce, _, mac = (request.cookies.get(_cookie_name()) or '').partition('.')
    if nonce and hmac.compare_digest(mac.encode(), _sign(nonce).encode()):
        return 'known:' + nonce[:40]
    return request.remote_addr or ''


def remember(resp):
    """After a sign-in: this browser is a known one from now on."""
    from services import cookies
    nonce = secrets.token_urlsafe(16)
    resp.set_cookie(_cookie_name(), f'{nonce}.{_sign(nonce)}', max_age=KNOWN_DAYS * 86400, httponly=True, samesite='Strict',
                    secure=cookies.secure(), path='/')
    return resp


def locked(db, name):
    """Reads only, so a sign-in never waits on the write lock behind an import."""
    since = time.time() - WINDOW
    if not name.startswith('known:') and db.execute('SELECT COUNT(*) FROM SignInFail WHERE at >= ? AND ip IS NOT ?', [since, _CODE]).fetchone()[0] >= MAX_ALL_FAILS:
        return True
    return db.execute('SELECT COUNT(*) FROM SignInFail WHERE ip=? AND at >= ?', [name, since]).fetchone()[0] >= MAX_FAILS


def failed(db, name):
    now = time.time()
    db.execute('DELETE FROM SignInFail WHERE at < CASE WHEN ip IS ? THEN ? ELSE ? END', [_CODE, now - CODE_WINDOW, now - WINDOW])
    db.execute('INSERT INTO SignInFail (ip, at) VALUES (?, ?)', [name, now])
    db.commit()
    if name != _CODE and db.execute('SELECT COUNT(*) FROM SignInFail WHERE ip IS NOT ?', [_CODE]).fetchone()[0] == MAX_ALL_FAILS:
        log.warning('%d failed sign-ins in %d minutes from all addresses: until they age out, only a browser that signed in before can sign in',
                    MAX_ALL_FAILS, WINDOW // 60)


def passed(db, name):
    """That address starts again; its failures still count towards all. Commits when there were any."""
    if db.execute('SELECT 1 FROM SignInFail WHERE ip=?', [name]).fetchone():
        db.execute('UPDATE SignInFail SET ip=NULL WHERE ip=?', [name])
        db.commit()


def code_locked(db):
    return db.execute('SELECT COUNT(*) FROM SignInFail WHERE ip=? AND at >= ?', [_CODE, time.time() - CODE_WINDOW]).fetchone()[0] >= MAX_CODE_FAILS


def code_failed(db):
    failed(db, _CODE)
