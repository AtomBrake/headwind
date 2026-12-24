"""Copernicus GLO-30 squares kept on this server (services/dem_tiles.py) and the climb checks that use them; no network: the squares are
small GeoTIFFs written here the way the real ones are (tiled, DEFLATE, floating-point predictor), and the host is a fake."""
import io
import json
import math
import struct
import zlib

import pytest
from flask import Flask

import database
from services import dem_tiles, elevation, jobs
from services import streams as _streams
from tests.test_planned_routes import app, client      # noqa: F401  (fixtures: an app with a run, 'run1', and a signed-in client)


# --- A small Cloud Optimized GeoTIFF, written as Copernicus writes theirs -----------------------------------------------------------------

def _predict(tile_bytes, tw):
    """The floating-point predictor (TIFF Technical Note 3): each row's floats split into byte planes, most significant first, then each byte
    minus the one before it."""
    out = bytearray()
    for r in range(len(tile_bytes) // (tw * 4)):
        row = tile_bytes[r * tw * 4:(r + 1) * tw * 4]
        planes = b''.join(bytes(row[i * 4 + b] for i in range(tw)) for b in range(4))
        out += bytes((planes[i] - (planes[i - 1] if i else 0)) & 0xFF for i in range(len(planes)))
    return bytes(out)


def write_cog(path, height_at, lat0, lng0, width=24, height=36, tw=16, th=16, point=True, predictor=3, order='<'):
    """A float32 square of width x height pixels whose NW tie point is (lng0, lat0), covering 1° (so pixel size 1/width by 1/height);
    height_at(row, col) gives each pixel. Internal tiles tw x th, padded at the edges as GDAL pads them."""
    sx, sy = 1 / width, 1 / height
    across, down = -(-width // tw), -(-height // th)
    blocks = []
    for br in range(down):
        for bc in range(across):
            raw = b''.join(struct.pack('>f', height_at(br * th + r, bc * tw + c) if br * th + r < height and bc * tw + c < width else 0.0)
                           for r in range(th) for c in range(tw))
            if predictor == 3:
                blocks.append(zlib.compress(_predict(raw, tw)))
            else:
                le = b''.join(struct.pack(order + 'f', struct.unpack('>f', raw[i:i + 4])[0]) for i in range(0, len(raw), 4))
                blocks.append(zlib.compress(le))
    geokeys = [1, 1, 0, 2, 1024, 0, 1, 2, 1025, 0, 1, 2 if point else 1]
    entries = [  # tag, type, values
        (256, 4, [width]), (257, 4, [height]), (258, 3, [32]), (259, 3, [8]), (262, 3, [1]), (277, 3, [1]), (284, 3, [1]),
        (317, 3, [predictor]), (322, 3, [tw]), (323, 3, [th]), (324, 4, None), (325, 4, [len(b) for b in blocks]), (339, 3, [3]),
        (33550, 12, [sx, sy, 0.0]), (33922, 12, [0.0, 0.0, 0.0, lng0, lat0, 0.0]), (34735, 3, geokeys),
    ]
    codes = {3: 'H', 4: 'I', 12: 'd'}
    sizes = {3: 2, 4: 4, 12: 8}
    data_at = 8
    offsets, pos = [], data_at
    for b in blocks:
        offsets.append(pos)
        pos += len(b)
    entries = [(t, ty, offsets if v is None else v) for t, ty, v in entries]
    ifd_at = pos + (pos & 1)
    extra_at = ifd_at + 2 + 12 * len(entries) + 4
    ifd, extra = bytearray(struct.pack(order + 'H', len(entries))), bytearray()
    for tag, typ, values in entries:
        packed = struct.pack(order + codes[typ] * len(values), *values)
        if len(packed) <= 4:
            ifd += struct.pack(order + 'HHI', tag, typ, len(values)) + packed.ljust(4, b'\0')
        else:
            ifd += struct.pack(order + 'HHII', tag, typ, len(values), extra_at + len(extra))
            extra += packed
            extra += b'\0' * (len(extra) & 1)
    ifd += b'\0\0\0\0'
    out = (b'II' if order == '<' else b'MM') + struct.pack(order + 'HI', 42, ifd_at) + b''.join(blocks)
    out += b'\0' * (ifd_at - len(out)) + bytes(ifd) + bytes(extra)
    with open(path, 'wb') as f:
        f.write(out)
    return out


def slope(row, col):
    """A plane rising 10 m a pixel north and 1 m a pixel east, so bilinear gives exact answers."""
    return 1000.0 - 10.0 * row + col


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    folder = tmp_path / 'dem'
    monkeypatch.setattr(dem_tiles, '_dir_override', str(folder))
    monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: 1 << 40)      # the real disk's room is no part of these tests but those of it
    dem_tiles._open.clear()
    dem_tiles._decoded.clear()
    dem_tiles._failed.clear()
    yield folder
    dem_tiles._open.clear()
    dem_tiles._decoded.clear()
    dem_tiles._failed.clear()


def put(folder, key, **kw):
    folder.mkdir(parents=True, exist_ok=True)
    lat0 = (1 if key[0] == 'N' else -1) * int(key[1:3]) + 1
    lng0 = (1 if key[7] == 'E' else -1) * int(key[8:11])
    return write_cog(folder / f'{key}.tif', kw.pop('height_at', slope), lat0, lng0, **kw)


# --- Naming and reading --------------------------------------------------------------------------------------------------------------

def test_squares_are_named_by_their_south_west_corner():
    assert dem_tiles.key_for(50.5, -3.5) == 'N50_00_W004_00'
    assert dem_tiles.key_for(-33.9, 18.4) == 'S34_00_E018_00'
    assert dem_tiles.key_for(0.2, -0.2) == 'N00_00_W001_00'
    assert dem_tiles.key_for(45.0, 180.0) == 'N45_00_W180_00'
    assert dem_tiles.url_for('N50_00_W004_00') == ('https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N50_00_W004_00_DEM/'
                                                    'Copernicus_DSM_COG_10_N50_00_W004_00_DEM.tif')
    # a simplified line from one square to the one diagonally across passes through a third
    assert dem_tiles.keys_for([(50.9, -3.1), (51.9, -1.9)]) >= {'N50_00_W004_00', 'N51_00_W002_00'}
    assert len(dem_tiles.keys_for([(50.9, -3.1), (51.9, -1.9)])) == 3


@pytest.mark.parametrize('point', [True, False])
@pytest.mark.parametrize('predictor,order', [(3, '<'), (1, '<'), (1, '>')])
def test_heights_are_read_from_the_tiles_between_pixels(cache, point, predictor, order):
    put(cache, 'N50_00_W004_00', point=point, predictor=predictor, order=order)
    shift = 0 if point else 0.5
    # the centre of pixel (row 7, col 5), and halfway between it and (8, 6)
    lat, lng = 51 - (7 + shift) / 36, -4 + (5 + shift) / 24
    lat2, lng2 = 51 - (7.5 + shift) / 36, -4 + (5.5 + shift) / 24
    got = dem_tiles.heights([(lat, lng), (lat2, lng2), (50.001, -3.001)])
    assert got[0] == pytest.approx(slope(7, 5), abs=1e-3)
    assert got[1] == pytest.approx((slope(7, 5) + slope(8, 6)) / 2, abs=1e-3)
    assert got[2] == pytest.approx(slope(35, 23), abs=1e-3)               # clamped to the last pixel, in a padded edge tile


def test_a_point_on_an_internal_tile_edge_reads_both_tiles(cache):
    put(cache, 'N50_00_W004_00')
    lat, lng = 51 - 15.5 / 36, -4 + 15.5 / 24                           # between tiles 0, 1, 2 and 3
    assert dem_tiles.heights([(lat, lng)])[0] == pytest.approx((slope(15, 15) + slope(16, 16)) / 2, abs=1e-3)


def test_a_missing_square_is_named_and_the_sea_has_no_height(cache):
    with pytest.raises(dem_tiles.TilesMissing) as e:
        dem_tiles.heights([(50.5, -3.5), (49.5, -3.5)])
    assert e.value.keys == ['N49_00_W004_00', 'N50_00_W004_00']
    assert not cache.exists()                                           # only a download makes the folder
    put(cache, 'N50_00_W004_00')
    dem_tiles._mark_absent('N49_00_W004_00')
    assert dem_tiles.heights([(50.5, -3.5), (49.5, -3.5)])[1] is None
    assert dem_tiles.status()['count'] == 1 and dem_tiles.status()['sea'] == 1


# --- Downloading ---------------------------------------------------------------------------------------------------------------------

class Host:
    """The bucket: files by key, Range and If-Range honoured, a 404 for any other key. cut: stop a body after this many bytes, once."""

    def __init__(self, files, etag='"v1"'):
        self.files, self.etag, self.cut, self.calls = files, etag, None, []

    def get(self, url, headers=None, stream=False, timeout=None):
        headers = headers or {}
        self.calls.append((url, dict(headers)))
        key = url.rsplit('/', 1)[-1][len('Copernicus_DSM_COG_10_'):-len('_DEM.tif')]
        if key not in self.files:
            return Response(404, b'', {})
        body = self.files[key]
        start = 0
        if 'Range' in headers and headers.get('If-Range') == self.etag:
            start = int(headers['Range'][len('bytes='):-1])
            part = body[start:]
            r = Response(206, part, {'Content-Range': f'bytes {start}-{len(body) - 1}/{len(body)}', 'ETag': self.etag})
        else:
            r = Response(200, body, {'Content-Length': str(len(body)), 'ETag': self.etag, 'Last-Modified': 'Mon, 09 May 2022 14:29:34 GMT'})
        if self.cut is not None:
            r.body, self.cut = r.body[:self.cut], None
        return r


class Response:
    def __init__(self, status, body, headers):
        self.status_code, self.body, self.headers = status, body, headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i + size]


