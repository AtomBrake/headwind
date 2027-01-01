"""Making a backup, and safe backup staging + restore. Uploads never choose their own filesystem paths, zips are read member-by-member
with size limits, and the live database is replaced through SQLite's backup API (atomic, WAL-aware, no file swap)."""
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime
from services import downloads, settings_pages
from services import streams as _streams

MAX_DB_BYTES = 2 * 1024 ** 3
MAX_AVATAR_BYTES = 5 * 1024 ** 2
MAX_AVATARS = 500
REQUIRED_TABLES = {'Rider', 'Activity', 'Settings'}
_AVATAR_RE = re.compile(r'^avatars/(rider_\d+(?:_[0-9a-f]{16})?\.(?:jpg|png|gif|webp))$')      # services/friend_avatars.NAME_RE
_FOODIMG_RE = re.compile(r'^foodimg/([A-Za-z0-9_.-]{1,120}\.(?:jpg|png|gif|webp))$')
_BIKEIMG_RE = re.compile(r'^bikeimg/((?:bike|kit)_\d+_[a-f0-9]{8}\.jpg)$')     # bikes' and kit's pictures (services/gear.save_photo)
MAX_BIKEIMGS = 2_000
MAX_BIKEIMG_BYTES = 15 * 1024 ** 2
_RIDEIMG_RE = re.compile(r'^rideimg/(act_[a-f0-9]{12}(?:(?:_t)?\.jpg|\.mp4))$')    # activity photos, their thumbnails and videos (services/photos.py)
MAX_RIDEIMGS = 100_000
MAX_RIDEIMG_BYTES = 15 * 1024 ** 2
MAX_RIDEVID_BYTES = 200 * 1024 ** 2                    # services/photos.MAX_VIDEO_BYTES
MAX_FOODIMGS = 50_000
_ORIGINAL_RE = re.compile(r'^originals/([A-Za-z0-9_-]{1,140}\.(?:fit|gpx|tcx|json)\.gz)$')    # the files activities came in (services/originals.py)
MAX_ORIGINALS = 500_000
MAX_ORIGINAL_BYTES = 100 * 1024 ** 2
MAX_FOODIMG_BYTES = 10 * 1024 ** 2
MIN_FREE = 1024 ** 3              # bytes left on the disk while a backup is unpacked
MAX_GROWTH = 50                   # the contents, as a multiple of the upload: photos do not get smaller, and a database gets about 3 times smaller ...
GROWTH_FREE = 1024 ** 3           # ... on top of this
SECRETS_KEY = '.secrets_key'      # in a backup made with "include the secrets key" (services/vault.py)


class BackupError(Exception):
    pass


KIND = 'backup'                 # its job in services/downloads.py
_FOLDERS = (('avatars', _AVATAR_RE), ('foodimg', _FOODIMG_RE), ('bikeimg', _BIKEIMG_RE), ('rideimg', _RIDEIMG_RE), ('originals', _ORIGINAL_RE))


def files(database, avatar_dir, only=None, originals=True):
    """(path, name in the zip) of every photo a restore reads back, from the folders beside `database`. Only names it accepts, so nothing
    else lying in those folders (an earlier backup among them) goes in. only: {folder: names}, the files to take (athlete_data.files);
    every one there is when None. originals: the files activities came in too (services/originals.py), as the backup's box says."""
    base = os.path.dirname(os.path.abspath(database))
    out = []
    for folder, pattern in _FOLDERS:
        if folder == 'originals' and not originals:
            continue
        src = avatar_dir if folder == 'avatars' else os.path.join(base, folder)
        if os.path.isdir(src):
            names = os.listdir(src) if only is None else (only.get(folder) or ())
            for name in sorted(names):
                path = os.path.join(src, name)
                if pattern.match(f'{folder}/{name}') and os.path.isfile(path):
                    out.append((path, f'{folder}/{name}'))
    return out


