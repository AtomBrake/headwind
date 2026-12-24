"""The summary of what gear is due (services/gear_due.py) says what gear.due_items and kit.due_items say after every kind of change: to bikes,
parts, service entries, kit, activities and the day. Throwaway DB, no network."""
import json
import sqlite3
from datetime import date, timedelta

import pytest
from flask import Flask

import database
from services import athlete_data, duplicates, features, gear, gear_due, kit, recently_deleted

DAY = date(2026, 6, 1)
KM = 1000.0
SUMMARY_SQL = gear_due.summary_sql('(SELECT id FROM Rider WHERE isDefault=1)')


@pytest.fixture
def clock(monkeypatch):
    now = {'day': DAY}
    monkeypatch.setattr(gear, 'today', lambda: now['day'])
    return now


@pytest.fixture
def db(tmp_path, clock):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT INTO Rider(id, name, isDefault) VALUES (1, 'Alex', 1), (2, 'Sam', 0)")
        d.commit()
        yield d


def activity(db, aid, km, day='2026-03-01', sport='Ride', bike=None, shoes=None, rider=1):
    db.execute('INSERT INTO Activity (id, name, type, sportType, startDate, startDateLocal, distance, movingTime, elapsedTime, rawData, riderId, bikeId, kitId, '
               "createdAt, updatedAt) VALUES (?,?,?,?,?,?,?,?,?,'{}',?,?,?,'n','n')",
               [aid, aid, sport, sport, f'{day}T09:00:00', f'{day}T09:00:00', km * KM, km * 200, km * 200 + 60, rider, bike, shoes])
    db.commit()


def due(db, rider=1):
    """What due_items says, put together here rather than by gear_due."""
    items = [(k['kit']['name'], None, 'replace') for k in kit.due_items(db, rider, include_soon=False)]
    items += [(p['part']['name'], p['bike']['name'], p['status']['due']) for p in gear.due_items(db, rider, include_soon=False)]
    return len(items), items[:gear_due.NAMES]


def flat(s):
    return s['count'], [(i['name'], i['bike'], i['what']) for i in s['items']]


def raw(db):
    """The row summary_sql reads, if it is today's."""
    row = db.execute(SUMMARY_SQL).fetchone()
    return row if row and json.loads(row[0])['day'] == gear_due.today() else None


def check(db):
    """The kept summary, if there is one, is right as it stands; then so is what a page gets, and what that leaves behind. Returns the count."""
    db.commit()
    want = due(db)
    kept = raw(db)
    assert kept is None or flat(json.loads(kept[0])) == want
    read = db.execute(f'SELECT ({SUMMARY_SQL}) AS gearDue').fetchone()['gearDue']       # as page_facts will, an old day's included
    assert flat(gear_due.from_sql(db, 1, read)) == want
    assert flat(json.loads(raw(db)[0])) == want == flat(gear_due.summary(db, 1))
    return want[0]


@pytest.fixture
def garage(db):
    """A bike whose chain is due (600 of 500 km) and whose cassette isn't, a spare bike, shoes past their distance, and spare shoes."""
    g = {'bike': gear.create_bike(db, 1, 'Roubaix'), 'spare': gear.create_bike(db, 1, 'Winter')}
    g['chain'] = gear.add_part(db, g['bike'], 'chain', name='Chain', installed_on='2026-01-01', replace_m=500 * KM)
    g['cassette'] = gear.add_part(db, g['bike'], 'cassette', name='Cassette', installed_on='2026-01-01', replace_m=5000 * KM)
    g['shoes'] = kit.create(db, 1, 'Pegasus', replace_m=100 * KM)
    g['other'] = kit.create(db, 1, 'Ghost', replace_m=100 * KM)
    activity(db, 'ride', 600, bike=g['bike'])
    activity(db, 'run', 120, day='2026-03-20', sport='Run', shoes=g['shoes'])
    assert check(db) == 2
    return g


