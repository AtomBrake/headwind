"""Photos on friends' activities (services/friend_photos.py): the feed lists them for a code ticked for photos, /api/feed-photo serves one after
asking the same questions again, and the friend's Headwind keeps only the list. Two throwaway instances, end to end."""
import io
import json
import os
import urllib.error

import pytest
from flask import Flask
from PIL import Image

import app as app_module
import config
import database
from routes import friends
from services import credentials, device_auth, feed_tokens, friend_photos, logs, peer_http, photos, privacy_zones
from services import streams as _streams
from tests.page_data import page_data
from tests.test_friend_sync_segments import make_app

HOME = (51.5, -0.12)
AWAY = (51.55, -0.12)               # 5.5 km north, well outside any zone here


def token(name):
    return feed_tokens.PREFIX + name


def _jpeg(colour=(10, 200, 30), size=(900, 600)):
    buf = io.BytesIO()
    Image.new('RGB', size, colour).save(buf, 'JPEG')
    return buf.getvalue()


def _track(d, aid, lat0=HOME[0], secs=1000, step=0.0001):
    """North from lat0, a point a second: 11 km of it with the defaults, 07:00 UTC on."""
    _streams.save(d, aid, json.dumps({'latlng': {'data': [[lat0 + i * step, HOME[1]] for i in range(secs + 1)]}, 'time': {'data': list(range(secs + 1))}}))


def _add(app, aid, caption=None, lat=None, lng=None, taken=None, position=0):
    with app.app_context():
        d = database.get_db()
        photos.save(d, aid, _jpeg(), app.config['DATABASE'], caption=caption, lat=lat, lng=lng, taken=taken, position=position)
        d.commit()
        return d.execute('SELECT MAX(id) FROM ActivityPhoto').fetchone()[0]


def _sql(app, q, args=()):
    with app.app_context():
        d = database.get_db()
        rows = [tuple(r) for r in d.execute(q, args).fetchall()]
        d.commit()
        return rows


@pytest.fixture
def tom(tmp_path):
    """The friend's instance. Tom has a ride and a swim, Kim (a leftover athlete) a ride. Codes: photos, off (not ticked), noacts (photos
    without activities), dated (from October), paused, revoked."""
    os.makedirs(tmp_path / 'tom')
    app = make_app(tmp_path / 'tom' / 'tom.db')
    app.config['AVATAR_DIR'] = str(tmp_path / 'tom_avatars')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Kim', 0)")
        for name, cols in (('photos', {}), ('off', {'sharePhotos': 0}), ('noacts', {'shareActivities': 0}), ('dated', {'sinceDate': '2026-10-01'}),
                           ('paused', {'paused': 1}), ('revoked', {'revokedAt': '2026-10-01 00:00:00'})):
            cols = {'name': name, 'tokenHash': feed_tokens._hash(token(name)), 'sharePhotos': 1, **cols}
            d.execute(f"INSERT INTO FeedToken ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", list(cols.values()))
        for aid, sport, rider, day in (('ride', 'Ride', 1, '2026-10-05'), ('swim', 'Swim', 1, '2026-09-05'), ('kims', 'Ride', 2, '2026-10-05')):
            d.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime) "
                      "VALUES (?, 'Out', ?, ?, ?, ?, 11000, 1000, 1000)", [aid, sport, rider, f'{day}T07:00:00Z', f'{day}T08:00:00'])
        _track(d, 'ride')
        d.commit()
    return app


def _lines(app, name='photos', query='manifest=1&photos=1'):
    r = app.test_client().get('/api/feed?' + query, headers={'X-Feed-Token': token(name)})
    assert r.status_code == 200
    return [json.loads(x) for x in r.data.decode().splitlines()]


def _listed(app, name='photos'):
    """{activity id: [photo ids]} as the feed lists them."""
    return {o['activity']: [p['id'] for p in o['photos']] for o in _lines(app, name) if o['type'] == 'photos'}