def start(database, avatar_dir, key=None, originals=True, script=None):
    """Queue a backup, for Settings' Make backup and for a script (routes/backup_api.py), and return its job's id, or None when one is already
    being made. key: the secrets key's path, to put it in. script: the name of the backup token that asked, or None; a script never gets the
    key, and only a failure is notified for one, as it fetches the file itself."""
    from flask import url_for
    if script is not None and key:
        raise ValueError('a script cannot get the secrets key')
    name = f"headwind-backup{'-with-secrets' if key else ''}-{datetime.now():%Y-%m-%d}.zip"
    args = {'database': database, 'avatars': avatar_dir, 'key': key, 'originals': originals}
    if script is not None:
        args['script'] = script
    return downloads.start(KIND, 'Backup', args, name, settings_pages.path('backup'), url_for('settings.backup_download', name=name),
                           notify=True if script is None else 'failed')


def by_script(db, job_id):
    """Whether this job is a backup a script started: the only ones a script may see."""
    from services import jobs
    job = jobs.get(db, job_id)
    return bool(job and job['kind'] == f'download:{KIND}' and job['args']['make'].get('script') is not None and not job['args']['make'].get('key'))


@downloads.maker(KIND)
def _make(args, work_dir, report):
    return build(args['database'], work_dir, args['avatars'], key=args.get('key'), report=report, originals=args.get('originals', True))


def build(database, work_dir, avatar_dir, key=None, report=lambda text, pct=None: None, photos=None, originals=True):
    """Write the backup zip into work_dir and return its path: a snapshot of the database through SQLite's backup API, the photos, and
    the secrets key when `key` (its path) is given. report(text, pct) is told how far it's got. photos: (path, name in the zip) of the
    ones to add (files(..., only=...)); every one beside the database when None, the activities' original files too when originals."""
    report('Copying the database')
    snap = os.path.join(work_dir, 'headwind.db')
    src = sqlite3.connect(database, timeout=60)
    dst = sqlite3.connect(snap)
    try:
        src.backup(dst)
    finally:
        src.close()
    try:
        dst.execute('PRAGMA journal_mode = DELETE')     # one file, nothing left in a -wal beside it
        dst.execute('UPDATE Settings SET garminPassword=NULL')     # an older install's, not yet swapped for tokens (services/garmin._client)
        downloads.forget_unfinished(dst)                # this backup's own job, still running in the copy
        dst.commit()
    finally:
        dst.close()
    photos = list(files(database, avatar_dir, originals=originals) if photos is None else photos)
    zip_path = os.path.join(work_dir, 'headwind-backup.zip')
    # Level 1: on a 1.5 GB database the default level took about 60 s and this 7 s, for a zip 13% bigger. Photos are JPEGs already:
    # stored as they are, as deflating them again only costs time.
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        report('The database copy is complete: compressing it')
        zf.write(snap, 'headwind.db')
        os.remove(snap)
        if key:
            zf.write(key, SECRETS_KEY)
        for i, (path, name) in enumerate(photos, 1):
            zf.write(path, name, compress_type=zipfile.ZIP_STORED if name.endswith(('.jpg', '.gz', '.mp4')) else None)
            if i % 25 == 0 or i == len(photos):
                report(f'Database copied, files {i:,} of {len(photos):,}', round(i / len(photos) * 100))
    return zip_path


def _copy_member(zf, info, dest, limit):
    if info.file_size > limit:
        raise BackupError(f'{info.filename} is too large')
    if shutil.disk_usage(os.path.dirname(dest)).free < info.file_size + MIN_FREE:
        raise BackupError('There is not enough space on the disk for the contents of this backup.')
    written = 0
    with zf.open(info) as src, open(dest, 'wb') as out:
        while chunk := src.read(1 << 20):
            written += len(chunk)
            if written > min(limit, info.file_size):   # trust the stream, not the zip header
                raise BackupError(f'{info.filename} is too large')
            out.write(chunk)


