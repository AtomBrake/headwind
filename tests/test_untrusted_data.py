"""Data that someone else made, and that Headwind must not trust: a linked friend's feed, the contents of a backup, an imported file, an address in a
link. Each is refused, cut or cleaned before it can stop a page, use all the memory, or run as code. Generated data, throwaway databases."""
import io
import json
import os
import pathlib
import sqlite3
import time
import zipfile

import pytest
from flask import Flask

import database
from routes import friends
from services import backup, duplicates, feed_tokens, food_cache, limits, logs, peer_http, segments, streams, tracks, uploads, videos
from tests.test_friend_sync_segments import db, tom      # noqa: F401  (fixtures: two instances, Alex's reads Tom's)

ROOT = pathlib.Path(__file__).resolve().parent.parent


def ride(**kw):
    return {'type': 'ride', 'id': 'r1', 'name': 'Loop', 'sportType': 'Ride', 'startDate': '2026-10-01T09:00:00Z', 'startDateLocal': '2026-10-01T10:00:00',
            'distance': 1000, 'movingTime': 200, 'elapsedTime': 200, 'updatedAt': '2026-10-01', **kw}


# ── A friend's activity ──

@pytest.mark.parametrize('bad', ['{"latlng": [1, 2]}', '{"latlng": {"data": "x"}}', '{"latlng": {"data": [[1, "x"]]}}', '{"latlng": {"data": [[91, 0]]}}',
                                 '{"time": {"data": [NaN]}}', '{"distance": {"data": [1e300]}}', '{"distance": {"data": [[1]]}}', '[1]', 'x', None, 5,
                                 '{"a b": {"data": [1]}}', '[' * 100_000])
def test_streams_that_are_not_streams_are_left_out(bad):
    assert streams.clean(bad) is None


def test_good_streams_stay_and_a_bad_one_goes_alone():
    good = {'time': {'data': [0, 1, None]}, 'latlng': {'data': [[51.5, -0.1], None, [None, None]]}, 'moving': {'data': [True, False]}}
    assert json.loads(streams.clean(json.dumps({**good, 'watts': {'data': ['x']}}))) == good


def test_a_friends_activity_is_stored_clean(db):       # noqa: F811
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Tom')")
    aid, kind = friends._store_ride(db, 1, 2, ride(streams='{"latlng": {"data": [7]}}', startDateLocal='9999-12-31T23:59:59', startLat=500, elapsedTime=1e11,
                                                   sportType=['x']))
    got = db.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()
    assert kind == 'new' and got['startDateLocal'] is None and got['startLat'] is None and not got['elapsedTime'] and got['sportType'] is None
    assert streams.load(db, aid) == {}
    assert tracks.fill(db) >= 1


def test_streams_stored_before_they_were_checked_do_not_stop_the_others(db):       # noqa: F811
    streams.save(db, 'own1', '{"latlng": {"data": [7, 8]}}')
    db.commit()
    tracks.fill(db)
    assert db.execute("SELECT line FROM ActivityTrack WHERE activityId='own1'").fetchone()[0] is None


def test_the_last_day_there_is_has_no_instant_and_no_error():
    row = {'id': 'x', 'startDate': '9999-12-31T23:59:59-05:00', 'startDateLocal': '9999-12-31T23:59:59-05:00', 'elapsedTime': 9, 'movingTime': 9}
    assert duplicates.start_instant(row) is None and duplicates.span(row) is None
    assert duplicates.span({**row, 'startDate': '2026-10-01T09:00:00Z', 'startDateLocal': '2026-10-01T10:00:00', 'elapsedTime': 10 ** 14}) is None


# ── Impossible distances ──

