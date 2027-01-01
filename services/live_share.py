"""A live tracking link: while a rider records, a link that anyone they send it to opens in a browser, with no account, to see where they
are, the track so far, and the distance, time and speed or pace (GET /live/<token>, routes/live_share.py).

The phone starts a share for the recording in progress (POST /api/v1/live/share) and keeps posting /api/v1/live, which carries the
recording's id (`recording`), as it did before for Home Assistant (services/live.py). Each reading for that recording is kept on the share
(its last one) and, thinned to a point every THIN_S seconds or THIN_M metres, as the track so far (LivePoint), both in the database: a
reading posted to one web process shows on a page another serves, and a restart mid-ride loses nothing.

A share ends when the recording does (an idle reading), and its link works for AFTER_END_S more, then expires. One that hears nothing for
SILENT_S expires too (a phone that died). Stopping a share revokes it at once. The worker deletes an expired or revoked share's points
(sweep): the saved activity is the record. An unknown, revoked or expired token all read as None, so the page can't tell a guess from a
link that has ended.

What the page shows is only this share's: the sport, the figures, the track, and the rider's first name. Points within HIDE_START_M of
where the share's track began are never shown, nor the position while it's there, so the link doesn't show where the ride started (home,
usually) or where it came back to. Nor anything inside the rider's privacy zones (services/privacy_zones.py).

The token is stored as a SHA-256 hash, for looking it up, and sealed (services/vault.py), for giving the link to the phone again when it
asks for the share it already has.

When a share starts, the link goes by email to each of the rider's contacts ticked for live links (services/contacts.py), from here rather
than the phone: a Watch on its own has no way to send it, and nobody need tap anything. Once per share, never again when the phone is given
the running one. It's sent by the worker (SEND_JOB), so a slow mail server doesn't hold up the phone's request; the phone reads how it went
from the share (recipients), asking again until nobody is left at "sending".

A share can follow one of the rider's saved routes (PlannedRoute, services/planned_routes.py), named when it starts. The share keeps its own
copy of the route's line, simplified (route_copy), so renaming, editing or deleting the route doesn't change a running link, and the copy
goes with the points. Each reading is matched to the line near the last match, at the place nearest where the rider should be by now
(_follow), so a loop or an out-and-back that passes the same road twice doesn't jump ahead or back; that gives the distance done and to
go, and the finish time (_finish_s): the distance and climbing still to go, at the moving pace so far (stops don't count) with the
climbing done allowed for, a metre climbed counting as the athlete's routeClimb metres on the flat (services/route_time.rates). Off the line, the page says so and keeps the last figures. The line is drawn only when the rider chose to
show it (showRoute): the figures are shown either way, as they say how far away the end is but not where. A route usually starts and ends
at home, so the line is cut around both ends (each a HIDE_START_M circle moved a random way off it, as a privacy zone is) and inside the
rider's privacy zones, and the rider's own position and track aren't shown inside those circles either.

While a link runs, the share keeps where the rider has stayed within STOP_RADIUS_M, and since when (stopLat, stopLng, stopSince: _stopped).
When the readings show them stopped there for as long as they chose (contacts.safety_after_min), away from home (not inside a privacy zone,
nor within HIDE_START_M of where the track began, where the link wouldn't show them anyway), the worker emails a safety alert to the contacts
ticked for it (safety_check, SAFETY_JOB), once for that stop (alertFor), and word that it's over to the same people when they move on, finish
or stop sharing. Readings that stop coming never send one: a manual pause stops them, as does no signal in the hills, and the readings
themselves have to cover the whole stop.

Friends linked through the feed whose code shares it (FeedToken.shareOutNow, GET /api/out-now in routes/friends.py) are told the rider is out
now while a link runs, with the sport, when it began and the link (out_now)."""
import bisect
import hashlib
import ipaddress
import json
import math
import random
import re
import secrets
import time
from urllib.parse import urlsplit

from services import contacts, jobs, settings_pages, tracks, vault

PREFIX = 'hwl_'
AFTER_END_S = 3600          # the link works for an hour after the recording ends
SILENT_S = 6 * 3600         # and a share that has heard nothing for this long has ended too
NO_SIGNAL_S = 90            # the page says "No signal since ..." after this long without a reading (services/live.IDLE_AFTER_S)
THIN_S = 10                 # a track point at most every THIN_S seconds ...
THIN_M = 25                 # ... or as soon as the rider is THIN_M metres on
MIN_MOVE_M = 5              # and not while standing still
HIDE_START_M = 300          # nothing shown this close to where the track began
MAX_POINTS = 20_000         # a day at THIN_S
MAX_SENT_TRACK = 5_000      # points the phone may send with a share started mid-recording
MAX_ROUTE_POINTS = 5_000    # a followed route's line, simplified until it has at most this many
CLIMB_TOL_M = 2             # and its climb profile, simplified to this many metres climbed
ON_ROUTE_M = 50             # a reading this close to the route's line is on it
OFF_AFTER = 2               # and this many readings in a row further off are off it
AHEAD_M = 2_000             # a reading is matched first within this far ahead of the last match ...
BEHIND_M = 100              # ... and this far behind it (GPS wanders; the rider turns round)
NEAR_START_M = 200          # this close to the start of a route, a place in its second half isn't where the rider is: a loop ends near its start
MOVING_MPS = 0.5            # slower than this between two points is stopped: the finish time is at the moving pace so far
STOP_RADIUS_M = 50          # readings within this of where a stop began are still that stop (safety alerts); GPS wanders this much standing
OUT_QUIET_S = 3600          # a running link with no reading for this long isn't shown to friends as out now (a phone that died)


SETTINGS_PATH = settings_pages.path('address')
_HOME_SUFFIXES = ('.local', '.lan', '.home', '.home.arpa', '.internal', '.localdomain')


def _home_only(host):
    """Whether an address can only be reached at home (or on this machine): localhost, a private or link-local address, a .local name."""
    host = (host or '').strip('[]').lower()
    if not host or host == 'localhost' or host.endswith('.localhost') or host.endswith(_HOME_SUFFIXES) or '.' not in host and ':' not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip in ipaddress.ip_network('100.64.0.0/10')


