"""Zwift's own picture of each of its worlds (services/zwift.WORLDS), which a page draws under a track. The pictures are Zwift's and are not kept here:
image fetches one from Zwift's CDN when a page first asks for it, and keeps it in memory.

Not in zwift.py, as that is code that reads files (services/reimport.READER_MODULES): a change there makes the next import read every file again.

A picture covers its world's box exactly, but for Paris. Zwift drew the ones of Makuri Islands, France, Paris and Scotland with east at the
bottom, so they are turned here to have north at the top. To check a picture, draw the lines of the world's routes (zwift_routes.line) on it: they
follow its roads. The names are from zwift-data (https://github.com/andipaetzold/zwift-data, MIT, Andi Pätzold), but for Paris."""
import io
import logging
import threading
from collections import namedtuple

import requests

from services import zwift

log = logging.getLogger(__name__)

_CDN = 'https://cdn.zwift.com/static/images/maps/'
CREDIT = 'Map © Zwift'

# file: its name at Zwift. turned: it has east at the bottom. box: (south, north, west, east), None for the world's own. version: goes in its address
# here, so that a browser or a phone that keeps the picture gets the new one after a change to its row
Picture = namedtuple('Picture', 'file turned box version', defaults=(False, None, 1))
PICTURES = {
    'watopia':        Picture('MiniMap_Watopia_2.png'),
    'richmond':       Picture('MiniMap_Richmond.png'),
    'london':         Picture('MiniMap_London.png'),
    'new-york':       Picture('MiniMap_NewYork_2.png'),
    'innsbruck':      Picture('MiniMap_Innsbruck.png'),
    'bologna':        Picture('MiniMap_Bologna.png'),
    'yorkshire':      Picture('MiniMap_Yorkshire.png'),
    'crit-city':      Picture('MiniMap_CritCity.png'),
    'makuri-islands': Picture('MiniMap_Japan.png', turned=True, version=2),
    'france':         Picture('MiniMap_France.png', turned=True, version=2),
    # With the roads of 2026, up to Montmartre. As large as the old picture (MiniMap_Champs.png), but a quarter of it further north and east
    'paris':          Picture('MiniMap_Paris_2.png', turned=True, box=(48.8485375, 48.9248875, 2.285125, 2.401225), version=2),
    'scotland':       Picture('MiniMap_Scotland.png', turned=True, version=2),
}


def name(slug):
    """What a world's picture is called in its address (/heatmap/zwift/<name>.png, /api/v1/zwift/<name>.png)."""
    v = PICTURES[slug].version
    return slug if v == 1 else f'{slug}.{v}'


def world(name_):
    """The slug of the world whose picture has this name, or None. An address without the version, or with an old one, still works."""
    slug = name_.split('.')[0]
    return slug if slug in PICTURES else None


def for_page(w):
    """What a page's script needs to draw a world: its name, Leaflet's [[south, west], [north, east]] of its picture, and the picture's address."""
    s, n, west, east = PICTURES[w['slug']].box or w['box']
    return {'slug': w['slug'], 'name': w['name'], 'bounds': [[s, west], [n, east]], 'madeUp': w['madeUp'],
            'url': f"/heatmap/zwift/{name(w['slug'])}.png"}


_images = {}
_lock = threading.Lock()
_turning = threading.Lock()                 # one at a time: a large picture needs about 300 MB while it is turned


def _turn(png):
    from PIL import Image
    out = io.BytesIO()
    with Image.open(io.BytesIO(png)) as im:
        im.transpose(Image.Transpose.ROTATE_90).save(out, 'PNG')
    return out.getvalue()


def image(slug):
    """A world's picture as PNG bytes, north at the top, fetched from Zwift once per run (up to about 3 MB each), or None for an unknown world or a
    failed fetch."""
    p = PICTURES.get(slug)
    if not p:
        return None
    with _lock:
        if slug in _images:
            return _images[slug]
    try:
        r = requests.get(_CDN + p.file, timeout=20, headers={'User-Agent': 'Headwind/1.0 (self-hosted bike app)'})
    except requests.RequestException:
        log.debug('Zwift map fetch failed for %s', slug, exc_info=True)
        return None
    if r.status_code != 200 or not r.content.startswith(b'\x89PNG'):
        log.debug('Zwift map fetch for %s: HTTP %s', slug, r.status_code)
        return None
    png = r.content
    if p.turned:
        with _turning:
            with _lock:
                if slug in _images:             # another request turned it while this one waited
                    return _images[slug]
            try:
                png = _turn(png)
            except Exception:                   # no map is better than one on its side
                log.warning('The Zwift map of %s could not be turned', slug, exc_info=True)
                return None
    with _lock:
        _images[slug] = png
    return png
