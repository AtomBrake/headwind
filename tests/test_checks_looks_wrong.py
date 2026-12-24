""""Looks wrong" as one kind of check (services/checks/looks_wrong.py, docs/CHECKS-PLAN.md step 3): its move from flagReason, flagDismissed
and rawData with every answer kept, its answers and undo, a fix that puts right only part of it, the order undo goes in under an uplift day,
the page, the dashboard, demo mode and the phone API."""
import json

import pytest

import database
from services import checks, sanity, uplift
from services.checks import looks_wrong as check
from services import streams as stream_store
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)
from tests.test_sanity import track
from tests.test_uplift import UPLIFT_DAY, add, app, client  # noqa: F401  (a fixture)


def act(d, aid, sport='Run', dist=10000, moving=3000, elapsed=3100, avg=None, top=5.0, gain=50, hr=None, hr_max=None,
        local='2026-03-01T09:00:00', raw=None, rider=1):
    d.execute('''INSERT INTO Activity (id, name, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, averageSpeed,
                 maxSpeed, totalElevationGain, averageHeartrate, maxHeartrate, rawData, createdAt, updatedAt)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), '2026-11-30 09:00:00')''',
              [aid, aid, sport, rider, local, local, dist, moving, elapsed, avg if avg is not None else (dist / moving if moving else 0), top, gain,
               hr, hr_max, json.dumps(raw or {})])


def _row(d, aid):
    return d.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()


def _status(d, aid):
    r = checks.row(d, aid, 'looks_wrong')
    return r and (r['status'], r['answer'])


GPX = dict(dist=11779.9, moving=9, elapsed=4200, avg=1308.8778, top=0, gain=0)        # timestamps bunched at both ends


# ---------- the move from flagReason, flagDismissed and rawData ----------

def test_every_old_answer_comes_through(app):
    with app.app_context():
        d = database.get_db()
        act(d, 'waits', avg=10.0)                                            # 36 km/h: not running
        act(d, 'kept', avg=10.0)
        act(d, 'fine')
        act(d, 'elapsed', dist=11779.9, moving=4200, elapsed=4200, avg=2.8047, raw={'fileMoving': 9, 'stravaClimb': 4})
        act(d, 'dated', local='2025-04-21T14:30:00', raw={'fileStart': '2106-02-08T23:46:37', 'fileClimb': 41539})
        d.execute("UPDATE Activity SET flagReason='average speed of 22 mph is not possible running' WHERE id IN ('waits', 'kept')")
        d.execute("UPDATE Activity SET flagDismissed=1, flagReason=NULL WHERE id='kept'")
        d.execute("DELETE FROM ActivityCheck WHERE kind='looks_wrong'")
        d.execute("DELETE FROM ActivityChange WHERE kind='looks_wrong'")

        check.migrate(d)
        got = {a: _status(d, a) for a in ('waits', 'kept', 'fine', 'elapsed', 'dated', 'park')}
        assert got == {'waits': ('open', None), 'kept': ('kept', 'keep'), 'fine': ('fine', None), 'elapsed': ('fixed', 'elapsed'),
                       'dated': ('fixed', 'set_start'), 'park': ('fine', None)}
        assert checks.row(d, 'waits', 'looks_wrong')['detail'] == {'reasons': ['average speed of 22 mph is not possible running'],
                                                                     'groups': ['speed']}
        assert [(h['answer'], h['at'], h['can_undo']) for h in checks.history(d, 'kept')] == [('keep', '2026-11-30 09:00:00', False)]
        raw = json.loads(_row(d, 'elapsed')['rawData'])
        assert 'fileMoving' not in raw and raw['stravaClimb'] == 4                          # what Strava said stays
        assert json.loads(_row(d, 'dated')['rawData']) == {'fileClimb': 41539}             # an import's own fix: step 5's
        from services.checks import uplift as uplift_check
        uplift_check.fill(d)
        assert [(c['kind'], c['n']) for c in checks.counts(d, 1)] == [('looks_wrong', 1), ('uplift', 1)]     # looks wrong first

        (h,) = checks.history(d, 'elapsed')
        assert [(f['column'], f['before'], f['after']) for f in h['figures']] == [('movingTime', 9, 4200), ('averageSpeed', 1308.8778, 2.8047)]
        checks.undo(d, 'elapsed', 1, h['id'])                               # a moved answer undoes to the file's
        assert _row(d, 'elapsed')['movingTime'] == 9 and _status(d, 'elapsed') == ('open', None)
        assert 'moving time of 9 s' in _row(d, 'elapsed')['flagReason']

        (h,) = checks.history(d, 'dated')
        assert [(f['before'], f['after']) for f in h['figures']] == [('2106-02-08T23:46:37', '2025-04-21T14:30:00')]
        checks.undo(d, 'dated', 1, h['id'])
        assert _row(d, 'dated')['startDateLocal'] == '2106-02-08T23:46:37' and _status(d, 'dated') == ('open', None)


