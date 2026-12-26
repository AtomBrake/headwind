# One way for every kind of check: design

**Status:** all six steps are built. Step 1 (the frame, with the climb), step 2 (uplift days), step 3 (looks wrong), step 4 (the sport questions) and step 5 (the fixes without a question) were built on 2026-12-20. Step 6 (the phone apps) was built on 2026-12-24. We settled the open questions at the end as recommended. If a step is different from the design below, **Step 1 as built** to **Step 6 as built** tell you. Line numbers change, so use the function names as the reference.

We added the checks one at a time. Each keeps its findings in its own place, asks in its own places and answers in its own way. You can undo only some of them. This file describes what there is today, one model for all checks, and the order in which to move them to it. Each step keeps the answers that athletes already gave.

## What there is today

### The checks the TODO names

| | Looks wrong | Uplift day | Climb against the map | Sport guess | Sensor distance | Top speed |
|---|---|---|---|---|---|---|
| Code | `services/sanity.py` | `services/uplift.py` | `services/elevation.py` | `services/sport_guess.py` | `services/sensor_distance.py`, `max_stats.fix_sensor_distance` | `max_stats.fix_spiky_max_speed`, `fix_sensor_top_speed`, `parser.sensor_fault` |
| When it runs | each save (`ingest.after_ride_added`, Garmin, the friend sync); each start for early dates (`flag_early`); one time for all sports (`scan_every_sport`) | each save (`note`); start-up and the list filter do the others (`fill`) | on save, if it is on and the activity is newer than `NEW_DAYS`; history from the Check button of the Import page (a job) | an upload whose file has no sport or "Biking" (`note`) | when Headwind reads the file; one time for saved activities (`sensorDistanceDone`) | when Headwind reads the file; each start (spiky); one time (`sensorTopSpeedDone`, `averageTopSpeedDone`) |
| Sports | all sports, also of friends; special limits for rides, runs, walks and swims | outdoor rides, downhill snow | not water, swims or virtual | uploads saved as rides | all sports with distance and GPS | rides (spiky); all sports (sensor) |
| Where it is kept | `Activity.flagReason`, `flagDismissed` | `UpliftGuess`; `Activity.uplift`, `upliftSpans`, `upliftRaw` | `ActivityElevationCheck`; `streams['altitudeGround']`, `['altitudeRecorded']`; `Activity.elevationSource`, `elevationGainRecorded` | `SportGuess` | nothing: the streams keep the distance of the device | nothing |
| Does it ask? | yes | yes | yes | yes | no | no |
| Dashboard | its own card, with reason groups, Select and "delete the blips" | "Uplift days to check" | "Climbs to check" | "Sports to check" | no | no |
| Import page | no | no | `#terrain-elevation`, which answers many at a time | `#sport-guess`, which answers all at a time | no | no |
| List filter | none | `uplift=maybe` | `climb=check` | none | none | none |
| Activity page | banner at the top | question at the top, a card lower down after the answer | question at the top, a card lower down after the fix | inside the type card | the charts show the checked distance (`for_display`) | nothing |
| Phone API | no | no | `findings`, kind `climb` | no | no | no |
| Answers | It's right, Delete, Use the elapsed time, Set the date, Use Strava's climb | apply with the selected lifts, Not an uplift day | Fix the stretches, Use the ground's, Keep | Use the guess, Keep | none | none |
| Data for an undo | `rawData.fileMoving`, `fileStart`, `fileClimb`, `altitudeDropped`, but there is no undo; you cannot take back "It's right" | `upliftRaw`; clear or change the selected lifts | `altitudeRecorded`, `elevationGainRecorded`; Use the recorded heights | nothing; change the sport back by hand | the distance of the device in the streams; no undo | nothing |
| What runs again | after the elapsed time: `uplift.refresh`; after a new start: `duplicates.resolve` | after apply or clear: `segments.rescan_activity` | after apply or revert: `_heights_changed` runs uplift and sanity, then `rebuild_derived` | `convert.change_sport` runs sanity and clears an uplift day | sanity | sanity |

### Other fixes made without asking

- **The climb from Strava replaces an impossible one** (`routes/import_rides._strava_climb_if_impossible`). The activity page shows it under the climb ("Strava's figure: the file said …"), but you cannot undo it.
- **The moving time comes from the track** in two cases: the time of the device is only some seconds or includes all stops (`parser.pick_moving_time`, `moving_time.repair`, `repair_paused`), or the time from Strava includes all stops (`parser.strava_counted_stops`, `moving_time.take_stravas`, `repair_stravas`).
- **The sport of a ride in the virtual worlds of Zwift** (`sport_fix.fix_misfiled`).
- **The Strava names of sports** change to the names in Headwind (`sport_fix.fix_spellings`). This is a new name and not a correction, so it is not in the model.

Each start-up repair writes one row on the Tasks page, with the names of five of the changed activities. No activity keeps a record of its changes.

### Questions about an activity that the TODO does not name

- **The type in Garmin is different** (`services/sport_fix.py`, `SportFix`): "Sports to check" on the dashboard, and the Import and Garmin pages.
- **The two merged recordings have different sports** (`services/merged_sport.py`, `ActivityDuplicate.sportChecked`) **or different gear** (`services/merged_gear.py`, `gearChecked`): the dashboard, the Import or Gear page, and the "also recorded by another device" card of the activity.
- **An activity changed or was deleted in Garmin Connect** (`services/garmin_changes.py`), or **a re-import is different** (`services/reimport.py`, `ImportChange`): the Import page and the activity page.
- **A Strava segment on foot and by bike** (`segment_choice`) and **Strava bikes to match** (`strava_gear`): these are about a segment and gear, and not an activity.

### How much there is

In a real history of 3,425 activities, with each activity checked against the terrain data, approximately **525 activities wait for an answer**: 393 climbs, 129–147 possible uplift days, and 6 that look wrong. Some are on more than one list. Thus the one list must have a filter by kind, and must let the athlete answer many at a time. The climb card on the Import page and the flagged card on the dashboard do this today.

## The model

### A finding

A finding is **what one kind of check found about one activity**. Each activity has a maximum of one finding for each kind. The apps already identify a finding in this way (`Finding.id` is `kind`). A finding can have more than one reason. For example, a ride that looks wrong for speed and for heart rate is one finding that lists the two.

Each finding has one of these states:

| State | Meaning | Counts in "to check" | On the activity page |
|---|---|---|---|
| `fine` | checked, nothing found | no | no |
| `open` | something found, waits for the athlete | **yes** | the question card, at the top |
| `fixed` | the athlete selected a fix | no | history, with Undo |
| `kept` | the athlete said that the recording is right, or undid an automatic fix | no | history: "You kept it as recorded" |
| `auto` | corrected without a question | no (it has its own list filter) | history, with Undo |
| `skipped` | the check is not possible, and a second check would not change this (`NotComparable` for the climb) | no | no |
| `failed` | the check failed, and Headwind tries again later (`error` for the climb) | no | no |