def stage_upload(file_storage):
    """Save an uploaded .db or backup .zip under a fresh temp dir with generated names.
    Returns (tmp_dir, db_path, assets) where assets maps 'avatars'/'foodimg'/'bikeimg'/'rideimg'/'originals' to staged dirs (None for a bare .db), and
    'secrets_key' to the key's bytes when the backup includes it. Caller must shutil.rmtree(tmp_dir)."""
    tmp_dir = tempfile.mkdtemp(prefix='hw-restore-')
    try:
        upload = os.path.join(tmp_dir, 'upload.bin')
        file_storage.save(upload)
        db_path = os.path.join(tmp_dir, 'staged.db')
        if not zipfile.is_zipfile(upload):
            os.replace(upload, db_path)
            return tmp_dir, db_path, {}
        av_dir = os.path.join(tmp_dir, 'avatars')
        fi_dir = os.path.join(tmp_dir, 'foodimg')
        bi_dir = os.path.join(tmp_dir, 'bikeimg')
        ri_dir = os.path.join(tmp_dir, 'rideimg')
        or_dir = os.path.join(tmp_dir, 'originals')
        os.makedirs(or_dir)
        os.makedirs(av_dir)
        os.makedirs(fi_dir)
        os.makedirs(bi_dir)
        os.makedirs(ri_dir)
        found_db, n_av, n_fi, n_bi, n_ri, n_or = False, 0, 0, 0, 0, 0
        key = None
        with zipfile.ZipFile(upload) as zf:
            if sum(i.file_size for i in zf.infolist()) > os.path.getsize(upload) * MAX_GROWTH + GROWTH_FREE:     # _copy_member holds each to its size
                raise BackupError('The contents of this zip are too large for its size.')
            for info in zf.infolist():
                if info.filename == 'headwind.db':
                    _copy_member(zf, info, db_path, MAX_DB_BYTES)
                    found_db = True
                elif (m := _AVATAR_RE.match(info.filename)):
                    n_av += 1
                    if n_av > MAX_AVATARS:
                        raise BackupError('too many avatar files')
                    _copy_member(zf, info, os.path.join(av_dir, m.group(1)), MAX_AVATAR_BYTES)
                elif (m := _FOODIMG_RE.match(info.filename)):
                    n_fi += 1
                    if n_fi > MAX_FOODIMGS:
                        raise BackupError('too many food images')
                    _copy_member(zf, info, os.path.join(fi_dir, m.group(1)), MAX_FOODIMG_BYTES)
                elif (m := _BIKEIMG_RE.match(info.filename)):
                    n_bi += 1
                    if n_bi > MAX_BIKEIMGS:
                        raise BackupError('too many bike pictures')
                    _copy_member(zf, info, os.path.join(bi_dir, m.group(1)), MAX_BIKEIMG_BYTES)
                elif (m := _RIDEIMG_RE.match(info.filename)):
                    n_ri += 1
                    if n_ri > MAX_RIDEIMGS:
                        raise BackupError('too many activity photos')
                    _copy_member(zf, info, os.path.join(ri_dir, m.group(1)), MAX_RIDEVID_BYTES if m.group(1).endswith('.mp4') else MAX_RIDEIMG_BYTES)
                elif (m := _ORIGINAL_RE.match(info.filename)):
                    n_or += 1
                    if n_or > MAX_ORIGINALS:
                        raise BackupError('too many original activity files')
                    _copy_member(zf, info, os.path.join(or_dir, m.group(1)), MAX_ORIGINAL_BYTES)
                elif info.filename == SECRETS_KEY and info.file_size <= 1024:
                    key = zf.read(info)[:1024]
                # anything else in the archive is ignored
        if not found_db:
            raise BackupError('This is not a Headwind backup: headwind.db is not in the zip.')
        os.remove(upload)
        return tmp_dir, db_path, {'avatars': av_dir, 'foodimg': fi_dir, 'bikeimg': bi_dir, 'rideimg': ri_dir, 'originals': or_dir, 'secrets_key': key}
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def validate(db_path):
    """Returns rider_count; raises BackupError if the file is not a sound Headwind database."""
    try:
        conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise BackupError('The database in this backup is damaged.')
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED_TABLES.issubset(tables):
                raise BackupError(f'This is not a Headwind backup. These tables are missing: {REQUIRED_TABLES - tables}')
            return conn.execute('SELECT COUNT(*) FROM Rider').fetchone()[0]
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        raise BackupError(f'Not a valid SQLite database: {e}')


