"""The phone API the iPhone and Watch apps use beyond recording rides: every sport in the Overview, sessions with no track (strength, a pool swim),
Apple Health's daily figures, photos, and the Watch's own token."""
import json
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

import pytest

import database
from services import sports, tz
from services import streams as _streams
from tests.page_data import page_data
from tests.friend_code import spend


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def phone(tmp_path, monkeypatch):
    import app as app_module
    import config
    from services import credentials
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'app.db'))
    monkeypatch.setattr(config.Config, 'APP_URL', 'https://h.example')     # the outside address phones pair with
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    app = app_module.create_app()
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        d.commit()
        av = credentials.auth_version()
    web = app.test_client()
    with web.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    token = web.post('/phones/create', json={'name': 'iPhone', 'server_url': 'https://h.example'}).get_json()['token']
    c = app.test_client()
    c.app_, c.web, c.H = app, web, {'Authorization': 'Bearer ' + token}
    return c


def db(phone):
    return database.get_db()


def add(phone, aid, sport, day, dist=0, secs=1800, kcal=100, rider=1):
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Activity (id, riderId, type, sportType, name, startDate, startDateLocal, distance, movingTime, elapsedTime, "
                  "totalElevationGain, calories, rawData) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'{}')",
                  [aid, rider, sport, sport, aid, f'{day}T08:00:00Z', f'{day}T08:00:00', dist, secs, secs, 10, kcal])
        d.commit()


# ── Strength, HIIT and Yoga ────────────────────────────────────────────────────────────

@pytest.mark.parametrize('key, sport', [
    ('strength_training', 'Strength'), ('Weight Training', 'Strength'), ('Crossfit', 'Strength'), ('TraditionalStrengthTraining', 'Strength'),
    ('FunctionalStrengthTraining', 'Strength'), ('CoreTraining', 'Strength'), ('hiit', 'HIIT'), ('HighIntensityIntervalTraining', 'HIIT'),
    ('yoga', 'Yoga'), ('Yoga', 'Yoga'), ('pilates', 'Pilates'), ('MindAndBody', 'Other'),
    ('indoor_rowing', 'VirtualRow'), ('running', 'Run'), ('lap_swimming', 'PoolSwim'),
])
def test_strength_hiit_and_yoga_are_sports(key, sport):
    assert sports.from_type(key) == sport


def test_they_stay_out_of_the_ride_and_on_foot_totals():
    for s in ('Strength', 'HIIT', 'Yoga'):
        assert not sports.is_ride(s) and sports.stat_group(s) == s and sports.segment_family(s) is None
        assert s in sports.SPORTS and sports.icon(s) != '🏅'


# ── Sessions with no track ─────────────────────────────────────────────────────────────

def test_a_strength_session_needs_no_distance_and_gets_met_calories(phone):
    with phone.app_.app_context():
        database.get_db().execute("INSERT INTO WeightLog (riderId, logDate, weightKg, source) VALUES (1, ?, 80, 'manual')", [tz.today().isoformat()])
        database.get_db().commit()
    r = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': 'Strength', 'start': '2026-10-20T18:30:00+01:00', 'duration_s': 3600, 'client_id': 'abc', 'source': 'ios', 'avg_hr': 112})
    assert r.status_code == 201, r.get_json()
    with phone.app_.app_context():
        a = database.get_db().execute('SELECT sportType, distance, calories, source, averageHeartrate, startDateLocal FROM Activity WHERE id=?',
                                      [r.get_json()['id']]).fetchone()
    assert (a['sportType'], a['distance'], a['source'], a['averageHeartrate']) == ('Strength', 0, 'ios', 112)
    assert a['calories'] == 280                       # 3.5 MET x 80 kg x 1 h
    assert a['startDateLocal'] == '2026-10-20T18:30:00'    # +01:00 is London's summer time
    again = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': 'Strength', 'start': '2026-10-20T18:30:00+01:00', 'duration_s': 3600, 'client_id': 'abc', 'source': 'ios'})
    assert again.status_code == 200 and again.get_json()['status'] == 'exists'


def test_a_pool_swim_keeps_the_watchs_calories(phone):
    r = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': 'Swim', 'start': '2026-10-21T07:00:00Z', 'duration_s': 1800, 'distance_m': 1500, 'calories': 321, 'source': 'ios'})
    assert r.status_code == 201
    with phone.app_.app_context():
        a = database.get_db().execute('SELECT distance, calories, caloriesRaw FROM Activity WHERE id=?', [r.get_json()['id']]).fetchone()
    assert (a['distance'], a['calories'], a['caloriesRaw']) == (1500, 321, None)


def test_a_session_still_refuses_what_it_cant_be(phone):
    bad = phone.post('/api/v1/activities', headers=phone.H, json={'sport': 'Darts', 'start': '2026-10-21T07:00:00Z', 'duration_s': 1800})
    assert bad.status_code == 400
    short = phone.post('/api/v1/activities', headers=phone.H, json={'sport': 'Yoga', 'start': '2026-10-21T07:00:00Z', 'duration_s': 10})
    assert short.status_code == 400


