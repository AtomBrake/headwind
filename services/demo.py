"""Public demo mode (HEADWIND_DEMO=1): a Headwind that is safe to leave on the internet with a published login (test / test).

* Everything is default-deny. WRITES: only a short allow-list of harmless, interesting actions (log food, add water, assign bikes...) works; anything that could
  reach the network, read or replace files, change credentials, or burn CPU (imports, restores, settings, friends, Garmin, segments scans...) is refused with a
  friendly message. READS: only the pages and APIs in SAFE_READS open, so a page added later stays shut until someone has looked at what it shows; the server's
  logs and diagnostics, update checks, contacts and live-tracking links never do. tests/test_demo_mode.py fails while any endpoint is on none of the lists.
* Per-IP rate limiting, security headers, no background network threads.
* No connections to private addresses (block_private_networks): the demo may run on someone's home network, and must not reach the rest of it (MQTT, Home
  Assistant, a NAS, the router) whatever a setting or a bug says. Public services (food search, weather, map images) still work.
* Everything resets every night from a pristine copy, so vandalism is short-lived.
* An old-school hit counter (a generated GIF with LED digits) that only counts real browsers: bots don't load images.
"""
import hashlib
import io
import ipaddress
import logging
import os
import re
import secrets
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)
LOCAL = ZoneInfo('Europe/London')


def enabled():
    return os.environ.get('HEADWIND_DEMO') == '1'