def test_an_impossible_distance_makes_no_millions_of_rows():
    from services import activity_detail, elevation, trail, zwift_routes
    began = time.monotonic()
    assert activity_detail.splits({'distance': {'data': [0, 2e8]}, 'time': {'data': [0, 100]}}, 'swim') == []
    assert len(activity_detail.splits({'distance': {'data': [0, 1000]}, 'time': {'data': [0, 1000]}}, 'swim')) == 10
    assert elevation._sample_track([[0, 0], [1, 1]], [0, 1e9]) == []
    assert trail.clean_line([[(-1) ** i * 80, (-1) ** i * 170] for i in range(1000)]) is None
    assert trail.clean_line([[50, -5], [58, -3]]) is not None
    watopia = [[-11.635 - (i % 2) * 0.05, 166.95] for i in range(3000)]
    world, m, laps = zwift_routes.find(watopia, list(range(3000)))
    assert m < zwift_routes.MAX_TRACK_M and laps == []
    assert time.monotonic() - began < 20


def test_a_track_made_to_start_a_segment_thousands_of_times_is_quick():
    far = 51.5 + 2000 / 111_320
    pts, near_end = [], [[51.5 + 900 / 111_320, -0.1]]
    for i in range(6000):
        pts += [[51.5, -0.1], [51.5 - 0.002, -0.1]]                     # in and out of the start
    pts += [[51.5 + i * 6 / 111_320, -0.1] for i in range(170)] + near_end + [[far, -0.1]]
    s = {'latlng': {'data': pts}, 'time': {'data': list(range(len(pts)))}}
    seg = {'id': 1, 'sport': 'ride', 'startLat': 51.5, 'startLng': -0.1, 'endLat': near_end[0][0], 'endLng': -0.1, 'distanceM': 900, 'polyline': None}
    began = time.monotonic()
    found = segments.match_segment_efforts(s, seg)
    assert [f[0] for f in found] == [150] and time.monotonic() - began < 5


def test_no_more_than_so_many_segments_between_the_same_two_places(db, monkeypatch):       # noqa: F811
    from services import segment_sources
    monkeypatch.setattr(segment_sources, 'MAX_SAME_ENDS', 3)
    for i in range(6):
        bend = (i + 1) * 0.002
        friends._store_segment(db, 1, {'id': i, 'name': f'S{i}', 'startLat': 51.5, 'startLng': -0.1, 'endLat': 51.51, 'endLng': -0.1, 'distanceM': 1200 + i * 200,
                                       'family': 'ride', 'polyline': [[51.5, -0.1], [51.505, -0.1 + bend], [51.51, -0.1]]})
    assert db.execute('SELECT COUNT(*) FROM Segment').fetchone()[0] == 3


# ── A friend's server ──

def test_a_server_that_sends_a_byte_at_a_time_is_cut_off():
    import http.server
    import threading

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                if self.path == '/headers':
                    for _ in range(100):
                        self.wfile.write(b'H')
                        time.sleep(0.1)
                self.send_response(200)
                self.end_headers()
                for _ in range(100):
                    self.wfile.write(b'x')
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, *a): pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}'
    try:
        began = time.monotonic()
        with peer_http.open_peer(url + '/', timeout=(1, 0.6)) as resp:
            assert len(resp.read(1000)) < 50
        with pytest.raises(Exception):
            peer_http.open_peer(url + '/headers', timeout=(1, 0.6))
        assert time.monotonic() - began < 4
    finally:
        server.shutdown()
        server.server_close()


def test_shared_foods_are_cleaned_and_photos_come_before_the_write(db, monkeypatch):       # noqa: F811
    from services import shared_foods
    lines = [{'type': 'meta', 'name': ['x']},
             {'type': 'food', 'kind': 'custom', 'key': 'a', 'name': 'A' * 5000, 'kcal100g': 'many', 'imageUrl': 'local:../../x.jpg'},
             {'type': 'food', 'kind': 'custom', 'key': 'b', 'name': 'B', 'kcal100g': 50, 'imageUrl': 'local:' + 'a' * 40 + '.jpg'}, {'type': 'end'}]
    seen = []

    def get(friend, path, timeout=30):
        seen.append((path, db.in_transaction))
        return io.BytesIO('\n'.join(map(json.dumps, lines)).encode() if path.endswith('feed') else b'\xff\xd8\xffphoto')
    monkeypatch.setattr(shared_foods, '_get', get)
    monkeypatch.setattr(food_cache, '_path', None)
    friend = db.execute('SELECT * FROM Friend').fetchone()
    assert shared_foods.sync_friend(friend) == (2, None)
    assert [p for p, _ in seen] == ['/api/foods-feed', '/api/food-image/' + 'a' * 40 + '.jpg'] and not any(busy for _, busy in seen)
    a, b = db.execute('SELECT * FROM SharedFood ORDER BY key').fetchall()
    assert len(a['name']) == 300 and a['kcal100g'] is None and a['imageUrl'] is None
    assert b['kcal100g'] == 50 and food_cache.is_local(b['imageUrl'])
    monkeypatch.setattr(food_cache, '_path', None)


