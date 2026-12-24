# Gear: bikes, parts, service, shoes and other gear

With Gear you can record which bike you used for each ride, and which parts are on each bike. You see the distance of each chain, tyre and cassette, and get an alert when something is due.
Headwind calculates all the values from your rides. Thus, if you correct the bike of a ride, you correct all the distances. Open it with **Gear** in the sidebar.

## 1. Add your bikes
Use **Gear > + Add bike.** Enter the name, type, brand, model and year, and add a photo if you want. If you used the bike before you started with Headwind, enter that distance.
The first bike becomes your **default**. Headwind puts each new ride on it automatically: rides from the Garmin sync, imported files, phone recordings and activities that you type in.

**Defaults for each kind of ride.** If you have more than one bike, use **Defaults for new activities** at the bottom of the Gear page. It has a line for commutes, mountain bike, gravel, e-bike and indoor rides, and for each other kind that you rode. It also has one line for all other rides. As an alternative, select the kinds under "Default for new rides" in the form of a bike.

- A commute goes on the commute bike, for all kinds of ride.
- Other rides go on the bike for their kind. If there is none, they go on the bike for all other rides.
- Headwind does not use retired bikes.
- Mountain biking and gravel types from Garmin come in as mountain bike and gravel rides. An older sync possibly saved some of these as plain rides. Use "Check activity types with Garmin" in Settings to correct them.
- The default sport types of a Strava bike (bikes.csv) become its defaults when you match it, if you do not have a default for them yet.

**E-bikes.** If the type of a bike is **E-bike**, the rides on it become e-bike rides. This occurs when you put a ride on it by hand, on the phone, from a Strava export or with Assign rides. It also occurs when you change the type of a bike to E-bike. Most head units do not record in their files that the bike is an e-bike, so the bike is frequently the only source.

A bike that a default gave to a ride does not have this effect, because it is only an estimate. If you move the ride to a bike that is not an e-bike, or change the type of the bike back, the ride gets its earlier sport again. This does not occur if you changed the sport yourself after that.

**When you change a default**, only later rides change. If you select **Commute** or change the sport of a ride later, Headwind selects its bike again. But it does this only if a default gave the bike. A bike that you, the phone or a Strava export selected stays.

To change older rides also, use the defaults card. It shows how many rides would change, and **Apply to past activities** changes them. This includes rides without a bike and rides that still have the bike from a default. If you select the option, it also includes rides on a different bike. Headwind did not always record who selected the bike, so it cannot recognise older rides that you set by hand. If you did not match the Strava bike of a ride yet, the ride waits for the match.

**When there are two recordings of an activity**, for example from Garmin and Strava, Headwind keeps one. The kept recording gets the bike or shoes of the other one only if it has none. If the two have different gear, the activity goes into the list **Gear to check**. The Gear page and the dashboard have a link to this list, and the activity shows it also. You can press **Use** to accept the gear of the other recording, or confirm the current gear. You can answer for one activity or for all.

The gear of the other recording counts in these conditions:

- A person, the phone or a file upload selected it.
- Its Strava export names it, and you matched that bike or pair of shoes.

Gear from a default does not count.

**Photos.** Headwind changes the size of a photo, saves it as a JPEG and keeps it adjacent to your database (`bikeimg/`). Thus photos are in the backups and stay after an upgrade.

## 2. Say which bike rode the older rides
You possibly have years of rides without a bike. **Gear > Assign rides** opens a calendar:

1. Select the days:
   * Click a day to select it. Shift-click to select a range.
   * As an alternative, set a **From / To** range. Select "all the way to today" for a range without an end.
   * As a third method, use a button: **From selected day to today**, This month, This year, **All unassigned rides**.
2. Select the bike.
3. Decide if rides that already have a bike stay as they are (this is the default).
4. Read how many rides will change. Headwind shows the exact number *before* you press Apply.
5. Press Apply.

Days with rides that have no bike have an orange outline. Each day with rides has a stripe in the colour of its bikes. The rides of the selected days are in a list below the calendar, and each one has its own bike menu. Thus you can use different bikes for a road ride and a mountain-bike ride on the same day. Headwind never changes walks, runs and hikes here.

**To set the gear one activity at a time**, click the number in the "activities have no gear" note on the Gear page. You can also click one of the types after it (rides, runs, walks and so on). The Activities page opens and shows only these activities, for all years. This is the "No gear" value of the **Gear** filter. A row of types with their numbers lets you show one sport only.