def test_a_download_is_kept_with_where_it_came_from_and_resumes(cache, tmp_path, monkeypatch):
    blob = write_cog(tmp_path / 'src.tif', slope, 51, -4)
    host = Host({'N50_00_W004_00': blob})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)

    host.cut = 300                                                      # the connection drops part-way
    with pytest.raises(dem_tiles.TileError, match='stopped at 300'):
        dem_tiles.download('N50_00_W004_00')
    assert (cache / 'N50_00_W004_00.part').stat().st_size == 300
    assert dem_tiles.status()['partial'] == 1 and dem_tiles.status()['count'] == 0
    with pytest.raises(dem_tiles.TileError, match='a short time ago'):     # not hammered again straight away
        dem_tiles.download('N50_00_W004_00')
    assert len(host.calls) == 1

    dem_tiles._failed.clear()
    assert dem_tiles.download('N50_00_W004_00') == 'downloaded'
    assert host.calls[-1][1]['Range'] == 'bytes=300-' and host.calls[-1][1]['If-Range'] == '"v1"'
    assert (cache / 'N50_00_W004_00.tif').read_bytes() == blob
    meta = json.loads((cache / 'N50_00_W004_00.json').read_text(encoding='utf-8'))
    assert meta['etag'] == '"v1"' and meta['dataset'] == 'copernicus-glo30' and meta['bytes'] == len(blob)
    assert not (cache / 'N50_00_W004_00.part').exists()
    assert dem_tiles.download('N50_00_W004_00') == 'here'
    assert len(host.calls) == 2


