# Troubleshooting

[← Headwind](../README.md)

| Problem | Try |
|---|---|
| **Can't sign in / forgot the password** | A generated one that's still in use: `docker logs headwind 2>&1 \| grep -A3 "generated one"`. Otherwise Headwind keeps only a hash, so set a new `APP_PASSWORD` in `.env` (one it hasn't seen before) and recreate the container: that one then works, and you can choose another under **Settings → Address and login**. After 8 wrong tries from one address, or 30 from everywhere, sign-in waits 5 minutes. |
| **"Too many attempts"** | The login locks for a few minutes after 8 failures. Wait, or restart the container. |
| **Port 5001 is in use** | Change the left side of `ports` in `docker-compose.yml`, e.g. `"5002:5001"`, and `APP_URL` to match. Avoid 5060, 5061, 6000 and 6665–6669: browsers refuse to open them. |
| **Garmin asks you to sign in again after every restart** | The `garmin_tokens` folder must be a persistent volume; check it's mounted and writable. |
| **Garmin sync finds nothing** | Make sure activity sync is enabled in Settings → Garmin and the account matches the one you connected. Failed rides are retried on the next sync. |
| **Phone app can't pair** | It needs an **HTTPS** address. Put Headwind behind a [Cloudflare Tunnel](REMOTE-ACCESS.md#recommended-cloudflare-tunnel) or another TLS proxy and save that address under **Settings → Address and login**. |
| **Home Assistant sensors missing** | Check the MQTT broker settings with **Test connection** under **Settings → Home Assistant**, and that discovery is enabled in HA. Look for the entities under the prefix shown there (`sensor.<prefix>_…`): it says when another Headwind uses the same one. |
| **Map is blank** | Your browser needs to reach the map tile hosts listed under [Privacy](PRIVACY-AND-SECURITY.md#privacy). The map and chart libraries come from Headwind itself. |
| **Docker Desktop won't start on Windows** | Virtualisation must be on in the BIOS (Intel VT-x, AMD-V or SVM), and WSL 2 installed: run `wsl --install` in PowerShell as administrator, then restart. |
| **Restore says "not compatible"** | The backup's database couldn't be migrated, or is from a newer Headwind. Nothing was changed — your current data is intact. |
| **Reporting a bug** | **Settings → Status and logs → Download diagnostics** gives one zip to attach: the recent logs, the version, settings without passwords, keys or addresses, and row counts. When someone helping needs your data itself, **Settings → Status and logs → Make a copy for troubleshooting** makes the database without saved keys, passwords, tokens, addresses, your friends' data or photos, and without GPS or the streams if you tick them (with GPS left in, the places inside your [privacy zones](PRIVACY-AND-SECURITY.md#privacy-zones) are cut out of it); the page lists what's still in it. It's made in the background (a minute or so on a big database; you can leave the page) and offered on **Settings → Status and logs** for a day, or until you delete it or make another. An error page shows a reference such as `3f9c2a1b`, and so does a message when a sync, an AI analysis, a friend's address or a restore fails for a reason other than something you can fix; quote it, and the matching log lines carry `[3f9c2a1b]`. The log file is `./data/logs/headwind.log`. Set `LOG_LEVEL=DEBUG` in `.env` and recreate the container for more detail. |
| **Want to start over** | Stop the container and move `./data` aside (don't delete it until you're sure). |
