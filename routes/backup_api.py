"""Backups for a script (docs/BACKUPS.md has one for cron): start one, ask how far it's got, fetch it. The same job as Settings' Make backup
(services/backup.start), so only one is made at a time, whoever starts it.

Every request needs a backup token (services/backup_tokens.py) in its Authorization header: nothing else opens these, not a login session
either, and a token in the address is ignored, as addresses end up in logs.

A script reaches only backups started here, by id. One made in Settings can hold the secrets key, which a script can't ask for, so it's a 404
like any other id that isn't there. Every answer but the file is JSON with a `state`, so a shell script needs to read only that."""
import logging

from flask import Blueprint, g, jsonify, request, send_file

from database import get_db
from services import backup, backup_tokens, downloads, token_limit

log = logging.getLogger(__name__)
bp = Blueprint('backup_api', __name__, url_prefix='/api/backup')


def _answer(code, state, error=None, **more):
    return jsonify(state=state, **({'error': error} if error else {}), **more), code


@bp.before_request
def token_only():
    """app.py's login check leaves this blueprint's endpoints to this."""
    auth = request.headers.get('Authorization', '')
    row = backup_tokens.verify(get_db(), auth[7:].strip()) if auth.startswith('Bearer ') else None
    if not row:
        wait = token_limit.wrong('backup')
        if wait:
            return wait
        resp, code = _answer(401, 'refused', 'This needs a correct backup token. Make one in Settings, Backup & Restore.')
        resp.headers['WWW-Authenticate'] = 'Bearer'
        return resp, code
    g.backup_token = row
    return None


@bp.after_request
def never_cached(resp):
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@bp.route('', methods=['POST'])
def start():
    """202 {state: 'running', id}, or 409 when a backup is already being made. originals=0 leaves out the files the activities came in."""
    from routes.settings import _avatar_dir, _db_path
    if 'secrets' in request.values:
        return _answer(400, 'refused', 'A script cannot get the secrets key. Make that backup in Settings, Backup & Restore.')
    name = g.backup_token['name']
    job = backup.start(_db_path(), _avatar_dir(), originals=request.values.get('originals') != '0', script=name)
    if job is None:
        return _answer(409, 'busy', 'A backup is already in progress. Headwind did not start a new one. Try again when it is complete.')
    log.info('Backup started by a script, with the token %r', name)
    return _answer(202, 'running', id=job)


@bp.route('/<int:job_id>')
def status(job_id):
    """{state: 'running' | 'ready' | 'failed', id, progress, pct, size, error}, or 404 with state 'none'."""
    got = downloads.status(backup.KIND, job_id) if backup.by_script(get_db(), job_id) else {'state': 'none'}
    if got['state'] == 'none':
        return _gone()
    return jsonify(id=job_id, **{k: got[k] for k in ('state', 'progress', 'pct', 'size', 'error')})


@bp.route('/<int:job_id>/file')
def file(job_id):
    """The zip, when it's ready; 409 while it's being made."""
    mine = backup.by_script(get_db(), job_id)
    made = downloads.ready(backup.KIND, job_id) if mine else None
    if not made:
        state = downloads.status(backup.KIND, job_id)['state'] if mine else 'none'
        return _gone() if state == 'none' else _answer(409, state, 'That backup is not ready.' if state == 'running' else 'That backup failed.')
    downloads.dismiss(backup.KIND)
    log.info('Backup fetched by a script, with the token %r', g.backup_token['name'])
    return send_file(made[0], mimetype='application/zip', as_attachment=True, download_name=made[1])


def _gone():
    return _answer(404, 'none', 'There is no backup from a script with that id, or Headwind does not keep it now.')