def test_a_part_of_a_file_that_changed_on_the_host_starts_again(cache, tmp_path, monkeypatch):
    blob = write_cog(tmp_path / 'src.tif', slope, 51, -4)
    host = Host({'N50_00_W004_00': blob})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    host.cut = 300
    with pytest.raises(dem_tiles.TileError):
        dem_tiles.download('N50_00_W004_00')
    dem_tiles._failed.clear()
    host.etag = '"v2"'                                                  # a new release: If-Range fails, the whole file comes
    assert dem_tiles.download('N50_00_W004_00') == 'downloaded'
    assert (cache / 'N50_00_W004_00.tif').read_bytes() == blob


def test_the_sea_is_remembered_and_junk_is_not_kept(cache, monkeypatch):
    host = Host({'N50_00_W004_00': b'<html>not a tiff</html>'})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    assert dem_tiles.download('N50_00_W010_00') == 'sea'
    assert dem_tiles.have('N50_00_W010_00') and dem_tiles.missing({'N50_00_W010_00'}) == []
    with pytest.raises(dem_tiles.TileError, match='not a readable GeoTIFF'):
        dem_tiles.download('N50_00_W004_00')
    assert sorted(p.name for p in cache.iterdir()) == ['absent.json']
    assert dem_tiles.clear() == 0 and not dem_tiles.have('N50_00_W010_00')


def test_ensure_stops_when_the_setting_goes_off(cache, tmp_path, monkeypatch):
    host = Host({k: write_cog(tmp_path / f'{k}.tif', slope, 51, -4) for k in ('N50_00_W004_00', 'N50_00_W003_00')})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    seen = []
    assert dem_tiles.ensure({'N50_00_W004_00', 'N50_00_W003_00'}, on_each=lambda *a: seen.append(a), keep_going=lambda: not seen) == (1, 0)
    assert dem_tiles.status()['count'] == 1


# --- The climb checks ----------------------------------------------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path):
    flask_app = Flask(__name__)
    flask_app.config['DATABASE'] = str(tmp_path / 'tiles.db')
    with flask_app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rob', 1)")
        d.commit()
        yield d


def add_ride(db, activity_id='a', lat=50.5, lng=-3.5, altitude=None):
    count = 40
    coords = [[lat + i * 0.001, lng] for i in range(count)]                 # north, uphill on the slope: 10 m a pixel of 1/36°
    streams = {'latlng': {'data': coords}, 'distance': {'data': [i * 111.2 for i in range(count)]}}
    streams['altitude'] = {'data': altitude or [0.0] * count}
    db.execute('''INSERT INTO Activity (id, name, sportType, startDateLocal, totalElevationGain, riderId)
                  VALUES (?, 'Up the hill', 'Ride', '2021-04-18T12:00:00', 10, 1)''', [activity_id])
    _streams.save(db, activity_id, streams)
    db.commit()


def test_the_check_reads_squares_here_and_spends_no_daily_budget(db, cache, monkeypatch):
    db.execute("UPDATE Settings SET terrainSource='glo30' WHERE id=1")
    db.commit()
    put(cache, 'N50_00_W004_00')
    add_ride(db)
    monkeypatch.setattr(elevation.requests, 'get', lambda *a, **kw: pytest.fail('Open-Meteo was asked'))
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: pytest.fail('the tile host was asked'))
    result = elevation.inspect(db, 'a', 1)
    assert result['status'] == 'open' and 'recorded_altitude_flat' in result['reasons']
    assert result['ground_gain_m'] == pytest.approx(40 * 0.001 * 36 * 10 - 0.036 * 10, abs=15)   # ~14 m a sample of 111 m
    state = elevation.backfill_state(db, 1)
    assert state['requests_today'] == 0 and state['source'] == 'glo30' and not state['quota_reached']


def test_the_check_downloads_a_square_it_needs_and_fails_softly_when_it_cant(db, cache, tmp_path, monkeypatch):
    db.execute("UPDATE Settings SET terrainSource='glo30' WHERE id=1")
    db.commit()
    add_ride(db, 'a')
    host = Host({})                                                     # the host is down: every key fails
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: Response(503, b'', {}))
    with pytest.raises(elevation.ElevationLookupError):
        elevation.inspect(db, 'a', 1)
    assert db.execute("SELECT status FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()[0] == 'failed'   # tried again next time

    dem_tiles._failed.clear()
    host.files['N50_00_W004_00'] = write_cog(tmp_path / 'src.tif', slope, 51, -4)
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    assert elevation.backfill_missing(db, 1, pause=0) == (1, 0)
    assert len(host.calls) == 1 and dem_tiles.status()['count'] == 1


def test_open_meteo_stays_the_default_for_checks(db, cache, monkeypatch):
    put(cache, 'N50_00_W004_00')
    add_ride(db)
    asked = []

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {'elevation': [5.0] * len(asked[-1]['latitude'].split(','))}

    monkeypatch.setattr(elevation.requests, 'get', lambda url, params, timeout: asked.append(params) or Answer())
    elevation.inspect(db, 'a', 1)
    assert asked and elevation.backfill_state(db, 1)['requests_today'] == 1


def test_a_route_export_uses_squares_here_and_open_meteo_for_the_rest(cache, monkeypatch):
    asked = []

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {'elevation': [7.0]}

    monkeypatch.setattr(elevation.requests, 'get', lambda url, params, timeout: asked.append(params) or Answer())
    assert elevation.fetch_elevation_m([{'lat': 50.5, 'lng': -3.5}]) == [7.0] and asked
    put(cache, 'N50_00_W004_00')
    asked.clear()
    assert elevation.fetch_elevation_m([{'lat': 51 - 7 / 36, 'lng': -4 + 5 / 24}])[0] == pytest.approx(slope(7, 5), abs=1e-3)
    assert not asked


def test_needed_squares_come_from_the_tracks_privacy_zones_too(db):
    from services import tracks
    add_ride(db, 'a', lat=50.5, lng=-3.5)
    add_ride(db, 'b', lat=52.5, lng=1.5)
    add_ride(db, 'c', lat=52.6, lng=1.6)
    db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, riderId) VALUES ('swim', 'Swim', 'Swim', '2021-04-18', 1)")
    tracks.fill(db)
    assert dem_tiles.needed(db, 1) == ['N52_00_E001_00', 'N50_00_W004_00']           # the square most activities need first
    db.execute('''INSERT INTO PrivacyZone (riderId, name, lat, lng, radiusM, bearing, shift, createdAt)
                  VALUES (1, 'Home', 52.56, 1.55, 12000, 0, 0, 0)''')                                    # all of 'b' and 'c'
    assert dem_tiles.needed(db, 1) == ['N52_00_E001_00', 'N50_00_W004_00']           # looked up here: the zone hides nothing
    db.execute("INSERT INTO ActivityCheck (activityId, kind, status) VALUES ('a', 'climb', 'fine')")      # done: not needed
    assert dem_tiles.needed(db, 1) == ['N52_00_E001_00']


