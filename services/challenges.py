"""Challenges with friends: a race over set dates, the most (or first to a target) of distance, climbing, time or activities, for one group of
sports (services/goals.GROUPS). They have their own page (routes/challenges.py) and feature switch, 'challenges' (services/features.py); they
used to be the second half of the Goals page. The values, the titles and the totals are the goals' own (services/goals).

A challenge travels on the friends feed (routes/friends.feed) as 'challenge' lines, each with a uid made where it was started. One started here
goes only to the friends invited, by their feed token (ChallengeInvite); one joined from a friend goes to every friend we share with, marked as
not ours, so the others in it see us in it but nobody gets an invitation from anyone but the friend who started it. When the starter's feed
brings one this instance doesn't have, it is shown as an invitation; when any friend's feed brings one we have, that friend is in it
(ChallengeMember). Every instance works out the standings itself, from its own activities and the ones its friends share with it, so nobody's
numbers are sent twice and a friend whose activities we can't see can't be in the race here. With a target, the first to reach it wins: those
who have are placed by the day they did, whatever their totals since, and those who did on the same day share the place, as in a trail challenge.
Then come the others, by total (order). It goes on until its last day all the same, for the places after the first. A challenge the friend no longer lists (they left, or
deleted the one they started) loses them on their next complete sync. The one who started it can change it (edit_challenge): its line
carries the change, which a friend's instance takes from the starter's line only. Someone who has joined can suggest a change, which the
starter accepts or turns down (services/suggestions.py).

When the starter allows it (friendsInvite, on their line, off until ticked), someone in it can invite friends of theirs: their line then carries an
`invite` in the feed read by the friend they picked, and in no other, which makes it an invitation there too (services/challenge_invites.py). Such a
challenge has no viaFriendId until the one invited is linked with its starter and in it.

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
(check_kind, _measure, the line's own fields), so another kind adds its own beside these.
"""
import hashlib
import json
import re
import secrets
from datetime import date

from services import favourites, feed_tokens, nudge, ranking, segment_race, trail, units
from services.goals import GROUP_ICONS, check, describe, fmt, to_stored, to_typed, total, total_and_day, unit_label

_UID = re.compile(r'^[0-9a-f]{8,40}$')
_KEY = re.compile(r'^[0-9a-f]{64}$')
CARD_ROWS = 3                                      # a segment race's athletes on its card; its page has them all
MAX_PEOPLE = 50                                    # on a starter's line: more is not a race between friends


CHALLENGE_SQL = '''CREATE TABLE {exists}{name} (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        uid          TEXT NOT NULL UNIQUE,         -- made where it was started; the same on every instance that has it
        riderId      INTEGER REFERENCES Rider(id), -- the rider here it belongs to
        name         TEXT NOT NULL,
        metric       TEXT NOT NULL,
        sport        TEXT NOT NULL DEFAULT 'all',
        startDate    TEXT,                         -- inclusive, local dates; NULL (a trail only): from any date, or no end until it's done
        endDate      TEXT,
        target       REAL,                         -- NULL: the most wins; else the first to it
        mine         INTEGER NOT NULL DEFAULT 0,   -- 1: started here
        joined       INTEGER NOT NULL DEFAULT 0,   -- 1: the rider here is in it (always, for one started here)
        dismissed    INTEGER NOT NULL DEFAULT 0,   -- an invitation the rider turned down
        creatorName  TEXT,                         -- who started it, as their feed named them
        viaFriendId  INTEGER REFERENCES Friend(id),-- whose feed brought it (NULL: started here)
        createdAt    TEXT DEFAULT (datetime('now')),
        segClass     TEXT,                         -- a segment race's class (services/segment_race.CLASS_FAMILY): 'bike', 'ebike', 'ride', 'foot', 'snow', ...; else NULL
        sports       TEXT,                         -- a trail's sports: services/favourites.parse_set keys as JSON; NULL every sport
        friendsInvite INTEGER NOT NULL DEFAULT 0   -- 1: those in it may invite friends of theirs, the starter says (database step 54)
    )'''


def ensure_schema(db):
    db.execute(CHALLENGE_SQL.format(name='Challenge', exists='IF NOT EXISTS '))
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
    trail.ensure_schema(db)
    from services import challenge_invites
    challenge_invites.ensure_schema(db)


SEGMENTS = 'segments'                              # Challenge.metric of a segment race
TRAIL = trail.TRAIL                                # ... and of a trail challenge
KIND_LABELS = {'total': 'A total', SEGMENTS: 'A segment race', TRAIL: 'A trail'}


def kind(metric):
    """'segments', 'trail' or 'total': a challenge keeps its kind when it's changed."""
    return metric if metric in (SEGMENTS, TRAIL) else 'total'


