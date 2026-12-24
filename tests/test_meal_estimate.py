"""Add food → Photo or Describe: the AI estimate of a meal or a drink from photos, a description, or both (services/food_vision.estimate_meal,
POST /nutrition/api/estimate-meal), and logging what it found (POST /nutrition/api/log-batch). The AI is faked: no network."""
import io
import json

import pytest
from PIL import Image

import app as app_module
import config
import database
from services import credentials, food_cache, food_vision


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def _png(colour='red'):
    buf = io.BytesIO()
    Image.new('RGB', (20, 20), colour).save(buf, 'PNG')
    return buf.getvalue()


@pytest.fixture
def ai(monkeypatch):
    """The faked AI: .reply is what it answers (a dict, sent as JSON); .sent holds each request's content parts."""
    class Fake:
        reply = {'name': 'Lunch', 'confidence': 'medium', 'items': [
            {'name': 'Sandwich', 'kind': 'food', 'portion': '~200 g', 'calories': 450, 'protein': 20, 'carbs': 50, 'fat': 18, 'fibre': 4, 'sugar': 6}]}
        sent = []

        def __call__(self, messages, **kw):
            self.sent.append(messages[0]['content'])
            return json.dumps(self.reply)
    fake = Fake()
    fake.sent = []
    monkeypatch.setattr(food_vision, 'get_chat', lambda: fake)
    return fake


def _texts(content):
    return [p['text'] for p in content if p['type'] == 'text']


def _images(content):
    return [p for p in content if p['type'] == 'image']


# ── A description with no photo ────────────────────────────────────

def test_a_description_alone_is_estimated_with_the_text_prompt_and_no_image(ai):
    out = food_vision.estimate_meal([], 'A pint of Guinness and a bag of salt and vinegar crisps')
    content = ai.sent[0]
    assert _images(content) == []
    text = _texts(content)[0]
    assert text.startswith(food_vision.DESCRIBED_PROMPT) and 'from the person\'s own description' in text
    assert text.endswith('What they had: A pint of Guinness and a bag of salt and vinegar crisps')
    assert out['name'] == 'Lunch' and out['totals']['calories'] == 450


def test_both_prompts_ask_for_the_same_shape_and_sugar_rule():
    for prompt in (food_vision.MEAL_PROMPT, food_vision.DESCRIBED_PROMPT):
        assert '"sugar": number' in prompt and 'TOTAL sugars' in prompt and '"kind"' in prompt


def test_a_photo_with_a_note_uses_the_photo_prompt(ai):
    food_vision.estimate_meal(_png(), 'half the chips left')
    content = ai.sent[0]
    assert len(_images(content)) == 1
    assert _texts(content)[0].startswith(food_vision.MEAL_PROMPT) and _texts(content)[0].endswith('half the chips left')


def test_nothing_at_all_is_refused_before_the_ai_is_asked(ai):
    with pytest.raises(ValueError, match='describe what you had'):
        food_vision.estimate_meal([], '   ')
    assert ai.sent == []


def test_a_description_that_isnt_food_says_so(ai):
    ai.reply = {'name': '', 'items': []}
    with pytest.raises(ValueError, match="did not understand the description"):
        food_vision.estimate_meal([], 'my bike')


# ── The route ──────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'avatars'))
    monkeypatch.setattr(food_cache, '_path', None)     # set once per process otherwise: the photo kept goes beside this test's database
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.commit()
        av = credentials.auth_version()
    c = a.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _estimate(client, photos=(), hint=None):
    data = {'photo': [(io.BytesIO(p), f'{i}.png') for i, p in enumerate(photos)]}
    if hint is not None:
        data['hint'] = hint
    return client.post('/nutrition/api/estimate-meal', data=data, content_type='multipart/form-data')


def test_the_route_takes_a_description_with_no_photo(client, ai):
    r = _estimate(client, hint='Beans on toast')
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d['image_url'] is None and d['totals']['calories'] == 450
    assert _images(ai.sent[0]) == []


def test_the_route_refuses_neither_photo_nor_description(client, ai):
    r = _estimate(client, hint='  ')
    assert r.status_code == 400 and 'describe what you had' in r.get_json()['error']
    assert ai.sent == []


