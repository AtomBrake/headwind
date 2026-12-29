# Configuration

[← Headwind](../README.md)

## Environment variables

Set these variables in a `.env` file adjacent to `docker-compose.yml`, which Compose reads automatically. As an alternative, set them in the environment of your service.

| Variable | Default | What it does |
|---|---|---|
| `SECRET_KEY` | generated | The key that signs sessions. If it is blank or a known placeholder, Headwind generates a random key and keeps it in the data folder. |
| `APP_USERNAME` | `admin` | The username of the first login. The setup wizard replaces it with your own username, and keeps that in `.admin_login` with the password. Set it here only to select it before the first start. The wizard then offers it without changes. Not set, blank and `admin` are the same login. |
| `APP_PASSWORD` | generated | The login password. If it is blank or a known placeholder, Headwind generates a random password and shows it one time in the logs. If you change the password in **Settings**, Headwind keeps it (as a hash, in `.admin_login`) when you recreate the container. If you then edit this value, the value here replaces it. Use this method if you forget your password. Headwind never writes the password to `.env`. |
| `APP_URL` | `http://localhost:5001` | The address at which other people and your phone connect to this instance. Headwind uses it until you save an address under **Settings → Address and login**. It is easier to set the address there: the setup wizard asks for it, and a restart is not necessary. |
| `DATABASE_URL` | `/data/bike.db` (Docker) | The path to the SQLite database. |
| `HEADWIND_IMPORT_DIR` | *(unset)* | A folder from which Headwind imports activity files when they appear (see **Auto-import folder** under [Activities and import](FEATURES.md#activities-and-import)). In Docker, use the path in the container, such as `/import`. |
| `RIDE_UPLOAD_TOKEN` | *(unset)* | Turns on `POST /import/api/upload-ride`, which the `X-Upload-Token` header authenticates. If it is not set, this endpoint is off. |
| `SESSION_COOKIE_SECURE` | `false` | Set it to `true` when you use HTTPS only. The browser then never keeps or sends the login cookie through plain HTTP. If it is `false`, Headwind still protects the cookie in this way for each sign-in through HTTPS, and a sign-in through plain HTTP on your own network also works. |
| `TRUSTED_PROXIES` | private addresses | The addresses from which a reverse proxy can connect. Headwind accepts `X-Forwarded-*` headers only from these. See [Trusted proxies](#trusted-proxies). |
| `HEADWIND_MQTT_PREFIX` / `HEADWIND_MQTT_NAME` | *(unset)* | The MQTT prefix (the start of each topic and entity id), and the name of the Home Assistant device. You do not usually need them. Each Headwind selects its own prefix (see [Home Assistant / MQTT](INTEGRATIONS.md#home-assistant--mqtt)), and the device name comes from it. If you set the prefix here, it replaces the prefix in **Settings**. |
| `HEADWIND_MQTT_NUTRITION` | `1` | `0` publishes only the ride sensors, and not nutrition. |
| `BROUTER_URL` | *(unset)* | The address of the [BRouter](https://github.com/abrensch/brouter) server that finds routes for the route planner, for example `http://brouter:17777`. If it is not set, the planner joins waypoints with straight lines. See [Route planner](INSTALL.md#route-planner). |
| `HEADWIND_ENV` | `./.env` | The path of a different env file. Use it to run two instances from one code folder. |
| `WEB_WORKERS` | `2` | The number of processes that supply pages in Docker. Each process has 8 threads, so a slow page does not stop the others. Each process uses approximately 120 MB of memory. Use `1` on a machine with little memory. The background work always runs in a separate process. |
| `PORT` | `5001` | The port for `python3 app.py`. |
| `HEADWIND_DEBUG` | *(unset)* | `1` turns on the debug mode of Flask for `python3 app.py`, which then listens only on `127.0.0.1`. |
| `LOG_LEVEL` | `INFO` | The quantity of detail in the log. `DEBUG` adds each page load, and each call to Strava, Garmin, the weather, the food lookup and the AI. Use it while you look for a fault. |
| `LOG_DIR` | `logs` beside the database (`./data/logs` in Docker) | The folder for the log files. The file is `headwind.log`. Headwind starts a new file at 5 MB and keeps 5 old files. `off` sends the log only to the console. |
| `LOG_FORMAT` | text | `json` writes one JSON object on each line, for a log collector. |

### Trusted proxies

`TRUSTED_PROXIES` is a list of addresses or networks with commas between them, for example `203.0.113.7` or `10.8.0.0/24`. It can also be `none`.

If it is not set, Headwind trusts all loopback and private addresses. These include a proxy on the same machine, on your LAN or on the Docker network, and a local tunnel. The log records the first forwarded request from a private address that is not loopback, one time.

Set it in these conditions:

- Your proxy connects to Headwind from a public address.
- You want to remove the risk that [Other reverse proxies](REMOTE-ACCESS.md#other-reverse-proxies) describes. Set it to the address of your proxy.

## Settings inside the app

You set all other options under **Settings**, and not in `.env`. The page opens with a list of its pages, in four groups:

- **You**: display, features and sports, body and calories.
- **Connections**: phones, Garmin, Home Assistant, AI.
- **Activities**: maps and climbs, privacy and sharing.
- **Server**: address and login, notifications and email, backup and export, updates, status and logs.

**Find a setting** finds each setting by its name or by a related word. The settings include:

- the Garmin sign-in
- the MQTT broker, and the URL, token and mappings of Home Assistant
- the AI provider, key and model
- the optional map keys
- **Place search**, which sets where Headwind finds place names: the Nominatim server of OpenStreetMap, your own server, or none
- the ntfy topic for notifications
- the **outside address**: phones pair with it, friends sync from it, and notification links open it
- the coaching personality and goals
- display units, the home time zone, and how Headwind counts this week and this month
- the appearance (Auto, Light or Dark)
- the features that are on ([Turning features off](#turning-features-off))
- your login details and backups
- the **calorie burn adjustment**: a percentage that Headwind subtracts from each burn estimate when it arrives. You can reverse it (see the changelog).

The calorie and macro goals are under **Nutrition → Goals**. The friend sync is under **Friends → Auto-Sync**.

## Turning features off

If you do not use a feature, for example the food diary or the bike maintenance, turn it off in **Settings → Features and sports**:

| Switch | What goes off |
|---|---|
| **Health** | Nutrition, Steps, Weight and Recovery together, and the Health heading in the sidebar. This switch does not change the four switches below. When you turn Health on again, they have the same values as before. |
| &nbsp;&nbsp;**Nutrition** | The food diary, water and the calorie goals. Also the **Settings → Body and calories** profile, from which Headwind calculates the goals. |
| &nbsp;&nbsp;**Steps** | The Steps page. If Steps is off and Nutrition is on, the calorie goals count only your exercise allowance, and not your step goal. |
| &nbsp;&nbsp;**Weight** | The Weight page and its backfill page. While Nutrition is on, it continues to use weigh-ins for its goals. |
| &nbsp;&nbsp;**Recovery** | The Recovery page, the **Recovery Today** card on the dashboard, and the recovery notes of the AI coach. |
| **Gear** | Bikes, shoes and other kit, and their selection on an activity. Activities keep the bike that they had. |
| &nbsp;&nbsp;**Gear maintenance** | The parts, wear and service log on a bike, the replace-at distance of kit, the due list on the dashboard, and the alerts. Bikes, kit and their distances stay. |
| **Gallery** | The Gallery page. Your photos and videos stay on the pages of your activities, and you can continue to add more there. |
| **Analytics** | The Analytics page. The dashboard keeps its totals. Its tiles then open the list of activities on the dashboard. |
| **Segments** | Segments and leaderboards, the efforts of an activity, and segments in the notes of the AI coach. |
| **Routes** | Saved routes, and **Save as route** on an activity. |
| **Heatmap** | The heatmap. |
| **Goals** | Your weekly, monthly and yearly goals, and their card on the dashboard. |
| **Challenges** | The Challenges page, and the races on the Goals card of the dashboard. You stay in the races of your friends while this switch is off, so they are up to date when you turn it on again. If you turned Goals off before Challenges had its own switch, Challenges is also off. |
| **Training** | The Training pages, with planned workouts, training plans, and your fitness and form. Also the training load of an activity. |
| **AI coach** | The coaching notes on an activity, and the analysis of new activities when they arrive. The AI Coach page is part of Training. If **Training** is off, the page is in the sidebar. |
| **Friends** | The Friends page, the activities of friends, and the automatic sync. Also the feed that the Headwinds of your friends read from yours: they get an error until you turn Friends on again. |
| **Live tracking** | The start of live tracking links from the phone, and the contacts who get them by email, with their safety alerts. A link that is already on continues until it ends. |
| **Route planner** | The page to plan a route on the map. To open it, select **Plan a route** on the Routes page. If **Routes** is off, the planner is in the sidebar. Your saved routes do not need it. |
| **Roughness** | The road roughness map. It is not in the sidebar yet, but it is at `/roughness`. |

When you turn a feature off, it goes from the sidebar and the dashboard. Its pages tell you that it is off in Settings. Its background work also stops:

- The Garmin sync stops reading the daily health figures when Recovery, Steps and Nutrition are all off.
- The Garmin sync stops reading the weigh-ins when Weight and Nutrition are both off.
- The part alerts, the AI analysis of new activities and the friend sync stop with their features.
- Headwind removes the Home Assistant entities of the feature.

Headwind deletes no data. When you turn the feature on again, its data, pages and entities come back without changes.

**The iPhone, Watch and Android apps** use the same switches. The apps read them from `GET /api/v1/ping` (`features_off`) when they open or come back to the front.

| Feature that is off | Effect in the apps |
|---|---|
| **Nutrition** | The Today screen has no calories, macros, water or food diary. Its tab icon is a sun, not a knife and fork. |
| **Steps** | The Today screen has no Steps card. |
| **Live tracking** | The Record screen and the Watch have no live location switch. Settings has no live tracking section. |
| **Friends** | Settings has no Friends section. Activities has no Whose picker. |
| **Gear** | The Record screen and the Watch have no bike picker. |
| **Gallery** | Activities has no Gallery row at the top of the list. |

The Apple Health switches show only the figures for features that are on. The switch for workouts always shows. If the app already sends a figure from Apple Health, it continues to send it while the feature is off. The page is then up to date when you turn the feature on again. The app stops only if Steps, Weight, Recovery and Nutrition are all off.

If a feature is off, its API endpoints answer `403`, with the name of the feature in `feature_off`.

## Data and volumes

| Path (in the container) | Contents |
|---|---|
| `/data/bike.db` | The SQLite database (WAL mode): rides, food, weight and settings. Headwind encrypts the keys, passwords and tokens that you enter (AI, MQTT, Home Assistant, the feed tokens of friends, the Garmin email). |
| `/data/avatars/` | Profile photos. |
| `/data/foodimg/` | Food photos that Headwind downloaded or you uploaded. |
| `/data/bikeimg/` | Photos of bikes, shoes and other gear. |
| `/data/rideimg/` | Photos and videos that you added to activities or that came from a Strava export. |
| `/data/strava_exports/` | The latest Strava export that you imported, for **Import again**. It is not in backups. |
| `/data/logs/` | `headwind.log` and its older copies. |
| `/data/.secret_key`, `/data/.admin_login` | The generated session key, and the login (mode 600). The login has the username, a scrypt hash of the password, and a scrypt hash of the environment credentials at the time of the save. |
| `/data/prepared-downloads/` | A backup, or a copy for troubleshooting, that you can download (for a maximum of one day). Headwind empties this folder at each start. It is not in backups. |
| `/data/.secrets_key` | The key that encrypts the saved secrets and the Garmin token file (mode 600). It is not in backups, unless you select **Include the secrets key**. If you do not include it, keep a copy, so that you can move the secrets to a different server. |
| `/app/.garmin_tokens/` | The Garmin login tokens, so that Garmin does not ask for MFA at each sync. `.secrets_key` encrypts them. A copy of this folder without the data folder cannot sign in. |

To use an auto-import folder in Docker:

1. Mount the folder. For example, add `- /path/to/Dropbox/Apps/WahooFitness:/import` under `volumes:`.
2. Set `HEADWIND_IMPORT_DIR=/import` in the environment.
3. Give user 1000 write permission to the folder. The container runs as this user, and moves each file into `imported/` or `failed/`.

Without write permission, the files stay where they are. Headwind remembers which files it read, so it imports each file only one time.
