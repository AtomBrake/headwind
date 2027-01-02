# Features

[← Headwind](../README.md)

## A closer look

> All images show the data of the [public demo](../README.md#public-demo). This data is not real. The athlete "Alex" is fictional. The activities are generated in the Peak District, the Lake District, Snowdonia and the Yorkshire Dales. `scripts/screenshots.py` can make all the images again from a demo build, thus it is easy to keep them up to date.

<img src="promo/riding-analytics.jpg" alt="Every activity, every place: maps, segments, best efforts and a heatmap of the lot" width="900">

### Dashboard
The dashboard shows:

- Your lifetime totals.
- A 12-week performance chart. You can set it to distance, elevation, speed or calories. Its key lists only the sports that are in the chart.
- Your goals.
- Your recent activities, with a sport filter.

**Sync** at the top gets all new data at the same time: from Garmin Connect, from Home Assistant (weigh-ins) and from each linked friend. It uses only the sources that you set up. It waits for the end of the friends' sync. Then it tells you how many activities came in.

<img src="screenshots/dashboard.jpg" alt="Dashboard" width="900">

### Activity detail
The page of an activity shows:

- **A map.** You can select its type (satellite, grey, topographic, cycling). There are switches for direction arrows, distance markers and wind arrows.
- **Charts** of elevation and heart rate, speed or pace, power, and cadence. When you point at a chart, or tap it on a phone, all the charts show their values at that point, and the map marks the location. When you point at the track on the map, the charts do the same. An activity without a map has this for its charts too. In the iPhone and Android apps, drag along a chart to do this. The point stays when you lift your finger, so you can scroll to the other charts and the map.
- **The weather at the start:** the temperature, and the speed and direction of the wind. Headwind calculates from the direction of your route if the wind was a headwind, a tailwind or a crosswind.
- **A comparison of efforts.**

A **Distance / Time** switch above the charts sets the horizontal axis. Headwind remembers your selection. Against time, a stop shows as a gap. Some recordings have no distance along the way, such as a Zwift ride. Headwind then calculates it from the track, or from the speed if there is no track. An activity with none of these, such as a pool swim or a yoga session, always uses time.

Each page is applicable to its sport: pace and splits for runs, speed and splits for a Nordic ski, sets and SWOLF for a pool swim, each run of a ski day, the climbs and descents of a ski tour, and laps from your device. If the file has no climb for the laps, as from Zwift, Headwind calculates it from the altitude of the track.

**Climbs and descents** shows on a ski tour (the sport **Backcountry ski**), if the activity has altitude:

- Each climb and each descent has its own row, in order, with its vertical metres, distance, time, average speed and heart rate. A climb also has its climb rate, and a descent its top speed.
- The time does not include stops, such as a break at the top.
- A climb or a descent has a minimum of 30 m. A smaller dip on the way up does not divide a climb.
- Click the start of a climb or a descent to see it on the map.
- If you used a lift, its climb shows as one of the climbs.

**Same route** compares this activity with each other time that you did the same route. The start, the finish, the roads and the direction must be the same.

A Zwift ride or run shows only on the map of its Zwift world. It has no weather, because it was not outdoors.

<img src="screenshots/ride-detail.jpg" alt="Ride detail" width="900">

**Altitude** shows on an outdoor activity that you recorded with the Watch app. The Watch records its altitude in more than one way, so that you can find out which one is the best:

- **GPS** is the altitude that the climb of the activity uses.
- **Altimeter** is the altitude above sea level that the Watch calculates.
- **Air pressure** is the change of altitude from the barometer. It has no height above sea level of its own, thus Headwind moves it to the level of the altimeter.
- **Map** is the height of the ground on your route. It shows after Headwind compared the activity with the map.

The table shows the climb, the loss, and the lowest and highest point of each one. If your iPhone is near, the values of the altimeter and the barometer can come from the iPhone. Apple does not tell which device it is. Thus the page shows for how much of the recording the iPhone was near. For a sure test of the Watch, leave the iPhone at home.

<img src="screenshots/watch-altitudes.jpg" alt="The altitude of the Watch, recorded in more than one way: GPS, altimeter and air pressure, with the climb of each" width="900">

A run that you recorded with the Watch also shows your **stride length**, **ground contact time** and **vertical oscillation**. The apps show them too. If the Watch measured your power, the page has a chart for it.

If a sensor gives no value for some time, for example when the Watch is loose on your wrist, its chart has a gap there.

### Heatmap
The heatmap shows all the places where you did an activity. You can filter it by date range and sport, use any of the map types, and export it in HD (3440×1440). When you change the dates, the map zooms to the activities of that period.

- The heatmap opens with the last 12 months, on your usual area. This is the area with the most activities, for all sports. Thus one activity far away does not make your tracks too small to see. Select **Show all tracks** to see them all, and **Show usual area** to go back.
- If you have no activities in the dates that you select, the map stays on your usual area.
- On a phone, the filters are above the map. On a wide screen, they are on the map, at the top right.
- Each track follows your roads to less than 10 m (5 m in the HD export). It keeps the bends and the roundabouts, but a straight road has only a small number of points. Thus the page stays fast with many years of activities.
- To see which activity a track is, click or tap the track. The pointer changes to a hand above a track. Then you can open the activity.
- Where tracks are on top of each other, such as a regular commute, you get a list of them all. The newest is first.
- You can show your activities, the activities of one friend, or the activities of all persons together. Each person has a different colour.
- Zwift rides and runs show only if you include them. They show on the map of their Zwift world.
- After an update, the heatmap opens while Headwind still corrects your activities. If some tracks are not ready, the map tells you how many activities it still examines.

<img src="screenshots/heatmap.jpg" alt="Heatmap" width="900">

### Segments and leaderboards
Draw a segment on any ride. Headwind then examines your full history, ranks each effort, shows your trend on a chart, gives the difficulty and records your PRs.

While you make a segment, the charts of the activity show only the part between the start and end markers. They change when you move a marker. If a marker goes out of view, the map moves to show it.

These rules apply to an effort:

- A steep climb counts at any speed, also if you push the bike, if you continue to climb.
- If you stop during the segment, the effort counts. The time of the stop is part of the effort, as on Strava. The leaderboard shows the paused time below the time of the effort, on the web and in the phone apps.
- A stop at the start before you go, or at the end after you finish, is not in the time.
- An effort must follow the line of the segment. A different path between the same start and finish does not count. Examples are a road around a steep path, or the second of two trails down a hill.
- Each lap counts. If an activity does a segment more than one time, there is one effort for each lap. The activity and the leaderboard show them as lap 1, lap 2, ...

If a segment has no efforts, its page tells you if activities go along it in the other direction, or in a different sport. You can then make a segment in the other direction, or change the sport of the segment. The phone apps show the reason too.

In the iPhone and Android apps, **Segments** is at the top of the **Activities** list. It lists the segments of one sport. You can sort the list, and find a segment by its name.

<img src="screenshots-apps/segments.jpg" alt="Segments in the iPhone app: the list, and a segment that shows why it has no efforts" width="600">

If you import your Strava export again, Headwind does not bring back the segments that you deleted. **To review** lists them, and you select the ones that you want back.

A friend's sync does not bring back a segment that you deleted. [Restore a deleted segment](#restore-a-deleted-segment) tells you how to get it back.

The segments and efforts of linked friends show on the same leaderboard.

Select the time of an effort to analyse it, on the page of the segment or of the activity. In the phone apps, tap the effort on the screen of the segment. This works for all sports that have segments.

- **Where you stopped:** each stop shows on the map and on the charts, with its length. You also see your time without the stops.
- **Where you were ahead or behind:** Headwind compares the effort with your PR. You can select a different effort: the PR of a friend, or another effort of yours. A chart shows the seconds between the two along the segment, and the page tells you where you gained and lost the most.
- **Speed or pace, heart rate and power** of the two efforts show on the same charts, if the recordings have them. Point at a chart to see the same place on all charts, and where each athlete was at that moment on the map.

Headwind compares the two at the same places along the line of the segment, because two devices can measure different distances. If a friend hides a part of their track, for example with a privacy zone, the charts have a gap there. The map shows only the line of the segment and the stops, and not the track of the friend.

<img src="screenshots/segment-leaderboard.jpg" alt="Segment leaderboard" width="900">

### Analytics
Analytics shows speed (or pace) over time, monthly distance, year-on-year data, the distribution of lengths, the days of the week, and weather scatter charts. It also shows the best times and records for each sport. You can filter all of it by sport.

<img src="screenshots/analytics.jpg" alt="Analytics" width="900">

<img src="promo/performance-context.jpg" alt="The rest of the day counts too: recovery, sleep, weight and a food diary beside your training" width="900">

### Training
Training has a calendar for planned workouts, a builder for strength and calisthenics workouts, plans from the AI, your fitness and form, your power curve and your zones. See [Training in detail](#training-in-detail).

<img src="screenshots/training.jpg" alt="The Training page: the plan with its progress, your form, and the calendar with workouts and activities" width="900">

**The Workout builder** makes strength, calisthenics and flexibility workouts from your answers. A picture that moves shows how to do each exercise. See [The Workout builder](#the-workout-builder).

<img src="screenshots/workout-builder-exercises.jpg" alt="A strength workout: a picture and a description of each exercise, with a button to replace it" width="900">

### Zwift
The Zwift page has all the routes and segments of Zwift, with your best times. A Zwift activity shows on the map of its own world. See [Zwift rides and runs](#zwift-rides-and-runs).

<img src="screenshots/zwift-route.jpg" alt="A Zwift route: your best time, the laps, and the route on the map of its world" width="900">

### Gallery
The Gallery page has the photos and videos of all your activities, by month. See [Photos and videos](#photos-and-videos).

<img src="screenshots/gallery.jpg" alt="The Gallery: photos by month, with the activity of each one" width="900">

### Nutrition
The food diary is made for speed. It has a barcode scanner, recent foods for each meal, saved meals, hydration, macro rings, and calorie goals that include the calories that you burn in training.

<img src="screenshots/nutrition-day.jpg" alt="Nutrition diary" width="900">

### Smaller (or bigger) portions
If you ate less than a saved meal, scale the full meal with one tap. The weight and all the macros change together. You can also open one item and change its weight.

<img src="screenshots/nutrition-meal-portion.jpg" alt="Meal portion scaling" width="900">

### Change the weight, macros follow
You can change the weight of any item in the diary. The calories, protein, carbs, fat, fibre, sugar, saturated fat and salt then change in proportion. If an entry has no recorded weight, the first weight that you type becomes its baseline.

<img src="screenshots/nutrition-weight-edit.jpg" alt="Editing a food's weight" width="900">

### Weight trend
This page shows your daily weigh-ins with a smooth trend line, the rate of change, and your progress to your goal. The chart is easy to read for a week and for years of daily data. It has a line at each stone (or 5 kg) that you lost. You can set these lines to off.

**Your last weigh-in** tells you if the change is a normal swing for you or more than that. It also shows what can explain it, for example more salt than usual or a hard training day. It uses arithmetic only.

To see the weigh-in, the trend, the change and the source of a day, point at the chart, or tap it on a phone.

<img src="screenshots/weight-trend.jpg" alt="Weight trend" width="900">

### Goals and challenges
**Goals.** You can set a goal for distance, climbing, time or number of activities. A goal is for each week, month or year. It is for all sports or for the sports that you select ("3 activities a week, rides or runs"). The Goals page and the dashboard show if you are ahead of an even pace. You have only the goals that you set.

**Challenges.** On the **Challenges** page, you compete with linked friends between set dates. Each Headwind calculates the standings from the activities that it syncs.

**Edit** changes a challenge that you started. You can change the name, the dates, the type, the target and the persons that you invite. For a segment race, you can also change the segments and their sequence. The steps are the same as when you started it. Friends get the change with their next sync. A person who joined stays in the challenge. If you clear a friend who did not join, that friend loses the invitation.

#### Suggest a change to a challenge
In a friend's challenge that you joined, **Suggest a change** opens the same form. You send it to the friend who started the challenge. You cannot suggest a change to the list of invited persons.

- Nothing changes until your friend answers. Your friend sees your changes adjacent to the challenge as it is now, with **Accept** and **Turn down**.
- If your friend accepts, only your changes apply, for all persons in the challenge. Other changes that your friend made after your suggestion stay.
- The challenge shows you the status of your suggestion. If your friend makes the same change, the suggestion shows as made. If your friend makes a part of it, the remaining part stays open.
- For a segment race, a segment that your friend does not have goes with its shape. Your friend keeps it only if they accept.
- Only one of your suggestions can wait on a challenge. A new one replaces it. **Withdraw** removes it. It is also removed if you leave the challenge, or if the challenge is deleted.
- After a challenge ended, your friend can still change it. Thus they can also answer a suggestion.
- You cannot change the trail of a trail challenge.
- The Headwind of the friend who started the challenge must have this version. If it is older, Headwind tells you. If it is offline, it gets your suggestion when it next syncs with you.

#### Friends can invite others
**Friends can invite others** is a checkbox on the forms that start and edit a challenge of any type. It lets the persons in your challenge invite their friends. It is off until you select it.

- They select the persons in **Invite friends** on the challenge. You see who invited each person. The invitation shows who sent it and who started the challenge.
- If the person is linked with you, they are in the challenge immediately after they accept.
- If the person is not linked with you, Headwind tells them that they also link with you when they accept. Their request comes to you through the friend who invited them. After you select **Link**, they are in the challenge. You then share activities and segments, as with any friend.
- If you refuse, they cannot join with that invitation. Until you answer, their card tells them that they wait for you, and they can select **Withdraw**.
- An invitation that no person accepted is removed if the friend who sent it cancels it, leaves the challenge, or is no longer your friend or theirs. After a person accepts, you can still answer.
- If you set the switch to off, this stops only new invitations. Persons in the challenge stay. Persons with an invitation can still accept.
- No person can invite or accept after the challenge ended. A challenge can have a maximum of 50 persons, which includes the invited persons.
- You can invite a friend after they have a code from you that shares activities, and after your two Headwinds synced.
- All three Headwinds must have this version.

Thus a person in a friend's challenge who is not linked with you is not on your board. The card shows their name below **Also in it**. **Ask to link** sends them a request through the friend who started the challenge. If they accept, your two Headwinds link as with any friend, and share activities and segments. You can change this on the Friends page. After the next sync, you are on the boards of each other.

#### Segment race
A **segment race** finds the fastest person on the segments that you select, between the dates that you select.

- You can use your segments or the segments of a friend, from 1 to 50.
- The race can be for bikes, e-bikes, all rides together (with a mark on the e-bike times), or on foot. It can also be for any other type of segment that you have (swims, paddles, wind, snow, skates).

You can start a race in these ways:

- Select **Start a segment race** on the Challenges page.
- Select **Race this segment** on the page of a segment.
- To race the climbs of a club loop, select them in the segment table of an activity. Then select **Race these**. Their sequence is the sequence in which you did them.
- Select **Add to a race** on the pages of different segments. Your browser keeps the race. It shows on those pages and on the Challenges page until you start it or remove it.

Then do these steps:

1. Select the persons who race.
2. Select the segments from a list. You can search the list and sort it. The available sequences are:
   - The segments that all persons in the race did, first.
   - The segments with the most efforts.
   - The most recent segments.
   - The nearest segments to the centre of the map, to coordinates, to a segment or a saved route, or to a place that you type.
3. Use the map adjacent to the list. Click the map to add a segment. Zoom in to make the list shorter.
4. Put the selected segments into the race sequence. Drag them, or move them up and down.
5. Select the dates.

Headwind finds a place name with Nominatim from OpenStreetMap, which gets the text that you type. To use your own Nominatim, or none, go to **Settings → Maps and climbs → Place search**.

The page of the race shows its segments on a map. Click a segment, or its number, to open its page. If more than one segment is there, select one from the list.

The best time of each athlete on each segment counts. The places give 10, 8, 6, 5, 4, 3, 2 and 1 points. If two times on a segment are equal, the earlier one is ahead.

If the points of two athletes are equal, these rules decide, in this sequence:

1. The athlete with more segments won is ahead.
2. The athlete with more segments done is ahead.
3. The athlete with the lower total time is ahead.

The card and the page of the race tell you which rule decided, with the two figures. If all of these are equal, the athletes are tied.

The page of the race has a map of the segments, the overall table and a board for each segment. It marks the times that are new after your last visit.

The segments go to friends with the race. Thus a friend who does not have a segment can still race on it. You cannot select a private segment, or a segment that starts or ends in your privacy zones. If you set up [ntfy](INTEGRATIONS.md#notifications), you get a notification when a person takes the first place on a segment.

#### Trail challenge
A **trail challenge** is the full length of a long route, which you do in parts over months. Examples are the Coast to Coast, a national trail or a cycle route. You can do it alone or invite friends.

To start one:

1. Select **Start a trail challenge** on the Challenges page.
2. Select one of your saved routes that follows a line. To get a route, use the Routes page (GPX file, Strava export or Garmin Connect), or save an activity as a route.
3. Select the sports that count: all sports, or families such as Walks and hikes and Runs. Below **Or particular sports**, you can select single sports, such as only trail runs. The list has only the sports that you did outdoors with GPS.
4. If necessary, set a first day and a last day. Without a first day, the activities that you did before also count. Without a last day, the challenge is open until the trail is done.

**What counts.** Each activity of those sports with GPS counts for the parts of the trail that it follows, in the two directions:

- Two days in a line on one weekend count.
- For a circular walk that goes out on the trail and comes back on a different path, only the part on the trail counts.
- A walk that only crosses the trail counts for nothing.

Headwind divides the trail into pieces of 100 m. A piece is done when one activity follows most of it at less than approximately 50 m. If you do a part two times, it counts one time. If the trail uses the same road two times, one pass along the road does the two parts. An example is a loop that starts and finishes on the same road.

**Diversions.** People do not often walk a long trail exactly as it is drawn. Thus a diversion during an activity still counts when you come back to the trail further on. Examples are a landslip diversion, a path on the other side of a river, bad GPS below trees, and a road through a town. These are the limits:

- The diversion can be for a maximum of 3 km of trail.
- You must stay at less than approximately 300 m from the trail. On a longer part, the limit is half its length, with a maximum of 600 m.
- A shortcut does not count. If you cross the neck of a headland, and the trail around it is much longer, there is still a gap.
- The part between the end of one activity and the start of the next activity does not count.

**The page of the trail** shows:

- A map with the parts that each person did, in a different colour for each person. Click a part to see the activities that followed it, with links to their pages. Point at an activity in the list to see its full track on the map.
- The elevation profile of the trail, with a bar below it for the parts of each person. Select one person in **Show** to also shade their parts on the profile. Point at the profile to see the distance and the height, with a mark on the map.
- The distance that each person did and has left. The person with the largest distance is first. The first person to finish the full trail stays first.
- Your gaps, in sequence from the start, as the next sections to plan.
- The activities that counted, with the oldest first, and the new trail that each one added.

**On the page of an activity.** Near the top, there is a link to each trail challenge that the activity counts for ("🧭 Coast to Coast: 12.4 km of the trail"). A card lower on the page lists them. **Leave it out** removes an activity that must not count, such as a dog walk on the trail. **Count it** puts it back. The Headwinds of your friends do the same after their next sync.

**Limits and notifications:**

- A route that goes into one of your privacy zones cannot be a trail, because the route goes to friends with the challenge. You cannot change the trail after the start.
- If you make a privacy zone on the trail later, Headwind does not send the trail to more friends. The page of the challenge tells you this. Friends who are in the challenge already have the trail, and stay in it.
- You get a notification when a friend gets ahead of you on distance, one time for each occurrence. You do not get one for distance that they did before they joined, or if you fall behind because you left out one of your activities.
- You get a notification when you close the last gap.
- When all persons finish, the challenge moves to Finished. It has a note such as "Coast to Coast finished: 14 walks, 11 Mar to 19 Nov 2026".
- When you start or join a challenge, Headwind calculates in the background the parts that you did before. It uses the activities near the trail.

#### Goals and challenges away from the web pages
You get a notification:

- The first time that you reach a goal in each week, month or year.
- When a friend gets ahead of you in a total challenge or a trail challenge, one time for each occurrence.
- When a friend suggests a change to a challenge that you started.
- When a friend invites you to the challenge of a different person.
- When a person whom a friend invited asks to join your challenge.

Home Assistant gets one entity for each goal, and three for each current challenge (your place, your total, the leader). The Today screen of the phone apps has a card for each.

### Gear: bikes, shoes, parts and service
You can add your bikes, shoes and other kit, with photos. Give each type of activity a default: road, mountain bike, gravel, e-bike, indoor, commutes, runs. Then each new activity goes to the correct gear.

The calendar assigns older activities by date or date range. Each bike records the mileage of its replaceable parts, with a service log and alerts. For the full guide, refer to [docs/GEAR.md](GEAR.md).

<img src="screenshots/gear-overview.jpg" alt="Gear: your bikes, with what needs attention" width="900">

<details>
<summary>More: the parts and service log of a bike, the calendar screen and the bike picker of a ride</summary>

<img src="screenshots/gear-bike.jpg" alt="A bike: odometer, stats, parts with wear bars and the service log" width="900">

<img src="screenshots/gear-bike-assign.jpg" alt="Assign a date range of rides to a bike from the bike's own page" width="900">

<img src="screenshots/gear-assign.jpg" alt="Assign rides to bikes by picking days or a date range on a calendar, with a preview of what will change" width="900">

<img src="screenshots/gear-ride-bike.jpg" alt="The bike picker at the top of a ride" width="900">

</details>

<details>
<summary>More: the segments list</summary>

<img src="screenshots/segments.jpg" alt="Segments list" width="900">

</details>

## Activities and import

### Sports
Headwind has each sport in a family:

- **Rides:** road, gravel, mountain bike, e-bike, e-mountain bike, indoor.
- **Runs:** road, trail, indoor.
- **Walks and hikes.**
- **Swims:** pool, open water.
- **Water sports:** surf, kitesurf, wing foil, windsurf, sail, stand-up paddle, kayak, canoe, row, indoor row.
- **Snow sports:** alpine, backcountry and Nordic ski, snowboard, snowshoe.
- **Gym sessions:** strength, HIIT, yoga, Pilates, elliptical, stair stepper.
- **Racket sports:** tennis, padel, pickleball, squash, badminton, racquetball, table tennis.
- **Others:** climbing, golf, skating, and any sport that Headwind does not know, with its own name.

Each sport menu, the sport filter and each picker show the families with their sports below them. The names that Strava, Garmin, Apple and files use for a sport all go to the same sport, with the detail that the source gives. For example, "Alpine Ski", `resort_skiing` from Garmin and `alpine_skiing` from a FIT file are all an alpine ski.

Racket sports have only a time, as gym sessions do, because a GPS distance on a court has no meaning. Headwind adds distances only for sports of the same type, thus a run never changes your ride stats.

A ride on a bike that you set up as an e-bike is an e-bike ride, whatever the file or Garmin called it. A default bike that Headwind assigned automatically does not count for this. If you move the ride to a different bike, it goes back to its initial sport.

### Garmin Connect sync
Headwind gets activities of all types *and* daily recovery data. You connect in the browser, without a command line, and MFA works. Each sync also examines the last day again. Thus it does not miss a second activity on the same day, and it tries failed downloads again. If an activity is deleted or changed in Garmin later, Headwind flags it for you to examine (refer to [Garmin Connect](INTEGRATIONS.md#garmin-connect)).

### File import
You can import `.fit`, `.gpx` and `.tcx` files (also gzipped), or a **Strava data-export zip**. A progress bar shows the status.

- **Import**, at the top of the Activities page, takes the files.
- **To review**, adjacent to it, has all that an import or the Garmin check found and that you must decide.

**The sport of a file.** A file keeps its own sport. Strava writes "Biking" into each TCX file, also for a run. If a file says "Biking" or has no sport, and its pace is that of a runner or a walker, Headwind asks if it was a run or a walk. It asks on the activity, on the dashboard and in **To review**. Nothing changes until you answer.

**E-bike rides saved as rides.** Many files say only "cycling", also for an e-bike. If a ride has the power at the pedals, Headwind compares it with the power that the speed and the climb need. If your power is much too low, a motor possibly helped. Headwind then asks if it was an e-bike ride, or an e-mountain bike ride if it was saved as a mountain bike ride.

- Headwind looks at each new outdoor ride. After an update, it also looks at the rides that you already have, in the background.
- To answer many at the same time, open **Check them** on the dashboard. Select the rides, and use **Use the sport suggested** in the selection bar.
- Headwind uses your weight from the weight log. Without one, it uses 70 kg.
- A ride without measured power gives no question, because the speed alone does not show a motor. Some e-bike rides also give no question, for example if the motor helped only a little.

Headwind has its own names for some of the sports of Strava ("Virtual Ride", "E-Bike Ride", "Alpine Ski", "Stand Up Paddling", "Kayaking", "Surfing", ...), and saves them with its own names. Thus an indoor ride from Strava and one from Garmin are the same sport in each list and filter. Weight Training and Crossfit from Strava count as Strength. High Intensity Interval Training counts as HIIT.

These sessions in a FIT file keep their sport:

- strength, yoga, Pilates and HIIT
- sessions on a bike, treadmill, rowing machine, elliptical or stair stepper in a gym (an indoor ride, an indoor run, an indoor row, ...)
- trail runs, pool swims and open-water swims
- racket sports.

**From a Strava export**, Headwind also takes:

- The distance and the moving time from Strava. For the few recordings where Strava counted each stop, it uses the moving time of the track. **Undo** is in the Changes card of the activity.
- Your bikes and shoes, photos, commutes and segments.
- Your videos, if you select **Videos**. Headwind keeps them as Strava made them, with a maximum of 30 seconds each. They use much space: in one export, 84 videos used 530 MB.
- The routes that you made on Strava, if you select **Routes**. They go to the **Routes** page with their heights. If you import again, Headwind adds no copies.

Headwind keeps the export, thus you can **Import again** later without a new upload. Some updates have corrections that change the activities that are already here only after a new import. The Import page then tells you what they are, and asks you to import the export again. If Headwind did not keep the export, it asks you to upload it.

**The figures of a GPX file** come from its track:

- The distance is along the ground, and does not include the gap of a pause. The altitude has no effect on it.
- The moving time includes each part of the track at 0.3 m/s (approximately 1 km/h) or faster. The iPhone, Watch and Android apps use the same limit for a recording.
- The climb of a recording from the apps does not include small changes of altitude, because these are usually GPS noise.

**A FIT file without a climb.** Some devices do not write the climb, or write 0. If the track climbs 10 m or more, Headwind calculates the climb from the track. For an activity from a Strava export, it uses the climb from Strava. This does not apply on the water, without GPS, or for downhill skiing and snowboarding. **Undo** is in the Changes card of the activity.

**The moving time is never more than the elapsed time.** The timer of some devices is longer than the activity. Headwind then uses the elapsed time as the moving time.

**A GPS track that starts late.** Some devices find GPS some minutes after the start. If Headwind takes the moving time from the track, it adds the time before the track, if you moved in that time.

**Figures that a file has wrong.** Headwind corrects these figures. The **Changes** card shows new calories, distances and moving times, with **Undo**.

- Calories that are only the work at the pedals, from some e-bikes. Headwind calculates 1 kcal for each kilojoule of work.
- A distance of 0 with a GPS track. Headwind measures the distance along the track.
- An average speed that does not agree with the distance and the moving time.
- A false altitude above 9,000 m, which some devices write while they have no altitude.

**Incorrect GPS times.** An older Headwind saved some activities with GPS data and times that do not agree. Segments do not use these activities, and **To review** lists them. The daily Garmin check reads the Garmin activities again, for one group of dates at a time. To correct them all immediately, select **Full re-sync** on **To review**. A friend's activities are corrected on their Headwind. For all others, you must import their files again. The same applies to activities with a heart rate, cadence or altitude that does not agree with the times, but segments do use those. If Garmin can correct activities, a notice on each page tells you how many. The notice goes away when they are correct. If the file from Garmin has the same fault, Headwind does not ask again.

### Duplicates
Headwind keeps the same activity from Garmin, Strava, a file and the phone only one time, whatever way it arrived. Examples are:

- The indoor ride from a watch and its copy from Zwift.
- A partial recording of a ride from a phone.
- A recording that has no data, adjacent to a real one.
- A copy with a start that is wrong by hours because of a time zone error.
- A copy with the same GPS track, and a start that is wrong by some minutes.
- Two recordings of one ski day with very different distances, because only one device counted the lifts.

Headwind keeps the better recording. If the distance or the time of that recording cannot be correct, and that of the other recording can, it keeps the other one.

- The activity tells you that it was recorded two times. **Hide** moves that card into the **⋯** menu on all activities.
- If you import an activity that you already have, Headwind offers to repair it from the file.
- If you delete an activity, the recordings that Headwind put aside for it move to a different recording of the same session, if there is one.
- If there is none, and the activity was deleted in Garmin, its other recording comes back as an activity. If you delete the activity, the other recordings go into **Recently deleted** with it. They come back if you restore it.
- **Different gear.** An example is a Garmin ride on your default bike, with a Strava copy that names the bike that you used. The activity, the dashboard and **Gear → Gear to check** tell you, thus you can select the correct bike.
- **Different sports.** An example is a Garmin ride that is saved as a usual ride, with a Strava copy that is an e-bike ride. The activity, the dashboard and **To review** tell you. Take the sport of the other recording, or keep the current sport. You can do this for one activity, or for all activities with the same difference.
- **Use that recording instead** on the page of the activity changes to the recording that was put aside. To change many activities, for example rides with incorrect power, use **Select** on the Activities page, and then **Use the other recording**. Headwind puts the current recordings aside, so you can change back in the same way.
- The activity has a link to the recording that was put aside. You can see that recording alone, or the two recordings adjacent to each other with their numbers, their tracks on one map, and their charts on the same clock. When you point at a chart, all the charts show the values of the two recordings at that minute, and the map marks the location of each recording. When you point at a track, the charts do the same.

### Start times where each activity happened
The time zone comes from the location of the start, thus a run in a different country shows local time. If that is not your home zone, the page shows the name of the zone adjacent to the start (10:00 CEST). Each activity keeps its zone, and the phone app gets it too. To set your home time zone, go to **Settings → Display**.

### Activities page
This page has all activities of all years in one table, with 25, 50, 100 or 250 on a page, or all together.

- **Columns.** The columns are name, date, distance, time, speed or pace, and climb. You can hide each of them in **Columns**, and add the average heart rate and power. Drag them there into the sequence that you want.
- **Sort.** Click a heading to sort the full list by it. Click it again for the opposite sequence.
- **Search.**
- **Sport filter.** There is a chip for each family. Its checkbox selects or clears all of its sports. Its ▾ lists the sports in the family, and your changes apply when the menu closes. **Only runs**, **Only water sports** and equivalent items show only that family.
- **Select** bar. You can change many activities at the same time: delete, change the type, set the gear, mark as commutes or uplift days, rename, use the other recording, or download as GPX or TCX files. A slow change to more than 10 activities runs in the background. Its progress shows at the top of each page. [See a picture](screenshots/activities-select.jpg).
- **More filters** selects activities by these conditions:
  - With or without measured power, heart rate, cadence or a GPS track. Measured power comes from a device, such as a power meter, a smart trainer or a watch. An average power that Strava estimates does not count.
  - Indoors or outdoors, or by Zwift world.
  - By source (Garmin, Strava, a file, the phone app, typed in).
  - Uplift days, counted or without an answer.
  - Done with a friend (any friend, one friend, or no friend).
- You can sort the filtered list by date, distance, moving time, climbing or speed, one page at a time.
- All filters are in the address of the page. Thus you can bookmark a filtered list, or make a link to it. The profile of an athlete has a link to their list.
- **+ Add an activity by hand**, at the top, adds a ride, walk, run or hike that you did not record. If a recording of it arrives later, Headwind keeps the recording and puts the typed activity aside.
- The **Activities** link at the top of an activity goes back to the list as you left it, with its search and filters. This works also after you use Prev and Next.

### Favourite sports
Select your favourite sports in **Settings → Features and sports**. Each one gets its own item below Activities in the sidebar. A favourite can be a family, such as Rides (all types of ride), Runs or Water sports. It can also be one sport, such as Trail run. If you record a new type of ride later, it goes into Rides automatically. The iPhone app also has the favourites, as one-tap buttons at the top of its **Activities** tab.

### Recently deleted
Headwind keeps a deleted activity of any sport, with all its data, for 30 days. The list is in **Recently deleted** at the top of the Activities page. Thus you can make sure that you wanted to delete each one.

- **Groups.** The list puts the activities into groups by the time and the method: on the page of the activity, from an activity list, with **Delete all blips**, in the phone app, or here after Garmin deleted it.
- **Data.** Each activity shows its start time, name and sport. It also shows the distance, time, climb, heart rate, power, calories, steps, start location, GPS track, photos and notes that it had. You see why it was flagged and where it came from, with a link to it on Strava or Garmin Connect. An activity without recorded data tells you so.
- **Restore** puts the activity back as it was: notes, photos, gear, commute and the analysis from the AI. Headwind calculates its segment times and best times again. If you deleted its bike or shoes, it gets your default. If a different recording of the same session arrived, Headwind keeps the better one and puts the other aside.
- **Delete now** deletes the activity immediately.
- **Restore all** and **Delete all now** apply to a full group. **Restore all** runs in the background and shows its progress.
- After 30 days, Headwind deletes the photo files and keeps only the id of the activity.
- A Garmin sync or a new import of a Strava export does not bring back a deleted activity. An upload of its file does.
- Backups include the deleted activities, with their photos.

### Commutes
You can mark any activity as a commute.

### Photos and videos
You can add photos and videos to any activity. On its page, select **Add photos or videos**. You can give a photo a caption and drag the photos into a sequence. The first photo is the cover.

**The Gallery page.** **Gallery** in the sidebar shows all your photos and videos together. The newest activity is first, in groups by month, and more load when you scroll. Each one has the name and the date of its activity, with a link to it. Click a photo or a video to see it large. The filters are the sport, the year, and photos or videos only. The photos of your friends are not on this page. In the iPhone and Android apps, **Gallery** is at the top of the **Activities** list.

<img src="screenshots/m-gallery.jpg" alt="The Gallery on a phone" width="300">

**On the map.** Headwind puts a photo on the map of the activity automatically, as a pin with its thumbnail. The pin opens the photo. Headwind finds the location in this sequence:

1. The location in the photo, if it is less than 1 km from the track.
2. The point where you were when you took the photo, if that was during the activity (or a maximum of 5 minutes before or after).

Photos from a Strava export have no location and no time, because Strava does not keep them. To put such a photo on the map, select **📍** on its tile. Then click the map. You can also move a photo or remove it from the map in this way. To hide the pins, use **Photos** in the layer picker of the map.

The saved picture does not contain the location or the details of the camera. Headwind does not keep a location that is away from the track.

**Videos** are with the photos, have a ▶ on their tile, and play in the same viewer. You can give them captions, change their sequence, put them on the map and delete them, as with a photo. They come from two sources:

- **Your own videos,** which you add on the page of the activity, on the web or in the iPhone and Android apps. On the web, they can be MP4 or MOV files, with a maximum of 200 MB each and 512 MB at one time. Headwind puts them on the map by their location or time, as with a photo.
- **A Strava export,** if you select **Videos** for the import. These have no location and no time.

On the web, Headwind keeps the picture and the sound of a video as they are, and does not make the file smaller. It removes the location, and also the GPS track that an action camera records in the file.

Headwind makes a thumbnail of each video from a frame of it, for its tile and its pin on the map. After the update, it does this one time for the videos that you already have. If Headwind cannot read a video, the browser or the app shows a frame of the video itself, and the pin is a ▶.

**In the iPhone and Android apps,** select **Add photos or videos** on the page of the activity. You can also add videos to a recording before it is on the server.

- The app makes a large video smaller before the upload: a maximum of 1080p and approximately 90 MB. It also changes HEVC to H.264, which all browsers can play. The video on your phone does not change.
- The maximum is 10 minutes for a video that the app must make smaller. A long video has a lower quality.
- The upload continues in the background when you close the page or use a different app. If there is no connection, the app tries again later.
- This needs a server with API 33 or later. With an older server, you can only add photos.

**The apps can suggest photos.** In the Settings of the app, set **Suggest photos from activities** to on. The app then asks for access to the photos on your phone. This is off until you select it. It works for all sports, also indoors.

- The page of an activity shows the photos and videos on your phone from the time of the activity, and from 5 minutes before and after it.
- Select the ones that you want, and tap **Add**. The others stay on your phone. **Dismiss** hides the suggestions of that activity.
- The app does not suggest screenshots, or photos that the activity already has.
- This needs a server with API 34 or later.

Some phones record in HEVC ("High Efficiency"), and not all browsers can play it. If your browser cannot, the viewer tells you, and has a link to download the video. To prevent this on an iPhone, select **Settings → Camera → Formats → Most Compatible** before you record, or add the video in the app.

If you use a Cloudflare Tunnel, Cloudflare can refuse a large video that you add on the web. Refer to [Putting it on the internet safely](REMOTE-ACCESS.md).

### Crop
**⋯ → Crop the start or end** on the page of an activity removes a drive home, or a start that was too early. It has two sliders above the map and the speed of the activity. Headwind calculates the figures, laps, best times and segments again from the part that stays. It keeps the full recording, and **Undo** below **Changes** puts it back. If an activity looks wrong because of the speed at its start or end, it offers the crop. The iPhone and Android apps have the same menu item. There, you drag the two ends on the map or on the chart.

### Export
The **⋯** menu of an activity has these items:

- **Download GPX**, for an activity with a GPS track. The file keeps the sport, thus a run stays a run if you import it into Strava, Garmin Connect or Headwind. It also keeps the heart rate, cadence, power, temperature, description, notes and pauses. Headwind also reads the climb from it.
- **Download TCX**, for any recording, with or without GPS (an indoor ride, a treadmill run, a pool swim). The file also keeps the laps.

Headwind makes these files from the activity as it is now, with its sport, name, notes and crop. They are not the file that the activity came from.

**Download** on the **Select** bar gives a zip file with a maximum of 1,000 activities. It has a GPX file for each activity with GPS, and a TCX file for each activity without. The file `activities.csv` lists them all: date, sport, name, distance, times, climb, gear, notes, and the name of the file. Thus an activity that you typed in, which has no file, is also in it.

**Settings → Backup and export → Export all activities** makes the same zip file for all activities. It runs in the background, as a backup does. Use it for a different app, or to keep, because a backup goes back only into Headwind. Its checkboxes add the original file and the photos of each activity. These are in the folders `originals` and `photos`, have the name of the activity, and are in the CSV file.

### Original files
Headwind keeps the FIT, GPX or TCX file of each activity as it arrived, from an upload, the import folder, a phone app, Garmin or a Strava export. **Download original** in the **⋯** menu of the activity gives you this file. It tells you what changed here after that (the name, sport, start time or length).

An activity from before Headwind kept files can still have its file. Headwind gets it from Garmin while Garmin is connected, or from the Strava export that it kept.

In **Settings → Backup and export → Original files**, you can stop this function, see how much space the files use, and delete them. They use approximately 60 KB for each activity.

### Phone and watch recording
The iPhone, Apple Watch and Android apps record an activity and upload it (refer to [The iPhone and Apple Watch app](#the-iphone-and-apple-watch-app) and [The Android app](#the-android-app)).

### Auto-import folder
Set `HEADWIND_IMPORT_DIR` to a folder. Headwind then imports each `.fit`, `.gpx` or `.tcx` file (also gzipped), or a zip of them, that appears in this folder or in a folder in it. This works as an upload does.

You can use a Dropbox, Syncthing or NAS folder where an app saves its activities. Then they arrive, and you do not have to connect an account to Headwind. Examples:

- **Wahoo**: authorise Dropbox in the Wahoo app, and set its auto-share to on.
- **TrainerRoad**: its Ride Sync sends completed workouts to Dropbox.
- **Zwift**: sync a copy of the folder `Documents/Zwift/Activities` from the computer that runs Zwift. Use a copy, because Headwind moves the files that it reads.

Coros and Hammerhead have no automatic export to a folder that we know of. Export their files by hand.

How the folder works:

- Headwind examines the folder approximately each minute. It reads a file after the file stops changing, thus it waits for a file that is not fully synced.
- After Headwind reads a file, it moves the file to `imported/` in the folder. If the import failed, it moves the file to `failed/`. The file keeps its subfolder.
- Headwind does not import an activity that is already here, as with any import.
- The **Import** page shows the folder, the time of the last check, and the latest files with their results. It has **Check now**.
- Headwind does not read a Strava export zip from the folder. Upload it on the Import page, where its options are.
- In Docker, mount the folder and give its path in the container (refer to [Data and volumes](CONFIGURATION.md#data-and-volumes)).

### Upload endpoint
`POST /import/api/upload-ride` with an `X-Upload-Token` header accepts GPX files from a script, from a Pi that is connected to a bike computer, or from an automation. Set `RIDE_UPLOAD_TOKEN` to use it.

## Activity pages and analytics

### Map and charts
The page has a map, a wind overlay, and charts of speed, elevation, heart rate, power and cadence. A badge shows each other person who did the same activity with you. When you point at a chart, all the charts show their values at that point, and the map marks the location. When you point at the track on the map, the charts do the same.

### Map types
Each map (activities, segments, heatmap) has a picker with these types:

- Esri satellite, satellite + labels, dark, light and topographic.
- OpenTopoMap (contours, paths and tracks).
- CyclOSM (surfaces, grades of MTB trails).
- The mountain bike and cycle routes of Waymarked Trails, on top of any of them.
- With your own free key: OpenCycleMap and Outdoors from Thunderforest, and the Outdoor map of Great Britain from Ordnance Survey. Save the key in **Settings → Maps and climbs**. That page has the steps to get the Ordnance Survey key, and tests each key when you save it.

On an activity, there are different switches for the direction arrows, the wind arrows and the distance markers at each mile or km. There are fewer markers when you zoom out.

If you select a type on one map, all maps use it until you close the browser. After that, each kind of map uses the last type that you selected on it. The heatmap never opens on the Ordnance Survey map, because that map cannot zoom out to show other countries. You can still select it there. If you then go to a place that it cannot show, the heatmap changes back to the grey map. Headwind remembers the switches for each kind of map.

### Pages for each sport
- On foot: pace and splits for each mile or km.
- Nordic skis: speed and splits for each mile or km.
- Swims: pace per 100 m, sets, strokes and SWOLF.
- Ski days: each run, with its vertical descent.
- On the water: no climb.
- All sports: laps from your device.

### Uplift days
On a day at a bike park, with an uplift van, or on skis, a chairlift, gondola or van does some of the climbs. Headwind finds these climbs from their speed, the power that they need, your heart rate, your cadence and the GPS data.

The **To check** card at the top of the activity asks if it was an uplift day. You select the climbs yourself. The **To check** card on the dashboard shows how many activities have no answer, and lists them.

If you answer yes:

- The moving time, distance, climb, speeds, calories and segment times do not include the lifts. The moving time comes from the track, and is never more than the recorded time.
- The day shows as runs. You see the vertical descent, the time on the bike or skis against the time on the lifts, and the time and speed of each run. You also see the best run of each line that you did more than one time.
- Headwind compares runs with each other by their ends, length and shape, as it does with segments. Thus two trails from the same lift stay different.
- A run down one of your segments gets its name. **+ Segment** makes a segment from a run.
- Click the start time of a run or a climb. The map then zooms to it and marks it, and the charts also mark it.

You can select or clear any climb. If you answer that it was not an uplift day, the figures go back to the recorded figures. The **Changes** card of the activity lists the change. Its **Undo** puts the question back. Climbs that you did yourself always count, also short climbs in the middle of a trail.

- To mark many activities together, use the **Select** bar of an activity list.
- **More filters → Uplift** on the Activities page lists the uplift days.
- **More filters → To check → Might be an uplift day** lists the rides and ski days without an answer.
- The phone apps also ask the question, with the climbs to select.

### Same route
This card shows the other times that you did the route of this activity: the same start, finish, roads and direction, and the same type of activity. It ranks them by moving time, compares the activity with the last 20, and shows them on a chart. The AI coach gets the same comparison. On the activity of a friend, the card compares it with the other times of that friend.

### Zwift rides and runs
Headwind finds the Zwift world of a ride or run, and shows the activity on the map of that world, without a satellite map around it. This applies on the page of the activity, in the phone apps, and when you compare recordings.

- **More filters → Zwift world** on the Activities page and the dashboard lists the activities in a world. It has only the worlds where you did an activity.
- The page of the activity shows its Zwift route and the number of laps. Headwind compares the track with the lines of the routes, or uses the name that Zwift gave the activity.
- A ride or run that starts in one of the fictional worlds of Zwift (Watopia, Makuri Islands, France, Crit City) counts as a Zwift activity, whatever its file called it.
- Virtual runs and treadmill runs from Garmin arrive as indoor runs.
- Indoor rides and runs do not count for the segments on the **Segments** page. Zwift has its own segments, which are on the Zwift page.

<img src="screenshots/zwift-ride.jpg" alt="A Zwift ride on the map of Watopia, with its charts" width="900">

**The Zwift page.** **Zwift** in the sidebar shows all the routes of Zwift by world, with your best time and the number of laps. Select rides or runs, one world, or only the routes with a time. Click a route to see its map and all your times. Click the best time or the last date to open that activity.

<img src="screenshots/zwift.jpg" alt="The Zwift page: the routes with a time, by world" width="900">

- **Segments** at the top shows the climbs, sprints and timed laps of Zwift in the same way. The page of an activity shows the ones that you did. Friends do not see your times on them. [See a picture](screenshots/zwift-segments.jpg).
- The page of a route also shows its segments, the XP that Zwift gives for it, and links to Zwift Insider and Strava.
- A time is for a full lap, from the start line to the finish line. It includes stops, but not the lead-in. One activity can have more than one lap, and laps of more than one route.
- Headwind looks at new activities when you open the page. If there are many, it looks at them in the background.
- Some routes and segments have no line in the data. These have no map and no times.
- The routes come from [zwift-data](https://github.com/andipaetzold/zwift-data). Each week, your server gets new routes from the Headwind repository on GitHub, without an update of Headwind. **Settings → Status and logs → Zwift routes** has **Check now**.
- The page is in the sidebar only when you have an activity in a Zwift world. It shows itself after your first one.
- To always show the page, or to remove it, set **Zwift** in **Settings → Features and sports**. Headwind then keeps your selection. Without the page, the activities still show their route and map.

### Weather
Each activity has the weather at its start, from Open-Meteo (free, without a key). Headwind also gets the weather for older activities: each sync does a small number of them. **Fetch now** in **Weather for older activities** on **Settings → Status and logs** does all the others together. Open-Meteo gets the start point rounded to approximately 1 km, and not the exact point.

The wind is in mph or km/h, the same as your speeds. The temperature is in °C or °F, which you set in **Settings → Display**. Zwift rides and runs get no weather, because you were not at the location of the Zwift world.

### Named storms
On some days, the Met Office gives a name to a storm. An activity on such a day counts as **Storm** if the weather at your location had gusts of 50 km/h or more. Analytics lists the calmer activities on storm days, and violent wind on days without a named storm. You can then confirm them. The list of storms starts in 2015. Each week, Headwind examines the page of the Met Office for new storms and corrected days. **Settings → Status and logs** has **Check now**.

### Analytics charts
- The trend of speed or pace, with a rolling average.
- A calendar heatmap of all days. Click a day for its activities.
- Monthly distance, year-on-year, distribution, and day of the week.
- Weather scatter charts.

Analytics uses metric or imperial units, and has a sport filter.

### Best times
- **Rides:** the fastest 5/10/20/30/50/75/100 miles. With metric units, the distances are 5/10/20/40/50/100/160 km.
- **On foot:** from 1 km to the marathon.
- **In the water:** from 100 m to 3.8 km.

There are year and month filters. There are also **records by sport** (longest, longest time, most climbing, fastest). Indoor rides and runs (Zwift, a turbo trainer, a treadmill) have their own tables of best times. They never count for your outdoor best times.

### Trophy case
There are badges for:

- Rides (counts, distance, elevation, epic rides, speed, climbing, weather, segments).
- Runs, walks and hikes.
- Swims.
- Other sports, and all sports together.

Each badge has a link to the activity that got it. Indoor rides and runs count for the badges for activities or time. They do not count for distance, climbing, speed, weather or segments. With metric units, the limits are round figures (40 km in one ride, 150 m of climbing), and Headwind counts with those limits.

### Training in detail
**Training load.** Each activity has a load. One hour at your threshold is 100. Headwind uses the best data that the activity has:

1. Power, for a ride with a power meter.
2. Heart rate.
3. Pace, for a run.
4. The time and your usual load for the sport.

**Fitness, fatigue and form.** Fitness is your average load for each day in approximately the last six weeks. Fatigue is the same for the last week. Form is your fitness less your fatigue at the start of the day.

**Thresholds.** Headwind estimates your FTP, threshold heart rate, maximum heart rate and threshold run pace from your best efforts. If you know a better figure, set it on **Fitness and zones**, with the date from which it applies. Activities before that date keep the earlier figure.

**Power curve.** It shows your best average power for each time from 5 seconds to 2 hours, in the last 90 days and in all your rides. Below it, **The figures** has the same numbers in a table. Click a figure of the last 90 days, or the date of a best ride, to open that ride. E-bike rides do not count.

<img src="screenshots/training-fitness.jpg" alt="Fitness and zones: fitness, fatigue and form over time, and the power curve" width="900">

**Workouts.** A workout has steps: warm-up, work, recovery and cool-down, and repeats of these. Each step has a time, a distance or repetitions. A target is a percentage of your threshold or an effort from 1 to 10. Thus a workout stays correct when your FTP changes.

<img src="screenshots/training-workout.jpg" alt="A planned ride: a warm-up, four repeats with a power target, and a cool-down" width="900">

**The calendar.** Drag a workout to move it. On a phone, open the workout and select **Edit**. Headwind compares a workout with an activity of the same type of sport on the same day. If you did 80% of the time or distance, the workout is done. Less is partly done. **Skip** tells Headwind that you will not do it.

#### The Workout builder

The Workout builder makes strength, calisthenics and flexibility workouts from your answers, with fixed rules. It does not need an AI, but an AI can select the exercises if you want. Open **Training → Workout builder** and give these:

- your goals: strength, muscle, flexibility, fitness, or support for your other sports. You can select more than one.
- the type of exercises, and your equipment. Without equipment, the workouts use the floor, a wall, a stair and a chair.
- your experience, your days, and the minutes for each workout
- the parts of your body to protect. Headwind then leaves out the exercises that load them most. This is not medical advice.

<img src="screenshots/workout-builder.jpg" alt="The questions of the Workout builder: goals, type of exercises, equipment, experience, days and minutes" width="900">

**Show the workouts** shows the first 7 days and saves nothing. **Add to the calendar** starts your routine, and Headwind keeps the next four weeks on the calendar. **Add only the first workout** adds one workout and no routine.

<img src="screenshots/workout-builder-week.jpg" alt="The first 7 days, before you save them" width="900">

The Workout builder page then shows your routine, how many of its workouts you did, and the next 7 days.

<img src="screenshots/workout-builder-routine.jpg" alt="Your routine: its goals, the workouts that you did, and the next 7 days" width="900">

- **The week.** If you train on days after each other, each day has different muscles. If you train on five days or more, there are also days for mobility or a circuit. If you train on a maximum of three separate days, each workout is for the full body.
- **The progress.** In the first three weeks, the repetitions and times increase. The fourth week has fewer sets. After four weeks of workouts that you did, the exercises become more difficult. For example, an incline press-up becomes a press-up, and later a decline press-up.
- **How was it?** Open a workout after you did it, and select **Too easy**, **Good** or **Too hard**. The next workouts for the same muscles then change. If there is no recording of the workout, your answer also adds an activity with the planned time.
- **Weights.** Headwind does not know your weights. It gives an effort from 1 to 10. Select a weight with which you could do some more repetitions.
- **How to do the exercises** on the page of a workout has a moving picture and a description of each exercise. Tap a picture to stop it, and tap it again to start it. A picture without movement is a position to hold. If your device asks for less motion, the pictures start still.
- **Replace** on the page of a workout takes an exercise out of your routine. The Workout builder page lists these exercises, and you can permit them again.
- **With a training plan.** You can have a routine and a plan at the same time. Headwind tries to put no leg exercises on the day before a hard run, ride, or other hard or long workout.
- **Your own changes stay.** Headwind does not change a workout that you edited, moved, skipped or did. A workout that you delete does not come back, unless you change the answers of your routine.

**Let the AI select the exercises.** This is optional, and needs an AI provider in **Settings → AI**. The fixed rules stay available.

<img src="screenshots/workout-builder-ai.jpg" alt="The draft of the AI: a summary, a field for changes, and the first 7 days" width="900">

- **For a new routine,** answer the questions and open **Let the AI select the exercises**. Write what you want, for example "I want to do my first pull-up". Then select **Ask the AI**.
- **For the routine that you have,** write the change below **Change the workouts with the AI**. The AI then changes your week and keeps the rest.
- **You see the workouts first.** They are a draft until you select **Add to the calendar** or **Use these workouts**. You can ask for more changes, or discard them.
- **Only exercises that Headwind knows.** Headwind refuses an exercise that needs equipment that you do not have, or that loads a part of your body that you protect. If the answer is not correct, Headwind asks the AI again one time.
- **Headwind does the rest.** It makes the workouts agree with your time, and changes them from week to week, as for the fixed rules. **How was it?** and **Replace** also work. Thus the AI is necessary only one time, and not each week.
- **Use the fixed rules again** on the Workout builder page removes the exercises of the AI. If you change your answers and save them, the fixed rules also select the exercises again.

[What the AI provider gets](PRIVACY-AND-SECURITY.md#what-the-ai-provider-gets) lists the data that Headwind sends.

The workouts are also in the **Training** tab of the iPhone and Android apps, where you can [follow them with timers](#follow-a-workout). To change the routine, use the web page.

#### Follow a workout

Start a workout in the **Training** tab of the phone, or select it below **Workout** on the Apple Watch. For a timed sport, such as strength, HIIT, yoga or an indoor ride, the steps then fill the screen:

- the time of the workout, and how much is left. "About" shows that some steps have no fixed time.
- the current exercise with a countdown, the number of the set, and the target
- the next exercise, and what comes after a rest
- how to do the exercise. In a rest, this is the next exercise.

A set with repetitions has no fixed time, so it shows the usual time and waits until you select **Done**. If **Timer for repetitions** is on, the next step starts after that time. You select this before you start, on the phone and on the Watch separately.

A sound on the phone, or a tap on the Watch, tells you the last three seconds of a step, the next step, and when to change sides. The button with the arrow starts the step again, or goes back if the step started just now. **Pause** stops all the timers. The screen of the phone stays on during these workouts.

#### Plans from the AI

This needs an AI provider in **Settings → AI**. Select **Make a plan** on the dashboard or on the Training page. The **Today** screen of the iPhone and Android apps also has this button, which opens the web page.

<img src="screenshots/training-plan-new.jpg" alt="Make a plan: your goal in your own words, the hours, days and sports, and the event" width="900">

- Write your goals in your own words. Select the sports, the days, the hours each week and the number of weeks.
- Headwind sends these, and a summary of your training, to your AI provider. The summary has your hours and load of the last six weeks, your thresholds, your best run times and your body weight. If you have a routine from the Workout builder, it also has its days and minutes.
- The AI writes the first four weeks in detail, and an outline of the other weeks. **Write the next weeks** continues the plan, and uses the results of your last workouts.
- While the AI writes, the page shows a moving bar and the time since the start. You can leave the page. The top of each page then shows when the plan is ready, or if it failed.
- The plan is a draft until you select **Use this plan**. You can ask for changes in words. You can have one active plan.
- If you select **Strength** as a sport, the AI uses the exercises that Headwind knows. If you have a routine from the Workout builder, the AI gets only the exercises that agree with its equipment and the parts of your body that you protect.
- Headwind examines each plan. If a plan is not correct, Headwind asks the AI again one time. It never saves a defective plan.

<img src="screenshots/training-plan-weeks.jpg" alt="A plan, week by week, with the workouts that are done and those that are planned" width="900">

#### A plan for an event

The event can be of any sport. Below **Is it for an event?**, give one or more of these:

- the date
- the route, as a GPX file or as a route that you saved. Headwind saves the file on the Routes page.
- the address of the website of the event.

The page **Your event** then shows what Headwind found. Nothing went to the AI yet.

<img src="screenshots/training-event.jpg" alt="Your event: its date, sport, distance and climb, and the largest climbs of the route" width="900">

- **From the route,** Headwind calculates the distance, the climb, the descent, and the place, length and grade of the largest climbs. If the file has a description or the surfaces, Headwind puts them in **Terrain and surface**. Correct what is wrong, and add what you know.
- **From the website,** your server reads the text of one page. It cannot read a PDF file, or a page that only a script fills. You can then paste the text. For your security, it opens only public websites, and nothing in your home network.
- **Headwind asks you what the AI can get.** The line of the route and the text of the website go to the AI only if you select them. Headwind asks this for each new plan. See [What the AI provider gets](PRIVACY-AND-SECURITY.md#what-the-ai-provider-gets).
- **The AI prepares you for the climbs, the descents and the surface.** The page of the plan shows what the AI found about the terrain and the surface. This can be an estimate, so make sure that it is correct.
- The plan continues until the event, and the event can be on a day on which you do not usually train. Its distance and climb also give your predicted time.

#### Progress towards your goals

The Training page, the page of the plan and the **Training** card of the dashboard show how near you are to each goal of your active plan. The iPhone and Android apps show it in the **Training** tab.

<img src="screenshots/training-plan.jpg" alt="The page of a plan: the progress, the predicted time, the FTP target, and the climbs of the event" width="900">

- **A predicted time for an event.** The event needs one sport and a distance. The prediction is for your fitness of today, and not for the day of the event.
  - For a run or a swim, Headwind uses your best times of the last 90 days and the formula of Riegel. For the part of a run after the half marathon, it adds more time, because the formula is too optimistic there.
  - For a trail run, a run with much climb, a ride and the other sports, Headwind uses your usual pace for the distance and climb. This time has no stops in it. In a race, you are possibly faster.
  - An event with more than one sport, such as a triathlon, gets no prediction.
- **Your FTP or threshold run pace against its target.** The bar shows how much of the way from the start of the plan is done.
- The AI gets the distance and the targets from your words. To add or correct them, open the plan and select **Distance and target time** or **Targets**.
- The card on the dashboard also has your next workouts. Without an active plan, it has the buttons **Make a plan** and **Workout builder**. If you do not want the card, set **Training** to off in **Settings → Features and sports**.

#### Suggestions and changes to the plan

**Suggestions.** Headwind can suggest a change at the top of the calendar. It does this for a difficult workout of today, if your readiness is low, your fatigue is high, or you did hard training yesterday or today that was not in the plan. It also does this for an important workout that you missed. A strength workout keeps its exercises, with approximately half of the sets. Each suggestion shows its reason. If you adapt well to your plan, Headwind suggests more load. Nothing changes until you accept it, and the page of the workout has **Undo the change**. These suggestions use fixed rules, and send nothing to an AI.

- **More load** makes the steady parts of your workouts of the next 7 days approximately 10% longer. Repeats, hard workouts and strength exercises do not change.
- You get this suggestion a maximum of one time in two weeks. You must do a minimum of 90% of the workouts of the last two weeks, and not be tired.
- You do not get it if an event is less than two weeks away, or if the plan has an easy week next. The workouts stay below the hours that you set for the plan.

**Training in other sports.** Your plan takes all your sports into account. For example, you have a plan for running, and you do a hard mountain bike ride. If you have a hard run on the next day, Headwind suggests that you move it or make it easier. Training is hard in one of these conditions:

- Its load is 40 or more, and its intensity is approximately 85% of your threshold or more. Headwind must know your power, your heart rate or the pace of a run for this.
- The load of the day is 100 or more, and also 2.5 times your usual day or more.

A planned workout that you do as planned does not cause this suggestion. The plan also shows your other training of this week, with its load. The iPhone and Android apps show it above the workouts of the week.

**After a break.** If you do no training for a week or more, for example because you are ill, Headwind suggests that the AI writes the remaining workouts again. It looks only at the sports of your plan. The new workouts start easy, and the name and the goals of the plan stay. **Go back to the workouts from before** on the page of the plan puts the old workouts back.

**Automatic changes.** Headwind can make these changes without a question. The two settings are below the calendar on the **Training** page, and are off at first:

- **Change workouts** makes the changes from the fixed rules. If the workouts of today change, or your plan gets more load, you get a [notification](#notifications).
- **Write the plan again after a break** starts the AI after your first activity after the break. It sends the same data as a new plan, and your AI provider can charge you for it. Headwind tries this one time for each break.

Headwind makes no automatic changes before 05:00. If you undo an automatic change, Headwind does not change that workout again. If an activity arrives late, a workout that Headwind moved goes back to its day.

**On the page of an activity.** The Training card shows the load, normalised power, intensity and the time in each zone. If the activity was a planned workout, the card shows how much of each step was in its target. If there are three or more similar efforts and no laps of your own, Headwind lists them as intervals.

### Goals
A goal is for distance, climbing, time or number of activities, for each week, month or year. Goals show on the Goals page and on the dashboard.

- **Sports.** Each goal counts the sports that you select: all sports, families such as Rides, Runs or Swims, or single sports such as Trail run. You can select as many as you want. A distance goal needs sports with distances that Headwind can add (rides, or runs and walks).
- **Edit.** To change what a goal counts, its period, its target or its sports, click **Edit** on the Goals page. Headwind then compares the earlier periods with the new target.
- **Home Assistant.** The weekly activity sensor of Home Assistant also counts your weekly goal for the number of activities.
- **Pace.** With calendar weeks and months, Headwind compares a goal with an even pace. With the past 7 and 28 days, a goal shows what you did in those days (refer to **This week and this month** below). These days move on each day, thus a goal that you reached shows **Currently met**, and not **Done**.
- **Notification.** When you reach a goal, you get a notification one time for each week, month or year. With the past 7 or 28 days, you get it when the goal changes from not reached to reached.
- Each goal is an entity in Home Assistant, and a bar on the Today screen of the phone apps.

### This week and this month
In **Settings → Display**, select how Headwind counts them:

- **Past 7 and 28 days:** today and the 6 or 27 days before it. Thus a Monday or the 1st never sets your figures to zero.
- **Calendar weeks and months:** the week starts on the day that you select, and the month starts on the 1st.

These follow your selection, and show which one they use ("Past 7 days" or "This week"):

- the weekly bars on the dashboard
- goals and their history
- the Overview of the phone app
- the alcohol units
- the Home Assistant sensors.

The year is always the calendar year. These always use calendar weeks from your selected day: the week diary of Nutrition, the badge for three types of training in one week, the Analytics calendar and the gear calendar.

New installations start with the past 7 and 28 days. An older installation keeps calendar weeks from Monday until you change it.

### Activities that look wrong
Headwind flags an activity with data that cannot be real. The flags show on the dashboard and on their own page. The speed and weather charts do not include a flagged activity until you keep it or delete it. Examples are:

- A ride at 2,500 mph, a walk at 20 km/h, or a run faster than any record.
- A swim without recorded data.
- A moving time of seconds with a real distance.
- A heart rate below 30 or above 230 bpm.
- A start date in the future or before 2000, from a device with a wrong clock. This applies to all sports. Headwind saves and flags such an activity, and never ignores it.

The limits are wide, thus difficult but real days are not flagged.

If possible, the flag offers a correction:

- The climb from Strava, if the climb in a file is impossible.
- The elapsed time, if damaged times in a file made the moving time only seconds.
- The real date, for an activity in the future or before 2000.

To correct many activities together, use **Select** on the card on the dashboard. Select rows, or all rows with the same reason. Then tell Headwind that they are correct, correct them, or delete them. Headwind flags only your activities. A friend corrects their activities on their Headwind.

Headwind corrects a defective speed sensor without a question. This applies where the distance of the device increased faster than the GPS distance, at a speed that is impossible for that sport. Those parts then use the GPS distance. Thus the distance, average speed, top speed and best times show what you really did.

An older Headwind included GPS altitude noise in the distance and climb of some GPX recordings. After the update, Headwind calculates these figures again one time. **Undo** is in the Changes card of each activity.

### Climbs against the map
This check compares the heights of each activity with the heights of the ground along its track. It is off until you set **Settings → Maps and climbs → Check climbs against the map** to on.

**Check** in **To review** examines all activities. Headwind also examines each new activity from the last week when it arrives, after a sync, an upload or an import.

**The source of the heights.** You can select one of these:

- **Open-Meteo.** Headwind sends a point approximately each 90 m, but no points in your privacy zones. It sends a maximum of 500 requests each day.
- **On this server.** Headwind downloads the 30 m terrain data of Copernicus in squares of 1° (a maximum of 45 MB each). It starts with the squares that have the most activities. The squares go into a `dem` folder adjacent to the database. Backups do not include them, because Headwind can download them again.

With **On this server**, no points of your tracks leave the server. Thus Headwind also examines the parts in your privacy zones. It examines again the activities that Open-Meteo examined without those parts, and keeps your answers. There is no daily limit. When Headwind downloads a square, Amazon, which hosts the data, sees only that this server wants that area.

**The downloaded squares.** You can select what Headwind does with them:

- **Keep it** downloads all squares in the background, and keeps them for later checks.
- **Delete it** makes **Check** download one square, examine all activities in it, and then delete it. Thus only a small number of squares use space at the same time.
- **Keep those of my latest 10 activities** does the same, but keeps the squares of your latest activities. The number is 10, or a number that you select. Thus Headwind can examine a new activity in the same area without a download.

A download never leaves the disk with free space of less than two times the size of the database (a minimum of 1 GB). The card shows the kept squares, their size, the free space and the progress of a download. It has buttons to get missing squares and to delete them. If there is no room for one more square, the notices bar tells you how much space you must make free. It shows before a download fails.

**What Headwind flags.** It compares climbs and descents, not heights. Thus a barometer with an error of some metres is not a problem. **This climb looks wrong** shows at the top of the page of the activity and in **To review** in these conditions:

- The activity has no heights, or all heights are the same or zero.
- The climb or the descent is different from the ground by more than a quarter and by more than 50 m.
- A part of the recording leaves the ground. Examples are a spike from a barometer, or a wrong height at the start before the device is stable.

The **To check** card on the dashboard counts these activities and opens the **To check** filter of the activities list.

**Your answers:**

- **Fix those stretches** uses the heights of the ground only in those parts, and keeps the other recorded heights.
- **Use the ground's heights** replaces all heights. This button is first if the climb or descent would still be wrong after you correct only the parts.
- **Keep what was recorded** changes nothing.
- **Undo** in the **Changes** card of the activity goes back at any time. The card lists the changes and your answers.

If **To review** lists more than one, select them (or **Tick all**) to give them the same answer. After the heights change, Headwind examines the activity again for an uplift day and for the **looks wrong** limits.

Headwind does not examine water sports, swims, virtual activities, and activities without a GPS track.

The iPhone and Android apps show the same question at the top of the screen of the activity. They show the two climbs, the parts and the same buttons. After a correction, **Use the recorded heights** is below the charts. The phone API lists the question in the `findings` of the activity.

While the climb of an activity waits for an answer, click a part on its card to see it on the map and the charts. The elevation chart shows the heights of the ground as a dashed line, adjacent to the recording.

### Recovery
Recovery shows resting HR, HRV, sleep, steps, stress and body battery, with charts of 30, 60 and 90 days. Sleep shows deep, light and REM sleep, the time awake, and the sleep efficiency.

**Readiness** is a figure from Headwind, from 0 to 100. It compares the HRV, resting heart rate and sleep of the day with your own last 30 days. A usual day is 70, and the page shows what changed the figure. It starts after 14 days with data. Headwind compares readings from Garmin only with Garmin, and readings from Apple Health only with Apple Health. The dashboard shows readiness if there is no body battery.

**Vitals in the night** are the breathing rate, blood oxygen and wrist temperature, if your watch measures them. Each chart shows your usual range, and marks a night that is out of it. These figures and readiness are not medical measurements.

The data comes from Garmin. On days without Garmin data, it comes from Apple Health through the iPhone app. Apple Health has no body battery, sleep score or stress. A chart or a column of the Daily Log without data does not show.

Steps come from one source, which you select on the **Steps** page (Garmin, the phone, or automatic). Headwind never uses the highest of the sources, because a phone counts pedal strokes as steps.

### Tables
To sort a table, click the heading of a column.

## Segments

### Make a segment
Click the start and the end on the map of an activity. Headwind then **examines all your past activities** of that type in the background. When it is done, the page of the segment shows the efforts.

The page shows the history of all efforts, PRs, a trend chart, the difficulty and a rolling average. Each lap of a segment in one activity is a different effort, as on Strava.

If the saved shape of a segment is missing, Headwind makes it again from the activity on which the segment was drawn, or from an effort that agrees. If that is not possible, it shows "route shape unavailable". It does not show a straight line, which would be wrong.

### Segments from a Strava export
Headwind makes the line of such a segment from a maximum of nine of your passes along it. The line is the median of the passes, point by point. Thus it does not include the GPS errors of one track, or the movement during a pause.

- **Different paths.** Headwind does not use a pass that went a different way, such as a detour. The same applies to an adjacent line from the same start, such as the second line down the same hill at a trail centre. Half of a pass, by distance, must be less than 8 m from the line of the segment.
- **The initial activity.** If the activity on which the segment was made is here, the other passes must follow its line. Its sport (ride, on foot, snow, ...) is the sport of the segment.
- **Rides and walks on the same line.** If that activity is not here, and rides and also runs or walks used the line, Headwind does not guess. **To review** shows each such segment on a small map, with the number of times that you did it on a bike and on foot. You select a ride segment, an on-foot segment, the two, or none. A segment of each sport can have the same start and finish.
- **Other sports.** An activity of a different sport that only goes through the two ends, or goes a different way between them, does not count.
- **Climb.** The climb is the smallest of the climbs of the passes, but not less than the rise from the start to the finish. The reason is that errors in the altitude of an old phone only add climb.
- **Two lines.** If two Strava segments have the same start and finish but different lines, Headwind imports the two. Each one gets times only from the passes on its own line.

### Segments of linked friends
Linked friends share segments in the two directions. It is common that you and a friend have the same segment, because you imported the same Strava segments. Headwind then shows it as **one segment**, and lists it one time with the persons who have it ("Yours and Sam's", "From Sam and Alex"). There is one leaderboard, and a PR for each person. The AI coach and Home Assistant count it one time.

Headwind compares the start, the finish, the length and the line to find if two segments are the same. Thus a parallel path down the same hill stays a different segment. If Headwind is wrong, use **Not the same as Sam's** on the page of the segment. This makes the copy from Sam a different segment again.

**Merge two segments by hand.** Sometimes Headwind does not see that two segments are the same, for example because Sam drew the climb longer or with a different finish. Open the page of one of them, select **⋯**, and select the other one below **Merge with…**. This works for the segments of all sports.

- The menu shows only segments of the same sport and direction, where a minimum of half of the longer line follows the other line. One of the two must come from a friend. If the two are only yours, delete one of them.
- If one of the two is yours, it stays. If not, the segment on the open page stays. The question tells you which one stays before you continue.
- The segment that stays keeps its line, its efforts and its PRs. The times on the other line go, because they are for a different distance.
- The next sync does not separate them. If your friend moves their segment to a different place, it becomes a different segment again.
- A race on the segment that goes continues on its own line, with its times.
- **Not the same as Sam's** makes them two segments again. If the segment that went was yours, only the copy from your friend comes back, without your name for it.

If a friend stops sending you a segment, Headwind removes it and its efforts at the next full sync. This occurs when your friend made it private, deleted it, stopped sharing segments with you, or put a privacy zone around it. A segment that you added to your own segments stays. A segment in a race stays only for the race.

### Restore a deleted segment
A segment that you delete does not come back at the next sync with a friend. This applies to the segments of all sports. It also applies if a different friend sends you the same segment.

To get a segment back, select **Deleted segments** on the Segments page, and then **Restore**. Headwind finds its efforts again.

- The page lists your own deleted segments, and the ones that a friend still shares with you.
- If your friend changes the name of the segment, or moves its line a little, it stays deleted. If your friend moves it to a different place, it is a new segment, and you get it.
- A race can use a segment that you deleted. The segment is then here only for the race.
- Headwind does not know the segments that you deleted before this function came. If such a segment comes back, delete it again.

### Keep the segments of a friend
Use **Add to my segments** on a segment of a friend (on its page, or **+ Mine** on the Segments list). To keep all of them, use **Keep all of Sam's segments** in **Edit** on the Friends page. The segment is then yours:

- It stays if your friend leaves or stops sharing it.
- You can rename it.
- It goes to the friends with whom you share segments.

Before you remove a friend, Headwind asks you, and offers to keep the segments that only they send you. A segment that a different friend also sends stays in each case.

If you gave the friend a code, it continues to work after you remove them. They can still read what the code shares until you revoke it in **Who Can Read Your Feed**. The message tells you this before you remove them.

### Private segments
**🔒 Make private** on a segment of yours keeps it only for you. It goes to no friend. You cannot start a race on it, because a race sends its segments to all persons in the race. The Segments list marks it with a lock.

- A friend who has the segment loses it and its efforts at their next sync, unless they added it to their own segments. The button shows who has it.
- If the segment is in a race, it stays in that race, because the race already sent it. Headwind asks you first.
- **Share with friends** sends it again.
- **Settings → Privacy and sharing → Private segments** can make each new segment private at the start. This applies to segments that you make, import from Strava or a file, or add from a friend.
- Your own pages, leaderboards, PRs, the AI coach and Home Assistant do not change.

### Segments as a file
**Export or import** on the Segments page puts your own segments into one file (`headwind-segments.json`). You can send this file to a person who is not linked with you. It can have all sports or one type.

**Export:**

- The file has the name, type, line, length and climb of each segment. It has no times, dates or activities, and it does not have your name.
- The names of the segments are as you wrote them.
- The file does not include private segments, unless you select **Include**.
- The file does not include a segment with a line that goes into a privacy zone at any point. The page lists these first.

**Import:**

- Headwind adds the segments to your own segments. They are private if new segments start as private.
- Headwind compares your activities with only those segments, in the background.
- Headwind ignores a segment that you already have, with any name. It refuses a defective segment with the reason, and imports the others.
- Headwind refuses the full file if it comes from a newer Headwind that this one cannot read.
- The limits are 1,000 segments and 10 MB for each file, and 25 segments of one type between the same start and finish.

### The Segments page
**The map shows all segments** of the tab that you are on. Yours are orange, and those that only a friend sends you are blue. A segment without a shape is a dashed line between its ends. When you zoom out, each segment has a dot at its start.

- When you zoom and drag the map, the table below it lists only the segments in view. To list them all, clear **Only in the map's view**.
- Point at a line to highlight it, and click it to open the segment. If there are more than one, you select from a list. When you point at a row, the map highlights its segment.
- The map starts where most of your segments are. **Fit the map to them all** also shows those that are far away.
- You can filter the table by a part of a name. If friends send you segments, you can also filter by person: **Mine**, and a checkbox for each friend. Thus you can hide the segments of one friend or of all friends.
- The filters and the position of the map are in the address of the page. Thus Back from a segment goes to the same view.

### Segments for each type of outdoor sport
There are segments for all outdoor sports with a map. An activity counts only for segments of its own type. A type has the sports that can compete with each other along the same line:

- **Rides:** bike and e-bike.
- **On foot:** runs, walks and hikes, shown as pace.
- **Swims:** open water, shown per 100 m.
- **Paddles:** kayaks, canoes, rows and stand-up paddles.
- **Wind:** kitesurfs, wingfoils, windsurfs and sails.
- **Snow:** skis, snowboards and snowshoes. On a ski day that counts as an uplift day, an effort that is partly on a lift does not count.
- **Skates:** inline skates, ice skates and skateboards.

Indoor activities, pool swims, surfs, gym sessions, court sports and golf have no segments.

The Segments page has a tab for rides and for on foot. Each other type gets a tab after it has a segment. You can change the type of a segment on its page. The leaderboards of rides have the filter **All / Bike / E-bike**, thus an effort on an e-bike never takes a PR from a bike.

Each of the other types has its own segment badges on the profile, after you have an effort. The Headwind of a friend from before these types gets only your ride and on-foot segments.

## Routes

### The Routes page
The **Routes** page shows all your saved routes on one map. The lines are light, and become brighter where they are on top of each other. Thus you can see quickly where your routes go.

- Point at a line to highlight it, and click it to open that route. If there are more than one, you select from a list.
- The map shows the area where most of your routes are. **Fit the map to them all** also shows those that are far away.

The table of routes is below the map. It has all sports, and these columns: distance, climb, **Done**, the source, and the date when you added the route. **Done** shows when you last followed the route, with a link to that activity, and the number of times in total. It shows **Never** if you did not follow it.

- You can sort by each column. Sort by Done to find the routes that you never did, or did not do for a long time.
- You can filter by a part of a name, sport, source, distance, and **Only in the map's view**.
- The map shows only the routes that the filters let through. When you point at a row, the map highlights its route.
- The filters and the sort sequence are in the address of the page, thus a bookmark keeps them.

### The page of a route
Each route has its own page, which shows:

- The route on a map from start to finish, with its elevation profile. When you point at the profile, the map marks the location.
- The **segments** that the route includes from end to end, in the same direction, in the sequence of the route. Each one shows your best time and how many times you did it. The map shows them too.
- **Done before:** your activities that followed the route, with the same start, finish and roads, in one of the two directions. It shows the fastest, your typical moving time and a chart of all times. It also shows longer activities that included the full route.

Only activities of the same type as the route count: any ride for a ride, and walks, runs and hikes together for on foot. For a route without a sport, any outdoor activity counts.

### Where routes come from
- **GPX files**, more than one at a time.
- The routes that you made on **Strava**. Headwind reads them from your Strava export: the one that it kept from your import, or a zip that you upload there. It reads only the routes from that zip.
- Your **Garmin Connect courses**, with Garmin connected. You select them from a list. A course that you delete on Garmin stays here.
- One of your **activities**: **Save as route** in its **⋯** menu.
- The **route planner**, where you draw a route on the map.

**A route without heights.** Some GPX files have no heights, or have 0 for all of them. Headwind then calculates the heights of the ground along the route in the background, for all sports except water sports. The route gets a climb, an elevation profile and a better predicted time.

- Headwind does this automatically if **Settings → Maps and climbs → Check climbs against the map** is on. It uses the source that you selected there.
- If the setting is off, press **Calculate the climb** on the page of the route or in the planner. The page first tells you what Headwind sends, and to whom. You can also do this for routes that you saved before.
- If Headwind cannot get the heights, the page tells you why, and what you can do.
- If a file has heights for only some points, Headwind keeps them and adds only the others.
- Straight lines that you draw in the planner also get heights when you save the route.

### Plan a route
Open **Routes** in the sidebar and select **Plan a route**. On the **Route planner** page, click the map to add waypoints. Headwind joins them along roads and paths. This needs a second container ([how to add it](INSTALL.md#route-planner)). Without it, the planner joins the waypoints with straight lines.

<img src="screenshots/route-planner.jpg" alt="The route planner: a mountain bike route with its distance, climb and time, and the parts where you must check your access" width="900">

- Select **On foot** or **By bike**, and **Road** or **Off road**.
  - **Road** prefers quiet roads and hard surfaces. On foot, it also uses pavements and footways.
  - **Off road** prefers paths, tracks and bridleways, and uses roads to connect them.
- Select the sport. The time comes from your recent pace in that sport, as on the page of a route.
- The location button on the map, below the zoom buttons, moves the map to where you are and shows a blue dot. Your browser asks you first. Headwind does not save this location. Browsers permit this only when you open Headwind at an https address.
- Drag a waypoint to move it. Drag the line to take the route through a different place, with a mouse or a finger. Press Esc before you release it to cancel. A click on the line adds a waypoint there. Click a waypoint to remove it.
- **Back to start** makes a loop.
- For a part that is not on the map, or for open water, use **Straight line to the next waypoint**.
- The page shows the distance, climb, time and elevation profile, and how much of the route is on paths and on hard surfaces.
- **Save** keeps the route with your other routes. You can then follow it in the apps, send it to Garmin, share it or download it.

### Plan a route through segments
On the **Route planner** page, open **Go through segments**. It works for rides, and for runs, walks and hikes. **By bike** shows the segments for rides, and **On foot** shows the segments on foot.

<img src="screenshots/route-segments.jpg" alt="A route through three segments, with their order, the map and the elevation profile" width="900">

1. Click the map where the route starts.
2. Select a maximum of 12 segments, on the map or in the list. You can also select **⋯** and then **Plan a route** on the page of a segment.
3. Select the order:
   - **As in this list** keeps your order. The arrows move a segment up or down.
   - **The best order, with the least distance and climb** lets Headwind find the order.
4. Select where the route finishes: back at the start, or at the end of the last segment.
5. Select **Make the route**. You can then change the route between the segments, and save it, as any other route.

The route always goes through a segment from its start to its finish. If a segment is part of a longer one that you selected, the route goes there only once.

**The best order.** Headwind compares the distance and the climb between the segments. One metre of climb counts as the distance on the flat that takes the same time. This is approximately 35 m for a road ride, and 8 m for a run or a walk. The page then shows the difference from your own order. This usually takes less than 10 seconds. After 25 seconds, Headwind stops the search and uses the best order that it found. The page tells you if this occurs.

**The line.** The route follows the roads and paths of the segment. If the map has no such way that you may use, the route follows the line of the segment, and the page shows the length of these parts in purple. Without BRouter, straight lines join the segments. The order then uses only the distance.

**A segment that does not start or finish on a right of way.** Headwind looks in your own activities for the way that you went to the start, or from the finish, and uses the shortest one. It looks at a maximum of 3 km. The page shows these parts in teal, with their length. If your activities do not show a way, a straight line of a maximum of 500 m joins the segment to the nearest road or path. If there is none so near, the page tells you which segment has the problem. Headwind does not know if you may use these parts. Make sure before you go.

### Where a planned route can go
The planner uses the access that OpenStreetMap records, and the rules of the place:

| Place | On foot | By bike |
|---|---|---|
| England and Wales | Public footpaths, bridleways and byways | Bridleways, byways and cycle routes. The planner does not use public footpaths. |
| Scotland | Most paths and tracks, because the law gives a right of responsible access | The same as on foot, but not pavements |
| Northern Ireland | Paths with recorded access | Only paths where the map records that you can cycle. There is no general right to cycle off road. |
| Other countries | What the map records | What the map records. Headwind does not know the local law. |

The line has a different colour in these places, and the page shows the length of each:

- **Purple:** the map does not say if you can go there. The planner uses such a path only if the other way is much longer. Make sure that you can use it before you go.
- **Blue:** the owner gives permission, but it is not a right. The owner can stop it.
- **Yellow:** you must push the bike.
- **Dots:** a straight line, which Headwind did not check.

**Headwind cannot be sure that you can use a path.** OpenStreetMap is made by volunteers, and it is not the legal record:

- In England and Wales, the legal record is the definitive map of the council.
- OpenStreetMap does not have all rights of way, and some of its data is wrong or old.
- The map files of BRouter do not contain the tag that names a public footpath or bridleway (`designation`). Headwind uses the other access tags and the type of the path. Thus some real rights of way show in purple.
- The planner does not know about paths that are closed for a time, open access land, or rules for one time of the year.

Obey the signs that you see on the ground.

### Change and export a route
On the page of a route, you can rename it, or download it as a GPX file with its own heights. You can change its sport, or delete it, on its page or in the table.

**Edit** on the page of a route from the planner opens it in the planner. **Save** then changes the route, and **Save as new** keeps the two. For a route from a file, an activity, Strava or Garmin, **Edit as a copy** makes a new route and does not change the original.

**When you edit a copy**, the route keeps its line and its heights, and has waypoints along it:

- Drag a waypoint or the line, or remove a waypoint. The part between the waypoints beside it then follows roads and paths. All other parts keep the line.
- Click the line to add a waypoint. The line does not change, but a later change near it is smaller.
- The planner uses the sport of the route, thus a walk uses footpaths. You can change this at the top of the panel.
- Click a waypoint and select **Follow roads and paths to here** to replace the line before it.

Without BRouter, the changed parts are straight lines. A route that you saved before you added BRouter also follows roads and paths where you change it.

Headwind does not save a route again if it has the same points as a route that is already here, whatever its name is. Thus a second import of the same file, export or courses makes no copies. The planner tells you the name of the route that you already have.

### Send a route to Garmin
With Garmin connected, **Send to Garmin** on the page of a route makes a course on Garmin Connect, with the name, heights and sport of the route. After that, the page has a link to the course (**On Garmin**).

- If you send the route again, it replaces that course. Thus you can send a route again after you change its name or sport.
- A route that came from Garmin does not have the button, because it is already a course there.
- **From Garmin** on the Routes page knows the courses that you sent from here, and does not bring them back as copies.

### Share a route or an activity
**Share** makes a link for a person who does not use Headwind. It is on the page of a route, and on the page of each of your activities with a GPS track. The link shows the line on a map, the distance, the climb and the elevation profile, and has a GPX download. The person does not need an account.

- The link shows nothing more about an activity, not even its name. You give the link a name.
- Headwind removes your [privacy zones](PRIVACY-AND-SECURITY.md#privacy-zones) from the line.
- A link works until you switch it off, or for the time that you select. **Settings → Privacy and sharing → Shared links** lists all links.
- On a phone, **Share GPX file** sends the file through the share sheet.
- The iPhone and Android apps also have **Share** on an activity, and on each route in **Follow a route**. The links are the same.
- Links need an https **Outside address**.
- A route of straight lines has no heights, thus its link shows none.

For more data, refer to [Privacy and security](PRIVACY-AND-SECURITY.md#shared-links).

### Follow a route
In the iPhone, Apple Watch and Android apps, you can use **Follow a route** while you record (refer to [The iPhone and Apple Watch app](#the-iphone-and-apple-watch-app) and [The Android app](#the-android-app)).

## A live tracking link
The iPhone and Android apps can make this link, and also the Apple Watch.

Set **Share live location** to on on the Record screen, or make it the default in Settings. The phone makes a link when you start, or when you set the switch to on during a recording. It then opens the share sheet, and you can send the link with Messages, WhatsApp or mail.

The link opens in any browser without an account. It shows your location, your track until now, distance, time, speed or pace, and the battery of the phone. It shows nothing less than 300 m from your start, or in your [privacy zones](PRIVACY-AND-SECURITY.md#privacy-zones).

**Each person who has the link can see where you are.**

**The end of the link.** The link ends one hour after you finish, or immediately with **Stop sharing**. Until then, it stays on the Record screen, where you can send it again or copy it. **Stop sharing** is in these places:

- On the Record screen of the phone.
- On the controls page of the Watch, for a link that the Watch started.
- In **Settings → Privacy and sharing** on the server, which lists the current and recent links. Use this if you sent a link by mistake and do not have the phone with you.

**Outside address.** Your server needs an https **Outside address**. Without one, the app tells you why, and records without the link.

**From the Watch.** The Watch has the same switch on its start screen. It sends your location each 30 s, through the phone or through Wi-Fi or cellular, and makes the link itself. The Watch cannot send the link to a person. Thus your iPhone shows a notification that the link is ready. Tap it to open the share sheet. The link is also on the Record screen.

### The link and your route
If you follow one of your saved routes, the link can also follow it. The page shows how far you are along the route, the distance that is left, and the time when you will finish.

Headwind calculates the finish time from the distance and the climbing that are left:

- It uses your moving speed or pace from the start. Stops do not count.
- It first removes the effect of the climbing that you already did along the route from that pace.
- Descents count as flat, because on real activities they used approximately the same time as flat ground.
- The time for one metre of climb comes from your own rides, runs or walks. If you did not do enough of them recently, it comes from typical figures for the sport. The **Predicted time** of a route uses the same method.

If you are not on the route, the page tells the viewer and keeps the last figures.

The page shows the line of the route only if you select this, because the line shows where you go. The distance that is left and the finish time always show. Headwind removes the line around its two ends and in your privacy zones. It also does not show your location near the finish of the route.

To use this, select the route on the Record screen, or on the start screen of the Watch, before you start. The link then follows it. **Show my route**, adjacent to **Share live location**, shows its line on the page. It is off at first.

### Live Activity
On the iPhone, the recording also shows on the Lock Screen and in the Dynamic Island as a Live Activity. It shows the time, distance, speed or pace and heart rate, and if you share your live link.

### Email the link automatically
Headwind can also email each new link to persons whom you select before:

1. Add them in **Settings → Privacy and sharing → Contacts and safety alerts**, or in the Settings of the app.
2. Set up a mail server in **Settings → Notifications and email**.

They get the link automatically, also from the Watch alone. The phone and the Watch show who got it.

### Safety alerts
If you select **Safety alerts** for a contact, Headwind emails them when you stop away from home while a link runs. The checkbox is clear at first. You select the time adjacent to the list: 15, 20, 30, 45, 60 or 90 minutes. It is 30 at first.

- "Stopped" means that you stay in an area of approximately 50 m, because GPS locations move when you stand still.
- "Away from home" means not in your privacy zones, and more than 300 m from the start of the track of the link. The link does not show you in those areas.
- The alert tells them how long you stopped and since when. It has the link, thus they can see where you stopped, and the last battery level of the phone.
- One stop sends one alert. When you move again, finish or stop sharing, the same persons get a second email, and know that the alert is over.
- Your data must show the full stop. If you pause the recording or lose the signal, Headwind sends nothing.
- **Settings → Privacy and sharing** shows, adjacent to each link, when an alert was sent and to whom.

### Out now, for friends
A friend can see at the top of their Friends page that you are out while a link runs. They see the sport, your start time and **Follow live**, which is the link. To permit this, select **Out now** for the code of that friend, on the Friends page or in **Share with a friend** in the app. It is off until you select it.

- Their Headwind asks yours when the page opens, and each minute while it is open. Thus it does not wait for a sync.
- It goes away when the link ends, or if the link gets no data for one hour.
- A code without **Out now** gets the same answer as when you are at home.
- A Headwind from before 1.0 does not ask and does not answer, and shows nothing.

## Running in Home Assistant
Home Assistant shows your runs on a **Running** tab (refer to `docs/ha`):

- The best times for 1 km, 1 mile, 3 km, 5 km, 10 km, 15 km, half marathon and marathon. Headwind calculates them from the GPS data of your recorded runs, as the fastest part of that distance in one run. Indoor runs count in the totals but not in the best times.
- Pace, and weekly, monthly and yearly totals.
- 12 weeks of distance, recent runs and the latest route.

Each other sport also has its own sensors for totals.

## Nutrition and body
- A barcode scanner (the camera of the phone) and a text search. The search shows UK products first, and products from all countries if the UK has none. The data comes from **Open Food Facts**, without an API key.
- Meals: Breakfast, Lunch, Dinner, Snacks, **Ride fuel** and **Recovery**.
- **Recent foods for each meal.** Select *Add* on a meal to see the foods that you log most often and most recently for that meal.
- **Saved meals** and **recipes**, **Go-Tos** (favourites), and **My Foods** (your own foods, per 100 g).
- You can change the weight of any entry, and the macros change with it. You can scale a full meal with one tap.
- Calorie and macro goals. The estimated daily burn includes your activities and a constant weekly quantity for exercise (**Typical exercise**). You select the sports for this, and Headwind offers a figure from their last 8 weeks.
- A weekly view, and "copy yesterday".
- Hydration, with a daily goal.
- Weight, on its own **Weight** page in Health. It has a smooth (EMA) trend, a goal weight, an estimated finish date and a table of weigh-ins. Weigh-ins from Garmin count as data from scales. You can set the lines at each stone or 5 kg lost to off. You can also show a target with a date ("72 kg by Christmas").
- An optional **screenshot import**, for example from a different food app, with your own key.
- You can install Headwind as a PWA on a phone.

**AI estimate of what you ate or drank.** This is optional, and uses your own key. It is on the web and in the phone apps (**Photo or description**).

- It can use a maximum of 4 photos together (the plate, the packet or label, the menu, the receipt). It can use a description that you type in **Describe** ("a pint of Guinness and a bag of salt and vinegar crisps"). It can also use the two together.
- Drinks come with their volume. Alcohol comes with its strength and UK units, which count for the units of the week. Water, tea, coffee and soft drinks can count for the water of the day.
- In the review, you can rename an item, change its weight or remove it. You can log the items as one entry or as different entries. You can also save the result as a Go-To, in My Foods or as a saved meal.

## Gear and maintenance
- **Bikes**, with photos, type, brand, model, year, and the mileage from before Headwind.
- **Shoes and other gear:** shoes, wetsuits, skis, boards, boats. Each has a photo, and the total distance and time of its activities. Each can have a distance for replacement (700 km at first for shoes), with reminders at 90%, 100% and 125%. Shoes in a Strava export arrive with their activities.
- **A card for each item on the Gear page**, with its photo, distance, wear, activities, time, and first and last use.
- **One page for each item**, with the odometer, activities, distance, time, climbing, speed or pace, and the totals for each sport. It also shows the first and last use, the longest activity, the distance for each year and the 10 most recent activities. **Retire** keeps its history, and you can still select retired gear for an old activity.
- **Replaceable parts:** chain, cassette, chainrings, tyres, tubeless sealant, brake pads, rotors and fluid, cables, bar tape, headset and wheel bearings, bottom bracket, cleats, suspension service, or your own parts. Each has intervals to *check* and to *replace*, by distance, by days or by the two. You can change the intervals.
- **Service log:** replaced, serviced, inspected, cleaned, and more. When you replace a part, Headwind retires the old part, keeps its lifetime, and installs a new one.
- **Alerts:** soon, due and overdue, one time each, through ntfy and Home Assistant push. The notices bar on each page and the list on the dashboard show what is due or overdue. Clear **Maintenance warnings** on a bike or an item of kit (a turbo bike, beach shoes) to remove it from the alerts and the due lists. Its page still shows its wear.
- Headwind always **calculates the mileage from your rides**. Thus, if you correct the bike of a ride, all its parts are also correct. Backups include the photos. Refer to [docs/GEAR.md](GEAR.md).

**Defaults for new activities.** There is a default bike for commutes, mountain bike, gravel, e-bike, e-mountain bike and indoor rides, and for each other type of ride that you did. There is also one for all other rides. Each sport can have default shoes or kit, which you select by family. For example, Snow sports selects all types of ski day.

- A trail run, indoor run or hike without its own default takes the default of its family: the shoes of the runs, or the boots of the walks. A pool swim or an open-water swim takes the default of the swims.
- Each new activity gets its default: from a Garmin sync, a file import, a phone recording or by hand.
- **Apply to past activities** changes older activities to agree.
- When you match a Strava bike, Headwind also gets the sports for which it was the default on Strava.

**Assign by calendar.** Click days or set a range ("everything from 1 March to today"), and select the bike. You see exactly how many rides change before you apply.

- A gear picker on each activity changes only that activity.
- The Activities page lists the activities without gear, only for sports for which you have gear.
- If the two recordings of one activity have different bikes or shoes, **Gear to check** lists the activity. You use the gear of the other recording, or keep the current gear, for one activity or for all of them.

## Social (peer-to-peer)

### Link with a friend
To add the Headwind of a friend, use the code that they made for you. Paste it on the Friends page, or scan their QR code there or with a phone app. Their activities (rides, runs, walks, any sport), segments and shared foods sync directly into your database. There is no central server. Headwind works on a LAN, through a VPN or on the public internet (use HTTPS).

**One code for each friend.** You make the code on the Friends page or in a phone app. For each code, you select:

- What it shares: your activities, segments and foods. If you select them, it also shares photos, and when you are out now.
- The date range: all, past 6 months, past month, from today, or your own dates.

Thus you can stop one person and not change the others. A code works one time, for 15 minutes, thus a screenshot of it has no use after that. The Friends page and the phone apps show when it runs out, and make a new one. If a Headwind is too old for one-time codes, you can give it your address and a token.

**Each friend only one time.** If you add a friend that you already have, Headwind tells you and does not use up their code. It knows their Headwind also at a different address, for example at home and on the internet. To change the address or use a new code, select **Edit** adjacent to the friend.

If you have the same friend two times from an earlier version, a notice tells you after the next sync. Challenges count such a friend two times. **Combine** on the Friends page makes one friend. It keeps the challenges and segments, and deletes the second copy of their activities. You can also have the same friend two times if their Headwind is an older version, because Headwind must then compare the activities after a sync.

### See the activities of your friends
You can see the activities of a friend, but you cannot change them on your Headwind. The athlete buttons on the dashboard and the Activities page show the activities of one friend. **Friends** shows those of all friends together, with the newest first and the avatar of each person. The heatmap shows your activities, those of one friend, or those of all persons together. In the iPhone app, the **Whose** menu on the Activities tab does the same.

- **Latest activities.** The Friends page lists each friend with their latest activity. Their name opens their activity list. After a sync with new activities, the page tells you what came in ("Sam: 1 new ride, Hill reps, 20 Oct"). It adds the results of more syncs until you dismiss it. The first sync of a friend brings their history, thus it shows no message.
- **Profile pictures.** Your picture goes to each friend with the sync, from any code that is not paused, and you get theirs. A friend without a picture shows as an initial. Each Headwind saves the picture that it gets again as its own JPEG.
- **Photos.** If you select this for the code of a friend, they see the photos on the activities that you share with them. The photos show on the page of the activity and as pins on its map, with your captions. This is off until you select it.
  - Headwind never shares a photo that was taken in a [privacy zone](PRIVACY-AND-SECURITY.md#privacy-zones), and never shares videos.
  - The pictures stay on your Headwind, and your friend's Headwind gets them only when they look at them. Thus, if you delete a photo or stop sharing it, they cannot see it. While your Headwind is off, the tile shows **Not available now**.
  - The iPhone and Android apps also show them, but you cannot change them.
- **Out now.** If you select this for the code of a friend, their Friends page shows when you are out with a live tracking link, with the link to follow you (refer to [A live tracking link](#a-live-tracking-link)).

### Done together
If an activity was the same ride, run, walk, hike or paddle as that of a friend, it shows this below its title: "With Sam". This has a link to their activity, and their face is adjacent to the title. If only a part was together, it shows, for example, "together for 1 h 10 of 2 h 05".

Headwind calculates this from the two GPS tracks, not from the day. These conditions must be true:

- The type of sport is the same, and the time is the same.
- You were less than 150 m from each other at the same moments. A difference of one minute is permitted, thus a person immediately behind you still counts.
- This continued for 20 minutes, or for most of a shorter activity.

Indoor activities and typed activities do not count.

- The activity lists show a small stack of faces on each activity that was done together.
- **More filters → Done with** lists only the activities that you did with any person, with one friend, or with no person. The Activities list of the phone apps has the same **Done with** menu. It also has a **Gear** menu for one bike, one pair of shoes or no gear.
- Headwind compares a new activity when it arrives. The pair is removed if one of the activities is deleted, or if the friend stops sharing theirs.
- The map of the activity shows the track of your friend as beads in their colour. Each friend keeps one colour, which is the same on the heatmap.
- **Compare speed and heart rate** shows the two activities adjacent to each other:
  - The time together, and the distance, speed or pace and heart rate of each person in that time.
  - The two tracks, with the parts together in bold.
  - Charts of the two against the time of day, with shading where you were apart. When you point at one chart, the two charts and the map show that moment.
- The phone apps show the persons on the activity screen, and have the same map and comparison. Drag along a chart of the comparison to see that moment on the two charts and on the map.

### Challenges with friends
A challenge is a race between set dates. It has its own page, and goes to the friends that you invite. These are the types:

- The most distance, climbing, time or activities.
- The first to a target of distance, climbing, time or activities.
- The fastest on the segments that you select (a segment race, with a page of boards).
- The full length of a long trail, which you do in parts (a trail challenge). It has the trail on a map, the progress of each person and your gaps.

Each Headwind calculates the standings from the activities that it can see. The dashboard shows your place in the current challenges.

Athletes with equal results share a place, and the card shows **Tied**. In a trail challenge, this includes athletes who finish on the same day. A [segment race](#segment-race) has more rules for equal points.

In a challenge with a target, the first athlete to reach the target wins:

- The card shows the day on which each athlete reached the target. A larger total after that day does not change their places.
- Athletes who reach the target on the same day share the place.
- The athletes who did not reach the target come after them, in the order of their totals.
- The challenge continues until its last day, thus the other athletes can also reach the target.
- If a friend adds an older activity later, the day can change, and also the places.

- The person who started a challenge can change it. Friends get the change in some seconds, or with their next timed sync.
- **Also in it** shows the persons in a friend's challenge who are not linked with you. **Ask to link** sends one of them a request through the friend who started it. They answer on their Challenges page or Friends page.
- You get a notification when a friend gets ahead of you.
- Each current challenge is in Home Assistant and on the Today screen of the phone apps.

### Sync with friends
**Instant sync.** Your Headwind tells the Headwind of a friend to sync with you immediately in these conditions:

- You start, change, join, leave or delete a challenge, refuse an invitation, or ask a person to link.
- An activity arrives, or you crop or delete one. After an import, this occurs one time, not for each activity.
- You make a segment private, or you add a privacy zone or make one larger.

This usually takes some seconds. If the Headwind of the friend is offline, not available or an older version, it gets the change with its next timed sync.

**Auto-sync** runs each 15 minutes at first (off / 15 / 30 / 60 / 120). If it is off, the Headwind of a friend also cannot make yours sync. Headwind gets only new or changed activities. Other changes go to your friends at their next sync.

**Sync** on the Friends page runs in the background, because a first sync can take minutes. You can leave the page. The result shows on **Settings → Status and logs**.

## Automation and coaching

### AI coaching
This is optional, and works for all sports. It uses GPT models, **Claude**, or a local **Ollama** model. The coach uses the correct data for each activity: speed and power for a ride, pace and cadence for a run, and pace per 100 m for a swim. For a strength or yoga session, it uses time and heart rate.

The prompt includes:

- The stats and the weather of the activity.
- Comparisons with the same route.
- Similar past activities of the same type, because the speeds of different types do not compare. A mountain bike ride goes with your mountain bike rides, a Zwift ride with your indoor rides, and a trail run with your trail runs.
- Comparisons of segments, and best times of the same type.
- Your other training in the 30 days before it, as load. This includes other types of ride or run.
- Recovery.

There are ten personalities, and one of them is very rude. You can also set your own coaching goals. **Analyse New Activities** writes the notes for each new activity of your selected sports when it arrives. The iPhone and Android apps show the notes on the page of the activity. There, you can also write the notes, or write them again.

### Home Assistant / MQTT
There are sensors for rides, all sports, recovery, nutrition, hydration and weight, and one for each goal and challenge. Home Assistant finds them automatically. There are also notifications and dashboards. Headwind can also delete the [old statistics](INTEGRATIONS.md#home-assistant--mqtt) that goals and challenges leave in Home Assistant.

### Notifications
Notifications go through the companion app of Home Assistant or through [ntfy](https://ntfy.sh). You get one when:

- A part is due.
- You reach a goal.
- A friend gets ahead of you in a total challenge or a trail challenge.
- A friend suggests a change to a challenge that you started.
- A friend invites you to the challenge of a different person.
- A person whom a friend invited asks to join your challenge.
- A person finishes a trail.
- Headwind changes the workouts of today, adds load to your plan, or gets new workouts from the AI, if you turned on [automatic changes](#training-in-detail).

Home Assistant also gets each synced activity. ntfy also gets the new leaders of a segment race, a backup that is ready, and the notes of the AI coach on a new activity ([Notifications](INTEGRATIONS.md#notifications)).

### News
The notices bar and the dashboard show what happened for 7 days, or until you open it or select **Dismiss**. This works with and without notifications. The news includes:

- You reached a goal.
- A friend got ahead of you in a total challenge or a trail challenge.
- A person finished a trail.
- A segment race has a new leader.
- Headwind changed your training plan automatically.

The News page keeps the last 90 days, with the newest first. The dashboard has a link to it. News that you did not see has the mark **New**. While Goals, Challenges or Training is off, Headwind keeps no news for it.

## Running it

### Status and logs
**Settings → Status and logs** has two parts.

**Background jobs** shows these jobs, with a progress bar for each long job. The bar also shows at the top of each page while the job runs.

- The Garmin sync, the health history, the friend sync and the MQTT link.
- Imports in progress, and a change to many activities.
- The weather for older activities (with **Fetch now**).
- The weekly check for new named storms (with **Check now**).
- The weekly check for new Zwift routes (with **Check now**).
- The daily check for a newer Headwind on your release channel (with **Check now**). If there is one, the notices bar tells you on each page until you update or select **Not now**.
- The single jobs that an update starts in the background, such as a new calculation of the heatmap tracks.
- The Garmin activities that the sync stopped trying to get (with **Try again**).
- The recent runs, and the single repairs that an update does, with the changes of each.

**When something goes wrong** has the Logs card, which searches the log. If a line names an activity, it has a link to that activity. It also has the diagnostics and the troubleshooting copy, which you can send to a person who helps you.

### Notices on every page
One line below the page title shows what waits for you. It can show:

- A Garmin sync that failed three times in sequence.
- A disk that is too full for more terrain, if you selected **On this server** for the climb checks.
- A friend who asks to link, suggests a change to your challenge, or invites you to theirs.
- Activities to check.
- Gear that is due, or gear from Strava or Garmin to match with yours.
- Athletes that stayed from when Headwind had more than one.
- A Strava export to import again.
- A newer Headwind.
- Repairs that were made at the start.

The line shows the most urgent notice, with a link to it. **+3 more** opens the others. **Not now** hides a notice until there are more items than when you selected it. For a sync that fails or a disk that is too full, it hides the notice for one day. The dashboard lists all notices in full, also those that you hid.

### Appearance
- **Light, dark or auto.** At first, Headwind follows the setting of each device. Charts and maps change with the page.
- Headwind works on a phone. The layout and the actions at the top of each page fit on a small screen.

## Nutrition in depth

- **Fast logging:** *Add* on a meal shows the recent and frequent foods of that meal first. Tap a food one time to log it again, or open it to change the weight. The barcode scanner and the search are in the same place.
- **Weights and portions:** each entry has a weight. If you change it, the macros change in proportion. If an entry has no recorded weight, the first weight that you type becomes its baseline. On any meal, **Smaller or bigger portion?** (½, ¾, 1¼, 1½, 2×) scales all items in the meal.
- **Saved meals and recipes:** save your logged items as a meal, or make a recipe from ingredients. You can log it later at any scale.
- **Your own foods:** replace a wrong Open Food Facts entry for a barcode. You correct the macros one time, and Headwind keeps the correction. You can also add custom foods.
- **Goals:** set a target, such as a weekly loss rate. Headwind calculates a daily calorie goal from your profile, your step goal and a fixed allowance for a typical week of exercise. The goal changes with your weight, and not with one training day. The page shows an estimated daily burn adjacent to what you ate.
- **Take off extra** makes the calculated goal smaller by a set number of kcal each day, from a date that you select. The goal is never less than 1.1 × your resting burn. It never changes a goal that you typed in yourself.
- **Weight:** use stone and lb, or kg. A smooth trend line shows the real change without the daily noise. You can add many historic weights together. **Set a target** below the graph shows a weight that you want to reach by a date. It shows the days left, and how far your trend is from it.
- **Hydration**, with a daily goal and one-tap +150/+250/+500 ml.
- **Shared foods:** you can share the foods that you make with linked friends. This includes only your corrections and custom foods, and never your diary.

## The iPhone and Apple Watch app

This is a native SwiftUI app in [`ios/`](../ios/README.md). It pairs with your server through the phone API (`/api/v1`). It is not on the App Store. Build it onto your own iPhone with Xcode. A free Apple ID is sufficient, but its builds stop after 7 days. [ios/README.md](../ios/README.md) has the steps.

### Requirements and pairing
The app **needs HTTPS** and a server that is new enough. From this release, the app does not pair with a Headwind older than 0.7.47-beta. If it is already paired with one, it tells you. The Android app of the upstream project does not work with this server, because the older phone paths that it used are removed.

To pair the app:

1. Open **Settings → Phones** on the server.
2. Select **Show pairing code**.
3. Scan the QR code in the app or with the camera of the phone. You can also paste the link that is below it into the app.
4. The app shows a number. The page on the server asks about the phone and shows a number too. If the two numbers are the same, select **Allow**. You can also change the name of the phone there.

A code works for one phone, for 5 minutes, and gives no access until you select **Allow**. Phones that are paired already stay paired.

Versions of the app from before these codes cannot read them. For such a version, open **The app is an older version** on the same page and select **Show a token for an older app**. Any person who sees that token or its QR code can use it, so update the app if you can.

The phone then has its own token, which works until you revoke it. The same page shows when each token was last used, and marks those that were not used for 90 days. One button revokes them. A phone counts as used while its Watch is used, and the token of the Watch is revoked with it.

### Record
- **Record any sport** on the iPhone or the Watch:
  - Rides, on the bike that you select. The app starts with the default for that type of ride.
  - Runs, walks and hikes, in the shoes or other kit that you select. The app starts with the default for the sport.
  - Swims, on the Watch.
  - Timed sessions (indoor rides, indoor runs, strength, HIIT, yoga).
  - On the Watch, all the sports of the web, in the same families and with the same names. Tap **Sport**, then a family, then the sport.
- **Sensors.** The phone reads Bluetooth heart rate straps, power meters, speed and cadence sensors, and smart trainers. The Watch uses the sensors that are paired in its own settings. On a run, it also records your power, stride length, ground contact time and vertical oscillation, if it can measure them.
- **The altitude, in more than one way.** On an outdoor activity except a swim, the Watch records the altitude from its altimeter and the air pressure, beside the altitude from GPS. The page of the activity compares them (refer to [Activity detail](#activity-detail)).
- **After the recording**, it goes through the usual import (best times, segments, weather). During the recording, the phone shares its location with Home Assistant.
- **A live tracking link** to send when you start. You can stop it from the phone, the Watch or **Settings → Privacy and sharing** (refer to [A live tracking link](#a-live-tracking-link)).
- **On the Lock Screen and in the Dynamic Island**, a recording on the iPhone shows its time, distance, speed or pace and heart rate. It also shows if you share its live link.
- **Start from the Action button, Siri or Shortcuts.** **Start Recording** opens the app on the iPhone and starts the sport that you select (**Settings → Action Button → Shortcut**, or "Start a run in Headwind"). It never replaces a current recording. You stop the recording in the app.
- **A map on the Watch.** While you record with GPS, a third page after the figures shows your track and your location, in the direction in which you move. The distance and the time (or the pace, on foot) are above it. The Digital Crown zooms the map.
- **A screen lock on the Watch.** While you record, swipe right to the controls and tap **Lock**. Rain, a sleeve or an accidental tap then does nothing. Hold the Digital Crown to unlock the screen.
- **The Watch alone.** If the phone is not near, the Watch uploads through Wi-Fi or cellular. It has its own token, which is listed below the phone in **Settings → Phones** and revoked with it. On Apple Watch Ultra, the Action button starts and pauses a workout.

### Follow a saved route
Select one of your saved routes before you start. On the Record screen, the list has the routes for that sport, with the nearest first. You can also select a route on the start screen of the Watch.

The map shows the route below your track, with the distance that you did, the distance that is left and the time when you will finish. The method for the finish time is the same as for the page of the live link:

- It uses the distance and the climbing that are left, at your moving pace until now, without the effect of the climbing that you did.
- For the first minute, it uses your usual pace for the sport.

The app also shows the next turn and how far it is, and gives an alert before each one. The Watch taps in a different way for left and right. Headwind finds the turns from the bends of the route. It does not know the junctions or the names of the roads, thus a sharp bend also gives an alert. You can set **Turn alerts** to off in the Settings of the app.

If you are more than 30 m from the route for some seconds, the Watch taps and makes a sound, and the phone sends a notification. If the app is open, the phone vibrates. This occurs again when you are back on the route. You can set the distance to 20, 50 or 100 m in the Settings of the app. There is no alert while you go to the start of the route.

A route that you select on the phone goes to the Watch with its sport. The phone and the Watch keep the routes that you followed, thus a route works without a signal. The live link also follows the route. The app does not keep the route for the next recording.

### See your data
- **What waits and the news.** The Today tab has a count, and a card with the most urgent item. Behind it is the list of the web dashboard, where each line opens its page. For example, a goal that you reached opens the goals on Today. The list has **Not now**, **Dismiss** and the news of the last 90 days. A newer Headwind also shows in Settings. The Android app has the same.
- **Today** has the food diary and calories, your goals, the current challenges and your weight.
- **Activities** has each activity with its map, charts, segments and the other times on the same route. It shows who did it with you, with their tracks on the map, and Compare shows the two adjacent to each other. It also has a Commute switch and photos (add, caption, reorder, delete). The app can [suggest the photos](#photos-and-videos) that you took during the activity.
- **Overview** has the totals for each sport, and your recovery. If there is no Body Battery from Garmin, it shows your readiness from Headwind and what changed it. It also shows your vitals in the night (refer to **Readiness** and **Vitals in the night** on the Recovery page).
- **Weight trend.** Tap the Weight card. It shows the same as the Weight page on the web: a chart for a week, a month, 3 or 6 months, a year or all time. The chart has each weigh-in against the trend, the goal line, and the change in the period and in a week. It tells you what your last weigh-in means. A list shows the weigh-ins.
- **Segments.** Tap a segment on an activity for its own screen. It shows its line on a map, distance, climb and difficulty, your PR, a chart of your times, the leaderboard and your efforts. Each effort opens its activity.
- **Widgets** for the Home Screen and Lock Screen of the iPhone show the calories and water of today, and the totals of the week by sport. Without a connection, they keep the last figures and show their time.
- **Training.** The Training tab has your form, the suggestions and the planned workouts of two weeks. Start a workout there or on the Watch. During the recording, the app shows each step, its target and what is left of the step and of the workout. It tells you when the step changes, and when you are out of the target. See [Follow a workout](#follow-a-workout). Headwind then knows which workout the activity was.
- **Complications** for the face of the Apple Watch open the app to record, and show the calories that are left today and your time this week. They work without the phone.
- **Light or dark.** The iPhone app follows the phone, or you select **Light** or **Dark** in its Settings.

### Food diary in the app
You can add a food to a meal from the Today tab. Use the foods that you log most for that meal, your Go-Tos, saved meals or My Foods, a search or a barcode, or type it in. Tap to add water. Tap an entry to change it, or hold it to delete it.

Without a connection, the entries wait on the phone. The app sends them later, and never two times. The food diary shows only while Nutrition is on in **Settings → Features and sports**.

### Check and share activities
- **To check.** A line at the top of the Activities list shows how many of your activities have a question. It opens them, for all types or for one type. An activity asks the same as its web page: what looks wrong, a climb against the map, the climbs of an uplift day, a sport that is not sure, or the date if the clock of the device was wrong.
- **Show on the map** highlights the location on the map and the charts.
- **Changes**, below the charts, lists the changes, with **Undo**.
- **⋯ → Crop the start or end** cuts off a drive home, or a start that was too early (refer to [Crop](#crop)).
- To answer many questions together, use the web.
- **Share** is on each activity of yours with a GPS track, and on a saved route in **Follow a route**. It sends a link that any person can open, or the GPX file, through the share sheet. The app makes the link only when you tap **Make a link**. A list shows the links that work now. You can send each one again or switch it off (refer to [Routes](#routes)).

### Apple Health in the app
The app can read steps, resting heart rate, HRV, sleep, vitals in the night, weight, body fat, calories, and the workouts of other apps. You set each one to on individually.

- The app does not read or send a workout that is already on the server, or that was deleted there.
- Apps save a workout before its route. Thus a route can arrive in Apple Health after the app sent the workout. The app examines again the outdoor workouts of the last 30 days that it sent without a route. The server then adds the track to the activity that it has, and keeps your changes.
- Some apps save the same workout again, and Apple Health then gives it a new id. Headwind keeps one of them.
- If an activity already has a track, Headwind does not keep a workout without a route as a second recording of it. It keeps the workout if it has the only heart rate.
- Some apps save a route that has only one old location. The app sends such a workout as a timed activity, with the time, distance, calories and heart rate of Apple Health. If an older app sends that route, the server refuses it, and does not save an empty activity.
- On a day with Garmin data, the figure from Garmin is used. Steps follow the source that you selected on the **Steps** page.
- A weigh-in never replaces a manual weigh-in or one from Garmin.
- The HRV of Apple (SDNN) stays apart from the HRV of Garmin (RMSSD). The app sends the average of your night, which readiness uses, and the average of the day.
- **Vitals in the night** are the breathing rate, blood oxygen, wrist temperature and breathing disturbances, if your Watch records them. For these and for HRV, the app also reads your sleep, to know when the night was.
- **Remove Apple Health data from Headwind** deletes the data from the server.

### Friends in the app
Make a share code as a QR code. The app shows when it runs out, and then makes a new one. To add a friend, scan their code. You can also see the photos on the activities of your friends.

### Export logs
**Export logs** in Settings makes a text file of what the app did and why something failed. Send it to a person who helps you with a problem. It also has the log of the Watch, after you send that log from the start screen of the Watch app. The file has no tokens, links, friend codes, locations, health figures or server address.

## The Android app

This is a native app in [`android/`](../android/README.md), for Android 9 or later. It uses the same phone API as the iPhone app, and pairs in the same way (refer to [Requirements and pairing](#requirements-and-pairing)).

**The app is at an early stage.** There is no APK to download, thus you must build it. [android/README.md](../android/README.md) has the steps. We tested it only on an emulator, and not on a real phone.

### What it does
These functions are the same as in the iPhone app, unless this list tells you a difference:

- **Record** rides, runs, walks and hikes with GPS, and timed sessions (indoor rides, treadmill runs, strength, HIIT, yoga).
  - It continues with the screen off. A notification shows the time and distance, with **Pause** and **Resume**.
  - If the phone stops the app during a recording, the app offers to save the recorded part when you next open it.
  - Without a connection, the recording waits on the phone. The app uploads it later.
- **Follow a saved route**, with the next turn, the distance that is left, the finish time and the alerts. The phone vibrates if the app is open, and sends a notification if not.
- **A live tracking link**, with the contacts who get it or a safety alert by email.
- **Start from outside the app.** Hold the icon of the app and select a sport, or add the **Start recording** tile to Quick Settings.
- **Activities, segments, Today, Overview, the weight trend and the notices.** Overview also has your readiness and your vitals in the night.
- **Training:** your form, the suggestions, and the planned workouts of this week and the next. The Overview is in the same tab.
  - **Start** opens **Record** with the workout. The app then takes you through its steps, also with the screen off.
  - For a pace target, a gauge shows if you are in the target, and you get a warning if you are not.
  - For a target in watts or heart rate, the app shows only the target, because it cannot read sensors yet.
- **Light or dark.** **Settings → Appearance** has **Auto**, **Light** and **Dark**.
- **The food diary**, also without a connection, and meals from photos or a description.
- **Check, crop and share activities.**
- **Suggest photos** that you took during an activity. The Android app suggests only the photos and videos of the camera.
- **Friends:** make a code, or add a friend from their code.
- **Widgets** for the Home Screen: the calories and water of today, and the totals of the week by sport.
- **Export logs** in Settings.

### What it does not have yet
- Bluetooth sensors.
- Health data from other apps (Health Connect).
- The verdict on your last weigh-in.
- A Wear OS app for a watch.

The table in [android/README.md](../android/README.md#compared-with-the-iphone-app) compares the two apps.
