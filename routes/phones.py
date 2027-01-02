"""Pair a phone with this instance: show a one-time code as a QR code (and a link), and allow the phone that uses it (services/pairing.py); list /
revoke paired phones. Also the
Stop button of the live tracking links listed on Settings → Privacy and sharing, for a link sent by mistake when the phone isn't to hand."""

from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from urllib.parse import quote

from database import get_db
from services import device_auth, external_url, live_share, pairing, qr, security_log, sessions, settings_pages
from services.demo import RateLimiter

bp = Blueprint('phones', __name__)

_pair_limiter = RateLimiter(limit=60, window=60)        # a phone asks every 2 s while it waits; for one address, in each web process


@bp.route('/phones/')
def old_address():
    return redirect(url_for('phones.index'))


@bp.route('/settings/phones')
def index():
    # Only an https address is any use: the apps refuse plain http, even on the home network
    address = external_url.describe()
    return render_template('settings/phones.html', page=settings_pages.BY_SLUG['phones'], devices=device_auth.devices(), server_url=address['https'], other_url=address['url'],
                           stale_days=device_auth.STALE_DAYS, asking=pairing.asking(get_db()))


def _ready(d):
    """(the address phones use, None) or (None, why one can't pair now), once the password has been typed."""
    url = external_url.https()                          # Settings → Address and login is the one place it's set
    if not url:
        return None, (jsonify({'error': "The app connects only to an https:// address. It refuses http, also on your home network. "
                                        "First set the address that you use for Headwind when you are away from home, in Settings → Address and login."}), 400)
    refused = sessions.reauth(get_db(), d.get('password'))
    if refused:
        return None, (jsonify({'error': refused, 'need_password': True}), 403)
    return url, None


@bp.route('/phones/pairing', methods=['POST'])
def start_pairing():
    """A one-time code for a phone to scan. It opens nothing until the phone has used it and the owner has said yes (answer_pairing)."""
    url, problem = _ready(request.get_json() or {})
    if problem:
        return problem
    code, code_id = pairing.start(get_db())
    link = f"headwind://pair?u={quote(url, safe='')}&c={code}"
    return jsonify({'id': code_id, 'server_url': url, 'link': link, 'qr': qr.data_url(link), 'expires_in': pairing.TTL})


@bp.route('/phones/pairing/<int:code_id>')
def pairing_state(code_id):
    return jsonify(pairing.state(get_db(), code_id))


@bp.route('/phones/pairing/<int:code_id>/<any(allow, deny):what>', methods=['POST'])
def answer_pairing(code_id, what):
    d = request.get_json() or {}
    name = d.get('name')
    if not pairing.answer(get_db(), code_id, what == 'allow', name if isinstance(name, str) else None):
        return jsonify({'error': 'No phone waits for an answer now. The code expired, or you made a new one.'}), 409
    security_log.event('phone paired' if what == 'allow' else 'phone refused', ok=True)
    return jsonify({'ok': True})


@bp.route(pairing.PATH, methods=['POST'])
def pair():
    """A phone exchanges the code from the page for its token: JSON {code, claim, name} -> 202 {state: 'waiting', number} until the owner has
    answered, then 200 {state: 'allowed', token}. It asks again with the same code and claim. A wrong, used or expired code is one and the same 403,
    a phone the owner refused is another with denied: true, and 429 is too many tries."""
    wait = _pair_limiter.check(request.remote_addr or '?')
    if wait:
        resp = jsonify(error='Too many tries. Wait one minute.')
        resp.status_code = 429
        resp.headers['Retry-After'] = str(wait)
        return resp
    d = request.get_json(silent=True)
    d = d if isinstance(d, dict) else {}
    got = pairing.ask(get_db(), d.get('code'), d.get('claim'), d.get('name'))
    if got is None:
        return jsonify(error=pairing.REFUSED), 403
    state, value = got
    if state == 'denied':
        return jsonify(error=pairing.DENIED, denied=True), 403
    if state == 'asked':
        security_log.event('phone asks to pair', ok=True)
    resp = jsonify({'state': 'allowed', 'token': value} if state == 'allowed' else {'state': 'waiting', 'number': value})
    resp.status_code = 200 if state == 'allowed' else 202
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@bp.route('/phones/create', methods=['POST'])
def create():
    """A token at once, for an app that is too old for a one-time code: shown once, and anyone who sees it can use it."""
    d = request.get_json() or {}
    url, problem = _ready(d)
    if problem:
        return problem
    token, did = device_auth.create(d.get('name') or 'Phone')
    security_log.event('phone paired', ok=True)
    link = f"headwind://pair?u={quote(url, safe='')}&t={token}"
    return jsonify({'id': did, 'token': token, 'server_url': url, 'link': link, 'qr': qr.data_url(link)})


@bp.route('/phones/<int:device_id>/revoke', methods=['POST'])
def revoke(device_id):
    paused = device_auth.revoke(device_id)
    security_log.event('phone revoked', f'{paused} friend codes paused' if paused else '', ok=True)
    return jsonify({'ok': True, 'paused': paused})


@bp.route('/phones/revoke-stale', methods=['POST'])
def revoke_stale():
    """Every token not used for device_auth.STALE_DAYS, flagged on the page."""
    return jsonify({'ok': True, 'revoked': device_auth.revoke_stale()})


@bp.route('/phones/live/<int:share_id>/stop', methods=['POST'])
def stop_live(share_id):
    """Stop a live tracking link: it ends at once, as when the phone stops it."""
    db = get_db()
    row = db.execute('SELECT riderId FROM LiveShare WHERE id=?', [share_id]).fetchone()
    if not row:
        return jsonify({'error': 'No such link.'}), 404
    return jsonify({'ok': True, 'stopped': live_share.stop(db, row['riderId'], share_id=share_id)})
