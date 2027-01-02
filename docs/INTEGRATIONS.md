# Integrations

[← Headwind](../README.md)

## Garmin Connect

**Connect.** Connect in the setup wizard or in **Settings → Garmin**. If Garmin asks for an MFA code, enter it in the browser.

**What syncs.** Two types of data sync:

- **Activities.** Headwind downloads them as FIT files, and uses the Garmin activity id and the start time to prevent duplicates.
- **Daily health**: resting HR, HRV, sleep and its stages, body battery, steps and weigh-ins. If your watch measures them, also the breathing rate, blood oxygen and skin temperature of the night.

**Activity types.** All activity types come in:

- Mountain bike, gravel and e-bike rides keep their kind.
- Strength, yoga and HIIT come in as their own sports.
- Pilates, breathwork and similar types come in as Other workouts, without a track.
- Activities that you typed into Garmin Connect come in from the activity list of Garmin, and the activity page shows that you typed them in. If there is also a recording of the same session, Headwind keeps the recording.
- If the file of such an activity is empty, Headwind uses the distance and time from the list. The daily Garmin check marks the typed-in activities that an older version imported. If an activity has no distance and no time, the check adds the values from Garmin.

**Incorrect types.** **Settings → Garmin → Check activity types with Garmin** corrects activities that an older version saved with the wrong sport. The page tells you the effect of each change. For each activity, you can change it, keep it (Headwind does not suggest it again) or decide later. Headwind also makes this list automatically when it starts, from the last type that Garmin gave each activity. The dashboard tells you if there are activities to review. A different name for the same sport is not in the list. For example, "Stand Up Paddling" and "Nordic Ski" in Strava are the same as the paddle and ski types in Garmin.

**Cropped activities.** If you crop an activity in Garmin Connect, it comes in cropped. The file from Garmin contains the full recording, so Headwind cuts the track to the part that Garmin kept. It uses the distance, moving time, climb and calories from Garmin. An older version imported such activities in full. The daily check finds each of these one time, and offers it under **To review** with the other re-imports.

**Failed downloads.** Each sync examines the most recent day again, and does not continue past a failed download. Thus Headwind does not skip an activity without a message.

**Your password.** Headwind does not keep your Garmin password. It keeps the sign-in tokens from Garmin in `garmin_tokens`, and they renew automatically. Only the user of Headwind can read them, and the key adjacent to the database encrypts them.

If you change your Garmin password or sign out of all devices, Garmin can refuse the tokens. The sync then stops, and these places ask you to **Sign in again**:

- **Settings → Garmin**
- **Settings → Status and logs**
- the bar at the top of each page, after three failed syncs.

**Sign out** deletes the tokens. If you sign in to a different Garmin account, its tokens replace the old tokens. If you upgrade from a version that kept the password, the next sync replaces the password with tokens and deletes it from the database.

**Courses from Garmin.** On the **Routes** page, **From Garmin** lists the courses that you made in Garmin Connect. It shows the sport, distance, climb and date of each course, and marks the courses that are already here.

1. Find the courses with the search box.
2. Select the courses that you want, or use **Select all shown**.

Headwind imports them as routes, with their heights and sport. The import runs in the background, and the page shows its progress. Headwind never imports a course twice.

**Courses to Garmin.** **Send to Garmin** on the page of a route makes the route a course in Garmin Connect. If you send it again, it replaces that course. You cannot send a route back if it came from Garmin. The **From Garmin** list shows a course that you sent as already here.

**Changes in Garmin after the import.** If you delete, rename or crop an activity in Garmin Connect, or change its sport, Headwind does not change its copy automatically. Instead, while activity sync is on, it does a check one time each day:

- It compares the last 90 days in Garmin with the imported activities. Each day it also goes a small step further back.
- It lists the changes under **Activities → To review** and on the page of the activity.
- You can keep the activity as it is here, or accept the change from Garmin: delete it here also, or use the name or sport from Garmin.
- A cropped activity is with the other re-imports.

**Check now** on that page starts the check immediately. The same check also corrects activities that an older Headwind saved with incorrect times for the GPS points. It reads them again from Garmin, so that segments can time them and Headwind can find other copies of them. If only the values of a sensor do not agree with the times, such as the heart rate, it corrects only those values. While there are such activities, a notice shows their number, and **To review** has a **Full re-sync** button to correct them all immediately.