def check_kind(metric, sport, seg_class=None):
    """An error text for a challenge that can't be measured, else None: a total as a goal's (services/goals.check), a segment race's class with the
    group (Challenge.sport) its segments are in. A trail counts any sports (Challenge.sports); its sport is only what an older Headwind reads."""
    if metric == TRAIL:
        return None if sport in ('ride', 'foot', 'swim', 'all') else 'Select the sports that count.'
    if metric == SEGMENTS:
        return segment_race.check(seg_class) or (None if segment_race.CLASS_FAMILY[seg_class] == sport else 'Select the sport of the race.')
    return check(metric, sport)


def _title(c):
    if c['metric'] == TRAIL:
        t = c.get('trail')
        keys = favourites.parse_set(c.get('sports'))
        what = f"{t['name']}, {units.fmt_dist(t['distanceM'], places=0)}" if t else 'a trail'
        return f'All of {what}' + (f", {favourites.nouns(keys)}" if keys is not None else ', any sport')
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


def member_by_code(db, token_row, uid):
    """(the challenge, the friend's id) for a request about a challenge the owner started here from the friend who reads us with this code, or (None,
    None) when they aren't in it: the one whose own line said they read us with it (ChallengeMember.tokenId), or who is known to hold it
    (FeedToken.friendId), as after a new code."""
    from services.whose import owner_rider_id
    r = db.execute('''SELECT m.friendId, c.id FROM ChallengeMember m JOIN Challenge c ON c.id = m.challengeId WHERE c.uid=? AND c.mine=1 AND c.riderId=?
                      AND (m.tokenId=? OR m.friendId=?)''', [uid if isinstance(uid, str) else '', owner_rider_id(), token_row['id'], token_row['friendId']]).fetchone()
    return (db.execute('SELECT * FROM Challenge WHERE id=?', [r['id']]).fetchone(), r['friendId']) if r else (None, None)


def joined_tokens(db, challenge_id):
    """Our invite tokens of the friends who have joined a challenge started here, as far as their lines tell (ChallengeMember.tokenId): an
    edit can't take them off it."""
    return {r[0] for r in db.execute('SELECT tokenId FROM ChallengeMember WHERE challengeId=? AND tokenId IS NOT NULL', [challenge_id])}


def read_form(db, rider_id, form, row=None, suggest=False):
    """The start or edit form's fields, checked: {name, metric, sport, sports, first, last, target, seg_class, shapes, trail, tokens, friends_invite}, or an
    error text. row: the challenge being changed. Its kind stays (a total, a segment race or a trail), its segments can stay though they aren't
    pickable now (segment_race.race_shapes), a trail's line stays as it is (its pieces are everyone's coverage), and so do its invitations to
    friends who have joined and to tokens the form doesn't offer (revoked, or no longer sharing activities), which the rider couldn't untick.
    A trail's dates are optional and it can be done alone, with nobody invited. suggest: row is a friend's, and the form a suggested change to it
    (services/suggestions.py), which has no say in who is invited or may invite (no friends_invite)."""
    metric, sport = form.get('metric'), form.get('sport') or 'all'
    if row is not None and kind(metric) != kind(row['metric']):
        return 'You cannot change the type of a challenge: a total, a segment race or a trail.'
    seg_class, shapes, keys, path = None, None, None, None
    if metric == TRAIL:
        if row is None:
            path = trail.from_route(db, rider_id, int(form['route']) if str(form.get('route') or '').isdigit() else None)
            if isinstance(path, str):
                return path
        if not form.get('every'):
            keys = [k for k in form.getlist('sports') if favourites.describe(k)]
            if not keys:
                return 'Select at least one sport, or every sport.'
        sport = trail.group_for(keys)
    if metric == SEGMENTS:
        seg_class = form.get('segClass')
        sport = segment_race.CLASS_FAMILY.get(seg_class)
        kept = segment_race.race_shapes(db, row['id']) if row is not None else None
        shapes = segment_race.picked(db, rider_id, [int(i) for i in form.getlist('segments') if str(i).isdigit()], seg_class, kept)
        if isinstance(shapes, str):
            return shapes
    err = check_kind(metric, sport, seg_class)
    if err:
        return err
    can = {t['id'] for t in invitable(db)}
    tokens = {int(t) for t in form.getlist('tokens') if str(t).isdigit() and int(t) in can}
    if row is not None:
        old = {r[0] for r in db.execute('SELECT tokenId FROM ChallengeInvite WHERE challengeId=?', [row['id']])}
        tokens |= (old - can) | (old & joined_tokens(db, row['id']))
        if metric == TRAIL and tokens - old and trail.in_a_zone(db, rider_id, row['id']):
            return 'This trail goes into one of your privacy zones, thus you cannot invite more friends to it.'
    if can and not tokens and metric != TRAIL and not suggest:
        return 'Select at least one friend to invite.'
    first, last = _date(form.get('startDate')), _date(form.get('endDate'))
    if (not first or not last) and metric != TRAIL:
        return 'Select the first and last day.'
    if first and last and last < first:
        first, last = last, first
    target = None
    if metric not in (SEGMENTS, TRAIL) and (form.get('target') or '').strip():
        try:
            target = to_stored(metric, form.get('target'))
            if row is not None and row['metric'] == metric and row['target'] is not None and target == to_stored(metric, to_typed(metric, row['target'])):
                target = row['target']                      # left as the form gave it, rounded: a target set in miles isn't changed by a page in km
        except ValueError:
            return f'Enter the target as a number of {unit_label(metric)}, or leave it blank for "the most wins".'
    if metric == TRAIL:
        default = path[0] if path else (row['name'] if row is not None else 'Trail')
    else:
        default = f"Race: {shapes[0]['name']}" if shapes else describe(metric, sport, target)
    name = (form.get('name') or '').strip()[:80] or default[:80]
    return {'name': name, 'metric': metric, 'sport': sport, 'sports': favourites.dump_set(keys) if metric == TRAIL else None, 'first': first,
            'last': last, 'target': target, 'seg_class': seg_class, 'shapes': shapes, 'trail': path, 'tokens': tokens,
            **({} if suggest else {'friends_invite': 1 if form.get('friendsInvite') else 0})}