def test_one_with_no_row_is_checked_at_the_next_start(app):
    """A recording set aside before the step and swapped in since (a start-up repair) comes without a row: the start checks it."""
    with app.app_context():
        d = database.get_db()
        act(d, 'swapped', avg=10.0)
        d.execute("DELETE FROM ActivityCheck WHERE activityId='swapped'")
        assert check.fill(d) == [] and _status(d, 'swapped') == ('open', None) and _row(d, 'swapped')['flagReason']     # quietly, as before
        assert checks.row(d, 'swapped', 'looks_wrong')['version'] == check.VERSION


def test_a_version_bump_checks_every_row_again(app):
    """The once-only check of every sport (Settings.sanityAllSportsDone) is the kind's version since step 49: a row at another version is
    checked again at the next start, one kept stays kept."""
    with app.app_context():
        d = database.get_db()
        act(d, 'fast', avg=10.0)
        act(d, 'kept_fast', avg=10.0)
        check.note(d, 'fast')
        check.keep(d, 'kept_fast')
        d.execute("UPDATE Activity SET flagReason=NULL WHERE id='fast'")
        d.execute("UPDATE ActivityCheck SET status='fine', detail=NULL, version=0 WHERE kind='looks_wrong'")
        assert [f[0] for f in check.fill(d)] == ['fast']
        assert _status(d, 'fast') == ('open', None) and _status(d, 'kept_fast') == ('kept', 'keep')
        assert check.fill(d) == []


def test_the_step_is_registered():
    assert database.STEPS[46] == (database._step_47, False) and database.LATEST >= 47


# ---------- answers ----------

def test_keeping_it_is_for_good_and_counts_it_again(app):
    with app.app_context():
        d = database.get_db()
        act(d, 'fast', avg=10.0)
        assert sanity.flag(d, 'fast') and _status(d, 'fast') == ('open', None)
        assert d.execute(f"SELECT COUNT(*) FROM Activity WHERE id='fast' AND {sanity.SANE_SQL}").fetchone()[0] == 0
        checks.answer(d, 'fast', 1, 'looks_wrong', 'keep')
        r = _row(d, 'fast')
        assert (r['flagReason'], r['flagDismissed'], _status(d, 'fast')) == (None, 1, ('kept', 'keep'))
        assert d.execute(f"SELECT COUNT(*) FROM Activity WHERE id='fast' AND {sanity.SANE_SQL}").fetchone()[0] == 1
        assert checks.row(d, 'fast', 'looks_wrong')['detail']['groups'] == ['speed']     # what it was kept despite
        d.execute("UPDATE Activity SET maxHeartrate=260 WHERE id='fast'")
        assert sanity.flag(d, 'fast') is None and _status(d, 'fast') == ('kept', 'keep')   # never asked again
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'fast', 1, 'looks_wrong', 'keep')
        assert checks.findings(d, 'fast', 1, web=True, inputs=True) == []


def test_a_fix_that_puts_right_part_of_it_leaves_the_rest_to_answer(app):
    with app.app_context():
        d = database.get_db()
        act(d, 'gpx', hr_max=250, **GPX)                                    # a broken moving time, and a strap's spike
        sanity.flag(d, 'gpx')
        assert checks.row(d, 'gpx', 'looks_wrong')['detail']['groups'] == ['speed', 'moving', 'hr']
        checks.answer(d, 'gpx', 1, 'looks_wrong', 'elapsed')
        assert _row(d, 'gpx')['movingTime'] == 4200
        assert _status(d, 'gpx') == ('open', None) and checks.row(d, 'gpx', 'looks_wrong')['detail']['groups'] == ['hr']
        f = checks.findings(d, 'gpx', 1, web=True)[0]
        assert [a['id'] for a in f['answers']] == ['keep', 'delete'] and 'Top heart rate of 250 bpm' in f['text']
        assert [h['answer'] for h in checks.history(d, 'gpx')] == ['elapsed']

        d.execute("UPDATE Activity SET maxHeartrate=180 WHERE id='gpx'")       # put right another way (an import accepted)
        assert sanity.flag(d, 'gpx') is None and _status(d, 'gpx') == ('fine', None)


