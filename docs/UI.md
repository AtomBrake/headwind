# The web UI's shared pieces

Every page is built from the same few pieces in `static/css/style.css`. Use them rather than styling a page on its own, so the same thing looks and behaves the same everywhere, and light mode keeps working.

## Colours

- Every colour is a variable on `:root` in `style.css`. Write `var(--x)` in templates, inline styles and `<style>` blocks; never a hex or `rgb()` value. `tests/test_ui_colours.py` fails on a literal colour, or on a `var(--x)` that isn't defined.
- Chart.js, Leaflet, canvas and SVG attributes can't read `var(--x)`, so they take `cssVar('--x')` (or `cssVar('--x', 0.15)` for a see-through one) from `templates/base.html`. Anything that ends up in a `style` attribute keeps `var(--x)`.
- Pick by meaning, not by look:
  - **Surfaces:** `--main-bg`, `--card-bg`, `--inset-bg` (a well inside a card), `--raised-bg` (secondary buttons, badges), `--field-bg`, `--hover-tint`, `--overlay`.
  - **Lines:** `--border`, `--border-strong`, `--divider` (between the rows of a list).
  - **Text:** `--text`, `--text-strong`, `--text-soft`, `--text-muted`, and `--on-accent` on a solid fill.
  - **Status:** `--accent`, `--success`, `--warning`, `--due`, `--danger` and `--info`. Each has a `-soft` background, a `-line` border and, for the four main ones, a `-text` readable on the soft background.
  - **Data:** `--c-red` … `--c-grey` give one hue per series, sport or nutrient; `--heat-0` … `--heat-4` are the calendar heatmap.
- A colour that comes from Python (sport groups, segment difficulty) is a variable name, such as `'--accent'` or `'var(--info)'`, never a value.

## Buttons

| Class | Use |
|---|---|
| `btn btn-primary` | The one action the page, form or dialog exists for: Save, Add, Create, Import. One per form; on a page, the action in its head. |
| `btn btn-secondary` | Everything else. |
| `btn btn-secondary active` | The chosen one of a row of options (a sport, a period). Picked, not an action, so not orange. |
| `btn btn-danger` | A page's own Delete, in its head. |
| `btn btn-danger-quiet` | Delete, Remove or Revoke in a row, or beside a Save. |
| `btn-sm` | In a table row, a card header or a toolbar. |
| `btn-block` | Full width, for the one action of a narrow form or dialog. |

Words: **Add …** creates something, **Save** stores changes to it, **Delete** gets rid of it for good, **Remove** takes it off something without deleting it, and **Retire** / **Bring back** hide gear that's no longer used, keeping its history.

## Confirmations

Every `confirm()` names the thing, then says what goes with it and what stays, and ends with "This cannot be undone." when that's true:

> Delete Stumpjumper, its parts and its service log? Its rides stay, but will have no bike. This cannot be undone.

A form asks with `data-confirm="…"` (`static/js/actions.js`), and doesn't submit on Cancel.

## Page head

The topbar holds the title, the page's actions (`{% block topbar_actions %}`) and the way back. The way back is the page above this one, named before the title (Gear › Stumpjumper), set with:

```jinja
{% block parent %}<a href="{{ url_for('gear.index') }}">Gear</a>{% endblock %}
```

Don't add "← Back" buttons; a form's **Cancel** stays.

On a phone the actions wrap to a second row under the title rather than widen the page. When a page has more than a few, keep the main ones as buttons and put the rest in a ⋯ menu, with the page's Delete last in it (the ride page does this):

```jinja
<details class="more-menu">
  <summary class="btn btn-secondary" title="More" aria-label="More actions">⋯</summary>
  <div class="more-menu-list">
    <a href="…">Download GPX</a>
    <form method="POST" action="…" data-confirm="…"><button type="submit" class="danger">Delete</button></form>
  </div>
</details>
```