def start_challenge(db, rider_id, form):
    """A challenge started here, from the Challenges page's form (name, metric, sport, startDate, endDate, target in the rider's units or blank,
    `tokens`: the ids of the friends' feed tokens it goes to, and `friendsInvite`: they may invite friends of theirs). Returns an error text, or None. Commits."""
    f = read_form(db, rider_id, form)
    if isinstance(f, str):
        return f
    cur = db.execute('''INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, target, mine, joined, segClass, sports, friendsInvite)
                        VALUES (?,?,?,?,?,?,?,?,1,1,?,?,?)''', [secrets.token_hex(8), rider_id, f['name'], f['metric'], f['sport'], f['first'], f['last'],
                                                           f['target'], f['seg_class'], f['sports'], f['friends_invite']])
    db.executemany('INSERT INTO ChallengeInvite (challengeId, tokenId) VALUES (?,?)', [(cur.lastrowid, t) for t in sorted(f['tokens'])])
    if f['shapes']:
        segment_race.set_segments(db, cur.lastrowid, f['shapes'])
        segment_race.notify_leaders(db, send=False, challenge_id=cur.lastrowid)     # the leaders it starts with are no news
    if f['trail']:
        name, line, route_id = f['trail']
        trail.set_trail(db, cur.lastrowid, name, line, route_id)
        trail.queue(db, cur.lastrowid)                  # the parts already done, from the activities here (in the worker)
    nudge.send(db, _concerned(db, cur.lastrowid))
    db.commit()
    return None


def _concerned(db, challenge_id):
    """The friends (Friend.id) whose Headwinds are waiting on news of a challenge: whoever started it, those in it, and for one started here
    those invited; and those we invited to a friend's. Read before a change that removes the rows saying so."""
    c = db.execute('SELECT viaFriendId FROM Challenge WHERE id=?', [challenge_id]).fetchone()
    return {r[0] for r in db.execute('SELECT friendId FROM ChallengeMember WHERE challengeId=?', [challenge_id])} \
        | set(nudge.holding(db, [r[0] for r in db.execute('SELECT tokenId FROM ChallengeInvite WHERE challengeId=?', [challenge_id])])) \
        | {r[0] for r in db.execute("SELECT friendId FROM ChallengeInvitation WHERE kind='out' AND status='open' AND challengeId=?", [challenge_id])} \
        | ({c['viaFriendId']} if c and c['viaFriendId'] else set())


def edit_challenge(db, challenge_id, rider_id, form):
    """Change a challenge started here, from its edit page: the start form's fields. Friends are nudged to sync (services/nudge.py) and get the
    change as the line of the one who started it (store_from_friend); a friend no longer invited who hadn't joined loses the invitation on
    their next complete sync, and one who had joined keeps racing it. Returns an error text, or None. Commits."""
    row = db.execute('SELECT * FROM Challenge WHERE id=? AND mine=1 AND riderId IS ?', [challenge_id, rider_id]).fetchone()
    if row is None:
        return 'You did not start that challenge, thus you cannot change it.'
    f = read_form(db, rider_id, form, row)
    if isinstance(f, str):
        return f
    save(db, row, f)
    return None


