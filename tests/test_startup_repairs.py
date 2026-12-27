"""The repairs of saved activities after an update run in the worker while pages are open (services/startup_repairs.py): the pages say how far they've
got, saves go between two batches, nothing else that changes activities starts, and one stopped partway carries on."""
import sqlite3
import threading
import time

import pytest

import app as app_module
import config
import database
from services import batches, jobs, moving_time, startup_repairs, streams, worker


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def _late(secs=600, late=700):
    """A track that starts some minutes in: Settings.leadInDone's repair adds them to the moving time."""
    t = list(range(late, late + secs + 1))
    return {'time': {'data': t}, 'latlng': {'data': [[51.0 + i * 5 / 111195, -1.0] for i in range(secs + 1)]}, 'distance': {'data': [3500 + i * 5.0 for i in range(secs + 1)]}}


@pytest.fixture
def app(tmp_path, monkeypatch):
    real = threading.Thread
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    monkeypatch.setattr(threading, 'Thread', real)
    with a.app_context():
        db = database.get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Sam', 1)")
        for i in range(3):
            db.execute("""INSERT INTO Activity (id, name, riderId, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed)
                          VALUES (?, ?, 1, ?, ?, ?, 6500, 600, 1500, 10.8)""",
                       [f'imp_{i}', f'Outing {i}', ('Ride', 'Run', 'Hike')[i], f'2026-05-0{i + 1}T07:00:00Z', f'2026-05-0{i + 1}T08:00:00'])
            streams.save(db, f'imp_{i}', _late())
        database.migrate_db()                                          # everything done, as on a server that is up to date
        db.execute('DELETE FROM TaskLog')
        db.commit()
    yield a


@pytest.fixture
def client(app):
    c = app.test_client()
    from services import credentials
    with app.app_context():
        av = credentials.auth_version()
    with c.session_transaction() as s:
        s.update(logged_in=True, av=av)
    return c


def _due(app, *flags):
    """As an update that brings these repairs leaves the database."""
    with app.app_context():
        db = database.get_db()
        db.execute(f"UPDATE Settings SET {', '.join(f'{f}=0' for f in flags)}")
        if 'leadInDone' in flags:
            db.execute('UPDATE Activity SET movingTime=600')
        db.commit()


def _one(app, sql):
    with app.app_context():
        r = database.get_db().execute(sql).fetchone()
        return r[0] if r else None


TIMES = 'SELECT group_concat(movingTime) FROM (SELECT movingTime FROM Activity ORDER BY id)'


def test_a_server_opens_its_pages_before_the_repairs(app, client):
    _due(app, 'leadInDone')
    with app.app_context():
        database.migrate_db(later=True)
        assert startup_repairs.queue(database.get_db()) and startup_repairs.queue(database.get_db()) is None     # main(), then the worker
    assert _one(app, TIMES) == '600,600,600'
    for page in ('/activities', '/dashboard'):                                  # the dashboard lists its notices itself
        html = client.get(page).get_data(as_text=True)
        assert 'Update in progress.' in html and 'role="progressbar"' in html
    assert client.get('/tasks/update').get_json()['running'] is True
    assert jobs.run_queued(app) >= 1
    assert _one(app, TIMES) == '1300,1300,1300'
    d = client.get('/tasks/update').get_json()
    assert d['running'] is False and 'complete' in d['text']
    assert 'role="progressbar"' not in client.get('/activities').get_data(as_text=True)
    assert _one(app, f"SELECT status FROM TaskLog WHERE task='{startup_repairs.JOB}'") == 'done'
    assert 'too high' in _one(app, "SELECT result FROM TaskLog WHERE task='startup:fixed_without_asking'")


def test_the_phone_gets_the_notice_first(app):
    from services import notices
    _due(app, 'leadInDone')
    with app.app_context():
        startup_repairs.queue(database.get_db())
    with app.test_request_context('/api/v1/notices'):
        from flask import session
        session['logged_in'] = True
        first = notices.for_phone(database.get_db(), 1)['notices'][0]
    assert first['key'] == 'updating' and first['level'] in notices.LEVELS and first['action']['url'].endswith('/settings/status')


def test_the_progress_moves_with_the_repairs_and_their_batches(app, monkeypatch):
    monkeypatch.setattr(batches.of, '__defaults__', (1,))
    monkeypatch.setattr(moving_time, '_BATCH', 1)
    _due(app, 'leadInDone', 'topsFilledDone')
    seen, real = [], moving_time.put

    def put(db, *a):
        with sqlite3.connect(config.Config.DATABASE) as other:
            other.row_factory = sqlite3.Row
            seen.append(startup_repairs.status(other))
        return real(db, *a)
    monkeypatch.setattr(moving_time, 'put', put)
    with app.app_context():
        startup_repairs.queue(database.get_db())
    jobs.run_queued(app)
    assert {s['what'] for s in seen} == {'Moving times of tracks that start late'} and {s['steps'] for s in seen} == {3}
    pcts = [s['pct'] for s in seen]
    assert pcts == sorted(pcts) and pcts[0] < pcts[-1]


