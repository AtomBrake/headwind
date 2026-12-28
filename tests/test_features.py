"""Feature switches (services/features.py): a feature turned off in Settings → Features leaves the sidebar and the dashboard, its pages show the
"turned off in Settings" note and its API a JSON error, its background work stops, and its data is kept for when it's turned on again. Health is
over Nutrition, Steps, Weight and Recovery without changing them. Full app, throwaway DB."""
import json
import re

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import credentials, device_auth, features, jobs


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        db.commit()
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    return app_module.create_app()


@pytest.fixture
def client(app):
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def run(app, fn):
    with app.app_context():
        db = database.get_db()
        out = fn(db)
        db.commit()
        return out


GOAL_SPORT = 'ride'


def switch(client, *off, default=False):
    """Settings → Features with every box ticked but these."""
    data = {'on': [n for n in features.NAMES if n not in off]}
    if default:
        data['default'] = '1'
    r = client.post('/settings/features', data=data)
    assert r.status_code == 302 and r.headers['Location'].endswith('/settings/features#features')


def stored(app, rider_id=1):
    return run(app, lambda db: features.stored(rider_id, db))


def is_on(app, name, rider_id=1):
    return run(app, lambda db: features.on(name, rider_id))


# ── The table of endpoints ──────────────────────────────────────────────

@pytest.mark.guard
def test_every_endpoint_and_blueprint_named_is_real(app):
    endpoints = {r.endpoint for r in app.url_map.iter_rules()}
    blueprints = set(app.blueprints)
    assert set(features.ENDPOINTS) <= endpoints, set(features.ENDPOINTS) - endpoints
    assert set(features.EXEMPT) <= endpoints
    assert set(features.BLUEPRINTS) <= blueprints, set(features.BLUEPRINTS) - blueprints
    for need in list(features.ENDPOINTS.values()) + list(features.BLUEPRINTS.values()):
        for name in (need if isinstance(need, tuple) else (need,)):
            assert name in features.BY_KEY


def test_an_unknown_name_is_an_error_not_quietly_on(app):
    with app.test_request_context('/'):
        with pytest.raises(KeyError):
            features.on('nutritoin')


def test_outside_a_request_the_rider_must_be_given(app):
    with app.app_context():
        with pytest.raises(ValueError):
            features.on('nutrition')
        assert features.on('nutrition', 1)


# ── Where they're kept ──────────────────────────────────────────────────

def test_step_13_makes_rider_settings_and_the_default(app):
    def cols(db, t):
        return {r[1] for r in db.execute(f'PRAGMA table_info({t})')}
    assert {'riderId', 'featuresOff'} <= run(app, lambda db: cols(db, 'RiderSettings'))
    assert 'featuresOff' in run(app, lambda db: cols(db, 'Settings'))


def test_each_rider_has_their_own_and_there_is_no_default_for_new_ones(app, client):
    """One person per Headwind: no athlete is added later, so Save, and start new athletes with these is gone, and a form that still sends
    default=1 changes only your own."""
    switch(client, 'heatmap')
    assert stored(app, 1) == {'heatmap'}
    assert stored(app, 2) == {'zwift'}                  # Sam has no row: the instance default, everything on but Zwift, which waits for a Zwift activity
    switch(client, 'heatmap', 'coach', default=True)
    assert stored(app, 1) == {'heatmap', 'coach'}
    assert stored(app, 2) == {'zwift'}                  # the default didn't move
    assert 'start new athletes' not in client.get('/settings/features').get_data(as_text=True)


def test_a_deleted_riders_switches_go_with_them(app, client):
    run(app, lambda db: features.save(db, 2, {'goals'}))
    with app.test_request_context('/'):
        db = database.get_db()
        features.forget_rider(db, 2)
        db.commit()
        assert db.execute('SELECT COUNT(*) FROM RiderSettings WHERE riderId=2').fetchone()[0] == 0


# ── Zwift, which sets itself ────────────────────────────────────────────

def _zwift_ride(app, aid='z', rider=1, sport='VirtualRide', lat=-11.70, lng=166.95):
    run(app, lambda db: db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData, startLat, startLng) "
                                   "VALUES (?, 'A ride', ?, ?, '2026-11-01T08:00:00', 20000, 3600, '{}', ?, ?)", [aid, sport, rider, lat, lng]))