# ── Every sport in the Overview ────────────────────────────────────────────────────────

def test_overview_totals_each_sport_group_on_its_own(phone):
    today = tz.today()
    add(phone, 'r1', 'Ride', today.isoformat(), dist=20000)
    add(phone, 'r2', 'EBikeRide', today.isoformat(), dist=10000)
    add(phone, 'w1', 'Run', today.isoformat(), dist=5000)
    add(phone, 'w2', 'Swim', today.isoformat(), dist=1500)
    add(phone, 'w3', 'Strength', today.isoformat(), secs=2700)
    add(phone, 'old', 'Run', (today - timedelta(days=400)).isoformat(), dist=10000)
    add(phone, 'sam', 'Run', today.isoformat(), dist=99999, rider=2)
    o = phone.get('/api/v1/overview', headers=phone.H).get_json()
    groups = {g['key']: g for g in o['groups']}
    assert [g['key'] for g in o['groups']] == ['ride', 'foot', 'swim', 'Strength']
    assert groups['ride']['totals']['week'] == {'count': 2, 'distance_m': 30000, 'moving_s': 3600, 'elev_m': 20, 'calories': 200}
    assert groups['foot']['totals']['week']['distance_m'] == 5000 and groups['foot']['totals']['all']['distance_m'] == 15000
    assert groups['swim']['totals']['week']['distance_m'] == 1500         # never added to the runs
    assert groups['Strength']['style'] == 'time' and not groups['Strength']['has_distance']
    assert groups['foot']['style'] == 'pace' and groups['swim']['style'] == 'swim'
    assert not {'all', 'week', 'month', 'year', 'workouts', 'weekly', 'sports'} & set(o)    # the ride-only totals are gone: groups has them
    current = o['weekly_all'][-1]
    assert current['current'] and current['by']['foot']['distance_m'] == 5000 and current['by']['Strength']['moving_s'] == 2700


def test_lists_label_each_sport_and_filter_by_group(phone):
    today = tz.today().isoformat()
    add(phone, 'r1', 'VirtualRide', today, dist=20000)
    add(phone, 'w1', 'Run', today, dist=5000)
    add(phone, 'w2', 'Hike', today, dist=8000)
    add(phone, 'n1', None, today, dist=1000)                                # no sport: counted with the rides, but not called one
    items = phone.get('/api/v1/activities?group=foot', headers=phone.H).get_json()['items']
    assert sorted(i['id'] for i in items) == ['w1', 'w2'] and {i['group'] for i in items} == {'foot'}
    ride = phone.get('/api/v1/activities?group=ride', headers=phone.H).get_json()['items']
    assert sorted((i['id'], i['label']) for i in ride) == [('n1', 'Activity'), ('r1', 'Indoor ride')]
    assert phone.get('/api/v1/activities?group=nothing', headers=phone.H).get_json() == {'total': 0, 'offset': 0, 'items': [],
                                                                                         'gear_choices': [], 'with_choices': []}


# ── Apple Health ───────────────────────────────────────────────────────────────────────

def post_health(phone, days):
    return phone.post('/api/v1/health/days', headers=phone.H, json={'days': days})


def test_apple_health_days_are_stored_once_and_replaced(phone):
    d = tz.today().isoformat()
    r = post_health(phone, [{'date': d, 'metric': 'steps', 'value': 9000}, {'date': d, 'metric': 'resting_hr', 'value': 52},
                            {'date': d, 'metric': 'hrv_sdnn', 'value': 48.4}, {'date': d, 'metric': 'sleep_hours', 'value': 7.25},
                            {'date': d, 'metric': 'steps', 'value': 1e9}, {'date': 'yesterday', 'metric': 'steps', 'value': 1},
                            {'date': d, 'metric': 'blood_type', 'value': 1}, {'date': d, 'metric': 'steps', 'value': True}])
    assert r.status_code == 200
    assert r.get_json()['saved'] == 4 and r.get_json()['skipped'] == 4
    post_health(phone, [{'date': d, 'metric': 'steps', 'value': 9500}])          # sent again later in the day
    assert phone.get('/api/v1/today', headers=phone.H).get_json()['steps']['today'] == 9500
    rec = phone.get('/api/v1/overview', headers=phone.H).get_json()['recovery']
    assert (rec['restingHR'], rec['hrv'], rec['hrv_kind'], rec['sleepHours'], rec['source']) == (52, 48, 'sdnn', 7.25, 'apple_health')
    assert rec['bodyBattery'] is None and rec['hrvBalanced'] is None
    summary = phone.get('/api/v1/health', headers=phone.H).get_json()['metrics']
    assert summary['steps'] == {'last': d, 'days': 1} and summary['weight_kg'] is None


