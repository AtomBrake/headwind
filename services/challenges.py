"""Challenges with friends: a race over set dates, the most (or first to a target) of distance, climbing, time or activities, for one group of
sports (services/goals.GROUPS). They have their own page (routes/challenges.py) and feature switch, 'challenges' (services/features.py); they
used to be the second half of the Goals page. The values, the titles and the totals are the goals' own (services/goals).

A challenge travels on the friends feed (routes/friends.feed) as 'challenge' lines, each with a uid made where it was started. One started here
goes only to the friends invited, by their feed token (ChallengeInvite); one joined from a friend goes to every friend we share with, marked as
not ours, so the others in it see us in it but nobody gets an invitation from anyone but the friend who started it. When the starter's feed
brings one this instance doesn't have, it is shown as an invitation; when any friend's feed brings one we have, that friend is in it
(ChallengeMember). Every instance works out the standings itself, from its own activities and the ones its friends share with it, so nobody's
numbers are sent twice and a friend whose activities we can't see can't be in the race here. A challenge the friend no longer lists (they left, or
deleted the one they started) loses them on their next complete sync. The one who started it can change it (edit_challenge): its line
carries the change, which a friend's instance takes from the starter's line only.

So someone in a challenge who isn't linked with us is in nobody's race here, and before database step 20 nothing said they were in it. Now the starter's line
lists who is in it (`people`, each with a `ref` and the `key` below) for each friend it goes to, leaving that friend out, and the card here names
the ones who aren't on its board: "Also in it". A member's own line carries `inviteKey`, a hash of the challenge's uid and the hash of the token
they read the starter with: the starter matches it to one of its invite tokens (ChallengeMember.tokenId), which tells it which friend reads
with which token, and anyone else learns nothing from it. The starter's `people` carries the same key, so we can tell a person there apart from
a friend whose line we have. Someone listed can be asked to link (services/connect.py), through the starter.

The feed and the sync carry challenges whether or not the switch is on: it hides the page and the dashboard's rows, and switching it back on finds
every race as up to date as the activities are.

Two kinds, by metric: a total (distance, climbing, time or activities, services/goals), or a segment race ('segments', services/segment_race.py),
the fastest on one or more segments (up to segment_race.MAX_SEGMENTS), which has a page of its own (/challenges/<id>). Each kind is checked, measured and sent by its own code
(_check, _measure, the line's own fields), so another kind adds its own beside these.
"""
import hashlib
import re
import secrets
from datetime import date

from services import feed_tokens, segment_race
from services.goals import GROUP_ICONS, check, describe, fmt, to_stored, total, unit_label

_UID = re.compile(r'^[0-9a-f]{8,40}$')
_KEY = re.compile(r'^[0-9a-f]{64}$')
MAX_PEOPLE = 50                                    # on a starter's line: more is not a race between friends


