"""Feed tokens for friends' instances: one per friend, revocable on its own, each sharing a chosen subset.

A token is shown once when it's made and stored only as a SHA-256 hash (as phone tokens are, services/device_auth.py). Each one
says what it may read: activities, segments, foods, and an optional date window (inclusive, on the activity's local start date); and whether
it's told the owner is out now, with the live tracking link they're sharing (shareOutNow, database step 34, off until ticked); and whether it
gets the photos on the activities it can see (sharePhotos, database step 56, off until ticked: services/friend_photos.py). Whose
activities is always the owner's: each Headwind is one person's. The single shared token from before (Settings.feedToken) becomes one row
that shares everything, so friends already linked keep syncing until it's revoked.

A paused token (FeedToken.paused, database step 28) reads nothing, but still answers, so the friend's Headwind keeps what it has and syncs
quietly: one that a phone made, when that phone is revoked (phone_revoked), and one that didn't share the owner when a token stopped choosing whose activities it shares (it shared only another athlete who lived
here, or nobody). The owner can share their own with it (resume) or revoke it. FeedTokenRider, which held the choice, is no longer read or
written; it stays for an older Headwind after a downgrade.

A friend is given a share code: our address and an invite in one string, to paste, or as a QR code for their
phone app or the web to scan. The invite works once, for 15 minutes, and their Headwind exchanges it for the token (services/friend_codes.py). A code can
also hold the token itself, as an older Headwind makes them and as challenges pass them between Headwinds: that one is as secret as the token.

A token can be pending (services/connect.py): made for someone asked to link through a challenge, its code sent on through the friend who
started it. It never reads anything: the only thing it opens is the answer (lookup_pending), and a yes gets a new token.

Which friend holds a code (FeedToken.friendId, database step 52): a code is one we gave out, a Friend is one we follow, and nothing the owner
types ties the two, so the Headwinds work it out. The feed's meta line carries `links`, a key (link_key) for each friend's code its Headwind holds,
made from that code's hash and the hash of the code the feed is read with. We keep the hash of every code we gave, so when we sync a friend and
one of ours matches, they hold it (tie). It's what a challenge's inviteKey does (services/challenges.invite_key), without the challenge. A key
tells anyone who hasn't given out that code nothing, and differs for each reader, so two friends can't compare theirs. Once their code is tied,
a reader is sent only their own. services/nudge.py uses it both ways: whose Headwind to tell, and who is telling us.
"""
import base64
import hashlib
import json
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone

from database import get_db, query_db
from services import vault

PREFIX = 'hwf_'
CODE_PREFIX = 'hwfc_'
INVITE_PREFIX = 'hwfi_'
LEGACY_NAME = 'Shared token (everyone, from before per-friend tokens)'

def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_of(token):
    """How a token is kept (FeedToken.tokenHash): a challenge member's key is made from it (services/challenges.invite_key)."""
    return _hash(token)