# --- Settings ------------------------------------------------------------------------------------------------------------------------

def test_choosing_the_squares_downloads_them_in_the_background(app, client, cache, tmp_path, monkeypatch):
    from services import tracks
    host = Host({'N50_00_W004_00': write_cog(tmp_path / 'src.tif', slope, 51, -4)})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    with app.app_context():
        d = database.get_db()
        add_ride(d, 'up', lat=50.5, lng=-3.5)
        tracks.fill(d)
    page = client.get('/settings/maps').get_data(as_text=True)
    assert 'On this server' in page and 'can thus see approximately where you were' in ' '.join(page.split()) and 'Delete downloaded squares' not in page

    client.post('/settings/climbs', data={'units': 'metric', 'elevationCheckOptInShown': '1', 'elevationCheckOptIn': '1', 'terrainSource': 'glo30'})
    assert not host.calls                                               # nothing downloads while the page waits
    with app.app_context():
        d = database.get_db()
        assert d.execute('SELECT terrainSource FROM Settings WHERE id=1').fetchone()[0] == 'glo30'
        job = jobs.active(d, 'dem_tiles')
        assert job
    jobs.run_queued(app)
    assert dem_tiles.status()['count'] == 1
    with app.app_context():
        # the fixture's own run is in another square, which this host has as sea
        assert jobs.get(database.get_db(), job['id'])['progress'] == {'done': 2, 'failed': 0, 'total': 2, 'squares': 2}
    page = client.get('/settings/maps').get_data(as_text=True)
    assert 'On this server: 1 square' in page and 'Copernicus DEM GLO-30' in page and 'Delete downloaded squares' in page

    # saving again queues nothing; the button does, and finds nothing to fetch
    client.post('/settings/climbs', data={'units': 'metric', 'elevationCheckOptInShown': '1', 'elevationCheckOptIn': '1', 'terrainSource': 'glo30'})
    with app.app_context():
        assert not jobs.active(database.get_db(), 'dem_tiles')
    client.post('/settings/terrain/download')
    jobs.run_queued(app)
    assert len(host.calls) == 2

    client.post('/settings/terrain/clear')
    assert dem_tiles.status()['count'] == 0

    client.post('/settings/climbs', data={'units': 'metric', 'elevationCheckOptInShown': '1', 'terrainSource': 'glo30'})   # off: nothing queued
    client.post('/settings/terrain/download')
    with app.app_context():
        assert not jobs.active(database.get_db(), 'dem_tiles')


# --- Busiest first, deleted once checked, and the room on the disk --------------------------------------------------------------------

def cog(tmp_path, key):
    lat0 = (1 if key[0] == 'N' else -1) * int(key[1:3]) + 1
    lng0 = (1 if key[7] == 'E' else -1) * int(key[8:11])
    return write_cog(tmp_path / f'src-{key}.tif', slope, lat0, lng0)


def glo30(db, keep):
    db.execute('UPDATE Settings SET terrainSource=?, terrainKeep=? WHERE id=1', ['glo30', 1 if keep else 0])
    db.commit()


def watched(host, seen):
    """host.get, noting which squares were here as each was asked for."""
    def get(url, **kw):
        seen.append(sorted(dem_tiles.on_disk()))
        return host.get(url, **kw)
    return get


def asked(host):
    return [url.rsplit('_COG_10_', 1)[1][:-len('_DEM.tif')] for url, _ in host.calls]


def test_not_keeping_checks_the_busiest_square_first_and_deletes_each_once_done(db, tmp_path, monkeypatch):
    glo30(db, keep=False)
    add_ride(db, 'n1', lat=52.5, lng=1.5)
    add_ride(db, 'n2', lat=52.6, lng=1.6)
    add_ride(db, 'cross', lat=51.99, lng=1.5)                           # 51.99 to 52.03: needs N51 and N52
    add_ride(db, 'west', lat=50.5, lng=-3.5)
    keys = ['N52_00_E001_00', 'N51_00_E001_00', 'N50_00_W004_00']
    host = Host({k: cog(tmp_path, k) for k in keys})
    seen = []
    monkeypatch.setattr(dem_tiles.requests, 'get', watched(host, seen))     # requests is one module: Open-Meteo would come here too

    assert elevation.backfill_missing(db, 1, pause=0) == (4, 0)
    # N52 lets two be checked; N51 then completes the one crossing into it; N52 went as soon as nothing waited for it
    assert all(url.startswith(dem_tiles.HOST) for url, _ in host.calls) and asked(host) == keys
    assert seen == [[], ['N52_00_E001_00'], []]
    assert dem_tiles.on_disk() == set() and dem_tiles.status()['count'] == 0
    assert db.execute("SELECT COUNT(*) FROM ActivityCheck WHERE kind='climb' AND status='open'").fetchone()[0] == 4