@pytest.mark.parametrize('url,ok', [('https://images.openfoodfacts.org/a.jpg', True), ('https://evil.example\\.openfoodfacts.org/a', False),
                                    ('https://x@evil.example/.openfoodfacts.org/', False), ('https://evil.example\n.openfoodfacts.org/', False),
                                    ('http://images.openfoodfacts.org/a.jpg', False), ('https://openfoodfacts.org.evil.example/a', False), (None, False)])
def test_only_plain_addresses_of_the_picture_hosts(url, ok):
    assert food_cache.image_allowed(url) is ok


# ── The log and the sign-in page ──

def test_a_long_word_is_redacted_quickly_and_a_password_still_goes():
    began = time.monotonic()
    logs.redact('a' * 50_000)
    assert time.monotonic() - began < 1
    assert 'hunter22' not in logs.redact('garminPassword=hunter22 x') and 'hunter22' not in logs.redact('{"X-Api-Key": "hunter22"}')


def test_an_address_makes_one_short_line():
    app = Flask(__name__)
    with app.test_request_context('/x%0A2026-10-01%20ERROR%20forged?q=' + 'a' * 5000):
        said = logs.asked()
    assert '\n' not in said and '\\x0a' in said and len(said) < 400


@pytest.mark.parametrize('to', ['/\t/evil.example', '/\n/evil.example', '//evil.example', '/\\evil.example', 'https://evil.example', '/\r/evil.example'])
def test_the_sign_in_goes_nowhere_else(to):
    from routes import login
    app = Flask(__name__)
    app.add_url_rule('/dashboard', 'dashboard.dashboard', lambda: '')
    with app.test_request_context('/login', query_string={'next': to}):
        assert 'evil' not in login._next()
    with app.test_request_context('/login', query_string={'next': '/activities?page=2'}):
        assert login._next() == '/activities?page=2'


# ── Files ──

def test_odd_gpx_text_is_read_quickly():
    began = time.monotonic()
    for body in (b'<trkpt ' * 20_000, b'<trkpt><time>' + b' ' * 200_000, b'<trkpt><time>' * 20_000, b'<trkpt>' + b'a.' * 100_000):
        uploads._no_time(b'<?xml version="1.0"?><gpx>' + body)
    assert time.monotonic() - began < 3


@pytest.mark.parametrize('times,same', [(('2026-10-01T09:00:00Z', '2026-10-01T09:00:00Z'), True), (('2026-10-01T09:00:00Z', '2026-10-01T09:00:09Z'), False)])
def test_a_track_of_one_moment_is_still_found(times, same):
    pts = ''.join(f'<g:trkpt lat="1" lon="2"><g:ele>3</g:ele><g:time> {t} </g:time></g:trkpt>' for t in times)
    assert uploads._no_time(f'<?xml version="1.0"?><gpx xmlns:g="x"><trkpt lat="1" lon="1"/><time>2001-01-01T00:00:00Z</time>{pts}</gpx>'.encode()) is same


def test_a_video_that_names_one_part_many_times_is_written_once():
    class F(io.BytesIO):
        wrote = 0

        def write(self, b):
            self.wrote += len(b)
            return super().write(b)
    f = F(b'x' * 1000)
    videos._zero(f, [(100, 300)] * 5000 + [(200, 300), (950, 100), (50, 10)], [(100, 600), (700, 1000)])
    assert f.wrote == 400 and f.getvalue() == b'x' * 100 + bytes(400) + b'x' * 500