def test_the_route_keeps_a_photo_for_the_entry(client, ai):
    d = _estimate(client, [_png()], 'no sauce').get_json()
    assert d['image_url'] and len(_images(ai.sent[0])) == 1


# ── Drinks ─────────────────────────────────────────────────────────

PINT_AND_CRISPS = {'name': 'Pint and crisps', 'confidence': 'high', 'items': [
    {'name': 'Guinness', 'kind': 'alcohol', 'portion': '1 pint', 'ml': 568, 'abv': 4.2, 'alcohol_units': 99,
     'calories': 210, 'protein': 2, 'carbs': 18, 'fat': 0, 'fibre': 0, 'sugar': 1},
    {'name': 'Salt and vinegar crisps', 'kind': 'food', 'portion': '25 g', 'ml': 25, 'abv': 5,
     'calories': 130, 'protein': 1.5, 'carbs': 13, 'fat': 8, 'fibre': 1, 'sugar': 0.2},
    {'name': 'Water', 'kind': 'water', 'portion': '500 ml', 'calories': 0, 'protein': 0, 'carbs': 0, 'fat': 0, 'fibre': 0, 'sugar': 0},
    {'name': 'Latte', 'kind': 'drink', 'portion': 'regular', 'ml': 350, 'calories': 190, 'protein': 12, 'carbs': 18, 'fat': 7, 'fibre': 0, 'sugar': 17},
]}


def test_a_drinks_units_are_worked_out_from_its_volume_and_strength(ai):
    ai.reply = PINT_AND_CRISPS
    out = food_vision.estimate_meal([], 'a pint of Guinness, crisps, a glass of water and a latte')
    pint, crisps, water, latte = out['items']
    assert (pint['kind'], pint['ml'], pint['abv'], pint['alcohol_units']) == ('alcohol', 568, 4.2, 2.39)     # 568 x 4.2 / 1000, not the 99 it said
    assert (crisps['kind'], crisps['ml'], crisps['abv'], crisps['alcohol_units'], crisps['grams']) == ('food', None, None, None, 25)
    assert water['ml'] == 500 and water['kind'] == 'water'                  # no "ml" given: read from the portion
    assert out['totals']['alcohol_units'] == 2.39
    assert out['totals']['drink_ml'] == 850                                 # the water and the latte; not the beer


def test_a_strength_or_volume_that_cant_be_right_is_dropped(ai):
    ai.reply = {'name': 'x', 'items': [{'name': 'Mystery', 'kind': 'alcohol', 'ml': 568, 'abv': 400, 'calories': 200},
                                        {'name': 'Juice', 'kind': 'nonsense', 'ml': 250, 'calories': 100}]}
    out = food_vision.estimate_meal([], 'something')
    assert out['items'][0]['abv'] is None and out['items'][0]['alcohol_units'] is None
    assert out['items'][1]['kind'] == 'food' and out['items'][1]['ml'] is None     # an unknown kind is food, which has no volume
    assert out['totals']['alcohol_units'] is None and out['totals']['drink_ml'] is None


def test_the_prompts_ask_for_drinks_volume_strength_and_kind():
    for prompt in (food_vision.MEAL_PROMPT, food_vision.DESCRIBED_PROMPT):
        assert '"ml"' in prompt and '"abv"' in prompt and 'a UK pint is 568 ml' in prompt
        assert all(f'"{k}"' in prompt for k in food_vision.ITEM_KINDS)


# ── Logging what it found (/log-batch) ─────────────────────────────

def _log(client, items, **kw):
    return client.post('/nutrition/api/log-batch', json={'date': '2026-12-18', 'items': items, **kw})


def _rows(client, sql, args=()):
    with client.application.app_context():
        return [dict(r) for r in database.get_db().execute(sql, args).fetchall()]


def test_a_drink_logs_its_units_and_its_water(client):
    r = _log(client, [{'name': 'Pint of Guinness', 'calories': 210, 'protein': 2, 'carbs': 18, 'fat': 0, 'alcohol_units': 2.39,
                       'serving_g': 568, 'meal_type': 'dinner', 'source': 'text_ai'}], water_ml=850)
    assert r.status_code == 200 and r.get_json() == {'ok': True, 'id': 1, 'count': 1, 'water_ml': 850}
    [row] = _rows(client, 'SELECT foodName, alcoholUnits, servingG, source, mealType FROM FoodLog')
    assert row == {'foodName': 'Pint of Guinness', 'alcoholUnits': 2.39, 'servingG': 568, 'source': 'text_ai', 'mealType': 'dinner'}
    assert _rows(client, 'SELECT riderId, logDate, ml FROM HydrationLog') == [{'riderId': 1, 'logDate': '2026-12-18', 'ml': 850}]
    day = client.get('/nutrition/api/day/2026-12-18').get_json()
    assert day['alcohol']['today'] == 2.4 and day['alcohol']['week'] == 2.4
    assert day['water_ml'] == 850


