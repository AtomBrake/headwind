"""Our segments as one file to send to anyone (email, chat, a forum post), and such a file read in on another Headwind, with no link between
the two. The Segments page's **Export or import** (routes/segments.py: file_page, export_file, import_file).

The file is JSON: {"format": "headwind-segments", "version": 1, "segments": [...]}, a segment to a line, each with KEYS: its name, its family
(services/sports.SEGMENT_FAMILIES), its ends, length, climb and line ([[lat, lng], ...], or null when it has none). Nothing says who made it,
when, or on what: no ids, dates, efforts, activities or athlete. A new optional key doesn't need a new VERSION, as a reader ignores the keys
it doesn't know; a change an older reader would get wrong does, and it then refuses the file.

Export: only ours (segment_sources.ours), without the private ones, and without those any part of whose line is in a privacy zone, unless
they're asked for. The friends' feed leaves out only those that start or end in a zone; a file can go to anyone, so the page lists every one
that touches a zone before it's made.

Import: the file is untrusted. MAX_BYTES and MAX_SEGMENTS cap it, and what isn't such a file at all, or is of another version, is refused
whole (BadFile). Then each segment is checked by itself (check), with the checks a friend's segment gets (segment_sources.clean_line) and a
line that has to fit its ends and length, so one that is wrong is left out and said so, and the rest come in. One that's here already
(segment_sources.find_same), ours or a friend's, or that came earlier in the file, is skipped. The others are ours, private if new segments
start private, and are matched against the activities in the background, those alone (routes/segments.queue_scan). Comparing two long lines
takes tens of milliseconds, so a file made of nothing but nearly the same line would take hours: no more than MAX_SAME_ENDS are taken
between the same two places, and what isn't compared after COMPARE_S is left for another go."""
import json
import time
import unicodedata

from services import privacy_zones, segment_sources
from services.segments import MIN_SEGMENT_M, TOLERANCE_M, _haversine, _path_length_m, clean_polyline, recover_polyline, seg_sport, valid_coord
from services.sports import SEGMENT_FAMILIES

FORMAT = 'headwind-segments'
VERSION = 1
MAX_BYTES = 10 * 1024 ** 2
MAX_SEGMENTS = 1000
KEYS = ('name', 'family', 'startLat', 'startLng', 'endLat', 'endLng', 'distanceM', 'elevationGainM', 'polyline')
MAX_LENGTH_M = 1_000_000
ENDS_M = 200            # a line starts and finishes within this of its segment's ends (41 m at most in real data)
LENGTH_RATIO = (0.5, 2)  # a segment's length over its line's (0.99 to 1.05 in real data)
MAX_SAME_ENDS = 25      # segments of a kind with the same start and finish (siblings: a hill has a few lines down it)
COMPARE_S = 15          # seconds spent comparing: the database is held meanwhile, and other writers wait 30 for it


class BadFile(ValueError):
    """The whole file is refused; the message is fit to show."""


class BadSegment(ValueError):
    """One segment is left out; the message says why, after its name: "its line is broken"."""


def clean_name(name):
    """A segment's name on one line, without control characters or half a surrogate pair (which SQLite can't store); 'Segment' for none."""
    if not isinstance(name, str):
        return 'Segment'
    name = ' '.join(name[:1000].split())
    return ''.join(c for c in name if unicodedata.category(c) not in ('Cc', 'Cs'))[:200].strip() or 'Segment'


