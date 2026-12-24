"""Floating calorie/macro goals: a target that moves only as your WEIGHT does.

  BMR (Mifflin-St Jeor, from current weight/height/age/sex)
    x activity factor (derived from the daily step goal — 8k steps is ~1.35)
    + a FIXED allowance for exercise (a typical week's burn of the sports picked / 7 — a setting, not what you did this week)
  = estimated daily burn (TDEE)
    - deficit for the chosen loss rate (1 lb/week = 500 kcal/day)
    - a set amount from a date, if there is one (cut_of)
  = calorie goal, held at 1.1 x BMR at the lowest so you are never asked to eat at resting burn.

A heavy or missed training day never changes the goal; as weight falls, BMR falls and the goal steps down slowly.

Macros follow: protein by body weight, fat as a share of calories, carbs take the remainder.
"""
import logging
from datetime import date, datetime, timedelta

from database import get_db, query_db
from services.dates import day_month_year

log = logging.getLogger(__name__)

DEFAULT_RIDE_KCAL_WEEK = 3500   # net calories from a typical week of exercise (Settings.rideKcalWeek, "Typical exercise"), until one is set
FLOOR_X_BMR = 1.1
MAX_CUT = 1000                   # kcal a day: the most that can be taken off the worked-out goal (cut_of)
SUGGEST_WEEKS = 8                # the weeks of the chosen sports' calories the typical week is offered from (suggest_exercise_kcal)


def activity_from_steps(steps):
    """Everyday-movement multiplier from the daily step goal: 5k ~ 1.30, 8k ~ 1.35, 12k ~ 1.43."""
    return round(min(1.6, max(1.2, 1.2 + 0.019 * (steps or 8000) / 1000)), 3)
PROTEIN_G_PER_KG = 1.55
FAT_SHARE = 0.25
KCAL_PER_LB_WEEK = 500


def _today():
    from services import tz
    return tz.today()


def age_on(birth, day):
    """Whole years from a date of birth (a date) to day: one more on the birthday itself. Someone born on 29 February has it on 1 March."""
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def parse_birth_date(v):
    """A date from 'YYYY-MM-DD', or None."""
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def ensure_schema(db):
    """Settings.calGoalTrim and calGoalTrimFrom, the cut (cut_of). They are upstream's own names for the same thing, so a database from its
    rewrite (0.8 onwards) has them, and what was saved there counts here; an amount or date that couldn't be saved here is cleared. Does not
    commit."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    for col, kind in (('calGoalTrim', 'INTEGER'), ('calGoalTrimFrom', 'TEXT')):
        if col not in have:
            db.execute(f'ALTER TABLE Settings ADD COLUMN {col} {kind}')
    for trim, start in db.execute('SELECT calGoalTrim, calGoalTrimFrom FROM Settings WHERE calGoalTrim IS NOT NULL OR calGoalTrimFrom IS NOT NULL').fetchall():
        if not isinstance(trim, int) or not 0 < trim <= MAX_CUT or (start and not parse_birth_date(start)):
            db.execute('UPDATE Settings SET calGoalTrim=NULL, calGoalTrimFrom=NULL')


def cut_of(s):
    """The set amount off the calorie goal from a date, from a Settings row: {'kcal', 'from' (None: from the start), 'active' (the date has come)},
    or None. It comes off the goal as it's worked out (_working), and only there: the goal in Settings.nutritionCalGoal, which everything else
    reads, has it in already."""
    if not s.get('calGoalTrim'):
        return None
    start = parse_birth_date(s.get('calGoalTrimFrom'))
    return {'kcal': s['calGoalTrim'], 'from': start.isoformat() if start else None, 'active': start is None or start <= _today()}


def cut_now(p):
    """The kcal a day a profile's cut takes off today: 0 without one, or before its date."""
    return p['cut']['kcal'] if p['cut'] and p['cut']['active'] else 0


def _or_default(v, default):
    """None means unset; an explicit 0 (maintenance, no-ride allowance) is a real value, not a default."""
    return default if v is None else v


SEDENTARY = 1.2                  # the everyday-movement multiplier with no steps counted (activity_from_steps' floor)


