import json
import os
import logging
from services import streams as _streams

log = logging.getLogger(__name__)

# Cache of last-published state values (uid -> value string).
# Only sensors whose value changes get re-published; if nothing changes
# the broker is not contacted at all, keeping HA recorder writes minimal.
_last_state: dict = {}
_last_name: dict = {}       # uid -> the name last published, which follows the rider's week (services/periods)

# Outage tracking so the background heartbeat backs off instead of retrying
# an unreachable broker every cycle. Event-driven pushes always attempt.
_fail_count = 0
_next_retry = 0.0
_BACKOFF_STEPS = (60, 300, 900)  # seconds

# Each Headwind on a broker has a prefix of its own for its topics, unique ids, device and entity ids (`sensor.<prefix>_<uid>`): chosen when
# MQTT is first saved, 'bike_tracker' on an install that had a broker before it could be chosen, or HEADWIND_MQTT_PREFIX
# (services/mqtt_prefix.py). HEADWIND_MQTT_NUTRITION=0 publishes only the ride sensors.
# Read lazily (functions, not module constants) so the env file loaded by config.py and a prefix changed in Settings are always in effect.
from services import mqtt_prefix as _mqtt_prefix
_DEFAULT_PREFIX = _mqtt_prefix.LEGACY
_RIDE_ONLY_NUTRITION_UIDS = {'nutrition_training_weekly', 'nutrition_ride_months', 'nutrition_ride_years', 'nutrition_ride_route', 'nutrition_ride_segments', 'nutrition_run_stats', 'nutrition_run_route', 'nutrition_run_segments',        # the Riding charts live in this list
                             'nutrition_steps_today', 'nutrition_steps_goal', 'nutrition_steps_avg_7d',   # steps (phone / watch / manual)
                             'nutrition_steps_source', 'nutrition_recovery_history'}


def _prefix():
    return _mqtt_prefix.current()


_cache_prefix = None         # the prefix _last_state, _last_name and _taken_down were kept under


def _follow_prefix():
    """Forget what was published when the prefix has changed since (Settings → Home Assistant, in another process maybe): under the new one,
    every sensor is new, so the next push sends them all."""
    global _cache_prefix
    p = _prefix()
    if p != _cache_prefix:
        _last_state.clear()
        _last_name.clear()
        _taken_down.clear()
        _cache_prefix = p


def _device():
    p = _prefix()
    return {
        "identifiers": [p],
        "name": os.environ.get('HEADWIND_MQTT_NAME') or ('Headwind' if p == _DEFAULT_PREFIX else 'Headwind ' + p.replace('headwind_', '').replace('_', ' ').title()),
        "model": "Headwind",
        "manufacturer": "Headwind",
    }


def _nutrition_sensors():
    if os.environ.get('HEADWIND_MQTT_NUTRITION', '1') == '0':
        return [s for s in NUTRITION_SENSORS if s[0] in _RIDE_ONLY_NUTRITION_UIDS]
    return NUTRITION_SENSORS

SENSORS = [
    # (uid, friendly_name, icon, unit_of_measurement)
    # ── Lifetime totals ──────────────────────────────────────────
    ("total_rides",              "Total Rides",              "mdi:bike",                "rides"),
    ("total_distance_mi",        "Total Distance",            "mdi:map-marker-distance", "mi"),
    ("total_elevation_ft",       "Total Elevation",           "mdi:elevation-rise",      "ft"),
    ("total_calories",           "Total Calories",            "mdi:fire",                "kcal"),
    ("total_time_hours",         "Total Moving Time",         "mdi:clock-outline",       "h"),
    ("everests_climbed",         "Everests Climbed",          "mdi:mountain",            None),
    ("laps_of_earth",            "Laps of Earth",             "mdi:earth",               "laps"),
    # ── Last ride ────────────────────────────────────────────────
    ("last_ride_name",           "Last Ride Name",            "mdi:tag-outline",         None),
    ("last_ride_date",           "Last Ride Date",            "mdi:calendar",            None),
    ("last_ride_sport",          "Last Ride Sport",           "mdi:run",                 None),
    ("last_ride_distance_mi",    "Last Ride Distance",        "mdi:map-marker-distance", "mi"),
    ("last_ride_moving_time",    "Last Ride Moving Time",     "mdi:clock-outline",       None),
    ("last_ride_elevation_ft",   "Last Ride Elevation",       "mdi:elevation-rise",      "ft"),
    ("last_ride_avg_speed_mph",  "Last Ride Avg Speed",       "mdi:speedometer",         "mph"),
    ("last_ride_avg_hr",         "Last Ride Avg Heart Rate",  "mdi:heart-pulse",         "bpm"),
    ("last_ride_avg_watts",      "Last Ride Avg Power",       "mdi:lightning-bolt",      "W"),
    ("last_ride_calories",       "Last Ride Calories",        "mdi:fire",                "kcal"),
    # ── Every sport (the totals and last ride above count rides only) ──
    ("total_activities",         "Total Activities",          "mdi:medal-outline",       "activities"),
    ("total_training_hours",     "Total Training Time",       "mdi:timer-outline",       "h"),
    ("week_activities",          "Activities This Week",      "mdi:calendar-week",       "activities"),
    ("week_training_hours",      "Training This Week",        "mdi:timer-sand",          "h"),
    ("week_training_calories",   "Training Calories This Week", "mdi:fire",              "kcal"),
    ("week_ride_distance_mi",    "Ride Distance This Week",   "mdi:bike",                "mi"),
    ("week_foot_distance_mi",    "On Foot Distance This Week", "mdi:walk",               "mi"),
    ("week_swim_distance_m",     "Swim Distance This Week",   "mdi:swim",                "m"),
    ("last_activity_name",       "Last Activity Name",        "mdi:tag-outline",         None),
    ("last_activity_sport",      "Last Activity Sport",       "mdi:run",                 None),
    ("last_activity_date",       "Last Activity Date",        "mdi:calendar",            None),
    # ── Trophy case ──────────────────────────────────────────────
    ("badges_earned",            "Badges Earned",             "mdi:trophy",              "badges"),
    ("badges_total",             "Total Badges",              "mdi:trophy-outline",      "badges"),
]

GARMIN_SENSORS = [
    # (uid, friendly_name, icon, unit_of_measurement)
    ("garmin_body_battery", "Recovery Body Battery", "mdi:battery-heart-variant", "%"),
    ("garmin_readiness",    "Recovery Headwind Readiness", "mdi:gauge",            None),
    ("garmin_resting_hr",   "Recovery Resting HR",   "mdi:heart-pulse",           "bpm"),
    ("garmin_hrv",          "Recovery HRV",           "mdi:heart-flash",           "ms"),
    ("garmin_sleep_hours",  "Recovery Sleep",         "mdi:sleep",                 "h"),
    ("garmin_sleep_score",  "Recovery Sleep Score",   "mdi:star-circle",           None),
    ("garmin_steps",        "Recovery Daily Steps",   "mdi:walk",                  "steps"),
    ("garmin_stress",       "Recovery Stress",        "mdi:head-dots-horizontal",  None),
]

FIBRE_GOAL_G = 30   # UK recommendation; no fibre field on the Goals screen yet
SUGAR_GOAL_G = 50   # a limit on total sugars, used when none is set on the Goals screen
SAT_FAT_GOAL_G = 20  # limits, the UK reference intakes, used when none is set on the Goals screen (routes/nutrition.SAT_FAT_LIMIT_G, SALT_LIMIT_G)
SALT_GOAL_G = 6

# Meals as logged in Headwind (key -> label). Each gets a sensor for each of _MEAL_METRICS.
NUTRITION_MEALS = [
    ("breakfast", "Breakfast"), ("lunch", "Lunch"), ("dinner", "Dinner"),
    ("snacks", "Snacks"), ("ride_fuel", "Ride Fuel"), ("recovery", "Recovery"),
]
_MEAL_METRICS = [  # (suffix, label, icon, unit)
    ("calories", "Calories", "mdi:food",        "kcal"),
    ("protein",  "Protein",  "mdi:food-steak",  "g"),
    ("carbs",    "Carbs",    "mdi:bread-slice", "g"),
    ("fat",      "Fat",      "mdi:oil",         "g"),
    ("fibre",    "Fibre",    "mdi:grain",       "g"),
    ("sugar",    "Sugar",    "mdi:cube-outline", "g"),
    ("sat_fat",  "Saturated Fat", "mdi:cheese",  "g"),
    ("salt",     "Salt",     "mdi:shaker-outline", "g"),
]

