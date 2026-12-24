"""Move an athlete to a Headwind of their own (services/athlete_move.py): the zip holds that athlete alone, as the owner, without what is the
old Headwind's own (friends, phones, feed codes, Garmin, the import folder, secrets, addresses, the owner's figures); restored through the
setup wizard into an empty Headwind it gives the same totals; the live database and its files are not touched; the owner and a friend's
athlete are refused. Uses test_athlete_data's athletes, with a row in every table the map lists. Full app, throwaway databases."""
import hashlib
import io
import os
import sqlite3
import zipfile

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import athlete_data, athlete_move, credentials, jobs, logs, vault
from services.athlete_data import INSTANCE, OWNED
from tests.test_athlete_data import FRIEND, OWNER, SAM, _counts, _fill, _NoThread, client, fresh   # noqa: F401  (fixtures)

# OWNED tables the move empties though the rows are the athlete's (the module's docstring says why); ChallengeMember is a friend in one of
# their challenges, which goes with the friends
DROPPED = {'LiveShare', 'LivePoint', 'LiveReading', 'ContactSend', 'FeedTokenRider', 'ConnectRequest', 'ChallengeMember', 'ChallengeSuggestion',
           'ChallengeInvitation', 'SharedLink'}
MARKERS = ('alex-only-marker', 'sk-marker-0123456789')        # the owner's food, an API key: in no byte of the zip's database


def test_every_settings_column_is_kept_or_cleared_for_a_reason(fresh):
    cols = [r[1] for r in fresh.execute('PRAGMA table_info(Settings)')]
    undecided = [c for c in cols if c not in athlete_move.KEPT and not athlete_move._DONE.search(c) and not athlete_move.cleared_group(c)]
    assert not undecided, (f'{undecided}: say in services/athlete_move.py whether a Headwind of a moved athlete keeps these (KEPT) or '
                           'clears them (CLEARED, with why)')
    assert not set(athlete_move.KEPT) - set(cols), 'KEPT names a column that is not there'
    for c in athlete_move.KEPT:
        assert not athlete_move.cleared_group(c) and c not in vault.COLUMNS['Settings'], c
    for c in vault.COLUMNS['Settings']:
        assert c not in cols or not athlete_move._kept(c), c
    assert set(athlete_move.KEEP_TABLES) <= set(INSTANCE)


def _one_row(db, table, n):
    """A row in any table: every column that must have a value gets one."""
    info = db.execute(f'PRAGMA table_info("{table}")').fetchall()
    one_int_key = [r['type'].upper() for r in info if r['pk']] == ['INTEGER']
    row = {}
    for r in info:
        typ = r['type'].upper()
        if r['pk'] and one_int_key:
            continue
        if r['pk'] or (r['notnull'] and r['dflt_value'] is None) or r['name'].endswith('Id'):
            row[r['name']] = 1 if 'INT' in typ else 1.0 if 'REAL' in typ else f'{table}.{r["name"]}.{n}'
    db.execute(f'INSERT OR IGNORE INTO "{table}" ({",".join(row) or "rowid"}) VALUES ({",".join("?" * len(row)) or "NULL"})',
               list(row.values()))


def _setting(typ, n):
    return 7 if 'INT' in typ else 7.5 if 'REAL' in typ else f'value-{n}'


