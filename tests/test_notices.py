"""The notices bar (services/notices.py, docs/NOTICES-PLAN.md): one line on every page from the frame's one statement, the full list on the
dashboard, Not now, the order, the page a notice is left out on, and a source that fails. Full app, throwaway DB."""
import re

import pytest

import database
from services import checks, dem_tiles, features, notices, streams, tasks, tracks, update_check
from services.checks import merged_gear
from tests.test_request_cost import FRAME, app, client, statements  # noqa: F401  (fixtures)


def _add(app, n, kind='uplift', prefix='u', version=1):
    with app.app_context():
        db = database.get_db()
        for i in range(n):
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal) VALUES (?, 'x', 1, 'Ride', '2026-05-01T08:00:00')", [f'{prefix}{i}'])
            db.execute("INSERT INTO ActivityCheck (activityId, kind, status, version) VALUES (?, ?, 'open', ?)", [f'{prefix}{i}', kind, version])
        db.commit()


def _sql(app, sql, args=()):
    with app.app_context():
        db = database.get_db()
        rows = [tuple(r) for r in db.execute(sql, args).fetchall()]
        db.commit()
        return rows


def _bar(client, url='/settings/'):
    """The keys on a page's bar, in order; [] with no bar."""
    html = client.get(url).get_data(as_text=True)
    m = re.search(r'<section class="notices notices-bar.*?</section>', html, re.S)
    return re.findall(r'data-key="([^"]+)"', m.group(0)) if m else []


def _list(client):
    """The dashboard's list: [(key, put away)]."""
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'notices-bar' not in html
    m = re.search(r'id="notices">(.*?)<div class="page-greeting"', html, re.S)
    parts = re.split(r'data-key="', m.group(1))[1:] if m else []
    return [(p.split('"')[0], 'Put away' in p) for p in parts]


def _not_now(client, key, left):
    return client.post('/notices/not-now', data={'key': key, 'left': left, 'next': '/settings/'})


def _dismissed(app):
    return dict(_sql(app, 'SELECT key, "count" FROM NoticeDismissed'))


def _sensor_out(app, n):
    """n activities from Garmin whose heart rate an older Headwind saved out of step."""
    with app.app_context():
        db = database.get_db()
        for i in range(n):
            db.execute("INSERT OR IGNORE INTO Activity (id, name, riderId, sportType, startDateLocal) VALUES (?, 'x', 1, 'Run', '2026-05-01T08:00:00')", [f'garmin_{i + 50}'])
            streams.save(db, f'garmin_{i + 50}', {'time': {'data': list(range(100))}, 'heartrate': {'data': [120] * 80}})
        tracks.fill(db)
        db.commit()


@pytest.fixture
def every(app, monkeypatch, tmp_path):  # noqa: F811
    """A notice of every kind there is."""
    from services import garmin, gear
    _add(app, 2)
    _people(app)
    monkeypatch.setattr(garmin, 'TOKEN_DIR', tmp_path)
    (tmp_path / garmin.TOKEN_FILE).write_text('{}', encoding='utf-8')
    _sql(app, "UPDATE Settings SET garminEmail='e', garminFailCount=5, garminGear=1, garminSyncMode='full' WHERE id=1")
    _sensor_out(app, 1)
    _sql(app, "INSERT INTO StravaBike (riderId, name) VALUES (1, 'Allez')")
    _sql(app, "INSERT INTO StravaExportRead (riderId, readAt, advised, dismissed) VALUES (1, '2026-01-01', -1, -1)")
    _sql(app, "INSERT INTO GarminGearItem (uuid, riderId, name, kind) VALUES ('a', 1, 'Tarmac', 'bike')")
    _sql(app, "INSERT INTO GarminGearUse (activityId, uuid, seenAt) VALUES ('garmin_1', 'a', 'x')")
    monkeypatch.setattr('version.__version__', '1.0.0-beta.5')
    _sql(app, "UPDATE Settings SET terrainSource='glo30' WHERE id=1")
    monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: 0)
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Kim', 0)")
        gear.add_part(db, gear.create_bike(db, 1, 'Road'), 'chain', installed_on='2026-01-01', replace_m=100_000, initial_meters=200_000)
        db.execute("INSERT INTO News (kind, title, body, page) VALUES ('goal', 'Goal reached', 'x', '/goals')")
        db.execute("UPDATE Friend SET sameAs=1 WHERE id=2")
        tasks.record(db, 'startup:test', 'A repair', 'did a thing')
        db.execute("INSERT INTO Job (kind, args, state, createdAt) VALUES ('update_repairs', '{\"update\": true}', 'queued', 'x')")
        update_check.save(db, {'running': '1.0.0-beta.5', 'channel': 'beta', 'latest': '1.0.0-beta.6', 'url': 'https://example.invalid/',
                               'newer': True, 'detail': None, 'error': None})


