import logging
import os
import sqlite3
import re
import shutil
import tempfile
import time
import uuid
from datetime import date, timedelta
from urllib.parse import urlparse

import requests
from flask import Blueprint, Response, abort, jsonify, redirect, request, render_template
from database import get_db, query_db
from services import limits, whose
from services.food_lookup import name_key
from services.food_quality import nutri_score_label, nutrient_tags
from services.weight_trend import (
    KG_MILESTONE_STEP,
    KG_PER_STONE,
    MAX_SANE_KG,
    MIN_SANE_KG,
    compute_trend,
    is_scale_reading,
    parse_backfill_rows,
    stone_lb_to_kg,
    weight_milestones,
)

log = logging.getLogger(__name__)

OFF_IMAGE_HOSTS = ('openfoodfacts.org', 'openfoodfacts.net')

bp = Blueprint('nutrition', __name__, url_prefix='/nutrition')

WEIGHT_PERIOD_DAYS = {'W': 7, 'M': 30, '3M': 90, '6M': 182, 'Y': 365}

MEALS = {'breakfast': 'Breakfast', 'lunch': 'Lunch', 'dinner': 'Tea / Dinner', 'snacks': 'Snacks', 'ride_fuel': 'Ride Fuel',
         'recovery': 'Recovery'}      # in the diary's order, as MEALS in static/js/nutrition.js has them; the apps get them from /api/v1/today
MEAL_KEYS = list(MEALS)

SAT_FAT_LIMIT_G = 20        # the UK reference intakes for an adult's day: no more than 20 g saturated fat and 6 g salt
SALT_LIMIT_G = 6


def _parse_serving_g(s):
    if not s:
        return None
    m = re.search(r'(\d+(?:\.\d+)?)\s*g', s, re.IGNORECASE)
    return float(m.group(1)) if m else None


def _get_goals():
    row = query_db('''
        SELECT nutritionCalGoal, nutritionProteinGoal, nutritionCarbGoal,
               nutritionFatGoal, nutritionWaterGoalMl, nutritionBmrKcal, nutritionSugarGoal, nutritionAlcoholWeekGoal,
               nutritionSatFatGoal, nutritionSaltGoal
        FROM Settings WHERE id=1
    ''', one=True)
    if not row:
        return {}
    return {
        'cal':     row['nutritionCalGoal'],
        'protein': row['nutritionProteinGoal'],
        'carbs':   row['nutritionCarbGoal'],
        'fat':     row['nutritionFatGoal'],
        'fibre':   30,                                     # UK recommendation
        'alcohol_week': row['nutritionAlcoholWeekGoal'] or 14,          # UK guideline: no more than 14 units a week, spread over 3+ days
        'sugar':   row['nutritionSugarGoal'] or 50,         # a REFERENCE for TOTAL sugars (not free/added sugars): 50 g unless you set your own
        'sugar_basis': 'total',                            # FoodLog.sugar is total sugars. Open Food Facts' added-sugars is unreliable, so free/added sugar is not tracked (see CHANGELOG 0.5.1)
        'sat_fat': row['nutritionSatFatGoal'] or SAT_FAT_LIMIT_G,   # limits, not targets: UK reference intakes unless you set your own
        'salt':    row['nutritionSaltGoal'] or SALT_LIMIT_G,
        'water':   row['nutritionWaterGoalMl'],
        'bmr':     row['nutritionBmrKcal'],
    }


def _apply_override(product):
    barcode = product.get('barcode')
    if not barcode:
        return product
    ov = query_db('SELECT * FROM FoodOverride WHERE barcode=?', [barcode], one=True)
    if not ov:
        from services import shared_foods
        shared = shared_foods.by_barcode(barcode)      # a friend's corrected version — only when I have not edited it myself
        return shared_foods.overlay(product, shared) if shared else product
    return {
        **product,
        'name':             ov['name'],
        'brand':            ov['brand'] or product.get('brand', ''),
        'kcal_per_100g':    ov['kcal100g'],
        'protein_per_100g': ov['protein100g'],
        'carbs_per_100g':   ov['carbs100g'],
        'fat_per_100g':     ov['fat100g'],
        'fibre_per_100g':   ov['fibre100g'] if ov['fibre100g'] is not None else product.get('fibre_per_100g'),
        'sat_fat_per_100g': ov['satFat100g'] if ov['satFat100g'] is not None else product.get('sat_fat_per_100g'),
        'salt_per_100g':    ov['salt100g'] if ov['salt100g'] is not None else product.get('salt_per_100g'),
        'serving_g':        ov['servingG'] or product.get('serving_g'),
        'image_url':        ov['imageUrl'] or product.get('image_url'),
        'nutri_score_grade': ov['nutriScoreGrade'] or product.get('nutri_score_grade'),
        '_overridden':      True,
    }


def _with_quality(product, sugars_per_100g=None):
    """Adds nutri_score_label + nutrient_tags to a product dict, using either
    an explicit sugars value (fresh from OFF) or the one already on it."""
    product['verified'] = bool(product.get('_overridden')) or bool(product.get('_custom'))
    product['nutri_score_label'] = nutri_score_label(product.get('nutri_score_grade'))
    product['tags'] = nutrient_tags(
        kcal_per_100g=product.get('kcal_per_100g'),
        protein_per_100g=product.get('protein_per_100g'),
        fat_per_100g=product.get('fat_per_100g'),
        fibre_per_100g=product.get('fibre_per_100g'),
        sugars_per_100g=sugars_per_100g if sugars_per_100g is not None else product.get('_sugars_per_100g'),
        sat_fat_per_100g=product.get('sat_fat_per_100g'),
        salt_per_100g=product.get('salt_per_100g'),
    )
    from services import alcohol as _alc
    is_drink, guess = _alc.recognise(product.get('name'), product.get('brand'))
    if product.get('abv') is None and product.get('barcode'):                # a strength remembered from an earlier log of this drink
        known = query_db('SELECT abv FROM FoodCache WHERE key=? AND abv IS NOT NULL', [str(product['barcode'])], one=True)
        if known:
            product['abv'] = known['abv']
    if product.get('abv') is not None or is_drink or product.get('_alcoholic_cat'):
        product['alcoholic'] = True                         # the food card shows a strength field
        if product.get('abv') is None and guess is not None:
            product['abv_guess'] = guess
    product.pop('_alcoholic_cat', None)
    sg = sugars_per_100g if sugars_per_100g is not None else product.get('_sugars_per_100g')
    product.pop('_sugars_per_100g', None)
    if sg is not None:
        product['sugars_per_100g'] = sg               # the page scales this by the portion, like fibre
    return product


def _goal_weight_settings():
    r = query_db('SELECT goalWeightKg FROM Settings WHERE id=1', one=True)
    return {'goalWeightKg': r['goalWeightKg'] if r else None}


def _weight_settings():
    row = query_db(
        'SELECT nutritionWeightUnit, nutritionWeightEmaAlpha, dietStartDate, weightMilestoneLines FROM Settings WHERE id=1',
        one=True,
    )
    return {
        'unit':          (row['nutritionWeightUnit'] if row else None) or 'stlb',
        'emaAlpha':      (row['nutritionWeightEmaAlpha'] if row else None) or 0.1,
        'dietStartDate': row['dietStartDate'] if row else None,
        'milestoneLines': bool(row['weightMilestoneLines']) if row and row['weightMilestoneLines'] is not None else True,
        **_goal_weight_settings(),
    }


def _all_weight_entries(rider_id):
    rows = query_db(
        'SELECT logDate, weightKg FROM WeightLog WHERE riderId=? ORDER BY logDate ASC',
        [rider_id],
    )
    entries = []
    for r in rows:
        try:
            entries.append((date.fromisoformat(r['logDate']), r['weightKg']))
        except ValueError:
            continue
    return entries


def _weight_snapshot(rider_id, date_str):
    """Raw + trend weight for one day, for the day view."""
    settings = _weight_settings()
    entries = _all_weight_entries(rider_id)
    if not entries:
        return {'raw': None, 'trend': None, 'unit': settings['unit']}
    d = date.fromisoformat(date_str)
    src = query_db('SELECT source, sourceDetail FROM WeightLog WHERE riderId=? AND logDate=?', [rider_id, date_str], one=True)
    fat = query_db("SELECT value FROM BodyMetric WHERE riderId=? AND metric='body_fat' AND logDate<=? ORDER BY logDate DESC LIMIT 1",
                   [rider_id, date_str], one=True)
    trend_map = compute_trend(entries, alpha=settings['emaAlpha'], end_date=d)
    raw = dict(entries).get(d)
    trend = trend_map.get(d)
    return {
        'raw':   round(raw, 2) if raw is not None else None,
        'trend': round(trend, 2) if trend is not None else None,
        'unit':  settings['unit'],
        'source': src['source'] if src else None,
        'scale':  bool(src) and is_scale_reading(src['source'], src['sourceDetail']),
        'bodyFat': round(fat['value'], 1) if fat else None,
    }


def _mqtt_nutrition():
    try:
        from services.mqtt import push_later
        push_later(nutrition_only=True)
    except Exception:
        log.warning('Home Assistant nutrition update failed', exc_info=True)


# ── Manual steps ─────────────────────────────────────────────────────
# For anyone without a Garmin (or whose phone/watch isn't feeding Headwind): log a day's steps by hand. Stored as BodyMetric
# 'steps_manual', which is the count for its day whichever source is chosen (services/steps.py).

_STEP_LABELS = (('steps_manual', 'Manual'), ('steps_phone', 'Phone'), ('steps_watch', 'Watch'), ('steps_health', 'Health'))


def _london_today():
    from services import tz
    return tz.today()


@bp.route('/steps')
def steps_page():
    return render_template('steps.html')


@bp.route('/api/steps', methods=['GET'])
def steps_list():
    rider_id = whose.rider_id()
    today = _london_today()
    goal = (query_db('SELECT stepGoal FROM Settings WHERE id=1', one=True) or {'stepGoal': None})['stepGoal'] or 8000
    from services import steps as _steps
    src = _steps.effective_source()
    days = []
    for i in range(0, 21):
        d = (today - timedelta(days=i)).isoformat()
        rec = {'date': d}
        for metric, label in _STEP_LABELS:
            m = query_db('SELECT value FROM BodyMetric WHERE riderId=? AND logDate=? AND metric=?', [rider_id, d, metric], one=True)
            rec[label.lower()] = int(m['value']) if m and m['value'] is not None else None
        g = query_db('SELECT steps FROM GarminDaily WHERE date=?', [d], one=True)
        rec['garmin'] = int(g['steps']) if g and g['steps'] else None
        rec['best'], rec['used'] = _steps.steps_for(rider_id, d, rec['garmin'], src)
        days.append(rec)
    return jsonify({'goal': goal, 'today': today.isoformat(), 'days': days, 'source': _steps.configured(), 'effective': src})


@bp.route('/api/steps/source', methods=['POST'])
def steps_source():
    """Which one source a day's step count comes from: 'auto', 'garmin' or 'phone' (services/steps.py)."""
    from services import steps as _steps
    v = ((request.get_json(silent=True) or {}).get('source') or '').strip().lower()
    if v not in _steps.SOURCES:
        return jsonify({'error': 'source must be auto, garmin or phone'}), 400
    db = get_db()
    db.execute('UPDATE Settings SET stepsSource=? WHERE id=1', [None if v == 'auto' else v])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'source': _steps.configured(), 'effective': _steps.effective_source()})


@bp.route('/api/steps', methods=['POST'])
def steps_set():
    d = request.get_json() or {}
    try:
        steps = int(d.get('steps'))
        day = date.fromisoformat(d.get('date') or _london_today().isoformat())
    except (TypeError, ValueError):
        return jsonify({'error': 'steps must be a whole number and date YYYY-MM-DD'}), 400
    today = _london_today()
    if not 0 <= steps <= 100000:
        return jsonify({'error': 'steps must be between 0 and 100,000'}), 400
    if day > today or (today - day).days > 120:
        return jsonify({'error': 'date must be within the last 120 days (not in the future)'}), 400
    rider_id = whose.rider_id()
    # An automatic sync (currently: the phone app's Health Connect) writes to a DIFFERENT metric slot than a value someone
    # typed by hand, so neither can silently overwrite the other. Which one counts is services/steps.py: a typed value wins
    # for its day, otherwise the chosen source.
    metric = 'steps_phone' if d.get('source') == 'health_connect' else 'steps_manual'
    db = get_db()
    db.execute('DELETE FROM BodyMetric WHERE riderId=? AND logDate=? AND metric=?', [rider_id, day.isoformat(), metric])
    db.execute("INSERT INTO BodyMetric (riderId, logDate, metric, value, unit, source, updatedAt) VALUES (?,?,?,?,?,?, datetime('now'))",
               [rider_id, day.isoformat(), metric, steps, 'steps', d.get('source') or 'manual'])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True})