These are the rules:
- **The state is the current result of the check. The history has the actions.** One answer can correct only part of a finding. For example, the elapsed time corrects the speed, but the heart rate is still impossible. The finding then stays `open` with fewer reasons, and the change goes into the history.
- **Headwind never asks an answered question again.** `fixed`, `kept` and `auto` findings stay after a new version of the check and after a second run. `flagDismissed` already works in this way.
- **Undo brings the question back.** If the athlete undoes their own fix, the finding becomes `open`, as the revert of the climb does now. If they undo an automatic fix, it becomes `kept`. The athlete then said that the recording is right, so Headwind does not correct it again.
- **No row means that there was no check yet**, at this version. This replaces `uplift._todo`, `_pending_rows` for the climb, and the one-time flags `Settings.*Done` (below).

### Where it is kept

There is one table, `ActivityCheck`. It is a general form of `ActivityElevationCheck`, which already has this structure:

```sql
CREATE TABLE ActivityCheck (
    activityId TEXT NOT NULL,
    kind       TEXT NOT NULL,            -- looks_wrong | climb | uplift | sport | distance | top_speed | ... (the registry)
    status     TEXT NOT NULL,            -- fine | open | fixed | kept | auto | skipped | failed
    answer     TEXT,                     -- the answer id that settled it: 'stretches', 'elapsed', 'keep', ...
    detail     TEXT,                     -- JSON: what was found, the kind's own (reasons, figures, the guess, the stretches, the lifts)
    version    INTEGER,                  -- the kind's VERSION when worked out; NULL once what it read has changed (stale)
    sport      TEXT,                     -- the sportType it was worked out for (UpliftGuess's way of noticing a new sport)
    error      TEXT,
    checkedAt  TEXT,
    answeredAt TEXT,
    PRIMARY KEY (activityId, kind)
);
CREATE INDEX idx_activitycheck_open ON ActivityCheck(status, kind);
```

The large data of a kind stays where the code reads it:
- The terrain profile of the climb and the recording stay in the streams (`altitudeGround`, `altitudeRecorded`).
- The columns of an uplift day stay on `Activity` (`uplift`, `upliftSpans`, `upliftRaw`), because segments, the page and `uplift=yes` read them.
- **`Activity.flagReason` and `flagDismissed` stay as a mirror** of the looks-wrong finding. `SANE_SQL` (the speed and weather analytics in `routes/data.py`), the activity page of a friend and the Recently deleted list read them. Only the looks-wrong kind writes them, in the same step as its row. The analytics can read `ActivityCheck` directly later, as a separate change.

### What is kept to undo, and the history

A second table, `ActivityChange`, records each change that a check made to an activity, and each answer:

```sql
CREATE TABLE ActivityChange (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    activityId TEXT NOT NULL,
    kind       TEXT NOT NULL,
    answer     TEXT,                     -- the answer id, or NULL for an automatic fix
    byAthlete  INTEGER NOT NULL,         -- 1: the athlete chose it; 0: put right without asking
    at         TEXT NOT NULL,
    what       TEXT NOT NULL,            -- the sentence history shows: "Distance taken from the GPS where the speed sensor made it up: 44.1 → 33.0 km"
    before     TEXT,                     -- JSON {Activity column: value} as it was; NULL for an answer that changed nothing ("keep")
    after      TEXT,                     -- JSON, the same columns after
    streamKey  TEXT,                     -- where the streams keep what was replaced: 'altitudeRecorded', or 'distance' (the device's)
    undoneAt   TEXT
);
CREATE INDEX idx_activitychange_act ON ActivityChange(activityId, id);
```

- **Undo goes through the kind** (`undo(db, change)`). It never writes `before` directly, because the derived data must follow: segments, best efforts, and a new calculation of an uplift day.
- **You can undo only the newest change to a set of columns.** A later change can use the same columns, for example the elapsed time and then an uplift day that scaled it. The older change then says "Undo the later change first". Thus undo stays correct, and the fixes do not need layers.
- **An uplift day stays as a layer on top**, as it is now (`upliftRaw`, `refresh`). When a fix below it writes figures, `refresh` uses them as the recorded figures. The re-run hook below calls it.
- `rawData.fileMoving`, `fileStart` and `fileClimb` move into `ActivityChange` rows, and Headwind removes them from `rawData`. `stravaClimb` and `stravaMoving` stay, because they record what Strava said and are not for an undo.

The two tables follow the activity in all these cases:
- The trigger for a new id, which `ActivityElevationCheck` has.
- The move of an athlete (`services/athlete_data.py`, which lists `ActivityElevationCheck`, `SportGuess` and `UpliftGuess` today).
- **Recently deleted**: the rows stay with the id while the activity is there, and go when Headwind removes it permanently. Today, a restored activity loses its climb answer, because the delete trigger removes `ActivityElevationCheck`.
- A swap of duplicates (`duplicates.swap`): findings belong to their recording, so they go with it.

### Asked, or put right without asking

Correct an activity without a question only if all three conditions are true:
1. The fix is so sure that a question would have no use.
2. Headwind keeps the replaced data, so that you can undo the fix.
3. The fix shows on the activity page and in the history.

Ask if the check only estimates, if more than one answer is reasonable, or if the fix removes data.

| Kind | Does it ask? | Why |
|---|---|---|
| `looks_wrong` | ask | the limits say "impossible", but not the correct figure |
| `climb` | ask | the map is a surface model and does not show narrow valleys with trees (`DEEP_M`) |
| `uplift` | ask | a hard e-bike climb can look like a lift |
| `sport` (estimate from the pace) | ask | a slow ride with a child has the speed of a run |
| `garmin_sport` (`sport_fix`) | ask | the type in Garmin can be the wrong one |
| `merged_sport`, `merged_gear` | ask | each of the recordings can be right |
| `distance` (sensor) | **auto** | 150 km/h on a bike is never real, and the streams keep the distance of the device |
| `top_speed` | **auto** | the same; `before` keeps the value of the spike |
| `file_climb` (from Strava, if the climb in the file is impossible) | **auto** | the climb in the file cannot be real; `before` keeps it |
| `moving_time` (from the track) | **auto**, in the log only if it is more than half away from the time of the device (always if it replaces the time from Strava) | a log line for the normal selection in each import would have no use |
| `zwift_sport` | **auto** | nobody rides on the sea |
| `gpx_totals` | **auto**, one time for saved activities | noise in the GPS altitude is not distance or climb; `before` keeps the old figures |
| `track_climb` (the file has no climb) | **auto** | a track with hills does not have a climb of 0 |
| `file_figures` | **auto** | calories, a distance or a moving time of the file that cannot be right; `before` keeps the old figures |

### What re-runs what

Today, the code connects the effects by hand:

- `_heights_changed`
- `use_elapsed_time`, which calls `uplift.refresh`
- `set_start`, which calls `duplicates.resolve`
- `convert.change_sport`, which calls sanity and `uplift.clear`
- `reimport`, which calls all three.

In the model, each kind tells what it **reads**. Each answer or automatic fix tells what it **writes**. They use a small number of general facets:

