# The web UI's shared pieces

Each page uses the same small set of parts from `static/css/style.css`. Use these parts, and do not add special styles to one page. The same thing then looks and works the same on all pages, and light mode continues to work.

## Colours

- Each colour is a variable on `:root` in `style.css`. Write `var(--x)` in templates, inline styles and `<style>` blocks. Never write a hex or `rgb()` value. `tests/test_ui_colours.py` fails if it finds a literal colour, or a `var(--x)` without a definition.
- Chart.js, Leaflet, canvas and SVG attributes cannot read `var(--x)`. For these, use `cssVar('--x')` from `templates/base.html`, or `cssVar('--x', 0.15)` for a transparent colour. A value that goes into a `style` attribute keeps `var(--x)`.
- Select a colour by its meaning, and not by its look:
  - **Surfaces:** `--main-bg`, `--card-bg`, `--inset-bg` (an area inside a card), `--raised-bg` (secondary buttons, badges), `--field-bg`, `--hover-tint`, `--overlay`.
  - **Lines:** `--border`, `--border-strong`, `--divider` (between the rows of a list).
  - **Text:** `--text`, `--text-strong`, `--text-soft`, `--text-muted`, and `--on-accent` on a solid fill.
  - **Status:** `--accent`, `--success`, `--warning`, `--due`, `--danger` and `--info`. Each has a `-soft` background and a `-line` border. The four main ones also have a `-text` colour that you can read on the soft background.
  - **Data:** `--c-red` … `--c-grey` give one colour for each series, sport or nutrient. `--heat-0` … `--heat-4` are for the calendar heatmap.
- A colour from Python (sport groups, segment difficulty) is the name of a variable, such as `'--accent'` or `'var(--info)'`, and never a value.
- The key of a chart lists only what the chart shows. `static/js/recolour.js` does this for each Chart.js chart, so a page does not have to. It leaves out bars that are all 0, and lines and points without values.

## Buttons

| Class | Use |
|---|---|
| `btn btn-primary` | The one main action of the page, form or dialog: Save, Add, Create, Import. Use one in each form. On a page, use it for the action in the page head. |
| `btn btn-secondary` | All other actions. |
| `btn btn-secondary active` | The selected option in a row of options (a sport, a period). It is a selection and not an action, so it is not orange. |
| `btn btn-danger` | The Delete button of a page, in its head. |
| `btn btn-danger-quiet` | Delete, Remove or Revoke in a row, or adjacent to a Save button. |
| `btn-sm` | In a table row, a card header or a toolbar. |
| `btn-block` | Full width, for the one action of a narrow form or dialog. |

`btn` puts its text in the centre, at each width. Do not add `justify-content: center` to a button.

Use these words:

- **Add …** creates something.
- **Save** keeps the changes to it.
- **Delete** removes it permanently.
- **Remove** takes it off something, but does not delete it.
- **Retire** / **Bring back** hide and show gear that is no longer in use. The gear keeps its history.

## Confirmations

Each `confirm()` names the thing. Then it says what goes with it and what stays. If you cannot undo the action, it ends with "You cannot undo this.":

> Delete Stumpjumper, its parts and its service log? Its rides stay, but will have no bike. You cannot undo this.

A form asks with `data-confirm="…"` (`static/js/actions.js`). If the user selects Cancel, the form does not submit.

## Page head

The topbar has the title, the actions of the page (`{% block topbar_actions %}`) and the way back. The way back is the page above this one, and its name is before the title (Gear › Stumpjumper). Set it with:

```jinja
{% block parent %}<a href="{{ url_for('gear.index') }}">Gear</a>{% endblock %}
```

Do not add "← Back" buttons. A form keeps its **Cancel** button.

On a phone, the actions go to a second row under the title, so that the page does not become wider. If a page has many actions, keep the main ones as buttons and put the others in a ⋯ menu. Put the Delete of the page last in the menu. The ride page does this:

