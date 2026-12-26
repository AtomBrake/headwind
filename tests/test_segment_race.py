"""The segment race (services/segment_race.py, the 'segments' metric of services/challenges.py): started on one instance on its own or a friend's
segments, carried to friends in the 'challenge' line with the segments' shapes, each shape matched to a segment there (or added for the race),
and the standings worked out on each instance from the efforts it has. Two or three linked throwaway instances, the feed between them in memory."""
import io
import json
from datetime import date
from math import cos, radians

import pytest
from flask import Flask
from werkzeug.datastructures import MultiDict

import database
from routes import friends
from services import challenges, feed_tokens, privacy_zones, ranking, segment_race, segments
from services import streams as _streams

LAT0, LNG0 = 51.5, -0.12
M_LAT = 1 / 111_320.0
M_LNG = 1 / (111_320.0 * cos(radians(LAT0)))
TODAY = date(2026, 10, 20)


def at(x, y):
    """x metres east and y metres north of (LAT0, LNG0)."""
    return [LAT0 + y * M_LAT, LNG0 + x * M_LNG]


def walk(legs):
    """latlng / time / distance streams along [(x, y, speed), ...]: from each point to the next at that leg's speed (m/s), a fix a second."""
    pts, ts, ds, t, d = [], [], [], 0, 0.0
    for (x0, y0, v), (x1, y1, _) in zip(legs, legs[1:]):
        seg = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        n = max(1, int(seg / v))
        for i in range(n):
            f = i / n
            pts.append(at(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f))
            ts.append(t)
            ds.append(round(d + seg * f, 1))
            t += 1
        d += seg
    pts.append(at(legs[-1][0], legs[-1][1]))
    ts.append(t)
    ds.append(round(d, 1))
    return {'latlng': {'data': pts}, 'time': {'data': ts}, 'distance': {'data': ds}}


def up(speed=6.0, x=0):
    """Along the hill: from 0 to 1600 m north, at x metres east."""
    return walk([(x, 0, speed), (x, 1600, speed)])


def two_laps(first, second):
    """Up the hill, round by a road 300 m east and back down to the bottom, and up again."""
    return walk([(0, 0, first), (0, 1600, 8), (300, 1600, 8), (300, 0, 8), (0, 0, second), (0, 1600, second)])


def line_shape(x=0, bulge=0):
    """The hill's shape, 200 m to 1400 m north, every 50 m; bulge: the middle 400-1200 m runs that far east instead (a sibling)."""
    return [at(x + (bulge if 450 <= y <= 1150 else 0), y) for y in range(200, 1401, 50)]


def add_segment(db, name='Hill', family='ride', bulge=0, x=0):
    shape = line_shape(x, bulge)
    length = sum(segments._haversine(a[0], a[1], b[0], b[1]) for a, b in zip(shape, shape[1:]))
    sid = db.execute('INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, elevationGainM, polyline, sport) '
                     'VALUES (?,?,?,?,?,?,40,?,?)', [name, *at(x, 200), *at(x, 1400), length, json.dumps(shape), family]).lastrowid
    segments.scan_all_activities(db, [sid])
    db.commit()
    return sid


def add_ride(db, aid, day, streams, sport='Ride', rider=1):
    db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData, riderId) "
               "VALUES (?,?,?,?,?,?,1600,300,300,'{}',?)", [aid, aid, sport, sport, f'{day}T08:00:00', f'{day}T08:00:00', rider])
    _streams.save(db, aid, json.dumps(streams))
    segments.scan_new_ride(db, aid)
    db.commit()


# ── Linked instances ─────────────────────────────────────────────

def make_app(path, rider):
    app = Flask(__name__)
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    app.register_blueprint(friends.bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, ?, 1)", [rider])
        d.commit()
    return app


def link(a, b, a_name, b_name, fid):
    """b follows a: a gives b a feed token, and b adds a as friend fid."""
    tok = f'{a_name}-for-{b_name}'.lower()

    def give(d):
        d.execute('INSERT INTO FeedToken (name, tokenHash) VALUES (?, ?)', [b_name, feed_tokens._hash(tok)])
    on(a, give)
    on(b, lambda d: d.execute('INSERT INTO Friend (id, name, url, token) VALUES (?, ?, ?, ?)', [fid, a_name, f'https://{a_name.lower()}.example', tok]))


@pytest.fixture
def trio(tmp_path, monkeypatch):
    """Tom, Alex and Sam, each following the other two: on each instance the friends are ids 1 and 2, in the order Tom, Alex, Sam less
    themselves."""
    apps = {n: make_app(tmp_path / f'{n}.db', n) for n in ('Tom', 'Alex', 'Sam')}
    for me in apps:
        others = [n for n in apps if n != me]
        for fid, other in enumerate(others, 1):
            link(apps[other], apps[me], other, me, fid)
    clients = {f'{n.lower()}.example': a.test_client() for n, a in apps.items()}

    def peer(url, headers, timeout):
        host, path = url.split('://', 1)[1].split('/', 1)
        resp = clients[host].get('/' + path, headers=headers)
        assert resp.status_code == 200
        return io.BytesIO(resp.data)
    monkeypatch.setattr(friends, 'open_peer', peer)
    return apps


@pytest.fixture
def pair(trio):
    return trio['Tom'], trio['Alex']


def on(app, fn):
    with app.app_context():
        d = database.get_db()
        out = fn(d)
        d.commit()
        return out


def fid(app, name):
    return on(app, lambda d: d.execute('SELECT id FROM Friend WHERE name=?', [name]).fetchone()[0])


def sync(app, name):
    """app's instance syncs from friend `name`."""
    return on(app, lambda d: friends._do_ride_sync(fid(app, name)))


def start(app, seg_ids, seg_class='bike', tokens=None, **form):
    fields = {'metric': 'segments', 'segClass': seg_class, 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'name': 'October hills', **form}

    def go(d):
        ids = [t['id'] for t in challenges.invitable(d)] if tokens is None else tokens
        return challenges.start_challenge(d, 1, MultiDict(list(fields.items()) + [('tokens', str(i)) for i in ids]
                                                          + [('segments', str(s)) for s in seg_ids]))
    return on(app, go)


def race(app, today=TODAY):
    """The first race's boards here: ({position: [(rider, secs)]}, [(rider, points)])."""
    def go(d):
        c = next(c for c in challenges.challenges(d, 1, today=today) if c['metric'] == 'segments')
        return ({s['position']: [(r['name'], r['secs']) for r in s['board']] for s in c['race']['segments']},
                [(o['name'], o['points']) for o in c['race']['overall']])
    return on(app, go)


def rows(app, sql, args=()):
    return on(app, lambda d: [tuple(r) for r in d.execute(sql, args).fetchall()])


def cid(app):
    return on(app, lambda d: d.execute("SELECT id FROM Challenge WHERE metric='segments'").fetchone()[0])


def join(app):
    on(app, lambda d: challenges.set_joined(d, cid(app), True))


