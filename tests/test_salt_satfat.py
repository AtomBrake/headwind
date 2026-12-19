"""Saturated fat and salt, everywhere a food's figures go: the database step, Open Food Facts and the local copy, corrections, My Foods,
Go-Tos, saved meals, every path that writes a FoodLog row, the goals, the AI estimate, friends' shared foods and Home Assistant."""
import json

import pytest

import app as app_module
import config
import database
from services import credentials, food_cache, food_vision


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'avatars'))
    monkeypatch.setattr(food_cache, '_path', None)
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.commit()
    return a


@pytest.fixture
def client(app):
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _rows(app, sql, args=()):
    with app.app_context():
        return [dict(r) for r in database.get_db().execute(sql, args).fetchall()]


DAY = '2026-12-10'
COLUMNS = {'FoodLog': ('satFat', 'salt'), 'SavedMealItem': ('satFat', 'salt'), 'FoodFavourite': ('satFat', 'salt'),
           'FoodCache': ('satFat100g', 'salt100g'), 'FoodOverride': ('satFat100g', 'salt100g'), 'CustomFood': ('satFat100g', 'salt100g'),
           'SharedFood': ('satFat100g', 'salt100g'), 'Settings': ('nutritionSatFatGoal', 'nutritionSaltGoal')}


# ── The database step ──────────────────────────────────────────────

def test_a_database_from_before_the_step_gets_every_column(app):
    with app.app_context():
        db = database.get_db()
        for table, cols in COLUMNS.items():
            for col in cols:
                db.execute(f'ALTER TABLE {table} DROP COLUMN {col}')
        db.execute('PRAGMA user_version = 34')
        db.commit()
        database.migrate_db()
        assert database.schema_version(db) == database.LATEST
        for table, cols in COLUMNS.items():
            have = {r[1] for r in db.execute(f'PRAGMA table_info({table})')}
            assert set(cols) <= have, table


# ── Open Food Facts and the local copy ─────────────────────────────

def test_open_food_facts_gives_saturated_fat_and_salt_per_100g():
    from routes.nutrition import _off_product_to_dict
    p = _off_product_to_dict({'code': '1', 'product_name': 'Cheddar', 'nutriments': {
        'energy-kcal_100g': 416, 'fat_100g': 34.9, 'saturated-fat_100g': 21.7, 'salt_100g': 1.8}})
    assert p['sat_fat_per_100g'] == 21.7 and p['salt_per_100g'] == 1.8


def test_salt_is_worked_out_from_sodium_when_only_sodium_is_given():
    from routes.nutrition import _off_product_to_dict
    p = _off_product_to_dict({'code': '1', 'product_name': 'Stock cube', 'nutriments': {'energy-kcal_100g': 250, 'sodium_100g': 0.4}})
    assert p['salt_per_100g'] == 1.0
    q = _off_product_to_dict({'code': '2', 'product_name': 'Oats', 'nutriments': {'energy-kcal_100g': 370}})
    assert q['salt_per_100g'] is None and q['sat_fat_per_100g'] is None        # not given: unknown, not none


def test_the_local_copy_keeps_them_and_a_later_copy_without_them_doesnt_wipe_them(app):
    with app.app_context():
        food_cache.store([{'barcode': '500', 'name': 'Crisps', 'kcal_per_100g': 530, 'sat_fat_per_100g': 2.4, 'salt_per_100g': 1.3}])
        food_cache.store([{'barcode': '500', 'name': 'Crisps', 'kcal_per_100g': 530}])
        p = food_cache.get_by_barcode('500')
    assert p['sat_fat_per_100g'] == 2.4 and p['salt_per_100g'] == 1.3


# ── Logging: every path that writes FoodLog ────────────────────────

def test_a_scanned_food_logged_without_them_gets_them_from_the_food_database(app, client):
    with app.app_context():
        food_cache.store([{'barcode': '500', 'name': 'Crisps', 'kcal_per_100g': 530, 'sat_fat_per_100g': 2.4, 'salt_per_100g': 1.3}])
    r = client.post('/nutrition/api/log', json={'date': DAY, 'name': 'Crisps', 'barcode': '500', 'calories': 132.5, 'serving_g': 25})
    assert r.status_code == 200
    row = _rows(app, 'SELECT satFat, salt FROM FoodLog')[0]
    assert row == {'satFat': 0.6, 'salt': 0.33}                   # 25 g of 2.4 and 1.3 per 100 g


