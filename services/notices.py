"""The notices bar (docs/NOTICES-PLAN.md): what is waiting for the athlete and what has just happened, one line on every page under the title
(templates/_notices.html), and in full on the dashboard. Called notices because Notifications in Settings means ntfy.

To add one, write a source here: a function under @source that is given the page's facts and returns notice(...), a list of them, or None.

    @source('punctures', TODO, sql={'punctures': 'SELECT COUNT(*) FROM Puncture WHERE mended=0'}, feature='gear')
    def _punctures(facts):
        n = facts['punctures']
        if n:
            return notice(f"{n} puncture{'' if n == 1 else 's'} to mend.", url_for('gear.index'), 'Open Gear', count=n)

- What it reads goes in sql ({name: a SELECT of one value, no parameters}), which joins services/page_facts' one statement: the bar adds no
  query to a page (tests/test_request_cost.py), but for gear's summary when it's out of date. Several values come as one JSON one. Anything slow is worked out elsewhere and kept.
- feature: the switch (services/features) it goes with; off, it isn't asked. One that raises is logged and left out.
- It's left out on the page its action opens, and on the endpoints in pages.

Not now hides a notice from the bar until more are waiting than when it was pressed (NoticeDismissed); one that is BROKEN, for a day. The
dashboard goes on listing it. A source with a rule of its own (the update, by version) gives notice() its own put_away, and a line in PUT_AWAY
for the phone apps, which get the same list from for_phone()."""
import json
import logging
import math
import sqlite3
from collections import namedtuple
from datetime import datetime, timedelta, timezone

from flask import g, request, session, url_for
from markupsafe import Markup

from services import settings_pages

log = logging.getLogger(__name__)

# The levels, most urgent first, which is the order of the notices; within one, the order the sources are in below
BROKEN, PERSON, NEWS, TODO, INFO = 'broken', 'person', 'news', 'todo', 'info'
LEVELS = (BROKEN, PERSON, NEWS, TODO, INFO)
BROKEN_FOR = timedelta(days=1)                         # how long Not now hides something that has stopped working
GARMIN_FAILS = 3                                       # failed syncs in a row before it's said: half an hour, as one is often a passing fault
NAMED = 4                                              # how many invitations are named, in the open list

Source = namedtuple('Source', 'key level read sql feature pages')
SOURCES = {}


def source(key, level, sql=None, feature=None, pages=()):
    """Registers a source of notices (above). key: its notices' key, or what comes before the colon in them ('check' for 'check:uplift')."""
    def add(read):
        SOURCES[key] = Source(key, level, read, sql or {}, feature, tuple(pages))
        return read
    return add


def notice(text, url, label, hint='', count=1, left=None, key=None, external=False, put_away=None, progress=None):
    """One notice. text: a short sentence, all that shows while the bar is closed; hint: the rest, for the open list. url, label: its one
    action (external: in a new tab). count: how many are waiting, 0 for none to show. left: with any being worked out again, which Not now
    goes by, so one that drops out for a moment doesn't bring the notice back. key: when the source gives several. put_away: {'url',
    'label', 'fields'}, a form in place of Not now's. progress: 0-100, a bar beside the words, which the page keeps moving (static/js/app.js)."""
    return {'text': text, 'hint': hint, 'action': {'url': url, 'label': label, 'external': external}, 'count': count,
            'left': count if left is None else left, 'key': key, 'put_away': put_away, 'progress': progress}


# ---------- the sources ----------

UPDATING = 'updating'                                  # first in the list whatever its level: what the other pages show may still change


def _updating_sql():
    from services import startup_repairs
    return startup_repairs.ACTIVE_SQL


def updating_text(s):
    """The words of the notice below, which the page's script asks for again as it goes (routes/tasks.update_progress)."""
    return f"Update in progress, {s['step']} of {s['steps']}: {s['what']}." if s['what'] else 'Update in progress.'


@source(UPDATING, INFO, sql={'updating': _updating_sql}, pages=('tasks.index',))
def _updating(facts):
    """The repairs of saved activities that the worker makes after an update (services/startup_repairs.py), while pages are open."""
    from services import demo, startup_repairs
    s = startup_repairs.shown(json.loads(facts['updating'] or 'null'))
    if s and not demo.enabled():
        return notice(updating_text(s), url_for('tasks.index'), 'See details', progress=s['pct'],
                      hint='Headwind corrects your saved activities. You can use it during this time, but some figures can change. Imports and syncs start when this is complete.')

