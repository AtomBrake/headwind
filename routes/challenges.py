"""The Challenges page: races with friends over set dates (services/challenges.py). They used to be the second half of the Goals page, whose old
form addresses (/goals/challenges...) still answer here, so a page left open from before the move still sends its forms to the right place.
A segment race (services/segment_race.py) has a page of its own too, /challenges/<id>: the map of its segments, the overall table and a board
for each segment. A segment race is started on /challenges/new?kind=segments (new_race), in steps: who races, the segments (a list with a
search and a map, services/segment_race.candidates), then the dates and a name. It posts the short form's fields to start(), so either starts
one. ?segment=<id> (more than one, in order) picks those first: the segment page's Race this segment, an activity's Race these (its ticked
segments in the order done), a race drafted with Add to a race (draft=1, static/js/race_draft.js) and the old /challenges?segment=<id>.
Someone in a friend's challenge who isn't linked with us is listed under "Also in it", with Ask to link (services/connect.py).
Someone in a friend's challenge can suggest a change to it, on the same forms at /challenges/<id>/suggest, for the one who started it to accept or
turn down (services/suggestions.py). When its starter allows it, they can invite friends of theirs too (invite, services/challenge_invites.py).
A challenge started here can be changed on /challenges/<id>/edit: a segment race on the race picker, filled in; a total on a short form.
A trail challenge (services/trail.py) is started on /challenges/new?kind=trail from a saved route, and has a page of its own too: the trail on a
map with each rider's done stretches, the table, the gaps and the activities that counted. An activity is left out of one from its page
(trail_exclude)."""
from urllib.parse import urlencode

from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

from database import get_db, query_db
from services import challenge_invites, challenges, connect, goals, place_search, segment_race, sports, suggestions, trail, whose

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
    if request.args.get('segment') is not None:                     # a link from before the race picker had a page of its own
        return redirect(url_for('challenges.new_race', **_race_args(rid)))
    return render_template('challenges.html', active_rider=active_rider, rid=rid, challenges=challenges.challenges(db, rid, today=today),
                           max_segments=segment_race.MAX_SEGMENTS, new_race=url_for('challenges.new_race', **_race_args(rid, [])),
                           new_trail=url_for('challenges.new_race', **{**_race_args(rid, []), 'kind': 'trail'}),
                           error=request.args.get('error'), notice=request.args.get('notice'), metrics=goals.METRIC_LABELS, groups=goals.GROUP_LABELS, group_icons=goals.GROUP_ICONS,
                           units_of={m: goals.unit_label(m) for m in goals.METRICS},
                           friends=query_db('SELECT COUNT(*) FROM Friend', one=True)[0], invitable=challenges.invitable(db),
                           link_requests=connect.waiting(db), outside=_outside(), suggested=suggestions.waiting(db, rid),
                           today=today.isoformat(), month_end=periods.current('month', p._replace(mode=periods.CALENDAR), today).last.isoformat())


def _race_args(rid, segs=None):
    """The new race page's query: kind, the rider when it isn't the default one, and the segments to pick first (this request's by default)."""
    args = {'kind': 'segments'}
    if rid and not query_db('SELECT isDefault FROM Rider WHERE id=?', [rid], one=True)['isDefault']:
        args['rider'] = rid
    segs = request.args.getlist('segment') if segs is None else segs
    if segs:
        args['segment'] = segs
    return args


def _month_on(day):
    """The same day a month later, or the last of that month when it has fewer days (31 January: 28 or 29 February)."""
    import calendar
    y, m = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return day.replace(year=y, month=m, day=min(day.day, calendar.monthrange(y, m)[1]))


@bp.route('/challenges/new')
def new_race():
    """The page that starts a segment race, in steps (templates/challenge_new.html, static/js/challenge_new.js), or a trail challenge (kind=trail,
    templates/challenge_trail_new.html). The totals keep the short form on the Challenges page."""
    from routes.dashboard import _riders
    kind = request.args.get('kind', 'segments')
    if kind not in ('segments', 'trail'):
        return redirect(url_for('challenges.index') + '#startChallenge')
    _, active_rider, rid = _riders(request.args)
    return _trail_page(active_rider, rid) if kind == 'trail' else _race_page(active_rider, rid)


