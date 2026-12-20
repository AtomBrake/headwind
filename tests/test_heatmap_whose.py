"""The heatmap's Whose filter: the owner's activities by default, one friend's (or another rider's) on their own, or everyone's together, with
whose each track is so the page can colour them. Full app, throwaway DB."""
import json
import re

import pytest

import app as app_module
import config
import database
from services import credentials
from services import streams as stream_store
from tests.page_data import page_data


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def _streams(lat0):
    return json.dumps({'latlng': {'data': [[lat0 + i * 0.0001, -0.12] for i in range(60)]}})


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)       # no MQTT / Garmin / friend background loops
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1), (2, 'Rachel', 0), (3, 'Quiet', 0)")
        db.execute("INSERT INTO Friend (id, name, url, riderId) VALUES (1, 'Rachel', 'http://example.invalid', 2), "
                   "(2, 'Quiet', 'http://example.invalid', 3)")
        for aid, rider, sport, lat0 in (('mine1', 1, 'Ride', 51.5), ('mine2', 1, 'Ride', 51.6), ('run', 1, 'Run', 51.7),
                                        ('f2_a', 2, 'Ride', 52.5), ('f2_b', 2, 'EBikeRide', 52.6)):
            db.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime, rawData) "
                       "VALUES (?, ?, ?, ?, '2026-10-01T08:00:00', 20000, 3600, '{}')", [aid, aid, sport, rider])
            stream_store.save(db, aid, _streams(lat0))
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def _data(client, **args):
    d = client.get('/heatmap/data', query_string=args).get_json()
    assert d['count'] == len(d['tracks']) == len(d['riders'])
    for k in ('worlds', 'ids', 'names', 'dates', 'sports', 'distances'):      # what a click on a track shows, in the tracks' order
        assert len(d[k]) == d['count'], k
    return d


def test_mine_by_default_one_friend_or_everyone(client):
    assert _data(client)['riders'] == [1, 1, 1]                          # the owner's activities only, not the friend's
    assert _data(client, who='2')['riders'] == [2, 2]
    assert sorted(_data(client, who='all')['riders']) == [1, 1, 1, 2, 2]
    assert _data(client, who='all', sport='ebike')['riders'] == [2]      # the other filters still apply
    assert _data(client, who='3')['count'] == 0
    hd = _data(client, who='all', hd='1')
    assert sorted(hd['riders']) == [1, 1, 1, 2, 2]                       # the HD export's tracks are tagged too


def test_every_sport_with_a_track_is_on_the_heatmap(client):
    """Not only rides: a run is drawn, the Sport list offers it, and picking it shows it alone."""
    d = _data(client)
    assert sorted(d['ids']) == ['mine1', 'mine2', 'run']
    assert _data(client, sport='Run')['ids'] == ['run']
    assert sorted(_data(client, sport='Ride')['ids']) == ['mine1', 'mine2']
    html = client.get('/heatmap').get_data(as_text=True)
    assert '<option value="Run">' in html and '<option value="Ride">' in html


def test_the_page_offers_the_owner_and_friends_with_rides(client):
    html = client.get('/heatmap').get_data(as_text=True)
    assert 'id="whoFilter"' in html
    friends = re.search(r'<optgroup label="Friends">(.*?)</optgroup>', html).group(1)
    assert 'Rachel' in friends and 'Quiet' not in friends              # a friend with nothing to draw isn't offered
    people = page_data(html, 'heatmapData')['people']
    assert [p['name'] for p in people] == ['Tom', 'Rachel']
    # each keeps one colour wherever they're drawn (whose.colours): Quiet, with nothing to draw yet, has the first after the owner's
    assert [p['colour'] for p in people] == ['--accent', '--c-green']


def test_no_picker_without_anyone_else(client):
    with client.application.app_context():
        db = database.get_db()
        db.execute("DELETE FROM Activity WHERE riderId = 2")
        db.commit()
    assert 'id="whoFilter"' not in client.get('/heatmap').get_data(as_text=True)


def test_each_track_says_which_activity_it_is(client):
    """A click on the heatmap lists the activities under it and opens their pages, from these arrays beside the tracks."""
    with client.application.app_context():
        db = database.get_db()
        db.execute("UPDATE Activity SET name = NULL, startDateLocal = '2026-10-02T07:30:00', distance = 12345.6 WHERE id = 'f2_b'")
        db.commit()
    for hd in ('', '1'):
        d = _data(client, who='all', hd=hd)
        by_id = {aid: i for i, aid in enumerate(d['ids'])}
        assert set(by_id) == {'mine1', 'mine2', 'run', 'f2_a', 'f2_b'}
        for aid, i in by_id.items():
            assert d['tracks'][i][0][0] == pytest.approx({'mine1': 51.5, 'mine2': 51.6, 'run': 51.7, 'f2_a': 52.5, 'f2_b': 52.6}[aid], abs=1e-3)
            assert d['riders'][i] == (2 if aid.startswith('f2') else 1)
        i = by_id['f2_b']
        assert d['names'][i] == d['sports'][i] == 'E-bike ride'                # no name: the sport, as people read it
        assert d['dates'][i] == '2026-10-02T07:30:00' and d['distances'][i] == 12346
        i = by_id['mine1']
        assert (d['names'][i], d['sports'][i], d['distances'][i]) == ('mine1', 'Ride', 20000)
    assert client.get('/activities/f2_b').status_code == 200                   # a friend's activity opens on its own page
