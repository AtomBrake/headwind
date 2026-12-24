"""UK & Ireland named storms (Met Office / Met Éireann / KNMI naming scheme), and which of a rider's rides fell on a storm day.

The storms are kept in the NamedStorm table: (name, first day of UK impact, last day of UK impact). A named storm is an official warning-level
event, so a ride on one of these days is worth a second look; but a storm is regional, so a ride on the day is only a *candidate* until the rider
confirms it.

NAMED_STORMS is the starting list, copied from the Met Office's season pages, 2015/16 to the time of the release: a new install has it, an older one
gets any it lacks at its next start (ensure_schema), and the tests read it. After that the list keeps itself current: every week (the loop in
app.py, or Check now on Settings → Status and logs) check() reads the Met Office's UK Storm Centre page, whose table has this season's storms, adds the new ones
and corrects any whose days changed. A check that can't fetch or read the page changes nothing.
"""
import logging
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

from services import jobs
from services import streams as _streams

log = logging.getLogger(__name__)

NAMED_STORMS = [
    ('Abigail', '2015-11-12', '2015-11-13'), ('Barney', '2015-11-17', '2015-11-18'), ('Clodagh', '2015-11-29', '2015-11-29'), ('Desmond', '2015-12-05', '2015-12-06'),
    ('Eva', '2015-12-24', '2015-12-24'), ('Frank', '2015-12-29', '2015-12-30'), ('Gertrude', '2016-01-29', '2016-01-29'), ('Henry', '2016-02-01', '2016-02-02'),
    ('Imogen', '2016-02-08', '2016-02-08'), ('Jake', '2016-03-02', '2016-03-02'), ('Katie', '2016-03-27', '2016-03-28'),
    ('Angus', '2016-11-20', '2016-11-20'), ('Barbara', '2016-12-23', '2016-12-24'), ('Conor', '2016-12-25', '2016-12-26'), ('Doris', '2017-02-23', '2017-02-23'), ('Ewan', '2017-02-26', '2017-02-26'),
    ('Aileen', '2017-09-12', '2017-09-13'), ('Ophelia', '2017-10-16', '2017-10-17'), ('Brian', '2017-10-21', '2017-10-21'), ('Caroline', '2017-12-07', '2017-12-07'),
    ('Dylan', '2017-12-30', '2017-12-31'), ('Eleanor', '2018-01-02', '2018-01-03'), ('Fionn', '2018-01-16', '2018-01-16'), ('David', '2018-01-18', '2018-01-18'),
    ('Georgina', '2018-01-24', '2018-01-24'), ('Hector', '2018-06-13', '2018-06-14'),
    ('Ali', '2018-09-19', '2018-09-19'), ('Bronagh', '2018-09-20', '2018-09-21'), ('Callum', '2018-10-12', '2018-10-13'), ('Deirdre', '2018-12-15', '2018-12-16'),
    ('Erik', '2019-02-08', '2019-02-09'), ('Freya', '2019-03-03', '2019-03-04'), ('Gareth', '2019-03-12', '2019-03-13'), ('Hannah', '2019-04-27', '2019-04-27'),
    ('Atiyah', '2019-12-08', '2019-12-09'), ('Brendan', '2020-01-13', '2020-01-14'), ('Ciara', '2020-02-08', '2020-02-09'), ('Dennis', '2020-02-15', '2020-02-16'),
    ('Jorge', '2020-02-28', '2020-03-01'), ('Ellen', '2020-08-19', '2020-08-20'), ('Francis', '2020-08-25', '2020-08-25'),
    ('Alex', '2020-10-02', '2020-10-04'), ('Barbara', '2020-10-21', '2020-10-21'), ('Aiden', '2020-10-31', '2020-10-31'), ('Bella', '2020-12-26', '2020-12-27'),
    ('Christoph', '2021-01-19', '2021-01-22'), ('Darcy', '2021-02-06', '2021-02-08'), ('Evert', '2021-07-30', '2021-07-30'),
    ('Arwen', '2021-11-26', '2021-11-27'), ('Barra', '2021-12-07', '2021-12-08'), ('Malik', '2022-01-29', '2022-01-29'), ('Corrie', '2022-01-30', '2022-01-31'),
    ('Dudley', '2022-02-16', '2022-02-17'), ('Eunice', '2022-02-18', '2022-02-18'), ('Franklin', '2022-02-20', '2022-02-21'),
    ('Otto', '2023-02-17', '2023-02-17'), ('Noa', '2023-04-12', '2023-04-12'), ('Antoni', '2023-08-05', '2023-08-05'), ('Betty', '2023-08-18', '2023-08-19'),
    ('Agnes', '2023-09-27', '2023-09-28'), ('Babet', '2023-10-18', '2023-10-21'), ('Ciarán', '2023-11-01', '2023-11-02'), ('Debi', '2023-11-13', '2023-11-13'),
    ('Elin', '2023-12-09', '2023-12-09'), ('Fergus', '2023-12-10', '2023-12-10'), ('Gerrit', '2023-12-27', '2023-12-28'), ('Henk', '2024-01-02', '2024-01-02'),
    ('Isha', '2024-01-21', '2024-01-22'), ('Jocelyn', '2024-01-23', '2024-01-24'), ('Kathleen', '2024-04-06', '2024-04-07'), ('Lilian', '2024-08-22', '2024-08-23'),
    ('Ashley', '2024-10-20', '2024-10-21'), ('Bert', '2024-11-22', '2024-11-25'), ('Conall', '2024-11-27', '2024-11-27'), ('Darragh', '2024-12-06', '2024-12-07'),
    ('Éowyn', '2025-01-24', '2025-01-24'), ('Floris', '2025-08-04', '2025-08-05'),
    ('Amy', '2025-10-03', '2025-10-04'), ('Benjamin', '2025-10-22', '2025-10-23'), ('Claudia', '2025-11-14', '2025-11-14'), ('Bram', '2025-12-08', '2025-12-10'),
    ('Goretti', '2026-01-08', '2026-01-09'), ('Chandra', '2026-01-26', '2026-01-27'), ('Dave', '2026-04-04', '2026-04-05'),
    ('Austen', '2026-10-23', '2026-10-23'), ('Boelo', '2026-10-24', '2026-10-25'),
]


