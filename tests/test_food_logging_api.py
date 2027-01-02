"""What the phone's food logging leans on (ios/Headwind/Food): the nutrition endpoints with a device token, and nothing logged twice when a
queued entry is sent again after a lost reply."""
import re
from pathlib import Path

import pytest

import database
from routes import nutrition
from tests.test_ios_api import phone  # noqa: F401  (a fixture)

DAY = '2026-12-10'
CID = '5F6C3D0E-0000-4000-8000-000000000001'


def post(phone, path, body):
    return phone.post('/nutrition/api/' + path, headers=phone.H, json=body)


def entries(phone, day=DAY):
    return phone.get(f'/nutrition/api/day/{day}', headers=phone.H).get_json()['entries']


@pytest.fixture
def meal(phone):
    """A saved meal of two foods; its id."""
    r = post(phone, 'saved-meals', {'name': 'Porridge and coffee', 'items': [
        {'foodName': 'Porridge', 'calories': 300, 'protein': 10, 'servingG': 60}, {'foodName': 'Coffee', 'calories': 20, 'salt': 0}]})
    assert r.status_code == 201
    return r.get_json()['id']


def test_a_food_sent_twice_is_logged_once(phone):
    body = {'date': DAY, 'name': 'Banana', 'calories': 90, 'meal_type': 'snacks', 'client_id': CID}
    first, again = post(phone, 'log', body).get_json(), post(phone, 'log', body).get_json()
    assert again['duplicate'] and again['id'] == first['id']         # the id, so a queued edit or delete of it still finds it
    assert [e['foodName'] for e in entries(phone)] == ['Banana']


def test_a_food_deleted_before_the_retry_stays_deleted(phone):
    body = {'date': DAY, 'name': 'Banana', 'calories': 90, 'client_id': CID}
    eid = post(phone, 'log', body).get_json()['id']
    assert phone.delete(f'/nutrition/api/log/{eid}', headers=phone.H).status_code == 200
    assert post(phone, 'log', body).get_json()['duplicate']
    assert entries(phone) == []


def test_water_sent_twice_counts_once_and_undo_takes_it_away(phone):
    from services import tz
    today = tz.today().isoformat()
    body = {'date': today, 'ml': 250, 'client_id': CID}
    wid = post(phone, 'water', body).get_json()['id']
    assert post(phone, 'water', body).get_json()['duplicate']
    t = phone.get('/api/v1/today', headers=phone.H).get_json()
    assert (t['water_ml'], t['last_water']) == (250, {'id': wid, 'ml': 250})
    phone.delete(f'/nutrition/api/water/{wid}', headers=phone.H)
    t = phone.get('/api/v1/today', headers=phone.H).get_json()
    assert (t['water_ml'], t['last_water']) == (0, None)


def test_a_saved_meal_sent_twice_is_logged_once(phone, meal):
    body = {'date': DAY, 'meal_type': 'breakfast', 'scale': 0.5, 'client_id': CID}
    first, again = post(phone, f'saved-meals/{meal}/log', body).get_json(), post(phone, f'saved-meals/{meal}/log', body).get_json()
    assert again['duplicate'] and again['id'] == first['id']
    assert [(e['foodName'], e['calories'], e['mealType']) for e in entries(phone)] == [('Porridge', 150, 'breakfast'), ('Coffee', 10, 'breakfast')]


def test_a_saved_meals_retry_after_it_was_deleted_is_still_a_repeat(phone, meal):
    body = {'date': DAY, 'client_id': CID}
    post(phone, f'saved-meals/{meal}/log', body)
    phone.delete(f'/nutrition/api/saved-meals/{meal}', headers=phone.H)
    assert post(phone, f'saved-meals/{meal}/log', body).get_json()['duplicate']
    assert post(phone, f'saved-meals/{meal}/log', {**body, 'client_id': CID[:-1] + '2'}).status_code == 404
    assert post(phone, 'log', {'date': DAY, 'name': 'Tea', 'calories': 5}).status_code == 200      # the refusal left no lock behind


