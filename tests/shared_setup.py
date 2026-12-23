"""What keeps the suite light, brought in by conftest.py: the slow parts of making an app done once in each test process rather than once in
each test, and whole-suite runs taking turns on a machine where several are started at once (several worktrees, several people's sessions).

HEADWIND_TESTS_PLAIN=1 turns the first off (every test then migrates, compiles and hashes for itself, as a server's start does), and
HEADWIND_TESTS_NO_QUEUE=1 the second."""
import os
import sqlite3
import sys
import time

import pytest
from jinja2 import BytecodeCache

MANY_FILES = 20      # a run of more test files than this, or of a folder, waits its turn


class _InMemory(BytecodeCache):
    """Compiled templates, kept for the life of the process. Jinja checks each against its source, so an edited template is compiled again."""

    def __init__(self):
        self.kept = {}

    def load_bytecode(self, bucket):
        if bucket.key in self.kept:
            bucket.bytecode_from_string(self.kept[bucket.key])

    def dump_bytecode(self, bucket):
        self.kept[bucket.key] = bucket.bytecode_to_string()


_templates = _InMemory()
_stepped = {}        # {'db': a database in memory that has had every step of database.STEPS and nothing else}


def _steps_once(database):
    """database._migrate, with a new database given a copy of one that has had the steps rather than taking all of them again. _every_start
    still runs on it. A database with anything in it, or a test's own STEPS, goes through the real thing."""
    real, steps, latest = database._migrate, database.STEPS, database.LATEST

    def migrate(db):
        empty = not database.schema_version(db) and not db.execute('SELECT 1 FROM sqlite_master').fetchone()
        if empty and database.STEPS is steps and database.LATEST == latest:
            if 'db' not in _stepped:
                made = sqlite3.connect(':memory:', check_same_thread=False)
                made.row_factory = db.row_factory
                every_start, database._every_start = database._every_start, lambda db: None
                try:
                    real(made)
                finally:
                    database._every_start = every_start
                made.commit()
                _stepped['db'] = made
            _stepped['db'].backup(db)
        real(db)
    return migrate


@pytest.fixture(autouse=True)
def _made_once(monkeypatch):
    if os.environ.get('HEADWIND_TESTS_PLAIN'):
        return
    import flask
    import werkzeug.security

    import database       # here, not at the top: a test module may set the environment before config is first read
    monkeypatch.setattr(flask.Flask, 'jinja_options', {'bytecode_cache': _templates})
    monkeypatch.setattr(database, '_migrate', _steps_once(database))
    # Password hashes of the same form, but quick to work out: slowness is their point on a server, and nothing a test checks
    monkeypatch.setattr(werkzeug.security.generate_password_hash, '__defaults__', ('scrypt:128:8:1', 16))


# ── One whole-suite run at a time ────────────────────────────────

_turn = []           # the lock file, open for as long as this process runs: the lock goes with the process, however it ends


def _whole_suite(config):
    if hasattr(config, 'workerinput') or os.environ.get('CI') or os.environ.get('HEADWIND_TESTS_NO_QUEUE'):
        return False
    if config.option.collectonly or config.option.keyword:
        return False
    paths = [a.split('::')[0] for a in config.args]
    return len(set(paths)) > MANY_FILES or any(os.path.isdir(p) for p in paths)


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Before xdist starts its workers: wait until no other whole-suite run is going on this machine."""
    if _turn or not _whole_suite(config):
        return
    try:
        import fcntl
    except ImportError:
        return                                                   # Windows
    f = open(f'/tmp/headwind-tests-{os.getuid()}.lock', 'a+', encoding='utf-8')
    _turn.append(f)
    since = time.monotonic()
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() - since < 1:
                f.seek(0)
                print(f'Waiting for another whole-suite run to finish ({f.read().strip()}). HEADWIND_TESTS_NO_QUEUE=1 skips the queue.',
                      file=sys.__stderr__, flush=True)
            time.sleep(1)
    f.truncate(0)
    f.write(f'pid {os.getpid()} in {os.getcwd()}, started {time.strftime("%H:%M")}')
    f.flush()
