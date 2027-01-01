"""Segments as a file (services/segment_file.py, the Segments page's Export or import): our own out as one versioned JSON file that says nothing
else about us, and someone's in, checked one by one, added as ours and matched in the background. The whole app, on throwaway databases."""
import io
import json
import random
import re

import pytest

import database
from services import jobs, privacy_zones, segment_file, segment_sources, segments
from services.sports import SEGMENT_FAMILIES
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)
from tests.test_segment_race import add_ride, add_segment, at, line_shape, on, rows, up

SPORTS = {'ride': ('Ride', 6), 'foot': ('Run', 3), 'swim': ('OpenWaterSwim', 1), 'paddle': ('Kayak', 2), 'wind': ('Windsurf', 6),
          'snow': ('AlpineSki', 8), 'skate': ('InlineSkate', 5)}


def exported(client, query=''):
    r = client.get('/segments/file/export' + query)
    assert r.status_code == 200, r.get_data(as_text=True)
    return json.loads(r.data)


def names(doc):
    return [s['name'] for s in doc['segments']]


def send(client, data):
    data = data if isinstance(data, bytes) else json.dumps(data).encode()
    return client.post('/segments/file/import', data={'file': (io.BytesIO(data), 'x.json')}, content_type='multipart/form-data')


def said(r):
    """'2 added, 1 already here, 0 rejected' as the page has it, or its error."""
    html = r.get_data(as_text=True)
    m = re.search(r'<strong>(.* rejected)\.</strong>', html) or re.search(r'role="alert">(.*?)</div>', html)
    return m.group(1)


def entry(name='Hill', x=0, family='ride', **kw):
    shape = line_shape(x)
    return {'name': name, 'family': family, 'startLat': shape[0][0], 'startLng': shape[0][1], 'endLat': shape[-1][0], 'endLng': shape[-1][1],
            'distanceM': 1200.0, 'elevationGainM': 40.0, 'polyline': shape, **kw}


def doc(*segs, **kw):
    return {'format': 'headwind-segments', 'version': 1, 'segments': list(segs), **kw}


def segs(app):
    return rows(app, 'SELECT name, sport, private, friendId FROM Segment ORDER BY id')


def wipe(app):
    on(app, lambda d: (d.execute('DELETE FROM SegmentEffort'), d.execute('DELETE FROM Segment')))


# ── There and back ───────────────────────────────────────────────

def test_every_sport_goes_out_and_comes_back_the_same_and_is_matched(client):
    app = client.application

    def fill(d):
        for i, f in enumerate(SEGMENT_FAMILIES):
            sport, v = SPORTS[f]
            add_segment(d, f'Line {f} é 🏔️', family=f, x=i * 5000)
            add_ride(d, f'act-{f}', '2026-10-01', up(v, x=i * 5000), sport=sport)
    on(app, fill)
    shape = f"SELECT {', '.join(k for k in segment_sources.FIELDS if k != 'family')}, sport FROM Segment ORDER BY name"
    before = rows(app, shape)
    efforts = 'SELECT s.name, e.activityId, e.elapsedSecs, e.isPR FROM SegmentEffort e JOIN Segment s ON s.id = e.segmentId ORDER BY 1'
    timed = rows(app, efforts)
    assert len(before) == len(timed) == 7
    r = client.get('/segments/file/export')
    assert r.headers['Content-Disposition'] == 'attachment; filename="headwind-segments.json"'
    wipe(app)
    assert said(send(client, r.data)) == '7 added, 0 already here, 0 rejected'
    after = rows(app, shape)
    for a, b in zip(before, after):
        assert [a[i] for i in (0, 6, 1, 8)] == [b[i] for i in (0, 6, 1, 8)]                  # name, length, climb, kind
        assert list(b[2:6]) == pytest.approx(list(a[2:6]), abs=1e-6)
        assert [q for p in json.loads(b[7]) for q in p] == pytest.approx([q for p in json.loads(a[7]) for q in p], abs=1e-6)
    assert rows(app, efforts) == []                                                          # not while the page waits
    jobs.run_queued(app)
    assert rows(app, efforts) == timed
    assert client.get('/segments/file/export').data == r.data                                # and out again, byte for byte


