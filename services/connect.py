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
   pending token (Alice never sees Carol's code). Tom's Headwind replies with a new token, for the one that was passed on never reads anything,
   and adds Carol as a friend (answer); Carol's adds Tom. Each starts a sync of the other. A no (decline) is sent the same way, and Tom's pending token goes.
5. Tom's Headwind then tells Alice's the request is done (a 'withdraw' to /api/connect), as it does when he withdraws it himself. A relay
   nobody withdraws ends after RELAY_DAYS.

Both new tokens share activities and segments, of the instance's default rider, not foods; Edit on the Friends page changes that, as for any
token. Tom's code passes through Alice's Headwind, and she can read nothing with it, as it only ever opens the answer. But Tom has only her word for who
Carol is: she could answer as her, from another address, and the link is then with Alice. Thus Tom's Headwind refuses an answer from her own address,
and the Friends page shows him the address it linked with. A Carol whose Headwind is from before the new token (no 'fresh' in its answer) is told
to update. A friend on an older Headwind can't relay (its /api/connect is a 404) and the asker is told so.

Someone a friend invited to a challenge asks its starter to link in the same way, through that friend (services/challenge_invites.py, which says
who learns what). Those rows are `joining`, with the invitation's rid in `invite`: 'out' on the invited one's Headwind, 'relay' on the inviter's
and 'in' on the starter's. approve and answer do both; what differs is that the starter's code counts as invited to the challenge.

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
        joining     INTEGER NOT NULL DEFAULT 0,    -- 1: from someone a friend invited to the challenge, to its starter (database step 54)
        invite      TEXT,                          -- joining: that invitation's rid (ChallengeInvitation.rid)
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
        return 'You cannot ask that person. Their Headwind is too old to link from a challenge, or they left the challenge.'
    if db.execute("SELECT 1 FROM ConnectRequest WHERE kind='out' AND challengeId=? AND ref=?", [challenge_id, ref]).fetchone():
        return f"You already asked {person['name']}."
    via = db.execute('SELECT * FROM Friend WHERE id=?', [c['viaFriendId']]).fetchone() if c['viaFriendId'] else None
    if not via:
        return 'The friend who started the challenge is not one of your friends now, thus Headwind cannot send the request.'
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
    from services import peer_http
    try:
        status, answer = post(via['url'].rstrip('/') + '/api/connect', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': via['token'] or ''},
                              payload, timeout=15, **peer_http.only(via))
    except ValueError as e:
        return str(e)
    except Exception:
        log.warning('Connect: %s did not answer', via['name'], exc_info=True)
        return f"{via['name']}'s Headwind did not reply, thus Headwind did not send the request. Try again later."
    if status == 404 and not answer.get('error'):      # no /api/connect there; relay's own 404 says why, as below
        return f"{via['name']}'s Headwind is too old to link from a challenge, thus it cannot send the request on."
    if status != 200:
        return answer.get('error') or f"{via['name']}'s Headwind did not accept it (HTTP {status})."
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
    if r['joining']:
        from services import challenge_invites
        challenge_invites.unwanted(db, r['challengeId'])        # its invitation was taken back meanwhile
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
    from services.peer_http import only, post_peer
    via = get_db().execute('SELECT * FROM Friend WHERE id=?', [job['args']['friend']]).fetchone()
    if not via:
        return
    try:
        post_peer(via['url'].rstrip('/') + '/api/connect', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': via['token'] or ''},
                  {'action': 'withdraw', 'rid': job['args']['rid']}, timeout=10, **only(via))
    except Exception:
        log.info('Connect: could not tell %s the request is over', via['name'], exc_info=True)


def asked(db, challenge_id):
    """The requests asked from here in a challenge, by ref: {ref: {id, status}}."""
    return {r['ref']: {'id': r['id'], 'status': r['status']} for r in
            db.execute("SELECT id, ref, status FROM ConnectRequest WHERE kind='out' AND joining=0 AND challengeId=?", [challenge_id])}


def _host(url):
    from urllib.parse import urlsplit
    u = urlsplit(url or '')
    return (u.hostname or '').casefold(), u.port or (443 if u.scheme == 'https' else 80)


def answer(db, token_row, payload):
    """POST /api/connect/answer from the one asked, with the pending token we made for them: yes (with their share code) or no. Returns
    (HTTP status, JSON); a yes gets the new token for them in it. Commits."""
    from services import challenge_invites
    rid, out = str(payload.get('rid') or ''), {'ok': True}
    r = db.execute("SELECT * FROM ConnectRequest WHERE kind='out' AND rid=? AND tokenId=? AND status='asked'", [rid, token_row['id']]).fetchone()
    if not r:
        return 404, {'error': 'That request does not exist now, because the person withdrew it.'}
    if payload.get('answer') == 'yes':
        shared = feed_tokens.parse_share_code(payload.get('code'))
        if not shared:
            return 400, {'error': 'That is not a friend code from Headwind. A friend code starts with hwfc_.'}
        url, token = shared
        if not r['joining'] and payload.get('fresh') is not True:
            return 400, {'error': 'Your Headwind is too old to link from a challenge safely. Update it, then say yes again.'}
        via = db.execute('SELECT url FROM Friend WHERE id=?', [r['viaFriendId']]).fetchone() if r['viaFriendId'] else None
        if via and not r['joining'] and _host(via['url']) == _host(url):
            log.warning('Connect: an answer as %s came with the address of the friend who passed the request on, and was refused', r['name'])
            return 400, {'error': 'That address is the one of the person who passed the request on.'}
        from routes.friends import link_problem
        problem = link_problem(r['name'], url, token)              # before anything is written: it can ask that Headwind
        if problem:
            log.warning('Connect: the answer of %s was refused: %s', r['name'], problem)
            return 400, {'error': problem}
        out['token'], token_id = feed_tokens.create(r['name'], SHARES)          # the one passed on is never live: nobody else has seen this one
        feed_tokens.discard(db, r['tokenId'])
        from routes.friends import link_friend
        friend_id = link_friend(r['name'], url, token)             # commits, and starts their first sync
        feed_tokens.belongs_to(db, token_id, friend_id)
        db.execute("UPDATE ConnectRequest SET status='linked', tokenId=?, friendId=?, answeredAt=datetime('now') WHERE id=?",
                   [token_id, friend_id, r['id']])
        if r['joining']:
            challenge_invites.linked(db, r, friend_id)
        log.info('Connect: %s said yes; linked with %s', r['name'], url)
    else:
        feed_tokens.discard(db, r['tokenId'])
        db.execute("UPDATE ConnectRequest SET status='declined', answeredAt=datetime('now') WHERE id=?", [r['id']])
        log.info('Connect: %s said no', r['name'])
        if r['joining']:
            challenge_invites.refused(db, r)
    _over(db, r)
    db.commit()
    return 200, out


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
        return 403, {'error': 'Your token here does not share activities now, thus it has no challenges.'}
    from services.whose import owner_rider_id          # the owner's challenges only: a leftover athlete's are nobody's to ask about
    c = db.execute('SELECT * FROM Challenge WHERE uid=? AND mine=1 AND riderId=?', [str(payload.get('uid') or ''), owner_rider_id()]).fetchone()
    asker = db.execute('''SELECT m.*, COALESCE(r.name, f.name) AS name FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId
                          LEFT JOIN Rider r ON r.id = f.riderId WHERE m.challengeId=? AND m.tokenId=?''',
                       [c['id'], token_row['id']]).fetchone() if c else None
    if not asker:
        return 404, {'error': 'You are not in that challenge here.'}
    ref = str(payload.get('ref') or '')
    target = db.execute('''SELECT m.*, COALESCE(r.name, f.name) AS name FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId
                           LEFT JOIN Rider r ON r.id = f.riderId WHERE m.challengeId=? AND m.ref=? AND m.tokenId IS NOT NULL''',
                        [c['id'], ref]).fetchone() if _REF.match(ref) else None
    if not target or target['tokenId'] == token_row['id']:
        return 404, {'error': 'They are not in the challenge now.'}
    if not feed_tokens.parse_share_code(payload.get('code')):
        return 400, {'error': 'That is not a friend code from Headwind. A friend code starts with hwfc_.'}
    _expire(db)
    if db.execute("SELECT COUNT(*) FROM ConnectRequest WHERE kind='relay' AND fromTokenId=?", [token_row['id']]).fetchone()[0] >= MAX_RELAYS:
        return 429, {'error': f'{MAX_RELAYS} requests already wait for an answer. Withdraw one, or wait for an answer.'}
    db.execute('''INSERT OR IGNORE INTO ConnectRequest (rid, kind, challengeId, name, fromTokenId, forTokenId, shareCode)
                  VALUES (?,'relay',?,?,?,?,?)''', [rid, c['id'], asker['name'], token_row['id'], target['tokenId'], vault.seal(payload['code'])])
    nudge.send(db, [target['friendId']])            # the one asked: their Headwind fetches it from our feed now
    db.commit()
    log.info('Connect: passing on a request from %s to %s', asker['name'], target['name'])
    return 200, {'ok': True}


def _expire(db):
    db.execute(f"DELETE FROM ConnectRequest WHERE kind='relay' AND joining=0 AND createdAt < datetime('now', '-{RELAY_DAYS} days')")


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


# waiting()'s count and the newest one, as one value for the notices bar (services/notices): JSON {count, name, challenge}
WAITING_SQL = """SELECT json_object('count', COUNT(*), 'newest', MAX(r.id), 'name', r.name, 'challenge', c.name)
                 FROM ConnectRequest r JOIN Challenge c ON c.id = r.challengeId WHERE r.kind='in' AND r.status='asked'"""


def waiting(db):
    """The requests for us not answered yet, newest first: [{id, name, url, via, challenge, challengeId, error, joining (a friend invited them to a
    challenge started here: via is who)}]."""
    return [dict(r) for r in db.execute('''
        SELECT r.id, r.name, r.url, r.error, r.challengeId, r.joining, c.name AS challenge, COALESCE(fr.name, f.name, v.byName) AS via
        FROM ConnectRequest r JOIN Challenge c ON c.id = r.challengeId LEFT JOIN Friend f ON f.id = r.viaFriendId LEFT JOIN Rider fr ON fr.id = f.riderId
        LEFT JOIN ChallengeInvitation v ON v.kind='vouched' AND v.rid = r.invite
        WHERE r.kind='in' AND r.status='asked' ORDER BY r.id DESC''')]


def approve(db, request_id, my_url, my_name):
    """Yes to a request: a token for the asker, its code sent straight to their Headwind, then the asker added as a friend. Returns (an error
    text or None, the asker's name). Commits."""
    from services import addresses, challenge_invites, peer_http
    from services.peer_http import post_peer
    r = db.execute("SELECT * FROM ConnectRequest WHERE id=? AND kind='in' AND status='asked'", [request_id]).fetchone()
    if not r:
        return 'That request does not exist now. It has an answer, or the person withdrew it.', None
    shared = feed_tokens.parse_share_code(r['shareCode'])
    if not shared:
        return 'Headwind cannot read the code of the request. One possible cause is a backup from a different server.', r['name']
    url, their_token = shared
    public = peer_http.others_must_be_public()
    if public and addresses.is_private(url):
        return peer_http.NOT_PUBLIC, r['name']
    if r['joining']:
        done = _linked_already(db, r, url)
        if done:
            return done[0], r['name']
    # Live, and committed, before they hear: their Headwind starts syncing ours as soon as it has the code. No write lock held meanwhile.
    token, token_id = feed_tokens.create(r['name'], SHARES)
    if r['joining']:
        challenge_invites.let_in(db, r['invite'], r['challengeId'], token_id)
        db.commit()
    status, err, answer_ = _answer(post_peer, url, their_token, {'rid': r['rid'], 'answer': 'yes', 'code': feed_tokens.share_code(my_url, token),
                                                        'name': my_name, 'fresh': True}, public)
    if status == 200 and (r['joining'] or 'token' in answer_):         # one from before new tokens made the one we have live
        their_token = answer_.get('token')
        if not isinstance(their_token, str) or not feed_tokens.parse_share_code(feed_tokens.share_code(url, their_token)):
            status, err = 0, 'The reply from their Headwind did not contain a code for yours.'
    if status != 200:
        feed_tokens.discard(db, token_id, unused=True)
        if r['joining']:
            challenge_invites.not_let_in(db, r['invite'], r['challengeId'], token_id)
        if status in (403, 404):                 # they withdrew it: the token or the request has gone there
            db.execute('DELETE FROM ConnectRequest WHERE id=?', [request_id])
            db.commit()
            return f"{r['name']} withdrew the request.", r['name']
        db.execute('UPDATE ConnectRequest SET error=? WHERE id=?', [err, request_id])
        db.commit()
        return err, r['name']
    from routes.friends import link_friend
    friend_id = link_friend(r['name'], url, their_token)
    feed_tokens.belongs_to(db, token_id, friend_id)
    db.execute("UPDATE ConnectRequest SET status='linked', tokenId=?, friendId=?, error=NULL, shareCode=NULL, answeredAt=datetime('now') WHERE id=?",
               [token_id, friend_id, request_id])
    db.commit()
    log.info('Connect: said yes to %s; linked with %s', r['name'], url)
    return None, r['name']


def _linked_already(db, r, url):
    """Yes to someone a friend invited who is a friend here already, at the same address (we linked after the invitation, or they have a new code
    from us): the challenge goes to them by the code they have, with no second link. Returns None when they aren't one, else (an error text or
    None,). Commits."""
    from services import challenge_invites
    f = next((f for f in db.execute('SELECT id, url FROM Friend').fetchall() if (f['url'] or '').rstrip('/').casefold() == url.casefold()), None)
    if not f:
        return None
    t = db.execute('SELECT id FROM FeedToken WHERE friendId=? AND revokedAt IS NULL AND pending=0 AND paused=0 AND shareActivities=1 '
                   'ORDER BY COALESCE(lastUsedAt, createdAt) DESC', [f['id']]).fetchone()
    if not t:
        return (f"You already follow {r['name']}, but they have no code from you that shares activities. A challenge needs this. On the Friends "
                'page, select Activities for their code, or give them a new code. Then accept again.',)
    challenge_invites.let_in(db, r['invite'], r['challengeId'], t['id'])
    db.execute("UPDATE ConnectRequest SET status='linked', tokenId=?, friendId=?, error=NULL, shareCode=NULL, answeredAt=datetime('now') WHERE id=?",
               [t['id'], f['id'], r['id']])
    nudge.send(db, [f['id']])
    db.commit()
    return (None,)


def decline(db, request_id):
    """No to a request. The asker's Headwind is told (best effort), so their pending token goes. Commits."""
    from services.peer_http import others_must_be_public, post_peer
    r = db.execute("SELECT * FROM ConnectRequest WHERE id=? AND kind='in' AND status='asked'", [request_id]).fetchone()
    if not r:
        return
    db.execute("UPDATE ConnectRequest SET status='declined', shareCode=NULL, answeredAt=datetime('now') WHERE id=?", [request_id])
    if r['joining']:
        from services import challenge_invites
        challenge_invites.turned_away(db, r['invite'])
    db.commit()
    shared = feed_tokens.parse_share_code(r['shareCode'])
    if shared:
        _answer(post_peer, shared[0], shared[1], {'rid': r['rid'], 'answer': 'no'}, others_must_be_public())


def _answer(post, url, token, payload, public=False):
    """(HTTP status, an error text or None, their answer) from the asker's /api/connect/answer; status 0 when it couldn't be reached."""
    try:
        status, answer_ = post(url.rstrip('/') + '/api/connect/answer', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': token}, payload, timeout=15,
                               **({'public_only': True} if public else {}))
    except ValueError as e:
        return 0, str(e), {}
    except Exception:
        log.warning('Connect: %s did not answer', url, exc_info=True)
        return 0, f'Their Headwind at {url} did not reply. Try again later.', {}
    if status == 200:
        return 200, None, answer_
    return status, answer_.get('error') or f'Their Headwind did not accept it (HTTP {status}).', answer_


# ── Tidying ───────────────────────────────────────────────────────────

def forget_friend(db, friend_id):
    """A friend removed: the requests that went through them, unanswered, go (a pending token with its own). Not one to join a challenge: the two it's
    between need the friend who passed it on no more. Does not commit."""
    db.execute("UPDATE ConnectRequest SET viaFriendId=NULL WHERE kind IN ('out', 'in') AND joining=1 AND viaFriendId=?", [friend_id])
    for (tid,) in db.execute("SELECT tokenId FROM ConnectRequest WHERE kind='out' AND status='asked' AND viaFriendId=?", [friend_id]).fetchall():
        feed_tokens.discard(db, tid)
    db.execute("DELETE FROM ConnectRequest WHERE kind IN ('out', 'in') AND status='asked' AND viaFriendId=?", [friend_id])


def forget_token(db, token_id):
    """A pending token revoked on the Friends page: its request is over (the asked can't answer with it now). Does not commit."""
    r = db.execute("SELECT id, challengeId, joining FROM ConnectRequest WHERE kind='out' AND status='asked' AND tokenId=?", [token_id]).fetchone()
    if not r:
        return
    db.execute('DELETE FROM ConnectRequest WHERE id=?', [r['id']])
    if r['joining']:
        from services import challenge_invites
        challenge_invites.unwanted(db, r['challengeId'])


def tidy(db):
    """The requests of challenges that have gone (nothing turns SQLite's foreign keys on), a pending token with its own. Does not commit."""
    gone = "challengeId IS NULL OR challengeId NOT IN (SELECT id FROM Challenge)"
    for (tid,) in db.execute(f"SELECT tokenId FROM ConnectRequest WHERE kind='out' AND status='asked' AND ({gone})").fetchall():
        feed_tokens.discard(db, tid)
    db.execute(f'DELETE FROM ConnectRequest WHERE {gone}')
