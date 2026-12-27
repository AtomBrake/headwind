"""Uplift days (services/uplift.py): which climbs a lift or van did and which were ridden, what counting a day as one does to its figures and
segment efforts and how it is undone, a re-import of its file, and the activity page's card. Full app, throwaway DB, made-up 1 Hz tracks."""
import json
import math

import pytest

import app as app_module
import config
import database
from services import credentials, reimport, uplift
from services import streams as _streams

LAT0, LNG0 = 50.0, -3.0
M_LAT = 1 / 111320.0
M_LNG = 1 / (111320.0 * math.cos(math.radians(LAT0)))


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


def build(legs):
    """Streams from legs, each (kind, metres up (down if negative), seconds, metres north, metres east, heart rate, cadence or None): one point a
    second, moving in a straight line. 'wait' stands still."""
    t, ll, alt, hr, cad, dist = [0], [[LAT0, LNG0]], [100.0], [90], [0], [0.0]
    y = x = 0.0
    for kind, up, secs, north, east, beat, turn in legs:
        for k in range(1, secs + 1):
            f = 1 / secs
            y += north * f
            x += east * f
            step = math.hypot(north * f, east * f)
            t.append(t[-1] + 1)
            ll.append([LAT0 + y * M_LAT, LNG0 + x * M_LNG])
            alt.append(alt[-1] + up * f)
            hr.append(beat)
            cad.append(turn or 0)
            dist.append(dist[-1] + step)
    out = {'time': {'data': t}, 'latlng': {'data': ll}, 'altitude': {'data': alt}, 'heartrate': {'data': hr}, 'distance': {'data': dist}}
    if any(cad):
        out['cadence'] = {'data': cad}
    return out


LIFT = ('lift', 300, 360, 1500, 0, 85, None)            # a van up the road: 300 m in 6 minutes (3,000 m an hour), heart rate resting
QUEUE = ('wait', 0, 300, 0, 0, 80, None)
RUN = ('run', -300, 420, -1500, 0, 150, None)            # back down the same way
PEDAL_UP = ('climb', 300, 1500, 3000, 0, 160, None)      # 300 m in 25 minutes (720 m an hour), heart rate up
RISE = ('climb', 25, 60, 200, 0, 160, None)              # a short climb mid-trail
DIP = ('run', -25, 40, 200, 0, 150, None)

UPLIFT_DAY = [QUEUE, LIFT, RUN, QUEUE, LIFT, RUN, QUEUE, LIFT, RUN]
TRAIL_RIDE = [PEDAL_UP, RISE, DIP, RISE, DIP, ('run', -300, 600, -3000, 0, 150, None)]


def add(db, aid, legs, sport='MountainBikeRide', calories=1000.0):
    s = build(legs)
    d = s['distance']['data']
    moving = sum(1 for i in range(1, len(d)) if d[i] - d[i - 1] > 0.3)
    db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, elapsedTime, averageSpeed, maxSpeed, "
               "totalElevationGain, calories, caloriesRaw, riderId) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)",
               [aid, aid, sport, '2026-08-01T10:00:00', d[-1], moving, s['time']['data'][-1], d[-1] / moving, 12.0,
                900.0 if aid != 'trail' else 350.0, calories, calories])
    _streams.save(db, aid, s)
    return s


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    a = app_module.create_app()
    with a.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        add(db, 'park', UPLIFT_DAY)
        add(db, 'trail', TRAIL_RIDE)
        db.commit()
    return a


@pytest.fixture
def client(app):
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


# ---------- which climbs were lifts ----------

def test_the_van_climbs_are_lifts_and_the_day_is_offered():
    found = uplift.climbs(build(UPLIFT_DAY), 'MountainBikeRide')
    assert [c['lift'] for c in found] == [True, True, True]
    assert all(c['why'] in ('fast', 'power', 'resting') for c in found)
    assert uplift.suggest(found, 'MountainBikeRide')


