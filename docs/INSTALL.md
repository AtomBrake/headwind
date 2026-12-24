# Install

[← Headwind](../README.md)

Headwind runs as a Docker image, the same one on a Windows PC, a Mac, a Raspberry Pi or a Linux server, so everyone runs what's been tested. [From source](DEVELOPMENT.md#from-source) is for development. Coming from the original Headwind or the old Windows app? See [Moving to Headwind](MOVING.md).

## Docker

You need Docker with the Compose plugin: how to get it on [Windows](#windows), a [Mac](#mac), a [Raspberry Pi](#raspberry-pi) or [Linux](#linux) is below. Then, with no clone required:

```bash
mkdir headwind && cd headwind
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example

docker compose up -d
```

### Windows

Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/), which is free for personal use and small businesses. It needs 64-bit Windows 10 or 11, virtualisation turned on in the BIOS (often called Intel VT-x, AMD-V or SVM), and about 4 GB of RAM to spare. It turns on WSL 2 as it installs, which may ask you to restart. Start Docker Desktop (you can skip signing in), and in its **Settings → General** tick **Start Docker Desktop when you sign in to your computer**, so Headwind is back after a restart. Then, in PowerShell, where `curl` is spelled `curl.exe`:

```powershell
mkdir headwind
cd headwind
curl.exe -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
curl.exe -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example
docker compose up -d
```

The generated password is in the container's **Logs** tab in Docker Desktop, as well as in `docker logs headwind`.

