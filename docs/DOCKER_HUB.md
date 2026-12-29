# Headwind

**Your rides and runs. Your food. Your hardware. Your friends.**

Headwind is a self-hosted app for training analytics, nutrition and body tracking. It is for cycling, running, swimming and all other sports. It has no cloud service, no subscription and no account, and it sends nothing to the developer.

👉 **[Try the live demo](https://headwind-demo.atombrake.info)**: you do not need an account. The demo shows two years of activities for an athlete who is not real, and it resets each night.

![Headwind: every sport, your data](https://raw.githubusercontent.com/AtomBrake/headwind/main/docs/promo/headwind-hero.jpg)

## What it does

- **Activities:** import from Garmin Connect, from FIT, GPX or TCX files, or from a Strava export. See maps, heart rate, power, pace, weather, wind, splits and laps. See best times and records for each sport. Use segments, leaderboards, saved routes, goals, challenges and a heatmap of all the places where you were.
- **Gear:** record bikes, shoes and other kit. See the distance on parts that wear out, such as chains, tyres and cassettes. Use a service log, and get alerts when a service is due.
- **Nutrition and body:** use a food diary with a barcode scanner, saved meals and water. See a weight trend, and set calorie goals that include your training.
- **Coaching and automation:** get an optional AI analysis of each activity, with your own API key or a local Ollama. Send sensors to Home Assistant through MQTT, and get push notifications through ntfy.
- **Friends without a central server:** link your Headwind directly to the Headwind of a friend. You then share activities, leaderboards, the heatmap and challenges.

Your data is one SQLite file in one folder. You can copy it, back it up and look inside it. You can turn off the parts that you do not use under **Settings → Features and sports**.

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

1. Open **http://localhost:5001**.
2. Sign in as `admin`, with the password from the log. The log shows the password only one time.
3. Follow the setup wizard. It asks for your username (it suggests one from your name) and your units. The wizard also asks for your own password, because the generated password is only for the first sign-in. You can also connect Garmin and Home Assistant, which is optional.

As an alternative, use `docker run`:

```bash
docker run -d --name headwind -p 5001:5001 \
  -v "$PWD/data:/data" -v "$PWD/garmin_tokens:/app/.garmin_tokens" \
  -e DATABASE_URL=/data/bike.db \
  --restart unless-stopped atombrake/headwind:beta
```

As a second alternative, use **Docker Desktop**:

1. Pull `atombrake/headwind:beta`.
2. Under **Images**, press **Run** on the image.
3. Open **Optional settings**. Docker Desktop leaves these settings empty:
   - **Ports:** type `5001` in the **Host port** box. If this box is empty, Docker does not publish the port, and the page does not open.
   - **Volumes:** set one of your folders for `/data`, and a second folder for `/app/.garmin_tokens` (see [Volumes](#volumes)). Without these folders, you lose your data when you delete the container, which is a step in each upgrade.
4. Press **Run**. The password is in the **Logs** tab of the container.

## Tags

| Tag | What it is |
|---|---|
| `beta` | The newest release. |
| `0.7.73-beta`, etc. | One release. Use it to stay on that release. |

There are images for **amd64 and arm64**, so they also run on a Raspberry Pi 4 or 5 with a 64-bit OS. There is no `latest` tag until a release comes out of beta. The same images are on the GitHub Container Registry as `ghcr.io/atombrake/headwind`.

## Volumes

| Path in the container | Contents |
|---|---|
| `/data` | The database, photos, logs and the keys that Headwind generates. **Make backups of this folder.** |
| `/app/.garmin_tokens` | The saved Garmin sign-in, so that Garmin does not ask for MFA at each sync. |

The app runs as uid/gid 1000, and not as root. At each start, if files in these folders belong to a different user, the container gives them to this user.

The image has only Python, the app and its libraries, on a distroless Debian 13 base. It has no shell and no package manager, so `docker exec -it headwind sh` does not work. To look inside, use `docker exec -it headwind python`, or `docker run --rm -it --entrypoint python atombrake/headwind:beta`. If your Docker Desktop has `docker debug headwind`, it adds a shell adjacent to the container.

## Environment variables

Use these variables only to change the defaults. You set all other options in the app, and these include Garmin, MQTT, the AI keys and your outside address.

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `/data/bike.db` | The path of the database. |
| `APP_USERNAME` | `admin` | The username of the first login. The setup wizard replaces it with yours. Set it here only to select it before the first start. |
| `APP_PASSWORD` | generated | The login password. If it is blank, Headwind generates a password and shows it one time in the log. |
| `SECRET_KEY` | generated | The key that signs sessions. If it is blank, Headwind generates a key and keeps it in `/data`. |
| `TZ` | UTC | The default time zone. You can change it in the app. |
| `SESSION_COOKIE_SECURE` | `false` | Set it to `true` when you use HTTPS. |
| `WEB_WORKERS` | `2` | The number of processes that supply pages. Each uses approximately 120 MB. Use `1` on a small machine. |
| `LOG_LEVEL` | `INFO` | Set it to `DEBUG` while you look for a fault. The logs are in `/data/logs`. |

The full list is in [Configuration](https://github.com/AtomBrake/headwind/blob/main/docs/CONFIGURATION.md#environment-variables).

## Before you rely on it

- **Headwind is a beta.** Make a backup of `/data` before you upgrade, and before you import years of history.
- **There is one login, for one person.** A Headwind holds the activities of one person. It is not a multi-user system. A second person needs a second container, with a different name, port and data folder, and you link the two as friends. [See the procedure.](https://github.com/AtomBrake/headwind/blob/main/docs/INSTALL.md#a-headwind-for-a-second-person)
- **Do not connect Headwind to the internet without HTTPS.** [Putting it on the internet safely](https://github.com/AtomBrake/headwind/blob/main/docs/REMOTE-ACCESS.md) tells you how to use a Cloudflare Tunnel or a different reverse proxy.
- **You can move from the original Headwind** (`lordmerchant99/headwind`). Use the same `./data` folder with this image. Headwind updates the database at the first start. [Read the procedure first.](https://github.com/AtomBrake/headwind/blob/main/docs/MOVING.md#moving-from-the-original-headwind)

## More

- **Source, full documentation and changelog:** [github.com/AtomBrake/headwind](https://github.com/AtomBrake/headwind)
- **Bugs and ideas:** [open an issue](https://github.com/AtomBrake/headwind/issues)
- **Licence:** MIT. Headwind started from [lordmaa's original Headwind](https://github.com/lordmaa/headwind).