EVERY = ['updating', 'garmin_sync', 'terrain_room', 'link', 'suggestion', 'invitation', 'news', 'check:uplift', 'same_friend', 'gear', 'strava_gear', 'garmin_gear', 'garmin_again', 'leftover', 'import_again',
         'update', 'startup']
READ = ('ActivityCheck', 'NoticeDismissed', 'FROM News', 'ConnectRequest', 'ChallengeSuggestion', 'FROM Challenge ', 'GearDue', 'FROM Part', 'StravaBike', 'GarminGearItem',
        'FROM ActivityTrack')


def test_every_kind_in_order_from_the_frames_one_statement(client, every, statements):  # noqa: F811
    assert {k.partition(':')[0] for k in EVERY} == set(notices.SOURCES)
    client.get('/settings/')
    statements.clear()
    assert _bar(client) == EVERY
    assert len([s for s in statements if any(m in s for m in FRAME)]) == 1
    assert not [s for s in statements if any(t in s for t in READ) and 'AS startupUnseen' not in s]
    assert not [s for s in statements if s.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))]
    assert _list(client) == [(k, False) for k in EVERY]


def test_gear_that_is_due(client, app, statements):  # noqa: F811
    from services import gear, kit
    with app.app_context():
        db = database.get_db()
        bike = gear.create_bike(db, 1, 'R<b>x')
        part = gear.add_part(db, bike, 'chain', name='Chain', installed_on='2026-01-01', replace_m=100_000, initial_meters=200_000)
        db.commit()
    text = lambda url: ' '.join(re.sub(r'<[^>]+>', ' ', client.get(url).get_data(as_text=True)).split())      # noqa: E731
    assert _bar(client) == ['gear'] and 'Chain on R&lt;b&gt;x needs replacing. Open Gear' in text('/settings/')
    statements.clear()
    assert _bar(client) == ['gear']                                               # kept now: from the frame's one statement
    assert not [s for s in statements if ('GearDue' in s or 'FROM Part' in s) and 'AS startupUnseen' not in s]
    assert _bar(client, '/gear/') == [] and _list(client) == [('gear', False)]
    assert 'Gear needs attention' not in client.get('/dashboard').get_data(as_text=True)
    _not_now(client, 'gear', 1)
    assert _bar(client) == [] and _list(client) == [('gear', True)]
    with app.app_context():
        db = database.get_db()
        for i in range(4):
            kit.create(db, 1, f'Shoes {i}', start_meters=900_000, replace_m=700_000)
        db.commit()
    assert _bar(client) == ['gear']                                               # more than when it was put away
    assert '5 pieces of gear need attention. Shoes 0 (replace), Shoes 1 (replace), Shoes 2 (replace), Shoes 3 (replace) and 1 more.' in text('/dashboard')
    with app.app_context():
        features.save(database.get_db(), 1, ['maintenance'])
        database.get_db().commit()
    assert _bar(client) == [] and _list(client) == []
    with app.app_context():
        db = database.get_db()
        features.save(db, 1, [])
        db.execute('DELETE FROM Kit')
        gear.log_service(db, bike, 'replaced', part_id=part)
        db.commit()
    assert _bar(client) == [] and _dismissed(app) == {}


