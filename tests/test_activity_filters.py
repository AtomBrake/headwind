"""The activity lists' more filters (services/activity_filters.py): what an activity has, indoors or out, where it came from, the order, and paging
through a flat list. All in the URL, kept on the page's links and dropped by Clear. Full app, throwaway DB."""
import re

import pytest

import app as app_module
import config
import database
from services import activity_filters, credentials, streams, tracks


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


ACTS = (   # id, sport, day, km, climb m, secs, watts, hr, cadence, startLat, source, originId
    ('garmin_1', 'Ride', '2026-10-01', 40, 600, 5400, 180, 140, 85, 50.7, None, None),
    ('12345', 'Run', '2026-10-02', 10, 80, 3000, None, 150, None, 50.7, None, None),
    ('imp_zw', 'VirtualRide', '2026-10-03', 30, 200, 3600, 200, None, 90, None, None, None),
    ('wk_walk', 'Walk', '2026-10-04', 5, 20, 3600, None, None, None, 50.7, 'ios', None),
    ('man_x', 'Ride', '2026-10-05', 20, 0, 3000, None, None, None, None, 'manual', None),
    ('wk_conv', 'Other', '2026-10-06', 0, 0, 1800, None, 120, None, None, 'converted', 'garmin_9'),
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        for aid, sport, day, km, climb, secs, watts, hr, cad, lat, src, origin in ACTS:
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, totalElevationGain, movingTime, averageSpeed, "
                       "averageWatts, averageHeartrate, averageCadence, startLat, source, originId) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       [aid, aid, sport, f'{day}T08:00:00', km * 1000, climb, secs, km * 1000 / secs, watts, hr, cad, lat, src, origin])
            if watts:
                streams.save(db, aid, {'time': {'data': [0, 1, 2]}, 'watts': {'data': [None, watts, 0]}})
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _ids(client, query):
    html = client.get('/activities?' + query).get_data(as_text=True)
    return re.findall(r'<a href="/activities/(\w+)">', html)


@pytest.mark.parametrize('query, ids', [
    ('power=1', {'garmin_1', 'imp_zw'}),
    ('power=0', {'12345', 'wk_walk', 'man_x', 'wk_conv'}),
    ('hr=1&gps=1', {'garmin_1', '12345'}),
    ('cadence=1', {'garmin_1', 'imp_zw'}),
    ('gps=0', {'imp_zw', 'man_x', 'wk_conv'}),
    ('place=indoor', {'imp_zw'}),
    ('place=outdoor&power=1', {'garmin_1'}),
    ('source=garmin', {'garmin_1', 'wk_conv'}),               # a Garmin ride changed into a workout long ago, by its originId
    ('source=strava', {'12345'}),
    ('source=file', {'imp_zw'}),
    ('source=phone', {'wk_walk'}),
    ('source=manual', {'man_x'}),
    ('power=nonsense&source=elsewhere', {a[0] for a in ACTS}),  # anything else is no filter
])
def test_each_filter(client, query, ids):
    assert set(_ids(client, query)) == ids


@pytest.mark.parametrize('sort, first', [('distance', ['garmin_1', 'imp_zw', 'man_x']), ('climb', ['garmin_1', 'imp_zw', '12345']),
                                         ('time', ['garmin_1', 'wk_walk', 'imp_zw']), ('oldest', ['garmin_1', '12345', 'imp_zw']),
                                         ('speed', ['imp_zw', 'garmin_1', 'man_x'])])
def test_the_list_in_another_order(client, sort, first):
    html = client.get(f'/activities?sort={sort}').get_data(as_text=True)
    assert 'tree-year' not in html and '6 results' in html
    assert re.findall(r'<a href="/activities/(\w+)">', html)[:3] == first
    assert 'action="/activities/bulk-sport"' not in html                 # nothing narrowed: no "change the type of all 6"


def test_paging_through_a_flat_list_keeps_the_filters(client, monkeypatch):
    monkeypatch.setattr(activity_filters, 'PAGE', 2)
    html = client.get('/activities?sort=distance&hr=1').get_data(as_text=True)
    assert '3 results · page 1 of 2' in html and re.findall(r'<a href="/activities/(\w+)">', html) == ['garmin_1', '12345']
    nxt = re.search(r'href="([^"]+)">Next ›', html).group(1).replace('&amp;', '&')
    assert 'hr=1' in nxt and 'sort=distance' in nxt and 'page=2' in nxt
    page2 = client.get(nxt).get_data(as_text=True)
    assert re.findall(r'<a href="/activities/(\w+)">', page2) == ['wk_conv'] and '‹ Previous' in page2
    assert set(re.search(r'name="ids" value="([^"]+)"', page2).group(1).split(',')) == {'garmin_1', '12345', 'wk_conv'}   # every page's, not this one's


def test_links_keep_the_filters_and_clear_drops_them(client):
    html = client.get('/activities?power=1&source=garmin&sort=climb').get_data(as_text=True)
    assert 'More filters · 2 on' in html and '<details class="more-filters" open>' in html
    assert re.search(r'href="/activities\?group=ride&amp;power=1&amp;source=garmin&amp;sort=climb"', html)     # the "Only rides" shortcut
    clear = re.search(r'href="([^"]*)" class="btn btn-secondary btn-sm">&times; Clear', html).group(1)
    assert 'power' not in clear and 'sort' not in clear
    plain = client.get('/activities').get_data(as_text=True)
    assert '<details class="more-filters">' in plain


def test_the_activities_page_is_one_table_of_every_year_a_page_at_a_time(client, monkeypatch):
    with client.application.app_context():
        db = database.get_db()
        db.execute("UPDATE Activity SET startDateLocal='2019-03-02T08:00:00' WHERE id='12345'")
        db.commit()
    html = client.get('/activities').get_data(as_text=True)
    ids = re.findall(r'<a href="/activities/(\w+)">', html)
    assert set(ids) == {a[0] for a in ACTS} and ids[-1] == '12345', 'every year together, with nothing to open, newest first'
    assert 'act-table' in html and 'tree-year' not in html and '6 activities' in html and '&times; Clear' not in html
    monkeypatch.setattr(activity_filters, 'PAGE', 2)
    last = client.get('/activities?page=99').get_data(as_text=True)
    assert 'page 3 of 3' in last and re.findall(r'<a href="/activities/(\w+)">', last)[-1] == '12345', 'past the end: the last page'
    assert 'tree-year' in client.get('/dashboard').get_data(as_text=True), 'the dashboard keeps its history tree'


def test_the_tables_headings_sort_the_whole_list_and_turn_it_round(client):
    def heading(html, label):
        th, href = re.search(r'<th([^>]*)><a class="th-sort" href="([^"]+)">' + label, html).groups()
        return th, href.replace('&amp;', '&').split('#')[0]
    html = client.get('/activities?hr=1').get_data(as_text=True)
    assert 'aria-sort="descending"' in heading(html, 'Date')[0] and 'sort=oldest' in heading(html, 'Date')[1]
    th, href = heading(html, 'Distance')
    assert 'aria-sort' not in th and 'sort=distance' in href and 'hr=1' in href
    html = client.get(href).get_data(as_text=True)
    down = re.findall(r'<a href="/activities/(\w+)">', html)
    th, href = heading(html, 'Distance')
    assert 'aria-sort="descending"' in th and 'sort=distance-asc' in href
    assert '<details class="more-filters" open>' in html, 'hr=1 is on'
    html = client.get(href).get_data(as_text=True)
    assert 'aria-sort="ascending"' in heading(html, 'Distance')[0]
    assert set(re.findall(r'<a href="/activities/(\w+)">', html)) == set(down)
    assert '<details class="more-filters">' in client.get('/activities?sort=distance').get_data(as_text=True), "a heading's sort doesn't open them"


def test_smallest_first_puts_the_ones_with_none_last(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("UPDATE Activity SET distance=NULL WHERE id='wk_walk'")
        db.execute("UPDATE Activity SET distance=0 WHERE id='man_x'")
        db.execute("UPDATE Activity SET distance=5 WHERE id='wk_conv'")
        db.commit()
    ids = _ids(client, 'sort=distance-asc')
    assert ids[0] == 'wk_conv' and set(ids[-2:]) == {'wk_walk', 'man_x'}


@pytest.mark.parametrize('page, pages, numbers', [(1, 1, [1]), (1, 35, [1, 2, 3, None, 35]), (4, 35, [1, 2, 3, 4, 5, 6, None, 35]),
                                                  (20, 35, [1, None, 18, 19, 20, 21, 22, None, 35]), (35, 35, [1, None, 33, 34, 35])])
def test_page_numbers(page, pages, numbers):
    from routes.dashboard import _page_numbers
    assert _page_numbers(page, pages) == numbers


def test_the_dashboard_list_and_totals_follow_them(client):
    html = client.get('/dashboard?power=1').get_data(as_text=True)
    assert set(re.findall(r'<a href="/activities/(\w+)">', html)) == {'garmin_1', 'imp_zw'}
    assert re.search(r'>2h 30m</div>\s*<div class="m-label">Total Time', html)      # 1:30 + 1:00 with power, not every activity's time


def test_how_many_to_a_page_is_chosen_and_remembered(client):
    with client.application.app_context():
        db = database.get_db()
        for i in range(120):
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, type, startDateLocal, distance, movingTime) "
                       "VALUES (?, 'Lap', 1, 'Run', 'Run', ?, 5000, 1500)", [f'lap{i}', f'2020-01-01T08:{i // 60:02d}:{i % 60:02d}'])
        db.commit()
    count = lambda html: html.count('<tr data-pick=')
    get = lambda url: client.get(url).get_data(as_text=True)
    html = get('/activities?q=Lap&sort=time')
    assert count(html) == 100 and '<option value="100" selected>' in html, '100 until one is chosen'
    form = re.search(r'<form[^>]*class="per-page">.*?</form>', html, re.S).group(0)
    assert re.findall(r'<option value="(\w+)"', form) == ['25', '50', '100', '250', 'all']
    assert 'name="q" value="Lap"' in form and 'name="sort" value="time"' in form and 'name="page"' not in form, 'the filters kept, from page 1'
    html = get('/activities?q=Lap&per=25')
    assert count(html) == 25 and 'page 1 of 5' in html
    assert count(get('/activities?q=Lap&page=5')) == 20, 'remembered, with nothing in the link'
    html = get('/activities?per=all')
    assert count(html) == 126 and 'class="pager"' not in html and '<option value="all" selected>' in html
    assert count(get('/activities?per=7')) == 126, "not one of the choices: what was chosen stays"
    assert 'class="per-page"' not in get('/activities?hr=1'), 'a short list has nothing to choose'


