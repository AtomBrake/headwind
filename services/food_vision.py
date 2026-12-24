"""Extract food-diary entries from screenshots of another nutrition app, via the configured AI provider."""
import base64
import io
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from PIL import Image

from services import limits
from services.ai import get_chat, missing_key_message

MEAL_KEYS = ['breakfast', 'lunch', 'dinner', 'snacks', 'ride_fuel', 'recovery']
MAX_EDGE = 1600  # px — plenty for reading diary text, keeps token cost down

PROMPT = """This is a screenshot (one scroll position) of a food diary from a nutrition-tracking app. Extract every logged food item.

Return ONLY a JSON object of this shape:
{
  "items": [
    {"name": "Food name (include brand/quantity text if shown, e.g. 'Weetabix x2')",
     "meal_type": "breakfast|lunch|dinner|snacks|uncategorised",
     "calories": number, "protein": number|null, "carbs": number|null, "fat": number|null}
  ],
  "day_totals": {"calories": number|null, "protein": number|null, "carbs": number|null, "fat": number|null}
}

Rules:
- Calories/macros per item are the TOTAL for the amount eaten as shown, not per 100g.
- Only use numbers visible in the screenshot; use null for macros that aren't shown. Never invent values.
- If only meal-level totals are shown (no individual items), return one item per meal named e.g. 'Breakfast (imported total)'.
- meal_type: use the meal heading the item sits under; 'uncategorised' if unclear.
- day_totals: the daily total shown on screen, or null if none is visible.
- Ignore any row that is cut off by the top or bottom edge of the screen so its name or numbers aren't fully readable.
- List items in the exact top-to-bottom order they appear. Do not merge or drop repeated items — if the same food appears twice on screen, list it twice."""


def _prepare(raw):
    img = Image.open(io.BytesIO(raw))
    img = img.convert('RGB')
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=85)
    return {'type': 'image', 'media_type': 'image/jpeg', 'data': base64.b64encode(buf.getvalue()).decode()}


def _num(v, places=1):
    try:
        return None if v is None else round(float(v), places)
    except (TypeError, ValueError):
        return None


def _read_one(chat, raw):
    content = [{'type': 'text', 'text': PROMPT}, _prepare(raw)]
    data = json.loads(chat([{'role': 'user', 'content': content}], json=True, temperature=0))
    items = []
    for it in data.get('items') or []:
        name = str(it.get('name') or '').strip()
        kcal = _num(it.get('calories'))
        if not name or kcal is None:
            continue
        meal = it.get('meal_type') if it.get('meal_type') in MEAL_KEYS else 'uncategorised'
        items.append({'name': name[:120], 'meal_type': meal, 'calories': kcal,
                      'protein': _num(it.get('protein')), 'carbs': _num(it.get('carbs')),
                      'fat': _num(it.get('fat'))})
    totals = data.get('day_totals') or {}
    return items, {k: _num(totals.get(k)) for k in ('calories', 'protein', 'carbs', 'fat')}


def _key(it):
    return (it['name'].lower(), round(it['calories']))


def merge_scrolls(pages):
    """Join per-screenshot item lists from consecutive scroll positions.

    Adjacent screenshots overlap, so the tail of page N repeats at the head of page N+1. Drop the
    longest run where the end of what we have so far equals the start of the next page. Repeats that
    are NOT part of such an overlap (two bananas in one day) survive. Returns (items, dropped_count).
    """
    merged, dropped = [], 0
    for page in pages:
        overlap = 0
        for n in range(min(len(merged), len(page)), 0, -1):
            if [_key(i) for i in merged[-n:]] == [_key(i) for i in page[:n]]:
                overlap = n
                break
        dropped += overlap
        fresh = [dict(i) for i in page[overlap:]]
        # A meal heading that scrolled off the top leaves the first rows 'uncategorised' — inherit the
        # meal we were in at the end of the previous page.
        if merged and fresh:
            carry = merged[-1]['meal_type']
            for i in fresh:
                if i['meal_type'] != 'uncategorised':
                    break
                i['meal_type'] = carry
        merged.extend(fresh)
    return merged, dropped