def ensure_schema(db):
    """NamedStorm, with any storm of NAMED_STORMS it lacks (a new install's whole list; a later release's additions), and StormCheck, how the
    last check went. Every start (database._ensure_service_tables). Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS NamedStorm (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        name      TEXT NOT NULL,
        firstDay  TEXT NOT NULL,                -- YYYY-MM-DD: the first and last days of impact on the UK, Ireland or the Netherlands
        lastDay   TEXT NOT NULL,
        addedAt   TEXT,                         -- when a check added it; NULL for the starting list (NAMED_STORMS)
        changedAt TEXT                          -- when a check added it or corrected its days
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS StormCheck (
        id        INTEGER PRIMARY KEY CHECK (id = 1),
        checkedAt TEXT,                         -- the last check, whatever came of it
        result    TEXT,                         -- what it found, in a line
        error     TEXT                          -- why it failed, or what it couldn't read; NULL when it went well
    )''')
    have = {_key(n, a) for n, a in db.execute('SELECT name, firstDay FROM NamedStorm')}
    db.executemany('INSERT INTO NamedStorm (name, firstDay, lastDay) VALUES (?, ?, ?)',
                   [s for s in NAMED_STORMS if _key(s[0], s[1]) not in have])


def season(day):
    """'2026-27' for any day from 1 September 2026 to 31 August 2027: the Met Office names storms by season."""
    y, m = int(day[:4]), int(day[5:7])
    start = y if m >= 9 else y - 1
    return f'{start}-{(start + 1) % 100:02d}'


def _key(name, first_day):
    """A storm is its name in its season: names come round again (Barbara 2016 and 2020), and a corrected storm keeps its row."""
    return name.casefold(), season(first_day)


_cache = {'key': None, 'storms': None}


def named(db=None):
    """Every named storm, [(name, first day, last day)] in date order. Read once and kept until the table changes, as storm_rides looks up every
    ride; another process's check changes the count or changedAt, so each process sees it. Outside an app context, or before the table is made,
    the starting list."""
    if db is None:
        from flask import has_app_context
        if not has_app_context():
            return NAMED_STORMS
        from database import get_db
        db = get_db()
    try:
        key = (db.execute('PRAGMA database_list').fetchone()[2],) + tuple(db.execute('SELECT COUNT(*), MAX(id), MAX(changedAt) FROM NamedStorm').fetchone())
    except sqlite3.OperationalError:
        return NAMED_STORMS
    if key != _cache['key']:
        storms = [tuple(r) for r in db.execute('SELECT name, firstDay, lastDay FROM NamedStorm ORDER BY firstDay, id')]
        _cache.update(key=key, storms=storms)
    return _cache['storms']


def _on(day, storms):
    return [n for n, a, b in storms if a <= day <= b]


def storm_on(day, db=None):
    """Names of the named storms affecting the UK on 'YYYY-MM-DD' (usually zero or one)."""
    return _on(day, named(db))


def storm_rides(db, rider_id, sport=None):
    """Rides that fell on a named-storm day, newest first: [{id, name, date, storm, distance, avg_mph, wind_kph, gust_kph, condition, confirmed}].
    `confirmed` = the rider has already settled the condition by hand (so it is not re-suggested)."""
    from services import weather
    rows = db.execute("""SELECT id, name, startDateLocal, distance, averageSpeed, weatherWindKph, weatherGustKph, weatherCode, weatherSource
                         FROM Ride WHERE riderId=? AND startDateLocal IS NOT NULL ORDER BY startDateLocal DESC""", [rider_id]).fetchall()
    storms, out = named(db), []
    for r in rows:
        day = str(r['startDateLocal'])[:10]
        names = _on(day, storms)
        if not names:
            continue
        out.append({'id': r['id'], 'name': r['name'], 'date': day, 'storm': ' / '.join(names), 'distance': r['distance'] or 0,
                    'avg_mph': round((r['averageSpeed'] or 0) * 2.23694, 1), 'wind_kph': r['weatherWindKph'], 'gust_kph': r['weatherGustKph'],
                    'condition': weather.bucket(r['weatherCode']), 'confirmed': r['weatherSource'] == 'manual'})
    return out


MIN_GUST_KPH = 50      # a named storm only counts for a ride if gusts of this size (about 31 mph) were felt at the ride's own place and hour. On the ordinary windy days of one
                       # rider's history, 40-49 km/h gusts are common (about 16% of rides) and 50+ much rarer, so 50 separates "windy" from "storm" on a storm day
MAYBE_GUST_KPH = 40    # a named-storm day with gusts from here to MIN_GUST_KPH is only suggested, never claimed
VIOLENT_GUST_KPH = 75  # gusts this strong (severe gale) with no named storm are suggested too: before 2015 storms were not named by the Met Office


def claim(db, act_id):
    """Called when a ride's weather is saved: a ride on a named-storm day that had real gusts is a Storm ride, whatever the lookup called it (Rain, Snow, Cloudy...), because the
    most extreme weather decides the condition. Skips rides the rider has settled by hand. Returns True if it claimed the ride. Does not commit."""
    from services import weather
    r = db.execute('SELECT startDateLocal, weatherGustKph, weatherSource FROM Activity WHERE id=?', [str(act_id)]).fetchone()
    if not r or r['weatherSource'] in ('manual', 'storm') or not r['startDateLocal']:
        return False
    names = storm_on(str(r['startDateLocal'])[:10], db)
    if not names or (r['weatherGustKph'] or 0) < MIN_GUST_KPH:
        return False
    weather.set_condition(db, act_id, 'Storm', note='Storm ' + names[0], source='storm')
    return True


def claim_all(db, rider_id):
    """Apply the rule to every ride (history). Returns the number claimed. Commits."""
    n = 0
    for r in db.execute('SELECT id FROM Ride WHERE riderId=? AND weatherGustKph IS NOT NULL', [rider_id]).fetchall():
        if claim(db, r['id']):
            n += 1
    db.commit()
    return n


def reassess(db, rider_id):
    """Take back rides an earlier, looser rule claimed (gusts under MIN_GUST_KPH): back to the lookup's own condition. Needs the weather service for each (a few calls). Commits."""
    rows = db.execute(f"SELECT id, sportType, startLat, startLng, startDateLocal, {_streams.sql('Ride')}, weatherGustKph FROM Ride WHERE riderId=? AND weatherSource='storm' AND COALESCE(weatherGustKph,0) < ?",
                      [rider_id, MIN_GUST_KPH]).fetchall()
    _give_back(db, rows)
    db.commit()
    return len(rows)


