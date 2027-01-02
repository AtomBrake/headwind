"""A segment with no efforts: its page says which activities go along it the other way or in another sport (services/segment_no_efforts.py), and
a Strava segment whose ends lie off the track here still matches the activity it was made from (services/segments._ends_on_line).
Throwaway DB, synthetic tracks."""
import json

import pytest

import app as app_module
import config
from services import credentials, segment_no_efforts as N, segments as S
from tests.test_segment_matching_fixes import add, at, climbing, db, ends, north_of, walk      # noqa: F401 (db is a fixture)

UP, DOWN = [(-100, 0), (700, 0)], [(700, 0), (-100, 0)]


@pytest.fixture
def client(db, tmp_path, monkeypatch):
    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))           # the same database as db's
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr('services.mqtt.push_update', lambda *a, **k: None)
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def lane(db, sport='foot', sid=5, friend=None):
    """A 600 m segment up a lane, with its efforts looked for."""
    db.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, distanceM, polyline, sport, friendId) VALUES (?, 'Lane', ?, ?, ?, ?, 600, ?, ?, ?)",
               [sid, *at(0, 0), *at(600, 0), json.dumps([at(x, 0) for x in range(0, 601, 20)]), sport, friend])
    db.commit()
    S.scan_all_activities(db, [sid])
    return db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()


def test_runs_down_a_segment_up_a_hill_are_named_as_the_reason(db):
    for i in range(3):
        add(db, f'run{i}', climbing(walk(DOWN, speed=3), -20), 'Run', f'2026-09-0{i + 1}')
    for i in range(2):
        add(db, f'ride{i}', walk(UP, speed=6), day=f'2026-08-0{i + 1}')
    add(db, 'beside', walk([(700, 300), (-100, 300)], speed=3), 'Run')                # near, but not along it
    seg = lane(db)
    assert db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0] == 0
    found = N.along(db, seg)
    assert found == {'other_way': ['run2', 'run1', 'run0'], 'other_sports': {'ride': 2}, 'capped': False}
    assert N.reason(db, seg) == {'rule': 'An effort goes from the start to the finish, in the sport of the segment (On foot).',
                                 'other_way': '3 activities on foot went along it from the finish to the start.', 'reverse_id': None,
                                 'other_sports': [('ride', '2 rides went along it from the start to the finish.')]}


def test_only_the_newest_lines_are_looked_at(db, monkeypatch):
    for i in range(3):
        add(db, f'run{i}', walk(DOWN, speed=3), 'Run', f'2026-09-0{i + 1}')
    monkeypatch.setattr(N, 'MAX_LINES', 2)
    assert N.reason(db, lane(db))['other_way'].startswith('At least 2 activities on foot went')


def test_the_segment_the_other_way_is_made_once_and_matches_the_runs(db):
    for i in range(3):
        add(db, f'run{i}', climbing(walk(DOWN, speed=3), 20 + i), 'Run', f'2026-09-0{i + 1}')
    seg = lane(db)
    new = N.make_reverse(db, seg)
    S.scan_all_activities(db, [new])
    back = db.execute('SELECT * FROM Segment WHERE id=?', [new]).fetchone()
    assert back['name'] == 'Lane (other direction)' and back['sport'] == 'foot'
    assert (back['startLat'], back['startLng']) == (seg['endLat'], seg['endLng'])
    assert 14 < back['elevationGainM'] < 16                                          # 20 m over 800 m, cut to 600 m
    assert {r[0] for r in db.execute('SELECT activityId FROM SegmentEffort WHERE segmentId=?', [new])} == {'run0', 'run1', 'run2'}
    assert N.make_reverse(db, seg) == new and N.reason(db, seg)['reverse_id'] == new


def test_no_segment_is_made_the_other_way_when_nothing_goes_that_way(db):
    add(db, 'ride', walk(UP, speed=6))
    assert N.make_reverse(db, lane(db)) is None


def test_no_activity_along_it_gives_no_reason(db):
    add(db, 'beside', walk([(700, 300), (-100, 300)], speed=3), 'Run')
    seg = lane(db)
    assert N.reason(db, seg) is None and N.for_phone(db, seg) is None


