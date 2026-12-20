"""The dashboard: its numbers drop as soon as a ride is deleted, and nearly everything on it links to what is behind it. Full app, throwaway DB."""
import re
from datetime import date, timedelta

import pytest

import app as app_module
import config
import database
from services import credentials
from tests.page_data import page_data


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)       # no MQTT / Garmin / friend background loops
    app = app_module.create_app()
    today = date.today()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        for aid, days_ago, dist in (('good', 1, 30000), ('huge', 2, 30_000_000), ('old', 400, 45_000_000)):
            db.execute("INSERT INTO Activity (id, name, riderId, startDateLocal, distance, movingTime, averageSpeed, totalElevationGain) "
                       "VALUES (?, ?, 1, ?, ?, 3600, ?, 100)", [aid, aid, (today - timedelta(days=days_ago)).isoformat() + 'T08:00:00', dist, dist / 3600])
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _page(client):
    html = client.get('/dashboard').get_data(as_text=True)
    d = page_data(html, 'dashboardData')
    weekly, speed = d['weekly'], d['yearSpeed']
    return html, weekly, speed


def test_deleting_a_ride_updates_every_dashboard_number_at_once(client, monkeypatch):
    pushed = []
    monkeypatch.setattr('services.mqtt.push_later', lambda *a, **kw: pushed.append(1))
    html, weekly, _ = _page(client)
    assert max(w['dist_m'] for w in weekly) > 18000 * 1609 and 'huge' in html

    assert client.post('/activities/huge/delete').status_code == 302
    html, weekly, speed = _page(client)
    assert max(w['dist_m'] for w in weekly) < 20 * 1609 and 'huge' not in html
    assert all(r['id'] != 'huge' for r in speed)
    assert pushed, 'the Home Assistant sensors are re-published after a web delete'

    client.post('/activities/old/delete')                    # a year old: in the lifetime totals, never in the 12-week bars
    html, _, _ = _page(client)
    assert '28,0' not in html and '18.6 mi' in html     # the total is only the one good ride now


def test_bars_link_to_their_week_and_speed_points_to_their_ride(client):
    _, weekly, speed = _page(client)
    today = date.today()                                # a new install counts the past 7 days (services/periods): the last bar ends today
    assert weekly[-1]['from'] == (today - timedelta(days=6)).isoformat() and weekly[-1]['to'] == today.isoformat()
    assert all((date.fromisoformat(b['from']) - date.fromisoformat(a['from'])).days == 7 for a, b in zip(weekly, weekly[1:]))
    assert {r['id'] for r in speed} >= {'good', 'huge'}


def test_calendar_weeks_from_sunday_give_sunday_to_saturday_bars(client):
    with client.application.app_context():
        from services import periods
        db = database.get_db()
        periods.save(db, 1, periods.CALENDAR, 6)
        db.commit()
    _, weekly, _ = _page(client)
    sunday = date.today() - timedelta(days=(date.today().weekday() + 1) % 7)
    assert weekly[-1]['from'] == sunday.isoformat() and weekly[-1]['to'] == (sunday + timedelta(days=6)).isoformat()
    assert date.fromisoformat(weekly[0]['from']).weekday() == 6 and len(weekly) == 12


def _listed(html):
    """The activities in the activity list (templates/_activity_list.html), not the dashboard's Recent Activities above it."""
    return set(re.findall(r'<div class="act-row" data-pick="([^"]+)"', html[html.index('id="ride-history"'):]))


def test_week_link_lists_exactly_that_week(client):
    _, weekly, _ = _page(client)
    w = weekly[-1]                                      # this week
    html = client.get(f"/dashboard?from={w['from']}&to={w['to']}").get_data(as_text=True)
    listed = _listed(html)
    monday = date.fromisoformat(w['from'])
    assert listed == {aid for aid, days_ago in (('good', 1), ('huge', 2)) if date.today() - timedelta(days=days_ago) >= monday}


