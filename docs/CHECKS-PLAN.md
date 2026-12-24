# One way for every kind of check: design

**Status:** step 1 (the frame, with the climb moved onto it), step 2 (uplift days), step 3 (looks wrong), step 4 (the sport questions) and step 5 (the fixes made without asking) built 2026-12-20; step 6 (the phone apps) built 2026-12-24, which is all of them. The open questions at the end were settled as recommended. Where a step differs from the design below, **Step 1 as built** to **Step 6 as built** say so. Line numbers drift: the function names are the stable reference.

The checks grew one at a time. Each keeps its findings in its own place, asks in its own places and answers in its own way, and only some can be undone. This file sets out what there is today, one model for all of them, and the order to move them onto it. Each step keeps the answers athletes have already given.

## What there is today

### The checks the TODO names

| | Looks wrong | Uplift day | Climb against the map | Sport guess | Sensor distance | Top speed |
|---|---|---|---|---|---|---|
| Code | `services/sanity.py` | `services/uplift.py` | `services/elevation.py` | `services/sport_guess.py` | `services/sensor_distance.py`, `max_stats.fix_sensor_distance` | `max_stats.fix_spiky_max_speed`, `fix_sensor_top_speed`, `parser.sensor_fault` |
| When it runs | every save (`ingest.after_ride_added`, Garmin, friends' sync); every start for early dates (`flag_early`); once for every sport (`scan_every_sport`) | every save (`note`); start-up and the list filter fill the rest (`fill`) | on save when opted in and newer than `NEW_DAYS`; history from the Import page's Check (a job) | an upload whose file says no sport or "Biking" (`note`) | as the file is read; once for what was saved (`sensorDistanceDone`) | as the file is read; every start (spiky); once (`sensorTopSpeedDone`, `averageTopSpeedDone`) |
| Sports | every sport, friends' too; limits of their own for rides, runs, walks and swims | outdoor rides, downhill snow | not water, swims or virtual | uploads saved as rides | every sport with distance and GPS | rides (spiky); every sport (sensor) |
| Kept in | `Activity.flagReason`, `flagDismissed` | `UpliftGuess`; `Activity.uplift`, `upliftSpans`, `upliftRaw` | `ActivityElevationCheck`; `streams['altitudeGround']`, `['altitudeRecorded']`; `Activity.elevationSource`, `elevationGainRecorded` | `SportGuess` | nothing: the streams keep the device's distance | nothing |
| Asked? | yes | yes | yes | yes | no | no |
| Dashboard | its own card, with reason groups, Select and "delete the blips" | "Uplift days to check" | "Climbs to check" | "Sports to check" | no | no |
| Import page | no | no | `#terrain-elevation`, which answers many at once | `#sport-guess`, which answers all at once | no | no |
| List filter | none | `uplift=maybe` | `climb=check` | none | none | none |
| Activity page | banner at the top | question at the top, a card lower down once answered | question at the top, a card lower down once applied | inside the type card | the charts show the checked distance (`for_display`) | nothing |
| Phone API | no | no | `findings`, kind `climb` | no | no | no |
| Answers | It's right, Delete, Use the elapsed time, Set the date, Use Strava's climb | apply with the lifts ticked, Not an uplift day | Fix the stretches, Use the ground's, Keep | Use the guess, Keep | none | none |
| Kept to undo | `rawData.fileMoving`, `fileStart`, `fileClimb`, `altitudeDropped`, but nothing offers an undo; "It's right" can't be taken back | `upliftRaw`; clear or change the lifts ticked | `altitudeRecorded`, `elevationGainRecorded`; Use the recorded heights | nothing; change the sport back by hand | the device's distance in the streams; no undo | nothing |
| Re-runs | after the elapsed time: `uplift.refresh`; after setting the start: `duplicates.resolve` | after apply or clear: `segments.rescan_activity` | after apply or revert: `_heights_changed` runs uplift and sanity, then `rebuild_derived` | `convert.change_sport` runs sanity and clears an uplift day | sanity | sanity |

### Other fixes made without asking

- **Strava's climb in place of an impossible one** (`routes/import_rides._strava_climb_if_impossible`). The activity page shows it under the climb ("Strava's figure: the file said …"), but it can't be undone.
- **Moving time from the track** when the device's is seconds long or counts every stop (`parser.pick_moving_time`, `moving_time.repair`, `repair_paused`), or when Strava's counts every stop (`parser.strava_counted_stops`, `moving_time.take_stravas`, `repair_stravas`).
- **Sport of a ride in Zwift's made-up worlds** (`sport_fix.fix_misfiled`).
- **Strava's spellings** renamed to Headwind's (`sport_fix.fix_spellings`). This is a rename, not a correction, and stays out of the model.

The start-up repairs write one Tasks page row each, naming five of the activities they changed. No activity keeps a record of what was done to it.

### Questions about an activity that the TODO doesn't name

- **Garmin's type differs** (`services/sport_fix.py`, `SportFix`): the dashboard's "Sports to check", and the Import and Garmin pages.
- **The two merged recordings disagree about the sport** (`services/merged_sport.py`, `ActivityDuplicate.sportChecked`) **or the gear** (`services/merged_gear.py`, `gearChecked`): the dashboard, the Import or Gear page, and the activity's "also recorded by another device" card.
- **Changed or deleted in Garmin Connect** (`services/garmin_changes.py`) and **a re-import that differs** (`services/reimport.py`, `ImportChange`): the Import page and the activity page.
- **A Strava segment done on foot and by bike** (`segment_choice`) and **Strava bikes to match** (`strava_gear`): these are about a segment and gear, not an activity.

### How much there is

A real 3,425-activity history, with every activity checked against the terrain squares, has about **525 activities waiting**: 393 climbs, 129–147 possible uplift days and 6 that look wrong, with a few on more than one list. So the one list has to be filterable by kind and answerable many at a time, as the climb card on the Import page and the dashboard's flagged card are today.

## The model

### A finding

A finding is **what one kind of check found about one activity**. Each activity has at most one per kind, which is already how the apps key a finding (`Finding.id` is `kind`). A finding with several reasons, such as a ride that looks wrong for both speed and heart rate, is one finding that lists them.

Every finding is in one of these states:

| State | Meaning | Counted in "to check" | Shown on the activity page |
|---|---|---|---|
| `fine` | checked, nothing found | no | no |
| `open` | found something, waiting for the athlete | **yes** | the question card, at the top |
| `fixed` | the athlete chose a fix | no | history, with Undo |
| `kept` | the athlete said the recording is right, or undid an automatic fix | no | history: "You kept it as recorded" |
| `auto` | put right without asking | no (it has its own list filter) | history, with Undo |
| `skipped` | can't be checked, and asking again won't change that (the climb's `NotComparable`) | no | no |
| `failed` | the check went wrong; tried again later (the climb's `error`) | no | no |

The rules:
- **The state is the check's current verdict; history holds what was done.** If one answer puts right part of a finding (the elapsed time cures the speed, but the heart rate is still impossible), the finding stays `open` with fewer reasons, and the change goes into history.
- **An answer is never asked again.** `fixed`, `kept` and `auto` findings survive a change in the check's version and a re-run. Today's `flagDismissed` already works this way.
- **Undo puts the question back.** Undoing an athlete's fix sets the finding to `open`, as the climb's revert does now. Undoing an automatic fix sets it to `kept`: the athlete has said the recording is right, so it isn't fixed again.
- **No row means not checked yet**, at this version. That replaces `uplift._todo`, the climb's `_pending_rows` and the `Settings.*Done` once-only flags (below).

### Where it is kept

One table, `ActivityCheck`, which is `ActivityElevationCheck` made general (that table already has this shape):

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

A kind's bulky data stays where it is read:
- the climb's terrain profile and the recording stay in the streams (`altitudeGround`, `altitudeRecorded`);
- an uplift day's columns stay on `Activity` (`uplift`, `upliftSpans`, `upliftRaw`), because segments, the page and `uplift=yes` read them;
- **`Activity.flagReason` and `flagDismissed` stay as a mirror** of the looks-wrong finding. `SANE_SQL` (the speed and weather analytics in `routes/data.py`), a friend's activity page and the Recently deleted list read them. Only the looks-wrong kind writes them, in the same step as its row. Making the analytics read `ActivityCheck` directly can come later, as a separate change.

### What is kept to undo, and the history

A second table, `ActivityChange`, records each change a check made to an activity, and each answer:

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

- **Undo goes through the kind** (`undo(db, change)`), never a blind write of `before`. Derived data has to follow: segments, best efforts, an uplift day worked out again.
- **Only the newest change to a set of columns can be undone.** If a later change touched the same columns (the elapsed time, and then an uplift day that scaled it), the older one says "Undo the later change first". This keeps undo correct without layering every fix.
- **An uplift day stays a layer on top**, as it is now (`upliftRaw`, `refresh`): when a fix below it writes figures, `refresh` treats them as the recorded ones. The re-run hook below calls it.
- `rawData.fileMoving`, `fileStart` and `fileClimb` move into `ActivityChange` rows and are dropped from `rawData`. `stravaClimb` and `stravaMoving` stay: they record what Strava said, not something to undo.

Both tables follow the activity wherever it goes:
- the id-rename trigger, as `ActivityElevationCheck` has;
- moving an athlete (`services/athlete_data.py`, which lists `ActivityElevationCheck`, `SportGuess` and `UpliftGuess` today);
- **Recently deleted**: rows stay under the id while the activity is in the bin and go when it is purged. Today a restored activity loses its climb answer, because the delete trigger drops `ActivityElevationCheck`;
- a duplicate swap (`duplicates.swap`): findings belong to the recording they were found on, so they go with it.

### Asked, or put right without asking

Put right without asking only when all three hold:
1. the fix is sure enough that asking would only be noise;
2. what it replaces is kept, so it can be undone;
3. it shows on the activity page and in history.

Ask when the check is guessing, when more than one answer is reasonable, or when the fix throws something away.

| Kind | Asked? | Why |
|---|---|---|
| `looks_wrong` | ask | the limits say "impossible", not what the right figure is |
| `climb` | ask | the map is a surface model and misses narrow wooded valleys (`DEEP_M`) |
| `uplift` | ask | a hard e-bike climb can look like a lift |
| `sport` (guess from the pace) | ask | a slow ride beside a child moves like a run |
| `garmin_sport` (`sport_fix`) | ask | Garmin's type may be the one that's wrong |
| `merged_sport`, `merged_gear` | ask | either recording could be right |
| `distance` (sensor) | **auto** | 150 km/h on a bike is never real, and the streams keep the device's distance |
| `top_speed` | **auto** | the same; the spike's value is kept in `before` |
| `file_climb` (Strava's, when the file's is impossible) | **auto** | the file's can't be real; `before` keeps it |
| `moving_time` (from the track) | **auto**, logged only when it differs from the device's by more than half (always when it replaces Strava's) | a log line for every import's routine choice would be noise |
| `zwift_sport` | **auto** | nobody rides out at sea |

### What re-runs what

Today the knock-on effects are wired by hand: `_heights_changed`, `use_elapsed_time` calling `uplift.refresh`, `set_start` calling `duplicates.resolve`, `convert.change_sport` calling sanity and `uplift.clear`, and `reimport` calling all three. In the model, each kind declares what it **reads**, and each answer or automatic fix declares what it **writes**, in a few broad facets:

| Facet | What it covers |
|---|---|
| `sport` | `sportType` |
| `track` | the streams: GPS, time, the device's distance |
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
| `climb` | track, heights, sport | heights |
| `uplift` | track, heights, figures, sport | figures, heights |
| `looks_wrong` | figures, heights, start, body, sport | figures, heights, start |

One function, `checks.changed(db, act_id, facets)`, re-runs every kind whose reads meet the facets written, in the order of the table above: the sport, then the automatic fixes, then the questions, with `looks_wrong` last because it reads everything. It then rebuilds the derived data (`duplicates.rebuild_derived`) once, if the track, heights or figures changed. A re-run only touches `fine`, `open` and stale rows, never an answer, so nothing loops. The single exception is an uplift day's `refresh`, which works its figures out again; that matches what happens today.

As a safety net for any path that writes without calling `changed` (an import accepted, a repair, a sync), triggers mark the affected kinds' unanswered rows stale (`version = NULL`):
- on `ActivityStream` changes, generalising `UpliftGuess`'s triggers;
- on `UPDATE OF sportType, distance, movingTime, totalElevationGain, startDate` on `Activity`.

The next pass works them out again.

**Versions replace the once-only flags.** Each kind has a `VERSION`, as `uplift.GUESS_VERSION` does. When a check changes, its version goes up, and a background pass (`checks.fill`, a `services/jobs` job, in batches like `uplift.fill`) works out again every row at an older version, plus every activity with no row. `sensorDistanceDone`, `sensorTopSpeedDone` and `sanityAllSportsDone` then become version bumps. Each start-up repair's Tasks page notice stays, with a link to the list of what it changed. The climb check keeps its own opt-in job and request budget: its "fill" is that job.

### The answers

Every finding gives its answers in the shape the API already uses: `{id, label, confirm}`, the first being the one suggested. Three ids mean the same thing for every kind:
- `keep`: the recording is right. Never asked again.
- `undo`: the newest change goes back. The climb's `revert` stays as another name for it.
- `delete`: delete the activity. Offered by `looks_wrong` only (a blip, a recording with nothing in it).

The fixes are each kind's own: `stretches` and `ground` (climb), `elapsed`, `set_start` and `strava_climb` (looks wrong), `uplift` (uplift), and `use` (the sport kinds).

**An answer that needs input** says so: `input: {type: 'datetime', label, value}` for `set_start`, or `{type: 'lifts', options: [{t0, t1, gain_m, ticked}]}` for `uplift`. Its POST takes `{"input": …}`.
- Every answer that has a sensible default works without input. `uplift` with no input ticks the lifts the check found, which is what the page ticks first.
- An answer that has no default, such as `set_start`, is listed only when the request asks with `?inputs=1`. Apps from the api number that brings it send that (12 brought inputs with `lifts`, which has a default; the done-together work had taken 11). An older app never shows a button it can't send.

**Answering many at once** works per kind, since the fixes differ: pick activities with one kind open, then choose one of that kind's answers. `keep` works across kinds. This takes over from `elevation.answer_many` (the Import page's climb card), the dashboard's flagged card with its reason groups, and the bulk bar's `dismiss`, `climb`, `elapsed` and `uplift` buttons.

### The code

```
services/checks/__init__.py   the registry (KINDS, in re-run order), the schema, open_sql(kind), counts(db, rider_id),
                              for_activity(db, act_id) -> [finding], answer(db, act_id, kind, answer, input), undo(db, change_id),
                              changed(db, act_id, facets), record(db, ...) for ActivityChange, fill(db) for stale rows
services/checks/<kind>.py     one adapter per kind: KIND, VERSION, ASK, READS, FRIENDS (looks_wrong only), applies(sport),
                              find(db, row, streams) -> detail or None, finding(check, activity) -> {title, text, answers, extra},
                              answer(db, act_id, answer, input) -> facets written, undo(db, change)
```

The checks' own logic stays where it is (`sanity.reasons`, `uplift.climbs`, `elevation.bad_stretches`, `sensor_distance.checked_stream`). Each adapter calls into it, which is what makes it possible to move one kind at a time.

## Where the athlete meets them

**The dashboard** gets one card, **To check**, in place of seven:
- one line per kind with its count ("393 climbs far from the map's · 129 might be uplift days · 6 look wrong"), each linking to the list filtered to that kind;
- "Looks wrong" first, because it keeps activities out of the analytics;
- the "Delete the blips" shortcut stays on that line.

Friends' activities never count.

**The Import page** gets the same lines in its review section, in place of the climb card's answers, `#sport-guess`, `#garmin-sports` and `#sports`. The terrain card keeps its Check button and progress: that runs the climb check, it doesn't answer it.

**One list filter**, `check=`, on the activity lists:
- a kind (`looks_wrong`, `climb`, `uplift`, `sport`, …) or `any`;
- `auto` for what was put right without asking, and `kept` for what was kept as recorded.

It replaces `uplift=maybe` and `climb=check`; the old URLs go to the new filter. `uplift=yes` stays: it is a kind of activity, not a question. With a filter on, the bulk bar shows that kind's answers (the rows' `data-fixes` already does this for some).

