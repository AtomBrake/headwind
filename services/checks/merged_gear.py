"""The gear of an activity recorded twice as one kind of check: whether the bike or kit it is on is the one its other recording says, the
athlete's answer, its undo and its history (services/checks), and the move of the old answers (ActivityDuplicate.gearChecked) onto
ActivityCheck (migrate, database step 48).

When the same activity is recorded twice (services/duplicates.py) and both recordings are on gear, the one kept wins without a word, often the
wrong way round: a Garmin ride given the default bike while its Strava copy names the bike ridden. services/merged_gear.conflicts finds them;
this kind asks. Its statuses: open (the two disagree and nobody has said), fine (they don't any more), fixed (put on the other recording's gear,
answer 'use') and kept (its own gear is right, 'keep'). An open row's detail is what was found: {dupId, source, ride, kept: {id, name},
other: {id, name, retired}, fromStrava}.

It is about the gear, not the sport, so it doesn't fit the facets as the others do: no other check reads the gear, so its answer writes no
facet and re-runs nothing. It reads the sport (a ride is compared by bike, anything else by kit), and is refreshed, cheaply, when its counts,
its list or its page are read (refresh), since the gear and the copies set aside change on many paths. Off with the Gear feature."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)

KIND = 'merged_gear'
LIST_LABEL = 'Recorded twice on different gear'          # the activity lists' choice (services/activity_filters.CHECK)
SHOWN = 70                                               # last: the gear changes no figure
VERSION = 1
READS = frozenset({'sport'})
WRITES = frozenset()
ANSWER_IDS = ('use', 'keep', 'undo')
WHAT = {'use': 'The gear of the other recording, and not of this one',
        'keep': 'The gear did not change, but the other recording has different gear'}
DONE = {'use': 'The activity now has the gear of the other recording.', 'keep': 'The gear did not change. Headwind will not ask again.', 'undo': ('The activity has its old '
                                                                                                                    'gear again.')}
MANY = (('use', "Use the other recording's gear", 'Use the gear of the other recording for {n}?'),
        ('keep', 'Keep the gear they have', 'Keep the gear of {n}? Headwind will not ask again.'))
_KEEP = ('dupId', 'source', 'ride', 'kept', 'other', 'fromStrava', 'fromGarmin')


def enabled(rider_id):
    """Asked only with the Gear feature on for the rider (services/features)."""
    from services import features
    return features.on('gear', rider_id)


def count_text(n):
    """The dashboard's and To review's line for n activities waiting."""
    return (f"{n:,} activit{'y was' if n == 1 else 'ies were'} recorded two times with different gear. Only one can be correct.")


# ---------- working it out ----------

def _found(db, rider_id=None, act_ids=None):
    """{activity id: detail} from merged_gear.conflicts: the first copy set aside on other gear."""
    from services import merged_gear
    try:
        if act_ids is None:
            found = merged_gear.conflicts(db, rider_id)
        else:
            found = [c for a in dict.fromkeys(act_ids) for c in merged_gear.conflicts(db, primary_id=a)]
    except sqlite3.OperationalError:                   # a bare database with no gear or duplicate tables yet
        return {}
    out = {}
    for c in found:
        out.setdefault(c['id'], {k: c[k] for k in _KEEP if k in c})
    return out


def refresh(db, rider_id=None, act_ids=None, commit=True):
    """Bring the rows up to date: an activity on other gear than its copy set aside is asked, one that no longer is is fine. The rider's (or
    everyone's but friends'), or only `act_ids`. Answered rows are left alone. Commits when it wrote, unless `commit` is False. Returns how
    many it wrote."""
    from services import checks
    found = _found(db, rider_id, act_ids)
    where, args = [f"c.kind = '{KIND}'", "c.status IN ('open', 'fine')"], []
    if rider_id is not None:
        where.append('a.riderId = ?'); args.append(rider_id)
    if act_ids is not None:
        ids = list(dict.fromkeys(act_ids))
        where.append(f"c.activityId IN ({','.join('?' * len(ids))})"); args += ids
    try:
        rows = {r['activityId']: dict(r) for r in db.execute(f'''SELECT c.activityId, c.status, c.detail, c.version, a.sportType
                                                                  FROM ActivityCheck c JOIN Activity a ON a.id = c.activityId
                                                                  WHERE {' AND '.join(where)}''', args)}
    except sqlite3.OperationalError:
        return 0
    n = 0
    for act_id in set(rows) | set(found):
        r = rows.get(act_id)
        detail = found.get(act_id)
        status = 'open' if detail else 'fine'
        if r is None:
            if not detail:
                continue
            if checks.row(db, act_id, KIND):           # answered: conflicts() leaves those out, so this is one answered meanwhile
                continue
        elif r['status'] == status and json.loads(r['detail'] or 'null') == detail and r['version'] == VERSION:
            continue
        sport = r['sportType'] if r else db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()[0]
        checks.save(db, act_id, KIND, status, detail, version=VERSION, sport=sport)
        n += 1
    if n and commit:
        db.commit()
    return n


def fill(db):
    """Every start: every rider's rows refreshed. Does not commit."""
    return refresh(db, commit=False)


