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
  - [ ] **Examine the newest beta on the live server** (`1.0.0-beta.3` from 2026-12-22, when this was written). Pull `:beta` on the live server. Then make sure that **Check for update** has a link to the Release.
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
    - Done 2026-12-25: `SECURITY.md`, `CONTRIBUTING.md`, and the security notes in `docs/PRIVACY-AND-SECURITY.md`, compared with the code. The bug report form asks for the version and the channel. `tests.yml` also runs on a pull request from a fork.
    - **Supported versions** in `SECURITY.md`, which names only the newest beta. Add the stable release.
  - [ ] **Then release** `1.0.0` from the tested beta. Follow `docs/RELEASING.md` exactly, and correct the document where it is wrong.

### Housekeeping

- [ ] **Do not ask for an OpenAI key when no AI is set up** (Tom, 2026-12-27). Headwind also supports Claude and a local Ollama, but the message names only OpenAI. For example, the **AI Coach** page shows "Add an OpenAI API key in Settings to analyse new activities automatically."
  - **The cause:** `missing_key_message` in `services/ai.py` writes all of these messages. If `aiProvider` in Settings is empty, the function uses OpenAI. The form in **Settings → AI** also starts with OpenAI selected. Thus a saved `openai` with no key does not show that the athlete selected OpenAI.
  - **Where it shows:** the AI Coach page (`routes/ai_page.py`), the training plans (`routes/training.py`, `services/training_plan.py`), the analysis of an activity (`generate_analysis` in `services/ai.py`), and meals and screenshots (`services/food_vision.py`). The two apps show the same text when `/api/v1` returns it as an error.
  - [ ] **Change the text** in `missing_key_message`, so that it names no provider unless the athlete selected Claude. For example: "Set up an AI provider in Settings → AI to get a training plan." The iPhone and Android apps already say "no AI provider" for meals. If possible, make **Settings → AI** a link on the web pages.
  - [ ] **Change the tests** that look for "API key in Settings": `tests/test_auto_analyse.py` and `tests/test_food_logging_api.py`. Add a test for a server with no provider, and for OpenAI and Claude with no key.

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
  - [ ] **Retake them before each release** (the screenshots), and look at each one before you commit: step 4 of **Before every release** in `docs/RELEASING.md`. `scripts/release.py` refuses a release without it. Add a shot to `SHOTS` for each new page.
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

- [ ] **On a phone, the map buttons cover the filters of the Heatmap.** `#mapOverlay` (`templates/heatmap.html`) is at the top right and is almost as wide as a phone. The zoom and map type buttons are at the top left (`static/js/heatmap.js`), above the filters. They cover "All Time", "30 Days" and the start date, as `docs/screenshots/m-heatmap.jpg` shows. Put the buttons below the filters on a narrow screen, or let the athlete fold the filters.

- [ ] **The Heatmap opens zoomed in on a place that is not the usual area** (Tom, 2027-01-01). For Tom, it opens in the Middle East. It also did this in the last days of December, so the start of a new year is not the cause. The page starts with **This Year** (the last line of `static/js/heatmap.js`), and `loadRange` fits the map to all the tracks of that period (`fitNext`).
  - [ ] **Find the cause first.** Note the map type, the number of activities in the panel, and if the panel says "Headwind still examines". Examine these causes:
    - **The OS Outdoor (GB) map and one activity far away.** This map cannot zoom out below level 7 (`minZoom` in `static/js/maps.js`). In a test on 2027-01-01 with tracks in England and one in south-east Asia, the map opened at level 7 in the Middle East, with no tracks in view. The other map types opened at level 4, with all the tracks in view.
    - **Only some tracks were ready.** While Headwind corrects activities after an update, the page shows the tracks that are ready and fits the map to them (`fill_for_page` in `services/tracks.py`).
    - **An incorrect position, or a virtual activity that has a different sport.** **Zwift → Leave out** uses only the name of the sport (`virtual_sql` in `services/sports.py`).
  - [ ] Open on the area with the most activities, for all sports, and not on the middle of all the tracks. Keep a button that shows all the tracks. If the map type cannot zoom out sufficiently, the map must still show tracks.
  - [ ] **A year with no activities gives an empty map.** With no tracks, `loadRange` never gives the map a position (found in a test on 2027-01-01). On 1 January, **This Year** has almost no activities. Use the usual area, or start with the last 12 months.
  - [ ] Add tests: one activity far from the others with each map type, a period with no activities, and a period with only one.

- [ ] **Show the same point on all the charts of an activity in the iPhone and Android apps** (asked 2026-12-26). The web has this (`static/js/chart_link.js`). In the apps, the charts of an activity do not react to touch: `SeriesChart` in `ios/Headwind/Activities/ActivityDetailView.swift`, and `ActivitySeriesChart` in `ActivityDetailScreen.kt` in `android/`.
  - [ ] When you drag on a chart, show the values at that point on all the charts, and a dot on the map. The page must still scroll.
  - [ ] Do the same on the comparison with a friend (`TogetherView.swift`, `TogetherScreen.kt`).

- [ ] **Check recorded elevation against the ground, and offer the calculated one.** This is built: refer to **Check climbs against the map** in the changelog (`services/elevation.py`, `tests/test_elevation.py`). For the phone apps, refer to **Climbs to check in the iPhone and Android apps** (the `findings` of the API, `tests/test_phone_findings.py`). It uses Open-Meteo: Copernicus GLO-90, a point each 90 m, 100 for each request, and a maximum of 500 requests each UTC day for the checks. The GPX export of the planner and the Garmin courses are not in that limit. What is left:
  - [ ] Optional: a GLO-90 selection, for a smaller download of the terrain on this server (`services/dem_tiles.py`). Its squares have approximately a ninth of the size (`copernicus-dem-90m`, `Copernicus_DSM_COG_30_...`), and gave the same results. A download of a region before a trip is not necessary (decided 2026-12-22).
  - [ ] **Try the privacy-zone re-check on the live server.**
    - The correction is in **Climb checks from terrain kept on this server** in the changelog. Headwind uses the squares to do the Open-Meteo checks without zone points again, and keeps the answers (`ZONES_LEFT_OUT_SQL`, `_keep_answer`).
    - **To review** must show how many wait. After **Check**, an activity with the heights of the ground must have the shape of the ground through the zone on its chart. No activity with an answer must wait again.
    - This was tried on a copy of the data of 30 Nov (localhost:5171, 385 such checks).

