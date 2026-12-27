"""The moving figures of the exercises (services/exercise_pictures.py): on the web pages, and in GET /api/v1/exercises."""
import json
import re
from math import hypot

import pytest

from services import exercise_pictures, exercises, workout_builder
from tests.test_training import _NoThread, app, client, db  # noqa: F401  (the fixtures of the Training pages)
from tests.test_workout_builder import DAILY, routine


def test_each_exercise_has_a_picture_and_nothing_else_does():
    assert set(exercise_pictures.POSES) == set(exercises.BY_ID)


@pytest.mark.parametrize('id', list(exercises.BY_ID))
def test_a_picture_is_a_body_on_the_page_that_moves_smoothly(id):
    p = exercise_pictures.data(id)
    pairs = lambda line: list(zip(line[::2], line[1::2]))                                            # noqa: E731
    assert p['frames'] and all([len(x) for x in f] == [len(x) for x in p['frames'][0]] and len(f) == len(p['lines']) for f in p['frames'])
    for line in p['still'] + [{'points': x} for f in p['frames'] for x in f]:
        assert all(0 <= x <= p['width'] and 0 <= y <= p['height'] for x, y in pairs(line['points'])), line
    body = [i for i, line in enumerate(p['lines']) if line['part'] in ('body', 'far')]
    if exercise_pictures.POSES[id].view != 'above':
        # nothing goes through the floor
        assert max(y for f in p['frames'] for i in body for _, y in pairs(f[i])) <= exercise_pictures.FLOOR + 1
    if len(p['frames']) > 1:
        for f, g in zip(p['frames'], p['frames'][1:]):
            assert max(hypot(a - c, b - d) for i in body for (a, b), (c, d) in zip(pairs(f[i]), pairs(g[i]))) < 47


@pytest.mark.parametrize('id', list(exercises.BY_ID))
def test_arms_and_legs_do_not_become_longer(id):
    pic = exercise_pictures.POSES[id]
    for pose in exercise_pictures._sequence(pic, exercise_pictures._full(pic.poses)):
        j = exercise_pictures._joints(pose, pic.view)
        for far in ('', '2'):
            for a, b, c, most in (('shoulder', 'elbow', 'hand', 55), ('hip', 'knee', 'foot', 83)):
                a = j[a + (far or '1')]
                length = hypot(a[0] - j[b + far][0], a[1] - j[b + far][1]) + hypot(j[b + far][0] - j[c + far][0], j[b + far][1] - j[c + far][1])
                assert length <= most * 1.2, (b + far, length)


def test_a_hold_that_does_not_move_is_one_frame():
    assert len(exercise_pictures.data('plank')['frames']) == 1 < len(exercise_pictures.data('press_up')['frames'])


def test_the_apps_get_the_pictures(client):  # noqa: F811
    got = client.get('/api/v1/exercises?ids=plank,press_up,nothing,plank').get_json()['exercises']
    assert [e['id'] for e in got] == ['plank', 'press_up']
    assert got[1]['name'] == 'Press-up' and got[1]['how'] and got[1]['picture'] == json.loads(json.dumps(exercise_pictures.data('press_up')))
    assert len(client.get('/api/v1/exercises').get_json()['exercises']) == len(exercises.BY_ID)
    assert client.get('/api/v1/ping').get_json()['api'] >= 38


def test_the_page_of_a_workout_shows_them(client, db):  # noqa: F811
    first = routine(db)[0]
    page = client.get(f"/training/workout/{first['id']}").data.decode()
    guide = exercises.guide(first['steps'])
    assert page.count('<svg class="exercise-picture"') == len(guide) > 3 and 'js/exercise_pictures.js' in page
    assert re.search(r'<animate attributeName="points" dur="[\d.]+s"', page)
    form = {k: [str(x) for x in v] if isinstance(v, list) else str(v) for k, v in DAILY.items()}
    assert '<svg class="exercise-picture"' in client.post('/training/builder/edit', data={**form, 'do': 'show'}).data.decode()


def test_the_warm_ups_and_stretches_have_pictures():
    for ids in (*workout_builder.WARM_UPS.values(), *workout_builder.STRETCHES.values()):
        assert all(exercise_pictures.data(i) for i in ids)
