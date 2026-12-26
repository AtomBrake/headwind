"""Photos on an activity: one ActivityPhoto row per picture, the files beside the database in rideimg/ (like bikeimg/, services/gear.py).

Every picture is decoded and saved again as a JPEG, which drops its EXIF (where it was taken, the phone that took it), turned upright first so a
portrait shot doesn't come out on its side. Before it goes, the EXIF places the photo on the activity's map (place()): at its own GPS position
when that's near the track, or else at the point of the track where the athlete was when it was taken. The row keeps that point (lat, lng, and
placedBy: 'exif', 'time', or 'manual' for one put there by hand, upstream's words), and takenAt; a GPS position away from the track isn't kept. Each gets a full-size copy (`act_<hex>.jpg`, up to FULL px) and a thumbnail (`act_<hex>_t.jpg`).
A picture that came from somewhere else keeps where it came from in sourceKey (a Strava export's 'media/<uuid>.jpg'), so importing the same
export again adds nothing twice.

A video (added on the activity page or in the phone apps, or from a Strava export: save_video) is a row here too, `act_<hex>.mp4`, so it is ordered, captioned,
pinned, moved, binned, backed up and deleted with the photos. It is kept as it came, because Headwind has no video encoder,
but for where it was taken (services/videos.py). Its thumbnail (`act_<hex>_t.jpg`) is a frame of it (services/video_frame.py): one that can't be
decoded has none, so a page asks thumb_of() and shows the video itself. An added one is placed on the map as a photo is. Strava has re-encoded its own and dropped
their place and time, so those go on the map only by hand."""
import io
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from services import limits, tz, videos

log = logging.getLogger(__name__)

