# A notices bar on every page: design

**Status:** agreed 2026-12-24. All seven steps are built (`services/notices.py`, `services/news.py`, `services/gear_due.py`, and for the phone apps `notices.for_phone`). **Decided** at the end has the choices made. Function names are the stable reference, not line numbers.

One bar under the page title, on every page, says what is waiting for the athlete, and what has just happened. The dashboard shows the same notices in full, in place of its separate cards. It builds on **To check** (`docs/CHECKS-PLAN.md`): `services/checks` already gives every kind of check one shape and one count, and this does the same for everything else that asks for attention.

It's called **notices** in the code and docs, because **Notifications** in Settings already means ntfy.

## What there is today

| What | Where it shows | Read from | Put away by |
|---|---|---|---|
| To check, a line a kind | dashboard, Import page | `checks.counts` | answering |
| Gear needs attention | dashboard | `gear.due_items`, `kit.due_items` | servicing it, or its warnings turned off |
| Leftover athletes | dashboard, badge on Profile | `page_facts` | moving or deleting them |
| Newer Headwind | every page | `page_facts` | **Not now**, for that version |
| Start-up repairs | every page, badge on Tasks | `page_facts` | opening Tasks; the message also fades after 4 s |
| Import your Strava export again | badge on Import | `page_facts` | importing |
| Challenge invitations | the dashboard's challenge card | `challenges.challenges` | answering |
| Suggested changes, link requests | Challenges and Friends pages | `suggestions.waiting`, `connect.waiting` | answering |
| Strava or Garmin gear to match | Gear page | `strava_gear.pending`, `garmin_gear.pending` | matching |
| Garmin sync failing | Tasks page | `Settings.garminLastError` | the next sync that works |
| News: a goal reached, a friend passing you, a trail finished, a race's new leader | nowhere in Headwind: ntfy, and most of it Home Assistant | sent once and not kept | - |

So some notices reach every page, some only the dashboard, and some only a page you have to think to open. A friend waiting for a yes, or a Garmin sync that has stopped, is easy to miss. News reaches nobody who hasn't set up ntfy or Home Assistant.

## What it looks like

- **Every page but the dashboard:** one line under the title bar, with the most urgent notice, its action and **+3 more**. Clicking that opens the rest below it, a line each (a `<details>`, so it needs no script). With nothing waiting there is no bar and no space left for one.
- **The dashboard:** the same lines, already open, at the top. The leftover, gear and To check cards go.
- **A line** has its words, one action (a link such as **Check them**) and **Not now**. A shortcut like **Delete all blips** stays on the dashboard's line only.
- **The colour** is the most urgent notice's, from the existing `--danger`, `--warning` and `--accent` sets.
- **On its own page a notice is left out:** no gear line on Gear, no Garmin line on Tasks.
- **A friend's dashboard** has the one-line bar, as the notices are about the owner and not the friend.
- **Phone widths:** the words are cut to one line with the action beside them. The full words are in the open list.

Three things stay as they are:

- **Messages after an action** ("Saved") are answers to a click, and fade.
- **The pills in the title bar** show work under way, and are polled.
- **ntfy and Home Assistant** tell you when you're not looking. They go on sending what they send now, and the bar needs neither.

## The model

`services/notices.py`, a registry like `services/checks`. Each source gives at most one notice, except To check, which gives one a kind. News is a source too, with a table behind it (**News**, below):

```
{key, level, text, action: {label, url}, count, pages}
```

- `key`: `check:uplift`, `gear`, `update`, `garmin_sync`.
- `level`, which sets the order:
  1. `broken`: something has stopped working (Garmin sync failing)
  2. `person`: someone is waiting on you (link request, suggestion, invitation)
  3. `news`: something happened (a goal reached, a friend passing you)
  4. `todo`: To check, gear due, gear to match, leftover athletes, import again
  5. `info`: a newer Headwind, start-up repairs
- `count`: how many are waiting, used by **Not now**.
- `pages`: the endpoints that leave it out.

News comes above `todo` because it is short-lived, and would otherwise sit out of sight behind a long backlog.

To check keeps the order of `checks.shown()` within its level. A source whose feature is off gives nothing. One that fails is logged and left out: a notice must never break a page.

### Not now

Without this the bar would be a nuisance: a copy of real data has 147 uplift days waiting, and that line would sit on every page until all were answered.

`NoticeDismissed (key PRIMARY KEY, count, at)`, a new database step:

- **Not now** hides a notice from the bar until its count goes **above** the count when it was pressed. One new uplift day brings the line back.
- When the count falls, the kept count falls with it. Otherwise answering 5 of 147 would hide the next 5 new ones.
- When nothing is left, the row is deleted.
- **The dashboard always lists it**, so nothing is lost by pressing it.
- `broken` can be put away for a day only.
- The update keeps the rule it has: `UpdateCheck.dismissed`, by version, hidden everywhere.

### News

The other notices are worked out from what is waiting, so they go by themselves. News has happened, so it has to be kept, and marked once seen:

`News (id, kind, title, body, page, at, seenAt)`, a new database step.