def test_a_food_logged_again_by_name_gets_them_in_proportion_to_the_calories(client, app):
    client.post('/nutrition/api/log', json={'date': DAY, 'name': 'Homemade pie', 'calories': 400, 'sat_fat': 8, 'salt': 1.2})
    client.post('/nutrition/api/log', json={'date': DAY, 'name': 'homemade pie', 'calories': 200})
    assert _rows(app, 'SELECT satFat, salt FROM FoodLog ORDER BY id')[1] == {'satFat': 4.0, 'salt': 0.6}


def test_editing_or_scaling_an_entry_writes_the_figures_sent(client, app):
    client.post('/nutrition/api/log', json={'date': DAY, 'name': 'Pizza', 'calories': 800, 'sat_fat': 14, 'salt': 3.2})
    eid = _rows(app, 'SELECT id FROM FoodLog')[0]['id']
    client.post('/nutrition/api/log', json={'id': eid, 'date': DAY, 'name': 'Pizza', 'calories': 400, 'sat_fat': 7, 'salt': 1.6})
    assert _rows(app, 'SELECT satFat, salt FROM FoodLog')[0] == {'satFat': 7, 'salt': 1.6}


def test_a_negative_or_unreadable_figure_is_refused(client):
    for bad in ({'salt': -1}, {'sat_fat': 'lots'}):
        assert client.post('/nutrition/api/log', json={'date': DAY, 'name': 'X', 'calories': 1, **bad}).status_code == 400
    assert client.post('/nutrition/api/log-batch', json={'date': DAY, 'items': [{'name': 'X', 'calories': 1, 'salt': -2}]}).status_code == 400


def test_the_ai_estimates_batch_keeps_them(client, app):
    r = client.post('/nutrition/api/log-batch', json={'date': DAY, 'items': [
        {'name': 'Burger', 'calories': 700, 'sat_fat': 12.5, 'salt': 2.8, 'source': 'photo_ai'},
        {'name': 'Cola', 'calories': 140, 'sat_fat': None, 'salt': None, 'source': 'photo_ai'}]})
    assert r.status_code == 200
    assert _rows(app, 'SELECT satFat, salt FROM FoodLog ORDER BY id') == [{'satFat': 12.5, 'salt': 2.8}, {'satFat': None, 'salt': None}]


def test_copying_a_day_copies_them(client, app):
    client.post('/nutrition/api/log', json={'date': DAY, 'name': 'Porridge', 'calories': 300, 'sat_fat': 2, 'salt': 0.1, 'meal_type': 'breakfast'})
    assert client.post('/nutrition/api/copy-day', json={'from_date': DAY, 'to_date': '2026-12-11'}).get_json()['count'] == 1
    assert _rows(app, "SELECT satFat, salt FROM FoodLog WHERE logDate='2026-12-11'") == [{'satFat': 2, 'salt': 0.1}]


def test_a_saved_meal_keeps_them_and_logs_them_scaled(client, app):
    r = client.post('/nutrition/api/saved-meals', json={'name': 'Fry-up', 'items': [
        {'foodName': 'Bacon', 'calories': 200, 'satFat': 6, 'salt': 2.4, 'servingG': 60},
        {'foodName': 'Tomato', 'calories': 20, 'satFat': 0, 'salt': 0, 'servingG': 80}]})
    meal = r.get_json()['id']
    listed = client.get('/nutrition/api/saved-meals').get_json()[0]['items']
    assert [(i['satFat'], i['salt']) for i in listed] == [(6, 2.4), (0, 0)]
    client.post(f'/nutrition/api/saved-meals/{meal}/log', json={'date': DAY, 'scale': 0.5})
    assert _rows(app, 'SELECT satFat, salt FROM FoodLog ORDER BY id') == [{'satFat': 3, 'salt': 1.2}, {'satFat': 0, 'salt': 0}]   # 0 stays 0, not unknown


def test_the_day_shows_them_and_fills_a_row_without_them_from_what_is_known(client, app):
    client.post('/nutrition/api/my-foods', json={'name': 'Flapjack', 'kcal_per_100g': 450, 'sat_fat_per_100g': 9, 'salt_per_100g': 0.5, 'serving_g': 60})
    with app.app_context():
        database.get_db().execute("INSERT INTO FoodLog (riderId, logDate, foodName, calories, servingG, quantity) VALUES (1, ?, 'Flapjack', 270, 60, 1)", [DAY])
        database.get_db().commit()
    e = client.get(f'/nutrition/api/day/{DAY}').get_json()['entries'][0]
    assert e['satFat'] == 5.4 and e['salt'] == 0.3