def test_a_save_from_a_page_goes_between_two_batches_and_is_kept(app, monkeypatch):
    """A page changes an activity while its batch is worked out: it waits for the batch, and what it wrote is what stays. A page only
    reading isn't held up."""
    monkeypatch.setattr(moving_time, '_BATCH', 1)
    _due(app, 'leadInDone')
    real, threads, read = moving_time.put, [], []

    def save():
        with sqlite3.connect(config.Config.DATABASE, timeout=30) as other:
            streams.register(other)
            other.execute("UPDATE Activity SET name='Mine', movingTime=555 WHERE id='imp_0'")

    def put(db, act_id, secs):
        if not threads:
            threads.append(threading.Thread(target=save))
            threads[0].start()
            time.sleep(0.3)
            with sqlite3.connect(config.Config.DATABASE, timeout=0) as other:
                read.append(other.execute("SELECT name, movingTime FROM Activity WHERE id='imp_0'").fetchone())
        return real(db, act_id, secs)
    monkeypatch.setattr(moving_time, 'put', put)
    with app.app_context():
        startup_repairs.queue(database.get_db())
    jobs.run_queued(app)
    threads[0].join(30)
    assert read == [('Outing 0', 600)]
    assert _one(app, "SELECT name || movingTime FROM Activity WHERE id='imp_0'") == 'Mine555'
    assert _one(app, "SELECT movingTime FROM Activity WHERE id='imp_2'") == 1300


def test_one_stopped_partway_carries_on_and_reports_all_of_it(app, monkeypatch):
    from services import max_stats
    _due(app, 'leadInDone', 'averageTopSpeedDone')
    real = max_stats.fix_average_top_speed
    monkeypatch.setattr(max_stats, 'fix_average_top_speed', lambda db: (db.execute("UPDATE Activity SET name='half'"), 1 / 0))
    with app.app_context():
        startup_repairs.queue(database.get_db())
    jobs.run_queued(app)
    assert _one(app, TIMES) == '1300,1300,1300' and _one(app, 'SELECT averageTopSpeedDone FROM Settings') == 0
    assert _one(app, "SELECT COUNT(*) FROM Activity WHERE name='half'") == 0                    # none of the one that failed
    assert 'tries again' in _one(app, f"SELECT error FROM TaskLog WHERE task='{startup_repairs.JOB}' AND status='failed'")
    assert _one(app, "SELECT COUNT(*) FROM TaskLog WHERE task='startup:fixed_without_asking'") == 0
    monkeypatch.setattr(max_stats, 'fix_average_top_speed', real)
    with app.app_context():
        startup_repairs.queue(database.get_db())
    jobs.run_queued(app)
    assert _one(app, 'SELECT averageTopSpeedDone FROM Settings') == 1
    assert 'the GPS track starts late' in _one(app, "SELECT result FROM TaskLog WHERE task='startup:fixed_without_asking'")


def test_the_worker_starts_only_them_and_what_a_page_waits_for(app, monkeypatch):
    _due(app, 'leadInDone')
    ran, stop = [], threading.Event()

    def run(app_, job):
        ran.append(job['kind'])
        with app_.app_context():
            if job['kind'] == startup_repairs.JOB:
                time.sleep(1.5)                                        # a few looks at the queue
            jobs.finish(database.get_db(), job['id'])
        if job['kind'] == 'test_slow':
            stop.set()
    monkeypatch.setitem(jobs.HANDLERS, 'test_slow', None)
    monkeypatch.setitem(jobs.HANDLERS, 'test_quick2', None)
    monkeypatch.setattr(jobs, 'QUICK', {'test_quick2'})
    monkeypatch.setattr(jobs, 'run', run)
    monkeypatch.setattr(worker, '_IDLE', 0.05)
    monkeypatch.setattr(app_module, 'start_loops', lambda a: None)
    with app.app_context():
        db = database.get_db()
        jobs.enqueue(db, 'test_slow')
        jobs.enqueue(db, 'test_quick2')
    threading.Timer(20, stop.set).start()
    worker.serve(app, stop)
    assert ran[:3] == ['test_quick2', startup_repairs.JOB, 'test_slow']


