"""A climb of 0 on an activity whose track climbs, because its file gave none: put right as a FIT file is read (parser.missing_climb), and once for
what was saved before (services/track_climb.repair). Files made here."""
import json
import struct

import pytest

import database
from routes import import_rides
from services import checks, garmin, parser, track_climb, uplift
from tests.test_checks_auto import _save, db  # noqa: F401  (db is a fixture)
from tests.test_unread_files import _crc, app, csv_row, export, fit_file, run, track  # noqa: F401  (app is a fixture)

HILL = lambda i: 100 + min(i, 60 - i)                    # 30 m up, and down again
FLAT = lambda i: 100 + (i * 7 % 3)                       # 2 m of noise


def fit(alt=HILL, sport=2, ascent=None, gps=True):
    """A FIT file whose session has no total_ascent, or this one (0 included)."""
    points = track(alt=alt)
    if not gps:
        points = [(s, None, None, a, d) for s, _, _, a, d in points]
    data = fit_file(points, sport=sport)
    if ascent is None:
        return data
    body = data[14:-2]
    at = body.index(struct.pack('<BBBHB', 0x41, 0, 0, 18, 6))
    head, ses = body[:at], body[at:]
    ses = ses[:5] + b'\x07' + ses[6:24] + struct.pack('BBB', 22, 2, 0x84) + ses[24:] + struct.pack('<H', ascent)
    header = struct.pack('<BBHI4s', 14, 0x10, 2132, len(head + ses), b'.FIT')
    out = header + struct.pack('<H', _crc(header)) + head + ses
    return out + struct.pack('<H', _crc(out))


def climb(d, aid):
    return d.execute('SELECT totalElevationGain FROM Activity WHERE id=?', [aid]).fetchone()[0]


def as_before(d, act):
    """Saved as Headwind did before: the climb 0, with nothing in the history."""
    act.pop('autoFixes', None)
    act['totalElevationGain'] = 0
    aid = _save(d, act)
    d.execute('UPDATE Settings SET trackClimbDone=0')
    return aid


@pytest.mark.parametrize('ascent', [None, 0])
@pytest.mark.parametrize('sport', [1, 2, 17])                          # a run, a ride, a hike
def test_a_file_with_no_climb_gets_the_tracks(ascent, sport):
    act = parser.parse_fit(fit(sport=sport, ascent=ascent))
    assert act['totalElevationGain'] == pytest.approx(30, abs=4)
    assert act['autoFixes']['track_climb'] == {'before': {'totalElevationGain': 0}, 'after': {'totalElevationGain': act['totalElevationGain']}}


def test_the_devices_own_climb_stays():
    act = parser.parse_fit(fit(ascent=12))
    assert act['totalElevationGain'] == 12 and 'autoFixes' not in act


@pytest.mark.parametrize('kw', [{'alt': FLAT}, {'gps': False}, {'sport': 5}, {'sport': 13}, {'alt': lambda i: 100 + 9000 * (i == 30)}],
                         ids=['flat', 'no GPS', 'a swim', 'alpine skiing', 'a broken barometer'])
def test_0_stays_where_it_is_right(db, kw):  # noqa: F811
    act = parser.parse_fit(fit(**kw))
    assert act['totalElevationGain'] == 0 and 'track_climb' not in act.get('autoFixes', {})
    aid = as_before(db, act)
    assert track_climb.repair(db) == {'ran': True, 'fixed': []} and climb(db, aid) == 0


def test_the_repair_gives_what_an_import_gives_once_and_undo_is_for_good(db):  # noqa: F811
    new = parser.parse_fit(fit())['totalElevationGain']
    aid = as_before(db, parser.parse_fit(fit()))
    assert track_climb.repair(db)['fixed'] == [(aid, new)] and climb(db, aid) == new
    assert track_climb.repair(db) == {'ran': False}
    [h] = checks.history(db, aid)
    assert h['kind'] == 'track_climb' and h['can_undo'] and [(f['before'], f['after']) for f in h['figures']] == [(0, new)]
    checks.undo(db, aid, 1, h['id'])
    db.execute('UPDATE Settings SET trackClimbDone=0')
    assert climb(db, aid) == 0 and track_climb.repair(db)['fixed'] == []
    assert import_rides._offer_change(db, parser.parse_fit(fit()), 'a.fit') is False      # nor offered when the file is read again


