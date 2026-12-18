"""Profile pictures: the owner's sent to friends, and a friend's kept here.

An athlete's picture is a 256px JPEG in the avatars folder named rider_<id>_<hash>.jpg, the hash 16 hex digits of the SHA-1 of the picture
it came from, so its address changes whenever the picture does and no browser keeps showing the old one. A picture from before 1.0 is
rider_<id>.jpg (or .png, .gif, .webp) until the next one is uploaded.

The friends feed's meta line (/api/feed, routes/friends.py) carries the owner's picture's version: 'avatar' is the SHA-1 of the file, or null
for no picture of their own (none, or the custard cream every Headwind has). A friend's Headwind downloads it from /api/avatar only when that
differs from the one it has (the hash in the file's name), decodes it and saves it again as its own JPEG: the friend's bytes are never stored
or served as they came, since an SVG can carry script and ours would be served from our own site. A meta line without 'avatar' (a Headwind
from before 1.0, or an athlete no longer shared) leaves the picture as it is."""
import hashlib
import io
import logging
import os
import re

log = logging.getLogger(__name__)

SIZE = 256                          # the longest side, in pixels
MAX_BYTES = 5 * 1024 ** 2           # a friend's picture downloaded (the backup's limit for one: services/backup.MAX_AVATAR_BYTES)
NAME_RE = re.compile(r'^rider_(\d+)(?:_([0-9a-f]{16}))?\.(?:jpg|png|gif|webp)$')     # an uploaded or synced picture; anything else is built in
_SHA1 = re.compile(r'^[0-9a-f]{40}$')


def avatar_dir():
    """The avatars folder: AVATAR_DIR (the app's config, then the environment: a test instance), else static/avatars."""
    from flask import current_app
    return (current_app.config.get('AVATAR_DIR') or os.environ.get('AVATAR_DIR')
            or os.path.join(current_app.root_path, 'static', 'avatars'))


def _own(rid, name):
    """Whether `name` is a picture file of athlete `rid`'s: one we made, never the built-in custard cream or another athlete's."""
    m = NAME_RE.match(name or '')
    return bool(m) and int(m.group(1)) == int(rid)


def save(db, rid, data, version=None):
    """Decode a picture (whatever Pillow reads), shrink it to SIZE and store it as athlete `rid`'s, replacing the file they had. `version`
    is the hash for its name (a friend's: the SHA-1 of the file they sent), else the SHA-1 of the JPEG made here. Returns the file name.
    Raises when it isn't a picture Pillow can read (limits.image_too_large says whether it was too large). Does not commit."""
    from PIL import Image
    img = Image.open(io.BytesIO(data)).convert('RGB')
    img.thumbnail((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=88)
    jpeg = out.getvalue()
    name = f'rider_{int(rid)}_{(version or hashlib.sha1(jpeg).hexdigest())[:16]}.jpg'
    folder = avatar_dir()
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f'.{name}.tmp')
    with open(tmp, 'wb') as f:
        f.write(jpeg)
    os.replace(tmp, os.path.join(folder, name))
    _set(db, rid, name)
    return name


def clear(db, rid):
    """Athlete `rid` has no picture of their own any more: an initial shows instead. Does not commit."""
    _set(db, rid, None)


def _set(db, rid, name):
    row = db.execute('SELECT avatarPath FROM Rider WHERE id=?', [rid]).fetchone()
    old = row[0] if row else None
    db.execute('UPDATE Rider SET avatarPath=? WHERE id=?', [name, rid])
    if old and old != name:
        remove_file(rid, old)


def remove_file(rid, name):
    """Delete athlete `rid`'s picture file `name`, if it is one of theirs (never the custard cream every athlete may share)."""
    if not _own(rid, name):
        return
    try:
        os.remove(os.path.join(avatar_dir(), name))
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning('Avatar: could not delete %s: %s', name, e)


# ── Sending ours ─────────────────────────────────────────────────────────────

def shared_file(rider):
    """The path of the owner's own picture, the one a friend may have, or None: none, the custard cream, or its file gone."""
    name = rider['avatarPath'] if rider else None
    if not _own(rider['id'] if rider else 0, name):
        return None
    path = os.path.join(avatar_dir(), name)
    return path if os.path.isfile(path) else None


def version(rider):
    """The feed's 'avatar': the SHA-1 of the owner's picture file, or None for no picture of their own."""
    path = shared_file(rider)
    if not path:
        return None
    with open(path, 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()


# ── Keeping a friend's ───────────────────────────────────────────────────────

def have(db, rid):
    """The version of the friend's picture we have (the hash in its file's name), '' for a picture from before versions, or None for none."""
    row = db.execute('SELECT avatarPath FROM Rider WHERE id=?', [rid]).fetchone()
    m = NAME_RE.match((row[0] if row else None) or '')
    return (m.group(2) or '') if m and int(m.group(1)) == int(rid) else None


def update(db, rid, sent, fetch):
    """After a friend's feed: bring the picture of their athlete here (`rid`) up to the version their meta line sent. `fetch()` returns the
    picture's bytes from their /api/avatar, at most MAX_BYTES + 1 of them, or raises. Returns 'same', 'cleared', 'saved' or 'failed'; a
    failure keeps the picture we had, so the next sync tries again. Commits what it changes."""
    if sent is None:
        if have(db, rid) is None and not db.execute('SELECT avatarPath FROM Rider WHERE id=?', [rid]).fetchone()[0]:
            return 'same'
        clear(db, rid)
        db.commit()
        return 'cleared'
    if not isinstance(sent, str) or not _SHA1.match(sent):
        return 'same'                       # not a version we understand: leave it as it is
    if have(db, rid) == sent[:16]:
        return 'same'
    try:
        data = fetch()
        if not data or len(data) > MAX_BYTES:
            raise ValueError(f'{len(data or b"")} bytes')
        save(db, rid, data, version=hashlib.sha1(data).hexdigest())   # what came: if it changed since the meta line, the next sync sees it's current
    except Exception as e:
        log.info('Avatar: a friend\'s picture (athlete %s) not saved: %s', rid, e)
        return 'failed'
    db.commit()
    return 'saved'
