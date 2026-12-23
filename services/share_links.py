"""Share links: a saved route, or the way an activity went, on a page anyone with the link can open with no account (GET /share/<token>,
routes/share_links.py): the line on a map, the distance, the climb, the elevation profile and a GPX download.

Nothing else about the activity leaves with it: no date, times, speed, heart rate, photos, sport or athlete, and not its name either, which
often says when and with whom ("Morning run with Sam"). The link carries a name of its own (SharedLink.name), what the sharer typed. The
points are thinned (_thin), as a recording has one a second, and the gaps between those give the speed at every place.

The sharer's privacy zones (services/privacy_zones.py) are cut out first, and everything served is worked out from what's left: the distance
and the climb too, as the whole length beside a cut line would say how far on the door is. They're cut each time the page is opened, not when
the link is made, so a zone added later hides the place on the links already sent.

A link points at the route or activity (kind, targetId) rather than keeping a copy, so it shows the route as it is now, and one whose route
or activity has been deleted has ended. It works until it's switched off, or its expiry when it was given one. An unknown, switched-off or
expired token, and one whose track has gone, all read as None (view), so the page can't tell a guess from a link that has ended.

The token is kept as a live link's is (services/live_share.py): a hash to look it up by, and sealed, to show the link again."""
import json
import secrets
import time

from services import live_share, planned_routes, privacy_zones, vault

PREFIX = 'hws_'
ROUTE, ACTIVITY = 'route', 'activity'
KINDS = (ROUTE, ACTIVITY)
EXPIRY_DAYS = (1, 7, 30, 90)        # what the Share dialog offers, besides never
DEFAULT_NAME = 'Shared route'
KEEP_ENDED_S = 30 * 86400           # a link that has ended stays in the lists this long
TOL_M = 3                           # the line served strays at most this far from the recorded one
ELE_TOL_M = 2                       # and its heights this far
MAX_POINTS = 10_000


