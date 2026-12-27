"""Settings → Status and logs: what Headwind is doing in the background and what the start-up repairs changed (services/tasks.py)."""
from datetime import datetime
import re

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, send_file, url_for

from database import get_db
from services import bulk_jobs, jobs, settings_pages, whose

bp = Blueprint('tasks', __name__)


@bp.route('/tasks')
def old_address():
    return redirect(url_for('tasks.index', **request.args))        # ?log= from an older error page's link


@bp.route('/settings/status')
def index():
    """Settings → Status and logs, which was the Tasks page."""
    from services import tasks
    db = get_db()
    view = tasks.overview(db)
    from services.checks import auto
    for r in view['startup']:                           # what was fixed without asking: to the list of them (check=auto)
        if r['task'] == auto.TASK:
            r['link'] = {'url': url_for('dashboard.activities_page', check='auto'), 'label': 'See them'}
    if tasks.unseen_startup(db):
        db.execute("UPDATE TaskLog SET seen=1 WHERE task LIKE 'startup:%' AND seen=0")  # the notice has done its job
        db.commit()                     # only then: a write waits behind any the worker is making
    from services import downloads, logs, settings_pages, troubleshooting_copy
    return render_template('settings/status.html', page=settings_pages.BY_SLUG['status'], log_file=logs.file_path(), copy=downloads.status(troubleshooting_copy.KIND), **view)


@bp.route('/tasks/run/<job>', methods=['POST'])
def run_now(job):
    """Wake a waiting job instead of letting it sleep out its interval or its retry delay."""
    from services import garmin, startup_repairs
    db = get_db()
    if job in ('garmin', 'garmin-retry', 'history', 'weights', 'storms', 'zwift') and startup_repairs.active(db):       # their loops wait (startup_repairs.wait)
        flash('Headwind corrects your saved activities after the update. Try again when this is complete.', 'warning')
    elif job == 'garmin':
        garmin.SYNC_WAKE.set()
        flash('Garmin sync started. Load this page again in one minute to see the result.', 'success')
    elif job == 'garmin-retry':
        from services import garmin_failures
        n = garmin_failures.retry_all(db)
        db.commit()
        garmin.SYNC_WAKE.set()
        flash(f"Trying {n} activit{'y' if n == 1 else 'ies'} again. The Garmin sync started. Load this page again in one minute to see the result.", 'success')
    elif job in ('history', 'weights'):
        db.execute(f"UPDATE Settings SET {'garminHistoryRetryAt' if job == 'history' else 'garminWeightsRetryAt'}=NULL WHERE id=1")
        db.commit()
        garmin.HISTORY_WAKE.set()
        flash('Trying again now.', 'success')
    elif job == 'storms':
        from services import storms
        storms.WAKE.set()
        flash("The check of the Met Office list of named storms started. Load this page again in one minute to see the result.", 'success')
    elif job == 'zwift':
        from services import zwift_update
        zwift_update.WAKE.set()
        flash('The check for new Zwift routes started. Load this page again in one minute to see the result.', 'success')
    elif job == 'update':
        from services import update_check
        update_check.WAKE.set()
        flash('Headwind asked GitHub for a newer version. Load this page again in some seconds to see the answer.', 'success')
    elif job == 'weather':
        from services import weather
        if weather.backfill_offered(weather.backfill_state(db)) and jobs.enqueue(db, 'weather_backfill'):
            flash('The download of the weather for older activities started. This page shows the progress.', 'success')
    return redirect(url_for('tasks.index'))


@jobs.handler('weather_backfill')
def _weather_backfill(job):
    """Weather for every activity without it (Status and logs → Weather for older activities), from the start point, or the first GPS point of the
    track for older imports. Each sync fills in a few by itself (routes/sync.py); this does the rest at once."""
    from services.weather import backfill_missing
    db = get_db()
    backfill_missing(db, on_each=lambda done, failed: jobs.progress(db, job['id'], done=done, failed=failed))     # each ride is committed first


