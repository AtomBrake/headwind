import logging
import os
import shutil
import sqlite3
import ssl
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from database import get_db, migrate_db, query_db
from services import external_url, logs, vault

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


@bp.route('/', methods=['GET', 'POST'])
def index():
    db = get_db()

    if request.method == 'POST':
        periods_changed = False
        # NULL columns render as the text 'None' in hidden form fields — never store that
        form = {k: ('' if v == 'None' else v) for k, v in request.form.items()}
        current      = query_db('SELECT * FROM Settings WHERE id=1', one=True)
        _kept = lambda col: (current[col] if current and current[col] != 'None' else None)

        def field(name, default=''):
            """Posted value if this form has the field; otherwise what is already saved. Each card on the page is
            its own form, so saving one must never blank the settings that live in another."""
            if name in form:
                return form[name]
            v = current[name] if current and current[name] is not None else default
            return '' if v == 'None' else str(v)

        provider     = field('aiProvider', 'openai') or 'openai'
        openai_key   = form.get('openaiKey', '').strip()
        openai_model = field('openaiModel', 'gpt-4o') or 'gpt-4o'
        claude_key   = form.get('claudeKey', '').strip()
        claude_model = field('claudeModel', CLAUDE_MODELS[0]) or CLAUDE_MODELS[0]
        ollama_url   = (field('ollamaUrl', 'http://localhost:11434') or 'http://localhost:11434').strip()
        ollama_model = (field('ollamaModel', 'llama3.2') or 'llama3.2').strip()
        units        = field('units', 'imperial')
        if units not in ('imperial', 'metric'):
            units = 'imperial'
        kept_key     = _kept('openaiKey')
        kept_claude  = _kept('claudeKey')
        kept_mqtt_pw = _kept('mqttPassword')

        mqtt_host     = field('mqttHost').strip()
        mqtt_default  = '8883' if form.get('mqttTls') else '1883'     # a blank port: MQTT's usual one, over TLS or not
        mqtt_port     = (field('mqttPort', mqtt_default) or mqtt_default).strip()
        mqtt_user     = field('mqttUser').strip()
        mqtt_password = form.get('mqttPassword', '').strip()
        garmin_sync_hours_raw = (field('garminSyncHours', '0.5') or '0.5').strip()
        try:
            garmin_sync_hours = float(garmin_sync_hours_raw)
            if garmin_sync_hours < 0.25:
                garmin_sync_hours = 0.5
        except ValueError:
            garmin_sync_hours = 0.5
        garmin_sync_mode = field('garminSyncMode', 'health')
        if garmin_sync_mode not in ('health', 'full'):
            garmin_sync_mode = 'health'
        from services import mqtt as _mqtt
        card_tls = ('mqttCaFile' in form)
        new_conn = _mqtt.connection({
            'mqttHost': mqtt_host, 'mqttPort': int(mqtt_port) if mqtt_port.isdigit() else int(mqtt_default), 'mqttUser': mqtt_user,
            'mqttPassword': mqtt_password or kept_mqtt_pw,
            'mqttTls': (1 if form.get('mqttTls') else 0) if card_tls else (current['mqttTls'] if current else 0),
            'mqttCaFile': form['mqttCaFile'].strip() if card_tls else (current['mqttCaFile'] if current else None)})
        prefix = _prefix_on_save(db, form, new_conn)       # asks the broker before anything is written, so no write is held while it answers

        db.execute('''
            INSERT INTO Settings (id, aiProvider, openaiKey, openaiModel, claudeKey, claudeModel, ollamaUrl, ollamaModel,
                                  mqttHost, mqttPort, mqttUser, mqttPassword,
                                  garminSyncHours, garminSyncMode, units)
            VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                aiProvider=excluded.aiProvider,
                openaiKey=excluded.openaiKey,
                openaiModel=excluded.openaiModel,
                claudeKey=excluded.claudeKey,
                claudeModel=excluded.claudeModel,
                ollamaUrl=excluded.ollamaUrl,
                ollamaModel=excluded.ollamaModel,
                mqttHost=excluded.mqttHost,
                mqttPort=excluded.mqttPort,
                mqttUser=excluded.mqttUser,
                mqttPassword=excluded.mqttPassword,
                garminSyncHours=excluded.garminSyncHours,
                garminSyncMode=excluded.garminSyncMode,
                units=excluded.units
        ''', [
            provider,
            vault.seal(openai_key if openai_key else kept_key),
            openai_model,
            vault.seal(claude_key if claude_key else kept_claude),
            claude_model,
            ollama_url,
            ollama_model,
            mqtt_host,
            int(mqtt_port) if mqtt_port.isdigit() else int(mqtt_default),
            mqtt_user,
            vault.seal(mqtt_password if mqtt_password else kept_mqtt_pw),
            garmin_sync_hours,
            garmin_sync_mode,
            units,
        ])
        if 'mqttCaFile' in form:                        # the MQTT card, the only form with it: an unticked TLS box posts nothing
            ca_file = form['mqttCaFile'].strip()
            db.execute('UPDATE Settings SET mqttTls=?, mqttCaFile=? WHERE id=1', [1 if form.get('mqttTls') else 0, ca_file or None])
            if form.get('mqttTls') and ca_file and not os.path.isfile(ca_file):
                flash(f'There is no CA file at {ca_file} on this server, so the broker connection will fail until there is.', 'error')
        if prefix.store:
            db.execute('UPDATE Settings SET mqttPrefix=? WHERE id=1', [prefix.store])
        if form.get('appearance') in APPEARANCES:       # anything else keeps what is saved
            db.execute('UPDATE Settings SET appearance=? WHERE id=1', [form['appearance']])
        if form.get('tempUnit') in ('C', 'F'):          # services/units.TEMP_UNITS; anything else keeps what is saved
            db.execute('UPDATE Settings SET tempUnit=? WHERE id=1', [form['tempUnit']])
        if 'elevationCheckOptInShown' in form:
            db.execute('UPDATE Settings SET elevationCheckOptIn=? WHERE id=1', [1 if form.get('elevationCheckOptIn') else 0])
            from services import elevation
            if form.get('terrainSource') in elevation.SOURCES:
                db.execute('UPDATE Settings SET terrainSource=? WHERE id=1', [form['terrainSource']])
            cols = current.keys() if current else ()
            was_mode = current['terrainKeep'] if 'terrainKeep' in cols else elevation.KEEP_ALL
            was_recent = current['terrainKeepRecent'] if 'terrainKeepRecent' in cols else elevation.KEEP_RECENT_DEFAULT
            mode = int(form['terrainKeep']) if form.get('terrainKeep') in ('0', '1', '2') else was_mode
            recent = was_recent
            if mode == elevation.KEEP_RECENT and form.get('terrainKeepRecent', '').strip().isdigit():
                recent = min(max(int(form['terrainKeepRecent']), 1), elevation.KEEP_RECENT_MAX)
            db.execute('UPDATE Settings SET terrainKeep=?, terrainKeepRecent=? WHERE id=1', [mode, recent])
            was_kept = was_mode not in (elevation.KEEP_NONE, elevation.KEEP_RECENT)
            keep = mode not in (elevation.KEEP_NONE, elevation.KEEP_RECENT)
            was_on = bool(current and current['elevationCheckOptIn'] and 'terrainSource' in cols and current['terrainSource'] == 'glo30')
            now_on = bool(form.get('elevationCheckOptIn')) and form.get('terrainSource') == 'glo30'
            fetch_squares = now_on and keep and not (was_on and was_kept)     # just turned on, or just chosen to keep them
            # no longer all kept, or fewer: those here go now, but for the latest activities' when keeping those
            drop_squares = not keep and (mode, recent) != (was_mode, was_recent)
        if 'favouritesShown' in form:                   # the Display card, the only form with it: no box ticked posts no favourite
            from services import favourites
            favourites.save(db, request.form.getlist('favourite'))
        if 'periodsShown' in form:                      # the Display card: this week and this month, the rider's own (services/periods)
            from services import periods, whose
            rid = whose.rider_id()
            if rid is not None:
                before = periods.prefs(rid, db)
                periods.save(db, rid, form.get('periodMode'), form.get('weekStart'))
                periods_changed = periods.prefs(rid, db) != before
        if 'timeZone' in form:                          # blank = the server's zone
            from services import tz
            zone = form['timeZone'].strip()
            db.execute('UPDATE Settings SET timeZone=? WHERE id=1', [zone if tz.valid(zone) else None])
            tz.forget()
        db.commit()
        if 'elevationCheckOptInShown' in form and fetch_squares:
            _queue_squares(db)
        if 'elevationCheckOptInShown' in form and drop_squares:
            _drop_squares(db)
        if 'elevationCheckOptInShown' in form and now_on and not keep and not (was_on and (mode, recent) == (was_mode, was_recent)):
            flash('Check on the Import page downloads each terrain square as it needs it, and deletes it once its activities are checked'
                  + (f', keeping those your latest {recent} activit{"ies" if recent != 1 else "y"} pass through.'
                     if mode == elevation.KEEP_RECENT else '.'), 'success')
        if current and (current['units'] or 'imperial') != units:     # the "looks wrong" reasons are stored as text: re-word them in the new units
            from flask import g
            from services import sanity
            g.units = units
            sanity.scan_all(db)
        if prefix.store:
            from services import mqtt_prefix
            mqtt_prefix.forget()
        if prefix.send:
            try:
                _mqtt._broker_send(prefix.send, *new_conn)
            except Exception as e:
                log.warning('Sending the MQTT prefix changes failed', exc_info=True)
                flash(f'The broker could not be reached to {"move the entities" if prefix.moved else "claim the prefix"} ({e}). '
                      f'{"Press Save again once it can be, or the old entities stay in Home Assistant." if prefix.moved else ""}', 'error')
        if periods_changed or prefix.moved:             # the Home Assistant sensors' week totals and names follow it; a new prefix needs them all
            _mqtt.push_later()                          # the worker's, so the page needn't wait for every sensor to be worked out
        flash('Settings saved.', 'success')
        for note, kind in prefix.notes:
            flash(note, kind)
        return redirect('/settings/?prefix_taken=1#mqtt-prefix' if prefix.taken else '/settings')

    s = query_db('SELECT * FROM Settings WHERE id=1', one=True)
    from services import credentials
    current_username = credentials.admin_login().username
    from services import versions
    from version import __version__
    build = versions.build()
    from services import tz
    from services import activity_export, backup, backup_tokens, downloads, garmin, originals, tasks
    kept_n, kept_bytes = originals.usage(get_db())           # the activities' original files, said on the Backup card
    last_backup = tasks.last(get_db(), f'download:{backup.KIND}')        # the size of the last one, said on the card
    from services import contacts, favourites, features, mail, notify, periods, privacy_zones, share_links, whose
    rid = whose.rider_id()
    email_cfg = mail.config(get_db(), row=s)
    return render_template('settings.html', terrain=_terrain_state(s), s=s, openai_models=OPENAI_MODELS, zones=tz.names(), server_zone=tz.server_zone_name(),
                           claude_models=CLAUDE_MODELS, garmin_on=garmin.connected(s),
                           current_username=current_username, min_password=credentials.MIN_PASSWORD, build=build,
                           app_version=__version__, release_channel=release_channel(s), release_channels=versions.CHANNELS,
                           image_tags=versions.IMAGE_TAG, update_state=_update_state(), backup_job=downloads.status(backup.KIND), export_job=downloads.status(activity_export.KIND),
                           export_extras=_export_extras(activity_export.extras(get_db(), rid, _db_path())) if rid else None,
                           originals_kept=kept_n, originals_size=downloads.size_text(kept_bytes) if kept_n else None,
                           keep_originals=s is None or s['keepOriginals'] is None or bool(s['keepOriginals']),
                           last_backup=last_backup if last_backup and last_backup['status'] == 'done' else None,
                           address=external_url.describe(s), browser_url=request.host_url.rstrip('/'),
                           favourite_choices=favourites.grouped(get_db(), rid, favourites.parse(s['favouriteSports'] if s else None), whole=True) if rid else None,
                           favourites_on=favourites.parse(s['favouriteSports'] if s else None),
                           email=email_cfg, email_problem=mail.problem(email_cfg), email_ports=mail.PORTS,
                           contacts=contacts.listing(get_db(), rid) if rid else [], max_contacts=contacts.MAX_CONTACTS,
                           safety_after=contacts.safety_after_min(get_db(), rid) if rid else contacts.SAFETY_DEFAULT_MIN,
                           safety_choices=contacts.SAFETY_CHOICES,
                           privacy=privacy_zones.page(get_db(), rid) if rid else None,
                           shared_links=share_links.listing(get_db()), backup_tokens=backup_tokens.listing(get_db()),
                           feature_groups=features.groups(), features_set=features.stored(rid),
                           period_prefs=periods.prefs(rid), week_days=periods.DAY_NAMES, place_search=_place_search_form(s),
                           mqtt_prefix=_mqtt_prefix_form(s),
                           ntfy=notify.config(s) if s else notify.config())