**The activity page:**
- One **To check** card at the top lists each open finding: its title, its text, the kind's own part (the climb's figures and stretches, the uplift day's lifts to tick, the date to set) and its answers as buttons. Looks wrong comes first.
- One **Changes** card further down is the activity's history, newest first: what was changed, when, whether "you" or "automatically", and Undo on each that can be undone.
- The uplift day's runs view and the climb chart's "(from the map)" label stay: they show the activity, they don't ask anything.
- The small "the file said …" lines under the stats come from the history.

**The phone API:**
- `findings` in `GET /api/v1/activities/<id>` lists every kind's open and undoable findings. The apps' `FindingCard` already draws a kind it doesn't know from the server's title, text and answers.
- `changes` gives the history.
- `POST …/findings/<kind>/<answer>` answers any kind, with `{"input": …}` when the answer has an input.
- `GET /api/v1/findings?status=open&kind=` is the to-check list, for app parity.
- The API version goes up when the first kind beyond the climb joins: to 12, with the uplift day (11 went to the done-together work first).

## The order of work

Each step is a release on its own, with its CHANGELOG entry, README and `docs/UI.md` updates, and tests that the step's existing answers come through.

1. **The frame, with the climb moved onto it.**
   - Add `ActivityCheck` and `ActivityChange`, and copy `ActivityElevationCheck` across: `review`→`open`, `applied`→`fixed` (answer from `elevationSource`), `dismissed`→`kept`, `checked`→`fine`, `skipped` and `error`→`skipped` and `failed`. Write a `fixed` row's history from `elevationGainRecorded`, then drop the old table.
   - Add the registry, `changed()` in place of `_heights_changed`, the To check and Changes cards on the activity page, the `check=` filter (with `climb=check` sent to it), the dashboard's To check card (climb line only), and the API's `_findings` from the registry.
   - The climb is first because it already has this shape and is already in the API. The apps need no change.
