# Install

[← Headwind](../README.md)

Headwind runs as a Docker image. The image is the same on a Windows PC, a Mac, a Raspberry Pi and a Linux server, so all users run the version that we tested. Installation [from source](DEVELOPMENT.md#from-source) is only for development. If you have the original Headwind or the old Windows app, see [Moving to Headwind](MOVING.md).

## Docker

You need Docker with the Compose plugin. The sections below tell you how to install it on [Windows](#windows), a [Mac](#mac), a [Raspberry Pi](#raspberry-pi) or [Linux](#linux). You do not need to clone the repository. When Docker is installed, run these commands:

```bash
mkdir headwind && cd headwind
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example

docker compose up -d
```

### Windows

Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/). It is free for personal use and for small businesses. It needs:

- 64-bit Windows 10 or 11
- virtualisation, set to on in the BIOS (frequently called Intel VT-x, AMD-V or SVM)
- approximately 4 GB of free RAM.

1. Install Docker Desktop. The installer turns on WSL 2, and it can ask you to restart the computer.
2. Start Docker Desktop. You do not need to sign in to it.
3. In **Settings → General**, select **Start Docker Desktop when you sign in to your computer**. Headwind then starts again after a restart.
4. Open PowerShell and run the commands below. In PowerShell, the name of `curl` is `curl.exe`.

```powershell
mkdir headwind
cd headwind
curl.exe -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
curl.exe -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example
docker compose up -d
```

The generated password is in the **Logs** tab of the container in Docker Desktop. It is also in `docker logs headwind`.

### Mac

1. Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/) (free for personal use and for small businesses). As an alternative, install [OrbStack](https://orbstack.dev), which uses fewer resources (free for personal use). Both include the Compose plugin, on Apple silicon and on Intel.
2. Open Terminal and run the commands in [Docker](#docker).

### Raspberry Pi

You need a Raspberry Pi 4 or 5 with the **64-bit** Raspberry Pi OS. The image is for arm64, and there is no 32-bit image.

1. Install Docker with its install script, and give yourself permission to use it without `sudo`:

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
```

2. Log out, and log in again.
3. Run the commands in [Docker](#docker).

Headwind has had only a small quantity of tests on a Raspberry Pi. If you find a fault, please report it. Recommendations:

- Keep `./data` on an SSD or on a good SD card, because SQLite needs reliable storage.
- The first Garmin history sync and the weather backfill take longer than on a PC.
- **Watchtower** can update the image automatically. But the updates then occur when you are not there to monitor them.

### Linux

1. Install Docker Engine and the Compose plugin from the [Docker packages](https://docs.docker.com/engine/install/) for your distribution. The package of the distribution itself is frequently older, or does not have the Compose plugin.
2. Run the commands in [Docker](#docker).

## After the first start

At the first start, Headwind generates a random signing key and an admin password. It shows the password **one time** in the logs:

```bash
docker logs headwind 2>&1 | grep -A3 "generated one"
```

1. Open **http://localhost:5001**.
2. Sign in with `admin` and the password from the log.
3. In the setup wizard, enter your username. The wizard suggests your name, in lower case and without spaces.
4. Enter your own password. It must have a minimum of 10 characters. Headwind refuses passwords that many people use.
5. Update the login that your browser saved.

The generated password is only for the first sign-in, and it stops working when you set your own password. When you set your username, `admin` stops working. You can change the two later under **Settings → Address and login**. Headwind keeps only a hash of the password, so it cannot show the password again.

To set your own username and password before the first start:

1. Copy `.env.example` to `.env`.
2. Set `SECRET_KEY`, `APP_USERNAME` and `APP_PASSWORD` in `.env`.
3. Run `docker compose up` for the first time. The wizard then offers your `APP_USERNAME` without changes.

The data is in `./data` (the database, avatars, food photos and the saved login) and in `./garmin_tokens`. These folders are adjacent to your `docker-compose.yml`, so the data stays there after restarts and upgrades.

**Headwind runs as a user, not as root.** The app runs as `headwind` (uid and gid 1000). Thus, on a Linux host, the files in `./data` and `./garmin_tokens` belong to uid 1000. An older image made folders that belong to root. At each start, before the container stops being root, it gives the files that do not belong to the user to that user. It changes only those files, so later starts are fast.

Sometimes the container cannot change the owner. For example, a folder is mounted as read-only, or it is on an NFS share that maps root to nobody. The container then writes this in the log and continues as root, as older images did.

To set the user yourself:

1. Give the folders to that user.
2. Set `user: "1000:1000"` (or your own ids) in the Compose file, or use `--user` with `docker run`.

The container then changes no owners.

**There is no shell in the image.** The image contains Python, the app and the libraries that they load, on the [distroless](https://github.com/GoogleContainerTools/distroless) Debian 13 base from Google. It has no shell, no package manager and no other tools. Thus `docker exec -it headwind sh` (or `bash`) does not work. To look inside, use one of these:

- `docker exec -it headwind python`, in the container that runs.
- `docker run --rm -it --entrypoint python atombrake/headwind:beta`, for a new container. Add your `-v` folders to see your data.
- `docker debug headwind`, if your Docker Desktop has it. It opens a shell with the usual tools adjacent to the container, and does not change the image.

**Health check.** The image checks `/login` each 30 seconds. `docker ps` shows `healthy` when the page answers. At the first start of a new version, Headwind updates the tables of the database before the web server starts. This usually takes some seconds. Then the pages open, and Headwind corrects your saved activities in the background. A bar at the top of each page shows the progress.

After a move from the original Headwind or from a version before 1.0, the first part can take some minutes for a large database. All pages then show **Headwind updates your data**, with a progress bar. When this part is complete, the page that you asked for opens automatically. The container can show `starting` for a maximum of 30 minutes before a failed check counts. Do not restart it during this time. A restart does not damage the data, but some of the work starts again.

If a newer Headwind opened the database before, an older Headwind does not open or change it. The reason is in `docker logs`.

## Docker Desktop without Compose

1. In Docker Desktop, search for `atombrake/headwind` and pull the `beta` tag.
2. Under **Images**, press **Run** on the image.
3. Open **Optional settings** before you press **Run** again. Docker Desktop leaves these settings empty, and an image cannot fill them.
4. Set these values:
   - **Ports:** type `5001` in the **Host port** box adjacent to `5001/tcp`. If this box is empty, Docker does not publish the port, and **http://localhost:5001** does not answer.
   - **Volumes:** set one of your folders (for example `C:\headwind\data`) as the host path for the container path `/data`. Set a second folder (for example `C:\headwind\garmin_tokens`) for `/app/.garmin_tokens`. Without these folders, your data is in the container. You then lose the data when you delete the container, which is a step in each upgrade.
   - **Environment variables** (optional): `TZ`, and other variables from `.env.example`.
5. Press **Run**.

The generated password is in the **Logs** tab of the container.

To upgrade:

1. Pull the image again.
2. Delete the container.
3. Run the new container with the same settings.

Compose keeps all these settings for you. Thus it is the easier method if you can use a terminal.

## From outside your home

To use Headwind from outside your home, at an HTTPS address, add a Cloudflare Tunnel. See [Putting it on the internet safely](REMOTE-ACCESS.md#recommended-cloudflare-tunnel).

## Which image tag to run

There are images for **amd64 and arm64**. They are on the GitHub Container Registry as [`ghcr.io/atombrake/headwind`](https://github.com/AtomBrake/headwind/pkgs/container/headwind), and on Docker Hub as [`atombrake/headwind`](https://hub.docker.com/r/atombrake/headwind), where the search in Docker Desktop finds them. The images and tags are the same in the two places.

| Tag | What you get |
|---|---|
| `beta` | Each release when it comes out, beta or stable. New functions come here first. Use it if you are happy to report problems. `docker-compose.yml` uses this tag. |
| `latest` | Stable releases only: a beta that ran for some time without problems, plus corrections. There is no `latest` tag until the first stable release. |
| `1`, `1.0` | The newest stable release of that major or minor version, when there is one. |
| a version, e.g. `0.7.77-beta` | That release only. Use it to stay on one release. |
| `dev` | The contents of the next release, built from each change. **For tests only:** it can fail, and the release before it possibly cannot open a database that it changed. Use it with a copy of your data. |

**Settings → Updates → Release channel** sets which releases the update check tells you about: Stable, Beta or Dev. The initial value is the channel of your image. This setting does not change the version that you run. To change the version, change the tag in your `docker-compose.yml`.

Headwind checks for updates one time each day. If there is a newer release, it shows a notice at the top of each page. To stop this check, turn off **Check every day**, which is adjacent to the channel.

## A Headwind for a second person

Each Headwind is for one person: one login, one athlete and one set of stats. For a different person in your house or club, run a second Headwind in a different container. Then link the two as friends, to see the activities of each other, share segment leaderboards and race in challenges. The second Headwind has its own data, login, Garmin account, phone and backups.

In this example, the second person is Sam, on the same machine:

1. **Make a folder with a different name.** Compose uses the folder name as the project name. If the second folder is also `headwind`, it replaces the container of the first one. Get the same two files into the new folder:

   ```bash
   mkdir headwind-sam && cd headwind-sam
   curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/docker-compose.yml
   curl -O https://raw.githubusercontent.com/AtomBrake/headwind/main/.env.example
   ```

2. **Set a different name, port and address.** In the `docker-compose.yml` of this folder, change three lines:
   - `container_name: headwind-sam`
   - the port, to `"5002:5001"`. The first number is the port that you open. The second number stays `5001`.
   - `APP_URL=http://localhost:5002`

   For a third Headwind, use `5003`, and so on. Use any free port in 5002–5099, but not 5060 or 5061. Browsers do not open those two ports, and do not open 6000 and 6665–6669. The page then fails to load, as if Headwind did not run.

   Do not change `./data` and `./garmin_tokens`. They are in this folder, so its data is separate. If you use named volumes, give the two volumes different names.
3. **Do the setup wizard for Sam.**
   1. Run `docker compose up -d`.
   2. Read the password with `docker logs headwind-sam 2>&1 | grep -A3 "generated one"`.
   3. Open **http://localhost:5002** and do the [setup wizard](#the-setup-wizard) with the name of Sam. If you have a zip from [Move to their own Headwind](MOVING.md#moving-an-athlete-to-a-headwind-of-their-own), use **Upload Backup** on the first page to restore it.
4. **Link the two as [friends](INTEGRATIONS.md#friends-peer-to-peer).** On each Headwind, use **Friends → Create Code**. Paste the code into **Friends → Add a Friend** on the other Headwind.

   A code contains the address at which you made it. In a container, `localhost` is that container. Thus, when you make a code, open the page at the network address of the machine, or at its https outside address. An example of a network address is `http://192.168.1.20:5001`, with `:5002` for Sam. If the two are not in the same home, each needs its own https [outside address](REMOTE-ACCESS.md).

Upgrades, backups and settings are separate for each Headwind. To upgrade, run `docker compose pull && docker compose up -d` in each folder. You can open the two in one browser at the same time, with a separate sign-in for each. Keep these items separate:

- **Home Assistant through MQTT:** you do not need to do anything. When you save the broker, each Headwind selects a different prefix for its entities. It gives a warning if a different Headwind uses the same prefix ([Home Assistant / MQTT](INTEGRATIONS.md#home-assistant--mqtt)).
- **Health data from Home Assistant** (weight and body figures): set this up on each Headwind. For Sam, select the sensors of the scale that Sam uses, not your sensors.
- **Auto-import folder** (`HEADWIND_IMPORT_DIR`): use a different folder for each Headwind. If they share a folder, the first Headwind that reads a file moves it, and the other does not see it. If neither can move files out of the folder, the two import all the files.
- **Sign-in cookies:** a browser sends the cookies of a machine to all its ports. Thus each Headwind also receives the sign-in cookie of the other, but it cannot use it. Each cookie has a different name, and the key of its own Headwind signs it. Only the person who operates the machine could see it, and that person has the two data folders. To keep the cookies fully separate, use a different hostname for each Headwind, for example the hostname of its tunnel.
- **Memory:** each Headwind uses its own memory, approximately 120 MB for each web worker. On a small Raspberry Pi, set `WEB_WORKERS=1` in each `.env`.
- **Route planner:** one BRouter is sufficient for the two ([One BRouter for more than one Headwind](#one-brouter-for-more-than-one-headwind)).
- **Cloudflare Tunnel:** give the second Headwind a different tunnel, hostname and token, in its own `.env`. Change the two `container_name` lines in its compose file to `headwind-sam` and `headwind-sam-cloudflared`. Set its hostname to point to `headwind-sam:5001` ([Cloudflare Tunnel](REMOTE-ACCESS.md#recommended-cloudflare-tunnel)).
- **Docker Desktop without Compose:** run the image a second time with a different container name (`headwind-sam`), a different host port (`5002`) and two different folders.

## Portainer

Deploy Headwind as a stack, with the Compose file from this repository. Set `SECRET_KEY`, `APP_USERNAME` and `APP_PASSWORD` under **Environment variables**.

## Route planner

The route planner needs a second container to follow roads and paths. This container runs [BRouter](https://github.com/abrensch/brouter), which finds routes on your own server. Without it, the planner joins your waypoints with straight lines.

1. Open your Compose file (`docker-compose.yml` or `compose.yaml`). Add one line to your `headwind` service, and add the `brouter` service below it:

   ```yaml
   services:
     headwind:
       # Keep all your other lines.
       environment:
         - BROUTER_URL=http://brouter:17777   # add this line

     brouter:                                 # add this service
       image: ghcr.io/abrensch/brouter:v1.7.11
       volumes:
         - ./data/brouter/segments4:/segments4:ro
       environment:
         - CUSTOMPROFILESPATH=../customprofiles
       restart: unless-stopped
   ```

   If the `/data` folder of your Headwind is not `./data`, change `./data` in the `brouter` service to that folder.
2. Run `docker compose up -d`.
3. Open **Routes** in Headwind and select **Plan a route**. Then click two places on the map. Headwind asks to download the map of that area. Press **Download the map**.

**If you use the Compose file from this repository,** do not add the lines above. The [full example](../docker-compose.yml) already contains them, but `brouter` is off. To turn it on, add these two lines to the `.env` file adjacent to it. Then do steps 2 and 3.

```
COMPOSE_PROFILES=planner
BROUTER_URL=http://brouter:17777
```

Some facts about BRouter:

- BRouter used approximately 100 MB of memory in a test. It runs on a Raspberry Pi, but long routes take more time there.
- The map comes in squares of 5° from brouter.de. A square is usually less than 150 MB. Most of England and Wales is in one square.
- The map files are in `data/brouter`. A backup does not contain them, because you can download them again.
- brouter.de makes new map files from OpenStreetMap each week. To get them, open **Where you can go** in the planner and press **Update the map**.
- To turn the planner off, remove the lines that you added. Then run `docker compose up -d --remove-orphans`. If you used the two lines in `.env`, also run `docker compose rm -sf brouter`, because the first command does not stop BRouter. Your saved routes stay.
- If you run BRouter in a different way, set `BROUTER_URL` to its address. Let it read the map files from `data/brouter/segments4`, or put your own files into it. It must accept profiles through HTTP, because Headwind sends its own.

### One BRouter for more than one Headwind

One BRouter is sufficient for all the Headwinds on the same machine. Add the `brouter` service one time only. Each Headwind needs `BROUTER_URL`, and all must use the same map files.

**If the Headwinds are in one Compose file,** add two lines to the second one. Its own data stays in its own folder:

```yaml
  headwind-sam:
    # Keep all your other lines.
    volumes:
      - ./data-sam:/data
      - ./data/brouter:/data/brouter         # add this line: the map files of the first Headwind
    environment:
      - BROUTER_URL=http://brouter:17777     # add this line
```

Without the line for the map files, the second Headwind downloads maps to a folder that BRouter does not read. It then asks for the same map again.

**If each Headwind has its own folder,** as in [A Headwind for a second person](#a-headwind-for-a-second-person), the containers are on different networks. In this example, the folders `headwind` and `headwind-sam` are adjacent:

1. In the Compose file in `headwind-sam`, add `- ../headwind/data/brouter:/data/brouter` below `volumes:`.
2. In the `.env` file in `headwind-sam`, add `BROUTER_URL=http://brouter:17777`. Do not add `COMPOSE_PROFILES`, because that starts a second BRouter.
3. Run `docker compose up -d` in `headwind-sam`.
4. In the Compose file in `headwind`, connect `brouter` to the network of the second Headwind:

   ```yaml
     brouter:
       # Keep all your other lines.
       networks: [default, sam]

   networks:
     sam:
       external: true
       name: headwind-sam_default
   ```

5. Run `docker compose up -d` in `headwind`.

BRouter finds one route at a time. If two Headwinds ask at the same moment, BRouter can stop a long search. Headwind then says that there is no way between two waypoints. Wait some seconds, and move one of the waypoints to try again. Do not download the same map from two Headwinds at the same time.

## The setup wizard

A new installation shows you six short steps. You can skip all the steps except step 1, and you can change the values later in **Settings**.

1. **Your name.** Headwind records the data of one person. You can also restore a backup here.
2. **Units.** Select imperial (mi, mph, ft, st/lb) or metric.
3. **Outside address.** This is the https address at which you open Headwind from outside your home, through a [Cloudflare Tunnel](REMOTE-ACCESS.md#recommended-cloudflare-tunnel) or a different reverse proxy. The phone app pairs with this address, the Headwinds of friends sync from it, and notification links open it. **Check** loads the address from your browser. The initial value is `APP_URL`, if that is an https address. If Headwind does not have an outside address yet, skip this step.
4. **Garmin Connect** (optional). Enter the email and password of your Garmin account. If Garmin asks for an MFA code, enter it in the browser. Headwind uses the password only to sign in, and does not keep it. It keeps the sign-in tokens from Garmin, which renew automatically.
5. **Home Assistant** (optional). Connect to Home Assistant with a long-lived token, map the health entities and select a weather entity.
6. **Done.** Headwind opens the dashboard.

If you do not use Garmin, go to **Activities → Import**. Drop in `.fit`, `.gpx` or `.tcx` files, or a Strava export zip.
