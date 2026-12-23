"""The heatmap's lines (services/tracks.simplify): the points needed to stay within a tolerance of the recorded track, so straight roads take few
points and bends keep theirs; spaced out evenly again (tracks.even) for anything that counts points; and rows made the old way (every nth point)
made again. Throwaway DB."""
import json
import random
from math import cos, radians

import pytest
from flask import Flask

import database
from services import live_share, tracks
from services import streams as _streams

LAT0, LNG0 = 51.5, -0.12
M_LAT = 1 / 111_320.0
M_LNG = 1 / (111_320.0 * cos(radians(LAT0)))


def walk(legs, step=5.0):
    """[[lat, lng], ...] along straight legs [(east m, north m), ...] from LAT0/LNG0, a point every `step` metres."""
    pts, x, y = [[LAT0, LNG0]], 0.0, 0.0
    for dx, dy in legs:
        n = max(1, int((dx * dx + dy * dy) ** 0.5 / step))
        pts += [[LAT0 + (y + dy * i / n) * M_LAT, LNG0 + (x + dx * i / n) * M_LNG] for i in range(1, n + 1)]
        x, y = x + dx, y + dy
    return pts


def metres(p, q):
    return (((p[0] - q[0]) / M_LAT) ** 2 + ((p[1] - q[1]) / M_LNG) ** 2) ** 0.5


def off_line(p, line):
    """Metres from p to the nearest segment of line."""
    best = float('inf')
    for a, b in zip(line, line[1:]):
        ax, ay, bx, by = a[1] / M_LNG, a[0] / M_LAT, b[1] / M_LNG, b[0] / M_LAT
        px, py = p[1] / M_LNG, p[0] / M_LAT
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        t = 0.0 if not ll else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
        best = min(best, ((ax + t * dx - px) ** 2 + (ay + t * dy - py) ** 2) ** 0.5)
    return best


def test_a_straight_road_is_its_two_ends():
    pts = walk([(0, 5000)])
    assert tracks.simplify(pts, 10) == [pts[0], pts[-1]]


def test_every_bend_is_kept():
    legs = [(0, 2000), (3000, 0), (0, 1000), (-500, -500)]
    corners = [walk(legs[:k])[-1] for k in range(len(legs) + 1)]
    out = tracks.simplify(walk(legs), 10)
    assert len(out) == len(corners) and all(metres(a, b) < 0.01 for a, b in zip(out, corners))


def test_an_out_and_back_keeps_its_turn():
    pts = walk([(0, 3000), (0, -3000)])                 # first and last points are the same: the turn is still far from the segment between them
    assert len(tracks.simplify(pts, 10)) == 3


def test_every_point_stays_within_the_tolerance():
    random.seed(4)
    legs = [(random.uniform(-40, 40), random.uniform(-40, 40)) for _ in range(400)]     # a wandering GPS track with noise
    pts = walk(legs, step=3)
    for tol in (5, 10, 20):
        out = tracks.simplify(pts, tol)
        assert out[0] == pts[0] and out[-1] == pts[-1] and len(out) < len(pts)
        assert max(off_line(p, out) for p in pts) <= tol + 0.01


def _strays(xs, ys, keep):
    """Metres from the farthest point left out to the straight line between the kept points either side of it."""
    return max((tracks._farthest(xs, ys, a, b, a + 1, b, -1.0)[0] ** 0.5 for a, b in zip(keep, keep[1:]) if b - a > 1), default=0.0)


def _by_looking_at_all(xs, ys, tol):
    """keep_indexes without its boxes."""
    keep, todo = {0, len(xs) - 1}, [(0, len(xs) - 1)]
    while todo:
        a, b = todo.pop()
        at = tracks._farthest(xs, ys, a, b, a + 1, b, tol * tol)[1]
        if at is not None:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return sorted(keep)


def test_a_long_track_searched_by_boxes_keeps_the_same_points():
    rnd = random.Random(7)
    x, y, xs, ys = 0.0, 0.0, [], []
    for _ in range(3001):                               # not a whole number of boxes
        x, y = x + rnd.uniform(-8, 12), y + rnd.uniform(-10, 10)
        xs.append(x)
        ys.append(y)
    for tol in (2, 10, 50):
        keep = tracks.keep_indexes(xs, ys, tol)
        assert keep == _by_looking_at_all(xs, ys, tol) and _strays(xs, ys, keep) <= tol + 1e-6


def test_a_long_zigzag_stays_within_the_tolerance():
    """Half its points are as far off as each other, so which are kept may differ, but none left out may stray."""
    n = 5000
    ys = [i * 20.0 for i in range(n)]
    for xs in ([28.0 * (i % 2) for i in range(n)], [0.01 * i * (i % 2) for i in range(n)]):    # even, and widening
        for tol in (5, 20, 40):
            keep = tracks.keep_indexes(xs, ys, tol)
            assert keep[0] == 0 and keep[-1] == n - 1 and _strays(xs, ys, keep) <= tol + 1e-6
    assert tracks.keep_indexes([28.0 * (i % 2) for i in range(n)], ys, 40) == [0, n - 1]


