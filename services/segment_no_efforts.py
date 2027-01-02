"""Why a segment has no efforts, for its page. An effort goes from the start to the finish, and is an activity of the segment's own family
(services/segments.match_activity), so a Strava segment up a hill that the athlete only ever ran down stays empty, and so does a ride segment
that was given to runs. The page then says which activities do go along it, and offers a segment the other way (make_reverse) or the other
sport (routes/segments.set_sport)."""
import json
from math import ceil, sqrt

from services import segment_sources, segments as S, tracks, whose
from services import streams as _streams
from services.sports import SEGMENT_FAMILY_LABELS, segment_family

STEP_M = 10                     # a stored line has points only at its bends: the matcher gets one at least this often near the segment
MAX_LINES = 200                 # lines looked at, newest first: a segment on the way out of town can have thousands near it
NOUNS = {'ride': ('ride', 'rides'), 'foot': ('activity on foot', 'activities on foot'), 'swim': ('swim', 'swims'), 'paddle': ('paddle', 'paddles'),
         'wind': ('wind activity', 'wind activities'), 'snow': ('snow activity', 'snow activities'), 'skate': ('skate', 'skates')}


def _reversed(seg, poly):
    """The segment the other way, as a dict: its ends and its line turned round."""
    return {**seg, 'startLat': seg['endLat'], 'startLng': seg['endLng'], 'endLat': seg['startLat'], 'endLng': seg['startLng'],
            'polyline': json.dumps(poly[::-1]), 'elevationGainM': None}


def _steady(line, box, speed):
    """A stored line as streams at a steady speed, with points every STEP_M where it is near the segment (box)."""
    pts, times, t = [line[0]], [0.0], 0.0
    for a, b in zip(line, line[1:]):
        d = S._fast_m(a[0], a[1], b[0], b[1])
        near = tracks.overlaps((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])), box)
        n = max(1, ceil(d / STEP_M)) if near else 1
        for i in range(1, n + 1):
            pts.append([a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n])
            times.append(t + d / speed * i / n)
        t += d / speed
    return {'latlng': {'data': pts}, 'time': {'data': times}}


def along(db, seg):
    """{'other_way': [ids of the segment's own family that go along it from finish to start], 'other_sports': {family: how many go from start to
    finish}, 'capped': True when only the newest MAX_LINES were looked at}. From the stored lines of the shown athletes' activities
    (ActivityTrack.lineHd), by the exact matcher at a believable speed, so no streams are read."""
    out = {'other_way': [], 'other_sports': {}, 'capped': False}
    poly = S.clean_polyline(seg['polyline'])
    reach = S.seg_reach(seg)
    if not poly or not seg['distanceM'] or not reach[0]:
        return out
    seg, own = dict(seg), S.seg_sport(seg)
    back = _reversed(seg, poly)
    box = reach[0]
    looked = 0
    for r in db.execute('SELECT t.activityId, t.cells, t.lineHd, a.sportType FROM ActivityTrack t JOIN Activity a ON a.id = t.activityId '
                        f'WHERE t.minLat <= ? AND t.maxLat >= ? AND t.minLng <= ? AND t.maxLng >= ? AND {whose.shown("a.riderId")} '
                        'ORDER BY a.startDateLocal DESC', [box[1], box[0], box[3], box[2]]):
        fam = segment_family(r['sportType'])
        if fam is None or not r['lineHd'] or not S.can_reach(None, set(r['cells'].split()) if r['cells'] else None, reach):
            continue
        if looked == MAX_LINES:
            out['capped'] = True
            break
        looked += 1
        line = S.clean_polyline(r['lineHd'], max_points=10 ** 6)
        if not line:
            continue
        streams = _steady(line, box, sqrt(S.MIN_SPEED_MPS[fam] * S.MAX_SPEED_MPS[fam]))
        if fam == own:
            if S.match_segment_efforts(streams, back):
                out['other_way'].append(r['activityId'])
        elif S.match_segment_efforts(streams, {**seg, 'sport': fam}):
            out['other_sports'][fam] = out['other_sports'].get(fam, 0) + 1
    return out