@source('garmin_sync', BROKEN, pages=('tasks.index',), sql={'garminSync': """
    SELECT json_object('fails', garminFailCount, 'signIn', garminSignInNeeded IS NOT NULL, 'garminEmail', COALESCE(garminEmail, '') <> '',
                       'garminPassword', COALESCE(garminPassword, '') <> '') FROM Settings WHERE id=1"""})
def _garmin_sync(facts):
    """The Garmin sync failing over and over (app._garmin_heartbeat counts them, and one that works clears it). Not while signed out, when it
    doesn't run and the count stays as it was. What went wrong is on Settings → Status and logs."""
    from services import garmin
    s = json.loads(facts['garminSync'] or '{}')
    if (s.get('fails') or 0) < GARMIN_FAILS or not garmin.connected(s):
        return None
    if s['signIn']:
        return notice('Garmin sync has stopped: sign in again.', settings_pages.path('garmin'), 'Sign in again',
                      hint='Garmin does not accept the saved sign-in now. After you sign in, Headwind gets the missing data.')
    return notice(f"Garmin sync has failed {s['fails']} times in a row.", url_for('tasks.index'), 'See why',
                  hint='Headwind tries again every half hour. Settings → Status and logs shows the cause.')


@source('terrain_room', BROKEN, sql={'terrainSource': 'SELECT terrainSource FROM Settings WHERE id=1'})
def _terrain_room(facts):
    """No room on the disk for one more terrain square (services/dem_tiles.check_room), said before a download is refused for it: only while the
    climb checks' source is this server, as nothing else downloads them. Asks the disk, and not the database."""
    from services import dem_tiles, demo
    if facts['terrainSource'] != 'glo30' or demo.enabled():
        return None
    short, free, spare = dem_tiles.room_short()
    if short:
        return notice('The disk of the server is too full for more terrain.', settings_pages.path('maps'), 'See details',
                      hint=f'Headwind cannot calculate or check climbs in new areas. {free / 2**30:.1f} GB is free, and Headwind always keeps {spare / 2**30:.1f} GB '
                           f'for the database. Make at least {math.ceil(short / 2**20)} MB more free.')


def _checks_sql():
    from services import checks, page_facts
    return checks.open_counts_sql(page_facts.OWNER_SQL)


@source('check', TODO, sql={'openChecks': _checks_sql}, pages=('import_rides.review',))      # To review has a To check card
def _to_check(facts):
    """To check: a notice for each kind with something waiting (services/checks), from the counts as they are. Never checks.refresh, which can
    write: the dashboard, To review and the lists do that."""
    from services import checks
    out = []
    for c in checks.lines(json.loads(facts['openChecks'] or '{}'), facts['ownerId']):
        text, _, rest = c['text'].partition('. ')
        out.append(notice(text.rstrip('.') + '.', url_for('dashboard.activities_page', check=c['kind']), 'Check it' if c['n'] == 1 else 'Check them',
                          hint=f'{rest} Nothing changes until you answer.'.strip(), count=c['n'], left=c['left'], key=f"check:{c['kind']}"))
    return out


def _link_sql():
    from services import connect
    return connect.WAITING_SQL


@source('link', PERSON, sql={'linkRequests': _link_sql}, feature='friends', pages=('challenges.index',))       # both pages have them to answer
def _link(facts):
    """Someone in a challenge asks to link with the athlete (services/connect.py)."""
    w = json.loads(facts['linkRequests'])
    n = w['count']
    if not n:
        return None
    text = f"{w['name']} asks to link with you." if n == 1 else f'{n} people ask to link with you.'
    hint = f"From {w['challenge']}." if n == 1 else f"The newest is {w['name']}, from {w['challenge']}."
    return notice(text, url_for('friends.index'), 'Answer', hint=hint, count=n)


@source('same_friend', TODO, sql={'sameFriends': 'SELECT COUNT(*) FROM Friend WHERE sameAs IS NOT NULL'}, feature='friends')
def _same_friend(facts):
    """A friend who is here more than once (services/same_friend.py). The Friends page has the button."""
    n = facts['sameFriends']
    if n:
        return notice('You added the same friend more than one time.', url_for('friends.index'), 'Combine them', count=n,
                      hint='Challenges count this friend more than one time, thus the places and points are wrong. Combine keeps one link and removes the other.')


