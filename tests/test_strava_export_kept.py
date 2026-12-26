"""A Strava export is kept after it's imported (services/strava_export.py), so it can be imported again without uploading it. Full app, throwaway
DB; the import's background thread runs straight through."""
import io
import json
import os
import threading
import zipfile

import pytest

import app as app_module
import config
import database
from services import credentials, jobs, strava_export

GPX = ('<?xml version="1.0"?><gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Tour</name><trkseg>'
       + ''.join(f'<trkpt lat="{50.4 + i * 0.0001:.5f}" lon="-4.7"><ele>50</ele><time>2026-07-04T09:{i // 60:02d}:{i % 60:02d}Z</time></trkpt>'
                 for i in range(0, 600, 10))
       + '</trkseg></trk></gpx>')
CSV_HEAD = 'Activity ID,Activity Date,Activity Name,Activity Type,Elapsed Time,Distance,Moving Time,Elapsed Time,Distance,Filename\n'
ROW = '101,"Jul 4, 2026, 9:00:00 AM",Tour,Ride,600,0.66,590,600,660,activities/101.gpx\n'
MANUAL = '102,"Jul 5, 2026, 9:00:00 AM",Typed in,Ride,3600,20.0,3600,3600,20000,\n'


class _NoThread:
    """The app's own background threads don't run at all; the import's job is run by _post, as the worker would."""
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        db.commit()
    return a


@pytest.fixture
def client(app):
    c = app.test_client()
    with app.app_context(), c.session_transaction() as sess:
        sess['logged_in'], sess['av'] = True, credentials.auth_version()
    return c


def _export(*rows, extra=b''):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('activities.csv', CSV_HEAD + ''.join(rows or [ROW]))
        z.writestr('activities/101.gpx', GPX)
        if extra:
            z.writestr('padding.bin', extra)
    return buf.getvalue()


def _files_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('ride.gpx', GPX)
    return buf.getvalue()


def _post(client, url, data):
    """The import's last word, as JSON text: the error it was refused with, or the last thing the job it queued said, run here as the worker
    would run it."""
    d = client.post(url, data=data).get_json()
    if 'job' not in d:
        return json.dumps(d)
    jobs.run_queued(client.application)
    with client.application.app_context():
        return json.dumps(jobs.events(database.get_db(), d['job'])[-1])


def _upload(client, data, name='export.zip', **form):
    return _post(client, '/import/upload', {'riderId': '1', 'zipfile': (io.BytesIO(data), name), **form})


def _dir(app):
    return os.path.join(os.path.dirname(app.config['DATABASE']), 'strava_exports')


def _keep_for_leftover(app, rider_id=2):
    """A kept export of Sam's (2), from when he could be picked on the Import page: a leftover athlete's now, as an upgrade finds it."""
    with app.app_context():
        db = database.get_db()
        os.makedirs(_dir(app), exist_ok=True)
        tmp = os.path.join(_dir(app), 'upload.zip')
        with open(tmp, 'wb') as f:
            f.write(_export())
        strava_export.keep(db, app.config['DATABASE'], rider_id, tmp, 1, False, True)
        strava_export.note_read(db, rider_id)


def _row(app, rider_id=1):
    with app.app_context():
        r = database.get_db().execute('SELECT * FROM StravaExport WHERE riderId=?', [rider_id]).fetchone()
        return dict(r) if r else None


def test_an_export_is_kept_and_recorded(app, client):
    data = _export(ROW, MANUAL)
    done = _upload(client, data)
    assert '"complete": true' in done and '"kept": true' in done
    assert os.listdir(_dir(app)) == ['1.zip']                                   # named for the rider, and no upload left behind
    assert open(os.path.join(_dir(app), '1.zip'), 'rb').read() == data
    r = _row(app)
    assert r['sizeBytes'] == len(data) and r['activities'] == 2 and r['photos'] == 1 and r['segments'] == 0
    page = client.get('/import').get_data(as_text=True)
    assert 'Strava export kept' in page and 'Import again' in page and 'reads exports differently' not in page


def test_import_again_reads_the_kept_file_and_leaves_it(app, client):
    _upload(client, _export())
    with app.app_context():
        db = database.get_db()
        db.execute("UPDATE StravaExport SET readAt='2020-01-01 00:00:00', readerVersion='older'")
        db.commit()
    assert 'reads exports differently' in client.get('/import').get_data(as_text=True)    # a release that reads exports differently says so
    done = _post(client, '/import/strava-export/1/again', {'importPhotos': '1', 'importSegments': '1'})
    assert '"complete": true' in done and '"unchanged": 1' in done
    assert os.path.isfile(os.path.join(_dir(app), '1.zip'))
    r = _row(app)
    assert r['readAt'] > '2020' and r['readerVersion'] != 'older' and r['segments'] == 1
    assert 'reads exports differently' not in client.get('/import').get_data(as_text=True)


def test_a_second_export_replaces_the_first(app, client):
    _upload(client, _export())
    bigger = _export(ROW, MANUAL, extra=b'x' * 5000)
    _upload(client, bigger)
    assert os.listdir(_dir(app)) == ['1.zip'] and os.path.getsize(os.path.join(_dir(app), '1.zip')) == len(bigger)
    assert _row(app)['activities'] == 2


def test_not_kept_when_unticked_and_other_uploads_are_never_kept(app, client):
    assert '"kept"' not in _upload(client, _export(), keepExport='0')
    assert '"complete": true' in _upload(client, _files_zip(), name='rides.zip')
    assert '"complete": true' in _upload(client, GPX.encode(), name='ride.gpx')
    assert 'Not a valid zip file' in _upload(client, b'not a zip', name='broken.zip')
    assert os.listdir(_dir(app)) == [] and _row(app) is None