def link_base(what='where you are'):
    """(address, None): the outside address the links start with (services/external_url.py). (None, why) when there's none anyone the rider
    sends a link to could open: none saved, not https, or one that only works at home. what: what a link would send, for
    the words (services/share_links.py uses this too)."""
    from services import external_url
    url = external_url.get()
    if not url:
        return None, ('Headwind has no outside address, thus a person away from your home cannot open the link. Set one in Settings → Address '
                      'and login.')
    host = urlsplit(url).hostname
    if _home_only(host):
        return None, (f'The outside address ({host}) works only at your home, thus the person who gets the link cannot open it. In Settings → '
                      'Address and login, set the address of Headwind from outside.')
    if not url.startswith('https://'):
        return None, (f'The outside address does not start with https://, thus a link sends {what} without encryption. Set the https address in '
                      'Settings → Address and login.')
    return url, None


def link(base, token):
    return f'{base}/live/{token}'


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def ensure_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS LiveShare (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId     INTEGER NOT NULL,
            tokenHash   TEXT NOT NULL UNIQUE,
            sealedToken TEXT,                       -- vault.seal of the token, to give the link to the phone again
            recording   TEXT NOT NULL DEFAULT '',   -- the phone's id for the recording ('' from an app that sends none)
            sport       TEXT,
            deviceId    INTEGER,                    -- the phone that started it (DeviceToken.id)
            createdAt   REAL NOT NULL,              -- epoch seconds, as the rest
            reading     TEXT,                       -- JSON: the last reading for this recording (services/live.clean)
            readingAt   REAL,
            startLat    REAL,                       -- where its track began (HIDE_START_M)
            startLng    REAL,
            endedAt     REAL,
            expiresAt   REAL NOT NULL,
            revokedAt   REAL
        )''')
    have = {r[1] for r in db.execute('PRAGMA table_info(LiveShare)').fetchall()}
    for col, defn in (('routeId', 'INTEGER'),               # the saved route it follows, as it was named (PlannedRoute.id)
                      ('showRoute', 'INTEGER NOT NULL DEFAULT 0'),  # whether the page draws the route
                      ('routeLine', 'TEXT'),                # JSON [[lat, lng, metres along, metres climbed so far], ...]: the share's own
                                                            # copy of the line (the climb left out when the route has no heights)
                      ('routeClimb', 'REAL'),               # how many metres on the flat a metre climbed takes as long as, for the finish time
                      ('routeHide', 'TEXT'),                # JSON: the circles cut round its ends, as privacy zones ({lat, lng, radiusM, bearing, shift})
                      ('routeAt', 'REAL'),                  # metres along the line of the last reading on it
                      ('routeSeg', 'INTEGER'),              # and the part of the line it was on
                      ('routeMiss', 'INTEGER NOT NULL DEFAULT 0'),   # readings in a row off the line
                      ('movedM', 'REAL NOT NULL DEFAULT 0'),         # metres of the track between points moving at MOVING_MPS or more
                      ('movedS', 'REAL NOT NULL DEFAULT 0'),         # and the seconds they took: the moving pace so far, for the finish time
                      ('routeUp', 'REAL NOT NULL DEFAULT 0'),        # metres the line climbs over the parts of it matched so far
                      ('stopLat', 'REAL'),                  # where the rider has stayed within STOP_RADIUS_M (_stopped) ...
                      ('stopLng', 'REAL'),
                      ('stopSince', 'REAL'),                # ... since the reading at this time
                      ('alertFor', 'REAL'),                 # the stopSince of the stop a safety alert went out for, until it's over
                      ('alertN', 'INTEGER NOT NULL DEFAULT 0'),     # safety alerts sent on this share: the outbox names them by number
                      ('alertAt', 'REAL')):                 # when the last one went
        if col not in have:
            db.execute(f'ALTER TABLE LiveShare ADD COLUMN {col} {defn}')
    db.execute('CREATE INDEX IF NOT EXISTS idx_liveshare_rider ON LiveShare(riderId, recording)')
    db.execute('''
        CREATE TABLE IF NOT EXISTS LivePoint (
            shareId INTEGER NOT NULL,
            ts      REAL NOT NULL,
            lat     REAL NOT NULL,
            lng     REAL NOT NULL
        )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_livepoint_share ON LivePoint(shareId, ts)')


def _metres(a_lat, a_lng, b_lat, b_lng):
    """Haversine distance in metres."""
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6_371_000 * math.asin(min(1.0, math.sqrt(h)))


def recording_id(value):
    """The phone's recording id as kept: a short string, or '' for none."""
    return str(value or '').strip()[:64]


def _live_sql(now):
    return f'revokedAt IS NULL AND expiresAt > {float(now)!r}'


def open_share(db, rider_id, recording, now=None):
    """The rider's share of this recording that is still running (not ended, revoked or expired), or None."""
    now = time.time() if now is None else now
    return db.execute(f'SELECT * FROM LiveShare WHERE riderId=? AND recording=? AND endedAt IS NULL AND {_live_sql(now)} '
                      'ORDER BY id DESC LIMIT 1', [rider_id, recording_id(recording)]).fetchone()


def token_of(row):
    """The token of a share, or None when this server's key can't open it (a database restored elsewhere)."""
    return vault.unseal(row['sealedToken']) if row and row['sealedToken'] else None


def start(db, rider_id, recording, sport=None, device_id=None, track=None, now=None, route=None, show_route=None, rng=random):
    """Start sharing this recording, or find the share of it that is already running. Returns (row, token, created); token is None for one
    already running whose token can't be opened. `track`: the points recorded before the share began, [[lat, lng, epoch s], ...], kept
    thinned as the start of its track. `route`: the id of the rider's saved route being followed, copied onto the share (route_copy); one
    that isn't theirs, or is gone, is left out. A running share given a route when it has none takes it, and `show_route` (whether the page
    draws it) when it's given. Commits."""
    now = time.time() if now is None else now
    recording = recording_id(recording)
    row = open_share(db, rider_id, recording, now)
    if row:
        changed = False
        if route is not None and not row['routeLine']:
            changed = _attach_route(db, row['id'], rider_id, route, rng)
        if show_route is not None and bool(show_route) != bool(row['showRoute']):
            db.execute('UPDATE LiveShare SET showRoute=? WHERE id=?', [1 if show_route else 0, row['id']])
            changed = True
        if changed:
            db.commit()
            row = db.execute('SELECT * FROM LiveShare WHERE id=?', [row['id']]).fetchone()
        return row, token_of(row), False
    token = PREFIX + secrets.token_urlsafe(24)
    cur = db.execute('INSERT INTO LiveShare (riderId, tokenHash, sealedToken, recording, sport, deviceId, createdAt, expiresAt, showRoute) '
                     'VALUES (?,?,?,?,?,?,?,?,?)', [rider_id, _hash(token), vault.seal(token), recording, (sport or '')[:20] or None,
                                                    device_id, now, now + SILENT_S, 1 if show_route else 0])
    share_id = cur.lastrowid
    sent = _clean_track(track)[-MAX_SENT_TRACK:]
    for p in sent:
        _add_point(db, share_id, p[0], p[1], p[2])
    if route is not None:
        _attach_route(db, share_id, rider_id, route, rng, sent)
    # The reading that came before the share, if it's this recording's: the page has something to show at once
    last = db.execute('SELECT reading, ts FROM LiveReading WHERE riderId=?', [rider_id]).fetchone()
    if last:
        c = json.loads(last['reading'])
        if c.get('state') == 'riding' and recording_id(c.get('recording')) == recording and now - last['ts'] < NO_SIGNAL_S:
            _take(db, db.execute('SELECT * FROM LiveShare WHERE id=?', [share_id]).fetchone(), c, last['ts'])
    db.commit()
    return db.execute('SELECT * FROM LiveShare WHERE id=?', [share_id]).fetchone(), token, True