class _Prefix:
    """What a Settings save does to the MQTT prefix (_prefix_on_save): store, the prefix to store (None: leave it); send, messages for the
    broker once it's saved; notes, (text, flash category); moved, the entities move to a new prefix; taken, another Headwind holds this one's."""
    def __init__(self, store=None, send=(), notes=(), moved=False, taken=False):
        self.store, self.send, self.notes, self.moved, self.taken = store, list(send), list(notes), moved, taken


def _prefix_on_save(db, form, conn):
    """The MQTT prefix (services/mqtt_prefix.py) as Settings is saved with the broker conn ((host, port, auth, tls), or None for no broker):
    - none stored yet and a broker: choose one, from the owner's name, and claim it;
    - the Home Assistant card with a new one typed in: take it if the broker shows no other Headwind using it, and take the entities off the
      old one, so Home Assistant drops them rather than keeping both;
    - the Home Assistant card otherwise: warn when another Headwind uses this one's, and claim it back when Take it over is ticked.
    HEADWIND_MQTT_PREFIX, when set, wins over all of it; it's stored when nothing is, so it stays if the variable goes."""
    from services import mqtt_prefix as mp
    if not conn:
        return _Prefix()
    have, env = mp.stored(db), mp.env()
    card = 'mqttCaFile' in form                 # the Home Assistant card itself: the other cards carry the broker along, hidden
    if env:
        warning = None
        if card:
            try:
                warning = mp.check(conn, env)
            except ConnectionError:
                pass
        return _Prefix(store=env if not have else None,
                       notes=[(warning + ' This one is HEADWIND_MQTT_PREFIX, set in the environment: change it there.', 'error')] if warning else [])
    if not have:
        choice = mp.choose(db, conn)
        return _Prefix(store=choice.prefix, send=[] if choice.warning else [mp.claim_msg(choice.prefix)],    # unreachable: the publisher claims it later
                       notes=[(choice.note, 'error' if choice.warning else 'success')])
    if not card:
        return _Prefix()
    want = (form.get('mqttPrefix') or '').strip().lower()
    if want and want != have:
        if not mp.valid(want):
            return _Prefix(notes=[(f'The prefix was not changed: "{want}" has something other than lowercase letters, digits and _ in it, or is '
                                   f'longer than {mp.MAX_LEN}.', 'error')])
        from concurrent.futures import ThreadPoolExecutor
        try:
            with ThreadPoolExecutor(2) as pool:          # side by side: a slow broker keeps the save waiting once, not twice
                new, old = pool.map(lambda p: mp.survey(conn, p), (want, have))
        except ConnectionError as e:
            return _Prefix(notes=[(f'The prefix was not changed: the broker could not be checked for another Headwind using {want} ({e}).',
                                   'error')])
        if mp.taken(new):
            return _Prefix(notes=[(f'The prefix was not changed: another Headwind on this broker uses {want}. Choose another.', 'error')])
        from services.credentials import instance_id
        theirs = old.instance and old.instance != instance_id()     # left to the Headwind that holds it: its entities are its own
        return _Prefix(store=want, moved=True, send=([] if theirs else mp.removals(old, have)) + [mp.claim_msg(want)],
                       notes=[(f'The prefix is now {want}. Home Assistant drops the entities under {have} and makes them again as sensor.{want}_…, '
                               'so dashboards, cards and automations need the new entity ids.', 'success')])
    try:
        warning = mp.check(conn, have)
    except ConnectionError:
        return _Prefix()                        # Test connection says why
    if warning and form.get('mqttPrefixTakeOver'):
        return _Prefix(send=[mp.claim_msg(have)], notes=[(f'This Headwind holds the prefix {have} now.', 'success')])
    if warning:
        return _Prefix(taken=True, notes=[(warning + ' If that one is this Headwind before it moved (a backup restored on a new server), tick '
                                                     '"Take it over" under the prefix and save.', 'error')])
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
    """Settings → Features (services/features.py): the request's rider's switches, from the boxes ticked (name=on). An upper switch's parts are
    sent whether it's on or off, so they keep their own setting."""
    from services import features, whose
    rid = whose.rider_id()
    if rid is None:
        return redirect('/settings#features')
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
    flash('Features saved: ' + ('everything is on.' if not eff else ', '.join(features.BY_KEY[n].label for n in features.NAMES if n in eff)
                                + ' turned off.'), 'success')
    return redirect('/settings#features')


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
        flash('Downloading the terrain squares your activities pass through. This page says how far it has got.', 'success')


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
        flash(f'Deleted {n} terrain square{"s" if n != 1 else ""} ({downloads.size_text(freed)}), keeping the {left} your latest {recent} '
              f'activit{"ies" if recent != 1 else "y"} pass through.', 'success')
    else:
        flash(f'Deleted the {n} terrain square{"s" if n != 1 else ""} kept here ({downloads.size_text(freed)}).', 'success')


