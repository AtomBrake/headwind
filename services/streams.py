"""Each activity's streams (time, latlng, distance, altitude, heart rate, power, ... in Strava's JSON shape) in ActivityStream, one row per
activity, zlib'd. They were three quarters of the database as JSON in Activity.streams, and every SELECT * on Activity carried a megabyte a row.
Moved by database step 2.

Reading: sql() is an expression that gives the streams as JSON text, for a SELECT list (`SELECT id, {streams.sql('a')} FROM Activity a`), so a
row's 'streams' is the same text it always was; load() gives one activity's parsed. streams_json(), the SQL function it uses, is registered on
every connection get_db() makes (register() for any other). has_sql() is the test for an activity with streams.

Writing: save(), which stores nothing for empty streams. An activity's row is written first, then its streams. Triggers (ensure_schema) take the
streams with an activity deleted or given a new id, drop its track summary (services/tracks.py) when its streams change, and move its updatedAt
on when they change, so a friend's feed sends it again (as database._views_and_triggers does for its other columns)."""
import json
import re
import zlib

FORMAT = 1                      # zlib'd JSON text, UTF-8
EMPTY = (None, '', 'null', '{}', b'')


def ensure_schema(db):
    """Does not commit."""
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityStream (
        activityId TEXT PRIMARY KEY,
        format     INTEGER NOT NULL DEFAULT 1,
        data       BLOB NOT NULL
    )''')
    db.execute('CREATE TRIGGER IF NOT EXISTS ActivityStream_gone AFTER DELETE ON Activity '
               'BEGIN DELETE FROM ActivityStream WHERE activityId = OLD.id; END')
    db.execute('CREATE TRIGGER IF NOT EXISTS ActivityStream_renamed AFTER UPDATE OF id ON Activity WHEN NEW.id IS NOT OLD.id '
               'BEGIN UPDATE ActivityStream SET activityId = NEW.id WHERE activityId = OLD.id; END')
    # Changed or removed streams move the activity's updatedAt on. Not the first ones it gets: they come with the activity's row (a new
    # activity, one put back from Recently deleted, a friend's), whose own write says when it changed.
    touch = "UPDATE Activity SET updatedAt = strftime('%Y-%m-%d %H:%M:%f', 'now') WHERE id = {}.activityId"
    db.execute(f'CREATE TRIGGER IF NOT EXISTS ActivityStream_touch_update AFTER UPDATE OF data ON ActivityStream WHEN NEW.data IS NOT OLD.data '
               f'BEGIN {touch.format("NEW")}; END')
    db.execute(f'CREATE TRIGGER IF NOT EXISTS ActivityStream_touch_delete AFTER DELETE ON ActivityStream BEGIN {touch.format("OLD")}; END')


def pack(streams):
    """Streams (a dict, or its JSON text) as stored, or None when there are none."""
    if isinstance(streams, (dict, list)):
        streams = json.dumps(streams) if streams else None
    if isinstance(streams, bytes):
        streams = streams.decode()
    if streams in EMPTY:
        return None
    return zlib.compress(streams.encode(), 6)


def unpack(data):
    """The stored bytes as JSON text, or None."""
    if data is None:
        return None
    return zlib.decompress(data).decode()


_FIRST_TIME = re.compile(r'\{"time": ?\{"data": ?\[(-?\d+)[,\]]')


def first_time(data):
    """The first value of the time stream in the stored bytes, unpacking only their start: for a pass that needs a few activities out of all of
    them. None when they don't start with a time stream (its place isn't fixed), which says nothing about them."""
    m = _FIRST_TIME.match(zlib.decompressobj().decompress(data, 60).decode(errors='replace')) if data else None
    return int(m.group(1)) if m else None


MAX_SAMPLES = 1_000_000         # of one stream: 11 days at one a second
MAX_STREAMS = 40
MAX_VALUE = 1e7                 # metres, seconds, watts, ...: 10,000 km, or 115 days
_KEY = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,39}')


def _sample(v):
    return v is None or isinstance(v, (int, float)) and -MAX_VALUE <= v <= MAX_VALUE        # False for NaN and the infinities too


def _point(p):
    return p is None or (isinstance(p, list) and len(p) == 2 and (
        p[0] is None and p[1] is None or all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in p) and abs(p[0]) <= 90 and abs(p[1]) <= 180))


def clean(text):
    """The streams of another Headwind (JSON text) with only what has the shape of ours, {name: {'data': [numbers or null]}} and real positions for
    latlng, as JSON text; None when nothing is left. The pages and the background jobs read streams without looking: a stream that isn't one would
    stop each of them that reads all activities, so one that has a wrong value is left out whole."""
    try:
        sent = json.loads(text) if isinstance(text, str) else None
    except (ValueError, RecursionError):
        return None
    if not isinstance(sent, dict):
        return None
    out = {}
    for key, s in sent.items():
        data = s.get('data') if isinstance(s, dict) else None
        if not isinstance(data, list) or not data or len(data) > MAX_SAMPLES or not _KEY.fullmatch(key) or len(out) >= MAX_STREAMS:
            continue
        if all(map(_point if key == 'latlng' else _sample, data)):
            out[key] = {'data': data}
    return json.dumps(out) if out else None


def register(conn):
    """streams_json(data) on this connection, what sql() needs, and streams_pack(text), its opposite."""
    conn.create_function('streams_json', 1, unpack, deterministic=True)
    conn.create_function('streams_pack', 1, pack, deterministic=True)


def sql(alias='Activity', name='streams'):
    """An expression for a SELECT list: the activity's streams as JSON text (NULL for none), named `name`. alias is the table or view the
    activity's id comes from (Activity, Ride, a)."""
    return f'(SELECT streams_json(s.data) FROM ActivityStream s WHERE s.activityId = {alias}.id) AS {name}'


def has_sql(alias='Activity', key=None):
    """True for an activity with streams (save() stores none for empty ones), or, with key, with that stream ('latlng': a GPS track)."""
    also = f""" AND instr(streams_json(s.data), '"{key}"') > 0""" if key else ''
    return f'EXISTS (SELECT 1 FROM ActivityStream s WHERE s.activityId = {alias}.id{also})'


def load_json(db, activity_id):
    row = db.execute('SELECT data FROM ActivityStream WHERE activityId=?', [activity_id]).fetchone()
    return unpack(row[0]) if row else None


def load(db, activity_id):
    """One activity's streams, parsed: {} when it has none."""
    text = load_json(db, activity_id)
    return json.loads(text) if text else {}


def _numbers(text, key):
    """One stream of plain numbers out of the streams' JSON text, as {'data': [...]}; None when there's none. ValueError when it isn't
    written the way json.dumps writes ours, or the key is in there more than once: then the whole text has to be parsed."""
    start = f'"{key}": {{"data": ['
    at = text.find(start)
    if text.count(f'"{key}"') != (at >= 0):
        raise ValueError(key)
    if at < 0:
        return None
    end = text.find(']', at)
    data = json.loads(text[at + len(start) - 1:end + 1])        # a list in the list ends early, and doesn't parse
    if text[end + 1:end + 2] not in ('}', ','):
        raise ValueError(key)
    return {'data': data}


def parse_some(text, keys):
    """(the streams with these keys, whether that's all that was read): a stream of plain numbers is found in the text and parsed alone, which
    leaves out the slow part, a long track's points. Anything unusual about the text and all of it is parsed."""
    try:
        got = {k: _numbers(text, k) for k in keys}
        return {k: v for k, v in got.items() if v is not None}, True
    except ValueError:
        return json.loads(text), False


def save(db, activity_id, streams):
    """Store an activity's streams (a dict or its JSON text), replacing any it had; empty ones delete them. Does not commit."""
    data = pack(streams)
    if data is None:
        db.execute('DELETE FROM ActivityStream WHERE activityId=?', [activity_id])
    else:
        db.execute('INSERT INTO ActivityStream (activityId, format, data) VALUES (?, ?, ?) '
                   'ON CONFLICT(activityId) DO UPDATE SET format=excluded.format, data=excluded.data WHERE data IS NOT excluded.data',
                   [activity_id, FORMAT, data])


def split(row):
    """(a copy of an activity's row as a dict without its streams, the streams): for writing a whole row kept elsewhere (a parked copy, a
    friend's) back into Activity."""
    row = dict(row)
    return row, row.pop('streams', None)


# A whole activity kept as JSON beside the table's own `streams` column: a copy set aside or in the bin (ActivityDuplicate.rowJson), an import's
# figures waiting on To review (ImportChange.act). The streams are almost all of it, so they're stored as here, compressed, and the JSON
# stays small enough for SQLite's JSON functions to read a name or a date out of it cheaply. Moved out by database step 5.
def apart(row):
    """(the row as JSON text without its streams, the streams as stored, or None)."""
    row, s = split(row)
    return json.dumps(row), pack(s)


def together(text, data):
    """apart()'s opposite: the row as a dict with its streams (JSON text) back in it when the column has any. One kept before step 5 still has
    its own in the JSON. Raises ValueError for text that isn't JSON."""
    row = json.loads(text or '{}')
    if data is not None:
        row['streams'] = unpack(data)
    return row
