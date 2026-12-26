""""Looks wrong" (services/sanity.py) as one kind of check: an activity that broke a sanity limit, the athlete's answer, its undo and its history
(services/checks), and the move of its answers on Activity (flagReason, flagDismissed) and rawData (fileMoving, fileStart) onto ActivityCheck and
ActivityChange (migrate, database step 47).

Its statuses there: open (a limit broken and nobody has said: the old flagReason without flagDismissed), fine (nothing broken), kept ("It's
right", answer 'keep': the old flagDismissed, never asked again) and fixed (an answer put it right: 'elapsed', 'strava_climb', 'spike',
'set_start').

A top speed or top heart rate it finds says where the readings behind it are (sanity.spikes, worked out from the streams when the finding is
read: at what distance and time, and whether it's a spike or a stretch), and 'spike' ("Leave out the spike") leaves a spike's readings out of
their stream and works the figure out again (sanity.leave_out_spikes); the stream as recorded is kept beside it (velocity_smoothRecorded,
heartrateRecorded: the history entry's streamKey, comma-separated) for the undo. One that is real movement at the start or the end (a watch
left on in the car) can't be left out, as the distance counted it: 'crop' cuts that end off (to_crop, services/crop.py). Its history entry
and undo are the crop's own.
An open row's detail is {reasons: [the readable reasons, in the athlete's units when found], groups: [sanity.GROUPS keys]}; a kept row keeps
the reasons it had when it was kept. A fix that puts right only part of it (the elapsed time cures the speed, the heart rate is still a sensor
fault) leaves it open with fewer reasons, the change in its history. A fixed one is flagged again if something later makes it look wrong (an
import accepted): only kept is final, as flagDismissed always was.

Activity.flagReason and flagDismissed stay as the mirror the analytics (sanity.SANE_SQL), a friend's page, Recently deleted and a friend's feed
read: note() is the one place that writes flagReason, with the row, and keep() the one that sets flagDismissed. It is checked on every save of
every sport, friends' too (sanity.flag calls note), so it needs no stale rows; changed() runs it last, as it reads everything. Its fill, at
every start, checks an activity with no row, or one checked at another VERSION: a bump checks everything against new limits."""
import json
import logging
import sqlite3

from services import batches

log = logging.getLogger(__name__)

KIND = 'looks_wrong'
LIST_LABEL = 'Looks wrong'                              # the activity lists' choice (services/activity_filters.CHECK)
SHOWN = 0                                                # first in To check (the dashboard, the page): it keeps activities out of the analytics
VERSION = 1
READS = frozenset({'figures', 'heights', 'start', 'body', 'sport'})
ANSWER_IDS = ('keep', 'elapsed', 'strava_climb', 'spike', 'crop', 'set_start', 'delete', 'undo')
WHAT = {'keep': 'Kept as recorded, though it looked wrong',
        'elapsed': 'The elapsed time as the moving time, because the moving time in the file was wrong',
        'strava_climb': 'The climb from Strava, because the climb from the file is not possible',
        'spike': 'A spike removed from the top figure, with the recording kept',
        'set_start': 'The correct start time, because the clock of the device was wrong'}
DONE = {'keep': 'The activity did not change. The speed and weather analytics count it again.',     # what the web page says once answered
        'elapsed': 'The elapsed time is now the moving time. Headwind keeps the moving time from the file.',
        'strava_climb': 'The climb is now from Strava. Headwind keeps the climb from the file.',
        'spike': 'Headwind removed the spike from the top figure. It keeps the recording.',
        'crop': 'The crop is complete. Headwind keeps the full recording. To undo the crop, go to Changes.',
        'set_start': 'The activity now has the correct start time. The track, laps and charts moved with it.',
        'delete': 'Headwind deleted the activity. You can get it back from Recently deleted for 30 days.',
        'undo': 'The values from the file are in use again.'}
