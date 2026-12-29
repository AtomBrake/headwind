"""A backup made and fetched by a script (routes/backup_api.py) with a token that does only that (services/backup_tokens.py). Full app,
throwaway database, no network; the script in docs/BACKUPS.md is run as it's written, against a server on a free port."""
import io
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import zipfile
from pathlib import Path

import pytest

import database
from services import backup, backup_tokens, device_auth, downloads, feed_tokens, jobs, logs
from tests.test_backup_background import _client, _pill, _queued, setup   # noqa: F401  (fixture)

THREAD = threading.Thread              # the fixture swaps it for one that never starts


@pytest.fixture
def app(setup):   # noqa: F811
    return setup[1]


def _token(app, name='NAS'):
    r = _client(app).post('/settings/backup/tokens', data={'name': name})
    assert r.status_code == 200 and r.headers['Cache-Control'] == 'no-store'
    return r.get_json()['token']


def _bearer(token):
    return {'Authorization': f'Bearer {token}'}


def _in(app, fn):
    with app.app_context():
        return fn(database.get_db())


def test_a_script_starts_waits_for_and_fetches_a_backup_that_validates(app, tmp_path):
    c, h = app.test_client(), _bearer(_token(app))
    r = c.post('/api/backup', headers=h)
    assert r.status_code == 202 and r.get_json()['state'] == 'running'
    at = f"/api/backup/{r.get_json()['id']}"
    assert c.get(at, headers=h).get_json()['state'] == 'running'
    early = c.get(f'{at}/file', headers=h)
    assert early.status_code == 409 and early.get_json()['state'] == 'running'
    jobs.run_queued(app)
    s = c.get(at, headers=h).get_json()
    assert s['state'] == 'ready' and s['error'] is None
    r = c.get(f'{at}/file', headers=h)
    assert r.status_code == 200 and len(r.data) == s['size'] and r.headers['Cache-Control'] == 'no-store'
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert backup.SECRETS_KEY not in z.namelist() and 'avatars/rider_1.png' in z.namelist()
    out = tmp_path / 'fetched.db'
    out.write_bytes(z.read('headwind.db'))
    assert backup.validate(str(out)) == 1
    assert 'download:backup' not in _pill(_client(app))          # fetched, so no notice on every page


def test_only_a_backup_token_that_still_works_opens_it(app, monkeypatch):
    from services import token_limit
    monkeypatch.setattr(token_limit._limiter, 'limit', 1000)       # more wrong ones than one address gets in a minute
    good = _token(app)
    c = app.test_client()
    job = c.post('/api/backup', headers=_bearer(good)).get_json()['id']
    jobs.run_queued(app)
    phone, _ = _in(app, lambda db: device_auth.create('iPhone'))

    def feed(db):
        db.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Sam', ?)", [feed_tokens.hash_of(feed_tokens.PREFIX + 'x' * 43)])
        db.commit()
    _in(app, feed)
    revoked = _token(app, 'Old NAS')
    web = _client(app)
    old = _in(app, lambda db: next(t['id'] for t in backup_tokens.listing(db) if t['name'] == 'Old NAS'))
    assert c.get(f'/api/backup/{job}', headers=_bearer(revoked)).status_code == 200
    web.post(f'/settings/backup/tokens/{old}/revoke')

    refused = {'missing': {}, 'empty': _bearer(''), 'wrong': _bearer(good[:-1] + ('A' if good[-1] != 'A' else 'B')), 'revoked': _bearer(revoked),
               "a phone's": _bearer(phone), "a friend's": _bearer(feed_tokens.PREFIX + 'x' * 43),
               'a friend\'s header': {'X-Feed-Token': good}, 'not bearer': {'Authorization': good}}
    for client in (c, web):                                      # a signed-in browser too
        for why, h in refused.items():
            for method, path in (('POST', ''), ('GET', f'/{job}'), ('GET', f'/{job}/file')):
                r = client.open('/api/backup' + path, method=method, headers=h)
                assert r.status_code == 401 and r.get_json()['state'] == 'refused' and r.headers['WWW-Authenticate'] == 'Bearer', (why, path)
    assert c.post(f'/api/backup?token={good}').status_code == 401
    assert _queued(app) == 0                                     # none of them started anything
    assert c.get(f'/api/backup/{job}/file', headers=_bearer(good)).status_code == 200


