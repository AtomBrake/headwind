"""An activity's sport when its sources disagree: two recordings of it that say different sports (services/merged_sport.py), asked about by
the sport check (services/checks/sport.py) and settled by taking the other's sport or keeping the kept one's; a Garmin activity saved with
another sport than the type Garmin last listed for it, asked about from start with no call to Garmin (sport_fix.from_seen); and a ride on an
e-bike chosen for it being an e-bike ride (gear.ebike_sport). Throwaway DB, no network."""
import json

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import checks, convert, credentials, duplicates, gear, merged_sport, sport_fix


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        yield d


def _add(db, aid, sport='Ride', bike=None, bike_auto=None, day='2026-02-10', rider=1):
    db.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, bikeId, bikeAuto) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 20000, 3600, 3600, ?, ?)",
               [aid, aid, sport, sport, rider, f'{day}T09:00:00Z', f'{day}T09:00:00', bike, bike_auto])


def _answer(db, aid, answer):
    return checks.answer(db, aid, 1, 'sport', answer)


def _sport(db, aid, col='sportType'):
    return db.execute(f'SELECT {col} FROM Activity WHERE id=?', [aid]).fetchone()[0]


# ---------- two recordings, two sports ----------
def test_a_garmin_ride_kept_over_a_strava_e_bike_ride_is_flagged_and_takes_it(db):
    _add(db, 'garmin_1', 'Ride')
    _add(db, '1234', 'EBikeRide')                        # Strava's "E-Bike Ride", under Headwind's name since the start-up rename
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    [c] = merged_sport.conflicts(db, 1)
    assert (c['id'], c['dupId'], c['other'], c['keptBy'], c['otherBy'], c['pair']) == ('garmin_1', '1234', 'EBikeRide', 'Garmin', 'Strava', ('Ride', 'EBikeRide'))
    assert [(x['kind'], x['n']) for x in checks.counts(db, 1)] == [('sport', 1)]
    _answer(db, 'garmin_1', 'use')
    assert _sport(db, 'garmin_1') == 'EBikeRide'
    assert merged_sport.conflicts(db, 1) == [] and checks.counts(db, 1) == []
    assert [d['id'] for d in duplicates.parked_for(db, 'garmin_1')] == ['1234']      # the Strava recording is still set aside


def test_the_other_way_round_strava_kept_over_a_garmin_ride(db):
    _add(db, '1234', 'EBikeRide')
    _add(db, 'garmin_1', 'Ride')
    duplicates.park(db, 'garmin_1', '1234', 'Kept the Strava recording.')
    [c] = merged_sport.conflicts(db, 1)
    assert (c['keptBy'], c['otherBy'], c['other']) == ('Strava', 'Garmin', 'Ride')
    _answer(db, '1234', 'other')                         # the source's own id, as when two disagree
    assert _sport(db, '1234') == 'Ride'


def test_keeping_the_kept_sport_stops_it_being_listed(db):
    _add(db, 'garmin_1', 'MountainBikeRide')
    _add(db, '1234', 'EBikeRide')                        # the Stumpy Evo: Strava is the one that's wrong
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    assert len(merged_sport.conflicts(db, 1)) == 1
    _answer(db, 'garmin_1', 'keep')
    assert merged_sport.conflicts(db, 1) == [] and checks.counts(db, 1) == []
    assert _sport(db, 'garmin_1') == 'MountainBikeRide'


@pytest.mark.parametrize('kept, other', [('VirtualRide', 'Virtual Ride'), ('Surf', 'Workout'), ('Paddle', 'Other'), ('Ride', 'Ride'), ('Ride', None)])
def test_one_sport_in_two_spellings_or_a_copy_that_says_nothing_is_not_listed(db, kept, other):
    _add(db, 'garmin_1', kept)
    _add(db, '1234', other)
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    assert merged_sport.conflicts(db, 1) == []


def test_a_sport_headwind_has_no_name_for_is_taken_as_strava_has_it(db):
    _add(db, 'garmin_1', 'Surf')
    _add(db, '1234', 'Windsurf')
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    _answer(db, 'garmin_1', 'use')
    assert _sport(db, 'garmin_1') == 'Windsurf'
    with pytest.raises(ValueError):                      # picked by hand, a sport is still one of Headwind's
        convert.change_sport(db, None, 'garmin_1', 'Windsurf ')


def test_a_ride_that_becomes_a_run_keeps_the_copy_that_said_so(db):
    _add(db, 'garmin_1', 'Ride')
    _add(db, '1234', 'Run')
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    _answer(db, 'garmin_1', 'use')
    assert _sport(db, 'garmin_1') == 'Run'
    assert [d['id'] for d in duplicates.parked_for(db, 'garmin_1')] == ['1234']


