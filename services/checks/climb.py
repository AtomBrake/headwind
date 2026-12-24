"""The climb checked against the map (services/elevation.py) as one kind of check: its findings, answers and undo as every kind has them
(services/checks), and the move of its old table, ActivityElevationCheck, onto ActivityCheck (migrate, database step 45).

Its statuses there: open (looks wrong, waiting: the old 'review'), fine ('checked'), kept ('dismissed': the recorded heights kept), fixed
('applied', answer 'ground' or 'stretches'), skipped and failed (the old 'error', tried again by the next check). detail is the comparison's
figures and stretches, as the old table's result was. It doesn't look again when something else changes the heights: a check costs terrain
lookups, so that's the elevation job's (services/elevation.backfill_missing)."""

KIND = 'climb'
LIST_LABEL = 'Climb looks wrong against the map'        # the activity lists' choice (services/activity_filters.CHECK)
VERSION = 1
READS = frozenset({'track', 'heights', 'sport'})
ANSWER_IDS = ('stretches', 'ground', 'keep', 'revert', 'undo')       # 'revert' is the phone API's word for 'undo' since api 9
# The selection bar's answers on a list filtered to this kind (services/activity_filters.ActivityFilters.answers): (id, label, confirm)
MANY = (('stretches', 'Fix where it left the ground', ("Use the ground's heights where the recording left it, on {n}? Headwind keeps the "
                                                       'recorded heights.')),
        ('ground', "Use the ground's heights", "Use the ground's heights for all of {n}? Headwind keeps the recorded heights."),
        ('keep', 'Keep what was recorded', 'Keep the recorded heights on {n}? Headwind will not ask again.'))
STATUS_FROM_OLD = {'review': 'open', 'checked': 'fine', 'dismissed': 'kept', 'applied': 'fixed', 'error': 'failed', 'skipped': 'skipped'}
WHAT = {'ground': "Heights from the map, in place of the recording's",
        'stretches': 'Heights from the map where the recording left the ground',
        'keep': 'The recorded heights kept, though the climb looked wrong against the map'}
DONE = {'stretches': 'Headwind corrected the heights where the recording left the ground. It keeps the recorded heights.',     # what the web page says once answered
        'ground': 'The heights are now those of the ground. Headwind keeps the recorded heights.',
        'keep': 'Headwind kept the recorded heights.',
        'undo': 'The recorded heights are in use again.', 'revert': 'The recorded heights are in use again.'}


def count_text(n):
    """The dashboard's and To review's line for n climbs waiting."""
    return (f"{n:,} activit{'y has' if n == 1 else 'ies have'} a climb that is very different from the ground along the track, from the map.")


def finding(db, act_id, rider_id, web=False, inputs=False):
    from services import elevation
    return elevation.finding(db, act_id, rider_id)


def answer(db, act_id, rider_id, answer_id, given=None):
    """'stretches' and 'ground' (elevation.apply, only where the recording left the ground or throughout), 'keep' (elevation.dismiss), 'undo'
    and 'revert' (elevation.revert). Commits."""
    from services import elevation
    from services.checks import NotWaiting
    if answer_id == 'keep':
        done = elevation.dismiss(db, act_id, rider_id)
    elif answer_id in ('undo', 'revert'):
        if not elevation.revert(db, act_id, rider_id):
            raise NotWaiting('This activity already uses its recorded heights')
        return True
    else:
        done = elevation.apply(db, act_id, rider_id, stretches_only=answer_id == 'stretches')
    if not done:
        raise NotWaiting('This activity has no question about its climb')
    return True


def answer_many(db, act_ids, rider_id, answer_id, on_each=None):
    """To review's and the lists' answer for many: elevation.answer_many's counts."""
    from services import elevation
    if answer_id not in elevation.ANSWERS:
        raise LookupError(f'{answer_id!r} is not an answer for more than one climb')
    return elevation.answer_many(db, act_ids, rider_id, answer_id, on_each)


def can_undo(db, act_id, change):
    """A change from the map can be undone while the heights are still from the map."""
    r = db.execute('SELECT elevationSource FROM Activity WHERE id=?', [act_id]).fetchone()
    return bool(r) and r['elevationSource'] in ('ground', 'patched')


def undo(db, act_id, rider_id, change):
    from services import elevation
    from services.checks import NotWaiting
    if not elevation.revert(db, act_id, rider_id):
        raise NotWaiting('This activity already uses its recorded heights')


def migrate(db):
    """ActivityElevationCheck's rows onto ActivityCheck, with their answers in the activities' history: one fixed from the map with its climb
    before and after (elevationGainRecorded, which revert puts back), one kept as recorded with nothing changed. Then the old table goes.
    Nothing when there's no old table. Does not commit. Returns how many rows moved."""
    from services import checks
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ActivityElevationCheck'").fetchone():
        return 0
    checks.ensure_schema(db)
    rows = db.execute('''SELECT c.activityId, c.status, c.result, c.error, c.checkedAt, a.sportType, a.elevationSource, a.elevationGainRecorded,
                                a.totalElevationGain
                         FROM ActivityElevationCheck c LEFT JOIN Activity a ON a.id = c.activityId''').fetchall()
    for r in rows:
        status = STATUS_FROM_OLD.get(r['status'], 'failed')
        source = r['elevationSource'] or 'recorded'
        answer_id = ('ground' if source == 'ground' else 'stretches' if source == 'patched' else None) if status == 'fixed' else \
            'keep' if status == 'kept' else None
        db.execute('''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, answer, detail, version, sport, error, checkedAt, answeredAt)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                   [r['activityId'], KIND, status, answer_id, r['result'], VERSION, r['sportType'], r['error'], r['checkedAt'],
                    r['checkedAt'] if status in ('fixed', 'kept') else None])
        if status == 'fixed' and answer_id:
            checks.record(db, r['activityId'], KIND, WHAT[answer_id], answer_id, before={'totalElevationGain': r['elevationGainRecorded']},
                          after={'totalElevationGain': r['totalElevationGain']}, stream_key='altitudeRecorded', at=r['checkedAt'])
        elif status == 'kept':
            checks.record(db, r['activityId'], KIND, WHAT['keep'], 'keep', at=r['checkedAt'])
    for name in ('ActivityElevationCheck_gone', 'ActivityElevationCheck_renamed'):
        db.execute(f'DROP TRIGGER IF EXISTS {name}')
    db.execute('DROP INDEX IF EXISTS idx_elevationcheck_status')
    db.execute('DROP TABLE ActivityElevationCheck')
    return len(rows)