**Full re-sync** (**Settings → Garmin**) compares all activities with your full Garmin history at one time. It has two more lists:

- "In Garmin, not here" shows the Garmin activities that are not in Headwind. You can import each one or ignore it.
- "Deleted here, still in Garmin" shows the activities that you deleted here, with **Bring back**. If the activity is still in Recently deleted, it comes back as it was here, and not as it is in Garmin.

Each name opens the activity in Garmin Connect, so that you can examine it before you decide.

**Gear.** Select **Use gear from Garmin Connect** to put activities on the bike or shoes that Garmin shows. This setting is off by default, and while it is off, Headwind does not ask Garmin about gear. See [the gear guide](GEAR.md#7-gear-from-garmin-connect).

## Home Assistant / MQTT

**Set up the sensors.** Enter your broker in **Settings → Home Assistant**, under **Sensors out (MQTT)**. Headwind publishes retained **auto-discovery** configuration, so the sensors show in Home Assistant without YAML. The sensors include:

- lifetime ride totals and the details of the last ride
- recovery metrics
- calories eaten and remaining, macros and hydration
- weight.

Headwind publishes the state when an event occurs, and also at regular intervals.

**Week sensors.** The week sensors (`week_activities`, `week_ride_distance_mi` and the others) count the week as you set it under **Settings → Display**. Their names tell you which method they use: "Activities Past 7 Days" or "Activities This Week". Their entity ids never change, so your automations continue to work when you change the setting.

**TLS.** Select **Use TLS** so that the username and password of the broker do not go across the network as plain text. The port then changes to 8883, which brokers usually use for TLS. If the broker has a self-signed certificate, enter the path of the CA certificate that signed it. The path is on the server. In Docker, put the file in the data volume, for example `/data/mqtt-ca.crt`. If the path is blank, Headwind uses the certificates of the system. **Test connection** tells you if Headwind cannot verify the certificate. The publisher uses TLS, and so does the listener for the water button in Home Assistant.

**Goals.** Each goal has one entity, `goal_<id>`. Its state is the quantity that you did this week, month or year. Its attributes are the target, the percentage, whether you are ahead of an even pace, the remaining quantity and the remaining days.

**Challenges.** Each current challenge that you are in has three entities:

- `challenge_<id>_place`: your place, with the position of each athlete as an attribute.
- `challenge_<id>_total`: your distance, climb, time or count, your points in a segment race, or your distance along a trail in miles.
- `challenge_<id>_leader`: the name of the leader. If athletes are tied for the first place, it has all their names, and the attribute `tied` is true. In a challenge with a target, the leader is the first athlete to reach the target.

The entities appear when you set a goal or when a challenge starts. Headwind removes them in these conditions:

- You delete the goal.
- The challenge ends, or you leave it.
- You turn off the Goals or Challenges feature.

Headwind also sends a message when you reach a goal, when a friend goes ahead of you, and when a person finishes a trail. These messages use the same topic as the message for a new activity, with `kind` set to `goal` or `challenge`. Thus the automation that sends the new-activity message to your phone also sends these.

**Units.** Headwind always publishes distances, climbs and speeds in mi, ft and mph, so that their ids and history never change. Each sensor tells Home Assistant if it is a distance or a speed. To see a sensor in km, m or km/h, select the unit in the settings of the entity in Home Assistant.

**History.** Each number sensor has a unit (counts also: rides, activities, badges, steps) or is marked as a measurement. Thus Home Assistant shows its history as a line graph and keeps long-term statistics for it. The sensors of challenges are different, as described below. Text sensors, such as the name of the last activity, stay as text. If Headwind does not have a value, the sensor shows as unknown.

**Challenges have no long-term statistics.** A challenge ends, and Headwind then removes its entities. Home Assistant would keep the statistics, and show an error for each one. Thus Home Assistant keeps only its usual history for them, which is 10 days if you did not change it. It shows your place as a bar of values, and not as a line graph. The Challenges page in Headwind keeps the result.

A challenge that an older version of Headwind already sent to Home Assistant keeps its statistics until it ends. Then delete them as below.

**Old statistics.** When Headwind removes the entity of a goal, or of a challenge from an older version, Home Assistant keeps its long-term statistics. It then shows an error for each one in **Developer tools → Statistics**. Headwind can delete these statistics: open **Settings → Home Assistant → Old statistics**.

- **Find old statistics** lists the statistics of old goals and challenges that have no entity in Home Assistant. Clear the ones that you want to keep, then select **Delete the selected statistics**. You cannot undo this.
- **Delete them automatically when a goal or a challenge goes** is off at first. It deletes the statistics some minutes after you delete a goal or leave a challenge, or after a challenge ends. It does not delete statistics from before you installed this version. Use the list for these.
- If you turn off the Goals or Challenges feature, the automatic setting deletes nothing, because the entities can come back.
- This needs the connection to Home Assistant (**Settings → Home Assistant → Connection**), with a token from an administrator account. MQTT cannot delete statistics.
- Read the list before you delete. With the prefix `bike_tracker`, Headwind finds old entities by their names. If you have a second Headwind, some can be from that one.

**The prefix.** Each topic and entity id starts with the prefix of this Headwind, for example `sensor.headwind_sam_total_rides`. **Settings → Home Assistant** shows the prefix.

- Headwind selects the prefix when you save a broker for the first time. It uses your first name (`headwind_sam`). If it cannot use your name, the prefix is `headwind_` and some random letters.
- If your installation had a broker before this function existed, it keeps `bike_tracker`. Its entities, dashboards and automations do not change.
- The prefix does not change when you change your name.
- You can change the prefix on that page. Home Assistant then removes the old entities and makes new ones with the new prefix. You must then use the new entity ids in your dashboards, cards and automations.
- `HEADWIND_MQTT_PREFIX` in the environment replaces the prefix in Settings.

**Two Headwinds on one broker** must have different prefixes. If they do not, each one overwrites the sensors of the other. Each Headwind claims its prefix on the broker with a retained `<prefix>/instance` message.

- If you set a new prefix that a different Headwind uses, Headwind adds a short random ending, and Save tells you.
- If a different Headwind uses the prefix that this one already has, **Save** and **Test connection** give a warning. This can occur with two older installations that both use `bike_tracker`. Give one of them a different prefix.
- If the other Headwind is this one before you moved it to a new server, select **Take it over** and save.

**Data from Home Assistant.** A separate connection (**Settings → Home Assistant → Connection**) lets Headwind read entities with a long-lived token. Select the entities under these headings:

- **Health readings from Home Assistant**: weight, body fat and other figures from a smart scale, resting heart rate, and steps.
- **Current weather**.

**Maps and tables.** Headwind also publishes attribute sensors, with which a dashboard can draw a map and a segment table. They contain the route of the latest ride, the segments that it crossed, and your run stats. The run stats are the best times, totals, weekly distance, and the latest run with its route.

**Examples.** [`docs/ha`](ha) has an example dashboard with Today, Body, Running and Riding tabs. The scripts that build the example dashboard and automations are also in [`docs/ha`](ha).

## AI coaching

**Set up.** In **Settings → AI**, select OpenAI or Claude, paste your key and select a model. As an alternative, select a local **Ollama**, with its URL and model. Headwind sends no data to an AI until you do this.

**The AI Coach page.** Open **Training** in the sidebar and select **AI Coach**. If Training is off, **AI Coach** is in the sidebar.

**Personality and goals.** Select a coaching personality and add your own goals. The model also gets your recent history and the other times that you did the same route, so it can tell you if you improve.

**Sports.** The coach can analyse all sports. It compares a run with your other runs, a swim with your swims, and so on. It uses all earlier recorded activities, also those that it did not analyse. Thus the first analysis already includes your history. The coach also gets a list of all your other training in the 30 days before the activity. For example, a hard run on the day before can explain tired legs on a ride.

**Progress by month** is under **Coaching Goals** on the AI Coach page. For the sport, the coach gets the average speed or pace, power and heart rate of each month, until the month of the activity. It uses these figures to read the overall trend. Select one of these:

- **The last 6 months** (the default).
- **The last 12 months**.
- **Since my comeback on…** and a date. The coach then compares you with your progress since that date, and not with your old best results.
- **Off**.

**Earlier verdicts.** The coach also gets one line for each of its verdicts on the last three activities of the same sport that it analysed. Thus it can continue a subject that it mentioned before, such as a heart rate drift or a question about pace.

**Analyse New Activities** (on the AI Coach page, off by default) writes the notes for each new activity when it arrives from Garmin, the phone or an import. Select the sports there: **Every sport**, families such as Rides or Runs, or single sports. Then, for example, you do not pay for an API call for each daily walk. Headwind analyses only activities from the last 3 days, so an import of your history does not cause a large cost. You can also limit **Bulk Analysis** to one sport.

**Costs.** You pay the price that your provider sets. Headwind sends summaries of activities, and not the raw GPS data.

**Nutrition.** The optional estimate from a food photo and the screenshot import in the nutrition tracker use the same key.

## Friends (peer-to-peer)
Each Headwind is for one person. Two people connect their Headwinds as friends, in different countries or in the same house ([A Headwind for a second person](INSTALL.md#a-headwind-for-a-second-person)).

1. **Make a code.** On each instance, open **Friends**, enter the name of the other person, select what they can see and press **Create Code**. In the iPhone or Android app, use Settings → **Share with a friend**. Headwind shows a QR code and a code that starts with `hwfc_`, one time only.
   - The code works one time, for 15 minutes. After that, a photo or screenshot of it has no use.
   - Send the code privately. Until your friend uses it, any person who has the code can use it.
   - If the code expires or you lose it, use **New code** adjacent to the name of your friend under **Who Can Read Your Feed**. The phone apps also have **New code**, after the code expires. The new code shares the same data.
2. **Use the code.** The other person scans the QR code with the Headwind app for iPhone or Android (Settings → **Add a friend**). The camera app of a phone only shows the text of the code. As an alternative, they use **Friends → Add a Friend** on their Headwind, and paste the code or select **Scan QR code**. The browser permits the camera only on an https address. If your friend has an older Headwind that shares more than one athlete, you must select which athlete to follow.

   The code contains your address. This is the address in **Settings → Address and login**, if it is https. If not, it is the address that your browser used. If that is an address on your home network, the page gives a warning, because the server of a friend in a different place cannot connect to it. Set the outside address first. A second Headwind on your own network can connect to the address of the machine, but not to `localhost`.
3. **Sync.** The activities and segments of your friend come into your database. Segments that you both have show on shared leaderboards, and you can show their activities on the heatmap. Headwind does not send data from inside your [privacy zones](PRIVACY-AND-SECURITY.md#privacy-zones), and does not send your private segments.
4. **Race.** Start a **challenge** on the **Challenges** page and invite your friends. They get the invitation on the feed. If your Headwind can connect to theirs, it arrives in seconds.
5. **Link with a person in the same challenge.** In the challenge of a friend, **Also in it** lists the people with whom you are not linked. **Ask to link** makes a code for that person and sends it through the friend who started the challenge. The code gives no access until the person agrees.
   - The bar at the top of their pages tells them that you asked. Their Challenges and Friends pages show the request with your address.
   - **Link** sends their code directly to your Headwind. Each Headwind then adds the other as a friend who shares activities and segments.
   - **No thanks** tells your Headwind, which deletes the code.
   - You can **Withdraw** a request until the person answers.
   - You both need an https outside address. All three Headwinds need this version, because an older version cannot send a request on.
6. **Suggest a change.** To ask for a change to the challenge of a friend, press **Suggest a change**. You must be in the challenge. Your Headwind sends the suggestion to `POST /api/challenge-suggestion` on theirs, with the code that they gave you. If there is no connection, the suggestion stays on your feed until it arrives. Their feed tells you the answer.
7. **Invite friends to the challenge of a friend.** If the starter of the challenge permits it, **Invite friends** invites your friends. Your Headwind registers each invitation with the Headwind of the starter (`POST /api/challenge-invite`). Your feed then sends the invitation to the friend.
   - If this friend is not linked with the starter, their answer comes back to your Headwind. Your feed then sends it to the Headwind of the starter. The answer of the starter goes directly to your friend.
   - Your friend and the starter both need an https outside address.
   - See [who learns what](PRIVACY-AND-SECURITY.md#when-a-friend-invites-a-friend-to-a-challenge).

**Paused codes.** A code shares only your own activities. If a Headwind had more than one athlete before, some codes possibly shared only a different athlete, or nobody. Such a code is **paused**: it shares nothing, and the Friends page tells you. The Headwind of the friend keeps the data that it had and gets no new data. **Share mine** makes the code share your activities from that time. As an alternative, revoke the code. To share again, the other athlete must move to a different Headwind and link with the friend from there. Use the notice on your **Profile** ([Moving an athlete to a Headwind of their own](MOVING.md#moving-an-athlete-to-a-headwind-of-their-own)).

**An older Headwind cannot use a one-time code.** It shows "That isn't a friend code from Headwind". It shares nothing, and the code stays unused. Ask your friend to update, then make a new code. If they cannot update:

1. Open **Does their Headwind say that it is not a friend code?** under the code.
2. Press **Make a token instead**.
3. Send your friend the address and the feed token. They work until you revoke the token.

A code from an older Headwind works in this one, and friends who are already linked stay linked. To make a code in the iPhone app, you need version 0.3.0 (14) or later of the app. An older version can still add a friend, because its Headwind does the exchange.

**Problems with a code:**

- **There was no answer.** Your friend can try the same code again. For one day, it works from the Headwind that used it, and from no other.
- **The code was already used, but not by your friend.** A different person has the code. Press **Revoke** adjacent to it, and make a new one.

**A new address or token.** If a friend moves their Headwind or sends you a new token, press **Edit** adjacent to their name on **Friends**. Paste their new code, or change the address or token. Headwind tests the new connection before it saves it. The activities, segments and challenges of the friend stay.

**How the exchange works.** A one-time code contains your address and an invite. The Headwind of your friend sends the invite to `POST /api/friend-code` on yours, together with its own secret. It gets the feed token in the answer. Codes that are incorrect, used, expired or revoked all get the same `403`. More than 20 tries in one minute from one address get `429`.

**How the sync works.** Each Headwind pulls the data through HTTP(S). The Headwind of your friend reads yours at `GET /api/feed`, with the token in the `X-Feed-Token` header.

When there is a change that your friend waits for, your Headwind sends `POST /api/nudge` to theirs. The request has the code that they gave you and an empty JSON body (`{}`). It only means "sync me now". The possible answers are:

| Answer | Meaning |
|---|---|
| `200` | Their Headwind puts its usual sync of you in the queue. |
| `403` | The code is not active. |
| `429` | There were more than 6 syncs in 10 minutes. |
| `404` | The version of their Headwind does not have this function. |

For all these answers, the next timed sync gets the change.

**Photos.** If **Photos** is on for a code, the feed lists the photos of each activity: id, caption and place on the map. It does this only for a Headwind that asks with `photos=1`, and an older version never asks. The pictures are at `GET /api/feed-photo/<id>` (the thumbnail, or `?size=full`), with the same header.

**Addresses.** The URL of a friend must start with `http://` or `https://`. Headwind refuses a redirect to a different host, so that a friend cannot send your token to a different place. Use HTTPS across the internet.

## Notifications

**Through Home Assistant.** Headwind sends each message on one MQTT topic, `<prefix>/new_ride`. The prefix is in **Settings → Home Assistant**, and the automation for a second Headwind needs the prefix of that Headwind. The message has a `title`, a `message`, a `url` to the page, the athlete (`rider`) and a `kind`. Make a Home Assistant automation that starts on this topic and sends the message to your phone through the companion app. [`docs/ha`](ha) does not have an example yet.

These messages go to Home Assistant:

- a new activity that synced
- a part or an item of kit that is almost due, due or overdue
- a goal that you reached, the first time in each week, month or year
- a friend who goes ahead of you in a total or trail challenge
- a person who finishes a trail challenge
- a friend who suggests a change to a challenge that you started
- a friend who invites you to a challenge that a different person started
- a person who asks to join your challenge after an invitation from a friend
- an automatic change to your training plan (`kind` is `training`), if you turned this on.

**Through ntfy.** Headwind can also send messages through [ntfy](https://ntfy.sh), without Home Assistant. They go to the ntfy app on your phone or to a browser.

1. Under **Settings → Notifications and email**, enter the address of a topic. Use `https://ntfy.sh/` and a name that is difficult to guess, because any person who knows the name of a topic on ntfy.sh can read it. As an alternative, use a topic on your own ntfy server.
2. If the topic needs an access token, enter it. Headwind encrypts it, as it does the other keys.
3. Press **Send a test notification**. This tests the values before you save them.
4. Save, then subscribe to the same topic in the ntfy app.

ntfy gets all the messages above, except the new activity. It also gets these:

- a new leader on a segment of a segment race
- a backup or a copy for troubleshooting that is ready
- the notes of the AI coach on a new activity, if it analyses new activities.

**In Headwind.** The bar at the top of the pages also shows these events: goals that you reached, friends who go ahead of you, finished trails, new leaders in segment races, and automatic changes to your training plan. They stay on the News page for 90 days. You do not need to set up Home Assistant or ntfy for this.
