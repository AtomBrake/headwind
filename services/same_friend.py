"""One friend, one row: whether two links go to the same person's Headwind, whatever address each one uses.

Each Headwind has an id (Settings.headwindId, database step 78), made at random the first time it's asked for (own_id). It travels to friends only,
beside the owner's name: in /api/riders, in the answer to a one-time code, and in the feed's meta line, each of which needs a code. It's in the
database, so it stays the same when the server moves or a backup is restored, and an athlete moved to a Headwind of their own gets a new one
(services/athlete_move). services/credentials.instance_id is another thing: it comes from the signing key, which a move changes.

Two links are the same friend (_same) when they follow the same athlete there (Friend.riderName: a link from when a Headwind could hold several
athletes may follow another one, whose activities are not the owner's), and one of these is true:
  - both Headwinds gave the same id
  - the address is the same but for http or https, a default port, capitals or a slash at the end
  - one of them gave no id (a version before this), and nearly all activities of the one with fewer are also the other's, by their ids there (_shares).

Adding a friend refuses one who is here already (already), before their one-time code is used up. Links that are here twice all the same (from
before this, or from an older Headwind, which can't be told apart until it has synced) are marked after each sync (mark: Friend.sameAs, the
first of them), and the Friends page offers to combine them (combine). A friend's Headwind says its own id, so a dishonest one could claim
another's. That's why nothing is combined without a yes, and the page shows both names and addresses."""
import logging
import re
import secrets
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

_ID = re.compile(r'^[0-9a-f]{32}$')
SHARED_MIN, SHARED_PART = 5, 0.8        # activities two links need in common, and what part of the smaller one's: a few files can be in two people's


def own_id(db):
    """This Headwind's id, made the first time. Commits then."""
    for _ in range(2):
        row = db.execute('SELECT headwindId FROM Settings WHERE id=1').fetchone()
        if row is None or row[0]:
            return row[0] if row else None
        db.execute('UPDATE Settings SET headwindId=? WHERE id=1 AND headwindId IS NULL', [secrets.token_hex(16)])
        db.commit()


def clean(sent):
    """An id another Headwind sent, or None."""
    return sent if isinstance(sent, str) and _ID.match(sent) else None


def sent_by(riders):
    """The id in a /api/riders list, or None from a version before it."""
    return next((clean(r.get('headwind')) for r in riders if isinstance(r, dict) and clean(r.get('headwind'))), None) if isinstance(riders, list) else None


def _place(url):
    """An address to compare: host, port and path; http and https on their default ports are one."""
    try:
        u = urlsplit((url or '').strip())
        port = u.port
    except ValueError:
        return None
    if not u.hostname:
        return None
    return u.hostname.rstrip('.').casefold(), None if port == {'http': 80, 'https': 443}.get(u.scheme.lower()) else port, u.path.rstrip('/')


def _same_athlete(a, b):
    """Two riderNames: None is the owner, whoever that is."""
    return not a or not b or a.casefold() == b.casefold()


def _same(a, b):
    """Whether two links are the same friend, by what they say themselves. a, b: with url, riderName and headwindId."""
    if not _same_athlete(a['riderName'], b['riderName']):
        return False
    return bool(a['headwindId'] and a['headwindId'] == b['headwindId']) or (_place(a['url']) is not None and _place(a['url']) == _place(b['url']))


def already(db, url, rider_name=None, headwind_id=None, but=None):
    """The Friend who is here already at this address, or with this id, or None. but: a Friend.id to leave out, whose connection is being changed."""
    new = {'url': url, 'riderName': rider_name, 'headwindId': headwind_id}
    return next((f for f in db.execute('SELECT * FROM Friend ORDER BY id').fetchall() if f['id'] != but and _same(f, new)), None)


def refusal(friend):
    """Why they can't be added again, and what to do instead."""
    return (f"This is the Headwind of {friend['name']}, who is already your friend. To change the address or use a new code, "
            f"select Edit adjacent to {friend['name']} on the Friends page.")


# ── Links that are here twice ──

