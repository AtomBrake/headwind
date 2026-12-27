"""News: what has happened (a goal reached, a friend overtaking you, a trail finished, a segment race's new leader, a planned workout that
Headwind changed), kept in News so it can be
read in Headwind, and sent through ntfy and Home Assistant as it always was (docs/NOTICES-PLAN.md, "News").

tell() is the one way in. Its callers (services/goal_news, trail, segment_race, training_auto and training_plan) work out what is news and say each thing once; a challenge
invitation, a link request and a suggested change are not news but wait for an answer, so they are sent with goal_news._send and not kept.

An item is seen once it's opened (routes/news.open_item) or with Dismiss, which marks them all. The /news page lists KEEP_DAYS, newest first;
older rows go at start-up (prune). UNSEEN_SQL is what the notices bar shows (services/notices): news not seen, for BAR_DAYS.

The table is the owner's: a leftover athlete's news (services/whose.py) isn't kept, as it's shown nowhere."""
import json
import logging
from collections import namedtuple

log = logging.getLogger(__name__)

KEEP_DAYS = 90
BAR_DAYS = 7

# feature: the switch it isn't kept without; ha: its kind in Home Assistant's message, None for one that only goes to ntfy
Kind = namedtuple('Kind', 'feature ha')
KINDS = {'goal': Kind('goals', 'goal'),
         'challenge': Kind('challenges', 'challenge'),      # a friend overtaking, a trail finished
         'training': Kind('training', 'training'),      # an automatic change to the planned workouts (services/training_auto)
         'race': Kind('challenges', None)}                  # a segment race's new leader

_UNSEEN = f"seenAt IS NULL AND at > datetime('now', '-{BAR_DAYS} days')"
# One value for the page frame's statement (services/page_facts): JSON {id, kind, title, body, count} of the newest unseen item, count being how
# many there are with it; no row when there are none. Read with unseen().
UNSEEN_SQL = (f"SELECT json_object('id', id, 'kind', kind, 'title', title, 'body', body, 'count', (SELECT COUNT(*) FROM News WHERE {_UNSEEN})) "
              f'FROM News WHERE {_UNSEEN} ORDER BY id DESC LIMIT 1')


def ensure_schema(db):
    """Database step 62. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS News (
        id     INTEGER PRIMARY KEY AUTOINCREMENT,
        kind   TEXT NOT NULL,                            -- one of KINDS
        title  TEXT NOT NULL,
        body   TEXT NOT NULL,
        page   TEXT NOT NULL,                            -- the path it's about: /goals, /challenges/3
        at     TEXT NOT NULL DEFAULT (datetime('now')),  -- UTC
        seenAt TEXT                                      -- UTC; NULL until it's opened or dismissed
    )''')


def tell(db, kind, title, body, page, rider_id):
    """Keep a piece of news, then send it: through ntfy, and for the kinds it gets, Home Assistant's notification topic. Kept whether or not
    either is set up. Never raises; does not commit (the caller commits it with its own note that this has been said)."""
    from services import goal_news
    try:
        if goal_news._on(rider_id, KINDS[kind].feature) and rider_id == goal_news._owner():
            db.execute('INSERT INTO News (kind, title, body, page) VALUES (?,?,?,?)', [kind, title, body, page])
    except Exception:
        log.warning('Keeping a piece of news failed', exc_info=True)
    if KINDS[kind].ha:
        goal_news._send(title, body, page, rider_id, KINDS[kind].ha)
    else:
        goal_news._ntfy(title, body, page)


def unseen(raw):
    """UNSEEN_SQL's value as {id, kind, title, body, count}, or None."""
    return json.loads(raw) if raw else None


def listing(db):
    """The rows of the last KEEP_DAYS, newest first."""
    return db.execute(f"SELECT * FROM News WHERE at > datetime('now', '-{KEEP_DAYS} days') ORDER BY id DESC").fetchall()


def any_kept(db):
    """Whether the News page has anything on it, for the dashboard's link to it."""
    return bool(db.execute(f"SELECT 1 FROM News WHERE at > datetime('now', '-{KEEP_DAYS} days') LIMIT 1").fetchone())


def open_item(db, news_id):
    """Mark one item seen. Returns the page it's about, or None when there's no such item. Commits."""
    row = db.execute('SELECT page, seenAt FROM News WHERE id=?', [news_id]).fetchone()
    if row is None:
        return None
    if row['seenAt'] is None:
        db.execute("UPDATE News SET seenAt=datetime('now') WHERE id=?", [news_id])
        db.commit()
    kept = row['page'].removeprefix('/challenges/')
    if kept.isdigit() and not db.execute('SELECT 1 FROM Challenge WHERE id=? AND joined=1 AND dismissed=0', [kept]).fetchone():
        return '/challenges'                        # deleted or left since: its own page is gone
    for start, table in (('/training/workout/', 'PlannedWorkout'), ('/training/plan/', 'TrainingPlan')):
        kept = row['page'].removeprefix(start)
        if kept.isdigit() and not db.execute(f'SELECT 1 FROM {table} WHERE id=?', [kept]).fetchone():
            return '/training'
    return row['page']


def dismiss(db, upto=None):
    """Mark everything seen, up to and including item `upto` when given (the newest on the page Dismiss was pressed on, so news that came after
    it was loaded stays unseen). Commits."""
    db.execute("UPDATE News SET seenAt=datetime('now') WHERE seenAt IS NULL AND (? IS NULL OR id <= ?)", [upto, upto])
    db.commit()


def prune(db):
    """At start-up: rows older than KEEP_DAYS go. Does not commit."""
    db.execute(f"DELETE FROM News WHERE at <= datetime('now', '-{KEEP_DAYS} days')")