def test_a_saved_meal_logs_twice_when_asked_twice(phone, meal):
    """The web page sends no client_id: each press of + Log is a meal."""
    for _ in range(2):
        assert post(phone, f'saved-meals/{meal}/log', {'date': DAY, 'meal_type': 'lunch', 'scale': 1}).get_json()['ok']
    assert len(entries(phone)) == 4


@pytest.mark.parametrize('bad', [{'date': None}, {'date': 'today'}, {'scale': 0}, {'scale': -1}, {'scale': 'lots'}, {'scale': float('nan')}])
def test_a_saved_meal_refuses_a_bad_day_or_scale(phone, meal, bad):
    assert post(phone, f'saved-meals/{meal}/log', {'date': DAY, 'scale': 1, **bad}).status_code == 400
    assert entries(phone) == []


BATCH = {'date': DAY, 'water_ml': 330, 'client_id': CID, 'items': [
    {'name': 'Curry', 'calories': 560, 'meal_type': 'dinner', 'source': 'photo_ai'}, {'name': 'Rice', 'calories': 420, 'meal_type': 'dinner', 'source': 'photo_ai'}]}


def test_a_meal_from_photos_sent_twice_is_logged_once_water_and_all(phone):
    first, again = post(phone, 'log-batch', BATCH).get_json(), post(phone, 'log-batch', BATCH).get_json()
    assert again['duplicate'] and again['id'] == first['id'] == entries(phone)[0]['id']
    assert [e['foodName'] for e in entries(phone)] == ['Curry', 'Rice']
    assert phone.get(f'/nutrition/api/day/{DAY}', headers=phone.H).get_json()['water_ml'] == 330


def test_a_glass_of_water_alone_sent_twice_counts_once(phone):
    body = {'date': DAY, 'items': [], 'water_ml': 500, 'client_id': CID}
    assert post(phone, 'log-batch', body).get_json()['id'] is None
    assert post(phone, 'log-batch', body).get_json()['duplicate']
    assert phone.get(f'/nutrition/api/day/{DAY}', headers=phone.H).get_json()['water_ml'] == 500


def test_a_batch_that_was_refused_can_be_sent_right_with_the_same_id(phone):
    assert post(phone, 'log-batch', {**BATCH, 'water_ml': -1}).status_code == 400
    assert not post(phone, 'log-batch', BATCH).get_json().get('duplicate') and len(entries(phone)) == 2


def test_the_page_logs_a_batch_each_time_it_asks(phone):
    """The web sends no client_id."""
    for _ in range(2):
        post(phone, 'log-batch', {**BATCH, 'client_id': None})
    assert len(entries(phone)) == 4


def test_the_phone_gets_an_estimate_with_its_token_and_knows_when_there_is_no_ai(phone, monkeypatch):
    import json
    from services import ai
    ping = lambda: phone.get('/api/v1/ping', headers=phone.H).get_json()
    ask = lambda: phone.post('/nutrition/api/estimate-meal', headers=phone.H, data={'hint': 'a pint of squash'})
    assert ping()['ai'] is False and ping()['api'] >= 22
    r = ask()
    assert r.status_code == 400 and r.get_json()['error'] == 'Set up an AI provider in Settings → AI to estimate meals.'
    monkeypatch.setattr(ai, 'get_chat', lambda: lambda *a, **k: '')
    assert ping()['ai'] is True
    from services import food_vision
    monkeypatch.setattr(food_vision, 'get_chat', lambda: lambda *a, **k: json.dumps(
        {'name': 'Squash', 'items': [{'name': 'Squash', 'kind': 'drink', 'portion': '568 ml', 'ml': 568, 'calories': 20}]}))
    d = ask().get_json()
    assert d['items'][0]['ml'] == 568 and d['image_url'] is None


def test_an_edit_changes_the_entry_and_may_be_sent_again(phone):
    eid = post(phone, 'log', {'date': DAY, 'name': 'Rice', 'calories': 200, 'serving_g': 150, 'meal_type': 'lunch', 'client_id': CID}).get_json()['id']
    for _ in range(2):
        post(phone, 'log', {'id': eid, 'date': DAY, 'name': 'Rice', 'calories': 100, 'serving_g': 75, 'meal_type': 'dinner'})
    assert [(e['calories'], e['servingG'], e['mealType']) for e in entries(phone)] == [(100, 75, 'dinner')]


