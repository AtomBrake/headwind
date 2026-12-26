"""Photos on the activity's map (services/photos.place): pinned by the picture's own GPS position near the track, or by the time it was taken
during the activity, or by hand on the activity page and from the app; and the places of photos brought over from upstream's rewrite.
Throwaway DB, no network."""
import io
import json
import sqlite3
from datetime import datetime

import pytest
from flask import Flask
from PIL import Image

import app as app_module
import config
import database
from services import credentials, logs, photos, streams
from tests.page_data import page_data

# A ride north along longitude -0.1 from 51.50 to 51.56 over an hour, a point a minute: 08:00 to 09:00 in London (BST), 07:00 to 08:00 UTC
TRACK = [[round(51.50 + i * 0.001, 6), -0.1] for i in range(61)]
TIMES = [i * 60 for i in range(61)]


def jpeg(lat=None, lng=None, taken=None, offset=None):
    ex = Image.Exif()
    if lat is not None:
        ex[0x8825] = {1: 'N' if lat >= 0 else 'S', 2: (abs(lat), 0.0, 0.0), 3: 'E' if lng >= 0 else 'W', 4: (abs(lng), 0.0, 0.0)}
    if taken:
        ex[0x8769] = {36867: taken, **({36881: offset} if offset else {})}
    buf = io.BytesIO()
    Image.new('RGB', (40, 30), (10, 200, 30)).save(buf, 'JPEG', exif=ex)
    return buf.getvalue()


def _ride(db, aid, start_utc='2026-10-01T07:00:00', start_local='2026-10-01T08:00:00', track=True):
    db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime) "
               "VALUES (?, 'Morning ride', 'Ride', 1, ?, ?, 6700, 3600, 3600)", [aid, start_utc, start_local])
    if track:
        streams.save(db, aid, {'latlng': {'data': TRACK}, 'time': {'data': TIMES}})


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / 't.db')
    app = Flask('t')
    app.config['DATABASE'] = path
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rider', 1)")
        _ride(d, 'r1')
        _ride(d, 'naive', start_utc='2026-10-01T08:00:00')            # a file whose times had no zone: local time in both
        _ride(d, 'indoor', track=False)
        d.commit()
        _PATH[0] = path
        yield d


_PATH = [None]                                          # the fixture's database file, beside which the photos go


def _row(db, name):
    return db.execute('SELECT lat, lng, placedBy, takenAt FROM ActivityPhoto WHERE filename=?', [name]).fetchone()


def test_its_own_position_near_the_track_pins_it_there(db):
    name = photos.save(db, 'r1', jpeg(51.52, -0.1003), _PATH[0])
    assert tuple(_row(db, name))[:3] == (51.52, -0.1003, 'exif')


def test_a_position_away_from_the_track_isnt_kept(db):
    """A picture taken at home the day before, say: neither pinned nor its position kept."""
    name = photos.save(db, 'r1', jpeg(52.2, 0.12), _PATH[0])
    assert tuple(_row(db, name))[:3] == (None, None, None)


def test_with_no_position_the_time_it_was_taken_finds_its_place_on_the_track(db):
    name = photos.save(db, 'r1', jpeg(taken='2026:10:01 08:30:00', offset='+01:00'), _PATH[0])    # half an hour in
    r = _row(db, name)
    assert (r['lat'], r['lng'], r['placedBy']) == (51.53, -0.1, 'time')
    assert r['takenAt'] == '2026-10-01T08:30:00+01:00'


def test_with_no_offset_the_local_clock_time_is_matched_to_the_local_start(db):
    name = photos.save(db, 'r1', jpeg(taken='2026:10:01 08:15:00'), _PATH[0])
    assert tuple(_row(db, name))[:3] == (51.515, -0.1, 'time')


def test_an_offset_against_a_start_with_no_zone_goes_by_the_clock_time(db):
    name = photos.save(db, 'naive', jpeg(taken='2026:10:01 08:45:00', offset='+01:00'), _PATH[0])
    assert tuple(_row(db, name))[:3] == (51.545, -0.1, 'time')