def _sidebar_has_zwift(client):
    return 'href="/zwift"' in client.get('/dashboard').get_data(as_text=True)


def test_zwift_shows_from_the_first_zwift_activity(app, client):
    assert not is_on(app, 'zwift') and not _sidebar_has_zwift(client)
    assert 'Everything on' in client.get('/settings/').get_data(as_text=True)      # it waits: nobody set it to off
    _zwift_ride(app, 'road', sport='Ride', lat=51.50, lng=-0.12)                   # a real ride in London
    _zwift_ride(app, 'other', lat=10.0, lng=10.0)                                  # a virtual ride somewhere else than Zwift
    _zwift_ride(app, 'sams', rider=2)                                              # another athlete's
    assert not is_on(app, 'zwift') and not _sidebar_has_zwift(client) and is_on(app, 'zwift', 2)
    _zwift_ride(app)
    assert is_on(app, 'zwift') and _sidebar_has_zwift(client)


def test_a_zwift_run_counts_and_so_does_a_track_without_a_start(app):
    from services import streams, tracks
    _zwift_ride(app, sport='VirtualRun')
    assert is_on(app, 'zwift')
    _zwift_ride(app, 'track', rider=2, lat=None, lng=None)
    assert not is_on(app, 'zwift', 2)

    def track(db):
        streams.save(db, 'track', json.dumps({'latlng': {'data': [[-11.70 + i * 0.0002, 166.95] for i in range(60)]}}))
        tracks.fill(db)
    run(app, track)
    assert is_on(app, 'zwift', 2)


def test_your_own_choice_for_zwift_stays(app, client):
    switch(client, 'zwift', 'heatmap')                  # saved with Zwift as it was: still automatic
    _zwift_ride(app)
    assert is_on(app, 'zwift')
    switch(client, 'zwift')                             # set to off
    _zwift_ride(app, 'z2')
    assert not is_on(app, 'zwift') and not _sidebar_has_zwift(client)
    switch(client)                                      # and to on again
    run(app, lambda db: db.execute("DELETE FROM Activity"))
    assert is_on(app, 'zwift') and _sidebar_has_zwift(client)
    switch(client, 'heatmap')                           # a later save keeps it
    assert is_on(app, 'zwift')


def test_zwift_set_to_on_before_the_first_activity(app, client):
    switch(client)
    assert is_on(app, 'zwift') and _sidebar_has_zwift(client) and stored(app) == frozenset()


# ── Health over its four ────────────────────────────────────────────────

def test_health_overrides_its_four_without_changing_them(app, client):
    switch(client, 'steps')                            # Steps off on its own first
    assert not is_on(app, 'steps') and is_on(app, 'nutrition')
    switch(client, 'health', 'steps')                  # then Health off: the four boxes are sent as they were
    assert stored(app) == {'health', 'steps'}          # Nutrition, Weight and Recovery are still set on
    for name in ('nutrition', 'steps', 'weight', 'recovery'):
        assert not is_on(app, name)
    page = client.get('/settings/features').get_data(as_text=True)
    assert 'id="featureParts-health"' in page and 'feature-parts is-dimmed' in page
    switch(client, 'steps')                            # Health back on: the same choices as before
    assert is_on(app, 'nutrition') and is_on(app, 'weight') and is_on(app, 'recovery') and not is_on(app, 'steps')


def test_gear_is_over_gear_maintenance(app, client):
    switch(client, 'gear')
    assert not is_on(app, 'maintenance') and stored(app) == {'gear'}
    switch(client)
    assert is_on(app, 'maintenance')


# ── The sidebar, the dashboard and the pages ────────────────────────────

SIDEBAR = {'nutrition': 'href="/nutrition/"', 'steps': 'href="/nutrition/steps"', 'weight': 'href="/nutrition/weight"',
           'recovery': 'href="/recovery"', 'goals': 'href="/goals"', 'segments': 'href="/segments"', 'routes': 'href="/routes/"',
           'gear': 'href="/gear/"', 'heatmap': 'href="/heatmap"', 'gallery': 'href="/gallery"', 'analytics': 'href="/data"',
           'zwift': 'href="/zwift"',
           'training': 'href="/training"', 'challenges': 'href="/challenges"'}
