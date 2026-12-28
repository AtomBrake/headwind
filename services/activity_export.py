"""An activity as a file another app can read: GPX for one with a GPS track, TCX for one recorded without (an indoor ride, a treadmill run, a
pool swim), and a CSV of a list of them. Built from what's saved (the streams, the sport, name and notes as they are now), not the file that
came in. The activity page offers both files, the Select bar's Download a zip of the picked ones, and Settings a zip of every activity (KIND,
made in the background through services/downloads.py), which can add the file each came in where it was kept (services/originals.py) and its
photos.

GPX carries the sport in <type> (Headwind's own names, Strava's, which services/parser._map_sport reads back), the description and notes in
<desc>, and heart rate, cadence and temperature as Garmin's TrackPointExtension, with power as <power> beside it, as Strava's own GPX has it:
what Strava, Garmin Connect, Komoot and most other apps read. TCX carries the laps as well, and needs no GPS, but knows only three sports
(Biking, Running, Other)."""
import csv
import io
import json
import logging
import os
import re
import zipfile
from datetime import datetime, timedelta, timezone

from services import downloads, sports
from services import streams as _streams

log = logging.getLogger(__name__)

KIND = 'activities'                 # the export of every activity, its job in services/downloads.py
MAX_PICKED = 1000                   # the Select bar's Download, made while the browser waits: a bigger pick is refused, not cut short
CSV_NAME = 'activities.csv'
NAMESPACE = 'https://github.com/AtomBrake/headwind'                 # of Headwind's own values in a GPX: a name only, nothing is read from it

# Only what the files and the CSV need: not rawData, which can be bigger than the streams
COLUMNS = ('id', 'name', 'sportType', 'startDate', 'startDateLocal', 'distance', 'movingTime', 'elapsedTime', 'totalElevationGain',
           'calories', 'averageHeartrate', 'maxHeartrate', 'averageWatts', 'maxSpeed', 'averageCadence', 'description', 'notes', 'laps',
           'commute', 'bikeId', 'kitId', 'uplift')


def select_sql(where='a.id=?'):
    cols = ', '.join(f'a.{c}' for c in COLUMNS)
    return (f'SELECT {cols}, {_streams.sql("a")}, b.name AS bikeName, k.name AS kitName FROM Activity a '
            f'LEFT JOIN Bike b ON b.id = a.bikeId LEFT JOIN Kit k ON k.id = a.kitId WHERE {where}')


def load(db, act_id):
    """The activity's row for the functions below, or None."""
    return db.execute(select_sql(), [str(act_id)]).fetchone()


def _get(a, key):
    try:
        return a[key]
    except (KeyError, IndexError):
        return None


def _streams_of(a):
    try:
        s = json.loads(_get(a, 'streams') or '{}')
    except ValueError:
        log.warning('Activity %s streams are not valid JSON', _get(a, 'id'), exc_info=True)
        return {}
    return s if isinstance(s, dict) else {}


def _data(streams, key):
    return (streams.get(key) or {}).get('data') or []


def _at(seq, i):
    return seq[i] if i < len(seq) else None


def start_utc(a):
    """The activity's start as a naive UTC datetime. The stored UTC start (startDate) when there is one, else the local start taken as UTC:
    stamping the local time with a 'Z' put every summer ride an hour out, and a re-import beside its original."""
    from services.duplicates import instant
    start = a['startDate'] if a['startDate'] and str(a['startDate']) != str(a['startDateLocal']) else None
    dt = (instant(start + ('' if 'Z' in str(start) or '+' in str(start)[10:] else 'Z')) if start else instant(a['startDateLocal']))
    if dt is None:
        dt = datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _iso(dt):
    return dt.isoformat(timespec='seconds') + 'Z'


def _clock(start, secs):
    """The UTC time of each point (seconds from the start), as GPX and TCX write it; None where there's none."""
    return [None if v is None else _iso(start + timedelta(seconds=v)) for v in secs]


def _pad(seq, n):
    """seq as a list of n: None past its end (a stream shorter than the track)."""
    return seq[:n] + [None] * (n - len(seq)) if len(seq) != n else seq


def _esc(text):
    return (str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
            .translate({c: None for c in range(32) if c not in (9, 10, 13)}))      # control characters XML forbids


def name_of(a):
    return (a['name'] or '').strip() or (sports.label(a['sportType']) if a['sportType'] else 'Activity')