def test_a_pedalled_climb_is_ridden_and_a_short_one_mid_trail_isnt_looked_at():
    found = uplift.climbs(build(TRAIL_RIDE), 'MountainBikeRide')
    assert len(found) == 1 and not found[0]['lift']                 # the 25 m rises aren't climbs to ask about
    assert not uplift.suggest(found, 'MountainBikeRide')


def test_pedalling_says_ridden_however_fast_an_e_bike_went_up():
    fast_pedal = ('climb', 300, 700, 2500, 0, 100, 75)              # 1,540 m an hour, but the cranks turned all the way
    found = uplift.climbs(build([fast_pedal, RUN, fast_pedal, RUN]), 'EBikeRide')
    assert found and not any(c['lift'] for c in found)


def test_one_lift_is_enough_to_offer_a_ski_day_but_not_a_ride():
    found = uplift.climbs(build([QUEUE, LIFT, RUN]), 'AlpineSki')
    assert uplift.suggest(found, 'AlpineSki')
    assert not uplift.suggest(found, 'MountainBikeRide')


def test_only_outdoor_rides_and_downhill_snow_sports():
    assert uplift.applies('Ride') and uplift.applies('EBikeRide') and uplift.applies('AlpineSki') and uplift.applies('Snowboard')
    assert not uplift.applies('VirtualRide') and not uplift.applies('Run') and not uplift.applies('NordicSki')


# ---------- counting a day as an uplift day ----------

def _row(db, aid):
    return db.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()


def test_counting_it_leaves_the_lifts_out_and_saying_no_puts_the_figures_back(app):
    with app.app_context():
        db = database.get_db()
        before = dict(_row(db, 'park'))
        spans = [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(db, 'park'), 'MountainBikeRide') if c['lift']]
        uplift.apply(db, 'park', spans)
        r = _row(db, 'park')
        assert r['uplift'] == 1 and json.loads(r['upliftSpans']) == [list(s) for s in spans]
        assert r['movingTime'] == pytest.approx(3 * 420, abs=10)       # the runs alone: the lift rides were moving too, the queues weren't
        assert r['distance'] == pytest.approx(before['distance'] / 2, rel=0.02)
        assert r['totalElevationGain'] < 20                           # the day's climbing was all lifts
        assert r['averageSpeed'] == pytest.approx(r['distance'] / r['movingTime'], rel=0.001)
        assert r['calories'] < before['calories'] and r['caloriesRaw'] == r['calories']
        assert r['elapsedTime'] == before['elapsedTime']
        assert json.loads(r['upliftRaw'])['movingTime'] == before['movingTime']
        uplift.apply(db, 'park', spans)                                # again: still from the recorded figures, not twice off
        assert _row(db, 'park')['movingTime'] == r['movingTime']
        uplift.clear(db, 'park')
        r = _row(db, 'park')
        assert r['uplift'] == 0 and r['upliftRaw'] is None
        assert {c: r[c] for c in uplift.COLUMNS} == {c: before[c] for c in uplift.COLUMNS}


def test_unticking_every_lift_leaves_the_figures_as_recorded(app):
    with app.app_context():
        db = database.get_db()
        before = dict(_row(db, 'park'))
        uplift.apply(db, 'park', [])
        r = _row(db, 'park')
        assert r['uplift'] == 1 and {c: r[c] for c in uplift.COLUMNS} == {c: before[c] for c in uplift.COLUMNS}


def test_the_runs_between_the_lifts_share_a_trail_and_the_fastest_is_best():
    s = build([QUEUE, LIFT, RUN, QUEUE, LIFT, ('run', -300, 360, -1500, 0, 150, None), QUEUE, LIFT, RUN])
    spans = [(c['t0'], c['t1']) for c in uplift.climbs(s, 'Ride') if c['lift']]
    ru = uplift.runs(s, spans)
    assert len(ru['runs']) == 3 and ru['lifts'] == 3
    assert {r['trail'] for r in ru['runs']} == {'A'}
    assert [r['best'] for r in ru['runs']] == [False, True, False]
    assert ru['drop_m'] == pytest.approx(900, abs=30)