def _give_back(db, rows):
    """Rides a storm claimed, back to the lookup: its own condition again, from the weather service (a call each). Does not commit."""
    from services import weather
    for r in rows:
        weather.set_condition(db, r['id'], None)
        lat, lng = weather.origin(r)
        w = weather.fetch_weather(lat, lng, r['startDateLocal'], r['streams'], r['sportType']) if lat is not None else None
        if w:
            weather.save_weather(db, r['id'], w, claim=False)


def violent_unnamed(db, rider_id):
    """Rides with severe-gale gusts on a day with no named storm (candidates only)."""
    storms, out = named(db), []
    for r in db.execute("""SELECT id, name, startDateLocal, distance, weatherWindKph, weatherGustKph, weatherCode, weatherSource FROM Ride
                           WHERE riderId=? AND weatherGustKph >= ? ORDER BY startDateLocal DESC""", [rider_id, VIOLENT_GUST_KPH]).fetchall():
        day = str(r['startDateLocal'])[:10]
        if _on(day, storms) or r['weatherSource'] in ('manual', 'storm'):
            continue
        out.append({'id': r['id'], 'name': r['name'], 'date': day, 'storm': 'violent wind, no named storm', 'distance': r['distance'] or 0, 'wind_kph': r['weatherWindKph'],
                    'gust_kph': r['weatherGustKph'], 'condition': None, 'confirmed': False})
    return out