def text_of(a):
    """The description and the notes, for a file's <desc> / <Notes>: a Strava or Garmin description, then the athlete's own notes."""
    return '\n\n'.join(t.strip() for t in (_get(a, 'description'), _get(a, 'notes')) if t and t.strip())


def filename(a, ext):
    """'2026-07-01_Morning_Run.gpx': the local date and the name (any alphabet; only characters a filesystem minds are dropped), else the
    sport's name."""
    safe = re.sub(r'[^\w\s-]', '', name_of(a)).strip()
    safe = re.sub(r'\s+', '_', safe)[:60].strip('_') or re.sub(r'\W+', '_', sports.label(a['sportType'] or '') or 'activity')
    return f"{str(a['startDateLocal'] or '')[:10] or 'undated'}_{safe}.{ext}"


def _num(v, fmt):
    return None if v is None else format(v, fmt)


def gpx(a):
    """The activity as GPX text, or None without a GPS track. A point with no time stream writes no <time> (no activity here has a track
    without one, but an old one could): the start is in <metadata> all the same. Each pause starts a new <trkseg>, so another app does not draw
    or count the way across it. The climb goes in the track's <extensions> (NAMESPACE), as Headwind reads it back (parser.parse_gpx): the heights
    alone, with their noise, give more. Not an uplift day's, which is without its lifts."""
    from services.activity_detail import pause_points
    s = _streams_of(a)
    latlng = _data(s, 'latlng')
    if not any(latlng):
        return None
    alt, t, hr, cad, watts, temp = (_data(s, k) for k in ('altitude', 'time', 'heartrate', 'cadence', 'watts', 'temp'))
    start = start_utc(a)
    desc = text_of(a)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="Headwind" xmlns="http://www.topografix.com/GPX/1/1"'
           ' xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1"'
           f' xmlns:headwind="{NAMESPACE}"'
           ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
           ' xsi:schemaLocation="http://www.topografix.com/GPX/1/1 http://www.topografix.com/GPX/1/1/gpx.xsd'
           ' http://www.garmin.com/xmlschemas/TrackPointExtension/v1 http://www.garmin.com/xmlschemas/TrackPointExtensionv1.xsd">',
           f'  <metadata><name>{_esc(name_of(a))}</name><time>{_iso(start)}</time></metadata>',
           '  <trk>',
           f'    <name>{_esc(name_of(a))}</name>']
    if desc:
        out.append(f'    <desc>{_esc(desc)}</desc>')
    if a['sportType']:
        out.append(f"    <type>{_esc(a['sportType'])}</type>")
    climb = _get(a, 'totalElevationGain')
    if climb is not None and any(v is not None for v in alt) and _get(a, 'uplift') != 1:
        out.append(f'    <extensions><headwind:climb>{climb:.1f}</headwind:climb></extensions>')
    out.append('    <trkseg>')
    n = len(latlng)
    after_pause = {hi for _, hi in pause_points(s)}
    written = False                                      # a point in this <trkseg>
    alt, clock, hr, cad, watts, temp = (_pad(v, n) for v in (alt, _clock(start, t), hr, cad, watts, temp))
    for i, (ll, e, when, h, c, w, tc) in enumerate(zip(latlng, alt, clock, hr, cad, watts, temp)):     # runs for every point of thousands of activities
        if written and i in after_pause:
            out += ['    </trkseg>', '    <trkseg>']
            written = False
        if not ll or ll[0] is None or ll[1] is None:
            continue
        p = f'      <trkpt lat="{ll[0]}" lon="{ll[1]}">'
        if e is not None:
            p += f'<ele>{e:.1f}</ele>'
        if when:
            p += f'<time>{when}</time>'
        if h is not None or c is not None or tc is not None or w is not None:
            p += '<extensions>'
            if w is not None:
                p += f'<power>{w:.0f}</power>'
            if h is not None or c is not None or tc is not None:
                p += ('<gpxtpx:TrackPointExtension>' + (f'<gpxtpx:atemp>{tc:.0f}</gpxtpx:atemp>' if tc is not None else '')
                      + (f'<gpxtpx:hr>{h:.0f}</gpxtpx:hr>' if h is not None else '') + (f'<gpxtpx:cad>{c:.0f}</gpxtpx:cad>' if c is not None else '')
                      + '</gpxtpx:TrackPointExtension>')
            p += '</extensions>'
        out.append(p + '</trkpt>')
        written = True
    out += ['    </trkseg>', '  </trk>', '</gpx>', '']
    return '\n'.join(out)