def test_keeping_leaves_them_here(db, tmp_path, monkeypatch):
    glo30(db, keep=True)
    add_ride(db, 'n1', lat=52.5, lng=1.5)
    add_ride(db, 'west', lat=50.5, lng=-3.5)
    host = Host({k: cog(tmp_path, k) for k in ('N52_00_E001_00', 'N50_00_W004_00')})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    assert elevation.backfill_missing(db, 1, pause=0) == (2, 0)
    assert dem_tiles.on_disk() == {'N52_00_E001_00', 'N50_00_W004_00'}


def test_a_download_never_leaves_the_disk_short(db, tmp_path, monkeypatch):
    glo30(db, keep=True)
    add_ride(db, 'a')
    host = Host({'N50_00_W004_00': cog(tmp_path, 'N50_00_W004_00')})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    monkeypatch.setattr(dem_tiles, 'room_needed', lambda: 1 << 30)
    monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: (1 << 30) + dem_tiles.SQUARE_MAX - 1)
    with pytest.raises(dem_tiles.NoRoom, match='Headwind always keeps 1.0 GB'):
        dem_tiles.download('N50_00_W004_00')
    assert not host.calls                                               # not even asked for
    with pytest.raises(dem_tiles.NoRoom):
        elevation.backfill_missing(db, 1, pause=0)                      # keeping: the run stops, nothing recorded against the activity
    assert not db.execute("SELECT 1 FROM ActivityCheck WHERE kind='climb'").fetchone()
    assert not host.calls

    monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: (1 << 30) + dem_tiles.SQUARE_MAX)     # room again: not held against the host
    assert elevation.backfill_missing(db, 1, pause=0) == (1, 0)


def test_the_room_kept_free_is_twice_the_database(tmp_path, monkeypatch):
    big = tmp_path / 'big.db'
    with open(big, 'wb') as f:
        f.truncate(700 << 20)                                           # sparse: no real space used
    monkeypatch.setattr(dem_tiles, '_database_path', lambda: str(big))
    assert dem_tiles.room_needed() == 1400 << 20
    monkeypatch.setattr(dem_tiles, '_database_path', lambda: str(tmp_path / 'none.db'))
    assert dem_tiles.room_needed() == dem_tiles.SPARE_MIN


def test_short_of_room_not_keeping_makes_room_and_gives_up_only_on_what_cant_fit(db, tmp_path, monkeypatch):
    glo30(db, keep=False)
    add_ride(db, 'cross', lat=51.99, lng=1.5)                           # N51 and N52 at once
    add_ride(db, 'n1', lat=52.5, lng=1.5)
    add_ride(db, 'n2', lat=52.6, lng=1.6)
    add_ride(db, 'west', lat=50.5, lng=-3.5)
    host = Host({k: cog(tmp_path, k) for k in ('N52_00_E001_00', 'N51_00_E001_00', 'N50_00_W004_00')})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    monkeypatch.setattr(dem_tiles, 'room_needed', lambda: 0)
    # room for one square at a time
    monkeypatch.setattr(dem_tiles, 'free_bytes', lambda: int(dem_tiles.SQUARE_MAX * (1.5 - len(dem_tiles.on_disk()))))
    assert elevation.backfill_missing(db, 1, pause=0) == (3, 1)
    status = dict(db.execute("SELECT activityId, status FROM ActivityCheck WHERE kind='climb'").fetchall())
    assert status == {'n1': 'open', 'n2': 'open', 'west': 'open', 'cross': 'failed'}
    assert 'enough free space' in db.execute("SELECT error FROM ActivityCheck WHERE activityId='cross' AND kind='climb'").fetchone()[0]
    assert asked(host) == ['N52_00_E001_00', 'N50_00_W004_00']          # N51 never fetched for nothing
    assert dem_tiles.on_disk() == set()


def test_with_the_squares_here_the_privacy_zones_are_checked_too(db, cache, monkeypatch):
    db.execute("""INSERT INTO PrivacyZone (riderId, name, lat, lng, radiusM, bearing, shift, createdAt)
                  VALUES (1, 'Home', 50.52, -3.5, 5000, 0, 0, 0)""")
    db.commit()
    put(cache, 'N50_00_W004_00')
    add_ride(db, 'a')
    with pytest.raises(elevation.NotComparable, match='privacy zones'):
        elevation.inspect(db, 'a', 1)                                   # Open-Meteo: nothing inside a zone is sent
    assert elevation.backfill_state(db, 1)['remaining'] == 0

    glo30(db, keep=True)
    assert elevation.backfill_state(db, 1)['remaining'] == 1             # skipped for the zone: checked again from here
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: pytest.fail('the tile host was asked'))
    assert elevation.backfill_missing(db, 1, pause=0) == (1, 0)
    result = json.loads(db.execute("SELECT detail FROM ActivityCheck WHERE activityId='a' AND kind='climb'").fetchone()[0])
    assert result['terrain_sample_count'] == result['sample_count']


def test_a_track_skipped_with_the_sentence_of_an_older_version_is_checked_too(db):
    """The sentence is saved with the check. A change to its words must not hide the rows saved before the change."""
    glo30(db, keep=True)
    for aid, error in (('now', elevation.IN_ZONES), ('before', 'The whole track is inside your privacy zones'),
                       ('other', 'There is no terrain data for this track')):
        add_ride(db, aid)
        db.execute("INSERT INTO ActivityCheck (activityId, kind, status, error) VALUES (?, 'climb', 'skipped', ?)", [aid, error])
    db.commit()
    assert {r['id'] for r in elevation._pending_rows(db, 1)} == {'now', 'before'}


