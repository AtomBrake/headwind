"""Asking Open Food Facts for foods (services/off_search.py, /nutrition/api/search and the other lookups that use it).

The search (search.openfoodfacts.org) answers 422 to any parameter its schema doesn't name, which once emptied every
search: so each request here may carry only the parameters in SEARCH_SCHEMA, the country goes in `q`, and a refusal is
logged as a warning rather than taken for "no results". Its index has no nutrients for most products, so those hits are
filled in from the product API. Nothing here reaches the network: requests.get is replaced."""
import logging

import pytest

from services import food_cache, food_lookup, off_search
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)

# The GET /search parameters in the API's own schema (https://search.openfoodfacts.org/openapi.json, read 2026-11-30)
SEARCH_SCHEMA = {'facets', 'charts', 'charts_y_axis', 'fields', 'page_size', 'page', 'sort_by', 'q', 'boost_phrase',
                 'langs', 'index_id', 'debug_info'}
PRODUCT_SCHEMA = {'fields'}

OATS = {'code': '5000128413800', 'product_name': 'Porridge Oats', 'brands': ['xx:Co-op'],
        'image_front_small_url': 'https://images.openfoodfacts.org/oats.jpg'}           # as the index gives it: no nutrients
OATS_PRODUCT = {**OATS, 'brands': 'Co-op', 'nutriments': {
    'energy-kcal_100g': 370, 'proteins_100g': 11.5, 'carbohydrates_100g': 68.8, 'fat_100g': 7.8, 'fiber_100g': 8.8}}
GRANOLA = {'code': '5000000000017', 'product_name': 'Granola', 'brands': ['quorn'], 'nutriments': {
    'energy-kcal_100g': 450, 'proteins_100g': 9, 'carbohydrates_100g': 60, 'fat_100g': 18}}


class _Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status
        self.ok = status < 400
        self.text = str(data)

    def json(self):
        return self.data


@pytest.fixture(autouse=True)
def _own_cache(monkeypatch):
    monkeypatch.setattr(food_cache, '_path', None)     # set once per process otherwise: each test has its own database
    monkeypatch.setattr(off_search, 'PACE', off_search._Pace(per_second=1000, burst=1000))   # no waiting, but in test_pace


@pytest.fixture
def off(monkeypatch):
    """The requests made, as (url, params); the search answers with .hits (or .status), the product API with .products."""
    class Calls(list):
        hits = [OATS, GRANOLA]
        uk_hits = None           # what a search with the UK filter finds, when not .hits
        status = 200
        product_status = 200
        products = {OATS['code']: OATS_PRODUCT}
        any_product = False      # the product API has every barcode asked for

        def searches(self):
            return [p for u, p in self if u == off_search.SEARCH_URL]

        def lookups(self):
            return [(u, p) for u, p in self if u != off_search.SEARCH_URL]
    calls = Calls()

    def get(url, params=None, headers=None, timeout=None, **kw):
        calls.append((url, dict(params or {})))
        assert timeout, 'every request to Open Food Facts has a timeout'
        assert headers and headers.get('User-Agent')
        if url == off_search.SEARCH_URL:
            if calls.status != 200:
                return _Reply({'detail': [{'type': 'extra_forbidden', 'msg': 'Extra inputs are not permitted'}]}, calls.status)
            uk = off_search.UK in params['q']
            return _Reply({'hits': calls.uk_hits if uk and calls.uk_hits is not None else calls.hits})
        code = url.rsplit('/', 1)[1].removesuffix('.json')
        if calls.product_status != 200:
            return _Reply('<html><head><title>429 Too Many Requests</title></head><body><h1>429 Too Many Requests</h1></body></html>',
                          calls.product_status)
        product = calls.products.get(code) or calls.any_product and {**OATS_PRODUCT, 'code': code}
        return _Reply({'status': 1, 'product': product}) if product else _Reply({'status': 0}, 404)
    monkeypatch.setattr(off_search.requests, 'get', get)
    return calls


def _only_known_parameters(calls):
    for params in calls.searches():
        assert set(params) <= SEARCH_SCHEMA, f'the search refuses {set(params) - SEARCH_SCHEMA} with a 422'
    for _url, params in calls.lookups():
        assert set(params) <= PRODUCT_SCHEMA


def test_the_search_sends_only_parameters_the_api_takes_with_the_country_in_the_query(client, off):
    found = client.get('/nutrition/api/search?q=porridge oats').get_json()
    _only_known_parameters(off)
    (params,) = off.searches()
    assert params['q'] == 'porridge oats countries:"en:united-kingdom"'
    assert 'countries_tags_en' not in params
    assert [(f['name'], f['brand'], f['kcal_per_100g']) for f in found] == [('Porridge Oats', 'Co-op', 370), ('Granola', 'quorn', 450)]
    assert not any(f.get('offline') or f.get('cached') for f in found)


