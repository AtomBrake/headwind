"""The file each activity came in, kept beside the database (services/originals.py): kept from an upload, the phone, Garmin and a Strava export,
given back by Download original, swept when the activity has gone for good, carried by a backup when its box is ticked, and switched off in
Settings. Full app, throwaway DB; Garmin is a stand-in."""
import gzip
import io
import json
import os
import zipfile

import pytest

from services import originals
from tests.test_strava_export_kept import GPX, ROW, _export, _upload, app, client      # noqa: F401  (fixtures)
import database


def _single(app, tmp_path, data=GPX, name='ride.gpx'):
    """Import one file as the Import page's upload does (routes/import_rides._process_single_file); returns the activity's id."""
    from routes import import_rides
    p = tmp_path / name
    p.write_bytes(data.encode() if isinstance(data, str) else data)
    with app.app_context():
        events = [json.loads(e[6:]) for e in import_rides._process_single_file(str(p), name, 1) if e.startswith('data: ')]
    return str(next(e for e in events if e.get('complete'))['activity']['id'])


def _db(app):
    return database.get_db()


def _folder(app):
    return os.path.join(os.path.dirname(app.config['DATABASE']), 'originals')


def test_an_upload_keeps_its_file_and_gives_it_back(app, client, tmp_path):
    aid = _single(app, tmp_path)
    with app.app_context():
        row = originals.get(_db(app), aid)
        assert row['format'] == 'gpx' and row['name'] == 'ride.gpx' and row['bytes'] == len(GPX.encode())
        assert gzip.decompress(open(os.path.join(_folder(app), row['file']), 'rb').read()) == GPX.encode()
    page = client.get(f'/activities/{aid}').get_data(as_text=True)
    assert 'Download original GPX' in page and 'Changed here since' not in page
    r = client.get(f'/activities/{aid}/original')
    assert r.status_code == 200 and r.data == GPX.encode() and r.mimetype == 'application/gpx+xml'
    assert '.gpx' in r.headers['Content-Disposition']


def test_the_page_says_what_changed_since(app, client, tmp_path):
    aid = _single(app, tmp_path)
    with app.app_context():
        _db(app).execute("UPDATE Activity SET name='Renamed', sportType='Walk' WHERE id=?", [aid])
        _db(app).commit()
    page = client.get(f'/activities/{aid}').get_data(as_text=True)
    assert 'Changed here: the name, the sport' in page


def test_switched_off_nothing_new_is_kept_and_the_kept_can_be_deleted(app, client, tmp_path):
    first = _single(app, tmp_path)
    assert client.post('/settings/originals', data={'keep': '0'}).status_code == 302
    page = ' '.join(client.get('/settings/backup').get_data(as_text=True).split())
    assert 'Keep the original file of each new activity' in page and '1 kept now' in page and 'Delete the kept files' in page
    other = GPX.replace('2026-07-04', '2026-07-06')
    second = _single(app, tmp_path, other, 'other.gpx')
    with app.app_context():
        assert originals.get(_db(app), first) and not originals.get(_db(app), second)
    client.post('/settings/originals/delete')
    with app.app_context():
        assert originals.usage(_db(app)) == (0, 0) and os.listdir(_folder(app)) == []
    client.post('/settings/originals', data={'keep': ['0', '1']})          # the box ticked again: the hidden 0, then the 1
    with app.app_context():
        assert originals.enabled(_db(app))


def test_it_stays_while_the_activity_can_come_back_and_goes_after(app, client, tmp_path):
    aid = _single(app, tmp_path)
    client.post(f'/activities/{aid}/delete')
    with app.app_context():
        db = _db(app)
        originals.sweep(db)
        assert originals.get(db, aid)                                       # in Recently deleted: it can be restored, file and all
        from services import recently_deleted
        recently_deleted.empty(db, [aid], app.config['DATABASE'])
        db.commit()
        originals.sweep(db)
        assert not originals.get(db, aid) and os.listdir(_folder(app)) == []


def test_a_stray_file_or_a_missing_one_is_cleared(app, client, tmp_path):
    aid = _single(app, tmp_path)
    with app.app_context():
        db = _db(app)
        stray = os.path.join(_folder(app), 'gone_12345678.fit.gz')
        open(stray, 'wb').write(b'x')
        os.utime(stray, (0, 0))                                             # over an hour old: not one being written now
        os.remove(os.path.join(_folder(app), originals.get(db, aid)['file']))
        originals.sweep(db)
        assert os.listdir(_folder(app)) == [] and not originals.get(db, aid)


