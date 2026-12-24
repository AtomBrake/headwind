# TODO

This file lists the planned work, with the most important first. Each entry has a bold title. Then it tells you what is wrong or wanted, and where in the code. The steps are sub-items.

- **P1, next:** bugs that lose data or count it incorrectly, small corrections that people will see, and the work that the next requested features need.
- **P2, soon:** requested features, and work that prepares or cleans up other work.
- **P3, later:** larger features that are useful but not urgent.
- **Someday:** work that waits for a different person or company, or ideas to keep.

When an entry is done, make sure that CHANGELOG.md describes it. Then delete the entry here, because the git history keeps the details. When a part of an entry is done, write this in one line and delete the completed sub-items. If priorities change, move the entry to a different tier.

Write new entries in Simplified Technical English ([docs/WRITING.md](docs/WRITING.md)).

## P1, next

### Public release

The sequence is: the dev branch and the channels, the new name, then the first stable release.

- [ ] **The `dev` branch and the release channels: what is left.** This is built (CHANGELOG, Unreleased; `docs/RELEASING.md`):
  - `docker.yml` builds `:dev` from each push to `dev`. It selects the tags of a release with `scripts/image_tags.py`: `:beta` is the newest of all, and `:latest`, `:1.0` and `:1` are the newest stable. It writes the kind and the commit of the image (`/app/build.json`, `services/versions.build`). Then it publishes the GitHub Release from the CHANGELOG (`scripts/github_release.py`).
  - `scripts/release.py` makes a beta from `dev` (it fast-forwards `main`), promotes the beta on `main` to stable, and makes corrections from `release/<x.y>`.
  - Versions compare by semver (`services/versions.key`).
  - **Settings → Updates → Release channel** (database step 27) selects the channel. The update check uses the channel and reads published Releases.
  - Done 2026-12-04: `dev` was made from `main` and is the default branch. Ruleset 27943736 now names `main`, `dev` and `release/*` (before, it named the default branch).

  Still to do:
  - [ ] **Examine `1.0.0-beta.1` on the live server.** It was made on 2026-12-06, after `:dev` ran on a copy of the 5002 data (step 28 to 29, with correct pages and worker). `:1.0.0-beta.1` and `:beta` are on the two registries, and there is no `:latest`. The labels are correct, and the Release is a pre-release with the CHANGELOG notes. What is left: pull `:beta` on the live server, and make sure that **Check for update** has a link to the Release.
  - [ ] **The demo** follows `:latest` after there is a stable version (it runs `:beta` until then). The live server stays on `:beta`.

- [ ] **Rename the project before going public** (decided 2026-12-18: the public release waits for this). Do it now, while only beta users depend on the name. After the release, a new name breaks the compose files of users and makes a different phone app. Change what users and external services see. Do not change the internal names (modules, the database file `data/bike.db`, table names, the `headwind` volume path). This is the same method as for athlete and rider (`docs/UI.md`).
  - [ ] **Select the name.** Make sure that it is free: the GitHub repo, `ghcr.io` and Docker Hub, the App Store and Play Store, and a domain for the demo. It must not conflict with an existing fitness product.
  - [ ] **The repo:** rename AtomBrake/headwind on GitHub, which redirects the old URLs and API calls. Then change `RELEASES_REPO` in `routes/settings.py`, and `REPO` in `scripts/release.py` and `scripts/github_release.py`. Also change the User-Agents (`services/map_tiles.py`, `services/place_search.py`, `demo/generate_demo_db.py`) and the links of the issue forms (`.github/ISSUE_TEMPLATE/config.yml`).
  - [ ] **The images:** use the new name on `ghcr.io` and Docker Hub (`.github/workflows/docker.yml`), and in `docker-compose.yml` and `demo/docker-compose.demo.yml`. Image names do not redirect. Thus continue to publish `:beta` with the old name for some time, and tell beta users how to change (in the CHANGELOG, and in a notice from the update check).
  - [ ] **The apps:** the bundle IDs and display name of the iPhone and Watch apps (`ios/Config/`), and the Android `applicationId` (refer to the entry on the app ID below Android).
  - [ ] **What people read:** the product name in the templates, page titles, emails (`services/mail.py`), the Home Assistant device, the README, `docs/`, the screenshots and the banners (make them again).
  - [ ] **The move from upstream:** **Where Headwind came from** and `docs/MOVING.md` keep the name of upstream, and tell the reader the old name of this project.

- [ ] **The first stable, public release.** Do it after the two entries above are done and some betas ran from `dev`. This is a list of what must be done first. Most of the items are entries that already exist:
  - [x] **The GitHub page.** Done 2026-12-14: it is no longer a fork. It has a description, topics, and the demo as its homepage.
  - [x] **Screenshots and promo images:** made again on 2026-11-30. This includes the food search and the ride pictures, after their corrections. Make them again before the release (**Retake them before each release** below Housekeeping).
  - [ ] **README.** Write **Beta status — read this first** and the orange `status-beta` badge again for a stable release, and keep a short note on the beta channel. Change "There's no `latest` tag until the first stable release" (`docs/INSTALL.md`, **Which image tag to run**, and `docs/DOCKER_HUB.md`). Change `docker-compose.yml` and the examples to `:latest`. Explain the channels and how to change between them. Compare the full README with the app again (**Keep the README and the docs up to date** below).
  - [ ] **A last review before the public release:**
    - The security notes in `docs/PRIVACY-AND-SECURITY.md`, which still describe the 0.1.0-beta review.
    - The issue forms, which must ask for the version and the channel.
    - A `SECURITY.md` that tells people how to report a vulnerability privately.
    - A `CONTRIBUTING.md` that tells people to make PRs against `dev`.
  - [ ] **Then release** `1.0.0` from the tested beta. Follow `docs/RELEASING.md` exactly, and correct the document where it is wrong.

### Housekeeping

