"""Strava segments done on foot and by bike (services/segment_choice.py): with the activity a row was made on not here, and rides and runs
along it, the import doesn't pick a family; the athlete chooses a ride segment, a foot one, both or neither on the Import page.
Throwaway DB, synthetic tracks."""
import json

import pytest

import database
from services import jobs, segment_choice
from services import segments as S
from tests.test_segment_matching_fixes import add, at, db, ends, walk     # noqa: F401  (db: fixture)

LANE = [(-100, 0), (1100, 0)]


def ridden_and_run(db):
    for i in range(3):
        add(db, f'ride{i}', walk(LANE, speed=7), 'Ride', f'2026-09-0{i + 1}')
    for i in range(2):
        add(db, f'run{i}', walk([(-100, 1), (1100, 1)], speed=3), 'Run', f'2026-08-0{i + 1}')


def efforts(db):
    return {(r[0], r[1]) for r in db.execute('SELECT e.activityId, s.sport FROM SegmentEffort e JOIN Segment s ON s.id = e.segmentId')}


def test_a_row_ridden_and_run_waits_for_the_choice(db):
    ridden_and_run(db)
    out = S.import_strava(db, [ends()])
    assert out['created'] == [] and out['asked'] == 1 and out['existing'] == 0
    assert not db.execute('SELECT 1 FROM Segment').fetchone()
    [q] = segment_choice.pending(db)
    assert q['name'] == 'Lane' and list(q['options']) == ['ride', 'foot']                      # the commonest first
    assert q['done'] == ['ridden 3 times', 'on foot twice']
    assert q['options']['ride']['activityId'].startswith('ride') and q['options']['foot']['activityId'].startswith('run')
    assert all(990 < o['distanceM'] < 1010 for o in q['options'].values())
    assert S.import_strava(db, [ends()])['asked'] == 1                                          # asked again, not twice
    assert segment_choice.count(db) == 1


def test_choosing_both_makes_two_segments_each_matched_only_by_its_own_family(db):
    ridden_and_run(db)
    S.import_strava(db, [ends()])
    [q] = segment_choice.pending(db)
    n, created = segment_choice.answer(db, [q['id']], 'all')
    assert n == 1 and len(created) == 2
    assert {r[0] for r in db.execute('SELECT sport FROM Segment')} == {'ride', 'foot'}
    S.scan_all_activities(db, segment_ids=created)
    assert efforts(db) == {*{(f'ride{i}', 'ride') for i in range(3)}, *{(f'run{i}', 'foot') for i in range(2)}}
    assert segment_choice.pending(db) == []
    assert S.import_strava(db, [ends()]) == {'created': [], 'existing': 1, 'unridden': 0, 'invalid': 0, 'asked': 0, 'deleted': 0}


def test_one_family_or_neither_and_neither_is_asked_again(db):
    ridden_and_run(db)
    S.import_strava(db, [ends('Lane'), ends('Same lane')])
    lane, same = segment_choice.pending(db)
    assert segment_choice.answer(db, [lane['id']], 'foot') == (1, [db.execute('SELECT id FROM Segment').fetchone()[0]])
    assert db.execute('SELECT sport, sourceActivityId FROM Segment').fetchone()[:] == ('foot', lane['options']['foot']['activityId'])
    assert segment_choice.answer(db, [same['id']], 'none') == (1, [])
    assert segment_choice.answer(db, [same['id']], 'ride') == (0, [])                          # answered already
    out = S.import_strava(db, [ends('Lane'), ends('Same lane')])
    assert out['existing'] == 2 and out['asked'] == 0 and db.execute('SELECT COUNT(*) FROM Segment').fetchone()[0] == 1


def test_the_commonest_for_all_is_what_an_import_used_to_pick(db):
    ridden_and_run(db)
    S.import_strava(db, [ends()])
    n, created = segment_choice.answer(db, [q['id'] for q in segment_choice.pending(db)], 'most')
    assert n == 1 and db.execute('SELECT sport FROM Segment WHERE id=?', created).fetchone()[0] == 'ride'


def test_another_familys_activity_that_doesnt_follow_the_line_isnt_a_choice(db):
    ridden_and_run(db)
    add(db, 'walk', walk([(-100, 0), (100, 0), (300, 400), (700, 400), (900, 0), (1100, 0)], speed=1.5), 'Walk', '2026-10-01')  # out of the way
    add(db, 'ski', walk([(-100, 0), (100, 0), (100, 2000), (900, 2000), (900, 0), (1100, 0)], speed=12), 'AlpineSki', '2026-07-01')
    S.import_strava(db, [ends()])
    [q] = segment_choice.pending(db)
    assert set(q['options']) == {'ride', 'foot'} and q['options']['foot']['n'] == 3                # no snow; the walk counted, the runs' line
    assert all(abs(o['distanceM'] - 1000) < 10 for o in q['options'].values())
    db.execute('DELETE FROM SegmentChoice')
    db.execute("DELETE FROM Activity WHERE id LIKE 'run%'")
    out = S.import_strava(db, [ends()])
    assert out['asked'] == 0 and len(out['created']) == 1                                         # only the walk's detour: a ride segment
    assert db.execute('SELECT sport FROM Segment').fetchone()[0] == 'ride'


def test_a_family_already_here_is_not_asked_about(db):
    ridden_and_run(db)
    poly = [at(x, 0) for x in range(0, 1001, 50)]
    db.execute("INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, polyline, sport) VALUES ('Mine', ?, ?, ?, ?, 1000, ?, 'foot')",
               [*at(0, 0), *at(1000, 0), json.dumps(poly)])
    out = S.import_strava(db, [ends()])
    assert out['existing'] == 1 and out['asked'] == 0 and segment_choice.pending(db) == []


def test_the_question_goes_when_the_activity_it_was_made_on_comes(db):
    ridden_and_run(db)
    S.import_strava(db, [ends(source='made-on')])
    assert segment_choice.count(db) == 1
    add(db, 'made-on', walk(LANE, speed=3), 'Run', '2026-07-01')
    out = S.import_strava(db, [ends(source='made-on')])
    assert len(out['created']) == 1 and out['asked'] == 0 and segment_choice.count(db) == 0
    assert db.execute('SELECT sport FROM Segment').fetchone()[0] == 'foot'


# ── The Import page ────────────────────────────────────────────────

class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    import app as app_module
    import config
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'app.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    a = app_module.create_app()
    with a.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
    return a


def _client(app):
    from services import credentials
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


def test_the_import_page_asks_and_the_answer_makes_and_matches_them(app):
    with app.app_context():
        d = database.get_db()
        ridden_and_run(d)
        S.import_strava(d, [ends()])
        d.commit()
        [q] = segment_choice.pending(d)
    c = _client(app)
    page = c.get('/import/review').get_data(as_text=True)
    assert 'id="segment-choice"' in page and '1 Strava segment done on foot and by bike' in page
    assert 'ridden 3 times' in page and 'On-foot segment' in page and 'id="segChoiceData"' in page and 'leaflet.js' in page
    assert c.post('/import/segment-choice/1/sideways').status_code == 400
    r = c.post(f"/import/segment-choice/{q['id']}/all")
    assert r.status_code == 302 and r.headers['Location'].endswith('/import/review#segment-choice')
    assert jobs.run_queued(app) == 1                                                            # matched by the worker
    with app.app_context():
        assert efforts(database.get_db()) == {*{(f'ride{i}', 'ride') for i in range(3)}, *{(f'run{i}', 'foot') for i in range(2)}}
    page = c.get('/import/review').get_data(as_text=True)
    assert 'id="segment-choice"' not in page and 'leaflet.js' not in page