def extract_foods(images, progress=None):
    """images: raw image bytes in scroll order (top of diary first). Returns
    {'items': [...], 'day_totals': {...}, 'overlap_dropped': n}. Raises ValueError with a user-facing message."""
    chat = get_chat()
    if chat is None:
        raise ValueError(missing_key_message('to read screenshots'))
    for raw in images:
        try:
            _prepare(raw)
        except Exception as e:
            raise ValueError('One of the files is too large. The maximum is 50 megapixels.' if limits.image_too_large(e) else ('Headwind cannot read one '
                                                                                                                      'of the files as an image.'))

    results = [None] * len(images)
    try:
        with ThreadPoolExecutor(max_workers=min(4, len(images))) as pool:
            futures = {pool.submit(_read_one, chat, raw): i for i, raw in enumerate(images)}
            for done, fut in enumerate(as_completed(futures), 1):
                results[futures[fut]] = fut.result()  # slot by index so scroll order is preserved
                if progress:
                    progress('read', done, len(images))
    except (ValueError, TypeError):
        raise ValueError('Headwind could not read the reply from the AI. Try again.')

    items, dropped = merge_scrolls([r[0] for r in results])
    cals = [r[1]['calories'] for r in results if r[1].get('calories') is not None]
    totals = {'calories': max(cals) if cals else None}
    for k in ('protein', 'carbs', 'fat'):
        vals = [r[1][k] for r in results if r[1].get(k) is not None]
        totals[k] = max(vals) if vals else None
    return {'items': items, 'day_totals': totals, 'overlap_dropped': dropped}


def _estimate_shapes(items):
    """Ask the AI for a rough protein/carbs/fat guess per item from its name and calories.
    Only the *proportions* between items are used, so the guesses need not be accurate."""
    chat = get_chat()
    if chat is None or not items:
        return {}
    listing = '\n'.join(f'{i}. {it["name"]} — {it["calories"]:.0f} kcal' for i, it in enumerate(items))
    prompt = ('Estimate protein, carbs and fat (grams) for each of these logged foods/recipes, so that '
              '4*protein + 4*carbs + 9*fat is roughly its calories. Return ONLY JSON: '
              '{"items": [{"i": 0, "protein": n, "carbs": n, "fat": n}, ...]}\n\n' + listing)
    try:
        rows = json.loads(chat([{'role': 'user', 'content': prompt}], json=True, temperature=0)).get('items') or []
        return {int(r['i']): (_num(r.get('protein')) or 0, _num(r.get('carbs')) or 0, _num(r.get('fat')) or 0)
                for r in rows}
    except Exception:
        return {}


def fill_from_day_totals(result):
    """For items that still have no macros (recipes, unmatched foods): the app's day total minus what the
    matched items account for is exactly what the unmatched items add up to. Split that between them using
    AI-guessed proportions (falling back to calories). Exact when there is only one unmatched item."""
    items, totals = result['items'], result.get('day_totals') or {}
    keys = ('protein', 'carbs', 'fat')
    if any(totals.get(k) is None for k in keys):
        return
    unmatched = [it for it in items if all(it.get(k) is None for k in keys)]
    if not unmatched:
        return
    residual = {k: max(0.0, totals[k] - sum(it.get(k) or 0 for it in items if it not in unmatched)) for k in keys}
    if len(unmatched) == 1:
        shares = {0: {k: 1.0 for k in keys}}
    else:
        guess = _estimate_shapes(unmatched)
        shares = {}
        for j, k in enumerate(keys):
            weights = [guess.get(i, (0, 0, 0))[j] for i in range(len(unmatched))]
            if sum(weights) <= 0:
                weights = [it['calories'] for it in unmatched]
            tot = sum(weights)
            for i, w in enumerate(weights):
                shares.setdefault(i, {})[k] = w / tot
    for i, it in enumerate(unmatched):
        for k in keys:
            it[k] = round(residual[k] * shares[i][k], 1)
        it['lookup'] = {'confidence': 'estimate', 'source': 'day-total',
                        'match': 'exact — the only item without a match' if len(unmatched) == 1
                                 else 'estimated from the day total'}