def hill_in_the_zone(row, col):
    """1 m a pixel of 1/360° (about 300 m) up to the north, with a 100 m hill at 50.517-50.522°, inside the zone of zone_and_hill."""
    return 500.0 - row + (100.0 if 173 <= row <= 174 else 0.0)


def zone_and_hill(db, cache):
    db.execute("""INSERT INTO PrivacyZone (riderId, name, lat, lng, radiusM, bearing, shift, createdAt)
                  VALUES (1, 'Home', 50.52, -3.5, 600, 0, 0, 0)""")
    db.commit()
    put(cache, 'N50_00_W004_00', height_at=hill_in_the_zone, height=360)
    return [h for h in dem_tiles.heights([(50.5 + i * 0.001, -3.5) for i in range(40)])]


def checked_as_open_meteo_did(db, monkeypatch, ids):
    """Check as Open-Meteo did before the squares were here: nothing in the zone looked up, the ground drawn straight across it."""
    with monkeypatch.context() as m:
        m.setattr(elevation, 'fetch_elevation_m', lambda points, db=None: dem_tiles.heights([(p['lat'], p['lng']) for p in points]))
        for aid in ids:
            elevation.inspect(db, aid, 1)


def check_of(db, aid):
    row = db.execute("SELECT status, detail FROM ActivityCheck WHERE activityId=? AND kind='climb'", [aid]).fetchone()
    return row['status'], json.loads(row['detail'] or '{}')


def test_checks_made_without_the_privacy_zones_are_made_again_from_the_squares_keeping_the_answers(db, cache, monkeypatch):
    truth = zone_and_hill(db, cache)
    spiky = [h + (300.0 if 3 <= i <= 7 else 0.0) for i, h in enumerate(truth)]
    add_ride(db, 'right', altitude=list(truth))                         # recorded right, hill and all
    add_ride(db, 'ground', altitude=[5.0] * 40)                         # recorded flat: fixed with the ground's heights
    add_ride(db, 'patched', altitude=spiky)                             # a spike before the zone: that stretch fixed
    add_ride(db, 'kept', altitude=[5.0] * 40)                           # recorded flat, kept as recorded
    checked_as_open_meteo_did(db, monkeypatch, ['right', 'ground', 'patched', 'kept'])
    status, before = check_of(db, 'right')
    assert status == 'open' and 'large_climb_difference' in before['reasons']     # the hill looked made up: the ground had none
    assert 0 < before['zone_sample_count'] and before['terrain_sample_count'] < before['sample_count']
    assert elevation.apply(db, 'ground', 1)
    assert elevation.apply(db, 'patched', 1, stretches_only=True)
    assert elevation.dismiss(db, 'kept', 1)
    straight = _streams.load(db, 'ground')['altitude']['data']
    top = [i for i, h in enumerate(truth) if h > truth[0] + 60]
    assert top and all(straight[i] < truth[i] - 40 for i in top)        # the hill missing from the heights now in use
    assert elevation.backfill_state(db, 1)['remaining'] == 0             # Open-Meteo can't do better

    glo30(db, keep=True)
    state = elevation.backfill_state(db, 1)
    assert state['remaining'] == state['zones_again'] == 4
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: pytest.fail('the tile host was asked'))
    assert elevation.backfill_missing(db, 1, pause=0) == (4, 0)

    for aid in ('right', 'ground', 'patched', 'kept'):
        result = check_of(db, aid)[1]
        assert result['zone_sample_count'] == 0 and result['terrain_sample_count'] == result['sample_count'], aid
    assert check_of(db, 'right')[0] == 'fine'                        # the hill is on the map after all
    assert 'altitudeGround' not in _streams.load(db, 'right')

    status, result = check_of(db, 'ground')
    saved = _streams.load(db, 'ground')
    row = db.execute("SELECT totalElevationGain, elevationGainRecorded, elevationSource FROM Activity WHERE id='ground'").fetchone()
    assert status == 'fixed' and row['elevationSource'] == 'ground' and row['elevationGainRecorded'] == 10
    ground = saved['altitude']['data']
    assert all(ground[i] > straight[i] + 40 for i in top) and max(abs(g - t) for g, t in zip(ground, truth)) < 25    # hill and all
    assert row['totalElevationGain'] == result['ground_gain_m'] > before['ground_gain_m'] + 40
    assert saved['altitudeRecorded']['data'] == [5.0] * 40 and 'altitudeGround' not in saved

    status, result = check_of(db, 'patched')
    saved = _streams.load(db, 'patched')
    assert status == 'fixed' and len(result['stretches']) == 1
    assert saved['altitude']['data'][10:] == spiky[10:]                  # the recording through the zone, as before
    assert max(saved['altitude']['data'][3:8]) < max(truth) + 10        # the spike still gone
    assert saved['altitudeGround']['data'] == ground and saved['altitudeRecorded']['data'] == spiky
    assert db.execute("SELECT totalElevationGain FROM Activity WHERE id='patched'").fetchone()[0] == result['patched_gain_m']

    assert check_of(db, 'kept')[0] == 'kept' and 'altitudeGround' not in _streams.load(db, 'kept')
    assert db.execute("SELECT totalElevationGain FROM Activity WHERE id='kept'").fetchone()[0] == 10

    assert elevation.backfill_state(db, 1)['remaining'] == 0             # once is enough
    assert elevation.revert(db, 'ground', 1)                            # undone, the ground on offer is the new one
    assert _streams.load(db, 'ground')['altitudeGround']['data'] == ground


