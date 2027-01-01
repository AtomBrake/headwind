import logging
import os
import shutil
import sqlite3
import ssl
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from database import get_db, migrate_db, query_db
from services import external_url, logs, settings_pages, vault

import time
bp = Blueprint('settings', __name__)


OPENAI_MODELS = ['gpt-4o', 'gpt-4o-mini', 'o1', 'o1-mini', 'gpt-4-turbo', 'gpt-3.5-turbo']
from services.ai import CLAUDE_MODELS

log = logging.getLogger(__name__)

APPEARANCES = ('auto', 'light', 'dark')       # Settings.appearance; auto follows the device (templates/_scheme.html)


def appearance():
    """The stored Appearance, for data-theme on <html>. 'auto' before setup, or if the column is missing or holds anything else."""
    try:
        from services import page_facts
        row = page_facts.get() or query_db('SELECT appearance FROM Settings WHERE id=1', one=True)
        return row['appearance'] if row and row['appearance'] in APPEARANCES else 'auto'
    except Exception:
        return 'auto'


def _settings_row():
    return query_db('SELECT * FROM Settings WHERE id=1', one=True)


def _back(card):
    """After a save: the card's page, at the card."""
    return redirect(settings_pages.path(card))


def _update(db, **cols):
    """Write these Settings columns and no others: each card is a form of its own, and saving one must never change what's in another."""
    db.execute('INSERT INTO Settings (id) VALUES (1) ON CONFLICT(id) DO NOTHING')
    db.execute(f"UPDATE Settings SET {', '.join(f'{c}=?' for c in cols)} WHERE id=1", list(cols.values()))


@bp.app_template_global()
def settings_groups():
    return settings_pages.groups()


@bp.app_template_global()
def settings_url(page):
    return settings_pages.url(page)


@bp.app_template_global()
def settings_path(card):
    """Where a card of Settings is, for a link: settings_path('garmin')."""
    return settings_pages.path(card)


@bp.app_template_global()
def settings_index():
    return settings_pages.search_index()


@bp.route('/')
def index():
    """The front page: find a setting, or pick a page, each with how it stands now."""
    return render_template('settings/index.html', states=settings_pages.states(get_db(), _settings_row()), moved=settings_pages.old_links())


@bp.route('/<slug>')
def page(slug):
    """One page of settings. Phones, Home Assistant and Status and logs have routes of their own (phones.py, homeassistant.py, tasks.py)."""
    if slug not in _CONTEXT:
        abort(404)
    from services import whose
    s = _settings_row()
    return render_template(f'settings/{slug}.html', page=settings_pages.BY_SLUG[slug], s=s, **_CONTEXT[slug](get_db(), s, whose.rider_id()))


# What each page's template needs beside the Settings row: (db, s, the owner's rider id) -> dict

def _display_page(db, s, rid):
    from services import periods, tz
    return {'zones': tz.names(), 'server_zone': tz.server_zone_name(), 'period_prefs': periods.prefs(rid), 'week_days': periods.DAY_NAMES}


def _features_page(db, s, rid):
    from services import favourites, features
    on = favourites.parse(s['favouriteSports'] if s else None)
    return {'feature_groups': features.groups(), 'features_set': features.stored(rid), 'favourites_on': on,
            'favourite_choices': favourites.grouped(db, rid, on, whole=True) if rid else None}


def _garmin_page(db, s, rid):
    from services import garmin
    return {'garmin_on': garmin.connected(s)}


def _ai_page(db, s, rid):
    from services import ai_budget
    return {'openai_models': OPENAI_MODELS, 'claude_models': CLAUDE_MODELS, 'ai_limit': ai_budget.limit(s), 'ai_used': ai_budget.used(db),
            'ai_most': ai_budget.MOST}


def _maps_page(db, s, rid):
    return {'terrain': _terrain_state(s), 'place_search': _place_search_form(s)}


def _sharing_page(db, s, rid):
    from services import contacts, live_share, mail, privacy_zones, share_links
    return {'privacy': privacy_zones.page(db, rid) if rid else None, 'shared_links': share_links.listing(db), 'shares': live_share.listing(db),
            'after_end_min': live_share.AFTER_END_S // 60, 'email_problem': mail.problem(mail.config(db, row=s)),
            'contacts': contacts.listing(db, rid) if rid else [], 'max_contacts': contacts.MAX_CONTACTS,
            'safety_after': contacts.safety_after_min(db, rid) if rid else contacts.SAFETY_DEFAULT_MIN, 'safety_choices': contacts.SAFETY_CHOICES}


def _address_page(db, s, rid):
    from services import credentials, demo, sessions
    login = credentials.admin_login()
    return {'address': external_url.describe(s), 'browser_url': request.host_url.rstrip('/'), 'current_username': login.username,
            'min_password': credentials.MIN_PASSWORD, 'must_change': credentials.must_change(), 'second_step': bool(login.totp),
            'recovery_left': len(login.recovery), 'browsers': [] if demo.enabled() else sessions.listing(db), 'idle_days': sessions.IDLE_DAYS, 'max_days': sessions.MAX_DAYS}


def _notifications_page(db, s, rid):
    from services import mail, notify
    return {'ntfy': notify.config(s) if s else notify.config(), 'email': mail.config(db, row=s), 'email_ports': mail.PORTS}


def _backup_page(db, s, rid):
    from services import activity_export, backup, backup_tokens, downloads, originals, tasks
    kept_n, kept_bytes = originals.usage(db)                         # the activities' original files
    last = tasks.last(db, f'download:{backup.KIND}')                 # the size of the last one, said on the card
    return {'backup_job': downloads.status(backup.KIND), 'export_job': downloads.status(activity_export.KIND),
            'export_extras': _export_extras(activity_export.extras(db, rid, _db_path())) if rid else None,
            'originals_kept': kept_n, 'originals_size': downloads.size_text(kept_bytes) if kept_n else None,
            'keep_originals': s is None or s['keepOriginals'] is None or bool(s['keepOriginals']),
            'last_backup': last if last and last['status'] == 'done' else None, 'backup_tokens': backup_tokens.listing(db)}


def _updates_page(db, s, rid):
    from services import versions
    from version import __version__
    return {'build': versions.build(), 'app_version': __version__, 'release_channel': release_channel(s), 'release_channels': versions.CHANNELS,
            'image_tags': versions.IMAGE_TAG, 'update_state': _update_state()}


_CONTEXT = {'display': _display_page, 'features': _features_page, 'body': lambda db, s, rid: {}, 'garmin': _garmin_page, 'ai': _ai_page,
            'maps': _maps_page, 'sharing': _sharing_page, 'address': _address_page, 'notifications': _notifications_page,
            'backup': _backup_page, 'updates': _updates_page}


