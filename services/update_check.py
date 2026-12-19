"""The update check (docs/RELEASING.md): whether a newer Headwind is out on the release channel you follow, once a day in the background, and
straight away from Settings → This server → Check for update. A newer one is a notice at the top of every page until you update, or press Not
now for that version.

What counts as newer goes by the channel (versions.CHANNELS, Settings.releaseChannel, else the running build's own):
- stable: the newest published GitHub Release without a suffix, against the version running;
- beta: the newest published Release of any kind, against the version running;
- dev: the newest :dev image, the commit of the last successful image build from the dev branch, against the commit this build is from. A
  build that doesn't say its commit (from source, or a docker build of your own) can't be compared, and says so.

UpdateCheck keeps the last answer, so pages read it from the database (page_facts) and never wait on GitHub. Never in demo mode, which is
shut off from the network. Settings → This server → Check every day turns the background check off (UpdateCheck.off); the button still works.
"""
import json
import logging
from datetime import datetime, timedelta, timezone

from services import jobs, versions

log = logging.getLogger(__name__)

RELEASES_REPO = 'AtomBrake/headwind'       # this repo's releases: each v<version> tag builds the image and its GitHub Release (.github/workflows/docker.yml)
API = f'https://api.github.com/repos/{RELEASES_REPO}'
HEAD = {'User-Agent': 'Headwind', 'Accept': 'application/vnd.github+json'}
TIMEOUT = 8
EVERY = timedelta(days=1)
RETRY = timedelta(hours=6)                  # after GitHub couldn't be reached
WAKE = jobs.Wake('update_check')            # a channel change, or Check every day turned on, asks again now (the loop in app.py)


def ensure_schema(db):
    """UpdateCheck, the last check's answer and the daily check's switch. Every start (database._ensure_service_tables). Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS UpdateCheck (
        id        INTEGER PRIMARY KEY CHECK (id = 1),
        off       INTEGER NOT NULL DEFAULT 0,   -- 1: no daily check (Settings → This server → Check every day)
        checkedAt TEXT,                         -- the last check, whatever came of it (UTC, ISO)
        running   TEXT,                         -- what was running then (running()): a notice for another build is stale
        channel   TEXT,                         -- the channel it followed
        latest    TEXT,                         -- the newest that channel offers: a version, or a :dev build's short commit
        url       TEXT,                         -- its notes on GitHub, or for :dev the changes since this build
        newer     INTEGER NOT NULL DEFAULT 0,   -- 1: latest is newer than what's running
        detail    TEXT,                         -- a line more: how many changes a :dev build is ahead, or why there's nothing to offer
        error     TEXT,                         -- why the check failed; NULL when it went well
        dismissed TEXT                          -- the latest someone pressed Not now on: no notice for it, but one for anything newer
    )''')
    db.execute('INSERT OR IGNORE INTO UpdateCheck (id) VALUES (1)')


# ---------------------------------------------------------------- which channel, what's running

def channel(s):
    """The channel the check follows: Settings.releaseChannel (s, the Settings row, or None), or else the running build's own: a :dev build's
    is dev, a version with a suffix beta, one without stable."""
    from version import __version__
    chosen = s['releaseChannel'] if s is not None and 'releaseChannel' in s.keys() else None
    if chosen in versions.CHANNELS:
        return chosen
    return 'dev' if versions.build()['kind'] == 'dev' else versions.channel_of(__version__)


def running(build=None):
    """The version running, and for a build that says its commit, the commit: '1.0.0-beta.5+af20858c1234'."""
    from version import __version__
    b = build or versions.build()
    return f"{__version__}+{b['commit']}" if b.get('commit') else __version__


# ---------------------------------------------------------------- asking GitHub

def _json(get, url, **params):
    r = get(url, params=params or None, timeout=TIMEOUT, headers=HEAD)
    r.raise_for_status()
    return r.json()


def _published(get):
    """[(version, notes page)] of this repo's published GitHub Releases. A Release is published only once its images are pushed (docker.yml),
    so a version isn't offered before it can be pulled. Until the first Release, the tags."""
    found = [(x.get('tag_name'), x.get('html_url')) for x in _json(get, f'{API}/releases', per_page=100)
             if isinstance(x, dict) and not x.get('draft')]
    found = [(versions.clean(t), url) for t, url in found if versions.key(t)]
    if found:
        return found
    tags = [t.get('name') for t in _json(get, f'{API}/tags', per_page=100) if isinstance(t, dict)]
    return [(versions.clean(t), f'https://github.com/{RELEASES_REPO}/releases/tag/{t}') for t in tags if versions.key(t)]