def _tcx_sport(sport):
    f = sports.family(sport)
    return 'Biking' if f == 'ride' else 'Running' if f == 'run' else 'Other'


def _laps(a, t_end):
    """[(start offset s, the lap's dict)] from Activity.laps, else one lap of the activity's totals."""
    from services.activity_detail import load_laps
    laps = [l for l in ((load_laps(_get(a, 'laps'), _get(a, 'elapsedTime')) or {}).get('laps') or []) if isinstance(l, dict) and l.get('t') is not None]
    if len(laps) > 1:
        return sorted(((l['t'], l) for l in laps), key=lambda x: x[0])
    return [(0, {'secs': a['movingTime'] or a['elapsedTime'] or t_end, 'dist': a['distance'], 'hr': _get(a, 'averageHeartrate'),
                 'maxHr': _get(a, 'maxHeartrate'), 'cad': _get(a, 'averageCadence'), 'mps_max': _get(a, 'maxSpeed'),
                 'watts': _get(a, 'averageWatts'), 'kcal': _get(a, 'calories')})]


def tcx(a):
    """The activity as TCX text, with its laps, or None without a time stream (one typed in: nothing to put in a track, and apps refuse a TCX
    with none). Positions when it has a track."""
    s = _streams_of(a)
    t = _data(s, 'time')
    if not t:
        return None
    latlng, alt, dist, hr, cad, watts, speed = (_data(s, k) for k in ('latlng', 'altitude', 'distance', 'heartrate', 'cadence', 'watts',
                                                                       'velocity_smooth'))
    start, sport = start_utc(a), _tcx_sport(a['sportType'])
    cad_tag = 'RunCadence' if sport == 'Running' else None      # a run's cadence goes in the extension, as Garmin writes it
    laps = _laps(a, t[-1])
    bounds = [off for off, _ in laps[1:]] + [float('inf')]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"'
           ' xmlns:ns3="http://www.garmin.com/xmlschemas/ActivityExtension/v2">',
           '  <Activities>',
           f'    <Activity Sport="{sport}">',
           f'      <Id>{_iso(start)}</Id>']
    i, n = 0, len(t)
    for (off, lap), end in zip(laps, bounds):
        first = i
        while i < n and (t[i] is None or t[i] < end):
            i += 1
        pts = range(first, i)
        secs = lap.get('secs')
        if secs is None:
            secs = (min(end, t[-1]) - off) if end != float('inf') else (t[-1] - off)
        d = lap.get('dist')
        if d is None and dist and pts:
            d = (_at(dist, i - 1) or 0) - (_at(dist, first) or 0)
        out.append(f'      <Lap StartTime="{_iso(start + timedelta(seconds=off))}">')
        out.append(f'        <TotalTimeSeconds>{float(secs or 0):.1f}</TotalTimeSeconds>')
        out.append(f'        <DistanceMeters>{float(d or 0):.1f}</DistanceMeters>')
        if lap.get('mps_max'):
            out.append(f"        <MaximumSpeed>{lap['mps_max']:.3f}</MaximumSpeed>")
        out.append(f"        <Calories>{int(round(lap.get('kcal') or 0))}</Calories>")
        if lap.get('hr'):
            out.append(f"        <AverageHeartRateBpm><Value>{int(round(lap['hr']))}</Value></AverageHeartRateBpm>")
        if lap.get('maxHr'):
            out.append(f"        <MaximumHeartRateBpm><Value>{int(round(lap['maxHr']))}</Value></MaximumHeartRateBpm>")
        out.append('        <Intensity>Active</Intensity>')
        if lap.get('cad') and not cad_tag:
            out.append(f"        <Cadence>{min(254, int(round(lap['cad'])))}</Cadence>")
        out.append('        <TriggerMethod>Manual</TriggerMethod>')
        if pts:
            out.append('        <Track>')
            for j in pts:
                if t[j] is None:
                    continue
                p = [f'<Trackpoint><Time>{_iso(start + timedelta(seconds=t[j]))}</Time>']
                ll = _at(latlng, j)
                if ll and ll[0] is not None and ll[1] is not None:
                    p.append(f'<Position><LatitudeDegrees>{ll[0]}</LatitudeDegrees><LongitudeDegrees>{ll[1]}</LongitudeDegrees></Position>')
                if _at(alt, j) is not None:
                    p.append(f'<AltitudeMeters>{_at(alt, j):.1f}</AltitudeMeters>')
                if _at(dist, j) is not None:
                    p.append(f'<DistanceMeters>{_at(dist, j):.1f}</DistanceMeters>')
                if _at(hr, j):                                   # 0 isn't a heart rate, and the schema says at least 1
                    p.append(f'<HeartRateBpm><Value>{int(round(_at(hr, j)))}</Value></HeartRateBpm>')
                c = _at(cad, j)
                if c is not None and not cad_tag:
                    p.append(f'<Cadence>{min(254, int(round(c)))}</Cadence>')
                ext = ''.join(f'<ns3:{tag}>{v}</ns3:{tag}>' for tag, v in (('Speed', _num(_at(speed, j), '.3f')),
                                                                         ('Watts', _num(_at(watts, j), '.0f')),
                                                                         (cad_tag, _num(c, '.0f') if cad_tag else None)) if v is not None)
                if ext:
                    p.append(f'<Extensions><ns3:TPX>{ext}</ns3:TPX></Extensions>')
                p.append('</Trackpoint>')
                out.append('          ' + ''.join(p))
            out.append('        </Track>')
        if lap.get('watts'):
            out.append(f"        <Extensions><ns3:LX><ns3:AvgWatts>{int(round(lap['watts']))}</ns3:AvgWatts></ns3:LX></Extensions>")
        out.append('      </Lap>')
    desc = text_of(a)
    if desc:
        out.append(f'      <Notes>{_esc(desc)}</Notes>')
    out += ['    </Activity>', '  </Activities>', '</TrainingCenterDatabase>', '']
    return '\n'.join(out)