BOW = [('run', -150, 210, -750, 150, 150, None), ('run', -150, 210, -750, -150, 150, None)]   # off the same lift to the same bottom, 150 m east


def test_two_trails_off_one_lift_to_one_bottom_are_two_lines():
    s = build([QUEUE, LIFT, RUN, QUEUE, LIFT, *BOW, QUEUE, LIFT, RUN])
    spans = [(c['t0'], c['t1']) for c in uplift.climbs(s, 'Ride') if c['lift']]
    ru = uplift.runs(s, spans)
    assert [r['trail'] for r in ru['runs']] == ['A', None, 'A']               # the same ends, as all three have, aren't enough
    assert all(r['i0'] < r['i1'] and s['time']['data'][r['i1']] - s['time']['data'][r['i0']] <= r['secs'] + 2 for r in ru['runs'])


def test_a_run_that_rode_a_segment_takes_its_name_and_so_do_the_others_down_its_line():
    s = build([QUEUE, LIFT, RUN, QUEUE, LIFT, RUN, QUEUE, LIFT, *BOW])
    spans = [(c['t0'], c['t1']) for c in uplift.climbs(s, 'Ride') if c['lift']]
    second = uplift.runs(s, spans)['runs'][1]
    t = s['time']['data']
    efforts = [{'segmentId': 7, 'name': 'Dyna-Mo', 'distanceM': 1400.0, 'startSecs': t[second['i0']] + 10, 'elapsedSecs': 380},
               {'segmentId': 8, 'name': 'Jump line', 'distanceM': 300.0, 'startSecs': t[second['i0']] + 20, 'elapsedSecs': 80}]
    ru = uplift.runs(s, spans, efforts)
    assert [(r['trail'], r['segment']) for r in ru['runs']] == [('Dyna-Mo', 7), ('Dyna-Mo', 7), (None, None)]   # not after a short one in it
    assert [r['best'] for r in ru['runs']] == [False, True, False]            # by the segment's time, the one run that has one


def test_a_segment_on_the_lift_line_isnt_timed_on_an_uplift_day(app):
    from services import segments
    with app.app_context():
        db = database.get_db()
        ll = _streams.load(db, 'park')['latlng']['data']
        up = ll[400:600]                                               # part of the first lift: a road the van took, and riders race up
        db.execute('INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, polyline, sport) VALUES (?,?,?,?,?,?,?,?)',
                   ['Van road', *up[0], *up[-1], 830.0, json.dumps(up), 'ride'])
        segments.rescan_activity(db, 'park')
        assert db.execute("SELECT COUNT(*) FROM SegmentEffort WHERE activityId='park'").fetchone()[0] == 3
        spans = [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(db, 'park'), 'Ride') if c['lift']]
        uplift.apply(db, 'park', spans)
        assert db.execute("SELECT COUNT(*) FROM SegmentEffort WHERE activityId='park'").fetchone()[0] == 0
        uplift.clear(db, 'park')
        assert db.execute("SELECT COUNT(*) FROM SegmentEffort WHERE activityId='park'").fetchone()[0] == 3


def test_a_reimport_compares_the_file_with_the_figures_as_recorded(app):
    with app.app_context():
        db = database.get_db()
        before = dict(_row(db, 'park'))
        spans = [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(db, 'park'), 'Ride') if c['lift']]
        uplift.apply(db, 'park', spans)
        saved = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', ['park']).fetchone()
        assert reimport.differences(saved, {c: before[c] for c in ('distance', 'movingTime', 'elapsedTime', 'totalElevationGain')}) == []