def test_a_few_minutes_either_side_counts_and_more_doesnt(db):
    before = photos.save(db, 'r1', jpeg(taken='2026:10:01 07:57:00'), _PATH[0])
    after = photos.save(db, 'r1', jpeg(taken='2026:10:01 09:04:00'), _PATH[0])
    later = photos.save(db, 'r1', jpeg(taken='2026:10:01 12:00:00'), _PATH[0])
    assert tuple(_row(db, before))[:3] == (51.5, -0.1, 'time')
    assert tuple(_row(db, after))[:3] == (51.56, -0.1, 'time')
    assert tuple(_row(db, later))[:3] == (None, None, None)
    assert _row(db, later)['takenAt'] == '2026-10-01T12:00:00'


def test_an_activity_with_no_track_pins_nothing(db):
    name = photos.save(db, 'indoor', jpeg(51.52, -0.1, '2026:10:01 08:30:00'), _PATH[0])
    assert tuple(_row(db, name))[:3] == (None, None, None)


def test_what_the_app_read_from_the_original_wins(db):
    name = photos.save(db, 'r1', jpeg(), _PATH[0], taken='2026-10-01T07:40:00Z')
    assert tuple(_row(db, name))[:3] == (51.54, -0.1, 'time')
    name = photos.save(db, 'r1', jpeg(51.52, -0.1), _PATH[0], lat='51.501', lng='-0.1001')
    assert tuple(_row(db, name))[:3] == (51.501, -0.1001, 'exif')


def test_the_saved_picture_keeps_no_exif(db):
    name = photos.save(db, 'r1', jpeg(51.52, -0.1, '2026:10:01 08:30:00', '+01:00'), _PATH[0])
    with Image.open(f"{photos.photo_dir(_PATH[0])}/{name}") as im:
        assert not im.getexif()


def test_placed_by_hand_and_taken_off(db):
    name = photos.save(db, 'r1', jpeg(), _PATH[0])
    pid = db.execute('SELECT id FROM ActivityPhoto WHERE filename=?', [name]).fetchone()[0]
    assert photos.set_place(db, pid, 'r1', 48.8584, 2.2945)
    assert tuple(_row(db, name))[:3] == (48.8584, 2.2945, 'manual')
    assert not photos.set_place(db, pid, 'naive', 1, 1)                  # another activity's
    with pytest.raises(ValueError):
        photos.set_place(db, pid, 'r1', 95, 0)
    assert photos.set_place(db, pid, 'r1', None, None)
    assert tuple(_row(db, name))[:3] == (None, None, None)


# ── The activity page and the app ───────────────────────────────────

class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = str(tmp_path / 'w.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rider', 1)")
        _ride(d, 'r1')
        _ride(d, 'r2')
        photos.save(d, 'r1', jpeg(taken='2026:10:01 08:30:00'), path, caption='Café', position=0)
        photos.save(d, 'r1', jpeg(), path, position=1)
        photos.save(d, 'r2', jpeg(), path)
        d.commit()
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'avatars'))
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(config.Config, 'APP_URL', 'https://h.example')     # the outside address phones pair with
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    c.path = path
    yield c
    logs.setup()


def _pins(client):
    return page_data(client.get('/activities/r1').get_data(as_text=True), 'rideData')['photos']


def test_the_page_pins_its_placed_photos_and_offers_to_place_the_rest(client):
    html = client.get('/activities/r1').get_data(as_text=True)
    pins = page_data(html, 'rideData')['photos']
    assert [(p['caption'], p['lat'], p['lng'], p['placedBy'], p['isVideo']) for p in pins] == [
        ('Café', 51.53, -0.1, 'time', False), ('', None, None, None, False)]
    assert pins[0]['thumb'].endswith('_t.jpg')
    assert html.count('data-click="startPlacing(') == 2 and 'id="photoPlaceBar"' in html


