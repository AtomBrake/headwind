# Privacy and security

[← Headwind](../README.md)

## Privacy

**The data that leaves your machine** goes only to the services that you configure and to the public APIs below:

| Service | Purpose | What Headwind sends |
|---|---|---|
| Garmin Connect | Activity and health sync | Your login (to Garmin), and requests for your own data |
| Open-Meteo | Weather, heights for routes, and climb checks against the map | Weather: the date of an activity, and its start point rounded to approximately 1 km. Headwind also sends this when the activity starts in a privacy zone. Routes: the points of a drawn route, when you export it as GPX or send it to Garmin. Also one point approximately each 90 m along a saved route without heights, and none inside your privacy zones. Headwind sends these when you press **Calculate the climb**, or automatically if the climb checks are on. If the source is **On this server**, or the terrain of the route is already there, Open-Meteo gets no points of a route. Climbs: one point approximately each 90 m along each track, and none inside your privacy zones. Headwind sends these only when **Settings → Maps and climbs → Check climbs against the map** is on. |
| Amazon Web Services (`copernicus-dem-30m.s3.amazonaws.com`) | The terrain data of Copernicus, if you select **On this server** as the source for the climb checks | Requests for squares of 1° that contain your activities, or your saved routes without heights. Amazon sees the approximate areas, but no tracks or points. |
| BRouter (`brouter.de`) | The map files of the route planner, when you press **Download the map** or **Update the map** | Requests for squares of 5° that contain your route. brouter.de sees the approximate area, but no route. Your own BRouter container finds the routes. |
| Met Office (`weather.metoffice.gov.uk`) | The list of named storms, one time each week (**Settings → Status and logs → Named storms**) | A request for its UK Storm Centre page |
| GitHub (`raw.githubusercontent.com`) | New routes and segments for the Zwift page, one time each week (**Settings → Status and logs → Zwift routes**). It does this only if the Zwift page is on and you have activities in Zwift. | A request for the list of routes in the repository of Headwind. It contains nothing about you or your data, but GitHub sees the IP address of the server. |
| Open Food Facts | Food search and barcodes | The barcode or the search text |
| The CDN of Zwift (`cdn.zwift.com`) | The map of a Zwift world. The server downloads it the first time that Headwind draws it. | A request for the map image |
| Map tile hosts: Esri, OpenTopoMap, CyclOSM (OpenStreetMap France), Waymarked Trails, and Thunderforest or Ordnance Survey if you save a key | Map tiles in your browser, for the map type that you select. For the HD export of the heatmap, the server downloads the tiles of the screen (but the Thunderforest tiles come directly from your browser). When you save under **Settings → Maps and climbs → Extra map types**, the server downloads one tile of London for each key, as a test. | Normal tile requests, which show the IP address of your browser, or of the server for an export. Requests to Thunderforest or OS also contain your key. |
| GitHub (`api.github.com`) | The update check, one time each day and when you press **Check for update** (**Settings → Updates**). **Check every day** turns the daily check off. | A request for the published releases of this project. On the Dev channel, a request for the last `:dev` image build and a comparison with your commit. The requests contain nothing about you or your data, but GitHub sees the IP address of the server. |
| The website of an event, if you give its address when you make a training plan | The text about the event, for the plan | A request for that one page. The website sees the IP address of the server. |
| Your AI provider (if configured) | Coaching, training plans, and food from photos and text | See [What the AI provider gets](#what-the-ai-provider-gets). With Ollama, this goes only to the Ollama server that you set. |
| Your MQTT broker / Home Assistant (if configured) | Automation | Sensor values and notifications |
| Nominatim: the server of OpenStreetMap, your own server, or none (**Settings → Maps and climbs → Place search**) | The search for a place name that you type in a "near" box, such as the box in the race picker | The text that you typed. The request comes from the server. |
| Your ntfy topic (if configured) | Notifications | The title and text of each notification, and a link to the page on your outside address |
| Your mail server (if configured) | Live tracking links and safety alerts, by email to your contacts | The email, with the link and the address of the contact. An alert also tells the contact how long you did not move, since when, and the battery level of the phone. |
| Apple Maps | The maps in the iPhone and Watch apps | The app asks Apple for the map of the area on the screen. Apple sees the IP address of the phone or watch. |
| CyclOSM (OpenStreetMap France) | The maps in the Android app | Normal tile requests, which show the IP address of the phone |
| Linked friends (if configured) | P2P sync | The data in [What linked friends get](#what-linked-friends-get) |

**Headwind sends no other data.** It sends no usage data, installation messages or analytics to its developers or to other people.

**Climb checks against the map** are off until you turn them on. **Check** under **To review** then sends Open-Meteo one point approximately each 90 m along each activity with a GPS track. It does not send points inside your privacy zones. The limit is 500 requests each day, with a maximum of 100 points in each. Headwind changes an activity only when you select the heights of the ground for it. It keeps the recorded data, so you can go back to it.

### What the AI provider gets

Headwind sends data to an AI provider only if you set one in **Settings → AI**.

- **Coaching** sends text about the activity and your training before it:
  - your name, and the goals that you wrote for the coach
  - the name, date, figures, description, notes and weather of the activity
  - the names, dates and figures of your other recent activities, and the names and times of the segments
  - your sleep, resting heart rate, HRV, steps and other recovery data of the days before it, while **Recovery** is on.
- **A training plan** sends your goal, the options, and a summary: your hours and load of the last six weeks, your thresholds, your best run times and your body weight. If you have a routine from the Workout builder, it also sends its days and minutes. If you select **Strength**, it sends the exercises that agree with that routine. When the AI continues a plan or writes it again after a break, Headwind also sends the outline of the plan, and the planned workouts with what you did. If you turn on **Write the plan again after a break** on the Training page, Headwind sends this without a question after a break. This is off at first.
- **A training plan for an event** also sends the event as you see it on the page **Your event**: its name, date, sport, figures, climbs, and your text about the terrain. The AI gets this again each time that it changes or continues the plan. Headwind asks you before it sends each of these, and sends them one time, for the first draft:
  - **The line of the route:** a maximum of 200 points with their location and height. Points in your privacy zones are not in it.
  - **The text of the website.** You can read and change it first.
- **The Workout builder** sends nothing, unless you select **Ask the AI**. It then sends:
  - your answers (goals, experience, days and minutes), your words, and the exercises that agree with your equipment and the parts of your body that you protect
  - the names of the last workouts of your routine, if you did them, and if they were too easy or too hard
  - how often you did each other sport in the last six weeks, and the weekdays of your hard planned workouts
  - your week of exercises, if you ask for a change.
- **Food** sends the photos, screenshots and text that you submit.

Headwind does not send the tracks of your activities, maps or coordinates to the provider. The only exception is the line of an event route, if you permit it. But the name of an activity or a segment, your notes and a photo can show a place or a person.

### What linked friends get

A linked friend gets the activities and segments that you select to share, and the challenges that you send. For a trail challenge, this includes its line and the activities that you left out of it. In some conditions, a friend gets more data:

- **The friend who started a challenge that you are in** gets each change that you suggest: the name, dates, sports and target. For a segment race, this includes the segments, with the line of each segment that you want to add. Headwind never sends a private segment, or a segment that starts or ends in a privacy zone.
- **Each linked friend** gets a random ID of your Headwind, thus their Headwind knows if they add you two times. The ID stays the same when your address changes. It contains no data about you.
- **A friend whose code has Photos on** gets the photos on the activities that they can see, with the captions and the places on the map.
- **A friend whose code has Out now on** gets the sport, the start time and the link while a live tracking link is on.
- **The people in a challenge that you started** get the names of the others in it, and the link requests that they send to each other.
- **The starter of a challenge to which you invite a friend** gets the name of that friend and their request to join. The friend gets the challenge and the name of the starter ([who learns what](#when-a-friend-invites-a-friend-to-a-challenge)).
- **A friend who waits for a change** gets a request to sync with you immediately. The request does not tell what changed.

### Privacy zones

**Settings → Privacy and sharing → Privacy zones** removes places such as your home or work from the data that you share. To add a zone:

1. Click the map at the correct place. As an alternative, paste its latitude and longitude, or select one of the places where your activities start most frequently.
2. Select the size of the zone, from 200 m to 1.6 km.

Headwind does not send data from inside a zone to these places:

- **The Headwinds of friends.** Headwind removes the positions, heart rate, power and other data that you recorded in the zone. The start point becomes the first point outside the zone. Headwind does not share a segment that starts or ends in a zone. It does not send a trail challenge that goes into a zone to a friend who is not in it yet. For photos, see below.
- **A live tracking link**: its track, your position, and the route that it follows.
- **A link that you share** to a route or an activity: its line, heights, distance and climb, and its GPX file. This includes links that you sent before you made the zone.
- **A file of your segments.** Headwind leaves out each segment that goes into a zone at any point. To include such a segment, select **Include** under the list.
- **Home Assistant**: the tracks of the latest ride and run.
- **The HD image of the heatmap.**

**Photos in a zone.** Headwind does not send a photo if it knows that you took it in a zone. It knows this from the pin of the photo, from the time of the photo, or because the full activity is in the zone. A photo from a Strava export can have no place and no time. Headwind cannot know where you took it, so it sends the photo to a code with **Photos** on. To prevent this, delete the photo, or pin it on the map where you took it.

**The shape of a zone.** Your own pages still show each full track. When you make a zone, Headwind moves it by a random quantity. The zone hides a minimum of the size that you selected on all sides, and more on one side. Thus the cut ends of many tracks do not make a circle around your door.

**Changes to a zone.** When you add, remove or change the size of a zone, Headwind sends the activities near it to friends again, with the new cut.

**The copy for troubleshooting** (**Settings → Status and logs**) does not contain your zones. If you keep the GPS data in the copy, Headwind cuts the zones out of all the data in it. This includes the tracks and readings inside a zone, start points, laps, planned routes, segments that go inside, and the other copies of an activity.

### A file of your segments

**Export or import** on the Segments page makes a file that any person can read. After you send the file, you cannot get it back. The file contains the names, kinds, lines, lengths and climbs of your own segments. It does not contain times, dates, activities, ids or your name.

Headwind does not change the names that you gave the segments. Make sure that no name contains a person or a place that you want to keep private. Private segments, and segments that go into a privacy zone, are in the file only if you select them. If you have no zones, Headwind gives no warning.

When you import a file, Headwind first checks its size and version, and the position, line and length of each segment. It leaves out the segments that fail the check, and the page tells you why.

### Shared links

**Share** on the page of a route or an activity, or in the phone apps, makes a link. Any person who has the link can open it without a login.

- **The link shows** the line on a map, the distance, climb and heights, the name that you gave the link, and a GPX file of the same data.
- **The link does not show** the date, times, speed, heart rate, photos, notes, sport or name of the activity, or who you are. But the link contains the address of your Headwind.
- **Headwind removes some of the points.** A recording has one point each second, so the distances between the points would show your speed.

Headwind cuts out your privacy zones each time that a person opens the link. If you have no zones, the link shows the full line, with its start and finish. The Share dialog tells you this.

You can turn off a link at any time, on the same page or under **Settings → Privacy and sharing → Shared links**. You can also set an expiry when you make it. A link that ended looks the same as a link that never existed. A person who downloaded the GPX file keeps the file. The map tiles come from Esri, which sees the IP address of the viewer, as it does for other maps.

### When a friend invites a friend to a challenge

In this example, Alice starts a challenge with **Friends can invite others** on. Sam is in the challenge and invites Carol. Carol is not linked with Alice.

| When | Who learns what |
| --- | --- |
| Sam invites Carol | Alice learns that Sam invited Carol, with the name that the Headwind of Sam has for Carol. Carol learns the challenge, that Sam sends the invitation, and that Alice started the challenge. Alice and Carol do not get the address of each other. |
| Carol accepts. Headwind first tells Carol that this links Carol with Alice. | Alice gets the address of Carol from the Headwind of Sam, which already had it. The code that comes with it gives no access. |
| Alice says yes | Carol gets the address of Alice and a code, directly from the Headwind of Alice. The Headwind of Carol sends a new code back in the same way. Thus no active code goes through the Headwind of Sam. After that, Alice and Carol share the same data as other friends. |
| Alice says no, or does not answer | Carol learns that Alice said no, or that there is no answer yet. Carol never gets the address of Alice. Sam learns only that Carol does not join. |

If Carol and Alice are already linked, the answer of Carol goes directly to Alice, and only the challenge changes. The Headwind of Carol knows about this link from a scrambled list, which the Headwind of Alice sends with the invitation. Other people cannot use the list to find who the friends of Alice are, or how many there are.

You must trust the friend who makes the introduction. The Headwind of Sam sends the request, so a dishonest Sam could send it to a person who pretends to be Alice. The Friends page shows the address of each person with whom you are linked.

## Security notes

This section describes how Headwind protects your data now. [Security design](SECURITY-DESIGN.md) has the details for developers. The [CHANGELOG](../CHANGELOG.md) tells you when each part changed. To report a vulnerability, follow the [security policy](../SECURITY.md).

**Sign-in and requests**

- **There are no default credentials.** Headwind refuses placeholder logins. Each installation generates a random key and password. The generated password is only for the first sign-in: you must replace it.
- **Sign-in has limits.** It locks after 8 failures from one address, or 30 from all addresses together, in 5 minutes. A browser that signed in before has its own limit of 8, so a stranger cannot keep you out.
- **Sign-in can ask for a code** from an authenticator app after the password (**Settings → Address and login → Sign-in with a code**). You also get 10 recovery codes, and each works one time. The phone apps do not ask for a code, because each has its own token.
- **The server ends a sign-in** when you sign out, 30 days after the last use, and 90 days after the sign-in. A copy of the cookie then has no effect. A new username or password ends all the other sessions.
- **Settings shows the browsers that are signed in**, and you can sign out each one.
- **Headwind asks for your password again** before it pairs a phone, makes a backup token, puts the secrets key in a backup, or changes the sign-in with a code. It does not ask again for 10 minutes.
- **A phone gets access only after you allow it.** The QR code on the Phones page contains a code that works for one phone, for 5 minutes. The app and the page show the same number, so you know that it is your phone. A photo of the code gives no access. A token for an older app is different: any person who sees it can use it until you revoke the phone.
- **Scripts of a page cannot read the login cookie.** After a sign-in through HTTPS, the browser sends the cookie only through HTTPS. With `SESSION_COOKIE_SECURE=true`, sign-in through plain HTTP is not possible ([Configuration](CONFIGURATION.md)).
- **Browsers keep no copy of your pages** in their cache.
- **The log shows sign-ins, refused sign-ins, and the tokens that you make or revoke** (**Settings → Status and logs**). It never contains a password, a code or a token.
- **Headwind refuses changes that come from a different site**, and a sign-in sends you only to a page of your own Headwind.
- **Headwind accepts `X-Forwarded-*` headers only from a trusted proxy.** If you do not set `TRUSTED_PROXIES`, it trusts all private addresses ([Trusted proxies](CONFIGURATION.md#trusted-proxies)).

**Files and data from other people**

- **Restore is safe.** An upload cannot select its path. Archives have a list of permitted contents and size limits. Headwind asks for your password, checks the integrity of the data, and replaces the database in one atomic step. It removes code that is not its own from the database of a backup.
- **Headwind escapes or validates stored content**: the names of rides, friends and segments, and the route shapes from friends. It refuses an avatar that is not an image that it can decode.
- **Imports, archives, requests and the feeds of friends have size limits.** A request to a page without a login, such as the sign-in page or the feed for friends, can have a maximum of 1 MB. Headwind follows a redirect from a friend only to the same host. It keeps a value from a friend only if the value has the correct type and is possible. A server that sends its data too slowly is disconnected.
- **Headwind refuses pictures larger than 50 megapixels** before it decodes them (activity, gear, avatar and food photos). Thus one upload cannot use half a gigabyte of memory.

**Passwords and secrets**

- **Headwind encrypts the saved secrets** in the database: the AI and map keys, the Home Assistant and ntfy tokens, the passwords of the MQTT broker and the mail server, the feed tokens of friends and the Garmin sign-in. The key (`.secrets_key`) is adjacent to the database. Thus a copy of the database alone does not show the secrets, but a copy of the full data folder does. Headwind does not encrypt the other data in the database. The Settings pages never show a saved secret again.
- **Headwind does not keep the Garmin password.** It keeps only the sign-in tokens from Garmin.
- **Headwind keeps the login password as a hash** (scrypt, in `.admin_login`) and never writes it to `.env`. A new password must have a minimum of 10 characters. Headwind refuses the passwords that many people use. It compares yours with a list in the app, and sends it nowhere. If an older version saved a password as plain text, Headwind changes it to a hash at the next start.

**Friends**

- **Each friend has a different feed token.** A token shares only your data, and only the items that you selected for it. Headwind sends it only in a header.
- **A token for a link request gives no access** until the person accepts the request. The Headwind of a friend sends a request on only between people in a challenge that it started. The limit is 10 requests at a time from one friend. It shows the name that it has for the person who asks.
- **The code of a friend works one time, for 15 minutes.**
  - The code and its QR code contain an invite, and not the feed token. Your Headwind keeps only the hash of the invite.
  - The Headwind of your friend exchanges the invite for the token (`POST /api/friend-code`). After the code is used or expires, a photo or screenshot of it gives no access.
  - Until then, any person who has the code can use it, so send it privately.
  - If the answer is lost, only the Headwind that used the code can ask again, for one day, with its own secret.
  - An incorrect, used, expired or revoked code always gets the same answer. One address can try 20 times each minute in each web process (there are two, if you do not change `WEB_WORKERS`).
  - Headwind shows a feed token only if you press **Make a token instead**, for a friend whose Headwind is too old for codes.
  - Older codes, and codes from an older Headwind, contain the token and work until you revoke it. The codes that challenges send between Headwinds never give access to your data. They can only carry the answer, and a person who agrees then gets a new token.
- **A friend can suggest a change to a challenge that you started** (`POST /api/challenge-suggestion`, or on their feed). The change has no effect until you accept it.
  - Your Headwind accepts a suggestion only from a person in that challenge who has an active code. It does the same checks as for a challenge.
  - It keeps one suggestion from each friend for each challenge, with a maximum of 10 in one day from one friend.
  - Your own rules apply to a change that you accept. Headwind refuses a segment that is private here, or that starts or ends in one of your privacy zones.
- **Friends can invite people to your challenge only while you permit it.** This needs **Friends can invite others**.
  - Your Headwind accepts an invitation (`POST /api/challenge-invite`) only from a person in that challenge who has an active code.
  - It records each invitation. Thus nobody can join with a false invitation, or say after you turn it off that they had an invitation before.
  - A maximum of 20 invitations from one friend can wait at a time, and each one is for one person.
  - A person with whom you are not linked cannot join, and does not get your address or a code, unless you agree.
- **Photos go only to a code that has Photos on** (`GET /api/feed-photo/<id>`). Headwind checks each request again:
  - The code must be active and must share photos.
  - The photo must be on an activity that the code can see.
  - The photo must not be in a privacy zone, and must not be a video. All other photos get a 404, as if they did not exist.
  - The Headwind of a friend keeps the list, but never the pictures. Thus, when you delete a photo or turn off **Photos**, access stops immediately. But a friend can save a picture while they look at it.
  - Your Headwind sends the picture of a friend to your browser or phone app only if it is a JPEG, and only as a JPEG.
- **The Headwind of a friend can ask yours to sync with it now** (`POST /api/nudge`), and can do nothing else with this request. The request needs an active code (not revoked, paused or pending), and Headwind ignores its body. One friend can start a maximum of 6 syncs in 10 minutes in this way. If the automatic sync is off, the request has no effect.
- **The feed contains hashes, to show which friend has which code.** There is one hash for each code of a friend that your Headwind has. It is only for the reader of the feed, and has no meaning without the code. Until the two Headwinds recognise each other, the number of hashes shows your friend how many friends you follow. After that, they get only their own hash.
- **You cannot change the activities of a friend** on your instance.
- **Headwind does not open a private address that another Headwind sends**, for example in a link request. It examines the address each time that it connects. This rule does not apply to an address that you type, or if your own Headwind has a private address.
- **A new address or token for a friend that you already have must work** before Headwind replaces the old one.
- **The Friends page tells you if the address of a friend uses http on the internet**, because other people can then read the data on its way.

**Backup tokens**

- **The backup token of a script can only make and download backups** (`/api/backup`).
  - A backup contains the full database, so a person who has a token can read all its data. Protect a token as you protect the login password. Send it only through https or on your own network.
  - Headwind shows the token one time, keeps it as a hash, and accepts it only in a header.
  - The token works until you revoke it under **Settings → Backup and export**, which shows when each token was last used. A change of the login password does not revoke it.
  - The token of a phone, the code of a friend and a signed-in browser cannot use this endpoint. A backup token cannot use other endpoints.
  - A script cannot ask for the secrets key. It can download only the backups that a script started. Thus it cannot get a backup from Settings that contains the key.
  - A restore keeps the tokens of the server, so an old backup does not bring back a token that you revoked. The same applies to phones, friend codes and shared links.

**Links, phones and the server**

- **Headwind finds shared links by a hash**, and encrypts the link itself, as it does for live tracking links. One address can open them a maximum of 60 times each minute in each web process. A search engine must not list them, and a browser must not keep a copy.
- **Each phone has its own token**, which you can revoke. Headwind keeps only the hash. If you revoke a phone, the token of its Watch also stops. The friend codes that you made on it share nothing, until you select **Share again** on the Friends page.
- **Settings → Phones marks phone tokens that were not used for 90 days**, with a button to revoke them.
- **MQTT can use TLS**, with your own CA certificate for a self-signed broker. Use TLS if the broker is not on your own network. For the same reason, use https for an Ollama server on a different network.
- **An address that sends more than 30 incorrect tokens in one minute must wait.** This applies to phones, friends and scripts, in each web process. A correct token always works.
- **Paid AI requests have a daily limit.** The initial value is 300, and you can change it in **Settings → AI**. Thus a fault cannot cause a large bill.
- **The Docker image has no shell and no package manager.** It has only Python, the app and the libraries that they load, on a distroless Debian 13 base. Thus an intruder has no tools, and a scanner finds much less to report. The entrypoint stops being root before the app starts. If it cannot give the data folder to its own user, the app runs as root, and the log tells you this.
- **The image installs exact versions of its libraries**, with their hashes. Each push examines them for known vulnerabilities. Each image has a list of its contents (SBOM) and a record of its build.
- **Only the script files of Headwind can run.** The Content-Security-Policy permits scripts from the files of the server, and no inline scripts. Pages can connect and send forms only to your own server. Only pictures, such as map tiles, can come from other sites. If text gets into a page without an escape, it still cannot run as a script. Other sites cannot put the pages in a frame (`frame-ancestors 'none'`).

**Known limits:** there is one login, for one person, without accounts or roles. See [Known limitations](../README.md#known-limitations-and-roadmap). To report a vulnerability, follow the [security policy](../SECURITY.md). Do not use a public issue.