class _NotOnGitHub(Exception):
    pass


def _newest_dev(commit, get):
    """{latest, url, newer, detail} for the dev channel: the commit of the last successful image build from the dev branch (the :dev image
    is pushed by that run, so it can be pulled), against this build's commit."""
    runs = _json(get, f'{API}/actions/workflows/docker.yml/runs', branch='dev', status='success', per_page=1).get('workflow_runs') or []
    head = runs[0].get('head_sha') if runs and isinstance(runs[0], dict) else None
    if not head:
        return {'latest': None, 'url': None, 'newer': False, 'detail': 'No :dev image has been built yet'}
    out = {'latest': head[:7], 'url': f'https://github.com/{RELEASES_REPO}/commit/{head}'}
    if not commit:
        return {**out, 'newer': False,
                'detail': "This copy doesn't say which commit it was built from, so it can't be compared with the :dev image"}
    if head.startswith(commit) or commit.startswith(head):
        return {**out, 'newer': False, 'detail': None}
    r = get(f'{API}/compare/{commit}...{head}', timeout=TIMEOUT, headers=HEAD)
    if getattr(r, 'status_code', 200) == 404:          # a commit GitHub hasn't got: built from changes of your own
        raise _NotOnGitHub
    r.raise_for_status()
    cmp = r.json()
    status, ahead = cmp.get('status'), cmp.get('ahead_by') or 0
    if status in ('identical', 'behind'):               # behind: this build is newer than the last image (one still building, or your own)
        return {**out, 'newer': False, 'detail': None}
    # ahead, or diverged: the dev branch went another way since (a history rewrite); either way the image is one this build isn't
    return {**out, 'newer': True, 'url': cmp.get('html_url') or out['url'],
            'detail': f"{ahead} change{'' if ahead == 1 else 's'} since yours" if ahead else 'The dev branch has moved on since yours'}


def check(chan, get=None, build=None):
    """Ask GitHub what the channel offers now. Never raises: {current, channel, image, kind, commit, running, latest, url, newer, detail,
    error}, where error says why GitHub couldn't answer and detail why there's nothing to offer (no stable release yet)."""
    from version import __version__ as current
    if get is None:
        import requests
        get = requests.get
    b = build or versions.build()
    out = {'current': current, 'channel': chan, 'image': versions.IMAGE_TAG[chan], 'kind': b['kind'], 'commit': b.get('commit'),
           'running': running(b), 'latest': None, 'url': None, 'newer': False, 'detail': None, 'error': None}
    try:
        if chan == 'dev':
            return {**out, **_newest_dev(b.get('commit'), get)}
        found = _published(get)
    except _NotOnGitHub:
        return {**out, 'detail': "This build's commit isn't on GitHub, so it can't be compared with the :dev image"}
    except Exception:
        log.warning('Update check failed', exc_info=True)
        return {**out, 'error': 'Could not reach GitHub'}
    if not found:
        return {**out, 'error': 'No releases found'}
    latest = versions.newest([v for v, _ in found], chan)
    if not latest:
        return {**out, 'detail': 'No stable release yet'}
    mine = versions.key(current)
    # a :dev build runs version.py's version plus later commits, so a release of that same version isn't newer, only a later one
    return {**out, 'latest': latest, 'url': dict(found).get(latest), 'newer': bool(mine and versions.key(latest) > mine)}


# ---------------------------------------------------------------- kept in UpdateCheck

def now():
    return datetime.now(timezone.utc)


_EMPTY = {'id': 1, 'off': 0, 'checkedAt': None, 'running': None, 'channel': None, 'latest': None, 'url': None, 'newer': 0, 'detail': None,
          'error': None, 'dismissed': None}


def state(db):
    """The UpdateCheck row as a dict; before it's made, an empty one. Only reads: a write here would hold the request's transaction open,
    and WAKE.set, on a connection of its own, would wait on it."""
    try:
        r = db.execute('SELECT * FROM UpdateCheck WHERE id=1').fetchone()
    except Exception:                       # no table yet
        return dict(_EMPTY)
    return dict(r) if r else dict(_EMPTY)