def test_placing_one_on_the_page(client):
    pid = _pins(client)[1]['id']
    r = client.post(f'/activities/r1/photos/{pid}/place', data={'lat': '51.51', 'lng': '-0.11'})
    assert r.status_code == 200 and r.get_json() == {'lat': 51.51, 'lng': -0.11, 'placedBy': 'manual'}
    assert (_pins(client)[1]['lat'], _pins(client)[1]['placedBy']) == (51.51, 'manual')
    assert client.post(f'/activities/r1/photos/{pid}/place').get_json() == {'lat': None, 'lng': None, 'placedBy': None}
    assert client.post(f'/activities/r1/photos/{pid}/place', data={'lat': '51.51'}).status_code == 400
    assert client.post(f'/activities/r1/photos/{pid}/place', data={'lat': 'x', 'lng': '1'}).status_code == 400
    assert client.post(f'/activities/r2/photos/{pid}/place', data={'lat': '1', 'lng': '1'}).status_code == 404


@pytest.fixture
def phone(client):
    token = client.post('/phones/create', json={'name': 'iPhone', 'server_url': 'https://h.example'}).get_json()['token']
    c = client.application.test_client()                 # the app's own requests, with the token and no login
    c.H = {'Authorization': 'Bearer ' + token}
    return c


def test_the_app_sees_and_sets_places(phone):
    photos_ = phone.get('/api/v1/activities/r1', headers=phone.H).get_json()['photos']
    assert [(p['lat'], p['lng'], p['placed_by']) for p in photos_] == [(51.53, -0.1, 'time'), (None, None, None)]
    pid = photos_[1]['id']
    r = phone.patch(f'/api/v1/activities/r1/photos/{pid}', json={'lat': 51.505, 'lng': -0.1}, headers=phone.H)
    assert r.status_code == 200 and r.get_json()['photos'][1]['placed_by'] == 'manual'
    r = phone.patch(f'/api/v1/activities/r1/photos/{pid}', json={'lat': None, 'lng': None, 'caption': 'Gate'}, headers=phone.H)
    assert (r.get_json()['photos'][1]['lat'], r.get_json()['photos'][1]['caption']) == (None, 'Gate')
    assert phone.patch(f'/api/v1/activities/r1/photos/{pid}', json={'lat': 51.5}, headers=phone.H).status_code == 400
    assert phone.patch(f'/api/v1/activities/r1/photos/{pid}', json={'lat': True, 'lng': 1}, headers=phone.H).status_code == 400
    assert phone.patch(f'/api/v1/activities/r1/photos/{pid}', json={}, headers=phone.H).status_code == 400


def test_the_app_sends_where_and_when_with_the_picture(phone):
    r = phone.post('/api/v1/activities/r1/photos', headers=phone.H,
                   data={'file': (io.BytesIO(jpeg()), 'photo.jpg'), 'taken': '2026-10-01T08:10:00+01:00', 'client_id': 'abc'})
    assert r.status_code == 201 and (r.get_json()['photos'][-1]['lat'], r.get_json()['photos'][-1]['placed_by']) == (51.51, 'time')
    r = phone.post('/api/v1/activities/r1/photos', headers=phone.H,
                   data={'file': (io.BytesIO(jpeg()), 'photo.jpg'), 'lat': '51.5201', 'lng': '-0.1'})
    assert (r.get_json()['photos'][-1]['lat'], r.get_json()['photos'][-1]['placed_by']) == (51.5201, 'exif')


# ── From upstream's rewrite ─────────────────────────────────────────

