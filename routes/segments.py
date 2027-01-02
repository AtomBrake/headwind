import json
import logging

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, url_for

from database import get_db, query_db
from services import (features, jobs, nudge, segment_compare, segment_deleted, segment_file, segment_no_efforts, segment_race, segment_sources,
                      whose)
from services.segments import (scan_all_activities, scan_activity_against_segments, _refresh_prs,
                               clean_polyline, lap_numbers, recover_polyline, seg_sport, valid_coord, MIN_SEGMENT_M)
from services.sports import (CLASS_ICONS, CLASS_LABELS, SEGMENT_FAMILIES, SEGMENT_FAMILY_ICONS, SEGMENT_FAMILY_LABELS, SEGMENT_FAMILY_SPORTS,
                             class_sql, ebike_sql, family_of, rate_style)

log = logging.getLogger(__name__)

bp = Blueprint('segments', __name__)

SCAN_JOB = 'segment_scan'


def queue_scan(db, ids=None):
    """Match segments (ids, or every one) against the activities in the worker (_scan_job), so the page that asked comes straight back: a big
    history takes seconds to minutes. Each new or changed segment gets a job of its own; all of them only once at a time. Returns the job id,
    or None when every segment is already being matched."""
    return jobs.enqueue(db, SCAN_JOB, {'segments': list(ids)} if ids else {}, once=not ids)


def scanning(db, sid):
    """The job matching segment sid (or every segment), queued or running, as a dict; None when there is none."""
    for job in (jobs._row(r) for r in db.execute("SELECT * FROM Job WHERE kind=? AND state IN ('queued', 'running') ORDER BY id", [SCAN_JOB])):
        if not job['args'].get('segments') or sid in job['args']['segments']:
            return job
    return None