def test_a_backup_token_opens_nothing_else(app):
    h = _bearer(_token(app))
    c = app.test_client()
    assert c.get('/api/v1/ping', headers=h).status_code == 401
    assert c.get('/api/feed', headers={**h, 'X-Feed-Token': h['Authorization'][7:]}).status_code in (401, 403, 404)
    for path in ('/settings/', '/settings/backup/status', '/settings/backup/download/x.zip'):
        r = c.get(path, headers=h)
        assert r.status_code == 302 and '/login' in r.headers['Location'], path
    assert c.post('/settings/backup/export', headers=h).headers['Location'].endswith('/login')
    assert c.post('/settings/backup/tokens', headers=h).headers['Location'].endswith('/login')


def test_a_second_start_is_refused_whoever_started_the_first(app):
    c, h = app.test_client(), _bearer(_token(app))
    assert c.post('/api/backup', headers=h).status_code == 202
    r = c.post('/api/backup', headers=h)
    assert r.status_code == 409 and r.get_json()['state'] == 'busy' and 'already in progress' in r.get_json()['error'] and 'id' not in r.get_json()
    assert _queued(app) == 1
    jobs.run_queued(app)
    _client(app).post('/settings/backup/export')
    assert c.post('/api/backup', headers=h).status_code == 409 and _queued(app) == 1