@bp.route('/api/steps/<day>', methods=['DELETE'])
def steps_delete(day):
    try:
        day = date.fromisoformat(day).isoformat()
    except ValueError:
        return jsonify({'error': 'bad date'}), 400
    db = get_db()
    db.execute("DELETE FROM BodyMetric WHERE riderId=? AND logDate=? AND metric='steps_manual'", [whose.rider_id(), day])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True})


# ── Page ──────────────────────────────────────────────────────────────

@bp.route('/')
def index():
    from services.food_vision import MAX_MEAL_PHOTOS
    from services.alcohol import DRINKS, KCAL_PER_UNIT
    return render_template('nutrition.html', max_meal_photos=MAX_MEAL_PHOTOS, drinks=DRINKS, kcal_per_unit=KCAL_PER_UNIT)


# ── Goals ─────────────────────────────────────────────────────────────

@bp.route('/api/goals', methods=['GET'])
def get_goals():
    return jsonify(_get_goals())


@bp.route('/api/goals', methods=['POST'])
def save_goals():
    d = request.get_json(silent=True) or {}
    bad = _bad_numbers(d, ('sat_fat', 'salt'), hi=1000)
    if bad:
        return jsonify({'error': f'{bad} must be a number of grams'}), 400
    db = get_db()
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    db.execute('''
        UPDATE Settings SET
            nutritionCalGoal=?, nutritionProteinGoal=?, nutritionCarbGoal=?,
            nutritionFatGoal=?, nutritionWaterGoalMl=?, nutritionBmrKcal=?, nutritionSugarGoal=?, nutritionAlcoholWeekGoal=?
        WHERE id=1
    ''', [
        d.get('cal')     or None,
        d.get('protein') or None,
        d.get('carbs')   or None,
        d.get('fat')     or None,
        d.get('water')   or None,
        d.get('bmr')     or None,
        d.get('sugar')   or None,
        d.get('alcohol_week') or None,
    ])
    for key, col in (('sat_fat', 'nutritionSatFatGoal'), ('salt', 'nutritionSaltGoal')):
        if key in d:                                   # left alone by a client that doesn't send them; 0 or empty: the UK reference
            db.execute(f'UPDATE Settings SET {col}=? WHERE id=1', [float(d[key]) if d[key] not in (None, '') and float(d[key]) > 0 else None])
    db.commit()
    _mqtt_nutrition()   # goals are HA sensors too
    return jsonify({'ok': True})


@bp.route('/api/estimate-meal', methods=['POST'])
def estimate_meal_photo():
    """Photos of a meal or a drink (form field `photo`, up to food_vision.MAX_MEAL_PHOTOS: the plate, the label, the menu, the receipt), a
    note (`hint`), or the note alone as a description of what was had -> AI estimate (name, calories, macros, units, drinks' ml,
    breakdown). The first photo is kept locally so the logged entry can show it."""
    import io
    from PIL import Image
    from services import food_cache
    from services.food_vision import MAX_MEAL_PHOTOS, estimate_meal
    photos = [raw for raw in (f.read() for f in request.files.getlist('photo')[:MAX_MEAL_PHOTOS]) if raw]
    hint = (request.form.get('hint') or '').strip()
    if not photos and not hint:
        return jsonify({'error': 'Take a photo, or describe what you had.'}), 400
    try:
        result = estimate_meal(photos, hint)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        log.warning('AI meal estimate failed', exc_info=True)
        return jsonify({'error': f'AI request failed: {e}'}), 502
    result['image_url'] = None
    if not photos:
        return jsonify(result)
    try:
        img = Image.open(io.BytesIO(photos[0])).convert('RGB')
        img.thumbnail((640, 640))
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=85)
        food_cache.init_path()
        result['image_url'] = food_cache.save_local_image(buf.getvalue(), 'jpg')
    except Exception:
        result['image_url'] = None
    return jsonify(result)


# ── Smart (floating) goals ────────────────────────────────────────────

def _exercise(rider_id, profile):
    """The typical week's exercise for the Smart goals form: the sports it covers (None: every sport), the ones that can be picked, and a value
    offered from the last weeks of those sports' calories (services/goal_model.suggest_exercise_kcal)."""
    from services import favourites, goal_model
    keys = profile['exercise_sports']
    return {'sports': keys, 'choices': favourites.choices_with(get_db(), rider_id, keys) if rider_id else [],
            'nouns': favourites.nouns(keys, every='every sport'), 'weeks': goal_model.SUGGEST_WEEKS,
            'suggest': goal_model.suggest_exercise_kcal(rider_id, keys) if rider_id else None}


@bp.route('/api/goal-plan', methods=['GET'])
def goal_plan():
    from services import goal_model
    rid = whose.rider_id()
    p = goal_model.profile(rid)
    return jsonify({'plan': goal_model.plan(rid), 'profile': p, 'current': _get_goals(), 'exercise': _exercise(rid, p),
                    'weight_unit': _weight_settings()['unit']})      # the loss rate is shown in kg a week when weights are


@bp.route('/api/profile', methods=['GET'])
def get_profile():
    """Everything the Settings 'Profile & goals' card shows: the body stats, the latest weight, the goal weight and what the smart plan still needs."""
    from services import goal_model
    rider_id = whose.rider_id()
    pl = goal_model.plan(rider_id)
    kg = goal_model.current_weight_kg(rider_id)
    ws = _weight_settings()
    return jsonify({'profile': goal_model.profile(whose.rider_id()), 'weight_kg': round(kg, 1) if kg else None, 'goal_weight_kg': ws.get('goalWeightKg'),
                    'weight_unit': ws['unit'], 'weight_settings': ws, 'plan_error': pl.get('error'), 'plan': None if 'error' in pl else pl})


@bp.route('/api/goal-profile', methods=['POST'])
def save_goal_profile():
    from services import goal_model
    d = request.get_json() or {}
    sex = d.get('sex') if d.get('sex') in ('male', 'female') else None
    try:
        age = int(d['age']) if d.get('age') else None           # older clients still send an age
        height_cm = float(d['height_cm']) if d.get('height_cm') not in (None, '') else None
        rides = float(d['ride_kcal_week']) if d.get('ride_kcal_week') not in (None, '') else None
        loss = float(d['loss_lb_week']) if d.get('loss_lb_week') not in (None, '') else None
        steps = int(d['step_goal']) if d.get('step_goal') else None
    except (TypeError, ValueError):
        return jsonify({'error': 'invalid number'}), 400
    if loss is not None and not (0 <= loss <= 2.5):
        return jsonify({'error': 'loss rate must be between 0 and 2.5 lb (1.1 kg) a week'}), 400
    if rides is not None and not (0 <= rides <= 50000):
        return jsonify({'error': 'typical exercise must be between 0 and 50,000 kcal a week'}), 400
    cut = None
    if 'cut_kcal' in d:                                 # off the worked-out goal, from cut_from (services/goal_model.cut_of); 0 or empty: none
        if _bad_numbers(d, ('cut_kcal',), hi=goal_model.MAX_CUT):
            return jsonify({'error': f'the amount to take off must be between 0 and {goal_model.MAX_CUT:,} kcal a day'}), 400
        if d.get('cut_from') and not _valid_date(d['cut_from']):
            return jsonify({'error': 'the date to take it off from must be a real date'}), 400
        kcal = int(round(float(d['cut_kcal'] or 0)))
        had = goal_model.profile()['cut']
        undated = had and not had['from']               # one from upstream's rewrite with no date stays so: the form sends what it was given
        cut = (kcal, d.get('cut_from') or (None if undated else goal_model._today().isoformat())) if kcal else (None, None)
    from services import favourites
    if 'exercise_sports' in d:                          # a list of keys (services/favourites), or null for every sport; left alone when not sent
        keys = d['exercise_sports']
        if keys is not None and not (isinstance(keys, list) and favourites.parse_set(favourites.dump_set(keys))):
            return jsonify({'error': 'select at least one sport, or every sport'}), 400
    if height_cm is not None and not (100 <= height_cm <= 250):
        return jsonify({'error': 'height must be between 100 and 250 cm'}), 400
    born = None
    if d.get('birth_date'):
        born = goal_model.parse_birth_date(d['birth_date'])
        if not born or not (16 <= goal_model.age_on(born, goal_model._today()) <= 100):
            return jsonify({'error': 'date of birth must be a real date, for an age between 16 and 100'}), 400
    elif age is not None and not (16 <= age <= 100):
        return jsonify({'error': 'age must be between 16 and 100'}), 400
    db = get_db()
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    db.execute("UPDATE Settings SET sex=COALESCE(?, sex), heightCm=COALESCE(?, heightCm), rideKcalWeek=COALESCE(?, rideKcalWeek), "
               "lossLbPerWeek=COALESCE(?, lossLbPerWeek), stepGoal=COALESCE(?, stepGoal), goalAuto=? WHERE id=1",
               [sex, height_cm, rides, loss, steps, 1 if d.get('auto') else 0])
    if 'exercise_sports' in d:
        db.execute('UPDATE Settings SET exerciseSports=? WHERE id=1', [favourites.dump_set(d['exercise_sports'])])
    if born:
        db.execute('UPDATE Settings SET birthDate=?, birthDateGuessed=0, birthYear=? WHERE id=1', [born.isoformat(), born.year])
    elif age is not None and age != goal_model.profile()['age']:     # an age alone: 1 January of the year it gives, still to be confirmed
        y = goal_model._today().year - age
        db.execute('UPDATE Settings SET birthDate=?, birthDateGuessed=1, birthYear=? WHERE id=1', [f'{y:04d}-01-01', y])
    rid = whose.rider_id()
    was = goal_model.cut_now(goal_model.profile(rid))
    if cut:
        db.execute('UPDATE Settings SET calGoalTrim=?, calGoalTrimFrom=? WHERE id=1', cut)
    db.commit()
    p = goal_model.profile(rid)
    pl = goal_model.plan(rid)
    # With the goals updated automatically, a cut that starts, changes or stops now shows in them now, not at tomorrow's check
    applied = p['auto'] and goal_model.cut_now(p) != was and 'error' not in pl and pl['goal'] != _get_goals().get('cal')
    if applied:
        goal_model.apply(pl)
    _mqtt_nutrition()
    return jsonify({'plan': pl, 'profile': p, 'exercise': _exercise(rid, p), 'applied': bool(applied)})


@bp.route('/api/goal-plan/apply', methods=['POST'])
def apply_goal_plan():
    from services import goal_model
    pl = goal_model.plan(whose.rider_id())
    if 'error' in pl:
        return jsonify({'error': pl['error']}), 400
    goal_model.apply(pl)
    _mqtt_nutrition()
    return jsonify({'ok': True, 'plan': pl})


# ── OFFs search + lookup ──────────────────────────────────────────────

OFF_FIELDS = (
    'code,product_name,product_name_en,brands,nutriments,serving_size,'
    'nutriscore_grade,image_front_small_url,image_front_url,image_url,categories_tags'
)


def _first_brand(brands):
    """search.openfoodfacts.org gives `brands` as a list of tags ('xx:Co-op'); the v2 product API (used by lookup())
    as a comma-separated string. The first brand, either way, without the tag's language."""
    brands = brands or ''
    first = (brands[0] if brands else '') if isinstance(brands, list) else brands.split(',')[0]
    return re.sub(r'^[a-z]{2}:', '', str(first).strip())


def _salt_100g(n):
    """Salt per 100 g from Open Food Facts' nutriments: its salt figure, else the sodium one as salt (2.5 g of salt holds 1 g of sodium)."""
    salt = n.get('salt_100g')
    if salt is None and n.get('sodium_100g') is not None:
        try:
            salt = round(float(n['sodium_100g']) * 2.5, 3)
        except (TypeError, ValueError):
            salt = None
    return salt


def _off_product_to_dict(p):
    name = (p.get('product_name_en') or p.get('product_name') or '').strip()
    if not name:
        return None
    n = p.get('nutriments', {})
    kcal = n.get('energy-kcal_100g')
    if kcal is None:  # 0 is a real, legitimate value (water, black coffee) — only missing data means "not found"
        return None
    brand = _first_brand(p.get('brands'))
    return {
        'barcode':           p.get('code', ''),
        'name':              name,
        'brand':             brand,
        'kcal_per_100g':     kcal,
        'protein_per_100g':  n.get('proteins_100g'),
        'carbs_per_100g':    n.get('carbohydrates_100g'),
        'fat_per_100g':      n.get('fat_100g'),
        'fibre_per_100g':    n.get('fiber_100g'),
        'sat_fat_per_100g':  n.get('saturated-fat_100g'),
        'salt_per_100g':     _salt_100g(n),
        'serving_g':         _parse_serving_g(p.get('serving_size', '')),
        'image_url':         p.get('image_front_small_url') or p.get('image_front_url') or p.get('image_url'),
        'nutri_score_grade': p.get('nutriscore_grade'),
        '_sugars_per_100g':  n.get('sugars_100g'),
        'abv':               n.get('alcohol_100g') or n.get('alcohol'),          # % alcohol by volume, for drinks that declare it
        '_alcoholic_cat':    any('alcoholic-beverage' in c for c in (p.get('categories_tags') or [])),
    }