@bp.route('/terrain/download', methods=['POST'])
def terrain_download():
    """Download now any squares still missing (the Settings card's button, after a failed or interrupted download)."""
    from services import elevation
    db = get_db()
    row = db.execute('SELECT elevationCheckOptIn FROM Settings WHERE id=1').fetchone()
    if not row or not row['elevationCheckOptIn'] or elevation.terrain_source(db) != 'glo30' or not elevation.terrain_keep(db):
        flash('Turn on Check climbs against the map with the terrain kept on this server first.', 'error')
    else:
        _queue_squares(db)
    return redirect('/settings#terrain-elevation')


@bp.route('/terrain/clear', methods=['POST'])
def terrain_clear():
    """Delete the downloaded squares (services/dem_tiles.clear). Checks needing them download them again."""
    from services import dem_tiles
    if _squares_busy(get_db()):
        flash('The squares are in use. Delete them once the download or check has finished.', 'error')
    else:
        n = dem_tiles.clear()
        flash(f'Deleted {n} terrain square{"s" if n != 1 else ""}.', 'success')
    return redirect('/settings#terrain-elevation')


@bp.route('/address', methods=['POST'])
def save_address():
    """The outside address (services/external_url.py). Blank clears it, and APP_URL is used again."""
    try:
        url = external_url.clean(request.form.get('externalUrl'))
    except ValueError as e:
        flash(f"That address won't work: {e}.", 'error')
        return redirect('/settings#address')
    db = get_db()
    db.execute('INSERT INTO Settings (id, externalUrl) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET externalUrl=excluded.externalUrl', [url or None])
    db.commit()
    if not url:
        flash('Outside address cleared.' + (' The APP_URL environment variable is used instead.' if external_url.get() else ''), 'success')
    elif url.startswith('https://'):
        flash('Outside address saved.', 'success')
    else:
        flash("Outside address saved, but it isn't https: the phone apps only pair over https, so they can't use it.", 'warning')
    return redirect('/settings#address')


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
        return redirect('/settings#email')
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
    return redirect('/settings#email')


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
        return jsonify({'error': 'That is not an email address to send the test to'}), 400
    err = mail.send(cfg, [mail.message(cfg, to, 'Headwind: a test email',
                                       'This is a test from Headwind. Live tracking links will reach your contacts this way.\n')])[0]
    if err:
        return jsonify({'error': err}), 400
    return jsonify({'ok': True, 'message': f'Sent to {to}: check it arrived (and not in spam), then press Save to keep these settings'})


