"""The demo's photos (demo/demo_photos.py): only CC0 files that are still the ones looked at, each on an activity that passes the spot in daylight
and in season; and what carries them to the demo (the push), into its data folder, and back after each night's reset."""
import io
import os
import sqlite3
import subprocess
import sys
import tarfile

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'demo'))

import demo_photos  # noqa: E402
import publish_demo  # noqa: E402
from services import demo  # noqa: E402
from tests.test_demo_builder import _add, _audit, _db, real  # noqa: E402, F401

SPOT = (53.3647, -1.8167)


def _photo(tmp_path, sha='a' * 40, months=range(1, 13), sports=None, caption='A view', spot=SPOT):
    f = tmp_path / f'{sha}.jpg'
    Image.new('RGB', (800, 600), 'green').save(f, 'JPEG')
    return (f'{sha[:4]}.jpg', sha, 'Someone', *spot, months, sports, caption), {sha: str(f)}


def _attach(path, photos, files):
    from flask import Flask
    import database
    app = Flask('t')
    app.config['DATABASE'] = path
    with app.app_context():
        db = database.get_db()
        got = demo_photos.attach(db, path, 1, files, photos)
        rows = [dict(r) for r in db.execute('SELECT * FROM ActivityPhoto ORDER BY activityId, position')]
        database.close_db()
    return got, rows


def test_the_list_is_well_formed():
    assert len({p[1] for p in demo_photos.PHOTOS}) == len(demo_photos.PHOTOS)
    for title, sha1, who, lat, lng, months, _, caption in demo_photos.PHOTOS:
        assert len(sha1) == 40 and who and set(months) <= set(range(1, 13)) and len(caption or '') <= 200, title
        assert 52 < lat < 55 and -5 < lng < -1, title


def test_only_the_same_cc0_file_is_used():
    page = lambda lic, sha: {'imageinfo': [{'sha1': sha, 'thumburl': 'u', 'extmetadata': {'LicenseShortName': {'value': lic}}}]}
    assert demo_photos.usable(page('CC0', 'x'), 'x') == 'u'
    assert demo_photos.usable(page('CC BY-SA 4.0', 'x'), 'x') is None
    assert demo_photos.usable(page('CC0', 'y'), 'x') is None
    assert demo_photos.usable({'missing': True}, 'x') is None


def test_a_photo_goes_on_the_latest_activity_that_suits_it(tmp_path):
    path = _db(tmp_path / 'demo.db', riders=('Alex', 'Sam'))
    _add(path, 'old', 'Ride', *SPOT, when='2025-06-01T10:00:00')
    _add(path, 'match', 'Ride', *SPOT, when='2025-07-01T10:00:00')
    _add(path, 'dark', 'Ride', *SPOT, when='2025-08-01T20:00:00')
    _add(path, 'winter', 'Ride', *SPOT, when='2025-12-01T10:00:00')
    _add(path, 'run', 'Run', *SPOT, sport='Run', when='2025-08-02T10:00:00')
    _add(path, 'away', 'Ride', 54.0, -2.1, when='2025-08-03T10:00:00')
    _add(path, 'friend', 'Ride', *SPOT, rider=2, when='2025-08-04T10:00:00')
    photo, files = _photo(tmp_path, months=range(5, 10), sports=('Ride',))
    got, rows = _attach(path, [photo], files)
    assert got == (1, 1)
    r = rows[0]
    assert r['activityId'] == 'match' and r['caption'] == 'A view' and r['placedBy'] == 'exif' and (r['lat'], r['lng']) == SPOT
    assert r['takenAt'].startswith('2025-07-01T10:00:') and r['sourceKey'] == 'commons:' + 'a' * 40
    assert sorted(os.listdir(tmp_path / 'rideimg')) == sorted([r['filename'], r['filename'][:-4] + '_t.jpg'])


