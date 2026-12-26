"""Goals (services/goals.py): progress from the activities as they are, by kind of sport, against an even pace. Throwaway DBs. The two linked
instances here (pair) are tests/test_challenges.py's too."""
import io
import re
from datetime import date

import pytest
from flask import Flask

import database
from routes import friends
from services import feed_tokens, goals, periods

CAL = periods.Prefs(periods.CALENDAR, 0)              # calendar weeks from Monday: what every install had before the setting


def make_app(path, rider, other, token_in, token_out, url):
    """An instance whose default rider is `rider`, who follows `other` (reading their feed with token_out) and shares with them (token_in)."""
    app = Flask(__name__)
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    app.register_blueprint(friends.bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, ?, 1)", [rider])
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES (?, ?)", [other, feed_tokens._hash(token_in)])
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, ?, ?, ?)", [other, url, token_out])
        d.commit()
    return app


def ride(db, aid, day, dist=10000, climb=100, sport='Ride', secs=1800, rider=1):
    db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, totalElevationGain, riderId, rawData) "
               "VALUES (?,?,?,?,?,?,?,?,'{}')", [aid, aid, sport, f'{day}T08:00:00', dist, secs, climb, rider])
    db.commit()


@pytest.fixture
def pair(tmp_path, monkeypatch):
    tom = make_app(tmp_path / 'tom.db', 'Tom', 'Alex', 'for-alex', 'for-tom', 'https://alex.example')
    alex = make_app(tmp_path / 'alex.db', 'Alex', 'Tom', 'for-tom', 'for-alex', 'https://tom.example')
    clients = {'tom.example': tom.test_client(), 'alex.example': alex.test_client()}

    def peer(url, headers, timeout):
        host, path = url.split('://', 1)[1].split('/', 1)
        resp = clients[host].get('/' + path, headers=headers)
        assert resp.status_code == 200
        return io.BytesIO(resp.data)
    monkeypatch.setattr(friends, 'open_peer', peer)
    return tom, alex


def on(app, fn):
    with app.app_context():
        d = database.get_db()
        out = fn(d)
        d.commit()
        return out


def sync(app):
    return on(app, lambda d: friends._do_ride_sync(1))


# ── Goals ───────────────────────────────────────────────────────

def test_a_weekly_distance_goal_counts_only_its_sport_and_week(pair):
    tom, _ = pair

    def go(d):
        assert goals.add_goal(d, 1, 'distance', 'week', 'ride', '50') is None          # miles: no Settings.units means imperial
        ride(d, 'mon', '2026-10-19', dist=20000)
        ride(d, 'tue', '2026-10-20', dist=20000)
        ride(d, 'run', '2026-10-20', dist=10000, sport='Run')                              # not a ride
        ride(d, 'last', '2026-10-12', dist=90000)                                          # last week: hit it
        return goals.goals(d, 1, today=date(2026, 10, 21), p=CAL)[0]
    g = on(tom, go)
    assert round(g['done']) == 40000 and g['pct'] == round(100 * 40000 / (50 * 1609.344))
    assert g['status'] == 'ahead'                      # by Wednesday night an even pace is 3/7 of 50 = 21.4 mi; 24.9 done
    assert g['days_left'] == 5 and g['history'][-1]['hit'] and g['streak'] == 1


def test_on_track_against_an_even_pace(pair):
    tom, _ = pair

    def go(d):
        goals.add_goal(d, 1, 'climb', 'week', 'all', '1000')                              # feet, every sport
        ride(d, 'a', '2026-10-19', climb=150)                                              # 492 ft by Tuesday night: 2/7 of 1000 is 286
        ride(d, 'swim', '2026-10-20', climb=500, sport='Swim')                             # no climbing in the water
        return goals.goals(d, 1, today=date(2026, 10, 20), p=CAL)[0]
    g = on(tom, go)
    assert round(g['done']) == 150 and g['status'] == 'ahead' and g['expected_pct'] == 29
    g = on(tom, lambda d: goals.goals(d, 1, today=date(2026, 10, 24), p=CAL)[0])         # Saturday: 6/7 is 857 ft, still 492
    assert g['status'] == 'behind' and g['days_left'] == 2


