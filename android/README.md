# Headwind for Android

A native Android app for a Headwind server, in Kotlin with Jetpack Compose. It's the counterpart of the iPhone and Apple Watch app in
[`ios/`](../ios/README.md), on the same phone API (`routes/api_v1.py`) and pairing (`routes/phones.py`), and it's meant to do everything
that app does. A Wear OS app will follow for the Apple Watch's part.

**It's early work and not released.** It pairs and lists your activities. The activity page, Today, weight trend and overview are written
but haven't been tried on a device yet: they're marked *untried* below. Nothing goes out as an APK until the app's new name, and with it
its app ID, is chosen (see `applicationId` in `app/build.gradle.kts`).

## Compared with the iPhone app

| Feature | iPhone | Android |
|---|---|---|
| Pairing by QR code, by a `headwind://pair` link, or by typing the address and token | ✓ | ✓ |
| Activities: every sport, paged, searched, filtered by sport and by whose | ✓ | ✓ |
| Activities filtered by gear and by who they were done with | ✓ | ✓ |
| An activity's page: map, stats, charts, segments, photos (add, delete, reorder, caption), delete | ✓ | ✓ *untried* |
| A Strava export's videos among an activity's photos: a frame on the tile, playing, delete, reorder, caption | ✓ | ✓ |
| A friend's photos on their activity, to look at only | ✓ | ✓ |
| Photos and videos pinned on the activity's map, and placed on it by hand | ✓ | |
| To check on an activity: what looks wrong, a climb against the map's, an uplift day's lifts to tick, a date to set, a doubtful sport; where it is on the map and the charts | ✓ | ✓ |
| An activity's changes, with Undo | ✓ | ✓ |
| The To check list: every activity with something to check, by kind | ✓ | ✓ |
| Done together: who an activity was done with ("With Sam", how long together), opening theirs, and "with Sam" in the list | ✓ | ✓ *untried* |
| Done together: their tracks on the activity's map in their colours, and Compare: the two side by side (map, numbers, speed and heart rate charts) | ✓ | ✓ *untried* |
| Today: calories, macros, water, steps, goals, challenges, weight, food diary and activities | ✓ | ✓ *untried* |
| Logging food: recent foods, Go-Tos, saved meals, search, barcode, by hand; water; changing and deleting entries; offline | ✓ | |
| The rest of the food diary: other days, Copy yd, Save as meal, drinks, a food's figures and photo, making and deleting My Foods, Go-Tos and meals | ✓ | |
| Notices: what's waiting and the news, with a count on the Today tab, Not now and Dismiss, and a newer Headwind in Settings | ✓ | ✓ |
| Weight trend | ✓ | ✓ *untried* |
| Overview: week, month, year and all time per sport group, 12-week chart, latest recovery | ✓ | ✓ *untried* |
| Share on an activity: a link anyone can open, or the GPX file; the links there are, to send again or switch off | ✓ | ✓ |
| Share on a saved route | ✓ | |
| Record any sport with GPS, uploading to `POST /api/v1/activities` | ✓ | |
| Bluetooth sensors: heart rate, power, cadence, speed, trainers | ✓ | |
| Widgets: today's calories and water, the week's totals | ✓ | |
| Start a recording from the Action button, Siri or Shortcuts | ✓ | |
| Live tracking link, contacts it's emailed to | ✓ | |
| Friends: make a code, add a friend from one | ✓ | |
| Health data (Apple Health on the iPhone, Health Connect on Android) | ✓ | |
| Settings: server, athlete, units, unpair | ✓ | ✓ |
| Moving to the server's new address | ✓ | |
| Export logs in Settings: what the app did and why something failed, as a text file | ✓ | |
| Watch (Apple Watch, Wear OS) | ✓ | |

When a feature is added to either app, add it to the other in the same change, or as a TODO entry beside it, and update this table.

### Map library spike

The activity API supplies route coordinates (`track`), not a map-tile URL. The current web map definitions in `static/js/maps.js` include
public XYZ PNG tile layers such as CyclOSM (`https://a.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png`) and OpenTopoMap, plus
Esri's `{z}/{y}/{x}` tile path, key-protected Thunderforest and OS layers, and the authenticated `/api/v1/zwift/<slug>.png` world image.
The public XYZ layers do not use the phone token; Zwift map images do.

For the first Android map, osmdroid's `XYTileSource` is the smallest fit: it consumes the existing public XYZ PNG URL directly, needs no map
account or SDK key, and can render a route polyline. Google Maps Compose would require a separate Google key and its own basemap; MapLibre can
support raster sources too, but needs a style/source setup that this single public XYZ layer does not. The activity map uses CyclOSM directly
with its OpenStreetMap/CyclOSM attribution. Zwift world images continue through `ApiClient` so the Bearer token is sent. Esri's y/x path and
the keyed providers are not silently treated as XYZ sources.

## Building

- **Android Studio** (`brew install --cask android-studio`), run once so its setup wizard installs the SDK and accepts the licences. Then in
  **SDK Manager**, install **Android SDK Platform 37.2** (Compose needs 37.1 or later to compile against) and **Android SDK Command-line Tools**.
- **Java:** use the JDK inside Android Studio. A newer system JDK may be too new for Gradle:
  `export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"`
- `local.properties` (not committed) points at the SDK: `sdk.dir=/Users/<you>/Library/Android/sdk`. Android Studio writes it when it opens
  the project.

From `android/`:

```sh
./gradlew :app:testDebugUnitTest      # unit tests (they read the iPhone app's fixtures in ios/HeadwindTests/Fixtures too)
./gradlew :app:assembleDebug          # app/build/outputs/apk/debug/app-debug.apk
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

With other builds or test runs going on the same computer, start Gradle through `python3 ../scripts/one_at_a_time.py`, which has them take
turns and leaves no Gradle daemon in memory ([docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md)).

A debug build's ID ends in `.debug`, so it installs beside a release build rather than over it.

## Trying it against a server on your computer

Pairing wants `https://`. A debug build also takes plain `http://localhost`, which reaches your computer through `adb reverse`, on the
emulator or a phone plugged in by USB:

```sh
adb reverse tcp:5002 tcp:5002         # the device's localhost:5002 is now the computer's
```

Then pair with `http://localhost:5002` and a token from **Settings → Phones** on the server. That page only makes a pairing once the server has an
https outside address (**Settings → Address and login**). For a development server without one, make a token from a Flask shell instead:
`device_auth.create('Android emulator')` in `services/device_auth.py`, inside an app context with the server's `DATABASE`.

To open a pairing link the way the camera would:

```sh
adb shell am start -a android.intent.action.VIEW -d "'headwind://pair?u=http%3A%2F%2Flocalhost%3A5002&t=hw_…'"
```

## How it's put together

- `core/`: no Compose here apart from the Session's state. `ApiClient` (OkHttp, the Bearer token, JSON keys turned to camelCase as the
  iPhone's decoder does), `Session` (pairing, `/ping`, a revoked token sends you back to pairing), `PairLink` (the same checks and messages as
  `ios/Shared/Pairing.swift`), `Units`, `Sport`, and `Models` (the API's replies, named as in `ios/Headwind/Core/Models.swift`).
- `PairingStore` keeps the token encrypted with a key in the Android Keystore, which never leaves the phone, as the iPhone keeps it in the
  Keychain. It's left out of backups.
- `ui/`: one file per screen, each a port of its SwiftUI view, with the same wording.
- The QR scanner is Google's code scanner (Play services), which needs no camera permission of the app's own. A phone without Play services
  can still pair by typing the details in.
