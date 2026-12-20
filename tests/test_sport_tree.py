"""Sports in tiers (services/sports.TREE): each family, then its sports. Every sport menu, filter and picker reads the one tree; family() places any
name in it; the sport filter, favourites and goals pick by family; database._step_26 renames what an older Headwind stored."""
import json

import pytest
from flask import Flask
from werkzeug.datastructures import MultiDict

import database
from services import favourites, goals, kit, sports
from services.sport_filter import SportFilter

# Names from every source: Strava's export and GPX, Garmin's types, FIT sport + sub-sport (as 'sport/sub'), Apple's workout types.
SOURCE_NAMES = (
    'Ride', 'Virtual Ride', 'E-Bike Ride', 'E-Mountain Bike Ride', 'Mountain Bike Ride', 'Gravel Ride', 'Handcycle', 'Run', 'Trail Run',
    'Virtual Run', 'Walk', 'Hike', 'Swim', 'Alpine Ski', 'Backcountry Ski', 'Nordic Ski', 'Snowboard', 'Snowshoe', 'Ice Skate',
    'Inline Skate', 'Kitesurf', 'Windsurf', 'Surfing', 'Sail', 'Stand Up Paddling', 'Kayaking', 'Canoeing', 'Rowing', 'Virtual Row',
    'Water Sport', 'Rock Climb', 'Golf', 'Weight Training', 'Crossfit', 'Workout', 'Yoga', 'Pilates', 'HIIT', 'Elliptical', 'Stair-Stepper',
    'Tennis', 'Padel', 'Pickleball', 'Squash', 'Badminton', 'Racquetball', 'Table Tennis', 'Soccer',
    'cycling', 'mountain_biking', 'e_enduro_mtb', 'indoor_cycling', 'trail_running', 'treadmill_running', 'lap_swimming',
    'open_water_swimming', 'resort_skiing', 'resort_snowboarding', 'backcountry_skiing', 'cross_country_classic_skiing', 'snowshoeing',
    'stand_up_paddleboarding_v2', 'kayaking_v2', 'whitewater_rafting_kayaking', 'sailing_v2', 'windsurfing', 'kiteboarding_v2', 'surfing_v2',
    'rowing_v2', 'indoor_rowing', 'strength_training', 'pilates', 'elliptical', 'stair_climbing', 'tennis', 'padel', 'pickleball',
    'platform_tennis', 'table_tennis', 'inline_skating', 'golf', 'rock_climbing', 'something_new',
    'DownhillSkiing', 'CrossCountrySkiing', 'Snowboarding', 'TraditionalStrengthTraining', 'HighIntensityIntervalTraining', 'MindAndBody',
    'StandUpPaddling', 'AlpineSki', 'EMountainBikeRide', 'TableTennis',
)


def test_every_sport_sits_in_exactly_one_family():
    seen = [s for f in sports.FAMILIES for s in sports.FAMILY_SPORTS[f]]
    assert len(seen) == len(set(seen)) == len(sports.SPORTS)
    for f in sports.FAMILIES:
        for s in sports.FAMILY_SPORTS[f]:
            assert sports.family(s) == f, s


def test_the_ride_family_is_exactly_is_ride():
    assert set(sports.FAMILY_SPORTS['ride']) == {s for s in sports.SPORTS if sports.is_ride(s)} == set(sports.RIDES)
    for name in [sports.from_type(n) for n in SOURCE_NAMES] + list(sports.STRAVA_NAMES) + ['Handcycle', 'Soccer', '', None]:   # what's stored
        assert (sports.family(name) == 'ride') == sports.is_ride(name), name


@pytest.mark.parametrize('name', SOURCE_NAMES)
def test_every_name_from_every_source_lands_in_a_family(name):
    assert sports.family(name) in sports.FAMILIES
    assert sports.from_type(name) in sports.SPORTS


@pytest.mark.parametrize('name, family', [
    ('Alpine Ski', 'snow'), ('resort_skiing', 'snow'), ('Stand Up Paddling', 'water'), ('Kayaking', 'water'), ('indoor_rowing', 'water'),
    ('Trail Run', 'run'), ('treadmill_running', 'run'), ('Hike', 'walk'), ('lap_swimming', 'swim'), ('Weight Training', 'gym'),
    ('Workout', 'gym'), ('Pilates', 'gym'), ('padel', 'racket'), ('Table Tennis', 'racket'), ('Golf', 'other'), ('Soccer', 'other'),
    ('E-Mountain Bike Ride', 'ride'), ('Handcycle', 'ride'),
])
def test_names_land_where_a_person_would_look(name, family):
    assert sports.family(name) == family