def route_copy(db, rider_id, route_id, rng=random):
    """The share's copy of one of the rider's saved routes: (line, hide, sport), line as route_line gives it, sport the route's; hide the
    circles cut round its start and finish, as privacy zones (privacy_zones.circle): HIDE_START_M moved a random way off each end, made larger
    by as much, so the cut doesn't draw a circle round the door. None when the route isn't the rider's, is gone, or has fewer than two
    points."""
    from services import privacy_zones
    got = route_line(db, rider_id, route_id)
    if not got:
        return None
    line, sport = got
    hide = [{'lat': p[0], 'lng': p[1], 'radiusM': HIDE_START_M, 'bearing': rng.uniform(0, 360), 'shift': rng.uniform(*privacy_zones.SHIFT)}
            for p in (line[0], line[-1])]
    return line, hide, sport


def route_line(db, rider_id, route_id):
    """One of the rider's saved routes as a line to follow: (line, sport), line [[lat, lng, metres along, metres climbed so far], ...]
    simplified to at most MAX_ROUTE_POINTS (planned_routes.simplify), the climb counted on every point of the route before it's simplified
    (planned_routes.climbed) and left out when the route has no heights; sport the route's. What a live link keeps (route_copy), and what the
    phone and the Watch follow (GET /api/v1/routes/<id>), so the three agree on where along it the athlete is. None when the route isn't the
    rider's, is gone, or has fewer than two points."""
    from services import planned_routes
    try:
        route_id = int(route_id)
    except (TypeError, ValueError):
        return None
    r = db.execute('SELECT track, waypoints, sportType FROM PlannedRoute WHERE id=? AND riderId IS ?', [route_id, rider_id]).fetchone()
    if not r:
        return None
    try:
        raw = json.loads(r['track']) if r['track'] else [[w['lat'], w['lng']] for w in json.loads(r['waypoints'] or '[]')]
    except (TypeError, ValueError, KeyError):
        return None
    full = planned_routes.clean(raw)
    pts = [[p[0], p[1]] for p in full]
    if len(pts) < 2:
        return None
    up = planned_routes.climbed(full)
    tol, climb_tol = planned_routes.SIMPLIFY_M, CLIMB_TOL_M
    keep = _keep(pts, up, tol, climb_tol)
    while len(keep) > MAX_ROUTE_POINTS:
        tol, climb_tol = tol * 2, climb_tol * 2
        keep = _keep(pts, up, tol, climb_tol)
    line, along = [], 0.0
    for i in keep:
        lat, lng = pts[i]
        if line:
            along += _metres(line[-1][0], line[-1][1], lat, lng)
        line.append([lat, lng, round(along, 1)] + ([up[i]] if up else []))
    return line, r['sportType']


def _keep(pts, up, tol, climb_tol):
    """The points of the route the share keeps: planned_routes.simplify's at tol metres, and with heights, the climb's own (_profile at
    climb_tol metres), since simplifying a straight road flattens the hill on it."""
    from services import planned_routes
    keep = set(planned_routes.simplify(pts, tol))
    if up:
        along = [0.0]
        for a, b in zip(pts, pts[1:]):
            along.append(along[-1] + _metres(a[0], a[1], b[0], b[1]))
        keep.update(_profile(along, up, climb_tol))
    return sorted(keep)


def _profile(xs, ys, tol):
    """Douglas-Peucker on a profile: the indexes to keep so that no point left out is more than tol from the straight line between the kept
    points either side of it, measured up and down (metres climbed or height, against metres along)."""
    return set(tracks.keep_indexes(xs, ys, tol, upright=True))


def _climb_cost(db, rider_id, sport):
    """How many metres on the flat a metre climbed takes as long as, for this athlete in this sport (route_time.rates: their own activities,
    else typical figures scaled by how quick they are); 0 for a sport with no climbing or nothing to go on."""
    from services import route_time
    got = route_time.rates(db, rider_id, sport)
    return round(got[1] / got[0], 2) if got and got[0] > 0 else 0.0


def _attach_route(db, share_id, rider_id, route_id, rng=random, track=()):
    """Copy the route onto the share, and match the track it has so far to it, in order. Returns whether there was a route. Does not commit."""
    got = route_copy(db, rider_id, route_id, rng)
    if not got:
        return False
    line, hide, route_sport = got
    share = db.execute('SELECT * FROM LiveShare WHERE id=?', [share_id]).fetchone()
    cost = _climb_cost(db, rider_id, share['sport'] or route_sport) if len(line[0]) > 3 else None
    db.execute('UPDATE LiveShare SET routeId=?, routeLine=?, routeHide=?, routeClimb=?, routeAt=NULL, routeSeg=NULL, routeMiss=0 WHERE id=?',
               [int(route_id), json.dumps(line, separators=(',', ':')), json.dumps(hide), cost, share_id])
    if track:
        state, first = {'at': None, 'seg': None, 'miss': 0}, None
        for p in track:
            state = _follow(line, state, p[0], p[1])
            first = state['at'] if first is None else first
        _save_route_state(db, share_id, state, line, first=first)
    return True


def _route_state(share):
    return {'at': share['routeAt'], 'seg': share['routeSeg'], 'miss': share['routeMiss'] or 0}


