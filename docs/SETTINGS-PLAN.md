# Settings, Phones, Import and Tasks: a rework

**Status:** agreed and built 2026-12-24. TODO.md has the work that remains. [UI.md](UI.md#settings-pages) tells you how to add a setting. Use the function names as the reference, and not the line numbers.

Four pages become one Settings area with short pages and a search box. Import and review move adjacent to Activities.

## What was wrong

We measured this on the generated demo data, 2026-12-24.

- **Settings was too long:** 20 cards on one page, which is more than 9 screens on a desktop and 18 on a phone. It had four jump buttons and no search.
- **Cards were in the wrong place:** the climb check was under Sharing, Notifications was under Connections, and Email was under Sharing. The export and the script tokens were inside Backup.
- **One job used more than one page:** to pair a phone, you used Phones and Settings → Outside address. You set up Garmin in Settings, but its changes were on Import and its failures on Tasks.
- **Import was three pages in one:** the function to add files, up to 8 kinds of review card, and the deleted activities.
- **After a save, you lost your place:** six forms went back to the top of the page.
- **A save could undo other changes:** some cards posted hidden copies of the values of other cards. Thus a save from an old tab could restore an old setting.

## The layout

The System section of the sidebar has **Profile** and **Settings**.

| Group | Page | Contents |
|---|---|---|
| **You** | Display | Units, temperature, appearance, time zone, weeks and months |
| | Features and sports | Feature switches, favourite sports |
| | Body and calories | Profile and goals, calorie burn adjustment |
| **Connections** | Phones | Pairing and paired phones, with the outside address check |
| | Garmin | Sign-in, sync, history, gear, last result |
| | Home Assistant | Data in and sensors out, together |
| | AI | Provider, with a link to the options of the coach |
| **Activities** | Maps and climbs | Map keys, place search, climb check |
| | Privacy and sharing | Privacy zones, private segments, shared and live links, contacts |
| **Server** | Address and login | Outside address, username and password |
| | Notifications and email | ntfy, email |
| | Backup and export | Backup, restore, original files, script tokens, export |
| | Updates | Version, daily check, release channel |
| | Status and logs | The contents of the earlier Tasks page |

- **Import** is a button on the Activities page (`/import`): uploads, the auto-import folder and the kept Strava export.
- **To review** is a separate page. The notices bar and Activities link to it.
- **Recently deleted** is a separate page. Activities links to it.

## Finding a setting

- **Search** finds a setting by its name and by usual words ("dark mode", "km", "password"). It goes to the field and highlights it. It includes the settings on other pages (the step source, the options of the coach, the friend sync).
- **The front page** lists each page with its current state ("Synced 08:41", "No backup yet"). Problems are red.
- **The page list** stays on the left on a desktop. On a phone, the front page is the list, and each page has a way back to it.
- **All pages have one pattern:** one line of help for each setting. The longer explanation and the options that few people use are in a part that opens. After a save, you stay in the same place.

## Decided

- Import goes from the sidebar (2026-12-24).
- The build starts immediately, and not after the beta (2026-12-24).
- Old addresses continue to work. `/tasks` and `/phones` redirect. A script forwards `/settings#garmin` and `/import#changes`, because a browser does not send the part after `#`.
- `settings_url` in the phone API gives the new addresses. The iPhone app opens any path that it gets.
- The demo keeps Status and logs closed, as it did for Tasks.

## Steps

1. **Framework:** `services/settings_pages.py` is the one list of pages and settings. The front page, the page list, the search and the old links all read it. A test makes sure that each setting on a page is in the list.
2. **Divide Settings:** the cards move to their pages, and each form saves only its own fields.
3. **Phones and Tasks move into Settings.** Their old addresses redirect.
4. **Import becomes three pages:** Import, To review and Recently deleted.
5. **The text becomes shorter.** Then we change the README, docs and screenshots.