def _suggestion_sql():
    from services import page_facts, suggestions
    return suggestions.waiting_sql(page_facts.OWNER_SQL)


@source('suggestion', PERSON, sql={'suggestions': _suggestion_sql}, feature='challenges')
def _suggestion(facts):
    """Changes friends suggest to the challenges started here (services/suggestions.py)."""
    w = json.loads(facts['suggestions'])
    n = w['count']
    if not n:
        return None
    if n == 1:
        return notice(f"{w['name']} suggests a change to {w['challenge']}.", url_for('challenges.index'), 'See it',
                      hint='Nothing changes if you do not accept it.')
    return notice(f'There are {n} suggested changes to your challenges.', url_for('challenges.index'), 'See them', count=n,
                  hint=f"The newest is {w['name']}'s, to {w['challenge']}. Nothing changes if you do not accept them.")


def _invitation_sql():
    from services import challenge_invites, page_facts
    return challenge_invites.waiting_sql(page_facts.OWNER_SQL)


@source('invitation', PERSON, sql={'invitations': _invitation_sql}, feature='challenges')
def _invitation(facts):
    """Challenges friends invite the athlete to, not answered yet (services/challenge_invites.waiting_sql)."""
    from services import challenge_invites
    waiting = challenge_invites.unanswered(facts['invitations'])
    if not waiting:
        return None
    if len(waiting) == 1:
        who, name = waiting[0]
        return notice(f'{who or "A friend"} invites you to {name}.', url_for('challenges.index'), 'Answer')
    names = [name for _, name in waiting]
    return notice(f'{len(names)} challenge invitations are waiting.', url_for('challenges.index'), 'Answer', count=len(names),
                  hint=', '.join(names[:NAMED]) + (f' and {len(names) - NAMED} more.' if len(names) > NAMED else '.'))


def _news_sql():
    from services import news
    return news.UNSEEN_SQL


@source('news', NEWS, sql={'news': _news_sql}, pages=('news.index',))
def _news(facts):
    """What has happened and hasn't been seen (services/news.py), as one notice: an item by its link, which marks it seen, or the newest and how
    many more, by the News page. Dismiss marks them all seen, up to the newest here."""
    from services import news
    n = news.unseen(facts['news'])
    if not n:
        return None
    away = {'url': url_for('news.dismiss'), 'label': 'Dismiss', 'fields': {'upto': n['id']}}
    if n['count'] == 1:
        return notice(n['title'], url_for('news.open_item', nid=n['id']), 'See it', hint=n['body'], put_away=away)
    return notice(f"{n['title']}, and {n['count'] - 1} more", url_for('news.index'), 'See the news', count=n['count'], put_away=away)


def _gear_sql():
    from services import gear_due, page_facts
    return gear_due.summary_sql(page_facts.OWNER_SQL)


@source('gear', TODO, sql={'gearDue': _gear_sql}, feature='maintenance')
def _gear(facts):
    """Bike parts and kit due a check or replacing, from the summary kept for it (services/gear_due.py). The first page after a change to the
    gear, and the first of the day, works it out again: the one time a notice adds queries to a page."""
    from database import get_db
    from services import gear_due
    if facts['ownerId'] is None:
        return None
    due = gear_due.from_sql(get_db(), facts['ownerId'], facts['gearDue'])
    n, items = due['count'], due['items']
    if not n:
        return None
    names = [f"{i['name']} on {i['bike']}" if i['bike'] else i['name'] for i in items]
    if n == 1:
        text, hint = f"{names[0]} needs {'replacing' if items[0]['what'] == 'replace' else 'checking'}.", ''
    else:
        text = f'{n} pieces of gear need attention.'
        hint = ', '.join(f"{name} ({i['what']})" for name, i in zip(names, items)) + (f' and {n - len(items)} more.' if n > len(items) else '.')
    return notice(text, url_for('gear.index'), 'Open Gear', hint=hint, count=n)


def _strava_gear_sql():
    from services import page_facts, strava_gear
    return strava_gear.pending_sql(page_facts.OWNER_SQL)


