"""A deleted segment doesn't come back with the next import of the Strava export: To review lists it, and the athlete brings back the ones they
want (services/segment_deleted.py). Throwaway DB, synthetic tracks."""
import pytest

from services import segment_choice, segment_deleted as D, segments as S
from tests.test_segment_matching_fixes import add, db, ends, walk      # noqa: F401 (db is a fixture)
from tests.test_segment_no_efforts import client                        # noqa: F401 (a fixture)

LANE = [(-100, 0), (1300, 0)]


def rides(db, n=2):
    for i in range(n):
        add(db, f'ride{i}', walk(LANE, speed=7), 'Ride', f'2026-09-0{i + 1}')


def delete(db, sid):
    """As the segment's page does (routes/segments.delete)."""
    D.note(db, db.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone())
    db.execute('DELETE FROM Segment WHERE id=?', [sid])


def names(db):
    return [s['name'] for s in D.pending(db)]


def test_a_deleted_segment_waits_to_be_asked_about(db):
    rides(db)
    rows = [ends('Lane'), ends('Short lane', x1=500)]
    lane, short = S.import_strava(db, rows)['created']
    delete(db, lane)
    assert D.pending(db) == []                                                       # nothing to ask until an import finds it
    out = S.import_strava(db, rows)
    assert (out['created'], out['existing'], out['deleted']) == ([], 1, 1)
    assert names(db) == ['Lane']
    assert S.import_strava(db, rows)['deleted'] == 1 and names(db) == ['Lane']       # asked once, however many imports


def test_only_the_selected_ones_come_back_and_the_others_are_asked_about_again(db):
    rides(db)
    rows = [ends('Lane'), ends('Short lane', x1=500)]
    for sid in S.import_strava(db, rows)['created']:
        delete(db, sid)
    assert S.import_strava(db, rows)['deleted'] == 2
    lane, short = D.pending(db)
    created = D.answer(db, [lane['id']])
    assert [r[0] for r in db.execute('SELECT name FROM Segment')] == ['Lane'] and len(created) == 1
    S.scan_all_activities(db, created)
    assert db.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0] == 2
    assert D.pending(db) == []
    out = S.import_strava(db, rows)
    assert (out['created'], out['existing'], out['deleted']) == ([], 1, 1) and names(db) == ['Short lane']


def test_it_is_recognised_renamed_in_another_sport_and_with_its_ends_moved(db):
    for i in range(2):
        add(db, f'ride{i}', walk([(-100, 40), (1300, 40)], speed=7), 'Ride', f'2026-09-0{i + 1}')     # 40 m from Strava's ends
    sid, = S.import_strava(db, [ends()])['created']
    db.execute("UPDATE Segment SET name='My lane', sport='foot', private=1 WHERE id=?", [sid])
    delete(db, sid)
    assert S.import_strava(db, [ends()])['deleted'] == 1
    [q] = D.pending(db)
    assert q['name'] == 'My lane' and q['sport'] == 'ride'                            # the sport the activities give it now
    D.answer(db, [q['id']])
    assert db.execute('SELECT name, sport, private FROM Segment').fetchone()[:] == ('My lane', 'ride', 1)


def test_one_ridden_and_run_is_offered_as_it_was_and_not_asked_about_twice(db):
    rides(db, 3)
    add(db, 'run', walk(LANE, speed=3), 'Run')
    S.import_strava(db, [ends()])
    [q] = segment_choice.pending(db)
    sid, = segment_choice.answer(db, [q['id']], 'foot')[1]
    delete(db, sid)
    out = S.import_strava(db, [ends()])
    assert (out['asked'], out['deleted']) == (0, 1)
    assert [s['sport'] for s in D.pending(db)] == ['foot']


def test_a_different_line_between_the_same_ends_is_not_the_deleted_one(db):
    add(db, 'straight', walk(LANE, speed=7))
    sid, = S.import_strava(db, [ends(source='straight')])['created']
    delete(db, sid)
    add(db, 'round', walk([(-100, 0), (200, 0), (300, 200), (700, 200), (800, 0), (1300, 0)], speed=7))
    out = S.import_strava(db, [ends('Round', source='round')])
    assert len(out['created']) == 1 and out['deleted'] == 0


def test_the_same_segment_deleted_twice_is_noted_once(db):
    rides(db)
    for _ in range(2):
        for q in D.pending(db):
            D.answer(db, [q['id']])
        S.import_strava(db, [ends()])
        for r in db.execute('SELECT id FROM Segment').fetchall():
            delete(db, r[0])
        S.import_strava(db, [ends()])
    assert db.execute('SELECT COUNT(*) FROM SegmentDeleted').fetchone()[0] == 1


@pytest.mark.parametrize('how', ['back', 'leave'])
def test_the_page_lists_them_and_makes_nothing_until_the_answer(db, client, how):
    rides(db)
    sid, = S.import_strava(db, [ends('<b>Lane</b>')])['created']
    db.commit()
    assert client.post(f'/segments/{sid}/delete').status_code == 302
    S.import_strava(db, [ends('<b>Lane</b>')])
    db.commit()
    page = client.get('/import/review').get_data(as_text=True)
    assert 'Bring back this deleted segment?' in page and '&lt;b&gt;Lane&lt;/b&gt;' in page and '<b>Lane</b>' not in page
    assert not db.execute('SELECT 1 FROM Segment').fetchone()
    client.post('/import/segments-deleted', data={'answer': 'back'})                  # none selected: still asked
    [q] = D.pending(db)
    client.post('/import/segments-deleted', data={'answer': how, 'segment': q['id']})
    assert db.execute('SELECT COUNT(*) FROM Segment').fetchone()[0] == (1 if how == 'back' else 0)
    assert db.execute("SELECT COUNT(*) FROM Job WHERE kind='segment_scan'").fetchone()[0] == (1 if how == 'back' else 0)
    assert 'id="segments-deleted"' not in client.get('/import/review').get_data(as_text=True)
