FROM python:3.14-slim AS build

# gcc only for a dependency with no wheel for this platform; it stays in this stage, out of the image
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# The exact versions and hashes in requirements.lock (pip-compile from requirements.txt: docs/DEVELOPMENT.md says how to refresh it)
COPY requirements.lock .
# pip goes once they're in: the app never runs it, and the libraries it vendors (an older urllib3, msgpack, setuptools'
# pkg_resources) are what image scanners flag
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir --require-hashes -r requirements.lock \
    && /opt/venv/bin/python -m pip uninstall -y pip

# The image's Python is this stage's /usr/local: the official build, the same as python:3.14-slim runs, less what the app never
# uses (pip, as above; ensurepip, IDLE, Tk, pydoc, the headers, and the curses, dbm and readline modules, whose libraries the image
# doesn't have). python3.14 finds libpython in /usr/local/lib by itself (its RUNPATH is $ORIGIN/../lib), so nothing sets LD_LIBRARY_PATH.
RUN cd /usr/local && rm -rf include lib/pkgconfig bin/python*-config bin/pip* bin/idle* bin/pydoc* \
    && cd lib/python3.14 && rm -rf ensurepip idlelib tkinter turtledemo turtle.py site-packages/pip* \
        lib-dynload/_curses* lib-dynload/_dbm* lib-dynload/_gdbm* lib-dynload/readline* lib-dynload/_tkinter*


