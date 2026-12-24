"""The run-once repair for Zwift rides merged before 0.7.11 (services/duplicates.repair_app_routes): a watch's or Garmin's copy with no track was
kept on quality alone, and Zwift's recording with its route set aside. It is swapped in now, as an import today would decide, unless the rider
chose the other. Throwaway DB."""
import json

import pytest
from flask import Flask

import database
from services import duplicates, photos
from services import streams as _streams


@pytest.fixture
def db(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'A', 1)")
        photos.ensure_schema(d)
        d.commit()
        yield d


def _track(secs):                                       # Watopia, off the Solomon Islands
    return json.dumps({'time': {'data': list(range(0, secs, 2))},
                       'latlng': {'data': [[-11.64 + s * 1e-5, 166.95] for s in range(0, secs, 2)]}})


def _add(db, aid, name='STW Race 6', sport='VirtualRide', track=False, day='2021-03-23', **kw):
    start = f'{day}T19:30:00'
    r = {'id': aid, 'name': name, 'type': sport, 'sportType': sport, 'riderId': 1, 'startDate': start + 'Z', 'startDateLocal': start,
         'distance': 27320.6, 'movingTime': 2792, 'elapsedTime': 2792, 'averageSpeed': 9.79, 'averageHeartrate': 152, 'averageWatts': 275,
         'averageCadence': 85, 'rawData': '{}', **kw}
    db.execute(f"INSERT INTO Activity ({','.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values()))
    if track:
        _streams.save(db, aid, _track(2792))


def _merged_long_ago(db, parked, kept, reason='Kept the Garmin recording (recorded on a Garmin device, has heart rate, no GPS track).'):
    duplicates.park(db, parked, kept, reason)


def _live(db):
    return sorted(r[0] for r in db.execute('SELECT id FROM Activity'))


def _parked(db):
    return {r['id']: (r['primaryId'], r['reason']) for r in db.execute("SELECT id, primaryId, reason FROM ActivityDuplicate WHERE status='parked'")}


def _rerun(db):
    db.execute('UPDATE Settings SET appRouteFixDone=0')
    db.commit()
    return duplicates.repair_app_routes(db)


def test_zwift_with_its_route_is_kept_in_place_of_garmins_copy_with_none(db):
    """The same Zwift file on Garmin Connect (no map) and Strava (the route): every figure the same, Garmin's kept on its +40."""
    _add(db, 'garmin_6480362355')
    _add(db, '4998469756', track=True, name='Race 6 in Watopia')
    _merged_long_ago(db, '4998469756', 'garmin_6480362355')
    db.execute("UPDATE Activity SET notes='legs gone' WHERE id='garmin_6480362355'")
    db.commit()
    assert _live(db) == ['garmin_6480362355']
    res = _rerun(db)
    assert res == {'ran': True, 'swapped': [('4998469756', 'garmin_6480362355')]}
    assert _live(db) == ['4998469756']
    kept_behind, reason = _parked(db)['garmin_6480362355']
    assert kept_behind == '4998469756' and reason.startswith('Kept the recording from Zwift') and reason != duplicates.CHOSEN      # not "you chose"
    row = db.execute('SELECT name, notes FROM Activity WHERE id=?', ['4998469756']).fetchone()
    assert row['notes'] == 'legs gone'                                                   # carried over by park
    assert duplicates._gps_points(db.execute(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', ['4998469756']).fetchone()) > 0
    assert duplicates.repair_app_routes(db)['ran'] is False                              # once


def test_a_copy_the_rider_chose_to_set_aside_stays(db):
    _add(db, 'garmin_1')
    _add(db, '111', track=True)
    _merged_long_ago(db, '111', 'garmin_1', duplicates.CHOSEN)
    db.commit()
    assert _rerun(db)['swapped'] == [] and _live(db) == ['garmin_1']


def test_left_alone_when_the_one_kept_has_a_track_or_isnt_virtual(db):
    _add(db, 'garmin_1', track=True)                                           # both have the route: quality decides, as it did
    _add(db, '111', track=True)
    _merged_long_ago(db, '111', 'garmin_1')
    _add(db, 'garmin_2', sport='Ride', day='2021-03-24')                         # an outdoor ride: not this rule's
    _add(db, '222', sport='Ride', track=True, day='2021-03-24')
    _merged_long_ago(db, '222', 'garmin_2')
    db.commit()
    assert _rerun(db)['swapped'] == [] and _live(db) == ['garmin_1', 'garmin_2']


def test_a_watch_session_kept_over_zwift_with_other_figures_is_swapped_too(db):
    """11 Jan 2022: Zwift's 30-minute warm-up inside the watch's 52 minutes, set aside behind it before the rule."""
    _add(db, 'garmin_8100935383', distance=13446.4, elapsedTime=3111, movingTime=3111, averageHeartrate=140, day='2022-01-11')
    _add(db, '6508139881', distance=11751.6, elapsedTime=1816, movingTime=1816, track=True, day='2022-01-11')
    _merged_long_ago(db, '6508139881', 'garmin_8100935383')
    db.commit()
    assert _rerun(db)['swapped'] == [('6508139881', 'garmin_8100935383')]
