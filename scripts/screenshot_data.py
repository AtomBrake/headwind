"""What a demo build does not have and the pictures of the docs need: photos, Zwift activities (two with a second
recording), the heights of the Watch, a training plan and a routine from the Workout builder. scripts/screenshots.py puts it into its own copy of the build. It is not in the public demo.

All of it is made here. The photos are the CC0 ones of the demo (demo/demo_photos.py), the Zwift tracks follow the routes that come with Headwind
(services/zwift_data), and the plan is written below: no AI is asked. No coordinate of a real activity is in it.

photos() goes before the dates move, because each photo is on a day in its own season. The others count from today, and go after."""
import json
import math
import os
import random
import sys
from datetime import datetime, time, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(os.path.dirname(HERE), 'demo')
EVENT_ROUTE = 'Grassington 103 km loop'     # a planned route of the demo (demo/generate_demo_db.py)
EVENT = 'Dales Hundred'                     # not a real event
GOAL = 'Finish the Dales Hundred, a hilly 102 km ride, in less than 5 hours. I also want to raise my FTP to 260 W.'
ROUTINE = {'goals': ['strength', 'flexibility', 'sport'], 'style': 'mix', 'equipment': ['bar', 'dumbbells'], 'level': 'some', 'minutes': 30, 'days': [0, 2, 4],
           'protect': []}
# (days ago, route of Zwift, laps, True for a ride, metres a second)
ZWIFT = ((3, 'volcano-flat', 3, True, 9.4), (10, 'tempus-fugit', 1, True, 10.1), (17, 'volcano-flat', 2, True, 9.1), (24, 'greater-london-flat', 2, True, 9.2),
         (31, 'park-perimeter-loop', 2, True, 8.4), (38, 'volcano-flat', 2, True, 8.8), (45, 'champs-elysees', 4, True, 9.0), (52, 'castle-crit', 6, True, 8.9),
         (59, 'glasgow-crit-circuit', 7, True, 8.7), (66, 'tempus-fugit', 1, True, 9.6), (13, 'flat-route', 1, False, 2.9), (34, 'flat-route', 1, False, 2.8))

TWICE = (3, 10)                             # days ago, of the rides that have two recordings


def photos(db, db_path, cache):
    """The photos of the demo on its activities, from the cache of the build or from Wikimedia Commons. For a build from before it had them."""
    sys.path.insert(0, DEMO)
    import demo_photos
    if db.execute('SELECT 1 FROM ActivityPhoto LIMIT 1').fetchone():
        return
    files = demo_photos.fetch(cache, 'Headwind-screenshots')
    print('photos: %d on %d activities' % demo_photos.attach(db, db_path, _rider(db), files))


def add(db):
    """The Zwift activities, the heights of the Watch, the plan and the routine. Commits."""
    from services import training_load, zwift_routes
    rider = _rider(db)
    _zwift(db, rider)
    zwift_routes.fill(db)
    _watch_heights(db, rider)
    _plan(db, rider)
    _routine(db, rider)
    db.commit()
    training_load.fill(db, rider)               # or the first page that needs the figures asks you to wait


def _rider(db):
    return db.execute('SELECT MIN(id) FROM Rider').fetchone()[0]


def _watch_heights(db, rider):
    """The altimeter and the air pressure of the Watch on each run with a track, near the altitude that it has: the pictures show one of them."""
    from services import altitudes, streams
    rng = random.Random(11)
    for (rid,) in db.execute("SELECT id FROM Activity WHERE type='Run' AND riderId=?", [rider]).fetchall():
        s = streams.load(db, rid)
        ele = (s.get('altitude') or {}).get('data') or []
        if len(ele) < altitudes.MIN_POINTS:
            continue
        a = p = 0.0
        alt, hpa = [], []
        for i, m in enumerate(ele):
            mean = ele[max(0, i - 8):i + 9]
            m = sum(mean) / len(mean)
            a, p = 0.99 * a + rng.gauss(0, 0.05), 0.998 * p + rng.gauss(0, 0.12)
            alt.append(round(m + 4 + a, 1))
            hpa.append(round(altitudes.SEA_LEVEL_HPA * (1 - (m + 30 + p) / 44330.0) ** 5.255, 2))
        streams.save(db, rid, {**s, 'altimeter': {'data': alt}, 'pressure': {'data': hpa},
                               'phoneNear': {'data': [int(i > 0.6 * len(ele)) for i in range(len(ele))]}})


# ---------------------------------------------------------------- Zwift