# The selection bar's answers on a list filtered to this kind (services/activity_filters.ActivityFilters.answers): (id, label, confirm with
# {n} for how many are picked)
MANY = (('keep', "It's right", 'Mark {n} as correct? The speed and weather analytics will count them again.'),
        ('elapsed', 'Use the elapsed time', ('Use the elapsed time as the moving time of {n}? This changes only the activities that it corrects. '
                                             'Headwind keeps the moving time from the file.')),
        ('strava_climb', "Use Strava's climb", ('Use the climb from Strava on {n}? This changes only the activities that have one. Headwind '
                                                'keeps the climb from the file.')),
        ('spike', 'Leave out the spike', ('Remove the spike from the top speed or heart rate of {n}? This changes only the activities that have '
                                          'a spike. Headwind keeps the recording.')))
STREAM_KEY = 'altitudeFile'      # where the streams keep the altitude "Use Strava's climb" dropped as impossible, for its undo
DELETE_CONFIRM = ('Delete this activity? You can get it back from Recently deleted for 30 days. A sync does not bring it back.')


def count_text(n):
    """The dashboard's and To review's line for n activities waiting."""
    return (f"{n:,} activit{'y looks' if n == 1 else 'ies look'} wrong: for example a speed or a heart rate that is not possible, a very short "
            'recording, or a climb that does not agree with the distance. The speed and weather analytics do not count '
            f"{'it' if n == 1 else 'them'} until you answer.")


# ---------- working it out ----------

def note(db, act_id):
    """Check one activity against the limits (services/sanity.reasons) and write the verdict: its row and the mirror, flagReason. One kept as
    recorded stays kept (and the mirror says so); one fixed stays fixed unless it looks wrong again. Returns the reason text or None. Does not
    commit."""
    from services import checks, sanity
    r = db.execute(f'SELECT {sanity.COLS}, flagReason FROM Activity WHERE id=?', [act_id]).fetchone()
    if not r:
        return None
    try:
        check = checks.row(db, act_id, KIND)
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet: the mirror alone
        check = None
    if r['flagDismissed'] or (check and check['status'] == checks.KEPT):
        if not r['flagDismissed'] or r['flagReason'] is not None:
            db.execute('UPDATE Activity SET flagDismissed=1, flagReason=NULL WHERE id=?', [act_id])
        if check is not None and check['status'] != checks.KEPT:
            checks.set_status(db, act_id, KIND, checks.KEPT, 'keep')
        elif check is None:
            _write(db, act_id, checks.KEPT, None, r['sportType'], answer_id='keep')
        return None
    found = sanity.reasons(r)
    why = '; '.join(found) or None
    if why != r['flagReason']:
        db.execute('UPDATE Activity SET flagReason=? WHERE id=?', [why, act_id])
    if why:
        detail = {'reasons': found, 'groups': sanity.reason_groups(why)}
        if not (check and check['status'] == checks.OPEN and check['detail'] == detail and check['sport'] == r['sportType']):
            _write(db, act_id, checks.OPEN, detail, r['sportType'])
    elif check and check['status'] == checks.FIXED:
        pass                                           # put right by an answer, and still right
    elif not (check and check['status'] == checks.FINE and check['sport'] == r['sportType']):
        _write(db, act_id, checks.FINE, None, r['sportType'])
    return why


def _write(db, act_id, status, detail, sport, answer_id=None):
    from services import checks
    try:
        checks.save(db, act_id, KIND, status, detail, version=VERSION, sport=sport)
        if answer_id:
            checks.set_status(db, act_id, KIND, status, answer_id)
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet
        pass


def fill(db):
    """Every start, cheap when there's nothing to do: an activity with no row yet is checked (note), and one checked at another VERSION is
    checked again (a version bump: new limits; database step 49 marks every row so where the once-only check of every sport,
    Settings.sanityAllSportsDone, hadn't run). Saving one checks it, but a recording put back in place of another (a duplicate swapped, a
    start-up repair) or one saved by a path that doesn't comes without. Kept ones stay kept, as note keeps them. Commits. Returns
    [(id, name, sport, reason)] for the athletes' own (not friends') that a version bump flagged and weren't flagged before, newest first,
    for Settings → Status and logs."""
    from services.friend_rides import FRIEND_RIDERS_SQL
    try:
        rows = db.execute(f'''SELECT a.id, c.activityId IS NOT NULL AS had, a.riderId IN ({FRIEND_RIDERS_SQL}) AS friend
                              FROM Activity a LEFT JOIN ActivityCheck c ON c.activityId = a.id AND c.kind = '{KIND}'
                              WHERE c.activityId IS NULL OR c.version IS NOT ?''', [VERSION]).fetchall()
    except sqlite3.OperationalError:
        return []
    if not rows:
        return []
    was = {r[0] for r in db.execute('SELECT id FROM Activity WHERE flagReason IS NOT NULL')}
    for chunk in batches.of(rows):
        for r in chunk:
            note(db, r['id'])
            db.execute(f"UPDATE ActivityCheck SET version=? WHERE activityId=? AND kind='{KIND}'", [VERSION, r['id']])
        db.commit()
    bumped = {r['id'] for r in rows if r['had'] and not r['friend']}
    return [tuple(r) for r in db.execute('''SELECT id, name, sportType, flagReason FROM Activity WHERE flagReason IS NOT NULL
                                           AND COALESCE(flagDismissed, 0) = 0 ORDER BY startDateLocal DESC''') if r[0] in bumped and r[0] not in was]


