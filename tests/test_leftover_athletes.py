"""Leftovers: athletes who live here but aren't the owner, from the mode with several athletes (gone since step 3). Nothing of theirs was
deleted, but no page or list shows them: only their own page and the notice on the owner's profile, which offers Move to their own Headwind
and Delete here for each. A friend's athlete still shows wherever it did.

The sweep GETs every page in app.url_map that takes no arguments, so a page added later is covered too, plus the main ones with ?rider= and
?who=, and checks that none of the leftover's names is on it. Full app, throwaway DB."""
import json
import logging
import os
import re

import pytest

import app as app_module
import config
import database
from services import credentials, duplicates, jobs, logs, strava_export, whose
from services import streams as stream_store

OWNER, LEFT, FRIEND = 1, 2, 3
# Names only the leftover has: the athlete, their activities, bike, saved route, food and goal-free gear. None is a word a page uses.
MARKERS = ('Zebedee', 'Quokka', 'Narwhal', 'Axolotl', 'Wombat')
DAY = '2026-10-01'


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def _streams(lat0):
    return json.dumps({'latlng': {'data': [[lat0 + i * 0.0001, -0.12] for i in range(60)]},
                       'time': {'data': list(range(0, 600, 10))}})


def _seed(db, db_path, leftover=True, friend=True):
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
    acts = [('own1', OWNER, 'Morning Loop', 'Ride', '08:00')]
    if leftover:
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Zebedee Leftover', 0)")
        acts += [('left1', LEFT, 'Quokka Crossing', 'Ride', '09:00'), ('left2', LEFT, 'Quokka Jog', 'Run', '17:00')]
    if friend:
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (3, 'Kim Kestrel', 0)")
        db.execute("INSERT INTO Friend (id, name, url, riderId) VALUES (1, 'Kim Kestrel', 'http://friend.invalid', 3)")
        acts += [('friend1', FRIEND, 'Kestrel Climb', 'Ride', '10:00')]
    db.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM) VALUES (1, 'Mill Hill', 51.5, -0.12, 51.505, -0.12, 550)")
    for i, (aid, rid, name, sport, at) in enumerate(acts):
        db.execute("INSERT INTO Activity (id, name, sportType, type, riderId, startDateLocal, startDate, distance, movingTime, elapsedTime, "
                   "totalElevationGain, rawData) VALUES (?, ?, ?, ?, ?, ?, ?, 20000, 3600, 3700, 120, '{}')",
                   [aid, name, sport, sport, rid, f'{DAY}T{at}:00', f'{DAY}T{at}:00Z'])
        stream_store.save(db, aid, _streams(51.5))
        db.execute('INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, isPR) VALUES (1, ?, ?, ?, 5, 1)',
                   [aid, DAY, 100 + i])
    db.execute("INSERT INTO Bike (riderId, name) VALUES (1, 'Alex Road Bike')")
    if leftover:
        bike = db.execute("INSERT INTO Bike (riderId, name) VALUES (2, 'Narwhal Gravel')").lastrowid
        db.execute('UPDATE Activity SET bikeId=? WHERE id=?', [bike, 'left1'])
        db.execute("INSERT INTO PlannedRoute (name, waypoints, riderId) VALUES ('Axolotl Loop', '[]', 2)")
        db.execute("INSERT INTO CustomFood (riderId, name, calories) VALUES (2, 'Wombat Stew', 300)")
        db.execute("INSERT INTO WeightLog (riderId, logDate, weightKg) VALUES (2, ?, 71)", [DAY])
        db.execute("INSERT INTO Goal (riderId, metric, period, sport, target) VALUES (2, 'distance', 'week', 'Ride', 100)")
        # the AI coach's analysis of one of their activities, and one of theirs in Recently deleted
        db.execute("UPDATE Activity SET aiKudos='A steady Quokka ride' WHERE id='left1'")
        duplicates.ensure_schema(db)
        db.execute("INSERT INTO ActivityDuplicate (id, primaryId, riderId, status, rowJson, parkedAt) VALUES ('left_bin', 'left_bin', 2, 'deleted', "
                   "?, datetime('now'))", [json.dumps({'name': 'Quokka Binned', 'sportType': 'Ride', 'startDateLocal': f'{DAY}T07:00:00'})])
        # a kept Strava export, with advice to import it again
        os.makedirs(os.path.dirname(strava_export.path_for(db_path, LEFT)), exist_ok=True)
        with open(strava_export.path_for(db_path, LEFT), 'wb') as fh:
            fh.write(b'PK\x05\x06' + b'\0' * 18)
        db.execute("INSERT INTO StravaExport (riderId, keptAt, sizeBytes, activities, readAt, readerVersion) VALUES (2, datetime('now'), 22, 2, "
                   "datetime('now'), 'x')")
        db.execute("INSERT INTO StravaExportRead (riderId, advised, dismissed, readAt) VALUES (2, ?, -2, datetime('now'))",
                   [strava_export.FROM_ORIGINAL])
        # feed codes from when one could share the leftover: one shared the owner too, one only the leftover (paused by step 28)
        db.execute("INSERT INTO FeedToken (id, name, tokenHash) VALUES (1, 'Code for both', 'h1')")
        db.execute("INSERT INTO FeedToken (id, name, tokenHash, paused) VALUES (2, 'Code for them', 'h2', 1)")
        db.executemany('INSERT INTO FeedTokenRider (tokenId, riderId) VALUES (?, ?)', [(1, OWNER), (1, LEFT), (2, LEFT)])
    db.commit()