def test_one_kind_only(client):
    on(client.application, lambda d: (add_segment(d, 'Road'), add_segment(d, 'Path', family='foot', x=3000)))
    assert names(exported(client)) == ['Path', 'Road']
    assert names(exported(client, '?family=foot')) == ['Path']
    assert client.get('/segments/file/export?family=foot').headers['Content-Disposition'].endswith('headwind-segments-foot.json"')
    assert client.get('/segments/file/export?family=horse').status_code == 400


# ── What the file says, and doesn't ──────────────────────────────

def test_the_file_has_only_the_segments(client):
    app = client.application

    def fill(d):
        sid = add_segment(d)
        add_ride(d, 'secret-ride-77', '2026-10-01', up())
        d.execute("UPDATE Segment SET sourceActivityId='secret-ride-77', createdAt='2026-10-02 09:00:00', polyline=? WHERE id=?",
                  [json.dumps([[*p, 1759312800 + i] for i, p in enumerate(line_shape())]), sid])       # a time beside each point: not sent
    on(app, fill)
    data = client.get('/segments/file/export').get_data(as_text=True)
    d = json.loads(data)
    assert set(d) == {'format', 'version', 'segments'} and d['version'] == 1
    assert set(d['segments'][0]) == set(segment_file.KEYS)
    assert all(len(p) == 2 for p in d['segments'][0]['polyline'])
    for word in ('secret', '2026', '17593', 'Tom', 'effort', 'elapsed', '"id"'):
        assert word not in data


def test_a_friends_and_a_races_segments_arent_exported(client):
    def fill(d):
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'https://sam.example', 'x')")
        add_segment(d, 'Mine')
        d.execute('UPDATE Segment SET friendId=1, sourceSegId=5 WHERE id=?', [add_segment(d, 'Theirs', x=3000)])
        d.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [add_segment(d, 'Raced', x=6000)])
    on(client.application, fill)
    assert names(exported(client, '?private=1&zones=1')) == ['Mine']


def test_private_ones_only_when_chosen(client):
    def fill(d):
        add_segment(d, 'Open')
        d.execute('UPDATE Segment SET private=1 WHERE id=?', [add_segment(d, 'Hidden', x=3000)])
    on(client.application, fill)
    assert names(exported(client)) == ['Open']
    assert names(exported(client, '?private=1')) == ['Hidden', 'Open']
    html = client.get('/segments/file').get_data(as_text=True)
    assert 'Include 1 private segment</label>' in html and 'name="private" value="1" checked' not in html


def test_one_touching_a_privacy_zone_is_warned_about_and_left_out_unless_chosen(client):
    """The zone is at the middle of Through's line, whose ends are both well outside it: the friends' feed would send that one."""
    def fill(d):
        add_segment(d, 'Through')
        add_segment(d, 'Clear', x=5000)
        two = add_segment(d, 'Two points', x=10000)                                            # neither point in the zone, the line between is
        d.execute('UPDATE Segment SET polyline=? WHERE id=?', [json.dumps([at(10000, 200), at(10000, 1400)]), two])
        for x in (0, 10000):
            privacy_zones.add(d, 1, 'Home', *at(x, 800), radius=200, rng=random.Random(1))
    on(client.application, fill)
    html = client.get('/segments/file').get_data(as_text=True)
    warn = html.split('seg-warn">')[1].split('</div>')[0]
    assert '2 segments go into a privacy zone' in warn and 'Through' in warn and 'Two points' in warn and 'Clear' not in warn
    assert names(exported(client)) == ['Clear']
    assert names(exported(client, '?zones=1')) == ['Clear', 'Through', 'Two points']


def test_a_private_one_in_a_zone_needs_both(client):
    def fill(d):
        d.execute('UPDATE Segment SET private=1 WHERE id=?', [add_segment(d)])
        privacy_zones.add(d, 1, 'Home', *at(0, 800))
    on(client.application, fill)
    for q in ('', '?private=1', '?zones=1'):
        r = client.get('/segments/file/export' + q)
        assert r.status_code == 400 and 'no segments to export' in said(r)
    assert names(exported(client, '?private=1&zones=1')) == ['Hill']