- [ ] **A segment from the Strava import has no efforts, and the map covers its delete** (Tom, 2027-01-01). It is a segment of Tom, and several runs must match it. These are two faults.
  - [ ] **Find out why no run matches,** on a copy of the data. `import_strava` in `services/segments.py` makes a segment only if an activity goes along it, so one with no efforts is always a sign of a fault. Examine these causes:
    - **The sport is wrong.** The Strava export does not give it. Headwind takes it from the activity on which the segment was made, or from the activities along it. A ride segment never matches a run (`match_activity`). **⋯ → Another sport** on the page of the segment corrects one segment. This is not the cause for the segment of Tom, which is already on foot.
    - **The ends are too far from the track.** The import accepts a track within 50 m of the ends (`IMPORT_TOL_M`), but an exact match must be within 30 m (`TOLERANCE_M`). The close match helps only from 225 m (`CLOSE_MIN_LEN_M`). Thus a shorter segment can be made and then match nothing. Put the ends on the line of the segment, or use one limit.
    - **The scan after the import failed or did not run.** Look at **Status and logs**.
  - [ ] After an import, tell the athlete which segments have no efforts. The activity from which a segment was made must always match it. Add a test for this, with runs.
  - [ ] **The map covers the ⋯ menu.** On the page of a segment, **Delete** is the last item of this menu (`templates/segment.html`), and the map hides it. The menu has `z-index: 50` (`.more-menu-list` in `static/css/style.css`), but the parts of a Leaflet map go up to 1000. On a phone, `.main` has `isolation: isolate`, but that keeps the map below the side menu only. The map hides more of the menu when the bar with notices does not show, or when the menu has the list **Merge with…**.
    - Put `isolation: isolate` on `.leaflet-container`. In a test in a browser on 2027-01-01, this showed the full menu. Examine the other pages with a map, and the panels that are on top of a map (Heatmap, route planner).
    - The form of **Rename** (`.seg-rename`, `z-index: 20`) and the ⋯ menu of an activity can have the same fault.
    - Add a browser test that looks at the picture. The tiles of a map ignore clicks, so a test that only clicks **Delete** passes while the map hides it.
  - [ ] **Make the delete easier to find.** Show **Delete this segment** in the card "No efforts yet". On the Segments page, let the athlete select segments and delete them together, with a filter for the ones with no efforts.
  - [ ] **A deleted segment can come back.** A second import of the Strava export makes it again, and the next sync brings back one from a friend (`outdated` in `services/segment_sources.py`). Remember it, and give a way to get it back.

- [ ] **Analyse a segment effort: where you waited, and where you were ahead or behind** (Tom, 2027-01-01). It is for all sports that have segments. Now the page of a segment shows one time for each effort, and the total time of its stops (`pausedSecs`, from `paused_secs` in `services/segments.py`). It does not show where the stops were, and you cannot compare two efforts. `SegmentEffort` has the start of each effort in its activity (`startSecs`), thus the server can cut the effort from the streams.
  - [ ] **Stops:** show each stop on the map and on a chart, with its length. `paused_secs` finds the stops but returns only their sum. Also show the time without the stops.
  - [ ] **Ahead or behind:** compare an effort with your PR, the PR of a friend, or an effort that you select. Show the difference in time along the distance of the segment, and where you gained or lost the most. Match the two tracks by their position along the line of the segment, and not by the distance of each device.
  - [ ] Show speed or pace, heart rate and power of the two efforts on the same charts, if they have them. Use the shared point of `static/js/chart_link.js`.
  - [ ] Find out what to show when the track of a friend has gaps, for example from a privacy zone. Never show more of a track than the friend shares.
  - [ ] Put the calculation on the server, behind `/api/v1`. Then show it in the iPhone and Android apps too (`SegmentView.swift`, `SegmentScreen.kt`).

### Nutrition

- [ ] **Log anything you eat or drink from a photo and a description** (asked 2026-11-22). This is built on the web (CHANGELOG, Unreleased):
  - **Add food → Photo** or **Describe** on the Nutrition page (`static/js/nutrition.js`, `openPhotoMeal`) sends a maximum of 4 photos (`food_vision.MAX_MEAL_PHOTOS`) and a note, or only a note. They go to `POST /nutrition/api/estimate-meal` (`routes/nutrition.estimate_meal_photo`).
  - The AI provider gives items with portions, kind (food, alcohol, water, other drink), volume and strength, calories and macros (`services/food_vision.estimate_meal`, `MEAL_PROMPT` and `DESCRIBED_PROMPT`). The server calculates the units and the ml of the drinks.
  - In the review, the user can rename items, change their weight and remove them. The review logs one row, or one for each item, through `/log-batch` (`source` `photo_ai` or `text_ai`, `water_ml` for the drinks that count as water). It can save the result as a Go-To, a My Food or a saved meal (`tests/test_meal_estimate.py`).
  - The two apps also have it (`ios/Headwind/Food/MealPhotoView.swift`, `ui/MealPhotoScreen.kt` in `android/`).

  What is left:
  - [ ] **Try it on the real Claude API.** The image and JSON code was tested only with a fake client (`tests/test_ai_providers.py`, `tests/test_meal_estimate.py`).
    - Use real meal photos (more than one together, with a label or a menu), and descriptions without a photo.
    - Use drinks. Make sure that the strengths, the volumes and the kinds come back.
    - Use screenshots of food diaries and recipes. Compare the estimates with foods that have a label.
    - Find out what a local Ollama vision model does (for example, `llama3.2-vision`), for people who do not want to send photos to a cloud provider. Write in the README which providers can read photos.