```jinja
<details class="more-menu">
  <summary class="btn btn-secondary" title="More" aria-label="More actions">⋯</summary>
  <div class="more-menu-list">
    <a href="…">Download GPX</a>
    <form method="POST" action="…" data-confirm="…"><button type="submit" class="danger">Delete</button></form>
  </div>
</details>
```

If a word is not necessary on a phone, put it in `<span class="wide-only">`: `‹<span class="wide-only"> Prev</span>` If a table column is not necessary on a phone, put `wide-only` on its `<th>` and on each of its `<td>`s. An example is the Started column in the segment table of the activity page.

## Page sections

A long page of cards (To review) puts them in groups with headings. At the top, a row of links goes to each group:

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

- `.page-section` sets the space between its cards. Do not give them margins.
- `.section-grid` puts short cards side by side, as many as the width permits.

## Settings pages

A settings page is `templates/settings/<slug>.html`. It extends `settings/_page.html`, which has the page list, the search box and the line about the purpose of the page. Its cards are in `{% block cards %}`. `services/settings_pages.py` is the one list of the pages and of all settings. The front page, the page list, the search and the old `/settings#garmin` links all read it.

- **To add a setting:** put it on the page for its subject, in a card with an `id`. Then add a `Setting` with the words that a person would type to find it. `tests/test_settings_pages.py` fails if one of the two is missing.
- **Each card is its own form and saves only its own fields.** It posts to its own route, which goes back to the card with `_back('card')`. Never post the values of a different card.
- **To link to a card**, use `settings_path('garmin')` in a template and `settings_pages.path('garmin')` in Python. Never type the address, because the card can move.
- **Use one or two lines to say what a card does.** Put a longer explanation, and options that few people need, in `<details class="more-about">`. Always show which data leaves the server, and who gets it.
- **A setting for the work of one page** (the calorie goals, the step source) stays on that page. Add a `Setting` with the address of that page in `url`, so that the search finds it.

## Text

- `.hint` is for helper text: the purpose of a field, card or list, or what happens next. Use only this class for helper text. `.text-muted` is its old name.
- `.card-title` is the small upper-case heading of a card.

## Spacing and text sizes

Use these classes, and not a `margin` or `font-size` in a `style` attribute. There are six steps of space and six text sizes. Use the nearest one, and do not add a new one.

| Step | Space | Above | Below |
|---|---|---|---|
| 1 | 0.25rem | `mt-1` | `mb-1` |
| 2 | 0.5rem | `mt-2` | `mb-2` |
| 3 | 0.75rem | `mt-3` | `mb-3` |
| 4 | 1rem | `mt-4` | `mb-4` |
| 5 | 1.25rem | `mt-5` | `mb-5` |
| 6 | 1.5rem | `mt-6` | `mb-6` |

- `m-0` gives no margin. `mt-0` / `mb-0` give no margin above or below. `m-0 mb-3` gives a margin only below, for a `<p>` or a heading.
- The text sizes are `text-2xs` (0.6875rem), `text-xs` (0.75), `text-sm` (0.8125), `text-md` (0.875), `text-lg` (1) and `text-xl` (1.25). They set only the size, so helper text still uses `.hint`. A larger headline figure keeps its own size.
- These classes override the margin or size of a component. Thus, first look for a part that already sets its space (`.page-section`, `.form-group`, `.form-actions`).
- An `<a>` without a class has the colour of a link. An `<a>` with a class does not. Put the size on the element around the link.
- We change the pages to these classes a small number at a time. `tests/test_ui_spacing.py` lists the pages that are complete, and fails if an inline margin or text size comes back. When you change a page, add it to the list.

## Empty states

A list or page without data shows an icon, one line about what goes there, a hint about how to add it, and the action:

```html
<div class="card empty-state">
  <div class="empty-icon">🏁</div>
  <h3>No segments yet</h3>
  <p>Open any ride that has a map, then click <strong>Create Segment</strong>.</p>
  <a class="btn btn-primary" href="…">…</a>
</div>
```