def test_the_page_says_why_and_offers_both_ways_out(db, client):
    add(db, 'run', walk(DOWN, speed=3), 'Run')
    add(db, 'ride', walk(UP, speed=6))
    lane(db)
    page = client.get('/segments/5').get_data(as_text=True)
    assert '1 activity on foot went along it from the finish to the start.' in page
    assert '1 ride went along it from the start to the finish.' in page
    assert 'Change the sport to Ride' in page
    r = client.post('/segments/5/reverse')
    new = db.execute("SELECT id FROM Segment WHERE name='Lane (other direction)'").fetchone()[0]
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/segments/{new}')
    client.post('/segments/5/reverse')                                               # again: the same one
    assert db.execute('SELECT COUNT(*) FROM Segment').fetchone()[0] == 2
    assert 'Open the segment in the other direction' in client.get('/segments/5').get_data(as_text=True)


def test_a_segment_of_a_friend_offers_no_change(db, client):
    add(db, 'run', walk(DOWN, speed=3), 'Run')
    db.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'http://friend.invalid', 'x')")
    lane(db, friend=1)
    page = client.get('/segments/5').get_data(as_text=True)
    assert 'from the finish to the start' in page and 'Make a segment in the other direction' not in page
    assert client.post('/segments/5/reverse').status_code == 400
    assert client.post('/segments/99/reverse').status_code == 400


def phone_page(db, client, sid=5, query=''):
    from services import device_auth
    with client.application.app_context():
        token = device_auth.create('Phone')[0]
    r = client.get(f'/api/v1/segments/{sid}{query}', headers={'Authorization': f'Bearer {token}'})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def test_the_phone_gets_the_reason_in_the_words_of_the_page(db, client):
    add(db, 'run', walk(DOWN, speed=3), 'Run')
    add(db, 'ride', walk(UP, speed=6))
    lane(db)
    why = phone_page(db, client)['no_efforts']
    page = client.get('/segments/5').get_data(as_text=True)
    assert len(why['reasons']) == 2 and all(text in page for text in [why['rule'], *why['reasons']])
    assert why['reverse_id'] is None
    assert why['on_web'] == 'On the web page of this segment, you can make a segment in the other direction or change the sport of the segment.'
    client.post('/segments/5/reverse')
    new = db.execute("SELECT id FROM Segment WHERE name='Lane (other direction)'").fetchone()[0]
    db.execute('DELETE FROM Job')                                                    # the match of the new one is done
    S.scan_all_activities(db, [new])
    why = phone_page(db, client)['no_efforts']
    assert why['reverse_id'] == new and why['on_web'] == 'On the web page of this segment, you can change the sport of the segment.'
    back = phone_page(db, client, new)
    assert len(back['efforts']) == 1 and back['no_efforts'] is None


def test_the_phone_gets_no_reason_while_headwind_looks_for_efforts_or_with_a_filter(db, client):
    from routes.segments import queue_scan
    add(db, 'down', walk(DOWN, speed=6))
    lane(db, sport='ride')
    assert phone_page(db, client)['no_efforts']['reasons'] == ['1 ride went along it from the finish to the start.']
    assert phone_page(db, client, query='?only=bike')['no_efforts'] is None
    queue_scan(db, [5])
    page = phone_page(db, client)
    assert page['matching'] is True and page['no_efforts'] is None


def test_the_phone_gets_no_advice_for_a_segment_of_a_friend(db, client):
    add(db, 'run', walk(DOWN, speed=3), 'Run')
    db.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'http://friend.invalid', 'x')")
    lane(db, friend=1)
    why = phone_page(db, client)['no_efforts']
    assert why['reasons'] and why['on_web'] is None


# ── The ends of a Strava segment ─────────────────────────────────

@pytest.mark.parametrize('off', [0, 25, 35, 45])
@pytest.mark.parametrize('source', ['run0', 'not-here'])
def test_a_short_strava_segment_matches_the_runs_it_was_made_from(db, off, source):
    for i in range(3):
        add(db, f'run{i}', walk([(-100, off + i), (300, off + i)], speed=3), 'Run', f'2026-09-0{i + 1}')
    row = [ends(source=source, x1=150)]                                              # under CLOSE_MIN_LEN_M: only an exact effort counts
    sid, = S.import_strava(db, row)['created']
    S.scan_all_activities(db, [sid])
    assert {r[0] for r in db.execute('SELECT activityId FROM SegmentEffort')} == {'run0', 'run1', 'run2'}
    seg = db.execute('SELECT * FROM Segment').fetchone()
    assert abs(north_of((seg['startLat'], seg['startLng'])) - off) <= S.ON_LINE_M + 2
    db.commit()
    assert S.import_strava(db, row)['existing'] == 1                                 # imported again: still the same one
