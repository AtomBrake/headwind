"""Logging for fault finding (services/logs.py, services/diagnostics.py): a log file beside the database, an id on every request's lines and its
error page, secrets kept out, background runs tied to their lines, and the diagnostics zip. Full app, throwaway DB."""
import io
import json
import logging
import zipfile

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import credentials, logs, tasks


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("UPDATE Settings SET garminEmail='tom@example.com', garminPassword='hunter2', claudeKey='sk-ant-abcdefghijklmnopqrstuvwx', "
                   "heightCm=180, units='imperial', garminLastError='login failed for tom@example.com' WHERE id=1")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.commit()
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.delenv('LOG_FORMAT', raising=False)
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()

    @a.route('/boom')
    def boom():
        raise RuntimeError('kaboom token=abc123')

    @a.route('/api/v1/boom')
    def api_boom():
        raise RuntimeError('kaboom')

    yield a
    logs.setup()                                        # back to stderr only, so later tests don't write into this tmp folder


@pytest.fixture
def client(app):
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _log_text():
    for h in logging.getLogger().handlers:
        h.flush()
    return open(logs.file_path(), encoding='utf-8').read()


def test_the_log_file_sits_beside_the_database(app, tmp_path):
    assert logs.file_path() == str(tmp_path / 'logs' / 'headwind.log')
    assert 'Headwind' in _log_text() and 'starting' in _log_text()


def test_log_dir_off_means_no_file(tmp_path, monkeypatch):
    monkeypatch.setenv('LOG_DIR', 'off')
    logs.setup(str(tmp_path / 'x.db'))
    assert logs.file_path() is None and logs.files() == []
    monkeypatch.delenv('LOG_DIR')
    logs.setup()


def test_every_response_carries_a_request_id_and_actions_are_logged(client):
    r = client.post('/tasks/run/history')
    rid = r.headers['X-Request-Id']
    assert len(rid) == 8
    assert f'[{rid}] headwind.request: POST /tasks/run/history → 302' in _log_text()
    assert client.get('/settings/status').headers['X-Request-Id'] != rid


def test_an_unhandled_error_is_logged_with_its_id_and_quoted_on_the_page(client):
    r = client.get('/boom')
    assert r.status_code == 500
    rid = r.headers['X-Request-Id']
    html = r.get_data(as_text=True)
    assert rid in html and 'Download diagnostics' in html and 'kaboom' not in html     # the user gets the id, not the exception
    text = _log_text()
    assert f'[{rid}] headwind.error: Unhandled error in GET /boom (endpoint boom)' in text
    assert 'Traceback' in text and 'RuntimeError: kaboom token=***' in text and 'abc123' not in text


def test_an_api_error_answers_json_with_the_id(client):
    r = client.get('/api/v1/boom')
    assert r.status_code == 500 and r.get_json()['request_id'] == r.headers['X-Request-Id']


def test_not_found_is_still_a_plain_404(client):
    assert client.get('/no-such-page').status_code == 404


def test_secrets_are_blanked_in_log_lines():
    assert logs.redact('garminPassword=hunter2 ok') == 'garminPassword=*** ok'
    assert logs.redact('{"claudeKey": "sk-ant-abcdefghijklmnopqrstu"}') == '{"claudeKey": "***"}'
    assert 'hw_abcdefghijklmnopqrstuv' not in logs.redact('Authorization: Bearer hw_abcdefghijklmnopqrstuv')
    assert logs.redact('feed sent hwf_abcdefghijklmnopqrstuv ok') == 'feed sent hwf_*** ok'
    assert logs.redact('GET /data/2.5/onecall?lat=1&appid=deadbeef') == 'GET /data/2.5/onecall?lat=1&appid=***'
    assert logs.redact('used 1200 tokens in 3s') == 'used 1200 tokens in 3s'