def rerun(db, act_id, facets, columns=None):
    """The sport changed (services/checks.changed): a ride is compared by bike, anything else by kit. Does not commit."""
    refresh(db, act_ids=[act_id], commit=False)


# ---------- the finding ----------

def _name(db, ride, gear_id):
    from services import gear, kit
    if gear_id is None:
        return 'no gear'
    try:
        g = gear.get_bike(db, gear_id) if ride else kit.get(db, gear_id)
    except (sqlite3.OperationalError, AttributeError):
        g = None
    return g['name'] if g else 'deleted gear'


def finding(db, act_id, rider_id, web=False, inputs=False):
    """The gear as one of an activity's findings (the activity page's To check card, the phone API's findings): {kind: 'merged_gear', waiting,
    can_revert, title, text, answers, merged_gear: {ride, kept, other, source, fromStrava}}. While it waits, 'use' (the other recording's) and
    'keep'; once moved, 'undo' while it is still on that gear. None with the Gear feature off, nothing to ask or undo, or not the rider's."""
    from services import checks
    if not enabled(rider_id):
        return None
    a = db.execute('SELECT id, sportType FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a:
        return None
    refresh(db, act_ids=[act_id])
    check = checks.row(db, act_id, KIND)
    if not check:
        return None
    if check['status'] == checks.FIXED:
        ch = _newest(db, act_id)
        if not ch or not can_undo(db, act_id, ch):
            return None
        col = next(iter(ch['before']))
        was = _name(db, col == 'bikeId', ch['before'][col])
        return {'kind': KIND, 'waiting': False, 'can_revert': True, 'title': "On the other recording's gear",
                'text': f"{ch['what']}: it was on {was}.",
                'answers': [{'id': 'undo', 'label': f'Back to {was}', 'confirm': None}],
                'merged_gear': {'ride': col == 'bikeId', 'kept': None, 'other': None, 'source': None, 'fromStrava': False}}
    if check['status'] != checks.OPEN or not check['detail']:
        return None
    d = check['detail']
    what = 'bike' if d['ride'] else 'gear'
    noun = 'ride' if d['ride'] else 'activity'
    other = d['other']['name'] + (' (retired)' if d['other'].get('retired') else '')
    text = (f"This {noun} has {d['kept']['name']}. The other recording{' (' + d['source'] + ')' if d.get('source') else ''} has "
            f"{other}{', from its Strava export' if d.get('fromStrava') else ''}. Only one can be correct.")
    if d.get('fromGarmin'):
        text = f"This {noun} has {d['kept']['name']}, from its Strava export. Garmin Connect has {other}. Only one can be correct."
    return {'kind': KIND, 'waiting': True, 'can_revert': False, 'title': f'Recorded on a different {what}', 'text': text,
            'answers': [{'id': 'use', 'label': f"Use {d['other']['name']}", 'confirm': None},
                        {'id': 'keep', 'label': f"{d['kept']['name']} is right", 'confirm': None}],
            'merged_gear': {k: d.get(k) for k in ('ride', 'kept', 'other', 'source', 'fromStrava')}}


# ---------- answers ----------

def _put(db, act_id, ride, gear_id, by_hand=True):
    """The activity onto this bike or kit (None for none), its PRs and its bike's parts following. Does not commit."""
    from services import gear, kit
    if ride:
        gear.set_ride_bike(db, act_id, gear_id, by_hand)
        if gear_id is not None:
            gear.evaluate_alerts(db, rider_id=gear.get_bike(db, gear_id)['riderId'])   # the bike's parts may be due now
    else:
        kit.set_activity_kit(db, act_id, gear_id, by_hand)


def answer(db, act_id, rider_id, answer_id, given=None):
    """'use' puts it on the other recording's gear and 'keep' leaves it on its own, while it's asked; 'undo' takes it back to the gear it had,
    and asks again. Commits."""
    from services import checks, friend_rides
    from services.checks import NotWaiting
    a = db.execute('SELECT bikeId, bikeAuto, kitId, kitAuto FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a or friend_rides.friend_of(db, act_id):
        raise NotWaiting('You can only answer for your own activities')
    if answer_id == 'undo':
        ch = _newest(db, act_id)
        if not ch or not can_undo(db, act_id, ch):
            raise NotWaiting('There is no gear to undo')
        _undo(db, act_id, ch)
        db.commit()
        return True
    refresh(db, act_ids=[act_id], commit=False)
    check = checks.row(db, act_id, KIND)
    if not check or check['status'] != checks.OPEN or not check['detail']:
        raise NotWaiting('This activity has no question about its gear')
    d = check['detail']
    auto = 'bikeAuto' if d['ride'] else 'kitAuto'
    if answer_id == 'keep':
        from services.gear import BY_HAND
        db.execute(f'UPDATE Activity SET {auto}=? WHERE id=?', [BY_HAND, act_id])      # said to be right: chosen now, whatever gave it
        checks.set_status(db, act_id, KIND, checks.KEPT, 'keep')
        checks.record(db, act_id, KIND, f"{WHAT['keep']}: {d['kept']['name']}, the other recording on {d['other']['name']}", 'keep')
    else:
        col = 'bikeId' if d['ride'] else 'kitId'
        try:
            _put(db, act_id, d['ride'], d['other']['id'])
        except ValueError as exc:
            raise NotWaiting(str(exc)) from None
        checks.record(db, act_id, KIND, f"{WHAT['use']}: {d['other']['name']} for {d['kept']['name']}", 'use',
                      before={col: a[col], auto: a[auto]}, after={col: d['other']['id']})
        checks.set_status(db, act_id, KIND, checks.FIXED, 'use')
    db.commit()
    return True


def _newest(db, act_id):
    try:
        r = db.execute(f'''SELECT * FROM ActivityChange WHERE activityId=? AND kind='{KIND}' AND undoneAt IS NULL AND after IS NOT NULL
                           ORDER BY id DESC LIMIT 1''', [act_id]).fetchone()
    except sqlite3.OperationalError:
        return None
    if not r:
        return None
    out = dict(r)
    out['before'], out['after'] = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
    return out


def can_undo(db, act_id, change):
    """A move onto the other recording's gear can be undone while it is still on that gear."""
    after = change['after'] if isinstance(change['after'], dict) else json.loads(change['after'] or '{}') or {}
    if not after:
        return False
    col, gid = next(iter(after.items()))
    r = db.execute(f'SELECT {col} FROM Activity WHERE id=?', [act_id]).fetchone() if col in ('bikeId', 'kitId') else None
    return bool(r) and r[0] == gid


def _undo(db, act_id, ch):
    """Back on the gear it had (none, when that gear has gone since), the change marked undone, and asked again. Does not commit."""
    from services import checks
    col, gid = next(iter(ch['before'].items()))
    ride = col == 'bikeId'
    try:
        _put(db, act_id, ride, gid, by_hand=False)
        auto = 'bikeAuto' if ride else 'kitAuto'
        if auto in ch['before']:                       # a default again, if it was one; not in an answer from before it was kept
            db.execute(f'UPDATE Activity SET {auto}=? WHERE id=?', [ch['before'][auto], act_id])
    except ValueError:
        _put(db, act_id, ride, None, by_hand=False)
    db.execute("UPDATE ActivityChange SET undoneAt=datetime('now') WHERE id=?", [ch['id']])
    checks.save(db, act_id, KIND, checks.FINE, None, version=VERSION,
                sport=db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()[0])
    refresh(db, act_ids=[act_id], commit=False)


def undo(db, act_id, rider_id, change):
    """The Changes card's Undo (services/checks.undo): `change` is its history entry. Commits."""
    from services import friend_rides
    from services.checks import NotWaiting
    r = db.execute('SELECT * FROM ActivityChange WHERE id=? AND activityId=? AND kind=?', [change['id'], act_id, KIND]).fetchone()
    if not r or friend_rides.friend_of(db, act_id) or \
            not db.execute('SELECT 1 FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone():
        raise NotWaiting('This activity does not have that change')
    ch = dict(r)
    ch['before'], ch['after'] = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
    if r['undoneAt'] or not can_undo(db, act_id, ch):
        raise NotWaiting('You cannot undo that change')
    _undo(db, act_id, ch)
    db.commit()


# ---------- the move from ActivityDuplicate.gearChecked ----------

def migrate(db):
    """A copy set aside whose gear the athlete said was wrong for it (ActivityDuplicate.gearChecked: the one kept is right) becomes a kept row
    for the activity kept, with its answer in the history. The column stays, read no more. The ones still waiting are found by the next
    refresh. Does not commit. Returns how many rows were written."""
    from services import checks
    checks.ensure_schema(db)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ActivityDuplicate'").fetchone() or \
            'gearChecked' not in {r[1] for r in db.execute('PRAGMA table_info(ActivityDuplicate)').fetchall()}:
        return 0
    rows = db.execute('''SELECT DISTINCT d.primaryId, a.sportType FROM ActivityDuplicate d JOIN Activity a ON a.id = d.primaryId
                         WHERE d.gearChecked = 1''').fetchall()
    for r in rows:
        db.execute('''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, answer, version, sport, checkedAt, answeredAt)
                      VALUES (?, ?, 'kept', 'keep', ?, ?, datetime('now'), datetime('now'))''', [r['primaryId'], KIND, VERSION, r['sportType']])
        checks.record(db, r['primaryId'], KIND, WHAT['keep'], 'keep')
    return len(rows)