NUTRITION_SENSORS = [
    # (uid, friendly_name, icon, unit_of_measurement)
    # ── Day totals ───────────────────────────────────────────────
    ("nutrition_calories_eaten",     "Nutrition Calories Eaten",     "mdi:food",              "kcal"),
    ("nutrition_calories_burned",    "Nutrition Calories Burned",    "mdi:fire",              "kcal"),
    ("nutrition_calories_net",       "Nutrition Calories Net",       "mdi:scale-balance",     "kcal"),
    ("nutrition_calories_remaining", "Nutrition Calories Remaining", "mdi:target",            "kcal"),
    ("nutrition_protein_g",          "Nutrition Protein",            "mdi:food-steak",        "g"),
    ("nutrition_protein_remaining",  "Nutrition Protein Remaining",  "mdi:target",            "g"),
    ("nutrition_carbs_g",            "Nutrition Carbs",              "mdi:bread-slice",       "g"),
    ("nutrition_carbs_remaining",    "Nutrition Carbs Remaining",    "mdi:target",            "g"),
    ("nutrition_fat_g",              "Nutrition Fat",                "mdi:oil",               "g"),
    ("nutrition_fat_remaining",      "Nutrition Fat Remaining",      "mdi:target",            "g"),
    ("nutrition_fibre_g",            "Nutrition Fibre",              "mdi:grain",             "g"),
    ("nutrition_fibre_remaining",   "Nutrition Fibre Remaining",    "mdi:target",            "g"),
    ("nutrition_sugar_g",            "Nutrition Sugar",              "mdi:cube-outline",      "g"),
    ("nutrition_sugar_remaining",    "Nutrition Sugar Remaining",    "mdi:target",            "g"),
    ("nutrition_sat_fat_g",          "Nutrition Saturated Fat",      "mdi:cheese",            "g"),
    ("nutrition_sat_fat_remaining",  "Nutrition Saturated Fat Remaining", "mdi:target",       "g"),
    ("nutrition_salt_g",             "Nutrition Salt",               "mdi:shaker-outline",    "g"),
    ("nutrition_salt_remaining",     "Nutrition Salt Remaining",     "mdi:target",            "g"),
    ("nutrition_alcohol_today",      "Nutrition Alcohol Today",      "mdi:glass-mug-variant", "units"),
    ("nutrition_alcohol_week",       "Nutrition Alcohol Week",       "mdi:glass-mug-variant", "units"),
    ("nutrition_alcohol_remaining",  "Nutrition Alcohol Remaining",  "mdi:target",            "units"),
    ("nutrition_water_ml",           "Nutrition Water",              "mdi:water",             "ml"),
    # ── Goals (from Headwind's Goals screen) ─────────────────────
    ("nutrition_calories_goal",      "Nutrition Calories Goal",      "mdi:flag-checkered",    "kcal"),
    ("nutrition_protein_goal",       "Nutrition Protein Goal",       "mdi:flag-checkered",    "g"),
    ("nutrition_carbs_goal",         "Nutrition Carbs Goal",         "mdi:flag-checkered",    "g"),
    ("nutrition_fat_goal",           "Nutrition Fat Goal",           "mdi:flag-checkered",    "g"),
    ("nutrition_fibre_goal",         "Nutrition Fibre Goal",         "mdi:flag-checkered",    "g"),
    ("nutrition_sugar_goal",         "Nutrition Sugar Goal",         "mdi:flag-checkered",    "g"),
    ("nutrition_sat_fat_goal",       "Nutrition Saturated Fat Goal", "mdi:flag-checkered",    "g"),
    ("nutrition_salt_goal",          "Nutrition Salt Goal",          "mdi:flag-checkered",    "g"),
    ("nutrition_alcohol_goal",       "Nutrition Alcohol Goal",       "mdi:flag-checkered",    "units"),
    ("nutrition_water_goal",         "Nutrition Water Goal",         "mdi:flag-checkered",    "ml"),
    ("nutrition_garmin_last_sync",   "Nutrition Garmin Last Sync",   "mdi:watch-import",      None),
    ("nutrition_garmin_status",      "Nutrition Garmin Status",      "mdi:watch-variant",     None),
    ("nutrition_steps_today",        "Nutrition Steps Today",        "mdi:shoe-print",        "steps"),
    ("nutrition_steps_source",       "Nutrition Steps Source",       "mdi:source-branch",     None),
    ("nutrition_garmin_watch_sync",  "Nutrition Garmin Watch Sync",  "mdi:watch-import",      None),
    ("nutrition_steps_goal",         "Nutrition Steps Goal",         "mdi:flag-checkered",    "steps"),
    ("nutrition_steps_avg_7d",       "Nutrition Steps 7 Day Average", "mdi:shoe-print",       "steps"),
    ("nutrition_calorie_pct",        "Nutrition Calorie Progress",   "mdi:percent",           "%"),
    ("nutrition_water_pct",          "Nutrition Water Progress",     "mdi:water-percent",     "%"),
    # ── Chart data for the HA dashboard: state is a content hash, the series live in the attributes ──
    ("nutrition_weight_history",    "Nutrition Weight History",     "mdi:chart-line",        None),
    ("nutrition_diary_history",     "Nutrition Diary History",      "mdi:chart-bar",         None),
    ("nutrition_recovery_history",  "Nutrition Recovery History",   "mdi:heart-pulse",       None),
    ("nutrition_reality_check",     "Nutrition Reality Check",      "mdi:scale-balance",     None),
    ("nutrition_goal_projection",   "Nutrition Goal Projection",    "mdi:flag-checkered",    None),
    ("nutrition_plan",              "Nutrition Plan",               "mdi:clipboard-text",    None),
    ("nutrition_activity_weekly",   "Nutrition Activity Weekly",    "mdi:chart-timeline-variant", None),
    ("nutrition_activity_status",   "Nutrition Activity Status",    "mdi:chart-line-variant", None),
    ("nutrition_ride_months",       "Nutrition Ride Months",        "mdi:calendar-month",    None),
    ("nutrition_ride_years",        "Nutrition Ride Years",         "mdi:calendar-range",    None),
    ("nutrition_ride_route",        "Nutrition Ride Route",         "mdi:map-marker-path",   None),      # last ride's track + the segments it crossed
    ("nutrition_ride_segments",     "Nutrition Ride Segments",      "mdi:flag-checkered",    None),      # that ride's segment efforts + every segment's best
    ("nutrition_run_stats",         "Nutrition Run Stats",          "mdi:run-fast",          None),      # best times, totals, weekly volume, recent runs
    ("nutrition_run_route",         "Nutrition Run Route",          "mdi:map-marker-path",   None),      # latest run's track (+ the run segments it crossed)
    ("nutrition_run_segments",      "Nutrition Run Segments",       "mdi:flag-checkered",    None),      # that run's run-segment efforts
    ("nutrition_training_weekly",   "Nutrition Training Weekly",    "mdi:chart-bar-stacked", None),      # every sport: 12 weeks of time and distance by kind
    # ── Weight (trend is Headwind's smoothed figure; the raw scale reading is already in HA) ──
    ("nutrition_weight_trend_kg",    "Nutrition Weight Trend",       "mdi:scale-bathroom",    "kg"),
    ("nutrition_weight_rate_kg_wk",  "Nutrition Weight Change per Week", "mdi:trending-down", "kg"),
] + [
    # ── Per meal ─────────────────────────────────────────────────
    (f"nutrition_{mk}_{suffix}", f"Nutrition {ml} {label}", icon, unit)
    for mk, ml in NUTRITION_MEALS for suffix, label, icon, unit in _MEAL_METRICS
]

# Chart data: the state is a content hash, the series are in the attributes
HISTORY_UIDS = {"nutrition_weight_history", "nutrition_diary_history", "nutrition_recovery_history", "nutrition_reality_check", "nutrition_goal_projection", "nutrition_plan", "nutrition_activity_weekly", "nutrition_ride_months", "nutrition_ride_years", "nutrition_ride_route", "nutrition_ride_segments", "nutrition_run_stats", "nutrition_run_route", "nutrition_run_segments", "nutrition_training_weekly"}
# A number with nothing to measure it in still gets a line graph and long-term statistics in Home Assistant (state_class below)
UNITLESS_NUMBERS = {"everests_climbed", "garmin_readiness", "garmin_sleep_score", "garmin_stress"}
# What a numeric sensor publishes when it has no reading: Home Assistant's MQTT sensor takes "None" as no value and shows it as unknown,
# where the text "unknown" on a sensor with a unit is an error in its log
NO_VALUE = "None"


# Distances, climbs and speeds stay in mi, ft and mph (their ids say so, and dashboards read them), but tagged as a distance or a speed so Home
# Assistant can show each in km, m or km/h: the entity's settings offer the units once it has a device class. Their unit never changes, so
# nothing recorded under them is lost.
DEVICE_CLASSES = {'mi': 'distance', 'ft': 'distance', 'm': 'distance', 'mph': 'speed'}


_ROLLING_NAMES = (('This Week', 'Past 7 Days'), ('Alcohol Week', 'Alcohol Past 7 Days'))


def _named(sensor_list, rid):
    """sensor_list with each name saying what the rider's week is (services/periods): "Activities This Week", or "Activities Past 7 Days" when
    they count the past 7 days. Only the name: the entity id comes from the uid, so automations keep working when the setting changes."""
    from services import periods
    if periods.prefs(rid).mode != periods.ROLLING:
        return list(sensor_list)
    out = []
    for uid, name, icon, unit in sensor_list:
        for a, b in _ROLLING_NAMES:
            name = name.replace(a, b)
        out.append((uid, name, icon, unit))
    return out


def _discovery(uid, name, icon, unit):
    """(config_topic, state_topic, config_json) for one sensor."""
    p = _prefix()
    state_topic  = f"homeassistant/sensor/{p}_{uid}/state"
    config_topic = f"homeassistant/sensor/{p}_{uid}/config"
    config = {"name": name, "state_topic": state_topic,
              "unique_id": f"{p}_{uid}", "icon": icon, "device": _device()}
    if p != _DEFAULT_PREFIX:
        config["default_entity_id"] = f"sensor.{p}_{uid}"      # predictable entity ids for a second instance
    if unit:
        config["unit_of_measurement"] = unit
    if unit in DEVICE_CLASSES:
        config["device_class"] = DEVICE_CLASSES[unit]
    if uid in ("nutrition_garmin_last_sync", "nutrition_garmin_watch_sync"):
        config["device_class"] = "timestamp"
    if uid in HISTORY_UIDS:
        config["json_attributes_topic"] = f"homeassistant/sensor/{p}_{uid}/attributes"
    elif unit or uid in UNITLESS_NUMBERS:
        config["state_class"] = "measurement"       # a line graph and long-term statistics in Home Assistant, not a bar of values
    return config_topic, state_topic, json.dumps(config)


_GENERIC_RIDE_NAMES = {'', 'ride', 'activity', 'ride activity', 'cycling', 'new ride', 'morning ride', 'afternoon ride', 'evening ride', 'lunch ride', 'night ride'}


def ride_summary(act, rider_name, segment_prs=0, ytd=None):
    """(title, message) for the "ride added" push: a readable title and a few lines of stats. `ytd` = (rides, miles, year)."""
    dist_mi = (act.get('distance') or 0) / 1609.344
    secs = int(act.get('movingTime') or 0)
    h, r = divmod(secs, 3600)
    dur = f"{h}h {r // 60:02d}m" if h else f"{r // 60}m"
    hour = None
    try:
        hour = int(str(act.get('startDateLocal') or '')[11:13])
    except ValueError:
        pass
    part = ('Morning' if hour < 12 else 'Afternoon' if hour < 17 else 'Evening') if hour is not None else None
    name = (act.get('name') or '').strip()
    label = name if name.lower() not in _GENERIC_RIDE_NAMES else (f'{part} ride' if part else 'New ride')
    title = f"🚴 {rider_name}: {label} · {dist_mi:.1f} mi"

    lines = []
    speed = (act.get('averageSpeed') or 0) * 2.23694
    top = (act.get('maxSpeed') or 0) * 2.23694
    line = f"{dist_mi:.1f} mi · {dur}"
    if speed:
        # imported ride files store the average in the max-speed field, so only show a top speed that is clearly above the average
        line += f" · {speed:.1f} mph avg" + (f" (top {top:.0f})" if top > speed * 1.08 else '')
    lines.append(line)
    extras = []
    if act.get('totalElevationGain'):
        extras.append(f"⛰ {round(act['totalElevationGain'] * 3.28084):,} ft")
    if act.get('calories'):
        extras.append(f"🔥 {round(act['calories']):,} kcal")
    if extras:
        lines.append(' · '.join(extras))
    body = []
    if act.get('averageHeartrate'):
        body.append(f"❤️ {round(act['averageHeartrate'])} bpm")
    if act.get('averageWatts'):
        body.append(f"⚡ {round(act['averageWatts'])} W")
    if act.get('averageCadence'):
        body.append(f"🦶 {round(act['averageCadence'])} rpm")
    if body:
        lines.append(' · '.join(body))
    if act.get('weatherSummary'):
        lines.append(f"☁️ {act['weatherSummary']}")
    tail = []
    if segment_prs:
        tail.append(f"🏆 {segment_prs} segment PR{'s' if segment_prs != 1 else ''}")
    if ytd and ytd[0]:
        tail.append(f"📅 {ytd[2]}: {round(ytd[1]):,} mi in {ytd[0]} rides")
    if tail:
        lines.append(' · '.join(tail))
    return title, '\n'.join(lines)