def test_water_alone_needs_no_food_row(client):
    assert _log(client, [], water_ml=500).status_code == 200
    assert _rows(client, 'SELECT COUNT(*) n FROM FoodLog') == [{'n': 0}]
    assert _rows(client, 'SELECT ml FROM HydrationLog') == [{'ml': 500}]


def test_items_logged_one_by_one(client):
    items = [{'name': n, 'calories': k, 'protein': 1, 'carbs': 2, 'fat': 3, 'sugar': None, 'meal_type': 'dinner',
              'source': 'photo_ai', 'image_url': 'local:abc.jpg', 'serving_g': g}
             for n, k, g in (('Chicken tikka masala', 560, 350), ('Pilau rice', 420, 250), ('Garlic naan', 380, None))]
    assert _log(client, items).get_json()['count'] == 3
    rows = _rows(client, 'SELECT id, foodName, calories, servingG, source, imageUrl, sugar FROM FoodLog ORDER BY id')
    assert [(r['foodName'], r['calories'], r['servingG']) for r in rows] == [
        ('Chicken tikka masala', 560, 350), ('Pilau rice', 420, 250), ('Garlic naan', 380, None)]
    assert {r['source'] for r in rows} == {'photo_ai'} and {r['imageUrl'] for r in rows} == {'local:abc.jpg'}
    assert rows[0]['sugar'] is None
    client.delete(f'/nutrition/api/log/{rows[1]["id"]}')                  # one of them can go on its own later
    assert [r['foodName'] for r in _rows(client, 'SELECT foodName FROM FoodLog ORDER BY id')] == ['Chicken tikka masala', 'Garlic naan']


def test_the_screenshot_import_still_logs_through_the_batch(client):
    _log(client, [{'name': 'Weetabix x2', 'calories': 136, 'meal_type': 'breakfast', 'est': True},
                  {'name': 'Banana', 'calories': 90, 'source': 'drink'}])          # a source it doesn't take: a screenshot's
    assert [r['source'] for r in _rows(client, 'SELECT source FROM FoodLog ORDER BY id')] == ['screenshot_est', 'screenshot']


@pytest.mark.parametrize('body, error', [
    ({'date': '2026-02-30', 'items': [{'name': 'x', 'calories': 1}]}, 'valid date'),
    ({'date': '2026-12-18', 'items': [{'name': ' ', 'calories': 1}]}, 'needs a name'),
    ({'date': '2026-12-18', 'items': [{'name': 'x', 'calories': -5}]}, 'calories must be'),
    ({'date': '2026-12-18', 'items': [{'name': 'x', 'alcohol_units': 'lots'}]}, 'alcohol_units must be'),
    ({'date': '2026-12-18', 'items': [], 'water_ml': 50000}, 'water_ml'),
    ({'date': '2026-12-18', 'items': []}, 'Nothing to log'),
])
def test_the_batch_refuses_what_it_cant_store(client, body, error):
    r = client.post('/nutrition/api/log-batch', json=body)
    assert r.status_code == 400 and error in r.get_json()['error']
    assert _rows(client, 'SELECT COUNT(*) n FROM FoodLog') == [{'n': 0}] and _rows(client, 'SELECT COUNT(*) n FROM HydrationLog') == [{'n': 0}]


# ── More than one photo ────────────────────────────────────────────

def test_several_photos_go_in_one_request(client, ai):
    d = _estimate(client, [_png('red'), _png('green'), _png('blue')], 'the label says 540 kcal').get_json()
    assert len(ai.sent) == 1
    content = ai.sent[0]
    assert len(_images(content)) == 3 and _texts(content)[0].endswith('the label says 540 kcal')
    assert 'the menu or the receipt' in _texts(content)[0]
    assert d['image_url']                                                   # the first one, kept for the entries