def _trail_page(active_rider, rid, row=None, suggest=False):
    """Start a trail challenge: one of the rider's saved routes that follow a line, the sports that count, the dates (both optional) and who
    to invite; or change the trail challenge `row` (not its trail, whose pieces are everyone's coverage). ?route= picks one first."""
    from services import favourites, tz
    db = get_db()
    keys = favourites.parse_set(row['sports']) if row is not None else None
    picked = request.args.get('route', type=int)
    found = trail.routes(db, rid) if row is None else []
    page = {'routes': [{'id': r['id'], 'line': r['line']} for r in found]}
    t = db.execute('SELECT name, distanceM FROM ChallengeTrail WHERE challengeId=?', [row['id']]).fetchone() if row is not None else None
    return render_template('challenge_trail_new.html', active_rider=active_rider, rid=rid, routes=found, picked=picked, page=page,
                           sport_choices=favourites.grouped(db, rid, keys, gps=True),
                           keys=keys, edit=_editing(db, row, suggest), trail=t, tokens=challenges.invitable(db), error=request.args.get('error'),
                           today=tz.today().isoformat(), friends=query_db('SELECT COUNT(*) FROM Friend', one=True)[0])


def _race_page(active_rider, rid, row=None, suggest=False):
    """The race picker: a new race, or the race `row` (a Challenge started here) being changed, its segments, class, invitations, dates and
    name filled in; or, with suggest, a friend's race a change to is being suggested (suggest(), below). ?segment= and ?segClass= (a form that came back with an error) go before either."""
    from services import tz
    db = get_db()
    today = tz.today()
    found = segment_race.candidates(db, rid)
    if row is not None:
        segment_race.resolve(db, row['id'])
        found['segments'] += segment_race.race_candidates(db, row['id'], {s['id'] for s in found['segments']})
    known = {s['id']: s for s in found['segments']}
    asked = request.args.getlist('segment')
    if row is not None and not asked:
        asked = [r[0] for r in db.execute('SELECT segmentId FROM ChallengeSegment WHERE challengeId=? AND segmentId IS NOT NULL ORDER BY position',
                                          [row['id']])]
    wanted = list(dict.fromkeys(int(i) for i in asked if str(i).isdigit()))
    picks = [i for i in wanted if i in known][:segment_race.MAX_SEGMENTS]
    tokens = [] if suggest else challenges.invitable(db)
    pairs = segment_race.pair_tokens(tokens, found['riders'])
    family = known[picks[0]]['family'] if picks else None
    seg_class = request.args.get('segClass') or (row['segClass'] if row is not None else None)
    if seg_class not in segment_race.CLASS_FAMILY or (family and segment_race.CLASS_FAMILY[seg_class] != family):
        seg_class = 'bike' if family in (None, 'ride') else family
    riders = {str(k): {**v, 'avatar': url_for('static', filename='avatars/' + v['avatar']) if v['avatar'] else None}
              for k, v in found['riders'].items()}
    page = {'segments': found['segments'], 'riders': riders, 'me': rid,
            'tokens': [{'id': t['id'], 'name': t['name'], 'rider': pairs.get(t['id'])} for t in tokens],
            'picks': picks, 'max': segment_race.MAX_SEGMENTS, 'classFamily': segment_race.CLASS_FAMILY, 'familyNouns': sports.SEGMENT_FAMILY_NOUNS,
            'routes': segment_race.route_places(db), 'lookup': place_search.describe()['on'],   # Nearest to: saved routes, and names looked up
            'draft': row is None and request.args.get('draft') == '1'}   # opened from a race being drafted (static/js/race_draft.js): the tray keeps it
    if suggest:                                                      # who's in it, for what they've done of each segment
        page.update(racers=[p[0] for p in challenges.people(db, row) if p[0]], starter=row['creatorName'] or 'the friend who started it')
    return render_template('challenge_new.html', active_rider=active_rider, rid=rid, page=page, seg_class=seg_class,
                           seg_classes={k: v for k, v in segment_race.CLASS_LABELS.items() if k == seg_class or segment_race.CLASS_FAMILY[k] in
                                        {'ride', 'foot', *(s['family'] for s in found['segments'])}},     # a family past those once it has segments
                           class_icons=segment_race.CLASS_ICONS, class_hints=segment_race.CLASS_HINTS,
                           class_family=segment_race.CLASS_FAMILY, max_segments=segment_race.MAX_SEGMENTS, tokens=tokens,
                           pick_missing=len(picks) < len(wanted), error=request.args.get('error'),
                           today=today.isoformat(), last_day=_month_on(today).isoformat(), edit=_editing(db, row, suggest),
                           friends=query_db('SELECT COUNT(*) FROM Friend', one=True)[0], places=place_search.describe())


