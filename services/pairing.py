"""Pairing a phone: the QR code on Settings → Phones holds a code that works one time and for TTL seconds, and not the phone's token. So a photo of
it, or another app that opens the link in the phone's place, gets nothing that lasts, and nothing at all until the owner says yes.

  1. The page makes a code (start, after the password). Only its hash is kept, in PairCode (database step 86). A new code ends the one before.
  2. The phone sends it to POST /api/pair (routes/phones.pair) with its name and a claim, a secret of its own (ask). The code belongs to that
     claim from then on: with any other it's refused as a code that never was. The answer is a number, which the phone shows.
  3. The page shows the phone's name and the same number, and the owner says Allow or Don't allow within ALLOW_S (answer). The number tells their
     phone from anything else that got hold of the code first: then theirs is refused, and has no number to show.
  4. The phone asks again every few seconds with the same code and claim, and gets its token once it's allowed. The token is worked out from the
     two (_mint), so a reply that got lost can be asked for again, for RETRY_S, and the server keeps its hash alone.

An app from before this can't read such a link. For those, the page makes a token at once, behind a button that says so (device_auth.create)."""
import base64
import hashlib
import hmac
import re
import secrets
import time

from services import device_auth

PREFIX = 'hwp_'
TTL = 5 * 60                        # seconds a phone can use the code in
ALLOW_S = 5 * 60                    # seconds the owner then has to answer
RETRY_S = 10 * 60                   # seconds after their yes in which the phone can fetch its token
PATH = '/api/pair'
_CLAIM = re.compile(r'^[A-Za-z0-9_-]{32,128}$')

REFUSED = 'That pairing code does not work. It is wrong, already used, or expired. Make a new one in Settings → Phones on your Headwind.'
DENIED = 'Your Headwind did not allow this phone. To try again, make a new code in Settings → Phones.'


def ensure_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS PairCode (       -- codes to pair a phone with (services/pairing.py)
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            codeHash  TEXT NOT NULL UNIQUE,
            expiresAt REAL NOT NULL,                -- for the phone to use it, and from then on for the owner to answer
            tokenHash TEXT,                         -- of the token the phone that used it will have; NULL until one has
            name      TEXT,                         -- what that phone calls itself
            number    TEXT,                         -- shown on both screens
            decidedAt REAL,
            deviceId  INTEGER                       -- the DeviceToken, if the answer was yes
        )
    ''')


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _mint(code, claim):
    """The phone's token, for the code and the claim it used it with."""
    raw = hmac.new(claim.encode(), b'device-token:' + code.encode(), hashlib.sha256).digest()
    return device_auth.PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def _name(text):
    """A name fit to show: what the phone says of itself."""
    return ''.join(c for c in str(text or '') if c.isprintable()).strip()[:60] or 'Phone'


def start(db, now=None):
    """A new code, and its id. Any other that has no answer yet ends. Commits."""
    now = time.time() if now is None else now
    code = PREFIX + secrets.token_urlsafe(32)
    db.execute('DELETE FROM PairCode WHERE decidedAt IS NULL OR decidedAt < ?', [now - RETRY_S])
    made = db.execute('INSERT INTO PairCode (codeHash, expiresAt) VALUES (?, ?)', [_hash(code), now + TTL]).lastrowid
    db.commit()
    return code, made


def ask(db, code, claim, name, now=None):
    """A phone's try with a code: ('waiting', its number), ('asked', its number) the first time, ('allowed', its token), ('denied', None), or None
    whatever else is wrong with it. Of two phones at once, the first to write has the code. Commits."""
    now = time.time() if now is None else now
    if not isinstance(code, str) or not code.startswith(PREFIX) or len(code) > 200 or not isinstance(claim, str) or not _CLAIM.match(claim):
        return None
    key, token = _hash(code), _mint(code, claim)
    first = db.execute('UPDATE PairCode SET tokenHash=?, name=?, number=?, expiresAt=? WHERE codeHash=? AND tokenHash IS NULL AND expiresAt>?',
                       [_hash(token), _name(name), f'{secrets.randbelow(10000):04d}', now + ALLOW_S, key, now]).rowcount
    db.commit()
    row = db.execute('SELECT p.*, d.revokedAt FROM PairCode p LEFT JOIN DeviceToken d ON d.id = p.deviceId WHERE p.codeHash=?', [key]).fetchone()
    if not row or not row['tokenHash'] or not hmac.compare_digest(row['tokenHash'], _hash(token)):
        return None
    if row['decidedAt'] is None:
        return ('asked' if first else 'waiting', row['number']) if now < row['expiresAt'] else None
    if now >= row['decidedAt'] + RETRY_S or row['revokedAt']:
        return None
    return ('allowed', token) if row['deviceId'] else ('denied', None)


def state(db, code_id, now=None):
    """How a code stands, for the page: {'state': 'open' (no phone has used it), 'asking' (with the phone's name and number), 'allowed', 'denied'
    or 'ended'}."""
    now = time.time() if now is None else now
    row = db.execute('SELECT * FROM PairCode WHERE id=?', [code_id]).fetchone()
    if not row:
        return {'state': 'ended'}
    if row['decidedAt'] is not None:
        return {'state': 'allowed' if row['deviceId'] else 'denied'}
    if now >= row['expiresAt']:
        return {'state': 'ended'}
    return {'state': 'asking', 'name': row['name'], 'number': row['number']} if row['tokenHash'] else {'state': 'open'}


def asking(db, now=None):
    """The id of the code whose phone waits for an answer, for a page that was opened again, or None."""
    row = db.execute('SELECT id FROM PairCode WHERE tokenHash IS NOT NULL AND decidedAt IS NULL AND expiresAt>? ORDER BY id DESC',
                     [time.time() if now is None else now]).fetchone()
    return row['id'] if row else None


def answer(db, code_id, allow, name=None, now=None):
    """The owner's yes or no to the phone that used this code. name: what they call it, if not what it calls itself. False when no phone waits for
    one. Commits."""
    now = time.time() if now is None else now
    done = db.execute('UPDATE PairCode SET decidedAt=? WHERE id=? AND decidedAt IS NULL AND tokenHash IS NOT NULL AND expiresAt>?', [now, code_id, now]).rowcount
    if done and allow:
        row = db.execute('SELECT name, tokenHash FROM PairCode WHERE id=?', [code_id]).fetchone()
        db.execute('UPDATE PairCode SET deviceId=? WHERE id=?', [device_auth.add(db, _name(name or row['name']), row['tokenHash']), code_id])
    db.commit()
    return bool(done)
