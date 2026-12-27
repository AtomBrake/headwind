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


def pills(client):
    return [i for i in client.get('/tasks/background').get_json()['items'] if i['id'].startswith('bulk:')]


def pill(client):
    return next(iter(pills(client)), None)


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
    assert f'Deleting {N} activities: 0 of {N} complete.' in client.get('/settings/status').get_data(as_text=True)
    assert run(client) == 1
    assert left(client) == 0 and client.pushed == [False]               # Home Assistant told once
    p = pill(client)
    assert (p['state'], p['text']) == ('done', f'✓ Deleted {N} activities.')
    assert f'Deleted {N} activities.' in client.get('/settings/status').get_data(as_text=True)
    r = client.get(p['url'])                                            # back to the list, saying what was done, once
    assert r.headers['Location'].endswith('/activities?q=ride') and flashes(client) == [f'Deleted {N} activities.']
    assert pill(client) is None


def test_the_pill_can_be_dismissed(client):
    delete(client)
    client.post('/tasks/background/dismiss', data={'id': pill(client)['id']})
    assert pill(client)['state'] == 'running'                           # not while it runs
    run(client)
    client.post('/tasks/background/dismiss', data={'id': pill(client)['id']})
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
    assert p['state'] == 'failed' and f'stopped after approximately 4 of {N}: disk full' in p['text']


def test_a_restart_cuts_one_short_and_the_pill_says_so(client):
    delete(client)
    with client.application.app_context():
        db = database.get_db()
        jobs.claim(db)
        jobs.fail_orphans(db)
    assert pill(client)['state'] == 'failed' and 'stopped when Headwind restarted' in pill(client)['text']


def test_many_change_to_their_other_recording_in_the_background(client):
    from services import duplicates
    with client.application.app_context():
        db = database.get_db()
        for i in IDS:
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime) "
                       "SELECT 'o' || id, 'Ride', 'Ride', 1, startDateLocal, 20000, 3600, 3600 FROM Activity WHERE id=?", [i])
            duplicates.park(db, 'o' + i, i, 'Kept the better one.')
        db.commit()
    client.post('/activities/bulk', data={'action': 'recording', 'id': IDS})
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE id LIKE 'o%'") == [(0,)]
    assert pill(client)['text'] == f'Changing to the other recording for {N} activities · 0 / {N}'
    run(client)
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE id LIKE 'o%'") == [(N,)] and left(client) == N
    assert pill(client)['text'] == f'✓ Changed to the other recording for {N} activities.'


def change(client, sport, ids=IDS):
    client.post('/activities/bulk', data={'action': 'sport', 'sport': sport, 'id': ids})


def claim(client):
    with client.application.app_context():
        return (jobs.claim(database.get_db()) or {}).get('kind')


def test_a_second_waits_its_turn_and_they_are_made_in_order(client):
    change(client, 'GravelRide')
    change(client, 'MountainBikeRide')
    assert 'after a change to many activities' in flashes(client)[1]
    assert claim(client) == bulk_jobs.KIND and claim(client) is None        # never two at once
    label = f'Changing the type of {N} activities'
    assert [p['text'] for p in pills(client)] == [f'{label} · 0 / {N} · 1 more waiting']      # one pill: the header has no room for each
    assert f'{label}: waiting for a change to many activities.' in client.get('/settings/status').get_data(as_text=True)
    with client.application.app_context():
        database.get_db().execute("UPDATE Job SET state='queued'").connection.commit()
    assert run(client) == 2
    assert q(client, 'SELECT DISTINCT sportType FROM Activity') == [('MountainBikeRide',)]
    [p] = pills(client)                                                 # each says what it did, one after another
    assert p['state'] == 'done' and p['text'].startswith('(1 of 2) ✓ Changed the type of')
    client.get(p['url'])
    [after] = pills(client)
    assert after['id'] != p['id'] and after['text'].startswith('✓ Changed the type of')


def test_a_few_that_a_waiting_change_has_go_after_it(client):
    change(client, 'GravelRide')
    change(client, 'MountainBikeRide', ['r1'])
    client.post('/activities/bulk', data={'action': 'rename', 'name': 'Loop', 'id': ['other']})     # none of the same: at once
    assert run(client) == 2
    assert q(client, "SELECT sportType FROM Activity WHERE id IN ('r0', 'r1') ORDER BY id") == [('GravelRide',), ('MountainBikeRide',)]


def test_one_waits_for_the_import_folder(client):
    with client.application.app_context():
        db = database.get_db()
        held = jobs.hold(db, 'import_folder', also=('import', bulk_jobs.KIND))
    delete(client)
    assert 'after the import folder' in flashes(client)[0]
    assert run(client) == 0 and left(client) == N and pill(client)['text'].endswith('waiting for the import folder')
    with client.application.app_context():
        jobs.finish(database.get_db(), held)
    assert run(client) == 1 and left(client) == 0


def test_an_import_and_a_restore_wait_for_one(client):
    delete(client)
    assert run(client) == 1
    client.post('/activities/bulk', data={'action': 'delete', 'id': [f'x{i}' for i in range(N)]})
    flashes(client)
    client.post('/import/deleted/batch/restore', data={'ids': IDS})
    assert flashes(client) == [f'Restoring {N} activities, after a change to many activities finishes. You can leave this page.']
    assert client.get('/import/deleted/restoring').get_json() == {'state': 'running', 'progress': 'waiting for a change to many activities'}
    import io
    d = client.post('/import/upload', data={'zipfile': (io.BytesIO(b'<gpx/>'), 'a.gpx'), 'riderId': '1'}).get_json()
    assert d['job'] and d['waiting'] == 'a change to many activities'
    assert client.get('/import/status').get_json()['waiting'] == 'a change to many activities'
    items = {i['id']: i['text'] for i in client.get('/tasks/background').get_json()['items']}
    assert items['import'] == 'Import · waiting for a change to many activities'
    assert claim(client) == bulk_jobs.KIND and claim(client) is None
    with client.application.app_context():
        database.get_db().execute("UPDATE Job SET state='queued' WHERE state='running'").connection.commit()
    assert run(client) >= 3 and left(client) == N


def test_renames_are_done_at_once_however_many(client):
    client.post('/activities/bulk', data={'action': 'rename', 'name': 'Loop', 'id': IDS})
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE name='Loop'") == [(N,)] and run(client) == 0


def test_a_change_that_cannot_be_made_is_refused_before_it_is_queued(client):
    client.post('/activities/bulk', data={'action': 'sport', 'sport': 'Quidditch', 'id': IDS})
    assert flashes(client)[0].startswith('select one of') and run(client) == 0


def test_the_type_of_every_result_says_what_was_that_already(client):
    client.post('/activities/bulk-sport', data={'sport': 'GravelRide', 'ids': 'r0,r1'})
    flashes(client)
    client.post('/activities/bulk-sport', data={'sport': 'GravelRide', 'ids': ','.join(IDS), 'back': '/activities'})
    assert run(client) == 1
    assert q(client, "SELECT COUNT(*) FROM Activity WHERE sportType='GravelRide'") == [(N,)]
    assert pill(client)['text'] == f'✓ Changed the type of {N - 2} activities. 2 were already correct.'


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
    assert p['text'] == f'✓ Headwind kept the recorded heights on 0 activities. {N} already had an answer.'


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
