"""Resource bounds for untrusted input: decompression bombs, oversized zip members, runaway peer feeds."""
import gzip
import time
import zipfile

MAX_ACTIVITY_BYTES = 200 * 1024 ** 2   # one .fit/.gpx after decompression
MAX_ZIP_ENTRIES = 50_000
MAX_IMAGE_PIXELS = 50_000_000          # one picture, decoded at about 4 bytes a pixel: a phone photo is around 12 million (limit_images)
IMAGE_TOO_LARGE = 'that picture is too large. The maximum is 50 megapixels'

# A request's body, by who can send it (the before_request hook in app.py). The Strava export import and the backup restores take the
# app-wide MAX_CONTENT_LENGTH (2 GB, config.py).
MAX_PUBLIC_REQUEST = 1024 ** 2          # nobody signed in: the login form, the friend feeds
MAX_PHONE_REQUEST = 64 * 1024 ** 2      # the phone API and the ride-upload token: the app's largest upload but a video is a 25 MB GPX or photo
MAX_PHONE_VIDEO = 201 * 1024 ** 2       # api_v1.add_photo alone: one video of photos.MAX_VIDEO_BYTES, and the form around it
MAX_PAGE_REQUEST = 512 * 1024 ** 2      # a signed-in page: the activity page sends up to 20 photos of 25 MB at once (services/photos.py)


class LimitExceeded(Exception):
    pass


def limit_images():
    """Once at start-up: Pillow refuses to open a picture over MAX_IMAGE_PIXELS. On its own it only warns up to twice its limit and decodes
    the picture anyway, so that warning is made an error too."""
    import warnings
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    warnings.simplefilter('error', Image.DecompressionBombWarning)


def image_too_large(e):
    """Whether Pillow failed to open a picture because of limit_images, so the message can say so rather than 'not a picture'."""
    from PIL import Image
    return isinstance(e, (Image.DecompressionBombError, Image.DecompressionBombWarning))


def safe_gunzip(data, limit=MAX_ACTIVITY_BYTES):
    out = gzip.GzipFile(fileobj=__import__('io').BytesIO(data)).read(limit + 1)
    if len(out) > limit:
        raise LimitExceeded(f'decompressed data exceeds {limit // 1024 // 1024} MB')
    return out


def safe_zip_read(zf, name, limit=MAX_ACTIVITY_BYTES):
    """zf.read() with a hard cap on actual decompressed bytes (not the header's claimed size)."""
    with zf.open(name) as f:
        out = f.read(limit + 1)
    if len(out) > limit:
        raise LimitExceeded(f'{name} exceeds {limit // 1024 // 1024} MB')
    return out


MAX_CSV_BYTES = 200 * 1024 ** 2


def zip_csv(zf, name):
    """A csv file of a zip as text to read rows from, held to MAX_CSV_BYTES."""
    import io
    return io.StringIO(safe_zip_read(zf, name, MAX_CSV_BYTES).decode('utf-8-sig', errors='replace'), newline='')


def check_zip(zf):
    if len(zf.infolist()) > MAX_ZIP_ENTRIES:
        raise LimitExceeded(f'archive has more than {MAX_ZIP_ENTRIES} files')


def bounded_lines(resp, max_bytes, max_lines, max_seconds, max_line=5 * 1024 ** 2):
    """Yield lines from a streaming HTTP response, raising LimitExceeded past any budget."""
    # One line that comes a byte at a time is peer_http's to stop: it cuts the connection when its time is over
    start, total, n = time.monotonic(), 0, 0
    while True:
        line = resp.readline(max_line + 1)
        if not line:
            return
        total += len(line)
        n += 1
        if len(line) > max_line or total > max_bytes or n > max_lines or time.monotonic() - start > max_seconds:
            raise LimitExceeded('feed exceeded its size/time budget')
        yield line
