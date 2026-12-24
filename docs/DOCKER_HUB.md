# Headwind

**Your rides and runs. Your food. Your hardware. Your friends.**

Self-hosted training analytics for cycling, running, swimming and every other sport, plus nutrition and body tracking. No cloud, no subscription, no account, and nothing sent back to the developer.

👉 **[Try the live demo](https://headwind-demo.atombrake.info)**: no sign-up. It shows a made-up athlete's two years of activities and resets every night.

![Headwind: every sport, your data](https://raw.githubusercontent.com/AtomBrake/headwind/main/docs/promo/headwind-hero.jpg)

## What it does

- **Activities:** import from Garmin Connect, FIT/GPX/TCX files or a Strava export. See maps, heart rate, power and pace, weather and wind, splits and laps, best times and records for each sport, segments and leaderboards, saved routes, goals, challenges and a heatmap of everywhere you've been.
- **Gear:** bikes, shoes and other kit, plus the distance on parts that wear out (chains, tyres, cassettes...), a service log and alerts when something is due.
- **Nutrition and body:** a food diary with barcode scanning, saved meals, water, a weight trend and calorie goals that take your training into account.
- **Coaching and automation:** optional AI analysis of each activity using your own API key or a local Ollama, Home Assistant sensors over MQTT, and push notifications through ntfy.
- **Friends without a central server:** link your Headwind straight to a friend's to share activities, leaderboards, the heatmap and challenges.

Your data is one SQLite file in one folder, which you can copy, back up and look inside. You can turn off the parts you don't use under **Settings → Features and sports**.

## Quick start

`docker-compose.yml`:

```yaml
services:
  headwind:
    image: atombrake/headwind:beta
    container_name: headwind
    ports:
      - "5001:5001"
    volumes:
      - ./data:/data
      - ./garmin_tokens:/app/.garmin_tokens
    environment:
      - DATABASE_URL=/data/bike.db
      - TZ=Europe/London          # your time zone
    restart: unless-stopped
```

```bash
docker compose up -d
docker logs headwind 2>&1 | grep -A3 "generated one"
```

Open **http://localhost:5001** and sign in as `admin` with the password the log printed. It's printed only once. A setup wizard then asks you to choose your username (from your name) and, if you like, your own password, pick your units and, if you like, connect Garmin and Home Assistant.

Or with `docker run`:

```bash
docker run -d --name headwind -p 5001:5001 \
  -v "$PWD/data:/data" -v "$PWD/garmin_tokens:/app/.garmin_tokens" \
  -e DATABASE_URL=/data/bike.db \
  --restart unless-stopped atombrake/headwind:beta
```

Or in **Docker Desktop**: pull `atombrake/headwind:beta`, press **Run** on it under **Images**, and open **Optional settings** first, as Docker Desktop leaves these empty:

- **Ports:** type `5001` in the **Host port** box. Left empty, the port isn't published and the page won't open.
- **Volumes:** a folder of yours for `/data`, and another for `/app/.garmin_tokens` (see [Volumes](#volumes)). Without them your data goes when the container is deleted, as it is to upgrade.

The password is in the container's **Logs** tab.

## Tags

| Tag | What it is |
|---|---|
| `beta` | The newest release. |
| `0.7.73-beta`, etc. | One release, for staying on it. |

Images are built for **amd64 and arm64**, so they run on a Raspberry Pi 4 or 5 with a 64-bit OS as well. There's no `latest` tag until a release comes out of beta. The same images are on the GitHub Container Registry as `ghcr.io/atombrake/headwind`.

## Volumes

| Path in the container | What's in it |
|---|---|
| `/data` | The database, photos, logs and the keys Headwind generates. **Back this up.** |
| `/app/.garmin_tokens` | The saved Garmin sign-in, so you don't have to pass MFA on every sync. |

The app runs as uid/gid 1000, not root. At each start the container hands over any files in these folders that belong to someone else.

The image has no shell or package manager: only Python, the app and its libraries, on a distroless Debian 13 base. So `docker exec -it headwind sh` doesn't work. To look inside, use `docker exec -it headwind python`, or `docker run --rm -it --entrypoint python atombrake/headwind:beta`; Docker Desktop's `docker debug headwind`, where it's offered, adds a shell beside the container.

## Environment variables

You only need these if you want to change the defaults. Everything else, including Garmin, MQTT, AI keys and the address others reach you at, is set inside the app.

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `/data/bike.db` | Where the database lives. |
| `APP_USERNAME` | `admin` | The first login's username. The setup wizard replaces it with yours; set it here only to choose it before the first start. |
| `APP_PASSWORD` | generated | Login password. If you leave it blank, Headwind generates one and prints it once in the log. |
| `SECRET_KEY` | generated | The key that signs sessions. If you leave it blank, Headwind generates one and keeps it in `/data`. |
| `TZ` | UTC | Default time zone. You can override it in the app. |
| `SESSION_COOKIE_SECURE` | `false` | Set to `true` when you serve Headwind over HTTPS. |
| `WEB_WORKERS` | `2` | Processes serving pages, at about 120 MB each. `1` suits a small machine. |
| `LOG_LEVEL` | `INFO` | Set to `DEBUG` while you're chasing a fault. Logs go to `/data/logs`. |

The full list is in [Configuration](https://github.com/AtomBrake/headwind/blob/main/docs/CONFIGURATION.md#environment-variables).

## Before you rely on it

- **It's a beta.** Back up `/data` before you upgrade and before you import years of history.
- **One login, for one person.** A Headwind holds one person's activities, and it isn't a multi-user system: a second person needs a second container of their own, with another name, port and data folder, and the two link as friends. [Here are the steps.](https://github.com/AtomBrake/headwind/blob/main/docs/INSTALL.md#a-headwind-for-a-second-person)
- **Don't put it on the internet without HTTPS.** [Putting it on the internet safely](https://github.com/AtomBrake/headwind/blob/main/docs/REMOTE-ACCESS.md) explains how, with a Cloudflare Tunnel or another reverse proxy.
- **Moving from the original Headwind** (`lordmerchant99/headwind`)? Point the same `./data` folder at this image, and the database is brought up to date at the first start. [Read the steps first.](https://github.com/AtomBrake/headwind/blob/main/docs/MOVING.md#moving-from-the-original-headwind)

## More

- **Source, full documentation and changelog:** [github.com/AtomBrake/headwind](https://github.com/AtomBrake/headwind)
- **Bugs and ideas:** [open an issue](https://github.com/AtomBrake/headwind/issues)
- **Licence:** MIT. Built on [lordmaa's original Headwind](https://github.com/lordmaa/headwind).