Inside a card that already exists, remove `card`.

## Tables

```html
<div class="table-wrap">
  <table class="table">
    <thead><tr><th>Ride</th><th class="num">Distance</th></tr></thead>
    <tbody><tr><td>…</td><td class="num">{{ a.distance | fmt_dist }}</td></tr></tbody>
  </table>
</div>
```

- `.table-compact` is for a dense table. `.flush` is for a table that goes to the edges of a card without padding.
- `.num` is for numbers. It aligns them to the right, with digits of equal width.
- `<tr class="grp">` is a group heading inside the body.
- Do not put padding, borders or font sizes on cells.
- A name that opens a page (a segment, an activity) is a plain `<a>` in its cell. It has the text colour, with an underline on hover (always on a touch screen). It is the only link to the page: do not add a "View" button or an arrow.

### Sorting

With `<table class="sortable">`, a click on a heading sorts the table (`static/js/app.js`). Each heading becomes a button with an arrow. `aria-sort` shows the column and the direction.

```html
<table class="table sortable" data-sort-name="parts">
  <thead><tr><th>Part</th><th data-first="desc">Used</th><th></th></tr></thead>
  <tbody><tr><td>Chain</td><td data-sort="{{ st.meters }}">{{ st.meters | fmt_dist }}</td><td>…</td></tr></tbody>
</table>
```

- Give a cell `data-sort` with the raw value (metres, seconds, m/s, an ISO date) if the text has words or is in the units of the rider. Without it, the script sorts by the text of the cell: numbers as numbers, and text without upper and lower case. An empty value or "—" is always last.
- A pace sorts by seconds for each metre (`1 / mps`). Thus the fastest is first in ascending order, as the arrow shows.
- The first click sorts in ascending order. Use `data-first="desc"` for descending order, if the user wants the largest or newest first: distances, counts, climb, speed and dates. Times and paces start with the fastest.
- `aria-sort="ascending"` (or `descending`) on a heading in the markup shows that the rows already have that order.
- A heading without text, or with `data-nosort`, does not sort. `data-col` names a column with a heading that changes (Pace or Speed).
- The URL keeps the selection: `?sort=used`, or `?sort=-used` for descending order. If a page has more than one sortable table, give each a name with `data-sort-name`. That name replaces `sort` as the parameter.
- `tr.grp` rows do not move, and the rows under each one sort in their group. A `<tr data-follows>` (an edit row) stays under the row before it. Totals go in a `<tfoot>`.
- If a script fills a table, it sets `data-sort` when it fills the cells, and then calls `sortTable(table)`.
- Do not make a table sortable if its order has a meaning (the comparison of a duplicate, import results).

## Lists of activities

One macro in `templates/_activity_row.html` draws the rows of all activity lists, except on the Activities page. These lists are on the dashboard and on the page of a bike, an item of kit or a rider. A row has the sport icon and the name. Then it has the date, distance, time, speed or pace by sport, and the climb if the sport has one.

```jinja
{% from '_activity_row.html' import activity_row %}
<div data-pick-list>{% for a in rows %}{{ activity_row(a) }}{% endfor %}</div>
```

- The query needs `id`, `name`, `sportType` (or `sport`), `startDateLocal`, `distance`, `movingTime`, `averageSpeed` and `totalElevationGain`. `riderName` / `riderAvatar` add the rider at the end.
- Use `date=false` if a day heading already gives the date. `more=[…]` adds figures to the second line (kcal, steps).
- `{% call activity_row(a) %}…{% endcall %}` puts controls at the end of the row, above the link. They do not show while the Select bar is on.
- `gear_row(a, pickers, back)` (same file) is a row with a bike or kit menu at the end, for the "no gear" list. `a.isRide` selects the type of menu.
- The Activities page is the only place with activities in a table (`templates/_activity_table.html`). It has the activities of all years, one page at a time (`per=`), with the selected columns in their order (`cols=`). The session keeps these two values.
  - Its headings are links that sort the full list on the server (`COLUMNS` and `SORTS` in `services/activity_filters.py`). Thus it is not a `.sortable`, which would sort only the current page.
  - The tags, faces and gear menu use the macros of the row (`act_tags`, `act_faces`, `gear_picker`).
  - In all other places, use the row.