@jobs.handler(SCAN_JOB)
def _scan_job(job):
    """services/segments.scan_all_activities for the segments in args (all when none), with its progress on Settings → Status and logs."""
    from services import tasks
    db = get_db()
    ids = job['args'].get('segments')
    if ids:
        rows = db.execute(f"SELECT id, name FROM Segment WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
        if not rows:
            return                                      # deleted before its turn came
        ids = [r['id'] for r in rows]
        label = f'Matching the segment "{rows[0]["name"]}"' if len(rows) == 1 else f'Matching {len(rows)} segments'
    else:
        label = 'Matching every segment'
    with tasks.run(db, 'segment_scan', label) as t:

        def on_batch(done, total):
            tasks.progress(db, t.id, done, total)
            jobs.progress(db, job['id'], done=done, total=total)        # for the page an import of a file is followed on
        scan_all_activities(db, ids or None, on_batch=on_batch)
        where = f" WHERE segmentId IN ({','.join('?' * len(ids))})" if ids else ''
        n = db.execute(f'SELECT COUNT(*) FROM SegmentEffort{where}', ids or []).fetchone()[0]
        t.result = f"{n:,} effort{'' if n == 1 else 's'} found"
        jobs.progress(db, job['id'], text=t.result)


import math as _math
from services import streams as _streams

_TIER_ORDER  = ['Easy', 'Moderate', 'Hard', 'Very Hard', 'Brutal']
_TIER_COLOUR = {
    'Easy':      'var(--success)',
    'Moderate':  'var(--info)',
    'Hard':      'var(--warning)',
    'Very Hard': 'var(--danger)',
    'Brutal':    'var(--c-violet)',
}
_TIER_BUMP = {'Brutal': 2.0, 'Very Hard': 1.0, 'Hard': 0.5, 'Moderate': 0.25}


def _base_tier(dist_m, elev_m):
    """Geometry-only score → tier index (0-4)."""
    if not dist_m or not elev_m or dist_m <= 0 or elev_m <= 0:
        return None
    gradient_pct = (elev_m / dist_m) * 100
    elev_ft      = elev_m * 3.28084
    score        = elev_ft * gradient_pct
    if score < 200:  return 0
    if score < 700:  return 1
    if score < 1500: return 2
    if score < 3000: return 3
    return 4


def _haversine_simple(la1, lo1, la2, lo2):
    R = 6_371_000
    f1, f2 = _math.radians(la1), _math.radians(la2)
    dp = _math.radians(la2 - la1)
    dl = _math.radians(lo2 - lo1)
    a  = _math.sin(dp/2)**2 + _math.cos(f1)*_math.cos(f2)*_math.sin(dl/2)**2
    return 2 * R * _math.atan2(_math.sqrt(a), _math.sqrt(1 - a))


def _contained_in(child, parent_polyline, tol=40):
    """Return True if child's start and end both lie on parent_polyline in order."""
    if not parent_polyline:
        return False
    start_idx = end_idx = None
    for i, (lat, lng) in enumerate(parent_polyline):
        if start_idx is None and _haversine_simple(lat, lng, child['startLat'], child['startLng']) < tol:
            start_idx = i
        if start_idx is not None and _haversine_simple(lat, lng, child['endLat'], child['endLng']) < tol:
            end_idx = i
            break
    return start_idx is not None and end_idx is not None and end_idx > start_idx


def _difficulty(seg, all_segs):
    """
    Returns (label, colour, sub_segments) where sub_segments is a list of
    (name, label) for each segment contained within this one.
    Tier is bumped up for each contained segment based on its difficulty.
    """
    base = _base_tier(seg['distanceM'], seg['elevationGainM'])
    if base is None:
        return None, None, []

    # Parse this segment's polyline for containment checks
    try:
        polyline = json.loads(seg['polyline']) if seg['polyline'] else []
    except Exception:
        polyline = []

    sub_segs = []
    bump     = 0.0
    for other in all_segs:
        if other['id'] == seg['id']:
            continue
        other_base = _base_tier(other['distanceM'], other['elevationGainM'])
        if other_base is None:
            continue
        other_label = _TIER_ORDER[other_base]
        if _contained_in(other, polyline):
            sub_segs.append((other['name'], other_label, _TIER_COLOUR[other_label]))
            bump += _TIER_BUMP.get(other_label, 0)

    final = min(4, int(base + bump))
    label = _TIER_ORDER[final]
    return label, _TIER_COLOUR[label], sub_segs


def segment_difficulty(seg, family):
    """_difficulty against the other segments of its family."""
    return _difficulty(seg, query_db("SELECT * FROM Segment WHERE COALESCE(sport, 'ride') = ? AND COALESCE(challengeOnly, 0) = 0", [family]))


def only_asked(family, value):
    """The leaderboard filter on ride segments (?only=bike / ebike): pedal or e-bike efforts only. None shows every effort, and is all there is on foot."""
    return value if family == 'ride' and value in ('bike', 'ebike') else None


def _only_links(endpoint, only, counts=None, **kw):
    """The All / Bike / E-bike chips, each a link to the same page with ?only= set. `counts` is {class: efforts} when the chips show them."""
    out = []
    for value, label, icon in ((None, 'All', '🚴⚡'), ('bike', CLASS_LABELS['bike'], CLASS_ICONS['bike']), ('ebike', CLASS_LABELS['ebike'], CLASS_ICONS['ebike'])):
        n = None if counts is None else (sum(counts.values()) if value is None else counts.get(value, 0))
        out.append({'label': label, 'icon': icon, 'active': only == value, 'n': n, 'href': url_for(endpoint, only=value, **kw)})
    return out


def family_asked(value):
    """The family of segments that ?sport= asks for, or None. run: a bookmark from before 0.7.3."""
    return 'foot' if value == 'run' else (value if value in SEGMENT_FAMILIES else None)


def listing(db, family, only):
    """(segments, kom_map, held) of one family for the Segments page and the apps' list (api_v1.segment_list), newest first. Every segment of
    the family is there, whoever has efforts on it: a friend's segment that only they have done too. Its effort_count, best_secs and pr_date
    count the efforts of the request's own rider (whose.rider_id) that the filter (only) keeps. kom_map: {segment id: [the fastest, several
    when they tie]}, and held: segment_sources.holders."""
    keep = class_sql(only)
    segs = query_db(f'''
        SELECT s.*,
               SUM(CASE WHEN a.riderId = :me AND {keep} THEN 1 ELSE 0 END) AS effort_count,
               MIN(CASE WHEN a.riderId = :me AND {keep} THEN e.elapsedSecs END) AS best_secs,
               MAX(CASE WHEN a.riderId = :me AND e.isPR=1 AND {keep} THEN e.activityDate END) AS pr_date
        FROM Segment s
        LEFT JOIN SegmentEffort e ON e.segmentId = s.id
        LEFT JOIN SegActivity a ON a.id = e.activityId
        LEFT JOIN Bike b ON b.id = a.bikeId
        WHERE COALESCE(s.sport, 'ride') = :family AND COALESCE(s.challengeOnly, 0) = 0
        GROUP BY s.id
        ORDER BY s.createdAt DESC
    ''', {'me': whose.rider_id(), 'family': family})
    # Fetch all KOM holders per segment (handles ties), among the efforts the filter keeps
    kom_map = {}
    for seg in segs:
        best = db.execute(f'''
            SELECT MIN(e.elapsedSecs) as t FROM SegmentEffort e JOIN SegActivity a ON a.id = e.activityId LEFT JOIN Bike b ON b.id = a.bikeId
            WHERE e.segmentId=? AND {keep} AND {whose.shown('a.riderId')}
        ''', [seg['id']]).fetchone()
        if best and best['t']:
            koms = query_db(f'''
                SELECT DISTINCT r.id AS rider_id, r.name AS rider_name, r.avatarPath AS rider_avatar,
                                r.isDefault AS rider_is_default
                FROM SegmentEffort e
                JOIN SegActivity a ON a.id = e.activityId
                LEFT JOIN Bike b ON b.id = a.bikeId
                LEFT JOIN Rider r ON r.id = a.riderId
                WHERE e.segmentId=? AND e.elapsedSecs=? AND {keep} AND {whose.shown('a.riderId')}
            ''', [seg['id'], best['t']])
            if koms:
                kom_map[seg['id']] = koms
    return segs, kom_map, segment_sources.holders(db, [s['id'] for s in segs])      # who has each: "Yours and Sam's", "From Sam and Alex"


def family_tabs(db, sport):
    """The sports of the Segments page, [{family, label, icon, n}]. Ride and on foot always; the other families once they have a segment (or
    one is asked for), so a rider who only rides sees two tabs."""
    counts = {r[0]: r[1] for r in db.execute("SELECT COALESCE(sport, 'ride'), COUNT(*) FROM Segment WHERE COALESCE(challengeOnly, 0) = 0 GROUP BY 1")}
    return [{'family': f, 'label': SEGMENT_FAMILY_LABELS[f], 'icon': SEGMENT_FAMILY_ICONS[f], 'n': counts.get(f, 0)} for f in SEGMENT_FAMILIES
            if f in ('ride', 'foot') or counts.get(f) or f == sport]


@bp.route('/segments')
def index():
    sport = request.args.get('sport')
    only = request.args.get('only')
    if sport == 'eride':                                # a bookmark from 0.7.3, when e-bike rides had segments of their own
        sport, only = 'ride', 'ebike'
    sport = family_asked(sport) or 'ride'
    only = only_asked(sport, only)
    db = get_db()
    segs, kom_map, held = listing(db, sport, only)
    tabs = family_tabs(db, sport)
    only_links = _only_links('segments.index', only, sport='ride') if sport == 'ride' else []
    # The map's Whose boxes: Mine, when any listed is ours, and each friend who sends any of them; none when everything listed is ours
    friends = sorted({f for h in held.values() for f in h['friends']}, key=lambda f: f[1].lower())
    whose_boxes = ([('me', 'Mine')] if any(h['mine'] for h in held.values()) else []) + [(f'f{i}', f'{n}’s') for i, n in friends]
    return render_template('segments.html', segments=segs, kom_map=kom_map, sport=sport, tabs=tabs, only=only, only_links=only_links,
                           family_sports=SEGMENT_FAMILY_SPORTS[sport], any_deleted=segment_deleted.any_listed(db),
                           held=held, whose_boxes=whose_boxes if friends else [], page={'sport': sport, **_centre()})


def _centre():
    """Where the map starts before the lines arrive: the middle of the activities shown, else Britain."""
    c = query_db(f'SELECT AVG(startLat) AS lat, AVG(startLng) AS lng FROM Activity WHERE startLat IS NOT NULL AND startLng IS NOT NULL '
                 f'AND {whose.shown()}', one=True)
    return {'lat': (c['lat'] if c and c['lat'] else 54.0), 'lng': (c['lng'] if c and c['lng'] else -2.0)}


MAP_TOL_M = 4           # how far the overview's line may stray from the segment's: a short segment keeps its bends


@bp.route('/segments/lines')
def lines():
    """{lines: {id: [[lat, lng], ...]}, straight: [id, ...]} for the Segments page's map: each segment of the family (?sport=, ride by default)
    simplified to MAP_TOL_M and rounded to 5 places (about a metre). One with no shape stored is its start and finish, listed in straight, which
    the map draws dashed."""
    from services import tracks
    sport = family_asked(request.args.get('sport')) or 'ride'
    out, straight = {}, []
    for s in get_db().execute("SELECT id, startLat, startLng, endLat, endLng, polyline FROM Segment "
                              "WHERE COALESCE(sport, 'ride') = ? AND COALESCE(challengeOnly, 0) = 0", [sport]):
        pts = clean_polyline(s['polyline']) if s['polyline'] else None
        if not pts:
            a, b = valid_coord(s['startLat'], s['startLng']), valid_coord(s['endLat'], s['endLng'])
            if not (a and b):
                continue
            pts = [a, b]
            straight.append(s['id'])
        out[s['id']] = [[round(p[0], 5), round(p[1], 5)] for p in tracks.simplify(pts, MAP_TOL_M)]
    return jsonify(lines=out, straight=straight)


@bp.route('/segments/create', methods=['POST'])
def create():
    db = get_db()
    name = (request.form.get('name') or '').strip() or 'My Segment'
    try:
        start_lat   = float(request.form['startLat'])
        start_lng   = float(request.form['startLng'])
        end_lat     = float(request.form['endLat'])
        end_lng     = float(request.form['endLng'])
        distance_m  = float(request.form.get('distanceM') or 0)
        activity_id = request.form.get('activityId') or None
        sport       = request.form.get('sport')
        polyline    = request.form.get('polyline') or None
        if not valid_coord(start_lat, start_lng) or not valid_coord(end_lat, end_lng):
            abort(400)
        if 0 < distance_m < MIN_SEGMENT_M:
            abort(400)                                  # a start and end picked on the same spot: every effort would be a second or two
        shape = clean_polyline(polyline)
        polyline = json.dumps(shape) if shape else None
        elev_gain   = request.form.get('elevGainM')
        elev_gain   = float(elev_gain) if elev_gain else None
    except (KeyError, ValueError):
        abort(400)
    # The family is the activity's own (a segment made on a walk is a foot segment, on any outdoor ride a ride segment); the form's value is only
    # used when there is no activity to ask.
    from services import friend_rides
    if activity_id and friend_rides.friend_of(db, activity_id):
        abort(403)                                      # made on their instance, and it comes here with their segments
    fam = family_of(db, activity_id) if activity_id else None
    if fam is None and activity_id and db.execute('SELECT 1 FROM Activity WHERE id=?', [activity_id]).fetchone():
        abort(400)                                      # an indoor ride, a pool swim, ...: no segments
    sport = fam or seg_sport({'sport': sport})

    db.execute('''
        INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM,
                             sourceActivityId, polyline, elevationGainM, sport, private)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    ''', [name, start_lat, start_lng, end_lat, end_lng, distance_m,
          activity_id, polyline, elev_gain, sport, segment_sources.starts_private(db)])
    db.commit()

    seg_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
    queue_scan(db, [seg_id])                            # its efforts on the activities already here, found in the background

    return redirect(url_for('segments.detail', sid=seg_id))


def load_segment(db, sid):
    """(segment row, map data {start, end, shape}) for the segment page and the phone's (api_v1.segment_detail), or (None, None). Works out
    and saves the climb of a segment from before it was kept, and the line of one whose stored line is bad."""
    seg = query_db('SELECT * FROM Segment WHERE id=?', [sid], one=True)
    if not seg:
        return None, None

    # Auto-compute elevation gain for segments created before this field existed
    if seg['elevationGainM'] is None and seg['sourceActivityId']:
        try:
            src = db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [seg['sourceActivityId']]).fetchone()
            if src and src['streams']:
                s = json.loads(src['streams'])
                latlng = (s.get('latlng') or {}).get('data') or []
                alt    = (s.get('altitude') or {}).get('data') or []
                if latlng and alt:
                    n = min(len(latlng), len(alt))
                    latlng, alt = latlng[:n], alt[:n]
                if latlng and alt:
                    def _nearest(lat, lng):
                        bi, bd = 0, float('inf')
                        for i, (la, ln) in enumerate(latlng):
                            d = (la - lat) ** 2 + (ln - lng) ** 2
                            if d < bd:
                                bd, bi = d, i
                        return bi
                    si = _nearest(seg['startLat'], seg['startLng'])
                    ei = _nearest(seg['endLat'],   seg['endLng'])
                    if si > ei:
                        si, ei = ei, si
                    gain = sum(
                        max(0, alt[j + 1] - alt[j])
                        for j in range(si, min(ei, len(alt) - 1))
                    )
                    db.execute('UPDATE Segment SET elevationGainM=? WHERE id=?',
                               [round(gain, 1), sid])
                    db.commit()
                    seg = query_db('SELECT * FROM Segment WHERE id=?', [sid], one=True)
        except Exception:
            log.warning('Working out the segment climb failed', exc_info=True)

    # Shape for the map: validated stored shape, else rebuilt from the source ride / a matching effort (and saved so matching
    # gets its interior checkpoints back). If neither works the page says so — it never invents a straight line.
    shape = clean_polyline(seg['polyline'])
    if shape is None:
        shape = recover_polyline(db, seg)
        if shape:
            db.execute('UPDATE Segment SET polyline=? WHERE id=?', [json.dumps(shape), sid])
            db.commit()
    return seg, {'start': valid_coord(seg['startLat'], seg['startLng']), 'end': valid_coord(seg['endLat'], seg['endLng']), 'shape': shape}


