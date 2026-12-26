"""GET /api/v1/activities' gear=, with= and world= (the phone apps' Gear, Done with and Zwift world menus): the web lists' filters and values, and the choices the
first page sends."""
import database
from services import streams as stream_store
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)
import pytest

#  id, rider, sport, day, bike, kit
ACTS = (('r1', 1, 'Ride', 1, 1, None), ('r2', 1, 'Ride', 2, None, None), ('r3', 1, 'Ride', 3, 3, None), ('run1', 1, 'Run', 4, None, 1),
        ('run2', 1, 'Run', 5, None, None), ('yoga', 1, 'Yoga', 6, None, None), ('s1', 2, 'Ride', 1, 4, None), ('s2', 2, 'Run', 9, None, None))


@pytest.fixture
def filled(phone):  # noqa: F811
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        d.execute("INSERT INTO Kit (id, riderId, name, kind) VALUES (1, 1, 'Fellraiser', 'shoes')")
        for aid, rider, sport, day, bike, kit in ACTS:
            start = f'2026-10-{day:02}T08:00:00'
            d.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, bikeId, "
                      "kitId, rawData) VALUES (?, ?, ?, ?, ?, ?, ?, 20000, 3600, 3600, ?, ?, '{}')", [aid, f'Act {aid}', sport, sport, rider, start, start, bike, kit])
        together(d)
        d.commit()
    return phone


def together(d):
    for a, b in (('r1', 's1'), ('s1', 'r1')):
        d.execute('INSERT INTO RodeWith (activityId, otherActivityId, sharedSecs) VALUES (?, ?, 3600)', [a, b])


def get(phone, query=''):  # noqa: F811
    r = phone.get('/api/v1/activities' + query, headers=phone.H)
    assert r.status_code == 200
    return r.get_json()


def ids(page):
    assert page['total'] >= len(page['items'])
    return [i['id'] for i in page['items']]


OWN = ['yoga', 'run2', 'run1', 'r3', 'r2', 'r1']


def test_gear_takes_the_web_lists_values(filled):
    assert ids(get(filled)) == OWN
    for value, want in (('bike-1', ['r1']), ('bike-3', ['r3']), ('kit-1', ['run1']), ('bike-none', ['r2']), ('kit-none', ['run2']),
                        ('none', ['run2', 'r2']), ('bike-99', []), ('nonsense', OWN), ('bike-1 OR 1=1', OWN)):
        page = get(filled, '?gear=' + value.replace(' ', '%20'))
        assert ids(page) == want and page['total'] == len(want), value


def test_with_takes_the_web_lists_values(filled):
    for value, want in (('any', ['r1']), ('none', OWN[:-1]), ('2', ['r1']), ('3', OWN), ('nonsense', OWN)):
        page = get(filled, '?with=' + value)
        assert ids(page) == want and page['total'] == len(want), value


def test_the_filters_add_to_the_others(filled):
    assert ids(get(filled, '?gear=none&group=ride')) == ['r2']
    assert ids(get(filled, '?gear=none&sport=Run')) == ['run2']
    assert ids(get(filled, '?gear=bike-1&with=2&q=act&group=ride')) == ['r1']
    assert ids(get(filled, '?gear=bike-3&with=2')) == []
    # a second page keeps the filter, and leaves the choices to the first
    second = get(filled, '?with=none&limit=2&offset=2')
    assert ids(second) == ['run1', 'r3'] and second['total'] == 5
    assert 'gear_choices' not in second and 'with_choices' not in second and 'world_choices' not in second


def test_the_first_page_has_the_choices(filled):
    page = get(filled)
    assert [(g['group'], [(c['value'], c['label']) for c in g['choices']]) for g in page['gear_choices']] == [
        ('', [('none', 'No gear (every sport)')]),
        ('Bikes', [('bike-none', 'Rides with no bike'), ('bike-1', 'Roadie'), ('bike-2', 'Zappy'), ('bike-3', 'Old one (retired)')]),
        ('Shoes and other gear', [('kit-none', 'Other sports with no gear'), ('kit-1', 'Fellraiser')])]
    assert [(c['value'], c['label']) for c in page['with_choices']] == [('any', 'Anyone'), ('none', 'No one'), ('2', 'Sam')]
    nothing = get(filled, '?group=swim')                        # no swims at all: the choices still come, or the menus would go
    assert nothing['total'] == 0 and nothing['gear_choices'] == page['gear_choices'] and nothing['with_choices'] == page['with_choices']


def test_a_friends_list_has_done_with_and_no_gear(filled):
    page = get(filled, '?rider=2')
    assert ids(page) == ['s2', 's1'] and page['gear_choices'] == []
    assert [c['value'] for c in page['with_choices']] == ['any', 'none', '1']               # you are who they were with
    assert ids(get(filled, '?rider=2&with=1')) == ['s1'] and ids(get(filled, '?rider=2&with=none')) == ['s2']
    assert ids(get(filled, '?rider=2&gear=bike-4')) == ['s2', 's1']                         # their gear isn't yours to filter by
    everyone = get(filled, '?rider=all&with=any')
    assert sorted(ids(everyone)) == ['r1', 's1'] and everyone['gear_choices'] == []


def test_nothing_done_together_offers_no_done_with(filled):
    with filled.app_.app_context():
        d = database.get_db()
        d.execute('DELETE FROM RodeWith')
        d.commit()
    page = get(filled, '?with=any')
    assert page['with_choices'] == [] and ids(page) == OWN      # a choice kept by the phone from before isn't an empty list


def test_gear_switched_off_offers_none_and_filters_by_none(filled):
    with filled.app_.app_context():
        from services import features
        d = database.get_db()
        features.save(d, 1, {'gear'})
        d.commit()
    page = get(filled, '?gear=bike-1')
    assert page['gear_choices'] == [] and ids(page) == OWN and page['with_choices']


def test_the_zwift_world_filter(filled):
    assert get(filled)['world_choices'] == []
    with filled.app_.app_context():
        d = database.get_db()
        for aid, sport, at in (('z1', 'VirtualRide', (-11.70, 166.95)), ('z2', 'VirtualRun', (-10.80, 165.82)), ('real', 'Ride', (51.49, -0.12))):
            d.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, rawData) "
                      "VALUES (?, ?, ?, ?, 1, '2026-09-01T08:00:00', '2026-09-01T08:00:00', 9000, 1800, '{}')", [aid, aid, sport, sport])
            stream_store.save(d, aid, {'latlng': {'data': [[at[0] + i * 0.0002, at[1]] for i in range(50)]}})
        d.commit()
    page = get(filled)
    assert page['world_choices'] == [{'value': 'makuri-islands', 'label': 'Makuri Islands'}, {'value': 'watopia', 'label': 'Watopia'}]
    assert ids(get(filled, '?world=watopia')) == ['z1'] and ids(get(filled, '?world=watopia&group=run')) == []
    assert ids(get(filled, '?world=london')) == ids(page)               # not offered, as only a real ride was there: no filter