## Notices

An item that waits for the athlete is a notice (`services/notices.py`). It is never a special card or message on one page. The code uses the word notice, because **Notifications** in Settings means ntfy.

- **The bar** (`templates/_notices.html`, in the `notices` block of `base.html`) is one line under the title bar. It shows the most urgent notice, and a `<details>` with the others, so it needs no script. **The dashboard** does not have the bar. It lists all notices in its first card (`notice_list`), also those that the user put away. The dashboard of a friend has the bar. The two draw a line with `notice_line` (`templates/_notice_line.html`).
- **A notice** has these parts:
  - `text`: one short sentence. It is all that the closed bar shows, cut to one line.
  - `hint`: the other text, when the bar is open.
  - One action: a link such as **Check them**. A shortcut goes only on the dashboard.
  - `progress`: a percentage, for a progress bar. Only the corrections after an update have it (`updating`). `static/js/app.js` reads `/tasks/update` to move the bar, and offers **Load again** at the end.
- **To add one**, write a function under `@source(key, level, …)` in `services/notices.py`. Its docstring has an example. The level sets the position and the colour: `broken` (red), `person` and `todo` (amber), `news` and `info` (accent). The notice does not show on the page that its action opens, or on the endpoints in `pages`.
- **A number in the sidebar** (`.nav-badge`) must lead to its cause. The page that it opens shows the cause, or has the same number on the link to it. For example, **Settings** and **Status and logs** have the number of start-up repairs that you have not seen, and each of these repairs has the label **New**.
- **It must add no cost to a page.** A source reads one value with a `SELECT` in its `sql`. This joins the one statement of the frame (`services/page_facts.py`; `tests/test_request_cost.py`). It never calls `checks.refresh`. Calculate slow values in a different place and keep the result.
- **Not now** hides the notice until more items wait than at the time of the click. For a `broken` notice, it hides it for one day. If a source has a different rule (the update, by version), it gives its own form as `put_away`.
- **A page with a height from `100vh`** must also subtract `var(--notices-h)`: `height: calc(100vh - 130px - var(--notices-h))`. The value is `0px` when there is no bar.
- **The phone apps** draw the same list from `GET /api/v1/notices` (`notices.for_phone`). A new source thus shows there without work in the apps, and its action opens the web page. To open a screen of the app, add the key to `NoticeDestination` in the two apps (`NoticeStore.swift`, `Notices.kt`). A source with its own `put_away` also needs a line in `notices.PUT_AWAY`.
- **Messages after an action** ("Saved") stay `.flash-auto` and fade. If the user must read the answer (for example, if a map key works), use `card:success`, `card:error` or `card:warning`. The card then shows the message, and the message stays (`templates/settings/maps.html`).
- **Work in progress** stays in the pills of the title bar. The corrections after an update are the exception, because they can change the figures on all pages.

## What a check found

All kinds of check on an activity (`services/checks`, `docs/CHECKS-PLAN.md`) use the same places in the UI. Thus a new kind adds no new card:

- **The To check card of the activity page** (`templates/_checks.html`) is at the top, in the warning colours. It has each finding that waits for an answer, with these parts:
  - its title
  - the part of its kind (`templates/_check_<kind>.html`), with the figures that it needs
  - the words that the phone apps also show
  - its answers as buttons, with the suggested answer first. If an answer changes something, it says so in `confirm`, which becomes the `data-confirm` of the button.
