"""A diary entry keeps totals: its calories, macros and weight are for the whole quantity. The Nutrition page divides them by the quantity
before it multiplies by the quantity again, whether that's above one or half, so adding a recent food with + logs what it was, and Update on
an entry nobody changed changes nothing. The page's own quickAddFf, openFoodDetail and fdSaveEntry are cut out of static/js/nutrition.js and
run in Node, with stand-ins for the page around them, and what they would post is read back."""
import json
import subprocess

import pytest

from tests.test_goto_quantity import NODE, ROOT, _function
from tests.test_salt_satfat import app, client  # noqa: F401 (fixtures)

needs_node = pytest.mark.skipif(not NODE, reason='no node to run the page script with')

_RUNNER = r"""
const { how, item } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const boxes = {}, posted = [];
const box = () => ({ value: '', textContent: '', innerHTML: '', style: {}, classList: { add() {}, remove() {} }, closest: () => box() });
const document = { getElementById: id => boxes[id] ||= box() };
let fdBaseG = null, fdContext = null, fdEditing = false, ffPickMode = null, currentMealType = 'lunch';
const escHtml = String, qualityEmoji = String, tagBadgeClass = String, mealTypeOptions = () => '';
const buildFdMoreMenu = () => {}, updateFdMacros = () => {}, fdUpdateWeightHint = () => {}, postLog = async body => { posted.push(body); };
%s
(async () => {
  if (how === 'quick') quickAddFf(item, 'recent');
  else { openFoodDetail(item, { mode: 'absolute', target: 'editlog', entryId: 7, sourceKind: 'log' }); await fdSaveEntry(); }
  process.stdout.write(JSON.stringify(posted));
})();
"""


def _posted(how, item):
    text = (ROOT / 'static/js/nutrition.js').read_text(encoding='utf-8')
    names = ['quickAddFf', 'logPer100Item', 'logAbsoluteItem', 'perServing', 'openFoodDetail', 'fdGrams', 'fdComputeTotals', 'fdSaveEntry']
    code = '\n'.join(('async ' if f'async function {n}(' in text else '') + _function(text, n) for n in names)
    out = subprocess.run([NODE, '-e', _RUNNER % code], input=json.dumps({'how': how, 'item': item}), capture_output=True, text=True, encoding='utf-8', check=True)
    body, = json.loads(out.stdout)
    return body


@needs_node
@pytest.mark.parametrize('how', ['quick', 'update'])
@pytest.mark.parametrize('quantity', [0.5, 1, 2])
@pytest.mark.parametrize('grams', [100, None])
def test_an_entry_of_any_quantity_is_logged_again_as_it_was(how, quantity, grams):
    entry = {'id': 7, 'foodName': 'Toast', 'calories': 200, 'protein': 8, 'carbs': 36, 'fat': 2, 'servingG': grams, 'quantity': quantity, 'mealType': 'lunch'}
    body = _posted(how, entry)
    assert (body['calories'], body['protein'], body['carbs'], body['fat']) == pytest.approx((200, 8, 36, 2))
    assert (body['serving_g'], body['quantity']) == (grams, quantity)


@needs_node
@pytest.mark.parametrize('grams, quantity', [(100, 3), (37.5, 1), (0.4, 1)])
def test_update_keeps_a_weight_that_isnt_whole_grams(grams, quantity):
    """The card shows a serving to 0.1 g, and works with the weight itself until another is typed."""
    entry = {'id': 7, 'foodName': 'Biscuits', 'calories': 480, 'protein': 6, 'carbs': 60, 'fat': 24, 'servingG': grams, 'quantity': quantity}
    body = _posted('update', entry)
    assert (body['calories'], body['fat'], body['serving_g']) == pytest.approx((480, 24, grams))


@pytest.mark.parametrize('quantity', [0.5, 1, 2])
def test_what_is_filled_in_for_an_entry_is_for_its_weight_once(client, quantity):
    """Fibre, saturated fat, salt and the labels are worked out from the entry's weight, which is the whole quantity's already."""
    client.post('/nutrition/api/my-foods', json={'name': 'Muesli', 'kcal_per_100g': 380, 'protein_per_100g': 10, 'fat_per_100g': 20})
    r = client.post('/nutrition/api/log', json={'date': '2026-12-10', 'name': 'Muesli', 'calories': 380, 'protein': 10, 'carbs': 60, 'fat': 20,
                                                'serving_g': 100, 'quantity': quantity})
    assert r.status_code == 200
    food, = client.get('/nutrition/api/my-foods').get_json()             # its fibre, saturated fat and salt are found out later
    client.put(f"/nutrition/api/my-foods/{food['id']}", json={'name': 'Muesli', 'kcal_per_100g': 380, 'protein_per_100g': 10, 'fat_per_100g': 20,
                                                               'fibre_per_100g': 8, 'sat_fat_per_100g': 3, 'salt_per_100g': 0.5})
    entry, = client.get('/nutrition/api/day/2026-12-10').get_json()['entries']
    assert (entry['fibre'], entry['satFat'], entry['salt']) == (8, 3, 0.5)
    from services.food_quality import nutrient_tags
    assert entry['tags'] == nutrient_tags(kcal_per_100g=380, protein_per_100g=10, fat_per_100g=20)
