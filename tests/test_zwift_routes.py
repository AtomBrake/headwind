"""Zwift's routes (services/zwift_routes.py): the laps found in a track, with their times, the route an activity was on, and the Zwift page
(routes/zwift_page.py). The tracks are made from the lines of the routes. Full app, throwaway DB."""
import json
import re

import pytest

from services import streams as stream_store
from services import zwift, zwift_routes
from tests.page_data import page_data
from tests.test_zwift_filter import client  # noqa: F401  (a fixture)
import database

MPS = 10.0


def ride(slug, laps=1, part=0.0, reverse=False, lead_m=0, pause_s=0):
    """(coords, times) of a ride of a route at MPS, a point a second, 5 m to the side of its line: whole laps, then `part` of one. lead_m: metres
    ridden towards its start first. pause_s: a stop halfway."""
    r = zwift_routes.routes()[slug]
    xy, at = zwift_routes._spaced(zwift_routes._flat(zwift_routes.line(r), r.world), MPS)
    xy = xy.tolist()[::-1] if reverse else xy.tolist()
    first = [[xy[0][0] - (xy[1][0] - xy[0][0]) * k, xy[0][1] - (xy[1][1] - xy[0][1]) * k] for k in range(int(lead_m / MPS), 0, -1)]
    points = first + xy * laps + xy[:int(len(xy) * part)]
    half = len(points) // 2
    points[half:half] = [points[half]] * pause_s
    from math import cos, radians
    kx = zwift_routes._M_PER_DEG * cos(radians(zwift.BY_SLUG[r.world]['box'][0]))
    return [[round((y + 5) / zwift_routes._M_PER_DEG, 6), round(x / kx, 6)] for x, y in points], list(range(len(points)))


def laps_of(slug, *found):
    return [lap for lap in found[2] if lap.route == slug]


def test_every_route_with_a_line_is_found_on_its_own_line():
    routes = zwift_routes.routes()
    assert len(routes) > 350 and {r.world for r in routes.values()} <= set(zwift.BY_SLUG)
    assert sum(not r.line for r in routes.values()) < 20
    for r in list(routes.values())[::12]:                   # one in twelve: all of them take half a minute
        if r.line:
            world, _, laps = zwift_routes.find(*ride(r.slug))
            assert world == r.world and r.slug in {lap.route for lap in laps}, r.slug


def test_a_lap_is_timed_from_the_start_line_to_the_finish_line():
    km = zwift_routes.routes()['volcano-flat'].km
    [lap] = laps_of('volcano-flat', *zwift_routes.find(*ride('volcano-flat', lead_m=600)))
    assert lap.start_s == pytest.approx(60, abs=2)          # the lead-in isn't in it
    assert lap.secs == pytest.approx(km * 1000 / MPS, rel=0.01)
    [paused] = laps_of('volcano-flat', *zwift_routes.find(*ride('volcano-flat', pause_s=120)))
    assert paused.secs == pytest.approx(lap.secs + 120, abs=3)


def test_each_lap_has_its_own_time_and_part_of_one_has_none():
    three = laps_of('volcano-circuit', *zwift_routes.find(*ride('volcano-circuit', laps=3, part=0.6)))
    assert len(three) == 3 and len({round(lap.secs / 10) for lap in three}) == 1
    assert [round(b.start_s - a.start_s - a.secs) for a, b in zip(three, three[1:])] == pytest.approx([0, 0], abs=2)
    assert not laps_of('volcano-circuit', *zwift_routes.find(*ride('volcano-circuit', laps=0, part=0.7)))


def test_the_other_way_round_is_another_route():
    found = {lap.route for lap in zwift_routes.find(*ride('volcano-circuit', reverse=True))[2]}
    assert 'volcano-circuit-ccw' in found and 'volcano-circuit' not in found


def test_a_track_with_no_times_or_gaps_in_it_has_laps_too():
    coords, times = ride('volcano-circuit')
    assert [lap.secs for lap in laps_of('volcano-circuit', *zwift_routes.find(coords))] == [None]
    assert [lap.secs for lap in laps_of('volcano-circuit', *zwift_routes.find(coords, times[:-5]))] == [None]       # times that don't match
    coords[100:103] = [None, [None, None], None]
    assert laps_of('volcano-circuit', *zwift_routes.find(coords, times))[0].secs


def test_a_track_in_no_world_or_that_never_moves_has_none():
    assert zwift_routes.find([[10.0, 10.0], [10.1, 10.1]]) == (None, None, [])
    assert zwift_routes.find([]) == (None, None, [])
    assert zwift_routes.find([[-11.70, 166.95]] * 5, list(range(5))) == ('watopia', 0.0, [])


