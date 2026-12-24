"""The auto-import folder (services/import_folder.py): files that appear in HEADWIND_IMPORT_DIR are imported once they've stopped changing, then
moved to imported/ or failed/; each is read once even where it can't be moved. Throwaway database and folder; no weather service."""
import io
import os
import zipfile

import pytest

import database
from services import import_folder, jobs


def gpx(day, lat0=50.4):
    return ('<?xml version="1.0"?><gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
            + ''.join(f'<trkpt lat="{lat0 + i * 0.0003:.5f}" lon="-4.7"><ele>{50 + i}</ele><time>2026-07-{day:02d}T09:{i * 10 // 60:02d}:{i * 10 % 60:02d}Z</time></trkpt>'
                      for i in range(60))
            + '</trkseg></trk></gpx>')


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def box(tmp_path, monkeypatch):
    """The folder, set in the environment."""
    d = tmp_path / 'inbox'
    d.mkdir()
    monkeypatch.setenv(import_folder.ENV, str(d))
    return d


@pytest.fixture
def app(tmp_path, monkeypatch):
    import app as app_module
    import config
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'app.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        d.commit()
    return a


def _run(app, watcher, **kw):
    with app.app_context():
        return watcher.run(database.get_db(), **kw)


def _files(app):
    with app.app_context():
        return [dict(r) for r in database.get_db().execute('SELECT path, status, result, activityId, movedTo, riderId FROM ImportFolderFile ORDER BY id')]


def _activities(app):
    with app.app_context():
        return [tuple(r) for r in database.get_db().execute('SELECT id, riderId FROM Activity ORDER BY startDate')]


def _client(app):
    from services import credentials
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_a_file_is_imported_once_it_has_stopped_changing_and_moved_out_of_the_way(app, box):
    (box / 'Morning_Ride.gpx').write_text(gpx(1), encoding='utf-8')
    w = import_folder.Watcher()
    assert _run(app, w) == 0                            # first seen: it may still be arriving
    assert _activities(app) == []
    assert _run(app, w) == 1                            # the same size and time a look later: read
    (act_id, rider), = _activities(app)
    assert rider == 1                                   # the default athlete until one is chosen
    assert not (box / 'Morning_Ride.gpx').exists() and (box / 'imported' / 'Morning_Ride.gpx').exists()
    f, = _files(app)
    assert f == {'path': 'Morning_Ride.gpx', 'status': 'imported', 'result': 'Imported', 'activityId': act_id,
                 'movedTo': 'imported/Morning_Ride.gpx', 'riderId': 1}
    assert _run(app, w) == 0                            # imported/ isn't looked in


def test_a_file_still_growing_waits(app, box):
    p = box / 'a.gpx'
    p.write_text(gpx(1)[:200], encoding='utf-8')
    w = import_folder.Watcher()
    _run(app, w)
    p.write_text(gpx(1), encoding='utf-8')              # more arrived since the last look
    assert _run(app, w) == 0
    assert _run(app, w) == 1
    assert len(_activities(app)) == 1


def test_check_now_looks_twice_a_moment_apart(app, box):
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')
    slept = []
    assert _run(app, import_folder.Watcher(), quick=True, sleep=slept.append) == 1
    assert slept == [import_folder.QUICK_S] and len(_activities(app)) == 1


def test_one_already_here_is_skipped_and_a_name_taken_in_imported_gets_another(app, box):
    w = import_folder.Watcher()
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')
    _run(app, w, quick=True, sleep=lambda s: None)
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')     # the same ride, synced again
    _run(app, w, quick=True, sleep=lambda s: None)
    assert len(_activities(app)) == 1
    second = _files(app)[-1]
    assert second['status'] == 'skipped' and second['result'] == 'Already here' and second['movedTo'] == 'imported/a (2).gpx'


def test_another_recording_of_one_already_here_counts_as_already_here(app, box):
    (box / 'phone.gpx').write_text(gpx(1), encoding='utf-8')
    (box / 'watch.gpx').write_text(gpx(1).replace('creator="t"', 'creator="watch"').replace('lon="-4.7"', 'lon="-4.70001"'), encoding='utf-8')
    _run(app, import_folder.Watcher(), quick=True, sleep=lambda s: None)
    statuses = sorted(f['status'] for f in _files(app))
    assert len(_activities(app)) == 1 and statuses == ['imported', 'skipped'], _files(app)


def test_what_cant_be_read_goes_to_failed(app, box):
    (box / 'broken.fit').write_bytes(b'not a fit file')
    _run(app, import_folder.Watcher(), quick=True, sleep=lambda s: None)
    f, = _files(app)
    assert f['status'] == 'failed' and f['movedTo'] == 'failed/broken.fit'
    assert (box / 'failed' / 'broken.fit').exists() and _activities(app) == []


def test_subfolders_are_read_but_not_hidden_ones_partial_files_or_other_kinds(app, box):
    (box / 'Wahoo' / '2026').mkdir(parents=True)
    (box / 'Wahoo' / '2026' / 'ride.gpx').write_text(gpx(1), encoding='utf-8')
    (box / '.stversions').mkdir()
    (box / '.stversions' / 'old.gpx').write_text(gpx(2), encoding='utf-8')
    (box / '.syncthing.new.gpx.tmp').write_text(gpx(3), encoding='utf-8')
    (box / 'half.fit.part').write_bytes(b'x')
    (box / 'notes.txt').write_text('hi', encoding='utf-8')
    (box / 'failed').mkdir()
    (box / 'failed' / 'again.gpx').write_text(gpx(4), encoding='utf-8')
    assert set(import_folder.look(str(box))) == {'Wahoo/2026/ride.gpx'}
    _run(app, import_folder.Watcher(), quick=True, sleep=lambda s: None)
    assert (box / 'imported' / 'Wahoo' / '2026' / 'ride.gpx').exists()   # its subfolder kept