def _products_from_hits(hits, fetch=None, budget=None):
    """The search's hits as products, in its order. The search index has no nutrients for most products any more, so a hit
    without them is filled in from the local copy if that's fresh, else from the product API: every such hit, or only those
    `fetch(hit)` picks, and only as many as its pace allows within `budget` seconds. Those from the local copy are marked
    '_kept', for callers to leave out of what they store."""
    from services import food_cache, off_search
    deadline = time.monotonic() + budget if budget is not None else None
    slots, missing = [], []
    for h in hits:
        p = _off_product_to_dict(h)
        code = str(h.get('code') or '')
        if p is None and code and not h.get('nutriments') and (fetch is None or fetch(h)):
            p = food_cache.get_by_barcode(code, max_age_days=food_cache.FRESH_DAYS)
            if p:
                p.pop('cached', None)
                p['_kept'] = True
            else:
                missing.append(code)
        slots.append((code, p))
    got = off_search.products(missing, OFF_FIELDS, deadline=deadline) if missing else {}
    out = []
    for code, p in slots:
        if p is None and code in got:
            p = _off_product_to_dict({**got[code], 'code': code})
        if p:
            out.append(p)
    return out


def _to_store(products):
    """The products to keep in the local copy: those just fetched, not those read from it."""
    return [p for p in products if not p.pop('_kept', False)]


@bp.route('/api/search')
def search_food():
    from services import food_cache, off_search
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    food_cache.init_path()
    # UK products first: the country is a filter, so look worldwide only when the UK has nothing by that name
    hits = off_search.search(q, 12, OFF_FIELDS, uk_only=True, timeout=4)
    if hits == []:
        hits = off_search.search(q, 12, OFF_FIELDS, timeout=4)
    off_ok = hits is not None
    products = _products_from_hits(hits or [], budget=3)   # the product API's pace: about 7 filled in, if none are kept

    if products:
        food_cache.store(_to_store(products))  # every product we see is kept for when the API is down
    else:
        # API down, or nothing found: fall back to the local copy (flagged so the UI can say so)
        products = food_cache.search(q)
        for p in products:
            p['offline'] = not off_ok

    results = []
    saved_images = _saved_images()
    for p in products:
        sugars = p.pop('_sugars_per_100g', None)
        if not p.get('image_url'):
            p['image_url'] = saved_images.get(name_key(p.get('name') or ''))
        results.append(_with_quality(_apply_override(p), sugars))
    from services import shared_foods
    have = {(r.get('name') or '').lower() for r in results}
    mine = [_with_quality(sf) for sf in shared_foods.search(q) if sf['name'].lower() not in have]
    return jsonify(mine + results)


@bp.route('/api/lookup/<barcode>')
def lookup(barcode):
    ov = query_db('SELECT * FROM FoodOverride WHERE barcode=?', [barcode], one=True)
    if ov:
        return jsonify(_with_quality({
            'barcode':           barcode,
            'name':              ov['name'],
            'brand':             ov['brand'] or '',
            'kcal_per_100g':     ov['kcal100g'],
            'protein_per_100g':  ov['protein100g'],
            'carbs_per_100g':    ov['carbs100g'],
            'fat_per_100g':      ov['fat100g'],
            'fibre_per_100g':    ov['fibre100g'],
            'sat_fat_per_100g':  ov['satFat100g'],
            'salt_per_100g':     ov['salt100g'],
            'serving_g':         ov['servingG'],
            'image_url':         ov['imageUrl'],
            'nutri_score_grade': ov['nutriScoreGrade'],
            '_overridden':       True,
        }))
    from services import shared_foods
    shared = shared_foods.by_barcode(barcode)
    if shared:
        return jsonify(_with_quality(shared))
    from services import food_cache
    food_cache.init_path()

    def from_cache(product):
        sugars = product.pop('_sugars_per_100g', None)
        return jsonify(_with_quality(_apply_override(product), sugars))

    fresh = food_cache.get_by_barcode(barcode, max_age_days=food_cache.FRESH_DAYS)
    if fresh:
        return from_cache(fresh)
    from services import off_search
    found = off_search.product(barcode, OFF_FIELDS)
    product = _off_product_to_dict(found) if found else None
    if product:
        product['barcode'] = barcode
        food_cache.store([product])
        sugars = product.pop('_sugars_per_100g', None)
        return jsonify(_with_quality(_apply_override(product), sugars))
    # API down or product missing there: a stale local copy beats nothing
    stale = food_cache.get_by_barcode(barcode)
    if stale:
        stale['offline'] = True
        return from_cache(stale)
    return jsonify({'error': 'not_found'}), 404


@bp.route('/api/stock-image')
def stock_image():
    """Best-effort generic product photo for a food name with no barcode
    (manual entries, My Foods) — reuses the OFF search index as a free
    stock-photo source. Silent-fails like search_food/lookup."""
    name = request.args.get('name', '').strip()
    if not name:
        return jsonify({'image_url': None})
    from services import off_search
    for p in off_search.search(name, 5, 'product_name,product_name_en,image_front_small_url,image_front_url,image_url',
                               timeout=6) or []:
        img = p.get('image_front_small_url') or p.get('image_front_url') or p.get('image_url')
        if img:
            return jsonify({'image_url': img})
    return jsonify({'image_url': None})


@bp.route('/api/image')
def image_proxy():
    """Product photo. Served from the local copy when we have one (works offline); otherwise fetched and kept."""
    from services import food_cache
    url = request.args.get('url', '')
    food_cache.init_path()
    if food_cache.is_local(url):
        hit = food_cache.local_image(url)
        if not hit:
            abort(404)
        return Response(hit[0], mimetype=hit[1], headers={'Cache-Control': 'public, max-age=604800'})
    if not food_cache.image_allowed(url):
        abort(400)
    hit = food_cache.fetch_image(url)
    if not hit:
        abort(502)
    return Response(hit[0], mimetype=hit[1], headers={'Cache-Control': 'public, max-age=604800'})


