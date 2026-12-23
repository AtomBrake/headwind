"""FIT files read with fitdecode (services/parser._fit_messages): an activity keeps the id it had when fitparse read it, so importing its file again
finds the one saved, and a damaged, cut short or empty file fails, or gives what came before the damage, as it did. Files made here."""
import io
import json
import struct
import zipfile
from datetime import datetime
from importlib import metadata

import pytest

import database
from routes import import_rides
from services import garmin, parser, reimport
from tests.test_unread_files import START, app, export, csv_row, fit_file, run, track    # noqa: F401  (app is a fixture)

FITPARSE_ID = 'imp_af39dd6aaabe77'          # what Headwind saved fit_file(track()) as while fitparse read it: never to be changed to make a test pass

WHOLE = fit_file(track())
JUNK = b'\x0e\x10' + b'\xff' * 400
DEFINITION_END = 14 + 6 + 5 * 3             # the header, then the record definition: cut before this and there's no point to keep
BAD = {
    'empty': b'',
    'one byte': WHOLE[:1],
    'half a header': WHOLE[:8],
    'a header without its CRC': WHOLE[:12],
    'only a header': WHOLE[:14],
    'cut in the definition': WHOLE[:DEFINITION_END - 4],
    'cut before the first point': WHOLE[:DEFINITION_END + 3],
    'junk': JUNK,
    'not a FIT file': b'<html>Sign in</html>',
    'data size of 0': WHOLE[:4] + bytes(4) + WHOLE[8:],
    'a message nothing defined': WHOLE[:DEFINITION_END] + b'\x07' + WHOLE[DEFINITION_END + 1:],
    'data size inside a point': WHOLE[:4] + struct.pack('<I', DEFINITION_END - 14 + 5) + WHOLE[8:],
    'a field of no size': WHOLE[:21] + b'\0' + WHOLE[22:],
}


# ---------- the time zone ----------

@pytest.mark.parametrize('data', [WHOLE, fit_file(track(), session=False, crc=False)], ids=['with a session', 'from its points'])
def test_an_activity_keeps_the_id_fitparse_gave_it(data):
    act = parser.parse_fit(data)
    assert act['id'] == FITPARSE_ID
    assert act['startDateLocal'] == START.isoformat()                               # and still says it's UTC


def test_every_time_is_naive_utc():
    times = [v for _, fields in parser._fit_messages(WHOLE) for v in fields.values() if isinstance(v, datetime)]
    assert len(times) == 63 and all(t.tzinfo is None for t in times)               # 61 points, the session's start and end
    assert times[0] == START.replace(tzinfo=None)


def test_a_file_saved_with_fitparse_is_the_same_activity_when_imported_again(app):
    def events(data):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('ride.fit', data)
        z = zipfile.ZipFile(buf)
        return [json.loads(e[len('data: '):]) for e in import_rides._process_generic_zip(z, z.namelist(), 1)][-1]
    with app.app_context():
        db = database.get_db()
        assert events(WHOLE)['imported'] == 1
        db.execute("UPDATE ImportSeen SET fingerprint='read with fitparse'")       # as the version before left it
        db.commit()
        again = events(WHOLE)
        assert (again['imported'], again['changed'], again['errors'], again['unchanged']) == (0, 0, 0, 0)     # read again, nothing to offer
        assert [r['id'] for r in db.execute('SELECT id FROM Activity')] == [FITPARSE_ID]
        assert reimport.pending(db) == []
        assert events(WHOLE)['unchanged'] == 1                                      # and not read a third time


def test_the_reader_version_follows_libraries_that_are_installed():
    for lib in reimport.READER_LIBRARIES:                                           # a wrong name would only ever count as 'none'
        assert metadata.version(lib)


def test_a_sport_newer_than_fitparses_profile_is_known():
    assert parser.parse_fit(fit_file(track(), sport=62))['sportType'] == 'HIIT'      # fitparse gave the bare number, which came in as Other


# ---------- damaged files ----------

@pytest.mark.parametrize('kind', BAD)
def test_a_bad_file_fails_and_says_why(kind):
    with pytest.raises(Exception) as e:
        parser.parse_fit(BAD[kind])
    assert str(e.value).strip()


@pytest.mark.parametrize('kind', BAD)
def test_a_garmin_sync_reports_a_bad_file(kind):
    class API:
        class ActivityDownloadFormat:
            ORIGINAL = 'orig'

        def download_activity(self, aid, dl_fmt=None):
            b = io.BytesIO()
            with zipfile.ZipFile(b, 'w') as z:
                z.writestr('1_ACTIVITY.fit', BAD[kind])
            return b.getvalue()
    parsed, (stage, err) = garmin.read_recording(API(), {'activityId': 1, 'activityName': 'Ride'})
    assert parsed is None and stage == 'parse'
    assert err.startswith('1_ACTIVITY.fit: ') and err.removeprefix('1_ACTIVITY.fit: ').strip()


def test_bad_files_in_an_export_are_listed_and_the_rest_come_in(app):
    rows = [csv_row(str(i), f'activities/{i}.fit', START.replace(day=i + 1)) for i in range(len(BAD))] + [csv_row('99', 'activities/99.fit', START.replace(day=28))]
    files = {f'activities/{i}.fit': data for i, data in enumerate(BAD.values())}
    files['activities/99.fit'] = fit_file(track(), START.replace(day=28))
    with app.app_context():
        done = run(export(rows, files))
        assert done['errors'] == 0 and [u['id'] for u in done['unread']] == [str(i) for i in range(len(BAD))]
        assert len(reimport.problems(database.get_db())) == len(BAD)


@pytest.mark.parametrize('tail', [b'', b'\0' * 2, b'\0' * 11], ids=['cut', 'cut then zeros', 'whole then zeros'])
def test_what_came_before_the_end_is_kept(tail):
    data = WHOLE + tail if len(tail) == 11 else WHOLE[:DEFINITION_END + 40 * 19 + 7] + tail
    act = parser.parse_fit(data)
    assert len(json.loads(act['streams'])['time']['data']) == (61 if len(tail) == 11 else 40)


def test_a_file_followed_by_something_else_fails_as_it_did():
    with pytest.raises(Exception):
        parser.parse_fit(WHOLE + b'\0' * 40)


def test_a_longer_header_is_read():
    act = parser.parse_fit(bytes([20]) + WHOLE[1:14] + bytes(6) + WHOLE[14:])
    assert act['id'] == FITPARSE_ID
