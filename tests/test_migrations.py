"""Numbered database steps (database.STEPS, PRAGMA user_version): every database reaches the latest step, once; a newer one is refused; a step
that fails changes nothing. tests/fixtures holds two schemas, no rows: upstream's 0.5.3 database, and every table as a database at step 1 had
it when the steps were numbered (regenerate it only by hand, never to make test_a_database_at_step_1_gets_what_a_new_one_has pass)."""
import os
import sqlite3
from pathlib import Path

import pytest
from flask import Flask

import config
import database

FIXTURES = Path(__file__).parent / 'fixtures'


def _migrate(path):
    app = Flask('t')
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()


def _from_sql(path, name, version):
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / name).read_text(encoding='utf-8'))
    conn.execute(f'PRAGMA user_version = {version}')
    conn.commit()
    conn.close()


def _schema(path):
    """{table: {column: type}} and the names of the indexes, triggers and views, and the step."""
    conn = sqlite3.connect(path)
    try:
        objs = conn.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        tables = {n: {r[1]: r[2] for r in conn.execute(f'PRAGMA table_info("{n}")')} for t, n in objs if t == 'table'}
        others = {(t, n) for t, n in objs if t != 'table' and not n.startswith('sqlite_autoindex')}
        return tables, others, conn.execute('PRAGMA user_version').fetchone()[0]
    finally:
        conn.close()


def _missing(path, fresh):
    """What a new database has that this one hasn't: tables, columns, indexes, triggers, views."""
    tables, others, _ = _schema(path)
    want_tables, want_others, _ = _schema(fresh)
    gone = [t for t in want_tables if t not in tables]
    cols = [f'{t}.{c}' for t, cs in want_tables.items() if t in tables for c in cs if c not in tables[t]]
    return gone + cols + sorted(f'{t} {n}' for t, n in want_others - others)


@pytest.fixture
def fresh(tmp_path):
    path = tmp_path / 'fresh.db'
    _migrate(path)
    return path


def test_a_new_database_has_every_step(fresh):
    assert _schema(fresh)[2] == database.LATEST


def test_running_again_changes_nothing(fresh):
    before = '\n'.join(sqlite3.connect(fresh).iterdump())
    _migrate(fresh)
    assert '\n'.join(sqlite3.connect(fresh).iterdump()) == before


def test_an_upstream_0_5_database_reaches_the_latest_step(tmp_path, fresh):
    old = tmp_path / 'old.db'
    _from_sql(old, 'schema_upstream_0.5.3.sql', 0)
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'A', 1)")
    conn.execute("INSERT INTO Activity (id, name, type, startDateLocal, distance, streams, riderId) "
                 "VALUES ('1', 'Morning Ride', 'Ride', '2024-05-01T08:00:00', 20000, '{\"time\": {\"data\": [0, 1]}}', 1)")
    conn.execute("INSERT INTO Workout (id, riderId, sport, name, startDateLocal, distance) VALUES ('w1', 1, 'Run', 'Lunch Run', '2024-05-02T12:00:00', 5000)")
    conn.commit()
    conn.close()
    _migrate(old)
    assert _schema(old)[2] == database.LATEST
    assert _missing(old, fresh) == []
    conn = sqlite3.connect(old)
    assert sorted(r[0] for r in conn.execute('SELECT name FROM Activity')) == ['Lunch Run', 'Morning Ride']


