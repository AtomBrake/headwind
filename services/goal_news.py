"""News about goals and challenges: a notification when a goal is reached, and when a friend overtakes you in a total challenge. Each is
kept for the News page and sent once, through ntfy (services/notify) and Home Assistant's notification topic (services/mqtt.push_news), by
services/news.tell.

Nothing about goals or challenges is stored but what they are (services/goals, services/challenges work out where each stands on every
read), so what has been said already is kept here, in GoalNews:
  ('goal', <Goal.id>)        {"p": the period's first day, "hit": reached then}: the last time the goal was looked at.
  ('ahead', <Challenge.id>)  [riderId, ...]: the friends we were strictly ahead of when last looked. With a target, {"target": it, "ahead":
                             [riderId, ...]}, so a target set or changed since is a first look: the places follow another rule.
  ('trail_ahead', <Challenge.id>)  {riderId: metres}: the same for a trail challenge, kept by services/trail.note_news.
  ('ha', <uid>)              a Home Assistant entity published for a goal or a challenge (services/mqtt._progress_sensors), so one whose
                             goal or challenge has gone is taken down, even after a restart. 1, or mqtt.NO_STATISTICS for one that
                             Home Assistant keeps no long-term statistics for.
  ('ha_gone', <entity id>)   {"uid": its uid, "at": when}: one taken down because its goal or challenge has gone, whose long-term statistics
                             may still be in Home Assistant (services/ha_statistics).

A goal or challenge with no note yet is noted without a word, so a goal just set, or a challenge just joined, never says where it already
stands. A goal is news once a period: a calendar one when it's reached in a period it wasn't reached in already, a rolling one (the past 7
or 28 days, which moves every day) when it goes from not reached to reached. A friend overtakes you when they were strictly behind you
(level isn't behind, so everyone on nothing at the start says nothing) and are now strictly ahead, in the order of the standings
(services/challenges.order): nobody overtakes one who has reached the target, except a friend whose activities say they reached it on an
earlier day.

check() runs after our own imports (services/ingest.after_ride_added), after a friend sync (routes/friends.py) and on the Home Assistant
heartbeat (app.py), which keeps the notes up to date between activities. A segment race tells its own news (segment_race.notify_leaders),
and so does a trail challenge (trail.note_news), whose standings follow its coverage, worked out at other times than these, some in the worker.
"""
import json
import logging
from datetime import date

log = logging.getLogger(__name__)