# ── Corrections, My Foods and Go-Tos ───────────────────────────────

def test_a_correction_is_kept_on_the_barcode_and_given_back_by_a_lookup(client, app):
    with app.app_context():
        food_cache.store([{'barcode': '700', 'name': 'Soup', 'kcal_per_100g': 40}])
    r = client.post('/nutrition/api/food-nutrition', json={'name': 'Soup', 'barcode': '700', 'kcal_per_100g': 40, 'fat_per_100g': 1.5,
                                                         'sat_fat_per_100g': 0.4, 'salt_per_100g': 0.65})
    assert r.get_json()['saved_as'] == 'override'
    p = client.get('/nutrition/api/lookup/700').get_json()
    assert p['sat_fat_per_100g'] == 0.4 and p['salt_per_100g'] == 0.65
    assert _rows(app, "SELECT satFat100g, salt100g FROM FoodCache WHERE key='700'") == [{'satFat100g': 0.4, 'salt100g': 0.65}]


def test_save_corrections_without_fibre_saturated_fat_or_salt_keeps_them(client, app):
    client.post('/nutrition/api/override', json={'barcode': '800', 'name': 'Bar', 'kcal_per_100g': 400, 'fibre_per_100g': 5,
                                                 'sat_fat_per_100g': 3, 'salt_per_100g': 0.2})
    client.post('/nutrition/api/override', json={'barcode': '800', 'name': 'Bar', 'kcal_per_100g': 410})
    assert _rows(app, 'SELECT kcal100g, fibre100g, satFat100g, salt100g FROM FoodOverride') == [
        {'kcal100g': 410, 'fibre100g': 5, 'satFat100g': 3, 'salt100g': 0.2}]


def test_my_foods_keep_them_per_100g(client):
    fid = client.post('/nutrition/api/my-foods', json={'name': 'Granola', 'kcal_per_100g': 450, 'sat_fat_per_100g': 4, 'salt_per_100g': 0.1}).get_json()['id']
    client.put(f'/nutrition/api/my-foods/{fid}', json={'name': 'Granola', 'kcal_per_100g': 450, 'sat_fat_per_100g': 4.5, 'salt_per_100g': 0.12})
    f = client.get('/nutrition/api/my-foods').get_json()[0]
    assert f['sat_fat_per_100g'] == 4.5 and f['salt_per_100g'] == 0.12
    assert {'label': 'Low Salt', 'color': 'salt'} in f['tags']


def test_a_go_to_keeps_them(client):
    client.post('/nutrition/api/favourites', json={'foodName': 'Latte', 'calories': 190, 'satFat': 4.4, 'salt': 0.4, 'servingG': 350})
    f = client.get('/nutrition/api/favourites').get_json()[0]
    assert f['satFat'] == 4.4 and f['salt'] == 0.4


# ── Goals ──────────────────────────────────────────────────────────

def test_the_limits_are_the_uk_reference_intakes_until_set(client):
    g = client.get('/nutrition/api/goals').get_json()
    assert g['sat_fat'] == 20 and g['salt'] == 6
    client.post('/nutrition/api/goals', json={'cal': 2200, 'sat_fat': 25, 'salt': 8.5})
    g = client.get('/nutrition/api/goals').get_json()
    assert g['sat_fat'] == 25 and g['salt'] == 8.5
    client.post('/nutrition/api/goals', json={'cal': 2200})                   # a client that doesn't send them leaves them alone
    assert client.get('/nutrition/api/goals').get_json()['salt'] == 8.5
    client.post('/nutrition/api/goals', json={'cal': 2200, 'salt': None})     # cleared: the reference again
    assert client.get('/nutrition/api/goals').get_json()['salt'] == 6
    assert client.post('/nutrition/api/goals', json={'salt': -1}).status_code == 400


# ── The AI estimate ────────────────────────────────────────────────

class _FakeChat:
    def __init__(self, reply):
        self.reply, self.sent = reply, []

    def __call__(self, messages, **kw):
        self.sent.append(messages[0]['content'])
        return json.dumps(self.reply)


