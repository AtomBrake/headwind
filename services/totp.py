"""The optional second step at sign-in: a six-digit code from an authenticator app (TOTP, RFC 6238), or a recovery code.

The secret is kept in the login file (.admin_login, services/credentials.py), encrypted with this server's key, and never in the database: a
backup doesn't carry it. A recovery code is kept as a hash and works once. A code from the app works once too (UsedCode), so one that was
read over a shoulder is no use after it. The way back in without either is the one for a forgotten password: a new APP_PASSWORD in the
environment replaces the whole saved login, and the second step goes with it."""
import base64
import hashlib
import hmac
import secrets
import sqlite3
import struct
import time
from urllib.parse import quote

STEP_S = 30
DIGITS = 6
RECOVERY = 10               # codes made at a time
_ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'     # no i, l, o, 0 or 1, which are easy to misread


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def uri(secret, username):
    """What the QR code holds, for the authenticator app."""
    return f'otpauth://totp/Headwind:{quote(username, safe="")}?secret={secret}&issuer=Headwind&algorithm=SHA1&digits={DIGITS}&period={STEP_S}'


def code_at(secret, step):
    mac = hmac.new(base64.b32decode(secret), struct.pack('>Q', step), hashlib.sha1).digest()     # SHA-1 is what the apps know (RFC 4226)
    at = mac[-1] & 15
    return f'{(struct.unpack(">I", mac[at:at + 4])[0] & 0x7fffffff) % 10 ** DIGITS:0{DIGITS}d}'


def _digits(typed):
    return ''.join(str(typed or '').split())


def matching_step(secret, typed, now=None):
    """The time step the typed code is for: the current one, or one either side for a clock that is a little out. None when it's wrong."""
    typed, step = _digits(typed), int((time.time() if now is None else now) // STEP_S)
    found = None
    for s in (step, step - 1, step + 1):            # all three, so a wrong code takes as long as a right one
        if hmac.compare_digest(code_at(secret, s).encode(), typed.encode()) and found is None:
            found = s
    return found


def use_once(db, what):
    """True the first time `what` is used. The primary key decides, so two requests at once can't both have it. Commits."""
    now = time.time()
    try:
        db.execute('INSERT INTO UsedCode (code, at) VALUES (?, ?)', [what, now])
    except sqlite3.IntegrityError:
        return False
    db.execute('DELETE FROM UsedCode WHERE at < ?', [now - 86400])      # a step is over in seconds; a recovery code leaves the login file too
    db.commit()
    return True


def recovery_hash(code):
    """A recovery code is 50 random bits and never chosen by a person, so a quick hash is enough (as for the tokens)."""
    return hashlib.sha256(b'headwind recovery\0' + ''.join(c for c in str(code or '').lower() if c.isalnum()).encode()).hexdigest()


def new_recovery_codes():
    """RECOVERY codes such as 'abcde-fghjk', shown once."""
    made = [''.join(secrets.choice(_ALPHABET) for _ in range(10)) for _ in range(RECOVERY)]
    return [f'{c[:5]}-{c[5:]}' for c in made]


def check(db, typed):
    """'app' or 'recovery' when the typed code is right for the login in force, and hasn't been used; else None. Commits."""
    from services import credentials
    secret, recovery = credentials.second_step()
    if secret:
        step = matching_step(secret, typed)
        if step is not None:
            return 'app' if use_once(db, f'step:{step}') else None
    h = recovery_hash(typed)
    if any(hmac.compare_digest(h, r) for r in recovery) and use_once(db, h):
        credentials.drop_recovery(h)
        return 'recovery'
    return None
