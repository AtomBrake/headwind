"""Run a heavy command when no other is running on this machine, and leave nothing of it in memory afterwards.

    python3 scripts/one_at_a_time.py xcodebuild test -project ios/Headwind.xcodeproj -scheme Headwind -destination '...'
    python3 scripts/one_at_a_time.py sh -c 'cd android && ./gradlew :app:testDebugUnitTest'

For app builds and simulator tests: each takes gigabytes, and two or three at once have a 16 GB Mac swapping until tests time out. They
take turns with each other and with whole-suite pytest runs (tests/shared_setup.py), from every worktree, in the order they were started.
Exits with the command's status.

- A simulator the command names, and that wasn't running before, is shut down at the end. --keep-simulator leaves it. One that was already
  running is left, so to have it shut down too, boot it inside the command: sh -c 'xcrun simctl boot "..." && ... && xcodebuild ...'
- Gradle runs without the daemons it otherwise leaves behind, with Kotlin compiled in its own process.
- HEADWIND_TESTS_NO_QUEUE=1 doesn't wait. The command gets it too, so that a pytest run inside it doesn't wait for this script.
"""
import json
import os
import re
import signal
import subprocess
import sys
import time

LOCK = f'/tmp/headwind-tests-{os.getuid()}.lock' if hasattr(os, 'getuid') else None
NO_QUEUE = 'HEADWIND_TESTS_NO_QUEUE'
GRADLE = '-Dorg.gradle.daemon=false -Dorg.gradle.project.kotlin.compiler.execution.strategy=in-process'


def _door(fcntl):
    """The queue's folder and a lock on it, held for a moment to join or to look at the queue."""
    folder = LOCK + '.queue'
    os.makedirs(folder, exist_ok=True)
    door = open(os.path.join(folder, 'door'), 'a', encoding='utf-8')
    fcntl.flock(door, fcntl.LOCK_EX)
    return folder, door


def _join(fcntl, what):
    """Join the back of the queue. Returns the ticket: a numbered file, locked for as long as this process is waiting."""
    folder, door = _door(fcntl)
    with door:
        last = max((int(n) for n in os.listdir(folder) if n.isdigit()), default=0)
        ticket = open(os.path.join(folder, f'{last + 1:08d}'), 'w', encoding='utf-8')
        fcntl.flock(ticket, fcntl.LOCK_EX)
        ticket.write(f'{what}, pid {os.getpid()} in {os.getcwd()}, waiting since {time.strftime("%H:%M")}')
        ticket.flush()
    return ticket


def _ahead(fcntl, ticket):
    """How many are waiting in front of this ticket. One that nobody holds is from a process that was killed: it's thrown away."""
    folder, door = _door(fcntl)
    waiting = 0
    with door:
        for name in os.listdir(folder):
            if not name.isdigit() or int(name) >= int(os.path.basename(ticket.name)):
                continue
            path = os.path.join(folder, name)
            try:
                with open(path, encoding='utf-8') as other:
                    fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    os.unlink(path)
            except BlockingIOError:
                waiting += 1
            except FileNotFoundError:           # it has just had its turn
                pass
    return waiting


def take_turn(what):
    """Wait until nothing else has the machine's turn and nobody who asked earlier is waiting, and take it. Returns the lock file: the turn
    lasts while it is open, so it goes with the process, however that ends. None on Windows, where nothing waits."""
    try:
        import fcntl
    except ImportError:
        return None
    f = open(LOCK, 'a+', encoding='utf-8')
    ticket, told = _join(fcntl, what), False
    try:
        while True:
            ahead = _ahead(fcntl, ticket)
            if not ahead:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    pass
            if not told:
                f.seek(0)
                print(f'Waiting for another heavy run to finish ({f.read().strip()}), with {ahead} waiting in front. '
                      f'{NO_QUEUE}=1 skips the queue.', file=sys.__stderr__, flush=True)
                told = True
            time.sleep(1)
        f.truncate(0)
        f.write(f'{what}, pid {os.getpid()} in {os.getcwd()}, started {time.strftime("%H:%M")}')
        f.flush()
    except BaseException:
        f.close()
        raise
    finally:
        os.unlink(ticket.name)
        ticket.close()
    return f


def booted():
    """{udid: name} of the simulators running now."""
    try:
        out = subprocess.run(['xcrun', 'simctl', 'list', 'devices', 'booted', '-j'], capture_output=True, encoding='utf-8', timeout=120)
        return {d['udid']: d['name'] for runtime in json.loads(out.stdout)['devices'].values() for d in runtime}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as e:
        print(f'Could not list the simulators: {e}', file=sys.stderr)
        return None


def named(devices, command):
    """The udids of those devices that the command names, by udid or by whole name ("iPhone 17" isn't named by "iPhone 17 Pro")."""
    text, found = '\n'.join(command), []
    for udid, name in sorted(devices.items(), key=lambda d: -len(d[1])):
        text, n = re.subn(rf'(?<![\w-])(?:{re.escape(udid)}|{re.escape(name)})(?![\w-])', '\0', text)
        if n:
            found.append(udid)
    return found


def run(command, keep_simulator=False):
    child, stopped = None, None

    def stop(signum, _frame):
        nonlocal stopped
        stopped = signum
        if child is None:
            sys.exit(128 + signum)
        try:
            os.killpg(child.pid, signum)
        except ProcessLookupError:
            pass

    before = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    turn = None if os.environ.get(NO_QUEUE) else take_turn(os.path.basename(command[0]))
    try:
        simulators = not keep_simulator and sys.platform == 'darwin' and re.search(r'xcodebuild|simctl', ' '.join(command))
        running = booted() if simulators else None
        env = {**os.environ, NO_QUEUE: '1', 'GRADLE_OPTS': f'{os.environ.get("GRADLE_OPTS", "")} {GRADLE}'.strip()}
        try:
            child = subprocess.Popen(command, env=env, start_new_session=True)      # its own group, so that stop() reaches all of it
        except OSError as e:
            print(f'{command[0]}: {e.strerror}', file=sys.stderr)
            return 127
        if stopped:                                                                 # while it was being started
            os.killpg(child.pid, stopped)
        status = child.wait()
        if running is not None:
            new = {u: n for u, n in (booted() or {}).items() if u not in running}
            for udid in named(new, command):
                print(f'Shutting down the simulator {new[udid]}', file=sys.stderr)
                subprocess.run(['xcrun', 'simctl', 'shutdown', udid], timeout=120)
            for udid in named(running, command):
                print(f'The simulator {running[udid]} was already running: left as it was', file=sys.stderr)
        return status if status >= 0 else 128 - status
    finally:
        if turn:
            turn.close()
        for s, handler in before.items():
            signal.signal(s, handler)


def main(args):
    keep = args[:1] == ['--keep-simulator']
    command = args[1:] if keep else args
    if command[:1] == ['--']:
        command = command[1:]
    if not command or command[0].startswith('-'):
        print(__doc__)
        return 0 if command[:1] in (['-h'], ['--help']) else 2
    return run(command, keep)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
