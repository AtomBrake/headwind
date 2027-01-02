# Headwind for iPhone and Apple Watch

This is a native SwiftUI companion for a Headwind server. It uses the phone API and the pairing of the server (`routes/api_v1.py`, `routes/phones.py`). The `/api/v1/ping` of the server must give `api` 3 or more (Headwind 0.7.47-beta or later). The app refuses to pair with an older server. If the app is already paired with one, it tells you to update the server.

## The tabs

### Today
Today shows:

- What waits for you, and the news (`Notices/`). There is a count on the tab, and a card with the most urgent item. Behind the card and the bell is the list of the web dashboard, with **Not now** and **Dismiss**.
- The Calories ring (eaten / goal / burned), macros, water and steps.
- Your goals and the current challenges (place, total, the leader).
- Your weight and its trend. Tap it for the weight trend: a chart from a week to all time, with your weigh-ins, the goal and the change in a week. It also tells you what the last weigh-in means.
- The food diary by meal, for today or any other day. You can add, change and delete entries (recent foods, Go-Tos, saved meals, My Foods, search, barcode, a drink, by hand). It has **Copy yd** and **Save as meal**, and one tap adds water.
- The other activities of today, with their own icons.
- Training: the next workouts and the plan. Without a plan, it has the buttons to make one, which open the web (`TrainingTodayCard`).

Endpoints:

- `GET /api/v1/today` (`?date=` for the diary of a different day), `/weight`, `/notices`, `POST /api/v1/notices/away`, `/news/<id>/open`
- `/nutrition/api/` (`log`, `water`, `recent`, `favourites`, `saved-meals`, `my-foods`, `search`, `lookup`, `image`, `copy-day`, `food-nutrition`, `image-search`, `food-image`)

### Record
Record shows:

- A map (or a clock for a timed sport) and live stats.
- Start, pause and finish for any sport that the phone records, on a selected bike or in selected kit.
- A saved route to follow. The map draws it, with the distance to go, the finish time and off-route alerts.
- A live tracking link to share.
- The list of recordings, with their upload status, bike and waiting photos and videos (add, remove, reorder).

Endpoints: `POST /api/v1/activities`, `/activities/<id>/bike`, `/activities/<id>/kit`, `/activities/<id>/photos`, `/live`, `/live/share`, `/routes`, `/routes/<id>`

### Activities
Activities lists all activities of all sports, in pages, with a search. The filters are:

- **By sport.** The favourite sports that you selected on the web are a row of one-tap buttons at the top.
- **By gear:** one bike, shoes or other kit, also retired items, or no gear. This is only for your own list, and only while Gear is on.
- **By the person who did it with you:** any person, no person or one athlete. This shows after you did something together.
- **By owner:** Me, a friend, Everyone.

Each activity has:

- Its map. A Zwift ride shows on its Zwift world, and its Zwift route is with the figures.
- Stats, the Commute switch and charts. Drag along a chart to see that point on all the charts and on the map (the map needs server API 42). The comparison with a friend has this too.
- The other times on the same route: the rank, a comparison with the last few, and a chart. Each one opens its activity.
- Segments, with the time, PR, lap, trend and the times of other persons that day. Tap a segment for its screen: its line, numbers, difficulty, your times through the years, the leaderboard and your efforts. If an athlete stopped during an effort, the paused time is below its time. Each effort opens its own screen: the stops, a second effort to compare it with, the gap between the two along the segment, and speed or pace, heart rate and power (server API 40; with an older server, the effort opens its activity). A ride segment has All / Bike / E-bike. If a segment has no efforts, its screen tells you why (server API 41).
- Photos and videos: add, delete, reorder, caption, and pins on the map that you can place by hand.
- The photos of a friend on their activity, only to look at. The app gets them from their Headwind each time, and never keeps them.
- What to check: an activity that looks wrong, a climb against the map, an uplift day with its lifts to select, or a sport that is not sure. The map and the charts highlight the location. If the clock was wrong, you can set the date.
- Its changes, with Undo.
- The analysis of the AI coach, on your own activities, while the AI coach is on in Settings. A button writes it, or writes it again, if the server has an AI provider.
- A crop of its start or end: two ends to drag on the map and the chart, with buttons for an exact second. Undo is in its changes.
- Share (a link to its track that any person can open, or the GPX file) and delete.

There is also a list of all activities with something to check, by kind, and a gallery of all your photos and videos, by month, with filters for the sport, the year, and photos or videos only (`GalleryView`). It needs `api` 31 on the server. **Segments** lists all segments of one sport (`SegmentsView`), and needs `api` 43. The activity of a friend is read-only.

Endpoints: `GET /api/v1/activities` (`?rider=`, `?gear=`, `?with=`, `?world=`), `/friends`, `/activities/<id>`, `/photos/<name>`, `/zwift/<slug>.png`, `/activities/<id>/photos…`, `/activities/<id>/commute`, `/activities/<id>/matched`, `/activities/<id>/findings/<kind>/<answer>`, `/activities/<id>/changes/<change>/undo`, `/activities/<id>/crop`, `/activities/<id>/analysis`, `/findings`, `/gallery`, `/segments` (`?sport=`, `?only=`), `/segments/<id>`, `/segments/<id>/efforts/<effort>` (`?with=`), `/shares/activity/<id>`

### Overview
Overview shows:

- A card for each sport group, for week / month / year / all time. The server decides how to count the week and the month: the past 7 and 28 days, or calendar ones. The card shows the dates.
- A 12-week chart of one sport by distance, or of all sports by time.
- The latest recovery data, from Garmin or Apple Health.

Endpoint: `GET /api/v1/overview`

### Training
On a server with Training, the tab of the Overview is **Training**. A switch at the top changes between the two (`TabChoice.section`). Training shows:

- The form and the plan, in the words of the server.
- The suggestions, with **Accept**.
- The planned workouts of this week and the next. The page of a workout has its steps, **Start**, **Skip this workout** and **Undo the change**.

The phone keeps the last copy (`TrainingStore`), thus a workout can start without a signal.

During a recording, `WorkoutGuide` (`Shared/Training.swift`) goes from step to step, on the phone and on the Watch. For a timed sport, `WorkoutCard` is large and the screen stays on (`RecordView.follows`). `ExerciseHelp` shows how to do the exercise. Its picture comes from `GET /api/v1/exercises`, if the server has it, and the device keeps it (`Shared/ExercisePicture.swift`).

Endpoints: `GET /api/v1/training`, `GET /api/v1/exercises`, `POST /api/v1/training/suggestion`, `/training/workouts/<id>/skip`, `/unskip`, `/undo`

### Settings
Settings shows:

- The paired server, a newer version of it if there is one, the rider and the units.
- The appearance: Auto (as the iPhone), Light or Dark (`Core/Appearance.swift`). The phone keeps this selection.
- Bluetooth sensors (pair, forget, battery, wheel size).
- A switch that makes recordings share a live tracking link, and the contacts to whom the server emails it.
- Apple Health: what to send, and how far back.
- Friends. You can make a QR code for a friend, and select what they can see. The app shows when the code runs out, and then makes a new one. To add a friend, scan or paste their code.
- Unpair.

