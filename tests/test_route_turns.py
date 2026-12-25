"""The turns of a route (services/route_turns.py), and in GET /api/v1/routes/<id>."""
import math

from services import route_turns
from tests.test_api_routes import _route
from tests.test_ios_api import phone  # noqa: F401  (a fixture)

LAT, LNG = 51.5, -0.1


def _line(*corners, step=None):
    """The line through these (north, east) metres from the start, with a point every `step` metres if given."""
    pts = [corners[0]]
    for a, b in zip(corners, corners[1:]):
        n = max(1, round(math.dist(a, b) / step)) if step else 1
        pts += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
    out, along = [], 0.0
    for i, p in enumerate(pts):
        along += math.dist(pts[i - 1], p) if i else 0
        out.append([LAT + p[0] / 111195, LNG + p[1] / (111195 * math.cos(math.radians(LAT))), round(along, 1)])
    return out


def _ways(line):
    return [(t['at'], t['way']) for t in route_turns.turns(line)]


def test_each_corner_is_a_turn_with_its_way():
    line = _line((0, 0), (500, 0), (500, 400), (900, 400), (900, 0))
    assert _ways(line) == [(500, 'right'), (900, 'left'), (1300, 'left')]
    assert _ways(_line((0, 0), (500, 0), (500, 400), step=10)) == [(500, 'right')]          # points near each other are one turn


def test_a_sharp_turn_and_one_back_the_same_way():
    back = 400 * math.cos(math.radians(45))
    assert _ways(_line((0, 0), (500, 0), (500 - back, back))) == [(500, 'sharp_right')]
    assert _ways(_line((0, 0), (500, 0), (500 - back, -back))) == [(500, 'sharp_left')]
    assert _ways(_line((0, 0), (500, 0), (0, 0))) == [(500, 'around')]


def test_a_straight_road_a_wide_curve_and_a_wiggle_have_none():
    assert _ways(_line((0, 0), (3000, 0), step=50)) == []
    r = 100
    curve = [(r * math.sin(math.radians(a)), r - r * math.cos(math.radians(a))) for a in range(0, 91, 5)]
    assert _ways(_line((-300, 0), *curve, (r, r + 300))) == []
    assert _ways(_line(*[(i * 20, 3 * (i % 2)) for i in range(100)])) == []
    assert route_turns.turns(_line((0, 0), (500, 0))) == []


def test_the_direction_across_north_is_not_a_turn():
    a, b = math.radians(170), math.radians(-170)                       # nearly south, on each side of 180 degrees
    p = (500 * math.cos(a), 500 * math.sin(a))
    assert _ways(_line((0, 0), p, (p[0] + 500 * math.cos(b), p[1] + 500 * math.sin(b)))) == []


def test_the_phone_gets_the_turns_on_the_line_it_follows(phone):
    rid = _route(phone, [p[:2] + [None] for p in _line((0, 0), (500, 0), (500, 400), step=50)], sport='Ride')
    got = phone.get(f'/api/v1/routes/{rid}', headers=phone.H).get_json()
    [turn] = got['turns']
    assert turn['way'] == 'right' and turn['text'] == 'Turn right'
    assert any(p[:2] == [turn['lat'], turn['lng']] and abs(p[2] - turn['at']) <= 1 for p in got['line'])