def secs(app, aid):
    """The fastest exact effort of an activity on any segment here."""
    return on(app, lambda d: d.execute('SELECT MIN(elapsedSecs) FROM SegmentEffort WHERE activityId=? AND approx=0', [aid]).fetchone()[0])


# ── Across instances ──────────────────────────────────────────────

def test_a_friends_effort_shows_once_their_activity_syncs(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    assert start(tom, [hill]) is None
    sync(alex, 'Tom')                                             # the invitation, and Tom's segment as a segment line
    assert rows(alex, 'SELECT friendId, challengeOnly FROM Segment') == [(1, 0)]
    join(alex)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    t1, a1 = secs(tom, 't1'), secs(alex, 'a1')
    assert a1 < t1
    assert race(alex) == ({1: [('Alex', a1), ('Tom', t1)]}, [('Alex', 10), ('Tom', 8)])
    assert race(tom) == ({1: [('Tom', t1)]}, [('Tom', 10)])         # Alex's ride isn't here yet
    sync(tom, 'Alex')
    assert race(tom) == ({1: [('Alex', a1), ('Tom', t1)]}, [('Alex', 10), ('Tom', 8)])


def test_an_effort_outside_the_dates_doesnt_count(pair):
    tom, _ = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 'before', '2026-09-30', up(9)))
    on(tom, lambda d: add_ride(d, 'after', '2026-11-01', up(9)))
    on(tom, lambda d: add_ride(d, 'in', '2026-10-31', up(5)))
    start(tom, [hill])
    assert race(tom, today=date(2026, 11, 5)) == ({1: [('Tom', secs(tom, 'in'))]}, [('Tom', 10)])
    assert race(tom, today=date(2026, 10, 30)) == ({1: []}, [('Tom', 0)])      # the last day hasn't come yet


def test_two_laps_in_one_ride_count_the_faster(pair):
    tom, _ = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 'laps', '2026-10-05', two_laps(5, 8)))
    times = on(tom, lambda d: sorted(r[0] for r in d.execute('SELECT elapsedSecs FROM SegmentEffort')))
    assert len(times) == 2
    start(tom, [hill])
    assert race(tom) == ({1: [('Tom', times[0])]}, [('Tom', 10)])


def test_a_friend_without_the_segment_gets_it_from_the_challenge_and_is_matched(pair):
    tom, alex = pair
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))     # Tom's segments don't go to Alex as segment lines
    hill = on(tom, add_segment)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(7)))                  # before the race came: no segment here to match
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    start(tom, [hill])
    sync(alex, 'Tom')
    seg = on(alex, lambda d: dict(d.execute('SELECT * FROM Segment').fetchone()))
    assert (seg['friendId'], seg['challengeOnly'], seg['matchPending'], seg['sourceSegId']) == (1, 1, 0, hill)
    join(alex)
    assert race(alex)[0] == {1: [('Alex', secs(alex, 'a1')), ('Tom', secs(alex, 'f1_t1'))]}

    # Not sent on, not on the Segments page's list, and Tom sending it as a segment line later takes it over
    lines = [json.loads(x) for x in
             alex.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 'alex-for-sam'}).get_data(as_text=True).splitlines()]
    assert [x for x in lines if x['type'] == 'segment'] == []
    race_line = next(x for x in lines if x['type'] == 'challenge')
    assert race_line['segClass'] == 'bike' and [s['name'] for s in race_line['segments']] == ['Hill'] and 'id' not in race_line['segments'][0]
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=1'))
    sync(alex, 'Tom')
    assert rows(alex, 'SELECT id, friendId, challengeOnly FROM Segment') == [(seg['id'], 1, 0)]
    assert race(alex)[0] == {1: [('Alex', secs(alex, 'a1')), ('Tom', secs(alex, 'f1_t1'))]}


def test_a_challenge_only_segment_goes_with_its_race(pair):
    tom, alex = pair
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    start(tom, [hill])
    sync(alex, 'Tom')
    assert on(alex, lambda d: d.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]) == 1
    on(tom, lambda d: challenges.delete_challenge(d, cid(tom)))
    sync(alex, 'Tom')                                            # the invitation goes, and the segment it brought
    assert on(alex, lambda d: (d.execute('SELECT COUNT(*) FROM Segment').fetchone()[0], d.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0],
                               d.execute('SELECT COUNT(*) FROM ChallengeSegment').fetchone()[0])) == (0, 0, 0)


def test_turning_a_race_down_drops_its_segments_and_joining_brings_them_back(pair):
    tom, alex = pair
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    hill = on(tom, add_segment)
    start(tom, [hill])
    sync(alex, 'Tom')
    on(alex, lambda d: challenges.set_joined(d, cid(alex), False))
    assert on(alex, lambda d: d.execute('SELECT COUNT(*) FROM Segment').fetchone()[0]) == 0
    join(alex)
    assert rows(alex, 'SELECT challengeOnly FROM Segment') == [(1,)]


def test_leaving_takes_the_rider_off_the_board(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    start(tom, [hill])
    sync(alex, 'Tom')
    join(alex)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(tom, 'Alex')
    assert [r[0] for r in race(tom)[0][1]] == ['Alex']
    on(alex, lambda d: challenges.set_joined(d, cid(alex), False))
    sync(tom, 'Alex')
    assert race(tom) == ({1: []}, [('Tom', 0)])


def test_an_ebike_ride_doesnt_count_in_a_pedal_race(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 'pedal', '2026-10-05', up(6)))
    on(tom, lambda d: add_ride(d, 'zoom', '2026-10-06', up(9), sport='EBikeRide'))
    start(tom, [hill])
    assert race(tom)[0] == {1: [('Tom', secs(tom, 'pedal'))]}
    start(tom, [hill], seg_class='ebike', name='Battery hills')
    on(tom, lambda d: d.execute("DELETE FROM Challenge WHERE segClass='bike'"))
    assert race(tom)[0] == {1: [('Tom', secs(tom, 'zoom'))]}


def test_a_race_of_all_rides_counts_pedal_and_ebike_efforts(pair):
    """'ride': the fastest of each rider's rides, pedalled or on an e-bike, and the boards mark the e-bike ones. It reaches a friend, who
    races in it with an e-bike ride of their own."""
    tom, alex = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 'pedal', '2026-10-05', up(6)))
    on(tom, lambda d: add_ride(d, 'zoom', '2026-10-06', up(9), sport='EBikeRide'))
    assert start(tom, [hill], seg_class='ride', name='Any bike') is None
    assert race(tom)[0] == {1: [('Tom', secs(tom, 'zoom'))]}
    c = on(tom, lambda d: challenges.challenges(d, 1, today=TODAY)[0])
    assert c['icon'] == '🚴⚡' and c['title'] == 'Fastest on 1 segment (all rides)' and c['sport'] == 'ride'
    assert [r['ebike'] for r in c['race']['segments'][0]['board']] == [True]
    sync(alex, 'Tom')
    join(alex)
    assert on(alex, lambda d: d.execute("SELECT segClass FROM Challenge WHERE metric='segments'").fetchone()[0]) == 'ride'
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-07', up(7)))
    sync(alex, 'Tom')
    assert race(alex)[0] == {1: [('Tom', secs(alex, 'f1_zoom')), ('Alex', secs(alex, 'a1'))]}
    board = on(alex, lambda d: challenges.challenges(d, 1, today=TODAY)[0])['race']['segments'][0]['board']
    assert [(r['name'], r['ebike']) for r in board] == [('Tom', True), ('Alex', False)]