def test_a_fixed_one_that_looks_wrong_again_is_asked_again(app):
    with app.app_context():
        d = database.get_db()
        act(d, 'gpx', **GPX)
        sanity.flag(d, 'gpx')
        checks.answer(d, 'gpx', 1, 'looks_wrong', 'elapsed')
        assert _status(d, 'gpx') == ('fixed', 'elapsed') and _row(d, 'gpx')['flagReason'] is None
        f = checks.findings(d, 'gpx', 1)[0]
        assert not f['waiting'] and f['can_revert'] and [a['id'] for a in f['answers']] == ['undo']
        d.execute("UPDATE Activity SET maxHeartrate=260 WHERE id='gpx'")
        assert 'top heart rate' in sanity.flag(d, 'gpx') and _status(d, 'gpx') == ('open', None)


def test_the_date_is_set_and_undone(app):
    with app.app_context():
        d = database.get_db()
        act(d, 'avinox', local='2106-02-08T23:46:37')
        sanity.flag(d, 'avinox')
        f = checks.findings(d, 'avinox', 1)[0]
        assert [a['id'] for a in f['answers']] == []                         # nothing an app without inputs can send
        f = checks.findings(d, 'avinox', 1, inputs=True)[0]
        assert f['answers'][0]['id'] == 'set_start' and f['answers'][0]['input']['type'] == 'datetime'
        assert "cannot see it until you correct its date" in f['text']
        with pytest.raises(ValueError):
            checks.answer(d, 'avinox', 1, 'looks_wrong', 'set_start', '2107-01-01T10:00')
        with pytest.raises(ValueError):
            checks.answer(d, 'avinox', 1, 'looks_wrong', 'set_start')
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'avinox', 1, 'looks_wrong', 'keep')             # a date that can't be right isn't kept
        assert checks.answer(d, 'avinox', 1, 'looks_wrong', 'set_start', '2025-04-21T14:30') == 'avinox'
        assert _row(d, 'avinox')['startDateLocal'] == '2025-04-21T14:30:00' and _status(d, 'avinox') == ('fixed', 'set_start')
        checks.answer(d, 'avinox', 1, 'looks_wrong', 'undo')
        assert _row(d, 'avinox')['startDateLocal'] == '2106-02-08T23:46:37' and _status(d, 'avinox') == ('open', None)
        assert [h['undone'] is not None for h in checks.history(d, 'avinox')] == [True]


def test_an_elapsed_time_fix_under_an_uplift_day_waits_for_its_undo(app):
    with app.app_context():
        d = database.get_db()
        d.execute("UPDATE Activity SET movingTime=9, averageSpeed=distance/9.0 WHERE id='park'")
        sanity.flag(d, 'park')
        checks.answer(d, 'park', 1, 'looks_wrong', 'elapsed')
        fixed = _row(d, 'park')['movingTime']
        checks.answer(d, 'park', 1, 'uplift', 'uplift')                     # the lifts left out of the moving time the fix gave
        assert _row(d, 'park')['movingTime'] < fixed
        fix = next(h for h in checks.history(d, 'park') if h['kind'] == 'looks_wrong')
        assert not fix['can_undo']
        with pytest.raises(checks.NotWaiting):
            checks.undo(d, 'park', 1, fix['id'])
        day = next(h for h in checks.history(d, 'park') if h['kind'] == 'uplift')
        checks.undo(d, 'park', 1, day['id'])
        assert _row(d, 'park')['movingTime'] == fixed                       # the day undone, to the fixed moving time
        checks.undo(d, 'park', 1, fix['id'])
        assert _row(d, 'park')['movingTime'] == 9 and _status(d, 'park') == ('open', None)


