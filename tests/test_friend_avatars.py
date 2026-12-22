"""Profile pictures shared with friends (services/friend_avatars.py): the feed's meta line sends the version of the owner's picture, and a
friend's Headwind fetches it from /api/avatar only when it changed, keeps its own re-encoded JPEG, clears it when the owner removes theirs,
and leaves it alone for a Headwind that sends no version. Two throwaway instances, end to end."""
import io
import json
import os
import urllib.error

import pytest
from PIL import Image

import database
from routes import friends
from services import feed_tokens, friend_avatars
from tests.test_friend_sync_segments import make_app

TOKEN, PAUSED = feed_tokens.PREFIX + 'avatar', feed_tokens.PREFIX + 'paused'


def _png(colour, size=(600, 400)):
    buf = io.BytesIO()
    Image.new('RGB', size, colour).save(buf, 'PNG')
    return buf.getvalue()


@pytest.fixture
def tom(tmp_path):
    """The friend's instance: Tom owns it and shares through TOKEN; PAUSED is a paused code."""
    app = make_app(tmp_path / 'tom.db')
    app.config['AVATAR_DIR'] = str(tmp_path / 'tom_avatars')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, avatarPath, isDefault) VALUES (1, 'Tom', 'custard_cream.svg', 1)")
        d.execute("INSERT INTO FeedToken (name, tokenHash) VALUES ('Alex', ?)", [feed_tokens._hash(TOKEN)])
        d.execute("INSERT INTO FeedToken (name, tokenHash, paused) VALUES ('Old', ?, 1)", [feed_tokens._hash(PAUSED)])
        d.commit()
    return app


class Peer:
    """Our side's open_peer, answered by Tom's instance. Counts the picture downloads; `old` strips 'avatar' from the meta line, as a Headwind
    from before 1.0 sends it; `picture` replaces what /api/avatar answers."""
    def __init__(self, tom):
        self.client, self.fetches, self.old, self.picture = tom.test_client(), 0, False, None

    def __call__(self, url, headers, timeout):
        path = url.split('tom.example', 1)[1]
        if path.startswith('/api/avatar'):
            self.fetches += 1
            if self.picture is not None:
                return io.BytesIO(self.picture)
        resp = self.client.get(path, headers=headers)
        if resp.status_code != 200:
            raise urllib.error.HTTPError(url, resp.status_code, 'refused', {}, None)
        data = resp.data
        if self.old and path.startswith('/api/feed'):
            lines = [json.loads(line) for line in data.decode().splitlines() if line]
            for o in lines:
                o.pop('avatar', None)
            data = ''.join(json.dumps(o) + '\n' for o in lines).encode()
        return io.BytesIO(data)


@pytest.fixture
def peer(tom, monkeypatch):
    p = Peer(tom)
    monkeypatch.setattr(friends, 'open_peer', p)
    return p


@pytest.fixture
def alex(tmp_path, peer):
    """Our instance, following Tom (friend 1), not synced yet."""
    app = make_app(tmp_path / 'alex.db')
    app.config['AVATAR_DIR'] = str(tmp_path / 'alex_avatars')
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderName) VALUES (1, 'Tom', 'https://tom.example', ?, 'Tom')", [TOKEN])
        d.commit()
        yield app


def _tom_uploads(tom, colour):
    with tom.app_context():
        d = database.get_db()
        friend_avatars.save(d, 1, _png(colour))
        d.commit()
        return d.execute('SELECT avatarPath FROM Rider WHERE id=1').fetchone()[0]


def _sync(alex):
    with alex.app_context():
        assert friends._do_ride_sync(1)[1] is None
        d = database.get_db()
        rid = d.execute('SELECT riderId FROM Friend WHERE id=1').fetchone()[0]
        return rid, d.execute('SELECT avatarPath FROM Rider WHERE id=?', [rid]).fetchone()[0]