def test_a_rolling_weekly_goal_counts_the_past_7_days(pair):
    """On a Monday the week is last Tuesday to today, not today alone; the history is the 7-day blocks before it."""
    tom, _ = pair

    def go(d):
        goals.add_goal(d, 1, 'distance', 'week', 'ride', '50')
        ride(d, 'last-mon', '2026-10-12', dist=90000)                                     # 8 days back: the block before
        ride(d, 'tue', '2026-10-13', dist=30000)                                          # 6 days back: in
        ride(d, 'sun', '2026-10-18', dist=20000)                                          # yesterday: in
        ride(d, 'mon', '2026-10-19', dist=10000)                                          # today, a Monday: in
        return goals.goals(d, 1, today=date(2026, 10, 19), p=periods.Prefs(periods.ROLLING, 0))[0]
    g = on(tom, go)
    assert round(g['done']) == 60000 and g['period_label'] == 'Past 7 days' and g['period_dates'] == '13–19 Oct'
    assert g['days_left'] == 1 and g['rolling'] and g['status'] == 'behind'              # 37.3 mi of 50: no even pace to be ahead of
    assert g['history'][-1]['label'] == '6–12 Oct' and g['history'][-1]['hit'] and g['streak'] == 1


def test_a_rolling_monthly_goal_on_the_1st_includes_last_months_days(pair):
    tom, _ = pair

    def go(d):
        goals.add_goal(d, 1, 'count', 'month', 'all', '3')
        for i, day in enumerate(('2026-10-04', '2026-10-05', '2026-10-20', '2026-10-31', '2026-11-01')):
            ride(d, f'r{i}', day)
        return goals.goals(d, 1, today=date(2026, 11, 1), p=periods.Prefs(periods.ROLLING, 0))[0]
    g = on(tom, go)
    assert g['done'] == 4 and g['status'] == 'done'                                       # 5 Oct to 1 Nov: the 4th is 29 days back
    assert g['period_label'] == 'Past 28 days' and g['title'].endswith('every 28 days')
    g = on(tom, lambda d: goals.goals(d, 1, today=date(2026, 11, 1), p=CAL)[0])
    assert g['done'] == 1 and g['period_label'] == 'November' and g['days_left'] == 30   # the calendar month: the 1st alone


def test_a_goal_of_rides_and_runs_counts_both_and_nothing_else(pair):
    tom, _ = pair

    def go(d):
        assert goals.add_goal(d, 1, 'count', 'week', ['group:ride', 'sport:Run'], '3') is None
        ride(d, 'r1', '2026-10-19')
        ride(d, 'r2', '2026-10-20', sport='EBikeRide')          # every kind of ride
        ride(d, 'run', '2026-10-21', sport='Run')
        ride(d, 'walk', '2026-10-21', sport='Walk')             # on foot, but only runs were picked
        ride(d, 'swim', '2026-10-22', sport='Swim')
        return goals.goals(d, 1, today=date(2026, 10, 22), p=CAL)[0]
    g = on(tom, go)
    assert g['done'] == 3 and g['status'] == 'done' and g['sports'] == ['group:ride', 'sport:Run']
    assert g['title'] == '3 activities (rides or runs) a week' and g['icon'] == '🚴🏃'
    stored = on(tom, lambda d: tuple(d.execute('SELECT sport, sports FROM Goal').fetchone()))
    assert stored == ('all', '["group:ride", "sport:Run"]')     # an older Headwind: as near as one group gets


def test_a_distance_goal_of_runs_and_walks_adds_their_distances(pair):
    tom, _ = pair

    def go(d):
        assert goals.add_goal(d, 1, 'distance', 'week', ['sport:Run', 'sport:Walk'], '5') is None
        ride(d, 'run', '2026-10-19', sport='Run', dist=5000)
        ride(d, 'walk', '2026-10-20', sport='Walk', dist=3000)
        ride(d, 'hike', '2026-10-20', sport='Hike', dist=9000)  # on foot too, but not picked
        return goals.goals(d, 1, today=date(2026, 10, 20), p=CAL)[0]
    g = on(tom, go)
    assert round(g['done']) == 8000
    assert on(tom, lambda d: d.execute('SELECT sport FROM Goal').fetchone()[0]) == 'foot'


def test_a_goal_an_older_headwind_added_counts_its_group(pair):
    tom, _ = pair

    def go(d):
        d.execute("INSERT INTO Goal (riderId, metric, period, sport, target) VALUES (1, 'count', 'week', 'foot', 2)")    # no sports
        ride(d, 'ride', '2026-10-19')
        ride(d, 'walk', '2026-10-19', sport='Walk')
        return goals.goals(d, 1, today=date(2026, 10, 19), p=CAL)[0]
    g = on(tom, go)
    assert g['done'] == 1 and g['sports'] == ['group:foot']
    assert on(tom, lambda d: goals.weekly_count(d, 1))['keys'] == ['group:foot']


