"""A segment deleted here stays deleted when a friend's sync sends it, and Deleted segments restores it (services/segment_deleted.py). Linked
throwaway instances, the feed between them in memory, synthetic tracks."""
import pytest

from services import segment_deleted as D, segment_sources
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)
from tests.test_segment_race import add_ride, add_segment, at, fid, in_app, line_shape, on, rows, start, sync, trio, up     # noqa: F401  (fixtures)
from tests.test_segment_sources import label, only_id, segs, sources


def delete(app, sid):
    """As the segment's page does (routes/segments.delete)."""
    def go(d):
        D.note(d, d.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone())
        for t, c in (('SegmentSource', 'segmentId'), ('SegmentEffort', 'segmentId'), ('Segment', 'id')):
            d.execute(f'DELETE FROM {t} WHERE {c}=?', [sid])
    on(app, go)


def listed(app):
    return [(s['name'], s['who']) for s in on(app, D.listed)]


def restore(app, name):
    return on(app, lambda d: D.bring_back(d, next(s['id'] for s in D.listed(d) if s['name'] == name)))


def update(app, sql, *args):
    on(app, lambda d: d.execute(sql, args))


@pytest.fixture
def gone(trio):
    """Tom has deleted the hill that Alex sends."""
    tom, alex = trio['Tom'], trio['Alex']
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    sync(tom, 'Alex')
    delete(tom, only_id(tom))
    return tom, alex, trio['Sam']


@pytest.mark.parametrize('family', ['ride', 'foot', 'snow'])
def test_it_stays_deleted_and_is_not_fetched_again(trio, family, monkeypatch):
    tom, alex = trio['Tom'], trio['Alex']
    on(alex, lambda d: add_segment(d, 'Alex hill', family))
    sync(tom, 'Alex')
    assert segs(tom) == [('Alex hill', 1)]
    delete(tom, only_id(tom))
    asked = []
    store = segment_sources.store
    monkeypatch.setattr(segment_sources, 'store', lambda d, f, o: asked.append(o['name']) or store(d, f, o))
    for _ in range(2):
        assert sync(tom, 'Alex') == (0, None)
    assert segs(tom) == [] and asked == [] and listed(tom) == [('Alex hill', 'From Alex')]


def test_restore_brings_it_back_with_its_friend_and_efforts(gone):
    tom, alex, _ = gone
    on(tom, lambda d: add_ride(d, 't1', '2026-10-05', up(6)))
    sid = restore(tom, 'Alex hill')
    assert segs(tom) == [('Alex hill', fid(tom, 'Alex'))] and label(tom, sid) == 'From Alex' and listed(tom) == []
    from services import segments
    on(tom, lambda d: segments.scan_all_activities(d, [sid]))
    assert rows(tom, 'SELECT activityId FROM SegmentEffort') == [('t1',)]
    update(alex, "UPDATE Segment SET name='Renamed'")
    sync(tom, 'Alex')
    assert rows(tom, 'SELECT id, name FROM Segment') == [(sid, 'Renamed')]            # it follows Alex again


def test_renamed_or_moved_a_little_it_stays_deleted_and_moved_away_it_comes(gone):
    tom, alex, _ = gone
    update(alex, "UPDATE Segment SET name='Renamed', endLat=?", at(0, 1410)[0])
    sync(tom, 'Alex')
    assert segs(tom) == [] and listed(tom) == [('Alex hill', 'From Alex')]
    assert restore(tom, 'Alex hill') and segs(tom) == [('Renamed', 1)]                # as Alex has it now
    delete(tom, only_id(tom))
    on(alex, lambda d: (d.execute('DELETE FROM Segment'), add_segment(d, 'Elsewhere', x=500),
                        d.execute('UPDATE Segment SET id=1')))                         # the same id there, another place
    sync(tom, 'Alex')
    assert segs(tom) == [('Elsewhere', 1)] and listed(tom) == []


def test_another_friend_with_the_same_one_does_not_bring_it_back(gone):
    tom, alex, sam = gone
    on(sam, lambda d: add_segment(d, 'Sam hill'))
    on(sam, lambda d: add_segment(d, 'Sam track', bulge=35))                          # the same ends, another line: not the deleted one
    sync(tom, 'Sam')
    assert segs(tom) == [('Sam track', fid(tom, 'Sam'))] and listed(tom) == [('Alex hill', 'From Alex and Sam')]
    restore(tom, 'Alex hill')
    assert sorted(sources(tom)) == [('Alex', 'Alex hill'), ('Sam', 'Alex hill'), ('Sam', 'Sam track')]