def best_file(a):
    """(filename, text) of the file that says most about the activity: GPX with a track, else TCX; None for one typed in."""
    text = gpx(a)
    if text:
        return filename(a, 'gpx'), text
    text = tcx(a)
    return (filename(a, 'tcx'), text) if text else None


def _hms(secs):
    if secs is None:
        return ''
    secs = int(round(secs))
    return f'{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}'


def _round(v, nd=0):
    return '' if v is None else (int(round(v)) if nd == 0 else round(v, nd))


CSV_HEADER = ('Date', 'Sport', 'Name', 'Distance (km)', 'Moving time', 'Elapsed time', 'Climb (m)', 'Calories', 'Average heart rate',
              'Average power (W)', 'Gear', 'Commute', 'Description', 'Notes', 'File', 'Headwind id')


def csv_row(a, file_name):
    return (str(a['startDateLocal'] or '').replace('T', ' ')[:19], sports.label(a['sportType']) if a['sportType'] else '', name_of(a),
            _round((a['distance'] or 0) / 1000, 3) if a['distance'] is not None else '', _hms(a['movingTime']), _hms(a['elapsedTime']),
            _round(a['totalElevationGain']), _round(a['calories']), _round(a['averageHeartrate']), _round(a['averageWatts']),
            a['bikeName'] or a['kitName'] or '', 'yes' if a['commute'] else '', (a['description'] or '').strip(), (a['notes'] or '').strip(),
            file_name or '', a['id'])


def _unique(stem, taken):
    """stem, or stem_2, stem_3… when two on one day have the same name: each activity's files share one stem."""
    s, k = stem, 2
    while s in taken:
        s, k = f'{stem}_{k}', k + 1
    taken.add(s)
    return s


def _photo_files(db, act_id, d):
    """The paths of the activity's photos (full size, not the thumbnails) and videos, in their order, of those on disk."""
    from services import photos as _photos
    out = []
    for r in _photos.for_activity(db, act_id):
        path = os.path.join(d, r['filename'])
        if _photos.valid_name(r['filename']) and os.path.isfile(path):
            out.append(path)
    return out


