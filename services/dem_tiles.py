"""Copernicus GLO-30 terrain kept on this server: an offline source for the climb checks (services/elevation.py).

The tiles are the public 1° x 1° Cloud Optimized GeoTIFFs on Amazon's open data bucket (HOST), one file per square, named by its south-west
corner: float32 heights in metres above the EGM2008 geoid, DEFLATE with the floating-point predictor, in 1024 x 1024 internal tiles. A square
with no land in it has no file (the bucket answers 404), which is remembered so it isn't asked for again. Width shrinks with latitude
(2,400 columns at 50°N), so the geotransform is read from each file rather than assumed.

Downloading a square tells the host that this server wants that area, so it reveals the rough region of an activity; looking heights up
in squares already here sends nothing, so the checks from them look up every point, inside the privacy zones too. The squares live in
<data folder>/dem/<DATASET>/, beside the database, so they survive restarts and container updates. A download goes to <key>.part
first and resumes from there (HTTP Range, with If-Range on the ETag so a file that changed on the host starts again); only a complete file
that parses is renamed into place, with <key>.json beside it saying where and when it came from. A later release of the dataset would go
in a folder of its own (DATASET), never mixed with this one.

Kept or not (Settings.terrainKeep): kept, they answer later checks with no download; not kept, the check (services/elevation.py
_backfill_by_square) deletes each square once the activities waiting for it are checked, so only a few are here at a time. Either way no
download starts unless it leaves the disk room_needed() free (enough to compact and copy the database, at least 1 GB), so terrain never
fills the disk the database is on.

Decoding needs only the standard library: struct for the TIFF directory, zlib, and the predictor undone with itertools.accumulate and
byte-plane slices into array('f'), about 0.14 s for each internal tile, bit-identical to tifffile."""
import json
import logging
import math
import os
import shutil
import struct
import sys
import threading
import time
import zlib
from array import array
from collections import OrderedDict
from itertools import accumulate

import requests

log = logging.getLogger(__name__)

HOST = 'https://copernicus-dem-30m.s3.amazonaws.com'
HOST_NAME = 'Amazon Web Services (the Copernicus DEM open data bucket)'
DATASET = 'copernicus-glo30'
ATTRIBUTION = ('Copernicus DEM GLO-30: © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by '
               'the European Union and ESA; all rights reserved')
DECODED_KEEP = 8                 # internal tiles kept decoded (4 MB each)
OPEN_KEEP = 16                   # squares whose directory is kept parsed
DENSIFY_DEG = 0.05               # a simplified line is walked at this step, so a square it only cuts across counts too
USER_AGENT = 'Headwind (self-hosted activity app; https://github.com/AtomBrake/headwind)'
SQUARE_MAX = 50 << 20            # room set aside for a download before its size is known: the largest squares are about 45 MB
SPARE_MIN = 1 << 30              # never leave the disk with less free than this, whatever the database's size


class TileError(RuntimeError):
    """A square could not be downloaded or read."""


class NoReply(TileError):
    """The host didn't send the square: no connection, an error status, or only a part of it."""


class NoRoom(TileError):
    """A download would leave the disk with less free than room_needed()."""


class TilesMissing(TileError):
    """Heights were asked for where a square isn't on this server yet (and downloading wasn't allowed)."""

    def __init__(self, keys):
        self.keys = sorted(keys)
        super().__init__(f'{len(self.keys)} terrain square{"s" if len(self.keys) != 1 else ""} not downloaded yet')


# ── Where ──────────────────────────────────────────────────────────

def key_for(lat, lng):
    """'N50_00_W004_00': the square holding the point, by its south-west corner, as the bucket names it."""
    la, lo = math.floor(lat), math.floor(lng)
    la = min(max(la, -90), 89)
    lo = ((lo + 180) % 360) - 180
    return f"{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00"


def url_for(key):
    name = f'Copernicus_DSM_COG_10_{key}_DEM'
    return f'{HOST}/{name}/{name}.tif'


def keys_for(points):
    """The squares a list of (lat, lng) touches, walking between consecutive points (a simplified line skips corners)."""
    keys = set()
    prev = None
    for lat, lng in points:
        if prev is not None:
            dlat, dlng = lat - prev[0], ((lng - prev[1] + 180) % 360) - 180
            steps = int(max(abs(dlat), abs(dlng)) / DENSIFY_DEG)
            for i in range(1, steps + 1):
                f = i / (steps + 1)
                keys.add(key_for(prev[0] + dlat * f, prev[1] + dlng * f))
        keys.add(key_for(lat, lng))
        prev = (lat, lng)
    return keys