def _get(app, pid, name='photos', query=''):
    return app.test_client().get(f'/api/feed-photo/{pid}{query}', headers={'X-Feed-Token': token(name)})


# ── The sender ──

def test_the_feed_lists_photos_of_every_sport_in_order(tom):
    second, first = _add(tom, 'ride', position=1), _add(tom, 'ride', 'Top', *AWAY, position=0)
    swim = _add(tom, 'swim', 'Cold')
    got = {o['activity']: o['photos'] for o in _lines(tom) if o['type'] == 'photos'}
    assert got == {'ride': [{'id': first, 'caption': 'Top', 'lat': AWAY[0], 'lng': AWAY[1]}, {'id': second, 'caption': None, 'lat': None, 'lng': None}],
                   'swim': [{'id': swim, 'caption': 'Cold', 'lat': None, 'lng': None}]}
    assert 'act_' not in json.dumps(_lines(tom)), 'no file name goes out'


def test_the_thumbnail_and_the_full_size_are_served(tom):
    pid = _add(tom, 'ride')
    small, full = _get(tom, pid), _get(tom, pid, query='?size=full')
    assert (small.status_code, full.status_code) == (200, 200)
    assert small.mimetype == full.mimetype == 'image/jpeg' and small.headers['Cache-Control'] == 'no-store'
    assert max(Image.open(io.BytesIO(small.data)).size) == photos.THUMB and Image.open(io.BytesIO(full.data)).size == (900, 600)
    assert not Image.open(io.BytesIO(full.data)).getexif()


@pytest.mark.parametrize('name', ['off', 'noacts', 'paused', 'revoked', 'made-up'])
def test_a_code_that_may_not_have_photos_gets_none(tom, name):
    pid = _add(tom, 'ride')
    assert _get(tom, pid, name).status_code == 403
    assert tom.test_client().get(f'/api/feed-photo/{pid}').status_code == 403                                        # no code at all
    assert tom.test_client().get(f'/api/feed-photo/{pid}?token={token("photos")}').status_code == 403                 # header only
    if name not in ('revoked', 'made-up'):
        assert _listed(tom, name) == {}


def test_only_photos_on_activities_the_code_can_see(tom):
    ride, swim, kims = _add(tom, 'ride'), _add(tom, 'swim'), _add(tom, 'kims')
    assert _listed(tom, 'dated') == {'ride': [ride]}
    assert [_get(tom, p, 'dated').status_code for p in (ride, swim, kims, 999)] == [200, 404, 404, 404]
    assert _listed(tom) == {'ride': [ride], 'swim': [swim]} and _get(tom, kims).status_code == 404
    _sql(tom, "UPDATE Activity SET startDate='2106-02-07T06:28:00Z', startDateLocal='2106-02-07T06:28:00' WHERE id='ride'")     # held back until its date is fixed
    assert 'ride' not in _listed(tom) and _get(tom, ride).status_code == 404


def test_a_video_never_goes(tom):
    _sql(tom, "INSERT INTO ActivityPhoto (id, activityId, filename) VALUES (50, 'ride', 'act_0123456789ab.mp4')")
    with open(os.path.join(photos.photo_dir(tom.config['DATABASE']), 'act_0123456789ab.mp4'), 'wb') as f:
        f.write(b'video')
    assert _listed(tom) == {} and _get(tom, 50).status_code == 404 and _get(tom, 50, query='?size=full').status_code == 404


def test_a_deleted_photo_or_activity_stops_at_once(tom):
    a, b = _add(tom, 'ride'), _add(tom, 'swim')
    with tom.app_context():
        d = database.get_db()
        photos.delete(d, a, 'ride', tom.config['DATABASE'])
        d.execute("DELETE FROM Activity WHERE id='swim'")              # in the bin: its photo's row and file stay for Restore
        d.commit()
    assert _listed(tom) == {} and [_get(tom, p).status_code for p in (a, b)] == [404, 404]


