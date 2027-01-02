# Backups, updates and your data

[← Headwind](../README.md)

## Make a backup

**Settings → Backup and export → Make backup** makes one zip file. It contains the database, athlete avatars, food photos, gear photos, and the photos and videos of activities.

Headwind makes the zip in the background, so a large database does not cause a timeout behind a reverse proxy. The card shows the progress: first the copy of the database, then files *n* of *N*. You can leave the page. When the zip is ready, a notice at the top of the page has a link to download it (`headwind-backup-<date>.zip`). If you set up ntfy, it also sends a message.

Headwind keeps the zip adjacent to the database for one day, or until you make the next one. Then it deletes the zip. The card in Settings shows the size of the last backup.

**The backup does not contain:**

- the Garmin token files
- the kept Strava export
- earlier backups
- your generated login and key files
- `.env`.

**Saved keys and passwords.** The backup contains the keys and passwords from Settings in encrypted form (AI, maps, MQTT, Home Assistant, the feed tokens of friends, the Garmin email). It does not contain the key that decrypts them (`.secrets_key`). Thus, if you share a backup by mistake, other people cannot read them.

To put the key in the backup, select **Include the secrets key**. A restore on a different server then keeps the saved keys and passwords. The name of this file is `headwind-backup-with-secrets-<date>.zip`. Any person who has this zip can read the keys and passwords.

