# A notices bar on every page: design

**Status:** agreed 2026-12-24. All seven steps are built (`services/notices.py`, `services/news.py`, `services/gear_due.py`, and `notices.for_phone` for the phone apps). **Decided** at the end has the decisions. Use the function names as the reference, and not the line numbers.

One bar under the page title, on each page, shows what waits for the athlete and what happened recently. The dashboard shows the same notices in full, in place of its separate cards. The design uses **To check** (`docs/CHECKS-PLAN.md`). `services/checks` already gives all kinds of check one structure and one count. This design does the same for all other items that need attention.

The code and docs use the name **notices**, because **Notifications** in Settings already means ntfy.

## What there is today

| Item | Where it shows | Source | How it goes away |
|---|---|---|---|
| To check, one line for each kind | dashboard, Import page | `checks.counts` | an answer |
| Gear needs attention | dashboard | `gear.due_items`, `kit.due_items` | a service, or its warnings turned off |
| Leftover athletes | dashboard, badge on Profile | `page_facts` | a move or a delete |
| Newer Headwind | all pages | `page_facts` | **Not now**, for that version |
| Start-up repairs | all pages, badge on Tasks | `page_facts` | a visit to Tasks; the message also fades after 4 s |
| Import your Strava export again | badge on Import | `page_facts` | the import |
| Challenge invitations | the challenge card of the dashboard | `challenges.challenges` | an answer |
| Suggested changes, link requests | Challenges and Friends pages | `suggestions.waiting`, `connect.waiting` | an answer |
| Strava or Garmin gear to match | Gear page | `strava_gear.pending`, `garmin_gear.pending` | a match |
| Garmin sync fails | Tasks page | `Settings.garminLastError` | the next sync that works |
| News: a goal reached, a friend who goes ahead of you, a completed trail, a new leader in a race | nowhere in Headwind: ntfy, and most of it Home Assistant | sent one time and not kept | - |

Thus some notices show on all pages, some only on the dashboard, and some only on a page that you must think to open. It is easy to miss a friend who waits for an answer, or a Garmin sync that stopped. If you did not set up ntfy or Home Assistant, you never see the news.

## What it looks like

- **All pages except the dashboard:** one line under the title bar, with the most urgent notice, its action and **+3 more**. A click on this opens the other notices below it, with one line each (a `<details>`, so it needs no script). If nothing waits, there is no bar and no empty space for one.
- **The dashboard:** the same lines, already open, at the top. The leftover, gear and To check cards go.
- **A line** has its words, one action (a link such as **Check them**) and **Not now**. A shortcut such as **Delete all blips** stays only on the line of the dashboard.
- **The colour** is that of the most urgent notice, from the existing `--danger`, `--warning` and `--accent` sets.
- **A notice does not show on its own page:** there is no gear line on Gear, and no Garmin line on Tasks.
- **The dashboard of a friend** has the bar with one line, because the notices are about the owner and not the friend.
- **Phone widths:** the words are cut to one line with the action adjacent to them. The open list has the full words.

Three things do not change:

- **Messages after an action** ("Saved") are answers to a click, and fade.
- **The pills in the title bar** show work in progress. The page asks for their state at intervals.
- **ntfy and Home Assistant** tell you when you do not look at Headwind. They continue to send the same messages, and the bar needs neither of them.

## The model

`services/notices.py` is a registry similar to `services/checks`. Each source gives a maximum of one notice, except To check, which gives one for each kind. News is also a source, with its own table (see **News** below):

```
{key, level, text, action: {label, url}, count, pages}
```

- `key`: `check:uplift`, `gear`, `update`, `garmin_sync`.
- `level`, which sets the order:
  1. `broken`: something stopped working (the Garmin sync fails)
  2. `person`: a person waits for you (link request, suggestion, invitation)
  3. `news`: something happened (a goal reached, a friend who goes ahead of you)
  4. `todo`: To check, gear due, gear to match, leftover athletes, import again
  5. `info`: a newer Headwind, start-up repairs
- `count`: how many items wait. **Not now** uses it.
- `pages`: the endpoints that do not show it.

News comes above `todo` because it has a short life. If not, it would be hidden behind a long list of work.

To check keeps the order of `checks.shown()` in its level. If the feature of a source is off, the source gives nothing. If a source fails, Headwind writes this in the log and leaves the source out. A notice must never stop a page.

### Not now

Without this function, the bar would be annoying. A copy of real data has 147 uplift days that wait. That line would be on each page until the athlete answered all of them.

`NoticeDismissed (key PRIMARY KEY, count, at)` is a new database step:

- **Not now** hides a notice from the bar until its count goes **above** the count at the time of the click. One new uplift day brings the line back.
- When the count decreases, the kept count decreases with it. If it did not, an answer to 5 of 147 would hide the next 5 new ones.
- When nothing waits, Headwind deletes the row.
- **The dashboard always lists the notice**, so you lose nothing if you press it.
- You can put a `broken` notice away for only one day.
- The update keeps its current rule: `UpdateCheck.dismissed`, by version, hidden on all pages.

### News

Headwind calculates the other notices from the items that wait, so they go away automatically. News is about the past. Thus Headwind must keep it, and mark it when you see it:

`News (id, kind, title, body, page, at, seenAt)` is a new database step.