def test_rackets_are_timed_only_and_padel_is_never_a_paddle():
    assert set(sports.FAMILY_SPORTS['racket']) <= set(sports.NO_DISTANCE)
    assert sports.from_type('padel') == 'Padel' and sports.from_type('paddle_tennis') == 'Padel' and not sports.on_water('Padel')


def test_stat_groups_still_add_runs_and_walks_together():
    assert {sports.stat_group(s) for s in sports.FAMILY_SPORTS['run'] + sports.FAMILY_SPORTS['walk']} == {'foot'}
    assert favourites.group_of('group:run') == favourites.group_of('group:walk') == favourites.group_of('group:foot') == 'foot'
    assert favourites.group_of('group:swim') == 'swim' and favourites.group_of('group:water') == 'water'
    assert goals.check('distance', ['group:run', 'group:walk']) is None
    assert goals.check('distance', ['group:water'])                  # a kayak's distance doesn't add to a surf's
    assert goals.check('distance', ['group:ride', 'group:run'])


def test_the_segment_families_are_their_own():
    assert sports.SEGMENT_FAMILIES == ('ride', 'foot', 'swim', 'paddle', 'wind', 'snow', 'skate')
    assert sports.segment_family('Trail Run') == 'foot' and sports.segment_family('Alpine Ski') == 'snow' and sports.segment_family('Surf') is None
    # every sport in the tree is in one family or none, and each family past ride and on foot has sports
    fams = {sports.segment_family(s) for s in sports.SPORTS}
    assert fams == set(sports.SEGMENT_FAMILIES) | {None}


def test_kit_defaults_fall_back_to_a_family_that_shares_its_kit(db):
    shoes = kit.create(db, 1, 'Road shoes', sports_=['Run'])
    goggles = kit.create(db, 1, 'Goggles', sports_=['Swim'])
    kit.create(db, 1, 'Surfboard', sports_=['Surf'])
    assert kit.default_for(db, 1, 'TrailRun') == kit.default_for(db, 1, 'VirtualRun') == shoes
    assert kit.default_for(db, 1, 'PoolSwim') == goggles
    assert kit.default_for(db, 1, 'Kayak') is None                   # a kayak isn't a surfboard
    assert 'Ride' not in kit.DEFAULT_SPORTS and 'AlpineSki' in kit.DEFAULT_SPORTS


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        yield d


def _add(db, aid, sport, **cols):
    names = ['id', 'name', 'type', 'sportType', 'riderId', 'startDateLocal', 'distance', 'movingTime'] + list(cols)
    db.execute(f"INSERT INTO Activity ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
               [aid, aid, sport, sport, 1, '2026-10-01T08:00:00', 5000, 1800] + list(cols.values()))


def test_a_family_filter_matches_what_the_old_groups_did(db):
    for aid, sport in (('r', 'Ride'), ('z', 'VirtualRide'), ('e', 'EBikeRide'), ('run', 'Run'), ('tr', 'TrailRun'), ('w', 'Walk'),
                       ('h', 'Hike'), ('s', 'Swim'), ('ps', 'PoolSwim'), ('k', 'Kayak'), ('g', 'Golf')):
        _add(db, aid, sport)
    db.commit()

    def kept(**args):
        return set(SportFilter(db, 1, MultiDict(args)).kept)
    every = {s for s, _ in SportFilter(db, 1, MultiDict()).sports}
    for old in ('ride', 'swim'):
        assert kept(group=old) == {s for s in every if sports.stat_group(s) == old}
    assert kept(group='run') | kept(group='walk') == kept(group='foot') == {s for s in every if sports.stat_group(s) == 'foot'}
    assert kept(group='water') == {'Kayak'} and kept(group='Golf') == {'Golf'}          # a family, and a one-sport group from an older link
    sf = SportFilter(db, 1, MultiDict())
    assert [f['key'] for f in sf.tree] == ['ride', 'run', 'walk', 'swim', 'water', 'other']
    assert [s for s, _, _ in sf.tree[0]['sports']] == ['Ride', 'EBikeRide', 'VirtualRide']
    assert [g for _, _, g, _ in sf.shortcuts()] == ['ride', 'run', 'walk', 'swim', 'water', 'other']


