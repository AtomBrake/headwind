"""Listens for commands from Home Assistant on MQTT (e.g. a notification button that says "I drank 250 ml").

Topic  headwind/cmd/water   payload  {"ml": 250, "id": "<unique per press>"}
       (<prefix>/cmd/water under any prefix but 'bike_tracker': services/mqtt_prefix.water_topic)

The id makes it safe if a message is ever delivered twice (or two workers listened): each id is applied once.
"""
import json
import logging
import threading
import time

log = logging.getLogger(__name__)


def _client_id():
    """headwind-<instance id>-cmd: one listener per Headwind, kept connected for good, so its id must be this Headwind's alone. The instance id
    comes from the signing key (services/credentials.instance_id), not the database path, which is /data/bike.db in every container: two
    listeners with one id would knock each other off the broker in turn. Not the publisher's or Test connection's id either."""
    from services.mqtt_prefix import client_id
    return client_id('cmd')


def water_topic():
    """The topic the water button sends to, for the prefix in force (services/mqtt_prefix.water_topic). Needs an app context for a stored
    prefix."""
    from services import mqtt_prefix
    return mqtt_prefix.water_topic()


def _apply_water(app, payload):
    try:
        d = json.loads(payload)
        ml = int(d['ml'])
        cid = str(d.get('id') or '')
    except (ValueError, KeyError, TypeError):
        log.warning('MQTT water command ignored (bad payload): %r', payload[:100])
        return
    if not 50 <= ml <= 1500:
        log.warning('MQTT water command ignored (ml out of range): %s', ml)
        return
    with app.app_context():
        from database import get_db
        from services import tz
        db = get_db()
        db.execute('CREATE TABLE IF NOT EXISTS CmdSeen (id TEXT PRIMARY KEY, seenAt TEXT DEFAULT (datetime(\'now\')))')
        if cid:
            cur = db.execute('INSERT OR IGNORE INTO CmdSeen (id) VALUES (?)', [cid])
            if cur.rowcount == 0:
                db.commit()
                return  # already applied
            db.execute("DELETE FROM CmdSeen WHERE seenAt < datetime('now', '-2 days')")
        from services.mqtt import sensor_rider
        rider_id = sensor_rider()           # the button belongs to the sensors, so to the rider they show (the owner)
        if rider_id is None:
            return
        from services import features
        if not features.on('nutrition', rider_id):
            log.warning('Water from Home Assistant ignored: Nutrition is turned off in Settings')
            db.commit()                     # the press is still remembered as seen
            return
        today = tz.today().isoformat()      # the home zone's date, as the diary uses
        db.execute('INSERT INTO HydrationLog (riderId, logDate, ml) VALUES (?, ?, ?)', [rider_id, today, ml])
        db.commit()
        log.warning('Water +%d ml logged from Home Assistant', ml)
        try:
            from services.mqtt import push_update_nutrition
            push_update_nutrition()
        except Exception:
            log.warning('Home Assistant nutrition update after logging water failed', exc_info=True)


def _make_client(app, topic, host, port, auth, tls):
    """Subscribed to topic (water_topic()); auth and tls as services/mqtt.connection gives them."""
    import paho.mqtt.client as mqtt
    try:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=_client_id())
        v2 = True
    except AttributeError:
        c = mqtt.Client(client_id=_client_id())
        v2 = False
    if auth:
        c.username_pw_set(auth['username'], auth['password'])
    if tls:
        c.tls_set(**tls)

    def on_connect(client, ud, flags, rc, *a):
        client.subscribe(topic, qos=1)

    def on_message(client, ud, msg):
        if msg.topic == topic:
            _apply_water(app, msg.payload.decode('utf-8', 'replace'))

    c.on_connect, c.on_message = on_connect, on_message
    c.reconnect_delay_set(min_delay=2, max_delay=60)
    c.connect_async(host, port, keepalive=30)
    c.loop_start()
    return c


def run(app):
    """Background thread: keep one subscriber connected, following changes to the MQTT settings and the prefix."""
    time.sleep(15)
    client, current = None, None
    while True:
        try:
            with app.app_context():
                from services import mqtt
                conn = mqtt.broker()
                cfg = (water_topic(), *conn) if conn else None
            if cfg != current:
                if client:
                    client.loop_stop()
                    client.disconnect()
                    client = None
                if cfg:
                    client = _make_client(app, *cfg)
                current = cfg
        except Exception as e:
            log.warning('MQTT command listener error: %s', e)
        time.sleep(30)