def test_one_the_import_would_refuse_isnt_exported_and_is_listed(client):
    def fill(d):
        add_segment(d, 'Good')
        d.execute('UPDATE Segment SET distanceM=9e5 WHERE id=?', [add_segment(d, 'Odd', x=3000)])
    on(client.application, fill)
    assert names(exported(client)) == ['Good']
    assert 'Headwind cannot export 1 segment' in client.get('/segments/file').get_data(as_text=True)


# ── Already here ─────────────────────────────────────────────────

def test_ones_already_here_are_skipped(client):
    app = client.application
    on(app, lambda d: add_segment(d, 'My name for it'))
    near = entry('Theirs', x=4)                                                               # the same hill, recorded 4 m to one side
    r = send(client, doc(near, entry('New', x=3000), entry('New again', x=3003), entry('On foot', family='foot')))
    assert said(r) == '2 added, 2 already here, 0 rejected'
    assert [s[0] for s in segs(app)] == ['My name for it', 'New', 'On foot']
    assert 'here as “My name for it”' in r.get_data(as_text=True)
    n = rows(app, 'SELECT COUNT(*) FROM Job')
    r = send(client, doc(near, entry('New', x=3000)))
    assert said(r) == '0 added, 2 already here, 0 rejected' and 'fileMatching' not in r.get_data(as_text=True)
    assert rows(app, 'SELECT COUNT(*) FROM Job') == n                                         # nothing new, nothing to match


def test_a_sibling_down_the_same_hill_is_a_segment_of_its_own(client):
    on(client.application, lambda d: add_segment(d))
    shape = line_shape(bulge=35)
    s = entry('Other line', polyline=shape, distanceM=sum(segments._haversine(*a, *b) for a, b in zip(shape, shape[1:])))
    assert said(send(client, doc(s))) == '1 added, 0 already here, 0 rejected'


def test_a_friends_segment_stays_theirs(client):
    def fill(d):
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'https://sam.example', 'x')")
        d.execute('UPDATE Segment SET friendId=1, sourceSegId=5 WHERE id=?', [add_segment(d)])
    on(client.application, fill)
    r = send(client, doc(entry()))
    assert said(r) == '0 added, 1 already here, 0 rejected' and 'Add to my segments' in r.get_data(as_text=True)
    assert segs(client.application) == [('Hill', 'ride', 0, 1)]


def test_one_here_only_for_a_race_becomes_ours_not_a_second(client):
    on(client.application, lambda d: d.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [add_segment(d)]))
    assert said(send(client, doc(entry('Named')))) == '1 added, 0 already here, 0 rejected'
    assert rows(client.application, 'SELECT name, challengeOnly, friendId FROM Segment') == [('Named', 0, None)]


# ── Ours from then on ────────────────────────────────────────────

@pytest.mark.parametrize('private', [0, 1])
def test_new_ones_follow_the_new_segments_start_private_setting(client, private):
    app = client.application
    on(app, lambda d: d.execute('UPDATE Settings SET newSegmentsPrivate=? WHERE id=1', [private]))
    html = send(client, doc(entry())).get_data(as_text=True)
    assert segs(app) == [('Hill', 'ride', private, None)]
    assert ('and private' in html) == bool(private)


def test_only_the_new_ones_are_matched_with_progress(client):
    app = client.application

    def fill(d):
        old = add_segment(d, 'Old')
        add_ride(d, 'a', '2026-10-01', up())
        add_ride(d, 'b', '2026-10-02', up(x=3000))
        add_ride(d, 'c', '2026-10-03', up(5, x=3000))
        d.execute('DELETE FROM SegmentEffort')                                                 # a scan of Old would bring its effort back
        return old
    old = on(app, fill)
    html = send(client, doc(entry('New', x=3000))).get_data(as_text=True)
    job = int(re.search(r'data-job="(\d+)"', html).group(1))
    new = rows(app, "SELECT id FROM Segment WHERE name='New'")[0][0]
    assert json.loads(rows(app, 'SELECT args FROM Job WHERE id=%d' % job)[0][0]) == {'segments': [new]}
    assert client.get(f'/tasks/job/{job}').get_json()['state'] == 'queued'
    jobs.run_queued(app)
    d = client.get(f'/tasks/job/{job}').get_json()
    assert d['state'] == 'done' and d['progress'] == {'done': 2, 'total': 2, 'text': '2 efforts found'}
    assert rows(app, 'SELECT segmentId, activityId, isPR FROM SegmentEffort ORDER BY 2') == [(new, 'b', 1), (new, 'c', 0)]
    assert old != new