def check(obj):
    """One segment of a file, checked: the segment_sources.FIELDS (its line as JSON text), as a row has them. Raises BadSegment."""
    if not isinstance(obj, dict):
        raise BadSegment('it is not a segment')
    if obj.get('family') not in SEGMENT_FAMILIES:       # never guessed: a kind a newer Headwind has mustn't become a ride segment
        raise BadSegment('this Headwind does not know its type')
    line = obj.get('polyline')
    if line is not None and not (isinstance(line, list) and clean_polyline(line)):
        raise BadSegment('its line is damaged')
    s = segment_sources.clean_line({**{k: obj.get(k) for k in KEYS}, 'name': clean_name(obj.get('name')), 'id': 0})
    if not s:
        raise BadSegment('its start or finish is not on the map')
    ends = (s['startLat'], s['startLng']), (s['endLat'], s['endLng'])
    shape = json.loads(s['polyline']) if s['polyline'] else None
    along = _path_length_m(shape) if shape else _haversine(*ends[0], *ends[1])
    dist = s['distanceM'] or (along if shape else 0)
    if not MIN_SEGMENT_M <= dist <= MAX_LENGTH_M:
        raise BadSegment('it has no length, or a length that is not possible')
    if shape and (_haversine(*shape[0], *ends[0]) > ENDS_M or _haversine(*shape[-1], *ends[1]) > ENDS_M):
        raise BadSegment('its line does not go from its start to its finish')
    if dist < LENGTH_RATIO[0] * along or (shape and dist > LENGTH_RATIO[1] * along):
        raise BadSegment('its length is different from the length of its line')
    gain = s['elevationGainM']
    return {**{k: s[k] for k in segment_sources.FIELDS}, 'distanceM': dist, 'elevationGainM': gain if gain is not None and 0 <= gain <= dist else None}


# ── Export ──

def mine(db):
    """Every segment of ours, by name: [{'id', 'name', 'family', 'private', 'zone' (some of its line is in a privacy zone), 'entry' (what the
    file has for it), 'why' (it can't go in one: check's reason, else None)}]."""
    zones = privacy_zones.Hider(db.execute('SELECT * FROM PrivacyZone').fetchall())
    out = []
    for s in db.execute('SELECT * FROM Segment WHERE friendId IS NULL AND COALESCE(challengeOnly, 0) = 0 ORDER BY name COLLATE NOCASE, id').fetchall():
        shape = clean_polyline(s['polyline']) or recover_polyline(db, s)
        entry = {'name': clean_name(s['name']), 'family': seg_sport(s), 'startLat': s['startLat'], 'startLng': s['startLng'], 'endLat': s['endLat'],
                 'endLng': s['endLng'], 'distanceM': s['distanceM'], 'elevationGainM': s['elevationGainM'], 'polyline': shape}
        why = None
        try:                                            # what leaves here comes in there
            ok = check(entry)
            entry = {k: json.loads(ok[k]) if k == 'polyline' and ok[k] else ok[k] for k in KEYS}
        except BadSegment as e:
            why = str(e)
        line = [(entry['startLat'], entry['startLng']), *(shape or []), (entry['endLat'], entry['endLng'])]
        out.append({'id': s['id'], 'name': entry['name'], 'family': entry['family'], 'private': bool(s['private']), 'why': why,
                    'zone': bool(zones) and not why and zones.touches(line), 'entry': entry})
    return out


def chosen(segs, family=None, private=False, zones=False):
    """Those of mine() that go in the file: of one family or all, the private ones and the ones touching a privacy zone only when asked for."""
    return [s for s in segs if not s['why'] and (not family or s['family'] == family) and (private or not s['private']) and (zones or not s['zone'])]


def dump(segs):
    """The file, as bytes, for some of mine(). Raises BadFile when an import would refuse it: none, or too many."""
    if not segs:
        raise BadFile('There are no segments to export for that selection.')
    lines = ',\n'.join(json.dumps(s['entry'], ensure_ascii=False, separators=(',', ':'), allow_nan=False) for s in segs)
    data = f'{{"format":"{FORMAT}","version":{VERSION},"segments":[\n{lines}\n]}}\n'.encode('utf-8')
    if len(segs) > MAX_SEGMENTS or len(data) > MAX_BYTES:
        raise BadFile(f'That is too many for one file. The maximum is {MAX_SEGMENTS:,} segments and {MAX_BYTES // 1024 ** 2} MB. Export one type '
                      'at a time.')
    return data


# ── Import ──

def _exact(s):
    """What two copies of a segment have in common when neither has changed since: found again without comparing their lines. Rounded as a
    file has them: a segment drawn by hand is stored as the browser sent it."""
    ends = valid_coord(s['startLat'], s['startLng']), valid_coord(s['endLat'], s['endLng'])
    return s['family'], s['distanceM'], json.dumps([*ends, clean_polyline(s['polyline'])])


