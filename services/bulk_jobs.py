"""A change to many activities at once, from any page that makes one: the activity lists' selection bar and "change the type of all results",
the same answer to a check for many (the lists, To review's climbs), what Garmin deleted or changed, and the blips.

Up to INLINE activities it's done while the page waits (as is one that only writes a column or two each, however many: slow=False). More than
that it's a job for the worker (KIND, services/jobs.py): deleting, a new type, another recording or new heights each match the activity's segments again and
rewrite its recording, so hundreds would keep the page waiting for minutes on a small machine. The pill at the top of every page
(routes/tasks.background) and Settings → Status and logs say how far it has got, then what it did, in the words the page would have said.

Each activity is committed on its own either way, so a sync can write between two of them, and one cut short keeps what it did. They're
made one at a time, in the order they were asked for, and take turns with imports and restores, which write the same activities
(jobs.IN_TURN)."""
import json
import logging
import time
from datetime import datetime, timedelta, timezone

from services import jobs

log = logging.getLogger(__name__)

KIND = 'bulk_change'
INLINE = 10             # activities a page waits for
MAX_IDS = 5000
KEEP_HOURS = 24         # how long a finished one is offered in the pill, unless it's opened or dismissed first


def n_text(n):
    return f"{n:,} activit{'y' if n == 1 else 'ies'}"


WAITS_FOR = {'import': 'the import', 'import_folder': 'the import folder', 'bin_restore': 'the restore', KIND: 'a change to many activities',
             'update_repairs': 'the corrections after the update'}


def waits_for(db, job_id=None):
    """In words, what a queued job that takes its turn (jobs.IN_TURN) waits for, or None. job_id: see jobs.ahead."""
    return WAITS_FOR.get(jobs.ahead(db, job_id))


def _overlaps(db, ids):
    """Whether a change still to be made has any of these activities: a later one to them has to come after it, however few they are."""
    ids = set(ids)
    return any(ids & set(json.loads(r[0])['args']['ids'])
               for r in db.execute("SELECT args FROM Job WHERE kind=? AND state IN ('queued', 'running')", [KIND]))


def submit(db, what, args, label, back, slow=True):
    """Make a change (what: one of DO's, args its own, with 'ids') now, or queue it when it's slow and there are more than INLINE (or one
    still to be made has any of the same activities: it goes after that). label: what it's doing, in words ("Deleting 40 activities"); back: the page to return to when it's done. Returns (text, flash category). Raises ValueError
    for args the change can't take, before anything is queued."""
    args = {**args, 'ids': list(dict.fromkeys(args['ids']))[:MAX_IDS]}
    if what == 'list':
        from services import bulk
        bulk.check(**{k: v for k, v in args.items() if k not in ('ids', 'how')})
    if (not slow or len(args['ids']) <= INLINE) and not _overlaps(db, args['ids']):
        return DO[what](db, args, None)
    db.commit()                                         # so enqueue commits the job
    after = waits_for(db)
    jobs.enqueue(db, KIND, {'what': what, 'args': args, 'label': label, 'back': back}, once=False)
    start = f"Headwind does this in the background{f', after {after}' if after else ''}"
    return (f'{label}. {start}. You can leave this page. The top of every page shows the progress, and then the result.'), 'success'


@jobs.handler(KIND)
def _job(job):
    from database import get_db
    from services import tasks
    db, a = get_db(), job['args']
    total = len(a['args']['ids'])
    at = {'done': 0, 'said': time.monotonic()}
    jobs.progress(db, job['id'], done=0, total=total)

    def on_each(done):
        at['done'] = done
        if time.monotonic() - at['said'] >= 0.5:
            jobs.progress(db, job['id'], done=done)
            at['said'] = time.monotonic()
    with tasks.run(db, KIND, a['label']) as t:
        try:
            text, category = DO[a['what']](db, a['args'], on_each)
        except Exception:
            db.rollback()                               # the one it stopped at: those before it are committed
            jobs.progress(db, job['id'], done=at['done'])
            raise
        t.result = text
    jobs.progress(db, job['id'], done=total, text=text, category=category)


# ---------- the changes: each (db, args, on_each) -> (what was done, flash category) ----------

