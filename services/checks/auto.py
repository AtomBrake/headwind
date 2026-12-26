"""The fixes Headwind makes without asking (docs/CHECKS-PLAN.md, step 5), each a kind of check of its own: the distance a speed sensor made up
(distance), a top speed from a spike or a faulty sensor (top_speed), Strava's climb in place of the file's impossible one (file_climb), the
moving time from the track (moving_time) and a ride or run in one of Zwift's made-up worlds made an indoor one (zwift_sport). This module is
what they share; each kind's module says what it fixes and how it puts it back.

- A fix writes the kind's row, status auto, and a history entry (ActivityChange, byAthlete 0, no answer) with the Activity columns it wrote,
  before and after (note). One row per fix: an activity nothing was put right on has none of these kinds' rows, not a fine row each.
- They're never asked, so never counted in To check: the lists find them with check=auto (activity_filters), a choice of which fix inside it
  (why=<kind>), and the activity page's Changes card has each with Undo.
- Undo puts `before` back through the kind (its put_back, which says what it wrote, for changed()), marks the entry undone and sets the row
  kept: the athlete has said the recording is right, so no path fixes it again. Every path that fixes asks is_kept first; a file read again
  for one kept gets its `before` back (as_kept, saved).
- A fix the parser makes as it reads a file is carried in the parsed activity, act['autoFixes'] = {kind: {'before': {...}, 'after': {...},
  'streamKey': where the streams keep what was replaced}}, until it's saved (saved: routes/import_rides._insert, the Garmin sync) or a
  re-import's changes are taken (services/reimport.resolve). A crop on Strava or Garmin works the figures out again and drops them
  (parser.crop), and a figure Strava or Garmin gives in place of the file's drops its fix (drop).
- An entry whose `before` is empty is what was done before anything was kept of the original (a top speed fixed before step 5): the history
  says so, with no Undo."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)

KINDS = ('distance', 'top_speed', 'moving_time', 'file_climb', 'zwift_sport', 'gpx_totals', 'track_climb', 'file_figures')     # the order the list's choice gives them in
LIST_LABEL = 'Fixed without asking'                     # check=auto on the activity lists (services/activity_filters.CHECK)


def module(kind_name):
    from services import checks
    return checks.kind(kind_name)


# ---------- the parsed activity's fixes ----------

def fix(act, kind_name, before, after, stream_key=None, what=None):
    """A fix made to a parsed activity before it's saved: kept in act['autoFixes'] for saved() to write (services/parser.auto_fix, where the
    parser's own are made). Nothing when it changed nothing."""
    from services.parser import auto_fix
    return auto_fix(act, kind_name, before, after, stream_key, what)


def drop(act, *kind_names):
    """These fixes no longer hold: a figure from Strava or Garmin took the place of the one put right (services/parser.auto_drop)."""
    from services.parser import auto_drop
    return auto_drop(act, *kind_names)


def fixes_of(act):
    got = act.get('autoFixes') or {}
    if isinstance(got, str):
        try:
            got = json.loads(got)
        except ValueError:
            got = {}
    return got if isinstance(got, dict) else {}


# ---------- rows and history ----------

def is_kept(db, act_id, kind_name):
    """True when the athlete has said this activity's recording is right for this kind (an automatic fix undone): it isn't fixed again."""
    try:
        return bool(db.execute("SELECT 1 FROM ActivityCheck WHERE activityId=? AND kind=? AND status='kept'", [act_id, kind_name]).fetchone())
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet
        return False


def kept_ids(db, kind_name):
    """The ids of the activities kept as recorded for this kind (a start-up repair leaves them out)."""
    try:
        return {r[0] for r in db.execute("SELECT activityId FROM ActivityCheck WHERE kind=? AND status='kept'", [kind_name])}
    except sqlite3.OperationalError:
        return set()


