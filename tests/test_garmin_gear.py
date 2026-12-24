"""Gear from Garmin Connect (services/garmin_gear.py): off, Garmin is never asked; on, a new activity gets the bike or shoes Garmin says, matched by
name or on the Gear page, never over gear chosen by hand, never counted twice; past activities, changes made in Garmin, rate limits and failures.
Throwaway DB, Garmin faked."""
import io
import json
import zipfile

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import checks, credentials, duplicates, garmin, garmin_changes, garmin_gear as gg, gear, kit, merged_gear, strava_gear


class GarminConnectTooManyRequestsError(Exception):
    pass


def uid(n):
    return f'{n:032x}'


def dashed(u):
    return f'{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}'


def item(n, name, kind='Bike', model=None, status='active'):
    return {'uuid': uid(n), 'displayName': name, 'customMakeModel': model, 'gearTypeName': kind, 'gearStatusName': status}


class FakeAPI:
    """garminconnect's calls the sync, the daily check and the gear use. gear: [item]; on: {activity id: [uuid]}. asked: the gear requests made."""
    class ActivityDownloadFormat:
        ORIGINAL = 'orig'
    profile_id = 7
    garmin_connect_activities_baseurl = '/activitylist-service/activities/'

    def __init__(self, acts=(), gear_=(), on=None):
        self.acts, self.gear, self.on, self.asked, self.fail = list(acts), list(gear_), on or {}, [], {}
        self.oldest_first = False

    def _ask(self, call, arg):
        self.asked.append((call, arg))
        e = self.fail.get(call) or self.fail.get((call, arg))
        if e:
            raise e

    def get_activities(self, start=0, limit=100):
        return sorted(self.acts, key=lambda a: a['startTimeLocal'], reverse=True)[start:start + limit]

    def get_activities_by_date(self, start, end=None):
        return [a for a in self.get_activities(0, 10 ** 6) if start <= a['startTimeLocal'][:10] <= (end or '9999')]

    def count_activities(self):
        return len(self.acts)

    def download_activity(self, aid, dl_fmt=None):
        b = io.BytesIO()
        with zipfile.ZipFile(b, 'w') as z:
            z.writestr(f'{aid}_ACTIVITY.fit', b'fit')
        return b.getvalue()

    def get_gear(self, profile):
        self._ask('list', profile)
        return self.gear

    def get_activity_gear(self, aid):
        self._ask('activity', str(aid))
        return [g for g in self.gear if g['uuid'] in self.on.get(int(aid), ())]

    def _used(self, uuid):
        return sorted((a for a in self.acts if uuid in self.on.get(a['activityId'], ())), key=lambda a: a['startTimeLocal'], reverse=not self.oldest_first)

    def get_gear_activities(self, uuid, limit=1000):
        self._ask('used', uuid)
        return self._used(uuid)[:limit]

    def connectapi(self, path, params=None):
        self._ask('page', params['start'])
        return self._used(path.split('/')[-2])[params['start']:params['start'] + params['limit']]


def act(aid, day, key='cycling', dist=20000):
    return {'activityId': aid, 'activityName': f'a {aid}', 'activityType': {'typeKey': key}, 'startTimeLocal': f'{day} 09:00:00',
            'startTimeGMT': f'{day} 08:00:00', 'distance': dist, 'elapsedDuration': 3600, 'duration': 3600}


@pytest.fixture
def db(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    app.config['TESTING'] = True
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'r', 1)")
        gg.switch(d, True)
        d.commit()
        monkeypatch.setattr('services.parser.parse_fit', lambda b: {'distance': 20000, 'movingTime': 3600, 'elapsedTime': 3600, 'streams': None})
        monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
        yield d


def sync(api):
    return list(garmin.sync_garmin_activities(1, api=api))[-1]


def on_(db, aid, col='bikeId'):
    return db.execute(f'SELECT {col} FROM Activity WHERE id=?', [aid if isinstance(aid, str) else f'garmin_{aid}']).fetchone()[0]