Each row has a menu at the end: a bike for a ride, and shoes or other gear for other activities. Headwind counts only the sports for which you have gear. For example, it counts runs when a pair of shoes is the default for runs or was used on a run. It does not count yoga, or a swim for which you have no gear. When you set the gear, the activity goes from the list. The same filter also lists the rides of a bike or the activities of a pair of shoes.

**To change one ride**, use the **Bike** menu at the top of the page of the ride.

## 3. Track the parts that wear out
Open a bike and use **+ Add a part**. Select a part from the list, or "Other part". The list includes the chain, cassette, chainrings, tyres, tubeless sealant, brake pads and rotors, brake fluid, cables, bar tape,
headset and wheel bearings, bottom bracket, cleats and suspension service. Each part has default intervals, which you can change:

| Interval | Meaning |
|---|---|
| **Replace every** (miles/km and/or days) | when you must replace it |
| **Check every** (miles/km and/or days) | when you must examine, measure, lubricate or fill it |

Use distance, days, or the two together. With the two together, the interval that ends first applies. For example, use days for sealant and bar tape, and distance for a chain.
If a part was already worn when you installed it, such as a second-hand wheelset, enter that distance under "already worn when fitted".

The distance of a part is the distance of the rides on that bike since the day that you installed it. Thus it always agrees with your rides.

## 4. Log the work
Use **Service log > + Log some work** and select the type: replaced, serviced, inspected, cleaned, adjusted or topped up. If you log an inspection or a service, the **check** interval of that part starts again.
If you log **Replaced**, Headwind retires the old part and keeps its distance in "Retired parts". If "Fit a new one" stays selected, Headwind also installs a new part with the same intervals.
If you delete a **Replaced** entry later, this does not bring back the old part. The old part stays retired, and the new part stays on the bike.

## 5. Alerts
A part is **soon** at 90% of an interval, **due** at 100% and **overdue** at 125%. You see this in three places: the coloured bars on the page of the bike, the "Needs attention" list on the Gear page, and a card on the dashboard.

Headwind also sends one message for each level (through ntfy, and a Home Assistant push if you set up MQTT). It does not send the same message again. When you check or replace the part, the alert starts again.

You can turn off the alerts for one part. To turn them off for a full bike or an item of kit, clear **Maintenance warnings** (`Bike.noWarnings`, `Kit.noWarnings`):

- There are no alerts.
- The Needs attention list and the dashboard do not show it.
- Its card has a "No warnings" chip in place of Due. Its own page still shows the wear.
- When you select the option again, Headwind sends the alerts that it did not send before.

Headwind examines parts with a time interval approximately each hour. Thus sealant becomes due even if you do not ride.

## 6. Shoes and other gear
Below the bikes, **Shoes and other gear** keeps all other equipment for an activity: shoes, a wetsuit, skis, a board or a boat. Use **Gear > + Add shoes or gear**.
Enter the name, type, brand, model, the date when you bought it, and its distance before Headwind. Also enter a **replace at** distance. The initial value for shoes is 700 km. Leave it blank for never.

* **Default sports.** Select the sports for which it is the **default** (runs, walks, hikes and so on, and commutes). Headwind puts each new activity of those sports on it, as it puts a new ride on its bike.
  * A sport has one default. If you select the sport on a different item, the default moves to that item.
  * The defaults card on the Gear page shows these defaults also, with the same rules as for bikes. A commute comes first. If you change the sport or the commute, Headwind selects the gear again, unless you selected it yourself. **Apply to past activities** changes older activities.