def test_the_columns_shown_are_chosen_and_remembered(client):
    get = lambda url: client.get(url).get_data(as_text=True)
    heads = lambda html: re.findall(r'class="th-sort" href="[^"]+">([^<]+)<', html)
    ticked = lambda html: re.findall(r'name="cols" value="(\w+)" checked', html)
    html = get('/activities?hr=1')
    assert heads(html) == ['Date', 'Distance', 'Time', 'Speed', 'Climb'] and ticked(html) == ['date', 'distance', 'time', 'speed', 'climb']
    menu = re.search(r'<form[^>]*class="col-menu-list">.*?</form>', html, re.S).group(0)
    assert 'name="hr" value="1"' in menu and 'name="cols" value=""' in menu, 'the filters kept, and none ticked still sent'
    html = get('/activities?cols=&cols=power&cols=date&cols=hr&cols=nonsense')
    assert heads(html) == ['Power', 'Date', 'Heart rate'], 'in the order they were put in'
    assert re.findall(r'name="cols" value="(\w+)"', html) == ['power', 'date', 'hr', 'distance', 'time', 'speed', 'climb'], 'the menu too, the hidden ones last'
    row = re.search(r'<tr data-pick="garmin_1".*?</tr>', html, re.S).group(0)
    assert re.search(r'<td class="num">\d+ W</td>\s*<td class="act-date">.*?</td>\s*<td class="num">\d+ bpm</td>', row), 'the cells follow the headings'
    assert heads(get('/activities?sort=distance')) == ['Power', 'Date', 'Heart rate'], 'remembered, with nothing in the link'
    assert heads(get('/activities?cols=time&cols=time')) == ['Time'], 'once each'
    html = get('/activities?cols=')
    assert heads(html) == [] and 'href="/activities/garmin_1"' in html, 'only the names'


