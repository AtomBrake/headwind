"""What a request may change keeps to the owner, or to what the owner's pages show: Delete all blips takes the owner's blips whatever the form says;
Recently deleted's restore and empty leave a leftover athlete's alone (the list doesn't show them); a friend's athlete can't be renamed or given a
picture here (friend sync would put theirs back); the named-storm check claims and gives back only the owner's rides; and a friend's food photo
is checked against the feed with one query. Full app with the leftover, friend and owner of test_leftover_athletes, throwaway DB."""
import io
import re
from datetime import date

import pytest

import database
from services import recently_deleted, shared_foods, storms
from tests.test_leftover_athletes import FRIEND, LEFT, OWNER, _client
from tests.test_storm_check import CENTRE, condition, db, fetcher, ride   # noqa: F401  (db: fixture)
from services import logs


@pytest.fixture
def client(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    yield c
    logs.setup()


def _q(client, sql, args=()):
    with client.application.app_context():
        return database.get_db().execute(sql, args).fetchall()


def _do(client, sql, args=()):
    with client.application.app_context():
        d = database.get_db()
        d.execute(sql, args)
        d.commit()


def _blip(client, aid, rider):
    _do(client, "INSERT INTO Activity (id, name, sportType, type, riderId, startDateLocal, startDate, distance, movingTime, elapsedTime, rawData, flagReason) "
                "VALUES (?, 'Blip', 'Ride', 'Ride', ?, '2026-10-02T08:00:00', '2026-10-02T08:00:00Z', 50, 20, 20, '{}', 'only 50 m')", [aid, rider])
    with client.application.app_context():
        from services import sanity
        sanity.flag(database.get_db(), aid)                          # its "looks wrong" finding, as every save makes
        database.get_db().commit()


def test_delete_all_blips_takes_the_owners_whatever_the_form_says(client):
    _blip(client, 'own_blip', OWNER)
    _blip(client, 'left_blip', LEFT)
    _blip(client, 'friend_blip', FRIEND)
    for rider in (str(LEFT), str(FRIEND)):                          # the field the form used to send
        assert client.post('/activities/flagged/delete-blips', data={'rider': rider}).status_code == 302
    assert {r[0] for r in _q(client, "SELECT id FROM Activity WHERE id LIKE '%_blip'")} == {'left_blip', 'friend_blip'}
    _blip(client, 'own_blip2', OWNER)                               # so the dashboard has the form again: it sends no rider
    assert 'name="rider"' not in client.get('/dashboard').get_data(as_text=True).split('delete-blips')[1][:600]


def test_recently_deleted_leaves_a_leftovers_alone(client):
    binned = "SELECT rowJson <> '{}' FROM ActivityDuplicate WHERE id='left_bin' AND status='deleted'"
    for choice in ('restore', 'empty'):
        assert client.post(f'/import/deleted/left_bin/{choice}').status_code == 302
    assert client.post('/import/deleted/batch/empty', data={'ids': ['left_bin']}).status_code == 302
    assert _q(client, binned)[0][0] == 1 and not _q(client, "SELECT 1 FROM Activity WHERE id='left_bin'")
    with client.application.app_context():
        d = database.get_db()
        assert recently_deleted.restore(d, 'left_bin') is None and recently_deleted.empty(d, ['left_bin'], client.application.config['DATABASE']) == 0
        assert recently_deleted.ids_of(d, LEFT) == ['left_bin']
    _do(client, "UPDATE ActivityDuplicate SET parkedAt=datetime('now', '-40 days') WHERE id='left_bin'")
    with client.application.app_context():                          # after the 30 days it goes, a leftover's too
        assert recently_deleted.purge(database.get_db(), client.application.config['DATABASE']) == 1
    assert _q(client, binned)[0][0] == 0


def test_deleting_a_leftover_empties_their_recently_deleted(client, monkeypatch):
    emptied = []
    real = recently_deleted.empty
    monkeypatch.setattr(recently_deleted, 'empty', lambda db, ids, path, everyone=False, files=True: emptied.append((ids, everyone)) or real(db, ids, path, everyone, files))
    assert client.post(f'/athletes/{LEFT}/delete').status_code == 302
    assert emptied == [(['left_bin'], True)]


def _png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), 'red').save(buf, 'PNG')
    return buf.getvalue()