def test_the_ai_is_asked_for_them_and_they_are_totalled(monkeypatch):
    fake = _FakeChat({'name': 'Lunch', 'items': [
        {'name': 'Pasty', 'kind': 'food', 'portion': '~200 g', 'calories': 550, 'protein': 14, 'carbs': 50, 'fat': 32, 'saturated_fat': 15, 'salt': 1.6},
        {'name': 'Apple', 'kind': 'food', 'portion': '~150 g', 'calories': 80, 'protein': 0, 'carbs': 20, 'fat': 0, 'saturated_fat': 0, 'salt': 0.01}]})
    monkeypatch.setattr(food_vision, 'get_chat', lambda: fake)
    out = food_vision.estimate_meal([], 'a pasty and an apple')
    prompt = fake.sent[0][0]['text']
    assert '"saturated_fat": number' in prompt and '"salt": number' in prompt and 'not sodium' in prompt
    assert out['items'][0]['sat_fat'] == 15 and out['items'][0]['salt'] == 1.6
    assert out['totals']['sat_fat'] == 15 and out['totals']['salt'] == 1.61


def test_an_ai_reply_without_them_leaves_them_unknown(monkeypatch):
    fake = _FakeChat({'name': 'Tea', 'items': [{'name': 'Tea', 'kind': 'drink', 'portion': '250 ml', 'calories': 30, 'protein': 1, 'carbs': 3, 'fat': 1}]})
    monkeypatch.setattr(food_vision, 'get_chat', lambda: fake)
    out = food_vision.estimate_meal([], 'a cup of tea')
    assert out['items'][0]['sat_fat'] is None and out['totals']['sat_fat'] is None and out['totals']['salt'] is None


# ── Tags, friends' shared foods ────────────────────────────────────

def test_low_salt_and_low_saturated_fat_tags():
    from services.food_quality import nutrient_tags
    labels = lambda **kw: [t['label'] for t in nutrient_tags(**kw)]
    assert 'Low Salt' in labels(salt_per_100g=0.3) and 'Low Salt' not in labels(salt_per_100g=0.31)
    assert 'Low Sat Fat' in labels(fat_per_100g=10, sat_fat_per_100g=1.2)
    assert labels(fat_per_100g=2, sat_fat_per_100g=0.5) == ['Low Fat']          # low fat says it already
    assert labels() == []


def test_friends_shared_foods_carry_them(client, app):
    from services import shared_foods
    client.post('/nutrition/api/override', json={'barcode': '900', 'name': 'Oatcake', 'kcal_per_100g': 440, 'sat_fat_per_100g': 3.1, 'salt_per_100g': 1.1})
    with app.app_context():
        rec = next(shared_foods.feed_records(1))
    assert rec['satFat100g'] == 3.1 and rec['salt100g'] == 1.1
    shared = {'name': 'Oatcake', 'kcal_per_100g': 440, 'protein_per_100g': 10, 'carbs_per_100g': 60, 'fat_per_100g': 18,
              'fibre_per_100g': None, 'sat_fat_per_100g': None, 'salt_per_100g': 1.0, 'shared_from': 'Sam'}
    out = shared_foods.overlay({'sat_fat_per_100g': 2.9, 'salt_per_100g': 1.4}, shared)
    assert out['sat_fat_per_100g'] == 2.9 and out['salt_per_100g'] == 1.0      # the friend's figure where they gave one


# ── Home Assistant ─────────────────────────────────────────────────

def test_home_assistant_gets_the_days_figures_limits_and_each_meals(client, app):
    from services import mqtt, tz
    today = tz.today().isoformat()
    client.post('/nutrition/api/log', json={'date': today, 'name': 'Toast', 'calories': 200, 'sat_fat': 3, 'salt': 0.9, 'meal_type': 'breakfast'})
    client.post('/nutrition/api/log', json={'date': today, 'name': 'Soup', 'calories': 150, 'sat_fat': 1.5, 'salt': 1.85, 'meal_type': 'lunch'})
    client.post('/nutrition/api/goals', json={'salt': 5})
    with app.app_context():
        n = mqtt._gather_nutrition(1)
        out = mqtt._nutrition_state_values(n, 1)
    assert out['nutrition_sat_fat_g'] == '4.5' and out['nutrition_sat_fat_goal'] == '20' and out['nutrition_sat_fat_remaining'] == '15.5'
    assert out['nutrition_salt_g'] == '2.75' and out['nutrition_salt_goal'] == '5.0' and out['nutrition_salt_remaining'] == '2.25'
    assert out['nutrition_breakfast_salt'] == '0.9' and out['nutrition_lunch_sat_fat'] == '1.5'
    uids = {s[0] for s in mqtt.NUTRITION_SENSORS}
    assert {'nutrition_sat_fat_g', 'nutrition_salt_goal', 'nutrition_dinner_salt'} <= uids