def test_a_hit_without_nutrients_is_filled_in_from_the_product_api(client, off):
    client.get('/nutrition/api/search?q=porridge oats')
    assert [u for u, _p in off.lookups()] == ['https://world.openfoodfacts.org/api/v2/product/5000128413800.json']


def test_nothing_in_the_uk_looks_worldwide(client, off):
    off.uk_hits = []
    found = client.get('/nutrition/api/search?q=granola').get_json()
    assert [p['q'] for p in off.searches()] == ['granola countries:"en:united-kingdom"', 'granola']
    assert [f['name'] for f in found] == ['Porridge Oats', 'Granola']


def test_a_refused_search_is_a_warning_and_falls_back_to_the_saved_copy(client, off, caplog):
    off.status = 422
    with client.application.app_context():
        food_cache.init_path()
        food_cache.store([{'barcode': '1', 'name': 'Porridge Oats', 'brand': 'Saved', 'kcal_per_100g': 370}])
    with caplog.at_level(logging.WARNING, logger='services.off_search'):
        found = client.get('/nutrition/api/search?q=porridge oats').get_json()
    refused = [r for r in caplog.records if r.name == 'services.off_search']
    assert refused and refused[0].levelno == logging.WARNING
    assert '422' in refused[0].getMessage() and 'Extra inputs are not permitted' in refused[0].getMessage()
    assert len(off.searches()) == 1, 'a refusal is not "nothing found": no worldwide search after it'
    assert [(f['brand'], f['offline']) for f in found] == [('Saved', True)]


def test_typed_text_reaches_the_query_as_words_only():
    assert off_search.query('porridge: oats [500g] "x') == 'porridge oats 500g x'
    assert off_search.query("ben & jerry's (cookie dough)") == "ben jerry's cookie dough"
    assert off_search.query('oats AND honey OR', uk_only=True) == 'oats and honey or countries:"en:united-kingdom"'
    assert off_search.query('m&s semi-skimmed') == 'm&s semi-skimmed'
    assert off_search.query(' :"[] ') == ''


def test_text_with_no_words_asks_nothing(client, off):
    assert client.get('/nutrition/api/search?q=%22%3A').get_json() == []
    assert off == []


def test_the_other_lookups_send_only_parameters_the_api_takes(client, off):
    assert client.get('/nutrition/api/stock-image?name=porridge oats').get_json()['image_url'] == OATS['image_front_small_url']
    assert client.get('/nutrition/api/lookup/5000128413800').get_json()['name'] == 'Porridge Oats'
    from routes.nutrition import _off_images
    assert _off_images('porridge oats')[0]['title'] == 'Co-op Porridge Oats'
    with client.application.app_context():
        food_cache.init_path()
        assert food_lookup._from_off('Co-op Porridge Oats 1kg', 370) is not None
    _only_known_parameters(off)
    assert off.searches() and off.lookups()


def test_an_import_fills_in_only_hits_whose_name_matches(client, off):
    off.hits = [{**OATS, 'code': str(n), 'product_name': f'Chocolate Biscuit {n}'} for n in range(8)] + [OATS]
    with client.application.app_context():
        food_cache.init_path()
        assert food_lookup._from_off('Co-op Porridge Oats', 370)['match'] == 'Co-op Porridge Oats'
    assert [u.rsplit('/', 1)[1] for u, _p in off.lookups()] == ['5000128413800.json']


def test_a_product_kept_fresh_locally_is_not_asked_for_again(client, off):
    client.get('/nutrition/api/search?q=porridge oats')
    del off[:]
    found = client.get('/nutrition/api/search?q=porridge oats').get_json()
    assert off.lookups() == []
    assert [f['name'] for f in found] == ['Porridge Oats', 'Granola']
    assert not any('_kept' in f or f.get('cached') for f in found), 'asked of the search, so not labelled as saved'


def test_pace(client, off, monkeypatch):
    """The product API takes about one request a second after a burst: a search fills in what its turns allow in 3 s."""
    clock = [1000.0]
    monkeypatch.setattr(off_search.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(off_search.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(off_search, 'PACE', off_search._Pace(per_second=1, burst=2))
    off.hits = [{**OATS, 'code': str(n)} for n in range(12)]
    off.any_product = True
    found = client.get('/nutrition/api/search?q=porridge oats').get_json()
    assert len(off.lookups()) == len(found) == 5        # two at once, then one at 1 s, 2 s and 3 s


def test_too_fast_is_a_warning_and_waits(client, off, caplog, monkeypatch):
    monkeypatch.setattr(off_search, 'PACE', off_search._Pace(per_second=1, burst=4))
    off.product_status = 429
    with caplog.at_level(logging.WARNING, logger='services.off_search'):
        assert client.get('/nutrition/api/search?q=porridge oats').get_json()[0]['name'] == 'Granola'
    (refused,) = [r.getMessage() for r in caplog.records if r.name == 'services.off_search']
    assert refused == 'Open Food Facts product lookup refused (HTTP 429): 429 Too Many Requests 429 Too Many Requests'
    assert off_search.PACE.tokens < 1
