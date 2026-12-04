"""One sport, one spelling: Strava's "Virtual Ride", "E-Bike Ride", ... are saved as Headwind's VirtualRide, EBikeRide, ... (sports.canonical), by the
Strava import, by a friend's sync and, for activities already saved, by a start-up repair (services/sport_fix.fix_spellings). Before, a rider with
both a Strava import and a Garmin sync saw "Indoor ride" twice in the sport filter."""
import pytest
from flask import Flask
from werkzeug.datastructures import MultiDict

import database
from routes import friends
from services import sport_fix, sports, tasks
from services.sport_filter import SportFilter
from tests.test_strava_gear import row, run_import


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


def add(db, aid, sport):
    db.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDateLocal, distance, movingTime, rawData) "
               "VALUES (?, ?, ?, ?, 1, '2026-10-01T08:00:00', 20000, 3600, '{}')", [aid, aid, sport, sport])


def sport_of(db, aid):
    return tuple(db.execute('SELECT sportType, type FROM Activity WHERE id=?', [aid]).fetchone())


def test_canonical():
    assert [sports.canonical(s) for s in ('Virtual Ride', 'Virtual Run', 'E-Bike Ride', 'Mountain Bike Ride', 'Gravel Ride')] == \
        ['VirtualRide', 'VirtualRun', 'EBikeRide', 'MountainBikeRide', 'GravelRide']
    assert [sports.canonical(s) for s in ('Trail Run', 'E-Mountain Bike Ride', 'Alpine Ski', 'Stand Up Paddling', 'Kayaking', 'Surfing', 'Water Sport')] == \
        ['TrailRun', 'EMountainBikeRide', 'AlpineSki', 'StandUpPaddle', 'Kayak', 'Surf', 'WaterSport']      # the sport tree's names
    assert [sports.canonical(s) for s in ('VirtualRide', 'Ride', 'Soccer', 'Windsurf', '', None)] == \
        ['VirtualRide', 'Ride', 'Soccer', 'Windsurf', '', None]          # no other name of Headwind's for these: kept as they are
    for strava, ours in sports.STRAVA_NAMES.items():                                       # the same sport to every test that reads one
        if ours in sports.NO_DISTANCE:                                                       # more than a spelling: tested below
            continue
        assert ours in sports.SPORTS, strava
        assert (sports.is_ride(strava), sports.is_virtual(strava), sports.is_ebike(strava), sports.segment_family(strava), sports.family(strava),
                sports.rate_style(strava), sports.on_water(strava)) == \
               (sports.is_ride(ours), sports.is_virtual(ours), sports.is_ebike(ours), sports.segment_family(ours), sports.family(ours),
                sports.rate_style(ours), sports.on_water(ours)), strava
        assert sports.stat_group(strava) in (sports.stat_group(ours), strava)                 # its own distances, under either name


def test_activities_already_saved_take_headwinds_name_and_the_filter_lists_each_sport_once(db):
    for aid, sport in (('strava_z', 'Virtual Ride'), ('garmin_z', 'VirtualRide'), ('strava_e', 'E-Bike Ride'), ('strava_vr', 'Virtual Run'),
                       ('strava_trail', 'Trail Run'), ('road', 'Ride')):
        add(db, aid, sport)
    db.commit()
    assert [s for s, _ in SportFilter(db, 1, MultiDict()).sports].count('Virtual Ride') == 1
    assert sport_fix.fix_spellings(db) == {'Virtual Ride': 1, 'E-Bike Ride': 1, 'Virtual Run': 1, 'Trail Run': 1}
    assert sport_of(db, 'strava_z') == sport_of(db, 'garmin_z') == ('VirtualRide', 'VirtualRide')
    assert sport_of(db, 'strava_e') == ('EBikeRide', 'EBikeRide') and sport_of(db, 'strava_vr') == ('VirtualRun', 'VirtualRun')
    assert sport_of(db, 'strava_trail') == ('TrailRun', 'TrailRun')
    assert dict(SportFilter(db, 1, MultiDict()).sports)['VirtualRide'] == 2
    labels = [sports.label(s) for s, _ in SportFilter(db, 1, MultiDict()).sports]
    assert len(labels) == len(set(labels))
    assert sport_fix.fix_spellings(db) == {}                                              # nothing left: the next start does nothing


def test_the_start_up_repair_runs_and_says_what_it_did(db):
    add(db, 'strava_z', 'Virtual Ride'); add(db, 'strava_z2', 'Virtual Ride'); db.commit()
    database.migrate_db()
    assert sport_of(db, 'strava_z') == ('VirtualRide', 'VirtualRide')
    rec = tasks.last(db, 'startup:strava_spellings')
    assert rec and '2 Virtual Ride → VirtualRide (Indoor ride)' in rec['result']


def test_the_strava_import_saves_headwinds_name(db):
    run_import(db, [row('z', 'Oct 17, 2026', 'Virtual Ride'), row('e', 'Oct 16, 2026', 'E-Bike Ride'), row('t', 'Oct 15, 2026', 'Trail Run', km=8)])
    assert sport_of(db, 'z') == ('VirtualRide', 'VirtualRide') and sport_of(db, 'e') == ('EBikeRide', 'EBikeRide')
    assert sport_of(db, 't') == ('TrailRun', 'TrailRun')


def test_a_friend_on_an_older_headwind_is_saved_with_headwinds_name_and_not_changed_on_every_sync(db):
    obj = {'id': '6631286820', 'name': 'Zwift', 'sportType': 'Virtual Ride', 'startDateLocal': '2026-10-01T08:00:00', 'distance': 20000}
    aid, kind = friends._store_ride(db, 1, 1, obj)
    assert kind == 'new' and sport_of(db, aid) == ('VirtualRide', 'VirtualRide')
    assert friends._store_ride(db, 1, 1, obj)[1] is None


def test_stravas_weight_training_and_hiit_are_strength_and_hiit_and_their_defaults_follow(db):
    from services import kit
    assert [sports.canonical(s) for s in ('Weight Training', 'Crossfit', 'High Intensity Interval Training', 'Yoga', 'Workout', 'Pilates')] == \
        ['Strength', 'Strength', 'HIIT', 'Yoga', 'Workout', 'Pilates']
    assert all(sports.from_type(s) == o for s, o in sports.STRAVA_NAMES.items() if o in sports.NO_DISTANCE)    # what a file of theirs gets
    add(db, 'gym', 'Weight Training'); add(db, 'box', 'Crossfit'); add(db, 'hiit', 'High Intensity Interval Training'); add(db, 'flow', 'Yoga')
    gloves, shoes = kit.create(db, 1, 'Gloves', kind='other'), kit.create(db, 1, 'Lifters', kind='shoes')
    db.execute("INSERT INTO KitDefault (riderId, sport, kitId) VALUES (1, 'WeightTraining', ?), (1, 'Crossfit', ?), (1, 'Strength', ?)",
               [gloves, gloves, shoes])
    db.commit()
    assert sport_fix.fix_spellings(db) == {'Weight Training': 1, 'Crossfit': 1, 'High Intensity Interval Training': 1}
    assert [sport_of(db, a)[0] for a in ('gym', 'box', 'hiit', 'flow')] == ['Strength', 'Strength', 'HIIT', 'Yoga']
    assert [tuple(r) for r in db.execute('SELECT sport, kitId FROM KitDefault ORDER BY sport')] == [('Strength', shoes)]    # the one Strength had stays
    run_import(db, [row('w', 'Oct 17, 2026', 'Weight Training', km=0)])
    assert sport_of(db, 'w') == ('Strength', 'Strength')