def segment_efforts(seg, family, only):
    """(efforts fastest first, {class: count}, the ?only= in force) for the segment's leaderboard: every shown athlete's (whose.shown), each
    with its activity and athlete, and cls, bike or ebike on a ride segment, the family on any other."""
    # Every effort says whether it was pedalled or on an e-bike (services/sports.segment_class); ?only= keeps one of the two, for the leaderboard,
    # the PR and averages above it and the trend chart alike. Each keeps its own PRs (services/segments._refresh_prs).
    cls = f"CASE WHEN {ebike_sql()} THEN 'ebike' ELSE 'bike' END" if family == 'ride' else f"'{family}'"
    efforts = query_db(f'''
        SELECT e.*, a.name AS ride_name, a.sportType, a.id AS ride_id, {cls} AS cls,
               r.id AS rider_id, r.name AS rider_name, r.avatarPath AS rider_avatar, r.isDefault AS rider_is_default
        FROM SegmentEffort e
        JOIN SegActivity a ON a.id = e.activityId
        LEFT JOIN Bike b ON b.id = a.bikeId
        LEFT JOIN Rider r ON r.id = a.riderId
        WHERE e.segmentId = ? AND {whose.shown('a.riderId')}
        ORDER BY e.elapsedSecs ASC
    ''', [seg['id']])
    only = only_asked(family, only)
    class_counts = {}
    for e in efforts:
        class_counts[e['cls']] = class_counts.get(e['cls'], 0) + 1
    if only:
        efforts = [e for e in efforts if e['cls'] == only]
    return efforts, class_counts, only