_dir_override = None             # tests


def folder(make=False):
    """<data folder>/dem/<DATASET>; made only to download into, so a server that never uses it has no such folder."""
    path = _dir_override or os.path.join(os.path.dirname(_database_path()), 'dem', DATASET)
    if make:
        os.makedirs(path, exist_ok=True)
    return path


def _database_path():
    try:
        from flask import current_app
        database = current_app.config['DATABASE']
    except (RuntimeError, KeyError):
        from config import Config
        database = Config.DATABASE
    return os.path.abspath(database.replace('sqlite:///', ''))


def _tif(key):
    return os.path.join(folder(), f'{key}.tif')


def _absent_path():
    return os.path.join(folder(), 'absent.json')


def _absent():
    try:
        with open(_absent_path(), encoding='utf-8') as f:
            return set(json.load(f))
    except (OSError, ValueError, TypeError):
        return set()


def _mark_absent(key):
    absent = _absent() | {key}
    tmp = _absent_path() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(sorted(absent), f)
    os.replace(tmp, _absent_path())


def have(key):
    """Whether the square is answered here: its file is downloaded, or the host has none (sea)."""
    return os.path.exists(_tif(key)) or key in _absent()


def missing(keys):
    absent = _absent()
    return sorted(k for k in keys if k not in absent and not os.path.exists(_tif(k)))


def status():
    """What's on this server: squares downloaded, their size, the squares known to be sea, and any download left part-way."""
    path = folder()
    tiles, size, partial = [], 0, 0
    for name in (os.listdir(path) if os.path.isdir(path) else ()):
        full = os.path.join(path, name)
        if name.endswith('.tif'):
            tiles.append(name[:-4])
            size += os.path.getsize(full)
        elif name.endswith('.part'):
            partial += 1
    return {'tiles': sorted(tiles), 'count': len(tiles), 'bytes': size, 'sea': len(_absent()), 'partial': partial, 'folder': path,
            'free': free_bytes(), 'spare': room_needed()}


def on_disk():
    """The squares downloaded here, by key."""
    path = folder()
    return {name[:-4] for name in (os.listdir(path) if os.path.isdir(path) else ()) if name.endswith('.tif')}


def absent():
    """The squares the host has no file for (all sea): answered here without one."""
    return _absent()


def remove(keys):
    """Delete these squares (and what's recorded about their download), keeping what's known about the sea. Returns the bytes freed."""
    freed = 0
    with _lock:
        for key in keys:
            _open.pop(key, None)
            for k in [k for k in _decoded if k[0] == key]:
                del _decoded[k]
            for path in (_tif(key), _tif(key)[:-4] + '.json'):
                try:
                    size = os.path.getsize(path)
                    os.remove(path)
                    freed += size
                except OSError:
                    pass
    if keys:
        log.info('Deleted %d terrain square%s once checked (%d MB)', len(keys), 's' if len(keys) != 1 else '', freed >> 20)
    return freed


# ── Room on the disk ───────────────────────────────────────────────

def free_bytes():
    """Free space on the disk the squares go on (the database's, unless they're somewhere else in a test)."""
    path = folder()
    while not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return shutil.disk_usage(path).free


def room_needed():
    """What a download must leave free: twice the database, so it can still be compacted (database._compact) and copied before an
    upgrade, and never less than SPARE_MIN."""
    try:
        db_size = os.path.getsize(_database_path())
    except OSError:
        db_size = 0
    return max(SPARE_MIN, 2 * db_size)


def room_short(nbytes=SQUARE_MAX):
    """(how many more bytes must be free before nbytes can be written, 0 when there's room; what is free; what must stay free)."""
    free, spare = free_bytes(), room_needed()
    return max(0, spare + nbytes - free), free, spare


def check_room(nbytes=SQUARE_MAX):
    """Raise NoRoom unless writing nbytes would leave room_needed() free."""
    short, free, spare = room_short(nbytes)
    if short:
        raise NoRoom(f'Not enough free space on the disk for another terrain square: {free / 2**30:.1f} GB is free, and Headwind always keeps '
                     f'{spare / 2**30:.1f} GB for the database. Make at least {math.ceil(short / 2**20)} MB more free')


def clear():
    """Delete every downloaded square (and what's known about the sea). Returns how many squares went."""
    path = folder()
    n = 0
    with _lock:
        _open.clear()
        _decoded.clear()
        _failed.clear()
        for name in (os.listdir(path) if os.path.isdir(path) else ()):
            if name.endswith(('.tif', '.part', '.json', '.tmp')):
                os.remove(os.path.join(path, name))
                n += name.endswith('.tif')
    return n