def _save_route_state(db, share_id, state, line=None, was=None, first=None):
    """Keep the route state, adding what the line climbs from where it was (was['at'], else `first`) to where it is now to routeUp, when it
    moved on along it. When it went back to an earlier part of the route (_follow), what the line climbs between the two comes off again."""
    up = 0.0
    start = was['at'] if was and was['at'] is not None else first
    if line and len(line[0]) > 3 and start is not None and state['at'] is not None:
        if state['at'] > start:
            up = max(0.0, _climbed_at(line, state['at']) - _climbed_at(line, start))
        elif state['at'] < start - 2 * BEHIND_M:             # a jump, and not the rider turning round
            up = min(0.0, _climbed_at(line, state['at']) - _climbed_at(line, start))
    db.execute('UPDATE LiveShare SET routeAt=?, routeSeg=?, routeMiss=?, routeUp=MAX(0, routeUp+?) WHERE id=?',
               [state['at'], state['seg'], state['miss'], up, share_id])


def _near(line, i, lat, lng):
    """(metres from the position to part i of the line, metres along the line of the nearest point of it)."""
    a, b = line[i], line[i + 1]
    kx = 111_320.0 * math.cos(math.radians(lat))
    ax, ay = (a[1] - lng) * kx, (a[0] - lat) * 111_320.0
    bx, by = (b[1] - lng) * kx, (b[0] - lat) * 111_320.0
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    t = 0.0 if not ll else max(0.0, min(1.0, -(ax * dx + ay * dy) / ll))
    return math.hypot(ax + t * dx, ay + t * dy), a[2] + t * (b[2] - a[2])


def _point_at(line, seg, at):
    """The position at metres `at` along part `seg` of the line."""
    a, b = line[seg], line[seg + 1]
    t = 0.0 if b[2] == a[2] else max(0.0, min(1.0, (at - a[2]) / (b[2] - a[2])))
    return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])


def _match(line, lat, lng, first, last, expect=None):
    """The place on parts first..last of the line within ON_ROUTE_M of the position that is nearest `expect` metres along (where the rider
    should be by now), or, with no expect, the first along. Where the line passes the same road twice (an out-and-back, a loop crossing
    itself) that takes the passing the rider is on. (part, metres along) or None."""
    best = None
    for i in range(first, last + 1):
        d, along = _near(line, i, lat, lng)
        if d > ON_ROUTE_M:
            continue
        key = (along if expect is None else abs(along - expect), d)
        if best is None or key < best[0]:
            best = (key, i, along)
    return (best[1], best[2]) if best else None


def _follow(line, state, lat, lng):
    """The route state ({at, seg, miss}) after a reading at this position. Searched from BEHIND_M behind the last match to AHEAD_M ahead of
    it first, then the rest of the route ahead (rejoining it after a short cut), then the part behind (the match was wrong), taking the place
    nearest the last match plus how far the rider has gone since; the first reading takes the first place along. Off the line, at and seg stay
    and miss counts.
    A loop ends near its start. So near the start, a first reading on the second half only hasn't joined the route yet, and one on the first
    half doesn't jump to the second. At the end of the route the part behind isn't searched: the way home often crosses it.
    The apps do the same: RouteFollower in ios/Shared/RouteFollow.swift and in the Android app's RouteFollow.kt."""
    n = len(line) - 1                        # parts of the line
    if n < 1:
        return state
    total = line[-1][2]
    near_start = _metres(line[0][0], line[0][1], lat, lng) <= NEAR_START_M
    if state['at'] is None:
        got = _match(line, lat, lng, 0, n - 1)
        if got and near_start and got[1] > total / 2:
            return {**state, 'miss': 0}
    else:
        at, seg = state['at'], min(state['seg'] or 0, n - 1)
        was = _point_at(line, seg, at)
        expect = at + _metres(was[0], was[1], lat, lng)
        first = seg
        while first > 0 and line[first][2] > at - BEHIND_M:
            first -= 1
        last = seg
        while last < n - 1 and line[last + 1][2] < at + AHEAD_M:
            last += 1
        got = _match(line, lat, lng, first, last, expect)
        if got is None and last < n - 1:
            got = _match(line, lat, lng, last + 1, n - 1, expect)
            if got and near_start and at < total / 2 < got[1]:
                got = None
        if got is None and first > 0 and total - at > ON_ROUTE_M:
            got = _match(line, lat, lng, 0, first - 1, expect)
    if got is None:
        return {**state, 'miss': state['miss'] + 1}
    return {'at': round(got[1], 1), 'seg': got[0], 'miss': 0}


def _clean_track(track):
    out = []
    for p in track if isinstance(track, list) else []:
        try:
            lat, lng, ts = float(p[0]), float(p[1]), float(p[2])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180 and lat == lat and lng == lng and ts == ts:
            out.append((lat, lng, ts))
    out.sort(key=lambda p: p[2])
    return out


def _add_point(db, share_id, lat, lng, ts):
    """Keep this point if the track has moved on enough since its last one, adding the stretch to it to movedM and movedS when it was moving.
    Also sets where the track began."""
    last = db.execute('SELECT lat, lng, ts FROM LivePoint WHERE shareId=? ORDER BY ts DESC LIMIT 1', [share_id]).fetchone()
    if last:
        if ts <= last['ts']:
            return False
        moved = _metres(last['lat'], last['lng'], lat, lng)
        if moved < MIN_MOVE_M or (moved < THIN_M and ts - last['ts'] < THIN_S):
            return False
        if db.execute('SELECT COUNT(*) FROM LivePoint WHERE shareId=?', [share_id]).fetchone()[0] >= MAX_POINTS:
            return False
        dt = ts - last['ts']
        if moved / dt >= MOVING_MPS:
            db.execute('UPDATE LiveShare SET movedM=movedM+?, movedS=movedS+? WHERE id=?', [moved, dt, share_id])
    else:
        db.execute('UPDATE LiveShare SET startLat=?, startLng=? WHERE id=? AND startLat IS NULL', [lat, lng, share_id])
    db.execute('INSERT INTO LivePoint (shareId, ts, lat, lng) VALUES (?,?,?,?)', [share_id, ts, lat, lng])
    return True


def _stopped(db, share, c, ts):
    """Keep where and since when the rider has stayed within STOP_RADIUS_M (stopLat, stopLng, stopSince), for the safety alert: a reading
    further off starts a new stop there. One whose own accuracy is worse than STOP_RADIUS_M says nothing either way."""
    acc = c.get('acc')
    if acc is not None and acc > STOP_RADIUS_M:
        return
    if share['stopSince'] is None or _metres(share['stopLat'], share['stopLng'], c['lat'], c['lng']) > STOP_RADIUS_M:
        db.execute('UPDATE LiveShare SET stopLat=?, stopLng=?, stopSince=? WHERE id=?', [c['lat'], c['lng'], ts, share['id']])


