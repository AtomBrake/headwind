"""The Challenges page: races with friends over set dates (services/challenges.py). They used to be the second half of the Goals page, whose old
form addresses (/goals/challenges...) still answer here, so a page left open from before the move still sends its forms to the right place.
A segment race (services/segment_race.py) has a page of its own too, /challenges/<id>: the map of its segments, the overall table and a board
for each segment. ?segment=<id> on the Challenges page opens the form for a race on that segment (the segment page's Race this segment).
Someone in a friend's challenge who isn't linked with us is listed under "Also in it", with Ask to link (services/connect.py)."""
from urllib.parse import urlencode

from flask import Blueprint, abort, redirect, render_template, request, url_for

from database import get_db, query_db
from services import challenges, connect, goals, segment_race, whose

bp = Blueprint('challenges', __name__)


def _back(rider_id, error=None, notice=None):
    args = [('rider', rider_id)] if rider_id and not query_db('SELECT isDefault FROM Rider WHERE id=?', [rider_id], one=True)['isDefault'] else []
    if error:
        args.append(('error', error))
    if notice:
        args.append(('notice', notice))
    page = request.form.get('next')
    if page and page.startswith('/challenges/') and page[len('/challenges/'):].isdigit():       # the race's page it came from
        return redirect(page + ('?' + urlencode(args) if args else ''))
    return redirect(url_for('challenges.index') + ('?' + urlencode(args) if args else ''))


def _rider_id():
    """The rider a form is for (its hidden `rider`) when whose.viewable allows it, or the request's own."""
    view = whose.viewable(request.form.get('rider'))
    return view.id if view else whose.rider_id()


@bp.route('/challenges')
def index():
    from routes.dashboard import _riders
    from services import periods, tz
    _, active_rider, rid = _riders(request.args)
    db = get_db()
    today, p = tz.today(), periods.for_request()
    pickable = segment_race.pickable(db, rid)
    pick = request.args.get('segment', type=int)
    pick = next((s for s in pickable if s['id'] == pick), None)
    return render_template('challenges.html', active_rider=active_rider, rid=rid, challenges=challenges.challenges(db, rid, today=today),
                           pickable=pickable, pick=pick, seg_classes=segment_race.CLASS_LABELS, class_icons=segment_race.CLASS_ICONS,
                           class_hints=segment_race.CLASS_HINTS,
                           class_family=segment_race.CLASS_FAMILY, max_segments=segment_race.MAX_SEGMENTS,
                           pick_missing=request.args.get('segment') is not None and pick is None,
                           error=request.args.get('error'), notice=request.args.get('notice'), metrics=goals.METRIC_LABELS, groups=goals.GROUP_LABELS, group_icons=goals.GROUP_ICONS,
                           units_of={m: goals.unit_label(m) for m in goals.METRICS},
                           friends=query_db('SELECT COUNT(*) FROM Friend', one=True)[0], invitable=challenges.invitable(db),
                           link_requests=connect.waiting(db), outside=_outside(),
                           today=today.isoformat(), month_end=periods.current('month', p._replace(mode=periods.CALENDAR), today).last.isoformat())


@bp.route('/challenges/<int:cid>')
def race(cid):
    """A segment race's page. The "new" marks are against the boards as this rider last saw them (ChallengeSeen), which become these once the
    page is made."""
    from routes.dashboard import _riders
    from services import tz
    _, active_rider, rid = _riders(request.args)
    db = get_db()
    c = next((c for c in challenges.challenges(db, rid, today=tz.today()) if c['id'] == cid), None)
    if c is None:
        abort(404)
    if c['metric'] != challenges.SEGMENTS:
        return redirect(url_for('challenges.index', **({'rider': rid} if request.args.get('rider') else {})))
    new = segment_race.mark_new(db, cid, rid, c['race'])
    page = render_template('challenge_race.html', active_rider=active_rider, rid=rid, c=c, new=new, on_foot=c['segClass'] == 'foot',
                           link_requests=[r for r in connect.waiting(db) if r['challengeId'] == cid], outside=_outside(),
                           error=request.args.get('error'), notice=request.args.get('notice'),
                           map_data=[{'n': s['position'], 'name': s['name'], 'start': s['start'], 'end': s['end'], 'shape': s['shape']}
                                     for s in c['race']['segments']])
    segment_race.seen(db, cid, rid, c['race'])
    return page


@bp.route('/challenges', methods=['POST'])
def start():
    rid = _rider_id()
    return _back(rid, challenges.start_challenge(get_db(), rid, request.form))


@bp.route('/challenges/<int:cid>/<action>', methods=['POST'])
def act(cid, action):
    rid = _rider_id()
    if action in ('join', 'leave'):
        challenges.set_joined(get_db(), cid, action == 'join')
    elif action == 'delete':
        challenges.delete_challenge(get_db(), cid)
    return _back(rid)


def _outside():
    """The https outside address, or None: without one, someone asked to link can't reach us (services/external_url.py)."""
    from services import external_url
    return external_url.https()


@bp.route('/challenges/<int:cid>/link', methods=['POST'])
def ask_link(cid):
    """Ask someone in a friend's challenge to link, through the friend who started it (services/connect.ask)."""
    from routes.friends import share_url
    rid = _rider_id()
    db = get_db()
    ref = request.form.get('ref') or ''
    name = query_db('SELECT name FROM ChallengePerson WHERE challengeId=? AND ref=?', [cid, ref], one=True)
    err = connect.ask(db, cid, ref, share_url())
    return _back(rid, err, None if err else f"Asked {name['name']}. They'll see it after their Headwind next syncs the friend who started it.")


@bp.route('/challenges/link/<int:req_id>/withdraw', methods=['POST'])
def withdraw_link(req_id):
    connect.withdraw(get_db(), req_id)
    return _back(_rider_id())


# The addresses on the Goals page: 308 keeps the method and the form, so the browser posts it again to the new one
@bp.route('/goals/challenges', methods=['POST'])
def moved_start():
    return redirect(url_for('challenges.start'), 308)


@bp.route('/goals/challenges/<int:cid>/<action>', methods=['POST'])
def moved_action(cid, action):
    return redirect(url_for('challenges.act', cid=cid, action=action), 308)
