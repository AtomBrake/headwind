"""One-time friend codes: what a share code (services/feed_tokens.share_code) holds is an invite, good for one use and TTL seconds, not the
feed token itself, so a photo or screenshot of the QR code opens nothing afterwards.

The maker's side. A code is a FeedToken row that is still pending (it reads nothing), with the invite's hash (inviteHash, database step 57), when
it runs out (inviteExpiresAt) and when it was used (inviteUsedAt). The token's own hash is a made-up one until the friend's Headwind comes for
the real token, POST /api/friend-code {invite, claim} (routes/friends.friend_code, redeem). A code that ran out or got lost is replaced on the
same row (renew), so the name and what it shares stay. For a friend whose Headwind is too old to exchange a code, the owner can ask for the
address and a token instead (plain_token): only ever by pressing a button that says so.

A reply that gets lost. The friend's Headwind sends a claim with the invite: a secret of its own, the same each time for the same code (claim).
The token is worked out from the two (_mint), so asking again with both gives the same token, for RETRY_S after the first time, and nothing has
to be kept in the clear on either side. Anyone else with the invite has another claim, and is refused as for a code that never was. The claim is
bound to the address the code names, so a code made up with someone else's invite in it can't collect it.

Wrong, used, expired and revoked codes all get one answer (REFUSED). With "check": true nothing is used up: it says who the code connects to, for
the form that asks what to call them.

A share code with a real token in it still works, as an older Headwind makes them. The codes that challenges pass between Headwinds
(services/connect.py, services/challenge_invites.py) stay as they are, with a token: nobody sees or photographs one, they wait up to 30 days for
a person's yes, the pending token in them is what the answer is authenticated with, and an older Headwind on the way would refuse another kind."""
import base64
import hashlib
import hmac
import logging
import re
import secrets
import time

from services import feed_tokens, vault

log = logging.getLogger(__name__)

TTL = 15 * 60                       # seconds a code can be used in
RETRY_S = 24 * 3600                 # seconds after its use the same Headwind can ask again, its reply having been lost
PATH = '/api/friend-code'
_CLAIM = re.compile(r'^[A-Za-z0-9_-]{32,128}$')

REFUSED = 'That code does not work. It is wrong, already used, or expired. A code works one time, for 15 minutes. Ask for a new code.'
NEVER_USED = 'lastUsedAt IS NULL AND revokedAt IS NULL AND inviteHash IS NOT NULL'      # a code that can be replaced: nothing has been read with it


# ── Making them ───────────────────────────────────────────────────────

def _invite():
    """A new invite, and the values of (inviteHash, inviteExpiresAt)."""
    invite = feed_tokens.INVITE_PREFIX + secrets.token_urlsafe(32)
    return invite, [feed_tokens.hash_of(invite), time.time() + TTL]


def _nobodys():
    """A tokenHash no token has."""
    return feed_tokens.hash_of(secrets.token_urlsafe(32))


def create(db, name, form, device_id=None):
    """A code for a new friend: (the invite, the FeedToken's id). device_id: the phone that made it, if one did. Commits."""
    _, token_id = feed_tokens.create(name, form, pending=True, commit=False)
    invite, values = _invite()
    db.execute('UPDATE FeedToken SET inviteHash=?, inviteExpiresAt=?, deviceId=? WHERE id=?', [*values, device_id, token_id])
    db.commit()
    return invite, token_id


def renew(db, token_id, device_id=None):
    """A new invite for a code nothing has been read with, the one before ending there and then; None when it isn't one. Commits."""
    invite, values = _invite()
    done = db.execute(f'UPDATE FeedToken SET inviteHash=?, inviteExpiresAt=?, inviteUsedAt=NULL, tokenHash=?, pending=1, deviceId=? WHERE id=? AND {NEVER_USED}',
                      [*values, _nobodys(), device_id, token_id]).rowcount
    db.commit()
    return invite if done else None


def plain_token(db, token_id):
    """The real token, live at once, for a friend whose Headwind can't exchange a code: the code ends. None when it isn't one nothing has been
    read with. Commits."""
    token = feed_tokens.PREFIX + secrets.token_urlsafe(32)
    done = db.execute(f'UPDATE FeedToken SET tokenHash=?, pending=0, inviteHash=NULL, inviteExpiresAt=NULL, inviteUsedAt=NULL WHERE id=? AND {NEVER_USED}',
                      [feed_tokens.hash_of(token), token_id]).rowcount
    db.commit()
    return token if done else None


