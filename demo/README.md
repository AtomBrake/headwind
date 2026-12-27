# Headwind public demo

This is a Headwind that any person can try. Visitors press **Enter the demo** on the sign-in page (or sign in as `test` / `test`, for example from the phone app). They see the
activities, food diary, gear and health data of an athlete who is not real. They can look at all of this and try the safe functions (log a meal, add water, assign a bike).
The demo refuses each action that could change settings, connect to other servers or use files. The full database resets each night at 04:00 from a clean copy.
The dates move forward one week at a time, so the data always ends yesterday.

## What demo mode does (`HEADWIND_DEMO=1`, `services/demo.py`)
- **All functions are closed unless they are on a list.** A write is open only if it is in `ALLOWED_WRITES`, and a read only if it is in `SAFE_READS`. `DENIED_ENDPOINTS` names the endpoints
  that must stay closed: the logs and diagnostics of the server, backups, the update check, contacts, live-tracking links, proxies and the feeds of friends.
  `tests/test_demo_mode.py` fails if a page or API is not on one of the lists. Thus a person must examine what a new page shows before it opens in the demo.
- **There is no connection to the network around it.** In demo mode, the app refuses each outgoing connection to a private address (home network, link-local, CGNAT),
  and no setting can change this. It starts no background work that uses the network. Only the nightly reset runs.
- **Each visitor has a request limit** (`DEMO_RATE_PER_MIN`, default 300 each minute; a write counts as 4). The address of the visitor comes from the `CF-Connecting-IP` header of Cloudflare.
- **The reset migrates the clean copy** to the current version before it puts the copy in use. Thus a clean copy from an older Headwind still works.
  - The reset also makes the map summaries that the copy does not have. These are the lines that the heatmap and segments read (`services/tracks.py`). Thus the first visitor after a reset
    does not wait for them.
  - The build saves the summaries in `pristine.db`. If a new version makes them in a different way, the reset makes them again
    (some seconds of work for the worker). The first start of the demo does the same for its copy. The log shows how long each reset took.
- **`/demo/health`** (for the health check) and **`/demo/counter.gif`** (the visitor counter) are public.

## The data
The athlete, Alex, is not real. The data shows the last two years:

- road, gravel, mountain-bike and e-bike rides, runs, walks and hikes, and paddles on lakes
- indoor rides, pool swims and gym sessions.

The activities are in four national parks (the Peak District, the Lake District, Snowdonia and the Yorkshire Dales), with some
weeks in each park at a time. A friend, Sam, rides and runs with Alex on some days. The data also has:

- four bikes with parts and a service log, shoes and a board
- a food diary, water, weigh-ins, steps, sleep and recovery
- goals, two challenges and a segment race
- a trail challenge. This is a walking route through the walking start points of the area where Alex walks most. The routing engine made it, it has no dates, and the parts that Alex already walked are complete.
- planned routes and the notes of the AI coach
- photos on some activities, pinned on the map at the place that they show.

