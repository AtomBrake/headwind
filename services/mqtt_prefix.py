"""This Headwind's MQTT prefix: the start of its topics, of its Home Assistant unique ids and device, and of its entity ids
(`sensor.<prefix>_<uid>`). Two Headwinds on one broker need different ones, or each overwrites the other's sensors.

Where it comes from, first found wins:
  HEADWIND_MQTT_PREFIX     set by hand in the environment, as before
  Settings.mqttPrefix      chosen when MQTT is first saved (choose), or changed on purpose under Settings → Home Assistant; an install that had a
                           broker before database step 29 keeps 'bike_tracker', the one it has always published under
  'bike_tracker'           nothing chosen yet (no broker), so nothing is published under it

A new choice is `headwind_<owner's first name>`, made safe for an entity id (from_name), and it stays: renaming the athlete would rename every entity.

The broker tells who is using a prefix. Each Headwind publishes its instance id (services/credentials.instance_id), retained, on
`<prefix>/instance` (the publisher does, once an hour: services/mqtt._claim). survey() reads that and the retained discovery configs under the
prefix: another instance id there, or discovery configs with no instance id (a Headwind from before this), means another Headwind has it.

Read lazily, in each process: current() keeps what it read in flask.g, so for one request or one job at most, and forget() drops it when a page
changes it."""
import json
import logging
import os
import re
import secrets
import threading
import time
import unicodedata
from collections import namedtuple

log = logging.getLogger(__name__)

LEGACY = 'bike_tracker'                 # the prefix before it could be chosen, kept by every install that had a broker then
ENV = 'HEADWIND_MQTT_PREFIX'
MAX_LEN = 40                            # entity ids are sensor.<prefix>_<uid>, and the longest uid is about 30
_VALID = re.compile(r'[a-z0-9_]{1,%d}' % MAX_LEN)
SURVEY_SECONDS = 1.5                    # the longest a survey listens for retained messages
_QUIET = 0.4                            # ... it stops sooner once nothing more has come for this long
_DISCOVERY = ('homeassistant/sensor/+/config', 'homeassistant/device_tracker/+/config')    # the kinds Headwind publishes (services/live.py)

