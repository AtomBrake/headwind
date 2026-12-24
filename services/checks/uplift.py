"""An uplift day (services/uplift.py) as one kind of check: whether a ride or ski day climbed at lift or van speed, the athlete's answer, its
undo and its history (services/checks), and the move of its old table, UpliftGuess, onto ActivityCheck (migrate, database step 46).

Its statuses there: open (the activity page would offer "An uplift day?" and nobody has said), fine (worked out, nothing like a lift), fixed
(counted as an uplift day, answer 'uplift') and kept (said not to be one, answer 'keep'). Activity.uplift stays the mirror the rest of
Headwind reads (segments, the page, uplift=yes, route times): 1 with fixed, 0 with kept, NULL otherwise; only this module writes it, in the
same step as the row. The lifts and the figures as recorded stay on the activity too (upliftSpans, upliftRaw). An open row's detail is the
climbs found, {'climbs': [{t0, t1, gain_m, secs, vam, why, lift}]}, so the question can be asked without reading the track again.

It is cheap to work out (about 6 ms a ride), so it is kept fresh: when an activity's streams or sport change, triggers (checks.ensure_schema,
REFILL) mark its unanswered row stale (version NULL), which counts as not checked yet, and note() or fill() work it out again. Answered rows
are never touched: an answer stands whatever the track does next. A day counted as one has its figures worked out again from whatever a fix
below it wrote (rerun: uplift.refresh), as the day is a layer on top of the recording."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)

KIND = 'uplift'
LIST_LABEL = 'Possibly an uplift day'                   # the activity lists' choice (services/activity_filters.CHECK)
VERSION = 1             # how a row is worked out (uplift.climbs, uplift.suggest): bump it when they change, and every unanswered one is again
READS = frozenset({'track', 'heights', 'figures', 'sport'})
WRITES = frozenset({'figures', 'heights'})
REFILL = True           # cheap enough to work out again whenever the streams or the sport change (the triggers mark it stale)
ANSWER_IDS = ('uplift', 'keep', 'undo')
WHAT = {'uplift': 'Counted as an uplift day, without the lifts',
        'keep': 'Kept as recorded: not an uplift day'}
DONE = {'uplift': 'This is now an uplift day. Headwind keeps the recorded figures.',      # what the web page says once answered
        'keep': 'The activity did not change. Headwind will not ask again.',
        'undo': 'The recorded figures are in use again.'}
ANCHOR = {'uplift': '#upliftCard'}                       # where the web page goes back to after an answer (routes/checks.answer)
_BATCH = 50                                              # activities read at a time while filling: streams are large


def count_text(n):
    """The dashboard's and To review's line for n days waiting."""
    return (f"{n:,} activit{'y' if n == 1 else 'ies'} climbed at the speed of a lift or a van. If you count "
            f"{'it as an uplift day' if n == 1 else 'them as uplift days'}, the moving time, distance, climb, speed and calories do not include "
            'the lifts.')


# ---------- working it out ----------

def _found(sport, streams):
    """uplift.climbs for a track, [] for one too odd to read."""
    from services import uplift
    if isinstance(streams, (str, bytes)):
        try:
            streams = json.loads(streams or '{}')
        except ValueError:
            streams = {}
    try:
        return uplift.climbs(streams if isinstance(streams, dict) else {}, sport)
    except (TypeError, ValueError, IndexError, ZeroDivisionError):     # a track too odd to read is no uplift day
        return []


_KEEP = ('t0', 't1', 'gain_m', 'secs', 'vam', 'why', 'lift')


def _verdict(sport, streams):
    """(status, detail) for a track: open with the climbs found when uplift.suggest offers the day, else fine with none."""
    from services import uplift
    found = _found(sport, streams)
    if uplift.suggest(found, sport):
        return 'open', {'climbs': [{k: c[k] for k in _KEEP} for c in found]}
    return 'fine', None


def _answered(db, act_id):
    r = db.execute("SELECT status FROM ActivityCheck WHERE activityId=? AND kind='uplift'", [act_id]).fetchone()
    return bool(r) and r[0] in ('fixed', 'kept')


def note(db, act_id):
    """Work out whether an activity might be an uplift day (services/ingest.after_ride_added, and after anything changed its track or
    sport): its row, unless it has been answered. One whose sport uplift days aren't for has none. Does not commit."""
    from services import checks, uplift
    from services import streams as stream_store
    row = db.execute(f'SELECT id, sportType, {stream_store.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row or _answered(db, act_id):
        return
    if not uplift.applies(row['sportType']):
        db.execute("DELETE FROM ActivityCheck WHERE activityId=? AND kind='uplift'", [act_id])
        return
    status, detail = _verdict(row['sportType'], row['streams'])
    checks.save(db, act_id, KIND, status, detail, version=VERSION, sport=row['sportType'])


def _todo(db):
    """(ids to work out, newest first; ids whose unanswered row should go): rides and ski days with no row, or a stale one (version NULL:
    its streams or sport changed) or one from another VERSION; and activities now of a sport uplift days aren't for."""
    from services import uplift
    rows = db.execute('''SELECT a.id, a.sportType, c.status FROM Activity a
                         LEFT JOIN ActivityCheck c ON c.activityId = a.id AND c.kind = 'uplift'
                         WHERE c.activityId IS NULL OR (c.status IN ('fine', 'open') AND c.version IS NOT ?)
                         ORDER BY a.startDateLocal DESC''', [VERSION]).fetchall()
    todo = [r[0] for r in rows if uplift.applies(r[1])]
    drop = [r[0] for r in rows if r[2] is not None and not uplift.applies(r[1])]
    return todo, drop


def missing(db):
    """How many rides and ski days haven't been worked out yet, at this VERSION."""
    return len(_todo(db)[0])


def fill(db, on_batch=None, seconds=None):
    """Work out the rows missing or stale, newest activities first, reading each one's streams once (about 6 ms a ride). Returns how many are
    still missing: 0 unless `seconds` ran out first (a list that can't wait for every one). on_batch(done, total) before each batch's commit
    (the Status and logs page's progress). Each batch is worked out before anything is written, so the write lock is held only for the writes.
    Commits."""
    import time
    from services import checks
    from services.streams import sql as streams_sql
    todo, drop = _todo(db)
    for i in range(0, len(drop), 500):
        ids = drop[i:i + 500]
        db.execute(f"DELETE FROM ActivityCheck WHERE kind='uplift' AND status IN ('fine', 'open') AND activityId IN ({','.join('?' * len(ids))})", ids)
    db.commit()
    stop = time.monotonic() + seconds if seconds is not None else None
    for i in range(0, len(todo), _BATCH):
        if stop is not None and time.monotonic() >= stop:
            return len(todo) - i
        ids = todo[i:i + _BATCH]
        rows = [(aid, sport, *_verdict(sport, streams)) for aid, sport, streams in
                db.execute(f"SELECT id, sportType, {streams_sql()} FROM Activity WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()]
        for aid, sport, status, detail in rows:
            if not _answered(db, aid):                   # answered since the batch was picked (a page's answer meanwhile): it stands
                checks.save(db, aid, KIND, status, detail, version=VERSION, sport=sport)
        if on_batch:
            on_batch(i + len(ids), len(todo))
        db.commit()
    return 0


def rerun(db, act_id, facets, columns=None):
    """Something else wrote these facets (services/checks.changed; `columns`, the columns written when given): a day counted as an uplift
    day has its figures worked out again, the new ones now the recorded ones (uplift.refresh); one not answered is worked out again (note).
    Does not commit."""
    from services import checks, uplift
    r = db.execute('SELECT uplift FROM Activity WHERE id=?', [act_id]).fetchone()
    if not r:
        return
    if r['uplift'] == 1 and facets & {'heights', 'figures'}:
        uplift.refresh(db, act_id, fresh=columns if columns is not None else checks.columns_of(facets))
    note(db, act_id)


# ---------- the finding ----------

def _climbs(db, act_id, sport, check):
    """The climbs of an activity as the question shows them, or None when it isn't asked: an open row's (worked out from the track now when
    it has none kept, as a row from before step 46 hasn't); a fine row's none; with no row, or a stale one, worked out from the track now, as
    the next pass will (nothing is written: a page or an API read)."""
    from services import uplift
    from services import streams as stream_store
    fresh = check is not None and check['version'] == VERSION and check['sport'] == sport
    if fresh and check['status'] == 'fine':
        return None
    if fresh and (check['detail'] or {}).get('climbs') is not None:
        return check['detail']['climbs']
    found = _found(sport, stream_store.load(db, act_id))
    return found if fresh or uplift.suggest(found, sport) else None


def finding(db, act_id, rider_id, web=False, inputs=False):
    """The uplift day as one of an activity's findings (the activity page's To check card, the phone API's findings): {kind: 'uplift',
    waiting, can_revert, title, text, answers, uplift: {snow, climbs: [{t0, t1, gain_m, secs, vam, why, lift, ticked}]}}. While it waits the
    answers are 'uplift' (count it, with the lifts ticked: its `input` is {type: 'lifts', label, options: [{t0, t1, gain_m, ticked}]}, and
    with no input the lifts found are counted) and 'keep'; once counted, 'undo'. None when there's nothing to ask or undo: nothing like a
    lift, kept as recorded, a sport uplift days aren't for, or not the rider's. A day not worked out yet is worked out here (_climbs)."""
    from services import checks, uplift
    a = db.execute('SELECT id, sportType, uplift, upliftSpans FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a or not uplift.applies(a['sportType']):
        return None
    check = checks.row(db, act_id, KIND)
    snow = uplift.is_snow(a['sportType'])
    if check and check['status'] == 'fixed' and a['uplift'] == 1:
        lifts = len(uplift.load_spans(a['upliftSpans']))
        return {'kind': KIND, 'waiting': False, 'can_revert': True, 'title': 'Uplift day',
                'text': ('Counted as an uplift day: the moving time, distance, climb, speed, calories and segment times do not include '
                         f"{'its lift' if lifts == 1 else f'its {lifts} lifts'}, and the day shows as runs." if lifts else
                         'Counted as an uplift day, but no lifts are selected. Thus its figures are the recorded figures.'),
                'answers': [{'id': 'undo', 'label': 'Use the figures as recorded', 'confirm': None}],
                'uplift': {'snow': snow, 'climbs': []}}
    if check and check['status'] not in ('open', 'fine'):
        return None                                    # answered: never asked again
    found = _climbs(db, act_id, a['sportType'], check) or []
    lifts = [c for c in found if c['lift']]
    if not lifts:
        return None
    climbs = [{**c, 'ticked': bool(c['lift'])} for c in found]
    noun = 'skiing' if snow else 'riding'
    return {'kind': KIND, 'waiting': True, 'can_revert': False,
            'title': 'A day on the lifts?' if snow else 'This looks like an uplift day',
            'text': (f'{len(lifts)} of its climbs were at the speed of a lift or a van, and its figures count them as {noun}. If you count it as '
                     'an uplift day, the moving time, distance, climb, speed, calories and segment times do not include them, and the day shows '
                     'as runs.'),
            'answers': [{'id': 'uplift', 'label': 'Count it as an uplift day', 'confirm': None,
                         'input': {'type': 'lifts', 'label': 'The climbs that you did in a lift or a van',
                                   'options': [{'t0': c['t0'], 't1': c['t1'], 'gain_m': c['gain_m'], 'ticked': c['ticked']} for c in climbs]}},
                        {'id': 'keep', 'label': "It wasn't, keep it as it is", 'confirm': None}],
            'uplift': {'snow': snow, 'climbs': climbs}}


# ---------- answers ----------

def spans_from(given):
    """The lifts an answer's input ticked, as [(t0, t1)]: the API's [{t0, t1, ticked}] (an unticked one left out) or [[t0, t1]], or the web
    form's "t0-t1" strings (an empty one is the form saying it was sent with none ticked). Raises ValueError for anything else."""
    items = given if isinstance(given, list) else [given]
    out = []
    for it in items:
        if isinstance(it, dict):
            if it.get('ticked', True) is False:
                continue
            a, b = it.get('t0'), it.get('t1')
        elif isinstance(it, (list, tuple)) and len(it) == 2:
            a, b = it
        elif isinstance(it, str):
            if not it.strip():
                continue
            a, _, b = it.strip().partition('-')
        else:
            raise ValueError('The lifts are a list of {t0, t1}')
        try:
            a, b = float(a), float(b)
        except (TypeError, ValueError):
            raise ValueError('A lift is its start and end, in seconds into the activity') from None
        if b > a:
            out.append((a, b))
    return out


def _settle(db, act_id, status, answer_id, sport):
    """The row says the athlete's answer (made when there was none: a day nobody was asked about). Does not commit."""
    db.execute('''INSERT INTO ActivityCheck (activityId, kind, status, answer, version, sport, checkedAt, answeredAt)
                  VALUES (?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                  ON CONFLICT(activityId, kind) DO UPDATE SET status=excluded.status, answer=excluded.answer, answeredAt=excluded.answeredAt''',
               [act_id, KIND, status, answer_id, VERSION, sport])


def _undo_change(db, act_id):
    """The uplift day's newest change in the history, marked undone."""
    from services import checks
    checks.mark_undone(db, act_id, KIND)


def count(db, act_id, spans=None):
    """Count an activity as an uplift day with these lifts [(t0, t1)] (None: the ones found, or for a day counted already the ones it has),
    and say so in its row and its history. A day counted already gets its new lifts in the same history entry, which still undoes to the
    figures as recorded. Then the other checks that read the figures look again. Does not commit. Returns the new figures."""
    from services import checks, uplift
    from services import streams as stream_store
    row = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    was_one = row['uplift'] == 1
    if spans is None:
        spans = uplift.load_spans(row['upliftSpans']) if was_one else \
            [(c['t0'], c['t1']) for c in _found(row['sportType'], stream_store.load(db, act_id)) if c['lift']]
    before = uplift.recorded(row)                       # the figures as recorded: undo goes back to these
    figures = uplift.apply(db, act_id, spans)
    after = {c: figures[c] for c in uplift.COLUMNS}
    latest = db.execute('''SELECT id FROM ActivityChange WHERE activityId=? AND kind=? AND undoneAt IS NULL AND after IS NOT NULL
                           ORDER BY id DESC LIMIT 1''', [act_id, KIND]).fetchone() if was_one else None
    if latest:
        db.execute('UPDATE ActivityChange SET after=? WHERE id=?', [json.dumps(after), latest[0]])
    else:
        checks.record(db, act_id, KIND, WHAT['uplift'], 'uplift', before=before, after=after)
    _settle(db, act_id, checks.FIXED, 'uplift', row['sportType'])
    checks.changed(db, act_id, WRITES, by=KIND)
    return figures


def not_one(db, act_id):
    """Not an uplift day: one counted as one has its figures as recorded back (its change in the history marked undone), and it is kept
    as recorded, never asked again. Does not commit."""
    from services import checks, uplift
    row = db.execute('SELECT sportType, uplift FROM Activity WHERE id=?', [act_id]).fetchone()
    was_one = row['uplift'] == 1
    uplift.clear(db, act_id)
    if was_one:
        _undo_change(db, act_id)
    checks.record(db, act_id, KIND, WHAT['keep'], 'keep')
    _settle(db, act_id, checks.KEPT, 'keep', row['sportType'])
    if was_one:
        checks.changed(db, act_id, WRITES, by=KIND)


def forget(db, act_id):
    """The activity became a sport uplift days aren't for (services/convert.change_sport): a day counted as one gets its figures as recorded
    back, and its row goes, as there's nothing to ask any more. Its derived data is the caller's. Does not commit."""
    from services import uplift
    row = db.execute('SELECT uplift FROM Activity WHERE id=?', [act_id]).fetchone()
    if row and row['uplift'] == 1:
        uplift.clear(db, act_id, said=None, derived=False)
        _undo_change(db, act_id)
    db.execute("DELETE FROM ActivityCheck WHERE activityId=? AND kind='uplift'", [act_id])


def answer(db, act_id, rider_id, answer_id, given=None):
    """'uplift' counts the day (with the lifts `given` ticked, else those found), from any state; 'keep' says it isn't one, from any state
    but kept; 'undo' takes a counted day back to its figures as recorded, and asks again. Commits."""
    from services import checks, friend_rides, uplift
    from services.checks import NotWaiting
    row = db.execute('SELECT sportType, uplift FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not row or friend_rides.friend_of(db, act_id):
        raise NotWaiting('You can only answer for your own activities')
    if not uplift.applies(row['sportType']):
        raise NotWaiting('Only rides outdoors and ski days can be uplift days')
    status = (checks.row(db, act_id, KIND) or {}).get('status')
    if answer_id == 'uplift':
        count(db, act_id, None if given is None else spans_from(given))
    elif answer_id == 'keep':
        if status == checks.KEPT and row['uplift'] != 1:
            raise NotWaiting('This activity already has its recorded values')
        not_one(db, act_id)
    else:
        _undo(db, act_id, row)
    db.commit()
    return True


def _undo(db, act_id, row):
    from services import checks, uplift
    from services.checks import NotWaiting
    if row['uplift'] != 1:
        raise NotWaiting('This activity is not counted as an uplift day')
    uplift.clear(db, act_id, said=None)
    _undo_change(db, act_id)
    db.execute("DELETE FROM ActivityCheck WHERE activityId=? AND kind='uplift'", [act_id])
    note(db, act_id)                                    # asked again if it still looks like one
    checks.changed(db, act_id, WRITES, by=KIND)


def answer_many(db, act_ids, rider_id, answer_id, on_each=None):
    """The same answer for many (the activity lists' selection): {'done', 'not_waiting', 'failed', 'no_lifts'}. 'uplift' counts each with the
    lifts found (one counted already keeps its own), and skips one with nothing that looks like a lift (no_lifts): counted so, it would only
    look like one. Each is committed on its own."""
    from services import uplift
    from services.checks import NotWaiting, each
    from services import streams as stream_store
    out = {'done': 0, 'not_waiting': 0, 'failed': 0, 'no_lifts': 0}
    for act_id in each(act_ids, on_each):
        try:
            if answer_id == 'uplift':
                row = db.execute('SELECT sportType, uplift FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
                if row and row['uplift'] != 1 and uplift.applies(row['sportType']) and \
                        not any(c['lift'] for c in _found(row['sportType'], stream_store.load(db, act_id))):
                    out['no_lifts'] += 1
                    continue
            answer(db, act_id, rider_id, answer_id)
            out['done'] += 1
        except NotWaiting:
            out['not_waiting'] += 1
        except (ValueError, sqlite3.DatabaseError):
            log.warning('Uplift answer %s for %s not made', answer_id, act_id, exc_info=True)
            db.rollback()
            out['failed'] += 1
    return out


def can_undo(db, act_id, change):
    """A day counted as an uplift day can be taken back while it is one."""
    r = db.execute('SELECT uplift FROM Activity WHERE id=?', [act_id]).fetchone()
    return bool(r) and r['uplift'] == 1


def under(db, act_id, change):
    """True when a later change was made to the recording under a day counted as one (a top speed put right since): what it wrote is in the
    figures as recorded, so undoing the day keeps it, and needn't wait for it to be undone (services/checks.history)."""
    from services import uplift
    r = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    if not r or r['uplift'] != 1 or change['byAthlete']:
        return False
    after, recorded = json.loads(change['after'] or '{}') or {}, uplift.recorded(r)
    return bool(after) and all(c in recorded and recorded[c] == v for c, v in after.items())


def undo(db, act_id, rider_id, change):
    answer(db, act_id, rider_id, 'undo')


# ---------- the move from UpliftGuess ----------

def migrate(db):
    """UpliftGuess and the answers on Activity.uplift onto ActivityCheck: a day counted as one is fixed, with its history entry from the
    figures as recorded (upliftRaw) to the figures now; one said not to be is kept, with its answer in the history; of the rest, a guess that
    offered the day is open and one that didn't is fine (stale, version NULL, when it was worked out for another sport or version, so it
    is worked out again). Then UpliftGuess and its triggers go. Does not commit. Returns how many rows were written."""
    from services import checks, uplift
    checks.ensure_schema(db)
    cols = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    n = 0
    if 'uplift' in cols:
        answered = db.execute(f'''SELECT id, sportType, uplift, upliftRaw, updatedAt, {', '.join(uplift.COLUMNS)} FROM Activity
                                  WHERE uplift IN (0, 1)''').fetchall()
        for r in answered:
            fixed = r['uplift'] == 1
            db.execute('''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, answer, version, sport, checkedAt, answeredAt)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                       [r['id'], KIND, 'fixed' if fixed else 'kept', 'uplift' if fixed else 'keep', VERSION, r['sportType'],
                        r['updatedAt'], r['updatedAt']])
            if fixed:
                checks.record(db, r['id'], KIND, WHAT['uplift'], 'uplift', before=uplift.recorded(r),
                              after={c: r[c] for c in uplift.COLUMNS}, at=r['updatedAt'])
            else:
                checks.record(db, r['id'], KIND, WHAT['keep'], 'keep', at=r['updatedAt'])
            n += 1
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='UpliftGuess'").fetchone():
        never_said = 'a.uplift IS NULL' if 'uplift' in cols else '1'
        n += db.execute(f'''INSERT OR IGNORE INTO ActivityCheck (activityId, kind, status, version, sport, checkedAt)
                            SELECT g.activityId, 'uplift', CASE WHEN g.suggest = 1 THEN 'open' ELSE 'fine' END,
                                   CASE WHEN g.version IS ? AND g.sport IS a.sportType THEN ? END, g.sport, datetime('now')
                            FROM UpliftGuess g JOIN Activity a ON a.id = g.activityId WHERE {never_said}''', [VERSION, VERSION]).rowcount
        for name in ('insert', 'id', 'delete', 'streams_insert', 'streams_update', 'streams_delete'):
            db.execute(f'DROP TRIGGER IF EXISTS UpliftGuess_{name}')
        db.execute('DROP TABLE UpliftGuess')
    return n