@source('strava_gear', TODO, sql={'stravaGear': _strava_gear_sql}, feature='gear', pages=('gear.index', 'import_rides.review'))     # both say it too
def _strava_gear(facts):
    """Bikes a Strava export named that aren't matched to the athlete's yet (services/strava_gear.py)."""
    n = facts['stravaGear']
    if n:
        return notice(f"{n} bike{'' if n == 1 else 's'} from your Strava export to match.", url_for('gear.strava_page'), 'Match it' if n == 1 else 'Match them',
                      count=n, hint=f"Select which of your bikes {'it' if n == 1 else 'each one'} is, and its rides get that bike.")


def _garmin_gear_sql():
    from services import garmin_gear, page_facts
    return garmin_gear.pending_sql(page_facts.OWNER_SQL)


@source('garmin_gear', TODO, sql={'garminGear': _garmin_gear_sql}, feature='gear', pages=('gear.index',))
def _garmin_gear(facts):
    """Gear from Garmin Connect that isn't matched to the athlete's yet, while Headwind uses it (services/garmin_gear.py)."""
    n = facts['garminGear']
    if n:
        return notice(f"{n} piece{'' if n == 1 else 's'} of gear from Garmin Connect to match.", url_for('gear.garmin_page'), 'Match it' if n == 1 else 'Match them',
                      count=n, hint=f"Select which of your gear {'it' if n == 1 else 'each one'} is, and its activities get that gear.")


def _garmin_again_sql():
    from services import page_facts, reimport
    return f"""SELECT json_object('n', ({reimport.garmin_again_sql(page_facts.OWNER_SQL)}), 'full', garminSyncMode = 'full',
                                  'signIn', garminSignInNeeded IS NOT NULL, 'garminEmail', COALESCE(garminEmail, '') <> '',
                                  'garminPassword', COALESCE(garminPassword, '') <> '',
                                  'running', EXISTS (SELECT 1 FROM Job WHERE state IN ('queued', 'running') AND kind = 'garmin_changes_check'
                                                     AND json_extract(args, '$.whole'))) FROM Settings WHERE id=1"""


@source('garmin_again', TODO, sql={'garminAgain': _garmin_again_sql})
def _garmin_again(facts):
    """Activities an older Headwind saved with a sensor or the GPS out of step, which a full re-sync with Garmin puts right at once and the
    daily check a few at a time (services/reimport.out_of_step). To review's card has the button. Not while signed out of Garmin, or while
    a full re-sync is at it: none to show, but Not now is remembered."""
    from services import garmin
    s = json.loads(facts['garminAgain'] or '{}')
    n = s.get('n')
    if not n or not s['full'] or not garmin.connected(s):
        return None
    return notice(f"{n:,} activit{'y has' if n == 1 else 'ies have'} data at the wrong time.", url_for('import_rides.review', _anchor='out-of-step'),
                  'Correct it' if n == 1 else 'Correct them', count=0 if s['signIn'] or s['running'] else n, left=n,
                  hint=f"An older Headwind saved the heart rate, cadence, altitude or GPS track incorrectly. A full re-sync with Garmin corrects {'it' if n == 1 else 'all of them'}.")


@source('leftover', TODO)
def _leftover(facts):
    """Athletes left from the mode with several (services/whose.leftovers): the owner's profile moves or deletes them."""
    n = facts['leftovers']
    if n and facts['ownerId'] is not None:
        return notice(f"{n} other athlete{'' if n == 1 else 's'} still here.", url_for('riders.detail', rid=facts['ownerId'], _anchor='leftovers'),
                      'Open Profile', count=n, hint='Each Headwind is now for one person, thus no page shows them. On your profile, move them to '
                                                    'their own Headwind, or delete them.')


@source('import_again', TODO)
def _import_again(facts):
    """A release advises importing the Strava export again (services/strava_export.advice), until it is, or Not now on the Import page's card.
    Not now here goes by how many releases have advised it, not the count, which is always 1: the next one that does brings it back."""
    from services import strava_export
    if facts['reimportAdvised']:
        return notice('Import your Strava export again to get more data.', url_for('import_rides.index', _anchor=f"advice-{facts['ownerId']}"),
                      'Open Import', left=len(strava_export.REIMPORT_ADVISED) + 1,
                      hint='Headwind now reads more from it than at the last import. The Import page shows what it adds.')