_NAME_RE = re.compile(r'^act_[a-f0-9]{12}(?:(_t)?\.jpg|\.mp4)$')
MAX_BYTES = 25 * 1024 * 1024
MAX_VIDEO_BYTES = 200 * 1024 * 1024                     # Strava's are 30 s at most: under 25 MB in a real export. A phone's: 1 to 3 minutes
VIDEO_EXTENSIONS = ('.mp4',)                            # in a Strava export
UPLOAD_VIDEO_EXTENSIONS = ('.mp4', '.mov', '.m4v')      # picked on the activity page: a MOV has an MP4's boxes, and is kept as .mp4
FULL = 1600
THUMB = 360
PHOTO_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp', '.gif')
MAX_UPLOAD = 20                                         # pictures in one upload from the activity page
MAX_CAPTION = 200
NEAR_M = 1000                                           # a photo's own GPS position is kept only this close to the track
THUMB_TIMEOUT_S = 30
SLACK_S = 300                                           # taken this long before the start or after the end still counts as during it


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityPhoto (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        activityId TEXT NOT NULL,
        filename   TEXT NOT NULL,                       -- act_<hex>.jpg; the thumbnail is act_<hex>_t.jpg
        caption    TEXT,
        sourceKey  TEXT UNIQUE,                         -- where it came from ('strava:media/<uuid>.jpg'), or NULL
        position   INTEGER DEFAULT 0,
        createdAt  TEXT DEFAULT (datetime('now')),
        lat        REAL,                                -- where on the map it's pinned, or NULL for nowhere (database step 36)
        lng        REAL,
        takenAt    TEXT,                                -- when it was taken, as its EXIF or the app said: ISO, with the offset when known
        placedBy   TEXT                                 -- 'exif', 'time' or 'manual'; NULL when it isn't on the map
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_photo_activity ON ActivityPhoto(activityId, position)')


def photo_dir(db_path):
    d = os.path.join(os.path.dirname(os.path.abspath(db_path)), 'rideimg')
    os.makedirs(d, exist_ok=True)
    return d


def valid_name(name):
    return bool(_NAME_RE.match(name or ''))


def thumb_name(name):
    return name[:-4] + '_t.jpg'


def is_video(name):
    return (name or '').endswith('.mp4')


def files_of(name):
    """The files a row's filename stands for: a picture or a video, and its thumbnail, which some videos don't have."""
    return [name, thumb_name(name)]


def thumb_of(name, db_path):
    """The thumbnail's file name, or None for a video that has none."""
    thumb = thumb_name(name)
    return thumb if not is_video(name) or os.path.exists(os.path.join(photo_dir(db_path), thumb)) else None


def make_video_thumb(name, db_path):
    """Save a video's thumbnail beside it. False when it can't be decoded: it is still kept, and plays where the browser or the app can."""
    path = os.path.join(photo_dir(db_path), name)
    target = os.path.join(photo_dir(db_path), thumb_name(name))
    part = target + '.part'
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        done = subprocess.run([sys.executable, '-m', 'services.video_frame', path, part, str(THUMB)], cwd=root, timeout=THUMB_TIMEOUT_S,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if done.returncode == 0:
            os.replace(part, target)
            return True
        why = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or [f'exit {done.returncode}'])[-1]
        log.warning('No thumbnail for the video %s: %s', name, why.replace(path, name)[:200])
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning('No thumbnail for the video %s: %s', name, type(e).__name__)
    if os.path.exists(part):
        os.remove(part)
    return False


def thumbs_for_videos(db, db_path):
    """Run once (Settings.videoThumbsDone): a thumbnail for each video from before Headwind made them. Returns how many it made. Commits."""
    from services import batches
    settings = db.execute('SELECT videoThumbsDone FROM Settings WHERE id=1').fetchone()
    if settings and settings[0]:
        return 0
    names = [r[0] for r in db.execute("SELECT filename FROM ActivityPhoto WHERE filename LIKE '%.mp4' ORDER BY id")]
    names = [n for n in names if os.path.exists(os.path.join(photo_dir(db_path), n)) and not thumb_of(n, db_path)]
    made = sum(make_video_thumb(n, db_path) for n in batches.each(db, names))
    db.execute('UPDATE Settings SET videoThumbsDone=1 WHERE id=1')
    db.commit()
    return made


def have(db, source_key):
    return bool(db.execute('SELECT 1 FROM ActivityPhoto WHERE sourceKey=?', [source_key]).fetchone())


def save(db, activity_id, data, db_path, caption=None, source_key=None, position=0, lat=None, lng=None, taken=None):
    """Store a picture on an activity. Returns the new filename, or None when this source_key is already here. Raises ValueError for something
    that isn't a picture. lat, lng and taken (a datetime, or ISO text, with or without its offset): where and when it was taken, as a phone app
    read them from the original, which win over the file's own EXIF (the iPhone app writes them into its JPEG instead; a phone that can't
    sends them). Does not commit."""
    from PIL import Image, ImageOps
    if source_key and have(db, source_key):
        return None
    if len(data) > MAX_BYTES:
        raise ValueError('that picture is too large')
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        meta = read_exif(img)
        img = ImageOps.exif_transpose(img)              # upright, before the EXIF (and its orientation tag) goes
    except Exception as e:
        raise ValueError(limits.IMAGE_TOO_LARGE if limits.image_too_large(e) else 'that file is not a picture')
    img = img.convert('RGB')                            # also drops EXIF (location etc.)
    name = f'act_{secrets.token_hex(6)}.jpg'
    d = photo_dir(db_path)
    full = img.copy()
    full.thumbnail((FULL, FULL), Image.LANCZOS)
    full.save(os.path.join(d, name), 'JPEG', quality=84, optimize=True)
    img.thumbnail((THUMB, THUMB), Image.LANCZOS)
    img.save(os.path.join(d, thumb_name(name)), 'JPEG', quality=80, optimize=True)
    if lat is None or lng is None:
        lat, lng = meta['lat'], meta['lng']
    taken = _local_taken(db, activity_id, parse_taken(taken)) or meta['taken']
    plat, plng, how = place(db, activity_id, lat, lng, taken)
    db.execute('INSERT INTO ActivityPhoto (activityId, filename, caption, sourceKey, position, lat, lng, takenAt, placedBy) VALUES (?,?,?,?,?,?,?,?,?)',
               [str(activity_id), name, (caption or '').strip() or None, source_key, position, plat, plng,
                taken.isoformat() if taken else None, how])
    return name


# ── Where a photo goes on the map ─────────────────────────────────

def _dms(vals, ref):
    """Degrees from EXIF's (degrees, minutes, seconds) and its N/S/E/W."""
    try:
        d, m, sec = (float(x) for x in vals)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    v = d + m / 60.0 + sec / 3600.0
    return -v if str(ref).strip().upper() in ('S', 'W') else v


def _offset(text):
    """EXIF's OffsetTimeOriginal ('+01:00', '-05:30') as a timezone, or None."""
    m = re.match(r'^\s*([+-])(\d{2}):?(\d{2})\s*$', str(text or ''))
    if not m:
        return None
    mins = int(m.group(2)) * 60 + int(m.group(3))
    return timezone(timedelta(minutes=mins if m.group(1) == '+' else -mins))


def read_exif(img):
    """{'lat', 'lng', 'taken'} from a picture's EXIF, any of them None: its GPS position (none for 0,0, which is a camera with no fix), and
    when it was taken (DateTimeOriginal, else DateTime), a datetime with its offset when the picture gives one (OffsetTimeOriginal: phones
    write it) and the clock time where it was taken when not."""
    out = {'lat': None, 'lng': None, 'taken': None}
    try:
        ex = img.getexif()
    except Exception:
        return out
    if not ex:
        return out
    try:
        gps = ex.get_ifd(0x8825) or {}
        if 2 in gps and 4 in gps:
            lat, lng = _dms(gps.get(2), gps.get(1)), _dms(gps.get(4), gps.get(3))
            if lat is not None and lng is not None and -90 <= lat <= 90 and -180 <= lng <= 180 and (abs(lat) > 1e-6 or abs(lng) > 1e-6):
                out['lat'], out['lng'] = lat, lng
    except Exception:
        pass
    try:
        sub = ex.get_ifd(0x8769) or {}
        raw = sub.get(36867) or ex.get(306)             # DateTimeOriginal, DateTime
        if raw:
            t = datetime.strptime(str(raw).strip()[:19], '%Y:%m:%d %H:%M:%S')
            tz = _offset(sub.get(36881) or sub.get(36880))     # OffsetTimeOriginal, OffsetTime
            out['taken'] = t.replace(tzinfo=tz) if tz else t
    except Exception:
        pass
    return out


def parse_taken(value):
    """When a photo was taken, from the app (ISO 8601, with its offset or Z, or without for the local clock) or a datetime: a datetime, or None."""
    if isinstance(value, datetime):
        return value
    text = str(value or '').strip()
    if not text:
        return None
    if text.endswith(('Z', 'z')):
        text = text[:-1] + '+00:00'
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _naive(text):
    try:
        return datetime.fromisoformat(str(text)[:19])
    except (TypeError, ValueError):
        return None


def _track(db, activity_id):
    """The activity's start (startDate, startDateLocal as datetimes), elapsed seconds, track points [[lat, lng], ...] and the seconds since the
    start at each (None when the time stream doesn't match them), or None for an activity that isn't here."""
    from services import streams as _streams
    row = db.execute('SELECT startDate, startDateLocal, elapsedTime, movingTime, summaryPolyline FROM Activity WHERE id=?', [str(activity_id)]).fetchone()
    if not row:
        return None
    st = _streams.load(db, str(activity_id))
    pts = (st.get('latlng') or {}).get('data') or []
    times = (st.get('time') or {}).get('data') or None
    if not pts and row['summaryPolyline']:
        try:
            import polyline
            pts = polyline.decode(row['summaryPolyline'])
        except Exception:
            pts = []
    if times and len(times) == len(pts):
        kept = [(p, s) for p, s in zip(pts, times) if p and len(p) >= 2 and s is not None]     # a gap in the GPS drops its time with it
        pts, times = [p for p, _ in kept], [s for _, s in kept]
    else:
        pts, times = [p for p in pts if p and len(p) >= 2], None
    return {'utc': _naive(row['startDate']), 'local': _naive(row['startDateLocal']), 'elapsed': row['elapsedTime'] or row['movingTime'] or 0,
            'pts': pts, 'times': times or None}


def _since_start(t, taken):
    """Seconds from the activity's start to `taken`: by the UTC instant when the photo gives its offset and the activity its true start, else
    by the clock time where it was."""
    if taken.tzinfo is not None and t['utc'] and t['local'] and t['utc'] != t['local']:
        return (taken.astimezone(timezone.utc).replace(tzinfo=None) - t['utc']).total_seconds()
    if t['local']:                                      # a file whose times carried no zone keeps the local time in both
        return (taken.replace(tzinfo=None) - t['local']).total_seconds()
    return None


def _point_at(t, secs):
    pts, times, elapsed = t['pts'], t['times'], t['elapsed']
    if times:
        lo, hi = 0, len(times) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if times[mid] < secs:
                lo = mid + 1
            else:
                hi = mid
        i = lo
    else:
        i = int(round(secs / elapsed * (len(pts) - 1))) if elapsed else 0
    p = pts[min(max(i, 0), len(pts) - 1)]
    return float(p[0]), float(p[1])


def _dist_m(a, b):
    dy = (b[0] - a[0]) * 111_000
    dx = (b[1] - a[1]) * 111_000 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


def near_track(pts, lat, lng, within=NEAR_M):
    return any(_dist_m(p, (lat, lng)) <= within for p in pts)


def place(db, activity_id, lat=None, lng=None, taken=None):
    """Where a photo goes on the activity's map: (lat, lng, placedBy), or (None, None, None) for nowhere. Its own position ('exif') when it
    has one near the track; else the track's point at the time it was taken ('time'), when that was during the activity. An activity with no
    track has no map, and so no place for it."""
    if (lat is None or lng is None) and not taken:         # a Strava export's photo: nothing to go on, so no track read for it
        return None, None, None
    t = _track(db, activity_id)
    if not t or not t['pts']:
        return None, None, None
    if lat is not None and lng is not None:
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            lat = lng = None
        if lat is not None and -90 <= lat <= 90 and -180 <= lng <= 180 and near_track(t['pts'], lat, lng):
            return round(lat, 6), round(lng, 6), 'exif'
    taken = parse_taken(taken)
    if taken:
        secs = _since_start(t, taken)
        if secs is not None and -SLACK_S <= secs <= t['elapsed'] + SLACK_S:
            plat, plng = _point_at(t, min(max(secs, 0), t['elapsed']))
            return round(plat, 6), round(plng, 6), 'time'
    return None, None, None


def set_place(db, photo_id, activity_id, lat, lng):
    """Pin a photo where the athlete put it on the map ('manual'), or, with lat and lng None, take it off the map. Returns True if the photo is
    on this activity. Raises ValueError for a position that isn't one. Does not commit."""
    if lat is None and lng is None:
        cur = db.execute('UPDATE ActivityPhoto SET lat=NULL, lng=NULL, placedBy=NULL WHERE id=? AND activityId=?', [photo_id, str(activity_id)])
        return cur.rowcount > 0
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        raise ValueError('lat and lng must be numbers')
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or math.isnan(lat) or math.isnan(lng):
        raise ValueError('that position is not on the map')
    cur = db.execute("UPDATE ActivityPhoto SET lat=?, lng=?, placedBy='manual' WHERE id=? AND activityId=?",
                     [round(lat, 6), round(lng, 6), photo_id, str(activity_id)])
    return cur.rowcount > 0


def is_video_upload(filename, mimetype):
    """Whether a file picked on a page is meant as a video: by its type or its name, as a HEIC picture starts like an MP4 does."""
    return (mimetype or '').startswith('video/') or (filename or '').lower().endswith(UPLOAD_VIDEO_EXTENSIONS)


def save_video(db, activity_id, data, db_path, caption=None, source_key=None, position=0, on_map=False, lat=None, lng=None, taken=None):
    """Store a video on an activity: its bytes, or an open file (an upload, copied without reading it all into memory). It stays as it came
    (see the module's note) but for where it was taken (services/videos.clean). on_map: pin it by its own position or time, as a photo. lat, lng
    and taken: as save() has them, from a phone app, whose smaller copy of a video can lose what the original said.
    Returns the new filename, or None when this source_key is already here. Raises ValueError for something that isn't an MP4 or MOV. Does
    not commit."""
    if source_key and have(db, source_key):
        return None
    src = io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data
    if src.seek(0, 2) > MAX_VIDEO_BYTES:
        raise ValueError(f'that video is too large. The maximum is {MAX_VIDEO_BYTES // 1024 ** 2} MB')
    src.seek(0)
    name = f'act_{secrets.token_hex(6)}.mp4'
    path = os.path.join(photo_dir(db_path), name)
    try:
        with open(path, 'wb') as f:
            shutil.copyfileobj(src, f, 1024 * 1024)
        meta = videos.clean(path)
    except Exception:                                   # not a video, or the disk is full: leave no part of it
        if os.path.exists(path):
            os.remove(path)
        raise
    how = None
    if on_map:
        taken = _local_taken(db, activity_id, parse_taken(taken) or meta['taken'])
        if lat is None or lng is None:
            lat, lng = meta['lat'], meta['lng']
        lat, lng, how = place(db, activity_id, lat, lng, taken)
    else:
        lat = lng = taken = None
    make_video_thumb(name, db_path)                     # before the row, so the database isn't locked meanwhile
    try:
        db.execute('INSERT INTO ActivityPhoto (activityId, filename, caption, sourceKey, position, lat, lng, takenAt, placedBy) VALUES (?,?,?,?,?,?,?,?,?)',
                   [str(activity_id), name, (caption or '').strip()[:MAX_CAPTION] or None, source_key, position, lat, lng,
                    taken.isoformat() if taken else None, how])
    except sqlite3.IntegrityError:                      # a phone that lost the reply sent it again while the first was still being saved
        _remove_files(db_path, [name])
        return None
    return name


def _local_taken(db, activity_id, taken):
    """A time in UTC (as most videos and the apps' suggestions say it) at the clock where the activity was, as photos have it: place() compares
    clock times when the activity doesn't know its own zone."""
    if not taken or taken.utcoffset() != timedelta(0):
        return taken
    t = _track(db, activity_id)
    return taken.astimezone(tz.zone_at(*t['pts'][0][:2])) if t and t['pts'] else taken


def _zone(db, activity_id):
    """The clock where the activity was: its own zone, else that of its track, else the home zone."""
    row = db.execute('SELECT timezone, sportType FROM Activity WHERE id=?', [str(activity_id)]).fetchone()
    own = tz.of(row) if row else None
    if own:
        return own
    t = _track(db, activity_id)
    return tz.zone_at(*t['pts'][0][:2], row['sportType']) if t and t['pts'] else tz.zone()


def _ms(at):
    return round(at.timestamp() * 1000)


def span(db, activity_id):
    """(from, to): when a picture taken belongs to this activity, in milliseconds since 1970 (UTC, as a phone's photo library has its times),
    with the SLACK_S on each side that place() allows too. None for an activity with no time or length."""
    row = db.execute('SELECT startDate, startDateLocal, elapsedTime, movingTime FROM Activity WHERE id=?', [str(activity_id)]).fetchone()
    utc, local = (_naive(row['startDate']), _naive(row['startDateLocal'])) if row else (None, None)
    length = (row['elapsedTime'] or row['movingTime'] or 0) if row else 0
    if not local or length <= 0:
        return None
    # A file whose times carried no zone keeps the local time in both, as _since_start has it
    start = utc.replace(tzinfo=timezone.utc) if utc and utc != local else local.replace(tzinfo=_zone(db, activity_id))
    return _ms(start) - SLACK_S * 1000, _ms(start) + round((length + SLACK_S) * 1000)


def taken_ms(db, activity_id, values):
    """When each photo was taken (takenAt values), in milliseconds since 1970, or None: one with no offset is read at the clock where the
    activity was."""
    times = [parse_taken(v) for v in values]
    zone = _zone(db, activity_id) if any(t and t.tzinfo is None for t in times) else None
    return [t and _ms(t if t.tzinfo else t.replace(tzinfo=zone)) for t in times]


def next_position(db, activity_id):
    """Where a photo added now goes: after the ones already on the activity."""
    return db.execute('SELECT COALESCE(MAX(position), -1) + 1 FROM ActivityPhoto WHERE activityId=?', [str(activity_id)]).fetchone()[0]


def for_activity(db, activity_id, videos=True):
    """The activity's photos, in order, and its videos among them unless videos=False."""
    return db.execute('SELECT id, filename, caption, lat, lng, placedBy, takenAt FROM ActivityPhoto WHERE activityId=?'
                      + ('' if videos else " AND filename NOT LIKE '%.mp4'") + ' ORDER BY position, id', [str(activity_id)]).fetchall()


def reorder(db, activity_id, ids):
    """Put an activity's photos in this order (their ids, every one exactly once, its videos with them or not): position 0, 1, 2… The first is
    the activity's cover. Raises ValueError for a list that isn't every photo once (one added or deleted meanwhile, or another activity's).
    Does not commit."""
    rows = db.execute('SELECT id, filename FROM ActivityPhoto WHERE activityId=? ORDER BY position, id', [str(activity_id)]).fetchall()
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        raise ValueError("ids must list every photo of the activity exactly once")
    if sorted(ids) != sorted(r[0] for r in rows):
        if sorted(ids) != sorted(r[0] for r in rows if not is_video(r[1])):
            raise ValueError("ids must list every photo of the activity exactly once")
        given = iter(ids)                               # the photos only (an app that doesn't show videos): the videos keep their places
        ids = [r[0] if is_video(r[1]) else next(given) for r in rows]
    db.executemany('UPDATE ActivityPhoto SET position=? WHERE id=?', list(enumerate(ids)))


def set_caption(db, photo_id, activity_id, caption):
    """A photo's caption (up to MAX_CAPTION; empty clears it). Returns True if the photo is on this activity. Does not commit."""
    cur = db.execute('UPDATE ActivityPhoto SET caption=? WHERE id=? AND activityId=?',
                     [(caption or '').strip()[:MAX_CAPTION] or None, photo_id, str(activity_id)])
    return cur.rowcount > 0


def _remove_files(db_path, names):
    d = photo_dir(db_path)
    for name in names:
        if valid_name(name):
            for f in files_of(name):
                try:
                    os.remove(os.path.join(d, f))
                except FileNotFoundError:
                    pass
                except OSError as e:                # Windows won't remove a file still open (being served this moment): say so, not silently
                    log.warning('Could not remove the photo %s (%s): it is no longer on any activity, the file stays', f, e)


def delete(db, photo_id, activity_id, db_path):
    """Remove one photo from an activity. Returns True if it was there. Does not commit."""
    row = db.execute('SELECT filename FROM ActivityPhoto WHERE id=? AND activityId=?', [photo_id, str(activity_id)]).fetchone()
    if not row:
        return False
    db.execute('DELETE FROM ActivityPhoto WHERE id=?', [photo_id])
    _remove_files(db_path, [row[0]])
    return True


def delete_for(db, activity_ids, db_path, files=True):
    """Remove every photo on these activities (they are being deleted). files=False: the rows only, for a caller that removes the files once
    that's committed (athlete_data.delete_athlete), so a failure part-way leaves no row naming a file that's gone. Does not commit."""
    ids = [str(i) for i in activity_ids]
    names = []
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        q = ','.join('?' * len(chunk))
        names += [r[0] for r in db.execute(f'SELECT filename FROM ActivityPhoto WHERE activityId IN ({q})', chunk)]
        db.execute(f'DELETE FROM ActivityPhoto WHERE activityId IN ({q})', chunk)
    if files:
        _remove_files(db_path, names)


def move(db, from_id, to_id):
    """An activity's photos now belong to another one (it was parked as a duplicate of it). Does not commit."""
    db.execute('UPDATE ActivityPhoto SET activityId=? WHERE activityId=?', [str(to_id), str(from_id)])
