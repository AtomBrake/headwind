"""What Headwind reads from, and takes out of, the file of a video (MP4, or MOV: the same boxes) before it keeps it (services/photos.save_video).
There is no video encoder here, so the frames stay as they came. clean() changes the file in place and no box changes size, so it still plays.

It takes out where the video was taken: the position phones write in the header, and every track that isn't picture or sound, because action
cameras record a whole GPS track there (GoPro's gpmd, DJI's subtitles). It first returns that position and the time, for photos.place()."""
import re
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

_ISO6709 = re.compile(rb'([+-]\d{1,3}\.\d+)([+-]\d{1,3}\.\d+)(?:[+-]\d+(?:\.\d+)?)?/?')    # '+51.5074-000.1278+012.3/'
_APPLE_TIME = re.compile(rb'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:?\d\d')             # com.apple.quicktime.creationdate
_PLACE_BOXES = (b'\xa9xyz', b'loci', b'GPMF', b'XMP_')  # QuickTime's ISO 6709 text, 3GPP's fixed-point degrees, GoPro's telemetry, Adobe's XMP
_XMP_UUID = bytes.fromhex('be7acfcb97a942e89c71999491e3afac')
_HOLDS_META = (b'moov', b'trak', b'udta')
_KEPT_TRACKS = (b'vide', b'soun', b'tmcd', b'auxv')     # picture, sound, the timecode a picture track can refer to, and depth
_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)


def boxes(data, start, end):
    """(type, start, where its contents start, end) of each MP4 box from start to end. Stops at one whose size doesn't fit."""
    i = start
    while i + 8 <= end:
        size, kind = int.from_bytes(data[i:i + 4], 'big'), bytes(data[i + 4:i + 8])
        head = 8
        if size == 1 and i + 16 <= end:
            size, head = int.from_bytes(data[i + 8:i + 16], 'big'), 16
        elif size == 0:
            size = end - i
        if size < head or i + size > end:
            return
        yield kind, i, i + head, i + size
        i += size


def _file_boxes(f, end):
    """boxes() for the top level of an open file, without reading what's in them (the frames are nearly all of it)."""
    i = 0
    while i + 8 <= end:
        f.seek(i)
        head = f.read(16)
        size, kind, n = int.from_bytes(head[:4], 'big'), head[4:8], 8
        if size == 1 and len(head) == 16:
            size, n = int.from_bytes(head[8:16], 'big'), 16
        elif size == 0:
            size = end - i
        if size < n or i + size > end:
            return
        yield kind, i, i + n, i + size
        i += size


def _zero(f, blank, frames):
    """Write zeros over the parts of a file in blank, [(position, length)], that are inside its frames, [(start, end)] in order. A file can name the
    same part any number of times: each byte is written once, a piece at a time."""
    starts, done = [lo for lo, _ in frames], 0
    for at, n in sorted(set(blank)):
        i = bisect_right(starts, at) - 1
        if i < 0 or at + n > frames[i][1]:
            continue
        at, end = max(at, done), at + n
        while at < end:
            f.seek(at)
            at += f.write(bytes(min(end - at, 1 << 20)))
        done = max(done, end)


def clean(path):
    """Take where it was taken out of a video's file, in place. Returns {'lat', 'lng', 'taken'}: its position and time, None for
    what it doesn't say. Raises ValueError for a file that isn't an MP4 or MOV."""
    out = {'lat': None, 'lng': None, 'taken': None}
    with open(path, 'r+b') as f:
        end = f.seek(0, 2)
        found = list(_file_boxes(f, end))
        kinds = [k for k, _, _, _ in found]
        if not kinds or kinds[0] != b'ftyp' or b'moov' not in kinds:
            raise ValueError('that file is not an MP4 or MOV video')
        frames = [(body, b) for k, _, body, b in found if k == b'mdat']
        for kind, a, _, b in found:
            if kind not in _HOLDS_META + _PLACE_BOXES + (b'meta', b'uuid'):
                continue
            f.seek(a)
            before = f.read(b - a)
            data = bytearray(before)
            if kind == b'moov':
                _read(before, out)
            blank = []
            _scrub(data, 0, len(data), blank)
            if data != before:
                f.seek(a)
                f.write(data)
            _zero(f, blank, frames)
    return out


def _child(data, start, end, *path):
    """(where its contents start, end) of the first box down a path of types, or None."""
    for kind in path:
        start, end = next(((body, b) for k, _, body, b in boxes(data, start, end) if k == kind), (None, None))
        if start is None:
            return None
    return start, end


def _handler(data, start, end):
    """What a trak is (b'vide', b'soun', b'meta', ...), or None."""
    at = _child(data, start, end, b'mdia', b'hdlr')
    return bytes(data[at[0] + 8:at[0] + 12]) if at else None