- **The Changes card of the activity page** (`templates/_changes.html`) is further down. It shows what changed and what the athlete answered, with the newest first. It shows the figures before and after in the units of the athlete, and **Undo** on the change that you can undo. Its words (`templates/_change_figures.html`) are also the `changes` of the phone API. Thus a new column gets its label and format there, one time.
- **The order comes from the `SHOWN` value of the kinds, and not from their re-run order** (`checks.shown`). On the dashboard and the activity page, "looks wrong" is first, because it keeps activities out of the analytics. Its reasons come before its own part (`_check_looks_wrong.html`). For the other kinds, the words come after their own part. **Delete** is `btn-danger-quiet`, and is never the suggested answer.
- **The notices bar and the list on the dashboard** (see **Notices** above) have one line for each kind that has open findings. Each line links to the list with the filter for that kind (`check=<kind>`). The shortcut of a kind goes under its line, only on the dashboard (**Delete the blips** for "looks wrong"). The old name of a filter (`uplift=maybe`, `climb=check`) redirects to the new one (`activity_filters.OLD_ARGS`).
- **The To check card of To review** (`#to-check`) has the same lines, without the shortcuts.
  - If a different page finds something to ask (the Garmin **Activity types** page, the Gear page), it shows the number and links to the list with the filter for its kind. If it is one source of many, it adds `why=` (`check=sport&why=garmin`). It never has its own review form.
  - A kind that needs a feature (`merged_gear` needs Gear) has `enabled(rider_id)`, and asks nothing while the feature is off.
- **A question with more than one source** is, for example, the sport: from its pace, from its power, from the type in Garmin, or from the other recording.
  - If the sources agree, it gives one **Use <sport>** button. If they do not, it gives one button for each source. Each button has the id of its source (`garmin`, `other`, `power`, `pace`), so the answer shows which one the athlete used.
  - The words first say what each source says. Copies that say the same go in one sentence. Then the words say what the change would do ("Changed to Swim, it would count …"). They use the conditional, because nothing changed yet.
  - A change by hand settles the question. It goes into the Changes card as a change by the athlete.
- **A list with the filter for one kind** (`check=<kind>`) has the answers of that kind in the selection bar (its `MANY`, `ActivityFilters.answers`). The bar posts them to `routes/checks.answer_many` with the selected ids.
  - Headwind answers each activity separately, and the message tells how many did not change.
  - For more than 10 activities, the worker does the job (`services/bulk_jobs.py`). The pill at the top of each page shows the same message when the job is complete. A new change to many activities must also use `bulk_jobs.submit`.
  - A choice inside a kind goes adjacent to the To check choice, and shows only while the user selects that kind. Examples are **Why** for "looks wrong" and **Says who** for the sport. The two use `why=`, from `ActivityFilters.WHY`.
  - In all lists, a row that looks wrong shows the reason under its figures (`.act-flag`).
- **The position of a finding on the track.** The part of a kind can show a section or a reading with a `span-pick` button (`aria-pressed="false"`). The button draws it on the map and shades it on the charts. It calls one of these:
  - `showSpan(i0, i1, this)` with indices in the streams
  - `showClimb(t0, t1, this)` with seconds
  - `showStretch(d0, d1, this)` with metres.

  Show the button only while the points of the map are the points of the streams (`coords_from_stream`). The words also give the position ("at 4.2 km, 23:20 in") and the value itself, because the charts have fewer points and possibly do not show the reading. The top speed and heart rate of "looks wrong" do this (`#spikeSpots`, `sanity.spikes`), and each button has the same words for the position as the text. The apps do the same from `show` in the API (`services/phone_checks._spans`). Thus a kind that gets positions on the web also gets them in the apps.
- **An answer with an input** (the lifts of the uplift day, the date of "looks wrong") puts its fields in the part of its kind, outside the form of the answer. Connect them with `form="answer-<kind>-<answer>"`, which is the id of the form.
  - If a field can be sent with nothing selected, add an empty hidden field with the same name. The server then does not read "none" as "not sent", which would give the default.
  - `routes/checks.answer` gives one value as a string, and more than one as a list.
  - If the input is not correct (for example, a date that is also impossible), the page shows an error message, and not an error page.
  - If the input has no default, the phone API lists the answer only for an app that asks with `?inputs=1`.
