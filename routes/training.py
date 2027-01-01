"""The Training pages: the calendar of planned workouts, one workout, the plan builder (services/training_plan.py), the workout builder
(services/workout_builder.py), and fitness, zones and power
curve (services/training_load.py). Always the request's own athlete: nobody plans for a friend."""
import calendar
import json
from datetime import date, datetime, timedelta

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.datastructures import MultiDict

from database import get_db
from services import (event_page, event_route, exercises, jobs, periods, plan_progress, planned_routes, sports, training_auto, training_load, training_plan, tz, units, whose,
                      workout_ai, workout_builder)
from services import streams as activity_streams

bp = Blueprint('training', __name__, url_prefix='/training')

BUSY = 'The AI writes a different plan now. Try again in some minutes.'
SPANS = (90, 180, 365, 0)            # days of the fitness chart; 0 is everything


def _me():
    rid = whose.rider_id()
    if rid is None:
        abort(404)
    return rid


def _figures(db, rid):
    """(rows, Thresholds, days of form) or (None, None, []) while a job makes the training figures."""
    if not training_load.ready(db, rid):
        return None, None, []
    rows, th = training_load.rated(db, rid)
    return rows, th, training_load.form_series(rows)


def _back(error=None, **args):
    return redirect(url_for('training.index', error=error, **args))


def _month(text):
    try:
        return date.fromisoformat(f'{text}-01')
    except ValueError:
        return tz.today().replace(day=1)


# ── The calendar ────────────────────────────────────────────────────────────

@bp.route('')
def index():
    from services.ai import get_chat, missing_key_message
    db, rid, today = get_db(), _me(), tz.today()
    first = _month(request.args.get('month', ''))
    week_start = periods.for_request().week_start
    weeks = calendar.Calendar(week_start).monthdatescalendar(first.year, first.month)
    since, until = weeks[0][0].isoformat(), weeks[-1][-1].isoformat()
    rows, th, days = _figures(db, rid)
    planned = training_plan.workouts(db, rid, since, until, th)
    used = {w['activity']['id'] for w in planned if w['activity']}
    loads = {r['id']: r['load'] for r in rows or []}
    on = {}
    for w in planned:
        on.setdefault(w['day'], {'planned': [], 'other': []})['planned'].append(w)
    for a in db.execute('SELECT id, name, sportType, date(startDateLocal) AS day, COALESCE(NULLIF(movingTime, 0), elapsedTime, 0) AS secs FROM Activity '
                        'WHERE riderId=? AND date(startDateLocal) BETWEEN ? AND ? ORDER BY startDateLocal', [rid, since, until]):
        if a['id'] not in used:
            on.setdefault(a['day'], {'planned': [], 'other': []})['other'].append(a)
    totals = []
    for week in weeks:
        ds = {d.isoformat() for d in week}
        totals.append({'planned': sum(w['load'] for w in planned if w['day'] in ds and not w['skipped']),
                       'done': round(sum(r['load'] for r in rows or [] if r['day'] in ds))})
    active = next(iter(training_plan.plans(db, rid, 'active')), None)
    job, failed = plan_progress.writing(db, rid)
    start = plan_progress.start(db, rid) if not active else None
    if start and start['state'] == 'failed':
        failed = None                                       # the card says it
    return render_template('training.html', start=start, weeks=weeks, totals=totals, on=on, first=first, today=today, loads=loads,
                           before=(first - timedelta(days=1)).strftime('%Y-%m'), after=(first + timedelta(days=31)).strftime('%Y-%m'),
                           day_names=[periods.DAY_NAMES[(week_start + n) % 7] for n in range(7)], pending=rows is None,
                           suggestions=training_plan.suggestions(db, rid, th, days[-1] if days else None), form=days[-1] if days else None,
                           form_words=training_load.form_words(days[-1]) if days else None, plan=active,
                           progress=training_plan.progress(db, rid, active, th) if active else None,
                           draft=next(iter(training_plan.plans(db, rid, 'draft')), None), job=job, error=request.args.get('error') or failed,
                           auto=training_auto.settings(db), no_ai=missing_key_message('to get a training plan') if get_chat() is None else None)


