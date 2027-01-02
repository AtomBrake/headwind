"""The long-term statistics that goals and challenges leave in Home Assistant.

Each goal and each challenge has sensors of its own (services/mqtt._progress_sensors). When it goes, so do they, but Home Assistant keeps the
long-term statistics it recorded for them, and lists each under Developer tools > Statistics as one with no entity ('no_state'). A
challenge's sensors are now published so that it records none (mqtt.NO_STATISTICS): this is for goals, and for challenges from before that.
MQTT can't delete statistics and neither can Home Assistant's REST API: only its websocket API can, with an administrator's token. The
address and token are the ones that health readings come in with (services/homeassistant).

leftovers() finds them, for Settings > Home Assistant to list, and clear() deletes the ones picked. clear_gone() does it without being asked,
from the heartbeat, when Settings.haClearStats is on. Deleted statistics can't be brought back, so:
  - only what Home Assistant itself says has no entity is ever deleted, asked again just before;
  - clear_gone() takes only entities whose id was read from Home Assistant as they were taken down (GoalNews 'ha_gone', services/goal_news),
    never one that a name only suggests, nor one taken down because Goals or Challenges was turned off, which has the same id when it's back.

An entity id doesn't always follow from the uid: under the prefix 'bike_tracker' Home Assistant makes it from the device's and the sensor's
names, and the athlete can change it. Hence reading the ids, and for what went before that was done, the patterns in _ours()."""
import json
import logging
import os
import re
import ssl
from datetime import datetime, timedelta, timezone

from services.homeassistant import HAError

log = logging.getLogger(__name__)

TIMEOUT = 15                            # seconds, for the connection and each answer
CLEAR_TIMEOUT = 330                     # Home Assistant itself gives up on a deletion after 5 minutes
SETTLE = timedelta(minutes=1)           # Home Assistant needs a moment to drop an entity's state after the removal
KEEP = timedelta(days=7)                # how long clear_gone() keeps looking for the statistics of an entity that went

_GOAL = r'goal_\d+'
_CHALLENGE = r'challenge_\d+_(?:place|total)'       # not _leader: it's text, and has no statistics


def _call(cfg, command, timeout=TIMEOUT):
    """The result of one command to Home Assistant's websocket API. Raises HAError."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect
    url = re.sub(r'^http', 'ws', cfg['url'].rstrip('/'), count=1) + '/api/websocket'
    ctx = None
    if url.startswith('wss:'):
        import certifi
        ctx = ssl.create_default_context(cafile=os.environ.get('REQUESTS_CA_BUNDLE') or certifi.where())      # those that requests trusts
    connected = False
    try:
        with connect(url, ssl=ctx, open_timeout=TIMEOUT, close_timeout=2, max_size=64 * 2**20) as ws:
            connected = True
            ws.recv(timeout=TIMEOUT)                                    # auth_required
            ws.send(json.dumps({'type': 'auth', 'access_token': cfg['token']}))
            if json.loads(ws.recv(timeout=TIMEOUT)).get('type') != 'auth_ok':
                raise HAError('Home Assistant did not accept the token. Make a new long-lived access token.')
            ws.send(json.dumps({'id': 1, **command}))
            m = json.loads(ws.recv(timeout=timeout))
    except (OSError, WebSocketException, ValueError) as e:              # TimeoutError is an OSError
        if connected:
            raise HAError(f'Home Assistant did not reply ({e.__class__.__name__})') from e
        raise HAError(f"Headwind could not connect to Home Assistant at {cfg['url']} ({e.__class__.__name__})") from e
    if m.get('success'):
        return m.get('result')
    error = m.get('error') or {}
    if error.get('code') == 'unauthorized':
        raise HAError('Home Assistant lets only an administrator delete statistics. Make the token with an administrator account.')
    raise HAError(f"Home Assistant returned an error: {error.get('message') or error.get('code') or 'unknown'}")


def _cfg():
    from services import homeassistant
    return homeassistant._cfg()


def automatic(db):
    r = db.execute('SELECT haClearStats FROM Settings WHERE id=1').fetchone()
    return bool(r and r[0])


def set_automatic(db, on):
    db.execute('INSERT INTO Settings (id, haClearStats) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET haClearStats=excluded.haClearStats', [int(on)])


# ── As an entity goes ───────────────────────────────────────────────────────

def _feature(uid):
    return 'goals' if uid.startswith('goal_') else 'challenges'


def entity_ids(rid, uids):
    """{uid: entity id} in Home Assistant for the goal and challenge entities about to be taken down because their goal or challenge has gone.
    {} without a connection to Home Assistant, or when it doesn't answer: never raises, as the removal goes ahead whatever this finds."""
    try:
        from services import features
        off = features.off(rid) if rid is not None else set()
        uids = {u for u in uids if _feature(u) not in off and re.fullmatch(f'{_GOAL}|{_CHALLENGE}', u)}
        cfg = _cfg() if uids else None
        if not cfg:
            return {}
        from services import mqtt_prefix
        p = mqtt_prefix.current()
        registry = {e.get('unique_id'): e.get('entity_id') for e in _call(cfg, {'type': 'config/entity_registry/list'}) or []
                    if e.get('platform') == 'mqtt'}
        return {u: registry[f'{p}_{u}'] for u in uids if registry.get(f'{p}_{u}')}
    except HAError as e:
        log.info('The entity ids of goals and challenges that have gone could not be read: %s', e)
    except Exception:
        log.warning('Reading the entity ids of goals and challenges that have gone failed', exc_info=True)
    return {}