@bp.route('/display', methods=['POST'])
def save_display():
    """Units, temperature, appearance, this week and month, and the time zone. A field that isn't sent, or isn't a choice, stays as it is."""
    from services import mqtt, periods, sanity, tz, whose
    db, form = get_db(), request.form
    current = _settings_row()
    was_units = (current['units'] if current else None) or 'imperial'
    cols = {}
    if form.get('units') in ('imperial', 'metric'):
        cols['units'] = form['units']
    if form.get('appearance') in APPEARANCES:
        cols['appearance'] = form['appearance']
    if form.get('tempUnit') in ('C', 'F'):          # services/units.TEMP_UNITS
        cols['tempUnit'] = form['tempUnit']
    if 'timeZone' in form:                          # blank = the server's zone
        zone = form['timeZone'].strip()
        cols['timeZone'] = zone if tz.valid(zone) else None
    if cols:
        _update(db, **cols)
    if 'timeZone' in form:
        tz.forget()
    periods_changed, rid = False, whose.rider_id()
    if 'periodMode' in form and rid is not None:    # the rider's own (services/periods)
        before = periods.prefs(rid, db)
        periods.save(db, rid, form.get('periodMode'), form.get('weekStart'))
        periods_changed = periods.prefs(rid, db) != before
    db.commit()
    if cols.get('units', was_units) != was_units:   # the "looks wrong" reasons are stored as text: re-word them in the new units
        from flask import g
        g.units = cols['units']
        sanity.scan_all(db)
    if periods_changed:                             # the Home Assistant sensors' week totals follow it
        mqtt.push_later()                           # the worker's, so the page needn't wait for every sensor to be worked out
    flash('Display settings saved.', 'success')
    return _back('display')


@bp.route('/favourites', methods=['POST'])
def save_favourites():
    """The favourite sports (services/favourites.py). No box ticked is no favourite."""
    from services import favourites
    db = get_db()
    favourites.save(db, request.form.getlist('favourite'))
    db.commit()
    flash('Favourite sports saved.', 'success')
    return _back('favourites')


@bp.route('/garmin', methods=['POST'])
def save_garmin():
    """What a Garmin sync brings and how often. Signing in is routes/garmin.connect's: no email or password is taken here."""
    try:
        hours = float((request.form.get('garminSyncHours') or '0.5').strip())
    except ValueError:
        hours = 0.5
    db = get_db()
    _update(db, garminSyncHours=hours if hours >= 0.25 else 0.5, garminSyncMode='full' if request.form.get('garminSyncMode') == 'full' else 'health')
    db.commit()
    flash('Garmin settings saved.', 'success')
    return _back('garmin-sync')


@bp.route('/ai', methods=['POST'])
def save_ai():
    """The AI provider, its model and its key. A key left blank keeps the saved one, and so does any field that isn't sent."""
    form, cols = request.form, {}
    if form.get('aiProvider') in ('openai', 'claude', 'ollama'):
        cols['aiProvider'] = form['aiProvider']
    for col in ('openaiModel', 'claudeModel', 'ollamaUrl', 'ollamaModel'):
        if form.get(col, '').strip():
            cols[col] = form[col].strip()
    for col in ('openaiKey', 'claudeKey'):
        if form.get(col, '').strip():
            cols[col] = vault.seal(form[col].strip())
    if form.get('aiDailyLimit', '').strip():
        from services import ai_budget
        try:
            cols['aiDailyLimit'] = min(max(int(form['aiDailyLimit']), 0), ai_budget.MOST)
        except ValueError:
            flash('The limit must be a whole number.', 'error')
            return _back('ai')
    db = get_db()
    if cols:
        _update(db, **cols)
        db.commit()
    flash('AI settings saved.', 'success')
    return _back('ai')


@bp.route('/mqtt', methods=['POST'])
def save_mqtt():
    """The MQTT broker the Home Assistant sensors go out through (services/mqtt.py), and their prefix (services/mqtt_prefix.py)."""
    from services import mqtt as _mqtt, mqtt_prefix
    db, form, current = get_db(), request.form, _settings_row()
    tls = 1 if form.get('mqttTls') else 0                            # an unticked box posts nothing
    port = form.get('mqttPort', '').strip()
    cols = {'mqttHost': form.get('mqttHost', '').strip(), 'mqttPort': int(port) if port.isdigit() else (8883 if tls else 1883),    # blank: the usual one
            'mqttUser': form.get('mqttUser', '').strip(), 'mqttTls': tls, 'mqttCaFile': form.get('mqttCaFile', '').strip() or None}
    typed = form.get('mqttPassword', '').strip()                     # blank keeps the saved one
    conn = _mqtt.connection({**cols, 'mqttPassword': typed or (current['mqttPassword'] if current else None)})
    prefix = _prefix_on_save(db, form, conn)                         # asks the broker before anything is written, so no write is held while it answers
    if typed:
        cols['mqttPassword'] = vault.seal(typed)
    if prefix.store:
        cols['mqttPrefix'] = prefix.store
    _update(db, **cols)
    db.commit()
    if tls and cols['mqttCaFile'] and not os.path.isfile(cols['mqttCaFile']):
        flash(f"There is no CA file at {cols['mqttCaFile']} on this server. The broker connection fails until you put the file there.", 'error')
    if prefix.store:
        mqtt_prefix.forget()
    if prefix.send:
        try:
            _mqtt._broker_send(prefix.send, *conn)
        except Exception as e:
            log.warning('Sending the MQTT prefix changes failed', exc_info=True)
            flash(f'Headwind could not connect to the broker to {"move the entities" if prefix.moved else "claim the prefix"} ({e}). '
                  f'{"Press Save again when the broker is available. If you do not, the old entities stay in Home Assistant." if prefix.moved else ""}', 'error')
    if prefix.moved:                                                 # the sensors' names follow the prefix: it needs them all
        _mqtt.push_later()
    flash('Home Assistant sensor settings saved.', 'success')
    for note, kind in prefix.notes:
        flash(note, kind)
    return redirect(url_for('homeassistant.index', prefix_taken=1, _anchor='mqtt-prefix')) if prefix.taken else _back('mqtt')


@bp.route('/climbs', methods=['POST'])
def save_climbs():
    """Check climbs against the map (services/elevation.py): on or off, where the ground's heights come from, and which terrain squares are
    kept on this server once their activities are checked."""
    from services import elevation
    db, form, current = get_db(), request.form, _settings_row()
    on = bool(form.get('elevationCheckOptIn'))
    was_mode = current['terrainKeep'] if current else elevation.KEEP_ALL
    was_recent = current['terrainKeepRecent'] if current else elevation.KEEP_RECENT_DEFAULT
    mode = int(form['terrainKeep']) if form.get('terrainKeep') in ('0', '1', '2') else was_mode
    recent = was_recent
    if mode == elevation.KEEP_RECENT and form.get('terrainKeepRecent', '').strip().isdigit():
        recent = min(max(int(form['terrainKeepRecent']), 1), elevation.KEEP_RECENT_MAX)
    cols = {'elevationCheckOptIn': 1 if on else 0, 'terrainKeep': mode, 'terrainKeepRecent': recent}
    if form.get('terrainSource') in elevation.SOURCES:
        cols['terrainSource'] = form['terrainSource']
    _update(db, **cols)
    db.commit()
    keeps_all = lambda m: m not in (elevation.KEEP_NONE, elevation.KEEP_RECENT)
    was_on = bool(current and current['elevationCheckOptIn'] and current['terrainSource'] == 'glo30')
    now_on = on and form.get('terrainSource') == 'glo30'
    changed = (mode, recent) != (was_mode, was_recent)
    if now_on and keeps_all(mode) and not (was_on and keeps_all(was_mode)):      # just turned on, or just chosen to keep them
        _queue_squares(db)
    if not keeps_all(mode) and changed:      # no longer all kept, or fewer: those here go now, but for the latest activities' when keeping those
        _drop_squares(db)
    if now_on and not keeps_all(mode) and (changed or not was_on):
        flash('Check, in To review, downloads each terrain square when it needs it, and deletes it after it checks its activities'
              + (f'. It keeps the squares of your latest {f"{recent} activities" if recent != 1 else "activity"}.'
                 if mode == elevation.KEEP_RECENT else '.'), 'success')
    flash('Climb check settings saved.', 'success')
    return _back('terrain-elevation')


