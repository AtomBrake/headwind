import hashlib
import json
import logging
import math
import os
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime

from flask import Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, stream_with_context, url_for

log = logging.getLogger(__name__)

from database import get_db, query_db
from services.segments import scan_activity_against_segments, scan_all_activities, _refresh_prs, siblings_of
from services.limits import LimitExceeded, bounded_lines
from services.demo import RateLimiter
from services import addresses, peer_http
from services.peer_http import open_peer
from services import elevation, feed_tokens, friend_codes, jobs, logs, nudge, privacy_zones, qr, same_friend, sanity, security_log, sports, token_limit, vault
from services.whose import owner_rider_id
from services import streams as _streams

bp = Blueprint('friends', __name__)

BATCH = 50
FEED_S = 900         # seconds one answer of a friend's feed can take
MAX_RIDERS = 1 << 20  # bytes of a Headwind's list of athletes
MAX_IDS = 100        # rides (?ids=) or segments (?segids=) asked for by id in one request: a short URL, and an interrupted request loses little
NOW_MS = "strftime('%Y-%m-%d %H:%M:%f', 'now')"     # a friend activity's createdAt, to the millisecond: a sync a second after another tells its own apart

def _feed_token():
    """The friend's FeedToken row (what they may read), or 403. Header only: a token in the query string would end up in proxy
    access logs. Looked up by its hash, so there's no secret to compare in constant time. A paused one (services/feed_tokens.py) is
    returned too, so the friend's Headwind syncs quietly: each endpoint shares nothing with it."""
    row = feed_tokens.lookup(request.headers.get('X-Feed-Token', ''))
    if not row:
        _refuse()
    return row


def _refuse():
    """403 for a code that isn't one of ours or was revoked, and 429 for an address that keeps sending them (services/token_limit.py)."""
    wait = token_limit.wrong('friend')
    abort(wait if wait else 403)


def _owner():
    """The instance's owner's Rider row, or None: the only athlete a feed code shares. A friend's Headwind asking, so nobody here is signed in."""
    oid = owner_rider_id()
    return query_db('SELECT * FROM Rider WHERE id=?', [oid], one=True) if oid is not None else None


@bp.route('/api/riders')
def riders_list():
    """Token-authenticated athlete list, for a friend's Headwind adding us: the owner alone, as [{id, name, isDefault, headwind (this
    Headwind's id, services/same_friend.py)}]. A list, as when an
    instance could hold several athletes, so a friend on an older version reads it as before. Empty for a code that doesn't share activities
    or is paused."""
    return jsonify(_riders_for(_feed_token()))


def _riders_for(scope):
    owner = _owner()
    if not scope['shareActivities'] or scope['paused'] or not owner:
        return []
    return [{'id': owner['id'], 'name': owner['name'], 'isDefault': owner['isDefault'], 'headwind': same_friend.own_id(get_db())}]


_code_limiter = RateLimiter(limit=20, window=60)        # exchanges tried from one address, in each web process


@bp.route('/api/friend-code', methods=['POST'])
def friend_code():
    """A friend's Headwind exchanges the one-time code we made them for their feed token (services/friend_codes.py): JSON {invite, claim} ->
    {token, riders (as /api/riders)}. With "check": true, {riders} alone, and the code isn't used up. The same claim gets the same token again,
    in case the reply was lost. A wrong, used, expired or revoked code is one and the same 403; 429 past 20 tries a minute from one address. A
    Headwind from before it answers 404."""
    wait = _code_limiter.check(request.remote_addr or '?')
    if wait:
        resp = jsonify(error='Too many tries. Wait one minute.')
        resp.status_code = 429
        resp.headers['Retry-After'] = str(wait)
        return resp
    d = _connect_json()
    invite, check = d.get('invite'), d.get('check') is True
    token = friend_codes.redeem(get_db(), invite, d.get('claim'), check=check)
    if token is None:
        return jsonify(error=friend_codes.REFUSED), 403
    scope = query_db('SELECT * FROM FeedToken WHERE inviteHash=?', [feed_tokens.hash_of(invite)], one=True)
    resp = jsonify({'riders': _riders_for(scope) if scope else [], **({} if check else {'token': token})})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@bp.route('/api/foods-feed')
def foods_feed():
    """Token-authenticated NDJSON of this instance's own user-made foods (see services/shared_foods.py): the owner's. A token that doesn't
    share foods, or is paused, gets a complete, empty feed, so the friend's copy of our foods is cleared on their next sync."""
    scope = _feed_token()
    share = scope['shareFoods'] and not scope['paused']
    from services import shared_foods

    def generate():
        owner = _owner()
        # No name for a paused code, as in the activities' feed
        yield json.dumps({'type': 'meta', 'name': None if scope['paused'] else owner['name'] if owner else 'Unknown'}) + '\n'
        n = 0
        for rec in (shared_foods.feed_records(owner['id'] if owner else None) if share else ()):
            n += 1
            yield json.dumps(rec) + '\n'
        yield json.dumps({'type': 'end', 'count': n}) + '\n'      # lets the receiver know the feed arrived whole

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


@bp.route('/api/food-image/<ref>')
def food_image(ref):
    """A photo referenced by /api/foods-feed ('<sha1>.<ext>'), and only one it lists: the owner's foods' and the corrections made here, never
    the picture of another athlete's food who lived here (a leftover's), however its name was learnt."""
    scope = _feed_token()
    if not scope['shareFoods'] or scope['paused']:
        abort(403)
    from services import food_cache, shared_foods
    owner = owner_rider_id()
    if not shared_foods.in_feed(owner, 'local:' + ref):
        abort(404)
    food_cache.init_path()
    hit = food_cache.local_image('local:' + ref)
    if not hit:
        abort(404)
    return Response(hit[0], mimetype=hit[1], headers={'Cache-Control': 'no-store'})


