#!/bin/sh
# Starts a built Headwind image the way a user would, on an empty data folder, and checks it works before it's pushed
# (.github/workflows/docker.yml). Run it locally too:  docker build -t headwind:smoke . && sh scripts/docker_smoke.sh headwind:smoke
#
# It checks that the container becomes healthy (the entrypoint, the database steps before Gunicorn, the HEALTHCHECK), that the
# data folder ends up belonging to uid 1000 (the entrypoint hands over a folder made by someone else, then drops root), that the image
# has no shell or package manager, and that signing in, the setup wizard and the dashboard work. It uses no tool from the image but
# Python, the only one it has.
set -eu

image=${1:?usage: docker_smoke.sh IMAGE}
name=headwind-smoke-$$
port=${SMOKE_PORT:-5099}
user=smoke
pass=smoke-pass-123
work=$(mktemp -d)
jar=$work/cookies
mkdir "$work/data"     # made by whoever runs this (uid 1001 on GitHub's runners), not uid 1000

cleanup() {
    status=$?
    if [ "$status" != 0 ]; then
        echo "--- docker logs $name ---"
        docker logs "$name" 2>&1 | tail -80 || true
    fi
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run --rm -v "$work/data:/data" --entrypoint python "$image" -c \
        'import os, shutil; [shutil.rmtree(e.path) if e.is_dir(follow_symlinks=False) else os.remove(e.path) for e in os.scandir("/data")]' \
        >/dev/null 2>&1 || true
    rm -rf "$work" 2>/dev/null || true
    exit "$status"
}
trap cleanup EXIT

fail() { echo "FAIL: $*"; exit 1; }

docker run -d --name "$name" -p "127.0.0.1:$port:5001" -v "$work/data:/data" \
    -e APP_USERNAME="$user" -e APP_PASSWORD="$pass" -e TZ=Europe/London "$image" >/dev/null

# The HEALTHCHECK runs every 30 s: healthy within about a minute on an empty database
i=0
while :; do
    state=$(docker inspect -f '{{.State.Status}} {{.State.Health.Status}}' "$name")
    case "$state" in
        "running healthy") break ;;
        running*) ;;
        *) fail "the container stopped ($state)" ;;
    esac
    i=$((i + 1))
    [ "$i" -le 60 ] || fail "not healthy after 3 minutes ($state)"
    sleep 3
done
echo "ok: healthy"

if [ "$(uname)" = Linux ]; then     # Docker Desktop on a Mac shows a bind-mounted folder's files as root's, whoever wrote them
    owner=$(docker exec "$name" python -c 'import os; print(os.stat("/data/bike.db").st_uid)')
    [ "$owner" = 1000 ] || fail "/data/bike.db belongs to uid $owner, not 1000"
fi
# The entrypoint execs Gunicorn's master as PID 1; its workers inherit its uid
web_uid=$(docker exec "$name" python -c 'import os; print(os.stat("/proc/1").st_uid)')
[ "$web_uid" = 1000 ] || fail "Gunicorn runs as uid $web_uid, not 1000"
echo "ok: the data and Gunicorn belong to uid 1000"

# The libraries Python and the app's packages load at run time, which an image could leave out without the build noticing
docker exec "$name" python -c 'import sqlite3, ssl, lzma, bz2, uuid, ctypes, zoneinfo, PIL.Image, cryptography.fernet, curl_cffi, tzfpy' \
    || fail "a native module doesn't import"
echo "ok: the native modules import"

# No shell and no package manager in the image: there's nothing for `docker exec ... sh` to start
if docker exec "$name" sh -c true >/dev/null 2>&1; then fail "docker exec sh works: the image has a shell"; fi
docker exec "$name" python -c 'import os, shutil, sys; sys.exit(any([shutil.which("sh"), os.path.exists("/bin/sh"), shutil.which("apt-get"), shutil.which("dpkg")]))' \
    || fail "the image has sh, apt-get or dpkg"
echo "ok: no shell or package manager"

base=http://127.0.0.1:$port
code() { curl -s -o /dev/null -w '%{http_code}' -b "$jar" -c "$jar" "$@"; }

[ "$(code "$base/login")" = 200 ] || fail "/login"
[ "$(code "$base/static/css/style.css")" = 200 ] || fail "/static/css/style.css"
[ "$(code -X POST -d "username=$user" -d "password=$pass" "$base/login")" = 302 ] || fail "signing in"
# A new install sends every page to the setup wizard until there's a rider: make one (step 1), pick units (step 2)
code -X POST --data-urlencode 'riders[]=Smoke Rider' "$base/setup?step=1" >/dev/null
code -X POST -d units=metric "$base/setup?step=2" >/dev/null
for page in /dashboard /activities /settings/; do
    got=$(code "$base$page")
    [ "$got" = 200 ] || fail "$page answered $got"
done
curl -s -b "$jar" "$base/dashboard" | grep -q 'Smoke Rider' || fail "the dashboard doesn't show the rider"
echo "ok: signed in, set up, and the dashboard, activities and settings load"
