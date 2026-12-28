"""The browsers signed in to Headwind. The cookie carries a random id, and the session is a row here (WebSession) that holds the id's hash:
without the row the cookie is worth nothing, so signing out ends the session on the server, for a copy of the cookie too, and Settings can
list the browsers and sign them out.

A session ends IDLE_DAYS after it was last used, and MAX_DAYS after the sign-in however much it's used. A new username or password ends
every other one (services/credentials.auth_version). The phone apps don't have one: they use a token of their own (services/device_auth.py)."""
import hashlib
import re
import secrets
import sqlite3
import time

from flask import g, request, session

IDLE_DAYS, MAX_DAYS = 30, 90
FRESH_S = 600               # after the password was typed, it isn't asked for again this long (reauth)
_TOUCH_S = 6 * 3600         # lastSeenAt is written this often at most, so that pages stay reads
_DAY = 86400
_COLS = 'id, idHash, createdAt, lastSeenAt, confirmedAt, agent'


def ensure_schema(db):
    """Does not commit."""
    db.execute('''
        CREATE TABLE IF NOT EXISTS WebSession (     -- the browsers signed in (services/sessions.py); times are epoch seconds
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            idHash      TEXT NOT NULL UNIQUE,
            createdAt   REAL NOT NULL,
            lastSeenAt  REAL NOT NULL,
            confirmedAt REAL NOT NULL,              -- when the password was last typed
            agent       TEXT
        )''')


def _hash(sid):
    return hashlib.sha256(str(sid).encode()).hexdigest()


def start(db):
    """Sign this browser in: a new id, and nothing kept from before the sign-in. Commits."""
    from services import credentials
    now, sid = time.time(), secrets.token_urlsafe(32)
    db.execute('DELETE FROM WebSession WHERE lastSeenAt < ? OR createdAt < ?', [now - IDLE_DAYS * _DAY, now - MAX_DAYS * _DAY])
    db.execute('INSERT INTO WebSession (idHash, createdAt, lastSeenAt, confirmedAt, agent) VALUES (?, ?, ?, ?, ?)',
               [_hash(sid), now, now, now, (request.headers.get('User-Agent') or '')[:300]])
    db.commit()
    session.clear()
    session.permanent = True
    session['logged_in'], session['sid'], session['av'] = True, sid, credentials.auth_version()


def row(db):
    """This browser's WebSession row while it's in force, or None. Read once a request."""
    if 'web_session' not in g:
        g.web_session = _row(db)
    return g.web_session


def _row(db):
    sid = session.get('sid')
    if not sid:
        return None
    r = db.execute(f'SELECT {_COLS} FROM WebSession WHERE idHash=?', [_hash(sid)]).fetchone()
    now = time.time()
    if not r or r['lastSeenAt'] < now - IDLE_DAYS * _DAY or r['createdAt'] < now - MAX_DAYS * _DAY:
        return None
    if now - r['lastSeenAt'] > _TOUCH_S:
        try:
            db.execute('UPDATE WebSession SET lastSeenAt=? WHERE id=?', [now, r['id']])
            db.commit()
        except sqlite3.OperationalError:            # an import holds the write lock: the next page does it
            db.rollback()
    return r


def end(db):
    """Sign this browser out. Commits."""
    sid = session.get('sid')
    if sid:
        db.execute('DELETE FROM WebSession WHERE idHash=?', [_hash(sid)])
        db.commit()
    g.pop('web_session', None)
    session.clear()


def end_others(db, session_id=None):
    """Sign out every other browser, or the one with this WebSession.id. Returns how many. Commits."""
    mine = row(db)
    keep = mine['id'] if mine else -1
    n = db.execute('DELETE FROM WebSession WHERE id != ? AND (? IS NULL OR id = ?)', [keep, session_id, session_id]).rowcount
    db.commit()
    return n


def listing(db):
    """The browsers signed in, this one first: [{id, name, createdAt, lastSeenAt, here}]."""
    mine, now = row(db), time.time()
    rows = db.execute('SELECT id, agent, createdAt, lastSeenAt FROM WebSession WHERE lastSeenAt >= ? AND createdAt >= ? ORDER BY lastSeenAt DESC',
                      [now - IDLE_DAYS * _DAY, now - MAX_DAYS * _DAY]).fetchall()
    out = [{'id': r['id'], 'name': browser_name(r['agent']), 'createdAt': _utc(r['createdAt']), 'lastSeenAt': _utc(r['lastSeenAt']),
            'here': bool(mine) and r['id'] == mine['id']} for r in rows]
    return sorted(out, key=lambda r: not r['here'])


def _utc(at):
    """As the fmt_when template filter reads it."""
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(at))


def browser_name(agent):
    """'Safari on iPhone', from a User-Agent header. Only a help to know them apart: a browser can send what it likes."""
    a = agent or ''
    browser = next((name for rx, name in ((r'Edg', 'Edge'), (r'Firefox|FxiOS', 'Firefox'), (r'OPR/', 'Opera'), (r'Chrome|CriOS', 'Chrome'),
                                          (r'Safari', 'Safari')) if re.search(rx, a)), 'A browser')
    system = next((name for rx, name in ((r'iPhone', 'iPhone'), (r'iPad', 'iPad'), (r'Android', 'Android'), (r'Windows', 'Windows'),
                                         (r'Mac OS X|Macintosh', 'a Mac'), (r'Linux', 'Linux')) if re.search(rx, a)), None)
    return f'{browser} on {system}' if system else browser


# ── The password again, before what gives lasting access ──

def fresh(db):
    """Whether the password was typed in this browser a moment ago (FRESH_S)."""
    r = row(db)
    return bool(r) and time.time() - r['confirmedAt'] < FRESH_S


def reauth(db, typed):
    """None when what follows may go ahead: the password was typed a moment ago, or is right now. Else the text to show. A wrong one counts as a
    failed sign-in, with the same limit (services/signin_limit.py). Commits."""
    from services import credentials, security_log, signin_limit
    if fresh(db):
        return None
    if not typed:
        return 'Enter your password to continue.'
    who = signin_limit.who()
    if signin_limit.locked(db, who):
        return signin_limit.MESSAGE
    if not credentials.check_password(typed):
        signin_limit.failed(db, who)
        security_log.event('password refused', 'asked again before a protected action')
        return 'The password is not correct.'
    r = row(db)
    if r:
        db.execute('UPDATE WebSession SET confirmedAt=? WHERE id=?', [time.time(), r['id']])
        db.commit()
        g.pop('web_session', None)
    return None


def carry_over(live_db, staged_db):
    """Before a restore swaps staged_db in for live_db (both paths): this server's sessions in place of the backup's, so a browser that was
    signed out since the backup was made stays out."""
    live, staged = sqlite3.connect(live_db, timeout=60), sqlite3.connect(staged_db)
    try:
        have = live.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='WebSession'").fetchone()
        rows = live.execute(f'SELECT {_COLS} FROM WebSession').fetchall() if have else []
        ensure_schema(staged)
        staged.execute('DELETE FROM WebSession')
        staged.executemany(f'INSERT INTO WebSession ({_COLS}) VALUES (?, ?, ?, ?, ?, ?)', rows)
        staged.commit()
    finally:
        live.close()
        staged.close()
