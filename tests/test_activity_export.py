"""An activity as GPX, TCX and a CSV row (services/activity_export.py), and the pages that offer them: the activity's ⋯ menu, the Select bar's
Download and the zip of every activity in Settings. Files read back by Headwind's own parser keep the sport, heart rate, cadence and power."""
import csv
import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest

import app as app_module
import config
import database
from services import activity_export, credentials
from services import streams as _streams
from services.parser import parse_gpx, parse_tcx

N = 120
TRACK = {'latlng': {'data': [[50.7 + i * 2e-4, -3.5] for i in range(N)]}, 'time': {'data': list(range(0, N * 5, 5))},
         'altitude': {'data': [20.0 + i * 0.1 for i in range(N)]}, 'heartrate': {'data': [140 + i % 10 for i in range(N)]},
         'cadence': {'data': [85] * N}, 'distance': {'data': [i * 22.2 for i in range(N)]}}
INDOOR = {'time': {'data': list(range(0, 600, 5))}, 'watts': {'data': [200 + i % 20 for i in range(120)]},
          'heartrate': {'data': [130] * 120}, 'cadence': {'data': [90] * 120}, 'distance': {'data': [i * 40.0 for i in range(120)]}}
LAPS = json.dumps({'laps': [{'t': 0, 'secs': 300, 'dist': 2400, 'hr': 128, 'watts': 205}, {'t': 300, 'secs': 295, 'dist': 2360, 'hr': 132}]})


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (3, 'Sam', 0)")
        db.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 3)")
        db.execute("INSERT INTO Bike (id, riderId, name, kind) VALUES (1, 1, 'Road bike', 'road')")
        rows = [('run1', 'Évora 10k 🏃', 'Run', 1, None, 'Felt strong & quick <3'),
                ('vr1', 'Trainer', 'VirtualRide', 1, 1, None),
                ('man1', None, 'Walk', 1, None, None),
                ('fr1', "Sam's run", 'TrailRun', 3, None, None)]
        for aid, name, sport, rider, bike, notes in rows:
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, bikeId, startDate, startDateLocal, distance, movingTime, elapsedTime, "
                       "notes, laps) VALUES (?, ?, ?, ?, ?, '2026-07-01T07:00:00Z', '2026-07-01T08:00:00', 4800, 595, 600, ?, ?)",
                       [aid, name, sport, rider, bike, notes, LAPS if aid == 'vr1' else None])
        _streams.save(db, 'run1', json.dumps(TRACK))
        _streams.save(db, 'fr1', json.dumps(TRACK))
        _streams.save(db, 'vr1', json.dumps(INDOOR))
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_a_run_exported_as_gpx_comes_back_a_run_with_its_heart_rate(client):
    r = client.get('/activities/run1/gpx')
    assert r.status_code == 200 and r.mimetype == 'application/gpx+xml'
    assert "filename*=UTF-8''2026-07-01_%C3%89vora_10k.gpx" in r.headers['Content-Disposition']     # the name in its own alphabet; the emoji goes
    text = r.get_data(as_text=True)
    assert '<type>Run</type>' in text and '<desc>Felt strong &amp; quick &lt;3</desc>' in text
    assert '<time>2026-07-01T07:00:00Z</time>' in text                       # the stored UTC start, not 08:00 local stamped Z
    act = parse_gpx(r.data)
    assert act['sportType'] == 'Run' and 'sportGuess' not in act
    s = json.loads(act['streams'])
    assert s['heartrate']['data'][:3] == [140, 141, 142] and s['cadence']['data'][0] == 85
    assert act['averageHeartrate'] == pytest.approx(144.5)


def test_every_sport_round_trips_through_gpx_type(client):
    from services.sports import SPORTS
    with client.application.app_context():
        a = dict(activity_export.load(database.get_db(), 'run1'))
    for sport in SPORTS:
        assert parse_gpx(activity_export.gpx({**a, 'sportType': sport}).encode())['sportType'] == sport, sport