def profile(rider_id=None):
    """The figures the calorie goals are worked out from. With rider_id, that rider's feature switches count: with Steps off
    (services/features.py) the goals count the exercise allowance only, so everyday movement is the sedentary multiplier, not one from the step goal, and
    steps_counted is False."""
    s = query_db('SELECT sex, birthDate, birthDateGuessed, birthYear, heightCm, lossLbPerWeek, stepGoal, goalAuto, rideKcalWeek, exerciseSports, '
                 'calGoalTrim, calGoalTrimFrom FROM Settings WHERE id=1', one=True)
    s = dict(s) if s else {}
    from services import favourites
    steps = True
    if rider_id is not None:
        from services import features
        steps = features.on('steps', rider_id)
    born = parse_birth_date(s.get('birthDate'))
    by = s.get('birthYear')
    return {
        'sex': s.get('sex') or '',
        'age': age_on(born, _today()) if born else ((_today().year - by) if by else None),
        'birth_date': born.isoformat() if born else None,
        'birth_date_guessed': bool(born and s.get('birthDateGuessed')),     # 1 January of the year the old age field gave: ask for the real date
        'height_cm': s.get('heightCm'),
        'activity': activity_from_steps(s.get('stepGoal') or 8000) if steps else SEDENTARY,
        'steps_counted': steps,
        'loss_lb_week': _or_default(s.get('lossLbPerWeek'), 1.5),
        'step_goal': s.get('stepGoal') or 8000,
        'ride_kcal_week': _or_default(s.get('rideKcalWeek'), DEFAULT_RIDE_KCAL_WEEK),     # the typical week's exercise, whatever the sports
        'exercise_sports': favourites.parse_set(s.get('exerciseSports')),                 # None: every sport
        'auto': bool(s.get('goalAuto')),
        'cut': cut_of(s),
    }


def suggest_exercise_kcal(rider_id, keys, today=None):
    """A typical week's exercise calories, offered for the allowance: the activities of these sports (services/favourites.parse_set, None for
    every sport) over the SUGGEST_WEEKS weeks to yesterday, net of the resting burn during them when the BMR is known (as day_burn counts them),
    a week's average to the nearest 50. None when none of them has calories."""
    from services import favourites
    today = today or _today()
    first, last = today - timedelta(days=7 * SUGGEST_WEEKS), today - timedelta(days=1)
    rows = query_db('SELECT sportType, calories, movingTime FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? '
                    'AND calories > 0', [rider_id, first.isoformat(), last.isoformat()])
    rows = [r for r in rows if favourites.covers(keys, r['sportType'])]
    if not rows:
        return None
    p, kg = profile(rider_id), current_weight_kg(rider_id)
    bmr = bmr_mifflin(kg, p['height_cm'], p['age'], p['sex']) if (p['sex'] and p['age'] and p['height_cm'] and kg) else 0
    net = sum(max(0.0, r['calories'] - bmr * (r['movingTime'] or 0) / 86400) for r in rows)
    return int(round(net / SUGGEST_WEEKS / 50) * 50)


def current_weight_kg(rider_id):
    """Average of the last 7 days of weigh-ins (falls back to the latest one) — responsive, unlike the smoothed trend."""
    rows = query_db('SELECT logDate, weightKg FROM WeightLog WHERE riderId=? ORDER BY logDate DESC LIMIT 12', [rider_id])
    if not rows:
        return None
    cutoff = (_today() - timedelta(days=7)).isoformat()
    recent = [r['weightKg'] for r in rows if r['logDate'] >= cutoff]
    return sum(recent) / len(recent) if recent else rows[0]['weightKg']


def bmr_mifflin(kg, cm, age, sex):
    return 10 * kg + 6.25 * cm - 5 * age + (5 if sex == 'male' else -161)


def _working(kg, p, cut=None):
    """The calorie maths for one weight: (bmr, neat, ride/day, tdee, deficit, floor, goal). cut: the kcal a day off it, the one in force now
    (cut_of) when None. deficit is the loss rate's alone."""
    bmr = bmr_mifflin(kg, p['height_cm'], p['age'], p['sex'])
    neat = bmr * p['activity']
    ride_per_day = p['ride_kcal_week'] / 7   # fixed allowance — training more or less this week does not move the goal
    tdee = neat + ride_per_day
    deficit = p['loss_lb_week'] * KCAL_PER_LB_WEEK
    floor = bmr * FLOOR_X_BMR
    if cut is None:
        cut = cut_now(p)
    goal = int(round(max(floor, tdee - deficit - cut) / 10.0) * 10)
    return bmr, neat, ride_per_day, tdee, deficit, floor, goal


