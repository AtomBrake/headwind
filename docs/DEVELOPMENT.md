# Development

[← Headwind](../README.md)

The procedure is the same on Windows, macOS and Linux, with [uv](https://docs.astral.sh/uv/). uv reads `.python-version` (3.14, as in the Docker image and CI), and downloads that Python if the machine does not have it:

```bash
uv venv && uv pip install -r requirements-dev.txt   # once, and again after requirements*.txt change
uv run python -m pytest tests -q -n auto            # unit tests, spread across every core
```

If you do not use uv:

1. Make a Python 3.14 virtual environment.
2. Run `pip install -r requirements-dev.txt` in it.
3. Run `python -m pytest tests -q -n auto`.

All documents and new CHANGELOG entries use Simplified Technical English. [How to write for Headwind](WRITING.md) has the rules.

## Tests

**The queue.** Only one run of the full suite can occur at a time on one machine. A second run, from any worktree, tells you that it waits, and starts when the first one is complete. `HEADWIND_TESTS_NO_QUEUE=1` turns the queue off. `-n 4` leaves sufficient capacity to use the machine. App builds and simulator tests use the same queue, if you start them through `scripts/one_at_a_time.py` (below).

**The setup.** `tests/shared_setup.py` manages the queue. It also makes the migrated database and the compiled templates one time in each test process. With `HEADWIND_TESTS_PLAIN=1`, each test makes its own.

**CI** runs the tests on Linux at each push, and again at each release tag before it builds the image.

If a push changes `ios/` or `android/`, CI also builds that app without signing and runs its unit tests:

- `.github/workflows/ios.yml` builds the Watch app and the iPhone app, and runs `HeadwindTests` on a simulator. It uses a macOS runner. If GitHub has no macOS runner free in 15 minutes, `.github/workflows/ios-retry.yml` runs the check again, a maximum of three times. If a check starts and then fails, CI does not run it again.
- `.github/workflows/zwift-routes.yml` looks for new Zwift routes each Monday (`scripts/zwift_routes.py`). If the routes changed, it opens a pull request to `dev` with the new data and a line in the changelog, and starts **tests.yml** on it. The servers read the file from `dev` each week (`services/zwift_update.py`), so new routes reach them when you merge it. Thus keep its format readable for older versions (`zwift_routes.read`). To open a pull request, it needs **Allow GitHub Actions to create and approve pull requests** in the Actions settings of the repository.
- `.github/workflows/android.yml` builds the debug and release versions, and runs `:app:testDebugUnitTest`. It also runs if `ios/HeadwindTests/Fixtures/` changes, because the Android tests read these files.

CI does not run the UI tests of the apps, because they need a live server. Run them yourself, as below.

**Text files.** A test fails if it opens a text file without `encoding=` (`pytest.ini`). Without it, Windows reads the file as cp1252 when Headwind runs from source.

**The image test.** Before CI pushes an image, `scripts/docker_smoke.sh` starts it on an empty data folder. The script makes sure of these results:

- The container becomes healthy and runs as uid 1000.
- The sign-in, the setup wizard and the main pages work.

To run it yourself, use `docker build -t headwind:smoke . && sh scripts/docker_smoke.sh headwind:smoke`.

**Which tests to run when:**

| When | What to run |
|---|---|
| A commit, or a merge into `dev` | The test files for the change, and the guard tests: `python -m pytest tests -q -m guard` |
| A commit of documents only (`*.md`) | Nothing, except `tests/test_backup_script.py` for `docs/BACKUPS.md` |
| A commit that has an effect on all the code | The full suite, immediately. Examples are a new database step or a different change to how `database.py` migrates or connects, start-up in `app.py`, `config.py`, `tests/conftest.py`, `tests/shared_setup.py`, `pytest.ini`, and the requirements. A small edit in one of these, such as one query, needs only the first row. |
| Before each push | The full suite, one time, on the commit that you push: `PYTHONWARNDEFAULTENCODING=1 python -m pytest tests -q -n auto` |
| A release | The full suite, as in [RELEASING.md](RELEASING.md) |

**Guard tests** examine all the code (each template, page script, endpoint or source file), so any change can make them fail. They do not wait in the queue. Mark a new test of that kind with `@pytest.mark.guard`, or its file with `pytestmark = pytest.mark.guard`.

**Push a minimum of one time each day** while there is work to push. A failure then comes from only a small number of commits, and `git bisect` with the failed test finds the commit.

```bash
# End-to-end smoke tests — throwaway instance only (they write data):
d=$(mktemp -d); printf "DATABASE_URL=$d/t.db\nSECRET_KEY=x\nAPP_USERNAME=t\nAPP_PASSWORD=t\n" > $d/env
HEADWIND_ENV=$d/env PYTHONPATH=. python3 scripts/smoke_setup_wizard.py
```

There are more smoke scripts: `smoke_client_ops`, `smoke_api_v1`, `smoke_recipes_sync`, `smoke_ride_upload`.

**App builds and simulator tests** each use gigabytes of memory. Start each `xcodebuild` and `gradlew` through `scripts/one_at_a_time.py`, from any worktree. The script waits until other builds and full pytest runs are complete, and starts the runs in the order of the requests. Then it shuts down the simulator that it started, and Gradle leaves no daemon:

```bash
python3 scripts/one_at_a_time.py xcodebuild test -project ios/Headwind.xcodeproj -scheme Headwind -destination 'platform=iOS Simulator,name=iPhone 17'
python3 scripts/one_at_a_time.py sh -c 'cd android && ./gradlew :app:testDebugUnitTest'
```

**iPhone and Watch UI tests** operate the app in real time, so they are slow. Do not run all of them for each change:

- For each change, run only the UI tests of the screens and functions that the change has an effect on. Select them with `-only-testing:`, for example `-only-testing:HeadwindUITests/FoodDiaryUITests`.
- Before you merge a branch that changes the iPhone or Watch app, run the full set of Watch UI tests (the **HeadwindWatch** scheme) one time.

**Android UI tests** have the same rule. They run on an emulator against a test server ([android/README.md](../android/README.md)):

- For each change, run only the tests of the screens and functions that the change has an effect on. Examine a new screen on the emulator also.
- Before you merge a branch that changes the Android app, run all its unit tests (`:app:testDebugUnitTest`) and the full set of its UI tests one time.

`scripts/one_at_a_time.py --queue` shows the current run and the runs that wait.

**A merge order.** If you must merge branches in a set order, use `--merge-order first second`. The runs of these branches, and their full pytest runs, then go before the others in that order. Without it, a branch can pass its tests, wait for a different branch, and then need the tests again.

- After each merge, the person who merges sets the order again without the merged branch. `--merge-order` alone clears the order.
- If your branch is not first, do your last run after the branches before it are merged.

**Steps that belong together** go in one `sh -c '...'`. Include `xcrun simctl boot` in it, because the script does not shut down a simulator that was already on. `--keep-simulator` keeps the simulator that the script started. The script does not shut down an Android emulator. The wait can be long, so run the script in the background if your shell has a time limit.

## Rules for the code

- **Schema changes are numbered steps.** Add a new function at the end of `database.STEPS`, and never edit an earlier one. A database never runs the same step again (`tests/test_migrations.py` checks this). The tables of a service stay in its `ensure_schema`, which runs at each start. Docker runs the steps before Gunicorn (`python -m database migrate`).
- **No page opens until the steps are complete.** Thus a step only changes tables and columns. It must not read or correct the saved activities one by one.
- **Corrections of saved activities run in the worker, while the pages are open** (`services/startup_repairs.py`). Select the place for new work from this table:

  | Work | Place |
  |---|---|
  | A new table, column or index | A step in `database.STEPS` |
  | A correction that each saved activity needs one time | `startup_repairs.REPAIRS`, with a flag in `Settings` that a step adds |
  | Work that nothing else waits for, for example a new calculation of best times | A job in the queue. Use `services/best_times_redo.py` as the pattern. It shows what to do when the job stops, or when an activity changes during the job. |

  - Each page shows the progress. Imports, syncs and other changes to many activities start after the corrections.
  - The sequence of `REPAIRS` is important. For example, false altitudes go before the climb.
  - Select only the activities that need the correction. Go through them with `batches.of(ids)`, and call `db.commit()` after each batch. If the work is complete after each activity, `batches.each(db, ids)` does the commits. A page can save its data only at a commit, so do not make one long transaction. `batches.of` also moves the progress bar.
  - A correction can stop after each batch, and starts again at the next start. Thus it must give the same result if it sees an activity again. Set its flag in the last commit.
  - Pages show old figures until the correction gets to an activity. Thus a page must open with the old values, and with a new column that is still empty.
  - This applies to each version that a database can come from, also version 0.7 and the original Headwind.
- **Some steps move much data, and no page can open before them** (steps 2 and 5, and `heavy_last`). `services/wait_page.py` then shows a page with the progress, at the address of Gunicorn. If you must add such a step, commit in batches and call `wait_page.tell(what, done, total)`.
- **Dates have the UK format** in all places ("15 May 2026", from `services/dates.py`). Never use `strftime('%-d')`, because Windows refuses it.
- **The UI uses CSS custom properties**, and no fixed colours.
- **Dependencies:** `requirements.txt` lists what the app needs, with minimum versions (`>=`). The Docker image installs the exact versions and hashes in `requirements.lock`, so each build gets the same packages. pip-tools makes the lock file in the base image (Linux). The result is the same for amd64 and arm64, and the hashes include the wheels of all platforms. After you change `requirements.txt`, or to get newer versions, make the lock file again:
  ```bash
  docker run --rm -v "$PWD":/src -w /src python:3.14-slim sh -c "pip install -q pip-tools && pip-compile --upgrade --generate-hashes --allow-unsafe --strip-extras --output-file=requirements.lock requirements.txt"
  ```
  To keep the current versions and add only the changes from `requirements.txt`, remove `--upgrade`. CI runs `pip-audit` on the lock file at each push.
- **Branches and releases:** put your work on `dev`. Each push to `dev` builds the `:dev` image, unless it changes only files that are not in the image, such as `docs/`, `ios/` and `CHANGELOG.md`. `main` has only released code, and changes only when `scripts/release.py` makes a release from `dev`. Each change adds its lines to `## [Unreleased]` in `CHANGELOG.md`. [docs/RELEASING.md](RELEASING.md) has the version scheme, the image tags, and how a beta becomes a stable release.
- **Contributions are welcome.** [How to contribute](../CONTRIBUTING.md) has the procedure for a pull request.

## From source

This is for development. For normal use, run Headwind with [Docker](INSTALL.md#docker).

```bash
git clone https://github.com/AtomBrake/headwind.git
cd headwind
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 app.py          # http://localhost:5001
```

`python3 app.py` is only for development, and it listens on all interfaces. `HEADWIND_DEBUG=1` turns on the debugger of Flask, which runs code for any person who can connect to it. Thus the app then listens only on `127.0.0.1`, and the log tells you this. For permanent use, use Docker, which runs the app with Gunicorn and the background worker.

To build the Docker image yourself:

```bash
docker compose -f docker-compose.dev.yml up --build
# multi-arch:
docker buildx build --platform linux/amd64,linux/arm64 -t yourname/headwind:mybuild --push .
```

## How it works

**Stack:** Python 3.14 / Flask, SQLite (WAL), Jinja templates, vanilla JavaScript, Chart.js and Leaflet. The product is a multi-arch Docker image.

- Two gunicorn workers (`WEB_WORKERS`) supply the pages, with some threads each. They share only the database.
- A separate worker process does the background work: the work that a page starts, and the timed loops. This includes imports, backups, changes to many activities, the Garmin and friend syncs, MQTT and AI analyses. Gunicorn starts this process.

**Layout**

```
app.py              application factory, auth guard, the timed background loops
config.py           environment + settings loading
database.py         schema: numbered steps (STEPS, PRAGMA user_version), then the checks at each start
routes/             one blueprint per area (activities, segments, nutrition, friends, settings, setup, api_v1 …)
services/           Garmin, parsing, segments, best efforts, AI, MQTT, backup, credentials, limits …;
                    worker.py + jobs.py: the background worker and its queue;
                    startup_repairs.py: the corrections of saved activities after an update;
                    wait_page.py: the page while the tables change
gunicorn.conf.py    starts the background worker beside Gunicorn; reads WEB_WORKERS and LOG_LEVEL
docker_entrypoint.py  the Docker image's start: hands /data to the headwind user, drops root, migrates, then runs Gunicorn
templates/ static/  UI; static/vendor holds Chart.js, Leaflet and the barcode and QR scanner (scripts/vendor.py)
scripts/            smoke tests, release, helpers
tests/              unit tests
docs/               Home Assistant builders, screenshots, notes
```

**Data model (SQLite)**

| Area | Tables |
|---|---|
| Activities | `Activity` (all sports; `Ride` is a view of its rides), `ActivityStream` (the compressed GPS, HR and power streams of each activity), `ActivityTrack` (track summaries for the heatmap and segment matching), `ZwiftLap`, `ZwiftLooked` and `ZwiftCheck` (the laps of Zwift routes and the check for new ones, `services/zwift_routes.py`; `scripts/zwift_routes.py` gets newer routes), `ActivityPhoto`, `ActivityDuplicate` (recordings that Headwind set aside and Recently deleted, with compressed streams) |
| Best times and segments | `BestEffort` + `SportEffort` (best times), `Segment` + `SegmentEffort` |
| Gear | `Bike` + `Part` + `ServiceLog` + `BikeDefault`, and `Kit` + `KitDefault` + `GearDue`. `GearDue` is the summary of what is due today. Triggers empty it when gear changes. |
| Goals and challenges | `Goal`, `Challenge` (with tables for members, invites and the people in the challenge of a friend; for the segments of a segment race and what each athlete last saw; and for the line of a trail challenge, the parts that each activity covers and the activities that are left out), `ConnectRequest` (link requests from a challenge), `ChallengeSuggestion` (suggested changes to a challenge), `ChallengeInvitation` (friends whom a person in the challenge invited), `News` (the items on the News page, such as goals that you reached) |
| Food and body | `FoodLog`, `HydrationLog`, `WeightLog`, `SavedMeal(+Item)`, `FoodFavourite`, `CustomFood`/`FoodOverride` |
| Friends | `Friend` + `FeedToken` (`friendId`: the friend who has it), with imported athletes, segments and shared foods |
| Garmin | `GarminDaily`, `GarminChange`/`GarminMissing`/`GarminFailure` (review lists) |
| Imports | `StravaExport` + `StravaBike`/`StravaKit` (Strava imports), `ImportChange`/`ImportProblem` (the lists of To review, with compressed streams from an import) |
| Other | `TaskLog`, `Settings`, `Rider` |

Headwind does the schema steps (`database.STEPS`) before the server starts, and the corrections of saved activities after that, in the worker. If you restore an older backup, Headwind migrates it first.