def test_an_indoor_ride_has_no_gpx_but_a_tcx_with_its_laps_and_power(client):
    assert client.get('/activities/vr1/gpx').status_code == 404
    r = client.get('/activities/vr1/tcx')
    assert r.status_code == 200
    root = ET.fromstring(r.data)
    ns = {'t': 'http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2', 'x': 'http://www.garmin.com/xmlschemas/ActivityExtension/v2'}
    act = root.find('.//t:Activity', ns)
    assert act.get('Sport') == 'Biking'
    laps = act.findall('t:Lap', ns)
    assert [l.get('StartTime') for l in laps] == ['2026-07-01T07:00:00Z', '2026-07-01T07:05:00Z']
    assert [len(l.findall('.//t:Trackpoint', ns)) for l in laps] == [60, 60]
    assert laps[0].find('t:AverageHeartRateBpm/t:Value', ns).text == '128'
    back = parse_tcx(r.data)
    assert back['sportType'] == 'VirtualRide' or back['sportType'] == 'Ride'          # TCX knows only Biking: Headwind's own import may ask
    s = json.loads(back['streams'])
    assert s['watts']['data'][:2] == [200, 201] and s['heartrate']['data'][0] == 130
    assert back['movingTime'] == 595


def test_a_runs_tcx_keeps_its_track_and_run_cadence(client):
    root = ET.fromstring(client.get('/activities/run1/tcx').data)
    ns = {'t': 'http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2', 'x': 'http://www.garmin.com/xmlschemas/ActivityExtension/v2'}
    assert root.find('.//t:Activity', ns).get('Sport') == 'Running'
    assert len(root.findall('.//t:Position', ns)) == N and root.find('.//x:RunCadence', ns).text == '85'
    assert root.find('.//t:Activity/t:Notes', ns).text == 'Felt strong & quick <3'


def test_one_typed_in_has_neither(client):
    assert client.get('/activities/man1/gpx').status_code == 404
    assert client.get('/activities/man1/tcx').status_code == 404


def test_the_page_offers_what_each_has(client):
    run = client.get('/activities/run1').get_data(as_text=True)
    assert '/activities/run1/gpx' in run and '/activities/run1/tcx' in run          # a run, not only a ride
    indoor = client.get('/activities/vr1').get_data(as_text=True)
    assert '/activities/vr1/gpx' not in indoor and '/activities/vr1/tcx' in indoor
    manual = client.get('/activities/man1').get_data(as_text=True)
    assert '/activities/man1/gpx' not in manual and '/activities/man1/tcx' not in manual


def test_a_friends_activity_downloads_too(client):
    r = client.get('/activities/fr1/gpx')
    assert r.status_code == 200 and '<type>TrailRun</type>' in r.get_data(as_text=True)


def test_the_zip_says_what_had_no_file(client):
    r = client.post('/activities/bulk/download', data={'id': ['run1', 'vr1', 'man1', 'fr1', 'run1']})
    assert r.status_code == 200 and r.mimetype == 'application/zip'
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == ['2026-07-01_Sams_run.gpx', '2026-07-01_Trainer.tcx', '2026-07-01_Évora_10k.gpx', 'activities.csv']
    rows = list(csv.DictReader(io.StringIO(z.read('activities.csv').decode('utf-8-sig'))))
    assert [(r['Name'], r['File']) for r in rows] == [('Évora 10k 🏃', '2026-07-01_Évora_10k.gpx'), ('Trainer', '2026-07-01_Trainer.tcx'),
                                                      ('Walk', ''), ("Sam's run", '2026-07-01_Sams_run.gpx')]
    trainer = rows[1]
    assert (trainer['Sport'], trainer['Distance (km)'], trainer['Moving time'], trainer['Gear']) == ('Indoor ride', '4.8', '0:09:55', 'Road bike')