### iPhone and Watch

- [ ] **Try the turn alerts on a real ride** (built 2026-12-25, CHANGELOG, Unreleased). Do this on roads and on a trail, with the Watch and with the phone in a pocket.
  - [ ] Make sure that the alert comes in time, and that you can feel the difference between left and right.
  - [ ] Count the alerts for bends that are not turns. If there are too many, change the limits in `services/route_turns.py`. The router of the planner could remove them, because it knows the junctions.

- [ ] **Try a planned workout on a real iPhone and Watch** (built 2026-12-25, CHANGELOG, Unreleased).
  - [ ] Do intervals on the Watch without the phone. Make sure that you can feel each change of step, and the difference between below and above the target.
  - [ ] Do an indoor ride on the phone with the screen locked. The notifications of the steps must come at the correct time (`WorkoutAlerts.plan`).
  - [ ] See if the warnings come too often. The limits are in `TargetCheck` (`ios/Shared/Training.swift`).
  - [ ] Later: let a workout control a smart trainer (refer to the entry on smart trainers), and use WorkoutKit of Apple.

- [ ] **More data from the sensors of the Watch** (Tom, 2026-12-28). A real ride with the Watch and a different app on the phone agreed well, but showed these gaps. Do the same in the phone apps where it applies.
  - [ ] **The barometer, for all outdoor sports.** The altitude is `CLLocation.altitude` (`ios/Shared/RidePoint.swift`), and nothing in `ios/` uses `CMAltimeter`. Apple does not say how much of the barometer is in that figure. `CMAltimeter` gives the relative and the absolute altitude (watchOS), and needs `NSMotionUsageDescription`. First record the two altitudes on one real activity and compare them. A developer reported on the forum of Apple that, during a workout, the values came from the iPhone and not from the Watch.
  - [ ] **A gap in the heart rate.** `WorkoutManager.received` (`ios/HeadwindWatch/WorkoutManager.swift`) puts the last `heartRate` on each point, however old it is. On the ride, one value stayed for more than a minute and then jumped. Power and cadence have the same fault. Leave the value out when no new one came for some seconds. The server fills gaps (`_carried` in `services/parser.py`), so change that too for long gaps.
  - [ ] **The GPS speed and the accuracy.** `RidePoint` has them, but `ios/Shared/GPXWriter.swift` does not write them, and `parse_gpx` does not read a speed. Thus the top speed is the fastest 10 s between positions (`_windowed_max_speed`), which was 4% lower than that of the phone.
  - [ ] **Times with parts of a second.** `GPXWriter` cuts the times to full seconds. Two points in one second then have the same time, and the server ignores the second one (4 of 12,258 on the ride). The speed between points also gets false peaks. `aligned_streams` keeps full seconds too.
  - [ ] **Running data.** The Watch measures power, stride length, ground contact time and vertical oscillation on outdoor runs. The app does not ask for any of these types (`requestAuthorization` in `WorkoutManager.swift` reads only cycling power and cadence).

- [ ] **Send log to iPhone, on a real Watch.** On the simulators, the Watch showed that the phone had the file, but the phone app never got it. The same occurred with a recording. Thus no person saw the log arrive in **Settings → Export logs** yet.

- [ ] **Change the page on the Watch while the screen is locked** (Tom, 2027-01-01). **Lock** uses Water Lock of watchOS (`lockScreen` in `ios/HeadwindWatch/WorkoutManager.swift`), which stops all touches. The pages are a `TabView` with the `.page` style (`RecordingView` in `HeadwindWatchApp.swift`), and only a swipe changes them. Thus you cannot go between the map and the figures until you unlock the screen. Tom suggests the Digital Crown. It is for all sports that have more than one page.
  - [ ] First find out on a real Watch if an app gets the rotation of the Digital Crown during Water Lock. The simulator is not sufficient.
  - [ ] If it does, let the Crown change the page while the screen is locked. The Crown now zooms the map (`MapPage.swift`), so decide what it does on the map when the screen is not locked.
  - [ ] If it does not, examine a lock of our own, which ignores touches in the app but keeps the Crown. Compare what rain and a sleeve can still do. A different option is to change the page with the Action button of an Ultra.

- [ ] **Show the time of day on the Watch during a recording** (Tom, 2027-01-01). No page of the recording draws the time of day (`MetricsPage`, `MapPage` and `WorkoutStepPage` in `ios/HeadwindWatch/`). The large figure of `MetricsPage` is the elapsed time. The app relies on the clock that watchOS puts at the top right, and Tom does not see it.
  - [ ] Find out on a real Watch on which pages the clock of watchOS is missing, also with the screen locked and with the wrist down. `RecordingView` is not in a `NavigationStack`, and the start screen is. See if that is the cause.
  - [ ] Show the time of day on each page, for all sports, in the 12-hour or 24-hour format of the Watch. Make sure that it does not cover the route status at the top of the map, and that the figures still fit on the smallest Watch.

