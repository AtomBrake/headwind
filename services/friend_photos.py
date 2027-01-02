"""Photos on friends' activities: the owner's sent to friends, and a friend's shown here.

What's sent. When a friend's Headwind syncs us it asks /api/feed for photos=1 with the manifest, and gets a 'photos' line for each activity its code
can see that has any: the activity's id, and each photo's id, caption and place on the map, in the owner's order. Every sync sends them all, so what the friend
has is always what's shared now: a photo deleted, captioned, moved or no longer shared needs no change to the activity (its updatedAt), which
would have the whole activity fetched and matched against the segments again. The pictures are at /api/feed-photo/<id> (routes/friends.py), which asks
the same questions of the one photo each time (shared), so one that's no longer shared stops there and then. Not sent:
  - any, for a code that isn't ticked for photos (FeedToken.sharePhotos, database step 56, off until ticked) or doesn't share activities;
  - videos;
  - a photo inside one of the owner's privacy zones (hidden): neither its place nor the picture, which shows what's there.

What's kept. Only the list, in FriendPhoto: never the pictures. The browser asks our Headwind for one (activities.friend_photo; an app,
api_v1.friend_photo), which asks the friend's with their code (fetch), so a photo they delete, or stop sharing, is gone from here too, and
with their Headwind off, the page says the photo isn't available. A Headwind from before this neither asks nor sends the lines, and one that gets lines it doesn't know skips them."""
import logging
import threading
import time

from services import photos, privacy_zones

log = logging.getLogger(__name__)