def _people(app):
    """Sam and Kim, friends, with a link request, a suggested change and an invitation of Sam's waiting on Tom."""
    for sql in ("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'https://sam.example', 't'), (2, 'Kim', 'https://kim.example', 't')",
                "INSERT INTO Challenge (id, uid, riderId, name, metric, sport, startDate, endDate, mine, joined, creatorName, viaFriendId) VALUES "
                "(1, 'a', 1, 'Mine', 'distance', 'all', '2026-01-01', '2099-01-01', 1, 1, NULL, NULL), "
                "(2, 'b', 1, 'S<b>x', 'distance', 'all', '2026-01-01', '2099-01-01', 0, 0, 'Sam', 1)",
                "INSERT INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId) VALUES ('r1', 'in', 1, 'Carol', 1)",
                "INSERT INTO ChallengeSuggestion (rid, kind, challengeId, friendId, was, now, status, createdAt) SELECT 's1', 'in', 1, 1, d, d, 'open', '2026-12-01' "
                """FROM (SELECT '{"name": "Mine", "metric": "distance", "sport": "all", "startDate": "2026-01-01", "endDate": "2099-01-01", "target": null, """
                """"segClass": null, "sports": null}' AS d)"""):
        _sql(app, sql)


def _text(client, url='/settings/'):
    return ' '.join(re.sub(r'<[^>]+>', ' ', client.get(url).get_data(as_text=True)).split())


def test_people_waiting(client, app, statements):  # noqa: F811
    _people(app)
    assert _bar(client) == ['link', 'suggestion', 'invitation']
    text = _text(client)
    assert 'Carol asks to link with you. From Mine. Answer' in text and ('Sam suggests a change to Mine. Nothing changes if you do not accept '
                                                                         'it. See it') in text
    assert 'Sam invites you to S&lt;b&gt;x. Answer' in text
    statements.clear()
    assert _bar(client) == ['link', 'suggestion', 'invitation']                    # from the frame's one statement
    assert not [s for s in statements if any(t in s for t in ('ConnectRequest', 'ChallengeSuggestion', 'FROM Challenge ')) and 'AS startupUnseen' not in s]
    assert _bar(client, '/challenges') == [] and _bar(client, '/friends') == ['suggestion', 'invitation']      # each on the page that answers it
    page = client.get('/dashboard').get_data(as_text=True)
    assert [k for k, _ in _list(client)] == ['link', 'suggestion', 'invitation'] and 'challenge invitation' not in page       # not said twice

    _not_now(client, 'link', 1)
    _not_now(client, 'invitation', 1)
    assert _bar(client) == ['suggestion']
    _sql(app, "INSERT INTO ConnectRequest (rid, kind, challengeId, name, viaFriendId) VALUES ('r2', 'in', 2, 'Dan', 1), ('r3', 'relay', 1, 'Eve', 1)")
    _sql(app, "INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, mine, joined, creatorName, viaFriendId, dismissed) VALUES "
              "('c', 1, 'Over', 'distance', 'all', '2026-01-01', '2026-01-31', 0, 0, 'Sam', 1, 0), ('d', 1, 'No thanks', 'distance', 'all', '2026-01-01', '2099-01-01', 0, 0, 'Sam', 1, 1)")
    assert _bar(client) == ['link', 'suggestion']                                  # one over and one turned down aren't waiting
    assert '2 people ask to link with you. The newest is Dan, from S&lt;b&gt;x.' in _text(client)
    _sql(app, "INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, mine, joined, creatorName, viaFriendId) VALUES "
              "('e', 1, 'No end', 'trail', 'all', NULL, NULL, 0, 0, 'Sam', 1)")
    assert _bar(client) == ['link', 'suggestion', 'invitation']
    assert '2 challenge invitations are waiting. No end, S&lt;b&gt;x. Answer' in _text(client)
    _sql(app, "UPDATE ConnectRequest SET status='linked'")
    _sql(app, "UPDATE ChallengeSuggestion SET status='declined'")
    _sql(app, 'UPDATE Challenge SET joined=1')
    assert _bar(client) == [] and _dismissed(app) == {}