@pytest.mark.parametrize('name, slug', [
    ('Zwift - Volcano Flat in Watopia', 'volcano-flat'),
    ('Zwift - Race: Tuesday Test (C) on Volcano Flat in Watopia', 'volcano-flat'),
    ('zwift - volcano  flat in watopia', 'volcano-flat'),
    ('Zwift - Volcano Flat in London', None),               # not the world the track is in
    ('Zwift - Watopia', None), ('Volcano Flat', None), ('Not Volcano Flat in Watopia', None), ('', None), (None, None)])
def test_the_name_says_the_route(name, slug):
    r = zwift_routes.named(name, 'watopia')
    assert (r.slug if r else None) == slug


# ── The activity's page, and the Zwift page ─────────────────────────

@pytest.fixture
def app_db(client):  # noqa: F811
    with client.application.app_context():
        zwift_routes.fill(database.get_db())                # the fixture's own activities, so that only a test's own ones wait
        yield database.get_db()


def add(db, aid, slug, sport='VirtualRide', rider=1, day='2026-11-01', name=None, **kw):
    coords, times = ride(slug, **kw)
    db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, rawData, startLat, startLng) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, '{}', ?, ?)",
               [aid, name or aid, rider, sport, f'{day}T08:00:00', len(coords) * MPS, len(coords), *coords[0]])
    stream_store.save(db, aid, json.dumps({'latlng': {'data': coords}, 'time': {'data': times}}))
    db.commit()


def test_an_activitys_page_says_its_route(client, app_db):  # noqa: F811
    add(app_db, 'laps', 'volcano-circuit', laps=3)
    add(app_db, 'short', 'volcano-circuit', laps=0, part=0.5, name='Zwift - Volcano Circuit in Watopia')
    add(app_db, 'free', 'volcano-circuit', laps=0, part=0.5)
    add(app_db, 'real', 'volcano-circuit', sport='Swim')
    page = client.get('/activities/laps').get_data(as_text=True)
    assert re.search(r'Zwift route: <a href="/zwift/volcano-circuit\?sport=ride">Volcano Circuit</a> in Watopia · 3 laps', page)
    page = client.get('/activities/short').get_data(as_text=True)               # its name says it, though it stopped early
    assert 'Volcano Circuit</a> in Watopia</p>' in page
    for aid in ('free', 'real', 'nowhere', 'real_london'):
        assert 'Zwift route:' not in client.get(f'/activities/{aid}').get_data(as_text=True), aid


def test_the_longest_route_it_did_is_the_one_and_a_run_gets_the_runs_own(app_db):
    def of(aid, sport):
        return zwift_routes.of(app_db, aid, 'Morning', sport)
    add(app_db, 'crit', 'glasgow-crit-six')                                     # six laps of a circuit, for an event: the circuit anyone can pick
    assert of('crit', 'VirtualRide')['text'] == 'Glasgow Crit Circuit · 6 laps'
    add(app_db, 'run', 'volcano-circuit', sport='VirtualRun')
    assert of('run', 'VirtualRun')['slug'] == 'volcano-circuit-run' and of('run', 'VirtualRide')['slug'] == 'volcano-circuit'
    assert of('run', 'Ride') is None


def test_laps_go_and_come_again_with_the_track(app_db):
    def n(aid):
        zwift_routes.fill(app_db)
        return app_db.execute("SELECT COUNT(*) FROM ZwiftLap WHERE activityId=? AND route='volcano-circuit'", [aid]).fetchone()[0]
    add(app_db, 'a', 'volcano-circuit', laps=2)
    assert n('a') == 2 and zwift_routes.waiting(app_db) == [] and zwift_routes.fill(app_db) == 0
    coords, times = ride('volcano-circuit')
    stream_store.save(app_db, 'a', json.dumps({'latlng': {'data': coords}, 'time': {'data': times}}))
    assert zwift_routes.waiting(app_db) == ['a'] and n('a') == 1
    app_db.execute("DELETE FROM Activity WHERE id='a'")
    assert app_db.execute('SELECT COUNT(*) FROM ZwiftLap').fetchone()[0] == 0


def section(html, world):
    return re.search(rf'<section class="page-section" id="{world}">.*?</section>', html, re.S)[0]


def row(html, slug):
    return re.search(rf'<tr>\s*<td[^>]*><a href="/zwift/{slug}\?.*?</tr>', html, re.S)[0]