def _off_profile(xs, ys, a, b, i):
    """Metres up or down from point i to the straight line between a and b; from a's height when there is no distance between them."""
    t = (xs[i] - xs[a]) / (xs[b] - xs[a]) if xs[b] > xs[a] else 0.0
    return abs(ys[i] - (ys[a] + t * (ys[b] - ys[a])))


def _profile_strays(xs, ys, keep):
    return max((_off_profile(xs, ys, a, b, i) for a, b in zip(keep, keep[1:]) for i in range(a + 1, b)), default=0.0)


def test_a_profile_searched_by_boxes_keeps_the_same_points():
    rnd = random.Random(11)
    x, y, xs, ys = 0.0, 100.0, [], []
    for i in range(3001):                               # not a whole number of boxes, and with stops: no distance between two points
        x, y = x + rnd.choice((0.0, rnd.uniform(1, 40))) * (not 1000 < i < 1300), y + rnd.uniform(-6, 6)
        xs.append(x)
        ys.append(y)
    for lo, hi in ((0, 3001), (1001, 1300), (0, 60)):   # all of it, a long stop alone, and too short for boxes
        px, py = xs[lo:hi], ys[lo:hi]
        for tol in (2, 10, 40):
            plain, todo = {0, len(px) - 1}, [(0, len(px) - 1)]
            while todo:
                a, b = todo.pop()
                far = max(range(a + 1, b), key=lambda i: _off_profile(px, py, a, b, i), default=None)
                if far is not None and _off_profile(px, py, a, b, far) > tol:
                    plain.add(far)
                    todo += [(a, far), (far, b)]
            keep = live_share._profile(px, py, tol)
            assert keep == plain and _profile_strays(px, py, sorted(keep)) <= tol + 1e-6


def test_a_long_sawtooth_profile_stays_within_the_tolerance():
    """Many of its points are as far off as each other, so which are kept may differ, but none left out may stray."""
    n = 5000
    xs = [i * 25.0 for i in range(n)]
    for ys in ([20.0 * (i % 2) for i in range(n)], [100.0 + i % 7 for i in range(n)], [3.0 * (i % 20) for i in range(n)]):
        for tol in (2, 5, 15):
            keep = sorted(live_share._profile(xs, ys, tol))
            assert keep[0] == 0 and keep[-1] == n - 1 and _profile_strays(xs, ys, keep) <= tol + 1e-6
    assert live_share._profile(xs, [20.0 * (i % 2) for i in range(n)], 20) == {0, n - 1}


def test_even_spreads_points_by_distance():
    line = tracks.simplify(walk([(0, 1000), (3000, 0)]), 10)      # 3 points: one short leg, one long one
    out = tracks.even(line, 41)
    assert len(out) == 41 and metres(out[0], line[0]) < 0.01 and metres(out[-1], line[-1]) < 0.01
    gaps = [metres(a, b) for a, b in zip(out, out[1:])]
    assert all(abs(g - 100) < 1 for g in gaps)          # 4 km in 40 steps
    assert tracks.even([[LAT0, LNG0], [LAT0, LNG0]], 5) == [[LAT0, LNG0]] * 5     # no distance at all


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        yield d


def test_lines_made_the_old_way_are_made_again(db):
    pts = walk([(0, 2000), (3000, 0)])
    db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData, riderId) "
               "VALUES ('a1', 'a1', 'Ride', 'Ride', '2026-11-01T10:00:00', '2026-11-01T10:00:00', 5000, 900, 900, '{}', 1)")
    _streams.save(db, 'a1', json.dumps({'latlng': {'data': pts}}))
    tracks.fill(db)
    line = json.loads(db.execute("SELECT line FROM ActivityTrack").fetchone()[0])
    assert len(line) == 3 and len(json.loads(db.execute("SELECT lineHd FROM ActivityTrack").fetchone()[0])) == 3
    db.execute("UPDATE ActivityTrack SET version = NULL, line = '[[0,0],[1,1]]'")       # as an older Headwind left it
    tracks.ensure_schema(db)
    assert db.execute('SELECT COUNT(*) FROM ActivityTrack').fetchone()[0] == 0
    assert tracks.fill(db) == 1 and json.loads(db.execute("SELECT line FROM ActivityTrack").fetchone()[0]) == line


def test_fill_reports_each_batch(db, monkeypatch):
    monkeypatch.setattr(tracks, '_BATCH', 2)
    for i in range(5):
        db.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData, riderId) "
                   f"VALUES ('a{i}', 'a{i}', 'Ride', 'Ride', '2026-11-01T10:00:00', '2026-11-01T10:00:00', 5000, 900, 900, '{{}}', 1)")
        _streams.save(db, f'a{i}', json.dumps({'latlng': {'data': walk([(0, 1000 + i)])}}))
    db.commit()
    seen = []
    assert tracks.fill(db, on_batch=lambda done, total: seen.append((done, total))) == 5
    assert seen == [(2, 5), (4, 5), (5, 5)] and db.execute('SELECT COUNT(*) FROM ActivityTrack').fetchone()[0] == 5