def test_a_race_of_all_rides_needs_ride_segments(pair):
    tom, _ = pair
    path = on(tom, lambda d: add_segment(d, 'Riverside', family='foot'))
    assert start(tom, [path], seg_class='ride') == 'A race on a bike needs ride segments.'


def test_a_race_on_foot(pair):
    tom, alex = pair
    path = on(tom, lambda d: add_segment(d, 'Riverside', family='foot'))
    on(tom, lambda d: add_ride(d, 'run', '2026-10-05', up(3.5), sport='Run'))
    on(tom, lambda d: add_ride(d, 'ride', '2026-10-05', up(6)))                  # a ride along it: not a foot effort
    assert start(tom, [path], seg_class='bike') == 'A race on a bike needs ride segments.'
    assert start(tom, [path], seg_class='foot') is None
    sync(alex, 'Tom')
    join(alex)
    on(alex, lambda d: add_ride(d, 'walk', '2026-10-07', up(1.5), sport='Walk'))
    assert race(alex)[0] == {1: [('Tom', secs(alex, 'f1_run')), ('Alex', secs(alex, 'walk'))]}
    c = on(alex, lambda d: challenges.challenges(d, 1, today=TODAY)[0])
    assert c['icon'] == '🏃' and c['title'] == 'Fastest on 1 segment (on foot)' and c['sport'] == 'foot'


def test_a_race_on_snow(pair):
    """A family past rides and on foot races as on foot does: a ski and a snowboard race each other, a ride along the piste doesn't count, and the
    race reaches a friend with its segment."""
    tom, alex = pair
    piste = on(tom, lambda d: add_segment(d, 'Red run', family='snow'))
    on(tom, lambda d: add_ride(d, 'ski', '2026-10-05', up(9), sport='AlpineSki'))
    on(tom, lambda d: add_ride(d, 'ride', '2026-10-05', up(6)))
    assert start(tom, [piste], seg_class='foot') == 'A race on foot needs segments on foot.'
    assert start(tom, [piste], seg_class='zorb') == 'Select the sport of the race.'
    assert start(tom, [piste], seg_class='snow') is None
    sync(alex, 'Tom')
    join(alex)
    assert on(alex, lambda d: d.execute("SELECT sport FROM Segment WHERE name='Red run'").fetchone()[0]) == 'snow'
    on(alex, lambda d: add_ride(d, 'board', '2026-10-07', up(7), sport='Snowboard'))
    assert race(alex)[0] == {1: [('Tom', secs(alex, 'f1_ski')), ('Alex', secs(alex, 'board'))]}
    c = on(alex, lambda d: challenges.challenges(d, 1, today=TODAY)[0])
    assert c['icon'] == '⛷️' and c['title'] == 'Fastest on 1 segment (snow)' and c['sport'] == 'snow'