SMOKE_QUERIES = (
    'SELECT id, name FROM Rider LIMIT 1',
    'SELECT id, riderId, startDateLocal, distance FROM Activity LIMIT 1',
    'SELECT activityId, data FROM ActivityStream LIMIT 1',
    'SELECT * FROM Settings LIMIT 1',
)


_CODE = "SELECT type, name, sql FROM sqlite_master WHERE type IN ('trigger', 'view')"


def _only_our_code(staged_db):
    """Leave only the triggers and views that this version makes in a database from a backup, each as it makes them. They are code: one that
    someone added would run here at each change from then on. Ours are read from a new database, made for it."""
    from flask import Flask
    from database import close_db, migrate_db
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(staged_db))) as d:
        app = Flask(__name__)
        app.config['DATABASE'] = os.path.join(d, 'new.db')
        app.teardown_appcontext(close_db)
        with app.app_context():
            migrate_db()
        with closing(sqlite3.connect(app.config['DATABASE'])) as new:
            ours = {(t, n): sql for t, n, sql in new.execute(_CODE)}
    with closing(sqlite3.connect(staged_db)) as db:
        have = {(t, n): sql for t, n, sql in db.execute(_CODE)}
        for (t, n), sql in have.items():
            if ours.get((t, n)) != sql:
                db.execute(f'DROP {t} IF EXISTS "{n.replace(chr(34), chr(34) * 2)}"')
        for t in ('view', 'trigger'):                       # a dropped view takes its triggers with it, so those are looked up again
            now = {(k, n) for k, n, _ in db.execute(_CODE)}
            for (k, n), sql in ours.items():
                if k == t and (k, n) not in now:
                    db.execute(sql)
        db.commit()


def _forget_file_jobs(db):
    """The backup's imports that wait for the worker: the uploads they name are not here. Does not commit."""
    which = "SELECT id FROM Job WHERE kind='import' AND state='queued'"
    db.execute(f'DELETE FROM JobEvent WHERE jobId IN ({which})')
    db.execute(f'DELETE FROM Job WHERE id IN ({which})')


def prepare(staged_db):
    """Migrate the *staged* database to the current schema and smoke-test it, so a backup this version can't use is
    rejected before anything live is touched. Run after validate(), before apply()."""
    from flask import Flask
    from database import close_db, get_db, migrate_db
    from services import best_times_redo, ebike_guess, startup_repairs, zwift_routes
    app = Flask(__name__)
    app.config['DATABASE'] = staged_db
    app.teardown_appcontext(close_db)
    try:
        with app.app_context():
            migrate_db()
            db = get_db()
            startup_repairs.settled(db)         # just done above: not again for one made in the middle of them
            for q in SMOKE_QUERIES:
                db.execute(q).fetchone()
            downloads.forget_unfinished(db)     # and their lines in the task log
            _forget_file_jobs(db)
            db.commit()
            best_times_redo.queue(db, stopped=True)   # one made while the best times were being worked out again: from the start
            ebike_guess.queue(db)                     # the rides it has that nobody looked at yet
            zwift_routes.queue(db)                    # likewise
        _only_our_code(staged_db)
    except Exception as e:
        raise BackupError(f'This backup is not compatible with this version of Headwind ({e}). Headwind did not change anything.')
    validate(staged_db)


_ACCESS = ('DeviceToken', 'FeedToken', 'SharedLink', 'LiveShare', 'LivePoint')