def _the_instances_own(db):
    """A row in every INSTANCE table, every Settings column set, the friend's segment Sam was timed on, Home Assistant's notes."""
    for n, table in enumerate(sorted(INSTANCE)):
        if table not in ('Settings', 'DataVersion', 'NamedStorm', 'GearDue'):
            _one_row(db, table, n)
    db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    for n, r in enumerate(db.execute('PRAGMA table_info(Settings)').fetchall()):
        if r['name'] != 'id':
            db.execute(f'UPDATE Settings SET "{r["name"]}"=?', [_setting(r['type'].upper(), n)])
    db.execute("UPDATE Settings SET units='metric', openaiKey=?, featuresOff='[]', favouriteSports=NULL, exerciseSports=NULL, aiAutoSports=NULL, "
               "timeZone='Europe/London', appearance='dark', tempUnit='C', periodMode=NULL, weekStart=NULL, releaseChannel='beta'", [MARKERS[1]])
    db.execute("UPDATE Activity SET startDateLocal='2026-08-01T08:00:00', startDate='2026-08-01T07:00:00Z' WHERE startDateLocal IS NULL")
    db.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, friendId) VALUES (60, 'Their hill', 51, 0, 51.01, 0, 1)")
    db.execute("INSERT INTO SegmentSource (segmentId, friendId, sourceSegId, name, startLat, startLng, endLat, endLng, family) "
               "VALUES (60, 1, 9, 'Their hill', 51, 0, 51.01, 0, 'ride')")
    act = db.execute('SELECT id FROM Activity WHERE riderId=?', [SAM]).fetchone()[0]
    db.execute("INSERT INTO SegmentEffort (segmentId, activityId, elapsedSecs, activityDate) VALUES (60, ?, 300, '2026-10-01')", [act])
    db.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, sourceActivityId) VALUES (61, 'Sam''s own', 51, 0, 51.01, 0, ?)",
               [act])
    db.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, private) VALUES (62, 'Near Alex''s home', 52, 0, 52.01, 0, 1)")
    db.execute("INSERT INTO GoalNews (kind, ref, value) VALUES ('ha', 'goal_x', '1')")
    db.execute("INSERT INTO FoodLog (riderId, logDate, foodName) VALUES (?, '2026-10-02', ?)", [OWNER, MARKERS[0]])
    db.execute("UPDATE Rider SET haDevice='mobile_app_sams_phone' WHERE id=?", [SAM])
    for i, (km, day) in enumerate(((42.2, '2026-09-01'), (10.5, '2026-09-03'))):
        db.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDateLocal, startDate, distance) "
                   "VALUES (?, 'Ride', 'Ride', 'Ride', ?, ?, ?, ?)", [f'sam{i}', SAM, f'{day}T08:00:00', f'{day}T07:00:00Z', km * 1000])
        db.execute("INSERT INTO WeightLog (riderId, logDate, weightKg) VALUES (?, ?, ?)", [SAM, day, 70 + i])
    _one_row(db, 'GearDue', 0)                   # last: any new activity empties it (services/gear_due.py)


def _totals(db, rid):
    one = lambda sql: db.execute(sql, [rid]).fetchone()[0]       # noqa: E731
    return {'activities': one('SELECT COUNT(*) FROM Activity WHERE riderId=?'),
            'distance': one('SELECT ROUND(SUM(distance)) FROM Activity WHERE riderId=?'),
            'bikes': one('SELECT COUNT(*) FROM Bike WHERE riderId=?'), 'kit': one('SELECT COUNT(*) FROM Kit WHERE riderId=?'),
            'parts': one('SELECT COUNT(*) FROM Part WHERE bikeId IN (SELECT id FROM Bike WHERE riderId=?)'),
            'weigh-ins': one('SELECT COUNT(*) FROM WeightLog WHERE riderId=?'), 'food': one('SELECT COUNT(*) FROM FoodLog WHERE riderId=?')}


_BOOKKEEPING = ('INSERT INTO "Job"', 'INSERT INTO "JobEvent"', 'INSERT INTO "TaskLog"', 'INSERT INTO "sqlite_sequence"')   # the move's own job


def _snapshot(base, path):
    """Every row of the live database and every file beside it, by content: all but the move's job, the made zip and the log."""
    conn = sqlite3.connect(path)
    rows = [line for line in conn.iterdump() if not line.startswith(_BOOKKEEPING)]
    conn.close()
    on_disk = {}
    for root, _, names in os.walk(base):
        for name in names:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, base)
            if not rel.startswith(('prepared-downloads', 'logs')) and not name.startswith('t.db'):
                with open(full, 'rb') as fh:
                    on_disk[rel] = hashlib.sha1(fh.read()).hexdigest()
    return rows, on_disk