def test_an_upstream_0_9_database_reaches_the_latest_step(tmp_path, fresh):
    """Upstream's rewrite (0.8 onwards) still says user_version 0, and keeps a typed-in walk, run or hike in Workout, a ride in Activity."""
    old = tmp_path / 'old.db'
    _from_sql(old, 'schema_upstream_0.9.1.sql', 0)
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Settings (id, units, calorieAdjustPct, nutritionSugarGoal) VALUES (1, 'metric', 10, 50)")
    conn.execute("INSERT INTO Rider (id, name, isDefault, defaultBikeId) VALUES (1, 'A', 1, 1)")
    conn.execute("INSERT INTO Bike (id, riderId, name) VALUES (1, 1, 'Road bike')")
    conn.execute("INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, streams, riderId, bikeId, caloriesRaw) "
                 "VALUES ('imp_1', 'Morning Ride', 'Ride', 'Ride', '2024-05-01T08:00:00', '2024-05-01T08:00:00', 20000, "
                 "'{\"time\": {\"data\": [0, 1]}}', 1, 1, 500)")
    conn.execute("INSERT INTO Workout (id, riderId, sport, name, startDate, startDateLocal, distance, source, caloriesRaw) "
                 "VALUES ('wk_1', 1, 'Run', 'Lunch Run', '2024-05-02T11:00:00', '2024-05-02T12:00:00', 5000, 'manual', 400)")
    conn.commit()
    conn.close()
    _migrate(old)
    assert _schema(old)[2] == database.LATEST
    assert _missing(old, fresh) == []
    conn = sqlite3.connect(old)
    try:
        assert sorted(r[0] for r in conn.execute('SELECT name FROM Activity')) == ['Lunch Run', 'Morning Ride']
        assert conn.execute("SELECT bikeId, caloriesRaw FROM Activity WHERE id='imp_1'").fetchone() == (1, 500)
        assert conn.execute("SELECT sportType, caloriesRaw FROM Activity WHERE id='wk_1'").fetchone() == ('Run', 400)
        assert conn.execute('SELECT units, calorieAdjustPct, nutritionSugarGoal FROM Settings WHERE id=1').fetchone() == ('metric', 10, 50)
    finally:
        conn.close()


def test_a_database_at_step_1_gets_what_a_new_one_has(tmp_path, fresh):
    """A database that has had step 1 never runs it again: a table or column added to it reaches new databases only. Put it in a new step."""
    old = tmp_path / 'step1.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    _migrate(old)
    missing = _missing(old, fresh)
    assert not missing, (f'A database already past step 1 does not get {missing}. Add them in a new step at the end of database.STEPS, not to an '
                         'earlier step (or, for a service\'s own table, in its ensure_schema with a check for the column, as the others do).')


def test_step_3_keeps_the_settings_a_build_before_the_steps_added(tmp_path):
    """A database that ran main between 0.7.42 and the numbered steps has step 3's columns already, and its choices in them, at step 0."""
    old = tmp_path / 'main.db'
    _from_sql(old, 'schema_step_1.sql', 0)
    conn = sqlite3.connect(old)
    conn.execute("ALTER TABLE Settings ADD COLUMN favouriteSports TEXT")
    conn.execute("ALTER TABLE Settings ADD COLUMN tempUnit TEXT DEFAULT 'C'")
    conn.execute("ALTER TABLE Settings ADD COLUMN bestEffortsKmDone INTEGER DEFAULT 0")
    conn.execute("""INSERT INTO Settings (id, favouriteSports, tempUnit) VALUES (1, '["group:ride"]', 'F')""")
    conn.execute("INSERT INTO Activity (id, name, startDateLocal) VALUES ('1', 'Ride', '2026-11-01T08:00:00')")
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    assert conn.execute('SELECT favouriteSports, tempUnit FROM Settings').fetchone() == ('["group:ride"]', 'F')
    assert conn.execute('PRAGMA user_version').fetchone()[0] == database.LATEST