def test_the_page_has_the_best_times_by_world_and_sport(client, app_db):  # noqa: F811
    add(app_db, 'slow', 'volcano-circuit', pause_s=100, day='2026-11-03')
    add(app_db, 'fast', 'volcano-circuit', day='2026-11-02')
    add(app_db, 'jog', 'volcano-circuit', sport='VirtualRun', pause_s=300)
    add(app_db, 'sams', 'volcano-circuit', rider=2)
    fast = zwift_routes.bests(app_db, 1, 'ride')
    html = client.get('/zwift').get_data(as_text=True)
    assert zwift_routes.waiting(app_db, 1) == []                                # looked at as the page opened
    best = zwift_routes.bests(app_db, 1, 'ride')['volcano-circuit']
    assert fast == {} and best['activity'] == 'fast' and best['times'] == 2 and best['last'][:10] == '2026-11-03'
    its = row(section(html, 'watopia'), 'volcano-circuit')
    assert '3 Nov 2026' in its and re.search(r'<strong>[67]:\d\d</strong>', its)
    assert re.findall(r'href="/activities/(\w+)"', its) == ['fast', 'slow']       # the best time, and the last one
    assert '—' in row(section(html, 'london'), 'greater-london-loop')
    assert 'volcano-circuit-run?' not in html                                   # a run-only route isn't a ride's
    runs = client.get('/zwift?sport=run').get_data(as_text=True)
    assert 'volcano-circuit-run?' in runs and '1 Nov 2026' in row(runs, 'volcano-circuit')
    one = client.get('/zwift?world=london').get_data(as_text=True)
    assert 'id="london"' in one and 'id="watopia"' not in one
    done = client.get('/zwift?done=1').get_data(as_text=True)
    assert 'id="watopia"' in done and 'id="london"' not in done and 'greater-london-loop' not in done
    assert 'No times here yet' in client.get('/zwift?done=1&world=london').get_data(as_text=True)


def test_a_routes_page_has_its_map_and_all_your_times(client, app_db):  # noqa: F811
    add(app_db, 'slow', 'volcano-circuit', pause_s=100)
    add(app_db, 'twice', 'volcano-circuit', laps=2)
    add(app_db, 'sams', 'volcano-circuit', rider=2)
    html = client.get('/zwift/volcano-circuit').get_data(as_text=True)
    data = page_data(html, 'zwiftRouteData')
    assert len(data['line']) > 20 and data['world']['url'] == '/heatmap/zwift/watopia.png'
    table = html[html.index('Your times'):]
    assert re.findall(r'href="/activities/(\w+)"', table) == ['twice', 'twice', 'slow'] and '+1:4' in table
    assert 'No times yet' in client.get('/zwift/volcano-circuit?sport=run').get_data(as_text=True)
    assert client.get('/zwift/no-such-route').status_code == 404


def test_a_route_opens_on_the_sport_with_times_and_one_with_no_line_says_so(client, app_db):  # noqa: F811
    add(app_db, 'jog', 'volcano-circuit', sport='VirtualRun')
    assert '/activities/jog' in client.get('/zwift/volcano-circuit').get_data(as_text=True)
    bare = next(r for r in zwift_routes.routes().values() if not r.line)
    html = client.get(f'/zwift/{bare.slug}').get_data(as_text=True)
    assert 'does not have the line of this route' in html and 'zwiftRouteData' not in html


def test_a_short_sprint_counts_once_and_its_time_is_its_own():
    found = zwift_routes.find(*ride('richmond-uci-rev'))
    [sprint] = laps_of('segment:broad-st-rev', *found)                           # 66 m: its start is in reach from more places than it is long
    assert sprint.secs == pytest.approx(6.6, abs=1)
    routes, segments = zwift_routes.routes(), zwift_routes.segments()
    assert len(segments) > 100 and sum(not s.line for s in segments.values()) < 6
    for slug in ('hilly-route', 'greater-london-loop'):
        done = [lap.route for lap in zwift_routes.find(*ride(slug))[2]]
        assert routes[slug].segments and all('segment:' + s in done for s in routes[slug].segments), slug