def test_new_figures_written_over_an_uplift_day_are_its_recorded_ones(app):
    with app.app_context():
        db = database.get_db()
        spans = [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(db, 'park'), 'Ride') if c['lift']]
        uplift.apply(db, 'park', spans)
        was = _row(db, 'park')['movingTime']
        db.execute("UPDATE Activity SET movingTime=movingTime*2 WHERE id='park'")       # a repair's figure: as recorded, lifts and all
        recorded = json.loads(_row(db, 'park')['upliftRaw'])['movingTime'] * 2
        db.execute("UPDATE Activity SET movingTime=? WHERE id='park'", [recorded])
        uplift.refresh(db, 'park', ['movingTime'])
        r = _row(db, 'park')
        assert json.loads(r['upliftRaw'])['movingTime'] == recorded
        assert r['movingTime'] == was                                  # the track's, off the lifts, whatever was recorded
        db.execute("UPDATE Activity SET movingTime=? WHERE id='park'", [was // 2])
        uplift.refresh(db, 'park', ['movingTime'])
        assert _row(db, 'park')['movingTime'] == was // 2              # but never more than was recorded


def test_changing_it_to_a_walk_puts_the_figures_back_first(app):
    from services import convert
    with app.app_context():
        db = database.get_db()
        before = dict(_row(db, 'park'))
        uplift.apply(db, 'park', [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(db, 'park'), 'Ride') if c['lift']])
        convert.change_sport(db, None, 'park', 'Walk')
        r = _row(db, 'park')
        assert r['uplift'] is None and r['movingTime'] == before['movingTime'] and r['distance'] == before['distance']


# ---------- the activity page ----------

COUNT = '/activities/park/checks/uplift/uplift'        # the uplift check's answers (routes/checks.answer)
KEEP = '/activities/park/checks/uplift/keep'


def test_the_page_offers_it_then_shows_the_runs_and_the_lifts(client, app):
    page = client.get('/activities/park').get_data(as_text=True)          # worked out as the page asks: no pass has run yet
    card = page[page.index('id="checksCard"'):]
    assert 'id="check-uplift"' in card and 'This looks like an uplift day' in card and 'Count it as an uplift day' in card
    assert 'form="answer-uplift-uplift"' in card and 'id="answer-uplift-uplift"' in card and 'Select the lifts yourself' in card
    assert page.index('id="checksCard"') < page.index('id="typeCard"')     # asked at the top, with the other warnings
    assert 'id="upliftCard"' not in page                                   # not asked twice
    r = client.post(COUNT)
    assert r.status_code == 302 and r.headers['Location'].endswith('/activities/park#upliftCard')
    page = client.get('/activities/park').get_data(as_text=True)
    assert 'Uplift day' in page and 'upliftRuns' in page and 'Not an uplift day' in page and 'id="check-uplift"' not in page
    assert page.index('id="upliftCard"') > page.index('id="typeCard"')     # counted: the runs, further down
    assert 'Counted as an uplift day, without the lifts' in page[page.index('id="changesCard"'):]
    with app.app_context():
        assert _row(database.get_db(), 'park')['uplift'] == 1
    client.post(KEEP)
    page = client.get('/activities/park').get_data(as_text=True)
    assert 'This looks like an uplift day' not in page and 'A bike park or uplift day?' in page     # not offered again, but still there to tick
    with app.app_context():
        assert _row(database.get_db(), 'park')['uplift'] == 0


def test_the_athlete_picks_the_lifts(client, app):
    with app.app_context():
        found = uplift.climbs(_streams.load(database.get_db(), 'park'), 'Ride')
    first = found[0]
    client.post(COUNT, data={'input': ['', f"{first['t0']}-{first['t1']}"]})      # the form's empty one, and the one tick
    with app.app_context():
        r = _row(database.get_db(), 'park')
        assert r['uplift'] == 1 and json.loads(r['upliftSpans']) == [[first['t0'], first['t1']]]
    client.post(COUNT, data={'input': ''})                                     # every lift unticked: counted, with none
    with app.app_context():
        r = _row(database.get_db(), 'park')
        assert r['uplift'] == 1 and json.loads(r['upliftSpans']) == [] and r['distance'] == json.loads(r['upliftRaw'])['distance']
    r = client.post(COUNT, data={'input': 'up-down'})                          # an input that makes no sense: said on the page
    assert r.status_code == 302 and r.headers['Location'].endswith('#checksCard')
    with client.session_transaction() as sess:
        assert any(kind == 'error' for kind, _ in sess.pop('_flashes'))


def test_the_dashboard_lists_the_ones_to_check(client, app):
    from services import checks
    from services.checks import uplift as check
    with app.app_context():
        assert checks.counts(database.get_db(), 1) == []                    # not worked out yet: nothing to say
        check.fill(database.get_db())
        assert [(c['kind'], c['n']) for c in checks.counts(database.get_db(), 1)] == [('uplift', 1)]
        assert checks.counts(database.get_db(), 2) == []
    page = client.get('/dashboard').get_data(as_text=True)
    card = page[page.index('id="notices"'):]
    assert 'data-key="check:uplift"' in card and '1 activity climbed at the speed of a lift or a van' in card and 'check=uplift' in card
    assert 'upliftCheck' not in page and 'Uplift days to check' not in page
    client.post(KEEP)
    assert 'id="notices"' not in client.get('/dashboard').get_data(as_text=True)


def test_a_trail_ride_isnt_offered_but_can_be_ticked(client):
    page = client.get('/activities/trail').get_data(as_text=True)
    assert 'This looks like an uplift day' not in page and 'A bike park or uplift day?' in page


def test_the_runs_offer_a_segment_and_one_made_names_them(client, app):
    client.post(COUNT)
    page = client.get('/activities/park').get_data(as_text=True)
    assert page.count('data-click="segmentFromRun(') == 3
    from services import segments
    with app.app_context():
        db = database.get_db()
        s = _streams.load(db, 'park')
        first = uplift.runs(s, uplift.spans_of(db, 'park'))['runs'][0]
        line = s['latlng']['data'][first['i0']:first['i1'] + 1]
        db.execute('INSERT INTO Segment (name, startLat, startLng, endLat, endLng, distanceM, polyline, sport) VALUES (?,?,?,?,?,?,?,?)',
                   ['Back down', *line[0], *line[-1], 1500.0, json.dumps(line), 'ride'])
        sid = db.execute('SELECT last_insert_rowid()').fetchone()[0]
        segments.rescan_activity(db, 'park')
        db.commit()
    page = client.get('/activities/park').get_data(as_text=True)
    runs = page.split('data-sort-name="upliftRuns"')[1].split('</table>')[0]         # the segment table further down links to it too
    assert runs.count(f'href="/segments/{sid}">Back down</a>') == 3 and 'segmentFromRun(' not in page


def test_many_are_counted_as_uplift_days_from_a_list_and_back(client, app):
    r = client.post('/activities/bulk', data={'action': 'uplift', 'uplift': '1', 'id': ['park', 'trail'], 'back': '/activities'})
    assert r.status_code == 302
    with client.session_transaction() as sess:
        said = dict(sess['_flashes'])['success']
    assert said.startswith('Marked 1 activity as uplift days.') and "1 had no climb that looks like a lift" in said
    with app.app_context():
        db = database.get_db()
        park = _row(db, 'park')
        assert park['uplift'] == 1 and len(json.loads(park['upliftSpans'])) == 3 and park['distance'] < json.loads(park['upliftRaw'])['distance']
        assert _row(db, 'trail')['uplift'] is None
        db.execute("UPDATE Activity SET upliftSpans='[[0, 1]]' WHERE id='park'")       # the athlete's own lifts: counting it again keeps them
        db.commit()
    client.post('/activities/bulk', data={'action': 'uplift', 'uplift': '1', 'id': ['park']})
    with app.app_context():
        assert json.loads(_row(database.get_db(), 'park')['upliftSpans']) == [[0, 1]]
    client.post('/activities/bulk', data={'action': 'uplift', 'uplift': '0', 'id': ['park', 'trail']})
    with app.app_context():
        db = database.get_db()
        assert _row(db, 'park')['uplift'] == 0 and _row(db, 'park')['upliftRaw'] is None and _row(db, 'trail')['uplift'] == 0


def test_the_list_bar_offers_it(client):
    page = client.get('/activities').get_data(as_text=True)
    assert '<select name="uplift"' in page


# ---------- finding them on the activity lists ----------

def _listed(client, query):
    import re
    html = client.get('/activities?' + query).get_data(as_text=True)
    return set(re.findall(r'<a href="/activities/(\w+)">', html)), html


def test_the_list_finds_the_days_that_might_be_uplift_days_then_the_counted_ones(client, app):
    ids, html = _listed(client, 'check=uplift')                      # worked out as the list asked: no pass has run yet
    assert ids == {'park'} and 'still examines' not in html and "These are rides and ski days with climbs" in html
    assert _listed(client, 'uplift=yes')[0] == set()
    client.post(COUNT)
    ids, html = _listed(client, 'uplift=yes')
    assert ids == {'park'} and 'act-tag uplift' in html
    assert _listed(client, 'check=uplift')[0] == set()               # answered: no longer a question
    assert _listed(client, 'check=fixed')[0] == {'park'}
    client.post(KEEP)
    assert _listed(client, 'check=uplift')[0] == set() and _listed(client, 'uplift=yes')[0] == set()
    assert _listed(client, 'check=kept')[0] == {'park'}


def test_the_old_link_goes_to_the_new_filter(client):
    r = client.get('/activities?uplift=maybe&sort=distance')
    assert r.status_code == 302 and r.headers['Location'].endswith('/activities?check=uplift&sort=distance')
    r = client.get('/dashboard?uplift=maybe')
    assert r.status_code == 302 and r.headers['Location'].endswith('/dashboard?check=uplift')
    assert client.get('/activities?uplift=yes').status_code == 200                # a kind of activity, not a question: it stays


def _check(db, aid):
    from services import checks
    r = checks.row(db, aid, 'uplift')
    return r and (r['status'], r['version'] is not None)


def test_a_day_is_worked_out_again_when_the_track_or_the_sport_changes(app):
    from services import checks
    from services.checks import uplift as check
    with app.app_context():
        db = database.get_db()
        assert check.fill(db) == 0 and check.missing(db) == 0
        maybe = lambda: {r[0] for r in db.execute(f"SELECT a.id FROM Activity a WHERE {checks.open_sql('a', 'uplift')}")}
        assert maybe() == {'park'} and _check(db, 'trail') == ('fine', True)
        _streams.save(db, 'park', build(TRAIL_RIDE))                 # new streams: stale, so not asked until worked out again
        assert _check(db, 'park') == ('open', False) and maybe() == set() and check.missing(db) == 1
        check.fill(db)
        assert maybe() == set() and _check(db, 'park') == ('fine', True)
        _streams.save(db, 'park', build([QUEUE, LIFT, RUN]))         # one lift: not a ride's uplift day, but a ski day's
        check.fill(db)
        assert maybe() == set()
        db.execute("UPDATE Activity SET sportType='AlpineSki' WHERE id='park'")
        assert maybe() == set() and check.missing(db) == 1           # worked out for another sport: doesn't count until made again
        check.fill(db)
        assert maybe() == {'park'}
        db.execute("UPDATE Activity SET sportType='Run' WHERE id='park'")
        assert check.missing(db) == 0
        check.fill(db)
        assert _check(db, 'park') is None                            # a run has no uplift days to ask about
        check.answer(db, 'trail', 1, 'keep')                         # an answer stands whatever the track does next
        _streams.save(db, 'trail', build(UPLIFT_DAY))
        check.fill(db)
        assert _check(db, 'trail') == ('kept', True)


def test_a_new_version_works_every_unanswered_day_out_again(app, monkeypatch):
    from services import checks
    from services.checks import uplift as check
    with app.app_context():
        db = database.get_db()
        check.fill(db)
        check.answer(db, 'trail', 1, 'keep')
        monkeypatch.setattr(check, 'VERSION', 2)
        checks.ensure_schema(db)                                     # at the next start
        assert _check(db, 'park') == ('open', False) and _check(db, 'trail') == ('kept', True)
        assert check.missing(db) == 1 and check.fill(db) == 0 and _check(db, 'park') == ('open', True)


def test_a_list_that_cant_wait_for_every_day_says_so(client, app, monkeypatch):
    from routes import dashboard
    monkeypatch.setattr(dashboard, 'UPLIFT_WAIT_S', 0)
    ids, html = _listed(client, 'check=uplift')
    assert ids == set() and 'Headwind still examines 2 more activities' in html


def test_a_new_activity_is_looked_at_as_it_arrives(app):
    from services import checks, ingest
    with app.app_context():
        db = database.get_db()
        add(db, 'park2', UPLIFT_DAY)
        ingest.after_ride_added(db, 'park2')
        r = checks.row(db, 'park2', 'uplift')
        assert r['status'] == 'open' and [c['lift'] for c in r['detail']['climbs']] == [True, True, True]


# ---------- a device that paused on the lifts ----------

def _paused_day(db, aid='paused', moving=None, sport='MountainBikeRide'):
    """The uplift day from a device that stopped its timer on each lift: one long step from the bottom to the top, slow enough to look like
    moving, and none of it in the recorded moving time, climb or calories. Returns its lifts."""
    s = build([QUEUE, *[('lift', 300, 1800, 1500, 0, 85, None), RUN, QUEUE] * 3])
    t = s['time']['data']
    lifts = [(300 + 2520 * k, 2100 + 2520 * k) for k in range(3)]
    keep = [i for i, x in enumerate(t) if not any(a < x < b for a, b in lifts)]
    s = {k: {'data': [v['data'][i] for i in keep]} for k, v in s.items()}
    s['velocity_smooth'] = {'data': [4.0 if h == 150 else 0.0 for h in s['heartrate']['data']]}
    dist, moving = s['distance']['data'][-1], moving or 3 * 420 + 60          # a minute of pushing round the queues that the track doesn't show
    db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, elapsedTime, averageSpeed, maxSpeed, "
               "totalElevationGain, calories, caloriesRaw, riderId) VALUES (?,?,?,?,?,?,?,?,4.0,30.0,900.0,900.0,1)",
               [aid, aid, sport, '2026-08-02T10:00:00', dist, moving, t[-1], dist / moving])
    _streams.save(db, aid, s)
    return lifts


