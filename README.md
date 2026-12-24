<div align="center">

# Headwind

**Your rides and runs. Your food. Your hardware. Your friends.**

Self-hosted training analytics for cycling, running, swimming and every other sport, plus nutrition and body tracking — no cloud, no subscription, no one else touching your data.

## 👉 [**Try the live demo**](https://headwind-demo.atombrake.info)

Press **Enter the demo**: no sign-up, no password. A made-up athlete's two years of rides, walks, runs, hikes, swims and paddles in four national parks, on generated tracks, with a friend, bikes, food and sleep. Play with anything; it resets every night.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Status: beta](https://img.shields.io/badge/status-beta-orange.svg)](CHANGELOG.md)
[![Docker](https://img.shields.io/badge/docker-amd64%20%7C%20arm64-2496ED.svg?logo=docker&logoColor=white)](https://github.com/AtomBrake/headwind/pkgs/container/headwind)

Built on [lordmaa's original Headwind](https://github.com/lordmaa/headwind), and now a separate project going its own way: see [Where Headwind came from](#where-headwind-came-from). Found a bug or want something added? [Open an issue](../../issues).

<img src="docs/promo/headwind-hero.jpg" alt="Headwind: every sport, your data. A self-hosted training and health app." width="900">



</div>

---

---

## What is Headwind?

Headwind is a single self-hosted web app that brings together the things most athletes spread across four or five services. It started as a cycling app, and rides are still its deepest part, but runs, walks, hikes, swims, ski days, paddles, strength sessions and the rest are first-class activities too.

- **Activity analytics** — import from Garmin Connect, FIT/GPX/TCX files or a Strava export; see maps (with your photos pinned where you took them), photos and a Strava export's videos on the web and in the apps, streams, weather, wind, splits, laps, best times and records for each sport, segments, comparisons with the other times you've done the same route, goals, saved routes with a predicted time from your recent pace and climbing (or typical figures for the sport, adjusted for your fitness) that you can send to Garmin as courses, follow in the iPhone and Watch app or share with anyone by a link, and a GPS heatmap of everywhere you've been.
- **Gear and maintenance** — bikes, shoes and other kit with photos, a default for each kind of activity (changeable per activity), a calendar to say which bike rode which rides, and mileage on the parts that wear out (chains, cassettes, tyres, bar tape, sealant...) with service log and "due" alerts.
- **Nutrition and body tracking** — a fast food diary with barcode scanning, per-meal "recent foods", saved meals, hydration, weight trend and calorie goals that account for your training. Log any day from the web or the iPhone app, with or without a connection in the app (the day's calories and water are on the iPhone's Home and Lock Screen widgets too), or from a photo of the plate with an AI provider set up.
- **Coaching and automation** — optional AI analysis of your rides, runs, swims and every other sport with your own key (or local Ollama), on demand or as each one arrives; Home Assistant sensors over MQTT; push notifications; and one line on every page, and in the phone apps, for what's waiting for you and what's new.
- **A social layer without a central server** — link your instance to a friend's directly to share activities, their photos (on the web and in the apps), profile pictures, segment leaderboards, the heatmap and challenges, see which of your activities you did together (found from the tracks: "With Sam", their track on your map, your speed and heart rate side by side, and a filter for the ones done with each friend), and see on your Friends page when one of them is out with a live tracking link. A challenge invitation, its answer or a new activity reaches a friend within seconds.

It runs on a Raspberry Pi, a NAS, a spare PC or a VPS. Your data lives in one SQLite file you can copy, back up and inspect. It only talks to services you explicitly configure (plus a few public data APIs listed [below](docs/PRIVACY-AND-SECURITY.md#privacy)).

**Design principles**

- **Yours.** One folder of data. Export any activity as GPX or TCX, or all of them with a CSV of the list, their original files and their photos, back up everything as one zip, no lock-in.
- **Quiet.** No account, no analytics, no ads, and nothing sent back to the developer.
- **One person per instance.** Your stats, your PRs, your coaching, and one login. Someone else needs a Headwind of their own, a second container beside yours ([how](docs/INSTALL.md#a-headwind-for-a-second-person)), and you link the two as friends.
- **Honest.** It's a beta; this README lists what's rough. The AI coach is deliberately blunt rather than flattering.

---

## Where Headwind came from

Headwind was created by [lordmaa](https://github.com/lordmaa), who wrote the original app ([lordmaa/headwind](https://github.com/lordmaa/headwind)) and released it under the MIT licence. Thank you for building it and sharing it openly: none of this would exist without it.

This repository began as a fork of it in October 2026, from the original's 0.5.3-beta, and is now a separate project going in a different direction: every sport rather than cycling first, an iPhone and Apple Watch app, more ways to import your history, and a lot of fixes along the way. The two no longer share code, and each is maintained on its own, so please report problems with this version **here**, not on the original. The original has since been rewritten (its 0.8 onwards). If you run the original, its 0.5 or the rewrite, and want to try this one, see [Moving from the original Headwind](docs/MOVING.md#moving-from-the-original-headwind), which lists the releases tested and what comes across.

---

## Beta status — read this first

Headwind is a real, working application used daily by its maintainer. The first public release (0.1.0-beta) went through a security and reliability review (restore safety, login hardening, injection fixes, Garmin sync reliability, resource limits), and every release since is listed in the [CHANGELOG](CHANGELOG.md), with any migration it runs at the first start. It is still a beta:

- **Expect rough edges.** Report them — [open an issue](../../issues).
- **One login, for one person.** There is one login for the whole instance, and the instance holds one person's activities. It is not a multi-user system: a second person needs a second container of their own, with its own port and data folder ([A Headwind for a second person](docs/INSTALL.md#a-headwind-for-a-second-person)), and the two link as friends. Don't give your login to anyone you don't trust with your data.
- **Back up before you upgrade** and before you import years of history.
- **The iPhone and Apple Watch app isn't on the App Store** — build it yourself with Xcode (see [ios/README.md](ios/README.md)). It hasn't yet been tried on every device it supports.
- **The arm64 (Raspberry Pi) image is new**, and Docker Desktop on Windows has had little testing so far.
- **Don't expose it to the internet without HTTPS** — see [Putting it on the internet safely](docs/REMOTE-ACCESS.md).

---

## A quick tour

> All images: the [public demo](#public-demo)'s made-up athlete "Alex", with generated activities in four UK national parks. [Features](docs/FEATURES.md) goes into each page in detail, and [Every page and feature](docs/SCREENSHOTS.md) has all 78 screens.

<img src="docs/promo/riding-analytics.jpg" alt="Every activity, every place: maps, segments, best efforts and a heatmap of the lot" width="900">

### Dashboard
Lifetime totals, a 12-week chart, your goals and your recent activities. **Sync** pulls in Garmin Connect, Home Assistant's weigh-ins and every linked friend at once.

<img src="docs/screenshots/dashboard.jpg" alt="Dashboard" width="900">

### Activity detail
A map with wind, direction and distance markers, and charts of elevation, heart rate, speed or pace, power and cadence against distance or time. **Share**, on the web or in the phone apps, makes a link to the way it went (or to a saved route) that anyone can open, your privacy zones cut out. Each page fits its sport (splits for a run, SWOLF for a pool swim, each run of a ski day, and a bike park or ski day's lifts left out of its time, climb and speed), with the weather at the start, a headwind or tailwind call, and a ranking against every other time you've done the same route. If you like, Headwind checks each activity's climb, new ones as they arrive, against the height of the ground along it (from Open-Meteo, or from terrain it downloads to the server, keeping it all, only what your latest activities need, or deleting each piece once checked, so no track leaves the server) and offers the ground's heights where a barometer drifted or nothing was recorded, or just where a spike or a wrong start height left the ground, one activity at a time or all the ones you tick together, with the dashboard's **To check** card counting what's waiting for an answer: activities that look wrong (an impossible speed, a blip, a climb that doesn't fit, a heart rate no heart has, a date the device's clock got wrong), which stay out of the speed and weather analytics until you answer; for an impossible top speed or heart rate the card says where along the activity it is, picks it out on the map and the charts, and, when it's a spike (a GPS jump as the watch found its position, a strap losing contact), offers **Leave out the spike**, which works the top figure out again without it and keeps the recording for **Undo**; climbs that look wrong against the map, days that might be uplift days, sports that may be wrong (a walk or run saved as a ride because of its pace, a type Garmin lists differently, or another recording of it that says another sport) and, with Gear on, an activity recorded twice on different bikes or kit. Each one's **Check them** opens the list of them, where the selection bar answers many at once. The iPhone app has the same list and questions, and each activity's changes, with **Undo**. Each activity's **Changes** card lists what a check changed and what you answered, an elapsed time or a date put right, an uplift day counted and a sport changed (by a check or by hand) included, with **Undo**. What Headwind puts right without asking, because it can't be real (a distance a faulty speed sensor made up, a top speed from a GPS spike, a file's impossible climb in a Strava export, a moving time far off the track's, a ride in Zwift's made-up worlds), goes there too, with **Undo** to keep what was recorded; it isn't counted as something to check, but the list's **Fixed without asking** filter and a line on **Settings → Status and logs** show what was. The iPhone and Android apps ask about an activity, a climb or a sport that looks wrong too, with the same answers.

<img src="docs/screenshots/ride-detail.jpg" alt="Ride detail" width="900">

### Heatmap
Everywhere you've been, by date and sport, yours and your friends' in their own colours, with an HD export. Click a track to open its activity.

<img src="docs/screenshots/heatmap.jpg" alt="Heatmap" width="900">

### Segments and leaderboards
Draw a segment on any activity with a map (a ride, a run, an open-water swim, a paddle, a kite, a ski day) and Headwind finds every effort of that kind in your history, each lap included, with PRs, a trend chart and linked friends on the same leaderboard. The Segments page maps them all, and its list follows the map as you zoom and drag it. Export yours as a file to send to anyone with a Headwind, and import theirs.

<img src="docs/screenshots/segment-leaderboard.jpg" alt="Segment leaderboard" width="900">

### Analytics
Speed or pace over time, monthly distance, year on year, the weather, and best times and records for each sport.

<img src="docs/screenshots/analytics.jpg" alt="Analytics" width="900">

<img src="docs/promo/performance-context.jpg" alt="The rest of the day counts too: recovery, sleep, weight and a food diary beside your training" width="900">

### Nutrition and weight
A food diary built for speed: barcode scan, recent foods for each meal, saved meals, drinks with their units, water, a copy of yesterday's breakfast, and calorie goals that count your training. Scale a meal or change an item's weight and the macros follow. Fibre, total sugar, saturated fat and salt are counted too, with the UK's daily limits for saturated fat and salt unless you set your own. With an AI provider set up, snap the plate (and its packet or the menu), or just say what you had ("a pint of Guinness and a bag of crisps"): the AI estimates the calories and macros, a drink's alcohol units and its water, and you check each item before it's logged, as one entry or one per item, on the web or in the iPhone app. The iPhone app has the same diary, for any day. Weigh-ins get a smoothed trend line and progress towards your goal.

<img src="docs/screenshots/nutrition-day.jpg" alt="Nutrition diary" width="900">

### Goals and challenges
Distance, climbing, time or activity-count goals for each week, month or year, for the sports you pick. Race linked friends in a **challenge**: a total over set dates, a **segment race** on the segments you choose, or a **trail challenge** that follows a long route such as the Coast to Coast a stretch at a time, over months.

### Gear
Bikes, shoes and other kit, a default for each kind of activity, and the distance on parts that wear out, with a service log and alerts when something is due. It can take which bike or shoes you used from Garmin Connect or a Strava export ([the gear guide](docs/GEAR.md)).

<img src="docs/screenshots/gear-overview.jpg" alt="Gear: your bikes, with what needs attention" width="900">

---

## Install

Headwind runs as a Docker image, the same one on a Windows PC, a Mac, a Raspberry Pi or a Linux server. You need Docker with the Compose plugin ([how to get it](docs/INSTALL.md#docker) on Windows, a Mac, a Raspberry Pi or Linux). Then, with no clone required:

```bash
mkdir headwind && cd headwind
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example

docker compose up -d
docker logs headwind 2>&1 | grep -A3 "generated one"
```

Open **http://localhost:5001** and sign in as `admin` with the password the log printed. It's printed only once. A setup wizard then asks you to choose your username (from your name) and, if you like, your own password, then your units and, if you like, to connect Garmin and Home Assistant. To update, run `docker compose pull && docker compose up -d`.

[Install](docs/INSTALL.md) has the rest: each platform, Docker Desktop without Compose, which image tag to run, and a second Headwind for someone else. Coming from the original Headwind or the old Windows app? See [Moving to Headwind](docs/MOVING.md).

---

## Documentation

- [Install](docs/INSTALL.md): Windows, Mac, Raspberry Pi and Linux, the first start, image tags, a Headwind for a second person, and the setup wizard.
- [Moving to Headwind](docs/MOVING.md): from the original Headwind or the Windows app, and moving an athlete to a Headwind of their own.
- [Features](docs/FEATURES.md): every feature in detail, and the iPhone and Apple Watch app. [Every page and feature](docs/SCREENSHOTS.md) has screenshots of all 78 screens.
- [Gear](docs/GEAR.md): bikes, shoes, parts and the service log.
- [Configuration](docs/CONFIGURATION.md): environment variables, turning features off, and what's in the data folder.
- [Integrations](docs/INTEGRATIONS.md): Garmin Connect, Home Assistant and MQTT, AI coaching, friends and notifications.
- [Putting it on the internet safely](docs/REMOTE-ACCESS.md): a Cloudflare Tunnel or another reverse proxy.
- [Backups, updates and your data](docs/BACKUPS.md).
- [Privacy and security](docs/PRIVACY-AND-SECURITY.md): what leaves your machine, privacy zones, and the security notes.
- [Troubleshooting](docs/TROUBLESHOOTING.md).
- [The iPhone and Apple Watch app](ios/README.md): building it and installing it on your phone.
- [Development](docs/DEVELOPMENT.md): running from source, tests, and how the code is laid out.
- [CHANGELOG](CHANGELOG.md): what each release changed.

---

## Bugs, ideas and feature requests

Please [open an issue](../../issues) for anything: a bug, something confusing, a sport or a device that isn't handled well, an import that went wrong, or a feature you'd like. Small requests are welcome too, and so are "this works but it's annoying". Headwind grows from what people ask for.

**New issue** offers a form for a bug and one for a feature request, which ask for what's below. For a bug, it helps to include the version (**Settings → Updates**, beside **Check for update**), how you run it (Docker on Linux, Docker Desktop on Windows or a Mac, a Raspberry Pi, or from source), what you did and what you expected. **Settings → Status and logs** has a **Download diagnostics** button for the logs; look through it before attaching it, as it can hold activity names and places. For a problem in the iPhone or Watch app, attach the file from the app's **Settings → Export logs** too.

---

## Known limitations and roadmap

**Known limitations**
- One login, for one person: there are no accounts or roles. A second person runs a [Headwind of their own](docs/INSTALL.md#a-headwind-for-a-second-person), and the two link as friends.
- The arm64 image is new and lightly tested, and so is Docker Desktop on Windows.
- Strava's live API is closed to new apps, so Strava is import-only (export zip).
- Large imports, changes to many activities and bulk AI analyses run in the background worker, and can still take a while on small hardware.

**Roadmap (no promises)**
- Per-device scopes.
- More analytics and a deeper recovery view.

---

## Acknowledgements and licence

Headwind began as [lordmaa's original Headwind](https://github.com/lordmaa/headwind); see [Where Headwind came from](#where-headwind-came-from). It stands on a lot of generous open data and software: [Open Food Facts](https://openfoodfacts.org), [Open-Meteo](https://open-meteo.com), [OpenStreetMap](https://www.openstreetmap.org) contributors, [Esri](https://www.esri.com) imagery, [OpenTopoMap](https://opentopomap.org), [CyclOSM](https://www.cyclosm.org), [Waymarked Trails](https://waymarkedtrails.org), [Leaflet](https://leafletjs.com), [Chart.js](https://www.chartjs.org), [Flask](https://flask.palletsprojects.com), [garminconnect](https://github.com/cyberjunky/python-garminconnect), [fitdecode](https://github.com/polyvertex/fitdecode), [gpxpy](https://github.com/tkrajina/gpxpy), [paho-mqtt](https://github.com/eclipse/paho.mqtt.python) and [Home Assistant](https://www.home-assistant.io).

Released under the [MIT licence](LICENSE), which keeps the original's copyright notice alongside this project's.

## Public demo
**[Try it at headwind-demo.atombrake.info](https://headwind-demo.atombrake.info).** Demo mode (`HEADWIND_DEMO=1`) runs a Headwind anyone can try: every page and action is shut unless it's been checked as safe to show, it connects to nothing on the network around it, visitors press **Enter the demo** to sign in, and the data resets every night. Its data is a made-up athlete's two years in four national parks, on tracks drawn by a routing engine, so no real track is in it; only coordinate-free patterns (how often, how far, how fast and how hard) come from a real database, and an audit refuses to publish anything else of it. [demo/README.md](demo/README.md) says how to build it and run it behind a Cloudflare tunnel.
