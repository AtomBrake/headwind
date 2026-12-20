import io
import logging
import json
import re
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory, session, url_for
from database import query_db, get_db
from services import features, segment_race, sports, trail, whose
from routes.riders import _compute_badges
from services.ai import PERSONALITIES
from services import streams as _streams

log = logging.getLogger(__name__)

bp = Blueprint('activities', __name__)
old_rides = Blueprint('old_rides', __name__)


@old_rides.route('/rides/<path:rest>', methods=['GET', 'POST'])
def moved(rest):
    """The pages were at /rides/<id> until they took every sport's name: old links, bookmarks and friends' links come here. 308 keeps a
    form's POST a POST."""
    qs = request.query_string.decode()
    return redirect(f"/activities/{rest}{'?' + qs if qs else ''}", 308)


@bp.before_request
def _not_a_friends():
    """A friend's activity is only shown here: every change to one (delete, type, commute, notes, weather, photos, scan, ...) is refused."""
    from services import friend_rides
    rid = (request.view_args or {}).get('rid')
    if request.method == 'POST' and rid and friend_rides.friend_of(get_db(), rid):
        abort(403, friend_rides.REFUSED)


whose.hide_leftovers(bp, rid='Activity')        # a leftover athlete's activity: 404, on its page and every address under it

_MW_KEYS = {
    'Weather Impact™': 'impact',
    'Headwind':         'headwind',
    'Longest Headwind': 'longest_headwind',
    'Air Speed':        'air_speed',
    'Temp':             'temp',
    'Precip':           'precip',
}

def _to_speed(text):
    """myWindsock writes speeds in m/s or km/h: show them in the rider's units."""
    from services import units
    text = re.sub(r'(\d+\.?\d*)\s*m/s',  lambda m: units.fmt_speed(float(m.group(1))), text)
    text = re.sub(r'(\d+\.?\d*)\s*km/h', lambda m: units.fmt_speed(float(m.group(1)) / 3.6), text)
    return text

def _parse_mywindsock(description):
    if not description or '-- myWindsock Report --' not in description:
        return None
    data = {}
    in_block = False
    for line in description.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = line.strip()
        if line == '-- myWindsock Report --':
            in_block = True
            continue
        if line == '-- END --':
            break
        if in_block and ':' in line:
            raw_key, _, value = line.partition(':')
            key = _MW_KEYS.get(raw_key.strip())
            if key:
                value = value.strip()
                if key in ('headwind', 'air_speed'):
                    value = _to_speed(value)
                data[key] = value
    return data or None

_SAMPLE = 300  # max chart points


