"""How many requests may go to a paid AI provider in one day (Settings.aiDailyLimit), so that a fault, a page left open or a stranger with a
phone's token can't run up a bill. Counted in AiCall, one row for each day, whichever process asks. Ollama is your own computer: no limit.

The count is written with a connection of its own, as a job's threads share one Chat without a database of theirs (services/ai.Chat)."""
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

DEFAULT, MOST = 300, 100_000
KEPT_DAYS = 60


def ensure_schema(db):
    """Does not commit."""
    db.execute('CREATE TABLE IF NOT EXISTS AiCall (day TEXT PRIMARY KEY, n INTEGER NOT NULL)')     # services/ai_budget.py; day: UTC


def _day(back=0):
    return (datetime.now(timezone.utc) - timedelta(days=back)).strftime('%Y-%m-%d')


def limit(row):
    """The limit in a Settings row: DEFAULT until one is chosen, 0 for none."""
    v = row['aiDailyLimit'] if row and 'aiDailyLimit' in row.keys() else None
    return DEFAULT if v is None else v


def used(db):
    r = db.execute('SELECT n FROM AiCall WHERE day=?', [_day()]).fetchone()
    return r[0] if r else 0


def taker(path, most):
    """take() for a Chat: counts one request, and is False when today's are all used."""
    def take():
        if not most:
            return True
        try:
            db = sqlite3.connect(path, timeout=10)
        except sqlite3.Error:
            log.warning('The AI requests of today could not be counted', exc_info=True)
            return True
        try:
            db.execute('INSERT OR IGNORE INTO AiCall (day, n) VALUES (?, 0)', [_day()])
            got = db.execute('UPDATE AiCall SET n = n + 1 WHERE day=? AND n < ?', [_day(), most]).rowcount == 1
            db.execute('DELETE FROM AiCall WHERE day < ?', [_day(KEPT_DAYS)])
            db.commit()
            return got
        except sqlite3.OperationalError:            # an import holds the database: rather one request uncounted than none answered
            log.warning('An AI request could not be counted, as the database is busy')
            return True
        finally:
            db.close()
    return take