def write_zip(db, ids, out, report=None, originals=False, photos=False):
    """Write a zip of the activities (ids, in that order) to out (a path or a binary file): each one's best_file, and activities.csv listing
    every one, its File column blank for one with no file (typed in). originals: each one's kept original file too (services/originals.py), in
    originals/ under the same name as its rebuilt one, with an Original file column; photos: its photos, full size, in photos/ as
    <name>_1.jpg, <name>_2.jpg…, with a Photos column (its videos among them, as <name>_3.mp4). Activities are read one at a time, so a big export doesn't sit in memory.
    Returns {'files': how many rebuilt files, 'listed': rows in the CSV, 'no_file': names of those without one, 'originals': how many,
    'photos': how many}."""
    from services import originals as _originals
    from services import photos as _photos
    stems, rows, no_file = set(), [], []
    n_files = n_orig = n_photos = 0
    photo_dir = _photos.photo_dir(_originals._db_path(db)) if photos else None
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, act_id in enumerate(ids, 1):
            a = load(db, act_id)
            if not a:
                continue
            made = best_file(a)
            orig = _originals.get(db, a['id']) if originals else None
            data = _originals.read(db, orig) if orig else None
            pics = _photo_files(db, a['id'], photo_dir) if photos else []
            fname = orig_name = None
            pic_names = []
            if made or data or pics:
                stem = _unique(filename(a, 'x')[:-2], stems)
                if made:
                    fname = f"{stem}.{made[0].rsplit('.', 1)[1]}"
                    z.writestr(fname, made[1])
                    n_files += 1
                if data:
                    orig_name = f"{_originals.FOLDER}/{stem}.{orig['format']}"
                    z.writestr(orig_name, data)
                    n_orig += 1
                for i, path in enumerate(pics, 1):
                    name = f'photos/{stem}_{i}{os.path.splitext(path)[1]}'
                    z.write(path, name, compress_type=zipfile.ZIP_STORED)      # a JPEG or an MP4 doesn't squeeze
                    pic_names.append(name)
                n_photos += len(pic_names)
            if not made:
                no_file.append(name_of(a))
            row = csv_row(a, fname)
            extra = ((orig_name or '',) if originals else ()) + (('; '.join(pic_names),) if photos else ())
            rows.append(row[:-1] + extra + row[-1:])
            if report and n % 50 == 0:
                report(f'{n:,} of {len(ids):,} activities', pct=int(n * 100 / len(ids)))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(CSV_HEADER[:-1] + (('Original file',) if originals else ()) + (('Photos',) if photos else ()) + CSV_HEADER[-1:])
        w.writerows(rows)
        z.writestr(CSV_NAME, '\ufeff' + buf.getvalue())         # the BOM: Excel reads it as UTF-8, not as its own code page
    return {'files': n_files, 'listed': len(rows), 'no_file': no_file, 'originals': n_orig, 'photos': n_photos}


def extras(db, rider_id, db_path):
    """What the export's boxes would add for the athlete: {'originals': (how many kept, bytes on disk), 'photos': (how many, bytes), 'videos':
    (how many of those photos are videos, 0)}."""
    from services import photos as _photos
    rows = db.execute("SELECT 'o', COUNT(*), COALESCE(SUM(o.stored), 0) FROM ActivityOriginal o JOIN Activity a ON a.id = o.activityId "
                      "WHERE a.riderId=? UNION ALL SELECT 'p', p.filename, NULL FROM ActivityPhoto p JOIN Activity a ON a.id = p.activityId "
                      "WHERE a.riderId=?", [rider_id, rider_id]).fetchall()       # one statement: the Settings page counts them
    o = next(r[1:] for r in rows if r[0] == 'o')
    names = [r[1] for r in rows if r[0] == 'p']
    d = _photos.photo_dir(db_path)
    size = 0
    for name in names:
        try:
            size += os.path.getsize(os.path.join(d, name))
        except OSError:
            pass
    return {'originals': (o[0], o[1]), 'photos': (len(names), size), 'videos': (sum(map(_photos.is_video, names)), 0)}


def all_ids(db, rider_id):
    """Every activity of the athlete's, oldest first."""
    return [r[0] for r in db.execute('SELECT id FROM Activity WHERE riderId=? ORDER BY startDateLocal, id', [rider_id])]


@downloads.maker(KIND)
def _make(args, work_dir, report):
    from database import get_db
    db = get_db()
    ids = all_ids(db, args['rider'])
    path = os.path.join(work_dir, 'activities.zip')
    report(f'0 of {len(ids):,} activities', pct=0)
    write_zip(db, ids, path, report, originals=bool(args.get('originals')), photos=bool(args.get('photos')))
    return path

