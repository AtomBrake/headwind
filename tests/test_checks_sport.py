"""The sport and the gear of an activity recorded twice as kinds of check (services/checks/sport.py, merged_gear.py, docs/CHECKS-PLAN.md step
4): the move from SportGuess, SportFix and ActivityDuplicate's sportChecked and gearChecked with every answer kept, one question for sources
that agree and a button each for sources that don't, answers and undo with what a change of sport takes with it, a change by hand settling
it, the selection bar and the phone API. Throwaway DB, no network."""
import json

import pytest
from flask import Flask

import database
from services import checks, duplicates, gear, merged_sport, sport_fix
from services.checks import NotWaiting, merged_gear, sport
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)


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


def add(db, aid, sport_='Ride', bike=None, kit_id=None, day='2026-02-10', rider=1, calories=600):
    db.execute('''INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, bikeId,
                                        kitId, calories, caloriesRaw)
                  VALUES (?, ?, ?, ?, ?, ?, ?, 8000, 3000, 3000, ?, ?, ?, ?)''',
               [aid, aid, sport_, sport_, rider, f'{day}T09:00:00Z', f'{day}T09:00:00', bike, kit_id, calories, calories])


def park(db, copy, under, sport_):
    add(db, copy, sport_)
    duplicates.park(db, copy, under, 'Kept the Garmin recording.')


def _sport(db, aid):
    return db.execute('SELECT sportType FROM Activity WHERE id=?', [aid]).fetchone()[0]


def _status(db, aid, kind='sport'):
    r = checks.row(db, aid, kind)
    return r and (r['status'], r['answer'])


def test_the_step_is_registered():
    assert database.STEPS[47] == (database._step_48, True) and database.LATEST >= 48
    assert list(checks.kinds())[:2] == ['sport', 'merged_gear'] and list(checks.kinds())[-1] == 'looks_wrong'    # re-run order
    assert list(checks.shown())[:5] == ['looks_wrong', 'sport', 'climb', 'uplift', 'merged_gear']              # the order they're met in


# ---------- the move ----------

def _old_tables(db):
    """SportGuess and SportFix as Headwind before step 48 kept them."""
    db.execute('''CREATE TABLE SportGuess (activityId TEXT PRIMARY KEY, fileSport TEXT, savedSport TEXT NOT NULL, guess TEXT NOT NULL,
                  status TEXT NOT NULL DEFAULT 'pending')''')
    db.execute('''CREATE TABLE SportFix (activityId TEXT PRIMARY KEY, riderId INTEGER NOT NULL, name TEXT, startDateLocal TEXT, distance REAL,
                  oldSport TEXT, newSport TEXT NOT NULL, typeKey TEXT, status TEXT NOT NULL DEFAULT 'pending', error TEXT)''')