@pytest.mark.parametrize('sport', ['MountainBikeRide', 'AlpineSki'])
def test_lifts_the_device_paused_on_dont_come_off_twice(app, sport):
    with app.app_context():
        db = database.get_db()
        lifts = _paused_day(db, sport=sport)
        uplift.apply(db, 'paused', lifts)
        r = _row(db, 'paused')
        assert r['movingTime'] == pytest.approx(3 * 420, abs=5)                # the runs, and never more than the track has off the lifts
        assert r['distance'] == pytest.approx(3 * 1500, rel=0.01)              # the distance did count the lifts
        assert r['averageSpeed'] == pytest.approx(1500 / 420, rel=0.01) and r['averageSpeed'] < r['maxSpeed']
        assert r['totalElevationGain'] == 30 and r['calories'] == pytest.approx(900, rel=0.01)       # neither had the lifts in it


def test_a_device_that_counted_the_long_steps_still_loses_them(app):
    with app.app_context():
        db = database.get_db()
        lifts = _paused_day(db, moving=3 * (420 + 1800))                       # no fix on the lifts, but its timer ran on
        uplift.apply(db, 'paused', lifts)
        assert _row(db, 'paused')['movingTime'] == pytest.approx(3 * 420, abs=5)


def test_a_climb_counted_across_the_pauses_loses_the_lifts(app):
    with app.app_context():
        db = database.get_db()
        lifts = _paused_day(db)
        db.execute("UPDATE Activity SET totalElevationGain=900 WHERE id='paused'")        # the timer paused, but the climb has the lifts
        uplift.apply(db, 'paused', lifts)
        r = _row(db, 'paused')
        assert r['totalElevationGain'] < 60 and r['movingTime'] == pytest.approx(3 * 420, abs=5)


