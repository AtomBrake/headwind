"""A click on a day of the Data page's activity heatmap (routes/data.day): that day's activities, the athlete's own and only the sports the page
shows, each with a line in the athlete's units. Full app, throwaway DB."""
import pytest

import app as app_module
import config
import database
from services import credentials


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)       # no MQTT / Garmin / friend background loops
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Sam', 0)")
        for aid, rider, sport, when, dist, secs, elev in (
                ('ride1', 1, 'Ride', '2026-06-06T07:00:00', 40000, 5400, 300),
                ('yoga1', 1, 'Yoga', '2026-06-06T18:30:00', 0, 2700, 0),
                ('run1', 1, 'Run', '2026-06-06T12:15:00', 10000, 3000, 50),
                ('sup1', 1, 'StandUpPaddling', '2026-06-07T10:00:00', 5000, 4000, 40),
                ('other', 1, 'Ride', '2026-06-07T07:00:00', 20000, 3600, 100),
                ('sams', 2, 'Ride', '2026-06-06T09:00:00', 30000, 4000, 200)):
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, totalElevationGain) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [aid, aid.title(), rider, sport, when, dist, secs, elev])
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_a_days_activities_in_the_order_they_started(client):
    d = client.get('/data/day?date=2026-06-06').get_json()
    assert d['date'] == '2026-06-06'
    assert [a['id'] for a in d['activities']] == ['ride1', 'run1', 'yoga1']      # not Sam's, nor the next day's
    ride, run, yoga = d['activities']
    assert ride['name'] == 'Ride1' and ride['sub'] == 'Ride · 07:00 · 24.9 mi · 1h 30m · 984 ft up'
    assert run['sub'] == 'Run · 12:15 · 6.2 mi · 50 min · 164 ft up'
    assert yoga['sub'] == 'Yoga · 18:30 · 45 min'                                  # timed only: no distance


def test_no_climbing_on_the_water(client):
    sup = next(a for a in client.get('/data/day?date=2026-06-07').get_json()['activities'] if a['id'] == 'sup1')
    assert 'up' not in sup['sub'].split(' · ')[-1]


def test_the_pages_sport_filter_applies(client):
    assert [a['id'] for a in client.get('/data/day?date=2026-06-06&skip=Ride&skip=Yoga').get_json()['activities']] == ['run1']
    assert [a['id'] for a in client.get('/data/day?date=2026-06-06&sport=Ride').get_json()['activities']] == ['ride1']


def test_an_athlete_who_may_not_be_shown_gives_your_own_day(client):
    # Sam lives here but isn't a friend's rider (services/whose.viewable): the page shows your own, and so does the box
    assert [a['id'] for a in client.get('/data/day?date=2026-06-06&rider=2').get_json()['activities']] == ['ride1', 'run1', 'yoga1']


def test_a_bad_date(client):
    assert client.get('/data/day?date=June').status_code == 400
    assert client.get('/data/day').status_code == 400


def test_the_page_loads_with_the_heatmap(client):
    html = client.get('/data').get_data(as_text=True)
    assert 'id="calendar"' in html and 'id="heatmapContainer"' in html