def test_a_friends_activity_is_not_listed(db):
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Martin')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Martin', 'http://127.0.0.1:9', 2)")
    _add(db, 'garmin_1', 'Ride', rider=2)
    _add(db, '1234', 'EBikeRide', rider=2)
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    assert merged_sport.conflicts(db) == []


def test_copies_set_aside_before_the_sport_column_get_it_from_their_row(db):
    _add(db, 'garmin_1', 'Ride')
    _add(db, '1234', 'EBikeRide')
    duplicates.park(db, '1234', 'garmin_1', 'Kept the Garmin recording.')
    db.execute('DROP INDEX idx_actdup_cover')          # newer than the columns, and on them
    db.execute('ALTER TABLE ActivityDuplicate DROP COLUMN sportChecked')
    db.execute('ALTER TABLE ActivityDuplicate DROP COLUMN sportType')
    duplicates.ensure_schema(db)
    assert db.execute("SELECT sportType FROM ActivityDuplicate WHERE id='1234'").fetchone()[0] == 'EBikeRide'
    assert len(merged_sport.conflicts(db, 1)) == 1


# ---------- Garmin's type, without asking Garmin ----------
def _seen(db, gid, type_key):
    from services import garmin_changes
    garmin_changes.ensure_schema(db)
    db.execute('INSERT INTO GarminSeen (garminId, summary) VALUES (?, ?)', [gid, json.dumps({'name': 'Ride', 'typeKey': type_key})])


def test_an_e_bike_ride_saved_as_a_ride_is_proposed_from_what_garmin_listed(db, monkeypatch):
    from services import garmin
    monkeypatch.setattr(garmin, '_client', lambda *a, **k: pytest.fail('Garmin was asked'), raising=False)
    _add(db, 'garmin_1', 'Ride')
    _add(db, 'garmin_2', 'Ride', day='2026-02-11')
    _add(db, 'garmin_3', 'EMountainBikeRide', day='2026-02-12')
    _seen(db, '1', 'e_bike_fitness')
    _seen(db, '2', 'cycling')
    _seen(db, '3', 'e_bike_mountain')
    assert sport_fix.from_seen(db) == {1: 1}
    [p] = sport_fix.pending(db, 1)
    assert (p['activityId'], p['oldSport'], p['newSport'], p['typeKey']) == ('garmin_1', 'Ride', 'EBikeRide', 'e_bike_fitness')
    assert sport_fix.count(db, 1) == 1
    assert sport_fix.from_seen(db) == {}                 # proposed once, not again at every start
    _answer(db, 'garmin_1', 'use')
    assert _sport(db, 'garmin_1') == 'EBikeRide' and sport_fix.count(db, 1) == 0


def test_a_proposal_kept_or_made_stale_is_not_offered(db):
    _add(db, 'garmin_1', 'Ride')
    _add(db, 'garmin_2', 'Ride', day='2026-02-11')
    _seen(db, '1', 'e_bike_fitness')
    _seen(db, '2', 'mountain_biking')
    sport_fix.from_seen(db)
    _answer(db, 'garmin_1', 'keep')                          # both kept as they are
    _answer(db, 'garmin_2', 'keep')
    assert sport_fix.from_seen(db) == {} and sport_fix.count(db, 1) == 0
    db.execute("DELETE FROM ActivityCheck WHERE kind='sport'")
    sport_fix.from_seen(db)
    convert.change_sport(db, None, 'garmin_1', 'EBikeRide')      # changed some other way meanwhile
    sport_fix.from_seen(db)
    assert [p['activityId'] for p in sport_fix.pending(db, 1)] == ['garmin_2']



def test_a_proposal_goes_once_garmin_has_the_sport_it_has_here(db):
    """Proposed from Garmin's rowing_v2; the rider then made it canoeing in Garmin, and a check took that in."""
    _add(db, 'garmin_1', 'Canoe')
    _seen(db, '1', 'rowing_v2')
    assert sport_fix.from_seen(db) == {1: 1}
    db.execute("UPDATE GarminSeen SET summary=? WHERE garminId='1'", [json.dumps({'name': 'Ride', 'typeKey': 'canoeing'})])
    assert sport_fix.from_seen(db) == {} and sport_fix.count(db, 1) == 0


