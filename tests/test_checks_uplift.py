"""The uplift day as one kind of check (services/checks/uplift.py, docs/CHECKS-PLAN.md step 2): its move from UpliftGuess and Activity.uplift
with every answer kept, its answers and undo, the order undo goes in when a climb fix lies under it, an elapsed-time fix under it, the phone
API, and Recently deleted."""
import json

import pytest

import database
from services import checks, uplift
from services import streams as _streams
from services.checks import uplift as check
from tests.test_elevation import _with_ground, db  # noqa: F401  (a fixture)
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)
from tests.test_uplift import TRAIL_RIDE, UPLIFT_DAY, add, app  # noqa: F401  (a fixture)


def _row(d, aid):
    return d.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()


def _lifts(d, aid):
    return [(c['t0'], c['t1']) for c in uplift.climbs(_streams.load(d, aid), _row(d, aid)['sportType']) if c['lift']]


# ---------- the move from UpliftGuess ----------

def _old_table(d):
    """UpliftGuess as Headwind before step 46 kept it, with one of its triggers."""
    d.execute('''CREATE TABLE UpliftGuess (activityId TEXT PRIMARY KEY, sport TEXT, suggest INTEGER NOT NULL, version INTEGER)''')
    d.execute('''CREATE TRIGGER UpliftGuess_streams_update AFTER UPDATE ON ActivityStream
                 BEGIN DELETE FROM UpliftGuess WHERE activityId = NEW.activityId; END''')


def test_every_old_state_comes_through_with_its_answer(app):
    with app.app_context():
        d = database.get_db()
        for aid in ('waits', 'counted', 'notone', 'ski'):
            add(d, aid, UPLIFT_DAY)
        recorded = {c: _row(d, 'counted')[c] for c in uplift.COLUMNS}
        uplift.apply(d, 'counted', _lifts(d, 'counted'))                 # as the old page counted a day: no history, no row
        d.execute("UPDATE Activity SET updatedAt='2026-11-30 09:00:00'")
        d.execute("UPDATE Activity SET uplift=0, updatedAt='2026-11-30 09:00:00' WHERE id='notone'")
        d.execute("UPDATE Activity SET sportType='AlpineSki' WHERE id='ski'")
        d.execute("DELETE FROM ActivityCheck WHERE kind='uplift'")
        d.execute("DELETE FROM ActivityChange WHERE kind='uplift'")
        _old_table(d)
        for aid, sport, suggest in (('waits', 'MountainBikeRide', 1), ('trail', 'MountainBikeRide', 0), ('counted', 'MountainBikeRide', 1),
                                    ('notone', 'MountainBikeRide', 1), ('ski', 'MountainBikeRide', 0)):     # ski: worked out for the old sport
            d.execute('INSERT INTO UpliftGuess VALUES (?, ?, ?, 1)', [aid, sport, suggest])

        assert check.migrate(d) == 5
        got = {r['activityId']: (r['status'], r['answer'], r['version']) for r in d.execute("SELECT * FROM ActivityCheck WHERE kind='uplift'")}
        assert got == {'waits': ('open', None, 1), 'trail': ('fine', None, 1), 'counted': ('fixed', 'uplift', 1),
                       'notone': ('kept', 'keep', 1), 'ski': ('fine', None, None)}               # the ski day is worked out again
        assert not d.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'UpliftGuess%'").fetchone()     # the table and its triggers

        h = checks.history(d, 'counted')
        assert [(x['answer'], x['at'], x['can_undo']) for x in h] == [('uplift', '2026-11-30 09:00:00', True)]
        assert {f['column']: f['before'] for f in h[0]['figures']}['distance'] == recorded['distance']
        assert {f['column']: f['after'] for f in h[0]['figures']}['distance'] == _row(d, 'counted')['distance'] < recorded['distance']
        assert [(x['answer'], x['figures'], x['can_undo']) for x in checks.history(d, 'notone')] == [('keep', [], False)]
        assert checks.history(d, 'waits') == []

        assert [(c['kind'], c['n']) for c in checks.counts(d, 1)] == [('uplift', 1)]          # only 'waits'; the ski day once worked out
        checks.undo(d, 'counted', 1, h[0]['id'])                         # a migrated day undoes to its figures as recorded
        assert {c: _row(d, 'counted')[c] for c in uplift.COLUMNS} == recorded
        assert checks.row(d, 'counted', 'uplift')['status'] == 'open'    # and is asked again
        check.fill(d)
        assert checks.row(d, 'ski', 'uplift')['status'] == 'open'


def test_the_step_keeps_a_copy_of_the_database():
    assert database.STEPS[45] == (database._step_46, True) and database.LATEST >= 46


# ---------- answering ----------