def test_an_activity_gets_only_so_many_in_the_order_they_were_passed(tmp_path):
    path = _db(tmp_path / 'demo.db')
    _add(path, 'a1', 'Ride', *SPOT)
    photos, files = [], {}
    for i in range(6):                                                # the last on the list is the first one passed
        p, f = _photo(tmp_path, sha=str(i) * 40, spot=(SPOT[0] + 0.00004 * (100 - i * 10), SPOT[1] + 0.00004 * (100 - i * 10)))
        photos.append(p)
        files.update(f)
    got, rows = _attach(path, photos, files)
    assert got == (demo_photos.MAX_EACH, 1)
    assert [r['takenAt'] for r in rows] == sorted(r['takenAt'] for r in rows) and [r['position'] for r in rows] == [0, 1, 2, 3]


def test_the_audit_checks_where_photos_are_pinned(tmp_path, real):  # noqa: F811
    path = _db(tmp_path / 'demo.db')
    _add(path, 'imp_a1', 'Morning Ride', *SPOT)
    photo, files = _photo(tmp_path)
    _attach(path, [photo], files)
    assert _audit(real, path).returncode == 0
    c = sqlite3.connect(path)
    c.execute('UPDATE ActivityPhoto SET lat=52.5005, lng=-1.0005')
    c.commit()
    c.close()
    assert _audit(real, path).returncode == 2


def test_the_reset_restores_the_photos_and_moves_their_times(tmp_path):
    clean, live_dir = tmp_path / 'clean', tmp_path / 'live'
    clean.mkdir()
    (live_dir / 'rideimg').mkdir(parents=True)
    (live_dir / 'rideimg' / 'junk.jpg').write_bytes(b'x')
    path = _db(clean / 'pristine.db')
    _add(path, 'a1', 'Ride', *SPOT)
    photo, files = _photo(tmp_path)
    _, rows = _attach(path, [photo], files)
    live = str(live_dir / 'bike.db')
    assert demo.reset_now(live, path, None, None, str(clean / 'rideimg'), str(live_dir / 'rideimg')) is True
    assert sorted(os.listdir(live_dir / 'rideimg')) == sorted(os.listdir(clean / 'rideimg'))
    demo.rebase_dates(live, 7)
    c = sqlite3.connect(live)
    start, taken = c.execute('SELECT a.startDateLocal, p.takenAt FROM Activity a JOIN ActivityPhoto p ON p.activityId = a.id').fetchone()
    c.close()
    assert start[:10] == '2025-06-08' and taken[:10] == '2025-06-08' and taken[10:] == rows[0]['takenAt'][10:]


@pytest.mark.skipif(sys.platform == 'win32', reason='a POSIX shell command, run on the demo\'s Linux machine')
@pytest.mark.parametrize('folders', [('bikeimg', 'rideimg'), ('bikeimg',)])
def test_the_push_swaps_the_folders_in_whole(tmp_path, folders):
    out = tmp_path / 'the out'
    for d in ('bikeimg', 'rideimg'):
        if d == 'bikeimg' or len(folders) == 1:                       # rideimg isn't there yet the first time
            (out / d).mkdir(parents=True)
            (out / d / 'old.jpg').write_bytes(b'old')
    (out / 'pristine.db').write_bytes(b'old')
    (out / 'pristine.db.new').write_bytes(b'new')
    tarball = tmp_path / 'images.tar.gz'
    with tarfile.open(tarball, 'w:gz') as tf:
        for d in folders:
            info = tarfile.TarInfo(f'{d}/new.jpg')
            info.size = 3
            tf.addfile(info, io.BytesIO(b'new'))
    subprocess.run(['sh', '-c', publish_demo.swap_in(str(out), str(tarball))], check=True)
    assert sorted(os.listdir(out)) == ['bikeimg', 'pristine.db', 'rideimg'] and not tarball.exists()
    assert os.listdir(out / 'bikeimg') == ['new.jpg'] and (out / 'pristine.db').read_bytes() == b'new'
    assert os.listdir(out / 'rideimg') == (['new.jpg'] if 'rideimg' in folders else ['old.jpg'])
