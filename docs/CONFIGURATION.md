# Configuration

[← Headwind](../README.md)

## Environment variables

Set these in a `.env` file next to `docker-compose.yml` (Compose reads it automatically) or in your service environment.

| Variable | Default | What it does |
|---|---|---|
| `SECRET_KEY` | generated | Session signing key. If blank or a known placeholder, a random one is generated and stored in the data folder. |
| `APP_USERNAME` | `admin` | The first login's username. The setup wizard replaces it with your own (from your name, or as you type it), kept in `.admin_login` with the password; set it here only to choose it before the first start, and the wizard offers it as it is. Unset, blank and `admin` are the same login. |
| `APP_PASSWORD` | generated | Login password. If blank or a known placeholder, a random one is generated and printed once in the logs. A password changed in **Settings** is kept (as a hash, in `.admin_login`) across container recreation until you edit this value: then this one wins, which is the way back in if you forget yours. Headwind never writes it to `.env`. |
| `APP_URL` | `http://localhost:5001` | The address others (and your phone) reach this instance at, used until one is saved under **Settings → Address and login**, which is the easier place to set it: no restart, and the setup wizard asks for it. |
| `DATABASE_URL` | `/data/bike.db` (Docker) | Path to the SQLite database. |
| `HEADWIND_IMPORT_DIR` | *(unset)* | A folder to import activity files from as they appear in it (see **Auto-import folder** under [Activities and import](FEATURES.md#activities-and-import)). In Docker, the path inside the container, such as `/import`. |
| `RIDE_UPLOAD_TOKEN` | *(unset)* | Enables `POST /import/api/upload-ride` (authenticated by the `X-Upload-Token` header). Disabled when unset. |
| `SESSION_COOKIE_SECURE` | `false` | Set to `true` when serving over HTTPS so the login cookie is never sent over plain HTTP. |
| `TRUSTED_PROXIES` | private addresses | Where a reverse proxy may connect from for Headwind to believe its `X-Forwarded-*` headers: comma-separated addresses or networks (e.g. `203.0.113.7` or `10.8.0.0/24`), or `none`. Unset, any loopback or private address is trusted (a proxy on the same machine, LAN or Docker network, or a local tunnel), and the first forwarded request from a private address that isn't loopback is noted once in the log. Set it if your proxy reaches Headwind from a public address, or to your proxy's address to close the gap described under [Other reverse proxies](REMOTE-ACCESS.md#other-reverse-proxies). |
| `HEADWIND_MQTT_PREFIX` / `HEADWIND_MQTT_NAME` | *(unset)* | The MQTT prefix (the start of every topic and entity id) and the Home Assistant device's name. Not needed: each Headwind picks its own prefix (see [Home Assistant / MQTT](INTEGRATIONS.md#home-assistant--mqtt)), and the device is named after it. Set, the prefix overrides the one in **Settings**. |
| `HEADWIND_MQTT_NUTRITION` | `1` | `0` publishes only the ride sensors, not nutrition. |
| `HEADWIND_ENV` | `./.env` | Point an instance at a different env file (useful for running two instances from one code folder). |
| `WEB_WORKERS` | `2` | How many processes serve pages in Docker, each with 8 threads, so a slow page doesn't hold up the rest. Each takes about 120 MB of memory: `1` suits a machine short of it. The background work runs in a process of its own whatever this is. |
| `PORT` | `5001` | Port for `python3 app.py`. |
| `HEADWIND_DEBUG` | *(unset)* | `1` turns on Flask's debug mode for `python3 app.py`, listening on `127.0.0.1` only. |
| `LOG_LEVEL` | `INFO` | How much goes in the log. `DEBUG` adds every page load and every call to Strava, Garmin, the weather, food lookup and the AI; use it while chasing a fault. |
| `LOG_DIR` | `logs` beside the database (`./data/logs` in Docker) | Where the log files go (`headwind.log`, rotated at 5 MB, 5 kept). `off` keeps the log on the console only. |
| `LOG_FORMAT` | text | `json` writes one JSON object per line, for a log collector. |

## Settings inside the app

The Garmin sign-in, the MQTT broker, Home Assistant URL/token and mappings, AI provider/key/model, the optional map keys, where place names are looked up (**Place search**: OpenStreetMap's Nominatim, your own, or none), the ntfy topic for notifications, the **outside address** (what phones pair with, friends sync from and notification links open), coaching personality and goals, display units, home time zone, how this week and this month are counted, appearance (Auto, Light or Dark), which features are on ([Turning features off](#turning-features-off)), your login details, backups and the **calorie burn adjustment** (a percentage taken off every burn estimate as it is pulled in, kept reversible; see the changelog) are all configured under **Settings** — not in `.env`. It opens on a list of its pages, in four groups: **You** (display, features and sports, body and calories), **Connections** (phones, Garmin, Home Assistant, AI), **Activities** (maps and climbs, privacy and sharing) and **Server** (address and login, notifications and email, backup and export, updates, status and logs). **Find a setting** goes to any of them by its name or a word for it. Calorie and macro goals live under **Nutrition → Goals**, and friend-sync is under **Friends → Auto-Sync**.

## Turning features off

Not everyone wants the food diary or the bike maintenance. **Settings → Features and sports** turns off the parts you don't use:

| Switch | What goes |
|---|---|
| **Health** | Nutrition, Steps, Weight and Recovery together, and the Health heading in the sidebar. It overrides the four below without changing them, so turning Health back on brings back the same choices. |
| &nbsp;&nbsp;**Nutrition** | The food diary, water and the calorie goals, and the **Settings → Body and calories** profile that the goals are worked out from. |
| &nbsp;&nbsp;**Steps** | The Steps page. With Steps off and Nutrition on, the calorie goals count your exercise allowance only, not your step goal. |
| &nbsp;&nbsp;**Weight** | The Weight page and its backfill page. Nutrition still takes weigh-ins for its goals while it's on. |
| &nbsp;&nbsp;**Recovery** | The Recovery page, the dashboard's **Recovery Today** card, and the AI coach's recovery notes. |
| **Gear** | Bikes, shoes and other kit, and picking them on an activity. Activities keep the bike they had. |
| &nbsp;&nbsp;**Gear maintenance** | The parts, wear and service log on a bike, kit's replace-at distance, the dashboard's due list and the alerts. Bikes, kit and their distances stay. |
| **Segments** | Segments and leaderboards, an activity's efforts, and segments in the AI coach's notes. |
| **Routes** | Saved routes, and **Save as route** on an activity. |
| **Heatmap** | The heatmap. |
| **Goals** | Your weekly, monthly and yearly goals, and their card on the dashboard. |
| **Challenges** | The Challenges page and the races on the dashboard's Goals card. Your friends' races still keep you in them while it's off, so they're up to date when you turn it back on. Turned off for you if you'd turned Goals off before it had a switch of its own. |
| **AI coach** | The coaching notes on an activity, and the analysis of new activities as they arrive. |
| **Friends** | The Friends page and friends' activities, the automatic sync, and the feed your friends' Headwinds read from yours (they get an error until it's back on). |
| **Live tracking** | Starting live tracking links from the phone, and the contacts they're emailed to, with their safety alerts. A link already running carries on until it ends. |
| **Roughness**, **Route planner** | The road roughness map and the route planner (not in the sidebar yet, but at `/roughness` and `/planner`). |

A feature you turn off leaves the sidebar and the dashboard, and its pages say it's turned off in Settings. Its work in the background stops too: the Garmin sync stops reading the daily health figures once Recovery, Steps and Nutrition are all off, and the weigh-ins once Weight and Nutrition are; the part alerts, the AI coach's analysis of new activities and the friends' sync stop; and its Home Assistant entities are removed. Nothing is deleted. Turn a feature back on and its data, pages and entities are back as they were.

The iPhone and Watch apps follow the same switches, read from `GET /api/v1/ping` (`features_off`) when the app opens or comes back to the front. With **Nutrition** off the Today screen has no calories, macros, water or food diary (its tab icon is a sun rather than a knife and fork), and with **Steps** off no Steps card; **Live tracking** off takes the live location switch off the Record screen and the Watch, and the live tracking section out of Settings; **Friends** off takes the Friends section out of Settings and the Whose picker off Activities; **Gear** off takes the bike picker off the Record screen and the Watch; and the Apple Health switches show only the figures for a feature that's on (workouts always). A figure already being sent from Apple Health keeps going up while its feature is off, so its page is up to date when you turn it back on, unless Steps, Weight, Recovery and Nutrition are all off. The API endpoints of a feature that's off answer `403` with `feature_off` naming it.

## Data and volumes

| Path (in the container) | Contents |
|---|---|
| `/data/bike.db` | The SQLite database (WAL mode) — rides, food, weight, settings. Keys, passwords and tokens you enter (AI, MQTT, Home Assistant, friends' feed tokens, the Garmin email) are stored encrypted. |
| `/data/avatars/` | Profile photos. |
| `/data/foodimg/` | Food photos fetched or uploaded. |
| `/data/bikeimg/` | Bike, shoe and other gear photos. |
| `/data/rideimg/` | Photos added to activities (or brought in from a Strava export), and videos from a Strava export. |
| `/data/strava_exports/` | The latest Strava export imported, kept for **Import again**. Not in backups. |
| `/data/logs/` | `headwind.log` and its rotated copies. |
| `/data/.secret_key`, `/data/.admin_login` | The generated session key, and the login: username, a scrypt hash of the password, and a scrypt hash of the environment's credentials it was saved under (mode 600). |
| `/data/prepared-downloads/` | A backup or a copy for troubleshooting while it's waiting to be downloaded (a day at most). Emptied at every start. Not in backups. |
| `/data/.secrets_key` | The key those saved secrets, and the Garmin token file, are encrypted with (mode 600). Not in backups unless you tick **Include the secrets key**: otherwise keep a copy to move to another server with them. |
| `/app/.garmin_tokens/` | Garmin login tokens (so MFA isn't needed every sync), encrypted with `.secrets_key`: a copy of this folder without the data folder doesn't sign anyone in. |

To use an auto-import folder in Docker, mount it and name it in the environment, for example `- /path/to/Dropbox/Apps/WahooFitness:/import` under `volumes:` and `HEADWIND_IMPORT_DIR=/import`. The container runs as user 1000, which needs write access to the folder to move each file into `imported/` or `failed/`. Without it the files stay where they are, and Headwind remembers which it has read so each is imported once.