@jobs.handler('elevation_backfill')
def _elevation_backfill(job):
    """Compare eligible activities with terrain after the owner has opted in; no activity is changed by this job. Queued by To review's
    Check (all of them), or with newDays by a sync or import bringing in a new activity (services/elevation.queue_new: those of the last days)."""
    from services import elevation
    rider_id = job['args'].get('riderId')
    if not isinstance(rider_id, int):
        raise ValueError('Terrain check job has no rider')
    new_days = job['args'].get('newDays')
    db = get_db()
    elevation.backfill_missing(db, rider_id, new_days=new_days if isinstance(new_days, int) else None,
                               on_each=lambda done, failed: jobs.progress(db, job['id'], done=done, failed=failed))


@jobs.handler('dem_tiles')
def _dem_tiles(job):
    """Download the Copernicus terrain squares (services/dem_tiles.py) the athlete's unchecked activities pass through, so the checks then
    run from this server. Queued when Settings picks the GLO-30 source, keeping the squares; started again by the card's button after a
    failure. A square left part-way carries on from where it stopped. Stops, failing, when the disk has no room for another
    (dem_tiles.NoRoom)."""
    from services import dem_tiles, elevation
    rider_id = job['args'].get('riderId')
    if not isinstance(rider_id, int):
        raise ValueError('Terrain download job has no rider')
    db = get_db()

    def wanted():                                                       # not when the check deletes each square once done with it
        row = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
        return bool(row and row['elevationCheckOptIn']) and elevation.terrain_source(db) == 'glo30' and elevation.terrain_keep(db)
    if not wanted():
        return
    from services import tracks
    tracks.fill(db)                                                     # the summaries needed() reads, for any activity still without one
    keys = dem_tiles.needed(db, rider_id)
    jobs.progress(db, job['id'], done=0, failed=0, total=len(dem_tiles.missing(keys)), squares=len(keys))
    done, failed = dem_tiles.ensure(keys, keep_going=wanted,
                                    on_each=lambda d, f, total: jobs.progress(db, job['id'], done=d, failed=f, total=total))
    if failed:
        raise RuntimeError(f'{failed} terrain square{"s" if failed != 1 else ""} did not download. The next try continues from there')


@bp.route('/tasks/job/<int:job_id>')
def job_events(job_id):
    """A queued job (services/jobs.py) for the page following it: {state, error, progress, events from ?since=, next}. static/js/app.js followJob polls it."""
    db = get_db()
    job = jobs.get(db, job_id)
    if not job:
        return jsonify(error='no such job'), 404
    since = request.args.get('since', 0, type=int)
    events = jobs.events(db, job_id, since)
    return jsonify(state=job['state'], error=job['error'], progress=job['progress'], events=events, next=since + len(events))


@bp.route('/tasks/diagnostics')
def diagnostics():
    """One zip to attach to a bug report: recent logs, version, settings without secrets, row counts, recent runs (services/diagnostics.py)."""
    import io
    from services import diagnostics as diag
    data = diag.build_zip(get_db(), current_app.config['DATABASE'])
    return send_file(io.BytesIO(data), mimetype='application/zip', as_attachment=True,
                     download_name=f"headwind-diagnostics-{datetime.now():%Y-%m-%d-%H%M}.zip")


@bp.route('/tasks/troubleshooting-copy', methods=['POST'])
def troubleshooting_copy():
    """Start making the database copy for someone helping with a problem (services/troubleshooting_copy.py), in the background
    (services/downloads.py): on a big database it can take longer than a proxy waits. The card polls the status and offers the download."""
    from services import downloads, troubleshooting_copy as copy
    no_gps, no_streams = bool(request.form.get('no_gps')), bool(request.form.get('no_streams'))
    database = current_app.config['DATABASE']
    started = downloads.start(copy.KIND, 'Copy for troubleshooting', {'database': database, 'no_gps': no_gps, 'no_streams': no_streams},
                              f"headwind-troubleshooting-{datetime.now():%Y-%m-%d-%H%M}.zip",
                              url_for('tasks.index') + '#copy', url_for('tasks.troubleshooting_copy_download'))
    if not started:
        flash('Headwind is already making a copy. You can download it here when it is ready.', 'error')
    return redirect(url_for('tasks.index') + '#copy')