* **Distance and time** are the totals of its activities. If you move an activity to different shoes, you correct the two pairs.
* **Alerts.** At 90%, 100% and 125% of its replace-at distance you get one message each, as for a bike part. It also shows under "Needs attention" and on the dashboard.
* **Retire** a pair when you stop using it. It keeps its history and the date. It is no longer a default, and it sends no more alerts. You can still select it for an activity: it is last in the list, with the mark retired. Thus you can put an old run in the correct shoes. Retired bikes work in the same way.
* **Its page** is similar to the page of a bike. It has a photo, its figures, distance by year and by sport, and the recent activities with "See all". **Assign activities to it** works by date, for the sports that you select. Only a bike has parts and a service log.
* **To change the gear of an activity**, use the **Gear** menu on its page. To change many activities, use **Select** and then **Gear…** on the Activities page. This menu lists your bikes and your other kit. A bike goes on the selected rides, and kit goes on the selected activities of all other sports. If a group agrees with none of the selected activities, it is grey. Rides keep their bike and never get kit.
* **In the iPhone and Apple Watch app**, the Record screen has a kit menu adjacent to the sport, for all sports except rides. For a ride, it has a bike menu.
  * The kit menu starts on the default for the sport, or on your last selection for that sport on that device. A treadmill or trail run without its own default uses the default for runs.
  * **Kit** in the menu of a recording under Recordings changes it later.
  * The bike menu also starts on the default for that kind of ride. For example, an e-bike ride starts on the bike for e-bike rides.

## 7. Gear from Garmin Connect
If your bikes and shoes are up to date in Garmin Connect, Headwind can use them. Select **Use gear from Garmin Connect** in Settings > Garmin Connect. It is off by default, and while it is
off, Headwind never asks Garmin about gear. If your gear in Garmin is wrong, leave it off. Gear from a Strava export continues to work as before.

* **New activities** go on the bike or shoes from Garmin, and not on your default. If Garmin has no gear for an activity, or if the request fails, the activity gets the default. After a failed request, the daily check corrects the gear.
* **Matching.** Headwind matches Garmin gear automatically if only one of your items has the same name, or the same make and model. It also uses the Strava bikes and pairs that you matched. The other Garmin gear waits on **Gear > Garmin gear**.
  * For each item, select one of yours, add it as new, or leave it out (for example, a hire bike). Headwind asks one time. If you change the name in Garmin, nothing changes.
  * Until you answer, new activities on that bike or those shoes have no gear.
  * New gear starts at 0 km, because the total in Garmin includes the same activities.
  * The bar at the top of each page tells you when some gear waits. It does this also for bikes from a Strava export.
* **Past activities** do not change until you press **Check past activities** on that page. Headwind then gives the gear from Garmin to activities that have no gear or only a default. Activities on other gear stay as they are. If Headwind cannot know who selected that gear, the page offers to change it.
* **Headwind never changes gear that you selected by hand.** This includes your default bike, if you selected it yourself.
* **Changes in Garmin.** The daily check reads the latest 100 activities of each item in use. Full re-sync reads all of them. If an activity still has the gear from Garmin, it changes also. If you remove the gear of an activity in Garmin, the gear stays here.
* **Activities that are also on Strava.** Only the kept recording counts, so Headwind does not count a distance two times. If the Strava export and Garmin have different gear, the activity keeps the gear from Strava and goes into the list **Gear to check**.
* **Requests.** Headwind makes one request for each new activity.
  * If there are more than 20 at the same time, it makes one request for your list of gear and one for each item. It makes one more for each further 1,000 activities on the item. It does the same for past activities.
  * The daily check makes one request, and one for each item that is not retired.
  * If Garmin tells Headwind to slow down, the gear waits one hour and then continues from the same point. The sync itself does not wait.

## 8. Shoes from a Strava export
When you import a **Strava export**, Headwind makes an item for each pair of shoes that your walks, runs and hikes name. It puts those activities on the pair. If you last used a pair more than one year ago, it comes in as retired.

## Data and backups
Gear adds these items to the database. An upgrade creates them automatically and removes nothing.

- For bikes: the tables `Bike`, `Part`, `ServiceLog`, `PartAlert` and `BikeDefault`, the columns `bikeId` and `bikeAuto` on rides, and `defaultBikeId` on riders.
- For shoes and other gear: the tables `Kit`, `KitDefault`, `KitAlert` and `StravaKit`, and the columns `kitId` and `kitAuto` on activities.
- For gear from Garmin: the tables `GarminGearItem`, `GarminGearSeen` and `GarminGearUse`.

The `*Auto` columns contain the gear that a default gave to the activity, or -1 if you selected its gear by hand.
Photos of bikes and kit are in `<data folder>/bikeimg/`, which is `/data/bikeimg/` in Docker. Settings > Backup includes them, and Restore brings them back.

## Not in v1 (planned)
- The phone app does not have a Gear screen yet.
- The phone app has no bike or kit menu on the screen of an activity. It has one for a recording, under Recordings.
- You cannot move a component between bikes yet. Log a replacement on the new bike.
