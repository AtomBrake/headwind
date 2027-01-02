"""Friend sync, end to end against a real feed on a second throwaway instance: only what is new is fetched and matched. Segments: the
manifest lists each with a version, only new or changed ones are fetched, and only those are matched against the owner's whole history, from
scratch; a friend on a version before that sends or gets every one. Rides: a
manifest of every shared ride, then only the missing or changed ones by id, so a late upload, an edit and a deletion all arrive, and a sync
that stops part way only counts as done when it is. A friend on a version before 0.7.6 gets the old ?since= request."""
import io
import json

import pytest
from flask import Flask

import database
from routes import friends
from services import feed_tokens, segments
from services import streams as _streams

D_LAT = 6.0 / 111_320.0          # a ride at 6 m/s, one fix a second
TOKEN = 'tok'
REQUESTS = []                    # the paths Alex's instance asked Tom's for, this sync


def line(secs=1200, lat0=51.5, lng0=-0.12, speed=6.0):
    ll = [[lat0 + i * speed / 111_320.0, lng0] for i in range(secs + 1)]
    return json.dumps({'latlng': {'data': ll}, 'time': {'data': list(range(secs + 1))}, 'distance': {'data': [i * speed for i in range(secs + 1)]}})


def add_ride(db, aid, rider=1, day='2026-10-01', speed=6.0):
    db.execute("INSERT INTO Activity (id,name,type,sportType,startDate,startDateLocal,distance,movingTime,elapsedTime,rawData,riderId) "
               "VALUES (?,'R','Ride','Ride',?,?,7200,1200,1200,'{}',?)", [aid, f'{day}T10:00:00', f'{day}T10:00:00', rider])
    _streams.save(db, aid, line(speed=speed))
    db.commit()


def add_seg(db, start_s=100, end_s=700, lng=-0.12, name='Hill'):
    db.execute("INSERT INTO Segment (name,startLat,startLng,endLat,endLng,distanceM,sport) VALUES (?,?,?,?,?,?,'ride')",
               [name, 51.5 + start_s * D_LAT, lng, 51.5 + end_s * D_LAT, lng, (end_s - start_s) * 6.0])
    db.commit()
    return db.execute('SELECT last_insert_rowid()').fetchone()[0]


