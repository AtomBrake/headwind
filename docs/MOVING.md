# Moving to Headwind, and between Headwinds

[← Headwind](../README.md)

## Moving from the original Headwind

If you run the original Headwind with Docker (its image is `lordmerchant99/headwind`, or one you built from its source), back up your `./data` folder, then change the `image:` line in your `docker-compose.yml` to `ghcr.io/atombrake/headwind:beta` and run:

```bash
docker compose pull && docker compose up -d
```

Keep `./data` and `./garmin_tokens` where they are. Headwind brings the database up to date at its first start, which can take a few minutes on a big one (see the health check under [After the first start](INSTALL.md#after-the-first-start)), and the **Tasks** page then lists what it brought over and put right on the way.

**Tested:** moving from the original's 0.5.3-beta, and from 0.9.1-beta, its newest release. Its 0.8 onwards are a rewrite of their own; 0.8.0 and 0.9.0 weren't tried separately, and a release newer than 0.9.1 hasn't been tried yet, so keep the backup, and [open an issue](https://github.com/AtomBrake/headwind/issues) if it goes wrong.

**What comes across:** every activity, with its map and its recorded data (heart rate, power, cadence and so on), bikes with their parts and service log, weigh-ins, food and drink, nutrition and weight goals, coaching goals and your settings. Photos on an activity come across too. A fault you logged on an activity (a puncture, a snapped chain) goes into that activity's notes, as there's no list of faults here; one on a bike is also in its service log, as it was.

**Several riders?** The original can hold several riders in one database; this Headwind is one person's. The default rider becomes its owner. The others come across with everything of theirs, nothing deleted, but on no page: a notice on your **Profile** lists them, with **Move to their own Headwind** to give each one a Headwind of their own and **Delete here** once they've moved. See [Moving an athlete to a Headwind of their own](#moving-an-athlete-to-a-headwind-of-their-own).

**What looks different afterwards**, because this Headwind puts right what the original saved wrongly:
- An imported activity starts at the local time where it began. The original showed its UTC time, an hour or more out in summer or abroad.
- An activity from a Strava export with no track has its real distance. The original saved some 1,000 times too long ("This ride looks wrong").
- An activity recorded with auto-pause off has a moving time that leaves out the stops. So has one of the few from a Strava export where Strava's moving time counted every stop.

**What doesn't come across**, as this Headwind doesn't have it: where a photo was placed on the map, the verdict on each weigh-in, the food diary summaries, the weight milestone, the automatic trim of the calorie goal, and the usual portion remembered for each food. They stay in the database as they were.

**To do by hand afterwards:**
- If you imported a Strava export into the original's rewrite, the **Import** page asks you to import it again (from 0.5.3, nothing asks, but it's worth doing too). Activities already here are matched, not doubled, and the page lists what reads better now for you to accept, such as a track the original couldn't read. It also brings in the export's bikes and shoes, and its photos.
- The original's Android app doesn't work with this Headwind, which has an iPhone and Apple Watch app of its own.

## Moving from the Windows app

Earlier releases had a Windows app, `Headwind.exe` with an icon in the tray. It's gone: on Windows, Headwind now runs in Docker Desktop, the same image as everywhere else. Your data comes across as it is, login and Garmin sign-in included: the image reads the Windows app's data folder as it was.

1. Install Docker Desktop and make the `headwind` folder with its two files, as under [Windows](INSTALL.md#windows), but **don't run `docker compose up -d` yet**. (If you already have, run `docker compose down` and move the new `data` folder aside.)
2. Right-click Headwind's tray icon (bottom right, near the clock), untick **Start with Windows**, then choose **Quit Headwind**. Quitting closes the database cleanly, and the old app mustn't start again and hold port 5001.
3. In PowerShell, in the `headwind` folder, copy your data in:

   ```powershell
   Copy-Item -Recurse "$env:LOCALAPPDATA\Headwind" data
   ```

   If you had moved your data with `HEADWIND_DATA`, copy that folder instead.
4. If you had set anything in `headwind.env` (in that folder), put those lines in a file called `.env` beside `docker-compose.yml` instead. `docker-compose.yml` passes on `SECRET_KEY`, `APP_USERNAME`, `APP_PASSWORD`, `TZ`, `LOG_LEVEL` and `WEB_WORKERS`; add any other under its `environment:`. Then delete `data\headwind.env` and `data\headwind.log` (the old app's console log; Headwind's own log is in `data\logs`).
5. `docker compose up -d`, open **http://localhost:5001** and sign in as before. At its first start the container copies the Garmin sign-in from `data\garmin_tokens` to the `garmin_tokens` folder beside it, where the image keeps it. If you never chose a password of your own, the generated one isn't shown again: see **Can't sign in** under [Troubleshooting](TROUBLESHOOTING.md).

Two differences from the Windows app. Headwind can be reached from other machines on your network, not from this PC only; to keep it to this PC, change the `ports:` line in `docker-compose.yml` to `"127.0.0.1:5001:5001"`. And upgrading is `docker compose pull` then `docker compose up -d`, not a new zip. Once Headwind is working, delete the folder you extracted `Headwind.exe` into, and later, once you're sure, `%LOCALAPPDATA%\Headwind`.

## Moving an athlete to a Headwind of their own

Earlier versions, and the [original Headwind](#moving-from-the-original-headwind), could hold several athletes in one instance. Each Headwind is one person's now: its owner, and the friends they link with. An instance that upgrades with other athletes in it deletes nothing of theirs, but they're on no page or list. Your **Profile** lists them in a notice, each with their activity count, **Move to their own Headwind** and **Delete here**. The menu's **Profile** has a badge with how many there are, the dashboard a card that leads to the notice, and the log a warning at each start. Their own page, linked from the notice, has **Make the zip** and **Delete Athlete**, which do the same.

1. **Move to their own Headwind** makes a backup that holds that athlete alone, as its owner: their activities and photos, gear, food, weigh-ins, goals, challenges, routes, contacts and privacy zones. It's made in the background and offered on the page, as a backup is. Nothing changes on this Headwind.
2. Start a second container for them, with its own port and data folder ([A Headwind for a second person](INSTALL.md#a-headwind-for-a-second-person)), choose **Upload Backup** on the first page of its setup wizard and give it the zip.
3. Once their activities are there, **Delete here** in the notice (or **Delete Athlete** on their page) removes them from this Headwind. With the last one, the notice, the badge and the card go.
4. To see each other's activities, link the two Headwinds as [friends](INTEGRATIONS.md#friends-peer-to-peer).

The zip leaves out the other athletes and what is this Headwind's own: friends, paired phones, feed codes, live tracking links, the Garmin account, the import folder, jobs and the Tasks log, the outside address, Home Assistant and MQTT, API keys, the AI, ntfy and mail servers, and the owner's body details and goals (height, sex, birth date, step and nutrition goals, holidays, coaching goals). The new Headwind asks for those again. Units, appearance, the time zone and the other preferences come across. The segments they have a time on, drew or race in one of their challenges go with them (a friend's becomes the new Headwind's own); the other athletes' segments stay behind. A kept Strava export stays behind, as in a backup.

Friends see the change too. Your feed codes share you alone: a code that shared only one of the other athletes is paused (see [Friends](INTEGRATIONS.md#friends-peer-to-peer)), and a friend who followed one of them keeps what they had, but gets nothing new until that athlete links with them from their own Headwind.