RECIPE_PROMPT = """This is a screenshot from a nutrition-tracking app showing one or more of the user's own recipes
(a recipe page or a list of recipes). Extract every recipe whose name AND calories are visible.

Return ONLY JSON: {"recipes": [{"name": "Recipe name", "calories": number,
  "protein": number|null, "carbs": number|null, "fat": number|null}]}

Rules:
- Use one consistent basis per recipe: calories, protein, carbs and fat must all describe the same amount
  (prefer per serving if shown, otherwise the whole recipe as shown).
- Only use numbers visible on screen; null for anything not shown. Never invent values.
- Ignore rows cut off by the screen edge. List each recipe once."""


def _read_recipes(chat, raw):
    content = [{'type': 'text', 'text': RECIPE_PROMPT}, _prepare(raw)]
    out = []
    for r in json.loads(chat([{'role': 'user', 'content': content}], json=True, temperature=0)).get('recipes') or []:
        name, kcal = str(r.get('name') or '').strip(), _num(r.get('calories'))
        if name and kcal:
            out.append({'name': name[:120], 'calories': kcal, 'protein': _num(r.get('protein')),
                        'carbs': _num(r.get('carbs')), 'fat': _num(r.get('fat'))})
    return out


def extract_recipes(images, progress=None):
    """Recipe screenshots (any order — recipes are independent). Duplicates across screenshots collapse to
    the most complete copy. Returns {'recipes': [...]}."""
    from services.food_lookup import name_key
    chat = get_chat()
    if chat is None:
        raise ValueError(missing_key_message('to read screenshots'))
    for raw in images:
        try:
            _prepare(raw)
        except Exception as e:
            raise ValueError('One of the files is too large. The maximum is 50 megapixels.' if limits.image_too_large(e) else ('Headwind cannot read one '
                                                                                                                      'of the files as an image.'))
    found = {}
    try:
        with ThreadPoolExecutor(max_workers=min(4, len(images))) as pool:
            futures = [pool.submit(_read_recipes, chat, raw) for raw in images]
            for done, fut in enumerate(futures, 1):
                for r in fut.result():
                    key = name_key(r['name'])
                    filled = sum(r[k] is not None for k in ('protein', 'carbs', 'fat'))
                    if key not in found or filled > found[key][0]:
                        found[key] = (filled, r)
                if progress:
                    progress('read', done, len(images))
    except (ValueError, TypeError):
        raise ValueError('Headwind could not read the reply from the AI. Try again.')
    return {'recipes': [v[1] for v in found.values()]}


# ── A meal from photos, a description, or both → estimate ────────────────────

MAX_MEAL_PHOTOS = 4                 # the plate, its packet or label, the menu, the receipt
ITEM_KINDS = ('food', 'alcohol', 'water', 'drink')

_MEAL_SHAPE = """Return ONLY JSON of this shape:
{
  "name": "short name the person would type, e.g. 'Chicken tikka masala with pilau rice'",
  "items": [{"name": "component", "kind": "food" | "alcohol" | "water" | "drink", "portion": "~150 g", "ml": number | null, "abv": number | null,
             "calories": number, "protein": number, "carbs": number, "fat": number, "fibre": number, "sugar": number,
             "saturated_fat": number, "salt": number}],
  "confidence": "low" | "medium" | "high",
  "assumptions": "one or two short sentences: the portion size you assumed and any hidden oil, butter or sauce you allowed for",
  "calories_low": number,
  "calories_high": number
}"""