def test_the_diagnostics_hide_what_an_older_log_file_has(app, tmp_path, monkeypatch):
    import zipfile

    from services import diagnostics
    old = tmp_path / 'headwind.log.1'
    old.write_text(f"GET /live/hwl_{'A' * 32} → 200\nGET /share/hws_{'B' * 32} → 200\n", encoding='utf-8')
    monkeypatch.setattr(logs, 'files', lambda: [str(old)])
    with app.app_context():
        import database
        made = zipfile.ZipFile(io.BytesIO(diagnostics.build_zip(database.get_db(), app.config['DATABASE'])))
    assert made.read('logs/headwind.log.1').decode() == 'GET /live/hwl_*** → 200\nGET /share/hws_*** → 200\n'


def test_the_generated_password_reaches_the_console_but_never_the_file(app):
    console = io.StringIO()
    stream = next(h for h in logging.getLogger().handlers if type(h) is logging.StreamHandler)
    old = stream.setStream(console)
    try:
        logging.getLogger('services.credentials').warning('password: %s', 'S3cretPw', extra={'console_only': True})
    finally:
        stream.setStream(old)
    assert 'S3cretPw' not in _log_text()
    assert 'password: S3cretPw' in console.getvalue()


def test_outbound_calls_are_timed_without_their_query_string(app, monkeypatch):
    monkeypatch.setenv('LOG_LEVEL', 'DEBUG')
    logs.setup(app.config['DATABASE'])
    import requests
    from requests.adapters import HTTPAdapter

    class _Fake(HTTPAdapter):
        def send(self, request, **kw):
            r = requests.Response()
            r.status_code, r.url, r.request = 503, request.url, request
            return r

    s = requests.Session()
    s.mount('https://', _Fake())
    s.get('https://api.open-meteo.com/v1/forecast?latitude=1&apikey=zzz')
    text = _log_text()
    assert 'weather GET api.open-meteo.com/v1/forecast → 503 in' in text and 'zzz' not in text


def test_a_background_run_tags_its_lines_and_the_tasks_page_points_at_them(app, client):
    with app.app_context():
        db = database.get_db()
        row = tasks.start(db, 'friend_sync', 'Friend sync')
        assert logs.current_id() == f't{row}'
        logging.getLogger('routes.friends').warning('friend unreachable')
        tasks.finish(db, row, None, 'Bob: timed out')
        assert logs.current_id() is None
        assert db.execute('SELECT logId FROM TaskLog WHERE id=?', [row]).fetchone()[0] == f't{row}'
    text = _log_text()
    assert f'[t{row}] routes.friends: friend unreachable' in text and f'[t{row}] services.tasks: Friend sync failed: Bob: timed out' in text
    assert f'log lines marked <code>[t{row}]</code>' in client.get('/settings/status').get_data(as_text=True)


def test_diagnostics_zip_has_the_logs_and_no_secrets(client):
    r = client.get('/tasks/diagnostics')
    assert r.status_code == 200 and r.mimetype == 'application/zip'
    z = zipfile.ZipFile(io.BytesIO(r.data))
    names = set(z.namelist())
    assert {'about.json', 'settings.json', 'row_counts.json', 'task_log.json', 'logs/headwind.log'} <= names
    blob = b''.join(z.read(n) for n in names).decode()
    for secret in ('hunter2', 'tom@example.com', 'sk-ant-abcdefghijklmnopqrstuvwx'):
        assert secret not in blob
    settings = json.loads(z.read('settings.json'))
    assert settings['garminPassword'] == 'set' and settings['claudeKey'] == 'set' and settings['heightCm'] == 'set'
    assert settings['units'] == 'imperial' and settings['garminLastError'] == 'login failed for <email>'
    assert json.loads(z.read('row_counts.json'))['Rider'] == 1
    assert json.loads(z.read('about.json'))['version']


