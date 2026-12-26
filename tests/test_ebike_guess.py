"""E-bike rides saved as rides (services/ebike_guess.py): the rider's power against the least the ride took, asked in the sport check, for new
rides and for those already here. Made-up rides, throwaway DB, no network."""
import json

import pytest
from flask import Flask

import database
from services import checks, ebike_guess, ingest, jobs, streams
from services.checks import sport


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Sam', 1), (2, 'Alex', 0)")
        d.execute("INSERT INTO Friend (id, name, url, riderId) VALUES (1, 'Alex', 'http://friend.invalid', 2)")
        d.commit()
        yield d


def ride(watts, mps=5.0, grade=0.05, secs=1200, watt_stream=True):
    """A steady climb, a point a second. 70 kg and a 10 kg bike at 5 m/s up 5% need 242 W at the least."""
    n = range(secs + 1)
    out = {'time': {'data': list(n)}, 'distance': {'data': [i * mps for i in n]}, 'altitude': {'data': [100 + i * mps * grade for i in n]}}
    if watt_stream:
        out['watts'] = {'data': [watts] * (secs + 1)}
    return out


def add(db, aid, s, sport_='Ride', rider=1, watts=100):
    db.execute('''INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, averageWatts)
                  VALUES (?, ?, ?, ?, ?, '2026-05-02T09:00:00Z', '2026-05-02T10:00:00', 6000, 1200, 1200, ?)''', [aid, aid, sport_, sport_, rider, watts])
    streams.save(db, aid, json.dumps(s))
    db.commit()


def test_the_riders_share_of_the_work():
    assert ebike_guess.share(ride(121), 70) == pytest.approx(0.5, abs=0.02)
    assert ebike_guess.share(ride(300), 70) > 1.2
    assert ebike_guess.share(ride(100, mps=9, grade=0), 70) < ebike_guess.LIMIT < ebike_guess.share(ride(230, mps=9, grade=0), 70)     # 32 km/h on the flat


def test_what_gives_no_verdict():
    assert ebike_guess.share(ride(121, watt_stream=False), 70) is None
    assert ebike_guess.share(ride(121, secs=120), 70) is None                 # too short
    assert ebike_guess.share(ride(0), 70) is None                             # a lift, or a power meter that wrote only zeros
    assert ebike_guess.share(ride(121, grade=-0.05), 70) is None              # downhill, nothing is needed
    assert ebike_guess.share(ride(121, mps=25), 70) is None                   # the drive home
    assert ebike_guess.share({}, 70) is None
    gaps = ride(121)
    gaps['watts']['data'][5] = gaps['altitude']['data'][9] = None
    assert ebike_guess.share(gaps, 70) == pytest.approx(0.5, abs=0.02)


def test_a_dropout_and_a_pause_do_not_look_like_a_motor():
    s = ride(300)
    s['watts']['data'][400:800] = [0] * 400
    assert ebike_guess.share(s, 70) > 1
    s = ride(300)
    s['time']['data'] = [t if t < 600 else t + 3600 for t in s['time']['data']]
    assert ebike_guess.share(s, 70) > 1


def test_a_new_ride_is_asked_and_changes_only_when_answered(db):
    add(db, 'imp_a', ride(121))
    ingest.after_ride_added(db, 'imp_a')
    db.commit()
    assert sport.asking(db, 'imp_a', 'power') == {'by': 'power', 'sport': 'EBikeRide', 'share': 0.5, 'saved': 'Ride'}
    assert db.execute("SELECT sportType FROM Activity WHERE id='imp_a'").fetchone()[0] == 'Ride'
    f = sport.finding(db, 'imp_a', 1)
    assert f['title'] == 'Was this an e-bike ride?' and '50% of the power' in f['text']
    assert [a['id'] for a in f['answers']] == ['use', 'keep']

    sport.answer(db, 'imp_a', 1, 'use')
    assert db.execute("SELECT sportType FROM Activity WHERE id='imp_a'").fetchone()[0] == 'EBikeRide'
    sport.answer(db, 'imp_a', 1, 'undo')
    assert db.execute("SELECT sportType FROM Activity WHERE id='imp_a'").fetchone()[0] == 'Ride' and sport.asking(db, 'imp_a', 'power')
    sport.answer(db, 'imp_a', 1, 'keep')
    ebike_guess.note(db, 'imp_a')
    assert checks.row(db, 'imp_a', 'sport')['status'] == 'kept'                # never asked again


def test_which_rides_are_asked(db):
    add(db, 'mtb', ride(121), 'MountainBikeRide')
    add(db, 'strong', ride(300))
    for aid, s in (('ebike', 'EBikeRide'), ('indoor', 'VirtualRide'), ('run', 'Run')):
        add(db, aid, ride(121), s)
    add(db, 'friend', ride(121), rider=2)
    add(db, 'no_power', ride(0, watt_stream=False), watts=None)
    assert {a for a in ('mtb', 'strong', 'ebike', 'indoor', 'run', 'friend', 'no_power') if ebike_guess.note(db, a)} == {'mtb'}
    assert sport.asking(db, 'mtb')['sport'] == 'EMountainBikeRide'


def test_power_and_garmin_that_disagree_give_a_button_each(db):
    add(db, 'garmin_1', ride(121))
    sport.note_garmin(db, 'garmin_1', 'GravelRide', 'gravel_cycling')
    ebike_guess.note(db, 'garmin_1')
    assert [a['id'] for a in sport.finding(db, 'garmin_1', 1)['answers']] == ['garmin', 'power', 'keep']
    sport.answer(db, 'garmin_1', 1, 'power')
    assert db.execute("SELECT sportType FROM Activity WHERE id='garmin_1'").fetchone()[0] == 'EBikeRide'


def test_the_rides_already_here_are_looked_at_once(db):
    add(db, 'a', ride(121))
    add(db, 'b', ride(300))
    add(db, 'friend', ride(121), rider=2)
    assert {i for i, _ in ebike_guess.waiting(db)} == {'a', 'b'}
    assert ebike_guess.queue(db) and ebike_guess.queue(db) is None             # queued already
    assert jobs.claim(db)['kind'] == ebike_guess.JOB
    ebike_guess._job(None)
    assert sport.asking(db, 'a', 'power') and not sport.asking(db, 'b')
    said = db.execute("SELECT result FROM TaskLog WHERE task='startup:ebike_guess'").fetchall()
    assert len(said) == 1 and said[0][0].startswith('In 1 ride, the power')
    db.execute("UPDATE Job SET state='done'")
    assert ebike_guess.waiting(db) == [] and ebike_guess.queue(db) is None

    streams.save(db, 'b', json.dumps(ride(121)))                               # its recording changed: looked at again
    assert [i for i, _ in ebike_guess.waiting(db)] == ['b']
    db.execute("DELETE FROM Activity WHERE id='a'")
    assert not db.execute("SELECT 1 FROM EbikeGuess WHERE activityId='a'").fetchone()


def test_the_list_filter_has_the_reason():
    assert ('power', 'Its power') in sport.WHY and set(sport.SOURCES) <= set(sport.ANSWER_IDS) and set(sport.SOURCES) <= set(sport.DONE)
