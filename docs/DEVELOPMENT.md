# Development

[← Headwind](../README.md)

The same on Windows, macOS and Linux, with [uv](https://docs.astral.sh/uv/). It reads `.python-version` (3.14, as in the Docker image and CI) and fetches that Python if the machine doesn't have it:

```bash
uv venv && uv pip install -r requirements-dev.txt   # once, and again after requirements*.txt change
uv run python -m pytest tests -q -n auto            # unit tests, spread across every core
```

Without uv: make a Python 3.14 virtual environment, `pip install -r requirements-dev.txt` in it, then `python -m pytest tests -q -n auto`. What to run when is below. Whole-suite runs on one machine take turns: a second one, from any worktree, says it is waiting and starts when the first is done (`HEADWIND_TESTS_NO_QUEUE=1` skips that). `-n 4` leaves the machine usable meanwhile. App builds and simulator tests join the same queue when started through `scripts/one_at_a_time.py` (below). `tests/shared_setup.py` does this, and makes the migrated database and the compiled templates once in each test process; `HEADWIND_TESTS_PLAIN=1` has every test make its own. CI runs the tests on Linux at every push, and again at each release tag before the image is built. Text opened without `encoding=` fails a test (`pytest.ini`), because running from source on Windows would otherwise read it as cp1252. Before an image is pushed, `scripts/docker_smoke.sh` starts it on an empty data folder and checks that it becomes healthy, runs as uid 1000, and that signing in, the setup wizard and the main pages work; run it yourself with `docker build -t headwind:smoke . && sh scripts/docker_smoke.sh headwind:smoke`.

**Which tests to run when:**

| When | What to run |
|---|---|
| A commit, or a merge into `dev` | The test files for what changed, and the guard tests: `python -m pytest tests -q -m guard` |
| A commit of documents only (`*.md`) | Nothing, except `tests/test_backup_script.py` for `docs/BACKUPS.md` |
| A commit that reaches everything | The whole suite, straight away: a new database step or other change to how `database.py` migrates or connects, start-up in `app.py`, `config.py`, `tests/conftest.py`, `tests/shared_setup.py`, `pytest.ini`, or the requirements. A small edit in one of these, such as one query, needs only the first row |
| Before each push | The whole suite, once, on the commit being pushed: `PYTHONWARNDEFAULTENCODING=1 python -m pytest tests -q -n auto` |
| A release | The whole suite, as in [RELEASING.md](RELEASING.md) |

The guard tests check the whole codebase (every template, page script, endpoint or source file), so a change anywhere can break them. They don't wait in the queue. Mark a new test of that kind `@pytest.mark.guard`, or its file `pytestmark = pytest.mark.guard`. Push at least daily while there is work to push, so that a failure has few commits to come from; `git bisect` with the failing test finds which.

```bash
# End-to-end smoke tests — throwaway instance only (they write data):
d=$(mktemp -d); printf "DATABASE_URL=$d/t.db\nSECRET_KEY=x\nAPP_USERNAME=t\nAPP_PASSWORD=t\n" > $d/env
HEADWIND_ENV=$d/env PYTHONPATH=. python3 scripts/smoke_setup_wizard.py
```

Other smoke scripts: `smoke_client_ops`, `smoke_api_v1`, `smoke_recipes_sync`, `smoke_ride_upload`.

**App builds and simulator tests** each take gigabytes of memory, so start every `xcodebuild` and `gradlew` through `scripts/one_at_a_time.py`, from any worktree. It waits for any other of them, or a whole-suite pytest run, to finish, and turns go in the order they were asked for. Afterwards it shuts down the simulator it started, and Gradle leaves no daemon behind:

```bash
python3 scripts/one_at_a_time.py xcodebuild test -project ios/Headwind.xcodeproj -scheme Headwind -destination 'platform=iOS Simulator,name=iPhone 17'
python3 scripts/one_at_a_time.py sh -c 'cd android && ./gradlew :app:testDebugUnitTest'
```

**iPhone and Watch UI tests** operate the app in real time, so they are slow. Do not run all of them for each change:

- For each change, run only the UI tests of the screens and functions that the change has an effect on. Select them with `-only-testing:`, for example `-only-testing:HeadwindUITests/FoodDiaryUITests`.
- Before you merge a branch that changes the iPhone or Watch app, run the full set of Watch UI tests (the **HeadwindWatch** scheme) one time.

**Android UI tests** have the same rule. The project has only unit tests for Android at this time, so examine the screens on an emulator:

- For each change, examine only the screens and functions that the change has an effect on. When there are UI tests, run only the tests of those screens.
- Before you merge a branch that changes the Android app, run all its unit tests (`:app:testDebugUnitTest`) one time. When there are UI tests, run the full set of them also.

`scripts/one_at_a_time.py --queue` shows what's running and who's next. When branches have to be merged in a set order, `--merge-order first second` gives their runs, whole-suite pytest runs included, the next turns in that order, ahead of the others waiting. Otherwise a branch is tested, waits for one that has to go in before it, and has to be tested again. Whoever does the merging sets the order again after each merge, without the branch that's in (`--merge-order` alone clears it). A branch further back should leave its last run before merging until those in front are in.

Put steps that belong together in one `sh -c '...'`, with `xcrun simctl boot` among them: a simulator that was already running is left running. `--keep-simulator` leaves the one it started. An Android emulator isn't shut down for you. The wait can be long, so run it in the background if your shell has a time limit.

- Schema changes are numbered steps: a new function at the end of `database.STEPS`, never an edit to an earlier one (a database that has had a step never runs it again; `tests/test_migrations.py` checks). A service's own tables stay in its `ensure_schema`, which runs at every start. Docker runs the steps before Gunicorn (`python -m database migrate`).
- No page opens until the steps and the start-up repairs (`database._every_start`) are done, so a repair over saved activities picks the ones it needs with a query, commits in batches, and doesn't read every activity's streams. One that has to, and that nothing at start-up depends on, is a job start-up queues for the worker (`services/best_times_redo.py` is the pattern, with what it does when it's stopped or an activity changes meanwhile).
- Dates are UK format everywhere ("15 May 2026", from `services/dates.py`: never `strftime('%-d')`, which Windows rejects); the UI uses CSS custom properties (no hard-coded colours).
- **Dependencies:** `requirements.txt` lists what the app needs, loosely (`>=`). The Docker image installs the exact versions and hashes in `requirements.lock`, so a rebuild gets the same packages. The lock is made with pip-tools inside the image's base image (Linux; amd64 and arm64 resolve the same, and the hashes cover every platform's wheels). After changing `requirements.txt`, or to take newer versions, refresh it:
  ```bash
  docker run --rm -v "$PWD":/src -w /src python:3.14-slim sh -c "pip install -q pip-tools && pip-compile --upgrade --generate-hashes --allow-unsafe --strip-extras --output-file=requirements.lock requirements.txt"
  ```
  Leave out `--upgrade` to keep the current pins and only add what `requirements.txt` changed. CI runs `pip-audit` against the lock on every push.
- **Branches and releases:** work lands on `dev`, which builds the `:dev` image at each push (not one that only changes files the image leaves out, such as `docs/`, `ios/` and `CHANGELOG.md`); `main` holds only released code, and moves only when a release is cut from `dev` (`scripts/release.py`). Each change adds its lines to `## [Unreleased]` in `CHANGELOG.md`. [docs/RELEASING.md](RELEASING.md) has the version scheme, the image tags, and how a beta becomes a stable.
- Contributions are welcome — open an issue first for anything big. Pull requests go against `dev`, not `main`. Please include a test or a smoke check with behaviour changes.

## From source

For development, not for running Headwind day to day: use [Docker](INSTALL.md#docker) for that.

```bash
git clone https://github.com/AtomBrake/headwind.git
cd headwind
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 app.py          # http://localhost:5001
```

`python3 app.py` is for development: it listens on all interfaces. `HEADWIND_DEBUG=1` turns on Flask's debugger, which runs code for anyone who reaches it, so then it listens on `127.0.0.1` only (and says so in the log). For anything long-lived use Docker, which runs it under Gunicorn with the background worker beside it.

To build the Docker image yourself:

```bash
docker compose -f docker-compose.dev.yml up --build
# multi-arch:
docker buildx build --platform linux/amd64,linux/arm64 -t yourname/headwind:mybuild --push .
```

## How it works

**Stack** — Python 3.14 / Flask, SQLite (WAL), Jinja templates, vanilla JavaScript, Chart.js, Leaflet. Two gunicorn workers (`WEB_WORKERS`) with several threads each serve the pages, sharing nothing but the database; the background work (imports, backups, changes to many activities, the Garmin and friend syncs, MQTT, AI analyses: whatever a page starts, and the timed loops) runs in a worker process beside it, which Gunicorn starts. Shipped as a multi-arch Docker image.

**Layout**

```
app.py              application factory, auth guard, the timed background loops
config.py           environment + settings loading
database.py         schema: numbered steps (STEPS, PRAGMA user_version), then the start-up checks and repairs
routes/             one blueprint per area (activities, segments, nutrition, friends, settings, setup, api_v1 …)
services/           Garmin, parsing, segments, best efforts, AI, MQTT, backup, credentials, limits …;
                    worker.py + jobs.py: the background worker and its queue
gunicorn.conf.py    starts the background worker beside Gunicorn; reads WEB_WORKERS and LOG_LEVEL
docker_entrypoint.py  the Docker image's start: hands /data to the headwind user, drops root, migrates, then runs Gunicorn
templates/ static/  UI; static/vendor holds Chart.js, Leaflet and the barcode scanner (scripts/vendor.py)
scripts/            smoke tests, release, helpers
tests/              unit tests
docs/               Home Assistant builders, screenshots, notes
```

**Data model (SQLite)** — `Activity` (every sport; `Ride` is a view of the rides in it), `ActivityStream` (each activity's GPS/HR/power streams, compressed), `ActivityTrack` (track summaries for the heatmap and segment matching), `ActivityPhoto`, `ActivityDuplicate` (recordings set aside and Recently deleted, their streams compressed), `BestEffort` + `SportEffort` (best times), `Segment` + `SegmentEffort`, `Bike` + `Part` + `ServiceLog` + `BikeDefault` and `Kit` + `KitDefault` + `GearDue` (Gear; the last is today's summary of what's due, emptied by triggers when gear changes), `Goal`, `Challenge` (+ members, invites, who is in a friend's one, a segment race's segments and what each athlete last saw, a trail challenge's line, the pieces each activity covers and the ones left out), `ConnectRequest` (link requests from a challenge), `ChallengeSuggestion` (changes suggested to a challenge), `ChallengeInvitation` (friends invited to a challenge by someone in it), `News` (goals reached, friends overtaking and the like, for the News page), `FoodLog`, `HydrationLog`, `WeightLog`, `SavedMeal(+Item)`, `FoodFavourite`, `CustomFood`/`FoodOverride`, `Friend` + `FeedToken` (`friendId`: which friend holds it; + imported athletes/segments/shared foods), `GarminDaily`, `GarminChange`/`GarminMissing`/`GarminFailure` (Garmin review lists), `StravaExport` + `StravaBike`/`StravaKit` (Strava imports), `ImportChange`/`ImportProblem` (To review's lists; an import's streams compressed), `TaskLog`, `Settings`, `Rider`. Schema changes are numbered steps (`database.STEPS`), applied before the server starts; restoring an older backup migrates it first.