def _zwift(db, rider):
    from services import tz, uploads, zwift, zwift_routes
    sys.path.insert(0, DEMO)
    from generate_demo_db import cumulative, gpx
    rng = random.Random(7)
    for ago, slug, laps, ride, mps in ZWIFT:
        route = zwift_routes.routes()[slug]
        line = zwift_routes.line(route)
        track = line * laps
        far = cumulative(track)
        start = datetime.combine(tz.today() - timedelta(days=ago), time(18, rng.randrange(5, 50)), tzinfo=tz.zone()).astimezone(timezone.utc)
        points, i, metres, secs, pulse = [], 1, 0.0, 0, 95.0
        waves = max(2, round(route.km / 2.5))                                    # hills in one lap, which add up to its climb
        high = route.climb / waves
        lap_m = far[-1] / laps
        while metres < far[-1]:
            slope = math.pi * waves * high / lap_m * math.sin(2 * math.pi * waves * metres / lap_m)      # the rise of `height` below, for each metre
            effort = 1 + 0.10 * math.sin(secs / 300) + rng.gauss(0, 0.03)
            v = max(mps * 0.45, mps * effort * (1 - 9 * slope if ride else 1 - 3 * slope))
            pulse += ((158 if ride else 152) * effort * (0.92 + 0.08 * min(1, secs / 900)) + 250 * slope - pulse) * 0.05
            while i < len(far) - 1 and far[i] < metres:
                i += 1
            f = (metres - far[i - 1]) / ((far[i] - far[i - 1]) or 1)
            lat, lng = (track[i - 1][k] + (track[i][k] - track[i - 1][k]) * f for k in (0, 1))
            height = 20 + high * (1 - math.cos(2 * math.pi * waves * metres / lap_m)) / 2
            watts = max(60, 178 * effort + 1500 * slope) if ride else None
            points.append((start + timedelta(seconds=secs), lat, lng, height, min(184, pulse), rng.gauss(88, 2) if ride else rng.gauss(84, 1), watts))
            secs += 2
            metres += 2 * v
        world = zwift.BY_SLUG[route.world]['name']
        sport = 'VirtualRide' if ride else 'VirtualRun'
        uploads.receive(db, rider, gpx=gpx(points, f'Zwift - {route.name} in {world}', sport), filename=f'zwift-{ago}.gpx', sport=sport,
                        name=f'Zwift - {route.name} in {world}')
        if ago in TWICE:                        # the watch recorded it also, without the power: Headwind sets this recording aside
            uploads.receive(db, rider, gpx=gpx([(*p[:6], None) for p in points[4:]], 'Indoor ride', sport), filename=f'watch-{ago}.gpx', sport=sport,
                            name='Indoor ride')


# ---------------------------------------------------------------- the plan

def _ride(title, why, minutes, sets=None, **more):
    """A workout with a steady middle, or with repeats: sets is (how many, minutes of work, minutes of recovery, low, high) in % of the FTP."""
    if sets:
        n, on, off, low, high = sets
        middle = [{'repeat': n, 'steps': [{'kind': 'work', 'secs': on * 60, 'target': {'metric': 'power', 'low': low, 'high': high}},
                                          {'kind': 'recovery', 'secs': off * 60, 'target': {'metric': 'power', 'low': 45, 'high': 55}}]}]
        left = minutes - n * (on + off)
    else:
        middle = [{'kind': 'work', 'secs': (minutes - 20) * 60, 'target': {'metric': 'power', 'low': 60, 'high': 75}}]
        left = 20
    steps = [{'kind': 'warmup', 'secs': left * 30, 'target': {'metric': 'power', 'low': 50, 'high': 65}}, *middle,
             {'kind': 'cooldown', 'secs': left * 30, 'target': {'metric': 'power', 'low': 45, 'high': 55}}]
    return {'sport': 'Ride', 'title': title, 'why': why, 'steps': steps, **more}


def _run(title, why, minutes):
    return {'sport': 'Run', 'title': title, 'why': why, 'steps': [{'kind': 'work', 'secs': minutes * 60, 'target': {'metric': 'effort', 'low': 3, 'high': 4}}]}


# (weekday, workout) of the four weeks that the plan has in full
WEEKS = (
    ((1, _ride('Tempo hills', 'Get used to long climbs at an effort that you can hold.', 60, (3, 10, 4, 80, 88))),
     (3, _run('Easy run', 'Keeps your legs strong, with no hard work.', 35)),
     (5, _ride('Long ride', 'The most important ride of the week. Go easy, and eat each hour.', 150, important=1))),
    ((1, _ride('Threshold repeats', 'Raises your FTP.', 65, (3, 8, 4, 95, 100), important=1)),
     (3, _run('Easy run', 'Keeps your legs strong, with no hard work.', 40)),
     (5, _ride('Long ride with climbs', 'Look for two or three climbs of 10 minutes or more.', 165, important=1))),
    ((1, _ride('Threshold repeats', 'One repeat more than last week.', 75, (4, 8, 4, 95, 100), important=1)),
     (3, _run('Easy run', 'Keeps your legs strong, with no hard work.', 40)),
     (5, _ride('Long ride with climbs', 'Nearly the time of the event. Try the food that you will use.', 195, important=1))),
    ((1, _ride('Easy ride', 'An easy week, thus your body gets stronger.', 45)),
     (3, _run('Short run', 'Very easy.', 25)),
     (5, _ride('Medium ride', 'Easy, on roads that you like.', 90))))
