import logging
import json
import os
import zipfile
import shutil
import tempfile

from flask import Blueprint, flash, redirect, render_template, request
from database import get_db, query_db
from services import homeassistant as ha

log = logging.getLogger(__name__)

bp = Blueprint('setup', __name__)

# Step 1 (riders) is the only one gated on "no riders yet" — once it creates the owner rider,
# steps 2-6 must keep working even though Rider count is now > 0 (see check below).
# 1 riders, 2 units, 3 outside address, 4 garmin, 5 home assistant, 6 done.
_STEPS = ('1', '2', '3', '4', '5', '6')


@bp.route('/setup', methods=['GET', 'POST'])
def wizard():
    step = request.args.get('step', '1')
    if step not in _STEPS:
        step = '1'
    has_riders = query_db('SELECT COUNT(*) FROM Rider', one=True)[0] > 0

    # A completed install visiting /setup (bare, or re-POSTing step 1) goes straight to the dashboard.
    # Mid-wizard steps (2-5) stay reachable — and POST-able — even after step 1 has created the owner
    # rider; this must NOT be GET-only, or a POST to this auth-exempt route after install creates a
    # second isDefault=1 rider and every "WHERE isDefault=1 LIMIT 1" owner lookup becomes order-dependent.
    if has_riders and step == '1':
        return redirect('/dashboard')

    if request.method == 'POST':
        if step == '1':
            name = next((n.strip() for n in request.form.getlist('riders[]') if n.strip()), None)   # one person per Headwind: the first name
            if not name:
                return _page('1')
            typed = request.form.get('username')
            problem = _choose_login(name, typed, request.form.get('newPassword', ''), request.form.get('confirmPassword', ''))
            if problem:
                field, text = problem
                return _page('1', username_error=text if field == 'username' else None,
                             password_error=text if field == 'password' else None, typed_name=name, typed_username=typed)
            db = get_db()
            db.execute("INSERT INTO Rider (name, avatarPath, isDefault) VALUES (?, 'custard_cream.svg', 1)", [name])
            db.commit()
            return redirect('/setup?step=2')

        if step == '2':
            units = request.form.get('units', 'imperial')
            if units not in ('imperial', 'metric'):
                units = 'imperial'
            db = get_db()
            db.execute('''
                INSERT INTO Settings (id, units) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET units=excluded.units
            ''', [units])
            db.commit()
            return redirect('/setup?step=3')

        if step == '3':
            from services import external_url
            try:
                url = external_url.clean(request.form.get('externalUrl'))
            except ValueError as e:
                return _page('3', error=f"Headwind cannot use that address: {e}.")
            db = get_db()
            db.execute('INSERT INTO Settings (id, externalUrl) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET externalUrl=excluded.externalUrl',
                       [url or None])
            db.commit()
            return redirect('/setup?step=4')

    return _page(step)


def _choose_login(name, typed_username, new_pw, confirm_pw):
    """Step 1's login: the username they'll sign in with (as typed, as Settings takes it, or made from their name when left blank), and their
    own password in place of the generated one it signed in with, which the console showed. The first sign-in is admin; the athlete's own name
    replaces it here. Saved once, with this session kept signed in. Returns (the field, what's wrong), or None."""
    from services import credentials, security_log, sessions
    cur = credentials.admin_login()
    username = credentials.clean_username(typed_username) or credentials.username_from_name(name)
    if not username:
        return 'username', "Choose a username. Headwind cannot make one from your name, because it has no letters or numbers."
    if new_pw and new_pw != confirm_pw:
        return 'password', 'The passwords do not match.'
    if not new_pw and credentials.must_change():
        return 'password', 'Choose your own password. The generated password is only for the first sign-in.'
    problem = credentials.password_problem(new_pw, username) if new_pw else None
    if problem:
        return 'password', problem
    renamed = username != cur.username
    if not new_pw and not renamed:
        return None
    try:
        credentials.save_login(username, new_pw)
    except OSError:
        log.exception('Could not save the login')
        return ('password' if new_pw else 'username',
                "Headwind could not save your login, because it cannot write to its data folder. Continue to sign in as "
                f"{cur.username} with the password that you used, and change it later in Settings.")
    db = get_db()
    db.execute('DELETE FROM WebSession')
    sessions.start(db)                           # keep this browser signed in, with a new id
    security_log.event('login changed', 'in the setup wizard', ok=True)
    if renamed:
        flash(f"Your username is now {username}. From now on, use it to sign in. If your browser saved your login as {cur.username}, "
              "change it there.", 'success')
    return None


def _page(step, error=None, password_error=None, username_error=None, typed_name='', typed_username=None):
    """The wizard at `step`, with everything its template reads (the Home Assistant step's script is on every step)."""
    from services import credentials
    s = query_db('SELECT * FROM Settings WHERE id=1', one=True)
    login = credentials.admin_login()
    try:
        ha_mappings = json.loads((s['haEntityMap'] if s else None) or '[]')
    except ValueError:
        ha_mappings = []
    from services import external_url
    return render_template(
        'setup.html', step=step, s=s, error=error, password_error=password_error,
        address=external_url.https(), saved_address=external_url.saved(), browser_url=request.host_url.rstrip('/'),
        generated_login=step == '1' and login.generated, min_password=credentials.MIN_PASSWORD,
        username_error=username_error, typed_name=typed_name, signed_in_as=login.username,
        # what the Username field starts with: as typed when the page comes back with a problem; the username the operator chose in .env;
        # else nothing, and setup.js fills it in from the name (data-follow)
        username_value=typed_username if typed_username is not None else ('' if login.username == 'admin' else login.username),
        ha_targets=ha.TARGETS, ha_mappings=ha_mappings,
        ha_has_token=bool(s and s['haToken']),
        ha_weather_entity=(s['haWeatherEntity'] if s else None) or '',
    )


@bp.route('/setup/restore', methods=['POST'])
def restore():
    if query_db('SELECT COUNT(*) FROM Rider', one=True)[0] > 0:
        return redirect('/dashboard')

    f = request.files.get('backup')
    if not f or not f.filename:
        return _page('1', error='No file selected.')

    from services import backup
    from routes.settings import _db_path, _avatar_dir
    from database import migrate_db
    tmp_dir = None
    try:
        tmp_dir, tmp_db, assets = backup.stage_upload(f)
        if backup.validate(tmp_db) == 0:
            return _page('1', error='That backup has no athletes. Download a backup from a Headwind that works.')
        backup.prepare(tmp_db)
        backup.apply(_db_path(), tmp_db, assets, _avatar_dir())
        migrate_db()
        note = backup.secrets_note(assets.get('secrets_key'))
    except backup.BackupError as e:
        log.warning('Restore in the setup wizard refused: %s', e)
        return _page('1', error=str(e))
    except Exception:
        log.exception('Restore in the setup wizard failed')
        from services import logs
        return _page('1', error=logs.failed('Could not restore the backup'))
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if note:
        flash(note, 'error')
    return redirect('/dashboard')