- [ ] **Run this repo as a project of its own, split from upstream.** Decided 2026-11-23. Upstream (lordmaa/headwind) closed the PRs of this repo unmerged, and force-pushed its own rewrite (0.8–0.9). Thus the two have no shared history, and this one goes its own way (multi-sport, the iPhone and Watch app, imports). The new name comes before the public release (**Rename the project before going public** below Public release).

  This is already done:
  - Issues are on for AtomBrake/headwind.
  - Each `v*` tag builds `ghcr.io/atombrake/headwind` (`.github/workflows/docker.yml`, tags `:<version>` and `:beta`). Any person can pull it without a login (tested 2026-11-23).
  - The update check asks for the tags of this repo (`RELEASES_REPO` in `routes/settings.py`).
  - Done 2026-11-23 (CHANGELOG 0.7.56 and 0.7.59): the README, image, LICENSE, issue forms, demo link, map-tile User-Agent, Home Assistant device model and docs paths point to this repo. The README no longer describes the Android app of upstream.
  - Done 2026-11-28: the README has a link at the top to the demo of this repo again (**A public demo of this repo's own** below P2, Demo).
  - Done 2026-11-30 (CHANGELOG, Unreleased): `scripts/screenshots.py` made each screenshot and banner again from the generated data of the demo. The new pages and the six steps of the wizard are included.
  - Done 2026-12-14, on GitHub: the repo is no longer a fork of lordmaa/headwind. It has a description, 20 topics, and the demo as its homepage. The `upstream` remote is removed from the main clone. The test of the move from upstream reads the tags of upstream with `gh api`, and not from a remote.

  For the move from 0.8–0.9 of upstream, refer to **Test moving from upstream's newest release** below. Still to do:
  - [ ] **Retake them before each release** (the screenshots), and look at each one before you commit: `python3 scripts/screenshots.py --build ~/headwind-demo-build/full --python <a venv with requirements.txt>`. Add a shot to `SHOTS` for each new page.
- [ ] **Keep the README and the docs up to date with the features. Recurring: do not delete this entry.**
  - When you add, change or remove a feature, change the README or the applicable page in `docs/` in the same commit. The **Documentation** section of the README lists the pages. Write what the feature does, where to find it, and the settings that it needs.
  - Keep the README short: what Headwind is, the quick tour, a quick installation, and links. The details go into `docs/`.
  - A change that a user can see is not done until the docs describe it.
  - Do not write version numbers in the README that become old.
  - Before each release, read the CHANGELOG lines from after the last tag. Make sure that the README includes each change that a user can see.
  - At intervals, compare the full README with the current app. Remove or correct what is no longer true (pages with a new name or removed pages, and text only about rides that is now for all sports). Add what is missing.

- [ ] **Test moving from upstream's newest release. Recurring: do it again when upstream (lordmaa/headwind) tags a new release.** Do not delete this entry when a round is done. Update the **Last checked** line and keep the entry.

  **Moving from the original Headwind** in `docs/MOVING.md` lists the upstream releases that were tested:
  - 0.5.3-beta: the 5004 instance, a real 0.5.3 database (`tests/test_migrations.py` `test_an_upstream_0_5_database_reaches_the_latest_step` with `tests/fixtures/schema_upstream_0.5.3.sql`).
  - 0.9.1-beta: `test_an_upstream_0_9_database_reaches_the_latest_step` with `tests/fixtures/schema_upstream_0.9.1.sql`. For its photos and faults: `services/upstream_extras.py`, step 16, `tests/test_upstream_extras.py`.

  The newest tag of upstream is v0.9.1-beta (`gh api repos/lordmaa/headwind/tags --jq '.[0].name'`). Upstream does not publish images from 0.8. The `latest` on Docker Hub is from 2026-10-04 and there is no 0.8 or 0.9 tag, although its README names them. Thus build its image from the source of the tag with its own Dockerfile. Last checked: 2026-11-24, upstream 0.9.1-beta.
  - [ ] **Each round.**
    - Run the newest image of upstream (`lordmerchant99/headwind:<version>`) on a new, empty volume.
    - Use it as a rider does. Log in, and import some activities of different sports (a ride, a run, a walk, a FIT, a GPX, some from a Strava export). Add a bike and some gear, a weight and a goal. Set the settings that are new in that release to on.
    - Stop it, and copy the volume. Start the newest image of this repo (`ghcr.io/atombrake/headwind:beta`) on the copy, as the README tells people to do.
    - Use generated activities or your own. Never use the tracks or the database of a different person. Then the fixtures, findings and screenshots can go into the repo without names or places.
  - [ ] **What to examine.**
    - Make sure that it starts. `migrate_db` in `database.py` raises `SchemaTooNew` if the `PRAGMA user_version` of upstream is higher than the `LATEST` of this repo. The rewrite of upstream possibly has its own step numbers, different table names, or a database that is not at `data/bike.db`.
    - Make sure that each page opens. The distance, time, climb, sport, map and streams of each activity must agree with upstream.
    - Make sure that gear, weights, goals and settings are there, that the log has no errors, and that a second start changes nothing.
    - Write down each difference, with its table and column.
  - [ ] **If something fails, build the migration for it.**
    - The newer databases of upstream need their own path, as for 0.5.3. Add steps to `database.STEPS` where the schema is different.
    - Add single repairs where upstream saved data differently. Use the pattern of `services/mm_distances.py` and `services/strava_manual.py`. Each has a `*Done` flag in Settings, and a line in Settings → Status and logs through `_tasks.record`.
    - Find an upstream 0.8+ database by its contents, and not only by `user_version`.
    - Add its empty schema as `tests/fixtures/schema_upstream_<version>.sql`. Add a test adjacent to the 0.5.3 test that it gets to the latest step, and tests for each repair.
    - If it is not safe to move a release, refuse it at the start with a clear message (as `SchemaTooNew` does). Do not migrate only a part of it.
  - [ ] **Then write it in the docs.** In **Moving from the original Headwind** (`docs/MOVING.md`), list the tested upstream releases and the newest one. Include what a rider must do by hand (a new import, settings that do not move). **Where Headwind came from** has a link to that section, and must agree with it. Name only the versions of upstream, and not those of this repo, which would become old. Add a CHANGELOG line for each round that changed the code or the README.

## P2, soon

### Activities and stats

- [ ] **Check recorded elevation against the ground, and offer the calculated one.** This is built: refer to **Check climbs against the map** in the changelog (`services/elevation.py`, `tests/test_elevation.py`). For the phone apps, refer to **Climbs to check in the iPhone and Android apps** (the `findings` of the API, `tests/test_phone_findings.py`). It uses Open-Meteo: Copernicus GLO-90, a point each 90 m, 100 for each request, and a maximum of 500 requests each UTC day for the checks. The GPX export of the planner and the Garmin courses are not in that limit. What is left:
  - [ ] Optional: a GLO-90 selection, for a smaller download of the terrain on this server (`services/dem_tiles.py`). Its squares have approximately a ninth of the size (`copernicus-dem-90m`, `Copernicus_DSM_COG_30_...`), and gave the same results. A download of a region before a trip is not necessary (decided 2026-12-22).
  - [ ] **Try the privacy-zone re-check on the live server.**
    - The correction is in **Climb checks from terrain kept on this server** in the changelog. Headwind uses the squares to do the Open-Meteo checks without zone points again, and keeps the answers (`ZONES_LEFT_OUT_SQL`, `_keep_answer`).
    - **To review** must show how many wait. After **Check**, an activity with the heights of the ground must have the shape of the ground through the zone on its chart. No activity with an answer must wait again.
    - This was tried on a copy of the data of 30 Nov (localhost:5171, 385 such checks).

- [ ] **Crop the start or end of an activity in the apps.** The iPhone and Android apps offer the crop that To check suggests (**Crop off the last …**). They can also undo any crop, in **Changes**. You can select where to crop only on the web page (`services/crop.py`, `templates/crop.html`). This needs `/api/v1` endpoints. It also needs a screen in the menu of the activity, with the two ends to drag on the map and the charts.

- [ ] **Show the AI analysis of an activity in the apps** (asked 2026-12-24). The web page shows it in the **AI Coaching Analysis** card (`templates/activity.html`). The iPhone and Android apps do not show it. `GET /api/v1/activities/<id>` already sends the text as `kudos` (`routes/api_v1.py`), but the apps do not read it.
  - [ ] **iPhone:** read `kudos` in `ios/Headwind/Core/Models.swift`, and show it in a card on the page of the activity (`ios/Headwind/Activities/ActivityDetailView.swift`). Keep the paragraphs of the text.
  - [ ] **Android:** the same in `core/Models.kt` and `ui/ActivityDetailScreen.kt`. Add a line to the table in `android/README.md`.
  - [ ] Show the card only if there is a text, the activity is your own, and the AI coach is on in Settings (`coach`), as on the web.
  - [ ] Optional: a button to write the analysis or write it again. The web uses `POST /activities/<id>/kudos` (`routes/kudos.py`). The apps need an `/api/v1` endpoint for this.

### Nutrition

- [ ] **Log anything you eat or drink from a photo and a description** (asked 2026-11-22). This is built on the web (CHANGELOG, Unreleased):
  - **Add food → Photo** or **Describe** on the Nutrition page (`static/js/nutrition.js`, `openPhotoMeal`) sends a maximum of 4 photos (`food_vision.MAX_MEAL_PHOTOS`) and a note, or only a note. They go to `POST /nutrition/api/estimate-meal` (`routes/nutrition.estimate_meal_photo`).
  - The AI provider gives items with portions, kind (food, alcohol, water, other drink), volume and strength, calories and macros (`services/food_vision.estimate_meal`, `MEAL_PROMPT` and `DESCRIBED_PROMPT`). The server calculates the units and the ml of the drinks.
  - In the review, the user can rename items, change their weight and remove them. The review logs one row, or one for each item, through `/log-batch` (`source` `photo_ai` or `text_ai`, `water_ml` for the drinks that count as water). It can save the result as a Go-To, a My Food or a saved meal (`tests/test_meal_estimate.py`).
  - The iPhone app also has it (`ios/Headwind/Food/MealPhotoView.swift`).

  What is left:
  - [ ] **On Android,** after it can log food: refer to **Food logging** and **A meal from photos or a description** below the Android app.
  - [ ] **Try it on the real Claude API.** The image and JSON code was tested only with a fake client (`tests/test_ai_providers.py`, `tests/test_meal_estimate.py`).
    - Use real meal photos (more than one together, with a label or a menu), and descriptions without a photo.
    - Use drinks. Make sure that the strengths, the volumes and the kinds come back.
    - Use screenshots of food diaries and recipes. Compare the estimates with foods that have a label.
    - Find out what a local Ollama vision model does (for example, `llama3.2-vision`), for people who do not want to send photos to a cloud provider. Write in the README which providers can read photos.

### iPhone and Watch

- [ ] **Turn-by-turn directions while following a route.** This is the remaining part of **Follow a route on the iPhone and Watch** (asked 2026-11-22). The route picker, map, finish time, off-route alerts and the live link that follows the route are done. The app must calculate the turns from the bends of the route, or from the router of the planner after it works. It must give an alert before each turn on the Watch and the phone. The apps follow the line of `live_share.route_line`, from `GET /api/v1/routes/<id>`.

- [ ] **Send log to iPhone, on a real Watch.** On the simulators, the Watch showed that the phone had the file, but the phone app never got it. The same occurred with a recording. Thus no person saw the log arrive in **Settings → Export logs** yet.

- [ ] **Test on devices.** Try each new screen on an iPhone, an iPhone Duo, a Watch and an Ultra (the Action button). Then try real Bluetooth sensors, which no simulator has:
  - the pairing, and a new connection when a sensor disconnects during a ride
  - readings with a locked screen
  - the samples and the distance of a timed indoor ride
  - the connections that iOS gives back if it stops the app during a ride (the restore identifier of `SensorManager`).

  Then try these functions:
  - [ ] **Share on an activity and a route** (`ios/Headwind/Sharing/`; `ShareTrackUITests` tests it fully on the iPhone simulator). On an iPhone:
    - Send a link and the GPX file through Messages, WhatsApp and Mail.
    - Open the file with a different app (Garmin Connect, Komoot).
    - Open the link on the phone of a different person, away from home.
    - Use Share on an iPad and on the inner screen of an iPhone Duo.
    - Do the same on an Android phone.
  - [ ] **Following a route** (`Shared/RouteFollow.swift`, `Shared/Routes.swift`; with unit tests, and `RouteFollowUITests` tests it fully on the iPhone simulator). No person saw any of it on a Watch screen yet. On a ride and a walk, examine:
    - A route that you select on the phone and that goes to the Watch with its sport. Also select one on the Watch, from the routes that it keeps and, without a phone, from the server.
    - The line on the map page of the Watch, with the distance to go and the finish time above it.
    - The tap and the sound of the Watch when you leave the route and come back, also with the wrist down.
    - The notification of the phone in a pocket, and its vibration with the app open.
    - A route without a signal.
    - The finish time against the time when you arrived.
    - A live link with **Show my route** on, from the phone and from the Watch, and with a change on the phone during the ride.
  - [ ] **The recording's Live Activity** (`ios/HeadwindWidgets/RecordingLiveActivity.swift`, `RecordingActivityController`; built and with unit tests, but no person saw it on a screen yet). On an iPhone and an iPhone Duo, examine:
    - It appears at Start, and goes away at Finish and Discard.
    - The Lock Screen, and the compact, minimal and expanded views of the Dynamic Island.
    - The clock counts while the phone is locked, and stops during a pause.
    - Distance, speed or pace, and heart rate change each 10 s, or as often as iOS permits.
    - The share badge comes and goes with the link.
    - Nothing shows when Live Activities are off for Headwind in Settings.
    - If the system stopped the app during a recording, the next Start removes the old Live Activity.
    - The build with free signing installs with the new extension (`io.github.atombrake.headwind.widgets`).
  - [ ] **A recording cut off, and the Watch's own upload** (`RideJournal`, `PhoneLink.queueDirect`). Neither ran before 2026-12-24. `RecordRideUITests` and `WatchRecordRideUITests` now test them on the simulators.
    - On an iPhone and a Watch: if the app stops during a ride, it offers the full recorded data when you next open it. It offers nothing after a usual finish.
    - On a Watch: find out if the workout of Apple still runs after a crash and must be continued (`recoverActiveWorkoutSession` is not used).
    - On a Watch: a ride away from the phone gets to Headwind through Wi-Fi and through cellular, with the wrist down. If the phone comes back at that moment, there is one activity.
  - [ ] **The widgets** (`ios/HeadwindWidgets/FiguresWidgets.swift`, `ios/Shared/WidgetFigures.swift`; with unit tests, and `WidgetsUITests` tests the small Home Screen widgets on the iPhone simulator). On an iPhone, examine:
    - After an update, a paired phone stays paired, and the widgets have figures after you open the app.
    - Each size on the Home Screen, on the Lock Screen and in StandBy, also tinted and in dark mode.
    - How often iOS really updates them in a day, and that they start again after midnight.
    - The time that they show away from home without a signal.
    - The condition after a restart, before the first unlock.
  - [ ] **Starting a recording from outside the app** (`ios/Headwind/Record/RecordingIntents.swift`, `RecordingStarter.swift`; `StartRecordingUITests` makes the system run the intent on the iPhone simulator). On an iPhone with an Action button, examine:
    - A press with the phone locked (Face ID, then the recording), with the app closed, and with a recording in progress.
    - The question for the sport when none was set.
    - "Start a run in Headwind" to Siri, also with AirPods.
    - GPS that starts immediately, and continues after the screen locks again.
    - An automation in Shortcuts.
  - [ ] **Stop sharing on the Watch** (`ControlsPage`, `WorkoutManager.stopLink`). On a Watch with its own link, examine the button and its confirmation. The link must end for the person who has it, and the Record screen of the phone must remove it. Also examine the message without a signal.
  - [ ] **The Watch's map page while recording** (`ios/HeadwindWatch/MapPage.swift`, released in 0.7.59). `HeadwindWatchUITests` tested it on the Ultra 4 simulator with a ride, a run and a strength session. On a real Watch and an Ultra, examine:
    - The map without a phone and a connection: which tiles are in the cache, and that the track still shows on an empty map.
    - With the wrist down or in Always On, the page becomes dim. It comes back with the same zoom.
    - The map turns smoothly at corners, and you can swipe between pages on the map.
    - How easy it is to read the figures in sunlight, and the battery use on a long ride.

### Demo

- [ ] **A public demo of this repo's own** (decided 2026-11-23). This is a Headwind that any person can open and try, with fictional data that looks real. Upstream left most of the code.

  `HEADWIND_DEMO=1` (`services/demo.py`) does this (`tests/test_demo_mode.py`):
  - It refuses each write that is not in `ALLOWED_WRITES`, and each read that is not in `SAFE_READS`. `DENIED_ENDPOINTS` names those that are closed intentionally.
  - It refuses connections to private addresses, and limits the rate of each visitor.
  - It starts no background work that uses the network.
  - It sets the database back at 04:00 from a clean copy. It moves the dates forward one week at a time, thus the data ends yesterday.

  `demo/publish_demo.py` builds that copy from generated tracks and gives it to the demo that runs. `demo/docker-compose.demo.yml` runs it. Decided: the tracks are **generated**, not real. The demo runs in a **separate container on a home network, which is available only through a Cloudflare tunnel**. There is a **one-click way in**. What is left:
  - [ ] **Generate the data.** The security limits were merged on 2026-11-28, after a Docker test with a replacement for `cloudflared` (**Check it before it goes online** in demo/README.md). The generated data was built on the same day:
    - `demo/generate_demo_db.py` draws each route with BRouter (`demo/brouter.sh`) between public places in the Peak District, the Lake District, Snowdonia and the Yorkshire Dales (`demo/demo_areas.py`). It can also go across a lake, from the outline in OpenStreetMap.
    - It takes only numbers from the database of the owner (`demo/extract_patterns.py`): the sports, when, how far, and the speed, heart rate, cadence and power by gradient.
    - It imports each activity as an upload. Thus Headwind itself calculates the weather, best efforts, segment efforts and records.
    - A friend, bikes, shoes, food, sleep, goals, challenges, planned routes and coach notes come with it (`demo/build_fiction.py`).
    - `demo/audit_demo_db.py` refuses any name, id, setting, token or place of the source. The limit is 3 km from its frequent starts and privacy zones. `--allow-near` is for a public place that the owner decided to keep.
    - This was tried on a local instance in demo mode, at the widths of a computer and a phone. Each page opens without script errors. Settings, Phones and Home Assistant name no server or token.

    What is left:
    - [ ] Add some photos that are free to use to some activities. The photo strip of the activity page is empty in the demo.
  - [ ] **Keep it current:** `demo/publish_demo.py` is the only command (patterns, generation, audit, the copy, `reset.flag`). It first ran against the computer of the demo on 2026-11-28 (`--push-only` after an audit that passed), and the reset used the new data immediately. The image follows releases automatically (watchtower on the computer of the demo).

### Housekeeping

- [ ] **Pillow 13.1.0, and the audit's exception out.** This is due on 2 January 2027, with the correction for GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940: `ImageMath`, which nothing here uses). Update `requirements.lock`. Then remove `--ignore-vuln` from the `pip-audit` job in `.github/workflows/tests.yml`.

- [ ] **Drop `FeedTokenRider` in a database step, a release after `1.0.0`.** Feed codes stopped using it when each Headwind became that of one person (CHANGELOG, Unreleased). Database step 28 read it one time, to pause the codes that did not share the owner. It stays until then, thus an older Headwind after a downgrade still finds what each code shared. In a new step, drop the table. Also remove:
  - its line in `OWNED` in `services/athlete_data.py`
  - the `CREATE TABLE` at the end of `_step_28` in `database.py`
  - `FeedTokenRider` in `_reset` of `services/athlete_move.py` (and `DROPPED` in `tests/test_athlete_move.py`)
  - the inserts that are left in `tests/test_feed_code_owner.py`, `tests/test_friend_feed.py` and `tests/test_leftover_athletes.py`.
- [ ] **Docker Desktop on Windows: try it, and make it easier.** From 2026-12-05, the Docker image is the only supported way to run Headwind, and the Windows app is removed (CHANGELOG, Unreleased; `docs/INSTALL.md`, and **Moving from the Windows app** in `docs/MOVING.md`). Two things are left:
  - [ ] **Try it on a real Windows PC** with Docker Desktop (WSL 2).
    - Follow the **Windows** steps in `docs/INSTALL.md` exactly, from a clean computer. Then follow **Moving from the Windows app** with the data folder of a real Windows app.
    - Find out if the WAL of SQLite is safe and fast on a bind mount from Windows. `C:\...\headwind\data` gets to the Linux VM through a slow file share that had problems with locks. If it is not, the Windows steps must keep the folder in WSL (`\\wsl$\Ubuntu\home\...`) or use a named volume, and tell the user how to get to it for backups.
    - Make sure that it starts again after a restart of the PC ("Start when you sign in" of Docker Desktop, and `restart: unless-stopped`, which is already in `docker-compose.yml`).
  - [ ] **A simple way in for people who are not technical** (asked 2026-12-03). A person who used `Headwind.exe` must now install Docker Desktop. Then they type `curl.exe` and `docker compose` in PowerShell, or enter a port and two volumes in the **Run** dialog of Docker Desktop (README, **From Docker Desktop, without Compose**). It is easy to make an error there, and for each upgrade they must delete the container and make it again. Find a solution that is nearer to "download, double-click, it opens in the browser". These are ideas:
    - A small `install.cmd` or PowerShell script, signed or not, or a zip with one. It makes sure that Docker Desktop is installed and runs. If not, it offers `winget install Docker.DockerDesktop` or the download link. It makes `%USERPROFILE%\Headwind` with the `docker-compose.yml`, runs `docker compose up -d` and waits for `healthy`. Then it opens http://localhost:5001 and shows the generated password from the log. It adds the shortcuts **Start Headwind**, **Update Headwind** and **Back up**.
    - A Docker Desktop extension.
    - A Compose file that Docker Desktop can open directly.

    The solution must work through the steps where people have problems: virtualisation that is off in the BIOS, the WSL installation and its restart, the sign-in of Docker Desktop (which you can skip), and the long first start. Try it with a person who is not a developer.

## P3, later

### Health and training

- [ ] **What upstream's rewrite (lordmaa/headwind 0.8 onwards) has that this one does not** (found with a 0.9.1 database, 2026-11-24). A database from there keeps these rows in the tables of upstream, which nothing here reads (`services/upstream_extras.py`, `UPSTREAM_TABLES`). Thus a later feature can use them. These are useful, approximately in this sequence:
  - [ ] **A verdict on each weigh-in** (upstream `services/weighin.py`, table `WeighInVerdict`, switches `Settings.weighInVerdict` and `weighInAi`). It explains why the weight changed today, from what occurred: food and burn, training, the time of day, steps, sleep, alcohol, water, and the time since the last weigh-in. It first uses only arithmetic ("Down 1.2 lb: a normal swing, not a trend yet"). The AI can optionally write the text, but must not disagree with the result. It is applicable to the Weight page and the Weight card of the iPhone.
  - [ ] **The usual portion of each food** (`FoodDefaultWeight`, upstream `/api/v1/food-defaults`): the grams that were last used for a food, as the default for the next time. The Android app of upstream uses it. It is useful when the iPhone app logs food.
  - [ ] **A list of faults** (`RideFault`, `/gear/faults` of upstream: by category and season, lost minutes, still to repair, reminders). The move writes each fault as a line in the notes of its activity, which is sufficient now.
  - [ ] Possibly: **a summary of a day's food** (`DiarySummary`, `Settings.diarySummary`, upstream `services/diary_summary.py`). This is a short verdict on what the person ate, with the exercise around it. It uses rules first, and the text from the AI is optional. A part of it is the same as the AI coach.
  - Not necessary: `WorkoutTombstone`, where upstream records deleted workouts, thus its Android app does not bring them back with a second try. Here, `clientId` identifies uploads.

- [ ] **Training metrics** — FTP, power and HR zones, power curve, NP/IF/TSS, and fitness/fatigue/form (CTL/ATL/TSB). The input data is already saved (`weightedAvgWatts`, streams, Garmin HRV). The `sufferScore` column exists but is never filled.
  - [ ] Use numpy for the calculations on streams (architecture review 2026-11-01). Rolling averages for NP, and the best power for each duration of the power curve, are slow as Python loops for thousands of activities. Numpy has wheels for arm64 (the Pi) and x86. Use it only there, not in the full app. The segment matching (`match_segment` in `services/segments.py`, simple loops along the track) could use it later.

- [ ] **Workouts and training plans, built by AI from the rider's goals** (asked 2026-11-24). A rider writes their goal in their own words. The AI coach builds single workouts and full plans, which go on a calendar and to the iPhone and Watch. Headwind then compares them with what the rider really did. This is for each sport, not only rides: intervals on the bike, runs by pace or heart rate, swims, and strength sessions with sets and reps.
  - [ ] **Kinds of goal.** A plan can have more than one ("lose 5 kg and finish a half Ironman"):
    - An event, to finish it or to finish in a time ("finish my first marathon in April", "a sub-50 10k in March", "a sportive in May under 6 hours").
    - A target for body weight ("lose 6 kg by summer").
    - A target for strength ("deadlift 150 kg", "10 pull-ups").
    - A fitness figure (an FTP, a 5k time).
    - A habit ("4 hours a week, no Mondays").
  - [ ] **Multisport and all-round athletes:** a plan is not only for one sport.
    - It mixes sessions of different sports in one week. An example is a triathlon, with the swim, bike and run, and brick sessions of one immediately after a different one. A second example is runs, rides, gym and a climbing session for a person who only wants to be fit.
    - It balances the load across the sports, and does not plan each one as if it were the only one. It puts time between difficult sessions, thus a heavy leg day is not the day before intervals.
    - The rider tells it which sports they do and how much time each one gets. The AI can also divide the time from the goal and the history.
  - [ ] **A workout:** a named list of steps (warm-up, work, recovery, cool-down, and repeats of a block).
    - Each step has a time or a distance (or reps, for strength). It can have a target: power, heart rate, pace or speed, as a range or a zone.
    - Save it as JSON in a new table with a numbered step (`database.STEPS`). The server, the apps and the output of the AI share one schema, thus Headwind can validate the workout before it saves it.
    - If the rider has an FTP, a threshold pace or heart-rate zones (**Training metrics** above), the targets are a part of them. Headwind changes them to watts or minutes per km for the day. Thus a plan is still correct after the FTP increases.
  - [ ] **Built by the AI:** a text box ("what do you want to work on?") and the history of the rider from `services/context.py` (recent load, best efforts, their sports).
    - The result is one workout or a programme: the number of weeks, the sessions in a week and the days when they can train. The load increases, and then decreases before the goal date.
    - Use `get_chat()` in `services/ai.py`, ask for JSON (`_json_only`), and validate it against the schema. If a model (Ollama especially) gives a result that does not agree, try again or tell the user.
    - Show the result before it is saved. The rider can ask for changes in words ("move the long run to Sunday", "easier week 3") and edit steps by hand.
    - Use `missing_key_message` when no AI is set up. It must also be possible to make workouts by hand without an AI.
  - [ ] **The calendar:** a Training page with a month view and a week view of planned workouts, with the completed activities adjacent to them. The rider can drag a session to a different day. Headwind matches each planned workout to its activity (the same day and sport, with the nearest time and length). It marks the workout as done, partly done or missed. The activity page shows how accurately the rider did the steps (the time in the target range of each step).
  - [ ] **Adapts to load and recovery.** After each sync and each morning, Headwind examines:
    - The current training load of the rider (fitness, fatigue and form from **Training metrics**, for all sports).
    - The recovery (HRV and resting HR against their baseline, sleep, Body Battery or **Our own readiness figure** below, from `services/health.py`).
    - What the rider missed, or did harder than planned.

    It then updates the next sessions:
    - It makes a difficult day easier, or exchanges it, if the recovery is bad or the fatigue is high.
    - It moves an important session that was missed, and does not remove it.
    - It increases the load faster if the rider adapts well.
    - Rules make small changes (scale the targets or the length of a session, exchange it with an easy day). For larger changes (a week of illness, a goal that is no longer possible), the AI makes the remaining plan again.
    - Each change shows its reason ("HRV 15% under your usual and slept 5 h: intervals moved to Thursday") and has an undo. The rider selects if changes are automatic or only suggestions.
    - Changed sessions go to the iPhone and Watch at their next sync. If the session of today changed, a notification tells the rider.
  - [ ] **Progress towards the goal:** a progress card for each goal on the Training page and the dashboard. It shows the completed sessions against the plan, the load against the plan, and the days to the event. It also shows the figure of the goal, against its start and against where it must be now. The sources are:
    - `BestEffort` / `SportEffort` for event times (best 10k, longest ride), and a predicted finish time.
    - The trend for body weight (`services/weight_trend.py`, `WeightLog`). Headwind offers a calorie goal in Nutrition that agrees with the target and the date (`services/goal_model.py`).
    - **Training metrics** for the FTP.
    - A usual `Goal` for a habit or a volume, which already counts any set of sports (`Goal.sports`, `services/goals.py`).
  - [ ] **Strength needs a log first:** nothing saves sets, reps or weights today (a Strength activity is a time and a heart rate). Add exercises with sets, reps and weight to an activity. The rider enters them on the web, the iPhone and the Watch during the workout. Then a lift goal follows the best set (and an estimated one-rep max from it), and the AI plans the progression from the lifted weights.
  - [ ] **iPhone:** a Training tab with the workouts of today and of the week from a new `GET /api/v1/training`. It has the step list of each, and Start, which opens Record in that sport with the workout.
    - During the workout, it shows the current step, its target, the time or distance that is left, and the next step. It gives a sound and a haptic at each change.
    - With a smart trainer, ERG follows the steps (**Smart trainers on the iPhone**, its **Workouts later** item, which this replaces).
    - The upload tells the server which planned workout it was, thus the server does not have to guess.
  - [ ] **Watch:** the same on the Watch app, sent from the phone (`PhoneLink.swift`), thus it works without the phone after a sync.
    - It shows the step, the target, a gauge of your value against it (heart rate, pace or power) and a countdown. It gives a haptic at each change of step and when you are out of the range. You can skip or extend a step with the Digital Crown or a tap.
    - `WorkoutManager` keeps the clock of the steps, thus a pause stops it.
    - Decide if we also offer the Workout app of Apple through WorkoutKit (`CustomWorkout`, `WorkoutScheduler`, iOS 17 / watchOS 10, which are our deployment targets). That app then records the session, which comes back through the Apple Health sync and not as a Headwind recording.
  - [ ] Also: a Features switch for Training (`services/features.py`), and the export of a workout as a FIT workout file or `.zwo` for Garmin and Zwift. Also the Android and Wear OS apps when they are available (**Android** below). Tests:
    - A defective plan from a model is refused with a message, and not saved.
    - Zone targets change to watts from the FTP on that day.
    - A ride matches its planned session, and a different sport does not.
    - A missed session shows as missed.
    - A morning with bad recovery makes the difficult session of that day easier, with its reason. An undo puts the initial session back.

- [ ] **Our own readiness figure, for days with no Body Battery** (raised 2026-10-31). Apple Health has no Body Battery, sleep score or stress score.
  - Riders with an Apple Watch see "—" in those columns on Recovery (`_merge` in `services/health.py` takes `sleepScore`, `bodyBattery` and `stressScore` only from `GarminDaily`).
  - The gauge of the dashboard (`templates/dashboard.html`, `{% if recovery.bodyBattery %}`) and the "Body battery" stat of the iOS Overview (`RecoveryCard` in `ios/Headwind/Overview/OverviewView.swift`) never show.

  Calculate a readiness of 0–100 from the data that we have. Call it the readiness of Headwind, and never show it as a figure from Garmin.
  - [ ] **Inputs:** the HRV and the resting HR of that morning against the rolling baseline of the rider. An example is the mean and spread of the last 30 days, with a minimum of 14 days of data before it shows anything. Also use the sleep of last night against their usual sleep. The training load of the last few days is optional, after **Training metrics** above has one. The score is the distance from the baseline, thus it means the same for a person with an HRV of 30 or of 90.
  - [ ] **Each source against its own baseline:** the HRV of Apple is SDNN, and that of Garmin is RMSSD during the night (`hrv_kind`). Never mix the two in one baseline. Compare a day with Garmin HRV with the Garmin days, and an Apple day with the Apple days.
  - [ ] **Apple's HRV is the average of the full day** (`daily(.heartRateVariabilitySDNN, .discreteAverage, ...)` in `ios/Headwind/Health/HealthSync.swift`). Thus the figure of this morning is only a part of a day, and you cannot compare it with yesterday. Send the readings from the night (the Watch takes some during sleep), with the date of the morning, as for sleep (`HealthSync.nights`). Use a new metric, for example `hrv_sdnn_night_apple`.
  - [ ] **Where it shows:**
    - A Readiness column and chart on Recovery.
    - The gauge of the dashboard: the Body Battery of Garmin if there is one, or else readiness with its own label.
    - `latest_recovery` for `/api/v1` and the iOS Overview.
    - The recovery block of the AI coach (`services/context.py`).
    - An MQTT sensor adjacent to `garmin_body_battery` (`services/mqtt.py`).
  - [ ] **Explain it:** when you tap or point at the figure, it shows what changed it ("HRV 12% under your usual, slept 5.8 h against 6.7 h"). Then the user can understand the figure.
  - [ ] It also works for riders with Garmin, thus they can compare it with Body Battery. Decide if we show the two or only that of Garmin.
  - [ ] Tests: there is no figure with less than 14 days of data. A day with a low HRV and a short sleep has a lower score than a usual day. A Garmin day is not compared with the baseline of Apple.

- [ ] **Overnight vitals from Apple Health** (raised 2026-10-31). The Vitals app of Apple flags nights when these figures move from your usual ones, often before you feel ill. The app does not read them today. Thus each needs a new permission, as a new `HealthMetric` case or in the `objectTypes` of `.sleep`:
  - [ ] Read these figures:
    - The breathing rate during sleep (`respiratoryRate`, samples in the sleep of the night).
    - The change of wrist temperature (`appleSleepingWristTemperature`, a difference from the baseline of the person, Series 8 / Ultra and later).
    - The blood oxygen (`oxygenSaturation`, which not each Watch records).
    - Breathing disturbances (`appleSleepingBreathingDisturbances`, only iOS 18, thus behind `#available` while the deployment target is 17.0).
  - [ ] Save one figure for each night, with the date of the morning as for sleep, into `METRICS` with sensible ranges (breathing 5–40 per minute, wrist temperature −5 to +5 °C, SpO₂ 70–100 %).
  - [ ] Show them on Recovery as small charts adjacent to Sleep, only if there is data. Show the figure of each night against the 30-day range of the rider, with marks on the unusual ones, as Vitals does. Give the AI coach a line when one is out of range ("breathing rate high for you last night").
  - [ ] Garmin also has the breathing rate and SpO₂ (`get_respiration_data`, `get_spo2_data` in garminconnect). Decide if we sync those in `services/garmin.py`, thus the two sources fill the same charts.

- [ ] **Laps and intervals** — the activity page shows the laps of FIT files, after the sport-specific pages were added (`Activity.laps`). What is left: find interval efforts automatically, and read laps from TCX.
  - [ ] Read laps from TCX files (`parse_tcx` uses them only to add the time and the distance) and from GPX `<extensions>`. Activities that were imported before this have no laps. Only a new import of the file adds them, because the files are not kept.
  - [ ] Nordic and backcountry skiing get the simple page. Ski touring could show climbs and descents.

### Data and import

- [ ] **Apple Health export import.** Apple has no web API for Health. Apart from the Apple Health sync of the iPhone app (`services/health.py`), the only way is the `export.zip` from the Health app (profile picture, Export All Health Data). It contains `apple_health_export/export.xml` and `workout-routes/*.gpx`.

  Today, `upload()` (`routes/import_rides.py`) does not know this file and sends it to `_process_generic_zip`, which imports each route GPX by itself. The route files of Apple name no sport, and a file without a sport is a ride. Thus each run and walk would arrive as a ride, although `export.xml` has the sport. Headwind would ask about it only when the pace shows it (`services/sport_guess.py`).
  - [ ] **Find it:** in `upload()`, adjacent to the `activities.csv` check for a Strava export, send a zip with `apple_health_export/export.xml` to a new `services/apple_health.py`.
  - [ ] **Stream the XML:** `export.xml` is often 1–4 GB, which is more than the limit of `safe_zip_read` (`MAX_ACTIVITY_BYTES`, 200 MB). Use `iterparse` on `zf.open()`, and clear each element. Two passes are necessary, because the `<Record>`s come before the `<Workout>`s. The first pass gets the workouts. The second gets the heart-rate samples in their time windows (sorted, bisect) and the daily metrics. The file has its own DTD: refuse entity declarations (defusedxml, or examine the DOCTYPE).
  - [ ] **Sport:** map `workoutActivityType` (`HKWorkoutActivityTypeCycling`, ...) to `services/sports.py`:
    - Cycling is Ride, or VirtualRide when the `HKIndoorWorkout` metadata is 1.
    - Running, Walking, Hiking, Swimming, SurfingSports, PaddleSports, Rowing, the ski types, SkatingSports, Golf and Climbing go to the sport of that name.
    - TraditionalStrengthTraining / FunctionalStrengthTraining, HighIntensityIntervalTraining and Yoga go to the Strength, HIIT and Yoga sports.
    - All others are Other.
  - [ ] **The activity:** send the route GPX through the existing parser, and add a `heartrate` stream from the samples by time. Distance, energy, and average / max heart rate from `<WorkoutStatistics>` (or the older `totalDistance` / `totalEnergyBurned` attributes) replace the calculated figures, as `_keep_strava_figures` does. A workout without a route (strength, yoga, treadmill) is saved only from its summary, as `services/manual_activity.py` does. The dates in the export have their offset (`2024-05-01 07:15:22 +0100`), which gives `startDateLocal`.
  - [ ] **Id and source:** the export gives workouts no UUID. Thus the id is `ah_` and a hash of the UTC start, the workout type and `sourceName`. The iPhone app must build the same id from HealthKit. The source is `apple_health`, and "Apple Health" in `duplicates.source_label`. There is no link on the ride page (`services/origin.py`), because there is no page to open.
  - [ ] **Duplicates:** Health usually has copies from Garmin Connect, Strava, Zwift and the Watch app of Headwind.
    - Ignore workouts with Headwind as their `sourceName` (they already arrive as GPX uploads). All others go through `duplicates.find_duplicates`.
    - Make sure that `quality()` / `pick_winner` put an Apple copy below a Garmin FIT.
    - After the first pass, show the number for each source ("1,240 workouts: Workout 800, Garmin Connect 300, Strava 140"), each with a checkbox. Thus a Garmin user can leave out the copies.
  - [ ] **Again later:** use `reimport.fingerprint` for each workout, thus a newer export adds only what is new. Show the progress through `_event` / `_progress`, as the Strava export does. `MAX_ZIP_ENTRIES` (50,000, `services/limits.py`) is sufficient for some thousand routes. Compare it with a real export.
  - [ ] **Daily metrics into `BodyMetric`** (decided 2026-10-25), `source='apple_health'`, with the metric names of Apple: `steps_health`, `resting_hr_apple`, `hrv_sdnn_apple`, `sleep_hours_apple`, `active_kcal_apple`, `basal_kcal_apple`. The export has raw samples, and those of the iPhone overlap those of the Watch:
    - Add steps and energy for each source and day, and keep the largest source (as `_best_steps_for` does).
    - Sleep is the asleep stages (Core, Deep, REM, Unspecified, and the older Asleep), combined where they overlap. It does not include In Bed or Awake. Its date is the morning when it ends.
    - HRV is the average SDNN of the day. Never compare it with the RMSSD baseline of Garmin (`hrvBalanced`).
    - Add `steps_health` to `STEP_METRICS` (`services/mqtt.py`).
  - [ ] **One reader for the health data of the day,** for example `services/health_day.py`, which selects a source for each metric (a setting, with Garmin as the default). Change the code that reads `GarminDaily` directly: `services/context.py`, `ai.py`, `alcohol.py`, `calorie_adjust.py`, `mqtt.py`, `routes/nutrition.py`, `dashboard.py`, `api_v1.py`, `garmin_page.py`. A day with Apple data has no sleep score, body battery or stress, and each reader must accept this.
  - [ ] **Weight:** `bodyMass` readings into `WeightLog` with `source='apple_health'`, with pounds converted. Never replace a manual or Garmin weigh-in of the same day. Add the label to `SOURCE_LABELS` (`templates/nutrition_weight_graph.html`).
  - [ ] How far back: the same options as "How much of your past health data…" for Garmin (`templates/settings.html`).
  - [ ] Tests (`tests/test_apple_health_import.py`) on a small zip made by hand. Then try it with a real export on the local instance. The zip has:
    - A ride with a route and heart rate, and an indoor strength workout.
    - A workout from Headwind (ignored), and a Garmin copy of an existing ride (put aside).
    - An unknown type (Other).
    - Steps from an iPhone and a Watch that overlap, and a night of sleep from two sources.

- [ ] **Investigate other sources: Wahoo, Coros and the rest.** Activities arrive today from:
  - Garmin Connect (`services/garmin.py`, through the unofficial `garminconnect` login).
  - A Strava export (`_process_strava_export` in `routes/import_rides.py`).
  - Files (`.fit`, `.gpx`, `.tcx`, zips: `_process_single_file`).
  - The phone and Watch (`routes/api_v1.py`), and friends.

  A person with a Wahoo bike computer or a Coros watch (common with runners) must export files by hand or use Strava. Before we build a sync, find out what each one needs:
  - [ ] For each source, find out:
    - If the API is open, or only for partners with an approval. An app for each self-hosted instance is possibly not permitted.
    - If it uses an OAuth app or a personal key.
    - If it uses push or polling. Webhooks need an address that the service can use, which most instances do not have.
    - If it gives the original FIT file or only a summary, and how far back the history goes.
    - If health data (sleep, HRV, weight) is also available.
  - [ ] Examine Wahoo (the Cloud API: workouts and their FIT files), Coros, Polar (AccessLink), Suunto and Hammerhead Karoo. Also examine intervals.icu, which already gets data from most of these and has a personal API key. Thus one integration could be for more than one device.
  - [ ] If there is no usable API, examine the auto-export of each one (to Dropbox and equivalent services). The auto-import folder (`HEADWIND_IMPORT_DIR`, services/import_folder.py) can use that.
  - [ ] How a new source fits in: its own id prefix, as `garmin_` (and a link on the ride page in `services/origin.py`). It also needs the duplicate check for the same ride from Garmin or Strava (`services/duplicates.py`), and must find edits and deletions, as `services/garmin_changes.py` does for Garmin.
  - [ ] Write the results here, and select which one to build first.

- [ ] **Segment files: GPX and subscriptions** — segments go out as one file and come in from one (**Export or import** on the Segments page, `services/segment_file.py`). What is left:
  - [ ] Optionally offer GPX too, with one track for each segment, for use in other apps.
  - [ ] **Publish to GitHub and subscribe.** Thus subscribers stay up to date when the owner adds, removes and edits segments.
    - [ ] Publish: push the same file to a GitHub repo (or gist) when our segments change, with a token saved by `services/credentials.py`. Give each segment a stable ID in the file, thus Headwind can see the difference between an edit, a removal and a new segment.
    - [ ] Subscribe: this needs only the public URL of the file, and no GitHub account. Poll it from a background thread, as `_mqtt_heartbeat` does. Use ETag / `If-None-Match`, thus files without changes use no data.
    - [ ] Record where each subscribed segment came from (a source table and a source segment ID, as `friendId` / `sourceSegId` for friends). Apply additions, edits (examine the rides again when the shape changes) and removals (delete the segment and its efforts). Subscribed segments are read-only here. An unsubscribe removes them.
    - [ ] Do not trust the file: use the same checks as the file import, and limit the size and the number of segments. Keep the current segments if a download fails or the file cannot be read.
    - [ ] **Public segment repos that any person can subscribe to and submit to** (asked 2026-11-23). Then people can share segments publicly without paired instances and without a friend link. A repo has the segments of an area or a sport, not only those of one person. Give it an index and one file for each area. Thus a subscriber can select areas, and does not have to take the full repo. Settings → Segments lists the subscriptions by repo URL. The periodic loop of the worker syncs each one on a schedule (each day at first).
      - [ ] Submit from the UI: a **Submit to a public repo** button on the page of a segment opens a pull request with the file of the segment (GitHub API: fork, branch, commit, PR). It uses the GitHub token of the user. Without a token, it downloads the file and gives a link to the upload page of the repo. The maintainers of the repo review and merge, and subscribers get the segment at their next sync. Show the status of the submission (open, merged, closed) on the segment.
      - [ ] A GitHub Action in the repo examines each pull request with the same checks as the import: a valid shape, size limits, and no near-duplicate of a segment for the same sport. Then the maintainers only decide if it is a good segment. Publish the check program and a template repo, thus any person can start one.
      - [ ] Privacy: the line of a segment becomes public, and the pull request has the GitHub name of the user. Tell the user this before they submit. Show a warning (or refuse) if the segment starts or ends near home or in a **Privacy zone**.
      - [ ] Any sport: the file has the sport of the segment, and a subscriber can take only their sports.

- [ ] **Offer the re-import review for files whose id changed.** A second import of a Strava export, a zip or a file compares it with the saved data (`services/reimport.py`). File imports (not Strava) take their id from the start time and the distance. Thus a file that Headwind now reads differently gets a new id, and the duplicate check processes it (it keeps the better recording). Match those files only by the start time, to offer the same review.

- [ ] **Faster imports and segment rescans.** This was measured on the test data (200 activities from the Strava export that were already saved).
  - 97 of 99 s were used to read the files: 86 in the FIT decoder and 10 in gpxpy. The comparison and the save use less than 3 s.
  - That was with fitparse. fitdecode replaced it later, and needs approximately 40% less time to read a FIT file (`docs/FIT-DECODERS.md`). To read the files is still the largest part of an import.
  - Headwind already ignores files that cannot give new data (`ImportSeen`, `reimport.unchanged`).
  - One Gunicorn worker and the GIL keep the Python code of the app on one core, and a Pi has four.

  Measure first, and do this only if imports are slow on real data.
  - [ ] **Strava export import.** `_process_strava_export` (`routes/import_rides.py`) processes one row at a time on the import thread. The sequence is `safe_zip_read`, `safe_gunzip`, `parse_activity_file` (`fitdecode` / `gpxpy` / `parse_tcx`), then `_insert`, `save_best_efforts` and the duplicate check. Read the files ahead in a `ProcessPoolExecutor` (bytes in, the `act` dict out). Keep each database write on the import thread in the sequence of the files, thus the single writer of SQLite and the progress events do not change. `services/photos.py` saves photos again with Pillow, which releases the GIL. A thread pool is possibly sufficient there.
  - [ ] **Full segment rescan.** `scan_all_activities` (`services/segments.py`) runs `scan_activity_against_segments` for each candidate in sequence (24 s on the synthetic history). Divide the `todo` activities between processes. The matching (`match_segment`, `match_segment_close`) returns efforts, and the main process writes them and runs `_refresh_prs`. This uses all cores. It is not useful for a single new segment (1-3 s) or for `scan_new_ride`.
  - [ ] Keep the pool in the job and not in the setup of the Gunicorn worker, thus the background threads still run one time. Calculate its size from `os.cpu_count()` with a limit. Keep a version with one process for `python app.py` and the tests. Measure the import of a real export on the Pi before and after. The import now runs in the worker process (`routes/import_rides._import_job`), thus the pool goes there.
  - [ ] **Measure on real data.** The performance work of 2026-10 was measured on a synthetic history of 1.4 GB. Measure the same pages on a copy of a real one (for example, from the Pi), to find what the synthetic one does not have (friend riders, Garmin health days, a large food log).

### Activities and stats

- [ ] **Same route: what is left.** `services/matched.py` and the Same route card of the activity page are done.
  - [ ] The rank uses only the moving time. A route that matches at ±12% could use the speed. A "fair" comparison could include the wind (`weatherWindRel` shows but is not used).
  - [ ] Pedal rides and e-bike rides of one commute stay apart, as segment PRs do. Offer to show the two in one chart, with a mark for each.

- [ ] **GPS drift in open-water swim best times.** Drift below 2.5 m/s (`CEILING_MPS`, `services/best_efforts.py`) still counts. The 7 open-water swims with GPS in the test data do not support a lower limit. Down to 1.8 m/s, no best 100 m changes. A limit of 1.2 m/s, which is slower than the best 100 m of the same swimmer in a pool, changes 5 of the 7. Examine this again with swims from a faster swimmer.

### Friends

- [ ] **Merge two segments by hand** (left from **Keep friends' segments**, which is built: refer to the changelog). Headwind combines two copies of one segment when `services/segments.same_segment` finds that they are the same (`services/segment_sources.py`). **Not the same** divides a wrong result again. Possibly add **Merge with...** on the page of a segment. It is for two that the test calls different but that you know are one (for example, a friend drew it longer, or with a different finish line). `segment_sources.merge_into` moves the sources, race links and efforts. The source must stay merged at the next sync, which it does, because its line is found by its source.

- [ ] **Friend codes: what is left.** One-time codes and QR codes are done (`services/friend_codes.py`, the Friends page and the iPhone app). The two show when a code runs out, and make a new one.
  - [ ] Remove `token` from the reply of `POST /api/v1/friends/tokens` (`routes/api_v1.friend_token`). It is always empty, and only iPhone apps from before phone API 23 need the key. Do this after no person has one of those apps.
  - [ ] Add "Scan QR code" to Add a Friend on the web (the camera in the browser, through `BarcodeDetector` or a small JS decoder). Today, the web accepts only a pasted code. Safari and Firefox have no `BarcodeDetector`.
  - [ ] The Android app: make a code, with its **Out now** and **Photos** checkboxes (`out_now` and `photos` on `POST /api/v1/friends/tokens`). Show when it runs out (`expires_in`) and offer a new one (`POST /api/v1/friends/tokens/<id>/code`), as `ShareWithFriendView.swift` does. Also add a friend from a code.

### Routes and maps

- [ ] **Zwift: routes and a world filter.** Headwind matches a virtual ride to its Zwift world and draws it on the map of that world (`services/zwift.py`). The heatmap does not show Zwift rides at first.
  - [ ] Show the route on the ride page, if it can be found. The `routes.js` of zwift-data has the world, distance and climb of each route, and ZwiftMap matches a ride to a route by its track.

- [ ] **Route planner: make it work, then show it again** (hidden 2026-11-20). Its sidebar link is in a Jinja comment in `templates/base.html`. Its README section and screenshot (`docs/screenshots/route-planner.jpg`) were removed. The page still works at `/planner` (`routes/route_builder.py`, `templates/route_builder.html`). Today, it draws straight lines between waypoints and exports them as a GPX `<rte>`.
  - [ ] Roads: `routes/route_builder.py` only measures the straight (haversine) distance between waypoints. Use a self-hosted BRouter (cycling profiles, runs on a Pi), with profiles for foot and bike.
  - [ ] A BRouter profile for each sport, selected by the `sportType` of the route (discussed 2026-11-28).
    - Bikes have standard profiles: `fastbike` or `fastbike-lowtraffic` for road, `trekking` or `safety` for touring, and community profiles for gravel and MTB. Hikes and trail runs have `hiking-mountain`. There is no standard profile for runs. Write our own, and put it into the BRouter container.
    - **Road run** prefers parks, paths along rivers and quiet streets. It avoids busy roads and uses steps. It does not have the hill penalties of the bike profiles.
    - **Trail run** prefers unpaved paths.
    - First find out which profiles the current BRouter release has. A `river` profile is possibly applicable to kayaks. Open water stays drawn by hand.
    - The time estimate of BRouter is for bikes. Thus, for runs and walks, take only the line, distance and climb from it. The time comes from the recent pace of the rider (`services/route_time.py`, which gives the page of each route its predicted time).
  - [ ] An elevation profile for a route of waypoints. A route with a track has one (`drawProfile` in `templates/route_builder.html`), from its own heights. Waypoints have none until the GPX export gets them (`_fetch_elevation_m`, Open-Meteo).
  - [ ] Edit a saved route from the Routes page (asked 2026-11-22: the Routes page was released without it, and this comes next). An **Edit** button on the page of the route (`templates/route.html`) opens the route in the planner. Today, **Edit as a copy** in the planner changes a track into waypoints and saves a new route, and does not change the original.
  - [ ] Then put back the sidebar link. Also put back the **Route planner** section of the README, its screenshot in Screenshots, and "route planner" in the line on map types.

### iPhone and Watch

- [ ] **Smart trainers on the iPhone, and what is left of the sensors.** Bluetooth LE sensors are done on the iPhone (`Headwind/Sensors/`, `Shared/GATT.swift`: Cycling Power, Speed and Cadence, Heart Rate, Fitness Machine) and on the Watch (`cyclingPower` / `cyclingCadence` of HealthKit). Power and cadence go up in the GPX, which `parse_gpx` already reads. iPhones and the Watch have no ANT+.
  - [ ] Add byte strings from real sensors to the parser tests (log `characteristic.value` in `SensorManager`), because devices send different optional fields.
  - [ ] Use a wheel sensor to compare the GPS distance in a tunnel. Keep the wheel circumference for each bike on the server (it is on the phone now).
  - [ ] The power on each point is the 3 s average, and not the latest reading as on the Watch. The GPX is smoother, but the best powers for 1 s and 5 s on the server are a little lower. If that is important, add the latest reading to `SensorReadings` for the points.
  - [ ] Turbo trainer: an indoor ride without GPS, with distance and speed from the trainer or a speed sensor. The mode with only a timer is done (`Sport.indoorRide`, uploaded to `/api/v1/activities` as `VirtualRide`). Later, ERG mode: set a target power through the Fitness Machine control point.
    - [ ] **An indoor ride with its data:** record the power, cadence, speed and distance of the trainer (Indoor Bike Data) each second. With readings, it goes up as a file, and not as only a session. A GPX without locations cannot contain them. Thus write a TCX or a FIT file, and post it to `POST /api/v1/activities` as `VirtualRide`. The TCX has `<Trackpoint>` with time, distance, cadence and heart rate, and power in the ActivityExtension `<Watts>`, which `parse_tcx` reads. Make sure that the server keeps it as indoor (no weather, no map, its own best times: `services/sports.is_virtual`).
    - [ ] **Smart-trainer control (Fitness Machine Control Point, 0x2AD9):**
      - Request control (op code 0x00) and start (0x07). Wait for the indication of each write (0x80 with the op code and a result) before the next one.
      - **ERG mode:** set the target power (0x05, watts as signed 16-bit), which the trainer keeps at any cadence.
      - **Resistance:** set the target resistance level (0x04).
      - **Simulation:** indoor bike simulation parameters (0x11: wind speed, grade in 0.01 %, rolling resistance, wind resistance), to ride the gradients of a route.
      - First read Fitness Machine Feature (0x2ACC) and Supported Power / Resistance Range (0x2AD8 / 0x2AD6). Offer only what the trainer supports.
      - Stop or reset (0x08 / 0x01) at Finish. If the connection is lost, go back to the free-ride mode of the trainer.
    - [ ] **Controls on the Record screen** for an indoor ride with a trainer: an ERG target with + and − (in steps of 5 W or 10 W), a resistance level, or a grade. The user can change it during the recording, and a pause keeps it.
    - [ ] **Workouts later:** a structured session (warm-up, intervals at a part of FTP, cool-down) that controls ERG step by step. The FTP comes from the server. It has none yet: add one to the profile of the rider, or estimate it from the best 20-minute power (`services/best_efforts.py`).
    - [ ] **Older trainers** from before Fitness Machine (the service of Wahoo, Tacx FE-C through BLE) are not supported. If a trainer offers neither, tell the user on the Sensors screen. Do not support them only in part.
  - [ ] A ride with a bike computer too: if a Garmin Edge records the same ride, the server keeps one copy (`services/duplicates.py`). `duplicates.quality` already gives points for "has power". Make sure that the copy of the phone is kept when only it has power, and add a test.

- [ ] **Food logging in the iPhone app: what is left** (`ios/Headwind/Food/`; built 2026-12-24, CHANGELOG, Unreleased).
  - [ ] **Scan a real barcode on a real phone.** The simulator has no camera, thus only a typed barcode was tried. Try an EAN-13, an EAN-8, and a US one (UPC-A). iOS reads a UPC-A as an EAN-13 with a 0 at the front. Thus it does not find a correction that was saved from the web with the 12 digits. Also refuse the permission for the camera.

- [ ] **A Watch complication** that opens the Watch app to start a recording, and possibly shows the calories of the day or the time of the week. The iPhone has its widgets (`ios/HeadwindWidgets/FiguresWidgets.swift`). `ios/Shared/WidgetFigures.swift` calculates what they show, and is also compiled into the Watch app. The Watch needs its own widget extension. It also needs an App Group in its entitlements to share the token of the Watch (`KeychainPairingStore` of `PhoneLink`, `group: nil` today), as the iPhone does.

- [ ] **Suggest the ride's own photos in the app.** Offer the photos that were taken between the start and the end of the activity. This needs read access to the photo library (PhotosPicker needs none). Thus ask only when the user sets this function to on.

- [ ] **Road roughness: record phone sensors on the iPhone, then show the map again** (hidden 2026-11-20). The Roughness map (`/roughness`, `routes/roughness.py`, `services/roughness.py`, `templates/roughness.html`) uses recordings from phone sensors (`ActivitySensor`). Only the Android app of upstream sent these, and it no longer works with this server. Thus the map is empty, and tells the user that no current app records the data yet. Its sidebar link is in a Jinja comment in `templates/base.html`, and "road roughness" was removed from the README line on map types.
  - [ ] Record the motion of the phone in the iPhone app during a recording of any sport, or in a "sensors only" mode adjacent to a Garmin Edge. Record shake (`rough`, `peak`), `gyro` and `tilt` from CoreMotion, and `press` from `CMAltimeter`, one time each second, with location and speed. Nothing in `ios/` uses CoreMotion today.
  - [ ] Upload it to `POST /api/v1/sensors` in the sidecar format that `services/sensors.py` reads (`client_id`, `fields` from `FIELDS`, `rows`, `mount`, `device`, `sensors_only`). Then the server attaches it to the activity that it overlaps. It shows on the phone sensor charts of the activity page, as the data of Android does.
  - [ ] Then put back the sidebar link, and "road roughness" in the README line on map types.

- [ ] **Light mode in the iPhone app.** The web follows the device (Settings → Display → Appearance).
  - [ ] iOS: the app already uses system colours (`Color(.systemGroupedBackground)`, `.secondarySystemGroupedBackground`, `.regularMaterial`) and never sets a scheme. Thus it should already follow the light/dark setting of the iPhone.
    - Look at each screen in light mode (Today, Overview, Record, Pairing).
    - If the orange is too strong on black, give `AccentColor.colorset` a variant for dark mode.
    - Add an Auto / Light / Dark selection in the app (`.preferredColorScheme`, `nil` for Auto). It could come from the Appearance setting of the server.
  - [ ] watchOS has no light mode, thus the Watch app (`ios/HeadwindWatch`) stays dark. Only make sure that the accent and status colours (`.accentColor`, `.yellow`, `.green` in `HeadwindWatchApp.swift`) are easy to read on black and in always-on (dim) mode.

### Android

- [ ] **An Android and Wear OS app of this project's own, kept at feature parity with the iPhone and Watch apps** (asked 2026-11-23; parity and Wear OS asked 2026-11-24). It was started on 2026-12-17 in `android/`. Refer to `android/README.md`, which has the table of functions against the iPhone app. It is a Kotlin and Jetpack Compose app on the same phone API, thus the server needs nothing new. It does this now:
  - It pairs by QR code (the code scanner of Google), by a `headwind://pair` link, or with typed details. It keeps the token encrypted with an Android Keystore key (`core/PairingStore.kt`). A revoked token sends it back to pairing.
  - It lists all activities, in pages, with a search, and filters by sport and owner (`ui/ActivitiesScreen.kt`).
  - Settings has the server, athlete, units and Unpair.
  - Its unit tests read the fixtures of the iPhone app (`ios/HeadwindTests/Fixtures`).
  - The phone sensor sidecars of the server (`POST /api/v1/sensors`, `services/sensors.py`, the Roughness map) are left from the app of upstream, for this app to use.

  **Decided 2026-12-17:** native Kotlin with Jetpack Compose (a port of each iPhone screen), in `android/` adjacent to `ios/`. The phone has minSdk 28 (Android 9), and Wear OS has minSdk 30 (Wear OS 3). It is first released as APK files on GitHub Releases, and then on Google Play if it is popular.
  - [ ] **The app ID waits for the new app name** (refer to **Rename the project before going public** below Public release). `applicationId` in `android/app/build.gradle.kts` is temporary (`io.github.atombrake.headwind`, the bundle ID of the iPhone app). The `namespace` of the code does not have to change. Set the real ID before the first APK goes to any person. A later change makes a different app: people would lose their recordings and pairing, and could not update.
  - [ ] **A release signing key, made one time, with a backup outside the repo** (`*.jks` and `keystore.properties` are in `android/.gitignore`). Each APK must have the same key, or updates do not install on top of the old one. Google Play can continue to use it (Play App Signing with your own key), thus APK users can change to the Play version without a new installation. Also decide:
    - How APK users learn about updates. The app could check the releases of this repo, as the update check of the server does, or they could use Obtainium.
    - A workflow that builds the APK and attaches it to each release.
  - [ ] **An activity's page**, from `GET /api/v1/activities/<id>` (`ios/Headwind/Activities/ActivityDetailView.swift`). It has the map (for a Zwift ride, on its Zwift world, `/zwift/<slug>.png`), stats, charts, segments, photos (add, delete, reorder, caption, `ActivityPhotos.swift`) and delete. That of a friend is read-only. First select a map library (osmdroid or MapLibre, with the same tiles as the web). A tap on a row in the list opens it. On a tablet or an unfolded phone, the list and the page are adjacent, as with `NavigationSplitView` on the iPhone. Written 2026-12-19 (22df38c). It stays open until it was tried on a device (**Tests on a device** below).
  - [ ] **Today** (`GET /api/v1/today`, `ios/Headwind/Today/TodayView.swift`): the calories ring, macros, water, steps, goals and challenges. It also has weight and the weight trend (`GET /api/v1/weight`), the food diary, and the other activities of the day. It hides what is off in Settings → Features and sports, as the iPhone does (`Session.isOn` is already ported). Written 2026-12-19 (22df38c). It stays open until it was tried on a device (**Tests on a device** below).
  - [ ] **Food logging**, as in the iPhone app (`ios/Headwind/Food/`), only while Nutrition is on and the `api` of `/ping` is 19 or more (`PingInfo.canLogFood`):
    - From Today, add a food to a meal (`meals` in `/today`) from Recent, Go-Tos, Recipes and My Foods (`GET /nutrition/api/recent?meal_type=`, `/favourites`, `/saved-meals`, `/my-foods`). You can also use a search (`/search`), a barcode (`/lookup/<barcode>`, with the code scanner of Google), or type it in.
    - The serving and the quantity: `Serving` in `Food.swift` has the calculations, and `FoodTests` has the cases.
    - Water with a tap and Undo (`/water`, `last_water` in `/today`).
    - Change an entry (`POST /log` with its `id`, each field) or delete it, with Undo.
    - Each change goes through a queue on the phone (`FoodDiary.swift`), with a `client_id` that is the same at each try. Thus a change that was made offline, or with a lost reply, is logged one time. Only the `{"error"}` of Headwind removes one. `FoodDiaryTests` has the cases to port.
  - [ ] **The rest of the food diary,** after food logging, as in the iPhone app, only while Nutrition is on and the `api` of `/ping` is 24 or more (`PingInfo.hasWholeDiary`):
    - **Other days:** `GET /api/v1/today?date=YYYY-MM-DD` gives the diary of a different day, to tomorrow at the latest (`DiaryDay.swift`). Its steps, workouts, goals and challenges are null. Each change in the queue keeps its day, and goes to that day also if it is sent late.
    - **Copy yd** (`POST /nutrition/api/copy-day` with `from_date`, `to_date`, `meal_type` and `client_id`), through the queue. The `count` of the reply is 0 when there was nothing to copy. Also **Save as meal** (`POST /saved-meals`).
    - **Drink:** the presets (`drinks`) and `kcal_per_unit` come in `/today`. `DrinkEntry` has the calculations, and `FoodCardTests` has the cases.
    - **Edit nutrition** (`POST /food-nutrition`) and **Update photo** (`GET /image-search`, `POST /food-image`) on the card of a food (`FoodShelf.swift`, `FoodPhotoSheet.swift`).
    - **My Foods:** make, edit and delete them (`/my-foods`, `/my-foods/<id>`). Delete Go-Tos and saved meals. Build a meal from ingredients (`BuildMealView.swift`). `POST /my-foods` and `/saved-meals` take a `client_id`: keep it until there is a reply, thus a second try does not make two.
  - [ ] **A meal from photos or a description,** after food logging, as in the iPhone app (`ios/Headwind/Food/MealPhotoView.swift`), while the `api` of `/ping` is 22 or more (`PingInfo.canEstimateMeal`):
    - Send a maximum of 4 photos from the camera or the library, or none, with a typed or dictated note, to `POST /nutrition/api/estimate-meal`. The form fields are `photo`, repeated, and `hint`. Permit 5 minutes.
    - Then show the review of the web. `MealReview` in `MealEstimate.swift` has the calculations, and `MealEstimateTests` has the cases, which come from the code of the web page.
    - Log it through the queue as one change to `POST /nutrition/api/log-batch` with its `client_id`.
    - If the `ai` of `/ping` is false, tell the user that no AI provider is set up.
    - The photos and the note stay on the phone (`MealDraft.swift`) until the user logs or clears them.
  - [ ] **Overview** (`GET /api/v1/overview`, `ios/Headwind/Overview/OverviewView.swift`): a card for each sport group for week, month, year and all time, the 12-week chart, and the latest recovery. Written 2026-12-19 (22df38c). It stays open until it was tried on a device (**Tests on a device** below).
  - [ ] **Record** (`ios/Headwind/Record/`, `ios/Shared/RideTracker.swift`, `RideJournal.swift`, `Uploader.swift`):
    - Any sport that the phone records (`Sport.kt` is ported), with GPS in a foreground service while the screen is off.
    - A journal that stays if the system stops the app, and the bike picker.
    - The upload to `POST /api/v1/activities` with its `client_id`, and the list of recordings with their upload status and photos.
    - Posts to `/api/v1/live` each 15 s.
    - It needs the permissions for location and notifications. Ask for them at the first recording.
  - [ ] **Home Screen widgets, as the iPhone's** (`ios/HeadwindWidgets/FiguresWidgets.swift`):
    - They show the calories and water of today (`GET /api/v1/today`), and the totals of the week by sport (`GET /api/v1/overview`, `totals.week` and `periods.week.label`).
    - Use Jetpack Glance. WorkManager updates them, and the app also does when it loaded newer figures.
    - `ios/Shared/WidgetFigures.swift` has the rules, and `WidgetTests` has the cases: the units of the server and Nutrition off (`/ping`), and the last figures with their time when the server is not available. There is also a message when the phone is unpaired, revoked or has no data yet.
    - The app and its widgets are one process on Android, thus the token does not need to be shared (`core/PairingStore.kt`).
  - [ ] **Start a recording from outside the app,** after Record, as the Action button, Siri and Shortcuts of the iPhone do (`ios/Headwind/Record/RecordingStarter.swift` has the rules, and `RecordingStarterTests` has the cases). Use app shortcuts for the sports on a long press of the icon, a Quick Settings tile, and Google Assistant (`shortcuts.xml` with the `START_EXERCISE` capability). It opens the app and starts the selected sport. It never replaces a current recording, and the user stops the recording in the app.
  - [ ] **Bluetooth sensors** (`ios/Shared/GATT.swift`, `SensorReadings.swift`): heart rate, power, cadence, speed and trainers. Pair them from Settings, with battery and wheel size.
  - [ ] **The live tracking link and Contacts** (`POST`/`DELETE /api/v1/live/share`, `ios/Headwind/Record/LiveShareController.swift`). The contacts use `/api/v1/contacts`, with the `safety_alerts` of each contact, and `PUT /api/v1/contacts/safety` for the time of the alert (`ios/Headwind/Settings/ContactsView.swift`). In place of the Live Activity of the iPhone, show a constant notification during the recording.
  - [ ] **Share on a saved route.** An activity has it (`ui/ShareTrackScreen.kt`), but the app shows no routes yet. When Record brings the route picker (`GET /api/v1/routes`, `ios/Headwind/Record/RouteViews.swift`), give each route **Share** there too. The screen needs a kind adjacent to the id (`shares/route/<id>`), a title for a route, and the name of the route as the first name (`name` in the reply).
  - [ ] **Friends**: make a code for a friend, and add one from a code or a `headwind://friend` link (`POST /api/v1/friends/tokens`, `/friends/probe`, `/friends`). The Whose picker in Activities is built.
  - [ ] **Health Connect** for the function that Apple Health has on the iPhone (`ios/Headwind/Health/HealthSync.swift`): steps, resting heart rate, HRV, sleep, weight and the workouts of other apps. It uses the same health endpoints, and Settings has what to send and how far back.
  - [ ] **A log, and Export logs in Settings,** as in the iPhone app (`ios/Shared/AppLog.swift`, `ios/Headwind/Settings/LogsSection.swift`; "Logs" in `ios/README.md`).
    - It has a category for each of sync, recording, sensors, upload, live sharing and the watch link.
    - It writes to logcat and to a file with a size limit in the private storage of the app, because an app cannot depend on logcat for its earlier runs. The user shares it as one text file with the versions of the app and Android.
    - Port its rule too. A line takes only counts, seconds, the start of an id, the words of the app, and the kind and code of an error. It never takes a string. Thus no token, link, friend code, location, health figure or server address gets in (`AppLogTests`, `tests/test_app_logging.py`).
    - Wear OS sends its log to the phone, as the Watch does.
  - [ ] **Moving to the server's new address** (`PingInfo.serverUrl`, `Session.movedServer` and the prompt in `ios/Headwind/App/HeadwindApp.swift`).
  - [ ] **Wear OS, to match the Watch app** (`ios/HeadwindWatch/`): start and record a sport on the watch with its own heart rate, and sync recordings through the phone or upload them itself. It has the controls page and the figures page, and starts a live link from the watch. Use Health Services for the workout, and the Data Layer API for the phone link.
  - [ ] **Tests on a device:**
    - Compose UI tests (pair, list, search) as the `HeadwindUITests` of the iPhone, which run on the emulator against a test server.
    - A try on a real phone: the code scanner, the camera that opens a pairing link, and the Keystore after a restart.
    - Then the screens that were written but never ran, with real data: the page of an activity (the osmdroid map, a Zwift world, and photo add, reorder, caption and delete), Today, the weight trend and Overview. Then mark their entries above as done, and remove *untried* from the table in `android/README.md`.
  - [ ] **Photos and videos on the map.** The iPhone shows the photos and videos of an activity as pins on its map, and can place one by hand. A pin is a thumbnail, or a ▶ for a video, and opens it. The code is `PhotoPin` and `PlacePhotoSheet` in `ios/Headwind/Activities/ActivityPhotos.swift`, and `PATCH /api/v1/activities/<id>/photos/<pid>` with `lat` and `lng`. Android lists them (`ActivityDetailScreen.kt`) without pins, and cannot place one.
  - [ ] **Keep it at parity.** Each iPhone or Watch function gets its Android or Wear OS equivalent in the same change, or a TODO entry. Each **iPhone and Watch** entry here also tells you what Android needs. Keep the table in `android/README.md` up to date.
  - [ ] When it is released, add it to the README.

## Someday

- [ ] **The fold APIs on iPhone Duo, once the SDK has them.** Use reserved regions (`reservedRegions(kind:)` on `GeometryProxy`, `.division` while the phone is half folded) for the views that draw themselves (the overlay of the Record map, `CardColumns`). Then nothing is on the fold. Use `ArrangementView` for the list and the detail of Activities. This is only in the iOS 27.1 SDK (shown in the Tech Talks of Apple, not yet in a released Xcode). Compare the names with the Xcode 27.1 beta. Also necessary then: iPhone Duo screenshots for the App Store (outer 1398×2034, inner 2007×2853).

- [ ] **Trailforks trail routing** for off-road routes. The API of Trailforks needs an app key that Trailforks approves. Thus request one before you build anything.
  - [ ] Search the trails of Trailforks and import them into the planner (`routes/route_builder.py`). Then build a route that connects them. It is saved and exported as GPX, as any planned route.
  - [ ] Make a segment from an imported trail. Then Headwind matches activities to it, and it gets a leaderboard as any other segment (`services/segments.py`).
  - [ ] The planner in the iPhone app, on the same server routes, and not a different planner (the `/api/v1/routes` endpoints exist, to follow a route).

- [ ] **Peer-to-peer kudos and comments** between linked instances. (The existing `routes/kudos.py` is the AI coach, not social kudos.)

- [ ] **Videos beyond a Strava export's.** Videos come only from a Strava export (`photos.save_video`, as Strava made them, without a thumbnail). What is left: add one from the activity page or the app. This needs a size limit, and a check that it is H.264, because there is no encoder in the image. A frame for the tile and the map pin would also need one (PyAV or ffmpeg).

- [ ] **Remove the notice of leftover athletes, a few releases after `1.0.0`.** Do it after all users who upgraded with more than one athlete had time to move them out (CHANGELOG, Unreleased).
  - Remove the notice on the profile of the owner, its badge, the dashboard card and the warning at the start.
  - Remove the page of the leftover athlete (`leftover` in `rider.html`), `whose.leftovers` and `whose.hide_leftovers`.
  - Remove **Move to their own Headwind** with `services/athlete_move.py`, if nothing else uses it.
  - Keep `whose.shown`, or decide what occurs with a leftover athlete that is found then. Headwind can delete it at the start after a backup, or refuse to start with a message. An upstream database with more than one rider still makes leftover athletes.
  - Change the README to agree: **Moving an athlete to a Headwind of their own**, **Several riders?** below **Moving from the original Headwind**, and the paused codes below **Friends (peer-to-peer)**.

- [ ] **ActivityPub federation**, thus Headwind can communicate with the Fediverse, and not only with other Headwinds.

## Not doing

We decided not to do these, for the reasons below. Thus do not examine them again.

- **Several people on one instance: logins, roles, several local athletes.** The one supported way to run Headwind for more than one person is one container each, linked as friends (decided 2026-12-05; on hold from 2026-11-28).
  - Logins, roles and a limit by user on each page and API would put a privacy check on more than 300 routes. Garmin accounts for each user, exports and a merge of two instances would also be necessary.
  - Separate containers give each person their own data, login, Garmin account and backups without this work.
  - The mode with more than one local athlete is also removed (CHANGELOG, Unreleased). The plan in stages (`docs/MULTI-USER-PLAN.md`, deleted 2026-12-05) is in the git history. What was built for it stays: `services/whose.py`, background work that gets its rider, and `RiderSettings`.
- **Garmin's official sign-in.** Its OAuth (the Connect Developer Program) is only for businesses. It pushes data to a public HTTPS address on each server, thus it is not applicable to a self-hosted app (decided 2026-10-20). Headwind signs in through garminconnect and keeps only its tokens.
- **Rewriting the server in another language** (Go, Rust, TypeScript). The libraries that it needs are for Python: garminconnect (nothing else signs in to Garmin in this way), fitdecode, gpxpy. Python runs on a Pi and in Docker Desktop, and a rewrite would end the PRs to upstream. The slow parts are the FIT decoder and calculations on streams in Python. **Faster imports and segment rescans** and numpy (**Training metrics**) are the solution for these (architecture review, 2026-11-01).
- **Postgres or another database server.** SQLite is one file for a backup, needs no setup, runs on a Pi, and is sufficient for a household or a club. It permits only one writer at a time. The background worker (`services/worker.py`) is the solution for this, and not a server (2026-11-01).
- **An ORM (SQLAlchemy).** We would have to move tens of thousands of lines of SQL for a small advantage. One place decides whose data a request is about (`services/whose.py`), and migrations are numbered steps (`database.STEPS`) (2026-11-01).
- **An async framework (FastAPI, Quart).** The slow parts use the CPU (they decode files) and do not wait for the network. Thus async would not make them faster (2026-11-01).
- **A front-end framework or build step** (React and equivalent). Pages that the server renders are correct for a self-hosted app. Page scripts move to `static/js` as ES modules (**Web assets: serve the libraries locally, cache and compress**) (2026-11-01).
- **Replacing the Swift apps with a cross-platform one** (Flutter, React Native). HealthKit, the Bluetooth sensors and the Watch need native code (2026-11-01).
- **OS Leisure maps.** The OS Maps API publishes them only in British National Grid (EPSG:27700), and their useful zooms (6-9) are Premium. Each map here is Web Mercator. Leisure would need Proj4Leaflet and its own map in 27700. Headwind uses OS Outdoor in 3857, only on the OpenData zooms.