@bp.route('/tasks/troubleshooting-copy/status')
def troubleshooting_copy_status():
    from services import downloads, troubleshooting_copy as copy
    return jsonify(downloads.status(copy.KIND))


@bp.route('/tasks/troubleshooting-copy/download')
def troubleshooting_copy_download():
    from services import downloads, troubleshooting_copy as copy
    made = downloads.ready(copy.KIND)
    if not made:
        flash('Headwind no longer has that copy. Make a new one.', 'error')
        return redirect(url_for('tasks.index') + '#copy')
    return send_file(made[0], mimetype='application/zip', as_attachment=True, download_name=made[1])


@bp.route('/tasks/troubleshooting-copy/delete', methods=['POST'])
def troubleshooting_copy_delete():
    from services import downloads, troubleshooting_copy as copy
    downloads.discard(copy.KIND)
    return redirect(url_for('tasks.index') + '#copy')


def _bulk_items(db):
    """The changes to many activities, in two pills at most, as the header has no room for one each: the one being made (or next), with how
    many wait behind it, and a finished one (one that failed first), with how many more there are to read once it's opened or dismissed."""
    many = [m for m in bulk_jobs.views(db) if not m['seen']]
    going = [m for m in many if m['state'] in ('running', 'waiting')]
    over = sorted((m for m in many if m not in going), key=lambda m: m['state'] != 'failed')
    items = []
    if going:
        m, rest = going[0], len(going) - 1
        items.append({'id': f"bulk:{m['id']}", 'state': 'running', 'url': url_for('tasks.index'),
                      'text': f"{m['label']} · " + (f"{m['done']:,} / {m['total']:,}" if m['state'] == 'running' else m['text'])
                      + (f' · {rest} more waiting' if rest else ''),
                      'pct': round(100 * m['done'] / m['total']) if m['total'] else None})
    if over:
        m, rest = over[0], len(over) - 1
        items.append({'id': f"bulk:{m['id']}", 'state': m['state'], 'url': url_for('tasks.bulk_done', job_id=m['id']), 'pct': None,
                      'text': (f'(1 of {rest + 1}) ' if rest else '') + ('✓ ' if m['state'] == 'done' else '') + m['text']})
    return items


@bp.route('/tasks/update')
def update_progress():
    """How far the corrections after an update have got (services/startup_repairs.py), for the notice on every page that follows them: {running, text,
    pct}, and once they're over, how that went."""
    from services import notices, startup_repairs
    db = get_db()
    s = startup_repairs.status(db)
    if s:
        return jsonify(running=True, text=notices.updating_text(s), pct=s['pct'])
    last = jobs.last(db, startup_repairs.JOB)
    return jsonify(running=False, text='The corrections after the update stopped with an error. Settings → Status and logs shows the cause.'
                   if last and last['state'] == 'failed' else 'The corrections after the update are complete. Load this page again to see the new figures.')


@bp.route('/tasks/background')
def background():
    """What the pill at the top of every page shows (templates/base.html): an import started on the Import page, and the files being made
    to download (services/downloads.py) and the changes to many activities (services/bulk_jobs.py), while they run and until their outcome is dismissed; and a long background run (services/tasks.progress)
    while it runs."""
    from routes import import_rides
    from services import downloads
    items = []
    imp = import_rides.progress()
    if imp:
        state = 'failed' if imp.get('error') else 'running' if imp['running'] else 'done'
        items.append({'id': 'import', 'state': state, 'url': url_for('import_rides.index'),
                      'text': f"Import failed: {imp['error']}" if state == 'failed'
                      else (f"Importing {imp.get('done') or 0} / {imp['total']}" if imp.get('total') else f"Import · waiting for {imp['waiting']}" if imp.get('waiting')
                            else 'Importing…') if state == 'running'
                      else f"✓ Import done · {imp.get('imported') or 0} imported",
                      'pct': round((imp.get('done') or 0) / imp['total'] * 100) if state == 'running' and imp.get('total') else None})
    from services import startup_repairs
    for r in get_db().execute("SELECT label, done, total FROM TaskLog WHERE status='running' AND total IS NOT NULL AND task<>? ORDER BY id",
                              [startup_repairs.JOB]):                  # which has a bar of its own on every page (services/notices.py)
        items.append({'id': 'task', 'state': 'running', 'url': url_for('tasks.index'),      # a long run's progress (services/tasks.progress)
                      'text': f"{r['label']} · {r['done'] or 0:,} / {r['total']:,}", 'pct': round(100 * (r['done'] or 0) / r['total']) if r['total'] else 0})
    items += _bulk_items(get_db())
    from services import plan_progress
    plan = plan_progress.pill(get_db(), whose.rider_id())
    if plan:
        items.append(plan)
    for kind, d in downloads.notices().items():
        state = {'ready': 'done'}.get(d['state'], d['state'])
        items.append({'id': f'download:{kind}', 'state': state, 'url': d['url'] if state == 'done' else d['page'] if state == 'running' else url_for('tasks.index'),
                      'text': f"{d['label']} · {d['progress'] or 'Starting'}…" if state == 'running'
                      else f"✓ {d['label']} ready ({d['size_text']}): Download" if state == 'done'
                      else f"{d['label']} failed: {d['error']}",
                      'pct': d['pct'] if state == 'running' else None})
    return jsonify(items=items)