@bp.route('/automatic', methods=['POST'])
def save_automatic():
    """The Automatic changes card: which changes Headwind makes without a question."""
    db = get_db()
    _me()
    training_auto.save(db, rules='rules' in request.form, ai='ai' in request.form)
    db.commit()
    training_auto.WAKE.set()
    flash('Saved.', 'success')
    return redirect(url_for('training.index') + '#automatic')


@bp.route('/suggestion', methods=['POST'])
def suggestion():
    """Make a change that a suggestion offers."""
    db, rid = get_db(), _me()
    _, th, days = _figures(db, rid)
    try:
        training_plan.accept(db, rid, request.form.get('id', 0, type=int), request.form.get('action'), days[-1] if days else None, th)
    except ValueError as e:
        return _back(str(e))
    db.commit()
    return _back()


# ── One workout ─────────────────────────────────────────────────────────────

def _workout(db, rid, wid, th=None):
    row = training_plan.get(db, rid, wid)
    if row is None:
        abort(404)
    p = training_plan.plan(db, rid, row['planId']) if row['planId'] else None
    w = next(w for w in training_plan.workouts(db, rid, row['day'], row['day'], th, row['planId'] if p and p['state'] != 'active' else None) if w['id'] == wid)
    return w, p


def _can_rate(w, p):
    """Whether to ask how it was: a workout with exercises, of today or before, which the athlete did or can still say they did."""
    return bool(exercises.guide(w['steps'])) and (w['activity'] or sports.family(w['sport']) == 'gym') and w['day'] <= tz.today().isoformat() and not w['skipped'] and not (p and p['state'] == 'draft')


def _can_swap(db, rid, w):
    routine = workout_builder.active(db, rid) if w['routineId'] else None
    return bool(routine and routine['id'] == w['routineId'] and w['status'] in ('today', 'planned') and not w['keep'] and not w['was'])


@bp.route('/workout/<int:wid>')
def workout(wid):
    db, rid = get_db(), _me()
    _, th, _ = _figures(db, rid)
    w, p = _workout(db, rid, wid, th)
    checked = []
    if w['activity']:
        a = db.execute(f"SELECT {activity_streams.sql()} FROM Activity WHERE id=?", [w['activity']['id']]).fetchone()
        checked = training_plan.compliance(w['steps'], json.loads(a['streams']) if a and a['streams'] else {}, th, w['day'])
    return render_template('training_workout.html', w=w, plan=p, steps=training_plan.describe(w['steps'], th, w['day']), checked=checked,
                           guide=exercises.guide(w['steps']), feels=workout_builder.FEELS, can_rate=_can_rate(w, p), can_swap=_can_swap(db, rid, w))


def _form(w, wid=None, error=None):
    db, rid = get_db(), _me()
    _, th, _ = _figures(db, rid)
    known = {m: training_plan.target_text({'metric': m, 'low': 100, 'high': 100}, th, w['day']) for m, kind in training_plan.METRICS.items()
             if th and th.on(kind, w['day'] or tz.today().isoformat())[0]}
    page = render_template('training_edit.html', w=w, wid=wid, error=error, sport_tree=sports.tree(), kinds=training_plan.KINDS, known=known, names=exercises.NAMES)
    return page, 400 if error else 200


def _posted():
    try:
        steps = json.loads(request.form.get('steps') or '[]')
    except ValueError:
        steps = []
    return {k: request.form.get(k) for k in ('day', 'sport', 'title', 'why')} | {'important': bool(request.form.get('important')), 'steps': steps}


@bp.route('/workout/new', methods=['GET', 'POST'])
def new_workout():
    db, rid = get_db(), _me()
    if request.method == 'GET':
        last = db.execute('SELECT sportType FROM Activity WHERE riderId=? ORDER BY startDateLocal DESC LIMIT 1', [rid]).fetchone()
        sport = last['sportType'] if last and last['sportType'] in sports.SPORTS else 'Ride'
        return _form({'day': request.args.get('day') or tz.today().isoformat(), 'sport': sport, 'title': '', 'why': '', 'important': 0,
                      'steps': [{'kind': 'work', 'secs': 3600}]})
    w = _posted()
    try:
        wid = training_plan.add(db, rid, training_plan.clean_workout(w))
    except ValueError as e:
        return _form(w, error=str(e))
    db.commit()
    return redirect(url_for('training.workout', wid=wid))