def make_app(path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(path)
    app.teardown_appcontext(database.close_db)
    app.register_blueprint(friends.bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.commit()
    return app


@pytest.fixture
def tom(tmp_path):
    """The friend's instance: rider Tom shares his rides and segments."""
    app = make_app(tmp_path / 'tom.db')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Alex', ?)", [feed_tokens._hash(TOKEN)])
        d.commit()
    return app


@pytest.fixture
def db(tmp_path, tom, monkeypatch):
    """Alex's instance, the one syncing, with Tom as a friend and one ride of his own along Tom's segment."""
    app = make_app(tmp_path / 'alex.db')
    client = tom.test_client()

    def fake_peer(url, headers, timeout):
        path = url.split('tom.example', 1)[1]
        REQUESTS.append(path)
        resp = client.get(path, headers=headers)
        assert resp.status_code == 200, resp.status_code
        return io.BytesIO(resp.data)
    monkeypatch.setattr(friends, 'open_peer', fake_peer)
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Tom', 'https://tom.example', ?)", [TOKEN])
        d.commit()
        add_ride(d, 'own1')
        yield d


def on_tom(tom, fn):
    with tom.app_context():
        d = database.get_db()
        out = fn(d)
        d.commit()
        return out


def sync(db):
    REQUESTS.clear()
    return friends._do_ride_sync(1)


def count_scans(monkeypatch):
    calls = []
    real = segments.scan_activity_against_segments
    monkeypatch.setattr(segments, 'scan_activity_against_segments', lambda db, act, segs, **kw: calls.append(act['id']) or real(db, act, segs, **kw))
    monkeypatch.setattr(friends, 'scan_activity_against_segments', segments.scan_activity_against_segments)
    return calls


def efforts(db):
    return {r['activityId']: r['isPR'] for r in db.execute('SELECT activityId, isPR FROM SegmentEffort')}


def friend_rides(db):
    return {r['id']: r['name'] for r in db.execute("SELECT id, name FROM Activity WHERE id LIKE 'f1_%'")}


def fetched(db):
    return [p for p in REQUESTS if 'ids=' in p]


# ── Segments ─────────────────────────────────────────────────────

def test_a_new_segment_is_matched_against_the_owners_rides(db, tom):
    on_tom(tom, add_seg)
    assert sync(db) == (0, None)
    assert efforts(db) == {'own1': 1}


def test_an_unchanged_segment_reads_no_ride_again(db, tom, monkeypatch):
    on_tom(tom, add_seg)
    sync(db)
    calls = count_scans(monkeypatch)
    assert sync(db) == (0, None)
    assert calls == []
    assert efforts(db) == {'own1': 1}


def test_a_renamed_segment_reads_no_ride_again(db, tom, monkeypatch):
    sid = on_tom(tom, add_seg)
    sync(db)
    calls = count_scans(monkeypatch)
    on_tom(tom, lambda d: d.execute("UPDATE Segment SET name='The Hill' WHERE id=?", [sid]))
    sync(db)
    assert calls == []
    assert db.execute('SELECT name FROM Segment').fetchone()[0] == 'The Hill'


def test_a_moved_segment_is_matched_again_from_scratch(db, tom):
    sid = on_tom(tom, add_seg)
    sync(db)
    on_tom(tom, lambda d: d.execute('UPDATE Segment SET startLng=-0.5, endLng=-0.5 WHERE id=?', [sid]))   # somewhere Alex never rode
    sync(db)
    assert efforts(db) == {}
    on_tom(tom, lambda d: d.execute('UPDATE Segment SET startLng=-0.12, endLng=-0.12 WHERE id=?', [sid]))
    sync(db)
    assert efforts(db) == {'own1': 1}


def test_a_segment_stored_by_a_sync_that_stopped_is_still_matched(db, tom, monkeypatch):
    on_tom(tom, add_seg)
    real = friends.scan_all_activities
    monkeypatch.setattr(friends, 'scan_all_activities', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('restart')))
    with pytest.raises(RuntimeError):
        sync(db)
    monkeypatch.setattr(friends, 'scan_all_activities', real)
    sync(db)
    assert efforts(db) == {'own1': 1}


# ── Rides ────────────────────────────────────────────────────────

def test_a_received_ride_is_matched_and_gets_its_riders_pr(db, tom, monkeypatch):
    on_tom(tom, add_seg)
    sync(db)
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    calls = count_scans(monkeypatch)
    sync(db)
    assert calls == ['f1_r1']                       # only the new ride is read
    assert efforts(db) == {'own1': 1, 'f1_r1': 1}   # each rider has their own PR


def test_nothing_new_fetches_no_ride(db, tom):
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    sync(db)
    assert sync(db) == (0, None)
    assert fetched(db) == []


def test_a_late_upload_of_an_old_ride_still_arrives(db, tom):
    on_tom(tom, lambda d: add_ride(d, 'r1', day='2026-10-18'))
    sync(db)
    on_tom(tom, lambda d: add_ride(d, 'r0', day='2026-09-01'))       # started well before the last sync
    assert sync(db) == (1, None)
    assert set(friend_rides(db)) == {'f1_r1', 'f1_r0'}


def test_an_edit_arrives_and_only_that_ride_is_fetched(db, tom):
    on_tom(tom, lambda d: [add_ride(d, 'r1'), add_ride(d, 'r2', day='2026-10-02')])
    sync(db)
    on_tom(tom, lambda d: d.execute("UPDATE Activity SET name='Morning loop', sportType='EBikeRide' WHERE id='r1'"))
    assert sync(db) == (1, None)
    assert fetched(db) == ['/api/feed?ids=r1']
    assert friend_rides(db)['f1_r1'] == 'Morning loop'
    assert db.execute("SELECT sportType FROM Activity WHERE id='f1_r1'").fetchone()[0] == 'EBikeRide'
    assert sync(db) == (0, None)


def test_a_deleted_ride_goes_with_its_efforts(db, tom):
    on_tom(tom, add_seg)
    on_tom(tom, lambda d: [add_ride(d, 'r1'), add_ride(d, 'r2', day='2026-10-02', speed=7.0)])
    sync(db)
    assert efforts(db)['f1_r2'] == 1                # r2 is faster on the segment
    on_tom(tom, lambda d: d.execute("DELETE FROM Activity WHERE id='r2'"))
    sync(db)
    assert set(friend_rides(db)) == {'f1_r1'}
    assert efforts(db) == {'own1': 1, 'f1_r1': 1}   # r1 has Tom's PR again


def test_rides_no_longer_shared_go(db, tom):
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    sync(db)
    on_tom(tom, lambda d: d.execute('UPDATE FeedToken SET shareActivities=0'))
    sync(db)
    assert friend_rides(db) == {}


def test_a_rider_tom_no_longer_has_deletes_nothing(db, tom):
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    sync(db)
    db.execute("UPDATE Friend SET riderName='Thomas'")         # no such rider there: no manifest
    db.commit()
    sync(db)
    assert set(friend_rides(db)) == {'f1_r1'}


def test_a_sync_that_stops_part_way_is_not_done_and_the_next_gets_the_rest(db, tom, monkeypatch):
    monkeypatch.setattr(friends, 'MAX_IDS', 2)
    on_tom(tom, lambda d: [add_ride(d, f'r{i}', day=f'2026-10-0{i}') for i in range(1, 6)])
    peer = friends.open_peer
    calls = []

    def flaky(url, headers, timeout):
        calls.append(url)
        if len(calls) == 3:                         # the manifest, one batch, then the network goes
            raise OSError('connection reset')
        return peer(url, headers, timeout)
    monkeypatch.setattr(friends, 'open_peer', flaky)
    n, err = sync(db)
    assert (n, err) == (2, 'Could not connect to their server. The details are in the log.')     # not the network's own words
    assert db.execute('SELECT lastSynced FROM Friend').fetchone()[0] is None
    monkeypatch.setattr(friends, 'open_peer', peer)
    assert sync(db) == (3, None)
    assert len(friend_rides(db)) == 5
    assert db.execute('SELECT lastSynced FROM Friend').fetchone()[0]


def test_a_ride_stored_but_never_matched_is_fetched_again(db, tom):
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    sync(db)
    db.execute("UPDATE Activity SET srcUpdatedAt='' WHERE id='f1_r1'")     # what a sync that stopped before matching leaves
    db.commit()
    assert sync(db) == (0, None)                    # fetched and matched, but nothing in it is new
    assert fetched(db) == ['/api/feed?ids=r1']


def test_an_edit_that_an_old_sync_never_brought_arrives(db, tom):
    """A sync before 0.7.6 got only the rides that started since the last one, so an edit to an older ride was never sent."""
    on_tom(tom, lambda d: [add_ride(d, 'r1'), add_ride(d, 'r2', day='2026-10-02')])
    sync(db)
    on_tom(tom, lambda d: d.execute("UPDATE Activity SET name='Renamed long ago', updatedAt='2026-10-05 00:00:00' WHERE id='r1'"))
    db.execute("UPDATE Activity SET srcUpdatedAt=NULL WHERE id LIKE 'f1_%'")             # as synced by 0.7.5
    db.execute("UPDATE Friend SET lastSynced='2026-10-10 00:00:00'")
    db.commit()
    assert sync(db) == (1, None)                    # both asked for, one was different
    assert friend_rides(db)['f1_r1'] == 'Renamed long ago'
    assert sync(db) == (0, None) and fetched(db) == []


def test_the_step_asks_for_every_friends_activity_again_once(db, tom):
    """A copy taken for current with the friend's own updatedAt beside it (database step 70)."""
    on_tom(tom, lambda d: [add_ride(d, 'r1'), add_ride(d, 'r2', day='2026-10-02')])
    sync(db)
    db.execute("UPDATE Activity SET name='The old name' WHERE id='f1_r1'")
    db.commit()
    assert sync(db) == (0, None)                    # nothing says it is out of date
    own = db.execute("SELECT id, srcUpdatedAt FROM Activity WHERE id NOT LIKE 'f1_%'").fetchall()
    assert own and database.STEPS[69] == (database._step_70, False)
    database._step_70(db)
    db.commit()
    assert [tuple(r) for r in db.execute("SELECT id, srcUpdatedAt FROM Activity WHERE id NOT LIKE 'f1_%'")] == [tuple(r) for r in own]
    assert sync(db) == (1, None)
    assert friend_rides(db)['f1_r1'] != 'The old name'
    assert sync(db) == (0, None) and fetched(db) == []


# ── A friend on a version before 0.7.6 ──────────────────────────

def old_feed(monkeypatch, *items, fail=False):
    body = ''.join(json.dumps(o) + '\n' for o in ({'type': 'meta', 'name': 'Tom'}, *items)).encode()

    class Resp(io.BytesIO):
        def readline(self, *a):
            got = super().readline(*a)
            if not got and fail:
                raise OSError('connection reset')
            return got
    monkeypatch.setattr(friends, 'open_peer', lambda url, headers, timeout: Resp(body))


def old_ride(rid):
    return {'type': 'ride', 'id': rid, 'name': 'Old feed ride', 'sportType': 'Ride', 'startDate': '2026-10-18T09:00:00Z',
            'startDateLocal': '2026-10-18T10:00:00', 'distance': 7200, 'movingTime': 1200, 'elapsedTime': 1200, 'streams': line()}


def test_an_old_friends_feed_still_syncs(db, monkeypatch):
    old_feed(monkeypatch, old_ride('r1'))
    assert sync(db) == (1, None)
    assert friend_rides(db) == {'f1_r1': 'Old feed ride'}
    assert db.execute('SELECT lastSynced FROM Friend').fetchone()[0]


def test_an_old_friends_feed_sending_the_same_rides_again_counts_none(db, monkeypatch):
    """A friend before 0.7.6 sends every ride since the day of the last sync, each time: only one that is new or changed counts."""
    old_feed(monkeypatch, old_ride('r1'), old_ride('r2'))
    assert sync(db) == (2, None)
    assert sync(db) == (0, None)
    edited = {**old_ride('r2'), 'name': 'Renamed there'}
    old_feed(monkeypatch, old_ride('r1'), edited, old_ride('r3'))
    assert sync(db) == (2, None)                    # r2 changed, r3 new
    assert friend_rides(db) == {'f1_r1': 'Old feed ride', 'f1_r2': 'Renamed there', 'f1_r3': 'Old feed ride'}


def test_an_old_friends_feed_that_breaks_is_not_done(db, monkeypatch):
    old_feed(monkeypatch, old_ride('r1'), fail=True)
    assert sync(db) == (1, 'The feed from their server stopped before the end. The details are in the log.')
    assert db.execute('SELECT lastSynced FROM Friend').fetchone()[0] is None


def test_an_old_friend_asks_with_since_and_gets_no_manifest(db, tom):
    """A friend on 0.7.5 reading this instance's feed: the rides since that day, and an end line it ignores."""
    on_tom(tom, lambda d: [add_ride(d, 'r1', day='2026-10-01'), add_ride(d, 'r2', day='2026-10-18')])
    lines = [json.loads(x) for x in tom.test_client().get('/api/feed?since=2026-10-10', headers={'X-Feed-Token': TOKEN}).get_data(as_text=True).splitlines()]
    assert [o['type'] for o in lines] == ['meta', 'ride', 'end']
    assert lines[1]['id'] == 'r2'


def test_rewriting_a_ride_with_the_same_values_or_new_calories_fetches_nothing(db, tom):
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    sync(db)
    on_tom(tom, lambda d: (d.execute("UPDATE Activity SET name=name, calories=512 WHERE id='r1'"), d.execute("UPDATE ActivityStream SET data=data WHERE activityId='r1'")))
    assert sync(db) == (0, None)


# ── Every sport ──────────────────────────────────────────────────

def add_run(db, aid, day='2026-10-05', speed=3.0):
    db.execute("INSERT INTO Activity (id,name,type,sportType,startDate,startDateLocal,distance,movingTime,elapsedTime,rawData,riderId,steps) "
               "VALUES (?,'Run','Run','Run',?,?,3600,1200,1200,'{}',1,4200)", [aid, f'{day}T07:00:00', f'{day}T07:00:00'])
    _streams.save(db, aid, line(speed=speed))
    db.commit()


def test_a_friends_run_arrives_and_races_on_their_foot_segment(db, tom):
    def setup(d):
        add_run(d, 'run1')
        d.execute("INSERT INTO Segment (name,startLat,startLng,endLat,endLng,distanceM,sport) VALUES ('Park lap',?,-0.12,?,-0.12,1500,'foot')",
                  [51.5 + 100 * 3.0 / 111_320.0, 51.5 + 600 * 3.0 / 111_320.0])
    on_tom(tom, setup)
    assert sync(db) == (1, None)
    row = db.execute("SELECT sportType, steps FROM Activity WHERE id='f1_run1'").fetchone()
    assert (row['sportType'], row['steps']) == ('Run', 4200)
    assert efforts(db) == {'f1_run1': 1}            # Alex's ride never races on a foot segment


def test_a_friend_on_an_older_version_gets_runs_too(db, tom):
    on_tom(tom, lambda d: [add_run(d, 'run1', day='2026-10-18'), add_ride(d, 'r1', day='2026-10-18')])
    body = tom.test_client().get('/api/feed?since=2026-10-10', headers={'X-Feed-Token': TOKEN}).get_data(as_text=True)
    assert sorted(o['id'] for o in map(json.loads, body.splitlines()) if o['type'] == 'ride') == ['r1', 'run1']


# ── Only the segments that changed ───────────────────────────────

def seg_fetches():
    return [p.split('segids=')[1] for p in REQUESTS if 'segids=' in p]


def seg_names(db):
    return sorted(r[0] for r in db.execute('SELECT name FROM Segment'))


def as_old_version(client):
    """Tom's Headwind as before the segment manifest: it doesn't know ?segments=, and its lines have no version."""
    def peer(url, headers, timeout):
        path = url.split('tom.example', 1)[1]
        REQUESTS.append(path)
        lines = [json.loads(x) for x in client.get(path.replace('&segments=manifest', ''), headers=headers).data.splitlines()]
        for o in lines:
            o.pop('version', None)
        return io.BytesIO(''.join(json.dumps(o) + '\n' for o in lines).encode())
    return peer


def test_only_new_and_changed_segments_are_fetched(db, tom):
    a = on_tom(tom, lambda d: add_seg(d, name='A'))
    b = on_tom(tom, lambda d: add_seg(d, 300, 900, name='B'))
    assert sync(db) == (0, None)
    assert seg_fetches() == [f'{a},{b}']
    assert sync(db) == (0, None)
    assert seg_fetches() == [] and len(REQUESTS) == 1
    c = on_tom(tom, lambda d: add_seg(d, 200, 1100, name='C'))
    on_tom(tom, lambda d: d.execute("UPDATE Segment SET name='B2' WHERE id=?", [b]))
    assert sync(db) == (0, None)
    assert seg_fetches() == [f'{b},{c}']
    assert seg_names(db) == ['A', 'B2', 'C']
    sync(db)
    assert seg_fetches() == []


def test_the_segment_manifest_comes_without_segment_lines(db, tom):
    sid = on_tom(tom, add_seg)
    on_tom(tom, lambda d: add_ride(d, 'r1'))
    def lines(query):
        return [json.loads(x) for x in tom.test_client().get('/api/feed?' + query, headers={'X-Feed-Token': TOKEN}).data.splitlines()]
    got = lines('manifest=1&segments=manifest')
    assert [o['type'] for o in got] == ['meta', 'manifest', 'end']
    (listed, version), = got[1]['segments']
    assert listed == sid
    got = lines(f'segids={sid},999,x')
    assert [o['type'] for o in got] == ['meta', 'segment', 'end'] and got[1]['version'] == version
    assert [o['type'] for o in lines('segids=')] == ['meta', 'end']
    got = lines('manifest=1')                                     # a friend from before it: every line, and no list
    assert [o['type'] for o in got] == ['meta', 'segment', 'manifest', 'end'] and 'segments' not in got[2]


def test_a_segment_asked_for_by_id_is_still_only_a_shared_one(db, tom):
    sid = on_tom(tom, add_seg)
    def types():
        body = tom.test_client().get(f'/api/feed?segids={sid}', headers={'X-Feed-Token': TOKEN}).data
        return [json.loads(x)['type'] for x in body.splitlines()]
    assert 'segment' in types()
    on_tom(tom, lambda d: d.execute('UPDATE Segment SET private=1'))
    assert types() == ['meta', 'end']
    on_tom(tom, lambda d: (d.execute('UPDATE Segment SET private=0'), d.execute('UPDATE FeedToken SET shareSegments=0')))
    assert types() == ['meta', 'end']


@pytest.mark.parametrize('change', ['DELETE FROM Segment', 'UPDATE Segment SET private=1', 'UPDATE FeedToken SET shareSegments=0'])
def test_a_segment_gone_from_the_manifest_goes_here(db, tom, change):
    on_tom(tom, add_seg)
    sync(db)
    assert efforts(db) == {'own1': 1}
    on_tom(tom, lambda d: d.execute(change))
    assert sync(db) == (0, None)
    assert seg_names(db) == [] and efforts(db) == {} and seg_fetches() == []


def test_a_segment_made_again_under_another_id_keeps_its_row_and_efforts(db, tom, monkeypatch):
    old = on_tom(tom, add_seg)
    on_tom(tom, lambda d: add_seg(d, 50, 1150, name='Other'))      # so the new one's id isn't the old one's
    sync(db)
    here = db.execute("SELECT id FROM Segment WHERE name='Hill'").fetchone()[0]
    on_tom(tom, lambda d: d.execute('DELETE FROM Segment WHERE id=?', [old]))
    on_tom(tom, add_seg)
    calls = count_scans(monkeypatch)
    assert sync(db) == (0, None)
    assert db.execute("SELECT id FROM Segment WHERE name='Hill'").fetchone()[0] == here and calls == []


def test_a_segment_gone_from_here_is_fetched_again(db, tom):        # not by Delete, which notes it: tests/test_segment_deleted_friends.py
    on_tom(tom, add_seg)
    sync(db)
    db.execute('DELETE FROM Segment')
    db.commit()
    assert sync(db) == (0, None)
    assert seg_names(db) == ['Hill'] and len(seg_fetches()) == 1


def test_segments_that_stop_part_way_take_nothing_back_and_the_next_sync_gets_the_rest(db, tom, monkeypatch):
    monkeypatch.setattr(friends, 'MAX_IDS', 1)
    gone = on_tom(tom, lambda d: add_seg(d, name='Gone'))
    sync(db)
    on_tom(tom, lambda d: [add_seg(d, 300, 900, name='B'), add_seg(d, 200, 1100, name='C'), add_ride(d, 'r1')])
    on_tom(tom, lambda d: d.execute('DELETE FROM Segment WHERE id=?', [gone]))
    db.execute('UPDATE Friend SET lastSynced=NULL')
    db.commit()
    peer = friends.open_peer
    calls = []

    def flaky(url, headers, timeout):
        calls.append(url)
        if len(calls) == 3:                         # the manifest, one segment, then the network goes
            raise OSError('connection reset')
        return peer(url, headers, timeout)
    monkeypatch.setattr(friends, 'open_peer', flaky)
    n, err = sync(db)
    assert n == 0 and err and len(calls) == 3
    assert seg_names(db) == ['B', 'Gone']
    assert db.execute('SELECT lastSynced FROM Friend').fetchone()[0] is None
    monkeypatch.setattr(friends, 'open_peer', peer)
    assert sync(db) == (1, None)
    assert seg_names(db) == ['B', 'C'] and len(seg_fetches()) == 1
    assert db.execute('SELECT COUNT(*) FROM Segment WHERE matchPending=1').fetchone()[0] == 0


def test_a_friend_from_before_the_segment_manifest_still_sends_them_all(db, tom, monkeypatch):
    sid = on_tom(tom, add_seg)
    new = friends.open_peer
    monkeypatch.setattr(friends, 'open_peer', as_old_version(tom.test_client()))
    assert sync(db) == (0, None)
    assert seg_names(db) == ['Hill'] and seg_fetches() == []
    on_tom(tom, lambda d: (add_seg(d, 300, 900, name='B'), d.execute('DELETE FROM Segment WHERE id=?', [sid])))
    assert sync(db) == (0, None)
    assert seg_names(db) == ['B']
    monkeypatch.setattr(friends, 'open_peer', new)             # they update: each is fetched once more, for its version, and not matched again
    calls = count_scans(monkeypatch)
    sync(db)
    assert len(seg_fetches()) == 1 and calls == []
    sync(db)
    assert seg_fetches() == []


def test_a_database_from_before_versions_gets_the_column(db):
    from services import segment_sources
    db.execute('ALTER TABLE SegmentSource DROP COLUMN version')
    segment_sources.ensure_schema(db)
    assert 'version' in {r[1] for r in db.execute('PRAGMA table_info(SegmentSource)')}


# ── Segment families past rides and on foot ──────────────────────

def add_ski(db, aid, day='2026-10-05', speed=8.0):
    db.execute("INSERT INTO Activity (id,name,type,sportType,startDate,startDateLocal,distance,movingTime,elapsedTime,rawData,riderId) "
               "VALUES (?,'Ski','AlpineSki','AlpineSki',?,?,9600,1200,1200,'{}',1)", [aid, f'{day}T10:00:00', f'{day}T10:00:00'])
    _streams.save(db, aid, line(speed=speed))
    db.commit()


def add_family_seg(d, family, name):
    d.execute("INSERT INTO Segment (name,startLat,startLng,endLat,endLng,distanceM,sport) VALUES (?,?,-0.12,?,-0.12,3600,?)",
              [name, 51.5 + 100 * D_LAT, 51.5 + 700 * D_LAT, family])


def test_a_friends_snow_segment_and_ski_day_arrive_and_race(db, tom):
    on_tom(tom, lambda d: [add_ski(d, 'ski1'), add_family_seg(d, 'snow', 'Red run')])
    assert sync(db) == (1, None)
    assert db.execute("SELECT sport FROM Segment WHERE name='Red run'").fetchone()[0] == 'snow'
    assert efforts(db) == {'f1_ski1': 1}            # Alex's own ride along the same line never races on a snow segment
    assert any('families=ride,foot,swim,paddle,wind,snow,skate' in p for p in REQUESTS)


def test_a_friend_from_before_the_other_families_gets_only_ride_and_foot_segments(db, tom):
    """It would take a snow segment for a ride one (its services/segments.seg_sport turns any family it doesn't know into a ride)."""
    on_tom(tom, lambda d: [add_family_seg(d, 'snow', 'Red run'), add_family_seg(d, 'foot', 'Park lap'), add_family_seg(d, 'ride', 'Hill')])
    def segs(query):
        body = tom.test_client().get('/api/feed?manifest=1' + query, headers={'X-Feed-Token': TOKEN}).get_data(as_text=True)
        return sorted(o['name'] for o in map(json.loads, body.splitlines()) if o['type'] == 'segment')
    assert segs('') == ['Hill', 'Park lap']
    assert segs('&families=ride,foot,snow') == ['Hill', 'Park lap', 'Red run']
    assert segs('&families=ride,foot,paddle') == ['Hill', 'Park lap']


def test_a_segment_line_of_a_family_this_version_doesnt_know_is_dropped():
    """A newer Headwind's family is never taken for a ride."""
    from services import segment_race, segment_sources
    base = {'id': 3, 'name': 'Bog', 'startLat': 51.5, 'startLng': -0.12, 'endLat': 51.51, 'endLng': -0.12, 'distanceM': 1100}
    assert segment_sources.clean_line({**base, 'family': 'snow'})['family'] == 'snow'
    assert segment_sources.clean_line({**base, 'family': 'zorb', 'sport': 'ride'}) is None
    assert segment_sources.clean_line({**base, 'sport': 'run'})['family'] == 'foot'           # before 0.7.3
    assert segment_sources.clean_line({**base, 'family': 'eride'})['family'] == 'ride'        # 0.7.3
    assert segment_sources.clean_line(base)['family'] == 'ride'
    assert segment_race.clean({**base, 'family': 'paddle'})['family'] == 'paddle'
    assert segment_race.clean({**base, 'family': 'zorb'}) is None


# ── The friend's name ────────────────────────────────────────────

def test_the_feed_never_renames_the_friend(db, tom):
    """Friend.name is the label typed when adding them; the feed's meta line (the friend's server controls it) doesn't overwrite it."""
    on_tom(tom, lambda d: d.execute("UPDATE Rider SET name=? WHERE id=1", ["x');alert(1);//"]))
    assert sync(db) == (0, None)
    f = db.execute('SELECT name, lastSynced FROM Friend WHERE id=1').fetchone()
    assert f['name'] == 'Tom' and f['lastSynced']
