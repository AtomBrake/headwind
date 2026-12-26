"""The sport as one kind of check: whether an activity's sport is the right one, the athlete's answer, its undo and its history
(services/checks), and the move of the old questions' answers onto ActivityCheck (migrate, database step 48).

One question, "what sport was this?", with up to four sources of evidence, each kept in the row's detail as it was found:
- 'pace': an upload whose file can't be trusted about its sport (Strava's "Biking" in every TCX, a GPX that names none) moved like a run or a
  walk (services/parser.on_foot; services/sport_guess.note writes it here). It stands while the activity keeps the sport it was saved with.
- 'power': the power at the pedals was too little for the ride's speed and climb, so a motor helped (services/ebike_guess). It stands while
  the activity keeps the sport it had then.
- 'garmin': the type Garmin lists for a Garmin activity gives another sport (services/sport_fix: the check with Garmin, and from_seen at every
  start from the type the sync last read). It stands while the sport differs from Garmin's.
- 'other': the recording set aside behind it (services/duplicates) says another sport (services/merged_sport.conflicts). Worked out again
  whenever this kind is refreshed, as copies are set aside, swapped and thrown away on many paths.
They are one question because every answer to one is an answer to all: whichever sport the athlete picks, from a button here or by hand on the
type card, the selection bar's Type… or the phone, settles the sport. So a Garmin ride whose Strava copy says "E-Bike Ride" and whose Garmin type
is e_bike_ride is asked once, with one button; sources that disagree give a button each.

Its statuses: open (a source says another sport), fine (none does any more), fixed (a sport picked: answer 'use' or a source's id from a
button, 'set' by hand) and kept ('keep': the sport it has is right). An answered row keeps the evidence it was answered with, so Undo can ask
again. It is never worked out for a friend's activity, which only they can change.

Nothing reads the track here, so READS is the sport alone: a change of sport (changed()) refreshes the row. The row is also refreshed, cheaply,
when its counts, its list or its page are read (refresh), since the copies set aside change without telling anyone."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)

KIND = 'sport'
LIST_LABEL = 'The sport is possibly wrong'                    # the activity lists' choice (services/activity_filters.CHECK)
SHOWN = 10                                               # after "looks wrong", before the climb and the uplift day: a sport answered may settle those
VERSION = 1
READS = frozenset({'sport'})
WRITES = frozenset({'sport'})
SOURCES = ('garmin', 'other', 'power', 'pace')           # the order the evidence is given in, the first the one suggested first
# Why it's asked, a choice inside check=sport (services/activity_filters.WHY): the source of the evidence
WHY = (('pace', 'Its pace'), ('power', 'Its power'), ('garmin', "Garmin's type"), ('other', 'The other recording'))
ANSWER_IDS = ('use', 'pace', 'power', 'garmin', 'other', 'keep', 'undo')
WHAT = {'use': 'The suggested sport, and not the saved sport',
        'pace': 'The sport that agrees with the pace, and not the sport from the file',
        'power': 'The sport that agrees with the power, and not the saved sport',
        'garmin': 'The sport from Garmin, and not the saved sport',
        'other': 'The sport of the other recording, and not of this one',
        'set': 'The sport that you selected',
        'keep': 'The sport did not change, but Headwind suggested a different one'}
DONE = {'use': 'The sport is now different. The calories, segment times and gear agree with the new sport.',    # what the web page says once answered
        'pace': 'The sport is now different. The calories, segment times and gear agree with the new sport.',
        'power': 'The sport is now different. The calories, segment times and gear agree with the new sport.',
        'garmin': 'The sport is now different. The calories, segment times and gear agree with the new sport.',
        'other': 'The sport is now different. The calories, segment times and gear agree with the new sport.',
        'keep': 'The sport did not change. Headwind will not ask again.',
        'undo': 'The activity has its old sport again.'}
ANCHOR = {'use': '#typeCard', 'pace': '#typeCard', 'power': '#typeCard', 'garmin': '#typeCard', 'other': '#typeCard'}
# The selection bar's answers on a list filtered to this kind (services/activity_filters.ActivityFilters.answers): (id, label, confirm)
MANY = (('use', 'Use the sport suggested', 'Change {n} to the sport that Headwind suggests for each? If the sources do not agree, Headwind does '
                                           'not change the activity, and you must select the sport. The calories, segment times and gear will '
                                           'agree with the new sport.'),
        ('keep', 'Keep the sport they have', 'Keep the sport of {n}? Headwind will not ask again.'))
_SNAPSHOT = ('sportType', 'bikeId', 'kitId', 'calories', 'caloriesRaw', 'name')     # what a change of sport writes, and its undo puts back


def count_text(n):
    """The dashboard's and To review's line for n activities waiting."""
    return (f"{n:,} activit{'y' if n == 1 else 'ies'} possibly {'has' if n == 1 else 'have'} the wrong sport. The pace, the power, the type in Garmin "
            'or a different recording does not agree with it. The sport decides the totals, segments and gear that an activity counts for.')


# ---------- the evidence ----------

def _says(row):
    return list(((row or {}).get('detail') or {}).get('says') or [])


def _same(a, b):
    """One sport under two names (Strava's "Trail Run" and TrailRun, Stand Up Paddling and StandUpPaddle): nothing to ask."""
    from services.sports import canonical, from_type
    a, b = canonical(a or ''), canonical(b or '')
    return a == b or from_type(a) == b or a == from_type(b)


def _stands(entry, sport_now):
    """Whether evidence found before still stands against the sport saved now: the pace's and the power's while it keeps the sport it had
    then, Garmin's while it differs. The other recording's is worked out again each time, not kept."""
    if entry.get('by') in ('pace', 'power'):
        return sport_now == entry.get('saved') and not _same(sport_now, entry.get('sport'))
    if entry.get('by') == 'garmin':
        return not _same(sport_now, entry.get('sport'))
    return False


def _others(db, rider_id=None, act_ids=None):
    """{activity id: [the other recordings' evidence]} from the copies set aside that say another sport (merged_sport.conflicts)."""
    from services import merged_sport
    try:
        if act_ids is None:
            found = merged_sport.conflicts(db, rider_id)
        else:
            found = [c for a in dict.fromkeys(act_ids) for c in merged_sport.conflicts(db, primary_id=a)]
    except sqlite3.OperationalError:                   # a bare database with no duplicate tables yet
        return {}
    out = {}
    for c in found:
        out.setdefault(c['id'], []).append({'by': 'other', 'sport': c['other'], 'dupId': c['dupId'], 'who': c['otherBy'], 'keptBy': c['keptBy']})
    return out


def _verdict(row, sport_now, others):
    """(status, detail) for an activity: open with the evidence that stands, else fine."""
    says = [e for e in _says(row) if e.get('by') != 'other' and _stands(e, sport_now)] + list(others or [])
    return ('open', {'says': says}) if says else ('fine', None)


def _refresh_one(db, act_id, sport_now, row, others, says=None):
    """Write the verdict when it differs from the row (one answered is left as it is). says: the evidence kept, in place of the row's (a
    source's new evidence). Does not commit. True when it wrote."""
    from services import checks
    if row and row['status'] not in ('open', 'fine'):
        return False
    status, detail = _verdict({'detail': {'says': says}} if says is not None else row, sport_now, others)
    if row is None and status == 'fine':
        return False
    if row and row['status'] == status and (row['detail'] or None) == detail and row['sport'] == sport_now and row['version'] == VERSION:
        return False
    checks.save(db, act_id, KIND, status, detail, version=VERSION, sport=sport_now)
    return True


def refresh(db, rider_id=None, act_ids=None, commit=True):
    """Bring the rows up to date with the copies set aside and the sport saved now: an activity with a copy that says another sport is asked,
    one whose evidence no longer stands is fine. The rider's (or everyone's but friends'), or only `act_ids`. Answered rows are left alone.
    Cheap: what the dashboard counted on every load before. Commits when it wrote, unless `commit` is False. Returns how many it wrote."""
    from services import checks
    from services.friend_rides import FRIEND_RIDERS_SQL
    others = _others(db, rider_id, act_ids)
    where, args = [f"c.kind = '{KIND}'", "c.status IN ('open', 'fine')"], []
    if rider_id is not None:
        where.append('a.riderId = ?'); args.append(rider_id)
    if act_ids is not None:
        ids = list(dict.fromkeys(act_ids))
        where.append(f"c.activityId IN ({','.join('?' * len(ids))})"); args += ids
    try:
        rows = {r['activityId']: r for r in db.execute(f'''SELECT c.activityId, a.sportType FROM ActivityCheck c JOIN Activity a ON a.id = c.activityId
                                                            WHERE {' AND '.join(where)}''', args)}
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet
        return 0
    todo = set(rows) | set(others)
    if not todo:
        return 0
    sports = {a: rows[a]['sportType'] for a in rows}
    missing = [a for a in todo if a not in sports]
    for i in range(0, len(missing), 500):
        chunk = missing[i:i + 500]
        sports.update({r[0]: r[1] for r in db.execute(f'''SELECT id, sportType FROM Activity WHERE id IN ({','.join('?' * len(chunk))})
                                                          AND riderId NOT IN ({FRIEND_RIDERS_SQL})''', chunk)})
    n = 0
    for act_id in todo:
        if act_id in sports:
            n += _refresh_one(db, act_id, sports[act_id], checks.row(db, act_id, KIND), others.get(act_id))
    if n and commit:
        db.commit()
    return n


def fill(db):
    """Every start, after the Garmin types are proposed (sport_fix.from_seen): every rider's rows refreshed. Does not commit."""
    return refresh(db, commit=False)


def rerun(db, act_id, facets, columns=None):
    """Something wrote the sport (services/checks.changed): the row refreshed against it. Does not commit."""
    refresh(db, act_ids=[act_id], commit=False)


def answered(db):
    """The ids of the activities whose sport has been answered, never to be asked about again (services/sport_fix._propose)."""
    try:
        return {r[0] for r in db.execute(f"SELECT activityId FROM ActivityCheck WHERE kind='{KIND}' AND status IN ('fixed', 'kept', 'auto')")}
    except sqlite3.OperationalError:
        return set()


def _add(db, act_id, entry):
    """One source's evidence for an activity: it replaces that source's before, and the row is worked out again. Not once the sport is
    answered, nor for a friend's activity. Does not commit. True when it asks."""
    from services import checks
    from services.friend_rides import FRIEND_RIDERS_SQL
    a = db.execute(f'SELECT sportType FROM Activity WHERE id=? AND riderId NOT IN ({FRIEND_RIDERS_SQL})', [act_id]).fetchone()
    if not a:
        return False
    row = checks.row(db, act_id, KIND)
    if row and row['status'] not in ('open', 'fine'):
        return False
    says = [e for e in _says(row) if e.get('by') != entry['by']] + [entry]
    _refresh_one(db, act_id, a['sportType'], row, _others(db, act_ids=[act_id]).get(act_id), says=says)
    r = checks.row(db, act_id, KIND)
    return bool(r) and r['status'] == 'open' and any(e.get('by') == entry['by'] for e in _says(r))


def note_pace(db, act_id, guess, file_sport):
    """An upload whose file can't be trusted moved like a run or a walk (services/sport_guess.note): ask, while it keeps the sport it was
    saved with. Does not commit. True when it asks."""
    a = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a or _same(a['sportType'], guess):
        return False
    return _add(db, act_id, {'by': 'pace', 'sport': guess, 'file': file_sport, 'saved': a['sportType']})


def note_power(db, act_id, guess, share):
    """The rider's power was only this `share` of what the ride took (services/ebike_guess): ask, while it keeps the sport it has now. Does
    not commit. True when it asks."""
    a = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a or _same(a['sportType'], guess):
        return False
    return _add(db, act_id, {'by': 'power', 'sport': guess, 'share': share, 'saved': a['sportType']})


def note_garmin(db, act_id, sport, type_key):
    """Garmin's type gives this activity another sport (services/sport_fix._propose). Does not commit. True when it asks."""
    a = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    if not a or _same(a['sportType'], sport):
        return False
    return _add(db, act_id, {'by': 'garmin', 'sport': sport, 'typeKey': type_key, 'saved': a['sportType']})


def drop(db, source, act_id=None, rider_id=None):
    """A source's evidence goes (Garmin's, before a new check with Garmin lists it again; or one activity's, once Garmin's type gives the sport
    it has), from rows not yet answered, which are worked out again. Does not commit. Returns how many rows lost it."""
    from services import checks
    where, args = [f"c.kind = '{KIND}'", "c.status IN ('open', 'fine')", 'c.detail IS NOT NULL'], []
    if act_id is not None:
        where.append('c.activityId = ?'); args.append(act_id)
    if rider_id is not None:
        where.append('a.riderId = ?'); args.append(rider_id)
    try:
        rows = db.execute(f'''SELECT c.activityId, a.sportType FROM ActivityCheck c JOIN Activity a ON a.id = c.activityId
                              WHERE {' AND '.join(where)}''', args).fetchall()
    except sqlite3.OperationalError:
        return 0
    n = 0
    for r in rows:
        row = checks.row(db, r['activityId'], KIND)
        says = _says(row)
        if not any(e.get('by') == source for e in says):
            continue
        _refresh_one(db, r['activityId'], r['sportType'], row, _others(db, act_ids=[r['activityId']]).get(r['activityId']),
                     says=[e for e in says if e.get('by') != source])
        n += 1
    return n


def asking(db, act_id, source=None):
    """The evidence an activity is asked about now (of one source, when given), or None: the upload's reply says what the pace said
    (routes/import_rides)."""
    from services import checks
    try:
        row = checks.row(db, act_id, KIND)
    except sqlite3.OperationalError:
        return None
    if not row or row['status'] != 'open':
        return None
    says = [e for e in _says(row) if source is None or e.get('by') == source]
    return says[0] if says else None


def waiting(db, rider_id, source=None):
    """The rider's activities asked about now, newest first: [{activityId, name, startDateLocal, distance, sportType, says, parked}], of one
    source when given (the Garmin page's count, the tests)."""
    try:
        rows = db.execute(f'''SELECT c.activityId, c.detail, a.name, a.startDateLocal, a.distance, a.sportType,
                                     (SELECT COUNT(*) FROM ActivityDuplicate d WHERE d.primaryId = a.id AND d.status = 'parked') AS parked
                              FROM ActivityCheck c JOIN Activity a ON a.id = c.activityId
                              WHERE c.kind = '{KIND}' AND c.status = 'open' AND a.riderId = ? ORDER BY a.startDateLocal DESC''', [rider_id]).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for r in rows:
        says = [e for e in (json.loads(r['detail'] or '{}') or {}).get('says') or [] if source is None or e.get('by') == source]
        if says:
            out.append({**dict(r), 'detail': None, 'says': says})
    return out


# ---------- the finding ----------

def _suggested(says):
    """The sports the evidence suggests, each once, in SOURCES order: [(sport, [the evidence for it])]."""
    out = {}
    for e in sorted(says, key=lambda e: SOURCES.index(e['by']) if e.get('by') in SOURCES else 9):
        key = next((s for s in out if _same(s, e['sport'])), e['sport'])
        out.setdefault(key, []).append(e)
    return list(out.items())


def _a(word):
    return ('an ' if word[:1].lower() in 'aeiou' else 'a ') + word


def _why(e, saved):
    """One source's evidence in words."""
    from services.sports import label
    if e['by'] == 'pace':
        file_said = f'says "{e["file"]}"' if e.get('file') else 'does not name a sport'
        strava = ', which Strava writes for every sport' if e.get('file') == 'Biking' else ''
        return (f'It was saved as {_a(label(saved).lower())} because the file {file_said}{strava}. But its pace is that of '
                f"{'a walker' if e['sport'] == 'Walk' else 'a runner'}.")
    if e['by'] == 'power':
        return (f"The power at the pedals was approximately {round(e['share'] * 100)}% of the power that this speed and climb need. Thus a motor "
                'possibly helped.')
    if e['by'] == 'garmin':
        kind = str(e.get('typeKey') or '').replace('_v2', '').replace('_', ' ')
        return f'In Garmin, it is {kind}' + (f" ({label(e['sport'])})." if kind.lower() != label(e['sport']).lower() else '.')
    who = e.get('who') or 'The other recording'
    return f"{who[:1].upper() + who[1:]} recorded it as {label(e['sport'])}, and {e.get('keptBy') or 'this recording'} as {label(saved)}."


def _whys(entries, saved):
    """The evidence in words, copies that say the same sport against the same kept recording in one sentence."""
    out, others = [], {}
    for e in entries:
        if e['by'] == 'other':
            key = (e['sport'], e.get('keptBy') or 'this recording')
            if key not in others:
                others[key] = []
                out.append(key)
            who = e.get('who') or 'the other recording'
            if who not in others[key]:
                others[key].append(who)
        else:
            out.append(_why(e, saved))
    words = []
    for w in out:
        if isinstance(w, tuple):
            names = others[w]
            who = ' and '.join([', '.join(names[:-1]), names[-1]]) if len(names) > 1 else names[0]
            words.append(_why({'by': 'other', 'sport': w[0], 'who': who, 'keptBy': w[1]}, saved))
        else:
            words.append(w)
    return ' '.join(words)


def _sources(entries):
    names = {'pace': 'its pace', 'power': 'its power', 'garmin': "Garmin's type", 'other': 'the other recording'}
    got = list(dict.fromkeys(names.get(e['by'], 'a check') for e in entries))
    return ' and '.join(got)


def finding(db, act_id, rider_id, web=False, inputs=False):
    """The sport as one of an activity's findings (the activity page's To check card, the phone API's findings): {kind: 'sport', waiting,
    can_revert, title, text, answers, sport: {saved, says: [{by, sport, ...}], suggested: [sports]}}. While it waits the answers are one
    'Use <sport>' for each sport suggested (id 'use' when the sources agree, else each source's id: 'garmin', 'other', 'power', 'pace'), then 'keep'.
    Once a suggested sport is used, 'undo' while it still has it. None when there's nothing to ask or undo, or it isn't the rider's."""
    from services import checks, sport_fix
    from services.sports import label
    a = db.execute('SELECT id, sportType FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a:
        return None
    refresh(db, act_ids=[act_id])
    check = checks.row(db, act_id, KIND)
    if not check:
        return None
    saved = a['sportType']
    if check['status'] == checks.FIXED and check['answer'] in ('use', 'pace', 'power', 'garmin', 'other'):
        ch = _newest(db, act_id)
        if not ch or ch['answer'] == 'set' or not can_undo(db, act_id, ch):
            return None
        was = ch['before'].get('sportType')
        return {'kind': KIND, 'waiting': False, 'can_revert': True, 'title': f'Changed to {label(saved)}',
                'text': f"{ch['what']}: it was {label(was)}.",
                'answers': [{'id': 'undo', 'label': f'Back to {label(was)}', 'confirm': None}],
                'sport': {'saved': saved, 'says': [], 'suggested': []}}
    if check['status'] != checks.OPEN:
        return None
    says = _says(check)
    if not says:
        return None
    suggested = _suggested(says)
    parked = db.execute("SELECT COUNT(*) FROM ActivityDuplicate WHERE primaryId=? AND status='parked'", [act_id]).fetchone()[0]
    answers = []
    for sport, entries in suggested:
        lost = parked and not any(e['by'] == 'other' for e in entries) and _family_changes(saved, sport)
        answers.append({'id': 'use' if len(suggested) == 1 else entries[0]['by'], 'label': f'Use {label(sport)}',
                        'confirm': (f'Change it to {label(sport)}? The other recording set aside under it says {label(saved)}, thus Headwind '
                                    'deletes that recording when you change the sport.') if lost else None})
    answers.append({'id': 'keep', 'label': f'{label(saved)} is right', 'confirm': None})
    if len(suggested) == 1:
        sport = suggested[0][0]
        title = f'Was this {_a(label(sport).lower())}?'
        text = _whys(suggested[0][1], saved) + ' ' + sport_fix.what_changes(saved, sport)
    else:
        title = 'What sport was this?'
        text = _whys([e for _, entries in suggested for e in entries], saved) + \
            f' It is saved as {label(saved)}. Select the correct sport.'
    return {'kind': KIND, 'waiting': True, 'can_revert': False, 'title': title, 'text': text, 'answers': answers,
            'sport': {'saved': saved, 'says': says, 'suggested': [s for s, _ in suggested]}}


def _family_changes(old, new):
    """A ride becoming something else: what convert.change_sport does with a copy set aside under it (throws it away, unless it says so)."""
    from services.sports import is_ride
    return is_ride(old) and not is_ride(new)


# ---------- answers ----------

def _snapshot(db, act_id):
    cols = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    want = [c for c in _SNAPSHOT if c in cols]
    r = db.execute(f"SELECT {', '.join(want)} FROM Activity WHERE id=?", [act_id]).fetchone()
    return dict(r) if r else {}


def _settle(db, act_id, status, answer_id, sport, says):
    """The row says the athlete's answer (made when there was none: a sport changed by hand with nothing asked), the evidence kept for an
    undo to ask again. Does not commit."""
    db.execute('''INSERT INTO ActivityCheck (activityId, kind, status, answer, detail, version, sport, checkedAt, answeredAt)
                  VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
                  ON CONFLICT(activityId, kind) DO UPDATE SET status=excluded.status, answer=excluded.answer, detail=excluded.detail,
                      sport=excluded.sport, answeredAt=excluded.answeredAt''',
               [act_id, KIND, status, answer_id, json.dumps({'says': says}) if says else None, VERSION, sport])


def change(db, act_id, sport, answer_id='set', kind=None, says=None, discard_parked=False):
    """Change an activity's sport (services/convert.change_sport) as the athlete's answer, by hand ('set': the type card, the selection
    bar's Type…, the phone) or from a source's evidence: its history entry with what it wrote before and after, and the sport settled, so
    nothing asks about it again. A copy set aside under a ride that stops being one goes with it, unless it's the copy that says the new sport;
    by hand, such a ride is refused as before (convert's "settle that first"), unless `discard_parked` (a sport Garmin Connect changed it to,
    services/garmin_changes, whose copies set aside are the same session). Raises ValueError with a readable reason. Does not commit.
    Returns convert's {'kind', 'id', 'sport', 'changed'}."""
    from services import checks, convert
    if says is None:
        try:
            says = _says(checks.row(db, act_id, KIND))
        except sqlite3.OperationalError:
            says = []
    before = _snapshot(db, act_id)
    if answer_id == 'set':
        res = convert.change_sport(db, kind, act_id, sport, discard_parked=discard_parked, by=KIND)
    else:
        keep = any(e.get('by') == 'other' and _same(e['sport'], sport) for e in says)
        res = convert.change_sport(db, kind, act_id, sport, keep_parked=keep, discard_parked=not keep, any_sport=True, by=KIND)
    if not res['changed']:
        return res
    after = _snapshot(db, act_id)
    try:
        checks.record(db, act_id, KIND, WHAT[answer_id], answer_id, before=before, after=after)
        _settle(db, act_id, checks.FIXED, answer_id, after.get('sportType'), says)
    except sqlite3.OperationalError:                   # a bare database with no ActivityCheck table yet
        pass
    return res


def answer(db, act_id, rider_id, answer_id, given=None):
    """'use' (the sport suggested, when the sources agree), 'garmin', 'other', 'power' or 'pace' (that source's sport) and 'keep' while it's asked;
    'undo' takes the newest sport used back, and asks again. Commits."""
    from services import checks, friend_rides
    from services.checks import NotWaiting
    from services.sports import label
    a = db.execute('SELECT sportType FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone()
    if not a or friend_rides.friend_of(db, act_id):
        raise NotWaiting('You can only answer for your own activities')
    if answer_id == 'undo':
        ch = _newest(db, act_id)
        if not ch or ch['answer'] == 'set' or not can_undo(db, act_id, ch):
            raise NotWaiting('There is no sport to undo')
        _undo(db, act_id, ch)
        db.commit()
        return True
    refresh(db, act_ids=[act_id], commit=False)
    check = checks.row(db, act_id, KIND)
    if not check or check['status'] != checks.OPEN or not _says(check):
        raise NotWaiting('This activity has no question about its sport')
    says = _says(check)
    if answer_id == 'keep':
        checks.set_status(db, act_id, KIND, checks.KEPT, 'keep')
        checks.record(db, act_id, KIND, f"{WHAT['keep']}: {label(a['sportType'])}, but {_sources(says)} said "
                                        f"{' or '.join(label(s) for s, _ in _suggested(says))}", 'keep')
        db.commit()
        return True
    suggested = _suggested(says)
    if answer_id == 'use':
        if len(suggested) != 1:
            raise NotWaiting(f'{_sources(says)[:1].upper() + _sources(says)[1:]} do not agree: select the sport on the page of the activity')
        sport = suggested[0][0]
    else:
        sport = next((s for s, entries in suggested if any(e['by'] == answer_id for e in entries)), None)
        if sport is None:
            raise NotWaiting(f'Nothing from {answer_id!r} needs an answer')
    change(db, act_id, sport, answer_id, says=says)
    db.commit()
    return True


def _newest(db, act_id):
    """The newest change of this kind not undone, as its ActivityChange row with before and after read, or None."""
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


def can_undo(db, act_id, change_):
    """A change of sport can be undone while the activity still has the sport it changed to."""
    after = change_['after'] if isinstance(change_['after'], dict) else json.loads(change_['after'] or '{}') or {}
    r = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    return bool(r) and 'sportType' in after and r['sportType'] == after['sportType']


def _undo(db, act_id, ch):
    """The sport it had back, and with it the gear, calories and name it had where they still fit (convert gives the old sport's defaults);
    the change marked undone, and the question asked again if it still stands. A copy set aside thrown away with the change stays gone.
    Does not commit."""
    from services import checks, convert, gear, kit
    from services.sports import is_ride
    before = ch['before']
    sport = before.get('sportType')
    convert.change_sport(db, None, act_id, sport, keep_parked=True, any_sport=True, by=KIND)
    now = _snapshot(db, act_id)
    try:
        if is_ride(sport) and 'bikeId' in before and now.get('bikeId') != before['bikeId'] and \
                (before['bikeId'] is None or gear.get_bike(db, before['bikeId'])):
            gear.set_ride_bike(db, act_id, before['bikeId'], by_hand=False)
        elif not is_ride(sport) and 'kitId' in before and now.get('kitId') != before['kitId']:
            kit.set_activity_kit(db, act_id, before['kitId'], by_hand=False)
    except ValueError:                                 # gear deleted since, or another athlete's: the sport's default stays
        pass
    put = {c: before[c] for c in ('calories', 'caloriesRaw', 'name') if c in before and now.get(c) != before[c]}
    if put:
        db.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in put)}, updatedAt=datetime('now') WHERE id=?", [*put.values(), act_id])
    db.execute("UPDATE ActivityChange SET undoneAt=datetime('now') WHERE id=?", [ch['id']])
    row = checks.row(db, act_id, KIND)
    if row:
        checks.save(db, act_id, KIND, checks.FINE, row['detail'] or None, version=VERSION, sport=sport)
    refresh(db, act_ids=[act_id], commit=False)


def undo(db, act_id, rider_id, change_):
    """The Changes card's Undo (services/checks.undo): `change_` is its history entry. A sport changed by hand goes back too. Commits."""
    from services import friend_rides
    from services.checks import NotWaiting
    r = db.execute('SELECT * FROM ActivityChange WHERE id=? AND activityId=? AND kind=?', [change_['id'], act_id, KIND]).fetchone()
    if not r or friend_rides.friend_of(db, act_id) or \
            not db.execute('SELECT 1 FROM Activity WHERE id=? AND riderId=?', [act_id, rider_id]).fetchone():
        raise NotWaiting('This activity does not have that change')
    ch = dict(r)
    ch['before'], ch['after'] = json.loads(r['before'] or '{}') or {}, json.loads(r['after'] or '{}') or {}
    if r['undoneAt'] or not can_undo(db, act_id, ch):
        raise NotWaiting('You cannot undo that change')
    _undo(db, act_id, ch)
    db.commit()


def answer_many(db, act_ids, rider_id, answer_id, on_each=None):
    """The same answer for many (the activity lists' selection): {'done', 'not_waiting', 'failed'}. 'use' changes only those whose sources
    agree; the others are left for their page. Each is committed on its own."""
    from services.checks import NotWaiting, each
    out = {'done': 0, 'not_waiting': 0, 'failed': 0}
    for act_id in each(act_ids, on_each):
        try:
            answer(db, act_id, rider_id, answer_id)
            out['done'] += 1
        except NotWaiting:
            db.rollback()
            out['not_waiting'] += 1
        except (ValueError, sqlite3.DatabaseError):
            log.warning('Sport answer %s for %s not made', answer_id, act_id, exc_info=True)
            db.rollback()
            out['failed'] += 1
    if out['done'] and answer_id == 'use':
        from services.ingest import after_ride_removed
        after_ride_removed()                            # the Home Assistant ride totals drop the activities that moved out
    return out


# ---------- the move from SportGuess, SportFix and ActivityDuplicate.sportChecked ----------

def migrate(db):
    """The sport questions' old answers onto ActivityCheck, with their evidence: SportGuess's pending guess is the pace's ('pace'), its kept
    one kept; SportFix's pending proposal is Garmin's ('garmin'), its kept one kept; a copy set aside whose sport the athlete said was right
    (ActivityDuplicate.sportChecked) kept. Each keep is in the activity's history. The rest of the evidence (the copies that still say another
    sport) is found by the next refresh. Then SportGuess and SportFix go. Friends' activities have none. Does not commit. Returns how many
    rows were written."""
    from services import checks
    from services.sports import label
    checks.ensure_schema(db)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'Activity' not in tables:
        return 0
    says, kept = {}, {}
    if 'SportGuess' in tables:
        for r in db.execute('''SELECT g.activityId, g.fileSport, g.savedSport, g.guess, g.status FROM SportGuess g
                               JOIN Activity a ON a.id = g.activityId''').fetchall():
            e = {'by': 'pace', 'sport': r['guess'], 'file': r['fileSport'], 'saved': r['savedSport']}
            if r['status'] == 'kept':
                kept.setdefault(r['activityId'], []).append(e)
            else:
                says.setdefault(r['activityId'], []).append(e)
    if 'SportFix' in tables:
        cols = {r[1] for r in db.execute('PRAGMA table_info(SportFix)').fetchall()}
        key = 'activityId' if 'activityId' in cols else 'rideId'
        for r in db.execute(f'''SELECT f.{key} AS activityId, f.oldSport, f.newSport, f.typeKey, f.status FROM SportFix f
                                JOIN Activity a ON a.id = f.{key}''').fetchall():
            e = {'by': 'garmin', 'sport': r['newSport'], 'typeKey': r['typeKey'], 'saved': r['oldSport']}
            (kept if r['status'] == 'kept' else says).setdefault(r['activityId'], []).append(e)
    if 'ActivityDuplicate' in tables and 'sportChecked' in {r[1] for r in db.execute('PRAGMA table_info(ActivityDuplicate)').fetchall()}:
        for r in db.execute('''SELECT d.id, d.primaryId, d.sportType, d.source FROM ActivityDuplicate d JOIN Activity a ON a.id = d.primaryId
                               WHERE d.sportChecked = 1''').fetchall():
            kept.setdefault(r['primaryId'], []).append({'by': 'other', 'sport': r['sportType'], 'dupId': r['id'],
                                                         'who': r['source'] or 'the other recording'})
    n = 0
    sport_of = {}
    for ids in (list(kept), list(says)):
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            sport_of.update({r[0]: r[1] for r in db.execute(f"SELECT id, sportType FROM Activity WHERE id IN ({','.join('?' * len(chunk))})", chunk)})
    for act_id, entries in kept.items():
        sport = sport_of.get(act_id)
        db.execute('''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, answer, detail, version, sport, checkedAt, answeredAt)
                      VALUES (?, ?, 'kept', 'keep', ?, ?, ?, datetime('now'), datetime('now'))''',
                   [act_id, KIND, json.dumps({'says': entries}), VERSION, sport])
        checks.record(db, act_id, KIND, f"{WHAT['keep']}: {label(sport)}, but {_sources(entries)} said "
                                        f"{' or '.join(label(s) for s, _ in _suggested(entries))}", 'keep')
        n += 1
    for act_id, entries in says.items():
        if act_id in kept:
            continue
        sport = sport_of.get(act_id)
        status, detail = _verdict({'detail': {'says': entries}}, sport, None)
        db.execute('''INSERT OR REPLACE INTO ActivityCheck (activityId, kind, status, detail, version, sport, checkedAt)
                      VALUES (?, ?, ?, ?, ?, ?, datetime('now'))''', [act_id, KIND, status, json.dumps(detail) if detail else None, VERSION, sport])
        n += 1
    for table in ('SportGuess', 'SportFix'):
        db.execute(f'DROP TABLE IF EXISTS {table}')
    return n
