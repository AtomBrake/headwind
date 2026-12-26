"""docker_entrypoint.py, the Docker image's entrypoint: what it hands over to the headwind user, when it drops root, the Garmin sign-in it copies
from the old Windows app's layout, and when it runs the database steps. Tests don't run as root, so os.chown and the calls that drop root are
recorded, not made, and ownership is what a stand-in for os.lstat says."""
import importlib.util
import os
import sys

import pytest

import docker_entrypoint as ep

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def owners(monkeypatch):
    """{path: (uid, gid)}: os.lstat reports these owners, 1000:1000 for any path not in it. Returns the dict to fill."""
    told = {}
    real = os.lstat

    def lstat(path):
        st = real(path)
        uid, gid = told.get(os.fspath(path), (1000, 1000))
        fields = list(st[:10])
        fields[4], fields[5] = uid, gid
        return os.stat_result(fields)
    monkeypatch.setattr(ep.os, 'lstat', lstat)
    return told


@pytest.fixture
def chowns(monkeypatch):
    """The os.chown calls, as (path, uid, gid, follow_symlinks)."""
    calls = []

    def chown(path, uid, gid, *, follow_symlinks=True):
        calls.append((os.fspath(path), uid, gid, follow_symlinks))
    monkeypatch.setattr(ep.os, 'chown', chown)
    return calls


@pytest.fixture
def box(tmp_path, monkeypatch):
    """The container's folders, in tmp_path: /data and /app/.garmin_tokens, and the entrypoint pointed at them."""
    data = tmp_path / 'data'
    tokens = tmp_path / 'app' / '.garmin_tokens'
    data.mkdir()
    (tmp_path / 'app').mkdir()
    monkeypatch.setattr(ep, 'DATA', str(data))
    monkeypatch.setattr(ep, 'TOKENS', str(tokens))
    monkeypatch.setattr(ep, 'OLD_TOKENS', str(data / 'garmin_tokens'))
    monkeypatch.setattr(ep, 'AVATARS', str(data / 'avatars'))
    monkeypatch.setattr(ep, 'MAPS', str(data / 'brouter' / 'segments4'))
    return data, tokens


@pytest.fixture
def process(monkeypatch):
    """Stands in for what changes the process: dropping root, the database steps and the exec. Returns the list of what happened, in order."""
    did = []
    monkeypatch.setattr(ep.os, 'initgroups', lambda user, gid: did.append(('initgroups', user, gid)))
    monkeypatch.setattr(ep.os, 'setgid', lambda gid: did.append(('setgid', gid)))
    monkeypatch.setattr(ep.os, 'setuid', lambda uid: did.append(('setuid', uid)))
    monkeypatch.setattr(ep, 'no_new_privs', lambda: did.append(('no_new_privs',)))
    monkeypatch.setattr(ep.subprocess, 'call', lambda cmd: did.append(('call', cmd)) or 0)
    monkeypatch.setattr(ep.os, 'execvp', lambda file, args: did.append(('exec', file, args)))
    monkeypatch.setenv('HOME', '/root')
    return did


def as_root(monkeypatch, root=True):
    monkeypatch.setattr(ep.os, 'geteuid', lambda: 0 if root else 1000)


def test_the_planners_map_folder_is_made_before_the_handover(box, process, chowns, monkeypatch):
    """Docker would make it root's for the brouter container, and Headwind could not write a map there."""
    data, _ = box
    as_root(monkeypatch)
    seen = []
    monkeypatch.setattr(ep, 'hand_over', lambda paths, uid, gid: seen.append((data / 'brouter' / 'segments4').is_dir()) or True)
    ep.main(['true'])
    assert seen == [True]


def test_only_what_isnt_the_users_changes_hands(tmp_path, owners, chowns):
    data = tmp_path / 'data'
    (data / 'sub').mkdir(parents=True)
    for name in ('bike.db', 'mine.txt', 'group.txt', 'sub/photo.jpg', 'sub/theirs.jpg'):
        (data / name).write_text('x', encoding='utf-8')
    owners[str(data)] = (0, 0)
    owners[str(data / 'bike.db')] = (0, 0)
    owners[str(data / 'group.txt')] = (1000, 0)        # the group counts too (find's ! -group)
    owners[str(data / 'sub')] = (0, 0)
    owners[str(data / 'sub' / 'theirs.jpg')] = (1001, 1001)

    assert ep.hand_over([str(data)], 1000, 1000)
    assert sorted(c[0] for c in chowns) == sorted(str(p) for p in (
        data, data / 'bike.db', data / 'group.txt', data / 'sub', data / 'sub' / 'theirs.jpg'))
    assert all(c[1:] == (1000, 1000, False) for c in chowns)