def test_people_waiting_go_with_their_features(client, app):  # noqa: F811
    _people(app)
    for off, left in ((['friends'], ['suggestion', 'invitation']), (['challenges'], ['link']), (['friends', 'challenges'], [])):
        with app.app_context():
            features.save(database.get_db(), 1, off)
            database.get_db().commit()
        assert _bar(client) == left and [k for k, _ in _list(client)] == left


def test_gear_to_match(client, app, statements):  # noqa: F811
    from services import garmin_gear, strava_gear
    _sql(app, "INSERT INTO StravaBike (riderId, name, status) VALUES (1, 'Allez', 'new'), (1, 'Stumpy', 'matched'), (1, 'Hire', 'ignored'), (7, 'Theirs', 'new')")
    _sql(app, "INSERT INTO GarminGearItem (uuid, riderId, name, kind) VALUES ('a', 1, 'Tarmac', 'bike'), ('b', 1, 'Pegasus', 'shoes'), ('c', 1, 'Never used', 'bike')")
    _sql(app, "INSERT INTO GarminGearUse (activityId, uuid, seenAt) VALUES ('garmin_1', 'a', 'x'), ('garmin_2', 'a', 'x'), ('garmin_3', 'b', 'x')")
    assert _bar(client) == ['strava_gear']                                         # Garmin's gear isn't used until it's switched on
    _sql(app, 'UPDATE Settings SET garminGear=1 WHERE id=1')
    statements.clear()
    assert _bar(client) == ['strava_gear', 'garmin_gear']
    assert not [s for s in statements if ('StravaBike' in s or 'GarminGearItem' in s) and 'AS startupUnseen' not in s]
    text = _text(client)
    assert 'Select which of your bikes it is, and its rides get that bike. Match it' in text
    assert '2 pieces of gear from Garmin Connect to match.' in text
    with app.test_request_context():
        assert (strava_gear.pending(database.get_db(), 1), garmin_gear.pending(database.get_db(), 1)) == (1, 2)
    assert _bar(client, '/gear/') == [] and _bar(client, '/import/review') == ['garmin_gear']
    assert _bar(client, '/gear/strava') == ['garmin_gear'] and _bar(client, '/gear/garmin') == ['strava_gear']
    with app.app_context():
        features.save(database.get_db(), 1, ['gear'])
        database.get_db().commit()
    assert _bar(client) == [] and _list(client) == []


def test_the_strava_export_to_import_again(client, app, monkeypatch):  # noqa: F811
    from services import strava_export
    _sql(app, "INSERT INTO StravaExportRead (riderId, readAt, advised, dismissed) VALUES (1, '2026-01-01', -1, -1)")
    assert _bar(client) == ['import_again']
    assert 'Import your Strava export again to get more data.' in _text(client) and '#advice-1"' in client.get('/settings/').get_data(as_text=True)
    assert _bar(client, '/import') == []                                           # its card is there
    _not_now(client, 'import_again', len(strava_export.REIMPORT_ADVISED) + 1)      # what the button sends
    assert _bar(client) == [] and _list(client) == [('import_again', True)]
    monkeypatch.setattr(strava_export, 'REIMPORT_ADVISED', strava_export.REIMPORT_ADVISED + [('9.9', 'More from it')])
    assert _bar(client) == ['import_again']                                        # another release advises it, though the count is 1 still
    client.post('/import/strava-export/1/not-now')
    assert _bar(client) == [] and _list(client) == []                              # put off on the Import page: settled