def kept_sql(kind_name, col='id'):
    """SQL true for an activity not kept as recorded for this kind (for a repair's own query). The kind is one of KINDS, never a request's."""
    if kind_name not in KINDS:
        raise ValueError(kind_name)
    return f"{col} NOT IN (SELECT activityId FROM ActivityCheck WHERE kind='{kind_name}' AND status='kept')"


def note(db, act_id, kind_name, before, after, stream_key=None, at=None, what=None):
    """A fix made without asking: the kind's row auto and an entry in the activity's history (before and after: {Activity column: value}).
    Not for one kept as recorded, and not twice for the same fix (the newest entry of the kind already has this `after`). Returns the entry's
    id, or None when nothing was written. Does not commit."""
    from services import checks
    m = module(kind_name)
    try:
        if is_kept(db, act_id, kind_name):
            return None
        last = newest(db, act_id, kind_name)
        if last and last['after'] == after:
            return None
        sport = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
        db.execute('''INSERT INTO ActivityCheck (activityId, kind, status, answer, detail, version, sport, checkedAt, answeredAt)
                      VALUES (?, ?, 'auto', NULL, NULL, ?, ?, COALESCE(?, datetime('now')), COALESCE(?, datetime('now')))
                      ON CONFLICT(activityId, kind) DO UPDATE SET status='auto', answer=NULL, version=excluded.version, sport=excluded.sport,
                          checkedAt=excluded.checkedAt, answeredAt=excluded.answeredAt''',
                   [act_id, kind_name, m.VERSION, sport[0] if sport else None, at, at])
        return checks.record(db, act_id, kind_name, what or m.WHAT, None, by_athlete=False, before=before or None, after=after,
                             stream_key=stream_key, at=at)
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet
        log.debug('%s fix on %s not recorded', kind_name, act_id, exc_info=True)
        return None


def newest(db, act_id, kind_name):
    """The kind's newest entry not undone, with before and after read, or None."""
    try:
        r = db.execute('''SELECT * FROM ActivityChange WHERE activityId=? AND kind=? AND undoneAt IS NULL AND after IS NOT NULL
                          ORDER BY id DESC LIMIT 1''', [act_id, kind_name]).fetchone()
    except sqlite3.OperationalError:
        return None
    if not r:
        return None
    out = dict(r)
    out['before'], out['after'] = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
    return out


def _put_columns(db, act_id, cols):
    """Write these Activity columns, the average speed following the distance and moving time. Does not commit. Returns the columns written."""
    if not cols:
        return ()
    db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in cols)}, updatedAt=datetime('now') WHERE id=?", [*cols.values(), act_id])
    written = tuple(cols)
    if {'distance', 'movingTime'} & set(cols):
        db.execute('''UPDATE Activity SET averageSpeed=CASE WHEN movingTime > 0 THEN ROUND(distance * 1.0 / movingTime, 4) ELSE averageSpeed END
                      WHERE id=?''', [act_id])
        written += ('averageSpeed',)
    return written


def saved(db, act_id, act, written=None):
    """After a parsed activity is saved (a new one, or a re-import's figures taken, `written`: the Activity columns that were): each of its
    fixes is noted; for a kind the athlete keeps as recorded, its `before` goes back instead. A fix whose columns weren't all written, or
    were written with other values, isn't this activity's. Does not commit. Returns the kinds noted."""
    noted = []
    fixes = fixes_of(act)
    if not fixes:
        return noted
    try:
        cur = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    except sqlite3.OperationalError:
        return noted
    if not cur:
        return noted
    for kind_name, f in fixes.items():
        m = module(kind_name)
        after, before = f.get('after') or {}, f.get('before') or {}
        if not m or not after:
            continue
        if written is not None and not set(after) <= set(written):
            continue
        now = {**dict(cur), **({'calories': cur['caloriesRaw']} if cur['caloriesRaw'] is not None else {})}     # before the athlete's adjustment
        if any(c in now and now[c] != v for c, v in after.items()):
            continue
        if is_kept(db, act_id, kind_name):
            if hasattr(m, 'put_back_parsed'):
                m.put_back_parsed(db, act_id, f)
            else:
                _put_columns(db, act_id, before)
            continue
        if note(db, act_id, kind_name, before, after, stream_key=f.get('streamKey'), what=f.get('what')):
            noted.append(kind_name)
    return noted