- **What goes in:** a goal that you reach, a friend who goes ahead of you in a challenge or on a trail, a friend who completes a trail, and a new leader in a segment race.
- **What does not go in:** gear due, suggestions, invitations and link requests (these are already notices). A backup or copy that is ready is already a pill. The notes of the coach come with almost each activity, and are on its page.
- **Headwind writes it where it sends it.** One function in `services/news.py` keeps the row, then sends it as before. `goal_news`, `trail` and `segment_race` call this function, and no longer send the news themselves. They already decide what is news and send it one time, and this does not change. Headwind keeps a row also without ntfy or Home Assistant, but not while the feature is off.
- **There is no earlier news.** The table is empty at the start, so an update does not bring much old news.
- **On the bar:** one line. For one item, it shows the title ("Autumn 500: Sam overtook you"). For more than one, it shows the newest and the number of the others.
- **It is seen** when you open its link, or press **Dismiss**, which marks all news as seen. This replaces **Not now**, because there is nothing to come back to. If you load a page with the bar, this does not count.
- **It goes from the bar after 7 days**, seen or not.
- **The News page** (`/news`) has the last 90 days, with the newest first. The list on the dashboard links to it. Headwind deletes older rows at start-up.

## What it may cost

All pages have this cost. Today, the page frame uses one SQL statement (`services/page_facts.py`), and `tests/test_request_cost.py` makes sure that this stays true. These are times on a copy with 3,632 activities:

| Read | First | After that |
|---|---|---|
| Open checks, only the count | 1.6 ms | 0.06 ms |
| `checks.refresh` (sport and merged gear), which can write | 21 ms | 4 ms |
| `kit.due_items` | 0.4 ms | 0.3 ms |
| `reimport.pending` (1,618 waiting) | 289 ms | 39 ms |

We could not measure bike parts, because that data has no bikes. `gear.due_items` runs more than one query for each part, so it is too slow for each page.

These rules follow:

- **The bar reads counts, and the newest unseen news, in the `page_facts` statement.** It adds no queries.
- **It never calls `checks.refresh`.** The dashboard, the Import page and the lists still do. Thus the sport and merged gear counts on other pages can be old until you open one of those pages.
- **Headwind stores the gear that is due, and does not calculate it for each page.** A small summary (`GearDue`) is valid for one day. Triggers empty it when gear, or the gear of an activity, changes. The next page calculates it again. Only then does the bar add queries.
- **Import differences are not on the bar.** It is slow to read them, and there can be thousands. The Import page has them.

## Order of work

You can release each step separately, with its changes to CHANGELOG, `docs/UI.md` and `docs/FEATURES.md`.

1. **The frame, with the notices that all pages already have.** Make `services/notices.py` and `templates/_notices.html`, and move the update, start-up repair and leftover notices to them. Their blocks in `base.html` and the leftover card of the dashboard go. The map pages with a height from `100vh` (heatmap, roughness, route planner) subtract the height of the bar.
2. **To check on the bar, and Not now.** The open counts join `page_facts`, the database step adds `NoticeDismissed`, and the card of the dashboard becomes the open list. This step supplies what the user asked for.
3. **People who wait:** link requests, suggestions and invitations.
4. **News:** the `News` table, `services/news.py` with the three senders, the line on the bar and the News page.
5. **Garmin sync fails.** Show it only after more than one failure in a row. One failure is frequently temporary, and the sync tries again in half an hour.
6. **Gear:** the stored summary, then gear due and gear to match.
7. **The phone apps:** `GET /api/v1/notices`, with news and with the update notice.
   - **The server decides all things except where a row goes.** `notices.for_phone` gives the list of the dashboard, with `hidden` on the notices that you put away, and 90 days of news. As the dashboard does, it calls `checks.refresh`. If it did not, a person who uses only the app would have old counts for two kinds.
   - **`away.mark`** is the value that the form on the web would send: the number of items, the version, or the newest item. `POST /api/v1/notices/away` accepts it and answers with the new list. `POST /api/v1/news/<id>/open` marks an item as seen and gives its page.
   - **In the apps:** the count is on the Today tab, the most urgent notice is the first card of Today, and the bell opens the list. The news of a goal opens the goals on Today. The apps have no screen for the other items, so these open the web page. To check moves to the screen of the app when there is one (`docs/CHECKS-PLAN.md`, step 6).
   - **An older server** answers 404. The app then shows nothing about notices.

## Tests

- The frame still uses one statement, on a page with notices of all kinds.
- **Not now**: the notice is hidden at the same count, comes back with one more, is correct after some answers, and is gone when none wait.
- **News**: Headwind keeps it one time for each event with ntfy and Home Assistant off, and does not keep it with its feature off. It goes from the bar when you open or dismiss it, or after 7 days, and it stays on the News page. The messages to ntfy and Home Assistant do not change.
- The order, the feature switches, the page on which a notice does not show, and a source that raises an error.
- No notices on the login, setup or shared-link pages. In the demo, no update or start-up repair notice, as before.
- The existing links of the dashboard (`check=<kind>`, the blips form) still work.
- In a browser at phone and desktop width: the bar open and closed, and the three map pages.

## Decided

2026-12-24:

1. **To check is on each page**, with **Not now** to put a long list away.
2. **The dashboard still lists the notices that you put away**, so there is always one complete list. The update notice is the exception: **Not now** hides it on all pages, as before. News that you saw is on the News page.
3. **News is also in the bar.** The 7 days on the bar, the 90 days in storage and the position above `todo` are initial values. They are easy to change.