# ── The weekly check against the Met Office ──────────────────────
# The UK Storm Centre page has this season's names in a table (name, date named, date of impact), filled in as each storm is named. The Met
# Office offers no feed or data file for it. A past season has a page of its own, linked from this one (uk-storm-season-2024-25, but
# uk-storm-season-202526), with the same table.
SOURCE = 'https://weather.metoffice.gov.uk/warnings-and-advice/uk-storm-centre'
USER_AGENT = 'Headwind (self-hosted activity app)'
EVERY = timedelta(days=7)
RETRY = timedelta(days=1)                       # after a failed check
WAKE = jobs.Wake('storm_check')                 # the Status and logs page's Check now (routes/tasks.run_now) wakes the loop in app.py


class CheckFailed(Exception):
    """The page couldn't be fetched, or holds no table of storms: the list stays as it is."""


class _Page(HTMLParser):
    """The tables of a page as rows of cell texts, and its links."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.links = [], []
        self._table = self._row = self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            self._table = []
        elif tag == 'tr' and self._table is not None:
            self._row = []
        elif tag in ('td', 'th') and self._row is not None:
            self._cell = []
        elif tag in ('br', 'p', 'div') and self._cell is not None:
            self._cell.append(' ')
        if tag == 'a' and dict(attrs).get('href'):
            self.links.append(dict(attrs)['href'])

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self._cell is not None:
            self._row.append(' '.join(''.join(self._cell).split()))
            self._cell = None
        elif tag == 'tr' and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == 'table' and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


_MONTHS = {m: i for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
                                       'november', 'december'), 1)}
_DAY = re.compile(r'^(\d{1,2})(?:st|nd|rd|th)?(?:\s+([a-z]+))?(?:\s+(\d{4}))?$', re.I)
_PREFIX = re.compile(r'^(?:ex-?\s*(?:hurricane|tropical\s+storm|tropical\s+depression)|storm|hurricane)\s+', re.I)


def _day(text, end=None):
    """'8 December 2025' as a date; '8' or '8 December' take what they lack from end, the range's last day."""
    m = _DAY.match(text.strip())
    if not m:
        return None
    month_name = (m[2] or '').lower()
    month = next((n for name, n in _MONTHS.items() if len(month_name) >= 3 and name.startswith(month_name)), None) if month_name else None
    if month_name and month is None:
        return None
    month = month or (end.month if end else None)
    year = int(m[3]) if m[3] else (end.year if end else None)
    if month is None or year is None:
        return None
    try:
        d = date(year, month, int(m[1]))
    except ValueError:
        return None
    if end and not m[3] and d > end:              # '30 December - 2 January 2027'
        d = d.replace(year=year - 1)
    return d


def parse_days(text):
    """The first and last day in a 'Date of impact' cell, as 'YYYY-MM-DD' strings: '23 October 2026', '24-25 October 2026',
    '28 February - 01 March 2020', '12- 13 November 2015'. None when it isn't a date or a range of up to a fortnight."""
    t = re.sub(r'\([^)]*\)', ' ', text).replace('–', '-').replace('—', '-')
    t = re.sub(r'\s+(?:to|and|&)\s+', ' - ', t, flags=re.I).strip()
    parts = [p.strip() for p in t.split('-')]
    if len(parts) == 1:
        parts = parts * 2
    if len(parts) != 2:
        return None
    last = _day(parts[1])
    first = _day(parts[0], last) if last else None
    if not first or first > last or (last - first).days > 14:
        return None
    return first.isoformat(), last.isoformat()


def _name(cell):
    """'Ex-Hurricane Ophelia' and 'Fionn (F-yunn)' as Ophelia and Fionn."""
    return _PREFIX.sub('', re.sub(r'\([^)]*\)', ' ', cell)).strip()


