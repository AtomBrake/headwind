"""Where the heatmap opens: the area most of the activities are in (services/usual_area.py), and what /heatmap/data says of it."""
import json

import pytest

import database
from services import streams as stream_store
from services import usual_area
from tests.test_heatmap_whose import client      # noqa: F401  (fixture)


def box(lat, lng, size=0.05):
    return (lat - size, lat + size, lng - size, lng + size)


def holds(area, lat, lng):
    (south, west), (north, east) = area
    return south <= lat <= north and west <= lng <= east


def test_one_activity_far_away_does_not_change_the_area():
    home = [box(50.0 + i * 0.01, 10.0) for i in range(5)]
    assert usual_area.of(home + [box(25.0, 55.0)]) == usual_area.of(home) == [[pytest.approx(49.95), pytest.approx(9.95)],
                                                                              [pytest.approx(50.09), pytest.approx(10.05)]]


def test_the_place_with_the_most_activities_wins():
    area = usual_area.of([box(50, 10)] * 3 + [box(40, -3)] * 4 + [box(-33, 151)] * 2)
    assert holds(area, 40, -3) and not holds(area, 50, 10)


def test_activities_either_side_of_a_cells_edge_are_one_place():
    """30 km is 0.27 degrees: these are in different cells of the grid, all near one another, and outnumber the three in one cell."""
    spread = [box(50 + a, 10 + b) for a in (0, 0.14) for b in (0, 0.2)]
    assert holds(usual_area.of(spread + [box(20, 20)] * 3), 50.07, 10.1)


@pytest.mark.parametrize('lat, lng', [(69.6, 19), (-45, 170), (0.01, -0.01), (89.9, 0), (50, 179.9)])
def test_any_place_on_earth(lat, lng):
    assert holds(usual_area.of([box(lat, lng)] * 2 + [box(30, 30)]), lat, lng)


def test_a_very_long_ride_from_home_does_not_make_the_area_large():
    home = [box(50, 10)] * 30
    assert usual_area.of(home + [box(50, 10, 2)]) == usual_area.of(home)


def test_a_track_with_a_wrong_position_says_nothing_and_none_is_none():
    assert usual_area.of([(0.0, 50.0, 0.0, 10.0), box(50, 10)]) == usual_area.of([box(50, 10)])
    assert usual_area.of([(0.0, 50.0, 0.0, 10.0), (None,) * 4]) is None
    assert usual_area.of([]) is None


def test_two_groups_near_one_another_still_give_an_area():
    """Two towns 80 km apart, in cells that are neighbours of the one between them: the middle one of all is near neither."""
    assert usual_area.of([box(50, 10)] * 2 + [box(50.27, 10.4)] + [box(50.54, 10.8)] * 2) is not None


def _area(client, **args):      # noqa: F811
    return client.get('/heatmap/data', query_string=args).get_json()['area']


def test_the_heatmap_gets_the_area_of_the_activities_it_shows(client):      # noqa: F811
    assert holds(_area(client), 51.6, -0.12) and not holds(_area(client), 52.55, -0.12)
    assert holds(_area(client, who='2'), 52.55, -0.12)
    assert holds(_area(client, sport='Run'), 51.703, -0.12) and not holds(_area(client, sport='Run'), 51.503, -0.12)
    assert _area(client, hd='1') is None                                  # the export draws the map as it is


def test_dates_with_no_activities_get_the_usual_area(client):      # noqa: F811
    empty = {'from': '2001-01-01', 'to': '2001-12-31'}
    assert _area(client, **empty) == _area(client)
    assert _area(client, who='2', **empty) == _area(client, who='2')
    assert _area(client, who='3', **empty) is None                        # a friend with no activities at all


def test_a_zwift_world_is_never_the_usual_area(client):      # noqa: F811
    with client.application.app_context():
        db = database.get_db()
        for i in range(8):
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData) "
                       "VALUES (?, 'Watopia', 'VirtualRide', 1, '2026-10-01T08:00:00', 20000, 3600, '{}')", [f'z{i}'])
            stream_store.save(db, f'z{i}', json.dumps({'latlng': {'data': [[-11.64 + n * 0.0001, 166.95] for n in range(60)]}}))
        db.commit()
    for virtual in ('out', 'in', 'only'):
        assert holds(_area(client, virtual=virtual), 51.6, -0.12), virtual
