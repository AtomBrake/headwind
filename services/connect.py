"""Linking with someone in a challenge who isn't linked with us, through the friend who started it (services/challenges.py).

Three Headwinds take part: the asker's (Tom), the starter's (Alice, linked with both) and the one asked (Carol). Nobody learns an address they
weren't given, and the request only ever goes through the friend who started the challenge, who already has both:

1. Tom presses **Ask to link** by Carol's name in Alice's challenge (ask). His Headwind makes a feed token for Carol, pending: it reads nothing
   yet (services/feed_tokens.py). It POSTs the request to Alice's /api/connect with the token Alice gave Tom: the challenge's uid, Carol's ref
   (from Alice's `people`) and Tom's share code (his address and the pending token).
2. Alice's Headwind checks that Tom and Carol are both in a challenge she started, and keeps the request (a 'relay' row: relay). Her feed,
   read with Carol's token, carries it as a 'connect' line (feed_lines), naming Tom as her Headwind knows him, not as Tom says. It nudges
   Carol's to sync now (services/nudge.py).
3. Carol's Headwind stores the line as a request for her (an 'in' row: store_from_friend), only from the friend who started that challenge and
   only for one she has joined. She sees it on the Challenges and Friends pages, with Tom's address.
4. Carol says yes (approve): her Headwind makes a feed token for Tom and POSTs its share code straight to Tom's /api/connect/answer, with the
   pending token (Alice never sees Carol's code). Tom's Headwind makes the token live and adds Carol as a friend (answer); Carol's adds Tom.
   Each starts a sync of the other. A no (decline) is sent the same way, and Tom's pending token goes.
5. Tom's Headwind then tells Alice's the request is done (a 'withdraw' to /api/connect), as it does when he withdraws it himself. A relay
   nobody withdraws ends after RELAY_DAYS.

Both new tokens share activities and segments, of the instance's default rider, not foods; Edit on the Friends page changes that, as for any
token. Tom's code passes through Alice's Headwind: she could read his feed with it, as she can now, but not before Carol answers, as it's pending
until then. A friend on an older Headwind can't relay (its /api/connect is a 404) and the asker is told so.

The instance's owner (whose.owner_rider_id) asks and answers, as with challenge invitations, until each user has their own friends.
"""
import logging
import re
import secrets

from services import feed_tokens, jobs, nudge, vault

log = logging.getLogger(__name__)