def test_an_uplift_day_takes_the_fix_as_its_moving_time_and_no_more(app):
    """"Use the elapsed time" on a day counted already: only the moving time and the speed are new; its distance keeps the lifts out."""
    with app.app_context():
        d = database.get_db()
        lifts = [(c['t0'], c['t1']) for c in uplift.climbs(__import__('services.streams', fromlist=['load']).load(d, 'park'), 'MountainBikeRide')
                 if c['lift']]
        uplift.apply(d, 'park', lifts)
        dist = _row(d, 'park')['distance']
        raw = json.loads(_row(d, 'park')['upliftRaw'])
        d.execute("UPDATE Activity SET movingTime=9 WHERE id='park'")
        raw['movingTime'] = 9
        d.execute('UPDATE Activity SET upliftRaw=? WHERE id=?', [json.dumps(raw), 'park'])
        sanity.flag(d, 'park')
        checks.answer(d, 'park', 1, 'looks_wrong', 'elapsed')
        assert _row(d, 'park')['distance'] == dist


def test_not_the_athletes_and_answers_there_arent(app):
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
        act(d, 'sams', avg=10.0, rider=2)
        sanity.flag(d, 'sams')
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'sams', 1, 'looks_wrong', 'keep')
        assert checks.findings(d, 'sams', 1) == [] and checks.counts(d, 1) == []      # not counted for Tom
        with pytest.raises(LookupError):
            checks.answer(d, 'sams', 2, 'looks_wrong', 'shout')


# ---------- where a spike is, and leaving it out ----------

def spiky_run(d, aid='spiky', rider=1):
    """A run like a real one: 102 km/h one second in, and 39 km/h after it, as the GPS settled; the distance never counted it."""
    act(d, aid, dist=1797, moving=600, elapsed=600, top=28.33, rider=rider)
    s = track()
    s['velocity_smooth']['data'][1:3] = [28.33, 10.8]
    stream_store.save(d, aid, s)
    sanity.flag(d, aid)
    return s


def test_a_spike_is_found_left_out_and_undone(app):
    with app.app_context():
        d = database.get_db()
        recorded = spiky_run(d)
        (f,) = checks.findings(d, 'spiky', 1)
        lw = f['looks_wrong']
        assert [a['id'] for a in f['answers']] == ['spike', 'keep']           # the fix first
        assert f['answers'][0]['label'].startswith('Leave out the spike (top speed ')
        assert [(s['kind'], s['fixable'], [(r['i0'], r['i1']) for r in s['runs']]) for s in lw['spikes']] == [('speed', True, [(1, 2)])]
        assert 'is 2 readings at the start, 0:01 in' in f['text'] and "this is a GPS error" in f['text']   # the apps' words too

        checks.answer(d, 'spiky', 1, 'looks_wrong', 'spike')
        assert _row(d, 'spiky')['maxSpeed'] == 3.0 and not _row(d, 'spiky')['flagReason'] and _status(d, 'spiky') == ('fixed', 'spike')
        now = stream_store.load(d, 'spiky')
        assert now['velocity_smoothRecorded'] == recorded['velocity_smooth'] and max(now['velocity_smooth']['data']) == 3.0
        assert now['distance'] == recorded['distance'] and _row(d, 'spiky')['distance'] == 1797    # the track as recorded
        (h,) = checks.history(d, 'spiky')
        assert h['answer'] == 'spike' and h['can_undo'] and [(x['column'], x['before'], x['after']) for x in h['figures']] == \
            [('maxSpeed', 28.33, 3.0)]
        (f,) = checks.findings(d, 'spiky', 1)
        assert not f['waiting'] and [a['id'] for a in f['answers']] == ['undo']

        checks.answer(d, 'spiky', 1, 'looks_wrong', 'undo')
        assert _row(d, 'spiky')['maxSpeed'] == 28.33 and stream_store.load(d, 'spiky') == recorded
        assert _status(d, 'spiky') == ('open', None) and 'top speed of' in _row(d, 'spiky')['flagReason']


def test_a_re_import_that_drops_the_recording_cannot_be_undone(app):
    with app.app_context():
        d = database.get_db()
        recorded = spiky_run(d)
        checks.answer(d, 'spiky', 1, 'looks_wrong', 'spike')
        stream_store.save(d, 'spiky', {**recorded, 'velocity_smooth': {'data': [3.0] * 600}})     # new streams, no recording kept
        (h,) = checks.history(d, 'spiky')
        assert not h['can_undo'] and checks.findings(d, 'spiky', 1) == []