def _editing(db, row, suggest=False):
    """What an edit page fills in for a challenge started here: {id, name, start, end, target (as typed), invited and joined (token ids), friends_invite}, or
    None for a new one. suggest: a friend's instead, a change to it being suggested: also to (whom), pending (one is waiting already) and seen
    (the challenge the form is made from)."""
    if row is None:
        return None
    more = {'title': f"Edit {row['name']}", 'url': url_for('challenges.edit', cid=row['id'])}
    if suggest:
        kept = list(segment_race.race_shapes(db, row['id']).values()) if row['metric'] == challenges.SEGMENTS else None
        last = suggestions.mine(db, row)
        more = {'title': f"Suggest a change to {row['name']}", 'url': url_for('challenges.suggest', cid=row['id']), 'suggest': True,
                'to': row['creatorName'] or 'A friend', 'pending': bool(last and last['status'] in ('open', 'unsent')),
                'seen': suggestions.print_of(suggestions.details(db, row, kept))}
    return {**more, 'id': row['id'], 'name': row['name'], 'start': row['startDate'], 'end': row['endDate'], 'metric': row['metric'], 'sport': row['sport'],
            'target': goals.to_typed(row['metric'], row['target']) if row['target'] is not None and row['metric'] != challenges.SEGMENTS else '',
            'invited': {r[0] for r in db.execute('SELECT tokenId FROM ChallengeInvite WHERE challengeId=?', [row['id']])},
            'joined': challenges.joined_tokens(db, row['id']), 'friends_invite': bool(row['friendsInvite'])}


@bp.route('/challenges/<int:cid>/edit', methods=['GET', 'POST'])
def edit(cid):
    """Change a challenge started here: a segment race on the race picker, filled in; a total on a short form of its own
    (templates/challenge_edit.html). Saving goes to the race's page, or the Challenges page; an error comes back here with what was picked."""
    from routes.dashboard import _riders
    if request.method == 'POST':
        rid = _rider_id()
        error = challenges.edit_challenge(get_db(), cid, rid, request.form)
        if error:
            return redirect(url_for('challenges.edit', cid=cid, **_picked_args(rid), error=error))
        return _back(rid, notice='Saved. Your friends get the changes in some seconds, or with their next timed sync.')
    _, active_rider, rid = _riders(request.args)
    db = get_db()
    row = db.execute('SELECT * FROM Challenge WHERE id=? AND mine=1 AND riderId IS ?', [cid, rid]).fetchone()
    if row is None:
        abort(404)
    return _edit_page(db, active_rider, rid, row)


def _picked_args(rid):
    """The query that brings a posted edit form back with what was picked: a race's segments and class."""
    args = _race_args(rid, [s for s in request.form.getlist('segments') if s.isdigit()])
    del args['kind']
    if request.form.get('metric') == challenges.SEGMENTS:
        args['segClass'] = request.form.get('segClass')
    else:
        args.pop('segment', None)
    return args


@bp.route('/challenges/<int:cid>/suggest', methods=['GET', 'POST'])
def suggest(cid):
    """Suggest a change to a friend's challenge the rider has joined: the edit form, filled in, sent to the friend who started it
    (services/suggestions.suggest)."""
    from routes.dashboard import _riders
    if request.method == 'POST':
        rid = _rider_id()
        error, notice = suggestions.suggest(get_db(), cid, rid, request.form)
        if error:
            picked = _picked_args(rid)
            if error == suggestions.CHANGED:                        # picked from the race as it was: keeping them would suggest undoing the change
                picked = {k: v for k, v in picked.items() if k == 'rider'}
            return redirect(url_for('challenges.suggest', cid=cid, **picked, error=error))
        return _back(rid, notice=notice)
    _, active_rider, rid = _riders(request.args)
    db = get_db()
    row = db.execute('SELECT * FROM Challenge WHERE id=? AND riderId IS ?', [cid, rid]).fetchone()
    if row is None:
        abort(404)
    if not suggestions.can_suggest(db, row):
        return _back(rid, error=request.args.get('error') or 'You can suggest a change only to the challenge of a friend, while you and the friend who started '
                                                             'it are in it.')
    return _edit_page(db, active_rider, rid, row, suggest=True)