def test_nothing_from_inside_a_privacy_zone(tom):
    pinned = _add(tom, 'ride', None, *HOME)                             # by its own position
    at_start = _add(tom, 'ride', taken='2026-10-05T08:00:10+01:00')     # by when it was taken: ten seconds from home
    unpinned = _add(tom, 'ride', taken='2026-10-05T08:00:10+01:00')     # ... and then taken off the map
    out, unpinned_out = _add(tom, 'ride', None, *AWAY), _add(tom, 'ride', taken='2026-10-05T08:15:00+01:00')
    _sql(tom, 'UPDATE ActivityPhoto SET lat=NULL, lng=NULL, placedBy=NULL WHERE id IN (?, ?)', [unpinned, unpinned_out])
    nowhere = _add(tom, 'ride')                                         # nothing says where: a Strava export's
    everything = [pinned, at_start, unpinned, out, unpinned_out, nowhere]
    assert _listed(tom) == {'ride': everything}
    with tom.app_context():
        zone = privacy_zones.add(database.get_db(), 1, 'Home', *HOME)
    assert _listed(tom) == {'ride': [out, unpinned_out, nowhere]}
    for size in ('', '?size=full'):
        assert [_get(tom, p, query=size).status_code for p in everything] == [404, 404, 404, 200, 200, 200]
    with tom.app_context():
        privacy_zones.remove(database.get_db(), 1, zone['id'])
    assert _listed(tom) == {'ride': everything}


def test_an_activity_wholly_inside_a_zone_sends_no_photo_at_all(tom):
    with tom.app_context():
        d = database.get_db()
        _track(d, 'swim', secs=100, step=0.000005)                       # 55 m of it
        d.commit()
        from services import tracks
        tracks.fill(d)
        d.commit()
        privacy_zones.add(d, 1, 'Home', *HOME)
    pid = _add(tom, 'swim')
    assert _listed(tom) == {} and _get(tom, pid).status_code == 404


# ── The friend's side ──

class Peer:
    """Our open_peer, answered by Tom's instance. asked: the paths; off: his Headwind can't be reached; old: it's from before photos, so it
    ignores photos=1 and has no /api/feed-photo; answer: what it says a picture is."""
    def __init__(self, tom):
        self.client, self.asked, self.off, self.old, self.answer = tom.test_client(), [], False, False, None

    def __call__(self, url, headers=None, timeout=30):
        path = url.split('tom.example', 1)[1]
        self.asked.append(path)
        if self.off:
            raise urllib.error.URLError('refused')
        if self.old:
            path = path.replace('photos=1', 'other=1').replace('/api/feed-photo/', '/api/none/')
        if self.answer is not None and 'feed-photo' in path:
            return io.BytesIO(self.answer)
        r = self.client.get(path, headers=headers)
        if r.status_code != 200:
            raise urllib.error.HTTPError(url, r.status_code, 'refused', {}, None)
        return io.BytesIO(r.data)


@pytest.fixture
def peer(tom, monkeypatch):
    p = Peer(tom)
    monkeypatch.setattr(friends, 'open_peer', p)
    monkeypatch.setattr(peer_http, 'open_peer', p)
    friend_photos._down.clear()
    yield p
    friend_photos._down.clear()


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def alex(tmp_path, peer, monkeypatch):
    """Our instance, the whole app, following Tom with the code `photos`."""
    os.makedirs(tmp_path / 'alex')
    path = str(tmp_path / 'alex' / 'alex.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderName) VALUES (1, 'Tom', 'https://tom.example', ?, 'Tom')", [token('photos')])
        d.commit()
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'alex_avatars'))
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    yield app_module.create_app()
    logs.setup()


@pytest.fixture
def web(alex):
    with alex.app_context():
        av = credentials.auth_version()
    c = alex.test_client()
    with c.session_transaction() as s:
        s['logged_in'], s['av'] = True, av
    return c


def _sync(alex):
    with alex.app_context():
        n, err = friends._do_ride_sync(1)
        assert err is None
        return n


def _here(alex):
    return _sql(alex, 'SELECT activityId, photoId, caption FROM FriendPhoto ORDER BY activityId, position')