_MEAL_RULES = """- Restaurant and takeaway food usually carries more oil, butter and sugar than home cooking, and portions are often larger; allow for that.
- Macros are in grams, calories in kcal, for the amount eaten (not per 100 g). Be realistic; make the numbers consistent (kcal about 4 x protein + 4 x carbs + 9 x fat + 7 x grams of alcohol).
- "sugar" is TOTAL sugars in grams (natural and added together, as a UK food label gives "of which sugars"), not added sugar alone.
- "saturated_fat" is grams of saturated fat (the label's "of which saturates"), part of "fat". "salt" is grams of salt, not sodium (salt is 2.5 x sodium); restaurant, takeaway and processed food is often salty, so allow for salt in sauces, stock, cheese, cured meat and bread.
- Every drink is an item of its own, with "ml" its volume in millilitres (a UK pint is 568 ml; a can 330 or 440 ml; a small, medium or large glass of wine 125, 175 or 250 ml; a single spirit 25 ml). "kind" is "alcohol" for beer, cider, wine, spirits and cocktails, with "abv" the % alcohol by volume of the drink as served (the brand's own strength when you know it, else a typical one); "water" for plain water; "drink" for any other drink without alcohol (tea, coffee, squash, juice, milk, soft and sports drinks). "kind" is "food" for everything else, with "ml" and "abv" null.
- calories_low and calories_high are a plausible range for the whole meal.
- Always give your best estimate, even when unsure — say so through "confidence" and "assumptions". Do not refuse."""

MEAL_PROMPT = f"""You estimate the nutrition of a meal or a drink from photos of it, for a UK person logging what they ate or drank (often at a restaurant, cafe, pub or takeaway).

{_MEAL_SHAPE}

Rules:
- The photos all show the same meal: the plate or glass, and perhaps its packaging or label, the menu or the receipt. When a label, menu or receipt gives a figure (kcal, a weight, a volume, a strength), use it rather than a guess, and don't count a food twice because it is in two photos.
- List each visible component as its own item (the curry, the rice, the naan, chips, dressing, a drink).
- Estimate the amount actually on the plate or in the glass. Use anything in the photo for scale (cutlery, plate, hand, packaging).
{_MEAL_RULES}
- If the photos contain no food or drink, return "items": [] and "name": ""."""

DESCRIBED_PROMPT = f"""You estimate the nutrition of a meal or a drink from the person's own description of it, for a UK person logging what they ate or drank (often at a restaurant, cafe, pub or takeaway).

{_MEAL_SHAPE}

Rules:
- List each food and drink in the description as its own item ("a pint of Guinness and a bag of salt and vinegar crisps" is two items).
- Take amounts from the description. Where it gives none, assume a typical UK portion of that food or drink (a standard bag of crisps, a medium glass of wine) and say so in "assumptions".
{_MEAL_RULES}
- If the description is not of something eaten or drunk, return "items": [] and "name": ""."""


def _grams(portion):
    """A portion's weight or volume ('~150 g', '568 ml'), or None: a drink's ml count as grams, as elsewhere for drinks."""
    m = re.search(r'(\d+(?:\.\d+)?)\s*(?:g|ml)\b', portion or '', re.IGNORECASE)
    return float(m.group(1)) if m else None


def _meal_item(it):
    """One item of the AI's reply, checked: None without calories. Units are worked out here (UK: 10 ml of pure alcohol each), not taken from
    the model; a drink's volume falls back to its portion's."""
    kcal = _num(it.get('calories'))
    if kcal is None:
        return None
    kind = it.get('kind') if it.get('kind') in ITEM_KINDS else 'food'
    portion = str(it.get('portion') or '')[:40]
    ml = _num(it.get('ml')) if kind != 'food' else None
    if kind != 'food' and not ml and re.search(r'\bml\b', portion, re.IGNORECASE):
        ml = _grams(portion)
    abv = _num(it.get('abv')) if kind == 'alcohol' else None
    if abv is not None and not 0 < abv <= 80:
        abv = None
    if ml is not None and not 0 < ml <= 5000:
        ml = None
    return {'name': str(it.get('name') or '')[:80], 'kind': kind, 'portion': portion, 'calories': kcal,
            'protein': _num(it.get('protein')) or 0, 'carbs': _num(it.get('carbs')) or 0,
            'fat': _num(it.get('fat')) or 0, 'fibre': _num(it.get('fibre')) or 0,
            'sugar': _num(it.get('sugar')),                 # None when not given: unknown, not none
            'sat_fat': _num(it.get('saturated_fat')), 'salt': _num(it.get('salt'), 2),       # the same; salt is a few grams at most
            'ml': ml, 'abv': abv, 'grams': ml if ml else _grams(portion),
            'alcohol_units': round(ml * abv / 1000, 2) if ml and abv else None}


