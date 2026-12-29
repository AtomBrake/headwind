"""The people on an instance are athletes, not riders, everywhere someone reads it: the pages moved from /riders to /athletes, and the old
addresses still land (a bookmark, or a form on a page left open: 308 keeps a POST a POST). The code and the database keep "rider".

One person per Headwind: /athletes is your profile, and the mode with several athletes is gone, its old settings (HEADWIND_MULTI_ATHLETE,
HEADWIND_MULTI_RIDER) changing nothing. An instance that had several keeps them as leftovers: each one's page still opens, with Move to their
own Headwind and Delete Athlete, and ?rider= never shows one. Full app, throwaway DB."""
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
    for name in ('LOG_DIR',):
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


OLD_SETTINGS = [{}, {'HEADWIND_MULTI_ATHLETE': '1'}, {'HEADWIND_MULTI_RIDER': '1'}]


@pytest.fixture
def leftover(client):
    """Lee (2): a second athlete who lives here, as an instance that had the mode upgrades with; and Sam (3), a friend's athlete. Each has
    one activity, named after them."""
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Lee', 0), (3, 'Sam', 0)")
        db.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 3)")
        db.executemany("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime) "
                       "VALUES (?, ?, ?, 'Ride', '2026-11-20 08:00:00', 20000, 3600)",
                       [('a1', 'Alex commute', 1), ('l1', 'Lee leftover ride', 2), ('s1', 'Sam friend ride', 3)])
        db.commit()
    return 2


@pytest.mark.parametrize('env', OLD_SETTINGS)
def test_the_old_settings_change_nothing(client, leftover, monkeypatch, env):
    """Two local athletes, and either old setting, or none: still one person's Headwind."""
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert client.get('/athletes').headers['Location'] == '/athletes/1'
    page = client.get('/athletes/1').get_data(as_text=True)
    # the menu says Profile, with a badge for the leftover; the leftover is in the profile's notice (tests/test_leftover_athletes.py) and
    # nowhere else on it
    assert re.search(r'</svg>\s*Profile\s*<span class="nav-badge"[^>]*>1</span>\s*</a>', page) and 'Athletes' not in re.sub(r'<[^>]*>', ' ', page)
    notice = re.search(r'<div[^>]*id="leftovers".*?<!-- /leftovers -->', page, re.S).group(0)
    assert 'Lee' in notice and 'Move to their own Headwind' in notice
    page = page.replace(notice, '')
    assert 'Add Athlete' not in page and 'Move to their own Headwind' not in page and 'Lee' not in page
    from services import diagnostics
    assert not any('MULTI' in v for v in diagnostics._ENV_VALUES)


@pytest.mark.parametrize('env', OLD_SETTINGS)
def test_the_setup_wizard_makes_one_athlete(tmp_path, monkeypatch, env):
    """Even sent two names, as its form for several athletes did: the first is the owner, and there is no second."""
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'new.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    page = c.get('/setup').get_data(as_text=True)
    assert 'One person per Headwind' in page and 'Add another athlete' not in page and 'extraRiders' not in page
    assert c.post('/setup', data={'riders[]': ['Alex', 'Sneaky Second'], 'newPassword': 'my-own-password',
                                   'confirmPassword': 'my-own-password'}).headers['Location'] == '/setup?step=2'
    with app.app_context():
        assert [tuple(r) for r in database.get_db().execute('SELECT name, isDefault FROM Rider')] == [('Alex', 1)]
    logs.setup()


def test_adding_an_athlete_is_gone(client, monkeypatch):
    monkeypatch.setenv('HEADWIND_MULTI_ATHLETE', '1')
    assert client.post('/athletes/create', data={'name': 'Kim'}).status_code == 404
    assert client.post('/riders/create', data={'name': 'Kim'}).headers['Location'] == '/athletes/create'     # and then the 404 above
    with client.application.app_context():
        assert database.get_db().execute('SELECT COUNT(*) FROM Rider').fetchone()[0] == 1