**The demo contains no real track.** A routing engine ([BRouter](https://github.com/abrensch/brouter), on OpenStreetMap) draws each route between
public places in `demo_areas.py` (stations, visitor centres, village car parks, summits). Lake routes go across the outline of the lake from OpenStreetMap.
Only patterns without coordinates come from a real database (`extract_patterns.py`): how frequently and when each sport occurs, how far, and how speed,
heart rate, cadence and power change with the gradient. The build then saves each activity as an upload does. Thus Headwind itself calculates its weather
(from the Open-Meteo archive, for its place and day), best efforts, segment efforts and records. The segments are on the largest climbs of the
favourite routes.

The photos are real, but they are not from a real activity. They are from Wikimedia Commons and have the CC0 licence, thus any person can use them without a credit.
`demo_photos.py` lists them with their photographers. The build puts each photo on the latest activity that passes the place in daylight and in the correct season.
It does not use a photo if its licence or its file on Commons changed. If you add a photo, examine it first: it must be CC0, and it must not show a person that others can recognise.

| File | What it does |
|---|---|
| `extract_patterns.py` | Reads the real database (read-only) and writes `patterns.json`. This has only numbers, and the script checks them before it saves them. |
| `generate_demo_db.py` | Reads `patterns.json` and writes `out/pristine.db`, `out/bikeimg/` and `out/rideimg/`, with `demo_areas.py`, `build_fiction.py` and `demo_photos.py`. |
| `audit_demo_db.py` | Fails if a name, id, setting, token or place of the real database is in the demo. It prints how far away a place is, and never where. |
| `publish_demo.py` | Does the three steps above, then copies the result to the machine of the demo and resets it. |
| `brouter.sh` | Runs the routing engine in Docker on 127.0.0.1, only during the build. |

The audit makes sure that each generated point is a minimum of 3 km from the places where real activities frequently start or finish, and from the privacy zones. If a start point
is too near, remove it from `demo_areas.py`. If you use a public place yourself (a trail centre), you can permit it with `--allow-near <its name>` (in
`DEMO_AUDIT_ALLOW_NEAR`, below).

Never commit `out/`. The routes, lake outlines, photos and the build stay in `~/headwind-demo-build` (`DEMO_BUILD_DIR`), outside the repo. Thus a
second build does not ask the routing engine, OpenStreetMap or Wikimedia Commons for the same data again.

## Build it and publish it
Do this on the machine with the real data, and never on the machine of the demo. That machine gets only the output that passed the audit.

1. Run `demo/brouter.sh start`. The first time, it downloads BRouter and the one map tile that contains all four areas (approximately 150 MB).
2. Write `demo/publish.env`. Git ignores this file, because it names your machines:

       HEADWIND_SOURCE_DB=/path/to/your/bike.db
       DEMO_PUSH_HOST=<ssh destination: the demo's machine, or a Proxmox host>
       # DEMO_PUSH_VIA=pct and DEMO_PUSH_CT=<container id>, to go through the Proxmox host with pct push
       # DEMO_PUSH_DIR=/opt/headwind-demo/out
       # DEMO_AUDIT_ALLOW_NEAR=<a start's name in demo_areas.py>

3. Run `python3 demo/publish_demo.py` with the Python of the venv, because it uses the code of Headwind. It extracts the patterns, generates the data, runs the audit, and then copies the result and
   `reset.flag`. `--no-push` stops before the copy, so that you can examine `~/headwind-demo-build/out` first. `--push-only` then copies it.
4. Run `demo/brouter.sh stop`.

A build takes some minutes. The script copies `pristine.db` as one file (no WAL, because the demo opens it read-only), and the demo replaces the full file in one step.

The screenshots and banners of the README also come from a build: `python3 scripts/screenshots.py --build <a build folder that passed its audit>
--python <the venv's Python>`. The Python that runs it must have Playwright. The script serves a copy without demo mode and its banner, and
writes `docs/screenshots/` and `docs/promo/`. For the picture of the route planner, do step 4 after the pictures and not before, because it needs BRouter. The pictures of Training, the Workout
builder and Zwift use more generated data (`scripts/screenshot_data.py`), which the public demo does not have. [Before every release](../docs/RELEASING.md#before-every-release) has the full procedure.

## Run it (a machine on a home network, through a Cloudflare tunnel)
1. In Cloudflare Zero Trust (Networks, Tunnels), create a tunnel. Give it a public hostname with the service `http://headwind-demo:5001`.
2. Write `demo/.env` (git ignores it), and run `chmod 600` on it:

       DEMO_SECRET_KEY=<python3 -c "import secrets; print(secrets.token_hex(32))">
       TUNNEL_TOKEN=<the tunnel's token>
       DEMO_APP_URL=https://<the public hostname>
       # DEMO_IMAGE=ghcr.io/atombrake/headwind:<version>   (default :beta)

3. Put the clean copy in `demo/out/` (see **Build it and publish it** above). Then run `docker compose -f demo/docker-compose.demo.yml --env-file demo/.env up -d`.

The demo container is on a Docker network without a connection to the outside (`internal: true`). It cannot connect to the internet or to the home network, and only
`cloudflared` can connect to it. The host publishes no port. The food search uses the foods that are already in the database of the demo. To test the
isolation from inside, run `docker exec headwind-demo python -c "import urllib.request; urllib.request.urlopen('http://<your router>', timeout=3)"`. This command must fail.

## Check it before it goes online
You do not need a tunnel for this. Put a substitute for `cloudflared` in an override file (for example `stub.yml`), and use a temporary `TUNNEL_TOKEN`:

    services:
      cloudflared:
        image: alpine:3
        entrypoint: ["sh", "-c", "sleep infinity"]
        command: []

Run `docker compose -f demo/docker-compose.demo.yml -f stub.yml --env-file <your env file> up -d`. Then do these checks:
- `docker logs headwind-demo` must show the database steps and the start of Gunicorn. `docker ps` must show the container as healthy, without a port on the host.
- The substitute is on the network of the demo and on a normal network. From it, the demo must answer: `docker exec headwind-demo-tunnel wget -qO- http://headwind-demo:5001/demo/health`.
  The same container must be able to connect to the internet, which shows that its second network works.
- From the demo container, all connections must fail: to a public address (`1.1.1.1:443`), to your router, to the address of your computer on the home
  network, and to `host.docker.internal`. A DNS lookup must also fail.

`docker compose ... down -v` removes all of it.

## Update
- **New Headwind version:** `docker compose -f demo/docker-compose.demo.yml --env-file demo/.env pull && ... up -d`. The demo migrates the database at the start.
- **New data:** `python3 demo/publish_demo.py` (see above). Update the image first: a Headwind from before the photos does not copy `out/rideimg/`, and the photos
  do not show. To do it by hand, replace `out/pristine.db`, `out/bikeimg/` and `out/rideimg/` together, then `touch` `reset.flag` in the data volume (the
  worker resets in 30 s). As an alternative, remove the `demo-data` volume and start again. The visitor counter is in that volume, so this starts
  the count again.
- **A change to the compose file:** run `up -d` immediately. An updater such as Watchtower recreates a container with the settings of the current
  container, and not of the file. Thus, if you change an entrypoint only in the file, you lose the change at the next update.

## Is it up?
An external service monitors the demo of this repo. It is an UptimeRobot keyword monitor on the `/login` page. It looks for `Enter the demo`, and sends an
alert when the page or the button is missing. UptimeRobot can go through the bot protection of Cloudflare. Requests from GitHub Actions
(cloud addresses) get a 403 before they get to the tunnel. Monitor the login page, and not `/demo/health`, because `/demo/health` answers when only Gunicorn works.