Endpoints: `GET /api/v1/ping`, `/contacts`, `POST /api/v1/health/days`, `GET`/`DELETE /api/v1/health`, `POST /api/v1/friends/tokens`, `/friends/probe`, `/friends`

### Apple Watch
The Watch app only records. You can start, pause and end any sport on the wrist, with heart rate and calories. If the sport has them, it also shows GPS, speed or pace, distance, climb, power and cadence. A map shows the track until now, with the route that you follow below it. On Apple Watch Ultra, the Action button starts and pauses the recording.

## Sports

| Sport | Records | iPhone | Watch | Goes to |
|---|---|---|---|---|
| Ride, E-bike ride | GPS track | ✓ | ✓ | `/activities`, with its bike |
| Gravel, mountain bike and e-mountain bike rides | GPS track | | ✓ | `/activities`, with its bike |
| Run, Walk, Hike | GPS track | ✓ | ✓ | `/activities` |
| Trail run, water sports, snow sports, Golf, skates | GPS track | | ✓ | `/activities` |
| Open-water swim | GPS track | | ✓ (water lock) | `/activities` as OpenWaterSwim |
| Indoor ride | Time. Watch: heart rate, calories, and the distance from a paired speed sensor. iPhone: heart rate, power and cadence from its Bluetooth sensors, and the distance from a trainer or wheel sensor | ✓ | ✓ | `/activities` as VirtualRide, with its bike |
| Indoor run | Time (Watch: distance from its steps) | ✓ | ✓ | `/activities` as VirtualRun |
| Pool swim | Time, lengths (you select the pool length on the Watch) | | ✓ (water lock) | `/activities` as PoolSwim |
| Strength, HIIT, Yoga | Time (Watch: heart rate, calories) | ✓ | ✓ | `/activities` |
| Racket sports, the other gym sessions, Indoor row, Climb, Other | Time, heart rate, calories | | ✓ | `/activities` |

**The list on the Watch is the list of the web.** The server sends its families of sports in `/ping` (`sports`, from `services/sports.TREE`), with the names of the web menus. The phone gives them to the Watch (`WatchLink.sportsKey`), and `HeadwindWatch/WatchSports.swift` shows them.

- The Watch does not show the plain **Swim**, because it must know if you swim in a pool or in open water.
- An older server sends no list. Then the Watch shows the 12 sports that each server accepts, and a swim uploads as Swim.
- To add a sport, add it to `services/sports.TREE`, `Shared/Sport.swift` and `HeadwindWatch/WorkoutIntents.swift` (the Action button). `tests/test_watch_sports.py` fails if one of them does not have it.

On the phone, a timed sport is a stopwatch. It does not use GPS, thus GPS does not use the battery. It also records the data of its Bluetooth sensors. The app keeps a session only if it is one minute or longer.

## Recording rides

### Sport, bike and kit
Select the sport before Start, on the phone or the Watch. For a ride, also select the bike. For other sports, select the shoes or other kit (the `kit` of `/ping`, api 8). For Strength, HIIT and Yoga, this shows only if some kit is the default for them.

The app starts with the item that you last selected for that sport on that device. If there is none, it uses the default of the server for the sport:

- **Bike:** the bike with the sport in its `default_for` (for an e-bike ride or an indoor ride), or else the default bike.
- **Kit:** the kit with the sport in its `default_for`. The server calculates the shared default of the family, thus an indoor run gets the shoes of the runs.

You cannot change them during the recording. Each recording uploads to `/api/v1/activities` with its sport. A ride has its `bike_id`, and all others have their `kit_id`. On foot, the live stats show pace, and the Watch records the applicable Apple Health workout.

You can change the bike or the kit later, before or after the upload. Use the menu of the recording in Recordings (`/activities/<id>/bike`, `/activities/<id>/kit`).

### GPS on the iPhone
GPS continues to record with a locked screen. During the recording, the phone sends its location to `/api/v1/live` each 15 s for Home Assistant. Each post has the id of the recording (`recording`), which the app makes at Start and keeps in the journal. The upload sends the same id as its `client_id`.

### Live tracking link (iPhone)
**Share live location** is on the Record screen. Its default is in Settings.

- At Start, the app asks the server for a link (`POST /api/v1/live/share`) and opens the share sheet with it.
- During a recording, the app also sends the track until now. It first makes the track thinner, as the server does (a point each 10 s or 25 m, a maximum of 5,000).
- While the link runs, the phone posts each `send_every_s` (5 s) and not each 15 s, also in the background.
- The idle post at Finish or Discard ends the link. The link then works for one hour. Until then, it stays on the Record screen, where you can send it again, copy it or stop it. **Stop sharing** is `DELETE /api/v1/live/share`.
- A 409 means that there is no outside https address. The app shows the reason from the server, with a button to the applicable Settings page. The recording continues without the link.

Files: `Headwind/Record/LiveShareController.swift`, `Shared/LiveShare.swift`.

### Contacts for the live link
**Settings → Live tracking link → Contacts to email it to** lists the persons to whom the server emails each new link. It is the same list as in Settings on the web, with a switch for each person (`GET/POST /api/v1/contacts`, `PATCH/DELETE /api/v1/contacts/<id>`).

- The reply to `POST /api/v1/live/share` names them (`contacts`: `sending`, `sent`, or `failed` with the reason).
- The phone then asks `GET /api/v1/live/share?recording=` each 3 s, for a maximum of one minute, until none has the status `sending`. The link card of the Record screen shows "Sent to Sam and Alex."
- If a person gets the link in this way, Start does not open the share sheet. **Send** is there for other persons.
- Each contact also has a **Safety alerts** switch (`safety_alerts`), which shows if the server sends it.
- **Alert after stopping for** sets the time (`safety.after_min` from `safety.choices`, `PUT /api/v1/contacts/safety`). The server emails the contacts if you stop for that time away from home while a link runs. It emails them again when you move.

File: `Headwind/Settings/ContactsView.swift`.

### Live posts from the Watch
This applies if **Share live location** is on at Start, and the Watch has its own token. The default of the switch comes from the Settings of the phone.

- A Watch recording with GPS posts to `/api/v1/live` itself each 30 s, with the id of its recording. It posts idle when it ends. It uses the connection of the phone if the phone is near, or else Wi-Fi or cellular.
- With its first post, the Watch asks for the link (`POST /api/v1/live/share`). While there is no signal, it tries again with each post.
- The Watch has no share sheet, thus it gives the link to the phone (`transferUserInfo`, `LiveLinkMessage`). The phone shows a notification ("Your live link is ready"). A tap on it opens the share sheet. The link also stays on the Record screen. The app asks for permission for notifications when you set the switch to on in Settings.
- At the end, the Watch tells the phone, which shows the link as finished. The phone does not post for a recording that the Watch makes.
- The server emails the link to the contacts itself, thus it goes out also if the phone is at home. The controls page of the Watch shows who got it. The Watch asks until the server is done, and then sends the link to the phone again with the result (`LiveLinkMessage.recipients`).
- **Stop sharing** on the controls page ends the link of the Watch with its own token (`DELETE /api/v1/live/share`, `WorkoutManager.stopLink`). It tells the phone (`LiveLinkMessage.stopped`), which removes the link. The Watch does not start a new link during that recording.

Files: `HeadwindWatch/WorkoutManager.swift`, `Headwind/Record/LiveLinkNotifier.swift`.