def _cut_working(kg, p):
    """The cut (cut_of) with what it does at this weight, whether its date has come or not: taken, the kcal a day that really come off, limited
    when the floor makes that less than was asked for, goal with it, and text, a sentence for the pages and Home Assistant. None without one."""
    c = p['cut']
    if not c:
        return None
    _, _, _, tdee, deficit, floor, goal = _working(kg, p, c['kcal'])
    taken = max(floor, tdee - deficit) - max(floor, tdee - deficit - c['kcal'])
    limited, taken = taken < c['kcal'] - 0.5, int(round(taken))
    held = f'the minimum goal is {floor:,.0f} kcal (1.1 × BMR)'
    if not limited:
        text = f"your goal decreases by {c['kcal']:,} kcal a day"
    elif taken:
        text = f"your goal decreases by only {taken:,} of the {c['kcal']:,} kcal a day, because {held}"
    else:
        text = f"your goal does not decrease by the {c['kcal']:,} kcal a day, because {held}"
    on = day_month_year(date.fromisoformat(c['from'])) if c['from'] else None
    if not c['active']:
        text = f'From {on}, {text}, for a goal of {goal:,}.' + ('' if p['auto'] else (' Your goals do not update automatically, thus select the '
                                                                                      'new goals on that day.'))
    else:
        text = text[0].upper() + text[1:] + (f', since {on}.' if on and not limited else '.')
    return {**c, 'taken': taken, 'limited': limited, 'goal': goal, 'text': text}


def plan(rider_id):
    """Returns the working for this rider (their weight; the profile is still the instance's), or {'error': ...} when a profile field is missing."""
    p = profile(rider_id)
    kg = current_weight_kg(rider_id)
    missing = [k for k, v in (('sex', p['sex']), ('age', p['age']), ('height', p['height_cm']), ('a weigh-in', kg)) if not v]
    if missing:
        return {'error': 'Need ' + ', '.join(missing), 'profile': p}

    bmr, neat, ride_per_day, tdee, deficit, floor, goal = _working(kg, p)
    cut = _cut_working(kg, p)

    protein = int(round(PROTEIN_G_PER_KG * kg / 5.0) * 5)
    fat = int(round(goal * FAT_SHARE / 9))
    carbs = max(0, int(round((goal - protein * 4 - fat * 9) / 4)))
    return {
        'weight_kg': round(kg, 1), 'bmr': round(bmr), 'neat': round(neat), 'rides_per_day': round(ride_per_day), 'rides_week': p['ride_kcal_week'], 'floor': round(floor),
        'tdee': round(tdee), 'deficit': round(deficit), 'goal': goal, 'floored': tdee - deficit - cut_now(p) < floor, 'cut': cut,
        'protein': protein, 'carbs': carbs, 'fat': fat, 'profile': p,
    }


def apply(pl):
    """Write the plan's goals into Settings (BMR too, for the calorie-burn sensors)."""
    db = get_db()
    db.execute('UPDATE Settings SET nutritionCalGoal=?, nutritionProteinGoal=?, nutritionCarbGoal=?, nutritionFatGoal=?, nutritionBmrKcal=? WHERE id=1',
               [pl['goal'], pl['protein'], pl['carbs'], pl['fat'], pl['bmr']])
    db.commit()


def auto_update(rider_id):
    """Daily: if 'adjust automatically' is on and the plan has drifted 20+ kcal from the saved goal, apply it; by any amount on the first check
    since the cut's date came (cut_of). The heartbeat gives the rider."""
    s = query_db('SELECT goalAuto, goalAutoLast, nutritionCalGoal FROM Settings WHERE id=1', one=True)
    if not s or not s['goalAuto']:
        return None
    from services import features
    if rider_id is not None and not features.on('nutrition', rider_id):
        return None                                     # Nutrition off: the goal is left as it is until it's back on
    today = _today().isoformat()
    if s['goalAutoLast'] == today:
        return None
    db = get_db()
    db.execute('UPDATE Settings SET goalAutoLast=? WHERE id=1', [today])
    db.commit()
    pl = plan(rider_id)
    if 'error' in pl:
        return None
    cut = pl['cut']
    begun = cut and cut['active'] and cut['from'] and s['goalAutoLast'] and s['goalAutoLast'] < cut['from']
    if abs(pl['goal'] - (s['nutritionCalGoal'] or 0)) >= (1 if begun else APPLY_DRIFT):
        apply(pl)
        try:
            from services.mqtt import push_update_nutrition
            push_update_nutrition()
        except Exception:
            log.warning('Home Assistant nutrition update after the goal changed failed', exc_info=True)
        return pl
    return None


