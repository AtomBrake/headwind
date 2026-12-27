"""The auto-import folder: any activity file that appears in the folder HEADWIND_IMPORT_DIR names is imported, as an upload on the Import page
would be. It covers whatever can save its files to a folder (Wahoo and TrainerRoad through their export to Dropbox, Zwift's own folder, a
Syncthing share or a NAS directory) with no need for their APIs.

The worker's loop in app.py (_import_folder) looks every POLL_S seconds, or straight away after the Import page's Check now (WAKE). It doesn't
use inotify, which doesn't fire on network mounts. A file is read once it has stopped changing: the same size and modified time as at the last
look, which was at least QUICK_S seconds before. Sync tools write a hidden temporary file and rename it when it's whole, and hidden files and
folders are never read, so a half-synced file waits.

Each file goes through routes/import_rides (_process_single_file, or _process_generic_zip for a zip), so duplicates, weather, segments, Home
Assistant and the rest happen as for an upload. Then it moves to imported/ or failed/ inside the folder, keeping its subfolder. ImportFolderFile
remembers every file read (path, size, modified time), so a folder Headwind can't move files out of (read-only, or a mirror that brings them
back) still has each one imported once. A Strava export zip isn't read here: it's a one-off with options to choose, on the Import page.

The folder is set only in the environment, not on a page: a page that could point Headwind at any folder on the server, and have it move files
out of it, is more than an import needs, and in Docker the folder has to be mounted anyway. Its files are the owner's."""
import json
import logging
import os
import time
import zipfile
from datetime import datetime, timezone

from services import bulk_jobs, jobs, startup_repairs

log = logging.getLogger(__name__)

ENV = 'HEADWIND_IMPORT_DIR'
POLL_S = 60                 # between looks
QUICK_S = 10                # Check now: two looks this far apart, so a file still being written waits
DONE_DIR, FAILED_DIR = 'imported', 'failed'
SHOWN = 10                  # files listed on the Import page
WAKE = jobs.Wake('import_folder')       # the Import page's Check now (routes/import_rides.folder_check_now) wakes the loop in app.py
HOLD = 'import_folder'                  # the Job row held while files are read (Watcher.run), so the Import page's import waits for them
_PARTIAL = ('.tmp', '.part', '.partial', '.crdownload', '.download', '~')


def folder():
    """The folder to watch, from the environment, or None when there's none."""
    path = (os.environ.get(ENV) or '').strip()
    return os.path.abspath(os.path.expanduser(path)) if path else None