### Live Activity (iPhone)
During a recording, the Lock Screen and the Dynamic Island show the sport, time, distance, speed or pace, and heart rate. They also show if you share the live link. The time counts automatically (`Text(timerInterval:)`) and stops during a pause.

- The app starts the Live Activity at Start and ends it at Finish or Discard. It sends new figures each 10 s, and immediately after a pause, a resume or a change of the link (`Headwind/Record/RecordingActivityController.swift`).
- The **HeadwindWidgets** extension draws it (`HeadwindWidgets/RecordingLiveActivity.swift`). Its attributes are in `LiveActivity/`, which is compiled into the app and the extension.
- Nothing shows if Live Activities are off for Headwind in the Settings of the iPhone.

### Recording on the Watch
A recording runs as a HealthKit workout of the selected sport. This keeps the app in operation when the wrist is down, and supplies the heart rate. The Watch saves the finished ride to Apple Health with its route. It sends the ride to the iPhone as GPX, with the heart rate on each point.

The phone uploads the ride with its own pairing, thus you never pair the Watch. You can ride without the phone: the system keeps the transfer in a queue until the two are near each other.

**What goes on each point.** `Shared/PointReadings.swift` keeps the latest value of each sensor with its time. A value goes on a point only if the sensor gave it near the time of the point: 15 s for the heart rate, 10 s for power, cadence and the altimeter, 30 s for the running data. Without a new value, the point has none. `Shared/GPXWriter.swift` writes:

- the time with parts of a second, and the speed from GPS (`gpxtpx:speed`)
- the accuracy of the position and of the altitude (`hw:hacc`, `hw:vacc`), which the server does not use
- on the Watch, the altitude from the altimeter and the air pressure (`hw:altimeter`, `hw:pressure`), and if the iPhone was near (`hw:phone`)
- on a run with the Watch, the stride length, ground contact time and vertical oscillation (`hw:stride`, `hw:contact`, `hw:oscillation`), and the power of the Watch as `<power>`

The parser of the server reads these names (`_APP_STREAMS` in `services/parser.py`). An older server ignores them.

**The altimeter.** `HeadwindWatch/Altimeter.swift` reads the absolute altitude and the air pressure from Core Motion, for each sport with GPS except a swim. Watch these points:

- The climb still uses the altitude from GPS. The altimeter is there to compare the two.
- watchOS asks one time for permission for **Motion & Fitness**. Without it, the recording has the altitude from GPS only.
- Apple does not tell if the values come from the Watch or from an iPhone near it. `hw:phone` is what watchOS says about the reach of the iPhone.
- The relative altitude of Core Motion is wrong during a pause of the workout and for some seconds after it. Thus the app does not record it, and ignores the absolute altitude for 5 s after a pause.
- A simulator has no altimeter.

### The Watch without the phone
The phone gives the Watch its own token (`POST /api/v1/devices/watch`). The token is listed below the phone in **Settings → Phones**, and is revoked with it.

- If the phone did not take a finished ride in 45 s, the Watch uploads it itself through Wi-Fi or cellular. After a failure, it waits longer each time, to save the battery. When the ride is on the server, the Watch cancels the transfer in the queue.
- The upload uses a background `URLSession`. The Watch adds it to the queue when it saves the ride, and it starts after the 45 s. Thus it runs also if the system suspended the app (the wrist is down, or a different app is open).
- Each recording has the id that the Watch gave it, which is its `client_id` in the two methods. Thus the server keeps one copy.

### The pages of the Watch during a recording
Swipe between these pages:

1. The controls (End, Pause, Lock, the live link).
2. The figures.
3. For a sport with GPS, a map with the track until now (a `MapPolyline`) and your location (`UserAnnotation`). The distance and the time are above it (the distance and the pace on foot).

A session with only a time (an indoor ride, an indoor run, a pool swim, strength) has only the first two pages.

**Lock.** The button makes the app ignore touches, so that rain, a sleeve or an accidental tap does nothing to the recording. The app then shows the figures, or the step of a planned workout.

- Turn the Digital Crown to change the page: the figures, the step of a planned workout, and the map. It does not go to the controls, and it does not zoom the map until you unlock the screen.
- To unlock, tap the screen, then hold the lock for one second.
- This is a lock of the app (`LockCover` in `HeadwindWatchApp.swift`). Water Lock of watchOS also stops the Digital Crown, as a test on a real Watch showed. The app cannot stop the gestures of watchOS: a swipe can still open Notification Center, and the buttons still work. The recording continues.
- The two swims use Water Lock (`WorkoutManager.lockScreen`), and start with it on. An app can start it but not stop it: to unlock, hold the Digital Crown. In other sports, you can start it from Control Center.

**The camera.** The page moves the camera to each fix itself. It keeps the zoom that you set with the Digital Crown, and turns the map to the direction of travel from GPS. It does not use the follow mode of MapKit, because that mode sets the zoom back each time that it starts. It does not use the compass, because the compass points where the wrist points, and would have to run continuously.

**The track.** The app makes the track of the recording thinner as the fixes arrive (`Shared/MapTrack.swift`). It draws a fix only if the line would bend more than 3 m without it. This tolerance doubles each time that there are more than 2,000 points. Thus a long day draws as fast as a short one. The GPX file and the journal keep each fix. Each part between pauses is its own line.

**When the map rests.** If the wrist is down, in Always On, or on a different page, the map is dim and does not move or draw. It continues when the wrist comes up.

**Without a connection.** MapKit in an app does not use the offline maps that you downloaded in Apple Maps. Without a phone and a connection, the Watch possibly has only the tiles in its cache. The track and your location still draw, on the empty grid of MapKit.

File: `HeadwindWatch/MapPage.swift`. The line layer (`TrackLines`) can also draw a route below the track.

### Food diary
The food diary shows while Nutrition is on and the `api` of the server is 19 or more (`PingInfo.canLogFood`).

- **The queue.** Each change to the diary is a `FoodOp`: a food, a saved meal, water, an edit or a delete. It first goes into a queue on the phone (`FoodDiary`, Application Support/Food/queue.json). It shows on Today immediately, and the app sends the queue in sequence.
- **No double entries.** Each entry has the id of its operation as `client_id`, which is the same at each try. The server answers a repeat with the entry that it already has. Thus a lost reply does not log an entry two times.
- **Changes to a waiting entry.** A change to an entry that is still in the queue waits for the id of that entry.
- **When the app sends.** It stops when it cannot get to the server. It starts again when the app opens, the connection comes back, or you log something. Only the `{"error": …}` of Headwind removes a change from the queue, and the app tells you which one.
- **Load and send.** The app does not send and load `/today` at the same time, thus an entry never shows two times.
- **Offline.** The app keeps the last `/today` and the lists of the add screen, thus it can open without a connection. It deletes them when you unpair. The queue stays, for its own server.
- To add a new way to add a food, add a case to `AddFoodWay` (`Food/AddFoodView.swift`).

### Other days, Copy yd, drinks and your own foods
These show while Nutrition is on and the `api` of the server is 24 or more (`PingInfo.hasWholeDiary`).