def _take(db, share, c, ts):
    """One reading for a share: kept as its last, its position added to the track and to the stop it's in. An idle one ends the share."""
    if c.get('lat') is not None and c.get('lng') is not None:
        _add_point(db, share['id'], c['lat'], c['lng'], ts)
        if c.get('state') != 'idle':
            _stopped(db, share, c, ts)
        if share['routeLine']:
            line, was = json.loads(share['routeLine']), _route_state(share)
            _save_route_state(db, share['id'], _follow(line, was, c['lat'], c['lng']), line, was)
    if c.get('state') == 'idle':
        db.execute('UPDATE LiveShare SET reading=?, readingAt=?, endedAt=?, expiresAt=? WHERE id=?',
                   [json.dumps(c), ts, ts, ts + AFTER_END_S, share['id']])
    else:
        db.execute('UPDATE LiveShare SET reading=?, readingAt=?, expiresAt=?, sport=COALESCE(?, sport) WHERE id=?',
                   [json.dumps(c), ts, max(share['expiresAt'], ts + SILENT_S), c.get('sport') or None, share['id']])


def record(db, rider_id, c, now=None):
    """A reading from the phone (services/live.update, already cleaned): given to the rider's running share of its recording, if there is
    one. Returns whether there was. Does not commit."""
    now = time.time() if now is None else now
    share = open_share(db, rider_id, c.get('recording'), now)
    if not share:
        return False
    _take(db, share, c, now)
    return True


def stop(db, rider_id, recording=None, share_id=None, now=None):
    """Stop sharing: the rider's running share of this recording (or the one with this id, if it is theirs), revoked so the link ends at once.
    Its points go now. Returns how many were stopped. Commits."""
    now = time.time() if now is None else now
    if share_id is not None:
        rows = db.execute('SELECT id FROM LiveShare WHERE id=? AND riderId=? AND revokedAt IS NULL', [share_id, rider_id]).fetchall()
    else:
        rows = db.execute(f'SELECT id FROM LiveShare WHERE riderId=? AND recording=? AND {_live_sql(now)}',
                          [rider_id, recording_id(recording)]).fetchall()
    for r in rows:
        db.execute('UPDATE LiveShare SET revokedAt=?, routeLine=NULL, routeHide=NULL, stopLat=NULL, stopLng=NULL WHERE id=?', [now, r['id']])
        db.execute('DELETE FROM LivePoint WHERE shareId=?', [r['id']])
    db.commit()
    return len(rows)


def lookup(db, token, now=None):
    """The share this token opens, while it works: None for an unknown, revoked or expired one alike."""
    now = time.time() if now is None else now
    if not token or not isinstance(token, str) or not token.startswith(PREFIX) or len(token) > 100:
        return None
    return db.execute(f'SELECT * FROM LiveShare WHERE tokenHash=? AND {_live_sql(now)}', [_hash(token)]).fetchone()


def sweep(db, now=None):
    """The points, last reading, route and sealed token of shares that have expired or been stopped: gone; and the shares themselves a day past
    their end, with the record of whom their link was emailed to. The worker runs this with live.go_idle. Returns how many points went. Commits when it changed anything."""
    now = time.time() if now is None else now
    ended = [r[0] for r in db.execute('SELECT id FROM LiveShare WHERE (revokedAt IS NOT NULL OR expiresAt <= ?) AND (reading IS NOT NULL OR '
                                      'sealedToken IS NOT NULL OR routeLine IS NOT NULL OR stopLat IS NOT NULL OR '
                                      'id IN (SELECT shareId FROM LivePoint))',
                                      [now]).fetchall()]
    old = [r[0] for r in db.execute('SELECT id FROM LiveShare WHERE COALESCE(revokedAt, expiresAt) <= ?', [now - 86400]).fetchall()]
    if not ended and not old:
        return 0                        # read only, so the worker takes no write lock every time it looks
    n = 0
    for sid in ended:
        n += db.execute('DELETE FROM LivePoint WHERE shareId=?', [sid]).rowcount
        db.execute('UPDATE LiveShare SET reading=NULL, sealedToken=NULL, startLat=NULL, startLng=NULL, routeLine=NULL, routeHide=NULL, '
                   'routeAt=NULL, routeSeg=NULL, stopLat=NULL, stopLng=NULL WHERE id=?', [sid])
    for sid in old:
        db.execute('DELETE FROM LivePoint WHERE shareId=?', [sid])
        db.execute('DELETE FROM LiveShare WHERE id=?', [sid])
    contacts.forget(db, [about(sid) for sid in old])        # who it was sent to goes with it, and its safety alerts
    db.commit()
    return n


# Sending the link to the rider's contacts

SEND_JOB = 'live_link_send'


def about(share_id):
    """The share, as the contacts' outbox names it (services/contacts.py)."""
    return f'live:{share_id}'


def send_to_contacts(db, share):
    """A share has just started: its link to each of the rider's contacts ticked for live links, by the worker. Returns how many are waiting
    to be sent. Commits."""
    waiting = contacts.queue(db, share['riderId'], about(share['id']), 'live')
    if waiting:
        jobs.enqueue(db, SEND_JOB, {'share': share['id']}, once=False)
    return waiting


def recipients(db, share_id):
    """Who the share's link was sent to and how it went, for the phone: [{name, state: sending|sent|failed, error}]."""
    return contacts.report(db, about(share_id))


def _with_article(words):
    return ('an ' if words[:1] in 'aeiou' else 'a ') + words


def link_message(db, share, url):
    """(subject, text, sender name) of the email that sends a contact the link: who it's from, what it shows, and when it ends."""
    from services import sports
    name = first_name(db, share['riderId']) or 'Someone'
    sport = share['sport'] or ''
    what = _what(share)
    rate = 'pace' if sports.rate_style(sport) in ('pace', 'swim') else 'speed'
    after = 'an hour' if AFTER_END_S == 3600 else f'{AFTER_END_S // 60} minutes'
    text = (f'{name} started {_with_article(what)} and wants you to follow it. This link shows the position of {name} now, the track, and the '
            f'distance, time and {rate}:\n\n{url}\n\nIt opens in all browsers, and you do not need an account. It stops {after} after the {what} '
            f'ends.\n\nHeadwind sent this email because {name} set it to do this. If you reply to it, {name} possibly does not get your reply.\n')
    return f"Follow {name}'s {what} live", text, f'{name} via Headwind'