@bp.route('/api/food-nutrition', methods=['POST'])
def save_food_nutrition():
    """Store corrected per-100g values (incl. fibre, saturated fat and salt) for a food so every future lookup of it is complete.
    Foods with a barcode become an override on that barcode (and refresh the local cache); others become a My Food."""
    from services import food_cache
    d = request.get_json() or {}
    name = (d.get('name') or '').strip()
    barcode = (d.get('barcode') or '').strip()
    if not name:
        return jsonify({'error': 'name required'}), 400
    vals = [d.get('kcal_per_100g'), d.get('protein_per_100g'), d.get('carbs_per_100g'),
            d.get('fat_per_100g'), d.get('fibre_per_100g'), d.get('sat_fat_per_100g'), d.get('salt_per_100g')]
    if d.get('kcal_per_100g') is None:
        return jsonify({'error': 'calories required'}), 400
    db = get_db()
    if barcode:
        db.execute("""
            INSERT INTO FoodOverride (barcode, name, brand, kcal100g, protein100g, carbs100g, fat100g, fibre100g, satFat100g, salt100g,
                                      servingG, imageUrl, nutriScoreGrade, updatedAt)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, datetime('now'))
            ON CONFLICT(barcode) DO UPDATE SET
                name=excluded.name, brand=excluded.brand, kcal100g=excluded.kcal100g, protein100g=excluded.protein100g,
                carbs100g=excluded.carbs100g, fat100g=excluded.fat100g, fibre100g=excluded.fibre100g,
                satFat100g=excluded.satFat100g, salt100g=excluded.salt100g,
                servingG=COALESCE(excluded.servingG, servingG), imageUrl=COALESCE(excluded.imageUrl, imageUrl),
                nutriScoreGrade=COALESCE(excluded.nutriScoreGrade, nutriScoreGrade), updatedAt=datetime('now')
        """, [barcode, name, d.get('brand'), *vals, d.get('serving_g'), d.get('image_url'), d.get('nutri_score_grade')])
        db.execute("""UPDATE FoodCache SET kcal100g=?, protein100g=?, carbs100g=?, fat100g=?, fibre100g=?, satFat100g=?, salt100g=?
                      WHERE key=?""", [*vals, barcode])
    else:
        rider_id = whose.rider_id()
        existing = query_db('SELECT id FROM CustomFood WHERE riderId=? AND lower(name)=lower(?)', [rider_id, name], one=True)
        if existing:
            db.execute("""UPDATE CustomFood SET brand=COALESCE(?, brand), calories=?, protein=?, carbs=?, fat=?, fibre100g=?, satFat100g=?,
                          salt100g=?, servingG=COALESCE(?, servingG), imageUrl=COALESCE(?, imageUrl) WHERE id=?""",
                       [d.get('brand'), *vals, d.get('serving_g'), d.get('image_url'), existing['id']])
        else:
            db.execute("""INSERT INTO CustomFood (riderId, name, brand, calories, protein, carbs, fat, fibre100g, satFat100g, salt100g,
                                                 servingG, imageUrl)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       [rider_id, name, d.get('brand'), *vals, d.get('serving_g'), d.get('image_url')])
    db.commit()
    return jsonify({'ok': True, 'saved_as': 'override' if barcode else 'my_food'})


# ── Photo picker ──────────────────────────────────────────────────────

def _image_queries(name, brand):
    """Search terms, most specific first: full name, brand + name, then the distinctive words."""
    import re as _re
    no_sizes = _re.sub(r'\d+(?:\.\d+)?\s*(?:x\s*\d+\s*)?(?:kg|g|ml|l)\b', ' ', name, flags=_re.I)
    base = ' '.join(_re.sub(r'\([^)]*\)', ' ', no_sizes).split())
    words = _re.findall(r"[A-Za-z']+", base)
    # The brand/supermarket (the coloured line above the name) is the most identifying term, so it leads.
    branded = f'{brand} {base}' if brand and brand.lower() not in base.lower() else base
    qs = [branded, base]
    if len(words) > 2:
        first = ' '.join(words[:2])
        qs.append(first if brand.lower() in first.lower() else f'{brand} {first}'.strip())  # brand + the first couple of words
        qs.append(' '.join(words[-2:]))
    seen, out = set(), []
    for q in qs:
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out[:4]


def _off_images(q):
    from services import off_search
    out = []
    for h in off_search.search(q, 8, OFF_FIELDS) or []:
        url = h.get('image_front_small_url') or h.get('image_front_url') or h.get('image_url')
        if url:
            brand = _first_brand(h.get('brands'))
            name = (h.get('product_name_en') or h.get('product_name') or '').strip()
            out.append({'url': url, 'title': f'{brand} {name}'.strip(), 'source': 'Open Food Facts'})
    return out


def _wiki_images(q):
    try:
        resp = requests.get('https://commons.wikimedia.org/w/api.php', timeout=6,
                            headers={'User-Agent': 'Headwind-Nutrition/1.0'},
                            params={'action': 'query', 'format': 'json', 'generator': 'search', 'gsrnamespace': 6,
                                    'gsrsearch': f'{q} filetype:bitmap', 'gsrlimit': 8, 'prop': 'imageinfo',
                                    'iiprop': 'url|mime', 'iiurlwidth': 400})
        pages = (resp.json().get('query') or {}).get('pages', {}) if resp.ok else {}
    except Exception:
        return []
    out = []
    for pg in pages.values():
        info = (pg.get('imageinfo') or [{}])[0]
        if info.get('mime') in ('image/jpeg', 'image/png') and info.get('thumburl'):
            out.append({'url': info['thumburl'], 'title': pg.get('title', '').replace('File:', ''), 'source': 'Wikimedia'})
    return out


@bp.route('/api/image-search')
def image_search():
    """Candidate photos for a food: saved/packaged-product photos first, then generic ones."""
    from concurrent.futures import ThreadPoolExecutor
    from services import food_cache
    name = request.args.get('name', '').strip()
    brand = request.args.get('brand', '').strip()
    custom = request.args.get('q', '').strip()
    if not name and not custom:
        return jsonify([])
    food_cache.init_path()
    queries = [custom] if custom else _image_queries(name, brand)

    candidates = []
    for q in queries:  # what we already have locally works offline
        for p in food_cache.search(q, limit=6):
            if p.get('image_url'):
                candidates.append({'url': p['image_url'], 'title': f"{p.get('brand', '')} {p['name']}".strip(), 'source': 'Saved'})
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(_off_images, q) for q in queries] + [pool.submit(_wiki_images, q) for q in queries[:2]]
        for j in jobs:
            try:
                candidates.extend(j.result())
            except Exception:
                log.debug('A food image search failed', exc_info=True)
    seen, out = set(), []
    for c in candidates:
        if c['url'] not in seen and food_cache.image_allowed(c['url']):
            seen.add(c['url'])
            out.append(c)
    return jsonify(out[:30])


def _apply_food_image(name, brand, barcode, url):
    """Make `url` the photo for this food everywhere it is stored, and remember it for similar names."""
    db = get_db()
    db.execute('UPDATE FoodLog SET imageUrl=? WHERE lower(foodName)=lower(?) OR (barcode IS NOT NULL AND barcode=?)', [url, name, barcode or ''])
    db.execute('UPDATE CustomFood SET imageUrl=? WHERE lower(name)=lower(?)', [url, name])
    db.execute('UPDATE FoodFavourite SET imageUrl=? WHERE lower(foodName)=lower(?) OR (barcode IS NOT NULL AND barcode=?)', [url, name, barcode or ''])
    if barcode:
        db.execute('UPDATE FoodOverride SET imageUrl=? WHERE barcode=?', [url, barcode])
        db.execute('UPDATE FoodCache SET imageUrl=? WHERE key=?', [url, barcode])
    db.execute('UPDATE FoodCache SET imageUrl=? WHERE lower(name)=lower(?)', [url, name])
    db.execute("INSERT INTO FoodImage (nameKey, name, imageUrl) VALUES (?,?,?) "
               "ON CONFLICT(nameKey) DO UPDATE SET name=excluded.name, imageUrl=excluded.imageUrl, updatedAt=datetime('now')",
               [name_key(name), name, url])
    db.commit()


@bp.route('/api/food-image', methods=['POST'])
def set_food_image():
    from services import food_cache
    d = request.get_json() or {}
    name, url = (d.get('name') or '').strip(), (d.get('url') or '').strip()
    if not name or not url:
        return jsonify({'error': 'name and url required'}), 400
    food_cache.init_path()
    if not food_cache.is_local(url):
        if not food_cache.image_allowed(url) or not food_cache.fetch_image(url):  # download + keep a local copy now
            return jsonify({'error': 'Headwind could not get that photo'}), 502
    _apply_food_image(name, d.get('brand') or '', d.get('barcode') or '', url)
    return jsonify({'ok': True, 'image_url': url})


@bp.route('/api/food-image/upload', methods=['POST'])
def upload_food_image():
    import io
    from PIL import Image
    from services import food_cache
    f = request.files.get('photo')
    name = (request.form.get('name') or '').strip()
    if not f or not name:
        return jsonify({'error': 'photo and name required'}), 400
    try:
        img = Image.open(f.stream).convert('RGB')
        img.thumbnail((640, 640))
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=85)
    except Exception as e:
        return jsonify({'error': 'That picture is too large. The maximum is 50 megapixels' if limits.image_too_large(e) else 'That file is not an image that Headwind can read'}), 400
    food_cache.init_path()
    url = food_cache.save_local_image(buf.getvalue(), 'jpg')
    _apply_food_image(name, request.form.get('brand') or '', request.form.get('barcode') or '', url)
    return jsonify({'ok': True, 'image_url': url})


# ── Log entries ───────────────────────────────────────────────────────

def _saved_sugar(barcode, name, grams, calories):
    """TOTAL sugars (g) -- never free/added sugar -- we can work out for a food being logged without a sugar figure: from the food database's per-100g value, else from an earlier log of the same food."""
    if barcode and grams:
        fc = query_db('SELECT sugars100g FROM FoodCache WHERE key=? AND sugars100g IS NOT NULL', [barcode], one=True)
        if fc:
            return round(fc['sugars100g'] * grams / 100, 2)
    prev = query_db('''
        SELECT sugar, calories FROM FoodLog
        WHERE sugar IS NOT NULL AND calories > 0 AND ((? != '' AND barcode=?) OR lower(foodName)=lower(?))
        ORDER BY id DESC LIMIT 1''', [barcode or '', barcode or '', name or ''], one=True)
    if prev and calories:
        return round(prev['sugar'] * calories / prev['calories'], 2)
    return None


def _saved_units(name, calories):
    """Alcohol units for a drink logged again without them (a Go-To, My Foods or a saved meal keeps no units): from the last log of the same
    name that had units, in proportion to the calories, so half a pint is half the units."""
    if not name or not calories:
        return None
    prev = query_db('''
        SELECT alcoholUnits, calories FROM FoodLog
        WHERE alcoholUnits > 0 AND calories > 0 AND lower(foodName)=lower(?)
        ORDER BY id DESC LIMIT 1''', [name], one=True)
    return round(prev['alcoholUnits'] * float(calories) / prev['calories'], 2) if prev else None


# A FoodLog column a food's other records may know, and the per-100 g column FoodOverride, CustomFood and FoodCache keep it in
_PER_100G = {'fibre': 'fibre100g', 'satFat': 'satFat100g', 'salt': 'salt100g'}


def _known(col, barcode, name, memo=None):
    """What we already know of a food's `col` (fibre, satFat or salt), best first: [('g', per 100 g) or ('kcal', per kcal), ...] from their
    per-barcode correction, My Foods, an earlier log of it and the cached food database value. `memo`, a dict, keeps the answer for the
    next row of the same food."""
    barcode = (barcode or '').strip()
    key = (col, barcode, (name or '').lower())
    if memo is not None and key in memo:
        return memo[key]
    per100, found = _PER_100G[col], []
    if barcode:
        ov = query_db(f'SELECT {per100} v FROM FoodOverride WHERE barcode=?', [barcode], one=True)
        if ov and ov['v'] is not None:
            found.append(('g', ov['v']))
    cf = query_db(f'SELECT {per100} v FROM CustomFood WHERE lower(name)=lower(?) AND {per100} IS NOT NULL LIMIT 1', [name or ''], one=True)
    if cf:
        found.append(('g', cf['v']))
    prev = query_db(f'''
        SELECT {col} v, calories FROM FoodLog
        WHERE {col} IS NOT NULL AND calories > 0 AND ((? != '' AND barcode=?) OR lower(foodName)=lower(?))
        ORDER BY id DESC LIMIT 1
    ''', [barcode, barcode, name or ''], one=True)
    if prev:
        found.append(('kcal', prev['v'] / prev['calories']))
    if barcode:
        fc = query_db(f'SELECT {per100} v FROM FoodCache WHERE key=? AND {per100} IS NOT NULL', [barcode], one=True)
        if fc:
            found.append(('g', fc['v']))
    if memo is not None:
        memo[key] = found
    return found


def _saved_nutrient(col, barcode, name, grams, calories, memo=None):
    """Fibre, saturated fat or salt (g) we already know for this food (_known), for this many grams or calories of it, so a value the user
    corrected or added sticks however it is added again (search, Recent, Go-Tos...). None when nothing knows it."""
    for basis, v in _known(col, barcode, name, memo):
        if basis == 'g' and grams:
            return round(v * float(grams) / 100, 2)
        if basis == 'kcal' and calories:
            return round(v * float(calories), 2)
    return None


def _saved_fibre(barcode, name, grams, calories):
    return _saved_nutrient('fibre', barcode, name, grams, calories)


def _valid_date(v):
    """True for a real YYYY-MM-DD calendar date (not just a non-empty string)."""
    try:
        return bool(v) and date.fromisoformat(str(v)) is not None and len(str(v)) == 10
    except ValueError:
        return False


def _bad_numbers(d, fields, hi=100_000):
    """Name of the first of `fields` that is present but not a finite number in [0, hi], else None."""
    import math
    for f in fields:
        v = d.get(f)
        if v is None or v == '':
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            return f
        if not math.isfinite(x) or x < 0 or x > hi:
            return f
    return None



def _claim_client_op(kind, rider_id, cid):
    """Idempotency for queued offline writes. Takes the write lock *before* checking, so two concurrent retries of
    the same op can't both pass the check; keyed by kind+rider so reused client ids can't suppress a different
    operation. Returns (stored key, previous ClientOp row or None); a hit releases the lock."""
    db = get_db()
    try:
        db.execute('BEGIN IMMEDIATE')
    except sqlite3.OperationalError:
        pass                                   # a transaction is already open on this connection
    key = f'{kind}:{rider_id}:{cid}'
    prev = db.execute('SELECT entryId FROM ClientOp WHERE clientId=? OR (clientId=? AND kind=?)',
                      [key, cid, kind]).fetchone()   # second form: rows written before keys were scoped
    if prev:
        db.rollback()
    return key, prev



@bp.route('/api/log', methods=['POST'])
def log_food():
    d = request.get_json(silent=True) or {}
    if not _valid_date(d.get('date')) or not str(d.get('name') or '').strip():
        return jsonify({'error': 'a valid date (YYYY-MM-DD) and food name are required'}), 400
    bad = _bad_numbers(d, ('calories', 'protein', 'carbs', 'fat', 'fibre', 'sugar', 'sat_fat', 'salt', 'alcohol_units', 'abv', 'serving_g', 'quantity'))
    if bad:
        return jsonify({'error': f'{bad} must be a number between 0 and 100000'}), 400
    rider_id = whose.rider_id()
    cid = d.get('client_id') if not d.get('id') else None
    op_key = None
    if cid:                                    # a queued offline log being retried: apply once
        op_key, prev = _claim_client_op('food', rider_id, cid)
        if prev:
            return jsonify({'ok': True, 'id': prev['entryId'], 'duplicate': True})
    for key, col in (('fibre', 'fibre'), ('sat_fat', 'satFat'), ('salt', 'salt')):
        if d.get(key) is None:
            d[key] = _saved_nutrient(col, d.get('barcode'), d.get('name'), d.get('serving_g'), d.get('calories'))
    if d.get('sugar') is None:
        d['sugar'] = _saved_sugar(d.get('barcode'), d.get('name'), d.get('serving_g'), d.get('calories'))
    if d.get('abv') is None and d.get('alcohol_units') is None and d.get('barcode'):
        known = query_db('SELECT abv FROM FoodCache WHERE key=? AND abv IS NOT NULL', [str(d['barcode'])], one=True)      # strength remembered from an earlier log of this drink
        if known:
            d['abv'] = known['abv']
    if d.get('alcohol_units') is None and d.get('abv') and d.get('serving_g'):
        d['alcohol_units'] = round(float(d['serving_g']) * float(d['abv']) / 1000, 2)       # grams of a drink ~ ml; 1 UK unit = 10 ml of pure alcohol
    if d.get('alcohol_units') is None and d.get('abv') is None and not d.get('id'):
        d['alcohol_units'] = _saved_units(d.get('name'), d.get('calories'))
    db = get_db()
    values = [
        d['date'], d.get('barcode'), d['name'],
        d.get('calories'), d.get('protein'), d.get('carbs'), d.get('fat'),
        d.get('serving_g'), d.get('quantity', 1),
        d.get('meal_type', 'uncategorised'),
        d.get('source', 'manual'),
        d.get('brand'), d.get('image_url'), d.get('nutri_score_grade'), d.get('fibre'), d.get('sugar'), d.get('alcohol_units'),
        d.get('sat_fat'), d.get('salt'),
    ]
    if d.get('id'):
        db.execute('''
            UPDATE FoodLog SET
                logDate=?, barcode=?, foodName=?, calories=?, protein=?, carbs=?, fat=?,
                servingG=?, quantity=?, mealType=?, source=?, brand=?, imageUrl=?, nutriScoreGrade=?, fibre=?, sugar=?, alcoholUnits=?,
                satFat=?, salt=?
            WHERE id=?
        ''', values + [d['id']])
        entry_id = d['id']
    else:
        db.execute('''
            INSERT INTO FoodLog
                (logDate, barcode, foodName, calories, protein, carbs, fat,
                 servingG, quantity, mealType, source, brand, imageUrl, nutriScoreGrade, fibre, sugar, alcoholUnits, satFat, salt, riderId)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', values + [rider_id])
        entry_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'food', ?)", [op_key, entry_id])
    if d.get('alcohol_units') is not None and d.get('barcode'):
        from services import alcohol as _alc
        abv = d.get('abv')
        if not abv and d.get('serving_g'):                         # the phone sends units, not a strength: the strength they imply is what to remember
            abv = round(float(d['alcohol_units']) * 1000 / float(d['serving_g']), 1)
        _alc.remember_abv(db, d.get('barcode'), abv)
    db.commit()
    if d.get('barcode') and not d.get('id'):
        from services import food_cache
        food_cache.init_path()
        food_cache.bump_use(d['barcode'])
    _mqtt_nutrition()
    return jsonify({'ok': True, 'id': entry_id})


@bp.route('/api/log-batch', methods=['POST'])
def log_food_batch():
    """Insert several entries in one go and push to HA once: the screenshot import's rows, and the AI estimate's (Add food → Photo or
    Describe), one row or one per item, with `water_ml` the drinks the athlete chose to count towards the day's water, in the same
    transaction. An item's `source` is one of BATCH_SOURCES, else a screenshot's ('screenshot_est' when `est`). With a client_id (the apps'
    queue) a retry logs nothing twice, as /api/log: the entries, the water and the note of its id go in together. The reply's id is the
    first entry's, null when only water was logged."""
    d = request.get_json(silent=True) or {}
    items = d.get('items') or []
    if not _valid_date(d.get('date')):
        return jsonify({'error': 'a valid date (YYYY-MM-DD) is required'}), 400
    water = d.get('water_ml') or None             # 0: none counted
    if not items and not water:
        return jsonify({'error': 'Nothing to log'}), 400
    if not isinstance(items, list) or any(not isinstance(it, dict) or not str(it.get('name') or '').strip() for it in items):
        return jsonify({'error': 'every item needs a name'}), 400
    for it in items:
        bad = _bad_numbers(it, ('calories', 'protein', 'carbs', 'fat', 'fibre', 'sugar', 'sat_fat', 'salt', 'alcohol_units', 'serving_g'))
        if bad:
            return jsonify({'error': f'{bad} must be a number between 0 and 100000'}), 400
    if water is not None and (_bad_numbers(d, ('water_ml',), hi=10_000) or float(water) < 1):
        return jsonify({'error': 'water_ml must be 1-10000'}), 400
    rider_id = whose.rider_id()
    cid, op_key = d.get('client_id'), None
    if cid:
        op_key, prev = _claim_client_op('food', rider_id, cid)
        if prev:
            return jsonify({'ok': True, 'id': prev['entryId'], 'duplicate': True})
    first_id = None
    db = get_db()
    for it in items:
        source = it.get('source') if it.get('source') in BATCH_SOURCES else 'screenshot_est' if it.get('est') else 'screenshot'
        db.execute('''
            INSERT INTO FoodLog
                (logDate, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits, servingG, quantity, mealType, source,
                 imageUrl, riderId)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
        ''', [d['date'], str(it['name']).strip()[:200], it.get('calories'), it.get('protein'), it.get('carbs'),
              it.get('fat'), it.get('fibre'), it.get('sugar'), it.get('sat_fat'), it.get('salt'), it.get('alcohol_units') or None, it.get('serving_g') or None,
              it.get('meal_type') or 'uncategorised', source, it.get('image_url') or None, rider_id])
        first_id = first_id or db.execute('SELECT last_insert_rowid()').fetchone()[0]
    if water:
        db.execute('INSERT INTO HydrationLog (riderId, logDate, ml) VALUES (?, ?, ?)', [rider_id, d['date'], round(float(water))])
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'food', ?)", [op_key, first_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'id': first_id, 'count': len(items), 'water_ml': round(float(water)) if water else 0})


BATCH_SOURCES = ('photo_ai', 'text_ai')       # an AI estimate from photos (with or without a note), from a description alone


# ── Recipe book (recipes imported from the source app) ────────────────

@bp.route('/api/recipes', methods=['GET'])
def list_recipes():
    rows = query_db('SELECT id, name, calories, protein, carbs, fat FROM RecipeBook WHERE riderId=? ORDER BY name',
                    [whose.rider_id()])
    return jsonify([dict(r) for r in rows])


@bp.route('/api/recipes', methods=['POST'])
def save_recipes():
    from services.food_lookup import name_key
    d = request.get_json() or {}
    rows = [r for r in (d.get('recipes') or []) if r.get('name') and r.get('calories')]
    if not rows:
        return jsonify({'error': 'Nothing to save'}), 400
    rider_id = whose.rider_id()
    db = get_db()
    for rec in rows:
        db.execute('''
            INSERT INTO RecipeBook (riderId, name, nameKey, calories, protein, carbs, fat)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(riderId, nameKey) DO UPDATE SET
                name=excluded.name, calories=excluded.calories, protein=excluded.protein,
                carbs=excluded.carbs, fat=excluded.fat, updatedAt=datetime('now')
        ''', [rider_id, rec['name'].strip(), name_key(rec['name']), rec['calories'],
              rec.get('protein'), rec.get('carbs'), rec.get('fat')])
    db.commit()
    return jsonify({'ok': True, 'count': len(rows)})


@bp.route('/api/recipes/<int:recipe_id>', methods=['DELETE'])
def delete_recipe(recipe_id):
    db = get_db()
    db.execute('DELETE FROM RecipeBook WHERE id=? AND riderId=?', [recipe_id, whose.rider_id()])
    db.commit()
    return jsonify({'ok': True})


# ── Screenshot import ─────────────────────────────────────────────────

SHARE_DIR = os.path.join(tempfile.gettempdir(), 'headwind_shares')
MAX_SCREENSHOTS = 6


def _purge_old_shares():
    if not os.path.isdir(SHARE_DIR):
        return
    for name in os.listdir(SHARE_DIR):
        path = os.path.join(SHARE_DIR, name)
        if time.time() - os.path.getmtime(path) > 3600:
            shutil.rmtree(path, ignore_errors=True)


@bp.route('/share', methods=['POST'])
def share_target():
    """Android share-sheet target (see nutrition-manifest.json): stash images, open the import modal."""
    _purge_old_shares()
    files = sorted(request.files.getlist('screenshots')[:MAX_SCREENSHOTS], key=lambda f: f.filename or '')
    if not files:
        return redirect('/nutrition/')
    token = uuid.uuid4().hex
    folder = os.path.join(SHARE_DIR, token)
    os.makedirs(folder, exist_ok=True)
    for i, f in enumerate(files):
        f.save(os.path.join(folder, f'{i}.img'))
    return redirect(f'/nutrition/?import={token}')


@bp.route('/api/import-screenshot', methods=['POST'])
def import_screenshot():
    """Streams newline-delimited JSON: {type:'progress',stage,done,total} … then {type:'result',…} or {type:'error'}."""
    import json
    import queue
    import threading
    from flask import current_app, stream_with_context
    from services.food_vision import extract_foods, fill_from_day_totals
    from services.food_lookup import enrich_items

    # Screenshot filenames are timestamped, so name order == the order they were taken == scroll order
    uploads = sorted(request.files.getlist('screenshots')[:MAX_SCREENSHOTS], key=lambda f: f.filename or '')
    images = [f.read() for f in uploads]
    token = request.form.get('share_token', '')
    if token:
        if not re.fullmatch(r'[0-9a-f]{32}', token):
            return jsonify({'error': 'Bad share token'}), 400
        folder = os.path.join(SHARE_DIR, token)
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                with open(os.path.join(folder, name), 'rb') as fh:
                    images.append(fh.read())
    if not images:
        return jsonify({'error': 'No screenshots received'}), 400

    app = current_app._get_current_object()
    events = queue.Queue()

    def emit(stage, done, total):
        events.put({'type': 'progress', 'stage': stage, 'done': done, 'total': total})

    recipe_mode = request.form.get('mode') == 'recipes'

    def worker():
        with app.app_context():
            try:
                emit('read', 0, len(images))
                if recipe_mode:
                    from services.food_vision import extract_recipes
                    from services.food_lookup import name_key
                    result = extract_recipes(images, progress=emit)
                    have = {x['nameKey'] for x in query_db(
                        'SELECT nameKey FROM RecipeBook WHERE riderId=?', [whose.rider_id()])}
                    for rec in result['recipes']:
                        rec['exists'] = name_key(rec['name']) in have
                    events.put({'type': 'result', **result})
                    events.put(None)
                    return
                result = extract_foods(images, progress=emit)
                emit('lookup', 0, len(result['items']))
                enrich_items(result['items'], progress=emit)
                emit('estimate', 0, 1)
                fill_from_day_totals(result)
                if token:
                    shutil.rmtree(os.path.join(SHARE_DIR, token), ignore_errors=True)
                events.put({'type': 'result', **result})
            except ValueError as e:
                events.put({'type': 'error', 'error': str(e)})
            except Exception as e:
                events.put({'type': 'error', 'error': f'AI request failed: {e}'})
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        while True:
            ev = events.get()
            if ev is None:
                return
            yield json.dumps(ev) + '\n'

    return Response(stream_with_context(stream()), mimetype='application/x-ndjson',
                    headers={'X-Accel-Buffering': 'no', 'Cache-Control': 'no-cache'})


@bp.route('/api/log/<int:entry_id>', methods=['DELETE'])
def delete_log(entry_id):
    db = get_db()
    db.execute('DELETE FROM FoodLog WHERE id=?', [entry_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True})


# ── Water ─────────────────────────────────────────────────────────────

@bp.route('/api/water', methods=['POST'])
def add_water():
    d = request.get_json(silent=True) or {}
    if not _valid_date(d.get('date')) or _bad_numbers(d, ('ml',), hi=10_000) or not d.get('ml'):
        return jsonify({'error': 'a valid date and ml (1-10000) are required'}), 400
    rider_id = whose.rider_id()
    cid = d.get('client_id')
    op_key = None
    if cid:
        op_key, prev = _claim_client_op('water', rider_id, cid)
        if prev:
            return jsonify({'ok': True, 'id': prev['entryId'], 'duplicate': True})
    db = get_db()
    db.execute(
        'INSERT INTO HydrationLog (riderId, logDate, ml) VALUES (?, ?, ?)',
        [rider_id, d['date'], int(d['ml'])],
    )
    entry_id = db.execute('SELECT last_insert_rowid()').fetchone()[0]
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'water', ?)", [op_key, entry_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'id': entry_id})


@bp.route('/api/water/<int:entry_id>', methods=['DELETE'])
def delete_water(entry_id):
    db = get_db()
    db.execute('DELETE FROM HydrationLog WHERE id=?', [entry_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True})


# ── Alcohol units ─────────────────────────────────────────────────────

def _alcohol_summary(rider_id, date_str, week_goal, p=None):
    """Units on `date_str`, in that day's week up to it, and how many of those days had a drink (the UK guideline is no more than 14 units a
    week, spread over 3+ days). The week is the rider's (services/periods; p: their Prefs, read for rider_id when None, so a background
    caller hands its rider in): the 7 days ending that day, or its calendar week so far."""
    from datetime import date as _d
    from services import periods
    try:
        end = _d.fromisoformat(date_str)
    except ValueError:
        return {'today': 0, 'week': 0, 'goal': week_goal, 'days': 0}
    week = periods.current('week', p or periods.prefs(rider_id), end)
    rows = query_db('SELECT logDate, COALESCE(SUM(alcoholUnits), 0) u FROM FoodLog WHERE riderId=? AND logDate BETWEEN ? AND ? GROUP BY logDate',
                    [rider_id, week.first.isoformat(), date_str])
    per = {r['logDate']: r['u'] for r in rows}
    return {'today': round(per.get(date_str, 0), 1), 'week': round(sum(per.values()), 1), 'goal': week_goal, 'days': sum(1 for u in per.values() if u > 0),
            'label': week.label}


# ── Day summary ───────────────────────────────────────────────────────

@bp.route('/api/day/<date_str>')
def day_log(date_str):
    rider_id = whose.rider_id()
    entries = query_db('''
        SELECT id, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits, servingG, quantity,
               barcode, mealType, source, brand, imageUrl, nutriScoreGrade
        FROM FoodLog WHERE riderId=? AND logDate=? ORDER BY createdAt ASC
    ''', [rider_id, date_str])
    water_row = query_db(
        'SELECT COALESCE(SUM(ml),0) as total, MAX(id) as lastId FROM HydrationLog WHERE riderId=? AND logDate=?',
        [rider_id, date_str], one=True,
    )
    water_ml   = int(water_row['total'])  if water_row else 0
    last_water = water_row['lastId']      if water_row else None
    garmin_row = query_db(
        'SELECT totalCalories, activeCalories FROM GarminDaily WHERE date=?',
        [date_str], one=True,
    )
    garmin_total  = garmin_row['totalCalories']  if garmin_row else None
    garmin_active = garmin_row['activeCalories'] if garmin_row else None
    from services import health
    device_total, device_label = health.device_burn(rider_id, date_str) or (None, None)   # Garmin's total, else Apple Health's
    from services import goal_model
    ride_cal = goal_model.activity_calories(rider_id, date_str)   # every sport: rides, walks, runs, ...

    goals = _get_goals()
    bmr   = goals.get('bmr')

    # Burn calculation priority:
    #   1. Manual BMR + today's ride calories (always current, no sync lag)
    #   2. Garmin daily total (comprehensive but up to 2h stale)
    #   3. Ride calories only
    est = goal_model.day_burn(rider_id, date_str)
    if est:
        burned, burn_source = est
    elif bmr:
        burned      = int(bmr) + ride_cal
        burn_source = 'BMR + rides' if ride_cal else 'BMR (resting)'
    elif device_total:
        burned      = device_total
        burn_source = device_label
    elif ride_cal:
        burned      = ride_cal
        burn_source = 'rides'
    else:
        burned      = None
        burn_source = None

    alcohol = _alcohol_summary(rider_id, date_str, goals.get('alcohol_week') or 14)
    return jsonify({
        'alcohol':       alcohol,
        'entries':       _annotate_food_rows(entries),
        'water_ml':      water_ml,
        'last_water_id': last_water,
        'ride_calories': ride_cal,
        'garmin_total':  garmin_total,
        'garmin_active': garmin_active,
        'burned':        burned,
        'burn_source':   burn_source,
        'goals':         goals,
        'weight':        _weight_snapshot(rider_id, date_str),
    })


# ── Recent foods ──────────────────────────────────────────────────────

def _per_100g(calories, protein, carbs, fat, grams):
    """The figures per 100 g of a food whose figures are for `grams` of it. A FoodLog row's servingG is the whole entry's weight, as its figures
    are, with the quantity already in both."""
    if not grams:
        return {}
    scale = 100 / grams
    return {
        'kcal_per_100g':    calories * scale if calories is not None else None,
        'protein_per_100g': protein  * scale if protein  is not None else None,
        'carbs_per_100g':   carbs    * scale if carbs    is not None else None,
        'fat_per_100g':     fat      * scale if fat      is not None else None,
    }


def _saved_images():
    """{nameKey: imageUrl} for every photo the user has chosen — applies to similar names in future."""
    return {x['nameKey']: x['imageUrl'] for x in query_db('SELECT nameKey, imageUrl FROM FoodImage')}


def _annotate_food_rows(rows):
    """Adds verified/nutri_score_label/tags to raw FoodLog rows — shared by
    the day view and /api/recent so both render the same badges/thumbnails."""
    overridden_barcodes = {
        r['barcode'] for r in query_db('SELECT barcode FROM FoodOverride')
    }
    results = []
    saved_images = _saved_images()
    memo = {}
    for r in rows:
        item = dict(r)
        item.pop('createdAt', None)
        if not item.get('imageUrl'):
            item['imageUrl'] = saved_images.get(name_key(item.get('foodName') or ''))
        for col in _PER_100G:           # show what we already know of it, so the card matches what will be logged
            if col in item and item[col] is None:
                item[col] = _saved_nutrient(col, item.get('barcode'), item.get('foodName'),
                                            item.get('servingG'), item.get('calories'), memo)
        item['verified'] = (item.get('barcode') in overridden_barcodes) or item.get('source') in ('manual', 'custom_food', 'favourite')
        per100 = _per_100g(item.get('calories'), item.get('protein'), item.get('carbs'), item.get('fat'),
                            item.get('servingG'))
        item['nutri_score_label'] = nutri_score_label(item.get('nutriScoreGrade'))
        item['tags'] = nutrient_tags(
            kcal_per_100g=per100.get('kcal_per_100g'),
            protein_per_100g=per100.get('protein_per_100g'),
            fat_per_100g=per100.get('fat_per_100g'),
        )
        results.append(item)
    return results


@bp.route('/api/recent')
def recent_foods():
    rider_id  = whose.rider_id()
    meal_type = request.args.get('meal_type')
    offset    = int(request.args.get('offset', 0))
    limit     = int(request.args.get('limit', 20))

    rows = query_db('''
        SELECT foodName, barcode, brand, calories, protein, carbs, fat, fibre, satFat, salt, servingG,
               quantity, mealType, imageUrl, nutriScoreGrade, source, createdAt
        FROM FoodLog
        WHERE riderId=? AND calories IS NOT NULL AND COALESCE(source,'') != 'imported_total'
        ORDER BY createdAt ASC
    ''', [rider_id])

    # Per meal: dinner shows what you've had for dinner, breakfast what you've had for breakfast, etc.
    # A meal with no history yet falls back to everything so the list is never empty.
    fallback = False
    if meal_type:
        in_meal = [r for r in rows if (r['mealType'] or 'uncategorised') == meal_type]
        if in_meal:
            rows = in_meal
        else:
            fallback = True

    groups = {}
    for r in rows:
        key = (r['foodName'] or '').strip().lower()
        if not key:
            continue
        g = groups.setdefault(key, {'freq': 0, 'mealCounts': {}, 'latest': None})
        g['freq'] += 1
        mt = r['mealType'] or 'uncategorised'
        g['mealCounts'][mt] = g['mealCounts'].get(mt, 0) + 1
        g['latest'] = r  # rows are ASC, so the last write wins == most recent

    now = date.today()
    scored = []
    for key, g in groups.items():
        latest = g['latest']
        try:
            days_since = max(0, (now - date.fromisoformat(latest['createdAt'][:10])).days)
        except (ValueError, TypeError):
            days_since = 999
        recency_score = 5.0 / (days_since + 1)
        top_meal = max(g['mealCounts'].items(), key=lambda kv: kv[1])[0]
        meal_boost = 3.0 if meal_type and top_meal == meal_type else 0.0
        score = g['freq'] + recency_score + meal_boost
        scored.append((score, latest))

    scored.sort(key=lambda x: x[0], reverse=True)
    page = scored[offset:offset + limit]
    results = _annotate_food_rows([r for _, r in page])

    return jsonify({'items': results, 'hasMore': offset + limit < len(scored), 'fallback': fallback})


# ── Favourites (Go-Tos) ─────────────────────────────────────────────────

def _favourite_dict(row):
    item = dict(row)
    per100 = _per_100g(row['calories'], row['protein'], row['carbs'], row['fat'], row['servingG'])
    item['verified'] = True
    item['nutri_score_label'] = None
    item['tags'] = nutrient_tags(
        kcal_per_100g=per100.get('kcal_per_100g'),
        protein_per_100g=per100.get('protein_per_100g'),
        fat_per_100g=per100.get('fat_per_100g'),
    )
    return item


@bp.route('/api/favourites', methods=['GET'])
def list_favourites():
    rider_id = whose.rider_id()
    rows = query_db(
        'SELECT * FROM FoodFavourite WHERE riderId=? ORDER BY foodName COLLATE NOCASE ASC',
        [rider_id],
    )
    return jsonify([_favourite_dict(r) for r in rows])


@bp.route('/api/favourites', methods=['POST'])
def add_favourite():
    d = request.get_json(silent=True) or {}
    rider_id = whose.rider_id()
    name = (d.get('foodName') or '').strip()
    if not name:
        return jsonify({'error': 'foodName required'}), 400
    bad = _bad_numbers(d, ('calories', 'protein', 'carbs', 'fat', 'satFat', 'salt', 'servingG'))
    if bad:
        return jsonify({'error': f'{bad} must be a number between 0 and 100000'}), 400

    existing = query_db(
        'SELECT id FROM FoodFavourite WHERE riderId=? AND ('
        '  (barcode IS NOT NULL AND barcode=?) OR LOWER(TRIM(foodName))=?'
        ')',
        [rider_id, d.get('barcode'), name.lower()], one=True,
    )
    if existing:
        return jsonify({'ok': True, 'id': existing['id'], 'alreadyExists': True})

    db = get_db()
    cur = db.execute('''
        INSERT INTO FoodFavourite (riderId, barcode, foodName, brand, calories, protein, carbs, fat, satFat, salt, servingG, imageUrl)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', [
        rider_id, d.get('barcode'), name, d.get('brand'),
        d.get('calories'), d.get('protein'), d.get('carbs'), d.get('fat'), d.get('satFat'), d.get('salt'),
        d.get('servingG'), d.get('imageUrl'),
    ])
    db.commit()
    return jsonify({'ok': True, 'id': cur.lastrowid}), 201