def test_every_old_answer_comes_through(db):
    amflow, charles = gear.create_bike(db, 1, 'Amflow'), gear.create_bike(db, 1, 'Charles')
    add(db, 'imp_run')                                      # the pace says Run: still asked
    add(db, 'imp_slow', day='2026-02-11')                   # the pace said Run, the athlete said Ride
    add(db, 'imp_hike', 'Hike', day='2026-02-12')           # the pace said Walk, then it was changed by hand: nothing to ask
    add(db, 'garmin_1', day='2026-02-13')                   # Garmin says e-bike: still asked
    add(db, 'garmin_2', day='2026-02-14')                   # Garmin says mountain bike, the athlete kept Ride
    add(db, 'garmin_3', day='2026-02-15', bike=amflow)      # its Strava copy says E-Bike Ride, on Charles: both kept as they are
    park(db, '1203', 'garmin_3', 'EBikeRide')
    add(db, 'garmin_4', day='2026-02-16')                   # its Strava copy says Run: never answered, so asked by the refresh
    park(db, '1204', 'garmin_4', 'Run')
    db.execute("UPDATE ActivityDuplicate SET sportChecked=1, gearChecked=1, bikeId=? WHERE id='1203'", [charles])
    db.execute("DELETE FROM ActivityCheck")
    _old_tables(db)
    db.executemany('INSERT INTO SportGuess VALUES (?, ?, ?, ?, ?)', [('imp_run', 'Biking', 'Ride', 'Run', 'pending'),
                                                                       ('imp_slow', None, 'Ride', 'Run', 'kept'),
                                                                       ('imp_hike', None, 'Ride', 'Walk', 'pending'),
                                                                       ('imp_gone', None, 'Ride', 'Run', 'pending')])
    db.executemany('INSERT INTO SportFix (activityId, riderId, oldSport, newSport, typeKey, status) VALUES (?, 1, ?, ?, ?, ?)',
                   [('garmin_1', 'Ride', 'EBikeRide', 'e_bike_fitness', 'pending'), ('garmin_2', 'Ride', 'MountainBikeRide', 'mountain_biking', 'kept')])

    database._step_48(db)
    got = {r['activityId']: (r['status'], r['answer']) for r in db.execute("SELECT * FROM ActivityCheck WHERE kind='sport'")}
    assert got == {'imp_run': ('open', None), 'imp_slow': ('kept', 'keep'), 'imp_hike': ('fine', None), 'garmin_1': ('open', None),
                   'garmin_2': ('kept', 'keep'), 'garmin_3': ('kept', 'keep')}
    assert _status(db, 'garmin_3', 'merged_gear') == ('kept', 'keep')
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name IN ('SportGuess', 'SportFix')").fetchone()
    assert sport.asking(db, 'imp_run') == {'by': 'pace', 'sport': 'Run', 'file': 'Biking', 'saved': 'Ride'}
    assert sport.asking(db, 'garmin_1')['typeKey'] == 'e_bike_fitness'
    assert [h['what'] for h in checks.history(db, 'garmin_2')] == [
        'The sport kept as it is, though another was suggested: Ride, though Garmin\'s type said Mountain bike ride']

    assert [(c['kind'], c['n']) for c in checks.counts(db, 1)] == [('sport', 3)]      # garmin_4 found by the refresh; garmin_3 not again
    assert sport.asking(db, 'garmin_4')['by'] == 'other' and merged_sport.conflicts(db, 1)[0]['id'] == 'garmin_4'
    assert merged_gear.refresh(db, 1) == 0 and checks.row(db, 'garmin_3', 'merged_gear')['status'] == 'kept'


# ---------- asking ----------

def test_sources_that_agree_ask_once_and_those_that_dont_ask_each(db):
    add(db, 'garmin_1')
    park(db, '1201', 'garmin_1', 'EBikeRide')
    assert sport.note_garmin(db, 'garmin_1', 'EBikeRide', 'e_bike_fitness')
    [f] = checks.findings(db, 'garmin_1', 1)
    assert f['title'] == 'Was this an e-bike ride?' and [a['id'] for a in f['answers']] == ['use', 'keep']
    assert [e['by'] for e in f['sport']['says']] == ['garmin', 'other'] and f['sport']['suggested'] == ['EBikeRide']

    add(db, 'garmin_2', day='2026-02-11')
    park(db, '1202', 'garmin_2', 'EBikeRide')
    sport.note_garmin(db, 'garmin_2', 'MountainBikeRide', 'mountain_biking')
    [f] = checks.findings(db, 'garmin_2', 1)
    assert f['title'] == 'What sport was this?'
    assert [(a['id'], a['label']) for a in f['answers']] == [('garmin', 'Use Mountain bike ride'), ('other', 'Use E-bike ride'),
                                                             ('keep', 'Ride is right')]
    with pytest.raises(NotWaiting):
        checks.answer(db, 'garmin_2', 1, 'sport', 'use')    # they don't agree: pick one
    assert checks.answer_many(db, ['garmin_1', 'garmin_2'], 1, 'sport', 'use') == {'done': 1, 'not_waiting': 1, 'failed': 0}
    assert (_sport(db, 'garmin_1'), _sport(db, 'garmin_2')) == ('EBikeRide', 'Ride')
    checks.answer(db, 'garmin_2', 1, 'sport', 'other')
    assert _sport(db, 'garmin_2') == 'EBikeRide' and [d['id'] for d in duplicates.parked_for(db, 'garmin_2')] == ['1202']