def test_kept_between_reads_and_an_empty_answer_is_kept_too(db, monkeypatch):
    assert raw(db) is None and check(db) == 0 and gear_due.summary(db, 1) == {'count': 0, 'items': []}
    monkeypatch.setattr(gear_due, 'work_out', lambda *a: pytest.fail('worked out again'))
    assert gear_due.summary(db, 1)['count'] == 0


# Each: what is done, and how many are due after it (2 before)
CHANGES = {
    'part added': (lambda db, g: gear.add_part(db, g['bike'], 'tyre', name='Tyre', installed_on='2026-01-01', check_m=100 * KM), 3),
    'part renamed': (lambda db, g: gear.update_part(db, g['chain'], name='KMC X11'), 2),
    'part interval': (lambda db, g: gear.update_part(db, g['chain'], replaceEveryM=900 * KM), 1),
    'part fitted later': (lambda db, g: gear.update_part(db, g['chain'], installedOn='2026-04-01'), 1),
    'part starting distance': (lambda db, g: gear.update_part(db, g['cassette'], initialMeters=4500 * KM), 3),
    'part alerts off': (lambda db, g: gear.update_part(db, g['chain'], notify=0), 2),        # only stops alerts: still on the due list
    'part deleted': (lambda db, g: db.execute('DELETE FROM Part WHERE id=?', [g['chain']]), 1),
    'part replaced': (lambda db, g: gear.log_service(db, g['bike'], 'replaced', on='2026-05-01', part_id=g['chain']), 1),
    'bike renamed': (lambda db, g: gear.update_bike(db, g['bike'], name='Tarmac'), 2),
    'bike warnings off': (lambda db, g: gear.update_bike(db, g['bike'], noWarnings=1), 1),
    'bike archived': (lambda db, g: gear.archive_bike(db, g['bike']), 1),
    'bike deleted': (lambda db, g: gear.delete_bike(db, g['bike']), 1),
    'kit added': (lambda db, g: kit.create(db, 1, 'Boots', start_meters=300 * KM, replace_m=200 * KM), 3),
    'kit renamed': (lambda db, g: kit.update(db, g['shoes'], name='Pegasus 41'), 2),
    'kit replace-at': (lambda db, g: kit.update(db, g['shoes'], replaceAtM=800 * KM), 1),
    'kit warnings off': (lambda db, g: kit.update(db, g['shoes'], noWarnings=1), 1),
    'kit retired': (lambda db, g: kit.retire(db, g['shoes']), 1),
    'kit deleted': (lambda db, g: kit.delete(db, g['shoes']), 1),
    'activity added': (lambda db, g: activity(db, 'long', 5000, bike=g['bike']), 3),
    'activity deleted': (lambda db, g: duplicates.delete_activity(db, 'ride'), 1),
    'activity deleted, kit': (lambda db, g: duplicates.delete_activity(db, 'run'), 1),
    'activity to another bike': (lambda db, g: gear.set_ride_bike(db, 'ride', g['spare']), 1),
    'activity off its bike': (lambda db, g: gear.set_ride_bike(db, 'ride', None), 1),
    'activities to another bike': (lambda db, g: gear.set_rides_bike(db, ['ride'], g['spare']), 1),
    'assigned by date': (lambda db, g: gear.assign_rides(db, 1, g['spare'], date_from='2026-01-01', only_unassigned=False), 1),
    'activity to other shoes': (lambda db, g: kit.set_activity_kit(db, 'run', g['other']), 2),
    'activity off its shoes': (lambda db, g: kit.set_activity_kit(db, 'run', None), 1),
    'activity distance': (lambda db, g: db.execute("UPDATE Activity SET distance=1000 WHERE id='ride'"), 1),
    'activity date': (lambda db, g: db.execute("UPDATE Activity SET startDateLocal='2025-12-31T09:00:00' WHERE id='ride'"), 1),
}


