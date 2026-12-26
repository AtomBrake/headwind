"""Videos added on the activity page (routes/activities.add_photos) or in the phone apps (routes/api_v1.add_photo), through
services/photos.save_video and services/videos.py: MP4 and MOV files from a phone or a camera, pinned on the map as photos are, and kept without where they were taken. Throwaway DB, no network."""
import io
import os
import re
from datetime import datetime, timezone

import pytest

import database
from services import photos, videos
from tests.test_activity_photos_web import _jpeg, app, client      # noqa: F401  (fixtures)
from tests.test_ios_api import phone      # noqa: F401  (a fixture)
from tests.test_photo_places import _PATH, _row, db      # noqa: F401  (db is a fixture)
from tests.test_strava_videos import box

GPS = b'GPS5 51.5200 -0.1000'


def u32(*n):
    return b''.join(x.to_bytes(4, 'big') for x in n)


def track(handler, codec, offsets, sizes, per_chunk):
    stbl = box(b'stbl', box(b'stsd', u32(0, 1) + box(codec, b'\0' * 8)) + box(b'stsz', u32(0, 0, len(sizes), *sizes))
               + box(b'stsc', u32(0, 1, 1, per_chunk, 1)) + box(b'stco', u32(0, len(offsets), *offsets)))
    return box(b'trak', box(b'mdia', box(b'hdlr', u32(0, 0) + handler + b'\0' * 13) + box(b'minf', stbl)))


def movie(utc=None, extra=b'', brand=b'qt  ', gps=False):
    """A MOV as a phone writes it: the frames first, then the header. utc: when it says it was recorded; extra: more boxes in the header;
    gps: with a GoPro's telemetry track, two chunks of two samples each among the frames."""
    ftyp = box(b'ftyp', brand + b'\0' * 8)
    frames = b'VIDEO' * 20
    between = GPS * 2 if gps else b'\0' * len(GPS * 2)
    mdat = box(b'mdat', frames + between + frames + between + frames)
    at = len(ftyp) + 8
    secs = int((utc - datetime(1904, 1, 1, tzinfo=timezone.utc)).total_seconds()) if utc else 0
    tracks = track(b'vide', b'avc1', [at, at + 140, at + 280], [100] * 3, 1)
    if gps:
        tracks += track(b'meta', b'gpmd', [at + 100, at + 240], [len(GPS)] * 4, 2)
    return ftyp + mdat + box(b'moov', box(b'mvhd', u32(0, secs) + b'\0' * 92) + tracks + extra)


def apple(place=b'+51.5200-000.1003+012.300/', taken=b'2026-10-01T08:30:00+0100'):
    item = lambda i, text: box(u32(i), box(b'data', u32(1, 0) + text))      # noqa: E731
    return box(b'meta', box(b'hdlr', b'\0' * 8 + b'mdta' + b'\0' * 13) + box(b'ilst', item(1, place) + item(2, taken)))


def kept(name):
    with open(os.path.join(photos.photo_dir(_PATH[0]), name), 'rb') as f:
        return f.read()


def add(db, data, activity='r1'):                       # noqa: F811
    return photos.save_video(db, activity, io.BytesIO(data), _PATH[0], on_map=True)


def test_its_own_position_pins_it_and_goes_from_the_file(db):      # noqa: F811
    data = movie(extra=apple())
    name = add(db, data)
    assert tuple(_row(db, name)) == (51.52, -0.1003, 'exif', '2026-10-01T08:30:00+01:00')
    assert b'51.52' not in kept(name) and len(kept(name)) == len(data)


def test_a_3gpp_position_pins_it_too(db):              # noqa: F811
    at = b''.join(round(d * 65536).to_bytes(4, 'big', signed=True) for d in (-0.1003, 51.52, 0))
    name = add(db, movie(extra=box(b'udta', box(b'loci', b'\0' * 4 + b'\x15\xc7' + b'Top\0' + b'\0' + at + b'earth\0\0'))))
    lat, lng, how, _ = _row(db, name)
    assert (round(lat, 4), round(lng, 4), how) == (51.52, -0.1003, 'exif')
    assert b'loci' not in kept(name) and at not in kept(name)