class _Prefix:
    """What a Settings save does to the MQTT prefix (_prefix_on_save): store, the prefix to store (None: leave it); send, messages for the
    broker once it's saved; notes, (text, flash category); moved, the entities move to a new prefix; taken, another Headwind holds this one's."""
    def __init__(self, store=None, send=(), notes=(), moved=False, taken=False):
        self.store, self.send, self.notes, self.moved, self.taken = store, list(send), list(notes), moved, taken


def _prefix_on_save(db, form, conn):
    """The MQTT prefix (services/mqtt_prefix.py) as the broker is saved, conn ((host, port, auth, tls), or None for no broker):
    - none stored yet and a broker: choose one, from the owner's name, and claim it;
    - a new one typed in: take it if the broker shows no other Headwind using it, and take the entities off the
      old one, so Home Assistant drops them rather than keeping both;
    - otherwise: warn when another Headwind uses this one's, and claim it back when Take it over is ticked.
    HEADWIND_MQTT_PREFIX, when set, wins over all of it; it's stored when nothing is, so it stays if the variable goes."""
    from services import mqtt_prefix as mp
    if not conn:
        return _Prefix()
    have, env = mp.stored(db), mp.env()
    if env:
        warning = None
        try:
            warning = mp.check(conn, env)
        except ConnectionError:
            pass
        return _Prefix(store=env if not have else None,
                       notes=[(warning + ' The environment variable HEADWIND_MQTT_PREFIX sets the prefix of this one. Change it there.', 'error')] if warning else [])
    if not have:
        choice = mp.choose(db, conn)
        return _Prefix(store=choice.prefix, send=[] if choice.warning else [mp.claim_msg(choice.prefix)],    # unreachable: the publisher claims it later
                       notes=[(choice.note, 'error' if choice.warning else 'success')])
    want = (form.get('mqttPrefix') or '').strip().lower()
    if want and want != have:
        if not mp.valid(want):
            return _Prefix(notes=[(f'The prefix did not change. "{want}" has characters that are not lowercase letters, digits or _, or it is '
                                   f'longer than {mp.MAX_LEN}.', 'error')])
        from concurrent.futures import ThreadPoolExecutor
        try:
            with ThreadPoolExecutor(2) as pool:          # side by side: a slow broker keeps the save waiting once, not twice
                new, old = pool.map(lambda p: mp.survey(conn, p), (want, have))
        except ConnectionError as e:
            return _Prefix(notes=[(f'The prefix did not change. Headwind could not ask the broker if a different Headwind uses {want} ({e}).',
                                   'error')])
        if mp.taken(new):
            return _Prefix(notes=[(f'The prefix did not change. A different Headwind on this broker uses {want}. Select a different prefix.', 'error')])
        from services.credentials import instance_id
        theirs = old.instance and old.instance != instance_id()     # left to the Headwind that holds it: its entities are its own
        return _Prefix(store=want, moved=True, send=([] if theirs else mp.removals(old, have)) + [mp.claim_msg(want)],
                       notes=[(f'The prefix is now {want}. Home Assistant removes the entities of {have} and makes them again as sensor.{want}_…. '
                               'Your dashboards, cards and automations need the new entity ids.', 'success')])
    try:
        warning = mp.check(conn, have)
    except ConnectionError:
        return _Prefix()                        # Test connection says why
    if warning and form.get('mqttPrefixTakeOver'):
        return _Prefix(send=[mp.claim_msg(have)], notes=[(f'This Headwind now has the prefix {have}.', 'success')])
    if warning:
        return _Prefix(taken=True, notes=[(warning + ' If that one is this Headwind before it moved (a backup restored on a new server), select '
                                                     '"Take it over" below the prefix and save.', 'error')])
    return _Prefix()


def _mqtt_prefix_form(s):
    """The prefix line on the Home Assistant card."""
    from services import mqtt_prefix as mp
    have, env = (s['mqttPrefix'] if s and 'mqttPrefix' in s.keys() else None), mp.env()
    current = env or have
    return {'env': env, 'stored': have, 'current': current, 'planned': None if current else mp.planned(get_db()),
            'water': mp.water_topic(current) if current else None, 'taken': bool(request.args.get('prefix_taken'))}


def _place_search_form(s):
    """What the Place search card shows ticked: {'mode': 'osm' | 'own' | 'off', 'url': a self-hosted address or ''}."""
    from services import place_search
    v = ((s['placeSearch'] if s and 'placeSearch' in s.keys() else '') or '').strip()
    if v == place_search.OFF:
        return {'mode': 'off', 'url': ''}
    return {'mode': 'own', 'url': v} if v else {'mode': 'osm', 'url': ''}


@bp.route('/features', methods=['POST'])
def save_features():
    """Settings → Features and sports (services/features.py): the request's rider's switches, from the boxes ticked (name=on). An upper switch's parts are
    sent whether it's on or off, so they keep their own setting."""
    from services import features, whose
    rid = whose.rider_id()
    if rid is None:
        return _back('features')
    off = set(features.NAMES) - set(request.form.getlist('on'))
    db = get_db()
    features.save(db, rid, off)
    db.commit()
    try:
        from services.mqtt import push_later            # Home Assistant: a switched-off feature's entities go, one switched on comes back
        push_later()
    except Exception:
        log.warning('Home Assistant update after the feature switches changed failed', exc_info=True)
    eff = features.off(rid)
    flash('Features saved: ' + ('all features are on.' if not eff else ', '.join(features.BY_KEY[n].label for n in features.NAMES if n in eff)
                                + (' is off.' if len(eff) == 1 else ' are off.')), 'success')
    return _back('features')


def _terrain_state(s):
    """The Check climbs card: where heights come from, and the squares on this server (count, size, a download under way: the last
    dem_tiles job, as only one runs at a time)."""
    from services import dem_tiles, downloads, elevation, jobs
    st = dem_tiles.status()
    job = jobs.last(get_db(), 'dem_tiles')
    source = s['terrainSource'] if s and 'terrainSource' in s.keys() and s['terrainSource'] in elevation.SOURCES else elevation.SOURCES[0]
    mode = s['terrainKeep'] if s and 'terrainKeep' in s.keys() and s['terrainKeep'] in (0, 1, 2) else elevation.KEEP_ALL
    recent = s['terrainKeepRecent'] if s and 'terrainKeepRecent' in s.keys() and s['terrainKeepRecent'] else elevation.KEEP_RECENT_DEFAULT
    return {'source': source, 'keep': mode == elevation.KEEP_ALL, 'mode': mode, 'recent': recent, 'recent_max': elevation.KEEP_RECENT_MAX,
            'free': downloads.size_text(st['free']),
            'spare': downloads.size_text(st['spare']), 'short': st['free'] < st['spare'] + dem_tiles.SQUARE_MAX,
            'count': st['count'], 'size': downloads.size_text(st['bytes']) if st['bytes'] else None,
            'sea': st['sea'], 'partial': st['partial'], 'job': job, 'progress': (job or {}).get('progress') or {},
            'running': bool(job and job['state'] in ('queued', 'running')), 'attribution': dem_tiles.ATTRIBUTION}


def _queue_squares(db):
    """Download, in the background, the terrain squares the owner's unchecked activities need (routes/tasks.py _dem_tiles)."""
    from services import jobs, whose
    rid = whose.rider_id()
    if rid is not None and jobs.enqueue(db, 'dem_tiles', {'riderId': rid}):
        flash('The download of the terrain squares for your activities started. This page shows the progress.', 'success')