def test_two_starts_at_the_same_moment_make_one(app):
    h = _bearer(_token(app))
    together, codes = threading.Barrier(6), []

    def ask():
        c = app.test_client()
        together.wait()
        codes.append(c.post('/api/backup', headers=h).status_code)
    threads = [THREAD(target=ask) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [202] + [409] * 5 and _queued(app) == 1


def test_no_script_gets_the_secrets_key(app):
    c, h = app.test_client(), _bearer(_token(app))
    for how in ({'data': {'secrets': '1'}}, {'query_string': {'secrets': '1'}}):
        r = c.post('/api/backup', headers=h, **how)
        assert r.status_code == 400 and r.get_json()['state'] == 'refused'
    assert _queued(app) == 0
    # nor one made in Settings, with the key or without, by guessing its id
    for form in ({'secrets': '1'}, {}):
        _client(app).post('/settings/backup/export', data=form)
        job = _in(app, lambda db: jobs.last(db, 'download:backup')['id'])
        jobs.run_queued(app)
        assert _in(app, lambda db: downloads.ready(backup.KIND))
        for path in (f'/api/backup/{job}', f'/api/backup/{job}/file'):
            r = c.get(path, headers=h)
            assert r.status_code == 404 and r.get_json()['state'] == 'none'
    with pytest.raises(ValueError):
        backup.start('x', 'y', key='z', script='NAS')


def test_a_newer_backup_replaces_the_scripts_and_a_failed_one_says_why(app, monkeypatch):
    c, h = app.test_client(), _bearer(_token(app))
    told = []
    monkeypatch.setattr(downloads, '_notify', lambda job: told.append(job['state']))
    first = c.post('/api/backup', headers=h).get_json()['id']
    jobs.run_queued(app)
    assert told == []                                            # the script fetches it: no notification every night
    monkeypatch.setattr(backup, 'build', lambda *a, **k: (_ for _ in ()).throw(OSError('No space left on device')))
    second = c.post('/api/backup', headers=h).get_json()['id']
    jobs.run_queued(app)
    assert c.get(f'/api/backup/{first}', headers=h).status_code == 404 and c.get(f'/api/backup/{first}/file', headers=h).status_code == 404
    s = c.get(f'/api/backup/{second}', headers=h).get_json()
    assert s['state'] == 'failed' and 'No space left' in s['error'] and told == ['failed']
    assert c.get(f'/api/backup/{second}/file', headers=h).status_code == 409


def test_the_original_files_can_be_left_out(app):
    c, h = app.test_client(), _bearer(_token(app))
    for data, want in (({}, True), ({'originals': '0'}, False)):
        job = c.post('/api/backup', headers=h, data=data).get_json()['id']
        assert _in(app, lambda db: jobs.get(db, job)['args']['make']['originals']) is want
        jobs.run_queued(app)


def test_a_token_is_shown_once_and_kept_as_a_hash(app):
    token = _token(app, '  NAS <b> ')
    row = _in(app, lambda db: dict(db.execute('SELECT * FROM BackupToken').fetchone()))
    assert token.startswith('hwb_') and token not in str(row) and row['lastUsedAt'] is None
    web = _client(app)
    page = web.get('/settings/backup').get_data(as_text=True)
    assert 'NAS &lt;b&gt;' in page and 'never used' in page and token not in page and row['tokenHash'] not in page
    app.test_client().post('/api/backup', headers=_bearer(token))
    assert 'last used' in web.get('/settings/backup').get_data(as_text=True)
    assert token not in logs.redact(f'x {token} y')


def test_a_restore_keeps_this_servers_tokens_not_the_backups(setup, tmp_path):   # noqa: F811
    path, app = setup
    gone, kept = _token(app, 'Revoked since'), None
    old = str(tmp_path / 'old.db')
    with sqlite3.connect(path) as src, sqlite3.connect(old) as dst:
        src.backup(dst)
    web = _client(app)
    web.post(f"/settings/backup/tokens/{_in(app, lambda db: backup_tokens.listing(db)[0]['id'])}/revoke")
    kept = _token(app, 'Made since')
    backup.prepare(old)
    backup.apply(path, old, {}, str(tmp_path / 'av'))
    c = app.test_client()
    assert c.post('/api/backup', headers=_bearer(gone)).status_code == 401
    assert c.post('/api/backup', headers=_bearer(kept)).status_code == 202


@pytest.mark.skipif(not all(shutil.which(x) for x in ('sh', 'curl')), reason='needs sh and curl')
def test_the_script_in_the_docs_works(app, tmp_path):
    from werkzeug.serving import make_server
    doc = (Path(__file__).parent.parent / 'docs' / 'BACKUPS.md').read_text(encoding='utf-8')
    script = re.sub(r'^   ', '', re.search(r'```sh\n(.*?)```', doc, re.S).group(1), flags=re.M).lstrip()
    server = make_server('127.0.0.1', 0, app)     # not threaded: the fixture's Thread never starts
    script, n = re.subn(r'^url=\S+', f'url=http://127.0.0.1:{server.server_port}', script, flags=re.M)
    assert n == 1
    script = script.replace('wait=10 ', 'wait=1 ').replace('keep=14 ', 'keep=1 ')
    (tmp_path / 'b.sh').write_text(script, encoding='utf-8')
    auth = tmp_path / '.headwind-backup'
    auth.write_text(f'Authorization: Bearer {_token(app)}\n', encoding='utf-8')
    stop = threading.Event()

    def work():
        while not stop.wait(0.2):
            jobs.run_queued(app)

    def run():
        return subprocess.run(['sh', str(tmp_path / 'b.sh')], env={**os.environ, 'HOME': str(tmp_path)}, capture_output=True, encoding='utf-8', timeout=60)
    serving, worker = THREAD(target=server.serve_forever), THREAD(target=work)
    serving.start()
    worker.start()
    try:
        for _ in range(2):                                       # the second leaves only the newest
            r = run()
            assert r.returncode == 0 and r.stdout == r.stderr == '', r.stderr
        made = list((tmp_path / 'headwind-backups').iterdir())
        assert len(made) == 1 and made[0].stat().st_mode & 0o077 == 0
        with open(made[0], 'rb') as f:
            tmp, db, _ = backup.stage_upload(type('Upload', (), {'save': lambda self, to: Path(to).write_bytes(f.read())})())
        try:
            assert backup.validate(db) == 1
        finally:
            shutil.rmtree(tmp)
        stop.set()
        worker.join()
        _client(app).post('/settings/backup/export')             # one being made
        r = run()
        assert r.returncode == 1 and 'already in progress' in r.stderr
        auth.write_text('Authorization: Bearer hwb_wrong\n', encoding='utf-8')
        r = run()
        assert r.returncode == 1 and 'not started' in r.stderr and 'needs a correct backup token' in r.stderr
        assert len(list((tmp_path / 'headwind-backups').iterdir())) == 1
    finally:
        stop.set()
        server.shutdown()
        serving.join()
        worker.join()
        server.server_close()