def day_burn(rider_id, date_iso):
    """Estimated calories burned on a day: everyday movement (BMR x activity) plus that day's activities of every sport
    (rides, walks, runs, ...), net of the resting burn during them. Returns (kcal, source_label) or None if the
    profile isn't filled in yet (callers then fall back to the old BMR/Garmin rules)."""
    p = profile(rider_id)
    kg = current_weight_kg(rider_id)
    if not (p['sex'] and p['age'] and p['height_cm'] and kg):
        return None
    bmr = bmr_mifflin(kg, p['height_cm'], p['age'], p['sex'])
    acts = query_db('SELECT calories, movingTime FROM Activity WHERE riderId=? AND date(startDateLocal)=? AND calories IS NOT NULL',     # every sport
                    [rider_id, date_iso])
    net = sum(max(0.0, (r['calories'] or 0) - bmr * (r['movingTime'] or 0) / 86400) for r in acts)
    return int(round(bmr * p['activity'] + net)), ('daily burn + activity' if acts else 'est. daily burn')


def activity_calories(rider_id, date_iso):
    """Gross kcal of the day's activities, every sport (rides, walks, runs, swims, ...), as the watch or the estimate gave them."""
    r = query_db('SELECT COALESCE(SUM(calories), 0) AS t FROM Activity WHERE riderId=? AND date(startDateLocal)=? AND calories IS NOT NULL',
                 [rider_id, date_iso], one=True)
    return int(r['t']) if r else 0


APPLY_DRIFT = 20   # kcal — auto_update only rewrites the saved goal when the plan has moved this far


def plan_status(rider_id):
    """Everything the 'My plan' and 'Next calorie change' dashboard cards show: the saved goals, why they are what they are,
    and at which (7-day average) weights the goal will next step down — or up, since weight is the only trigger."""
    pl = plan(rider_id)
    if 'error' in pl:
        return {'status': 'error', 'error': pl['error']}
    p = pl['profile']
    s = dict(query_db('SELECT nutritionCalGoal, nutritionProteinGoal, nutritionCarbGoal, nutritionFatGoal, goalAutoLast FROM Settings WHERE id=1', one=True) or {})
    saved = s.get('nutritionCalGoal') or pl['goal']
    kg = pl['weight_kg']
    LB = 2.20462

    def goal_at(w):
        return _working(w, p)[6]

    def walk(direction, limit=3):
        """Successive weights (lb) at which the plan moves >= APPLY_DRIFT from the goal in force, stepping 0.05 kg at a time."""
        out, base, w = [], saved, kg
        for _ in range(int(60 / 0.05)):
            w += direction * 0.05
            if w < 40 or len(out) >= limit:
                break
            g = goal_at(w)
            if (g - base) * direction >= APPLY_DRIFT:
                out.append({'lb': round(w * LB, 1), 'away_lb': round(abs(w - kg) * LB, 1), 'goal': g})
                base = g
        return out

    downs = walk(-1)
    ups = walk(+1, 1)
    rate = None
    try:
        from services import insights
        rate = insights.weight_rate_kg_per_week(rider_id)
    except Exception:
        log.debug('Weight rate for the goal model failed', exc_info=True)
    loss_lb_wk = round(-rate * LB, 2) if rate is not None else None
    for d in downs:
        d['days'] = round(d['away_lb'] / loss_lb_wk * 7) if loss_lb_wk and loss_lb_wk > 0.05 else None
    return {
        'status': 'ok', 'auto': p['auto'], 'saved_goal': saved, 'plan_goal': pl['goal'],
        'protein': s.get('nutritionProteinGoal'), 'carbs': s.get('nutritionCarbGoal'), 'fat': s.get('nutritionFatGoal'),
        'weight_lb': round(kg * LB, 1), 'bmr': pl['bmr'], 'neat': pl['neat'], 'rides_per_day': pl['rides_per_day'], 'rides_week': pl['rides_week'],
        'tdee': pl['tdee'], 'deficit': pl['deficit'], 'floor': pl['floor'], 'floored': pl['floored'], 'cut': pl['cut'],
        'step_goal': p['step_goal'], 'activity': p['activity'], 'loss_lb_week': p['loss_lb_week'],
        'last_check': s.get('goalAutoLast'), 'rate_lb_wk': loss_lb_wk, 'drift': APPLY_DRIFT,
        'next_down': downs, 'next_up': ups[0] if ups else None,
    }