def items(db):
    return {i['name']: i for i in db.execute('SELECT * FROM GarminGearItem')}


def saved(db, aid, day='2026-03-01', sport='Ride', bike=None, auto=None, kit_id=None, kit_auto=None):
    db.execute("INSERT INTO Activity (id, name, type, sportType, riderId, startDate, startDateLocal, distance, movingTime, elapsedTime, bikeId, bikeAuto, kitId, kitAuto) "
               "VALUES (?,?,?,?,1,?,?,20000,3600,3600,?,?,?,?)", [aid, aid, sport, sport, f'{day}T08:00:00', f'{day}T09:00:00', bike, auto, kit_id, kit_auto])


def limited():
    return GarminConnectTooManyRequestsError('Rate limit exceeded')


def past(db, api):
    gg.start_past(db)
    db.commit()
    return gg.whole(db, api, 1)


# ---------- the switch ----------
def test_off_is_the_default_and_asks_garmin_nothing(tmp_path):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 'new.db')
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        assert not gg.on(d)


def test_off_a_sync_the_daily_check_and_a_full_resync_make_no_gear_request(db):
    gg.switch(db, False); db.commit()
    road = gear.create_bike(db, 1, 'Road')
    db.commit()
    acts = [act(n, f'2026-{1 + n // 28:02d}-{1 + n % 28:02d}', dist=1000 * n) for n in range(1, 40)]
    api = FakeAPI(acts, [item(1, 'Other')], {n: [uid(1)] for n in range(1, 40)})
    sync(api)
    garmin_changes.run(db, api, 1)
    assert garmin_changes.full(db, api, 1)['gear'] is None
    gg.resume(db, api, 1)
    assert api.asked == [] and items(db) == {}
    assert on_(db, 5) == road and gg.pending(db, 1) == 0 and gg.named(db, 1) == set()


def test_gear_feature_off_asks_nothing(db):
    from services import features
    features.save(db, 1, {'gear'}); db.commit()
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'Road')], {1: [uid(1)]})
    sync(api)
    assert api.asked == []


def test_turned_off_the_gear_and_matches_stay_and_an_unfinished_check_ends(db):
    road = gear.create_bike(db, 1, 'Road')
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'Road')], {1: [uid(1)]})
    sync(api)
    gg.start_past(db)
    gg.switch(db, False); db.commit()
    gg.resume(db, api, 1)
    assert on_(db, 1) == road and items(db)['Road']['status'] == 'matched'
    gg.switch(db, True); db.commit()
    s = db.execute('SELECT garminGearPast, garminGearReadAt FROM Settings').fetchone()
    assert tuple(s) == (0, None)


# ---------- a new activity ----------
def test_garmins_bike_beats_the_default_with_one_request_each(db):
    gear.create_bike(db, 1, 'Default')
    road, shoes = gear.create_bike(db, 1, 'Road  bike'), kit.create(db, 1, 'Ghost', brand='Brooks', model='Ghost 15')
    api = FakeAPI([act(1, '2026-03-01'), act(2, '2026-03-02', 'running')], [item(1, 'road bike'), item(2, 'My blue ones', 'Shoes', 'Brooks Ghost 15')],
                  {1: [uid(1)], 2: [uid(2)]})
    sync(api)
    assert on_(db, 1) == road and on_(db, 2, 'kitId') == shoes
    assert sorted(api.asked) == [('activity', '1'), ('activity', '2')]
    sync(api)
    assert len(api.asked) == 2                                    # nothing new, nothing asked
    assert gear.bike_stats(db, road)['distance'] == 20000 and db.execute('SELECT COUNT(*) FROM Bike').fetchone()[0] == 2
    assert gear.regear(db, 'garmin_1') is False                   # not a default: a commute tick doesn't pick again