def _shares(db, a, b, ids):
    """Whether two links bring the same activities, by their ids on the friend's Headwind. ids: the ones read so far, by Friend.id."""
    if not a['riderId'] or not b['riderId'] or (a['headwindId'] and b['headwindId']):
        return False                                    # two ids that differ: two Headwinds
    if not _same_athlete(a['riderName'], b['riderName']):
        return False
    for f in (a, b):
        if f['id'] not in ids:
            ids[f['id']] = {r[0].removeprefix(f"f{f['id']}_") for r in db.execute('SELECT id FROM Activity WHERE riderId=?', [f['riderId']])}
    one, other = ids[a['id']], ids[b['id']]
    common = len(one & other)
    return common >= SHARED_MIN and common >= SHARED_PART * min(len(one), len(other))


def mark(db):
    """Friend.sameAs for every friend: the first link to the same Headwind, or NULL. Does not commit."""
    friends = db.execute('SELECT * FROM Friend ORDER BY id').fetchall()
    firsts, ids = [], {}
    for f in friends:
        first = next((o for o in firsts if _same(o, f) or _shares(db, o, f, ids)), None)
        if first is None:
            firsts.append(f)
        same_as = first['id'] if first is not None else None
        if f['sameAs'] != same_as:
            db.execute('UPDATE Friend SET sameAs=? WHERE id=?', [same_as, f['id']])


def groups(db):
    """The friends who are here more than once, for the Friends page: [[Friend rows of one person, the one combine keeps first]]."""
    by_first = {}
    for f in db.execute('SELECT * FROM Friend WHERE sameAs IS NOT NULL ORDER BY id').fetchall():
        by_first.setdefault(f['sameAs'], []).append(f)
    out = []
    for first, rest in by_first.items():
        lead = db.execute('SELECT * FROM Friend WHERE id=?', [first]).fetchone()
        rows = ([lead] if lead else []) + rest
        if len(rows) > 1:
            out.append(sorted(rows, key=lambda f: _worth(db, f), reverse=True))
    return out


def _worth(db, f):
    """Which link to keep: the one that challenges came by (their starter knows us by its code), then the one with the most activities, then the
    one synced last, then the oldest."""
    return (db.execute('SELECT COUNT(*) FROM Challenge WHERE viaFriendId=? AND dismissed=0', [f['id']]).fetchone()[0],
            db.execute('SELECT COUNT(*) FROM Activity WHERE riderId=?', [f['riderId']]).fetchone()[0], f['lastSynced'] or '', -f['id'])


def combine(db, friend_id):
    """Make one friend of the links that are the same as this one. What came by the others (challenges, invitations, requests, segments, the
    codes they hold) goes to the one kept; the second copies of their activities go. Returns the Friend kept, or None when they aren't here
    twice. Commits."""
    from routes.friends import remove_friend
    group = next((g for g in groups(db) if friend_id in [f['id'] for f in g]), None)
    if not group:
        return None
    keep = group[0]
    for f in group[1:]:
        _hand_over(db, f['id'], keep['id'])
        remove_friend(db, f['id'])
    mark(db)
    db.commit()
    log.info('Friends: combined %d links to "%s"', len(group), keep['name'])
    return keep


def _hand_over(db, old, new):
    """What names one friend names the other from now on. Both are the same Headwind, so its own ids (a segment's there, an invitation's) stay
    right. Their activities, and who is in which challenge, the kept link has of its own. Does not commit."""
    # OR IGNORE where the two can have the same one already: remove_friend then drops the second
    for table, col in (('SegmentSource', 'friendId'), ('SegmentDeletedSource', 'friendId'), ('Segment', 'friendId'), ('ChallengeSegment', 'sourceFriendId'), ('Challenge', 'viaFriendId'),
                       ('ChallengeInvitation', 'friendId'), ('ChallengeSuggestion', 'friendId'), ('ConnectRequest', 'viaFriendId'),
                       ('ConnectRequest', 'friendId'), ('FeedToken', 'friendId')):
        db.execute(f'UPDATE OR IGNORE {table} SET {col}=? WHERE {col}=?', [new, old])
    db.execute('DELETE FROM SharedFood WHERE friendId=?', [old])
