"""Finding a place by what's typed: pasted coordinates, read here with no lookup, or a place name looked up on Nominatim (OpenStreetMap's
geocoder). A lookup sends what was typed off this server, so it's a setting (Settings.placeSearch): NULL is OpenStreetMap's own server, 'off'
none, else the address of a self-hosted Nominatim. The page with the box says which, beside it (describe). Off in demo mode whatever the
setting says. Used by the race picker's Nearest to (static/js/challenge_new.js, through static/js/place_search.js and /places/search); the
heatmap's place search can use the same.

OpenStreetMap's server asks (https://operations.osmfoundation.org/policies/nominatim/) for at most one request a second, an honest
User-Agent, results cached, and no search as you type: the box looks up only on Enter or its button, calls here are spaced a second apart and
remembered for a day."""
import re
import threading
import time
from urllib.parse import urlsplit

import requests

from database import query_db

OSM_URL = 'https://nominatim.openstreetmap.org'
OFF = 'off'
USER_AGENT = 'Headwind (self-hosted activity app; https://github.com/AtomBrake/headwind)'
MOST = 5                     # places a lookup gives back
TIMEOUT = 6
CACHE_S = 24 * 3600
CACHE_MOST = 500
GAP_S = 1.0                  # between calls to OpenStreetMap's server

_cache = {}                  # (base, query) -> (when, places)
_lock = threading.Lock()
_last = [0.0]


# ── Coordinates, no lookup ──

_NUM = r'([-+]?\d{1,3}(?:\.\d+)?)'
_PAIR = re.compile(r'^\s*' + _NUM + r'\s*[,;\s]\s*' + _NUM + r'\s*$')
_AT = re.compile(r'[@=/]' + _NUM + r',' + _NUM)      # a map link: …/@54.45,-3.08,13z, ?q=54.45,-3.08, #map=13/54.45/-3.08 (below)
_HEMI = re.compile(r'^\s*(\d{1,3}(?:\.\d+)?)\s*°?\s*([NS])\s*[,;\s]\s*(\d{1,3}(?:\.\d+)?)\s*°?\s*([EW])\s*$', re.I)


def coords(text):
    """(lat, lng) from typed or pasted coordinates, or None: "54.45, -3.08", "54.45 -3.08", "54.45° N, 3.08° W", geo:54.45,-3.08, or a map
    link with them in (Google Maps' @lat,lng, OpenStreetMap's #map=zoom/lat/lng, a ?q=lat,lng)."""
    t = (text or '').strip()
    if not t:
        return None
    if t.lower().startswith('geo:'):
        t = t[4:].split(';')[0].split('?')[0]
    m = _PAIR.match(t)
    if m:
        return _ok(float(m.group(1)), float(m.group(2)))
    m = _HEMI.match(t)
    if m:
        lat, lng = float(m.group(1)), float(m.group(3))
        return _ok(-lat if m.group(2).upper() == 'S' else lat, -lng if m.group(4).upper() == 'W' else lng)
    m = re.search(r'#map=\d+(?:\.\d+)?/' + _NUM + '/' + _NUM, t)
    if m:
        return _ok(float(m.group(1)), float(m.group(2)))
    m = _AT.search(t)
    if m and '://' in t:
        return _ok(float(m.group(1)), float(m.group(2)))
    return None


def _ok(lat, lng):
    return (round(lat, 6), round(lng, 6)) if -90 <= lat <= 90 and -180 <= lng <= 180 else None


# ── The setting ──

def clean(value):
    """A typed Nominatim address as it's saved: an http(s) address with no trailing slash. Raises ValueError with the reason."""
    url = (value or '').strip().rstrip('/')
    if any(c.isspace() for c in url):
        raise ValueError('an address cannot contain spaces')
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('enter the full address, which starts with https:// (for example https://nominatim.example.com)')
    if parts.query or parts.fragment:
        raise ValueError('enter only the address, without a ? or # and the text after it')
    return url


def saved():
    """What Settings.placeSearch holds: None (OpenStreetMap's server), 'off', or an address."""
    try:
        row = query_db('SELECT placeSearch FROM Settings WHERE id=1', one=True)
    except Exception:                                   # no Settings row or column yet (a fresh database before migrate_db)
        return None
    v = ((row['placeSearch'] if row else '') or '').strip()
    return v or None


def base():
    """The Nominatim to ask, or None when lookups are off (the setting, or demo mode)."""
    from services import demo
    if demo.enabled():
        return None
    v = saved()
    if v == OFF:
        return None
    return v or OSM_URL


def describe():
    """For the page with the box: {'on', 'osm' (OpenStreetMap's own server), 'host' (the server's name), 'demo'}."""
    from services import demo
    b = base()
    return {'on': bool(b), 'osm': b == OSM_URL, 'host': urlsplit(b).hostname if b else None, 'demo': demo.enabled()}


# ── Looking a name up ──

class Unavailable(Exception):
    """Lookups are off, or the Nominatim didn't answer usefully. The message says which, for the page."""


def lookup(text):
    """[{name, lat, lng, box: [[south, west], [north, east]] or None}] for a place name, best first, at most MOST. Coordinates come straight
    back as one place without a lookup. Raises Unavailable."""
    p = coords(text)
    if p:
        return [{'name': f'{p[0]}, {p[1]}', 'lat': p[0], 'lng': p[1], 'box': None}]
    q = ' '.join((text or '').split())[:200]
    if not q:
        return []
    b = base()
    if not b:
        raise Unavailable('The search for place names is off' + (' in the demo' if describe()['demo'] else ' (Settings → Maps and climbs)') + '.')
    key = (b, q.lower())
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_S:
            return hit[1]
        if b == OSM_URL:                                 # one a second, as OpenStreetMap's server asks
            wait = _last[0] + GAP_S - now
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
    try:
        r = requests.get(b + '/search', params={'q': q, 'format': 'jsonv2', 'limit': MOST}, timeout=TIMEOUT,
                         headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'}, allow_redirects=False)
        r.raise_for_status()
        found = r.json()
    except (requests.RequestException, ValueError) as e:
        raise Unavailable(f'The place search did not reply ({_why(e)}). Enter coordinates, or the name of a segment or route.') from None
    places = []
    for f in found if isinstance(found, list) else []:
        try:
            lat, lng = float(f['lat']), float(f['lon'])
        except (KeyError, TypeError, ValueError):
            continue
        box = None
        try:
            s, n, w, e = (float(v) for v in f.get('boundingbox') or ())
            box = [[s, w], [n, e]]
        except (TypeError, ValueError):
            pass
        places.append({'name': str(f.get('display_name') or q)[:200], 'lat': lat, 'lng': lng, 'box': box})
    with _lock:
        if len(_cache) >= CACHE_MOST:
            _cache.clear()
        _cache[key] = (time.time(), places)
    return places


def _why(e):
    if isinstance(e, requests.Timeout):
        return 'the reply took too long'
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return f'it returned the status {e.response.status_code}'
    if isinstance(e, ValueError):
        return 'its reply was not a list of places'
    return 'Headwind could not connect to it'
