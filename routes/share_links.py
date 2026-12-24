"""Share links (services/share_links.py): the page anyone with one can open, signed in or not (GET /share/<token>, and its GPX), and what the
Share dialog on a route's and an activity's page (templates/_share.html, static/js/share.js) and Settings → Privacy and sharing → Shared links ask for:
making, listing and switching off, and the same GPX for the phone's share sheet.

An unknown, switched-off or expired token gets the same "This link has ended" page with the same status, so a guess can't tell whether a
token ever existed."""
import io
import re

from flask import Blueprint, abort, current_app, flash, jsonify, make_response, redirect, render_template, request, send_file

from database import get_db
from services import settings_pages, share_links
from services.demo import RateLimiter

bp = Blueprint('share_links', __name__)

# Per address, in each web process: opening a link reads and cuts a whole track
_limiter = RateLimiter(limit=60, window=60)


def _private(resp):
    """Never kept by a cache or a search engine."""
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return resp


def _limited():
    wait = _limiter.check(request.remote_addr or '?')
    if not wait:
        return None
    resp = make_response(render_template('share.html', busy=True), 429)
    resp.headers['Retry-After'] = str(wait)
    return _private(resp)


def _ended():
    return _private(make_response(render_template('share.html', ended=True), 404))


def _gpx(name, pieces):
    safe = re.sub(r'\s+', '_', re.sub(r'[^\w\s-]', '', name).strip())[:60].strip('_') or 'route'
    return _private(send_file(io.BytesIO(share_links.gpx(name, pieces).encode('utf-8')), mimetype='application/gpx+xml', as_attachment=True,
                              download_name=f'{safe}.gpx'))


def gpx_file(name, pieces):
    """The sharer's own copy of what a link called name would serve, also for the phone (routes/api_v1.share_gpx)."""
    return _gpx(share_links._clean_name(name) or share_links.DEFAULT_NAME, pieces)


@bp.route('/share/<token>')
def page(token):
    busy = _limited()
    if busy:
        return busy
    v = share_links.view(get_db(), token)
    if not v:
        return _ended()
    return _private(make_response(render_template('share.html', v=v, token=token)))


@bp.route('/share/<token>/route.gpx')
def page_gpx(token):
    busy = _limited()
    if busy:
        return busy
    v = share_links.view(get_db(), token)
    return _gpx(v['name'], v['pieces']) if v else _ended()


# ── For the sharer, signed in ──

def _links(kind, target_id):
    when = current_app.jinja_env.filters['fmt_when']
    return [dict(x, created=when(x['created']), expires=when(x['expires']) if x['expires'] else None)
            for x in share_links.listing(get_db(), kind, target_id) if x['state'] == 'on']


def _target(kind, target_id):
    t = share_links.target(get_db(), kind, target_id)
    if not t:
        abort(404)
    return t


@bp.route('/shares/<any(route, activity):kind>/<target_id>', methods=['GET', 'POST'])
def links(kind, target_id):
    """The Share dialog. GET: {links (the working ones), why (why no link can be made, or null), cut (privacy zones leave part of it out),
    hidden (or all of it)}. POST {name, days: null or one of EXPIRY_DAYS}: make one, {link, links}."""
    db = get_db()
    t = _target(kind, target_id)
    _, why = share_links.link_base()
    if request.method == 'GET':
        got = share_links.shown(db, t)
        return jsonify(links=_links(kind, target_id), why=why, cut=bool(got and got['cut']), hidden=not got)
    if why:
        return jsonify(error=why), 409
    data = request.get_json(silent=True) or {}
    try:
        row, _token = share_links.create(db, kind, target_id, data.get('name'), data.get('days'))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    made = _links(kind, target_id)
    return jsonify(link=next(x for x in made if x['id'] == row['id']), links=made)


@bp.route('/shares/<any(route, activity):kind>/<target_id>/route.gpx')
def target_gpx(kind, target_id):
    """The GPX a link would serve, ?name= as its name, to hand to the phone's share sheet or download."""
    got = share_links.shown(get_db(), _target(kind, target_id))
    if not got:
        abort(404)
    return gpx_file(request.args.get('name'), got['pieces'])


@bp.route('/shares/<int:link_id>/off', methods=['POST'])
def switch_off(link_id):
    """Switch a link off: from the dialog (JSON) or the form in Settings."""
    found = share_links.switch_off(get_db(), link_id)
    if request.is_json:
        return (jsonify(ok=True), 200) if found else (jsonify(error='No such link.'), 404)
    if not found:
        abort(404)
    flash('The link is switched off. A person who opens it sees that it has ended.', 'success')
    return redirect(settings_pages.path('shared-links'))
