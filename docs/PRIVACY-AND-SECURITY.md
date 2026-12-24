# Privacy and security

[← Headwind](../README.md)

## Privacy

**What leaves your machine** — only to services you configure or the public APIs below:

| Service | What for | What's sent |
|---|---|---|
| Garmin Connect | Activity/health sync | Your login (to Garmin), requests for your own data |
| Open-Meteo | Weather; heights for routes; checking climbs against the map | Weather: an activity's start point and time. Routes: a drawn route's points, when it's exported as GPX or sent to Garmin. Climbs: a point every 90 m or so of each track, none inside your privacy zones, and only once **Settings → Maps and climbs → Check climbs against the map** is on |
| Met Office (`weather.metoffice.gov.uk`) | The list of named storms, checked once a week (**Settings → Status and logs → Named storms**) | A request for its UK Storm Centre page |
| Open Food Facts | Food search/barcodes | The barcode or search text |
| Zwift's CDN (`cdn.zwift.com`) | A Zwift world's map, fetched by the server the first time it's drawn | A request for the map image |
| Map tile hosts: Esri, OpenTopoMap, CyclOSM (OpenStreetMap France), Waymarked Trails, and Thunderforest or Ordnance Survey if you save a key | Map tiles in your browser, for the map type you pick; the heatmap's HD export fetches the screen's tiles through the server (Thunderforest's straight from your browser). Saving under **Settings → Maps and climbs → Extra map types** fetches one tile over London through the server for each key you have, to test it | Normal tile requests (your browser's IP, or the server's for an export); your Thunderforest or OS key with theirs |
| GitHub (`api.github.com`) | The update check: once a day, and when you press **Check for update** (**Settings → Updates**, where **Check every day** turns the daily one off) | A request for this project's published releases; on the Dev channel, its last `:dev` image build and a comparison with the commit you run. Nothing about you or your data, though GitHub sees the server's IP address, as any request shows it |
| Your AI provider (if configured) | Coaching, photo estimates | Activity summaries / the image you submit |
| Your MQTT broker / Home Assistant (if configured) | Automation | Sensor values / notifications |
| Nominatim: OpenStreetMap's, or your own, or none (**Settings → Maps and climbs → Place search**) | Finding a place name typed in a "near" box, such as the race picker's | What you typed, from the server |
| Your ntfy topic (if configured) | Notifications | Each notification's title and text, and a link back to the page on your outside address |
| Your mail server (if configured) | Live tracking links and safety alerts emailed to your contacts | The email: the link, and who it's to; an alert also says how long you've been stopped, since when, and the phone's battery |
| Linked friends (if configured) | P2P sync | Activities and segments you've chosen to share, and challenges you send (a trail challenge's line, and which of your activities you left out of it). To the friend who started a challenge you're in, a change you suggest to it: its name, dates, sports and target as you'd have them, and for a segment race the segments, with the line of each one you'd add (never a private one, or one that starts or ends in a privacy zone). To a code ticked **Photos**, the photos on the activities it can see, with their captions and places on the map. To a code ticked **Out now**, while a live tracking link runs, the sport, when it started and the link itself. In a challenge you started, the names of the others in it, and their link requests to each other. To the starter of a challenge you invite a friend to, that friend's name, and their request to join; to the friend, the challenge and the starter's name ([who learns what](#when-a-friend-invites-a-friend-to-a-challenge)). When something they're waiting on changes, a request to sync you now, which says nothing about what changed |

**Nothing else.** Headwind sends no usage data, install pings or analytics anywhere, to its developers or anyone else.

**Checking climbs against the map** is off until you turn it on. Then **Check** under **To review** sends Open-Meteo a point every 90 m or so along each activity with a GPS track, leaving out what's inside your privacy zones, at most 500 requests (of up to 100 points) a day. No activity changes unless you choose the ground's heights for it, and what was recorded is kept so you can go back to it.

### Privacy zones

**Settings → Privacy and sharing → Privacy zones** keeps places such as home or work out of what you share. Click the map where the zone goes, paste its latitude and longitude, or pick one of the places your activities most often start from, then choose its size, 200 m to 1.6 km. Inside a zone nothing is sent:

- to friends' Headwinds: your activities' positions, and the heart rate, power and the rest recorded there, are taken out, the start point becomes the first one outside, a segment that starts or ends in a zone isn't shared, and nor is a photo taken in one, as far as Headwind knows: its pin, the time it was taken, or an activity that never left the zone. A photo with no place or time, as from a Strava export, can't be told apart, so it's sent to a code ticked **Photos**: delete it, or pin it on the map where it was taken, to keep it back;
- on a live tracking link (its track, your position, and the route it follows);
- on a link you share to a route or an activity (its line, heights, distance and climb, and its GPX file), including links sent before you made the zone;
- in a file of your segments: one whose line goes into a zone at any point is left out, unless you tick **Include** under the list of them;
- to Home Assistant, in the latest ride's and run's tracks;
- in the heatmap's HD image.

