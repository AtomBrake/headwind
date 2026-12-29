"""A suggested edit to a friend's challenge (services/challenges.py). Only the one who started a challenge can change it; someone who has joined
can suggest a change, which does nothing on anyone's Headwind until the starter accepts it.

1. Tom, in Alice's challenge, presses **Suggest a change** and sends the edit form (suggest). His Headwind keeps the suggestion (an 'out' row):
   the challenge as it was when he made it (`was`) and as he'd have it (`now`), in the 'challenge' line's own fields. A segment already in the
   race goes without its shape, one he'd add goes with it. It is then POSTed to Alice's /api/challenge-suggestion with the token she gave him.
2. Alice's Headwind keeps it (an 'in' row: receive), only from a friend in a challenge she started here, and tells her. When hers can't be
   reached, the suggestion stays 'unsent' and goes on Tom's feed, as a 'suggestion' line, until her feed says she has it. So her next timed sync
   of him brings it. A Headwind from before this answers the POST with a 404, and Tom is told.
3. Alice sees what it would change, against the challenge as it is now (waiting), with Accept and Turn down. Accept (accept) puts the suggested
   parts, and only those, into the challenge as it is now, and saves it as her own edit does (challenges.save), so everyone in it gets it.
4. Her feed says where each of Tom's suggestions stands ('suggestionStatus' lines), and his Headwind shows it on the challenge.

What was meant is the difference between `was` and `now`, so a part Tom left alone is never touched, whatever Alice has done to it since. For a
race that's the segments added, those taken out, and the order when the ones that stay were moved (_merge). When Alice edits the challenge first
(settle), the parts her edit made are done: `was` moves on for them, which leaves what's left. With nothing left, the suggestion is 'made'.

One suggestion of each person's waits on a challenge: another replaces it. It goes when they leave, withdraw it or are removed, or when the
challenge is deleted; the challenge ending changes nothing, as the starter can still edit it then. Tom's own feed lists the ones he has waiting, so
one he withdrew goes from Alice's list with her next complete sync (forget_missing), and one hers no longer knows says so on his ('gone').

Nothing here that a sync calls (receive, store_from_friend, store_status, forget_missing) sends a nudge (services/nudge.py).
"""
import hashlib
import json
import logging
import re
import secrets
from datetime import date

from services import favourites, goals, jobs, nudge, segment_race, units

log = logging.getLogger(__name__)