def ensure_schema(db):
    """ImportFolder (one row: how the last look went) and ImportFolderFile (each file read). Every start
    (database._ensure_service_tables). Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ImportFolder (
        id        INTEGER PRIMARY KEY CHECK (id = 1),
        riderId   INTEGER,                      -- no longer read: the athlete the mode with several athletes picked
        lookedAt  TEXT,                         -- the last look at the folder (UTC)
        error     TEXT                          -- why the last look couldn't read the folder; NULL when it could
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS ImportFolderFile (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        path       TEXT NOT NULL,               -- inside the folder, with / between folders, where it was found
        size       INTEGER NOT NULL,
        mtimeNs    INTEGER NOT NULL,
        status     TEXT NOT NULL,               -- imported | skipped | failed
        result     TEXT,                        -- one line: what happened
        activityId TEXT,                        -- the activity it became (or was already), when one file made one
        movedTo    TEXT,                        -- where it went inside the folder; NULL when it couldn't be moved
        riderId    INTEGER,
        at         TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_importfolderfile_seen ON ImportFolderFile(path, size, mtimeNs)')


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def rider_id(db):
    """The athlete the folder imports for: the owner."""
    from services.whose import owner_rider_id
    return owner_rider_id()


def _readable(name):
    from services.parser import ACTIVITY_EXTENSIONS
    low = name.lower()
    if name.startswith('.') or low.endswith(_PARTIAL):
        return False
    return low.endswith(ACTIVITY_EXTENSIONS) or low.endswith('.zip')


def look(root):
    """{path inside root: (size, mtime_ns)} of each activity file under root: not in imported/ or failed/ at its top, nor in a hidden folder (a
    sync tool's .stfolder, .stversions or .dropbox.cache). Raises OSError when root can't be read."""
    found = {}
    os.listdir(root)                                    # an error now, not an empty folder, when it's missing or can't be read
    for here, dirs, files in os.walk(root):
        rel_here = os.path.relpath(here, root)
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and not (rel_here == '.' and d in (DONE_DIR, FAILED_DIR)))
        for name in files:
            if not _readable(name):
                continue
            full = os.path.join(here, name)
            try:
                st = os.stat(full)
            except OSError:
                continue                                # gone between the listing and now
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root).replace(os.sep, '/')
            found[rel] = (st.st_size, st.st_mtime_ns)
    return found


def _seen(db, rel, size, mtime_ns):
    return db.execute('SELECT 1 FROM ImportFolderFile WHERE path=? AND size=? AND mtimeNs=?', [rel, size, mtime_ns]).fetchone() is not None


def _events(gen):
    """The events an import generator yields, as dicts."""
    for item in gen:
        if item.startswith('data: '):
            yield json.loads(item[len('data: '):])


def _plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def read_file(db, root, rel, rid):
    """Import one file. Returns (status, result, activity id or None). Never raises."""
    from routes import import_rides
    from services.limits import check_zip
    full = os.path.join(root, *rel.split('/'))
    name = os.path.basename(rel)
    try:
        if name.lower().endswith('.zip'):
            with zipfile.ZipFile(full) as zf:
                check_zip(zf)
                names = set(zf.namelist())
                if 'activities.csv' in names:
                    return 'failed', 'This is a Strava export. Import it on the Import page, which has the options for it', None
                done = None
                for ev in _events(import_rides._process_generic_zip(zf, names, rid)):
                    if ev.get('complete'):
                        done = ev
            if done is None:
                return 'failed', 'Headwind could not read this file', None
            imported, skipped, changed, errors = (done.get(k) or 0 for k in ('imported', 'skipped', 'changed', 'errors'))
            parts = [f'{imported:,} imported'] if imported else []
            if skipped:
                parts.append(f'{skipped:,} already here')
            if changed:
                parts.append(f'{changed:,} different from the saved activities (see To review)')
            if errors:
                parts.append(f"{_plural(errors, 'file')} that Headwind could not read")
            if not (imported or skipped or changed):
                return 'failed', '; '.join(parts) or 'There are no activity files in it', None
            return ('imported' if imported else 'skipped'), '; '.join(parts), None

        done, error = None, None
        for ev in _events(import_rides._process_single_file(full, name, rid)):
            if ev.get('error'):
                error = ev['error']
            if ev.get('complete'):
                done = ev
        if error or done is None or done.get('errors'):
            return 'failed', error or 'Headwind could not read this file', None
        act_id = (done.get('activity') or {}).get('id')
        if (done.get('duplicate') or {}).get('parked'):        # the same activity from another device or service: one is kept
            if done.get('imported'):
                return 'imported', 'Imported. The old copy is now a second recording of this activity', act_id
            return 'skipped', 'Already here from a different source, and now a second recording of that activity', act_id
        if done.get('imported'):
            return 'imported', 'Imported', act_id
        if done.get('changed'):
            return 'skipped', 'Already here, but different from the saved activity. See To review', act_id
        return 'skipped', 'Already here', act_id
    except zipfile.BadZipFile:
        return 'failed', 'This is not a valid zip file', None
    except Exception as e:
        log.error('Auto-import folder: %s failed', rel, exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass
        return 'failed', str(e)[:200] or 'Failed', None


def _move(root, rel, status):
    """Into imported/ or failed/ at the top of root, in the same subfolder, under a new name when one is there already. Returns where it went
    (inside root), or None when it can't be moved (a read-only folder)."""
    sub = FAILED_DIR if status == 'failed' else DONE_DIR
    src = os.path.join(root, *rel.split('/'))
    dest_rel = f'{sub}/{rel}'
    dest = os.path.join(root, *dest_rel.split('/'))
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        stem, ext = _split_ext(dest)
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = f'{stem} ({n}){ext}'
        os.replace(src, dest)
        return os.path.relpath(dest, root).replace(os.sep, '/')
    except OSError as e:
        log.warning('Auto-import folder: could not move %s to %s/ (%s); it stays, remembered as read', rel, sub, e)
        return None


def _split_ext(path):
    low = path.lower()
    for double in ('.fit.gz', '.gpx.gz', '.tcx.gz'):
        if low.endswith(double):
            return path[:-len(double)], path[-len(double):]
    return os.path.splitext(path)


class Watcher:
    """What the loop keeps between looks: the files seen last time and their sizes."""

    def __init__(self):
        self.last = {}

    def run(self, db, quick=False, sleep=time.sleep):
        """One look, and the import of each file that hasn't changed since the one before. quick (Check now): look twice, QUICK_S apart, so a
        file that's been sitting there needn't wait for the next look. Returns the number of files read."""
        root = folder()
        if not root:
            return 0
        try:
            if quick:
                self.last = look(root)
                sleep(QUICK_S)
            now = look(root)
        except OSError as e:
            self._looked(db, f'Headwind cannot read the folder: {e.strerror or e}')
            return 0
        ready = sorted((rel for rel, sig in now.items() if self.last.get(rel) == sig), key=lambda r: (now[r][1], r))
        self.last = now
        ready = [rel for rel in ready if not _seen(db, rel, *now[rel])]     # read before and couldn't be moved: once is enough
        # One import at a time, both ways: these wait for the next look while the Import page's (or a change to many activities) runs, and the page's waits while these are
        # read (HOLD, which its enqueue looks for). Taken only with files to read, so a quiet folder adds no Job row a minute.
        held = jobs.hold(db, HOLD, also=('import', bulk_jobs.KIND, startup_repairs.JOB)) if ready else None
        if ready and held is None:
            self._looked(db, None)
            return 0
        rid = rider_id(db)
        counts = {'imported': 0, 'skipped': 0, 'failed': 0}
        error = None
        try:
            for rel in ready:
                size, mtime_ns = now[rel]
                status, result, act_id = read_file(db, root, rel, rid)
                moved = _move(root, rel, status)
                db.execute('''INSERT INTO ImportFolderFile (path, size, mtimeNs, status, result, activityId, movedTo, riderId, at)
                              VALUES (?,?,?,?,?,?,?,?,?)''', [rel, size, mtime_ns, status, result, act_id, moved, rid, _now()])
                db.commit()
                self.last.pop(rel, None)
                counts[status] += 1
                log.info('Auto-import folder: %s: %s (%s)', rel, status, result)
        except Exception as e:
            error = str(e) or type(e).__name__
            raise
        finally:
            if held is not None:
                db.rollback()                           # what a failed file left half-written: the Job row's finish mustn't commit it
                jobs.finish(db, held, error)
        self._looked(db, None)
        n = sum(counts.values())
        if n:
            from services import tasks
            said = [f"{counts['imported']:,} imported"] if counts['imported'] else []
            if counts['skipped']:
                said.append(f"{counts['skipped']:,} already here")
            if counts['failed']:
                said.append(f"{counts['failed']:,} not imported (moved to {FAILED_DIR}/)")
            tasks.record(db, 'import_folder', 'Auto-import folder', f"{_plural(n, 'file')}: " + ', '.join(said),
                         status='failed' if counts['failed'] and not (counts['imported'] or counts['skipped']) else 'done')
            db.commit()
        return n

    def _looked(self, db, error):
        db.execute('''INSERT INTO ImportFolder (id, lookedAt, error) VALUES (1, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET lookedAt = excluded.lookedAt, error = excluded.error''', [_now(), error])
        db.commit()


def status(db):
    """For the Import page: None when no folder is set, else the folder, the athlete, the last look, totals and the latest files."""
    root = folder()
    if not root:
        return None
    row = db.execute('SELECT lookedAt, error FROM ImportFolder WHERE id = 1').fetchone()
    totals = {r[0]: r[1] for r in db.execute('SELECT status, COUNT(*) FROM ImportFolderFile GROUP BY status')}
    files = [dict(r) for r in db.execute('''SELECT f.path, f.status, f.result, f.activityId, f.movedTo, f.at, a.name AS activityName
                                            FROM ImportFolderFile f LEFT JOIN Activity a ON a.id = f.activityId
                                            ORDER BY f.id DESC LIMIT ?''', [SHOWN])]
    return {'path': root, 'riderId': rider_id(db), 'lookedAt': row['lookedAt'] if row else None, 'error': row['error'] if row else None,
            'imported': totals.get('imported', 0), 'skipped': totals.get('skipped', 0), 'failed': totals.get('failed', 0),
            'files': files, 'poll_s': POLL_S}
