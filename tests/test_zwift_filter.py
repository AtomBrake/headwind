"""The activity lists' Zwift world filter (More filters, world=<slug>): the virtual rides and runs in one of Zwift's worlds, by the track's stored
box, as services/zwift.world_of and so the activity's page has it. Full app, throwaway DB."""
import json
import re

import pytest

import app as app_module
import config
import database
from services import activity_filters, credentials, sports, zwift
from services import streams as stream_store


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


ACTS = (   # id, rider, sport, day, km, watts, where it starts (None: no track)
    ('w_ride', 1, 'VirtualRide', '2026-10-01', 40, 200, (-11.70, 166.95)),
    ('w_run', 1, 'VirtualRun', '2026-10-02', 8, None, (-11.70, 166.95)),
    ('w_old', 1, 'Virtual Ride', '2026-10-03', 25, None, (-11.70, 166.95)),      # Strava's spelling
    ('z_london', 1, 'VirtualRide', '2026-10-04', 30, 210, (51.49, -0.12)),
    ('real_london', 1, 'Ride', '2026-10-05', 50, 190, (51.49, -0.12)),           # inside Zwift's London too, but ridden for real
    ('nowhere', 1, 'VirtualRide', '2026-10-06', 20, 180, (10.0, 10.0)),          # another platform's made-up place
    ('turbo', 1, 'VirtualRide', '2026-10-07', 15, 170, None),
    ('sam_paris', 2, 'VirtualRide', '2026-10-08', 35, 220, (48.86, 2.30)),
)


def _streams(at, watts=170):
    track = {'latlng': {'data': [[at[0] + i * 0.0002, at[1] + i * 0.0002] for i in range(60)]}} if at else {}
    return json.dumps({**track, **({'watts': {'data': [watts] * 60}} if watts else {})})


def _add(db, aid, rider, sport, day, km, watts, at):
    db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal, distance, movingTime, averageWatts, rawData, startLat, startLng) "
               "VALUES (?, ?, ?, ?, ?, ?, 3600, ?, '{}', ?, ?)", [aid, aid, rider, sport, f'{day}T08:00:00', km * 1000, watts, *(at or (None, None))])
    stream_store.save(db, aid, _streams(at, watts))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alice', 1), (2, 'Sam', 0)")
        db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'http://sam.invalid', 2)")
        for a in ACTS:
            _add(db, *a)
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _get(client, query='', page='/activities'):
    return client.get(f'{page}?{query}').get_data(as_text=True)


def _ids(html):
    return re.findall(r'<a href="/activities/(\w+)">', html)


def _choices(html):
    menu = re.search(r'<select name="world".*?</select>', html, re.S)
    return re.findall(r'<option value="([\w-]+)"', menu.group(0)) if menu else None


@pytest.mark.parametrize('query, ids', [
    ('world=watopia', ['w_old', 'w_run', 'w_ride']),                    # rides and runs, newest first
    ('world=london', ['z_london']),                                     # not the real ride in London
    ('world=watopia&power=1', ['w_ride']),
    ('world=watopia&place=outdoor', []),
    ('world=watopia&q=run', ['w_run']),
    ('world=watopia&from=2026-10-02&to=2026-10-02', ['w_run']),
    ('world=watopia&sort=distance', ['w_ride', 'w_old', 'w_run']),
    ('world=watopia&group=run', ['w_run']),
])
def test_the_list_in_a_world(client, query, ids):
    assert _ids(_get(client, query)) == ids


def test_only_the_worlds_been_in_are_offered(client):
    assert _choices(_get(client)) == ['london', 'watopia']
    assert _choices(_get(client, page='/dashboard')) == ['london', 'watopia']
    assert _choices(_get(client, 'rider=2')) == ['paris']                # each athlete's own