**Keep each backup in a safe place.** The other data in it is not encrypted: rides with GPS, health and food. To make and download a backup each night, see [Backups from a script](#backups-from-a-script).

## Original files

Headwind keeps the original file of each activity in `originals/`, adjacent to the database. This uses approximately 60 KB for each activity. To stop this, turn off **Settings → Backup and export → Original files**.

**Make backup** includes these files, unless you clear **Include the original files**. A restore puts them back. A backup without them restores all other data. The activities then offer only the files that Headwind makes from them. For Garmin or a kept Strava export, they also offer the original from that source.

## Your activities as files

You can restore a backup only into a Headwind. To use your activities in a different app, or to keep them as files, use **Settings → Backup and export → Export all activities**. It makes a zip with:

- a GPX file for each activity with GPS
- a TCX file for each recorded activity without GPS
- `activities.csv`, which lists all activities, also those that you typed in. It has the date, sport, name, distance, times, climb, gear and notes.

Two boxes add more folders to the zip:

- `originals` has the original file of each activity, if Headwind kept it (see [Original files](#original-files)).
- `photos` has the photos and videos, in full size.

The files in the two folders have the name of their activity, and the CSV lists them. Headwind makes the zip in the background and offers it for one day, as it does for a backup.

To get the file of one activity, use its **⋯** menu. To get the files of selected activities, use **Download** on the **Select** bar of an activity list ([Features](FEATURES.md)).

## Restore

Use **Settings → Backup and export → Restore**, or the setup wizard on a new installation. In Settings, Headwind asks for your password first. **Before** Headwind changes your live data, it checks the integrity of the uploaded database, migrates it and tests it. It keeps your current database as `bike.db.pre-restore`, and replaces the database in one atomic step. If this version cannot use a backup, it refuses it with "Nothing was changed".

**On the same server**, the phones, friend codes and shared links stay as they are now, and do not go back to those of the backup. Thus a phone that you revoked stays revoked.

**On a different server**, Headwind cannot read the saved keys and passwords of the backup. It lists the ones that you must enter again. To keep them, do one of these:

- Restore a backup that you made with **Include the secrets key**. Headwind encrypts the keys and passwords again with the key of the new server.
- Copy `.secrets_key` from the folder of the old database to the folder of the new database, and restart.

**Copies from before an upgrade or a restore** (`bike.db.pre-0.7.0`, `bike.db.pre-<version>`, `bike.db.pre-restore`) stay adjacent to the database. At each start, Headwind encrypts the saved keys and passwords in them, as it does in the database. Thus, if you restore a copy on the same server, you keep them. If you use a copy to go back to an older Headwind, you must enter them again.

Each copy is as large as the database. Thus Headwind keeps only the newest copy from before an upgrade, and deletes the older ones when an upgrade is complete. To keep an older copy, move it to a different folder. Headwind does not delete `bike.db.pre-restore`. The next restore replaces it.

## Update Headwind

1. Make a backup first, because Headwind is a beta.
2. Run `docker compose pull && docker compose up -d`. This gets the newest release of your tag (see [the tags](INSTALL.md#which-image-tag-to-run)).

At start-up, Headwind updates the tables of the database before the pages open. This usually takes some seconds. If it takes longer, all pages show the progress. Then the pages open. If the new version corrects your saved activities, a bar at the top of each page shows the progress. You can use Headwind during this time, but some figures can change. Imports and syncs start when the corrections are complete. If Headwind stops before that, it continues at the next start.

Headwind checks for a new release one time each day. If there is one, each page shows a notice at the top, with a link to the changes. To check immediately, use **Check for update** under **Settings → Updates**.

**To go back to an older version**, you need a backup from before the upgrade. You can also use the `bike.db.pre-<version>` copy, which Headwind keeps before a change that an older version cannot read. Only the newest copy stays. An older Headwind does not open a database that a newer one changed.

**If your older compose file used the placeholder login `changeme`**, Headwind no longer accepts it. It generates a random login. Read the login from `docker logs`.

**To move to a new host**, copy `./data` and `./garmin_tokens`. As an alternative, restore a backup and sign in to Garmin again.

## Backups from a script

A computer that is always on (a NAS, a Raspberry Pi, a different server) can keep recent backups automatically. It needs only `curl`.

1. In Headwind, open **Settings → Backup and export → Backups from a script**. Give the token a name and press **Make token**. Headwind shows the token one time. Any person who has it can download all the data in your Headwind, so protect it as you protect a password.
2. On the other computer, make a file `~/.headwind-backup` with one line. Put your token after `Bearer`:

   ```
   Authorization: Bearer hwb_your-token
   ```

   Then run `chmod 600 ~/.headwind-backup`, so that only you can read the file. The script gives curl the file, and not the token, because the list of programs that run would show the token.
3. Save this script as `~/headwind-backup.sh`. Put your own address in `url`, and run `chmod +x` on the file:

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
4. Run the script one time. Make sure that a zip appears in `~/headwind-backups`. Then add the script to cron with `crontab -e`. In this example, it runs at 03:30 each night:

   ```
   30 3 * * * $HOME/headwind-backup.sh
   ```

   The script prints a message only when there is a problem. Thus cron sends you an email only then, if the computer can send mail. If you set up ntfy, it also tells you when a backup fails on the server.

**Notes:**

- The zip is the same as the zip from **Make backup**, and you restore it in the same way. It never contains the secrets key. Keep a copy of `.secrets_key` yourself. If you do not, you must enter the saved keys and passwords again after a restore on a different server.
- The backup includes the original files of your activities. To leave them out and make a smaller backup, add `-d originals=0` after `-X POST` in the script.
- Headwind keeps one prepared backup at a time. Thus a backup from a script replaces a backup that waits in Settings. If Headwind already makes a backup, the script does not wait. It stops with **A backup is already in progress**.
- You can revoke a token on the same card, for example when you stop using the computer that has it.
- After a restore, the tokens of the server still work. A new server has no tokens, so you must make one.

If you write your own script, each request needs the header `Authorization: Bearer <token>`:

| Request | Answer |
|---|---|
| `POST /api/backup` | `202` with `state` `running` and the `id` of the backup, or `409` with `state` `busy` if Headwind already makes one |
| `GET /api/backup/<id>` | `state` (`running`, `ready` or `failed`), `progress` and `pct` while Headwind makes the backup, `size` in bytes when it is ready, `error` if it failed |
| `GET /api/backup/<id>/file` | the zip, or `409` until it is ready |

An incorrect or revoked token gets `401`. An `id` gets `404` if it is not the backup of a script, or if Headwind no longer keeps the backup (after one day, or after the next backup).