| Facet | What it includes |
|---|---|
| `sport` | `sportType` |
| `track` | the streams: GPS, time, the distance of the device |
| `heights` | the altitude stream, `totalElevationGain` |
| `figures` | distance, moving and elapsed time, average and top speed, calories |
| `start` | `startDate`, `startDateLocal`, `timezone` |
| `body` | heart rate |

| Kind | Reads | Its fixes write |
|---|---|---|
| `sport`, `garmin_sport`, `merged_sport`, `zwift_sport` | sport, track | sport |
| `distance` | track, sport | figures |
| `top_speed` | track, sport | figures |
| `moving_time` | track | figures |
| `file_climb` | heights | heights |
| `gpx_totals` | track, heights | figures, heights |
| `track_climb` | track, heights, sport | heights |
| `file_figures` | track | figures |
| `climb` | track, heights, sport | heights |
| `uplift` | track, heights, figures, sport | figures, heights |
| `looks_wrong` | figures, heights, start, body, sport | figures, heights, start |

One function, `checks.changed(db, act_id, facets)`, runs again each kind that reads one of the written facets. It uses the order of the table above: the sport, then the automatic fixes, then the questions. `looks_wrong` is last, because it reads all facets. If the track, heights or figures changed, the function then builds the derived data again one time (`duplicates.rebuild_derived`).

A re-run changes only `fine`, `open` and stale rows, and never an answer, so there are no loops. There is one exception: `refresh` of an uplift day calculates its figures again, as it does today.

Some paths can write without a call to `changed` (an accepted import, a repair, a sync). For these, triggers mark the rows of the related kinds as stale (`version = NULL`), if they have no answer:
- on `ActivityStream` changes, as a general form of the triggers of `UpliftGuess`
- on `UPDATE OF sportType, distance, movingTime, totalElevationGain, startDate` on `Activity`.

The next pass calculates them again.

**Versions replace the one-time flags.** Each kind has a `VERSION`, as `uplift.GUESS_VERSION` is today. When a check changes, its version increases. A background pass (`checks.fill`, a `services/jobs` job, in batches as `uplift.fill`) then calculates each row of an older version again, and each activity without a row.

- `sensorDistanceDone`, `sensorTopSpeedDone` and `sanityAllSportsDone` then become new versions.
- The notice of each start-up repair on the Tasks page stays, with a link to the list of its changes.
- The climb check keeps its own optional job and its limit of requests. That job is its "fill".

### The answers

Each finding gives its answers in the form that the API already uses: `{id, label, confirm}`. The first is the suggested answer. Three ids have the same meaning for all kinds:
- `keep`: the recording is right. Headwind never asks again.
- `undo`: the newest change goes back. `revert` of the climb stays as a second name for it.
- `delete`: delete the activity. Only `looks_wrong` offers it (a very short recording, or a recording without data).

Each kind has its own fixes: `stretches` and `ground` (climb), `elapsed`, `set_start` and `strava_climb` (looks wrong), `uplift` (uplift), and `use` (the sport kinds).

**If an answer needs input**, it says so. For `set_start`, this is `input: {type: 'datetime', label, value}`. For `uplift`, it is `{type: 'lifts', options: [{t0, t1, gain_m, ticked}]}`. Its POST accepts `{"input": …}`.
- An answer with a reasonable default works without input. `uplift` without input uses the lifts that the check found, which are the lifts that the page selects first.
- An answer without a default, such as `set_start`, is in the list only when the request asks with `?inputs=1`. Apps send this from the API number that adds it. (Number 12 added inputs with `lifts`, which has a default. The done-together work already used 11.) Thus an older app never shows a button that it cannot send.

**To answer many at a time**, the athlete selects activities with one open kind, and then one of the answers of that kind, because the fixes are different. `keep` works for all kinds. This replaces `elevation.answer_many` (the climb card of the Import page), the flagged card of the dashboard with its reason groups, and the `dismiss`, `climb`, `elapsed` and `uplift` buttons of the bulk bar.

### The code

```
services/checks/__init__.py   the registry (KINDS, in re-run order), the schema, open_sql(kind), counts(db, rider_id),
                              for_activity(db, act_id) -> [finding], answer(db, act_id, kind, answer, input), undo(db, change_id),
                              changed(db, act_id, facets), record(db, ...) for ActivityChange, fill(db) for stale rows
services/checks/<kind>.py     one adapter per kind: KIND, VERSION, ASK, READS, FRIENDS (looks_wrong only), applies(sport),
                              find(db, row, streams) -> detail or None, finding(check, activity) -> {title, text, answers, extra},
                              answer(db, act_id, answer, input) -> facets written, undo(db, change)
```

The logic of the checks stays where it is (`sanity.reasons`, `uplift.climbs`, `elevation.bad_stretches`, `sensor_distance.checked_stream`). Each adapter calls it. Thus we can move one kind at a time.

## Where the athlete meets them

**The dashboard** gets one card, **To check**, in place of seven:
- There is one line for each kind with its count ("393 climbs far from the map's · 129 might be uplift days · 6 look wrong"). Each line links to the list with the filter for that kind.
- "Looks wrong" is first, because it keeps activities out of the analytics.
- The "Delete the blips" shortcut stays on that line.

The activities of friends never count.

**The Import page** gets the same lines in its review section. They replace the answers of the climb card, `#sport-guess`, `#garmin-sports` and `#sports`. The terrain card keeps its Check button and progress, because this button runs the climb check and does not answer it.

**There is one list filter**, `check=`, on the activity lists:
- a kind (`looks_wrong`, `climb`, `uplift`, `sport`, …) or `any`
- `auto` for corrections without a question, and `kept` for activities that the athlete kept as recorded.

It replaces `uplift=maybe` and `climb=check`, and the old URLs go to the new filter. `uplift=yes` stays, because it is a kind of activity and not a question. With a filter on, the bulk bar shows the answers of that kind (`data-fixes` on the rows already does this for some).

**The activity page:**
- One **To check** card at the top lists each open finding. It has the title, the text, the part of the kind and the answers as buttons. The part of the kind is, for example, the figures and stretches of the climb, the lifts to select, or the date to set. Looks wrong is first.
- One **Changes** card further down is the history of the activity, with the newest first. It tells what changed, when, and if it was "you" or "automatically". It has Undo on each change that you can undo.
- The runs view of the uplift day and the "(from the map)" label on the climb chart stay, because they show the activity and ask nothing.
- The small "the file said …" lines under the stats come from the history.

**The phone API:**
- `findings` in `GET /api/v1/activities/<id>` lists the findings of all kinds that are open or that you can undo. `FindingCard` in the apps can already draw an unknown kind from the title, text and answers of the server.
- `changes` gives the history.
- `POST …/findings/<kind>/<answer>` answers any kind, with `{"input": …}` if the answer has an input.
- `GET /api/v1/findings?status=open&kind=` is the to-check list, so that the apps have the same functions.
- The API version increases when the first kind after the climb joins. It becomes 12 with the uplift day (the done-together work used 11 first).

## The order of work