def test_no_gear_in_garmin_or_a_failed_lookup_leaves_the_default(db):
    road = gear.create_bike(db, 1, 'Default')
    api = FakeAPI([act(1, '2026-03-01'), act(2, '2026-03-02')], [item(1, 'X')], {2: [uid(1)]})
    api.fail[('activity', '2')] = RuntimeError('500')
    assert sync(api)['imported'] == 2
    assert on_(db, 1) == on_(db, 2) == road
    x = gear.create_bike(db, 1, 'X'); db.commit()
    gg.recent(db, api, 1)                                         # the daily check puts the failed one right
    assert (on_(db, 1), on_(db, 2)) == (road, x)


def test_an_answer_of_another_shape_never_stops_a_sync(db):
    road = gear.create_bike(db, 1, 'Default')
    api = FakeAPI([act(1, '2026-03-01'), act(2, '2026-03-02')])
    api.get_activity_gear = lambda aid: 'oops' if aid == '1' else [None, {'uuid': None}, {'gearTypeName': 3}]
    assert sync(api)['imported'] == 2 and on_(db, 1) == on_(db, 2) == road


def test_a_rate_limit_stops_the_lookups_for_an_hour(db):
    road = gear.create_bike(db, 1, 'Default')
    api = FakeAPI([act(n, f'2026-03-0{n}') for n in (1, 2, 3)], [item(1, 'X')])
    api.fail['activity'] = limited()
    assert sync(api)['imported'] == 3 and len(api.asked) == 1 and on_(db, 1) == road
    api.acts.append(act(4, '2026-03-04'))
    sync(api)
    assert 'fewer requests' in gg.recent(db, api, 1) and len(api.asked) == 1
    db.execute("UPDATE Settings SET garminGearRetryAt='2020-01-01T00:00:00+00:00'"); db.commit()
    api.fail = {}
    gg.recent(db, api, 1)
    assert len(api.asked) > 1


def test_an_id_with_429_in_it_is_no_rate_limit():
    assert not gg._is_rate_limit(RuntimeError('Not found: activity 14290018')) and gg._is_rate_limit(RuntimeError('HTTP 429 error'))


def test_lookups_that_keep_failing_stop(db):
    api = FakeAPI([act(n, f'2026-03-{n:02d}') for n in range(1, 11)])
    api.fail['activity'] = RuntimeError('down')
    assert sync(api)['imported'] == 10 and len(api.asked) == gg.FAILS


def _many(n=30):
    return [act(i, f'2026-{1 + i // 28:02d}-{1 + i % 28:02d}', dist=1000 * i) for i in range(1, n + 1)]


def test_a_big_first_sync_reads_by_gear(db):
    a, b = gear.create_bike(db, 1, 'A'), gear.create_bike(db, 1, 'B')
    api = FakeAPI(_many(), [item(1, 'A'), item(2, 'B', status='retired')], {n: [uid(1 + n % 2)] for n in range(1, 31)})
    sync(api)
    assert sorted(c for c, _ in api.asked) == ['list', 'used', 'used']
    assert on_(db, 2) == a and on_(db, 3) == b


def test_a_big_first_sync_cut_short_is_finished_later(db):
    default, b = gear.create_bike(db, 1, 'D'), gear.create_bike(db, 1, 'B')
    api = FakeAPI(_many(), [item(1, 'B')], {n: [uid(1)] for n in range(1, 31)})
    api.fail['used'] = limited()
    assert sync(api)['imported'] == 30 and on_(db, 1) == default and len(api.asked) == 2
    gg.resume(db, api, 1)
    assert len(api.asked) == 2                                    # still told to wait
    api.fail = {}
    db.execute('UPDATE Settings SET garminGearRetryAt=NULL'); db.commit()
    gg.resume(db, api, 1)
    assert on_(db, 1) == b and on_(db, 30) == b
    assert db.execute("SELECT status FROM TaskLog WHERE task='garmin_gear'").fetchone()[0] == 'done'