def test_garmin_wins_for_a_day_it_has(phone):
    d = tz.today().isoformat()
    with phone.app_.app_context():
        database.get_db().execute('INSERT INTO GarminDaily (date, restingHR, hrv, hrvBalanced, steps) VALUES (?, 48, 70, 1, 4000)', [d])
        database.get_db().commit()
    post_health(phone, [{'date': d, 'metric': 'resting_hr', 'value': 55}, {'date': d, 'metric': 'hrv_sdnn', 'value': 30},
                        {'date': d, 'metric': 'sleep_hours', 'value': 6.5}, {'date': d, 'metric': 'steps', 'value': 6000}])
    rec = phone.get('/api/v1/overview', headers=phone.H).get_json()['recovery']
    assert (rec['restingHR'], rec['hrv'], rec['hrv_kind'], rec['hrvBalanced']) == (48, 70, 'rmssd', 1)
    assert rec['sleepHours'] == 6.5 and rec['steps'] == 6000 and rec['source'] == 'apple_health+garmin'   # Garmin had no sleep that night


def apple_night(d, deep=1.5, rem=1.75, core=4.0, awake=0.25, in_bed=7.5):
    return [{'date': d, 'metric': m, 'value': v} for m, v in (('sleep_hours', deep + rem + core), ('sleep_deep', deep), ('sleep_rem', rem),
                                                              ('sleep_core', core), ('sleep_awake', awake), ('sleep_in_bed', in_bed))]


def test_apple_health_sleep_stages(phone):
    from services import context
    d = tz.today().isoformat()
    r = post_health(phone, apple_night(d) + [{'date': d, 'metric': 'sleep_deep', 'value': 25}])
    assert r.get_json()['saved'] == 6 and r.get_json()['errors'] == ['sleep_deep out of range']
    rec = phone.get('/api/v1/overview', headers=phone.H).get_json()['recovery']
    assert (rec['sleepHours'], rec['sleepDeep'], rec['sleepRem'], rec['sleepLight'], rec['sleepAwakeMin'], rec['sleepInBed'], rec['sleepEfficiency']) == \
        (7.25, 1.5, 1.75, 4.0, 15, 7.5, 97)
    page = phone.web.get('/recovery').get_data(as_text=True)
    head, body = page[page.index('Daily Log'):page.index('</thead>')], page[page.index('<tbody>'):page.index('</tbody>')]
    assert '>Deep / REM<' in head and '1.5h / 1.8h' in body and '97%' in body
    assert page_data(page, 'recoveryData')['stages']['deep'][-1] == 1.5        # drawn as a stack (static/js/garmin.js)
    with phone.app_.app_context():
        block = context._build_garmin_context(d, 1)
    assert 'deep 1.5h, REM 1.8h, light 4.0h' in block and 'efficiency 97% (15 min awake)' in block


def test_garmins_sleep_comes_with_its_own_stages_not_apples(phone):
    d = tz.today().isoformat()
    with phone.app_.app_context():
        database.get_db().execute('INSERT INTO GarminDaily (date, sleepHours) VALUES (?, 6.8)', [d])     # an older Garmin: hours, no stages
        database.get_db().commit()
    post_health(phone, apple_night(d))
    rec = phone.get('/api/v1/overview', headers=phone.H).get_json()['recovery']
    assert rec['sleepHours'] == 6.8 and rec['sleepDeep'] is None and rec['sleepEfficiency'] is None
    page = phone.web.get('/recovery').get_data(as_text=True)
    assert '>Deep / REM<' not in page and page_data(page, 'recoveryData')['stages'] is None


def test_apple_health_never_overwrites_another_sources_weigh_in_or_body_fat(phone):
    d, d2 = tz.today().isoformat(), (tz.today() - timedelta(days=1)).isoformat()
    with phone.app_.app_context():
        x = database.get_db()
        x.execute("INSERT INTO WeightLog (riderId, logDate, weightKg, source) VALUES (1, ?, 81.0, 'manual')", [d])
        x.execute("INSERT INTO BodyMetric (riderId, logDate, metric, value, unit, source) VALUES (1, ?, 'body_fat', 20, '%', 'homeassistant')", [d])
        x.commit()
    post_health(phone, [{'date': d, 'metric': 'weight_kg', 'value': 79.0}, {'date': d2, 'metric': 'weight_kg', 'value': 79.5},
                        {'date': d, 'metric': 'body_fat', 'value': 25}])
    post_health(phone, [{'date': d2, 'metric': 'weight_kg', 'value': 79.4}])     # a re-sent day replaces Apple's own
    with phone.app_.app_context():
        x = database.get_db()
        w = {r['logDate']: (r['weightKg'], r['source']) for r in x.execute('SELECT logDate, weightKg, source FROM WeightLog WHERE riderId=1')}
        fat = x.execute("SELECT value, source FROM BodyMetric WHERE metric='body_fat'").fetchone()
    assert w == {d: (81.0, 'manual'), d2: (79.4, 'apple_health')}
    assert tuple(fat) == (20, 'homeassistant')