def test_a_check_made_again_that_fails_leaves_the_earlier_one(db, cache, monkeypatch):
    zone_and_hill(db, cache)
    add_ride(db, 'ground', altitude=[5.0] * 40)
    add_ride(db, 'kept', altitude=[5.0] * 40)
    checked_as_open_meteo_did(db, monkeypatch, ['ground', 'kept'])
    elevation.apply(db, 'ground', 1)
    elevation.dismiss(db, 'kept', 1)
    applied = _streams.load(db, 'ground')
    glo30(db, keep=False)                                               # each square downloaded as needed, and the download fails
    monkeypatch.setattr(dem_tiles, 'download', lambda key: (_ for _ in ()).throw(dem_tiles.TileError('the bucket said no')))
    dem_tiles.remove(dem_tiles.on_disk())
    assert elevation.backfill_missing(db, 1, pause=0) == (0, 2)
    assert check_of(db, 'ground')[0] == 'fixed' and check_of(db, 'kept')[0] == 'kept'
    assert _streams.load(db, 'ground') == applied
    assert elevation.backfill_state(db, 1)['remaining'] == 2             # tried again next time

    elevation._record_failure(db, 'kept', 'skipped', 'There is no terrain data for this track')
    status, result = check_of(db, 'kept')                               # the squares can't compare it either: not asked again
    assert status == 'kept' and result['zones_not_checked'] and result['ground_gain_m'] is not None
    assert elevation.backfill_state(db, 1)['remaining'] == 1

def test_choosing_not_to_keep_them_deletes_those_here_and_queues_no_download(app, client, cache, monkeypatch):
    put(cache, 'N50_00_W004_00')
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: pytest.fail('the tile host was asked'))
    form = {'units': 'metric', 'elevationCheckOptInShown': '1', 'elevationCheckOptIn': '1', 'terrainSource': 'glo30', 'terrainKeep': '0'}
    page = client.post('/settings/climbs', data=form, follow_redirects=True).get_data(as_text=True)
    assert 'Deleted the 1 terrain square on this server' in page
    assert dem_tiles.on_disk() == set()
    with app.app_context():
        d = database.get_db()
        assert d.execute('SELECT terrainKeep FROM Settings WHERE id=1').fetchone()[0] == 0
        assert not jobs.active(d, 'dem_tiles')
    page = client.get('/settings/maps').get_data(as_text=True)
    assert 'Download missing squares' not in page and 'free on the disk' in page
    client.post('/settings/terrain/download')
    with app.app_context():
        assert not jobs.active(database.get_db(), 'dem_tiles')

    form['terrainKeep'] = '1'                                           # kept again: what the activities need downloads
    client.post('/settings/climbs', data=form)
    with app.app_context():
        assert jobs.active(database.get_db(), 'dem_tiles')


# --- Keeping the latest activities' squares -----------------------------------------------------------------------------------------

def keep_recent(db, count):
    db.execute('UPDATE Settings SET terrainSource=?, terrainKeep=2, terrainKeepRecent=? WHERE id=1', ['glo30', count])
    db.commit()


def dated(db, activity_id, day):
    db.execute('UPDATE Activity SET startDateLocal=? WHERE id=?', [f'2021-04-{day:02d}T12:00:00', activity_id])
    db.commit()


def test_keeping_the_latest_activities_squares_spares_a_download_for_the_next_one(db, tmp_path, monkeypatch):
    keep_recent(db, 2)
    assert not elevation.terrain_keep(db) and elevation.terrain_keep_recent(db) == 2
    for aid, lat, lng, day in (('old', 50.5, -3.5, 1), ('mid', 51.5, 1.5, 2), ('new', 52.5, 1.5, 3)):
        add_ride(db, aid, lat=lat, lng=lng)
        dated(db, aid, day)
    add_ride(db, 'swim', lat=53.5, lng=1.5)                             # newer still, but never checked: keeps no square
    db.execute("UPDATE Activity SET sportType='Swim', startDateLocal='2021-04-04T12:00:00' WHERE id='swim'")
    db.commit()
    host = Host({k: cog(tmp_path, k) for k in ('N50_00_W004_00', 'N51_00_E001_00', 'N52_00_E001_00')})
    monkeypatch.setattr(dem_tiles.requests, 'get', host.get)
    assert elevation.backfill_missing(db, 1, pause=0) == (3, 0)
    assert dem_tiles.on_disk() == {'N51_00_E001_00', 'N52_00_E001_00'}  # the two latest; the oldest's went once it was checked

    add_ride(db, 'next', lat=52.6, lng=1.6)                             # a new one where the latest went: nothing to download
    dated(db, 'next', 5)
    calls = len(host.calls)
    assert elevation.backfill_missing(db, 1, pause=0) == (1, 0)
    assert len(host.calls) == calls
    assert dem_tiles.on_disk() == {'N52_00_E001_00'}                    # 'next' and 'new' both in N52: N51 is no longer among them

    add_ride(db, 'away', lat=50.6, lng=-3.6)                            # somewhere else: downloaded, checked, and kept as the latest
    dated(db, 'away', 6)
    assert elevation.backfill_missing(db, 1, pause=0) == (1, 0)
    assert asked(host)[-1] == 'N50_00_W004_00'
    assert dem_tiles.on_disk() == {'N50_00_W004_00', 'N52_00_E001_00'}