def test_only_typed_in_ones_say_so(client):
    r = client.post('/activities/bulk/download', data={'id': ['man1'], 'back': '/activities'})
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert ('error', 'There is no recording to download, because you typed in that activity.') in s['_flashes']


def test_too_many_picked_is_refused_not_cut(client, monkeypatch):
    monkeypatch.setattr(activity_export, 'MAX_PICKED', 2)
    r = client.post('/activities/bulk/download', data={'id': ['run1', 'vr1', 'fr1'], 'back': '/activities'})
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert any('a maximum of 2 activities at one time, and you selected 3' in m for _, m in s['_flashes'])


def test_every_activity_export_is_the_owners_only(client, tmp_path):
    with client.application.app_context():
        db = database.get_db()
        ids = activity_export.all_ids(db, 1)
        assert sorted(ids) == ['man1', 'run1', 'vr1']                              # not the friend's
        got = activity_export._make({'rider': 1}, str(tmp_path), lambda *a, **k: None)
    names = zipfile.ZipFile(got).namelist()
    assert 'activities.csv' in names and len(names) == 3


def test_settings_offers_the_export(client, monkeypatch):
    started = []
    monkeypatch.setattr('services.downloads.start', lambda *a, **k: started.append(a) or True)
    html = client.get('/settings/backup').get_data(as_text=True)
    assert 'Export all activities' in html
    assert client.post('/settings/activities/export').status_code == 302
    assert started[0][0] == 'activities' and started[0][2] == {'rider': 1, 'originals': False, 'photos': False}


def _add_original_and_photos(client):
    """A kept GPX for run1 and two photos on it, as the importers and the activity page leave them."""
    from PIL import Image
    from services import originals, photos
    with client.application.app_context():
        db = database.get_db()
        act = originals.attach({'id': 'run1'}, 'gpx', b'<gpx>the file as it came</gpx>', 'Morning_Run.gpx')
        assert originals.keep(db, 'run1', act)
        for colour in ('red', 'blue'):
            buf = io.BytesIO()
            Image.new('RGB', (40, 30), colour).save(buf, 'PNG')
            photos.save(db, 'run1', buf.getvalue(), config.Config.DATABASE, position=photos.next_position(db, 'run1'))
        db.commit()


def test_the_export_adds_the_originals_and_photos_when_asked(client, tmp_path):
    _add_original_and_photos(client)
    with client.application.app_context():
        got = activity_export._make({'rider': 1, 'originals': True, 'photos': True}, str(tmp_path), lambda *a, **k: None)
    z = zipfile.ZipFile(got)
    assert sorted(z.namelist()) == ['2026-07-01_Trainer.tcx', '2026-07-01_Évora_10k.gpx', 'activities.csv',
                                    'originals/2026-07-01_Évora_10k.gpx', 'photos/2026-07-01_Évora_10k_1.jpg',
                                    'photos/2026-07-01_Évora_10k_2.jpg']
    assert z.read('originals/2026-07-01_Évora_10k.gpx') == b'<gpx>the file as it came</gpx>'
    assert z.read('photos/2026-07-01_Évora_10k_1.jpg')[:2] == b'\xff\xd8'                   # the full-size JPEG, not a thumbnail name
    rows = {r['Headwind id']: r for r in csv.DictReader(io.StringIO(z.read('activities.csv').decode('utf-8-sig')))}
    assert rows['run1']['Original file'] == 'originals/2026-07-01_Évora_10k.gpx'
    assert rows['run1']['Photos'] == 'photos/2026-07-01_Évora_10k_1.jpg; photos/2026-07-01_Évora_10k_2.jpg'
    assert (rows['vr1']['Original file'], rows['vr1']['Photos']) == ('', '')
    assert list(rows['run1'])[-4:] == ['File', 'Original file', 'Photos', 'Headwind id']


