"""Feed tokens for friends' instances: one per friend, revocable on its own, each sharing a chosen subset.

A token is shown once when it's made and stored only as a SHA-256 hash (as phone tokens are, services/device_auth.py). Each one
says what it may read: activities, segments, foods, and an optional date window (inclusive, on the activity's local start date); and whether
it's told the owner is out now, with the live tracking link they're sharing (shareOutNow, database step 34, off until ticked). Whose
activities is always the owner's: each Headwind is one person's. The single shared token from before (Settings.feedToken) becomes one row
that shares everything, so friends already linked keep syncing until it's revoked.

A paused token (FeedToken.paused, database step 28) reads nothing, but still answers, so the friend's Headwind keeps what it has and syncs
quietly: one that didn't share the owner when a token stopped choosing whose activities it shares (it shared only another athlete who lived
here, or nobody). The owner can share their own with it (resume) or revoke it. FeedTokenRider, which held the choice, is no longer read or
written; it stays for an older Headwind after a downgrade.

A new token is also given as a share code: our address and the token in one string, for the friend to paste, or as a
headwind://friend link in a QR code for their phone app to open. The code is as secret as the token in it.

A token can be pending (services/connect.py): made for someone asked to link through a challenge, its code sent on through the friend who
started it. It reads nothing until they say yes (activate); until then the only thing it opens is the answer (lookup_pending).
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
LINK_PREFIX = 'headwind://friend?c='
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
            shareOutNow   INTEGER NOT NULL DEFAULT 0     -- 1: told the owner is out now, with their live link (database step 34)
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
    return [1 if form.get(k) else 0 for k in ('shareActivities', 'shareSegments', 'shareFoods')] + [since, until, 1 if form.get('shareOutNow') else 0]


def create(name, form, pending=False, commit=True):
    """A new token and its id. pending: one for a link request (services/connect.py), which reads nothing until activate()."""
    token = PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    cur = db.execute('INSERT INTO FeedToken (name, tokenHash, shareActivities, shareSegments, shareFoods, sinceDate, untilDate, shareOutNow, '
                     'pending) VALUES (?,?,?,?,?,?,?,?,?)', [(name or 'Friend').strip()[:60] or 'Friend', _hash(token)] + _scope(form) + [1 if pending else 0])
    if commit:
        db.commit()
    return token, cur.lastrowid


def activate(db, token_id):
    """A pending token whose link request was accepted: it reads what it shares from now on. Does not commit."""
    db.execute('UPDATE FeedToken SET pending=0 WHERE id=?', [token_id])


def discard(db, token_id, unused=False):
    """A pending token whose request was withdrawn or turned down, or (unused) one made for a link that never reached the other side and was
    never read with: gone, as nothing was read with it. Does not commit."""
    keep = 'lastUsedAt IS NULL' if unused else 'pending=1'
    db.execute(f'DELETE FROM FeedToken WHERE id=? AND {keep}', [token_id])


def update(token_id, form):
    db = get_db()
    db.execute('UPDATE FeedToken SET shareActivities=?, shareSegments=?, shareFoods=?, sinceDate=?, untilDate=?, shareOutNow=? WHERE id=?',
               _scope(form) + [token_id])
    db.commit()


def resume(token_id):
    """A paused token shares the owner from now on, with what it was set to share: the owner said so on the Friends page."""
    db = get_db()
    db.execute('UPDATE FeedToken SET paused=0 WHERE id=? AND revokedAt IS NULL', [token_id])
    db.commit()


def revoke(token_id):
    db = get_db()
    db.execute("UPDATE FeedToken SET revokedAt=datetime('now') WHERE id=? AND revokedAt IS NULL", [token_id])
    db.commit()


def tokens():
    """Every token, the revoked ones last."""
    return [dict(r) for r in query_db(
        'SELECT id, name, shareActivities, shareSegments, shareFoods, sinceDate, untilDate, shareOutNow, createdAt, lastUsedAt, revokedAt, '
        'pending, paused FROM FeedToken ORDER BY revokedAt IS NOT NULL, id DESC')]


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


def share_code(url, token):
    """`hwfc_` and the base64url of {"u": address, "t": token}, unpadded: one string to paste, short enough for a QR code."""
    raw = json.dumps({'u': url.rstrip('/'), 't': token}, separators=(',', ':')).encode()
    return CODE_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def share_link(code):
    return LINK_PREFIX + code


def parse_share_code(text):
    """(address, token) from a share code or its headwind://friend link, or None if it isn't one."""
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
    url, token = (data.get('u'), data.get('t')) if isinstance(data, dict) else (None, None)
    if not isinstance(url, str) or not isinstance(token, str) or not token.startswith(PREFIX):
        return None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return None
    return url.rstrip('/'), token