@bp.route('/tasks/bulk/<int:job_id>')
def bulk_done(job_id):
    """Where the pill of a finished change to many activities goes: the page it was started from, saying what was done as that page would have."""
    db = get_db()
    many = bulk_jobs.view(db, job_id)
    if not many or many['state'] in ('running', 'waiting'):
        return redirect(url_for('tasks.index'))
    bulk_jobs.seen(db, job_id)
    flash(many['text'], many['category'])
    return redirect(many['back'])


@bp.route('/tasks/background/dismiss', methods=['POST'])
def background_dismiss():
    from routes import import_rides
    from services import downloads
    item = request.form.get('id') or ''
    if item == 'import':
        import_rides.dismiss()
    elif item.startswith('bulk:') and item[5:].isdigit():
        bulk_jobs.seen(get_db(), int(item[5:]))
    elif item.startswith('plan:'):
        from services import plan_progress
        plan_progress.seen(get_db(), whose.rider_id())
    elif item.startswith('download:'):
        downloads.dismiss(item.split(':', 1)[1])
    return jsonify(ok=True)


@bp.route('/tasks/logs')
def logs_json():
    """The Logs card: the newest log records, filtered by level and by text (a request id finds that request's lines)."""
    from services import logs
    if not logs.file_path():
        return jsonify(records=[], more=False, files=0, off=True)
    try:
        limit = max(1, min(int(request.args.get('limit') or 200), 1000))
    except ValueError:
        limit = 200
    found = logs.read(limit, (request.args.get('level') or 'INFO').upper(), request.args.get('q') or '')
    found['links'] = _activity_links(get_db(), [r['message'] for r in found['records']])
    return jsonify(found)


_ACTIVITY_ID = re.compile(r'\b(?:(?:garmin|wk|man|imp)_[0-9a-f]+|\d{7,})\b')


def _activity_links(db, texts):
    """{id: {url, name}} for every activity id in these log lines that is still here: its own page, or the view of the copy set aside.
    A number that only looks like an id (a byte count, a timestamp) matches no activity and stays plain text."""
    from services import duplicates
    duplicates.ensure_schema(db)
    ids = sorted({m for t in texts for m in _ACTIVITY_ID.findall(t)})
    links = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        marks = ','.join('?' * len(part))
        for r in db.execute(f"SELECT id, primaryId, json_extract(rowJson, '$.name') AS name FROM ActivityDuplicate "
                            f"WHERE id IN ({marks}) AND status='parked' AND {whose.shown('riderId', or_none=True)}", part):
            links[str(r['id'])] = {'url': url_for('activities.view_duplicate', rid=r['primaryId'], dup_id=r['id']), 'name': r['name'] or ''}
        for r in db.execute(f'SELECT id, name FROM Activity WHERE id IN ({marks}) AND {whose.shown("riderId", or_none=True)}', part):   # live wins over a stale copy; never a leftover's
            links[str(r['id'])] = {'url': url_for('activities.detail', rid=r['id']), 'name': r['name'] or ''}
    return links