Each step is a separate release. It has its CHANGELOG entry, its changes to the README and `docs/UI.md`, and tests that the existing answers stay.

1. **The frame, with the climb.**
   - Add `ActivityCheck` and `ActivityChange`, and copy `ActivityElevationCheck` into them: `review`→`open`, `applied`→`fixed` (answer from `elevationSource`), `dismissed`→`kept`, `checked`→`fine`, `skipped` and `error`→`skipped` and `failed`. Write the history of a `fixed` row from `elevationGainRecorded`. Then drop the old table.
   - Add the registry, and `changed()` in place of `_heights_changed`.
   - Add the To check and Changes cards on the activity page, the `check=` filter (with `climb=check` redirected to it), and the To check card of the dashboard (climb line only).
   - Make `_findings` of the API from the registry.
   - The climb is first because it already has this structure and is already in the API. The apps need no change.
2. **Uplift days.**
   - Copy them: `UpliftGuess` with `suggest=1` and `uplift` NULL→`open`, `suggest=0`→`fine`, `uplift=1`→`fixed`, `uplift=0`→`kept`. The history of an uplift day comes from `upliftRaw`.
   - The question moves into the To check card. `uplift=maybe` goes to `check=uplift`. The line on the dashboard moves into the To check card.
   - It joins the API with `uplift`, `keep` and `undo`, and API 12 with the `lifts` input.
3. **Looks wrong.**
   - Copy it: `flagReason` set and not dismissed→`open` (the reason groups go into `detail`), `flagDismissed`→`kept`. `rawData.fileMoving`, `fileStart` and `fileClimb` become `ActivityChange` rows.
   - The banner and the card of the dashboard become the To check card and the list. The reason groups become a choice inside `check=looks_wrong`.
   - It joins the API with `datetime` for `set_start`. The mirror columns stay.
4. **The sport questions**: the sport guess, the type in Garmin and the sport of merged recordings, then the gear of merged recordings. This removes "Sports to check" and the merged-gear line from the dashboard.
5. **The fixes without a question**: the sensor distance, the top speed, the climb from Strava, the moving time and the sport of Zwift.
   - Each becomes an `auto` kind with history and Undo.
   - A one-time pass finds the activities that already have a fix, where this is still possible. The streams keep the distance of the device, and `rawData` keeps the climb of the file. The pass writes their rows.
   - For an earlier top speed fix, Headwind did not keep the spike. Its row tells what was done, but has no Undo.
6. **The apps**: the `datetime` and `lifts` inputs in `FindingCard` on iPhone and Android, the Changes list on the activity screen, and a To check list (`GET /api/v1/findings`).

After step 1, a kind that did not move yet keeps its old card and old filter until its own step.

## Step 1 as built

- **The code.** `services/checks/__init__.py` has the registry (`kinds()`), the two tables, `counts`, `findings`, `answer`, `answer_many`, the history (`record`, `history`, `mark_undone`, `undo`) and `changed()`. `services/checks/climb.py` is the adapter for the climb check in `services/elevation.py`, and has `migrate`, database step 45. `changed()` runs the checks that did not move yet through `_RERUN` (the uplift day, then "looks wrong").
- **There is no delete trigger.** The rows stay while an activity is in Recently deleted, or set aside behind a different recording. At each start, `prune()` removes the rows of activities that are permanently gone.
- **`what` of a history entry has only words.** `before` and `after` keep its figures. `templates/_changes.html` shows them in the current units of the athlete. Thus, after a change of units, old entries also use the new units.
- **A second check of a climb that was fixed from the map** (the privacy-zone recheck, `elevation._keep_answer`) updates `after` of the history entry. It does not add a second entry, so Undo still goes back to the recording.
- **The number of the phone API does not change.** It accepts `undo` in addition to `revert`, and the apps need nothing new. `changes` (the history) and answers with an `input` join the API in the first step that needs them.
- **The Import page keeps its climb list**, with Tick all. It answers through `routes/checks.answer` and `back`. The function to answer many from the selection bar of the activity lists comes with step 3, because the bar already has the buttons of "looks wrong".
- **Removed:** the old routes `/activities/<id>/elevation/apply`, `keep` and `revert`, and `templates/_elevation.html`. `climb=check` still finds the climbs that wait. `climb=map` stays, as a kind of activity and not a question.

## Step 2 as built

- **The code.** `services/checks/uplift.py` is the kind.
  - It has `note`, `fill` and `missing`, which come from `services/uplift.py`. That module keeps the detection, `apply`, `clear`, `refresh`, `runs` and `page`.
  - It also has `finding`, `answer`, `answer_many`, `count`, `not_one`, `forget`, `can_undo`, `undo`, `rerun` (in place of `checks._rerun_uplift`) and `migrate`, database step 46 (which first makes a copy of the database).
  - `Activity.uplift` stays the mirror, and Headwind writes it only with the row: 1 with `fixed`, 0 with `kept`.
- **Stale rows keep it up to date, not only `changed()`.** The triggers of `UpliftGuess` removed a guess when the streams of an activity changed. Many paths write streams without a call to `changed()` (a sync, an accepted import, a merge, a repair), so the triggers stay.
  - `checks.ensure_schema` makes them for each kind with `REFILL = True`. This is only the uplift day, because the climb needs terrain lookups and has its own job.
  - On an insert, update or delete in `ActivityStream`, and on `UPDATE OF sportType` on `Activity`, they set `version = NULL` on the `fine` and `open` rows of the kind. They never change an answered row.
  - At each start, Headwind marks a row with a different `VERSION` in the same way, so a new version needs nothing more.
  - A stale row counts as not checked yet: `status_sql`, `open_sql` and `counts` leave it out. The next `note` (an import, the answers of the climb) or `fill` calculates it again. `fill` is the pass at start-up, and runs for a maximum of 8 s when the list asks for `check=uplift`.
  - There are no triggers on the other figures from the design (`distance`, `movingTime`, ...). The uplift day reads the track, and its figures follow through `rerun`.
  - `changed()` still runs the uplift day again after an answer to a different kind. `changed(..., by=kind)` leaves out the kind whose answer wrote the facets. If it did not, an uplift day would use its own figures as the recorded ones.
- **The `detail` of an `open` row** has the climbs that the check found (`{climbs: [{t0, t1, gain_m, secs, vam, why, lift}]}`). Thus the question and the `lifts` input of the API do not read the track. Rows from `UpliftGuess` have no climbs. For these, and for a day without a row, Headwind calculates the climbs from the track when the page or the API asks. It does not write them, as before.
- **Answers:**
  - `uplift` counts the day, from any state. With an input, it uses the selected lifts (`[{t0, t1, ticked}]` in the API, the `t0-t1` checkboxes on the page). Without an input, it uses the lifts that the check found, or the current lifts of a day that already counts.
  - A second `uplift` with new lifts updates `after` of the history entry, as the second check of the climb does. Thus Undo still goes to the recorded figures.
  - `keep` works from all states except kept. This includes a day that counts ("Not an uplift day" under its runs). The figures go back, Headwind marks the entry as undone, and adds a keep entry.
  - `undo` takes back a day that counts, and calculates it again. It is then `open`, or `fine` for a day that the check never offered.
  - If the new sport cannot have uplift days (`convert.change_sport`), Headwind removes the row (`forget`).