def as_kept(db, act_id, act):
    """A file read again for an activity already saved, before it's compared with what's saved (services/reimport.propose): the fixes of the
    kinds kept as recorded are taken back, so the athlete's "the recording is right" isn't offered as a change. Returns the act."""
    for kind_name, f in list(fixes_of(act).items()):
        if is_kept(db, act_id, kind_name):
            before = f.get('before') or {}
            act.update(before)
            if {'distance', 'movingTime'} & set(before) and act.get('distance') and act.get('movingTime'):      # the speed goes with them
                act['averageSpeed'] = round(act['distance'] / act['movingTime'], 4)
            drop(act, kind_name)
    return act


# ---------- what each kind module shares ----------

def can_undo(db, act_id, change, columns):
    """An automatic fix can be undone while what it wrote is still what's saved (`columns` of its after: a re-import, an answer since, may
    have moved them on), and while what it replaced was kept (an empty `before`: fixed before anything was)."""
    before = change['before'] if isinstance(change['before'], dict) else json.loads(change['before'] or '{}') or {}
    after = change['after'] if isinstance(change['after'], dict) else json.loads(change['after'] or '{}') or {}
    if not before or not after:
        return False
    want = {c: v for c, v in after.items() if c in columns}
    if not want:
        return False
    r = db.execute(f"SELECT {', '.join(want)} FROM Activity WHERE id=?", [act_id]).fetchone()
    return bool(r) and all(r[c] == v for c, v in want.items())


