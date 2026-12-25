"""A verdict on the latest weigh-in: whether the change from the one before is an ordinary swing or more than that, and what the days between can
explain. It uses arithmetic only, from what Headwind already has. Most of a day's change is water, and the words say so: they never call one
reading fat gained or lost.

What counts as ordinary is the athlete's own: how far their readings usually are from their trend (services/weight_trend). The reasons are only
those that point the way the weight went. A part of Headwind that's off (services/features.py) gives none."""
from datetime import date, datetime, timedelta
from statistics import mean, pstdev

from services import features
from services.weight_trend import kg_to_lb

RECENT_DAYS = 7                 # an older weigh-in than this gets no verdict: it's no news
GAP_DAYS = 14                   # and one this long after the last is compared with nothing
SWING_DAYS, MIN_SWING_KG = 90, 0.4
SAME_KG = 0.1
KCAL_PER_KG = 7700
SHORT_SLEEP_H = 1.0             # this much under the usual night
HARD_LOAD = 80


def _amount(kg, unit):
    return f'{abs(kg):.1f} kg' if unit == 'kg' else f'{abs(kg_to_lb(kg)):.1f} lb'


def _swing(entries, trend, day):
    since = day - timedelta(days=SWING_DAYS)
    off = [kg - trend[d] for d, kg in entries if since <= d <= day and d in trend]
    return max(pstdev(off), MIN_SWING_KG) if len(off) >= 5 else 1.0          # with few readings, what is ordinary for most people


def verdict(db, rider_id, entries, trend, unit, today):
    """{'date', 'headline', 'reasons': [...], 'trend'} for the latest weigh-in, or None. entries: [(date, kg)] in order; trend: {date: kg}."""
    entries = [e for e in entries if e[0] <= today]
    if not entries or (today - entries[-1][0]).days > RECENT_DAYS:
        return None
    day, kg = entries[-1]
    out = {'date': day.isoformat(), 'reasons': [], 'trend': _trend_words(trend, entries, day, unit)}
    if len(entries) < 2:
        return {**out, 'headline': 'This is your first weigh-in. Weigh again tomorrow at the same time of day.'}
    was_day, was = entries[-2]
    gap, change = (day - was_day).days, kg - was
    if gap > GAP_DAYS:
        return {**out, 'headline': f"This is your first weigh-in for {gap} days: {_amount(change, unit)} {'more' if change > 0 else 'less'} than the last one."
                if abs(change) >= SAME_KG else f'This is your first weigh-in for {gap} days, and your weight is the same.'}
    if abs(change) < SAME_KG:
        return {**out, 'headline': 'No change since your last weigh-in.'}
    swing = _swing(entries[:-1], trend, was_day)
    off_trend = kg - trend.get(was_day, was)
    way = f"{'Up' if change > 0 else 'Down'} {_amount(change, unit)}"
    if abs(off_trend) <= 2 * swing and abs(change) <= 3 * swing:
        head = f'{way}: a normal swing, and not a trend yet.'
    else:
        head = f'{way}: more than your usual swing. Weigh again tomorrow before you decide what it means.'
    return {**out, 'headline': head, 'reasons': _reasons(db, rider_id, was_day, day, change, unit)}


def _trend_words(trend, entries, day, unit):
    before = day - timedelta(days=14)
    if day not in trend or before not in trend or sum(1 for d, _ in entries if d >= before) < 4:
        return None
    week = (trend[day] - trend[before]) / 2
    if abs(week) < 0.05:
        return 'Your trend is steady.'
    return f"Your trend goes {'up' if week > 0 else 'down'} by {_amount(week, unit)} a week."


def _food_days(db, rider_id, first, last):
    """{day: row} of the days with a food diary that looks complete: a day of 300 kcal is a forgotten diary, not a fast."""
    return {r['logDate']: r for r in db.execute(
        'SELECT logDate, SUM(calories) AS kcal, SUM(carbs) AS carbs, SUM(alcoholUnits) AS units, SUM(salt) AS salt FROM FoodLog '
        'WHERE riderId=? AND logDate BETWEEN ? AND ? GROUP BY logDate HAVING SUM(calories) >= 800', [rider_id, first.isoformat(), last.isoformat()])}


