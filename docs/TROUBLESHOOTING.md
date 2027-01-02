# Troubleshooting

[← Headwind](../README.md)

| Problem | Solution |
|---|---|
| **You cannot sign in, or you forgot the password** | If you still use the generated password, run `docker logs headwind 2>&1 \| grep -A3 "generated one"`. If not, Headwind has only a hash of the password. Set a new `APP_PASSWORD` in `.env`, with a value that Headwind did not have before, and recreate the container. Sign in with the new password. You can then set a different password under **Settings → Address and login**. This also turns off the sign-in with a code. After 8 incorrect tries from one address, or 30 from all addresses, sign-in stops for 5 minutes. |
| **"Too many attempts"** | The login locks for 5 minutes after 8 failures from one address. If many failures came from different addresses, use a browser that you signed in with before, because it can still sign in. If not, wait 5 minutes. |
| **You do not have the phone with your authenticator app** | At the sign-in, type one of your recovery codes. If you do not have these codes, set a new `APP_PASSWORD` in `.env`, as for a forgotten password. |
| **Headwind asks you to sign in again after an update** | One update changed how Headwind keeps a sign-in, so each browser must sign in again one time. The phone apps stay connected. |
| **Port 5001 is in use** | Change the left side of `ports` in `docker-compose.yml`, for example to `"5002:5001"`. Change `APP_URL` to agree. Do not use 5060, 5061, 6000 or 6665–6669, because browsers do not open them. |
| **Garmin asks you to sign in again after each restart** | The `garmin_tokens` folder must be a persistent volume. Make sure that it is mounted and that the container can write to it. |
| **Garmin sync finds nothing** | Make sure that activity sync is on in Settings → Garmin. Make sure that the account is the one that you connected. The next sync tries failed rides again. |
| **The phone app cannot pair** | The app needs an **HTTPS** address. Put Headwind behind a [Cloudflare Tunnel](REMOTE-ACCESS.md#recommended-cloudflare-tunnel) or a different TLS proxy. Then save that address under **Settings → Address and login**. If an older version of the app says that the token is not correct, update the app, or open **The app is an older version** on **Settings → Phones**. |
| **Home Assistant sensors are missing** | Use **Test connection** under **Settings → Home Assistant** to check the MQTT broker settings. Make sure that discovery is on in Home Assistant. Look for the entities with the prefix that the page shows (`sensor.<prefix>_…`). The page tells you if a different Headwind uses the same prefix. |
| **The map is blank** | Your browser must be able to connect to the map tile hosts in [Privacy](PRIVACY-AND-SECURITY.md#privacy). The map and chart libraries come from Headwind itself. |
| **Docker Desktop does not start on Windows** | Virtualisation must be on in the BIOS (Intel VT-x, AMD-V or SVM), and WSL 2 must be installed. Run `wsl --install` in PowerShell as administrator, then restart the computer. |
| **Restore says "not compatible"** | Headwind could not migrate the database in the backup, or the backup is from a newer Headwind. Headwind changed nothing, and your current data is safe. |
| **You want to report a bug** | See [Report a bug](#report-a-bug). |
| **You want to start again with no data** | Stop the container and move `./data` to a different place. Do not delete it until you are sure that you do not need it. |

## Report a bug

**Settings → Status and logs → Download diagnostics** makes one zip file to attach to the report. It contains the recent logs, the version, row counts, and the settings without passwords, keys or addresses.

**A copy of your data.** Sometimes a person who helps you needs the data itself. Use **Settings → Status and logs → Make a copy for troubleshooting**. The copy is the database without these items:

- saved keys, passwords, tokens and addresses
- the data of your friends
- photos
- GPS or streams, if you select those boxes.

If you keep the GPS data in the copy, Headwind cuts out the places in your [privacy zones](PRIVACY-AND-SECURITY.md#privacy-zones). The page lists the data that stays in the copy. Headwind makes the copy in the background, and you can leave the page. A large database takes approximately one minute. The copy stays on **Settings → Status and logs** for one day, or until you delete it or make a new one.

**The reference.** An error page shows a reference, for example `3f9c2a1b`. A message also shows a reference if a sync, an AI analysis, the address of a friend or a restore fails, and you cannot correct the cause yourself. Include the reference in the report. The related log lines contain `[3f9c2a1b]`.

**The log.** The log file is `./data/logs/headwind.log`. For more detail, set `LOG_LEVEL=DEBUG` in `.env` and recreate the container.