def save(db, row, f):
    """A challenge started here (row) becomes f (read_form's fields): its own edit page's, or a suggestion accepted (services/suggestions.py).
    The other suggestions waiting on it are looked at again. Commits."""
    from services import suggestions
    challenge_id = row['id']
    before = _concerned(db, challenge_id)               # one whose invitation this takes back too
    db.execute('UPDATE Challenge SET name=?, metric=?, sport=?, startDate=?, endDate=?, target=?, segClass=?, sports=? WHERE id=?',
               [f['name'], f['metric'], f['sport'], f['first'], f['last'], f['target'], f['seg_class'], f['sports'], challenge_id])
    if 'friends_invite' in f:                           # not in a suggestion's: the switch stays as it is
        db.execute('UPDATE Challenge SET friendsInvite=? WHERE id=?', [f['friends_invite'], challenge_id])
    db.execute('DELETE FROM ChallengeInvite WHERE challengeId=?', [challenge_id])
    db.executemany('INSERT INTO ChallengeInvite (challengeId, tokenId) VALUES (?,?)', [(challenge_id, t) for t in sorted(f['tokens'])])
    if f['shapes']:
        if (row['startDate'], row['endDate'], row['segClass']) != (f['first'], f['last'], f['seg_class']):
            segment_race.restart_marks(db, challenge_id)    # other dates or class: other boards, which are no news
        segment_race.set_segments(db, challenge_id, f['shapes'])
        segment_race.notify_leaders(db, send=False, challenge_id=challenge_id)
    if f['metric'] == TRAIL and (row['startDate'], row['endDate'], row['sports']) != (f['first'], f['last'], f['sports']):
        trail.queue(db, challenge_id)                   # other dates or sports: other activities count
    suggestions.settle(db, challenge_id)
    nudge.send(db, before | _concerned(db, challenge_id))
    db.commit()


def set_joined(db, challenge_id, joined):
    """Join an invitation, leave a friend's challenge, or turn an invitation down (joined False on one never joined). One a friend of its starter
    sent is accepted with challenge_invites.accept, not here. Commits."""
    from services import challenge_invites
    c = db.execute('SELECT mine, joined, viaFriendId FROM Challenge WHERE id=?', [challenge_id]).fetchone()
    if not c or c['mine'] or (joined and challenge_invites.by_a_friend(db, challenge_id)):
        return
    # Joining or leaving changes our line, which everyone in it reads; an invitation turned down concerns only whoever sent it
    tell = _concerned(db, challenge_id) if joined or c['joined'] else {c['viaFriendId']}
    db.execute('UPDATE Challenge SET joined=?, dismissed=? WHERE id=?', [1 if joined else 0, 0 if joined else 1, challenge_id])
    if joined:
        segment_race.resolve(db, challenge_id)            # its segments went while it was turned down (segment_race.drop_orphans)
        segment_race.notify_leaders(db, send=False, challenge_id=challenge_id)
        if db.execute('SELECT 1 FROM ChallengeTrail WHERE challengeId=?', [challenge_id]).fetchone():
            trail.queue(db, challenge_id)                 # our own activities on it now
    else:
        from services import suggestions
        suggestions.left(db, challenge_id)
        if not c['joined']:
            challenge_invites.turn_down(db, challenge_id)
    _tidy(db)
    nudge.send(db, tell)
    db.commit()


def delete_challenge(db, challenge_id):
    """Only one started here: friends drop it from their lists on their next sync (or keep it, if they've joined, without us). Commits."""
    mine = db.execute('SELECT 1 FROM Challenge WHERE id=? AND mine=1', [challenge_id]).fetchone()
    tell = _concerned(db, challenge_id) if mine else ()
    for table in ('ChallengeMember', 'ChallengeInvite'):
        db.execute(f'DELETE FROM {table} WHERE challengeId IN (SELECT id FROM Challenge WHERE id=? AND mine=1)', [challenge_id])
    db.execute('DELETE FROM Challenge WHERE id=? AND mine=1', [challenge_id])
    _tidy(db)
    nudge.send(db, tell)
    db.commit()


def _tidy(db):
    """The race parts of challenges that have gone, and the segments here only for races no race refers to now. Does not commit."""
    from services import challenge_invites
    challenge_invites.settle(db)
    for table in ('ChallengeSegment', 'ChallengeSeen', 'ChallengePerson'):
        db.execute(f'DELETE FROM {table} WHERE challengeId NOT IN (SELECT id FROM Challenge)')
    from services import connect, suggestions
    connect.tidy(db)
    suggestions.tidy(db)
    segment_race.drop_orphans(db)
    trail.forget(db)


def _status(c, today, path=None):
    """'upcoming', 'on' or 'finished'. A challenge with no start has begun, one with no end goes on; a trail is finished too when everyone in
    it has done the whole of it (path: trail.progress)."""
    if c['startDate'] and today.isoformat() < c['startDate']:
        return 'upcoming'
    if c['endDate'] and today.isoformat() > c['endDate']:
        return 'finished'
    return 'finished' if path and path['all_finished'] else 'on'


