"""The dashboard's Sync button (POST /sync) syncs everything configured, not only Garmin: it queues the friends' sync, the same job the automatic
one is, and the page follows it; a Garmin failure doesn't stop the friends' sync; with nothing configured it says so."""
import json

import pytest
from flask import Flask

import database
from routes import friends, sync
from services import garmin, jobs, weather


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 'h.db')
    app.teardown_appcontext(database.close_db)
    app.register_blueprint(sync.bp)
    app.register_blueprint(friends.bp)
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        d.commit()
    monkeypatch.setattr(weather, 'backfill_missing', lambda db, **k: (0, 0))
    monkeypatch.setattr(garmin, 'connected', lambda s: False)
    return app


def add_friend(app):
    with app.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
        d.commit()


def test_nothing_configured_says_so(app):
    r = app.test_client().post('/sync')
    assert r.status_code == 400
    assert 'Nothing to sync' in r.get_json()['error']


def test_friends_are_synced_without_garmin(app):
    add_friend(app)
    c = app.test_client()
    d = c.post('/sync').get_json()
    assert d['errors'] == [] and d['synced'] == 0
    jid = d['friends_job']
    with app.app_context():
        assert jobs.get(database.get_db(), jid)['kind'] == 'friends_autosync'
    assert c.get(f'/sync/friends/{jid}').get_json() == {'running': True}

    assert c.post('/sync').get_json()['friends_job'] == jid        # pressed again while it runs: the same sync, not a second one

    with app.app_context():
        d = database.get_db()
        d.execute("UPDATE Job SET state='done', progress=? WHERE id=?", [json.dumps({'friend': None, 'results': {'1': [3, None]}}), jid])
        d.commit()
    assert c.get(f'/sync/friends/{jid}').get_json() == {'running': False, 'synced': 3}


def test_friends_off_are_not_synced(app):
    add_friend(app)
    from services import features
    with app.app_context():
        features.save(database.get_db(), 1, {'friends'})
        database.get_db().commit()
    assert app.test_client().post('/sync').status_code == 400


def test_garmin_failure_still_syncs_friends(app, monkeypatch):
    add_friend(app)
    monkeypatch.setattr(garmin, 'connected', lambda s: True)

    def boom(rider_id, days=7, **k):
        raise RuntimeError('Garmin is down')
    monkeypatch.setattr(garmin, 'sync_garmin', boom)
    d = app.test_client().post('/sync').get_json()
    assert d['friends_job'] and len(d['errors']) == 1
