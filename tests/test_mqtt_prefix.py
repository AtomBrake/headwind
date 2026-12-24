"""Each Headwind's MQTT prefix (services/mqtt_prefix.py): kept as 'bike_tracker' by an install that had a broker before database step 29, chosen
from the owner's first name when MQTT is first saved, fixed from then on, changed only on purpose under Settings → Home Assistant, and
checked against the broker, where each Headwind claims its prefix with its instance id. A small broker of the tests' own (tests/mqtt_broker.py)
keeps the retained messages that tell who uses a prefix."""
import io
import json
import re
import sqlite3
from threading import Thread

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import backup, credentials, logs, mqtt, mqtt_prefix
from tests.mqtt_broker import Broker

REAL_SURVEY = mqtt_prefix.survey               # tests/conftest.py stubs it for every other test
OTHER = 'deadbeef'                             # another Headwind's instance id


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture(autouse=True)
def _real_survey(monkeypatch):
    monkeypatch.setattr(mqtt_prefix, 'survey', REAL_SURVEY)
    monkeypatch.setattr(mqtt_prefix, 'SURVEY_SECONDS', 0.8)
    monkeypatch.setattr(mqtt_prefix, '_QUIET', 0.15)
    monkeypatch.delenv(mqtt_prefix.ENV, raising=False)
    mqtt._claimed.clear()


@pytest.fixture
def broker():
    b = Broker()
    yield b
    b.close()


def _app(tmp_path, monkeypatch, owner='Sam Trial', **settings):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        for col, value in settings.items():
            db.execute(f'UPDATE Settings SET {col}=? WHERE id=1', [value])
        db.execute('INSERT INTO Rider (id, name, isDefault) VALUES (1, ?, 1)', [owner])
        db.commit()
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    monkeypatch.setattr(app_module.threading, 'Thread', Thread)     # paho's loop needs a real one
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    return c


@pytest.fixture
def make(tmp_path, monkeypatch):
    yield lambda **kw: _app(tmp_path, monkeypatch, **kw)
    logs.setup()


def _card(broker, **extra):
    return {'mqttHost': '127.0.0.1', 'mqttPort': str(broker.port), 'mqttUser': '', 'mqttPassword': '', 'mqttCaFile': '', **extra}


def _stored(c):
    with c.application.app_context():
        return database.get_db().execute('SELECT mqttPrefix FROM Settings WHERE id=1').fetchone()[0]


def _flashes(c):
    with c.session_transaction() as s:
        return ' '.join(m for _, m in s.get('_flashes', []))


def _config(prefix, uid):
    return json.dumps({'name': uid, 'state_topic': f'homeassistant/sensor/{prefix}_{uid}/state', 'unique_id': f'{prefix}_{uid}',
                       'device': {'identifiers': [prefix], 'name': 'Headwind'}}).encode()


# ── Step 29: what an install has when it upgrades ──────────────────────────────

def _at_step_28(tmp_path, **settings):
    path = str(tmp_path / 'old.db')
    app = Flask('old')
    app.config['DATABASE'] = path
    with app.app_context():
        database.migrate_db()
    conn = sqlite3.connect(path)
    conn.execute('ALTER TABLE Settings DROP COLUMN mqttPrefix')
    conn.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
    for col, value in settings.items():
        conn.execute(f'UPDATE Settings SET {col}=? WHERE id=1', [value])
    conn.execute('PRAGMA user_version = 28')
    conn.commit()
    conn.close()
    with app.app_context():
        database.migrate_db()
    return sqlite3.connect(path).execute('SELECT mqttPrefix FROM Settings WHERE id=1').fetchone()[0]


def test_an_install_with_a_broker_keeps_bike_tracker(tmp_path):
    assert _at_step_28(tmp_path, mqttHost='192.168.1.5') == 'bike_tracker'


def test_an_install_without_mqtt_gets_nothing_until_it_is_saved(tmp_path, make, broker):
    assert _at_step_28(tmp_path, mqttHost='  ') is None
    c = make()
    assert _stored(c) is None
    with c.application.app_context():
        assert mqtt._prefix() == 'bike_tracker', 'nothing is published under it: there is no broker'
    c.post('/settings/display', data={'units': 'metric'})                      # another card, still no broker
    assert _stored(c) is None


