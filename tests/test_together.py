"""Activities done together (services/together.py): two athletes' activities of the same sport family that were in the same place at the same
time, found from their tracks; stored both ways round as they arrive and once at start-up for what's saved; gone with either activity, and with
a friend's that stops being shared. The page, the lists and the phone API show them."""
import io
import math
from datetime import datetime, timedelta

import pytest
from flask import Flask

import database
from routes import friends
from services import duplicates, feed_tokens, together
from services import streams as _streams

START = datetime(2026, 6, 6, 9, 0, 0)          # a Saturday morning, UTC (10:00 in London)
CENTRE = (53.30, -1.70)
TOKEN = 'tok'


# ---------- tracks ----------

def _offset(lat, lng, north_m, east_m):
    return lat + north_m / 111_320.0, lng + east_m / (111_320.0 * math.cos(math.radians(lat)))


def loop_at(t, period_s=2700, radius_m=3000, centre=CENTRE, shift_m=(0, 0)):
    """Where someone going round a loop is t seconds after the start: a circle of radius_m, once round in period_s."""
    a = 2 * math.pi * t / period_s
    return list(_offset(*_offset(*centre, radius_m * math.sin(a), radius_m * (1 - math.cos(a))), *shift_m))


def streams_of(where, secs, every=2):
    """Strava-shaped streams with a point every `every` seconds: where(t) gives [lat, lng]."""
    t = list(range(0, secs + 1, every))
    ll = [where(x) for x in t]
    d, total = [0.0], 0.0
    for p, q in zip(ll, ll[1:]):
        total += duplicates._haversine_m(p, q)
        d.append(round(total, 1))
    return {'time': {'data': t}, 'latlng': {'data': ll}, 'distance': {'data': d}}


def row(aid, start, secs, streams, sport='Ride', rider=1):
    """An activity as a dict that span() and _timed_track() read."""
    import json
    iso = start.strftime('%Y-%m-%dT%H:%M:%SZ')
    return {'id': aid, 'riderId': rider, 'sportType': sport, 'source': 'file', 'startDate': iso,
            'startDateLocal': (start + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%S'), 'elapsedTime': secs, 'movingTime': secs,
            'timezone': 'Europe/London', 'streams': json.dumps(streams), 'distance': streams['distance']['data'][-1]}


class R(dict):
    def keys(self):
        return list(super().keys())


def pair(a, b):
    return together.compare(R(a), R(b))


# ---------- comparing two tracks ----------

def test_the_same_loop_30_seconds_apart_is_together():
    a = row('a', START, 7200, streams_of(loop_at, 7200))
    b = row('b', START + timedelta(seconds=30), 7200, streams_of(loop_at, 7200))   # set off 30 s behind, round the same loop
    got = pair(a, b)
    assert got and got['shared_s'] >= 0.95 * 7170
    assert together.text(got['shared_s'], 7200) is None                            # all of it: just "With Sam"


def test_the_same_loop_three_hours_apart_is_not():
    a = row('a', START, 7200, streams_of(loop_at, 7200))
    b = row('b', START + timedelta(hours=3), 7200, streams_of(loop_at, 7200))
    assert pair(a, b) is None


def test_a_parallel_ride_a_kilometre_away_is_not():
    a = row('a', START, 7200, streams_of(loop_at, 7200))
    b = row('b', START, 7200, streams_of(lambda t: loop_at(t, shift_m=(1000, 0)), 7200))       # the MTB trail beside the road
    assert pair(a, b) is None


def test_meeting_for_the_last_30_minutes_says_so():
    a = row('a', START, 7200, streams_of(loop_at, 7200))
    meet = 7200 - 1800
    b = row('b', START, 7200, streams_of(lambda t: loop_at(t, shift_m=(5000, 0)) if t < meet else loop_at(t), 7200))
    got = pair(a, b)
    assert got and abs(got['shared_s'] - 1800) <= 60
    assert together.text(got['shared_s'], 7200) == 'Together for 30 min of 2 h 00'
    assert abs(got['a_m'] - 2 * math.pi * 3000 * 1800 / 2700) < 300                 # A's own distance in those 30 minutes


def test_a_run_together_is_together():
    run = lambda t: loop_at(t, period_s=6 * 2700)                                     # 2.3 m/s
    a = row('a', START, 3600, streams_of(run, 3600), sport='Run')
    b = row('b', START + timedelta(seconds=5), 3600, streams_of(run, 3600), sport='TrailRun')
    assert pair(a, b)


def test_a_ride_and_a_run_on_the_same_path_at_the_same_time_are_not():
    a = row('a', START, 3600, streams_of(loop_at, 3600))
    b = row('b', START, 3600, streams_of(lambda t: loop_at(t, period_s=3 * 2700), 3600), sport='Run')
    assert pair(a, b) is None                                                         # the rider is soon far ahead


def test_a_short_walk_together_all_the_way_counts():
    walk = lambda t: loop_at(t, period_s=12 * 2700)
    a = row('a', START, 600, streams_of(walk, 600), sport='Walk')
    b = row('b', START, 600, streams_of(walk, 600), sport='Walk')
    assert pair(a, b)                                                                 # 10 minutes, under 20, but all of both


def test_a_cafe_stop_neither_counts_nor_ends_it():
    """Both paused for half an hour (no points): two stretches together, the stop in neither."""
    def track():
        s = streams_of(loop_at, 7200)
        keep = [i for i, t in enumerate(s['time']['data']) if not 3600 <= t < 5400]
        return {k: {'data': [v['data'][i] for i in keep]} for k, v in s.items()}
    a = row('a', START, 7200, track())
    b = row('b', START, 7200, track())
    got = pair(a, b)
    assert got and abs(got['shared_s'] - 5400) <= 120                              # a moment or two either side of the stop


# ---------- stored, shown and removed ----------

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


def add(db, r):
    cols = ['id', 'riderId', 'sportType', 'source', 'startDate', 'startDateLocal', 'elapsedTime', 'movingTime', 'timezone', 'distance']
    db.execute(f"INSERT INTO Activity ({', '.join(cols)}, type, name, rawData) VALUES ({', '.join('?' * len(cols))}, ?, ?, '{{}}')",
               [r[c] for c in cols] + [r['sportType'], r['id']])
    import json
    _streams.save(db, r['id'], json.loads(r['streams']))


@pytest.fixture
def app(tmp_path):
    app = make_app(tmp_path / 'alex.db')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (3, 'Left', 0)")         # a leftover athlete: never compared
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 'x', 2)")
        d.commit()
    return app


