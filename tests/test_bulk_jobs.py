"""Changes to many activities made by the worker (services/bulk_jobs.py): what waits and what's queued, the pill and the Tasks page while it runs
and after, a job cut short, and keeping off an import. Full app, throwaway DB; the tests run the queue as the worker would."""
import pytest

import app as app_module
import config
import database
from services import bulk_jobs, credentials, jobs, sanity

N = bulk_jobs.INLINE + 2
IDS = [f'r{i}' for i in range(N)]


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    pushed = []
    monkeypatch.setattr('services.mqtt.push_later', lambda nutrition_only=False: pushed.append(nutrition_only))
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        for i in IDS:
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime) "
                       "VALUES (?, 'Ride', 'Ride', 1, ?, 20, 3600, 3600)", [i, f'2026-07-{int(i[1:]) + 1:02d}T08:00:00'])
            sanity.flag(db, i)                                          # a blip: 20 m long
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'], s['av'] = True, av
    c.pushed = pushed
    return c


def q(client, sql, args=()):
    with client.application.app_context():
        return [tuple(r) for r in database.get_db().execute(sql, args).fetchall()]


def left(client):
    return q(client, 'SELECT COUNT(*) FROM Activity')[0][0]


def flashes(client):
    with client.session_transaction() as s:
        return [m for _, m in s.pop('_flashes', [])]


def pill(client):
    return next((i for i in client.get('/tasks/background').get_json()['items'] if i['id'] == 'bulk'), None)


def delete(client, ids=IDS):
    return client.post('/activities/bulk', data={'action': 'delete', 'id': ids, 'back': '/activities?q=ride'})


def run(client):
    return jobs.run_queued(client.application)


def test_a_few_are_done_while_the_page_waits(client):
    delete(client, IDS[:bulk_jobs.INLINE])
    assert left(client) == 2 and flashes(client) == ['Deleted 10 activities.']
    assert pill(client) is None and run(client) == 0


def test_many_are_queued_followed_and_reported(client):
    r = delete(client)
    assert r.status_code == 302 and r.headers['Location'].endswith('/activities?q=ride')
    assert left(client) == N                                            # nothing yet: the page didn't wait
    assert flashes(client)[0].startswith(f'Deleting {N} activities. ')
    p = pill(client)
    assert (p['state'], p['text'], p['pct']) == ('running', f'Deleting {N} activities · 0 / {N}', 0)
    assert f'Deleting {N} activities: 0 of {N} done.' in client.get('/tasks').get_data(as_text=True)
    assert run(client) == 1
    assert left(client) == 0 and client.pushed == [False]               # Home Assistant told once
    p = pill(client)
    assert (p['state'], p['text']) == ('done', f'✓ Deleted {N} activities.')
    assert f'Deleted {N} activities.' in client.get('/tasks').get_data(as_text=True)
    r = client.get(p['url'])                                            # back to the list, saying what was done, once
    assert r.headers['Location'].endswith('/activities?q=ride') and flashes(client) == [f'Deleted {N} activities.']
    assert pill(client) is None


def test_the_pill_can_be_dismissed(client):
    delete(client)
    client.post('/tasks/background/dismiss', data={'id': 'bulk'})
    assert pill(client)['state'] == 'running'                           # not while it runs
    run(client)
    client.post('/tasks/background/dismiss', data={'id': 'bulk'})
    assert pill(client) is None


def test_a_slow_delete_is_one_bunch_in_recently_deleted(client, monkeypatch):
    from services import duplicates, recently_deleted
    real, n = duplicates.delete_activity, []

    def slow(db, act_id, **kw):                                         # each a minute after the last
        real(db, act_id, **kw)
        n.append(act_id)
        db.execute("UPDATE ActivityDuplicate SET parkedAt=datetime('now', ?) WHERE id=?", [f'+{len(n)} minutes', act_id])
    monkeypatch.setattr(duplicates, 'delete_activity', slow)
    delete(client)
    run(client)
    with client.application.app_context():
        [bunch] = recently_deleted.batches(recently_deleted.listing(database.get_db()))
    assert len(bunch['items']) == N