def test_an_upload_is_always_the_owners(app, client):
    """The Import page's Athlete picker is gone: a form that still sends one changes nothing."""
    _upload(client, _export(), riderId='2')
    assert os.listdir(_dir(app)) == ['1.zip'] and _row(app, 2) is None


def test_deleting_the_export_or_its_rider_deletes_the_file(app, client):
    _upload(client, _export())
    _keep_for_leftover(app)
    assert sorted(os.listdir(_dir(app))) == ['1.zip', '2.zip']
    client.post('/import/strava-export/1/delete')
    assert os.listdir(_dir(app)) == ['2.zip'] and _row(app) is None
    client.post('/athletes/2/delete')
    assert os.listdir(_dir(app)) == [] and _row(app, 2) is None
    assert 'Strava export kept' not in client.get('/import').get_data(as_text=True)


def test_a_record_without_its_file_is_dropped(app, client):
    """A restored backup brings StravaExport rows but not the files (they're left out of the backup)."""
    _upload(client, _export())
    os.unlink(os.path.join(_dir(app), '1.zip'))
    assert 'Strava export kept' not in client.get('/import').get_data(as_text=True)
    assert _row(app) is None
    assert 'no longer has that export' in _post(client, '/import/strava-export/1/again', {})


def test_an_upload_left_behind_is_cleared(app, client):
    left = os.path.join(strava_export.export_dir(app.config['DATABASE']), strava_export.UPLOAD_PREFIX + 'crashed.zip')
    open(left, 'wb').write(b'x')
    os.utime(left, (0, 0))
    _upload(client, _export())
    assert os.listdir(_dir(app)) == ['1.zip']


@pytest.fixture(autouse=True)
def _nothing_advised(monkeypatch):
    monkeypatch.setattr(strava_export, 'REIMPORT_ADVISED', [])      # a release's own lines aren't these tests' business


def _advise(monkeypatch, *lines):
    monkeypatch.setattr(strava_export, 'REIMPORT_ADVISED', [(f'9.{i}', line) for i, line in enumerate(lines)])


def test_a_release_that_advises_it_asks_for_the_export_again(app, client, monkeypatch):
    _upload(client, _export())
    page = client.get('/import').get_data(as_text=True)
    assert 'Strava export again' not in page
    _advise(monkeypatch, 'Photos on runs')
    page = client.get('/import').get_data(as_text=True)
    assert 'Import your Strava export again' in page and 'Photos on runs' in page and "Headwind kept the export here" in page
    assert 'Import your Strava export again' in client.get('/settings/').get_data(as_text=True)          # the notices bar says so on every other page
    _post(client, '/import/strava-export/1/again', {})
    assert 'Strava export again' not in client.get('/import').get_data(as_text=True)


def test_an_export_not_kept_is_asked_for_by_upload(app, client, monkeypatch):
    _upload(client, _export(), keepExport='0')
    _advise(monkeypatch, 'Photos on runs')
    page = client.get('/import').get_data(as_text=True)
    assert "Headwind did not keep the export" in page and f'importAgain(1' not in page
    _upload(client, _export(), keepExport='0')                  # uploaded again, still not kept: done all the same
    assert 'Strava export again' not in client.get('/import').get_data(as_text=True)


def test_not_now_waits_for_a_newer_line(app, client, monkeypatch):
    _upload(client, _export())
    _advise(monkeypatch, 'Photos on runs')
    client.post('/import/strava-export/1/not-now')
    assert 'Strava export again' not in client.get('/import').get_data(as_text=True)
    _advise(monkeypatch, 'Photos on runs', 'Commutes on walks')
    page = client.get('/import').get_data(as_text=True)
    assert 'Commutes on walks' in page and 'Photos on runs' in page          # everything since the last import, not since Not now


def test_only_riders_who_imported_an_export_are_asked(app, client, monkeypatch):
    _upload(client, _files_zip(), name='rides.zip')            # files, not an export: the owner isn't asked
    _keep_for_leftover(app)
    _advise(monkeypatch, 'Photos on runs')
    with app.app_context():
        db = database.get_db()
        assert strava_export.advice(db, app.config['DATABASE']) == []      # nor a leftover athlete, who is on no page (test_leftover_athletes)
        assert [r[0] for r in db.execute('SELECT riderId FROM StravaExportRead')] == [2]      # what they imported is kept, until...
    client.post('/athletes/2/delete')
    with app.app_context():
        assert database.get_db().execute('SELECT COUNT(*) FROM StravaExportRead').fetchone()[0] == 0


def test_riders_who_imported_before_it_was_recorded_are_asked(app, client, monkeypatch):
    """An install upgraded to this version: an export imported before shows in ImportSeen, StravaBike or StravaKit, or is still kept."""
    _upload(client, _export(), keepExport='0')
    with app.app_context():
        db = database.get_db()
        db.execute('DROP TABLE StravaExportRead')
        db.execute("INSERT INTO StravaBike (riderId, name) VALUES (2, 'Old bike')")
        strava_export.ensure_schema(db)
        db.commit()
        assert [tuple(r) for r in db.execute('SELECT riderId, advised FROM StravaExportRead ORDER BY riderId')] == [(1, 0), (2, 0)]
        _advise(monkeypatch, 'Photos on runs')
        assert [a['riderId'] for a in strava_export.advice(db, app.config['DATABASE'])] == [1]    # not the leftover athlete (2): on no page