def test_a_heart_rate_spike_on_a_ride_is_left_out(app):
    with app.app_context():
        d = database.get_db()
        act(d, 'strap', sport='Ride', dist=7200, moving=1200, elapsed=1200, top=12.0, hr=150, hr_max=243)
        s = track(n=1200, mps=6.0, hr=150)
        s['heartrate']['data'][396:400] = [239, 237, 237, 237]
        stream_store.save(d, 'strap', s)
        sanity.flag(d, 'strap')
        (f,) = checks.findings(d, 'strap', 1)
        assert f['answers'][0]['label'] == 'Leave out the spike (top heart rate 150 bpm)'
        checks.answer(d, 'strap', 1, 'looks_wrong', 'spike')
        assert _row(d, 'strap')['maxHeartrate'] == 150 and _status(d, 'strap') == ('fixed', 'spike')
        (h,) = checks.history(d, 'strap')
        assert [(x['column'], x['before'], x['after']) for x in h['figures']] == [('maxHeartrate', 243, 150)]
        assert stream_store.load(d, 'strap')['heartrateRecorded'] == s['heartrate']


def test_no_fix_without_streams_or_for_a_stretch(app):
    """A ride flagged and not fixed without asking (no streams), and a walk ending in a car: where it is, or why not, and no fix."""
    with app.app_context():
        d = database.get_db()
        act(d, 'nostreams', sport='Ride', dist=30000, moving=5400, elapsed=6000, top=60.0)
        act(d, 'car', sport='Walk', dist=1300, moving=600, elapsed=600, top=21.1)
        s = track(n=600, mps=1.4)
        for k, i in enumerate(range(575, 600)):
            s['velocity_smooth']['data'][i] = 12.5 + k * 0.33
            s['distance']['data'][i] = s['distance']['data'][i - 1] + 12.5 + k * 0.33
        stream_store.save(d, 'car', s)
        for a in ('nostreams', 'car'):
            sanity.flag(d, a)
        for a, words in (('nostreams', 'There is no recorded speed or track that shows where the'), ('car', 'This is real movement')):
            (f,) = checks.findings(d, a, 1)
            assert 'spike' not in [x['id'] for x in f['answers']] and words in f['text']
            with pytest.raises(checks.NotWaiting):
                checks.answer(d, a, 1, 'looks_wrong', 'spike')


def test_leaving_out_spikes_from_the_selection_bar(app):
    with app.app_context():
        d = database.get_db()
        spiky_run(d, 'one')
        spiky_run(d, 'two')
        act(d, 'other', avg=10.0)
        sanity.flag(d, 'other')
        assert 'spike' in [m[0] for m in check.MANY]
        got = checks.answer_many(d, ['one', 'two', 'other'], 1, 'looks_wrong', 'spike')
        assert got == {'done': 2, 'not_waiting': 1, 'failed': 0}
        assert [_status(d, a) for a in ('one', 'two', 'other')] == [('fixed', 'spike'), ('fixed', 'spike'), ('open', None)]


# ---------- the page and the dashboard ----------

def test_the_page_says_where_the_spike_is_and_leaves_it_out(app, client):
    with app.app_context():
        spiky_run(database.get_db())
        database.get_db().commit()
    html = client.get('/activities/spiky').get_data(as_text=True)
    assert 'is 2 readings at the start, 0:01 in' in html and 'id="spikeSpots"' in html
    assert 'data-click="showSpan(1, 2, this)"' in html and 'data-answer="spike">Leave out the spike (top speed' in html
    r = client.post('/activities/spiky/checks/looks_wrong/spike')
    assert r.status_code == 302
    html = client.get('/activities/spiky').get_data(as_text=True)
    assert 'id="changesCard"' in html and 'A spike removed from the top figure, with the recording kept: Top speed' in html