@jobs.handler(SEND_JOB, quick=True)
def _send_link(job):
    """Email the share's link to the contacts waiting for it. A share stopped (or ended) before this ran sends nothing: its link would
    already be dead."""
    from database import get_db
    db = get_db()
    sid = job['args']['share']
    share = db.execute('SELECT * FROM LiveShare WHERE id=?', [sid]).fetchone()
    token = token_of(share) if share and share['revokedAt'] is None and share['expiresAt'] > time.time() else None
    if not token:
        contacts.fail(db, about(sid), 'The link stopped before Headwind could send it.')
        return
    base, why = link_base()
    if not base:                            # the outside address was changed since the share started
        contacts.fail(db, about(sid), why)
        return
    subject, text, sender = link_message(db, share, link(base, token))
    contacts.deliver(db, about(sid), subject, text, sender_name=sender)


def _what(share):
    """The share's sport in words, for an email: 'ride', 'trail run', or 'activity' for none."""
    from services import sports
    sport = share['sport'] or ''
    words = _LABELS.get(sport) or (sports.label(sport) if sport else 'activity')
    return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', words).lower()       # a sport with no label of its own: 'TrailRun' -> 'trail run'


# The safety alert: stopped away from home for the time the rider chose, with a link running

SAFETY_JOB = 'live_safety_send'


def safety_about(share_id, n):
    """The share's n-th safety alert, as the contacts' outbox names it."""
    return f'{about(share_id)}:safety:{n}'


def clear_about(share_id, n):
    """And the word that it's over."""
    return f'{about(share_id)}:clear:{n}'


def _at_home(db, share, lat, lng):
    """Whether a stop here is at home, or as good as: inside one of the rider's privacy zones, or within HIDE_START_M of where the track began
    (usually home or the car; and the link page doesn't show the rider there, so an alert couldn't say where they are)."""
    from services import privacy_zones
    if share['startLat'] is not None and _metres(share['startLat'], share['startLng'], lat, lng) < HIDE_START_M:
        return True
    zones = privacy_zones.hider(db, share['riderId'])
    return bool(zones) and zones.inside(lat, lng)