@bp.route('/challenges/suggestions/<int:sid>/<action>', methods=['POST'])
def answer_suggestion(sid, action):
    """Accept or turn down a change suggested to a challenge started here, or withdraw one suggested from here (services/suggestions.py)."""
    rid, db = _rider_id(), get_db()
    if action == 'withdraw':
        suggestions.withdraw(db, sid, rid)
        return _back(rid, notice='Withdrawn.')
    if action == 'accept':
        error, who = suggestions.accept(db, sid, rid, request.form.get('seen'))
        return _back(rid, error, None if error else f'Changed, as {who} suggested. All people in it get the change in some seconds, or with their next timed sync.')
    if action == 'decline':
        error, who = suggestions.decline(db, sid, rid)
        return _back(rid, error, None if error else f'Turned down. {who} gets a message in some seconds, or with their next timed sync.')
    abort(404)


def _edit_page(db, active_rider, rid, row, suggest=False):
    """The edit form of a challenge, by its kind."""
    if row['metric'] == challenges.SEGMENTS:
        return _race_page(active_rider, rid, row, suggest)
    if row['metric'] == challenges.TRAIL:
        return _trail_page(active_rider, rid, row, suggest)
    return render_template('challenge_edit.html', active_rider=active_rider, rid=rid, edit=_editing(db, row, suggest), error=request.args.get('error'),
                           metrics=goals.METRIC_LABELS, groups=goals.GROUP_LABELS, group_icons=goals.GROUP_ICONS,
                           units_of={m: goals.unit_label(m) for m in goals.METRICS}, invitable=challenges.invitable(db),
                           friends=query_db('SELECT COUNT(*) FROM Friend', one=True)[0], places=place_search.describe())


@bp.route('/challenges/<int:cid>')
def race(cid):
    """A segment race's page, or a trail challenge's (templates/challenge_trail.html). A race's "new" marks are against the boards as this
    rider last saw them (ChallengeSeen), which become these once the page is made."""
    from routes.dashboard import _riders
    from services import tz
    _, active_rider, rid = _riders(request.args)
    db = get_db()
    c = next((c for c in challenges.challenges(db, rid, today=tz.today()) if c['id'] == cid), None)
    if c is None:
        abort(404)
    if c['metric'] == challenges.TRAIL:
        return _trail_view(db, active_rider, rid, c)
    if c['metric'] != challenges.SEGMENTS:
        return redirect(url_for('challenges.index', **({'rider': rid} if request.args.get('rider') else {})))
    new = segment_race.mark_new(db, cid, rid, c['race'])
    page = render_template('challenge_race.html', active_rider=active_rider, rid=rid, c=c, new=new,
                           class_noun={'bike': 'bike', 'ebike': 'e-bike'}.get(c['segClass']) or sports.SEGMENT_FAMILY_NOUNS.get(c['segClass'], ''),
                           link_requests=[r for r in connect.waiting(db) if r['challengeId'] == cid], outside=_outside(), suggested=suggestions.waiting(db, rid, cid),
                           error=request.args.get('error'), notice=request.args.get('notice'),
                           map_data=[{'n': s['position'], 'name': s['name'], 'start': s['start'], 'end': s['end'], 'shape': s['shape'],
                                      'url': url_for('segments.detail', sid=s['id']) if s['id'] else None}
                                     for s in c['race']['segments']])
    segment_race.seen(db, cid, rid, c['race'])
    return page


TRAIL_COLOURS = ('--c-blue', '--c-violet', '--c-teal', '--c-pink', '--c-amber', '--c-green', '--c-red', '--c-cyan')   # the others' stretches; yours: --accent