# What stays with every switch off: a new page in the sidebar gets a switch in features.FEATURES, or a place here
CORE = {'/dashboard', '/activities', '/athletes', '/settings/'}


def test_a_switched_off_feature_leaves_the_sidebar(client):
    switch(client)                                     # Zwift too, which otherwise waits for a Zwift activity
    page = client.get('/dashboard').get_data(as_text=True)
    for link in SIDEBAR.values():
        assert link in page, link
    assert '>Health</div>' in page
    switch(client, *SIDEBAR)
    page = client.get('/dashboard').get_data(as_text=True)
    for link in SIDEBAR.values():
        assert link not in page, link
    assert '>Health</div>' not in page                 # nothing left under it
    switch(client, 'nutrition', 'steps', 'recovery')   # Weight on: the heading is back for it
    page = client.get('/dashboard').get_data(as_text=True)
    assert '>Health</div>' in page and SIDEBAR['weight'] in page and SIDEBAR['nutrition'] not in page


@pytest.mark.guard
def test_every_page_in_the_sidebar_has_a_switch_or_is_core(client):
    switch(client, *features.NAMES)
    page = client.get('/dashboard').get_data(as_text=True)
    side = page[page.index('<nav class="sidebar"'):page.index('</nav>')]
    links = {re.sub(r'^/athletes/.*', '/athletes', u) for u in re.findall(r'href="([^"]+)"', side)}      # Profile goes to Sam, who is left over
    assert links == CORE


def test_with_analytics_off_the_dashboards_tiles_stay_on_the_dashboard(client):
    assert 'href="/data#' in client.get('/dashboard').get_data(as_text=True)
    switch(client, 'analytics')
    page = client.get('/dashboard').get_data(as_text=True)
    assert 'href="/data' not in page and 'Total Time' in page
    assert client.post('/data/scan-efforts').get_json()['feature_off'] == 'analytics'


def _side(client, url='/dashboard'):
    page = client.get(url).get_data(as_text=True)
    return page[page.index('<nav class="sidebar"'):page.index('</nav>')]


def test_the_sidebar_is_in_groups_and_a_group_with_nothing_on_has_no_heading(client):
    switch(client)
    assert re.findall(r'nav-section-label">([^<]+)<|href="(/[^"/]+)', _side(client)) == [(h, u) for h, u in (
        ('', '/dashboard'), ('Activity', ''), ('', '/activities'), ('', '/gallery'), ('', '/gear'),
        ('Progress', ''), ('', '/training'), ('', '/goals'), ('', '/challenges'), ('', '/data'),
        ('Maps', ''), ('', '/routes'), ('', '/segments'), ('', '/heatmap'), ('', '/zwift'),
        ('Health', ''), ('', '/recovery'), ('', '/nutrition'), ('', '/nutrition'), ('', '/nutrition'),
        ('System', ''), ('', '/athletes'), ('', '/settings'))]
    assert '<form method="POST" action="/logout"' in _side(client)
    switch(client, *features.NAMES)
    assert re.findall(r'nav-section-label">([^<]+)<', _side(client)) == ['Activity', 'System']


def test_the_planner_is_on_the_routes_page_and_in_the_sidebar_only_without_it(client):
    link = 'href="/planner/"'
    assert link not in _side(client) and link in client.get('/routes/').get_data(as_text=True)
    assert re.search(r'href="/routes/"\s+class="nav-item active"', _side(client, '/planner/'))
    assert '<span class="crumb"><a href="/routes/">Routes</a></span>' in client.get('/planner/').get_data(as_text=True)
    switch(client, 'routes')
    assert link in _side(client) and '>Maps</div>' in _side(client)
    assert '<span class="crumb">' not in client.get('/planner/').get_data(as_text=True)
    switch(client, 'planner')
    assert link not in client.get('/routes/').get_data(as_text=True)