def rerun(db, act_id, facets, columns=None):
    """Something wrote these facets (services/checks.changed): checked again."""
    note(db, act_id)


# ---------- the finding ----------

def _newest(db, act_id, answer_id=None):
    """The newest change of this kind not undone (of one answer, when given), as its ActivityChange row with before and after read, or None."""
    sql = '''SELECT * FROM ActivityChange WHERE activityId=? AND kind=? AND undoneAt IS NULL AND after IS NOT NULL'''
    args = [act_id, KIND]
    if answer_id:
        sql += ' AND answer=?'
        args.append(answer_id)
    try:
        r = db.execute(sql + ' ORDER BY id DESC LIMIT 1', args).fetchone()
    except sqlite3.OperationalError:
        return None
    if not r:
        return None
    out = dict(r)
    out['before'], out['after'] = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
    return out


def file_said(db, activity):
    """What the file said where an answer here put a figure right and it still stands, for the small lines under the activity page's figures:
    {'movingTime': the file's, 'totalElevationGain': the file's}, each only while the fix is what's saved."""
    out = {}
    for answer_id, col in (('elapsed', 'movingTime'), ('strava_climb', 'totalElevationGain')):
        ch = _newest(db, activity['id'], answer_id)
        if ch and col in ch['before'] and ch['after'].get(col) == activity[col]:
            out[col] = ch['before'][col]
    return out


def _fmt_secs(secs):
    secs = int(secs or 0)
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def spikes(db, act_id, a, groups):
    """Where the readings behind its top speed or top heart rate are (sanity.spikes), read from the streams only when one of those is among
    its reasons (`groups`); [] otherwise."""
    from services import sanity
    from services import streams as stream_store
    if not {'top', 'hr'} & set(groups or ()):
        return []
    return sanity.spikes(a, stream_store.load(db, act_id))


CROP_END_S, CROP_END_SHARE = 600, 0.25      # how near the start or the end the readings must be to offer cutting it off there


def to_crop(db, act_id, where):
    """The part to keep when the readings behind its top speed (`where`: spikes()) are real movement at the start or the end, and cutting that off
    puts the top speed right: {start_s, end_s, first_s, last_s (what goes from each end, 0 for none), words}, seconds into the recording; else
    None."""
    from services import crop, sanity
    from services import streams as stream_store
    runs = [r for s in where if s['kind'] == 'speed' and not s['fixable'] for r in s['runs']]
    if not runs:
        return None
    a = db.execute('SELECT * FROM Activity WHERE id=?', [act_id]).fetchone()
    streams = stream_store.load(db, act_id)
    t = (streams.get('time') or {}).get('data') or []
    if crop.why_not(a, streams) or runs[-1]['i1'] >= len(t):
        return None
    near = max(CROP_END_S, CROP_END_SHARE * (t[-1] - t[0]))
    lo, hi = 0, len(t) - 1
    for r in runs:
        head, tail = t[r['i1']] - t[0], t[-1] - t[r['i0']]
        if min(head, tail) > near:
            return None
        if head < tail:
            lo = max(lo, r['i1'] + 1)
        else:
            hi = min(hi, r['i0'] - 1)
    if hi <= lo or (t[hi] - t[lo]) * 2 < t[-1] - t[0]:
        return None
    try:
        new, _, off, end = crop.cut(a, streams, t[lo], t[hi])
    except crop.CantCrop:
        return None
    limit = sanity.top_limit(a['sportType'])
    if limit and float(new.get('maxSpeed', a['maxSpeed']) or 0) > limit:
        return None
    last = max(0, max(t[-1], float(a['elapsedTime'] or 0)) - end)
    words = ' and '.join(([f'the first {crop.clock(off)}'] if off else []) + ([f'the last {crop.clock(last)}'] if last else []))
    return {'start_s': t[lo], 'end_s': t[hi], 'first_s': off, 'last_s': last, 'words': words}