- **A fix without a question** (`ASK = False`; `services/checks/auto.py`) is never in the To check card or the count. These fixes are the distance of the sensor, the top speed, the climb from Strava, the moving time and the sport of Zwift.
  - It is a row with the status `auto`, and an entry in the Changes card, **Done automatically**. **Undo** keeps the recorded data: the row becomes `kept`, so nothing corrects it again. The page shows the `DONE['undo']` message of the kind.
  - The list finds these activities under **More filters → To check → Fixed without asking** (`check=auto`), with **Which fix** (`why=<kind>`) adjacent to it.
  - A start-up repair or a one-off pass that made fixes writes one line in **Settings → Status and logs**, **Fixed without asking**. The line gives the number of each fix, and **See them** links to `check=auto` (the `link` of the row). Never write one line for each fix.
- **A crop** (`services/crop.py`, `templates/crop.html`) is not a check, but its entry in the Changes card is similar (kind `crop`). While the crop is active, you cannot undo a fix from before it. The card tells the user to undo the crop first. A finding does not show if its only answer is that undo.
- **What a kind shows after the answer stays in its earlier place**: the runs and lifts of the uplift day further down (`_uplift.html`), and "(from the map)" on the climb chart. While the To check card asks the question, the page hides the question in that card (`uplift.waiting`).

## News

News is something that happened and needs no answer: a goal that you reached, or a friend who goes ahead of you. Send it with `services/news.tell`, which keeps a row in `News` and then sends it through ntfy and Home Assistant. Never send news in a different way, because the News page would not have it. Add a new kind to `news.KINDS`, with the feature that it needs. An item that waits for an answer (an invitation, a link request, a suggestion) is not news. Send it with `goal_news._send`, which keeps nothing.

- **The News page** (`/news`) has the last 90 days. The link of an item is `news.open_item`, and never the page of its subject, because this link marks the item as seen. **Dismiss** posts `upto`, the newest id that the page showed, so later news stays unseen. It also posts `next`, the page to go back to.
- **On the bar**, news is one notice (`news`, `services/notices.py`) from `news.UNSEEN_SQL`. This gives the newest unseen item of the last 7 days, and the number of items. One item links to itself, and more than one links to the News page. **Dismiss** replaces **Not now**. If the News page has items, the dashboard links to it, under its list or adjacent to the date if no notice waits.

## Forms

There is one layout. The label is above the field and a `.hint` is below it. An error is in a `.flash.flash-error` at the top of the page or form (the route passes `error`).

```html
<div class="form-group">
  <label for="bikeName">Name</label>
  <input id="bikeName" name="name">
  <p class="hint">Shown on the Gear page and on each ride.</p>
</div>
```

- `.form-grid` puts fields side by side, as many as the width permits, and uses the full width. On a phone, there is one field in each row.
  - Its fields are `.form-group`s, or a `<label>` around its field (`<label>Brand<input name="brand"></label>`). `.wide` uses a full row.
  - Such a label is a flex column. If the words of the label contain markup, put them in one `<span>` (`<label><span>Target (<span data-unit-for="…">km</span>)</span><input …></label>`). If you do not, each piece goes on its own line.
- `.check` is a checkbox or radio button with its words adjacent to it: `<label class="check"><input type="checkbox"> Commute</label>`.
  - A row of these goes in `.checks`. A group with a heading is a `<fieldset>` with a `<legend>`.
  - If there is a field in the words (`Keep those of my latest <input type="number"> activities`), put it in the `<span>` of the words, and not adjacent to the box. `.check` gives this field the height of one line and a width of 4.5rem, so the box stays level with the first line. Give the field an `aria-label`, and no inline size or display.