def test_counting_it_keeping_it_and_undoing_it(app):
    with app.app_context():
        d = database.get_db()
        recorded = {c: _row(d, 'park')[c] for c in uplift.COLUMNS}
        f = next(x for x in checks.findings(d, 'park', 1) if x['kind'] == 'uplift')
        assert f['waiting'] and [a['id'] for a in f['answers']] == ['uplift', 'keep']
        assert f['answers'][0]['input']['type'] == 'lifts' and [o['ticked'] for o in f['answers'][0]['input']['options']] == [True] * 3

        checks.answer(d, 'park', 1, 'uplift', 'uplift')
        assert _row(d, 'park')['uplift'] == 1 and checks.row(d, 'park', 'uplift')['status'] == 'fixed'
        f = next(x for x in checks.findings(d, 'park', 1) if x['kind'] == 'uplift')
        assert not f['waiting'] and f['can_revert'] and [a['id'] for a in f['answers']] == ['undo'] and 'do not include its 3 lifts' in f['text']
        first = _lifts(d, 'park')[0]                                       # the lifts changed: the API's ticks, one left unticked
        checks.answer(d, 'park', 1, 'uplift', 'uplift', [{'t0': first[0], 't1': first[1], 'ticked': True}, {'t0': 5, 't1': 9, 'ticked': False}])
        assert json.loads(_row(d, 'park')['upliftSpans']) == [list(first)]
        h = checks.history(d, 'park')
        assert len(h) == 1 and h[0]['can_undo']                           # new lifts: the same entry, which still undoes to the recording
        assert {x['column']: x['before'] for x in h[0]['figures']}['distance'] == recorded['distance']

        checks.answer(d, 'park', 1, 'uplift', 'undo')
        assert {c: _row(d, 'park')[c] for c in uplift.COLUMNS} == recorded and _row(d, 'park')['uplift'] is None
        assert checks.row(d, 'park', 'uplift')['status'] == 'open' and checks.history(d, 'park')[0]['undone']
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'park', 1, 'uplift', 'undo')                 # nothing counted to undo

        checks.answer(d, 'park', 1, 'uplift', 'uplift')
        checks.answer(d, 'park', 1, 'uplift', 'keep')                     # "Not an uplift day" on a counted one
        assert {c: _row(d, 'park')[c] for c in uplift.COLUMNS} == recorded and _row(d, 'park')['uplift'] == 0
        assert checks.row(d, 'park', 'uplift')['status'] == 'kept'
        assert [(x['answer'], bool(x['undone'])) for x in checks.history(d, 'park')] == [('keep', False), ('uplift', True), ('uplift', True)]
        assert not [x for x in checks.findings(d, 'park', 1) if x['kind'] == 'uplift']
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'park', 1, 'uplift', 'keep')                 # kept already
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'park', 2, 'uplift', 'uplift')               # not this athlete's
        with pytest.raises(ValueError):
            checks.answer(d, 'park', 1, 'uplift', 'uplift', [{'t0': 'up'}])


def test_a_run_is_never_asked_and_becoming_one_puts_the_figures_back(app):
    from services import convert
    with app.app_context():
        d = database.get_db()
        recorded = {c: _row(d, 'park')[c] for c in uplift.COLUMNS}
        checks.answer(d, 'park', 1, 'uplift', 'uplift')
        convert.change_sport(d, None, 'park', 'Walk')                     # (a walk's calories are its own)
        r = _row(d, 'park')
        assert (r['distance'], r['movingTime'], r['totalElevationGain']) == \
            (recorded['distance'], recorded['movingTime'], recorded['totalElevationGain']) and r['uplift'] is None
        assert checks.row(d, 'park', 'uplift') is None and not checks.history(d, 'park')[0]['can_undo']
        with pytest.raises(checks.NotWaiting):
            checks.answer(d, 'park', 1, 'uplift', 'uplift')


# ---------- undo, in order ----------

def test_a_climb_fix_under_an_uplift_day_waits_for_the_day_to_be_undone(db, monkeypatch):
    from services import elevation
    s = add(db, 'park', UPLIFT_DAY)                                       # recorded climb 900 m, all of it on the lifts
    _with_ground(db, 'park', [v * 2 / 3 for v in s['altitude']['data']], 600)
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda *_: None)
    monkeypatch.setattr('services.segments.rescan_activity', lambda *_: None)
    assert elevation.apply(db, 'park', 1)                                 # the climb from the map: 900 -> 600
    checks.answer(db, 'park', 1, 'uplift', 'uplift')                      # then the lifts left out of it
    day, fix = checks.history(db, 'park')
    assert (day['kind'], fix['kind']) == ('uplift', 'climb')
    assert day['can_undo'] and not fix['can_undo'] and fix['blocked_by'] == check.WHAT['uplift']
    with pytest.raises(checks.NotWaiting, match='First undo the later change'):
        checks.undo(db, 'park', 1, fix['id'])
    assert {x['column']: x['before'] for x in day['figures']}['totalElevationGain'] == 600     # the day was worked out from the map's climb

    checks.undo(db, 'park', 1, day['id'])
    assert _row(db, 'park')['totalElevationGain'] == 600 and _row(db, 'park')['uplift'] is None
    fix = next(x for x in checks.history(db, 'park') if x['kind'] == 'climb')
    assert fix['can_undo'] and not fix['blocked_by']
    checks.undo(db, 'park', 1, fix['id'])
    assert _row(db, 'park')['totalElevationGain'] == 900


