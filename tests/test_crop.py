"""Cropping the start or end off an activity (services/crop.py): what is left and its figures, the undo, what stands on it (checks, imports, other
recordings), the page, and "looks wrong"'s Crop off the last ..."""
import json

import pytest

import database
from services import checks, crop, duplicates, reimport
from services import streams as stream_store
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)
from tests.test_uplift import add, app, client  # noqa: F401  (a fixture)

M = 1 / 111195            # a metre of latitude, in degrees


def walk(car_s=25, secs=1500, still=0):
    """A walk at 1.5 m/s, then `still` seconds standing, then `car_s` seconds in a car at 21 m/s, the distance counting it all."""
    v = [1.5] * secs + [0.0] * still + [21.0] * car_s
    d = [0.0]
    for x in v[1:]:
        d.append(round(d[-1] + x, 1))
    n = len(v)
    return {'time': {'data': list(range(n))}, 'distance': {'data': d}, 'velocity_smooth': {'data': v},
            'latlng': {'data': [[51 + x * M, -1.0] for x in d]}, 'altitude': {'data': [100 + min(i, 1000) * 0.1 for i in range(n)]},
            'heartrate': {'data': [110] * (n - car_s) + [90] * car_s}}


def save(d, aid, s, sport='Walk', start='2026-03-01T09:00:00', laps=None, **cols):
    dist, secs = s['distance']['data'][-1], s['time']['data'][-1]
    row = {'id': aid, 'name': aid, 'sportType': sport, 'riderId': 1, 'startDate': start, 'startDateLocal': start, 'distance': dist, 'movingTime': secs,
           'elapsedTime': secs, 'averageSpeed': dist / secs, 'maxSpeed': max(s['velocity_smooth']['data']), 'totalElevationGain': 100.0,
           'averageHeartrate': 109.7, 'maxHeartrate': 110, 'calories': 300.0, 'caloriesRaw': 300.0, 'startLat': 51, 'startLng': -1.0, 'laps': laps,
           'source': 'file', **cols}
    d.execute(f"INSERT INTO Activity ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    stream_store.save(d, aid, s)
    from services import sanity
    sanity.flag(d, aid)
    d.commit()


def get(d, aid):
    return dict(d.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone())


SAME = lambda r: {k: v for k, v in r.items() if k != 'updatedAt'}


@pytest.fixture
def db(app):
    with app.app_context():
        yield database.get_db()


def test_the_end_and_the_start_are_cut_off_and_come_back(db):
    s = walk()
    save(db, 'w', s, weatherSummary='Rain', weatherTempC=9)
    before = get(db, 'w')
    crop.apply(db, 'w', 60, 1499)
    now, st = get(db, 'w'), stream_store.load(db, 'w')
    assert now['startDateLocal'] == now['startDate'] == '2026-03-01T09:01:00' and now['elapsedTime'] == 1439
    assert now['distance'] == pytest.approx(1439 * 1.5, abs=1) and now['maxSpeed'] == 1.5 and now['averageSpeed'] == pytest.approx(1.5, abs=.01)
    assert now['movingTime'] == pytest.approx(1439, abs=2)
    assert now['totalElevationGain'] == pytest.approx(94, abs=1) and 280 < now['calories'] < 295 and now['averageHeartrate'] == pytest.approx(110, abs=.2)
    assert st['time']['data'][0] == 0 and st['distance']['data'][0] == 0 and {len(x['data']) for x in st.values()} == {1440}
    assert now['startLat'] == st['latlng']['data'][0][0] > 51 and now['weatherSummary'] == 'Rain'      # the same hour: the same weather
    (h,) = checks.history(db, 'w')
    assert h['what'] == 'Cropped: the first 1:00 and the last 0:25 removed, with the recording kept' and h['can_undo'] and h['byAthlete']
    checks.undo(db, 'w', 1, h['id'])
    assert SAME(get(db, 'w')) == SAME(before) and stream_store.load(db, 'w') == s
    assert not db.execute('SELECT 1 FROM ActivityCrop').fetchone() and not checks.history(db, 'w')[0]['can_undo']


def test_twice_undone_newest_first(db):
    s = walk()
    save(db, 'w', s)
    before = get(db, 'w')
    crop.apply(db, 'w', 0, 1499)
    once = get(db, 'w')
    crop.apply(db, 'w', 100, 1499)
    new, old = checks.history(db, 'w')
    assert new['can_undo'] and not old['can_undo']
    with pytest.raises(checks.NotWaiting):
        checks.undo(db, 'w', 1, old['id'])
    checks.undo(db, 'w', 1, new['id'])
    assert SAME(get(db, 'w')) == SAME(once)
    checks.undo(db, 'w', 1, old['id'])
    assert SAME(get(db, 'w')) == SAME(before) and stream_store.load(db, 'w') == s


def test_standing_still_at_the_end_keeps_the_moving_time(db):
    save(db, 'w', walk(car_s=0, still=3600), movingTime=1500)
    crop.apply(db, 'w', 0, 1500)
    now = get(db, 'w')
    assert (now['movingTime'], now['elapsedTime'], now['calories']) == (1500, 1500, 300)


def test_what_cannot_be_cropped_says_why(db):
    save(db, 'w', walk())
    for a, b in ((0, 5000), (0, 5), (900, 800)):
        with pytest.raises(crop.CantCrop):
            crop.apply(db, 'w', a, b)
    s = walk()
    s['latlng']['data'] = s['latlng']['data'][:-5]
    save(db, 'odd', s)
    save(db, 'lifts', walk(), sport='Ride', uplift=1)
    for aid, word in (('odd', 'do not agree'), ('lifts', 'uplift day')):
        with pytest.raises(crop.CantCrop, match=word):
            crop.apply(db, aid, 0, 1000)
    assert not db.execute('SELECT 1 FROM ActivityCrop').fetchone() and not checks.history(db, 'w')


def test_laps_are_cut_with_it(db):
    laps = json.dumps({'laps': [{'t': 0, 'secs': 500, 'dist': 750, 'hr': 110}, {'t': 500, 'secs': 500, 'dist': 750}, {'t': 1000, 'secs': 524, 'dist': 1275}]})
    save(db, 'w', walk(), laps=laps)
    crop.apply(db, 'w', 100, 1499)
    got = json.loads(get(db, 'w')['laps'])['laps']
    assert [(x['t'], round(x['secs'])) for x in got] == [(0, 400), (400, 500), (900, 499)]
    assert got[0]['dist'] == pytest.approx(600, abs=3) and got[2]['dist'] == pytest.approx(748, abs=3) and got[1] == {'t': 400, 'secs': 500, 'dist': 750}


def test_its_bin_and_id_take_the_recording_along(db):
    save(db, 'w', walk())
    crop.apply(db, 'w', 0, 1499)
    db.execute("UPDATE Activity SET id='w2' WHERE id='w'")
    assert db.execute('SELECT activityId FROM ActivityCrop').fetchone()[0] == 'w2'
    assert checks.history(db, 'w2')[0]['can_undo']
    duplicates.delete_activity(db, 'w2')
    checks.prune(db)
    assert db.execute('SELECT COUNT(*) FROM ActivityCrop').fetchone()[0] == 1
    db.execute("DELETE FROM ActivityDuplicate WHERE id='w2'")
    checks.prune(db)
    assert db.execute('SELECT COUNT(*) FROM ActivityCrop').fetchone()[0] == 0


# ---------- what stands on it ----------

def test_an_earlier_fix_waits_for_the_crop(db):
    s = walk()
    s['velocity_smooth']['data'][700] = 40.0                        # a spike the distance never counted
    save(db, 'w', s)
    db.execute("UPDATE Activity SET maxSpeed=40 WHERE id='w'")
    s2 = walk(car_s=0)
    s2['velocity_smooth']['data'][700] = 40.0
    save(db, 'x', s2)
    checks.answer(db, 'x', 1, 'looks_wrong', 'spike')
    assert [f['kind'] for f in checks.findings(db, 'x', 1) if f['can_revert']] == ['looks_wrong']
    crop.apply(db, 'x', 0, 1200)
    assert not [f for f in checks.findings(db, 'x', 1) if f['can_revert']]
    with pytest.raises(checks.NotWaiting, match='later change'):
        checks.answer(db, 'x', 1, 'looks_wrong', 'undo')
    checks.undo(db, 'x', 1, checks.history(db, 'x')[0]['id'])
    checks.answer(db, 'x', 1, 'looks_wrong', 'undo')
    assert get(db, 'x')['maxSpeed'] == 40.0 and stream_store.load(db, 'x') == s2


def test_a_climb_check_is_made_again_and_an_answered_one_follows(db):
    save(db, 'w', walk())
    checks.save(db, 'w', 'climb', 'open', {'reasons': ['gain'], 'stretches': []})
    crop.apply(db, 'w', 0, 1499)
    assert checks.row(db, 'w', 'climb') is None
    checks.undo(db, 'w', 1, checks.history(db, 'w')[0]['id'])
    assert checks.row(db, 'w', 'climb')['status'] == 'open'
    checks.save(db, 'w', 'climb', 'kept', {'stretches': [{'start_m': 0, 'end_m': 100}, {'start_m': 600, 'end_m': 5000}]})
    crop.apply(db, 'w', 200, 1499)
    r = checks.row(db, 'w', 'climb')
    assert r['status'] == 'kept' and r['detail']['stretches'] == [{'start_m': 300.0, 'end_m': pytest.approx(1948.5, abs=1)}]


def _act(aid, s, start='2026-03-01T09:00:00'):
    return {'id': aid, 'name': aid, 'sportType': 'Walk', 'startDate': start, 'startDateLocal': start, 'distance': s['distance']['data'][-1],
            'movingTime': s['time']['data'][-1], 'elapsedTime': s['time']['data'][-1], 'totalElevationGain': 100.0, 'streams': json.dumps(s)}


def test_the_file_coming_in_again_leaves_the_crop(db):
    s = walk(car_s=600)
    save(db, 'w', s)
    crop.apply(db, 'w', 300, 1499)
    now = get(db, 'w')
    assert reimport.propose(db, db.execute("SELECT * FROM Activity WHERE id='w'").fetchone(), _act('w', s), 'file') is False
    assert SAME(get(db, 'w')) == SAME(now)
    save(db, 'whole', s, start='2026-04-01T09:00:00')
    act = _act('whole', s, '2026-04-01T09:00:00')
    act['distance'] *= 1.5                                           # offered, then cropped here while it waits
    assert reimport.propose(db, db.execute("SELECT * FROM Activity WHERE id='whole'").fetchone(), act, 'file')
    crop.apply(db, 'whole', 0, 1499)
    reimport.resolve(db, 'whole', 'replace')
    assert get(db, 'whole')['elapsedTime'] == 1499 and len(stream_store.load(db, 'whole')['time']['data']) == 1500


def test_another_recording_of_it_is_set_aside_behind_the_cropped_one(db):
    s = walk(car_s=1200)
    save(db, 'w', s)
    crop.apply(db, 'w', 0, 700)
    save(db, 'strava', s, averageWatts=150)                          # the whole of it, and better
    got = duplicates.resolve(db, 'strava')
    assert got['kept'] == 'w' and 'you cropped it here' in got['reason']
    assert duplicates.recheck_parked(db, 'w') == []


# ---------- "looks wrong" ----------

def test_a_drive_home_is_offered_to_crop(db):
    save(db, 'w', walk())
    (f,) = [x for x in checks.findings(db, 'w', 1) if x['kind'] == 'looks_wrong']
    assert [a['id'] for a in f['answers']] == ['crop', 'keep'] and f['answers'][0]['label'] == 'Crop off the last 0:25'
    assert "The problem is at the end, thus you can crop the last 0:25" in f['text'] and f['looks_wrong']['crop']['end_s'] == 1499
    checks.answer(db, 'w', 1, 'looks_wrong', 'crop')
    r = checks.row(db, 'w', 'looks_wrong')
    assert (r['status'], r['answer']) == ('fixed', 'crop') and get(db, 'w')['flagReason'] is None and get(db, 'w')['maxSpeed'] == 1.5
    checks.undo(db, 'w', 1, checks.history(db, 'w')[0]['id'])
    assert checks.row(db, 'w', 'looks_wrong')['status'] == 'open' and get(db, 'w')['flagReason']


def test_a_drive_in_the_middle_is_not(db):
    s = walk(car_s=0, secs=6000)
    for i in range(3000, 3060):
        s['velocity_smooth']['data'][i] = 21.0
    d = 0
    for i, v in enumerate(s['velocity_smooth']['data']):
        d += v if i else 0
        s['distance']['data'][i] = round(d, 1)
        s['latlng']['data'][i] = [51 + d * M, -1.0]
    save(db, 'w', s)
    (f,) = [x for x in checks.findings(db, 'w', 1) if x['kind'] == 'looks_wrong']
    assert 'crop' not in [a['id'] for a in f['answers']] and f['looks_wrong']['crop'] is None
    with pytest.raises(checks.NotWaiting):
        checks.answer(db, 'w', 1, 'looks_wrong', 'crop')


def test_the_apps_can_answer_it(app, phone):  # noqa: F811
    with phone.application.app_context():
        save(database.get_db(), 'w', walk())
    r = phone.post('/api/v1/activities/w/findings/looks_wrong/crop', headers=phone.H, json={})
    assert r.status_code == 200, r.get_json()
    with phone.application.app_context():
        assert get(database.get_db(), 'w')['elapsedTime'] == 1499


def test_the_apps_choose_where_to_crop(phone):  # noqa: F811
    """GET and POST /api/v1/activities/<id>/crop (api 25): what the screen draws, the crop, and its undo in changes."""
    with phone.application.app_context():
        d = database.get_db()
        save(d, 'w', walk())
        save(d, 'sams', walk(), riderId=2)
        d.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance) VALUES ('typed', 'typed', 'Walk', 1, '2026-02-01T09:00:00', 5000)")
        d.commit()
    ask = lambda path, **kw: phone.open(f'/api/v1/{path}', headers=phone.H, **kw)
    cut = lambda aid, **body: ask(f'activities/{aid}/crop', method='POST', json=body)
    assert ask('ping').get_json()['api'] >= 25
    assert ask('activities/w').get_json()['can_crop'] is True and ask('activities/typed').get_json()['can_crop'] is False
    page = ask('activities/w/crop').get_json()
    assert (page['start'], page['end'], page['first'], page['last'], page['min_s'], page['clock_s']) == (0, 1524, 0, 1524, crop.MIN_S, 9 * 3600)
    assert len(page['t']) == len(page['ll']) == len(page['d']) == len(page['v']) <= 1501 and page['t'][-1] == 1524

    assert ask('activities/sams/crop').status_code == 404 and cut('sams', start=0, end=1499, last=1524).status_code == 404
    r = ask('activities/typed/crop')
    assert r.status_code == 409 and r.get_json()['error'] == 'This activity has no recording to crop.'
    for bad in ({'start': 0, 'end': 1499}, {'start': 'x', 'end': 1499, 'last': 1524}, {'start': True, 'end': 1499, 'last': 1524},
                {'start': 0, 'end': float('nan'), 'last': 1524}):
        assert cut('w', **bad).status_code == 400
    assert ask('activities/w/crop', method='POST', json=[1]).status_code == 400
    r = cut('w', start=0, end=1524, last=1524)
    assert r.status_code == 409 and 'full recording' in r.get_json()['error']

    r = cut('w', start=60, end=1499, last=1524)
    assert r.status_code == 200 and r.get_json()['id'] == 'w' and r.get_json()['findings'] == []
    again = cut('w', start=60, end=1499, last=1524)                  # the reply was lost, and the app sends it again
    assert again.status_code == 409 and 'changed' in again.get_json()['error']
    now = ask('activities/w').get_json()
    assert now['elapsed_s'] == 1439 and now['date'] == '2026-03-01T09:01:00'
    change = now['changes'][0]
    assert change['kind'] == 'crop' and change['can_undo']
    assert ask(f'activities/w/changes/{change["id"]}/undo', method='POST', json={}).status_code == 200
    assert ask('activities/w').get_json()['elapsed_s'] == 1524