@pytest.mark.parametrize('activity', ['r1', 'naive'])
def test_its_time_in_utc_pins_it_on_the_track(db, activity):       # noqa: F811
    """07:30 UTC is 08:30 at the ride, also for a ride that only knows its local time."""
    name = add(db, movie(utc=datetime(2026, 10, 1, 7, 30, tzinfo=timezone.utc)), activity)
    assert tuple(_row(db, name))[:3] == (51.53, -0.1, 'time')


def test_a_gopros_time_is_the_local_clock(db):          # noqa: F811
    name = add(db, movie(utc=datetime(2026, 10, 1, 8, 30, tzinfo=timezone.utc), extra=box(b'udta', box(b'GPMF', GPS))))
    assert tuple(_row(db, name))[:3] == (51.53, -0.1, 'time')
    assert GPS not in kept(name)


def test_what_the_app_read_from_the_original_wins(db):   # noqa: F811
    """The copy that a phone made smaller has the time when it made it, and possibly no position."""
    data = movie(utc=datetime(2026, 10, 3, 12, tzinfo=timezone.utc))
    save = lambda **kw: photos.save_video(db, 'r1', data, _PATH[0], on_map=True, **kw)      # noqa: E731
    assert tuple(_row(db, save(lat='51.52', lng='-0.1003', taken='2026-10-01T08:30:00+01:00'))) == (51.52, -0.1003, 'exif', '2026-10-01T08:30:00+01:00')
    assert tuple(_row(db, save(taken='2026-10-01T07:30:00Z')))[:3] == (51.53, -0.1, 'time')
    assert _row(db, save(lat='north', lng='', taken='yesterday'))['placedBy'] is None


def test_one_from_another_day_or_with_no_time_is_not_on_the_map(db):      # noqa: F811
    for data in (movie(), movie(utc=datetime(2026, 9, 1, 7, 30, tzinfo=timezone.utc))):
        assert _row(db, add(db, data))['placedBy'] is None


def test_a_cameras_gps_track_goes_and_the_frames_stay(db):         # noqa: F811
    data = movie(gps=True)
    saved = kept(add(db, data))
    assert data.count(GPS) == 4 and GPS not in saved and b'gpmd' not in saved
    assert len(saved) == len(data) and saved.count(b'VIDEO' * 20) == 3 and saved.count(b'trak') == 1


def test_a_gps_track_that_points_outside_the_frames_changes_nothing_there(db):      # noqa: F811
    data = movie(extra=track(b'meta', b'gpmd', [0, 2 ** 31], [16, 16], 1))
    saved = kept(add(db, data))
    assert saved[:300] == data[:300] and len(saved) == len(data)


def test_a_file_that_isnt_a_video_or_is_too_large_leaves_nothing(db, monkeypatch):  # noqa: F811
    before = os.listdir(photos.photo_dir(_PATH[0]))
    with pytest.raises(ValueError, match='not an MP4 or MOV'):
        add(db, b'\x1aE\xdf\xa3' + b'\0' * 200)         # a WebM
    monkeypatch.setattr(photos, 'MAX_VIDEO_BYTES', 100)
    with pytest.raises(ValueError, match='too large'):
        add(db, movie())
    assert os.listdir(photos.photo_dir(_PATH[0])) == before


@pytest.mark.parametrize('cut', range(8, 700, 23))
def test_a_damaged_file_is_refused_or_kept_but_never_an_error(tmp_path, cut):
    p = tmp_path / 'v.mp4'
    data = movie(extra=apple(), gps=True)
    for damaged in (data[:-cut], data[:-cut] + b'\xff' * cut):     # cut short; its size right, its end nonsense
        p.write_bytes(damaged)
        try:
            videos.clean(p)
        except ValueError:
            pass


def _add(client, *files):                               # noqa: F811
    return client.post('/activities/r2/photos', data={'photos': [(io.BytesIO(d), n) for d, n in files]}, follow_redirects=True).get_data(as_text=True)