def test_in_a_race_of_three_the_third_gets_the_segments_from_a_joiners_line(trio):
    """Sam has the race from Tom; Sam then removes Tom, and the segment Tom's line brought goes with him. Alex's line still has the race and its
    segment's shape: Sam finds it again from that, as Alex's."""
    tom, alex, sam = trio['Tom'], trio['Alex'], trio['Sam']
    for app in trio.values():
        on(app, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    hill = on(tom, add_segment)
    start(tom, [hill])
    for app in (alex, sam):
        sync(app, 'Tom')
        join(app)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(sam, 'Alex')
    assert [r[0] for r in race(sam)[0][1]] == ['Alex']
    sam_client = sam.test_client()
    assert sam_client.post(f'/friends/{fid(sam, "Tom")}/delete').status_code == 302
    seg = rows(sam, 'SELECT friendId, challengeOnly FROM Segment')
    assert seg == [(None, 1)]                                     # the race kept the shape: no friend to have it from yet
    assert race(sam)[0] == {1: []}                                # Alex's efforts were on the segment that went
    sync(sam, 'Alex')
    assert rows(sam, 'SELECT friendId, challengeOnly FROM Segment') == [(fid(sam, 'Alex'), 1)]
    assert [r[0] for r in race(sam)[0][1]] == ['Alex']


def test_a_third_rider_joining_late_gets_the_race_from_the_starter_and_sees_the_joiner(trio):
    tom, alex, sam = trio['Tom'], trio['Alex'], trio['Sam']
    hill = on(tom, add_segment)
    start(tom, [hill])
    sync(alex, 'Tom')
    join(alex)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(sam, 'Alex')                                             # Alex's line alone is no invitation
    assert on(sam, lambda d: d.execute('SELECT COUNT(*) FROM Challenge').fetchone()[0]) == 0
    sync(sam, 'Tom')
    sync(sam, 'Alex')
    join(sam)
    assert [r[0] for r in race(sam)[0][1]] == ['Alex']


def test_an_older_style_line_still_works(pair):
    """A total challenge from a friend whose line has no segClass or segments, as every line before the race had, is as it was; a race line
    with no segments, or segments of the wrong family, is ignored."""
    _, alex = pair
    old = {'uid': 'abcdef0123', 'metric': 'climb', 'sport': 'ride', 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'own': True,
           'name': 'Climbing', 'creator': 'Tom'}
    assert on(alex, lambda d: challenges.store_from_friend(d, 1, old, 1)) == 'abcdef0123'
    shape = {'name': 'Hill', 'startLat': at(0, 200)[0], 'startLng': at(0, 200)[1], 'endLat': at(0, 1400)[0], 'endLng': at(0, 1400)[1],
             'distanceM': 1200, 'polyline': json.dumps(line_shape()), 'family': 'ride'}
    bad = [{'segClass': 'bike'}, {'segClass': 'bike', 'segments': []}, {'segClass': 'rocket', 'segments': [shape]},
           {'segClass': 'foot', 'sport': 'foot', 'segments': [shape]}, {'segClass': 'bike', 'segments': [shape] * (segment_race.MAX_SEGMENTS + 1)},
           {'segClass': 'bike', 'segments': [{**shape, 'startLat': 123}]}]
    race_line = {**old, 'uid': 'abcdef0124', 'metric': 'segments'}
    assert on(alex, lambda d: [challenges.store_from_friend(d, 1, {**race_line, **b}, 1) for b in bad]) == [None] * len(bad)
    assert on(alex, lambda d: challenges.store_from_friend(d, 1, {**race_line, 'segClass': 'bike', 'segments': [shape]}, 1)) == 'abcdef0124'
    assert on(alex, lambda d: [r[0] for r in d.execute('SELECT metric FROM Challenge ORDER BY id')]) == ['climb', 'segments']


# ── Picking segments ──────────────────────────────────────────────

def test_a_segment_in_a_privacy_zone_cant_be_picked(pair):
    tom, _ = pair
    hill = on(tom, add_segment)
    other = on(tom, lambda d: add_segment(d, 'Far', x=5000))
    on(tom, lambda d: privacy_zones.add(d, 1, 'Home', *at(0, 150), radius=200))
    assert [s['name'] for s in on(tom, lambda d: segment_race.pickable(d, 1))] == ['Far']
    assert 'privacy zones' in start(tom, [other, hill])
    assert start(tom, []) == 'Select at least one segment.'
    assert start(tom, [other] * 1 + [hill + 100]) == 'One of those segments does not exist now. Select the segments again.'
    assert start(tom, [other]) is None


def test_a_sibling_isnt_mixed_up_with_it(pair):
    """Alex has a segment with the same ends as Tom's, the other way round a field 30 m east: Tom's shape isn't it."""
    tom, alex = pair
    on(tom, lambda d: d.execute('UPDATE FeedToken SET shareSegments=0'))
    hill = on(tom, add_segment)
    sibling = on(alex, lambda d: add_segment(d, 'Field edge', bulge=30))
    sent = segment_race.clean({**on(tom, lambda d: dict(d.execute('SELECT * FROM Segment').fetchone())), 'family': 'ride'})
    assert on(alex, lambda d: segment_race.find_local(d, sent)) is None
    same = on(alex, lambda d: add_segment(d, 'Hill too'))                     # the same line drawn again here: that one is it
    assert on(alex, lambda d: segment_race.find_local(d, sent)) == same
    on(alex, lambda d: d.execute('DELETE FROM Segment WHERE id=?', [same]))
    start(tom, [hill])
    sync(alex, 'Tom')
    assert on(alex, lambda d: d.execute('SELECT COUNT(*) FROM Segment WHERE challengeOnly=1').fetchone()[0]) == 1
    assert on(alex, lambda d: d.execute('SELECT segmentId FROM ChallengeSegment').fetchone()[0]) != sibling


def test_our_own_segment_is_preferred_to_a_friends(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    start(tom, [hill])
    on(alex, lambda d: add_segment(d, 'My hill'))
    sync(alex, 'Tom')                                             # Tom's comes too, as a segment line
    mine = on(alex, lambda d: d.execute('SELECT id FROM Segment WHERE friendId IS NULL').fetchone()[0])
    assert on(alex, lambda d: d.execute('SELECT segmentId FROM ChallengeSegment').fetchone()[0]) == mine


# ── Standings ─────────────────────────────────────────────────────

def test_points_ties_and_the_overall_order(pair):
    tom, _ = pair

    def go(d):
        ids = [add_segment(d, f'S{i}', x=i * 3000) for i in range(3)]
        for r, name in ((2, 'Alex'), (3, 'Sam')):
            d.execute('INSERT INTO Rider (id, name, isDefault) VALUES (?, ?, 0)', [r, name])
        c = {'id': 99, 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'segClass': 'bike'}
        for pos, sid in enumerate(ids, 1):
            d.execute('INSERT INTO ChallengeSegment (challengeId, position, segmentId, name, startLat, startLng, endLat, endLng, family) '
                      "VALUES (99, ?, ?, 'S', 0, 0, 0, 0, 'ride')", [pos, sid])

        def effort(sid, rider, day, secs, n):
            d.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, riderId, rawData) VALUES (?, ?, 'Ride', ?, ?, '{}')",
                      [f'e{n}', f'e{n}', f'{day}T08:00:00', rider])
            d.execute('INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, startSecs) VALUES (?,?,?,?,0)',
                      [sid, f'e{n}', day, secs])
        effort(ids[0], 1, '2026-10-02', 100, 1)
        effort(ids[0], 2, '2026-10-03', 100, 2)            # the same time, a day later: second
        effort(ids[1], 2, '2026-10-04', 90, 3)
        effort(ids[1], 1, '2026-10-04', 95, 4)
        effort(ids[2], 3, '2026-10-05', 50, 5)
        effort(ids[2], 1, '2026-10-05', 60, 6)
        effort(ids[2], 2, '2026-10-05', 70, 7)
        d.execute("INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, approx, startSecs) "
                  "VALUES (?, 'e6', '2026-10-05', 10, 1, 5)", [ids[2]])                 # a close match never counts
        people = [(1, 'Tom', None, True), (2, 'Alex', None, False), (3, 'Sam', None, False)]
        return segment_race.boards(d, c, people, TODAY)
    b = on(tom, go)
    assert [[r['name'] for r in s['board']] for s in b['segments']] == [['Tom', 'Alex'], ['Alex', 'Tom'], ['Sam', 'Tom', 'Alex']]
    # Tom 10+8+8 = 26, Alex 8+10+6 = 24, Sam 10
    assert [(o['name'], o['points'], o['wins']) for o in b['overall']] == [('Tom', 26, 1), ('Alex', 24, 1), ('Sam', 10, 1)]


def _rider(name, points, wins, done, secs, me=False):
    return {'name': name, 'points': points, 'wins': wins, 'done': done, 'secs': secs, 'me': me}


def test_equal_points_go_to_wins_then_segments_done_then_total_time_and_say_so():
    def table(*rows):
        t = ranking.give_places(list(rows), segment_race._order)
        return [(o['name'], o['place']) for o in t], [d['text'] for d in segment_race._decided(t)]
    assert table(_rider('A', 18, 0, 3, 100), _rider('B', 18, 1, 2, 300)) == (
        [('B', 1), ('A', 2)], ['Equal on points: B is ahead of A on segments won, 1 against 0.'])
    assert table(_rider('A', 34, 1, 4, 100), _rider('Tom', 34, 1, 5, 300, me=True)) == (       # fewer segments take less time: no lead
        [('Tom', 1), ('A', 2)], ['Equal on points: you are ahead of A on segments done, 5 against 4.'])
    assert table(_rider('A', 18, 1, 2, 200), _rider('B', 18, 1, 2, 195)) == (
        [('B', 1), ('A', 2)], ['Equal on points: B is ahead of A on total time, 3:15 against 3:20.'])
    assert table(_rider('Z', 18, 1, 2, 200), _rider('A', 18, 1, 2, 200), _rider('C', 10, 0, 2, 200)) == (      # never by name
        [('Z', 1), ('A', 1), ('C', 3)], [])
    assert table(_rider('A', 0, 0, 0, 0), _rider('B', 0, 0, 0, 0)) == ([('A', 1), ('B', 1)], [])


