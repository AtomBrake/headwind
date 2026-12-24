# Gear module: bikes, service log, consumable mileage (plan, nothing built yet)

The request (2026-10-05): add bikes with photos, a default bike for each rider that you can change for each ride, and stats for each bike. Add a service log ("replaced the chain"). Add the mileage of
consumables, with notifications that you can configure ("your chain is due a check after X miles"). Later, sell it separately (Etsy).

## What exists today (checked)
- `Activity` has no column for a bike or gear. Rides come from the Garmin sync, from GPX, FIT and Strava-export imports, and from the phone app. All go through `_insert`/`garmin.py`, so one hook can put a bike on each new ride.
- Photo functions exist (`routes/riders.py::upload_avatar`: magic-byte detection, Pillow resize, saved under `static/avatars/`). Thus bike photos need no new functions.
- Notifications exist: `services/notify.py` (ntfy), and the HA `new_ride` MQTT topic (also used for walks). The phone app can show local notifications.
- The history of the original author has 4,292 rides / ~46,400 miles without a bike. Thus a bulk assignment ("all rides before X on bike Y") is necessary, and not optional.
- Headwind is **public, MIT** (github.com/AtomBrake/headwind). This has an effect on the separate sale of Gear (see below).

## Data model (all additions, removes nothing)
- `Bike(id, riderId, name, type, brand, model, year, photoPath, boughtOn, startMeters, trackFrom, archived)`; `Rider.defaultBikeId`.
- `Activity.bikeId` (nullable). A new ride gets the default bike of the rider AT THAT TIME, so a later change of the default never changes history.
  Old rides have no bike until you use the bulk assignment ("all rides before X on bike Y"). You can edit the bike on the ride page and in the phone app.
- `Component(id, bikeId, kind, name, installedOn, installedMeters, retiredOn, checkEveryM, replaceEveryM, checkEveryDays, notify)`. `kind` comes from a preset list (chain, cassette,
  chainrings, tyres front/rear, brake pads, cables, bar tape, bottom bracket, bearings, battery...). Each has a default interval that you can edit.
- `ServiceLog(id, bikeId, componentId?, date, odometerM, action replaced|serviced|inspected|cleaned|other, cost, notes, photoPath?)`. If you log "replaced", Headwind retires the old component and creates the new one at the current odometer value.
- Headwind CALCULATES the mileage, and never stores it. The odometer of a bike = `startMeters` + the sum of the ride distances of that bike. This includes indoor rides, because a chain also wears on a turbo trainer. The mileage of a component = current odometer - `installedMeters`.
  Thus, if you move a ride to a different bike, all values are automatically correct.
- `ComponentAlert(componentId, level)` records the level that Headwind already announced (90% "due soon", 100% "due", 125% "overdue"). Thus you get each message one time.

## Surfaces
- Web `/gear`:
  - bike cards (photo, odometer, items that are due)
  - a bike page with stats (rides, distance, climb, time, average speed, best efforts, a chart by year), a component table with progress bars, and a
    service log with a "Log service" form
  - a bike menu on the ride page, and a default-bike menu on the riders page.
- Phone app: a Gear screen, a bike menu on the ride detail, the camera for bike photos, and a local notification when something is due.
- Alerts: ntfy, the HA mobile-app push (use the `new_ride` channel with `kind: gear`), and a phone local notification. Headwind calculates them each night, and after you add a ride or move it to a different bike.
- Optional import: some rides of a Strava export have a gear id, but only 12 of those 4,292 rides do (all the same bike). Thus the import of history is useful but does not control the plan.

## Selling it separately (the decision to make first)
The core of Headwind is MIT and public, so any person can copy the contents of the public repo. Thus a paid module must be OUTSIDE the public repo.
It is a private package that loads through a small extension interface in the core. The interface registers a blueprint, runs a schema migration, and subscribes to "ride added" and "ride deleted".
The interface is small (~half a day), is useful without the module, and keeps the core free. The licence can start as a signed licence-key file with an offline check. Etsy delivers a zip and a key, and nothing connects to a server.
The Android Gear screen would be behind the existing `Entitlements.pro` gate.

## Phases (you can release each one)
0. Extension interface in the core, and the decision about the repo and licence (0.5 day).
1. Bikes, photos, default bike, bike for each ride, stats for each bike, bulk assignment (web).
2. Components, service log and calculated mileage.
3. Alerts (ntfy / HA / phone).
4. Android: Gear screen, bike menu for a ride, camera, local notifications.
5. Package for Etsy: private repo, licence key, installation and upgrade guide, screenshots.

## Open questions
1. Is a private plugin outside the MIT repo the correct method to sell it? Or does Gear stay free in the repo, and the paid product is something else?
2. Default components and intervals: do we start from a standard road-bike list that each user can edit? For example: chain ~2,000 mi check / 3,000 mi replace, tyres ~3,000 mi, pads by wear.
3. History: do we put existing rides on one default bike automatically, or leave them without a bike until you select one?
4. Do indoor / virtual rides count for component wear? (Proposal: yes, with an "exclude" switch for each ride.)

## The original author's history at the time
4292 rides, 46,397 miles, none with a bike.