def test_step_5_compresses_the_streams_of_copies_set_aside_and_of_imports_waiting(tmp_path):
    """Kept in their JSON as text until step 5: out into a streams column of their own, compressed, the rest of the row as it was."""
    import json
    from services import streams
    old = tmp_path / 'step1.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    track = json.dumps({'time': {'data': list(range(500))}})
    row = {'id': 'imp_1', 'name': 'Morning Ride', 'distance': 20000, 'streams': track}
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Activity (id, name, startDateLocal) VALUES ('1', 'Ride', '2026-11-01T08:00:00')")
    for i in range(database._HEAVY_BATCH + 3):          # more than one batch
        conn.execute("INSERT INTO ActivityDuplicate (id, primaryId, riderId, status, rowJson) VALUES (?, '1', 1, 'parked', ?)",
                     [f'imp_{i}', json.dumps({**row, 'id': f'imp_{i}'})])
    conn.execute("INSERT INTO ActivityDuplicate (id, primaryId, riderId, status, rowJson) VALUES ('gone', '', 1, 'deleted', '{}')")
    conn.execute("INSERT INTO ActivityDuplicate (id, primaryId, riderId, status, rowJson) VALUES ('bad', '1', 1, 'parked', 'not json')")
    conn.execute("INSERT INTO ImportChange (rideId, riderId, diffs, act) VALUES ('1', 1, '[]', ?)", [json.dumps({'distance': 21000, 'streams': track})])
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    kept = dict(((i, (j, s)) for i, j, s in conn.execute('SELECT id, rowJson, streams FROM ActivityDuplicate')))
    assert streams.together(*kept['imp_0']) == {**row, 'id': 'imp_0'} and streams.together(*kept[f'imp_{database._HEAVY_BATCH + 2}'])['streams'] == track
    assert 'streams' not in json.loads(kept['imp_0'][0]) and len(kept['imp_0'][1]) < len(track) / 2
    assert kept['gone'] == ('{}', None) and kept['bad'] == ('not json', None)
    act, data = conn.execute('SELECT act, streams FROM ImportChange').fetchone()
    assert json.loads(act) == {'distance': 21000} and streams.unpack(data) == track


def test_a_newer_database_is_refused_and_left_alone(fresh, monkeypatch):
    conn = sqlite3.connect(fresh)
    conn.execute(f'PRAGMA user_version = {database.LATEST + 1}')
    conn.commit()
    conn.close()
    before = '\n'.join(sqlite3.connect(fresh).iterdump())
    with pytest.raises(database.SchemaTooNew, match='newer Headwind'):
        _migrate(fresh)
    assert '\n'.join(sqlite3.connect(fresh).iterdump()) == before

    import app as app_module
    monkeypatch.setattr(config.Config, 'DATABASE', str(fresh))
    monkeypatch.setattr(app_module.threading, 'Thread', lambda *a, **kw: type('T', (), {'start': lambda s: None})())
    with pytest.raises(database.SchemaTooNew):
        app_module.create_app()


def test_a_step_that_fails_changes_nothing(fresh, monkeypatch):
    def broken(db):
        db.execute('CREATE TABLE Half (x)')
        db.execute("INSERT INTO Rider (name) VALUES ('half')")
        raise RuntimeError('stopped')

    monkeypatch.setattr(database, 'STEPS', database.STEPS + ((broken, False),))
    monkeypatch.setattr(database, 'LATEST', database.LATEST + 1)
    with pytest.raises(RuntimeError, match='stopped'):
        _migrate(fresh)
    tables, _, version = _schema(fresh)
    assert version == database.LATEST - 1 and 'Half' not in tables
    assert not sqlite3.connect(fresh).execute("SELECT 1 FROM Rider WHERE name='half'").fetchone()


def test_a_step_that_cant_be_undone_keeps_a_copy_first(fresh, monkeypatch):
    from version import __version__

    def one_way(db):
        db.execute('CREATE TABLE OneWay (x)')

    monkeypatch.setattr(database, 'STEPS', database.STEPS + ((one_way, True),))
    monkeypatch.setattr(database, 'LATEST', database.LATEST + 1)
    _migrate(fresh)
    copy = Path(f'{fresh}.pre-{__version__}')
    assert copy.exists()
    tables, _, version = _schema(copy)
    assert version == database.LATEST - 1 and 'OneWay' not in tables
    assert 'OneWay' in _schema(fresh)[0]


def test_the_copy_is_from_before_the_first_step_so_the_older_headwind_can_open_it(fresh, monkeypatch):
    from version import __version__

    def adds(db):
        db.execute('CREATE TABLE Added (x)')

    def one_way(db):
        db.execute('CREATE TABLE OneWay (x)')

    was = database.LATEST
    monkeypatch.setattr(database, 'STEPS', database.STEPS + ((adds, False), (one_way, True)))
    monkeypatch.setattr(database, 'LATEST', was + 2)
    _migrate(fresh)
    tables, _, version = _schema(Path(f'{fresh}.pre-{__version__}'))
    assert version == was and not {'Added', 'OneWay'} & set(tables)
    assert _schema(fresh)[2] == was + 2