def test_no_more_than_the_limit_are_sent(client, ai):
    _estimate(client, [_png() for _ in range(food_vision.MAX_MEAL_PHOTOS + 2)])
    assert len(_images(ai.sent[0])) == food_vision.MAX_MEAL_PHOTOS == 4
    food_vision.estimate_meal([_png()] * 6)
    assert len(_images(ai.sent[1])) == 4


def test_one_unreadable_photo_is_refused_before_the_ai_is_asked(client, ai):
    r = _estimate(client, [_png(), b'not a picture'])
    assert r.status_code == 400 and 'cannot read' in r.get_json()['error'] and ai.sent == []


def test_the_page_knows_the_limit(client):
    html = client.get('/nutrition/').get_data(as_text=True)
    assert 'data-max-meal-photos="4"' in html and 'id="ffDescribeBtn"' in html and 'id="pmGal" accept="image/*" multiple' in html


# ── Saved for next time ────────────────────────────────────────────

PINT = {'name': 'Pint of Guinness', 'calories': 210, 'protein': 2, 'carbs': 18, 'fat': 0, 'alcohol_units': 2.39, 'serving_g': 568,
        'meal_type': 'dinner', 'source': 'text_ai'}


def test_a_drink_saved_as_a_go_to_brings_its_units_back(client):
    _log(client, [PINT])
    assert client.post('/nutrition/api/favourites', json={'foodName': 'Pint of Guinness', 'calories': 210, 'protein': 2, 'carbs': 18,
                                                          'fat': 0, 'servingG': 568}).status_code == 201
    # what Find a Food → Go-Tos sends (logAbsoluteItem): no units, as a Go-To keeps none; then half of one
    for kcal in (210, 105):
        assert client.post('/nutrition/api/log', json={'date': '2026-12-19', 'name': 'Pint of Guinness', 'calories': kcal, 'protein': 2,
                                                       'carbs': 18, 'fat': 0, 'serving_g': 568, 'source': 'favourite'}).status_code == 200
    assert [r['alcoholUnits'] for r in _rows(client, "SELECT alcoholUnits FROM FoodLog WHERE logDate='2026-12-19' ORDER BY id")] == [2.39, 1.2]
    assert client.get('/nutrition/api/day/2026-12-19').get_json()['alcohol']['today'] == 3.6


def test_units_said_outright_are_kept_and_food_gets_none(client):
    _log(client, [PINT])
    client.post('/nutrition/api/log', json={'date': '2026-12-19', 'name': 'Pint of Guinness', 'calories': 210, 'alcohol_units': 0})   # alcohol-free, say
    client.post('/nutrition/api/log', json={'date': '2026-12-19', 'name': 'Crisps', 'calories': 130})
    assert [r['alcoholUnits'] for r in _rows(client, "SELECT alcoholUnits FROM FoodLog WHERE logDate='2026-12-19' ORDER BY id")] == [0, None]


def test_separate_items_saved_as_a_meal_log_again_with_their_units(client):
    _log(client, [PINT, {**PINT, 'name': 'Crisps', 'calories': 130, 'alcohol_units': None, 'serving_g': 25}])
    r = client.post('/nutrition/api/saved-meals', json={'name': 'Pub', 'items': [
        {'foodName': 'Pint of Guinness', 'calories': 210, 'protein': 2, 'carbs': 18, 'fat': 0, 'servingG': 568},
        {'foodName': 'Crisps', 'calories': 130, 'servingG': 25}]})
    meal = r.get_json()['id']
    assert client.post(f'/nutrition/api/saved-meals/{meal}/log', json={'date': '2026-12-20', 'meal_type': 'dinner', 'scale': 2}).status_code == 200
    assert [(r['foodName'], r['alcoholUnits']) for r in _rows(client, "SELECT foodName, alcoholUnits FROM FoodLog WHERE logDate='2026-12-20' ORDER BY id")] == [
        ('Pint of Guinness', 4.78), ('Crisps', None)]


def test_no_water_counted_is_no_water_row(client):
    assert _log(client, [{'name': 'Toast', 'calories': 150}], water_ml=0).status_code == 200
    assert _rows(client, 'SELECT COUNT(*) n FROM HydrationLog') == [{'n': 0}]