2. **Uplift days.**
   - Copy them across: `UpliftGuess` with `suggest=1` and `uplift` NULL→`open`, `suggest=0`→`fine`, `uplift=1`→`fixed`, `uplift=0`→`kept`. An uplift day's history comes from `upliftRaw`.
   - The question moves into the To check card; `uplift=maybe` goes to `check=uplift`; the dashboard line moves into the To check card.
   - It joins the API with `uplift`, `keep` and `undo`, and api 12 with the `lifts` input.
3. **Looks wrong.**
   - Copy it across: `flagReason` set and not dismissed→`open` (the reason groups go into `detail`), `flagDismissed`→`kept`. `rawData.fileMoving`, `fileStart` and `fileClimb` become `ActivityChange` rows.
   - The banner and the dashboard card become the To check card and the list. The reason groups become a choice inside `check=looks_wrong`.
   - It joins the API with `datetime` for `set_start`. The mirror columns stay.
4. **The sport questions**: the sport guess, Garmin's type and the merged recordings' sport, then the merged recordings' gear. This removes the dashboard's "Sports to check" and the merged-gear line.
5. **The fixes made without asking**: the sensor distance, the top speed, Strava's climb, the moving time and Zwift's sport.
   - Each becomes an `auto` kind with history and Undo.
   - A one-off pass finds the activities already fixed, where it still can: the streams keep the device's distance, and `rawData` keeps the file's climb. It writes their rows.
   - A top speed fixed before this has nothing kept of its spike, so its row says what was done but offers no Undo.