- `.form-actions` is the row of buttons at the end: the one primary action first, then Cancel and a hint.
- `details.gcard` is a card that opens, for a form that people use only sometimes ("+ Add a part").
- The toolbar above a list (`.toolbar`, `.form-group-sm`) is the only smaller layout. Use it for search and filter fields.
- Do not set font sizes, colours or margins on labels and fields.

## Chips

`.chip` is a small label on a row or card. Use `.chip.ok`, `.soon`, `.due` and `.overdue` for wear and status, and `.chip.default` for the default bike.

`.link-chip` is a link to something that the subject of the page is part of. It uses normal words, in a `.link-chips` row near the top. An example is the trail challenges for which an activity counts ("🧭 Coast to Coast: 12.4 km of the trail"). The card further down keeps the details and controls.

## Dates and numbers

- Use `fmt_date` for dates (`15 May 2026`).
- Use `fmt_when` for times that Headwind recorded itself (`datetime('now')`, UTC). It shows `24 Oct 2026, 14:05`, in the home time zone.
- Use the filters in `services/units.py` for distances, climbs, speeds and paces (`fmt_dist`, `fmt_elev`, `fmt_speed`, `fmt_rate`, `dist_val` …).
- In page scripts, use `window.UNITS`.
- Never cut an ISO date (`[:10]`), and never write your own 1609.344.

## Page scripts

The Content-Security-Policy (`CSP` in `app.py`) runs only scripts from the files of Headwind. Thus nothing can be inline: no `<script>` with code
in it, no `onclick=` or other `on…=` attribute, and no `javascript:` link. `tests/test_security_headers.py` fails if it finds one of these in the
templates or in the markup that the scripts build.

- The script of a page is a file in `static/js` with the name of the page. Load it with `<script src="{{ url_for('static', filename='js/….js') }}">`.
  It is a plain script and not a module, so its functions are globals that the handlers below can call.
- The data of the page goes in a JSON block that the script reads. For one or two values, use `data-` attributes on its `<script>` tag:

  ```jinja
  <script type="application/json" id="rideData">{{ {'id': activity.id, 'coords': coords} | tojson }}</script>
  <script src="{{ url_for('static', filename='js/activity.js') }}" data-refresh></script>
  ```
  ```js
  var PAGE = JSON.parse(document.getElementById('rideData').textContent);
  if (document.currentScript.hasAttribute('data-refresh')) …
  ```
- Handlers are `data-click`, `data-change`, `data-input`, `data-submit`, `data-keydown` and `data-error`. Their value is the call that an `on…=` attribute would
  have: `data-click="importAgain({{ r.id }}, this)"`. Put a text value through `handler_text`: `data-click="getKudos('{{ activity.id | handler_text }}')"`.
  - Arguments can be numbers, `'strings'`, `true`, `false`, `null`, `this`,
    `event` and properties such as `this.value`.
  - Put `;` between calls. A call that returns `false` cancels the default action, as `return f()` did.
  - All other code (an assignment, an `if`) goes in a named function in the script of the page. A handler cannot find a function that you declare with
    `let` or `const`. Use `function`.
- **A map stays below the menus.** The parts of a Leaflet map have a `z-index` of up to 1000. `style.css` keeps them inside the map (`isolation: isolate` on `.leaflet-container`). If a panel floats on a map, put the two in an element with the class `map-stage`. Do not increase the `z-index` of a menu.
- **A name on a map is text.** Leaflet reads the text of a tooltip or popup as HTML. Give it a fixed text, an element, or `HWMap.label(name)` from `maps.js`.
  A name can come from a friend or from a file. The guard in `tests/test_security_headers.py` fails for all other values.
- The usual cases do not need a function:
  - `data-confirm="…"` on a form.
  - `data-autosubmit` on a field that submits its form when it changes.
  - `data-busy` (or `data-busy="Saving…"`) on a form. Its button goes off after the form is sent.
  - `setDisplay(id, value)` / `toggleHidden(id)` (`static/js/app.js`) to show or hide something.
