import json
from datetime import timedelta

from flask import Blueprint, render_template, request
from database import query_db
from services import health, tz, whose

bp = Blueprint('garmin_page', __name__)

DAY_CHART_DAYS = 7                     # a day's chart older than this says nothing about now: the watch has been put away
DAY_CHART_MIN_MS = 60 * 60 * 1000      # nor do a few minutes' readings, from a watch switched on and off, or just after midnight


def _day_chart(column):
    """(date, readings) for the latest day in the last week whose Garmin readings in `column` ('hrStream' or 'bodyBatteryStream', as [epoch ms, value])
    span an hour or more, or (None, [])."""
    since = (tz.today() - timedelta(days=DAY_CHART_DAYS - 1)).isoformat()
    for r in query_db(f'SELECT date, {column} AS stream FROM GarminDaily WHERE date>=? AND {column} IS NOT NULL ORDER BY date DESC', [since]):
        stream = json.loads(r['stream'])
        if stream and stream[-1][0] - stream[0][0] >= DAY_CHART_MIN_MS:
            return r['date'], stream
    return None, []


@bp.route('/recovery')
def index():
    days = int(request.args.get('days', 60))

    # Garmin's figure for a day where it has one, else what the rider's iPhone sent from Apple Health (services/health)
    rows = health.recovery_days(whose.rider_id(), tz.today().isoformat(), days - 1)[::-1]

    # Dates that have a ride (for chart markers)
    ride_dates = {
        r['d'] for r in query_db(f'''
            SELECT DISTINCT date(startDateLocal) as d FROM Ride
            WHERE date(startDateLocal) >= date('now', ? || ' days') AND {whose.shown()}
        ''', [f'-{days}'])
    }

    # Build day-by-day series covering the full range (gaps → null)
    start = tz.today() - timedelta(days=days - 1)
    date_index = {r['date']: r for r in rows}

    labels, rhr, battery, sleep, steps, stress, has_ride, ready = [], [], [], [], [], [], [], []
    vitals = {}                                                    # key: its name and unit, with a value, the usual range and 'unusual' for each day
    stages = {'deep': [], 'rem': [], 'light': [], 'awake': []}     # a night without stages is drawn as one bar of its hours
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        r = date_index.get(d)
        labels.append(d)
        rhr.append(r['restingHR'] if r else None)
        battery.append(r['bodyBattery'] if r else None)
        ready.append(r['readiness'] if r else None)
        for v in r['vitals'] if r else []:
            series = vitals.setdefault(v['key'], {'key': v['key'], 'label': v['label'], 'unit': v['unit'], **{k: [None] * days for k in ('value', 'low', 'high', 'unusual')}})
            for k in ('value', 'low', 'high', 'unusual'):
                series[k][i] = v[k]
        sleep.append(r['sleepHours'] if r else None)
        staged = bool(r and r['sleepDeep'] is not None)
        for k, col in (('deep', 'sleepDeep'), ('rem', 'sleepRem'), ('light', 'sleepLight')):
            stages[k].append(r[col] if staged else None)
        stages['awake'].append(round(r['sleepAwakeMin'] / 60, 2) if staged and r['sleepAwakeMin'] else None)
        steps.append(r['steps'] if r else None)
        stress.append(r['stressScore'] if r else None)
        has_ride.append(1 if d in ride_dates else None)

    table_rows = [r for r in reversed(rows) if any([
        r['restingHR'], r['hrv'], r['bodyBattery'], r['sleepHours'], r['sleepScore'], r['steps'], r['stressScore']
    ])]

    hr_day, hr_stream = _day_chart('hrStream')
    bb_day, bb_stream = _day_chart('bodyBatteryStream')

    latest = next((r for r in table_rows if r['readiness'] is not None), None)
    from services.readiness import VITALS, words
    return render_template('garmin.html',
        readiness=ready, latest=latest, latest_words=words(latest['readiness']) if latest else None,
        vitals=[vitals[k] for k in VITALS if k in vitals],
        labels=labels,
        rhr=rhr,
        battery=battery,
        sleep=sleep,
        stages=stages if any(v is not None for v in stages['deep']) else None,
        steps=steps,
        stress=stress,
        has_ride=has_ride,
        table_rows=table_rows,
        days=days,
        hr_day=hr_day,
        hr_stream=hr_stream,
        bb_day=bb_day,
        bb_stream=bb_stream,
        source_label=' and '.join(name for key, name in (('garmin', 'Garmin'), (health.SOURCE, 'Apple Health'))
                                  if any(key in (r['source'] or '') for r in rows)),
    )