@bp.route('/workout/<int:wid>/edit', methods=['GET', 'POST'])
def edit_workout(wid):
    db, rid = get_db(), _me()
    w, _ = _workout(db, rid, wid)
    if request.method == 'GET':
        return _form(w, wid)
    w = _posted()
    try:
        training_plan.edit(db, rid, wid, training_plan.clean_workout(w))
    except ValueError as e:
        return _form(w, wid, str(e))
    db.commit()
    return redirect(url_for('training.workout', wid=wid))


@bp.route('/workout/<int:wid>/<any(move, skip, undo, delete):what>', methods=['POST'])
def change_workout(wid, what):
    db, rid = get_db(), _me()
    w, p = _workout(db, rid, wid)
    if what == 'move':                                      # the calendar's drag, which asks for JSON
        try:
            training_plan.move(db, rid, wid, request.form.get('day'))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        db.commit()
        return jsonify(ok=True)
    if what == 'skip':
        db.execute('UPDATE PlannedWorkout SET skipped = 1 - skipped WHERE id=? AND riderId=?', [wid, rid])
    elif what == 'undo':
        training_plan.undo(db, rid, wid)
    else:
        db.execute('DELETE FROM PlannedWorkout WHERE id=? AND riderId=?', [wid, rid])
    db.commit()
    if what == 'delete':
        return redirect(url_for('training.plan', pid=p['id'])) if p and p['state'] == 'draft' else _back(month=w['day'][:7])
    return redirect(url_for('training.workout', wid=wid))


@bp.route('/workout/<int:wid>/done', methods=['POST'])
def workout_done(wid):
    """How a workout with exercises was. Without a recording of it, this also adds the activity, with the planned time."""
    from services import manual_activity
    db, rid = get_db(), _me()
    w, p = _workout(db, rid, wid)
    if not _can_rate(w, p) or request.form.get('feel') not in workout_builder.FEELS:
        abort(400)
    if not w['activity']:
        now = tz.now().replace(tzinfo=None, second=0, microsecond=0)
        start = datetime.combine(date.fromisoformat(w['day']), datetime.min.time())
        start = max(start, now - timedelta(seconds=w['secs'])) if w['day'] == tz.today().isoformat() else start + timedelta(hours=12)
        got = manual_activity.create(db, rid, w['sport'], start.isoformat(), max(60, w['secs']), None, name=w['title'])
        training_plan.link(db, rid, wid, got['id'])
    workout_builder.felt(db, rid, wid, request.form['feel'])
    db.commit()
    return redirect(url_for('training.workout', wid=wid))


# ── The workout builder ─────────────────────────────────────────────────────

@bp.route('/builder')
def builder():
    """The active routine, or the questions for a new one."""
    db, rid = get_db(), _me()
    r = workout_builder.active(db, rid)
    if not r:
        return _builder_form(db, workout_builder.DEFAULTS, error=request.args.get('error'))
    today = tz.today()
    rows = [w for w in training_plan.workouts(db, rid, today.isoformat(), (today + timedelta(days=6)).isoformat()) if w['routineId'] == r['id']]
    since = max(r['startDate'], (today - timedelta(days=27)).isoformat())
    past = [w for w in training_plan.workouts(db, rid, since, today.isoformat()) if w['routineId'] == r['id'] and w['status'] != 'today']
    return render_template('training_routine.html', summary=workout_builder.summary(r['options']), workouts=_for_page(rows), error=request.args.get('error'),
                           **_ai_state(db, rid), due=len(past), done=sum(w['status'] in ('done', 'partly') for w in past), pull=workout_builder.nothing_to_pull(r['options']))


def _ai_state(db, rid):
    """What the builder pages say about the AI: whether it works now (ai_job) or waits with a draft (ai_draft), and why it cannot be used (no_ai)."""
    from services.ai import get_chat, missing_key_message
    return {'ai_job': plan_progress.writing(db, rid, workout_ai.JOB)[0], 'ai_draft': workout_ai.draft(db, rid) is not None,
            'no_ai': missing_key_message('to let the AI make your workouts') if get_chat() is None else None}