def test_an_uplift_day_counted_after_the_elapsed_time_fix_goes_back_to_it(app):
    """The elapsed time is the recorded moving time to an uplift day counted after it: undoing the day keeps the fix. (The fix itself joins
    the history with "looks wrong", step 3, and then waits for the day's undo as the climb's does.)"""
    from services import sanity
    with app.app_context():
        d = database.get_db()
        d.execute("UPDATE Activity SET movingTime=20, averageSpeed=distance/20.0 WHERE id='park'")     # a broken file's seconds
        assert sanity.use_elapsed_time(d, 'park')
        fixed = {c: _row(d, 'park')[c] for c in uplift.COLUMNS}
        assert fixed['movingTime'] == _row(d, 'park')['elapsedTime']
        checks.answer(d, 'park', 1, 'uplift', 'uplift')
        day = checks.history(d, 'park')[0]
        assert {x['column']: x['before'] for x in day['figures']}['movingTime'] == fixed['movingTime']
        assert _row(d, 'park')['movingTime'] < fixed['movingTime']
        checks.undo(d, 'park', 1, day['id'])
        assert {c: _row(d, 'park')[c] for c in uplift.COLUMNS} == fixed


# ---------- Recently deleted ----------

def test_the_answer_and_its_history_come_back_from_the_bin(app):
    from services import duplicates, recently_deleted
    with app.app_context():
        d = database.get_db()
        checks.answer(d, 'park', 1, 'uplift', 'uplift')
        spans = _row(d, 'park')['upliftSpans']
        assert duplicates.delete_activity(d, 'park')
        d.commit()
        checks.prune(d)
        assert checks.row(d, 'park', 'uplift')['status'] == 'fixed' and len(checks.history(d, 'park')) == 1
        assert recently_deleted.restore(d, 'park') == 'park'
        d.commit()
        r = _row(d, 'park')
        assert r['uplift'] == 1 and r['upliftSpans'] == spans and checks.row(d, 'park', 'uplift')['status'] == 'fixed'
        assert checks.history(d, 'park')[0]['can_undo']
        assert next(x for x in checks.findings(d, 'park', 1) if x['kind'] == 'uplift')['can_revert']


# ---------- the phone API ----------

@pytest.fixture
def park(phone):
    """The phone's athlete's uplift day 'park', not asked about yet."""
    with phone.app_.app_context():
        d = database.get_db()
        add(d, 'park', UPLIFT_DAY)
        add(d, 'trail', TRAIL_RIDE)
        d.commit()
    return phone


def _uplift(phone, rid='park'):
    got = phone.get(f'/api/v1/activities/{rid}', headers=phone.H).get_json()['findings']
    return next((f for f in got if f['kind'] == 'uplift'), None)


def test_the_phone_gets_the_question_with_its_lifts_and_answers_it(park):
    assert park.get('/api/v1/ping', headers=park.H).get_json()['api'] >= 12
    f = _uplift(park)
    assert f['waiting'] and f['title'] == 'This looks like an uplift day' and '3 of its climbs' in f['text']
    assert [a['id'] for a in f['answers']] == ['uplift', 'keep']
    opts = f['answers'][0]['input']['options']
    assert len(opts) == 3 and set(opts[0]) == {'t0', 't1', 'gain_m', 'ticked'} and all(o['ticked'] for o in opts)
    assert _uplift(park, 'trail') is None

    sent = [dict(o, ticked=i < 2) for i, o in enumerate(opts)]           # the last lift unticked
    r = park.post('/api/v1/activities/park/findings/uplift/uplift', headers=park.H, json={'input': sent})
    assert r.status_code == 200
    f = next(x for x in r.get_json()['findings'] if x['kind'] == 'uplift')
    assert not f['waiting'] and f['can_revert'] and 'do not include its 2 lifts' in f['text']
    assert park.post('/api/v1/activities/park/findings/uplift/undo', headers=park.H).status_code == 200
    assert _uplift(park)['waiting']
    assert park.post('/api/v1/activities/park/findings/uplift/keep', headers=park.H).status_code == 200
    assert _uplift(park) is None
    assert park.post('/api/v1/activities/park/findings/uplift/keep', headers=park.H).status_code == 409
    r = park.post('/api/v1/activities/park/findings/uplift/uplift', headers=park.H, json={'input': 'nonsense'})
    assert r.status_code == 409
    assert park.post('/api/v1/activities/park/findings/uplift/shout', headers=park.H).status_code == 404