def test_the_page_takes_photos_and_videos_together(client, app):   # noqa: F811
    page = _add(client, (_jpeg(), 'a.jpg'), (movie(), 'IMG_1.MOV'), (movie(brand=b'isom'), 'b.mp4'), (b'nope', 'c.mp4'))
    assert 'Added 1 photo and 2 videos.' in page and 'c.mp4: that file is not an MP4 or MOV video' in page
    with app.app_context():
        names = [p['filename'] for p in photos.for_activity(database.get_db(), 'r2')]
    assert [photos.is_video(n) for n in names] == [False, False, True, True]
    assert page.count(' data-video>') == 2
    r = client.get(f'/activities/photo/{names[2]}', headers={'Range': 'bytes=0-9'})
    assert r.status_code == 206 and r.mimetype == 'video/mp4'


def test_the_picker_offers_videos(client):              # noqa: F811
    page = client.get('/activities/r2').get_data(as_text=True)
    assert 'Add photos or videos' in page and 'video/quicktime' in page and f'data-max-video="{photos.MAX_VIDEO_BYTES}"' in page


@pytest.fixture(scope='module')
def clip():
    """A real video of one second and a half, in portrait: filmed 320 x 180 (red for 0.4 s, then green, with blue at the right), and turned."""
    import av
    import numpy as np
    out = io.BytesIO()
    with av.open(out, 'w', format='mp4') as f:
        s = f.add_stream('mpeg4', rate=10, width=320, height=180, pix_fmt='yuv420p')
        for n in range(15):
            picture = np.zeros((180, 320, 3), 'uint8')
            picture[:, :, 0 if n < 4 else 1] = 220
            picture[:, 240:] = (0, 0, 220)
            f.mux(s.encode(av.VideoFrame.from_ndarray(picture, format='rgb24')))
        f.mux(s.encode())
    data = bytearray(out.getvalue())
    at = data.index(b'tkhd') + 4 + 40                   # the track's matrix, in version 0 of the box: a quarter turn clockwise
    data[at:at + 36] = u32(0, 1 << 16, 0) + (0xFFFF0000).to_bytes(4, 'big') + u32(0, 0, 180 << 16, 0, 1 << 30)
    return bytes(data)


def _thumb(name):
    from PIL import Image
    with Image.open(os.path.join(photos.photo_dir(_PATH[0]), photos.thumb_name(name))) as img:
        return img.convert('RGB')


def test_a_video_gets_an_upright_thumbnail_half_a_second_in(db, clip):      # noqa: F811
    name = add(db, clip)
    assert photos.thumb_of(name, _PATH[0]) == photos.thumb_name(name)
    img = _thumb(name)
    assert img.size == (180, 320)
    top, bottom = img.getpixel((90, 20)), img.getpixel((90, 300))
    assert top[1] > 120 > top[0], 'green: the red ones come before half a second'
    assert bottom[2] > 120 > bottom[1], 'the right side is at the bottom after a quarter turn clockwise'


def test_a_video_that_cannot_be_decoded_is_kept_without_one(db):       # noqa: F811
    name = add(db, movie())
    assert photos.thumb_of(name, _PATH[0]) is None and photos.thumb_of('act_000000000001.jpg', _PATH[0])
    assert not [f for f in os.listdir(photos.photo_dir(_PATH[0])) if f.startswith(photos.thumb_name(name))]