def test_nothing_changes_hands_when_it_all_belongs_to_the_user(tmp_path, owners, chowns):
    (tmp_path / 'data' / 'logs').mkdir(parents=True)
    (tmp_path / 'data' / 'logs' / 'headwind.log').write_text('x', encoding='utf-8')
    assert ep.hand_over([str(tmp_path / 'data')], 1000, 1000)
    assert chowns == []


def test_symlinks_are_handed_over_themselves_not_followed(tmp_path, owners, chowns):
    data, outside = tmp_path / 'data', tmp_path / 'outside'
    data.mkdir()
    outside.mkdir()
    (outside / 'secret').write_text('x', encoding='utf-8')
    (data / 'to-folder').symlink_to(outside, target_is_directory=True)
    (data / 'to-file').symlink_to(outside / 'secret')
    for path in (outside, outside / 'secret', data / 'to-folder', data / 'to-file'):
        owners[str(path)] = (0, 0)

    assert ep.hand_over([str(data)], 1000, 1000)
    assert sorted(chowns) == sorted([(str(data / 'to-folder'), 1000, 1000, False), (str(data / 'to-file'), 1000, 1000, False)])


def test_a_failed_chown_is_reported_and_the_rest_still_handed_over(tmp_path, owners, monkeypatch):
    data = tmp_path / 'data'
    data.mkdir()
    for name in ('bad', 'good'):
        (data / name).write_text('x', encoding='utf-8')
        owners[str(data / name)] = (0, 0)
    tried = []

    def chown(path, uid, gid, *, follow_symlinks=True):
        tried.append(os.fspath(path))
        if path.endswith(os.sep + 'bad'):
            raise PermissionError(1, 'Operation not permitted')
    monkeypatch.setattr(ep.os, 'chown', chown)
    assert not ep.hand_over([str(data)], 1000, 1000)
    assert sorted(tried) == [str(data / 'bad'), str(data / 'good')]


def test_a_missing_folder_counts_as_a_failure(tmp_path, chowns):
    assert not ep.hand_over([str(tmp_path / 'nowhere')], 1000, 1000)


def test_as_root_it_hands_over_then_drops_root_in_order(box, owners, chowns, process, monkeypatch):
    data, tokens = box
    owners[str(data)] = (0, 0)
    as_root(monkeypatch)
    ep.main(['gunicorn', 'app:create_app()'])
    assert (str(data), 1000, 1000, False) in chowns
    assert process == [('initgroups', 'headwind', 1000), ('setgid', 1000), ('setuid', 1000), ('no_new_privs',),
                       ('call', [sys.executable, '-m', 'database', 'migrate']),
                       ('exec', 'gunicorn', ['gunicorn', 'app:create_app()'])]
    assert os.environ['HOME'] == '/home/headwind'
    assert os.path.isdir(data / 'avatars') and os.path.isdir(tokens)


def test_when_it_cant_hand_over_it_says_so_and_stays_root(box, owners, process, monkeypatch, capsys):
    data, tokens = box
    owners[str(data)] = (0, 0)

    def read_only(path, uid, gid, *, follow_symlinks=True):
        raise OSError(30, 'Read-only file system')
    monkeypatch.setattr(ep.os, 'chown', read_only)
    as_root(monkeypatch)
    ep.main(['gunicorn', 'app:create_app()'])
    assert capsys.readouterr().err == (
        f"Headwind: couldn't give the headwind user (uid 1000) the files in {data} and {tokens}, so it runs as root.\n"
        "Headwind: make them writable, or run the container with --user, to stop running as root.\n")
    assert [step[0] for step in process] == ['call', 'exec']
    assert os.environ['HOME'] == '/root'


def test_not_root_changes_nothing(box, owners, chowns, process, monkeypatch, capsys):
    data, _ = box
    owners[str(data)] = (0, 0)
    as_root(monkeypatch, False)
    ep.main(['gunicorn', 'app:create_app()'])
    assert chowns == []
    assert [step[0] for step in process] == ['call', 'exec']
    assert capsys.readouterr().err == ''