def test_the_ai_coach_is_a_training_page_and_in_the_sidebar_only_without_training(client):
    link = 'href="/ai"'
    pages = ('/training', '/training/builder', '/training/fitness', '/ai')
    assert link not in _side(client)
    assert all(link in client.get(u).get_data(as_text=True) for u in pages)
    assert re.search(r'href="/training"\s+class="nav-item active"', _side(client, '/ai'))
    switch(client, 'training')
    page = client.get('/ai').get_data(as_text=True)
    assert link in _side(client) and 'aria-label="Training pages"' not in page and '<span class="crumb">' not in page
    switch(client, 'coach')
    assert not any(link in client.get(u).get_data(as_text=True) for u in pages[:3])


def test_saved_routes_dont_need_the_planner(client):
    urls = (('get', '/planner/routes', 200), ('get', '/planner/routes/9', 404), ('get', '/planner/routes/9/export.gpx', 404),
            ('delete', '/planner/routes/9', 404), ('post', '/planner/routes/import', 200), ('post', '/planner/routes/from-activity/nope', 404))
    switch(client, 'planner')
    assert client.get('/planner/').status_code == 403
    for method, url, status in urls:
        assert getattr(client, method)(url).status_code == status, url
    switch(client, 'planner', 'routes')
    for method, url, _ in urls:
        assert getattr(client, method)(url).status_code == 403, url


def test_the_health_heading_goes_with_health(client):
    switch(client, 'health')
    page = client.get('/dashboard').get_data(as_text=True)
    assert '>Health</div>' not in page and SIDEBAR['recovery'] not in page


@pytest.mark.parametrize('name, url', [('nutrition', '/nutrition/'), ('steps', '/nutrition/steps'), ('weight', '/nutrition/weight'),
                                       ('weight', '/nutrition/weight/backfill'), ('recovery', '/recovery'), ('goals', '/goals'),
                                       ('segments', '/segments'), ('routes', '/routes/'), ('heatmap', '/heatmap'), ('coach', '/ai'),
                                       ('friends', '/friends'), ('gear', '/gear/'), ('gallery', '/gallery'), ('analytics', '/data'), ('zwift', '/zwift'), ('zwift', '/zwift/volcano-flat'), ('zwift', '/zwift/segments'), ('zwift', '/zwift/segments/zwift-kom'), ('roughness', '/roughness'), ('planner', '/planner/')])
def test_its_pages_show_the_note_not_a_404(client, name, url):
    switch(client)
    assert client.get(url).status_code == 200
    switch(client, name)
    r = client.get(url)
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and 'is off in Settings' in page and f'data-feature="{name}"' in page
    assert 'href="/settings/features#features"' in page
    switch(client)
    assert client.get(url).status_code == 200


def test_a_part_of_health_says_health_is_off(client):
    switch(client, 'health')
    page = client.get('/nutrition/steps').get_data(as_text=True)
    assert "It is a part of Health, which is off" in page


def test_its_api_answers_with_a_clear_json_error(client):
    switch(client, 'nutrition')
    r = client.get('/nutrition/api/day/2026-11-20')
    assert r.status_code == 403
    assert r.get_json() == {'error': 'Nutrition is off in Settings.', 'feature_off': 'nutrition', 'settings_url': '/settings/features#features'}
    r = client.post('/nutrition/api/water', json={'ml': 250})
    assert r.status_code == 403 and r.get_json()['feature_off'] == 'nutrition'


def test_the_nutrition_page_still_logs_weight_with_weight_off(client):
    switch(client, 'weight')
    assert client.get('/nutrition/api/weight/settings').status_code == 200      # the Nutrition page's weigh-ins
    assert client.get('/nutrition/api/weight/graph').status_code == 403         # the Weight page's own
    switch(client, 'weight', 'nutrition')
    assert client.get('/nutrition/api/weight/settings').status_code == 403


def test_recovery_today_leaves_the_dashboard_and_comes_back(app, client):
    run(app, lambda db: db.execute("INSERT INTO GarminDaily (date, restingHR, bodyBattery, sleepHours) VALUES ('2026-11-20', 48, 80, 7.5)"))
    assert 'Recovery Today' in client.get('/dashboard').get_data(as_text=True)
    switch(client, 'recovery')
    assert 'Recovery Today' not in client.get('/dashboard').get_data(as_text=True)
    assert run(app, lambda db: db.execute('SELECT COUNT(*) FROM GarminDaily').fetchone()[0]) == 1      # kept
    switch(client)
    assert 'Recovery Today' in client.get('/dashboard').get_data(as_text=True)