def test_imports_wait_for_them(app):
    from services import bulk_jobs, import_folder
    _due(app, 'leadInDone')
    with app.app_context():
        db = database.get_db()
        startup_repairs.queue(db)
        assert bulk_jobs.waits_for(db) == 'the corrections after the update'
        assert jobs.hold(db, import_folder.HOLD, also=('import', startup_repairs.JOB)) is None


def test_a_database_from_version_0_7_opens_its_pages_first_too(app, client):
    from database import _STEP_1_FLAGS
    _due(app, 'leadInDone', *(f for f in _STEP_1_FLAGS if f not in ('sanityAllSportsDone', 'bestEffortsCleanDone')))
    with app.app_context():
        database.migrate_db(later=True)
        startup_repairs.queue(database.get_db())
    assert _one(app, TIMES) == '600,600,600'
    assert 'role="progressbar"' in client.get('/activities').get_data(as_text=True)
    assert jobs.run_queued(app) >= 1
    assert _one(app, TIMES) == '1300,1300,1300' and _one(app, 'SELECT segmentRouteDone + dupMatchFixDone + localZoneFixDone FROM Settings') == 3


def test_a_backup_made_in_the_middle_is_restored_with_them_done(app):
    from services import backup
    _due(app, 'leadInDone')
    with app.app_context():
        db = database.get_db()
        startup_repairs.queue(db)
        jobs.claim(db)
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    backup.prepare(config.Config.DATABASE)
    assert _one(app, TIMES) == '1300,1300,1300'
    with app.app_context():
        assert startup_repairs.active(database.get_db()) is None


def test_an_ordinary_start_says_nothing(app, client):
    with app.app_context():
        startup_repairs.queue(database.get_db())
    assert 'role="progressbar"' not in client.get('/activities').get_data(as_text=True)
    jobs.run_queued(app)
    assert _one(app, 'SELECT COUNT(*) FROM TaskLog') == 0


@pytest.mark.guard
def test_every_repair_flag_has_its_repair():
    """A once-only repair with a flag and no line in REPAIRS would never run. The best times' flags are the jobs' own (best_times_redo, fill_km)."""
    own = {'bestEffortsCleanDone', 'bestEffortsSpreadDone', 'bestEffortsKmDone'}
    assert {r.flag for r in startup_repairs.REPAIRS if r.flag} == set(database._REPAIR_FLAGS) - own


def test_many_short_turns_also_let_a_save_in(tmp_path, monkeypatch):
    """Turns that are each too short to rest after add up: without that a page's save never got the lock while they ran."""
    rests = []
    monkeypatch.setattr(startup_repairs.time, 'sleep', rests.append)
    now = [0.0]
    monkeypatch.setattr(startup_repairs.time, 'monotonic', lambda: now[0])
    db = database.connect(str(tmp_path / 'turns.db'), factory=startup_repairs.InTurns)
    db.hold(True)
    for _ in range(10):
        now[0] += 0.09
        db.commit()
    db.hold(False)
    db.close()
    assert len(rests) == 3


def test_a_batch_is_as_long_as_the_server_is_fast(monkeypatch):
    from services import batches
    now = [0.0]
    monkeypatch.setattr(batches.time, 'monotonic', lambda: now[0])

    def sizes(each):
        got = []
        for chunk in batches.of(list(range(200))):
            got.append(chunk)
            now[0] += each * len(chunk)
        assert [i for c in got for i in c] == list(range(200))
        return [len(c) for c in got]

    assert max(sizes(0.001)) == batches.SIZE
    assert set(sizes(1.0)[1:]) == {1}


def test_each_commits_after_every_batch_and_leaves_the_last_to_its_caller():
    class Db:
        commits = 0
        def commit(self): self.commits += 1
    db, seen = Db(), []
    for i in batches.each(db, range(12), size=5):
        seen.append((i, db.commits))
    assert [i for i, _ in seen] == list(range(12))
    assert [n for _, n in seen] == [0] * 5 + [1] * 5 + [2] * 2


def test_a_start_changed_on_a_page_meanwhile_is_kept(app):
    """The old repairs of start times read every activity's first, then go through them in batches: one edited in between keeps the edit."""
    from services import start_times
    with app.app_context():
        db = database.get_db()
        r = db.execute("SELECT id, startDate, startDateLocal FROM Activity WHERE id='imp_1'").fetchone()
        assert not start_times._edited(db, r)
        db.execute("UPDATE Activity SET startDateLocal='2026-05-09T08:00:00' WHERE id='imp_1'")
        assert start_times._edited(db, r)