def challenges(db, rider_id, today=None):
    """The rider's challenges, each with its standings: {id, uid, name, title, icon, status ('upcoming', 'on', 'finished'), mine, joined,
    invitation (a friend's, not joined, not turned down), creator, start, end (None: a trail with no first or last day), days_left (None with
    no end), target_fmt, standings [{name, avatar, value, fmt, pct, me, place, tied, done (reached the target, or finished the trail), finished (a trail:
    the day they did), reached (a total with a target: the day they reached it, or None)}] best first (a segment race's top three), of (how many are on the whole board), my (the rider's own row, or None), leader,
    leaders, tied_with, lead_line and won_line (services/ranking.lead: athletes who are level share a place, and then nobody is the leader), friends_missing (friends in it who have no rider here
    yet: their first sync hasn't finished), race (a segment race's boards), trail (a trail's progress, services/trail.progress), sports
    (a trail's keys, None for every sport), busy (a trail's coverage is still being worked out), can_suggest (a change, to the friend who started
    it), suggestion (the rider's own last one, services/suggestions.mine), friend_invite (an invitation friends sent, challenge_invites.to_answer),
    inviting (the friends the rider can invite and has, challenge_invites.inviting), friends_invite and invited_by_friends (one started here: the
    switch, and who invited whom, challenge_invites.by_friends)}. Invitations turned down are left out. Those
    with no end come first, then by the last day."""
    from services import challenge_invites, suggestions
    today = today or date.today()
    out = []
    for c in db.execute('SELECT * FROM Challenge WHERE riderId IS ? AND dismissed=0 ORDER BY endDate IS NULL DESC, endDate DESC, id DESC',
                        [rider_id]).fetchall():
        last = date.fromisoformat(c['endDate']) if c['endDate'] else None
        people_in = people(db, c)
        rows, race, path = _measure(db, c, people_in, today)
        ranking.mark_ties(rows)
        by = next((d['by'] for d in race['decided'] if d['place'] == 1), None) if race else None
        icon = segment_race.CLASS_ICONS[c['segClass']] if c['segClass'] else GROUP_ICONS.get(c['sport'], GROUP_ICONS['all'])
        if c['metric'] == TRAIL:
            keys = favourites.parse_set(c['sports'])
            icon = '🧭' + (favourites.icons(keys) if keys is not None else '')
        out.append({
            'id': c['id'], 'uid': c['uid'], 'name': c['name'], 'metric': c['metric'], 'sport': c['sport'], 'icon': icon,
            'title': _title({**dict(c), 'segments': len(race['segments']) if race else 0, 'trail': path}), 'race': race, 'trail': path,
            'segClass': c['segClass'], 'sports': favourites.parse_set(c['sports']), 'status': _status(c, today, path),
            'mine': bool(c['mine']), 'joined': bool(c['joined']),
            'invitation': not c['mine'] and not c['joined'], 'creator': c['creatorName'],
            'start': c['startDate'], 'end': c['endDate'], 'days_left': (last - today).days + 1 if last else None,
            'busy': c['metric'] == TRAIL and trail.busy(db, c['id']),
            'target_fmt': fmt(c['metric'], c['target']) if c['target'] else None, 'standings': rows[:CARD_ROWS] if race else rows,
            'of': len(rows), 'my': next((r for r in rows if r['me']), None), **ranking.lead(rows, by),
            'invited': [r[0] for r in db.execute('SELECT t.name FROM ChallengeInvite i JOIN FeedToken t ON t.id = i.tokenId '
                                                 'WHERE i.challengeId=? ORDER BY t.name', [c['id']])] if c['mine'] else [],
            'friends_missing': [p[1] for p in people_in if not p[0]],
            'others': [] if c['mine'] else others(db, c, people_in),
            'can_suggest': suggestions.can_suggest(db, c), 'suggestion': None if c['mine'] else suggestions.mine(db, c),
            'friend_invite': challenge_invites.to_answer(db, c), 'inviting': challenge_invites.inviting(db, c),
            'friends_invite': bool(c['mine'] and c['friendsInvite']), 'invited_by_friends': challenge_invites.by_friends(db, c),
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


def _total(db, c, rider_id, first, last):
    """(a rider's total in a total challenge, the day they reached its target or None)."""
    if c['target'] is None:
        return total(db, rider_id, c['metric'], c['sport'], first, last), None
    return total_and_day(db, rider_id, c['metric'], c['sport'], first, last, c['target'])


def order(s):
    """The sort key of a total challenge's standings, best first: those who reached the target, by day, then the others by total, to the metre or
    the second (a sum's last decimals are no lead). Rows with equal keys share a place."""
    return (0, s['reached'], 0) if s['reached'] else (1, '', -round(s['value']))


def total_standings(db, c, today):
    """A total challenge's standings, as on its card, of those with a rider here."""
    return [s for s in _measure(db, c, people(db, c), today)[0] if s['rider_id']]


def _measure(db, c, people_in, today):
    """The standings for a challenge's card, best first [{name, avatar, value, fmt, pct, me, place, done}], a segment race's boards
    (segment_race.boards) and a trail's progress (services/trail.progress), each None for the other kinds. A race's are on
    points (its card shows the top CARD_ROWS); a trail's, everyone's share of it, the ones who finished first, in the order they did."""
    if c['metric'] == TRAIL:
        path = trail.progress(db, c, people_in, today)
        return (trail.standings(path) if path else []), None, path
    first, last = date.fromisoformat(c['startDate']), date.fromisoformat(c['endDate'])
    if c['metric'] == SEGMENTS:
        race = segment_race.boards(db, c, people_in, today)
        most = len(race['segments']) * segment_race.POINTS[0] or 1
        return [{'name': o['name'], 'avatar': o['avatar'], 'value': o['points'], 'me': o['me'], 'place': o['place'], 'done': False,
                 'fmt': f"{o['points']} pt{'s' if o['points'] != 1 else ''}" + (f" · {o['wins']} won" if o['wins'] else ''),
                 'pct': min(100, round(100 * o['points'] / most))} for o in race['overall']], race, None
    standings = []
    for rid, name, avatar, is_me in people_in:
        v, day = _total(db, c, rid, first, min(last, today)) if rid and first <= today else (0, None)
        standings.append({'name': name, 'avatar': avatar, 'value': v, 'fmt': fmt(c['metric'], v), 'me': is_me, 'done': day is not None,
                          'reached': day, 'rider_id': rid})
    ranking.give_places(standings, order)
    scale = max([c['target'] or 0] + [s['value'] for s in standings]) or 1
    for s in standings:
        s['pct'] = min(100, round(100 * s['value'] / scale))
    return standings, None, None


# ── On the friends feed ──

def feed_lines(db, rider, token_id, zones=None):
    """The 'challenge' lines for a rider's feed, as read with one friend's token: the challenges this rider started and invited that friend to,
    and the ones they joined from a friend. `own` says whether this rider started it, and `friendsInvite`, on those, whether the ones in it may
    invite friends. `invite` is on one joined from a friend, for a friend the rider invited to it (challenge_invites.line_invite). A segment race's line has its class and its segments'
    shapes (segment_race.line_segments, leaving out any in the rider's privacy zones, `zones`); a race left with none isn't sent, and
    neither is a trail of ours that goes into one, to a friend who isn't in it yet."""
    from services import challenge_invites
    out = []
    for c in db.execute('''SELECT * FROM Challenge c WHERE riderId=? AND joined=1
                           AND (mine=0 OR EXISTS (SELECT 1 FROM ChallengeInvite i WHERE i.challengeId = c.id AND i.tokenId=?))''',
                        [rider['id'], token_id]).fetchall():
        line = {'type': 'challenge', 'uid': c['uid'], 'name': c['name'], 'metric': c['metric'], 'sport': c['sport'], 'startDate': c['startDate'],
                'endDate': c['endDate'], 'target': c['target'], 'own': bool(c['mine']),
                'creator': rider['name'] if c['mine'] else c['creatorName']}
        if c['mine']:
            line['people'] = _people_line(db, c, token_id)
            line['friendsInvite'] = bool(c['friendsInvite'])
        else:
            key = _my_key(db, c)
            if key:
                line['inviteKey'] = key
            invite = challenge_invites.line_invite(db, c, token_id)
            if invite:
                line['invite'] = invite
        if c['metric'] == SEGMENTS:
            line['segClass'] = c['segClass']
            line['segments'] = segment_race.line_segments(db, c['id'], zones)
            if not line['segments']:
                continue
        if c['metric'] == TRAIL:
            t = db.execute('SELECT name, distanceM, line FROM ChallengeTrail WHERE challengeId=?', [c['id']]).fetchone()
            if t is None:
                continue
            points = json.loads(t['line'])
            # A zone made after the trail: only a friend who is in it, and so has the line, still gets it (with none, they'd be out of it)
            if c['mine'] and zones and zones.touches(points) and token_id not in joined_tokens(db, c['id']):
                continue
            line['sports'] = favourites.parse_set(c['sports'])
            line['trail'] = {'name': t['name'], 'distanceM': t['distanceM'], 'line': points}
            line['excluded'] = trail.line_excluded(db, c['id'])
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


def sent_details(obj):
    """What a friend's Headwind says a challenge is (its line, or a suggested change to it, services/suggestions.py), checked: {name ('' for none),
    metric, sport, keys (a trail's sports, None for every one), first, last, target, seg_class, shapes (a segment race's, in order)}, or None
    when it isn't one that can be measured."""
    if not isinstance(obj, dict) or not all(isinstance(obj.get(k) or '', str) for k in ('metric', 'sport', 'segClass')):
        return None
    metric, sport = obj.get('metric'), obj.get('sport') or 'all'
    first, last = _date(obj.get('startDate')), _date(obj.get('endDate'))
    seg_class = obj.get('segClass') if metric == SEGMENTS else None
    keys = None
    if metric == TRAIL:
        sent = obj.get('sports')
        if sent is not None:
            keys = [k for k in sent if isinstance(k, str) and favourites.describe(k)] if isinstance(sent, list) else []
            if not keys:
                return None
        sport = trail.group_for(keys)
    if check_kind(metric, sport, seg_class) or (metric != TRAIL and (not first or not last)) or (first and last and last < first):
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
    if metric in (SEGMENTS, TRAIL):
        target = None
    return {'name': str(obj.get('name') or '').strip()[:80], 'metric': metric, 'sport': sport, 'keys': keys, 'first': first, 'last': last,
            'target': target, 'seg_class': seg_class, 'shapes': shapes}


def store_from_friend(db, friend_id, obj, rider_id):
    """One 'challenge' line from a friend's feed. A challenge we have gets the friend as a member; one we don't is an invitation for rider_id
    (the friend sync gives the instance's owner), but only from the friend who started it (`own`), or from one in it who picked us to invite
    (`invite`, services/challenge_invites.py): any other line of a friend in someone else's challenge invites nobody. Details follow the friend who
    started it, or the ones who invite us until we're in it. Returns its uid, or None for a line that isn't valid or isn't for us. Does not commit."""
    from services import challenge_invites
    uid = str(obj.get('uid') or '')
    sent = sent_details(obj)
    if sent is None or not _UID.match(uid):
        return None
    metric, sport, first, last, target = (sent[k] for k in ('metric', 'sport', 'first', 'last', 'target'))
    seg_class, shapes, keys, path = sent['seg_class'], sent['shapes'], sent['keys'], None
    if metric == TRAIL:
        t = obj.get('trail') if isinstance(obj.get('trail'), dict) else {}
        line = trail.clean_line(t.get('line'))
        if line is None:
            return None
        path = (str(t.get('name') or '').strip()[:80] or 'Trail', line)
    stored_keys = favourites.dump_set(keys) if metric == TRAIL else None
    default = path[0] if path else f"Race: {shapes[0]['name']}" if shapes else describe(metric, sport, target)
    name = sent['name'] or default[:80]
    creator = str(obj.get('creator') or '').strip()[:60] or None
    own = bool(obj.get('own'))
    invite = None if own else challenge_invites.clean(obj.get('invite'))
    row = db.execute('SELECT id, mine, joined, viaFriendId, startDate, endDate, segClass, metric, sports FROM Challenge WHERE uid=?', [uid]).fetchone()
    if row is None and not own and not (invite and challenge_invites.room(db, friend_id)):
        return None
    if row is not None and kind(row['metric']) != kind(metric):
        return None                                     # a challenge keeps its kind
    if row is None:
        cur = db.execute('''INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, target, creatorName, viaFriendId, segClass,
                                                   sports) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                         [uid, rider_id, name, metric, sport, first, last, target, creator, friend_id if own else None, seg_class, stored_keys])
        cid = cur.lastrowid
        if shapes:
            segment_race.set_segments(db, cid, shapes, friend_id)
    else:
        cid = row['id']
        via = row['viaFriendId']
        if own and not row['mine'] and not row['joined'] and via is None and challenge_invites.adoptable(db, cid, friend_id):
            via = friend_id                             # friends had invited us, and now its starter has too
            db.execute('UPDATE Challenge SET viaFriendId=? WHERE id=?', [via, cid])
            challenge_invites.drop_request(db, cid)
        # Only the one who started it changes it: 'own' is what the line says of itself, and anyone in the challenge knows its uid
        if ((own and via == friend_id) or (invite and via is None and not row['joined'])) and not row['mine']:
            if shapes and (row['startDate'], row['endDate'], row['segClass']) != (first, last, seg_class):
                segment_race.restart_marks(db, cid)     # other dates or class: other boards, which are no news
            db.execute('UPDATE Challenge SET name=?, metric=?, sport=?, startDate=?, endDate=?, target=?, creatorName=?, segClass=?, sports=? '
                       'WHERE id=?', [name, metric, sport, first, last, target, creator, seg_class, stored_keys, cid])
            if path and (row['startDate'], row['endDate'], row['sports']) != (first, last, stored_keys):
                trail.queue(db, cid)                    # other dates or sports: other activities count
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
    if path:
        # The line stays as it first came, whoever sends it after: its pieces are everyone's coverage here
        if not db.execute('SELECT 1 FROM ChallengeTrail WHERE challengeId=?', [cid]).fetchone():
            trail.set_trail(db, cid, path[0], path[1])
        trail.store_excluded(db, cid, friend_id, obj.get('excluded'))     # their own unticks
    if own and (row is None or (not row['mine'] and via == friend_id)):
        db.execute('UPDATE Challenge SET friendsInvite=? WHERE id=?', [1 if obj.get('friendsInvite') is True else 0, cid])
    challenge_invites.store(db, cid, friend_id, invite)
    joined_now = db.execute('INSERT OR IGNORE INTO ChallengeMember (challengeId, friendId, ref) VALUES (?,?,?)',
                            [cid, friend_id, secrets.token_hex(8)]).rowcount
    if path and joined_now:
        f = db.execute('SELECT riderId FROM Friend WHERE id=?', [friend_id]).fetchone()
        if f and f['riderId']:
            trail.queue(db, cid, [f['riderId']])        # their activities here on it (a first sync's come as they arrive: trail.settle)
    key = obj.get('inviteKey') if isinstance(obj.get('inviteKey'), str) and _KEY.match(obj['inviteKey']) else None
    token_id = None
    if key and row is not None and row['mine']:         # one started here: which of our invite tokens they read it with
        token_id = next((t for t, h in db.execute('SELECT t.id, t.tokenHash FROM ChallengeInvite i JOIN FeedToken t ON t.id = i.tokenId '
                                                  'WHERE i.challengeId=?', [cid]) if invite_key(uid, h) == key), None)
        if token_id is None:
            token_id = _follow_new_token(db, cid, uid, friend_id, key)
    db.execute('UPDATE ChallengeMember SET inviteKey=?, tokenId=? WHERE challengeId=? AND friendId=?', [key, token_id, cid, friend_id])
    if own and (row is None or (not row['mine'] and via == friend_id)):
        _store_people(db, cid, obj.get('people'))       # who is in it, as the friend who started it says
    return uid


def _follow_new_token(db, cid, uid, friend_id, key):
    """A member of a challenge started here whose key matches none of its invite tokens: they read us with another code now (we made them a
    new one, or they set a new one for us on their Friends page). If the token their row last named was invited, it's the same friend, so the
    invitation follows them to the one their key matches, if it could be invited (invitable); else they can't be told apart from someone who
    only heard the uid, and stay unmatched until the starter ticks their code on the edit page. Returns that token's id, or None. Does not
    commit."""
    was = db.execute('SELECT m.tokenId FROM ChallengeMember m JOIN ChallengeInvite i ON i.challengeId = m.challengeId AND i.tokenId = m.tokenId '
                     'WHERE m.challengeId=? AND m.friendId=?', [cid, friend_id]).fetchone()
    if not was:
        return None
    token_id = next((t for t, h in db.execute('SELECT id, tokenHash FROM FeedToken WHERE revokedAt IS NULL AND pending=0 AND shareActivities=1')
                     if invite_key(uid, h) == key), None)
    if token_id is not None:
        db.execute('INSERT OR IGNORE INTO ChallengeInvite (challengeId, tokenId) VALUES (?,?)', [cid, token_id])
    return token_id


def forget_missing(db, friend_id, seen):
    """After a complete sync: the friend is out of every challenge their feed no longer lists, and an invitation that came only from them and was
    never joined goes. Does not commit."""
    from services import challenge_invites
    seen = list(seen)
    challenge_invites.unlisted(db, friend_id, seen)
    marks = ','.join('?' * len(seen)) or "''"
    db.execute(f'''DELETE FROM ChallengeMember WHERE friendId=? AND challengeId IN (SELECT id FROM Challenge WHERE uid NOT IN ({marks}))''',
               [friend_id, *seen])
    db.execute(f'''DELETE FROM Challenge WHERE mine=0 AND joined=0 AND viaFriendId=? AND uid NOT IN ({marks})
                   AND NOT EXISTS (SELECT 1 FROM ChallengeMember m WHERE m.challengeId = Challenge.id)''', [friend_id, *seen])
    _tidy(db)


def forget_friend(db, friend_id):
    """A friend removed: out of every challenge, their invitations gone. Does not commit."""
    from services import challenge_invites, connect, suggestions
    challenge_invites.forget_friend(db, friend_id)
    connect.forget_friend(db, friend_id)
    suggestions.forget_friend(db, friend_id)
    db.execute('DELETE FROM ChallengeMember WHERE friendId=?', [friend_id])
    db.execute('DELETE FROM TrailExclude WHERE friendId=?', [friend_id])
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