- **The order of undo.** An uplift day writes all its figures. Thus an earlier climb fix from the map waits ("Undo the later change first") until you undo the day. The elapsed-time fix is not in the history until step 3. Until then, an uplift day after it uses the fixed moving time as recorded, and an undo of the day goes back to that time. From step 3, the fix waits for the undo of the day in the same way.
- **The figures in the history** leave out a column with the same value before and after. The top speed of an uplift day is frequently such a column.
- **The page.** The question is `templates/_check_uplift.html` in the To check card.
  - The lifts to select are in a "Select the lifts yourself" table (`templates/_uplift_lifts.html`, which the uplift card also uses). Its checkboxes belong to the form of the answer through `form="answer-uplift-uplift"`. Each answer form in `_checks.html` has such an id. An empty hidden `input` adjacent to them means "sent with nothing selected".
  - The uplift card further down keeps the runs, "Save the lifts" and "Not an uplift day". The last two are now answers of the check. It also keeps the closed "A bike park or uplift day?" for a day without a question. The card is hidden while To check asks.
  - `routes/activities.set_uplift` is gone. Demo mode permits `checks.answer` and `checks.undo`, as it did `set_uplift`.
- **The lists.** `uplift=maybe` and `climb=check` redirect (`activity_filters.OLD_ARGS`, `routes/dashboard._old_filter`), and `uplift=yes` stays. **Uplift…** in the selection bar answers through the kind (`count`, `not_one`). The use of `checks.answer_many` from the bar waits for step 3, as planned.
- **The phone API is at 12.** `findings` has `uplift` with `uplift`, `keep` and `undo`, and the `lifts` input on `uplift`. The apps draw it from the title, text and answers. The selection of lifts in the apps is step 6.
- **Real data.** On a real history of 3,425 activities (2,103 rides and ski days), step 46 took 0.01 s. The 147 days that waited stayed 147. On a copy with four counted days, those four became `fixed` with their history. A new calculation of all rows (a new version) took 15 s and found the same 147.

## Step 3 as built

- **The code.** `services/checks/looks_wrong.py` is the kind.
  - `note` is the check itself. `sanity.flag` now calls it, so each path that flagged an activity also writes its row.
  - It also has `rerun`, `finding`, the answers (`keep`, `use_elapsed`, `use_strava_climb`, `set_start`, `delete`), `can_undo`, `undo`, `file_said` and `migrate`, database step 47. This step makes no copy, because the mirror columns stay. Thus an older Headwind still finds the flagged and kept activities.
  - `services/sanity.py` keeps the limits and the functions of the fixes. These now return their changes, and do not write `rawData`.
  - Removed: `sanity.dismiss`, the routes `/flag/dismiss`, `/climb/strava`, `/moving/elapsed` and `/start`, the flagged card of the dashboard, `static/js/flagged.js` and the scripts of the banner.
- **The mirror.** Only `note` writes `flagReason`, with the row. Only `keep` sets `flagDismissed`. The `detail` of a kept row has the reasons that the athlete ignored. Headwind also writes rows for the activities of friends, because each sync checks them. It never counts them, because `counts` joins on the athlete.
- **States.** The states are `fine`, `open`, `kept` and `fixed`, as in the design. Only `kept` is final, as `flagDismissed` was. If a `fixed` activity looks wrong again later (an accepted import, a new sport), it is `open` again, as before. If a fix corrects only part of it, it stays `open`, and `detail` has the other reasons.
- **There are no stale rows.** The check already runs on each save of all sports, and `changed()` runs it last. Thus it has no `REFILL` and no `VERSION` pass. The one-time flag of `scan_every_sport` stayed until step 5, which made it the `VERSION` of this kind.
  - Its `fill` runs at each start, after the repairs, for an activity without a row. A recording that was set aside before step 47, and swapped in after it, has no row. On the 20 Nov backup, these were the 12 Zwift rides that `repair_app_routes` swapped in for the Garmin copies. A swap after the step brings the row back with it.
- **Real data.** The 20 Nov backup has 5,206 activities and two athletes. After the step, 34 activities of Tom waited (the empty Apple Health copies, all "nothing recorded"). The 10 of the friend waited and did not count, and 5 were kept. The one corrected moving time had an entry that goes back to 9 s, and the mirror agreed with each row.
- **The order in which the athlete sees the kinds** is `SHOWN` (`checks.shown`). It is separate from the re-run order. "Looks wrong" is first in `counts` and `findings`, and thus on the dashboard, the page and in the API. It is last in `changed()`.
- **`changed(..., columns=)`** passes the columns that a fix wrote, if they are fewer than its facets include. Thus an uplift day that already counts uses the moving time and speed from the elapsed-time fix as recorded, and keeps its distance. `rerun` accepts it for all kinds.
- **History and undo.** Each fix writes `before` and `after`: `movingTime` and `averageSpeed`; `totalElevationGain`; `startDateLocal`, `startDate` and `timezone`. `startDateLocal` joins `FIGURE_COLUMNS`, and shows as a date and time.
  - You can undo a fix while the saved values are still the values that it wrote (`can_undo`). If an uplift day counts after the elapsed-time fix, it changes the moving time, so that fix waits for the undo of the day. A new date waits while there is a copy set aside behind the activity on that date.
  - The undo of a date moves the start back through `start_times.move_local` (`sanity.move_start`). An answer from `fileStart` has only the local time, so Headwind calculates the UTC start from the zone.
  - **Use Strava's climb** keeps the altitude that it removes as `altitudeFile` in the streams (the `streamKey` of the change). Its undo restores it.
- **What moved.**
  - `flagDismissed`→`kept`, with a keep entry that has the date of `updatedAt`. `flagReason`→`open`, with its reasons and groups. All other activities are `fine`.
  - `rawData.fileMoving` and `fileStart` became `elapsed` and `set_start` entries, and left `rawData`. The activity is `fixed` by them, unless it is `open` or `kept`.
  - **`rawData.fileClimb` stays.** The climb from Strava in the import (`import_rides._strava_climb_if_impossible`) also writes it, and Headwind cannot tell the two apart. It moves with the automatic `file_climb` of step 5. From now, "Use Strava's climb" writes only its history entry.
  - The "the file said" lines on the page come from the history (`file_said`). The line for the climb comes from `fileClimb` if the history has none.
- **The page.** `templates/_check_looks_wrong.html` is in the To check card, after its reasons (`text_first`). It tells what the elapsed time and the climb from Strava would give. It has the date field of **Set the date**, which `form=` connects to its form.
  - **Delete** is `btn-danger-quiet`. After a delete, `routes/checks.answer` goes to the list from which the athlete came. If a new date makes the activity a copy of a different one, it goes to the kept copy.
  - For all kinds, an input that Headwind cannot use (for example, a date in the future) shows a message on the page, and not a 409 page.
  - Demo mode refuses Delete, because delete is off there.
