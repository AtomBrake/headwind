"""The file each activity came in, kept as it was: a FIT, GPX or TCX (or Strava's app JSON), gzipped, one per activity, beside the database in
originals/ (like rideimg/, services/photos.py), so it lives in the Docker data volume. Settings → Backup and export turns keeping them on or off
(Settings.keepOriginals: NULL or 1 on, the default; 0 off); a backup carries them when its box is ticked.

Every way a file arrives goes through here: an upload, the import folder and a ride from the phone (routes/import_rides._insert, after
services/parser.parse_activity_file attached the bytes with attach()), the Strava export, the Garmin sync (services/garmin.save_activity) and
a walk or run from the phone (services/workouts.save_from_gpx). Strava's FIT written as a Ruby string is kept as the FIT it holds, and a FIT
named .bin as a .fit: what another app can open.

The activity's page offers it as Download original, saying what has changed here since it came in (asSaved: the name, sport, start and length
it was saved with). One that wasn't kept (from before, or kept off) can still come from where it came from: Garmin, which keeps every upload,
or the Strava export Headwind kept (fetch()).

An original goes when its activity has gone for good: sweep() (hourly, with Recently deleted's purge) removes each one whose id is neither an
activity nor a copy set aside or in Recently deleted, so restoring one brings its file back with it, and a file nothing names."""
import gzip
import hashlib
import json
import logging
import os
import re

from services.parser import Original      # the parser puts one on each activity it reads, and imports nothing of this

log = logging.getLogger(__name__)

FOLDER = 'originals'
FORMATS = ('fit', 'gpx', 'tcx', 'json')
NAME_RE = re.compile(r'^[A-Za-z0-9_-]{1,140}\.(?:fit|gpx|tcx|json)\.gz$')
MIME = {'fit': 'application/vnd.ant.fit', 'gpx': 'application/gpx+xml', 'tcx': 'application/vnd.garmin.tcx+xml', 'json': 'application/json'}
LABEL = {'fit': 'FIT', 'gpx': 'GPX', 'tcx': 'TCX', 'json': 'Strava JSON'}



def make(kind, data, name=None):
    """An Original of these bytes, or None for a kind that isn't one of FORMATS. Strava's FIT written as a Ruby string becomes the FIT itself."""
    if kind not in FORMATS or not data:
        return None
    if kind == 'fit' and data.lstrip()[:2] == b'["':
        try:
            from services.parser import unescape_ruby_fit
            data = unescape_ruby_fit(data)
        except ValueError:
            pass
    return Original(kind, data, os.path.basename(name or '') or None)


