"""One way for every kind of check (docs/CHECKS-PLAN.md): what a check found about an activity, whether the athlete has answered it, and what
was changed and why.

- A finding is what one kind of check found about one activity, one row of ActivityCheck per kind: `fine` (checked, nothing found), `open`
  (waiting for the athlete), `fixed` (the athlete chose a fix), `kept` (the athlete said the recording was right, or undid a fix made without
  asking), `auto` (put right without asking), `skipped` (can't be checked, and asking again won't change that) or `failed` (tried again later).
  An answer is never asked again; undoing the athlete's fix puts the question back (open). No row: not checked yet.
- ActivityChange is an activity's history: each change a check made, by the athlete's answer or without asking, with the columns as they were,
  for undo, and each answer that changed nothing ("kept as recorded"). Only the newest change to a set of columns can be undone (can_undo).
- The fixes Headwind makes without asking are kinds too (ASK = False: services/checks/auto.py): a row with status auto for each fix, its
  history entry undoable to what was recorded, and never counted in To check. Undone, the row is kept and the fix isn't made again.
- KINDS, in the order changed() re-runs them, each a module in this package with KIND, LABEL, READS and the functions the page, the lists and
  the phone API call (finding, answer, undo, count_text). The checks' own logic stays where it was (services/elevation.py for the climb); the
  kind's module is how it meets everything else.
- changed(db, act_id, facets) after an answer or a fix wrote some of an activity's facets (FACETS): every check that reads them looks again,
  "looks wrong" last, as it reads everything.
- The dashboard, To review and the activity page list the kinds by SHOWN ("looks wrong" first, as it keeps activities out of the
  analytics), not in re-run order.
- A kind that is cheap to work out again (REFILL: the uplift day) is kept fresh by triggers: a change to an activity's streams or sport marks
  its unanswered row stale (version NULL), which counts as not checked yet, until the kind's note() or fill() works it out again. An
  answered row is never touched.
- A kind whose evidence changes on paths that don't say so (the copies set aside behind an activity: the sport and the gear) has refresh(db,
  rider_id), cheap, which counts() and the lists call before reading its rows, and its finding() before asking. A kind may be off (enabled():
  the gear's, with the Gear feature): then it isn't counted or asked.

Both tables keep their rows while the activity is in Recently deleted or set aside as another recording (ActivityDuplicate), so they come back
with it; prune() drops those whose activity is gone for good. An activity's new id takes them along (the triggers)."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)

FINE, OPEN, FIXED, KEPT, AUTO, SKIPPED, FAILED = 'fine', 'open', 'fixed', 'kept', 'auto', 'skipped', 'failed'
ANSWERED = (FIXED, KEPT, AUTO)                 # settled: never asked again, whatever a check finds next time
# What an answer or a fix can write, and so what a check can read: changed() re-runs the checks that read what was written
FACETS = ('sport', 'track', 'heights', 'figures', 'start', 'body')
_COLUMNS = {'heights': ('totalElevationGain',),                         # the Activity columns each facet stands for (uplift.refresh's `fresh`)
            'figures': ('distance', 'movingTime', 'elapsedTime', 'averageSpeed', 'maxSpeed', 'calories', 'caloriesRaw')}


def kinds():
    """The kinds moved onto ActivityCheck, in re-run order (the sport first, as the others read it; then the fixes made without asking; then
    the questions, "looks wrong" last, as it reads everything): {kind: module}."""
    from services.checks import climb, distance, file_climb, file_figures, gpx_totals, looks_wrong, merged_gear, moving_time, sport, top_speed, track_climb, uplift, zwift_sport
    return {m.KIND: m for m in (sport, merged_gear, zwift_sport, distance, top_speed, moving_time, file_climb, gpx_totals, track_climb, file_figures, climb, uplift, looks_wrong)}


def shown():
    """The kinds in the order the athlete meets them (SHOWN, then re-run order): {kind: module}."""
    order = list(kinds().items())
    return dict(sorted(order, key=lambda km: (getattr(km[1], 'SHOWN', 50), order.index(km))))


def kind(name):
    if name == 'crop':                                 # not a check: only its history and undo (services/checks/crop.py)
        from services.checks import crop
        return crop
    return kinds().get(name)


def asked():
    """The kinds that ask the athlete (not ASK = False: the fixes made without asking, services/checks/auto.py): {kind: module}."""
    return {k: m for k, m in kinds().items() if getattr(m, 'ASK', True)}


def enabled(m, rider_id):
    """Whether a kind is asked of the rider at all (its enabled(rider_id), when it has one: the gear's needs the Gear feature)."""
    return getattr(m, 'enabled', lambda rider_id: True)(rider_id)


def refresh(db, rider_id=None, kind_name=None):
    """The kinds with refresh() (of one, when given) brought up to date for the rider before their rows are read. Commits what it wrote."""
    for k, m in kinds().items():
        if (kind_name is None or k == kind_name) and hasattr(m, 'refresh') and (rider_id is None or enabled(m, rider_id)):
            try:
                m.refresh(db, rider_id)
            except sqlite3.OperationalError:           # a bare database: nothing to bring up to date
                log.warning('%s not refreshed', k, exc_info=True)


def ensure_schema(db):
    """ActivityCheck and ActivityChange, and the triggers that move their rows to an activity's new id. Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityCheck (
        activityId TEXT NOT NULL,
        kind       TEXT NOT NULL,            -- KINDS: climb, ...
        status     TEXT NOT NULL,            -- fine | open | fixed | kept | auto | skipped | failed
        answer     TEXT,                     -- the answer that settled it: 'stretches', 'ground', 'keep', ...
        detail     TEXT,                     -- JSON, what was found: the kind's own (for a climb, the comparison's figures and stretches)
        version    INTEGER,                  -- the kind's VERSION when it was worked out
        sport      TEXT,                     -- the activity's sportType then
        error      TEXT,
        checkedAt  TEXT DEFAULT (datetime('now')),
        answeredAt TEXT,
        PRIMARY KEY (activityId, kind)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_activitycheck_status ON ActivityCheck(status, kind)')
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityChange (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        activityId TEXT NOT NULL,
        kind       TEXT NOT NULL,
        answer     TEXT,                     -- the answer given, or NULL for a fix made without asking
        byAthlete  INTEGER NOT NULL,         -- 1: the athlete chose it; 0: put right without asking
        at         TEXT NOT NULL DEFAULT (datetime('now')),
        what       TEXT NOT NULL,            -- the sentence the history shows
        before     TEXT,                     -- JSON {Activity column: value} as it was; NULL for an answer that changed nothing
        after      TEXT,                     -- JSON, the same columns after
        streamKey  TEXT,                     -- where the streams keep what was replaced ('altitudeRecorded')
        undoneAt   TEXT
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_activitychange_activity ON ActivityChange(activityId, id)')
    from services import crop
    crop.ensure_schema(db)                             # the recordings kept by the history's crops
    for table in ('ActivityCheck', 'ActivityChange', 'ActivityCrop'):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS {table}_renamed AFTER UPDATE OF id ON Activity WHEN NEW.id IS NOT OLD.id
                       BEGIN UPDATE {table} SET activityId=NEW.id WHERE activityId=OLD.id; END''')
    _stale_triggers(db)


def _stale_triggers(db):
    """The kinds kept fresh (REFILL): their unanswered rows go stale (version NULL) when an activity's streams or sport change, and at a new
    VERSION. Made again at every start when the registry's kinds differ from those in them. Does not commit."""
    refill = [k for k, m in kinds().items() if getattr(m, 'REFILL', False)]
    these = ', '.join(repr(k) for k in refill)
    stale = f"SET version=NULL WHERE kind IN ({these}) AND status IN ('fine', 'open') AND version IS NOT NULL"
    want = {'ActivityCheck_stale_sport': f'''CREATE TRIGGER ActivityCheck_stale_sport AFTER UPDATE OF sportType ON Activity
        WHEN NEW.sportType IS NOT OLD.sportType BEGIN UPDATE ActivityCheck {stale} AND activityId=NEW.id; END'''}
    for op, row in (('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')):
        want[f'ActivityCheck_stale_streams_{op.lower()}'] = f'''CREATE TRIGGER ActivityCheck_stale_streams_{op.lower()} AFTER {op} ON ActivityStream
        BEGIN UPDATE ActivityCheck {stale} AND activityId={row}.activityId; END'''
    has = dict(db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'ActivityCheck\\_stale\\_%' ESCAPE '\\'"))
    for name, sql in want.items():
        if has.get(name) == sql:
            continue
        db.execute(f'DROP TRIGGER IF EXISTS {name}')
        if refill:
            try:
                db.execute(sql)
            except sqlite3.OperationalError:           # a bare database with no ActivityStream table
                pass
    for k in refill:
        db.execute("UPDATE ActivityCheck SET version=NULL WHERE kind=? AND status IN ('fine', 'open') AND version IS NOT ?",
                   [k, kinds()[k].VERSION])


def prune(db):
    """Drop the rows of activities gone for good: not saved, not in Recently deleted (a bare tombstone keeps none), not set aside behind another
    recording. Every start (database._every_start). Does not commit. Returns how many went."""
    gone = '''activityId NOT IN (SELECT id FROM Activity)
              AND activityId NOT IN (SELECT id FROM ActivityDuplicate WHERE COALESCE(rowJson, '{}') <> '{}')'''
    try:
        return sum(db.execute(f'DELETE FROM {t} WHERE {gone}').rowcount for t in ('ActivityCheck', 'ActivityChange', 'ActivityCrop'))
    except sqlite3.OperationalError:                   # a bare database with no ActivityDuplicate table yet
        return 0


# ---------- findings ----------

def row(db, act_id, kind_name):
    """The ActivityCheck row of one kind for one activity, detail read, or None."""
    r = db.execute('SELECT * FROM ActivityCheck WHERE activityId=? AND kind=?', [act_id, kind_name]).fetchone()
    if not r:
        return None
    out = dict(r)
    out['detail'] = json.loads(out['detail']) if out['detail'] else {}
    return out


def save(db, act_id, kind_name, status, detail=None, error=None, version=None, sport=None):
    """Write what a check found (status, detail) or why it couldn't look (error): the answer goes, as this is a new verdict (an answer that has
    to stand is the kind's to keep, as the climb's _keep_answer does). version: the kind's VERSION unless given. Does not commit."""
    if version is None and kind(kind_name):
        version = kind(kind_name).VERSION
    db.execute('''INSERT INTO ActivityCheck (activityId, kind, status, answer, detail, version, sport, error, checkedAt, answeredAt)
                  VALUES (?, ?, ?, NULL, ?, ?, ?, ?, datetime('now'), NULL)
                  ON CONFLICT(activityId, kind) DO UPDATE SET status=excluded.status, answer=NULL, detail=excluded.detail,
                      version=excluded.version, sport=excluded.sport, error=excluded.error, checkedAt=excluded.checkedAt, answeredAt=NULL''',
               [act_id, kind_name, status, None if detail is None else json.dumps(detail), version, sport, error])


def save_detail(db, act_id, kind_name, detail, status=None):
    """A check made again whose answer stands: its new detail (and status, when given), the answer kept. Does not commit."""
    db.execute("UPDATE ActivityCheck SET detail=?, status=COALESCE(?, status), error=NULL, checkedAt=datetime('now') WHERE activityId=? AND kind=?",
               [json.dumps(detail), status, act_id, kind_name])


def set_status(db, act_id, kind_name, status, answer=None, only_from=None):
    """An answer to a finding: its status (and the answer that settled it). only_from: only while its status is one of these. Returns True when
    it changed. Does not commit."""
    sql = '''UPDATE ActivityCheck SET status=?, answer=?, answeredAt=CASE WHEN ? IS NULL THEN NULL ELSE datetime('now') END
             WHERE activityId=? AND kind=?'''
    args = [status, answer, answer, act_id, kind_name]
    if only_from:
        sql += f" AND status IN ({','.join('?' * len(only_from))})"
        args += list(only_from)
    return db.execute(sql, args).rowcount == 1


def open_sql(alias='a', kind_name=None):
    """SQL true for an activity with a finding waiting for an answer: of one kind, or any kind moved here."""
    if kind_name is not None and kind_name not in kinds():
        raise ValueError(f'unknown kind {kind_name!r}')
    return status_sql(alias, (OPEN,), kind_name)


def status_sql(alias='a', statuses=(OPEN,), kind_name=None):
    """SQL true for an activity with a finding in one of these statuses (of one kind, or any). The values are this module's own, never a
    request's. A stale row (version NULL, REFILL) is not checked yet, so it is neither open nor fine."""
    if any(s not in (FINE, OPEN, FIXED, KEPT, AUTO, SKIPPED, FAILED) for s in statuses):
        raise ValueError(f'unknown status in {statuses!r}')
    kind_cond = f" AND c.kind = '{kind_name}'" if kind_name else ''
    fresh = " AND (c.status NOT IN ('open', 'fine') OR c.version IS NOT NULL)" if set(statuses) & {OPEN, FINE} else ''
    return (f"EXISTS (SELECT 1 FROM ActivityCheck c WHERE c.activityId = {alias}.id AND c.status IN "
            f"({', '.join(repr(s) for s in statuses)}){kind_cond}{fresh})")


def open_counts_sql(rider):
    """A SELECT of one JSON value, {kind: [n, left]}: the rider's findings waiting for an answer, and left with the stale ones too (REFILL:
    asked before, being worked out again). rider: SQL for the rider's id. For counts, and the notices bar's part of services/page_facts."""
    return f'''SELECT json_group_object(kind, json_array(n, left_)) FROM (
                   SELECT c.kind AS kind, SUM(c.version IS NOT NULL) AS n, COUNT(*) AS left_
                   FROM ActivityCheck c JOIN Activity a ON a.id = c.activityId
                   WHERE c.status = 'open' AND a.riderId = {rider} GROUP BY c.kind)'''


def lines(found, rider_id):
    """[{kind, n, left, text}] in SHOWN order for what open_counts_sql gave. n is 0 for a kind turned off, or with only stale rows."""
    out = []
    for k, m in shown().items():
        if k in found:
            n, left = found[k]
            n = n if enabled(m, rider_id) else 0
            out.append({'kind': k, 'n': n, 'left': left, 'text': m.count_text(n)})
    return out


def counts(db, rider_id):
    """[{kind, n, text}] for the rider's findings waiting for an answer, in SHOWN order, none for a kind with none or turned off: the
    To review's "To check" (the dashboard's is services/notices, from the same SQL). The kinds with refresh() are brought up to date first."""
    refresh(db, rider_id)
    try:
        found = json.loads(db.execute(open_counts_sql('?'), [rider_id]).fetchone()[0])
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet
        return []
    return [{'kind': c['kind'], 'n': c['n'], 'text': c['text']} for c in lines(found, rider_id) if c['n']]


def findings(db, act_id, rider_id, web=False, inputs=False):
    """What was checked on one of the rider's activities that wants an answer or can be undone, in SHOWN order: [{kind, waiting, can_revert,
    title, text, answers: [{id, label, confirm, input (when it takes one)}], ... what the kind adds}], the phone API's `findings` and the
    activity page's To check card. web: for the web page, which offers what the apps don't yet ("looks wrong"'s Delete); inputs: the asker
    can give an answer's input when it has no default ("looks wrong"'s date, the API's ?inputs=1), so those answers are listed. [] for an
    activity that isn't the rider's."""
    from services import crop
    out = []
    for m in shown().values():
        if not enabled(m, rider_id):
            continue
        got = m.finding(db, act_id, rider_id, web=web, inputs=inputs)
        if got and got.get('can_revert') and not got.get('waiting') and crop.later_crop(db, act_id, got['kind']):
            continue                                   # its undo waits for the crop's (the Changes card says so)
        if got:
            out.append(got)
    return out


class NotWaiting(Exception):
    """The answer doesn't fit the finding as it is now: answered already, never found, or not the athlete's. Its text says which."""


def answer(db, act_id, rider_id, kind_name, answer_id, given=None):
    """Answer one of an activity's findings with an id from its answers (`given`: an answer's input, when it takes one). Raises NotWaiting when
    it can't be answered so, ValueError when the check's data no longer fits the activity (a profile that no longer fits its track), and
    LookupError for a kind or answer there isn't. Commits."""
    m = kind(kind_name)
    if not m or answer_id not in m.ANSWER_IDS or not enabled(m, rider_id):
        raise LookupError(f'There is no answer {answer_id!r} for {kind_name!r}')
    if answer_id in ('undo', 'revert'):
        from services import crop
        what = crop.later_crop(db, act_id, kind_name)
        if what:
            raise NotWaiting(f'First undo the later change: {what}')
    return m.answer(db, act_id, rider_id, answer_id, given)


def each(act_ids, on_each=None):
    """The ids, each once and in order, for a loop that settles (commits or rolls back) one before it asks for the next: on_each(how many are
    done) is called between them, as a background job says how far it has got (services/bulk_jobs.py), and may commit."""
    for n, act_id in enumerate(dict.fromkeys(act_ids), 1):
        yield act_id
        if on_each:
            on_each(n)


def answer_many(db, act_ids, rider_id, kind_name, answer_id, on_each=None):
    """The same answer for several activities' findings of one kind, each done and committed on its own. Returns {'done', 'not_waiting',
    'failed'} and whatever more the kind counts. on_each: see each()."""
    m = kind(kind_name)
    if not m or answer_id not in m.ANSWER_IDS or not enabled(m, rider_id):
        raise LookupError(f'There is no answer {answer_id!r} for {kind_name!r}')
    if hasattr(m, 'answer_many'):
        return m.answer_many(db, act_ids, rider_id, answer_id, on_each)
    counts_ = {'done': 0, 'not_waiting': 0, 'failed': 0}
    for act_id in each(act_ids, on_each):
        try:
            m.answer(db, act_id, rider_id, answer_id, None)
            counts_['done'] += 1
        except NotWaiting:
            counts_['not_waiting'] += 1
        except ValueError:
            log.warning('%s answer %s for %s not made', kind_name, answer_id, act_id, exc_info=True)
            db.rollback()
            counts_['failed'] += 1
    return counts_


# ---------- history ----------

def record(db, act_id, kind_name, what, answer_id=None, by_athlete=True, before=None, after=None, stream_key=None, at=None):
    """Write one change, or one answer that changed nothing (before and after None), to the activity's history. Returns its id. Does not
    commit."""
    cur = db.execute('''INSERT INTO ActivityChange (activityId, kind, answer, byAthlete, at, what, before, after, streamKey)
                        VALUES (?, ?, ?, ?, COALESCE(?, datetime('now')), ?, ?, ?, ?)''',
                     [act_id, kind_name, answer_id, 1 if by_athlete else 0, at, what,
                      None if before is None else json.dumps(before), None if after is None else json.dumps(after), stream_key])
    return cur.lastrowid


def mark_undone(db, act_id, kind_name):
    """The newest change of this kind that can be undone has been: marked so. Does not commit. Returns its id or None."""
    r = db.execute('''SELECT id FROM ActivityChange WHERE activityId=? AND kind=? AND undoneAt IS NULL AND after IS NOT NULL
                      ORDER BY id DESC LIMIT 1''', [act_id, kind_name]).fetchone()
    if not r:
        return None
    db.execute("UPDATE ActivityChange SET undoneAt=datetime('now') WHERE id=?", [r[0]])
    return r[0]


def history(db, act_id):
    """The activity's history, newest first: [{id, kind, answer, byAthlete, at, what, undone (when), can_undo, blocked_by (the later change in
    the way)}]. [] with no ActivityChange table (a bare database)."""
    try:
        rows = [dict(r) for r in db.execute('SELECT * FROM ActivityChange WHERE activityId=? ORDER BY id DESC', [act_id])]
    except sqlite3.OperationalError:
        return []
    out = []
    for i, r in enumerate(rows):
        before, after = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
        m = kind(r['kind'])
        later = next((x for x in rows[:i] if not x['undoneAt'] and x['after'] and set(after) & set(json.loads(x['after']))
                      and not (hasattr(m, 'under') and m.under(db, act_id, x))), None)
        undoable = bool(after) and not r['undoneAt'] and m is not None and m.can_undo(db, act_id, r)
        out.append({'id': r['id'], 'kind': r['kind'], 'answer': r['answer'], 'byAthlete': bool(r['byAthlete']), 'at': r['at'], 'what': r['what'],
                    'figures': [{'column': c, 'before': before.get(c), 'after': v} for c, v in after.items()
                                if c in FIGURE_COLUMNS and (c in before or not before) and before.get(c) != v
                                and not (c == 'startDateLocal' and str(before.get(c))[:16] == str(v)[:16])],     # shown to the minute
                    'undone': r['undoneAt'], 'can_undo': undoable and later is None, 'blocked_by': later['what'] if undoable and later else None})
    return out


# The columns a change's figures show, before → after (templates/_changes.html formats each in the athlete's units; the API gives them in
# metres, seconds and metres a second)
FIGURE_COLUMNS = ('sportType', 'distance', 'movingTime', 'elapsedTime', 'averageSpeed', 'maxSpeed', 'totalElevationGain', 'calories',
                  'startDateLocal', 'maxHeartrate')


def undo(db, act_id, rider_id, change_id):
    """Undo one change in the activity's history (history: can_undo). Raises NotWaiting when it can't be. Commits. Returns the kind's
    module."""
    got = next((h for h in history(db, act_id) if h['id'] == change_id), None)
    if got is None:
        raise NotWaiting('This activity does not have that change')
    if got['blocked_by']:
        raise NotWaiting(f'First undo the later change: {got["blocked_by"]}')
    if not got['can_undo']:
        raise NotWaiting('That change is already undone' if got['undone'] else 'You cannot undo that change')
    m = kind(got['kind'])
    m.undo(db, act_id, rider_id, got)
    return m


# ---------- what re-runs what ----------

def columns_of(facets):
    """The Activity columns these facets stand for (_COLUMNS): what uplift.refresh takes as newly recorded."""
    return tuple(c for f in facets for c in _COLUMNS.get(f, ()))


def changed(db, act_id, facets, derived=False, by=None, columns=None):
    """Something wrote these facets (FACETS) of an activity: every check that reads one of them looks again, in order, each kind here (its
    rerun, for those that have one), "looks wrong" last as it reads everything. A check only ever looks again at a finding not yet answered,
    so nothing goes round in a loop. by: the kind whose answer wrote them, which doesn't look again at its own figures (an uplift day would
    take its figures without the lifts for the recorded ones). columns: the Activity columns written, when fewer than the facets stand for
    (columns_of): an uplift day takes only those as newly recorded ("Use the elapsed time" writes the moving time and the speed, not the
    distance). derived: its best and segment efforts worked out again too, once. Does not commit."""
    facets = frozenset(facets)
    unknown = facets - set(FACETS)
    if unknown:
        raise ValueError(f'unknown facets {sorted(unknown)}')
    for k, m in kinds().items():
        if k != by and hasattr(m, 'rerun') and facets & m.READS:
            m.rerun(db, act_id, facets, columns)
    if derived and facets & {'track', 'heights', 'figures', 'sport'}:
        from services import duplicates
        duplicates.rebuild_derived(db, act_id)