@bp.route('/api/favourites/<int:fav_id>', methods=['DELETE'])
def delete_favourite(fav_id):
    db = get_db()
    db.execute('DELETE FROM FoodFavourite WHERE id=?', [fav_id])
    db.commit()
    return jsonify({'ok': True})


# ── My Foods (custom, barcode-less) ──────────────────────────────────────
# Stored as per-100g values, same shape as an OFF product, so they slot into
# the same search/serving-picker flow as scanned/searched foods.

_MY_FOOD_NUMBERS = ('kcal_per_100g', 'protein_per_100g', 'carbs_per_100g', 'fat_per_100g', 'fibre_per_100g', 'sat_fat_per_100g', 'salt_per_100g', 'serving_g')


def _custom_food_dict(row):
    item = dict(row)
    item['barcode'] = None
    item['kcal_per_100g']    = row['calories']
    item['protein_per_100g'] = row['protein']
    item['carbs_per_100g']   = row['carbs']
    item['fat_per_100g']     = row['fat']
    item['fibre_per_100g']   = row['fibre100g']
    item['sat_fat_per_100g'] = row['satFat100g']
    item['salt_per_100g']    = row['salt100g']
    item['serving_g']        = row['servingG']
    item['image_url']        = row['imageUrl']
    item['verified'] = True
    item['nutri_score_label'] = None
    item['tags'] = nutrient_tags(
        kcal_per_100g=row['calories'], protein_per_100g=row['protein'], fat_per_100g=row['fat'], fibre_per_100g=row['fibre100g'],
        sat_fat_per_100g=row['satFat100g'], salt_per_100g=row['salt100g'],
    )
    return item