- The Today tab shows one day of the diary (`FoodDiary.shown`, with `DiaryDay` for the dates), from `/today?date=`. It hides the cards that are only for today.
- Each `FoodOp` has its day. Thus an operation that the app sends after midnight, or after days without a connection, still goes to that day. **Copy yd** is also one `FoodOp` (`copy`).
- The app keeps the days that you last looked at, thus you can open them offline.
- A change to a list or a food does not go into the queue (`FoodShelf.swift`). Examples are a saved meal, a My Food, or the figures or photo of a food. Such a change needs a connection, and the app tells you when it fails. A new item keeps its `client_id` until there is a reply, thus a second try does not make two.
- The drinks, and the calories in a unit, come with `/today` (`services/alcohol.py`). Thus you change the list only on the server.

### A meal from photos or a description
**Photo or description** is on the add screen while the `api` of the server is 22 or more (`PingInfo.canEstimateMeal`).

- A maximum of 4 photos and a note go to `POST /nutrition/api/estimate-meal`. The app first draws the photos again as JPEGs of a maximum of 1600 px, without metadata.
- You examine the reply before the app logs it. `MealReview` (`Food/MealEstimate.swift`) is the same as the review on the web (`static/js/nutrition.js`, `pmRenderReview` to `pmEntries`). Change the two together.
- The log is one `FoodOp` (`batch`). Its entries and its water go in one `POST /nutrition/api/log-batch`, with the id of the operation as `client_id`.
- To save the meal for the next time is a different request, which does not go into the queue. The app tells you when it fails.
- The photos and the note (`MealDraft`, Application Support/Food/Draft) stay until you log the meal, clear them or unpair the phone. Thus you can try an estimate again later.
- The `ai` of `/ping` shows if an AI provider is set up.

### Follow a route
**Select a route on the phone.** **Follow a route** is on the Record screen before Start. It lists the saved routes of the rider for the selected sport (`GET /api/v1/routes?sport=`: the same family, or no sport). If the phone has a fix, the nearest start is first. Each route shows its outline, distance and climb, and there is a search.

**What the phone keeps.** When you select a route, the app gets it with `GET /api/v1/routes/<id>?sport=`. The reply has:

- The line, as a live link keeps it: `[lat, lng, metres along, metres climbed so far]`, simplified to a maximum of 5,000 points.
- `turns`, the turns in sequence (api 28): `{at, lat, lng, way, text}`. `at` is the distance along the line in metres. An older server does not send them, and the app then shows none.
- The pace of the athlete for the sport, and the predicted time.

The app keeps the route on the phone (`RouteStore`, Application Support/Routes), thus you can follow it without a signal. If there is no signal when you select it, the app uses a copy from before. The map draws the route below the track.

**How the app follows it.** During the recording, each fix that the recorder keeps goes to `RouteGuide` (`Shared/Routes.swift`). Its `RouteFollower` (`Shared/RouteFollow.swift`) is the `_follow` of the live link, in Swift:

- It first looks from 100 m behind the last match to 2 km ahead of it. It uses the location nearest to where the athlete should be at this time. Thus loops and out-and-back routes work.
- If there is no match there, it looks at the part of the route farther ahead, and then at the part behind. Thus it can correct a wrong match.
- Less than 200 m from the start of the route, it does not use a match on the second half of the route only, because a loop ends near its start. At the end of the route, it does not look behind, because the way home often crosses the route.
- The finish time is that of `_finish_s`: the distance and the climb that are left, at the moving pace until now (`MovingSoFar`). It first removes the effect of the climbing along the line (`climbedSoFar`, the `routeUp` of the share).
- Before there is one minute of movement, it uses the usual pace of the athlete for the sport.

**Turns.** The server finds them from the bends of the line (`services/route_turns.py`): a change of direction of 45° or more in 25 m on each side. It does not know the junctions or the names of the roads. The screen shows the next turn with its distance. With **Turn alerts** on, `TurnAlarm` gives one alert for each turn:

- The alert comes 10 s before the turn at the current speed, but never nearer than 30 m or farther than 150 m.
- A turn less than 40 m after another is in the same alert ("Turn left, then turn right").
- There is no alert before you join the route or while you are off it.
- The phone sends a notification, or vibrates if the app is open. The Watch has different taps for left and right.

**Off-route alerts.** `OffRouteAlarm` uses the distance from Settings (20, 30, 50 or 100 m; 30 at first). You are off the route if you are more than this distance from the line for 5 s, after you joined the route. You are back on it when you are in this distance again. With **Off-route alerts** on, each change gives one alert: a notification if the phone is in the background, or a haptic if the app is open. The app asks for permission when you first select a route.

**On the Watch:**

- The route that you select on the phone goes to the Watch (`WatchBridge.sendRoute`). The id, the sport and the alert settings are in the application context, and the route goes by `transferFile`.
- The Watch selects the route and the sport for its next recording, unless a recording is in progress. If you then select a different route on the Watch, that one stays until you select again on the phone.
- The Watch has its own picker on the start screen. It lists the routes that it keeps and, with its own token and a connection, those of the server.
- The map page draws the route below the track, with the next turn, the distance to go and the finish time above it. For an off-route alert, the Watch taps and makes a sound (`WKInterfaceDevice.play`, `.failure` for off, `.success` for back on).

**With a live link.** A live link from the phone or the Watch sends the route as `route`, and **Show my route** as `show_route`. This switch is adjacent to **Share live location**, and is off at first. If you change it during a recording on the phone, the app asks for the current share again with the new value. If a reply has no `route` after the app sent one, the server no longer has it, and the link card tells you.

The selected route ends with the recording that followed it.

Files: `Headwind/Record/RouteViews.swift`, `HeadwindWatch/WatchRoutes.swift`.

### Do a planned workout
The server sends each step in sequence, with the repeats written out and the targets for that day. `Shared/Training.swift` does the remaining part, for the phone and the Watch:

- `WorkoutRun` knows the step and what is left of it. It counts the active time of the recording, thus a pause also stops the workout. If the app slept, it goes to the correct step when it wakes.
- `TargetCheck` compares the power, the heart rate or the pace with the target. The warning comes after 10 s out of the target, but not in the first 15 s of a step (60 s for heart rate). It comes again after 30 s.
- `WorkoutGuide` keeps the selected workout, only for the day on which you selected it. It reads the figures of the recorder each second.
- The id of the workout is in the journal and in the summary of the recording. The upload sends it as `workout_id`.

**On the phone**, a recording with GPS also runs with the screen locked, and gives each change as a notification. A timed session can sleep then. Thus `WorkoutAlerts.plan` makes the notifications of its next steps before that.

**On the Watch**, `WatchWorkouts` keeps the workouts. The phone sends those of today and tomorrow in the application context. The Watch also asks the server, with its own token.

### Share a track
Share is on an activity with `can_share` in its detail (your own, with an outdoor GPS track). It is also on each route in the **Follow a route** picker, if the `api` of the server is 20 or more.

- `ShareTrackSheet` asks `GET /api/v1/shares/<activity|route>/<id>` for the links that work now, and if privacy zones removed a part. If there is no outside address, the reply gives the reason why you cannot make a link, and the applicable Settings page.
- Only **Make a link** makes a link (`POST`). The text above it tells you that any person with the link can open it. The app then opens the share sheet.
- **Switch off** is `DELETE /api/v1/shares/<link id>`.
- The GPX file (`…/route.gpx?name=`) is the same as the file from a link.
- If a reply is lost, the app loads the list again. Thus a link that was made shows, and you can switch it off.