def _read(moov, out):
    """Fill in what clean() returns from the moov box."""
    start, end = _child(moov, 0, len(moov), b'moov')
    gopro = False
    for kind, _, body, b in boxes(moov, start, end):
        if kind == b'mvhd':
            secs = int.from_bytes(moov[body + 4:body + (12 if moov[body:body + 1] == b'\1' else 8)], 'big')
            try:
                t = _EPOCH + timedelta(seconds=secs)
            except OverflowError:
                continue
            if out['taken'] is None and t.year >= 2000:            # 0 (1904): not set
                out['taken'] = t
        elif kind in (b'udta', b'meta'):
            text = moov[body:b]
            gopro = gopro or kind == b'udta' and _child(moov, body, b, b'GPMF') is not None
            place, taken = _ISO6709.search(text), _APPLE_TIME.search(text)
            place = (float(place.group(1)), float(place.group(2))) if place else _loci(moov, body, b)
            if place and out['lat'] is None:
                lat, lng = place
                if -90 <= lat <= 90 and -180 <= lng <= 180 and (lat or lng):       # 0,0: a camera with no fix
                    out['lat'], out['lng'] = lat, lng
            if taken:                                   # when filming started, where the header can say when the file was made
                try:
                    out['taken'] = datetime.fromisoformat(taken.group(0).decode())
                    gopro = False
                except ValueError:
                    pass
    if gopro and out['taken']:                          # a GoPro writes the clock time there, not UTC
        out['taken'] = out['taken'].replace(tzinfo=None)


def _loci(data, start, end):
    """(lat, lng) of a 3GPP loci box in a udta: after its flags, language, name and role, 16.16 fixed-point, longitude first. Or None."""
    at = _child(data, start, end, b'loci')
    name_end = data.find(b'\0', at[0] + 6, at[1]) if at else -1
    if name_end < 0 or name_end + 10 > at[1]:
        return None
    lng, lat = (int.from_bytes(data[p:p + 4], 'big', signed=True) / 65536 for p in (name_end + 2, name_end + 6))
    return round(lat, 5), round(lng, 5)


def _scrub(out, start, end, blank):
    """Take the places out of the boxes from start to end of a bytearray: one that is only a place becomes a 'free' box (which players skip)
    full of zeros, and the ISO 6709 text Apple keeps under meta/ilst has its digits zeroed. A track that isn't kept becomes 'free' too, and
    its samples, (position in the file, length), are added to blank."""
    for kind, a, body, b in boxes(out, start, end):
        if kind in _PLACE_BOXES or kind == b'uuid' and out[body:body + 16] == _XMP_UUID:
            _free(out, a, body, b)
        elif kind == b'trak' and (_handler(out, body, b) or b'vide') not in _KEPT_TRACKS:
            blank += _samples(out, body, b)
            _free(out, a, body, b)
        elif kind in _HOLDS_META:
            _scrub(out, body, b, blank)
        elif kind == b'meta':                           # ISO's is a full box (4 bytes of version and flags first), QuickTime's isn't
            full = out[body + 4:body + 8] != b'hdlr' and out[body + 8:body + 12] == b'hdlr'
            _scrub(out, body + 4 if full else body, b, blank)
        elif kind == b'ilst':
            out[a:b] = _ISO6709.sub(lambda m: bytes(48 if 49 <= c <= 57 else c for c in m.group(0)), bytes(out[a:b]))


def _free(out, a, body, b):
    out[a + 4:a + 8] = b'free'
    out[body:b] = bytes(b - body)


def _table(data, at, width, columns=1, skip=8):
    """The numbers of a sample table's box, whose count is just before `skip` ends: only as many as the box has room for."""
    body, end = at
    n = min(int.from_bytes(data[body + skip - 4:body + skip], 'big'), (end - body - skip) // (width * columns))
    rows = [[int.from_bytes(data[p:p + width], 'big') for p in range(q, q + width * columns, width)]
            for q in range(body + skip, body + skip + n * width * columns, width * columns)]
    return rows if columns > 1 else [r[0] for r in rows]


def _samples(data, start, end):
    """[(position in the file, length)] of each chunk of a track's samples, from its stco or co64, stsc and stsz."""
    stbl = _child(data, start, end, b'mdia', b'minf', b'stbl')
    if not stbl:
        return []
    at = {k: (body, b) for k, _, body, b in boxes(data, *stbl)}
    if b'stsz' not in at or b'stsc' not in at or not (b'stco' in at or b'co64' in at):
        return []
    chunks = _table(data, at[b'stco'], 4) if b'stco' in at else _table(data, at[b'co64'], 8)
    same = int.from_bytes(data[at[b'stsz'][0] + 4:at[b'stsz'][0] + 8], 'big')              # one size for all, or 0 and a list
    left = int.from_bytes(data[at[b'stsz'][0] + 8:at[b'stsz'][0] + 12], 'big')
    sizes = [] if same else _table(data, at[b'stsz'], 4, skip=12)
    runs, out, run, used = _table(data, at[b'stsc'], 4, columns=3), [], 0, 0               # (first chunk, samples in each, description)
    for i, offset in enumerate(chunks, 1):
        while run + 1 < len(runs) and runs[run + 1][0] <= i:
            run += 1
        n = min(runs[run][1], left) if runs else 0
        out.append((offset, same * n if same else sum(sizes[used:used + n])))
        used, left = used + n, left - n
    return out