@bp.route('/api/my-foods', methods=['GET'])
def list_custom_foods():
    rider_id = whose.rider_id()
    rows = query_db(
        'SELECT * FROM CustomFood WHERE riderId=? ORDER BY name COLLATE NOCASE ASC',
        [rider_id],
    )
    return jsonify([_custom_food_dict(r) for r in rows])


@bp.route('/api/my-foods', methods=['POST'])
def create_custom_food():
    """A food of the athlete's own, per 100 g. With a client_id (the apps') a retry after a lost reply makes no second one."""
    d = request.get_json(silent=True) or {}
    rider_id = whose.rider_id()
    name = str(d.get('name') or '').strip()
    bad = _bad_numbers(d, _MY_FOOD_NUMBERS)
    if not name or bad:
        return jsonify({'error': f'{bad} must be a number between 0 and 100000' if bad else 'name required'}), 400
    cid, op_key = d.get('client_id'), None
    if cid:
        op_key, prev = _claim_client_op('my_food', rider_id, cid)
        if prev:
            return jsonify({'ok': True, 'id': prev['entryId'], 'duplicate': True})
    db = get_db()
    cur = db.execute('''
        INSERT INTO CustomFood (riderId, name, brand, calories, protein, carbs, fat, fibre100g, satFat100g, salt100g, servingG, imageUrl)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', [
        rider_id, name, d.get('brand'),
        d.get('kcal_per_100g'), d.get('protein_per_100g'), d.get('carbs_per_100g'), d.get('fat_per_100g'),
        d.get('fibre_per_100g'), d.get('sat_fat_per_100g'), d.get('salt_per_100g'), d.get('serving_g'), d.get('image_url'),
    ])
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'my_food', ?)", [op_key, cur.lastrowid])
    db.commit()
    return jsonify({'ok': True, 'id': cur.lastrowid}), 201


@bp.route('/api/my-foods/<int:food_id>', methods=['PUT'])
def update_custom_food(food_id):
    """Every field, but for the fibre, saturated fat and salt when they aren't sent: Edit food has no boxes for them, and they stay as they were."""
    d = request.get_json(silent=True) or {}
    name = str(d.get('name') or '').strip()
    bad = _bad_numbers(d, _MY_FOOD_NUMBERS)
    if not name or bad:
        return jsonify({'error': f'{bad} must be a number between 0 and 100000' if bad else 'name required'}), 400
    old = query_db('SELECT fibre100g, satFat100g, salt100g FROM CustomFood WHERE id=?', [food_id], one=True)
    if not old:
        return jsonify({'error': 'That food is no longer in My Foods'}), 404
    kept = [d[k] if k in d else old[col] for k, col in (('fibre_per_100g', 'fibre100g'), ('sat_fat_per_100g', 'satFat100g'), ('salt_per_100g', 'salt100g'))]
    db = get_db()
    db.execute('''
        UPDATE CustomFood SET name=?, brand=?, calories=?, protein=?, carbs=?, fat=?, fibre100g=?, satFat100g=?, salt100g=?, servingG=?, imageUrl=?
        WHERE id=?
    ''', [
        name, d.get('brand'),
        d.get('kcal_per_100g'), d.get('protein_per_100g'), d.get('carbs_per_100g'), d.get('fat_per_100g'),
        *kept, d.get('serving_g'), d.get('image_url'), food_id,
    ])
    db.commit()
    return jsonify({'ok': True})


@bp.route('/api/my-foods/<int:food_id>', methods=['DELETE'])
def delete_custom_food(food_id):
    db = get_db()
    db.execute('DELETE FROM CustomFood WHERE id=?', [food_id])
    db.commit()
    return jsonify({'ok': True})


# ── Saved meals ───────────────────────────────────────────────────────

@bp.route('/api/saved-meals', methods=['GET'])
def list_saved_meals():
    meals = query_db('SELECT id, name, createdAt FROM SavedMeal ORDER BY name ASC')
    result = []
    for m in meals:
        items = query_db(
            'SELECT id, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt, servingG, barcode '
            'FROM SavedMealItem WHERE mealId=? ORDER BY id',
            [m['id']],
        )
        result.append({
            'id':        m['id'],
            'name':      m['name'],
            'createdAt': m['createdAt'],
            'items':     [dict(i) for i in items],
            'totalCal':  round(sum(i['calories'] or 0 for i in items)),
        })
    return jsonify(result)


@bp.route('/api/saved-meals', methods=['POST'])
def create_saved_meal():
    """Foods kept together under a name. With a client_id (the apps') a retry after a lost reply makes no second one."""
    d = request.get_json(silent=True) or {}
    name  = str(d.get('name') or 'Saved Meal').strip()[:100]
    items = d.get('items') or []
    if not items:
        return jsonify({'error': 'No items provided'}), 400
    if not isinstance(items, list) or any(not isinstance(i, dict) or not str(i.get('foodName') or '').strip() for i in items):
        return jsonify({'error': 'every item needs a foodName'}), 400
    for i in items:
        bad = _bad_numbers(i, ('calories', 'protein', 'carbs', 'fat', 'fibre', 'sugar', 'satFat', 'salt', 'servingG'))
        if bad:
            return jsonify({'error': f'{bad} must be a number between 0 and 100000'}), 400
    cid, op_key = d.get('client_id'), None
    if cid:
        op_key, prev = _claim_client_op('saved_meal', whose.rider_id(), cid)
        if prev:
            return jsonify({'id': prev['entryId'], 'name': name, 'duplicate': True})
    db = get_db()
    cur = db.execute('INSERT INTO SavedMeal (name) VALUES (?)', [name])
    meal_id = cur.lastrowid
    for item in items:
        db.execute('''
            INSERT INTO SavedMealItem (mealId, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt, servingG, barcode)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', [
            meal_id, item['foodName'],
            item.get('calories'), item.get('protein'), item.get('carbs'),
            item.get('fat'), item.get('fibre'), item.get('sugar'), item.get('satFat'), item.get('salt'), item.get('servingG'), item.get('barcode'),
        ])
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'saved_meal', ?)", [op_key, meal_id])
    db.commit()
    return jsonify({'id': meal_id, 'name': name}), 201