PATH = '/api/challenge-suggestion'
MAX_BYTES = 1_000_000               # one suggestion as JSON: just under limits.MAX_PUBLIC_REQUEST, what the starter's Headwind takes
MAX_A_DAY = 10                      # suggestions one friend can send in 24 hours, those replaced or withdrawn included
KEEP_DAYS = 30                      # how long an answered one stays, for the friend's Headwind to read the answer
SHOW_DAYS = 14                      # how long the answer shows on the challenge
NEWS_JOB = 'suggestion_news'
_RID = re.compile(r'^[0-9a-f]{16,40}$')
_NOW = "strftime('%Y-%m-%d %H:%M:%f', 'now')"           # to the millisecond, to compare with when a sync began (forget_missing)
STATUSES = ('open', 'accepted', 'declined', 'made')     # what a starter's feed says of one
SHAPE_KEYS = ('name', 'startLat', 'startLng', 'endLat', 'endLng', 'distanceM', 'elevationGainM', 'family')


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ChallengeSuggestion (    -- a suggested edit to a challenge (services/suggestions.py)
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        rid         TEXT NOT NULL,                 -- the suggestion's id, the same on both Headwinds
        kind        TEXT NOT NULL,                 -- 'out': suggested here; 'in': suggested to us, who started the challenge
        challengeId INTEGER NOT NULL REFERENCES Challenge(id) ON DELETE CASCADE,
        friendId    INTEGER NOT NULL,              -- out: the friend who started it; in: the friend who suggests
        was         TEXT,                          -- JSON: the challenge when it was suggested, less the parts made since (in)
        now         TEXT,                          -- JSON: the challenge as suggested; both NULL once an 'in' one is over
        status      TEXT NOT NULL,                 -- unsent (out: they don't have it yet), open, accepted, declined, made (by the starter's own
                                                   -- edit), gone (out: their Headwind no longer has it), withdrawn (in: or replaced)
        createdAt   TEXT NOT NULL,
        answeredAt  TEXT,
        UNIQUE (kind, friendId, rid)
    )''')


# ── A challenge's details, and the difference between two ──

def _segment(shape, whole=False):
    out = {k: shape[k] for k in SHAPE_KEYS}
    return {**out, 'polyline': shape['polyline']} if whole and shape.get('polyline') else out


def details(db, c, shapes=None, lines=False):
    """What can be suggested of a challenge (a Challenge row), as it is now: the 'challenge' line's fields for them. shapes: the race's segments,
    when the caller has them (segment_race.race_shapes). lines: with each segment's line, to match it to another by (_numbered)."""
    out = {'name': c['name'], 'metric': c['metric'], 'sport': c['sport'], 'startDate': c['startDate'], 'endDate': c['endDate'], 'target': c['target'],
           'segClass': c['segClass'], 'sports': favourites.parse_set(c['sports'])}
    if c['metric'] == 'segments':
        out['segments'] = [_segment(s, whole=lines) for s in (_race(db, c['id']) if shapes is None else shapes)]
    return out


def _race(db, challenge_id):
    """The race's segments in order, each a clean() shape."""
    return [{**{k: r[k] for k in segment_race.SHAPE_KEYS}, 'sourceSegId': r['sourceSegId']}
            for r in db.execute('SELECT * FROM ChallengeSegment WHERE challengeId=? ORDER BY position', [challenge_id])]


def clean(obj):
    """A challenge's details as a friend's Headwind sent them, checked as the line itself is (challenges.sent_details), or None."""
    from services import challenges
    f = challenges.sent_details(obj)
    if f is None or not f['name']:
        return None
    out = {'name': f['name'], 'metric': f['metric'], 'sport': f['sport'], 'startDate': f['first'], 'endDate': f['last'], 'target': f['target'],
           'segClass': f['seg_class'], 'sports': f['keys']}
    if f['shapes']:
        out['segments'] = [_segment(s, whole=True) for s in f['shapes']]
    return out


def _seg_key(s):
    """The same for one segment on every Headwind it went to: its ends to about a metre, its length and its family."""
    return (round(s['startLat'], 5), round(s['startLng'], 5), round(s['endLat'], 5), round(s['endLng'], 5), round(s['distanceM'] or 0), s['family'])


def _numbered(db, *lists):
    """Each list of segments as numbers, the same number for the same segment: by _seg_key, else by the segment here it is
    (segment_race.find_local), as the starter's own copy of one can differ a little from the suggester's. Repeats in a list are dropped.
    Returns ([[number, ...], ...], {number: its first shape}, {number: the segment's id here, or None}, [{number: its shape in that list}])."""
    by_key, by_local, shapes, local, out, own = {}, {}, {}, {}, [], []
    for segs in lists:
        ids = []
        own.append({})
        for s in segs or []:
            n = by_key.get(_seg_key(s))
            if n is None:
                sid = segment_race.find_local(db, {'polyline': None, **s})
                n = by_local.get(sid) if sid is not None else None
                if n is None:
                    n = len(shapes)
                    shapes[n], local[n] = s, sid
                    if sid is not None:
                        by_local[sid] = n
                by_key[_seg_key(s)] = n
            own[-1].setdefault(n, s)
            if n not in ids:
                ids.append(n)
        out.append(ids)
    return out, shapes, local, own


def _after(out, order, n):
    """Put n into the list `out` after the nearest one before it in `order` that's there, else first."""
    before = [x for x in order[:order.index(n)] if x in out]
    out.insert(out.index(before[-1]) + 1 if before else 0, n)


def _reordered(was, now):
    return [n for n in was if n in now] != [n for n in now if n in was]


def _merge(cur, was, now):
    """The race `cur` with what the step from `was` to `now` meant put into it: those taken out gone, those added in at their place, and, when
    the ones that stayed were moved, their order. Lists of numbers."""
    out = [n for n in cur if n not in was or n in now]
    if _reordered(was, now):
        common = iter([n for n in now if n in was and n in out])
        out = [next(common) if n in now and n in was else n for n in out]
    for n in now:
        if n not in was and n not in out:
            _after(out, now, n)
    return out


FIELDS = {'total': ('name', 'metric', 'sport', 'target', 'startDate', 'endDate'), 'segments': ('name', 'segClass', 'startDate', 'endDate'),
          'trail': ('name', 'sports', 'startDate', 'endDate')}


def _same(field, a, b):
    x, y = a[field], b[field]
    if field == 'sports':
        return (x is None) == (y is None) and set(x or ()) == set(y or ())
    if field == 'target' and x is not None and y is not None:         # as typed: 100 mi there and 160.9 km here are one target
        return a['metric'] == b['metric'] and (x == y or goals.to_typed(a['metric'], x) == goals.to_typed(b['metric'], y))
    return x == y


def _suggested(was, now):
    """The fields a suggestion means to change. Something else to count takes its target with it."""
    from services import challenges
    out = [f for f in FIELDS[challenges.kind(now['metric'])] if not _same(f, was, now)]
    return out + (['target'] if 'metric' in out and 'target' not in out else [])


def _left(db, cur, was, now):
    """What a suggestion would still change in the challenge as it is: (the fields, None or the race's segments {cur, was, now, new: lists of
    numbers, shapes, local, own})."""
    fields = [f for f in _suggested(was, now) if not _same(f, cur, now)]
    if now['metric'] != 'segments':
        return fields, None
    (c, w, n), shapes, local, own = _numbered(db, cur['segments'], was['segments'], now['segments'])
    race = {'cur': c, 'was': w, 'now': n, 'new': _merge(c, w, n), 'shapes': shapes, 'local': local, 'own': own}
    return fields, race


def _anything(fields, race):
    return bool(fields) or (race is not None and race['new'] != race['cur'])


def print_of(what):
    """A short mark of a challenge's details, for a form to say which it was made from."""
    seen = {**what, 'segments': [_seg_key(s) for s in what.get('segments') or []]}
    return hashlib.sha256(json.dumps(seen, sort_keys=True).encode()).hexdigest()[:16]


# ── In words ──

def _text(field, what):
    from services import challenges
    from services.dates import day_month_year
    v = what[field]
    if field == 'metric':
        return goals.METRIC_LABELS[v]
    if field == 'sport':
        return goals.GROUP_LABELS[v]
    if field == 'target':
        return goals.fmt(what['metric'], v) if v is not None else 'none, the most wins'
    if field == 'segClass':
        return segment_race.CLASS_LABELS[v]
    if field == 'sports':
        return favourites.nouns(v)
    if field in ('startDate', 'endDate'):
        if v:
            return day_month_year(date.fromisoformat(v))
        return 'any' if field == 'startDate' else 'none, until it’s done'
    return v


LABELS = {'name': 'Name', 'metric': 'What', 'sport': 'Sport', 'target': 'Target', 'startDate': 'First day', 'endDate': 'Last day',
          'segClass': 'What you race on', 'sports': 'Sports that count'}


def _changes(cur, now, fields, race):
    """The changes in words, for the page: [{label, was, now}], or {label, items} for a race's segments."""
    out = [{'label': LABELS[f], 'was': _text(f, cur), 'now': _text(f, now)} for f in fields]
    if race:
        def names(ids):
            return [{'name': race['shapes'][n]['name'], 'dist': units.fmt_dist(race['shapes'][n]['distanceM'])} for n in ids]
        have, want = race['cur'], race['new']
        for label, ids in (('Add', [n for n in want if n not in have]), ('Take out', [n for n in have if n not in want])):
            if ids:
                out.append({'label': label, 'items': names(ids)})
        if [n for n in have if n in want] != [n for n in want if n in have]:
            out.append({'label': 'New order', 'items': names(want), 'ordered': True})
    return out


# ── Suggesting (Tom) ──

def can_suggest(db, c):
    """Whether the rider here can suggest a change to this challenge: a friend's, joined, and the friend who started it is still in it."""
    return bool(not c['mine'] and c['joined'] and c['viaFriendId'] and db.execute(
        'SELECT 1 FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId WHERE m.challengeId=? AND m.friendId=?', [c['id'], c['viaFriendId']]).fetchone())


CHANGED = 'The challenge changed after you opened this page. The page now shows the latest version.'


def suggest(db, challenge_id, rider_id, form):
    """Suggest a change to a friend's challenge, from the edit form. Returns (an error text or None, a notice or None). Commits."""
    from services import challenges
    from services.peer_http import post_peer
    c = db.execute('SELECT * FROM Challenge WHERE id=? AND riderId IS ?', [challenge_id, rider_id]).fetchone()
    if c is None or not can_suggest(db, c):
        return 'You can suggest a change only if you and the friend who started the challenge are in it.', None
    f = challenges.read_form(db, rider_id, form, c, suggest=True)
    if isinstance(f, str):
        return f, None
    kept = list(segment_race.race_shapes(db, challenge_id).values()) if f['shapes'] else None
    was = details(db, c, kept)
    if form.get('seen') and form.get('seen') != print_of(was):
        return CHANGED, None
    now = {'name': f['name'], 'metric': f['metric'], 'sport': f['sport'], 'startDate': f['first'], 'endDate': f['last'], 'target': f['target'],
           'segClass': f['seg_class'], 'sports': favourites.parse_set(f['sports'])}
    if f['shapes']:
        known = {_seg_key(s) for s in kept}
        now['segments'] = [_segment(s, whole=_seg_key(s) not in known) for s in f['shapes']]
    if not _suggested(was, now) and [_seg_key(s) for s in was.get('segments') or []] == [_seg_key(s) for s in now.get('segments') or []]:
        return 'You did not change anything, thus there is no suggestion to send.', None
    rid = secrets.token_hex(12)
    payload = {'rid': rid, 'uid': c['uid'], 'was': was, 'now': now}
    if len(json.dumps(payload)) > MAX_BYTES:
        return 'That is too many new segments for one suggestion. Suggest some of them now, and the others after you get an answer.', None
    via = db.execute('SELECT * FROM Friend WHERE id=?', [c['viaFriendId']]).fetchone()
    # Here first, and committed: no write lock is held while their server answers, and our feed lists it from before theirs has it (forget_missing)
    sid = db.execute(f"""INSERT INTO ChallengeSuggestion (rid, kind, challengeId, friendId, was, now, status, createdAt)
                         VALUES (?,'out',?,?,?,?,'unsent',{_NOW})""", [rid, challenge_id, via['id'], json.dumps(was), json.dumps(now)]).lastrowid
    db.commit()
    status, err = _post(post_peer, via, payload)
    if err:
        db.execute('DELETE FROM ChallengeSuggestion WHERE id=?', [sid])
        db.commit()
        return err, None
    db.execute("DELETE FROM ChallengeSuggestion WHERE kind='out' AND challengeId=? AND id<?", [challenge_id, sid])        # the one before it
    if status:
        _set_status(db, sid, status)
        db.execute(f'UPDATE ChallengeSuggestion SET createdAt={_NOW} WHERE id=?', [sid])      # theirs has it from before this moment (forget_missing)
    nudge.send(db, [via['id']])
    db.commit()
    log.info('Suggestions: suggested a change to "%s" to %s (%s)', c['name'], via['name'], status or 'not delivered yet')
    if not status:
        return None, (f"{via['name']}'s Headwind did not reply, thus your suggestion waits here. They get it at their next sync with you.")
    if status == 'made':
        return None, f"{via['name']} already made that change. You get it at your next sync."
    return None, f"Sent to {via['name']}, who can accept it or not. Nothing changes until then."


def _post(post, via, payload):
    """The suggestion to the starter's Headwind: (its status there, None), (None, None) when it couldn't be reached, or (None, an error text)."""
    from services import peer_http
    try:
        code, answer = post(via['url'].rstrip('/') + PATH, {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': via['token'] or ''}, payload, timeout=15,
                            **peer_http.only(via))
    except ValueError as e:
        return None, str(e)
    except Exception:
        log.warning('Suggestions: %s did not answer', via['name'], exc_info=True)
        return None, None
    error = answer.get('error') if isinstance(answer.get('error'), str) else None
    if code == 404 and not error:                      # no such address there; receive's own 404 says why
        return None, f"{via['name']}'s Headwind is too old to get suggestions for a challenge."
    if code in (502, 503, 504):                          # a proxy in front of a Headwind that's down
        return None, None
    if code != 200:
        return None, error or f"{via['name']}'s Headwind did not accept it (HTTP {code})."
    return answer.get('status') if answer.get('status') in STATUSES else 'open', None


def _set_status(db, sid, status):
    db.execute(f"UPDATE ChallengeSuggestion SET status=?, answeredAt=CASE WHEN ? IN ('open', 'unsent') THEN NULL ELSE {_NOW} END "
               'WHERE id=? AND status<>?', [status, status, sid, status])


def withdraw(db, suggestion_id, rider_id):
    """Take back a suggestion made here: the starter's Headwind drops it once our feed no longer lists it. Commits."""
    r = db.execute("""SELECT s.* FROM ChallengeSuggestion s JOIN Challenge c ON c.id = s.challengeId
                      WHERE s.id=? AND s.kind='out' AND c.riderId IS ?""", [suggestion_id, rider_id]).fetchone()
    if not r:
        return
    db.execute('DELETE FROM ChallengeSuggestion WHERE id=?', [suggestion_id])
    if r['status'] in ('unsent', 'open'):
        nudge.send(db, [r['friendId']])
    db.commit()


def mine(db, c):
    """The rider's own last suggestion for a friend's challenge, for its card: {id, status, to, changes, gone_in (the starter is still in it)}, or
    None. An answer shows for SHOW_DAYS."""
    r = db.execute(f"""SELECT * FROM ChallengeSuggestion WHERE kind='out' AND challengeId=?
                       AND (answeredAt IS NULL OR answeredAt > datetime('now', '-{SHOW_DAYS} days')) ORDER BY id DESC LIMIT 1""", [c['id']]).fetchone()
    if not r:
        return None
    was, now = json.loads(r['was']), json.loads(r['now'])
    fields, race = _left(db, was, was, now)
    return {'id': r['id'], 'status': r['status'], 'to': c['creatorName'] or 'the friend who started it', 'changes': _changes(was, now, fields, race),
            'starter_in': can_suggest(db, c)}


# ── Deciding (Alice) ──

def receive(db, friend_id, payload):
    """A suggestion from a friend's Headwind, POSTed or on their feed: kept for the starter to answer, when that friend is in a challenge the owner
    started here. Returns (HTTP status, JSON). Commits nothing, and sends no nudge: a sync calls it too."""
    from services import challenges
    from services.whose import owner_rider_id
    rid = payload.get('rid')
    if not isinstance(rid, str) or not _RID.match(rid):
        return 400, {'error': 'No suggestion id.'}
    c = db.execute('SELECT * FROM Challenge WHERE uid=? AND mine=1 AND riderId=?', [str(payload.get('uid') or ''), owner_rider_id()]).fetchone()
    if not c or not db.execute('SELECT 1 FROM ChallengeMember WHERE challengeId=? AND friendId=?', [c['id'], friend_id]).fetchone():
        return 404, {'error': ('Their Headwind does not know yet that you are in that challenge. If you joined a short time ago, try again in a '
                               'minute.')}
    old = db.execute("SELECT status FROM ChallengeSuggestion WHERE kind='in' AND friendId=? AND rid=?", [friend_id, rid]).fetchone()
    if old:                                              # sent again: our answer to the first didn't reach them
        return 200, {'ok': True, 'status': old['status'] if old['status'] in STATUSES else 'declined'}
    if db.execute("SELECT COUNT(*) FROM ChallengeSuggestion WHERE kind='in' AND friendId=? AND createdAt > datetime('now', '-1 day')",
                  [friend_id]).fetchone()[0] >= MAX_A_DAY:
        return 429, {'error': f'You sent {MAX_A_DAY} suggestions today, which is the maximum. Try again tomorrow.'}
    was, now = clean(payload.get('was')), clean(payload.get('now'))
    if was is None or now is None or len(json.dumps([was, now])) > 2 * MAX_BYTES:
        return 400, {'error': 'Their Headwind cannot read the suggestion. Update the two Headwinds.'}
    if not challenges.kind(c['metric']) == challenges.kind(was['metric']) == challenges.kind(now['metric']):
        return 400, {'error': 'You cannot change the type of a challenge: a total, a segment race or a trail.'}
    made = not _anything(*_left(db, details(db, c, lines=True), was, now))
    _over(db, "status='open' AND challengeId=? AND friendId=?", [c['id'], friend_id])                        # this one replaces it
    sid = db.execute(f"""INSERT INTO ChallengeSuggestion (rid, kind, challengeId, friendId, was, now, status, createdAt)
                         VALUES (?,'in',?,?,?,?,'open',{_NOW})""", [rid, c['id'], friend_id, json.dumps(was), json.dumps(now)]).lastrowid
    if made:
        _answer(db, sid, 'made')
    else:
        jobs.enqueue(db, NEWS_JOB, {'suggestion': sid}, once=False)
    log.info('Suggestions: friend %s suggests a change to "%s"%s', friend_id, c['name'], ', made already' if made else '')
    return 200, {'ok': True, 'status': 'made' if made else 'open'}


def receive_posted(db, token_row, payload):
    """POST /api/challenge-suggestion, from the friend who reads us with this token (challenges.member_by_code). Returns (HTTP status, JSON).
    Commits."""
    from services import challenges
    if not token_row['shareActivities'] or token_row['paused']:
        return 403, {'error': 'Your code there does not share activities now, thus it has no challenges.'}
    status, answer = receive(db, challenges.member_by_code(db, token_row, payload.get('uid'))[1], payload)
    db.commit()
    return status, answer


@jobs.handler(NEWS_JOB, quick=True)
def _news_job(job):
    """Tell the starter there's a suggestion, through ntfy and Home Assistant: in the worker, so the friend's Headwind isn't kept waiting."""
    from database import get_db
    from services import features, goal_news
    db = get_db()
    s = next((s for s in _open(db, "s.id=?", [job['args']['suggestion']])), None)
    if not s or 'challenges' in features.off(s['riderId']):
        return
    changes = '; '.join(f"{ch['label']}: " + (', '.join(i['name'] for i in ch['items']) if 'items' in ch else f"{ch['was']} → {ch['now']}")
                        for ch in s['changes'])
    goal_news._send(f"{s['from']} suggests a change to {s['challenge']}", changes[:400] or 'Open it to see.',
                    f"/challenges/{s['challengeId']}" if s['page'] else '/challenges', s['riderId'], 'challenge')


def _open(db, where, args):
    from services import challenges
    out = []
    for r in db.execute(f"""SELECT s.*, COALESCE(fr.name, f.name) AS sender, c.riderId FROM ChallengeSuggestion s
                            JOIN Challenge c ON c.id = s.challengeId AND c.mine=1
                            JOIN Friend f ON f.id = s.friendId LEFT JOIN Rider fr ON fr.id = f.riderId
                            WHERE s.kind='in' AND s.status='open' AND {where} ORDER BY s.id DESC""", args).fetchall():
        c = db.execute('SELECT * FROM Challenge WHERE id=?', [r['challengeId']]).fetchone()
        cur, was, now = details(db, c, lines=True), json.loads(r['was']), json.loads(r['now'])
        fields, race = _left(db, cur, was, now)
        merged = _applied(db, c, was, now)
        out.append({'id': r['id'], 'from': r['sender'], 'challenge': c['name'], 'challengeId': c['id'], 'riderId': r['riderId'],
                    'page': challenges.kind(c['metric']) != 'total', 'changes': _changes(cur, now, fields, race), 'seen': print_of(cur),
                    'error': merged if isinstance(merged, str) else None})
    return out


def waiting_sql(rider):
    """waiting()'s count and the newest one, as one value for the notices bar (services/notices): JSON {count, name (whose), challenge}.
    rider: SQL for the athlete's id."""
    return f"""SELECT json_object('count', COUNT(*), 'newest', MAX(s.id), 'name', COALESCE(fr.name, f.name), 'challenge', c.name)
               FROM ChallengeSuggestion s JOIN Challenge c ON c.id = s.challengeId AND c.mine=1
               JOIN Friend f ON f.id = s.friendId LEFT JOIN Rider fr ON fr.id = f.riderId
               WHERE s.kind='in' AND s.status='open' AND c.riderId IS {rider}"""


def waiting(db, rider_id, challenge_id=None):
    """The suggestions waiting on the rider, for the challenges they started (or one of them), newest first: [{id, from, challenge, challengeId,
    changes (against the challenge as it is now), seen, error (why it can't be accepted as things are)}]."""
    return _open(db, 'c.riderId IS ?' + (' AND c.id=?' if challenge_id else ''), [rider_id] + ([challenge_id] if challenge_id else []))


def _applied(db, c, was, now):
    """The challenge as it is, with the suggested parts in it: the fields challenges.save takes, or an error text when they don't fit it as it is
    now. Everything the edit form would refuse is refused here too."""
    from services import challenges, privacy_zones
    cur = details(db, c, lines=True)
    fields, race = _left(db, cur, was, now)
    new = {**cur, **{f: now[f] for f in fields}}
    if 'target' in fields and now['metric'] != new['metric']:
        return (f"The suggested target is for {goals.METRIC_LABELS[now['metric']].lower()}, but the challenge now counts "
                f"{goals.METRIC_LABELS[new['metric']].lower()}.")
    shapes, sport, sports = None, new['sport'], c['sports']
    if race:
        sport, mine_ = segment_race.CLASS_FAMILY[new['segClass']], {_seg_key(s): s for s in _race(db, c['id'])}
        if not race['new']:
            return 'The race needs at least one segment.'
        if len(race['new']) > segment_race.MAX_SEGMENTS:
            return f'The maximum for a race is {segment_race.MAX_SEGMENTS} segments. This suggestion makes more.'
        zones, shapes = privacy_zones.hider(db, c['riderId']), []
        for n in race['new']:
            s = race['shapes'][n]
            if s['family'] != sport:
                return segment_race.family_error(new['segClass'])
            if n not in race['cur']:
                if zones and (zones.inside(s['startLat'], s['startLng']) or zones.inside(s['endLat'], s['endLng'])):
                    return f'“{s["name"]}” starts or ends in one of your privacy zones, thus Headwind cannot send it to friends.'
                here = db.execute('SELECT private FROM Segment WHERE id=?', [race['local'][n]]).fetchone() if race['local'][n] else None
                if here and here['private']:
                    return f'“{s["name"]}” is private here, thus Headwind cannot send it to friends.'
            shapes.append(mine_.get(_seg_key(s)) or segment_race.clean(s))
        if race['new'] == race['cur']:
            shapes = _race(db, c['id'])                     # as it is, to the last detail
    if 'sports' in fields:
        sports = favourites.dump_set(now['sports'])
        from services import trail
        sport = trail.group_for(now['sports'])
    err = challenges.check_kind(new['metric'], sport, new['segClass'])
    if err:
        return err
    if new['startDate'] and new['endDate'] and new['endDate'] < new['startDate']:
        return 'The challenge cannot end before it starts.'
    return {'name': new['name'], 'metric': new['metric'], 'sport': sport, 'sports': sports, 'first': new['startDate'], 'last': new['endDate'],
            'target': new['target'], 'seg_class': new['segClass'], 'shapes': shapes}


def _for_answer(db, suggestion_id, rider_id):
    return db.execute("""SELECT s.*, COALESCE(fr.name, f.name) AS sender FROM ChallengeSuggestion s JOIN Challenge c ON c.id = s.challengeId
                         JOIN Friend f ON f.id = s.friendId LEFT JOIN Rider fr ON fr.id = f.riderId
                         WHERE s.id=? AND s.kind='in' AND s.status='open' AND c.mine=1 AND c.riderId IS ?""", [suggestion_id, rider_id]).fetchone()


GONE = 'That suggestion does not exist now. It has an answer, or the person withdrew or replaced it.'


def accept(db, suggestion_id, rider_id, seen=None):
    """Make the suggested change, as the starter's own edit (challenges.save). seen: the challenge the page showed it against (print_of).
    Returns (an error text or None, who suggested it). Commits."""
    from services import challenges
    r = _for_answer(db, suggestion_id, rider_id)
    if not r:
        return GONE, None
    c = db.execute('SELECT * FROM Challenge WHERE id=?', [r['challengeId']]).fetchone()
    if seen and seen != print_of(details(db, c)):
        return 'The challenge changed after you opened that page. The page now compares the suggestion with the latest version.', r['sender']
    f = _applied(db, c, json.loads(r['was']), json.loads(r['now']))
    if isinstance(f, str):
        return f, r['sender']
    _answer(db, r['id'], 'accepted')
    f['tokens'] = {t for (t,) in db.execute('SELECT tokenId FROM ChallengeInvite WHERE challengeId=?', [c['id']])}      # who's invited stays
    challenges.save(db, c, f)
    log.info('Suggestions: accepted %s\'s change to "%s"', r['sender'], c['name'])
    return None, r['sender']


def decline(db, suggestion_id, rider_id):
    """Turn a suggestion down. Returns (an error text or None, who suggested it). Commits."""
    r = _for_answer(db, suggestion_id, rider_id)
    if not r:
        return GONE, None
    _answer(db, r['id'], 'declined')
    nudge.send(db, [r['friendId']])
    db.commit()
    return None, r['sender']


def _answer(db, sid, status):
    db.execute(f"UPDATE ChallengeSuggestion SET status=?, was=NULL, now=NULL, answeredAt={_NOW} WHERE id=?", [status, sid])


def _over(db, where, args):
    """Suggestions to us that are over unanswered. The rows stay for MAX_A_DAY, without what they said."""
    db.execute(f"UPDATE ChallengeSuggestion SET status='withdrawn', was=NULL, now=NULL, answeredAt={_NOW} WHERE kind='in' AND {where}", args)


def settle(db, challenge_id):
    """The starter's challenge has changed (challenges.save): a suggestion the change made is 'made', and one it made part of keeps what's left.
    Does not commit."""
    c = db.execute('SELECT * FROM Challenge WHERE id=?', [challenge_id]).fetchone()
    cur = details(db, c, lines=True)
    for r in db.execute("SELECT * FROM ChallengeSuggestion WHERE kind='in' AND status='open' AND challengeId=?", [challenge_id]).fetchall():
        was, now = json.loads(r['was']), json.loads(r['now'])
        fields, race = _left(db, cur, was, now)
        if not _anything(fields, race):
            _answer(db, r['id'], 'made')
            continue
        done = [f for f in _suggested(was, now) if f not in fields]
        for f in done:
            was[f] = now[f]
        if 'metric' in done and 'target' not in done:       # the target they'd have with it is still to do, whatever it was on before
            was['target'] = cur['target']
        if race:
            _, w, n_ = race['own']                          # the suggester's own copy of each, which is what `now` has
            was['segments'] = [_segment(n_.get(n) or w.get(n) or race['shapes'][n], whole=True) for n in _moved_on(race)]
        db.execute('UPDATE ChallengeSuggestion SET was=? WHERE id=?', [json.dumps(was), r['id']])


def _moved_on(race):
    """`was` once the parts of a suggestion that the race now has are done: with the added ones that are in it, without the taken out ones that
    aren't, and in the new order when it has that."""
    cur, was, now = race['cur'], race['was'], race['now']
    out = [n for n in was if n in now or n in cur]
    base = now if _reordered(was, now) and not _reordered([n for n in cur if n in was], now) else None
    if base:
        order = [n for n in now if n in out]
        for n in out:
            if n not in order:
                _after(order, was, n)
        out = order
    for n in now:
        if n not in was and n in cur:
            _after(out, now, n)
    return out


# ── On the friends feed ──

def feed_lines(db, token_id, zones=None):
    """The lines for our feed as read with one friend's token. For the friend who started a challenge the owner here is in: which suggestions are
    waiting on them, 'suggestions' {rids}, and one they don't have yet, 'suggestion' {rid, uid, was, now}. Only when we know the token is that
    friend's (FeedToken.friendId). One marked gone is listed too, so if their Headwind does still have it, it stays, and is open here again. For a friend in a challenge started here: where each of theirs stands, 'suggestionStatus' {rid, uid, status}.
    An older Headwind ignores all three."""
    from services.whose import owner_rider_id
    out, owner = [], owner_rider_id()
    if db.execute("""SELECT 1 FROM Challenge c JOIN FeedToken t ON t.friendId = c.viaFriendId
                     WHERE c.mine=0 AND c.joined=1 AND c.riderId=? AND t.id=?""", [owner, token_id]).fetchone():
        rows = db.execute("""SELECT s.*, c.uid FROM ChallengeSuggestion s JOIN Challenge c ON c.id = s.challengeId AND c.mine=0 AND c.joined=1
                             JOIN FeedToken t ON t.friendId = s.friendId
                             WHERE s.kind='out' AND s.status IN ('unsent', 'open', 'gone') AND c.riderId=? AND t.id=? ORDER BY s.id""", [owner, token_id]).fetchall()
        out.append({'type': 'suggestions', 'rids': [r['rid'] for r in rows]})
        for r in rows:
            now = json.loads(r['now'])
            if r['status'] == 'unsent' and not (zones and any(
                    s.get('polyline') and (zones.inside(s['startLat'], s['startLng']) or zones.inside(s['endLat'], s['endLng']))
                    for s in now.get('segments') or [])):            # not once a privacy zone made since covers one it would add
                out.append({'type': 'suggestion', 'rid': r['rid'], 'uid': r['uid'], 'was': json.loads(r['was']), 'now': now})
    for r in db.execute(f"""SELECT s.rid, s.status, c.uid FROM ChallengeSuggestion s JOIN Challenge c ON c.id = s.challengeId AND c.mine=1
                            JOIN ChallengeMember m ON m.challengeId = s.challengeId AND m.friendId = s.friendId
                            WHERE s.kind='in' AND s.status<>'withdrawn' AND c.riderId=? AND (m.tokenId=? OR m.friendId=(SELECT friendId FROM FeedToken WHERE id=?))
                            AND (s.answeredAt IS NULL OR s.answeredAt > datetime('now', '-{KEEP_DAYS} days')) ORDER BY s.id""", [owner, token_id, token_id]):
        out.append({'type': 'suggestionStatus', 'rid': r['rid'], 'uid': r['uid'], 'status': r['status']})
    return out


def store_from_friend(db, friend_id, obj):
    """A 'suggestion' line from a friend's feed, one that couldn't be POSTed: taken as if it had been. Does not commit."""
    status, answer = receive(db, friend_id, obj)
    if status != 200:
        log.info('Suggestions: one on the feed of friend %s ignored: %s', friend_id, answer['error'])


def listed(obj):
    """The rids a 'suggestions' line lists."""
    rids = obj.get('rids')
    return {r for r in rids[:500] if isinstance(r, str) and _RID.match(r)} if isinstance(rids, list) else set()


def store_status(db, friend_id, obj):
    """A 'suggestionStatus' line from the friend who started a challenge: how a suggestion of ours stands. Returns its rid, or None. Does not
    commit."""
    rid, status = obj.get('rid'), obj.get('status')
    if not isinstance(rid, str) or not _RID.match(rid) or status not in STATUSES:
        return None
    r = db.execute("SELECT id FROM ChallengeSuggestion WHERE kind='out' AND friendId=? AND rid=?", [friend_id, rid]).fetchone()
    if r:
        _set_status(db, r['id'], status)
    return rid


def forget_missing(db, friend_id, listed_there, stands, began):
    """After a complete sync that began at `began` (UTC, to the millisecond), and after challenges.forget_missing: a suggestion of the friend's
    that their feed no longer lists (listed_there: rids, None when it doesn't say) was withdrawn, as is one to a challenge they've left; and one
    of ours their feed says nothing of (stands: rids) isn't there any more. One made since the sync began may have missed it. Does not commit."""
    _over(db, "status='open' AND friendId=? AND challengeId NOT IN (SELECT challengeId FROM ChallengeMember WHERE friendId=?)", [friend_id, friend_id])

    def unlisted(rids):
        return f"friendId=? AND createdAt < ? AND rid NOT IN ({','.join('?' * len(rids))})", [friend_id, began, *rids]
    if listed_there is not None:
        where, args = unlisted(listed_there)
        _over(db, f"status='open' AND {where}", args)
    where, args = unlisted(stands)
    db.execute(f"UPDATE ChallengeSuggestion SET status='gone', answeredAt={_NOW} WHERE kind='out' AND status='open' AND {where}", args)
    # An unsent one can't get to a starter who is no longer in it
    db.execute(f"""UPDATE ChallengeSuggestion SET status='gone', answeredAt={_NOW} WHERE kind='out' AND status='unsent' AND friendId=?
                   AND challengeId NOT IN (SELECT challengeId FROM ChallengeMember WHERE friendId=?)""", [friend_id, friend_id])


# ── Tidying ──

def left(db, challenge_id):
    """The rider here left a friend's challenge: their suggestions for it go, and the starter's Headwind drops its copy as our feed no longer has
    us in it. Does not commit."""
    db.execute("DELETE FROM ChallengeSuggestion WHERE kind='out' AND challengeId=?", [challenge_id])


def forget_friend(db, friend_id):
    """A friend removed: the suggestions to and from them. Does not commit."""
    db.execute('DELETE FROM ChallengeSuggestion WHERE friendId=?', [friend_id])


def tidy(db):
    """The suggestions for challenges that have gone, and the ones answered long ago. Does not commit."""
    db.execute(f"""DELETE FROM ChallengeSuggestion WHERE challengeId NOT IN (SELECT id FROM Challenge)
                   OR (kind='in' AND answeredAt < datetime('now', '-{KEEP_DAYS} days'))""")