@bp.route('/segment-privacy', methods=['POST'])
def save_segment_privacy():
    """Whether the segments we make, import or keep from a friend start private (services/segment_sources.starts_private). The ones here
    already stay as they are."""
    db = get_db()
    on = 1 if request.form.get('newSegmentsPrivate') == '1' else 0
    db.execute('INSERT INTO Settings (id, newSegmentsPrivate) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET newSegmentsPrivate=excluded.newSegmentsPrivate',
               [on])
    db.commit()
    flash('New segments start private: your friends don’t get them until you share each one.' if on else
          'New segments go to your friends, as your others do.', 'success')
    return redirect('/settings#segment-privacy')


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
        flash(f"{made['name']} added: nothing within {privacy_zones.radius_label(made['radius'])} of it leaves Headwind.", 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return redirect('/settings#privacy')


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
    return redirect('/settings#privacy')


@bp.route('/privacy-zones/<int:zone_id>/delete', methods=['POST'])
def delete_privacy_zone(zone_id):
    from services import privacy_zones, whose
    if not privacy_zones.remove(get_db(), whose.rider_id(), zone_id):
        abort(404)
    flash('Privacy zone removed.', 'success')
    return redirect('/settings#privacy')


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
    return redirect('/settings#contacts')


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
    return redirect('/settings#contacts')


@bp.route('/contacts/safety', methods=['POST'])
def save_safety_after():
    """How long stopped, away from home with a link running, before the contacts ticked for it get a safety alert."""
    from services import contacts, whose
    try:
        minutes = contacts.set_safety_after_min(get_db(), whose.rider_id(), request.form.get('minutes'))
        flash(f'Safety alerts go after {minutes} minutes stopped.', 'success')
    except ValueError as e:
        flash(str(e), 'error')
    return redirect('/settings#contacts')


@bp.route('/contacts/<int:contact_id>/delete', methods=['POST'])
def delete_contact(contact_id):
    from services import contacts, whose
    if not contacts.remove(get_db(), whose.rider_id(), contact_id):
        abort(404)
    flash('Contact removed.', 'success')
    return redirect('/settings#contacts')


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
        return jsonify({'error': f"The broker's certificate could not be verified ({e.verify_message}). For a self-signed one, "
                                 "give the CA file that signed it."}), 400
    except ssl.SSLError:
        log.warning('MQTT test connection: TLS failed', exc_info=True)
        return jsonify({'error': 'The TLS connection failed: is the broker listening for TLS on that port?'}), 400
    except Exception as e:
        log.warning('MQTT test connection failed', exc_info=True)
        return jsonify({'error': str(e)[:200]}), 400
    if 'rc' not in result:
        return jsonify({'error': 'Broker did not respond'}), 400
    if result['rc'] != 0:
        return jsonify({'error': 'Broker refused the login (bad username/password?)'}), 400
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
        return f'Connected, but the broker could not be read for the prefix {p} ({e}).', True
    if new and mp.taken(s):
        return (f'Connected. Another Headwind on this broker uses {p}, so '
                + ('Save will add a short ending to it.' if not have else 'choose another prefix.')), True
    if not new and s.instance and s.instance != instance_id():
        return f'Connected. {mp.advice(p)}', True
    if not have:
        return f'Connected. Press Save to keep it: the Home Assistant entities will be sensor.{p}_….', False
    return f'Connected to the broker; no other Headwind uses the prefix {p}. Press Save to keep it.', False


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
            ('Not checked yet: the daily check asks a few minutes after Headwind starts.' if not st['off'] else 'Not checked yet.')}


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
    """Settings → This server → Check every day: the background check on or off (UpdateCheck.off). Off, no notice shows either."""
    from services import update_check
    on = bool(request.form.get('on'))
    update_check.set_off(get_db(), not on)
    flash('Headwind checks for a new version once a day.' if on else
          "Headwind won't check for a new version by itself. Check for update still asks when you press it.", 'success')
    return redirect('/settings#server')