def test_a_decoder_that_never_ends_is_stopped(db, clip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(photos, 'THUMB_TIMEOUT_S', 0.01)
    name = add(db, clip)
    assert kept(name) and photos.thumb_of(name, _PATH[0]) is None


def test_the_thumbnail_goes_with_its_video(db, clip):  # noqa: F811
    name = add(db, clip)
    pid = db.execute('SELECT id FROM ActivityPhoto WHERE filename=?', [name]).fetchone()[0]
    photos.delete(db, pid, 'r1', _PATH[0])
    assert not [f for f in os.listdir(photos.photo_dir(_PATH[0])) if f.startswith(name[:-4])]


def test_videos_from_before_get_theirs_one_time(db, clip):     # noqa: F811
    old, unreadable = add(db, clip), add(db, movie())
    thumb = os.path.join(photos.photo_dir(_PATH[0]), photos.thumb_name(old))
    os.remove(thumb)
    db.execute('UPDATE Settings SET videoThumbsDone=0 WHERE id=1')
    assert photos.thumbs_for_videos(db, _PATH[0]) == 1 and os.path.exists(thumb)
    os.remove(thumb)
    assert photos.thumbs_for_videos(db, _PATH[0]) == 0 and not os.path.exists(thumb), 'only the first time'
    assert photos.thumb_of(unreadable, _PATH[0]) is None


def test_the_apps_get_the_thumbnail(mine, clip):
    (video,) = _send(mine, clip).get_json()['photos']
    assert video['video'] and video['thumb_url'] == video['url'][:-4] + '_t.jpg'
    r = mine.get(video['thumb_url'], headers=mine.H)
    assert r.status_code == 200 and r.data[:2] == b'\xff\xd8'


def test_the_pages_show_the_thumbnail_and_not_the_video(client, clip):      # noqa: F811
    client.post('/activities/r2/photos', data={'photos': [(io.BytesIO(clip), 'clip.mp4', 'video/mp4')]})
    page = client.get('/activities/r2').get_data(as_text=True)
    added = page[:page.rindex('</figure>')].rsplit('<figure', 1)[1]       # the last one
    assert '_t.jpg' in added and '<video' not in added and 'photo-play' in added
    name = re.search(r'act_[0-9a-f]{12}', added)[0]
    tiles = client.get('/gallery?part=1').get_data(as_text=True).split('<figure')
    (tile,) = [t for t in tiles if name in t]
    assert f'{name}_t.jpg' in tile and '<video' not in tile and 'gallery-play' in tile


def _send(phone, data, name='video.mp4', kind='video/mp4', activity='r1', **fields):       # noqa: F811
    return phone.post(f'/api/v1/activities/{activity}/photos?videos=1', headers=phone.H, data={'file': (io.BytesIO(data), name, kind), **fields})


@pytest.fixture
def mine(phone):                                        # noqa: F811
    """The phone, with an activity of its athlete (r1) and one of a friend (sams)."""
    from tests.test_ios_api import add as activity
    activity(phone, 'r1', 'Run', '2026-10-01', dist=5000)
    activity(phone, 'sams', 'Run', '2026-10-01', dist=5000, rider=2)
    return phone


def test_the_app_adds_a_video_one_time(mine):
    first = _send(mine, movie(), client_id='abc', caption='The drop')
    again = _send(mine, movie(), client_id='abc')       # the reply was lost
    assert first.status_code == again.status_code == 201
    (video,) = again.get_json()['photos']
    assert video['video'] and video['caption'] == 'The drop' and video['thumb_url'] is None
    assert mine.get(video['url'], headers=mine.H).data[4:8] == b'ftyp'
    assert _send(mine, movie(brand=b'isom'), name='v', kind='video/quicktime').get_json()['photos'][1]['video']
    assert _send(mine, _jpeg(), name='photo.jpg', kind='image/jpeg').get_json()['photos'][2]['video'] is False


def test_a_second_try_during_the_first_leaves_one_video(mine, monkeypatch):
    """Both pass the check for the client_id; the database then refuses the second."""
    folder = photos.photo_dir(mine.app_.config['DATABASE'])
    _send(mine, movie(), client_id='abc')
    monkeypatch.setattr(photos, 'have', lambda db, key: False)
    again = _send(mine, movie(), client_id='abc')
    assert again.status_code == 201 and len(again.get_json()['photos']) == 1
    assert len([n for n in os.listdir(folder) if n.endswith('.mp4')]) == 1


def test_the_app_is_told_why_a_video_is_refused(mine, monkeypatch):
    r = _send(mine, b'nope' * 10)
    assert r.status_code == 422 and 'not an MP4 or MOV' in r.get_json()['error']
    monkeypatch.setattr(photos, 'MAX_VIDEO_BYTES', 100)
    r = _send(mine, movie())
    assert r.status_code == 422 and 'too large' in r.get_json()['error']
    assert _send(mine, movie(), activity='sams').status_code == 404
    assert mine.get('/api/v1/ping', headers=mine.H).get_json()['api'] >= 33


def test_the_largest_video_fits_in_a_request_of_the_app():
    from services import limits
    assert limits.MAX_PHONE_REQUEST < photos.MAX_VIDEO_BYTES < limits.MAX_PHONE_VIDEO < limits.MAX_PAGE_REQUEST
