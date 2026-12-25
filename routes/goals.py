"""The Goals page: the rider's weekly, monthly and yearly goals (services/goals.py). Challenges with friends are routes/challenges.py."""
from urllib.parse import urlencode

from flask import Blueprint, abort, redirect, render_template, request, url_for

from database import get_db, query_db
from services import goals, whose

bp = Blueprint('goals', __name__)


def _back(rider_id, error=None):
    args = [('rider', rider_id)] if rider_id and not query_db('SELECT isDefault FROM Rider WHERE id=?', [rider_id], one=True)['isDefault'] else []
    if error:
        args.append(('error', error))
    return redirect(url_for('goals.index') + ('?' + urlencode(args) if args else ''))


def _rider_id():
    """The rider a form is for (its hidden `rider`) when whose.viewable allows it, or the request's own."""
    view = whose.viewable(request.form.get('rider'))
    return view.id if view else whose.rider_id()


def _changed():
    """A goal added, changed or deleted: a new or changed one noted as it stands, so it's news only once it's reached from here
    (services/goal_news), and the Home Assistant sensors brought up to date."""
    from services import goal_news
    from services.mqtt import push_later
    db = get_db()
    goal_news.check_goals(db, send=False)
    db.commit()
    push_later()


def _posted_sport():
    """The sports the form picked, as services/goals takes them: a list of keys, one group (as the form had it), or None for every sport."""
    if request.form.get('every') or ('sports' not in request.form and request.form.get('sport') == 'all'):
        return None
    return request.form.getlist('sports') or request.form.get('sport') or []


def _form(db, rid, p, keys=None):
    """What the goal form (templates/_goal_form.html) picks from. keys: the sports ticked now, which it always shows."""
    from services import favourites, periods
    every = {k: goals.ROLLING_PERIOD_LABELS.get(k, f'every {k}') if p.mode == periods.ROLLING else f'every {k}' for k in goals.PERIODS}
    return {'metrics': goals.METRIC_LABELS, 'every': every, 'units_of': {m: goals.unit_label(m) for m in goals.METRICS},
            'sports': favourites.grouped(db, rid, keys, whole=True) if rid else {'groups': [], 'old': []}}


@bp.route('/goals')
def index():
    from routes.dashboard import _riders
    from services import periods, tz
    _, active_rider, rid = _riders(request.args)
    db = get_db()
    today, p = tz.today(), periods.for_request()
    return render_template('goals.html', active_rider=active_rider, rid=rid, goals=goals.goals(db, rid, today, p),
                           error=request.args.get('error'), form=_form(db, rid, p))


@bp.route('/goals/add', methods=['POST'])
def add_goal():
    rid = _rider_id()
    err = goals.add_goal(get_db(), rid, request.form.get('metric'), request.form.get('period'), _posted_sport(), request.form.get('target'))
    if not err:
        _changed()
    return _back(rid, err)


@bp.route('/goals/<int:gid>/edit', methods=['GET', 'POST'])
def edit_goal(gid):
    """Change a goal, on the form that adds one, filled in. Saving goes to the Goals page; an error shows the form again with what was typed."""
    from routes.dashboard import _riders
    from services import periods
    db, error = get_db(), None
    if request.method == 'POST':
        rid = _rider_id()
        active_rider = query_db('SELECT * FROM Rider WHERE id=?', [rid], one=True)
    else:
        _, active_rider, rid = _riders(request.args)
    row = goals.get_goal(db, rid, gid)
    if row is None:
        abort(404)
    p, keys = periods.for_request(), goals.stored_keys(row)
    goal = {'id': gid, 'metric': row['metric'], 'period': row['period'], 'keys': keys,
            'target': str(goals.to_typed(row['metric'], row['target'])).removesuffix('.0'),
            'title': goals.describe(row['metric'], keys, row['target'], row['period'], p.mode)}
    if request.method == 'POST':
        f, sport = request.form, _posted_sport()
        error = goals.edit_goal(db, rid, gid, f.get('metric'), f.get('period'), sport, f.get('target'))
        if not error:
            _changed()
            return _back(rid)
        goal.update(keys=goals.keys_of(sport), target=f.get('target', ''))
        goal.update({k: f[k] for k, known in (('metric', goals.METRICS), ('period', goals.PERIODS)) if f.get(k) in known})
    return render_template('goal_edit.html', active_rider=active_rider, rid=rid, goal=goal, form=_form(db, rid, p, goal['keys']), error=error)


@bp.route('/goals/<int:gid>/delete', methods=['POST'])
def delete_goal(gid):
    rid = _rider_id()
    goals.delete_goal(get_db(), rid, gid)
    _changed()
    return _back(rid)

