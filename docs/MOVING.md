# Moving to Headwind, and between Headwinds

[← Headwind](../README.md)

## Moving from the original Headwind

Use this procedure if you run the original Headwind with Docker. Its image is `lordmerchant99/headwind`, or an image that you built from its source.

1. Make a backup of your `./data` folder.
2. In your `docker-compose.yml`, change the `image:` line to `ghcr.io/atombrake/headwind:beta`.
3. Keep `./data` and `./garmin_tokens` where they are.
4. Run this command:

```bash
docker compose pull && docker compose up -d
```

At its first start, Headwind updates the database. All pages show the progress until they can open. This can take some minutes for a large database (see the health check under [After the first start](INSTALL.md#after-the-first-start)). Then **Settings → Status and logs** lists the data that it moved and corrected.

**Tested:** we moved from version 0.5.3-beta of the original, and from 0.9.1-beta, its newest release. Its versions from 0.8 are a different, rewritten app. We did not test 0.8.0 and 0.9.0 separately, and we did not test a release newer than 0.9.1. Thus, keep the backup. If the move fails, [open an issue](https://github.com/AtomBrake/headwind/issues).

**The data that moves:**

- all activities, with their maps, photos and recorded data (heart rate, power, cadence and so on)
- bikes, with their parts and service log
- weigh-ins, food and drink
- nutrition goals, weight goals and coaching goals
- your settings.

A fault that you logged on an activity (a puncture, a broken chain) goes into the notes of that activity, because this Headwind has no list of faults. A fault on a bike also stays in its service log.

**More than one rider:** the original can hold many riders in one database, but this Headwind is for one person. The default rider becomes the owner. The other riders also move with all their data, and Headwind deletes nothing, but no page shows them. A notice on your **Profile** lists them. In the notice, **Move to their own Headwind** gives a rider a different Headwind, and **Delete here** removes a rider after the move. See [Moving an athlete to a Headwind of their own](#moving-an-athlete-to-a-headwind-of-their-own).

**What looks different after the move.** This Headwind corrects data that the original saved incorrectly:
- An imported activity starts at the local time of the place where it started. The original showed the UTC time, which is wrong by one hour or more in summer or in other countries.
- An activity from a Strava export without a track has its correct distance. The original saved some of these at 1,000 times the correct distance ("This ride looks wrong").
- An activity that you recorded with auto-pause off has a moving time without the stops. This is also correct for the small number of Strava export activities in which the moving time from Strava included all the stops.

**The data that does not move.** This Headwind does not have these functions, and the data stays in the database without changes:

- the position of a photo on the map
- the verdict on each weigh-in
- the food diary summaries
- the usual portion of each food.

**What you must do after the move:**
- If you imported a Strava export into the rewrite of the original, Headwind asks you to import it again. If you move from 0.5.3, Headwind does not ask, but we recommend that you import it again. Headwind matches the activities that are already there, and does not make duplicates. The page lists the data that it can now read better, such as a track that the original could not read, and you accept the changes. The import also adds the bikes, shoes and photos from the export.
- The Android app of the original does not work with this Headwind. This Headwind has a different app, for iPhone and Apple Watch.

## Moving from the Windows app

Earlier releases had a Windows app, `Headwind.exe`, with an icon in the tray. This app is no longer available. On Windows, Headwind now runs in Docker Desktop, with the same image as on other platforms. The image reads the data folder of the Windows app without changes, and this includes the login and the Garmin sign-in.

1. Install Docker Desktop, and make the `headwind` folder with its two files, as in [Windows](INSTALL.md#windows). But **do not run `docker compose up -d` yet**. If you ran it already, run `docker compose down` and move the new `data` folder to a different place.
2. Right-click the Headwind icon in the tray (bottom right, near the clock). Clear **Start with Windows**, then select **Quit Headwind**. This closes the database correctly. The old app must not start again, because it uses port 5001.
3. In PowerShell, in the `headwind` folder, copy your data:

   ```powershell
   Copy-Item -Recurse "$env:LOCALAPPDATA\Headwind" data
   ```

   If you moved your data with `HEADWIND_DATA`, copy that folder.
4. If you set values in `headwind.env` (in that folder), move those lines to a file with the name `.env`, adjacent to `docker-compose.yml`. `docker-compose.yml` sends `SECRET_KEY`, `APP_USERNAME`, `APP_PASSWORD`, `TZ`, `LOG_LEVEL` and `WEB_WORKERS` to the container. Add other variables under its `environment:`. Then delete `data\headwind.env` and `data\headwind.log`. The second file is the console log of the old app. The log of Headwind is in `data\logs`.
5. Run `docker compose up -d`, open **http://localhost:5001** and sign in as before. At its first start, the container copies the Garmin sign-in from `data\garmin_tokens` to the adjacent `garmin_tokens` folder, where the image keeps it. If you never set your own password, Headwind does not show the generated password again. See **You cannot sign in** under [Troubleshooting](TROUBLESHOOTING.md).

There are two differences from the Windows app:

- Other machines on your network can connect to Headwind, not only this PC. To let only this PC connect, change the `ports:` line in `docker-compose.yml` to `"127.0.0.1:5001:5001"`.
- To upgrade, run `docker compose pull`, then `docker compose up -d`. You do not download a new zip.

When Headwind works correctly, delete the folder into which you extracted `Headwind.exe`. Later, when you are sure that you do not need it, delete `%LOCALAPPDATA%\Headwind`.

## Moving an athlete to a Headwind of their own

Earlier versions, and the [original Headwind](#moving-from-the-original-headwind), could hold more than one athlete in one instance. Now each Headwind is for one person: its owner. The owner links with friends. If you upgrade an instance that has other athletes, Headwind deletes none of their data, but no page or list shows them.

You can find these athletes in four places:

- A notice on your **Profile** lists each athlete with the number of activities, **Move to their own Headwind** and **Delete here**.
- A badge on **Profile** in the menu shows how many athletes there are.
- A card on the dashboard opens the notice.
- The log has a warning at each start.

The notice also has a link to the page of each athlete. **Make the zip** and **Delete Athlete** on that page do the same as the two buttons in the notice.

1. Press **Move to their own Headwind**. Headwind makes a backup with only that athlete, as its owner. The backup has their activities and photos, gear, food, weigh-ins, goals, challenges, routes, contacts and privacy zones. Headwind makes it in the background and offers it on the page, as it does for other backups. Nothing changes on this Headwind.
2. Start a second container for the athlete, with a different port and data folder ([A Headwind for a second person](INSTALL.md#a-headwind-for-a-second-person)). On the first page of its setup wizard, select **Upload Backup** and give it the zip.
3. Make sure that the activities are in the new Headwind. Then press **Delete here** in the notice (or **Delete Athlete** on the page of the athlete) to remove the athlete from this Headwind. When you remove the last one, the notice, the badge and the card go.
4. To see the activities of each other, link the two Headwinds as [friends](INTEGRATIONS.md#friends-peer-to-peer).

**The zip does not contain** the other athletes, or the data that belongs to this Headwind:

- friends, paired phones, feed codes and live tracking links
- the Garmin account, the import folder, jobs and the task log
- the outside address, Home Assistant and MQTT
- API keys, and the AI, ntfy and mail servers
- the body details and goals of the owner: height, sex, birth date, step and nutrition goals, holidays and coaching goals
- a kept Strava export, which is also not in other backups.

The new Headwind asks for this data again. The units, the appearance, the time zone and the other preferences move with the athlete.

**Segments:** the zip contains the segments on which the athlete has a time, the segments that they drew, and the segments that they race in a challenge. A segment from a friend becomes a segment of the new Headwind. The segments of the other athletes stay in this Headwind.

**Friends** also see the change. Your feed codes now share only your data. A code that shared only one of the other athletes is paused (see [Friends](INTEGRATIONS.md#friends-peer-to-peer)). A friend who followed one of these athletes keeps the data that they had. They get no new data until that athlete links with them from the new Headwind.
