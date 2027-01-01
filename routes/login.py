import logging
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from database import get_db
from services import credentials, csrf, demo, security_log, sessions, signin_limit, totp
from flask import Blueprint, redirect, render_template, request, session, url_for

load_dotenv(os.environ.get('HEADWIND_ENV') or Path(__file__).parent.parent / '.env', override=True)

bp = Blueprint('login', __name__)
log = logging.getLogger(__name__)

_CODE_STEP_S = 300      # after a correct password, the code can be typed for this long


def _next():
    nxt = request.args.get('next') or ''
    # same-origin relative paths only — no //host or scheme-qualified redirects. A tab or a line break is refused too: the redirect drops it,
    # and /<tab>/host would become //host
    if not nxt.startswith('/') or nxt.startswith('//') or '\\' in nxt or not nxt.isprintable():
        nxt = url_for('dashboard.dashboard')
    return nxt


def _signed_in(db, who, how):
    sessions.start(db)
    signin_limit.passed(db, who)
    security_log.event('signed in', how, ok=True)
    return signin_limit.remember(redirect(_next()))


@bp.route('/login', methods=['GET', 'POST'])
def login_page():
    if session.get('logged_in'):
        return redirect(url_for('dashboard.dashboard'))
    if request.method == 'GET':
        session.pop('code_step', None)
        return render_template('login.html', error=None)
    refused = csrf.problem()            # check_login's check doesn't see this page, which has no sign-in yet
    if refused:
        return render_template('login.html', error='Headwind refused this sign-in, because it came from a different site. Try again here.'), 403
    db, who = get_db(), signin_limit.who()
    if 'code' in request.form:
        return _code_step(db, who)
    if signin_limit.locked(db, who):
        return render_template('login.html', error=signin_limit.MESSAGE), 429
    if demo.enabled() and request.form.get('enter') == 'demo':     # the public demo's one-click way in
        return _signed_in(db, who, 'the demo')
    if not credentials.check(request.form.get('username', ''), request.form.get('password', '')):
        signin_limit.failed(db, who)
        security_log.event('sign-in failed', 'the username or the password')
        return render_template('login.html', error='The username or password is not correct')
    if not credentials.admin_login().totp:
        return _signed_in(db, who, 'password')
    session.clear()
    session['code_step'] = {'at': time.time(), 'av': credentials.auth_version()}      # signed, and good only for typing the code
    return render_template('login.html', error=None, code_step=True)


def _code_step(db, who):
    """The second step (services/totp.py), after a correct password in this browser a moment ago."""
    waiting = session.get('code_step') or {}
    if waiting.get('av') != credentials.auth_version() or not 0 <= time.time() - waiting.get('at', 0) < _CODE_STEP_S:
        session.pop('code_step', None)
        return render_template('login.html', error='That took too long. Sign in again')
    if signin_limit.code_locked(db):
        return render_template('login.html', error=signin_limit.CODE_MESSAGE, code_step=True), 429
    how = totp.check(db, request.form.get('code'))
    if not how:
        signin_limit.code_failed(db)
        security_log.event('sign-in failed', 'the password was correct, but the code was not')
        return render_template('login.html', error='The code is not correct', code_step=True)
    return _signed_in(db, who, 'password and code' if how == 'app' else 'password and recovery code')


@bp.route('/logout', methods=['GET', 'POST'])
def logout():
    """The button in the sidebar posts here. An address that only opens the page (a link, or an image on another site) signs nobody out."""
    if request.method == 'GET':
        return redirect(url_for('dashboard.dashboard'))
    if csrf.problem():
        return redirect(url_for('login.login_page'))
    if session.get('logged_in'):
        security_log.event('signed out', ok=True)
    sessions.end(get_db())
    resp = redirect(url_for('login.login_page'))
    resp.headers['Clear-Site-Data'] = '"cache"'        # over HTTPS only, says the browser: what it kept of the pages goes too
    return resp