def _spike_label(found):
    from services import units
    tops = [(units.fmt_speed(s['top_after'], places=0) if s['kind'] == 'speed' else '%d bpm' % round(s['top_after']), s['kind'])
            for s in found]
    words = ', '.join(f"top {'speed' if k == 'speed' else 'heart rate'} {v}" for v, k in tops)
    return f"Leave out the spike{'s' if sum(max(len(s['runs']), 1) for s in found) > 1 else ''} ({words})"


def finding(db, act_id, rider_id, web=False, inputs=False):
    """"Looks wrong" as one of an activity's findings (the activity page's To check card, the phone API's findings): {kind: 'looks_wrong',
    waiting, can_revert, title, text, answers, looks_wrong: {reasons, groups, elapsed_s, strava_climb_m, future, early, blip, spikes, crop}}.
    `spikes`: where the readings behind a top speed or top heart rate are (sanity.spikes: kind, stream, runs [{i0, i1, t, d, n, peak, end, at}],
    fixable, top_after, text), each one's text also in `text`, after the reasons, for the apps. While it waits the answers are, where they fit:
    'elapsed' (the elapsed time as the moving time, when that cures it), 'strava_climb' (Strava's climb, from a Strava export), 'spike' (Leave
    out the spike, when one is: its label gives the figure it leaves), 'crop' (cut off the start or the end, when that is where it is: `crop`,
    to_crop's), 'set_start' (a start the device's clock got wrong: its input is {type:
    'datetime', label, value}, so it's listed only for an asker that can give one, `inputs`), 'keep' (it's right; not for a date that can't be:
    give it the real one) and, on the web page only, 'delete'. Once put right, 'undo' while the newest fix can be undone. None when there's
    nothing to ask or undo, or it isn't the rider's."""
    from services import checks, sanity, units
    from services.sports import is_ride
    a = db.execute(f'SELECT {sanity.COLS}, name, rawData, riderId, flagReason FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a:
        return None
    check = checks.row(db, act_id, KIND)
    noun = 'ride' if is_ride(a['sportType']) else 'activity'
    if check and check['status'] == checks.FIXED:
        ch = _newest(db, act_id)
        if not ch or not can_undo(db, act_id, ch):
            return None
        return {'kind': KIND, 'waiting': False, 'can_revert': True, 'title': f'This {noun} is now correct',
                'text': f"{ch['what']}. It looked wrong: {'; '.join((check['detail'] or {}).get('reasons') or []) or 'see its changes'}.",
                'answers': [{'id': 'undo', 'label': 'Use what the file said', 'confirm': None}],
                'looks_wrong': {'reasons': [], 'groups': [], 'elapsed_s': None, 'strava_climb_m': None, 'future': False, 'early': False,
                                'blip': False, 'spikes': [], 'crop': None}}
    if not check or check['status'] != checks.OPEN or not a['flagReason']:
        return None
    detail = check['detail'] or {}
    reasons = detail.get('reasons') or a['flagReason'].split('; ')
    future, early = bool(sanity.future_start(a)), bool(sanity.early_start(a))
    elapsed = sanity.elapsed_fix(a)
    sc = sanity.strava_climb(a)
    sc = sc if sc is not None and abs(sc - float(a['totalElevationGain'] or 0)) > 1 else None
    blip = bool(is_ride(a['sportType']) and a['distance'] is not None and 0 < a['distance'] < sanity.MIN_DIST_M) or \
        sanity.EMPTY in a['flagReason'] or sanity.NOTHING in a['flagReason']
    groups = detail.get('groups') or sanity.reason_groups(a['flagReason'])
    where = spikes(db, act_id, a, groups)
    fixable = [s for s in where if s['fixable'] and s['top_after']]
    answers = []
    if elapsed:
        answers.append({'id': 'elapsed', 'label': f'Use the elapsed time ({_fmt_secs(elapsed)})', 'confirm': None})
    if sc is not None:
        answers.append({'id': 'strava_climb', 'label': f"Use Strava's climb ({units.fmt_elev(sc)})", 'confirm': None})
    if fixable:
        answers.append({'id': 'spike', 'label': _spike_label(fixable), 'confirm': None})
    cut = to_crop(db, act_id, where)
    if cut:
        answers.append({'id': 'crop', 'label': f"Crop off {cut['words']}", 'confirm': None})
    if (future or early) and inputs:
        answers.append({'id': 'set_start', 'label': 'Set the date', 'confirm': None,
                        'input': {'type': 'datetime', 'label': 'What was the correct start time?', 'value': None}})
    if not (future or early):
        answers.append({'id': 'keep', 'label': "It's right, keep it", 'confirm': None})
    if web:
        answers.append({'id': 'delete', 'label': f'Delete the {noun}', 'confirm': DELETE_CONFIRM})
    text = '. '.join(r[:1].upper() + r[1:] for r in reasons) + '.'
    text += ''.join(' ' + s['text'] for s in where if s.get('text'))
    if cut:
        text += (' The problem is '
                 f"{'at the start and the end' if cut['first_s'] and cut['last_s'] else 'at the start' if cut['first_s'] else 'at the end'}, "
                 f"thus you can crop {cut['words']}. Headwind keeps the full recording.")
    text += ' The speed and weather analytics do not count it until you answer.'
    if future:
        text += ' Your friends cannot see it until you correct its date.'
    return {'kind': KIND, 'waiting': True, 'can_revert': False, 'title': f'This {noun} looks wrong', 'text': text, 'answers': answers,
            'looks_wrong': {'reasons': reasons, 'groups': groups, 'elapsed_s': elapsed, 'strava_climb_m': sc, 'future': future, 'early': early,
                            'blip': blip, 'spikes': where, 'crop': cut}}


# ---------- answers ----------

def _settle(db, act_id, answer_id, detail=None):
    """After a fix: checked again, then fixed with the answer when nothing is left wrong (else still open, with fewer reasons). A fixed one
    keeps `detail`, the reasons it was found with, for its finding to say what was put right. Does not commit."""
    from services import checks
    if note(db, act_id) is None:
        r = checks.row(db, act_id, KIND)
        if r and r['status'] in (checks.FINE, checks.FIXED):
            checks.set_status(db, act_id, KIND, checks.FIXED, answer_id)
            if detail and not r['detail']:
                checks.save_detail(db, act_id, KIND, detail)


def keep(db, act_id):
    """"It's right": kept as recorded, for good, and counted in the analytics again; the reasons it had stay in its row. Does not commit."""
    from services import checks
    r = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    if not r:
        return
    db.execute('UPDATE Activity SET flagDismissed=1, flagReason=NULL WHERE id=?', [act_id])
    if checks.row(db, act_id, KIND):
        checks.set_status(db, act_id, KIND, checks.KEPT, 'keep')
    else:
        _write(db, act_id, checks.KEPT, None, r['sportType'], answer_id='keep')
    checks.record(db, act_id, KIND, WHAT['keep'], 'keep')


def use_elapsed(db, act_id, detail=None):
    """"Use the elapsed time" (sanity.elapsed_fix): its history entry, and the checks that read the figures look again (an uplift day takes it
    as its recorded moving time). False when it isn't offered. Does not commit."""
    from services import checks, sanity
    got = sanity.use_elapsed_time(db, act_id)
    if not got:
        return False
    before, after = got
    checks.record(db, act_id, KIND, WHAT['elapsed'], 'elapsed', before=before, after=after)
    checks.changed(db, act_id, {'figures'}, columns=tuple(after))
    _settle(db, act_id, 'elapsed', detail)
    return True


def use_strava_climb(db, act_id, detail=None):
    """"Use Strava's climb" (sanity.use_strava_climb): its history entry, the altitude it dropped kept in the streams for the undo, and its
    best and segment efforts worked out again. False when there's no Strava figure. Does not commit."""
    from services import checks, sanity
    got = sanity.use_strava_climb(db, act_id, keep_as=STREAM_KEY)
    if not got:
        return False
    before, after, dropped = got
    checks.record(db, act_id, KIND, WHAT['strava_climb'], 'strava_climb', before=before, after=after,
                  stream_key=STREAM_KEY if dropped else None)
    checks.changed(db, act_id, {'heights'}, derived=True, columns=tuple(after))
    _settle(db, act_id, 'strava_climb', detail)
    return True


def leave_out(db, act_id, detail=None):
    """"Leave out the spike" (sanity.leave_out_spikes): its history entry, with the streams keeping the recording, and the checks that read
    the track and the figures look again (an uplift day reads the speed stream). False when there's no spike to leave out. Does not commit."""
    from services import checks, sanity
    got = sanity.leave_out_spikes(db, act_id)
    if not got:
        return False
    before, after, kept = got
    checks.record(db, act_id, KIND, WHAT['spike'], 'spike', before=before, after=after, stream_key=','.join(kept) or None)
    checks.changed(db, act_id, _spike_facets(after, kept), columns=tuple(after))
    _settle(db, act_id, 'spike', detail)
    return True


def crop_off(db, act_id, detail=None):
    """"Crop off the last ...": the part to_crop finds cut off (services/crop.apply, whose history entry it is). False when there's none. Does not
    commit."""
    from services import crop, sanity
    a = db.execute(f'SELECT {sanity.COLS}, flagReason FROM Activity WHERE id=?', [act_id]).fetchone()
    cut = to_crop(db, act_id, spikes(db, act_id, a, sanity.reason_groups(a['flagReason'])))
    if not cut:
        return False
    crop.apply(db, act_id, cut['start_s'], cut['end_s'])
    _settle(db, act_id, 'crop', detail)
    return True


def _spike_facets(cols, kept):
    return ({'figures'} if 'maxSpeed' in cols else set()) | ({'body'} if 'maxHeartrate' in cols else set()) | ({'track'} if kept else set())


def set_start(db, act_id, local, detail=None):
    """"Set the date" (sanity.set_start): its history entry, written once it has moved and before a copy that had the right date takes its
    place. Returns the id it is kept under (another, when it turned out to be a copy of one). Raises ValueError with the reason a date is
    refused. Does not commit."""
    from services import checks, sanity

    def moved(before, after):
        checks.record(db, act_id, KIND, WHAT['set_start'], 'set_start', before=before, after=after)

    err = sanity.set_start(db, act_id, local, on_moved=moved)
    if err:
        raise ValueError(err)
    parked = db.execute("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='parked'", [act_id]).fetchone()
    if parked:                                          # set aside behind the copy that had it right: answered, with it
        checks.set_status(db, act_id, KIND, checks.FIXED, 'set_start')
        return parked['primaryId']
    _settle(db, act_id, 'set_start', detail)
    return act_id


def delete(db, act_id):
    """"Delete": into Recently deleted, as from its page. Does not commit."""
    from services import duplicates
    duplicates.delete_activity(db, act_id, how='check')


def answer(db, act_id, rider_id, answer_id, given=None):
    """'keep', 'elapsed', 'strava_climb', 'spike', 'crop', 'set_start' (given: the local start, 'YYYY-MM-DDTHH:MM') and 'delete' while it looks wrong; 'undo'
    takes the newest fix back. Returns the id the activity is kept under (set_start may find it a copy of another), None once deleted.
    Commits."""
    from services import checks, friend_rides, sanity
    from services.checks import NotWaiting
    a = db.execute(f'SELECT {sanity.COLS}, rawData, flagReason FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a or friend_rides.friend_of(db, act_id):
        raise NotWaiting('You can only answer for your own activities')
    if answer_id == 'undo':
        ch = _newest(db, act_id)
        if not ch or not can_undo(db, act_id, ch):
            raise NotWaiting('There is no fix to undo')
        _undo(db, act_id, ch)
        db.commit()
        return act_id
    check = checks.row(db, act_id, KIND)
    if not a['flagReason'] or not check or check['status'] != checks.OPEN:
        raise NotWaiting('This activity does not look wrong' if not a['flagDismissed'] else 'This activity already has its recorded values')
    kept = act_id
    if answer_id == 'keep':
        if sanity.future_start(a) or sanity.early_start(a):
            raise NotWaiting('Its date is not possible: enter the correct date')
        keep(db, act_id)
    elif answer_id == 'elapsed':
        if not use_elapsed(db, act_id, check['detail']):
            raise NotWaiting('The elapsed time does not correct this activity')
    elif answer_id == 'strava_climb':
        if sanity.strava_climb(a) is None or not use_strava_climb(db, act_id, check['detail']):
            raise NotWaiting('There is no climb from Strava for this activity')
    elif answer_id == 'spike':
        if not leave_out(db, act_id, check['detail']):
            raise NotWaiting('This activity has no spike to remove')
    elif answer_id == 'crop':
        if not crop_off(db, act_id, check['detail']):
            raise NotWaiting('The part that looks wrong is not at the start or the end of this activity')
    elif answer_id == 'set_start':
        if not (sanity.future_start(a) or sanity.early_start(a)):
            raise NotWaiting('Its date looks correct')
        if not isinstance(given, str) or not given.strip():
            raise ValueError('Enter the date and time when it started.')
        kept = set_start(db, act_id, given, check['detail'])
    else:
        delete(db, act_id)
        kept = None
    db.commit()
    return kept


def can_undo(db, act_id, change):
    """A fix can be undone while what it wrote is still what's saved (an uplift day counted since moves the moving time on, a re-import may
    replace the climb), a start only while no copy is set aside behind it on its new date, and a spike left out only while the streams still
    keep the recording (a re-import brings new ones)."""
    after = change['after'] if isinstance(change['after'], dict) else json.loads(change['after'] or '{}') or {}
    if not after or change['answer'] not in ('elapsed', 'strava_climb', 'spike', 'set_start'):
        return False
    r = db.execute(f"SELECT {', '.join(after)} FROM Activity WHERE id=?", [act_id]).fetchone()
    if not r or any(r[c] != v for c, v in after.items() if c in ('movingTime', 'totalElevationGain', 'startDateLocal', 'maxSpeed', 'maxHeartrate')):
        return False
    if change['answer'] == 'spike' and change['streamKey']:
        from services import streams as stream_store
        streams = stream_store.load(db, act_id)
        return all(k in streams for k in change['streamKey'].split(','))
    if change['answer'] == 'set_start':
        return not db.execute("SELECT 1 FROM ActivityDuplicate WHERE primaryId=? AND status='parked'", [act_id]).fetchone()
    return True


def _undo(db, act_id, change):
    """Put back what the file said, mark the change undone, and check it again: it looks wrong again, so it's asked again. Does not commit."""
    from services import checks, sanity
    from services import streams as stream_store
    before = change['before']
    if change['answer'] == 'set_start':
        sanity.move_start(db, act_id, before)
        facets = {'start'}
    elif change['answer'] == 'strava_climb':
        db.execute("UPDATE Activity SET totalElevationGain=?, updatedAt=datetime('now') WHERE id=?", [before['totalElevationGain'], act_id])
        if change['streamKey']:
            streams = stream_store.load(db, act_id)
            if streams.get(change['streamKey']):
                streams['altitude'] = streams.pop(change['streamKey'])
                stream_store.save(db, act_id, streams)
        facets = {'heights'}
    elif change['answer'] == 'spike':
        kept = change['streamKey'].split(',') if change['streamKey'] else []
        sanity.put_back_spikes(db, act_id, before, kept)
        facets = _spike_facets(before, kept)
    else:
        db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in before)}, updatedAt=datetime('now') WHERE id=?", [*before.values(), act_id])
        facets = {'figures'}
    db.execute("UPDATE ActivityChange SET undoneAt=datetime('now') WHERE id=?", [change['id']])
    checks.save(db, act_id, KIND, checks.FINE, None, version=VERSION,
                sport=db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()[0])
    spike = change['answer'] == 'spike'                   # nothing derived reads a top speed or heart rate: no efforts to work out again
    checks.changed(db, act_id, facets, derived=facets != {'start'} and not spike,
                   columns=tuple(before) if facets == {'figures'} or spike else None)