def test_two_copies_that_say_the_same_sport_are_one_sentence_and_the_change_is_said_as_one_not_yet_made(db):
    add(db, 'garmin_3', 'OpenWaterSwim')
    park(db, '1203', 'garmin_3', 'Swim')
    park(db, 'wk_3', 'garmin_3', 'Swim')
    [f] = checks.findings(db, 'garmin_3', 1)
    assert f['text'].count('recorded it as Swim') == 1 and ' and ' in f['text'].split('recorded it as Swim')[0]
    assert f['text'].endswith('Changed to Swim, it would count as Swim in your totals and filters instead of Open-water swim.')


def test_evidence_that_no_longer_stands_goes_and_a_friends_is_never_asked(db):
    add(db, 'imp_1')
    assert sport.note_pace(db, 'imp_1', 'Run', None) and checks.counts(db, 1)
    db.execute("UPDATE Activity SET sportType='GravelRide' WHERE id='imp_1'")       # changed on a path that doesn't say (a re-import, say)
    assert checks.counts(db, 1) == [] and _status(db, 'imp_1') == ('fine', None)
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'http://127.0.0.1:9', 2)")
    add(db, 'garmin_9', rider=2)
    assert not sport.note_garmin(db, 'garmin_9', 'Swim', 'lap_swimming') and checks.row(db, 'garmin_9', 'sport') is None


# ---------- answers and undo ----------

def test_a_ride_made_a_run_loses_its_bike_and_its_undo_gives_back_sport_bike_calories_and_name(db):
    amflow = gear.create_bike(db, 1, 'Amflow')
    add(db, 'imp_1', bike=amflow, calories=612)
    sport.note_pace(db, 'imp_1', 'Run', 'Biking')
    checks.answer(db, 'imp_1', 1, 'sport', 'use')
    r = db.execute("SELECT sportType, bikeId, calories FROM Activity WHERE id='imp_1'").fetchone()
    assert r['sportType'] == 'Run' and r['bikeId'] is None and r['calories'] != 612
    assert _status(db, 'imp_1') == ('fixed', 'use')
    [h] = checks.history(db, 'imp_1')
    assert h['what'] == 'The sport suggested, in place of the one it was saved with' and h['can_undo']
    assert [(x['column'], x['before'], x['after']) for x in h['figures']][0] == ('sportType', 'Ride', 'Run')
    [f] = checks.findings(db, 'imp_1', 1)                                            # the phone's undo, as the climb's revert
    assert (f['waiting'], [a['id'] for a in f['answers']]) == (False, ['undo'])

    checks.undo(db, 'imp_1', 1, h['id'])
    r = db.execute("SELECT sportType, bikeId, calories, name FROM Activity WHERE id='imp_1'").fetchone()
    assert tuple(r) == ('Ride', amflow, 612, 'imp_1')
    assert _status(db, 'imp_1') == ('open', None) and checks.findings(db, 'imp_1', 1)[0]['waiting']     # asked again
    assert checks.history(db, 'imp_1')[0]['undone']


def test_keep_is_for_good(db):
    add(db, 'garmin_1')
    sport.note_garmin(db, 'garmin_1', 'MountainBikeRide', 'mountain_biking')
    checks.answer(db, 'garmin_1', 1, 'sport', 'keep')
    assert _status(db, 'garmin_1') == ('kept', 'keep') and checks.findings(db, 'garmin_1', 1) == []
    park(db, '1201', 'garmin_1', 'EBikeRide')                                        # a copy that says another arrives later
    assert not sport.note_garmin(db, 'garmin_1', 'GravelRide', 'gravel_cycling')
    assert checks.counts(db, 1) == [] and merged_sport.conflicts(db, 1) == []
    assert sport_fix.from_seen(db) == {}