def test_steps_an_older_headwind_can_live_with_keep_no_copy(fresh, monkeypatch):
    monkeypatch.setattr(database, 'STEPS', database.STEPS + ((lambda db: db.execute('CREATE TABLE Added (x)'), False),))
    monkeypatch.setattr(database, 'LATEST', database.LATEST + 1)
    _migrate(fresh)
    assert not list(Path(fresh).parent.glob('*.pre-*'))


def _copy(fresh, version, step, when):
    path = Path(f'{fresh}.pre-{version}')
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE Old (x)')
    conn.execute(f'PRAGMA user_version = {step}')
    conn.commit()
    conn.close()
    os.utime(path, (when, when))
    return path


def test_only_the_newest_copy_from_before_an_update_stays(fresh):
    first = _copy(fresh, '0.7.0', 0, 3000)                  # the time isn't the age: a secret in it was encrypted later
    beta = _copy(fresh, '0.7.47-beta', 30, 1000)
    newest = _copy(fresh, '1.0.0-beta.2', 48, 2000)
    others = [Path(f'{fresh}.pre-restore'), Path(f'{fresh}.pre-0.7.0.mine'), Path(f'{fresh}.pre-0.6.0'), Path(f'{fresh}x.pre-0.7.0')]
    for p in others:
        p.write_text('not one of the copies', encoding='utf-8')
    link = Path(f'{fresh}.pre-0.5.0')
    link.symlink_to(newest)
    _migrate(fresh)
    assert newest.exists() and not first.exists() and not beta.exists()
    assert all(p.exists() for p in others) and link.is_symlink()
    _migrate(fresh)
    assert newest.exists()


def test_a_new_copy_takes_the_place_of_the_others(fresh, monkeypatch):
    from version import __version__
    older, later = _copy(fresh, '0.7.47-beta', 30, 1000), _copy(fresh, '9.0.0', database.LATEST + 5, 2000)      # from before a return to an older Headwind
    fails = []

    def one_way(db):
        if fails:
            raise RuntimeError('stopped')
        db.execute('CREATE TABLE OneWay (x)')
    monkeypatch.setattr(database, 'STEPS', database.STEPS + ((one_way, True),))
    monkeypatch.setattr(database, 'LATEST', database.LATEST + 1)
    fails.append(1)
    with pytest.raises(RuntimeError, match='stopped'):
        _migrate(fresh)
    new = Path(f'{fresh}.pre-{__version__}')
    assert new.exists() and later.exists() and not older.exists()       # the update didn't finish
    fails.clear()
    _migrate(fresh)
    assert new.exists() and not later.exists()


def test_the_command_migrates_and_refuses_a_newer_database(tmp_path, monkeypatch):
    path = tmp_path / 'cmd.db'
    monkeypatch.setattr(config.Config, 'DATABASE', str(path))
    assert database.main(['migrate']) == 0
    assert _schema(path)[2] == database.LATEST
    conn = sqlite3.connect(path)
    conn.execute(f'PRAGMA user_version = {database.LATEST + 1}')
    conn.commit()
    conn.close()
    assert database.main(['migrate']) == 1
    assert database.main([]) == 2


def test_a_backup_from_a_newer_headwind_is_not_restored(fresh):
    from services import backup
    conn = sqlite3.connect(fresh)
    conn.execute(f'PRAGMA user_version = {database.LATEST + 1}')
    conn.commit()
    conn.close()
    with pytest.raises(backup.BackupError, match='newer Headwind'):
        backup.prepare(str(fresh))


def test_one_process_migrates_at_a_time(tmp_path):
    """Every process migrates at its start (each web worker and the background worker), and _every_start's once-only repairs read a flag and
    then act: a second waits on <database>.lock until the first is done. Not on Windows: no fcntl there, and `python app.py` is one process,
    so database._one_at_a_time holds nothing."""
    fcntl = pytest.importorskip('fcntl')
    import threading
    path = tmp_path / 'locked.db'
    _migrate(path)
    done = threading.Event()
    with open(f'{path}.lock', 'a', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)                                   # another process migrating
        t = threading.Thread(target=lambda: (_migrate(path), done.set()))
        t.start()
        assert not done.wait(0.5)
        fcntl.flock(f, fcntl.LOCK_UN)
    t.join(30)
    assert done.is_set()