def note_gone(db, ids, back=()):
    """Remember ids (entity_ids) for clear_gone(), and forget those of the uids in back, published again."""
    from services import goal_news
    if back:
        goal_news.forget(db, 'ha_gone', [e for e, v in goal_news.notes(db, 'ha_gone').items() if (v or {}).get('uid') in back])
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    for uid, entity_id in ids.items():
        goal_news.note(db, 'ha_gone', entity_id, {'uid': uid, 'at': now})


# ── Finding and deleting ────────────────────────────────────────────────────

def _orphans(cfg):
    """The statistic ids that Home Assistant says have no entity."""
    issues = _call(cfg, {'type': 'recorder/validate_statistics'}, timeout=60) or {}
    return {sid for sid, found in issues.items() if any(i.get('type') == 'no_state' for i in found)}


def _fixed():
    """How the ids of the sensors that are always there end, by uid and by name: 'badges_total' isn't a challenge called Badges."""
    from services import mqtt, mqtt_prefix
    return {x for uid, name, *_ in mqtt.SENSORS + mqtt.GARMIN_SENSORS + mqtt.NUTRITION_SENSORS for x in (uid, mqtt_prefix.slug(name))}


def _ours(entity_id, prefix, device):
    """'goals' or 'challenges' when entity_id looks like one of this Headwind's goal or challenge sensors, else None. By uid under prefix
    (sensor.headwind_sam_goal_3), or by name under device, the device's name as Home Assistant writes it in an id
    (sensor.headwind_goal_50_km_a_week, sensor.headwind_club_miles_place)."""
    domain, _, rest = entity_id.partition('.')
    if domain != 'sensor':
        return None
    if re.fullmatch(f'{re.escape(prefix)}_{_GOAL}', rest):
        return 'goals'
    if re.fullmatch(f'{re.escape(prefix)}_{_CHALLENGE}', rest):
        return 'challenges'
    if not rest.startswith(device + '_'):
        return None
    name = rest[len(device) + 1:]
    if name in _fixed():
        return None
    if re.fullmatch(f'.+_(?:{_GOAL}|{_CHALLENGE})', name):
        return None                                                     # by uid under a longer prefix: another Headwind's
    if name.startswith('goal_'):
        return 'goals'
    return 'challenges' if re.fullmatch(r'.+_(?:place|total)(?:_\d+)?', name) else None      # _2: a second challenge with that name


def leftovers(db, rid):
    """[{id, off}] for the statistics that this Headwind's goals and challenges left in Home Assistant, by id. off: the feature is turned off
    here, so the entity could come back and go on with them. Raises HAError."""
    from services import features, goal_news, mqtt, mqtt_prefix
    cfg = _cfg()
    if not cfg:
        raise HAError('First enter the Home Assistant URL and a token, and select Save.')
    noted = goal_news.notes(db, 'ha_gone')
    prefix, device = mqtt_prefix.current(), mqtt_prefix.slug(mqtt._device()['name'])
    off = features.off(rid) if rid is not None else set()
    out = []
    for sid in sorted(_orphans(cfg)):
        if sid in noted:
            out.append({'id': sid, 'off': False})
        elif feature := _ours(sid, prefix, device):
            out.append({'id': sid, 'off': feature in off})
    return out


def clear(db, rid, ids):
    """Delete the statistics of ids in Home Assistant, those of them that leftovers() still finds. Returns the ids deleted. Raises HAError."""
    from services import goal_news
    ids = sorted({x['id'] for x in leftovers(db, rid)} & set(ids))
    if ids:
        _call(_cfg(), {'type': 'recorder/clear_statistics', 'statistic_ids': ids}, timeout=CLEAR_TIMEOUT)
        goal_news.forget(db, 'ha_gone', ids)
        log.info('Deleted the long-term statistics of %d old goal and challenge sensor(s) in Home Assistant', len(ids))
    return ids


def clear_gone(db, now=None):
    """The heartbeat's part: with haClearStats on, delete the statistics of the entities noted as gone. Never raises."""
    from services import goal_news
    try:
        if not automatic(db):
            return []
        now = now or datetime.now(timezone.utc)
        ages = {e: now - datetime.fromisoformat(v['at']) for e, v in goal_news.notes(db, 'ha_gone').items()}
        due = {e for e, age in ages.items() if age >= SETTLE}
        cfg = _cfg() if due else None
        if not cfg:
            return []
        ids = sorted(due & _orphans(cfg))
        if ids:
            _call(cfg, {'type': 'recorder/clear_statistics', 'statistic_ids': ids}, timeout=CLEAR_TIMEOUT)
            log.info('Deleted the long-term statistics of %d old goal and challenge sensor(s) in Home Assistant', len(ids))
        goal_news.forget(db, 'ha_gone', ids + [e for e, age in ages.items() if age > KEEP])
        db.commit()
        return ids
    except HAError as e:
        log.warning('Deleting old statistics in Home Assistant failed: %s', e)
    except Exception:
        log.warning('Deleting old statistics in Home Assistant failed', exc_info=True)
    return []
