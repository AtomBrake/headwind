"""Instant sync between friends: when something happens here that a friend is waiting on, their Headwind is told to sync us now, not left to
find it at its next timed sync (Settings.friendSyncInterval).

A nudge is POST /api/nudge on the friend's Headwind (routes/friends.nudged), with the X-Feed-Token they gave us and an empty JSON body: "sync me
now" and nothing else. It queues their normal sync of us, so /api/feed stays the one way data travels.

To add a trigger, one line where the change is made, before its commit (the nudge then goes or stays with the change):

    nudge.send(db, friend_ids)                              # these friends (Friend.id)
    nudge.send(db, nudge.holding(db, token_ids))            # the friends who hold these codes of ours (FeedToken.id)
    nudge.activities(db, rider_id)                          # everyone we share activities with: one was added, deleted or cropped

Where the change removes the rows that say whom to tell (leaving, deleting), read the ids first: a queued nudge keeps them itself.

Only something a person did here, or an activity that arrived here, sends one. A sync of a friend never may (routes/friends._do_ride_sync and what
it calls: challenges.store_from_friend, connect.store_from_friend, suggestions.receive, challenge_invites.store_join, ...), or two Headwinds could nudge each other for
ever.

Which friend holds which code is FeedToken.friendId (services/feed_tokens.tie). A code not tied yet, or a friend's on an older Headwind, gets no
nudge, and one that can't be delivered isn't tried again: the timed sync brings the change, as it did before there were any.

Sent by the worker, so no page waits on a friend's Headwind. A job waits SETTLE seconds before it sends, and a change made meanwhile needs no job
of its own (_covered), so changes close together make one nudge. The activities' job also waits for an import, a restore or a change to many
activities to finish (jobs.AFTER_TURN)."""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from services import jobs

log = logging.getLogger(__name__)

KIND = 'friend_nudge'
ACTIVITIES = 'friend_nudge_activities'
SETTLE = 3                      # seconds a nudge waits for more changes
TIMEOUT = 10                    # seconds a friend's Headwind has to answer
LIMIT, WINDOW_MIN = 6, 10       # the syncs one friend's nudges may start here: this many in this many minutes


# ── Whom to tell ──

def holding(db, token_ids):
    """The friends who hold these codes of ours, by Friend.id, as far as we know (services/feed_tokens.tie); only live codes."""
    ids = sorted(set(token_ids))
    return [r[0] for r in db.execute(
        f'''SELECT DISTINCT f.id FROM FeedToken t JOIN Friend f ON f.id = t.friendId WHERE t.id IN ({','.join('?' * len(ids))})
            AND t.revokedAt IS NULL AND t.pending=0 AND t.paused=0''', ids)]


def sharing(db, *what):
    """The friends whose code from us shares any of what ('shareActivities', 'shareSegments')."""
    return holding(db, [r[0] for r in db.execute(f"SELECT id FROM FeedToken WHERE {' OR '.join(f'{w}=1' for w in what)}")])


# ── Sending ──

def send(db, friend_ids, kind=KIND):
    """Queue a nudge to these friends. Never raises. Commits only when the caller isn't in a transaction of its own (jobs.enqueue)."""
    try:
        ids = set(friend_ids) - {None}
        if not ids or not _on():
            return
        ids -= _covered(db, kind)
        if ids:
            jobs.enqueue(db, kind, {'friends': sorted(ids)}, once=False)
    except Exception:
        log.warning('Could not queue a nudge to friends: they get the change at their next timed sync', exc_info=True)


def activities(db, rider_id):
    """An activity of rider_id's was added, deleted or changed: tell the friends we share activities with. Nothing for anyone but the owner, whose
    activities are the only ones a code shares. Never raises."""
    try:
        from services.whose import owner_rider_id
        if rider_id is not None and rider_id == owner_rider_id():
            send(db, sharing(db, 'shareActivities'), ACTIVITIES)
    except Exception:
        log.warning('Could not queue a nudge to friends: they get the change at their next timed sync', exc_info=True)


