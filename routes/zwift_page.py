"""The Zwift page: every route of Zwift, by world, with your best time on each, for rides or for runs, and every segment (climb, sprint or timed lap)
the same way. Each has a page of its own: its map and all your times (services/zwift_routes.py, which finds them in the tracks of your activities)."""
from flask import Blueprint, abort, render_template, request

from database import get_db
from services import whose, zwift, zwift_maps, zwift_routes

bp = Blueprint('zwift', __name__, url_prefix='/zwift')


def _sport(default='ride'):
    asked = request.args.get('sport')
    return asked if asked in dict((k, label) for k, label, _ in zwift_routes.SPORTS) else default


def _list(template, offered, sport, prefix='', **extra):
    """The routes or segments by world. ?sport=ride or run, ?world=<slug> for one world, ?done=1 for only the ones with a time. prefix: what
    their key in the times starts with."""
    db, rider = get_db(), whose.rider_id()
    waiting = zwift_routes.catch_up(db, rider)
    done = request.args.get('done') == '1'
    world = request.args.get('world') if request.args.get('world') in zwift.BY_SLUG else ''
    bests = {key[len(prefix):]: b for key, b in zwift_routes.bests(db, rider, sport).items() if key.startswith(prefix)}
    worlds = []
    for w in sorted(zwift.WORLDS, key=lambda w: w['name']):
        its = [r for r in offered if r.world == w['slug']]
        worlds.append({'slug': w['slug'], 'name': w['name'], 'n': len(its), 'n_done': sum(r.slug in bests for r in its),
                       'routes': [r for r in its if r.slug in bests or not done]})
    shown = [w for w in worlds if w['routes'] and world in ('', w['slug'])]
    return render_template(template, sports=zwift_routes.SPORTS, sport=sport, worlds=worlds, world=world, done=done, shown=shown, bests=bests,
                           n=len(offered), n_done=sum(w['n_done'] for w in worlds), waiting=waiting, **extra)


@bp.route('')
def index():
    sport = _sport()
    return _list('zwift.html', zwift_routes.for_sport(sport), sport)


@bp.route('/segments')
def segments():
    """As index(), with ?kind=climb, sprint or segment too."""
    kind = request.args.get('kind') if request.args.get('kind') in zwift_routes.KINDS else ''
    offered = [s for s in zwift_routes.segments().values() if kind in ('', s.kind)]
    return _list('zwift_segments.html', offered, _sport(), zwift_routes.SEGMENT, kind=kind, kinds=zwift_routes.KINDS)


def _one(template, r, key, offered, **extra):
    """One route or segment, with ?sport= as on the list: its map and all the rider's times."""
    db, rider = get_db(), whose.rider_id()
    waiting = zwift_routes.catch_up(db, rider)
    sport = _sport() if len(offered) > 1 else offered[0][0]
    bests = {s[0]: zwift_routes.bests(db, rider, s[0]) for s in offered}
    counts = {s: b.get(key, {}).get('times', 0) for s, b in bests.items()}
    if not request.args.get('sport') and not counts[sport]:             # nothing in the one it opens on, but in the other
        sport = next((s for s, n in counts.items() if n), sport)
    line = zwift_routes.line(r)
    world = zwift.BY_SLUG[r.world]
    return render_template(template, r=r, world=world, sports=offered, sport=sport, counts=counts, waiting=waiting, bests=bests[sport],
                           times=zwift_routes.times(db, rider, key, sport), has_line=bool(line),
                           page={'line': line, 'world': dict(zwift_maps.for_page(world), credit=zwift_maps.CREDIT)}, **extra)


@bp.route('/<slug>')
def route(slug):
    """One route. A run-only route has runs only."""
    r = zwift_routes.routes().get(slug)
    if not r:
        abort(404)
    offered = [s for s in zwift_routes.SPORTS if r.ride or s[0] != 'ride']
    return _one('zwift_route.html', r, slug, offered, segments=[zwift_routes.segments()[s] for s in r.segments], kinds=zwift_routes.KINDS)


@bp.route('/segments/<slug>')
def segment(slug):
    s = zwift_routes.segments().get(slug)
    if not s:
        abort(404)
    on = [r for r in zwift_routes.routes().values() if slug in r.segments]
    return _one('zwift_segment.html', s, zwift_routes.SEGMENT + slug, zwift_routes.SPORTS, kind=zwift_routes.KINDS[s.kind], on=on)
