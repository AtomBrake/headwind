# Settings, Phones, Import and Tasks: a rework

**Status:** agreed and built 2026-12-24; what's left is in TODO.md. How to add a setting is in [UI.md](UI.md#settings-pages). Function names are the stable reference, not line numbers.

Four pages become one Settings area of short pages with a search box, and importing and reviewing move next to Activities.

## What was wrong

Measured on the generated demo data, 2026-12-24.

- **Settings was too long:** 20 cards on one page, over 9 screens on a desktop and 18 on a phone, with four jump buttons and no search.
- **Cards in the wrong place:** the climb check was under Sharing; Notifications was under Connections and Email under Sharing; the export and the script tokens were inside Backup.
- **One job over several pages:** pairing a phone took Phones and Settings → Outside address. Garmin was set up in Settings, its changes were on Import and its failures on Tasks.
- **Import was three pages:** adding files, up to 8 kinds of review card, and the deleted bin.
- **Saving lost your place:** six forms went back to the top of the page.
- **Saving could undo other changes:** some cards posted hidden copies of other cards' values, so a save from an old tab could put back an old setting.

## The layout

The sidebar's System section is **Profile** and **Settings**.

| Group | Page | What's on it |
|---|---|---|
| **You** | Display | Units, temperature, appearance, time zone, weeks and months |
| | Features and sports | Feature switches, favourite sports |
| | Body and calories | Profile and goals, calorie burn adjustment |
| **Connections** | Phones | Pairing and paired phones, with the outside address check |
| | Garmin | Sign-in, sync, history, gear, last result |
| | Home Assistant | Data in and sensors out, together |
| | AI | Provider, with a link to the coach's options |
| **Activities** | Maps and climbs | Map keys, place search, climb check |
| | Privacy and sharing | Privacy zones, private segments, shared and live links, contacts |
| **Server** | Address and login | Outside address, username and password |
| | Notifications and email | ntfy, email |
| | Backup and export | Backup, restore, original files, script tokens, export |
| | Updates | Version, daily check, release channel |
| | Status and logs | What the Tasks page had |

- **Import** is a button on the Activities page (`/import`): uploads, the auto-import folder and the kept Strava export.
- **To review** is a page of its own, linked from the notices bar and Activities.
- **Recently deleted** is a page of its own, linked from Activities.

## Finding a setting

- **Search** matches setting names and everyday words ("dark mode", "km", "password"), goes to the field and highlights it. It covers the settings kept on other pages too (the step source, the coach's options, the friends' sync).
- **The front page** lists every page with its state now ("Synced 08:41", "No backup yet"), what's wrong in red.
- **The page list** stays on the left on a desktop. On a phone the front page is the list, and a page has a way back to it.
- **One pattern a page:** a line of help for each setting, the longer explanation and the rare options folded away. Saving stays where you were.

## Decided

- Import leaves the sidebar (2026-12-24).
- The build starts straight away, not after the beta (2026-12-24).
- Old addresses keep working: `/tasks` and `/phones` redirect, and `/settings#garmin` and `/import#changes` are forwarded by a script, as a browser doesn't send the part after `#`.
- The phone API's `settings_url` gives the new addresses. The iPhone app opens whatever path it's sent.
- The demo keeps Status and logs shut, as it did Tasks.

## Steps

1. **Framework:** `services/settings_pages.py`, the one list of pages and settings that the front page, the page list, the search and the old links all read, with a test that every setting on a page is in it.
2. **Split Settings:** the cards move to their pages and each form saves only its own fields.
3. **Phones and Tasks move in.** Their old addresses redirect.
4. **Import splits** into Import, To review and Recently deleted.
5. **The wording is shortened,** and the README, docs and screenshots follow.