# ---------------------------------------------------------------- what is allowed
ALLOWED_WRITES = {
    'login.login_page', 'login.logout',
    # nutrition: everything that only touches the database (not the AI / image / outbound ones)
    'nutrition.log_food', 'nutrition.log_food_batch', 'nutrition.delete_log', 'nutrition.copy_day', 'nutrition.add_favourite', 'nutrition.delete_favourite',
    'nutrition.create_custom_food', 'nutrition.update_custom_food', 'nutrition.delete_custom_food', 'nutrition.save_recipes', 'nutrition.delete_recipe',
    'nutrition.create_saved_meal', 'nutrition.delete_saved_meal', 'nutrition.log_saved_meal', 'nutrition.steps_set', 'nutrition.steps_delete',
    'nutrition.add_water', 'nutrition.delete_water', 'nutrition.log_weight', 'nutrition.delete_weight', 'nutrition.weight_refresh', 'nutrition.save_weight_settings',
    'nutrition.save_weight_target', 'nutrition.delete_weight_target',
    'nutrition.save_goals', 'nutrition.save_goal_profile', 'nutrition.apply_goal_plan', 'nutrition.weight_backfill_preview', 'nutrition.weight_backfill_confirm',
    'nutrition.save_override', 'nutrition.save_food_nutrition',
    # gear (bike photo uploads are ignored in demo mode, see gear routes)
    'gear.api_assign', 'gear.bike_archive', 'gear.bike_default', 'gear.bike_delete', 'gear.part_add', 'gear.bike_photo', 'gear.service_add', 'gear.bike_save',
    'gear.set_default', 'gear.log_delete', 'gear.part_edit', 'gear.ride_bike',
    # activities: label things, change type, add one by hand (deleting stays disabled)
    'activities.save_notes', 'activities.set_commute', 'activities.scan_segments', 'activities.change_sport', 'activities.resolve_duplicate',
    'checks.answer', 'checks.undo',
    'dashboard.activities_new',
    'notices.not_now',
    'route_builder.save_route', 'route_builder.delete_route', 'route_builder.from_activity',
    # goals (starting, joining and leaving challenges stay off: they go out on the friends feed)
    'goals.add_goal', 'goals.edit_goal', 'goals.delete_goal',
    'news.dismiss',
    # training: workouts made by hand, suggestions and thresholds (the AI's plans stay off)
    'training.new_workout', 'training.edit_workout', 'training.change_workout', 'training.suggestion', 'training.save_threshold', 'training.delete_threshold',
    'training.workout_done', 'training.builder_edit', 'training.builder_end', 'training.builder_exercise',
}
# refused even for GET: third-party proxies, whole-database download, public peer/token endpoints, bulk or outbound work
DENIED_ENDPOINTS = {
    'ai_page.bulk_analyse', 'friends.feed', 'friends.food_image', 'friends.avatar', 'friends.foods_feed', 'friends.riders_list', 'garmin.sync_activities', 'heatmap.tile_proxy',
    'friends.connect_relay', 'friends.connect_answer', 'friends.challenge_suggestion', 'friends.nudged', 'friends.friend_code', 'phones.pair', 'friends.out_now',
    'friends.out_now_friends',
    'friends.feed_photo', 'activities.friend_photo', 'api_v1.friend_photo',
    'nutrition.image_search', 'nutrition.stock_image', 'settings.backup_export', 'settings.backup_download', 'settings.activities_export', 'settings.activities_export_download', 'settings.activities_export_status', 'settings.originals_setting', 'settings.originals_delete', 'activities.export_original', 'riders.move_download', 'riders.move_status', 'route_builder.export_saved', 'route_builder.plan_route', 'route_builder.segment_list', 'route_builder.route_segments', 'route_builder.map_get', 'route_builder.map_state', 'route_builder.change_route', 'import_rides.api_upload_ride',
    'api_v1.sync_nutrition', 'saved_routes.garmin_courses',
    # the server's own logs, jobs and diagnostics (they hold visitors' addresses), the update check (calls GitHub on every visit), contacts, live-tracking links
    'tasks.index', 'tasks.old_address', 'tasks.background', 'tasks.bulk_done', 'tasks.diagnostics', 'tasks.job_events', 'tasks.logs_json', 'tasks.troubleshooting_copy_download',
    'tasks.troubleshooting_copy_status', 'tasks.update_progress', 'settings.version_check', 'settings.update_check_switch', 'settings.update_dismiss', 'settings.backup_status', 'backup_api.start', 'backup_api.status', 'backup_api.file', 'api_v1.contacts_list', 'api_v1.contacts_safety', 'api_v1.friend_list', 'api_v1.live_share',
    'live_share.page', 'live_share.data', 'setup.wizard',
    'share_links.page', 'share_links.page_gpx', 'share_links.links', 'share_links.target_gpx', 'api_v1.shares', 'api_v1.share_gpx',     # share links: none can be made here
    'places.search',        # a typed place name goes to Nominatim (services/place_search.py); the page's own box says it's off here
}
# reads checked as safe to show anyone: pages and APIs over the demo's own made-up data. Add a new page here only after looking at what it shows.
SAFE_READS = {
    'about.index',
    'activities.bulk_options', 'activities.chart_detail', 'activities.detail', 'activities.export_gpx', 'activities.export_tcx', 'activities.photo', 'activities.view_duplicate', 'activities.compare_together', 'activities.crop_page',
    'ai_page.count', 'ai_page.index',
    'api_v1.activity_detail', 'api_v1.activity_list', 'api_v1.activity_together', 'api_v1.health_summary', 'api_v1.live', 'api_v1.overview', 'api_v1.perform',
    'api_v1.goals_list', 'api_v1.notices_list', 'api_v1.photo_file', 'api_v1.ping', 'api_v1.segment_list', 'api_v1.segment_detail', 'api_v1.segment_effort', 'api_v1.today', 'api_v1.weight', 'api_v1.zwift_map',
    'api_v1.training', 'api_v1.exercise_list',      # the Training tab: what the web's Training page shows
    'api_v1.route_list', 'api_v1.route_detail',     # the demo's own saved routes, as its Routes page shows them
    'api_v1.activity_matched',                      # an activity's Same route card, as its web page has it
    'api_v1.crop_screen',                           # the ends to choose, as the web's Crop page; its POST is a write, so off
    'api_v1.gallery_list',                          # the Gallery page, for the apps
    'api_v1.findings_list',                         # the To check list: the demo's own activities, as the filtered list shows them
    'challenges.index', 'challenges.race', 'challenges.new_race', 'challenges.edit', 'challenges.suggest',   # its POST is a write, so off like starting one
    'challenges.trail_track',       # the track of an activity on a trail challenge's map, as its own page and GPX show it
    'dashboard.activities_page', 'dashboard.dashboard', 'dashboard.history', 'dashboard.index', 'dashboard.workouts_page',
    'data.day', 'data.index',      # data.day: one day of the heatmap, the activities the page's own calendar counts
    'friends.index', 'friends.sync_status', 'sync.sync_friends_status',
    'gallery.index',                # the photos the demo's own activity pages show
    'garmin.history_status', 'garmin.sports_page',
    'garmin_page.index',
    'gear.api_calendar', 'gear.api_day_rides', 'gear.assign_page', 'gear.bike', 'gear.bike_form', 'gear.index', 'gear.kit_form', 'gear.kit_page',
    'gear.garmin_page', 'gear.photo', 'gear.strava_page',
    'goals.index',
    'heatmap.data', 'heatmap.index', 'heatmap.zwift_map',
    'homeassistant.index',
    'import_rides.index', 'import_rides.review', 'import_rides.deleted', 'import_rides.progress', 'import_rides.status', 'import_rides.deleted_restoring',
    'kudos.kudos_status',
    'matched.card',
    'news.index', 'news.open_item',         # the demo's own goals and challenges; opening an item marks it seen, until the nightly reset
    'nutrition.body_metrics', 'nutrition.day_log', 'nutrition.get_goals', 'nutrition.get_profile', 'nutrition.get_weight_settings', 'nutrition.goal_plan',
    'nutrition.image_proxy', 'nutrition.index', 'nutrition.list_custom_foods', 'nutrition.list_favourites', 'nutrition.list_recipes', 'nutrition.list_saved_meals',
    'nutrition.lookup', 'nutrition.recent_foods', 'nutrition.search_food', 'nutrition.steps_list', 'nutrition.steps_page', 'nutrition.week_index', 'nutrition.week_log',
    'nutrition.weight_backfill_page', 'nutrition.weight_graph_data', 'nutrition.weight_graph_page',
    'old_rides.moved',
    'phones.index', 'phones.old_address', 'phones.pairing_state',
    'riders.detail', 'riders.index', 'riders.old_address',
    'roughness.data', 'roughness.index',
    'route_builder.get_route', 'route_builder.heights_state', 'route_builder.index', 'route_builder.list_routes', 'route_builder.route_waypoints',
    'saved_routes.activities', 'saved_routes.done', 'saved_routes.garmin_status', 'saved_routes.index', 'saved_routes.lines', 'saved_routes.route', 'saved_routes.segments',
    'segments.deleted', 'segments.detail', 'segments.effort', 'segments.index', 'segments.lines',
    'segments.file_page', 'segments.export_file',    # the demo's own segments (importing a file is a write, so off)
    'settings.index', 'settings.page',
    'zwift.index', 'zwift.route', 'zwift.segment', 'zwift.segments',
    'training.index', 'training.fitness', 'training.workout', 'training.new_workout', 'training.edit_workout', 'training.build', 'training.plan', 'training.builder', 'training.builder_edit',
    'training.builder_ai',            # the AI itself stays off: asking it is a write
}
WRITE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')
_STATIC = ('static', 'avatar_files', 'root_icon')