### Mac

Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/) (free for personal use and small businesses), or [OrbStack](https://orbstack.dev), a lighter alternative (free for personal use). Either brings the Compose plugin, on Apple silicon or Intel. Then the steps above, in Terminal.

### Raspberry Pi

A Raspberry Pi 4 or 5 with the **64-bit** Raspberry Pi OS: the image is built for arm64 and has no 32-bit build. Install Docker with its install script, let yourself use it without `sudo`, then log out and in again:

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
```

Then the steps above. The arm64 image is new: if something misbehaves, please report it. Tips:

- Keep `./data` on an SSD or good SD card; SQLite is happiest on reliable storage.
- Expect the first Garmin history sync and weather backfill to take longer than on a PC.
- Running **Watchtower** will keep the image current automatically — convenient, but updates then happen without you watching.

### Linux

Install Docker Engine and the Compose plugin from [Docker's own packages](https://docs.docker.com/engine/install/) for your distribution (a distribution's own package is often older, or lacks the Compose plugin), then the steps above.

## After the first start

Open **http://localhost:5001**. On the first start Headwind generates a random signing key and an admin password and prints it **once** in the logs:

```bash
docker logs headwind 2>&1 | grep -A3 "generated one"
```

Sign in with `admin` and that password. The setup wizard then asks for your own username (it starts as your name, lower-case with no spaces) and, if you like, your own password (at least 10 characters); you can change either later under **Settings → Address and login**. The generated password stops working once you choose your own, and `admin` once you have your username: update your browser's saved login. Headwind keeps only a hash of the password, so it can't show it to you again. To choose your own credentials instead, copy `.env.example` to `.env` and set `SECRET_KEY`, `APP_USERNAME` and `APP_PASSWORD` *before* the first `docker compose up`: the wizard then offers your `APP_USERNAME` as it is.

Data lives in `./data` (database, avatars, food photos, the saved login) and `./garmin_tokens`, next to your `docker-compose.yml`, so it survives restarts and upgrades.

**It runs as a user, not root.** The app runs as `headwind` (uid and gid 1000), so on a Linux host the files in `./data` and `./garmin_tokens` belong to uid 1000. Folders made by an older image belong to root: at each start, before giving up root, the container hands over whatever isn't the user's yet (only those files, so later starts are quick). If it can't, for example because a folder is mounted read-only, or it's on NFS that maps root to nobody, it says so in the log and carries on as root, as older images did. To choose the user yourself, give the folders to that user first and set `user: "1000:1000"` (or your own ids) in the Compose file, or pass `--user` to `docker run`. The container then changes no ownership.

**There's no shell inside.** The image holds Python, the app and the libraries they load, on Google's [distroless](https://github.com/GoogleContainerTools/distroless) Debian 13 base, and no shell, package manager or other tools. So `docker exec -it headwind sh` (or `bash`) doesn't work. To look inside, use Python: `docker exec -it headwind python` in the running container, or `docker run --rm -it --entrypoint python atombrake/headwind:beta` for a container of its own (add your `-v` folders to see your data). Where Docker Desktop offers it, `docker debug headwind` opens a shell with the usual tools beside the container, without changing the image.

**Health check.** The image checks `/login` every 30 seconds, and `docker ps` shows `healthy` once it answers. The first start on a new version brings the database up to date before the web server starts, which can take minutes on a big one, so the container shows `starting` for up to 30 minutes before a failed check counts. Don't restart it meanwhile: the data is safe if you do, but some of the work starts again. A database a newer Headwind has opened is refused, with the reason in `docker logs`, rather than changed.

## Docker Desktop without Compose

Search for `atombrake/headwind` in Docker Desktop, pull the `beta` tag, and press **Run** on it under **Images**. Open **Optional settings** before **Run**, as Docker Desktop leaves these empty and an image can't fill them in:

- **Ports:** type `5001` in the **Host port** box beside `5001/tcp`. Left empty, the port isn't published and **http://localhost:5001** doesn't answer.
- **Volumes:** a folder of yours (e.g. `C:\headwind\data`) as the host path for the container path `/data`, and another (e.g. `C:\headwind\garmin_tokens`) for `/app/.garmin_tokens`. Without them your data is inside the container, and it goes when the container is deleted, as it is to upgrade.
- **Environment variables** (optional): `TZ`, and any others from `.env.example`.

The generated password is in the container's **Logs** tab. To upgrade, pull the image again, delete the container, and run the new one with the same settings. Compose remembers all this for you, so it's the easier way if you're happy to use a terminal.

## From outside your home

To reach it from outside your home, at an HTTPS address, add a Cloudflare Tunnel: see [Putting it on the internet safely](REMOTE-ACCESS.md#recommended-cloudflare-tunnel).

## Which image tag to run

Images are published for **amd64 and arm64** on the GitHub Container Registry as [`ghcr.io/atombrake/headwind`](https://github.com/AtomBrake/headwind/pkgs/container/headwind), and on Docker Hub as [`atombrake/headwind`](https://hub.docker.com/r/atombrake/headwind), where Docker Desktop's search finds it. Both carry the same image and tags. Which tag to run:

| Tag | What you get |
|---|---|
| `beta` | Each release as it comes out, beta or stable: new things first, for people happy to report problems. What `docker-compose.yml` uses. |
| `latest` | Stable releases only: a beta that has run for a while without trouble, plus fixes. There's no `latest` until the first stable release. |
| `1`, `1.0` | The newest stable of that major or minor version, once there is one. |
| a version, e.g. `0.7.77-beta` | That release and nothing newer, to stay on one. |
| `dev` | What's coming in the next release, built from each change. **For testing only:** it can break, and a database it has changed may not open on the release before it. Run it on a copy of your data. |

**Settings → Updates → Release channel** sets which releases the update check tells you about: Stable, Beta or Dev. It starts as the one your image belongs to. It doesn't change what you run: change the tag in your `docker-compose.yml` to switch. Headwind checks once a day and shows a notice at the top of every page when there's a newer one; **Check every day**, beside it, turns that off.

## A Headwind for a second person

Each Headwind is one person's: one login, one athlete, one set of stats. For someone else in your house or club, run a second Headwind beside yours, a container of its own, and link the two as friends to see each other's activities, share segment leaderboards and race in challenges. The second one has its own data, login, Garmin account, phone and backups. Here it's for Sam, on the same machine:

1. **A folder of its own, with its own name.** Compose names a project after its folder, so a second folder also called `headwind` would take over the first one's container. Fetch the same two files into it:

   ```bash
   mkdir headwind-sam && cd headwind-sam
   curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
   curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example
   ```

2. **Another name, port and address.** In this folder's `docker-compose.yml`, change three lines: `container_name: headwind-sam`, the port to `"5002:5001"` (the first number is the one you open; the second stays `5001`), and `APP_URL=http://localhost:5002`. For a third, take `5003` and so on: any free port in 5002–5099 but 5060 and 5061, which browsers refuse to open (as they do 6000 and 6665–6669), so the page fails to load as if Headwind were down. Leave `./data` and `./garmin_tokens` as they are: they're inside this folder, so its data is its own. (If you use named volumes instead, give these two names of their own.)
3. **Its own setup wizard.** `docker compose up -d`, read its password with `docker logs headwind-sam 2>&1 | grep -A3 "generated one"`, open **http://localhost:5002** and go through the [setup wizard](#the-setup-wizard) with Sam's name (or **Upload Backup** on its first page, to restore a zip made by [Move to their own Headwind](MOVING.md#moving-an-athlete-to-a-headwind-of-their-own)).
4. **Link the two as [friends](INTEGRATIONS.md#friends-peer-to-peer).** On each Headwind, **Friends → Create Code**, and paste it into the other's **Friends → Add a Friend**. A code carries the address it was made at, and inside a container `localhost` is that container, so make each code with the page open at the machine's network address (such as `http://192.168.1.20:5001`, and `:5002` for Sam's), or at its https outside address. Away from home, each needs an https [outside address](REMOTE-ACCESS.md) of its own.

Upgrades, backups and settings are per Headwind: `docker compose pull && docker compose up -d` in each folder. Both can be open in one browser at once, each signed in on its own. A few things to keep apart:

- **Home Assistant over MQTT** needs nothing: each Headwind picks a prefix of its own for its entities when its broker is saved, and warns if another uses it ([Home Assistant / MQTT](INTEGRATIONS.md#home-assistant--mqtt)).
- **Health data in** from Home Assistant (weight and body figures) is set up on each Headwind: point Sam's at Sam's scale's sensors, not yours.
- **An auto-import folder** (`HEADWIND_IMPORT_DIR`) for each, not one shared: a file goes to whichever Headwind looks first, which moves it out of the other's sight, and in a folder neither can move files out of, both import everything.
- **Sign-in cookies:** a browser sends a machine's cookies to every port on it, so each Headwind also receives the other's sign-in cookie. It can't use it: each cookie has a name of its own and is signed with its own Headwind's key. Only whoever runs the machine could see it, and they hold both data folders anyway. A hostname of its own for each (its tunnel's, say) keeps even that apart.
- **Memory:** each Headwind takes its own, about 120 MB per web worker. On a small Raspberry Pi, set `WEB_WORKERS=1` in each `.env`.
- **Cloudflare Tunnel:** give the second Headwind its own tunnel, hostname and token in its own `.env`, change both `container_name` lines in its compose file (`headwind-sam` and `headwind-sam-cloudflared`), and point its hostname at `headwind-sam:5001` ([Cloudflare Tunnel](REMOTE-ACCESS.md#recommended-cloudflare-tunnel)).
- **Docker Desktop without Compose:** run the image a second time with another container name (`headwind-sam`), another host port (`5002`) and two other folders.

## Portainer

Deploy as a stack using the Compose file from this repo and set `SECRET_KEY`, `APP_USERNAME` and `APP_PASSWORD` under **Environment variables**.

## The setup wizard

A new install walks you through six short steps. Everything except step 1 is skippable and can be changed later in **Settings**.

1. **Your name** — Headwind tracks one person. (Restoring from a backup is also offered here.)
2. **Units** — imperial (mi, mph, ft, st/lb) or metric.
3. **Outside address** — the https address you reach Headwind on from outside the house (a [Cloudflare Tunnel](REMOTE-ACCESS.md#recommended-cloudflare-tunnel) or another reverse proxy). The phone app pairs with it, friends' Headwinds sync from it and notification links open it. **Check** loads it from your browser. It starts with `APP_URL` when that's https; skip it if Headwind isn't reachable from outside yet.
4. **Garmin Connect** — optional. Enter your Garmin email and password; if Garmin asks for an MFA code you'll be prompted in the browser. The password is used only to sign in and isn't kept: Headwind keeps the sign-in tokens Garmin gives it, which renew themselves.
5. **Home Assistant** — optional. Connect to HA with a long-lived token, map health entities and pick a weather entity.
6. **Done** — you land on the dashboard.

No Garmin? Go to **Activities → Import** and drop in `.fit` / `.gpx` / `.tcx` files or a Strava export zip.
