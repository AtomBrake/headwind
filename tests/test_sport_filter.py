"""The sport filter on the dashboard and the Data page: every sport by default, the rider leaves some out, and distances only add up within a stat group
(rides, on foot, swims, each other sport alone). Speed for rides, pace on foot, per 100 m for swims. Full app, throwaway DB."""
import json
import re
from datetime import date, timedelta

import pytest

import app as app_module
import config
import database
from services import credentials, sports, units
from tests.page_data import page_data


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)       # no MQTT / Garmin / friend background loops
    app = app_module.create_app()
    today = date.today()                                                 # this week's Monday, or 1 January if that is later: everything lands in
    day = max(today - timedelta(days=today.weekday()), today.replace(month=1, day=1))   # this week's bar and this year
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        for aid, sport, dist, secs, elev, cals, hour in (
                ('r1', 'Ride', 40000, 5400, 300, 900, 7),        # 40 km in 1:30
                ('run1', 'Run', 10000, 3000, 50, 700, 9),        # 10 km in 50:00, 5:00 /km
                ('walk1', 'Walk', 5000, 3600, 20, 250, 12),      # 5 km in an hour
                ('swim1', 'Swim', 2000, 2400, 0, 500, 18)):      # 2 km in 40:00, 2:00 /100 m
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, totalElevationGain, calories) "
                       "VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)", [aid, aid, sport, f'{day.isoformat()}T{hour:02d}:00:00', dist, secs, elev, cals])
        db.execute("UPDATE Activity SET averageSpeed = distance * 1.0 / movingTime WHERE id='r1'")     # workouts are often saved without one
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _dash(html, key):
    return page_data(html, 'dashboardData')[key]


def test_stat_groups_and_how_speed_reads():
    assert [sports.stat_group(s) for s in ('Ride', 'VirtualRide', 'EBikeRide', None, 'Run', 'Trail Run', 'Walk', 'Hike', 'Swim', 'Paddle')] == \
        ['ride', 'ride', 'ride', 'ride', 'foot', 'foot', 'foot', 'foot', 'swim', 'Paddle']
    assert [sports.rate_style(s) for s in ('Ride', 'Run', 'Walk', 'Swim', 'Paddle')] == ['speed', 'pace', 'pace', 'swim', 'speed']
    assert units.fmt_swim_pace(2000 / 2400) == '2:00 /100 m' and units.fmt_swim_pace(0) == '—'
    assert units.fmt_rate(10000 / 3000, 'pace', 'metric') == '5:00 /km' and units.fmt_rate(None, 'speed') == '—'


def test_every_sport_shows_time_and_each_groups_own_distance_never_one_sum(client):
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'Total Time' in html and 'Total Distance' not in html
    assert '24.9 mi' in html and '9.3 mi' in html and '1.2 mi' in html            # 40 km of rides, 15 km on foot, 2 km of swims, each on its own
    assert '35.0 mi' not in html                                                  # never the 57 km of all of them added up
    assert '>4h 0m<' in html                                                      # 1:30 + 50:00 + 1:00 + 40:00 = 4 hours of training
    week = _dash(html, 'weekly')[-1]
    assert week['dist_m'] is None and week['secs'] == 14400
    assert {g: v['dist_m'] for g, v in week['by'].items()} == {'ride': 40000, 'foot': 15000, 'swim': 2000}
    assert [g['key'] for g in _dash(html, 'chartGroups')] == ['ride', 'foot', 'swim']
    assert _dash(html, 'yearSpeed') == [] and _dash(html, 'rateStyle') is None   # no speed line mixing ride speeds with walking paces
    assert 'data-metric="distance"' not in html and 'data-metric="time"' in html