# ---------- matching ----------
def test_gear_that_isnt_clear_waits_then_is_asked_once(db):
    default = gear.create_bike(db, 1, 'Default')
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'Mystery')], {1: [uid(1)]})
    sync(api)
    assert on_(db, 1) is None and gg.pending(db, 1) == 1          # not the default: it was on something else
    [row] = gg.overview(db, 1)[0]
    assert (row['status'], row['choice'], row['n']) == ('new', 'new', 1)
    res = gg.save(db, 1, {row['uuid']: {'match': 'new', 'was': row['was'], 'kind': 'gravel'}}); db.commit()
    assert res == {'created': ['Mystery'], 'moved': 1}
    new = on_(db, 1)
    b = gear.get_bike(db, new)
    assert new != default and (b['name'], b['kind'], b['startMeters']) == ('Mystery', 'gravel', 0)
    with pytest.raises(ValueError):                               # the same form again
        gg.save(db, 1, {row['uuid']: {'match': 'new', 'was': row['was']}})
    api.gear[0]['displayName'] = 'Renamed'
    api.acts.append(act(2, '2026-03-02')); api.on[2] = [uid(1)]
    sync(api)
    assert on_(db, 2) == new and gg.pending(db, 1) == 0 and db.execute('SELECT COUNT(*) FROM Bike').fetchone()[0] == 2


def test_two_of_a_name_are_never_guessed(db):
    kit.create(db, 1, 'Pegasus'); kit.create(db, 1, 'pegasus')
    one = gear.create_bike(db, 1, 'Road')
    api = FakeAPI([], [item(1, 'Pegasus', 'Shoes'), item(2, 'Road'), item(3, 'ROAD')])
    past(db, api)
    assert {i['status'] for i in items(db).values()} == {'new'} and one
    assert all(r['choice'] == 'later' for r in gg.overview(db, 1)[0])      # nothing on it here: saving the page leaves it to be asked


def test_a_bike_is_never_matched_to_shoes(db):
    kit.create(db, 1, 'Speedy')
    past(db, FakeAPI([], [item(1, 'Speedy')]))
    assert items(db)['Speedy']['status'] == 'new'
    with pytest.raises(ValueError):
        gg.save(db, 1, {uid(1): {'match': str(kit.list_kit(db, 1)[0]['id']) + '9'}})


def test_a_name_strava_matched_is_known(db):
    b = gear.create_bike(db, 1, 'The good one')
    db.execute("INSERT INTO StravaBike (riderId, name, bikeId, status) VALUES (1, 'Tarmac', ?, 'matched')", [b])
    past(db, FakeAPI([], [item(1, 'Tarmac')]))
    assert items(db)['Tarmac']['bikeId'] == b


def test_dashes_and_the_newer_shape_are_the_same_gear(db):
    assert gg.item({'uuid': dashed(uid(9)).upper(), 'name': 'N', 'gearType': 'SHOES', 'status': 'RETIRED', 'brand': 'Hoka', 'model': 'Mach'}) == \
        {'uuid': uid(9), 'name': 'N', 'makeModel': 'Hoka Mach', 'kind': 'shoes', 'retired': 1}


def test_what_most_of_its_activities_are_on_is_suggested(db):
    b = gear.create_bike(db, 1, 'Mine')
    for n in range(1, 4):
        saved(db, f'garmin_{n}', f'2026-03-0{n}', bike=b)
    acts = [act(n, f'2026-03-0{n}') for n in range(1, 4)]
    past(db, FakeAPI(acts, [item(1, 'Whatever')], {n: [uid(1)] for n in range(1, 4)}))
    assert gg.overview(db, 1)[0][0]['choice'] == str(b)


def test_left_out_gives_no_gear_and_can_be_changed(db):
    gear.create_bike(db, 1, 'Default')
    hire = gear.create_bike(db, 1, 'Hire')
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'Hire')], {1: [uid(1)]})
    sync(api)
    assert on_(db, 1) == hire
    gg.save(db, 1, {uid(1): {'match': 'ignore'}}); db.commit()
    assert on_(db, 1) is None
    api.acts.append(act(2, '2026-03-02')); api.on[2] = [uid(1)]
    sync(api)
    assert on_(db, 2) is None
    assert gear.apply_defaults(db, 1) == {}                       # nor is it one the defaults would fill
    gg.save(db, 1, {uid(1): {'match': str(hire)}}); db.commit()
    assert on_(db, 1) == on_(db, 2) == hire