A word that can go on a phone goes in `<span class="wide-only">`: `‹<span class="wide-only"> Prev</span>` A table column that can go puts `wide-only` on its `<th>` and each of its `<td>`s (the activity page's segment table, Started).

## Page sections

A long page of cards (To review) groups them under headings, with a row of links to each at the top:

```html
<nav class="page-toc" aria-label="Sections of this page">
  <a class="btn btn-secondary btn-sm" href="#changes">Changes</a>
  <a class="btn btn-secondary btn-sm" href="#to-check">To check<span class="count">12</span></a>
</nav>
<section class="page-section" id="you">
  <h2 class="section-head">You</h2>
  <p class="hint">One line on what the section holds.</p>
  <div class="card">…</div>
</section>
```

- `.page-section` spaces its cards itself: don't give them margins.
- `.section-grid` puts short cards side by side, as many as fit.

## Settings pages

A page of settings is `templates/settings/<slug>.html`, extending `settings/_page.html` (the page list, the search box, the line on what the page is for) with its cards in `{% block cards %}`. `services/settings_pages.py` is the one list of the pages and of every setting: the front page, the page list, the search and the old `/settings#garmin` links all read it.

- **To add a setting:** put it on the page it's about, in a card with an `id`, and add a `Setting` with the words someone might type for it. `tests/test_settings_pages.py` fails when either half is missing.
- **Each card is its own form and saves only its own fields,** to its own route, which goes back to the card with `_back('card')`. Never post another card's values.
- **Link to a card with `settings_path('garmin')`** in a template and `settings_pages.path('garmin')` in Python, never a typed address, so it can move.
- **One or two lines say what a card does.** Longer explanation, and the options few people need, go in `<details class="more-about">`. What leaves the server, and who gets it, stays in view.
- A setting that belongs to one page's work (the calorie goals, the step source) lives on that page, with a `Setting` whose `url` is that page's address so the search finds it.

## Text

- `.hint` is helper text: what a field, card or list is for, or what happens next. It's the one class for it; `.text-muted` is the old name.
- `.card-title` is the small upper-case heading of a card.

## Spacing and text sizes

Use these classes, not a `margin` or `font-size` in a `style` attribute. There are six steps of space and six sizes of text; take the nearest rather than adding one.

| Step | Space | Above | Below |
|---|---|---|---|
| 1 | 0.25rem | `mt-1` | `mb-1` |
| 2 | 0.5rem | `mt-2` | `mb-2` |
| 3 | 0.75rem | `mt-3` | `mb-3` |
| 4 | 1rem | `mt-4` | `mb-4` |
| 5 | 1.25rem | `mt-5` | `mb-5` |
| 6 | 1.5rem | `mt-6` | `mb-6` |

- `m-0` is no margin at all, and `mt-0` / `mb-0` none above or below. `m-0 mb-3` is none but below, for a `<p>` or a heading.
- Text: `text-2xs` (0.6875rem), `text-xs` (0.75), `text-sm` (0.8125), `text-md` (0.875), `text-lg` (1) and `text-xl` (1.25). They set only the size: helper text is still `.hint`. A bigger headline figure keeps its own size.
- They win over a component's own margin or size, so look for a piece that already spaces itself first (`.page-section`, `.form-group`, `.form-actions`).
- An `<a>` with no class is coloured as a link; one with any class isn't. Put the size on the element around it.
- Pages are being moved over a few at a time. `tests/test_ui_spacing.py` lists the ones that are done and fails if an inline margin or text size comes back; add a page to it when you convert it.

## Empty states

A list or page with nothing in it yet gets an icon, one line saying what goes there, a hint on how to get some, and the action:

```html
<div class="card empty-state">
  <div class="empty-icon">🏁</div>
  <h3>No segments yet</h3>
  <p>Open any ride that has a map, then click <strong>Create Segment</strong>.</p>
  <a class="btn btn-primary" href="…">…</a>
</div>
```

Inside a card that already exists, drop `card`.

## Tables

```html
<div class="table-wrap">
  <table class="table">
    <thead><tr><th>Ride</th><th class="num">Distance</th></tr></thead>
    <tbody><tr><td>…</td><td class="num">{{ a.distance | fmt_dist }}</td></tr></tbody>
  </table>
</div>
```

- `.table-compact` is for a dense table. `.flush` is for a table that runs to the edges of a card with no padding.
- `.num` is for numbers: right-aligned, in figures of equal width.
- `<tr class="grp">` is a group heading inside the body.
- Don't put padding, borders or font sizes on cells.
- A name that opens its page (a segment, an activity) is a plain `<a>` in its cell: the text colour, underlined on hover (always on a touch screen). It is the way in: no "View" button or arrow beside it.

### Sorting

`<table class="sortable">` sorts on a click on a heading (`static/js/app.js`); each heading becomes a button with an arrow, and `aria-sort` says which column and which way.

```html
<table class="table sortable" data-sort-name="parts">
  <thead><tr><th>Part</th><th data-first="desc">Used</th><th></th></tr></thead>
  <tbody><tr><td>Chain</td><td data-sort="{{ st.meters }}">{{ st.meters | fmt_dist }}</td><td>…</td></tr></tbody>
</table>
```

- Give a cell `data-sort` with the raw value (metres, seconds, m/s, an ISO date) whenever the text is worded or in the rider's units. Without it the cell's text is used (numbers as numbers, text ignoring case). An empty value or "—" goes last either way.
- A pace sorts on seconds a metre (`1 / mps`), so ascending is fastest first, as its arrow shows.
- The first click sorts ascending. `data-first="desc"` makes it descending where the biggest or newest is wanted first: distances, counts, climbing, speed, dates. Times and paces start fastest first.
- `aria-sort="ascending"` (or `descending`) on a heading in the markup says the rows already come in that order.
- A heading with no text, or with `data-nosort`, doesn't sort. `data-col` names a column whose heading changes (Pace or Speed).
- The choice goes in the URL: `?sort=used`, `?sort=-used` for descending. A page with more than one sortable table names each with `data-sort-name`, which is the parameter instead of `sort`.
- `tr.grp` rows stay put and the rows under each sort among themselves; a `<tr data-follows>` (an edit row) stays under the row before it. Totals go in a `<tfoot>`.
- A page that fills a table with script sets `data-sort` as it fills the cells and calls `sortTable(table)` afterwards.
- Leave a table alone when its order is the point (a duplicate's comparison, import results).

## Lists of activities

Every list of activities but the Activities page (dashboard, a bike's, kit's or rider's page) draws its rows with the one macro in `templates/_activity_row.html`: sport icon, name, then date, distance, time, speed or pace by sport, and the climb where the sport has one.

```jinja
{% from '_activity_row.html' import activity_row %}
<div data-pick-list>{% for a in rows %}{{ activity_row(a) }}{% endfor %}</div>
```

- The query needs `id`, `name`, `sportType` (or `sport`), `startDateLocal`, `distance`, `movingTime`, `averageSpeed` and `totalElevationGain`; `riderName` / `riderAvatar` add the rider at the end.
- `date=false` where a day heading already gives the date; `more=[…]` adds figures to the second line (kcal, steps).
- `{% call activity_row(a) %}…{% endcall %}` puts controls at the end of the row, above the link. They hide while the Select bar is on.
- `gear_row(a, pickers, back)` (same file) is a row with a bike or kit picker at the end, for the "no gear" list; `a.isRide` picks which.
- The Activities page is the one place activities are in a table (`templates/_activity_table.html`): every year's, a page at a time (`per=`), with the columns picked, in their order (`cols=`), both remembered in the session. Its headings are links that sort the whole list on the server (`COLUMNS` and `SORTS` in `services/activity_filters.py`), so it isn't a `.sortable`, which would only sort the page shown. The tags, faces and gear picker are the row's own macros (`act_tags`, `act_faces`, `gear_picker`). Anywhere else, use the row.

## Notices

What is waiting for the athlete is a notice (`services/notices.py`), never a card or message of a page's own. It's called that in the code because **Notifications** in Settings means ntfy.

- **The bar** (`templates/_notices.html`, in `base.html`'s `notices` block) is one line under the title bar with the most urgent notice, and a `<details>` with the rest, so it needs no script. **The dashboard** lists them all in its first card instead (`notice_list`), those put away too; a friend's dashboard has the bar. Both draw a line with `notice_line` (`templates/_notice_line.html`).
- **A notice** has `text` (one short sentence, all that shows while the bar is closed, cut to one line), `hint` (the rest, once it's open) and one action, a link such as **Check them**. A shortcut goes on the dashboard only.
- **To add one**, write a function under `@source(key, level, …)` in `services/notices.py`; its docstring has an example. The level gives its place and the colour: `broken` (red), `person` and `todo` (amber), `news` and `info` (accent). It's left out on the page its action opens, and on the endpoints in `pages`.
- **It may not cost a page anything.** What a source reads is a `SELECT` of one value in its `sql`, which joins the frame's one statement (`services/page_facts.py`; `tests/test_request_cost.py`). It never calls `checks.refresh`, and anything slow is worked out elsewhere and kept.
- **Not now** hides it until more are waiting than when it was pressed, or for a day when it's `broken`. A source with another rule (the update, by version) gives its own form as `put_away`.
- **A page sized from `100vh`** takes `var(--notices-h)` off as well: `height: calc(100vh - 130px - var(--notices-h))`. It's `0px` with no bar.
- **The phone apps** draw the same list from `GET /api/v1/notices` (`notices.for_phone`), so a new source shows there with no work in the apps: its action opens the web page. For one of the app's own screens, add the key to `NoticeDestination` in both (`NoticeStore.swift`, `Notices.kt`). A source with its own `put_away` also needs a line in `notices.PUT_AWAY`.
- Messages after an action ("Saved") stay `.flash-auto` and fade, or, when the answer has to be read (whether a map key works), are flashed as `card:success`, `card:error` or `card:warning` and shown in the card itself, where they stay (`templates/settings/maps.html`); and work under way stays in the title bar's pills.

## What a check found

Every kind of check on an activity (`services/checks`, `docs/CHECKS-PLAN.md`) meets the athlete in the same places, so a new kind adds no card of its own:

- **The activity page's To check card** (`templates/_checks.html`), at the top in the warning colours: each finding waiting for an answer, with its title, its kind's own part (`templates/_check_<kind>.html`, the figures it needs), the words the phone apps show too, and its answers as buttons, the first the one suggested. An answer that changes something says so in `confirm`, which becomes the button's `data-confirm`.
- **The activity page's Changes card** (`templates/_changes.html`), further down: what was changed and what was answered, newest first, the figures before and after in the athlete's units, and **Undo** on the change that can be undone. Its words (`templates/_change_figures.html`) are the phone API's `changes` too: a new column gets its label and format there, once.
- **The order is the kinds' `SHOWN`, not their re-run order** (`checks.shown`): "looks wrong" first, as it keeps activities out of the analytics, on the dashboard and the activity page. Its reasons come before its own part (`_check_looks_wrong.html`); the others' words come after theirs. **Delete** is `btn-danger-quiet`, never the suggested one.
- **The notices bar and the dashboard's list** (above, **Notices**): one line for each kind with something waiting, each linking to the list filtered to it (`check=<kind>`). A kind's shortcut goes under its line, on the dashboard only ("looks wrong"'s **Delete the blips**). A filter's old name (`uplift=maybe`, `climb=check`) redirects to it (`activity_filters.OLD_ARGS`).
- **To review's To check card** (`#to-check`) has the same lines, without the shortcuts. Another page that finds something to ask (the Garmin **Activity types** page, the Gear page) says how many and links to the list filtered to its kind, with a `why=` where it is one source of several (`check=sport&why=garmin`), never a review form of its own. A kind that needs a feature (`merged_gear` needs Gear) has `enabled(rider_id)`, and asks nothing while it's off.
- **A question with several sources** (the sport: its pace, Garmin's type, the other recording) gives one **Use <sport>** when they agree and a button each when they don't, each with its source's id (`garmin`, `other`, `pace`), so an answer says which it took; the words say what each source says, copies that say the same thing in one sentence, then what the change would do ("Changed to Swim, it would count …", in the conditional: nothing has changed yet). A change by hand settles it and goes into the Changes card as one the athlete made.
- **A list filtered to one kind** (`check=<kind>`) has that kind's answers in the selection bar (its `MANY`, `ActivityFilters.answers`), posted to `routes/checks.answer_many` with the ids picked; each is answered on its own and the flash says how many were left as they were. More than 10 go to the worker (`services/bulk_jobs.py`), and the pill at the top of every page says the same when it's done; a new change to many activities goes through `bulk_jobs.submit` too. A choice inside a kind goes beside the To check choice only while it's picked ("looks wrong"'s **Why**, the sport's **Says who**, both `why=`, from `ActivityFilters.WHY`). A row that looks wrong says why under its figures (`.act-flag`), on every list.
- **Where a finding is on the track**: a kind's own part picks out a stretch or a reading with a `span-pick` button (`aria-pressed="false"`) calling `showSpan(i0, i1, this)` with indices in the streams, `showClimb(t0, t1, this)` by seconds or `showStretch(d0, d1, this)` by metres, which draws it on the map and shades it on the charts; offered only while the map's points are the streams' (`coords_from_stream`). The words say where too ("at 4.2 km, 23:20 in"), and the value itself, as the charts are thinned and may not draw the reading. "Looks wrong"'s top speed and heart rate do this (`#spikeSpots`, `sanity.spikes`), each button with the text's own words for its place. The apps do the same from the API's `show` (`services/phone_checks._spans`): a kind that gains places on the web gets them there too.
- **An answer with an input** (the uplift day's lifts, "looks wrong"'s date) puts its fields in the kind's own part, outside the answer's form, tied to it with `form="answer-<kind>-<answer>"`: each answer's form has that id. A field that can be sent with nothing ticked adds an empty hidden one of the same name, so "none" isn't read as "not sent" (and the default). `routes/checks.answer` passes one value as a string, several as a list. An input it can't use (a date that can't be right either) comes back as a flash error on the page, not an error page. The phone API lists an answer whose input has no default only for an app that asks with `?inputs=1`.
- **A fix made without asking** (`ASK = False`: the sensor's distance, the top speed, Strava's climb, the moving time, Zwift's sport; `services/checks/auto.py`) never appears in the To check card or count. It is a row with status `auto` and an entry in the Changes card, **Done automatically**, whose **Undo** keeps what was recorded (the row becomes `kept`, so nothing puts it right again) and flashes the kind's `DONE['undo']`. The list finds them under **More filters → To check → Fixed without asking** (`check=auto`), with **Which fix** (`why=<kind>`) beside it. A start-up repair or a one-off pass that made any writes one line in **Settings → Status and logs**, **Fixed without asking**, saying how many of each, with **See them** linking to `check=auto` (the row's `link`), never a line of its own per fix.
- **A crop** (`services/crop.py`, `templates/crop.html`) isn't a check, but its entry in the Changes card is like one's (kind `crop`). While it stands, a fix made before it can't be undone: the card says to undo the crop first, and a finding whose only answer is its undo isn't shown.
- **What a kind shows once answered stays where it was**: the uplift day's runs and lifts further down (`_uplift.html`), the climb chart's "(from the map)". The page hides that card's own question while the To check card asks it (`uplift.waiting`).

## News

Something that has happened, and waits for no answer (a goal reached, a friend overtaking you), goes through `services/news.tell`, which keeps a row in `News` and then sends it through ntfy and Home Assistant. Never send news by itself: it would be missing from the News page. A new kind goes in `news.KINDS`, with the feature it's not kept without. What waits for an answer (an invitation, a link request, a suggestion) isn't news: it's sent with `goal_news._send`, which keeps nothing.

- **The News page** (`/news`) has the last 90 days. An item's link is `news.open_item`, never the page it's about, as that is what marks it seen. **Dismiss** posts `upto`, the newest id the page showed, so news that came since stays unseen, and `next`, where to go back to.
- **On the bar** it's one notice (`news`, `services/notices.py`) from `news.UNSEEN_SQL`, the newest unseen item under 7 days old and how many there are: a single item links to itself, several to the News page. **Dismiss** takes the place of **Not now**. The dashboard links to the News page once there's anything on it, under its list, or beside the date with nothing waiting.

## Forms

One layout: the label above the field, a `.hint` below it, and an error in a `.flash.flash-error` at the top of the page or form (the route passes `error`).

```html
<div class="form-group">
  <label for="bikeName">Name</label>
  <input id="bikeName" name="name">
  <p class="hint">Shown on the Gear page and on each ride.</p>
</div>
```

- `.form-grid` lays several fields side by side, as many as fit, sharing out the whole width, and one to a row on a phone. Its fields are `.form-group`s, or a `<label>` wrapping its field (`<label>Brand<input name="brand"></label>`); `.wide` takes a whole row. Such a label is a flex column, so label words with markup inside go in one `<span>` (`<label><span>Target (<span data-unit-for="…">km</span>)</span><input …></label>`), or each piece stacks on its own line.
- `.check` is a checkbox or radio with its words beside it: `<label class="check"><input type="checkbox"> Commute</label>`. Several in a row go in `.checks`; a group with a heading is a `<fieldset>` with a `<legend>`. A field inside its words (`Keep those of my latest <input type="number"> activities`) goes inside the words' `<span>`, not beside the box: `.check` makes it one line high on the words' baseline, 4.5rem wide, so the box stays level with the first line. Give it an `aria-label`, and no inline size or display.
- `.form-actions` is the row of buttons at the end: the one primary action first, then Cancel and a hint.
- `details.gcard` is a card that opens, for a form that's needed now and then ("+ Add a part").
- The toolbar above a list (`.toolbar`, `.form-group-sm`) is the one smaller layout, for search and filter fields.
- Don't set font sizes, colours or margins on labels and fields.

## Chips

`.chip` is a small label on a row or card: `.chip.ok`, `.soon`, `.due`, `.overdue` for wear and status, `.chip.default` for the default bike.

`.link-chip` is a link to what a page's subject is part of, in ordinary words, in a `.link-chips` row near the top: the trail challenges an activity counts for ("🧭 Coast to Coast: 12.4 km of the trail"). The card further down keeps the details and controls.

## Dates and numbers

Dates go through `fmt_date` (`15 May 2026`), moments Headwind recorded itself (`datetime('now')`, UTC) through `fmt_when` (`24 Oct 2026, 14:05`, at home time), and distances, climbs, speeds and paces through the `services/units.py` filters (`fmt_dist`, `fmt_elev`, `fmt_speed`, `fmt_rate`, `dist_val` …). Page scripts use `window.UNITS`. Never slice an ISO date (`[:10]`) or write your own 1609.344.

## Page scripts

The Content-Security-Policy (`CSP` in `app.py`) runs only scripts from Headwind's own files, so nothing inline: no `<script>` with code
in it, no `onclick=` or other `on…=` attribute, no `javascript:` link. `tests/test_security_headers.py` fails on any of them, in the
templates and in the markup the scripts build.

- A page's script is a file in `static/js`, named after the page, loaded with `<script src="{{ url_for('static', filename='js/….js') }}">`
  where the inline one was. It's a plain script, not a module, so its functions are globals the handlers below can call.
- What the page knows goes in a JSON block the script reads, or for a value or two, in `data-` attributes on its `<script>` tag:

  ```jinja
  <script type="application/json" id="rideData">{{ {'id': activity.id, 'coords': coords} | tojson }}</script>
  <script src="{{ url_for('static', filename='js/activity.js') }}" data-refresh></script>
  ```
  ```js
  var PAGE = JSON.parse(document.getElementById('rideData').textContent);
  if (document.currentScript.hasAttribute('data-refresh')) …
  ```
- Handlers are `data-click`, `data-change`, `data-input`, `data-submit`, `data-keydown` and `data-error`, with the call an `on…=` would
  have had: `data-click="importAgain({{ r.id }}, this)"`. Arguments can be numbers, `'strings'`, `true`, `false`, `null`, `this`,
  `event` and `this.value`-style properties; several calls go with `;`, and one that returns `false` cancels the default, like
  `return f()` did. Anything more (an assignment, an `if`) goes in a named function in the page's script. A function declared with
  `let` or `const` isn't reachable from a handler: use `function`.
- No function needed for the common ones: `data-confirm="…"` on a form, `data-autosubmit` on a field that submits its form when
  changed, `data-busy` (or `data-busy="Saving…"`) on a form whose button is disabled once it's sent, and `setDisplay(id, value)` /
  `toggleHidden(id)` (`static/js/app.js`) to show or hide something.