def test_the_repair_takes_stravas_climb_first(db):  # noqa: F811
    aid = as_before(db, parser.parse_fit(fit()))
    db.execute("UPDATE Activity SET rawData=? WHERE id=?", [json.dumps({'stravaClimb': 27.5}), aid])
    assert track_climb.repair(db)['fixed'] == [(aid, 27.5)]
    assert 'Strava' in checks.history(db, aid)[0]['what']


def test_the_repair_leaves_a_friends_and_heights_from_the_map(db):  # noqa: F811
    aid = as_before(db, parser.parse_fit(fit()))
    db.execute("UPDATE Activity SET elevationSource='ground' WHERE id=?", [aid])
    assert track_climb.repair(db)['fixed'] == []
    db.execute("UPDATE Activity SET elevationSource='recorded', riderId=2 WHERE id=?", [aid])
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
    db.execute('UPDATE Settings SET trackClimbDone=0')
    assert track_climb.repair(db)['fixed'] == []


def test_an_uplift_days_recording_changes_under_the_day(db):  # noqa: F811
    aid = as_before(db, parser.parse_fit(fit()))
    uplift.apply(db, aid, [[100, 200]])
    db.commit()
    [(_, new)] = track_climb.repair(db)['fixed']
    r = db.execute('SELECT * FROM Activity WHERE id=?', [aid]).fetchone()
    assert uplift.recorded(r)['totalElevationGain'] == new and 0 < r['totalElevationGain'] < new


def test_a_crop_in_garmin_with_no_climb_gets_the_tracks():
    act = parser.parse_fit(fit())
    a = {'startTimeGMT': act['startDateLocal'][:19].replace('T', ' '), 'elapsedDuration': 400, 'distance': 1334, 'elevationGain': 0}
    cut = garmin.garmin_window(act, a)
    assert cut['cropped'] and cut['totalElevationGain'] == pytest.approx(30, abs=4)
    assert garmin.garmin_window(act, {**a, 'elevationGain': 21})['totalElevationGain'] == 21


def test_the_step_marks_an_empty_database_done(db):  # noqa: F811
    assert database.STEPS[67] == (database._step_68, False)
    db.execute('UPDATE Settings SET trackClimbDone=0')
    database._step_68(db)
    assert db.execute('SELECT trackClimbDone FROM Settings').fetchone()[0] == 1


def test_a_strava_export_gives_stravas_climb(app):  # noqa: F811
    with app.app_context():
        d = database.get_db()
        run(export([csv_row('1', 'activities/1.fit', climb=26)], {'activities/1.fit': fit()}))
        assert climb(d, '1') == 26 and 'Strava' in checks.history(d, '1')[0]['what']


def test_noise_on_a_flat_track_is_no_climb_and_a_point_each_second_keeps_the_hills():
    import random
    rnd = random.Random(1)
    st = lambda alts, step: {'time': {'data': [i * step for i in range(len(alts))]}, 'altitude': {'data': alts}, 'latlng': {'data': [[54.5, -1.9]] * len(alts)}}
    assert parser.missing_climb(st([50 + rnd.gauss(0, 1.5) for _ in range(3600)], 1), 'Run') == 0
    hill = lambda s: 50 + 40 * abs((s / 300) % 2 - 1)                  # 40 m up and down, 6 times in an hour
    for step in (1, 8):
        assert parser.missing_climb(st([hill(s) + rnd.gauss(0, 0.5) for s in range(0, 3600, step)], step), 'Run') == pytest.approx(240, abs=15)