def test_other_gear_waiting_or_left_out_doesnt_keep_the_shoes_off(db):
    shoes = kit.create(db, 1, 'Shoes', sports_=['Run'])
    api = FakeAPI([act(1, '2026-03-01', 'running')], [item(1, 'Hydration pack', 'Other')], {1: [uid(1)]})
    sync(api)
    assert on_(db, 1, 'kitId') == shoes


def test_a_ride_with_shoes_and_a_bike_gets_the_bike(db):
    b = gear.create_bike(db, 1, 'B'); kit.create(db, 1, 'S')
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'S', 'Shoes'), item(2, 'B')], {1: [uid(1), uid(2)]})
    sync(api)
    assert on_(db, 1) == b and on_(db, 1, 'kitId') is None


def test_deleted_gear_is_asked_about_again(db):
    b, s = gear.create_bike(db, 1, 'B'), kit.create(db, 1, 'S')
    api = FakeAPI([act(1, '2026-03-01'), act(2, '2026-03-02', 'running')], [item(1, 'B'), item(2, 'S', 'Shoes')], {1: [uid(1)], 2: [uid(2)]})
    sync(api)
    gear.delete_bike(db, b); kit.delete(db, s); db.commit()
    assert gg.pending(db, 1) == 2 and on_(db, 1) is None
    gg.save(db, 1, {uid(1): {'match': 'new'}, uid(2): {'match': 'new'}}); db.commit()
    assert gear.get_bike(db, on_(db, 1))['name'] == 'B' and kit.get(db, on_(db, 2, 'kitId'))['name'] == 'S'


# ---------- by hand ----------
def test_gear_chosen_by_hand_is_never_changed(db):
    d, g, h = (gear.create_bike(db, 1, n) for n in ('Default', 'Garmins', 'Hand'))
    for n, (bike, auto) in enumerate(((None, 0), (d, d), (d, d), (d, d), (h, None), (None, None)), 1):
        saved(db, f'garmin_{n}', f'2026-03-0{n}', bike=bike, auto=auto)
    gear.set_ride_bike(db, 'garmin_2', d)                         # the default, but chosen
    gear.set_ride_bike(db, 'garmin_3', None)                      # none, but chosen
    acts = [act(n, f'2026-03-0{n}') for n in range(1, 7)]
    api = FakeAPI(acts, [item(1, 'Garmins')], {n: [uid(1)] for n in range(1, 7)})
    past(db, api)
    assert [on_(db, n) for n in range(1, 7)] == [g, d, None, g, h, g]
    rows, _ = gg.overview(db, 1)
    assert rows[0]['elsewhere'] == 1                              # 5, whose bike may or may not have been chosen
    gg.save(db, 1, {uid(1): {'match': str(g)}}, replace=True); db.commit()
    assert [on_(db, n) for n in range(1, 7)] == [g, d, None, g, g, g]


def test_a_hand_pick_after_garmins_stays(db):
    s1, s2 = kit.create(db, 1, 'S1'), kit.create(db, 1, 'S2')
    api = FakeAPI([act(1, '2026-03-01', 'running'), act(2, '2026-03-02', 'running')], [item(1, 'S1', 'Shoes'), item(2, 'S2', 'Shoes')], {1: [uid(1)], 2: [uid(1)]})
    sync(api)
    kit.set_activity_kit(db, 'garmin_1', s1); db.commit()          # the one it was on, said to be right
    api.on = {1: [uid(2)], 2: [uid(2)]}
    gg.recent(db, api, 1)
    assert on_(db, 1, 'kitId') == s1 and on_(db, 2, 'kitId') == s2