def test_without_the_boxes_the_export_is_as_before(client, tmp_path):
    _add_original_and_photos(client)
    with client.application.app_context():
        got = activity_export._make({'rider': 1}, str(tmp_path), lambda *a, **k: None)
    z = zipfile.ZipFile(got)
    assert not [n for n in z.namelist() if '/' in n]
    header = next(csv.reader(io.StringIO(z.read('activities.csv').decode('utf-8-sig'))))
    assert 'Original file' not in header and 'Photos' not in header


def test_two_on_a_day_with_one_name_keep_their_files_apart(client, tmp_path):
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime) "
                   "VALUES ('run2', 'Évora 10k 🏃', 'Run', 1, '2026-07-01T17:00:00Z', '2026-07-01T18:00:00', 4800, 595, 600)")
        _streams.save(db, 'run2', json.dumps(TRACK))
        from services import originals
        for aid in ('run1', 'run2'):
            assert originals.keep(db, aid, originals.attach({'id': aid}, 'fit', b'.FIT' + aid.encode()))
        db.commit()
        got = activity_export._make({'rider': 1, 'originals': True}, str(tmp_path), lambda *a, **k: None)
    z = zipfile.ZipFile(got)
    assert z.read('originals/2026-07-01_Évora_10k.fit') == b'.FITrun1' and z.read('originals/2026-07-01_Évora_10k_2.fit') == b'.FITrun2'
    assert '2026-07-01_Évora_10k_2.gpx' in z.namelist()


def test_settings_offers_the_boxes_and_passes_them_on(client, monkeypatch):
    started = []
    monkeypatch.setattr('services.downloads.start', lambda *a, **k: started.append(a) or True)
    html = client.get('/settings/backup').get_data(as_text=True)
    assert 'name="photos"' not in html                                  # nothing to add yet: no boxes
    _add_original_and_photos(client)
    html = client.get('/settings/backup').get_data(as_text=True)
    assert 'Include the original files (1,' in html and 'Include the photos (2,' in html
    client.post('/settings/activities/export', data={'originals': '1'})
    assert started[0][2] == {'rider': 1, 'originals': True, 'photos': False}


def _paused(client, **cols):
    """run1 with 20 minutes' pause after point 60, and 20 m of drift across it."""
    s = json.loads(json.dumps(TRACK))
    s['time']['data'] = [t + (1200 if i >= 60 else 0) for i, t in enumerate(s['time']['data'])]
    s['altitude']['data'] = [20 + i * 0.5 for i in range(N)]
    s['latlng']['data'][60:] = [[lat - 1.8e-4, lng] for lat, lng in s['latlng']['data'][60:]]
    s['distance']['data'][60:] = [d - 20 for d in s['distance']['data'][60:]]
    with client.application.app_context():
        a = dict(activity_export.load(database.get_db(), 'run1'))
    return {**a, 'streams': json.dumps(s), 'totalElevationGain': 61.0, **cols}


def test_a_gpx_keeps_the_pauses_and_the_climb(client):
    text = activity_export.gpx(_paused(client))
    root = ET.fromstring(text)
    ns = {'g': 'http://www.topografix.com/GPX/1/1'}
    assert [len(seg) for seg in root.findall('.//g:trkseg', ns)] == [60, 60]
    assert [c.tag.rsplit('}', 1)[1] for c in root.find('g:trk', ns)][-3:] == ['extensions', 'trkseg', 'trkseg']    # the order in GPX's schema
    assert parse_gpx(text.encode())['totalElevationGain'] == 61.0


def test_an_uplift_days_gpx_does_not_give_its_climb(client):
    assert 'headwind:climb' not in activity_export.gpx(_paused(client, uplift=1))


def test_another_files_climb_element_is_not_headwinds(client):
    text = activity_export.gpx(_paused(client, totalElevationGain=99.0))
    assert parse_gpx(text.encode())['totalElevationGain'] == 99.0
    assert parse_gpx(text.replace('creator="Headwind"', 'creator="Other"').encode())['totalElevationGain'] < 90