def test_tiles_rows_and_history_are_real_links(client):
    html, _, _ = _page(client)
    assert 'class="metric-tile dash-link" href="#ride-history"' in html
    assert 'href="/data#climbing"' in html and 'href="/data#distance"' in html and 'href="/data#calories"' in html
    assert 'onclick="location.href=' not in html                          # every row is an <a>, so new-tab and keyboard work
    year = date.today().year
    assert f'from={year}-01-01&amp;to={year}-12-31#ride-history' in html     # the year heading's List link


def test_a_friends_riders_links_keep_the_rider(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        db.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        db.execute("INSERT INTO Activity (id, name, riderId, startDateLocal, distance, movingTime, averageSpeed) "
                   "VALUES ('sam1', 'sam1', 2, ?, 10000, 1800, 5.5)", [date.today().isoformat() + 'T07:00:00'])
        db.commit()
    html = client.get('/dashboard?rider=2').get_data(as_text=True)
    assert 'href="/data?rider=2#distance"' in html and page_data(html, 'dashboardData')['riderQuery'] == 'rider=2'
    assert '/dashboard?rider=2&amp;from=' in html


def test_blips_go_in_one_click_and_the_rest_stay_flagged(client):
    from services import sanity
    with client.application.app_context():
        db = database.get_db()
        for aid, dist, top in (('blip1', 45, 3), ('blip2', 130, 3), ('spiky', 30000, 61)):
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, averageSpeed, maxSpeed) "
                       "VALUES (?, 'Cycling', 'Ride', 1, '2023-08-04T10:00:00', ?, 600, 2, ?)", [aid, dist, top])
            sanity.flag(db, aid)
        db.commit()
    html, _, _ = _page(client)
    assert '3 activities look wrong' in html and 'Delete all 2 blips' in html       # on "looks wrong"'s line in To check
    assert client.post('/activities/flagged/delete-blips').status_code == 302
    with client.application.app_context():
        left = {f['id'] for f in sanity.flagged(database.get_db(), 1)}
    assert left == {'spiky'}


def test_a_run_whose_file_made_its_moving_time_seconds_takes_the_elapsed_time(client):
    from services import sanity
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime, averageSpeed) "
                   "VALUES ('gpx', 'Harbour run', 'Run', 1, '2011-02-09T13:01:58', 11780.0, 9, 4200, 1308.8889)")
        sanity.flag(db, 'gpx')
        db.commit()
    html, _, _ = _page(client)
    assert '1 activity looks wrong' in html and 'check=looks_wrong' in html
    page = client.get('/activities/gpx').get_data(as_text=True)
    assert 'Use the elapsed time (1:10:00)' in page and 'gives 9:34 /mi' in page
    url = '/activities/gpx/checks/looks_wrong/elapsed'
    assert client.post(url).headers['Location'].endswith('/activities/gpx#changesCard')
    page = client.get('/activities/gpx').get_data(as_text=True)
    assert 'looks wrong' not in page and 'Elapsed time: the file said 0:09' in page
    assert 'id="changesCard"' in page and 'Moving time 0:09 → 1:10:00' in page
    assert client.post(url).status_code == 409 and client.post('/activities/nope/checks/looks_wrong/elapsed').status_code == 409
    with client.application.app_context():
        from services import checks
        change = checks.history(database.get_db(), 'gpx')[0]
    assert client.post(f"/activities/gpx/changes/{change['id']}/undo").status_code == 302      # back to the file's: asked again
    page = client.get('/activities/gpx').get_data(as_text=True)
    assert 'This activity looks wrong' in page and 'Use the elapsed time (1:10:00)' in page and 'Elapsed time: the file said' not in page