def test_the_choice_is_hidden_when_there_are_none(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute(f"DELETE FROM Activity WHERE {sports.virtual_sql()} AND id NOT IN ('nowhere', 'turbo')")
        db.commit()
    html = _get(client)
    assert 'id="f-place"' in html and _choices(html) is None             # a real ride in London, a virtual one in no world and one with no track


@pytest.mark.parametrize('world', ['atlantis', 'paris', 'WATOPIA', "x' OR 1=1 --", ''])
def test_a_world_not_offered_is_no_filter(client, world):
    r = client.get('/activities', query_string={'world': world})
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and 'act-table' in html and 'More filters</summary>' in html


def test_links_count_clear_and_totals(client):
    html = _get(client, 'world=watopia&power=1&sort=climb')
    assert 'More filters · 2 on' in html and '<option value="watopia" selected>Watopia</option>' in html
    assert re.search(r'href="/activities\?group=ride&amp;power=1&amp;world=watopia&amp;sort=climb"', html)      # the "Only rides" shortcut
    clear = re.search(r'href="([^"]*)" class="btn btn-secondary btn-sm">&times; Clear', html).group(1)
    assert 'world' not in clear
    dash = _get(client, 'world=watopia', '/dashboard')
    assert set(_ids(dash)) == {'w_ride', 'w_run', 'w_old'}
    assert re.search(r'>3h 0m</div>\s*<div class="m-label">Total Time', dash)


def test_paging_keeps_the_world(client, monkeypatch):
    monkeypatch.setattr(activity_filters, 'PAGE', 2)
    html = _get(client, 'world=watopia&sort=oldest')
    assert '3 results · page 1 of 2' in html and _ids(html) == ['w_ride', 'w_run']
    nxt = re.search(r'href="([^"]+)">Next ›', html).group(1).replace('&amp;', '&')
    assert 'world=watopia' in nxt and 'sort=oldest' in nxt and 'page=2' in nxt
    assert _ids(client.get(nxt).get_data(as_text=True)) == ['w_old']


def test_a_ride_that_has_just_arrived_counts(client):
    _get(client)                                                         # the tracks so far are summarised
    with client.application.app_context():
        db = database.get_db()
        _add(db, 'new_york', 1, 'VirtualRide', '2026-10-09', 20, 200, (40.70, -73.98))
        db.commit()
    html = _get(client, 'world=new-york')
    assert _ids(html) == ['new_york'] and _choices(html) == ['london', 'new-york', 'watopia']


def test_the_filter_agrees_with_the_activity_page(client):
    listed = {slug: set(_ids(_get(client, f'world={slug}'))) for slug in _choices(_get(client))}
    for aid, rider, *_ in ACTS:
        if rider == 1:
            page = re.search(r'/heatmap/zwift/([\w-]+)\.png', _get(client, page=f'/activities/{aid}'))
            assert {s for s, ids in listed.items() if aid in ids} == ({page.group(1)} if page else set()), aid


def test_the_sql_is_world_of_at_every_edge(client, monkeypatch):
    """Tracks filling each world's box with its slack exactly, and a little past each side; and the first of two worlds that both hold one."""
    first = dict(zwift.WORLDS[0], slug='first', box=(9.0, 12.0, 9.0, 12.0))
    second = dict(zwift.WORLDS[0], slug='second', box=(8.0, 13.0, 8.0, 13.0))
    monkeypatch.setattr(zwift, 'WORLDS', [*zwift.WORLDS, first, second])
    s = zwift.SLACK
    boxes = [(10, 11, 10, 11), (8.5, 11, 10, 11), (None, None, None, None)]
    for w in zwift.WORLDS:
        a, b, c, d = w['box']
        full = (a - s, b + s, c - s, d + s)
        boxes += [full] + [tuple(v + (e if i == k else 0) for i, v in enumerate(full)) for k, e in enumerate((-1e-6, 1e-6, -1e-6, 1e-6))]
    with client.application.app_context():
        db = database.get_db()
        for box in boxes:
            got = db.execute(f'SELECT {activity_filters.world_case()} FROM (SELECT ? AS minLat, ? AS maxLat, ? AS minLng, ? AS maxLng) t', box).fetchone()[0]
            want = zwift.world_of(*box)
            assert got == (want['slug'] if want else None), box
    assert zwift.world_of(*boxes[0])['slug'] == 'first' and zwift.world_of(*boxes[1])['slug'] == 'second'