@pytest.mark.parametrize('key, col', [('hr', 'averageHeartrate'), ('power', 'averageWatts')])
def test_heart_rate_and_power_sort_with_the_ones_with_none_last(client, key, col):
    with client.application.app_context():
        val = {r[0]: r[1] or 0 for r in database.get_db().execute(f'SELECT id, {col} FROM Activity')}
    down, up = [val[i] for i in _ids(client, f'sort={key}')], [val[i] for i in _ids(client, f'sort={key}-asc')]
    assert down == sorted(down, reverse=True) and up == sorted(v for v in up if v) + [0] * up.count(0)


@pytest.fixture
def powers(client):
    """Activities whose average power says one thing and whose streams say another."""
    with client.application.app_context():
        db = database.get_db()
        for aid, avg, watts, raw in (('501', 190, None, None),                              # Strava's estimate, from activities.csv
                                     ('502', 190, [0, 0, None], '{}'),                      # a meter that never read anything
                                     ('503', 190, [180, 200, 190], '{"device_watts": false}'),     # Strava's API: an estimate in the streams too
                                     ('504', 190, [180, 200, 190], '{"device_watts": true}'),
                                     ('505', None, [180, 200, 190], 'not json')):           # a file with readings and no average
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, averageWatts, rawData) "
                       "VALUES (?, 'Lunch', 1, 'Run', '2026-10-07T08:00:00', 9000, 3000, ?, ?)", [aid, avg, raw])
            streams.save(db, aid, {'time': {'data': [0, 1, 2]}, **({'watts': {'data': watts}} if watts else {})})
        db.commit()
    return client