# ── Download ───────────────────────────────────────────────────────

_download_locks = {}
_lock = threading.Lock()
_failed = {}                     # key -> (when its download last failed, the class of the error): not tried again for RETRY_S, so a host that's down costs one wait
RETRY_S = 600


def _key_lock(key):
    with _lock:
        return _download_locks.setdefault(key, threading.Lock())


def download(key, timeout=60):
    """Fetch one square into the cache: 'downloaded', 'sea' (the host has none), or 'here' (already). Resumes a .part left by an earlier
    try. Raises TileError when the host fails, leaving the .part for the next try."""
    with _key_lock(key):
        if have(key):
            return 'here'
        failed_at, kind = _failed.get(key, (None, None))
        if failed_at is not None and time.monotonic() - failed_at < RETRY_S:
            raise kind(f'Downloading terrain square {key} failed a short time ago. Headwind will try again later')
        try:
            return _download(key, timeout)
        except NoRoom:                                                   # not the host's fault: tried again as soon as there's room
            raise
        except TileError as exc:
            _failed[key] = (time.monotonic(), type(exc))
            raise
        except OSError as exc:                                           # the folder can't be made or written to
            _failed[key] = (time.monotonic(), TileError)
            raise TileError(f'Saving terrain square {key} failed: {exc}') from exc


