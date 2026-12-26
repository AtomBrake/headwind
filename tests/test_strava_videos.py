"""Videos from a Strava export (services/photos.save_video): rows in ActivityPhoto beside the photos, act_<hex>.mp4 kept as Strava made them but
for where they were taken; imported only when asked for. Throwaway DB."""
import io
import os
import zipfile

import pytest

import database
from services import backup, duplicates, photos
from services import streams as _streams
from tests.test_strava_extras import db, jpeg, photo_files, row, run_import, strava_zip      # noqa: F401  (db is a fixture)
from tests.test_ios_api import phone      # noqa: F401  (a fixture)


def box(kind, body):
    return (8 + len(body)).to_bytes(4, 'big') + kind + body


def mp4(place=True):
    """A small MP4's boxes (no real frames: nothing here plays it). place: where it was taken, the three ways a phone or ffmpeg writes it."""
    udta = b''
    if place:
        xyz = box(b'\xa9xyz', len(b'+51.5074-000.1278/').to_bytes(2, 'big') + b'\x15\xc7+51.5074-000.1278/')
        loci = box(b'loci', b'\0' * 6 + (0x00338e4b).to_bytes(4, 'big') + (0xffffdf49).to_bytes(4, 'big') + b'\0' * 4 + b'earth\0\0')
        ilst = box(b'ilst', box((1).to_bytes(4, 'big'), box(b'data', b'\0\0\0\x01\0\0\0\0+51.5074-000.1278+012.300/')))
        meta = box(b'meta', b'\0\0\0\0' + box(b'hdlr', b'\0' * 8 + b'mdta' + b'\0' * 13) + ilst)
        udta = box(b'udta', xyz + loci + meta)
    return box(b'ftyp', b'isom\0\0\x02\0isomiso2avc1mp41') + box(b'moov', box(b'mvhd', b'\0' * 100) + udta) + box(b'mdat', b'\x01\x02' * 500)


def test_videos_are_left_out_unless_asked_for(db):
    z = strava_zip([row(media='media/p1.jpg|media/v1.mp4')], files=[('media/p1.jpg', jpeg()), ('media/v1.mp4', mp4())])
    done = run_import(db, z)
    assert done['photos'] == 1 and done['videos'] == 0
    assert [photos.is_video(r['filename']) for r in photos.for_activity(db, '101')] == [False]


def test_videos_come_in_with_the_photos_in_stravas_order_with_their_captions(db):
    z = strava_zip([row(media='media/p1.jpg|media/v1.mp4|media/p2.jpg')],
                   files=[('media/p1.jpg', jpeg()), ('media/v1.mp4', mp4()), ('media/p2.jpg', jpeg())],
                   media_csv=['media/v1.mp4,Zwift - Croissant in France\n'])
    done = run_import(db, z, videos=True)
    assert done['photos'] == 2 and done['videos'] == 1
    rows = photos.for_activity(db, '101')
    assert [photos.is_video(r['filename']) for r in rows] == [False, True, False]
    assert rows[1]['caption'] == 'Zwift - Croissant in France' and rows[1]['lat'] is None and rows[1]['placedBy'] is None
    assert [photos.is_video(r['filename']) for r in photos.for_activity(db, '101', videos=False)] == [False, False]
    assert len(photo_files(db)) == 5                    # two photos with their thumbnails, one video on its own


def test_videos_alone_leave_the_photos_out(db):
    z = strava_zip([row(media='media/p1.jpg|media/v1.mp4')], files=[('media/p1.jpg', jpeg()), ('media/v1.mp4', mp4())])
    done = run_import(db, z, photos=False, videos=True)
    assert done['photos'] == 0 and done['videos'] == 1


def test_a_video_keeps_its_frames_but_not_where_it_was_taken(db):
    run_import(db, strava_zip([row(media='media/v1.mp4')], files=[('media/v1.mp4', mp4())]), videos=True)
    name = photos.for_activity(db, '101')[0]['filename']
    with open(os.path.join(photos.photo_dir(database.current_app.config['DATABASE']), name), 'rb') as f:
        saved = f.read()
    original = mp4()
    assert len(saved) == len(original) and saved.endswith(box(b'mdat', b'\x01\x02' * 500))
    assert b'51.5074' not in saved and b'loci' not in saved and b'\xa9xyz' not in saved
    assert saved.count(b'free') == 2                    # ©xyz and loci: boxes every player skips