TOTALS = ('distance', 'climb', 'time', 'count')         # services/goals.METRICS: the challenges one can overtake in by adding up


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS GoalNews (
        kind  TEXT NOT NULL,                  -- 'goal', 'ahead', 'trail_ahead', 'ha' or 'ha_gone' (the module's docstring)
        ref   TEXT NOT NULL,                  -- a Goal.id, a Challenge.id or an entity's uid
        value TEXT,                           -- JSON
        PRIMARY KEY (kind, ref)
    )''')


def notes(db, kind):
    """{ref: value} of one kind of note."""
    ensure_schema(db)
    out = {}
    for ref, value in db.execute('SELECT ref, value FROM GoalNews WHERE kind=?', [kind]).fetchall():
        try:
            out[ref] = json.loads(value) if value is not None else None
        except (TypeError, ValueError):
            out[ref] = None
    return out


def note(db, kind, ref, value):
    db.execute('INSERT INTO GoalNews (kind, ref, value) VALUES (?,?,?) ON CONFLICT(kind, ref) DO UPDATE SET value=excluded.value',
               [kind, str(ref), json.dumps(value, separators=(',', ':'))])


def forget(db, kind, refs):
    for ref in refs:
        db.execute('DELETE FROM GoalNews WHERE kind=? AND ref=?', [kind, str(ref)])


def _ntfy(title, body, page):
    """Out through ntfy. Never raises."""
    try:
        from services import external_url
        from services.notify import send_notification
        base = external_url.get()
        send_notification(title, body, f'{base}{page}' if base else None)
    except Exception:
        log.warning('ntfy notification failed', exc_info=True)


def _send(title, body, page, rider_id, kind):
    """Out through ntfy and Home Assistant's notification topic, and nothing kept: news goes through news.tell, which keeps it and then calls
    this. Never raises."""
    _ntfy(title, body, page)
    try:
        from services.mqtt import push_news
        push_news(title, body, page, rider_id, kind)
    except Exception:
        log.warning('Home Assistant notification failed', exc_info=True)


def _owner():
    from services.whose import owner_rider_id
    return owner_rider_id()


def _on(rider_id, feature):
    from services import features
    return rider_id is None or feature not in features.off(rider_id)


def _who(db, rider_id, owner):
    """'' for the owner, else 'Sam: ', for an instance with more than one rider."""
    if rider_id == owner:
        return ''
    r = db.execute('SELECT name FROM Rider WHERE id=?', [rider_id]).fetchone()
    return f"{r['name']}: " if r and r['name'] else ''


# ── Goals ──

def _reached_text(g):
    spare = g['days_left'] - 1
    when = ('on the last day' if spare <= 0 else f"with {spare} day{'s' if spare != 1 else ''} to spare") if not g['rolling'] else None
    row = g['streak'] + 1
    unit = {'week': 'week', 'month': 'month', 'year': 'year'}[g['period']]
    if g['rolling'] and g['period'] == 'month':
        unit = '28 days'
    streak = f" That's {row} {unit}s in a row." if g['streak'] and unit != '28 days' else ''
    return f"{g['done_fmt']} of {g['target_fmt']}" + (f', {when}.' if when else '.') + streak


def check_goals(db, send=True, today=None):
    """Each local rider's goals: a reached one that's news (see the module's docstring) is sent, and every goal's note brought up to date.
    Only this period's total is worked out for each (it runs after every activity of an import); the whole goal, for the message, only when
    there's news. Returns the titles sent. Does not commit."""
    from services import goals, news, periods, tz
    today = today or tz.today()
    owner = _owner()
    seen = notes(db, 'goal')
    out, now, prefs = [], set(), {}
    from services import whose
    for g in db.execute(f'SELECT * FROM Goal WHERE {whose.shown()} ORDER BY id').fetchall():      # never a leftover athlete's
        rid, ref = g['riderId'], str(g['id'])
        now.add(ref)
        p = prefs.get(rid) or prefs.setdefault(rid, periods.prefs(rid))
        cur = periods.current(g['period'], p, today)
        hit = goals.total(db, rid, g['metric'], goals.stored_keys(g), cur.first, cur.last) >= g['target']
        mark = {'p': cur.first.isoformat(), 'hit': hit}
        was = seen.get(ref)
        if was == mark:
            continue
        rolling = p.mode == periods.ROLLING and g['period'] != 'year'
        is_news = hit and isinstance(was, dict) and (not was.get('hit') or (not rolling and was.get('p') != mark['p']))
        note(db, 'goal', ref, mark)
        if not is_news:
            continue
        full = next((x for x in goals.goals(db, rid, today, p) if x['id'] == g['id']), None)
        if not full:
            continue
        title = f"{_who(db, rid, owner)}Goal reached: {full['title']}"
        out.append(title)
        if send and _on(rid, 'goals'):             # switched off: noted all the same, so switching on again isn't news
            news.tell(db, 'goal', title, _reached_text(full), '/goals', rid)
    forget(db, 'goal', set(seen) - now)          # goals deleted since
    return out


# ── Challenges ──

def under_way(c, today):
    """A challenge row on today: started (no start date: any) and not over (no end date: open)."""
    t = today.isoformat()
    return (not c['startDate'] or c['startDate'] <= t) and (not c['endDate'] or t <= c['endDate'])


def _stands(who, s):
    """'Sam 62.1 mi', or 'Sam 62.1 mi (target reached on 12 Oct 2026)': a row of the standings, for a message."""
    from services.dates import day_month_year
    return f"{who} {s['fmt']}" + (f" (target reached on {day_month_year(date.fromisoformat(s['reached']))})" if s['reached'] else '')


def check_overtakes(db, send=True, today=None):
    """Each total challenge under way that the rider here is in: a friend who was strictly behind and is now strictly ahead is sent, once,
    and the note of who we're ahead of brought up to date. Returns the titles sent. Does not commit."""
    from services import challenges, news, tz
    today = today or tz.today()
    owner = _owner()
    seen = notes(db, 'ahead')
    out, now = [], set()
    from services import whose
    for c in db.execute(f"""SELECT * FROM Challenge WHERE joined=1 AND dismissed=0 AND metric IN ({','.join('?' * len(TOTALS))})
                            AND {whose.shown()}""", TOTALS).fetchall():         # never a leftover athlete's
        if not under_way(c, today):
            continue
        ref = str(c['id'])
        now.add(ref)
        rows = challenges.total_standings(db, c, today)
        mine = next((s for s in rows if s['me']), None)
        if mine is None:
            continue
        ahead = sorted(s['rider_id'] for s in rows if s['place'] > mine['place'])
        now_note = ahead if c['target'] is None else {'target': c['target'], 'ahead': ahead}
        was = seen.get(ref)
        if was == now_note:
            continue
        note(db, 'ahead', ref, now_note)
        if c['target'] is not None:
            was = was.get('ahead') if isinstance(was, dict) and was.get('target') == c['target'] else None
        if not isinstance(was, list):
            continue                             # first look: noted, no news
        passed = [s for s in rows if s['rider_id'] in was and s['place'] < mine['place']]
        for s in passed:
            title = f"{_who(db, c['riderId'], owner)}{c['name']}: {s['name']} " + ('reached the target before you' if s['reached'] else 'overtook you')
            body = f"{_stands(s['name'], s)}, {_stands('you', mine)}."
            if c['endDate']:
                left = (date.fromisoformat(c['endDate']) - today).days + 1
                body += f" {left} day{'s' if left != 1 else ''} left."
            out.append(title)
            if send and _on(c['riderId'], 'challenges'):
                news.tell(db, 'challenge', title, body, '/challenges', c['riderId'])
    forget(db, 'ahead', set(seen) - now)        # challenges over, left or gone
    return out


def check(db, send=True, today=None):
    """Both checks. Never raises; does not commit (a caller in the middle of an import commits it with the rest)."""
    out = []
    for fn in (check_goals, check_overtakes):
        try:
            out += fn(db, send, today)
        except Exception:
            log.warning('Checking %s failed', fn.__name__, exc_info=True)
    return out
