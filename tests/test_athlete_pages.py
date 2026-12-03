"""The people on an instance are athletes, not riders, everywhere someone reads it: the pages moved from /riders to /athletes, the old
addresses still land (a bookmark, or a form on a page left open: 308 keeps a POST a POST), and HEADWIND_MULTI_ATHLETE switches on the
multi-athlete mode as its old name HEADWIND_MULTI_RIDER still does. The code and the database keep "rider". Full app, throwaway DB."""
import re

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import credentials, logs


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        db.commit()
    for name in ('LOG_DIR', 'HEADWIND_MULTI_ATHLETE', 'HEADWIND_MULTI_RIDER'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    yield c
    logs.setup()


@pytest.mark.parametrize('old, new', [('/riders', '/athletes'), ('/riders/1', '/athletes/1'), ('/riders/1?x=2', '/athletes/1?x=2')])
def test_the_old_addresses_land_on_the_new_ones(client, old, new):
    r = client.get(old)
    assert r.status_code == 308 and r.headers['Location'] == new


def test_a_post_to_an_old_address_stays_a_post(client):
    r = client.post('/riders/1/edit', data={'name': 'Alex'})
    assert r.status_code == 308 and r.headers['Location'] == '/athletes/1/edit'


def _riders(page):
    """The word as someone reads it: not the code's names (data-rider-id, .rider-avatar, name="rider") nor the ride-count badge Regular Rider."""
    return re.findall(r'(?<![\w-])[Rr]iders?(?![\w-])', re.sub(r'<[^>]*>', ' ', page).replace('Regular Rider', ''))


def test_one_person_sees_a_profile_and_no_riders(client):
    assert client.get('/athletes').headers['Location'] == '/athletes/1'
    page = client.get('/athletes/1').get_data(as_text=True)
    assert 'Profile' in page and _riders(page) == []


@pytest.mark.parametrize('var', ['HEADWIND_MULTI_ATHLETE', 'HEADWIND_MULTI_RIDER'])
def test_either_name_turns_on_several_athletes(client, monkeypatch, var):
    monkeypatch.setenv(var, '1')
    r = client.get('/athletes')
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert '+ Add Athlete' in page and _riders(page) == []


def _add(client, rows):
    with client.application.app_context():
        db = database.get_db()
        db.executemany("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, totalElevationGain) "
                       "VALUES (?, ?, 1, ?, ?, ?, 3600, ?)", rows)
        db.commit()


def test_an_athlete_is_counted_by_every_activity_not_only_the_rides(client, monkeypatch):
    """A run and a paddle count on the Athletes list and the profile like a ride does, and show in its recent list. The ride-count badges
    still count rides; a paddle's GPS climb doesn't add to the climbing."""
    _add(client, [(1, 'Morning ride', 'Ride', '2026-11-01 08:00:00', 30000, 300),
                  (2, 'Park run', 'Run', '2026-11-02 08:00:00', 5000, 40),
                  (3, 'Harbour paddle', 'StandUpPaddling', '2026-11-03 08:00:00', 4000, 25)])
    from routes import riders
    seen, real = [], riders._compute_badges
    monkeypatch.setattr(riders, '_compute_badges', lambda rid, totals: seen.append(dict(totals)) or real(rid, totals))
    page = client.get('/athletes/1').get_data(as_text=True)
    text = re.sub(r'\s+', ' ', re.sub(r'<[^>]*>', ' ', page))
    assert '3 Activities' in text and 'Recent Activities' in text and 'Total Rides' not in text
    assert all(n in page for n in ('Morning ride', 'Park run', 'Harbour paddle'))
    assert '340 m' in text or '1,115 ft' in text            # the ride's 300 and the run's 40: not the paddle's 25

    assert seen == [{'rides': 1, 'dist': 30000, 'elev': 300}]              # the badges: the ride alone

    monkeypatch.setenv('HEADWIND_MULTI_ATHLETE', '1')
    assert '3 activities' in re.sub(r'\s+', ' ', client.get('/athletes').get_data(as_text=True))