- **The lists.** The filter is `check=looks_wrong`. `why=<group>` shows only with it (`activity_filters.WHY`, from `sanity.GROUPS` over `detail.groups`). In all lists, a row tells why it looks wrong (`.act-flag`; `_activities` reads `flagReason`).
  - With `check=<kind>`, the selection bar has the `MANY` answers of the kind, and posts them to `routes/checks.answer_many`. Demo mode does not permit this, as for the other actions of the bar. `climb` has them also.
  - Without a kind, **It's right** is the `keep` of "looks wrong".
  - The `dismiss`, `climb` and `elapsed` actions of the bar and its `data-fix` buttons are gone. **Uplift…** stays on all lists.
- **The phone API is at 13.** `looks_wrong` is first in `findings`, with `elapsed`, `strava_climb`, `keep` and `undo`.
  - `set_start` with its `datetime` input shows only with `?inputs=1`, on the activity and on the POST of the answer. The `id` in the reply is the kept activity, because a new date can show that the activity is a copy.
  - `delete` is only on the web page. The apps delete from the menu of the activity. If an app used this answer, it would stay on an activity that is gone.
  - An impossible date gets a 409 with its reason.
- **Not done here:** the Import page has no To check lines yet (it kept its climb list in step 1). The analytics still read the mirror (`SANE_SQL`), as planned.

## Step 4 as built

- **There are two kinds, and not four.**
  - `services/checks/sport.py` (`sport`) is one question: "what sport was this?" The `detail` of its row has up to three sources of evidence (`{"says": [...]}`). `pace` is the sport guess, which `sport_guess.note` writes here. `garmin` is the type in Garmin, which `sport_fix` proposes here, from the check with Garmin and from `from_seen` at each start. `other` is a recording set aside behind the activity with a different sport (`merged_sport.conflicts`).
  - They are one kind because one answer settles all of them. The sport that the athlete selects is the sport. If the sources agree, there is one **Use <sport>** (`use`). If they do not, there is one button for each, with the id of the source (`garmin`, `other`, `pace`).
  - `services/checks/merged_gear.py` (`merged_gear`) is a separate kind. It is about the gear, which no other check reads. Thus it writes no facet (`WRITES` is empty) and runs nothing again. It reads only the sport, because it compares the bike for a ride and the kit for all other sports. It has `enabled(rider_id)` (the Gear feature), which `counts`, `findings` and the answers use.
- **A read keeps the rows up to date, and not triggers.** The copies set aside change on many paths (an import, a swap, a delete, the changes in Garmin). Thus each kind has a fast `refresh`, which does what the dashboard counted on each load before. `counts`, a list with `check=sport` or `merged_gear`, the findings of the activity and each start call it. `changed()` runs the row of the sport again after a change of sport (`READS` and `WRITES` are `sport`), and also the row of the gear (`READS` is `sport`).
- **The order.** `kinds()` runs `sport` and `merged_gear` first, because an answer about the sport can settle the climb, the uplift day and "looks wrong". `SHOWN` puts the sport after "looks wrong", and the gear last.
- **A sport changed by hand.** All changes of sport use `sport.change`: an answer, the type card, **Type…** in the selection bar, `POST /activities/<id>/sport` from the phone, the bulk tool and the changes in Garmin.
  - It uses `convert.change_sport`. It writes an `ActivityChange` with the sport, gear, calories and name before and after (`set` for a change by hand, with the selected sport). It settles the row (`fixed`, answer `set`).
  - `convert.change_sport` calls `checks.changed()` in place of `sanity.flag`, so the other kinds run again on all paths.
  - Headwind keeps a copy set aside if it has the new sport. It removes the copy if a ride gets a different sport and the copy has the old one (`confirm` of the answer gives a warning).
  - By hand, Headwind still refuses a new sport for a ride with a copy set aside, until the athlete settles that ("settle that first" in convert). The changes in Garmin are an exception, because their copies are the same session.
- **Undo** restores the sport through `convert`, and the bike, kit, calories and name from `before`. Then Headwind calculates the row again, so it asks the question again with the current evidence. Undo waits while a later change wrote the sport.
- **Keep is permanent**, for all sources. If a later copy has a third sport, Headwind does not ask again. On the 20 Nov backup, one activity had a Row copy and was kept as a Trail run. It also had a Run copy, about which the old card would also ask.
- **The words.** Copies with the same sport go in one sentence ("Strava and Phone or file recorded it as Swim; Garmin as Open-water swim."). `sport_fix.what_changes` tells what the change would do, in the conditional ("Changed to Swim, it would count as Swim …"). After the evidence, the old present tense looked like something that already happened.
- **What moved** (database step 48, which first makes a copy of the database). Without the copy, an older Headwind would make SportGuess and SportFix again, empty, and ask the answered questions again.
  - The pending rows of `SportGuess` and `SportFix` become `pace` and `garmin` evidence on `open` rows. Their `kept` rows become `kept` with a keep entry.
  - `ActivityDuplicate.sportChecked` becomes a `kept` sport row for the kept activity (one for each activity, for any number of checked copies). `gearChecked` becomes a `kept` gear row.
  - Then Headwind drops `SportGuess` and `SportFix`. The two columns stay, and nothing reads them now.
- **What went:**
  - the **Sports to check** and **Gear to check** cards of the dashboard
  - the cards for Garmin types, sport guess and sports on the Import page. It now has its own **To check** card, with a line for each kind.
  - the review form of the Garmin **Activity types** page. The page tells how many questions there are and links to `check=sport&why=garmin`.
  - `gear/merged` and its template
  - the sport guess on the activity page, and "Different bike" and "Different sport" on the duplicates card
  - `merged_sport.groups`, `count`, `use_other` and `keep`; `merged_gear.count`, `use_other` and `keep`; `sport_guess.pending` and `answer`; `sport_fix.apply` and `ensure_schema`.
- **The lists** have `check=sport` with **Says who** (`why=pace`, `garmin` or `other`; `ActivityFilters.WHY` is now a dict by kind), and `check=merged_gear`. The selection bar has **Use the sport suggested** (activities whose sources disagree do not change) and **Keep the sport they have**. For the gear, it has **Use the other recording's gear** and **Keep**.
- **The phone API is at 14.** `findings` has `sport` and `merged_gear`, with answers at `POST /api/v1/activities/<id>/findings/<kind>/<answer>`. The history keeps a sport changed with `POST /activities/<id>/sport`, and this settles the question about the sport. The apps show these kinds as they show all others.
- **Real data.** We migrated the 20 Nov backup from step 10 to 48, which took 2 minutes in total.
  - It kept all 745 merged-sport answers as 479 `kept` rows (one for each activity), and the 3 merged-gear answers as 2. Each has its history entry.
  - There were 96 questions. In 91, the source was a different recording. In most of these, a Trail run, a pool or open-water swim or an e-mountain bike ride had a copy with the simpler sport. In 5, the source was the type in Garmin. The old cards would have one more question (the Row/Run activity above).
  - We answered two from the selection bar of the list and undid one, and the result was correct. The data of 5002 (step 47) had one question.