def _sample(data, n=_SAMPLE):
    if not data:
        return []
    step = max(1, len(data) // n)
    return data[::step]


def _stream_series(streams, key, transform=None):
    """{'values', 'idx': each point's place in the streams (for the map), and where each is along the activity: 'dist', 'secs', 'labels'
    (activity_detail.axes)} for a chart of one stream, at most _SAMPLE points. None without the stream."""
    from services import activity_detail
    raw = (streams.get(key) or {}).get('data') or []
    if not raw:
        return None
    idx = list(range(0, len(raw), max(1, len(raw) // _SAMPLE)))
    values = [round(transform(raw[i]) if transform else raw[i], 2) for i in idx]
    return dict(activity_detail.axes(streams, idx), values=values, idx=idx)


def segment_table(activity):
    """The segment table of an activity's page: its efforts in the order done (one with no startSecs last) with their laps, the other riders'
    fastest efforts on the same segments that day, and each one's change since the effort before. The web page shows it, and so does the phone
    app (GET /api/v1/activities/<id>'s segments)."""
    rid = str(activity['id'])
    seg_efforts = query_db('''
        SELECT e.*, s.name AS seg_name, s.id AS seg_id, s.distanceM
        FROM SegmentEffort e
        JOIN Segment s ON s.id = e.segmentId
        WHERE e.activityId = ?
        ORDER BY e.startSecs IS NULL, e.startSecs, e.id
    ''', [rid])
    from services.segments import lap_numbers
    seg_laps = lap_numbers(seg_efforts)

    # For each segment on this ride, get other riders' efforts on the SAME DAY
    seg_rivals = {}
    if seg_efforts:
        seg_ids = [e['seg_id'] for e in seg_efforts]
        placeholders = ','.join('?' * len(seg_ids))
        rivals = query_db(f'''
            SELECT e.segmentId, e.elapsedSecs, e.avgSpeedMps, e.isPR,
                   r.name AS rider_name, r.avatarPath AS rider_avatar, r.id AS rider_id
            FROM SegmentEffort e
            JOIN Activity a ON a.id = e.activityId
            JOIN Rider r ON r.id = a.riderId
            WHERE e.segmentId IN ({placeholders})
              AND date(a.startDateLocal) = date(?)
              AND a.riderId != ?
              AND {whose.shown('a.riderId')}
        ''', seg_ids + [activity['startDateLocal'], activity['riderId'] or -1])
        best = {}                                         # a rival's fastest lap that day on each segment
        for r in rivals:
            k = (r['segmentId'], r['rider_id'])
            if k not in best or r['elapsedSecs'] < best[k]['elapsedSecs']:
                best[k] = r
        for r in best.values():
            seg_rivals.setdefault(r['segmentId'], []).append(r)

    seg_trends = {}
    seg_class = sports.class_of(get_db(), activity['id'])      # bike / ebike / foot: an e-bike ride is compared with the last e-bike effort, and so on
    same_class = sports.class_sql(seg_class, 'a2.sportType', 'b2.kind')
    for e in seg_efforts:
        # the effort before this one: an earlier lap of this ride, else the last on an earlier activity
        prev = query_db(f'''
            SELECT e2.elapsedSecs FROM SegmentEffort e2
            JOIN Activity a2 ON a2.id = e2.activityId
            LEFT JOIN Bike b2 ON b2.id = a2.bikeId
            WHERE e2.segmentId=? AND a2.riderId IS ? AND {same_class}
              AND ((a2.startDateLocal < ? AND e2.activityId != ?) OR (e2.activityId = ? AND e2.startSecs < ?))
            ORDER BY e2.activityId = ? DESC, a2.startDateLocal DESC, e2.startSecs DESC LIMIT 1
        ''', [e['seg_id'], activity['riderId'], activity['startDateLocal'], rid, rid, e['startSecs'] if e['startSecs'] is not None else -1, rid],
            one=True)
        if prev:
            delta = e['elapsedSecs'] - prev['elapsedSecs']
            seg_trends[e['id']] = {'dir': 'up' if delta < 0 else ('down' if delta > 0 else 'flat'), 'delta': abs(delta)}

    # Trends for rival riders: compare each rival's today time vs their previous effort
    rival_trends = {}  # {rider_id: {seg_id: {dir, delta}}}
    for seg_id, rivals_list in seg_rivals.items():
        for rival in rivals_list:
            prev = query_db('''
                SELECT e2.elapsedSecs FROM SegmentEffort e2
                JOIN Activity a2 ON a2.id = e2.activityId
                WHERE e2.segmentId=? AND a2.riderId=? AND a2.startDateLocal < ?
                ORDER BY a2.startDateLocal DESC LIMIT 1
            ''', [seg_id, rival['rider_id'], activity['startDateLocal']], one=True)
            if prev:
                delta = rival['elapsedSecs'] - prev['elapsedSecs']
                rival_trends.setdefault(rival['rider_id'], {})[seg_id] = {
                    'dir': 'up' if delta < 0 else ('down' if delta > 0 else 'flat'),
                    'delta': abs(delta),
                }
    return {'seg_efforts': seg_efforts, 'seg_laps': seg_laps, 'seg_rivals': seg_rivals, 'seg_trends': seg_trends,
            'rival_trends': rival_trends, 'seg_class': seg_class}


@bp.route('/<rid>')
def detail(rid):
    activity = query_db(f'''
        SELECT a.*, {_streams.sql('a')}, r.name AS riderName, r.avatarPath AS riderAvatar, r.isDefault AS riderIsDefault
        FROM Activity a
        LEFT JOIN Rider r ON r.id = a.riderId
        WHERE a.id=?
    ''', [rid], one=True)
    if not activity:                                  # a leftover's never gets here (_not_a_leftovers)
        abort(404)
    is_ride = sports.is_ride(activity['sportType'])
    is_workout = not is_ride                          # walks, runs, swims, ...: the same page, without what only a ride has
    if is_workout:
        activity = dict(activity, name=activity['name'] or activity['sportType'])

    streams = {}
    if activity['streams']:
        try:
            streams = json.loads(activity['streams'])
        except Exception:
            log.warning('Activity streams are not valid JSON', exc_info=True)
    from services import sensor_distance
    recorded, streams = streams, sensor_distance.for_display(streams, activity['sportType'])   # without what a faulty speed sensor made up, as the distance is

    # Prefer the raw latlng GPS stream — it's the same source the segment
    # matching algorithm uses, so segment snap coordinates are always consistent.
    # Fall back to the summary polyline for older activities without a stream.
    coords = (streams.get('latlng') or {}).get('data') or []
    coords_from_stream = bool(coords)                 # the charts' points are then places in the same streams (their idx)
    if not coords and activity['summaryPolyline']:
        try:
            import polyline as pl
            coords = pl.decode(activity['summaryPolyline'])
        except Exception:
            log.warning('Activity summary polyline would not decode', exc_info=True)
    zwift_world = _zwift_world(activity['sportType'], coords)
    # Distance along the track at each point, for the map's distance markers: the distance stream when it matches the points; the page
    # works it out from the points otherwise
    dist_raw = (streams.get('distance') or {}).get('data') or []
    dist_raw = [round(d, 1) if d is not None else None for d in dist_raw] if coords_from_stream and len(dist_raw) == len(coords) else None
    # Seconds since the start at each point, when the time stream matches them: the phone sensor charts (against minutes) find their spot by it
    time_raw = (streams.get('time') or {}).get('data') or []
    time_raw = time_raw if coords_from_stream and len(time_raw) == len(coords) else None

    from services import units, activity_detail
    detail = activity_detail.for_activity(activity, streams)      # splits, pool lengths, ski runs, laps: what fits the sport
    detail['laps'] = sensor_distance.checked_laps(detail['laps'], recorded, streams)
    view = detail['view']
    by_pace = view in ('foot', 'swim')                            # pace (faster at the top), not speed
    charts = {
        'elevation': _stream_series(streams, 'altitude', transform=lambda v: round(units.elev(v))) if sports.has_climbing(activity['sportType']) else None,
        'heartrate': _stream_series(streams, 'heartrate'),
        'power':     _stream_series(streams, 'watts'),
        'speed':     None if by_pace else _stream_series(streams, 'velocity_smooth', transform=lambda v: round(units.speed(v), 1)),
        'pace':      detail['pace'] if by_pace else None,
        'cadence':   _stream_series(streams, 'cadence', transform=(lambda v: v * 2) if view == 'foot' else None),   # a watch counts one foot: steps a minute are twice it
    }
    if not by_pace and not charts['speed']:
        charts['speed'] = activity_detail.speed_series(streams)     # no speed stream (a GPX): from the distance and time
    chart_axes = activity_detail.chart_axes(streams)                # distance and/or time: a choice above the charts when there are both
    chart_pauses = activity_detail.pauses(streams) if 'time' in chart_axes else []

    from services import context as _context
    from services.coach_sports import profile as _coach_profile
    has_history = _context.has_history(activity)            # earlier activities of this kind for the coach to compare it with, analysed or not
    coach = _coach_profile(activity['sportType'])

    # Who it was done with: other athletes' activities found together with it from the tracks (services/together.py), not just the same day
    from services import together
    rode_with = together.for_activity(get_db(), activity['id'], own_s=activity['movingTime'] or activity['elapsedTime'])
    # ...their tracks on the map, each in the athlete's colour (whose.people), and this one's in its athlete's: the accent for the owner's
    everyone = whose.colours()
    track_colour = whose.colour_of(activity['riderId'], everyone) if activity['riderId'] is not None else '--accent'
    with_lines = together.tracks(get_db(), [w['activity_id'] for w in rode_with]) if rode_with and coords else {}
    for w in rode_with:
        w['colour'] = whose.colour_of(w['rider_id'], everyone)
    with_tracks = [{'name': w['name'], 'colour': w['colour'], 'coords': with_lines[w['activity_id']]}
                   for w in rode_with if w['activity_id'] in with_lines]

    table = segment_table(activity)
    seg_efforts, seg_laps, seg_rivals, seg_trends, rival_trends, seg_class = (table[k] for k in (
        'seg_efforts', 'seg_laps', 'seg_rivals', 'seg_trends', 'rival_trends', 'seg_class'))

    # Race these (the segment table's ticks): each segment that can be raced (segment_race.pickable), numbered in the order ridden, its tick
    # on its first effort; the race picker takes them in that order
    race_ticks, race_class = {}, None
    if seg_efforts and features.on('challenges'):
        ok = {p['id'] for p in segment_race.pickable(get_db(), whose.rider_id())}
        for e in sorted(seg_efforts, key=lambda e: (e['startSecs'] is None, e['startSecs'] or 0, e['id'])):
            if e['seg_id'] in ok and not any(t['seg'] == e['seg_id'] for t in race_ticks.values()):
                race_ticks[e['id']] = {'seg': e['seg_id'], 'n': len(race_ticks) + 1}
        race_class = seg_class if seg_class in segment_race.CLASS_FAMILY else None

    # Prev / Next: the rider's rides from a ride, the same sport from anything else (the run before this one)
    same = ('Ride', '1=1', []) if is_ride else ('Activity', 'sportType IS ?', [activity['sportType']])
    prev_ride = query_db(f'''
        SELECT id, name FROM {same[0]}
        WHERE startDateLocal < ? AND riderId IS ? AND {same[1]}
        ORDER BY startDateLocal DESC LIMIT 1
    ''', [activity['startDateLocal'], activity['riderId']] + same[2], one=True)

    next_ride = query_db(f'''
        SELECT id, name FROM {same[0]}
        WHERE startDateLocal > ? AND riderId IS ? AND {same[1]}
        ORDER BY startDateLocal ASC LIMIT 1
    ''', [activity['startDateLocal'], activity['riderId']] + same[2], one=True)

    alt_raw = (streams.get('altitude') or {}).get('data') or []

    elev_loss_m = 0
    for i in range(1, len(alt_raw)):
        d = alt_raw[i] - alt_raw[i - 1]
        if d < 0:
            elev_loss_m += -d

    from services import weather as _wx
    seg_family = sports.family_of(get_db(), activity['id'])     # ride / foot / snow / ..., or None: no segments (an indoor ride, a pool swim, ...)

    # Badges earned on this specific ride
    ride_badges = []
    if activity['riderId']:
        rtotals = query_db(
            'SELECT COUNT(*) as rides, SUM(distance) as dist, SUM(totalElevationGain) as elev '
            'FROM Ride WHERE riderId=?', [activity['riderId']], one=True)
        if rtotals:
            for cat in _compute_badges(activity['riderId'], rtotals):
                for b in cat['badges']:
                    if b.get('ride_id') and str(b['ride_id']) == str(rid):
                        ride_badges.append(b)

    from services import duplicates, friend_rides, gear as gear_svc
    friend = friend_rides.friend_of(get_db(), rid)              # a friend's activity: shown, with nothing to change
    gear_bikes = gear_svc.list_bikes(get_db(), activity['riderId'], include_archived=True) if activity['riderId'] and is_ride and not friend else []   # retired last: an old ride may have been on one
    from services import kit as kit_svc
    kit_items = kit_svc.choices_for(get_db(), activity) if not is_ride and not friend else []      # a run's shoes, a swim's wetsuit, ...
    from services import merged_gear
    gear_diff = {c['dupId']: c for c in merged_gear.conflicts(get_db(), primary_id=rid)} if not friend else {}
    from services import merged_sport
    sport_diff = {c['dupId']: c for c in merged_sport.conflicts(get_db(), primary_id=rid)} if not friend else {}
    dups = []
    for d in duplicates.parked_for(get_db(), rid):
        try:
            r = json.loads(d['rowJson'])
        except ValueError:
            continue
        dups.append({'id': d['id'], 'source': d['source'], 'reason': d['reason'], 'start': r.get('startDateLocal'), 'distance': r.get('distance'),
                     'moving': r.get('movingTime'), 'hr': r.get('averageHeartrate'), 'watts': r.get('averageWatts'), 'gear': gear_diff.get(d['id']),
                     'sport': sport_diff.get(d['id'])})
    # Its card put away with Hide, on every activity: in the ⋯ menu instead. A cookie, so the page comes without it rather than hiding it once
    # drawn. A bike or sport to check between the two keeps it out.
    dups_hide_pref = request.cookies.get('headwind_dups_hidden') == '1'
    dups_hidden = bool(dups) and dups_hide_pref and not any(d['sport'] or (d['gear'] and features.on('gear')) for d in dups)

    from services import sensors as _sensors
    phone_sensors = _sensors.for_ride(get_db(), str(activity['id']))
    from services import origin
    source_links = origin.links(get_db(), activity['id'], activity['originId'])
    from services import photos as _photos
    from services import garmin_changes
    from services import auto_analyse as _auto_analyse
    avg_mps = activity['averageSpeed'] or ((activity['distance'] or 0) / activity['movingTime'] if activity['movingTime'] else None)   # a phone walk stores none
    try:                                                # a Strava export's climb taken in place of the file's impossible one (import_rides._strava_climb_if_impossible)
        raw = json.loads(activity['rawData'] or '{}')
        file_climb = raw.get('fileClimb') if raw.get('fileClimb') is not None and activity['elevationSource'] == 'recorded' and \
            activity['totalElevationGain'] == raw.get('stravaClimb') else None
        file_moving = raw.get('fileMoving') if activity['movingTime'] == activity['elapsedTime'] else None     # "Use the elapsed time" (sanity.use_elapsed_time)
    except (ValueError, TypeError, AttributeError):
        file_climb = file_moving = None
    from services import sanity as _sanity
    elapsed_fix = _sanity.elapsed_fix(activity) if activity['flagReason'] and not activity['flagDismissed'] else None
    future_start = ('' if not activity['flagReason'] else 'future' if _sanity.future_start(activity)      # a clock that was wrong: give the real date
                    else 'early' if _sanity.early_start(activity) else '')
    from services import sport_guess as _sport_guess
    from services import uplift as _uplift
    sport_guess = None if friend else _sport_guess.for_activity(get_db(), activity['id'])    # an upload whose file didn't say it was a run
    from services import elevation as _elevation
    elevation_check = None if friend else _elevation.for_activity(get_db(), activity['id'], activity['riderId'])
    photo_rows = _photos.for_activity(get_db(), activity['id'])
    return render_template('activity.html', has_time=bool((streams.get('time') or {}).get('data')), original=None if friend else _original_menu(activity), friend=friend, kit_items=kit_items, detail=detail, view=view, avg_mps=avg_mps, has_climbing=sports.has_climbing(activity['sportType']), source_links=source_links, photos=photo_rows, photo_pins=_photo_pins(photo_rows), photo_caption_max=_photos.MAX_CAPTION, phone_sensors=phone_sensors, activity=activity, coords=coords, zwift_world=zwift_world, dups=dups, dups_hidden=dups_hidden, dups_hide_pref=dups_hide_pref, gear_bikes=gear_bikes, gear_error=request.args.get('error'), sports=list(sports.SPORTS), sport_tree=sports.tree(),
                           file_climb=file_climb, file_moving=file_moving, elapsed_fix=elapsed_fix, future_start=future_start, sport_guess=sport_guess, garmin_change=garmin_changes.for_ride(get_db(), activity['id']),
                           charts=charts, chart_axes=chart_axes, chart_pauses=chart_pauses, has_history=has_history, coach_noun=coach.noun, coach_nouns=coach.kind_nouns, ai_pending=_auto_analyse.is_pending(activity['id']),
                           seg_efforts=seg_efforts, alt_raw=alt_raw, coords_from_stream=coords_from_stream, dist_raw=dist_raw, time_raw=time_raw,
                           rode_with=rode_with, with_tracks=with_tracks, track_colour=track_colour, seg_rivals=seg_rivals,
                           seg_trends=seg_trends, rival_trends=rival_trends, seg_laps=seg_laps,
                           race_ticks=race_ticks, race_class=race_class, race_max=segment_race.MAX_SEGMENTS,
                           elev_loss_m=elev_loss_m, uplift=None if friend else _uplift.page(get_db(), activity, streams),
                           prev_ride=prev_ride, next_ride=next_ride,
                           is_ride=is_ride, seg_family=seg_family, seg_rate=sports.rate_style(group=seg_family), seg_family_label=(sports.CLASS_LABELS['ebike'] if seg_class == 'ebike' else sports.SEGMENT_FAMILY_LABELS.get(seg_family)), is_workout=is_workout,
                           wx_categories=list(_wx.CATEGORIES), wx_condition=_wx.bucket(activity['weatherCode'] if not is_workout else None),
                           wx_manual=(not is_workout and activity['weatherSource'] == 'manual'), wx_storm=(not is_workout and activity['weatherSource'] == 'storm'),
                           is_virtual=sports.is_virtual(activity['sportType']), typed_in=duplicates.is_manual(activity),
                           ride_badges=ride_badges,
                           trails=trail.for_activity(get_db(), activity['id']) if features.on('challenges') else [],
                           personalities=PERSONALITIES,
                           current_personality=query_db('SELECT coachPersonality FROM Settings WHERE id=1', one=True) or {},
                           elevation_check=elevation_check, elevation_reasons=_elevation.REASON_TEXT,
                           mywindsock=_parse_mywindsock(activity['description']))


@bp.route('/<rid>/scan', methods=['POST'])
def scan_segments(rid):
    from services.segments import scan_activity_against_segments, _refresh_prs
    db = get_db()
    activity = db.execute(f'SELECT id, startDateLocal, {_streams.sql()}, sportType FROM Activity WHERE id=?', [rid]).fetchone()
    if not activity:
        return ('Not found', 404)
    segments = db.execute('SELECT * FROM Segment').fetchall()
    if not segments:
        return ('{"matched":0}', 200, {'Content-Type': 'application/json'})
    matched = scan_activity_against_segments(db, activity, segments)
    for seg in segments:
        _refresh_prs(db, seg['id'])
    db.commit()
    from flask import jsonify
    return jsonify(matched=matched)


@bp.route('/<rid>/weather', methods=['POST'])
def set_weather(rid):
    """Set a ride's weather condition by hand (Clear / Cloudy / Fog / Rain / Snow / Storm), or 'auto' to hand it back to the automatic lookup."""
    from services import weather
    from flask import jsonify
    label = (request.form.get('condition') or (request.get_json(silent=True) or {}).get('condition') or '').strip()
    if label not in ('auto', 'keep', 'notstorm') and label not in weather.CATEGORIES:
        return jsonify(error='unknown condition'), 400
    db = get_db()
    if not db.execute('SELECT 1 FROM Activity WHERE id=?', [rid]).fetchone():
        return jsonify(error='not found'), 404

    def asked():                      # the weather service, asked before anything is written: no write lock held across it
        row = db.execute(f'SELECT sportType, startLat, startLng, startDateLocal, {_streams.sql()} FROM Activity WHERE id=?', [rid]).fetchone()
        lat, lng = weather.origin(row)
        return weather.fetch_weather(lat, lng, row['startDateLocal'], row['streams'], row['sportType']) if lat is not None else None

    if label == 'notstorm':           # it was not a storm ride after all: back to the lookup's own condition, and never claimed again
        w = asked()
        weather.set_condition(db, rid, None)
        if w:
            weather.save_weather(db, rid, w, claim=False)
        weather.set_condition(db, rid, 'keep')
    elif label == 'keep':
        weather.set_condition(db, rid, 'keep')
    elif label == 'auto':
        w = asked()
        weather.set_condition(db, rid, None)
        if w:
            weather.save_weather(db, rid, w, claim=False)
        elif db.execute('SELECT weatherTempC FROM Activity WHERE id=?', [rid]).fetchone()[0] is None:      # nothing automatic to fall back on: forget the hand-picked word
            db.execute('UPDATE Activity SET weatherCode=NULL, weatherSummary=NULL WHERE id=?', [rid])
    else:
        weather.set_condition(db, rid, label)
    db.commit()
    row = db.execute('SELECT weatherCode, weatherSummary, weatherSource FROM Activity WHERE id=?', [rid]).fetchone()
    return jsonify(ok=True, condition=weather.bucket(row['weatherCode']), summary=row['weatherSummary'], manual=row['weatherSource'] == 'manual')


@bp.route('/<rid>/elevation/apply', methods=['POST'])
def apply_elevation(rid):
    """Apply a reviewed terrain profile while keeping the original altitude stream and recorded climb for undo: all of it, or with
    only=stretches just where the recording left the ground."""
    from services import elevation
    stretches_only = request.form.get('only') == 'stretches'
    try:
        changed = elevation.apply(get_db(), rid, whose.rider_id(), stretches_only=stretches_only)
    except ValueError as exc:
        abort(409, str(exc))
    if not changed:
        abort(409, 'There is no map climb waiting for an answer')
    flash('Fixed where the recording left the ground. What was recorded is kept.' if stretches_only else
          'Using the ground\'s heights. What was recorded is kept.', 'success')
    return redirect(url_for('activities.detail', rid=rid) + '#elevationCard')


@bp.route('/<rid>/elevation/keep', methods=['POST'])
def keep_elevation(rid):
    """Dismiss a terrain suggestion without changing recorded values."""
    from services import elevation
    if not elevation.dismiss(get_db(), rid, whose.rider_id()):
        abort(409, 'There is no map climb waiting for an answer')
    flash('Kept what was recorded.', 'success')
    return redirect(url_for('activities.detail', rid=rid) + '#elevationCard')


@bp.route('/<rid>/elevation/revert', methods=['POST'])
def revert_elevation(rid):
    """Restore the activity's original altitude stream and recorded climb."""
    from services import elevation
    if not elevation.revert(get_db(), rid, whose.rider_id()):
        abort(409, 'This activity already has its recorded heights')
    flash('Back to the recorded heights.', 'success')
    return redirect(url_for('activities.detail', rid=rid) + '#elevationCard')


@bp.route('/<rid>/flag/dismiss', methods=['POST'])
def dismiss_flag(rid):
    """The rider says a flagged ride is right after all: clear the flag for good (it is counted in the analytics again)."""
    from services import sanity
    db = get_db()
    if not db.execute('SELECT 1 FROM Activity WHERE id=?', [rid]).fetchone():
        return ('Not found', 404)
    sanity.dismiss(db, rid)
    db.commit()
    return ('', 204)


@bp.route('/<rid>/climb/strava', methods=['POST'])
def use_strava_climb(rid):
    """A flagged ride from a Strava export takes Strava's climb in place of the file's (services/sanity.use_strava_climb)."""
    from flask import jsonify
    from services import sanity
    db = get_db()
    if not sanity.use_strava_climb(db, rid):
        return ('No climb from Strava for this ride', 404)
    db.commit()
    row = db.execute('SELECT flagReason FROM Activity WHERE id=?', [rid]).fetchone()
    return jsonify(ok=True, flagged=bool(row and row['flagReason']))


@bp.route('/<rid>/moving/elapsed', methods=['POST'])
def use_elapsed_time(rid):
    """A flagged activity whose file made its moving time seconds takes the elapsed time in its place (services/sanity.use_elapsed_time)."""
    from flask import jsonify
    from services import sanity
    db = get_db()
    if not sanity.use_elapsed_time(db, rid):
        return ('The elapsed time does not put this activity right', 404)
    db.commit()
    row = db.execute('SELECT flagReason FROM Activity WHERE id=?', [rid]).fetchone()
    return jsonify(ok=True, flagged=bool(row and row['flagReason']))


@bp.route('/<rid>/start', methods=['POST'])
def set_start(rid):
    """The real start for an activity whose device clock was wrong (services/sanity.set_start). Returns the id it's kept under: on the right day it
    may turn out to be a copy of another."""
    from flask import jsonify
    from services import sanity
    db = get_db()
    err = sanity.set_start(db, rid, request.form.get('start'))
    if err:
        return jsonify(error=err), 400
    db.commit()
    parked = db.execute("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='parked'", [rid]).fetchone()
    return jsonify(ok=True, id=parked['primaryId'] if parked else rid)


@bp.route('/<rid>/notes', methods=['POST'])
def save_notes(rid):
    notes = (request.form.get('notes') or '').strip() or None
    db = get_db()
    db.execute('UPDATE Activity SET notes=? WHERE id=?', [notes, rid])
    db.commit()
    return ('', 204)


@bp.route('/<rid>/commute', methods=['POST'])
def set_commute(rid):
    """Tick or untick 'Commute'. Unticking stores 0, not NULL, so importing a Strava export again doesn't tick it back."""
    db = get_db()
    n = db.execute('UPDATE Activity SET commute=? WHERE id=?', [1 if request.form.get('commute') == '1' else 0, rid]).rowcount
    from services import gear
    gear.regear(db, rid)                    # a bike or shoes it was given automatically follow the tick (the rider's commute default)
    db.commit()
    return ('', 204) if n else abort(404)


@bp.route('/<rid>/uplift', methods=['POST'])
def set_uplift(rid):
    """An uplift day (services/uplift.py): `action` 'yes' counts it as one with the lifts found, 'save' with the climbs ticked (`lift`, each
    "t0-t1" in seconds), 'no' puts its recorded figures back and stops offering it."""
    from services import friend_rides, uplift
    db = get_db()
    row = db.execute(f'SELECT id, sportType, {_streams.sql()} FROM Activity WHERE id=?', [rid]).fetchone()
    if not row:
        abort(404)
    if friend_rides.friend_of(db, rid):
        abort(403)
    action = request.form.get('action')
    if action == 'no':
        uplift.clear(db, rid)
    elif action in ('yes', 'save') and uplift.applies(row['sportType']):
        if action == 'yes':
            spans = [(c['t0'], c['t1']) for c in uplift.climbs(json.loads(row['streams'] or '{}'), row['sportType']) if c['lift']]
        else:
            spans = []
            for v in request.form.getlist('lift'):
                try:
                    a, b = (float(x) for x in v.split('-', 1))
                except ValueError:
                    continue
                spans.append((a, b))
        uplift.apply(db, rid, spans)
    else:
        abort(400)
    db.commit()
    return redirect(url_for('activities.detail', rid=rid) + '#upliftCard')



def _photo_pins(rows):
    """The page's photos for its map (rideData.photos): each one's id, picture, thumbnail, caption and place (lat, lng, placedBy: None for one
    that isn't on the map). A video (act_<hex>.mp4) has no thumbnail: its pin is a play sign."""
    from services import photos
    out = []
    for p in rows:
        video = p['filename'].lower().endswith('.mp4')
        out.append({'id': p['id'], 'url': url_for('activities.photo', name=p['filename']),
                    'thumb': None if video else url_for('activities.photo', name=photos.thumb_name(p['filename'])), 'isVideo': video,
                    'caption': p['caption'] or '', 'lat': p['lat'], 'lng': p['lng'], 'placedBy': p['placedBy']})
    return out


@bp.route('/photo/<name>')
def photo(name):
    from services import photos
    if not photos.valid_name(name):
        abort(404)
    return send_from_directory(photos.photo_dir(current_app.config['DATABASE']), name, max_age=86400)


@bp.route('/<rid>/photos', methods=['POST'])
def add_photos(rid):
    """Pictures picked on the activity page (field 'photos', up to photos.MAX_UPLOAD at once), each through photos.save. One that can't be read is
    named in the message and the rest are still added."""
    from flask import flash
    from services import photos
    db = get_db()
    if not db.execute('SELECT 1 FROM Activity WHERE id=?', [rid]).fetchone():
        abort(404)
    files = [f for f in request.files.getlist('photos') if f and f.filename][:photos.MAX_UPLOAD]
    pos, added, failed = photos.next_position(db, rid), 0, []
    for f in files:
        try:
            photos.save(db, rid, f.read(photos.MAX_BYTES + 1), current_app.config['DATABASE'], position=pos + added)
            added += 1
        except ValueError as e:
            heic = f.filename.lower().endswith(('.heic', '.heif'))
            failed.append(f"{f.filename}: {'HEIC pictures cannot be read yet; save it as a JPEG first' if heic else e}")
    db.commit()
    if added:
        flash(f"Added {added} photo{'' if added == 1 else 's'}.", 'success')
    if failed:
        flash('Not added: ' + '; '.join(failed) + '.', 'error')
    return redirect(url_for('activities.detail', rid=rid) + '#photosCard')


@bp.route('/<rid>/photos/<int:pid>/delete', methods=['POST'])
def delete_photo(rid, pid):
    from services import photos
    db = get_db()
    photos.delete(db, pid, rid, current_app.config['DATABASE'])
    db.commit()
    return redirect(url_for('activities.detail', rid=rid) + '#photosCard')


@bp.route('/<rid>/photos/<int:pid>/caption', methods=['POST'])
def caption_photo(rid, pid):
    """A photo's caption from the activity page (field 'caption'; empty clears it). 204, or 404 for a photo that isn't on this activity."""
    from services import photos
    db = get_db()
    if not photos.set_caption(db, pid, rid, request.form.get('caption')):
        abort(404)
    db.commit()
    return ('', 204)


@bp.route('/<rid>/photos/<int:pid>/place', methods=['POST'])
def place_photo(rid, pid):
    """Pin a photo where it was clicked on the activity's map (fields lat, lng), or take it off the map (neither). JSON {lat, lng, placedBy};
    400 for a position that isn't one, 404 for a photo that isn't on this activity."""
    from flask import jsonify
    from services import photos
    db = get_db()
    lat, lng = request.form.get('lat') or None, request.form.get('lng') or None
    if (lat is None) != (lng is None):
        return jsonify({'error': 'lat and lng go together'}), 400
    try:
        if not photos.set_place(db, pid, rid, lat, lng):
            abort(404)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    db.commit()
    r = db.execute('SELECT lat, lng, placedBy FROM ActivityPhoto WHERE id=?', [pid]).fetchone()
    return jsonify({'lat': r['lat'], 'lng': r['lng'], 'placedBy': r['placedBy']})


@bp.route('/<rid>/photos/order', methods=['POST'])
def order_photos(rid):
    """The activity's photos in the order dragged on the page (field 'id', repeated, every photo once). The first is the cover. 204, or 409 when
    the list doesn't match the photos there now (one added or deleted in another tab), so the page reloads."""
    from services import photos
    db = get_db()
    try:
        photos.reorder(db, rid, [int(i) for i in request.form.getlist('id') if i.isdigit()])
    except ValueError:
        return ('', 409)
    db.commit()
    return ('', 204)


def _send_text(text, name, mimetype):
    """A file to download: send_file writes the name in both forms a browser reads (a plain one, and filename*= for a name in another alphabet)."""
    from flask import send_file
    return send_file(io.BytesIO(text.encode('utf-8')), mimetype=mimetype, as_attachment=True, download_name=name)


def _original_menu(activity):
    """What the ⋯ menu says about the activity's original file (services/originals.py): {'format': 'FIT' or None (not known before it's
    fetched), 'where': 'kept' | 'garmin' | 'strava', 'changed': what's different here since, in words}, or None when there's none to give."""
    from services import originals
    db = get_db()
    where = originals.source(db, activity)
    if not where:
        return None
    row = originals.get(db, activity['id']) if where == 'kept' else None
    return {'where': where, 'format': originals.LABEL.get(row['format']) if row else None,
            'changed': originals.changes(row, activity) if row else None}


@bp.route('/<rid>/original')
def export_original(rid):
    """The file the activity came in, as it was (services/originals.fetch): kept here, else Garmin's upload, else the kept Strava export's."""
    from flask import flash
    from services import activity_export, friend_rides, originals
    db = get_db()
    a = db.execute('SELECT * FROM Activity WHERE id=?', [rid]).fetchone()
    if not a or friend_rides.friend_of(db, rid):        # a friend's: its file is on their Headwind, not here or in this Garmin account
        abort(404)
    try:
        o, _ = originals.fetch(db, a)
    except Exception as e:
        log.warning('Fetching the original file of %s failed', rid, exc_info=True)
        flash(f'The original file could not be fetched: {e}', 'error')
        return redirect(url_for('activities.detail', rid=rid))
    if not o or not o.data:
        flash('There is no original file for this activity.', 'error')
        return redirect(url_for('activities.detail', rid=rid))
    from flask import send_file
    return send_file(io.BytesIO(o.data), mimetype=originals.MIME.get(o.fmt, 'application/octet-stream'), as_attachment=True,
                     download_name=activity_export.filename(a, o.fmt))


@bp.route('/<rid>/gpx')
def export_gpx(rid):
    """The activity as GPX (services/activity_export.gpx): any sport with a GPS track, a friend's too."""
    from services import activity_export
    a = activity_export.load(get_db(), rid)
    text = activity_export.gpx(a) if a else None
    if not text:
        abort(404)
    return _send_text(text, activity_export.filename(a, 'gpx'), 'application/gpx+xml')


@bp.route('/<rid>/tcx')
def export_tcx(rid):
    """The activity as TCX, with its laps: any recording, with GPS or without (an indoor ride, a treadmill run)."""
    from services import activity_export
    a = activity_export.load(get_db(), rid)
    text = activity_export.tcx(a) if a else None
    if not text:
        abort(404)
    return _send_text(text, activity_export.filename(a, 'tcx'), 'application/vnd.garmin.tcx+xml')


@bp.route('/<rid>/delete', methods=['POST'])
def delete(rid):
    """Delete an activity of any sport (services/duplicates.delete_activity) and go back to the list it was opened from."""
    from services import duplicates
    db = get_db()
    duplicates.delete_activity(db, rid)
    db.commit()
    from services.ingest import after_ride_removed
    after_ride_removed()                                # every sensor, the day's burn too: a workout's calories leave it
    back = session.get('list_back')                    # the list it was opened from (dashboard.remember_list)
    return redirect(back['url'] if back else url_for('dashboard.activities_page'))


def _bulk_ids():
    ids = request.form.getlist('id') or [i for i in (request.form.get('ids') or '').split(',') if i]
    return [i.strip() for i in ids if i.strip()]


def _safe_back(default='/dashboard'):
    back = request.form.get('back') or default
    return back if back.startswith('/') and not back.startswith('//') else default


@bp.route('/bulk', methods=['POST'])
def bulk():
    """An action on activities picked on a list (services/bulk.py). Reports what happened with a flash message and goes back to the list."""
    from flask import flash
    from services import bulk as _bulk
    action = request.form.get('action')
    ids = _bulk_ids()
    back = _safe_back()
    if not ids:
        return redirect(back)
    to_int = lambda v: int(v) if (v or '').isdigit() else None
    bike, kit = request.form.get('bike'), request.form.get('kit')
    if action == 'gear':                                 # the bar's one Gear picker: "bike:<id>" for rides, "kit:<id>" for every other sport
        which, _, gid = (request.form.get('gear') or '').partition(':')
        if which not in ('bike', 'kit'):
            flash('pick a bike or other gear', 'error')
            return redirect(back)
        action, bike, kit = which, (gid if which == 'bike' else bike), (gid if which == 'kit' else kit)
    db = get_db()
    try:
        res = _bulk.apply(db, action, ids, sport=request.form.get('sport'), bike_id=to_int(bike),
                          name=request.form.get('name'),
                          commute=request.form.get('commute'), kit_id=to_int(kit), uplift_day=request.form.get('uplift'))
    except ValueError as e:
        db.rollback()
        flash(str(e), 'error')
        return redirect(back)
    db.commit()
    try:                                                # once for the whole batch, not per activity
        from services.mqtt import push_later
        if 'ride' in res['kinds'] or action == 'delete':
            push_later()                                # the nutrition sensors too
        elif 'workout' in res['kinds']:
            push_later(nutrition_only=True)
    except Exception:
        log.warning('Home Assistant update after a bulk edit failed', exc_info=True)
    verb = {'delete': 'Deleted', 'sport': 'Changed the type of', 'bike': 'Set the bike on', 'kit': 'Set the gear on',
            'rename': 'Renamed', 'dismiss': 'Cleared the flag on', 'commute': 'Marked', 'climb': "Used Strava's climb on",
            'elapsed': 'Used the elapsed time on', 'uplift': 'Marked'}[action]
    n = res['done']
    msg = f"{verb} {n} activit{'y' if n == 1 else 'ies'}"
    if action == 'commute':
        msg += ' as a commute' if request.form.get('commute') == '1' else ' as not a commute'
    if action == 'uplift':
        msg += ' as uplift days' if request.form.get('uplift') == '1' else ' as not uplift days'
    msg += '.'
    others, friends, no_lifts = res['skipped'] - res['friends'] - res['no_lifts'], res['friends'], res['no_lifts']
    if others:
        msg += f" {others} could not be changed" + {'bike': ' (only rides take a bike)', 'kit': ' (rides take a bike, not other gear)',
                                                  'climb': ' (no climb from Strava to use)',
                                                  'elapsed': ' (the elapsed time does not put them right)',
                                                  'uplift': ' (only rides outdoors and ski days can be uplift days)'}.get(action, '') + '.'
    if no_lifts:
        msg += (f" {no_lifts} had no climb that looks like a lift's: open {'it' if no_lifts == 1 else 'them'} to tick the climbs a lift or van "
                "did.")
    if friends:
        whose = "is a friend's activity" if friends == 1 else "are friends' activities"
        msg += f' {friends} {whose}, changed only on their instance.'
    flash(msg, 'success')
    return redirect(back)


@bp.route('/bulk/options')
def bulk_options():
    """What the selection bar's pickers offer: the sports, and your bikes and kit, the retired ones last (for old activities)."""
    from flask import jsonify
    from services import gear, kit
    db, rid = get_db(), whose.rider_id()
    return jsonify({'bikes': [{'id': b['id'], 'name': b['name'] + (' (retired)' if b['archived'] else '')} for b in gear.list_bikes(db, rid, include_archived=True)],
                    'kit': [{'id': k['id'], 'name': k['name'] + (' (retired)' if k['retiredOn'] else '')} for k in kit.list_kit(db, rid, include_retired=True)],
                    'sports': [{'value': s, 'label': lab, 'family': f['label']} for f in sports.tree() for s, lab in f['sports']]})


@bp.route('/bulk/download', methods=['POST'])
def bulk_download():
    """The picked activities as one zip (services/activity_export.write_zip): a GPX of each one with a track, a TCX of each recorded without,
    and activities.csv listing them all, a typed-in one (no file) included. Written to a temporary file beside the database, not held in memory."""
    import tempfile
    from flask import flash, send_file
    from services import activity_export, downloads
    ids = list(dict.fromkeys(_bulk_ids()))
    if not ids:
        return redirect(_safe_back())
    if len(ids) > activity_export.MAX_PICKED:
        flash(f'Download takes up to {activity_export.MAX_PICKED:,} activities at a time, and {len(ids):,} are picked. Pick fewer, or make '
              'a zip of every activity under Backup in Settings.', 'error')
        return redirect(_safe_back())
    f = tempfile.TemporaryFile(dir=downloads.folder(current_app.config['DATABASE']))     # gone when closed: after it's sent, or here
    try:
        got = activity_export.write_zip(get_db(), ids, f)
    except Exception:
        f.close()
        raise
    if not got['files']:
        f.close()
        flash('None of those has a recording to download: ' + ('it was' if len(ids) == 1 else 'they were') + ' typed in.', 'error')
        return redirect(_safe_back())
    f.seek(0)
    return send_file(f, mimetype='application/zip', as_attachment=True, download_name='headwind-activities.zip')


@bp.route('/flagged/delete-blips', methods=['POST'])
def delete_blips():
    """Delete every flagged ride shorter than the sanity limit (an accidental start-stop), and every recording with nothing in it, of the owner's,
    each through the bulk delete (a ride's or a workout's own delete, into Recently deleted)."""
    from services import bulk as _bulk, sanity
    from services.ingest import after_ride_removed
    db = get_db()
    _bulk.apply(db, 'delete', sanity.blip_ids(db, whose.rider_id()), how='blips')     # the owner's: the only list that offers it
    db.commit()
    after_ride_removed()                                # every sensor, the day's burn too: a walk's calories leave it
    return redirect(url_for('dashboard.dashboard'))


@bp.route('/<rid>/sport', methods=['POST'])
def change_sport(rid):
    """Change what this activity is (e.g. a walk that was recorded as a ride, or a run that was a walk), and open it again."""
    from services import convert
    db = get_db()
    try:
        res = convert.change_sport(db, None, rid, request.form.get('sport'))
        db.commit()
    except ValueError as e:
        db.rollback()
        from urllib.parse import quote
        return redirect(url_for('activities.detail', rid=rid) + '?error=' + quote(str(e)))
    return redirect(url_for('activities.detail', rid=res['id']))


@bp.route('/bulk-sport', methods=['POST'])
def bulk_sport():
    """Change the type of many activities at once (the results of a dashboard search): ids are comma-separated in `ids`. A ride that becomes another
    sport loses its bike, and the other way gets the default bike. Each one is converted by the same code as the single-activity dropdown; one that cannot be changed is skipped and counted."""
    from services import convert
    from urllib.parse import quote
    sport = request.form.get('sport')
    ids = [i for i in (request.form.get('ids') or '').split(',') if i][:5000]
    back = request.form.get('back') or '/dashboard'
    if not back.startswith('/') or back.startswith('//'):
        back = '/dashboard'
    if sport not in convert.SPORTS or not ids:
        return redirect(back)
    db = get_db()
    changed = skipped = 0
    for i in ids:
        try:
            res = convert.change_sport(db, None, i, sport)
            changed += 1 if res.get('changed') else 0
        except ValueError:
            skipped += 1
    db.commit()
    try:
        from services.mqtt import push_later
        push_later()                                    # the nutrition sensors too
    except Exception:
        log.warning('Home Assistant update after a bulk change failed', exc_info=True)
    sep = '&' if '?' in back else '?'
    return redirect(back + sep + 'typed=' + quote(f'{changed}|{skipped}|{sport}'))


_DUP_SERIES = (('heartrate', 'Heart rate', 'bpm'), ('watts', 'Power', 'W'), ('cadence', 'Cadence', 'rpm'),
               ('velocity_smooth', 'Speed', None), ('altitude', 'Elevation', None))


def _zwift_world(sport, *tracks):
    """The Zwift world a virtual ride's tracks are in, as the page draws it (services/zwift.for_page plus its credit), or None for a real ride."""
    if not sports.is_virtual(sport):
        return None
    from services import zwift
    pts = [p for c in tracks for p in c if p and len(p) >= 2 and p[0] is not None and p[1] is not None]
    w = pts and zwift.world_of(min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts))
    return dict(zwift.for_page(w), credit=zwift.CREDIT) if w else None


def _recording(row, label, t0):
    """One recording (a live ride or a set-aside one) for the duplicate view: its numbers, GPS track and streams against minutes since `t0`."""
    from services import units
    from services.duplicates import start_instant, source_label
    row = dict(row)
    try:
        streams = json.loads(row.get('streams') or '{}') or {}
    except (ValueError, TypeError):
        streams = {}
    coords = (streams.get('latlng') or {}).get('data') or []
    from_stream = bool(coords)
    if not coords and row.get('summaryPolyline'):
        try:
            import polyline as pl
            coords = pl.decode(row['summaryPolyline'])
        except Exception:
            log.warning('Activity summary polyline would not decode', exc_info=True)
    start = start_instant(row)
    offset = (start - t0).total_seconds() if start and t0 else 0
    times = (streams.get('time') or {}).get('data') or []
    conv = {'velocity_smooth': lambda v: units.speed(v), 'altitude': lambda v: units.elev(v)}
    series = {}
    for key, _, _ in _DUP_SERIES:
        raw = (streams.get(key) or {}).get('data') or []
        if not raw:
            continue
        step = max(1, len(raw) // _SAMPLE)
        series[key] = [{'x': round(((times[i] if i < len(times) else i) + offset) / 60, 2),
                        'y': round(conv[key](raw[i]), 1) if key in conv and raw[i] is not None else raw[i]} for i in range(0, len(raw), step)]
    # the minute of each map point, on the charts' clock, so hovering one shows the other. A track from the summary polyline has no times:
    # its points are spread evenly over the recording.
    track = _sample(coords, 1500)
    step = max(1, len(coords) // 1500)
    if from_stream:
        track_t = [round(((times[i] if i < len(times) else i) + offset) / 60, 2) for i in range(0, len(coords), step)]
    else:
        span = times[-1] if times else row.get('elapsedTime') or 0
        track_t = [round((offset + span * k / max(1, len(track) - 1)) / 60, 2) for k in range(len(track))]
    return {'label': label, 'source': source_label(row), 'row': row, 'start': start, 'offset': offset, 'gps_points': len(coords),
            'coords': track, 'coord_t': track_t, 'series': series, 'streams': sorted(k for k in streams if k not in ('latlng', 'altitudeGround', 'altitudeRecorded'))}


@bp.route('/<rid>/together/<other>')
def compare_together(rid, other):
    """An activity done with someone (services/together.py) side by side with theirs: both tracks on one map, the stretches together drawn
    bold, and each one's speed (or pace) and heart rate along them on one clock, with their numbers over those stretches."""
    from services import together
    data = together.side_by_side(get_db(), rid, other)
    if not data:
        abort(404)
    everyone = whose.colours()
    for p in data['people']:
        p['colour'] = whose.colour_of(p['rider_id'], everyone)
    activity = query_db('SELECT id, name, sportType, startDateLocal FROM Activity WHERE id=?', [rid], one=True)
    shared = sum(s['secs'] for s in data['stretches'])
    return render_template('together.html', activity=activity, t=data, shared_text=together.when_text(shared))


@bp.route('/<rid>/duplicate')
@bp.route('/<rid>/duplicate/<dup_id>')
def view_duplicate(rid, dup_id=None):
    """A recording set aside as a duplicate of this ride: on its own, or (?compare=1) side by side with the one that was kept."""
    from services import duplicates
    from services.duplicates import start_instant
    db = get_db()
    parked = duplicates.parked_for(db, rid)
    d = next((p for p in parked if dup_id is None or str(p['id']) == str(dup_id)), None)
    main = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [rid]).fetchone()
    if not d or not main:
        abort(404)
    other = duplicates.parked_row(db, d['id'])
    compare = request.args.get('compare') == '1'
    starts = [s for s in (start_instant(r) for r in (dict(main), other)) if s]
    t0 = min(starts) if starts else None
    recs = [_recording(other, 'Set aside', t0)]
    if compare:
        recs.insert(0, _recording(main, 'Kept', t0))
    # a virtual ride's tracks are in a Zwift world: drawn over that world's map, as the ride page does. Either recording's sport will do
    # (a Zwift ride's Garmin copy can be filed as a plain Ride), and the kept one's counts even when the set-aside one is shown alone.
    sport = next((s for s in (main['sportType'], other.get('sportType')) if sports.is_virtual(s)), None)
    zwift_world = _zwift_world(sport, *(r['coords'] for r in recs))
    return render_template('ride_duplicate.html', activity=main, dup=d, others=[p['id'] for p in parked], recs=recs, compare=compare, zwift_world=zwift_world,
                           colours=['--accent', '--info'][-len(recs):], series_meta=_DUP_SERIES)


@bp.route('/<rid>/duplicate/<dup_id>/<action>', methods=['POST'])
def resolve_duplicate(rid, dup_id, action):
    """The same ride recorded twice: use the other recording, keep both as separate rides, or discard the other one."""
    from services import duplicates
    db = get_db()
    d = db.execute("SELECT primaryId FROM ActivityDuplicate WHERE id=? AND status='parked'", [dup_id]).fetchone()
    if not d or str(d['primaryId']) != str(rid):
        abort(404)
    new_main = rid
    if action == 'swap':
        new_main = duplicates.swap(db, dup_id) or rid
    elif action == 'keep':
        duplicates.keep_both(db, dup_id)
    elif action == 'discard':
        duplicates.discard(db, dup_id)
    else:
        abort(400)
    db.commit()
    return redirect(url_for('activities.detail', rid=new_main))