def test_a_bike_chosen_on_the_phone_outlives_its_recording(db):
    h, g = gear.create_bike(db, 1, 'Hand'), gear.create_bike(db, 1, 'G')
    saved(db, 'imp_9', '2026-03-01'); saved(db, 'garmin_1', '2026-03-01')
    gear.set_ride_bike(db, 'imp_9', h)
    duplicates.park(db, 'imp_9', 'garmin_1', 'x')
    past(db, FakeAPI([act(1, '2026-03-01')], [item(1, 'G')], {1: [uid(1)]}))
    gg.save(db, 1, {uid(1): {'match': str(g)}}, replace=True)
    assert on_(db, 1) == h


def test_assign_rides_counts_as_by_hand(db):
    d, g = gear.create_bike(db, 1, 'Default'), gear.create_bike(db, 1, 'Garmins')
    saved(db, 'garmin_1', '2026-03-01', bike=d, auto=d)
    gear.assign_rides(db, 1, d, date_from='2026-03-01', date_to='2026-03-01', only_unassigned=False)
    past(db, FakeAPI([act(1, '2026-03-01')], [item(1, 'Garmins')], {1: [uid(1)]}))
    assert on_(db, 1) == d and g


# ---------- past activities and later changes ----------
def test_past_activities_wait_for_the_button(db):
    d, g = gear.create_bike(db, 1, 'Default'), gear.create_bike(db, 1, 'G')
    saved(db, 'garmin_1', '2026-03-01', bike=d, auto=d)
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'G')], {1: [uid(1)]})
    gg.recent(db, api, 1)
    garmin_changes.full(db, api, 1)
    assert on_(db, 1) == d
    api.asked.clear()
    assert '1 activity now has' in past(db, api)
    assert on_(db, 1) == g and [c for c, _ in api.asked] == ['list', 'used']


def test_a_rate_limit_halfway_carries_on_where_it_stopped(db):
    ids = [gear.create_bike(db, 1, f'B{n}') for n in (1, 2, 3)]
    for n in (1, 2, 3):
        saved(db, f'garmin_{n}', f'2026-03-0{n}')
    api = FakeAPI([act(n, f'2026-03-0{n}') for n in (1, 2, 3)], [item(n, f'B{n}') for n in (1, 2, 3)], {n: [uid(n)] for n in (1, 2, 3)})
    api.fail[('used', uid(2))] = limited()
    assert 'after 1 of 3' in past(db, api)
    assert on_(db, 1) == ids[0] and on_(db, 3) is None
    api.fail, api.asked = {}, []
    db.execute('UPDATE Settings SET garminGearRetryAt=NULL'); db.commit()
    gg.resume(db, api, 1)
    assert api.asked == [('list', '7'), ('used', uid(2)), ('used', uid(3))] and on_(db, 3) == ids[2]
    gg.resume(db, api, 1)
    assert len(api.asked) == 3                                    # finished


def test_gear_with_more_than_a_page_of_activities(db, monkeypatch):
    monkeypatch.setattr(gg, 'PAGE', 10)
    api = FakeAPI(_many(25), [item(1, 'B')], {n: [uid(1)] for n in range(1, 26)})
    assert len(gg._read_activities(api, uid(1), whole=True)) == 25
    api.connectapi = lambda path, params=None: api._used(uid(1))[:10]      # one that ignores start ends it
    assert len(gg._read_activities(api, uid(1), whole=True)) == 10


def test_the_latest_are_found_when_garmin_lists_oldest_first(db, monkeypatch):
    monkeypatch.setattr(gg, 'RECENT', 5)
    api = FakeAPI(_many(12), [item(1, 'B')], {n: [uid(1)] for n in range(1, 13)})
    assert len(gg._read_activities(api, uid(1))) == 5
    api.oldest_first = True
    assert 'garmin_12' in gg._read_activities(api, uid(1))


