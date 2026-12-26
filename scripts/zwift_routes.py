"""Make services/zwift_data/routes.json: the names and lines of Zwift's routes and segments, from the npm package zwift-data (MIT, Andi Pätzold,
https://github.com/andipaetzold/zwift-data). services/zwift_routes.py names the route of a Zwift ride or run with it. .github/workflows/
zwift-routes.yml runs it each week and opens a pull request when the routes changed, and scripts/release.py says when the package has a newer version.
By hand, run tests/test_zwift_routes.py after it. It needs Node and a connection.

    python3 scripts/zwift_routes.py                 # the newest version of the package
    python3 scripts/zwift_routes.py 2.3.0           # this one
    python3 scripts/zwift_routes.py --if-changed    # writes nothing when the routes are the same, though the package is newer

New routes, and changes to old ones, get a line below [Unreleased] in CHANGELOG.md.
"""
import base64
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import polyline  # noqa: E402
from services.tracks import simplify  # noqa: E402

OUT = ROOT / 'services' / 'zwift_data' / 'routes.json'
CHANGELOG = ROOT / 'CHANGELOG.md'
KEEP_M = 4              # metres a line may stray from the package's
_DUMP = '''import {routes, segments} from './lib/index.js'; import {routes as rs, segments as ss} from './lib/streams/index.js';
const withLine = (all, streams) => all.map(r => ({...r, stream: streams[r.slug] || null}));
console.log(JSON.stringify({routes: withLine(routes, rs), segments: withLine(segments, ss)}));'''


def fetch(version='latest'):
    """(its version, the package's {routes, segments}, each with its stream, as Node reads them, its licence)."""
    with urlopen(f'https://registry.npmjs.org/zwift-data/{version}', timeout=60) as r:
        about = json.load(r)
    version, dist = about['version'], about['dist']
    with urlopen(dist['tarball'], timeout=60) as r:
        data = r.read()
    if 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode() != dist['integrity']:
        sys.exit(f'zwift-data@{version}: the tarball does not match the registry checksum')
    with tempfile.TemporaryDirectory() as d:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(d, filter='data')
        package = Path(d) / 'package'
        said = subprocess.run(['node', '--input-type=module', '-e', _DUMP], cwd=package, check=True, capture_output=True, encoding='utf-8').stdout
        return version, json.loads(said), (package / 'LICENSE').read_bytes()


def line_of(r):
    """The route's line, without the lead-in that some of the package's streams start with; [] for a route with no stream."""
    if not r['stream']:
        return []
    dist, points = r['stream']['distance'], r['stream']['latlng']
    lead, km = r.get('leadInDistance') or 0, r['distance']
    extra = dist[-1] / 1000 - km
    if extra > 0.3 and abs(extra - lead) < 0.15 * lead:
        points = [p for p, d in zip(points, dist) if d >= extra * 1000]
    return simplify(points, KEEP_M)


def segment_line(s):
    """A segment's line; [] for one with no stream, or with one that is far from the segment's own length (a part of it, or another one)."""
    if not s['stream'] or abs(s['stream']['distance'][-1] / 1000 / s['distance'] - 1) > 0.5:
        return []
    return simplify(s['stream']['latlng'], KEEP_M)


def rows_of(found):
    """(the routes, the segments) as the file has them."""
    routes = [{'slug': r['slug'], 'name': r['name'].strip(), 'world': r['world'], 'ride': 'cycling' in r['sports'], 'event': r['eventOnly'],
               'km': r['distance'], 'climb': r['elevation'], 'lead': r.get('leadInDistance') or 0, 'xp': r.get('experience') or 0,
               'strava': r.get('stravaSegmentUrl') or '', 'insider': r.get('zwiftInsiderUrl') or '',
               'segments': [s['segment'] for s in sorted(r.get('segmentsOnRoute') or [], key=lambda s: s['from'])],
               'line': polyline.encode(line_of(r))} for r in found['routes']]
    segments = [{'slug': s['slug'], 'name': s['name'].strip(), 'world': s['world'], 'kind': s['type'],
                 'km': round(s['stream']['distance'][-1] / 1000, 3) if segment_line(s) else s['distance'],      # of the line, which the times are on
                 'grade': s.get('avgIncline'),
                 'strava': s.get('stravaSegmentUrl') or '', 'line': polyline.encode(segment_line(s))} for s in found['segments']]
    return tuple(sorted(rows, key=lambda r: (r['world'], r['slug'])) for rows in (routes, segments))


def note(before, after):
    """The line for the changelog, or None when nothing changed. before and after: the routes and the segments of the file, together."""
    old, new = ({('kind' in r, r['slug']): r for r in rows} for rows in (before, after))
    added = sorted(f"{r['name']} ({r['world'].replace('-', ' ').title()})" for slug, r in new.items() if slug not in old)
    if added:
        return f"- **New routes and segments on the Zwift page:** {', '.join(added)}."
    return None if old == new else '- **The data of some Zwift routes or segments is newer.** This can change their map, distance or climb, and your times on them.'


def with_note(changelog, line):
    """The changelog with a line at the top of Added in [Unreleased], which gets that heading if it has none."""
    start = re.search(r'^## \[Unreleased\][^\n]*\n', changelog, re.M).end()
    after = re.search(r'^## ', changelog[start:], re.M)
    end = start + after.start() if after else len(changelog)
    unreleased, heading = changelog[start:end], '### Added\n'
    if heading in unreleased:
        unreleased = unreleased.replace(heading, heading + line + '\n', 1)
    else:
        unreleased = f'\n{heading}{line}\n' + (unreleased if unreleased.strip() else '\n')
    return changelog[:start] + unreleased + changelog[end:]


def main(*args):
    version, found, licence = fetch(*[a for a in args if not a.startswith('--')])
    routes, segments = rows_of(found)
    had = json.loads(OUT.read_text(encoding='utf-8'))
    line = note([*had['routes'], *had.get('segments', [])], [*routes, *segments])
    if not line and '--if-changed' in args:
        return print(f'zwift-data {version}: the routes and segments are the same')
    head = {'version': version, 'from': 'zwift-data, https://github.com/andipaetzold/zwift-data (its licence is in LICENSE)'}
    routes_text, segments_text = (',\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) for rows in (routes, segments))
    OUT.write_text(json.dumps(head, ensure_ascii=False)[:-1] + ', "routes": [\n' + routes_text + '\n], "segments": [\n' + segments_text + '\n]}\n', encoding='utf-8')
    (OUT.parent / 'LICENSE').write_bytes(licence)
    if line:
        CHANGELOG.write_text(with_note(CHANGELOG.read_text(encoding='utf-8'), line), encoding='utf-8')
    print(f"zwift-data {version}: {len(routes)} routes, {sum(not r['line'] for r in routes)} with no line, "
          f"{len(segments)} segments, {sum(not s['line'] for s in segments)} with no line, {OUT.stat().st_size // 1024} KB")
    print(line or 'The routes are the same')


if __name__ == '__main__':
    main(*sys.argv[1:])
