"""The Segments page's map (routes/segments.py lines, templates/segments.html, static/js/segments.js): each segment of the family drawn from
/segments/lines, the table under it filtered by name, by whose each segment is (Mine, and each friend's) and by the map's view. The page tags each
row with whose it is; the browser does the filtering. The whole app, signed in, rider Tom."""
import re

from services import segment_sources
from tests.test_goals import client      # noqa: F401  (fixture: the whole app, signed in, rider Tom)
from tests.test_segment_race import add_ride, add_segment, in_app, up


def friend(client, fid, name):
    in_app(client, lambda d: d.execute('INSERT INTO Friend (id, name, url) VALUES (?, ?, ?)', [fid, name, f'https://{name.lower()}.example']))


def source(client, fid, sid, their_id):
    """Friend fid sends segment sid too, as their segment their_id."""
    def add(d):
        segment_sources.ensure_schema(d)
        s = d.execute('SELECT * FROM Segment WHERE id=?', [sid]).fetchone()
        d.execute('INSERT INTO SegmentSource (friendId, sourceSegId, segmentId, name, startLat, startLng, endLat, endLng, family) '
                  'VALUES (?,?,?,?,?,?,?,?,?)', [fid, their_id, sid, s['name'], s['startLat'], s['startLng'], s['endLat'], s['endLng'], 'ride'])
    in_app(client, add)


def row_whose(page):
    """{segment id: its data-whose} for each row of the table."""
    return {int(i): w for i, w in re.findall(r'<tr data-seg="(\d+)"[^>]*?data-whose="([^"]*)"', page, re.S)}


def test_lines_has_each_segment_of_the_family_and_a_missing_shape_is_its_two_ends(client):
    hill = in_app(client, add_segment)
    lane = in_app(client, lambda d: add_segment(d, 'Lane', family='foot', x=5000))
    flat = in_app(client, lambda d: add_segment(d, 'Flat', x=9000))
    in_app(client, lambda d: d.execute('UPDATE Segment SET polyline=NULL WHERE id=?', [flat]))
    got = client.get('/segments/lines').get_json()
    assert set(got['lines']) == {str(hill), str(flat)} and got['straight'] == [flat]
    assert len(got['lines'][str(hill)]) >= 2 and all(len(p) == 2 for p in got['lines'][str(hill)])
    assert len(got['lines'][str(flat)]) == 2
    assert set(client.get('/segments/lines?sport=foot').get_json()['lines']) == {str(lane)}
    assert set(client.get('/segments/lines?sport=nonsense').get_json()['lines']) == {str(hill), str(flat)}     # ride, as the page


def test_lines_leaves_out_a_race_only_segment_and_one_with_impossible_ends(client):
    hill = in_app(client, add_segment)
    race = in_app(client, lambda d: add_segment(d, 'Race', x=5000))
    bad = in_app(client, lambda d: add_segment(d, 'Bad', x=9000))
    in_app(client, lambda d: d.execute('UPDATE Segment SET challengeOnly=1 WHERE id=?', [race]))
    in_app(client, lambda d: d.execute('UPDATE Segment SET polyline=?, startLat=95 WHERE id=?', ['[[95, 0], [96, 0]]', bad]))
    assert set(client.get('/segments/lines').get_json()['lines']) == {str(hill)}


def test_the_page_has_the_map_and_whose_boxes_only_when_a_friend_sends_any(client):
    hill = in_app(client, add_segment)
    page = client.get('/segments').get_data(as_text=True)
    assert 'id="segmentsMap"' in page and 'id="segmentsData"' in page and 'id="fView" checked' in page
    assert 'id="fWhose"' not in page                                     # everything listed is ours: nothing to pick between
    assert row_whose(page) == {hill: 'me'}

    shared = in_app(client, lambda d: add_segment(d, 'Shared', x=5000))
    theirs = in_app(client, lambda d: add_segment(d, 'Theirs', x=9000))
    friend(client, 7, 'Sam')
    friend(client, 8, 'Alex')
    source(client, 7, shared, 31)
    in_app(client, lambda d: d.execute('UPDATE Segment SET friendId=8, sourceSegId=4 WHERE id=?', [theirs]))
    source(client, 8, theirs, 4)
    source(client, 7, theirs, 32)
    page = client.get('/segments').get_data(as_text=True)
    assert row_whose(page) == {hill: 'me', shared: 'me f7', theirs: ' f8 f7'}
    boxes = re.findall(r'<input type="checkbox" value="(\w+)" checked data-change="applyFilters\(\)"> ([^<]+)</label>', page)
    assert boxes == [('me', 'Mine'), ('f8', 'Alex’s'), ('f7', 'Sam’s')]


def test_only_friends_segments_listed_has_no_mine_box(client):
    theirs = in_app(client, add_segment)
    friend(client, 7, 'Sam')
    in_app(client, lambda d: d.execute('UPDATE Segment SET friendId=7, sourceSegId=4 WHERE id=?', [theirs]))
    page = client.get('/segments').get_data(as_text=True)
    assert re.findall(r'<input type="checkbox" value="(\w+)" checked', page) == ['f7']


def test_no_segments_no_map(client):
    page = client.get('/segments').get_data(as_text=True)
    assert 'No segments yet' in page and 'id="segmentsMap"' not in page


def test_a_segment_only_a_friend_has_done_is_listed_with_none_of_their_numbers_as_ours(client):
    """It was left out of the table, and so off the map, as soon as a friend's activity had a time on it and none of ours did."""
    hill = in_app(client, add_segment)
    friend(client, 7, 'Sam')
    in_app(client, lambda d: d.execute("INSERT INTO Rider (id, name) VALUES (70, 'Sam')"))
    in_app(client, lambda d: d.execute('UPDATE Friend SET riderId=70 WHERE id=7'))
    source(client, 7, hill, 31)

    def cells():
        page = client.get('/segments').get_data(as_text=True)
        assert row_whose(page) == {hill: 'me f7'}
        nums = [re.sub(r'<[^>]*>', '', c).strip() for c in re.findall(r'<td class="num"[^>]*>(.*?)</td>', page, re.S)]
        return nums[0], nums[1], 'PR set' in page                        # best time, efforts, and the line under the name

    assert cells() == ('—', '0', False)
    in_app(client, lambda d: add_ride(d, 'f7_r1', '2026-05-01', up(6), rider=70))
    assert in_app(client, lambda d: d.execute('SELECT COUNT(*) FROM SegmentEffort').fetchone()[0]) == 1
    assert cells() == ('—', '0', False)
    in_app(client, lambda d: add_ride(d, 'r1', '2026-05-02', up(5)))
    best, n, pr = cells()
    assert best != '—' and n == '1' and pr