def test_today_names_the_meals_as_the_nutrition_page_does(phone):
    t = phone.get('/api/v1/today', headers=phone.H).get_json()
    js = Path('static/js/nutrition.js').read_text(encoding='utf-8')
    page = re.findall(r"\{ key:'(\w+)',\s+label:'([^']+)' \}", js.split('const MEALS', 1)[1].split('];', 1)[0])
    assert [(m['key'], m['label']) for m in t['meals']] == page == list(nutrition.MEALS.items())
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 19


def test_with_nutrition_off_today_has_no_meals_and_nothing_logs(phone):
    from services import features
    phone.web.post('/settings/features', data={'on': [f.key for f in features.FEATURES if f.key != 'nutrition']})
    t = phone.get('/api/v1/today', headers=phone.H).get_json()
    assert t['meals'] == [] and t['last_water'] is None
    r = post(phone, 'log', {'date': DAY, 'name': 'Banana', 'calories': 90, 'client_id': CID})
    assert r.status_code == 403 and r.get_json()['feature_off'] == 'nutrition'


def test_the_lists_the_add_screen_reads_take_the_phones_token(phone, meal):
    post(phone, 'log', {'date': DAY, 'name': 'Banana', 'calories': 90, 'meal_type': 'snacks'})
    post(phone, 'favourites', {'foodName': 'Toast', 'calories': 120, 'servingG': 40})
    post(phone, 'my-foods', {'name': 'Flapjack', 'kcal_per_100g': 450, 'serving_g': 60})
    get = lambda p: phone.get('/nutrition/api/' + p, headers=phone.H).get_json()
    recent = get('recent?meal_type=snacks&offset=0&limit=20')
    assert [i['foodName'] for i in recent['items']] == ['Banana'] and not recent['hasMore'] and not recent['fallback']
    assert get('recent?meal_type=dinner')['fallback']
    assert [f['foodName'] for f in get('favourites')] == ['Toast']
    assert [f['name'] for f in get('my-foods')] == ['Flapjack']
    assert get('saved-meals')[0]['totalCal'] == 320


# ── The rest of the diary (api 24): other days, Copy yd, saved meals, My Foods, Drink ──

NEXT = '2026-12-11'


def day(phone, d):
    return phone.get(f'/api/v1/today?date={d}', headers=phone.H).get_json()


def test_another_days_diary_has_its_food_and_nothing_of_today(phone):
    post(phone, 'log', {'date': DAY, 'name': 'Banana', 'calories': 90, 'meal_type': 'snacks'})
    post(phone, 'water', {'date': DAY, 'ml': 250})
    t = day(phone, DAY)
    assert t['date'] == DAY and [e['foodName'] for e in t['entries']] == ['Banana'] and t['eaten']['calories'] == 90
    assert t['water_ml'] == 250 and t['last_water']['ml'] == 250 and [m['key'] for m in t['meals']] == nutrition.MEAL_KEYS
    assert t['steps'] is t['workouts'] is t['activity_goals'] is t['challenges'] is None and t['recent'] == t['favourites'] == []
    assert day(phone, NEXT)['entries'] == []
    today = phone.get('/api/v1/today', headers=phone.H).get_json()
    assert today['entries'] == [] and today['steps'] is not None and today['workouts'] == [] and [r['foodName'] for r in today['recent']] == ['Banana']
    assert day(phone, today['date'])['steps'] is not None                 # today by its date is today
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 24


@pytest.mark.parametrize('bad', ['yesterday', '2026-02-30', '20261210'])
def test_a_day_that_isnt_one_is_refused(phone, bad):
    assert phone.get(f'/api/v1/today?date={bad}', headers=phone.H).status_code == 400
    assert post(phone, 'copy-day', {'from_date': bad, 'to_date': DAY}).status_code == 400
    assert post(phone, 'copy-day', {'from_date': DAY, 'to_date': bad}).status_code == 400