@bp.route('/api/avatar')
def avatar():
    """The owner's profile picture, whose version the feed's meta line sends (services/friend_avatars.py), for a friend's Headwind to keep a
    copy of. Accepts ?rider=<name> as /api/feed does; anyone but the owner, a paused code, or no picture of their own: 404."""
    scope = _feed_token()
    owner = _owner()
    rider_name = request.args.get('rider')
    if scope['paused'] or not owner or (rider_name and rider_name.casefold() != owner['name'].casefold()):
        abort(404)
    from services import friend_avatars
    path = friend_avatars.shared_file(owner)
    if not path:
        abort(404)
    with open(path, 'rb') as f:
        data = f.read()
    return Response(data, mimetype='application/octet-stream',
                    headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


def _shared_where(db, scope, owner_id, only=None):
    """(condition, params) on Activity for what this code can see: the owner's, inside its dates (inclusive), and not one whose start hasn't
    happened. Only for a code that shares activities. only: one activity's id."""
    where, args = ['riderId=?'], [owner_id]
    if only is not None:
        where.append('id=?')
        args.append(only)
    if scope['sinceDate']:
        where.append('substr(startDateLocal, 1, 10) >= ?')
        args.append(scope['sinceDate'])
    if scope['untilDate']:
        where.append('substr(startDateLocal, 1, 10) <= ?')
        args.append(scope['untilDate'])
    # A start that hasn't happened (a device clock that was wrong: the 2106 dates) would top every list of theirs until then. Held back
    # from the manifest too, so a friend who has it deletes it; once set_start fixes it, its updatedAt is new and it goes out.
    held, held_args = sanity.not_future_sql(db, ' AND '.join(where), args)
    return ' AND '.join(where + [held]), args + held_args


@bp.route('/api/feed-photo/<int:pid>')
def feed_photo(pid):
    """A photo the feed's 'photos' lines list (services/friend_photos.py): its thumbnail, or with ?size=full the full-size picture. Asked
    afresh each time: 403 for a wrong or revoked code, one that's paused, or one that doesn't share photos or activities; 404 for a photo that
    isn't there, isn't on an activity this code can see, is in a privacy zone, or is a video, all alike, so an id says nothing."""
    from services import friend_photos, photos
    scope = _feed_token()
    if scope['paused'] or not scope['shareActivities'] or not scope['sharePhotos']:
        abort(403)
    db, owner = get_db(), _owner()
    aid = friend_photos.activity_of(db, pid)
    if owner is None or aid is None:
        abort(404)
    name = friend_photos.shared(db, owner['id'], pid, *_shared_where(db, scope, owner['id'], only=aid))
    if not name:
        abort(404)
    resp = send_from_directory(photos.photo_dir(current_app.config['DATABASE']),
                               name if request.args.get('size') == 'full' else photos.thumb_name(name), mimetype='image/jpeg')
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _segment_lines(db, zones, known):
    """(id, version, line) of each segment a code that shares segments sends: ours, not private, not here only for a race, not one that starts or
    ends in a privacy zone, and of a family the friend's Headwind knows. The version is a hash of the line, so it changes when anything a
    friend would get does, and only then: there's nothing to keep up to date here, and a restored backup or a wrong clock can't hide a change."""
    for s in db.execute('SELECT id, name, startLat, startLng, endLat, endLng, '
                        "distanceM, elevationGainM, polyline, COALESCE(sport, 'ride') AS family FROM Segment "
                        "WHERE friendId IS NULL AND COALESCE(challengeOnly, 0) = 0 AND COALESCE(private, 0) = 0"):
        if zones and (zones.inside(s['startLat'], s['startLng']) or zones.inside(s['endLat'], s['endLng'])):
            continue                    # one that starts or ends in a privacy zone would say where it is
        if s['family'] not in known:
            continue                    # a family the friend's Headwind doesn't have
        # `sport` is what a friend on a version before 0.7.3 reads: 'run' for anything on foot, else 'ride'. `family` is the whole answer.
        line = {'type': 'segment', **dict(s), 'sport': 'run' if s['family'] == 'foot' else 'ride'}
        version = hashlib.sha256(json.dumps(line, sort_keys=True).encode()).hexdigest()[:16]
        yield s['id'], version, {**line, 'version': version}


@bp.route('/api/feed')
def feed():
    """Token-authenticated NDJSON stream — no session required.
    Each line is a JSON object with a 'type' field: meta | segment | challenge | ride | manifest | end ('end' only once everything was sent).
    A 'ride' is any of the rider's activities, of any sport (rides only before 0.7.6; the line keeps its name for older friends).
    A 'challenge' (0.7.20 on) is one the rider started and invited this token's friend to, or joined from a friend (services/challenges.feed_lines);
    older friends ignore the line. A 'connect' is a request to link from someone else in a challenge started here, passed on to this token's
    friend (services/connect.py). 'suggestions', 'suggestion' and 'suggestionStatus' are about changes suggested to a challenge the one or the
    other started (services/suggestions.feed_lines). 'challengeInvites', 'challengeJoin' and 'joinRequests' are about friends invited to a challenge
    by someone in it (services/challenge_invites.feed_lines). When any of this changes in a way a friend is waiting on, we POST /api/nudge to their Headwind (nudged, below)
    and it reads this feed again: the nudge itself carries nothing.
    The meta line's `links` prove which friends' codes we hold, so the reader can tie the code they gave us to us (services/feed_tokens.tie).
    shareActivities on the token: share the activities, and the challenges (a race needs the activities).
    Accepts ?since=YYYY-MM-DD and ?rider=<name>. The feed is the owner's, the one athlete a code shares; ?rider= is what a friend's Headwind
    sends with the name it chose from /api/riders when it could choose among several. The token decides whether segments and rides are sent
    at all, and its date window (inclusive) narrows the rides.
    A ?rider= naming anyone but the owner (a leftover athlete the friend followed when codes could share several, or nobody), and anything
    read with a paused code, gets a meta line with no name and an end, and nothing else: no segments, challenges or rides, and no manifest,
    so the friend's Headwind, whatever its version, keeps what it has, stops getting more, and logs no error.
    Since 0.7.6 a friend asks ?manifest=1 instead: the segments and a manifest, [id, updatedAt] of every ride it may have, and no rides; then
    ?ids=<id>,<id>,... for just the rides it is missing or that changed here (no segments). A friend on an older version sends neither and gets
    the rides that started after `since`, as before.
    An activity starting more than a day ahead (sanity.future_start) is in none of it until its date is fixed.
    Nothing inside the rider's privacy zones goes out (services/privacy_zones.py): not a ride's positions or the samples taken there, its start
    point, or a segment that starts or ends in one. Nor a private segment (Segment.private), for any token.
    A friend that also asks ?segments=manifest gets no segment lines with it: the manifest line has 'segments', [id, version] of every one it
    may have (_segment_lines), and ?segids=<id>,<id>,... then sends just those (no rides, no challenges). One that doesn't ask, on a version
    before that, gets every segment line at every sync. Either way a friend whose feed arrived whole knows every segment shared with it, and
    drops one that no longer is (services/segment_sources.forget_unsent). Only the ride and on-foot ones, unless the friend lists the
    families it knows (?families=ride,foot,swim,...): a Headwind from before there were more would take any other for a ride segment.
    A friend that asks ?photos=1 with the manifest also gets, for a code that shares photos, a 'photos' line for each of those activities that
    has any (services/friend_photos.py); the pictures are at /api/feed-photo/<id>. One on a version before that doesn't ask.
    """
    scope = dict(_feed_token())
    owner = _owner()

    since = request.args.get('since')
    rider_name = request.args.get('rider')
    manifest = request.args.get('manifest') == '1'
    ids = [i for i in (request.args.get('ids') or '').split(',') if i][:MAX_IDS] if 'ids' in request.args else None
    seg_manifest = manifest and request.args.get('segments') == 'manifest'
    seg_ids = {i for i in request.args['segids'].split(',')[:MAX_IDS] if i} if 'segids' in request.args else None
    known = set((request.args.get('families') or '').split(',')) | {'ride', 'foot'}     # the segment families the friend's Headwind has
    headwind = same_friend.own_id(get_db())

    def generate():
        from database import get_db as _get_db
        db = _get_db()

        rider = owner if owner and (not rider_name or rider_name.casefold() == owner['name'].casefold()) else None
        if rider is None or scope['paused']:
            # No name: the friend keeps calling them what they did, and learns nothing new, not even whether such an athlete lives here
            yield json.dumps({'type': 'meta', 'name': None}) + '\n'
            yield json.dumps({'type': 'end'}) + '\n'
            return
        zones = privacy_zones.hider(db, rider['id'])     # cut out of all of it (services/privacy_zones.py)
        from services import friend_avatars
        # 'avatar' (1.0 on): the version of their picture, for the friend's Headwind to fetch from /api/avatar when it changes; null for none
        # 'headwind': this Headwind's id, so a friend who has us twice is told (services/same_friend.py)
        meta = {'type': 'meta', 'name': rider['name'], 'avatar': friend_avatars.version(rider), 'headwind': headwind}
        if manifest:                                     # the first request of a sync
            meta['links'] = feed_tokens.links(db, scope)
        yield json.dumps(meta) + '\n'
        share_rides = scope['shareActivities']

        if scope['shareSegments'] and ids is None and not seg_manifest:
            for sid, _, line in _segment_lines(db, zones, known):
                if seg_ids is None or str(sid) in seg_ids:
                    yield json.dumps(line) + '\n'
        if seg_ids is not None:
            yield json.dumps({'type': 'end'}) + '\n'
            return

        owner_id = rider['id']
        if share_rides and ids is None:
            from services import challenges
            for line in challenges.feed_lines(db, rider, scope['id'], zones):
                yield json.dumps(line) + '\n'
            from services import connect
            for line in connect.feed_lines(db, scope['id']):
                yield json.dumps(line) + '\n'
            from services import suggestions
            for line in suggestions.feed_lines(db, scope['id'], zones):
                yield json.dumps(line) + '\n'
            from services import challenge_invites
            for line in challenge_invites.feed_lines(db, scope['id']):
                yield json.dumps(line) + '\n'

        if share_rides:
            where, args = _shared_where(db, scope, owner_id)

        if manifest:
            # Rides no longer shared (Activities unticked): an empty manifest, so they go
            rides = db.execute(f"SELECT id, COALESCE(updatedAt, createdAt, '') FROM Activity WHERE {where}", args).fetchall() \
                if share_rides else []
            line = {'type': 'manifest', 'rides': [[r[0], r[1]] for r in rides]}
            if seg_manifest:                    # an empty list when the code doesn't share segments, so they go
                line['segments'] = [[sid, v] for sid, v, _ in _segment_lines(db, zones, known)] if scope['shareSegments'] else []
            yield json.dumps(line) + '\n'
            if share_rides and scope['sharePhotos'] and request.args.get('photos') == '1':
                from services import friend_photos
                for line in friend_photos.feed_lines(db, zones, where, args):
                    yield json.dumps(line) + '\n'
        elif share_rides:
            if ids is not None:
                where += ' AND id IN ({})'.format(','.join('?' * len(ids)) or "''")
                args.extend(ids)
            elif since:
                where += ' AND startDateLocal > ?'
                args.append(since)
            cur = db.execute(f'''
                SELECT id, name, type, sportType, startDate, startDateLocal, timezone, distance, movingTime,
                       elapsedTime, totalElevationGain, averageSpeed, maxSpeed,
                       averageHeartrate, maxHeartrate, averageWatts, weightedAvgWatts,
                       averageCadence, calories, startLat, startLng, {_streams.sql()},
                       weatherTempC, weatherWindKph, weatherGustKph, weatherWindDir,
                       weatherHumidity, weatherRainMm, weatherCode, weatherSummary, weatherWindRel, steps, elevationSource,
                       COALESCE(updatedAt, createdAt, '') AS updatedAt,
                       (SELECT json_array(t.minLat, t.maxLat, t.minLng, t.maxLng, t.cells) FROM ActivityTrack t WHERE t.activityId = Activity.id) AS _box
                FROM Activity WHERE {where} ORDER BY startDateLocal DESC
            ''', args)
            for row in cur:
                d = dict(row)
                d.pop('type', None)  # avoid collision with the NDJSON routing key
                box = d.pop('_box', None)
                d['streams'] = elevation.without_extra_streams(d.get('streams'))    # a terrain check's spare profiles stay here
                if zones:
                    _cut_for_friend(d, box, zones)
                yield json.dumps({'type': 'ride', **d}) + '\n'
        yield json.dumps({'type': 'end'}) + '\n'

    return Response(stream_with_context(generate()), mimetype='application/x-ndjson')


@bp.route('/api/out-now')
def out_now():
    """Token-authenticated: whether the owner is out now, with a live tracking link running, for a friend's Friends page (services/live_share.
    out_now): {"out": [{sport, since, url}]}, sport as the phone named it, since the link's start (epoch seconds), url the link. Only for a
    code ticked for it (FeedToken.shareOutNow) and not paused; any other gets {"out": []}, as when the owner isn't out, so a friend can't tell
    a code that doesn't share it from an athlete at home. Asked by Headwind 1.0 on; an older one never asks."""
    scope = _feed_token()
    owner = _owner()
    out = []
    if owner and scope['shareOutNow'] and not scope['paused']:
        from services import live_share
        out = live_share.out_now(get_db(), owner['id'])
    resp = jsonify({'out': out})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


OUT_FRESH_S = 60            # a friend's answer to /api/out-now is kept this long ...
OUT_OLD_S = 6 * 3600        # ... a 404 (a Headwind from before it) this long ...
OUT_UNREACHABLE_S = 600     # ... and no answer at all this long, so a page left open doesn't fill the log with the same failure
OUT_MAX = 5                 # links taken from one friend's answer
_out_cache = {}             # friend id -> (until, url and token it was for, [what /friends/out-now shows]), in this process
_out_lock = threading.Lock()


def _clean_out(data, now):
    """A friend's /api/out-now answer, as this page shows it: [{sport, icon, since, url}], each checked, since in home time ('09:12'), url an
    https live link or None. Anything else in the answer is dropped: it's from another server."""
    from datetime import datetime
    from services import tz
    out = []
    for o in (data.get('out') if isinstance(data, dict) and isinstance(data.get('out'), list) else [])[:OUT_MAX]:
        if not isinstance(o, dict):
            continue
        sport = sports.canonical(o.get('sport')) if isinstance(o.get('sport'), str) else ''
        sport = sport[:20] if sport else ''
        since = o.get('since')
        since = float(since) if isinstance(since, (int, float)) and now - 2 * 86400 < since < now + 600 else None
        url = o.get('url')
        good = isinstance(url, str) and len(url) <= 400 and url.startswith('https://') and '/live/hwl_' in url and not any(c in url for c in ' "\'<>\\')
        out.append({'sport': sports.label(sport) if sport else 'Activity', 'icon': sports.icon(sport) if sport else '',
                    'since': datetime.fromtimestamp(since, tz.zone()).strftime('%H:%M') if since else None, 'url': url if good else None})
    return out


def _ask_out_now(friend, now):
    """(what the page shows of a friend's answer, how long to keep it)."""
    url = friend['url'].rstrip('/') + '/api/out-now'
    headers = {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': friend['token'] or ''}
    try:
        resp = open_peer(url, headers, timeout=(5, 8), **peer_http.only(friend))
        try:
            data = json.loads(resp.read(65536) or b'{}')
        finally:
            resp.close()
    except urllib.error.HTTPError as e:
        return [], OUT_OLD_S if e.code == 404 else OUT_UNREACHABLE_S
    except Exception:
        return [], OUT_UNREACHABLE_S
    return _clean_out(data, now), OUT_FRESH_S


@bp.route('/friends/out-now')
def out_now_friends():
    """Which friends are out now, for the Friends page (static/js/friends.js asks when it opens and each minute after): {friends: {id:
    [{sport, icon, since, url}]}}, from each friend's own Headwind (/api/out-now), asked at once with a short wait, each answer kept a while
    (OUT_FRESH_S)."""
    from concurrent.futures import ThreadPoolExecutor
    now = time.time()
    friends = [dict(f) for f in query_db('SELECT id, url, token, publicOnly FROM Friend')]
    result, ask = {}, []
    with _out_lock:
        for f in friends:
            hit = _out_cache.get(f['id'])
            if hit and hit[0] > now and hit[1] == (f['url'], f['token']):
                result[f['id']] = hit[2]
            elif f['url'] and f['token']:
                ask.append(f)
    if ask:
        with ThreadPoolExecutor(max_workers=min(8, len(ask))) as pool:
            answers = list(pool.map(lambda f: _ask_out_now(f, now), ask))
        with _out_lock:
            for f, (shown, keep) in zip(ask, answers):
                _out_cache[f['id']] = (now + keep, (f['url'], f['token']), shown)
                result[f['id']] = shown
    resp = jsonify({'friends': {str(k): v for k, v in result.items() if v}})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _connect_json():
    """The JSON body of a link request (services/connect.py), a suggested change (services/suggestions.py) or an invitation
    (services/challenge_invites.py), or 400."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


@bp.route('/api/connect', methods=['POST'])
def connect_relay():
    """A friend in a challenge started here asks to link with someone else in it, or takes that back (services/connect.relay). Token-
    authenticated, like the feed."""
    from services import connect
    status, answer = connect.relay(get_db(), _feed_token(), _connect_json())
    return jsonify(answer), status


@bp.route('/api/connect/answer', methods=['POST'])
def connect_answer():
    """Someone we asked to link says yes or no (services/connect.answer), with the pending token we made for them: the only thing it opens."""
    from services import connect
    row = feed_tokens.lookup_pending(request.headers.get('X-Feed-Token', ''))
    if not row:
        _refuse()
    status, answer = connect.answer(get_db(), row, _connect_json())
    return jsonify(answer), status


@bp.route('/api/challenge-suggestion', methods=['POST'])
def challenge_suggestion():
    """A friend in a challenge started here suggests a change to it (services/suggestions.receive). Token-authenticated, like the feed. A
    Headwind from before it answers 404."""
    from services import suggestions
    status, answer = suggestions.receive_posted(get_db(), _feed_token(), _connect_json())
    return jsonify(answer), status


@bp.route('/api/challenge-invite', methods=['POST'])
def challenge_invite():
    """A friend invites a friend to a challenge started here, says yes or no to an invitation of ours, or joins with one
    (services/challenge_invites.receive). Token-authenticated, like the feed. A Headwind from before it answers 404."""
    from services import challenge_invites
    status, answer = challenge_invites.receive(get_db(), _feed_token(), _connect_json())
    return jsonify(answer), status


@bp.route('/api/nudge', methods=['POST'])
def nudged():
    """A friend's Headwind says "sync me now": something changed there that we're waiting on (services/nudge.py). Token-authenticated, like the
    feed, with a live code only: a revoked, pending or paused one is a 403. The body is ignored; it only queues our normal sync of that friend.
    200 {"ok": true} whether or not a sync was needed (one is queued already, timed sync is off here, or we don't follow them), so it tells them
    nothing about us; 429 when that friend's nudges have started nudge.LIMIT syncs in nudge.WINDOW_MIN minutes. A Headwind from before it
    answers 404."""
    row = _feed_token()
    if row['paused']:
        abort(403)
    status = nudge.receive(get_db(), row)
    return jsonify({'ok': True} if status == 200 else {'error': 'Too many requests. The next automatic sync gets the changes.'}), status


@bp.route('/friends/connect/<int:req_id>/<action>', methods=['POST'])
def connect_reply(req_id, action):
    """Yes or no to a link request from someone in a challenge (services/connect.py), from the Friends or Challenges page."""
    from services import connect
    db = get_db()
    back = request.form.get('next') or url_for('friends.index')
    if not back.startswith('/') or back.startswith('//') or '\\' in back:
        back = url_for('friends.index')
    if action == 'approve':
        owner = query_db('SELECT name FROM Rider WHERE id=?', [owner_rider_id()], one=True)
        err, name = connect.approve(db, req_id, share_url(), owner['name'] if owner else None)
        if err:
            flash(err, 'error')
        else:
            flash(f'You are now linked with {name}. They are on your Friends page, and the two Headwinds now sync with each other.', 'success')
    elif action == 'decline':
        connect.decline(db, req_id)
    else:
        abort(404)
    return redirect(back)


def _cut_for_friend(d, box, zones):
    """A feed ride's streams and start point with what's inside the rider's privacy zones taken out (services/privacy_zones.py). box: its
    ActivityTrack box and cells as JSON, so a track nowhere near a zone isn't read; None when it has no summary yet."""
    from services import tracks
    b = json.loads(box) if box else None
    ll = []
    if d.get('streams') and (b is None or zones.may_cross(b[:4], b[4])):      # a box that isn't known (one point has none) may be anywhere
        try:
            whole = json.loads(d['streams'])
        except (TypeError, ValueError):
            whole = None
        cut = zones.streams(whole)
        if cut is not None:
            d['streams'] = json.dumps(cut, separators=(',', ':'))
        ll = tracks.latlng_of(cut if cut is not None else whole)
    d['startLat'], d['startLng'] = zones.start(d.get('startLat'), d.get('startLng'), ll)


@bp.route('/friends')
def index():
    settings = query_db('SELECT friendSyncInterval, externalUrl FROM Settings WHERE id=1', one=True)
    sync_interval = settings['friendSyncInterval'] if settings and settings['friendSyncInterval'] is not None else 15

    friends = [_with_activities(dict(f)) for f in query_db('''
        SELECT f.*, r.name AS rider_name, r.avatarPath AS rider_avatar
        FROM Friend f
        LEFT JOIN Rider r ON r.id = f.riderId
        ORDER BY f.name
    ''')]
    from services import segment_sources
    for f in friends:
        f['segments'] = segment_sources.counts(get_db(), f['id'])
        f['readable'] = addresses.plain_on_the_internet(f['url'])

    syncing = syncing_now(get_db())
    from services import external_url
    outside = external_url.describe(settings)['https'] if settings else external_url.https()
    from services import connect
    now, tokens = time.time(), feed_tokens.tokens()
    for t in tokens:
        t['code'] = friend_codes.state(t, now)
        if t['code'] == 'waiting':
            t['code_until'], t['code_secs'] = _clock(t['inviteExpiresAt']), int(t['inviteExpiresAt'] - now)
    return render_template('friends.html', friends=friends, same_friends=same_friend.groups(get_db()), feed_tokens=tokens,
                           sync_interval=sync_interval, syncing=syncing, share_address=outside or request.host_url.rstrip('/'), outside_address=outside,
                           link_requests=connect.waiting(get_db()))


_COUNTED = {'ride', 'run', 'walk', 'hike', 'swim', 'indoor run'}       # sports whose name counts as a noun: "2 new runs", not "2 new yogas"


def _with_activities(f):
    """A Friend row with their newest activity ('latest') and what came in since the Friends page last said so ('new': how many, in words, and
    the newest of them), for the page to show without first picking their rider on the Activities page."""
    from routes.dashboard import _name
    f['latest'], f['new'] = None, None
    if not f['riderId']:
        return f
    cols = 'id, name, sportType, startDateLocal, distance, movingTime'
    # One that starts more than a day ahead (a friend on a version that still sends them) would be their newest until then: left out
    held, held_args = sanity.not_future_sql(get_db(), 'riderId=?', [f['riderId']])
    latest = query_db(f'SELECT {cols} FROM Activity WHERE riderId=? AND {held} ORDER BY startDateLocal DESC LIMIT 1', [f['riderId'], *held_args], one=True)
    if latest:
        f['latest'] = dict(latest, name=_name(latest), when=_day(latest['startDateLocal']))
    if f['newFrom']:
        new = query_db(f'SELECT {cols} FROM Activity WHERE riderId=? AND createdAt >= ? AND {held} ORDER BY startDateLocal DESC',
                       [f['riderId'], f['newFrom'], *held_args])
        if new:
            f['new'] = {'n': len(new), 'text': _count(len(new), [a['sportType'] for a in new]),
                        'newest': dict(new[0], name=_name(new[0]), when=_day(new[0]['startDateLocal']))}
    return f


def _count(n, sport_types):
    """'1 new ride', '3 new runs', '2 new activities' (sports mixed, or one with no noun of its own)."""
    words = {'ride' if sports.is_ride(s) else sports.label(s).lower() for s in sport_types}
    word = words.pop() if len(words) == 1 else 'activity'
    if word not in _COUNTED:
        word = 'activity'
    return f"{n} new {word if n == 1 else 'activities' if word == 'activity' else word + 's'}"


def _day(local):
    """'20 Oct', with the year when it isn't this one."""
    from datetime import datetime
    from services import tz
    from services.dates import day_month, day_month_year
    try:
        d = datetime.fromisoformat(str(local)[:19])
    except ValueError:
        return ''
    return day_month(d) if d.year == tz.today().year else day_month_year(d)


@bp.route('/friends/<int:fid>/seen', methods=['POST'])
def seen(fid):
    """Dismiss the "new activities" note for this friend; the next sync that brings some starts a new one."""
    db = get_db()
    db.execute('UPDATE Friend SET newFrom=NULL WHERE id=?', [fid])
    db.commit()
    return redirect(url_for('friends.index'))


@bp.route('/friends/sync-interval', methods=['POST'])
def set_sync_interval():
    try:
        interval = int(request.form.get('interval', 15))
    except ValueError:
        interval = 15
    db = get_db()
    db.execute('UPDATE Settings SET friendSyncInterval=? WHERE id=1', [interval])
    db.commit()
    return redirect(url_for('friends.index'))


def share_url():
    """The address a friend's instance reaches us on: the outside address (services/external_url.py) when it's https, else the one this
    browser used (often a LAN address, which the page warns about)."""
    from services import external_url
    return external_url.https() or request.host_url.rstrip('/')


def _clock(epoch):
    """An epoch time as the clock here says it: '14:32'."""
    from datetime import datetime
    from services import tz
    return f'{datetime.fromtimestamp(epoch, tz.zone()):%H:%M}'


def _code_json(tid, invite, url):
    code = feed_tokens.invite_code(url, invite)
    expires = query_db('SELECT inviteExpiresAt FROM FeedToken WHERE id=?', [tid], one=True)[0]
    return {'id': tid, 'url': url, 'code': code, 'link': feed_tokens.share_link(code), 'expires_in': friend_codes.TTL, 'expires': _clock(expires)}


def new_code(name, form, url, device_id=None):
    """Make a friend their one-time code (services/friend_codes.py). Returned once: only its hash is kept."""
    invite, tid = friend_codes.create(get_db(), name, form, device_id)
    return _code_json(tid, invite, url)


@bp.route('/friends/tokens', methods=['POST'])
def create_token():
    """Returns the new code once, as JSON, with its QR, and when it runs out: expires ('14:32') and expires_in (seconds)."""
    made = new_code(request.form.get('name'), request.form, share_url())
    security_log.event('friend code made', ok=True)
    made['qr'] = qr.data_url(made['link'])
    return jsonify(made)


def another_code(tid, url, device_id=None):
    """A new code for a friend whose last one ran out or got lost, sharing the same: as new_code, or None once their Headwind has read anything."""
    invite = friend_codes.renew(get_db(), tid, device_id)
    return _code_json(tid, invite, url) if invite else None


_CODE_USED = "That code was already used or revoked, thus you cannot replace it. Load the page again to see its status."


@bp.route('/friends/tokens/<int:tid>/code', methods=['POST'])
def renew_code(tid):
    """A new code for a friend whose last one ran out or got lost, sharing the same, as create_token. The last one stops working. 409 once
    their Headwind has read anything with it."""
    made = another_code(tid, share_url())
    if not made:
        return jsonify(error=_CODE_USED), 409
    made['qr'] = qr.data_url(made['link'])
    return jsonify(made)


@bp.route('/friends/tokens/<int:tid>/plain', methods=['POST'])
def plain_token(tid):
    """The address and a real token, {url, token}, in place of a code nothing has been read with, for a friend whose Headwind is too old to
    exchange one. Shown once, and it works until it's revoked."""
    token = friend_codes.plain_token(get_db(), tid)
    if not token:
        return jsonify(error=_CODE_USED), 409
    security_log.event('friend token shown', ok=True)
    return jsonify({'url': share_url(), 'token': token})


@bp.route('/friends/tokens/<int:tid>', methods=['POST'])
def update_token(tid):
    feed_tokens.update(tid, request.form)
    return redirect(url_for('friends.index') + '#feed-tokens')


@bp.route('/friends/tokens/<int:tid>/resume', methods=['POST'])
def resume_token(tid):
    """A paused code (services/feed_tokens.py) shares the owner's activities, and what else it's set to, from now on: the owner said so."""
    feed_tokens.resume(tid)
    return redirect(url_for('friends.index') + '#feed-tokens')


@bp.route('/friends/tokens/<int:tid>/revoke', methods=['POST'])
def revoke_token(tid):
    feed_tokens.revoke(tid)
    security_log.event('friend code revoked', ok=True)
    from services import connect
    db = get_db()
    connect.forget_token(db, tid)          # a pending one's request is over
    db.commit()
    return redirect(url_for('friends.index') + '#feed-tokens')


NOT_A_CODE = "That is not a friend code from Headwind. A friend code starts with hwfc_ (or headwind://friend)."


def code_riders(url, invite):
    """(riders, None) for who a one-time code connects to, without using it up, or (None, why not)."""
    answer, error = friend_codes.ask(url, invite, check=True)
    return (None, error) if error else (answer['riders'], None)


@bp.route('/friends/probe', methods=['POST'])
def probe():
    """Fetch the rider list from a remote instance to populate the Add Friend dropdown. Takes the address and token, or a
    share code (then the address and token it holds come back too, for the Add form)."""
    data = request.get_json(silent=True) or {}
    url = (data.get('url') or '').strip().rstrip('/')
    token = (data.get('token') or '').strip()
    if data.get('code'):
        shared = feed_tokens.read_code(data['code'])
        if not shared:
            return jsonify({'error': NOT_A_CODE})
        url, token, invite = shared
        if invite:                                       # one-time: used up by Add & Sync, not by looking
            riders, error = code_riders(url, invite)
            error = error or _here_already(url, riders)
            return jsonify({'error': error} if error else {'riders': riders, 'url': url, 'code': data['code'].strip()})
    if not url:
        return jsonify({'error': 'URL required'}), 400
    riders, error = probe_riders(url, token)
    error = error or _here_already(url, riders)
    return jsonify({'error': error} if error else {'riders': riders, 'url': url, 'token': token})


def _here_already(url, riders, but=None):
    """Why the athlete of a Headwind that has just answered can't be added, or None: they're a friend here already (services/same_friend.py). but: the
    friend whose connection is being changed."""
    name = next((r.get('name') for r in riders if isinstance(r, dict) and r.get('id') is not None), None) if isinstance(riders, list) else None
    there = same_friend.already(get_db(), url, name, same_friend.sent_by(riders), but=but)
    return same_friend.refusal(there) if there else None


def probe_riders(url, token, public_only=False):
    """(riders, None) from the friend's /api/riders, or (None, why not)."""
    headers = {'User-Agent': 'Headwind/1.0'}
    if token:
        headers['X-Feed-Token'] = token
    try:
        resp = open_peer(url + '/api/riders', headers, timeout=10, **({'public_only': True} if public_only else {}))
        return json.loads(resp.read(MAX_RIDERS)), None
    except urllib.error.HTTPError as e:
        if e.code == 403:
            return None, 'Their Headwind does not accept that feed token. Check the token and try again.'
        if e.code == 404:
            # Older instance without /api/riders — return a synthetic default entry
            return [{'id': None, 'name': 'Default rider', 'isDefault': 1}], None
        return None, f'Their Headwind answered with an error (HTTP {e.code}).'
    except json.JSONDecodeError:
        log.warning('Fetching riders from a friend: not JSON', exc_info=True)
        return None, "That address answered, but not as a Headwind does. Check the address."
    except ValueError as e:                              # open_peer: not an http(s) address
        return None, str(e)
    except Exception:
        log.warning('Fetching riders from a friend failed', exc_info=True)
        return None, logs.failed('Could not connect to that address')


@bp.route('/friends/add', methods=['POST'])
def add():
    name       = (request.form.get('name')       or '').strip()
    url        = (request.form.get('url')        or '').strip().rstrip('/')
    token      = (request.form.get('token')      or '').strip()
    rider_name = (request.form.get('riderName')  or '').strip() or None

    code = (request.form.get('code') or '').strip()
    if name and code:
        _, error = add_from_code(name, code, rider_name)
        if error:
            flash(f"Headwind did not add {name}. {error}", 'error')
    elif name and url:
        _, error = add_from_token(name, url, token, rider_name)
        if error:
            flash(f"Headwind did not add {name}. {error}", 'error')
    return redirect(url_for('friends.index'))


def add_from_code(name, code, rider_name):
    """Add the friend a code connects to, exchanging a one-time one for their token: (Friend id, None), or (None, why not). The same code
    again, from a second press or after a reply that was lost, finds the friend already added. Another code of someone who is a friend here
    already is refused, and not used up, so Edit can take it."""
    shared = feed_tokens.read_code(code)
    if not shared:
        return None, NOT_A_CODE
    url, token, invite = shared
    if not invite:
        return add_from_token(name, url, token, rider_name)
    db, token = get_db(), friend_codes.token_for(url, invite)

    def added():
        return next((f['id'] for f in db.execute('SELECT id, url, token FROM Friend').fetchall() if (f['url'], f['token']) == (url, token)), None)
    there = added()
    if there is not None:
        return there, None
    riders, error = code_riders(url, invite)
    error = error or _here_already(url, riders)
    if error:
        there = added()                                  # the other of two presses at once may have used it by now
        return (None, error) if there is None else (there, None)
    answer, error = friend_codes.ask(url, invite)
    if error:
        return None, error
    db.execute('BEGIN IMMEDIATE')                        # two presses at once: the second sees the first's friend
    there = added()
    if there is not None:
        db.rollback()
        return there, None
    return add_friend(name, url, answer['token'], _follow(answer['riders'], rider_name), same_friend.sent_by(answer['riders'])), None


def add_from_token(name, url, token, rider_name):
    """Add a friend by address and token, as add_from_code. One whose Headwind doesn't answer now is added all the same, unless the address is a
    friend's already."""
    riders, error = probe_riders(url, token)
    if error:
        riders = [{'id': 0, 'name': rider_name}]
    error = _here_already(url, riders)
    return (None, error) if error else (add_friend(name, url, token, _follow(riders, rider_name), same_friend.sent_by(riders)), None)


def _follow(riders, rider_name):
    """Friend.riderName for a new friend: None, the owner whatever they're called later, but for a Headwind from before 1.0 that holds several
    athletes, where it's the one picked."""
    one = riders[0] if isinstance(riders, list) and len(riders) == 1 and isinstance(riders[0], dict) else {}
    return None if one.get('isDefault') else rider_name


def add_friend(name, url, token, rider_name, headwind_id=None, public_only=False):
    """Store the friend and start their first sync. headwind_id: their Headwind's id, when it said (services/same_friend.py). public_only: another
    Headwind sent the address, so it may only be a public one (services/peer_http.py). Returns the Friend id."""
    db = get_db()
    cur = db.execute('INSERT INTO Friend (name, url, token, riderName, headwindId, publicOnly) VALUES (?,?,?,?,?,?)',
                     [name, url, vault.seal(token), rider_name, headwind_id, int(public_only)])
    db.commit()
    start_sync(cur.lastrowid, name)
    return cur.lastrowid


def link_problem(name, url, token):
    """Why the address and token that another Headwind sent can't be used for link_friend, or None. For a friend who is here already, the new token
    must work there first: it takes the place of theirs, and whoever sent it may not be them."""
    public = peer_http.others_must_be_public()
    if public and addresses.is_private(url):
        return peer_http.NOT_PUBLIC
    if same_friend.already(get_db(), url, name):
        return probe_riders(url, token, public)[1]
    return None


def link_friend(name, url, token):
    """add_friend for a link two Headwinds have just agreed on (services/connect.py). For someone at that address who is a friend here already, the
    new token takes the place of the one we had, which may share less: they'd not have been asked to link if it did for the challenge."""
    db = get_db()
    there = same_friend.already(db, url, name)
    if not there:
        return add_friend(name, url, token, None, public_only=peer_http.others_must_be_public())
    db.execute('UPDATE Friend SET publicOnly=CASE WHEN url=? THEN publicOnly ELSE ? END, url=?, token=? WHERE id=?',
               [url, int(peer_http.others_must_be_public()), url, vault.seal(token), there['id']])
    db.commit()
    start_sync(there['id'], there['name'])
    return there['id']


def start_sync(friend_id, name):
    """Sync one friend in the background worker, shown on Settings → Status and logs: a first sync can take minutes, longer than a request should hold one
    of the server's threads. False when a sync of them is already queued or running: the page waits for that one instead."""
    db = get_db()
    if friend_id in syncing_now(db):
        return False
    jobs.enqueue(db, 'friend_sync', {'friend': friend_id, 'name': name}, once=False)
    return True


@jobs.handler('friend_sync')
def _sync_job(job):
    """One friend, from the page. When the automatic sync has them, after it: theirs is over by then, and this one finds little or nothing new."""
    from services import tasks
    friend_id, name = job['args']['friend'], job['args']['name']
    db = get_db()
    row = tasks.start(db, 'friend_sync', 'Friend sync')
    while not _claim(friend_id):
        time.sleep(1)
    try:
        count, err = _run_claimed(friend_id)
    except Exception:
        log.exception('Sync of friend %s failed', friend_id)
        count, err = 0, logs.failed('The sync failed')
    jobs.progress(db, job['id'], synced=count, error=err)
    tasks.finish(db, row, f"{name}: " + (f"{count} new or changed activit{'ies' if count != 1 else 'y'}." if count else 'nothing new.'),
                 f'{name}: {err}' if err else None)


@jobs.handler('friends_autosync')
def _autosync_job(job):
    """Every friend in turn, every Settings.friendSyncInterval minutes (app._friends_autosync queues it), as one run on Settings → Status and logs. Its
    progress says which friend it's on and how each went, for the Friends page (syncing_now, sync_status)."""
    from services import tasks
    db = get_db()
    friends = query_db('SELECT id, name FROM Friend')
    if not friends:
        return
    task_id = tasks.start(db, 'friend_sync', 'Friend sync')
    failed, rides, results = [], 0, {}
    for f in friends:
        jobs.progress(db, job['id'], friend=f['id'], results=results)
        try:
            res = _do_sync(f['id'])                   # (activities new or changed here, error text or None)
            results[str(f['id'])] = list(res)
            if res[1] == ALREADY:                         # their nudge or the page's Sync has them: nothing failed
                results[str(f['id'])] = [0, None]
            elif res[1]:
                failed.append(f"{f['name']}: {str(res[1])[:80]}")
            else:
                rides += res[0] or 0
        except Exception:
            results[str(f['id'])] = [0, logs.failed('The sync failed')]
            failed.append(f"{f['name']}: the sync failed, the details are in the log")
            log.warning('Auto-sync failed for friend %s', f['id'], exc_info=True)
    jobs.progress(db, job['id'], friend=None, results=results)
    n = len(friends)
    summary = f"{n - len(failed)} of {n} friend{'s' if n != 1 else ''} synced, " + \
        (f"{rides} new or changed activit{'ies' if rides != 1 else 'y'}." if rides else 'nothing new.')
    if failed and len(failed) < n:
        summary += ' Failed: ' + '; '.join(failed)
    tasks.finish(db, task_id, summary, '; '.join(failed) if failed and len(failed) == n else None)


def _sync_jobs(db, where, limit=None):
    rows = db.execute(f"SELECT kind, args, state, progress, error FROM Job WHERE kind IN ('friend_sync', 'friends_autosync') AND {where} "
                      f"ORDER BY id DESC{f' LIMIT {limit}' if limit else ''}").fetchall()
    return [(r['kind'], json.loads(r['args']), r['state'], json.loads(r['progress'] or '{}'), r['error']) for r in rows]


def syncing_now(db):
    """The ids of the friends a sync is queued or running for: one from the page, or the one the automatic sync is on."""
    out = set()
    for kind, args, state, progress, _ in _sync_jobs(db, "state IN ('queued', 'running')"):
        if kind == 'friend_sync':
            out.add(args['friend'])
        elif progress.get('friend'):
            out.add(progress['friend'])
    return out


@bp.route('/friends/<int:fid>/sync', methods=['POST'])
def sync(fid):
    """Starts the sync and answers at once; the page then asks sync_status until it's done."""
    friend = query_db('SELECT name FROM Friend WHERE id=?', [fid], one=True)
    if not friend:
        return jsonify({'ok': False, 'error': 'Friend not found'}), 404
    start_sync(fid, friend['name'])
    return jsonify({'ok': True, 'running': True})


@bp.route('/friends/<int:fid>/sync/status')
def sync_status(fid):
    """{'running': true} while a sync of this friend runs (the one the page started, or the automatic one), then how the last one went:
    ok, synced (activities new or changed here) and error."""
    db = get_db()
    if fid in syncing_now(db):
        return jsonify({'running': True})
    for kind, args, state, progress, error in _sync_jobs(db, "state IN ('done', 'failed')", limit=50):
        if kind == 'friend_sync' and args['friend'] == fid:
            count, err = progress.get('synced', 0), progress.get('error') or error
        elif kind == 'friends_autosync' and str(fid) in progress.get('results', {}):
            count, err = progress['results'][str(fid)]
        else:
            continue
        return jsonify({'running': False, 'ok': err is None, 'synced': count, 'error': err})
    return jsonify({'running': False, 'ok': False, 'error': 'No sync of this friend has run recently.'})


@bp.route('/friends/<int:fid>/connection', methods=['POST'])
def set_connection(fid):
    """A friend's new address, new token, or a new code holding both (they moved their server, or made a token just for us), keeping
    their activities. A blank address or token keeps the one we have. Saved only once the new address answers with the token."""
    friend = query_db('SELECT * FROM Friend WHERE id=?', [fid], one=True)
    if not friend:
        abort(404)
    back = redirect(url_for('friends.index'))
    code, invite = (request.form.get('code') or '').strip(), None
    if code:
        shared = feed_tokens.read_code(code)
        if not shared:
            flash(NOT_A_CODE, 'error')
            return back
        url, token, invite = shared
    else:
        url = (request.form.get('url') or '').strip().rstrip('/') or friend['url']
        token = (request.form.get('token') or '').strip() or friend['token'] or ''     # read opened (vault.row_factory)
    if not invite and url == friend['url'] and token == (friend['token'] or ''):
        flash(f"{friend['name']} already uses that address and token. Nothing changed.", 'warning')
        return back
    riders, error = code_riders(url, invite) if invite else probe_riders(url, token)
    if error:
        flash(f"Nothing changed for {friend['name']}, because the new connection did not work. {error}", 'error')
        return back
    error = _here_already(url, riders, but=fid)
    if error:
        flash(f"Nothing changed for {friend['name']}. {error}", 'error')
        return back
    names = {r.get('name') for r in (riders if isinstance(riders, list) else []) if isinstance(r, dict) and r.get('id') is not None}
    # Someone else's connection would take away all their activities here. Whom we follow: the athlete picked, else the one the last sync named
    synced = query_db('SELECT name FROM Rider WHERE id=?', [friend['riderId']], one=True)
    follows = friend['riderName'] or (synced['name'] if synced else None)
    same_headwind = friend['headwindId'] and friend['headwindId'] == same_friend.sent_by(riders)
    if follows and names and follows not in names and not same_headwind:
        flash(f"Nothing changed for {friend['name']}. The Headwind at {url} has no athlete with the name {follows}.", 'error')
        return back
    if invite:                                           # only now, so a code that turns out to be someone else's isn't used up
        answer, error = friend_codes.ask(url, invite)
        if error:
            flash(f"Nothing changed for {friend['name']}, because the new connection did not work. {error}", 'error')
            return back
        token = answer['token']
    db = get_db()
    db.execute('UPDATE Friend SET url=?, token=?, publicOnly=0 WHERE id=?', [url, vault.seal(token), fid])     # the owner's own choice now
    db.commit()
    log.info('Friends: connection for "%s" changed%s', friend['name'], f' to {url}' if url != friend['url'] else ' (new token)')
    start_sync(fid, friend['name'])
    flash(f"{friend['name']} now connects to {url}. The sync from there has started.", 'success')
    return back


@bp.route('/friends/<int:fid>/combine', methods=['POST'])
def combine(fid):
    """One friend of the links that go to the same Headwind as this one (services/same_friend.combine), then a sync of the one kept."""
    db = get_db()
    ids = next(([f['id'] for f in g] for g in same_friend.groups(db) if fid in [f['id'] for f in g]), [])
    if syncing_now(db) & set(ids):
        flash('A sync of this friend is in progress. Wait until it is complete, then try again.', 'warning')
        return redirect(url_for('friends.index'))
    kept = same_friend.combine(db, fid)
    if kept:
        start_sync(kept['id'], kept['name'])
        flash(f"{kept['name']} is now one friend, at {kept['url']}.", 'success')
    return redirect(url_for('friends.index'))


@bp.route('/friends/<int:fid>/delete', methods=['POST'])
def delete(fid):
    db = get_db()
    remove_friend(db, fid, keep_segments=request.form.get('keepSegments') == '1')
    same_friend.mark(db)                                 # one who was here twice may be here once now
    db.commit()
    return redirect(url_for('friends.index'))


def remove_friend(db, fid, keep_segments=False):
    """A friend, their activities, and the segments only they send (keep_segments: those become ours). Commits."""
    friend = query_db('SELECT riderId FROM Friend WHERE id=?', [fid], one=True)
    seg_ids = set()
    if friend and friend['riderId']:
        # only the segments their activities had efforts on can have a new PR once those go
        seg_ids = {r[0] for r in db.execute('SELECT DISTINCT e.segmentId FROM SegmentEffort e JOIN Activity a ON a.id = e.activityId '
                                            'WHERE a.riderId=?', [friend['riderId']])}
        db.execute('DELETE FROM SegmentEffort WHERE activityId IN '
                   '(SELECT id FROM Activity WHERE riderId=?)', [friend['riderId']])
        from services import best_efforts
        best_efforts.delete_for(db, 'activityId IN (SELECT id FROM Activity WHERE riderId=?)', [friend['riderId']])
        db.execute('DELETE FROM Activity WHERE riderId=?', [friend['riderId']])
        db.execute('DELETE FROM RiderSettings WHERE riderId=?', [friend['riderId']])    # none is made for one, but a rider's row goes with it
        from services import friend_avatars
        friend_avatars.clear(db, friend['riderId'])     # their picture's file
        db.execute('DELETE FROM Rider WHERE id=?', [friend['riderId']])
    # Their segments: the ones only they send go, with every effort on them, unless kept (they're ours then); one someone else sends stays
    from services import segment_sources
    segment_sources.forget_friend(db, fid, keep=keep_segments)
    from services import challenges
    feed_tokens.forget_friend(db, fid)
    challenges.forget_friend(db, fid)                  # after their segments: a race on one of them finds or adds it again
    db.execute('DELETE FROM Friend WHERE id=?', [fid])
    db.commit()

    for (sid,) in db.execute(f"SELECT id FROM Segment WHERE id IN ({','.join('?' * len(seg_ids))})", list(seg_ids)).fetchall():
        _refresh_prs(db, sid)          # the ones still here: the friend's own segments went with them
    db.commit()


@bp.route('/friends/<int:fid>/keep-segments', methods=['POST'])
def keep_segments(fid):
    """Keep all of a friend's segments (services/segment_sources.keep_all): ours from now on, staying when they go."""
    db = get_db()
    friend = query_db('SELECT name FROM Friend WHERE id=?', [fid], one=True)
    if not friend:
        abort(404)
    from services import segment_sources
    n = segment_sources.keep_all(db, fid)
    db.commit()
    flash(f"{n} of {friend['name']}'s segments {'is' if n == 1 else 'are'} now yours. {'It stays' if n == 1 else 'They stay'} if you remove {friend['name']}."
          if n else f"All of {friend['name']}'s segments are already yours.", 'success')
    return redirect(url_for('friends.index'))


_syncing = set()                 # friend ids with a sync running in this process (the worker): a second would only fight the first for the write lock
_syncing_lock = threading.Lock()


ALREADY = 'Already syncing'


def _claim(friend_id):
    with _syncing_lock:
        if friend_id in _syncing:
            return False
        _syncing.add(friend_id)
        return True


def _do_sync(friend_id):
    """Rides + segments, then the friend's shared foods. A foods problem never fails the ride sync."""
    if not _claim(friend_id):
        return 0, ALREADY
    return _run_claimed(friend_id)


def _run_claimed(friend_id):
    """_do_sync once _claim has said yes: the sync, then the friend is free again."""
    try:
        return _do_sync_once(friend_id)
    finally:
        with _syncing_lock:
            _syncing.discard(friend_id)


def _do_sync_once(friend_id):
    result = _do_ride_sync(friend_id)
    try:
        from services import shared_foods
        friend = query_db('SELECT * FROM Friend WHERE id=?', [friend_id], one=True)
        if friend:
            n, err = shared_foods.sync_friend(friend)
            if err:
                log.info('Shared foods sync for "%s": %s', friend['name'], err)
    except Exception as e:
        log.warning('Shared foods sync failed for friend %s: %s', friend_id, e)
    return result


_SHARED_COLS = ['name', 'type', 'sportType', 'startDate', 'startDateLocal', 'timezone', 'distance', 'movingTime', 'elapsedTime', 'totalElevationGain',
              'averageSpeed', 'maxSpeed', 'averageHeartrate', 'maxHeartrate', 'averageWatts', 'weightedAvgWatts', 'averageCadence', 'calories',
              'startLat', 'startLng', 'streams', 'weatherTempC', 'weatherWindKph', 'weatherGustKph', 'weatherWindDir', 'weatherHumidity',
              'weatherRainMm', 'weatherCode', 'weatherSummary', 'weatherWindRel', 'steps', 'elevationSource']
_MAX_NUMBER = 1e9        # a figure of a friend's activity: 30 years in seconds
_DATES = {'startDate', 'startDateLocal'}
_TEXT_COLS = {'name', 'type', 'sportType', 'startDate', 'startDateLocal', 'timezone', 'weatherSummary', 'weatherWindRel', 'elevationSource'}
_MAX_TEXT = 500
_MAX_NAME = 100
MAX_SYNC_S = 3 * 3600               # all of one sync: what it did not get, the next one asks for
MAX_ACTIVITIES, MAX_SEGMENTS = 50_000, 20_000      # of one friend
MIN_FREE = 1024 ** 3                # bytes: with less than this free on the disk, no more is fetched
_COMPARE_S = 120                    # seconds of one sync for the search of a friend's segments among the ones here
_REMOTE_ID = re.compile(r'[A-Za-z0-9_.:-]{1,100}')
_ZERO_IF_MISSING = {'distance', 'movingTime', 'elapsedTime', 'totalElevationGain', 'averageSpeed', 'maxSpeed'}


_UNSENT = object()       # a meta line without 'avatar': a Headwind from before 1.0, or an athlete no longer shared


class _Pull:
    """What one friend sync has received so far."""
    def __init__(self, friend):
        self.friend = friend
        self.name = friend['name']
        self.rider_id = friend['riderId']
        self.rides = {}          # local id -> the friend's updatedAt for it (None from a version before 0.7.6): stored, not matched yet
        self.new = 0             # of those, missing here before
        self.changed = 0         # and different from what was here: the rest came again unchanged (an old feed's ?since=, a stopped sync)
        self.segments = 0
        self.sent_segments = set()   # the ids there of every segment line: what a complete sync keeps (segment_sources.forget_unsent)
        self.manifest = None     # remote id -> updatedAt, every ride the friend shares (0.7.6 on)
        self.seg_manifest = None # segment id there -> version, every segment the friend shares; None from a version that sends every line
        self.challenges = set()  # uids of the challenges the friend is in (0.7.20 on)
        self.connects = set()    # rids of the link requests the friend passes on to us (services/connect.py)
        self.suggested = None    # rids of the changes they suggest to our challenges, None when the feed doesn't say (services/suggestions.py)
        self.stands = set()      # rids of ours to theirs that it says where they stand
        self.invites = None      # rids of the friends they invite to our challenges, None when it doesn't say (services/challenge_invites.py)
        self.passing = set()     # rids of our requests to join a challenge that they pass on to its starter
        self.complete = False    # the feed said 'end'
        self.photos = {}         # their activity's id -> its photos, every one they share (services/friend_photos.py)
        self.avatar = _UNSENT    # the version of their picture the meta line sent (services/friend_avatars.py), None for none
        self.until = time.monotonic() + MAX_SYNC_S
        self.compare = _COMPARE_S        # seconds left for it
        self.owner = owner_rider_id()   # whose a challenge invitation is: the instance's owner until each user has their own friends (release G)


def _open_feed(friend, params):
    url = friend['url'].rstrip('/') + '/api/feed' + ('?' + '&'.join(params) if params else '')
    headers = {'User-Agent': 'Headwind/1.0'}
    if friend['token']:
        headers['X-Feed-Token'] = friend['token']
    log.info('Friends sync: streaming feed for "%s" from %s', friend['name'], url)
    try:
        return open_peer(url, headers, timeout=(60, FEED_S), **peer_http.only(friend)), None
    except urllib.error.HTTPError as e:
        log.warning('Friends sync: HTTP %s from %s', e.code, url)
        return None, f'HTTP {e.code} from {url}'
    except ValueError as e:                              # open_peer: not an http(s) address
        return None, str(e)
    except Exception:
        log.warning('Friends sync: connect failed for "%s"', friend['name'], exc_info=True)
        return None, logs.failed('Could not connect to their server')


def _read_feed(db, pull, resp):
    """Store everything in one feed response as it lands. Returns an error text, or None."""
    friend_id = pull.friend['id']
    try:
        for raw_line in bounded_lines(resp, 500 * 1024 ** 2, 2_000_000, FEED_S):
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line.decode())
            except Exception:
                continue

            t = obj.get('type')

            if t == 'meta':
                # No name: the athlete we follow isn't shared with us there (any more: a leftover athlete since codes share the owner only),
                # or their Headwind doesn't know them ('Unknown' from a version before that). Theirs keeps the name it has; and with no
                # manifest after it, what we have of theirs stays and nothing new comes, without an error.
                sent = ' '.join(obj['name'].split())[:_MAX_NAME] if isinstance(obj.get('name'), str) and obj['name'] != 'Unknown' else None
                if not sent and pull.rider_id:
                    pull.name = (db.execute('SELECT name FROM Rider WHERE id=?', [pull.rider_id]).fetchone() or [None])[0] or pull.friend['name']
                    continue
                pull.name = sent or pull.friend['name']
                if 'avatar' in obj:
                    pull.avatar = obj['avatar']
                feed_tokens.tie(db, pull.friend, obj.get('links'))
                headwind_id = same_friend.clean(obj.get('headwind'))
                db.execute('UPDATE Friend SET headwindId=? WHERE id=?', [headwind_id, friend_id])
                if headwind_id and sent:            # the owner of a Headwind with one athlete: followed under any name they take
                    db.execute('UPDATE Friend SET riderName=NULL WHERE id=?', [friend_id])
                if not pull.rider_id:
                    db.execute('INSERT INTO Rider (name, isDefault) VALUES (?, 0)', [pull.name])
                    pull.rider_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
                    db.execute('UPDATE Friend SET riderId=? WHERE id=?', [pull.rider_id, friend_id])
                    log.info('Friends sync: created rider "%s" (id=%s)', pull.name, pull.rider_id)
                else:
                    db.execute('UPDATE Rider SET name=? WHERE id=?', [pull.name, pull.rider_id])

            elif t == 'segment':
                if isinstance(obj.get('id'), int):
                    pull.sent_segments.add(obj['id'])       # sent, even if it's ignored here: not one they took back
                if pull.segments < MAX_SEGMENTS and pull.compare > 0:      # else the next sync asks for it
                    began = time.monotonic()
                    if _store_segment(db, friend_id, obj):
                        pull.segments += 1
                    pull.compare -= time.monotonic() - began

            elif t == 'challenge':
                from services import challenges
                uid = challenges.store_from_friend(db, friend_id, obj, pull.owner)
                if uid:
                    pull.challenges.add(uid)

            elif t == 'connect':
                from services import connect
                rid = connect.store_from_friend(db, friend_id, obj)
                if rid:
                    pull.connects.add(rid)

            elif t == 'suggestions':
                from services import suggestions
                pull.suggested = suggestions.listed(obj)

            elif t == 'suggestion':
                from services import suggestions
                suggestions.store_from_friend(db, friend_id, obj)

            elif t == 'suggestionStatus':
                from services import suggestions
                rid = suggestions.store_status(db, friend_id, obj)
                if rid:
                    pull.stands.add(rid)

            elif t == 'challengeInvites':
                from services import challenge_invites
                pull.invites = challenge_invites.listed(obj)

            elif t == 'challengeJoin':
                from services import challenge_invites
                rid = challenge_invites.store_join(db, friend_id, obj)
                if rid:
                    pull.connects.add(rid)

            elif t == 'joinRequests':
                from services import challenge_invites
                pull.passing = challenge_invites.listed(obj)

            elif t == 'ride' and pull.rider_id:
                aid, kind = _store_ride(db, friend_id, pull.rider_id, obj)
                if aid is None:
                    continue
                if kind:
                    sanity.flag(db, aid)                # a ride at 2,500 mph, or from a device whose clock was wrong: out of the analytics here
                if aid not in pull.rides:
                    pull.new += kind == 'new'
                    pull.changed += kind == 'changed'
                pull.rides[aid] = obj['updatedAt'][:40] if isinstance(obj.get('updatedAt'), str) else None
                if len(pull.rides) % BATCH == 0:
                    log.info('Friends sync: streamed %d activities for "%s"…', len(pull.rides), pull.name)

            elif t == 'manifest':
                rides = obj.get('rides') if isinstance(obj.get('rides'), list) else []
                pull.manifest = {str(r[0]): r[1] if isinstance(r[1], str) else '' for r in rides[:MAX_ACTIVITIES]
                                 if isinstance(r, list) and len(r) == 2}
                if isinstance(obj.get('segments'), list):
                    pull.seg_manifest = {r[0]: r[1] for r in obj['segments'][:MAX_SEGMENTS] if isinstance(r, list) and len(r) == 2
                                         and isinstance(r[0], int) and not isinstance(r[0], bool)}

            elif t == 'photos':
                from services import friend_photos
                got = friend_photos.listed(obj)
                if got:
                    pull.photos[got[0]] = got[1]

            elif t == 'end':
                pull.complete = True

            db.commit()   # each item as it lands: never hold the write lock while waiting on the network for the next
        return None
    except LimitExceeded as e:
        log.warning('Friends sync: stream from "%s" stopped: %s', pull.name, e)
        db.commit()  # save whatever we got
        return f'Their feed was too large or too slow ({e})'
    except Exception:
        log.warning('Friends sync: stream error for "%s"', pull.name, exc_info=True)
        db.commit()  # save whatever we got
        return logs.failed('The feed from their server stopped before the end')
    finally:
        resp.close()


def _store_segment(db, friend_id, obj):
    """One of the friend's segments: a segment of theirs here, or another source of one here already, ours or another friend's
    (services/segment_sources.store). Returns False for one that is ignored."""
    from services import segment_sources
    return segment_sources.store(db, friend_id, obj) is not None


def _date(v):
    """A date and time as we keep them, or None: in a year that activities are in, as a time zone added to the last day there is goes past it."""
    try:
        return v if isinstance(v, str) and len(v) <= 40 and 1900 <= datetime.fromisoformat(v.replace('Z', '+00:00')).year <= 2200 else None
    except ValueError:
        return None


def _shared_value(col, v):
    """One field of a friend's activity as it's stored: text for a text column and a number for the others, whatever their Headwind sent. The
    pages and the phone apps count on it, and it's another server's word. Anything else counts as not sent."""
    if col == 'streams':
        return _streams.clean(v)
    if col in _DATES:
        return _date(v)
    if col in _TEXT_COLS:
        return v[:_MAX_TEXT] if isinstance(v, str) else None
    good = isinstance(v, (int, float)) and math.isfinite(v) and abs(v) < {'startLat': 90.1, 'startLng': 180.1}.get(col, _MAX_NUMBER)
    return (v if good else None) or (0 if col in _ZERO_IF_MISSING else v if good else None)


def _store_ride(db, friend_id, rider_id, obj):
    """One of the friend's activities (any sport), new or changed: every field is taken again. srcUpdatedAt '' until it has been matched against the segments,
    so one stored by a sync that never got that far is asked for again. Returns its local id, and 'new', 'changed' or None (the same as here); None and None for one
    whose id isn't one."""
    if not _REMOTE_ID.fullmatch(str(obj.get('id') or '')):          # it goes in addresses and in what a button calls
        return None, None
    remote_id = f"f{friend_id}_{obj['id']}"
    vals = [_shared_value(c, obj.get(c)) for c in _SHARED_COLS]
    sport = sports.canonical(obj['sportType'][:50] if isinstance(obj.get('sportType'), str) else None)                 # a friend on an older Headwind still sends Strava's "Virtual Ride"
    vals[_SHARED_COLS.index('sportType')] = vals[_SHARED_COLS.index('type')] = sport     # the NDJSON routing key took 'type'
    if vals[_SHARED_COLS.index('streams')] in _streams.EMPTY:
        vals[_SHARED_COLS.index('streams')] = None                   # stored as none, so read back as None
    if vals[_SHARED_COLS.index('elevationSource')] not in ('recorded', 'ground', 'patched'):
        vals[_SHARED_COLS.index('elevationSource')] = 'recorded'     # a friend on a Headwind before terrain checks sends none
    was =db.execute(f"SELECT {', '.join(_streams.sql() if c == 'streams' else c for c in _SHARED_COLS)} FROM Activity WHERE id=?",
                     [remote_id]).fetchone()
    kind = 'new' if was is None else 'changed' if list(was) != vals else None
    cols = [c for c in _SHARED_COLS if c != 'streams']          # those go in ActivityStream
    db.execute(f'''
        INSERT INTO Activity (id, {', '.join(cols)}, rawData, riderId, srcUpdatedAt, createdAt, updatedAt)
        VALUES (?, {', '.join('?' * len(cols))}, '{{}}', ?, '', {NOW_MS}, datetime('now'))
        ON CONFLICT(id) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in cols)},
            riderId=excluded.riderId, srcUpdatedAt='', updatedAt=datetime('now')
    ''', [remote_id, *(v for c, v in zip(_SHARED_COLS, vals) if c != 'streams'), rider_id])
    _streams.save(db, remote_id, vals[_SHARED_COLS.index('streams')])
    return remote_id, kind


def _forget_ride(db, act_id):
    """A ride the friend no longer shares (deleted, or out of the token's dates). Returns the segments it was on. Does not commit."""
    from services.duplicates import _drop_derived
    seg_ids = _drop_derived(db, act_id)
    db.execute('DELETE FROM Activity WHERE id=?', [act_id])
    return seg_ids


def _sync_avatar(db, friend, pull):
    """Their picture, fetched from their /api/avatar when the meta line's version is not the one we have (services/friend_avatars.py)."""
    from services import friend_avatars
    rider = ('?rider=' + urllib.parse.quote(friend['riderName'])) if friend['riderName'] else ''

    def fetch():
        headers = {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': friend['token'] or ''}
        resp = open_peer(friend['url'].rstrip('/') + '/api/avatar' + rider, headers, timeout=30, **peer_http.only(friend))
        try:
            return resp.read(friend_avatars.MAX_BYTES + 1)
        finally:
            resp.close()
    done = friend_avatars.update(db, pull.rider_id, pull.avatar, fetch)
    if done in ('saved', 'cleared'):
        log.info('Friends sync: picture of "%s" %s', pull.name, 'updated' if done == 'saved' else 'removed')


def _chunks(items, n):
    items = list(items)
    for i in range(0, len(items), n):
        yield items[i:i + n]


def _fetch(db, pull, friend, want, params):
    """Ask the friend's feed for the ids in want, MAX_IDS at a time (params(ids): the query), storing each as it lands. Stops at the first
    request that fails or ends early. Returns an error text, or None."""
    for ids in _chunks(want, MAX_IDS):
        if time.monotonic() > pull.until:
            return 'The sync took too long. The next one continues.'
        if shutil.disk_usage(os.path.dirname(current_app.config['DATABASE']) or '.').free < MIN_FREE:
            return 'There is not enough space on the disk of Headwind for more activities.'
        resp, err = _open_feed(friend, params(ids))
        if err:
            return err
        pull.complete = False
        err = _read_feed(db, pull, resp)
        if err or not pull.complete:
            return err or 'feed ended early'
    return None


def _do_ride_sync(friend_id):
    """Segments and rides from one friend. From a friend on 0.7.6 or later: a manifest of every ride they share, then just the rides missing here
    or changed there, MAX_IDS at a time; a ride they no longer share goes. The segments the same way, from a friend whose manifest lists them;
    one on a version before that sends them all, before the manifest. A friend on an older version gets the old request
    and sends the rides that started since the day of the last sync. The sync only counts as done (lastSynced) when everything arrived.
    Returns how many rides are new or changed here (not the ones that came again as they were), and an error text or None."""
    friend = query_db('SELECT * FROM Friend WHERE id=?', [friend_id], one=True)
    if not friend:
        return 0, 'Friend not found'

    began = query_db(f'SELECT {NOW_MS} AS t', one=True)['t']        # what this sync adds has a createdAt from here on
    rider = ['rider=' + urllib.parse.quote(friend['riderName'])] if friend['riderName'] else []
    # What a friend before 0.7.6 reads (it ignores manifest=1): trimmed to the date so we don't miss rides added on the same day as last sync
    since = ['since=' + friend['lastSynced'][:10]] if friend['lastSynced'] else []
    resp, err = _open_feed(friend, rider + since + ['manifest=1', 'segments=manifest', 'photos=1', 'families=' + ','.join(sports.SEGMENT_FAMILIES)])
    if err:
        return 0, err

    db = get_db()
    pull = _Pull(friend)
    err = _read_feed(db, pull, resp)
    gone_segs = set()
    if pull.rider_id and pull.avatar is not _UNSENT:
        _sync_avatar(db, friend, pull)

    if pull.manifest is not None and pull.complete and pull.rider_id:
        from services import challenges
        challenges.forget_missing(db, friend_id, pull.challenges)       # the whole feed arrived: a challenge it didn't list, they're no longer in
        from services import connect
        connect.forget_missing(db, friend_id, pull.connects)           # and a request it no longer passes on was withdrawn
        from services import suggestions
        suggestions.forget_missing(db, friend_id, pull.suggested, pull.stands, began)
        from services import challenge_invites
        challenge_invites.forget_missing(db, friend_id, pull.invites, pull.passing, began)
        from services import segment_sources
        if pull.seg_manifest is not None:
            want = segment_sources.outdated(db, friend_id, pull.seg_manifest)
            if want:
                log.info('Friends sync: fetching %d new or changed segments from "%s"', len(want), pull.name)
            families = ['families=' + ','.join(sports.SEGMENT_FAMILIES)]
            err = _fetch(db, pull, friend, want, lambda ids: rider + families + ['segids=' + ','.join(map(str, ids))])
        if not err:
            # A segment it no longer shares, they took back. After the new ones are in: one they made again, the same under another id, then
            # keeps its row and its efforts. Not when those didn't all come: the next sync does it.
            taken = segment_sources.forget_unsent(db, friend_id, pull.sent_segments if pull.seg_manifest is None else pull.seg_manifest)
            if taken:
                log.info('Friends sync: %d segments no longer shared by "%s" removed', len(taken), pull.name)
        db.commit()
        prefix = f'f{friend_id}_'
        remote = {prefix + k: u for k, u in pull.manifest.items()}
        local = {r[0]: r[1] for r in db.execute('SELECT id, srcUpdatedAt FROM Activity WHERE riderId=?', [pull.rider_id])}
        gone = [aid for aid in local if aid not in remote]
        if gone:
            log.info('Friends sync: %d activities no longer shared by "%s"', len(gone), pull.name)
            for aid in gone:
                gone_segs.update(_forget_ride(db, aid))
            db.commit()
        # No srcUpdatedAt: '' was stored by a sync that stopped before matching it (or reset by database step 70), NULL by one before 0.7.6. Those
        # syncs only got the rides that started since the last one, so an edit to an older ride never came: nothing says the copy is current.
        want = [aid[len(prefix):] for aid, u in remote.items() if not local.get(aid) or local[aid] < u]
        if want and not err:                    # the segments stopped part-way: the rides wait for the next sync too
            log.info('Friends sync: fetching %d new or changed activities from "%s"', len(want), pull.name)
            err = _fetch(db, pull, friend, want, lambda ids: rider + ['ids=' + ','.join(urllib.parse.quote(i, safe='') for i in ids)])
        # Every photo they share, whatever became of the activities just fetched. None from a friend whose code from them doesn't share photos, or
        # whose Headwind is from before them: none here either.
        from services import friend_photos
        friend_photos.store(db, friend_id, pull.rider_id, pull.photos)
        db.commit()

    log.info('Friends sync: received %d activities (%d new, %d changed), %d segments from "%s"',
             len(pull.rides), pull.new, pull.changed, pull.segments, pull.name)

    # ── New and changed segments: matched from scratch against every activity near them ──
    # matchPending survives a sync that stopped before this, so the next one still matches them
    pending = [r[0] for r in db.execute('SELECT id FROM Segment WHERE friendId=? AND matchPending=1', [friend_id])]
    if pending:
        log.info('Friends sync: matching %d new or changed segments…', len(pending))
        scan_all_activities(db, segment_ids=pending)   # clears their old efforts, reads only the activities that go near them, picks PRs
        db.execute('UPDATE Segment SET matchPending=0 WHERE friendId=? AND matchPending=1', [friend_id])
        db.commit()

    # ── The received rides against the other segments (the pending ones have just seen them) ──
    affected = set(gone_segs)
    others = db.execute(f"SELECT * FROM Segment WHERE id NOT IN ({','.join('?' * len(pending))})", pending).fetchall()
    every = db.execute('SELECT * FROM Segment').fetchall()
    sibs = {g['id']: siblings_of(g, every) for g in others}
    if pull.rides:
        log.info('Friends sync: scanning %d activities against %d segments…', len(pull.rides), len(others))
        done = 0
        for ids in _chunks(pull.rides, 500):
            marks = ','.join('?' * len(ids))
            # a changed ride is matched from scratch: its sport or its track may be different now
            affected.update(r[0] for r in db.execute(f'SELECT DISTINCT segmentId FROM SegmentEffort WHERE activityId IN ({marks})', ids))
            db.execute(f'DELETE FROM SegmentEffort WHERE activityId IN ({marks}) AND segmentId NOT IN ({",".join("?" * len(pending))})',
                       [*ids, *pending])
            acts = db.execute(f"SELECT id, startDateLocal, {_streams.sql()}, sportType FROM Activity WHERE id IN ({marks}) "
                              f"AND {_streams.has_sql()}", ids).fetchall() if others else []
            for act in acts:
                scan_activity_against_segments(db, act, others, pool=sibs)
                db.commit()   # one ride at a time, so other writes (a token, a Garmin sync) wait milliseconds, not a minute
                done += 1
                if done % BATCH == 0:
                    log.info('Friends sync: segment scan %d / %d…', done, len(pull.rides))
                    time.sleep(0.5)
            affected.update(r[0] for r in db.execute(f'SELECT DISTINCT segmentId FROM SegmentEffort WHERE activityId IN ({marks})', ids))
            db.executemany('UPDATE Activity SET srcUpdatedAt=? WHERE id=?', [(pull.rides[i], i) for i in ids])
            db.commit()

    # Only the segments the received (or removed) rides were or are on can have a new PR
    affected -= set(pending)
    log.info('Friends sync: refreshing PRs on %d segments…', len(affected))
    for sid in affected:
        _refresh_prs(db, sid)
        db.commit()

    from services import segment_race
    segment_race.notify_leaders(db)                 # a segment race's top spot taken by a ride that just came, or by one of ours on a new segment
    from services import trail
    trail.settle(db)                                # the received activities' stretches of trail challenges (queued as their streams were stored)
    from services import goal_news
    goal_news.check(db)                             # a friend overtaking us in a total challenge with what just came
    db.commit()
    if pull.rides:
        from services import together
        try:
            together.fill(db)                       # the received activities against ours: done together? (a changed one is compared again)
        except Exception:
            db.rollback()
            log.warning('Friends sync: looking for activities done together failed', exc_info=True)
    from services.mqtt import push_later
    push_later()                                    # the challenges' places in Home Assistant

    old_friend = pull.manifest is None and not pull.complete      # a version before 0.7.6 sends no 'end': all it can tell us is no error
    # Friend.name is the label you typed when adding them: the feed's own name never replaces it,
    # so a friend's server can't put whatever it likes in the friends page
    if not err and (pull.complete or old_friend):
        db.execute("UPDATE Friend SET lastSynced=datetime('now') WHERE id=?", [friend_id])
    # New activities, for the Friends page to say so until dismissed: from the first sync since then, so the ones from several add up. Not
    # from the first sync of all, which brings the friend's whole history (or as much as the token shares).
    if pull.new and friend['lastSynced']:
        db.execute('UPDATE Friend SET newFrom=COALESCE(newFrom, ?) WHERE id=?', [began, friend_id])
    same_friend.mark(db)
    db.commit()
    log.info('Friends sync: %s — received %d activities (%d new, %d changed), %d segments for "%s"',
             'done' if not err else 'stopped early', len(pull.rides), pull.new, pull.changed, pull.segments, pull.name)
    return pull.new + pull.changed, err
