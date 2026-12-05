"""Gunicorn reads this from the directory it starts in (/app in the Docker image) as well as its command line (Dockerfile).

Gunicorn's master starts the background worker (services/worker.py) once it's ready, as a process of its own beside the ones serving pages,
and stops it when Gunicorn stops. `--keep` has the worker's process start it again if it stops: the master itself runs no thread, since it
forks the web workers.

WEB_WORKERS and LOG_LEVEL are read here, so the image's CMD needs no shell to fill them in. Compose passes them blank when they aren't set
(`${WEB_WORKERS:-}`), and blank means the default. The command line wins over this file: the Dockerfile's CMD gives the bind address, threads
and timeout. A local `gunicorn` run gets 2 workers from here unless it passes --workers (`python app.py` doesn't read this file). 0.0.0.0 stays
on the CMD, not here, so a local run doesn't listen on the network."""
import os
import subprocess
import sys

# Processes serving pages, each with the CMD's threads: about 120 MB each, so 1 suits a small machine. Gunicorn checks it's a whole number.
workers = os.environ.get('WEB_WORKERS', '').strip() or 2
# Gunicorn's own level (services/logs.py sets the app's from the same variable). Gunicorn lowercases it, so DEBUG works.
loglevel = os.environ.get('LOG_LEVEL', '').strip() or 'info'

_worker = {}


def when_ready(server):
    _worker['proc'] = subprocess.Popen([sys.executable, '-m', 'services.worker', '--keep'])


def on_exit(server):
    proc = _worker.get('proc')
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()
