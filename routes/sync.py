import json
import logging

from flask import Blueprint, jsonify
from database import get_db, query_db
from services import whose

bp = Blueprint('sync', __name__)
log = logging.getLogger(__name__)


@bp.route('/sync', methods=['POST'])
def sync():
    """The dashboard's Sync button: everything this instance pulls in, now, whatever is configured. The friends' sync is queued in the background
    worker (a first one can take minutes) and the page follows it with sync_friends_status; Garmin Connect and Home Assistant are read here.
    Then the HR and weather backfills. A source that fails doesn't stop the others: its error is in 'errors'. Strava's public API is locked
    down, so it isn't one; activities also arrive from the phone app (POST /api/v1/activities) and imports (routes/import_rides.py)."""
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'No athlete found'}), 400

    from services import startup_repairs
    if startup_repairs.active(get_db()):                # they change the same activities, and every other sync waits for them too
        return jsonify({'error': startup_repairs.SYNC_LATER}), 409
    from services.garmin import connected
    s = query_db('SELECT garminEmail, garminPassword, garminSyncMode FROM Settings WHERE id=1', one=True)
    garmin = connected(s)
    friends_job = _start_friends(rider['id'])         # first, so it runs while Garmin is read here
    ha = _home_assistant_configured()
    if not (garmin or friends_job or ha):
        return jsonify({'error': 'Nothing to sync. Connect Garmin in Settings, or link a friend'}), 400

    errors, imported, skipped = [], 0, 0
    if garmin:
        try:
            imported, skipped = _garmin(rider['id'], s['garminSyncMode'])
        except Exception as e:
            log.exception('Garmin sync failed')
            from services.garmin import sync_error
            errors.append(sync_error(e))
        else:
            _garmin_hr_backfill(rider['id'])
    if ha:
        err = _home_assistant(rider['id'])
        if err:
            errors.append(err)
    _weather_backfill()
    return jsonify({'synced': imported, 'skipped': skipped, 'friends_job': friends_job, 'errors': errors})


@bp.route('/sync/friends/<int:job_id>')
def sync_friends_status(job_id):
    """The friends' sync the button started: {'running': true} until it's over, then {'running': false, 'synced': activities new or changed}."""
    from services import jobs
    job = jobs.get(get_db(), job_id)
    if not job or job['kind'] != 'friends_autosync':
        return jsonify({'error': 'no such sync'}), 404
    if job['state'] in ('queued', 'running'):
        return jsonify({'running': True})
    results = (job['progress'] or {}).get('results', {})
    return jsonify({'running': False, 'synced': sum((r[0] or 0) for r in results.values())})


def _start_friends(rider_id):
    """Queue a sync of every friend, the same job the automatic one is (routes/friends._autosync_job), and return its id; the one already queued
    or running if there is one. None with no friends, or Friends turned off."""
    from services import features, jobs
    if not features.on('friends', rider_id) or not query_db('SELECT 1 FROM Friend LIMIT 1', one=True):
        return None
    db = get_db()
    jid = jobs.enqueue(db, 'friends_autosync')
    if jid is None:
        running = jobs.active(db, 'friends_autosync')
        jid = running['id'] if running else None
    return jid


def _garmin(rider_id, mode):
    imported, skipped = 0, 0
    if mode == 'full':
        from services.garmin import sync_garmin_activities
        for status in sync_garmin_activities(rider_id):
            if 'imported' in status:
                imported = status['imported']
                skipped = status['skipped']
    else:
        from services.garmin import sync_garmin
        sync_garmin(rider_id, days=14)
    if imported > 0:
        from services.mqtt import push_later
        push_later()
    return imported, skipped


def _garmin_hr_backfill(rider_id):
    """HR for the rider's recent rides that are missing it, whatever their source: a file import or a phone-recorded ride can land without HR
    (GPX has none)."""
    try:
        from services.garmin import fetch_ride_hr, _client
        from services import streams as _streams
        missing = query_db(f'''
            SELECT a.id, a.startDate, a.elapsedTime, {_streams.sql('a')}
            FROM Ride a
            WHERE a.riderId = ?
              AND a.averageHeartrate IS NULL
              AND a.startDate IS NOT NULL
              AND a.elapsedTime IS NOT NULL
              AND a.startDate >= datetime('now', '-7 days')
        ''', [rider_id])
        if missing:
            garmin_api = _client()
            db = get_db()
            for act in missing:
                try:
                    streams = json.loads(act['streams']) if act['streams'] else {}
                    time_stream = (streams.get('time') or {}).get('data')
                    hr = fetch_ride_hr(garmin_api, act['startDate'], act['elapsedTime'], time_stream)
                    if hr:
                        streams['heartrate'] = {
                            'type': 'heartrate',
                            'data': hr['stream_data'],
                            'series_type': 'time',
                            'original_size': len(hr['stream_data']),
                            'resolution': 'medium' if time_stream else 'low',
                        }
                        db.execute('UPDATE Activity SET averageHeartrate=?, maxHeartrate=? WHERE id=?', [hr['avg'], hr['max'], act['id']])
                        _streams.save(db, act['id'], streams)
                        db.commit()
                        log.info('Garmin HR backfill on sync: enriched %s — avg=%s max=%s', act['id'], hr['avg'], hr['max'])
                except Exception as hre:
                    log.warning('Garmin HR backfill failed for %s: %s', act['id'], hre)
    except Exception as ge:
        log.warning('Garmin HR backfill (sync) failed: %s', ge)


def _home_assistant_configured():
    from services import homeassistant
    return homeassistant._cfg() is not None


def _home_assistant(rider_id):
    """Weigh-ins and body figures (when Weight or Nutrition is on and entities are chosen) and the current weather. The error text, or None."""
    from services import features, homeassistant
    cfg = homeassistant._cfg()
    err = None
    if cfg['mappings'] and features.any_on(('weight', 'nutrition'), rider_id):
        try:
            homeassistant.sync(rider_id)
        except homeassistant.HAError as e:
            err = f'Home Assistant: {e}'
            db = get_db()
            db.execute('UPDATE Settings SET haLastResult=? WHERE id=1', [f'Failed: {e}'])
            db.commit()
        except Exception:
            log.exception('Home Assistant sync failed')
            err = 'Home Assistant: the sync failed. The log has the details'
    try:
        homeassistant.sync_weather()
    except Exception as e:
        log.warning('Home Assistant weather fetch on sync failed: %s', e)
    return err


def _weather_backfill():
    """Weather for activities that have none (the API can be briefly down when one arrives)."""
    try:
        from services.weather import backfill_missing
        db = get_db()
        recent, _ = backfill_missing(db, since_days=7, pause=0)              # new activities first
        older, _ = backfill_missing(db, limit=25, pause=0.1)                   # then a few of the old ones each time, so history fills in by itself
        if recent or older:
            log.info('Weather backfill on sync: enriched %d recent and %d older activities', recent, older)
    except Exception as wxe:
        log.warning('Weather backfill (sync) failed: %s', wxe)