- [ ] **Some activities from the Watch have more than one recording in Headwind** (Tom, 2027-01-01). They show on the card "was also recorded by another device", so the totals count each activity one time. The cause is not known. Headwind is designed to keep one: the Watch and the iPhone send the same `client_id`, and `receive` in `services/uploads.py` finds the first upload by it. `HealthSync.swift` leaves out the workouts that Headwind itself wrote to Apple Health.
  - [ ] **Find the cause first**, on a copy of the data. For each of these activities, compare the `id`, `clientId`, `source`, start and length of its copies in `Activity` and `ActivityDuplicate`. The card says only "Phone or file" for all sources except Garmin and manual entries (`source_label` in `services/duplicates.py`), so it does not show where a copy came from.
  - [ ] **Possible causes to examine:**
    - A different app (for example, Strava or Garmin Connect) wrote the same session to Apple Health. `HealthSync` then sends it with an `ah_` id, as a second recording.
    - A Garmin device or the phone also recorded the session.
    - A Strava export or a file has the same session.
    - The Watch app stopped during the activity, and the rest was a second recording (`saveRecovered` in `WorkoutManager.swift`).
  - [ ] Correct the cause, with a test. Then clean up the activities that are already saved, without the loss of a recording that is different.
  - [ ] Show the true source of each copy on the card, such as Apple Watch, iPhone, Apple Health or Strava.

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
  - [ ] **Lock on the Watch** (`ControlsPage`, `WorkoutManager.lockScreen`). On a real Watch, lock the screen on a ride and a run, with a wet screen and a sleeve. Examine the figures while it is locked, the unlock with the Digital Crown, and the taps of the turn and step alerts. On an Ultra, also press the Action button.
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
    - Some activities have CC0 photos from Wikimedia Commons (`demo/demo_photos.py`). What is left: publish a new build. Do this only after the demo runs a release that has this change, because an older one does not copy the photos.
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

The web part of this section is complete: training load, fitness and zones, planned workouts, plans from the AI, readiness, the vitals of the night, intervals, and the verdict on a weigh-in (`services/training_load.py`, `training_plan.py`, `readiness.py`, `intervals.py`, `weighin.py`). These items are left:

- [ ] **What upstream's rewrite (lordmaa/headwind 0.8 onwards) has that this one does not** (found with a 0.9.1 database, 2026-11-24). A database from there keeps these rows in the tables of upstream, which nothing here reads (`services/upstream_extras.py`, `UPSTREAM_TABLES`). Thus a later feature can use them. These are useful, approximately in this sequence:
  - [ ] **The verdict on a weigh-in, the other parts:** an optional text from the AI that must not disagree with the result. Also the Weight screen of the Android app: `verdict` of `GET /api/v1/weight` (`date`, `headline`, `reasons`, `trend`, or null), as `VerdictCard` in `ios/Headwind/Today/WeightView.swift` shows it.
  - [ ] **The usual portion of each food** (`FoodDefaultWeight`, upstream `/api/v1/food-defaults`): the grams that were last used for a food, as the default for the next time. The Android app of upstream uses it. It is useful when the iPhone app logs food.
  - [ ] **A list of faults** (`RideFault`, `/gear/faults` of upstream: by category and season, lost minutes, still to repair, reminders). The move writes each fault as a line in the notes of its activity, which is sufficient now.
  - [ ] Possibly: **a summary of a day's food** (`DiarySummary`, `Settings.diarySummary`, upstream `services/diary_summary.py`). This is a short verdict on what the person ate, with the exercise around it. It uses rules first, and the text from the AI is optional. A part of it is the same as the AI coach.
  - Not necessary: `WorkoutTombstone`, where upstream records deleted workouts, thus its Android app does not bring them back with a second try. Here, `clientId` identifies uploads.

- [ ] **Training plans, the other parts:**
  - [ ] **Test the plans with real AI models.** The tests use a stand-in for the AI. Try Claude, OpenAI and Ollama, and correct the prompt in `services/training_plan.py` if a model often gives a plan that is refused. Also try the new plan after a break (`_rebuild`), and a plan for an event (`services/event_route.py`): examine if the AI finds the correct surface from the line of a route, and if the workouts agree with the climbs.
  - [ ] **A calorie goal that agrees with a weight target.** A plan can have a goal with a target weight (`target_kg`), but the calorie goal does not use it (`services/goal_model.py`).
  - [ ] **A log for strength:** nothing saves sets, reps or weights of an activity. Add exercises to an activity on the web, the iPhone and the Watch. Use the list in `services/exercises.py`: a step of a workout already has its `exercise`. Then a lift goal follows the best set, and the AI plans the progression from the lifted weights.
  - [ ] **The Workout builder, the other parts** (built 2026-12-27, `services/workout_builder.py`). It makes strength, calisthenics and flexibility workouts with fixed rules, and puts them around the hard workouts of a plan.
    - [ ] **In the apps:** the workouts are in the Training tab, and you can follow them with timers. But the questions, **Ask the AI**, **How was it?** and **Replace** are only on the web. The page of a workout in the apps does not have **How to do the exercises**, but `exercises` of the workout and `ExerciseHelp` in the two apps are ready for it. Add endpoints to `/api/v1/training` and screens to the two apps.
    - [ ] **Weights:** a weighted exercise has an effort from 1 to 10 and no weight in kg (`_work`). Give the weight for the next session when the log for strength has one.
    - [ ] **Test the AI of the builder with real models** (`services/workout_ai.py`). The tests use a stand-in. Try Claude, OpenAI and Ollama. Examine if `check` refuses many answers, and if the exercises agree with the words of the athlete. Do the same for a plan with **Strength** (`exercise_list` in `services/workout_builder.py`).
    - [ ] Ask Tom, after some weeks of use, if the steps between the exercises and the number of sets are correct (`_steps`, `workout`).
  - [ ] **A coach for food and training together** (Tom, 2026-12-27, for later): link the nutrition goals with the plans and the Workout builder, for one overall lifestyle coach. Today, the calorie goal uses a fixed allowance for a typical week of exercise and the target weight of the athlete (`services/goal_model.py`), and does not know what is planned.
    - The parts that it can use: the goals, days and minutes in `TrainingRoutine.options`, the goals in `TrainingPlan.goals`, and the time and load of each planned workout (`training_plan.workouts`).
    - Possible first steps: more carbohydrate before a hard or long day, more protein while the goal is **Muscle**, and a warning if a large calorie deficit and hard training occur together. Build this after **A calorie goal that agrees with a weight target**.
  - [ ] A week view of the calendar, and the export of a workout as a FIT workout file or `.zwo` for Garmin and Zwift.
  - [ ] The Wear OS app, when it is available (**Android** below).