# Letters NFKD doesn't take apart into a plain letter and an accent.
_FOLD = {'ß': 'ss', 'æ': 'ae', 'œ': 'oe', 'ø': 'o', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i', 'ħ': 'h', 'ŀ': 'l'}


def env():
    """HEADWIND_MQTT_PREFIX, or None."""
    return (os.environ.get(ENV) or '').strip() or None


def stored(db):
    """Settings.mqttPrefix, or None (none chosen, or a database from before step 29)."""
    try:
        row = db.execute('SELECT mqttPrefix FROM Settings WHERE id=1').fetchone()
    except Exception:
        return None
    return ((row[0] if row else None) or '').strip() or None


def current():
    """The prefix in force: the environment's, else the stored one, else 'bike_tracker'."""
    e = env()
    if e:
        return e
    from flask import g, has_app_context
    if not has_app_context():
        return LEGACY
    if '_mqtt_prefix' not in g:
        from database import get_db
        g._mqtt_prefix = stored(get_db())
    return g._mqtt_prefix or LEGACY


def forget():
    """Drop what current() kept, after the stored prefix changes."""
    from flask import g, has_app_context
    if has_app_context():
        g.pop('_mqtt_prefix', None)


def water_topic(prefix=None):
    """Where Home Assistant's water button sends to (services/mqtt_commands): 'headwind/cmd/water' under 'bike_tracker', as it always was, and
    '<prefix>/cmd/water' under any other, so a button only ever reaches its own Headwind."""
    p = prefix or current()
    return 'headwind/cmd/water' if p == LEGACY and not env() else f'{p}/cmd/water'


def valid(p):
    return bool(p) and bool(_VALID.fullmatch(p))


def slug(text):
    """text in lowercase a-z, 0-9 and _, accents folded ('Zoë' → 'zoe'), runs of anything else as one _. '' when nothing is left."""
    text = ''.join(_FOLD.get(c, c) for c in (text or '').lower())
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    return re.sub(r'[^a-z0-9]+', '_', text.encode('ascii', 'ignore').decode()).strip('_')


def from_name(name):
    """headwind_<first name>, e.g. 'Sam Trial' → 'headwind_sam', or None when the first name has nothing usable in it (another script)."""
    first = (name or '').strip().split()
    s = slug(first[0]) if first else ''
    return f'headwind_{s}'[:MAX_LEN].rstrip('_') if s else None


def random_prefix():
    return 'headwind_' + secrets.token_hex(3)


def with_suffix(p):
    """p with a short random ending, for when another Headwind has p."""
    return f'{p[:MAX_LEN - 5]}_{secrets.token_hex(2)}'


def instance_topic(p):
    return f'{p}/instance'


Survey = namedtuple('Survey', 'instance configs')
Survey.__doc__ = ('What the broker holds under a prefix: instance, the instance id retained on <prefix>/instance (None when there is none); '
                  'configs, {config topic: [the state and attributes topics it names]} for each retained discovery config of its device.')


def _ours(prefix, payload):
    """The topics a retained discovery config names when it belongs to the device of this prefix (services/mqtt._device), else None. The device
    tells, not the topic: 'headwind' and 'headwind_sam' both start the topic homeassistant/sensor/headwind_sam_….'"""
    try:
        cfg = json.loads(payload)
        if (cfg.get('device') or {}).get('identifiers') != [prefix]:
            return None
        return [t for t in (cfg.get('state_topic'), cfg.get('json_attributes_topic')) if isinstance(t, str) and t]
    except (ValueError, AttributeError, TypeError):
        return None


def client_id(role):
    """An MQTT client id of this Headwind's own: headwind-<instance id>-<role>. A broker drops a connection when another comes with the same id,
    so each kind of connection has its own role, and so has each Headwind."""
    from services.credentials import instance_id
    return f'headwind-{instance_id()}-{role}'


def _client(role):
    """A client that gives up on a broker that doesn't answer in 5 s. Its own timeout, not socket.setdefaulttimeout: that's the whole process's,
    and two calls at once could put it back out of order and leave every other socket in the process with 5 s."""
    import paho.mqtt.client as mqtt
    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id(role))
    except AttributeError:                      # paho < 2
        c = mqtt.Client(client_id=client_id(role))
    c.connect_timeout = 5
    return c


def survey(conn, prefix, seconds=None, configs=True, role=None):
    """Read what the broker holds under prefix (a Survey). conn is services/mqtt.connection's (host, port, auth, tls). configs=False reads only the
    instance id, for the publisher's claim. Raises ConnectionError, with a reason a person can read, when the broker can't be reached or turns
    the login down."""
    host, port, auth, tls = conn
    seconds = SURVEY_SECONDS if seconds is None else seconds
    c = _client(role or f'check-{os.getpid()}-{threading.get_ident() % 10000}')
    if auth:
        c.username_pw_set(auth['username'], auth['password'])
    if tls:
        c.tls_set(**dict(tls))
    state = {'rc': None, 'subscribed': False, 'last': 0.0}
    instance, found = [None], {}
    topics = [(instance_topic(prefix), 1)] + ([(t, 1) for t in _DISCOVERY] if configs else [])

    def on_connect(client, ud, flags, rc, *a):
        state['rc'] = getattr(rc, 'value', rc)
        if state['rc'] == 0:
            client.subscribe(topics)

    def on_subscribe(client, ud, mid, *a):
        state['subscribed'], state['last'] = True, time.monotonic()

    def on_message(client, ud, msg):
        state['last'] = time.monotonic()
        if not msg.retain:
            return
        if msg.topic == instance_topic(prefix):
            instance[0] = msg.payload.decode('utf-8', 'replace').strip() or None
        else:
            named = _ours(prefix, msg.payload)
            if named is not None:
                found[msg.topic] = named

    c.on_connect, c.on_subscribe, c.on_message = on_connect, on_subscribe, on_message
    try:
        c.connect(host, port, keepalive=10)
    except OSError as e:
        raise ConnectionError(f'Headwind could not connect to the broker: {e}') from e
    c.loop_start()
    try:
        end = time.monotonic() + 5
        while state['rc'] is None and time.monotonic() < end:
            time.sleep(0.02)
        if state['rc'] is None:
            raise ConnectionError('The broker did not reply')
        if state['rc'] != 0:
            raise ConnectionError('The broker did not accept the login. Make sure that the username and password are correct')
        end = time.monotonic() + 5
        while not state['subscribed'] and time.monotonic() < end:
            time.sleep(0.02)
        start = time.monotonic()
        while time.monotonic() - start < seconds:
            if not configs and instance[0]:
                break
            if time.monotonic() - start > _QUIET and time.monotonic() - state['last'] > _QUIET:
                break                       # retained messages come straight after the subscription: nothing more is coming
            time.sleep(0.02)
    finally:
        c.disconnect()
        c.loop_stop()
    return Survey(instance[0], found)