def _download(key, timeout):
    """One square into the cache; download() holds its lock."""
    folder(make=True)
    final = _tif(key)
    part = final[:-4] + '.part'
    meta_path = final[:-4] + '.json'
    part_meta = part + '.json'
    try:
        with open(part_meta, encoding='utf-8') as f:
            etag = json.load(f).get('etag')
    except (OSError, ValueError, AttributeError):
        etag = None
    start = os.path.getsize(part) if os.path.exists(part) and etag else 0
    check_room(max(SQUARE_MAX - start, 0))                              # before asking, so a square that won't fit isn't asked for
    headers = {'User-Agent': USER_AGENT}
    if start:
        headers['Range'] = f'bytes={start}-'
        headers['If-Range'] = etag
    url = url_for(key)
    try:
        with requests.get(url, headers=headers, stream=True, timeout=(15, timeout)) as r:
            if r.status_code == 404:
                _mark_absent(key)
                for p in (part, part_meta):
                    if os.path.exists(p):
                        os.remove(p)
                return 'sea'
            if r.status_code not in (200, 206):
                raise NoReply(f'The terrain server returned status {r.status_code} for {key}')
            if r.status_code == 200:                    # a fresh start: no range, or the file changed since the .part
                start = 0
                total = int(r.headers.get('Content-Length') or 0) or None
            else:
                total = int(r.headers.get('Content-Range', '/0').rsplit('/', 1)[-1] or 0) or None
            if total and total - start > SQUARE_MAX:
                check_room(total - start)
            etag = r.headers.get('ETag')
            with open(part_meta, 'w', encoding='utf-8') as f:
                json.dump({'etag': etag, 'url': url}, f)
            with open(part, 'ab' if start else 'wb') as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            last_modified = r.headers.get('Last-Modified')
    except requests.RequestException as exc:
        raise NoReply(f'Downloading terrain square {key} failed: {exc}') from exc
    got = os.path.getsize(part)
    if total and got != total:
        raise NoReply(f'Terrain square {key} stopped at {got:,} of {total:,} bytes. The next try continues from there')
    try:
        with open(part, 'rb') as f:
            _Tile.parse(f)
    except (TileError, struct.error, KeyError, ValueError, IndexError) as exc:
        os.remove(part)
        os.remove(part_meta)
        raise TileError(f'Terrain square {key} is not a readable GeoTIFF: {exc}') from exc
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump({'url': url, 'etag': etag, 'lastModified': last_modified, 'bytes': got, 'dataset': DATASET,
                   'downloadedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}, f)
    os.replace(part, final)
    os.remove(part_meta)
    log.info('Downloaded terrain square %s (%d MB)', key, got >> 20)
    return 'downloaded'


def squares_by_activity(db, rider_id, ids=None):
    """{activity id: the squares it passes through}, for ids (default: the activities still to be checked, services/elevation._pending_rows):
    from each track summary's cells (services/tracks.py, every point's 0.005° cell, which never straddles a square's edge), else its
    simplified line. The privacy zones count too: the heights are looked up here, so none of the track leaves this server, and a square is
    110 km across, far more than a zone. An activity with no summary has no entry; its check downloads what it needs."""
    from services import elevation, tracks
    if ids is None:
        ids = [r['id'] for r in elevation._pending_rows(db, rider_id)]
    out = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for row in db.execute(f"SELECT activityId, cells, line FROM ActivityTrack WHERE activityId IN ({','.join('?' * len(chunk))})", chunk):
            keys = set()
            if row['cells']:
                for cell in set(row['cells'].split()):
                    cy, cx = cell.split(':')
                    keys.add(key_for((int(cy) + 0.5) * tracks.CELL, (int(cx) + 0.5) * tracks.CELL))
            elif row['line']:
                try:
                    keys = keys_for([(float(p[0]), float(p[1])) for p in json.loads(row['line'])])
                except (ValueError, TypeError, IndexError):
                    continue
            out[row['activityId']] = keys
    return out


def needed(db, rider_id):
    """The squares the athlete's activities still to be checked pass through, those most activities need first."""
    from collections import Counter
    uses = Counter()
    for keys in squares_by_activity(db, rider_id).values():
        uses.update(keys)
    return [k for k, _ in uses.most_common()]


def ensure(keys, on_each=None, keep_going=None):
    """Download every square of keys not here yet. on_each(done, failed, total) after each; stops when keep_going() turns false (the
    setting turned off part-way) or the disk is too full for more (NoRoom, raised). Returns (downloaded, failed)."""
    gone = set(missing(keys))
    todo = [k for k in dict.fromkeys(keys) if k in gone]                # in the order given
    done = failed = 0
    for key in todo:
        if keep_going and not keep_going():
            break
        try:
            download(key)
            done += 1
        except NoRoom:
            raise
        except TileError as exc:
            log.warning('%s', exc)
            failed += 1
        if on_each:
            on_each(done, failed, len(todo))
    return done, failed


# ── Read ───────────────────────────────────────────────────────────

_TYPES = {1: ('B', 1), 2: ('c', 1), 3: ('H', 2), 4: ('I', 4), 11: ('f', 4), 12: ('d', 8), 16: ('Q', 8)}


class _Tile:
    """One square's TIFF directory: its size, internal tiling, where each internal tile is, and the geotransform."""

    @classmethod
    def parse(cls, f):
        f.seek(0)
        order = f.read(2)
        if order not in (b'II', b'MM'):
            raise TileError('not a TIFF')
        e = '<' if order == b'II' else '>'
        magic, offset = struct.unpack(e + 'HI', f.read(6))
        if magic != 42:
            raise TileError('BigTIFF or not a TIFF')
        f.seek(offset)
        n, = struct.unpack(e + 'H', f.read(2))
        tags = {}
        for _ in range(n):
            tag, typ, count = struct.unpack(e + 'HHI', f.read(8))
            raw = f.read(4)
            if typ not in _TYPES:
                continue
            code, size = _TYPES[typ]
            nbytes = size * count
            if nbytes > 4:
                here = f.tell()
                f.seek(struct.unpack(e + 'I', raw)[0])
                raw = f.read(nbytes)
                f.seek(here)
            values = struct.unpack(e + code * count, raw[:nbytes])
            tags[tag] = b''.join(values).rstrip(b'\0').decode('ascii', 'replace') if typ == 2 else values
        t = cls()
        t.width, t.height = tags[256][0], tags[257][0]
        if 322 not in tags:
            raise TileError('not tiled')
        t.tw, t.th = tags[322][0], tags[323][0]
        t.offsets, t.counts = tags[324], tags[325]
        t.compression = tags.get(259, (1,))[0]
        t.predictor = tags.get(317, (1,))[0]
        if tags.get(258, (32,))[0] != 32 or tags.get(339, (3,))[0] != 3 or tags.get(277, (1,))[0] != 1:
            raise TileError('not single-band float32')
        if t.compression not in (1, 8, 32946) or t.predictor not in (1, 3):
            raise TileError(f'compression {t.compression} with predictor {t.predictor} is not supported')
        t.across = -(-t.width // t.tw)
        if len(t.offsets) < t.across * -(-t.height // t.th):
            raise TileError('tile offsets are short')
        t.sx, t.sy = tags[33550][0], tags[33550][1]
        tie = tags[33922]
        t.x0 = tie[3] - tie[0] * t.sx                   # the raster's (0, 0) corner
        t.y0 = tie[4] + tie[1] * t.sy
        keys = tags.get(34735, ())
        t.is_point = any(keys[i] == 1025 and keys[i + 3] == 2 for i in range(4, len(keys) - 3, 4))     # RasterPixelIsPoint
        nodata = tags.get(42113)
        try:
            t.nodata = float(nodata) if nodata else None
        except ValueError:
            t.nodata = None
        t.e = e
        return t

    def pixel(self, lat, lng):
        """(column, row) of the point in pixel centres, fractional, clamped to the raster. PixelIsArea's tie point is a pixel's corner,
        PixelIsPoint's (Copernicus) its centre."""
        shift = 0 if self.is_point else 0.5
        return (min(max((lng - self.x0) / self.sx - shift, 0.0), self.width - 1),
                min(max((self.y0 - lat) / self.sy - shift, 0.0), self.height - 1))

    def block_of(self, lat, lng):
        x, y = self.pixel(lat, lng)
        return (int(y) // self.th) * self.across + int(x) // self.tw

    def decode(self, f, index):
        """The heights of one internal tile, row by row, as array('f') of tw * th."""
        f.seek(self.offsets[index])
        data = f.read(self.counts[index])
        if self.compression != 1:
            data = zlib.decompress(data)
        tw, th = self.tw, self.th
        if len(data) != tw * th * 4:
            raise TileError(f'internal tile {index} decodes to {len(data)} bytes')
        if self.predictor == 3:
            out = bytearray(len(data))
            row = tw * 4
            little = sys.byteorder == 'little'
            for r in range(th):
                undone = bytes(x & 0xFF for x in accumulate(data[r * row:(r + 1) * row]))
                base = r * row
                for b in range(4):                      # byte planes, most significant first
                    at = 3 - b if little else b
                    out[base + at:base + row:4] = undone[b * tw:(b + 1) * tw]
            return array('f', bytes(out))
        values = array('f', data)
        if (self.e == '<') != (sys.byteorder == 'little'):
            values.byteswap()
        return values


_open = OrderedDict()            # key -> _Tile
_decoded = OrderedDict()         # (key, index) -> array('f')


def _directory(key, f):
    with _lock:
        t = _open.get(key)
        if t is not None:
            _open.move_to_end(key)
            return t
    t = _Tile.parse(f)
    with _lock:
        _open[key] = t
        while len(_open) > OPEN_KEEP:
            _open.popitem(last=False)
    return t


def _block(key, t, f, index):
    with _lock:
        values = _decoded.get((key, index))
        if values is not None:
            _decoded.move_to_end((key, index))
            return values
    values = t.decode(f, index)
    with _lock:
        _decoded[(key, index)] = values
        while len(_decoded) > DECODED_KEEP:
            _decoded.popitem(last=False)
    return values


def _height(key, t, f, lat, lng):
    """Bilinear between the four pixel centres around the point, clamped to the square's edge."""
    x, y = t.pixel(lat, lng)
    c0, r0 = int(x), int(y)
    c1, r1 = min(c0 + 1, t.width - 1), min(r0 + 1, t.height - 1)
    fx, fy = x - c0, y - r0
    corners = []
    for r, c in ((r0, c0), (r0, c1), (r1, c0), (r1, c1)):
        values = _block(key, t, f, (r // t.th) * t.across + c // t.tw)
        v = values[(r % t.th) * t.tw + c % t.tw]
        if not math.isfinite(v) or (t.nodata is not None and v == t.nodata):
            return None
        corners.append(v)
    a, b, c, d = corners
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def heights(points, fetch=False):
    """One height per (lat, lng) from the squares on this server: None over the sea. Raises TilesMissing for squares not here, unless
    fetch, when they're downloaded first (a background job only: a square can be 40 MB)."""
    keys = [key_for(lat, lng) for lat, lng in points]
    gone = missing(set(keys))
    if gone:
        if not fetch:
            raise TilesMissing(gone)
        for key in gone:
            download(key)
    absent = _absent()
    out = [None] * len(points)
    by_key = {}
    for i, k in enumerate(keys):
        by_key.setdefault(k, []).append(i)
    for key, idx in by_key.items():
        if key in absent:
            continue
        try:
            with open(_tif(key), 'rb') as f:
                t = _directory(key, f)
                idx.sort(key=lambda i: t.block_of(*points[i]))     # each internal tile decoded once, not once per visit
                for i in idx:
                    out[i] = _height(key, t, f, *points[i])
        except (OSError, struct.error, zlib.error, KeyError, IndexError) as exc:
            raise TileError(f'Terrain square {key} is not readable: {exc}') from exc
    return out