RELAY_DAYS = 30
MAX_RELAYS = 10                     # outstanding requests one friend may have us pass on
SHARES = {'shareActivities': '1', 'shareSegments': '1'}         # what a token made for a link shares (no foods, the default rider)
_RID = re.compile(r'^[0-9a-f]{16,40}$')
_REF = re.compile(r'^[0-9a-f]{8,40}$')


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ConnectRequest (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        rid         TEXT NOT NULL,                 -- the request's id, the same on the three Headwinds
        kind        TEXT NOT NULL,                 -- 'out': asked from here; 'relay': passed on here (we started the challenge); 'in': ours to answer
        challengeId INTEGER REFERENCES Challenge(id) ON DELETE CASCADE,
        ref         TEXT,                          -- out: whom (ChallengePerson.ref)
        name        TEXT NOT NULL,                 -- out: whom; relay and in: who asks
        viaFriendId INTEGER,                       -- out and in: the friend who started the challenge
        tokenId     INTEGER,                       -- out: the pending token made for them; in: the token made for the asker on yes
        fromTokenId INTEGER,                       -- relay: the asker's invite token
        forTokenId  INTEGER,                       -- relay: the invite token of the one asked
        shareCode   TEXT,                          -- relay and in: the asker's share code (sealed, services/vault.py)
        url         TEXT,                          -- in: the asker's address, from that code, to show
        friendId    INTEGER,                       -- out and in: the friend added on yes
        status      TEXT NOT NULL DEFAULT 'asked', -- asked, linked, declined
        error       TEXT,                          -- in: why the last yes didn't reach them
        createdAt   TEXT DEFAULT (datetime('now')),
        answeredAt  TEXT,
        UNIQUE (kind, rid)
    )''')


def _name(text, most=60):
    return str(text or '').strip()[:most]


# ── Asking (Tom) ──────────────────────────────────────────────────────

def ask(db, challenge_id, ref, my_url):
    """Ask the person `ref` in a friend's challenge to link, through the friend who started it. my_url: the address their Headwind is to reach
    ours on (routes/friends.share_url). Returns an error text, or None. Commits."""
    from services.peer_http import post_peer
    c = db.execute('SELECT * FROM Challenge WHERE id=? AND mine=0 AND joined=1', [challenge_id]).fetchone()
    if not c:
        return 'Join the challenge first.'
    person = db.execute('SELECT * FROM ChallengePerson WHERE challengeId=? AND ref=?', [challenge_id, ref]).fetchone()
    if not person or not person['inviteKey']:
        return "That person can't be asked: their Headwind is older than linking from a challenge, or they've left it."
    if db.execute("SELECT 1 FROM ConnectRequest WHERE kind='out' AND challengeId=? AND ref=?", [challenge_id, ref]).fetchone():
        return f"You've asked {person['name']} already."
    via = db.execute('SELECT * FROM Friend WHERE id=?', [c['viaFriendId']]).fetchone() if c['viaFriendId'] else None
    if not via:
        return 'The friend who started it is no longer one of your friends, so the request has no way to go.'
    token, token_id = feed_tokens.create(person['name'], SHARES, pending=True)      # committed: no write lock held while their server answers
    rid = secrets.token_hex(12)
    payload = {'action': 'ask', 'rid': rid, 'uid': c['uid'], 'ref': ref, 'code': feed_tokens.share_code(my_url, token)}
    err = _send(post_peer, via, payload)
    if err:
        feed_tokens.discard(db, token_id)
        db.commit()
        return err
    db.execute('''INSERT INTO ConnectRequest (rid, kind, challengeId, ref, name, viaFriendId, tokenId) VALUES (?,'out',?,?,?,?,?)''',
               [rid, challenge_id, ref, person['name'], via['id'], token_id])
    db.commit()
    log.info('Connect: asked %s to link, through %s', person['name'], via['name'])
    return None


def _send(post, via, payload):
    """The request to the starter's /api/connect: an error text, or None."""
    try:
        status, answer = post(via['url'].rstrip('/') + '/api/connect', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': via['token'] or ''},
                              payload, timeout=15)
    except ValueError as e:
        return str(e)
    except Exception:
        log.warning('Connect: %s did not answer', via['name'], exc_info=True)
        return f"{via['name']}'s Headwind didn't answer, so nothing was sent. Try again later."
    if status == 404 and not answer.get('error'):      # no /api/connect there; relay's own 404 says why, as below
        return f"{via['name']}'s Headwind is older than linking from a challenge, so it can't pass the request on."
    if status != 200:
        return answer.get('error') or f"{via['name']}'s Headwind refused it (HTTP {status})."
    return None


def withdraw(db, request_id):
    """Take back a request asked from here: its pending token goes, and the starter is told. Commits."""
    r = db.execute("SELECT * FROM ConnectRequest WHERE id=? AND kind='out'", [request_id]).fetchone()
    if not r:
        return
    if r['status'] == 'asked':
        feed_tokens.discard(db, r['tokenId'])
    db.execute('DELETE FROM ConnectRequest WHERE id=?', [request_id])
    _over(db, r)
    db.commit()


OVER_JOB = 'connect_over'


def _over(db, r):
    """The request is over: the background worker tells the starter's Headwind to stop passing it on (OVER_JOB), so a request answered
    here never waits on a third server. Does not commit."""
    if r['viaFriendId']:
        jobs.enqueue(db, OVER_JOB, {'friend': r['viaFriendId'], 'rid': r['rid']}, once=False)


@jobs.handler(OVER_JOB, quick=True)
def _over_job(job):
    """Best effort: a relay nobody withdraws ends after RELAY_DAYS."""
    from database import get_db
    from services.peer_http import post_peer
    via = get_db().execute('SELECT * FROM Friend WHERE id=?', [job['args']['friend']]).fetchone()
    if not via:
        return
    try:
        post_peer(via['url'].rstrip('/') + '/api/connect', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': via['token'] or ''},
                  {'action': 'withdraw', 'rid': job['args']['rid']}, timeout=10)
    except Exception:
        log.info('Connect: could not tell %s the request is over', via['name'], exc_info=True)


def asked(db, challenge_id):
    """The requests asked from here in a challenge, by ref: {ref: {id, status}}."""
    return {r['ref']: {'id': r['id'], 'status': r['status']} for r in
            db.execute("SELECT id, ref, status FROM ConnectRequest WHERE kind='out' AND challengeId=?", [challenge_id])}


def answer(db, token_row, payload):
    """POST /api/connect/answer from the one asked, with the pending token we made for them: yes (with their share code) or no. Returns
    (HTTP status, JSON). Commits."""
    rid = str(payload.get('rid') or '')
    r = db.execute("SELECT * FROM ConnectRequest WHERE kind='out' AND rid=? AND tokenId=? AND status='asked'", [rid, token_row['id']]).fetchone()
    if not r:
        return 404, {'error': 'No such request: it was withdrawn.'}
    if payload.get('answer') == 'yes':
        shared = feed_tokens.parse_share_code(payload.get('code'))
        if not shared:
            return 400, {'error': "That isn't a friend code from Headwind."}
        url, token = shared
        feed_tokens.activate(db, r['tokenId'])
        from routes.friends import add_friend
        friend_id = add_friend(r['name'], url, token, None)        # commits, and starts their first sync
        feed_tokens.belongs_to(db, r['tokenId'], friend_id)
        db.execute("UPDATE ConnectRequest SET status='linked', friendId=?, answeredAt=datetime('now') WHERE id=?", [friend_id, r['id']])
        log.info('Connect: %s said yes; linked with %s', r['name'], url)
    else:
        feed_tokens.discard(db, r['tokenId'])
        db.execute("UPDATE ConnectRequest SET status='declined', answeredAt=datetime('now') WHERE id=?", [r['id']])
        log.info('Connect: %s said no', r['name'])
    _over(db, r)
    db.commit()
    return 200, {'ok': True}


# ── Passing it on (Alice) ─────────────────────────────────────────────

def relay(db, token_row, payload):
    """POST /api/connect from a friend in a challenge started here, with the token we gave them: 'ask' passes a request on to someone else in
    it, 'withdraw' takes one back. Returns (HTTP status, JSON). Commits."""
    rid = str(payload.get('rid') or '')
    if not _RID.match(rid):
        return 400, {'error': 'No request id.'}
    if payload.get('action') == 'withdraw':
        db.execute("DELETE FROM ConnectRequest WHERE kind='relay' AND rid=? AND fromTokenId=?", [rid, token_row['id']])
        db.commit()
        return 200, {'ok': True}
    if payload.get('action') != 'ask':
        return 400, {'error': 'Unknown action.'}
    if not token_row['shareActivities'] or token_row['paused']:
        return 403, {'error': 'Your token here no longer shares activities, so it has no challenges.'}
    from services.whose import owner_rider_id          # the owner's challenges only: a leftover athlete's are nobody's to ask about
    c = db.execute('SELECT * FROM Challenge WHERE uid=? AND mine=1 AND riderId=?', [str(payload.get('uid') or ''), owner_rider_id()]).fetchone()
    asker = db.execute('''SELECT m.*, COALESCE(r.name, f.name) AS name FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId
                          LEFT JOIN Rider r ON r.id = f.riderId WHERE m.challengeId=? AND m.tokenId=?''',
                       [c['id'], token_row['id']]).fetchone() if c else None
    if not asker:
        return 404, {'error': "That challenge isn't one you're in here."}
    ref = str(payload.get('ref') or '')
    target = db.execute('''SELECT m.*, COALESCE(r.name, f.name) AS name FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId
                           LEFT JOIN Rider r ON r.id = f.riderId WHERE m.challengeId=? AND m.ref=? AND m.tokenId IS NOT NULL''',
                        [c['id'], ref]).fetchone() if _REF.match(ref) else None
    if not target or target['tokenId'] == token_row['id']:
        return 404, {'error': "They're no longer in it."}
    if not feed_tokens.parse_share_code(payload.get('code')):
        return 400, {'error': "That isn't a friend code from Headwind."}
    _expire(db)
    if db.execute("SELECT COUNT(*) FROM ConnectRequest WHERE kind='relay' AND fromTokenId=?", [token_row['id']]).fetchone()[0] >= MAX_RELAYS:
        return 429, {'error': f'{MAX_RELAYS} requests are waiting already: withdraw one, or wait for an answer.'}
    db.execute('''INSERT OR IGNORE INTO ConnectRequest (rid, kind, challengeId, name, fromTokenId, forTokenId, shareCode)
                  VALUES (?,'relay',?,?,?,?,?)''', [rid, c['id'], asker['name'], token_row['id'], target['tokenId'], vault.seal(payload['code'])])
    nudge.send(db, [target['friendId']])            # the one asked: their Headwind fetches it from our feed now
    db.commit()
    log.info('Connect: passing on a request from %s to %s', asker['name'], target['name'])
    return 200, {'ok': True}


def _expire(db):
    db.execute(f"DELETE FROM ConnectRequest WHERE kind='relay' AND createdAt < datetime('now', '-{RELAY_DAYS} days')")


def feed_lines(db, token_id):
    """The 'connect' lines for our feed as read with one friend's token: the requests to them we're passing on, for challenges the owner
    started here (a leftover athlete's are nobody's to pass on)."""
    from services.whose import owner_rider_id
    out = []
    for r in db.execute(f'''SELECT r.rid, r.name, r.shareCode, c.uid FROM ConnectRequest r
                            JOIN Challenge c ON c.id = r.challengeId AND c.mine=1 AND c.riderId=?
                            WHERE r.kind='relay' AND r.forTokenId=? AND r.createdAt >= datetime('now', '-{RELAY_DAYS} days')''', [owner_rider_id(), token_id]):
        if r['shareCode']:
            out.append({'type': 'connect', 'rid': r['rid'], 'uid': r['uid'], 'from': r['name'], 'code': r['shareCode']})
    return out


# ── Answering (Carol) ─────────────────────────────────────────────────

def store_from_friend(db, friend_id, obj):
    """A 'connect' line from a friend's feed: a request for us, from someone in a challenge that friend started and we've joined. Returns its
    rid, or None for a line that isn't valid or isn't for us. Does not commit."""
    rid = str(obj.get('rid') or '')
    shared = feed_tokens.parse_share_code(obj.get('code'))
    name = _name(obj.get('from'))
    if not _RID.match(rid) or not shared or not name:
        return None
    c = db.execute('SELECT id FROM Challenge WHERE uid=? AND mine=0 AND joined=1 AND viaFriendId=?',
                   [str(obj.get('uid') or ''), friend_id]).fetchone()
    if not c:
        return None
    db.execute('''INSERT OR IGNORE INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId, shareCode, url) VALUES (?,'in',?,?,?,?,?)''',
               [rid, c['id'], name, friend_id, vault.seal(obj['code']), shared[0]])
    return rid


def forget_missing(db, friend_id, seen):
    """After a complete sync: a request this friend no longer passes on, not answered yet, was withdrawn. Does not commit."""
    marks = ','.join('?' * len(seen))
    db.execute(f"DELETE FROM ConnectRequest WHERE kind='in' AND status='asked' AND viaFriendId=? AND rid NOT IN ({marks})", [friend_id, *seen])


def waiting(db):
    """The requests for us not answered yet, newest first: [{id, name, url, via, challenge, challengeId, error}]."""
    return [dict(r) for r in db.execute('''
        SELECT r.id, r.name, r.url, r.error, r.challengeId, c.name AS challenge, COALESCE(fr.name, f.name) AS via
        FROM ConnectRequest r JOIN Challenge c ON c.id = r.challengeId LEFT JOIN Friend f ON f.id = r.viaFriendId LEFT JOIN Rider fr ON fr.id = f.riderId
        WHERE r.kind='in' AND r.status='asked' ORDER BY r.id DESC''')]


def approve(db, request_id, my_url, my_name):
    """Yes to a request: a token for the asker, its code sent straight to their Headwind, then the asker added as a friend. Returns (an error
    text or None, the asker's name). Commits."""
    from services.peer_http import post_peer
    r = db.execute("SELECT * FROM ConnectRequest WHERE id=? AND kind='in' AND status='asked'", [request_id]).fetchone()
    if not r:
        return 'That request has gone: it was answered, or withdrawn.', None
    shared = feed_tokens.parse_share_code(r['shareCode'])
    if not shared:
        return "The request's code can't be read here (a backup from another server?).", r['name']
    url, their_token = shared
    # Live, and committed, before they hear: their Headwind starts syncing ours as soon as it has the code. No write lock held meanwhile.
    token, token_id = feed_tokens.create(r['name'], SHARES)
    status, err = _answer(post_peer, url, their_token, {'rid': r['rid'], 'answer': 'yes', 'code': feed_tokens.share_code(my_url, token),
                                                        'name': my_name})
    if status != 200:
        feed_tokens.discard(db, token_id, unused=True)
        if status in (403, 404):                 # they withdrew it: the token or the request has gone there
            db.execute('DELETE FROM ConnectRequest WHERE id=?', [request_id])
            db.commit()
            return f"{r['name']} withdrew the request.", r['name']
        db.execute('UPDATE ConnectRequest SET error=? WHERE id=?', [err, request_id])
        db.commit()
        return err, r['name']
    from routes.friends import add_friend
    friend_id = add_friend(r['name'], url, their_token, None)
    feed_tokens.belongs_to(db, token_id, friend_id)
    db.execute("UPDATE ConnectRequest SET status='linked', tokenId=?, friendId=?, error=NULL, shareCode=NULL, answeredAt=datetime('now') WHERE id=?",
               [token_id, friend_id, request_id])
    db.commit()
    log.info('Connect: said yes to %s; linked with %s', r['name'], url)
    return None, r['name']


def decline(db, request_id):
    """No to a request. The asker's Headwind is told (best effort), so their pending token goes. Commits."""
    from services.peer_http import post_peer
    r = db.execute("SELECT * FROM ConnectRequest WHERE id=? AND kind='in' AND status='asked'", [request_id]).fetchone()
    if not r:
        return
    db.execute("UPDATE ConnectRequest SET status='declined', shareCode=NULL, answeredAt=datetime('now') WHERE id=?", [request_id])
    db.commit()
    shared = feed_tokens.parse_share_code(r['shareCode'])
    if shared:
        _answer(post_peer, shared[0], shared[1], {'rid': r['rid'], 'answer': 'no'})


def _answer(post, url, token, payload):
    """(HTTP status, an error text or None) from the asker's /api/connect/answer; status 0 when it couldn't be reached."""
    try:
        status, answer_ = post(url.rstrip('/') + '/api/connect/answer', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': token}, payload, timeout=15)
    except ValueError as e:
        return 0, str(e)
    except Exception:
        log.warning('Connect: %s did not answer', url, exc_info=True)
        return 0, f"Their Headwind at {url} didn't answer. Try again later."
    if status == 200:
        return 200, None
    return status, answer_.get('error') or f'Their Headwind refused it (HTTP {status}).'


# ── Tidying ───────────────────────────────────────────────────────────

def forget_friend(db, friend_id):
    """A friend removed: the requests that went through them, unanswered, go (a pending token with its own). Does not commit."""
    for (tid,) in db.execute("SELECT tokenId FROM ConnectRequest WHERE kind='out' AND status='asked' AND viaFriendId=?", [friend_id]).fetchall():
        feed_tokens.discard(db, tid)
    db.execute("DELETE FROM ConnectRequest WHERE kind IN ('out', 'in') AND status='asked' AND viaFriendId=?", [friend_id])


def forget_token(db, token_id):
    """A pending token revoked on the Friends page: its request is over (the asked can't answer with it now). Does not commit."""
    db.execute("DELETE FROM ConnectRequest WHERE kind='out' AND status='asked' AND tokenId=?", [token_id])


def tidy(db):
    """The requests of challenges that have gone (nothing turns SQLite's foreign keys on), a pending token with its own. Does not commit."""
    gone = "challengeId IS NULL OR challengeId NOT IN (SELECT id FROM Challenge)"
    for (tid,) in db.execute(f"SELECT tokenId FROM ConnectRequest WHERE kind='out' AND status='asked' AND ({gone})").fetchall():
        feed_tokens.discard(db, tid)
    db.execute(f'DELETE FROM ConnectRequest WHERE {gone}')