def _client(tmp_path, monkeypatch, **seed):
    path = str(tmp_path / 't.db')
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'avatars'))
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        _seed(database.get_db(), path, **seed)
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


@pytest.fixture
def client(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    yield c
    logs.setup()


@pytest.fixture
def plain(tmp_path, monkeypatch):
    """No leftover: an owner and a friend, as every Headwind but an upgraded one is."""
    c = _client(tmp_path, monkeypatch, leftover=False)
    yield c
    logs.setup()


def _text(r):
    return r.get_data(as_text=True)


def _notice(html):
    """The Profile page's notice (id="leftovers"), or ''."""
    m = re.search(r'<div[^>]*id="leftovers".*?<!-- /leftovers -->', html, re.S)
    return m.group(0) if m else ''


def _leaks(html):
    return [m for m in MARKERS if m in html]


# ── The sweep ────────────────────────────────────────────────────────────

SKIP = {
    '/logout',                  # ends the session the rest of the sweep needs
}
# The main pages again, with ?rider= and ?who= naming the leftover, a friend, or everyone
WITH_ARGS = [f'{p}?{q}' for p in ('/dashboard', '/activities', '/heatmap', '/heatmap/data', '/segments', '/goals', '/challenges', '/records',
                                   '/calendar', '/fitness', '/stats', '/gear', '/routes', '/import', '/food', '/weight')
             for q in (f'rider={LEFT}', 'rider=friends', f'who={LEFT}', 'who=all')]
# Pages with an id that show other athletes: the owner's activity (seg_rivals, co_riders), the segment's leaderboard, the friend's activity
WITH_IDS = ['/activities/own1', '/segments/1', '/activities/friend1', f'/athletes/{FRIEND}', '/api/v1/riders']


def _no_arg_pages(app):
    out = []
    for rule in app.url_map.iter_rules():
        if 'GET' in rule.methods and not rule.arguments and rule.endpoint != 'static' and rule.rule not in SKIP:
            out.append(rule.rule)
    return sorted(set(out))


@pytest.mark.guard
def test_the_leftover_is_on_no_page_but_their_own_and_the_notice(client, monkeypatch):
    # /settings/version-check asks GitHub, which refuses a busy CI runner (403, rate limit): one old release, without asking
    monkeypatch.setattr('services.update_check._json', lambda get, url, **params: [{'tag_name': 'v0.1.0-beta', 'html_url': url}])
    pages = _no_arg_pages(client.application) + WITH_ARGS + WITH_IDS
    assert len(pages) > 150, 'the URL map was read'
    leaks, broken = {}, []
    for url in pages:
        r = client.get(url)
        if r.status_code >= 500:
            broken.append((url, r.status_code))
            continue
        html = _text(r) if r.mimetype.startswith(('text/', 'application/json', 'application/javascript')) else ''
        found = _leaks(html)
        if found:
            leaks[url] = found
    assert not broken, '\n'.join(map(str, broken))
    assert not leaks, '\n'.join(f'{u}: {m}' for u, m in leaks.items())

    own = _text(client.get(f'/athletes/{OWNER}'))
    notice = _notice(own)
    assert 'Zebedee Leftover' in notice
    assert not _leaks(own.replace(notice, '')), 'only the notice names them on the profile'
    assert 'Zebedee Leftover' in _text(client.get(f'/athletes/{LEFT}'))


def test_a_leftovers_activity_opens_nowhere(client):
    """Like an id that isn't there: its page, its data and its map are the owner's pages, and the leftover is on none of them."""
    with client.application.app_context():
        db = database.get_db()
        bike = db.execute("SELECT id FROM Bike WHERE name='Narwhal Gravel'").fetchone()[0]
        route = db.execute("SELECT id FROM PlannedRoute WHERE name='Axolotl Loop'").fetchone()[0]
    for url in ('/activities/left1', '/activities/left1/gpx', '/activities/left1/matched', '/activities/left1/kudos/status',
                '/api/v1/activities/left1', f'/gear/bike/{bike}', f'/routes/{route}', f'/planner/routes/{route}'):
        r = client.get(url)
        assert r.status_code == 404, (url, r.status_code)
    assert client.get('/activities/own1').status_code == 200
    assert client.get('/activities/friend1').status_code == 200


# ── Friends' athletes still show ─────────────────────────────────────────

def test_a_friends_athlete_still_shows_where_it_did(client):
    assert 'Kestrel Climb' in _text(client.get('/activities?rider=friends'))
    assert 'Kestrel Climb' in _text(client.get(f'/activities?rider={FRIEND}'))
    assert 'Kestrel Climb' in _text(client.get('/dashboard?rider=friends'))
    assert 'Kim Kestrel' in _text(client.get('/dashboard'))             # the dashboard's athlete picker
    assert 'Kim Kestrel' in _text(client.get('/segments/1'))           # on the leaderboard
    assert 'Kim Kestrel' in _text(client.get('/activities/own1'))      # rode the segment the same day (the segment table)
    assert 'Kim Kestrel' in _text(client.get('/heatmap'))              # the Whose filter
    d = client.get('/heatmap/data?who=all').get_json()
    assert sorted(set(d['riders'])) == [OWNER, FRIEND]
    assert client.get(f'/heatmap/data?who={FRIEND}').get_json()['riders'] == [FRIEND]
    assert client.get(f'/heatmap/data?who={LEFT}').get_json()['count'] == 0


# ── The notice ───────────────────────────────────────────────────────────

def test_the_notice_lists_exactly_the_leftovers(client):
    with client.application.app_context():
        assert whose.leftovers(database.get_db()) == [{'id': LEFT, 'name': 'Zebedee Leftover', 'activities': 2}]
    notice = _notice(_text(client.get(f'/athletes/{OWNER}')))
    assert 'Zebedee Leftover' in notice and '2 activities' in notice
    assert 'Alex' not in notice and 'Kim' not in notice
    assert f'/athletes/{LEFT}/move' in notice and f'/athletes/{LEFT}/delete' in notice
    assert 'one person' in notice.lower() and 'friend' in notice.lower()
    # the notice is the owner's: not on a friend's page, nor the leftover's own (which has its own note and buttons)
    assert not _notice(_text(client.get(f'/athletes/{FRIEND}')))
    assert not _notice(_text(client.get(f'/athletes/{LEFT}')))


def test_move_from_the_notice_comes_back_to_the_profile(client):
    r = client.post(f'/athletes/{LEFT}/move', data={'back': 'profile'})
    assert r.status_code == 302 and r.headers['Location'] == f'/athletes/{OWNER}#leftover-{LEFT}'
    jobs.run_queued(client.application)
    notice = _notice(_text(client.get(f'/athletes/{OWNER}')))
    assert 'The zip is ready' in notice and '/athletes/move/download/headwind-zebedee-leftover-' in notice
    assert 'The zip is ready' in _text(client.get(f'/athletes/{LEFT}'))           # their own page knows it too
    # a back= that isn't the profile is ignored: never a redirect to an address from the form
    r = client.post(f'/athletes/{LEFT}/move/delete', data={'back': 'https://elsewhere.invalid/'})
    assert r.headers['Location'].startswith('/athletes/')


def test_delete_from_the_notice_comes_back_to_the_profile_and_the_notice_goes(client):
    r = client.post(f'/athletes/{LEFT}/delete', follow_redirects=True)
    assert r.status_code == 200 and r.request.path == f'/athletes/{OWNER}'
    assert not _notice(_text(r))
    with client.application.app_context():
        assert whose.leftovers(database.get_db()) == []
    assert '#leftovers' not in _text(client.get('/dashboard'))


# ── Making sure it's seen ────────────────────────────────────────────────

def test_the_dashboard_points_at_the_notice(client):
    html = _text(client.get('/dashboard'))
    assert f'/athletes/{OWNER}#leftovers' in html and '1 other athlete still here' in html
    assert 'Zebedee' not in html                                       # it says how many, not who


def test_start_up_warns_in_the_log(client, caplog):
    with caplog.at_level(logging.WARNING):
        with client.application.app_context():
            app_module.warn_leftovers()
    msgs = [r.getMessage() for r in caplog.records if 'athlete' in r.getMessage()]
    assert msgs and '1 athlete' in msgs[0] and 'Profile' in msgs[0]


def test_with_no_leftover_there_is_no_notice_no_warning_and_no_pointer(plain, caplog):
    assert not _notice(_text(plain.get(f'/athletes/{OWNER}')))
    assert '#leftovers' not in _text(plain.get('/dashboard'))
    with caplog.at_level(logging.WARNING):
        with plain.application.app_context():
            app_module.warn_leftovers()
    assert not [r for r in caplog.records if 'leftover' in r.getMessage().lower() or 'own Headwind' in r.getMessage()]
    assert 'Kestrel Climb' in _text(plain.get('/activities?rider=friends'))