def _for_page(rows):
    for w in rows:
        w['lines'], w['weekday'], w['guide'] = training_plan.describe(w['steps']), f"{date.fromisoformat(w['day']):%a}", exercises.guide(w['steps'])
    return rows


def _builder_form(db, options, workouts=None, error=None, words=''):
    active = workout_builder.active(db, _me())
    page = render_template('training_builder.html', o=options, active=active, workouts=_for_page(workouts or []), error=error, b=workout_builder,
                           words=words, max_words=workout_ai.MAX_WORDS, **_ai_state(db, _me()),
                           equipment=exercises.EQUIPMENT, protect=exercises.PROTECT, day_names=periods.DAY_NAMES,
                           pull=bool(workouts) and workout_builder.nothing_to_pull(options))
    return page, 400 if error and request.method == 'POST' else 200


@bp.route('/builder/edit', methods=['GET', 'POST'])
def builder_edit():
    """The questions, for the fixed rules. POST `do`: show the first week (and save nothing), save the routine, or keep only its first workout."""
    db, rid = get_db(), _me()
    if request.method == 'GET':
        r = workout_builder.active(db, rid)
        return _builder_form(db, workout_builder.set_up(r['options'] if r else None))
    f = request.form
    try:
        options = workout_builder.clean(f)
    except ValueError as e:
        return _builder_form(db, _typed(f), error=str(e))
    if f.get('do') == 'save':
        workout_builder.save(db, rid, options)
        db.commit()
        flash('Your workouts are on the calendar.', 'success')
        return redirect(url_for('training.builder'))
    shown = workout_builder.preview(db, rid, options)
    if f.get('do') == 'one' and shown:
        wid = training_plan.add(db, rid, {**shown[0], 'important': 0})
        db.commit()
        return redirect(url_for('training.workout', wid=wid))
    return _builder_form(db, options, shown)


def _typed(f):
    """The answers as they are in the form, to show them again."""
    typed = {k: f.getlist(k) for k in ('goals', 'equipment', 'protect')} | {k: f.get(k) for k in ('style', 'level', 'minutes')}
    return {**typed, 'days': [int(d) for d in f.getlist('days') if d in tuple('0123456')]}


@bp.route('/builder/ai', methods=['GET', 'POST'])
def builder_ai():
    """The workouts that the AI made, as a draft. POST asks the AI: for new workouts if the form has the answers (`answers`), and if not, for the
    change to the draft or the routine that `words` describes."""
    from services.ai import get_chat, missing_key_message
    db, rid, f = get_db(), _me(), request.form
    job, error = plan_progress.writing(db, rid, workout_ai.JOB, 'the workouts')
    if request.method == 'POST' and not job:
        words, options = ' '.join((f.get('words') or '').split())[:workout_ai.MAX_WORDS], None
        try:
            if 'answers' in f:
                options = workout_builder.clean(f)
            elif not words:
                raise ValueError('Write the change that you want.')
            if get_chat() is None:
                raise ValueError(missing_key_message('to let the AI make your workouts'))
            if workout_ai.queue(db, rid, words, options) is None:
                raise ValueError('The AI makes different workouts now. Try again in some minutes.')
        except ValueError as e:
            if 'answers' in f:
                return _builder_form(db, _typed(f), error=str(e), words=words)
            return redirect(url_for('training.builder_ai' if workout_ai.draft(db, rid) else 'training.builder', error=str(e)))
        db.commit()
    if request.method == 'POST':
        return redirect(url_for('training.builder_ai'))
    draft, active = workout_ai.draft(db, rid), workout_builder.active(db, rid)
    if not (job or draft):
        asked = (jobs.last(db, workout_ai.JOB) or {'args': {}})['args'] if error else {}
        if asked.get('options'):                            # it failed: the answers and the words, to try again
            return _builder_form(db, asked['options'], error=error, words=asked['words'])
        return redirect(url_for('training.builder', error=request.args.get('error') or error))
    return render_template('training_builder_ai.html', job=job, error=request.args.get('error') or error, active=active, max_words=workout_ai.MAX_WORDS,
                           ai=draft['options']['ai'] if draft else None, summary=workout_builder.summary(draft['options']) if draft else None,
                           workouts=_for_page(workout_builder.preview(db, rid, draft['options'])) if draft else [])


