"""New routes of Zwift without an update of Headwind: each week the server reads the newest list from Headwind's own repository, and keeps it beside
the database (zwift_routes.FILE). services/zwift_routes.py uses it when it is newer than the one this version of Headwind came with.

The repository gets it from zwift-data (.github/workflows/zwift-routes.yml), which is code that a server must not run. The answer is checked in full
(zwift_routes.read) before it replaces anything. Asked only when someone here has the Zwift page on and an activity in one of Zwift's worlds, or
with Check now on Settings → Status and logs."""
import logging
import os
from datetime import datetime, timedelta, timezone

from services import features, jobs, zwift_routes
from services.update_check import RELEASES_REPO

log = logging.getLogger(__name__)

SOURCE = f'https://raw.githubusercontent.com/{RELEASES_REPO}/dev/services/zwift_data/routes.json'
MAX_BYTES = 5_000_000
EVERY = timedelta(days=7)
RETRY = timedelta(days=1)                       # after a failed check
WAKE = jobs.Wake('zwift_routes_check')          # Check now (routes/tasks.run_now) wakes the loop in app.py


class CheckFailed(Exception):
    pass


def ensure_schema(db):
    """Every start (zwift_routes.ensure_schema). Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ZwiftCheck (
        id        INTEGER PRIMARY KEY CHECK (id = 1),
        checkedAt TEXT,                         -- the last check, whatever came of it
        result    TEXT,                         -- what it found, in a line
        error     TEXT                          -- why it failed; NULL when it went well
    )''')


def state(db):
    r = db.execute('SELECT checkedAt, result, error FROM ZwiftCheck WHERE id=1').fetchone()
    return {'checkedAt': r[0], 'result': r[1], 'error': r[2]} if r else {'checkedAt': None, 'result': None, 'error': None}


def due(db, now=None):
    """Whether a week has passed since the last check (a day, after one that failed), and someone here would see new routes."""
    st = state(db)
    if st['checkedAt'] and datetime.fromisoformat(st['checkedAt']) + (RETRY if st['error'] else EVERY) > (now or datetime.now(timezone.utc)):
        return False
    off = features.riders_without('zwift', db)
    return any(r[0] not in off for r in db.execute('''SELECT DISTINCT a.riderId FROM ZwiftLooked z JOIN Activity a ON a.id = z.activityId
                                                      WHERE z.world IS NOT NULL'''))


def _fetch(url):
    import requests
    try:
        with requests.get(url, timeout=30, stream=True, headers={'User-Agent': 'Headwind/1.0 (self-hosted activity app)'}) as r:
            if r.status_code != 200:
                raise CheckFailed(f'GitHub returned the status {r.status_code}')
            data = b''
            for part in r.iter_content(65536):
                data += part
                if len(data) > MAX_BYTES:
                    raise CheckFailed('The list from GitHub is too large')
            return data
    except requests.RequestException as e:
        raise CheckFailed(f'Headwind could not connect to GitHub ({e.__class__.__name__})') from e


def check(db, fetch=None):
    """Get the list and, when it is newer, use it and queue a look at the activities. Returns what came of it, in a line. Commits."""
    data = (fetch or _fetch)(SOURCE)
    try:
        new = zwift_routes.read(data)
    except ValueError as e:
        raise CheckFailed(f'Headwind could not read the list from GitHub ({e})') from e
    have = zwift_routes.data()
    if new.package <= have.package or not new.segments:
        return f'The {len(have.routes)} routes and {len(have.segments)} segments are up to date.'
    path = zwift_routes.saved_path()
    with open(path + '.new', 'wb') as f:
        f.write(data)
    os.replace(path + '.new', path)             # whole or not at all, for the processes that read it
    zwift_routes.forget_old(db)
    db.commit()
    zwift_routes.queue(db)
    added = [f"{what}: {', '.join(names)}." for what, names in (
        ('New routes', [r.name for slug, r in new.routes.items() if slug not in have.routes]),
        ('New segments', [s.name for slug, s in new.segments.items() if slug not in have.segments])) if names]
    return ' '.join(added) or 'The data of some routes is newer.'


def run_check(db, fetch=None):
    """check(), logged on Settings → Status and logs and kept in ZwiftCheck. Never raises: a check that fails keeps the routes and says why."""
    from services import tasks
    task_id = tasks.start(db, 'zwift_routes_check', 'New Zwift routes')
    result = error = None
    try:
        result = check(db, fetch)
    except CheckFailed as e:
        db.rollback()
        error = f'{e}. The routes did not change.'
    except Exception as e:
        db.rollback()
        log.warning('The check for new Zwift routes failed', exc_info=True)
        error = f'The check failed ({e.__class__.__name__}: {str(e)[:200]}).'
    db.execute('INSERT OR REPLACE INTO ZwiftCheck (id, checkedAt, result, error) VALUES (1, ?, ?, ?)',
               [datetime.now(timezone.utc).isoformat(timespec='seconds'), result, error])
    db.commit()
    tasks.finish(db, task_id, result, error)
    return result