def test_step_10_renames_ride_tables_and_columns_and_keeps_every_row(tmp_path):
    """RideMemory, RideSensor and the rideId columns of the tables that hold every sport take activity names, with their rows (ActivityMemory
    itself is dropped later, test_the_activity_memory_step_drops_the_table_and_keeps_the_analyses)."""
    old = tmp_path / 'rides.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    conn = sqlite3.connect(old)
    conn.executescript("""
        INSERT INTO RideMemory (rideId, rideDate, rideName, aiSummary) VALUES ('a1', '2026-11-01', 'Box Hill', 'Strong.');
        INSERT INTO RideSensor (riderId, clientId, startUtc, endUtc, data, rideKind, rideId) VALUES (1, 'c1', 's', 'e', '[]', 'activity', 'a1');
        INSERT INTO FeedToken (name, tokenHash, shareRides) VALUES ('Sam', 'h', 0);
        INSERT INTO ImportChange (rideId, riderId, rideName, diffs, act) VALUES ('a1', 1, 'Box Hill', '[]', '{}');
        INSERT INTO ImportProblem (rideId, riderId, rideName, problem) VALUES ('a2', 1, 'Run', 'no track');
        INSERT INTO SportFix (rideId, riderId, newSport, status) VALUES ('a3', 1, 'EBikeRide', 'kept');   -- pending ones for no activity are tidied away
        INSERT INTO GarminChange (rideId, garminId, riderId, rideName, kind) VALUES ('a4', '4', 1, 'Swim', 'deleted');
    """)
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {'RideMemory', 'RideSensor', 'ActivityMemory'} & tables          # ActivityMemory, renamed here, goes in a later step
        assert conn.execute('SELECT activityKind, activityId FROM ActivitySensor').fetchall() == [('activity', 'a1')]
        assert conn.execute('SELECT shareActivities FROM FeedToken').fetchall() == [(0,)]
        assert conn.execute('SELECT activityId, activityName FROM ImportChange').fetchall() == [('a1', 'Box Hill')]
        assert conn.execute('SELECT activityId, activityName FROM ImportProblem').fetchall() == [('a2', 'Run')]
        assert 'SportFix' not in tables          # renamed here, then moved onto ActivityCheck (step 48): a3 is no activity, so nothing came
        assert conn.execute('SELECT activityId, activityName FROM GarminChange').fetchall() == [('a4', 'Swim')]
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='idx_activitysensor_activity'").fetchone()
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='idx_ridesensor_ride'").fetchone()
    finally:
        conn.close()


def test_step_11_drops_the_install_ping_columns_and_keeps_the_settings(tmp_path, fresh):
    """installId, telemetryOptOut and telemetryPingedAt go, from a database that had the ping and from a new one; the other settings stay."""
    old = tmp_path / 'pinged.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Settings (id, units, installId, telemetryOptOut, telemetryPingedAt) VALUES (1, 'metric', 'abc', 0, '2026-10-03')")
    conn.commit()
    conn.close()
    _migrate(old)
    gone = {'installId', 'telemetryOptOut', 'telemetryPingedAt'}
    for path in (old, fresh):
        assert not gone & set(_schema(path)[0]['Settings'])
    conn = sqlite3.connect(old)
    try:
        assert conn.execute('SELECT units FROM Settings WHERE id=1').fetchone() == ('metric',)
    finally:
        conn.close()


def test_step_15_keeps_an_existing_install_on_its_comeback_and_starts_a_new_one_on_6_months(tmp_path, fresh):
    old = tmp_path / 'coached.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Settings (id, units) VALUES (1, 'metric')")
    conn.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Sam', 1)")
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    try:
        assert conn.execute('SELECT coachProgressFrom FROM Settings WHERE id=1').fetchone() == ('2026-01-01',)    # as it was, until changed
    finally:
        conn.close()
    assert 'coachProgressFrom' in _schema(fresh)[0]['Settings']
    conn = sqlite3.connect(fresh)
    try:
        assert conn.execute('SELECT coachProgressFrom FROM Settings WHERE id=1').fetchone() in (None, (None,))    # NULL: the last 6 months
    finally:
        conn.close()