def test_one_without_a_place_is_kept_byte_for_byte(db):
    run_import(db, strava_zip([row(media='media/v1.mp4')], files=[('media/v1.mp4', mp4(place=False))]), videos=True)
    name = photos.for_activity(db, '101')[0]['filename']
    with open(os.path.join(photos.photo_dir(database.current_app.config['DATABASE']), name), 'rb') as f:
        assert f.read() == mp4(place=False)


def test_importing_again_adds_no_video_twice(db):
    z = lambda: strava_zip([row(media='media/v1.mp4')], files=[('media/v1.mp4', mp4())])      # noqa: E731
    run_import(db, z(), videos=True)
    done = run_import(db, z(), videos=True)
    assert done['videos'] == 0 and len(photos.for_activity(db, '101')) == 1


def test_something_that_isnt_an_mp4_is_not_added_and_the_ride_still_is(db):
    done = run_import(db, strava_zip([row(media='media/v1.mp4')], files=[('media/v1.mp4', b'\0' * 100)]), videos=True)
    assert done['imported'] == 1 and done['videos'] == 0 and done['errors'] == 0 and photo_files(db) == []


def test_a_video_missing_from_the_zip_is_counted_as_a_video(db):
    done = run_import(db, strava_zip([row(media='media/p1.jpg|media/v1.mp4|media/v2.mp4')]), videos=True)
    assert done['videos_missing'] == 2 and done['photos_missing'] == 1


def test_a_video_follows_the_kept_ride_and_goes_with_it_from_the_bin(db):
    from flask import current_app
    from services import recently_deleted
    run_import(db, strava_zip([row(media='media/v1.mp4')], files=[('media/v1.mp4', mp4())]), videos=True)
    db.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime) "
               "VALUES ('garmin_1', 'g', 'Ride', 'Ride', 1, '2026-07-04T10:00:00', 1770, 590, 590)")
    _streams.save(db, 'garmin_1', '{}')
    duplicates.park(db, '101', 'garmin_1', 'test')
    assert len(photos.for_activity(db, 'garmin_1')) == 1
    duplicates.delete_activity(db, 'garmin_1')
    db.commit()
    assert len(photo_files(db)) == 1
    recently_deleted.empty(db, ['garmin_1'], current_app.config['DATABASE'])
    db.commit()
    assert photo_files(db) == []


def test_the_app_orders_its_photos_and_the_videos_keep_their_places(db):
    z = strava_zip([row(media='media/p1.jpg|media/v1.mp4|media/p2.jpg')],
                   files=[('media/p1.jpg', jpeg()), ('media/v1.mp4', mp4()), ('media/p2.jpg', jpeg())])
    run_import(db, z, videos=True)
    p1, v1, p2 = [r['id'] for r in photos.for_activity(db, '101')]
    photos.reorder(db, '101', [p2, p1])                 # what the app sends: it doesn't list the video
    assert [r['id'] for r in photos.for_activity(db, '101')] == [p2, v1, p1]
    photos.reorder(db, '101', [v1, p1, p2])             # the web page: every one
    assert [r['id'] for r in photos.for_activity(db, '101')] == [v1, p1, p2]
    with pytest.raises(ValueError):
        photos.reorder(db, '101', [p1])


def _three(phone):                                      # noqa: F811
    """A ride with a photo, a video and a photo, and what the app gets of them: (their ids, the app's calls)"""
    from flask import current_app
    d = database.get_db()
    d.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDateLocal) VALUES ('r', 'r', 'Ride', 'Ride', 1, '2026-07-04T10:00:00')")
    path = current_app.config['DATABASE']
    photos.save(d, 'r', jpeg(), path, position=0)
    photos.save_video(d, 'r', mp4(), path, caption='The drop', position=1)
    photos.save(d, 'r', jpeg(), path, position=2)
    d.commit()
    return [r['id'] for r in photos.for_activity(d, 'r')]