Files: `Headwind/Sharing/`.

### Action button, Siri and Shortcuts (iPhone)
`StartRecordingIntent` (`Headwind/Record/RecordingIntents.swift`) opens the app and starts the selected sport. `HeadwindShortcuts` makes it available without a setup: in Settings → Action Button → Shortcut, with "Start a run in Headwind", and in Spotlight.

- It uses `RecordingStarter`, as Start on the Record screen does. Thus it uses the bike or kit that you last selected for the sport, and the live link if it is on by default. It first saves a recovered recording.
- If a recording is in progress, the app shows it and does not change it.
- If the app is not paired, or location is off for a GPS sport, nothing starts, and the app tells you why.
- There is no intent to stop a recording.

### Action button (Apple Watch Ultra)
1. Go to Settings → Action Button → Workout → Headwind.
2. Select the sport in First Press.

A press starts the recording: the system opens the app, and the app starts the workout session. A press during the recording pauses or resumes it. The Action button and the side button together also pause and resume it. File: `HeadwindWatch/WorkoutIntents.swift`.

### Power and cadence
You can pair a power meter or cadence sensor in the Bluetooth settings of the Watch. It then supplies the workout (watchOS 10), and each point has its data (`<power>` and `gpxtpx:cad` in the GPX file, which the parser of the server reads). The screen shows power as a 3 s average, as bike computers do. The GPX file keeps each reading as it came.

### Bluetooth sensors on the iPhone
These are for rides without the Watch. Pair them on the Sensors screen (Settings → Sensors, or the sensor button on the Record tab). The app works with heart rate straps, power meters, speed and cadence sensors, and smart trainers (Bluetooth FTMS), only with Bluetooth LE.

- Each sensor shows its connection, battery and live reading.
- This phone remembers the paired sensors. They connect while the Record tab is open and during a recording. If one disconnects, it connects again automatically.
- Heart rate, power (as a 3 s average) and cadence go on each GPS point and into the GPX file. A run uses only heart rate.
- A timed session takes a sample each second, and writes it to the journal. An indoor ride gets its distance from the trainer, or from a wheel sensor and the wheel size (2105 mm, unless you set it on the Sensors screen).
- The app asks for Bluetooth only when you first open the Sensors screen.

Files: `Headwind/Sensors/`. The GATT parser is in `Shared/GATT.swift` and `Shared/SensorReadings.swift`.

Not available yet: the power and cadence of a timed session on the server (`/activities` takes only the average heart rate), and control of a smart trainer.

### Uploads
The phone saves each ride first. It then uploads the ride as GPX through the usual import of the server (best efforts, segment matches, weather). It uploads a timed session as its summary.

- If an upload fails, for example offline, the app tries again when you next open it. The server ignores duplicates, thus a second try cannot make a second copy.
- Each recording uploads only to the server with which the phone was paired when you made it. If you pair with a different server, a waiting recording tells you this in Recordings. Its menu offers to upload it to the new server.
- This also applies to the Watch. The phone tells the Watch its server (`WatchLink.serverKey`), and the Watch writes it on each recording that it saves (`RideSummary.server`). The Watch uploads only the recordings for the server of its own token. The phone files a Watch recording for the server for which it was made, also if it arrives late.

### Photos
You can add photos from the library or the camera. Add them to a recording (Photos in its menu in Recordings), before or after its upload, or to any activity in Activities.

- **Format.** The phone draws each photo again as a JPEG of a maximum of 1600 px, because the server cannot read the HEIC pictures of an iPhone.
- **Upload.** The photos wait with the recording until it is on the server. They never delay the recording.
- **Permissions.** Only the suggestions (below) need access to the photo library. PhotosPicker needs no permission for the photo library, because it shares only the pictures that you select. The camera uses the camera permission that the QR scanner already uses.
- **Tiles.** On an activity, each photo has its own tile while it uploads. Tap a failed one to try again. Select deletes more than one photo, or drags them into a new sequence. The first photo is the cover.
- **Full size.** The photo has its caption, Edit caption, Place on the map and Delete. Before the app deletes a photo, it asks you.
- **On the map.** A placed photo is a pin with its thumbnail on the map of the activity (also for Zwift), which opens the photo. Place on the map (also in the menu of a tile) opens the track. Tap the location where you took the photo, or remove it from the map.
- **Location.** For an activity, the JPEG keeps only the GPS location of the picture and the time when it was taken (for a camera photo: now). The server uses them for the pin and then removes them (`PhotoPrep.jpeg(keepingPlace:)`).
- **Suggestions.** **Settings → Photos → Suggest photos from activities** is off at first. When you set it to on, the app asks for access to the photo library. The page of an activity then offers the photos and videos from its time, with **Add** and **Dismiss**.
  - The server gives the time (`photo_span` of `/activities/<id>`, api 34), with 5 minutes on each side. It also gives the time of each photo that it has (`taken_ms`), thus the app does not offer that photo again.
  - The app does not offer screenshots or shared albums. A photo stays on the phone until you add it. Its time and location go up with it as fields.
  - The phone keeps the activities that you dismissed (`PhotoSuggestions`).
- **Waiting photos.** You can remove and reorder the waiting photos of a recording. They upload in that sequence.

Files: `Headwind/Activities/ActivityPhotos.swift`, `Headwind/Activities/PhotoSuggestions.swift`, `Headwind/Record/PendingPhotosView.swift`.

### Videos
Videos are with the photos of an activity on a server at api 21, which sends them to an app that asks (`?videos=1`). They come from the web, a Strava export, or the apps (api 33).

- The tile and the pin on the map show the thumbnail of the video, with a ▶ (api 33). If the server has none, the tile is a frame that the app reads from the video (`VideoFrame`), and the pin is a ▶.
- The frame and the player (`AuthedVideo`) stream the file, with the device token in each request. They do not download it first.
- **Add a video.** The picker offers videos if the server is at api 33. `VideoUploads` keeps a copy of each one until the server has it, also if the page closes or the app stops.
- **Smaller first.** The server has no encoder. Thus `VideoPrep` makes an H.264 copy of a video that is HEVC, larger than 1080p or larger than 90 MB. It tries the export presets from the best to the smallest, and uses the first result below 90 MB. The maximum is 10 minutes. A video that is already correct goes as it is.
- **Place.** The copy does not contain the location. The app sends the location and the time adjacent to the file, for the pin on the map.
- **Upload.** A background `URLSession` sends one video at a time, and iOS starts the app for the reply. A failed upload starts again after a minute, then after longer times. A video that the server refuses stays on the page, with **Try again** and **Remove**. iOS can stop the export if you leave the app before the upload starts. It then starts again when you open the app.
- **With a recording.** The video waits with the photos of the recording, and goes to `VideoUploads` after the recording is on the server.

Files: `Headwind/Core/Videos.swift`, `VideoPrep.swift`, `VideoUploads.swift`, `VideoUploadTests`, `VideosUITests`.

### Crash safety and pauses
The app writes each GPS point to a journal file when it arrives. A timed session writes its progress each 30 s. If the system stops the app during a ride, the app offers to save the ride when you next open it.