def _squares_busy(db):
    """A job reading or writing the squares: a download, or a check from them."""
    from services import elevation, jobs
    return jobs.active(db, 'dem_tiles') or (elevation.terrain_source(db) == 'glo30' and jobs.active(db, 'elevation_backfill'))


def _drop_squares(db):
    """Not keeping all the squares any more: delete those here, but for those the latest activities pass through when keeping them
    (elevation.recent_squares), unless a job is using them (a check deletes them itself as it finishes)."""
    from services import dem_tiles, downloads, elevation, whose
    if not dem_tiles.on_disk() or _squares_busy(db):
        return
    rid = whose.rider_id()
    kept = elevation.recent_squares(db, rid) if rid is not None else set()
    gone = dem_tiles.on_disk() - kept
    if not gone:
        return
    freed = dem_tiles.remove(gone)
    n, left = len(gone), len(dem_tiles.on_disk())
    if left:
        recent = elevation.terrain_keep_recent(db)
        flash(f'Deleted {n} terrain square{"s" if n != 1 else ""} ({downloads.size_text(freed)}). Kept {left} for your latest '
              f'{f"{recent} activities" if recent != 1 else "activity"}.', 'success')
    else:
        flash(f'Deleted the {n} terrain square{"s" if n != 1 else ""} on this server ({downloads.size_text(freed)}).', 'success')


@bp.route('/terrain/download', methods=['POST'])
def terrain_download():
    """Download now any squares still missing (the Settings card's button, after a failed or interrupted download)."""
    from services import elevation
    db = get_db()
    row = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
    if not row or not row['elevationCheckOptIn'] or elevation.terrain_source(db) != 'glo30' or not elevation.terrain_keep(db):
        flash('First set Check climbs against the map to on, and keep the terrain on this server.', 'error')
    else:
        _queue_squares(db)
    return _back('terrain-elevation')


@bp.route('/terrain/clear', methods=['POST'])
def terrain_clear():
    """Delete the downloaded squares (services/dem_tiles.clear). Checks needing them download them again."""
    from services import dem_tiles
    if _squares_busy(get_db()):
        flash('A download or a check uses the squares now. Delete them after it finishes.', 'error')
    else:
        n = dem_tiles.clear()
        flash(f'Deleted {n} terrain square{"s" if n != 1 else ""}.', 'success')
    return _back('terrain-elevation')


@bp.route('/address', methods=['POST'])
def save_address():
    """The outside address (services/external_url.py). Blank clears it, and APP_URL is used again."""
    try:
        url = external_url.clean(request.form.get('externalUrl'))
    except ValueError as e:
        flash(f"Headwind cannot use that address: {e}.", 'error')
        return _back('address')
    db = get_db()
    db.execute('INSERT INTO Settings (id, externalUrl) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET externalUrl=excluded.externalUrl', [url or None])
    db.commit()
    if not url:
        flash('Outside address cleared.' + (' Headwind now uses the APP_URL environment variable.' if external_url.get() else ''), 'success')
    elif url.startswith('https://'):
        flash('Outside address saved.', 'success')
    else:
        flash("Outside address saved, but it is not https. The phone apps pair only with https, thus they cannot use it.", 'warning')
    return _back('address')


def _email_form(saved):
    """The Email card's values, as services/mail.config gives them. A password left blank is the saved one."""
    from services import mail
    f = request.form
    security = f.get('smtpSecurity') if f.get('smtpSecurity') in mail.SECURITY else 'starttls'
    port = (f.get('smtpPort') or '').strip()
    if port and (not port.isdigit() or not 0 < int(port) < 65536):
        raise ValueError(f'"{port[:10]}" is not a port number')
    sender = (f.get('smtpFrom') or '').strip()
    if sender and not mail.clean_address(sender):
        raise ValueError(f'"{sender[:80]}" is not an email address to send from')
    return {'host': (f.get('smtpHost') or '').strip(), 'port': int(port) if port else mail.PORTS[security], 'security': security,
            'user': (f.get('smtpUser') or '').strip(), 'password': (f.get('smtpPassword') or '').strip() or saved['password'],
            'sender': sender, 'port_given': bool(port)}


@bp.route('/email', methods=['POST'])
def save_email():
    """The mail server live links are emailed to contacts through (services/mail.py). A password left blank keeps the saved one; a ticked
    "Remove" clears it."""
    from services import mail
    db = get_db()
    try:
        cfg = _email_form(mail.config(db))
    except ValueError as e:
        flash(f'Not saved: {e}.', 'error')
        return _back('email')
    password = None if request.form.get('clear_smtpPassword') else cfg['password']
    db.execute('UPDATE Settings SET smtpHost=?, smtpPort=?, smtpSecurity=?, smtpUser=?, smtpPassword=?, smtpFrom=? WHERE id=1',
               [cfg['host'] or None, cfg['port'] if cfg['port_given'] else None, cfg['security'], cfg['user'] or None,
                vault.seal(password) if password else None, cfg['sender'] or None])
    db.commit()
    why = mail.problem(cfg)
    if cfg['host'] and why:                 # half set up; with no server at all, email is simply off
        flash(f'Email settings saved. {why}', 'warning')
    else:
        flash('Email settings saved.', 'success')
    return _back('email')


@bp.route('/test-email', methods=['POST'])
def test_email():
    """Send one email with the values typed into the card (saved or not), to the address in `smtpTestTo`, else the from address."""
    from services import mail
    try:
        cfg = _email_form(mail.config(get_db()))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    why = mail.problem(cfg)
    if why:
        return jsonify({'error': why}), 400
    to = mail.clean_address(request.form.get('smtpTestTo') or cfg['sender'])
    if not to:
        return jsonify({'error': 'The address for the test is not an email address'}), 400
    err = mail.send(cfg, [mail.message(cfg, to, 'Headwind: a test email',
                                       'This is a test from Headwind. Your contacts will get live tracking links from this address.\n')])[0]
    if err:
        return jsonify({'error': err}), 400
    return jsonify({'ok': True, 'message': f'Sent to {to}. Make sure that it arrived, and not in spam. Then press Save to keep these settings'})


@bp.route('/segment-privacy', methods=['POST'])
def save_segment_privacy():
    """Whether the segments we make, import or keep from a friend start private (services/segment_sources.starts_private). The ones here
    already stay as they are."""
    db = get_db()
    on = 1 if request.form.get('newSegmentsPrivate') == '1' else 0
    db.execute('INSERT INTO Settings (id, newSegmentsPrivate) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET newSegmentsPrivate=excluded.newSegmentsPrivate',
               [on])
    db.commit()
    flash('New segments start private. Your friends do not get a new segment until you share it.' if on else
          'New segments go to your friends, the same as your other segments.', 'success')
    return _back('segment-privacy')