def test_the_goals_card_and_friends_button_leave_the_dashboard(app, client):
    from services import goals
    assert run(app, lambda db: goals.add_goal(db, 1, 'count', 'year', GOAL_SPORT, '50')) is None
    page = client.get('/dashboard').get_data(as_text=True)
    assert 'href="/friends"' in page and 'card-title">Goals<' in page
    switch(client, 'friends', 'goals')
    page = client.get('/dashboard').get_data(as_text=True)
    assert 'href="/friends"' not in page and 'card-title">Goals<' not in page


def test_the_gear_due_list_leaves_with_maintenance_but_the_bikes_stay(app, client):
    from services import gear
    bike = run(app, lambda db: gear.create_bike(db, 1, 'Roadie'))
    assert 'id="partCatalog"' in client.get(f'/gear/bike/{bike}').get_data(as_text=True)
    switch(client, 'maintenance')
    r = client.get('/gear/')
    assert r.status_code == 200 and 'Roadie' in r.get_data(as_text=True)       # Gear itself is still on, the bike too
    assert 'Needs attention' not in r.get_data(as_text=True)
    page = client.get(f'/gear/bike/{bike}').get_data(as_text=True)
    assert 'Roadie' in page and 'id="partCatalog"' not in page                 # no parts or service log
    assert client.post(f'/gear/bike/{bike}/part', data={'name': 'Chain'}).status_code == 403


def test_kit_keeps_its_replace_at_when_saved_with_maintenance_off(app, client):
    from services import kit
    kid = run(app, lambda db: kit.create(db, 1, 'Trainers', 'shoes', None, None, None, 0, 800000, None))
    switch(client, 'maintenance')
    assert 'name="replace"' not in client.get(f'/gear/kit/{kid}/edit').get_data(as_text=True)
    r = client.post('/gear/kit/save', data={'id': kid, 'name': 'Old trainers', 'kind': 'shoes'})
    assert r.status_code == 302
    row = run(app, lambda db: kit.get(db, kid))
    assert row['name'] == 'Old trainers' and row['replaceAtM'] == 800000


def test_the_edit_form_turns_an_items_warnings_off_and_keeps_them_with_maintenance_off(app, client):
    from services import gear, kit
    kid = run(app, lambda db: kit.create(db, 1, 'Beach shoes', 'shoes', None, None, None, 0, 100000, None))
    bike = run(app, lambda db: gear.create_bike(db, 1, 'Turbo'))
    assert 'name="warnings" value="1" checked' in client.get(f'/gear/kit/{kid}/edit').get_data(as_text=True)
    client.post('/gear/kit/save', data={'id': kid, 'name': 'Beach shoes', 'kind': 'shoes', 'replace': '100', 'warnings_shown': '1'})
    client.post('/gear/bike/save', data={'id': bike, 'name': 'Turbo', 'kind': 'road', 'warnings_shown': '1'})
    r = client.post('/gear/bike/save', data={'name': 'Spare', 'kind': 'road', 'warnings_shown': '1'})     # a new one, unticked from the start
    spare = int(r.headers['Location'].rstrip('/').split('/')[-1])
    assert run(app, lambda db: [kit.get(db, kid)['noWarnings'], gear.get_bike(db, bike)['noWarnings'], gear.get_bike(db, spare)['noWarnings']]) == [1, 1, 1]
    assert 'No warnings' in client.get(f'/gear/kit/{kid}').get_data(as_text=True)
    assert 'name="warnings" value="1" >' in client.get(f'/gear/bike/{bike}/edit').get_data(as_text=True)
    client.post('/gear/bike/save', data={'id': bike, 'name': 'Turbo', 'kind': 'road', 'warnings_shown': '1', 'warnings': '1'})
    assert run(app, lambda db: gear.get_bike(db, bike)['noWarnings']) == 0
    switch(client, 'maintenance')
    assert 'name="warnings"' not in client.get(f'/gear/kit/{kid}/edit').get_data(as_text=True)
    client.post('/gear/kit/save', data={'id': kid, 'name': 'Beach shoes', 'kind': 'shoes'})        # no box: what was set stays
    assert run(app, lambda db: kit.get(db, kid)['noWarnings']) == 1
    assert 'No warnings' not in client.get(f'/gear/kit/{kid}').get_data(as_text=True)