def ensure_schema(db):
    """Does not commit."""
    db.execute('''
        CREATE TABLE IF NOT EXISTS SharedLink (     -- links to a route or an activity's track, for anyone (services/share_links.py)
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId     INTEGER NOT NULL,           -- the sharer, whose privacy zones are cut
            kind        TEXT NOT NULL,              -- 'route' (PlannedRoute) or 'activity' (Activity)
            targetId    TEXT NOT NULL,
            name        TEXT NOT NULL DEFAULT '',   -- what the page and the GPX call it ('': DEFAULT_NAME)
            tokenHash   TEXT NOT NULL UNIQUE,
            sealedToken TEXT,                       -- vault.seal of the token, to show the link again
            createdAt   REAL NOT NULL,              -- epoch seconds, as the rest
            expiresAt   REAL,                       -- NULL: until it's switched off
            revokedAt   REAL
        )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_sharedlink_target ON SharedLink(kind, targetId)')


def link_base():
    """live_share.link_base, in words for a route."""
    return live_share.link_base(what='the route')


def link(base, token):
    return f'{base}/share/{token}'


# ── What's served ──

def target(db, kind, target_id):
    """What there is to share: {id, name, riderId, sport, track, distance, climb}, or None when it isn't there, has no track, or isn't the
    owner's to share: a friend's activity, a leftover athlete's, or a game world's. track: [[lat, lng, height or None], ...]."""
    from services import friend_rides, sports, whose
    target_id = str(target_id)
    if kind == ROUTE:
        r = db.execute('SELECT id, name, riderId, sportType, track, waypoints, distance, elevationGain FROM PlannedRoute WHERE id=?',
                       [target_id]).fetchone()
        if not r or whose.leftovers_row(db, 'PlannedRoute', target_id):
            return None
        try:
            raw = json.loads(r['track']) if r['track'] else [[w['lat'], w['lng']] for w in json.loads(r['waypoints'] or '[]')]
        except (TypeError, ValueError, KeyError):
            return None
        track, climb = planned_routes.clean(raw), r['elevationGain']
    elif kind == ACTIVITY:
        r = db.execute('SELECT id, name, riderId, sportType, distance, totalElevationGain FROM Activity WHERE id=?', [target_id]).fetchone()
        if not r or friend_rides.friend_of(db, target_id) or whose.leftovers_row(db, 'Activity', target_id) or sports.is_virtual(r['sportType']):
            return None
        track, climb = planned_routes.activity_track(db, target_id), r['totalElevationGain']
        if not sports.has_climbing(r['sportType']):         # a swim: its own page shows no heights either
            track, climb = [[p[0], p[1], None] for p in track], None
    else:
        return None
    if len(track) < 2:
        return None
    owner = r['riderId'] if r['riderId'] is not None else whose.owner_rider_id()      # a route from before routes had athletes
    return {'id': r['id'], 'name': r['name'], 'riderId': owner, 'sport': r['sportType'], 'track': track,
            'distance': r['distance'], 'climb': climb}


def _thin(piece, tol, ele_tol):
    """The points of a piece worth keeping: the line's shape to tol metres, and its heights to ele_tol."""
    keep = set(planned_routes.simplify(piece, tol))
    known = [i for i, p in enumerate(piece) if p[2] is not None]
    if len(known) > 1:
        along = [0.0]
        for a, b in zip(piece, piece[1:]):
            along.append(along[-1] + live_share._metres(a[0], a[1], b[0], b[1]))
        keep.update(known[i] for i in live_share._profile([along[i] for i in known], [piece[i][2] for i in known], ele_tol))
    return [piece[i] for i in sorted(keep)]


def shown(db, t):
    """What anyone may see of a target: {pieces: [[[lat, lng, height or None], ...], ...], distance, climb (None without heights), cut},
    or None when all of it is inside the sharer's privacy zones. cut: something was left out."""
    hider = privacy_zones.hider(db, t['riderId'])
    track = t['track']
    pieces = [track]
    if hider:
        pieces = [p for p in (planned_routes.clean(p) for p in hider.pieces(track)) if len(p) >= 2]
        if not pieces:
            return None
    cut = len(pieces) != 1 or pieces[0][0][:2] != track[0][:2] or pieces[0][-1][:2] != track[-1][:2]
    distance, climb = t['distance'], t['climb']
    if cut or not distance:
        distance = sum(planned_routes.distance_m(p) for p in pieces)
    if cut or climb is None:
        gains = [g for g in (planned_routes.gain_m(p) for p in pieces) if g is not None]
        climb = sum(gains) if gains else None
    tol, ele_tol = TOL_M, ELE_TOL_M
    thin = [_thin(p, tol, ele_tol) for p in pieces]
    while sum(map(len, thin)) > MAX_POINTS and tol < 1000:
        tol, ele_tol = tol * 2, ele_tol * 2
        thin = [_thin(p, tol, ele_tol) for p in pieces]
    return {'pieces': thin, 'distance': distance, 'climb': climb, 'cut': cut}


def gpx(name, pieces):
    """The shown pieces as GPX text: a <trkseg> each, so an app doesn't join them across what was cut."""
    return planned_routes.track_gpx(name or DEFAULT_NAME, pieces)


# ── The links ──

def _clean_name(name):
    return ' '.join(str(name or '').split())[:planned_routes.MAX_NAME]


def create(db, kind, target_id, name='', days=None, now=None):
    """Make a link: (its row, the token). days: one of EXPIRY_DAYS, or None for no expiry. Raises ValueError with why not, fit to show.
    Commits."""
    now = time.time() if now is None else now
    if days is not None and days not in EXPIRY_DAYS:
        raise ValueError('Choose one of the times offered.')
    t = target(db, kind, target_id)
    if not t:
        raise ValueError('There is no track here to share.')
    if not shown(db, t):
        raise ValueError('All of it is inside your privacy zones, so there would be nothing to see.')
    token = PREFIX + secrets.token_urlsafe(24)
    cur = db.execute('INSERT INTO SharedLink (riderId, kind, targetId, name, tokenHash, sealedToken, createdAt, expiresAt) '
                     'VALUES (?,?,?,?,?,?,?,?)', [t['riderId'], kind, str(t['id']), _clean_name(name), live_share._hash(token),
                                                  vault.seal(token), now, now + days * 86400 if days else None])
    db.commit()
    return db.execute('SELECT * FROM SharedLink WHERE id=?', [cur.lastrowid]).fetchone(), token


def switch_off(db, link_id, now=None):
    """End a link at once, for good. Returns whether there is one. Commits."""
    n = db.execute('UPDATE SharedLink SET revokedAt=COALESCE(revokedAt, ?), sealedToken=NULL WHERE id=?',
                   [time.time() if now is None else now, link_id]).rowcount
    db.commit()
    return bool(n)


def view(db, token, now=None):
    """What a token opens, while it works: shown()'s answer with the link's name, or None."""
    now = time.time() if now is None else now
    if not isinstance(token, str) or not token.startswith(PREFIX) or len(token) > 100:
        return None
    row = db.execute('SELECT * FROM SharedLink WHERE tokenHash=? AND revokedAt IS NULL AND (expiresAt IS NULL OR expiresAt > ?)',
                     [live_share._hash(token), now]).fetchone()
    t = target(db, row['kind'], row['targetId']) if row else None
    got = shown(db, t) if t else None
    return dict(got, name=row['name'] or DEFAULT_NAME) if got else None


def listing(db, kind=None, target_id=None, now=None):
    """The links, newest first, working ones before ended: [{id, name, kind, targetId, title (the route's or activity's own name), created,
    expires, ended, state: on|off|expired|gone, url}]; only one route's or activity's when it's given. url is None once ended, with no
    outside address to put in it, or when this server's key can't open the token. Links ended over KEEP_ENDED_S ago are deleted (commits)."""
    now = time.time() if now is None else now
    where, args = ('WHERE s.kind=? AND s.targetId=?', [kind, str(target_id)]) if kind else ('', [])
    rows = db.execute(f'''SELECT s.*, a.id AS activityId, a.name AS activityName, a.sportType, p.id AS routeId, p.name AS routeName
                          FROM SharedLink s
                          LEFT JOIN Activity a ON s.kind = 'activity' AND a.id = s.targetId
                          LEFT JOIN PlannedRoute p ON s.kind = 'route' AND p.id = CAST(s.targetId AS INTEGER)
                          {where} ORDER BY s.createdAt DESC, s.id DESC''', args).fetchall()
    def long_over(r):
        return (r['revokedAt'] or r['expiresAt'] or now) <= now - KEEP_ENDED_S

    if any(long_over(r) for r in rows):
        db.execute('DELETE FROM SharedLink WHERE COALESCE(revokedAt, expiresAt) <= ?', [now - KEEP_ENDED_S])
        db.commit()
        rows = [r for r in rows if not long_over(r)]
    base = link_base()[0] if rows else None
    out = []
    for r in rows:
        if r['revokedAt']:
            state = 'off'
        elif r['expiresAt'] and r['expiresAt'] <= now:
            state = 'expired'
        elif r['activityId'] is None and r['routeId'] is None:
            state = 'gone'
        else:
            state = 'on'
        token = live_share.token_of(r) if state == 'on' else None
        out.append({'id': r['id'], 'name': r['name'] or DEFAULT_NAME, 'kind': r['kind'], 'targetId': r['targetId'],
                    'title': r['routeName'] or r['activityName'] or r['sportType'], 'created': live_share._utc(r['createdAt']),
                    'expires': live_share._utc(r['expiresAt']), 'ended': live_share._utc(r['revokedAt']), 'state': state,
                    'url': link(base, token) if base and token else None})
    return sorted(out, key=lambda x: x['state'] != 'on')