def test_data_that_a_full_garmin_resync_corrects(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr('services.garmin.signed_in', lambda: True)
    _sensor_out(app, 3)
    assert _bar(client) == []                                                      # no Garmin
    _sql(app, "UPDATE Settings SET garminEmail='e', garminSyncMode='full' WHERE id=1")
    assert _bar(client) == ['garmin_again'] and '3 activities have data at the wrong time.' in _text(client)
    assert '/import/review#out-of-step"' in client.get('/settings/').get_data(as_text=True) and _bar(client, '/import/review') == []
    _not_now(client, 'garmin_again', 3)
    assert _bar(client) == [] and _list(client) == [('garmin_again', True)]
    client.post('/garmin/changes/check?whole=1')
    assert _list(client) == [] and _dismissed(app) == {'garmin_again': 3}          # being corrected now
    _sql(app, "UPDATE Job SET state='done'")
    _sql(app, 'DELETE FROM NoticeDismissed')
    assert _bar(client) == ['garmin_again']
    _sql(app, "UPDATE Settings SET garminSignInNeeded='2026-05-01' WHERE id=1")
    assert _bar(client) == []                                                      # it can't run until they sign in
    _sql(app, "UPDATE Settings SET garminSignInNeeded=NULL WHERE id=1")
    with app.app_context():
        db = database.get_db()
        for i in range(3):
            streams.save(db, f'garmin_{i + 50}', {'time': {'data': list(range(100))}, 'heartrate': {'data': [120] * 100}})
        tracks.fill(db)
    assert _bar(client) == [] and _list(client) == []


def test_nothing_waiting_is_no_bar_and_the_bar_never_refreshes(client, app, monkeypatch):  # noqa: F811
    assert _bar(client) == [] and _list(client) == []
    called = []
    monkeypatch.setattr(checks, 'refresh', lambda *a, **kw: called.append(a))
    _add(app, 1)
    assert _bar(client) == ['check:uplift'] and not called
    client.get('/dashboard')
    assert called


def test_the_dashboard_counts_what_its_refresh_found(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(checks, 'refresh', lambda db, rid=None, k=None: (
        db.execute("INSERT OR IGNORE INTO Activity (id, name, riderId, sportType, startDateLocal) VALUES ('s', 'x', 1, 'Ride', '2026-05-01T08:00:00')"),
        db.execute("INSERT OR IGNORE INTO ActivityCheck (activityId, kind, status, version) VALUES ('s', 'sport', 'open', 1)"), db.commit()))
    assert _list(client) == [('check:sport', False)]


def test_not_now_until_there_are_more(client, app):  # noqa: F811
    _add(app, 5)
    assert _not_now(client, 'check:uplift', 5).headers['Location'].endswith('/settings/')
    assert _bar(client) == [] and _list(client) == [('check:uplift', True)]
    _sql(app, "UPDATE ActivityCheck SET status='kept' WHERE activityId IN ('u0', 'u1')")
    assert _bar(client) == [] and _dismissed(app) == {'check:uplift': 3}        # the kept count falls with it
    _add(app, 1, prefix='new')
    assert _bar(client) == ['check:uplift']
    _not_now(client, 'check:uplift', 4)
    assert _bar(client) == []
    _sql(app, "UPDATE ActivityCheck SET status='kept'")
    assert _bar(client) == [] and _dismissed(app) == {}                          # none left: the row goes


def test_one_that_arrives_before_the_press_brings_it_back(client, app):  # noqa: F811
    _add(app, 3)
    _not_now(client, 'check:uplift', 2)                                           # the page it was pressed on said 2
    assert _bar(client) == ['check:uplift']
    _not_now(client, 'check:uplift', 999)                                         # never more than there are
    assert _dismissed(app) == {'check:uplift': 3}
    _not_now(client, 'check:nonsense', 1)
    _not_now(client, 'update', 1)
    assert _dismissed(app) == {'check:uplift': 3}


def test_a_check_being_worked_out_again_stays_put_away(client, app):  # noqa: F811
    """A new version of the uplift check marks every open row stale until it's looked at again (checks._stale_triggers)."""
    _add(app, 3)
    _not_now(client, 'check:uplift', 3)
    _sql(app, 'UPDATE ActivityCheck SET version=NULL')
    assert _bar(client) == [] and _list(client) == [] and _dismissed(app) == {'check:uplift': 3}
    _sql(app, 'UPDATE ActivityCheck SET version=2')
    assert _bar(client) == []


def test_a_page_never_waits_to_settle_what_was_put_away(client, app):  # noqa: F811
    _add(app, 2)
    _not_now(client, 'check:uplift', 2)
    _sql(app, "UPDATE ActivityCheck SET status='kept' WHERE activityId='u0'")
    with app.app_context():
        db = database.get_db()
        db.execute('BEGIN IMMEDIATE')                                            # an import writing
        assert client.get('/settings/').status_code == 200
        db.rollback()
    assert _dismissed(app) == {'check:uplift': 2}
    client.get('/settings/')
    assert _dismissed(app) == {'check:uplift': 1}


def test_a_broken_one_is_put_away_for_a_day(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notices, 'SOURCES', dict(notices.SOURCES))
    notices.source('sync', notices.BROKEN)(lambda facts: notices.notice('It stopped.', '/settings/status', 'See why', count=3))
    _add(app, 1)
    assert _bar(client) == ['sync', 'check:uplift'] and _bar(client, '/settings/status') == ['check:uplift']      # first, and not on its own page
    _not_now(client, 'sync', 1)
    assert _bar(client) == ['check:uplift'] and _dismissed(app)['sync'] == 1           # 3 failures or 1: a day
    _sql(app, "UPDATE NoticeDismissed SET at=datetime('now', '-25 hours') WHERE key='sync'")
    assert _bar(client) == ['sync', 'check:uplift']


def test_the_garmin_sync_failing(client, app, monkeypatch, tmp_path, statements):  # noqa: F811
    from services import garmin
    monkeypatch.setattr(garmin, 'TOKEN_DIR', tmp_path)
    fails = lambda n: _sql(app, "UPDATE Settings SET garminEmail='e', garminLastError='HTTP 503', garminFailCount=? WHERE id=1", [n])      # noqa: E731
    fails(9)
    assert _bar(client) == []                                                     # signed out: it isn't running
    (tmp_path / garmin.TOKEN_FILE).write_text('{}', encoding='utf-8')
    fails(notices.GARMIN_FAILS - 1)
    assert _bar(client) == []                                                     # a passing fault, as often as not
    fails(notices.GARMIN_FAILS)
    _add(app, 1)
    statements.clear()
    assert _bar(client) == ['garmin_sync', 'check:uplift'] and _bar(client, '/settings/status') == ['check:uplift']
    assert not [s for s in statements if 'garminFailCount' in s and 'SELECT *' not in s and 'AS startupUnseen' not in s]
    text = _text(client)
    assert 'Garmin sync has failed 3 times in a row.' in text and 'HTTP 503' not in text
    _not_now(client, 'garmin_sync', 1)
    fails(20)
    assert _bar(client) == ['check:uplift'] and _list(client) == [('garmin_sync', True), ('check:uplift', False)]       # a day, whatever the count
    _sql(app, "UPDATE NoticeDismissed SET at=datetime('now', '-25 hours') WHERE key='garmin_sync'")
    assert _bar(client) == ['garmin_sync', 'check:uplift']
    _sql(app, "UPDATE Settings SET garminSignInNeeded='2026-12-24T08:00:00+00:00' WHERE id=1")
    page = client.get('/friends').get_data(as_text=True)
    assert 'sign in again.' in page and 'href="/settings/garmin#garmin"' in page
    assert _bar(client, '/settings/garmin') == ['check:uplift']                  # its card is there
    _sql(app, 'UPDATE Settings SET garminSignInNeeded=NULL, garminFailCount=0, garminLastError=NULL WHERE id=1')
    assert _bar(client) == ['check:uplift'] and _dismissed(app) == {}              # one that worked: the next run of failures is news again


def test_no_room_for_another_terrain_square(client, app, monkeypatch):  # noqa: F811
    free = [0]
    monkeypatch.setattr(dem_tiles, 'room_needed', lambda: 4 << 30)
    monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: free[0])
    assert _bar(client) == []                               # Open-Meteo is the source, which needs no room
    _sql(app, "UPDATE Settings SET terrainSource='glo30' WHERE id=1")
    free[0] = (4 << 30) + dem_tiles.SQUARE_MAX - (7 << 20)
    assert _bar(client) == ['terrain_room'] and 'Make at least 7 MB more free' in _text(client)
    assert _bar(client, '/settings/maps') == []             # the card there says it
    assert 'not sufficient for one more square' in client.get('/settings/maps').get_data(as_text=True)
    _not_now(client, 'terrain_room', 1)
    assert _bar(client) == [] and _list(client) == [('terrain_room', True)]
    free[0] += 7 << 20
    assert _list(client) == [] and _dismissed(app) == {}


def test_a_source_that_fails_is_left_out(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notices, 'SOURCES', dict(notices.SOURCES))
    _add(app, 1)
    _not_now(client, 'check:uplift', 1)
    good = notices.SOURCES['check'].read
    notices.source('check', notices.TODO, sql=notices.SOURCES['check'].sql)(lambda facts: 1 / 0)
    assert client.get('/settings/').status_code == 200
    assert _dismissed(app) == {'check:uplift': 1}                                 # not taken for none left
    notices.source('check', notices.TODO, sql={'openChecks': 'SELECT x FROM NoSuchTable'})(good)
    html = client.get('/settings/').get_data(as_text=True)                         # the rest of the frame still reads
    assert 'notices-bar' not in html and 'data-theme="auto"' in html


def test_the_feature_switches(client, app, monkeypatch):  # noqa: F811
    _add(app, 1, kind=merged_gear.KIND)
    assert _bar(client) == ['check:merged_gear']
    _not_now(client, 'check:merged_gear', 1)
    with app.app_context():
        features.save(database.get_db(), 1, ['gear'])
        database.get_db().commit()
    assert _bar(client) == [] and _dismissed(app) == {'check:merged_gear': 1}
    monkeypatch.setattr(notices, 'SOURCES', dict(notices.SOURCES))
    notices.source('mine', notices.PERSON, feature='gear')(lambda facts: notices.notice('Hello.', '/gear', 'Open'))
    assert _bar(client) == []


def test_left_out_where_its_action_goes(client, every):  # noqa: F811
    assert 'check:uplift' not in _bar(client, '/activities?check=uplift&page=1')
    assert 'check:uplift' in _bar(client, '/activities') and 'check:uplift' in _bar(client, '/activities?check=climb')
    assert 'check:uplift' not in _bar(client, '/import/review')
    assert 'leftover' not in _bar(client, '/athletes/1')
    assert 'startup' not in _bar(client, '/settings/status')


def test_a_friends_dashboard_has_the_bar(client, app):  # noqa: F811
    _add(app, 1)
    _sql(app, "INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
    _sql(app, "INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
    for url in ('/dashboard?rider=2', '/dashboard?rider=friends'):
        assert _bar(client, url) == ['check:uplift'], url


def test_not_on_the_login_page_and_not_now_only_goes_to_this_server(client, app):  # noqa: F811
    _add(app, 1)
    assert client.post('/notices/not-now', data={'next': '//evil.test/'}).headers['Location'] == '/'
    assert client.post('/notices/not-now', data={'next': '/\\evil.test/'}).headers['Location'] == '/'
    assert 'notices-bar' not in app.test_client().get('/login').get_data(as_text=True)
    assert app.test_client().post('/notices/not-now', data={'key': 'check:uplift'}).headers['Location'].endswith('/login')
    assert _dismissed(app) == {}


def test_the_demo_has_no_update_or_repair_notice(client, every, monkeypatch):  # noqa: F811
    monkeypatch.setenv('HEADWIND_DEMO', '1')
    assert _bar(client) == [k for k in EVERY if k not in ('updating', 'terrain_room', 'update', 'startup')]


def test_the_database_step():
    assert (database._step_61, False) in database.STEPS