@bp.route('/segments/<int:sid>')
def detail(sid):
    db = get_db()
    seg, map_data = load_segment(db, sid)
    if not seg:
        abort(404)
    family = seg_sport(seg)
    efforts, class_counts, only = segment_efforts(seg, family, request.args.get('only'))

    speeds = [e['avgSpeedMps'] for e in efforts if e['avgSpeedMps'] is not None]
    stats = {'avgSecs': sum(e['elapsedSecs'] for e in efforts) / len(efforts) if efforts else None,
             'avgSpeedMps': sum(speeds) / len(speeds) if speeds else None,
             'total': len(efforts)}

    trend = [{'activityDate': e['activityDate'], 'elapsedSecs': e['elapsedSecs']}
             for e in sorted(efforts, key=lambda e: (e['activityDate'] or '', e['activityId'], e['startSecs'] or 0))]   # laps in the order ridden

    # 3-effort rolling average for the trend chart
    secs_list = [e['elapsedSecs'] for e in trend]
    trend_rolling = []
    for i in range(len(secs_list)):
        window = secs_list[max(0, i - 2):i + 1]
        trend_rolling.append(round(sum(window) / len(window)))

    # The segment races it's in (services/segment_race): one here only for a race says so, and can't be deleted while that race has it
    races = [dict(r) for r in db.execute('''SELECT DISTINCT c.id, c.name FROM ChallengeSegment cs JOIN Challenge c ON c.id = cs.challengeId
                                            WHERE cs.segmentId=? AND c.dismissed=0 ORDER BY c.endDate DESC''', [sid])]
    diff_label, diff_colour, sub_segs = segment_difficulty(seg, family)

    can_race = features.on('challenges') and not seg['challengeOnly'] and any(p['id'] == sid for p in segment_race.pickable(db, whose.rider_id()))
    race_draft = {'rider': whose.rider_id(), 'url': url_for('challenges.new_race', kind='segments'), 'max': segment_race.MAX_SEGMENTS,
                  'seg': {'id': sid, 'name': seg['name'], 'family': family}} if can_race else None
    held = segment_sources.holders(db, [sid])[sid]
    # Not the same: a friend's copy can come off a segment someone else (or we) has too (services/segment_sources.split)
    held['split'] = [] if seg['challengeOnly'] else segment_sources.separable(db, seg)
    mine = segment_sources.ours(seg)
    # Private (set_private): which codes get it now, and the friends who send it back as theirs, who keep theirs whatever we do
    names = lambda xs: segment_sources.names(xs) if xs else ''
    theirs = [f[1] for f in held['friends']]
    privacy = {'private': bool(seg['private']), 'sent_to': names(_sent_to(db)), 'theirs': names(theirs), 'n_theirs': len(theirs),
               'races': names([r['name'] for r in races]), 'raceable': features.on('challenges')} if mine else None
    matching = scanning(db, sid)
    why_none = segment_no_efforts.reason(db, seg) if not efforts and not only and not matching else None
    return render_template('segment.html', seg=seg, why_none=why_none, efforts=efforts, map_data=map_data, held=held, mine=mine, privacy=privacy,
                           merges=segment_sources.mergeable(db, seg),
                           trend=trend, trend_rolling=trend_rolling, family=family, family_label=SEGMENT_FAMILY_LABELS[family],
                           stats=stats, diff_label=diff_label, rate=rate_style(group=family), laps=lap_numbers(efforts),
                           families=[(f, SEGMENT_FAMILY_ICONS[f], SEGMENT_FAMILY_LABELS[f]) for f in SEGMENT_FAMILIES if f != family],
                           only=only, only_links=_only_links('segments.detail', only, class_counts, sid=sid) if family == 'ride' else [],
                           diff_colour=diff_colour, sub_segs=sub_segs, matching=matching, races=races,
                           can_race=can_race, race_draft=race_draft)