def _carry_access(live_db, staged_db):
    """Before a restore swaps staged_db in for live_db: the phones, friends' codes and links of this server in place of the backup's, so that what
    was revoked or stopped since the backup was made stays so, and a phone connected since stays connected. Only for a backup of this server (one of
    its tokens or its id for friends is in both): on a new server, those of the backup are the ones in use."""
    with closing(sqlite3.connect(live_db, timeout=60)) as live, closing(sqlite3.connect(staged_db)) as staged:
        tables = {r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table'")}

        def column(db, table, col):
            return {r[0] for r in db.execute(f'SELECT {col} FROM {table}') if r[0]}
        if 'Settings' not in tables or not any(
                column(live, t, c) & column(staged, t, c) for t, c in
                (('DeviceToken', 'tokenHash'), ('FeedToken', 'tokenHash'), ('SharedLink', 'tokenHash'), ('Settings', 'headwindId')) if t in tables):
            return
        for t in _ACCESS:
            if t not in tables:
                continue
            here = [r[1] for r in live.execute(f'PRAGMA table_info({t})')]
            cols = ', '.join(c for c in (r[1] for r in staged.execute(f'PRAGMA table_info({t})')) if c in here)
            rows = live.execute(f'SELECT {cols} FROM {t}').fetchall()
            staged.execute(f'DELETE FROM {t}')
            staged.executemany(f"INSERT INTO {t} ({cols}) VALUES ({', '.join('?' * (cols.count(',') + 1))})", rows)
        # Whose each code is, for a friend who is not in the backup or has another number there: the next sync finds out (feed_tokens.tie)
        friends = {tuple(r) for r in live.execute('SELECT id, url FROM Friend')} & {tuple(r) for r in staged.execute('SELECT id, url FROM Friend')}
        staged.execute(f"UPDATE FeedToken SET friendId=NULL WHERE friendId NOT IN ({','.join(str(int(i)) for i, _ in friends) or 'NULL'})"
                       if friends else 'UPDATE FeedToken SET friendId=NULL')
        staged.commit()


def apply(live_db, staged_db, assets, avatar_dest):
    """Snapshot the live DB to <live>.pre-restore (consistent, includes WAL), copy the photo files, and only then swap
    the (already migrated) staged DB in via the backup API in one atomic step. The DB swap is last on purpose: if
    anything earlier fails the live database has not been touched, so there is nothing to roll back."""
    snap = sqlite3.connect(live_db + '.pre-restore')
    live = sqlite3.connect(live_db, timeout=60)
    try:
        live.backup(snap)
    finally:
        snap.close()
        live.close()
    for key, dest in (('avatars', avatar_dest), ('foodimg', os.path.join(os.path.dirname(os.path.abspath(live_db)), 'foodimg')),
                      ('bikeimg', os.path.join(os.path.dirname(os.path.abspath(live_db)), 'bikeimg')),
                      ('rideimg', os.path.join(os.path.dirname(os.path.abspath(live_db)), 'rideimg')),
                      ('originals', os.path.join(os.path.dirname(os.path.abspath(live_db)), 'originals'))):
        src_dir = (assets or {}).get(key)
        if src_dir and os.path.isdir(src_dir):
            os.makedirs(dest, exist_ok=True)
            for name in os.listdir(src_dir):
                shutil.copy2(os.path.join(src_dir, name), os.path.join(dest, name))
    from services import backup_tokens, sessions
    backup_tokens.carry_over(live_db, staged_db)
    sessions.carry_over(live_db, staged_db)
    _carry_access(live_db, staged_db)
    src = sqlite3.connect(f'file:{staged_db}?mode=ro', uri=True)
    dst = sqlite3.connect(live_db, timeout=60)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def secrets_note(key=None):
    """After a restore has been applied and migrated: encrypt the secrets of a backup from before they were, and say which ones a backup
    from another server needs entered again (its keys and passwords are encrypted with the key beside the database it came from, which
    a backup leaves out unless asked; services/vault.py). `key`, the backup's own key when it included it, opens them to seal them again
    with this server's. None when there are none. Commits."""
    from database import get_db
    from services import vault
    if key:
        vault.rekey(get_db(), key)
    vault.seal_plain(get_db())
    lost = vault.unreadable(get_db())
    if not lost:
        return None
    return ('The backup came from another server, thus Headwind cannot read its saved keys and passwords here. Enter them again: '
            + '; '.join(lost) + f'. Or copy {vault.KEY_FILE} from the database folder of the old server to the database folder of this server, '
                                'and restart. As an alternative, make a backup on the old server with "Include the secrets key" selected, and '
                                'restore it here.')