def test_step_17_turns_each_goal_into_a_list_and_the_ride_goal_into_a_goal(tmp_path, fresh):
    old = tmp_path / 'goals.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Settings (id, units, rideGoalWeek, rideKcalWeek) VALUES (1, 'metric', 3, 2800)")
    conn.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Sam', 0)")
    conn.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Tom', 1)")
    for sport in ('ride', 'foot', 'swim', 'all'):
        conn.execute("INSERT INTO Goal (riderId, metric, period, sport, target) VALUES (1, 'time', 'week', ?, 3600)", [sport])
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    try:
        assert conn.execute("SELECT sport, sports FROM Goal WHERE riderId=1 ORDER BY id").fetchall() == [
            ('ride', '["group:ride"]'), ('foot', '["group:run", "group:walk"]'), ('swim', '["group:swim"]'), ('all', None)]     # step 26 splits foot
        assert conn.execute("SELECT riderId, metric, period, sports, target FROM Goal WHERE riderId=2").fetchall() == [
            (2, 'count', 'week', '["group:ride"]', 3.0)]                     # the default rider's, as the setting was
        assert conn.execute('SELECT exerciseSports, rideKcalWeek FROM Settings').fetchone() == ('["group:ride"]', 2800.0)    # was rides
    finally:
        conn.close()
    assert not _missing(old, fresh)


def test_step_17_gives_no_goal_to_an_install_that_never_set_one(tmp_path, fresh):
    old = tmp_path / 'nogoal.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    conn = sqlite3.connect(old)
    conn.execute("INSERT INTO Settings (id, units) VALUES (1, 'metric')")
    conn.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Sam', 1)")
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    try:
        assert conn.execute('SELECT COUNT(*) FROM Goal').fetchone()[0] == 0
    finally:
        conn.close()
    conn = sqlite3.connect(fresh)
    try:
        assert conn.execute('SELECT exerciseSports FROM Settings WHERE id=1').fetchone() in (None, (None,))     # a new install: every sport
    finally:
        conn.close()


def test_step_18_turns_challenges_off_wherever_goals_were(tmp_path, fresh):
    old = tmp_path / 'switches.db'
    _from_sql(old, 'schema_step_1.sql', 1)
    _migrate(old)                                       # the steps before 18 make RiderSettings and Settings.featuresOff
    conn = sqlite3.connect(old)
    conn.execute('PRAGMA user_version = 17')
    conn.execute("INSERT OR REPLACE INTO Settings (id, units, featuresOff) VALUES (1, 'metric', '[\"goals\", \"heatmap\"]')")
    for rid, name in ((1, 'Sam'), (2, 'Tom'), (3, 'Alex'), (4, 'Jo')):
        conn.execute('INSERT INTO Rider (id, name, isDefault) VALUES (?, ?, ?)', [rid, name, int(rid == 2)])
    conn.executemany('INSERT INTO RiderSettings (riderId, featuresOff) VALUES (?, ?)',
                     [(1, '["goals"]'), (2, '["coach"]'), (3, 'not json'), (4, None)])
    conn.commit()
    conn.close()
    _migrate(old)
    conn = sqlite3.connect(old)
    try:
        assert conn.execute('SELECT featuresOff FROM Settings WHERE id=1').fetchone()[0] == '["challenges", "goals", "heatmap"]'
        assert dict(conn.execute('SELECT riderId, featuresOff FROM RiderSettings')) == {
            1: '["challenges", "goals"]', 2: '["coach"]', 3: 'not json', 4: None}    # junk and NULL (the instance default) left alone
        assert conn.execute('PRAGMA user_version').fetchone()[0] == database.LATEST
    finally:
        conn.close()
    assert not _missing(old, fresh)