6. **The apps**: the `datetime` and `lifts` inputs in `FindingCard` on iPhone and Android, the Changes list on the activity screen, and a To check list (`GET /api/v1/findings`).

After step 1, a kind not yet moved keeps its old card and old filter until its own step.

## Step 1 as built

- `services/checks/__init__.py` holds the registry (`kinds()`), both tables, `counts`, `findings`, `answer`, `answer_many`, the history (`record`, `history`, `mark_undone`, `undo`) and `changed()`. `services/checks/climb.py` adapts the climb check in `services/elevation.py` to it and holds `migrate`, database step 45. The checks not moved yet are re-run by `changed()` through `_RERUN` (the uplift day, then "looks wrong").
- There is no delete trigger. The rows stay while an activity is in Recently deleted or set aside behind another recording, and `prune()` drops those of activities gone for good at every start.
- A history entry's `what` is words only. Its figures are kept in `before` and `after`, and `templates/_changes.html` formats them in the athlete's units of the day, so a change of units doesn't leave old entries in the old ones.
- When a climb fixed from the map is checked again (the privacy-zone recheck, `elevation._keep_answer`), the history entry's `after` is updated in place, not given a second entry, so Undo still goes back to the recording.
- The phone API's number is unchanged. `undo` is accepted beside `revert`, and nothing new is needed by the apps. `changes` (the history) and answers with an `input` join the API in the step that first needs them.
- The Import page keeps its climb list, with Tick all, answering through `routes/checks.answer` and `back`. Answering many from the activity lists' selection bar comes with step 3, as the bar already has "looks wrong"'s buttons.
- The old routes `/activities/<id>/elevation/apply`, `keep` and `revert`, and `templates/_elevation.html`, are gone. `climb=check` still finds the climbs waiting; `climb=map` stays, as a kind of activity, not a question.

## Step 2 as built