def undo(db, act_id, rider_id, change, put_back):
    """The Changes card's Undo of an automatic fix (services/checks.undo, which has checked it can be): `put_back(db, act_id, change)` puts
    the recording back and returns the facets it wrote (and the columns, when fewer than they stand for); the entry is marked undone and the
    row kept, so it isn't fixed again; the checks that read what was written look again. Commits."""
    from services import checks, friend_rides
    from services.checks import NotWaiting
    r = db.execute('SELECT * FROM ActivityChange WHERE id=? AND activityId=?', [change['id'], act_id]).fetchone()
    if not r or friend_rides.friend_of(db, act_id) or \
            not db.execute('SELECT 1 FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone():
        raise NotWaiting('This activity does not have that change')
    ch = dict(r)
    ch['before'], ch['after'] = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
    m = module(r['kind'])
    if r['undoneAt'] or not m.can_undo(db, act_id, ch):
        raise NotWaiting('You cannot undo that change')
    facets, columns, derived = put_back(db, act_id, ch)
    db.execute("UPDATE ActivityChange SET undoneAt=datetime('now') WHERE id=?", [ch['id']])
    checks.set_status(db, act_id, r['kind'], checks.KEPT, 'keep')
    if facets:
        checks.changed(db, act_id, facets, derived=derived, columns=columns)
    db.commit()


def put_columns(db, act_id, change):
    """put_back for a fix of figures: `before` written back, the average speed following. Returns (facets, columns, derived)."""
    return {'figures'}, _put_columns(db, act_id, change['before']), False


def answer(db, act_id, rider_id, kind_name, answer_id):
    """'undo' (the only answer these kinds have, from the API or a form): the kind's newest fix undone. Commits."""
    from services.checks import NotWaiting
    ch = newest(db, act_id, kind_name)
    m = module(kind_name)
    if not ch or not m.can_undo(db, act_id, ch):
        raise NotWaiting('There is no fix to undo')
    m.undo(db, act_id, rider_id, ch)
    return True


# ---------- the one-off pass over what was fixed before ----------

_FAULTS = 'SensorFaultFound'         # a temporary table: this connection's only, so never another database's or an earlier start's


def faults_found(db):
    """The ids of the activities whose speed sensor made distance up, when migrate has just looked at every one on this connection, else None.
    Once: forgotten as it's read, so it's never used after anything else has changed the streams."""
    try:
        ids = {r[0] for r in db.execute(f'SELECT activityId FROM temp.{_FAULTS}')}
    except sqlite3.OperationalError:
        return None
    db.execute(f'DROP TABLE temp.{_FAULTS}')
    return ids


def migrate(db):
    """Database step 49's pass over every activity with a device's distance and a GPS track, each read once: the distance a speed sensor made
    up (distance.found) and a top speed taken from the GPS for it (top_speed.found), found from the streams, which keep the device's distance.
    (rawData.fileClimb is file_climb.migrate's.) The faults found are kept for the start-up repair that looks for the same ones
    (faults_found). Does not commit. Returns {kind: how many}."""
    from services import sensor_distance
    from services import streams as _streams
    from services.checks import distance, top_speed
    out = {'distance': 0, 'top_speed': 0}
    db.execute(f'DROP TABLE IF EXISTS temp.{_FAULTS}')
    db.execute(f'CREATE TEMP TABLE {_FAULTS} (activityId TEXT PRIMARY KEY)')
    ids = [r[0] for r in db.execute(f"SELECT id FROM Activity WHERE {_streams.has_sql()}")]
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        for r in db.execute(f"SELECT id, sportType, distance, maxSpeed, {_streams.sql()} FROM Activity WHERE id IN ({','.join('?' * len(chunk))})",
                            chunk).fetchall():
            try:
                cut, streams = sensor_distance.made_up_in(r['streams'] or '{}', r['sportType'])
            except (TypeError, ValueError):
                continue
            if cut:
                db.execute(f'INSERT INTO temp.{_FAULTS} (activityId) VALUES (?)', [r['id']])
                out['distance'] += distance.found(db, r, streams, cut)
                out['top_speed'] += top_speed.found(db, r, streams, cut)
    return out


# ---------- Settings → Status and logs and the list ----------

def counts(db, since_id=0):
    """{kind: activities fixed} of the rider's own, from history entries after `since_id`: the Status and logs page's notice."""
    try:
        rows = db.execute(f'''SELECT ch.kind, COUNT(DISTINCT ch.activityId) FROM ActivityChange ch JOIN ActivityCheck c
                                  ON c.activityId = ch.activityId AND c.kind = ch.kind AND c.status = 'auto'
                              WHERE ch.id > ? AND ch.byAthlete = 0 AND ch.kind IN ({', '.join(repr(k) for k in KINDS)}) AND ch.undoneAt IS NULL
                              GROUP BY ch.kind''', [since_id]).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {k: n for k, n in rows}


def last_change_id(db):
    try:
        return db.execute('SELECT COALESCE(MAX(id), 0) FROM ActivityChange').fetchone()[0]
    except sqlite3.OperationalError:
        return 0


TASK = 'startup:fixed_without_asking'                  # the Status and logs page's notice, linked to check=auto (services/tasks.overview)


def notice(db, since_id, why=None):
    """One Status and logs page notice for the fixes written since `since_id` (a start's repairs, the one-off pass over what was fixed before), linked to
    check=auto: how many of each, with `why` (what the repair did, one sentence each by kind) after. None written when there were none. Does not
    commit. Returns the counts."""
    from services import tasks
    got = counts(db, since_id)
    if not got:
        return got
    parts = []
    for k in KINDS:
        if got.get(k):
            m = module(k)
            parts.append(m.count_text(got[k]))
    text = (('Headwind corrected these automatically. The Changes card of each activity shows the correction, with Undo if Headwind kept the old '
             'value: ')
            + '; '.join(parts) + '.')
    if why:
        text += ' ' + ' '.join(why)
    tasks.record(db, TASK, 'Fixed without asking', text)
    return got