def test_the_variable_set_at_upgrade_is_stored(tmp_path, monkeypatch):
    monkeypatch.setenv(mqtt_prefix.ENV, 'headwind_local')
    assert _at_step_28(tmp_path, mqttHost='broker.lan') == 'headwind_local'


# ── Choosing one ───────────────────────────────────────────────────────────────

def test_a_new_choice_comes_from_the_owners_name_and_survives_a_rename(make, broker):
    c = make(owner='Sam Trial')
    assert 'headwind_sam' in c.get('/settings/home-assistant/').get_data(as_text=True), 'the page says what Save will choose'
    r = c.post('/settings/mqtt', data=_card(broker))
    assert r.status_code == 302 and _stored(c) == 'headwind_sam'
    assert 'sensor.headwind_sam_' in _flashes(c)
    assert broker.retained['headwind_sam/instance'].decode() == credentials.instance_id(), 'claimed on the broker'
    with c.application.app_context():
        assert mqtt._prefix() == 'headwind_sam'
        database.get_db().execute("UPDATE Rider SET name='Alex' WHERE id=1")
        database.get_db().commit()
    c.post('/settings/mqtt', data=_card(broker, mqttPrefix='headwind_sam'))
    assert _stored(c) == 'headwind_sam', 'renaming the athlete would rename every entity'
    page = c.get('/settings/home-assistant/').get_data(as_text=True)
    assert 'value="headwind_sam"' in page and 'headwind_sam/new_ride' in page and 'headwind_sam/cmd/water' in page


@pytest.mark.parametrize('name, want', [('Zoë', 'headwind_zoe'), ('Søren Kierkegaard', 'headwind_soren'), ('José-María', 'headwind_jose_maria'),
                                        ('ÆBLE', 'headwind_aeble'), ("O'Brien", 'headwind_o_brien'), ('Straße', 'headwind_strasse'),
                                        ('李雷', None), ('', None), ('   ', None)])
def test_names_become_prefixes(name, want):
    got = mqtt_prefix.from_name(name)
    assert got == want
    if got:
        assert mqtt_prefix.valid(got)


def test_a_name_in_another_script_gets_a_random_prefix(make, broker):
    c = make(owner='李雷')
    c.post('/settings/mqtt', data=_card(broker))
    p = _stored(c)
    assert re.fullmatch(r'headwind_[0-9a-f]{6}', p) and mqtt_prefix.valid(p)


def test_the_environment_variable_wins(make, broker, monkeypatch):
    c = make()
    monkeypatch.setenv(mqtt_prefix.ENV, 'by_hand')
    c.post('/settings/mqtt', data=_card(broker))
    assert _stored(c) == 'by_hand', 'stored too, so it stays if the variable goes'
    with c.application.app_context():
        database.get_db().execute("UPDATE Settings SET mqttPrefix='headwind_sam'")
        database.get_db().commit()
        mqtt_prefix.forget()
        assert mqtt._prefix() == 'by_hand'
    html = c.get('/settings/home-assistant/').get_data(as_text=True)
    assert 'The environment variable <code>HEADWIND_MQTT_PREFIX</code> sets this' in html
    assert '<label for="mqttPrefix">Prefix</label>' in html and '<input type="text" id="mqttPrefix" value="by_hand" readonly>' in html


# ── The broker check ───────────────────────────────────────────────────────────

def test_a_free_prefix_is_kept(make, broker):
    broker.retained['headwind_alex/instance'] = OTHER.encode()            # someone else's, not this one's
    c = make()
    c.post('/settings/mqtt', data=_card(broker))
    assert _stored(c) == 'headwind_sam' and 'Another Headwind' not in _flashes(c)


def test_a_new_choice_another_headwind_has_gets_an_ending(make, broker):
    broker.retained['headwind_sam/instance'] = OTHER.encode()
    c = make()
    c.post('/settings/mqtt', data=_card(broker))
    p = _stored(c)
    assert re.fullmatch(r'headwind_sam_[0-9a-f]{4}', p)
    assert 'A different Headwind on this broker uses headwind_sam' in _flashes(c) and p in _flashes(c)
    assert broker.retained['headwind_sam/instance'] == OTHER.encode(), 'theirs is left alone'