def load_effort(db, sid, eid):
    """(segment row, services/segment_compare.compare's page of effort eid, with the one in ?with= or the usual one), or (None, None) when
    there is no such segment, or no such effort on it of an athlete who is shown here. For the web page and the phone's
    (api_v1.segment_effort)."""
    seg, map_data = load_segment(db, sid)
    if not seg:
        return None, None
    other = request.args.get('with') or None
    if other and not (other.isascii() and other.isdigit() and len(other) < 16):
        return None, None
    efforts = segment_efforts(seg, seg_sport(seg), None)[0]
    page = segment_compare.compare(db, seg, map_data['shape'], efforts, eid, int(other) if other else None, whose.rider_id())
    return (seg, page) if page else (None, None)


@bp.route('/segments/<int:sid>/efforts/<int:eid>')
def effort(sid, eid):
    """One effort: where the athlete stopped, and where they were ahead of or behind another effort (?with=)."""
    seg, page = load_effort(get_db(), sid, eid)
    if not page:
        abort(404)
    return render_template('segment_effort.html', seg=seg, p=page, rate=page['segment']['rate'])


@bp.route('/segments/<int:sid>/delete', methods=['POST'])
def delete(sid):
    db = get_db()
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
    if seg:
        segment_deleted.note(db, seg)                                     # no import and no friend's sync brings it back by itself
    db.execute('DELETE FROM SegmentSource WHERE segmentId=?', [sid])
    db.execute('DELETE FROM SegmentEffort WHERE segmentId=?', [sid])
    db.execute('DELETE FROM Segment WHERE id=?', [sid])
    db.commit()
    if seg and not seg['challengeOnly']:
        flash(f'{seg["name"]} is deleted. To restore it, open Deleted segments on this page.', 'success')
    return redirect(url_for('segments.index', sport=seg_sport(seg) if seg else None))