- `services/checks/uplift.py` is the kind: `note`, `fill` and `missing` (from `services/uplift.py`, which keeps the detection, `apply`, `clear`, `refresh`, `runs` and `page`), `finding`, `answer`, `answer_many`, `count`, `not_one`, `forget`, `can_undo`, `undo`, `rerun` (in place of `checks._rerun_uplift`) and `migrate`, database step 46 (with a copy of the database first). `Activity.uplift` stays the mirror, written only with the row: 1 with `fixed`, 0 with `kept`.
- **Keeping it fresh: stale rows, not `changed()` alone.** `UpliftGuess`'s triggers threw a guess away when an activity's streams changed. Many paths write streams without calling `changed()` (a sync, an import accepted, a merge, a repair), so triggers stay: `checks.ensure_schema` makes them for every kind with `REFILL = True` (the uplift day only; the climb costs terrain lookups and has its own job). On an `ActivityStream` insert, update or delete, and on `UPDATE OF sportType` on `Activity`, they set `version = NULL` on the kind's `fine` and `open` rows; an answered row is never touched. At every start, a row at another `VERSION` is marked so too, so a version bump needs nothing else. A stale row is not checked yet: `status_sql`, `open_sql` and `counts` leave it out, the next `note` (an import, the climb's answers) or `fill` (the start-up pass, and up to 8 s when the list asks for `check=uplift`) works it out again. The triggers on the other figures (`distance`, `movingTime`, ...) that the design lists aren't made: the uplift day reads the track, and its figures follow through `rerun`. `changed()` still re-runs it after an answer elsewhere; `changed(..., by=kind)` skips the kind whose answer wrote the facets, as an uplift day would otherwise take its own figures for the recorded ones.
- An `open` row's `detail` is the climbs found (`{climbs: [{t0, t1, gain_m, secs, vam, why, lift}]}`), so the question and the API's `lifts` input need no track read. Rows moved from `UpliftGuess` have none, and a day with no row yet is worked out from the track when its page or the API asks (without writing), as the page did before.
- **Answers.** `uplift` counts the day, from any state: with an input, the lifts it ticks (the API's `[{t0, t1, ticked}]`, the page's `t0-t1` checkboxes); without, the lifts found, or for a day counted already the ones it has. Counting a counted day again (new lifts) updates its history entry's `after` in place, as the climb's re-check does, so Undo still goes to the figures as recorded. `keep` works from any state but kept, a counted day included ("Not an uplift day" under its runs): the figures go back, the counted entry is marked undone, and a keep entry is added. `undo` takes a counted day back and works it out again, so it is `open` (or `fine`, for a day the check never offered). A sport uplift days aren't for (`convert.change_sport`) drops the row (`forget`).
- **Undo order.** An uplift day writes every one of its figures, so a climb fixed from the map before it waits ("Undo the later change first") until the day is undone. The elapsed-time fix isn't in the history until step 3; until then an uplift day counted after it takes the fixed moving time as recorded, and undoing the day goes back to it. Once step 3 records the fix, it waits for the day's undo the same way.
- The history's figures leave out a column whose value didn't change (an uplift day's top speed, often).
- The page: the question is `templates/_check_uplift.html` in the To check card, the lifts to tick in a "Pick the lifts yourself" table (`templates/_uplift_lifts.html`, shared with the uplift card) whose checkboxes belong to the answer's form by `form="answer-uplift-uplift"`; each answer form in `_checks.html` has that id. An empty hidden `input` beside them says "sent with none ticked". The uplift card further down keeps the runs, "Save the lifts" and "Not an uplift day" (both now answers of the check), and the collapsed "A bike park or uplift day?" for a day not asked; it hides while To check asks. `routes/activities.set_uplift` is gone; `checks.answer` and `checks.undo` are allowed in demo mode, as `set_uplift` was.
- The lists: `uplift=maybe` and `climb=check` redirect (`activity_filters.OLD_ARGS`, `routes/dashboard._old_filter`); `uplift=yes` stays. The selection bar's **Uplift…** answers through the kind (`count`, `not_one`); answering many through `checks.answer_many` from the bar waits for step 3, as planned.
- The phone API is at 12: `uplift` in `findings` with `uplift`, `keep` and `undo`, and the `lifts` input on `uplift`. The apps draw it from the title, text and answers; ticking lifts in them is step 6.
- On a real 3,425-activity history (2,103 rides and ski days), step 46 took 0.01 s; the 147 days waiting stayed 147, and on a copy with four days counted, those four came through `fixed` with their history. Working every row out again (a version bump) took 15 s and found the same 147.

## Step 3 as built

- `services/checks/looks_wrong.py` is the kind: `note` (the check itself, which `sanity.flag` now calls, so every path that flagged an activity writes its row too), `rerun`, `finding`, the answers (`keep`, `use_elapsed`, `use_strava_climb`, `set_start`, `delete`), `can_undo`, `undo`, `file_said` and `migrate`, database step 47 (no copy: the mirror columns stay, so an older Headwind still finds what was flagged and kept). `services/sanity.py` keeps the limits and the fixes' mechanics, which now return what they changed instead of writing `rawData`; `sanity.dismiss` and the routes `/flag/dismiss`, `/climb/strava`, `/moving/elapsed` and `/start` are gone, and so are the dashboard's flagged card, `static/js/flagged.js` and the banner's scripts.
- **The mirror.** `note` is the one place `flagReason` is written, with the row; `keep` the one that sets `flagDismissed`. A kept row keeps the reasons it was kept despite in `detail`. Rows are written for friends' activities too (they're checked on every sync), and never counted: `counts` joins on the athlete.
- **Statuses.** `fine`, `open`, `kept` and `fixed`, as designed. Only `kept` is final, as `flagDismissed` was: a `fixed` one that looks wrong again later (an import accepted, a sport changed) is `open` again, as it was flagged again before. A fix that cures part of it leaves it `open`, its `detail` the reasons left.
- **No stale rows.** It runs on every save of every sport already, and `changed()` runs it last, so it has no `REFILL` and no `VERSION` pass; `scan_every_sport`'s once-only flag stayed until step 5, which made it this kind's `VERSION`. Its `fill` runs at every start, after the repairs, for an activity with no row: a recording set aside before step 47 and swapped in since comes without one (on the 20 Nov backup, the 12 Zwift rides `repair_app_routes` swapped in for Garmin's copies). A swap after the step brings its row back with it.
- **On real data**: the 20 Nov backup (5,206 activities, two athletes) came through with Tom's 34 waiting (the empty Apple Health copies, all "nothing recorded"), the friend's 10 waiting and not counted, 5 kept, the one moving time put right with an entry that undoes to 9 s, and the mirror matching every row.
- **The order the athlete meets the kinds** is `SHOWN` (`checks.shown`), separate from the re-run order: "looks wrong" is first in `counts`, `findings` and so the dashboard, the page and the API, and last in `changed()`.
- **`changed(..., columns=)`** passes the columns a fix wrote when they're fewer than its facets stand for, so an uplift day counted already takes the elapsed time's moving time and speed as recorded and keeps its distance. `rerun` takes it on every kind.
- **History and undo.** Each fix writes `before` and `after` (`movingTime` and `averageSpeed`; `totalElevationGain`; `startDateLocal`, `startDate` and `timezone`), and `startDateLocal` joins `FIGURE_COLUMNS`, shown as a date and time. A fix can be undone while what it wrote is still what's saved (`can_undo`): an uplift day counted over the elapsed time moves the moving time on, so that fix waits for the day's undo; a date set waits while a copy is set aside behind it on its new date. Undoing a date moves the start back through `start_times.move_local` (`sanity.move_start`), working the UTC start out from the zone for an answer moved from `fileStart`, which kept only the local one. **Use Strava's climb** keeps the altitude it drops under the streams' `altitudeFile` (the change's `streamKey`), and its undo puts it back.
- **What moved.** `flagDismissed`→`kept` with a keep entry dated by `updatedAt`, `flagReason`→`open` with its reasons and groups, every other activity `fine`; `rawData.fileMoving` and `fileStart` became `elapsed` and `set_start` entries (the activity `fixed` by them unless it's `open` or `kept`) and left `rawData`. **`rawData.fileClimb` stays**: the import's own Strava climb (`import_rides._strava_climb_if_impossible`) writes it too, and the two can't be told apart, so it moves with step 5's automatic `file_climb`. From now on "Use Strava's climb" writes only its history entry. The page's "the file said" lines come from the history (`file_said`), the climb's from `fileClimb` when the history has none.
- **The page**: `templates/_check_looks_wrong.html` in the To check card, after its reasons (`text_first`), says what the elapsed time and Strava's climb would give, and holds the date field of **Set the date**, tied to its form by `form=`. **Delete** is `btn-danger-quiet`; after it, or after a date set makes it a copy of another, `routes/checks.answer` goes to the list it came from or to the copy kept. An input that can't be used (a date in the future too) is a flash on the page, for every kind, in place of a 409 page. Delete is refused in demo mode, where deleting is off.
- **The lists**: `check=looks_wrong`, with `why=<group>` (`activity_filters.WHY`, from `sanity.GROUPS` over `detail.groups`) shown only beside it. A row of any list says why it looks wrong (`.act-flag`; `_activities` reads `flagReason`). The selection bar: with `check=<kind>`, the kind's `MANY` answers, posted to `routes/checks.answer_many` (not allowed in demo mode, as the bar's other actions aren't); `climb` has them too. Without one, **It's right** is "looks wrong"'s `keep`. The bar's `dismiss`, `climb` and `elapsed` actions and its `data-fix` buttons are gone; the **Uplift…** choice stays on every list.
- **The phone API is at 13**: `looks_wrong` first in `findings`, with `elapsed`, `strava_climb`, `keep` and `undo`; `set_start` with its `datetime` input only with `?inputs=1`, on the activity and on the answer's POST (whose reply's `id` is the one kept, as a date set can find it a copy). `delete` is the web page's only: the apps delete from the activity's menu, and an app answering it would be left on an activity that's gone. A date that can't be right is a 409 with its reason.
- Not done here: the Import page has no To check lines yet (it kept its climb list in step 1), and the analytics still read the mirror (`SANE_SQL`), as planned.

## Step 4 as built

- **Two kinds, not four.** `services/checks/sport.py` (`sport`) is one question, "what sport was this?", with up to three sources of evidence in its row's `detail` (`{"says": [...]}`): `pace` (the sport guess: `sport_guess.note` writes it here), `garmin` (Garmin's type: `sport_fix` proposes it here, from the check with Garmin and from `from_seen` at every start) and `other` (a recording set aside behind it says another sport: `merged_sport.conflicts`). They are one kind because every answer to one answers them all: whichever sport the athlete picks settles the sport. Sources that agree give one **Use <sport>** (`use`); sources that don't give a button each, with the source's id (`garmin`, `other`, `pace`). `services/checks/merged_gear.py` (`merged_gear`) is its own kind: it is about the gear, which no other check reads, so it writes no facet (`WRITES` is empty) and re-runs nothing; it reads only the sport (a ride is compared by bike, anything else by kit). It has `enabled(rider_id)` (the Gear feature), which `counts`, `findings` and the answers honour.
- **Kept fresh on read, not by triggers.** The copies set aside change on many paths (an import, a swap, a delete, Garmin's changes), so each kind has a cheap `refresh` (what the dashboard counted on every load before): `counts`, a list with `check=sport` or `merged_gear`, the activity's findings and every start call it. `changed()` re-runs the sport's row after a change of sport (`READS` and `WRITES` are `sport`), and the gear's (`READS` is `sport`).
- **The order.** `kinds()` re-runs `sport` and `merged_gear` first, as a sport answered may settle the climb, the uplift day and "looks wrong"; `SHOWN` puts the sport after "looks wrong" and the gear last.
- **A sport changed by hand.** `sport.change` is the one way an answer, the type card, the selection bar's **Type…**, the phone's `POST /activities/<id>/sport`, the bulk tool and Garmin's changes change the sport: it goes through `convert.change_sport`, writes an `ActivityChange` with the sport, gear, calories and name before and after (`set` by hand, with what the athlete chose), and settles the row (`fixed`, answer `set`). `convert.change_sport` calls `checks.changed()` in place of `sanity.flag`, so the other kinds re-run on every path. A copy set aside is kept when the new sport is the one it says, and thrown away when a ride becomes something else and it says the old one (the answer's `confirm` warns); by hand, a ride with a copy set aside is still refused until that's settled (convert's "settle that first"), except for Garmin's changes, whose copies are the same session.
- **Undo** puts back the sport through `convert` and the bike, kit, calories and name from `before`, then the row is worked out again, so the question is asked again with what still stands. It waits while a later change wrote the sport.
- **Keep is for good**, for every source: a new copy set aside later that says yet another sport doesn't ask again (on the 20 Nov backup, one activity with a Row copy kept as a Trail run also had a Run copy the old card would have asked about too).
- **The words.** Copies that say the same sport are one sentence ("Strava and Phone or file recorded it as Swim; Garmin as Open-water swim."), and `sport_fix.what_changes` says what the change would do in the conditional ("Changed to Swim, it would count as Swim …"): placed after the evidence, the old present tense read as what had happened already.
- **What moved** (database step 48, with a copy of the database first, as an older Headwind would make SportGuess and SportFix again, empty, and ask again what was answered): `SportGuess` and `SportFix` pending rows become `pace` and `garmin` evidence on `open` rows, their `kept` rows `kept` with a keep entry; `ActivityDuplicate.sportChecked` becomes a `kept` sport row for the activity kept (one per activity, however many copies were checked), and `gearChecked` a `kept` gear row; then `SportGuess` and `SportFix` are dropped. The two columns stay, and nothing reads them now.
- **What went**: the dashboard's **Sports to check** and **Gear to check** cards, the Import page's Garmin types, sport guess and sports cards (now its own **To check** card, with a line for each kind), the Garmin **Activity types** page's review form (it says how many are asked and links to `check=sport&why=garmin`), `gear/merged` and its template, the activity page's sport guess and the duplicates card's "Different bike" and "Different sport", `merged_sport.groups`, `count`, `use_other` and `keep`, `merged_gear.count`, `use_other` and `keep`, `sport_guess.pending` and `answer`, and `sport_fix.apply` and `ensure_schema`.
- **The lists**: `check=sport` with **Says who** (`why=pace`, `garmin` or `other`; `ActivityFilters.WHY` is now a dict by kind), and `check=merged_gear`. The selection bar has **Use the sport suggested** (those whose sources disagree are left) and **Keep the sport they have**, and the gear's **Use the other recording's gear** and **Keep**.
- **The phone API is at 14**: `sport` and `merged_gear` in `findings`, answered at `POST /api/v1/activities/<id>/findings/<kind>/<answer>`; a sport changed with `POST /activities/<id>/sport` is kept in the history and settles the sport's question. The apps show them as they show any kind.
- **On real data**: the 20 Nov backup, migrated from step 10 to 48 (2 minutes for all of it), kept all 745 of its merged-sport answers as 479 `kept` rows (one per activity) and its 3 merged-gear answers as 2, each with its history entry; 96 were asked (91 from another recording, mostly a Trail run, a pool or open-water swim or an e-mountain bike ride whose copy says the plainer sport, and 5 from Garmin's type), one fewer than the old cards would have asked (the Row/Run activity above). Answering two from the list's selection bar and undoing one did as it should. 5002's data (step 47) came through with one question.

## Step 5 as built

- **Five kinds, `ASK = False`.** `services/checks/distance.py`, `top_speed.py`, `moving_time.py`, `file_climb.py` and `zwift_sport.py`, with what they share in `services/checks/auto.py`. `checks.asked()` is the kinds with `ASK` true: the To check choices, `counts` and `findings` read it, so these never ask, never count and never reach the phone API's `findings`. `kinds()` re-runs them after `sport` and `merged_gear` and before the questions (`zwift_sport`, `distance`, `top_speed`, `moving_time`, `file_climb`); `SHOWN` puts them last (90 to 94). They have no `rerun` and no `fill`: a fix is made where the figures are made, not by re-checking.
- **One row per fix, no `fine` rows.** A row exists only where a fix was made (`auto`), or was undone (`kept`, answer `keep`). With hundreds of thousands of activities never fixed, a `fine` row each would only be noise, and nothing would read it.
- **Where each fix is made.** The parser makes four of them, so it says what it did: a parsed activity carries `act['autoFixes']`, `{kind: {before, after, streamKey?}}` (`parser._fixes`, from `parse_fit`, `parse_tcx` and `parse_activity_file`; the helpers live in `parser`, as a reader may not import `services.checks`). `auto.saved` writes them once the activity has its id: the import (`import_rides._insert`), Garmin's sync and workouts (`services/garmin.py`), the phone's upload (through the import) and a re-import accepted (`reimport.resolve`, which passes the columns it wrote, so a fix to a column it left alone isn't recorded). A kind kept by the athlete gets its `before` back instead (`auto.as_kept`, also in the re-import's proposal), so it isn't put right again. A crop drops every fix but Zwift's sport, as the figures are worked out again from what's left; Strava's or Garmin's own figures, where they're used, drop the fix they replace (a Strava export's moving time, its distance when the sensor's was used, a cropped Max Speed). The start-up repairs (`max_stats.fix_spiky_max_speed`, `fix_sensor_top_speed`, `fix_sensor_distance`, `moving_time.repair` and `repair_paused`, `sport_fix.fix_misfiled`) skip kept rows and `auto.note` what they change. `note` writes nothing when the newest entry already says the same `after`, so a repair that runs again stays quiet.
- **`before` and Undo.** `distance`: the device's total, from the streams (which keep the device's distance, `STREAM_KEY` `distance`); its undo puts the column back, and the charts follow, as `distance.shown_streams` uses the device's while it's kept. `top_speed`: the device's maximum when it was plausible, else the track's with the sensor (the spike) left in. `moving_time`: the device's, written to the history only when it's more than half away from the track's (`moving_time.logged`: device and track both above 0); one that replaces Strava's is always written, with its own words (`WHAT_STRAVA`, carried in the fix's `what`). Its undo works on the figures as recorded, under an uplift day too, and estimates the calories again where they were estimated from it (`services/moving_time.put`). `file_climb`: the file's climb, with its altitude kept under the streams' `altitudeFile`, so its undo puts back the heights and works out the hill stats again (`changed()` with `heights`). `zwift_sport`: the sport, through `convert.change_sport` (keeping a copy set aside), and the start and zone when the fix moved them. Each undo also puts back `averageSpeed` where the distance or moving time changed. A fix can be undone while its `after` is what's saved (`can_undo`), and never when `before` is empty.
- **Strava's climb and "Use Strava's climb" are told apart by kind from now on**: the import's fix is `file_climb` (automatic), the answer `looks_wrong`'s `strava_climb` (by the athlete). Neither writes `rawData.fileClimb` any more, nor `altitudeDropped`; the page's "the file said" line comes from either's history (`file_climb.file_said`, `looks_wrong.file_said`). For what was saved before, `file_climb.migrate` goes by `Activity.createdAt`: both came with 0.7.12 (`FIX_SINCE`, 2026-10-20 12:54:47), the answer being the only one before then; an activity saved since, the import's fix (`auto`), before (or not known), the answer (`fixed` unless `open` or `kept` since). A climb no longer Strava's only leaves `rawData`. Its dropped altitude wasn't kept then, so those undo the figure only.
- **The one-off pass** (database step 49, no copy: an older Headwind needs nothing moved back; it would only lose the "the file said" line, and put right again a fix undone since). `auto.migrate` reads each activity's distance and track once, for both the sensor's distance (`distance.found`: the saved distance is the device's less what the sensor made up, within 1 m) and the top speed (`top_speed.found`: a sensor fault, and the saved maximum below the track's plausible one; no `before`, so no Undo). Moving times and Zwift's sports put right before kept nothing, so they can't be found. One Tasks notice says so.
- **The Tasks page.** `auto.notice` writes one **Fixed without asking** line (`startup:fixed_without_asking`) for a start's repairs and one for the pass, with each kind's `count_text` and a sentence on what a repair did, linked to `check=auto` (`routes/tasks.index` gives the row its `link`). The sensor distance's, the spiky and sensor top speed's, the moving time's and `fix_misfiled`'s own lines are gone (`fix_misfiled` keeps one for segment efforts it moved).
- **The lists**: `check=auto` (**Fixed without asking**, between fixed and kept, `status='auto'`) with **Which fix** (`why=<kind>`).
- **The once-only flags.** `Settings.sanityAllSportsDone` became `looks_wrong.VERSION`: `looks_wrong.fill` checks again an activity whose row is at another version, and reports on the Tasks page only the athlete's own activities a version bump newly flagged; step 49 sets every row to version 0 where the flag was 0, so that pass still runs once. `sanity.scan_every_sport` is gone. The other once-only flags (`sensorDistanceDone` and the rest) stay: these kinds keep no `fine` rows that a version could mark as checked.
- **The phone API stays at 14**: nothing new is asked, and the history joins the API in step 6.
- **On real data**: the 20 Nov backup (5,206 activities), migrated from step 10, took 27 s for step 49 and found one top speed (no Undo); the start after it ran the sensor distance's once-only repair, which put right two, each with a row and Undo, and a Tasks line for each. 5002's data (3,400, at step 48) took 13 s and found two made-up distances (23.5 → 22.7 km and 43.9 → 34.2 km, what the old Tasks line listed) and two top speeds; each saved distance was the device's less what the sensor made up, to the metre, and each top speed the GPS's. Undoing one put back 43.9 km and its average speed, and the repair left it alone after. Neither has a `rawData.fileClimb`.

## Step 6 as built

- **The server** (`services/phone_checks.py`, api 17) does the working out, so both apps only draw:
  - `show` on each finding waiting for an answer: `[{label, from_d, to_d, line}]`, for any kind (a climb's stretches, a spike's readings, an uplift day's climbs in order). The detail's track is thinned to 700 points and its charts to 150, so indices in the streams mean nothing to an app: `from_d` and `to_d` are places on the charts, and `line` is that part of the track at full detail. The charts also keep a spike's own readings, which thinning would usually drop.
  - `changes`: `checks.history` in words, from the web card's own macros (`templates/_change_figures.html`, which `_changes.html` uses too), so an app needs to know no column or unit. Undone at `POST /activities/<id>/changes/<change>/undo`, which replies as an answer does.
  - `GET /findings?status=&kind=&offset=&limit=` (`listed`): the counts by kind, and the activities, each with its findings' titles and a line of figures. `limit=0` gives the counts alone.
- **The apps** ask for the activity with `?inputs=1`. `FindingCard` has the lifts to tick (sent as they are on screen) and **Set the date** in a sheet of its own, whose **Save** waits until a date is chosen. A date set can find the activity a copy of another: the screen then goes on with the one kept (the reply's `id`).
- **Changes takes the place of the answered findings' cards** (the climb's "Heights partly from the map", with its undo), as on the web. From a server before api 17, which sends no `changes`, the old cards stay.
- **To check** opens from a line at the top of the Activities list (`ToCheckView`, `ToCheckScreen`), of one kind when given one, for the notices list to open too.
- Answering many at once stays on the web.
- **On real data** (3,425 activities, 526 waiting): the list's first page took 0.8 s.

## Looks wrong: where, and Leave out the spike (after step 5)

- **Where** (`sanity.spikes`, worked out from the streams when the finding is read, so no database step): for a top speed over the sport's limit (`sanity.top_limit`: 129 km/h on a bike, 64 km/h on foot; none for a swim or a ski day) and a top heart rate over `MAX_HR`, the readings over it in `velocity_smooth` (or, with no speed stream, the speeds between GPS points from the distance) or `heartrate`, widened to those beside them still far above the rest (`SPIKE_NEAR`). Each run of them has its index, time and distance along, and its words (`at`), and goes into the finding's `looks_wrong.spikes` and, as a sentence, into its `text`, which is how the apps show it. The page picks each out with `showSpan`.
- **How real spikes behave** (5002's data, the 20 Nov backup, a second athlete's export): on foot, every one flagged was one or two readings as the GPS settled (102 km/h at 0:01, 80 km/h at 0:00) that the device's distance never counted; a ride's heart rate was 4 readings of 237 to 239 bpm. What the distance did count wasn't a spike: a walk that ended with 25 s in a car, and one that was half a drive. Lone GPS outliers (a point far from both its neighbours) turned up only on ski days. So dropping points, which would shorten every stream and move segment efforts, `altitudeGround` and uplift spans, would have changed the distance by about 0 m.
- **The fix** (`spike`, "Leave out the spike", `sanity.leave_out_spikes`): only for a spike (`fixable`: at most `SPIKE_MAX_S` over the limit in all, and for a speed a distance that didn't move with it, `SPIKE_SLACK_M`). Its readings are left out of their stream and filled as a sensor's dropout is (`parser._carried`), the stream as recorded kept under `velocity_smoothRecorded` or `heartrateRecorded` (the change's `streamKey`, comma-separated when both), and `maxSpeed` or `maxHeartrate` worked out again (`parser.extremes_from_streams` with `limits=`; a ride's 108 km/h, as `max_stats.fix_spiky_max_speed`). The distance, moving time and track stay as recorded. `changed()` gets `track` (the uplift day reads the speed stream), `figures` and `body`; nothing derived needs working out again. Undo (`sanity.put_back_spikes`) puts the streams and figures back while the recorded streams are still there. A top figure the streams don't have at all (the device's own) is fixable with nothing left out. With no streams, a stretch, or minutes over, the text says so and there's no answer. `maxHeartrate` joins `FIGURE_COLUMNS`.
- **Real movement at the start or the end** (`crop`, "Crop off the last …", `looks_wrong.to_crop`): when every run that can't be left out is within 10 minutes, or a quarter of the recording, of one end, at least half is kept, and what's left is under the limit. It is a crop like one made on the activity's Crop page (`services/crop.py`), so its history entry has the kind `crop` and its undo asks the question again. The whole recording is kept in `ActivityCrop`, not in the streams, which friends and the apps are sent. An undo of an earlier fix waits for the crop's (`crop.later_crop`).
- **The apps** need nothing new (api 14): `FindingCard` on iPhone and Android draws the answer from its id, label and confirm, and the where is in `text`. Picking a spike out on the apps' map and charts came with step 6; a crop of your own choosing is left in TODO.md.

## Open questions

These are the user's to decide before step 1. Each has a recommendation.

1. **Scope.**
   - Recommended in: the TODO's checks, and Garmin's type and the merged recordings' sport and gear (step 4). Otherwise an athlete still meets one question about the sport in three shapes.
   - Recommended out: changes in Garmin Connect and re-import differences. These compare two copies field by field and can delete; they stay on the Import page as what came from the sources. Segment choices and Strava bikes are about segments and gear, not an activity.
2. **Should what was put right without asking be listed** (`check=auto`) and not counted? Recommended: yes. A Tasks page notice links to it.
3. **Is "kept" final** even when a check's limits change? Recommended: yes, as `flagDismissed` is today. A new reason found later is a new finding only if the kind's version bump says so explicitly.
4. **Should history also record the athlete's own edits** (the sport, the start, the name, the bike)? Recommended: only the checks' changes and the answers at first. A sport changed by hand is recorded too, because it settles the sport kinds.