def test_a_file_that_cant_be_moved_is_still_read_only_once(app, box, monkeypatch):
    def read_only(*a):
        raise PermissionError(13, 'Permission denied')
    monkeypatch.setattr(import_folder.os, 'replace', read_only)
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')
    w = import_folder.Watcher()
    _run(app, w, quick=True, sleep=lambda s: None)
    assert _run(app, w) == 0 and _run(app, w) == 0      # still there, remembered
    f, = _files(app)
    assert f['status'] == 'imported' and f['movedTo'] is None and (box / 'a.gpx').exists()


def test_a_zip_of_files_is_imported_and_a_strava_export_left_for_the_import_page(app, box):
    with zipfile.ZipFile(box / 'rides.zip', 'w') as z:
        z.writestr('one.gpx', gpx(1))
        z.writestr('two.gpx', gpx(2, lat0=51.0))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('activities.csv', 'Activity ID\n')
    (box / 'export_123.zip').write_bytes(buf.getvalue())
    _run(app, import_folder.Watcher(), quick=True, sleep=lambda s: None)
    files = {f['path']: f for f in _files(app)}
    assert files['rides.zip']['status'] == 'imported' and files['rides.zip']['result'] == '2 imported'
    assert files['export_123.zip']['status'] == 'failed' and 'Strava export' in files['export_123.zip']['result']
    assert len(_activities(app)) == 2


def test_files_wait_while_an_import_from_the_page_runs(app, box):
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')
    with app.app_context():
        jobs.enqueue(database.get_db(), 'import', {})
    w = import_folder.Watcher()
    assert _run(app, w, quick=True, sleep=lambda s: None) == 0
    with app.app_context():
        database.get_db().execute("UPDATE Job SET state='done'")
        database.get_db().commit()
    assert _run(app, w) == 1                            # unchanged since the look that waited


def test_the_page_waits_while_the_folders_files_are_read(app, box, monkeypatch):
    """The other way round: while the folder imports it holds a running Job row, and the Import page's upload and enqueue refuse to start. It
    lets go when done, and a quiet folder holds nothing."""
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')
    c = _client(app)
    seen = {}
    real = import_folder.read_file

    def reading(db, root, rel, rid):
        seen['upload'] = c.post('/import/upload', data={'zipfile': (io.BytesIO(b'x'), 'export.zip')}).get_json()
        seen['enqueue'] = jobs.enqueue(db, 'import', {}, also=(import_folder.HOLD,))     # as the page's _queue
        return real(db, root, rel, rid)
    monkeypatch.setattr(import_folder, 'read_file', reading)
    w = import_folder.Watcher()
    assert _run(app, w) == 0
    with app.app_context():
        assert database.get_db().execute('SELECT COUNT(*) FROM Job').fetchone()[0] == 0     # a look with nothing to read holds nothing
    assert _run(app, w) == 1
    assert seen['upload'] == {'error': 'Headwind now imports files from the import folder. Try again in one minute'}
    assert seen['enqueue'] is None
    with app.app_context():
        assert [tuple(r) for r in database.get_db().execute('SELECT kind, state FROM Job')] == [(import_folder.HOLD, 'done')]
        assert jobs.hold(database.get_db(), import_folder.HOLD, also=('import',)) is not None   # let go: the next can take it


def test_a_missing_folder_is_said_and_nothing_breaks(app, box):
    box.rmdir()
    assert _run(app, import_folder.Watcher()) == 0
    with app.app_context():
        st = import_folder.status(database.get_db())
    assert st['error'].startswith("Headwind cannot read the folder") and st['lookedAt']
    page = _client(app).get('/import').get_data(as_text=True)
    assert "Can&#39;t read the folder" in page or "Headwind cannot read the folder" in page


def test_the_folder_is_the_owners_and_the_page_can_look_now(app, box):
    """No athlete to choose: the files are the owner's, even where the mode with several athletes had picked Sam (2), a leftover now."""
    c = _client(app)
    with app.app_context():
        database.get_db().execute('INSERT INTO ImportFolder (id, riderId) VALUES (1, 2)')
        database.get_db().commit()
    page = c.get('/import').get_data(as_text=True)
    assert 'id="folder"' in page and str(box) in page and 'HEADWIND_IMPORT_DIR</code>.' not in page
    assert 'Import for' not in page and 'name="riderId"' not in page and 'id="riderSelect"' not in page
    assert c.post('/import/folder/athlete', data={'riderId': '2'}).status_code == 404
    (box / 'a.gpx').write_text(gpx(1), encoding='utf-8')
    _run(app, import_folder.Watcher(), quick=True, sleep=lambda s: None)
    assert _activities(app)[0][1] == 1
    assert c.post('/import/folder/check').status_code == 302
    assert import_folder.WAKE.is_set()
    import_folder.WAKE.clear()
    page = c.get('/import').get_data(as_text=True)
    assert 'a.gpx' in page and 'So far 1 imported' in page
    tasks = c.get('/settings/status').get_data(as_text=True)
    assert 'Auto-import folder' in tasks and '1 file: 1 imported' in tasks


def test_without_a_folder_the_page_only_says_how_to_set_one(app, monkeypatch):
    monkeypatch.delenv(import_folder.ENV, raising=False)
    page = _client(app).get('/import').get_data(as_text=True)
    assert 'id="folder"' not in page and 'HEADWIND_IMPORT_DIR' in page
    with app.app_context():
        assert import_folder.Watcher().run(database.get_db()) == 0