@pytest.mark.parametrize('argv', [['python', '-c', 'print(1)'], ['flask', 'routes']])
def test_the_database_steps_run_only_before_gunicorn(box, process, monkeypatch, argv):
    as_root(monkeypatch, False)
    ep.main(argv)
    assert process == [('exec', argv[0], argv)]


def test_gunicorn_anywhere_in_the_command_counts(box, process, monkeypatch):
    as_root(monkeypatch, False)
    ep.main(['/opt/venv/bin/python', '-m', 'gunicorn', 'app:create_app()'])
    assert [step[0] for step in process] == ['call', 'exec']


def test_a_failed_database_step_stops_the_container(box, process, monkeypatch):
    """A database from a newer Headwind: `python -m database migrate` exits 1, having said why, and Gunicorn never starts."""
    monkeypatch.setattr(ep.subprocess, 'call', lambda cmd: process.append(('call', cmd)) or 1)
    as_root(monkeypatch, False)
    assert ep.main(['gunicorn', 'app:create_app()']) == 1
    assert [step[0] for step in process] == ['call']


def test_a_command_that_isnt_there_says_so(box, process, monkeypatch, capsys):
    def missing(file, args):
        raise FileNotFoundError(2, 'No such file or directory')
    monkeypatch.setattr(ep.os, 'execvp', missing)
    as_root(monkeypatch, False)
    assert ep.main(['nosuch']) == 127
    assert capsys.readouterr().err == "Headwind: couldn't run nosuch: No such file or directory\n"


def test_the_old_garmin_sign_in_is_copied_into_an_empty_folder(box, process, monkeypatch, capsys):
    data, tokens = box
    (data / 'garmin_tokens').mkdir()
    (data / 'garmin_tokens' / 'oauth1_token.json').write_text('{"a": 1}', encoding='utf-8')
    as_root(monkeypatch, False)
    ep.main(['python', '-c', 'print(1)'])
    assert (tokens / 'oauth1_token.json').read_text(encoding='utf-8') == '{"a": 1}'
    assert (data / 'garmin_tokens' / 'oauth1_token.json').exists()     # left alone
    assert capsys.readouterr().err == (f"Headwind: copied the Garmin sign-in from {data / 'garmin_tokens'} (the Windows app's layout) "
                                       f"to {tokens}.\n")


def test_a_garmin_sign_in_already_there_is_kept(box, process, monkeypatch, capsys):
    data, tokens = box
    (data / 'garmin_tokens').mkdir()
    (data / 'garmin_tokens' / 'oauth1_token.json').write_text('old', encoding='utf-8')
    tokens.mkdir()
    (tokens / 'oauth2_token.json').write_text('new', encoding='utf-8')
    as_root(monkeypatch, False)
    ep.main(['python', '-c', 'print(1)'])
    assert os.listdir(tokens) == ['oauth2_token.json']
    assert capsys.readouterr().err == ''


def test_no_old_garmin_folder_copies_nothing(box, process, monkeypatch):
    data, tokens = box
    (data / 'garmin_tokens').mkdir()        # there, but empty
    as_root(monkeypatch, False)
    ep.main(['python', '-c', 'print(1)'])
    assert os.listdir(tokens) == []


def test_the_demo_fills_an_empty_data_folder_only(tmp_path):
    spec = importlib.util.spec_from_file_location('demo_docker_entrypoint', os.path.join(ROOT, 'demo', 'docker_entrypoint.py'))
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    clean, data = tmp_path / 'demo', tmp_path / 'data'
    (clean / 'bikeimg').mkdir(parents=True)
    (clean / 'pristine.db').write_text('clean', encoding='utf-8')
    (clean / 'bikeimg' / '1.jpg').write_text('img', encoding='utf-8')
    (clean / 'rideimg').mkdir()
    (clean / 'rideimg' / 'act_1.jpg').write_text('photo', encoding='utf-8')
    data.mkdir()
    demo.fill(str(data), str(clean))
    assert (data / 'bike.db').read_text(encoding='utf-8') == 'clean'
    assert (data / 'bikeimg' / '1.jpg').read_text(encoding='utf-8') == 'img'
    assert (data / 'rideimg' / 'act_1.jpg').read_text(encoding='utf-8') == 'photo'
    assert (data / 'avatars').is_dir()
    (data / 'bike.db').write_text('visited', encoding='utf-8')
    demo.fill(str(data), str(clean))
    assert (data / 'bike.db').read_text(encoding='utf-8') == 'visited'
    assert demo.GUNICORN[0] == 'gunicorn' and '--workers' not in demo.GUNICORN
