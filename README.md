<div align="center">

# Headwind

**Your rides and runs. Your food. Your hardware. Your friends.**

Headwind is a self-hosted app for training analytics, nutrition and body tracking. It is for cycling, running, swimming and all other sports. It has no cloud service and no subscription, and no other person has your data.

## 👉 [**Try the live demo**](https://headwind-demo.atombrake.info)

Press **Enter the demo**. You do not need an account or a password. The demo shows two years of data for an athlete who is not real: rides, walks, runs, hikes, swims and paddles in four national parks. The tracks are generated. The demo also has a friend, bikes, food and sleep data. You can try all the controls, because the demo resets each night.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Status: beta](https://img.shields.io/badge/status-beta-orange.svg)](CHANGELOG.md)
[![Docker](https://img.shields.io/badge/docker-amd64%20%7C%20arm64-2496ED.svg?logo=docker&logoColor=white)](https://github.com/AtomBrake/headwind/pkgs/container/headwind)

Headwind started from [lordmaa's original Headwind](https://github.com/lordmaa/headwind). It is now a separate project: see [Where Headwind came from](#where-headwind-came-from). To report a bug or to ask for a feature, [open an issue](../../issues).

<img src="docs/promo/headwind-hero.jpg" alt="Headwind: every sport, your data. A self-hosted training and health app." width="900">

</div>

---

## What is Headwind?

Headwind is one self-hosted web app that replaces the four or five services that most athletes use. It started as a cycling app, and rides still have the most functions. But runs, walks, hikes, swims, ski days, paddles, strength sessions and other sports are also full activities.

**Activity analytics**

- Import activities from Garmin Connect, from FIT, GPX or TCX files, or from a Strava export.
- See each activity on a map, with your photos at the places where you took them. You can also add videos. You can add and see photos and videos on the web and in the apps.
- Look through all your photos and videos on one page, by month, sport and year.
- See streams, weather, wind, splits, laps, and best times and records for each sport.
- Compare an activity with the other times that you did the same route.
- Use segments, goals and a GPS heatmap of all the places where you were.
- Plan routes on the map, on foot or by bike, on roads or off road. The planner uses the rights of way that OpenStreetMap records. It can also take you through the segments that you select, in the best order. It needs a [second container](docs/INSTALL.md#route-planner).
- Save routes, with a predicted time. The prediction uses your recent pace and climbing, or typical figures for the sport, adjusted for your fitness.
- Send a saved route to Garmin as a course, follow it in the phone apps or on the Apple Watch, or share it with a link.

**Gear and maintenance**

- Record bikes, shoes and other kit, with photos.
- Set default gear for each kind of activity. You can change the gear for each activity.
- Use a calendar to set which bike you used for which rides.
- See the distance on the parts that wear out, such as chains, cassettes, tyres, bar tape and sealant. Each part has a service log and "due" alerts.

**Nutrition and body tracking**

- Use a fast food diary with a barcode scanner, recent foods for each meal, saved meals and hydration.
- See your weight trend, and set calorie goals that include your training.
- Log food for any day on the web or in the phone apps. The apps also work without a connection.
- See the calories and water of the day on a Home Screen widget of your phone. The iPhone also has Lock Screen widgets, and the Apple Watch shows your calories on its face.
- Log food from a photo of the plate, if you set up an AI provider.

**Coaching and automation**

- Get an optional AI analysis of an activity in any sport. Use your own key or a local Ollama. The analysis runs when you ask for it, or when each activity arrives.
- Send sensors to Home Assistant through MQTT.
- Get push notifications.
- See one line on each page, and in the phone apps, that tells you what is new and what needs an answer.

**Phone apps**

- Record an activity with the screen off, follow a saved route with turn alerts, and send a live tracking link.
- See your activities, food diary and totals, and correct an activity that looks wrong.
- Use the iPhone and Apple Watch app, or the Android app, which is at an early stage. You build each app yourself. [The Android app](docs/FEATURES.md#the-android-app) lists what it does not have yet.

**A social layer without a central server**

- Link your Headwind directly to the Headwind of a friend. You then share activities, their photos (on the web and in the apps), profile pictures, segment leaderboards, the heatmap and challenges.
- See which activities you did together. Headwind finds them from the tracks and shows "With Sam", the track of your friend on your map, and your speeds and heart rates together. A filter shows the activities that you did with each friend.
- See on your Friends page when a friend is out with a live tracking link.
- A challenge invitation, its answer or a new activity gets to a friend in seconds.

Headwind runs on a Raspberry Pi, a NAS, a spare PC or a VPS. Your data is in one SQLite file that you can copy, back up and examine. Headwind connects only to the services that you configure, and to some public data APIs. [Privacy](docs/PRIVACY-AND-SECURITY.md#privacy) lists these APIs.

**Design principles**

- **Yours.** All the data is in one folder. You can export one activity as GPX or TCX. You can also export all activities, with a CSV list, their original files and their photos. You can back up all the data as one zip file.
- **Quiet.** There is no account, no analytics and no advertising. Headwind sends nothing to the developer.
- **One person per instance.** The stats, the PRs, the coaching and the login are for one person. A second person needs a different Headwind, in a second container ([procedure](docs/INSTALL.md#a-headwind-for-a-second-person)). You then link the two as friends.
- **Honest.** Headwind is a beta, and this README lists its limits. The AI coach is direct and does not flatter you.

---

## Where Headwind came from

[lordmaa](https://github.com/lordmaa) made the original Headwind ([lordmaa/headwind](https://github.com/lordmaa/headwind)) and released it under the MIT licence. Thank you to lordmaa, who built it and shared it: without that work, this project would not exist.

This repository started in October 2026 as a fork of the original at version 0.5.3-beta. It is now a separate project with different aims:

- all sports, not cycling first
- an iPhone and Apple Watch app, and an Android app
- more ways to import your history
- many corrections.

The two projects no longer share code, and each has its own maintenance. Report problems with this version **here**, not to the original project. The original is now rewritten, from its version 0.8. To move from the original (0.5 or the rewrite) to this version, see [Moving from the original Headwind](docs/MOVING.md#moving-from-the-original-headwind). That section lists the releases that we tested and the data that moves.

---

## Beta status — read this first

Headwind is a real application, and its maintainer uses it each day. Since the first public release, the project has had more security and code reviews, and releases have corrected the faults that they found. [Security notes](docs/PRIVACY-AND-SECURITY.md#security-notes) describes how Headwind protects your data now. Each push also examines the Python libraries for known vulnerabilities. The [CHANGELOG](CHANGELOG.md) lists the changes in each release, and the database migrations that Headwind does at the first start. But Headwind is still a beta:

- **You can find faults.** If you find one, [open an issue](../../issues).
- **There is one login, for one person.** The instance holds the activities of one person. It is not a multi-user system. A second person needs a second container, with a different port and data folder. See [A Headwind for a second person](docs/INSTALL.md#a-headwind-for-a-second-person). You can then link the two as friends. Do not give your login to a person if you do not trust that person with your data.
- **Make a backup before you upgrade**, and before you import years of history.
- **The iPhone and Apple Watch app is not on the App Store.** You must build it with Xcode (see [ios/README.md](ios/README.md)). We did not test it on all the devices that it supports.
- **The Android app is at an early stage, and there is no APK to download.** You must build it (see [android/README.md](android/README.md)). We tested it only on an emulator, and not on a real phone. Do not depend on it for a recording that you cannot lose.
- **Headwind has had only a small quantity of tests on a Raspberry Pi.** The Pi uses the arm64 image, the same as a Mac with Apple silicon. But a Pi has less memory and slower storage. The image also works in Docker Desktop on Windows, but it has had fewer tests there than on Linux.
- **Do not connect Headwind to the internet without HTTPS.** See [Putting it on the internet safely](docs/REMOTE-ACCESS.md).

---

## A quick tour

> All images show "Alex", the athlete in the [public demo](#public-demo). Alex is not a real person. The activities are generated, in four UK national parks. [Features](docs/FEATURES.md) describes each page in detail. [Every page and feature](docs/SCREENSHOTS.md) shows each screen.

<img src="docs/promo/riding-analytics.jpg" alt="Every activity, every place: maps, segments, best efforts and a heatmap of the lot" width="900">

### Dashboard
The dashboard shows lifetime totals, a 12-week chart, your goals and your recent activities. **Sync** gets new data from Garmin Connect, the Home Assistant weigh-ins and all linked friends at the same time.

<img src="docs/screenshots/dashboard.jpg" alt="Dashboard" width="900">

### Activity detail
The page has a map with wind, direction and distance markers. Its charts show elevation, heart rate, speed or pace, power and cadence against distance or time. The page also shows the weather at the start, and tells you if you had a headwind or a tailwind. It ranks the activity against the other times that you did the same route.

**Each page is correct for its sport.** A run and a Nordic ski have splits, a pool swim has SWOLF, a ski day shows each run, and a ski tour shows each climb and descent. For a bike park day or a ski day, the time, climb and speed do not include the lifts.

**Share**, on the web or in the phone apps, makes a link to the track of an activity or to a saved route. Any person with the link can open it. Headwind removes your privacy zones from it.

**Climb checks** are optional. Headwind compares the climb of each activity with the height of the ground along the track. It checks new activities when they arrive. The heights come from one of these sources:

- Open-Meteo.
- Terrain data that Headwind downloads to the server. With this source, no track leaves the server. You can keep all the terrain data, keep only the data for your latest activities, or delete each piece after the check.

If a barometer drifted or recorded nothing, Headwind offers the heights of the ground. If only a spike or an incorrect start height is wrong, it offers the heights only for that part. You can answer for one activity, or for all the activities that you select.

**The To check card** on the dashboard shows how many activities need an answer. **Check them** opens the list for each kind of check, and its selection bar answers many at the same time. The kinds are:

- **Activities that look wrong**: an impossible speed, a very short recording, a climb that does not agree, an impossible heart rate, or an incorrect date from the clock of the device. These activities stay out of the speed and weather analytics until you answer.
- **Climbs that look wrong** against the map.
- **Days that are possibly uplift days.**
- **Sports that are possibly wrong**: a walk or a run that was saved as a ride because of its pace, a ride with too little power at the pedals for its speed and climb (an e-bike), a type that is different in Garmin, or a second recording with a different sport.
- **Gear that does not agree**, when Gear is on: one activity that two devices recorded, on different bikes or kit.

For an impossible top speed or heart rate, the card tells you where it is and shows it on the map and the charts. The cause can be a spike, for example a GPS jump while the watch finds its position, or a strap that loses contact. For a spike, the card offers **Leave out the spike**. Headwind then calculates the top figure again without the spike, and keeps the recording so that **Undo** can restore it.

**The Changes card** on each activity lists what a check changed and what you answered. It includes a corrected elapsed time or date, an uplift day, and a change of sport by a check or by you. Each change has **Undo**.

**Headwind corrects impossible data without a question.** Examples are:

- a distance from a defective speed sensor
- a top speed from a GPS spike
- an impossible climb from a file in a Strava export
- a moving time that is very different from the track
- a ride in the virtual worlds of Zwift.

These corrections also go on the Changes card, and **Undo** restores the recorded data. They do not count as activities to check. To see them, use the **Fixed without asking** filter in the list, or the line on **Settings → Status and logs**.

**The iPhone and Android apps** have the same list, questions and answers. They also show the changes of each activity, with **Undo**.

<img src="docs/screenshots/ride-detail.jpg" alt="Ride detail" width="900">

### Heatmap
The heatmap shows all the places where you were, by date and sport. Your activities and those of each friend have different colours. You can export it in HD. Click a track to open its activity.

<img src="docs/screenshots/heatmap.jpg" alt="Heatmap" width="900">

### Segments and leaderboards
Draw a segment on any activity that has a map: a ride, a run, an open-water swim, a paddle, a kite session or a ski day. While you draw it, the charts show only that part of the activity. Headwind then finds all efforts of that kind in your history, and it includes each lap. The segment page shows PRs, a trend chart, and linked friends on the same leaderboard.

Select the time of an effort to see where you stopped and where you were ahead or behind. You can compare it with your PR, the PR of a friend or another effort.

The Segments page shows all segments on a map. When you zoom or move the map, the list changes to agree with it. You can export your segments as a file for any person who has a Headwind, and you can import their file.

<img src="docs/screenshots/segment-leaderboard.jpg" alt="Segment leaderboard" width="900">

### Analytics
This page shows speed or pace over time, monthly distance, a comparison of years, the weather, and best times and records for each sport.

<img src="docs/screenshots/analytics.jpg" alt="Analytics" width="900">

<img src="docs/promo/performance-context.jpg" alt="The rest of the day counts too: recovery, sleep, weight and a food diary beside your training" width="900">

### Training
The **Training** page has a calendar with your planned workouts adjacent to your activities. Make workouts by hand, or write your goals in your own words and let the AI write a plan. The Workout builder makes strength, calisthenics and flexibility workouts for your goals, equipment and time. It does not need an AI, but you can let one select the exercises. For an event, you can add its route as a GPX file and its website. Headwind shows which workouts you did, and suggests a change after a bad night or a missed workout. You decide if it changes anything, or you let Headwind change the plan automatically. In the iPhone, Apple Watch and Android apps, you can start a planned workout, and the app takes you through its steps.

It also shows your fitness, fatigue and form, your power curve, and your zones. The page of each activity shows its training load.

**Recovery** compares your HRV, resting heart rate and sleep with your own last 30 days, and gives a readiness figure from 0 to 100.

<img src="docs/screenshots/training.jpg" alt="The Training page: the plan, your form and the calendar" width="900">

**The Workout builder** asks for your goals, equipment, days and time, and puts the workouts on your calendar. A picture that moves shows how to do each exercise. [The Workout builder](docs/FEATURES.md#the-workout-builder) has the details.

<img src="docs/screenshots/workout-builder-exercises.jpg" alt="A strength workout, with a picture and a description of each exercise" width="900">

### Zwift
A Zwift ride or run shows on the map of its own world. The **Zwift** page has all the routes and segments, with your best times and the number of laps. Headwind finds the times in your activities.

<img src="docs/screenshots/zwift-route.jpg" alt="A Zwift route, with your best time and the map of its world" width="900">

### Gallery
Add photos and videos to an activity. The **Gallery** page shows them all, by month, with filters for the sport and the year.

<img src="docs/screenshots/gallery.jpg" alt="The Gallery: photos by month" width="900">

### Nutrition and weight
The food diary is fast to use:

- Scan a barcode, or select from the recent foods for each meal and your saved meals.
- Log drinks with their alcohol units, and log water.
- Copy the breakfast from yesterday.
- Set calorie goals that include your training.
- Change the size of a meal or the weight of an item. The macros change to agree.

The diary also counts fibre, total sugar, saturated fat and salt. For saturated fat and salt it uses the daily limits of the UK, unless you set your own.

If you set up an AI provider, you can take a photo of the plate, the packet or the menu. You can also write or say what you had, for example "a pint of Guinness and a bag of crisps". The AI estimates the calories, the macros, the alcohol units and the water. You examine each item before Headwind logs it, as one entry or as one entry per item. This works on the web and in the phone apps.

The iPhone and Android apps have the same diary, for any day. Your weigh-ins get a smoothed trend line and show your progress to your goal.

<img src="docs/screenshots/nutrition-day.jpg" alt="Nutrition diary" width="900">

### Goals and challenges
Set goals for distance, climb, time or number of activities. A goal is for each week, month or year, and for the sports that you select.

Race linked friends in a **challenge**. There are three kinds:

- a total between two dates
- a **segment race** on the segments that you select
- a **trail challenge** that follows a long route, such as the Coast to Coast, one part at a time, during many months.

### Gear
Record bikes, shoes and other kit, with a default for each kind of activity. Headwind shows the distance on parts that wear out, keeps a service log, and alerts you when a service is due. It can read which bike or shoes you used from Garmin Connect or from a Strava export (see [the gear guide](docs/GEAR.md)).

<img src="docs/screenshots/gear-overview.jpg" alt="Gear: your bikes, with what needs attention" width="900">

---

## Install

Headwind runs as a Docker image. The image is the same on a Windows PC, a Mac, a Raspberry Pi and a Linux server. You need Docker with the Compose plugin ([how to install it](docs/INSTALL.md#docker) on each platform). You do not need to clone the repository. Run these commands:

```bash
mkdir headwind && cd headwind
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example

docker compose up -d
docker logs headwind 2>&1 | grep -A3 "generated one"
```

1. Open **http://localhost:5001**.
2. Sign in as `admin`, with the password from the log. The log shows the password only one time.
3. Follow the setup wizard. It asks for your username (it suggests one from your name) and your units. The wizard also asks for your own password, because the generated password is only for the first sign-in. You can also connect Garmin and Home Assistant, which is optional.

To update, run `docker compose pull && docker compose up -d`.

[Install](docs/INSTALL.md) has the full instructions: each platform, Docker Desktop without Compose, the image tags, and a second Headwind for a different person. If you have the original Headwind or the old Windows app, see [Moving to Headwind](docs/MOVING.md).

---

## Documentation

- [Install](docs/INSTALL.md): Windows, Mac, Raspberry Pi and Linux, the first start, image tags, a Headwind for a second person, and the setup wizard.
- [Moving to Headwind](docs/MOVING.md): how to move from the original Headwind or the Windows app, and how to move an athlete to a different Headwind.
- [Features](docs/FEATURES.md): each feature in detail, and the phone apps. [Every page and feature](docs/SCREENSHOTS.md) has a picture of each screen.
- [Gear](docs/GEAR.md): bikes, shoes, parts and the service log.
- [Configuration](docs/CONFIGURATION.md): environment variables, how to turn features off, and the contents of the data folder.
- [Integrations](docs/INTEGRATIONS.md): Garmin Connect, Home Assistant and MQTT, AI coaching, friends and notifications.
- [Putting it on the internet safely](docs/REMOTE-ACCESS.md): a Cloudflare Tunnel or a different reverse proxy.
- [Backups, updates and your data](docs/BACKUPS.md).
- [Privacy and security](docs/PRIVACY-AND-SECURITY.md): the data that leaves your machine, privacy zones, and security notes.
- [Troubleshooting](docs/TROUBLESHOOTING.md).
- [The iPhone and Apple Watch app](ios/README.md): how to build it and install it on your phone.
- [The Android app](android/README.md): how to build it, and a comparison with the iPhone app.
- [How to contribute](CONTRIBUTING.md): how to make a pull request, and the rules that are easy to miss.
- [Development](docs/DEVELOPMENT.md): how to run Headwind from source, the tests, and the structure of the code.
- [Security design](docs/SECURITY-DESIGN.md): the security decisions, keys, limits and logs, for people who change the code.
- [How to write for Headwind](docs/WRITING.md): the rules for the documentation and the changelog.
- [CHANGELOG](CHANGELOG.md): the changes in each release.

---

## Bugs, ideas and feature requests

[Open an issue](../../issues) for any of these:

- a bug, or an import that failed
- a page or an instruction that is not clear
- a sport or a device that does not work correctly
- a feature that you want
- a function that works but is not easy to use.

Small requests are also welcome. The requests of users decide how Headwind grows. If you want to help with the code or the documents, read [How to contribute](CONTRIBUTING.md).

**Do not open an issue for a vulnerability.** The [security policy](SECURITY.md) tells you how to report it in private.

**New issue** has one form for a bug and one form for a feature request. In a bug report, include this information:

- the version (**Settings → Updates**, adjacent to **Check for update**)
- how you run Headwind: Docker on Linux, Docker Desktop on Windows or a Mac, a Raspberry Pi, or from source
- what you did, and the result that you expected.

To get the logs, use **Download diagnostics** on **Settings → Status and logs**. Read the file before you attach it, because it can contain the names and places of activities. For a problem in one of the apps, also attach the file from **Settings → Export logs** in the app.

---

## Known limitations and roadmap

**Known limitations**
- There is one login, for one person. There are no accounts or roles. A second person needs a [different Headwind](docs/INSTALL.md#a-headwind-for-a-second-person), and you link the two as friends.
- Headwind has had only a small quantity of tests on a Raspberry Pi. Docker Desktop on Windows has had fewer tests than Linux.
- Strava does not let new apps use its live API. Thus Headwind can only import a Strava export zip.
- Large imports, changes to many activities and large sets of AI analyses run in the background worker. They can be slow on small hardware.

**Roadmap (no promises)**
- Per-device scopes.
- More analytics, and more detail in the recovery view.

---

## Acknowledgements and licence

Headwind started from [lordmaa's original Headwind](https://github.com/lordmaa/headwind); see [Where Headwind came from](#where-headwind-came-from).

Headwind uses open data and software from these projects: [zwift-data](https://github.com/andipaetzold/zwift-data), [Open Food Facts](https://openfoodfacts.org), [Open-Meteo](https://open-meteo.com), [OpenStreetMap](https://www.openstreetmap.org) contributors, [Esri](https://www.esri.com) imagery, [OpenTopoMap](https://opentopomap.org), [CyclOSM](https://www.cyclosm.org), [Waymarked Trails](https://waymarkedtrails.org), [Leaflet](https://leafletjs.com), [Chart.js](https://www.chartjs.org), [Flask](https://flask.palletsprojects.com), [garminconnect](https://github.com/cyberjunky/python-garminconnect), [fitdecode](https://github.com/polyvertex/fitdecode), [gpxpy](https://github.com/tkrajina/gpxpy), [paho-mqtt](https://github.com/eclipse/paho.mqtt.python) and [Home Assistant](https://www.home-assistant.io).

Headwind has the [MIT licence](LICENSE). The licence file keeps the copyright notice of the original, together with the notice of this project.

## Public demo
**[Try it at headwind-demo.atombrake.info](https://headwind-demo.atombrake.info).** Demo mode (`HEADWIND_DEMO=1`) runs a Headwind that any person can try:

- Each page and action is off, unless we made sure that it is safe to show.
- The demo does not connect to the network around it.
- Visitors press **Enter the demo** to sign in.
- The data resets each night.

The data shows two years of an athlete who is not real, in four national parks. A routing engine drew the tracks, so the demo contains no real track. Only patterns without coordinates come from a real database: how frequently, how far, how fast and how hard. An audit stops the build if it finds other data from that database. [demo/README.md](demo/README.md) tells you how to build the demo and run it behind a Cloudflare tunnel.