def _push(nutrition_only=False):
    """Once for the lot, not per activity."""
    try:
        from services.mqtt import push_later
        push_later(nutrition_only=True) if nutrition_only else push_later()      # the nutrition sensors too
    except Exception:
        log.warning('Home Assistant update after a bulk change failed', exc_info=True)


def _list(db, args, on_each):
    """services/bulk.apply's actions."""
    from services import bulk
    action = args['action']
    res = bulk.apply(db, **args, on_each=on_each)
    db.commit()
    if 'ride' in res['kinds'] or action == 'delete':
        _push()
    elif 'workout' in res['kinds']:
        _push(nutrition_only=True)
    verb = {'delete': 'Deleted', 'sport': 'Changed the type of', 'bike': 'Set the bike on', 'kit': 'Set the gear on',
            'rename': 'Renamed', 'commute': 'Marked', 'uplift': 'Marked', 'recording': 'Changed to the other recording for'}[action]
    msg = f"{verb} {n_text(res['done'])}{_as(args)}."
    friends, no_lifts, same = res['friends'], res['no_lifts'], res['same']
    alone, several = res['alone'], res['several']
    others = res['skipped'] - friends - no_lifts - same - alone - several
    if same:
        msg += f" {same:,} {'was' if same == 1 else 'were'} already correct."
    if others:
        msg += f" {others:,} could not be changed" + {'bike': ' (only rides take a bike)', 'kit': ' (rides take a bike, not other gear)',
                                                    'uplift': ' (only rides outdoors and ski days can be uplift days)'}.get(action, '') + '.'
    if alone:
        msg += f" {alone:,} did not change, because {'it has' if alone == 1 else 'they have'} no other recording."
    if several:
        msg += (f" {several:,} did not change, because {'it has' if several == 1 else 'they have'} more than one other recording. Open "
                f"{'it' if several == 1 else 'them'} to select the recording.")
    if no_lifts:
        msg += (f" {no_lifts:,} had no climb that looks like a lift. Open {'it' if no_lifts == 1 else 'them'} to select the climbs that you did "
                'in a lift or a van.')
    if friends:
        whose = 'is the activity of a friend' if friends == 1 else 'are the activities of friends'
        msg += f" {friends:,} {whose}. Only the friend can change {'it' if friends == 1 else 'them'}, on their own Headwind."
    return msg, 'success'


def _as(args):
    if args['action'] == 'commute':
        return ' as a commute' if args['commute'] == '1' else ' as not a commute'
    if args['action'] == 'uplift':
        return ' as uplift days' if args['uplift_day'] == '1' else ' as not uplift days'
    return ''


def list_label(args):
    verb = {'delete': 'Deleting', 'sport': 'Changing the type of', 'uplift': 'Marking', 'recording': 'Changing to the other recording for'}.get(args['action'], 'Changing')
    return f"{verb} {n_text(len(set(args['ids'])))}{_as(args)}"


def _check(db, args, on_each):
    """The same answer to one kind of check (services/checks.answer_many). args: kind, answer, rider."""
    from services import checks
    ids = args['ids']
    n = checks.answer_many(db, ids, args['rider'], args['kind'], args['answer'], on_each).get('done', 0)
    msg = f'{answer_label(args)}: {n_text(n)}.'
    left = len(ids) - n
    if left:
        msg += (f" {left:,} did not change, because the answer does not apply to {'it' if left == 1 else 'them'}, or "
                f"{'it' if left == 1 else 'they'} already had an answer.")
    return msg, 'success' if n else 'error'


def answer_label(args):
    from services import checks
    return next(label for a, label, _ in checks.kind(args['kind']).MANY if a == args['answer'])


