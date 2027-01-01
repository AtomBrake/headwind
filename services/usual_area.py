"""The area most of a set of activities are in: where the heatmap opens (routes/heatmap.py). A box around every track is no use for that, as one
activity abroad, or one with a wrong position, leaves the usual area a dot on a map of half the world.

Each activity counts once, at the middle of its box (ActivityTrack), whatever its sport or length. The busiest place is the cell of a grid with
the most activities in it and the cells around it, and the area is the box around the activities within REACH_KM of their middle one."""
from collections import Counter
from math import cos, floor, hypot, radians
from statistics import median

REACH_KM = 30           # an activity whose middle is this near the middle of the busiest place is in the area
TRIM = 0.05             # of the activities, the share that may stick out of each side: one very long ride doesn't make the area large
TOO_WIDE_DEG = 5        # a track this wide or high has a wrong position in it, or is a flight: its middle is no place the athlete goes to
KM_PER_DEG = 111.0


def _lng_km(lat):
    return KM_PER_DEG * max(0.01, cos(radians(lat)))


def _cell(row, lng):
    """The column of a longitude in a row of the grid. Each row has columns of its own width, so that a cell is about as wide as it is high."""
    return floor(lng * _lng_km((row + 0.5) * REACH_KM / KM_PER_DEG) / REACH_KM)


def of(boxes):
    """[[south, west], [north, east]] of the busiest area, from the activities' (minLat, maxLat, minLng, maxLng). None when there are none."""
    boxes = [b for b in boxes if None not in b and b[1] - b[0] <= TOO_WIDE_DEG and b[3] - b[2] <= TOO_WIDE_DEG]
    if not boxes:
        return None
    middles = [((b[0] + b[1]) / 2, (b[2] + b[3]) / 2) for b in boxes]
    rows = [floor(lat * KM_PER_DEG / REACH_KM) for lat, _ in middles]
    cells = Counter((row, _cell(row, lng)) for row, (_, lng) in zip(rows, middles))

    def around(row, col):
        lng = (col + 0.5) * REACH_KM / _lng_km((row + 0.5) * REACH_KM / KM_PER_DEG)
        return [(r, _cell(r, lng) + c) for r in (row - 1, row, row + 1) for c in (-1, 0, 1)]

    best = max(cells, key=lambda cell: (sum(cells[n] for n in around(*cell)), cells[cell], cell))
    near = set(around(*best))
    there = [m for m, row in zip(middles, rows) if (row, _cell(row, m[1])) in near]
    lat, lng = median(m[0] for m in there), median(m[1] for m in there)

    def away(m):
        return hypot((m[0] - lat) * KM_PER_DEG, (m[1] - lng) * _lng_km(lat))
    area = [b for b, m in zip(boxes, middles) if away(m) <= REACH_KM]
    if not area:                               # the middle one of two groups can be between them, near neither
        row, col = best
        area = [b for b, r, m in zip(boxes, rows, middles) if (r, _cell(r, m[1])) == (row, col)]
    cut = int(len(area) * TRIM)
    south, north, west, east = (sorted(b[i] for b in area) for i in range(4))
    return [[south[cut], west[cut]], [north[-1 - cut], east[-1 - cut]]]