@bp.route('/update-dismiss', methods=['POST'])
def update_dismiss():
    """Not now on the notice at the top of the page: no notice for this version again, but one for anything newer."""
    from services import update_check
    latest = (request.form.get('latest') or '').strip()[:64]
    if latest:
        update_check.dismiss(get_db(), latest)
    nxt = request.form.get('next') or ''
    return redirect(nxt if nxt.startswith('/') and not nxt.startswith('//') else '/')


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
    flash(f'The update check follows the {channel} {"builds" if channel == "dev" else "releases"} now. To run them, use the image tag :{tag}.',
          'success')
    return redirect('/settings#server')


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
    from services import credentials
    new_username = credentials.clean_username(request.form.get('newUsername'))
    new_pw      = request.form.get('newPassword', '').strip()
    confirm_pw  = request.form.get('confirmPassword', '').strip()

    if not credentials.check_password(current_pw):
        flash('Current password is incorrect.', 'error')
        return redirect('/settings')

    if new_pw and new_pw != confirm_pw:
        flash('New passwords do not match.', 'error')
        return redirect('/settings')
    if new_pw and len(new_pw) < credentials.MIN_PASSWORD:
        flash(f'Choose a password of at least {credentials.MIN_PASSWORD} characters.', 'error')
        return redirect('/settings')

    try:
        credentials.save_login(new_username, new_pw)
    except OSError:
        log.exception('Could not save the login')
        flash("Couldn't save the new login: Headwind can't write to its data folder.", 'error')
        return redirect('/settings')

    session['av'] = credentials.auth_version()   # keep THIS session; every other one is now invalid
    flash('Login details updated.', 'success')
    return redirect('/settings')