A pause starts a new track segment in the GPX file. Thus the gap does not count as distance, and the map does not show it as a straight line.

## Apple Health

Apple Health is in the Settings of the app on the phone. You set each kind of data to on individually, and HealthKit then asks for that one. **Allow all** sets them all to on, and asks for them in one Health sheet. The kinds are steps, resting heart rate, HRV, sleep, vitals in the night, weight, body fat, active and resting calories, and workouts from other apps.

Headwind only reads the data, and sends it to your own server (`POST /api/v1/health/days`, one figure for each day and metric). It is safe to send the same data two times.

- Observer queries with background delivery wake the app when there is new data. The app also sends when it comes to the foreground.
- The first time, it goes back as far as you select (30 days to 3 years).
- When the app comes to the foreground, it asks HealthKit again for each kind that is on but has no answer in HealthKit. An example is after a reset of the permissions of Health. It then examines that history again, because HealthKit hides the data that it cannot share, and does not tell the app.

### Daily figures
- Steps, calories and HRV are the daily statistics of HealthKit. Thus the samples of the iPhone and the Watch count one time.
- Sleep is each asleep stage from each source. Overlaps count one time. The date is the morning when the night ends, also for the stages before midnight. Two hours or more without sleep start a new block, thus a nap is not part of the night.
- The figures of the night use the readings between the start and the end of the longest block of sleep of that day, if it is three hours or longer. These are the HRV of the night, the breathing rate and the blood oxygen.
- Apple gives one wrist temperature for each night. The app sends the change from the median of the 30 days before, if they have five nights or more. Breathing disturbances need iOS 18.
- HRV and the vitals also ask for sleep, because the app must know when the night was.
- `HealthSync.dayRules` goes up when the app calculates the figures in a different way. The app then sends the history again one time.
- The deep, core and REM sleep, the time awake and the time in bed come from one source for each night. This is the Watch if it recorded the night, or else the source with the most sleep stages. A night with only "asleep" (only an iPhone, or an older Watch) has none.
- If a day has a figure from Garmin, Headwind uses that figure. The HRV of Apple is SDNN through the day, and that of Garmin is RMSSD during the night. They stay apart, and the Overview tells you which one it shows. Apple has no sleep score or body battery.
- A weigh-in never replaces a manual one or one from Garmin on the same day.

### Workouts from other apps
The app sends these workouts as it sends the recordings of Headwind: with their route and heart rate, or as a timed activity without a route. Their client id is `ah_<uuid>`.

