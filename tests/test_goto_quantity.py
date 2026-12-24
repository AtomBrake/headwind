"""A Go-To saved from the food card with a quantity above one keeps the weight of the whole amount, not one serving's, beside the
figures for the whole amount: saving 2 × 50 g of a 400 kcal/100 g food stores 400 kcal against 100 g, not against 50 g. The card's own
fdComputeTotals and fdGoToBody are cut out of static/js/nutrition.js and run in Node, and what they build is posted to the API."""
import json
import pathlib
import shutil
import subprocess

import pytest

from tests.test_salt_satfat import _rows, app, client  # noqa: F401 (fixtures)

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='no node to run the page script with')


def _function(text, name):
    start = text.index(f'function {name}(')
    depth, i = 0, text.index('{', start)
    while True:
        depth += {'{': 1, '}': -1}.get(text[i], 0)
        if depth == 0:
            return text[start:i + 1]
        i += 1


_RUNNER = r"""
const { item, mode, g, qty } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const boxes = { fdServingG: { value: String(g) }, fdServingQty: { value: String(qty) }, fdAbvRow: { style: { display: 'none' } }, fdAbv: { value: '' } };
const document = { getElementById: id => boxes[id] };
let fdBaseG = null, fdContext = { mode, item };
%s
process.stdout.write(JSON.stringify(fdGoToBody(item, fdComputeTotals())));
"""


def _go_to_body(item, mode, g, qty):
    text = (ROOT / 'static/js/nutrition.js').read_text(encoding='utf-8')
    script = _RUNNER % '\n'.join(_function(text, n) for n in ('fdGrams', 'fdComputeTotals', 'fdGoToBody'))
    out = subprocess.run([NODE, '-e', script], input=json.dumps({'item': item, 'mode': mode, 'g': g, 'qty': qty}),
                         capture_output=True, text=True, encoding='utf-8', check=True)
    return json.loads(out.stdout)


PER_100 = {'name': 'Granola', 'barcode': '5000000000001', 'kcal_per_100g': 400, 'protein_per_100g': 10, 'carbs_per_100g': 60,
           'fat_per_100g': 12, 'sat_fat_per_100g': 5, 'salt_per_100g': 1.2}
ABSOLUTE = {'foodName': 'Flapjack', 'calories': 250, 'protein': 4, 'carbs': 30, 'fat': 12, 'satFat': 3, 'salt': 0.5, 'servingG': 50}


def test_a_per_100g_food_saved_two_servings_keeps_the_weight_of_both():
    body = _go_to_body(PER_100, 'per100', 50, 2)
    assert body['servingG'] == 100
    assert body['calories'] == pytest.approx(400)
    assert body['satFat'] == pytest.approx(5)
    assert body['salt'] == pytest.approx(1.2)


def test_a_logged_food_saved_two_servings_keeps_the_weight_of_both():
    body = _go_to_body(ABSOLUTE, 'absolute', 50, 2)
    assert body['servingG'] == 100
    assert body['calories'] == pytest.approx(500)
    assert body['satFat'] == pytest.approx(6)
    assert body['salt'] == pytest.approx(1.0)


def test_one_serving_is_saved_as_it_always_was():
    body = _go_to_body(PER_100, 'per100', 50, 1)
    assert body['servingG'] == 50
    assert body['calories'] == pytest.approx(200)


def test_the_saved_go_to_has_the_foods_own_density(app, client):
    r = client.post('/nutrition/api/favourites', json=_go_to_body(PER_100, 'per100', 50, 2))
    assert r.status_code == 201
    row, = _rows(app, 'SELECT * FROM FoodFavourite')
    assert row['servingG'] == 100
    for column, per_100 in (('calories', 400), ('protein', 10), ('carbs', 60), ('fat', 12), ('satFat', 5), ('salt', 1.2)):
        assert row[column] * 100 / row['servingG'] == pytest.approx(per_100), column