# ── Bad files ────────────────────────────────────────────────────

@pytest.mark.parametrize('data, why', [
    (b'', 'is not a Headwind segment file'),
    (b'\x89PNG\r\n\x1a\n\xff\xfe', 'is not a Headwind segment file'),
    (b'<gpx></gpx>', 'is not a Headwind segment file'),
    (json.dumps(doc(entry())).encode()[:-40], 'a part of it is missing'),
    (b'[' * 200_000, 'is not a Headwind segment file'),
    (b'9' * 5000, 'is not a Headwind segment file'),
    ([entry()], 'is not a Headwind segment file'),
    ({'segments': [entry()]}, 'is not a Headwind segment file'),
    (doc(entry(), format='other'), 'is not a Headwind segment file'),
    (doc(entry(), version=2), 'from a newer Headwind'),
    (doc(entry(), version=0), 'does not know the version'),
    (doc(entry(), version=None), 'does not know the version'),
    (doc(entry(), version='1'), 'does not know the version'),
    (doc(entry(), version=True), 'does not know the version'),
    (doc(entry(), version=1.0), 'does not know the version'),
    (doc(), 'no segments in that file'),
    (doc(segments={'a': 1}), 'no segments in that file'),
])
def test_a_file_that_isnt_one_is_refused_whole(client, data, why):
    r = send(client, data)
    assert r.status_code == 400 and why in said(r)
    assert segs(client.application) == [] and rows(client.application, 'SELECT * FROM Job') == []


def test_too_big_or_too_many_is_refused(client, monkeypatch):
    monkeypatch.setattr(segment_file, 'MAX_SEGMENTS', 2)
    r = send(client, doc(entry(), entry(x=3000), entry(x=6000)))
    assert r.status_code == 400 and '3 segments. The maximum for one file is 2' in said(r)
    monkeypatch.setattr(segment_file, 'MAX_BYTES', 500)
    r = send(client, doc(entry()))
    assert r.status_code == 400 and 'too large' in said(r)
    on(client.application, lambda d: add_segment(d))
    assert 'too many for one file' in said(client.get('/segments/file/export'))               # nor is one made that couldn't be read
    assert client.post('/segments/file/import').status_code == 400                            # no file at all


HUGE = 10 ** 400        # JSON has no largest number, and float() raises OverflowError on this one
BAD = [
    (None, 'it is not a segment'),
    ('Hill', 'it is not a segment'),
    (entry(family='horse'), 'does not know its type'),
    (entry(family=['ride']), 'does not know its type'),
    ({k: v for k, v in entry().items() if k != 'family'}, 'does not know its type'),
    (entry(startLat=91), 'is not on the map'),
    (entry(startLat=HUGE), 'is not on the map'),
    (entry(endLng=float('nan')), 'is not on the map'),
    (entry(endLat=None), 'is not on the map'),
    (entry(polyline='x'), 'line is damaged'),
    (entry(polyline='[' * 200_000), 'line is damaged'),
    (entry(polyline=[]), 'line is damaged'),
    (entry(polyline=[[51.5, -0.12], [51.5, HUGE]]), 'line is damaged'),
    (entry(polyline=[[51.5, -0.12], {'lat': 51.6}]), 'line is damaged'),
    (entry(polyline=line_shape(x=2000)), 'from its start to its finish'),
    (entry(polyline=line_shape()[::-1]), 'from its start to its finish'),
    (entry(distanceM=5), 'no length'),
    (entry(distanceM=-1200), 'no length'),
    (entry(distanceM=float('inf'), polyline=None), 'no length'),
    (entry(distanceM=100), 'different from the length of its line'),
    (entry(distanceM=50_000), 'different from the length of its line'),
    (entry(distanceM=100, polyline=None), 'different from the length of its line'),
]