def test_gear_changed_or_taken_off_in_garmin_later(db):
    a, b = gear.create_bike(db, 1, 'A'), gear.create_bike(db, 1, 'B')
    api = FakeAPI([act(1, '2026-03-01'), act(2, '2026-03-02')], [item(1, 'A'), item(2, 'B'), item(3, 'Old', status='retired')], {1: [uid(1)], 2: [uid(1)]})
    sync(api)
    gg.recent(db, api, 1)
    api.on, api.asked = {1: [uid(2)], 2: []}, []
    res = garmin_changes.run(db, api, 1)
    assert on_(db, 1) == b and on_(db, 2) == a                     # taken off there, kept here
    assert '1 activity now has the gear' in garmin_changes.describe(res)
    assert [c for c, _ in api.asked] == ['list', 'used', 'used']  # not the retired one
    assert db.execute("SELECT COUNT(*) FROM GarminGearUse WHERE activityId='garmin_1'").fetchone()[0] == 1
    assert (gear.bike_stats(db, a)['distance'], gear.bike_stats(db, b)['distance']) == (20000, 20000)


def test_moved_from_gear_since_retired(db):
    gear.create_bike(db, 1, 'A'); b = gear.create_bike(db, 1, 'B')
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'A'), item(2, 'B')], {1: [uid(1)]})
    sync(api)
    api.gear[0]['gearStatusName'] = 'retired'
    api.on = {1: [uid(2)]}
    gg.recent(db, api, 1)
    assert on_(db, 1) == b


# ---------- with Strava ----------
def _strava(db, aid, bike, status='matched', name='SB'):
    db.execute('INSERT OR IGNORE INTO StravaBike (riderId, name, bikeId, status) VALUES (1,?,?,?)', [name, bike, status])
    db.execute('INSERT INTO StravaGear (activityId, gear) VALUES (?,?)', [aid, name])


def test_an_activity_on_strava_too_counts_once(db):
    g = gear.create_bike(db, 1, 'G')
    saved(db, '555', '2026-03-01')                                # its Strava copy, here first
    api = FakeAPI([act(1, '2026-03-01')], [item(1, 'G')], {1: [uid(1)]})
    sync(api)
    assert db.execute('SELECT COUNT(*) FROM Activity').fetchone()[0] == 1
    assert db.execute('SELECT bikeId FROM Activity').fetchone()[0] == g and gear.bike_stats(db, g)['distance'] == 20000


@pytest.mark.parametrize('kept, aside', [('garmin_1', '555'), ('555', 'garmin_1')])
def test_strava_and_garmin_disagreeing_is_asked(db, kept, aside):
    s, g = gear.create_bike(db, 1, 'S'), gear.create_bike(db, 1, 'G')
    saved(db, kept, bike=s, auto=s); saved(db, aside)             # Strava's is the default too: it still isn't Garmin's to change
    duplicates.park(db, aside, kept, 'x')
    _strava(db, '555', s)
    past(db, FakeAPI([act(1, '2026-03-01')], [item(1, 'G')], {1: [uid(1)]}))
    assert on_(db, kept) == s and gg.overview(db, 1)[1] == 1
    [c] = merged_gear.conflicts(db, 1)
    assert c['fromGarmin'] and c['other']['name'] == 'G' and not c['fromStrava']
    f = checks.findings(db, kept, 1)[0]
    assert 'Garmin Connect has G' in f['text']
    checks.answer(db, kept, 1, 'merged_gear', 'use')
    assert on_(db, kept) == g and gear.bike_stats(db, s)['distance'] == 0
    checks.answer(db, kept, 1, 'merged_gear', 'undo')
    assert on_(db, kept) == s and len(merged_gear.conflicts(db, 1)) == 1      # asked again
    gg.switch(db, False)
    assert merged_gear.conflicts(db, 1) == []


@pytest.mark.parametrize('status', ['ignored', 'new'])
def test_a_strava_bike_left_out_or_waiting_isnt_filled_from_garmin(db, status):
    gear.create_bike(db, 1, 'G')
    saved(db, 'garmin_1'); saved(db, '555')
    duplicates.park(db, '555', 'garmin_1', 'x')
    _strava(db, '555', None, status)
    past(db, FakeAPI([act(1, '2026-03-01')], [item(1, 'G')], {1: [uid(1)]}))
    assert on_(db, 'garmin_1') is None


