# Headwind for Android

This is a native Android app for a Headwind server, in Kotlin with Jetpack Compose. It is the equivalent of the iPhone and Apple Watch app in [`ios/`](../ios/README.md). It uses the same phone API (`routes/api_v1.py`) and the same pairing (`routes/phones.py`). The goal is that it does all that the iPhone app does. A Wear OS app will come later, for the functions of the Apple Watch.

**The app is at an early stage and is not released.** All its screens were tried on an emulator with real data, and it has UI tests. It was not tried on a real phone yet. There will be no APK until the app has its new name and thus its app ID (refer to `applicationId` in `app/build.gradle.kts`).

## Compared with the iPhone app

| Feature | iPhone | Android |
|---|---|---|
| Pairing by QR code, by a `headwind://pair` link, or with a typed address and token | ✓ | ✓ |
| Activities: all sports, in pages, with a search, and filters by sport and by owner | ✓ | ✓ |
| Activities filtered by gear, and by the person who did them with you | ✓ | ✓ |
| Activities filtered by Zwift world, and the Zwift route of an activity | ✓ | ✓ |
| The page of an activity: map, stats, charts, segments, photos and videos (add, delete, reorder, caption), delete | ✓ | ✓ |
| The same point on all the charts of an activity and on its map (server API 42), and on the comparison with a friend | ✓ | ✓ |
| Commute on an activity, and Same route: your other times on the route | ✓ | ✓ |
| The page of a segment: your efforts, the leaderboard, a chart, the map, and the time that you were paused | ✓ | ✓ |
| A list of the segments of one sport, and why a segment has no efforts (server API 43) | ✓ | ✓ |
| An effort on a segment beside another: the stops, the gap along the segment, speed, heart rate and power (server API 40) | ✓ | ✓ |
| The videos with the photos of an activity: a frame on the tile, play, delete, reorder, caption | ✓ | ✓ |
| Add a video to an activity or a recording: made smaller on the phone first, with an upload in the background | ✓ | ✓ |
| Suggest photos and videos on the phone that were taken during an activity (off at first) | ✓ | ✓ |
| The photos of a friend on their activity, only to look at | ✓ | ✓ |
| Gallery: all your photos and videos by month, with filters for the sport, the year, and photos or videos only | ✓ | ✓ |
| Photos and videos as pins on the map of the activity, and placed on it by hand | ✓ | ✓ |
| To check on an activity: what looks wrong, a climb against the map, the lifts of an uplift day to select, a date to set, a sport that is not sure, and the location on the map and the charts | ✓ | ✓ |
| The changes of an activity, with Undo | ✓ | ✓ |
| The analysis of the AI coach on your own activity, with a button to write it or write it again | ✓ | ✓ |
| Crop the start or end of an activity: two ends to drag on the map and the chart | ✓ | ✓ |
| The To check list: all activities with something to check, by kind | ✓ | ✓ |
| Done together: who did an activity with you ("With Sam", and for how long), a link to theirs, and "with Sam" in the list | ✓ | ✓ |
| Done together: their tracks on the map of the activity in their colours, and Compare: the two adjacent to each other (map, numbers, speed and heart rate charts) | ✓ | ✓ |
| Today: calories, macros, water, steps, goals, challenges, weight, food diary and activities | ✓ | ✓ |
| Food diary: recent foods, Go-Tos, saved meals, search, barcode, by hand; water; change and delete entries; offline | ✓ | ✓ |
| The remaining parts of the food diary: other days, Copy yd, Save as meal, drinks, the figures and photo of a food, and My Foods, Go-Tos and meals (make and delete) | ✓ | ✓ |
| A meal from photos or a description, estimated by the AI and checked before it is logged | ✓ | ✓ |
| Notices: what waits and the news, with a count on the Today tab, Not now and Dismiss, and a newer Headwind in Settings | ✓ | ✓ |
| Weight trend | ✓ | ✓ |
| What the last weigh-in means, on the weight trend | ✓ | |
| Overview: week, month, year and all time for each sport group, 12-week chart, latest recovery | ✓ | ✓ |
| Readiness and the vitals in the night, on Overview | ✓ | ✓ |
| Training on Today: the next workouts and the plan, or the buttons to make one on the web | ✓ | ✓ |
| Training: the form, suggestions and planned workouts, and a workout step by step in a recording (on Android, heart rate and power targets show without your reading, because the app has no sensors yet) | ✓ | ✓ |
| Follow a workout on a large screen, with the time of the workout, the countdown of the step, the next exercise and how to do it | ✓ | ✓ |
| Share on an activity: a link that any person can open, or the GPX file; the current links, to send again or switch off | ✓ | ✓ |
| Share on a saved route | ✓ | ✓ |
| Follow a route: the next turn, the distance to go, the finish time, and alerts for a turn and off the route | ✓ | ✓ |
| Record any sport with GPS, or timed, with the screen off; an upload to `POST /api/v1/activities`; the recordings with their upload, photos and GPX file | ✓ | ✓ |
| Bluetooth sensors: heart rate, power, cadence, speed, trainers | ✓ | |
| Widgets: the calories and water of today, the totals of the week | ✓ | ✓ |
| Start a recording from outside the app (Action button, Siri and Shortcuts; on Android a shortcut of the icon and a Quick Settings tile) | ✓ | ✓ |
| Live tracking link, and the contacts who get it or a safety alert by email | ✓ | ✓ |
| Friends: make a code (QR code or text, when it runs out, a new one), add a friend from a code | ✓ | ✓ |
| Health data (Apple Health on the iPhone, Health Connect on Android) | ✓ | |
| Settings: server, athlete, units, unpair | ✓ | ✓ |
| Light, dark or automatic in Settings | ✓ | ✓ |
| Move to the new address of the server | ✓ | ✓ |
| Export logs in Settings: what the app did and why something failed, as a text file | ✓ | ✓ |
| Watch (Apple Watch, Wear OS) | ✓ | |