@bp.route('/privacy-zones', methods=['POST'])
def add_privacy_zone():
    """A place whose surroundings are cut from every track that leaves Headwind (services/privacy_zones.py). The place comes as lat and lng
    (the map), or as `place`, typed or pasted."""
    from services import privacy_zones, whose
    lat, lng = request.form.get('lat'), request.form.get('lng')
    if not lat or not lng:
        lat, lng = privacy_zones.parse_place(request.form.get('place'))
    try:
        made = privacy_zones.add(get_db(), whose.rider_id(), request.form.get('name'), lat, lng, request.form.get('radius'))
        flash(f"{made['name']} added. No track data within {privacy_zones.radius_label(made['radius'])} of it leaves Headwind.", 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return _back('privacy')


@bp.route('/privacy-zones/<int:zone_id>', methods=['POST'])
def save_privacy_zone(zone_id):
    from services import privacy_zones, whose
    try:
        made = privacy_zones.update(get_db(), whose.rider_id(), zone_id, name=request.form.get('name'), radius=request.form.get('radius'))
        if made is None:
            abort(404)
        flash(f"{made['name']} saved.", 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return _back('privacy')


@bp.route('/privacy-zones/<int:zone_id>/delete', methods=['POST'])
def delete_privacy_zone(zone_id):
    from services import privacy_zones, whose
    if not privacy_zones.remove(get_db(), whose.rider_id(), zone_id):
        abort(404)
    flash('Privacy zone removed.', 'success')
    return _back('privacy')


@bp.route('/contacts', methods=['POST'])
def add_contact():
    """A person to email each live tracking link to as it starts, and a safety alert to (services/contacts.py)."""
    from services import contacts, whose
    try:
        made = contacts.add(get_db(), whose.rider_id(), request.form.get('name'), request.form.get('email'),
                            live_links=bool(request.form.get('liveLinks')), safety_alerts=bool(request.form.get('safetyAlerts')))
        flash(f"{made['name']} added.", 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return _back('contacts')


@bp.route('/contacts/<int:contact_id>', methods=['POST'])
def save_contact(contact_id):
    from services import contacts, whose
    try:
        made = contacts.update(get_db(), whose.rider_id(), contact_id, name=request.form.get('name'), email=request.form.get('email'),
                               live_links=bool(request.form.get('liveLinks')), safety_alerts=bool(request.form.get('safetyAlerts')))
        if made is None:
            abort(404)
        flash(f"{made['name']} saved.", 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return _back('contacts')


@bp.route('/contacts/safety', methods=['POST'])
def save_safety_after():
    """How long stopped, away from home with a link running, before the contacts ticked for it get a safety alert."""
    from services import contacts, whose
    try:
        minutes = contacts.set_safety_after_min(get_db(), whose.rider_id(), request.form.get('minutes'))
        flash(f'Headwind sends a safety alert after a stop of {minutes} minutes.', 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return _back('contacts')


@bp.route('/contacts/<int:contact_id>/delete', methods=['POST'])
def delete_contact(contact_id):
    from services import contacts, whose
    if not contacts.remove(get_db(), whose.rider_id(), contact_id):
        abort(404)
    flash('Contact removed.', 'success')
    return _back('contacts')


@bp.route('/test-ai', methods=['POST'])
def test_ai():
    """Try the AI credentials currently typed into the form (saved or not) with a one-word request."""
    import time
    from services.ai import make_chat
    f = request.form
    saved = query_db('SELECT openaiKey, claudeKey FROM Settings WHERE id=1', one=True)

    def key(col):     # a key left blank in the form means "the one already saved"
        typed = (f.get(col) or '').strip()
        return typed if typed not in ('', 'None') else ((saved[col] if saved else '') or '')
    try:
        chat = make_chat(f.get('aiProvider') or 'openai', key('openaiKey'), f.get('openaiModel'),
                         key('claudeKey'), f.get('claudeModel'),
                         (f.get('ollamaUrl') or '').strip(), (f.get('ollamaModel') or '').strip(), timeout=60)
        if chat is None:
            return jsonify({'error': 'No API key entered'}), 400
        t0 = time.time()
        chat([{'role': 'user', 'content': 'Reply with OK'}], max_tokens=5)
        return jsonify({'ok': True, 'model': chat.model, 'ms': int((time.time() - t0) * 1000)})
    except Exception as e:
        return jsonify({'error': str(getattr(e, 'message', None) or e)[:200]}), 400


@bp.route('/test-mqtt', methods=['POST'])
def test_mqtt():
    """Connect to the broker with the values typed into the form (saved or not), and read who uses the prefix this Headwind has or would have
    (services/mqtt_prefix.py): publishes nothing."""
    import paho.mqtt.client as mqtt
    from services import mqtt_prefix
    f = request.form
    host = (f.get('mqttHost') or '').strip()
    if not host or host == 'None':
        return jsonify({'error': 'No broker host entered'}), 400
    tls = bool(f.get('mqttTls'))
    ca_file = (f.get('mqttCaFile') or '').strip()
    try:
        port = int(f.get('mqttPort') or (8883 if tls else 1883))
    except ValueError:
        return jsonify({'error': 'Port must be a number'}), 400
    if tls and ca_file and not os.path.isfile(ca_file):
        return jsonify({'error': f'There is no CA file at {ca_file} on this server'}), 400
    user = (f.get('mqttUser') or '').strip()
    pw = (f.get('mqttPassword') or '').strip()
    if user == 'None':
        user = ''
    if pw == 'None':
        pw = ''
    if user and not pw:
        saved = query_db('SELECT mqttPassword FROM Settings WHERE id=1', one=True)
        pw = (saved['mqttPassword'] if saved else '') or ''
    result = {}
    try:
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=mqtt_prefix.client_id('test'))
        except AttributeError:  # paho < 2
            client = mqtt.Client(client_id=mqtt_prefix.client_id('test'))
        if user:
            client.username_pw_set(user, pw)
        if tls:
            client.tls_set(ca_certs=ca_file or None)
        def on_connect(c, u, flags, rc, *a):
            result['rc'] = getattr(rc, 'value', rc)
        client.on_connect = on_connect
        client.connect(host, port, keepalive=10)
        client.loop_start()
        for _ in range(50):
            if 'rc' in result:
                break
            time.sleep(0.1)
        client.loop_stop()
        client.disconnect()
    except ssl.SSLCertVerificationError as e:
        log.warning('MQTT test connection: certificate not verified', exc_info=True)
        return jsonify({'error': f"Headwind could not verify the certificate of the broker ({e.verify_message}). For a self-signed certificate, "
                                 "give the CA file that signed it."}), 400
    except ssl.SSLError:
        log.warning('MQTT test connection: TLS failed', exc_info=True)
        return jsonify({'error': 'The TLS connection failed. Make sure that the broker uses TLS on that port.'}), 400
    except Exception as e:
        log.warning('MQTT test connection failed', exc_info=True)
        return jsonify({'error': str(e)[:200]}), 400
    if 'rc' not in result:
        return jsonify({'error': 'The broker did not reply'}), 400
    if result['rc'] != 0:
        return jsonify({'error': 'The broker refused the login. Check the username and password.'}), 400
    message, warning = _prefix_test((host, port, {'username': user, 'password': pw} if user else None,
                                     {'ca_certs': ca_file or None} if tls else None), f.get('mqttPrefix'))
    return jsonify({'ok': True, 'message': message, 'warning': warning})


def _prefix_test(conn, typed):
    """(what Test connection says about the prefix, whether it's a warning): the one typed in when it differs from the saved one, else the one
    in force, else the one Save would choose."""
    from services import mqtt_prefix as mp
    from services.credentials import instance_id
    db = get_db()
    have = mp.env() or mp.stored(db)
    typed = (typed or '').strip().lower()
    p = typed if typed and typed != have and not mp.env() else have
    new = not have or p != have
    if not p:
        p = mp.from_name(mp.owner_name(db)) or None
        if not p:
            return 'Connected to the broker. Press Save to keep it.', False
    try:
        s = mp.survey(conn, p, role='test')
    except ConnectionError as e:
        return f'Connected, but Headwind could not read the prefix {p} from the broker ({e}).', True
    if new and mp.taken(s):
        return (f'Connected. A different Headwind on this broker uses {p}. '
                + ('Save will add a short ending to it.' if not have else 'Select a different prefix.')), True
    if not new and s.instance and s.instance != instance_id():
        return f'Connected. {mp.advice(p)}', True
    if not have:
        return f'Connected. Press Save to keep it: the Home Assistant entities will be sensor.{p}_….', False
    return f'Connected to the broker. No other Headwind uses the prefix {p}. Press Save to keep it.', False


def release_channel(s=None):
    """The channel the update check follows (services/update_check.channel): Settings.releaseChannel, or else the running build's own."""
    from services import update_check
    if s is None:
        s = query_db('SELECT * FROM Settings WHERE id=1', one=True)
    return update_check.channel(s)


def _update_state():
    """The update check's last answer for the This server card: the UpdateCheck row, how long ago and what it said."""
    from services import demo, tasks, update_check
    st = update_check.state(get_db())
    if demo.enabled():
        return {**st, 'off': 1, 'ago': None, 'checkedAt': None, 'line': 'The demo never asks GitHub for a newer version.'}
    return {**st, 'ago': tasks._ago(st['checkedAt']), 'line': update_check.describe(st) if st['checkedAt'] else
            ('Not checked yet. The daily check runs some minutes after Headwind starts.' if not st['off'] else 'Not checked yet.')}


@bp.route('/version-check')
def version_check():
    """Check for update: what the chosen channel offers now (services/update_check.check), kept for the notice at the top of the page as
    the daily check's answer is. Before 0.7.37 this asked Docker Hub when upstream's old image was last pushed."""
    from services import update_check
    db = get_db()
    res = update_check.run(db)
    return jsonify(res), 502 if res['error'] else 200


@bp.route('/update-check', methods=['POST'])
def update_check_switch():
    """Settings → Updates → Check every day: the background check on or off (UpdateCheck.off). Off, no notice shows either."""
    from services import update_check
    on = bool(request.form.get('on'))
    update_check.set_off(get_db(), not on)
    flash('Headwind checks for a new version one time each day.' if on else
          "Headwind does not check for a new version automatically. You can still press Check for update.", 'success')
    return _back('update-check')


@bp.route('/update-dismiss', methods=['POST'])
def update_dismiss():
    """Not now on the notice at the top of the page: no notice for this version again, but one for anything newer."""
    from services import update_check
    latest = (request.form.get('latest') or '').strip()[:64]
    if latest:
        update_check.dismiss(get_db(), latest)
    nxt = request.form.get('next') or ''
    return redirect(nxt if nxt.startswith('/') and not nxt.startswith('//') and '\\' not in nxt else '/')


@bp.route('/release-channel', methods=['POST'])
def save_release_channel():
    """Settings.releaseChannel: which releases the update check tells you about. Blank goes back to the running build's own. The last answer
    was about the old channel, so it's dropped and the check asks again (in the background: the page needn't wait on GitHub)."""
    from services import update_check, versions
    chosen = request.form.get('releaseChannel') or None
    if chosen is not None and chosen not in versions.CHANNELS:
        chosen = None
    db = get_db()
    db.execute('INSERT INTO Settings (id, releaseChannel) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET releaseChannel=excluded.releaseChannel',
               [chosen])
    db.commit()
    update_check.forget(db)
    if not update_check.state(db)['off']:
        update_check.WAKE.set()
    channel = release_channel()
    tag = versions.IMAGE_TAG[channel]
    flash(f'The update check now uses the {channel} {"builds" if channel == "dev" else "releases"}. To run them, use the image tag :{tag}.',
          'success')
    return _back('release-channel')


@bp.route('/calorie-adjust', methods=['POST'])
def calorie_adjust():
    """Save the global calorie-burn adjustment (percent shaved off every burn estimate as it is pulled in).
    Applies to new data only; 'apply to history' (below) brings stored figures under it."""
    from database import get_db
    from services import calorie_adjust
    data = request.get_json(silent=True) or request.form
    try:
        raw = float(str(data.get('pct', '')).strip())
    except ValueError:
        return jsonify({'error': 'enter a number from 0 to %d' % calorie_adjust.MAX_PCT}), 400
    if not (0 <= raw <= calorie_adjust.MAX_PCT):
        return jsonify({'error': 'enter a number from 0 to %d' % calorie_adjust.MAX_PCT}), 400
    db = get_db()
    db.execute('UPDATE Settings SET calorieAdjustPct=? WHERE id=1', [round(raw, 1)])
    db.commit()
    return jsonify({'ok': True, 'pct': round(raw, 1)})


@bp.route('/calorie-adjust/apply-history', methods=['POST'])
def calorie_adjust_history():
    """Re-apply the current percentage to stored history (own rides, walks/runs and Garmin daily totals).
    Reversible: the unadjusted figure is kept alongside, and running this again with a different percentage recomputes from it."""
    from services import calorie_adjust
    touched = calorie_adjust.reapply_all(include_unrecorded=True)
    try:
        from services import mqtt
        mqtt.push_later()
    except Exception:
        log.warning('Home Assistant update after reapplying calorie adjustments failed', exc_info=True)
    return jsonify({'ok': True, 'pct': calorie_adjust.get_pct(), 'touched': touched})


@bp.route('/password', methods=['POST'])
def change_password():
    """Saved hashed in .admin_login only, never in .env: the environment's APP_PASSWORD stays the operator's way back in."""
    current_pw  = request.form.get('currentPassword', '')
    from services import credentials, security_log, sessions, signin_limit
    new_username = credentials.clean_username(request.form.get('newUsername'))
    new_pw      = request.form.get('newPassword', '')            # as typed, spaces too: sign-in compares it so
    confirm_pw  = request.form.get('confirmPassword', '')

    db, who = get_db(), signin_limit.who()
    if signin_limit.locked(db, who):
        flash(signin_limit.MESSAGE + '.', 'error')
        return _back('login')
    if not credentials.check_password(current_pw):
        signin_limit.failed(db, who)
        security_log.event('password refused', 'to change the login')
        flash('Current password is incorrect.', 'error')
        return _back('login')

    if new_pw and new_pw != confirm_pw:
        flash('New passwords do not match.', 'error')
        return _back('login')
    problem = credentials.password_problem(new_pw, new_username or credentials.admin_login().username) if new_pw else None
    if new_pw and new_pw == current_pw:
        problem = 'The new password is the same as the current one. Choose a different one.'
    if problem:
        flash(problem, 'error')
        return _back('login')

    try:
        credentials.save_login(new_username, new_pw)
    except OSError:
        log.exception('Could not save the login')
        flash("Headwind could not save the new login, because it cannot write to its data folder.", 'error')
        return _back('login')

    db.execute('DELETE FROM WebSession')
    sessions.start(db)                           # keep this browser signed in, with a new id; every other one is out
    security_log.event('login changed', 'the password' if new_pw else 'the username', ok=True)
    flash('Login details updated. Headwind signed out all other browsers.', 'success')
    return signin_limit.remember(_back('login'))


@bp.route('/sessions/end', methods=['POST'])
def end_sessions():
    """Sign out one other browser (id), or all of them."""
    from services import security_log, sessions
    db = get_db()
    refused = sessions.reauth(db, request.form.get('password'))
    if refused:
        flash(refused, 'error')
        return _back('browsers')
    n = sessions.end_others(db, request.form.get('id', type=int))
    security_log.event('browsers signed out', str(n), ok=True)
    flash(f"Headwind signed out {n} browser{'s' if n != 1 else ''}.", 'success')
    return _back('browsers')


# ── The second step at sign-in (services/totp.py) ──

def _second_step_page(secret, error=None):
    from services import credentials, qr, totp
    return render_template('settings/second_step.html', page=settings_pages.BY_SLUG['address'], secret=secret, error=error,
                           qr=qr.data_url(totp.uri(secret, credentials.admin_login().username)))


def _recovery_page():
    """New recovery codes, saved as hashes and shown this once."""
    from services import totp
    codes = totp.new_recovery_codes()
    return codes, [totp.recovery_hash(c) for c in codes]


@bp.route('/second-step/start', methods=['POST'])
def second_step_start():
    from services import credentials, sessions, totp
    refused = sessions.reauth(get_db(), request.form.get('password'))
    if refused or credentials.admin_login().totp:
        if refused:
            flash(refused, 'error')
        return _back('second-step')
    secret = totp.new_secret()
    session['new_second_step'] = vault.seal(secret)      # nothing is on until a code from the app proves that it has the secret
    return _second_step_page(secret)


@bp.route('/second-step/confirm', methods=['POST'])
def second_step_confirm():
    from services import credentials, security_log, sessions, totp
    db = get_db()
    sealed = session.get('new_second_step')
    secret = vault.unseal(sealed) if sealed else None
    if not secret or not sessions.fresh(db):
        flash('That took too long. Start again.', 'error')
        return _back('second-step')
    step = totp.matching_step(secret, request.form.get('code'))
    if step is None or not totp.use_once(db, f'step:{step}'):
        return _second_step_page(secret, 'The code is not correct. Make sure that the clock of your phone is correct, and type the next code.')
    codes, hashes = _recovery_page()
    try:
        credentials.set_second_step(secret, hashes)
    except OSError:
        log.exception('Could not save the second step')
        flash('Headwind could not save this, because it cannot write to its data folder.', 'error')
        return _back('second-step')
    session.pop('new_second_step', None)
    session['av'] = credentials.auth_version()
    sessions.end_others(db)
    security_log.event('second step turned on', ok=True)
    return render_template('settings/recovery_codes.html', page=settings_pages.BY_SLUG['address'], codes=codes, first=True)


@bp.route('/second-step/codes', methods=['POST'])
def second_step_codes():
    """Ten new recovery codes. The old ones stop working."""
    from services import credentials, security_log, sessions
    refused = sessions.reauth(get_db(), request.form.get('password'))
    secret, _ = credentials.second_step()
    if refused or not secret:
        flash(refused or 'The sign-in with a code is off.', 'error')
        return _back('second-step')
    codes, hashes = _recovery_page()
    credentials.set_second_step(secret, hashes)
    security_log.event('new recovery codes', ok=True)
    return render_template('settings/recovery_codes.html', page=settings_pages.BY_SLUG['address'], codes=codes, first=False)


@bp.route('/second-step/off', methods=['POST'])
def second_step_off():
    from services import credentials, security_log, sessions
    refused = sessions.reauth(get_db(), request.form.get('password'))
    if refused:
        flash(refused, 'error')
        return _back('second-step')
    credentials.set_second_step(None)
    security_log.event('second step turned off', ok=True)
    flash('Headwind now asks only for your password at sign-in.', 'success')
    return _back('second-step')


@bp.route('/maps', methods=['POST'])
def save_map_keys():
    """The optional map keys (services/map_tiles.py). A key left blank keeps the saved one; a ticked "Remove" clears it. Each key, typed or
    already saved, is tried with its provider, and a typed one it refuses isn't saved: it would put a map that never loads in every picker."""
    from services import map_tiles
    saved = map_tiles.keys(get_db())
    said = False
    for name, col in map_tiles.KEYS.items():
        typed = request.form.get(col, '').strip()
        if request.form.get(f'clear_{name}'):
            _update(get_db(), **{col: None})
            get_db().commit()
            flash(f'{map_tiles.label(name)} key removed.', 'card:success')
            said = True
            continue
        if not (typed or saved[name]):
            continue
        works, message = map_tiles.check(name, typed or saved[name])
        if typed and works is not False:
            _update(get_db(), **{col: vault.seal(typed)})
            get_db().commit()
            message = f'Saved. {message}'
        elif typed:
            message = f"Not saved{', thus Headwind keeps your old key' if saved[name] else ''}. {message}"
        flash(message, {True: 'card:success', False: 'card:error', None: 'card:warning'}[works])
        said = True
    if not said:
        flash('No map keys to save.', 'card:warning')
    return _back('maps')


@bp.route('/place-search', methods=['POST'])
def save_place_search():
    """Where a typed place name is looked up (services/place_search.py): OpenStreetMap's Nominatim, one of your own, or nowhere."""
    from services import place_search
    mode = request.form.get('placeSearch')
    if mode == 'own':
        try:
            value = place_search.clean(request.form.get('placeSearchUrl'))
        except ValueError as e:
            flash(f"Headwind cannot use that address: {e}.", 'error')
            return _back('place-search')
        if not value:
            flash('Give the address of your Nominatim, or select a different option.', 'error')
            return _back('place-search')
    else:
        value = place_search.OFF if mode == 'off' else None
    db = get_db()
    db.execute('INSERT INTO Settings (id, placeSearch) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET placeSearch=excluded.placeSearch', [value])
    db.commit()
    flash('Place names are off. Headwind does not look them up.' if mode == 'off' else 'Place search saved.', 'success')
    return _back('place-search')


def _ntfy_form(saved):
    """The Notifications card's values: {'url', 'token'}, a token left blank keeping the saved one. Raises ValueError with the reason."""
    from services import notify
    return {'url': notify.clean_url(request.form.get('ntfyUrl')),
            'token': (request.form.get('ntfyToken') or '').strip() or saved['token']}


@bp.route('/ntfy', methods=['POST'])
def save_ntfy():
    """Where notifications go through ntfy (services/notify.py): a topic's address, blank for none, and an access token for a server whose
    topics need one. A token left blank keeps the saved one; a ticked "Remove" clears it."""
    from services import notify
    try:
        cfg = _ntfy_form(notify.config())
    except ValueError as e:
        flash(f"Not saved. Headwind cannot use that address: {e}.", 'error')
        return _back('ntfy')
    token = None if request.form.get('clear_ntfyToken') else cfg['token']
    db = get_db()
    db.execute('INSERT INTO Settings (id, ntfyUrl, ntfyToken) VALUES (1, ?, ?) '
               'ON CONFLICT(id) DO UPDATE SET ntfyUrl=excluded.ntfyUrl, ntfyToken=excluded.ntfyToken',
               [cfg['url'] or None, vault.seal(token) if token else None])
    db.commit()
    flash('Notifications now go to your ntfy topic.' if cfg['url'] else 'Headwind now sends nothing through ntfy.', 'success')
    return _back('ntfy')


@bp.route('/test-ntfy', methods=['POST'])
def test_ntfy():
    """Send one notification to the topic typed into the card (saved or not)."""
    from services import notify
    try:
        cfg = _ntfy_form(notify.config())
    except ValueError as e:
        return jsonify({'error': f"Headwind cannot use that address: {e}"}), 400
    if not cfg['url']:
        return jsonify({'error': 'Give the address of your topic first'}), 400
    base = external_url.get()
    err = notify.send(cfg['url'], cfg['token'], 'Headwind: a test notification',
                      'This is a test from Headwind. You will get news about goals, gear and challenges here.',
                      base + settings_pages.path('ntfy') if base else None)
    if err:
        return jsonify({'error': err[0].upper() + err[1:]}), 400
    return jsonify({'ok': True, 'message': 'Sent. Make sure that it arrived, then press Save to keep it'})


def _db_path():
    p = current_app.config.get('DATABASE') or os.environ.get('DATABASE_URL', '')
    return p.replace('sqlite:///', '')


def _avatar_dir():
    return os.environ.get('AVATAR_DIR') or os.path.join(current_app.root_path, 'static', 'avatars')


def _validate_db(path):
    """Open a SQLite file and return (tables set, rider_count) or raise."""
    conn = sqlite3.connect(path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    rider_count = conn.execute('SELECT COUNT(*) FROM Rider').fetchone()[0] if 'Rider' in tables else 0
    conn.close()
    return tables, rider_count


@bp.route('/backup/export', methods=['POST'])
def backup_export():
    """Start making the whole database and its photos into one zip (services/backup.build), in the background (services/downloads.py):
    on a big database it takes minutes, longer than a proxy waits. The card, and the pill on every page, offer the download when it's ready.
    `secrets` adds the key the saved keys and passwords are encrypted with (services/vault.py), so a restore on another server keeps them:
    and so does anyone else who gets the zip. The key goes only inside the zip, so it's deleted with it. `originals` adds the file each
    activity came in (services/originals.py)."""
    from services import backup
    db = _db_path()
    if not db or not Path(db).exists():
        flash('Database file not found.', 'error')
        return _back('backup')
    from services import security_log, sessions
    key = vault.key_path() if request.form.get('secrets') else None
    if key:
        refused = sessions.reauth(get_db(), request.form.get('password'))
        if refused:
            flash(f'Headwind did not start the backup. {refused}', 'error')
            return _back('backup')
        security_log.event('backup with the secrets key', ok=True)
    started = backup.start(db, _avatar_dir(), key=key, originals=bool(request.form.get('originals')))
    if not started:
        flash('Headwind is already making a backup. You can download it here when it is ready.', 'error')
    return _back('backup')


@bp.route('/backup/status')
def backup_status():
    from services import backup, downloads
    return jsonify(downloads.status(backup.KIND))


@bp.route('/backup/download/<name>')
def backup_download(name):
    """The finished backup, by the name its job gave it: never a path from the request."""
    from services import backup, downloads
    made = downloads.ready(backup.KIND)
    if not made:
        flash('Headwind no longer has that backup. Make a new one.', 'error')
        return _back('backup')
    if name != made[1]:
        abort(404)
    downloads.dismiss(backup.KIND)                  # fetched: the pill's notice has done its job
    return send_file(made[0], mimetype='application/zip', as_attachment=True, download_name=made[1])


@bp.route('/backup/delete', methods=['POST'])
def backup_delete():
    from services import backup, downloads
    downloads.discard(backup.KIND)
    return _back('backup')


@bp.route('/backup/tokens', methods=['POST'])
def backup_token_create():
    """A token for a script that fetches backups (services/backup_tokens.py), in the answer and never again."""
    from services import backup_tokens, security_log, sessions
    refused = sessions.reauth(get_db(), request.form.get('password'))
    if refused:
        return jsonify(error=refused, need_password=True), 403
    resp = jsonify(token=backup_tokens.create(get_db(), request.form.get('name')))
    security_log.event('backup token made', ok=True)
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@bp.route('/backup/tokens/<int:token_id>/revoke', methods=['POST'])
def backup_token_revoke(token_id):
    from services import backup_tokens
    backup_tokens.revoke(get_db(), token_id)
    from services import security_log
    security_log.event('backup token revoked', ok=True)
    flash('Token revoked. A script that uses it can no longer download backups.', 'success')
    return _back('backup-tokens')


@bp.route('/originals', methods=['POST'])
def originals_setting():
    """Keep the file each activity came in, or not (services/originals.py). Turning it off keeps the ones already kept, until Delete them."""
    from services import originals
    db = get_db()
    on = '1' in request.form.getlist('keep')            # the box ticked, after the hidden 0 that stands for it unticked
    originals.set_enabled(db, on)
    db.commit()
    flash('Headwind now keeps the original file of each new activity.' if on else 'Headwind now does not keep the original files of new activities. The files that it has stay '
          'until you delete them.', 'success')
    return _back('originals')


@bp.route('/originals/delete', methods=['POST'])
def originals_delete():
    from services import originals
    n = originals.delete_all(get_db())
    flash(f"Deleted {n:,} original file{'' if n == 1 else 's'}. The activities did not change.", 'success')
    return _back('originals')


def _export_extras(got):
    """What the activities export's boxes add, for the card: {'originals': (how many, size in words) or None, 'photos': likewise}."""
    from services import downloads
    return {k: (n, downloads.size_text(b)) if n else None for k, (n, b) in got.items()}


@bp.route('/activities/export', methods=['POST'])
def activities_export():
    """Start a zip of every one of the owner's activities as files (services/activity_export: GPX, TCX and activities.csv), in the background
    as the backup is, for another app or to keep: the backup goes back only into a Headwind. Its boxes add the kept original files and the
    photos."""
    from services import activity_export, downloads, whose
    name = f'headwind-activities-{datetime.now():%Y-%m-%d}.zip'
    args = {'rider': whose.rider_id(), 'originals': bool(request.form.get('originals')), 'photos': bool(request.form.get('photos'))}
    if not downloads.start(activity_export.KIND, 'Activities export', args, name, settings_pages.path('export-activities'),
                           url_for('settings.activities_export_download', name=name), notify=True):
        flash('Headwind is already exporting the activities. You can download the zip here when it is ready.', 'error')
    return _back('export-activities')


@bp.route('/activities/export/status')
def activities_export_status():
    from services import activity_export, downloads
    return jsonify(downloads.status(activity_export.KIND))


@bp.route('/activities/export/download/<name>')
def activities_export_download(name):
    """The finished zip, by the name its job gave it: never a path from the request."""
    from services import activity_export, downloads
    made = downloads.ready(activity_export.KIND)
    if not made:
        flash('Headwind no longer has that export. Make a new one.', 'error')
        return _back('export-activities')
    if name != made[1]:
        abort(404)
    downloads.dismiss(activity_export.KIND)
    return send_file(made[0], mimetype='application/zip', as_attachment=True, download_name=made[1])


@bp.route('/activities/export/delete', methods=['POST'])
def activities_export_delete():
    from services import activity_export, downloads
    downloads.discard(activity_export.KIND)
    return _back('export-activities')


@bp.route('/backup/import', methods=['POST'])
def backup_import():
    f = request.files.get('backup')
    if not f or not f.filename:
        flash('No file selected.', 'error')
        return _back('restore')

    from services import backup, security_log, sessions
    refused = sessions.reauth(get_db(), request.form.get('password'))      # a backup brings its own sign-in, phones and friends
    if refused:
        flash(f'Headwind did not restore the backup. {refused}', 'error')
        return _back('restore')
    security_log.event('backup restored', 'started', ok=True)
    tmp_dir = None
    try:
        tmp_dir, tmp_db, assets = backup.stage_upload(f)
        backup.validate(tmp_db)
        backup.prepare(tmp_db)   # migrate + smoke-test the staged copy before anything live changes
        backup.apply(_db_path(), tmp_db, assets, _avatar_dir())
        migrate_db()   # an older backup may predate current columns/tables
        note = backup.secrets_note(assets.get('secrets_key'))
    except backup.BackupError as e:
        log.warning('Restore refused: %s', e)
        flash(str(e), 'error')
        return _back('restore')
    except Exception:
        log.exception('Restore failed')
        flash(logs.failed('Restore failed'), 'error')
        return _back('restore')
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    flash('Backup restored. Headwind saved the previous database as .pre-restore.', 'success')
    if note:
        flash(note, 'error')
    return _back('restore')