def test_every_sport_counts_any_sport(pair):
    tom, _ = pair

    def go(d):
        assert goals.add_goal(d, 1, 'time', 'week', None, '1') is None
        ride(d, 'yoga', '2026-10-19', sport='Yoga', secs=1800, dist=0)
        ride(d, 'paddle', '2026-10-19', sport='Paddle', secs=1800)
        return goals.goals(d, 1, today=date(2026, 10, 19), p=CAL)[0]
    g = on(tom, go)
    assert g['done'] == 3600 and g['sports'] is None and g['icon'] == '🏅' and g['title'] == '1h 00m of time a week'


def test_weekly_count_is_the_riders_weekly_goal_of_a_number_of_activities(pair):
    tom, _ = pair
    assert on(tom, lambda d: goals.weekly_count(d, 1)) is None              # none until the rider sets one
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'month', 'ride', '10'))
    on(tom, lambda d: goals.add_goal(d, 1, 'distance', 'week', 'ride', '50'))
    assert on(tom, lambda d: goals.weekly_count(d, 1)) is None
    on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', ['group:ride', 'group:swim'], '4'))
    w = on(tom, lambda d: goals.weekly_count(d, 1))
    assert w['target'] == 4 and w['keys'] == ['group:ride', 'group:swim'] and w['nouns'] == 'rides or swims'


def test_goals_that_cant_be_measured_are_refused(pair):
    tom, _ = pair
    assert on(tom, lambda d: goals.add_goal(d, 1, 'distance', 'week', 'all', '10')).startswith('For a distance goal, select sports with distances that you can add together')
    assert on(tom, lambda d: goals.add_goal(d, 1, 'distance', 'week', ['group:ride', 'sport:Run'], '10')).startswith('For a distance goal')
    assert on(tom, lambda d: goals.add_goal(d, 1, 'climb', 'week', ['sport:Swim'], '10')) == 'Swims do not have climbing.'
    assert on(tom, lambda d: goals.add_goal(d, 1, 'climb', 'week', ['sport:Kitesurf'], '10')) == 'Those sports do not have climbing.'
    assert on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', [], '3')).startswith('Select at least one sport')
    assert on(tom, lambda d: goals.add_goal(d, 1, 'count', 'week', ['nonsense'], '3')).startswith('Select at least one sport')
    assert on(tom, lambda d: goals.add_goal(d, 1, 'climb', 'week', 'swim', '10')) == 'Swims do not have climbing.'
    assert on(tom, lambda d: goals.add_goal(d, 1, 'time', 'week', 'ride', 'lots')).startswith('Enter the target')
    assert on(tom, lambda d: goals.add_goal(d, 1, 'time', 'week', 'ride', '-3')).startswith('Enter the target')
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM Goal').fetchone()[0]) == 0


# ── The pages ───────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    import app as app_module
    import config
    from services import credentials

    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'web.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("UPDATE Settings SET units='metric' WHERE id=1")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        ride(d, 'today', date.today().isoformat(), dist=12000, climb=200)
        av = credentials.auth_version()
    c = a.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_goals_page_adds_shows_and_deletes_a_goal(client):
    assert 'No goals yet' in client.get('/goals').get_data(as_text=True)
    assert 'Goals &rarr;' not in client.get('/dashboard').get_data(as_text=True)          # no card on the dashboard until there's a goal
    r = client.post('/goals/add', data={'metric': 'distance', 'sport': 'ride', 'period': 'week', 'target': '100'})
    assert r.status_code == 302 and 'error' not in r.headers['Location']
    html = client.get('/goals').get_data(as_text=True)
    assert '100 km of distance (rides) a week' in html and '<strong>12.0 km</strong> of 100 km' in html
    assert '100 km of distance (rides) a week' in client.get('/dashboard').get_data(as_text=True)
    r = client.post('/goals/add', data={'metric': 'distance', 'every': '1', 'period': 'week', 'target': '100'})
    assert 'error=' in r.headers['Location']
    r = client.post('/goals/add', data={'metric': 'count', 'period': 'week', 'target': '3'})          # nothing ticked
    assert 'error=' in r.headers['Location']
    client.post('/goals/1/delete', data={'rider': '1'})
    assert 'No goals yet' in client.get('/goals').get_data(as_text=True)


def test_a_met_goal_is_done_in_a_calendar_week_and_only_currently_met_in_the_past_7_days(client):
    """The past 7 days move on each day, so a goal met today is possibly not met tomorrow: it's never "Done"."""
    client.post('/goals/add', data={'metric': 'distance', 'sport': 'ride', 'period': 'week', 'target': '10'})
    for mode, says, not_says in ((periods.ROLLING, 'Currently met', 'Done'), (periods.CALENDAR, 'Done', 'Currently met')):
        with client.application.app_context():
            d = database.get_db()
            periods.save(d, 1, mode, 0)
            d.commit()
        for page in ('/goals', '/dashboard'):
            html = client.get(page).get_data(as_text=True)
            assert f'<span class="chip ok">{says}</span>' in html and f'<span class="chip ok">{not_says}</span>' not in html, (mode, page)