# What the image needs that its base lacks, made where there's a shell, in /rootfs to be copied over the base:
# - the five libraries Python links that distroless doesn't ship (it has libc, libssl, zlib, zstd and libstdc++). This list is ours to
#   keep: `ldd` on python3.14, lib-dynload/*.so and the venv's .so files, less what distroless has. A library left out fails the build
#   at the import check below, not a user's container. Each comes with its dpkg record in /var/lib/dpkg/status.d/, as distroless
#   records its own packages, so image scanners still see it and its version.
# - the headwind user (uid and gid 1000, so on a Linux host a bind-mounted ./data belongs to the usual first user), in distroless's own
#   passwd and group: docker_entrypoint.py drops root to it, and its initgroups reads /etc/group.
# The libraries are upgraded to Debian's latest security fixes here, since python:3.14-slim is rebuilt only every week or few. The ADD
# makes this stage run again whenever Debian security publishes (BuildKit checksums a downloaded file), and only then.
FROM python:3.14-slim AS rootfs
ADD https://deb.debian.org/debian-security/dists/trixie-security/InRelease /tmp/security-InRelease
COPY --from=gcr.io/distroless/cc-debian13 /etc/passwd /etc/group /rootfs/etc/
RUN apt-get update \
    && apt-get install -y --only-upgrade --no-install-recommends libsqlite3-0 libffi8 liblzma5 libbz2-1.0 libuuid1 \
    && rm -rf /var/lib/apt/lists/* \
    && A=$(python -c "import sysconfig; print(sysconfig.get_config_var('MULTIARCH'))") \
    && mkdir -p /rootfs/usr/lib/$A /rootfs/var/lib/dpkg/status.d \
    && for p in libsqlite3-0 libffi8 liblzma5 libbz2-1.0 libuuid1; do \
         dpkg -s $p | grep -v '^Status:' > /rootfs/var/lib/dpkg/status.d/$p \
         && cp /var/lib/dpkg/info/$p:*.md5sums /rootfs/var/lib/dpkg/status.d/$p.md5sums || exit 1; \
       done \
    && cp -L /usr/lib/$A/libsqlite3.so.0 /usr/lib/$A/libffi.so.8 /usr/lib/$A/liblzma.so.5 /usr/lib/$A/libbz2.so.1.0 \
        /usr/lib/$A/libuuid.so.1 /rootfs/usr/lib/$A/ \
    && echo 'headwind:x:1000:1000::/home/headwind:/sbin/nologin' >> /rootfs/etc/passwd \
    && echo 'headwind:x:1000:' >> /rootfs/etc/group


# Distroless: Debian 13's libc, OpenSSL, CA certificates and time zones, and no shell, package manager or other tools, so there's less
# for a scanner to flag and nothing for an intruder to use. Not :nonroot, because the entrypoint starts as root to hand files over.
# Google rebuilds it within days of a Debian security fix, and CI pulls it new for each build (docker.yml, pull: true). Its Debian
# release (cc-debian13) has to be python:3.14-slim's (trixie, and trixie-security above), whose Python and libraries it's given.
# With no shell, every RUN here is exec form, in Python (an ARG reaches the command as an environment variable).
FROM gcr.io/distroless/cc-debian13

COPY --from=build /usr/local /usr/local
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

# The libraries Python and the app's packages load, checked here so a missing one fails the build
RUN ["python", "-c", "import sqlite3, ssl, lzma, bz2, uuid, ctypes, zoneinfo, av, PIL.Image, cryptography.fernet, curl_cffi, tzfpy"]

WORKDIR /app
COPY . .

# What this image is, for Settings → This server and the update check (services/versions.build): a release (built from a v* tag) or the
# :dev image (from a push to the dev branch), the commit, and when. docker.yml passes the first two.
ARG BUILD_KIND=release
ARG BUILD_COMMIT=
RUN ["python", "-c", "import datetime, json, os\n\
time = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')\n\
stamp = {'kind': os.environ['BUILD_KIND'], 'commit': os.environ['BUILD_COMMIT'], 'time': time}\n\
open('/app/build.json', 'w', encoding='utf-8').write(json.dumps(stamp) + '\\n')"]

# Persistent data lives outside the image; rider avatars are symlinked into the /data volume so they survive upgrades.
# The code stays root's; the user gets the data folders, .env, which Settings writes a changed login to, and its home (HOME, which
# docker_entrypoint.py sets).
RUN ["python", "-c", "import os, shutil\n\
os.makedirs('/data/avatars', exist_ok=True)\n\
os.makedirs('/app/.garmin_tokens', exist_ok=True)\n\
os.makedirs('/home/headwind', mode=0o700, exist_ok=True)\n\
shutil.rmtree('/app/static/avatars', ignore_errors=True)\n\
os.symlink('/data/avatars', '/app/static/avatars')\n\
open('/app/.env', 'a', encoding='utf-8').close()\n\
for path in ('/data', '/data/avatars', '/app/.garmin_tokens', '/app/.env', '/home/headwind'): os.chown(path, 1000, 1000)"]

# EXPOSE only documents the port: Docker publishes it when the container is started with one (Compose's ports:, docker run -p,
# or Docker Desktop's Host port box). The address a bare `docker run` would have, until Settings has an outside address.
EXPOSE 5001

ENV DATABASE_URL=/data/bike.db
ENV APP_URL=http://localhost:5001

# /login needs no sign-in. The start period covers a first start on a new version, which migrates the database before it
# answers (minutes on a big one); a check that passes earlier ends it.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30m --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5001/login', timeout=8)"]

ENTRYPOINT ["python", "/app/docker_entrypoint.py"]

# The background work runs in a process of its own, which Gunicorn's master starts (gunicorn.conf.py, services/worker.py). WEB_WORKERS
# processes serve pages (2 by default; each takes about 120 MB), each with several request threads, so a page that reads a lot of
# activities doesn't hold up every other behind Python's one lock per process. What they share is in the database: nothing a page shows is
# kept in one process's memory. gunicorn.conf.py reads WEB_WORKERS, and LOG_LEVEL (default INFO; DEBUG when chasing a fault), which sets
# Gunicorn's level as well as the app's (services/logs.py). Headwind logs each request itself, with an id, so Gunicorn's access log stays off;
# the log files go to /data/logs.
# Timeout 300s covers large Strava export imports.
CMD ["gunicorn", "--threads", "8", "--bind", "0.0.0.0:5001", "--timeout", "300", "app:create_app()"]