def test_step_26_renames_spellings_rederives_from_garmin_and_splits_foot(db):
    from services import garmin_changes
    garmin_changes.ensure_schema(db)
    db.execute('''CREATE TABLE IF NOT EXISTS SportFix (activityId TEXT PRIMARY KEY, riderId INTEGER NOT NULL, name TEXT, startDateLocal TEXT,
                  distance REAL, oldSport TEXT, newSport TEXT NOT NULL, typeKey TEXT, status TEXT NOT NULL DEFAULT 'pending', error TEXT)''')   # step 48 moves it
    _add(db, 'strava_1', 'Alpine Ski')
    _add(db, 'strava_2', 'Stand Up Paddling')
    _add(db, 'garmin_1', 'Ski')
    _add(db, 'garmin_2', 'Paddle')
    _add(db, 'garmin_3', 'Run')
    _add(db, 'garmin_4', 'Run')                                          # the athlete said to keep its sport
    _add(db, 'garmin_5', 'Walk')                                         # a sport picked by hand, not the old name of Garmin's type
    _add(db, 'wk_1', 'Paddle')                                           # no Garmin type saved: stays
    _add(db, 'e_1', 'EBikeRide', sportBeforeBike='MountainBikeRide')
    _add(db, 'e_2', 'EBikeRide', sportBeforeBike='Ride')
    for gid, key in (('1', 'resort_skiing'), ('2', 'kayaking_v2'), ('3', 'trail_running'), ('4', 'trail_running'), ('5', 'hiking')):
        db.execute('INSERT INTO GarminSeen (garminId, summary) VALUES (?, ?)', [gid, json.dumps({'typeKey': key})])
    db.execute("INSERT INTO SportFix (activityId, riderId, oldSport, newSport, status) VALUES ('garmin_4', 1, 'Run', 'TrailRun', 'kept')")
    db.execute("""UPDATE Settings SET favouriteSports='["group:foot", "sport:Swim", "sport:Alpine Ski"]',
                  aiAutoSports='["group:ride", "group:foot", "sport:Swim", "sport:Other"]', exerciseSports='["group:foot"]' WHERE id=1""")
    db.execute("""INSERT INTO Goal (riderId, metric, period, sport, sports, target) VALUES (1, 'count', 'week', 'foot', '["group:foot", "group:run"]', 3)""")
    db.execute("INSERT INTO KitDefault (riderId, sport, kitId) VALUES (1, 'StandUpPaddling', 7)")
    db.execute('PRAGMA user_version = 25')
    db.commit()
    database.migrate_db()
    got = dict(db.execute('SELECT id, sportType FROM Activity').fetchall())
    assert got == {'strava_1': 'AlpineSki', 'strava_2': 'StandUpPaddle', 'garmin_1': 'AlpineSki', 'garmin_2': 'Kayak', 'garmin_3': 'TrailRun',
                   'garmin_4': 'Run', 'garmin_5': 'Walk', 'wk_1': 'Paddle', 'e_1': 'EMountainBikeRide', 'e_2': 'EBikeRide'}
    assert tuple(db.execute("SELECT status, answer FROM ActivityCheck WHERE activityId='garmin_4' AND kind='sport'").fetchone()) == ('kept', 'keep')   # step 48
    s = db.execute('SELECT favouriteSports, aiAutoSports, exerciseSports FROM Settings WHERE id=1').fetchone()
    assert [json.loads(v) for v in s] == [['group:run', 'group:walk', 'sport:Swim', 'sport:AlpineSki'],       # a sidebar item stays one item
                                          ['group:ride', 'group:run', 'group:walk', 'sport:Swim', 'sport:PoolSwim', 'sport:OpenWaterSwim', 'sport:Other'],
                                          ['group:run', 'group:walk']]                  # a set that counted swims still counts the pool ones
    assert json.loads(db.execute('SELECT sports FROM Goal').fetchone()[0]) == ['group:run', 'group:walk']
    assert sorted(r[0] for r in db.execute("SELECT sport FROM KitDefault")) == ['StandUpPaddle']
    db.execute("DELETE FROM KitDefault")
    db.execute("INSERT INTO KitDefault (riderId, sport, kitId) VALUES (1, 'Paddle', 7), (1, 'Kayak', 8)")
    db.execute('PRAGMA user_version = 25')
    db.commit()
    database.migrate_db()
    assert dict(db.execute("SELECT sport, kitId FROM KitDefault").fetchall()) == {'Paddle': 7, 'Kayak': 8, 'StandUpPaddle': 7, 'Canoe': 7}   # not Padel: a racket
    assert db.execute("SELECT COUNT(*) FROM Goal WHERE sports LIKE '%group:foot%'").fetchone()[0] == 0
    assert db.execute('PRAGMA user_version').fetchone()[0] == database.LATEST


def test_every_segment_family_has_its_speeds_labels_and_race_class():
    from services import segment_race, segments
    for f in sports.SEGMENT_FAMILIES:
        assert segments.MIN_SPEED_MPS[f] < segments.MAX_SPEED_MPS[f]
        assert sports.SEGMENT_FAMILY_LABELS[f] and sports.SEGMENT_FAMILY_ICONS[f] and sports.SEGMENT_FAMILY_SPORTS[f] and sports.SEGMENT_FAMILY_NOUNS[f]
        assert f in segment_race.CLASS_FAMILY.values() and segment_race.check(f if f != 'ride' else 'bike') is None
