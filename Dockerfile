FROM python:3.14-slim AS build

# gcc only for a dependency with no wheel for this platform; it stays in this stage, out of the image
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# The exact versions and hashes in requirements.lock (pip-compile from requirements.txt: see the README to refresh it)
COPY requirements.lock .
# pip goes once they're in: the app never runs it, and the libraries it vendors (an older urllib3, msgpack, setuptools'
# pkg_resources) are what image scanners flag
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir --require-hashes -r requirements.lock \
    && /opt/venv/bin/python -m pip uninstall -y pip


FROM python:3.14-slim

WORKDIR /app

# Debian's security fixes that came out since the base image was built, and the base image's own pip out (see above).
# CI passes the run's id as APT_REFRESH, so its layer cache can't hand back an upgrade from an earlier release.
ARG APT_REFRESH
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip

# The app runs as this user (docker-entrypoint.sh drops root at start). uid 1000, so on a Linux host a bind-mounted
# ./data belongs to the usual first user.
RUN groupadd --gid 1000 headwind && useradd --uid 1000 --gid headwind --create-home --shell /usr/sbin/nologin headwind

COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

COPY . .

# What this image is, for Settings → This server and the update check (services/versions.build): a release (built from a v* tag) or the
# :dev image (from a push to the dev branch), the commit, and when. docker.yml passes the first two.
ARG BUILD_KIND=release
ARG BUILD_COMMIT=
RUN printf '{"kind": "%s", "commit": "%s", "time": "%s"}\n' "$BUILD_KIND" "$BUILD_COMMIT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > /app/build.json

# Persistent data lives outside the image; rider avatars are symlinked into the /data volume so they survive upgrades.
# The code stays root's; the user gets the data folders and .env, which Settings writes a changed login to.
RUN mkdir -p /data/avatars /app/.garmin_tokens && rm -rf /app/static/avatars && ln -s /data/avatars /app/static/avatars \
    && touch /app/.env && chown headwind:headwind /data /data/avatars /app/.garmin_tokens /app/.env \
    && chmod 755 /app/docker-entrypoint.sh

# EXPOSE only documents the port: Docker publishes it when the container is started with one (Compose's ports:, docker run -p,
# or Docker Desktop's Host port box). The address a bare `docker run` would have, until Settings has an outside address.
EXPOSE 5001

ENV DATABASE_URL=/data/bike.db
ENV APP_URL=http://localhost:5001

# /login needs no sign-in. The start period covers a first start on a new version, which migrates the database before it
# answers (minutes on a big one); a check that passes earlier ends it.
HEALTHCHECK --interval=30s --timeout=10s --start-period=10m --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5001/login', timeout=8)"]

ENTRYPOINT ["/app/docker-entrypoint.sh"]

# The background work runs in a process of its own, which Gunicorn's master starts (gunicorn.conf.py, services/worker.py). WEB_WORKERS
# processes serve pages (2 by default; each takes about 120 MB), each with several request threads, so a page that reads a lot of
# activities doesn't hold up every other behind Python's one lock per process. What they share is in the database: nothing a page shows is
# kept in one process's memory.
# Timeout 300s covers large Strava export imports.
# Logging (services/logs.py): LOG_LEVEL (default INFO; DEBUG when chasing a fault) sets Gunicorn's level too. Headwind logs each request itself,
# with an id, so Gunicorn's access log stays off; the log files go to /data/logs.
CMD ["sh", "-c", "exec gunicorn --workers \"${WEB_WORKERS:-2}\" --threads 8 --bind 0.0.0.0:5001 --timeout 300 --log-level \"${LOG_LEVEL:-info}\" 'app:create_app()'"]