When you add a function to one of the apps, add it to the other in the same change, or add an entry for it in TODO. Then update this table.

### Map library spike

The activity API supplies the coordinates of the route (`track`), and not a URL for map tiles. The map definitions of the web app are in `static/js/maps.js`. They include:

- Public XYZ PNG tile layers, such as CyclOSM (`https://a.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png`) and OpenTopoMap.
- Esri, with the tile path `{z}/{y}/{x}`.
- The Thunderforest and OS layers, which need a key.
- The world image `/api/v1/zwift/<slug>.png`, which needs a login.

The public XYZ layers do not use the token of the phone. The Zwift map images do.

For the first Android map, the `XYTileSource` of osmdroid is the simplest solution. It uses the public XYZ PNG URL directly, does not need a map account or an SDK key, and can draw the line of a route. The alternatives need more:

- Google Maps Compose needs a Google key and has its own base map.
- MapLibre can also use raster sources, but needs a setup of styles and sources. This single public XYZ layer does not need that.

The activity map uses CyclOSM directly, with the attribution for OpenStreetMap and CyclOSM. The Zwift world images continue to go through `ApiClient`, which sends the Bearer token. The app does not use the y/x path of Esri and the layers with keys as XYZ sources.

## Building

- **Android Studio** (`brew install --cask android-studio`): run it one time. Its setup wizard installs the SDK and accepts the licences. Then, in **SDK Manager**, install **Android SDK Platform 37.2** (Compose needs 37.1 or later to compile) and **Android SDK Command-line Tools**.
- **Java:** use the JDK in Android Studio. A newer system JDK can be too new for Gradle: `export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"`
- `local.properties` (not committed) has the path of the SDK: `sdk.dir=/Users/<you>/Library/Android/sdk`. Android Studio writes it when it opens the project.

From `android/`:

```sh
./gradlew :app:testDebugUnitTest      # unit tests (they read the iPhone app's fixtures in ios/HeadwindTests/Fixtures too)
./gradlew :app:assembleDebug          # app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### UI tests

`app/src/androidTest` has UI tests. They run on an emulator against a Headwind server with data, as the `HeadwindUITests` of the iPhone do. **Use a test server only, never an instance with your own data.** Port 5551 in the example is that of the test server. The tests add and delete a photo and a video, and change a caption and the Commute mark. They put these back at the end. The food tests add entries to the food diary, and the Record tests make activities. They delete them at the end.

```sh
adb reverse tcp:5551 tcp:5551
./gradlew :app:connectedDebugAndroidTest \
  -Pandroid.testInstrumentationRunnerArguments.hw_server=http://localhost:5551 \
  -Pandroid.testInstrumentationRunnerArguments.hw_token=hw_…
```

Some tests need the id of an activity. Give each id as an argument in the same way. Without its argument, a test is skipped:

| Argument | An activity with |
|---|---|
| `hw_segments` | segments that you did more than one time |
| `hw_photos` | a GPS track, where the test can add a photo and a video. `PhotoSuggestionsUiTest` also puts photos in the library of the emulator, and deletes them |
| `hw_zwift` | a Zwift world |
| `hw_together` | a friend who did it with you |
| `hw_same_route` | other activities on the same route |

These arguments are not the id of an activity:

| Argument | Value |
|---|---|
| `hw_empty_segment` | the id of a segment on foot with no efforts, which activities go along from the finish to the start. It also needs a segment in the other direction that has efforts |
| `hw_food` | `1` to run the food tests, which write to the food diary, or `online` to include a search and a barcode (Open Food Facts) |
| `hw_record` | `1` to run the Record tests, which give the app positions in place of the GPS of the emulator, and make activities on the server. They also follow a route of the server, and add and remove a contact |
| `hw_training` | `<ride id>,<other id>`: two planned workouts of today. The first is an indoor ride (`VirtualRide`) with three steps: **Warm-up** of 20 seconds, **Work** of 60 seconds with a target, and **Cool-down** of 60 seconds. The test discards its recording |
| `hw_follow` | the id of a planned Strength workout of today with named exercises: first a step with a time, then a set with repetitions, and then a rest. The test discards its recording. This test and `hw_training` also need `hw_record=1` |
| `hw_meal` | `ai` if a stand-in AI is behind the server, with the answers in `MealPhotoUITests.swift` |

Start each `./gradlew` through `python3 ../scripts/one_at_a_time.py`. The builds and test runs on the same computer then wait for each other, and no Gradle daemon stays in memory ([docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md)).

The ID of a debug build ends in `.debug`. Thus it installs adjacent to a release build, and does not replace it.

## Trying it against a server on your computer

The app needs `https://` to pair. A debug build also accepts `http://localhost`. This gets to your computer through `adb reverse`, on the emulator or on a phone that is connected by USB:

```sh
adb reverse tcp:5551 tcp:5551         # the device's localhost:5551 is now the computer's
```

Then pair with `http://localhost:5551` and a token from **Settings → Phones** on the server. That page makes a pairing only after the server has an https outside address (**Settings → Address and login**). For a development server without one, make a token from a Flask shell: `device_auth.create('Android emulator')` in `services/device_auth.py`, in an app context with the `DATABASE` of the server.

To open a pairing link as the camera does:

```sh
adb shell am start -a android.intent.action.VIEW -d "'headwind://pair?u=http%3A%2F%2Flocalhost%3A5551&t=hw_…'"
```

The link of the Phones page has a one-time code, `c=hwp_…`, in place of the token. The app then shows a number until you press **Allow** on that page (`Session.pair`).

## Logs

**Settings → Export logs** opens the share sheet with a text file. The file shows what the app did and why something failed. The version of the app, the version of Android and the model of the phone are at the top.

Each line has the time, a category and what happened. A failure has the word `FAILED`. The categories are the same as in the iPhone app:

- `sync`: pairing, the settings of the server and the food diary
- `recording`
- `upload`
- `live`: the readings during a recording, and the live link.

Each function that comes from the iPhone app adds its own category (refer to "Logs" in `ios/README.md`).