MAX_PER_ACTIVITY = 200          # photos taken from one activity's line
MAX_BYTES = 10 * 1024 ** 2      # one picture from a friend: ours are up to photos.FULL px, well under it
TIMEOUT = 10                    # seconds a friend's Headwind has to answer for a picture
DOWN_S = 60                     # one that couldn't be reached isn't asked again for this long: a page of photos would hold every thread
_down = {}                      # (friend id, url) -> until, in this process
_down_lock = threading.Lock()


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS FriendPhoto (
        activityId TEXT NOT NULL,                       -- the friend's activity here ('f<friend>_<id>')
        photoId    INTEGER NOT NULL,                    -- the photo's id on their Headwind
        caption    TEXT,
        lat        REAL,                                -- where it's pinned on the map, or NULL
        lng        REAL,
        position   INTEGER NOT NULL,
        PRIMARY KEY (activityId, photoId)
    )''')
    db.execute('CREATE TRIGGER IF NOT EXISTS FriendPhoto_delete AFTER DELETE ON Activity '
               'BEGIN DELETE FROM FriendPhoto WHERE activityId = OLD.id; END')


# ── Sending ours ─────────────────────────────────────────────────────────────

_COLS = '''p.id, p.activityId, p.caption, p.lat, p.lng, p.takenAt, t.minLat, t.maxLat, t.minLng, t.maxLng, t.cells
           FROM ActivityPhoto p LEFT JOIN ActivityTrack t ON t.activityId = p.activityId'''


def _all_inside(db, zones, activity_id, known):
    """Whether every recorded point of an activity is in a zone. known: a dict of the answers so far, for a feed with many photos."""
    if activity_id not in known:
        pts = (photos._track(db, activity_id) or {}).get('pts')
        known[activity_id] = bool(pts) and all(zones.inside(p[0], p[1]) for p in pts)
    return known[activity_id]


def hidden(db, zones, p, known=None):
    """Whether a photo (_COLS) was taken inside one of the owner's privacy zones, as far as Headwind knows: its place on the map is in one;
    or it has none (taken off the map, say) but the time it was taken puts it in one; or the whole activity was in one. A photo with
    nothing to say where it was, as from a Strava export, isn't hidden. known: see _all_inside."""
    if not zones:
        return False
    if p['lat'] is not None and p['lng'] is not None:
        return zones.inside(p['lat'], p['lng'])
    box = [p['minLat'], p['maxLat'], p['minLng'], p['maxLng']]
    if None not in box and all(zones.inside(lat, lng) for lat in box[:2] for lng in box[2:]):
        return True
    if not zones.may_cross(box, p['cells']):
        return False
    if _all_inside(db, zones, p['activityId'], {} if known is None else known):     # a zone is a circle: a track in it can have a box that isn't
        return True
    if not p['takenAt']:
        return False
    lat, lng, _ = photos.place(db, p['activityId'], taken=p['takenAt'])
    return lat is not None and zones.inside(lat, lng)


def feed_lines(db, zones, where, args):
    """The 'photos' lines for the activities matching where (on Activity: the ones the code can see)."""
    line, known = None, {}
    for p in db.execute(f"SELECT {_COLS} WHERE p.filename NOT LIKE '%.mp4' AND p.activityId IN (SELECT id FROM Activity WHERE {where}) "
                        'ORDER BY p.activityId, p.position, p.id', args).fetchall():
        if hidden(db, zones, p, known):
            continue
        if not line or line['activity'] != p['activityId']:
            if line:
                yield line
            line = {'type': 'photos', 'activity': p['activityId'], 'photos': []}
        line['photos'].append({'id': p['id'], 'caption': p['caption'], 'lat': p['lat'], 'lng': p['lng']})
    if line:
        yield line


def activity_of(db, photo_id):
    row = db.execute('SELECT activityId FROM ActivityPhoto WHERE id=?', [photo_id]).fetchone()
    return row[0] if row else None


def shared(db, rider_id, photo_id, where, args):
    """The filename of one photo if a code that can see the activities matching where may have it, else None."""
    p = db.execute(f'SELECT {_COLS} WHERE p.id=? AND p.activityId IN (SELECT id FROM Activity WHERE {where})', [photo_id, *args]).fetchone()
    if not p or hidden(db, privacy_zones.hider(db, rider_id), p):
        return None
    name = db.execute('SELECT filename FROM ActivityPhoto WHERE id=?', [photo_id]).fetchone()[0]
    return name if photos.valid_name(name) and not photos.is_video(name) else None


def changed(db):
    """A photo was added or deleted here: the friends who get our photos sync now (services/nudge.py). Call before the commit."""
    from services import nudge
    nudge.send(db, nudge.sharing(db, 'sharePhotos'))


# ── A friend's, here ─────────────────────────────────────────────────────────

def _place(lat, lng):
    ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lat, lng)) and -90 <= lat <= 90 and -180 <= lng <= 180
    return (lat, lng) if ok else (None, None)


def listed(obj):
    """(their activity's id, [(photo id, caption, lat, lng)]) from a 'photos' line, each checked, or None for one that isn't."""
    aid, sent = obj.get('activity'), obj.get('photos')
    if not isinstance(aid, (str, int)) or isinstance(aid, bool) or not isinstance(sent, list):
        return None
    out = {}
    for p in sent[:MAX_PER_ACTIVITY]:
        pid = p.get('id') if isinstance(p, dict) else None
        if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid < 2 ** 63:
            continue
        caption = p.get('caption')
        caption = (caption.strip()[:photos.MAX_CAPTION] or None) if isinstance(caption, str) else None
        out[pid] = (pid, caption, *_place(p.get('lat'), p.get('lng')))
    return str(aid), list(out.values())


def store(db, friend_id, rider_id, sent):
    """After a friend's whole feed and the activities it brought: sent ({their activity's id: listed()'s photos}) is every photo they share, so it
    replaces what was here. Does not commit."""
    here = {r[0] for r in db.execute('SELECT id FROM Activity WHERE riderId=?', [rider_id])}
    want = {(f'f{friend_id}_{aid}', p[0], *p[1:], i) for aid, ps in sent.items() if f'f{friend_id}_{aid}' in here for i, p in enumerate(ps)}
    have = {tuple(r) for r in db.execute('SELECT activityId, photoId, caption, lat, lng, position FROM FriendPhoto WHERE activityId IN '
                                         '(SELECT id FROM Activity WHERE riderId=?)', [rider_id])}
    db.executemany('DELETE FROM FriendPhoto WHERE activityId=? AND photoId=?', [r[:2] for r in have - want])
    db.executemany('INSERT INTO FriendPhoto (activityId, photoId, caption, lat, lng, position) VALUES (?,?,?,?,?,?)', list(want - have))


def for_activity(db, activity_id):
    return db.execute('SELECT photoId AS id, caption, lat, lng FROM FriendPhoto WHERE activityId=? ORDER BY position', [str(activity_id)]).fetchall()


def picture(db, activity_id, photo_id, full=False):
    """A listed photo's JPEG bytes, for the web page and the apps. Raises Unavailable, gone when it's no friend's activity or not on its list."""
    from services import friend_rides
    friend = friend_rides.friend_of(db, activity_id)
    if not friend or not db.execute('SELECT 1 FROM FriendPhoto WHERE activityId=? AND photoId=?', [str(activity_id), photo_id]).fetchone():
        raise Unavailable('not on a friend\'s list', gone=True)
    try:
        return fetch(friend, photo_id, full)
    except Unavailable as e:
        log.info('Photo %s of "%s" not shown: %s', photo_id, friend['name'], e)
        raise


class Unavailable(Exception):
    """The picture can't be shown: str() says why, for the log. gone: their Headwind answered that it doesn't share it."""
    def __init__(self, why, gone=False):
        super().__init__(why)
        self.gone = gone


def fetch(friend, photo_id, full=False):
    """A picture's JPEG bytes from the friend's /api/feed-photo, its thumbnail unless full. Raises Unavailable."""
    import urllib.error
    from services import peer_http
    key = (friend['id'], friend['url'])
    with _down_lock:
        if _down.get(key, 0) > time.monotonic():
            raise Unavailable('their Headwind could not be reached a moment ago')
    url = f"{friend['url'].rstrip('/')}/api/feed-photo/{int(photo_id)}" + ('?size=full' if full else '')
    try:
        resp = peer_http.open_peer(url, {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': friend['token'] or ''}, timeout=TIMEOUT,
                                   **peer_http.only(friend))
        try:
            data = resp.read(MAX_BYTES + 1)
        finally:
            resp.close()
    except urllib.error.HTTPError as e:
        raise Unavailable(f'HTTP {e.code}', gone=e.code in (403, 404))
    except Exception as e:
        with _down_lock:
            _down[key] = time.monotonic() + DOWN_S
        raise Unavailable(f'no answer ({e.__class__.__name__})')
    if len(data) > MAX_BYTES or not data.startswith(b'\xff\xd8\xff'):      # only ever served on as a JPEG, so nothing else is
        raise Unavailable('not a JPEG, or too large')
    return data