def test_the_goal_form_takes_any_set_of_sports(client):
    html = client.get('/goals').get_data(as_text=True)
    for key in ('group:ride', 'group:run', 'group:walk', 'group:swim', 'group:racket', 'sport:Ride', 'sport:TrailRun'):    # the whole tree
        assert f'value="{key}"' in html
    r = client.post('/goals/add', data={'metric': 'count', 'period': 'week', 'target': '3', 'sports': ['group:ride', 'sport:Run']})
    assert r.status_code == 302 and 'error' not in r.headers['Location']
    r = client.post('/goals/add', data={'metric': 'time', 'period': 'month', 'target': '20', 'every': '1', 'sports': ['group:ride']})
    assert 'error' not in r.headers['Location']                      # Every sport wins over a sport left ticked
    html = client.get('/goals').get_data(as_text=True)
    assert '3 activities (rides or runs) a week' in html and '20h 00m of time' in html


def test_an_edit_changes_the_goal_in_place(client):
    client.post('/goals/add', data={'metric': 'distance', 'period': 'week', 'target': '100', 'sports': ['group:ride']})
    assert 'href="/goals/1/edit"' in client.get('/goals').get_data(as_text=True)
    page = client.get('/goals/1/edit').get_data(as_text=True)
    assert 'action="/goals/1/edit"' in page and 'value="100" required' in page and '<option value="week" selected>' in page
    assert re.search(r'value="group:ride" data-group[^>]* checked', page) and not re.search(r'name="every"[^>]* checked', page)
    r = client.post('/goals/1/edit', data={'metric': 'count', 'period': 'month', 'target': '8', 'sports': ['group:ride', 'sport:Run'], 'rider': '1'})
    assert r.status_code == 302 and r.headers['Location'] == '/goals'
    html = client.get('/goals').get_data(as_text=True)
    assert '8 activities (rides or runs)' in html and '100 km' not in html and '/goals/2/edit' not in html
    page = client.get('/goals/1/edit').get_data(as_text=True)
    assert '<option value="count" selected>' in page and '<span data-unit-for="goalMetric">activities</span>' in page
    client.post('/goals/1/edit', data={'metric': 'time', 'period': 'week', 'target': '5', 'every': '1'})
    assert re.search(r'name="every"[^>]* checked', client.get('/goals/1/edit').get_data(as_text=True))


def test_an_edit_that_cannot_be_saved_keeps_the_goal_and_what_was_typed(client):
    client.post('/goals/add', data={'metric': 'distance', 'period': 'week', 'target': '100', 'sports': ['group:ride']})
    r = client.post('/goals/1/edit', data={'metric': 'distance', 'period': 'year', 'target': '250', 'sports': ['group:ride', 'sport:Run']})
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and 'For a distance goal, select sports' in page
    assert 'value="250" required' in page and '<option value="year" selected>' in page
    assert re.search(r'value="sport:Run"[^>]* checked', page)
    r = client.post('/goals/1/edit', data={'metric': 'nonsense', 'period': 'week', 'target': 'lots'})
    assert r.status_code == 200 and 'Select what to count' in r.get_data(as_text=True)
    assert '100 km of distance (rides) a week' in client.get('/goals').get_data(as_text=True)
    assert client.get('/goals/9/edit').status_code == client.post('/goals/9/edit', data={'metric': 'count'}).status_code == 404


def test_an_edit_keeps_a_target_that_was_not_changed_and_only_the_riders_own_goal(pair):
    tom, _ = pair

    def go(d):
        goals.add_goal(d, 1, 'distance', 'week', 'ride', '50')
        d.execute('UPDATE Goal SET target=80000')                                          # set in km: 49.7 mi on the form
        assert goals.edit_goal(d, 1, 1, 'distance', 'month', ['group:ride'], '49.7') is None
        assert goals.edit_goal(d, 2, 1, 'count', 'week', None, '1') == 'That goal is no longer here.'
        kept = tuple(d.execute('SELECT target, period, sport, sports FROM Goal').fetchone())
        assert goals.edit_goal(d, 1, 1, 'distance', 'month', ['group:ride'], '49.8') is None
        return kept, d.execute('SELECT target FROM Goal').fetchone()[0]
    kept, changed = on(tom, go)
    assert kept == (80000, 'month', 'ride', '["group:ride"]') and round(changed) == 80145