def test_apple_health_calories_make_the_days_burn(phone):
    from services import health
    d = tz.today().isoformat()
    post_health(phone, [{'date': d, 'metric': 'active_kcal', 'value': 600}])
    with phone.app_.app_context():
        assert health.device_burn(1, d) is None                                  # active alone is far short of a day
    post_health(phone, [{'date': d, 'metric': 'basal_kcal', 'value': 1700}])
    with phone.app_.app_context():
        assert health.device_burn(1, d) == (2300, 'Apple Health total')
    day = phone.web.get(f'/nutrition/api/day/{d}').get_json()
    assert (day['burned'], day['burn_source']) == (2300, 'Apple Health total')


def test_apple_health_feeds_the_ai_recovery_context(phone):
    from services import context
    d = tz.today().isoformat()
    post_health(phone, [{'date': d, 'metric': 'hrv_sdnn', 'value': 41}, {'date': d, 'metric': 'resting_hr', 'value': 50}])
    with phone.app_.app_context():
        block = context._build_garmin_context(d, 1)
    assert block.startswith('Apple Health recovery data') and 'SDNN' in block and 'resting HR 50bpm' in block


def test_apple_health_fills_the_recovery_page(phone):
    d = tz.today().isoformat()
    assert 'No recovery data yet' in phone.web.get('/recovery').get_data(as_text=True)
    post_health(phone, [{'date': d, 'metric': 'resting_hr', 'value': 52}, {'date': d, 'metric': 'hrv_sdnn', 'value': 41}])
    page = phone.web.get('/recovery').get_data(as_text=True)
    assert 'No recovery data yet' not in page and 'From Apple Health' in page and '52 bpm' in page and 'SDNN' in page
    assert 'batteryChart"' not in page and 'stressChart"' not in page               # Apple Health has neither
    head = page[page.index('Daily Log'):page.index('</thead>')]
    assert '>Resting HR<' in head and '>HRV<' in head
    for empty in ('>Sleep<', '>Sleep Score<', '>Body Battery<', '>Steps<', '>Stress<'):          # no value on any day: no column of dashes
        assert empty not in head, empty
    day1, day2 = (tz.today() - timedelta(days=1)).isoformat(), (tz.today() - timedelta(days=2)).isoformat()
    post_health(phone, [{'date': day1, 'metric': 'hrv_sdnn', 'value': 39}, {'date': day2, 'metric': 'steps', 'value': 9000}])
    page = phone.web.get('/recovery').get_data(as_text=True)
    head, body = page[page.index('Daily Log'):page.index('</thead>')], page[page.index('<tbody>'):page.index('</tbody>')]
    assert '>Steps<' in head and '9,000' in body, 'one day with steps brings the column'
    assert body.count('<tr>') == 3 and '39' in body, 'a day with only an HRV is listed'


def test_recovery_draws_a_days_chart_only_from_a_watch_still_worn(phone):
    """A few minutes' readings weeks ago, from a Garmin since put away, drew a heart-rate chart above Apple Health's, beside an empty Body Battery."""
    today = tz.today()
    ago = lambda n: (today - timedelta(days=n)).isoformat()
    worn = lambda n, value: json.dumps([[i * 600_000, value] for i in range(n)])          # a reading every 10 minutes

    def garmin(day, hr=None, bb=None):
        with phone.app_.app_context():
            db = database.get_db()
            db.execute('INSERT OR REPLACE INTO GarminDaily (date, hrStream, bodyBatteryStream) VALUES (?,?,?)', [day, hr, bb])
            db.commit()

    def shown():
        page = phone.web.get('/recovery').get_data(as_text=True)
        data = json.loads(page.split('id="recoveryData">')[1].split('</script>')[0])
        return ('id="hrIntradayChart"' in page, 'id="bbIntradayChart"' in page), [v[0][1] if v else None for v in (data['hrIntraday'], data['bbIntraday'])]

    post_health(phone, [{'date': ago(0), 'metric': 'resting_hr', 'value': 52}])
    garmin(ago(20), worn(100, 61), worn(100, 41))
    assert shown() == ((False, False), [None, None]), 'too long ago'
    garmin(ago(0), worn(3, 72))
    assert shown() == ((False, False), [None, None]), 'a few minutes today'
    garmin(ago(1), worn(100, 62))
    assert shown() == ((True, False), [62, None]), 'the last full day, with no empty Body Battery card'
    garmin(ago(2), worn(100, 63), worn(100, 43))
    assert shown() == ((True, True), [62, 43]), 'each chart has its own latest day'