def test_the_segments_have_their_own_pages(client, app_db):  # noqa: F811
    add(app_db, 'slow', 'hilly-route', pause_s=100)
    add(app_db, 'fast', 'hilly-route')
    add(app_db, 'sams', 'hilly-route', rider=2)
    html = client.get('/zwift/segments').get_data(as_text=True)
    kom = re.search(r'<tr>\s*<td[^>]*><a href="/zwift/segments/zwift-kom\?.*?</tr>', html, re.S)[0]
    assert re.search(r'<strong>1:[23]\d<', kom) and 'Climb' in kom and '5%' in kom
    assert re.findall(r'href="/activities/(\w+)"', kom)[0] in ('fast', 'slow') and kom.count('/activities/') == 2
    climbs = client.get('/zwift/segments?kind=climb&world=watopia&done=1').get_data(as_text=True)
    assert 'zwift-kom?' in climbs and 'watopia-sprint?' not in climbs and 'epic-kom?' not in climbs
    one = client.get('/zwift/segments/zwift-kom').get_data(as_text=True)
    assert sorted(re.findall(r'href="/activities/(\w+)"', one[one.index('Your times'):])) == ['fast', 'slow']
    assert page_data(one, 'zwiftRouteData')['line'] and 'href="/zwift/hilly-route?sport=ride"' in one
    assert client.get('/zwift/segments/no-such').status_code == 404
    route = client.get('/zwift/hilly-route').get_data(as_text=True)
    assert 'Segments on this route' in route and 'https://zwiftinsider.com/route/hilly-route' in route and 'XP in Zwift' in route


def test_an_activity_shows_its_zwift_segments(client, app_db):  # noqa: F811
    from services import features
    add(app_db, 'slow', 'hilly-route', pause_s=100)
    add(app_db, 'fast', 'hilly-route')
    zwift_routes.fill(app_db)
    done = {d['segment'].slug: d for d in zwift_routes.on_activity(app_db, 'slow', 1, 'VirtualRide')}
    assert not done['hilly-loop']['best'] and done['hilly-loop']['behind'] == pytest.approx(100, abs=3)
    assert all(d['best'] for d in zwift_routes.on_activity(app_db, 'fast', 1, 'VirtualRide'))
    html = client.get('/activities/slow').get_data(as_text=True)
    assert 'id="zwiftSegmentsCard"' in html and 'id="segmentsCard"' not in html and '+1:4' in html
    assert 'id="zwiftSegmentsCard"' not in client.get('/activities/real_london').get_data(as_text=True)
    client.post('/settings/features', data={'on': [n for n in features.NAMES if n != 'zwift']})
    assert 'id="zwiftSegmentsCard"' not in client.get('/activities/slow').get_data(as_text=True)


def test_a_link_in_a_list_goes_only_where_it_should():
    said = json.loads(newer())
    for bad in ('javascript:alert(1)', 'https://www.strava.com.example.com/x', 'https://www.strava.com/"onx', 5):
        said['routes'][0]['strava'] = bad
        assert zwift_routes.read(json.dumps(said).encode()).routes[said['routes'][0]['slug']].strava == ''


def test_many_new_activities_are_left_to_the_worker(client, app_db, monkeypatch):  # noqa: F811
    from services import jobs
    monkeypatch.setattr(zwift_routes, 'AT_ONCE', 1)
    add(app_db, 'a', 'volcano-circuit')
    add(app_db, 'b', 'volcano-circuit')
    assert 'in the background' in client.get('/zwift').get_data(as_text=True)
    assert jobs.active(app_db, zwift_routes.JOB)
    jobs.run_queued(client.application)
    html = client.get('/zwift').get_data(as_text=True)
    assert 'in the background' not in html and '1 Nov 2026' in row(html, 'volcano-circuit')


def test_the_switch_takes_the_page_and_the_link_but_not_the_route_or_the_map(client, app_db, monkeypatch):  # noqa: F811
    from services import features
    monkeypatch.setattr('services.zwift_maps.image', lambda slug: b'\x89PNG')
    add(app_db, 'a', 'volcano-circuit')
    client.post('/settings/features', data={'on': [n for n in features.NAMES if n not in ('zwift', 'heatmap')]})
    page = client.get('/activities/a').get_data(as_text=True)
    assert '<strong>Volcano Circuit</strong> in Watopia' in page and 'href="/zwift' not in page
    assert client.get('/zwift').status_code == 403
    assert client.get('/heatmap/zwift/watopia.png').status_code == 200          # the activity's page draws it, with Heatmap off too


# ── New routes: scripts/zwift_routes.py ─────────────────────────────

def newer(version='99.0.0', segments=True, **changes):
    """The built-in list as a later package has it: with a route more, unless changes says what else."""
    said = json.loads(zwift_routes.DATA.read_text(encoding='utf-8'))
    extra = dict(next(r for r in said['routes'] if r['slug'] == 'volcano-circuit'), slug='volcano-new', name='Volcano New', **changes)
    head = json.dumps({'version': version, 'segments': said['segments'] if segments else []})[:-1] + ', "routes": [\n'
    return (head + ',\n'.join(json.dumps(r) for r in [*said['routes'], extra]) + '\n]}\n').encode()