# ── The phone's API ─────────────────────────────────────────────────────

@pytest.fixture
def phone(app):
    with app.app_context():
        token = device_auth.create('Test phone')[0]
    return {'Authorization': f'Bearer {token}'}


def test_ping_lists_what_is_off(client, phone):
    assert client.get('/api/v1/ping', headers=phone).get_json()['features_off'] == ['zwift']       # no Zwift activity yet
    switch(client)
    assert client.get('/api/v1/ping', headers=phone).get_json()['features_off'] == []
    switch(client, 'health', 'friends')
    got = client.get('/api/v1/ping', headers=phone).get_json()['features_off']
    assert got == ['friends', 'health', 'nutrition', 'recovery', 'steps', 'weight']      # the four come with Health


def test_the_apps_endpoints_refuse_and_the_mixed_ones_leave_it_out(client, phone):
    switch(client, 'nutrition', 'recovery', 'segments', 'friends', 'live', 'gallery')
    for method, url in (('get', '/api/v1/gallery'), ('get', '/api/v1/sync/nutrition'), ('get', '/nutrition/api/recent'), ('get', '/api/v1/friends'),
                        ('get', '/api/v1/contacts'), ('post', '/api/v1/live/share')):
        r = getattr(client, method)(url, headers=phone, json={})
        assert r.status_code == 403 and r.get_json()['feature_off'], url
    today = client.get('/api/v1/today', headers=phone).get_json()
    assert today['entries'] == [] and today['steps'] is not None              # no food diary; Steps is still on
    assert client.get('/api/v1/overview', headers=phone).get_json()['recovery'] is None
    assert client.get('/api/v1/perform', headers=phone).get_json()['segments'] == []


def test_apple_health_days_are_taken_while_anything_uses_them(client, phone):
    day = {'days': [{'date': '2026-12-01', 'metric': 'active_kcal', 'value': 500}]}
    switch(client, 'steps', 'weight', 'recovery')       # Nutrition alone: its calorie burn comes from them
    assert client.post('/api/v1/health/days', headers=phone, json=day).status_code == 200
    switch(client, 'health')                            # the phone stops sending them (HealthSync.syncDays), and is refused if it does
    assert client.post('/api/v1/health/days', headers=phone, json=day).status_code == 403


# ── Background work ─────────────────────────────────────────────────────

def test_the_garmin_health_sync_reads_only_what_is_on(app, client, monkeypatch):
    from services import garmin
    read, weighed = [], []
    monkeypatch.setattr(garmin, '_fetch_day', lambda call, api, d: read.append(d) or {})
    monkeypatch.setattr(garmin, '_save_day', lambda db, d, m: None)
    monkeypatch.setattr(garmin, '_sync_weigh_ins', lambda api, db, rid, a, b: weighed.append(rid) or (0, 0))

    def sync():
        read.clear(); weighed.clear()
        return run(app, lambda db: garmin.sync_garmin(1, days=3, api=object()))
    assert sync() == 3 and len(read) == 3 and weighed == [1]
    switch(client, 'recovery')                          # Steps and Nutrition still need the daily figures
    assert sync() == 3 and len(read) == 3
    switch(client, 'recovery', 'steps', 'nutrition')    # nothing needs them; Weight still wants the weigh-ins
    assert sync() == 0 and read == [] and weighed == [1]
    switch(client, 'health')
    assert sync() == 0 and read == [] and weighed == []
    switch(client)
    assert sync() == 3 and weighed == [1]


def test_part_alerts_stop_with_maintenance_off(app, client, monkeypatch):
    from services import gear
    sent = []
    monkeypatch.setattr(gear, '_notify', lambda alerts: sent.append(alerts))
    switch(client, 'maintenance')
    quiet = run(app, lambda db: features.riders_without('maintenance', db))
    assert quiet == {1}                                 # Tom's switch; Sam has no row, so the default (on)
    assert run(app, lambda db: gear.evaluate_alerts(db, rider_id=1)) == []
    assert sent == []