@bp.route('/api/saved-meals/<int:meal_id>', methods=['DELETE'])
def delete_saved_meal(meal_id):
    db = get_db()
    db.execute('DELETE FROM SavedMealItem WHERE mealId=?', [meal_id])
    db.execute('DELETE FROM SavedMeal WHERE id=?', [meal_id])
    db.commit()
    return '', 204


@bp.route('/api/saved-meals/<int:meal_id>/log', methods=['POST'])
def log_saved_meal(meal_id):
    """Every food of a saved meal as a diary entry of its own, `scale` times the amounts. With a client_id (the apps' queue) a retry logs nothing
    twice, as /api/log: the whole meal and the note of its id go in together."""
    d         = request.get_json(silent=True) or {}
    rider_id  = whose.rider_id()
    date_str  = d.get('date')
    meal_type = d.get('meal_type') or 'uncategorised'
    if not _valid_date(date_str):
        return jsonify({'error': 'a valid date (YYYY-MM-DD) is required'}), 400
    if _bad_numbers(d, ('scale',), hi=100) or d.get('scale') == 0:
        return jsonify({'error': 'scale must be a number above 0, up to 100'}), 400
    scale = float(d.get('scale') or 1)
    cid, op_key = d.get('client_id'), None
    if cid:                                    # before looking for the meal: it may have been deleted since the first try logged it
        op_key, prev = _claim_client_op('food', rider_id, cid)
        if prev:
            return jsonify({'ok': True, 'id': prev['entryId'], 'duplicate': True})
    items = query_db(
        'SELECT * FROM SavedMealItem WHERE mealId=? ORDER BY id', [meal_id]
    )
    if not items:
        get_db().rollback()                    # lets go of the claim's lock
        return jsonify({'error': 'Meal not found or empty'}), 404
    first_id = None
    db = get_db()
    for item in items:
        kcal = (item['calories'] * scale) if item['calories'] else None
        db.execute('''
            INSERT INTO FoodLog
                (riderId, logDate, barcode, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt,
                 servingG, quantity, mealType, source, alcoholUnits)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 'saved_meal', ?)
        ''', [
            rider_id, date_str, item['barcode'], item['foodName'],
            (item['calories'] * scale) if item['calories'] else None,
            (item['protein']  * scale) if item['protein']  else None,
            (item['carbs']    * scale) if item['carbs']    else None,
            (item['fat']      * scale) if item['fat']      else None,
            (item['fibre']    * scale) if item['fibre']    else None,
            (item['sugar']    * scale) if item['sugar']    else None,
            (item['satFat']   * scale) if item['satFat'] is not None else None,
            (item['salt']     * scale) if item['salt']   is not None else None,
            (item['servingG'] * scale) if item['servingG'] else None,
            meal_type, _saved_units(item['foodName'], kcal),
        ])
        first_id = first_id or db.execute('SELECT last_insert_rowid()').fetchone()[0]
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'food', ?)", [op_key, first_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'id': first_id})


# ── Copy day ──────────────────────────────────────────────────────────

@bp.route('/api/copy-day', methods=['POST'])
def copy_day():
    """A day's entries, or one meal's (`meal_type`), copied to another day. `count` says how many, 0 when nothing was logged there. With a
    client_id (the apps' queue) a retry copies nothing twice, as /api/log; one that found nothing isn't kept, so it may find something later."""
    d         = request.get_json(silent=True) or {}
    from_date = d.get('from_date')
    to_date   = d.get('to_date')
    meal_type = d.get('meal_type')
    rider_id  = whose.rider_id()
    if not _valid_date(from_date) or not _valid_date(to_date):
        return jsonify({'error': 'valid dates (YYYY-MM-DD) to copy from and to are required'}), 400
    cid, op_key = d.get('client_id'), None
    if cid:
        op_key, prev = _claim_client_op('food', rider_id, cid)
        if prev:
            return jsonify({'ok': True, 'id': prev['entryId'], 'duplicate': True})
    if meal_type:
        entries = query_db(
            "SELECT * FROM FoodLog WHERE riderId=? AND logDate=? AND COALESCE(mealType, 'uncategorised')=?",
            [rider_id, from_date, meal_type],
        )
    else:
        entries = query_db(
            'SELECT * FROM FoodLog WHERE riderId=? AND logDate=?',
            [rider_id, from_date],
        )
    if not entries:
        get_db().rollback()                    # lets go of the claim's lock
        return jsonify({'ok': True, 'count': 0})
    first_id = None
    db = get_db()
    for e in entries:
        db.execute('''
            INSERT INTO FoodLog
                (riderId, logDate, barcode, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits,
                 servingG, quantity, mealType, source, brand, imageUrl, nutriScoreGrade)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'copied', ?, ?, ?)
        ''', [
            rider_id, to_date, e['barcode'], e['foodName'],
            e['calories'], e['protein'], e['carbs'], e['fat'], e['fibre'], e['sugar'], e['satFat'], e['salt'], e['alcoholUnits'],
            e['servingG'], e['quantity'],
            e['mealType'] if e['mealType'] else 'uncategorised',
            e['brand'], e['imageUrl'], e['nutriScoreGrade'],
        ])
        first_id = first_id or db.execute('SELECT last_insert_rowid()').fetchone()[0]
    if cid:
        db.execute("INSERT OR IGNORE INTO ClientOp (clientId, kind, entryId) VALUES (?, 'food', ?)", [op_key, first_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'id': first_id, 'count': len(entries)})


# ── Food overrides ────────────────────────────────────────────────────

@bp.route('/api/override', methods=['POST'])
def save_override():
    """The food card's Save corrections: per-100 g values for a barcode. Fibre, saturated fat and salt it doesn't send stay as they were."""
    d       = request.get_json()
    barcode = (d.get('barcode') or '').strip()
    if not barcode:
        return jsonify({'error': 'barcode required'}), 400
    db = get_db()
    db.execute('''
        INSERT INTO FoodOverride
            (barcode, name, brand, kcal100g, protein100g, carbs100g, fat100g, fibre100g, satFat100g, salt100g, servingG,
             imageUrl, nutriScoreGrade, updatedAt)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(barcode) DO UPDATE SET
            name=excluded.name, brand=excluded.brand,
            kcal100g=excluded.kcal100g, protein100g=excluded.protein100g,
            carbs100g=excluded.carbs100g, fat100g=excluded.fat100g,
            fibre100g=COALESCE(excluded.fibre100g, fibre100g), satFat100g=COALESCE(excluded.satFat100g, satFat100g),
            salt100g=COALESCE(excluded.salt100g, salt100g),
            servingG=excluded.servingG, imageUrl=excluded.imageUrl,
            nutriScoreGrade=excluded.nutriScoreGrade, updatedAt=datetime('now')
    ''', [
        barcode, d.get('name'), d.get('brand'),
        d.get('kcal_per_100g'), d.get('protein_per_100g'),
        d.get('carbs_per_100g'), d.get('fat_per_100g'), d.get('fibre_per_100g'), d.get('sat_fat_per_100g'), d.get('salt_per_100g'),
        d.get('serving_g'), d.get('image_url'), d.get('nutri_score_grade'),
    ])
    db.commit()
    return jsonify({'ok': True})


# ── Weekly summary ────────────────────────────────────────

@bp.route('/week')
@bp.route('/week/<date_str>')
def week_index(date_str=None):
    return render_template('nutrition_week.html')


@bp.route('/api/week/<date_str>')
def week_log(date_str):
    """The diary's week holding date_str: a calendar week in either counting mode, starting on the rider's chosen day (services/periods)."""
    from datetime import datetime, timedelta
    from services import periods
    rider_id = whose.rider_id()
    week_start = periods.for_request().week_start

    d = datetime.fromisoformat(date_str)
    first = periods.week_first(d.date(), week_start)

    days = []
    goals = _get_goals()
    bmr = goals.get('bmr')

    for i in range(7):
        date = datetime.combine(first + timedelta(days=i), datetime.min.time())
        date_iso = date.strftime('%Y-%m-%d')
        dow_name = date.strftime('%a')

        # Food
        food = query_db(
            'SELECT COALESCE(SUM(calories),0) as cal, COALESCE(SUM(protein),0) as p, '
            'COALESCE(SUM(carbs),0) as c, COALESCE(SUM(fat),0) as f '
            'FROM FoodLog WHERE riderId=? AND logDate=?',
            [rider_id, date_iso], one=True
        )
        eaten = int(food['cal']) if food else 0
        protein = float(food['p'] or 0) if food else 0
        carbs = float(food['c'] or 0) if food else 0
        fat = float(food['f'] or 0) if food else 0

        # Water
        water = query_db(
            'SELECT COALESCE(SUM(ml),0) as total FROM HydrationLog WHERE riderId=? AND logDate=?',
            [rider_id, date_iso], one=True
        )
        water_ml = int(water['total']) if water else 0

        # Burn
        from services import goal_model
        ride_cal = goal_model.activity_calories(rider_id, date_iso)   # every sport: rides, walks, runs, ...

        from services import health
        device = health.device_burn(rider_id, date_iso)   # Garmin's total, else Apple Health's
        garmin_total = device[0] if device else None

        est = goal_model.day_burn(rider_id, date_iso)
        if est:
            burned = est[0]
        elif bmr:
            burned = int(bmr) + ride_cal
        elif garmin_total:
            burned = garmin_total
        elif ride_cal:
            burned = ride_cal
        else:
            burned = None

        net = (eaten - burned) if burned else None

        days.append({
            'date': date_iso,
            'dow': dow_name,
            'eaten': eaten,
            'burned': burned,
            'net': net,
            'goal': goals.get('cal'),
            'vs_goal': (eaten - goals['cal']) if goals.get('cal') and eaten else None,
            'protein': round(protein, 1),
            'carbs': round(carbs, 1),
            'fat': round(fat, 1),
            'water_ml': water_ml,
            'has_data': eaten > 0 or water_ml > 0 or (burned and burned > int(bmr or 0)),
            'has_activity': ride_cal > 0
        })

    # Weekly totals — only include days up to and including today with actual logged data
    from datetime import date as date_class
    today = date_class.today()
    past_days = [d for d in days if d['date'] <= today.isoformat() and d['has_data']]

    total_eaten = sum(d['eaten'] for d in past_days)
    total_burned = sum(d['burned'] or 0 for d in past_days)
    total_net = total_eaten - total_burned if total_burned else None

    return jsonify({
        'days': days,
        'goals': goals,
        'week_start': first.isoformat(),
        'totals': {
            'eaten': total_eaten,
            'burned': total_burned,
            'net': total_net,
            'goal': (goals.get('cal') or 0) * len(past_days) or None,
            'vs_goal': (total_eaten - goals['cal'] * len(past_days)) if goals.get('cal') and past_days else None,
            'protein': round(sum(d['protein'] for d in past_days), 1),
            'carbs': round(sum(d['carbs'] for d in past_days), 1),
            'fat': round(sum(d['fat'] for d in past_days), 1),
            'water_ml': sum(d['water_ml'] for d in past_days)
        }
    })


