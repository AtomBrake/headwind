"""Open Food Facts requests, made the way its current APIs accept them.

The search (search.openfoodfacts.org, "search-a-licious") takes only the parameters its schema names (q, page_size, fields,
sort_by, langs and a few more) and answers 422 to anything else, so filters go in the query in Lucene syntax: the country
is `countries:"en:united-kingdom"`. That clause filters rather than boosts, so "UK first" is a UK search and, when it finds
nothing, a worldwide one. Text a rider types is reduced to its words before it goes in the query, as a stray colon, quote,
bracket or bare AND makes the search answer 400.

The search index no longer carries `nutriments` for most products, so a hit without them is filled in from the product API
(world.openfoodfacts.org/api/v2/product/<code>.json), which still has them. That API takes about one request a second, after a
short burst, and answers 429 beyond it (measured 2026-11-30), so every lookup here waits its turn on PACE.

Every refusal is logged as a warning: a 4xx here means a request the API no longer takes, not "no results"."""
import logging
import re
import threading
import time

import requests

log = logging.getLogger(__name__)

SEARCH_URL = 'https://search.openfoodfacts.org/search'
PRODUCT_URL = 'https://world.openfoodfacts.org/api/v2/product/{}.json'
HEADERS = {'User-Agent': 'Headwind-Nutrition/1.0'}
UK = 'countries:"en:united-kingdom"'
SEARCH_PARAMS = frozenset({'q', 'page_size', 'fields'})   # all this app sends, each one in the API's schema

_OPERATORS = {'AND', 'OR', 'NOT', 'TO'}


def query(text, uk_only=False):
    """The `q` for a rider's text: its words only (so no Lucene syntax gets through), and the UK filter if asked for.
    '' when the text has no words."""
    words = re.findall(r"\w+(?:['’.,&-]\w+)*", text or '')
    words = [w.lower() if w in _OPERATORS else w for w in words]
    if not words:
        return ''
    return ' '.join(words + ([UK] if uk_only else []))


def _refused(what, resp):
    text = ' '.join(re.sub(r'<[^>]+>', ' ', resp.text or '').split())      # a JSON reason as it is, an nginx page as its words
    log.warning('Open Food Facts %s refused (HTTP %s): %s', what, resp.status_code, text[:300])


def search(text, page_size, fields, uk_only=False, timeout=5):
    """The search's hits for text: a list ([] = nothing found), or None when the API is unreachable or refuses the request."""
    q = query(text, uk_only)
    if not q:
        return []
    try:
        resp = requests.get(SEARCH_URL, params={'q': q, 'page_size': page_size, 'fields': fields},
                            timeout=timeout, headers=HEADERS)
    except Exception:
        log.warning('Open Food Facts search failed', exc_info=True)
        return None
    if not resp.ok:
        _refused('search', resp)
        return None
    try:
        return resp.json().get('hits') or []
    except Exception:
        log.warning('Open Food Facts search gave an answer that is not JSON', exc_info=True)
        return None


class _Pace:
    """A token bucket: `per_second` requests a second, `burst` at once after a rest. Shared by every thread of the process."""
    def __init__(self, per_second, burst):
        self.rate, self.burst = per_second, burst
        self.tokens, self.at = float(burst), time.monotonic()
        self.lock = threading.Lock()

    def take(self, deadline=None):
        """True once a request may go; False if that would be after `deadline` (a time.monotonic())."""
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.burst, self.tokens + (now - self.at) * self.rate)
                self.at = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return True
                wait = (1 - self.tokens) / self.rate
            if deadline is not None and time.monotonic() + wait > deadline:
                return False
            time.sleep(wait)

    def drain(self):
        """Refused for going too fast: start again from empty."""
        with self.lock:
            self.tokens, self.at = 0.0, time.monotonic()


PACE = _Pace(per_second=1, burst=4)


def product(barcode, fields, timeout=5, deadline=None):
    """The product API's record for a barcode, or None (not found, unreachable, refused, or no turn before `deadline`)."""
    if not PACE.take(deadline):
        return None
    try:
        resp = requests.get(PRODUCT_URL.format(barcode), params={'fields': fields}, timeout=timeout, headers=HEADERS)
    except Exception:
        log.warning('Open Food Facts product lookup failed', exc_info=True)
        return None
    if resp.status_code == 404:
        return None                     # the product API's answer for a barcode it doesn't know
    if not resp.ok:
        if resp.status_code == 429:
            PACE.drain()
        _refused('product lookup', resp)
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    return data.get('product') if data.get('status') == 1 else None


def products(barcodes, fields, timeout=5, deadline=None):
    """{barcode: record} for those the product API has, asked for in order, as many as their turns allow before `deadline`."""
    found = {}
    for b in dict.fromkeys(b for b in barcodes if b):
        if deadline is not None and time.monotonic() >= deadline:
            break
        p = product(b, fields, timeout, deadline)
        if p:
            found[b] = p
    return found
