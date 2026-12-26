"""The Zwift page: every route of Zwift, by world, with your best time on each, for rides or for runs. Each route has a page of its own: its map and
all your times (services/zwift_routes.py, which finds them in the tracks of your activities)."""
from flask import Blueprint, abort, render_template, request

from database import get_db
from services import whose, zwift, zwift_routes

bp = Blueprint('zwift', __name__, url_prefix='/zwift')


def _sport(default='ride'):
    asked = request.args.get('sport')
    return asked if asked in dict((k, label) for k, label, _ in zwift_routes.SPORTS) else default


@bp.route('')
def index():
    """?sport=ride or run, ?world=<slug> for one world, ?done=1 for only the routes with a time."""
    db, rider = get_db(), whose.rider_id()
    waiting = zwift_routes.catch_up(db, rider)
    sport, done = _sport(), request.args.get('done') == '1'
    world = request.args.get('world') if request.args.get('world') in zwift.BY_SLUG else ''
    bests = zwift_routes.bests(db, rider, sport)
    offered = zwift_routes.for_sport(sport)
    worlds = []
    for w in sorted(zwift.WORLDS, key=lambda w: w['name']):
        its = [r for r in offered if r.world == w['slug']]
        worlds.append({'slug': w['slug'], 'name': w['name'], 'n': len(its), 'n_done': sum(r.slug in bests for r in its),
                       'routes': [r for r in its if r.slug in bests or not done]})
    shown = [w for w in worlds if w['routes'] and world in ('', w['slug'])]
    return render_template('zwift.html', sports=zwift_routes.SPORTS, sport=sport, worlds=worlds, world=world, done=done, shown=shown, bests=bests,
                           n=len(offered), n_done=sum(w['n_done'] for w in worlds), waiting=waiting)


@bp.route('/<slug>')
def route(slug):
    """One route, with ?sport= as on the list. A run-only route has runs only."""
    r = zwift_routes.routes().get(slug)
    if not r:
        abort(404)
    db, rider = get_db(), whose.rider_id()
    waiting = zwift_routes.catch_up(db, rider)
    offered = [s for s in zwift_routes.SPORTS if r.ride or s[0] != 'ride']
    sport = _sport() if len(offered) > 1 else offered[0][0]
    counts = {s[0]: zwift_routes.bests(db, rider, s[0]).get(slug, {}).get('times', 0) for s in offered}
    if not request.args.get('sport') and not counts[sport]:             # nothing in the one it opens on, but in the other
        sport = next((s for s, n in counts.items() if n), sport)
    line = zwift_routes.line(r)
    world = zwift.BY_SLUG[r.world]
    return render_template('zwift_route.html', r=r, world=world, sports=offered, sport=sport, counts=counts, waiting=waiting,
                           times=zwift_routes.times(db, rider, slug, sport), has_line=bool(line),
                           page={'line': line, 'world': dict(zwift.for_page(world), credit=zwift.CREDIT)})