def test_the_coach_doesnt_analyse_new_rides_with_it_off(app, client):
    from services import auto_analyse
    run(app, lambda db: db.execute("UPDATE Settings SET aiAutoAnalyse=1 WHERE id=1"))
    run(app, lambda db: db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, riderId, rawData) "
                                   "VALUES ('r1', 'Ride', 'Ride', datetime('now', 'localtime'), 10000, 1800, 1, '{}')"))
    assert run(app, lambda db: auto_analyse._wanted(db, 'r1'))
    switch(client, 'coach')
    assert not run(app, lambda db: auto_analyse._wanted(db, 'r1'))


def test_the_coach_leaves_out_recovery_and_steps_when_off(app, client, monkeypatch):
    from services import context, health
    real = health.recovery_days
    monkeypatch.setattr(health, 'recovery_days', lambda rid, until, days=3: [{**r, 'steps': 9876} for r in real(rid, until, days)])
    run(app, lambda db: db.execute("INSERT INTO GarminDaily (date, restingHR, steps) VALUES (date('now', 'localtime'), 48, 9876)"))
    run(app, lambda db: db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, riderId, rawData) "
                                   "VALUES ('r2', 'Ride', 'Ride', datetime('now', 'localtime'), 10000, 1800, 1, '{}')"))

    def ctx():
        with app.app_context():
            a = database.get_db().execute('SELECT * FROM Activity WHERE id=?', ['r2']).fetchone()
            return context.build_context(a)
    assert 'resting HR 48' in ctx() and 'steps 9,876' in ctx()
    switch(client, 'steps')
    assert 'resting HR 48' in ctx() and 'steps 9,876' not in ctx()
    switch(client, 'recovery')
    assert 'resting HR 48' not in ctx()


def test_calorie_goals_count_rides_only_with_steps_off(app, client):
    from services import goal_model
    run(app, lambda db: db.execute("UPDATE Settings SET stepGoal=12000 WHERE id=1"))
    with_steps = run(app, lambda db: goal_model.profile(1))
    assert with_steps['steps_counted'] and with_steps['activity'] > goal_model.SEDENTARY
    switch(client, 'steps')
    without = run(app, lambda db: goal_model.profile(1))
    assert not without['steps_counted'] and without['activity'] == goal_model.SEDENTARY
    assert run(app, lambda db: goal_model.profile())['activity'] == with_steps['activity']    # no rider: as before there were switches


def test_home_assistant_entities_are_taken_down_and_come_back(app, client, monkeypatch):
    from services import mqtt
    sent = []
    monkeypatch.setattr(mqtt, 'broker', lambda: ('broker', 1883, None, None))
    monkeypatch.setattr(mqtt, '_broker_send', lambda msgs, *conn: sent.extend(msgs))
    monkeypatch.setattr(mqtt, '_last_state', {})
    monkeypatch.setattr(mqtt, '_taken_down', set())
    monkeypatch.setattr(mqtt, '_fail_count', 0)
    monkeypatch.setattr(mqtt, '_next_retry', 0.0)
    cfg = 'homeassistant/sensor/bike_tracker_garmin_hrv/config'

    def push():
        sent.clear()
        with app.app_context():
            mqtt.push_update()
        return {m['topic']: m['payload'] for m in sent}
    first = push()
    assert first[cfg] and json.loads(first[cfg])['name'] == 'Recovery HRV'
    sent.clear()
    switch(client, 'recovery')                          # saving the switches queues the update for the worker
    jobs.run_queued(app)
    gone = {m['topic']: m['payload'] for m in sent}
    assert 'homeassistant/sensor/bike_tracker_garmin_steps/config' not in gone     # Steps is still on
    assert gone[cfg] == '' and gone['homeassistant/sensor/bike_tracker_garmin_hrv/state'] == ''
    assert mqtt._taken_down >= {'garmin_hrv', 'nutrition_recovery_history'}
    assert 'garmin_steps' not in mqtt._taken_down       # Steps is still on
    assert push().get(cfg) is None                      # taken down once, not again on every push
    sent.clear()
    switch(client)                                      # on again: published afresh as the switches are saved
    jobs.run_queued(app)
    got = {m['topic']: m['payload'] for m in sent}
    assert got.get(cfg) and json.loads(got[cfg])['name'] == 'Recovery HRV'