@pytest.mark.parametrize('env', OLD_SETTINGS)
def test_a_leftovers_page_opens_with_move_and_delete(client, leftover, monkeypatch, env):
    """Until step 4's notice, their own page is the way to move a leftover out or delete them: those two, and nothing that acts as them."""
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    r = client.get(f'/athletes/{leftover}')
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert f'action="/athletes/{leftover}/delete"' in page and 'Delete Athlete' in page
    assert f'action="/athletes/{leftover}/move"' in page and 'Make the zip' in page
    assert 'Lee leftover ride' in page and 'Alex commute' not in page
    assert 'Default bike for new rides' not in page and 'data-pick-toggle' not in page and 'id="bulkBar"' not in page
    assert 'All activities' not in page and 'Add Athlete' not in page

    own = client.get('/athletes/1').get_data(as_text=True)          # the owner's has neither button, and keeps what is theirs
    assert '/athletes/1/delete' not in own and '/athletes/1/move' not in own
    assert 'Default bike for new rides' in own and 'data-pick-toggle' in own

    friend = client.get('/athletes/3').get_data(as_text=True)       # nor a friend's: theirs is removed on Friends
    assert '/athletes/3/delete' not in friend and '/athletes/3/move' not in friend

    assert client.post(f'/athletes/{leftover}/delete').headers['Location'] == '/athletes'
    with client.application.app_context():
        assert not database.get_db().execute('SELECT 1 FROM Rider WHERE id=?', [leftover]).fetchone()


@pytest.mark.parametrize('url', ['/dashboard?rider={}', '/activities?rider={}', '/workouts?rider={}'])
def test_rider_is_refused_for_a_leftover_and_kept_for_a_friend(client, leftover, url):
    """Wherever ?rider= takes a friend's athlete, a leftover's id gets your own instead."""
    if url.startswith('/workouts'):                                  # gone into Activities: the rider it keeps
        assert 'rider=' not in client.get(url.format(leftover)).headers['Location']
        assert 'rider=3' in client.get(url.format(3)).headers['Location']
        return
    page = client.get(url.format(leftover)).get_data(as_text=True)
    assert 'Lee leftover ride' not in page and 'Alex commute' in page
    page = client.get(url.format(3)).get_data(as_text=True)
    assert 'Sam friend ride' in page and 'Alex commute' not in page


def test_forms_and_the_phone_api_refuse_a_leftover(client, leftover):
    """The goals' and challenges' forms, the data and challenges pages (dashboard._riders) and the phone's API: a friend's id is taken, a
    leftover's is not."""
    from routes import api_v1, challenges, goals
    from routes.dashboard import _riders
    app = client.application
    for form in (goals._rider_id, challenges._rider_id):
        for want, got in ((str(leftover), 1), ('3', 3)):
            with app.test_request_context('/', method='POST', data={'rider': want}):
                assert form() == got, (form, want)
    for want, got in ((str(leftover), 1), ('3', 3)):
        with app.test_request_context(f'/data?rider={want}'):
            assert _riders({'rider': want})[2] == got
    with app.test_request_context('/api/v1/activities'):
        me = {'id': 1, 'name': 'Alex'}
        assert api_v1._listed_riders(me, str(leftover)) is None
        assert api_v1._listed_riders(me, '3') == {3: 'Sam'}
        assert set(api_v1._listed_riders(me, 'all')) == {1, 3}


def _add(client, rows):
    with client.application.app_context():
        db = database.get_db()
        db.executemany("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, totalElevationGain) "
                       "VALUES (?, ?, 1, ?, ?, ?, 3600, ?)", rows)
        db.commit()


def test_an_athlete_is_counted_by_every_activity_not_only_the_rides(client, monkeypatch):
    """A run and a paddle count on the profile like a ride does, and show in its recent list. The ride-count badges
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