- The lines also go to logcat, with the tag `Headwind`: `adb logcat -s Headwind`.
- **Never logged:** tokens, links, friend codes, locations, health figures, names and the address of the server. `LogValue` (`core/AppLog.kt`) takes counts, seconds, ids, the words of an enum and errors. It does not take a string. `tests/test_app_logging.py` makes sure that the words of a line are plain text.

## How it's put together

- `core/` has no Compose, apart from the state of the Session. It contains:
  - `ApiClient`: OkHttp, the Bearer token, and JSON keys changed to camelCase, as the decoder of the iPhone does.
  - `Session`: pairing and `/ping`. A revoked token sends you back to pairing.
  - `PairLink`: the same checks and messages as `ios/Shared/Pairing.swift`.
  - `Units` and `Sport`.
  - `FoodDiary`: the Today screen, and the changes to the food diary that wait on the phone until the server has them. `Food` and `MealEstimate` have the calculations for a serving, a drink and an estimate.
  - `WidgetFigures`: what the Home Screen widgets show (`ui/FiguresWidgets.kt`, with Jetpack Glance). WorkManager asks the server each 30 minutes while a widget is on the Home Screen, and the app gives them its newer figures.
  - `RideRecorder`: the recording that runs, which belongs to the app and not to a screen. `Recording` has the rules of the iPhone app for the track, the time, the climb and the GPX file. Each point goes to a journal (`RideJournal`) at once, thus a stop of the app loses no more than the last second.
  - `RideStore`: the finished recordings and their uploads, each with a `client_id`, thus a second try makes no second activity. Each one belongs to the server that the phone was paired with.
  - `RouteFollow` and `Routes`: where you are along a route, the alerts, and the routes that the phone keeps.
  - `Training`: the plan that the server sends, with a copy on the phone, and the steps of a workout during a recording (`WorkoutGuide`). The rules are those of `ios/Shared/Training.swift`. The phone can sleep during a recording. Thus the app keeps the processor on (`WAKE_LOCK`) while a workout runs, and the next step comes on time.
  - `Appearance`: light, dark or automatic. The phone keeps the selection. For text in a status colour, use `LocalStatus` (`ui/Theme.kt`), which has a contrast of 4.5 to 1 or more in the two modes.
  - `LiveShare`: the live link of a recording. A problem with it never stops the recording.
  - `RecordingStarter`: the one way to start a recording, for the button, a shortcut and the tile. It never replaces a recording that runs.
  - `AppLog`: the log of the app (refer to **Logs**).
  - `Models`: the replies of the API, with the same names as in `ios/Headwind/Core/Models.swift`.
- `PairingStore` encrypts the token with a key in the Android Keystore, which never leaves the phone. The iPhone keeps it in the Keychain for the same purpose. Backups do not include it.
- `ui/` has one file for each screen. Each one is a port of its SwiftUI view, with the same text.
- `ui/RecordService.kt` is a foreground service. It keeps the app running during a recording and shows the notification. The position comes from the GPS of the phone itself (`LocationManager`), and not from the location service of Google. Android 12 and later start this service only from the open app.
- `ui/StartFromOutside.kt` has the shortcuts and the Quick Settings tile. Their activity is not exported, thus no other app and no web page can start a recording.
- A track shows where you live. Thus the recordings are not in the cloud backup, but they go to a new phone in a direct transfer.
- **Photo suggestions** (`core/PhotoSuggestions.kt`, `ui/SuggestedPhotos.kt`) read MediaStore. The app asks for the permission only when you set **Suggest photos from activities** to on in Settings. It offers only what is in the `DCIM` folder of the camera, and no screenshots. It does not ask for the location of a photo (`ACCESS_MEDIA_LOCATION`), because the server puts the photo on the map by its time.
- ZXing (`com.google.zxing:core`) draws the QR code of a friend code.
- The QR scanner is the code scanner of Google (Play services). It also reads the barcode of a product. The camera app of the phone takes the photos. Thus the app does not need its own permission for the camera. On a phone without Play services, you can type the details to pair, and paste the code of a friend.