def test_the_sync_buttons_wait_for_them(app, client, monkeypatch):
    from services import garmin
    monkeypatch.setattr(garmin, 'connected', lambda s: True)
    monkeypatch.setattr(garmin, 'sync_garmin', lambda *a, **k: pytest.fail('Garmin was asked during the repairs'))
    monkeypatch.setattr('routes.garmin._garmin_on', lambda: True)
    _due(app, 'leadInDone')
    with app.app_context():
        startup_repairs.queue(database.get_db())
    for url in ('/sync', '/garmin/sync'):
        r = client.post(url)
        assert r.status_code == 409 and r.get_json()['error'] == startup_repairs.SYNC_LATER
    garmin.SYNC_WAKE.clear()
    assert 'after the update' in client.post('/tasks/run/garmin', follow_redirects=True).get_data(as_text=True) and not garmin.SYNC_WAKE.is_set()
    with app.app_context():
        startup_repairs.settled(database.get_db())
    monkeypatch.setattr(garmin, 'sync_garmin', lambda *a, **k: 14)
    assert client.post('/garmin/sync').get_json() == {'synced': 14}


def test_a_ride_a_duplicate_repair_brings_back_gets_our_name_for_its_sport_at_once(app, monkeypatch):
    def brings_back(db, why):
        db.execute("UPDATE Activity SET sportType='Virtual Ride', type='Virtual Ride' WHERE id='imp_0'")
    repairs = tuple(r._replace(run=brings_back) if r.run is startup_repairs._dup_matching else r for r in startup_repairs.REPAIRS)
    monkeypatch.setattr(startup_repairs, 'REPAIRS', repairs)
    with app.app_context():
        startup_repairs.run(database.get_db())
    assert _one(app, "SELECT sportType FROM Activity WHERE id='imp_0'") == 'VirtualRide'


# ---------- the map summaries (services/tracks.py) that the repairs drop as they change streams ----------

def _drop_summaries(app):
    from services import tracks
    with app.app_context():
        db = database.get_db()
        tracks.fill(db)
        db.execute("DELETE FROM ActivityTrack WHERE activityId IN ('imp_1', 'imp_2')")
        db.commit()


def test_the_heatmap_does_not_wait_for_the_repairs(app, client):
    """It took 147 s on a large database: each batch of summaries that the page made had to wait for the repairs, which write all the time."""
    _drop_summaries(app)
    _due(app, 'leadInDone')
    with app.app_context():
        startup_repairs.queue(database.get_db())
    holder = sqlite3.connect(config.Config.DATABASE, factory=startup_repairs.InTurns)
    try:
        holder.hold(True)                                                       # a repair in the middle of a batch
        start = time.monotonic()
        assert client.get('/heatmap').status_code == 200
        d = client.get('/heatmap/data').get_json()
        assert client.get('/activities').status_code == 200                     # its list of Zwift worlds reads the summaries too
        assert time.monotonic() - start < 5
    finally:
        holder.hold(False)
        holder.close()
    assert d['ids'] == ['imp_0'] and d['left'] == 2                             # what is ready, and how many are not
    assert jobs.run_queued(app) >= 1
    d = client.get('/heatmap/data').get_json()
    assert sorted(d['ids']) == ['imp_0', 'imp_1', 'imp_2'] and d['left'] == 0


def test_the_heatmap_opens_while_something_else_writes(app, client, monkeypatch):
    from services import tracks
    _drop_summaries(app)
    monkeypatch.setattr(tracks, 'PAGE_WAIT_S', 0.3)
    holder = sqlite3.connect(config.Config.DATABASE)
    try:
        holder.execute('BEGIN IMMEDIATE')
        start = time.monotonic()
        d = client.get('/heatmap/data').get_json()
        assert time.monotonic() - start < 5
    finally:
        holder.rollback()
        holder.close()
    assert d['ids'] == ['imp_0'] and d['left'] == 2
    assert client.get('/heatmap/data').get_json()['left'] == 0


def test_a_page_stops_making_summaries_after_its_time(app, monkeypatch):
    from services import tracks
    _drop_summaries(app)
    monkeypatch.setattr(batches.of, '__defaults__', (1,))
    monkeypatch.setattr(tracks, '_BATCH', 1)
    monkeypatch.setattr(tracks, 'PAGE_WAIT_S', 0.2)
    real = tracks._rows
    monkeypatch.setattr(tracks, '_rows', lambda *a: time.sleep(0.25) or real(*a))
    with app.app_context():
        db = database.get_db()
        assert tracks.fill_for_page(db) == 1                                    # one batch, then the time is over
        assert db.execute('PRAGMA busy_timeout').fetchone()[0] == 60000         # as database.connect set it
        assert tracks.fill_for_page(db) == 0