def test_forgetting_apple_health(phone):
    d = tz.today().isoformat()
    post_health(phone, [{'date': d, 'metric': 'steps', 'value': 9000}, {'date': d, 'metric': 'weight_kg', 'value': 80}])
    assert phone.delete('/api/v1/health', headers=phone.H).get_json() == {'deleted': 2}
    assert phone.get('/api/v1/overview', headers=phone.H).get_json()['recovery'] is None


def test_a_bad_health_batch_is_refused(phone):
    assert phone.post('/api/v1/health/days', headers=phone.H, json={'days': 'lots'}).status_code == 400
    assert post_health(phone, [{'date': tz.today().isoformat(), 'metric': 'steps', 'value': 1}] * 5001).status_code == 400


# ── The Watch's own token ──────────────────────────────────────────────────────────────

def test_the_watch_gets_a_token_of_its_own_that_goes_with_the_phones(phone):
    r = phone.post('/api/v1/devices/watch', headers=phone.H)
    assert r.status_code == 201 and r.get_json()['name'] == 'iPhone · Apple Watch'
    watch = {'Authorization': 'Bearer ' + r.get_json()['token']}
    assert phone.get('/api/v1/ping', headers=watch).status_code == 200
    assert phone.post('/api/v1/devices/watch', headers=watch).status_code == 403          # a Watch can't make more
    assert phone.web.post('/api/v1/devices/watch').status_code == 403                    # nor can a web login
    second = phone.post('/api/v1/devices/watch', headers=phone.H).get_json()['token']
    assert phone.get('/api/v1/ping', headers=watch).status_code == 401                   # the first Watch token stopped
    watch2 = {'Authorization': 'Bearer ' + second}
    with phone.app_.app_context():
        phone_id = database.get_db().execute("SELECT id FROM DeviceToken WHERE name='iPhone'").fetchone()[0]
    phone.web.post(f'/phones/{phone_id}/revoke')
    assert phone.get('/api/v1/ping', headers=watch2).status_code == 401                  # revoking the phone revokes its Watch


# ── Tokens not used for 90 days ────────────────────────────────────────────────────────

def _age(phone, name, created_days, used_days=None):
    with phone.app_.app_context():
        db = database.get_db()
        db.execute("UPDATE DeviceToken SET createdAt=datetime('now', ?), lastUsedAt=" + ("datetime('now', ?)" if used_days is not None else 'NULL') +
                   " WHERE name=?", [f'-{created_days} days', *([f'-{used_days} days'] if used_days is not None else []), name])
        db.commit()


def test_tokens_unused_for_90_days_are_flagged_and_revoked_with_their_watch(phone):
    watch = {'Authorization': 'Bearer ' + phone.post('/api/v1/devices/watch', headers=phone.H).get_json()['token']}
    old = phone.web.post('/phones/create', json={'name': 'Old Pixel', 'server_url': 'https://h.example'}).get_json()['token']
    phone.web.post('/phones/create', json={'name': 'New tablet', 'server_url': 'https://h.example'})
    _age(phone, 'iPhone', 400, 120)                     # the phone's own token: not used for 120 days...
    _age(phone, 'iPhone · Apple Watch', 300, 3)         # ...but its Watch's was, three days ago
    _age(phone, 'Old Pixel', 200)                       # never used, made 200 days ago
    _age(phone, 'New tablet', 10)                       # never used, but new
    page = phone.web.get('/settings/phones').get_data(as_text=True)
    assert '1 token has not been used for more than 90 days' in page and page.count('not used for more than 90 days') == 1

    _age(phone, 'iPhone · Apple Watch', 300, 95)        # now the Watch is quiet too: the phone, with its Watch, and the Pixel
    page = phone.web.get('/settings/phones').get_data(as_text=True)
    assert '3 tokens have not been used for more than 90 days' in page and page.count('not used for more than 90 days') == 3
    assert phone.web.post('/phones/revoke-stale').get_json() == {'ok': True, 'revoked': 3}
    for h in (phone.H, watch, {'Authorization': 'Bearer ' + old}):
        assert phone.get('/api/v1/ping', headers=h).status_code == 401
    with phone.app_.app_context():
        live = [r[0] for r in database.get_db().execute('SELECT name FROM DeviceToken WHERE revokedAt IS NULL')]
    assert live == ['New tablet']
    assert 'not been used for more than' not in phone.web.get('/settings/phones').get_data(as_text=True)


def test_a_quiet_watch_alone_is_revoked_alone(phone):
    watch = {'Authorization': 'Bearer ' + phone.post('/api/v1/devices/watch', headers=phone.H).get_json()['token']}
    _age(phone, 'iPhone · Apple Watch', 200, 100)
    assert phone.web.post('/phones/revoke-stale').get_json()['revoked'] == 1
    assert phone.get('/api/v1/ping', headers=watch).status_code == 401
    assert phone.get('/api/v1/ping', headers=phone.H).status_code == 200


# ── Photos ─────────────────────────────────────────────────────────────────────────────