def _got(phone, method, path, **kw):                    # noqa: F811
    r = getattr(phone, method)('/api/v1/activities/r' + path, headers=phone.H, **kw)
    assert r.status_code == 200, r.get_json()
    return r.get_json()['photos']


def test_only_an_app_that_asks_gets_the_videos(phone):  # noqa: F811
    with phone.app_.app_context():
        p1, v1, p2 = _three(phone)
        assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 21
        old = _got(phone, 'get', '')
        assert [p['id'] for p in old] == [p1, p2] and all(p['thumb_url'] for p in old)
        new = _got(phone, 'get', '?videos=1')
        assert [(p['id'], p['video']) for p in new] == [(p1, False), (v1, True), (p2, False)]
        assert new[1]['thumb_url'] is None and new[1]['url'].endswith('.mp4') and new[1]['caption'] == 'The drop'


def test_an_older_apps_order_and_a_newer_ones(phone):   # noqa: F811
    with phone.app_.app_context():
        p1, v1, p2 = _three(phone)
        assert [p['id'] for p in _got(phone, 'post', '/photos/order', json={'ids': [p2, p1]})] == [p2, p1]
        assert [p['id'] for p in _got(phone, 'get', '?videos=1')] == [p2, v1, p1]
        assert [p['id'] for p in _got(phone, 'post', '/photos/order?videos=1', json={'ids': [v1, p1, p2]})] == [v1, p1, p2]
        assert [p['id'] for p in _got(phone, 'get', '')] == [p1, p2]


def test_the_app_captions_places_and_deletes_a_video(phone):        # noqa: F811
    with phone.app_.app_context():
        p1, v1, p2 = _three(phone)
        v = _got(phone, 'patch', f'/photos/{v1}?videos=1', json={'caption': 'Bigger drop'})[1]
        assert v['id'] == v1 and v['caption'] == 'Bigger drop'
        v = _got(phone, 'patch', f'/photos/{v1}?videos=1', json={'lat': 51.7, 'lng': -3.4})[1]
        assert (v['lat'], v['lng'], v['placed_by']) == (51.7, -3.4, 'manual')
        assert [p['id'] for p in _got(phone, 'delete', f'/photos/{v1}?videos=1')] == [p1, p2]


def test_a_video_is_streamed_with_the_token(phone):     # noqa: F811
    with phone.app_.app_context():
        _three(phone)
        url = _got(phone, 'get', '?videos=1')[1]['url']
        whole = phone.get(url, headers=phone.H)
        part = phone.get(url, headers={**phone.H, 'Range': 'bytes=10-19'})
        assert whole.status_code == 200 and whole.mimetype == 'video/mp4' and whole.headers['Accept-Ranges'] == 'bytes'
        assert part.status_code == 206 and part.data == whole.data[10:20]
        assert part.headers['Content-Range'] == f'bytes 10-19/{len(whole.data)}'
        assert phone.get(url, headers={'Range': 'bytes=10-19'}).status_code == 401


def test_video_file_names_are_served_and_backed_up():
    assert photos.valid_name('act_0123456789ab.mp4') and not photos.valid_name('act_0123456789ab_t.mp4')
    assert photos.files_of('act_0123456789ab.mp4') == ['act_0123456789ab.mp4', 'act_0123456789ab_t.jpg']
    assert photos.files_of('act_0123456789ab.jpg') == ['act_0123456789ab.jpg', 'act_0123456789ab_t.jpg']
    assert backup._RIDEIMG_RE.match('rideimg/act_0123456789ab.mp4') and not backup._RIDEIMG_RE.match('rideimg/act_0123456789ab.mov')


def test_a_backup_brings_a_video_back():
    name = 'act_0123456789ab.mp4'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('headwind.db', b'')
        z.writestr(f'rideimg/{name}', mp4())

    class Upload:
        def save(self, path):
            with open(path, 'wb') as f:
                f.write(buf.getvalue())
    tmp_dir, _, assets = backup.stage_upload(Upload())
    try:
        assert os.listdir(assets['rideimg']) == [name]
    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)