@bp.route('/segments/deleted')
def deleted():
    """Deleted segments: the ones deleted here that can be restored (services/segment_deleted.listed)."""
    return render_template('segments_deleted.html', segments=segment_deleted.listed(get_db()), labels=SEGMENT_FAMILY_LABELS,
                           icons=SEGMENT_FAMILY_ICONS)


@bp.route('/segments/deleted/<int:did>/restore', methods=['POST'])
def restore(did):
    """Bring a deleted segment back, and find its efforts again in the worker. To its page."""
    db = get_db()
    sid = segment_deleted.bring_back(db, did)
    if sid is None:
        abort(404)
    db.commit()
    queue_scan(db, [sid])
    flash('The segment is back. Headwind now finds its efforts.', 'success')
    return redirect(url_for('segments.detail', sid=sid))


@bp.route('/segments/<int:sid>/sport', methods=['POST'])
def set_sport(sid):
    """Give one of our own segments another family (services/sports.SEGMENT_FAMILIES): a Strava export's segments.csv doesn't say which, so an
    import can guess wrong. Its efforts go and every activity of the new family near it is matched again. A friend's segment keeps the family the
    friend gave it."""
    db = get_db()
    fam = request.form.get('sport')
    seg = db.execute("SELECT COALESCE(sport, 'ride') AS sport, friendId, challengeOnly FROM Segment WHERE id=?", [sid]).fetchone()
    if not seg or fam not in SEGMENT_FAMILIES or not segment_sources.ours(seg):
        abort(400)
    if fam != seg['sport']:
        db.execute('UPDATE Segment SET sport=? WHERE id=?', [fam, sid])
        db.commit()
        queue_scan(db, [sid])                            # clears its efforts, matches the new family's activities, picks PRs
    return redirect(url_for('segments.detail', sid=sid))