def test_keeping_the_latest_squares_queues_no_background_download(app, client, cache, monkeypatch):
    from services import tracks
    put(cache, 'N50_00_W004_00')
    put(cache, 'N52_00_E001_00')
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: pytest.fail('the tile host was asked'))
    with app.app_context():
        d = database.get_db()
        add_ride(d, 'up', lat=50.5, lng=-3.5)
        d.execute("UPDATE Activity SET startDateLocal='2030-01-01T09:00:00' WHERE id='up'")     # newer than the fixture's run
        d.commit()
        tracks.fill(d)
    form = {'units': 'metric', 'elevationCheckOptInShown': '1', 'elevationCheckOptIn': '1', 'terrainSource': 'glo30', 'terrainKeep': '2',
            'terrainKeepRecent': '1'}
    page = client.post('/settings/climbs', data=form, follow_redirects=True).get_data(as_text=True)
    assert 'Deleted 1 terrain square' in page and 'Kept 1 for your latest activity.' in page
    assert dem_tiles.on_disk() == {'N50_00_W004_00'}
    with app.app_context():
        d = database.get_db()
        assert tuple(d.execute('SELECT terrainKeep, terrainKeepRecent FROM Settings WHERE id=1').fetchone()) == (2, 1)
        assert not jobs.active(d, 'dem_tiles')
    page = client.get('/settings/maps').get_data(as_text=True)
    assert 'name="terrainKeep" value="2" checked' in page and 'name="terrainKeepRecent" value="1"' in page
    assert 'kept for your latest 1 activity' in page and 'Download missing squares' not in page

    form['terrainKeepRecent'] = 'lots'                                  # not a number: the count stays
    client.post('/settings/climbs', data=form)
    assert dem_tiles.on_disk() == {'N50_00_W004_00'}
    form['terrainKeep'] = '0'                                           # delete them all: none kept, the count remembered
    page = client.post('/settings/climbs', data=form, follow_redirects=True).get_data(as_text=True)
    assert 'Deleted the 1 terrain square on this server' in page and dem_tiles.on_disk() == set()
    with app.app_context():
        assert tuple(database.get_db().execute('SELECT terrainKeep, terrainKeepRecent FROM Settings WHERE id=1').fetchone()) == (0, 1)


# --- New activities checked as they arrive -------------------------------------------------------------------------------------------

def queued_checks(db):
    return [json.loads(r[0]) for r in db.execute("SELECT args FROM Job WHERE kind='elevation_backfill' AND state='queued' ORDER BY id")]


def test_a_new_activity_queues_a_check_of_the_last_days_only(db):
    from datetime import datetime, timedelta, timezone
    import routes.tasks  # noqa: F401  (the job's handler)
    now = datetime.now(timezone.utc)
    for aid, days, sport in (('new', 1, 'Ride'), ('new2', 2, 'Run'), ('old', 30, 'Ride'), ('swim', 1, 'Swim')):
        add_ride(db, aid)
        db.execute('UPDATE Activity SET startDate=?, startDateLocal=?, sportType=? WHERE id=?',
                   [(now - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ'), (now - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%S'),
                    sport, aid])
    db.commit()

    db.execute('UPDATE Settings SET elevationCheckOptIn=0 WHERE id=1')
    elevation.queue_new(db, 'new')                                      # the check is off
    assert queued_checks(db) == []
    db.execute('UPDATE Settings SET elevationCheckOptIn=1 WHERE id=1')
    for aid in ('old', 'swim'):                                         # history, or a sport that isn't checked
        elevation.queue_new(db, aid)
    assert queued_checks(db) == []

    elevation.queue_new(db, 'new')
    elevation.queue_new(db, 'new2')                                     # the same sync: the queued one finds it
    assert queued_checks(db) == [{'riderId': 1, 'newDays': elevation.NEW_DAYS}]
    db.execute("UPDATE Job SET state='running'")                        # one running may have its list already: another goes behind it
    elevation.queue_new(db, 'new2')
    assert queued_checks(db) == [{'riderId': 1, 'newDays': elevation.NEW_DAYS}]

    assert [r['id'] for r in elevation._pending_rows(db, 1, elevation.NEW_DAYS)] == ['new', 'new2']
    assert {r['id'] for r in elevation._pending_rows(db, 1)} == {'new', 'new2', 'old'}


def test_a_new_activity_is_checked_after_its_import_and_the_backlog_left_to_check(app, client, cache, tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from routes.import_rides import _process_single_file
    put(cache, 'N51_00_W001_00')
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    monkeypatch.setattr(dem_tiles.requests, 'get', lambda *a, **kw: pytest.fail('the tile host was asked'))
    with app.app_context():
        d = database.get_db()
        d.execute("UPDATE Settings SET elevationCheckOptIn=1, terrainSource='glo30', terrainKeep=2 WHERE id=1")
        d.commit()
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=3)
    pts = ''.join(f'<trkpt lat="{51.5 + i * 0.0005:.7f}" lon="-0.1000000"><ele>10.0</ele>'
                  f'<time>{(start + timedelta(seconds=10 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")}</time></trkpt>' for i in range(120))
    path = tmp_path / 'ride.gpx'
    path.write_bytes((f'<?xml version="1.0" encoding="UTF-8"?><gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">'
                      f'<trk><name>Today</name><type>cycling</type><trkseg>{pts}</trkseg></trk></gpx>').encode())
    with app.app_context():
        list(_process_single_file(str(path), 'ride.gpx', 1))
        d = database.get_db()
        new = d.execute("SELECT id FROM Activity WHERE name='Today'").fetchone()['id']
        assert jobs.active(d, 'elevation_backfill')['args'] == {'riderId': 1, 'newDays': elevation.NEW_DAYS}
    jobs.run_queued(app)
    with app.app_context():
        d = database.get_db()
        checked = dict(d.execute("SELECT activityId, status FROM ActivityCheck WHERE kind='climb'").fetchall())
        assert set(checked) == {new}                                    # the fixture's older run is left for the Import page's Check
        assert checked[new] in ('fine', 'open')
    assert dem_tiles.on_disk() == {'N51_00_W001_00'}                    # the latest activity's square: kept
