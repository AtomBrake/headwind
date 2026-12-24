# Backups, updates and your data

[← Headwind](../README.md)

- **Backup:** **Settings → Backup and export → Make backup** makes one zip: the database, athlete avatars, food photos, gear photos and activity photos and videos. It's made in the background, so a big database can't time out behind a reverse proxy: the card says how far it's got (the database copied, then files *n* of *N*), and you can leave the page. When it's ready, a notice at the top of whatever page is open links to the download (`headwind-backup-<date>.zip`), and ntfy says so too when it's set up. The zip is kept beside the database for a day, or until the next one is made, then deleted; the Settings card says how big the last one was. It deliberately excludes the Garmin token files, the kept Strava export, earlier backups, your generated login/key files and `.env`. The keys and passwords saved in Settings (AI, maps, MQTT, Home Assistant, friends' feed tokens, the Garmin email) stay encrypted in it, and the key to them (`.secrets_key`) is left out, so a backup shared by mistake doesn't give them away. Tick **Include the secrets key** to put it in (the file is then named `headwind-backup-with-secrets-<date>.zip`), so a restore on another server keeps them; anyone else with that zip can read them too. The rest of your data (rides with GPS, health, food) is in it as it is, so store it accordingly. To have one made and fetched every night, see [Backups from a script](#backups-from-a-script).
- **Original files:** the file each activity came in is kept in `originals/` beside the database (about 60 KB an activity), unless **Settings → Backup and export → Original files** is turned off. **Make backup** includes them unless you untick **Include the original files**, and a restore puts them back; a backup without them restores everything else, and the activities then offer only the files Headwind makes from them (and, for Garmin or a kept Strava export, the original from there).
- **Your activities as files:** a backup only goes back into a Headwind. For another app, or to keep, **Settings → Backup and export → Export all activities** makes a zip of a GPX file for each activity with GPS, a TCX file for each recorded without, and `activities.csv` listing every one (typed-in ones too) with its date, sport, name, distance, times, climb, gear and notes. It's made in the background and offered for a day, as a backup is. Two boxes add the original file each activity came in (where it was kept: see **Original files** above) in an `originals` folder, and the photos (and videos), full size, in a `photos` folder, both named after their activity and listed in the CSV. One activity's file is in its **⋯** menu, and the picked ones' under **Download** on an activity list's **Select** bar ([Features](FEATURES.md)).
- **Restore:** **Settings → Backup and export → Restore** (or from the setup wizard on a fresh install). The uploaded database is checked for integrity, migrated and smoke-tested **before** anything live is touched; your current database is kept as `bike.db.pre-restore`; the swap itself is atomic. A backup this version can't use is rejected with "Nothing was changed". Restored on another server, the backup's saved keys and passwords can't be read: Headwind lists which to enter again. To keep them, restore a backup made with **Include the secrets key** (they're encrypted again with the new server's own key), or copy `.secrets_key` from beside the old database to beside the new one and restart.
- **Copies made before an upgrade or a restore** (`bike.db.pre-0.7.0`, `bike.db.pre-<version>`, `bike.db.pre-restore`) stay beside the database. Their saved keys and passwords are encrypted at start, as the database's are, so restoring one on the same server keeps them; going back to an older Headwind with one means entering them again.
- **Updating (Docker):** `docker compose pull && docker compose up -d`, which brings the newest release of the tag you run (see [the tags](INSTALL.md#which-image-tag-to-run)); Headwind checks once a day and says at the top of every page when there's one, with a link to what it changes (**Check for update** under **Settings → Updates** asks straight away). The database is brought up to date at start-up, before the web server answers. Take a backup first on a beta. **Going back** to an older version after an upgrade needs a backup made before it (or the `bike.db.pre-<version>` copy kept before a change an older version can't read): an older Headwind won't open a database a newer one has changed.
- **Upgrading from an older compose file that used the placeholder `changeme` login:** the placeholder is no longer accepted — a random login is generated; read it from `docker logs`.
- **Moving to a new host:** copy `./data` and `./garmin_tokens`, or restore a backup and sign in to Garmin again.

## Backups from a script

For a computer that's always on (a NAS, a Raspberry Pi, another server) to keep recent backups by itself. It needs `curl`, and nothing else.

1. In Headwind, under **Settings → Backup and export → Backups from a script**, name a token and press **Make token**. It's shown once. Anyone who has it can fetch everything in your Headwind, so treat it as a password.
2. On the other computer, make a file `~/.headwind-backup` with one line in it, your token after `Bearer`:

   ```
   Authorization: Bearer hwb_your-token
   ```

   Then `chmod 600 ~/.headwind-backup`, so only you can read it. The script gives curl the file rather than the token, which would show in the list of running programs.
3. Save this as `~/headwind-backup.sh`, with your own address in `url`, and `chmod +x` it:

   ```sh
   #!/bin/sh
   # Makes a Headwind backup, fetches it and keeps the newest few. Says nothing unless something goes wrong.
   set -eu
   umask 077

   url=https://headwind.example.com     # your Headwind, without a / at the end
   auth=$HOME/.headwind-backup          # the file with the token
   dir=$HOME/headwind-backups           # where backups go
   keep=14                              # how many to keep
   wait=10                              # seconds between checks
   checks=720                           # and how many checks before giving up: 2 hours

   fail() { echo "Headwind backup: $*" >&2; exit 1; }
   ask() { curl -sS --max-time 60 -H @"$auth" "$@"; }
   field() { printf '%s' "$answer" | tr -d '\n' | sed -n "s/.*\"$1\": *\"\{0,1\}\([a-z0-9]*\).*/\1/p"; }

   [ -r "$auth" ] || fail "can't read $auth"
   mkdir -p "$dir"

   answer=$(ask -X POST "$url/api/backup") || fail "no answer from $url"
   id=$(field id)
   [ -n "$id" ] || fail "not started: $answer"

   while :; do
     sleep "$wait"
     answer=$(ask "$url/api/backup/$id") || answer=       # a dropped connection: ask again
     case $(field state) in
       ready) break ;;
       running | '') ;;
       *) fail "$answer" ;;
     esac
     checks=$((checks - 1))
     [ "$checks" -gt 0 ] || fail "gave up waiting for it"
   done

   file=$dir/headwind-backup-$(date +%Y-%m-%d-%H%M%S).zip
   trap 'rm -f "$file.part"' EXIT
   curl -sS --fail --retry 3 -H @"$auth" -o "$file.part" "$url/api/backup/$id/file" || fail "the download failed"
   if command -v unzip >/dev/null; then
     unzip -tqq "$file.part" >/dev/null || fail "the zip is damaged"
   fi
   mv "$file.part" "$file"

   # Only now that there's a new one: the oldest go
   ls -1t "$dir"/headwind-backup-*.zip | tail -n +$((keep + 1)) | while read -r old; do rm -f "$old"; done
   ```
4. Run it once by hand and check that a zip appears in `~/headwind-backups`. Then add it to cron with `crontab -e`, here for half past three every night:

   ```
   30 3 * * * $HOME/headwind-backup.sh
   ```

   It prints only when something goes wrong, so cron emails you only then, if the computer can send mail. ntfy, when it's set up, also says when a backup failed on the server.

**Good to know:**

- The zip is what **Make backup** makes, and restores the same way. It never has the secrets key: keep a copy of `.secrets_key` yourself, or enter the saved keys and passwords again after a restore on another server.
- The files your activities came in are included. To leave them out, for a smaller backup, add `-d originals=0` after `-X POST` in the script.
- Headwind keeps one prepared backup at a time, so a script's replaces one waiting in Settings. If one is already being made, the script stops with **A backup is already being made**; it doesn't wait.
- Revoke a token on the same card, for instance when you retire the computer that has it.
- After a restore the server's own tokens still work. On a new server there are none yet: make one.

To write your own script, every request needs the header `Authorization: Bearer <token>`:

| Request | Answer |
|---|---|
| `POST /api/backup` | `202` with `state` `running` and the backup's `id`, or `409` with `state` `busy` when one is already being made |
| `GET /api/backup/<id>` | `state` (`running`, `ready` or `failed`), `progress` and `pct` while it's made, `size` in bytes once it's ready, `error` if it failed |
| `GET /api/backup/<id>/file` | the zip, or `409` until it's ready |

A token that's wrong or revoked gets `401`. An `id` that isn't a script's backup, or is no longer kept (after a day, or once another is made), gets `404`.