## Step 5 as built

- **There are five kinds with `ASK = False`:** `services/checks/distance.py`, `top_speed.py`, `moving_time.py`, `file_climb.py` and `zwift_sport.py`. Their shared code is in `services/checks/auto.py`.
  - `checks.asked()` gives the kinds with `ASK` true. The To check choices, `counts` and `findings` read it. Thus these five never ask, never count, and are never in `findings` of the phone API.
  - `kinds()` runs them after `sport` and `merged_gear` and before the questions (`zwift_sport`, `distance`, `top_speed`, `moving_time`, `file_climb`). `SHOWN` puts them last (90 to 94).
  - They have no `rerun` and no `fill`. Headwind makes a fix where it makes the figures, and not in a second check.
- **A sixth kind came later:** `services/checks/gpx_totals.py` (`SHOWN` 95). Only the start-up repair `gpx_totals.repair` makes this fix. The parser gives the correct figures for a new file.
- **A seventh kind:** `services/checks/track_climb.py` (`SHOWN` 96), for a FIT file with no climb. `parser.parse_fit` makes the fix (`parser.missing_climb`), and `track_climb.repair` makes it one time for saved activities. The climb from Strava goes before the climb of the track.
- **An eighth kind:** `services/checks/file_figures.py` (`SHOWN` 97), for calories that are only the work at the pedals, a distance of 0 with a track, and a moving time that does not agree with the average speed. `parser.parse_fit` makes the fix, and `services/file_figures.repair` makes it one time for saved activities.
- **There is one row for each fix, and no `fine` rows.** A row exists only for a fix (`auto`) or an undone fix (`kept`, answer `keep`). There can be hundreds of thousands of activities without a fix. A `fine` row for each would have no use, and nothing would read it.
- **Where Headwind makes each fix.** The parser makes four of them, so it tells what it did. A parsed activity has `act['autoFixes']`, `{kind: {before, after, streamKey?}}` (`parser._fixes`, from `parse_fit`, `parse_tcx` and `parse_activity_file`). The helpers are in `parser`, because a reader must not import `services.checks`.
  - `auto.saved` writes them when the activity has its id. This occurs in the import (`import_rides._insert`), the Garmin sync and workouts (`services/garmin.py`), the phone upload (through the import) and an accepted re-import. For the re-import, `reimport.resolve` passes the columns that it wrote, so Headwind does not record a fix to a column that it did not change.
  - If the athlete kept a kind, the activity gets its `before` value again (`auto.as_kept`, also in the proposal of the re-import). Thus Headwind does not correct it again.
  - A crop removes all fixes except the sport of Zwift, because Headwind calculates the figures again from the part that stays. If Headwind uses the figures of Strava or Garmin, these remove the fix that they replace. Examples are the moving time of a Strava export, its distance if Headwind used the distance of the sensor, and a cropped Max Speed.
  - The start-up repairs skip kept rows, and use `auto.note` for their changes. They are `max_stats.fix_spiky_max_speed`, `fix_sensor_top_speed`, `fix_sensor_distance`, `moving_time.repair` and `repair_paused`, and `sport_fix.fix_misfiled`. If the newest entry already has the same `after`, `note` writes nothing. Thus a second run of a repair adds nothing.
- **`before` and Undo:**
  - `distance`: `before` is the total of the device, from the streams, which keep the distance of the device (`STREAM_KEY` `distance`). Undo restores the column. The charts follow, because `distance.shown_streams` uses the distance of the device while it is kept.
  - `top_speed`: `before` is the maximum of the device, if it was possible. If not, it is the maximum of the track with the sensor (the spike) in it.
  - `moving_time`: `before` is the time of the device. The history has it only if it is more than half away from the time of the track (`moving_time.logged`: device and track both above 0). Headwind always writes a time that replaces the time from Strava, with special words (`WHAT_STRAVA`, in `what` of the fix). Undo uses the recorded figures, also under an uplift day. If the calories were an estimate from this time, it estimates them again (`services/moving_time.put`).
  - `file_climb`: `before` is the climb of the file. Its altitude is `altitudeFile` in the streams. Thus Undo restores the heights and calculates the hill stats again (`changed()` with `heights`).
  - `zwift_sport`: `before` is the sport, through `convert.change_sport` (which keeps a copy set aside). It also has the start and zone, if the fix moved them.
  - Each undo also restores `averageSpeed`, if the distance or moving time changed. You can undo a fix while its `after` is the saved value (`can_undo`), and never if `before` is empty.
- **The kind now separates the climb from Strava and "Use Strava's climb".** The fix of the import is `file_climb` (automatic). The answer is `strava_climb` of `looks_wrong` (by the athlete).
  - Neither writes `rawData.fileClimb` or `altitudeDropped` now. The "the file said" line of the page comes from the history of one of them (`file_climb.file_said`, `looks_wrong.file_said`).
  - For older data, `file_climb.migrate` uses `Activity.createdAt`. The two came with 0.7.12 (`FIX_SINCE`, 2026-10-20 12:54:47), and before that only the answer could occur. For an activity saved after that time, it is the fix of the import (`auto`). For one saved before, or without a known time, it is the answer (`fixed`, unless it is `open` or `kept` since then).
  - If the climb no longer comes from Strava, Headwind only removes it from `rawData`. At that time, Headwind did not keep the removed altitude, so the undo of these restores only the figure.
- **The one-time pass** (database step 49) makes no copy, because an older Headwind needs nothing back. It would only lose the "the file said" line, and correct again a fix that was undone since then.
  - `auto.migrate` reads the distance and track of each activity one time, for the distance of the sensor and for the top speed.
  - For the distance (`distance.found`), the saved distance is the distance of the device minus the false part from the sensor, within 1 m.
  - For the top speed (`top_speed.found`), there is a sensor fault, and the saved maximum is below the possible maximum of the track. It has no `before`, so it has no Undo.
  - For earlier moving times and Zwift sports, Headwind kept nothing, so the pass cannot find them. One Tasks notice tells this.
- **The Tasks page.** `auto.notice` writes one **Fixed without asking** line (`startup:fixed_without_asking`) for the repairs of a start, and one for the pass. The line has the `count_text` of each kind, a sentence about the repair, and a link to `check=auto` (`routes/tasks.index` gives the row its `link`). The separate lines for the sensor distance, the two top speeds, the moving time and `fix_misfiled` are gone. (`fix_misfiled` keeps one for the segment efforts that it moved.)
- **The lists** have `check=auto` (**Fixed without asking**, between fixed and kept, `status='auto'`), with **Which fix** (`why=<kind>`).
- **The one-time flags.** `Settings.sanityAllSportsDone` became `looks_wrong.VERSION`. `looks_wrong.fill` checks again each activity with a row of a different version. On the Tasks page, it reports only the athlete's own activities that the new version flagged. Step 49 sets all rows to version 0 where the flag was 0, so that pass still runs one time. `sanity.scan_every_sport` is gone. The other one-time flags (`sensorDistanceDone` and so on) stay, because these kinds have no `fine` rows on which a version could mark the check.
- **The phone API stays at 14.** There is no new question, and the history joins the API in step 6.
- **Real data:**
  - We migrated the 20 Nov backup (5,206 activities) from step 10. Step 49 took 27 s and found one top speed (without Undo). The next start ran the one-time repair of the sensor distance, which corrected two activities. Each has a row, Undo and a Tasks line.
  - The data of 5002 (3,400 activities, at step 48) took 13 s. The step found two false distances (23.5 → 22.7 km and 43.9 → 34.2 km, the same as in the old Tasks line) and two top speeds. Each saved distance was the distance of the device minus the false part from the sensor, to the metre. Each top speed was that of the GPS.
  - The undo of one restored 43.9 km and its average speed, and the repair did not change it again. Neither has a `rawData.fileClimb`.