def test_a_long_step_off_the_lifts_counts_in_the_time_as_in_the_distance():
    s = build([QUEUE, LIFT, RUN, QUEUE, LIFT, RUN])
    t = s['time']['data']
    spans = [(c['t0'], c['t1']) for c in uplift.climbs(s, 'Ride') if c['lift']]
    raw = {'distance': s['distance']['data'][-1], 'movingTime': 2 * 420}
    want = uplift.shares(s, spans, raw)['moving_secs']
    s = {k: {'data': [x for i, x in enumerate(v['data']) if not 700 < t[i] < 800]} for k, v in s.items()}      # the fix lost on the first run
    assert uplift.shares(s, spans, raw)['moving_secs'] == pytest.approx(want, abs=2)


def test_a_track_with_only_part_of_the_day_doesnt_give_the_moving_time(app):
    with app.app_context():
        db = database.get_db()
        spans = [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(db, 'park'), 'MountainBikeRide') if c['lift']]
        db.execute("UPDATE Activity SET distance=distance*2, movingTime=movingTime*2 WHERE id='park'")
        uplift.apply(db, 'park', spans)
        assert _row(db, 'park')['movingTime'] == pytest.approx(2 * 3 * 420, abs=10)        # its share of the recorded time, as before


def test_uplift_days_counted_before_are_put_right_once(app, monkeypatch):
    from services import checks
    from services.checks import uplift as check
    with app.app_context():
        db = database.get_db()
        lifts = _paused_day(db)
        db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
        db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
        _paused_day(db, 'sams')
        now = uplift.shares
        monkeypatch.setattr(uplift, 'shares', lambda streams, spans, raw=None: now(streams, spans))      # as they were counted before
        for aid in ('paused', 'sams', 'park'):
            check.count(db, aid, lifts if aid != 'park' else None)
        db.execute("UPDATE Activity SET riderId=2 WHERE id='sams'")
        monkeypatch.setattr(uplift, 'shares', now)
        old = {aid: dict(_row(db, aid)) for aid in ('paused', 'sams', 'park')}
        assert old['paused']['averageSpeed'] > old['paused']['maxSpeed']       # the fault
        db.execute('UPDATE Settings SET upliftTraceDone=0')
        assert [f[0] for f in uplift.repair_trace(db)['fixed']] == ['paused']
        r = _row(db, 'paused')
        assert r['movingTime'] == pytest.approx(3 * 420, abs=5) and r['averageSpeed'] < r['maxSpeed']
        assert r['upliftRaw'] == old['paused']['upliftRaw'] and r['upliftSpans'] == old['paused']['upliftSpans']
        for aid in ('sams', 'park'):                                           # a friend's; one that the track agrees with
            assert {c: _row(db, aid)[c] for c in uplift.COLUMNS} == {c: old[aid][c] for c in uplift.COLUMNS}
        after = db.execute("SELECT after FROM ActivityChange WHERE activityId='paused' AND kind='uplift'").fetchall()
        assert len(after) == 1 and json.loads(after[0][0])['movingTime'] == r['movingTime']
        assert uplift.repair_trace(db) == {'ran': False}
        check.answer(db, 'paused', 1, 'undo')
        assert _row(db, 'paused')['movingTime'] == 3 * 420 + 60 and checks.row(db, 'paused', 'uplift')['status'] == 'open'


def test_the_step_marks_an_empty_database_done(app):
    with app.app_context():
        db = database.get_db()
        assert database.STEPS[81] == (database._step_82, False)
        db.execute('UPDATE Settings SET upliftTraceDone=0')
        database._step_82(db)
        assert db.execute('SELECT upliftTraceDone FROM Settings').fetchone()[0] == 0       # there are activities to look at
        db.execute('DELETE FROM Activity')
        database._step_82(db)
        assert db.execute('SELECT upliftTraceDone FROM Settings').fetchone()[0] == 1