def ensure_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS Challenge (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        uid          TEXT NOT NULL UNIQUE,         -- made where it was started; the same on every instance that has it
        riderId      INTEGER REFERENCES Rider(id), -- the rider here it belongs to
        name         TEXT NOT NULL,
        metric       TEXT NOT NULL,
        sport        TEXT NOT NULL DEFAULT 'all',
        startDate    TEXT NOT NULL,                -- inclusive, local dates
        endDate      TEXT NOT NULL,
        target       REAL,                         -- NULL: the most wins; else the first to it
        mine         INTEGER NOT NULL DEFAULT 0,   -- 1: started here
        joined       INTEGER NOT NULL DEFAULT 0,   -- 1: the rider here is in it (always, for one started here)
        dismissed    INTEGER NOT NULL DEFAULT 0,   -- an invitation the rider turned down
        creatorName  TEXT,                         -- who started it, as their feed named them
        viaFriendId  INTEGER REFERENCES Friend(id),-- whose feed brought it (NULL: started here)
        createdAt    TEXT DEFAULT (datetime('now')),
        segClass     TEXT                          -- a segment race's class (services/segment_race): 'bike', 'ebike', 'ride' or 'foot'; else NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS ChallengeMember (
        challengeId INTEGER NOT NULL REFERENCES Challenge(id) ON DELETE CASCADE,
        friendId    INTEGER NOT NULL REFERENCES Friend(id) ON DELETE CASCADE,
        inviteKey   TEXT,                          -- their line's key for the token they read the starter with (invite_key); NULL: older
        tokenId     INTEGER,                       -- one started here: our invite token that key matched, so we know what they read with
        ref         TEXT,                          -- one started here: how the others in it name them, asking to link (services/connect.py)
        PRIMARY KEY (challengeId, friendId)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS ChallengePerson (       -- who is in a friend's challenge, as the line of the friend who started it says
        challengeId INTEGER NOT NULL REFERENCES Challenge(id) ON DELETE CASCADE,
        ref         TEXT NOT NULL,                 -- the starter's name for them, for a link request
        name        TEXT NOT NULL,
        inviteKey   TEXT,                          -- the key their own line carries; NULL: the starter can't tell (they're on an older Headwind)
        PRIMARY KEY (challengeId, ref)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS ChallengeInvite (       -- who a challenge started here goes to: the friends' feed tokens
        challengeId INTEGER NOT NULL REFERENCES Challenge(id) ON DELETE CASCADE,
        tokenId     INTEGER NOT NULL REFERENCES FeedToken(id) ON DELETE CASCADE,
        PRIMARY KEY (challengeId, tokenId)
    )''')
    segment_race.ensure_schema(db)


SEGMENTS = 'segments'                              # Challenge.metric of a segment race
KIND_LABELS = {'total': 'A total', SEGMENTS: 'A segment race'}


def _check(metric, sport, seg_class=None):
    """An error text for a challenge that can't be measured, else None: a total as a goal's (services/goals.check), a segment race's class with the
    group (Challenge.sport) its segments are in."""
    if metric == SEGMENTS:
        return segment_race.check(seg_class) or (None if segment_race.CLASS_FAMILY[seg_class] == sport else 'Pick a bike, an e-bike, all rides or on foot.')
    return check(metric, sport)


def _title(c):
    if c['metric'] == SEGMENTS:
        n = c['segments']
        return f"Fastest on {n} segment{'s' if n != 1 else ''} ({segment_race.CLASS_LABELS[c['segClass']].lower()})" if n else 'Segment race'
    return describe(c['metric'], c['sport']) if c['target'] is None else f"First to {describe(c['metric'], c['sport'], c['target'])}"


def _date(text):
    try:
        return date.fromisoformat(str(text or '').strip()[:10]).isoformat()
    except ValueError:
        return None


def invitable(db):
    """The feed tokens a challenge can go to: not revoked, not waiting on a link request (services/connect.py), and sharing activities (a
    race needs them). [{id, name}]"""
    return [dict(r) for r in db.execute('SELECT id, name FROM FeedToken WHERE revokedAt IS NULL AND pending=0 AND shareActivities=1 ORDER BY name')]


def joined_tokens(db, challenge_id):
    """Our invite tokens of the friends who have joined a challenge started here, as far as their lines tell (ChallengeMember.tokenId): an
    edit can't take them off it."""
    return {r[0] for r in db.execute('SELECT tokenId FROM ChallengeMember WHERE challengeId=? AND tokenId IS NOT NULL', [challenge_id])}


def _read_form(db, rider_id, form, row=None):
    """The start or edit form's fields, checked: {name, metric, sport, first, last, target, seg_class, shapes, tokens}, or an error text.
    row: the challenge being changed. Its kind stays (a total or a segment race), its segments can stay though they aren't pickable now
    (segment_race.race_shapes), and so do its invitations to friends who have joined and to tokens the form doesn't offer (revoked, or no
    longer sharing activities), which the rider couldn't untick."""
    metric, sport = form.get('metric'), form.get('sport') or 'all'
    if row is not None and (metric == SEGMENTS) != (row['metric'] == SEGMENTS):
        return 'A total can’t become a segment race, nor a segment race a total.'
    seg_class, shapes = None, None
    if metric == SEGMENTS:
        seg_class = form.get('segClass')
        sport = segment_race.CLASS_FAMILY.get(seg_class)
        kept = segment_race.race_shapes(db, row['id']) if row is not None else None
        shapes = segment_race.picked(db, rider_id, [int(i) for i in form.getlist('segments') if str(i).isdigit()], seg_class, kept)
        if isinstance(shapes, str):
            return shapes
    err = _check(metric, sport, seg_class)
    if err:
        return err
    can = {t['id'] for t in invitable(db)}
    tokens = {int(t) for t in form.getlist('tokens') if str(t).isdigit() and int(t) in can}
    if row is not None:
        old = {r[0] for r in db.execute('SELECT tokenId FROM ChallengeInvite WHERE challengeId=?', [row['id']])}
        tokens |= (old - can) | (old & joined_tokens(db, row['id']))
    if can and not tokens:
        return 'Pick at least one friend to invite.'
    first, last = _date(form.get('startDate')), _date(form.get('endDate'))
    if not first or not last:
        return 'Pick the first and last day.'
    if last < first:
        first, last = last, first
    target = None
    if metric != SEGMENTS and (form.get('target') or '').strip():
        try:
            target = to_stored(metric, form.get('target'))
        except ValueError:
            return f'Type the target as a number of {unit_label(metric)}, or leave it blank for "the most wins".'
    name = (form.get('name') or '').strip()[:80] or (f"Race: {shapes[0]['name']}"[:80] if shapes else describe(metric, sport, target))
    return {'name': name, 'metric': metric, 'sport': sport, 'first': first, 'last': last, 'target': target, 'seg_class': seg_class,
            'shapes': shapes, 'tokens': tokens}


def start_challenge(db, rider_id, form):
    """A challenge started here, from the Challenges page's form (name, metric, sport, startDate, endDate, target in the rider's units or blank,
    and `tokens`: the ids of the friends' feed tokens it goes to). Returns an error text, or None. Commits."""
    f = _read_form(db, rider_id, form)
    if isinstance(f, str):
        return f
    cur = db.execute('''INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, target, mine, joined, segClass)
                        VALUES (?,?,?,?,?,?,?,?,1,1,?)''', [secrets.token_hex(8), rider_id, f['name'], f['metric'], f['sport'], f['first'], f['last'],
                                                         f['target'], f['seg_class']])
    db.executemany('INSERT INTO ChallengeInvite (challengeId, tokenId) VALUES (?,?)', [(cur.lastrowid, t) for t in sorted(f['tokens'])])
    if f['shapes']:
        segment_race.set_segments(db, cur.lastrowid, f['shapes'])
        segment_race.notify_leaders(db, send=False, challenge_id=cur.lastrowid)     # the leaders it starts with are no news
    db.commit()
    return None


def edit_challenge(db, challenge_id, rider_id, form):
    """Change a challenge started here, from its edit page: the start form's fields. Friends get the change on their next sync, as the line of
    the one who started it (store_from_friend); a friend no longer invited who hadn't joined loses the invitation on their next complete sync,
    and one who had joined keeps racing it. Returns an error text, or None. Commits."""
    row = db.execute('SELECT * FROM Challenge WHERE id=? AND mine=1 AND riderId IS ?', [challenge_id, rider_id]).fetchone()
    if row is None:
        return 'That challenge isn’t one you started.'
    f = _read_form(db, rider_id, form, row)
    if isinstance(f, str):
        return f
    db.execute('UPDATE Challenge SET name=?, metric=?, sport=?, startDate=?, endDate=?, target=?, segClass=? WHERE id=?',
               [f['name'], f['metric'], f['sport'], f['first'], f['last'], f['target'], f['seg_class'], challenge_id])
    db.execute('DELETE FROM ChallengeInvite WHERE challengeId=?', [challenge_id])
    db.executemany('INSERT INTO ChallengeInvite (challengeId, tokenId) VALUES (?,?)', [(challenge_id, t) for t in sorted(f['tokens'])])
    if f['shapes']:
        if (row['startDate'], row['endDate'], row['segClass']) != (f['first'], f['last'], f['seg_class']):
            segment_race.restart_marks(db, challenge_id)    # other dates or class: other boards, which are no news
        segment_race.set_segments(db, challenge_id, f['shapes'])
        segment_race.notify_leaders(db, send=False, challenge_id=challenge_id)
    db.commit()
    return None


def set_joined(db, challenge_id, joined):
    """Join an invitation, leave a friend's challenge, or turn an invitation down (joined False on one never joined). Commits."""
    c = db.execute('SELECT mine, joined FROM Challenge WHERE id=?', [challenge_id]).fetchone()
    if not c or c['mine']:
        return
    db.execute('UPDATE Challenge SET joined=?, dismissed=? WHERE id=?', [1 if joined else 0, 0 if joined else 1, challenge_id])
    if joined:
        segment_race.resolve(db, challenge_id)            # its segments went while it was turned down (segment_race.drop_orphans)
        segment_race.notify_leaders(db, send=False, challenge_id=challenge_id)
    _tidy(db)
    db.commit()


def delete_challenge(db, challenge_id):
    """Only one started here: friends drop it from their lists on their next sync (or keep it, if they've joined, without us). Commits."""
    for table in ('ChallengeMember', 'ChallengeInvite'):
        db.execute(f'DELETE FROM {table} WHERE challengeId IN (SELECT id FROM Challenge WHERE id=? AND mine=1)', [challenge_id])
    db.execute('DELETE FROM Challenge WHERE id=? AND mine=1', [challenge_id])
    _tidy(db)
    db.commit()


def _tidy(db):
    """The race parts of challenges that have gone, and the segments here only for races no race refers to now. Does not commit."""
    for table in ('ChallengeSegment', 'ChallengeSeen', 'ChallengePerson'):
        db.execute(f'DELETE FROM {table} WHERE challengeId NOT IN (SELECT id FROM Challenge)')
    from services import connect
    connect.tidy(db)
    segment_race.drop_orphans(db)


def _status(c, today):
    if today.isoformat() < c['startDate']:
        return 'upcoming'
    return 'finished' if today.isoformat() > c['endDate'] else 'on'


def challenges(db, rider_id, today=None):
    """The rider's challenges, each with its standings: {id, uid, name, title, icon, status ('upcoming', 'on', 'finished'), mine, joined,
    invitation (a friend's, not joined, not turned down), creator, start, end, days_left, target_fmt, standings [{name, avatar, value, fmt, pct,
    me, done (reached the target)}] best first, leader (the name at the top when anyone has anything), friends_missing (friends in it who have no
    rider here yet: their first sync hasn't finished)}. Invitations turned down are left out."""
    today = today or date.today()
    out = []
    for c in db.execute('SELECT * FROM Challenge WHERE riderId IS ? AND dismissed=0 ORDER BY endDate DESC, id DESC', [rider_id]).fetchall():
        last = date.fromisoformat(c['endDate'])
        people_in = people(db, c)
        standings, race = _measure(db, c, people_in, today)
        out.append({
            'id': c['id'], 'uid': c['uid'], 'name': c['name'], 'metric': c['metric'], 'sport': c['sport'],
            'icon': segment_race.CLASS_ICONS[c['segClass']] if c['segClass'] else GROUP_ICONS[c['sport']],
            'title': _title({**dict(c), 'segments': len(race['segments']) if race else 0}), 'race': race, 'segClass': c['segClass'],
            'status': _status(c, today), 'mine': bool(c['mine']), 'joined': bool(c['joined']),
            'invitation': not c['mine'] and not c['joined'], 'creator': c['creatorName'],
            'start': c['startDate'], 'end': c['endDate'], 'days_left': (last - today).days + 1,
            'target_fmt': fmt(c['metric'], c['target']) if c['target'] else None, 'standings': standings,
            'invited': [r[0] for r in db.execute('SELECT t.name FROM ChallengeInvite i JOIN FeedToken t ON t.id = i.tokenId '
                                                 'WHERE i.challengeId=? ORDER BY t.name', [c['id']])] if c['mine'] else [],
            'leader': standings[0]['name'] if standings and standings[0]['value'] > 0 else None,
            'friends_missing': [p[1] for p in people_in if not p[0]],
            'others': [] if c['mine'] else others(db, c, people_in),
        })
    return out


def invite_key(uid, token_hash):
    """A member's key in a challenge: from its uid and the hash of the token they read its starter with. The starter, who keeps that hash
    (FeedToken.tokenHash), can tell whose it is; nobody else can."""
    return hashlib.sha256(f'{uid}:{token_hash}'.encode()).hexdigest()


def _my_key(db, c):
    """Our key in a friend's challenge, or None (the friend who started it has gone)."""
    f = db.execute('SELECT token FROM Friend WHERE id=?', [c['viaFriendId']]).fetchone() if c['viaFriendId'] else None
    return invite_key(c['uid'], feed_tokens.hash_of(f['token'])) if f and f['token'] else None


def others(db, c, people_in):
    """The people in a friend's challenge, as its starter lists them, who aren't on its board here: [{ref, name, can_ask, friend, request}].
    A friend of ours shows up when their own line comes (friend: we follow someone of that name, so it's a sync away). can_ask: they can be
    asked to link (services/connect.py), as we've joined and their Headwind is new enough. request: the one asked from here, {id, status}."""
    from services import connect
    rows = db.execute('SELECT ref, name, inviteKey FROM ChallengePerson WHERE challengeId=? ORDER BY name COLLATE NOCASE', [c['id']]).fetchall()
    if not rows:
        return []
    keys = {r[0] for r in db.execute('SELECT inviteKey FROM ChallengeMember WHERE challengeId=? AND inviteKey IS NOT NULL', [c['id']])}
    keys.add(_my_key(db, c))
    me = db.execute('SELECT name FROM Rider WHERE id=?', [c['riderId']]).fetchone()
    on_board = {(p[1] or '').casefold() for p in people_in} | ({me['name'].casefold()} if me and me['name'] else set())
    followed = set()
    for f in db.execute('SELECT f.name, r.name FROM Friend f LEFT JOIN Rider r ON r.id = f.riderId').fetchall():
        followed.update(n.casefold() for n in f if n)
    asked = connect.asked(db, c['id'])
    out = []
    for p in rows:
        if p['inviteKey'] in keys or (not p['inviteKey'] and p['name'].casefold() in on_board):
            continue
        friend = p['name'].casefold() in followed
        out.append({'ref': p['ref'], 'name': p['name'], 'friend': friend, 'request': asked.get(p['ref']),
                    'can_ask': bool(p['inviteKey']) and bool(c['joined']) and not friend})
    return out


def people(db, c):
    """Who is in a challenge, as seen here: [(riderId, name, avatar, me)], the rider here first when they've joined, then the friends in it
    (riderId None for one whose first sync hasn't finished)."""
    out = []
    if c['joined']:
        me = db.execute('SELECT id, name, avatarPath FROM Rider WHERE id=?', [c['riderId']]).fetchone()
        if me:
            out.append((me['id'], me['name'], me['avatarPath'], True))
    for f in db.execute('''SELECT f.riderId, COALESCE(r.name, f.name) AS name, r.avatarPath FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId
                           LEFT JOIN Rider r ON r.id = f.riderId WHERE m.challengeId=?''', [c['id']]).fetchall():
        out.append((f['riderId'], f['name'], f['avatarPath'], False))
    return out


def _measure(db, c, people_in, today):
    """The standings for a challenge's card, best first [{name, avatar, value, fmt, pct, me, done}], and a segment race's boards
    (segment_race.boards; None for a total). A race's card shows its top three on points."""
    first, last = date.fromisoformat(c['startDate']), date.fromisoformat(c['endDate'])
    if c['metric'] == SEGMENTS:
        race = segment_race.boards(db, c, people_in, today)
        most = len(race['segments']) * segment_race.POINTS[0] or 1
        return [{'name': o['name'], 'avatar': o['avatar'], 'value': o['points'], 'me': o['me'], 'done': False,
                 'fmt': f"{o['points']} pt{'s' if o['points'] != 1 else ''}" + (f" · {o['wins']} won" if o['wins'] else ''),
                 'pct': min(100, round(100 * o['points'] / most))} for o in race['overall'][:3]], race
    standings = []
    for rid, name, avatar, is_me in people_in:
        v = total(db, rid, c['metric'], c['sport'], first, min(last, today)) if rid and first <= today else 0
        standings.append({'name': name, 'avatar': avatar, 'value': v, 'fmt': fmt(c['metric'], v), 'me': is_me,
                          'done': c['target'] is not None and v >= c['target']})
    standings.sort(key=lambda s: -s['value'])
    scale = max([c['target'] or 0] + [s['value'] for s in standings]) or 1
    for s in standings:
        s['pct'] = min(100, round(100 * s['value'] / scale))
    return standings, None


# ── On the friends feed ──

def feed_lines(db, rider, token_id, zones=None):
    """The 'challenge' lines for a rider's feed, as read with one friend's token: the challenges this rider started and invited that friend to,
    and the ones they joined from a friend. `own` says whether this rider started it. A segment race's line has its class and its segments'
    shapes (segment_race.line_segments, leaving out any in the rider's privacy zones, `zones`); a race left with none isn't sent."""
    out = []
    for c in db.execute('''SELECT * FROM Challenge c WHERE riderId=? AND joined=1
                           AND (mine=0 OR EXISTS (SELECT 1 FROM ChallengeInvite i WHERE i.challengeId = c.id AND i.tokenId=?))''',
                        [rider['id'], token_id]).fetchall():
        line = {'type': 'challenge', 'uid': c['uid'], 'name': c['name'], 'metric': c['metric'], 'sport': c['sport'], 'startDate': c['startDate'],
                'endDate': c['endDate'], 'target': c['target'], 'own': bool(c['mine']),
                'creator': rider['name'] if c['mine'] else c['creatorName']}
        if c['mine']:
            line['people'] = _people_line(db, c, token_id)
        else:
            key = _my_key(db, c)
            if key:
                line['inviteKey'] = key
        if c['metric'] == SEGMENTS:
            line['segClass'] = c['segClass']
            line['segments'] = segment_race.line_segments(db, c['id'], zones)
            if not line['segments']:
                continue
        out.append(line)
    return out


def _people_line(db, c, token_id):
    """Who is in a challenge started here, for the line read with token_id, leaving its reader out: [{ref, name, key}]. key: theirs
    (invite_key), None for a member on an older Headwind, whose line has none, so we can't tell which token is theirs."""
    out = []
    for m in db.execute('''SELECT m.tokenId, m.ref, COALESCE(r.name, f.name) AS name, t.tokenHash FROM ChallengeMember m JOIN Friend f ON f.id = m.friendId
                           LEFT JOIN Rider r ON r.id = f.riderId LEFT JOIN FeedToken t ON t.id = m.tokenId
                           WHERE m.challengeId=? AND m.ref IS NOT NULL ORDER BY m.rowid''', [c['id']]).fetchall():
        if m['tokenId'] is not None and m['tokenId'] == token_id:
            continue
        out.append({'ref': m['ref'], 'name': m['name'], 'key': invite_key(c['uid'], m['tokenHash']) if m['tokenHash'] else None})
    return out[:MAX_PEOPLE]


def _store_people(db, cid, sent):
    """The starter's list of who is in it (their line's `people`), in place of the last one. None (an older starter): nobody listed."""
    db.execute('DELETE FROM ChallengePerson WHERE challengeId=?', [cid])
    for p in (sent if isinstance(sent, list) else [])[:MAX_PEOPLE]:
        if not isinstance(p, dict):
            continue
        ref, name, key = str(p.get('ref') or ''), str(p.get('name') or '').strip()[:60], p.get('key')
        if _UID.match(ref) and name:
            db.execute('INSERT OR IGNORE INTO ChallengePerson (challengeId, ref, name, inviteKey) VALUES (?,?,?,?)',
                       [cid, ref, name, key if isinstance(key, str) and _KEY.match(key) else None])


def store_from_friend(db, friend_id, obj, rider_id):
    """One 'challenge' line from a friend's feed. A challenge we have gets the friend as a member; one we don't is an invitation for rider_id
    (the friend sync gives the instance's owner), but only from the friend who started it (`own`): a friend in someone else's challenge invites nobody.
    Details follow the friend who started it. Returns its uid, or None for a line that isn't valid or isn't for us. Does not commit."""
    uid = str(obj.get('uid') or '')
    metric, sport = obj.get('metric'), obj.get('sport') or 'all'
    first, last = _date(obj.get('startDate')), _date(obj.get('endDate'))
    seg_class = obj.get('segClass') if metric == SEGMENTS else None
    if not _UID.match(uid) or _check(metric, sport, seg_class) or not first or not last or last < first:
        return None
    shapes = None
    if metric == SEGMENTS:
        sent = obj.get('segments')
        shapes = [segment_race.clean(s) for s in sent] if isinstance(sent, list) and 0 < len(sent) <= segment_race.MAX_SEGMENTS else []
        sent = sorted(zip(sent, shapes), key=lambda p: p[0].get('position') if isinstance(p[0], dict) and isinstance(p[0].get('position'), int) else 0) \
            if shapes else []
        shapes = [s for _, s in sent]
        if not shapes or None in shapes or any(s['family'] != sport for s in shapes):
            return None
    try:
        target = float(obj['target']) if obj.get('target') is not None else None
    except (TypeError, ValueError):
        return None
    if target is not None and not 0 < target < 1e12:
        return None
    if metric == SEGMENTS:
        target = None
    name = str(obj.get('name') or '').strip()[:80] or (f"Race: {shapes[0]['name']}"[:80] if shapes else describe(metric, sport, target))
    creator = str(obj.get('creator') or '').strip()[:60] or None
    row = db.execute('SELECT id, mine, viaFriendId, startDate, endDate, segClass FROM Challenge WHERE uid=?', [uid]).fetchone()
    if row is None and not obj.get('own'):
        return None
    if row is None:
        cur = db.execute('''INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, target, creatorName, viaFriendId, segClass)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?)''', [uid, rider_id, name, metric, sport, first, last, target, creator, friend_id, seg_class])
        cid = cur.lastrowid
        if shapes:
            segment_race.set_segments(db, cid, shapes, friend_id)
    else:
        cid = row['id']
        if obj.get('own') and not row['mine']:          # the one who started it changed it
            if shapes and (row['startDate'], row['endDate'], row['segClass']) != (first, last, seg_class):
                segment_race.restart_marks(db, cid)     # other dates or class: other boards, which are no news
            db.execute('UPDATE Challenge SET name=?, metric=?, sport=?, startDate=?, endDate=?, target=?, creatorName=?, segClass=? WHERE id=?',
                       [name, metric, sport, first, last, target, creator, seg_class, cid])
            if shapes:
                segment_race.set_segments(db, cid, shapes, friend_id)
        elif shapes and not row['mine']:
            # Anyone else in it: the segments when we have none (the line that brought it left one out), else only the ones that have gone here
            # (their friend removed), found again or added as this friend's
            if not db.execute('SELECT 1 FROM ChallengeSegment WHERE challengeId=?', [cid]).fetchone():
                segment_race.set_segments(db, cid, shapes, friend_id)
            else:
                segment_race.resolve(db, cid, friend_id)
        elif shapes:
            segment_race.resolve(db, cid)               # ours: our own segments, found again if one went
    db.execute('INSERT OR IGNORE INTO ChallengeMember (challengeId, friendId, ref) VALUES (?,?,?)', [cid, friend_id, secrets.token_hex(8)])
    key = obj.get('inviteKey') if isinstance(obj.get('inviteKey'), str) and _KEY.match(obj['inviteKey']) else None
    token_id = None
    if key and row is not None and row['mine']:         # one started here: which of our invite tokens they read it with
        token_id = next((t for t, h in db.execute('SELECT t.id, t.tokenHash FROM ChallengeInvite i JOIN FeedToken t ON t.id = i.tokenId '
                                                  'WHERE i.challengeId=?', [cid]) if invite_key(uid, h) == key), None)
    db.execute('UPDATE ChallengeMember SET inviteKey=?, tokenId=? WHERE challengeId=? AND friendId=?', [key, token_id, cid, friend_id])
    if obj.get('own') and (row is None or (not row['mine'] and row['viaFriendId'] == friend_id)):
        _store_people(db, cid, obj.get('people'))       # who is in it, as the friend who started it says
    return uid


def forget_missing(db, friend_id, seen):
    """After a complete sync: the friend is out of every challenge their feed no longer lists, and an invitation that came only from them and was
    never joined goes. Does not commit."""
    seen = list(seen)
    marks = ','.join('?' * len(seen)) or "''"
    db.execute(f'''DELETE FROM ChallengeMember WHERE friendId=? AND challengeId IN (SELECT id FROM Challenge WHERE uid NOT IN ({marks}))''',
               [friend_id, *seen])
    db.execute(f'''DELETE FROM Challenge WHERE mine=0 AND joined=0 AND viaFriendId=? AND uid NOT IN ({marks})
                   AND NOT EXISTS (SELECT 1 FROM ChallengeMember m WHERE m.challengeId = Challenge.id)''', [friend_id, *seen])
    _tidy(db)


def forget_friend(db, friend_id):
    """A friend removed: out of every challenge, their invitations gone. Does not commit."""
    from services import connect
    connect.forget_friend(db, friend_id)
    db.execute('DELETE FROM ChallengeMember WHERE friendId=?', [friend_id])
    db.execute('DELETE FROM ChallengePerson WHERE challengeId IN (SELECT id FROM Challenge WHERE viaFriendId=?)', [friend_id])   # their list
    db.execute('DELETE FROM Challenge WHERE mine=0 AND joined=0 AND viaFriendId=?', [friend_id])
    db.execute('UPDATE Challenge SET viaFriendId=NULL WHERE viaFriendId=?', [friend_id])
    db.execute('UPDATE ChallengeSegment SET sourceFriendId=NULL, sourceSegId=NULL WHERE sourceFriendId=?', [friend_id])
    _tidy(db)
    for (cid,) in db.execute('SELECT id FROM Challenge WHERE metric=? AND dismissed=0', [SEGMENTS]).fetchall():
        segment_race.resolve(db, cid)                   # a race on one of their segments (gone with them) finds it again, or keeps the shape


def forget_rider(db, rider_id):
    """A rider deleted: their challenges go. Does not commit."""
    for table in ('ChallengeMember', 'ChallengeInvite'):
        db.execute(f'DELETE FROM {table} WHERE challengeId IN (SELECT id FROM Challenge WHERE riderId=?)', [rider_id])
    db.execute('DELETE FROM Challenge WHERE riderId=?', [rider_id])
    _tidy(db)