def test_another_name_for_garmins_sport_is_not_offered_and_an_old_proposal_of_one_goes(db):
    """Strava's "Stand Up Paddling" is Garmin's stand_up_paddleboarding_v2 (Paddle): applying it would only rename it, and remove the recording set aside."""
    for gid, sport, key in (('1', 'Stand Up Paddling', 'stand_up_paddleboarding_v2'), ('2', 'Nordic Ski', 'cross_country_skiing_ws'),
                            ('3', 'Kitesurf', 'wind_kite_surfing'), ('4', 'Trail Run', 'trail_running'),
                            ('5', 'Stand Up Paddling', 'surfing')):            # a sport of its own: still offered
        _add(db, f'garmin_{gid}', sport, day=f'2026-02-1{gid}')
        _seen(db, gid, key)
    db.execute("INSERT INTO ActivityCheck (activityId, kind, status, detail, version, sport) VALUES ('garmin_1', 'sport', 'open', ?, 1, "
               "'Stand Up Paddling')", [json.dumps({'says': [{'by': 'garmin', 'sport': 'Paddle', 'typeKey': 'stand_up_paddleboarding_v2',
                                                                 'saved': 'Stand Up Paddling'}]})])     # asked by an older Headwind
    assert sport_fix.from_seen(db) == {1: 1}
    assert [(p['activityId'], p['newSport']) for p in sport_fix.pending(db, 1)] == [('garmin_5', 'Surf')]


def test_a_workout_saved_as_other_takes_garmins_strength_hiit_or_yoga(db):
    _add(db, 'garmin_1', 'Other')                                       # saved before Headwind knew Garmin's yoga
    _seen(db, '1', 'yoga')
    _add(db, 'garmin_2', 'Kitesurf', day='2026-02-11')                 # Garmin says only "other": the sport it has stays
    _seen(db, '2', 'other')
    assert sport_fix.from_seen(db) == {1: 1}
    assert _answer(db, 'garmin_1', 'garmin')                       # a workout already: not "that ride was not found"
    assert _sport(db, 'garmin_1') == 'Yoga'


def test_a_ride_changed_to_a_workout_long_ago_is_matched_through_its_garmin_id(db):
    """Before every sport was a row of Activity, changing a ride into a workout gave it an id of its own; its Garmin id is kept in originId."""
    for wid, gid, sport, key in (('wk_a', '1', 'Other', 'hiit'), ('wk_b', '2', 'Other', 'strength_training'), ('wk_c', '3', 'Workout', 'kiteboarding_v2'),
                                 ('wk_d', '4', 'Kitesurf', 'cycling'),         # picked by hand: Garmin's type is never offered over it
                                 ('wk_e', '5', 'Other', 'cycling'),            # nor made a ride again: someone made it a workout
                                 ('wk_f', '6', 'Other', 'auto_racing')):       # karting: still Other
        _add(db, wid, sport, day=f'2026-02-1{gid}')
        db.execute("UPDATE Activity SET source='converted', originId=? WHERE id=?", [f'garmin_{gid}', wid])
        _seen(db, gid, key)
    assert sport_fix.from_seen(db) == {1: 3}
    assert {p['activityId']: p['newSport'] for p in sport_fix.pending(db, 1)} == {'wk_a': 'HIIT', 'wk_b': 'Strength', 'wk_c': 'Kitesurf'}
    for wid in ('wk_a', 'wk_b', 'wk_c'):
        _answer(db, wid, 'use')
    assert [_sport(db, w) for w in ('wk_a', 'wk_b', 'wk_c', 'wk_d', 'wk_e')] == ['HIIT', 'Strength', 'Kitesurf', 'Kitesurf', 'Other']
    assert sport_fix.from_seen(db) == {}


# ---------- a ride on an e-bike ----------
@pytest.fixture
def bikes(db):
    return gear.create_bike(db, 1, 'Roadie'), gear.create_bike(db, 1, 'Amflow', kind='ebike')


def test_a_ride_put_on_an_e_bike_becomes_an_e_bike_ride_and_goes_back_off_it(db, bikes):
    road, ebike = bikes
    _add(db, 'r1', 'MountainBikeRide')
    gear.set_ride_bike(db, 'r1', ebike)
    assert (_sport(db, 'r1'), _sport(db, 'r1', 'sportBeforeBike')) == ('EMountainBikeRide', 'MountainBikeRide')     # a mountain bike ride stays one
    gear.set_ride_bike(db, 'r1', road)
    assert (_sport(db, 'r1'), _sport(db, 'r1', 'sportBeforeBike')) == ('MountainBikeRide', None)


def test_a_default_e_bike_given_automatically_says_nothing(db, bikes):
    road, ebike = bikes
    gear.set_default(db, 1, ebike)
    _add(db, 'r1', 'Ride')
    gear.on_ride_added(db, 'r1')
    assert db.execute("SELECT bikeId FROM Activity WHERE id='r1'").fetchone()[0] == ebike
    assert _sport(db, 'r1') == 'Ride'
    gear.apply_defaults(db, 1, dry_run=False)
    assert _sport(db, 'r1') == 'Ride'