def test_power_is_measured_power_not_stravas_estimate(powers):
    assert set(_ids(powers, 'power=1&q=Lunch')) == {'504', '505'}
    assert set(_ids(powers, 'power=0&q=Lunch')) == {'501', '502', '503'}


def test_summaries_from_before_the_power_column_are_kept_and_looked_at_once(powers):
    with powers.application.app_context():
        db = database.get_db()
        tracks.fill(db)
        db.execute("UPDATE ActivityTrack SET power = NULL, line = 'kept'")
        db.commit()
        assert tracks.power_missing(db) == len(ACTS) + 5
        assert tracks.fill_power(db) == 0 and tracks.power_missing(db) == 0
        assert {r[0] for r in db.execute('SELECT activityId FROM ActivityTrack WHERE power = 1')} == {'garmin_1', 'imp_zw', '504', '505'}
        assert {r[0] for r in db.execute('SELECT line FROM ActivityTrack')} == {'kept'}
        streams.save(db, '501', {'time': {'data': [0, 1]}, 'watts': {'data': [150, 160]}})      # its file read again, with power this time
        db.commit()
    assert set(_ids(powers, 'power=1&q=Lunch')) == {'501', '504', '505'}


def test_the_list_says_when_some_are_not_looked_at_yet(powers, monkeypatch):
    from routes import dashboard
    monkeypatch.setattr(dashboard, 'POWER_WAIT_S', 0)
    assert 'more activities for measured power' in powers.get('/activities?power=1').get_data(as_text=True)
    assert 'for measured power' not in powers.get('/activities?hr=1').get_data(as_text=True)
