"""Backup tokens: for a script that makes and fetches a backup with nobody signed in (routes/backup_api.py), and nothing else. A backup holds
the whole database, so this is a kind of its own: a phone's token (services/device_auth.py), a friend's feed code (services/feed_tokens.py)
and a login session don't work there, and one of these works nowhere else.

Made and revoked under Settings → Backup and export. A token is shown once, when it's made, and only its SHA-256 hash is kept. Revoking
deletes the row.

A restore keeps the tokens of the server it's done on, never the backup's (carry_over): one revoked since the backup was made stays revoked,
and one from an old server doesn't open the new one."""
import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

PREFIX = 'hwb_'
DEFAULT_NAME = 'Backup script'


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def ensure_schema(db):
    """Does not commit."""
    db.execute('''
        CREATE TABLE IF NOT EXISTS BackupToken (    -- tokens for scripts that fetch backups (services/backup_tokens.py)
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            tokenHash  TEXT NOT NULL UNIQUE,
            createdAt  TEXT NOT NULL DEFAULT (datetime('now')),
            lastUsedAt TEXT
        )''')


def create(db, name=''):
    """Make a token and return it: the only time it can be seen. Commits."""
    token = PREFIX + secrets.token_urlsafe(32)
    db.execute('INSERT INTO BackupToken (name, tokenHash) VALUES (?, ?)', [' '.join(str(name or '').split())[:60] or DEFAULT_NAME, _hash(token)])
    db.commit()
    return token


def verify(db, token):
    """The token's row when it's one of these and not revoked, or None. Records its last use, at most once a minute. Commits then."""
    if not token or not token.startswith(PREFIX):
        return None
    row = db.execute('SELECT * FROM BackupToken WHERE tokenHash=?', [_hash(token)]).fetchone()
    if not row:
        return None
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not row['lastUsedAt'] or now - datetime.strptime(row['lastUsedAt'], '%Y-%m-%d %H:%M:%S') > timedelta(minutes=1):
        db.execute("UPDATE BackupToken SET lastUsedAt=datetime('now') WHERE id=?", [row['id']])
        db.commit()
    return row


def listing(db):
    return db.execute('SELECT id, name, createdAt, lastUsedAt FROM BackupToken ORDER BY id DESC').fetchall()


def revoke(db, token_id):
    """Commits."""
    db.execute('DELETE FROM BackupToken WHERE id=?', [token_id])
    db.commit()


def carry_over(live_db, staged_db):
    """Before a restore swaps staged_db in for live_db (both paths): the live server's tokens in place of the backup's."""
    cols = 'id, name, tokenHash, createdAt, lastUsedAt'
    live = sqlite3.connect(live_db, timeout=60)
    staged = sqlite3.connect(staged_db)
    try:
        have = live.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='BackupToken'").fetchone()
        rows = live.execute(f'SELECT {cols} FROM BackupToken').fetchall() if have else []
        ensure_schema(staged)
        staged.execute('DELETE FROM BackupToken')
        staged.executemany(f'INSERT INTO BackupToken ({cols}) VALUES (?, ?, ?, ?, ?)', rows)
        staged.commit()
    finally:
        live.close()
        staged.close()