def _zip_files(db, rid):
    """The zip names the backup carries ({folder}/{name}) for this athlete's rows."""
    names = athlete_data.files(db, lambda t: athlete_data.mine(t, [rid]))
    return {f'{folder}/{n}' for folder, these in names.items() if folder != 'strava_exports' for n in these}


def _empty_headwind(base, monkeypatch):
    """A second Headwind, just started: no athletes yet. Started after the first is done with: the login is kept beside the database."""
    os.makedirs(base)
    path = os.path.join(base, 'bike.db')
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setenv('AVATAR_DIR', os.path.join(base, 'avatars'))
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    c.base = base
    return c


def test_the_zip_holds_one_athlete_and_restores_with_their_totals(client, monkeypatch, tmp_path):
    app, base = client.application, client.base
    with app.app_context():
        db = database.get_db()
        for rid in (OWNER, SAM, FRIEND):
            _fill(db, rid, base)
        _the_instances_own(db)
        db.commit()
        sam = _counts(db, SAM)
        totals = _totals(db, SAM)
        assert totals['activities'] == 3 and totals['distance'] == 52700 and all(totals.values())
        sam_files = _zip_files(db, SAM)
        assert {f.split('/')[0] for f in sam_files} == {'avatars', 'rideimg', 'bikeimg', 'foodimg'}
        not_empty = [t for t in INSTANCE if not db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]]
        assert not not_empty, f'the test has no row in {not_empty}'
        live_db = app.config['DATABASE']
        settings_before = dict(db.execute('SELECT * FROM Settings').fetchone())
    before = _snapshot(base, live_db)

    r = client.post(f'/athletes/{SAM}/move')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/athletes/{SAM}#move')
    assert client.get(f'/athletes/{SAM}/move/status').get_json()['state'] == 'running'
    assert 'Making the zip' in client.get(f'/athletes/{SAM}').get_data(as_text=True)
    assert client.get(f'/athletes/{OWNER}/move/status').get_json()['state'] == 'none'      # it's Sam's
    jobs.run_queued(app)
    s = client.get(f'/athletes/{SAM}/move/status').get_json()
    assert s['state'] == 'ready', s
    assert 'The zip is ready' in client.get(f'/athletes/{SAM}').get_data(as_text=True)
    r = client.get(s['url'])
    assert r.status_code == 200 and 'headwind-sam-' in r.headers['Content-Disposition']
    data = r.data
    r.close()

    assert _snapshot(base, live_db) == before, 'the live database and its files are untouched'

    z = zipfile.ZipFile(io.BytesIO(data))
    assert set(z.namelist()) == {'headwind.db'} | sam_files, 'the database and Sam\'s files: no one else\'s, no secrets key'
    raw = z.read('headwind.db')
    for m in MARKERS:
        assert m.encode() not in raw, f'{m} is still in the copy\'s bytes'
    copy = str(tmp_path / 'look.db')
    with open(copy, 'wb') as fh:
        fh.write(raw)
    conn = sqlite3.connect(copy)
    conn.row_factory = sqlite3.Row
    try:
        assert [tuple(r) for r in conn.execute('SELECT id, isDefault, haDevice FROM Rider')] == [(SAM, 1, None)]
        for rid in (OWNER, FRIEND):
            assert {t: n for t, n in _counts(conn, rid).items() if n} == {}, rid
        kept = _counts(conn, SAM)
        assert {t: kept[t] for t in DROPPED} == dict.fromkeys(DROPPED, 0)
        assert {t: n for t, n in kept.items() if t not in DROPPED} == {t: n for t, n in sam.items() if t not in DROPPED}
        assert kept['Contact'] == sam['Contact'] == 1 and kept['RiderSettings'] == 1
        left = {t: n for t in INSTANCE if t not in athlete_move.KEEP_TABLES
                if (n := conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])}
        assert left == {}, 'friends, phones, feed codes, Garmin, the import folder, jobs and the rest of the old Headwind\'s own'
        assert conn.execute("SELECT COUNT(*) FROM GoalNews WHERE kind='ha'").fetchone()[0] == 0
        assert conn.execute('SELECT friendId FROM Segment WHERE id=60').fetchone()[0] is None, 'the friend\'s segment is the new one\'s own'
        assert conn.execute('SELECT COUNT(*) FROM SegmentEffort WHERE segmentId=60').fetchone()[0] == 1
        segs = {r[0] for r in conn.execute('SELECT id FROM Segment')}
        assert {60, 61} <= segs and 62 not in segs, 'Sam\'s segments go with them, and nobody else\'s'
        settings = dict(conn.execute('SELECT * FROM Settings').fetchone())
        defaults = {r[1]: r[4] for r in conn.execute('PRAGMA table_info(Settings)')}
        for col, value in settings.items():
            if col in vault.COLUMNS['Settings']:
                assert value is None, col
            elif athlete_move._kept(col):
                assert value == settings_before[col], col
            else:
                want = None if defaults[col] is None else conn.execute(f'SELECT {defaults[col]}').fetchone()[0]
                assert value == want, (col, value)
        assert settings['units'] == 'metric' and settings['externalUrl'] is None and settings['heightCm'] is None
        assert settings['garminEmail'] is None and settings['garminSyncMode'] == 'health' and settings['mqttPort'] == 1883
        assert settings_before['mqttPrefix'] and settings['mqttPrefix'] is None, 'the new Headwind chooses its own'
    finally:
        conn.close()

    # The new Headwind, through its setup wizard
    empty = _empty_headwind(str(tmp_path / 'new'), monkeypatch)
    r = empty.post('/setup/restore', data={'backup': (io.BytesIO(data), 'headwind-sam.zip')}, content_type='multipart/form-data')
    assert r.status_code == 302 and r.headers['Location'].endswith('/dashboard'), r.get_data(as_text=True)[:500]
    with empty.application.app_context():
        db = database.get_db()
        assert _totals(db, SAM) == totals
        assert [tuple(r) for r in db.execute('SELECT id, isDefault FROM Rider')] == [(SAM, 1)]
    assert all(os.path.isfile(os.path.join(empty.base, f)) for f in sam_files)
    with empty.session_transaction() as sess:
        assert not [m for cat, m in sess.get('_flashes', []) if cat == 'error'], 'no secrets to enter again'
    page = empty.get(f'/athletes/{SAM}').get_data(as_text=True)
    assert 'Default bike for new rides' in page and 'Make the zip' not in page    # the owner's profile
    logs.setup()