def test_the_trail_step_makes_a_challenges_dates_optional_and_keeps_every_row(tmp_path, fresh):
    """The trail challenges' step (services/trail.py) rebuilds Challenge with its dates nullable and a sports column: a database from before it
    keeps its challenges, their ids and the rows that refer to them, and a challenge with no dates can then be stored."""
    import shutil
    from services import challenges
    old = tmp_path / 'old.db'
    shutil.copy(fresh, old)
    step = next(i for i, (fn, _) in enumerate(database.STEPS, 1) if fn.__name__ == '_step_24')
    conn = sqlite3.connect(old)
    conn.execute('DROP TABLE Challenge')
    import re
    before = re.sub(r',[ \t]*(--[^\n]*)?\n\s*sports [^\n]*', '', challenges.CHALLENGE_SQL)           # as it was before the step
    conn.execute(before.format(name='Challenge', exists='').replace('startDate    TEXT,', 'startDate    TEXT NOT NULL,')
                 .replace('endDate      TEXT,', 'endDate      TEXT NOT NULL,'))
    conn.execute("INSERT INTO Challenge (id, uid, name, metric, sport, startDate, endDate, mine, joined) "
                 "VALUES (7, 'abcdef0123', 'October', 'climb', 'ride', '2026-10-01', '2026-10-31', 1, 1)")
    conn.execute("INSERT INTO ChallengeInvite (challengeId, tokenId) VALUES (7, 3)")
    conn.execute(f'PRAGMA user_version = {step - 1}')
    conn.commit()
    assert 'sports' not in {r[1] for r in conn.execute('PRAGMA table_info(Challenge)')}
    conn.close()
    _migrate(old)
    assert _missing(old, fresh) == [] and _schema(old)[2] == database.LATEST
    conn = sqlite3.connect(old)
    try:
        cols = {r[1]: r[3] for r in conn.execute('PRAGMA table_info(Challenge)')}
        assert cols['startDate'] == 0 and cols['endDate'] == 0 and 'sports' in cols
        assert conn.execute('SELECT id, name, startDate, sports FROM Challenge').fetchall() == [(7, 'October', '2026-10-01', None)]
        assert conn.execute('SELECT challengeId FROM ChallengeInvite').fetchall() == [(7,)]
        conn.execute("INSERT INTO Challenge (uid, name, metric) VALUES ('0123456789ab', 'Coast to Coast', 'trail')")
    finally:
        conn.close()
    assert list(tmp_path.glob('old.db.pre-*'))                                  # a copy kept first: an older Headwind can't take one


def test_the_activity_memory_step_drops_the_table_and_keeps_the_analyses(tmp_path, fresh):
    """ActivityMemory, the last table in miles, goes; the analysis it copied stays on the activity, and a copy of the database is kept first,
    as an older Headwind writes the table when it analyses an activity."""
    import shutil
    old = tmp_path / 'old.db'
    shutil.copy(fresh, old)
    step = next(i for i, (fn, _) in enumerate(database.STEPS, 1) if fn.__name__ == '_step_30')
    conn = sqlite3.connect(old)
    conn.execute("""CREATE TABLE ActivityMemory (id INTEGER PRIMARY KEY AUTOINCREMENT, activityId TEXT UNIQUE NOT NULL, activityDate TEXT,
                    activityName TEXT, distanceMi REAL, movingTime INTEGER, aiSummary TEXT)""")
    conn.execute("INSERT INTO Activity (id, name, startDateLocal, distance, aiKudos) VALUES ('a1', 'Box Hill', '2026-11-01 09:00:00', 40000, 'Strong.')")
    conn.execute("INSERT INTO ActivityMemory (activityId, activityDate, activityName, distanceMi, aiSummary) "
                 "VALUES ('a1', '2026-11-01', 'Box Hill', 24.85, 'Strong.'), ('gone', '2026-10-01', 'Deleted since', 10, 'Easy.')")
    conn.execute(f'PRAGMA user_version = {step - 1}')
    conn.commit()
    conn.close()
    _migrate(old)
    assert _missing(old, fresh) == [] and _schema(old)[2] == database.LATEST
    conn = sqlite3.connect(old)
    try:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='ActivityMemory'").fetchone()
        assert conn.execute('SELECT aiKudos FROM Activity').fetchall() == [('Strong.',)]
    finally:
        conn.close()
    assert list(tmp_path.glob('old.db.pre-*'))