def taken(s, me=None):
    """Whether a Survey shows another Headwind using its prefix: another instance id, or discovery configs with no instance id at all."""
    from services.credentials import instance_id
    me = me or instance_id()
    if s.instance:
        return s.instance != me
    return bool(s.configs)


def claim_msg(p):
    from services.credentials import instance_id
    return {'topic': instance_topic(p), 'payload': instance_id(), 'retain': True, 'qos': 1}


def removals(s, p):
    """The messages that take a prefix's entities out of Home Assistant, from its Survey: an empty retained config removes an entity, and empty
    retained state and attributes leave nothing of it on the broker. The instance id goes too, so the prefix is free for another."""
    msgs = []
    for topic, named in sorted(s.configs.items()):
        msgs += [{'topic': t, 'payload': '', 'retain': True, 'qos': 1} for t in [topic] + named]
    return msgs + [{'topic': instance_topic(p), 'payload': '', 'retain': True, 'qos': 1}]


# ── Choosing one ────────────────────────────────────────────────────────────

Choice = namedtuple('Choice', 'prefix note warning')
Choice.__doc__ = 'What choose() and check_saved() found: the prefix, a note to show (or None), and whether it is a warning.'


def owner_name(db):
    """The owner's name: the prefix is the Headwind's own, so it's named after whoever the Headwind belongs to (services/whose.py)."""
    from services import page_facts, whose
    facts = page_facts.get()
    if facts:
        return facts['ownerName']
    rid = whose.owner_rider_id()
    row = db.execute('SELECT name FROM Rider WHERE id=?', [rid]).fetchone() if rid is not None else None
    return row[0] if row else None


def planned(db):
    """The prefix choose() would start from, for the page to show before it's chosen."""
    return from_name(owner_name(db)) or 'headwind_…'


def choose(db, conn):
    """A new prefix for this Headwind, when MQTT is first saved: headwind_<owner's first name> (or headwind_<random> when the name has nothing
    usable), with a short random ending when the broker shows another Headwind using it. Not stored: the caller does."""
    p = from_name(owner_name(db)) or random_prefix()
    try:
        s = survey(conn, p)
    except ConnectionError as e:
        return Choice(p, f'The names of the Home Assistant entities will start with {p}_. Headwind could not look for a different Headwind with '
                         f'this prefix on the broker ({e}). When the broker is available, do the check in Settings → Home Assistant.', True)
    if taken(s):
        mine = with_suffix(p)
        return Choice(mine, f'A different Headwind on this broker uses {p}, thus this one uses {mine}. The names of its Home Assistant entities '
                            f'start with sensor.{mine}_.', False)
    return Choice(p, f'The names of the Home Assistant entities start with sensor.{p}_', False)


def advice(p):
    return (f'A different Headwind on this broker also uses the prefix {p}, thus each one overwrites the Home Assistant sensors of the other. '
            'Give one of them a different prefix in Settings → Home Assistant.')


def check(conn, p):
    """A warning when the broker shows another Headwind using p, for a prefix in use here (it isn't changed). None when it's free or this one's,
    or when the broker can't be read (the caller says that)."""
    s = survey(conn, p)
    from services.credentials import instance_id
    if s.instance and s.instance != instance_id():
        return advice(p)
    return None                                 # discovery configs with no instance id: this Headwind's own, from before it claimed the prefix