def test_a_meal_copied_twice_with_one_id_is_there_once(phone):
    for name, meal in (('Soup', 'lunch'), ('Roll', 'lunch'), ('Curry', 'dinner')):
        post(phone, 'log', {'date': DAY, 'name': name, 'calories': 100, 'meal_type': meal})
    body = {'from_date': DAY, 'to_date': NEXT, 'meal_type': 'lunch', 'client_id': CID}
    first, again = post(phone, 'copy-day', body).get_json(), post(phone, 'copy-day', body).get_json()
    assert first['ok'] and first['count'] == 2 and again['ok'] and again['duplicate'] and again['id'] == first['id']
    assert [e['foodName'] for e in entries(phone, NEXT)] == ['Soup', 'Roll']
    assert post(phone, 'copy-day', {**body, 'meal_type': None, 'client_id': CID[:-1] + '2'}).get_json()['count'] == 3


def test_copying_a_day_with_nothing_on_it_says_so_and_may_be_asked_again(phone):
    body = {'from_date': DAY, 'to_date': NEXT, 'client_id': CID}
    assert post(phone, 'copy-day', body).get_json() == {'ok': True, 'count': 0}
    post(phone, 'log', {'date': DAY, 'name': 'Soup', 'calories': 100})                 # in no meal: Uncategorised
    assert post(phone, 'copy-day', {**body, 'meal_type': 'lunch'}).get_json()['count'] == 0
    assert post(phone, 'copy-day', {**body, 'meal_type': 'uncategorised'}).get_json()['count'] == 1


def test_a_saved_meal_and_a_food_made_twice_with_one_id_are_there_once(phone):
    listed = lambda p: phone.get('/nutrition/api/' + p, headers=phone.H).get_json()
    for path, body in (('saved-meals', {'name': 'Lunch', 'items': [{'foodName': 'Soup', 'calories': 200}]}), ('my-foods', {'name': 'Flapjack', 'kcal_per_100g': 450})):
        first, again = (post(phone, path, {**body, 'client_id': CID}).get_json() for _ in range(2))
        assert again['duplicate'] and again['id'] == first['id'] == listed(path)[0]['id'] and len(listed(path)) == 1
        post(phone, path, body)                                             # the web sends none
        assert len(listed(path)) == 2


def test_a_saved_meal_or_food_with_nonsense_in_it_is_refused(phone):
    for items in ([{'calories': 5}], ['Soup'], {'foodName': 'Soup'}, [{'foodName': 'Soup', 'calories': 'lots'}]):
        assert post(phone, 'saved-meals', {'name': 'Lunch', 'items': items}).status_code == 400
    assert post(phone, 'my-foods', {'name': 'Flapjack', 'kcal_per_100g': -1}).status_code == 400
    assert phone.put('/nutrition/api/my-foods/99', headers=phone.H, json={'name': 'Flapjack', 'kcal_per_100g': 1}).status_code == 404


def test_editing_a_food_keeps_what_the_form_has_no_box_for(phone):
    post(phone, 'my-foods', {'name': 'Granola', 'kcal_per_100g': 450, 'fibre_per_100g': 8, 'sat_fat_per_100g': 4, 'salt_per_100g': 0.1})
    get = lambda: phone.get('/nutrition/api/my-foods', headers=phone.H).get_json()[0]
    put = lambda **k: phone.put(f"/nutrition/api/my-foods/{get()['id']}", headers=phone.H, json={'name': 'Granola', 'kcal_per_100g': 460, **k})
    assert put(protein_per_100g=9).status_code == 200
    f = get()
    assert (f['kcal_per_100g'], f['protein_per_100g'], f['fibre_per_100g'], f['sat_fat_per_100g'], f['salt_per_100g']) == (460, 9, 8, 4, 0.1)
    put(fibre_per_100g=None)                                                # sent empty is emptied
    assert get()['fibre_per_100g'] is None and get()['salt_per_100g'] == 0.1


def test_the_drinks_are_the_same_on_the_page_and_the_phone(phone):
    import json
    from services import alcohol
    t = phone.get('/api/v1/today', headers=phone.H).get_json()
    page = json.loads(re.search(r'id="drinksData">(.*?)</script>', phone.web.get('/nutrition/').get_data(as_text=True)).group(1))
    assert t['drinks'] == page['drinks'] == alcohol.DRINKS and len(t['drinks']) == 12
    assert t['kcal_per_unit'] == page['kcalPerUnit'] == alcohol.KCAL_PER_UNIT
