"""An activity as a file another app can read: GPX for one with a GPS track, TCX for one recorded without (an indoor ride, a treadmill run, a
pool swim), and a CSV of a list of them. Built from what's saved (the streams, the sport, name and notes as they are now), not the file that
came in, which isn't kept. The activity page offers both files, the Select bar's Download a zip of the picked ones, and Settings a zip of every
activity (KIND, made in the background through services/downloads.py).

GPX carries the sport in <type> (Headwind's own names, Strava's, which services/parser._map_sport reads back), the description and notes in
<desc>, and heart rate, cadence and temperature as Garmin's TrackPointExtension, with power as <power> beside it, as Strava's own GPX has it:
what Strava, Garmin Connect, Komoot and most other apps read. TCX carries the laps as well, and needs no GPS, but knows only three sports
(Biking, Running, Other)."""
import csv
import io
import json
import logging
import re
import zipfile
from datetime import datetime, timedelta, timezone

from services import downloads, sports
from services import streams as _streams

log = logging.getLogger(__name__)

KIND = 'activities'                 # the export of every activity, its job in services/downloads.py
MAX_PICKED = 1000                   # the Select bar's Download, made while the browser waits: a bigger pick is refused, not cut short
CSV_NAME = 'activities.csv'

# Only what the files and the CSV need: not rawData, which can be bigger than the streams
COLUMNS = ('id', 'name', 'sportType', 'startDate', 'startDateLocal', 'distance', 'movingTime', 'elapsedTime', 'totalElevationGain',
           'calories', 'averageHeartrate', 'maxHeartrate', 'averageWatts', 'maxSpeed', 'averageCadence', 'description', 'notes', 'laps',
           'commute', 'bikeId', 'kitId')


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
    without one, but an old one could): the start is in <metadata> all the same."""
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
    out.append('    <trkseg>')
    n = len(latlng)
    alt, clock, hr, cad, watts, temp = (_pad(v, n) for v in (alt, _clock(start, t), hr, cad, watts, temp))
    for ll, e, when, h, c, w, tc in zip(latlng, alt, clock, hr, cad, watts, temp):     # a loop that runs for every point of thousands of activities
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
    out += ['    </trkseg>', '  </trk>', '</gpx>', '']
    return '\n'.join(out)


def _tcx_sport(sport):
    f = sports.family(sport)
    return 'Biking' if f == 'ride' else 'Running' if f == 'run' else 'Other'


def _laps(a, t_end):
    """[(start offset s, the lap's dict)] from Activity.laps, else one lap of the activity's totals."""
    from services.activity_detail import load_laps
    laps = [l for l in ((load_laps(_get(a, 'laps')) or {}).get('laps') or []) if isinstance(l, dict) and l.get('t') is not None]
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


def write_zip(db, ids, out, report=None):
    """Write a zip of the activities (ids, in that order) to out (a path or a binary file): each one's best_file, and activities.csv listing
    every one, its File column blank for one with no file (typed in). Activities are read one at a time, so a big export doesn't sit in memory.
    Returns {'files': how many files, 'listed': rows in the CSV, 'no_file': names of those without one}."""
    names, rows, no_file = set(), [], []
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, act_id in enumerate(ids, 1):
            a = load(db, act_id)
            if not a:
                continue
            made = best_file(a)
            fname = None
            if made:
                fname, text = made
                stem, ext = fname.rsplit('.', 1)
                k = 2
                while fname in names:                            # two on one day with the same name
                    fname, k = f'{stem}_{k}.{ext}', k + 1
                names.add(fname)
                z.writestr(fname, text)
            else:
                no_file.append(name_of(a))
            rows.append(csv_row(a, fname))
            if report and n % 50 == 0:
                report(f'{n:,} of {len(ids):,} activities', pct=int(n * 100 / len(ids)))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(CSV_HEADER)
        w.writerows(rows)
        z.writestr(CSV_NAME, '﻿' + buf.getvalue())         # the BOM: Excel reads it as UTF-8, not as its own code page
    return {'files': len(names), 'listed': len(rows), 'no_file': no_file}


def all_ids(db, rider_id):
    """Every activity of the athlete's, oldest first."""
    return [r[0] for r in db.execute('SELECT id FROM Activity WHERE riderId=? ORDER BY startDateLocal, id', [rider_id])]


@downloads.maker(KIND)
def _make(args, work_dir, report):
    import os
    from database import get_db
    db = get_db()
    ids = all_ids(db, args['rider'])
    path = os.path.join(work_dir, 'activities.zip')
    report(f'0 of {len(ids):,} activities', pct=0)
    write_zip(db, ids, path, report)
    return path