def _fmt_duration(secs):
    secs = int(secs or 0)
    h, r = divmod(secs, 3600)
    m, s = divmod(r, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def sensor_rider():
    """Whose figures the sensors show: the instance's owner (whose.owner_rider_id), whoever is signed in. push_update,
    push_update_nutrition and the Settings button ask once and hand it down; nothing below looks a rider up."""
    from services.whose import owner_rider_id
    return owner_rider_id()


def _gather_garmin():
    from database import query_db
    row = query_db(
        'SELECT restingHR, hrv, sleepHours, sleepScore, bodyBattery, steps, stressScore '
        'FROM GarminDaily ORDER BY date DESC LIMIT 1',
        one=True,
    )
    out = dict(row) if row else {}
    from services import health, tz
    from services.whose import owner_rider_id
    now = health.latest_recovery(owner_rider_id())
    if now and now['date'] == tz.today().isoformat():        # an old one says nothing about today
        out['readiness'] = now['readiness']
    return out


def _garmin_state_values(g):
    def v(val):
        return str(val) if val is not None else NO_VALUE
    return {
        "garmin_body_battery": v(g.get('bodyBattery')),
        "garmin_readiness":    v(g.get('readiness')),
        "garmin_resting_hr":   v(g.get('restingHR')),
        "garmin_hrv":          v(g.get('hrv')),
        "garmin_sleep_hours":  v(g.get('sleepHours')),
        "garmin_sleep_score":  v(g.get('sleepScore')),
        "garmin_steps":        v(g.get('steps')),
        "garmin_stress":       v(g.get('stressScore')),
    }


def _gather_nutrition(rid):
    from database import query_db
    from datetime import date, datetime
    from services import tz
    # The box's own timezone may not be the user's; "today" (and so the midnight reset) must follow the diary's dates
    today_d = tz.today()
    today = today_d.isoformat()
    if rid is None:
        return {}
    food = query_db('''
        SELECT COALESCE(SUM(calories),0) as cal, COALESCE(SUM(protein),0) as prot,
               COALESCE(SUM(carbs),0) as carbs, COALESCE(SUM(fat),0) as fat, COALESCE(SUM(fibre),0) as fibre, COALESCE(SUM(sugar),0) as sugar,
               COALESCE(SUM(satFat),0) as sat_fat, COALESCE(SUM(salt),0) as salt
        FROM FoodLog WHERE riderId=? AND logDate=?
    ''', [rid, today], one=True)
    meal_rows = query_db('''
        SELECT COALESCE(NULLIF(mealType,''),'uncategorised') as meal, COALESCE(SUM(calories),0) as cal,
               COALESCE(SUM(protein),0) as prot, COALESCE(SUM(carbs),0) as carbs,
               COALESCE(SUM(fat),0) as fat, COALESCE(SUM(fibre),0) as fibre, COALESCE(SUM(sugar),0) as sugar,
               COALESCE(SUM(satFat),0) as sat_fat, COALESCE(SUM(salt),0) as salt
        FROM FoodLog WHERE riderId=? AND logDate=? GROUP BY meal
    ''', [rid, today])
    meals = {r['meal']: {'calories': r['cal'], 'protein': r['prot'], 'carbs': r['carbs'], 'fat': r['fat'], 'fibre': r['fibre'], 'sugar': r['sugar'],
                         'sat_fat': r['sat_fat'], 'salt': r['salt']}
             for r in meal_rows}
    water = query_db(
        'SELECT COALESCE(SUM(ml),0) as ml FROM HydrationLog WHERE riderId=? AND logDate=?',
        [rid, today], one=True,
    )
    from services import health
    device = health.device_burn(rid, today)          # Garmin's total, else Apple Health's
    settings = query_db(
        'SELECT nutritionCalGoal, nutritionProteinGoal, nutritionCarbGoal, nutritionFatGoal, nutritionWaterGoalMl, nutritionWeightEmaAlpha, nutritionBmrKcal, '
        'nutritionSugarGoal, nutritionAlcoholWeekGoal, nutritionSatFatGoal, nutritionSaltGoal FROM Settings WHERE id=1',
        one=True,
    )
    # Same priority as the Nutrition page (routes/nutrition.py day_log), so HA and Headwind always agree:
    #   1. manual BMR + today's ride calories   2. Garmin daily total   3. ride calories only
    from services import goal_model
    ride_cal = goal_model.activity_calories(rid, today)           # every sport: rides, walks, runs, ...
    bmr = int(settings['nutritionBmrKcal']) if settings and settings['nutritionBmrKcal'] else 0
    est = goal_model.day_burn(rid, today)
    if est:
        burned = est[0]
    elif bmr:
        burned = bmr + ride_cal
    elif device:
        burned = device[0]
    else:
        burned = ride_cal
    eaten  = int(food['cal']) if food else 0

    gl = query_db('SELECT garminLastOk, garminFailCount, garminDeviceSync FROM Settings WHERE id=1', one=True)

    # Steps: goal from Headwind, and the average of the last 7 completed days from Garmin
    steps_goal = (query_db('SELECT stepGoal FROM Settings WHERE id=1', one=True) or {'stepGoal': None})['stepGoal'] or 8000
    from datetime import timedelta as _td

    from services import steps as _steps
    src = _steps.effective_source()

    def best_steps(day_iso):
        """The day's step count from the one chosen source (services/steps.py), and which it was."""
        return _steps.steps_for(rid, day_iso, source=src)

    steps_today, steps_source = best_steps(today)
    past = [best_steps((today_d - _td(days=i)).isoformat())[0] for i in range(1, 8)]
    past = [x for x in past if x]
    steps_avg = round(sum(past) / len(past)) if past else 0

    # Smoothed weight trend + change over the last 7 days (same maths as the weight graph)
    trend_now = rate = None
    try:
        from services.weight_trend import compute_trend
        entries = []
        for w in query_db('SELECT logDate, weightKg FROM WeightLog WHERE riderId=? ORDER BY logDate', [rid]):
            entries.append((date.fromisoformat(w['logDate']), w['weightKg']))
        if entries:
            alpha = (settings['nutritionWeightEmaAlpha'] if settings else None) or 0.1
            tm = compute_trend(entries, alpha=alpha, end_date=today_d)
            trend_now = tm.get(today_d)
            from services import insights
            rate = insights.weight_rate_kg_per_week(rid)   # regression over the raw weigh-ins, not the lagging trend
    except Exception:
        log.warning('Weight trend for Home Assistant failed', exc_info=True)

    return {
        'eaten':        eaten,
        'burned':       burned,
        'net':          eaten - burned,
        'protein':      int(food['prot'])  if food else 0,
        'carbs':        int(food['carbs']) if food else 0,
        'fat':          int(food['fat'])   if food else 0,
        'fibre':        round(food['fibre'], 1) if food else 0,
        'sugar':        round(food['sugar'], 1) if food else 0,
        'sugar_goal':   (settings['nutritionSugarGoal'] if settings else None) or SUGAR_GOAL_G,
        'sat_fat':      round(food['sat_fat'], 1) if food else 0,
        'sat_fat_goal': (settings['nutritionSatFatGoal'] if settings else None) or SAT_FAT_GOAL_G,
        'salt':         round(food['salt'], 2) if food else 0,
        'salt_goal':    (settings['nutritionSaltGoal'] if settings else None) or SALT_GOAL_G,
        'alcohol':      _alcohol(rid, today, (settings['nutritionAlcoholWeekGoal'] if settings else None) or 14),
        'meals':        meals,
        'water_ml':     int(water['ml'])   if water else 0,
        'cal_goal':     settings['nutritionCalGoal']     if settings else None,
        'protein_goal': settings['nutritionProteinGoal'] if settings else None,
        'carbs_goal':   settings['nutritionCarbGoal']    if settings else None,
        'fat_goal':     settings['nutritionFatGoal']     if settings else None,
        'water_goal':   settings['nutritionWaterGoalMl'] if settings else None,
        'history':      _history_payloads(rid),
        'steps_goal':   steps_goal,
        'garmin_last_ok': gl['garminLastOk'] if gl else None,
        'garmin_watch_sync': gl['garminDeviceSync'] if gl else None,
        'steps_today':  steps_today,
        'steps_source': steps_source,
        'garmin_status':  ('failing' if (gl and (gl['garminFailCount'] or 0) >= 1) else ('ok' if gl and gl['garminLastOk'] else 'unknown')),
        'steps_avg_7d': steps_avg,
        'weight_trend': trend_now,
        'weight_rate':  rate,
    }


def _attr_topic(uid):
    return f"homeassistant/sensor/{_prefix()}_{uid}/attributes"


_taken_down: set = set()      # uids removed from Home Assistant because their feature is off, so each removal is sent once per process


def _switched_off(rid, uids):
    """The uids whose feature (services/features.sensor_feature) is off for rid: Recovery off takes its entities out of Home Assistant, and so
    on. None (no rider yet): none."""
    if rid is None:
        return set()
    from services import features
    off = features.off(rid)
    return {u for u in uids if features.sensor_feature(u) in off}


def _removals(uids):
    """The messages that take these entities out of Home Assistant: an empty retained config removes the entity (its history in Home
    Assistant's recorder stays), and empty retained state and attributes leave nothing behind on the broker. Headwind's data is untouched."""
    msgs = []
    for uid in sorted(uids):
        config_topic, state_topic, _ = _discovery(uid, uid, None, None)
        msgs.append({'topic': config_topic, 'payload': '', 'retain': True, 'qos': 1})
        msgs.append({'topic': state_topic, 'payload': '', 'retain': True, 'qos': 1})
        if uid in HISTORY_UIDS:
            msgs.append({'topic': _attr_topic(uid), 'payload': '', 'retain': True, 'qos': 1})
    return msgs


def _take_down(uids, force=False):
    """Removal messages for the uids not yet taken down in this process (all of them with force, the Settings button), and remembers them as
    gone: their last state is forgotten, so switching the feature on again publishes them afresh."""
    todo = set(uids) if force else set(uids) - _taken_down
    for uid in uids:
        _last_state.pop(uid, None)
    _taken_down.update(todo)
    return _removals(todo)


_hist_cache = {'t': 0.0, 'v': {}, 'rid': None}


def _hist_now(rid):
    """rid's history payloads, computed once per publish burst (they are used for both hash and attributes)."""
    import time
    if time.time() - _hist_cache['t'] > 5 or _hist_cache['rid'] != rid:
        _hist_cache['v'] = _history_payloads(rid)
        _hist_cache['t'] = time.time()
        _hist_cache['rid'] = rid
    return _hist_cache['v']


STEP_METRICS = ('steps_phone', 'steps_watch', 'steps_manual', 'steps_health')   # steps_health: Apple Health (services/health)


def _step_days(rid, start_iso):
    """Days (ISO) with step data from anywhere: Garmin rows plus phone / watch / manually logged entries, so a rider
    without a Garmin still gets a steps history."""
    from database import query_db
    rows = query_db(
        'SELECT date AS d FROM GarminDaily WHERE date>=? UNION '
        f"SELECT logDate FROM BodyMetric WHERE riderId=? AND metric IN ({','.join('?' * len(STEP_METRICS))}) AND logDate>=? ORDER BY 1",
        [start_iso, rid, *STEP_METRICS, start_iso])
    return [r['d'] for r in rows]


def _best_steps_for(rid, day_iso, garmin_steps, source=None):
    """The day's step count from the one chosen source (services/steps.py). Kept under its old name for its callers; pass source when calling it for
    many days, so automatic is worked out once."""
    from services import steps
    return int(steps.steps_for(rid, day_iso, garmin_steps, source)[0])



def _thin(points, n):
    """At most n [lat, lng] points (5 dp, ~1 m), keeping the first and last, so a ride's track fits a Home Assistant attribute."""
    pts = [p for p in points if isinstance(p, (list, tuple)) and len(p) >= 2 and p[0] is not None and p[1] is not None]
    if len(pts) > n:
        step = (len(pts) - 1) / (n - 1)
        pts = [pts[round(i * step)] for i in range(n)]
    return [[round(float(p[0]), 5), round(float(p[1]), 5)] for p in pts]


def _ride_route_payloads(rid):
    """{'nutrition_ride_route': ..., 'nutrition_ride_segments': ...} for the rider's latest ride, plus every segment's personal best."""
    from database import get_db, query_db
    out = {}
    act = query_db(f"SELECT id, name, startDateLocal, distance, movingTime, {_streams.sql('Ride')} FROM Ride WHERE riderId=? ORDER BY startDate DESC LIMIT 1", [rid], one=True)
    if not act:
        return {'nutrition_ride_route': {'pts': []}, 'nutrition_ride_segments': {'efforts': [], 'all': []}}
    from services.sports import class_of, class_sql
    cls = class_of(get_db(), act['id'])                         # an e-bike ride's best times and ranks are among e-bike efforts, a pedal ride's among pedal ones
    keep = class_sql(cls, 'a2.sportType', 'b2.kind')
    try:
        ll = (json.loads(act['streams'] or '{}').get('latlng') or {}).get('data') or []
    except Exception:
        ll = []
    from services import privacy_zones
    zones = privacy_zones.hider(get_db(), rid)              # nothing inside the rider's privacy zones goes to Home Assistant
    if zones:
        ll = zones.points(ll)
    efforts = query_db("""SELECT e.segmentId, e.elapsedSecs, e.isPR, s.name, s.distanceM, s.polyline
                          FROM SegmentEffort e JOIN Segment s ON s.id=e.segmentId WHERE e.activityId=? ORDER BY s.name""", [act['id']])
    segs = []
    detail = []
    for e in efforts:
        own = query_db(f"""SELECT e2.elapsedSecs secs, a2.startDateLocal d FROM SegmentEffort e2 JOIN Ride a2 ON a2.id=e2.activityId
                           LEFT JOIN Bike b2 ON b2.id=a2.bikeId WHERE e2.segmentId=? AND a2.riderId=? AND {keep} ORDER BY a2.startDateLocal""", [e['segmentId'], rid])
        times = [o['secs'] for o in own]
        before = [o['secs'] for o in own if o['d'] < act['startDateLocal']]
        best = min(times) if times else e['elapsedSecs']
        detail.append({'n': e['name'], 'secs': e['elapsedSecs'], 'm': round(e['distanceM'] or 0), 'pr': bool(e['isPR']),
                       'best': best, 'prev_best': min(before) if before else None, 'last': before[-1] if before else None,
                       'rank': sorted(times).index(e['elapsedSecs']) + 1, 'tries': len(times)})
        try:
            sp = json.loads(e['polyline'] or '[]')
        except Exception:
            sp = []
        seen = next((g for g in segs if g['n'] == e['name']), None)     # its shape once, however many laps
        if seen:
            seen['pr'] = seen['pr'] or bool(e['isPR'])
        elif sp:
            segs.append({'n': e['name'], 'pr': bool(e['isPR']), 'pts': _thin(zones.points(sp) if zones else sp, 22)})
    allsegs = query_db(f"""SELECT s.id, s.name, s.distanceM, MIN(x.secs) best, COUNT(x.secs) tries, MAX(x.d) last
                           FROM Segment s LEFT JOIN (SELECT e.segmentId sid, e.elapsedSecs secs, a2.startDateLocal d FROM SegmentEffort e
                                                     JOIN Ride a2 ON a2.id=e.activityId LEFT JOIN Bike b2 ON b2.id=a2.bikeId WHERE a2.riderId=? AND {keep}) x ON x.sid=s.id
                           WHERE s.friendId IS NULL AND COALESCE(s.sport, 'ride') = 'ride' GROUP BY s.id ORDER BY s.name""", [rid])
    out['nutrition_ride_route'] = {'id': act['id'], 'name': act['name'], 'date': (act['startDateLocal'] or '')[:10],
                                   'mi': round((act['distance'] or 0) / 1609.344, 1), 'pts': _thin(ll, 140), 'segs': segs}
    out['nutrition_ride_segments'] = {'id': act['id'], 'name': act['name'], 'date': (act['startDateLocal'] or '')[:10], 'efforts': detail,
                                      'all': [{'n': s['name'], 'm': round(s['distanceM'] or 0), 'best': s['best'], 'tries': s['tries'], 'last': (s['last'] or '')[:10]} for s in allsegs]}
    return out


def _history_payloads(rid):
    """{uid: compact JSON} — rider rid's series behind the dashboard charts (weight, diary, recovery)."""
    from database import query_db
    from datetime import date, datetime, timedelta
    from services import tz
    today = tz.today()
    if rid is None:
        return {}
    out = {}

    # weight: every weigh-in (last 180) with its smoothed trend and that day's body fat
    try:
        from services.weight_trend import compute_trend, is_scale_reading
        rows = query_db('SELECT logDate, weightKg, source, sourceDetail FROM WeightLog WHERE riderId=? ORDER BY logDate', [rid])
        entries = [(date.fromisoformat(r['logDate']), r['weightKg']) for r in rows]
        src = {r['logDate']: r for r in rows}
        settings = query_db('SELECT nutritionWeightEmaAlpha, heightCm FROM Settings WHERE id=1', one=True)
        alpha = (settings['nutritionWeightEmaAlpha'] if settings else None) or 0.1
        height_m = ((settings['heightCm'] if settings else None) or 0) / 100
        trend = compute_trend(entries, alpha=alpha, end_date=today) if entries else {}
        fat = {r['logDate']: r['value'] for r in query_db("SELECT logDate, value FROM BodyMetric WHERE riderId=? AND metric='body_fat'", [rid])}
        entries = entries[-180:]
        out['nutrition_weight_history'] = {
            'd': [d.isoformat() for d, _ in entries],
            'w': [round(w, 2) for _, w in entries],
            't': [round(trend[d], 2) if d in trend else None for d, _ in entries],
            'bf': [fat.get(d.isoformat()) for d, _ in entries],
            'bmi': [round(w / height_m ** 2, 1) if height_m else None for _, w in entries],
            'src': [src[d.isoformat()]['source'] or '' for d, _ in entries],
            'scale': [is_scale_reading(src[d.isoformat()]['source'], src[d.isoformat()]['sourceDetail']) for d, _ in entries],
        }
    except Exception:
        out['nutrition_weight_history'] = {'d': [], 'w': [], 't': [], 'bf': [], 'src': [], 'scale': []}

    # diary: last 30 days of daily totals (missing days = 0) + the goals to draw against
    start = today - timedelta(days=29)
    by_day = {r['logDate']: r for r in query_db('''
        SELECT logDate, SUM(calories) k, SUM(protein) p, SUM(carbs) c, SUM(fat) f, SUM(fibre) fi, SUM(sugar) su, SUM(satFat) sf, SUM(salt) sa
        FROM FoodLog WHERE riderId=? AND logDate>=? GROUP BY logDate''', [rid, start.isoformat()])}
    days = [start + timedelta(days=i) for i in range(30)]
    g = query_db('SELECT nutritionCalGoal, nutritionProteinGoal, nutritionCarbGoal, nutritionFatGoal, nutritionSugarGoal, nutritionSatFatGoal, '
                 'nutritionSaltGoal FROM Settings WHERE id=1', one=True)
    out['nutrition_diary_history'] = {
        'd': [d.isoformat() for d in days],
        'k': [round((by_day.get(d.isoformat()) or {'k': 0})['k'] or 0) for d in days],
        'p': [round((by_day.get(d.isoformat()) or {'p': 0})['p'] or 0) for d in days],
        'c': [round((by_day.get(d.isoformat()) or {'c': 0})['c'] or 0) for d in days],
        'f': [round((by_day.get(d.isoformat()) or {'f': 0})['f'] or 0) for d in days],
        'fi': [round((by_day.get(d.isoformat()) or {'fi': 0})['fi'] or 0, 1) for d in days],
        'su': [round((by_day.get(d.isoformat()) or {'su': 0})['su'] or 0, 1) for d in days],
        'sf': [round((by_day.get(d.isoformat()) or {'sf': 0})['sf'] or 0, 1) for d in days],
        'sa': [round((by_day.get(d.isoformat()) or {'sa': 0})['sa'] or 0, 2) for d in days],
        'goal': {'k': g['nutritionCalGoal'] if g else None, 'p': g['nutritionProteinGoal'] if g else None,
                 'c': g['nutritionCarbGoal'] if g else None, 'f': g['nutritionFatGoal'] if g else None,
                 'su': (g['nutritionSugarGoal'] if g else None) or SUGAR_GOAL_G,
                 'sf': (g['nutritionSatFatGoal'] if g else None) or SAT_FAT_GOAL_G, 'sa': (g['nutritionSaltGoal'] if g else None) or SALT_GOAL_G},
    }

    # recovery: last 30 days from Garmin
    start30 = (today - timedelta(days=29)).isoformat()
    gr = {r['date']: dict(r) for r in query_db('''SELECT date, restingHR, hrv, sleepHours, bodyBattery, steps, stressScore FROM GarminDaily
                     WHERE date>=? ORDER BY date''', [start30])}
    days30 = sorted(set(gr) | set(_step_days(rid, start30)))
    from services import steps as _steps
    step_src = _steps.effective_source()
    out['nutrition_recovery_history'] = {
        'd': days30, 'hr': [gr.get(d, {}).get('restingHR') for d in days30], 'hrv': [gr.get(d, {}).get('hrv') for d in days30],
        'sl': [gr.get(d, {}).get('sleepHours') for d in days30], 'bb': [gr.get(d, {}).get('bodyBattery') for d in days30],
        'st': [_best_steps_for(rid, d, gr.get(d, {}).get('steps'), step_src) for d in days30], 'sx': [gr.get(d, {}).get('stressScore') for d in days30],
    }
    try:
        from services import insights
        out['nutrition_reality_check'] = insights.reality_check(rid)
    except Exception as e:
        log.warning('reality check failed: %s', e)
        out['nutrition_reality_check'] = {'status': 'error'}
    # cycling: this year month by month (the all-time totals stay as sensors; this is the part that helps day to day)
    try:
        yr = today.year
        rows = {r['m']: r for r in query_db('''
            SELECT CAST(strftime('%m', startDateLocal) AS INTEGER) m, COUNT(*) n, SUM(distance) d, SUM(movingTime) t,
                   SUM(totalElevationGain) e, SUM(calories) k
            FROM Ride WHERE riderId=? AND strftime('%Y', startDateLocal)=? GROUP BY m''', [rid, str(yr)])}
        months = list(range(1, today.month + 1))
        pick = lambda key, f: [f((rows.get(m) or {key: 0})[key] or 0) for m in months]
        payload = {
            'year': yr, 'd': [f'{yr}-{m:02d}-01' for m in months],
            'rides': [int((rows.get(m) or {'n': 0})['n']) for m in months],
            'mi': pick('d', lambda v: round(v / 1609.344, 1)), 'h': pick('t', lambda v: round(v / 3600, 1)),
            'ft': pick('e', lambda v: round(v * 3.28084)), 'kcal': pick('k', lambda v: round(v)),
        }
        payload['ytd'] = {'rides': sum(payload['rides']), 'mi': round(sum(payload['mi']), 1), 'h': round(sum(payload['h']), 1),
                          'ft': sum(payload['ft']), 'kcal': sum(payload['kcal'])}
        out['nutrition_ride_months'] = payload
    except Exception as e:
        log.warning('ride months failed: %s', e)
        out['nutrition_ride_months'] = {'year': today.year, 'd': []}
    # cycling: every year, plus how far each year had got by today's date (a like-for-like comparison with this year)
    try:
        md = today.strftime('%m-%d')
        yrs = query_db('''
            SELECT strftime('%Y', startDateLocal) y, COUNT(*) n, SUM(distance) d, SUM(movingTime) t, SUM(totalElevationGain) e,
                   SUM(CASE WHEN strftime('%m-%d', startDateLocal) <= ? THEN distance ELSE 0 END) d2d
            FROM Ride WHERE riderId=? GROUP BY y HAVING n >= 5 ORDER BY y''', [md, rid])   # >=5 rides drops stray mis-dated rides
        out['nutrition_ride_years'] = {
            'd': [f"{r['y']}-01-01" for r in yrs], 'rides': [int(r['n']) for r in yrs],
            'mi': [round((r['d'] or 0) / 1609.344) for r in yrs], 'h': [round((r['t'] or 0) / 3600) for r in yrs],
            'ft': [round((r['e'] or 0) * 3.28084) for r in yrs], 'mi_to_date': [round((r['d2d'] or 0) / 1609.344) for r in yrs],
            'as_of': __import__('services.dates', fromlist=['x']).day_month(today), 'this_year': today.year,
        }
    except Exception as e:
        log.warning('ride years failed: %s', e)
        out['nutrition_ride_years'] = {'d': []}
    try:
        from services import insights
        out['nutrition_goal_projection'] = insights.projection(rid)
    except Exception as e:
        log.warning('goal projection failed: %s', e)
        out['nutrition_goal_projection'] = {'status': 'error'}
    # activity trend: last 26 weeks of riding and average daily steps, so the card can show when it flattens. A week is the rider's
    # (services/periods): 7 days back to back ending today, every one complete, or calendar weeks, the last still going ('mode').
    try:
        from services import periods
        blocks = periods.blocks('week', 26, periods.prefs(rid), today)
        mons = [b.first for b in blocks]
        first = mons[0].isoformat()
        # The sports of the rider's weekly count goal (services/goals.weekly_count), or every sport when they have none. The trend
        # (insights.activity_status) is by distance when those sports' distances add up, else by time.
        from database import get_db
        from services import favourites, goals
        wgoal = goals.weekly_count(get_db(), rid)
        keys = wgoal['keys'] if wgoal else None
        one_kind = keys is not None and len({favourites.group_of(k) for k in keys}) == 1
        rides = {}
        for r in query_db('''SELECT date(startDateLocal) d, sportType, COUNT(*) n, SUM(distance) d_m, SUM(movingTime) t
                             FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? GROUP BY date(startDateLocal), sportType''',
                          [rid, first, today.isoformat()]):
            if not favourites.covers(keys, r['sportType']):
                continue
            i = periods.find(blocks, date.fromisoformat(r['d']))
            if i is not None:
                w = rides.setdefault(mons[i].isoformat(), {'n': 0, 'd': 0, 't': 0})
                w['n'] += r['n']; w['d'] += r['d_m'] or 0; w['t'] += r['t'] or 0
        steps_by_week = {}
        g_steps = {r['date']: r['steps'] for r in query_db('SELECT date, steps FROM GarminDaily WHERE date>=? AND date<=?', [first, today.isoformat()])}
        from services import steps as _steps
        step_src = _steps.effective_source()
        for day_iso in sorted(set(g_steps) | {x for x in _step_days(rid, first) if x <= today.isoformat()}):
            d = date.fromisoformat(day_iso)
            v = _best_steps_for(rid, day_iso, g_steps.get(day_iso), step_src)
            i = periods.find(blocks, d)
            if v and v > 0 and i is not None:
                steps_by_week.setdefault(mons[i].isoformat(), []).append(v)
        week_now = blocks[-1]
        out['nutrition_activity_weekly'] = {
            'd': [m.isoformat() for m in mons], 'mode': week_now.mode, 'label': week_now.label,
            'days_left': (week_now.last - today).days + 1 if week_now.mode == periods.CALENDAR else None,     # rolling: no end to count down to
            'rides': [int((rides.get(m.isoformat()) or {'n': 0})['n']) for m in mons],
            'mi': [round(((rides.get(m.isoformat()) or {'d': 0})['d'] or 0) / 1609.344, 1) for m in mons],
            'h': [round(((rides.get(m.isoformat()) or {'t': 0})['t'] or 0) / 3600, 1) for m in mons],
            'steps': [round(sum(steps_by_week[m.isoformat()]) / len(steps_by_week[m.isoformat()])) if m.isoformat() in steps_by_week else None for m in mons],
            'step_days': [len(steps_by_week.get(m.isoformat(), [])) for m in mons],
            'ride_goal': wgoal['target'] if wgoal else None,          # None: no weekly goal of a number of activities
            'goal_nouns': wgoal['nouns'] if wgoal else 'activities',  # what rides, mi and h count: 'rides', 'rides or runs', 'activities'
            'trend': 'mi' if one_kind else 'h',
            'step_goal': (query_db('SELECT stepGoal FROM Settings WHERE id=1', one=True) or {'stepGoal': None})['stepGoal'] or 8000,
        }
    except Exception as e:
        log.warning('activity weekly failed: %s', e)
        out['nutrition_activity_weekly'] = {'d': []}
    try:
        from services import goal_model
        out['nutrition_plan'] = goal_model.plan_status(rid)
    except Exception as e:
        log.warning('plan status failed: %s', e)
        out['nutrition_plan'] = {'status': 'error'}
    try:
        out['nutrition_training_weekly'] = _training_weekly(rid, today)
    except Exception as e:
        log.warning('training weekly failed: %s', e)
        out['nutrition_training_weekly'] = {'d': []}
    try:
        from services import run_stats
        out.update(run_stats.payloads(rid))
    except Exception as e:
        log.warning('run stats failed: %s', e)
        out['nutrition_run_stats'] = {'runs': 0}
        out['nutrition_run_route'] = {'pts': []}
        out['nutrition_run_segments'] = {'efforts': []}
    try:
        out.update(_ride_route_payloads(rid))
    except Exception as e:
        log.warning('ride route failed: %s', e)
        out['nutrition_ride_route'] = {'pts': []}
        out['nutrition_ride_segments'] = {'efforts': [], 'all': []}
    return {uid: json.dumps(v, separators=(',', ':')) for uid, v in out.items()}


def _activity_status(rid):
    """'ok' / 'stagnant' / 'unknown' from the weekly activity payload (drives the 'looking stagnant' push in HA)."""
    try:
        from services import insights
        return insights.activity_status(json.loads(_hist_now(rid).get('nutrition_activity_weekly') or '{}'))
    except Exception as e:
        log.warning('activity status failed: %s', e)
        return 'unknown'


def _alcohol(rid, today, goal):
    """Today's and this week's alcohol units (see routes.nutrition._alcohol_summary)."""
    try:
        from routes.nutrition import _alcohol_summary
        return _alcohol_summary(rid, today, goal)
    except Exception:
        return {'today': 0, 'week': 0, 'goal': goal, 'days': 0}


def _nutrition_state_values(n, rid):
    def v(val):
        return str(val) if val is not None else NO_VALUE
    cal_pct   = round(n['eaten']    / n['cal_goal']   * 100) if n.get('cal_goal')   and n['eaten']    else 0
    water_pct = round(n['water_ml'] / n['water_goal'] * 100) if n.get('water_goal') and n['water_ml'] else 0
    out = {
        'nutrition_calories_eaten':     v(n['eaten']),
        'nutrition_calories_burned':    v(n['burned']) if n.get('burned') else NO_VALUE,
        'nutrition_calories_net':       v(n['net']),
        'nutrition_calories_remaining': v(max(0, n['cal_goal'] - n['eaten']) if n.get('cal_goal') else 0),
        'nutrition_protein_g':          v(n['protein']),
        'nutrition_protein_remaining':  v(max(0, n['protein_goal'] - n['protein']) if n.get('protein_goal') else 0),
        'nutrition_carbs_g':            v(n['carbs']),
        'nutrition_fat_g':              v(n['fat']),
        'nutrition_fibre_g':            v(n.get('fibre', 0)),
        'nutrition_sugar_g':            v(n.get('sugar', 0)),
        'nutrition_alcohol_today':      v((n.get('alcohol') or {}).get('today', 0)),
        'nutrition_alcohol_week':       v((n.get('alcohol') or {}).get('week', 0)),
        'nutrition_alcohol_goal':       v((n.get('alcohol') or {}).get('goal', 14)),
        'nutrition_alcohol_remaining':  v(round(max(0, (n.get('alcohol') or {}).get('goal', 14) - (n.get('alcohol') or {}).get('week', 0)), 1)),
        'nutrition_sugar_remaining':    v(round(max(0, (n.get('sugar_goal') or SUGAR_GOAL_G) - (n.get('sugar') or 0)), 1)),
        'nutrition_sugar_goal':         v(n.get('sugar_goal') or SUGAR_GOAL_G),
        'nutrition_sat_fat_g':          v(n.get('sat_fat', 0)),
        'nutrition_sat_fat_remaining':  v(round(max(0, (n.get('sat_fat_goal') or SAT_FAT_GOAL_G) - (n.get('sat_fat') or 0)), 1)),
        'nutrition_sat_fat_goal':       v(n.get('sat_fat_goal') or SAT_FAT_GOAL_G),
        'nutrition_salt_g':             v(n.get('salt', 0)),
        'nutrition_salt_remaining':     v(round(max(0, (n.get('salt_goal') or SALT_GOAL_G) - (n.get('salt') or 0)), 2)),
        'nutrition_salt_goal':          v(n.get('salt_goal') or SALT_GOAL_G),
        'nutrition_carbs_remaining':    v(max(0, n['carbs_goal'] - n['carbs']) if n.get('carbs_goal') else 0),
        'nutrition_fat_remaining':      v(max(0, n['fat_goal'] - n['fat']) if n.get('fat_goal') else 0),
        'nutrition_fibre_remaining':    v(round(max(0, FIBRE_GOAL_G - (n.get('fibre') or 0)), 1)),
        'nutrition_calories_goal':      v(n.get('cal_goal') or 0),
        'nutrition_protein_goal':       v(n.get('protein_goal') or 0),
        'nutrition_carbs_goal':         v(n.get('carbs_goal') or 0),
        'nutrition_fat_goal':           v(n.get('fat_goal') or 0),
        'nutrition_fibre_goal':         v(FIBRE_GOAL_G),
        'nutrition_water_goal':         v(n.get('water_goal') or 0),
        'nutrition_activity_status':    _activity_status(rid),
        'nutrition_steps_goal':         v(n.get('steps_goal') or 0),
        'nutrition_steps_today':        v(n.get('steps_today') or 0),
        'nutrition_steps_source':       n.get('steps_source') or 'unknown',
        'nutrition_garmin_watch_sync':  n.get('garmin_watch_sync') or NO_VALUE,
        'nutrition_garmin_last_sync':   n.get('garmin_last_ok') or NO_VALUE,
        'nutrition_garmin_status':      n.get('garmin_status') or 'unknown',
        'nutrition_steps_avg_7d':       v(n.get('steps_avg_7d') or 0),
        'nutrition_water_ml':           v(n['water_ml']),
        'nutrition_calorie_pct':        v(cal_pct),
        'nutrition_water_pct':          v(water_pct),
        'nutrition_weight_trend_kg':    str(round(n['weight_trend'], 2)) if n.get('weight_trend') is not None else NO_VALUE,
        'nutrition_weight_rate_kg_wk':  str(round(n['weight_rate'], 2) + 0.0) if n.get('weight_rate') is not None else NO_VALUE,
    }
    import hashlib
    for uid, payload in (n.get('history') or {}).items():
        out[uid] = hashlib.sha1(payload.encode()).hexdigest()[:10]   # changes whenever the series change
    meals = n.get('meals') or {}
    for mk, _ in NUTRITION_MEALS:
        m = meals.get(mk) or {}
        for suffix, _label, _icon, _unit in _MEAL_METRICS:
            val = m.get(suffix) or 0
            out[f'nutrition_{mk}_{suffix}'] = str(int(round(val)) if suffix == 'calories' else round(val, 2 if suffix == 'salt' else 1))
    return out


def _state_values(stats):
    dist_m  = stats.get('dist')  or 0
    elev_m  = stats.get('elev')  or 0
    secs    = stats.get('secs')  or 0
    cals    = stats.get('cals')  or 0
    rides   = stats.get('rides') or 0

    last_dist  = stats.get('last_dist')  or 0
    last_elev  = stats.get('last_elev')  or 0
    last_time  = stats.get('last_time')  or 0
    last_speed = stats.get('last_speed') or 0
    last_hr    = stats.get('last_hr')
    last_watts = stats.get('last_watts')
    last_cals  = stats.get('last_cals')

    return {
        # totals
        "total_rides":             str(rides),
        "total_distance_mi":       str(round(dist_m / 1609.344, 1)),
        "total_elevation_ft":      str(round(elev_m * 3.28084)),
        "total_calories":          str(int(cals)),
        "total_time_hours":        str(round(secs / 3600, 1)),
        "everests_climbed":        str(round(elev_m / 8849, 1)),
        "laps_of_earth":           str(round(dist_m / 40_075_016.7, 2)),
        # last ride
        "last_ride_name":          str(stats.get('last_name')  or 'Unknown'),
        "last_ride_date":          str((stats.get('last_date') or '')[:10]),
        "last_ride_sport":         str(stats.get('last_sport') or 'Ride'),
        "last_ride_distance_mi":   str(round(last_dist / 1609.344, 1)),
        "last_ride_moving_time":   _fmt_duration(last_time),
        "last_ride_elevation_ft":  str(round(last_elev * 3.28084)),
        "last_ride_avg_speed_mph": str(round(last_speed * 2.23694, 1)),
        "last_ride_avg_hr":        str(round(last_hr))    if last_hr    else NO_VALUE,
        "last_ride_avg_watts":     str(round(last_watts)) if last_watts else NO_VALUE,
        "last_ride_calories":      str(int(last_cals))    if last_cals  else NO_VALUE,
        # every sport
        "total_activities":        str(stats.get('all_n') or 0),
        "total_training_hours":    str(round((stats.get('all_secs') or 0) / 3600, 1)),
        "week_activities":         str(stats.get('week_n') or 0),
        "week_training_hours":     str(round((stats.get('week_secs') or 0) / 3600, 1)),
        "week_training_calories":  str(int(stats.get('week_cals') or 0)),
        "week_ride_distance_mi":   str(round((stats.get('week_ride_m') or 0) / 1609.344, 1)),
        "week_foot_distance_mi":   str(round((stats.get('week_foot_m') or 0) / 1609.344, 1)),
        "week_swim_distance_m":    str(round(stats.get('week_swim_m') or 0)),
        "last_activity_name":      str(stats.get('any_name') or 'Unknown'),
        "last_activity_sport":     str(stats.get('any_sport') or 'Ride'),
        "last_activity_date":      str((stats.get('any_date') or '')[:10]),
        "badges_earned":           str(stats.get('badges_earned') or 0),
        "badges_total":            str(stats.get('badges_total')  or 0),
    }


def _training_stats(rid):
    """Every sport, for the owner: lifetime count and time, this week's count, time, calories and distance by kind (a swim's metres never add
    to a ride's miles: services/sports.stat_group), and the latest activity of any sport. The week is the rider's (services/periods): the past
    7 days, or the calendar week from their chosen day."""
    from database import query_db
    from services import periods, sports, tz
    week_p = periods.current('week', periods.prefs(rid), tz.today())
    out = {}
    row = query_db('SELECT COUNT(*) n, SUM(movingTime) s FROM Activity WHERE riderId=?', [rid], one=True)
    out['all_n'], out['all_secs'] = row['n'], row['s']
    week = query_db('SELECT sportType, COUNT(*) n, SUM(movingTime) s, SUM(calories) k, SUM(distance) m FROM Activity '
                    'WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? GROUP BY sportType', [rid] + week_p.sql_range())
    out['week_n'] = sum(r['n'] for r in week)
    out['week_secs'] = sum(r['s'] or 0 for r in week)
    out['week_cals'] = sum(r['k'] or 0 for r in week)
    for g in ('ride', 'foot', 'swim'):
        out[f'week_{g}_m'] = sum(r['m'] or 0 for r in week if sports.stat_group(r['sportType']) == g)
    last = query_db('SELECT name, sportType, startDateLocal FROM Activity WHERE riderId=? ORDER BY startDateLocal DESC LIMIT 1', [rid], one=True)
    if last:
        out['any_name'], out['any_sport'], out['any_date'] = last['name'], sports.label(last['sportType'] or None), last['startDateLocal']
    return out


def _training_weekly(rid, today, weeks=12):
    """The last `weeks` weeks of every sport: activities, hours and calories a week, and each kind's hours and distance (metres) on its own,
    for a stacked chart. Kinds are services/sports.stat_group: rides, on foot, swims, then each other sport. A week is the rider's
    (services/periods): 7 days back to back ending today, or calendar weeks from their chosen day; 'd' is each one's first day."""
    from database import query_db
    from services import periods, sports
    from datetime import date
    blocks = periods.blocks('week', weeks, periods.prefs(rid), today)
    rows = query_db("""SELECT date(startDateLocal) d, sportType, COUNT(*) n, SUM(movingTime) s, SUM(calories) k, SUM(distance) m
                       FROM Activity WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? GROUP BY d, sportType""",
                    [rid, blocks[0].first.isoformat(), blocks[-1].last.isoformat()])
    n, h, kcal, groups = [0] * weeks, [0.0] * weeks, [0] * weeks, {}
    for r in rows:
        i = periods.find(blocks, date.fromisoformat(r['d']))
        if i is None:
            continue
        g = sports.stat_group(r['sportType'])
        grp = groups.setdefault(g, {'key': g, 'label': sports.stat_label(g), 'h': [0.0] * weeks, 'm': [0] * weeks})
        n[i] += r['n']
        h[i] += (r['s'] or 0) / 3600
        kcal[i] += r['k'] or 0
        grp['h'][i] += (r['s'] or 0) / 3600
        grp['m'][i] += r['m'] or 0
    for grp in groups.values():
        grp['h'] = [round(v, 2) for v in grp['h']]
        grp['m'] = [round(v) for v in grp['m']]
    return {'d': [b.first.isoformat() for b in blocks], 'to': [b.last.isoformat() for b in blocks], 'mode': blocks[-1].mode,
            'n': n, 'h': [round(v, 1) for v in h], 'kcal': [round(v) for v in kcal],
            'groups': sorted(groups.values(), key=lambda g: sports.stat_order(g['key']))}


def _gather_stats(rid):
    from database import query_db
    from routes.riders import _compute_badges
    # The HA sensors describe one rider (sensor_rider: the owner) only — other riders on this instance (a partner's rides, friends' synced
    # rides) must not inflate the totals or become "last ride".
    who = ' WHERE riderId=%d' % rid if rid is not None else ''
    totals = query_db(
        'SELECT COUNT(*) as rides, SUM(distance) as dist, SUM(totalElevationGain) as elev, '
        'SUM(movingTime) as secs, SUM(calories) as cals FROM Ride' + who,
        one=True,
    )
    last = query_db(
        'SELECT name, sportType, startDateLocal, distance, movingTime, '
        'totalElevationGain, averageSpeed, averageHeartrate, averageWatts, calories '
        'FROM Ride' + who + ' ORDER BY startDateLocal DESC LIMIT 1',
        one=True,
    )
    stats = dict(totals)
    if last:
        stats['last_name']  = last['name']
        stats['last_date']  = last['startDateLocal']
        stats['last_sport'] = last['sportType']
        stats['last_dist']  = last['distance']
        stats['last_time']  = last['movingTime']
        stats['last_elev']  = last['totalElevationGain']
        stats['last_speed'] = last['averageSpeed']
        stats['last_hr']    = last['averageHeartrate']
        stats['last_watts'] = last['averageWatts']
        stats['last_cals']  = last['calories']
    stats.update(_training_stats(rid) if rid is not None else {})
    # Badge counts for the same rider
    if rid is not None:
        rtotals = query_db(
            'SELECT COUNT(*) as rides, SUM(distance) as dist, SUM(totalElevationGain) as elev '
            'FROM Ride WHERE riderId=?', [rid], one=True)
        if rtotals:
            cats = _compute_badges(rid, rtotals)
            stats['badges_earned'] = sum(1 for cat in cats for b in cat['badges'] if b['earned'])
            stats['badges_total']  = sum(len(cat['badges']) for cat in cats)
    return stats


TLS_PORT = 8883
BROKER_SQL = 'SELECT mqttHost, mqttPort, mqttUser, mqttPassword, mqttTls, mqttCaFile FROM Settings WHERE id=1'


def connection(s):
    """(host, port, auth, tls) for the broker in a Settings row (or dict), or None when no host is set. tls is None for plain MQTT, else
    {'ca_certs': the CA file, or None for the system's}: what paho's publish takes, and Client.tls_set(**tls) for the command listener."""
    if not s or not (s['mqttHost'] or '').strip():
        return None
    tls = {'ca_certs': (s['mqttCaFile'] or '').strip() or None} if s['mqttTls'] else None
    auth = {'username': s['mqttUser'], 'password': s['mqttPassword'] or ''} if s['mqttUser'] else None
    return s['mqttHost'].strip(), int(s['mqttPort'] or (TLS_PORT if tls else 1883)), auth, tls


def broker():
    from database import query_db
    return connection(query_db(BROKER_SQL, one=True))


_claimed: dict = {}         # (host, port, prefix) -> when this process last looked at who holds the prefix (_claim)
CLAIM_EVERY = 3600


def _claim(conn):
    """[the message that claims this Headwind's prefix on the broker] (services/mqtt_prefix), at most once an hour in each process, when no other
    Headwind holds it; else []. A prefix another Headwind holds is left to it and logged; Settings → Home Assistant says so too, and how to
    choose another. The sensors are published either way, as they were before there was a claim."""
    import time
    from services.credentials import instance_id
    p = _prefix()
    key = (conn[0], conn[1], p)
    if time.time() - _claimed.get(key, 0) < CLAIM_EVERY:
        return []
    _claimed[key] = time.time()
    try:
        s = _mqtt_prefix.survey(conn, p, configs=False, role=f'claim-{os.getpid()}')
    except Exception as e:
        log.info('Could not read who holds the MQTT prefix %s: %s', p, e)
        return []
    if s.instance == instance_id():
        return []
    if s.instance:
        log.warning('%s (Its instance id on %s is %s; this one is %s.)', _mqtt_prefix.advice(p), _mqtt_prefix.instance_topic(p), s.instance,
                    instance_id())
        return []
    return [_mqtt_prefix.claim_msg(p)]


def _broker_send(msgs, host, port, auth, tls=None):
    """Publish msgs in one connection, as this process and thread: two at once with one client id would knock each other off the broker."""
    import threading
    import paho.mqtt.publish as mqtt_publish
    from services import logs
    # paho's connect gives up after its own connect_timeout (5 s): no socket.setdefaulttimeout here, which is the whole process's and, set and
    # put back by two calls at once, could be left at 5 s for every other socket in it
    with logs.timed(f'PUBLISH {len(msgs)} message(s) to', f"{'mqtts' if tls else 'mqtt'}://{host}:{port}"):
        mqtt_publish.multiple(msgs, hostname=host, port=port, auth=auth, tls=dict(tls) if tls else None,     # a copy: paho pops from it
                              client_id=_mqtt_prefix.client_id(f'pub-{os.getpid()}-{threading.get_ident() % 100000}'))


# ── Goals and challenges: entities that come and go with them ──
# One for each goal (goal_<id>: what's done this period) and three for each challenge under way that the rider is in
# (challenge_<id>_place, _total and _leader), each with its details as attributes. Distances, climbs and times are in mi, ft and hours, as
# the other sensors are. Which were published is kept in GoalNews ('ha', services/goal_news), so one whose goal or challenge has gone (or
# whose feature is switched off) is taken down, even after a restart.
# A challenge's have no state_class, so Home Assistant keeps no long-term statistics for them: it would go on showing an error for each
# after the challenge ends and its entities go. Those published with one before that keep it while they last, as taking it away is an error
# in Home Assistant too. What tells them apart is the value of the note: NO_STATISTICS, or 1.

NO_STATISTICS = {'statistics': False}

_PROGRESS_UNITS = {'distance': 'mi', 'climb': 'ft', 'time': 'h', 'count': 'activities'}


def _in_units(metric, value):
    """A goal's or challenge's stored value (metres, seconds, a count) in the units its entity has."""
    value = value or 0
    if metric == 'distance':
        return round(value / 1609.344, 1)
    if metric == 'climb':
        return round(value * 3.28084)
    if metric == 'time':
        return round(value / 3600, 1)
    return round(value) if isinstance(value, (int, float)) else value


def _progress_sensors(db, rid, today=None):
    """[{uid, name, icon, unit, state, attrs, number}] for rid's goals and the challenges under way they're in, as their features allow."""
    from services import challenges, external_url, features, goals, periods, tz
    if rid is None:
        return []
    today = today or tz.today()
    off = features.off(rid)
    base = external_url.get()
    out = []
    if 'goals' not in off:
        for g in goals.goals(db, rid, today, periods.prefs(rid)):
            out.append({'uid': f"goal_{g['id']}", 'name': f"Goal {g['title']}", 'icon': 'mdi:bullseye-arrow', 'number': True,
                        'unit': _PROGRESS_UNITS[g['metric']], 'state': _in_units(g['metric'], g['done']),
                        'attrs': {'title': g['title'], 'target': _in_units(g['metric'], g['target']), 'text': g['done_fmt'],
                                  'target_text': g['target_fmt'], 'pct': g['pct'], 'expected_pct': g['expected_pct'], 'status': g['status'],
                                  'to_go': g['to_go_fmt'], 'per_day': g['per_day_fmt'], 'days_left': g['days_left'],
                                  'period': g['period_label'], 'dates': g['period_dates'], 'streak': g['streak'], 'url': f'{base}/goals'}})
    if 'challenges' not in off:
        for c in challenges.challenges(db, rid, today):
            if c['status'] != 'on' or not c['joined']:
                continue
            out += _challenge_sensors(c, base)
    for x in out:
        x['state'] = str(x['state'])
    return out


def _challenge_sensors(c, base):
    """The three entities of one challenge under way (services/challenges.challenges' dict), or none when the rider here isn't on its board."""
    race = c.get('race')
    if race:                                    # a segment race: its overall table, on points
        rows = [(o['name'], o['points'], o['me'], f"{o['points']} pt{'s' if o['points'] != 1 else ''}", o['place']) for o in race['overall']]
        unit = 'pts'
        val = lambda v: v                       # noqa: E731
    else:                                       # a total, or a trail challenge: the distance along it, best first (finishers by when)
        rows = [(x['name'], x['value'], x['me'], x['fmt'], x['place']) for x in c['standings']]
        metric = 'distance' if c.get('trail') else c['metric']
        unit = _PROGRESS_UNITS.get(metric)
        val = (lambda v: _in_units(metric, v)) if unit else (lambda v: v)     # noqa: E731
    me = next((i for i, r in enumerate(rows) if r[2]), None)
    if me is None:
        return []
    mine = rows[me][1]
    lead = rows[0] if c['leaders'] else None                    # one of them, when the first place is shared. First to a target, with maybe less now
    common = {'challenge': c['name'], 'title': c['title'], 'start': c['start'], 'end': c['end'], 'days_left': c['days_left'],
              'url': f"{base}/challenges" + (f"/{c['id']}" if race or c.get('trail') else '')}
    uid = f"challenge_{c['id']}"
    return [
        {'uid': f'{uid}_place', 'name': f"{c['name']} Place", 'icon': 'mdi:podium', 'unit': None, 'number': True, 'state': rows[me][4],
         'attrs': {**common, 'of': len(rows), 'standings': [{'name': r[0], 'value': val(r[1]), 'text': r[3], 'me': r[2], 'place': r[4]} for r in rows]}},
        {'uid': f'{uid}_total', 'name': f"{c['name']} Total", 'icon': 'mdi:sigma', 'unit': unit, 'number': True, 'state': val(mine),
         'attrs': {**common, 'text': rows[me][3], 'target': c['target_fmt']}},
        {'uid': f'{uid}_leader', 'name': f"{c['name']} Leader", 'icon': 'mdi:crown', 'unit': None, 'number': False,
         'state': ', '.join(c['leaders']) or NO_VALUE,
         'attrs': {**common, 'value': val(lead[1]) if lead else None, 'text': lead[3] if lead else None, 'me': bool(lead and rows[me][4] == 1), 'tied': len(c['leaders']) > 1,
                   'gap': val(max(0, lead[1] - mine)) if lead else None}},
    ]


def _progress_msgs(rid, force=False):
    """(messages, done) for the goal and challenge entities: the ones changed since last sent (all of them with force) published, the ones
    gone taken down. done() is called once they're sent, to remember them. Never raises: on a failure, no messages."""
    from database import get_db
    from services import goal_news
    try:
        db = get_db()
        sensors = _progress_sensors(db, rid)
        noted = goal_news.notes(db, 'ha')
        published = set(noted)
        left_some = {(v or {}).get('uid') for v in goal_news.notes(db, 'ha_gone').values()}      # back before its statistics were deleted
    except Exception:
        log.warning('Working out the goal and challenge entities failed', exc_info=True)
        return [], lambda: None
    with_statistics = {u for u, v in noted.items() if v != NO_STATISTICS}
    msgs, sent = [], {}
    for x in sensors:
        uid = x['uid']
        if x['number'] and uid not in published and (uid.startswith('goal_') or uid in left_some):
            with_statistics.add(uid)
        attrs = json.dumps(x['attrs'], separators=(',', ':'), sort_keys=True)
        key = (x['name'], x['state'], attrs)
        if not force and uid in published and _last_state.get(uid) == key:
            continue
        config_topic, state_topic, config_json = _discovery(uid, x['name'], x['icon'], x['unit'])
        config = json.loads(config_json)
        config['json_attributes_topic'] = _attr_topic(uid)
        config.pop('state_class', None)                     # _discovery's, for the unit
        if x['number'] and uid in with_statistics:
            config['state_class'] = 'measurement'
        msgs.append({'topic': config_topic, 'payload': json.dumps(config), 'retain': True, 'qos': 1})
        msgs.append({'topic': state_topic, 'payload': x['state'], 'retain': True, 'qos': 1})
        msgs.append({'topic': _attr_topic(uid), 'payload': attrs, 'retain': True, 'qos': 1})
        sent[uid] = key
    gone = published - {x['uid'] for x in sensors}
    from services import ha_statistics
    left = ha_statistics.entity_ids(rid, gone & with_statistics)     # asked before the removal: Home Assistant forgets which id each had
    for uid in sorted(gone):
        config_topic, state_topic, _ = _discovery(uid, uid, None, None)
        for topic in (config_topic, state_topic, _attr_topic(uid)):
            msgs.append({'topic': topic, 'payload': '', 'retain': True, 'qos': 1})

    def done():
        try:
            _last_state.update(sent)
            for uid in gone:
                _last_state.pop(uid, None)
            for uid in set(sent) - published:
                goal_news.note(db, 'ha', uid, 1 if uid in with_statistics else NO_STATISTICS)
            goal_news.forget(db, 'ha', gone)
            ha_statistics.note_gone(db, left, back=set(sent))
            db.commit()
        except Exception:
            log.warning('Remembering the goal and challenge entities failed', exc_info=True)
    return msgs, done


def publish(settings, stats, rid):
    """Force-publish all HA sensors: stats is _gather_stats(rid), rid is sensor_rider(). Called by the manual Settings button.
    Resets the change-detection cache so the next heartbeat sees a clean baseline."""
    conn = connection(settings)
    if not conn:
        raise ValueError("MQTT host not configured")
    _follow_prefix()

    states = _state_values(stats)
    garmin_states    = _garmin_state_values(_gather_garmin())
    nutrition_states = _nutrition_state_values(_gather_nutrition(rid), rid)
    off = _switched_off(rid, [u for u, *_ in SENSORS + GARMIN_SENSORS + _nutrition_sensors()])
    _claimed.clear()                            # the Settings button looks again at who holds the prefix
    msgs   = _claim(conn) + _take_down(off, force=True)
    _taken_down.difference_update(set(_taken_down) - off)

    for sensor_list, state_map in [
        (_named(SENSORS, rid),              states),
        (GARMIN_SENSORS,                    garmin_states),
        (_named(_nutrition_sensors(), rid), nutrition_states),
    ]:
        for uid, name, icon, unit in sensor_list:
            if uid in off:
                continue
            config_topic, state_topic, config_json = _discovery(uid, name, icon, unit)
            msgs.append({'topic': config_topic, 'payload': config_json, 'retain': True, 'qos': 1})
            msgs.append({'topic': state_topic,  'payload': state_map[uid], 'retain': True, 'qos': 1})
            if uid in HISTORY_UIDS:
                msgs.append({'topic': _attr_topic(uid), 'payload': _hist_now(rid).get(uid, '{}'), 'retain': True, 'qos': 1})
            log.debug("MQTT queued %s = %s", uid, state_map[uid])

    progress, progress_done = _progress_msgs(rid, force=True)
    msgs += progress
    _broker_send(msgs, *conn)
    progress_done()
    # Reset cache so next heartbeat sees the freshly published values as the baseline
    all_states = {}
    all_states.update(states)
    all_states.update(garmin_states)
    all_states.update(nutrition_states)
    _last_state.update({uid: v for uid, v in all_states.items() if uid not in off})
    _last_name.update({uid: name for uid, name, _, _ in _named(SENSORS + GARMIN_SENSORS + _nutrition_sensors(), rid) if uid not in off})
    log.info("MQTT publish complete — %d sensors%s", len(SENSORS) + len(GARMIN_SENSORS) + len(_nutrition_sensors()) - len(off),
             f', {len(off)} taken down (turned off in Settings)' if off else '')


def push_update(activity=None, background=False):
    """Auto-update sensors and optionally send a ride notification.
    Safe to call from any route — silently no-ops if MQTT not configured.
    Only publishes sensors whose value has changed since the last push."""
    global _fail_count, _next_retry
    import time
    from database import query_db
    if background and time.time() < _next_retry:
        return
    try:
        conn = broker()
        if not conn:
            return
        _follow_prefix()

        rid = sensor_rider()
        stats = _gather_stats(rid)
        all_states = {}
        all_states.update(_state_values(stats))
        all_states.update(_garmin_state_values(_gather_garmin()))
        all_states.update(_nutrition_state_values(_gather_nutrition(rid), rid))

        sensor_lookup = {uid: (name, icon, unit)
                         for uid, name, icon, unit in _named(SENSORS + GARMIN_SENSORS + _nutrition_sensors(), rid)}
        off = _switched_off(rid, sensor_lookup)
        _taken_down.difference_update(set(_taken_down) - off)    # switched back on: published again below, as never seen
        all_states = {uid: val for uid, val in all_states.items() if uid in sensor_lookup and uid not in off}   # ride-only instances skip nutrition
        changed = {uid for uid, val in all_states.items()
                   if _last_state.get(uid) != val or _last_name.get(uid, sensor_lookup[uid][0]) != sensor_lookup[uid][0]}   # or renamed (services/periods)

        msgs = _claim(conn) + _take_down(off)
        progress, progress_done = _progress_msgs(rid)
        msgs += progress
        if changed:
            for uid in changed:
                name, icon, unit = sensor_lookup[uid]
                config_topic, state_topic, config_json = _discovery(uid, name, icon, unit)
                msgs.append({'topic': config_topic, 'payload': config_json, 'retain': True, 'qos': 1})
                msgs.append({'topic': state_topic,  'payload': all_states[uid], 'retain': True, 'qos': 1})
                if uid in HISTORY_UIDS:
                    msgs.append({'topic': _attr_topic(uid), 'payload': _hist_now(rid).get(uid, '{}'), 'retain': True, 'qos': 1})

        if activity:
            act = dict(activity)
            rider_name = 'Athlete'
            ha_device  = None
            if act.get('riderId'):
                rider = query_db('SELECT name, haDevice FROM Rider WHERE id=?', [act['riderId']], one=True)
                if rider:
                    rider_name = rider['name']
                    ha_device  = rider['haDevice']

            from services import external_url
            url     = f"{external_url.get()}/activities/{act.get('id', '')}"
            prs = query_db('SELECT COUNT(*) AS n FROM SegmentEffort WHERE activityId=? AND isPR=1', [act.get('id')], one=True)
            ytd = None
            if act.get('riderId') and act.get('startDateLocal'):
                ytd = query_db("SELECT COUNT(*) AS n, SUM(distance) AS d FROM Ride WHERE riderId=? AND strftime('%Y', startDateLocal)=?",
                               [act['riderId'], act['startDateLocal'][:4]], one=True)
            title, message = ride_summary(act, rider_name, prs['n'] if prs else 0,
                                          (ytd['n'], (ytd['d'] or 0) / 1609.344, act['startDateLocal'][:4]) if ytd else None)

            payload = {'title': title, 'message': message, 'url': url, 'rider': rider_name, 'ride_id': act.get('id')}
            if ha_device:
                payload['ha_device'] = ha_device

            msgs.append({
                'topic':   f'{_prefix()}/new_ride',
                'payload': json.dumps(payload),
                'qos': 1,
            })

        if msgs:
            _broker_send(msgs, *conn)
            progress_done()
            _last_state.update({uid: all_states[uid] for uid in changed})
            _last_name.update({uid: sensor_lookup[uid][0] for uid in changed})
            log.info("MQTT push_update — %d sensor(s) changed%s",
                        len(changed), ", ride notification sent" if activity else "")
            # a failed send leaves the removals marked as sent; the Settings button (publish) sends them all again
        elif activity:
            _broker_send(msgs, *conn)
            log.info("MQTT push_update — ride notification sent (no sensor changes)")

        if _fail_count:
            log.info("MQTT broker reachable again after %d failed attempt(s)", _fail_count)
        _fail_count = 0
        _next_retry = 0.0

    except Exception as e:
        _fail_count += 1
        _next_retry = time.time() + _BACKOFF_STEPS[min(_fail_count, len(_BACKOFF_STEPS)) - 1]
        # Log the first failure of an outage, then every 10th, to avoid flooding the journal
        if _fail_count == 1 or _fail_count % 10 == 0:
            log.warning("MQTT push_update failed (non-fatal, attempt %d, backing off): %s", _fail_count, e)


def push_workout(w, rider_name, url):
    """"Workout saved" push: same topic and shape as the ride-added message, so the one HA automation sends it to both phones."""
    from services import workouts
    conn = broker()
    if not conn:
        return
    title, message = workouts.summary(w, rider_name)
    payload = {'title': title, 'message': message, 'url': url, 'rider': rider_name, 'ride_id': w['id'], 'kind': 'workout'}
    _broker_send([{'topic': f'{_prefix()}/new_ride', 'payload': json.dumps(payload), 'qos': 1}], *conn)


def push_news(title, message, page, rider_id, kind):
    """A goal reached or a friend overtaking in a challenge (services/goal_news): same topic and shape as the ride-added message, so the one
    HA automation delivers it to the right phone. kind: 'goal', 'challenge' or 'training'."""
    from database import query_db
    from services import demo, external_url
    conn = broker()
    if not conn or demo.enabled():
        return
    r = query_db('SELECT name, haDevice FROM Rider WHERE id=?', [rider_id], one=True) if rider_id is not None else None
    base = external_url.get()
    payload = {'title': title, 'message': message, 'url': f'{base}{page}' if base else page, 'rider': r['name'] if r else None,
               'kind': kind, 'ride_id': None}
    if r and r['haDevice']:
        payload['ha_device'] = r['haDevice']
    _broker_send([{'topic': f'{_prefix()}/new_ride', 'payload': json.dumps(payload), 'qos': 1}], *conn)


def push_gear_alert(alerts):
    """"Something on a bike needs attention" push: same topic and shape as the ride-added message so the one HA automation delivers it to the right phone."""
    from database import query_db
    conn = broker()
    if not conn or not alerts:
        return
    msgs = []
    for a in alerts:
        r = query_db('SELECT name, haDevice FROM Rider WHERE id=?', [a.get('riderId')], one=True)
        payload = {'title': 'Gear: ' + ('needs attention' if len(alerts) == 1 else f'{len(alerts)} things need attention'), 'message': a['text'], 'url': '/gear', 'rider': r['name'] if r else None,
                   'kind': 'gear', 'ride_id': None}
        if r and r['haDevice']:
            payload['ha_device'] = r['haDevice']
        msgs.append({'topic': f'{_prefix()}/new_ride', 'payload': json.dumps(payload), 'qos': 1})
    _broker_send(msgs, *conn)


PUSH_JOB = 'mqtt_push'                      # push_update, run by the worker (services/jobs.py)
PUSH_NUTRITION_JOB = 'mqtt_push_nutrition'  # push_update_nutrition, the same


def push_later(nutrition_only=False):
    """For a page or the API: the sensor update queued for the worker rather than run while the page waits. Working out every sensor takes
    seconds on a long history (a Settings save waited 3-4 s for it), and the worker's process keeps the one change cache, where each web
    process starts with an empty one and re-sends every sensor on its first push. Queued only when MQTT is set up, and not twice: one
    already queued (not yet running) will see this change too. Never raises."""
    from database import get_db
    from services import jobs
    try:
        if not broker():
            return
        db = get_db()
        kinds = [PUSH_JOB] if not nutrition_only else [PUSH_JOB, PUSH_NUTRITION_JOB]   # a full push covers the nutrition sensors
        if db.execute(f"SELECT 1 FROM Job WHERE state='queued' AND kind IN ({','.join('?' * len(kinds))}) LIMIT 1", kinds).fetchone():
            return
        jobs.enqueue(db, PUSH_NUTRITION_JOB if nutrition_only else PUSH_JOB, once=False)
    except Exception:
        log.warning('Queueing the Home Assistant update failed', exc_info=True)


def _push_job(job):
    push_update()


def _push_nutrition_job(job):
    push_update_nutrition()


def _register_jobs():
    from services import jobs
    jobs.handler(PUSH_JOB, quick=True)(_push_job)               # quick: a second or two, run however busy the worker is with imports
    jobs.handler(PUSH_NUTRITION_JOB, quick=True)(_push_nutrition_job)


_register_jobs()


def push_update_nutrition():
    """Publish nutrition sensors that have changed — called after every food/water log action."""
    try:
        conn = broker()
        if not conn:
            return
        _follow_prefix()

        rid = sensor_rider()
        uids = [u for u, *_ in _nutrition_sensors()]
        off = _switched_off(rid, uids)
        _taken_down.difference_update(set(uids) - off)
        nutrition_states = {uid: v for uid, v in _nutrition_state_values(_gather_nutrition(rid), rid).items() if uid not in off}
        sensors = _named(_nutrition_sensors(), rid)
        names = {uid: name for uid, name, _, _ in sensors}
        changed = {uid for uid, val in nutrition_states.items()
                   if _last_state.get(uid) != val or (uid in names and _last_name.get(uid, names[uid]) != names[uid])}   # or renamed (services/periods)
        msgs = _take_down(off)
        if not changed and not msgs:
            return

        for uid, name, icon, unit in sensors:
            if uid not in changed:
                continue
            config_topic, state_topic, config_json = _discovery(uid, name, icon, unit)
            msgs.append({'topic': config_topic, 'payload': config_json, 'retain': True, 'qos': 1})
            msgs.append({'topic': state_topic,  'payload': nutrition_states[uid], 'retain': True, 'qos': 1})
            if uid in HISTORY_UIDS:
                msgs.append({'topic': _attr_topic(uid), 'payload': _hist_now(rid).get(uid, '{}'), 'retain': True, 'qos': 1})

        _broker_send(msgs, *conn)
        _last_state.update({uid: nutrition_states[uid] for uid in changed})
        _last_name.update({uid: names[uid] for uid in changed if uid in names})
        log.info("MQTT nutrition push — %d sensor(s) changed", len(changed))
    except Exception as e:
        log.warning("MQTT push_update_nutrition failed (non-fatal): %s", e)