def test_photos_arrive_and_show_on_the_activity(alex, tom, web, peer):
    pid = _add(tom, 'ride', '<b>Top</b>', *AWAY)
    swim = _add(tom, 'swim')
    _sync(alex)
    assert _here(alex) == [('f1_ride', pid, '<b>Top</b>'), ('f1_swim', swim, None)]
    html = web.get('/activities/f1_ride').get_data(as_text=True)
    pin, = page_data(html, 'rideData')['photos']
    assert (pin['lat'], pin['lng'], pin['caption']) == (*AWAY, '<b>Top</b>')
    assert f'src="{pin["thumb"]}"' in html and '&lt;b&gt;Top&lt;/b&gt;' in html and '<b>Top</b>' not in html
    assert 'Add photos' not in html and '/delete"' not in html.split('id="photosCard"')[1].split('</dialog>')[0]
    small, full = web.get(pin['thumb']), web.get(pin['url'])
    assert (small.status_code, full.status_code) == (200, 200) and len(small.data) < len(full.data)
    assert small.mimetype == 'image/jpeg' and small.headers['Cache-Control'] == 'no-store'
    assert not os.path.exists(os.path.join(os.path.dirname(alex.config['DATABASE']), 'rideimg')) \
        or not os.listdir(os.path.join(os.path.dirname(alex.config['DATABASE']), 'rideimg')), 'nothing is kept here'
    assert alex.test_client().get(pin['thumb']).status_code == 302, 'not without signing in'


def test_a_change_to_the_photos_alone_arrives_without_the_activity(alex, tom, peer):
    a = _add(tom, 'ride', 'One')
    assert _sync(alex) == 2
    b = _add(tom, 'ride', 'Two', position=1)
    with tom.app_context():
        d = database.get_db()
        photos.set_caption(d, a, 'ride', 'First')
        photos.reorder(d, 'ride', [b, a])
        d.commit()
    peer.asked.clear()
    assert _sync(alex) == 0 and not any('ids=' in p for p in peer.asked)
    assert _here(alex) == [('f1_ride', b, 'Two'), ('f1_ride', a, 'First')]


def test_what_stops_being_shared_goes_and_is_not_served_meanwhile(alex, tom, web):
    pid = _add(tom, 'ride')
    _sync(alex)
    _sql(tom, "UPDATE FeedToken SET sharePhotos=0 WHERE name='photos'")
    assert web.get(f'/activities/f1_ride/friend-photo/{pid}').status_code == 404             # before the next sync
    _sync(alex)
    assert _here(alex) == [] and _sql(alex, "SELECT id FROM Activity WHERE id='f1_ride'")
    _sql(tom, "UPDATE FeedToken SET sharePhotos=1 WHERE name='photos'")
    _sync(alex)
    assert len(_here(alex)) == 1
    _sql(tom, "DELETE FROM Activity WHERE id='ride'")
    _sync(alex)
    assert _here(alex) == []


def test_a_paused_code_keeps_the_list_but_shows_no_picture(alex, tom, web):
    pid = _add(tom, 'ride')
    _sync(alex)
    _sql(tom, "UPDATE FeedToken SET paused=1 WHERE name='photos'")
    _sync(alex)
    assert len(_here(alex)) == 1 and web.get(f'/activities/f1_ride/friend-photo/{pid}').status_code == 404


def test_our_page_serves_only_what_the_friend_listed(alex, tom, web, peer):
    pid = _add(tom, 'ride')
    _sync(alex)
    _sql(alex, "INSERT INTO Activity (id, name, sportType, riderId, startDateLocal) VALUES ('mine', 'Mine', 'Ride', 1, '2026-10-05T08:00:00')")
    peer.asked.clear()
    for path in (f'/activities/f1_swim/friend-photo/{pid}', '/activities/f1_ride/friend-photo/999', f'/activities/mine/friend-photo/{pid}'):
        assert web.get(path).status_code == 404
    assert peer.asked == []