@bp.route('/maps', methods=['POST'])
def save_map_keys():
    """The optional map keys (services/map_tiles.py). A key left blank keeps the saved one; a ticked "Remove" clears it."""
    from services import map_tiles
    db = get_db()
    for name, col in map_tiles.KEYS.items():
        typed = request.form.get(col, '').strip()
        if request.form.get(f'clear_{name}'):
            db.execute(f'UPDATE Settings SET {col}=NULL WHERE id=1')
        elif typed:
            db.execute(f'UPDATE Settings SET {col}=? WHERE id=1', [vault.seal(typed)])
    db.commit()
    flash('Map keys saved.', 'success')
    return redirect('/settings#maps')


@bp.route('/place-search', methods=['POST'])
def save_place_search():
    """Where a typed place name is looked up (services/place_search.py): OpenStreetMap's Nominatim, one of your own, or nowhere."""
    from services import place_search
    mode = request.form.get('placeSearch')
    if mode == 'own':
        try:
            value = place_search.clean(request.form.get('placeSearchUrl'))
        except ValueError as e:
            flash(f"That address won't work: {e}.", 'error')
            return redirect('/settings#place-search')
        if not value:
            flash('Give your Nominatim’s address, or pick another choice.', 'error')
            return redirect('/settings#place-search')
    else:
        value = place_search.OFF if mode == 'off' else None
    db = get_db()
    db.execute('INSERT INTO Settings (id, placeSearch) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET placeSearch=excluded.placeSearch', [value])
    db.commit()
    flash('Place names aren’t looked up now.' if mode == 'off' else 'Place search saved.', 'success')
    return redirect('/settings#place-search')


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
        flash(f"Not saved: that address won't work: {e}.", 'error')
        return redirect('/settings#ntfy')
    token = None if request.form.get('clear_ntfyToken') else cfg['token']
    db = get_db()
    db.execute('INSERT INTO Settings (id, ntfyUrl, ntfyToken) VALUES (1, ?, ?) '
               'ON CONFLICT(id) DO UPDATE SET ntfyUrl=excluded.ntfyUrl, ntfyToken=excluded.ntfyToken',
               [cfg['url'] or None, vault.seal(token) if token else None])
    db.commit()
    flash('Notifications go to your ntfy topic now.' if cfg['url'] else 'Nothing is sent through ntfy now.', 'success')
    return redirect('/settings#ntfy')