def test_an_indoor_ride_on_an_e_bike_stays_indoor(db, bikes):
    _add(db, 'r1', 'VirtualRide')
    gear.set_ride_bike(db, 'r1', bikes[1])
    assert _sport(db, 'r1') == 'VirtualRide'


def test_a_bike_made_an_e_bike_makes_its_rides_e_bike_rides_and_back(db, bikes):
    road, _ = bikes
    _add(db, 'r1', 'Ride', bike=road)                    # chosen
    _add(db, 'r2', 'Ride', bike=road, bike_auto=road, day='2026-02-11')     # its default
    gear.update_bike(db, road, kind='ebike')
    assert (_sport(db, 'r1'), _sport(db, 'r2')) == ('EBikeRide', 'Ride')
    gear.update_bike(db, road, kind='road')
    assert (_sport(db, 'r1'), _sport(db, 'r2')) == ('Ride', 'Ride')


def test_a_sport_changed_by_hand_is_not_undone_off_the_e_bike(db, bikes):
    road, ebike = bikes
    _add(db, 'r1', 'Ride')
    gear.set_ride_bike(db, 'r1', ebike)
    convert.change_sport(db, None, 'r1', 'GravelRide')
    convert.change_sport(db, None, 'r1', 'EBikeRide')
    gear.set_ride_bike(db, 'r1', road)
    assert _sport(db, 'r1') == 'EBikeRide'


def test_rides_already_on_an_e_bike_are_made_e_bike_rides_once(db, bikes):
    road, ebike = bikes
    _add(db, 'r1', 'Ride', bike=ebike)                   # from before Headwind told a chosen bike from a default: counts as chosen
    _add(db, 'r2', 'Ride', bike=ebike, bike_auto=ebike, day='2026-02-11')
    _add(db, 'r3', 'Ride', bike=road, day='2026-02-12')
    db.execute('UPDATE Settings SET ebikeSportDone=0')
    res = gear.ebike_rides(db)
    assert res['ran'] and res['changed'] == [('r1', 'r1', 'Ride', '2026-02-10T09:00:00')]
    assert [_sport(db, i) for i in ('r1', 'r2', 'r3')] == ['EBikeRide', 'Ride', 'Ride']
    assert gear.ebike_rides(db) == {'ran': False, 'changed': []}


# ---------- the pages ----------
@pytest.fixture
def client(tmp_path, monkeypatch):
    class _NoThread:
        def __init__(self, *a, **kw): pass
        def start(self): pass
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'p.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        for i in range(2):
            day = f'2026-02-1{i}'
            _add(d, f'garmin_{i}', 'Ride', day=day)
            _add(d, f'12{i}', 'EBikeRide', day=day)
            duplicates.park(d, f'12{i}', f'garmin_{i}', 'Kept the Garmin recording.')
        d.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    c.app_ = app
    return c


def test_the_activity_page_asks_and_takes_the_other_sport(client):
    page = client.get('/activities/garmin_0').get_data(as_text=True)
    assert 'id="check-sport"' in page and 'Strava recorded it as E-bike ride, and Garmin as Ride.' in page
    assert 'action="/activities/garmin_0/checks/sport/use"' in page and 'Use E-bike ride' in page
    r = client.post('/activities/garmin_0/checks/sport/use')
    assert r.status_code == 302 and '/activities/garmin_0' in r.headers['Location']
    page = client.get('/activities/garmin_0').get_data(as_text=True)
    assert 'id="check-sport"' not in page and 'Sport Ride → E-bike ride' in page and '/changes/' in page     # kept, to undo


def test_the_dashboard_and_import_page_count_them_and_the_list_answers_them_at_once(client):
    assert '2 activities possibly have the wrong sport' in client.get('/dashboard').get_data(as_text=True)
    page = client.get('/import/review').get_data(as_text=True)
    assert '2 activities possibly have the wrong sport' in page and 'check=sport' in page
    page = client.get('/activities?check=sport').get_data(as_text=True)
    assert 'data-check="sport" data-answer="use"' in page
    r = client.post('/checks/sport/use', data={'id': ['garmin_0', 'garmin_1'], 'back': '/activities?check=sport'})
    assert r.status_code == 302
    with client.app_.app_context():
        d = database.get_db()
        assert [x[0] for x in d.execute("SELECT sportType FROM Activity WHERE id LIKE 'garmin_%' ORDER BY id")] == ['EBikeRide', 'EBikeRide']
    assert 'may have the wrong sport' not in client.get('/import/review').get_data(as_text=True)