def test_a_strava_export_keeps_each_file_and_one_saved_before_comes_from_the_kept_export(app, client):
    assert '"complete": true' in _upload(client, _export(ROW))
    with app.app_context():
        db = _db(app)
        assert originals.get(db, '101')['format'] == 'gpx'
        originals.delete_all(db)                                            # as an activity saved before originals were kept
    assert 'Download original' in client.get('/activities/101').get_data(as_text=True)
    r = client.get('/activities/101/original')
    assert r.status_code == 200 and r.data == GPX.encode()


def test_a_ruby_escaped_fit_is_kept_as_the_fit_itself():
    fit = bytes(range(14)) + b'.FIT' + b'\x1b\x00"\\#'
    escaped = b'["' + ''.join(f'\\x{b:02x}' for b in fit).encode() + b'", true]'
    o = originals.attach({'id': 1}, 'fit', escaped, 'a.fit')['_original']
    assert o.data == fit and repr(o) == f'<fit file, {len(fit)} bytes>'


class _Garmin:
    class ActivityDownloadFormat:
        ORIGINAL = 'original'

    def __init__(self, data):
        self.data, self.asked = data, []

    def download_activity(self, gid, dl_fmt=None):
        self.asked.append((gid, dl_fmt))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr(f'{gid}_ACTIVITY.fit', self.data)
        return buf.getvalue()


def test_a_garmin_activity_not_kept_comes_from_garmin(app, client, monkeypatch):
    from services import garmin
    fake = _Garmin(b'FITDATA')
    monkeypatch.setattr(garmin, '_client', lambda: fake)
    monkeypatch.setattr(garmin, 'signed_in', lambda: True)
    with app.app_context():
        db = _db(app)
        db.execute("UPDATE Settings SET garminEmail='a@b.invalid' WHERE id=1")
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, elapsedTime, source) "
                   "VALUES ('garmin_77', 'Lunch', 'Ride', 1, '2026-07-01T12:00:00', 1000, 100, 100, 'garmin')")
        db.commit()
    page = client.get('/activities/garmin_77').get_data(as_text=True)
    assert 'Download original' in page and 'The file from which it came, from Garmin' in page
    r = client.get('/activities/garmin_77/original')
    assert r.status_code == 200 and r.data == b'FITDATA' and fake.asked == [('77', 'original')]
    assert r.headers['Content-Disposition'].endswith('2026-07-01_Lunch.fit')


def test_a_phone_walk_keeps_its_gpx(app):
    from services import workouts
    with app.app_context():
        w, created = workouts.save_from_gpx(1, GPX.encode(), sport='Walk', name='Stroll')
        assert created and originals.get(_db(app), w['id'])['format'] == 'gpx'


def test_a_backup_carries_them_when_ticked(app, client, tmp_path):
    from services import backup
    _single(app, tmp_path)
    for ticked in (True, False):
        work = tmp_path / f'w{ticked}'
        work.mkdir()
        z = zipfile.ZipFile(backup.build(app.config['DATABASE'], str(work), str(tmp_path / 'av'), originals=ticked))
        has = [n for n in z.namelist() if n.startswith('originals/')]
        assert bool(has) == ticked, ticked
        if ticked:
            assert z.getinfo(has[0]).compress_type == zipfile.ZIP_STORED            # gzipped already
            from werkzeug.datastructures import FileStorage
            tmp_dir, _, assets = backup.stage_upload(FileStorage(open(z.filename, 'rb'), 'b.zip'))
            assert os.listdir(assets['originals']) == [has[0].split('/', 1)[1]]


def test_settings_backup_box_is_passed_on(app, client, tmp_path, monkeypatch):
    _single(app, tmp_path)
    started = []
    monkeypatch.setattr('services.downloads.start', lambda *a, **k: started.append(a) or True)
    page = client.get('/settings/backup').get_data(as_text=True)
    assert 'Include the original files' in page
    client.post('/settings/backup/export', data={'originals': '1'})
    client.post('/settings/backup/export', data={})
    assert [a[2]['originals'] for a in started] == [True, False]


def test_a_friends_activity_has_no_original_here(app, client):
    with app.app_context():
        db = _db(app)
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (3, 'Kim', 0)")
        db.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Kim', 'https://kim.example', 't', 3)")
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal) VALUES ('garmin_88', 'Theirs', 'Ride', 3, '2026-07-01T12:00:00')")
        db.commit()
    assert client.get('/activities/garmin_88/original').status_code == 404
    assert '/original' not in client.get('/activities/garmin_88').get_data(as_text=True)