@bp.route('/test-ntfy', methods=['POST'])
def test_ntfy():
    """Send one notification to the topic typed into the card (saved or not)."""
    from services import notify
    try:
        cfg = _ntfy_form(notify.config())
    except ValueError as e:
        return jsonify({'error': f"That address won't work: {e}"}), 400
    if not cfg['url']:
        return jsonify({'error': 'Give your topic’s address first'}), 400
    base = external_url.get()
    err = notify.send(cfg['url'], cfg['token'], 'Headwind: a test notification',
                      'This is a test from Headwind. Goals reached, gear coming due and challenge news will reach you this way.',
                      f'{base}/settings#ntfy' if base else None)
    if err:
        return jsonify({'error': err[0].upper() + err[1:]}), 400
    return jsonify({'ok': True, 'message': 'Sent: check it arrived, then press Save to keep it'})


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
        return redirect('/settings#backup')
    key = vault.key_path() if request.form.get('secrets') else None
    started = backup.start(db, _avatar_dir(), key=key, originals=bool(request.form.get('originals')))
    if not started:
        flash('A backup is already being made: it will be offered here when it\'s ready.', 'error')
    return redirect('/settings#backup')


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
        flash('That backup is no longer kept: make it again.', 'error')
        return redirect('/settings#backup')
    if name != made[1]:
        abort(404)
    downloads.dismiss(backup.KIND)                  # fetched: the pill's notice has done its job
    return send_file(made[0], mimetype='application/zip', as_attachment=True, download_name=made[1])