def test_the_page_asks_and_deletes_into_recently_deleted(app, client):
    with app.app_context():
        d = database.get_db()
        act(d, 'blip', sport='Ride', dist=45, moving=60, elapsed=60, top=3)
        sanity.flag(d, 'blip')
        d.commit()
    html = client.get('/activities/blip').get_data(as_text=True)
    assert 'id="check-looks_wrong"' in html and 'This ride looks wrong' in html and 'Only 45 m long' in html
    assert 'id="flagBanner"' not in html and 'class="btn btn-danger-quiet" data-answer="delete">Delete the ride' in html
    dash = client.get('/dashboard').get_data(as_text=True)
    assert 'id="flaggedCard"' not in dash and '1 activity looks wrong' in dash and 'Delete the blip' in dash
    r = client.post('/activities/blip/checks/looks_wrong/delete')
    assert r.status_code == 302 and '/activities/blip' not in r.headers['Location']
    with app.app_context():
        d = database.get_db()
        assert not _row(d, 'blip') and d.execute("SELECT 1 FROM ActivityDuplicate WHERE id='blip' AND status='deleted'").fetchone()
        assert _status(d, 'blip') == ('open', None)                         # kept while it's in the bin, to come back with it


def test_demo_mode_does_not_delete(app, client, monkeypatch):
    with app.app_context():
        d = database.get_db()
        act(d, 'blip', sport='Ride', dist=45, moving=60, elapsed=60, top=3)
        sanity.flag(d, 'blip')
        d.commit()
    monkeypatch.setattr('services.demo.enabled', lambda: True)
    from routes import checks as route
    with app.test_request_context(method='POST'):
        with pytest.raises(Exception) as e:
            route.answer('blip', 'looks_wrong', 'delete')
    assert getattr(e.value, 'code', None) == 403
    with app.app_context():
        assert _row(database.get_db(), 'blip')


# ---------- the phone API ----------

def test_the_phone_gets_it_first_and_answers_it(phone):
    with phone.app_.app_context():
        d = database.get_db()
        act(d, 'gpx', **GPX)
        act(d, 'avinox', local='2106-02-08T23:46:37')
        for a in ('gpx', 'avinox'):
            sanity.flag(d, a)
        d.commit()
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 13
    f = phone.get('/api/v1/activities/gpx', headers=phone.H).get_json()['findings'][0]
    assert f['kind'] == 'looks_wrong' and f['waiting'] and [a['id'] for a in f['answers']] == ['elapsed', 'keep']    # no Delete
    assert f['looks_wrong']['elapsed_s'] == 4200 and f['looks_wrong']['groups'] == ['speed', 'moving']
    assert phone.post('/api/v1/activities/gpx/findings/looks_wrong/delete', headers=phone.H).status_code == 404
    r = phone.post('/api/v1/activities/gpx/findings/looks_wrong/elapsed', headers=phone.H)
    assert r.status_code == 200 and [a['id'] for a in r.get_json()['findings'][0]['answers']] == ['undo']
    assert phone.post('/api/v1/activities/gpx/findings/looks_wrong/undo', headers=phone.H).status_code == 200

    with phone.app_.app_context():
        spiky_run(database.get_db())
        database.get_db().commit()
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 14     # nothing the apps can't draw already
    f = phone.get('/api/v1/activities/spiky', headers=phone.H).get_json()['findings'][0]
    assert [a['id'] for a in f['answers']] == ['spike', 'keep'] and 'at the start, 0:01 in' in f['text']
    assert f['looks_wrong']['spikes'][0]['runs'][0]['t'] == 1
    r = phone.post('/api/v1/activities/spiky/findings/looks_wrong/spike', headers=phone.H, json={})
    assert r.status_code == 200 and [a['id'] for a in r.get_json()['findings'][0]['answers']] == ['undo']

    assert phone.get('/api/v1/activities/avinox', headers=phone.H).get_json()['findings'][0]['answers'] == []
    f = phone.get('/api/v1/activities/avinox?inputs=1', headers=phone.H).get_json()['findings'][0]
    assert [a['id'] for a in f['answers']] == ['set_start']
    url = '/api/v1/activities/avinox/findings/looks_wrong/set_start?inputs=1'
    r = phone.post(url, headers=phone.H, json={'input': '2107-01-01T10:00'})
    assert r.status_code == 409 and r.get_json()['error'] == 'That date is also in the future.'
    r = phone.post(url, headers=phone.H, json={'input': '2025-04-21T14:30'})
    assert r.status_code == 200 and r.get_json()['id'] == 'avinox' and r.get_json()['findings'][0]['answers'][0]['id'] == 'undo'