def test_new_marks_since_the_rider_last_looked(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    start(tom, [hill])

    def look(d):
        c = d.execute('SELECT * FROM Challenge').fetchone()
        b = segment_race.boards(d, c, challenges.people(d, c), TODAY)
        n = segment_race.mark_new(d, c['id'], 1, b)
        segment_race.seen(d, c['id'], 1, b)
        return n
    assert on(tom, look) == 0                                     # the first look: nothing is new
    assert on(tom, look) == 0
    on(tom, lambda d: add_ride(d, 't2', '2026-10-06', up(9)))
    assert on(tom, look) == 1
    on(tom, lambda d: segments.rescan_activity(d, 't2'))         # matched again: createdAt is new, the time isn't
    assert on(tom, look) == 0


def test_a_new_leader_is_notified_once(pair, monkeypatch):
    tom, alex = pair
    sent = []
    from services import notify
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append(title))
    hill = on(tom, add_segment)
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    start(tom, [hill], startDate='2026-10-01', endDate=date.today().isoformat())
    sync(alex, 'Tom')
    join(alex)
    on(alex, lambda d: add_ride(d, 'a1', date.today().isoformat(), up(9)))
    sync(tom, 'Alex')
    assert sent == ['October hills: Alex took Hill']
    sync(tom, 'Alex')
    assert sent == ['October hills: Alex took Hill']
    on(tom, lambda d: (add_ride(d, 't2', date.today().isoformat(), up(12)),))
    from services import ingest
    on(tom, lambda d: ingest.after_ride_added(d, 't2'))
    assert sent[-1] == 'October hills: you took Hill' and len(sent) == 2


def gpx(streams, kind, day):
    """A GPX file of the streams from 08:00 UTC on day, with <type>kind</type>."""
    pts = ''.join(f'<trkpt lat="{lat:.7f}" lon="{lng:.7f}"><time>{day}T08:{t // 60:02d}:{t % 60:02d}Z</time></trkpt>'
                  for (lat, lng), t in zip(streams['latlng']['data'], streams['time']['data']))
    return (f'<?xml version="1.0"?><gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1"><trk><type>{kind}</type>'
            f'<trkseg>{pts}</trkseg></trk></gpx>').encode()


def leader_race(monkeypatch, pair, family, seg_class, sport):
    """Alex leads a race of one segment on Tom's instance; returns the notifications Tom's instance sends."""
    tom, alex = pair
    sent = []
    from services import notify
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append(title))
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    hill = on(tom, lambda d: add_segment(d, family=family))
    start(tom, [hill], seg_class=seg_class, startDate='2026-10-01', endDate=date.today().isoformat())
    sync(alex, 'Tom')
    join(alex)
    on(alex, lambda d: add_ride(d, 'a1', date.today().isoformat(), up(3), sport=sport))
    sync(tom, 'Alex')
    assert sent == ['October hills: Alex took Hill']
    return sent


def test_a_ride_from_the_import_page_or_the_phone_takes_the_lead(pair, monkeypatch, tmp_path):
    """The single-file import (the Import page, the phone's ride uploads, the upload API) checks the races' leaders as other imports do."""
    tom, _ = pair
    sent = leader_race(monkeypatch, pair, 'ride', 'bike', 'Ride')
    path = tmp_path / 'ride.gpx'
    path.write_bytes(gpx(up(8), 'cycling', date.today().isoformat()))
    from routes.import_rides import _process_single_file
    on(tom, lambda d: list(_process_single_file(str(path), 'ride.gpx', 1)))
    assert sent[-1] == 'October hills: you took Hill' and len(sent) == 2


def test_a_run_from_the_phone_takes_the_lead(pair, monkeypatch):
    """A run recorded on the phone (services/workouts.save_from_gpx) checks the races on foot's leaders."""
    tom, _ = pair
    sent = leader_race(monkeypatch, pair, 'foot', 'foot', 'Run')
    from services import workouts
    on(tom, lambda d: workouts.save_from_gpx(1, gpx(up(4), 'running', date.today().isoformat()), sport='Run', client_id='run-1'))
    assert sent[-1] == 'October hills: you took Hill' and len(sent) == 2


# ── Removing a friend ─────────────────────────────────────────────

def test_removing_a_friend_removes_the_efforts_on_their_segments(pair):
    """There's no ON DELETE CASCADE here (SQLite's foreign keys are off): the efforts on a removed friend's segments are deleted with them."""
    tom, alex = pair
    on(tom, add_segment)
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(alex, 'Tom')
    assert on(alex, lambda d: d.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]) == 1
    assert alex.test_client().post(f'/friends/{fid(alex, "Tom")}/delete').status_code == 302
    assert on(alex, lambda d: (d.execute('SELECT COUNT(*) FROM Segment').fetchone()[0], d.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0])) == (0, 0)


# ── Changing a race ───────────────────────────────────────────────

def edit(app, seg_ids, seg_class='bike', tokens=None, **form):
    """Change the race on `app` with the start form's fields."""
    fields = {'metric': 'segments', 'segClass': seg_class, 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'name': 'October hills', **form}

    def go(d):
        ids = [t['id'] for t in challenges.invitable(d)] if tokens is None else tokens
        return challenges.edit_challenge(d, cid(app), 1, MultiDict(list(fields.items()) + [('tokens', str(i)) for i in ids]
                                                                    + [('segments', str(s)) for s in seg_ids]))
    return on(app, go)


def look(app):
    """The rider here looks at the race's page: the boards as they saw them (ChallengeSeen)."""
    def go(d):
        c = d.execute("SELECT * FROM Challenge WHERE metric='segments'").fetchone()
        segment_race.seen(d, c['id'], 1, segment_race.boards(d, c, challenges.people(d, c), TODAY))
    on(app, go)