def state(row, now=None):
    """How a FeedToken's code stands: 'waiting', 'expired', 'taken' (exchanged, and nothing read yet), or None when there's nothing to say."""
    if not row['inviteHash'] or row['lastUsedAt'] or row['revokedAt']:
        return None
    if row['inviteUsedAt']:
        return 'taken'
    return 'waiting' if (time.time() if now is None else now) < row['inviteExpiresAt'] else 'expired'


# ── Exchanging one: the maker's side ──────────────────────────────────

def _mint(invite, claim):
    """The feed token for an invite and the claim it was exchanged with."""
    raw = hmac.new(claim.encode(), b'feed-token:' + invite.encode(), hashlib.sha256).digest()
    return feed_tokens.PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def redeem(db, invite, claim, check=False, now=None):
    """The feed token for this invite, or None whatever is wrong with it. check: '' for one that could be exchanged, which isn't used up.
    Of two at once, the first to write has it. Commits."""
    now = time.time() if now is None else now
    if not isinstance(invite, str) or not isinstance(claim, str) or not _CLAIM.match(claim) or len(invite) > 200:
        return None
    key, token = feed_tokens.hash_of(invite), _mint(invite, claim)
    find = 'SELECT * FROM FeedToken WHERE inviteHash=? AND revokedAt IS NULL'
    row = db.execute(find, [key]).fetchone()
    if row and not row['inviteUsedAt']:
        if now >= row['inviteExpiresAt']:
            return None
        if check:
            return ''
        done = db.execute('UPDATE FeedToken SET tokenHash=?, pending=0, inviteUsedAt=? WHERE inviteHash=? AND inviteUsedAt IS NULL AND revokedAt IS NULL',
                          [feed_tokens.hash_of(token), now, key]).rowcount
        db.commit()
        if done:
            log.info('Friends: the code for "%s" was used', row['name'])
            return token
        row = db.execute(find, [key]).fetchone()            # someone was first: the same Headwind, or another
    if not row or not row['inviteUsedAt'] or now >= row['inviteUsedAt'] + RETRY_S:
        return None
    if not hmac.compare_digest(row['tokenHash'], feed_tokens.hash_of(token)):
        return None
    return '' if check else token


# ── Exchanging one: the friend's side ─────────────────────────────────

def claim(url, invite):
    """This Headwind's secret for a code: the same whenever it's asked, and nobody else can work it out."""
    return vault.derive('friend-code', f'{url}\n{invite}')


def token_for(url, invite):
    """The token this Headwind gets, or got, for a code: to know a friend added with it already."""
    return _mint(invite, claim(url, invite))


def ask(url, invite, check=False):
    """Exchange a code with the Headwind that made it: (its answer, None) or (None, why not, fit to show). The answer has `riders`, and `token`
    unless check. Asked twice when no answer comes: the claim makes that safe."""
    from services.peer_http import post_peer
    payload = {'invite': invite, 'claim': claim(url, invite)}
    if check:
        payload['check'] = True
    for last in (False, True):
        try:
            status, answer = post_peer(url + PATH, {'User-Agent': 'Headwind/1.0'}, payload, timeout=10)
            break
        except ValueError as e:                              # not an http(s) address
            return None, str(e)
        except Exception:
            log.warning('Friends: %s did not answer about a code', url, exc_info=True)
            if last:
                return None, (f'Their Headwind at {url} did not reply. Try the same code again. If the code was used now, it still works from '
                              'this Headwind.')
    if status == 200:
        token, riders = answer.get('token'), answer.get('riders')
        if isinstance(riders, list) and (check or (isinstance(token, str) and token.startswith(feed_tokens.PREFIX))):
            answer['riders'] = [r for r in riders if isinstance(r, dict) and isinstance(r.get('name'), str)]
            return answer, None
        return None, 'That address replied, but it is not a Headwind. Ask for a new code.'
    if answer.get('feature_off'):
        return None, 'Friends is set to off on their Headwind.'
    if status == 403:
        return None, REFUSED
    if status == 429:
        return None, 'Their Headwind got too many tries. Wait a minute, then try the same code again.'
    if status == 404:
        return None, ('The Headwind at that address is an older version, and cannot use one-time codes. Ask your friend to update it, and then '
                      'to give you a new code.')
    return None, f'Their Headwind replied with an error (HTTP {status}). Try the same code again later.'
