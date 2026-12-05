import logging

from flask import Blueprint, jsonify, request
from database import get_db, query_db
from services import jobs, vault, whose

bp = Blueprint('garmin', __name__)
log = logging.getLogger(__name__)

SIGN_IN_WAIT = 150      # seconds: Garmin's library tries up to five ways of signing in, one after another


def _in_worker(kind, args, here):
    """A step of signing in to Garmin, run in the worker, and its result. A sign-in paused on MFA is a live client object
    (services/garmin._PENDING_MFA) that only the process that started it can finish, and the worker is one process however many serve pages.
    With no worker running (tests, or one that has stopped), here() runs the step in this process instead. Raises with the step's error."""
    db = get_db()
    if not jobs.worker_alive(db):
        return here()
    db.commit()                 # so enqueue commits the job: the worker can't see it, nor claim anything, behind an open write
    job = jobs.wait(db, jobs.enqueue(db, kind, args, once=False), SIGN_IN_WAIT)
    if job is None:
        raise RuntimeError('Garmin took too long to answer: try again in a few minutes.')
    if job['state'] == 'failed':
        raise RuntimeError(job['error'])
    return job['progress']['result']


@bp.route('/garmin/connect', methods=['POST'])
def connect():
    """
    Step 1 of signing in to Garmin, used by both the Settings page and the setup wizard. The password is used for this sign-in only and never
    saved: Garmin's tokens are kept in TOKEN_DIR, renew themselves, and every sync uses them. The email is saved once Garmin accepts the
    sign-in, and a new sign-in's tokens replace the old ones only then, so a typo never breaks a working one. When Garmin challenges with MFA,
    returns a token the caller must pass to /garmin/connect/mfa along with the code within 5 minutes.
    """
    d = request.get_json(silent=True) or {}
    email = (d.get('email') or '').strip()
    password = d.get('password') or ''
    if not email or not password:
        return jsonify({'error': 'Email and password are required'}), 400

    try:
        from services import garmin
        result = _in_worker('garmin_sign_in', {'email': email, 'password': vault.seal(password)},
                            lambda: garmin.start_login(email, password))
    except Exception as e:
        log.warning('Garmin sign-in failed', exc_info=True)
        return jsonify({'error': str(e)}), 400   # nothing changed: the saved sign-in stays in place

    if result.get('ok'):
        _signed_in_as(email)
    return jsonify(result)


@bp.route('/garmin/connect/mfa', methods=['POST'])
def connect_mfa():
    """Step 2: completes a login /garmin/connect paused on {'needs_mfa': True}."""
    d = request.get_json(silent=True) or {}
    token = (d.get('token') or '').strip()
    code = (d.get('code') or '').strip()
    if not token or not code:
        return jsonify({'error': 'Missing code'}), 400

    try:
        from services import garmin
        result = _in_worker('garmin_mfa', {'token': token, 'code': code}, lambda: garmin.complete_mfa(token, code))
    except Exception as e:
        log.warning('Garmin MFA failed', exc_info=True)
        return jsonify({'error': str(e)}), 400
    _signed_in_as(result.pop('email'))
    return jsonify(result)


def _signed_in_as(email):
    """After Garmin accepted a sign-in (its tokens are saved): remember the account, and drop an older install's saved password and any
    "sign in again" flag."""
    db = get_db()
    prev = db.execute('SELECT garminEmail FROM Settings WHERE id=1').fetchone()
    db.execute('''
        INSERT INTO Settings (id, garminEmail) VALUES (1, ?)
        ON CONFLICT(id) DO UPDATE SET garminEmail=excluded.garminEmail, garminPassword=NULL, garminSignInNeeded=NULL
    ''', [vault.seal(email)])
    if prev and prev['garminEmail'] and prev['garminEmail'].lower() != email.lower():
        # a different account has its own history: ask the first-run question again
        db.execute('''UPDATE Settings SET garminHistoryFrom=NULL, garminHistoryCursor=NULL, garminHistoryDone=0, garminWeightsDone=0, garminWeightsStatus=NULL,
                      garminHistoryStatus=NULL, garminHistoryRetryAt=NULL WHERE id=1''')
    db.commit()


