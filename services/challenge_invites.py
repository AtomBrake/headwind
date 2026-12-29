"""A friend in a challenge invites a friend of theirs to it, when the one who started it allows that (Challenge.friendsInvite, the starter's
**Friends can invite others**, off until ticked).

Up to three Headwinds take part: the starter's (Alice), the inviter's (Tom, in Alice's challenge) and that of the one invited (Carol, a friend of
Tom's). Carol joins only by linking with Alice, as edits and the list of who's in it come from Alice's line, read with a code of hers.

1. Alice's line to the friends in it says friendsInvite. Tom picks Carol under **Invite friends** (invite). His Headwind asks hers whether it
   knows these invitations ('check', which says nothing else), then registers this one with Alice's ('invite': a random rid, the challenge's uid,
   Carol's name as Tom's Headwind has it). Alice's checks the switch, that Tom is in it, and the limits, and keeps a 'vouched' row (_vouch). So
   once the switch is off she can still tell an invitation made while it was on: by her own row, not by Tom's word.
   Alice learns: that Tom invited a Carol. Not her address, nor any code.
2. Alice's answer has `keys`: for each live code she has given out, a hash of the rid and that code's hash, among random ones that hide how many
   there are. Tom's line of the challenge, in the feed read with Carol's code and in no other, carries `invite`: the rid and these keys
   (line_invite). One of the codes Carol's Headwind holds matches a key only if Alice gave it to her (_starter): that's how it knows, before
   she answers, whether she and Alice are linked, and nobody can fake it.
   Carol learns: that Tom invites her, the challenge, and Alice's name. Not Alice's address. Tom learns nothing from the keys.
3. Carol accepts (accept).
   a. Linked with Alice: her Headwind tells Alice's directly ('join', the rid), with the code Alice gave her. Alice's finds its row, counts her as
      invited by that code (ChallengeInvite) and marks who invited her (_join). Carol is in it at once.
   b. Not linked: her Headwind makes a pending code for Alice, which reads nothing, and gives it with her address to Tom's ('accept'), which knows
      her address already. Tom's passes it on, sealed, on its feed as Alice's Headwind reads it ('challengeJoin' lines, services/connect.py).
      Alice learns: Carol's address, now that Carol has agreed.
4. Alice answers that request herself, as linking shares activities, which the switch doesn't agree to (connect.approve). Yes: her Headwind makes
   Carol's a code, counts it as invited, and sends it straight to Carol's /api/connect/answer. That's when Carol learns Alice's address. Carol's
   answers with a new code for Alice, and the pending one is deleted: the one that went through Tom's Headwind never reads anything. Each follows
   the other, and Carol is in the challenge. No: Carol is told so, and Tom only that Carol isn't joining.

What this can't rule out: Tom's Headwind carries the request, so a dishonest one could send it to someone else who calls themselves Alice. That's
true of any introduction by a friend, and the Friends page shows the address of everyone linked.

Which rows are where (ChallengeInvitation.kind): 'out' on Tom's, 'vouched' on Alice's, 'in' on Carol's. Whether Carol has said yes and waits is the
link request's to say (ConnectRequest.joining, .invite). When things change before the answer:
- The switch goes off: only new invitations stop. The rest can be accepted.
- Tom takes one back, leaves, or is no longer Alice's friend or Carol's: an invitation not accepted yet goes. One Carol has accepted stays for
  Alice to answer, as the two of them need Tom no more.
- Alice deletes the challenge, or leaves Tom's friends: all of it goes. Carol, if she waits, sees it came to nothing.
- The challenge ends: nobody can be invited or accept, unless Alice moves its end. A request Alice has can still be answered.
Someone invited by several has one invitation, naming them all, and Accept uses the first that works.

Nudges (services/nudge.py) go only from what a person pressed. The feeds carry it all without them: Tom's lists the invitations he has out
('challengeInvites' {rids}), so one taken back goes from Alice's (forget_missing), and it can only ever take away: a rid listed there that Alice's
Headwind doesn't have is ignored. An older Headwind ignores the lines and fields, and answers the POSTs with a 404, which the person is told.
"""
import hashlib
import json
import logging
import re
import secrets
from concurrent.futures import ThreadPoolExecutor

from services import connect, feed_tokens, jobs, nudge, vault

log = logging.getLogger(__name__)