- [ ] **The figures of the night on a real iPhone and Watch.** The app sends the HRV of the night and the vitals (`HealthSync.vitals`, `nightWindows`). Only unit tests examined them, because a simulator has no sleep data. On the iPhone:
  - Set **Vitals in the night** to on, and accept the Health sheet. Compare a night with the Health app: breathing rate, blood oxygen, wrist temperature, breathing disturbances, HRV and the hours of sleep.
  - After the update, make sure that readiness uses the HRV of the night, and that the hours of sleep of the last weeks agree with the Health app.
- [ ] **Examine the vitals of Garmin with real data.** `services/garmin.py` reads them from the sleep answer of Garmin (`averageRespirationValue`, `averageSpO2Value`, `avgSkinTempDeviationC`). Nobody has seen the last two names in a real answer. If a name is incorrect, its chart does not show.

- [ ] `match_segment` in `services/segments.py` (simple loops along the track) could use numpy, which is now a dependency.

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

- [ ] **Activities from other sources: Wahoo, Coros and the rest.** The investigation is done (2026-12-27, from the documents of each service, and not with accounts). Today activities arrive from Garmin Connect (`services/garmin.py`), a Strava export, files, the import folder (`services/import_folder.py`), the phone and Watch, and friends. Headwind runs on a home server, usually without a public address. Thus a source must permit a key or an app for each athlete, and must permit polling.

  | Source | Access for one athlete | Original file | Result |
  |---|---|---|---|
  | [intervals.icu](https://forum.intervals.icu/t/intervals-icu-api-integration-cookbook/80090) | Personal API key, polling | Yes (FIT, GPX or TCX) | **Build first.** It lists connections for Wahoo, Coros, Polar, Suunto, Hammerhead, Zwift, Rouvy, MyWhoosh, Amazfit, Huawei, iGPSPORT, SIGMA, Magene and Concept2. |
  | [Garmin Personal API](https://developer.garmin.com/gc-developer-program/overview) | Personal key, polling, read only | Yes (FIT) | **Build second.** It is the official access to a source that we already have. |
  | [Coros](https://github.com/coroslab/coros-mcp/blob/main/docs/en/tools.md) | OAuth without an application, polling, through its MCP server | Yes (FIT, 50 each day) | Possible directly. Build it if intervals.icu is not sufficient. |
  | [Polar AccessLink](https://www.polar.com/accesslink-api/) | Each athlete registers a client | Yes (FIT, TCX, GPX) | Possible directly, but only for activities of the last 30 days that arrived after the registration. |
  | [Wahoo Cloud API](https://cloud-api.wahooligan.com/) | Each athlete registers an app. Sandbox: 250 requests each day | Yes (FIT) | Possible, but its [terms](https://au.wahoofitness.com/wahoo-api-agreement) refuse apps that compete with Wahoo. The Wahoo app can send FIT files to Dropbox, for the import folder. |
  | [Suunto](https://apizone.suunto.com/faq) | Partners only, "not for personal use" | Yes, for partners | Through intervals.icu. |
  | Hammerhead Karoo | No public API found | No | Through intervals.icu. |
  | [Zwift](https://forums.zwift.com/t/new-training-community-racing-api-partnership-requests-on-hold-autumn-2026-spring-2027/673637) | Partners only, and new requests wait until spring 2027 | On the computer that runs Zwift | Through intervals.icu, Garmin Connect, or the import folder. |
  | Peloton | No official API | No | [Peloton sends workouts to Garmin Connect](https://the5krunner.com/2026/03/13/garmin-peloton-sync/) from March 2026. Without Garmin, [peloton-to-garmin](https://github.com/philosowaffle/peloton-to-garmin) can save files for the import folder, but uses an unofficial login. |
  | [TrainerRoad](https://support.trainerroad.com/hc/en-us/articles/33795416138139-Syncing-TrainerRoad-With-Third-Party-Platforms) | Not examined | Dropbox | Through Garmin Connect, or Dropbox and the import folder. |
  | [Strava API](https://communityhub.strava.com/insider-journal-9/an-update-to-our-developer-program-13428) | A paid Strava subscription is necessary from June 2026 | Not examined | Keep the Strava export. |
  | [Fitbit (Google Health API)](https://developers.google.com/health/about) | Each athlete makes a Google Cloud project, and all scopes are restricted | Not examined | Do not build now. |

  - [ ] **1. intervals.icu** (`services/intervals_icu.py`; `services/intervals.py` is the interval finder). The athlete enters an API key in Settings, and `services/credentials.py` keeps it.
    - [ ] Poll `GET /api/v1/athlete/0/activities`, and get the file from `GET /api/v1/activity/{id}/file`. Import it as an upload does. If there is no file, use the summary, as for an activity that is typed in.
    - [ ] Ignore activities with the source Strava, because the API gives only a stub. Also ignore those from Garmin Connect: intervals.icu [expects to block them soon](https://forum.intervals.icu/t/api-access-to-intervals-icu/609/752). Tell the athlete why.
    - [ ] Its own id prefix, a link in `services/origin.py`, and the duplicate check (`services/duplicates.py`).
    - [ ] Find edits and deletions, as `services/garmin_changes.py` does.
    - [ ] Obey 429 and `Retry-After`. The [API terms](https://www.intervals.icu/api-terms/) permit a personal key for your own data.
    - [ ] Test with a real account first: how far back each connection goes (Zwift gives only new activities), and if the files of each brand are the originals.
    - [ ] Decide later if its wellness data (sleep, HRV, weight) goes into the health pages. This needs **One reader for the health data of the day**.
  - [ ] **2. The Personal API key of Garmin,** as a second way to sign in, adjacent to `garminconnect`. The [client of Garmin](https://github.com/garmin/connect-personal-api-python) shows the endpoints: activities, FIT files, sleep, HRV, body battery, steps and weight.
    - It needs no password or MFA code. The key ends after a maximum of one year, so Headwind must warn before that.
    - It is read only, and its client has no calls for gear or courses. Thus `services/garmin_gear.py` and `services/garmin_courses.py` still need `garminconnect`.
    - [ ] Compare the FIT file from this API with the one from `garminconnect` first. Garmin possibly removes some fields, such as VO2 max and recovery time.
  - [ ] **3. Coros directly,** only if there is a need. Its server publishes a registration address and a device code flow, which needs no callback address. Make sure that a Headwind can register, because we did not try it.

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

- [ ] **Buttons with the full width have their text at the left.** `.btn` is a flex box without `justify-content`, and only `.btn-block` (`static/css/style.css`) puts the text in the centre. These buttons set only the width: **Sign in** (`templates/login.html`), **Continue** in the setup (`.submit-btn`, `templates/setup.html`) and the segment buttons (`templates/activity.html`). Use `.btn-block`, or its rule, for each of them.

- [ ] **Same route: what is left.** `services/matched.py` and the Same route card of the activity page are done.
  - [ ] The rank uses only the moving time. A route that matches at ±12% could use the speed. A "fair" comparison could include the wind (`weatherWindRel` shows but is not used).
  - [ ] Pedal rides and e-bike rides of one commute stay apart, as segment PRs do. Offer to show the two in one chart, with a mark for each.

- [ ] **Find e-bike rides from the speed on the same climb** (asked 2026-12-26). The sport check asks "Was this an e-bike ride?" only if the ride has measured power (`services/ebike_guess.py`). `waiting` and `_look` leave out rides without `averageWatts`. Thus an athlete without a power meter gets no question.
  - **What works:** compare each climb with the other pedal rides of the athlete on the same ground. The test used stretches of 150 m with a grade of 3% or more. Two rides match if a stretch is in the same square of 60 m and has the same direction. Each stretch needs a minimum of 4 other rides, and each ride needs a minimum of 8 such stretches. Leave out uplift days. Ask if the median is more than 1.2 times the 90th percentile of the athlete's speed there.
  - **Result on real data:** it found 22 of 79 e-bike rides, and 3 of 954 pedal rides were false alarms.
  - **What is difficult:** e-bike rides that are saved as rides increase the usual speed, and hide each other. In one data set it found 19 such rides, and not 100. Leave out the rides that the power check asks about, and do the check again when the athlete answers.
  - [ ] Save the climb stretches of each ride. A calculation for all rides read approximately 1,600 tracks and made 160,000 squares, thus do it in the worker (`services/best_times_redo.py` is the pattern).
  - [ ] Add the source `speed` to `services/checks/sport.py`, after `power`, and a line in the phone API notes (`routes/api_v1.py`).
  - Do not use these, because they gave too many false alarms: the climbing speed of the full ride, a lasting increase of speed over 6 to 10 rides, and the 25 km/h limit of the motor.
  - It is for rides only, because no other sport has a motor to find.

- [ ] **GPS drift in open-water swim best times.** Drift below 2.5 m/s (`CEILING_MPS`, `services/best_efforts.py`) still counts. The 7 open-water swims with GPS in the test data do not support a lower limit. Down to 1.8 m/s, no best 100 m changes. A limit of 1.2 m/s, which is slower than the best 100 m of the same swimmer in a pool, changes 5 of the 7. Examine this again with swims from a faster swimmer.

### Routes and maps

- [ ] **The Zwift page in the iPhone and Android apps.** The web has all the routes of Zwift, with your best times (`routes/zwift_page.py`, `services/zwift_routes.py`). The apps show only the route of an activity (`zwift_route` in `routes/api_v1.py`) and the filter by world.
  - [ ] Include the segments of Zwift (`zwift_routes.segments`, and `zwift_routes.on_activity` for the ones in an activity).
  - [ ] Add two endpoints to `/api/v1`: the routes by world and sport with the best times, and one route with its line and all the times. `zwift_routes.bests` and `zwift_routes.times` give these.
  - [ ] Add the page to the two apps, on the world map that they already draw. Hide it if the feature `zwift` is off.

- [ ] **Route planner: what is left.** The planner works with BRouter (`services/route_planner.py`, `services/path_rules.py`, `services/route_profiles/headwind.brf`).
  - [ ] **The designation of rights of way.** The map files of brouter.de do not have the `designation` tag (its `lookups.dat` does not list it). Thus a public footpath or bridleway that has only this tag shows as "the map does not say". Make our own map files with this tag, for example each month in GitHub Actions, or compare the route with the open data of the councils.
  - [ ] **The planner in the iPhone and Android apps**, on the same server functions behind `/api/v1`. The apps can follow a planned route now, but they cannot make one.
  - [ ] **A profile for each sport.** The sport changes only the time. A gravel ride has the same route as a road ride or a mountain bike ride. A run has the same route as a walk. A road run could prefer parks and paths along rivers, and a trail run could prefer unpaved paths. Kayaks and open water stay drawn by hand.
  - [ ] **The planner in the demo.** The demo has no BRouter, so its Routes page does not show **Plan a route** (`templates/routes.html`, `templates/base.html`, `services/demo.py`).
  - [ ] **Two downloads of the same map at the same time.** `_download` in `services/route_planner.py` always writes to `<square>.part`. If two Headwinds share the map files, one download can fail. Give each download its own file name.

- [ ] **Trails from Trailforks as segments** (Tom, 2026-12-27). It is for each sport that uses trails: mountain bike rides, trail runs and hikes.
  - **What Trailforks permits** (read 2026-12-27, trailforks.com/about/api and /about/data, and its help page on downloads; examine them again before you build):
    - The API needs an approved key. Trailforks gives it mostly to non-profit trail associations, and says that it does not approve personal projects. Thus do not expect a key. **Trailforks trail routing** below Someday has the parts that need one.
    - A person with an account can download the GPS file of a trail, with a limit of 10 trails each hour. Only the administrators of a region can download a full region. A trail association can turn the downloads off.
    - The data is for personal use, and each use must name Trailforks as the source. Do not read its web pages with a program, because its policy permits use only through the API.
  - [ ] **Import GPX files that the athlete downloaded** as segments, one or more at a time. The Segments page reads only its own JSON format (`services/segment_file.py`). Use the same checks (`check`, `find_same`, the limits), and ask for the sport and the direction. This is useful for GPX files from all sources.
  - [ ] **Record the source** and show "Trailforks" with the segment. Set these segments to private at the start, so that they do not go to friends or into an exported file.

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

- [ ] **Try the complications on a real Watch** (`ios/HeadwindWatchWidgets/`; built 2026-12-25, CHANGELOG, Unreleased). A test cannot put a complication on a face.
  - [ ] Put each one on a face in each shape (circle, corner, rectangle, line). Look at them on a face with one colour too.
  - [ ] Make sure that the Watch stays paired after the update, because its token moves to the App Group (`KeychainPairingStore.watch`).
  - [ ] See how frequently watchOS lets them ask the server on a usual day.

- [ ] **Road roughness: record phone sensors on the iPhone, then show the map again** (hidden 2026-11-20). The Roughness map (`/roughness`, `routes/roughness.py`, `services/roughness.py`, `templates/roughness.html`) uses recordings from phone sensors (`ActivitySensor`). Only the Android app of upstream sent these, and it no longer works with this server. Thus the map is empty, and tells the user that no current app records the data yet. Its sidebar link is in a Jinja comment in `templates/base.html`, and "road roughness" was removed from the README line on map types.
  - [ ] Record the motion of the phone in the iPhone app during a recording of any sport, or in a "sensors only" mode adjacent to a Garmin Edge. Record shake (`rough`, `peak`), `gyro` and `tilt` from CoreMotion, and `press` from `CMAltimeter`, one time each second, with location and speed. Nothing in `ios/` uses CoreMotion today.
  - [ ] Upload it to `POST /api/v1/sensors` in the sidecar format that `services/sensors.py` reads (`client_id`, `fields` from `FIELDS`, `rows`, `mount`, `device`, `sensors_only`). Then the server attaches it to the activity that it overlaps. It shows on the phone sensor charts of the activity page, as the data of Android does.
  - [ ] Then put back the sidebar link, and "road roughness" in the README line on map types.

- [ ] **Complications and tiles for Wear OS.** The Watch has **Record**, **Calories** and **Week's time** (`ios/HeadwindWatchWidgets/WatchWidgets.swift`, figures from `ios/Shared/WidgetFigures.swift`). They use `GET /api/v1/today` and `/overview` with the token of the watch, thus the server needs nothing new.

### Android

- [ ] **An Android and Wear OS app of this project's own, kept at feature parity with the iPhone and Watch apps** (asked 2026-11-23; parity and Wear OS asked 2026-11-24). It was started on 2026-12-17 in `android/`. Refer to `android/README.md`, which has the table of functions against the iPhone app. It is a Kotlin and Jetpack Compose app on the same phone API, thus the server needs nothing new. It does this now:
  - It pairs by QR code (the code scanner of Google), by a `headwind://pair` link, or with typed details. It keeps the token encrypted with an Android Keystore key (`core/PairingStore.kt`). A revoked token sends it back to pairing.
  - It lists all activities, in pages, with a search, and filters by sport and owner (`ui/ActivitiesScreen.kt`).
  - It has the page of an activity, Today, the weight trend, Overview, the page of a segment, notices and friend codes.
  - Settings has the server, athlete, units and Unpair.
  - Its unit tests read the fixtures of the iPhone app (`ios/HeadwindTests/Fixtures`).
  - The phone sensor sidecars of the server (`POST /api/v1/sensors`, `services/sensors.py`, the Roughness map) are left from the app of upstream, for this app to use.

  **Decided 2026-12-17:** native Kotlin with Jetpack Compose (a port of each iPhone screen), in `android/` adjacent to `ios/`. The phone has minSdk 28 (Android 9), and Wear OS has minSdk 30 (Wear OS 3). It is first released as APK files on GitHub Releases, and then on Google Play if it is popular.
  - [ ] **The app ID waits for the new app name** (refer to **Rename the project before going public** below Public release). `applicationId` in `android/app/build.gradle.kts` is temporary (`io.github.atombrake.headwind`, the bundle ID of the iPhone app). The `namespace` of the code does not have to change. Set the real ID before the first APK goes to any person. A later change makes a different app: people would lose their recordings and pairing, and could not update.
  - [ ] **A release signing key, made one time, with a backup outside the repo** (`*.jks` and `keystore.properties` are in `android/.gitignore`). Each APK must have the same key, or updates do not install on top of the old one. Google Play can continue to use it (Play App Signing with your own key), thus APK users can change to the Play version without a new installation. Also decide:
    - How APK users learn about updates. The app could check the releases of this repo, as the update check of the server does, or they could use Obtainium.
    - A workflow that builds the APK and attaches it to each release.
  - [ ] **Start a recording with Google Assistant** (`shortcuts.xml` with the `START_EXERCISE` capability). The shortcuts of the icon and the Quick Settings tile are there (`ui/StartFromOutside.kt`). Assistant only accepts this from an app on Google Play, thus wait until the app is there. It must keep the rules of `core/RecordingStarter.kt`.
  - [ ] **Bluetooth sensors** (`ios/Shared/GATT.swift`, `SensorReadings.swift`): heart rate, power, cadence, speed and trainers. Pair them from Settings, with battery and wheel size.
  - [ ] **Health Connect** for the function that Apple Health has on the iPhone (`ios/Headwind/Health/HealthSync.swift`): steps, resting heart rate, HRV, sleep, weight and the workouts of other apps. It uses the same health endpoints, and Settings has what to send and how far back.
  - [ ] **Wear OS, to match the Watch app** (`ios/HeadwindWatch/`): start and record a sport on the watch with its own heart rate, and sync recordings through the phone or upload them itself. It has the controls page (with **Lock**) and the figures page, and starts a live link from the watch. It sends its log to the phone for **Export logs**, as the Watch does (`core/AppLog.kt`). Use Health Services for the workout, and the Data Layer API for the phone link.
  - [ ] **A try on a real phone:** the code scanner (a friend code, a pairing code and the barcode of a product), a meal from the camera, the camera that opens a pairing link, a photo from the camera, and the Keystore after a restart. Also a recording: one hour outdoors with the screen off (the track, the climb and the battery), one with an indoor sport, and one with no signal that uploads later. Also a route with its turn alerts while the phone is in a pocket, a live link that a different phone opens, the shortcuts, and the Quick Settings tile (also from the lock screen). All the screens were tried on an emulator, and `app/src/androidTest` has their UI tests.
  - [ ] **The list and the page of an activity adjacent to each other** on a tablet or an unfolded phone, as with `NavigationSplitView` on the iPhone (`ui/ActivitiesScreen.kt`).
  - [ ] **Keep it at parity.** Each iPhone or Watch function gets its Android or Wear OS equivalent in the same change, or a TODO entry. Each **iPhone and Watch** entry here also tells you what Android needs. Keep the table in `android/README.md` up to date.
  - [ ] When it is released, update the README and `docs/FEATURES.md`. They tell the reader that there is no APK, and that nobody tried it on a real phone. Keep the list **What it does not have yet** in `docs/FEATURES.md` up to date.

## Someday

- [ ] **The fold APIs on iPhone Duo, once the SDK has them.** Use reserved regions (`reservedRegions(kind:)` on `GeometryProxy`, `.division` while the phone is half folded) for the views that draw themselves (the overlay of the Record map, `CardColumns`). Then nothing is on the fold. Use `ArrangementView` for the list and the detail of Activities. This is only in the iOS 27.1 SDK (shown in the Tech Talks of Apple, not yet in a released Xcode). Compare the names with the Xcode 27.1 beta. Also necessary then: iPhone Duo screenshots for the App Store (outer 1398×2034, inner 2007×2853).

- [ ] **Trailforks trail routing** for off-road routes. The API of Trailforks needs an app key that Trailforks approves. Its page says that it does not approve personal projects (read 2026-12-27). Thus request a key before you build anything. For an import without the API, refer to **Trails from Trailforks as segments** below P3, Routes and maps.
  - [ ] Search the trails of Trailforks and import them into the planner (`routes/route_builder.py`). Then build a route that connects them. It is saved and exported as GPX, as any planned route.
  - [ ] Make a segment from an imported trail. Then Headwind matches activities to it, and it gets a leaderboard as any other segment (`services/segments.py`).

- [ ] **Peer-to-peer kudos and comments** between linked instances. (The existing `routes/kudos.py` is the AI coach, not social kudos.)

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
- **Garmin's official sign-in.** Its OAuth (the Connect Developer Program) is only for businesses. It pushes data to a public HTTPS address on each server, thus it is not applicable to a self-hosted app (decided 2026-10-20). Headwind signs in through garminconnect and keeps only its tokens. This decision is about the business program only. The Personal API key, for the data of one athlete, is a different access: see **Activities from other sources**.
- **Rewriting the server in another language** (Go, Rust, TypeScript). The libraries that it needs are for Python: garminconnect (nothing else signs in to Garmin in this way), fitdecode, gpxpy. Python runs on a Pi and in Docker Desktop, and a rewrite would replace code that works and has tests. The slow parts are the FIT decoder and calculations on streams in Python. **Faster imports and segment rescans** and numpy (**Training metrics**) are the solution for these (architecture review, 2026-11-01).
- **Postgres or another database server.** SQLite is one file for a backup, needs no setup, runs on a Pi, and is sufficient for a household or a club. It permits only one writer at a time. The background worker (`services/worker.py`) is the solution for this, and not a server (2026-11-01).
- **An ORM (SQLAlchemy).** We would have to move tens of thousands of lines of SQL for a small advantage. One place decides whose data a request is about (`services/whose.py`), and migrations are numbered steps (`database.STEPS`) (2026-11-01).
- **An async framework (FastAPI, Quart).** The slow parts use the CPU (they decode files) and do not wait for the network. Thus async would not make them faster (2026-11-01).
- **A front-end framework or build step** (React and equivalent). Pages that the server renders are correct for a self-hosted app. Page scripts move to `static/js` as ES modules (**Web assets: serve the libraries locally, cache and compress**) (2026-11-01).
- **Replacing the Swift apps with a cross-platform one** (Flutter, React Native). HealthKit, the Bluetooth sensors and the Watch need native code (2026-11-01).
- **OS Leisure maps.** The OS Maps API publishes them only in British National Grid (EPSG:27700), and their useful zooms (6-9) are Premium. Each map here is Web Mercator. Leisure would need Proj4Leaflet and its own map in 27700. Headwind uses OS Outdoor in 3857, only on the OpenData zooms.