@bp.route('/builder/ai/<any(use, discard, rules):what>', methods=['POST'])
def builder_ai_done(what):
    """use the draft of the AI, discard it, or let the rules select the exercises of the routine again."""
    db, rid = get_db(), _me()
    if what == 'use' and workout_ai.use(db, rid):
        flash('Your workouts are on the calendar.', 'success')
    elif what == 'discard':
        workout_ai.discard(db, rid)
    elif what == 'rules':
        workout_builder.without_ai(db, rid)
    db.commit()
    return redirect(url_for('training.builder'))


@bp.route('/builder/end', methods=['POST'])
def builder_end():
    db = get_db()
    workout_builder.end(db, _me())
    db.commit()
    return _back()


@bp.route('/builder/exercise', methods=['POST'])
def builder_exercise():
    """Do not give an exercise any more, or permit it again."""
    db, rid, wid = get_db(), _me(), request.form.get('workout', type=int)
    try:
        workout_builder.avoid(db, rid, request.form.get('exercise'), again='again' in request.form)
    except ValueError as e:
        return redirect(url_for('training.builder', error=str(e)))
    db.commit()
    return redirect(url_for('training.workout', wid=wid) if wid and training_plan.get(db, rid, wid) else url_for('training.builder'))


# ── The plan builder ────────────────────────────────────────────────────────

def _routes(db, rid):
    return db.execute('SELECT id, name, distance FROM PlannedRoute WHERE riderId=? OR riderId IS NULL ORDER BY createdAt DESC, id DESC', [rid]).fetchall()


def _gpx(db, rid):
    """The id of the saved route that the GPX file in the form becomes, or None without a file. ValueError if it has no route."""
    f = request.files.get('gpx')
    if not f or not f.filename:
        return None
    data = f.read()
    try:
        got = planned_routes.from_gpx(data, f.filename)
    except Exception:
        got = None
    if not got:
        raise ValueError('Headwind cannot find a route in this file. Select a GPX file.')
    route_id, _ = planned_routes.save(db, rid, got['name'], track=got['track'], source='gpx', sport=got['sportType'])
    db.commit()
    from services import route_heights
    route_heights.queue(db, rid, [route_id])
    g.gpx_words = event_route.file_words(data)
    return route_id


def _event_date(text):
    """The date of the event as YYYY-MM-DD, or None. ValueError for one that a plan cannot reach."""
    if not (text or '').strip():
        return None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise ValueError('The date of the event is not correct.') from None
    if not 0 < (day - tz.today()).days <= 7 * training_plan.MAX_WEEKS:
        raise ValueError(f'The event must be in the next {training_plan.MAX_WEEKS} weeks.')
    return day.isoformat()


def _weeks_to(day):
    return ((date.fromisoformat(day) - tz.today()).days + 6) // 7


def _event_page(db, rid, goal, options, route_id, error=None):
    """What Headwind found about the event, for the athlete to correct, and the question what the AI can get. It is asked for each new plan, and
    no answer is saved."""
    f, again = request.form, 'event' in request.form
    row, track = event_route.track_of(db, rid, route_id) if route_id else (None, None)
    sport = f.get('sport') if again else (row['sportType'] if row and row['sportType'] in sports.SPORTS else options['sports'][0] if len(options['sports']) == 1 else None)
    found = event_route.figures(track, sport) if track else None
    url, page = (f.get('url') or '').strip(), {'title': '', 'text': f.get('page', '')}
    if url and not again:
        try:
            page = event_page.fetch(url)
        except event_page.PageError as e:
            error = str(e)
    day = f.get('date', '')
    if not again:
        try:
            day = _event_date(day) or ''
        except ValueError as e:
            error = error or str(e)
        else:
            options = {**options, 'weeks': max(options['weeks'], _weeks_to(day))} if day else options
    typed = {k: f.get(k, '') for k in ('distance', 'climb', 'time')} if again else plan_progress.as_typed(
        {'distance_km': found['distance_km'], 'climb_m': found['climb_m']} if found else {})
    return render_template('training_event.html', goal=goal, options=options, route=row, url=url, page=page, error=error, day=day, sport=sport, typed=typed,
                           name=f.get('name') if again else row['name'] if row else page['title'], terrain=f.get('terrain') if again else g.get('gpx_words', ''),
                           found=event_route.for_page(event_route.clean('', None, found, '', route=found)) if found else None,
                           line=len(event_route.line(db, rid, track)) if track else 0, send_line='send_line' in f, send_page='send_page' in f,
                           tomorrow=(tz.today() + timedelta(days=1)).isoformat(), units=units.spec(), sport_tree=sports.tree(), max_weeks=training_plan.MAX_WEEKS)