def test_photos_moved_from_upstream_keep_their_places_and_step_36_brings_them_to_ones_moved_before(tmp_path):
    from tests.test_upstream_extras import _migrate, _upstream
    path = _upstream(tmp_path)
    conn = sqlite3.connect(path)
    conn.execute("UPDATE RidePhoto SET lat=NULL, lng=NULL, placedBy=NULL, takenAt='2026-11-20T09:30:00' WHERE id=2")
    conn.execute("UPDATE RidePhoto SET placedBy='manual' WHERE id=3")
    conn.commit()
    conn.close()
    _migrate(path)
    conn = sqlite3.connect(path)
    got = conn.execute('SELECT filename, lat, lng, placedBy, takenAt FROM ActivityPhoto ORDER BY filename').fetchall()
    assert got == [('act_aaaaaaaaaaa1.jpg', 0.5, -30.0, 'exif', None), ('act_aaaaaaaaaaa2.jpg', None, None, None, '2026-11-20T09:30:00'),
                   ('act_aaaaaaaaaaa3.jpg', 0.5, -30.0, 'manual', None), ('act_aaaaaaaaaaa4.jpg', 0.5, -30.0, 'exif', None)]

    # A database moved before there were places: its photos have none until step 36
    conn.execute('UPDATE ActivityPhoto SET lat=NULL, lng=NULL, placedBy=NULL, takenAt=NULL')
    conn.execute(f'PRAGMA user_version = {[s for s, _ in database.STEPS].index(database._step_36)}')
    conn.commit()
    conn.close()
    _migrate(path)
    conn = sqlite3.connect(path)
    assert conn.execute('SELECT filename, lat, lng, placedBy, takenAt FROM ActivityPhoto ORDER BY filename').fetchall() == got


def test_a_gap_in_the_gps_doesnt_move_the_times_after_it(db):
    gappy = [None if i == 10 else p for i, p in enumerate(TRACK)]
    streams.save(db, 'r1', {'latlng': {'data': gappy}, 'time': {'data': TIMES}})
    name = photos.save(db, 'r1', jpeg(taken='2026:10:01 08:30:00'), _PATH[0])
    assert tuple(_row(db, name))[:3] == (51.53, -0.1, 'time')


# ── Photos on the phone, offered by the apps (api 34) ───────────────

def ms(text):
    return round(datetime.fromisoformat(text).timestamp() * 1000)


@pytest.mark.parametrize('activity', ['r1', 'naive'])
def test_the_span_is_the_activitys_true_time_with_a_few_minutes_on_each_side(db, activity):
    """08:00 to 09:00 in London in summer, also for a ride that only knows its local time."""
    assert photos.span(db, activity) == (ms('2026-10-01T06:55:00+00:00'), ms('2026-10-01T08:05:00+00:00'))


def test_an_activity_with_its_own_zone_and_no_track_uses_that_zone(db):
    db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, timezone, elapsedTime) "
               "VALUES ('yoga', 'Yoga', 'Yoga', 1, '2026-10-01T08:00:00', '2026-10-01T08:00:00', 'Europe/Paris', 1800)")
    assert photos.span(db, 'yoga') == (ms('2026-10-01T05:55:00+00:00'), ms('2026-10-01T06:35:00+00:00'))


def test_an_activity_with_no_length_has_no_span(db):
    db.execute("UPDATE Activity SET elapsedTime=0, movingTime=NULL WHERE id='r1'")
    assert photos.span(db, 'r1') is None and photos.span(db, 'gone') is None


def test_the_app_gets_the_span_and_when_each_photo_was_taken(phone):
    d = phone.get('/api/v1/activities/r1', headers=phone.H).get_json()
    assert d['photo_span'] == {'from_ms': ms('2026-10-01T06:55:00+00:00'), 'to_ms': ms('2026-10-01T08:05:00+00:00')}
    assert [p['taken_ms'] for p in d['photos']] == [ms('2026-10-01T07:30:00+00:00'), None]      # its EXIF had no offset


@pytest.mark.parametrize('activity', ['r1', 'naive'])
def test_a_suggested_photo_comes_back_with_the_time_the_phone_gave(phone, activity):
    """A phone's library has its times in UTC, to the millisecond. The app knows the photo by that time, thus it does not offer it again."""
    with phone.application.app_context():
        d = database.get_db()
        if activity == 'naive':
            _ride(d, 'naive', start_utc='2026-10-01T08:00:00')
            d.commit()
    r = phone.post(f'/api/v1/activities/{activity}/photos', headers=phone.H,
                   data={'file': (io.BytesIO(jpeg()), 'photo.jpg'), 'taken': '2026-10-01T07:29:59.923Z'})
    added = r.get_json()['photos'][-1]
    assert (added['lat'], added['placed_by'], added['taken_ms']) == (51.53, 'time', ms('2026-10-01T07:29:59.923+00:00'))