@bp.route('/garmin/disconnect', methods=['POST'])
def disconnect():
    """Sign out of Garmin here: delete the saved tokens (and an older install's password). The email stays, to sign in again with. Syncs stop
    until then; what was synced stays. It doesn't revoke the tokens at Garmin: deleting them is what stops Headwind using them."""
    from services.garmin import forget_tokens
    forget_tokens()
    db = get_db()
    db.execute('UPDATE Settings SET garminPassword=NULL, garminSignInNeeded=NULL WHERE id=1')
    db.commit()
    return jsonify({'ok': True})


def _garmin_on():
    from services.garmin import connected
    return connected(query_db('SELECT garminEmail, garminPassword FROM Settings WHERE id=1', one=True))


def _history_state():
    s = query_db('SELECT garminHistoryFrom, garminHistoryDone, garminHistoryStatus FROM Settings WHERE id=1', one=True)
    return {'from': s['garminHistoryFrom'] if s else None, 'done': bool(s and s['garminHistoryDone']),
            'status': s['garminHistoryStatus'] if s else None}


@bp.route('/garmin/history', methods=['GET'])
def history_status():
    return jsonify(_history_state())


@bp.route('/garmin/history', methods=['POST'])
def history():
    """The first-run question: how much past health data to pull from Garmin. 'all' (the default), 'none', or a
    number of days. Asking again later (e.g. for more years) carries on from where the backfill got to."""
    d = request.get_json(silent=True) or {}
    from services.garmin import history_from, HISTORY_WAKE
    try:
        frm = history_from(d.get('range') or 'all')
    except (TypeError, ValueError):
        return jsonify({'error': "range must be 'all', 'none' or a number of days"}), 400
    db = get_db()
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    db.execute('UPDATE Settings SET garminHistoryFrom=?, garminHistoryDone=0, garminHistoryRetryAt=NULL, garminHistoryStatus=?, '
               'garminWeightsDone=0, garminWeightsRetryAt=NULL WHERE id=1',      # a new range: fetch the weigh-ins for it too
               [frm, 'Only recent days will be synced.' if frm == 'none' else 'Starting to fetch health history…'])
    db.commit()
    HISTORY_WAKE.set()
    return jsonify(_history_state())


@bp.route('/garmin/sync', methods=['POST'])
def sync():
    if not _garmin_on():
        return jsonify({'error': 'Garmin is not connected'}), 400

    try:
        from services.garmin import sync_garmin
        from services.mqtt import push_later
        days = sync_garmin(whose.rider_id(), days=14)
        push_later()
        return jsonify({'synced': days})
    except Exception as e:
        log.exception('Garmin health sync from the page failed')
        from services.garmin import sync_error
        return jsonify({'error': sync_error(e)}), 500


@bp.route('/garmin/sync-activities', methods=['POST'])
def sync_activities():
    """Queue the activity sync for the worker and return {job}: the page follows it (static/js/app.js followJob) rather than holding one of
    the server's threads for as long as Garmin takes. One already queued or running is the one returned."""
    s = query_db('SELECT garminSyncMode FROM Settings WHERE id=1', one=True)
    if not _garmin_on():
        return jsonify({'error': 'Garmin is not connected'}), 400
    if s['garminSyncMode'] != 'full':
        return jsonify({'error': 'Garmin activity sync is not enabled'}), 403

    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'No athlete found'}), 400
    db = get_db()
    job = jobs.enqueue(db, 'garmin_activity_sync', {'rider': rider['id']}) or jobs.active(db, 'garmin_activity_sync')['id']
    return jsonify({'job': job})


@jobs.handler('garmin_activity_sync')
def _activity_sync_job(job):
    """The page's events, as the stream used to send them: {msg}, {imported, skipped}, then {done, ...} or {error}."""
    from services.garmin import sync_error, sync_garmin_activities
    with jobs.Events(job) as ev:
        try:
            for status in sync_garmin_activities(job['args']['rider']):
                ev.emit(status)
        except Exception as e:
            ev.emit({'error': sync_error(e)})
            raise