def _reasons(db, rider_id, was_day, day, change, unit):
    """What the days from the last weigh-in to this one's morning can explain, the ones that go the way the weight did."""
    up, out = change > 0, []
    days = [(was_day + timedelta(days=n)).isoformat() for n in range((day - was_day).days)]
    last = (day - timedelta(days=1)).isoformat()                 # the day before the morning on the scale
    a_month = day - timedelta(days=30)
    if features.on('nutrition', rider_id):
        food = _food_days(db, rider_id, a_month, day - timedelta(days=1))
        if all(d in food for d in days):
            from services import health, goal_model
            burns = [health.device_burn(rider_id, d) or goal_model.day_burn(rider_id, d) for d in days]
            if all(burns):
                balance = sum(food[d]['kcal'] - b[0] for d, b in zip(days, burns))
                if abs(balance) >= 300 and (balance > 0) == up:
                    out.append(f"You ate approximately {abs(balance):,.0f} kcal {'more' if up else 'less'} than you burned, which is only "
                               f'{_amount(balance / KCAL_PER_KG, unit)} of the change. Most of the change is water.')
        usual = {k: [r[k] for d, r in food.items() if d not in days and r[k] is not None] for k in ('carbs', 'salt')}
        y = food.get(last)
        for key, words in (('carbs', 'carbohydrate'), ('salt', 'salt')):
            if y and y[key] is not None and len(usual[key]) >= 7 and mean(usual[key]):
                times = y[key] / mean(usual[key])
                if up and times >= 1.4:
                    out.append(f'You had more {words} than usual the day before, which holds water in the body.')
                elif not up and times <= 0.6:
                    out.append(f'You had less {words} than usual the day before, so your body holds less water.')
        units = db.execute('SELECT SUM(alcoholUnits) FROM FoodLog WHERE riderId=? AND logDate=?', [rider_id, last]).fetchone()[0] or 0
        if units >= 2 and not up:
            out.append('You had alcohol the day before, which dries the body. The water comes back.')
        drunk = {r[0]: r[1] for r in db.execute('SELECT logDate, SUM(ml) FROM HydrationLog WHERE riderId=? AND logDate>=? AND logDate<? GROUP BY logDate',
                                                [rider_id, a_month.isoformat(), day.isoformat()])}
        other = [ml for d, ml in drunk.items() if d != last]
        if last in drunk and len(other) >= 7:
            if up and drunk[last] >= 1.4 * mean(other):
                out.append('You drank more water than usual the day before.')
            elif not up and drunk[last] <= 0.6 * mean(other):
                out.append('You drank less water than usual the day before.')
    from services import training_load
    if training_load.missing(db, rider_id) == 0:
        load = sum(r['load'] for r in training_load.rated(db, rider_id, until=last)[0] if r['day'] == last)
        if load >= HARD_LOAD:
            out.append('You trained hard the day before. Muscles hold water while they recover.' if up else
                       'You trained hard the day before, and a part of the change is sweat.')
    if up and features.on('recovery', rider_id):
        from services import health
        nights = {r['date']: r['sleepHours'] for r in health.recovery_days(rider_id, day.isoformat(), 30) if r['sleepHours']}
        now = nights.pop(day.isoformat(), None)
        if now and len(nights) >= 7 and now <= mean(nights.values()) - SHORT_SLEEP_H:
            out.append('You slept less than usual, which can hold water in the body.')
    hours = _hours_later(db, rider_id, was_day, day)
    if hours and (hours > 0) == up:
        out.append(f"You weighed {abs(hours)} hours {'later' if hours > 0 else 'earlier'} in the day than the last time.")
    return out[:4]


def _hours_later(db, rider_id, was_day, day):
    """How much later in the day this weigh-in was than the last, in whole hours: only for two typed in on their own day, whose time is when they
    were typed. A scale's arrive with a sync. None for under three hours."""
    from services import tz
    at = []
    for d in (was_day, day):
        r = db.execute("SELECT createdAt FROM WeightLog WHERE riderId=? AND logDate=? AND source='manual'", [rider_id, d.isoformat()]).fetchone()
        try:
            when = datetime.fromisoformat(f'{r[0]}+00:00').astimezone(tz.zone()) if r and r[0] else None
        except ValueError:
            when = None
        if when is None or when.date() != d:
            return None
        at.append(when.hour * 60 + when.minute)
    hours = round((at[1] - at[0]) / 60)
    return hours if abs(hours) >= 3 else None