def test_the_owner_and_a_friends_athlete_are_refused(client):
    assert client.post(f'/athletes/{OWNER}/move').status_code == 400
    assert client.post(f'/athletes/{FRIEND}/move').status_code == 400       # they live on their friend's Headwind already
    assert client.post('/athletes/99/move').status_code == 404
    with client.application.app_context():
        assert database.get_db().execute('SELECT COUNT(*) FROM Job').fetchone()[0] == 0
    pages = {rid: client.get(f'/athletes/{rid}').get_data(as_text=True) for rid in (OWNER, SAM, FRIEND)}
    assert ['Make the zip' in pages[rid] for rid in (OWNER, SAM, FRIEND)] == [False, True, False]


def test_the_copy_is_made_without_the_app_on_the_live_database(client, tmp_path):
    """copy_for, as step 4's notice will use it through start(): the live database is read, never written, even with get_db() bound to it."""
    with client.application.app_context():
        db = database.get_db()
        _fill(db, SAM, client.base)
        db.commit()
        path = client.application.config['DATABASE']
        before = list(db.execute('SELECT COUNT(*) FROM Rider'))
        names = athlete_move.copy_for(path, SAM, str(tmp_path / 'out.db'))
        assert list(database.get_db().execute('SELECT COUNT(*) FROM Rider')) == before
    assert names['avatars'] == {f'rider_{SAM}.jpg'}
    out = sqlite3.connect(tmp_path / 'out.db')
    assert out.execute('PRAGMA user_version').fetchone()[0] == sqlite3.connect(path).execute('PRAGMA user_version').fetchone()[0]
    assert out.execute('SELECT id, isDefault FROM Rider').fetchall() == [(SAM, 1)]
    out.close()