def jpeg():
    from PIL import Image
    out = BytesIO()
    Image.new('RGB', (2400, 1800), (200, 30, 30)).save(out, 'JPEG')
    return out.getvalue()


def test_photos_from_the_app(phone):
    add(phone, 'r1', 'Ride', tz.today().isoformat(), dist=20000)
    add(phone, 'sams', 'Ride', tz.today().isoformat(), dist=20000, rider=2)
    up = lambda rid, data, **f: phone.post(f'/api/v1/activities/{rid}/photos', headers=phone.H, content_type='multipart/form-data',
                                           data={'file': (BytesIO(data), 'IMG_1.jpg'), **f})
    r = up('r1', jpeg(), caption='Top of the climb', client_id='p1')
    assert r.status_code == 201
    photos = r.get_json()['photos']
    assert len(photos) == 1 and photos[0]['caption'] == 'Top of the climb'
    assert len(up('r1', jpeg(), client_id='p1').get_json()['photos']) == 1                 # a retry isn't added twice
    assert up('r1', b'not a picture').status_code == 422
    assert up('sams', jpeg()).status_code == 404                                         # not this rider's
    detail = phone.get('/api/v1/activities/r1', headers=phone.H).get_json()
    assert detail['photos'] == photos
    f = phone.get(photos[0]['url'], headers=phone.H)
    assert f.status_code == 200 and f.mimetype == 'image/jpeg'
    assert phone.get(photos[0]['thumb_url'], headers=phone.H).status_code == 200
    assert phone.get('/api/v1/photos/../app.db', headers=phone.H).status_code == 404
    gone = phone.delete(f"/api/v1/activities/r1/photos/{photos[0]['id']}", headers=phone.H)
    assert gone.status_code == 200 and gone.get_json()['photos'] == []


def test_photos_are_put_in_order_and_captioned_from_the_app(phone):
    add(phone, 'r1', 'Ride', tz.today().isoformat(), dist=20000)
    add(phone, 'sams', 'Ride', tz.today().isoformat(), dist=20000, rider=2)
    with phone.app_.app_context():
        from services import photos
        db = database.get_db()
        for rid in ('r1', 'r1', 'r1', 'sams'):
            photos.save(db, rid, jpeg(), phone.app_.config['DATABASE'], position=photos.next_position(db, rid))
        db.commit()
        sams = db.execute("SELECT id FROM ActivityPhoto WHERE activityId='sams'").fetchone()[0]
    ids = lambda: [p['id'] for p in phone.get('/api/v1/activities/r1', headers=phone.H).get_json()['photos']]
    a, b, c = ids()
    order = lambda new, rid='r1': phone.post(f'/api/v1/activities/{rid}/photos/order', headers=phone.H, json={'ids': new})
    r = order([c, a, b])
    assert r.status_code == 200 and [p['id'] for p in r.get_json()['photos']] == [c, a, b] == ids()
    assert order([c, a]).status_code == 400                                              # every photo, exactly once
    assert order([c, a, a]).status_code == 400
    assert order([c, a, b, sams]).status_code == 400                           # not another activity's
    assert order(['c', 'a', 'b']).status_code == 400
    assert phone.post('/api/v1/activities/r1/photos/order', headers=phone.H, json={}).status_code == 400
    assert order([sams], rid='sams').status_code == 404                              # not this rider's
    assert ids() == [c, a, b]

    cap = lambda pid, body, rid='r1': phone.patch(f'/api/v1/activities/{rid}/photos/{pid}', headers=phone.H, json=body)
    r = cap(a, {'caption': '  Top of the climb  '})
    assert r.status_code == 200 and [p['caption'] for p in r.get_json()['photos']] == [None, 'Top of the climb', None]
    assert cap(a, {'caption': 'x' * 500}).get_json()['photos'][1]['caption'] == 'x' * 200
    assert cap(a, {'caption': ''}).get_json()['photos'][1]['caption'] is None             # empty clears it
    assert cap(a, {}).status_code == 400 and cap(a, {'caption': 5}).status_code == 400
    assert cap(sams, {'caption': 'mine'}).status_code == 404                  # another activity's photo
    assert cap(sams, {'caption': 'mine'}, rid='sams').status_code == 404


def test_an_open_water_swim_from_the_watch_is_a_swim_with_its_calories(phone):
    from tests.test_phone_sport_bike import gpx
    r = phone.post('/api/v1/activities', headers=phone.H, content_type='multipart/form-data',
                   data={'file': (BytesIO(gpx('swimming', step=0.00001)), 'Morning Swim.gpx'), 'sport': 'Swim', 'client_id': 'w1', 'source': 'ios',
                         'calories': '210.4'})
    assert r.status_code == 201, r.get_json()
    w = phone.get(f"/api/v1/activities/{r.get_json()['id']}", headers=phone.H).get_json()
    assert (w['sport'], w['calories'], w['source']) == ('Swim', 210, 'ios')
    walk = phone.post('/api/v1/activities', headers=phone.H, content_type='multipart/form-data',
                      data={'file': (BytesIO(gpx('walking', start=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc))), 'Walk.gpx'),
                            'sport': 'Strength', 'client_id': 'w2'})           # an hour after the swim: not a copy of it
    assert phone.get(f"/api/v1/activities/{walk.get_json()['id']}", headers=phone.H).get_json()['sport'] == 'Walk'   # a timed-only sport can't have a track: the file's own sport


