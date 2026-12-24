"""The Settings area (services/settings_pages.py): its one list agrees with the pages, old links still arrive, every search result opens,
and saving one card leaves the others alone. Full app, throwaway DB."""
import json
import os
import re

import pytest

import database
from services import settings_pages
from tests.test_appearance import app, client  # noqa: F401

pytestmark = pytest.mark.guard
TEMPLATES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'templates')


def _source(name):
    with open(os.path.join(TEMPLATES, name), encoding='utf-8') as f:
        return f.read()


def _page_source(page):
    return _source(f"settings/{page.slug.replace('-', '_')}.html")


def _html(client, url):
    r = client.get(url)
    assert r.status_code == 200, url
    return r.get_data(as_text=True)


def _data(html, name):
    return json.loads(re.search(rf'<script type="application/json" id="{name}">(.*?)</script>', html, re.S).group(1))


@pytest.mark.parametrize('page', settings_pages.PAGES, ids=lambda p: p.slug)
def test_every_card_is_on_its_page_and_in_the_list(page):
    ids = set(re.findall(r'\bid="([\w-]+)"', _page_source(page)))
    assert not [c for c in page.cards if c not in ids], 'in PAGES, but no such id in the template'
    cards = re.findall(r'<(?:div|form|section) [^>]*class="card[ "][^>]*>', _page_source(page))
    named = [re.search(r'\bid="([\w-]+)"', c) for c in cards]
    assert cards and all(named), 'a card with no id: ' + '; '.join(c for c, n in zip(cards, named) if not n)
    assert not [n.group(1) for n in named if n.group(1) not in page.cards], 'a card missing from its Page in PAGES'


def test_every_card_can_be_searched_for():
    cards = [c for p in settings_pages.PAGES for c in p.cards]
    assert len(cards) == len(set(cards)), 'a card on two pages'
    assert sorted(s.card for s in settings_pages.SETTINGS if s.card) == sorted(set(cards) - {'display'})      # one card of several settings
    assert all(bool(s.card) != bool(s.url) for s in settings_pages.SETTINGS)
    assert {p.group for p in settings_pages.PAGES} == {key for key, _ in settings_pages.GROUPS}


def test_the_front_page_and_the_list_beside_a_page_have_every_page(client):  # noqa: F811
    for url in ('/settings/', '/settings/display'):
        html = _html(client, url)
        for page in settings_pages.PAGES:
            assert f'href="{settings_pages.url(page)}"' in html, (url, page.slug)
    assert client.get('/settings/nonsense').status_code == 404


def test_every_search_result_opens(client):  # noqa: F811
    for found in _data(_html(client, '/settings/'), 'settingsIndex'):
        assert client.get(found['url'].split('#')[0], follow_redirects=True).status_code == 200, found


def test_whats_switched_off_isnt_found(client):  # noqa: F811
    found = lambda: {i['label'] for i in _data(_html(client, '/settings/'), 'settingsIndex')}          # noqa: E731
    assert 'Weight target' in found()
    client.post('/settings/features', data={'on': []})
    assert 'Weight target' not in found() and 'Units' in found()


def test_old_links_arrive(client):  # noqa: F811
    moved = _data(_html(client, '/settings/'), 'settingsMoved')
    # the names from before the pages were split, in bookmarks, old notifications and the phone app
    for old in ('you', 'connections', 'sharing', 'server', 'garmin', 'mqtt', 'ai', 'features', 'address', 'email', 'ntfy', 'privacy',
                'backup', 'shared-links', 'terrain-elevation', 'place-search', 'favourites'):
        url, card = moved[old].split('#')
        assert f'id="{card}"' in _html(client, url), old
    assert client.get('/tasks?log=abc').headers['Location'].endswith('/settings/status?log=abc')
    assert client.get('/phones/').headers['Location'].endswith('/settings/phones')
    review = _source('review.html')
    assert not [c for c in settings_pages.REVIEW_CARDS if c != 'review' and f'id="{c}"' not in review]


SAVES = {
    '/settings/display': {'units': 'metric', 'tempUnit': 'F', 'appearance': 'dark', 'periodsShown': '1', 'periodMode': 'calendar', 'weekStart': '0'},
    '/settings/garmin': {'garminSyncMode': 'full', 'garminSyncHours': '3'},
    '/settings/ai': {'aiProvider': 'claude', 'claudeKey': 'sk-ant-x', 'claudeModel': 'claude-sonnet-5-5'},
    '/settings/mqtt': {'mqttHost': '', 'mqttPort': '1884', 'mqttUser': 'u'},
    '/settings/climbs': {'elevationCheckOptIn': '1', 'terrainSource': 'open-meteo'},
    '/settings/place-search': {'placeSearch': 'off'},
    '/settings/ntfy': {'ntfyUrl': 'https://ntfy.example/topic'},
    '/settings/address': {'externalUrl': 'https://headwind.example'},
}


def test_saving_one_card_leaves_the_others_alone(app, client):  # noqa: F811
    """A card posts only its own settings, so one saved from an old tab can't put another's back."""
    def row():
        with app.app_context():
            return dict(database.get_db().execute('SELECT * FROM Settings WHERE id=1').fetchone())
    changed = {}
    for url, form in SAVES.items():
        before = row()
        r = client.post(url, data=form)
        assert r.status_code == 302 and re.search(r'^/settings/.+#', r.headers['Location']), (url, 'goes back to its own card')
        after = row()
        changed[url] = {c for c in after if after[c] != before[c]}
        assert changed[url], url
    for url, columns in changed.items():
        for other, theirs in changed.items():
            assert other == url or not columns & theirs, (url, other)