def test_an_older_headwind_is_known_by_its_discovery_configs(make, broker):
    """A Headwind from before the claim publishes no instance id, only its entities."""
    broker.retained['homeassistant/sensor/headwind_sam_total_rides/config'] = _config('headwind_sam', 'total_rides')
    broker.retained['homeassistant/sensor/headwind_sam_x_total_rides/config'] = _config('headwind_sam_x', 'total_rides')   # another device
    c = make()
    c.post('/settings/mqtt', data=_card(broker))
    assert _stored(c).startswith('headwind_sam_')
    s = REAL_SURVEY(broker.conn(), 'headwind_sam')
    assert list(s.configs) == ['homeassistant/sensor/headwind_sam_total_rides/config'], 'told apart by the device, not the topic'


def test_a_prefix_in_use_here_is_kept_with_a_warning_and_can_be_taken_over(make, broker):
    broker.retained['bike_tracker/instance'] = OTHER.encode()            # two older Headwinds both on bike_tracker: the other claimed it
    c = make(mqttHost='127.0.0.1', mqttPort=broker.port, mqttPrefix='bike_tracker')
    t = c.post('/settings/test-mqtt', data=_card(broker)).get_json()
    assert t['ok'] and t['warning'] and 'A different Headwind on this broker also uses the prefix bike_tracker' in t['message']
    r = c.post('/settings/mqtt', data=_card(broker, mqttPrefix='bike_tracker'))
    assert 'prefix_taken=1' in r.headers['Location'] and _stored(c) == 'bike_tracker'
    assert 'Give one of them a different prefix' in _flashes(c)
    page = c.get(r.headers['Location']).get_data(as_text=True)
    assert 'name="mqttPrefixTakeOver"' in page
    assert broker.retained['bike_tracker/instance'] == OTHER.encode()
    c.post('/settings/mqtt', data=_card(broker, mqttPrefix='bike_tracker', mqttPrefixTakeOver='1'))
    assert broker.retained['bike_tracker/instance'].decode() == credentials.instance_id()
    t = c.post('/settings/test-mqtt', data=_card(broker)).get_json()
    assert t['ok'] and not t['warning']


def test_its_own_entities_from_before_the_claim_are_no_warning(make, broker):
    broker.retained['homeassistant/sensor/bike_tracker_total_rides/config'] = _config('bike_tracker', 'total_rides')
    c = make(mqttHost='127.0.0.1', mqttPort=broker.port, mqttPrefix='bike_tracker')
    r = c.post('/settings/mqtt', data=_card(broker, mqttPrefix='bike_tracker'))
    assert 'prefix_taken' not in r.headers['Location'] and 'Another Headwind' not in _flashes(c)


def test_another_headwinds_prefix_given_by_hand_is_refused(make, broker):
    broker.retained['headwind_alex/instance'] = OTHER.encode()
    c = make(mqttHost='127.0.0.1', mqttPort=broker.port, mqttPrefix='headwind_sam')
    t = c.post('/settings/test-mqtt', data=_card(broker, mqttPrefix='headwind_alex')).get_json()
    assert t['warning'] and 'Select a different prefix' in t['message']
    c.post('/settings/mqtt', data=_card(broker, mqttPrefix='headwind_alex'))
    assert _stored(c) == 'headwind_sam'
    assert 'A different Headwind on this broker uses headwind_alex' in _flashes(c)
    c.post('/settings/mqtt', data=_card(broker, mqttPrefix='Not Valid!'))
    assert _stored(c) == 'headwind_sam' and 'lowercase letters' in _flashes(c)


def test_the_publisher_claims_a_free_prefix_and_leaves_anothers(make, broker, monkeypatch):
    sent = []
    monkeypatch.setattr(mqtt, '_broker_send', lambda msgs, *conn: sent.extend(msgs))
    c = make(mqttHost='127.0.0.1', mqttPort=broker.port, mqttPrefix='headwind_sam')
    with c.application.app_context():
        assert mqtt._claim(broker.conn()) == [mqtt_prefix.claim_msg('headwind_sam')]
        assert mqtt._claim(broker.conn()) == [], 'once an hour'
        mqtt._claimed.clear()
        broker.retained['headwind_sam/instance'] = OTHER.encode()
        assert mqtt._claim(broker.conn()) == []


