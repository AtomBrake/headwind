"""The demo container's entrypoint (docker-compose.demo.yml): on first start, fill /data from the read-only clean copy in /demo, then hand over to
the image's own entrypoint (docker_entrypoint.py), which gives /data to the headwind user, brings the database up to this version (python -m
database migrate) and drops root before Gunicorn starts. The nightly reset (services/demo.py) restores from the same clean files, so /data is
disposable. Python, as the image has no shell to run a script in."""
import os
import shutil
import sys

sys.path.insert(0, '/app')
import docker_entrypoint  # noqa: E402

# compose's entrypoint: clears the image's CMD, so the Gunicorn command is given here: the image's, apart from the shorter timeout.
# gunicorn.conf.py reads WEB_WORKERS and LOG_LEVEL.
GUNICORN = ['gunicorn', '--threads', '8', '--bind', '0.0.0.0:5001', '--timeout', '120', 'app:create_app()']


def fill(data='/data', clean='/demo'):
    os.makedirs(os.path.join(data, 'avatars'), exist_ok=True)
    if not os.path.isfile(os.path.join(data, 'bike.db')):
        shutil.copy(os.path.join(clean, 'pristine.db'), os.path.join(data, 'bike.db'))
        for d in ('bikeimg', 'rideimg'):                              # the bikes' pictures and the activities' photos
            if os.path.isdir(os.path.join(clean, d)):
                shutil.copytree(os.path.join(clean, d), os.path.join(data, d), copy_function=shutil.copy, dirs_exist_ok=True)


if __name__ == '__main__':
    fill()
    sys.exit(docker_entrypoint.main(GUNICORN))