@bp.route('/backup/delete', methods=['POST'])
def backup_delete():
    from services import backup, downloads
    downloads.discard(backup.KIND)
    return redirect('/settings#backup')


@bp.route('/backup/tokens', methods=['POST'])
def backup_token_create():
    """A token for a script that fetches backups (services/backup_tokens.py), in the answer and never again."""
    from services import backup_tokens
    resp = jsonify(token=backup_tokens.create(get_db(), request.form.get('name')))
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@bp.route('/backup/tokens/<int:token_id>/revoke', methods=['POST'])
def backup_token_revoke(token_id):
    from services import backup_tokens
    backup_tokens.revoke(get_db(), token_id)
    flash('Token revoked: a script using it can\'t fetch backups now.', 'success')
    return redirect('/settings#backup-tokens')


@bp.route('/originals', methods=['POST'])
def originals_setting():
    """Keep the file each activity came in, or not (services/originals.py). Turning it off keeps the ones already kept, until Delete them."""
    from services import originals
    db = get_db()
    on = '1' in request.form.getlist('keep')            # the box ticked, after the hidden 0 that stands for it unticked
    originals.set_enabled(db, on)
    db.commit()
    flash('Each new activity\'s original file is kept.' if on else 'New activities\' original files aren\'t kept now. The ones already kept stay '
          'until you delete them.', 'success')
    return redirect('/settings#originals')


@bp.route('/originals/delete', methods=['POST'])
def originals_delete():
    from services import originals
    n = originals.delete_all(get_db())
    flash(f"Deleted {n:,} original file{'' if n == 1 else 's'}. The activities are as they were.", 'success')
    return redirect('/settings#originals')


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
    if not downloads.start(activity_export.KIND, 'Activities export', args, name, '/settings#export-activities',
                           url_for('settings.activities_export_download', name=name), notify=True):
        flash('The activities are already being exported: the zip will be offered here when it\'s ready.', 'error')
    return redirect('/settings#export-activities')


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
        flash('That export is no longer kept: make it again.', 'error')
        return redirect('/settings#export-activities')
    if name != made[1]:
        abort(404)
    downloads.dismiss(activity_export.KIND)
    return send_file(made[0], mimetype='application/zip', as_attachment=True, download_name=made[1])


@bp.route('/activities/export/delete', methods=['POST'])
def activities_export_delete():
    from services import activity_export, downloads
    downloads.discard(activity_export.KIND)
    return redirect('/settings#export-activities')


@bp.route('/backup/import', methods=['POST'])
def backup_import():
    f = request.files.get('backup')
    if not f or not f.filename:
        flash('No file selected.', 'error')
        return redirect('/settings')

    from services import backup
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
        return redirect('/settings')
    except Exception:
        log.exception('Restore failed')
        flash(logs.failed('Restore failed'), 'error')
        return redirect('/settings')
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    flash('Restored from backup — previous database saved as .pre-restore.', 'success')
    if note:
        flash(note, 'error')
    return redirect('/settings')