# ---------- the page ----------

def test_the_page(app, client):  # noqa: F811
    with app.app_context():
        d = database.get_db()
        save(d, 'w', walk())
        d.execute("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance) VALUES ('typed', 'typed', 'Walk', 1, '2026-02-01T09:00:00', 5000)")
        d.commit()
    html = client.get('/activities/w').get_data(as_text=True)
    assert 'href="/activities/w/crop"' in html and '/activities/w/crop?start=0&amp;end=1499' in html
    assert '/crop"' not in client.get('/activities/typed').get_data(as_text=True)
    assert "can&#39;t be cropped" in client.get('/activities/typed/crop').get_data(as_text=True) or \
        'This activity has no recording to crop' in client.get('/activities/typed/crop').get_data(as_text=True)
    html = client.get('/activities/w/crop?start=0&end=1499').get_data(as_text=True)
    page = json.loads(html.split('id="cropData">')[1].split('</script>')[0])
    assert (page['start'], page['end'], page['last'], page['clock_s']) == (0, 1499, 1524, 9 * 3600) and len(page['ll']) == len(page['t']) == 1525
    assert client.post('/activities/w/crop', data={'start': 'x'}).status_code == 400
    r = client.post('/activities/w/crop', data={'start': '0', 'end': '1524'}, follow_redirects=True)
    assert 'the full recording' in r.get_data(as_text=True)
    r = client.post('/activities/w/crop', data={'start': '0', 'end': '1499'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/activities/w#changesCard')
    html = client.get('/activities/w').get_data(as_text=True)
    assert 'Cropped: the last 0:25 removed' in html and client.get('/activities/nope/crop').status_code == 404