def attach(act, kind, data, name=None):
    """Put the file an activity was read from on it (act['_original']), for keep() once it's saved. kind: 'fit', 'gpx', 'tcx' or 'json'.
    Returns act."""
    o = make(kind, data, name) if act else None
    if o:
        act['_original'] = o
    return act


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityOriginal (
        activityId TEXT PRIMARY KEY,
        file       TEXT NOT NULL,                   -- in originals/: <id>_<hash>.<format>.gz
        format     TEXT NOT NULL,                   -- fit, gpx, tcx or json
        name       TEXT,                            -- what it was called when it came in
        bytes      INTEGER,                         -- its size unzipped
        stored     INTEGER,                         -- its size on disk
        asSaved    TEXT,                            -- JSON: the name, sport, start and length the activity was saved with (changes())
        keptAt     TEXT DEFAULT (datetime('now'))
    )''')


def folder(db_path):
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), FOLDER)


def _db_path(db):
    return db.execute('PRAGMA database_list').fetchone()[2]


def enabled(db):
    """Keeping originals is on: Settings.keepOriginals NULL (never set) or 1."""
    try:
        r = db.execute('SELECT keepOriginals FROM Settings WHERE id=1').fetchone()
    except Exception:                                    # a database from before the column (a step not yet run)
        return True
    return not r or r[0] is None or bool(r[0])


def _file_name(act_id, fmt):
    safe = re.sub(r'[^A-Za-z0-9_-]', '_', str(act_id))[:100]
    return f"{safe}_{hashlib.sha1(str(act_id).encode()).hexdigest()[:8]}.{fmt}.gz"


_FACTS = ('name', 'sportType', 'startDateLocal', 'distance', 'elapsedTime')


def keep(db, act_id, act, facts=None):
    """Keep the file attached to this parsed activity (attach) as activity act_id's original, when keeping them is on and it has none yet.
    Call once the activity is saved, inside its transaction. facts: what the file says (name, sportType, startDateLocal, distance,
    elapsedTime), for one saved before (an export imported again), where the saved row may have been changed since; the saved row when None.
    Never raises: an import doesn't fail for want of a copy. Returns True if kept."""
    o = (act or {}).get('_original')
    if not isinstance(o, Original) or not o.data:
        return False
    o = make(o.fmt, o.data, o.name)                         # Strava's FIT written as text: the FIT itself
    if not o:
        return False
    try:
        if not enabled(db) or db.execute('SELECT 1 FROM ActivityOriginal WHERE activityId=?', [str(act_id)]).fetchone():
            return False
        row = db.execute(f"SELECT {', '.join(_FACTS)} FROM Activity WHERE id=?", [str(act_id)]).fetchone()
        if not row:
            return False
        if facts is not None:
            row = {k: facts.get(k) for k in _FACTS}
        d = folder(_db_path(db))
        os.makedirs(d, exist_ok=True)
        name = _file_name(act_id, o.fmt)
        tmp = os.path.join(d, '.' + name + '.part')
        with open(tmp, 'wb') as f:
            f.write(gzip.compress(o.data, compresslevel=6, mtime=0))
        os.replace(tmp, os.path.join(d, name))
        db.execute('INSERT OR REPLACE INTO ActivityOriginal (activityId, file, format, name, bytes, stored, asSaved) VALUES (?,?,?,?,?,?,?)',
                   [str(act_id), name, o.fmt, o.name, len(o.data), os.path.getsize(os.path.join(d, name)), json.dumps(dict(row))])
        return True
    except Exception:
        log.warning('Keeping the original file of activity %s failed: it is saved without one', act_id, exc_info=True)
        return False


def get(db, act_id):
    """The ActivityOriginal row of a kept one, or None."""
    return db.execute('SELECT * FROM ActivityOriginal WHERE activityId=?', [str(act_id)]).fetchone()


def changes(row, activity):
    """What's different about the activity now from when its original came in, in words ('the name', 'the sport', 'the start time', 'its length:
    cropped or trimmed'), from the row's asSaved; [] for nothing, None when not known (an original fetched from Garmin or Strava)."""
    try:
        was = json.loads(row['asSaved']) if row and row['asSaved'] else None
    except ValueError:
        was = None
    if not was:
        return None
    out = []
    if (was.get('name') or '') != (activity['name'] or ''):
        out.append('the name')
    if was.get('sportType') != activity['sportType']:
        out.append('the sport')
    if str(was.get('startDateLocal') or '')[:16] != str(activity['startDateLocal'] or '')[:16]:
        out.append('the start time')
    d0, d1 = was.get('distance') or 0, activity['distance'] or 0
    e0, e1 = was.get('elapsedTime') or 0, activity['elapsedTime'] or 0
    if abs(d0 - d1) > max(50, 0.01 * d0) or abs(e0 - e1) > 60:
        out.append('its length (cropped or trimmed)')
    return out


def read(db, row):
    """The kept file's bytes, unzipped, or None when it isn't on disk (a backup restored without its originals)."""
    try:
        with open(os.path.join(folder(_db_path(db)), row['file']), 'rb') as f:
            return gzip.decompress(f.read())
    except (OSError, EOFError, gzip.BadGzipFile):
        log.warning('The original file of activity %s could not be read', row['activityId'], exc_info=True)
        return None


# ── One not kept: from where it came from ─────────────────────────────────

def source(db, activity, garmin_on=None):
    """Where Download original would get this activity's file: 'kept', 'garmin' (an activity synced from Garmin, which keeps every upload, while
    Garmin is connected), 'strava' (one from the Strava export Headwind kept), or None. Cheap enough for every page: no download or zip read."""
    if get(db, activity['id']):
        return 'kept'
    aid = str(activity['id'])
    if aid.startswith('garmin_') and activity['source'] != 'manual':
        if garmin_on is None:
            from services import garmin
            garmin_on = garmin.connected(db.execute('SELECT garminEmail, garminPassword FROM Settings WHERE id=1').fetchone())
        return 'garmin' if garmin_on else None
    if aid.isdigit() and activity['riderId'] is not None:
        from services import strava_export
        if db.execute('SELECT 1 FROM StravaExport WHERE riderId=?', [activity['riderId']]).fetchone() and \
                os.path.isfile(strava_export.path_for(_db_path(db), activity['riderId'])):
            return 'strava'
    return None


def fetch(db, activity):
    """(Original, the ActivityOriginal row or None) for Download original: the kept file, else Garmin's upload, else the Strava export's file.
    (None, None) when there's none; raises for a Garmin that can't be reached, for the page to say so."""
    row = get(db, activity['id'])
    if row:
        data = read(db, row)
        return (Original(row['format'], data, row['name']), row) if data else (None, None)
    where = source(db, activity)
    if where == 'garmin':
        return _from_garmin(str(activity['id'])[len('garmin_'):]), None
    if where == 'strava':
        return _from_strava(db, activity), None
    return None, None


def _from_garmin(garmin_id):
    import io
    import zipfile
    from services import garmin
    api = garmin._client()
    zip_bytes = api.download_activity(garmin_id, dl_fmt=api.ActivityDownloadFormat.ORIGINAL)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        name = next((n for n in names if n.lower().endswith('.fit')), None) or \
            next((n for n in names if n.lower().rsplit('.', 1)[-1] in ('gpx', 'tcx')), None)
        if not name:
            return None
        return Original(name.lower().rsplit('.', 1)[-1], zf.read(name), os.path.basename(name))


def _from_strava(db, activity):
    """The activity's file from the rider's kept Strava export: activities.csv names it (Filename), by Strava's activity id, which is ours."""
    import csv
    import io
    import zipfile
    from services import strava_export
    from services.parser import sniff
    from services.limits import safe_gunzip, safe_zip_read
    with zipfile.ZipFile(strava_export.path_for(_db_path(db), activity['riderId'])) as zf:
        if 'activities.csv' not in zf.namelist():
            return None
        rows = csv.DictReader(io.StringIO(safe_zip_read(zf, 'activities.csv').decode('utf-8-sig', errors='replace')))
        filename = next(((r.get('Filename') or '').strip() for r in rows if str(r.get('Activity ID', '')).strip() == str(activity['id'])), '')
        if not filename or filename not in zf.namelist():
            return None
        data = safe_zip_read(zf, filename)
    if filename.endswith('.gz'):
        data = safe_gunzip(data)
    n = filename[:-3] if filename.endswith('.gz') else filename
    kind = next((k for k in FORMATS if n.lower().endswith('.' + k)), None) or sniff(data)
    return make(kind, data, n)


# ── Clearing up ─────────────────────────────────────────────────────────

_LIVE_SQL = '''activityId IN (SELECT id FROM Activity)
               OR activityId IN (SELECT id FROM ActivityDuplicate WHERE rowJson IS NOT NULL AND rowJson <> '{}')'''


def sweep(db):
    """Remove the originals of activities gone for good (deleted past Recently deleted, a copy set aside then discarded, an athlete deleted),
    the rows of files that aren't on disk (a backup restored without them), and files no row names (left by an import that failed after writing
    one), once they're an hour old. Commits. Returns how many files went."""
    d = folder(_db_path(db))
    gone = db.execute(f'SELECT activityId, file FROM ActivityOriginal WHERE NOT ({_LIVE_SQL})').fetchall()
    db.executemany('DELETE FROM ActivityOriginal WHERE activityId=?', [[r[0]] for r in gone])
    missing = [r[0] for r in db.execute('SELECT activityId, file FROM ActivityOriginal') if not os.path.isfile(os.path.join(d, r[1]))]
    db.executemany('DELETE FROM ActivityOriginal WHERE activityId=?', [[m] for m in missing])
    db.commit()
    n = _remove(d, [r[1] for r in gone])
    if os.path.isdir(d):
        import time
        named = {r[0] for r in db.execute('SELECT file FROM ActivityOriginal')}
        strays = [f for f in os.listdir(d) if f not in named and time.time() - os.path.getmtime(os.path.join(d, f)) > 3600]
        n += _remove(d, strays)
    if n or missing:
        log.info('Original files: %d removed with their activities or unnamed, %d rows of files not on disk dropped', n, len(missing))
    return n


def _remove(d, names):
    n = 0
    for name in names:
        if os.path.basename(name or '..') != name:     # from a restored database: never a way out of the folder
            log.warning('Not one of the original files, left alone: %r', name)
            continue
        try:
            os.remove(os.path.join(d, name))
            n += 1
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning('Could not remove the original file %s (%s): it goes at the next sweep', name, e)
    return n


def usage(db):
    """(how many kept, their size on disk in bytes)."""
    r = db.execute('SELECT COUNT(*), COALESCE(SUM(stored), 0) FROM ActivityOriginal').fetchone()
    return r[0], r[1]


def delete_all(db):
    """Every kept original, rows and files (Settings: Delete the kept files). Commits. Returns how many."""
    names = [r[0] for r in db.execute('SELECT file FROM ActivityOriginal')]
    db.execute('DELETE FROM ActivityOriginal')
    db.commit()
    return _remove(folder(_db_path(db)), names)


def set_enabled(db, on):
    db.execute('UPDATE Settings SET keepOriginals=? WHERE id=1', [1 if on else 0])