@bp.route('/segments/<int:sid>/reverse', methods=['POST'])
def make_reverse(sid):
    """Make one of our own segments the other way too (services/segment_no_efforts.make_reverse), from the page of one that activities only go
    along from finish to start. To the new one's page."""
    db = get_db()
    seg = db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
    if not seg or not segment_sources.ours(seg):
        abort(400)
    here = segment_no_efforts.reverse_of(db, seg)
    new = here or segment_no_efforts.make_reverse(db, seg)
    if not new:
        abort(400)
    db.commit()
    if not here:
        queue_scan(db, [new])
    return redirect(url_for('segments.detail', sid=new))


@bp.route('/segments/<int:sid>/private', methods=['POST'])
def set_private(sid):
    """Make one of our own segments private (never sent to friends: routes/friends.feed, segment_race.pickable) or shared again. A friend's
    Headwind drops a private one at its next complete sync (services/segment_sources.forget_unsent), unless they kept it; made shared, it goes
    out again at the next. A race it's in already keeps it as it was started: the friends in it have it."""
    db = get_db()
    seg = db.execute('SELECT friendId, challengeOnly FROM Segment WHERE id=?', [sid]).fetchone()
    if not seg or not segment_sources.ours(seg) or request.form.get('private') not in ('0', '1'):
        abort(400)
    db.execute('UPDATE Segment SET private=? WHERE id=?', [int(request.form['private']), sid])
    if request.form['private'] == '1':
        nudge.send(db, nudge.sharing(db, 'shareSegments'))      # friends' Headwinds drop their copy now
    db.commit()
    return redirect(url_for('segments.detail', sid=sid))


def _sent_to(db):
    """The names of the friend codes that get our segments now (not revoked, not waiting on a link request, sharing segments)."""
    return [r[0] for r in db.execute('SELECT name FROM FeedToken WHERE revokedAt IS NULL AND pending=0 AND shareSegments=1 '
                                     'ORDER BY name COLLATE NOCASE')]


@bp.route('/segments/<int:sid>/keep', methods=['POST'])
def keep(sid):
    """Add a friend's segment to ours (services/segment_sources.keep). Back to the page it was asked from: the segment's, or the list."""
    db = get_db()
    if not segment_sources.keep(db, sid):
        abort(400)
    db.commit()
    back = request.form.get('next')
    return redirect(back if back and back.startswith('/segments') and not back.startswith('//') else url_for('segments.detail', sid=sid))


@bp.route('/segments/<int:sid>/rename', methods=['POST'])
def rename(sid):
    """Rename one of our own segments (a friend's keeps the name they give it). It goes out on our feed with the new name."""
    db = get_db()
    seg = db.execute('SELECT friendId, challengeOnly FROM Segment WHERE id=?', [sid]).fetchone()
    name = ' '.join((request.form.get('name') or '').split())[:200]
    if not seg or not segment_sources.ours(seg) or not name:
        abort(400)
    db.execute('UPDATE Segment SET name=? WHERE id=?', [name, sid])
    db.commit()
    return redirect(url_for('segments.detail', sid=sid))