Your own pages still show every track whole. A zone hides at least the size you chose all round the place, and more on one side, moved a random way when you make it, so the cut ends of many tracks don't draw a circle round your door. Adding, resizing or removing a zone sends the activities near it to friends again, cut the new way. The copy for troubleshooting (**Settings → Status and logs**) leaves your zones out, and with GPS left in, cuts them out of everything it keeps: the tracks and the readings taken inside, start points, laps, planned routes, segments that go inside, and the other copies of an activity.

### A file of your segments

**Export or import** on the Segments page makes a file anyone can read, and once it's sent you can't take it back. It has your own segments' names, kinds, lines, lengths and climbs, and no times, dates, activities, ids or name of yours. The names go as you wrote them, so check for any that name a person or a place you'd keep to yourself. Your private segments, and those that go into a privacy zone, are in it only if you tick them. With no zones set, nothing is warned about.

A file you import is checked before anything is added: its size, its version, and each segment's position, line and length. What doesn't pass is left out, and the page says why.

### Shared links

**Share** on a route's or an activity's page, or in the phone apps, makes a link that anyone who has it can open, without signing in. It shows the line on a map, the distance, climb and heights, the name you gave the link, and a GPX file of the same. It never carries an activity's date, times, speed, heart rate, photos, notes, sport or own name, or who you are, though the address of your Headwind is in the link. The points are thinned, since a recording has one a second and the gaps between them would give your speed.

Your privacy zones are cut out each time the link is opened. With no zones, the whole line shows, its start and finish included, and the Share dialog says so. Switch a link off at any time, on the same page or under **Settings → Privacy and sharing → Shared links**, or give it an expiry when you make it. One that has ended looks the same as one that never existed. Anyone who has already downloaded the GPX file keeps it. The map's tiles come from Esri, which sees the viewer's IP address, as on any map.

### When a friend invites a friend to a challenge

Say Alice starts a challenge with **Friends can invite others** ticked, Sam is in it, and Sam invites Carol, who isn't linked with Alice.

| When | Who learns what |
| --- | --- |
| Sam invites Carol | Alice: that Sam invited Carol, by the name Sam's Headwind has for her. Carol: the challenge, that Sam invites her and that Alice started it. Neither gets the other's address. |
| Carol accepts, having been told it means linking with Alice | Alice: Carol's address, passed on by Sam's Headwind, which knew it already. The code that goes with it reads nothing. |
| Alice says yes | Carol: Alice's address and a code, straight from Alice's Headwind. Carol's gives a new code back the same way, so no working code ever passes through Sam's. From then on they share what any two friends do. |
| Alice says no, or doesn't answer | Carol: that Alice said no, or that she's still waiting. Never Alice's address. Sam: only that Carol isn't joining. |

If Carol and Alice are linked already, Carol's yes goes straight to Alice, and the challenge is all it changes. Carol's Headwind can tell that they are from a scrambled list Alice's sends with the invitation, which tells nobody else who Alice's friends are, or how many.

As with any introduction, you rely on the friend who makes it: Sam's Headwind carries the request, so a dishonest one could take it to somebody else calling themselves Alice. The Friends page shows the address of everyone you're linked with.

## Security notes

The first public release, 0.1.0-beta, shipped after a dedicated review. In short:

- **No default credentials** — placeholder logins are rejected; a random key and password are generated per install.
- **Login throttling** (8 failures from one address, or 30 from all addresses together, in 5 minutes), **session revocation** when the password changes, **cross-site request blocking**, open-redirect fix.
- **Restore** is hardened (no path-chosen uploads, archive allow-list and size limits, integrity check, atomic swap).
- **Stored-content injection** (ride/friend/segment names, friend-supplied route shapes) is escaped or validated; avatars that aren't decodable images are rejected.
- **Resource limits** on imports, archives and peer feeds; peer redirects restricted to the same host.

Since then:

- **Saved secrets are encrypted** — the AI keys, Home Assistant token, MQTT password, friends' feed tokens and the Garmin sign-in are encrypted in the database with a key kept beside it (`.secrets_key`), and never sent back to the Settings pages.
- **The Garmin password isn't kept** — only the sign-in tokens Garmin gives back.
- **The login password is stored as a hash** (scrypt, in `.admin_login`) and never written to `.env`; new passwords need at least 10 characters. A password saved in plain text by an older version is hashed at the next start, and browsers signed in then stay signed in.
- **Feed tokens are per friend**, each sharing only you, and only what's ticked for it, sent in a header only and compared in constant time; `X-Forwarded-*` headers are only believed from a trusted proxy. A token made for a link request reads nothing until the request is accepted. A friend's Headwind passes a request on only between people in a challenge it started, at most 10 at a time from one friend, and names the person asking as it knows them.
- **A friend's code works once, for 15 minutes.** The code and its QR code hold an invite, not the feed token, and your Headwind keeps only the invite's hash. Your friend's Headwind exchanges it for the token (`POST /api/friend-code`), so a photo or screenshot of the code opens nothing once it's used or has run out. Until then, whoever has it can use it, so send it privately. If the reply gets lost, only the Headwind that used the code can ask again, for a day, by a secret of its own. A wrong, used, expired or revoked code gets one and the same answer, and one address can try 20 times a minute. A feed token is shown only if you press **Make a token instead**, for a friend whose Headwind is too old for codes. Codes from before this, and those an older Headwind makes, hold the token and work until it's revoked. So do the codes challenges pass between Headwinds, which nobody sees and which wait for someone's yes.
- **A friend can suggest a change to a challenge you started** (`POST /api/challenge-suggestion`, or on their feed), and it changes nothing until you accept it. Your Headwind takes one only from someone in that challenge, with a live code, checks it as it checks a challenge itself, and keeps one from each friend for each challenge, at most 10 in a day from one friend. What you accept is held to your own rules: a segment that's private here, or starts or ends in one of your privacy zones, is refused.
- **Friends invite to your challenge only while you allow it.** With **Friends can invite others** ticked, your Headwind takes an invitation (`POST /api/challenge-invite`) only from someone in that challenge, with a live code, and keeps a record of it, so nobody can join with a made-up one, nor claim after you've turned it off that they were invited before. At most 20 invitations from one friend can wait at a time, and each lets in one person. Someone you aren't linked with never gets in, or gets your address or a code, unless you say yes.
- **Photos go only to a code ticked for them** (`GET /api/feed-photo/<id>`), and every request is checked again: the code is live and shares photos, the photo is on an activity it can see, and it isn't in a privacy zone or a video. Any other photo is a 404, as if it weren't there. A friend's Headwind stores the list, never the pictures, so deleting a photo or unticking **Photos** stops it at once; like anything on a screen, one they've already looked at could have been saved. Yours passes a friend's picture to your browser or phone app only if it's a JPEG, and as nothing else.
- **A friend's Headwind can ask yours to sync it now** (`POST /api/nudge`), and only that: it takes a live code (not revoked, paused or pending), its body is ignored, one friend can start at most 6 syncs in 10 minutes this way, and it does nothing with the automatic sync off.
- **To know which friend holds which code**, the feed carries a hash for each friend's code your Headwind holds, made for the reader alone: it means nothing without the code itself. Until a friend's Headwind and yours have recognised each other, the number of hashes tells them how many friends you follow; after that they get only their own.
- **A script's backup token does only backups** (`/api/backup`). A backup holds the whole database, so whoever has a token can read everything in it: keep one as safe as the login password, and send it only over https or your own network. It's shown once, stored as a hash, sent in a header only, and works until you revoke it under **Settings → Backup and export**, which shows when each was last used; changing the login password doesn't revoke it. A phone's token, a friend's code or a signed-in browser gets nothing there, and a backup token gets nothing anywhere else. A script can't ask for the secrets key, and can fetch only backups a script started, so never one made in Settings with the key in it. A restore keeps the server's own tokens, so one you've revoked doesn't come back with an old backup.
- **Shared links are looked up by a hash**, with the link itself kept encrypted, as live tracking links are, and opening them is limited to 60 requests a minute from one address.
- **A friend's activities can't be changed** on your instance.
- **Phone tokens not used for 90 days** are flagged in **Settings → Phones**, with a button to revoke them.
- **MQTT can use TLS**, with your own CA certificate for a self-signed broker.
- **Pictures over 50 megapixels are refused** before they're decoded (activity, gear, avatar and food photos), so one upload can't take half a gigabyte of memory.
- **The Docker image has no shell or package manager** — only Python, the app and the libraries they load, on a distroless Debian 13 base, so it gives an intruder no tools and a scanner far less to flag. The entrypoint gives up root before the app starts.
- **Only Headwind's own script files run** — the Content-Security-Policy allows scripts from the server's own files and nothing inline, so text that slipped into a page unescaped still couldn't run as script. Pages can't be framed by other sites (`frame-ancestors 'none'`).

Known limits: one login, for one person, with no accounts or roles. See [Known limitations](../README.md#known-limitations-and-roadmap). To report a vulnerability, please [open a private security advisory](https://github.com/AtomBrake/headwind/security/advisories/new) on GitHub rather than a public issue.