- A route shorter than one minute or 100 m counts as no route, because some apps save one old location with a workout. The app then sends the workout as a timed activity, with the duration, distance, calories and heart rate of Health.
- Before the app reads the routes and heart rate of a batch, it asks the server which of those ids it has (`POST /api/v1/activities/known`). It does not send them. Thus, for years of workouts, it sends only the new ones. The exception is a workout that went up without a route (refer to [Late routes](#late-routes)).
- A workout that you deleted on the server counts as one that the server has. Thus a sync does not bring it back.
- The app does not send the workouts of Headwind (the Watch saves each workout to Health), or sports that Headwind does not have (an elliptical, for example).
- If you delete a workout in Health, it stays on the server. The copy of the server is possibly the one that it kept from more than one.
- Settings shows what the last check found, by app, and the result for each.
- Settings shows a warning when the server refuses a workout. It also shows one when a check of your full history finds no workouts from other apps. HealthKit hides data that it cannot share and does not tell the app. Thus this usually means that Workouts is off for Headwind in the Health app.

### Late routes
An app must save a workout before its route. Thus Headwind can send a workout before its route is there.

- The app observes new routes as it observes workouts, and asks for background delivery. The documentation of Apple does not tell if routes can wake an app. If they cannot, the next sync finds them, whatever started it.
- Each sync examines the workouts that ended in the last 30 days (`HealthSync.routeWindow`). It uses only outdoor sports from other apps (`worthARouteCheck`).
- For those that now have a route in Apple Health, the app asks the server which ones it has without a track (`no_track` in `/activities/known`, api 15). It sends those again with the route and the same client id. The server adds the track to the activity that it has (`services/late_track.py`).
- If the server has a track for a workout, or if it was deleted there, the app remembers it as done and does not examine it again.
- A check of the full history (for example, after you go further back) does the same for each workout in it, one time.
- With an older server, the app sends nothing again.

**Remove Apple Health data from Headwind** deletes the daily figures and the weigh-ins on the server, and stops the sync.

## Logs

**Settings → Export logs** opens the share sheet with a text file. The file shows what the app did and why something failed. The version of the app, the version of iOS and the model of the iPhone are at the top.

To include the log of the Watch, first tap **Send log to iPhone** at the bottom of the start screen of the Watch app. It goes as recordings do (`transferFile`), thus it waits until the phone is near. The phone keeps the last one, and Settings shows when it came. In the export, it is after the log of the phone.

Each line has the time, a category and what happened. A failure has the word `FAILED`. The categories are:

- `sync`: pairing, the settings of the server, Apple Health, the queue of the food diary
- `recording`
- `sensors`
- `upload`
- `live`: readings and the live link
- `watch`: the data between the phone and the Watch.

The first 8 characters of the id of a recording are its name in the log. They are the same on the phone, on the Watch and in the `client_id` of its upload. Thus you can follow a recording from Start to the server:

```
2026-12-24T10:31:07.214+00:00 [recording] Ride 1A2B3C4D started, with GPS, location allowed, with sensors
2026-12-24T10:52:40.902+00:00 [sensors] FAILED Lost heartRate sensor 9F8E7D6C while recording, reconnecting: CBErrorDomain 6
2026-12-24T11:40:12.377+00:00 [upload] FAILED Uploading Ride 1A2B3C4D, waiting: no answer from the server: NSURLErrorDomain -1009 (offline)
```

- **Not logged:** each GPS point, sensor reading or live reading. When a gap in the GPS data (20 s) or in the readings of a sensor (30 s) ends, there is one line. When a recording finishes, one line shows the condition of the sensors. For live readings, there is a line when they start, when they stop, and when they first get to the server.
- **Never logged:** tokens, links, friend codes, locations, health figures, names (of a sensor or a contact) and the address of the server.
  - `LogLine` (`Shared/AppLog.swift`) takes counts, seconds, ids, the words of an enum and errors, each through a label. It does not take a plain string, thus most of these data do not compile.
  - An error is its kind and code, not its message, because a message can name the server. The answer of the server for a refused recording is in Recordings.
  - `AppLogTests` runs an upload, a live link and a pairing against a server with replies that are full of such data. `tests/test_app_logging.py` (a `guard` test) finds log calls that use a different method.
- **Where the log is:** the lines go to the log of the system and to a file on the device.
  - The system log is `os.Logger`, subsystem `io.github.atombrake.headwind`. Use Console on a Mac with the phone connected.
  - The files are in Application Support/Logs: a maximum of two of 512 KB, not in backups.
  - The export uses the file. `OSLogStore` gives an app only the lines of its current run. Thus, after a crash or a restart, it has nothing from the run that is important.

## iPhone Duo and other screen sizes

The app follows the size class, and never the size of the screen. Thus it works on the outer (compact) screen and the inner (regular width) screen of the iPhone Duo, in the two orientations. The layout changes when you fold or open the phone:

- Today and Overview show their cards in as many columns as fit (`CardColumns`).
- Record puts the controls adjacent to the map, and not on top of it.
- Activities is a `NavigationSplitView`: the list is adjacent to the open activity.
- On iOS 18, the tabs are `.sidebarAdaptable`, thus the system can put them where they are best for the screen.

All recording data is in objects that the app makes when it starts (`PhoneRideRecorder`, `RideStore`, `WatchBridge`), not in the views. Thus, if you fold or turn the phone during a ride, nothing is lost. The fold-specific APIs that Apple showed (reserved regions, ArrangementView) are only in the iOS 27.1 SDK. The app uses only what Xcode 16 and iOS 17 have, and the containers of the system stay away from the fold.

The plans for the apps (such as smart-trainer control) are in [TODO.md](../TODO.md), below **iPhone and Watch** in each priority tier.

## Requirements

- Xcode 16 or newer (the project uses folder-synchronised groups)
- iOS 17 or newer on the phone, and watchOS 10 or newer on the Watch
- A Headwind server, 0.7.47-beta or later, available through **https://** ([Putting it on the internet safely](../docs/REMOTE-ACCESS.md) has a compose file for Cloudflare Tunnel, and a Caddyfile)

## Run it

1. Open `ios/Headwind.xcodeproj` in Xcode.
2. **Simulator:** select an iPhone simulator and press Run.
3. **Your own iPhone:** add your Apple ID in Xcode → *Settings* → *Accounts* (a free Apple ID is sufficient). Then make the file `ios/Config/Signing.local.xcconfig` with your Team ID, which that Accounts pane and developer.apple.com show:

   ```
   DEVELOPMENT_TEAM = ABCDE12345
   ```

   - `Config/Signing.xcconfig` reads this file for each target, and git ignores it. Do not select the Team in *Signing & Capabilities*. Xcode writes it into `project.pbxproj`, and your team would then be in a commit.
   - If Xcode shows an error about the bundle identifier, change it to one that no other person uses.
   - Connect the phone, and set Developer Mode to on when iOS asks.
   - A build that is signed with a free Apple ID stops after 7 days. With a paid developer account, a build works for one year, and you can use TestFlight.
4. **Apple Watch and the widgets:** the same team signs the **HeadwindWatch** target and the two extensions. **HeadwindWidgets** (`io.github.atombrake.headwind.widgets`) is in the iPhone app, and **HeadwindWatchWidgets** (`io.github.atombrake.headwind.watchkitapp.widgets`) is in the Watch app.
   - Each app and its extension share an App Group (`group.io.github.atombrake.headwind`, in the four entitlements files). Xcode registers it for you, and a free Apple ID permits it.
   - If you changed the bundle identifier, also change the group, there and in `AppGroup` in `Shared/PairingStore.swift`.
   - The Watch app is also in the iPhone app. Thus, after you install the app on the phone, the paired Watch can get it (Watch app → *Available Apps*). You can also run the **HeadwindWatch** scheme with the Watch selected.
   - The Watch app needs the HealthKit capability, which Xcode adds from `Config/HeadwindWatch.entitlements`. The iPhone target also needs it, with background delivery, for Apple Health (`Config/Headwind.entitlements`).

## Versions

The two apps show their version: the iPhone in **Settings**, and the Watch at the bottom of its start screen. An example is `0.1.1 (2)`, which is the version and then the build number. It is in `Config/Version.xcconfig`, which all targets share, because the version of the Watch app must agree with the iPhone app that contains it.

Increase the version before each build that goes onto a phone or Watch. Then you know which build is on a device:

```sh
python3 ios/scripts/bump_version.py          # 0.1.1 -> 0.1.2
```

The parts of the version change as those of the server do:

- **patch** (`0.1.1` → `0.1.2`), the default: each build that you put on a device, for a correction or a new function.
- **minor** (`bump_version.py minor`, `0.1.7` → `0.2.0`): the app needs a newer server than the last version did. It is also for a change to the data that the app keeps on the device (the recording journal, the upload queue), if an older version would lose or misread that data.
- **major** (`bump_version.py major`, `0.x` → `1.0.0`): the app is no longer a beta.

The build number increases by one each time. `bump_version.py --show` shows the two numbers and does not change them. Builds in the simulator and test runs do not need a new version.

## Pairing

On the server, open **Settings → Phones**, and press **Show pairing code**. Then use one of these methods:

- Tap **Scan QR code** in the app.
- Point the Camera app of the iPhone at the QR code. The app registers the `headwind://` scheme, thus iOS offers to open it.
- Paste the `headwind://pair?...` link, which is below the QR code, into *Enter details manually*.

The app then shows a number, and waits. The page on the server shows the phone and the same number: press **Allow** there. The app gets its token only after that (`Session.pair`, `POST /api/pair`). If you open the page on the same iPhone, go back to the app after **Allow**. A link with `t=` in place of `c=` contains the token itself. The server makes it for older apps, and this app still reads it.

A link that you open from outside the app (the Camera app, a web page, a message) never pairs automatically. The app names the server and asks you first. If the link would replace the current pairing, the app names the two servers.

The QR code of a friend contains only the code (`hwfc_…`), so scan it in the app. An older Headwind puts it in a `headwind://friend?c=hwfc_…` link. If you open that link from the Camera app, it goes to *Add a friend* and does not pair. The link only fills in the code: the app connects when you tap **Connect**. If the phone is not paired yet, the link waits until it is.

The app keeps the token in the Keychain. If the server revokes the token, the next request gets a 401. The app then goes back to the pairing screen and tells you why.

## Development against a local server

Debug builds also accept `http://localhost` (or `127.0.0.1`), thus the simulator can connect to a development server on the same Mac. Release builds accept only https. **Settings → Phones** refuses an address without https, thus make a token from a shell:

```sh
python -c "from app import create_app; from services import device_auth
app = create_app()
with app.app_context(): print(device_auth.create('Simulator')[0])"
```

Then pair with the server `http://localhost:5001` and that token.

## Tests

Start each `xcodebuild` through `python3 scripts/one_at_a_time.py`. The builds and test runs on the same Mac then wait for each other ([docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md)).

```sh
xcodebuild test -project ios/Headwind.xcodeproj -scheme Headwind -destination 'platform=iOS Simulator,name=iPhone 17'
```

### Unit tests
The unit tests examine:

- pairing links, decoding and formats
- the calculations of a recording: distance, moving time, rejection of GPS jumps, climb, pauses, and GPX output (with power and cadence)
- journal recovery, also for timed sessions
- where each sport uploads to (by the `api` of the server), and the ids of the Watch
- the thin track of the Watch map (it keeps corners and turns, with fewer than 2,000 points after six hours)
- how Apple Health sleep data is combined, and which workouts are examined again for a late route
- the Bluetooth sensors: the GATT parser, counters that go back to zero, 3 s power, combined sensors, distance by sensor, and the samples of a timed session.

The decoding tests use JSON from a real server, in `HeadwindTests/Fixtures/`. If the shape of an endpoint changes, get new files. The tests then show what the app no longer understands.

### UI tests
The UI tests run against a live server. Without one, they skip themselves.

- `RecordRideUITests` simulates GPS, records a ride, and waits until the server accepts it.
- `LiveShareUITests` starts a run with "Share live location" on. A server with an https outside address gives the share sheet and then **Stop sharing**. A local server refuses. The test then makes sure that the app shows the reason and that the recording continues.
- `LinkedChartsUITests` needs an activity with two charts and a track, and one that you did with a friend (`TEST_RUNNER_HW_SEGMENT_ACTIVITY`, `TEST_RUNNER_HW_WITH_ACTIVITY`).
- `ListFiltersUITests` needs a bike with rides, and a friend who did some of them with you (`TEST_RUNNER_HW_FILTER_BIKE`, `TEST_RUNNER_HW_WITH_FRIEND`).
- `ServerSwitchUITests` pairs with one server and then with a different one (`TEST_RUNNER_HW_SERVER2`, `TEST_RUNNER_HW_TOKEN2`). The servers need different activities, and the first one needs a friend.
- `FavouriteSportsUITests` needs a server with Rides and Run in its favourite sports, and `TEST_RUNNER_HW_FAVOURITES=1`. It taps the buttons, and makes sure that the list and the sport filter menu follow.
- `ShareTrackUITests` makes, opens and switches off share links on an activity and a route (`TEST_RUNNER_HW_SHARE=links`). It also has one test for a server without an outside address, and one for a server from before api 20.
- `ToCheckUITests` and `ClimbCheckUITests` need real activities with something to check. The comment at the top of each file names them.
- `GalleryUITests` needs a server with photos and at least one video. It changes nothing. The test for taps at the edge of a tile needs `TEST_RUNNER_HW_GALLERY_CAPTIONS=1` (refer to its header).
- `SegmentListUITests` needs a segment on foot with no efforts, and the same segment in the other direction (`TEST_RUNNER_HW_EMPTY_SEGMENT`). Refer to its header.
- `PhotoSuggestionsUITests` needs a photo and a video in the library from the time of an activity (`TEST_RUNNER_HW_SUGGEST_ACTIVITY`). Refer to its header.
- `FoodLoggingUITests` writes to the food diary. Thus it needs `TEST_RUNNER_HW_FOOD=1`, and a test server with recent foods and a saved meal. Its header tells you how to run the offline part.
- `FoodDiaryUITests` (other days, Copy yd, drinks, My Foods, the photo of a food) needs `TEST_RUNNER_HW_DIARY=1` and food that was logged yesterday. The photo search needs a connection.
- `FriendPhotosUITests` needs a server with two linked friends, and codes that work for only some seconds. The Headwind of one friend must run, and that of the other must not. Refer to its header.
- `AppearanceUITests` opens each tab in light and in dark mode, and keeps a picture of each. Look at the pictures.
- `TrainingUITests` does a planned workout with an indoor ride. It needs two workouts for today (`TEST_RUNNER_HW_TRAINING`). It also follows a strength workout of today on the large screen (`TEST_RUNNER_HW_FOLLOW`). Refer to the comments in the file.
- `ReadinessUITests` needs a server with readiness on its last day (`TEST_RUNNER_HW_READINESS`).
- `ExportLogsUITests` opens the share sheet of the log.
- `MealPhotoUITests` needs a test server with a fake AI, and `TEST_RUNNER_HW_MEAL`. Refer to its header.
- `WidgetsUITests` puts the widgets on the Home Screen of the simulator, in the stages that its header lists.
- `StartRecordingUITests` makes the system run the intent (`AppIntentsTesting`, iOS 27).

First give the app permission for the location:

```sh
xcrun simctl privacy <device> grant location io.github.atombrake.headwind
TEST_RUNNER_HW_SERVER=http://localhost:5001 TEST_RUNNER_HW_TOKEN=hw_... xcodebuild test ... -parallel-testing-enabled NO
```

The UI tests of the **HeadwindWatch** scheme use a Watch simulator:

- They record a ride and a run, and examine the map page of each one. Only the ride test turns the crown to zoom the map, and puts the app in the background and opens it again.
- They record a strength session, which has no map page.
- They do a planned ride, and a strength workout set by set.
- They lock the screen during a recording, make sure that a swipe does nothing, turn the crown to go to the map and back, and unlock the screen.
- With `TEST_RUNNER_HW_SERVER` and `TEST_RUNNER_HW_TOKEN`, the Watch uploads one ride itself. A debug build gets the pairing from `HW_WATCH_SERVER` and `HW_WATCH_TOKEN`, and then does not use its link to the phone. `HW_WATCH_GRACE` decreases the 45 seconds that the Watch gives the phone first.

Before you start the tests, give the Watch a location that moves. The map tests fail if the route stops before they are complete. This route has 20 laps and continues for approximately 58 minutes. It has turns, so that the map has a track to draw:

```sh
lap="51.4545,-2.5879 51.4581,-2.5879 51.4581,-2.5836 51.4545,-2.5836"
xcrun simctl location <watch> start --speed=8 $(for i in $(seq 20); do echo "$lap"; done)
```

If a simulator never gave Headwind access to Health, the test completes the Health sheet itself (Review, each switch, Next, Continue, Full History, Done). This takes approximately 30 seconds the first time.

## Widgets

There are two widgets, in `HeadwindWidgets/FiguresWidgets.swift`: **Calories and water** (`GET /api/v1/today`) and **Week's totals** (`/overview`). They are small and medium on the Home Screen. On the Lock Screen, they are a rectangle and a line, and there is also a ring for the calories. `Shared/WidgetFigures.swift` calculates what they show.

- The extension asks the server itself, with the pairing of the app. It asks each 30 minutes, 15 minutes after a failure, and immediately after midnight, as often as iOS permits.
- The pairing is in the Keychain, in the App Group. When the updated app first opens, `KeychainPairingStore.load` moves a pairing from before the widgets. Thus the phone stays paired.
- `/ping` gives the units, and the functions that are off. If Nutrition is off, the food widget tells you.
- The folder of the App Group keeps the last figures, with the server from which they came. The widgets show these figures with their time if the server does not answer, and after their day is over.
- When the figures of the diary change, the app writes them there and makes the widgets look again (`Headwind/Core/WidgetFeed.swift`). This includes food that you log without a signal.
- A tap opens Today or Overview (`headwind://today`, `headwind://overview`).

**On the Watch**, `HeadwindWatchWidgets/WatchWidgets.swift` has three complications: **Record**, **Calories** and **Week's time**. Each has the shapes circle, corner, rectangle and line. A tap opens the Watch app.

- They use the same `WidgetFigures.swift` as the iPhone, and ask the server with the token of the Watch (`KeychainPairingStore.watch`). When the updated Watch app first opens, it moves the token to the App Group. Thus the Watch stays paired.
- `PhoneLink` makes them look again when the pairing changes.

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
    Training/              the Training tab, the page of a planned workout, and its card on the Record screen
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
  HeadwindWatchWidgets/    the Watch's widget extension: its complications
  LiveActivity/            compiled into the iPhone app and HeadwindWidgets: the Live Activity's attributes
  HeadwindTests/           Swift Testing unit tests
  HeadwindUITests/         end-to-end iPhone tests against a live server
  HeadwindWatchUITests/    end-to-end Watch recording test
```