def _event(db, rid, options, route_id):
    """(options with the event, what the AI can get of it) from the page of the event. ValueError in words."""
    f = request.form
    day = _event_date(f.get('date'))
    if day and options['weeks'] < _weeks_to(day):
        raise ValueError(f'The plan must have {_weeks_to(day)} weeks or more, because the event is after its last week.')
    typed = plan_progress.from_form({'kind': 'event'}, f)
    row, track = event_route.track_of(db, rid, route_id) if route_id else (None, None)
    event = event_route.clean(f.get('name'), day, typed, f.get('terrain'), f.get('url'), row['id'] if row else None,
                              event_route.figures(track, typed['sport']) if track else None)
    if typed['sport'] and typed['sport'] not in options['sports']:
        options = {**options, 'sports': [*options['sports'], typed['sport']]}
    page = (f.get('page') or '').strip()[:event_page.MAX_TEXT]
    return {**options, 'event': event}, {**({'line': True} if track and 'send_line' in f else {}), **({'page': page} if page and 'send_page' in f else {})}


@bp.route('/plan', methods=['GET', 'POST'])
def build():
    from services.ai import get_chat, missing_key_message
    db, rid = get_db(), _me()
    job, error = plan_progress.writing(db, rid)
    goal = ' '.join((request.form.get('goal') or '').split())
    route_id = request.form.get('route', type=int)
    if request.method == 'POST' and not job:
        try:
            route_id = _gpx(db, rid) or route_id
            if not 10 <= len(goal) <= training_plan.MAX_GOAL_TEXT:
                raise ValueError(f'Write your goal in 10 to {training_plan.MAX_GOAL_TEXT:,} characters.')
            options = training_plan.clean_options(request.form)
            if get_chat() is None:
                raise ValueError(missing_key_message('to get a training plan'))
            permitted = {}
            if 'event' in request.form:                     # the answers on the page of the event
                try:
                    options, permitted = _event(db, rid, options, route_id)
                except ValueError as e:
                    return _event_page(db, rid, goal, options, route_id, str(e)), 400
            elif route_id or any((request.form.get(k) or '').strip() for k in ('url', 'date')):
                return _event_page(db, rid, goal, options, route_id)
            if training_plan.queue(db, rid, what='draft', goal=goal, options=options, **permitted) is None:
                raise ValueError(BUSY)
            db.commit()
            return redirect(url_for('training.build'))
        except ValueError as e:
            error = str(e)
    form = request.form
    if request.method == 'GET' and not job:
        again = plan_progress.asked(db, rid)
        plan_progress.seen(db, rid)
        if again:                                           # the AI could not make it: the answers are still in the form
            o, goal = again['options'], again['goal']
            route_id = (o.get('event') or {}).get('route_id')
            form = MultiDict([('hours', f"{o['hours']:g}"), ('weeks', str(o['weeks'])), *(('days', str(d)) for d in o['days']), *(('sports', s) for s in o['sports'])])
    since = (tz.today() - timedelta(days=90)).isoformat()
    mine = {r[0] for r in db.execute('SELECT DISTINCT sportType FROM Activity WHERE riderId=? AND date(startDateLocal)>=?', [rid, since])}
    page = render_template('training_build.html', job=job, error=error, goal=goal, sport_tree=sports.tree(), day_names=periods.DAY_NAMES,
                           chosen=set(form.getlist('sports')) or mine, days=set(form.getlist('days')) or set('0123456'),
                           routes=_routes(db, rid), route_id=route_id, url=request.form.get('url', ''), date=request.form.get('date', ''),
                           tomorrow=(tz.today() + timedelta(days=1)).isoformat(), hours=form.get('hours', '6'), weeks_n=form.get('weeks', '12'), max_weeks=training_plan.MAX_WEEKS,
                           no_ai=missing_key_message('to get a training plan') if get_chat() is None else None, block=training_plan.BLOCK_WEEKS)
    return page, 400 if error and request.method == 'POST' else 200