def test_a_csv_in_a_zip_is_held_to_a_size(monkeypatch):
    monkeypatch.setattr(limits, 'MAX_CSV_BYTES', 1000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('a.csv', 'x' * 5000)
        z.writestr('b.csv', '\ufeffA,B\n1,2\n'.encode())
    with zipfile.ZipFile(buf) as z:
        with pytest.raises(limits.LimitExceeded):
            limits.zip_csv(z, 'a.csv')
        assert limits.zip_csv(z, 'b.csv').read() == 'A,B\n1,2\n'


# ── A backup ──

def _database(path, fill=lambda d: None):
    app = Flask(str(path))
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        fill(d)
        d.commit()
    return str(path)


def _phone(d, name, token, revoked=None):
    d.execute('INSERT INTO DeviceToken (name, tokenHash, revokedAt) VALUES (?,?,?)', [name, feed_tokens.hash_of(token), revoked])


def test_code_in_a_backup_does_not_come_with_it(tmp_path):
    path = _database(tmp_path / 'b.db')
    with sqlite3.connect(path) as c:
        ours = set(c.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger', 'view')"))
        c.execute('CREATE TRIGGER planted AFTER INSERT ON WebSession BEGIN DELETE FROM Activity; END')
        c.execute('CREATE VIEW "a ""view" AS SELECT 1')
        c.execute('DROP TRIGGER ActivityStream_gone')
        c.execute('CREATE TRIGGER ActivityStream_gone AFTER DELETE ON Activity BEGIN DELETE FROM Rider; END')
    c.close()
    backup.prepare(path)
    c = sqlite3.connect(path)
    assert set(c.execute("SELECT name FROM sqlite_master WHERE type IN ('trigger', 'view')")) == ours
    assert 'ActivityStream WHERE' in c.execute("SELECT sql FROM sqlite_master WHERE name='ActivityStream_gone'").fetchone()[0]
    c.close()


def test_what_was_revoked_stays_revoked_after_a_restore(tmp_path):
    old = _database(tmp_path / 'old.db', lambda d: (_phone(d, 'Lost', 'p1'), _phone(d, 'Kept', 'p2')))

    def now(d):
        _phone(d, 'Lost', 'p1', '2026-12-01')
        _phone(d, 'Kept', 'p2')
        _phone(d, 'New', 'p3')
        d.execute("INSERT INTO FeedToken (name, tokenHash, friendId) VALUES ('Sam', 'h', 7)")
    live = _database(tmp_path / 'live.db', now)
    backup.prepare(old)
    backup.apply(live, old, {}, str(tmp_path / 'av'))
    c = sqlite3.connect(live)
    assert c.execute('SELECT name, revokedAt IS NULL FROM DeviceToken ORDER BY id').fetchall() == [('Lost', 0), ('Kept', 1), ('New', 1)]
    assert c.execute('SELECT name, friendId FROM FeedToken').fetchall() == [('Sam', None)]
    c.close()


def test_on_a_new_server_the_phones_of_the_backup_work(tmp_path):
    old = _database(tmp_path / 'old.db', lambda d: _phone(d, 'Mine', 'p1'))
    live = _database(tmp_path / 'live.db')
    backup.prepare(old)
    backup.apply(live, old, {}, str(tmp_path / 'av'))
    c = sqlite3.connect(live)
    assert c.execute('SELECT name FROM DeviceToken').fetchall() == [('Mine',)]
    c.close()


def test_a_zip_much_larger_inside_is_refused(monkeypatch):
    from werkzeug.datastructures import FileStorage
    monkeypatch.setattr(backup, 'GROWTH_FREE', 0)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('headwind.db', b'0' * 5_000_000)
    buf.seek(0)
    with pytest.raises(backup.BackupError, match='too large for its size'):
        backup.stage_upload(FileStorage(buf, 'b.zip'))


def test_a_name_in_the_database_is_no_way_out_of_a_folder(tmp_path):
    from services import downloads, originals
    (tmp_path / 'originals').mkdir()
    for name in ('secret.txt', 'originals/a.fit.gz', '.upload-x'):
        (tmp_path / name).write_text('x', encoding='utf-8')
    assert originals._remove(str(tmp_path / 'originals'), ['../secret.txt', str(tmp_path / 'secret.txt'), None, 'a.fit.gz']) == 1
    downloads._remove({'progress': {'path': str(tmp_path / 'secret.txt')}}, str(tmp_path / 't.db'))
    assert (tmp_path / 'secret.txt').exists() and not (tmp_path / 'originals' / 'a.fit.gz').exists()


# ── Challenges and codes ──

def test_a_friend_who_says_a_challenge_is_theirs_does_not_change_it(db):       # noqa: F811
    from services import challenges
    db.execute("INSERT INTO Friend (id, name, url, token) VALUES (2, 'Sam', 'https://sam.example', 's')")
    line = {'uid': 'a' * 24, 'name': 'October', 'metric': 'climb', 'sport': 'ride', 'startDate': '2026-10-01', 'endDate': '2026-10-31', 'creator': 'Tom', 'own': True}
    assert challenges.store_from_friend(db, 1, line, 1)
    db.execute('UPDATE Challenge SET joined=1')
    challenges.store_from_friend(db, 2, {**line, 'name': 'Changed', 'creator': 'Sam', 'endDate': '2026-12-31'}, 1)
    assert tuple(db.execute('SELECT name, endDate FROM Challenge').fetchone()) == ('October', '2026-10-31')
    challenges.store_from_friend(db, 1, {**line, 'name': 'Autumn'}, 1)
    assert db.execute('SELECT name FROM Challenge').fetchone()[0] == 'Autumn'


def test_the_codes_a_phone_made_stop_with_it(db):       # noqa: F811
    from services import device_auth, friend_codes
    _phone(db, 'Phone', 'p1')
    phone = db.execute('SELECT id FROM DeviceToken').fetchone()[0]
    used, unused, web = (friend_codes.create(db, n, {'shareActivities': 1}, d)[1] for n, d in (('Sam', phone), ('Jo', phone), ('Max', None)))
    db.execute("UPDATE FeedToken SET lastUsedAt='2026-10-01 10:00:00', pending=0 WHERE id=?", [used])
    assert device_auth.revoke(phone) == 1

    def state(i):
        return tuple(db.execute('SELECT paused, pausedBy, revokedAt IS NOT NULL FROM FeedToken WHERE id=?', [i]).fetchone())
    assert (state(used), state(unused), state(web)) == ((1, 'phone', 0), (0, None, 1), (0, None, 0))
    feed_tokens.resume(used)
    assert state(used) == (0, None, 0)


# ── Pages and the image ──

@pytest.mark.guard
def test_ids_in_handlers_go_through_handler_text():
    import re
    for f in (ROOT / 'templates').rglob('*.html'):
        for h in re.findall(r'data-(?:click|change|input|submit|keydown|error)="([^"]*)"', f.read_text(encoding='utf-8')):
            for value in re.findall(r"'\{\{(.*?)\}\}'", h):
                assert 'handler_text' in value or re.search(r'\bwhich\b', value), f'{f.name}: {value.strip()} in a handler without handler_text'


@pytest.mark.guard
def test_nothing_private_goes_into_the_image():
    kept_out = (ROOT / '.dockerignore').read_text(encoding='utf-8').splitlines()
    for name in ('.env', '.secrets_key', '.secret_key', 'foodimg/', 'bikeimg/', 'rideimg/', 'originals/', 'demo/.env', 'demo/publish.env'):
        assert name in kept_out


@pytest.mark.guard
def test_only_the_image_job_can_write_packages():
    text = (ROOT / '.github' / 'workflows' / 'docker.yml').read_text(encoding='utf-8')
    top, jobs_ = text.split('\njobs:\n')
    assert 'packages: write' not in top
    assert 'packages: write' in jobs_.split('\n  image:\n')[1].split('\n  release:\n')[0] and jobs_.count('packages: write') == 1