def decide(method, endpoint):
    """None if the request may proceed, otherwise a short reason."""
    if endpoint in _STATIC or endpoint is None or endpoint in ('demo.counter', 'demo.health'):
        return None
    if endpoint in DENIED_ENDPOINTS:
        return 'This is not available in the demo.'
    if endpoint in ALLOWED_WRITES:
        return None
    if method in WRITE_METHODS:
        return 'That is not available in the demo, because it could change settings, connect to other servers or change files. The demo resets every night.'
    if endpoint in SAFE_READS:
        return None
    return 'This is not available in the demo.'


# ---------------------------------------------------------------- nothing on the network around it
_PRIVATE = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16', '100.64.0.0/10', '0.0.0.0/8',
                                              'fc00::/7', 'fe80::/10')]


def _private(host):
    """True if `host` (an address, or a name resolved here) is or resolves to a private, link-local or shared address. Loopback is this container itself."""
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(ai[4][0].split('%')[0]) for ai in socket.getaddrinfo(host, None)]
        except (OSError, ValueError):
            return False                                            # can't resolve: the connect fails on its own
    for a in addrs:
        if a.version == 6 and a.ipv4_mapped:
            a = a.ipv4_mapped
        if any(a in n for n in _PRIVATE):
            return True
    return False


def block_private_networks():
    """Refuse, in this process, every outgoing connection to a private address. Called at start-up in demo mode, so it covers every library
    (requests, paho-mqtt, smtplib) and anything added later. Refused with PermissionError, an OSError, which callers already treat as a network failure."""
    if getattr(socket.socket.connect, '_demo_guard', False):
        return
    orig_connect, orig_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def _check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple) and _private(address[0]):
            log.warning('Demo: refused a connection to a private address (%s)', address[0])
            raise PermissionError(13, 'the demo does not connect to private networks')

    def connect(sock, address):
        _check(sock, address)
        return orig_connect(sock, address)

    def connect_ex(sock, address):
        _check(sock, address)
        return orig_connect_ex(sock, address)

    connect._demo_guard = connect_ex._demo_guard = True
    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex


# ---------------------------------------------------------------- rate limiting
class RateLimiter:
    """Sliding window per client: `limit` cost units per `window` seconds. Memory is bounded (oldest clients are dropped)."""
    def __init__(self, limit=300, window=60, max_clients=5000):
        self.limit, self.window, self.max_clients = limit, window, max_clients
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client, cost=1, now=None):
        """0 if allowed, else seconds to wait."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > self.max_clients:
                for k in list(self._hits)[: self.max_clients // 4]:
                    del self._hits[k]
            q = self._hits[client]
            while q and now - q[0][0] > self.window:
                q.popleft()
            if sum(c for _, c in q) + cost > self.limit:
                return max(1, int(self.window - (now - q[0][0])) + 1)
            q.append((now, cost))
            return 0


def client_ip(request):
    return (request.headers.get('CF-Connecting-IP') or request.remote_addr or '?').split(',')[0].strip()


# ---------------------------------------------------------------- the hit counter
_BOT = re.compile(r'bot|crawl|spider|slurp|curl|wget|python|requests|headless|monitor|uptime|preview|fetch|scan|java|go-http|httpclient|facebookexternalhit', re.I)
DIGITS = 7
_SEGS = {'0': 'abcdef', '1': 'bc', '2': 'abged', '3': 'abgcd', '4': 'fgbc', '5': 'afgcd', '6': 'afgedc', '7': 'abc', '8': 'abcdefg', '9': 'abcdfg'}


def counter_db_path():
    p = os.environ.get('DEMO_COUNTER_DB')
    if p:
        return p
    from flask import current_app
    return os.path.join(os.path.dirname(os.path.abspath(current_app.config['DATABASE'])), 'demo_counter.db')


def _counter_conn(path):
    c = sqlite3.connect(path, timeout=30)
    c.execute('CREATE TABLE IF NOT EXISTS counter (id INTEGER PRIMARY KEY CHECK (id = 1), n INTEGER NOT NULL, since TEXT)')
    c.execute('INSERT OR IGNORE INTO counter (id, n, since) VALUES (1, ?, ?)', [int(os.environ.get('DEMO_COUNTER_START', '0') or 0), datetime.now(LOCAL).date().isoformat()])
    return c


def counter_value(path):
    c = _counter_conn(path)
    try:
        c.commit()
        return c.execute('SELECT n FROM counter WHERE id=1').fetchone()[0]
    finally:
        c.close()


def counter_hit(path):
    c = _counter_conn(path)
    try:
        c.execute('UPDATE counter SET n = n + 1 WHERE id = 1')
        c.commit()
        return c.execute('SELECT n FROM counter WHERE id=1').fetchone()[0]
    finally:
        c.close()


class Visitors:
    """Counts a real browser once per half hour: a salted hash of (address, browser) is remembered in memory only (never stored, never logged)."""
    def __init__(self, ttl=1800, max_entries=20000):
        self.ttl, self.max_entries, self._seen, self._salt, self._lock = ttl, max_entries, {}, secrets.token_bytes(16), threading.Lock()

    def is_new(self, ip, ua, now=None):
        if not ua or _BOT.search(ua):
            return False
        now = time.time() if now is None else now
        key = hashlib.sha256(self._salt + f'{ip}|{ua}'.encode()).digest()
        with self._lock:
            if len(self._seen) > self.max_entries:
                self._seen = {k: t for k, t in self._seen.items() if now - t < self.ttl}
            t = self._seen.get(key)
            if t is None or now - t > self.ttl:
                self._seen[key] = now                     # a fixed window from the moment it was counted (refreshing does not extend it)
                return True
            return False


def counter_gif(n, scale=2):
    """A classic hit counter: bezelled black box, seven-segment lime digits with dim 'off' segments. Returns GIF bytes."""
    from PIL import Image, ImageDraw
    cw, ch, th, pad = 14, 24, 3, 5
    w, h = DIGITS * (cw + 3) + pad * 2 + 1, ch + pad * 2
    im = Image.new('P', (w * scale, h * scale))
    im.putpalette([5, 5, 5,  57, 255, 20,  14, 40, 12,  190, 190, 190,  70, 70, 70,  120, 120, 120] + [0] * (256 - 6) * 3)
    d = ImageDraw.Draw(im)
    S = lambda *p: [(x * scale, y * scale) for x, y in p]
    d.rectangle([0, 0, w * scale - 1, h * scale - 1], fill=3)                                  # bevel: light outer, dark inner
    d.rectangle([1 * scale, 1 * scale, w * scale - 1, h * scale - 1], fill=4)
    d.rectangle([2 * scale, 2 * scale, w * scale - 3 * scale, h * scale - 3 * scale], fill=0)

    def seg(x, y, name, colour):
        t, m = th, ch // 2
        horiz = {'a': (x + 2, y), 'g': (x + 2, y + m - t // 2), 'd': (x + 2, y + ch - t)}
        vert = {'f': (x, y + 2), 'b': (x + cw - t, y + 2), 'e': (x, y + m + 1), 'c': (x + cw - t, y + m + 1)}
        if name in horiz:
            hx, hy = horiz[name]
            d.polygon(S((hx, hy + t / 2), (hx + t / 2, hy), (hx + cw - 4 - t / 2, hy), (hx + cw - 4, hy + t / 2), (hx + cw - 4 - t / 2, hy + t), (hx + t / 2, hy + t)), fill=colour)
        else:
            vx, vy = vert[name]
            vl = m - 3
            d.polygon(S((vx + t / 2, vy), (vx + t, vy + t / 2), (vx + t, vy + vl - t / 2), (vx + t / 2, vy + vl), (vx, vy + vl - t / 2), (vx, vy + t / 2)), fill=colour)

    s = str(max(0, int(n))).zfill(DIGITS)[-DIGITS:]
    for i, chr_ in enumerate(s):
        x, y = pad + i * (cw + 3), pad
        on = _SEGS[chr_]
        for name in 'abcdefg':
            seg(x, y, name, 2)                       # dim 'off' segment first
        for name in on:
            seg(x, y, name, 1)
    buf = io.BytesIO()
    im.save(buf, 'GIF', optimize=False)
    return buf.getvalue()


# ---------------------------------------------------------------- keeping the data fresh
# (table, columns, kind): 'd' = YYYY-MM-DD, 'dt' = YYYY-MM-DDTHH:MM:SS. Moving everything by WHOLE WEEKS keeps weekdays, so "Sunday rides" stay Sundays.
DATE_COLUMNS = [
    ('Activity', ('startDate', 'startDateLocal', 'aiKudosAt'), 'dt'),   # every sport (workouts are Activity rows too); when the coach wrote its note
    ('BestEffort', ('activityDate',), 'd'), ('BestEffortKm', ('activityDate',), 'd'), ('SegmentEffort', ('activityDate',), 'd'),
    ('FoodLog', ('logDate',), 'd'), ('HydrationLog', ('logDate',), 'd'), ('WeightLog', ('logDate',), 'd'), ('BodyMetric', ('logDate',), 'd'),
    ('GarminDaily', ('date',), 'd'), ('Part', ('installedOn', 'retiredOn'), 'd'), ('ServiceLog', ('date',), 'd'), ('Bike', ('boughtOn',), 'd'),
    ('SportEffort', ('activityDate',), 'd'), ('Kit', ('boughtOn',), 'd'), ('Challenge', ('startDate', 'endDate'), 'd'), ('ChallengeSeen', ('seenAt',), 'dt'),
    ('ActivityPhoto', ('takenAt',), 'dt'),
]


def rebase_dates(db_path, days, whole_weeks=True):
    """Move every dated row forward by `days` (a multiple of 7, unless `whole_weeks` is False, as for scripts/screenshots.py, which wants the data
    to end today and doesn't mind the weekdays moving). Two phases per column (far ahead, then back) so UNIQUE date columns never collide
    mid-update."""
    import json as _json
    if whole_weeks and days % 7:
        raise ValueError('rebase by whole weeks only')
    c = sqlite3.connect(db_path, timeout=60)
    try:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'TrailPending' in have:                                  # what was waiting before the shift, which queues every activity again
            c.execute('CREATE TEMP TABLE _pendingBefore AS SELECT activityId FROM TrailPending')
        for table, cols, kind in DATE_COLUMNS:
            if table not in have:
                continue
            present = {r[1] for r in c.execute(f'PRAGMA table_info({table})')}
            for col in (x for x in cols if x in present):           # a clean copy from an older version may not have them all
                if kind == 'd':
                    expr = lambda m, col=col: f"CASE WHEN {col} IS NULL OR {col}='' THEN {col} ELSE date({col}, '{m}') END"
                else:
                    expr = lambda m, col=col: f"CASE WHEN {col} IS NULL OR {col}='' THEN {col} ELSE strftime('%Y-%m-%dT%H:%M:%S', {col}, '{m}') END"
                c.execute(f"UPDATE {table} SET {col} = {expr(f'+{days + 100000} days')}")
                c.execute(f"UPDATE {table} SET {col} = {expr('-100000 days')}")
        if 'GarminDaily' in have:                                   # the intraday charts carry epoch milliseconds
            ms = days * 86400000
            for date_, hr, bb in c.execute('SELECT date, hrStream, bodyBatteryStream FROM GarminDaily').fetchall():
                shift = lambda raw: _json.dumps([[t + ms, v] for t, v in _json.loads(raw)]) if raw else raw
                c.execute('UPDATE GarminDaily SET hrStream=?, bodyBatteryStream=? WHERE date=?', [shift(hr), shift(bb), date_])
        if 'PartAlert' in have:
            c.execute('DELETE FROM PartAlert')                      # alert memory is keyed by dates: start clean, then re-announce silently
        if 'TrailPending' in have:                                  # every date moved together, a trail challenge's too: the coverage still
            c.execute('DELETE FROM TrailPending WHERE activityId NOT IN (SELECT activityId FROM _pendingBefore)')    # holds
            c.execute('DROP TABLE _pendingBefore')
        c.commit()
    finally:
        c.close()


def rebase_if_needed(db_path, today=None):
    """Brings the demo up to date: if it was built `built_on` and a week or more has passed, shift it so it still ends yesterday. Returns the days shifted."""
    c = sqlite3.connect(db_path, timeout=60)
    try:
        c.execute('CREATE TABLE IF NOT EXISTS DemoMeta (key TEXT PRIMARY KEY, value TEXT)')
        row = c.execute("SELECT value FROM DemoMeta WHERE key='built_on'").fetchone()
        if not row:
            return 0
        today = today or datetime.now(LOCAL).date()
        k = ((today - datetime.fromisoformat(row[0]).date()).days // 7) * 7
        if k < 7:
            return 0
    finally:
        c.close()
    rebase_dates(db_path, k)
    c = sqlite3.connect(db_path, timeout=60)
    try:
        new = (datetime.fromisoformat(row[0]).date() + timedelta(days=k)).isoformat()
        c.execute("INSERT OR REPLACE INTO DemoMeta (key, value) VALUES ('built_on', ?)", [new])
        c.commit()
    finally:
        c.close()
    try:                                                            # silently re-learn which parts are due, so there is no flood of alerts later
        from flask import Flask
        import database
        from services import gear
        app = Flask(__name__)
        app.config['DATABASE'] = db_path
        with app.app_context():
            try:
                db = database.get_db()
                gear.evaluate_alerts(db, send=False)
                db.commit()
            finally:
                database.close_db()
    except Exception as e:                                          # pragma: no cover
        log.warning('post-rebase gear refresh failed: %s', e)
    log.warning('Demo data moved forward %d days', k)
    return k


# ---------------------------------------------------------------- nightly reset
def migrate(db_path):
    """Bring a demo database up to this version's schema (database.STEPS), as Docker does before Gunicorn starts."""
    from flask import Flask
    import database
    app = Flask(__name__)
    app.config['DATABASE'] = db_path
    with app.app_context():
        try:
            database.migrate_db()
        finally:
            database.close_db()                                     # now, not whenever it's collected: Windows can't delete a file still open


def fill_tracks(db_path):
    """Make the map summaries (services/tracks.py) the database's activities lack, so the first visitor to the heatmap, segments or privacy zones
    doesn't wait while every activity's streams are read (about 9 s for the demo's on a small server). A clean copy without them, or with rows of
    another tracks.VERSION (which ensure_schema drops), gets them all. Returns how many it made, or None when it failed: never raises, as a reset
    must go on without them (the heatmap then makes them itself)."""
    from flask import Flask
    import database
    from services import tracks, zwift_routes
    t0 = time.monotonic()
    try:
        app = Flask(__name__)
        app.config['DATABASE'] = db_path
        with app.app_context():
            try:
                db = database.get_db()                              # registers streams_json, which tracks.fill reads the streams with
                tracks.ensure_schema(db)                            # migrate() made it already; this keeps fill_tracks safe on its own
                n = tracks.fill(db)
                zwift_routes.fill(db)                               # and its Zwift laps, which the Zwift page leaves to a worker
            finally:
                database.close_db()
    except Exception as e:
        log.warning('Demo: map summaries not made (the heatmap will make them when first opened): %s', e)
        return None
    log.info('Demo: %d map summaries made in %.1f s', n, time.monotonic() - t0)
    return n


def _restore_folder(src, dst):
    """Make the folder `dst` hold the files of `src` and no others. A missing `src` (a clean copy without them) changes nothing."""
    if not (src and dst and os.path.isdir(src)):
        return
    os.makedirs(dst, exist_ok=True)
    for f in os.listdir(dst):
        try:
            os.remove(os.path.join(dst, f))
        except OSError:
            pass
    for f in os.listdir(src):
        shutil.copy2(os.path.join(src, f), os.path.join(dst, f))


def reset_now(live_db, pristine, bike_src=None, bike_dst=None, photo_src=None, photo_dst=None):
    """Replace the live database with the pristine copy and restore the bikes' pictures and the activities' photos. The copy is migrated
    to this version, its dates moved on and its map summaries made in a folder of its own first (a clean copy built by an older Headwind would otherwise leave the demo on an old schema until
    the next restart, and the first visitor to the heatmap waiting for every activity's line), then swapped in with SQLite's backup API: atomic,
    WAL-aware, other connections just see the new data."""
    if not pristine or not os.path.isfile(pristine):
        log.warning('Demo reset skipped: no pristine database at %s', pristine)
        return False
    t0 = time.monotonic()
    work = tempfile.mkdtemp(prefix='demo-reset-', dir=os.path.dirname(os.path.abspath(live_db)))
    try:
        fresh = os.path.join(work, 'bike.db')
        src = sqlite3.connect(f'file:{pristine}?mode=ro', uri=True)
        out = sqlite3.connect(fresh)
        try:
            src.backup(out)
        finally:
            src.close()
            out.close()
        migrate(fresh)                                              # leaves its .pre-<version> copy in `work`, which goes below
        rebase_if_needed(fresh)
        fill_tracks(fresh)                                          # here, not in the first visitor's request
        src = sqlite3.connect(fresh, timeout=60)
        dst = sqlite3.connect(live_db, timeout=60)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            src.close()
            dst.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    _restore_folder(bike_src, bike_dst)
    _restore_folder(photo_src, photo_dst)
    log.warning('Demo data reset from %s in %.1f s', pristine, time.monotonic() - t0)
    return True


def reset_loop(app, hour=4):
    """Resets once a day at `hour` London time (and whenever <data dir>/reset.flag appears). Never raises."""
    live = app.config['DATABASE']
    data_dir = os.path.dirname(os.path.abspath(live))
    pristine = os.environ.get('DEMO_PRISTINE_DB', '/demo/pristine.db')
    bike_src = os.environ.get('DEMO_PRISTINE_BIKEIMG', '/demo/bikeimg')
    photo_src = os.path.join(os.path.dirname(os.path.abspath(pristine)), 'rideimg')      # beside it, so a compose file from before needs no change
    done_for = datetime.now(LOCAL).date() if datetime.now(LOCAL).hour >= hour else None      # a restart after 04:00 must not reset again straight away
    flag = os.path.join(data_dir, 'reset.flag')
    try:
        rebase_if_needed(live)                                       # first start (or a restart after a long gap): bring the data up to date
    except Exception as e:                                          # pragma: no cover
        log.warning('Demo rebase failed: %s', e)
    fill_tracks(live)                                               # its map summaries now, not 20 s on (app._track_summaries) or in a request
    while True:
        time.sleep(30)
        try:
            now = datetime.now(LOCAL)
            due = (now.hour == hour and done_for != now.date()) or os.path.exists(flag)
            if due:
                if os.path.exists(flag):
                    os.remove(flag)
                reset_now(live, pristine, bike_src, os.path.join(data_dir, 'bikeimg'), photo_src, os.path.join(data_dir, 'rideimg'))     # migrated and brought up to date before it goes live
                done_for = now.date()
        except Exception as e:                                              # pragma: no cover
            log.warning('Demo reset failed: %s', e)