@bp.route('/garmin/sports')
def sports_page():
    """Review what an older Garmin sync saved with the wrong sport (see services/sport_fix.py)."""
    from flask import render_template
    from services import sport_fix, tasks
    rider = whose.rider()
    fixes = sport_fix.pending(get_db(), rider['id']) if rider else []
    for f in fixes:
        f['effect'] = sport_fix.what_changes(f['oldSport'], f['newSport'])
    check = tasks.last(get_db(), sport_fix.TASK)
    # The start-up pass (sport_fix.from_seen) adds proposals after the check, from the type each had at its last sync, so the list can hold
    # more than the check's own "0 have the wrong sport" said: say so under it.
    listed = tasks.last(get_db(), 'startup:garmin_sports')
    listed_since = bool(fixes and check and listed and str(listed['finishedAt'] or '') > str(check['finishedAt'] or ''))
    return render_template('garmin_sports.html', fixes=fixes, msg=request.args.get('msg', ''), check=check, listed_since=listed_since)


@bp.route('/garmin/sports/check', methods=['POST'])
def sports_check():
    """Queue the check for the worker (services/jobs.py): paging through Garmin can take minutes, and it must not stop when the browser leaves
    the page. Its progress and result are in TaskLog, shown here and on the Tasks page."""
    from flask import redirect, url_for
    rider = whose.rider()
    if not _garmin_on() or not rider:
        return redirect(url_for('garmin.sports_page', msg='Connect Garmin in Settings first.'))
    jobs.enqueue(get_db(), 'garmin_sports_check', {'rider': rider['id']})     # already queued or running: the page shows that one
    return redirect(url_for('garmin.sports_page'))


@jobs.handler('garmin_sports_check')
def _sports_check_job(job):
    from services import sport_fix, tasks
    from services.garmin import _client
    db = get_db()
    with tasks.run(db, sport_fix.TASK, 'Activity type check') as t:
        try:
            res = sport_fix.scan(db, _client(), job['args']['rider'])
        except Exception as e:
            raise RuntimeError(f'Could not reach Garmin: {e}') from e
        missing = res['checked'] - res['found']
        t.result = (f"Checked {res['found']} of your {res['checked']} Garmin rides: {res['proposed']} "
                    f"{'has' if res['proposed'] == 1 else 'have'} the wrong sport.") + \
                   (f' {missing} are no longer on Garmin and were left alone.' if missing else '')


@bp.route('/garmin/sports/apply', methods=['POST'])
def sports_apply():
    from flask import redirect, url_for
    from services import sport_fix
    from services.ingest import after_ride_removed
    rider = whose.rider()
    if not rider:
        return redirect(url_for('garmin.sports_page'))
    picks = {k[5:]: v for k, v in request.form.items() if k.startswith('pick:')}     # change | keep | later, one per listed activity
    res = sport_fix.apply(get_db(), rider['id'], [a for a, v in picks.items() if v == 'change'], [a for a, v in picks.items() if v == 'keep'])
    after_ride_removed()                                   # the Home Assistant ride totals drop the activities that moved out
    try:
        from services.mqtt import push_later
        push_later(nutrition_only=True)
    except Exception:
        log.warning('Home Assistant nutrition update after the activity type fix failed', exc_info=True)
    parts = ([f"Changed {res['changed']}."] if res['changed'] else []) + \
            ([f"{res['failed']} could not be changed (see below)."] if res['failed'] else []) + \
            ([f"Kept {res['kept']} as {'it is' if res['kept'] == 1 else 'they are'}: not suggested again."] if res['kept'] else [])
    msg = ' '.join(parts) or 'Nothing picked: the list is as it was.'
    return redirect(url_for('garmin.sports_page', msg=msg))


_GARMIN_REVIEW = ('garmin_changes_check', 'garmin_bring_in')      # one at a time: both go through the same lists


@bp.route('/garmin/changes/check', methods=['POST'])
def changes_check():
    """Look for activities deleted or changed in Garmin now, rather than at the daily sweep (services/garmin_changes.run), in the background.
    ?whole=1 (Settings' Full re-sync): all of the history at once (garmin_changes.full). Its progress and result are in TaskLog, shown on the
    Import page and the Tasks page."""
    from flask import redirect, url_for
    rider = whose.rider()
    whole = request.args.get('whole') == '1'
    if _garmin_on() and rider:                          # already queued or running: the page shows that one
        jobs.enqueue(get_db(), 'garmin_changes_check', {'rider': rider['id'], 'whole': whole}, also=_GARMIN_REVIEW)
    return redirect(url_for('import_rides.index') + '#garmin-changes')