def _trail_view(db, active_rider, rid, c):
    """A trail challenge's page: the trail on a map with each rider's done stretches, the table, the rider's gaps and the activities that
    counted. The map's and the elevation profile's data: the line, metres along it and the height at each point, and each rider's done stretches in metres, with each activity's own
    (a click on the map lists the ones there)."""
    path = c['trail']
    me = next((o for o in path['riders'] if o['me']), None) if path else None
    others = iter(TRAIL_COLOURS)
    for o in (path['riders'] if path else []):
        o['colour'] = '--accent' if o['me'] else next(others, '--c-grey')
    map_data = {'id': c['id'], 'line': path['line'], 'cum': path['cum'], 'ele': path['ele'],
                'riders': [{'id': o['rider_id'], 'name': o['name'], 'me': o['me'], 'runs': o['runs'], 'colour': o['colour'], 'covers': o['covers']}
                           for o in path['riders']]} if path else None
    return render_template('challenge_trail.html', held=c['mine'] and trail.in_a_zone(db, rid, c['id']), active_rider=active_rider, rid=rid, c=c, path=path, me=me, map_data=map_data,
                           link_requests=[r for r in connect.waiting(db) if r['challengeId'] == c['id']], outside=_outside(),
                           suggested=suggestions.waiting(db, rid, c['id']),
                           error=request.args.get('error'), notice=request.args.get('notice'))


@bp.route('/challenges/<int:cid>/trail-track')
def trail_track(cid):
    """{line: [[lat, lng], ...]}: the whole track of ?activity=, one that covers some of the trail, drawn when the pointer is over it in a done
    stretch's list (static/js/challenge_trail.js). 404 for any other."""
    line = trail.track_of(get_db(), cid, request.args.get('activity') or '')
    if line is None:
        abort(404)
    return current_app.response_class('{"line":' + line + '}', mimetype='application/json')


@bp.route('/challenges/<int:cid>/trail-exclude', methods=['POST'])
def trail_exclude(cid):
    """Leave one of the rider's activities out of a trail challenge (out=1), or count it again (out=0); back to the page it came from."""
    error = trail.set_excluded(get_db(), cid, request.form.get('activity') or '', request.form.get('out') == '1')
    page = request.form.get('next') or ''
    if page.startswith('/activities/') or page.startswith('/challenges/'):
        return redirect(page + (('&' if '?' in page else '?') + urlencode({'error': error}) if error else ''))
    return _back(_rider_id(), error)


@bp.route('/challenges', methods=['POST'])
def start():
    """Any form: the short one on the Challenges page, the race picker's (`from`=new) or the trail's (`from`=trail); those two go back to their
    own page on an error with what was picked."""
    rid = _rider_id()
    error = challenges.start_challenge(get_db(), rid, request.form)
    if error and request.form.get('from') == 'trail':
        args = {'kind': 'trail', **({'route': request.form['route']} if str(request.form.get('route') or '').isdigit() else {})}
        if rid and not query_db('SELECT isDefault FROM Rider WHERE id=?', [rid], one=True)['isDefault']:
            args['rider'] = rid
        return redirect(url_for('challenges.new_race', **args, error=error))
    if error and request.form.get('from') == 'new':
        args = _race_args(rid, [s for s in request.form.getlist('segments') if s.isdigit()])
        if request.form.get('draft') == '1':
            args['draft'] = '1'
        return redirect(url_for('challenges.new_race', **args, segClass=request.form.get('segClass'), error=error))
    return _back(rid, error)


@bp.route('/challenges/<int:cid>/<action>', methods=['POST'])
def act(cid, action):
    rid = _rider_id()
    if action == 'join' and challenge_invites.by_a_friend(get_db(), cid):
        from routes.friends import share_url
        return _back(rid, *challenge_invites.accept(get_db(), cid, rid, share_url()))
    if action in ('join', 'leave'):
        challenges.set_joined(get_db(), cid, action == 'join')
    elif action == 'delete':
        challenges.delete_challenge(get_db(), cid)
    return _back(rid)


@bp.route('/challenges/<int:cid>/invite', methods=['POST'])
def invite(cid):
    """Invite the rider's own friends (`friends`, Friend ids) to a friend's challenge they're in (services/challenge_invites.invite)."""
    rid = _rider_id()
    return _back(rid, *challenge_invites.invite(get_db(), cid, rid, {int(f) for f in request.form.getlist('friends') if f.isdigit()}))


@bp.route('/challenges/invitations/<int:iid>/take-back', methods=['POST'])
def take_back(iid):
    rid = _rider_id()
    error = challenge_invites.take_back(get_db(), iid, rid)
    return _back(rid, error, None if error else 'Taken back.')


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
    return _back(rid, err, None if err else f"Asked {name['name']}. They will see it in some seconds, or after the next timed sync of their Headwind.")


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
