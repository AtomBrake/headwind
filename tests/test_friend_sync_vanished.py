"""The receiving side when an athlete we follow is no longer shared: a leftover athlete on a friend's upgraded Headwind (feed codes share the
owner only), or anyone read with a paused code. Our sync keeps what it already has of them, under the name it had, gets nothing new, and
reports no error, sync after sync; the owner followed through the same code keeps coming. Two throwaway instances, end to end."""
import io
import logging

import pytest

import database
from routes import friends
from services import feed_tokens
from tests.test_friend_sync_segments import add_ride, make_app

TOM_TOKEN, PAUSED_TOKEN = feed_tokens.PREFIX + 'both', feed_tokens.PREFIX + 'paused'


@pytest.fixture
def tom(tmp_path):
    """The friend's instance, upgraded: Tom owns it, Kim is a leftover. One code shares Tom (it shared Kim too), one is paused (it shared only
    Kim)."""
    app = make_app(tmp_path / 'tom.db')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Kim', 0)")
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Alex', ?)", [feed_tokens._hash(TOM_TOKEN)])
        d.execute("INSERT INTO FeedToken (name, tokenHash, paused) VALUES ('Alex for Kim', ?, 1)", [feed_tokens._hash(PAUSED_TOKEN)])
        d.commit()
        add_ride(d, 'tom1', rider=1)
        add_ride(d, 'kim2', rider=2, day='2026-10-05')          # Kim's newest, after the upgrade: it must not arrive
    return app


@pytest.fixture
def alex(tmp_path, tom, monkeypatch):
    """Our instance: Tom followed (friend 1), Kim through the same code (2) and through the paused one (3), Kim's activities already here from
    before the upgrade, each friend synced once."""
    app = make_app(tmp_path / 'alex.db')
    client = tom.test_client()

    def fake_peer(url, headers, timeout):
        resp = client.get(url.split('tom.example', 1)[1], headers=headers)
        if resp.status_code != 200:
            import urllib.error
            raise urllib.error.HTTPError(url, resp.status_code, 'refused', {}, None)
        return io.BytesIO(resp.data)
    monkeypatch.setattr(friends, 'open_peer', fake_peer)
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        for fid, rid, name, rider_name, token in ((1, None, 'Tom', 'Tom', TOM_TOKEN), (2, 10, 'Kim via Tom', 'Kim', TOM_TOKEN),
                                                  (3, 11, 'Kim (own code)', 'Kim', PAUSED_TOKEN)):
            if rid:
                d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (?, 'Kim', 0)", [rid])
            d.execute("INSERT INTO Friend (id, name, url, token, riderName, riderId, lastSynced) VALUES (?, ?, 'https://tom.example', ?, ?, ?, "
                      "'2026-10-02 08:00:00')", [fid, name, token, rider_name, rid])
        d.commit()
        for fid, rid in ((2, 10), (3, 11)):
            add_ride(d, f'f{fid}_kim1', rider=rid)                # synced before the upgrade
            d.execute("UPDATE Activity SET srcUpdatedAt='2026-10-01 09:00:00' WHERE id=?", [f'f{fid}_kim1'])
        d.commit()
        yield d


def _kims(db, fid):
    return [r[0] for r in db.execute('SELECT id FROM Activity WHERE id LIKE ? ORDER BY id', [f'f{fid}_%'])]


@pytest.mark.parametrize('fid', [2, 3])
def test_a_vanished_athlete_keeps_what_we_have_and_syncs_quietly(alex, fid, caplog):
    with caplog.at_level(logging.INFO, logger='routes.friends'):
        for _ in range(3):
            assert friends._do_ride_sync(fid) == (0, None)                  # nothing new, and no error
    assert _kims(alex, fid) == [f'f{fid}_kim1']                            # what we had stays; kim2 never comes
    rider = alex.execute('SELECT riderId FROM Friend WHERE id=?', [fid]).fetchone()[0]
    assert alex.execute('SELECT name FROM Rider WHERE id=?', [rider]).fetchone()[0] == 'Kim'     # not renamed to the label we typed
    assert alex.execute('SELECT lastSynced FROM Friend WHERE id=?', [fid]).fetchone()[0] > '2026-10-02 08:00:00'
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], [r.getMessage() for r in caplog.records]


def test_the_owner_through_the_same_code_keeps_coming(alex):
    assert friends._do_ride_sync(1) == (1, None)
    assert _kims(alex, 1) == ['f1_tom1']
    assert friends._do_ride_sync(2) == (0, None)
    assert _kims(alex, 2) == ['f2_kim1']


def test_a_meta_from_an_older_headwind_that_doesnt_know_them_keeps_the_name(alex, monkeypatch):
    """A Headwind before this one says 'Unknown' for an athlete it has no one of that name for (renamed or deleted), with no manifest."""
    monkeypatch.setattr(friends, 'open_peer', lambda url, headers, timeout: io.BytesIO(b'{"type":"meta","name":"Unknown"}\n'))
    assert friends._do_ride_sync(2) == (0, None)
    assert alex.execute('SELECT name FROM Rider WHERE id=10').fetchone()[0] == 'Kim'
    assert _kims(alex, 2) == ['f2_kim1']