@jobs.handler('garmin_changes_check')
def _changes_check_job(job):
    from services import garmin_changes, tasks
    from services.garmin import _client
    db = get_db()
    whole = job['args'].get('whole')
    with tasks.run(db, garmin_changes.TASK, 'Garmin full re-sync' if whole else 'Garmin changes check') as t:
        check = garmin_changes.full if whole else garmin_changes.run
        t.result = garmin_changes.describe(check(db, _client(), job['args']['rider']))


@bp.route('/garmin/missing/<gid>/<choice>', methods=['POST'])
def missing_resolve(gid, choice):
    """Activities in Garmin that Full re-sync found and didn't bring in (services/garmin_changes._left_behind). gid 'all' settles every one in
    its list. 'import' (never here) and 'restore' (deleted here) fetch them in the background (its progress and result are in TaskLog, like the
    check's); 'leave' moves one never here to the deleted ones, so no sync fetches it."""
    from flask import flash, redirect, url_for
    from services import garmin_changes
    db = get_db()
    ids = [m['garminId'] for m in garmin_changes.not_here(db, deleted=choice == 'restore')] if gid == 'all' else [gid]
    if choice == 'leave':
        n = garmin_changes.leave_out(db, ids)
        db.commit()
        flash(f"Left out {n} activit{'ies' if n != 1 else 'y'}: no sync brings {'them' if n != 1 else 'it'} in. To change your mind, see "
              f"Deleted here, still in Garmin.", 'success')
    elif choice in ('import', 'restore') and ids and _garmin_on():
        jobs.enqueue(db, 'garmin_bring_in', {'ids': ids}, also=_GARMIN_REVIEW)
    return redirect(url_for('import_rides.index') + '#garmin-changes')


@jobs.handler('garmin_bring_in')
def _bring_in_job(job):
    from services import garmin_changes, tasks
    from services.garmin import _client
    db = get_db()
    with tasks.run(db, garmin_changes.TASK, 'Garmin: bringing in activities') as t:
        done, failed = garmin_changes.bring_in(db, _client(), job['args']['ids'])
        t.result = f"Brought in {done} activit{'ies' if done != 1 else 'y'} from Garmin." + \
                   (f" {failed} couldn't be read and {'are' if failed != 1 else 'is'} still listed." if failed else '')
    if done:
        from services.mqtt import push_update
        push_update()


@bp.route('/garmin/changes/<path:ride_id>/<choice>', methods=['POST'])
def changes_resolve(ride_id, choice):
    """Settle activities changed in Garmin (services/garmin_changes.resolve). ride_id 'deleted' or 'edited' settles every one of that kind.
    Back to the activity's page when it came from there (and still exists), else the Import page."""
    from flask import flash, redirect, url_for
    from services import garmin_changes
    from services.ingest import after_ride_removed
    db = get_db()
    pending = garmin_changes.pending(db)
    ids = [c['activityId'] for c in pending if c['kind'] == ride_id] if ride_id in ('deleted', 'edited') else [ride_id]
    try:
        done = [garmin_changes.resolve(db, i, choice) for i in ids]
    except ValueError as e:
        db.rollback()
        flash(str(e), 'error')
        return redirect(url_for('import_rides.index') + '#garmin-changes')
    db.commit()
    deleted, changed = done.count('deleted'), done.count('changed')
    if deleted or changed:
        after_ride_removed()                            # the Home Assistant totals drop what was deleted or became another sport
    n = len(ids)
    flash(f"Deleted {deleted} activit{'ies' if deleted != 1 else 'y'}." if choice == 'delete' else
          f"Took Garmin's name or sport for {changed} activit{'ies' if changed != 1 else 'y'}." if choice == 'garmin' else
          f"Kept {n} activit{'ies' if n != 1 else 'y'} as {'they are' if n != 1 else 'it is'} here.", 'success')
    if request.form.get('back') == 'ride' and not deleted:
        return redirect(url_for('activities.detail', rid=ride_id))
    return redirect(url_for('import_rides.index') + '#garmin-changes')