def test_a_sessions_start_keeps_the_phones_own_clock(phone):
    r = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': 'Yoga', 'start': '2026-10-20T18:30:00-04:00', 'duration_s': 1800, 'client_id': 'ny', 'source': 'ios'})
    assert r.status_code == 201, r.get_json()
    with phone.app_.app_context():
        a = database.get_db().execute('SELECT startDateLocal, startDate FROM Activity WHERE id=?', [r.get_json()['id']]).fetchone()
    assert (a['startDateLocal'], a['startDate']) == ('2026-10-20T18:30:00', '2026-10-20T22:30:00')   # 6.30pm in New York
    typed = phone.post('/api/v1/activities', headers=phone.H, json={'sport': 'Yoga', 'date': '2026-01-10', 'time': '09:00', 'duration_s': 1800})
    with phone.app_.app_context():
        a = database.get_db().execute('SELECT startDateLocal, startDate FROM Activity WHERE id=?', [typed.get_json()['id']]).fetchone()
    assert (a['startDateLocal'], a['startDate']) == ('2026-01-10T09:00:00', '2026-01-10T09:00:00')   # the home zone, London in winter


def test_an_indoor_ride_from_the_phone_goes_on_the_chosen_bike(phone):
    with phone.app_.app_context():
        x = database.get_db()
        x.executemany("INSERT INTO Bike (id, riderId, name, kind, archived) VALUES (?,?,?,?,0)", [(1, 1, 'Roadie', 'road'), (2, 1, 'Turbo', 'road'), (3, 2, "Sam's", 'road')])
        x.execute('UPDATE Rider SET defaultBikeId=1 WHERE id=1')
        x.commit()
    body = {'sport': 'VirtualRide', 'start': '2026-10-20T18:30:00+01:00', 'duration_s': 3600, 'distance_m': 30000, 'source': 'ios'}
    turbo = phone.post('/api/v1/activities', headers=phone.H, json={**body, 'client_id': 'a', 'bike_id': 2}).get_json()['id']
    other = phone.post('/api/v1/activities', headers=phone.H, json={**body, 'client_id': 'b', 'bike_id': 3, 'start': '2026-10-21T18:30:00+01:00'}).get_json()['id']
    with phone.app_.app_context():
        bikes = {r['id']: r['bikeId'] for r in database.get_db().execute('SELECT id, bikeId FROM Activity')}
    assert bikes[turbo] == 2 and bikes[other] == 1           # Sam's bike isn't the rider's: the default


def test_a_phone_request_bigger_than_the_app_ever_sends_is_refused(phone, monkeypatch):
    monkeypatch.setattr('services.limits.MAX_PHONE_REQUEST', 1000)
    big = phone.post('/api/v1/health/days', headers=phone.H, json={'days': [{'date': '2026-10-01', 'metric': 'steps', 'value': 1}] * 100})
    assert big.status_code == 413
    small = phone.post('/api/v1/health/days', headers=phone.H, json={'days': []})
    assert small.status_code == 200


def test_perform_marks_the_fastest_on_each_segment(phone):
    with phone.app_.app_context():
        x = database.get_db()
        x.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng) VALUES (1, 'Hill', 0, 0, 1, 1), (2, 'Flat', 0, 0, 1, 1)")
        x.commit()
    add(phone, 'r1', 'Ride', tz.today().isoformat(), dist=20000)
    add(phone, 'sams', 'Ride', tz.today().isoformat(), dist=20000, rider=2)
    with phone.app_.app_context():
        x = database.get_db()
        x.executemany("INSERT INTO SegmentEffort (segmentId, activityId, elapsedSecs, activityDate) VALUES (?,?,?,?)",
                      [(1, 'r1', 100, '2026-10-01'), (1, 'sams', 90, '2026-10-01'), (2, 'r1', 50, '2026-10-01'), (2, 'sams', 60, '2026-10-01')])
        x.commit()
    segs = {s['name']: s['isKom'] for s in phone.get('/api/v1/perform', headers=phone.H).get_json()['segments']}
    assert segs == {'Hill': False, 'Flat': True}