@source('update', INFO)
def _update(facts):
    """A newer Headwind on the release channel (services/update_check.py). Its Not now is by version, and hides it on the dashboard too."""
    from services import update_check
    n = update_check.notice(facts['updateNotice'])
    if not n:
        return None
    if n['channel'] == 'dev':
        text = Markup('There is a newer <code>:dev</code> build{}.').format(f": {n['detail']}" if n['detail'] else '')
    else:
        text = Markup('<strong>Headwind {}</strong> is available. You have {}.').format(n['latest'], n['current'])
    return notice(text, n['url'], 'What changed' if n['channel'] == 'dev' else "What's new", external=True,
                  hint=Markup('To update, run <code>docker compose pull &amp;&amp; docker compose up -d</code> in the folder with your '
                              '<code>docker-compose.yml</code>.'),
                  put_away={'url': url_for('settings.update_dismiss'), 'label': 'Not now', 'fields': {'latest': n['latest']}})


@source('startup', INFO)
def _startup(facts):
    """Start-up repairs nobody has looked at yet (services/tasks.unseen_startup). Opening Tasks is seeing them; the demo has no Status and logs page."""
    from services import demo
    n = facts['startupUnseen']
    if n and not demo.enabled():
        return notice(f"Headwind ran {n} start-up repair{'' if n == 1 else 's'} on your data after the update.", url_for('tasks.index', _anchor='startup'),
                      'See what changed', count=n, hint='Settings → Status and logs shows what each one did.')


# ---------- reading them ----------

DISMISSED_SQL = 'SELECT json_group_object(key, json_array("count", at)) FROM NoticeDismissed'


def frame_sql():
    """{column: SELECT} of all the sources and of what was put away, for services/page_facts' statement."""
    out = {'noticesDismissed': DISMISSED_SQL}
    for s in SOURCES.values():
        out.update({col: sql() if callable(sql) else sql for col, sql in s.sql.items()})
    return out


def _here(n, pages):
    """Whether this page is the notice's own: one of its source's pages, or where its action goes (the same path, with at least its query)."""
    from urllib.parse import parse_qsl, urlsplit
    if request.endpoint in pages:
        return True
    to = urlsplit(n['action']['url'] or '')
    return not n['action']['external'] and to.path == request.path and all(request.args.get(k) == v for k, v in parse_qsl(to.query))


def _hidden(n, dismissed):
    """Whether Not now still hides the notice from the bar."""
    if n['key'] not in dismissed:
        return False
    kept, at = dismissed[n['key']]
    if n['level'] == BROKEN:
        return datetime.fromisoformat(at).replace(tzinfo=timezone.utc) + BROKEN_FOR > datetime.now(timezone.utc)
    return n['left'] <= kept


def _signed_in():
    """A web session, or a phone's token (device_auth.verify, on the phone API's paths only)."""
    return bool(session.get('logged_in') or 'device_id' in g)


def current():
    """Every notice there is for the owner, in order, each with its key, level, hidden (put away with Not now) and here (this is its own
    page). [] with nobody signed in, or before the tables are made."""
    from services import features, page_facts
    facts = page_facts.get() if _signed_in() else None
    if not facts or 'noticesDismissed' not in facts.keys():
        return []
    dismissed = json.loads(facts['noticesDismissed'] or '{}')
    out, asked = [], set()
    for s in SOURCES.values():
        try:
            if s.feature and not features.on(s.feature):
                continue
            got = s.read(facts) or []
            for n in [got] if isinstance(got, dict) else got:
                n = {**n, 'key': n['key'] or s.key, 'level': s.level}
                out.append({**n, 'hidden': _hidden(n, dismissed), 'here': _here(n, s.pages)})
            asked.add(s.key)
        except Exception:                               # a notice must never break a page
            log.warning('The notice %s was left out', s.key, exc_info=True)
    _settle(dismissed, out, asked)
    return sorted((n for n in out if n['count']), key=lambda n: (n['key'] != UPDATING, LEVELS.index(n['level'])))


def bar():
    """The notices the bar shows on this page: not those put away, nor those whose own page this is."""
    try:
        return [n for n in current() if not n['hidden'] and not n['here']]
    except Exception:
        log.warning('No notices bar', exc_info=True)
        return []