## Step 6 as built

- **The server** (`services/phone_checks.py`, API 17) does the calculations, so the two apps only draw:
  - `show` is on each finding that waits for an answer, for all kinds: `[{label, from_d, to_d, line}]`. It gives, for example, the stretches of a climb, the readings of a spike or the climbs of an uplift day in their order. The track in the detail has only 700 points and its charts 150, so an app cannot use the indices of the streams. `from_d` and `to_d` are positions on the charts, and `line` is that part of the track in full detail. The charts also keep the readings of a spike, which the reduction would usually remove.
  - `changes` is `checks.history` in words. It uses the macros of the web card (`templates/_change_figures.html`, which `_changes.html` also uses), so an app does not need to know a column or unit. To undo a change, an app uses `POST /activities/<id>/changes/<change>/undo`, which replies as an answer does.
  - `GET /findings?status=&kind=&offset=&limit=` (`listed`) gives the counts by kind, and the activities. Each activity has the titles of its findings and a line of figures. `limit=0` gives only the counts.
- **The apps** ask for the activity with `?inputs=1`. `FindingCard` has the lifts to select (it sends them as they are on screen). It has **Set the date** in a separate sheet, and its **Save** waits until the athlete selects a date. A new date can show that the activity is a copy. The screen then continues with the kept activity (the `id` of the reply).
- **Changes replaces the cards of the answered findings** (the "Heights partly from the map" of the climb, with its undo), as on the web. With a server before API 17, which sends no `changes`, the old cards stay.
- **To check** opens from a line at the top of the Activities list (`ToCheckView`, `ToCheckScreen`). It can show one kind only, so that the notices list can also open it.
- The function to answer many at a time stays on the web.
- **Real data** (3,425 activities, 526 waiting): the first page of the list took 0.8 s.

## Looks wrong: where, and Leave out the spike (after step 5)

- **Where** is `sanity.spikes`. Headwind calculates it from the streams when it reads the finding, so there is no database step.
  - It examines a top speed above the limit of the sport (`sanity.top_limit`: 129 km/h on a bike, 64 km/h on foot, and none for a swim or a ski day). It also examines a top heart rate above `MAX_HR`.
  - It finds the readings above the limit in `velocity_smooth` or `heartrate`. If there is no speed stream, it uses the speeds between GPS points from the distance. It adds the adjacent readings that are still far above the others (`SPIKE_NEAR`).
  - Each run of readings has its index, time, distance along the track, and words (`at`). It goes into `looks_wrong.spikes` of the finding. It also goes into `text` as a sentence, which is how the apps show it. The page shows each one with `showSpan`.
- **How real spikes look** (the data of 5002, the 20 Nov backup, and the export of a second athlete):
  - On foot, each flagged spike was one or two readings while the GPS found its position (102 km/h at 0:01, 80 km/h at 0:00). The distance of the device never included them. On one ride, the heart rate had 4 readings of 237 to 239 bpm.
  - If the distance did include it, it was not a spike. One walk ended with 25 s in a car, and one was half a drive.
  - Single GPS points far from the points before and after them occurred only on ski days. If Headwind removed points, each stream would become shorter, and segment efforts, `altitudeGround` and uplift spans would move. The distance would change by approximately 0 m.
- **The fix** (`spike`, "Leave out the spike", `sanity.leave_out_spikes`) is only for a spike (`fixable`). The readings above the limit must take a maximum of `SPIKE_MAX_S` in total. For a speed, the distance must not move with it (`SPIKE_SLACK_M`).
  - Headwind removes its readings from their stream and fills the space as it does when a sensor drops out (`parser._carried`). It keeps the recorded stream as `velocity_smoothRecorded` or `heartrateRecorded` (the `streamKey` of the change, with a comma between them if there are two).
  - It calculates `maxSpeed` or `maxHeartrate` again (`parser.extremes_from_streams` with `limits=`; 108 km/h for a ride, as `max_stats.fix_spiky_max_speed`). The distance, moving time and track stay as recorded.
  - `changed()` gets `track` (the uplift day reads the speed stream), `figures` and `body`. Headwind does not need to calculate derived data again.
  - Undo (`sanity.put_back_spikes`) restores the streams and figures while the recorded streams are still there.
  - If the streams do not have the top figure (it is only from the device), the fix is possible and leaves nothing out. If there are no streams, or if a long part or some minutes are above the limit, the text tells this and there is no answer.
  - `maxHeartrate` joins `FIGURE_COLUMNS`.
- **Real movement at the start or the end** (`crop`, "Crop off the last …", `looks_wrong.to_crop`). Headwind offers this if all these conditions are true:
  - Each run that it cannot leave out is within 10 minutes, or a quarter of the recording, of one end.
  - A minimum of half the recording stays.
  - The part that stays is below the limit.

  It is a crop as on the Crop page of the activity (`services/crop.py`). Thus its history entry has the kind `crop`, and its undo asks the question again. `ActivityCrop` keeps the full recording. The streams do not, because friends and the apps get them. The undo of an earlier fix waits for the undo of the crop (`crop.later_crop`).
- **The apps** need nothing new (API 14). `FindingCard` on iPhone and Android draws the answer from its id, label and confirm, and the position is in `text`. Step 6 added the display of a spike on the map and charts of the apps. TODO.md has a crop that the athlete selects.

## Open questions

The user must decide these before step 1. Each has a recommendation.

1. **Scope.**
   - Recommended in: the checks of the TODO, the type in Garmin, and the sport and gear of merged recordings (step 4). If not, an athlete still sees one question about the sport in three forms.
   - Recommended out: changes in Garmin Connect, and differences in a re-import. These compare two copies field by field and can delete. They stay on the Import page, as data from the sources. Segment choices and Strava bikes are about segments and gear, and not an activity.
2. **Do we list the corrections without a question** (`check=auto`), but not count them? Recommended: yes. A Tasks page notice links to the list.
3. **Is "kept" final**, also when the limits of a check change? Recommended: yes, as `flagDismissed` is today. A new reason is a new finding only if the new version of the kind says so.
4. **Does the history also record the edits of the athlete** (the sport, the start, the name, the bike)? Recommended: only the changes of the checks at first. The history also records a sport changed by hand, because this settles the sport kinds.
