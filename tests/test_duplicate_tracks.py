"""Two recordings of one session that only their tracks give away (services/duplicates._same_points, _recorded_twice): an app's copy with its own
start time, minutes out, and two devices on one ski day that measured very different distances. And the once-only check of what is saved
(recheck_tracks). Tracks made here."""
import json

import pytest

import database
from services import duplicates as dup
from tests.test_duplicate_rules import _insert, _live, _parked, _row, app  # noqa: F401  (app is a fixture)


def _laps(secs, step=10, shift=0.0, lng=6.9):
    """A timed track up and down one hill, 20 minutes a lap; shift: degrees north."""
    pts = [[round(45.9 + shift + 0.02 * abs((i * step) % 1200 - 600) / 600 + i * 1e-7, 7), lng] for i in range(secs // step + 1)]
    return json.dumps({'time': {'data': [i * step for i in range(len(pts))]}, 'latlng': {'data': pts}})


def _pair(kind):
    ski = dict(sport='AlpineSki', averageHeartrate=100)
    return {
        # the same points, 10 minutes apart, and a very different distance
        'copy': (_row('wk_1', '2026-03-13T07:44:00', 20000, 27000, streams=_laps(20000), **ski),
                 _row('1001', '2026-03-13T07:54:00', 20000, 15400, streams=_laps(20000), **ski)),
        # a short one: the copy starts after the first one ended, under another sport
        'short copy': (_row('1002', '2026-06-06T15:45:00', 300, 110, 'Kitesurf', streams=_laps(300)),
                       _row('wk_2', '2026-06-06T15:51:00', 300, 110, 'Surf', streams=_laps(300))),
        # two devices: started and stopped minutes apart, 80 m between their tracks
        'two devices': (_row('wk_3', '2026-02-07T08:22:00', 25000, 34600, streams=_laps(25000), **ski),
                        _row('1003', '2026-02-07T08:22:20', 25400, 28000, streams=_laps(25400, shift=0.0007), **ski)),
        # a lap of one circuit, then the next: as long, but not the same points
        'two laps': (_row('1004', '2026-05-01T08:00:00', 1200, 5000, streams=_laps(1200)),
                     _row('1005', '2026-05-01T08:25:00', 1200, 5000, streams=_laps(1200, shift=0.00001))),
        # a walk with the bike's computer still on
        'other sport': (_row('1006', '2026-05-18T08:00:00', 13000, 17000, streams=_laps(13000)),
                        _row('1007', '2026-05-18T08:05:00', 12000, 1700, 'Walk', streams=_laps(12000))),
        # one of them has no track, so nothing says it is the same
        'no track': (_row('1008', '2026-05-18T08:00:00', 13000, 17000, streams=_laps(13000)),
                     _row('1009', '2026-05-18T08:05:00', 12000, 1700)),
        # a device that stood still
        'still': (_row('1010', '2026-05-18T08:00:00', 300, 100, streams=json.dumps({'time': {'data': list(range(300))}, 'latlng': {'data': [[50.0, -3.0]] * 300}})),
                  _row('1011', '2026-05-18T08:20:00', 300, 100, streams=json.dumps({'time': {'data': list(range(300))}, 'latlng': {'data': [[50.0, -3.0]] * 300}}))),
        # 9 km apart at the same time: another person's file, or a clock that is out
        'elsewhere': (_row('1012', '2026-02-08T08:22:00', 25000, 34600, streams=_laps(25000), **ski),
                      _row('1013', '2026-02-08T08:25:00', 25400, 28000, streams=_laps(25400, shift=0.08), **ski)),
    }[kind]


TWICE = ('copy', 'short copy', 'two devices')


@pytest.mark.parametrize('kind', TWICE + ('two laps', 'other sport', 'no track', 'still', 'elsewhere'))
def test_one_session_or_two(kind):
    a, b = _pair(kind)
    assert dup.same_ride(a, b) is dup.same_ride(b, a) is (kind in TWICE)


@pytest.mark.parametrize('kind', TWICE)
def test_a_new_recording_is_set_aside_not_deleted(app, kind):  # noqa: F811
    with app.app_context():
        db = database.get_db()
        a, b = _pair(kind)
        _insert(db, a)
        _insert(db, b)
        res = dup.resolve(db, b['id'])
        assert _live(db) == {res['kept']} and _parked(db) == {res['parked']: res['kept']} and {res['kept'], res['parked']} == {a['id'], b['id']}


def test_the_saved_ones_once(app):  # noqa: F811
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
        db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
        for kind in TWICE + ('two laps', 'elsewhere'):
            for r in _pair(kind):
                _insert(db, r)
                if kind == 'copy':
                    _insert(db, {**r, 'id': 'f1_' + r['id'], 'riderId': 2})
        kept = [dict(r, id='k' + r['id'], startDate=r['startDate'].replace('2026', '2025'), startDateLocal=r['startDateLocal'].replace('2026', '2025'))
                for r in _pair('copy')]                        # two that the athlete keeps apart
        for r in kept:
            _insert(db, r)
        db.execute("INSERT INTO ActivityDuplicate (id, primaryId, riderId, status, rowJson) VALUES (?, ?, 1, 'kept_both', '{}')", [kept[0]['id'], kept[1]['id']])
        db.execute('UPDATE Settings SET dupTracksDone=0')
        before = _live(db)
        res = dup.recheck_tracks(db)
        assert len(res['merged']) == 3 and before - _live(db) == {p for _, p in res['merged']}
        assert {frozenset(m) for m in res['merged']} == {frozenset(r['id'] for r in _pair(k)) for k in TWICE}
        assert dup.recheck_tracks(db) == {'ran': False, 'merged': []}


def test_the_step_marks_an_empty_database_done(app):  # noqa: F811
    with app.app_context():
        db = database.get_db()
        assert database.STEPS[72] == (database._step_73, False)
        db.execute('UPDATE Settings SET dupTracksDone=0')
        database._step_73(db)
        assert db.execute('SELECT dupTracksDone FROM Settings').fetchone()[0] == 1