# ── Changes, restores and moves ────────────────────────────────────────────────

def test_changing_the_prefix_takes_the_old_entities_away(make, broker):
    old = {'homeassistant/sensor/bike_tracker_total_rides/config': _config('bike_tracker', 'total_rides'),
           'homeassistant/sensor/bike_tracker_total_rides/state': b'12',
           'bike_tracker/instance': credentials.instance_id().encode()}
    unrelated = {'homeassistant/sensor/kitchen_temperature/config': json.dumps({'device': {'identifiers': ['zigbee']}}).encode()}
    broker.retained.update(old)
    broker.retained.update(unrelated)
    c = make(mqttHost='127.0.0.1', mqttPort=broker.port, mqttPrefix='bike_tracker')
    c.post('/settings/mqtt', data=_card(broker, mqttPrefix='headwind_new'))
    assert _stored(c) == 'headwind_new'
    assert 'sensor.headwind_new_' in _flashes(c) and 'need the new entity ids' in _flashes(c)
    assert not set(old) & set(broker.retained), 'Home Assistant drops the old entities rather than keeping both'
    assert set(unrelated) <= set(broker.retained)
    assert broker.retained['headwind_new/instance'].decode() == credentials.instance_id()
    with c.application.app_context():
        assert mqtt._prefix() == 'headwind_new'
        assert database.get_db().execute("SELECT COUNT(*) FROM Job WHERE kind='mqtt_push' AND state='queued'").fetchone()[0] == 1


def test_a_new_prefix_publishes_every_sensor_again(make, broker, monkeypatch):
    sent = []
    monkeypatch.setattr(mqtt, '_broker_send', lambda msgs, *conn: sent.extend(msgs))
    c = make(mqttHost='127.0.0.1', mqttPort=broker.port, mqttPrefix='bike_tracker')
    with c.application.app_context():
        mqtt.push_update()
        sent.clear()
        mqtt.push_update()
        assert not [m for m in sent if m['topic'].endswith('/config')], 'nothing changed'
        database.get_db().execute("UPDATE Settings SET mqttPrefix='headwind_new'")
        database.get_db().commit()
    with c.application.app_context():                                   # the worker's next job: a context of its own
        mqtt.push_update()
    configs = {m['topic'] for m in sent if m['topic'].endswith('/config')}
    assert {f'homeassistant/sensor/headwind_new_{uid}/config' for uid, *_ in mqtt.SENSORS} <= configs


def test_a_restored_backup_keeps_its_prefix(tmp_path):
    live, other = str(tmp_path / 'live.db'), str(tmp_path / 'other.db')
    for path, prefix in ((live, None), (other, 'headwind_sam')):
        app = Flask('x')
        app.config['DATABASE'] = path
        with app.app_context():
            database.migrate_db()
            db = database.get_db()
            db.execute("INSERT INTO Rider (name, isDefault) VALUES ('Sam', 1)")
            db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
            db.execute('UPDATE Settings SET mqttHost=?, mqttPrefix=? WHERE id=1', ['broker.lan' if prefix else None, prefix])
            db.commit()
    backup.validate(other)
    backup.prepare(other)
    backup.apply(live, other, {}, str(tmp_path / 'av'))
    assert sqlite3.connect(live).execute('SELECT mqttPrefix FROM Settings').fetchone()[0] == 'headwind_sam'


def test_the_move_zip_clears_the_prefix():
    from services import athlete_move
    assert athlete_move.cleared_group('mqttPrefix') == 'Home Assistant and MQTT' and not athlete_move._kept('mqttPrefix')


def test_the_water_button_follows_the_prefix(monkeypatch):
    assert mqtt_prefix.water_topic('bike_tracker') == 'headwind/cmd/water', 'as it always was'
    assert mqtt_prefix.water_topic('headwind_sam') == 'headwind_sam/cmd/water'
    monkeypatch.setenv(mqtt_prefix.ENV, 'bike_tracker')
    assert mqtt_prefix.water_topic('bike_tracker') == 'bike_tracker/cmd/water', 'set by hand, as it was before'