def safety_check(db, now=None):
    """The worker's look, with live.go_idle, at the running links' stops. A stop the readings have covered for the rider's chosen time
    (contacts.safety_after_min), away from home (_at_home), with a contact ticked for safety alerts: one alert for it, queued for each of them
    and sent by the worker (SAFETY_JOB). An alert whose stop is over (a reading further off than STOP_RADIUS_M, or the share ended or stopped):
    the word that it's over, to the people the alert went to. A share that expired with no reading since the alert sends nothing more:
    nothing is known. Returns how many emails it queued. Reads only, so takes no write lock, when there's nothing to do."""
    now = time.time() if now is None else now
    rows = db.execute(f'''SELECT * FROM LiveShare s WHERE alertFor IS NOT NULL OR (stopSince IS NOT NULL AND endedAt IS NULL AND {_live_sql(now)}
                          AND readingAt - stopSince >= ? AND EXISTS (SELECT 1 FROM Contact c WHERE c.riderId = s.riderId AND c.safetyAlerts = 1))''',
                      [min(contacts.SAFETY_CHOICES) * 60]).fetchall()
    queued = 0
    for s in rows:
        if s['alertFor'] is not None:
            if s['revokedAt'] is not None:
                kind = 'stopped'
            elif s['endedAt'] is not None:
                kind = 'finished'
            elif s['expiresAt'] <= now:
                kind = None                 # silent for SILENT_S: nothing to say that the alert didn't
            elif s['stopSince'] != s['alertFor']:
                kind = 'moving'
            else:
                continue
            if not db.execute('UPDATE LiveShare SET alertFor=NULL WHERE id=? AND alertFor=?', [s['id'], s['alertFor']]).rowcount:
                continue
            db.commit()
            n = s['alertN']
            if kind and contacts.queue_after(db, s['riderId'], clear_about(s['id'], n), safety_about(s['id'], n), now):
                jobs.enqueue(db, SAFETY_JOB, {'share': s['id'], 'n': n, 'kind': kind, 'stopped': s['alertFor'], 'alerted': s['alertAt'],
                                              'at': now}, once=False)
                queued += 1
            continue
        minutes = contacts.safety_after_min(db, s['riderId'])
        if s['readingAt'] - s['stopSince'] < minutes * 60 or _at_home(db, s, s['stopLat'], s['stopLng']):
            continue
        n = (s['alertN'] or 0) + 1
        if not db.execute('UPDATE LiveShare SET alertFor=stopSince, alertN=?, alertAt=? WHERE id=? AND alertFor IS NULL AND stopSince=?',
                          [n, now, s['id'], s['stopSince']]).rowcount:
            continue
        db.commit()
        if contacts.queue(db, s['riderId'], safety_about(s['id'], n), 'safety', now):
            jobs.enqueue(db, SAFETY_JOB, {'share': s['id'], 'n': n, 'kind': 'alert', 'stopped': s['stopSince'],
                                          'minutes': int((s['readingAt'] - s['stopSince']) // 60), 'at': now}, once=False)
            queued += 1
    return queued


def _clock_at(epoch):
    """'10:42', at home time (services/tz.py)."""
    from datetime import datetime
    from services import tz
    return datetime.fromtimestamp(epoch, tz.zone()).strftime('%H:%M') if epoch else ''


def safety_message(db, share, args, url):
    """(subject, text, sender name) of a safety email: the alert (args kind 'alert'), or the word that it's over ('moving', 'finished',
    'stopped'). url: the live link, or None when it can't be given (stopped, or the outside address changed)."""
    name = first_name(db, share['riderId']) or 'Someone'
    what = _what(share)
    sign = f'Headwind sent this email because {name} set it to do this. If you reply to it, {name} possibly does not get your reply.\n'
    kind = args.get('kind')
    if kind == 'alert':
        mins = max(args.get('minutes') or 0, 1)
        battery = (json.loads(share['reading']) if share['reading'] else {}).get('battery')
        where = (f'This link shows where {name} stopped, and if they moved after that:\n\n{url}\n\n' if url else
                 f'Headwind could not include the live link in this email, thus it cannot show you the position of {name}.\n\n')
        text = (f"{name} stopped at {_clock_at(args.get('stopped'))}, away from home, and has not moved for {mins} minutes. {name} shares this {what} "
                'live, and asked Headwind to tell you when this occurs.\n\n'
                'Often there is no problem: for example, a stop at a café, a puncture or a conversation. '
                f'If you are worried, contact {name}.\n\n' + where +
                (f"The last reading of {name}'s phone battery was {int(battery)}%.\n\n" if battery is not None else '') +
                f'Headwind will send you an email again when {name} moves or the {what} ends.\n\n' + sign)
        return f"{name} has stopped for {mins} minutes", text, f'{name} via Headwind'
    alerted = _clock_at(args.get('alerted'))
    at = _clock_at(args.get('at'))
    if kind == 'moving':
        text = (f"{name} is moving again, from where they stopped at {_clock_at(args.get('stopped'))}. You can ignore the safety alert from "
                f'{alerted}.\n\n' + (f'The live link still shows the position of {name}:\n\n{url}\n\n' if url else '') + sign)
        return f"{name} is moving again", text, f'{name} via Headwind'
    if kind == 'finished':
        text = f'{name} finished the {what} at {at}. You can ignore the safety alert from {alerted}.\n\n' + sign
        return f'{name} finished the {what}', text, f'{name} via Headwind'
    text = (f'{name} stopped the live link of the {what} at {at}, on the phone or watch. You can ignore the safety alert from {alerted}.\n\n' + sign)
    return f'{name} stopped the live link of the {what}', text, f'{name} via Headwind'


@jobs.handler(SAFETY_JOB, quick=True)
def _send_safety(job):
    """Email a safety alert, or the word that it's over, to the contacts waiting for it. An alert whose link was stopped before this ran
    sends nothing: the rider has been at their phone since."""
    from database import get_db
    db = get_db()
    args = job['args']
    sid, n = args['share'], args['n']
    what = safety_about(sid, n) if args['kind'] == 'alert' else clear_about(sid, n)
    share = db.execute('SELECT * FROM LiveShare WHERE id=?', [sid]).fetchone()
    working = share is not None and share['revokedAt'] is None and share['expiresAt'] > time.time()
    if args['kind'] == 'alert' and not working:
        contacts.fail(db, what, 'The link stopped before Headwind could send the alert.')
        return
    if share is None:
        contacts.fail(db, what, 'The link does not exist now.')
        return
    token = token_of(share) if working else None
    base, _ = link_base()
    subject, text, sender = safety_message(db, share, args, link(base, token) if base and token else None)
    contacts.deliver(db, what, subject, text, sender_name=sender)


def safety_sent(db, share_id, n):
    """Who the share's n-th safety alert went to, and how: [{name, state, error}]."""
    return contacts.report(db, safety_about(share_id, n)) if n else []


def out_now(db, rider_id, now=None):
    """The rider's links running now, for friends whose feed code shares it (GET /api/out-now): [{sport, since, url}], sport as the phone
    named it, since the share's start (epoch seconds), url the link (None when it can't be opened here). A link that has ended, or has heard
    nothing for OUT_QUIET_S, isn't one."""
    now = time.time() if now is None else now
    rows = db.execute(f'SELECT * FROM LiveShare WHERE riderId=? AND endedAt IS NULL AND {_live_sql(now)} AND COALESCE(readingAt, createdAt) > ? '
                      'ORDER BY createdAt', [rider_id, now - OUT_QUIET_S]).fetchall()
    base, _ = link_base()
    out = []
    for r in rows:
        token = token_of(r)
        out.append({'sport': r['sport'] or '', 'since': r['createdAt'], 'url': link(base, token) if base and token else None})
    return out


def _hidden(share, lat, lng, zones=None):
    """Whether a position isn't shown: near where the share's track began, or inside one of the rider's privacy zones (a Hider)."""
    if share['startLat'] is not None and _metres(share['startLat'], share['startLng'], lat, lng) < HIDE_START_M:
        return True
    return bool(zones) and zones.inside(lat, lng)


_LABELS = {'OpenWaterSwim': 'Open water swim', 'VirtualRun': 'Treadmill run'}     # the phone's sports services/sports.LABELS doesn't name


def first_name(db, rider_id):
    r = db.execute('SELECT name FROM Rider WHERE id=?', [rider_id]).fetchone()
    name = ((r['name'] if r else '') or '').strip()
    return name.split()[0][:40] if name else ''


def _clock(secs):
    secs = int(max(0, secs or 0))
    return '%d:%02d:%02d' % (secs // 3600, (secs % 3600) // 60, secs % 60) if secs >= 3600 else '%d:%02d' % (secs // 60, secs % 60)


def view(db, share, since=None, now=None):
    """What the page shows for a share: only this share's figures, position and track, and the route it follows (_route_view). `since`: the
    time of the last point the page has (it asks for those after it; the route's line comes only with the first, which has none). Units are
    the rider's setting (services/units.py)."""
    from services import privacy_zones, sports, units
    now = time.time() if now is None else now
    zones = privacy_zones.hider(db, share['riderId'], also=json.loads(share['routeHide']) if share['routeHide'] else ())
    c = json.loads(share['reading']) if share['reading'] else {}
    sport = c.get('sport') or share['sport'] or ''
    style = sports.rate_style(sport)
    dist = c.get('distance_m')
    secs = c.get('elapsed_s')
    avg = dist / secs if dist and secs else None
    pos = None
    hidden = False
    if c.get('lat') is not None and c.get('lng') is not None:
        if _hidden(share, c['lat'], c['lng'], zones):
            hidden = True
        else:
            pos = [c['lat'], c['lng']]
    try:
        since = float(since) if since not in (None, '') else None
    except ValueError:
        since = None
    rows = db.execute('SELECT ts, lat, lng FROM LivePoint WHERE shareId=? AND ts > ? ORDER BY ts',
                      [share['id'], since if since is not None else -1.0]).fetchall()
    points = [[round(r['lat'], 6), round(r['lng'], 6)] for r in rows if not _hidden(share, r['lat'], r['lng'], zones)]
    if share['endedAt']:
        status = 'finished'
    elif not share['readingAt']:
        status = 'waiting'
    elif now - share['readingAt'] > NO_SIGNAL_S:
        status = 'nosignal'
    else:
        status = 'live'
    route = _route_view(db, share, c, zones, since is None, now, status)
    return {
        **route,
        'name': first_name(db, share['riderId']),
        'sport': _LABELS.get(sport) or (sports.label(sport) if sport else 'Activity'),
        'icon': sports.icon(sport) if sport else '',
        'status': status,
        'now': now,
        'updatedAt': share['readingAt'],
        'endedAt': share['endedAt'],
        'expiresAt': share['expiresAt'],
        'distance': units.fmt_dist(dist) if dist and sport not in sports.NO_DISTANCE else None,
        'time': _clock(secs) if secs is not None else None,
        'rateLabel': 'Pace' if style in ('pace', 'swim') else 'Speed',
        'rateNow': units.fmt_rate(c.get('speed_mps'), style) if status == 'live' and c.get('speed_mps') else None,
        'rateAvg': units.fmt_rate(avg, style) if avg else None,
        'battery': c.get('battery'),
        'position': pos,
        'hidden': hidden,
        'points': points,
        'last': rows[-1]['ts'] if rows else since,
    }


def _moving(share, c):
    """(metres, seconds) moving so far: the share's track between points moving at MOVING_MPS or more (movedM, movedS, added as each point
    is kept), so a stop at a café doesn't slow the finish time. With under a minute of that, the reading's own distance and time. None for
    neither."""
    if (share['movedS'] or 0) >= 60 and share['movedM']:
        return share['movedM'], share['movedS']
    d, t = c.get('distance_m'), c.get('elapsed_s')
    return (d, t) if d and t and d / t >= MOVING_MPS else None


def _climbed_at(line, at):
    """Metres climbed from the line's start to `at` metres along it; 0 for a line with no heights."""
    if len(line[0]) < 4 or at <= 0:
        return 0.0
    i = bisect.bisect_right([p[2] for p in line], at)
    if i >= len(line):
        return line[-1][3]
    a, b = line[i - 1], line[i]
    return a[3] + (b[3] - a[3]) * (at - a[2]) / (b[2] - a[2]) if b[2] > a[2] else a[3]


def _finish_s(share, c, line, at):
    """Seconds still to go from `at` metres along the line: the distance left plus its climbing, each metre climbed counted as routeClimb
    metres on the flat, at the moving pace so far (_moving) with the climbing done (routeUp) counted the same way. So a route that ends
    uphill finishes later than its distance alone says, and a hilly start doesn't make the flat run in look slow. None without a pace.

    Checked on two real exports (2026-12-18), each hilly activity (8 m a km or more) replayed as a link following its own line, a quarter,
    half and three quarters of the way with a reading every 5 s, against the moving time left: half the rides came within 11% (3,939 checks)
    and 13% (2,963), with the median 2% early and 5% late; e-bike rides within 11% (300), runs 7% (261), walks 9% (69, 7% at the speed
    alone). At the last ten minutes' pace, as before, the rides were 17% and 19%, and late (median 5% and 11% over), since ten minutes picked
    at random are more often climbing. Descents get no credit: on those exports a kilometre going down took 0.9 to 1.05 times as long as one
    on the flat (1 km stretches against each activity's own flat ones), and crediting them made the finish times worse."""
    moving = _moving(share, c)
    if not moving:
        return None
    dist, secs = moving
    k = share['routeClimb'] or 0.0
    left = max(0.0, line[-1][2] - at)
    up_left = max(0.0, _climbed_at(line, line[-1][2]) - _climbed_at(line, at))
    return secs * (left + k * up_left) / (dist + k * (share['routeUp'] or 0.0))


def _route_view(db, share, c, zones, with_line, now, status):
    """The route part of view(): hasRoute; routeShown; route, the line's pieces outside the hidden circles (its ends, the privacy zones),
    only when shown and with_line; route_done_m and route_left_m along it, with routeDone and routeLeft in the rider's units; offRoute; and
    eta, the epoch time it should end (_finish_s), while it's going. Distance and finish time show when the line doesn't."""
    from services import units
    if not share['routeLine']:
        return {'hasRoute': False}
    line = json.loads(share['routeLine'])
    total = line[-1][2]
    at = share['routeAt']
    out = {'hasRoute': True, 'routeShown': bool(share['showRoute']), 'route': None, 'offRoute': (share['routeMiss'] or 0) >= OFF_AFTER,
           'route_done_m': None, 'route_left_m': None, 'routeDone': None, 'routeLeft': units.fmt_dist(total), 'eta': None}
    if with_line and share['showRoute']:
        out['route'] = [[[round(p[0], 5), round(p[1], 5)] for p in piece] for piece in zones.pieces([[p[0], p[1]] for p in line])]
    if at is not None:
        left = max(0.0, total - at)
        out.update(route_done_m=round(at), route_left_m=round(left), routeDone=units.fmt_dist(at), routeLeft=units.fmt_dist(left))
        if status in ('live', 'nosignal') and left > 0:
            until = share['readingAt'] or now
            secs = _finish_s(share, c, line, at)
            if secs is not None:
                out['eta'] = round(until + secs)
    return out


RECENT_LIST = 20            # Settings → Privacy and sharing lists this many of the latest links


def _utc(epoch):
    """An epoch time as SQLite's datetime('now') writes one, for the fmt_when filter."""
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%d %H:%M:%S') if epoch else None


def listing(db, now=None):
    """The latest links, running first, for Settings → Privacy and sharing: [{id, rider, sport, device, started, ended, state: running|finished|stopped|
    expired, working, url, route, sent, alerts (safety alerts sent), alerted (when the last went), alerted_to}]. A link works (and can be stopped) until it's stopped or expires, an hour after a finished one;
    sweep deletes them a day after. url is None when the outside address has changed since, or the token can't be opened."""
    from services import sports, whose
    now = time.time() if now is None else now
    base, _ = link_base()
    rows = db.execute(f'''SELECT s.*, d.name AS deviceName, r.name AS riderName, (s.revokedAt IS NULL AND s.expiresAt > {float(now)!r}) AS working
                          FROM LiveShare s
                          LEFT JOIN DeviceToken d ON d.id = s.deviceId LEFT JOIN Rider r ON r.id = s.riderId
                          WHERE {whose.shown('s.riderId', or_none=True)}
                          ORDER BY working DESC, s.createdAt DESC LIMIT ?''', [RECENT_LIST]).fetchall()
    out = []
    for r in rows:
        if r['revokedAt']:
            state = 'stopped'
        elif not r['working']:
            state = 'expired'
        elif r['endedAt']:
            state = 'finished'
        else:
            state = 'running'
        token = token_of(r) if r['working'] else None
        sport = r['sport'] or ''
        out.append({'id': r['id'], 'rider': ((r['riderName'] or '').split() or [''])[0], 'device': r['deviceName'],
                    'sport': _LABELS.get(sport) or (sports.label(sport) if sport else 'Activity'), 'icon': sports.icon(sport) if sport else '',
                    'started': _utc(r['createdAt']), 'ended': _utc(r['revokedAt'] or r['endedAt']), 'until': _utc(r['expiresAt']),
                    'state': state, 'working': bool(r['working']), 'url': link(base, token) if base and token else None,
                    'route': bool(r['routeId']), 'sent': [c['name'] for c in recipients(db, r['id']) if c['state'] == 'sent'],
                    'alerts': r['alertN'] or 0, 'alerted': _utc(r['alertAt']),
                    'alerted_to': [c['name'] for c in safety_sent(db, r['id'], r['alertN']) if c['state'] == 'sent']})
    return out