def _plan(db, rid, pid):
    return training_plan.plan(db, rid, pid) or abort(404)


@bp.route('/plan/<int:pid>')
def plan(pid):
    db, rid = get_db(), _me()
    p = _plan(db, rid, pid)
    _, th, _ = _figures(db, rid)
    rows = training_plan.workouts(db, rid, p['startDate'], p['endDate'], th, plan_id=pid)
    first, blocks = date.fromisoformat(p['startDate']), {}
    for w in rows:
        w['lines'], w['weekday'] = training_plan.describe(w['steps'], th, w['day']), f"{date.fromisoformat(w['day']):%a}"
        blocks.setdefault((date.fromisoformat(w['day']) - first).days // 7, []).append(w)
    count = (date.fromisoformat(p['endDate']) - first).days // 7 + 1
    outline = {(date.fromisoformat(w['start']) - first).days // 7: w for w in p['weeks']}
    weeks = [{'start': (first + timedelta(days=7 * n)).isoformat(), 'outline': outline.get(n), 'workouts': blocks.get(n, [])} for n in range(count)]
    job, error = plan_progress.writing(db, rid)
    plan_progress.seen(db, rid)
    planned_to = max((w['day'] for w in rows), default=p['startDate'])
    return render_template('training_plan.html', plan=p, event=event_route.for_page(p['options']['event']) if p['options'].get('event') else None,
                           route_here=bool(p['options'].get('event') and event_route.track_of(db, rid, p['options']['event']['route_id'])[0]), restore=training_plan.can_undo_rebuild(p), figures=[plan_progress.as_typed(g) for g in p['goals']], units=units.spec(), sport_tree=sports.tree(), weeks=weeks, job=job, error=request.args.get('error') or error,
                           progress=training_plan.progress(db, rid, p, th) if p['state'] != 'draft' else None,
                           active=next(iter(training_plan.plans(db, rid, 'active')), None),
                           more=p['state'] == 'active' and date.fromisoformat(planned_to) + timedelta(days=7) < date.fromisoformat(p['endDate']))


@bp.route('/plan/<int:pid>/<any(use, end, delete, revise, extend, restore):what>', methods=['POST'])
def change_plan(pid, what):
    db, rid = get_db(), _me()
    p = _plan(db, rid, pid)
    if what in ('revise', 'extend'):
        words = ' '.join((request.form.get('words') or '').split())[:training_plan.MAX_GOAL_TEXT]
        if what == 'revise' and not words:
            return redirect(url_for('training.plan', pid=pid, error='Write the change that you want.'))
        if not plan_progress.writing(db, rid)[0]:
            if training_plan.queue(db, rid, what=what, plan=pid, **({'words': words} if what == 'revise' else {})) is None:
                return redirect(url_for('training.plan', pid=pid, error=BUSY))
            db.commit()
        return redirect(url_for('training.plan', pid=pid))
    if what == 'use' and p['state'] == 'draft':
        training_plan.use(db, rid, pid)
    elif what == 'restore':
        training_plan.undo_rebuild(db, rid, p)
        db.commit()
        return redirect(url_for('training.plan', pid=pid))
    elif what == 'end':
        training_plan.end(db, rid, pid)
    elif what == 'delete':
        training_plan.delete(db, rid, pid)
    db.commit()
    return _back()


@bp.route('/plan/<int:pid>/goal/<int:n>', methods=['POST'])
def goal_figures(pid, n):
    """The distance, the climb and the targets of one goal of a plan, for its predicted time and its progress."""
    db, rid = get_db(), _me()
    p = _plan(db, rid, pid)
    if n >= len(p['goals']):
        abort(404)
    try:
        training_plan.set_figures(db, rid, pid, n, plan_progress.from_form(p['goals'][n], request.form))
    except ValueError as e:
        return redirect(url_for('training.plan', pid=pid, error=str(e)))
    db.commit()
    return redirect(url_for('training.plan', pid=pid))


# ── Fitness ─────────────────────────────────────────────────────────────────

@bp.route('/fitness')
def fitness():
    db, rid, today = get_db(), _me(), tz.today()
    span = request.args.get('days', 180, type=int)
    span = span if span in SPANS else 180
    rows, th, days = _figures(db, rid)
    if rows is None:
        return render_template('training_fitness.html', pending=True, span=span, spans=SPANS)
    now, limits = today.isoformat(), []
    for kind, (name, unit, lo, hi) in training_load.THRESHOLDS.items():
        value, how = th.on(kind, now)
        pace = kind == 'run_pace'
        limits.append({'kind': kind, 'name': name, 'unit': units.spec()['pace'] if pace else unit, 'how': how, 'lo': lo, 'hi': hi, 'pace': pace,
                       'value': value, 'text': None if value is None else units.fmt_pace(value) if pace else f'{value:.0f} {unit}'})
    zones = []
    for metric, kind, title in (('power', 'ftp', 'Power'), ('hr', 'lthr', 'Heart rate'), ('pace', 'run_pace', 'Run pace')):
        value = th.on(kind, now)[0]
        if value:
            say = units.fmt_pace if metric == 'pace' else (lambda v, u=training_load.THRESHOLDS[kind][1]: f'{v:.0f} {u}')
            zones.append({'title': title, 'rows': [{'name': n, 'text': f'Less than {say(b)}' if not a else f'{say(a)} to {say(b)}' if b else f'{say(a)} or more'}
                                                   for n, a, b in training_load.zone_ranges(metric, value)]})
    history = [dict(r, name=training_load.THRESHOLDS[r['kind']][0], text=units.fmt_pace(r['value']) if r['kind'] == 'run_pace'
                    else f"{r['value']:.0f} {training_load.THRESHOLDS[r['kind']][1]}")
               for r in db.execute('SELECT id, kind, fromDate, value FROM TrainingThreshold WHERE riderId=? ORDER BY fromDate DESC, kind', [rid])]
    recent = training_load.power_curve(rows, (today - timedelta(days=90)).isoformat())
    best = training_load.power_curve(rows)
    return render_template('training_fitness.html', pending=False, span=span, spans=SPANS, days=days[-span:] if span else days, now=days[-1] if days else None,
                           words=training_load.form_words(days[-1]) if days else None, limits=limits, zones=zones, history=history, recent=recent, best=best,
                           recent_by={c['secs']: c for c in recent}, today=now, error=request.args.get('error'))


def _mps(text):
    """A pace typed as minutes:seconds in the athlete's unit, in m/s."""
    try:
        m, s = (text or '').strip().split(':')
        secs = int(m) * 60 + int(s)
        if not (0 <= int(s) < 60 and secs > 0):
            raise ValueError
    except ValueError:
        raise ValueError(f"Write the pace as minutes and seconds, for example 5:30 {units.spec()['pace']}.") from None
    return units.spec()['distM'] / secs


@bp.route('/threshold', methods=['POST'])
def save_threshold():
    db, kind, value = get_db(), request.form.get('kind'), request.form.get('value')
    try:
        training_load.set_threshold(db, _me(), kind, _mps(value) if kind == 'run_pace' else value, request.form.get('from') or tz.today().isoformat())
    except ValueError as e:
        return redirect(url_for('training.fitness', error=str(e)) + '#thresholds')
    db.commit()
    return redirect(url_for('training.fitness') + '#thresholds')


@bp.route('/threshold/<int:tid>/delete', methods=['POST'])
def delete_threshold(tid):
    db = get_db()
    training_load.delete_threshold(db, _me(), tid)
    db.commit()
    return redirect(url_for('training.fitness') + '#thresholds')