def estimate_meal(images=(), hint=None):
    """AI estimate of a meal from up to MAX_MEAL_PHOTOS photos (raw bytes; one may be passed bare) and a note, or from the note alone, which
    is then the description of what was eaten or drunk. Returns {name, items[], totals{}, confidence, assumptions, calories_low/high}.
    Totals are summed from the items here rather than trusted from the model; they include alcohol_units and drink_ml, the ml of the
    drinks without alcohol (water among them) that could count towards the day's water."""
    if isinstance(images, (bytes, bytearray)):
        images = [images]
    images = list(images or [])[:MAX_MEAL_PHOTOS]
    hint = (hint or '').strip()
    if not images and not hint:
        raise ValueError('Take a photo, or describe what you had.')
    chat = get_chat()
    if chat is None:
        raise ValueError(missing_key_message('to estimate meals'))
    parts = []
    for raw in images:
        try:
            parts.append(_prepare(raw))
        except Exception as e:
            raise ValueError('That picture is too large. The maximum is 50 megapixels.' if limits.image_too_large(e) else ('Headwind cannot read that '
                                                                                                                  'file as an image.'))
    if images:
        text = MEAL_PROMPT + (f"\n\nThe person adds this note about the meal: {hint[:600]}" if hint else '')
    else:
        text = DESCRIBED_PROMPT + f"\n\nWhat they had: {hint[:600]}"
    reply = chat([{'role': 'user', 'content': [{'type': 'text', 'text': text}, *parts]}], json=True, temperature=0.2)
    try:
        d = json.loads(reply)
    except (ValueError, TypeError):
        raise ValueError('Headwind could not read the reply from the AI. Try again.')

    items = [i for i in (_meal_item(it) for it in d.get('items') or [] if isinstance(it, dict)) if i]
    if not items:
        raise ValueError('The AI did not find food or drink in that photo. Take a photo that is nearer and brighter.' if images else
                         'The AI did not understand the description. Describe what you ate or drank, and the approximate quantity.')
    totals = {k: round(sum(i[k] for i in items), 1) for k in ('calories', 'protein', 'carbs', 'fat', 'fibre')}
    for k, dp in (('sugar', 1), ('sat_fat', 1), ('salt', 2)):
        given = [i[k] for i in items if i[k] is not None]
        totals[k] = round(sum(given), dp) if given else None   # an item with no figure counts as none; no figure at all stays unknown
    units = [i['alcohol_units'] for i in items if i['alcohol_units']]
    totals['alcohol_units'] = round(sum(units), 2) if units else None
    totals['drink_ml'] = round(sum(i['ml'] or 0 for i in items if i['kind'] in ('water', 'drink'))) or None
    lo, hi = _num(d.get('calories_low')), _num(d.get('calories_high'))
    if not lo or not hi or lo > hi or not (lo * 0.5 <= totals['calories'] <= hi * 1.5):
        lo, hi = round(totals['calories'] * 0.8), round(totals['calories'] * 1.25)
    return {'name': str(d.get('name') or 'Meal').strip()[:120] or 'Meal', 'items': items, 'totals': totals,
            'confidence': d.get('confidence') if d.get('confidence') in ('low', 'medium', 'high') else 'medium',
            'assumptions': str(d.get('assumptions') or '')[:300], 'calories_low': lo, 'calories_high': hi}