def test_a_friend_who_is_offline_is_asked_once_a_minute(alex, tom, web, peer):
    pid = _add(tom, 'ride')
    _sync(alex)
    peer.off = True
    peer.asked.clear()
    assert [web.get(f'/activities/f1_ride/friend-photo/{pid}').status_code for _ in range(3)] == [502] * 3 and len(peer.asked) == 1
    assert web.get('/activities/f1_ride').status_code == 200


@pytest.mark.parametrize('answer', [b'<svg onload="alert(1)"/>', b'', b'\xff\xd8\xff' + b'x' * friend_photos.MAX_BYTES])
def test_only_a_jpeg_is_passed_on(alex, tom, web, peer, answer):
    pid = _add(tom, 'ride')
    _sync(alex)
    peer.answer = answer
    r = web.get(f'/activities/f1_ride/friend-photo/{pid}')
    assert r.status_code == 502 and r.data == b'Not available'


# ── The phone apps (api 23) ──

@pytest.fixture
def phone(alex):
    with alex.app_context():
        key, _ = device_auth.create('iPhone')
    c = alex.test_client()

    def ask(path, method='GET', **kw):
        return c.open(path if path.startswith('/') else f'/api/v1/{path}', method=method, headers={'Authorization': f'Bearer {key}'}, **kw)
    return ask


def test_the_apps_list_a_friends_photos_to_look_at(alex, tom, phone):
    pid, swim = _add(tom, 'ride', 'Top', *AWAY), _add(tom, 'swim')
    _sync(alex)
    assert phone('ping').get_json()['api'] >= 23
    detail = phone('activities/f1_ride?videos=1').get_json()
    assert detail['own'] is False
    at = f'/api/v1/activities/f1_ride/friend-photo/{pid}'
    assert detail['photos'] == [{'id': pid, 'caption': 'Top', 'url': at, 'thumb_url': f'{at}/thumb', 'video': False, 'friend': True,
                                 'lat': AWAY[0], 'lng': AWAY[1], 'placed_by': None}]
    assert [p['id'] for p in phone('activities/f1_swim').get_json()['photos']] == [swim]
    small, full = phone(at + '/thumb'), phone(at)
    assert (small.status_code, full.status_code) == (200, 200) and len(small.data) < len(full.data)
    assert small.mimetype == 'image/jpeg' and small.headers['Cache-Control'] == full.headers['Cache-Control'] == 'no-store'
    assert alex.test_client().get(at).status_code == 401, 'not without a token'
    for path, method, body in ((f'activities/f1_ride/photos/{pid}', 'PATCH', {'caption': 'Mine'}), (f'activities/f1_ride/photos/{pid}', 'DELETE', None),
                               ('activities/f1_ride/photos/order', 'POST', {'ids': [pid]}), ('activities/f1_ride/photos', 'POST', None)):
        assert phone(path, method, json=body).status_code == 404
    assert _here(alex) == [('f1_ride', pid, 'Top'), ('f1_swim', swim, None)]


def test_the_apps_get_only_what_the_friend_shares_now(alex, tom, phone, peer):
    """Their Headwind decides at each request, before any sync: a privacy zone, a code without photos, an activity no longer shared."""
    home, away = _add(tom, 'ride', None, *HOME), _add(tom, 'ride', None, *AWAY)
    swim = _add(tom, 'swim')
    _sync(alex)
    status = lambda aid, pid: {phone(f'activities/{aid}/friend-photo/{pid}{end}').status_code for end in ('', '/thumb')}     # noqa: E731
    assert status('f1_ride', home) == {200}
    with tom.app_context():
        privacy_zones.add(database.get_db(), 1, 'Home', *HOME)
    assert status('f1_ride', home) == {404} and status('f1_ride', away) == {200}
    _sync(alex)
    assert [p['id'] for p in phone('activities/f1_ride').get_json()['photos']] == [away]
    peer.asked.clear()
    assert status('f1_ride', home) == status('f1_swim', away) == status('f1_ride', 999) == status('nobodys', away) == {404} and peer.asked == []
    _sql(tom, "UPDATE FeedToken SET sinceDate='2026-10-01' WHERE name='photos'")
    assert status('f1_swim', swim) == {404} and status('f1_ride', away) == {200}
    _sql(tom, "UPDATE FeedToken SET sharePhotos=0 WHERE name='photos'")
    assert status('f1_ride', away) == {404}
    _sync(alex)
    assert phone('activities/f1_ride').get_json()['photos'] == []