def test_one_of_ours_comes_back_as_ours(trio):
    tom, alex = trio['Tom'], trio['Alex']
    hill = on(tom, lambda d: add_segment(d, 'Our hill'))
    update(tom, "UPDATE Segment SET private=1, sourceActivityId='t1'")
    before = rows(tom, 'SELECT name, distanceM, elevationGainM, polyline, sport, private, sourceActivityId, friendId FROM Segment')
    delete(tom, hill)
    on(alex, lambda d: add_segment(d, 'Alex hill'))
    sync(tom, 'Alex')
    assert segs(tom) == [] and listed(tom) == [('Our hill', 'Yours and Alex’s')]
    sid = restore(tom, 'Our hill')
    assert rows(tom, 'SELECT name, distanceM, elevationGainM, polyline, sport, private, sourceActivityId, friendId FROM Segment') == before
    assert label(tom, sid) == 'Yours and Alex’s'


def test_a_friend_who_takes_it_back_leaves_nothing_to_restore_and_it_stays_deleted_after(gone):
    tom, alex, _ = gone
    update(alex, 'UPDATE Segment SET private=1')
    sync(tom, 'Alex')
    assert listed(tom) == [] and rows(tom, 'SELECT COUNT(*) FROM SegmentDeletedSource') == [(0,)]
    update(alex, 'UPDATE Segment SET private=0')
    sync(tom, 'Alex')
    assert segs(tom) == [] and listed(tom) == [('Alex hill', 'From Alex')]
    on(tom, lambda d: segment_sources.forget_friend(d, 1))
    assert listed(tom) == [] and rows(tom, 'SELECT COUNT(*) FROM SegmentDeletedSource') == [(0,)]


def test_one_drawn_again_is_the_friends_too(gone):
    tom, _, _ = gone
    on(tom, lambda d: add_segment(d, 'Drawn again'))
    assert listed(tom) == []
    sync(tom, 'Alex')
    assert segs(tom) == [('Drawn again', None)] and sources(tom) == [('Alex', 'Drawn again')]
    delete(tom, only_id(tom))
    sync(tom, 'Alex')
    assert segs(tom) == [] and listed(tom) == [('Drawn again', 'Yours and Alex’s')]   # noted once


def test_one_merged_by_hand_stays_deleted_with_its_other_line(trio):
    tom, alex = trio['Tom'], trio['Alex']
    hill = on(tom, lambda d: add_segment(d, 'Our hill'))
    on(alex, lambda d: add_segment(d, 'Alex track', bulge=35))
    sync(tom, 'Alex')
    track = rows(tom, "SELECT id FROM Segment WHERE name='Alex track'")[0][0]
    update(tom, 'UPDATE SegmentSource SET segmentId=?', hill)
    update(tom, 'DELETE FROM Segment WHERE id=?', track)
    delete(tom, hill)
    update(alex, "UPDATE Segment SET name='Renamed'")                                 # so it is fetched
    sync(tom, 'Alex')
    assert segs(tom) == [] and listed(tom) == [('Our hill', 'Yours and Alex’s')]


def test_a_race_has_it_for_the_race_only_until_it_is_restored(gone):
    tom, alex, _ = gone
    start(alex, [only_id(alex)])
    for _ in range(2):
        sync(tom, 'Alex')
        update(tom, 'UPDATE SegmentDeletedSource SET version=NULL')                   # fetched again
    assert rows(tom, 'SELECT name, challengeOnly FROM Segment') == [('Alex hill', 1)]
    raced = only_id(tom)
    assert listed(tom) == [('Alex hill', 'From Alex')]
    assert restore(tom, 'Alex hill') == raced
    assert rows(tom, 'SELECT name, challengeOnly, friendId FROM Segment') == [('Alex hill', 0, 1)]


def test_the_pages_delete_list_and_restore(client):
    hill = in_app(client, add_segment)
    assert 'Deleted segments' not in client.get('/segments').get_data(as_text=True)
    assert 'No deleted segments' in client.get('/segments/deleted').get_data(as_text=True)
    page = client.post(f'/segments/{hill}/delete', follow_redirects=True).get_data(as_text=True)
    assert 'Hill is deleted.' in page and 'href="/segments/deleted"' in page
    page = client.get('/segments/deleted').get_data(as_text=True)
    did = in_app(client, lambda d: d.execute('SELECT id FROM SegmentDeleted').fetchone()[0])
    assert 'Hill' in page and f'action="/segments/deleted/{did}/restore"' in page
    r = client.post(f'/segments/deleted/{did}/restore')
    assert r.status_code == 302 and client.get(r.headers['Location']).status_code == 200
    assert in_app(client, lambda d: d.execute("SELECT COUNT(*) FROM Job WHERE kind='segment_scan'").fetchone()[0]) == 1
    assert client.post(f'/segments/deleted/{did}/restore').status_code == 404