@pytest.mark.parametrize('what', CHANGES)
def test_agrees_after(db, garage, what):
    change, left = CHANGES[what]
    change(db, garage)
    db.commit()
    assert raw(db) is None                                   # the change alone emptied it, with no help from evaluate_alerts
    assert check(db) == left


def test_agrees_after_undoing(db, garage):
    """Bringing back what was archived, retired, turned off or deleted, and a service entry added and then deleted."""
    gear.add_part(db, garage['bike'], 'brake_pads', name='Pads', installed_on='2026-01-01', check_m=500 * KM)
    assert check(db) == 3
    entry = gear.log_service(db, garage['bike'], 'inspected', on='2026-04-01', part_id=db.execute("SELECT id FROM Part WHERE name='Pads'").fetchone()[0])['log']
    assert check(db) == 2
    db.execute("UPDATE ServiceLog SET date='2026-02-01' WHERE id=?", [entry])        # before the ride, so it is due again
    assert check(db) == 3
    db.execute("UPDATE ServiceLog SET date='2026-04-01' WHERE id=?", [entry])
    assert check(db) == 2
    gear.delete_log(db, entry)
    assert check(db) == 3
    for off, on, left in ((lambda: gear.archive_bike(db, garage['bike']), lambda: gear.archive_bike(db, garage['bike'], False), 1),
                          (lambda: gear.update_bike(db, garage['bike'], noWarnings=1), lambda: gear.update_bike(db, garage['bike'], noWarnings=0), 1),
                          (lambda: kit.retire(db, garage['shoes']), lambda: kit.retire(db, garage['shoes'], False), 2),
                          (lambda: duplicates.delete_activity(db, 'ride'), lambda: recently_deleted.restore(db, 'ride'), 1),
                          (lambda: duplicates.delete_activity(db, 'run'), lambda: recently_deleted.restore(db, 'run'), 2)):
        off()
        assert check(db) == left
        on()
        assert check(db) == 3


def test_a_row_written_over_another_counts(db, garage):
    """INSERT OR REPLACE fires no delete trigger: the ride replaced by one with no bike."""
    cols = 'id, name, sportType, startDate, startDateLocal, distance, riderId'
    db.execute(f"INSERT OR REPLACE INTO Activity ({cols}, rawData) SELECT {cols}, '{{}}' FROM Activity WHERE id='ride'")
    assert check(db) == 1


def test_a_time_interval_falls_due_with_no_activity(db, clock):
    b = gear.create_bike(db, 1, 'Roubaix')
    gear.add_part(db, b, 'chain', name='Sealant', installed_on=DAY.isoformat(), check_days=90)
    assert check(db) == 0
    clock['day'] = DAY + timedelta(days=89)
    assert check(db) == 0                                    # nearly due isn't counted
    clock['day'] = DAY + timedelta(days=90)
    assert raw(db) is None and check(db) == 1
    clock['day'] = DAY                                       # and a day that goes back (another time zone) is worked out again too
    assert check(db) == 0


def test_an_activity_dated_tomorrow_counts_from_tomorrow(db, clock):
    b = gear.create_bike(db, 1, 'Roubaix')
    gear.add_part(db, b, 'chain', name='Chain', installed_on='2026-01-01', replace_m=500 * KM)
    activity(db, 'ahead', 600, day=(DAY + timedelta(days=1)).isoformat(), bike=b)
    assert check(db) == 0
    clock['day'] = DAY + timedelta(days=1)
    assert check(db) == 1


def test_only_the_first_few_are_named_kit_first(db, garage):
    for i in range(6):
        gear.add_part(db, garage['bike'], 'tyre', name=f'Tyre {i}', installed_on='2026-01-01', check_m=100 * KM)
    assert check(db) == 8
    s = gear_due.summary(db, 1)
    assert len(s['items']) == gear_due.NAMES and s['items'][0] == {'name': 'Pegasus', 'bike': None, 'what': 'replace'}
    assert s['items'][1]['what'] == 'check' and s['items'][1]['bike'] == 'Roubaix'