def _on():
    """Whether friends are in use here: not in the demo, nor with Friends turned off in Settings."""
    from services import demo, features
    from services.whose import owner_rider_id
    owner = owner_rider_id()
    return not demo.enabled() and (owner is None or features.on('friends', owner))


def _covered(db, kind):
    """The friends a job already on its way will tell of a change made now: it hasn't sent yet. An activities job still queued may be waiting
    for a long import, so it covers only another change to activities."""
    out = set()
    for r in db.execute("SELECT kind, args, state, progress FROM Job WHERE kind IN (?, ?) AND state IN ('queued', 'running')", [KIND, ACTIVITIES]):
        if json.loads(r['progress'] or '{}').get('sending') or (r['kind'] != kind and r['kind'] == ACTIVITIES and r['state'] == 'queued'):
            continue
        out.update(json.loads(r['args'])['friends'])
    return out


@jobs.handler(KIND, quick=True)
def _send_job(job):
    from database import get_db
    from services import peer_http
    db = get_db()
    time.sleep(SETTLE)
    # From here on a change needs a job of its own. Written before anything is sent, and it waits for the write lock, so a change that counted on
    # this job is committed by now and in the feed they read.
    jobs.progress(db, job['id'], sending=True)
    ids = job['args']['friends']
    friends = [(f['name'], f['url'], f['token'], peer_http.only(f)) for f in db.execute(
        f"SELECT name, url, token, publicOnly FROM Friend WHERE id IN ({','.join('?' * len(ids))})", ids) if f['url'] and f['token']]
    if not friends:
        return

    def post(friend):
        name, url, token, only = friend
        try:
            status, _ = peer_http.post_peer(url.rstrip('/') + '/api/nudge', {'User-Agent': 'Headwind/1.0', 'X-Feed-Token': token}, {}, timeout=TIMEOUT, **only)
        except Exception as e:
            return f'{name}: no answer ({e.__class__.__name__})'
        return f"{name}: {'told' if status == 200 else 'an older Headwind' if status == 404 else f'HTTP {status}'}"
    with ThreadPoolExecutor(max_workers=min(8, len(friends))) as pool:       # at once, so one that's offline holds nobody else up
        log.info('Nudged friends to sync. %s', '; '.join(pool.map(post, friends)))


@jobs.handler(ACTIVITIES, quick=True, after_turn=True)
def _send_activities_job(job):
    _send_job(job)


# ── Receiving ──

def receive(db, token_row):
    """A friend's Headwind, reading us with this live code, asks to be synced now. Returns the HTTP status: 200 whether or not a sync was
    needed, 429 past LIMIT. Their timed sync still brings what a refused one was about."""
    friend = db.execute('SELECT id, name FROM Friend WHERE id=?', [token_row['friendId']]).fetchone() if token_row['friendId'] else None
    if not friend:                          # we don't follow them, or can't tell yet that it's them
        return 200
    s = db.execute('SELECT friendSyncInterval FROM Settings WHERE id=1').fetchone()
    if s and s[0] is not None and s[0] <= 0:                    # timed sync off: only when asked to here
        return 200
    # One still queued reads their feed after now, so it brings the change. One running may have read it before the change: another goes behind it.
    mine = "kind='friend_sync' AND json_extract(args, '$.friend')=?"
    if db.execute(f"SELECT 1 FROM Job WHERE {mine} AND state='queued'", [friend['id']]).fetchone():
        return 200
    n = db.execute(f"SELECT COUNT(*) FROM Job WHERE {mine} AND json_extract(args, '$.nudged')=1 "
                   f"AND datetime(createdAt) > datetime('now', '-{WINDOW_MIN} minutes')", [friend['id']]).fetchone()[0]
    if n >= LIMIT:
        log.info('Nudge from "%s" refused: %d syncs in %d minutes already', friend['name'], n, WINDOW_MIN)
        return 429
    jobs.enqueue(db, 'friend_sync', {'friend': friend['id'], 'name': friend['name'], 'nudged': True}, once=False)
    return 200
