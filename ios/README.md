# Headwind for iPhone and Apple Watch

A native SwiftUI companion for a Headwind server, on the server's phone API and pairing (`routes/api_v1.py`,
`routes/phones.py`). It needs a server whose `/api/v1/ping` says `api` 3 or more (Headwind 0.7.47-beta or later): pairing
with an older one is refused, and an app already paired with one says the server needs updating.

| Tab | Shows | Endpoint |
|---|---|---|
| Today | What's waiting for you and the news (a count on the tab, a card with the most urgent, and the web dashboard's list behind it and the bell, with Not now and Dismiss: `Notices/`), Calories ring (eaten / goal / burned), macros, water, steps, your goals and the challenges under way (place, total, who leads), weight and its trend (tap it for the weight trend: a chart for a week up to all time, with your weigh-ins, the goal and the change a week), food diary by meal, to add to, change and delete from (recent foods, Go-Tos, saved meals, My Foods, search, barcode, a drink, by hand), for today or any other day, with Copy yd and Save as meal, water with a tap, today's other activities with their own icons | `GET /api/v1/today` (`?date=` for another day's diary), `/weight`, `/notices`, `POST /api/v1/notices/away`, `/news/<id>/open`, and `/nutrition/api/` (`log`, `water`, `recent`, `favourites`, `saved-meals`, `my-foods`, `search`, `lookup`, `image`, `copy-day`, `food-nutrition`, `image-search`, `food-image`) |
| Record | Map (or a clock for a timed sport), live stats, start / pause / finish any sport the phone records, on a chosen bike or in chosen kit; follow a saved route (drawn on the map, with distance to go, finish time and off-route alerts); share a live tracking link; list of recordings, their upload status, bike and waiting photos (add, remove, reorder) | `POST /api/v1/activities`, `/activities/<id>/bike`, `/activities/<id>/kit`, `/activities/<id>/photos`, `/live`, `/live/share`, `/routes`, `/routes/<id>` |
| Activities | Every activity of every sport, paged, searchable and filtered by sport (the favourite sports picked on the web are a row of one-tap buttons at the top), by gear (one bike, shoes or other kit, retired ones too, or no gear: your own list only, and only with Gear on), by who it was done with (anyone, no one or one athlete, once something was done together), and by whose (Me, a friend, Everyone); each with its map (a Zwift ride's over its Zwift world), stats, the Commute switch, charts, the other times on the same route (rank, against the last few, a chart, each opening its activity), segments (time, PR, lap, trend and others' times that day; tap for the segment's screen: its line, numbers, difficulty, your times over the years, the leaderboard and your efforts, each opening its activity, with All / Bike / E-bike on a ride segment) photos (add, delete, reorder, caption, pinned on the map and placed by hand) and a Strava export's videos among them (the same but for adding), a friend's photos on theirs to look at only (from their Headwind each time, never kept), what's to check (an activity that looks wrong, a climb against the map's, an uplift day with its lifts to tick, a doubtful sport; where it is picked out on the map and the charts, and the date to set when the clock was wrong), its changes with Undo, a list of every activity with something to check, by kind, Share (a link anyone can open to the way it went, or the GPX file) and delete. A friend's is read-only | `GET /api/v1/activities` (`?rider=`, `?gear=`, `?with=`), `/friends`, `/activities/<id>`, `/photos/<name>`, `/zwift/<slug>.png`, `/activities/<id>/photos…`, `/activities/<id>/commute`, `/activities/<id>/matched`, `/activities/<id>/findings/<kind>/<answer>`, `/activities/<id>/changes/<change>/undo`, `/findings`, `/segments/<id>`, `/shares/activity/<id>` |
| Overview | A card per sport group for week / month / year / all time (the week and month as the server counts them: the past 7 and 28 days, or calendar ones, with their dates), a 12-week chart of one sport by distance or every sport by time, latest recovery (Garmin's or Apple Health's) | `GET /api/v1/overview` |
| Settings | Paired server, a newer version of it, rider, units, Bluetooth sensors (pair, forget, battery, wheel size), whether recordings share a live tracking link and the contacts the server emails it to, Apple Health (what to send, how far back), friends (make a QR code for a friend with what they may see, which says when it runs out and then makes a new one; add a friend by scanning or pasting their code), unpair | `GET /api/v1/ping`, `/contacts`, `POST /api/v1/health/days`, `GET`/`DELETE /api/v1/health`, `POST /api/v1/friends/tokens`, `/friends/probe`, `/friends` |

**Apple Watch:** recording only. Start, pause and end any sport on the wrist with heart rate, calories and, where it has them, GPS,
speed or pace, distance, climbing, power and cadence, and a map of the track so far, with the route being followed under it. On Apple Watch Ultra the Action button starts and pauses it.

## Sports

| Sport | Records | iPhone | Watch | Goes to |
|---|---|---|---|---|
| Ride, E-bike ride | GPS track | ✓ | ✓ | `/activities`, with its bike |
| Run, Walk, Hike | GPS track | ✓ | ✓ | `/activities` |
| Open water swim | GPS track | | ✓ (water lock) | `/activities` as a Swim |
| Indoor ride | Time (Watch: heart rate, calories, a paired speed sensor's distance; iPhone: its Bluetooth sensors' heart rate, power, cadence and a trainer's or wheel sensor's distance) | ✓ | ✓ | `/activities` as VirtualRide, with its bike |
| Treadmill run | Time (Watch: distance from its steps) | ✓ | ✓ | `/activities` as VirtualRun |
| Pool swim | Time, lengths (pool length chosen on the Watch) | | ✓ (water lock) | `/activities` as a Swim |
| Strength, HIIT, Yoga | Time (Watch: heart rate, calories) | ✓ | ✓ | `/activities` |

On the phone a timed sport is a stopwatch: no GPS, so no battery spent on it, plus whatever its Bluetooth sensors measure. A session must last a
minute to be kept.

## Recording rides

- **Sport, bike and kit:** pick the sport before Start, on the phone or the Watch, and for a ride the bike, for anything
  else the shoes or other kit (`/ping`'s `kit`, api 8; Strength, HIIT and Yoga only when some kit is the default for them).
  Each starts on the one last chosen for that sport on that device, else the server's default for the sport: the bike whose
  `default_for` has it (an e-bike ride's, an indoor ride's), else the default bike; the kit whose `default_for` has it, the
  server having worked out the family's shared default (a treadmill run takes the runs' shoes). All are fixed once recording.
  Every recording uploads to `/api/v1/activities` with its sport, a ride with its `bike_id`, anything else with its `kit_id`.
  On foot the live stats show pace, and the Watch records the matching Apple Health workout. The bike or kit can be changed
  later from the recording's menu under Recordings, before or after upload (`/activities/<id>/bike`, `/activities/<id>/kit`).
- **iPhone:** GPS keeps recording with the screen locked. While recording, the phone reports its position to
  `/api/v1/live` every 15 s for Home Assistant. Every post carries the recording's id
  (`recording`), given at Start and kept in the journal; the upload sends the same id as its `client_id`.
- **Live tracking link (iPhone):** "Share live location" on the Record screen (its default is in Settings) asks the server
  for a link at Start (`POST /api/v1/live/share`), or mid-recording with the track so far thinned as the server thins it
  (a point every 10 s or 25 m, at most 5,000), and opens the share sheet with it. While the link runs the phone posts every
  `send_every_s` (5 s) instead of 15, in the background too. The idle post at Finish or Discard ends it; it then works for an
  hour, and stays on the Record screen until then to send again, copy or stop (**Stop sharing**: `DELETE /api/v1/live/share`).
  A 409 (no outside https address) shows the server's reason with a button to its Settings page, and the recording goes on
  without the link. `Headwind/Record/LiveShareController.swift`, `Shared/LiveShare.swift`.
- **Contacts for the live link:** Settings → Live tracking link → **Contacts to email it to** lists the people the server
  emails each new link to (`GET/POST /api/v1/contacts`, `PATCH/DELETE /api/v1/contacts/<id>`; the same list as Settings on
  the web), each with a switch. The reply to `POST /api/v1/live/share` names them (`contacts`: `sending`, `sent` or `failed`
  with why), and the phone asks `GET /api/v1/live/share?recording=` every 3 s for up to a minute until none is left sending;
  the Record screen's link card says "Sent to Sam and Alex." When someone is getting it, Start doesn't open the share sheet:
  **Send** is there for anyone else. Each contact also has a **Safety alerts** switch (`safety_alerts`, shown when the server
  sends it), and **Alert after stopping for** sets how long (`safety.after_min` of `safety.choices`, `PUT
  /api/v1/contacts/safety`): the server emails them when you've stopped that long away from home with a link running, and
  again when you move on. `Headwind/Settings/ContactsView.swift`.
- **Live posts from the Watch:** with "Share live location" on at Start (its default comes from the phone's Settings) and a
  token of its own, a Watch recording with GPS posts `/api/v1/live` itself every 30 s with its recording's id, and idle when
  it ends: through the phone's connection when it's near, over Wi-Fi or cellular when not. With its first post it asks for
  the link (`POST /api/v1/live/share`, tried again with each post while there's no signal) and, having no share sheet, hands
  it to the phone (`transferUserInfo`, `LiveLinkMessage`), which shows a notification ("Your live link is ready"; permission is
  asked when sharing is switched on in Settings) whose tap opens the share sheet, and keeps the link on the Record screen. At
  the end it tells the phone, which shows the link as finished. The phone posts nothing itself for a recording the Watch
  makes. The server emails the link to the contacts itself, so it gets out with the phone left at home: the Watch's controls
  page says who it went to, asking until the server has finished, then hands the phone the link once more with how it went
  (`LiveLinkMessage.recipients`). **Stop sharing** on the controls page ends the Watch's link with its own token (`DELETE
  /api/v1/live/share`, `WorkoutManager.stopLink`) and tells the phone (`LiveLinkMessage.stopped`), which drops it; no link is
  started again that recording. `HeadwindWatch/WorkoutManager.swift`, `Headwind/Record/LiveLinkNotifier.swift`.
- **Live Activity (iPhone):** while recording, the Lock Screen and the Dynamic Island show the sport, the time (counting by
  itself, `Text(timerInterval:)`, still while paused), distance, speed or pace, heart rate, and whether the live link is
  shared. The app starts it at Start, sends new figures every 10 s and at once on a pause, a resume or the link changing,
  and ends it at Finish or Discard (`Headwind/Record/RecordingActivityController.swift`). It's drawn by the
  **HeadwindWidgets** extension (`HeadwindWidgets/RecordingLiveActivity.swift`) from `LiveActivity/`'s attributes, compiled
  into both. Nothing shows when Live Activities are off for Headwind in the iPhone's Settings.
- **Watch:** runs as a HealthKit workout of the chosen sport, which keeps the app running with the wrist down and supplies heart
  rate. The finished ride is saved to Apple Health with its route, and sent to the iPhone as GPX with heart rate
  on every point. The phone uploads it with its own pairing, so the Watch never needs pairing. Riding without the
  phone is fine: the system queues the transfer until the two are back in range.
- **Watch without the phone:** the phone gives the Watch a token of its own (`POST /api/v1/devices/watch`, listed under
  the phone under Settings → Phones and revoked with it). If the phone hasn't taken a finished ride within 45 s, the Watch
  uploads it itself over Wi-Fi or cellular, backing off on failure to spare the battery, and cancels the queued transfer
  once it's on the server. The upload goes through a background `URLSession`, queued when the ride is saved to start when
  the 45 s are up, so it goes even if the app has been suspended (wrist down, another app opened). Every recording carries the Watch's id for it, sent as its `client_id` either way, so the server
  keeps one copy.
- **The Watch's pages while recording:** swipe between the controls (End, Pause, the live link), the figures, and for a sport with
  GPS a map: the track so far (a `MapPolyline`) and where you are (`UserAnnotation`), with distance and time over it (distance and
  pace on foot). The page moves the camera to each fix itself, at the zoom the Digital Crown left, turned to the direction of travel
  from GPS: MapKit's own follow mode would put the zoom back every time it started following again, and the compass would point
  where the wrist does and keep the compass running. Timed-only sessions (an indoor ride, a
  treadmill run, a pool swim, strength) have the first two. The track is the recording's own fixes thinned as they arrive
  (`Shared/MapTrack.swift`): a fix is drawn only when leaving it out would bend the line more than 3 m, the tolerance doubling
  whenever more than 2,000 points are kept, so a long day redraws as quickly as a short one; the GPX and the journal still keep
  every fix. Each stretch between pauses is its own line. With the wrist down, in Always On, or on another page, the map rests:
  dimmed, held where it was and not redrawn, until the wrist comes up. MapKit in an app doesn't use the offline maps downloaded in
  Apple Maps, so with no phone and no connection the Watch may have no tiles beyond what it has cached: the track and your position
  still draw, on MapKit's empty grid. `HeadwindWatch/MapPage.swift`; the line layer (`TrackLines`) is there for a route to be drawn
  under the track.
- **Logging food:** shown while Nutrition is on and the server's `api` is 19 or more (`PingInfo.canLogFood`). Every change to the
  diary (`FoodOp`: a food, a saved meal, water, an edit, a delete) goes into a queue on the phone first (`FoodDiary`, Application
  Support/Food/queue.json), shows on Today at once, and is sent in order. What it logs carries the operation's id as `client_id`,
  the same at every try, and the server answers a repeat with the entry it already has, so a lost reply logs nothing twice. A
  change to an entry still in the queue waits for that entry's id. Sending stops when the server can't be reached and starts again
  when the app opens, the connection comes back or something else is logged; only Headwind's own `{"error": …}` drops a change, and
  the app says which. Sending and loading `/today` take turns, so an entry never shows twice. The last `/today` and the add
  screen's lists are kept too, for opening with no connection, and forgotten on unpairing; the queue stays, for its own server.
  A new way to add a food is a case in `AddFoodWay` (`Food/AddFoodView.swift`).
- **Other days, Copy yd, drinks and your own foods:** while Nutrition is on and the server's `api` is 24 or more
  (`PingInfo.hasWholeDiary`). The Today tab shows one day of the diary (`FoodDiary.shown`; `DiaryDay` for the dates), from
  `/today?date=`, and hides the cards that are only today's. Every `FoodOp` carries the day it's for, so one sent after midnight, or
  after days with no connection, still lands on that day; **Copy yd** is one `FoodOp` too (`copy`). The last days looked at
  are kept for opening offline. What changes a list or a food (a saved meal, a My Food, a food's figures or photo: `FoodShelf.swift`) isn't
  queued: it needs a connection and says when it fails, and making something keeps its `client_id` until there's a reply, so
  trying again doesn't make two. The drinks and the calories in a unit come with `/today` (`services/alcohol.py`), so the list is changed on
  the server only.
- **A meal from photos or a description:** **Photo or description** on the add screen, while the server's `api` is 22 or more
  (`PingInfo.canEstimateMeal`). Up to 4 photos (redrawn as JPEGs of at most 1600 px, with no metadata) and a note go to
  `POST /nutrition/api/estimate-meal`, and the reply is checked before anything is logged. `MealReview` (`Food/MealEstimate.swift`)
  is the web's review (`static/js/nutrition.js`, `pmRenderReview` to `pmEntries`): change the two together. What's logged is one
  `FoodOp` (`batch`), its entries and its water in one `POST /nutrition/api/log-batch` with the operation's id as `client_id`;
  saving it for next time is a request of its own, not queued, and the app says when it fails. The photos and the note
  (`MealDraft`, Application Support/Food/Draft) stay until the meal is logged, they're cleared or the phone is unpaired, so an
  estimate can be tried again later. `/ping`'s `ai` says whether an AI provider is set up.
- **Following a route:** **Follow a route** on the Record screen, before Start, lists the rider's saved routes for the chosen
  sport (`GET /api/v1/routes?sport=`: the same family, or no sport), nearest start first when the phone has a fix, with each
  one's outline, distance, climb and a search. Picking one fetches it (`GET /api/v1/routes/<id>?sport=`: its line as a live link
  keeps it, `[lat, lng, metres along, metres climbed so far]` simplified to at most 5,000 points, the athlete's pace for the sport
  and the predicted time) and keeps it on the phone (`RouteStore`, Application Support/Routes), so it can be followed with no
  signal; with no signal, a copy kept from before is used. The map draws it under the track. While recording, each fix the
  recorder keeps goes to `RouteGuide` (`Shared/Routes.swift`), whose `RouteFollower` (`Shared/RouteFollow.swift`) is the live
  link's `_follow` in Swift: matched first from 100 m behind to 2 km ahead of the last match, at the place nearest where the
  athlete should be by now, so loops and out-and-backs work; the finish time is `_finish_s`'s, the distance and climb left at
  the moving pace so far (`MovingSoFar`) with the climbing done along the line (`climbedSoFar`, the share's `routeUp`) taken out,
  or at the athlete's usual pace for the sport before there's a minute of moving. `OffRouteAlarm`: more than the Settings distance (20, 30, 50 or 100 m; 30 to start)
  from the line for 5 s, once the route has been joined, is off; back within it is back on. Each alerts once, with **Off-route
  alerts** on: a notification with the phone in the background (permission is asked when a route is first picked), a haptic
  with the app open. The choice ends with the recording that followed it. The route chosen on the phone goes to the Watch
  (`WatchBridge.sendRoute`: the id, sport and alert settings in the application context, the route itself by `transferFile`),
  which picks it, and the sport, for its next recording unless one is under way; one picked on the Watch since stays until the
  phone chooses again. The Watch has its own picker on the start screen (the routes kept on it, and with its own token and a
  connection, the server's), draws the route under the track on its map page with the distance to go and the finish over it,
  and taps and sounds (`WKInterfaceDevice.play`, `.failure` off, `.success` back on). A live link from either sends the route as
  `route`, and **Show my route** (beside **Share live location**, off at first) as `show_route`; mid-recording on the phone,
  switching it asks for the running share again with the new value. A reply with no `route` when one was sent means the server
  no longer has it, and the link card says so. Not yet: turn-by-turn. `Headwind/Record/RouteViews.swift`,
  `HeadwindWatch/WatchRoutes.swift`.
- **Share:** on an activity whose detail says `can_share` (your own, with a GPS track outdoors), and on each route in the
  **Follow a route** picker when the server's `api` is 20 or more. `ShareTrackSheet` asks `GET /api/v1/shares/<activity|route>/<id>` for the
  links that work now, whether privacy zones cut anything, and why no link can be made when there's no outside address, with the
  Settings page for it. Only **Make a link** makes one (`POST`), under the words that say anyone with it can open it; it then opens the
  share sheet. **Switch off** is `DELETE /api/v1/shares/<link id>`. The GPX file (`…/route.gpx?name=`) is what a link would serve.
  When a reply is lost the list is loaded again, so a link made all the same shows, to switch off. `Headwind/Sharing/`.
- **Action button, Siri and Shortcuts (iPhone):** `StartRecordingIntent` (`Headwind/Record/RecordingIntents.swift`) opens the app and
  starts the chosen sport, and `HeadwindShortcuts` offers it with nothing to set up: Settings → Action Button → Shortcut, "Start a run
  in Headwind", Spotlight. It goes through `RecordingStarter`, as the Record screen's Start does: the bike or kit last chosen for the
  sport, the live link if it's on by default, and a recovered recording saved first. One under way goes on untouched and is shown.
  Unpaired, or with location switched off for a GPS sport, nothing starts and the app says why. There's no intent to stop.
- **Action button (Apple Watch Ultra):** Settings → Action Button → Workout → Headwind, then pick the sport under First
  Press. The press starts it (the system opens the app and it starts the workout session); a press during it pauses or
  resumes; the Action and side buttons together pause and resume too. `HeadwindWatch/WorkoutIntents.swift`.
- **Power and cadence:** a power meter or cadence sensor paired in the Watch's Bluetooth settings feeds the workout
  (watchOS 10), and is recorded on every point (`<power>` and `gpxtpx:cad` in the GPX, which the server's parser reads).
  The screen shows power as a 3 s average, as head units do; the GPX keeps every reading as it came.
- **Bluetooth sensors on the iPhone:** for riding without the Watch. Pair them on the Sensors screen (Settings → Sensors, or
  the sensor button on the Record tab): heart rate straps, power meters, speed and cadence sensors and smart trainers (Bluetooth
  FTMS), Bluetooth LE only. Each shows its connection, battery and live reading; paired ones are remembered on this phone and
  connect while the Record tab is open and while recording, reconnecting by themselves if one drops. Heart rate, power (as a 3 s
  average) and cadence go on every GPS point and in the GPX; a run takes only heart rate. A timed session takes a sample every
  second, journalled, and an indoor ride takes its distance from the trainer, or from a wheel sensor and the wheel's size (2105 mm
  unless set on the Sensors screen). Bluetooth is asked for only when the Sensors screen first opens. `Headwind/Sensors/`, with the
  GATT parsing in `Shared/GATT.swift` and `Shared/SensorReadings.swift`. Not yet: a timed session's power and cadence on the server
  (`/activities` takes average heart rate only), and controlling a smart trainer.
- **Uploads:** every ride is saved on the phone first, then uploaded as GPX through the server's normal import
  (best efforts, segment matching, weather); a timed session as its summary. Failed uploads, e.g. when offline, retry
  when the app is next opened. The server ignores duplicates, so a retry can't create a second copy. Each recording
  uploads only to the server the phone was paired with when it was made: after pairing with another server, one still
  waiting says so under Recordings, and its menu offers to upload it to the new server instead. The Watch's too: the phone
  tells it its server (`WatchLink.serverKey`), the Watch notes it on each recording it saves (`RideSummary.server`) and
  uploads only those made for its own token's server itself, and the phone files a Watch recording under the server it was
  made for, however late it arrives.
- **Photos:** add them from the library or the camera to a recording (Photos in its menu under Recordings) before or after
  it's uploaded, or to any activity under Activities. They're redrawn as a JPEG of at most 1600 px on the phone (iPhone
  pictures are HEIC, which the server can't read), wait with the recording until it's on the server, and never hold it up.
  PhotosPicker needs no photo-library permission: only the pictures picked are shared; the camera asks for the camera
  permission the QR scanner already uses. On an activity each photo has its own tile while it uploads (tap a failed one to
  try again); Select deletes several at once and drags them into a new order (the first is the cover); the full-size photo
  has its caption, Edit caption, Place on the map and Delete. Deleting asks first. A placed photo is a pin of its thumbnail on the
  activity's map (Zwift's too), which opens it; Place on the map (also in a tile's menu) opens the track to tap where it was
  taken, or take it off. The JPEG the phone makes for an activity keeps only the picture's GPS position and the time it was
  taken (a camera photo: now), which the server reads to pin it and then strips (`PhotoPrep.jpeg(keepingPlace:)`). A recording's waiting photos can be removed and reordered,
  and go up in that order. `Headwind/Activities/ActivityPhotos.swift`, `Headwind/Record/PendingPhotosView.swift`.
- **Videos** (from a Strava export only) are among an activity's photos on a server at api 21, which sends them to an app that asks
  (`?videos=1`). The server has no thumbnail of one, so the tile is a frame from the video itself (`VideoFrame`), and its pin on the map a
  ▶. Both that and the player (`AuthedVideo`) stream the file with the device token in every request, rather than fetching it first:
  Strava's are up to 25 MB. `Headwind/Core/Videos.swift`, `VideosUITests`.
- **Crash safety:** every GPS point is written to a journal file as it arrives (a timed session notes its progress every
  30 s). If the app is killed mid-ride, it offers to save the unfinished ride the next time it opens.
- **Pauses** start a new GPX track segment, so the gap isn't counted as distance or drawn as a straight line.

## Apple Health

Settings → Apple Health on the phone. Each kind of data is switched on by itself, and HealthKit asks for that one when it is
(or **Allow all** switches every one on, asking for them in one Health sheet):
steps, resting heart rate, HRV, sleep, weight, body fat, active and resting calories, and workouts from other apps. Headwind
only reads, and sends what it reads to your own server (`POST /api/v1/health/days`, one figure per day and metric, safe to
send twice). Observer queries with background delivery wake the app when there's something new; it also sends whenever it
comes to the foreground. The first time it goes back as far as you choose (30 days to 3 years). Coming to the foreground, it
asks HealthKit again for anything switched on that HealthKit has no answer for (Health's permissions were reset, say), then
looks through that history again, since HealthKit hides what it may not share rather than saying so.

- Steps, calories and HRV are HealthKit's daily statistics, so the iPhone's and Watch's samples are counted once.
- Sleep is every asleep stage from every source, overlaps counted once, dated to the morning the night ends. Its deep, core and
  REM sleep, time awake and time in bed come from one source per night, the Watch's where it recorded the night, else the one with
  the most staged sleep; a night that's only "asleep" (an iPhone alone, an older Watch) has none.
- Garmin's figure wins for a day it has one. Apple's HRV is SDNN through the day, Garmin's RMSSD overnight: they're kept
  apart, and the Overview says which it shows. Apple has no sleep score or body battery.
- A weigh-in never replaces a manual or Garmin one for the same day.
- Workouts from other apps go up as Headwind's recordings do (with their route and heart rate, or timed without a route),
  with `ah_<uuid>` as their client id. A route under a minute or 100 m long counts as none: some apps save one stale
  location with a workout, and the workout goes up timed with Health's duration, distance, calories and heart rate instead. Before reading a batch's routes and heart rate, the phone asks the server which of
  those ids it has (`POST /api/v1/activities/known`) and leaves them out, so a look back through years of workouts sends only
  the new ones. One that went up without a route is the exception, below. One deleted on the server counts as had, so a sync doesn't bring it back. Headwind's own (the Watch saves every workout to Health) are left out, and so are
  sports Headwind doesn't have (an elliptical, say). A workout deleted in Health isn't deleted on the server: the server's
  copy may be the one it kept of several. Settings shows what the last look found, by app, and what became of each. It
  warns when the server refuses one, and when a look through all your history finds no other app's workouts: HealthKit
  hides data it isn't allowed to share without saying so, so that usually means Workouts is off for Headwind in the
  Health app.
- An app has to save a workout before its route, so a workout can be sent before its route is there. New routes are observed as
  workouts are, with background delivery asked for; Apple's documentation doesn't say whether routes can wake an app, so where
  they don't, the next sync finds them, whatever started it. Each sync looks at the workouts that ended in the last 30 days
  (`HealthSync.routeWindow`), other apps' and outdoor sports' only (`worthARouteCheck`). For those Apple Health now has a route for,
  it asks the server which it has without a track (`no_track` in `/activities/known`, api 15) and sends those again with the route,
  under the same client id; the server adds the track to the activity it has (`services/late_track.py`). One the server has a track
  for, or that was deleted there, is remembered as settled and not looked at again. A look through all the history (after going
  further back, say) does the same for every workout in it, once. With an older server nothing is sent again.
- **Remove Apple Health data from Headwind** deletes the daily figures and weigh-ins on the server and stops sending.

## Logs

**Settings → Export logs** opens the share sheet with a text file of what the app did and why something failed, with the app's
version, iOS's and the iPhone's model at the top. For the Watch's log too, tap **Send log to iPhone** at the bottom of the Watch
app's start screen first: it goes as recordings do (`transferFile`, so it waits until the phone is in reach), the phone keeps the
last one, Settings says when it came, and the export has it after the phone's own.

Each line has the time, a category and what happened; a failure says `FAILED`. Categories: `sync` (pairing, the server's
settings, Apple Health, the food diary's queue), `recording`, `sensors`, `upload`, `live` (readings and the live link) and `watch`
(what passes between the two). A recording is named by the first 8 characters of its id, the same on the phone, on the Watch and in
the `client_id` its upload sends, so it can be followed from Start to the server:

```
2026-12-24T10:31:07.214+00:00 [recording] Ride 1A2B3C4D started, with GPS, location allowed, with sensors
2026-12-24T10:52:40.902+00:00 [sensors] FAILED Lost heartRate sensor 9F8E7D6C while recording, reconnecting: CBErrorDomain 6
2026-12-24T11:40:12.377+00:00 [upload] FAILED Uploading Ride 1A2B3C4D, waiting: no answer from the server: NSURLErrorDomain -1009 (offline)
```

- **Not logged:** every GPS point, sensor reading or live reading. A gap in the GPS (20 s) or in a sensor's readings (30 s) is a line
  when it ends, how the sensors stood is one when a recording finishes, and live readings are logged when they start, stop and
  start getting through.
- **Never logged:** tokens, links, friend codes, positions, health figures, names (a sensor's or a contact's) and the server's address.
  `LogLine` (`Shared/AppLog.swift`) takes counts, seconds, ids, an enum's own words and errors, each through a label, and no plain
  string, so most of these don't compile. An error is its kind and code, not its message, which can name the server; what the server
  said about a refused recording is under Recordings. `AppLogTests` runs an upload, a live link and a pairing against a server whose
  replies are full of them, and `tests/test_app_logging.py` (a `guard` test) finds logging any other way.
- **Where it's kept:** the lines go to the system's log (`os.Logger`, subsystem `io.github.atombrake.headwind`: Console on a Mac with the
  phone plugged in) and to a file on the device (Application Support/Logs), at most two of 512 KB, not backed up. The export is
  the file: `OSLogStore` gives an app the lines of its current run only, so after a crash or a restart it has nothing of the run that
  matters.

## iPhone Duo and other screen sizes

The app follows the size class, never the screen's size, so it works on the iPhone Duo's outer (compact) and inner
(regular width) screens, in either orientation, and re-flows as it's folded or opened:

- Today and Overview lay their cards out in as many columns as fit (`CardColumns`).
- Record puts the controls beside the map instead of over it.
- Activities is a `NavigationSplitView`: the list beside the open activity.
- On iOS 18 the tabs are `.sidebarAdaptable`, so the system can place them where it suits the screen.

All recording state lives in objects made at launch (`PhoneRideRecorder`, `RideStore`, `WatchBridge`), not in the views, so a
fold or rotation mid-ride loses nothing. The fold-specific APIs Apple has shown (reserved regions, ArrangementView) are in the
iOS 27.1 SDK only; the app uses only what Xcode 16 and iOS 17 have, and the system's own containers keep clear of the fold.

What's planned for the apps (a Watch complication, smart-trainer control, light mode) is in
[TODO.md](../TODO.md) under **iPhone and Watch** in each priority tier.

## Requirements

- Xcode 16 or newer (the project uses folder-synchronised groups)
- iOS 17 or newer on the phone; watchOS 10 or newer on the Watch
- A Headwind server, 0.7.47-beta or later, reachable over **https://** ([Putting it on the internet safely](../docs/REMOTE-ACCESS.md)
  has a Cloudflare Tunnel compose file
  and a Caddyfile)

## Run it

1. Open `ios/Headwind.xcodeproj` in Xcode.
2. **Simulator:** choose an iPhone simulator and press Run.
3. **Your own iPhone:** add your Apple ID in Xcode → *Settings* → *Accounts* (a free Apple ID works), then create
   `ios/Config/Signing.local.xcconfig` containing your Team ID, which that Accounts pane and developer.apple.com
   show:

   ```
   DEVELOPMENT_TEAM = ABCDE12345
   ```

   `Config/Signing.xcconfig` reads it for every target, and git ignores it. Don't pick the Team in
   *Signing & Capabilities* instead: Xcode writes it into `project.pbxproj`, which would put your team in a commit.
   If Xcode complains about the bundle identifier, change it to something unique to you. Plug the phone in and turn on
   Developer Mode when iOS asks. Builds signed with a free Apple ID expire after 7 days; a paid developer account
   lasts a year and allows TestFlight.
4. **Apple Watch and the widgets:** the same team signs the **HeadwindWatch** target, and the **HeadwindWidgets**
   extension (`io.github.atombrake.headwind.widgets`) embedded in the iPhone app. The app and the extension share an App Group
   (`group.io.github.atombrake.headwind`, in both entitlements files), which Xcode registers for you; a free Apple ID allows it. If you
   changed the bundle identifier, change the group too, there and in `AppGroup` in `Shared/PairingStore.swift`. The Watch
   app is embedded in the iPhone app too, so installing on the phone offers it on the paired Watch (Watch app → *Available Apps*), or run the
   **HeadwindWatch** scheme with the Watch selected. It needs the HealthKit capability, which Xcode adds from
   `Config/HeadwindWatch.entitlements`. The iPhone target needs it too, with background delivery, for Apple Health
   (`Config/Headwind.entitlements`).

## Versions

Both apps show their version: the iPhone in **Settings**, the Watch at the bottom of its start screen, as `0.1.1 (2)`
(the version, then the build number). It lives in `Config/Version.xcconfig`, shared by every target, since the Watch
app has to match the iPhone app it's inside. Bump it before every build that goes onto a phone or Watch, so you can tell
which build a device is running:

```sh
python3 ios/scripts/bump_version.py          # 0.1.1 -> 0.1.2
```

The parts move the way the server's do:

- **patch** (`0.1.1` → `0.1.2`), the default: every build put on a device, whether it fixes something or adds something.
- **minor** (`bump_version.py minor`, `0.1.7` → `0.2.0`): the app needs a newer server than the last version did, or it
  changes what it keeps on the device (the recording journal, the upload queue) so that going back a version would lose
  or misread it.
- **major** (`bump_version.py major`, `0.x` → `1.0.0`): the app leaves beta.

The build number goes up by one with every bump. `bump_version.py --show` prints both without changing them. Builds in
the simulator and test runs don't need a bump.

## Pairing

On the server, open **Settings → Phones**, name the phone and press **Create token**. Then either:

- tap **Scan QR code** in the app,
- point the iPhone's Camera app at the QR code. The app registers the `headwind://` scheme, so iOS offers to open it, or
- paste the `headwind://pair?...` link shown under the QR code into *Enter details manually*.

A link opened from outside the app (the Camera app, a web page, a message) never pairs by itself: the app names the
server it points to and asks first, and when it would replace the current pairing it names both.

A friend's QR code holds a `headwind://friend?c=hwfc_…` link instead. Opened from the Camera app, it goes to *Add a friend*
rather than pairing; on a phone that isn't paired yet, it waits until it is.

The token is stored in the Keychain. If the server revokes it, the next request gets a 401 and the app returns to the
pairing screen and says why.

## Development against a local server

Debug builds also accept plain `http://localhost` (or `127.0.0.1`), so the simulator can talk to a dev server on the
same Mac. Release builds are https-only. Settings → Phones refuses non-https addresses, so mint a token from a shell:

```sh
python -c "from app import create_app; from services import device_auth
app = create_app()
with app.app_context(): print(device_auth.create('Simulator')[0])"
```

Then pair with server `http://localhost:5001` and that token.

## Tests

With other builds or test runs going on the same Mac, start these through `python3 scripts/one_at_a_time.py`, which has them take turns
([docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md)).

```sh
xcodebuild test -project ios/Headwind.xcodeproj -scheme Headwind -destination 'platform=iOS Simulator,name=iPhone 17'
```

The unit tests cover pairing links, decoding, formatting, and the recording maths: distance, moving time, GPS-jump
rejection, climbing, pauses, GPX output (with power and cadence), journal recovery (timed sessions too), where each sport
uploads to (by the server's `api`), the Watch's ids, the Watch map's thinned track (corners and turns kept, under 2,000 points
after six hours), Apple Health's sleep merging and which workouts are looked at again for a late route, and the Bluetooth sensors: GATT parsing, counters wrapping, 3 s power,
combining sensors, distance by sensor and a timed session's samples. The decoding tests use JSON captured from a real
server in `HeadwindTests/Fixtures/`. If an endpoint's shape changes, refresh those files and the tests show what
the app no longer understands.

The UI tests run against a live server and skip themselves otherwise. `RecordRideUITests` simulates GPS, records a
ride and waits for the server to accept it. `LiveShareUITests` starts a run with "Share live location" on: a server with an
https outside address gives the share sheet and then **Stop sharing**; a local one refuses, and the test checks the reason
is shown and the recording goes on. `ListFiltersUITests` needs a bike with rides and a friend some were done with
(`TEST_RUNNER_HW_FILTER_BIKE`, `TEST_RUNNER_HW_WITH_FRIEND`). `ServerSwitchUITests` pairs with one server and then another
(`TEST_RUNNER_HW_SERVER2`, `TEST_RUNNER_HW_TOKEN2`), which need different activities, and the first a friend.
`FavouriteSportsUITests` needs a server whose favourite sports include Rides and Run, and
`TEST_RUNNER_HW_FAVOURITES=1`: it taps the buttons and checks the list and the sport filter menu follow. `ShareTrackUITests` makes, opens and
switches off share links on an activity and a route (`TEST_RUNNER_HW_SHARE=links`), and has a test each for a server with no outside
address and one before api 20. `ToCheckUITests` and `ClimbCheckUITests` need real
activities with something to check, named as the comment at the top of each says. `FoodLoggingUITests` writes to
the food diary, so it needs `TEST_RUNNER_HW_FOOD=1` and a test server with recent foods and a saved meal; its header says how to run
the offline half. `FoodDiaryUITests` (other days, Copy yd, drinks, My Foods, a food's photo) needs `TEST_RUNNER_HW_DIARY=1`, food logged
yesterday and a connection for the photo search. `FriendPhotosUITests` needs a server with
two linked friends, one's Headwind running and the other's stopped, and codes that last seconds, as its header says. `ExportLogsUITests` opens the log's share sheet.
`MealPhotoUITests` needs a test server with a fake AI behind it, and `TEST_RUNNER_HW_MEAL`, as its header says.
`WidgetsUITests` puts the widgets on the simulator's Home Screen, in the stages its header lists. `StartRecordingUITests` has the system run
the intent (`AppIntentsTesting`, iOS 27). Grant location first:

```sh
xcrun simctl privacy <device> grant location io.github.atombrake.headwind
TEST_RUNNER_HW_SERVER=http://localhost:5001 TEST_RUNNER_HW_TOKEN=hw_... xcodebuild test ... -parallel-testing-enabled NO
```

The **HeadwindWatch** scheme's UI tests record a ride and a run on a Watch simulator, checking the map page after the figures
(on the ride only, the crown zooming it and it coming back after the app has been in the background), and a strength session,
which has no map page. Give the Watch a moving location first, or the map tests fail, with turns so the map has something to draw:
`xcrun simctl location <watch> start --speed=8 51.4545,-2.5879 51.4581,-2.5879 51.4581,-2.5836 51.4545,-2.5836 51.4545,-2.5879`.
With `TEST_RUNNER_HW_SERVER` and `TEST_RUNNER_HW_TOKEN` set, one ride is left for the Watch to upload itself (a debug build
takes the pairing from `HW_WATCH_SERVER` and `HW_WATCH_TOKEN` and leaves its link to the phone off, and `HW_WATCH_GRACE` shortens
the 45 s it gives the phone first).
On a simulator that has never granted Headwind Health access, the test pages through the Health sheet itself (Review, each
switch, Next, Continue, Full History, Done), which takes about 30 s the first time.

## Widgets

**Calories and water** (`GET /api/v1/today`) and **Week's totals** (`/overview`), in `HeadwindWidgets/FiguresWidgets.swift`: small and medium
on the Home Screen, and on the Lock Screen a rectangle and a line, plus a ring for the calories. What they show is worked out in
`Shared/WidgetFigures.swift`:

- The extension asks the server itself, every 30 minutes (15 after a miss, and just after midnight), as often as iOS allows, with the
  app's pairing. That is in the Keychain under the App Group; `KeychainPairingStore.load` moves one from before there were widgets
  the first time the updated app opens, so the phone stays paired.
- `/ping` gives the units and what's switched off. With Nutrition off the food widget says so.
- The last figures are kept in the App Group's folder, with the server they came from. They show with their time when the server doesn't
  answer, and once the day they're from is over.
- The app writes the diary's figures there as they change, what's logged with no signal included, and has the widgets look again
  (`Headwind/Core/WidgetFeed.swift`).
- A tap opens Today or Overview (`headwind://today`, `headwind://overview`).

## Layout

```
ios/
  Headwind.xcodeproj
  Config/                  Info.plists (URL scheme, background modes), the Watch's HealthKit entitlements, signing and
                           the apps' version (Version.xcconfig)
  scripts/                 bump_version.py
  Shared/                  compiled into both apps and the widgets: what the widgets show, sports, ride tracker, the map's thinned track, GPX writer, crash journal, ride summary, units,
                           API client and pairing, upload routing, Bluetooth sensor parsing and readings, the log
  Headwind/
    App/                   entry point, root view, tabs
    Core/                  API client, models, Keychain, session, shared views
    Pairing/  Today/  Overview/
    Settings/              the Settings tab, contacts, Export logs
    Food/                  logging food from Today: the diary, its days and its queue, the add screen, a food's card, drinks, My Foods and meals, the barcode scanner
    Friends/               share codes: make one for a friend as a QR code, add a friend from theirs
    Activities/            every activity from the server, and one in detail with its photos
    Sharing/               links anyone can open to an activity's track or a saved route, and the GPX file
    Health/                Apple Health reader (HealthSync)
    Record/                iPhone recorder, recordings store and upload queue, Watch link, Record tab
    Sensors/               Bluetooth sensors: CoreBluetooth manager and the Sensors screen
  HeadwindWatch/           Watch app: HealthKit workout + GPS recorder, iPhone link and direct upload, Action button intents, screens
                           (the recording's map page in MapPage.swift)
  HeadwindWidgets/         the iPhone's widget extension: the Home and Lock Screen widgets, and the recording's Live Activity (Lock Screen,
                           Dynamic Island)
  LiveActivity/            compiled into the iPhone app and HeadwindWidgets: the Live Activity's attributes
  HeadwindTests/           Swift Testing unit tests
  HeadwindUITests/         end-to-end iPhone tests against a live server
  HeadwindWatchUITests/    end-to-end Watch recording test
```