def _count(n, fam, capped):
    return f"{'At least ' if capped else ''}{n:,} {NOUNS[fam][n != 1]}"


def reason(db, seg):
    """What the page of a segment with no efforts says: {'rule': what an effort is, 'other_way': a sentence or None, 'reverse_id': the segment
    the other way when there is one, 'other_sports': [(family, sentence)], the commonest first}. None when no activity goes along it."""
    found = along(db, seg)
    n = len(found['other_way'])
    if not n and not found['other_sports']:
        return None
    return {'rule': f'An effort goes from the start to the finish, in the sport of the segment ({SEGMENT_FAMILY_LABELS[S.seg_sport(seg)]}).',
            'other_way': f"{_count(n, S.seg_sport(seg), found['capped'])} went along it from the finish to the start." if n else None,
            'reverse_id': reverse_of(db, seg) if n else None,
            'other_sports': [(f, f"{_count(k, f, found['capped'])} went along it from the start to the finish.")
                             for f, k in sorted(found['other_sports'].items(), key=lambda x: -x[1])]}


def for_phone(db, seg):
    """The reason for the apps (api_v1.segment_detail), which only show it: {'rule', 'reasons': [sentences], 'reverse_id', 'on_web': what the
    athlete can do about it on the web page, or None (a friend's segment, or nothing to do)}. None when no activity goes along it."""
    why = reason(db, seg)
    if not why:
        return None
    can = [*(['make a segment in the other direction'] if why['other_way'] and not why['reverse_id'] else []),
           *(['change the sport of the segment'] if why['other_sports'] else [])]
    return {'rule': why['rule'], 'reasons': [*([why['other_way']] if why['other_way'] else []), *(text for _, text in why['other_sports'])],
            'reverse_id': why['reverse_id'],
            'on_web': f"On the web page of this segment, you can {' or '.join(can)}." if can and segment_sources.ours(seg) else None}


def reverse_of(db, seg):
    """The id of the segment of this family that is this one the other way, or None."""
    poly = S.clean_polyline(seg['polyline'])
    if not poly:
        return None
    back = _reversed(dict(seg), poly)
    for s in db.execute("SELECT * FROM Segment WHERE id <> ? AND COALESCE(sport, 'ride') = ? AND COALESCE(challengeOnly, 0) = 0",
                        [seg['id'], S.seg_sport(seg)]):
        if S.same_segment(back, s) is not None:                # 0.0 is a match
            return s['id']
    return None


def make_reverse(db, seg):
    """Save this segment the other way, as one of ours, and return its id (the one already here, if there is one), or None without a line or an
    activity that goes that way. Its climb is the least of the newest such activities', as services/segments.average_shape takes it: altitude
    noise only adds climb. Matches nothing (queue the scan) and does not commit."""
    here = reverse_of(db, seg)
    if here:
        return here
    ids = along(db, seg)['other_way'][:S.AVERAGE_PASSES]
    if not ids:
        return None
    back = _reversed(dict(seg), S.clean_polyline(seg['polyline']))
    start, end = (back['startLat'], back['startLng']), (back['endLat'], back['endLng'])
    gains = []
    for aid in ids:
        r = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [aid]).fetchone()
        cut = S.shape_from_streams(r[0], start, end) if r and r[0] else None
        if cut and cut[2] is not None and abs(cut[1] - seg['distanceM']) <= S.AVERAGE_LENGTH_TOL * seg['distanceM']:
            gains.append(cut[2])
    tail = ' (other direction)'
    return S.make_strava_segment(db, seg['name'][:200 - len(tail)] + tail, start, end, S.seg_sport(seg), json.loads(back['polyline']),
                                 seg['distanceM'], min(gains) if gains else None, ids[0])
