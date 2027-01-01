"""Pair a phone with this instance: create a device token, show it once as a QR code (and text), list / revoke paired phones. Also the
Stop button of the live tracking links listed on Settings → Privacy and sharing, for a link sent by mistake when the phone isn't to hand."""

from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from urllib.parse import quote

from database import get_db
from services import device_auth, external_url, live_share, qr, security_log, sessions, settings_pages

bp = Blueprint('phones', __name__)


@bp.route('/phones/')
def old_address():
    return redirect(url_for('phones.index'))


@bp.route('/settings/phones')
def index():
    # Only an https address is any use: the apps refuse plain http, even on the home network
    address = external_url.describe()
    return render_template('settings/phones.html', page=settings_pages.BY_SLUG['phones'], devices=device_auth.devices(), server_url=address['https'], other_url=address['url'],
                           stale_days=device_auth.STALE_DAYS)


@bp.route('/phones/create', methods=['POST'])
def create():
    d = request.get_json() or {}
    url = external_url.https()                          # Settings → Address and login is the one place it's set
    if not url:
        return jsonify({'error': "The app connects only to an https:// address. It refuses http, also on your home network. "
                                 "First set the address that you use for Headwind when you are away from home, in Settings → Address and login."}), 400
    refused = sessions.reauth(get_db(), d.get('password'))
    if refused:
        return jsonify({'error': refused, 'need_password': True}), 403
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