@bp.route('/segments/<int:sid>/split', methods=['POST'])
def split(sid):
    """Not the same: a friend's copy, taken for this segment, comes off as a segment of its own (services/segment_sources.split)."""
    db = get_db()
    try:
        friend_id = int(request.form.get('friend') or '')
        source_id = int(request.form['source']) if request.form.get('source') else None
    except ValueError:
        abort(400)
    new = segment_sources.split(db, sid, friend_id, source_id)
    if not new:
        abort(400)
    db.commit()
    return redirect(url_for('segments.detail', sid=new))


@bp.route('/segments/<int:sid>/merge', methods=['POST'])
def merge(sid):
    """Merge with: this segment and another are one (services/segment_sources.merge_by_hand). On to the page of the one that stays."""
    db = get_db()
    try:
        other = int(request.form.get('other') or '')
    except ValueError:
        abort(400)
    stays = segment_sources.merge_by_hand(db, sid, other)
    if not stays:
        abort(400)
    db.commit()
    return redirect(url_for('segments.detail', sid=stays))


@bp.route('/segments/<int:sid>/efforts/<int:eid>/delete', methods=['POST'])
def delete_effort(sid, eid):
    db = get_db()
    db.execute('DELETE FROM SegmentEffort WHERE id=? AND segmentId=?', [eid, sid])
    _refresh_prs(db, sid)
    db.commit()
    only = request.args.get('only')
    return redirect(url_for('segments.detail', sid=sid, only=only if only in ('bike', 'ebike') else None))


@bp.route('/segments/scan', methods=['POST'])
def scan():
    """Rescan all activities: queued for the worker (_scan_job). {job}: the one now matching every segment, or the one already doing it."""
    db = get_db()
    job = queue_scan(db) or (scanning(db, None) or {}).get('id')
    return jsonify({'ok': True, 'job': job})


# ── A file of segments (services/segment_file.py) ──

def _file_page(error=None, report=None):
    segs = segment_file.mine(get_db())
    good = [s for s in segs if not s['why']]
    counts = {}
    for s in good:
        counts[s['family']] = counts.get(s['family'], 0) + 1
    page = render_template('segments_file.html', error=error, report=report, n=len(good), n_plain=len(segment_file.chosen(segs)),
                           families=[(f, SEGMENT_FAMILY_LABELS[f], counts[f]) for f in SEGMENT_FAMILIES if f in counts],
                           private=[s for s in good if s['private']], zoned=[s for s in good if s['zone']], broken=[s for s in segs if s['why']],
                           icons=SEGMENT_FAMILY_ICONS, max_mb=segment_file.MAX_BYTES // 1024 ** 2, max_segments=segment_file.MAX_SEGMENTS)
    return page, 400 if error else 200


@bp.route('/segments/file')
def file_page():
    """Export our segments as a file, or import someone's."""
    return _file_page()


@bp.route('/segments/file/export')
def export_file():
    """The file: ?family= one kind only, ?private=1 and ?zones=1 with the private ones and the ones touching a privacy zone, which are left
    out unless asked for here too, not only on the page. Its name says neither whose nor when."""
    fam = request.args.get('family') or None
    if fam and fam not in SEGMENT_FAMILIES:
        abort(400)
    segs = segment_file.chosen(segment_file.mine(get_db()), fam, request.args.get('private') == '1', request.args.get('zones') == '1')
    try:
        data = segment_file.dump(segs)
    except segment_file.BadFile as e:
        return _file_page(error=str(e))
    name = f'headwind-segments{"-" + fam if fam else ""}.json'
    return Response(data, mimetype='application/json', headers={'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})


@bp.route('/segments/file/import', methods=['POST'])
def import_file():
    """Add the segments in a file, and say what became of each. The matching goes on in the background (_scan_job), followed on the page."""
    f = request.files.get('file')
    if not f or not f.filename:
        return _file_page(error='First select a segment file.')
    try:
        report = segment_file.add(get_db(), f.read(segment_file.MAX_BYTES + 1))     # no more of it than that is ever in memory
    except segment_file.BadFile as e:
        return _file_page(error=str(e))
    log.info('Segment file: %d added, %d already here, %d rejected', len(report['added']), len(report['existing']), len(report['rejected']))
    return _file_page(report=report)