def test_the_server_gets_new_routes_itself(client, app_db):  # noqa: F811
    from services import jobs, zwift_update
    add(app_db, 'a', 'volcano-circuit')
    zwift_routes.fill(app_db)
    assert zwift_update.due(app_db) and 'volcano-new' not in zwift_routes.routes()
    assert zwift_update.run_check(app_db, fetch=lambda url: newer()) == 'New routes: Volcano New.'
    assert not zwift_update.due(app_db) and 'volcano-new' in zwift_routes.routes()
    assert 'a' in zwift_routes.waiting(app_db) and jobs.active(app_db, zwift_routes.JOB)
    zwift_routes.fill(app_db)
    assert 'volcano-new' in zwift_routes.bests(app_db, 1, 'ride') and 'Volcano New' in client.get('/zwift').get_data(as_text=True)
    assert 'New routes: Volcano New.' in client.get('/settings/status').get_data(as_text=True)
    zwift_routes.ensure_schema(app_db)                                          # a restart looks at nothing again
    assert zwift_routes.waiting(app_db) == []
    assert 'up to date' in zwift_update.run_check(app_db, fetch=lambda url: newer())


@pytest.mark.parametrize('answer', [
    b'<html>', b'[]', b'{"version": "99.0.0", "routes": []}', newer()[:-200], newer(km='<b>'), newer(slug2=1).replace(b'"volcano-new"', b'"../x"'),
    newer(line='?'), newer(world='london'), newer(version='x'), b'\xff\xfe'], ids=range(10))
def test_a_damaged_list_changes_nothing(app_db, answer):
    from pathlib import Path
    from services import zwift_update
    assert zwift_update.run_check(app_db, fetch=lambda url: answer) is None
    assert 'The routes did not change' in zwift_update.state(app_db)['error'] and not Path(zwift_routes.saved_path()).exists()


def test_an_older_or_damaged_saved_list_gives_way_to_the_built_in_one(app_db):
    from pathlib import Path
    saved = Path(zwift_routes.saved_path())
    for raw in (newer('1.0.0'), newer(segments=False), b'{'):         # (one from before the segments is not newer)
        saved.write_bytes(raw)
        assert 'volcano-new' not in zwift_routes.routes() and len(zwift_routes.routes()) > 350
    saved.write_bytes(newer(world='moon'))                                      # a world that this version has no map of
    assert zwift_routes.data().package == (99, 0, 0) and 'volcano-new' not in zwift_routes.routes()


def test_the_check_is_only_for_someone_who_sees_it(client, app_db):  # noqa: F811
    from services import features, zwift_update
    assert 'action="/tasks/run/zwift"' in client.get('/settings/status').get_data(as_text=True)
    zwift_update.WAKE.clear()
    client.post('/tasks/run/zwift')
    assert zwift_update.WAKE.is_set()
    zwift_update.WAKE.clear()
    client.post('/settings/features', data={'on': [n for n in features.NAMES if n != 'zwift']})
    app_db.execute('DELETE FROM Activity WHERE riderId != 1')
    app_db.commit()
    assert not zwift_update.due(app_db)
    assert '/tasks/run/zwift' not in re.findall(r'action="([^"]+)"', client.get('/settings/status').get_data(as_text=True))


def test_the_changelog_line_for_new_routes():
    from scripts import zwift_routes as script
    old = [{'slug': 'a', 'name': 'Alpha', 'world': 'london', 'km': 1}]
    new = old + [{'slug': 'b', 'name': 'Beta', 'world': 'makuri-islands', 'km': 2}]
    assert script.note(old, old) is None
    assert script.note(old, new) == '- **New routes and segments on the Zwift page:** Beta (Makuri Islands).'
    assert 'newer' in script.note(old, [dict(old[0], km=3)])
    released = '## [1.0.0]\n\n### Added\n- old\n'
    assert script.with_note('# C\n\n## [Unreleased]\n\n### Added\n- x\n\n' + released, '- n') == '# C\n\n## [Unreleased]\n\n### Added\n- n\n- x\n\n' + released
    assert script.with_note('# C\n\n## [Unreleased]\n\n' + released, '- n') == '# C\n\n## [Unreleased]\n\n### Added\n- n\n\n' + released
    fixed = '\n### Fixed\n- y\n\n'
    assert script.with_note('## [Unreleased]\n' + fixed + released, '- n') == '## [Unreleased]\n\n### Added\n- n\n' + fixed + released