def read(page_html):
    """A Met Office storm page: ([(name, first day, last day)], [what couldn't be read], [links]). A name without a date of impact is one not
    used yet; what couldn't be read is said as 'the days of <name> ("<cell>")'. Raises CheckFailed when the page has no table of storms."""
    p = _Page()
    p.feed(page_html)
    p.close()
    for table in p.tables:
        head = [c.lower() for c in table[0]] if table else []
        name_col = next((i for i, c in enumerate(head) if 'name' in c and 'date' not in c), None)
        days_col = next((i for i, c in enumerate(head) if 'impact' in c), None)
        if name_col is None or days_col is None:
            continue
        storms, problems = [], []
        for row in table[1:]:
            if len(row) <= max(name_col, days_col):
                continue
            name, when = _name(row[name_col]), row[days_col].strip()
            if not name or not when:
                continue
            days = parse_days(when)
            if days:
                storms.append((name, *days))
            else:
                problems.append(f'the days of {name} ("{when}")')
        return storms, problems, p.links
    raise CheckFailed('the page of the Met Office has no table of storm names')


def _fetch(url):
    import requests
    try:
        r = requests.get(url, timeout=20, headers={'User-Agent': USER_AGENT})
    except requests.RequestException as e:
        raise CheckFailed(f'Headwind could not connect to the Met Office ({e.__class__.__name__})') from e
    if r.status_code != 200:
        raise CheckFailed(f'the Met Office returned the status {r.status_code} for {url}')
    r.encoding = r.encoding if r.encoding and r.encoding.lower() != 'iso-8859-1' else 'utf-8'
    return r.text


def _archive(links, ended):
    """The link to a past season's page ('2025-26'), from the storm centre's list of them, or None."""
    want = ended.replace('-', '')
    for href in links:
        m = re.search(r'uk-storm-season-(\d{4})-?(\d{2})\b', href)
        if m and m[1] + m[2] == want:
            return href if href.startswith('http') else 'https://weather.metoffice.gov.uk' + href
    return None


def check(db, rider_id, fetch=None, today=None):
    """Read the Met Office's list and bring NamedStorm up to date: new storms added, a storm whose days changed corrected. In September it reads
    the season that has just ended once more, from its own page, as its last storms may have been filled in after the storm centre moved on.
    Then rider_id's rides on a new storm's days are claimed (claim, which skips those with a condition the rider picked), and theirs a corrected
    storm no longer covers go back to the lookup. Only theirs: a friend's rides are their Headwind's to change, a leftover's stay as they are,
    and each ride given back is a call to the weather service. rider_id None (no owner yet) updates the list alone. Returns {'added': [(name, first, last)], 'corrected': [(name, (old first, old last), (first, last))],
    'claimed': n, 'released': n, 'problems': [...]}. Raises CheckFailed, with nothing changed, when the page can't be fetched or read."""
    fetch = fetch or _fetch
    today = today or date.today()
    found, problems, links = read(fetch(SOURCE))
    if today.month == 9:
        ended = season((today - timedelta(days=40)).isoformat())
        url = _archive(links, ended)
        if url:
            try:
                more, more_problems, _ = read(fetch(url))
                found, problems = more + found, more_problems + problems
            except CheckFailed as e:
                problems.append(f"the {ended} season's own page ({e})")

    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    have = {_key(r['name'], r['firstDay']): r for r in db.execute('SELECT id, name, firstDay, lastDay FROM NamedStorm')}
    added, corrected, done = [], [], set()
    for name, first, last in found:
        key = _key(name, first)
        if key in done:
            continue
        done.add(key)
        r = have.get(key)
        if r is None:
            db.execute('INSERT INTO NamedStorm (name, firstDay, lastDay, addedAt, changedAt) VALUES (?, ?, ?, ?, ?)', [name, first, last, now, now])
            added.append((name, first, last))
        elif (r['firstDay'], r['lastDay']) != (first, last):
            db.execute('UPDATE NamedStorm SET firstDay=?, lastDay=?, changedAt=? WHERE id=?', [first, last, now, r['id']])
            corrected.append((r['name'], (r['firstDay'], r['lastDay']), (first, last)))
    db.commit()
    _cache['key'] = None                          # two checks in one second leave the key as it was: this process reads the table again

    released = claimed = 0
    if corrected and rider_id is not None:        # rides claimed for a day the storm no longer covers
        storms = named(db)
        gone = [r for r in db.execute(f"SELECT id, sportType, startLat, startLng, startDateLocal, {_streams.sql('Ride')} FROM Ride WHERE riderId=? AND weatherSource='storm'",
                                      [rider_id])
                if not _on(str(r['startDateLocal'])[:10], storms)]
        _give_back(db, gone)
        db.commit()
        released = len(gone)
    for _name_, first, last in added + [(c[0], *c[2]) for c in corrected]:
        for r in db.execute("SELECT id FROM Ride WHERE riderId=? AND weatherGustKph IS NOT NULL AND substr(startDateLocal, 1, 10) BETWEEN ? AND ?",
                            [rider_id, first, last]).fetchall():
            claimed += claim(db, r['id'])
    db.commit()
    return {'added': added, 'corrected': corrected, 'claimed': claimed, 'released': released, 'problems': problems}


