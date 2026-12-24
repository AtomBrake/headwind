"""scripts/one_at_a_time.py: heavy commands take turns, and clean up after themselves."""
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from scripts import one_at_a_time as turns

pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='no flock')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def lock(tmp_path, monkeypatch):
    monkeypatch.setattr(turns, 'LOCK', str(tmp_path / 'lock'))
    monkeypatch.delenv(turns.NO_QUEUE, raising=False)


def test_waits_for_the_turn(tmp_path):
    held, done = turns.take_turn('first'), tmp_path / 'done'
    seen = []

    def release():
        time.sleep(0.5)
        seen.append(done.exists())
        held.close()
    t = threading.Thread(target=release)
    t.start()
    assert turns.main(['touch', str(done)]) == 0
    t.join()
    assert seen == [False] and done.exists()


def tickets():
    return sorted(n for n in os.listdir(turns.LOCK + '.queue') if n.isdigit())


def test_turns_go_in_the_order_they_were_asked_for(monkeypatch):
    held, order, threads = turns.take_turn('first'), [], []
    pause = time.sleep
    monkeypatch.setattr(turns.time, 'sleep', lambda s: pause(0.01 if threading.current_thread().name == 'late' else 0.2))

    def wait(n):
        turn = turns.take_turn(n)
        order.append(n)
        turn.close()
    for n in range(4):                      # the last to ask looks far more often than those in front of it
        threads.append(threading.Thread(target=wait, args=(n,), name='late' if n == 3 else 'early'))
        threads[-1].start()
        while len(tickets()) <= n:
            pause(0.01)
    held.close()
    for t in threads:
        t.join(20)
    assert order == [0, 1, 2, 3] and tickets() == []


def test_a_waiter_that_was_killed_holds_nobody_up():
    held = turns.take_turn('first')
    code = f'from scripts import one_at_a_time as t; t.LOCK = {turns.LOCK!r}; t.take_turn("killed")'
    p = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT, stderr=subprocess.PIPE)
    assert b'Waiting' in p.stderr.readline() and len(tickets()) == 1
    p.kill()
    p.wait(20)
    p.stderr.close()
    held.close()
    assert len(tickets()) == 1              # it couldn't clear up after itself
    turns.take_turn('next').close()
    assert tickets() == []


def test_branches_go_in_the_merge_order_then_the_rest(capsys):
    held, order, threads = turns.take_turn('first'), [], []

    def wait(branch):
        turn = turns.take_turn(branch, branch)
        order.append(branch)
        turn.close()
    for n, branch in enumerate(['other', 'second', 'another', 'first', 'second']):
        threads.append(threading.Thread(target=wait, args=(branch,)))
        threads[-1].start()
        while len(tickets()) <= n:
            time.sleep(0.01)
    assert turns.main(['--merge-order', 'first', 'second']) == 0        # changed while they wait
    shown = capsys.readouterr().out.splitlines()
    assert shown[0].startswith('Running: first') and shown[1] == 'Merge order: first, second'
    assert [line.split(',')[0] for line in shown[2:]] == ['1. first', '2. second', '3. second', '4. other', '5. another']
    held.close()
    for t in threads:
        t.join(30)
    assert order == ['first', 'second', 'second', 'other', 'another']
    assert turns.main(['--merge-order']) == 0 and 'Merge order: none' in capsys.readouterr().out


def test_the_branch_a_run_is_for(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(turns, 'take_turn', lambda what, branch=None: asked.append(branch))
    monkeypatch.chdir(tmp_path)
    turns.main(['true', '/x/.claude/worktrees/named-one/android'])
    turns.main(['--for', 'said', '--keep-simulator', 'true', '/x/.claude/worktrees/named-one'])
    inside = tmp_path / '.claude' / 'worktrees' / 'started-in' / 'ios'
    inside.mkdir(parents=True)
    monkeypatch.chdir(inside)
    turns.main(['true'])
    monkeypatch.chdir(tmp_path)
    turns.main(['true'])
    assert asked == ['named-one', 'said', 'started-in', '']


def test_no_queue_does_not_wait(monkeypatch):
    held = turns.take_turn('first')
    monkeypatch.setenv(turns.NO_QUEUE, '1')
    assert turns.main(['true']) == 0
    held.close()


def test_turn_is_given_back_and_status_passed_on():
    assert turns.main(['sh', '-c', 'exit 7']) == 7
    assert turns.main(['no-such-command-here']) == 127
    assert turns.main(['sh', '-c', 'kill -TERM $$']) == 143
    turns.take_turn('next').close()


def test_command_environment():
    assert turns.main(['sh', '-c', 'test "$HEADWIND_TESTS_NO_QUEUE" = 1 && case "$GRADLE_OPTS" in *daemon=false*) ;; *) exit 1;; esac']) == 0


def test_stopping_it_stops_the_command(tmp_path):
    code = f'import sys; from scripts import one_at_a_time as t; t.LOCK = {turns.LOCK!r}; sys.exit(t.main(sys.argv[1:]))'
    pid = tmp_path / 'pid'
    p = subprocess.Popen([sys.executable, '-c', code, 'sh', '-c', f'sleep 60 & echo $! > {pid}.new; mv {pid}.new {pid}; wait; sleep 5'], cwd=ROOT)
    until = time.monotonic() + 20
    while not pid.exists() and time.monotonic() < until:
        time.sleep(0.05)
    p.send_signal(signal.SIGTERM)
    assert p.wait(20) == 143
    state = subprocess.run(['ps', '-o', 'state=', '-p', pid.read_text(encoding='utf-8').strip()], capture_output=True, encoding='utf-8').stdout
    assert not state.strip() or state.strip().startswith('Z')


@pytest.mark.parametrize('command, found', [
    (['xcodebuild', 'test', '-destination', 'platform=iOS Simulator,name=iPhone 17'], ['A']),
    (['xcodebuild', 'test', '-destination', 'platform=iOS Simulator,name=iPhone 17 Pro'], ['B']),
    (['sh', '-c', 'xcrun simctl boot checks-2 && xcodebuild test'], ['D']),
    (['xcodebuild', '-destination', 'id=C'], ['C']),
    (['xcodebuild', 'build'], []),
])
def test_simulators_the_command_names(command, found):
    assert turns.named({'A': 'iPhone 17', 'B': 'iPhone 17 Pro', 'C': 'checks', 'D': 'checks-2'}, command) == found


def test_only_the_simulator_it_started_is_shut_down(monkeypatch):
    lists = iter([{'A': 'already'}, {'A': 'already', 'B': 'mine', 'C': 'someone-elses'}])
    shut = []
    monkeypatch.setattr(turns.sys, 'platform', 'darwin')
    monkeypatch.setattr(turns, 'booted', lambda: next(lists))
    monkeypatch.setattr(turns.subprocess, 'run', lambda args, **kw: shut.append(args))
    assert turns.main(['sh', '-c', ': xcodebuild name=already name=mine']) == 0
    assert shut == [['xcrun', 'simctl', 'shutdown', 'B']]