def test_a_changed_race_reaches_the_friend(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    far = on(tom, lambda d: add_segment(d, 'Far hill', x=5000))
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    start(tom, [hill])
    sync(alex, 'Tom')
    join(alex)
    look(tom)
    look(alex)
    assert edit(tom, [far, hill], name='Two hills', startDate='2026-10-02') is None
    order = [(1, 'Far hill'), (2, 'Hill')]
    assert rows(tom, 'SELECT position, name FROM ChallengeSegment ORDER BY position') == order
    assert rows(tom, 'SELECT COUNT(*) FROM ChallengeSeen') == [(0,)]            # the boards are by position: what was seen is forgotten
    assert on(tom, lambda d: segment_race.notify_leaders(d, today=TODAY)) == []          # the leaders are noted again, without news
    assert rows(tom, 'SELECT leaderRiderId FROM ChallengeSegment ORDER BY position') == [(None,), (1,)]
    sync(alex, 'Tom')
    assert rows(alex, 'SELECT name, startDate FROM Challenge') == [('Two hills', '2026-10-02')]
    assert rows(alex, 'SELECT position, name FROM ChallengeSegment ORDER BY position') == order
    assert rows(alex, 'SELECT COUNT(*) FROM ChallengeSeen') == [(0,)]
    assert race(alex)[0] == {1: [], 2: [('Tom', secs(alex, 'f1_t1'))]}


def test_a_race_of_more_than_five_segments_reaches_the_friend(pair):
    """Five was the most at first; now it’s MAX_SEGMENTS, a ceiling for the feed’s line rather than a rule of the race."""
    tom, alex = pair
    hills = [on(tom, lambda d, i=i: add_segment(d, f'Hill {i}', x=2000 * i)) for i in range(7)]
    assert start(tom, hills) is None
    sync(alex, 'Tom')
    assert rows(alex, 'SELECT name FROM ChallengeSegment ORDER BY position') == [(f'Hill {i}',) for i in range(7)]


def test_changing_a_race_keeps_a_segment_only_in_it(pair):
    """Tom deleted the segment a race was on: the race keeps its shape, which an edit keeps, though it's no longer pickable."""
    tom, _ = pair
    hill = on(tom, add_segment)
    far = on(tom, lambda d: add_segment(d, 'Far hill', x=5000))
    start(tom, [hill])
    on(tom, lambda d: (d.execute('DELETE FROM SegmentEffort WHERE segmentId=?', [hill]), d.execute('DELETE FROM Segment WHERE id=?', [hill])))
    kept = list(on(tom, lambda d: segment_race.race_shapes(d, cid(tom))))
    assert len(kept) == 1 and rows(tom, 'SELECT challengeOnly FROM Segment WHERE id=?', kept) == [(1,)]
    assert edit(tom, kept + [far], seg_class='ride') is None
    assert rows(tom, 'SELECT position, segmentId, name FROM ChallengeSegment ORDER BY position') == [(1, kept[0], 'Hill'), (2, far, 'Far hill')]
    assert rows(tom, 'SELECT segClass FROM Challenge') == [('ride',)]
    assert edit(tom, kept, seg_class='foot') == 'A race on foot needs segments on foot.'
    assert edit(tom, [hill]) == 'One of those segments does not exist now. Select the segments again.'


# ── The pages ─────────────────────────────────────────────────────

from tests.test_goals import client      # noqa: E402,F401  (fixture: the whole app, signed in, rider Tom)


def in_app(client, fn):
    with client.application.app_context():
        d = database.get_db()
        out = fn(d)
        d.commit()
        return out


def test_racing_a_segment_from_its_page(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    in_app(client, lambda d: add_ride(d, 'r1', today, up(6)))
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert f'href="/challenges/new?kind=segments&amp;segment={hill}"' in page and 'Race this segment' in page
    r = client.get(f'/challenges?segment={hill}')                 # a link from before the picker had its page
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/challenges/new?kind=segments&segment={hill}')
    assert picker(client, f'segment={hill}')['picks'] == [hill]

    r = client.post('/challenges', data={'metric': 'segments', 'segClass': 'bike', 'sport': 'all', 'segments': [str(hill)],
                                         'startDate': today, 'endDate': today})
    assert r.status_code == 302 and 'error' not in r.headers['Location']
    cards = client.get('/challenges').get_data(as_text=True)
    cid = in_app(client, lambda d: d.execute('SELECT id FROM Challenge').fetchone()[0])
    assert 'Race: Hill' in cards and 'Fastest on 1 segment (bike)' in cards and f'href="/challenges/{cid}"' in cards and '10 pts · 1 won' in cards

    page = client.get(f'/challenges/{cid}').get_data(as_text=True)
    assert 'id="raceMap"' in page and 'id="raceData"' in page and '/static/js/challenge_race.js' in page
    assert f'"url": "/segments/{hill}"' in page                   # the map's segment opens its page
    assert '>Hill</a>' in page and 'href="/activities/r1"' in page and 'after your last visit' not in page and '>New<' not in page
    in_app(client, lambda d: add_ride(d, 'r2', today, up(9)))
    page = client.get(f'/challenges/{cid}').get_data(as_text=True)
    assert '1 new after your last visit' in page and '>New<' in page and 'href="/activities/r2"' in page
    assert '>New<' not in client.get(f'/challenges/{cid}').get_data(as_text=True)

    assert f'the race <a href="/challenges/{cid}">Race: Hill</a>' in client.get(f'/segments/{hill}').get_data(as_text=True)
    assert client.get('/challenges/999').status_code == 404


def test_a_race_of_all_rides_on_its_page(client):
    """The form offers all rides beside bike and e-bike, and the race's page marks the e-bike efforts."""
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    in_app(client, lambda d: add_ride(d, 'zoom', today, up(9), sport='EBikeRide'))
    form = client.get('/challenges/new?kind=segments').get_data(as_text=True)
    assert '<option value="ride" data-family="ride" data-hint="All rides count, with or without a motor.">🚴⚡ All rides</option>' in form
    r = client.post('/challenges', data={'metric': 'segments', 'segClass': 'ride', 'segments': [str(hill)], 'startDate': today, 'endDate': today})
    assert r.status_code == 302 and 'error' not in r.headers['Location']
    assert 'Fastest on 1 segment (all rides)' in client.get('/challenges').get_data(as_text=True)
    cid = in_app(client, lambda d: d.execute('SELECT id FROM Challenge').fetchone()[0])
    page = client.get(f'/challenges/{cid}').get_data(as_text=True)
    assert "The efforts of all rides from the first day to the last day count" in page
    assert '<span title="E-bike">⚡</span> <a href="/activities/zoom">' in page


def test_a_race_only_segment_isnt_on_the_segments_page(client):
    hill = in_app(client, add_segment)
    in_app(client, lambda d: d.execute("UPDATE Segment SET challengeOnly=1, name='Their hill' WHERE id=?", [hill]))
    assert 'Their hill' not in client.get('/segments').get_data(as_text=True)
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'Race this segment' not in page and 'Delete this segment' not in page


def test_a_bad_race_form_says_why(client):
    r = client.post('/challenges', data={'metric': 'segments', 'segClass': 'bike', 'startDate': '2026-10-01', 'endDate': '2026-10-31'},
                    follow_redirects=True)
    assert 'Select at least one segment.' in r.get_data(as_text=True)
    hill = in_app(client, add_segment)
    in_app(client, lambda d: privacy_zones.add(d, 1, 'Home', *at(0, 1400), radius=200))
    r = client.post('/challenges', data={'metric': 'segments', 'segClass': 'bike', 'segments': [str(hill)], 'startDate': '2026-10-01',
                                         'endDate': '2026-10-31'}, follow_redirects=True)
    assert 'privacy zones' in r.get_data(as_text=True)
    assert 'You cannot race one of the segments' in client.get(f'/challenges?segment={hill}', follow_redirects=True).get_data(as_text=True)


def test_changing_a_race_on_its_page(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    far = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    client.post('/challenges', data={'metric': 'segments', 'segClass': 'bike', 'segments': [str(hill)], 'startDate': today, 'endDate': today})
    cid = in_app(client, lambda d: d.execute('SELECT id FROM Challenge').fetchone()[0])
    assert f'href="/challenges/{cid}/edit"' in client.get(f'/challenges/{cid}').get_data(as_text=True)
    assert f'href="/challenges/{cid}/edit"' in client.get('/challenges').get_data(as_text=True)
    page = client.get(f'/challenges/{cid}/edit').get_data(as_text=True)
    assert f'action="/challenges/{cid}/edit"' in page and 'Save the race' in page and 'value="Race: Hill"' in page and f'value="{today}"' in page
    assert 'name="from"' not in page and f'name="next" value="/challenges/{cid}"' in page
    data = picker_data(page)
    assert data['picks'] == [hill] and data['draft'] is False

    r = client.post(f'/challenges/{cid}/edit', data=MultiDict([('metric', 'segments'), ('segClass', 'bike'), ('segments', str(far)),
                                                              ('segments', str(hill)), ('startDate', today), ('endDate', today),
                                                              ('next', f'/challenges/{cid}')]))
    assert r.status_code == 302 and r.headers['Location'].startswith(f'/challenges/{cid}?') and 'notice=Saved' in r.headers['Location']
    assert in_app(client, lambda d: [tuple(x) for x in d.execute('SELECT position, name FROM ChallengeSegment ORDER BY position')]) == \
        [(1, 'Far hill'), (2, 'Hill')]
    assert picker_data(client.get(f'/challenges/{cid}/edit').get_data(as_text=True))['picks'] == [far, hill]

    r = client.post(f'/challenges/{cid}/edit', data={'metric': 'segments', 'segClass': 'ebike', 'startDate': today, 'endDate': today})
    loc = r.headers['Location']
    assert f'/challenges/{cid}/edit?' in loc and 'segClass=ebike' in loc
    page = client.get(loc).get_data(as_text=True)
    assert 'Select at least one segment.' in page and ('value="ebike" data-family="ride" data-hint="Only rides on an e-bike count. Rides on a bike '
                                                     'without a motor do not count." selected') in page


# ── Picking a race's segments (/challenges/new?kind=segments) ─────

def picker(client, query=''):
    """The race picker page's data (#rpData)."""
    r = client.get('/challenges/new?kind=segments' + ('&' + query if query else ''))
    assert r.status_code == 200
    return picker_data(r.get_data(as_text=True))


def picker_data(page):
    return json.loads(page.split('<script type="application/json" id="rpData">', 1)[1].split('</script>', 1)[0])


def test_the_picker_page_and_the_short_form(client):
    page = client.get('/challenges').get_data(as_text=True)
    assert 'href="/challenges/new?kind=segments"' in page and 'Start a segment race' in page
    assert 'value="segments"' not in page and 'racePicks' not in page           # the totals keep the short form
    assert client.get('/challenges/new?kind=distance').status_code == 302
    page = client.get('/challenges/new?kind=segments').get_data(as_text=True)
    assert '/static/js/challenge_new.js' in page and 'id="rpMap"' in page and 'name="from" value="new"' in page
    for sort in ('Done by all of you', 'Most done', 'Recently done', 'Nearest to…', 'id="rpNear"'):
        assert sort in page


def test_the_picker_lists_segments_with_who_has_done_them(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    other = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    trail = in_app(client, lambda d: add_segment(d, 'Trail', family='foot', x=9000))
    in_app(client, lambda d: add_ride(d, 'r1', '2026-10-01', up(6)))
    in_app(client, lambda d: add_ride(d, 'r2', today, up(7)))
    in_app(client, lambda d: add_ride(d, 'e1', today, up(9), sport='EBikeRide'))
    data = picker(client)
    segs = {s['id']: s for s in data['segments']}
    assert set(segs) == {hill, other, trail} and segs[trail]['family'] == 'foot'
    me = str(data['me'])
    assert segs[hill]['efforts'] == {me: {'p': [2, today], 'e': [1, today]}} and segs[other]['efforts'] == {}
    assert data['riders'][me]['me'] is True
    assert len(segs[hill]['line']) <= segment_race.MAP_POINTS and segs[hill]['line'][0] == [round(c, 5) for c in at(0, 200)]
    assert segs[hill]['start'] == at(0, 200) and segs[hill]['end'] == at(0, 1400)


def test_the_picker_keeps_the_order_and_the_class_of_the_segments_it_came_with(client):
    hill = in_app(client, add_segment)
    other = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    trail = in_app(client, lambda d: add_segment(d, 'Trail', family='foot', x=9000))
    assert picker(client, f'segment={other}&segment={hill}&segment={other}')['picks'] == [other, hill]
    page = client.get(f'/challenges/new?kind=segments&segment={trail}').get_data(as_text=True)
    assert 'value="foot" data-family="foot"' in page and 'value="foot" data-family="foot" data-hint="Runs, walks and hikes." selected' in page
    page = client.get('/challenges/new?kind=segments&segment=999').get_data(as_text=True)
    assert 'You cannot race one of the segments' in page
    assert 'value="snow"' not in page and 'value="paddle"' not in page               # a family past ride and foot once it has segments
    piste = in_app(client, lambda d: add_segment(d, 'Red run', family='snow', x=13000))
    page = client.get(f'/challenges/new?kind=segments&segment={piste}').get_data(as_text=True)
    assert 'value="snow" data-family="snow" data-hint="Ski, snowboard and snowshoe days." selected' in page and 'value="paddle"' not in page
    assert picker(client, '&'.join(f'segment={hill}' for _ in range(2)))['picks'] == [hill]


def test_a_segment_in_a_privacy_zone_isnt_in_the_picker(client):
    hill = in_app(client, add_segment)
    other = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    in_app(client, lambda d: privacy_zones.add(d, 1, 'Home', *at(0, 1400), radius=200))
    assert [s['id'] for s in picker(client)['segments']] == [other]
    assert picker(client, f'segment={hill}')['picks'] == []


def test_the_pickers_form_starts_the_race_in_its_order(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    other = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    r = client.post('/challenges', data=MultiDict([('from', 'new'), ('metric', 'segments'), ('segClass', 'bike'), ('segments', str(other)),
                                                   ('segments', str(hill)), ('startDate', today), ('endDate', today)]))
    assert r.status_code == 302 and 'error' not in r.headers['Location'] and '/challenges/new' not in r.headers['Location']
    assert in_app(client, lambda d: [tuple(x) for x in d.execute('SELECT position, name FROM ChallengeSegment ORDER BY position')]) == \
        [(1, 'Far hill'), (2, 'Hill')]
    assert in_app(client, lambda d: d.execute('SELECT name FROM Challenge').fetchone()[0]) == 'Race: Far hill'


def test_the_pickers_form_goes_back_to_it_with_what_was_wrong(client):
    hill = in_app(client, add_segment)
    many = [in_app(client, lambda d, i=i: add_segment(d, f'Hill {i}', x=2000 * (i + 1))) for i in range(segment_race.MAX_SEGMENTS)]
    r = client.post('/challenges', data=MultiDict([('from', 'new'), ('metric', 'segments'), ('segClass', 'ebike'), ('startDate', '2026-10-01'),
                                                   ('endDate', '2026-10-31')] + [('segments', str(s)) for s in [hill] + many]))
    loc = r.headers['Location']
    assert r.status_code == 302 and '/challenges/new?kind=segments' in loc and f'segment={hill}' in loc and 'segClass=ebike' in loc
    page = client.get(loc).get_data(as_text=True)
    assert f'The maximum for a race is {segment_race.MAX_SEGMENTS} segments.' in page and 'value="ebike" data-family="ride"' in page
    assert in_app(client, lambda d: d.execute('SELECT COUNT(*) FROM Challenge').fetchone()[0]) == 0


def test_a_race_a_month_from_today():
    from routes.challenges import _month_on
    assert _month_on(date(2026, 11, 28)) == date(2026, 12, 28)
    assert _month_on(date(2026, 12, 15)) == date(2027, 1, 15)
    assert _month_on(date(2027, 1, 31)) == date(2027, 2, 28)
    assert _month_on(date(2028, 1, 31)) == date(2028, 2, 29)


def test_invited_friends_are_paired_with_the_feeds_we_follow_by_name():
    riders = {1: {'name': 'Tom', 'me': True, 'friend': None}, 5: {'name': 'Alex Smith', 'me': False, 'friend': 'Alex'},
              6: {'name': 'Sam', 'me': False, 'friend': 'Sam'}, 7: {'name': 'Sam Jones', 'me': False, 'friend': 'Sammy'}}
    tokens = [{'id': 1, 'name': 'alex'}, {'id': 2, 'name': 'Sam Jones'}, {'id': 3, 'name': 'Sam'}, {'id': 4, 'name': 'Tom'},
              {'id': 5, 'name': 'Jo'}, {'id': 6, 'name': ''}]
    assert segment_race.pair_tokens(tokens, riders) == {1: 5, 2: 7, 3: 6}


def test_a_friends_efforts_and_their_token_in_the_picker(pair):
    tom, alex = pair
    hill = on(tom, add_segment)
    sync(alex, 'Tom')                                             # Tom's segment, as Alex's friend's
    on(alex, lambda d: add_ride(d, 'a1', '2026-10-06', up(8)))
    sync(tom, 'Alex')
    found = on(tom, lambda d: segment_race.candidates(d, 1))
    alex_rider = on(tom, lambda d: d.execute("SELECT riderId FROM Friend WHERE name='Alex'").fetchone()[0])
    assert found['riders'][alex_rider]['name'] == 'Alex' and not found['riders'][alex_rider]['me']
    assert found['segments'][0]['id'] == hill and found['segments'][0]['efforts'] == {alex_rider: {'p': [1, '2026-10-06']}}
    tokens = on(tom, challenges.invitable)
    assert segment_race.pair_tokens(tokens, found['riders']) == {tokens[0]['id']: alex_rider}


# ── Other ways in: Race these on an activity, Add to a race on a segment's page ─────

def ticks(page):
    """The segment table's Race these ticks: [(segment id, order done)] as they come in the table."""
    import re
    return [(int(v), int(n)) for v, n in re.findall(r'class="race-tick" value="(\d+)" data-order="(\d+)"', page)]


def test_race_these_ticks_an_activitys_segments_in_the_order_ridden(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    far = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    # Far hill first and slowly, then Hill quickly and twice: the table and the race both go Far hill, Hill, the order ridden
    in_app(client, lambda d: add_ride(d, 'loop', today, walk([(5000, 0, 5), (5000, 1600, 5), (0, 1600, 20), (0, 0, 20), (0, 1600, 9),
                                                               (300, 1600, 20), (300, 0, 20), (0, 0, 20), (0, 1600, 8)])))
    assert in_app(client, lambda d: d.execute('SELECT COUNT(*) FROM SegmentEffort WHERE activityId=?', ['loop']).fetchone()[0]) == 3
    page = client.get('/activities/loop').get_data(as_text=True)
    assert ticks(page) == [(far, 1), (hill, 2)]                   # one tick for Hill's two laps, on the first
    assert 'id="raceThese"' in page and 'data-url="/challenges/new?kind=segments&amp;segClass=bike"' in page
    assert 'Select segments to start a race' in page and '/static/js/activity.js' in page
    # what raceThese() builds from them, which the picker takes in that order
    assert picker(client, f'segClass=bike&segment={far}&segment={hill}')['picks'] == [far, hill]


def test_race_these_leaves_out_a_segment_that_cant_be_raced(client):
    today = date.today().isoformat()
    hill = in_app(client, add_segment)
    far = in_app(client, lambda d: add_segment(d, 'Far hill', x=5000))
    in_app(client, lambda d: add_ride(d, 'loop', today, walk([(5000, 0, 5), (5000, 1600, 5), (0, 1600, 20), (0, 0, 20), (0, 1600, 9)])))
    in_app(client, lambda d: privacy_zones.add(d, 1, 'Home', *at(0, 1400), radius=200))
    page = client.get('/activities/loop').get_data(as_text=True)
    assert ticks(page) == [(far, 1)] and 'Hill</a>' in page
    in_app(client, lambda d: d.execute('DELETE FROM PrivacyZone'))
    in_app(client, lambda d: d.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [far]))
    assert ticks(client.get('/activities/loop').get_data(as_text=True)) == [(hill, 1)]


def test_race_these_on_a_run_is_a_race_on_foot(client):
    today = date.today().isoformat()
    trail = in_app(client, lambda d: add_segment(d, 'Trail', family='foot'))
    in_app(client, lambda d: add_ride(d, 'run', today, up(3), sport='Run'))
    page = client.get('/activities/run').get_data(as_text=True)
    assert ticks(page) == [(trail, 1)] and 'segClass=foot' in page and 'in the sequence of the activity' in page


def test_add_to_a_race_on_a_segments_page(client):
    """The draft itself is the browser's (static/js/race_draft.js): the pages give it the segment, the rider and the picker's address, and the
    picker opened from it (draft=1) keeps it, through an error too."""
    hill = in_app(client, add_segment)
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'id="raceAdd" hidden data-click="rdAdd()"' in page and 'id="raceDraft"' in page and '/static/js/race_draft.js' in page
    data = json.loads(page.split('<script type="application/json" id="raceDraftData">', 1)[1].split('</script>', 1)[0])
    assert data == {'rider': 1, 'url': '/challenges/new?kind=segments', 'max': segment_race.MAX_SEGMENTS,
                    'seg': {'id': hill, 'name': 'Hill', 'family': 'ride'}}
    page = client.get('/challenges').get_data(as_text=True)
    assert 'id="raceDraft"' in page and '/static/js/race_draft.js' in page and '"url": "/challenges/new?kind=segments"' in page

    assert picker(client, f'segment={hill}')['draft'] is False
    assert picker(client, f'segment={hill}&draft=1')['draft'] is True
    page = client.get(f'/challenges/new?kind=segments&segment={hill}&draft=1').get_data(as_text=True)
    assert 'name="draft" value="1"' in page and page.index('js/race_draft.js') < page.index('js/challenge_new.js')
    assert 'name="draft"' not in client.get(f'/challenges/new?kind=segments&segment={hill}').get_data(as_text=True)
    r = client.post('/challenges', data={'from': 'new', 'draft': '1', 'metric': 'segments', 'segClass': 'bike', 'startDate': '2026-10-01',
                                         'endDate': '2026-10-31'})
    assert r.status_code == 302 and 'draft=1' in r.headers['Location'] and 'error=' in r.headers['Location']

    in_app(client, lambda d: d.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [hill]))
    page = client.get(f'/segments/{hill}').get_data(as_text=True)
    assert 'raceAdd' not in page and 'raceDraftData' not in page