def test_the_apps_say_not_available_now_with_the_friends_headwind_off(alex, tom, phone, peer):
    pid = _add(tom, 'ride')
    _sync(alex)
    peer.off = True
    peer.asked.clear()
    got = [phone(f'activities/f1_ride/friend-photo/{pid}/thumb') for _ in range(3)]
    assert {(r.status_code, r.get_json()['error'], r.headers['Cache-Control']) for r in got} == {(502, 'Not available now', 'no-store')}
    assert len(peer.asked) == 1 and len(phone('activities/f1_ride').get_json()['photos']) == 1


def test_the_apps_code_shares_photos_only_when_asked(alex, phone):
    for sent, want in (({}, 0), ({'photos': False}, 0), ({'photos': 'yes'}, 0), ({'photos': True}, 1)):
        made = phone('friends/tokens', 'POST', json={'name': 'Sam', **sent}).get_json()
        assert _sql(alex, 'SELECT sharePhotos FROM FeedToken WHERE id=?', [made['id']]) == [(want,)]


def test_a_friend_on_an_older_headwind_syncs_as_before(alex, tom, web, peer):
    _add(tom, 'ride')
    peer.old = True
    assert _sync(alex) == 2 and _here(alex) == []
    assert 'photosCard' not in web.get('/activities/f1_ride').get_data(as_text=True)


def test_an_older_friend_reading_us_gets_the_feed_it_knows(tom):
    before = _lines(tom, query='manifest=1&segments=manifest')
    _add(tom, 'ride')
    after = _lines(tom, query='manifest=1&segments=manifest')               # what it asks: no photos=1
    assert [o['type'] for o in after] == [o['type'] for o in before] and 'photos' not in {o['type'] for o in after}
    manifest = next(o for o in after if o['type'] == 'manifest')
    assert manifest == next(o for o in before if o['type'] == 'manifest'), 'still [id, updatedAt] pairs, and a photo moves neither'
    assert 'photos' not in {o['type'] for o in _lines(tom, query='since=2026-10-01')} | {o['type'] for o in _lines(tom, query='ids=ride')}


def test_what_a_friend_sends_is_checked():
    ok = {'id': 3, 'caption': ' Hi ', 'lat': 51.5, 'lng': -0.1}
    aid, got = friend_photos.listed({'activity': 7, 'photos': [ok, ok, {'id': '4'}, {'id': True}, {'id': -1}, 'x', {'id': 2 ** 70}, {'id': 5, 'caption': 9, 'lat': 95, 'lng': 0},
                                                              {'id': 6, 'caption': 'c' * 900, 'lat': float('nan'), 'lng': 0}]})
    assert aid == '7' and got == [(3, 'Hi', 51.5, -0.1), (5, None, None, None), (6, 'c' * photos.MAX_CAPTION, None, None)]
    assert friend_photos.listed({'photos': []}) is None and friend_photos.listed({'activity': 'a', 'photos': 'x'}) is None
    assert len(friend_photos.listed({'activity': 'a', 'photos': [{'id': i + 1} for i in range(500)]})[1]) == friend_photos.MAX_PER_ACTIVITY


# ── The switch and the step ──