def _days_text(first, last):
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    if a == b:
        return f'{b.day} {b:%b %Y}'
    if (a.year, a.month) == (b.year, b.month):
        return f'{a.day}–{b.day} {b:%b %Y}'
    return f'{a.day} {a:%b} – {b.day} {b:%b %Y}' if a.year == b.year else f'{a.day} {a:%b %Y} – {b.day} {b:%b %Y}'


def _storms_text(storms):
    names = [f'Storm {n} ({_days_text(a, b)})' for n, a, b in storms]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def describe(res, db):
    """What a check did, in a line, for Settings → Status and logs."""
    parts = []
    if res['added']:
        parts.append('Added ' + _storms_text(res['added']))
    if res['corrected']:
        parts.append('corrected the days of ' + _storms_text([(n, *new) for n, _old, new in res['corrected']]))
    if res['claimed']:
        parts.append(f"{res['claimed']} activit{'y' if res['claimed'] == 1 else 'ies'} on {'its' if len(res['added'] + res['corrected']) == 1 else 'their'} days "
                     'now counted as Storm')
    if res['released']:
        parts.append(f"{res['released']} not on a storm day now, and Headwind gets their weather again")
    if not parts:
        storms = named(db)
        latest = f', the latest {_storms_text([storms[-1]])}' if storms else ''
        return f'No new storms: {len(storms)} known{latest}.'
    line = '; '.join(parts) + '.'
    return line[0].upper() + line[1:]


def state(db):
    """The last check, for Settings → Status and logs: {checkedAt, result, error, count, latest}."""
    r = db.execute('SELECT checkedAt, result, error FROM StormCheck WHERE id=1').fetchone()
    storms = named(db)
    return {'checkedAt': r['checkedAt'] if r else None, 'result': r['result'] if r else None, 'error': r['error'] if r else None,
            'count': len(storms), 'latest': _storms_text([storms[-1]]) if storms else None}


def due(db, now=None):
    """Whether a week has passed since the last check (a day, after one that failed outright: one that only couldn't read a row waits the week,
    as asking again tomorrow would read the same row)."""
    r = db.execute('SELECT checkedAt, result, error FROM StormCheck WHERE id=1').fetchone()
    if not r or not r['checkedAt']:
        return True
    now = now or datetime.now(timezone.utc)
    return datetime.fromisoformat(r['checkedAt']) + (RETRY if r['error'] and not r['result'] else EVERY) <= now


def run_check(db, rider_id, fetch=None, today=None):
    """check(), logged on Settings → Status and logs and kept in StormCheck. Never raises: a check that fails keeps the list and says why. Returns check's
    answer, or None when it failed."""
    from services import tasks
    task_id = tasks.start(db, 'storm_check', 'Named storms from the Met Office')
    res = error = None
    try:
        res = check(db, rider_id, fetch, today)
    except CheckFailed as e:
        db.rollback()
        error = f'{str(e)[:1].upper()}{str(e)[1:]}. The list of storms did not change.'
    except Exception as e:
        db.rollback()
        log.warning('Named-storm check failed', exc_info=True)
        error = f'The check failed ({e.__class__.__name__}: {str(e)[:200]}).'
    result = describe(res, db) if res else None
    if res and res['problems']:                   # the rest of the page was read: the result says what came of it, the error what didn't
        error = f"{result} Headwind could not read {'; '.join(res['problems'])}."
    db.execute('INSERT OR REPLACE INTO StormCheck (id, checkedAt, result, error) VALUES (1, ?, ?, ?)',
               [datetime.now(timezone.utc).isoformat(timespec='seconds'), result, error])
    db.commit()
    tasks.finish(db, task_id, result, error)
    return res