def test_the_logs_card_reads_the_file_back_newest_first_with_tracebacks(client):
    rid = client.get('/boom').headers['X-Request-Id']
    logging.getLogger('services.weather').warning('weather API slow')
    d = client.get('/tasks/logs').get_json()
    assert d['records'][0]['message'] == 'weather API slow' and d['records'][0]['level'] == 'WARNING'
    err = next(r for r in d['records'] if r['id'] == rid and r['logger'] == 'headwind.error')
    assert err['level'] == 'ERROR' and 'Traceback' in err['detail'] and 'RuntimeError: kaboom token=***' in err['detail']


def test_the_logs_card_filters_by_level_and_by_id(client):
    rid = client.get('/boom').headers['X-Request-Id']
    client.post('/tasks/run/history')
    errors = client.get('/tasks/logs?level=error').get_json()['records']
    assert errors and all(r['level'] in ('ERROR', 'CRITICAL') for r in errors)
    mine = client.get(f'/tasks/logs?q={rid}&level=DEBUG').get_json()['records']
    assert mine and all(r['id'] == rid for r in mine)
    assert {r['logger'] for r in mine} == {'headwind.error', 'headwind.request'}     # the traceback and the request's own line
    few = client.get('/tasks/logs?limit=1').get_json()
    assert len(few['records']) == 1 and few['more']


def test_the_logs_card_links_the_activities_a_line_names(app, client):
    with app.app_context():
        db = database.get_db()
        for aid, name in (('10000000003', 'Morning Ride'), ('wk_00112233445566aa', 'Watch session')):
            db.execute("INSERT INTO Activity (id, riderId, name, sportType, startDate) VALUES (?, 1, ?, 'Ride', '2026-11-01T08:00:00Z')", [aid, name])
        db.commit()
        from services import duplicates
        duplicates.park(db, '10000000003', 'wk_00112233445566aa', 'a piece of it')
        db.commit()
    logging.getLogger('services.duplicates').warning('Duplicate ride: parked 10000000003, kept wk_00112233445566aa after 1234567890 bytes')
    links = client.get('/tasks/logs').get_json()['links']
    assert links['wk_00112233445566aa'] == {'url': '/activities/wk_00112233445566aa', 'name': 'Watch session'}
    assert links['10000000003'] == {'url': '/activities/wk_00112233445566aa/duplicate/10000000003', 'name': 'Morning Ride'}
    assert '1234567890' not in links                    # a number that is no activity stays text


def test_the_tasks_page_and_error_page_link_to_the_lines(client):
    html = client.get('/settings/status').get_data(as_text=True)
    assert 'id="logs"' in html and 'id="logList"' in html
    r = client.get('/boom')
    assert f'/settings/status?log={r.headers["X-Request-Id"]}#logs' in r.get_data(as_text=True)


def test_reading_json_lines_and_a_mixed_file():
    text = ('2026-10-19 16:13:04,633 INFO [38530cb3] headwind.request: POST /login → 302 in 0.000s\n'
            '{"time": "2026-10-19 16:14:00,000", "level": "ERROR", "id": "ab12cd34", "logger": "x", "message": "bad", "exception": "Traceback ..."}\n'
            '2026-10-19 16:15:00,000 WARNING [-] app: two\nline message\n')
    recs = logs._records(text)
    assert [r['level'] for r in recs] == ['INFO', 'ERROR', 'WARNING']
    assert recs[1]['detail'] == 'Traceback ...' and recs[2]['detail'] == 'line message' and recs[0]['logger'] == 'headwind.request'


def test_an_id_search_is_exact(app):
    with open(logs.file_path(), 'a', encoding='utf-8') as f:
        f.write('2026-10-19 17:01:02,100 INFO [t7] services.tasks: Garmin sync started\n'
                '2026-10-19 17:01:03,100 INFO [t70] services.tasks: Friend sync started\n'
                '2026-10-19 17:01:04,100 INFO [-] app: mentions t7 in passing\n')
    assert [r['message'] for r in logs.read(query='t7')['records']] == ['Garmin sync started']
    assert [r['message'] for r in logs.read(query='[t7]')['records']] == ['Garmin sync started']
    assert len(logs.read(query='sync started')['records']) == 2