def pairs(db):
    return sorted(tuple(r) for r in db.execute('SELECT activityId, otherActivityId FROM RodeWith'))


def test_found_as_it_arrives_both_ways_round(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        together.note(db, 'mine')
        add(db, row('sams', START + timedelta(seconds=20), 7200, streams_of(loop_at, 7200), rider=2))
        together.note(db, 'sams')
        db.commit()
        assert pairs(db) == [('mine', 'sams'), ('sams', 'mine')]
        got = together.for_activity(db, 'mine')
        assert [(w['activity_id'], w['name'], w['own'], w['text']) for w in got] == [('sams', 'Sam', False, None)]
        assert together.for_activity(db, 'sams')[0]['own'] is True
        assert together.by_activity(db) == {'mine': [{'rider_id': 2, 'name': 'Sam', 'avatar': None}],
                                            'sams': [{'rider_id': 1, 'name': 'Alex', 'avatar': None}]}


def test_not_with_yourself_a_leftover_another_sport_or_indoors(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(db, row('mine2', START, 7200, streams_of(loop_at, 7200)))                       # a second device of mine
        add(db, row('left', START, 7200, streams_of(loop_at, 7200), rider=3))
        add(db, row('run', START, 7200, streams_of(loop_at, 7200), sport='Run', rider=2))
        add(db, row('zwift', START, 7200, streams_of(loop_at, 7200), sport='VirtualRide', rider=2))
        assert together.fill(db) == 0 and pairs(db) == []
        assert together.missing(db) == 0                                                     # every shown one checked, the leftover's not wanted


def test_once_at_start_up_for_whats_saved_each_pair_once(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(db, row('sams', START, 7200, streams_of(loop_at, 7200), rider=2))
        add(db, row('other', START + timedelta(days=1), 7200, streams_of(loop_at, 7200), rider=2))
        db.commit()
        assert together.missing(db) == 3
        assert together.fill(db) == 1
        assert pairs(db) == [('mine', 'sams'), ('sams', 'mine')]
        assert together.missing(db) == 0 and together.fill(db) == 0


def test_deleting_either_takes_the_pair(app):
    with app.app_context():
        db = database.get_db()
        for gone in ('mine', 'sams'):
            add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
            add(db, row('sams', START, 7200, streams_of(loop_at, 7200), rider=2))
            together.fill(db)
            assert len(pairs(db)) == 2
            duplicates.delete_activity(db, gone)
            assert pairs(db) == []
            db.execute('DELETE FROM Activity')
            db.execute('DELETE FROM ActivityDuplicate')
            db.commit()


def test_a_changed_track_is_compared_again(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(db, row('sams', START, 7200, streams_of(loop_at, 7200), rider=2))
        together.fill(db)
        _streams.save(db, 'sams', streams_of(lambda t: loop_at(t, shift_m=(5000, 0)), 7200))     # cut down to another ride entirely
        assert together.missing(db) == 1
        together.fill(db)
        assert pairs(db) == []


def test_a_pair_both_changed_since_goes_in_one_pass(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(db, row('sams', START, 7200, streams_of(loop_at, 7200), rider=2))
        together.fill(db)
        _streams.save(db, 'mine', streams_of(lambda t: loop_at(t, shift_m=(-5000, 0)), 7200))
        _streams.save(db, 'sams', streams_of(lambda t: loop_at(t, shift_m=(5000, 0)), 7200))
        assert together.missing(db) == 2
        together.fill(db)
        assert pairs(db) == []


def test_an_activity_page_compares_one_not_yet_compared(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(db, row('sams', START, 7200, streams_of(loop_at, 7200), rider=2))
        db.commit()
        assert [w['activity_id'] for w in together.for_activity(db, 'mine')] == ['sams']


# ---------- a friend's, through the feed ----------

@pytest.fixture
def sam(tmp_path):
    """The friend's instance: Sam shares their activities."""
    app = make_app(tmp_path / 'sam.db')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Sam', 1)")
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Alex', ?)", [feed_tokens._hash(TOKEN)])
        d.commit()
    return app


@pytest.fixture
def alex(tmp_path, sam, monkeypatch):
    app = make_app(tmp_path / 'alex2.db')
    client = sam.test_client()
    monkeypatch.setattr(friends, 'open_peer', lambda url, headers, timeout: io.BytesIO(
        client.get(url.split('sam.example', 1)[1], headers=headers).data))
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Friend (id, name, url, token) VALUES (1, 'Sam', 'https://sam.example', ?)", [TOKEN])
        add(d, row('mine', START, 7200, streams_of(loop_at, 7200)))
        together.fill(d)
        d.commit()
        yield app


def test_a_friends_ride_pairs_as_it_syncs_and_goes_when_no_longer_shared(alex, sam):
    with sam.app_context():
        d = database.get_db()
        add(d, row('r1', START + timedelta(seconds=40), 7200, streams_of(loop_at, 7200)))
        d.commit()
    assert friends._do_ride_sync(1)[1] is None
    db = database.get_db()
    assert pairs(db) == [('f1_r1', 'mine'), ('mine', 'f1_r1')]
    with sam.app_context():
        d = database.get_db()
        duplicates.delete_activity(d, 'r1')                  # deleted there: no longer in the feed
        d.commit()
    assert friends._do_ride_sync(1)[1] is None
    assert pairs(db) == []


def test_removing_the_friend_takes_the_pairs(alex, sam):
    with sam.app_context():
        d = database.get_db()
        add(d, row('r1', START, 7200, streams_of(loop_at, 7200)))
        d.commit()
    assert friends._do_ride_sync(1)[1] is None
    db = database.get_db()
    assert len(pairs(db)) == 2
    with alex.test_request_context('/friends/1/delete', method='POST'):
        friends.delete(1)
    assert pairs(database.get_db()) == []


# ---------- the phone API, the page and the lists ----------

from tests.test_phone_sport_bike import phone  # noqa: E402,F401  (a fixture)


@pytest.fixture
def done_with_sam(phone):
    """The phone's athlete Tom's ride 'mine', 2 h, and their friend Sam's 'sams', which met it for its last 30 minutes."""
    with phone.app_.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        meet = 7200 - 1800
        add(d, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(d, row('sams', START, 7200, streams_of(lambda t: loop_at(t, shift_m=(5000, 0)) if t < meet else loop_at(t), 7200), rider=2))
        add(d, row('alone', START + timedelta(days=2), 3600, streams_of(loop_at, 3600)))
        together.fill(d)
        d.commit()
    return phone


def _web(phone):
    from services import credentials
    web = phone.app_.test_client()
    with phone.app_.app_context():
        av = credentials.auth_version()
    with web.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return web


def test_the_phone_api_says_who_with(done_with_sam):
    phone = done_with_sam
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 10
    got = phone.get('/api/v1/activities/mine', headers=phone.H).get_json()['with']
    assert len(got) == 1 and got[0]['activity_id'] == 'sams' and got[0]['rider'] == 'Sam' and got[0]['own'] is False
    assert got[0]['text'] == 'Together for 30 min of 2 h 00' and abs(got[0]['shared_s'] - 1800) <= 60
    theirs = phone.get('/api/v1/activities/sams', headers=phone.H).get_json()['with']        # the friend's, from our side
    assert [(w['activity_id'], w['rider'], w['own']) for w in theirs] == [('mine', 'Tom', True)]
    items = {i['id']: i['with'] for i in phone.get('/api/v1/activities?rider=all', headers=phone.H).get_json()['items']}
    assert items == {'mine': ['Sam'], 'sams': ['Tom'], 'alone': []}


def test_the_page_and_the_list_say_who_with(done_with_sam):
    web = _web(done_with_sam)
    page = web.get('/activities/mine').get_data(as_text=True)
    assert '<a href="/activities/sams">Sam</a> (together for 30 min of 2 h 00)' in page
    assert 'Compare <a href="/activities/mine/together/sams">speed and heart rate</a>' in page
    assert 'title="With Sam: together for 30 min of 2 h 00"' in page
    alone = web.get('/activities/alone').get_data(as_text=True)
    assert 'with-line' not in alone and 'class="with-face"' not in alone
    listed = web.get('/activities').get_data(as_text=True)
    assert listed.count('class="with-stack"') == 1 and 'title="With Sam"' in listed



def _listed(web, query):
    import re
    html = web.get('/activities?' + query).get_data(as_text=True)
    return set(re.findall(r'<a href="/activities/(\w+)">', html)), html


def test_the_lists_filter_by_who_with(done_with_sam):
    web = _web(done_with_sam)
    _, html = _listed(web, '')
    assert '<select name="with" id="f-with">' in html and '<option value="2" >Sam</option>' in html
    assert _listed(web, 'with=any')[0] == {'mine'}
    assert _listed(web, 'with=2')[0] == {'mine'}
    assert _listed(web, 'with=none')[0] == {'alone'}
    ids, html = _listed(web, 'with=any&sort=oldest')
    assert ids == {'mine'} and 'More filters · 1 on' in html and 'with=any' in html          # kept on the page's links
    assert len(_listed(web, 'with=99')[0]) == 2                                              # not one of the choices: ignored
    friends, html = _listed(web, 'rider=friends&with=1')                                     # Sam's, done with you
    assert friends == {'sams'} and '<option value="1" selected>Tom</option>' in html


def test_no_with_filter_until_something_was_done_together(done_with_sam):
    web = _web(done_with_sam)
    with done_with_sam.app_.app_context():
        d = database.get_db()
        d.execute('DELETE FROM RodeWith')
        d.commit()
    assert 'f-with' not in _listed(web, '')[1]


# ---------- their track on the map, and side by side ----------

def with_hr(streams, bpm):
    streams = dict(streams, heartrate={'data': [bpm] * len(streams['time']['data'])})
    return streams


def test_side_by_side_is_the_stretch_together_on_one_clock(app):
    meet = 7200 - 1800
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, with_hr(streams_of(loop_at, 7200), 140)))
        add(db, row('sams', START + timedelta(seconds=20), 7200,
                    streams_of(lambda t: loop_at(t + 20, shift_m=(5000 * max(0, meet - t - 20) / meet, 0)), 7200), rider=2))   # closing in
        add(db, row('alone', START + timedelta(days=2), 3600, streams_of(loop_at, 3600)))
        together.note(db, 'mine')
        db.commit()
        got = together.side_by_side(db, 'mine', 'sams')
        assert got and len(got['stretches']) == 1
        st = got['stretches'][0]
        assert meet - 300 <= st['from_s'] <= meet + 60 and st['to_s'] >= 7200 - 30   # within 150 m a little before
        assert got['clock_s'] == 10 * 3600 and got['style'] == 'speed'           # 09:00 UTC is 10:00 in London
        assert got['grid'][0] == max(0, st['from_s'] - together.EDGE_S) and len(got['grid']) <= together.SERIES_POINTS + 1
        me, sam = got['people']
        assert (me['name'], sam['name'], me['activity_id'], sam['activity_id']) == ('Alex', 'Sam', 'mine', 'sams')
        loop_mps = 2 * math.pi * 3000 / 2700
        inside = [k for k, s in enumerate(got['grid']) if meet + 60 <= s <= st['to_s'] - 60]       # Sam on the loop
        for p in (me, sam):
            assert all(abs(p['speed'][k] - loop_mps) < 0.3 for k in inside)      # the same speed at the same moments
            assert abs(p['avg_mps'] - loop_mps) < 0.3 and abs(p['dist_m'] - loop_mps * p['secs']) < 300
        assert sam['track_s'][0] == 20                                            # on the first one's clock: Sam set off 20 s later
        assert me['avg_hr'] == me['max_hr'] == 140 and set(me['hr'][k] for k in inside) == {140}
        assert sam['hr'] is None and sam['avg_hr'] is None
        assert got['people'][1]['track'] and len(me['track']) <= together.TRACK_POINTS + 1
        assert together.side_by_side(db, 'mine', 'alone') is None                 # not done together
        assert together.side_by_side(db, 'sams', 'mine')['people'][0]['name'] == 'Sam'     # from the other side, on Sam's clock


def test_side_by_side_never_shows_a_leftover(app):
    with app.app_context():
        db = database.get_db()
        add(db, row('mine', START, 7200, streams_of(loop_at, 7200)))
        add(db, row('lefts', START, 7200, streams_of(loop_at, 7200), rider=3))
        db.execute("INSERT INTO RodeWith (activityId, otherActivityId, sharedSecs, sharedM) VALUES ('mine', 'lefts', 7200, 1)")
        assert together.side_by_side(db, 'mine', 'lefts') is None


def test_the_map_draws_their_track_in_their_colour_and_the_compare_view(done_with_sam):
    from tests.page_data import page_data
    web = _web(done_with_sam)
    page = page_data(web.get('/activities/mine').get_data(as_text=True), 'rideData')
    assert page['trackColour'] == '--accent'                                       # the owner's own
    assert [(w['name'], w['colour']) for w in page['withTracks']] == [('Sam', '--c-blue')] and len(page['withTracks'][0]['coords']) > 100
    theirs = page_data(web.get('/activities/sams').get_data(as_text=True), 'rideData')
    assert theirs['trackColour'] == '--c-blue'                                     # a friend's activity: in their colour, the owner's in the accent
    assert [(w['name'], w['colour']) for w in theirs['withTracks']] == [('Tom', '--accent')]
    assert page_data(web.get('/activities/alone').get_data(as_text=True), 'rideData')['withTracks'] == []

    side = web.get('/activities/mine/together/sams')
    assert side.status_code == 200
    html = side.get_data(as_text=True)
    assert 'Together with Sam' in html and 'From 11:' in html          # 10:00 and an hour and a half
    data = page_data(html, 'togetherData')
    assert [(p['name'], p['colour']) for p in data['people']] == [('Tom', '--accent'), ('Sam', '--c-blue')]
    assert web.get('/activities/mine/together/alone').status_code == 404
    assert web.get('/activities/mine/together/nope').status_code == 404


def test_the_phone_api_gives_their_track_colour_and_side_by_side(done_with_sam):
    phone = done_with_sam
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 11
    d = phone.get('/api/v1/activities/mine', headers=phone.H).get_json()
    assert d['track_colour'] == 'accent'
    w = d['with'][0]
    assert w['colour'] == 'blue' and 100 < len(w['track']) <= 701
    theirs = phone.get('/api/v1/activities/sams', headers=phone.H).get_json()
    assert theirs['track_colour'] == 'blue' and theirs['with'][0]['colour'] == 'accent'
    got = phone.get('/api/v1/activities/mine/together/sams', headers=phone.H)
    assert got.status_code == 200
    j = got.get_json()
    assert [(p['rider'], p['own'], p['colour']) for p in j['people']] == [('Tom', True, 'accent'), ('Sam', False, 'blue')]
    assert j['style'] == 'speed' and len(j['stretches']) == 1 and len(j['people'][1]['speed']) == len(j['grid'])
    assert 'avatar' not in j['people'][0]
    assert phone.get('/api/v1/activities/mine/together/alone', headers=phone.H).status_code == 404
    assert phone.get('/api/v1/activities/mine/together/sams').status_code in (401, 403)      # the token is needed