- **What goes in:** a goal reached, a friend overtaking you in a challenge, a friend passing you on a trail or finishing it, and a new leader on a segment race.
- **What doesn't:** gear due, suggestions, invitations and link requests (already notices), a backup or copy that's ready (already a pill), and the coach's notes (one for nearly every activity, and on its page).
- **Written where it's sent.** `services/news.py` has one function that keeps the row, then sends it as now. `goal_news`, `trail` and `segment_race` call it in place of their own sending. They already work out what is news and say it once, and that doesn't change. A row is kept whether or not ntfy or Home Assistant is set up, but not while the feature is off.
- **Nothing from before.** The table starts empty, so an update brings no flood of old news.
- **On the bar:** one line. One item shows its title ("Autumn 500: Sam overtook you"), several show the newest and how many more.
- **Seen** when its link is opened, or with **Dismiss**, which marks all of it seen. This takes the place of **Not now**, as there is nothing to come back to. Loading a page with the bar on it doesn't count as seeing it.
- **It leaves the bar after 7 days**, seen or not.
- **The News page** (`/news`), linked from the dashboard's list, has the last 90 days, newest first. Older rows are deleted at start-up.

## What it may cost

Every page pays for this, and the page frame is one SQL statement today (`services/page_facts.py`, held to that by `tests/test_request_cost.py`). Timed on a copy with 3,632 activities:

| Read | First | After that |
|---|---|---|
| Open checks, the count alone | 1.6 ms | 0.06 ms |
| `checks.refresh` (sport and merged gear), which can write | 21 ms | 4 ms |
| `kit.due_items` | 0.4 ms | 0.3 ms |
| `reimport.pending` (1,618 waiting) | 289 ms | 39 ms |

Bike parts couldn't be timed, as that data has no bikes. `gear.due_items` runs several queries a part, so it's too much for every page whatever the figure.

The rules that follow:

- **The bar reads counts, and the newest unseen news, in the `page_facts` statement.** It adds no queries.
- **It never calls `checks.refresh`.** The dashboard, the Import page and the lists still do. The sport and merged gear counts on other pages can be behind until one of those is opened.
- **Gear due is kept, not worked out:** a small stored summary (`GearDue`), emptied by triggers when gear or an activity's gear changes and good for one day. The next page works it out again, the one time the bar adds queries.
- **Import differences stay off the bar.** They're slow to read and there can be thousands. The Import page has them.

## Order of work

Each step can be released on its own, with its CHANGELOG, `docs/UI.md` and `docs/FEATURES.md` changes.

1. **The frame, with what every page has already.** `services/notices.py`, `templates/_notices.html`, and the update, start-up repair and leftover notices moved onto it. Their blocks in `base.html` and the dashboard's leftover card go. The map pages sized from `100vh` (heatmap, roughness, route planner) allow for the bar's height.
2. **To check on the bar, and Not now.** The open counts join `page_facts`, the database step adds `NoticeDismissed`, and the dashboard's card becomes the open list. This is the step that delivers what was asked for.
3. **People waiting:** link requests, suggestions and invitations.
4. **News:** the `News` table, `services/news.py` with the three senders moved onto it, the bar's line and the News page.
5. **Garmin sync failing.** Only after several failures in a row, as one is often a passing fault and it retries within half an hour.
6. **Gear:** the stored summary, then gear due and gear to match.
7. **The phone apps:** `GET /api/v1/notices`, news included, with the update notice.
   - **The server decides everything but where a row goes.** `notices.for_phone` gives the dashboard's list, put away ones marked `hidden`, and 90 days of news. Like the dashboard it calls `checks.refresh`, or someone who only uses the app would have old counts of two kinds.
   - **`away.mark`** is what the web's form would send back: how many were waiting, the version, or the newest item. `POST /api/v1/notices/away` takes it and replies with the new list. `POST /api/v1/news/<id>/open` marks an item seen and gives its page.
   - **In the apps:** the count is on the Today tab, the most urgent notice is Today's first card, and the bell opens the list. A goal's news opens Today's goals. The apps have no screen for the rest, so those open the web page. To check moves to the app's own screen once there is one (`docs/CHECKS-PLAN.md`, step 6).
   - **An older server** answers 404, and then nothing about notices shows.

## Tests

- The frame is still one statement, on a page with notices of every kind.
- **Not now**: hidden at the same count, back at one more, right after some are answered, gone at none.
- **News**: kept once for each event with ntfy and Home Assistant off, not kept with its feature off, gone from the bar when opened, dismissed or 7 days old, and still on the News page. What ntfy and Home Assistant are sent is unchanged.
- The order, the feature switches, the page a notice is left out on, and a source that raises.
- Not on the login, setup or shared-link pages. In the demo, no update or start-up repair notice, as now.
- The dashboard's existing links (`check=<kind>`, the blips form) still work.
- In a browser at phone and desktop width: the bar open and closed, and the three map pages.

## Decided

2026-12-24:

1. **To check is on every page**, with **Not now** to put a backlog away.
2. **The dashboard still lists what was put away**, so there is always one complete list. The update notice is the exception: **Not now** hides it everywhere, as today. News that has been seen is on the News page instead.
3. **News is in the bar too.** The 7 days on the bar, the 90 days kept and its place above `todo` are starting points, easy to change.