# ── Weight tracking ──────────────────────────────────────────────────

@bp.route('/weight')
def weight_graph_page():
    return render_template('nutrition_weight_graph.html')


@bp.route('/weight/backfill')
def weight_backfill_page():
    return render_template('nutrition_weight_backfill.html')


@bp.route('/api/weight/settings', methods=['GET'])
def get_weight_settings():
    return jsonify(_weight_settings())


@bp.route('/api/weight/settings', methods=['POST'])
def save_weight_settings():
    d = request.get_json(silent=True) or {}
    try:
        alpha = float(d.get('emaAlpha') or 0.1)
    except (TypeError, ValueError):
        alpha = -1
    if not (0 < alpha <= 1) or (d.get('dietStartDate') and not _valid_date(d.get('dietStartDate'))) \
            or _bad_numbers(d, ('goalWeightKg',), hi=MAX_SANE_KG):
        return jsonify({'error': 'emaAlpha must be in (0,1], dietStartDate a real date, goalWeightKg a possible weight'}), 400
    db = get_db()
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    db.execute('''
        UPDATE Settings SET nutritionWeightUnit=?, nutritionWeightEmaAlpha=?, dietStartDate=?
        WHERE id=1
    ''', [
        d.get('unit', 'stlb'),
        float(d.get('emaAlpha') or 0.1),
        d.get('dietStartDate') or None,
    ])
    if 'goalWeightKg' in d:
        db.execute('UPDATE Settings SET goalWeightKg=? WHERE id=1', [float(d['goalWeightKg']) if d.get('goalWeightKg') else None])
    if 'milestoneLines' in d:
        db.execute('UPDATE Settings SET weightMilestoneLines=? WHERE id=1', [1 if d['milestoneLines'] else 0])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True})


@bp.route('/api/weight/target', methods=['POST'])
def save_weight_target():
    """The dated target on the weight graph (services/weight_target.py): {unit: 'kg', kg} or {stone, lb}, date and label (optional). It
    replaces the one there is."""
    from services import weight_target
    d = request.get_json(silent=True) or {}
    try:
        try:
            kg = d.get('kg') if d.get('unit') == 'kg' else stone_lb_to_kg(d.get('stone') or 0, d.get('lb') or 0)
        except (TypeError, ValueError):
            kg = None
        target = weight_target.clean(kg, d.get('date'), d.get('label'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    db = get_db()
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    weight_target.save(db, *target)
    db.commit()
    return jsonify({'ok': True})


@bp.route('/api/weight/target', methods=['DELETE'])
def delete_weight_target():
    from services import weight_target
    db = get_db()
    weight_target.save(db, None, None, None)
    db.commit()
    return jsonify({'ok': True})


@bp.route('/api/weight', methods=['POST'])
def log_weight():
    d = request.get_json()
    rider_id = whose.rider_id()
    date_str = d.get('date')
    if not _valid_date(date_str):
        return jsonify({'error': 'a valid date (YYYY-MM-DD) is required'}), 400

    try:
        if d.get('unit') == 'kg':
            weight_kg = float(d['kg'])
        else:
            weight_kg = stone_lb_to_kg(d.get('stone') or 0, d.get('lb') or 0)
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': 'invalid weight'}), 400

    if not (MIN_SANE_KG <= weight_kg <= MAX_SANE_KG):
        return jsonify({'error': f'weight must be between {MIN_SANE_KG} and {MAX_SANE_KG} kg'}), 400

    existing = query_db(
        'SELECT id, weightKg, source FROM WeightLog WHERE riderId=? AND logDate=?',
        [rider_id, date_str], one=True,
    )
    if existing and not d.get('force'):
        # id + source included so an automatic caller (the phone app) can decide whether to defer to what's already here
        # rather than push over it -- see routes/nutrition.py CLAUDE.md note and headwind-android's Repo.push().
        return jsonify({'exists': True, 'existingKg': round(existing['weightKg'], 2), 'id': existing['id'], 'source': existing['source']})

    db = get_db()
    if existing:
        db.execute('UPDATE WeightLog SET weightKg=?, source=? WHERE id=?',
                   [weight_kg, d.get('source', 'manual'), existing['id']])
        entry_id = existing['id']
    else:
        cur = db.execute(
            'INSERT INTO WeightLog (riderId, logDate, weightKg, source) VALUES (?, ?, ?, ?)',
            [rider_id, date_str, weight_kg, d.get('source', 'manual')],
        )
        entry_id = cur.lastrowid
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'id': entry_id, 'weightKg': round(weight_kg, 2)})


@bp.route('/api/weight/<int:entry_id>', methods=['DELETE'])
def delete_weight(entry_id):
    db = get_db()
    db.execute('DELETE FROM WeightLog WHERE id=?', [entry_id])
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True})


@bp.route('/api/weight/refresh', methods=['POST'])
def weight_refresh():
    """Pull the latest scale readings from Home Assistant (throttled) — called when the app is opened."""
    from services import homeassistant
    return jsonify({'changed': homeassistant.refresh(homeassistant.import_rider())})


@bp.route('/api/metrics')
def body_metrics():
    """Body-composition series (body fat, etc.) from Home Assistant for the same window as the weight graph."""
    from services.homeassistant import TARGETS
    rider_id = whose.rider_id()
    period = request.args.get('period', 'M').upper()
    end_date = date.fromisoformat(request.args['end']) if request.args.get('end') else date.today()
    if period == 'ALL':                                 # all of it: from the rider's first measurement, however old
        first = query_db('SELECT MIN(logDate) d FROM BodyMetric WHERE riderId=?', [rider_id], one=True)
        start_date = date.fromisoformat(str(first['d'])[:10]) if first and first['d'] else end_date
    else:
        start_date = end_date - timedelta(days=WEIGHT_PERIOD_DAYS.get(period, 30))
    rows = query_db('''
        SELECT logDate, metric, value, unit FROM BodyMetric
        WHERE riderId=? AND logDate BETWEEN ? AND ? ORDER BY logDate ASC
    ''', [rider_id, start_date.isoformat(), end_date.isoformat()])
    out = {}
    for row in rows:
        m = out.setdefault(row['metric'], {'metric': row['metric'], 'label': TARGETS.get(row['metric'], (row['metric'],))[0],
                                           'unit': row['unit'] or '', 'points': []})
        m['points'].append({'date': row['logDate'], 'value': row['value']})
    return jsonify(list(out.values()))


@bp.route('/api/weight/graph')
def weight_graph_data():
    return jsonify(weight_graph(whose.rider_id(), request.args.get('period', 'M'), request.args.get('end')))


def weight_graph(rider_id, period='M', end_param=None):
    """The Weight page's graph for a period (W, M, 3M, 6M, Y or ALL) ending on end_param (today when None): weigh-ins, the trend line, the
    change over the period, the milestone lines and the dated target (services/weight_target.load), if there is one. Also the phone's
    (GET /api/v1/weight)."""
    from services import tz, weighin, weight_target
    period = (period or 'M').upper()
    entries = _all_weight_entries(rider_id)
    settings = _weight_settings()
    unit = settings['unit']
    diet_start = settings['dietStartDate']

    if not entries:
        return {
            'raw': [], 'trend': [], 'unit': unit, 'dietStartDate': diet_start,
            'periodStart': None, 'periodEnd': None, 'summary': None, 'milestones': [],
            'target': weight_target.load({}, tz.today()), 'verdict': None,
        }

    today = date.today()
    end_date = date.fromisoformat(end_param) if end_param else today
    if period == 'ALL':
        start_date = entries[0][0]
    else:
        start_date = end_date - timedelta(days=WEIGHT_PERIOD_DAYS.get(period, 30))

    trend_end = max(end_date, entries[-1][0], today)
    trend_map = compute_trend(entries, alpha=settings['emaAlpha'], end_date=trend_end)

    sources = {x['logDate']: x for x in query_db('SELECT logDate, source, sourceDetail FROM WeightLog WHERE riderId=?', [rider_id])}
    # changeKg is against the previous weigh-in overall, so the oldest row in the window still gets one
    raw_points = []
    for i, (d, w) in enumerate(entries):
        if not start_date <= d <= end_date:
            continue
        src = sources[d.isoformat()]
        raw_points.append({
            'date': d.isoformat(), 'kg': round(w, 2), 'source': src['source'], 'sourceDetail': src['sourceDetail'],
            'scale': is_scale_reading(src['source'], src['sourceDetail']),
            'trendKg': round(trend_map[d], 2) if d in trend_map else None,
            'changeKg': round(w - entries[i - 1][1], 2) if i else None,
        })
    trend_points = [
        {'date': d.isoformat(), 'kg': round(t, 2)}
        for d, t in sorted(trend_map.items()) if start_date <= d <= end_date
    ]

    def trend_on_or_after(target):
        candidates = [(d, t) for d, t in trend_map.items() if d >= target]
        return min(candidates, key=lambda x: x[0])[1] if candidates else None

    def trend_on_or_before(target):
        candidates = [(d, t) for d, t in trend_map.items() if d <= target]
        return max(candidates, key=lambda x: x[0])[1] if candidates else None

    period_start_trend = trend_on_or_after(start_date)
    period_end_trend = trend_on_or_before(end_date)

    diet_start_date, diet_start_trend = None, None
    if diet_start:
        try:
            diet_start_date = date.fromisoformat(diet_start)
            diet_start_trend = trend_on_or_after(diet_start_date)
        except ValueError:
            pass

    summary = None
    if period_start_trend is not None and period_end_trend is not None:
        change_period = period_end_trend - period_start_trend
        days_span = max(1, (end_date - start_date).days)
        summary = {
            'changeKg':     round(change_period, 2),
            'periodDays':   days_span,
            'weeklyRateKg': round(change_period / days_span * 7, 3),
        }
        if diet_start_trend is not None:
            change_diet = period_end_trend - diet_start_trend
            diet_days = max(1, (end_date - diet_start_date).days)
            summary['changeSinceDietStartKg'] = round(change_diet, 2)
            summary['dietWeeklyRateKg']       = round(change_diet / diet_days * 7, 3)

    # lines below the diet start (or the heaviest ever): every stone for stlb, every 5 kg for kg. The chart draws only those in view.
    all_weights = [w for _, w in entries]
    metric = unit == 'kg'
    milestones = [
        {'kg': round(k, 2), 'label': f'-{n * KG_MILESTONE_STEP}kg' if metric else f'-{n}st'}
        for n, k in enumerate(weight_milestones(diet_start_trend or max(all_weights), min(all_weights),
                                                KG_MILESTONE_STEP if metric else KG_PER_STONE), start=1)
    ]

    return {
        'raw':           raw_points,
        'trend':         trend_points,
        'unit':          unit,
        'dietStartDate': diet_start,
        'periodStart':   start_date.isoformat(),
        'periodEnd':     end_date.isoformat(),
        'summary':       summary,
        'milestones':    milestones,
        'target':        weight_target.load(trend_map, tz.today()),
        'verdict':       weighin.verdict(get_db(), rider_id, entries, trend_map, unit, tz.today()),
    }


@bp.route('/api/weight/backfill/preview', methods=['POST'])
def weight_backfill_preview():
    rider_id = whose.rider_id()
    if 'file' in request.files:
        text = request.files['file'].read().decode('utf-8', errors='replace')
    else:
        text = (request.get_json(silent=True) or {}).get('text', '')

    rows = parse_backfill_rows(text)
    existing_dates = {
        r['logDate'] for r in query_db('SELECT logDate FROM WeightLog WHERE riderId=?', [rider_id])
    }
    for row in rows:
        row['duplicate'] = bool(row.get('date')) and not row.get('error') and row['date'] in existing_dates
    return jsonify({'rows': rows})


@bp.route('/api/weight/backfill/confirm', methods=['POST'])
def weight_backfill_confirm():
    d = request.get_json()
    rider_id = whose.rider_id()
    rows = d.get('rows', [])
    db = get_db()
    imported, skipped = 0, 0
    for row in rows:
        date_str  = row.get('date')
        weight_kg = row.get('weightKg')
        if not date_str or weight_kg is None:
            continue
        existing = query_db(
            'SELECT id FROM WeightLog WHERE riderId=? AND logDate=?',
            [rider_id, date_str], one=True,
        )
        if existing:
            if not row.get('overwrite'):
                skipped += 1
                continue
            db.execute('UPDATE WeightLog SET weightKg=?, source=? WHERE id=?',
                       [weight_kg, 'backfill', existing['id']])
        else:
            db.execute(
                'INSERT INTO WeightLog (riderId, logDate, weightKg, source) VALUES (?, ?, ?, ?)',
                [rider_id, date_str, weight_kg, 'backfill'],
            )
        imported += 1
    db.commit()
    _mqtt_nutrition()
    return jsonify({'ok': True, 'imported': imported, 'skipped': skipped})