def test_nan_is_not_a_number_here(phone):
    r = phone.post('/api/v1/activities', headers={**phone.H, 'Content-Type': 'application/json'},
                   data='{"sport": "Yoga", "start": "2026-10-20T18:30:00Z", "duration_s": 1800, "avg_hr": NaN}')
    assert r.status_code == 400
    h = phone.post('/api/v1/health/days', headers={**phone.H, 'Content-Type': 'application/json'},
                   data='{"days": [{"date": "2026-10-20", "metric": "steps", "value": NaN}, {"date": "2026-10-20", "metric": "weight_kg", "value": Infinity}]}')
    assert h.get_json()['saved'] == 0


# ── Zwift maps ─────────────────────────────────────────────────────────────────────────

def test_a_zwift_ride_comes_with_its_world_and_the_map_takes_the_token(phone, monkeypatch):
    import json
    track = json.dumps({'latlng': {'data': [[-11.70 + i * 0.0002, 166.95 + i * 0.0002] for i in range(60)]}})
    with phone.app_.app_context():
        d = database.get_db()
        for aid, sport in (('zw', 'VirtualRide'), ('real', 'Ride')):      # the same spot: only the virtual one is in Watopia
            d.execute("INSERT INTO Activity (id, riderId, sportType, name, startDateLocal, distance, movingTime, rawData) "
                      "VALUES (?, 1, ?, ?, '2026-10-01T08:00:00', 20000, 3600, '{}')", [aid, sport, aid])
            _streams.save(d, aid, track)
        d.commit()
    w = phone.get('/api/v1/activities/zw', headers=phone.H).get_json()['zwift_world']
    assert w['slug'] == 'watopia' and w['url'] == '/api/v1/zwift/watopia.png' and w['credit']
    assert w['bounds'] == [[-11.74087, 166.87747], [-11.62597, 167.03255]]
    assert phone.get('/api/v1/activities/real', headers=phone.H).get_json()['zwift_world'] is None

    monkeypatch.setattr('services.zwift.map_image', lambda slug: b'\x89PNG...' if slug == 'watopia' else None)
    r = phone.get('/api/v1/zwift/watopia.png', headers=phone.H)
    assert r.status_code == 200 and r.mimetype == 'image/png' and r.data == b'\x89PNG...'
    assert phone.get('/api/v1/zwift/atlantis.png', headers=phone.H).status_code == 404
    assert phone.get('/api/v1/zwift/watopia.png').status_code == 401                    # no token


def test_the_app_makes_a_friend_code_for_its_own_address(phone):
    from services import feed_tokens
    r = phone.post('/api/v1/friends/tokens', headers=phone.H, json={'name': 'Sam', 'foods': False, 'since': '2026-01-01',
                                                                    'server_url': 'https://h.example/'})
    assert r.status_code == 201
    made = r.get_json()
    assert made['link'] == 'headwind://friend?c=' + made['code']
    assert feed_tokens.read_code(made['code'])[:2] == ('https://h.example', None)
    assert made['token'] == '' and made['expires_in'] == 900        # the key an app from before one-time codes can't do without
    made = spend(phone, made)
    with phone.app_.app_context():
        row = feed_tokens.lookup(made['token'])
        assert (row['name'], row['shareActivities'], row['shareFoods'], row['sinceDate']) == ('Sam', 1, 0, '2026-01-01')
    assert phone.post('/api/v1/friends/tokens', headers=phone.H, json={'name': ' '}).status_code == 400
    assert phone.post('/api/v1/friends/tokens', json={'name': 'Sam'}).status_code == 401


def test_the_app_adds_a_friend_from_their_code(phone, monkeypatch):
    from services import feed_tokens
    monkeypatch.setattr('routes.friends.probe_riders', lambda url, token: ([{'id': 3, 'name': 'Sam', 'isDefault': 1}, {'id': 4, 'name': 'Alex'}], None))
    code = feed_tokens.share_code('https://sam.example', 'hwf_samstoken')
    got = phone.post('/api/v1/friends/probe', headers=phone.H, json={'code': 'headwind://friend?c=' + code}).get_json()
    assert got == {'url': 'https://sam.example', 'riders': [{'name': 'Sam', 'isDefault': True}, {'name': 'Alex', 'isDefault': False}]}
    r = phone.post('/api/v1/friends', headers=phone.H, json={'code': code, 'rider': 'Alex', 'name': 'Alex P'})
    assert r.status_code == 201
    with phone.app_.app_context():
        f = db(phone).execute('SELECT name, url, token, riderName FROM Friend').fetchone()
        assert (f['name'], f['url'], f['token'], f['riderName']) == ('Alex P', 'https://sam.example', 'hwf_samstoken', 'Alex')
    assert phone.post('/api/v1/friends/probe', headers=phone.H, json={'code': 'nonsense'}).status_code == 400
    monkeypatch.setattr('routes.friends.probe_riders', lambda url, token: (None, 'Their Headwind does not accept that feed token. Check the token and try again.'))
    r = phone.post('/api/v1/friends/probe', headers=phone.H, json={'code': code})
    assert r.status_code == 502 and 'does not accept that feed token' in r.get_json()['error']