def test_one_that_fails_keeps_what_it_did_and_says_where_it_stopped(client, monkeypatch):
    from services import duplicates
    real = duplicates.delete_activity

    def breaks(db, act_id, **kw):
        real(db, act_id, **kw)
        if act_id == 'r4':
            raise RuntimeError('disk full')
    monkeypatch.setattr(duplicates, 'delete_activity', breaks)
    delete(client)
    run(client)
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE id IN ('r0','r1','r2','r3')") == [(0,)]
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE id='r4'") == [(1,)]       # half done: put back
    p = pill(client)
    assert p['state'] == 'failed' and f'stopped after about 4 of {N}: disk full' in p['text']


def test_a_restart_cuts_one_short_and_the_pill_says_so(client):
    delete(client)
    with client.application.app_context():
        db = database.get_db()
        jobs.claim(db)
        jobs.fail_orphans(db)
    assert pill(client)['state'] == 'failed' and 'stopped when Headwind restarted' in pill(client)['text']


def test_one_at_a_time_and_not_with_an_import(client):
    delete(client)
    flashes(client)
    delete(client)
    assert 'Another change to many activities' in flashes(client)[0]
    assert 'Many activities are being changed' in client.post('/import/strava-export/1/again').get_json()['error']
    run(client)
    with client.application.app_context():
        db = database.get_db()
        assert jobs.hold(db, 'import_folder', also=('import', bulk_jobs.KIND))
    client.post('/activities/bulk', data={'action': 'sport', 'sport': 'Run', 'id': [f'x{i}' for i in range(N)]})
    assert flashes(client) == ['An import is running: try this again when it has finished.']


def test_renames_are_done_at_once_however_many(client):
    client.post('/activities/bulk', data={'action': 'rename', 'name': 'Loop', 'id': IDS})
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE name='Loop'") == [(N,)] and run(client) == 0


def test_a_change_that_cannot_be_made_is_refused_before_it_is_queued(client):
    client.post('/activities/bulk', data={'action': 'sport', 'sport': 'Quidditch', 'id': IDS})
    assert flashes(client)[0].startswith('pick one of') and run(client) == 0


def test_the_type_of_every_result_says_what_was_that_already(client):
    client.post('/activities/bulk-sport', data={'sport': 'GravelRide', 'ids': 'r0,r1'})
    flashes(client)
    client.post('/activities/bulk-sport', data={'sport': 'GravelRide', 'ids': ','.join(IDS), 'back': '/activities'})
    assert run(client) == 1
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE sportType='GravelRide'") == [(N,)]
    assert pill(client)['text'] == f'✓ Changed the type of {N - 2} activities. 2 were that already.'


def test_blips_go_in_the_background_too(client):
    client.post('/activities/flagged/delete-blips')
    assert run(client) == 1 and left(client) == 0
    assert q(client, "SELECT DISTINCT reason FROM ActivityDuplicate WHERE status='deleted'") == [('blips',)]


def test_the_same_answer_for_many(client):
    client.post('/checks/looks_wrong/keep', data={'id': IDS, 'back': '/activities?check=looks_wrong'})
    assert q(client, 'SELECT COUNT(*) FROM Activity WHERE flagDismissed=1') == [(0,)]
    assert run(client) == 1
    assert q(client, 'SELECT COUNT(*) FROM Activity WHERE flagDismissed=1') == [(N,)]
    assert pill(client)['text'] == f"✓ It's right: {N} activities."


def test_the_import_pages_climbs(client):
    client.post('/import/elevation/answer', data={'how': 'keep', 'id': IDS})
    assert pill(client)['text'] == f'Keeping what was recorded on {N} activities · 0 / {N}'
    run(client)
    p = pill(client)                                                    # none was waiting
    assert p['text'] == f'✓ Kept what was recorded on 0 activities. {N} had been answered already.'


def test_everything_deleted_in_garmin(client):
    with client.application.app_context():
        db = database.get_db()
        for i in IDS:
            db.execute("INSERT INTO GarminChange (activityId, garminId, kind, status) VALUES (?, ?, 'deleted', 'pending')", [i, i[1:]])
        db.commit()
    client.post('/garmin/changes/deleted/delete')
    assert left(client) == N
    run(client)
    assert left(client) == 0 and pill(client)['text'] == f'✓ Deleted {N} activities.'