def _here(db):
    """{_exact: id} of the segments here, but the ones only for a race; of two the same, ours, then the oldest."""
    rows = db.execute("SELECT *, COALESCE(sport, 'ride') AS family FROM Segment WHERE COALESCE(challengeOnly, 0) = 0 AND polyline IS NOT NULL "
                      'ORDER BY friendId IS NULL, id DESC')
    return {_exact(s): s['id'] for s in rows}


def _crowded(db, s):
    """Whether MAX_SAME_ENDS segments of its kind already go from its start to its finish."""
    near = sum(_haversine(s['startLat'], s['startLng'], g['startLat'], g['startLng']) < 2 * TOLERANCE_M
               and _haversine(s['endLat'], s['endLng'], g['endLat'], g['endLng']) < 2 * TOLERANCE_M for g in segment_sources._near(db, s))
    return near >= MAX_SAME_ENDS


def load(data):
    """The segments in a file (bytes), each still to be checked. Raises BadFile."""
    if len(data) > MAX_BYTES:
        raise BadFile(f'That file is too large. The maximum for a segment file is {MAX_BYTES // 1024 ** 2} MB.')
    try:
        doc = json.loads(data.decode('utf-8-sig'))
    except (ValueError, RecursionError):                # not text, not JSON, cut short, or nested without end
        raise BadFile('That is not a Headwind segment file, or a part of it is missing.') from None
    if not isinstance(doc, dict) or doc.get('format') != FORMAT:
        raise BadFile('That is not a Headwind segment file.')
    version = doc.get('version')
    if type(version) is not int or version != VERSION:
        newer = type(version) is int and version > VERSION
        raise BadFile('That file is from a newer Headwind than this one. Update this one, then import it.' if newer
                      else 'This Headwind does not know the version of that file.')
    segs = doc.get('segments')
    if not isinstance(segs, list) or not segs:
        raise BadFile('There are no segments in that file.')
    if len(segs) > MAX_SEGMENTS:
        raise BadFile(f'That file has {len(segs):,} segments. The maximum for one file is {MAX_SEGMENTS:,}.')
    return segs


def add(db, data):
    """Import a file: {'added': [{'id', 'name', 'family'}], 'existing': [{'id', 'name', 'family', 'here' (its name here), 'friend' (only a
    friend's)}], 'rejected': [{'n' (its place in the file), 'name', 'why'}], 'private', 'job' (the one matching those added, or None)}. All of
    it goes in at once, with the job. Raises BadFile. Commits."""
    from routes.segments import queue_scan
    good, rejected = [], []
    for n, obj in enumerate(load(data), 1):
        try:
            good.append((n, check(obj)))
        except BadSegment as e:
            rejected.append({'n': n, 'name': clean_name(obj.get('name')) if isinstance(obj, dict) else 'Segment', 'why': str(e)})
    added, existing, job = [], [], None
    db.commit()
    db.execute('BEGIN IMMEDIATE')                       # looked up and added in one go, so the same file sent twice can't add a segment twice
    try:
        private = segment_sources.starts_private(db)
        exact, until = _here(db), time.monotonic() + COMPARE_S
        for n, s in good:
            sid = exact.get(_exact(s))
            if sid is None and time.monotonic() > until:
                rejected.append({'n': n, 'name': s['name'], 'why': ('there was not enough time to compare it with the segments here. Import the '
                                                                    'file again to add it')})
                continue
            if sid is None:
                sid = segment_sources.find_same(db, s)
            if sid is not None:
                here = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
                existing.append({'id': sid, 'name': s['name'], 'family': s['family'], 'here': here['name'], 'friend': not segment_sources.ours(here)})
                continue
            if _crowded(db, s):
                rejected.append({'n': n, 'name': s['name'], 'why': 'there are already too many segments from its start to its finish'})
                continue
            sid = segment_sources.add_ours(db, s, private)
            if s['polyline']:
                exact[_exact(s)] = sid
            added.append({'id': sid, 'name': s['name'], 'family': s['family']})
        if added:
            job = queue_scan(db, [a['id'] for a in added])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {'added': added, 'existing': existing, 'rejected': sorted(rejected, key=lambda r: r['n']), 'private': bool(private), 'job': job}