def test_the_weekly_chart_names_and_colours_only_the_sports_of_these_weeks(client):
    with client.application.app_context():
        db = database.get_db()
        old, now = (date.today() - timedelta(days=400)).isoformat(), date.today().isoformat()
        for aid, sport, day in [(s, s, old) for s in ('Canoe', 'HIIT', 'Kayak', 'Kitesurf', 'Yoga')] + [('ski', 'AlpineSki', now), ('sup', 'StandUpPaddle', now)]:
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime) VALUES (?, ?, 1, ?, ?, 5000, 3600)",
                       [aid, aid, sport, f'{day}T10:00:00'])
        db.commit()
    html = client.get('/dashboard').get_data(as_text=True)
    groups = _dash(html, 'chartGroups')
    assert [g['label'] for g in groups] == ['Rides', 'On foot', 'Swims', 'Alpine ski', 'Stand-up paddle']     # by name, and none from last year
    assert len({g['color'] for g in groups}) == 5 and _dash(html, 'severalSports') is True
    html = client.get('/dashboard?only=Kayak').get_data(as_text=True)               # one sport with nothing in these weeks: the speed line has its colour
    assert [g['key'] for g in _dash(html, 'chartGroups')] == ['Kayak'] and _dash(html, 'severalSports') is False


def test_the_colours_of_a_chart_are_all_different():
    from services.sport_filter import GROUP_COLOURS, OTHER_COLOURS
    colours = [*GROUP_COLOURS.values(), *OTHER_COLOURS]
    assert len(set(colours)) == len(colours) == 12


def test_leaving_out_rides_and_swims_gives_distance_and_pace_on_foot(client):
    html = client.get('/dashboard?skip=Ride&skip=Swim').get_data(as_text=True)
    assert 'Total Distance' in html and '9.3 mi' in html                          # the run and the walk do add up
    assert '/activities/run1' in html and '/activities/r1' not in html and '/activities/swim1' not in html
    assert _dash(html, 'rateStyle') == 'pace' and '>Pace</button>' in html
    monday = date.today() - timedelta(days=date.today().weekday())                # the points are this year's, and Monday can be in last year
    if monday.year == date.today().year:
        assert {r['id'] for r in _dash(html, 'yearSpeed')} == {'run1', 'walk1'}   # a workout without a stored speed gets distance over time
    assert '· 8:03 /mi ·' in html                                                  # 5:00 /km is 8:03 /mi, as a pace in the run's row
    assert 'skip=Ride&amp;skip=Swim' in html                                      # the list, week and Data links keep the filter
    assert re.search(r'data-sport value="Ride"\s+data-change', html)                 # the left-out sports are unticked


def test_only_shortcuts_and_old_one_sport_links(client):
    html = client.get('/dashboard').get_data(as_text=True)
    hrefs = re.findall(r'<a class="sport-only[^"]*" href="([^"]+)"', html)
    assert hrefs == ['/dashboard?group=ride', '/dashboard?group=run', '/dashboard?group=walk', '/dashboard?group=swim']   # one per family, by what it
    # keeps: a kind of ride done later joins it
    html = client.get('/dashboard?group=foot').get_data(as_text=True)
    assert '/activities/run1' in html and '/activities/walk1' in html and '/activities/r1' not in html and _dash(html, 'rateStyle') == 'pace'
    html = client.get('/dashboard?sport=swim').get_data(as_text=True)              # an old link: one sport, by part of its name
    assert '/activities/swim1' in html and '/activities/r1' not in html and '· 2:00 /100 m</div>' in html


def test_each_family_is_one_chip_with_its_only_link_in_its_menu(client):
    html = client.get('/dashboard').get_data(as_text=True)
    menus = re.findall(r'<details class="sport-menu".*?</details>', html, re.S)
    assert len(menus) == 4 and all(m.count('class="sport-only') == 1 for m in menus)
    assert 'href="/dashboard?group=run"' in menus[1]                                # the runs' "Only" is in the runs' menu
    assert '<span class="sport-only-sep">' not in html.split('class="sport-include sport-filter"')[1].split('<select')[0]   # no row of "Only" links


def test_a_family_of_one_sport_is_named_for_the_family(client):
    html = client.get('/dashboard').get_data(as_text=True)
    boxes = re.findall(r'<label class="sport-family-box" title="([^"]*)">.*?</label>', html, re.S)
    names = [re.sub(r'<[^>]+>|\d+/\d+', '', b).split('> ')[-1].strip()
             for b in re.findall(r'<label class="sport-family-box".*?</label>', html, re.S)]
    assert names == ['🚴 Rides', '🏃 Runs', '🥾 Walks and hikes', '🏊 Swims'], 'as the favourites and the "Only" links say, not "Run"'
    assert boxes[1] == 'Run: 1 activity'                                            # the sport itself is in the tooltip