def _files(app):
    folder = app.config['AVATAR_DIR']
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def test_no_picture_of_their_own_shows_an_initial(alex, tom, peer):
    meta = json.loads(tom.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': TOKEN}).data.decode().splitlines()[0])
    assert {k: meta[k] for k in ('type', 'name', 'avatar')} == {'type': 'meta', 'name': 'Tom', 'avatar': None}     # the custard cream is everyone's: not sent
    assert _sync(alex)[1] is None
    assert peer.fetches == 0


def test_their_picture_comes_once_and_again_only_when_it_changes(alex, tom, peer):
    first = _tom_uploads(tom, 'red')
    rid, path = _sync(alex)
    assert peer.fetches == 1
    assert path.startswith(f'rider_{rid}_') and path.endswith('.jpg') and _files(alex) == [path]
    with Image.open(os.path.join(alex.config['AVATAR_DIR'], path)) as img:
        assert img.format == 'JPEG' and max(img.size) == friend_avatars.SIZE

    assert _sync(alex) == (rid, path) and peer.fetches == 1               # the same version: nothing fetched

    second = _tom_uploads(tom, 'blue')
    assert second != first and _files(tom) == [second]                    # Tom's old file went too
    _, newer = _sync(alex)
    assert peer.fetches == 2 and newer != path and _files(alex) == [newer]   # a new address, and the old file gone


def test_removing_their_picture_clears_ours(alex, tom, peer):
    _tom_uploads(tom, 'red')
    _sync(alex)
    with tom.app_context():
        d = database.get_db()
        friend_avatars.clear(d, 1)
        d.commit()
    assert _sync(alex)[1] is None and _files(alex) == []


def test_an_older_headwind_leaves_the_picture_alone(alex, tom, peer):
    _tom_uploads(tom, 'red')
    rid, path = _sync(alex)
    peer.old = True
    with tom.app_context():
        d = database.get_db()
        friend_avatars.clear(d, 1)
        d.commit()
    assert _sync(alex) == (rid, path) and _files(alex) == [path]


@pytest.mark.parametrize('answer', [b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                                    b'x' * (friend_avatars.MAX_BYTES + 1)])
def test_anything_but_a_picture_is_never_stored(alex, tom, peer, answer):
    _tom_uploads(tom, 'red')
    rid, path = _sync(alex)
    _tom_uploads(tom, 'blue')
    peer.picture = answer
    assert _sync(alex) == (rid, path) and _files(alex) == [path]           # the one we had stays, and the next sync tries again
    peer.picture = None
    assert _sync(alex)[1] != path


def test_removing_the_friend_deletes_the_file(alex, tom, peer):
    _tom_uploads(tom, 'red')
    _sync(alex)
    assert alex.test_client().post('/friends/1/delete').status_code == 302
    assert _files(alex) == []


def test_api_avatar_only_for_the_owner_and_a_live_code(tom):
    client = tom.test_client()
    assert client.get('/api/avatar', headers={'X-Feed-Token': TOKEN}).status_code == 404         # no picture of their own
    _tom_uploads(tom, 'red')
    ok = client.get('/api/avatar?rider=tom', headers={'X-Feed-Token': TOKEN})
    assert ok.status_code == 200 and ok.headers['X-Content-Type-Options'] == 'nosniff'
    assert ok.mimetype == 'application/octet-stream'
    assert client.get('/api/avatar').status_code == 403
    assert client.get('/api/avatar', headers={'X-Feed-Token': PAUSED}).status_code == 404
    assert client.get('/api/avatar?rider=Kim', headers={'X-Feed-Token': TOKEN}).status_code == 404


def test_a_backup_and_an_athletes_files_keep_the_new_names(tom):
    from services import athlete_data, backup
    name = _tom_uploads(tom, 'red')
    assert backup._AVATAR_RE.match('avatars/' + name) and athlete_data._avatar(name) == [name]
    assert not backup._AVATAR_RE.match('avatars/custard_cream.svg') and athlete_data._avatar('rider_1_x.svg') == []