def test_a_change_by_hand_is_kept_settles_the_question_and_undoes(db):
    add(db, 'imp_1')
    sport.note_pace(db, 'imp_1', 'Walk', None)
    sport.change(db, 'imp_1', 'Hike')                                                # the type card, the selection bar's Type…, the phone
    assert _status(db, 'imp_1') == ('fixed', 'set') and checks.findings(db, 'imp_1', 1) == []
    [h] = checks.history(db, 'imp_1')
    assert h['what'] == 'The sport changed by hand' and h['can_undo']
    with pytest.raises(NotWaiting):
        checks.answer(db, 'imp_1', 1, 'sport', 'undo')                               # the question's undo is for its own answers
    checks.undo(db, 'imp_1', 1, h['id'])                                             # the Changes card's
    assert _sport(db, 'imp_1') == 'Ride' and _status(db, 'imp_1') == ('open', None)
    add(db, 'imp_2', day='2026-02-11')
    sport.change(db, 'imp_2', 'Walk')                                                # nothing asked: still kept, and settles what comes later
    assert _status(db, 'imp_2') == ('fixed', 'set') and not sport.note_garmin(db, 'imp_2', 'Run', 'running')


def test_a_new_sport_is_checked_again_by_looks_wrong(db):
    add(db, 'garmin_1')
    db.execute("UPDATE Activity SET distance=140, movingTime=600, elapsedTime=600 WHERE id='garmin_1'")     # a 140 m "ride": a blip
    from services import sanity
    sanity.flag(db, 'garmin_1')
    assert _status(db, 'garmin_1', 'looks_wrong') == ('open', None)
    sport.note_garmin(db, 'garmin_1', 'PoolSwim', 'lap_swimming')
    checks.answer(db, 'garmin_1', 1, 'sport', 'use')
    assert _status(db, 'garmin_1', 'looks_wrong')[0] in ('fine', 'fixed')            # no blip as a swim (services/checks.changed)


# ---------- the phone ----------

def test_the_phone_gets_it_and_answers_it(phone):
    with phone.app_.app_context():
        d = database.get_db()
        add(d, 'imp_1')
        sport.note_pace(d, 'imp_1', 'Run', 'Biking')
        d.commit()
    assert phone.get('/api/v1/ping', headers=phone.H).get_json()['api'] >= 14
    [f] = phone.get('/api/v1/activities/imp_1', headers=phone.H).get_json()['findings']
    assert f['kind'] == 'sport' and f['waiting'] and [a['id'] for a in f['answers']] == ['use', 'keep']
    assert f['sport']['says'][0]['by'] == 'pace' and 'a runner' in f['text']
    r = phone.post('/api/v1/activities/imp_1/findings/sport/use', headers=phone.H)
    assert r.status_code == 200 and [a['id'] for a in r.get_json()['findings'][0]['answers']] == ['undo']
    assert phone.post('/api/v1/activities/imp_1/findings/sport/keep', headers=phone.H).status_code == 409
    assert phone.post('/api/v1/activities/imp_1/findings/sport/undo', headers=phone.H).status_code == 200
    assert phone.get('/api/v1/activities/imp_1', headers=phone.H).get_json()['findings'][0]['waiting']
    r = phone.post('/api/v1/activities/imp_1/sport', headers=phone.H, json={'sport': 'Walk'})       # by hand, from the app
    assert r.status_code == 200 and r.get_json()['changed']
    assert phone.get('/api/v1/activities/imp_1', headers=phone.H).get_json()['findings'] == []
    with phone.app_.app_context():
        assert [h['answer'] for h in checks.history(database.get_db(), 'imp_1')][:1] == ['set']