def save(db, res, at=None):
    """Keep a check's answer. Commits."""
    ensure_schema(db)
    db.execute('''UPDATE UpdateCheck SET checkedAt=?, running=?, channel=?, latest=?, url=?, newer=?, detail=?, error=? WHERE id=1''',
               [(at or now()).isoformat(timespec='seconds'), res['running'], res['channel'], res['latest'], res['url'],
                1 if res['newer'] else 0, res['detail'], res['error']])
    db.commit()


def run(db, get=None):
    """Check the channel the Settings choose and keep the answer. Never raises; returns check's answer."""
    s = db.execute('SELECT * FROM Settings WHERE id=1').fetchone()
    res = check(channel(s), get=get)
    save(db, res)
    return res


def forget(db):
    """Drop the last answer, so no notice stays up for a channel or a build it wasn't about. Keeps off and dismissed. Commits."""
    ensure_schema(db)
    db.execute('UPDATE UpdateCheck SET checkedAt=NULL, running=NULL, channel=NULL, latest=NULL, url=NULL, newer=0, detail=NULL, error=NULL '
               'WHERE id=1')
    db.commit()


def forget_if_stale(db):
    """At start: an answer about another build (this one was just updated) or another channel is dropped, and due() asks again. Commits."""
    st = state(db)
    if st['checkedAt'] and (st['running'] != running() or st['channel'] != channel(db.execute('SELECT * FROM Settings WHERE id=1').fetchone())):
        forget(db)


def due(db, when=None):
    """Whether the background check should ask now: never while it's off or in demo mode; at once with no answer kept; else a day after the
    last, or six hours after one that couldn't reach GitHub."""
    from services import demo
    if demo.enabled():
        return False
    st = state(db)
    if st['off']:
        return False
    if not st['checkedAt']:
        return True
    return datetime.fromisoformat(st['checkedAt']) + (RETRY if st['error'] else EVERY) <= (when or now())


def set_off(db, off):
    """Settings → This server → Check every day. Turned on, the loop asks straight away. Commits."""
    ensure_schema(db)
    db.execute('UPDATE UpdateCheck SET off=? WHERE id=1', [1 if off else 0])
    db.commit()
    if not off:
        WAKE.set()


def dismiss(db, latest):
    """Not now on the notice: none for this version (or :dev build) again; a newer one brings it back. Commits."""
    ensure_schema(db)
    db.execute('UPDATE UpdateCheck SET dismissed=? WHERE id=1', [latest])
    db.commit()


def describe(st):
    """The last answer in a line, for Settings and the Tasks page: 'Up to date: 1.0.0-beta.5 is the newest beta.'"""
    chan = st.get('channel')
    if st.get('error'):
        return f"{st['error']}."
    if not st.get('checkedAt'):
        return 'Not checked yet.'
    if st.get('newer'):
        if chan == 'dev':
            return f"A newer :dev build is out ({st['latest']}{', ' + st['detail'] if st.get('detail') else ''})."
        return f"Headwind {st['latest']} is out."
    if st.get('detail'):
        return f"{st['detail']}."
    if chan == 'dev':
        return f"Up to date with the newest :dev build ({st['latest']})."
    return f"Up to date: {st['latest']} is the newest {chan} release." if st.get('latest') else 'Up to date.'


# The notice at the top of every page, read in services/page_facts' one statement: the kept answer when it's newer, the check is on and
# nobody said Not now to it. notice() makes sure it's about the version running.
NOTICE_SQL = ("SELECT json_object('latest', latest, 'url', url, 'channel', channel, 'running', running, 'detail', detail) FROM UpdateCheck "
              'WHERE id=1 AND newer=1 AND off=0 AND latest IS NOT dismissed')


def notice(raw):
    """The notice from NOTICE_SQL's value: {latest, url, channel, detail, image, current}, or None. Nothing in demo mode, and nothing about a
    build other than this one's version (the worker drops those at start: forget_if_stale)."""
    from services import demo
    from version import __version__
    if not raw or demo.enabled():
        return None
    try:
        n = json.loads(raw)
    except ValueError:
        return None
    if not n.get('latest') or (n.get('running') or '').split('+')[0] != __version__ or n.get('channel') not in versions.CHANNELS:
        return None
    return {**n, 'image': versions.IMAGE_TAG[n['channel']], 'current': __version__}


def notice_now(db):
    """notice() read on its own, for a request without page facts."""
    try:
        r = db.execute(NOTICE_SQL).fetchone()
    except Exception:                       # before the table is made
        return None
    return notice(r[0] if r else None)