def test_a_bad_segment_doesnt_lose_the_good_ones(client):
    good = [entry('First', x=3000), entry('Last', x=6000)]
    r = send(client, doc(good[0], *(b for b, _ in BAD), good[1]))
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and said(r) == f'2 added, 0 already here, {len(BAD)} rejected'
    assert [s[0] for s in segs(client.application)] == ['First', 'Last']
    whys = re.findall(r'\(number (\d+) in the file\): (.*?)</span>', html)
    assert [int(n) for n, _ in whys] == list(range(2, 2 + len(BAD)))
    for (_, got), (_, want) in zip(whys, BAD):
        assert want in got


def test_odd_but_usable_values_are_put_right(client):
    app = client.application
    r = send(client, doc(
        entry('<script>alert(1)</script>'),
        entry('Two\nlines\x00 \ud800end', x=3000),                                             # half a surrogate pair: SQLite can't store it
        entry(None, x=6000), entry('x' * 5000, x=9000),
        entry('Climb', x=12000, elevationGainM=HUGE, id=5, private=0, friendId=3, efforts=[1]),  # keys it doesn't know are ignored
        entry('No line', x=15000, polyline=None), entry('No length', x=18000, distanceM=None)))
    assert said(r) == '7 added, 0 already here, 0 rejected'
    assert [s[0] for s in segs(app)] == ['<script>alert(1)</script>', 'Two lines end', 'Segment', 'x' * 200, 'Climb', 'No line', 'No length']
    assert '<script>alert(1)' not in r.get_data(as_text=True)
    assert rows(app, "SELECT elevationGainM, friendId FROM Segment WHERE name='Climb'") == [(None, None)]
    assert rows(app, "SELECT ROUND(distanceM / 10) FROM Segment WHERE name='No length'") == [(120,)]


def test_many_lines_between_the_same_places_stop_at_a_limit(client, monkeypatch):
    monkeypatch.setattr(segment_sources, 'MAX_SAME_ENDS', 3)
    lines = [entry(f'Line {i}', polyline=line_shape(bulge=60 * i)) for i in range(5)]
    for s in lines:
        s['distanceM'] = sum(segments._haversine(*a, *b) for a, b in zip(s['polyline'], s['polyline'][1:]))
    r = send(client, doc(*lines, entry('Elsewhere', x=3000)))
    assert said(r) == '4 added, 0 already here, 2 rejected' and 'there are already too many segments from' in r.get_data(as_text=True)
    assert said(send(client, doc(*lines[:3]))) == '0 added, 3 already here, 0 rejected'


def test_what_there_was_no_time_to_compare_comes_in_another_time(client, monkeypatch):
    """The ones already in are known without comparing, so the same file sent again gets further."""
    on(client.application, lambda d: add_segment(d, 'Kept'))
    data = exported(client)
    data['segments'].append(entry('Late', x=3000))
    monkeypatch.setattr(segment_file, 'COMPARE_S', -1)
    r = send(client, data)
    assert said(r) == '0 added, 1 already here, 1 rejected' and 'Import the file again' in r.get_data(as_text=True)
    monkeypatch.setattr(segment_file, 'COMPARE_S', 15)
    assert said(send(client, data)) == '1 added, 1 already here, 0 rejected'


def test_a_byte_order_mark_is_no_matter(client):
    assert said(send(client, b'\xef\xbb\xbf' + json.dumps(doc(entry())).encode())) == '1 added, 0 already here, 0 rejected'


def test_nothing_is_added_when_it_fails_part_way(client, monkeypatch):
    app, real = client.application, segment_sources.add_ours

    def second_fails(db, s, private):
        if s['name'] == 'B':
            raise RuntimeError('disk full')
        return real(db, s, private)
    monkeypatch.setattr(segment_sources, 'add_ours', second_fails)
    with app.app_context():
        with pytest.raises(RuntimeError):
            segment_file.add(database.get_db(), json.dumps(doc(entry('A'), entry('B', x=3000))).encode())
    assert segs(app) == [] and rows(app, 'SELECT * FROM Job') == []


def test_the_segments_page_links_to_it(client):
    assert 'href="/segments/file#import"' in client.get('/segments').get_data(as_text=True)     # with none yet
    on(client.application, lambda d: add_segment(d))
    assert 'href="/segments/file"' in client.get('/segments').get_data(as_text=True)
