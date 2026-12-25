"""The Gallery page (routes/gallery.py, services/gallery.py): what it lists, its order and months, its filters and its pages. Throwaway DB."""
import re

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import credentials, gallery, logs, photos


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


ACTIVITIES = (('ride', 'Hill <loop>', 'GravelRide', 1, '2026-10-20T08:00:00'), ('run', 'Lunch run', 'TrailRun', 1, '2026-10-03T12:00:00'),
              ('old', None, 'Run', 1, '2025-05-01T09:00:00'), ('hers', "A friend's ride", 'Ride', 2, '2026-10-21T08:00:00'))


def name_of(n, ext='.jpg'):
    return f'act_{n:012x}{ext}'


def _add(app, activity_id, n, position=0, video=False, caption=None):
    with app.app_context():
        db = database.get_db()
        db.execute('INSERT INTO ActivityPhoto (id, activityId, filename, position, caption) VALUES (?,?,?,?,?)',
                   [n, activity_id, name_of(n, '.mp4' if video else '.jpg'), position, caption])
        db.commit()


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Rider', 1), (2, 'Sam', 0)")
        db.executemany('INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime) VALUES (?,?,?,?,?,20000,3600)', ACTIVITIES)
        photos.ensure_schema(db)
        db.commit()
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'avatars'))
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    yield app_module.create_app()
    logs.setup()


@pytest.fixture
def client(app):
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


@pytest.fixture
def filled(app):
    _add(app, 'run', 1)
    _add(app, 'ride', 2, position=1)
    _add(app, 'ride', 3, position=0, caption='At the "top"')              # the ride's cover, though it was added later
    _add(app, 'ride', 4, position=2, video=True)
    _add(app, 'old', 5)
    _add(app, 'hers', 6)
    return app


def _shown(page):
    """The ids of the photos on the page, in order."""
    return [int(n, 16) for n in re.findall(r'class="gallery-open" href="/activities/photo/act_([0-9a-f]{12})\.', page)]


def _get(client, url='/gallery'):
    r = client.get(url)
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_empty(client):
    page = _get(client)
    assert 'No photos yet' in page and '<select' not in page
    assert re.search(r'href="/gallery"\s+class="nav-item active"', page)


def test_newest_activity_first_by_month_in_the_activitys_order(client, filled):
    page = _get(client)
    assert _shown(page) == [3, 2, 4, 1, 5]                              # never another athlete's
    assert re.findall(r'<h2 class="section-head">(.*?)</h2>', page) == ['October 2026', 'May 2025']
    assert '4 photos and 1 video<' in page and 'Show more' not in page


def test_each_one_names_and_links_its_activity(client, filled):
    page = _get(client)
    assert page.count('class="gallery-activity" href="/activities/ride"') == 3
    assert 'Hill &lt;loop&gt;' in page and '<loop>' not in page and '20 Oct 2026' in page and 'data-caption="At the &#34;top&#34;"' in page
    assert re.search(r'href="/activities/old" title="Run"', page)       # one with no name: its sport


def test_a_video_is_not_loaded_with_the_page(client, filled):
    page = _get(client)
    assert re.findall(r'<video [^>]*?src="[^"]*"[^>]*>', page) == re.findall(r'<video data-src="[^"]*\.mp4#t=0\.5" preload="none"[^>]*>', page) != []
    assert not re.search(r'<img[^>]*\.mp4', page)


@pytest.mark.parametrize('query, want', [
    ('sport=run', [1, 5]), ('sport=TrailRun', [1]), ('sport=ride', [3, 2, 4]), ('year=2025', [5]), ('year=2026&sport=run', [1]),
    ('show=videos', [4]), ('show=photos', [3, 2, 1, 5]), ('show=videos&year=2025', []),
    ('sport=nope&year=20&show=x&after=junk', [3, 2, 4, 1, 5])])            # anything else is no filter
def test_filters(client, filled, query, want):
    page = _get(client, '/gallery?' + query)
    assert _shown(page) == want
    assert ('Nothing matches' in page) == (not want)


def test_the_filters_offer_what_there_is(client, filled):
    page = _get(client, '/gallery?sport=GravelRide&year=2026')
    assert re.findall(r'<option( selected)?>(\d+)</option>', page) == [(' selected', '2026'), ('', '2025')]
    assert '<option value="ride" selected>' in page and 'All runs' in page and 'Swim' not in page


def test_pages_have_each_photo_once_and_keep_the_filters(client, app, monkeypatch):
    monkeypatch.setattr(gallery.Gallery.page, '__defaults__', (None, 3))
    for n in range(1, 9):
        _add(app, 'ride' if n % 2 else 'run', n, position=0 if n < 5 else 1)
    _add(app, 'run', 20, video=True)
    url, seen = '/gallery?show=photos', []
    page = _get(client, url)
    while True:
        seen.append(_shown(page))
        more = re.search(r'<p class="gallery-more"><a [^>]*href="([^"]*)"', page)
        if not more:
            break
        if len(seen) == 1:                                              # what was already shown goes, and a newer one comes
            with app.app_context():
                database.get_db().execute('DELETE FROM ActivityPhoto WHERE id=1')
                database.get_db().commit()
            _add(app, 'ride', 30, position=-1)
        assert 'show=photos' in more[1]
        page = _get(client, more[1].replace('&amp;', '&') + '&part=1')
        assert '<html' not in page and '<section' in page
    assert seen == [[1, 3, 5], [7, 2, 4], [6, 8]]


def test_an_activity_without_a_date(client, app):
    with app.app_context():
        database.get_db().execute("UPDATE Activity SET startDateLocal=NULL WHERE id='old'")
        database.get_db().commit()
    _add(app, 'old', 1)
    _add(app, 'run', 2)
    page = _get(client)
    assert _shown(page) == [2, 1] and 'No date' in page


def test_it_needs_a_sign_in(app):
    assert app.test_client().get('/gallery').status_code == 302