def in_full(db, rider_id):
    """current(), once the counts the bar can be behind on (the sport's and merged gear's) are brought up to date, which can write: for the
    dashboard's list and the phone's."""
    from services import checks, page_facts
    before = db.total_changes
    checks.refresh(db, rider_id)
    if db.total_changes != before:
        page_facts.forget()
    return current()


# ---------- the phone apps ----------

def _plain(text):
    """A notice's words without the web's markup."""
    return text.striptags() if isinstance(text, Markup) else text


def for_phone(db, rider_id):
    """GET /api/v1/notices (routes/api_v1.py has its shape): the dashboard's list, and the News page's. mark is what the page's form for
    putting it away would send back: how many were waiting, the version, or the newest item."""
    from services import news
    found = in_full(db, rider_id)
    out = []
    for n in found:
        own = n['put_away']
        out.append({'key': n['key'], 'level': n['level'], 'text': _plain(n['text']), 'hint': _plain(n['hint']), 'count': n['count'], 'hidden': n['hidden'],
                    'action': n['action'],
                    'away': {'label': own['label'] if own else 'Not now', 'mark': str(next(iter(own['fields'].values())) if own else n['left'])}})
    return {'count': sum(not n['hidden'] for n in found), 'notices': out,
            'news': [{'id': r['id'], 'kind': r['kind'], 'title': r['title'], 'body': r['body'], 'at': r['at'], 'seen': r['seenAt'] is not None}
                     for r in news.listing(db)]}


def _update_away(db, mark):
    from services import update_check
    update_check.dismiss(db, mark[:64])


def _news_away(db, mark):
    from services import news
    news.dismiss(db, int(mark))


PUT_AWAY = {'update': _update_away, 'news': _news_away}         # the sources with a put_away of their own


def put_away_from_phone(db, key, mark):
    """The phone's Not now or Dismiss: key, and the mark its list gave. Raises ValueError for a mark that isn't one."""
    from services import page_facts
    if not mark:
        raise ValueError('no mark')
    if key in PUT_AWAY:
        PUT_AWAY[key](db, mark)
    else:
        put_away(db, key, int(mark))
    page_facts.forget()


# ---------- Not now ----------

def ensure_schema(db):
    """NoticeDismissed (database step 61). Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS NoticeDismissed (
        key   TEXT PRIMARY KEY,                         -- the notice's: check:uplift, leftover, ...
        count INTEGER NOT NULL,                         -- how many were waiting then: it's back on the bar with more. Falls as they're answered
        at    TEXT NOT NULL DEFAULT (datetime('now'))
    )''')


def put_away(db, key, seen=None):
    """Not now: the notice is off the bar until more are waiting than now, or than the page it was pressed on said (seen: one that arrived
    since brings it back). Commits. Returns False when there's no such notice."""
    n = next((n for n in current() if n['key'] == key and not n['put_away']), None)
    if not n:
        return False
    db.execute('''INSERT INTO NoticeDismissed (key, "count") VALUES (?, ?)
                  ON CONFLICT(key) DO UPDATE SET "count"=excluded."count", at=datetime('now')''',
               [key, n['left'] if seen is None else max(0, min(seen, n['left']))])
    db.commit()
    return True


def _settle(dismissed, found, asked):
    """What was put away follows what is left: fewer waiting lowers the kept count, so new ones aren't hidden in place of those answered, and
    none drops the row. Only for sources that answered (asked). A write only when something fell, on a connection of its own that doesn't
    wait: a page never waits for an import to finish, and the next page settles it instead."""
    left = {n['key']: n for n in found}
    writes = []
    for key, (kept, _) in dismissed.items():
        if key.partition(':')[0] not in asked:
            continue
        n = left.get(key)
        if not n or not n['left']:
            writes.append(('DELETE FROM NoticeDismissed WHERE key=? AND "count"=?', [key, kept]))
        elif n['left'] < kept and n['level'] != BROKEN:
            writes.append(('UPDATE NoticeDismissed SET "count"=? WHERE key=? AND "count"=?', [n['left'], key, kept]))
    if not writes:
        return
    from flask import current_app
    db = sqlite3.connect(current_app.config['DATABASE'], timeout=0)
    try:
        for sql, args in writes:                        # only the count that was read: Not now may have been pressed again since
            db.execute(sql, args)
        db.commit()
    except sqlite3.OperationalError:
        log.debug('What was put away not settled yet', exc_info=True)
    finally:
        db.close()
