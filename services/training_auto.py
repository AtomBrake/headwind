"""The changes that Headwind makes to the planned workouts by itself, for an athlete who asked for that on the Training page. Both switches
start off, and with them off everything here is only a suggestion (training_plan.suggestions).

  Settings.trainingAuto    the rules: ease, move and more, as if the athlete had pressed the button on each suggestion
  Settings.trainingAutoAi  'rebuild': the AI writes the rest of the plan again after a break. It sends data to a provider and can cost money, so
                           it has a switch of its own, runs only once the athlete trains again, and is tried once for each break

run() is a loop of the worker's (app._training_auto). It does nothing before START_HOUR: just after midnight, yesterday's activities can still be
on their way, and a notification would wake someone. A change to today's workouts, more load and a new plan are news (services/news.py); a
workout that moves from one other day to another only says so on the calendar. A workout whose automatic change the athlete undid is left alone."""
import logging

from services import features, jobs, sports, training_load, training_plan, tz

log = logging.getLogger(__name__)

WAKE = jobs.Wake('training_auto')
START_HOUR = 5
RULES = ('ease', 'move', 'more')


def settings(db):
    """{'rules', 'ai'}: the two switches."""
    r = db.execute('SELECT trainingAuto, trainingAutoAi FROM Settings WHERE id=1').fetchone()
    return {'rules': bool(r and r['trainingAuto']), 'ai': bool(r and r['trainingAutoAi'])}


def save(db, rules, ai):
    """Does not commit."""
    db.execute('INSERT INTO Settings (id, trainingAuto, trainingAutoAi) VALUES (1, ?, ?) '
               'ON CONFLICT(id) DO UPDATE SET trainingAuto=excluded.trainingAuto, trainingAutoAi=excluded.trainingAutoAi', [int(rules), int(ai)])


def run(db):
    """Make the changes that are due for the owner. Returns the suggestions it accepted. Commits."""
    from services.whose import owner_rider_id
    on, rid = settings(db), owner_rider_id()
    if not (on['rules'] or on['ai']) or rid is None or not features.on('training', rid) or tz.now().hour < START_HOUR:
        return []
    if jobs.active(db, jobs.IN_TURN) or not training_load.ready(db, rid):     # half an import looks like missed workouts
        return []
    rows, th = training_load.rated(db, rid)
    days = training_load.form_series(rows)
    form = days[-1] if days else None
    done = []
    if on['rules']:
        _put_back(db, rid)
        while s := next((s for s in training_plan.suggestions(db, rid, th, form) if s['action'] in RULES and s['id'] not in {d['id'] for d in done}), None):
            before = training_plan.get(db, rid, s['id'])['day']
            training_plan.accept(db, rid, s['id'], s['action'], form, th, auto=True)
            done.append({**s, 'before': before})
        db.commit()                                         # before the messages, which can wait for a server
    if on['ai'] and (s := _rebuild(db, rid, th, form)):
        done.append(s)
    for s in done:
        _tell(db, rid, s)
    if done:
        from services import tasks
        tasks.record(db, 'training_auto', 'Automatic changes to workouts', '; '.join(f"{s['title']}: {s['action']}" for s in done))
    db.commit()
    return done


def _put_back(db, rider_id):
    """A missed workout that Headwind moved, back to its own day when an activity of its kind arrives late for that day. One that the athlete
    moved since stays. Does not commit."""
    today = tz.today().isoformat()
    for r in db.execute('SELECT * FROM PlannedWorkout WHERE riderId=? AND day>=? AND was IS NOT NULL AND activityId IS NULL', [rider_id, today]).fetchall():
        w = training_plan._load(r, None)
        was = w['was']
        if not was.get('auto') or was['action'] != 'move' or was['to'] != w['day'] or was['at'] <= was['day']:
            continue
        used = {x['activity']['id'] for x in training_plan.workouts(db, rider_id, was['day'], was['day']) if x['activity']}
        if any(a['id'] not in used and sports.family(a['sportType']) == sports.family(w['sport']) for a in db.execute(
                'SELECT id, sportType FROM Activity WHERE riderId=? AND date(startDateLocal)=?', [rider_id, was['day']])):
            training_plan.undo(db, rider_id, w['id'])
            db.execute('UPDATE PlannedWorkout SET keep=0 WHERE id=?', [w['id']])


def _rebuild(db, rider_id, th, form):
    """Queue the AI's new version of the plan for a break that ended, once for each break. The suggestion, or None."""
    p = next(iter(training_plan.plans(db, rider_id, 'active')), None)
    pause = training_plan.training_break(db, rider_id, p) if p else None
    if not pause or not pause['back']:
        return None
    for r in db.execute('SELECT id FROM Job WHERE kind=?', [training_plan.JOB]).fetchall():       # a try that failed isn't paid for again
        args = jobs.get(db, r['id'])['args']
        if args.get('what') == 'rebuild' and args.get('auto') and args['plan'] == p['id'] and args['since'] == pause['since']:
            return None
    s = next((s for s in training_plan.suggestions(db, rider_id, th, form) if s['action'] == 'rebuild'), None)
    if s:
        training_plan.accept(db, rider_id, s['id'], 'rebuild', form, th, auto=True)
    return s


def _tell(db, rider_id, s):
    """The news of one change, if it is any. Does not commit. A new plan says so itself when the AI has written it (training_plan._rebuild)."""
    from services import news
    today, page = tz.today().isoformat(), f"/training/workout/{s['id']}"
    if s['action'] == 'more':
        title, body, page = 'Your plan has more load', f"{s['reason']} Some workouts of the next 7 days are now longer.", '/training'
    elif s['action'] == 'ease':
        title, body = f"Easy session today instead of {s['title']}", s['reason']
    elif s['action'] == 'move' and s['before'] == today:
        title, body = f"{s['title']} is now on {training_plan._date(s['to'])}", s['reason']
    elif s['action'] == 'move' and s['to'] == today:
        title, body = f"{s['title']} is now today", s['reason']
    else:
        return
    news.tell(db, 'training', title, f'{body} You can undo this change on the page of the workout.', page, rider_id)