def test_a_friends_athlete_cant_be_renamed_or_given_a_picture(client):
    assert client.post(f'/athletes/{FRIEND}/edit', data={'name': 'Renamed'}).status_code == 400
    up = client.post(f'/athletes/{FRIEND}/avatar', data={'avatar': (io.BytesIO(_png()), 'a.png')}, content_type='multipart/form-data')
    assert up.status_code == 400
    assert _q(client, 'SELECT name, avatarPath FROM Rider WHERE id=?', [FRIEND])[0][:] == ('Kim Kestrel', None)
    page = client.get(f'/athletes/{FRIEND}').get_data(as_text=True)
    assert f'/athletes/{FRIEND}/edit' not in page and f'/athletes/{FRIEND}/avatar' not in page and 'gear/default' not in page
    assert client.post('/athletes/999/edit', data={'name': 'x'}).status_code == 404


def test_the_owner_and_a_leftover_still_can(client):
    for rid in (OWNER, LEFT):
        assert client.post(f'/athletes/{rid}/edit', data={'name': f'New {rid}'}).status_code == 302
        up = client.post(f'/athletes/{rid}/avatar', data={'avatar': (io.BytesIO(_png()), 'a.png')}, content_type='multipart/form-data')
        assert up.status_code == 302
        name, path = _q(client, 'SELECT name, avatarPath FROM Rider WHERE id=?', [rid])[0]
        assert name == f'New {rid}' and re.fullmatch(rf'rider_{rid}_[0-9a-f]{{16}}\.jpg', path)      # named by its hash (services/friend_avatars.py)


def test_an_svg_avatar_is_refused(client):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    client.post(f'/athletes/{OWNER}/avatar', data={'avatar': (io.BytesIO(svg), 'a.svg')}, content_type='multipart/form-data')
    assert _q(client, 'SELECT avatarPath FROM Rider WHERE id=?', [OWNER])[0][0] is None


def test_a_friends_food_photo_is_checked_with_one_query(client):
    url = 'local:' + 'b' * 40 + '.jpg'
    _do(client, "UPDATE CustomFood SET imageUrl=? WHERE riderId=?", [url, LEFT])
    with client.application.app_context():
        assert not shared_foods.in_feed(OWNER, url) and shared_foods.in_feed(LEFT, url)       # a leftover's food isn't in the owner's feed
        database.get_db().execute("INSERT INTO FoodOverride (barcode, name, imageUrl) VALUES ('123', 'Bar', ?)", [url])
        assert shared_foods.in_feed(OWNER, url) and shared_foods.in_feed(None, url)          # an override is the instance's
        assert not shared_foods.in_feed(OWNER, 'local:other.jpg')


# ── The named-storm check (services/storms.check) ───────────────────────

def test_the_storm_check_claims_and_gives_back_only_the_owners_rides(db):
    storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: CENTRE}), today=date(2026, 12, 4))
    ride(db, 'mine', '2026-10-24', 62)
    ride(db, 'sams', '2026-10-24', 62, rider=2)
    ride(db, 'mon_mine', '2026-10-26', 64)
    ride(db, 'mon_sams', '2026-10-26', 64, rider=2)
    storms.claim_all(db, 1)
    storms.claim_all(db, 2)                                         # claimed when they were imported, under the old rule
    moved = CENTRE.replace('<p>24-25 October 2026</p>', '<p>25-26 October 2026</p>')
    res = storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: moved}), today=date(2026, 12, 11))
    assert res['released'] == 1 and res['claimed'] == 1
    assert condition(db, 'mine')[2] is None and condition(db, 'mon_mine')[0] == 'Storm'
    assert condition(db, 'sams')[2] == 'storm' and condition(db, 'mon_sams')[0] == 'Rain'     # another athlete's: as it was


def test_with_no_owner_yet_the_check_only_updates_the_list(db):
    ride(db, 'gusty', '2026-10-24', 62)
    res = storms.run_check(db, None, fetch=fetcher({storms.SOURCE: CENTRE}), today=date(2026, 12, 4))
    assert [s[0] for s in res['added']] == ['Austen', 'Boelo'] and res['claimed'] == 0 and condition(db, 'gusty')[0] == 'Rain'
