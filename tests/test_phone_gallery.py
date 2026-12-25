"""GET /api/v1/gallery (api 30): the Gallery page for the iPhone and Android apps (routes/api_v1.gallery_list). Its order, filters and pages are
services/gallery.py's, which tests/test_gallery.py tests. Throwaway DB."""
import pytest

import database
from services import gallery
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)

ACTIVITIES = (('ride', 'Hill loop', 'GravelRide', 1, '2026-10-20T08:00:00'), ('road', 'To the sea', 'Ride', 1, '2026-10-10T08:00:00'),
              ('run', None, 'TrailRun', 1, '2025-05-01T09:00:00'), ('theirs', "Sam's ride", 'Ride', 2, '2026-10-21T08:00:00'))
#         id, activity, position, video, caption
PHOTOS = ((1, 'run', 0, False, None), (2, 'ride', 1, True, None), (3, 'ride', 0, False, 'At the top'), (4, 'road', 0, False, None),
          (5, 'theirs', 0, False, None))


@pytest.fixture
def filled(phone):  # noqa: F811
    with phone.app_.app_context():
        db = database.get_db()
        db.executemany('INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime) VALUES (?,?,?,?,?,20000,3600)', ACTIVITIES)
        db.executemany('INSERT INTO ActivityPhoto (id, activityId, position, filename, caption) VALUES (?,?,?,?,?)',
                       [(n, aid, pos, f"act_{n:012x}{'.mp4' if video else '.jpg'}", caption) for n, aid, pos, video, caption in PHOTOS])
        db.commit()
    return phone


def get(phone, query=''):  # noqa: F811
    r = phone.get('/api/v1/gallery' + query, headers=phone.H)
    assert r.status_code == 200
    return r.get_json()


def ids(page):
    return [i['photo']['id'] for i in page['items']]


def test_the_first_page(filled):
    page = get(filled)
    assert ids(page) == [3, 2, 4, 1] and page['after'] is None            # never a friend's
    assert page['items'][0] == {
        'photo': {'id': 3, 'caption': 'At the top', 'url': '/api/v1/photos/act_000000000003.jpg', 'video': False,
                  'thumb_url': '/api/v1/photos/act_000000000003_t.jpg'},
        'activity': {'id': 'ride', 'name': 'Hill loop', 'sport': 'GravelRide', 'label': 'Gravel ride', 'group': 'ride', 'date': '2026-10-20T08:00:00'}}
    video = page['items'][1]['photo']
    assert video['video'] is True and video['thumb_url'] is None and video['url'].endswith('.mp4')
    assert (page['photos'], page['videos']) == (3, 1)
    assert (page['sport'], page['year'], page['show']) == ('', '', '')


def test_what_the_filters_offer(filled):
    page = get(filled)
    alone, rides = page['sport_choices']                                  # one sport of the family: no heading, and first
    assert alone['group'] == '' and [c['value'] for c in alone['choices']] == ['run']
    assert rides['group'] and [c['value'] for c in rides['choices']][0] == 'ride' and {c['value'] for c in rides['choices']} == {'ride', 'Ride', 'GravelRide'}
    assert rides['choices'][0]['label'].startswith('All ') and page['years'] == ['2026', '2025']
    assert [c['value'] for c in page['show_choices']] == ['photos', 'videos']


@pytest.mark.parametrize('query, want, on', [
    ('?sport=ride', [3, 2, 4], ('ride', '', '')), ('?sport=GravelRide&show=videos', [2], ('GravelRide', '', 'videos')),
    ('?year=2025', [1], ('', '2025', '')), ('?sport=run&year=2026', [], ('run', '2026', '')),
    ('?sport=swim&year=1999&show=x', [3, 2, 4, 1], ('', '', ''))])        # no longer offered: no filter, and the app is told so
def test_filters(filled, query, want, on):
    page = get(filled, query)
    assert ids(page) == want and (page['sport'], page['year'], page['show']) == on
    assert page['photos'] + page['videos'] == len(want) and page['sport_choices']


def test_pages(filled):
    first = get(filled, '?limit=3')
    second = filled.get('/api/v1/gallery', query_string={'limit': 3, 'after': first['after']}, headers=filled.H).get_json()
    assert ids(first) + ids(second) == [3, 2, 4, 1]
    assert set(second) == {'items', 'after'} and second['after'] is None  # the counts and choices are the first page's
    assert filled.get('/api/v1/gallery?limit=x', headers=filled.H).status_code == 400
    assert len(ids(get(filled, '?limit=0'))) == 1


def test_no_photos_and_no_token(phone):  # noqa: F811
    page = get(phone)
    assert page['items'] == [] and page['sport_choices'] == [] and page['photos'] == page['videos'] == 0
    assert phone.get('/api/v1/gallery').status_code == 401
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 30


def test_its_addresses_are_the_activitys_own(filled):
    detail = filled.get('/api/v1/activities/ride?videos=1', headers=filled.H).get_json()['photos']
    in_gallery = [i['photo'] for i in get(filled)['items'] if i['activity']['id'] == 'ride']
    assert [{k: p[k] for k in g} for p, g in zip(detail, in_gallery, strict=True)] == in_gallery
    assert gallery.PAGE <= 100