def test_data_page_follows_the_filter(client):
    html = client.get('/data').get_data(as_text=True)
    assert 'Monthly Time (hours)' in html and 'Duration Distribution' in html and 'id="speedChart"' not in html
    assert 'id="records-ride"' in html and 'rides only' in html                        # the ride records stay, saying they count rides
    assert page_data(html, 'analyticsData')['distMode'] is False

    html = client.get('/data?skip=Ride&skip=Swim').get_data(as_text=True)
    assert 'Monthly Distance (mi)' in html and 'Avg Pace Per Activity (/mi' in html and 'id="records-ride"' not in html
    assert json.dumps('0–2 mi') in html                                            # buckets that fit walks and runs, not 0–5 mi rides
    assert 'Weather &amp; Performance' not in html

    html = client.get('/data?sport=Swim').get_data(as_text=True)
    assert 'Avg Pace Per Activity (/100 m' in html and json.dumps('500 m–1 km') in html

    html = client.get('/data?skip=Run&skip=Walk&skip=Swim').get_data(as_text=True)
    assert 'Avg Speed Per Activity (mph)' in html and 'rides only' not in html


def test_the_phone_weekly_bars_stay_rides_only(client):
    with client.application.app_context():
        from routes.dashboard import _weekly_data
        assert _weekly_data(1)[-1]['dist_m'] == 40000


def test_the_commute_filter_on_the_dashboard_and_the_data_page(client):
    assert 'aria-label="Commutes"' not in client.get('/dashboard').get_data(as_text=True)      # offered once there's a commute
    with client.application.app_context():
        db = database.get_db()
        db.execute("UPDATE Activity SET commute = CASE id WHEN 'r1' THEN 1 WHEN 'walk1' THEN 0 END")
        db.commit()
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'aria-label="Commutes"' in html and re.search(r'<option value="only"\s*>Commutes', html)
    html = client.get('/dashboard?commute=only').get_data(as_text=True)
    assert '/activities/r1' in html and '/activities/run1' not in html and '<option value="only" selected>' in html
    assert 'commute=only' in html                                                  # the links keep it
    hrefs = re.findall(r'<a class="sport-only[^"]*" href="([^"]+)"', html)
    assert hrefs and all('commute=only' in h for h in hrefs)                       # so do "only rides" and the rest
    html = client.get('/dashboard?commute=no').get_data(as_text=True)
    assert '/activities/r1' not in html and all(f'/activities/{a}' in html for a in ('run1', 'walk1', 'swim1'))   # unticked and never said alike
    html = client.get('/dashboard?commute=no&skip=Swim&skip=Ride').get_data(as_text=True)
    assert 'Total Distance' in html and '9.3 mi' in html                           # with the sport filter: the run and the walk
    html = client.get('/dashboard/history?commute=only&from=2000-01-01').get_data(as_text=True)
    assert '/activities/r1' in html and '/activities/run1' not in html
    html = client.get('/data?commute=only').get_data(as_text=True)
    assert 'Avg Speed Per Activity (mph)' in html and '<option value="only" selected>' in html      # only the ride is left
    html = client.get('/dashboard?commute=bogus').get_data(as_text=True)          # anything else: no filter
    assert '/activities/r1' in html and '/activities/run1' in html and '<option value="" selected>Every activity' in html


def test_the_commute_filter_needs_no_second_sport(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("DELETE FROM Activity WHERE id != 'r1'")
        db.execute("UPDATE Activity SET commute=1")
        db.commit()
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'aria-label="Commutes"' in html and 'data-sport value=' not in html


def test_only_a_timed_sport_shows_its_time_not_a_distance(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, calories) "
                   "VALUES ('yoga1', 'Flow', 1, 'Yoga', ?, 0, 2700, 150)", [f'{date.today().isoformat()}T07:00:00'])
        db.commit()
    html = client.get('/dashboard?skip=Ride&skip=Run&skip=Walk&skip=Swim').get_data(as_text=True)
    assert '/activities/yoga1' in html and 'Total Distance' not in html and 'Total Time' in html
    assert _dash(html, 'rateStyle') is None and 'data-metric="distance"' not in html
    assert client.get('/data?skip=Ride&skip=Run&skip=Walk&skip=Swim').status_code == 200