def _climb(db, args, on_each):
    """To review's answer to the climbs ticked (services/elevation.answer_many). args: how, rider."""
    from services import elevation
    how = args['how']
    counts = elevation.answer_many(db, args['ids'], args['rider'], how, on_each)
    done = counts['done']
    said = {'stretches': 'Fixed where the recording left the ground on {}.', 'ground': "The ground's heights are now in use on {}.",
            'keep': 'Headwind kept the recorded heights on {}.'}[how].format(n_text(done))
    if how != 'keep' and done:
        said += ' Headwind keeps the recorded heights. To use them again, open the page of the activity.'
    notes = []
    if counts['no_stretches']:
        n = counts['no_stretches']
        notes.append(f'{n:,} had no parts to correct and {"is" if n == 1 else "are"} still in the list')
    if counts['failed']:
        n = counts['failed']
        notes.append((f'Headwind could not change {n:,}, because the heights from the map do not agree with {"its" if n == 1 else "their"} track '
                      'now'))
    if counts['not_waiting']:
        n = counts['not_waiting']
        notes.append(f'{n:,} already had an answer')
    return ' '.join([said] + [s + '.' for s in notes]), 'error' if counts['failed'] or not done else 'success'


def _garmin(db, args, on_each):
    """What Garmin Connect deleted or changed (services/garmin_changes.resolve). args: choice."""
    from services import garmin_changes, recently_deleted
    from services.checks import each
    from services.ingest import after_ride_removed
    choice, settled, why, failed = args['choice'], [], None, 0
    at = recently_deleted.moment(db)
    for act_id in each(args['ids'], on_each):
        try:
            did = garmin_changes.resolve(db, act_id, choice)
            if did == 'deleted':
                recently_deleted.deleted_at(db, act_id, at)
            settled.append(did)
            db.commit()
        except ValueError as e:
            db.rollback()
            failed, why = failed + 1, str(e)
    deleted, changed = settled.count('deleted'), settled.count('changed')
    if deleted or changed:
        after_ride_removed()                            # the Home Assistant totals drop what was deleted or became another sport
    if failed and not settled:
        return why, 'error'
    msg = (f'Deleted {n_text(deleted)}.' if choice == 'delete' else
           f'The name or sport from Garmin is now in use for {n_text(changed)}.' if choice == 'garmin' else
           f"Kept {n_text(len(settled))} as {'they are' if len(settled) != 1 else 'it is'} here.")
    if failed:
        msg += f" Headwind could not change {failed:,}, and {'it is' if failed == 1 else 'they are'} still in the list: {why}."
    return msg, 'error' if failed else 'success'


DO = {'list': _list, 'check': _check, 'climb': _climb, 'garmin': _garmin}


# ---------- what the pages show ----------

def views(db):
    """Those to show, oldest first: running, waiting their turn, and finished in the last day. Each {'id', 'state' ('running' | 'waiting' | 'done' |
    'failed'), 'label', 'done', 'total', 'text' (what it did, why it stopped, or what it waits for), 'category', 'back', 'seen', 'finishedAt'}."""
    since = (datetime.now(timezone.utc) - timedelta(hours=KEEP_HOURS)).isoformat(timespec='seconds')
    ids = db.execute("SELECT id FROM Job WHERE kind=? AND (state IN ('queued', 'running') OR finishedAt >= ?) ORDER BY id", [KIND, since]).fetchall()
    return [_view(db, jobs.get(db, r[0])) for r in ids]


def view(db, job_id):
    return next((v for v in views(db) if v['id'] == job_id), None)


def _view(db, job):
    a, p = job['args'], job['progress'] or {}
    total = p.get('total', len(a['args']['ids']))
    out = {'id': job['id'], 'state': 'running', 'label': a['label'], 'done': p.get('done', 0), 'total': total, 'text': None, 'category': None,
           'back': a['back'], 'seen': bool(p.get('seen')), 'finishedAt': job['finishedAt']}
    if job['state'] == 'queued':
        after = waits_for(db, job['id'])                # None: next, within a second
        return {**out, 'state': 'waiting', 'text': f'waiting for {after}'} if after else out
    if job['state'] == 'running':
        return out
    if job['state'] == 'failed':
        return {**out, 'state': 'failed', 'category': 'error',
                'text': (f"{a['label']} stopped after approximately {out['done']:,} of {total:,}: {job['error']}. Headwind kept the changes that "
                         'were complete. Do it again for the other activities.')}
    return {**out, 'state': 'done', 'text': p.get('text') or f"{a['label']}: done.", 'category': p.get('category') or 'success'}


def seen(db, job_id):
    """Its outcome has been read (or dismissed): the pill stops offering it. Commits."""
    v = view(db, job_id)
    if v and v['state'] in ('done', 'failed'):
        jobs.progress(db, job_id, seen=True)