def undo(db, act_id, rider_id, change):
    """The Changes card's Undo (services/checks.undo, which has checked no later change is in the way): `change` is its history entry.
    Commits."""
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


# ---------- the move from flagReason, flagDismissed and rawData ----------

def migrate(db):
    """The answers on Activity onto ActivityCheck and ActivityChange: flagDismissed is kept (with its answer in the history), a flagReason not
    dismissed is open with its reasons and groups, and every other activity is fine; the file's moving time (rawData.fileMoving, "Use the
    elapsed time") and start (fileStart, "Set the date") become history entries that undo to them, the activity fixed by them unless it's open
    or kept, and leave rawData. rawData.fileClimb stays: an import's own Strava climb writes it too (step 5's). Does not commit. Returns how
    many rows were written."""
    from services import checks, sanity
    checks.ensure_schema(db)
    cols = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    if 'flagReason' not in cols:
        return 0
    n = db.execute(f'''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, answer, version, sport, checkedAt, answeredAt)
                       SELECT id, '{KIND}', CASE WHEN COALESCE(flagDismissed, 0) = 1 THEN 'kept' ELSE 'fine' END,
                              CASE WHEN COALESCE(flagDismissed, 0) = 1 THEN 'keep' END, {VERSION}, sportType, datetime('now'),
                              CASE WHEN COALESCE(flagDismissed, 0) = 1 THEN COALESCE(updatedAt, datetime('now')) END
                       FROM Activity WHERE COALESCE(flagDismissed, 0) = 1 OR flagReason IS NULL''').rowcount
    for r in db.execute("SELECT id, updatedAt FROM Activity WHERE COALESCE(flagDismissed, 0) = 1").fetchall():
        checks.record(db, r['id'], KIND, WHAT['keep'], 'keep', at=r['updatedAt'])
    for r in db.execute('SELECT id, sportType, flagReason FROM Activity WHERE flagReason IS NOT NULL AND COALESCE(flagDismissed, 0) = 0').fetchall():
        detail = {'reasons': r['flagReason'].split('; '), 'groups': sanity.reason_groups(r['flagReason'])}
        db.execute('''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, detail, version, sport, checkedAt)
                      VALUES (?, ?, 'open', ?, ?, ?, datetime('now'))''', [r['id'], KIND, json.dumps(detail), VERSION, r['sportType']])
        n += 1
    rows = db.execute('''SELECT id, distance, movingTime, elapsedTime, startDate, startDateLocal, timezone, updatedAt,
                                json_extract(rawData, '$.fileMoving') AS fileMoving, json_extract(rawData, '$.fileStart') AS fileStart
                         FROM Activity WHERE json_valid(rawData) AND (json_extract(rawData, '$.fileMoving') IS NOT NULL
                                                                     OR json_extract(rawData, '$.fileStart') IS NOT NULL)''').fetchall()
    for r in rows:
        answer_id = None
        if r['fileStart'] is not None:
            checks.record(db, r['id'], KIND, WHAT['set_start'], 'set_start', before={'startDateLocal': r['fileStart']},
                          after={'startDateLocal': r['startDateLocal'], 'startDate': r['startDate'], 'timezone': r['timezone']}, at=r['updatedAt'])
            answer_id = 'set_start'
        if r['fileMoving'] is not None and r['elapsedTime']:
            dist, file_moving, secs = float(r['distance'] or 0), float(r['fileMoving']), int(r['elapsedTime'])
            checks.record(db, r['id'], KIND, WHAT['elapsed'], 'elapsed',
                          before={'movingTime': r['fileMoving'], 'averageSpeed': round(dist / file_moving, 4) if file_moving > 0 else None},
                          after={'movingTime': secs, 'averageSpeed': round(dist / secs, 4)}, at=r['updatedAt'])
            answer_id = 'elapsed'
        if answer_id:
            db.execute(f"""UPDATE ActivityCheck SET status='fixed', answer=?, answeredAt=? WHERE activityId=? AND kind='{KIND}' AND status='fine'""",
                       [answer_id, r['updatedAt'], r['id']])
        db.execute("UPDATE Activity SET rawData=json_remove(rawData, '$.fileMoving', '$.fileStart') WHERE id=?", [r['id']])
    return n