def test_photos_are_off_until_ticked(web, alex):
    made = web.post('/friends/tokens', data={'name': 'Sam', 'shareActivities': '1'}).get_json()
    get = lambda: _sql(alex, 'SELECT sharePhotos FROM FeedToken WHERE id=?', [made['id']])[0][0]      # noqa: E731
    assert get() == 0
    web.post(f"/friends/tokens/{made['id']}", data={'shareActivities': '1', 'sharePhotos': '1'})
    assert get() == 1
    page = web.get('/friends').get_data(as_text=True)
    assert 'name="sharePhotos" value="1" checked' in page and 'Activities, Photos' in page
    web.post(f"/friends/tokens/{made['id']}", data={'sharePhotos': '1'})
    assert 'Activities, Photos' not in web.get('/friends').get_data(as_text=True)


def test_step_56_leaves_the_codes_there_are_without_photos(tmp_path):
    assert database.STEPS[55] == (database._step_56, False) and database.LATEST >= 56
    app = make_app(tmp_path / 'old.db')
    with app.app_context():
        d = database.get_db()
        d.execute('DROP TRIGGER FriendPhoto_delete')
        d.execute('DROP TABLE FriendPhoto')
        cols = ','.join(r[1] for r in d.execute('PRAGMA table_info(FeedToken)') if r[1] not in ('id', 'sharePhotos'))
        d.execute(f'CREATE TABLE Old AS SELECT id, {cols} FROM FeedToken')           # DROP COLUMN can't: a comment follows the column before it
        d.execute('DROP TABLE FeedToken')
        d.execute('ALTER TABLE Old RENAME TO FeedToken')
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Sam', 'h')")
        d.execute('PRAGMA user_version = 55')
        d.commit()
        database.migrate_db()
        assert d.execute('SELECT sharePhotos FROM FeedToken').fetchone()[0] == 0
        assert d.execute('SELECT COUNT(*) FROM FriendPhoto').fetchone()[0] == 0


def test_adding_or_deleting_a_photo_nudges_only_friends_who_get_them(web, alex, monkeypatch):
    from services import nudge
    told = []
    monkeypatch.setattr(nudge, 'send', lambda db, ids, *a: told.append(sorted(ids)))
    _sql(alex, "INSERT INTO Activity (id, name, sportType, riderId, startDateLocal) VALUES ('mine', 'Mine', 'Ride', 1, '2026-10-05T08:00:00')")
    _sql(alex, "INSERT INTO FeedToken (name, tokenHash, friendId, sharePhotos) VALUES ('Tom', 'h1', 1, 1), ('Kim', 'h2', 2, 0)")
    web.post('/activities/mine/photos', data={'photos': (io.BytesIO(_jpeg()), 'a.jpg')}, content_type='multipart/form-data')
    pid, = _sql(alex, 'SELECT id FROM ActivityPhoto')[0]
    web.post(f'/activities/mine/photos/{pid}/delete')
    assert told == [[1], [1]]


def test_a_round_track_inside_a_zone_sends_no_photo(tom):
    """The zone is a circle: a round track in it has a box whose corners are outside."""
    from services import tracks
    with tom.app_context():
        d = database.get_db()
        privacy_zones.add(d, 1, 'Home', *HOME)
        lat, lng, r = privacy_zones.circle(d.execute('SELECT * FROM PrivacyZone').fetchone())
        pts = [privacy_zones._moved(lat, lng, b, 0.85 * r) for b in range(0, 361, 5)]
        for aid, extra in (('swim', []), ('ride', [list(AWAY)])):           # the ride goes out of it in the end
            ll = [list(p) for p in pts] + extra
            _streams.save(d, aid, json.dumps({'latlng': {'data': ll}, 'time': {'data': list(range(len(ll)))}}))
        tracks.fill(d)
        d.commit()
    inside, late, out = _add(tom, 'swim', 'Cold'), _add(tom, 'swim', taken='2026-09-09T08:00:00+01:00'), _add(tom, 'ride')
    assert _listed(tom) == {'ride': [out]}
    assert [_get(tom, p, query='?size=full').status_code for p in (inside, late, out)] == [404, 404, 200]
    nogps = _sql(tom, "DELETE FROM ActivityStream WHERE activityId='swim'") or _listed(tom)
    assert nogps == {'swim': [inside, late], 'ride': [out]}, 'an activity with no GPS is in no zone'