def test_activity_type_review_page_lists_pending_changes(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO SportFix (activityId, riderId, name, startDateLocal, distance, oldSport, newSport, typeKey) "
                   "VALUES ('good', 1, 'Pool Swimming', '2021-07-19T08:00:00', 140, 'Ride', 'Swim', 'lap_swimming')")
        db.commit()
    html = client.get('/garmin/sports').get_data(as_text=True)
    assert 'Pool Swimming' in html and 'Garmin recorded <strong>lap swimming</strong>' in html and 'It leaves your rides' in html
    assert 'name="pick:good" value="later" data-change="countPicks()" checked' in html          # nothing happens unless picked
    client.post('/garmin/sports/apply', data={'pick:good': 'later'})
    with client.application.app_context():
        assert database.get_db().execute("SELECT status FROM SportFix WHERE activityId='good'").fetchone()[0] == 'pending'
    assert client.post('/garmin/sports/apply', data={'pick:good': 'change'}).status_code == 302
    with client.application.app_context():
        db = database.get_db()
        assert db.execute("SELECT 1 FROM Activity WHERE sportType='Swim'").fetchone()
        assert not db.execute("SELECT 1 FROM Ride WHERE id='good'").fetchone()


def test_activities_page_lists_every_sport_and_keeps_its_links(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, riderId, sportType, type, startDateLocal, distance, movingTime) "
                   "VALUES ('walk', 'Evening walk', 1, 'Walk', 'Walk', ?, 3000, 2400)", [(date.today() - timedelta(days=1)).isoformat() + 'T19:00:00'])
        db.commit()

    html = client.get('/activities').get_data(as_text=True)
    assert 'class="nav-item active"' in html and '4 activities' in html
    listed = _listed(html)
    assert {'walk', 'good'} <= listed                       # the newest month's rides and walk together (last month's on the 1st)
    assert 'action="/activities"' in html and 'tree-list-link" href="/activities?' in html

    html = client.get('/activities?skip=Walk&q=go').get_data(as_text=True)
    assert _listed(html) == {'good'}

    month = (date.today() - timedelta(days=1)).replace(day=1)        # the walk's month
    days = client.get(f"/dashboard/history?from={month}&to={date.today()}&list=/activities").get_data(as_text=True)
    assert 'href="/activities?from=' in days
    days = client.get(f"/dashboard/history?from={month}&list=https://evil.example").get_data(as_text=True)
    assert 'evil' not in days and 'href="/dashboard?from=' in days


def test_a_list_with_nothing_this_month_opens_on_the_newest_month(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("DELETE FROM Activity WHERE id IN ('good', 'huge')")     # only 'old', 400 days ago, as on a 1st with nothing recorded yet
        db.execute("INSERT INTO Activity (id, name, riderId, sportType, type, startDateLocal, distance, movingTime) "
                   "VALUES ('oldrun', 'Old run', 1, 'Run', 'Run', ?, 5000, 1500)", [(date.today() - timedelta(days=400)).isoformat() + 'T07:00:00'])
        db.commit()
    html = client.get('/activities').get_data(as_text=True)
    assert _listed(html) == {'old', 'oldrun'} and html.count('<details class="tree-year" open') == 1
    html = client.get('/activities?skip=Ride').get_data(as_text=True)
    assert 'data-pick="oldrun"' in html and html.count('<details class="tree-month" open') == 1


def test_an_activity_goes_back_to_the_list_with_its_filters(client):
    crumb = lambda: re.search(r'<span class="crumb"><a href="([^"]*)">(\w+)</a>', client.get('/activities/good').get_data(as_text=True)).groups()
    assert crumb() == ('/activities', 'Activities'), 'no list seen yet: the plain list'

    client.get('/activities?q=goo&skip=Run&typed=1|0|Ride')
    assert crumb() == ('/activities?q=goo&amp;skip=Run', 'Activities'), 'the filters kept, the one-off notice not'

    client.get('/activities?sport=Run')
    assert crumb() == ('/activities?sport=Run', 'Activities'), 'whichever list was looked at last'