def test_keeping_the_gear_in_a_check_is_a_choice(db):
    d, p, g = (gear.create_bike(db, 1, n) for n in ('D', 'P', 'G'))
    saved(db, 'garmin_1', bike=d, auto=d); saved(db, 'imp_2', bike=p)
    duplicates.park(db, 'imp_2', 'garmin_1', 'x'); db.commit()
    checks.answer(db, 'garmin_1', 1, 'merged_gear', 'keep')
    past(db, FakeAPI([act(1, '2026-03-01')], [item(1, 'G')], {1: [uid(1)]}))
    assert on_(db, 'garmin_1') == d and g


# ---------- the pages ----------
class _NoThread:
    def __init__(self, *a, **k): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 'p.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr(garmin, 'connected', lambda s: True)
    app = app_module.create_app()
    with app.app_context():
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("UPDATE Settings SET garminSyncMode='full'")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'], s['av'] = True, av
    c.app = app
    return c


def test_the_switch_the_match_page_and_the_job(client, monkeypatch):
    text = lambda url: client.get(url).get_data(as_text=True)
    assert 'garminGearSwitch(this)' in text('/settings/garmin') and 'Garmin gear' not in text('/gear/')
    assert "does not use your gear" in text('/gear/garmin')
    assert 'error=' in client.post('/gear/garmin/past').headers['Location']
    assert client.post('/garmin/gear', json={'on': 'yes'}).status_code == 400
    assert client.post('/garmin/gear', json={'on': True}).get_json() == {'on': True}
    assert 'Garmin gear' in text('/gear/') and 'There is no gear from Garmin yet' in text('/gear/garmin')
    api = FakeAPI([act(1, '2026-03-01')], [item(1, '<b>Bike</b>'), item(2, 'Unused', 'Shoes')], {1: [uid(1)]})
    monkeypatch.setattr(garmin, '_client', lambda: api)
    with client.app.app_context():
        d = database.get_db()
        saved(d, 'garmin_1'); d.commit()
    assert client.post('/gear/garmin/past').status_code == 302 and 'Headwind reads your gear from Garmin now' in text('/gear/garmin')
    with client.app.app_context():
        from services import jobs
        d = database.get_db()
        job = d.execute("SELECT * FROM Job WHERE kind='garmin_gear_past'").fetchone()
        jobs.HANDLERS['garmin_gear_past'](dict(job, args=json.loads(job['args'])))
        d.execute("UPDATE Job SET state='done'"); d.commit()
    page = text('/gear/garmin')
    assert '&lt;b&gt;Bike' in page and '<b>Bike' not in page and 'Headwind read 2 pieces of gear' in page and 'Decide later' in page
    assert 'not matched yet' in text('/gear/')
    r = client.post('/gear/garmin', data={'uuid': [uid(1), uid(2)], 'match_0': 'new', 'was_0': 'new:', 'kind_0': 'road', 'match_1': 'later', 'was_1': 'new:'})
    assert 'Added+1+new' in r.headers['Location'] or 'Added%201%20new' in r.headers['Location']
    again = client.post('/gear/garmin', data={'uuid': [uid(1)], 'match_0': 'new', 'was_0': 'new:'})
    assert 'error=' in again.headers['Location']
    with client.app.app_context():
        d = database.get_db()
        assert d.execute('SELECT COUNT(*) FROM Bike').fetchone()[0] == 1 and items(d)['Unused']['status'] == 'new'
    assert client.post('/garmin/gear', json={'on': False}).get_json() == {'on': False}
    assert 'error=' in client.post('/gear/garmin').headers['Location']


def test_another_garmin_account_starts_again(db):
    past(db, FakeAPI([], [item(1, 'B')]))
    gg.other_account(db)
    api = FakeAPI([], [])
    gg.recent(db, api, 1)
    assert [c for c, _ in api.asked] == ['list'] and not db.execute('SELECT garminGearPast FROM Settings').fetchone()[0]