def test_each_athlete_has_their_own(db, garage):
    b = gear.create_bike(db, 2, "Sam's")
    gear.add_part(db, b, 'chain', name='Chain', installed_on='2026-01-01', replace_m=500 * KM)
    activity(db, 'sams', 700, bike=b, rider=2)
    assert flat(gear_due.summary(db, 2)) == due(db, 2) == (1, [('Chain', "Sam's", 'replace')])
    assert check(db) == 2


def test_deleting_an_athlete_with_no_gear(db, garage):
    """Nothing of theirs fires a trigger, so their summary is let go of by athlete_data's map."""
    assert gear_due.summary(db, 2)['count'] == 0 and check(db) == 2
    athlete_data._remove(db, lambda table: 'id = 2' if table == 'Rider' else '0')
    db.commit()
    assert db.execute('SELECT 1 FROM GearDue WHERE riderId=2').fetchone() is None and check(db) == 2


def test_unrelated_writes_keep_it(db, garage):
    db.execute("UPDATE Activity SET name='Evening ride', distance=distance WHERE id='ride'")
    activity(db, 'yoga', 0, sport='Yoga')
    check(db)
    db.execute("UPDATE Activity SET distance=5 WHERE id='yoga'")
    db.execute("DELETE FROM Activity WHERE id='yoga'")
    db.commit()
    assert raw(db) is not None


def test_it_goes_at_start_up_and_the_triggers_come_back(db, garage):
    db.execute('DROP TRIGGER GearDue_Part_delete')
    db.execute('DROP TRIGGER GearDue_Activity_update')
    db.execute('CREATE TRIGGER GearDue_Activity_update AFTER UPDATE OF name ON Activity BEGIN DELETE FROM GearDue; END')     # an older one
    db.commit()
    database.migrate_db()
    assert raw(db) is None and check(db) == 2                # an update can change what counts as due
    db.execute('DELETE FROM Part WHERE id=?', [garage['chain']])
    assert check(db) == 1
    db.execute("UPDATE Activity SET distance=1 WHERE id='run'")
    assert check(db) == 0


def test_a_page_does_not_wait_for_another_writer(db, garage, monkeypatch):
    path = db.execute('PRAGMA database_list').fetchone()[2]
    db.execute('DELETE FROM GearDue')
    db.commit()
    other = sqlite3.connect(path)
    other.execute('BEGIN IMMEDIATE')
    try:
        wait = db.execute('PRAGMA busy_timeout').fetchone()[0]
        assert flat(gear_due.summary(db, 1)) == due(db)     # right, though it couldn't be kept
        assert raw(db) is None and not db.in_transaction
        assert db.execute('PRAGMA busy_timeout').fetchone()[0] == wait
    finally:
        other.rollback()
        other.close()
    assert check(db) == 2


def test_a_callers_transaction_is_left_to_them(db, garage):
    db.execute("UPDATE Activity SET distance=1 WHERE id='ride'")
    assert gear_due.summary(db, 1)['count'] == 1 and db.in_transaction
    db.rollback()                                            # the summary goes back with the change it was worked out from
    assert check(db) == 2


def test_a_failure_leaves_no_transaction_open(db, garage, monkeypatch):
    db.execute('DELETE FROM GearDue')
    db.commit()

    def broken(*a, **kw):
        raise RuntimeError('no')
    with monkeypatch.context() as m:
        m.setattr(gear, 'due_items', broken)
        with pytest.raises(RuntimeError):
            gear_due.summary(db, 1)
    assert not db.in_transaction and check(db) == 2


def test_maintenance_off_is_the_callers_to_ask(db, garage):
    """As due_items: the switch hides the list, it doesn't change what is due."""
    features.save(db, 1, ['maintenance'])
    db.commit()
    assert 1 in features.riders_without('maintenance', db) and check(db) == 2