PATH = '/api/challenge-invite'
MAX_OPEN = 20                       # unanswered invitations one friend can have to the challenges started here
MAX_HELD = 20                       # ... and invitations one friend can have waiting for us
NEWS_A_DAY = 10                     # notifications a day about one friend's invitations
MAX_KEYS, PAD = 250, 25             # codes a starter's answer covers, and what their number is rounded up to
NEWS_JOB = 'challenge_invite_news'
JOIN_NEWS_JOB = 'challenge_join_news'
DECLINE_JOB = 'challenge_invite_decline'
_RID = re.compile(r'^[0-9a-f]{16,40}$')
_KEY = re.compile(r'^[0-9a-f]{32}$')
_NOW = "strftime('%Y-%m-%d %H:%M:%f', 'now')"       # to the millisecond, to compare with when a sync began (forget_missing)
GONE = 'That invitation is not valid now. The friend withdrew it or left the challenge, or the challenge does not exist now.'
ENDED = 'The challenge has ended.'


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS ChallengeInvitation (    -- a friend in a challenge invites a friend (services/challenge_invites.py)
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        rid         TEXT NOT NULL,                 -- the invitation's id, the same on every Headwind that has it
        kind        TEXT NOT NULL,                 -- 'out': sent from here; 'vouched': by a friend, to one started here; 'in': to us
        challengeId INTEGER NOT NULL REFERENCES Challenge(id) ON DELETE CASCADE,
        friendId    INTEGER,                       -- out: whom; vouched and in: who invites (NULL: a friend removed since)
        name        TEXT,                          -- out and vouched: whom
        byName      TEXT,                          -- vouched: who invites
        tokenId     INTEGER,                       -- vouched: our code the one invited reads us with, once they're in
        keys        TEXT,                          -- out and in: JSON, the starter's keys for the codes they gave out
        status      TEXT NOT NULL,                 -- unsent (out: the starter hasn't answered yet), open, joined (vouched), declined
        createdAt   TEXT NOT NULL,
        UNIQUE (kind, friendId, rid)
    )''')


def _name(text):
    return text.strip()[:60] if isinstance(text, str) else ''


def ended(c):
    from services import tz
    return bool(c['endDate']) and tz.today().isoformat() > c['endDate']


def _key(rid, token_hash):
    return hashlib.sha256(f'starter:{rid}:{token_hash}'.encode()).hexdigest()[:32]


def _keys(db, rid):
    """The starter's keys for an invitation: one for each live code that shares activities, and random ones up to a multiple of PAD."""
    out = [_key(rid, r[0]) for r in db.execute('SELECT tokenHash FROM FeedToken WHERE revokedAt IS NULL AND pending=0 AND paused=0 AND shareActivities=1 '
                                               'ORDER BY COALESCE(lastUsedAt, createdAt) DESC LIMIT ?', [MAX_KEYS])]
    return sorted(out + [secrets.token_hex(16) for _ in range(-len(out) % PAD or (0 if out else PAD))])


def _clean_keys(sent):
    return [k for k in sent[:MAX_KEYS] if isinstance(k, str) and _KEY.match(k)] if isinstance(sent, list) else []


def _starter(db, row):
    """The friend who started the challenge of an invitation to us, as its keys prove, or None: we aren't linked, as far as they say."""
    keys = set(json.loads(row['keys'] or '[]'))
    return next((f for f in db.execute('SELECT f.*, COALESCE(r.name, f.name) AS shown FROM Friend f LEFT JOIN Rider r ON r.id = f.riderId').fetchall()
                 if f['token'] and _key(row['rid'], feed_tokens.hash_of(f['token'])) in keys), None)


def _ask(friend, payload, old, timeout=15):
    """POST to a friend's Headwind: (its answer or None, an error text or None, whether it couldn't be reached). old: the error for one from
    before this."""
    from services.peer_http import only, post_peer
    off = f"{friend['name']}'s Headwind did not reply. Try again later."
    try:
        status, answer = post_peer(friend['url'].rstrip('/') + PATH, {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': friend['token'] or ''}, payload,
                                   timeout=timeout, **only(friend))
    except ValueError as e:
        return None, str(e), False
    except Exception:
        log.warning('Challenge invitations: %s did not answer', friend['name'], exc_info=True)
        return None, off, True
    error = answer.get('error') if isinstance(answer.get('error'), str) else None
    if status == 404 and not error:
        return None, old, False
    if status in (502, 503, 504):
        return None, off, True
    if status != 200:
        return None, error or f"{friend['name']}'s Headwind did not accept it (HTTP {status}).", False
    return answer, None, False


# ── Inviting (Tom) ──

_IN_IT = ('EXISTS (SELECT 1 FROM ChallengeMember sm JOIN Friend sf ON sf.id = sm.friendId WHERE sm.challengeId = c.id AND sm.friendId = c.viaFriendId)')


def can_invite(db, c):
    """Whether the rider here can invite friends to this challenge: a friend's, joined, not over, its starter in it, and allowing it."""
    from services import suggestions
    return bool(c['friendsInvite']) and suggestions.can_suggest(db, c) and not ended(c)


def _candidates(db, c):
    """The friends who could be invited: they read our activities, aren't in it or its starter, and have no invitation from here."""
    return [dict(f) for f in db.execute('''
        SELECT f.id, f.url, f.token, f.publicOnly, COALESCE(r.name, f.name) AS name FROM Friend f LEFT JOIN Rider r ON r.id = f.riderId
        WHERE f.id IS NOT ? AND EXISTS (SELECT 1 FROM FeedToken t WHERE t.friendId = f.id AND t.revokedAt IS NULL AND t.pending=0 AND t.paused=0
                                        AND t.shareActivities=1)
        AND f.id NOT IN (SELECT friendId FROM ChallengeMember WHERE challengeId=?)
        AND f.id NOT IN (SELECT friendId FROM ChallengeInvitation WHERE kind='out' AND challengeId=? AND friendId IS NOT NULL)
        ORDER BY name COLLATE NOCASE''', [c['viaFriendId'], c['id'], c['id']]) if f['token']]


def inviting(db, c):
    """For a joined challenge's card: {can, friends: [{id, name}] who could be asked, sent: [{id, name, status: open, asked (they said yes, and wait
    for the starter), declined}]}, or None when there's nothing to show."""
    if c['mine'] or not c['joined']:
        return None
    sent = [dict(r) for r in db.execute('''
        SELECT i.id, i.name, CASE WHEN i.status='open' AND EXISTS (SELECT 1 FROM ConnectRequest q WHERE q.kind='relay' AND q.joining=1 AND q.invite = i.rid)
                                  THEN 'asked' ELSE i.status END AS status
        FROM ChallengeInvitation i WHERE i.kind='out' AND i.status<>'unsent' AND i.challengeId=? ORDER BY i.name COLLATE NOCASE''', [c['id']])]
    can = can_invite(db, c)
    if not can and not sent:
        return None
    return {'can': can, 'sent': sent, 'friends': [{'id': f['id'], 'name': f['name']} for f in _candidates(db, c)] if can else []}


def invite(db, challenge_id, rider_id, friend_ids):
    """Invite these friends (Friend.id) to a friend's challenge. Returns (an error text or None, a notice or None); both when some could be.
    Commits, and holds no write lock while the others' Headwinds answer."""
    from services import privacy_zones, segment_race
    c = db.execute('SELECT * FROM Challenge WHERE id=? AND riderId IS ?', [challenge_id, rider_id]).fetchone()
    if c is None or not can_invite(db, c):
        return 'You can invite friends to a challenge that you are in, until it ends, if the friend who started it permits this.', None
    via = db.execute('SELECT * FROM Friend WHERE id=?', [c['viaFriendId']]).fetchone()
    if not nudge.holding(db, [r[0] for r in db.execute('SELECT id FROM FeedToken WHERE friendId=? AND shareActivities=1', [via['id']])]):
        return (f"{via['name']}'s Headwind possibly does not read your activities, thus it cannot get the answer of a friend. On the Friends "
                'page, give them a code that shares activities, or sync with them. Then try again.'), None
    if c['metric'] == 'segments' and not segment_race.line_segments(db, c['id'], privacy_zones.hider(db, rider_id)):
        return 'All the segments of the race start or end in your privacy zones, thus your Headwind cannot send the race to a friend.', None
    picked = [f for f in _candidates(db, c) if f['id'] in friend_ids]
    if not picked:
        return 'Select at least one friend to invite.', None

    def check(f):
        return _ask(f, {'action': 'check'}, f"{f['name']}'s Headwind is too old to show an invitation from a friend in a challenge.", 8)
    with ThreadPoolExecutor(max_workers=min(8, len(picked))) as pool:
        answers = list(pool.map(check, picked))
    errors, sent, later = [], [], []
    for f, (_, err, offline) in zip(picked, answers):
        if err and not offline:
            errors.append(err)
            continue
        rid = secrets.token_hex(12)
        # Here first, and committed: our feed lists it from before the starter's Headwind has it (forget_missing)
        iid = db.execute(f"""INSERT INTO ChallengeInvitation (rid, kind, challengeId, friendId, name, status, createdAt)
                             VALUES (?,'out',?,?,?,'unsent',{_NOW})""", [rid, c['id'], f['id'], f['name']]).lastrowid
        db.commit()
        answer, err, _ = _ask(via, {'action': 'invite', 'rid': rid, 'uid': c['uid'], 'name': f['name']},
                              f"{via['name']}'s Headwind is too old to accept an invitation from you for a different friend.")
        if err:
            db.execute('DELETE FROM ChallengeInvitation WHERE id=?', [iid])
            db.commit()
            errors.append(err)
            break                                       # the starter's no, or no answer: the same for the rest
        db.execute("UPDATE ChallengeInvitation SET status='open', keys=? WHERE id=?", [json.dumps(_clean_keys(answer.get('keys'))), iid])
        nudge.send(db, [f['id']])
        db.commit()
        (later if offline else sent).append(f['name'])
    log.info('Challenge invitations: invited %d of %d friends to "%s"', len(sent) + len(later), len(picked), c['name'])
    notice = []
    if sent:
        notice.append(f'Invited {_and(sent)}. They see the invitation in some seconds, or after their next automatic sync.')
    if later:
        notice.append((f'Invited {_and(later)}, but their Headwind did not reply. They see the invitation after its next sync with yours, if '
                       'their version is new enough.'))
    return ' '.join(dict.fromkeys(errors)) or None, ' '.join(notice) or None


def _and(names):
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def take_back(db, invitation_id, rider_id):
    """Take back an invitation sent from here that hasn't been accepted. Returns an error text, or None. Commits."""
    r = db.execute("""SELECT i.*, c.viaFriendId FROM ChallengeInvitation i JOIN Challenge c ON c.id = i.challengeId
                      WHERE i.id=? AND i.kind='out' AND i.status='open' AND c.riderId IS ?""", [invitation_id, rider_id]).fetchone()
    if not r:
        return 'That invitation does not exist now.'
    if db.execute("SELECT 1 FROM ConnectRequest WHERE kind='relay' AND joining=1 AND invite=?", [r['rid']]).fetchone():
        return f"{r['name']} already accepted."
    db.execute('DELETE FROM ChallengeInvitation WHERE id=?', [invitation_id])
    nudge.send(db, [r['friendId'], r['viaFriendId']])
    db.commit()
    return None


def _accept(db, token_row, payload):
    """'accept' from the one we invited, who isn't linked with the starter: their request to link, for us to pass on (feed_lines)."""
    rid = payload['rid']
    o = db.execute(f"""SELECT i.*, c.uid, c.viaFriendId, c.endDate FROM ChallengeInvitation i JOIN Challenge c ON c.id = i.challengeId
                       WHERE i.kind='out' AND i.status='open' AND i.rid=? AND i.friendId=? AND c.mine=0 AND c.joined=1 AND {_IN_IT}""",
                   [rid, token_row['friendId']]).fetchone()
    if not o or payload.get('uid') != o['uid']:
        return 404, {'error': GONE}
    if ended(o):
        return 409, {'error': ENDED}
    request, code = payload.get('request'), payload.get('code')
    if not isinstance(request, str) or not _RID.match(request) or not isinstance(code, str) or not feed_tokens.parse_share_code(code):
        return 400, {'error': 'That is not a friend code from Headwind. A friend code starts with hwfc_.'}
    db.execute("DELETE FROM ConnectRequest WHERE kind='relay' AND joining=1 AND invite=?", [rid])          # sent again: our answer didn't arrive
    if db.execute("SELECT COUNT(*) FROM ConnectRequest WHERE kind='relay' AND fromTokenId=?", [token_row['id']]).fetchone()[0] >= connect.MAX_RELAYS:
        return 429, {'error': f'{connect.MAX_RELAYS} requests already wait for an answer. Withdraw one, or wait for an answer.'}
    if not db.execute(f"""INSERT OR IGNORE INTO ConnectRequest (rid, kind, challengeId, name, fromTokenId, shareCode, joining, invite, createdAt)
                          VALUES (?,'relay',?,?,?,?,1,?,{_NOW})""", [request, o['challengeId'], o['name'], token_row['id'], vault.seal(code), rid]).rowcount:
        return 400, {'error': 'You already sent that request.'}
    nudge.send(db, [o['viaFriendId']])                  # what they pressed there: the starter's Headwind fetches it from our feed now
    log.info('Challenge invitations: passing on %s\'s request to join', o['name'])
    return 200, {'ok': True}


def _declined(db, token_row, payload):
    """'decline' from the one we invited: they turned it down, or the starter did (we aren't told which)."""
    if db.execute("UPDATE ChallengeInvitation SET status='declined' WHERE kind='out' AND rid=? AND friendId=?", [payload['rid'], token_row['friendId']]).rowcount:
        db.execute("DELETE FROM ConnectRequest WHERE kind='relay' AND joining=1 AND invite=?", [payload['rid']])
    return 200, {'ok': True}


# ── Vouching for it (Alice) ──

def _vouch(db, token_row, payload):
    """'invite' from a friend in a challenge started here: kept, so that whoever comes with this rid counts as invited."""
    from services import challenges
    c, friend_id = challenges.member_by_code(db, token_row, payload.get('uid'))
    if not c:
        return 404, {'error': ('The Headwind of the friend who started the challenge does not know yet that you are in it. If you joined a short '
                               'time ago, try again in a minute.')}
    name = _name(payload.get('name'))
    if not name:
        return 400, {'error': 'No name.'}
    if not c['friendsInvite']:
        return 403, {'error': 'The friend who started the challenge does not permit other athletes to invite friends now.'}
    if ended(c):
        return 409, {'error': ENDED}
    if db.execute("SELECT COUNT(*) FROM ChallengeInvitation WHERE kind='vouched' AND status='open' AND friendId=?", [friend_id]).fetchone()[0] >= MAX_OPEN:
        return 429, {'error': f'{MAX_OPEN} of your invitations already wait for an answer. Withdraw one, or wait.'}
    if _places(db, c['id']) >= challenges.MAX_PEOPLE:
        return 409, {'error': f'The challenge is full: {challenges.MAX_PEOPLE} people are in it or have an invitation.'}
    by = db.execute('SELECT COALESCE(r.name, f.name) FROM Friend f LEFT JOIN Rider r ON r.id = f.riderId WHERE f.id=?', [friend_id]).fetchone()[0]
    if not db.execute(f"""INSERT OR IGNORE INTO ChallengeInvitation (rid, kind, challengeId, friendId, name, byName, status, createdAt)
                          VALUES (?,'vouched',?,?,?,?,'open',{_NOW})""", [payload['rid'], c['id'], friend_id, name, by]).rowcount:
        return 409, {'error': 'You already sent that invitation.'}
    log.info('Challenge invitations: %s invited someone to "%s"', by, c['name'])
    return 200, {'ok': True, 'keys': _keys(db, payload['rid'])}


def _places(db, challenge_id):
    """How many people a challenge started here has, or has room kept for: those invited from here, those in it we can't tell a code of, and
    friends' invitations not answered yet."""
    return db.execute("""SELECT (SELECT COUNT(*) FROM ChallengeInvite WHERE challengeId=?)
                              + (SELECT COUNT(*) FROM ChallengeMember WHERE challengeId=? AND tokenId IS NULL)
                              + (SELECT COUNT(*) FROM ChallengeInvitation WHERE challengeId=? AND kind='vouched' AND status='open')""",
                      [challenge_id] * 3).fetchone()[0]


def _vouched(db, rid):
    """Our own row for an invitation to a challenge the owner started here, with the challenge's uid and endDate, or None."""
    from services.whose import owner_rider_id
    return db.execute("""SELECT i.*, c.uid, c.name AS challenge, c.endDate FROM ChallengeInvitation i JOIN Challenge c ON c.id = i.challengeId
                         WHERE i.kind='vouched' AND i.rid=? AND c.mine=1 AND c.riderId=?""", [rid, owner_rider_id()]).fetchone()


def _join(db, token_row, payload):
    """'join' from someone already linked with us, whom a friend invited to a challenge started here: they count as invited by the code they
    read us with."""
    v = _vouched(db, payload['rid'])
    if not v or payload.get('uid') != v['uid'] or v['status'] == 'declined' or (v['friendId'] and v['friendId'] == token_row['friendId']):
        return 404, {'error': GONE}
    if v['status'] == 'joined':                         # sent again (our answer didn't arrive), or by someone else
        return (200, {'ok': True}) if v['tokenId'] == token_row['id'] else (404, {'error': GONE})
    if ended(v):
        return 409, {'error': ENDED}
    let_in(db, v['rid'], v['challengeId'], token_row['id'])
    db.execute("DELETE FROM ConnectRequest WHERE kind='in' AND joining=1 AND status='asked' AND invite=?", [v['rid']])
    log.info('Challenge invitations: %s joins "%s", invited by %s', v['name'], v['challenge'], v['byName'])
    return 200, {'ok': True}


def let_in(db, rid, challenge_id, token_id):
    """The one invited reads us with this code: the challenge goes to it from now on, as to anyone the starter invited. Does not commit."""
    db.execute('INSERT OR IGNORE INTO ChallengeInvite (challengeId, tokenId) VALUES (?,?)', [challenge_id, token_id])
    db.execute("UPDATE ChallengeInvitation SET status='joined', tokenId=? WHERE kind='vouched' AND rid=?", [token_id, rid])


def not_let_in(db, rid, challenge_id, token_id):
    """let_in undone: the code never reached them. Does not commit."""
    db.execute('DELETE FROM ChallengeInvite WHERE challengeId=? AND tokenId=?', [challenge_id, token_id])
    db.execute("UPDATE ChallengeInvitation SET status='open', tokenId=NULL WHERE kind='vouched' AND rid=?", [rid])


def turned_away(db, rid):
    """The starter said no to linking with the one invited. Does not commit."""
    db.execute("UPDATE ChallengeInvitation SET status='declined' WHERE kind='vouched' AND rid=?", [rid])


def store_join(db, friend_id, obj):
    """A 'challengeJoin' line from a friend's feed: someone they invited to a challenge started here says yes, and asks to link. Kept as a link
    request (connect.waiting) when it's an invitation of that friend's we have a row for. Named as the invitation was. Returns its rid, or None.
    Does not commit."""
    rid, inv, code = (obj.get(k) for k in ('rid', 'invite', 'code'))
    if not all(isinstance(x, str) for x in (rid, inv, code)) or not _RID.match(rid) or not _RID.match(inv):
        return None
    shared = feed_tokens.parse_share_code(code)
    v = _vouched(db, inv)
    if not shared or not v or v['friendId'] != friend_id or obj.get('uid') != v['uid']:
        return None
    if v['status'] != 'open' or db.execute("SELECT 1 FROM ConnectRequest WHERE kind='in' AND rid=?", [rid]).fetchone():
        return rid                                      # we have it, or have answered it
    again = db.execute("DELETE FROM ConnectRequest WHERE kind='in' AND joining=1 AND status='asked' AND invite=?", [inv]).rowcount   # they asked anew
    new = db.execute(f"""INSERT INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId, shareCode, url, joining, invite, createdAt)
                         VALUES (?,'in',?,?,?,?,?,1,?,{_NOW})""", [rid, v['challengeId'], v['name'], friend_id, vault.seal(code), shared[0], inv]).lastrowid
    if not again:
        jobs.enqueue(db, JOIN_NEWS_JOB, {'request': new}, once=False)
    return rid


def by_friends(db, c):
    """Who invited whom to a challenge started here: [{name, by, status: open, asked (they wait for our answer), joined, declined}]."""
    return [dict(r) for r in db.execute('''
        SELECT COALESCE(r.name, f.name, i.name) AS name, COALESCE(br.name, bf.name, i.byName) AS by,
               CASE WHEN i.status='open' AND EXISTS (SELECT 1 FROM ConnectRequest q WHERE q.kind='in' AND q.joining=1 AND q.status='asked' AND q.invite = i.rid)
                    THEN 'asked' ELSE i.status END AS status
        FROM ChallengeInvitation i LEFT JOIN FeedToken t ON t.id = i.tokenId LEFT JOIN Friend f ON f.id = t.friendId LEFT JOIN Rider r ON r.id = f.riderId
        LEFT JOIN Friend bf ON bf.id = i.friendId LEFT JOIN Rider br ON br.id = bf.riderId
        WHERE i.kind='vouched' AND i.challengeId=? ORDER BY i.id''', [c['id']])] if c['mine'] else []


# ── The invitation (Carol) ──

def clean(sent):
    """A line's `invite`, checked: {rid, keys}, or None."""
    if not isinstance(sent, dict) or not isinstance(sent.get('rid'), str) or not _RID.match(sent['rid']):
        return None
    return {'rid': sent['rid'], 'keys': _clean_keys(sent.get('keys'))}


def room(db, friend_id):
    """Whether we take another invitation from this friend."""
    return db.execute("SELECT COUNT(*) FROM ChallengeInvitation WHERE kind='in' AND friendId=?", [friend_id]).fetchone()[0] < MAX_HELD


def store(db, challenge_id, friend_id, sent):
    """A friend's line of a challenge we have (challenges.store_from_friend): the invitation in it (clean()), or None when they invite us no more.
    Does not commit."""
    was = [r[0] for r in db.execute("SELECT rid FROM ChallengeInvitation WHERE kind='in' AND challengeId=? AND friendId=?", [challenge_id, friend_id])]
    c = db.execute('SELECT mine, joined, viaFriendId FROM Challenge WHERE id=?', [challenge_id]).fetchone()
    if sent is None or c['mine'] or c['joined']:
        if was:
            _drop(db, 'challengeId=? AND friendId=?', [challenge_id, friend_id])
        return
    if sent['rid'] in was or (not was and not room(db, friend_id)):
        return
    others = db.execute("SELECT 1 FROM ChallengeInvitation WHERE kind='in' AND status='open' AND challengeId=? AND friendId<>?", [challenge_id, friend_id]).fetchone()
    db.execute("DELETE FROM ChallengeInvitation WHERE kind='in' AND challengeId=? AND friendId=?", [challenge_id, friend_id])
    iid = db.execute(f"""INSERT INTO ChallengeInvitation (rid, kind, challengeId, friendId, keys, status, createdAt)
                         VALUES (?,'in',?,?,?,'open',{_NOW})""", [sent['rid'], challenge_id, friend_id, json.dumps(sent['keys'])]).lastrowid
    if was:
        return
    # Turned down or left before, and another friend asks: it's an invitation again
    again = db.execute('UPDATE Challenge SET dismissed=0 WHERE id=? AND dismissed=1', [challenge_id]).rowcount
    if again or not (others or c['viaFriendId']):       # one invitation, one notification, however many invite
        jobs.enqueue(db, NEWS_JOB, {'invitation': iid, 'friend': friend_id}, once=False)


def _drop(db, where, args):
    """Invitations to us that are over, and the challenges that were here only for them. Does not commit."""
    ids = {r[0] for r in db.execute(f"SELECT challengeId FROM ChallengeInvitation WHERE kind='in' AND {where}", args)}
    db.execute(f"DELETE FROM ChallengeInvitation WHERE kind='in' AND {where}", args)
    for cid in ids:
        unwanted(db, cid)


def unwanted(db, challenge_id):
    """Drop a challenge here only because friends invited us, when none does any more; not while it says what came of our yes, until that's
    removed. Does not commit."""
    if db.execute("""SELECT 1 FROM Challenge c WHERE id=? AND mine=0 AND joined=0 AND viaFriendId IS NULL
                     AND NOT EXISTS (SELECT 1 FROM ChallengeInvitation i WHERE i.challengeId = c.id AND i.kind='in')
                     AND (dismissed=1 OR NOT EXISTS (SELECT 1 FROM ConnectRequest q WHERE q.challengeId = c.id AND q.kind='out' AND q.joining=1))""",
                  [challenge_id]).fetchone():
        db.execute('DELETE FROM ChallengeMember WHERE challengeId=?', [challenge_id])
        db.execute('DELETE FROM Challenge WHERE id=?', [challenge_id])


def _held(db, challenge_id):
    return db.execute("""SELECT i.*, COALESCE(r.name, f.name) AS by, f.name AS label, f.url, f.token FROM ChallengeInvitation i
                         JOIN Friend f ON f.id = i.friendId LEFT JOIN Rider r ON r.id = f.riderId
                         WHERE i.kind='in' AND i.status='open' AND i.challengeId=? ORDER BY i.id""", [challenge_id]).fetchall()


def _request(db, challenge_id):
    """Our own request to link with the starter, to join this challenge: {id, status: asked, declined, gone}, or None."""
    r = db.execute("SELECT id, status FROM ConnectRequest WHERE kind='out' AND joining=1 AND status<>'linked' AND challengeId=? ORDER BY id DESC",
                   [challenge_id]).fetchone()
    return dict(r) if r else None


def to_answer(db, c):
    """For the card of an invitation friends sent: {by: [names], starter (their name), linked (with the starter), invited (by the starter too),
    request (_request)}, or None for one that came from the starter only."""
    if c['mine'] or c['joined']:
        return None
    rows, request = _held(db, c['id']), _request(db, c['id'])
    if not rows and not request:
        return None
    starter = next((s for s in (_starter(db, r) for r in rows) if s), None)
    return {'by': [r['by'] for r in rows], 'starter': starter['shown'] if starter else c['creatorName'] or 'the person who started it',
            'linked': bool(starter or c['viaFriendId']), 'invited': bool(c['viaFriendId']), 'request': request}


def waiting_sql(rider):
    """The invitations the athlete hasn't answered, as one value for the notices bar (services/notices): JSON [[who invites, the challenge, its
    last day or null], ...], newest first, read with unanswered(). Not one they said yes to while its starter has yet to answer, nor one that
    can only be removed now (templates/_challenge_invites.answer_buttons). rider: SQL for the athlete's id."""
    held = "FROM ChallengeInvitation i JOIN Friend f ON f.id = i.friendId LEFT JOIN Rider r ON r.id = f.riderId " \
           "WHERE i.kind='in' AND i.status='open' AND i.challengeId = c.id"
    return f"""SELECT json_group_array(json_array(who, name, endDate)) FROM (
                   SELECT CASE WHEN c.viaFriendId IS NULL THEN (SELECT COALESCE(r.name, f.name) {held} ORDER BY i.id LIMIT 1) ELSE c.creatorName END AS who,
                          c.name, c.endDate
                   FROM Challenge c WHERE c.riderId IS {rider} AND c.mine=0 AND c.joined=0 AND c.dismissed=0
                   AND NOT EXISTS (SELECT 1 FROM ConnectRequest q WHERE q.kind='out' AND q.joining=1 AND q.status<>'linked' AND q.challengeId = c.id
                                   AND (q.status<>'gone' OR NOT EXISTS (SELECT 1 {held})))
                   ORDER BY c.id DESC)"""


def unanswered(raw):
    """[(who invites or None, the challenge)] from waiting_sql's value, those already over left out. A trail everyone in it has finished is still
    here: that takes working out its coverage, too much for every page."""
    from services import tz
    rows = json.loads(raw) if raw else []
    today = tz.today().isoformat() if any(end for *_, end in rows) else ''
    return [(who, name) for who, name, end in rows if not end or end >= today]


def by_a_friend(db, challenge_id):
    """Whether joining this challenge is accepting a friend's invitation (accept): the starter hasn't invited us."""
    c = db.execute('SELECT * FROM Challenge WHERE id=?', [challenge_id]).fetchone()
    return bool(c and not c['mine'] and not c['joined'] and not c['viaFriendId'] and to_answer(db, c))


def accept(db, challenge_id, rider_id, my_url):
    """Yes to a friend's invitation: in the challenge at once when linked with its starter, else a request to link with them goes through the
    friend who invites. my_url: the address the starter's Headwind is to reach ours on. Returns (an error text or None, a notice or None).
    Commits."""
    c = db.execute('SELECT * FROM Challenge WHERE id=? AND riderId IS ? AND mine=0 AND joined=0', [challenge_id, rider_id]).fetchone()
    rows, request = (_held(db, challenge_id), _request(db, challenge_id)) if c else ([], None)
    name = (c['creatorName'] if c else None) or 'the person who started it'
    if request and request['status'] == 'asked':
        return f'You already accepted. {name} did not answer yet.', None
    if request and request['status'] == 'declined':
        return f'{name} did not accept the link, thus you cannot join this challenge.', None
    if not rows:
        return GONE, None
    if ended(c):
        return ENDED, None
    err = None
    for r in rows:
        starter = _starter(db, r)
        if starter:
            _, err, _ = _ask(starter, {'action': 'join', 'rid': r['rid'], 'uid': c['uid']},
                             f"{starter['name']}'s Headwind is too old to accept a person that a different friend invited.")
            if not err:
                _in(db, challenge_id, starter['id'])
                from routes.friends import start_sync
                start_sync(starter['id'], starter['name'])      # their line, with who is in it and any change
                return None, f"You are now in {c['name']}."
            continue
        token, token_id = feed_tokens.create(name, connect.SHARES, pending=True)       # committed: no write lock held while theirs answers
        rid = secrets.token_hex(12)
        inviter = {'name': r['label'], 'url': r['url'], 'token': r['token']}
        _, err, _ = _ask(inviter, {'action': 'accept', 'rid': r['rid'], 'uid': c['uid'], 'request': rid, 'code': feed_tokens.share_code(my_url, token)},
                         f"{r['by']}'s Headwind is too old to send your answer to the friend who started the challenge.")
        if err:
            feed_tokens.discard(db, token_id)
            db.commit()
            continue
        db.execute("DELETE FROM ConnectRequest WHERE kind='out' AND joining=1 AND challengeId=?", [challenge_id])      # one that came to nothing
        db.execute(f"""INSERT INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId, tokenId, joining, invite, createdAt)
                       VALUES (?,'out',?,?,?,?,1,?,{_NOW})""", [rid, challenge_id, name, r['friendId'], token_id, r['rid']])
        db.commit()
        log.info('Challenge invitations: asked to link with the starter of "%s", through %s', c['name'], r['label'])
        return None, f"Headwind asked {name} to link with you, through {r['by']}. When {name} accepts, you are in {c['name']}."
    return err, None


def _in(db, challenge_id, friend_id):
    """We're in a challenge a friend invited us to, and linked with its starter, friend_id. Commits."""
    from services import challenges
    db.execute('UPDATE Challenge SET viaFriendId=? WHERE id=?', [friend_id, challenge_id])
    db.execute("DELETE FROM ChallengeInvitation WHERE kind='in' AND challengeId=?", [challenge_id])     # theirs go as our line says we're in it
    challenges.set_joined(db, challenge_id, True)


def linked(db, r, friend_id):
    """The starter said yes to our request r and is a friend now (connect.answer): we're in. Commits."""
    if db.execute('SELECT 1 FROM Challenge WHERE id=? AND mine=0 AND joined=0', [r['challengeId']]).fetchone():
        _in(db, r['challengeId'], friend_id)


def refused(db, r):
    """The starter said no to our request r: the friend who invited us hears that we aren't joining. Does not commit."""
    _tell(db, r['viaFriendId'], r['invite'])


def turn_down(db, challenge_id):
    """No to the invitations friends sent to a challenge, or our yes to one taken back with it. Does not commit."""
    for q in db.execute("SELECT * FROM ConnectRequest WHERE kind='out' AND joining=1 AND status='asked' AND challengeId=?", [challenge_id]).fetchall():
        feed_tokens.discard(db, q['tokenId'])
    db.execute("DELETE FROM ConnectRequest WHERE kind='out' AND joining=1 AND status<>'linked' AND challengeId=?", [challenge_id])
    for r in _held(db, challenge_id):
        db.execute("UPDATE ChallengeInvitation SET status='declined' WHERE id=?", [r['id']])
        _tell(db, r['friendId'], r['rid'])
    unwanted(db, challenge_id)


def _tell(db, friend_id, rid):
    if friend_id:
        jobs.enqueue(db, DECLINE_JOB, {'friend': friend_id, 'rid': rid}, once=False)


@jobs.handler(DECLINE_JOB, quick=True)
def _decline_job(job):
    """Best effort: an invitation whose no never arrives stays until it's taken back."""
    from database import get_db
    f = get_db().execute('SELECT * FROM Friend WHERE id=?', [job['args']['friend']]).fetchone()
    if f:
        _, err, _ = _ask(f, {'action': 'decline', 'rid': job['args']['rid']}, 'an older Headwind', timeout=10)
        if err:
            log.info('Challenge invitations: could not tell %s: %s', f['name'], err)


# ── Notifications, from the worker ──

@jobs.handler(NEWS_JOB, quick=True)
def _news_job(job):
    """A friend invites us: who, to what, who started it, and that accepting links with them when we aren't linked."""
    from database import get_db
    from services import features, goal_news
    db = get_db()
    r = db.execute("SELECT * FROM ChallengeInvitation WHERE id=? AND kind='in' AND status='open'", [job['args']['invitation']]).fetchone()
    c = db.execute('SELECT * FROM Challenge WHERE id=? AND joined=0 AND dismissed=0', [r['challengeId']]).fetchone() if r else None
    if not c or 'challenges' in features.off(c['riderId']):
        return
    if db.execute("SELECT COUNT(*) FROM Job WHERE kind=? AND json_extract(args, '$.friend')=? AND id<=? AND datetime(createdAt) > datetime('now', '-1 day')",
                  [NEWS_JOB, job['args']['friend'], job['id']]).fetchone()[0] > NEWS_A_DAY:
        return
    a = to_answer(db, c)
    if not a or not a['by']:
        return
    goal_news._send(f"{_and(a['by'])} invites you to {c['name']}", f"{a['starter']} started it." if a['linked'] else
                    f"{a['starter']} started it, and you are not linked with them. If you accept, Headwind also asks {a['starter']} to link with "
                    'you. The link shares your activities and segments with each other.', '/challenges', c['riderId'], 'challenge')


@jobs.handler(JOIN_NEWS_JOB, quick=True)
def _join_news_job(job):
    """Someone a friend invited to our challenge waits for us to link with them."""
    from database import get_db
    from services import features, goal_news
    db = get_db()
    r = next((r for r in connect.waiting(db) if r['id'] == job['args']['request']), None)
    c = db.execute('SELECT riderId FROM Challenge WHERE id=?', [r['challengeId']]).fetchone() if r else None
    if c and 'challenges' not in features.off(c['riderId']):
        goal_news._send(f"{r['name']} wants to join {r['challenge']}", f"{r['via'] or 'A friend'} invited them. You are not linked. If you "
                                                                            'accept, Headwind links your two Headwinds, and this shares your '
                                                                            'activities and segments with each other.', '/challenges', c['riderId'], 'challenge')


# ── Between Headwinds ──

def receive(db, token_row, payload):
    """POST /api/challenge-invite, from the friend who reads us with this token. Returns (HTTP status, JSON). Commits."""
    if payload.get('action') == 'check':
        return 200, {'ok': True}
    act = {'invite': _vouch, 'join': _join, 'accept': _accept, 'decline': _declined}.get(str(payload.get('action')))
    if not act:
        return 400, {'error': 'Unknown action.'}
    if not isinstance(payload.get('rid'), str) or not _RID.match(payload['rid']):
        return 400, {'error': 'No invitation id.'}
    if not token_row['shareActivities'] or token_row['paused']:
        return 403, {'error': 'Your code there does not share activities now, thus it has no challenges.'}
    out = act(db, token_row, payload)
    db.commit()
    return out


def line_invite(db, c, token_id):
    """`invite` for our line of a friend's challenge as read with this code: {rid, keys} when we invited the friend who holds it, else None."""
    r = db.execute(f"""SELECT i.rid, i.keys FROM ChallengeInvitation i JOIN FeedToken t ON t.friendId = i.friendId JOIN Challenge c ON c.id = i.challengeId
                       WHERE i.kind='out' AND i.status='open' AND i.challengeId=? AND t.id=? AND c.joined=1 AND {_IN_IT}""", [c['id'], token_id]).fetchone()
    return {'rid': r['rid'], 'keys': json.loads(r['keys'] or '[]')} if r else None


def feed_lines(db, token_id):
    """The lines for our feed as read with one friend's code. For the one who started a challenge the owner here is in, once we know the code is
    theirs: the invitations out from here, 'challengeInvites' {rids}, and each yes from someone not linked with them, 'challengeJoin' {rid, invite,
    uid, code}. For the one who said yes: the requests we still pass on, 'joinRequests' {rids}. An older Headwind ignores all three."""
    from services.whose import owner_rider_id
    out, owner = [], owner_rider_id()
    joins = db.execute(f"""SELECT q.rid, q.invite, q.shareCode, c.uid FROM ConnectRequest q JOIN Challenge c ON c.id = q.challengeId
                           JOIN FeedToken t ON t.friendId = c.viaFriendId
                           WHERE q.kind='relay' AND q.joining=1 AND c.mine=0 AND c.riderId=? AND t.id=? AND {_IN_IT} ORDER BY q.id""", [owner, token_id]).fetchall()
    if joins or db.execute("""SELECT 1 FROM Challenge c JOIN FeedToken t ON t.friendId = c.viaFriendId
                              WHERE c.mine=0 AND c.joined=1 AND c.riderId=? AND t.id=?""", [owner, token_id]).fetchone():
        rids = {r[0] for r in db.execute("""SELECT i.rid FROM ChallengeInvitation i JOIN Challenge c ON c.id = i.challengeId
                                            JOIN FeedToken t ON t.friendId = c.viaFriendId
                                            WHERE i.kind='out' AND i.status IN ('unsent', 'open') AND c.riderId=? AND t.id=?""", [owner, token_id])}
        out.append({'type': 'challengeInvites', 'rids': sorted(rids | {q['invite'] for q in joins})})
        out += [{'type': 'challengeJoin', 'rid': q['rid'], 'invite': q['invite'], 'uid': q['uid'], 'code': q['shareCode']} for q in joins if q['shareCode']]
    passing = [r[0] for r in db.execute(f"""SELECT q.rid FROM ConnectRequest q JOIN Challenge c ON c.id = q.challengeId
                                            WHERE q.kind='relay' AND q.joining=1 AND q.fromTokenId=? AND {_IN_IT}""", [token_id])]
    if passing:
        out.append({'type': 'joinRequests', 'rids': passing})
    return out


def listed(obj):
    """The rids a 'challengeInvites' or 'joinRequests' line lists."""
    rids = obj.get('rids')
    return {r for r in rids[:500] if isinstance(r, str) and _RID.match(r)} if isinstance(rids, list) else set()


def forget_missing(db, friend_id, invites, passing, began):
    """After a complete sync that began at `began` (UTC, to the millisecond), and after challenges.forget_missing and connect.forget_missing: an
    invitation this friend made to a challenge started here that they no longer list (invites: rids, None when their feed doesn't say) was taken
    back; and a request of ours they no longer pass on (passing: rids) comes to nothing. One made since the sync began may have missed it. Does
    not commit."""
    if invites is not None:
        marks = ','.join('?' * len(invites))
        db.execute(f"""DELETE FROM ChallengeInvitation WHERE kind='vouched' AND status='open' AND friendId=? AND createdAt < ? AND rid NOT IN ({marks})
                       AND {_NOT_ASKED}""", [friend_id, began, *invites])
    marks = ','.join('?' * len(passing))
    for q in db.execute(f"""SELECT id, tokenId FROM ConnectRequest WHERE kind='out' AND joining=1 AND status='asked' AND viaFriendId=? AND createdAt < ?
                            AND rid NOT IN ({marks})""", [friend_id, began, *passing]).fetchall():
        feed_tokens.discard(db, q['tokenId'])
        db.execute(f"UPDATE ConnectRequest SET status='gone', answeredAt={_NOW} WHERE id=?", [q['id']])


# ── Tidying ──

_NOT_ASKED = ("NOT EXISTS (SELECT 1 FROM ConnectRequest q WHERE q.kind='in' AND q.joining=1 AND q.status='asked' AND q.invite = ChallengeInvitation.rid)")


def drop_request(db, challenge_id):
    """The starter has invited us themselves meanwhile, so our request to link through a friend isn't needed. Does not commit."""
    for q in db.execute("SELECT id, tokenId, status FROM ConnectRequest WHERE kind='out' AND joining=1 AND status<>'linked' AND challengeId=?",
                        [challenge_id]).fetchall():
        if q['status'] == 'asked':
            feed_tokens.discard(db, q['tokenId'])
        db.execute('DELETE FROM ConnectRequest WHERE id=?', [q['id']])


def adoptable(db, challenge_id, friend_id):
    """Whether a friend's line may say they started a challenge we only have through friends' invitations: not when those prove another did."""
    proven = {s['id'] for s in (_starter(db, r) for r in _held(db, challenge_id)) if s}
    return not proven or friend_id in proven


def unlisted(db, friend_id, seen):
    """After a complete sync, before the challenges it lacks are dropped: this friend's invitations to those are over. One the starter took
    back that another friend sent too is that friend's from now on. Does not commit."""
    marks = ','.join('?' * len(seen)) or "''"
    _drop(db, f'friendId=? AND challengeId IN (SELECT id FROM Challenge WHERE uid NOT IN ({marks}))', [friend_id, *seen])
    _orphan(db, f'viaFriendId=? AND uid NOT IN ({marks})', [friend_id, *seen])


def _orphan(db, where, args):
    db.execute(f"""UPDATE Challenge SET viaFriendId=NULL WHERE mine=0 AND joined=0 AND {where}
                   AND EXISTS (SELECT 1 FROM ChallengeInvitation i WHERE i.challengeId = Challenge.id AND i.kind='in' AND i.status='open')""", args)


def forget_friend(db, friend_id):
    """A friend removed, before their challenges go (challenges.forget_friend). Does not commit."""
    _drop(db, 'friendId=?', [friend_id])
    db.execute(f"DELETE FROM ChallengeInvitation WHERE friendId=? AND (kind<>'vouched' OR (status='open' AND {_NOT_ASKED}))", [friend_id])
    db.execute('UPDATE ChallengeInvitation SET friendId=NULL WHERE friendId=?', [friend_id])       # vouched: who invited those who are in it, or wait
    _orphan(db, 'viaFriendId=?', [friend_id])


def settle(db):
    """The invitations nothing stands behind any more. Does not commit."""
    db.execute('DELETE FROM ChallengeInvitation WHERE challengeId NOT IN (SELECT id FROM Challenge)')
    # Ours to friends: we've left, the starter has gone, or they're in it
    db.execute(f"""DELETE FROM ChallengeInvitation WHERE kind='out' AND (EXISTS (SELECT 1 FROM ChallengeMember m WHERE m.challengeId = ChallengeInvitation.challengeId
                   AND m.friendId = ChallengeInvitation.friendId) OR NOT EXISTS (SELECT 1 FROM Challenge c WHERE c.id = ChallengeInvitation.challengeId
                   AND c.mine=0 AND c.joined=1 AND {_IN_IT}))""")
    db.execute(f"""DELETE FROM ConnectRequest WHERE kind='relay' AND joining=1 AND (EXISTS (SELECT 1 FROM ChallengeMember m JOIN FeedToken t ON t.friendId = m.friendId
                   WHERE m.challengeId = ConnectRequest.challengeId AND t.id = ConnectRequest.fromTokenId)
                   OR NOT EXISTS (SELECT 1 FROM Challenge c WHERE c.id = ConnectRequest.challengeId AND {_IN_IT}))""")
    # Friends' to challenges started here: they've left
    db.execute(f"""DELETE FROM ChallengeInvitation WHERE kind='vouched' AND status='open' AND {_NOT_ASKED} AND NOT EXISTS
                   (SELECT 1 FROM ChallengeMember m WHERE m.challengeId = ChallengeInvitation.challengeId AND m.friendId = ChallengeInvitation.friendId)""")