def ensure_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS FeedToken (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT NOT NULL,
            tokenHash     TEXT NOT NULL UNIQUE,
            shareActivities    INTEGER DEFAULT 1,
            shareSegments INTEGER DEFAULT 1,
            shareFoods    INTEGER DEFAULT 1,
            sinceDate     TEXT,
            untilDate     TEXT,
            createdAt     TEXT DEFAULT (datetime('now')),
            lastUsedAt    TEXT,
            revokedAt     TEXT,
            pending       INTEGER NOT NULL DEFAULT 0,    -- 1: made for a link request not answered yet (services/connect.py); reads nothing
            paused        INTEGER NOT NULL DEFAULT 0,    -- 1: shares nothing, but answers (database step 28): see the docstring
            shareOutNow   INTEGER NOT NULL DEFAULT 0,    -- 1: told the owner is out now, with their live link (database step 34)
            friendId      INTEGER,                       -- the Friend who holds it, once their feed has shown it (tie; database step 52)
            sharePhotos   INTEGER NOT NULL DEFAULT 0,    -- 1: the photos on the activities it can see (database step 56)
            inviteHash      TEXT,                        -- the one-time code it's given by (services/friend_codes.py, database step 57), as a hash;
            inviteExpiresAt REAL,                        -- when that code runs out, epoch seconds;
            inviteUsedAt    REAL,                        -- when it was exchanged for the token
            deviceId        INTEGER,                     -- the phone that made it (database step 84), NULL for the web
            pausedBy        TEXT                         -- 'phone': paused when that phone was revoked
        )
    ''')
    if not vault.present(db, 'Settings', ['feedToken']):       # dropped once moved (database._drop_dead_secrets)
        return
    row = db.execute('SELECT feedToken FROM Settings WHERE id=1').fetchone()
    if row and row[0]:
        db.execute('INSERT OR IGNORE INTO FeedToken (name, tokenHash) VALUES (?, ?)', [LEGACY_NAME, _hash(str(row[0]))])
        db.execute('UPDATE Settings SET feedToken=NULL WHERE id=1')


def _date(value):
    """'YYYY-MM-DD' or None; anything else is dropped."""
    value = (value or '').strip()
    try:
        return datetime.strptime(value, '%Y-%m-%d').strftime('%Y-%m-%d') if value else None
    except ValueError:
        return None


def _scope(form):
    since, until = _date(form.get('sinceDate')), _date(form.get('untilDate'))
    if since and until and since > until:
        since, until = until, since
    return [1 if form.get(k) else 0 for k in ('shareActivities', 'shareSegments', 'shareFoods')] + [since, until, 1 if form.get('shareOutNow') else 0,
                                                                                                 1 if form.get('sharePhotos') else 0]


def create(name, form, pending=False, commit=True):
    """A new token and its id. pending: one for a link request (services/connect.py), which reads nothing."""
    token = PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    cur = db.execute('INSERT INTO FeedToken (name, tokenHash, shareActivities, shareSegments, shareFoods, sinceDate, untilDate, shareOutNow, '
                     'sharePhotos, pending) VALUES (?,?,?,?,?,?,?,?,?,?)', [(name or 'Friend').strip()[:60] or 'Friend', _hash(token)] + _scope(form) + [1 if pending else 0])
    if commit:
        db.commit()
    return token, cur.lastrowid


def discard(db, token_id, unused=False):
    """A pending token whose request was withdrawn or turned down, or (unused) one made for a link that never reached the other side and was
    never read with: gone, as nothing was read with it. Does not commit."""
    keep = 'lastUsedAt IS NULL' if unused else 'pending=1'
    db.execute(f'DELETE FROM FeedToken WHERE id=? AND {keep}', [token_id])


def update(token_id, form):
    db = get_db()
    db.execute('UPDATE FeedToken SET shareActivities=?, shareSegments=?, shareFoods=?, sinceDate=?, untilDate=?, shareOutNow=?, sharePhotos=? WHERE id=?',
               _scope(form) + [token_id])
    db.commit()


def resume(token_id):
    """A paused token shares the owner from now on, with what it was set to share: the owner said so on the Friends page."""
    db = get_db()
    db.execute('UPDATE FeedToken SET paused=0, pausedBy=NULL, deviceId=NULL WHERE id=? AND revokedAt IS NULL', [token_id])
    db.commit()


def phone_revoked(db, device_id, pause=True):
    """A phone was revoked, perhaps because someone else has it: the codes that it made and nobody read with yet end, and the others are paused until the
    owner says on the Friends page that they are for a friend. pause: not for a phone that only was not used for a long time. Does not commit. Returns how many were paused."""
    mine = 'revokedAt IS NULL AND deviceId IN (SELECT id FROM DeviceToken WHERE id=? OR parentId=?)'
    db.execute(f"UPDATE FeedToken SET revokedAt=datetime('now') WHERE lastUsedAt IS NULL AND {mine}", [device_id, device_id])
    return 0 if not pause else db.execute(f"UPDATE FeedToken SET paused=1, pausedBy='phone' WHERE paused=0 AND {mine}", [device_id, device_id]).rowcount


def revoke(token_id):
    db = get_db()
    db.execute("UPDATE FeedToken SET revokedAt=datetime('now') WHERE id=? AND revokedAt IS NULL", [token_id])
    db.commit()


def tokens():
    """Every token, the revoked ones last."""
    return [dict(r) for r in query_db(
        'SELECT id, name, shareActivities, shareSegments, shareFoods, sinceDate, untilDate, shareOutNow, sharePhotos, createdAt, lastUsedAt, revokedAt, '
        'pending, paused, pausedBy, inviteHash, inviteExpiresAt, inviteUsedAt FROM FeedToken ORDER BY revokedAt IS NOT NULL, id DESC')]


def lookup(token):
    """The un-revoked FeedToken row for this token, or None; a pending one (services/connect.py) is None too. A paused one is returned: the
    caller shares nothing with it. Records last use (at most every five minutes)."""
    if not token:
        return None
    row = query_db('SELECT * FROM FeedToken WHERE tokenHash=? AND revokedAt IS NULL AND pending=0', [_hash(token)], one=True)
    if not row:
        return None
    last = row['lastUsedAt']
    if not last or datetime.now(timezone.utc).replace(tzinfo=None) - datetime.strptime(last, '%Y-%m-%d %H:%M:%S') > timedelta(minutes=5):
        db = get_db()
        db.execute("UPDATE FeedToken SET lastUsedAt=datetime('now') WHERE id=?", [row['id']])
        db.commit()
    return row


def lookup_pending(token):
    """The pending, un-revoked FeedToken row for this token (a link request's), or None."""
    if not token:
        return None
    return query_db('SELECT * FROM FeedToken WHERE tokenHash=? AND revokedAt IS NULL AND pending=1', [_hash(token)], one=True)


def link_key(held_hash, reader_hash):
    """The feed's proof that its Headwind holds a code, by the hashes of that code and of the one the feed is read with."""
    return hashlib.sha256(f'link:{held_hash}:{reader_hash}'.encode()).hexdigest()


MAX_LINKS = 200


def links(db, token_row):
    """The meta line's `links` for a feed read with this token: a key for the code of the friend it's tied to, or for every friend's until it is."""
    held = db.execute('SELECT id, token FROM Friend').fetchall()
    mine = [f for f in held if f['id'] == token_row['friendId']] or held
    return [link_key(_hash(f['token']), token_row['tokenHash']) for f in mine if f['token']][:MAX_LINKS]


def tie(db, friend, sent):
    """A friend's feed said which codes they hold (`links`): the ones of ours are theirs. Does not commit."""
    if not isinstance(sent, list) or not friend['token']:
        return
    keys, reader = {k for k in sent[:MAX_LINKS] if isinstance(k, str)}, _hash(friend['token'])
    for t in db.execute('SELECT id, tokenHash, friendId FROM FeedToken WHERE revokedAt IS NULL AND pending=0').fetchall():
        if t['friendId'] != friend['id'] and link_key(t['tokenHash'], reader) in keys:
            belongs_to(db, t['id'], friend['id'])


def belongs_to(db, token_id, friend_id):
    """This code is held by this friend. Does not commit."""
    db.execute('UPDATE FeedToken SET friendId=? WHERE id=?', [friend_id, token_id])


def forget_friend(db, friend_id):
    """A friend removed: their code stays, tied to nobody. Does not commit."""
    db.execute('UPDATE FeedToken SET friendId=NULL WHERE friendId=?', [friend_id])


def share_code(url, token):
    """`hwfc_` and the base64url of {"u": address, "t": token}, unpadded: one string to paste, short enough for a QR code."""
    return _code(url, 't', token)


def invite_code(url, invite):
    """A share code that holds a one-time invite instead ("i", services/friend_codes.py). An older Headwind finds no token in it and says it
    isn't a friend code, so it never takes the invite for a token."""
    return _code(url, 'i', invite)


def _code(url, key, value):
    raw = json.dumps({'u': url.rstrip('/'), key: value}, separators=(',', ':')).encode()
    return CODE_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def share_link(code):
    """What the QR code for a friend holds: the code alone. In a headwind://friend link, as before, a camera would hand it to whatever app on the
    friend's phone opens those links; the Headwind apps and the web scan the code itself (read_code still takes the link)."""
    return code


def parse_share_code(text):
    """(address, token) from a share code that holds a token, or its headwind://friend link, or None if it isn't one."""
    found = read_code(text)
    return found[:2] if found and found[1] else None


def read_code(text):
    """(address, token, None) or (address, None, invite) from a share code or its headwind://friend link, or None if it isn't one."""
    text = (text or '').strip()
    if len(text) > 4000:
        return None
    if text.lower().startswith('headwind://'):
        link = urllib.parse.urlparse(text)
        if link.netloc.lower() != 'friend':
            return None
        text = (urllib.parse.parse_qs(link.query).get('c') or [''])[0].strip()
    if not text.startswith(CODE_PREFIX):
        return None
    body = text[len(CODE_PREFIX):]
    try:
        data = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
    except ValueError:                  # bad base64 (binascii.Error), bytes that aren't UTF-8, or not JSON
        return None
    if not isinstance(data, dict):
        return None
    url, token, invite = data.get('u'), data.get('t'), data.get('i')
    if isinstance(token, str) and token.startswith(PREFIX):
        invite = None
    elif isinstance(invite, str) and invite.startswith(INVITE_PREFIX):
        token = None
    else:
        return None
    if not isinstance(url, str):
        return None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return None
    return url.rstrip('/'), token, invite