FOCUS = ('Base: steady climbs', 'Threshold: longer repeats', 'Threshold: one more repeat', 'Easy week', 'Climbs of 15 minutes', 'Climbs at the pace of the event',
         'The longest ride', 'Easy week', 'Event pace on hills', 'Less time, the same effort', 'Rest and the event')
HOURS = (4.1, 4.5, 5.2, 2.7, 5.5, 5.8, 6.3, 3.5, 5.6, 4.2, 6)


def _plan(db, rider):
    """A plan for a ride with a route, as the AI writes one (training_plan._check keeps it), which started the week before last."""
    from services import event_route, plan_progress, training_plan, tz
    today = tz.today()
    first = today - timedelta(days=today.weekday() + 7)
    end = first + timedelta(days=7 * len(FOCUS) - 1)
    day = (end - timedelta(days=1)).isoformat()
    route = db.execute('SELECT id FROM PlannedRoute WHERE name=?', [EVENT_ROUTE]).fetchone()[0]
    found = event_route.figures(event_route.track_of(db, rider, route)[1], 'Ride')
    typed = {**plan_progress.clean('event', {}), 'sport': 'Ride', 'distance_km': found['distance_km'], 'climb_m': found['climb_m'], 'target_minutes': 300}
    event = event_route.clean(EVENT, day, typed, 'Quiet roads, with some rough ones on the high parts.', 'https://dales-hundred.example.org', route, found)
    event['notes'] = {'terrain': 'Long climbs out of the valleys, with open moor between them. The wind can be strong there.',
                      'surface': 'Tarmac for the full route. Some of the small roads are probably rough. This is an estimate.',
                      'demands': 'The climbs come one after the other, thus the start must be easy.'}
    options = {'sports': ['Ride', 'Run'], 'days': [1, 3, 5, 6], 'hours': 6.0, 'weeks': len(FOCUS), 'event': event}
    answer = {'name': EVENT, 'summary': 'Three rides and runs each week. The long ride gets longer, and the repeats raise your FTP. Each fourth week is easy.',
              'goals': [{'kind': 'event', 'text': f'{EVENT} in less than 5 hours', 'date': day},
                        {'kind': 'fitness', 'text': 'An FTP of 260 W', 'target_ftp': 260}],
              'weeks': [{'start': (first + timedelta(days=7 * n)).isoformat(), 'focus': f, 'hours': HOURS[n]} for n, f in enumerate(FOCUS)],
              'workouts': [{**w, 'day': (first + timedelta(days=7 * n + weekday)).isoformat()} for n, week in enumerate(WEEKS) for weekday, w in week]}
    got = training_plan._check(answer, options, first, first + timedelta(days=27), end, True)
    pid = training_plan._keep(db, rider, GOAL, options, first, end, got)
    training_plan.use(db, rider, pid)
    for w in training_plan.workouts(db, rider, first.isoformat(), (today - timedelta(days=1)).isoformat(), plan_id=pid):
        if not w['activity']:
            _did(db, rider, w, 28 if w['sport'] == 'Ride' else 10)


def _did(db, rider, w, kmh=0):
    """An activity of the planned time for a workout of an earlier day."""
    from services import manual_activity, training_plan
    got = manual_activity.create(db, rider, w['sport'], f"{w['day']}T17:30:00", w['secs'], kmh * w['secs'] / 3.6 or None, name=w['title'], avg_hr=138)
    training_plan.link(db, rider, w['id'], got['id'])


# ---------------------------------------------------------------- the routine

def _routine(db, rider):
    """A routine that started three weeks ago. The athlete did all its workouts but one."""
    from services import training_plan, tz, workout_builder
    today = tz.today()
    start = today - timedelta(days=21)
    with mock.patch.object(tz, 'today', lambda: start):
        workout_builder.save(db, rider, dict(ROUTINE))
    r = workout_builder.active(db, rider)
    past = [w for w in training_plan.workouts(db, rider, start.isoformat(), (today - timedelta(days=1)).isoformat()) if w['routineId'] == r['id']]
    for n, w in enumerate(past):
        if n != 3:
            if not w['activity']:
                _did(db, rider, w)
            workout_builder.felt(db, rider, w['id'], 'easy' if n in (4, 7) else 'right')
    workout_builder.refresh(db, rider, today=True)


def ai_week(db):
    """A draft week that the AI made for the same answers, for the picture of that page. Here the rules made it, and the texts are ours. Commits."""
    from services import tz, workout_ai, workout_builder
    rider = _rider(db)
    options = {**ROUTINE, 'avoid': [], 'levelFrom': tz.today().isoformat()}
    steps = workout_builder._steps(db, rider, options)
    options['ai'] = {'at': tz.today().isoformat(), 'steps': steps, 'days': workout_ai.week_of(options, steps),
                     'summary': 'Three full days for strength, with more work for your upper back. Each day ends with stretches for your hips.'}
    db.execute("INSERT INTO TrainingRoutine (riderId, options, state, startDate, madeTo) VALUES (?,?,'draft',?,?)",
               [rider, json.dumps(options), tz.today().isoformat(), tz.today().isoformat()])
    db.commit()
