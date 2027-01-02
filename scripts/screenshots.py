"""Take the README's screenshots and promo banners again, from the demo's generated data (demo/generate_demo_db.py), never real tracks.

    python3 scripts/screenshots.py --build ~/headwind-demo-build/full --python venv/bin/python
    python3 scripts/screenshots.py ... --only dashboard,heatmap     # just these (names as in SHOTS, without .jpg)
    python3 scripts/screenshots.py ... --serve                      # start the instances and wait, to look round by hand
    python3 scripts/screenshots.py --checked                        # after you looked at all of them: scripts/release.py asks for this

Run it with a Python that has Playwright (`pip install playwright && playwright install chromium`); `--python` is the one with Headwind's own
requirements, which serves the pages. `--build` is a folder from the demo build that passed its audit (demo/audit_demo_db.py): its pristine.db and
bikeimg/. Nothing of yours is read or changed: the database is copied to a temporary folder, brought up to this version and moved on so its
last day is today (services/demo.py rebase_dates), its outward links are cut, and it is served by an ordinary instance (not demo mode, whose banner would
be in every picture) on a free local port. A second, empty instance gives the first-run wizard. Both stop at the end. What the build does not have
(Zwift activities, a training plan, a routine) comes from scripts/screenshot_data.py.

The picture of the route planner needs BRouter: run `demo/brouter.sh start` first.

Each image is written to docs/screenshots/<name>.jpg (or docs/promo/) at the same size as before: 1440x900 for a desktop page, 412x915 at 2x for a
phone. Look at every one before committing: the data is made up, but a page could still show something from the machine it ran on."""
import argparse
import os
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(REPO, 'docs')

# Settings that would reach a server outside this machine: cleared in the copy (only those its schema has).
_OUTWARD = ('ntfyUrl', 'ntfyToken', 'mqttHost', 'mqttPassword', 'garminEmail', 'garminPassword', 'webhookSubId', 'haUrl', 'haToken',
            'claudeKey', 'openaiKey', 'smtpHost', 'smtpPassword', 'osMapsKey', 'thunderforestKey')

# Brought up to this version, then moved on so its last day (the day before it was built) is today: the food diary, steps and recovery open on a
# full day. Not in whole weeks as the demo does (services/demo.py), so weekdays move, which no picture shows.
_PREPARE = '''
import sqlite3, sys
from datetime import date, datetime
from flask import Flask
import database
from scripts import screenshot_data
from services import demo
db, cache = sys.argv[1:]
app = Flask('prepare')
app.config['DATABASE'] = db
app.secret_key = 'prepare'
demo.migrate(db)
with app.app_context(), app.test_request_context('/'):
    screenshot_data.photos(database.get_db(), db, cache)
    database.close_db()
built = sqlite3.connect(db).execute("SELECT value FROM DemoMeta WHERE key='built_on'").fetchone()
days = (datetime.now(demo.LOCAL).date() - date.fromisoformat(built[0])).days + 1 if built else 0
if days > 0:
    demo.rebase_dates(db, days, whole_weeks=False)
print('moved on', days, 'days; map summaries', demo.fill_tracks(db))
# What the server would otherwise work out in the background just after it starts (app._track_summaries), with a "Looking for ..." bar on the
# pages being taken: the km best efforts and the uplift guesses.
from services import best_efforts, tz
from services.checks import uplift
with app.app_context(), app.test_request_context('/'):
    tz.forget()
    screenshot_data.add(database.get_db())
    best_efforts.fill_km(database.get_db())
    uplift.fill(database.get_db())
    database.close_db()
'''
EXAMPLE_URL = 'https://headwind.example.org'     # the outside address the pages show (Phones, Friends), in place of the local one


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Instance:
    """A Headwind served from a temporary folder on a free port. `pristine` is copied in (and prepared), or None for an empty first run."""

    def __init__(self, python, pristine=None, images=None, cache=None, brouter=None, label='demo'):
        self.python, self.label = python, label
        self.dir = tempfile.mkdtemp(prefix=f'headwind-shots-{label}-')
        self.data = os.path.join(self.dir, 'data')
        os.makedirs(self.data)
        self.db = os.path.join(self.data, 'bike.db')
        self.port = free_port()
        self.url = f'http://127.0.0.1:{self.port}'
        self.user, self.password = 'alex', secrets.token_urlsafe(16)
        if pristine:
            self._copy(pristine, images, cache)
        env = {'DATABASE_URL': self.db, 'SECRET_KEY': secrets.token_hex(32), 'APP_USERNAME': self.user, 'APP_PASSWORD': self.password,
               'APP_URL': self.url, 'PORT': str(self.port), 'AVATAR_DIR': os.path.join(self.data, 'avatars'),
               'HEADWIND_TOKEN_DIR': os.path.join(self.dir, 'tokens'), 'HEADWIND_MQTT_PREFIX': f'headwind_shots_{self.port}'}
        if brouter:                                                                     # (address, the folder with its map files)
            env['BROUTER_URL'] = brouter[0]
            os.makedirs(os.path.join(self.data, 'brouter'))
            os.symlink(os.path.abspath(brouter[1]), os.path.join(self.data, 'brouter', 'segments4'))
        self.env_file = os.path.join(self.dir, 'env')
        with open(self.env_file, 'w', encoding='utf-8') as f:
            f.write(''.join(f'{k}={v}\n' for k, v in env.items()))
        os.chmod(self.env_file, 0o600)
        self.proc = None

    def _copy(self, pristine, images, cache):
        src = sqlite3.connect(f'file:{pristine}?mode=ro', uri=True)
        out = sqlite3.connect(self.db)
        try:
            src.backup(out)
        finally:
            src.close()
            out.close()
        for d in ('bikeimg', 'rideimg'):                                                # the bikes' pictures and the activities' photos
            if images and os.path.isdir(os.path.join(images, d)):
                shutil.copytree(os.path.join(images, d), os.path.join(self.data, d))
        subprocess.run([self.python, '-c', _PREPARE, self.db, cache], cwd=REPO, check=True, env=self._env())
        c = sqlite3.connect(self.db)
        try:
            c.execute("UPDATE Friend SET url='https://sam.headwind.invalid'")           # a friend's sync goes nowhere (.invalid never resolves)
            c.execute('UPDATE Settings SET externalUrl=?', [EXAMPLE_URL])
            have = {r[1] for r in c.execute('PRAGMA table_info(Settings)')}
            cols = [x for x in _OUTWARD if x in have]
            if cols:
                c.execute(f"UPDATE Settings SET {', '.join(f'{x}=NULL' for x in cols)}")
            # An AI that never answers: its pages then show their forms, and not that a key is missing.
            c.execute("UPDATE Settings SET aiProvider='ollama', ollamaUrl='http://ollama.invalid:11434', ollamaModel='llama3.2', aiAutoAnalyse=0")
            c.commit()
        finally:
            c.close()

    def _env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(('HEADWIND_', 'DATABASE_URL', 'APP_', 'DEMO_'))}
        env['PYTHONUNBUFFERED'] = '1'
        if hasattr(self, 'env_file'):
            env['HEADWIND_ENV'] = self.env_file
        else:                                                                           # preparing: only the database is needed
            env['DATABASE_URL'] = self.db
        return env

    def start(self):
        self.log = open(os.path.join(self.dir, 'server.log'), 'w', encoding='utf-8')
        self.proc = subprocess.Popen([self.python, 'app.py'], cwd=REPO, env=self._env(), stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(600):
            if self.proc.poll() is not None:
                raise SystemExit(f'{self.label}: the server stopped at once; see {self.log.name}')
            try:
                urllib.request.urlopen(self.url + '/login', timeout=1)
                return self
            except OSError:
                time.sleep(0.2)
        raise SystemExit(f'{self.label}: the server did not answer; see {self.log.name}')

    def run(self, code):
        """Run Python on the database of this instance, with `db` open in it."""
        start = ("import sys\nfrom flask import Flask\nimport database\nfrom scripts import screenshot_data\napp = Flask('shot')\n"
                 "app.config['DATABASE'] = sys.argv[1]\napp.secret_key = 'shot'\nwith app.app_context(), app.test_request_context('/'):\n    db = database.get_db()\n")
        subprocess.run([self.python, '-c', start + f'    {code}\n    db.commit()\n    database.close_db()\n', self.db], cwd=REPO, check=True, env=self._env())

    def stop(self, keep=False):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if not keep:
            shutil.rmtree(self.dir, ignore_errors=True)


# ---------------------------------------------------------------- what to show
class Picks:
    """The activities, segment, bike and route the pictures open, chosen by what they have (a build's ids change every time)."""

    def __init__(self, db):
        c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
        try:
            one = lambda sql: (c.execute(sql).fetchone() or [None])[0]
            with_track = "EXISTS (SELECT 1 FROM ActivityStream s WHERE s.activityId=a.id) AND a.riderId=(SELECT MIN(id) FROM Rider)"
            efforts = '(SELECT COUNT(*) FROM SegmentEffort e WHERE e.activityId=a.id)'
            self.ride = one(f"""SELECT a.id FROM Activity a WHERE {with_track} AND a.type IN ('Ride','GravelRide') AND a.aiKudos IS NOT NULL
                                AND a.weatherTempC IS NOT NULL AND a.averageHeartrate IS NOT NULL ORDER BY {efforts} > 0 DESC, a.startDateLocal DESC""")
            self.run = one(f"SELECT a.id FROM Activity a WHERE {with_track} AND a.type='Run' ORDER BY a.aiKudos IS NOT NULL DESC, a.startDateLocal DESC")
            self.swim = one("SELECT id FROM Activity WHERE type='Swim' AND riderId=(SELECT MIN(id) FROM Rider) ORDER BY startDateLocal DESC")
            self.segment = one('SELECT segmentId FROM SegmentEffort GROUP BY segmentId ORDER BY COUNT(*) DESC')
            self.effort = one(f"""SELECT e.segmentId || '/efforts/' || e.id FROM SegmentEffort e JOIN Activity a ON a.id=e.activityId
                                  WHERE {with_track} AND e.pausedSecs BETWEEN 30 AND 600 AND a.averageHeartrate IS NOT NULL
                                  ORDER BY (SELECT COUNT(*) FROM SegmentEffort o WHERE o.segmentId=e.segmentId) DESC, e.pausedSecs DESC""")
            self.bike = one('SELECT b.id FROM Bike b JOIN Activity a ON a.bikeId=b.id GROUP BY b.id ORDER BY COUNT(*) DESC')
            self.route = one('SELECT MIN(id) FROM PlannedRoute')
            self.rider = one('SELECT MIN(id) FROM Rider')
            self.event_route = one("SELECT id FROM PlannedRoute WHERE name='Grassington 103 km loop'")
            self.plan = one("SELECT id FROM TrainingPlan WHERE state='active'")
            today = "date('now','localtime')"
            self.workout = one(f"SELECT id FROM PlannedWorkout WHERE routineId IS NOT NULL AND day>={today} ORDER BY day")
            self.planned_ride = one(f"SELECT id FROM PlannedWorkout WHERE planId IS NOT NULL AND sport='Ride' AND day>={today} AND steps LIKE '%repeat%' ORDER BY day")
            self.zwift = one("SELECT id FROM Activity WHERE type='VirtualRide' AND name LIKE 'Zwift - Volcano Flat%' ORDER BY startDateLocal DESC")
        finally:
            c.close()


class Page:
    """One browser tab on an instance, with the few things a shot does."""

    def __init__(self, page, inst):
        self.p, self.inst = page, inst

    def login(self):
        self.p.goto(self.inst.url + '/login')
        self.p.fill('input[name=username]', self.inst.user)
        self.p.fill('input[name=password]', self.inst.password)
        self.p.click('button[type=submit]')
        self.p.wait_for_load_state('load')

    def go(self, path):
        self.p.goto(self.inst.url + path)
        self.settle()

    def wait_for_work(self):
        """Until Headwind has done its work in the background after its first start (services/startup_repairs.py, the pill of templates/base.html).
        One part starts after another, thus until there was none for some seconds."""
        quiet = 0
        for _ in range(600):
            busy = self.p.evaluate("""Promise.all([fetch('/tasks/update').then(r => r.json()), fetch('/tasks/background').then(r => r.json())])
                                      .then(([u, b]) => u.running || b.items.some(i => i.state === 'running'))""")
            quiet = 0 if busy else quiet + 1
            if quiet == 8:
                return
            self.p.wait_for_timeout(500)
        raise SystemExit('The work in the background did not stop')

    def put_notices_away(self):
        """Not now on each notice, or a bar with the same words is at the top of every page."""
        for _ in range(10):
            self.go('/gallery')
            if not self.p.query_selector('.notice-not-now button'):
                return
            self.click('.notice-not-now button')

    def settle(self, ms=700):
        try:
            self.p.wait_for_load_state('networkidle', timeout=15000)
        except Exception:                                                               # a page that keeps polling never goes idle
            pass
        for _ in range(100):                                                            # map tiles still arriving
            if not self.p.evaluate("document.querySelectorAll('img.leaflet-tile:not(.leaflet-tile-loaded)').length"):
                break
            self.p.wait_for_timeout(100)
        self.p.wait_for_timeout(ms)

    def js(self, code, ms=700):
        self.p.evaluate(code)
        self.settle(ms)

    def click(self, selector, ms=700):
        self.p.click(selector)
        self.settle(ms)

    def scroll_to(self, selector, above=70):
        """Scroll the page so `selector` sits `above` px under the top. Pages scroll in their own panel, not the window, so it moves whichever
        element around it scrolls."""
        self.p.evaluate("""([s, above]) => { const el = document.querySelector(s); if (!el) throw new Error('no ' + s);
                           el.scrollIntoView({block: 'start'});
                           let p = el.parentElement;
                           while (p && !(p.scrollHeight > p.clientHeight && /auto|scroll/.test(getComputedStyle(p).overflowY))) p = p.parentElement;
                           (p || document.scrollingElement).scrollBy(0, -above); }""", [selector, above])
        self.settle(400)


DESKTOP = {'viewport': {'width': 1440, 'height': 900}, 'device_scale_factor': 1}
PHONE = {'viewport': {'width': 412, 'height': 915}, 'device_scale_factor': 2, 'is_mobile': True, 'has_touch': True}

SHOTS = []          # (name, size, scheme, instance, function(page, picks)): instance 'demo', 'empty', or 'out' (signed out of the demo copy)


def shot(name, size=DESKTOP, scheme='dark', instance='demo'):
    def add(fn):
        SHOTS.append((name, size, scheme, instance, fn))
        return fn
    return add


def go(path, scroll=None):
    """A shot that only opens a page, maybe scrolled to an element."""
    def fn(pg, k):
        pg.go(path(k) if callable(path) else path)
        if scroll:
            pg.scroll_to(scroll)
    return fn


RIDE_MAP_ABOVE = 16     # a ride with power has four charts, and the map grows to their height (801 px): all of it in the picture


def _ride_map(pg, k):
    pg.go(f'/activities/{k.ride}')
    pg.scroll_to('#map', RIDE_MAP_ABOVE)


def _food(then=None, ms=900):
    def fn(pg, k):
        pg.go('/nutrition/')
        if then:
            then(pg)
            pg.settle(ms)
    return fn


# Desktop, dark
for _name, _path, _scroll in (
        ('dashboard', '/dashboard', None), ('activities', '/activities', None), ('analytics', '/data', None), ('segments', '/segments', None),
        ('segment-leaderboard', lambda k: f'/segments/{k.segment}', None), ('gear-ride-bike', lambda k: f'/activities/{k.ride}', None),
        ('swim-detail', lambda k: f'/activities/{k.swim}', None), ('profile', lambda k: f'/athletes/{k.rider}', None),
        ('goals', '/goals', None), ('challenges', '/challenges', None), ('routes', '/routes/', None), ('route', lambda k: f'/routes/{k.route}', None),
        ('import', '/import', None), ('gear-overview', '/gear/', None), ('gear-bike', lambda k: f'/gear/bike/{k.bike}', None),
        ('recovery', '/recovery', None), ('steps', '/nutrition/steps', None), ('weight-backfill', '/nutrition/weight/backfill', None),
        ('nutrition-day', '/nutrition/', None), ('friends', '/friends', None), ('ai-coach', '/ai', None), ('settings', '/settings/', None),
        ('settings-features', '/settings/features', None), ('settings-home-assistant', '/settings/home-assistant/', None), ('tasks', '/settings/status', None),
        ('about', '/about', None)):
    shot(_name)(go(_path, _scroll))

shot('segment-effort')(go(lambda k: f'/segments/{k.effort}', '#effortMapCard'))
shot('ride-detail')(_ride_map)
shot('ride-detail-light', scheme='light')(_ride_map)
shot('dashboard-light', scheme='light')(go('/dashboard'))
shot('ride-detail-ai')(go(lambda k: f'/activities/{k.ride}', '#kudosCard'))
shot('run-detail')(go(lambda k: f'/activities/{k.run}', '#map'))
shot('watch-altitudes')(go(lambda k: f'/activities/{k.run}', '#heightsCard'))


@shot('ride-create-segment')
def _(pg, k):
    _ride_map(pg, k)
    pg.js('enterSegmentMode()')
    pg.js("""(() => { const [start, end] = ['segStartSlider', 'segEndSlider'].map(id => document.getElementById(id)), last = +end.max;
                 start.value = Math.round(last * 0.08); end.value = Math.round(last * 0.3); updateSegmentFromSliders(); })()""", 1500)
    pg.scroll_to('#segPanel', 560)                                       # the markers on the map, and the panel below it


def _heatmap(pg, k):
    pg.go('/heatmap')
    pg.click('text=All Time')
    pg.js('map.setView([53.35, -1.78], 11)', 1500)                     # the Peak District, where the demo's rides are thickest


shot('heatmap')(_heatmap)


@shot('heatmap-satellite')
def _(pg, k):
    pg.go('/heatmap')
    pg.p.evaluate("localStorage.setItem('headwind.map.heatmap', JSON.stringify({type: 'sat'}))")    # the viewer's choice of map, kept by the page
    _heatmap(pg, k)


def _planner(pg):
    pg.go('/planner/')
    if not pg.p.evaluate('PAGE.routing'):
        raise RuntimeError('BRouter does not run: demo/brouter.sh start')


@shot('route-planner')
def _(pg, k):                       # from Edale station over Hollins Cross to Castleton and Hope, on a mountain bike
    _planner(pg)
    pg.js("""setOptions('bike', 'offroad'); map.setView([53.352, -1.775], 13);
             placeWaypoints([{lat: 53.3649, lng: -1.8165}, {lat: 53.3427, lng: -1.7768}, {lat: 53.3570, lng: -1.7386}])""", 4000)
    if pg.p.evaluate("legs.some(l => !l)"):
        raise RuntimeError('BRouter did not find the route')


@shot('route-segments')
def _(pg, k):                       # a ride from Castleton, in the best order
    _planner(pg)
    pg.js("""setOptions('bike', 'road'); map.setView([53.345, -1.765], 13); placeWaypoints([{lat: 53.3427, lng: -1.7768}]);
             document.getElementById('segBox').open = true""", 1500)
    pg.js("""['Climb out of Hathersage', 'Mam Nick', 'Climb out of Castleton'].forEach(n => chooseSegment(Object.values(segs).find(s => s.name === n).id));
             setOrder('best'); routeSegments()""", 1000)
    done = "!document.getElementById('segResult').hidden && legs.length > 3 && legs.every(l => l)"
    for _ in range(100):
        if pg.p.evaluate(done):
            break
        pg.p.wait_for_timeout(500)
    else:
        raise RuntimeError('No route: ' + pg.p.inner_text('#segError'))
    pg.settle(1500)


@shot('activities-select')
def _(pg, k):
    pg.go('/activities?q=Zwift')
    pg.click('[data-pick-toggle]', 1000)
    for row in pg.p.query_selector_all('[data-pick]')[:2]:
        row.click()
    pg.settle(400)


@shot('gear-bike-assign')
def _(pg, k):
    pg.go(f'/gear/bike/{k.bike}')
    pg.click('button[data-q=year]')
    pg.scroll_to('button[data-q=year]', 300)


@shot('gear-assign')
def _(pg, k):
    pg.go('/gear/assign')
    pg.click('#qMonth', 1200)


@shot('weight-trend')
def _(pg, k):
    pg.go('/nutrition/weight')
    pg.click('.wg-tab[data-period="3M"]')


shot('nutrition-meal-sheet-day')(_food(lambda pg: pg.p.click('#btnViewNutri')))
shot('nutrition-meal-portion')(_food(lambda pg: pg.p.evaluate("openMealSheet('breakfast')")))
shot('nutrition-find-food-recent')(_food(lambda pg: pg.p.evaluate("openFindFood('lunch')")))
def _food_tab(tab):
    def fn(pg, k):
        pg.go('/nutrition/')
        pg.js("openFindFood('lunch')")                  # its Recent list arrives after it opens, and would land over the tab's own
        pg.js(f"switchFfTab('{tab}')", 900)
    return fn


for _tab in ('gotos', 'recipes', 'myfoods'):
    shot(f'nutrition-find-food-{_tab}')(_food_tab(_tab))
shot('nutrition-weight-edit')(_food(lambda pg: pg.p.click('.meal-entry')))
shot('nutrition-manual-entry')(_food(lambda pg: pg.p.click('#btnManual')))
shot('nutrition-goals')(_food(lambda pg: pg.p.click('#btnGoals')))
shot('nutrition-copy-day')(_food(lambda pg: pg.p.click('#btnCopyYd')))
shot('nutrition-weigh-in')(_food(lambda pg: pg.p.click('#btnWeighIn')))
shot('nutrition-photo-estimate')(_food(lambda pg: pg.p.evaluate('openPhotoMeal()')))
shot('nutrition-screenshot-import')(_food(lambda pg: pg.p.click('#btnImportShot')))
shot('nutrition-recipe-builder')(_food(lambda pg: pg.p.evaluate('openBuildMeal()')))
shot('nutrition-save-as-meal')(_food(lambda pg: pg.p.evaluate("openSaveAsMeal('breakfast')")))
shot('nutrition-my-food-editor')(_food(lambda pg: pg.p.evaluate('openMyFoodModal()')))


@shot('nutrition-search-results')
def _(pg, k):                       # asks Open Food Facts, as the page does: the one picture that needs it
    pg.go('/nutrition/')
    pg.p.evaluate("openFindFood('breakfast')")
    pg.click('#ffSearchToggle', 300)
    pg.p.fill('#ffSearchInput', 'porridge oats')
    pg.click('#ffSearchGo', 3000)


@shot('nutrition-week')
def _(pg, k):
    pg.go('/nutrition/week')
    pg.click('text=← Prev')         # this week has only today in it


@shot('phones-pairing')
def _(pg, k):
    pg.go('/settings/phones')
    pg.click('button:has-text("Show pairing code")', 1200)


# Training. The scripts of these pages are in strict files, so a shot fills in and sends the forms as an athlete does
shot('training')(go('/training'))
shot('training-plan')(go(lambda k: f'/training/plan/{k.plan}'))
shot('training-plan-weeks')(go(lambda k: f'/training/plan/{k.plan}', 'section.page-section'))
shot('training-workout')(go(lambda k: f'/training/workout/{k.planned_ride}'))
shot('training-fitness')(go('/training/fitness'))


def _plan_form(pg, k):
    from datetime import date, timedelta
    pg.go('/training/plan')
    pg.p.fill('#planGoal', 'Finish the Dales Hundred, a hilly 102 km ride, in less than 5 hours. I also want to raise my FTP to 260 W.')
    pg.p.select_option('[name=route]', str(k.event_route))
    pg.p.fill('[name=date]', (date.today() + timedelta(days=62)).isoformat())
    pg.js('document.activeElement.blur()', 300)


shot('training-plan-new')(_plan_form)


@shot('training-event')
def _(pg, k):
    _plan_form(pg, k)
    pg.click('form:has(#planGoal) button.btn-primary', 1200)
    if not pg.p.query_selector('[name=event]'):
        raise RuntimeError('The page of the event did not open')


# The Workout builder
shot('workout-builder')(go('/training/builder/edit'))
shot('workout-builder-routine')(go('/training/builder'))
_EXERCISES = '.card:has(.exercise-guide)'
shot('workout-builder-exercises')(go(lambda k: f'/training/workout/{k.workout}', _EXERCISES))


@shot('workout-builder-week')
def _(pg, k):
    pg.go('/training/builder/edit')
    pg.click('button[name=do][value=show]', 1200)
    pg.scroll_to('#workouts')


@shot('workout-builder-ai')
def _(pg, k):                       # each page of the builder says that a draft waits: it is there for this picture only
    pg.inst.run('screenshot_data.ai_week(db)')
    try:
        pg.go('/training/builder/ai')
    finally:
        pg.inst.run("db.execute(\"DELETE FROM TrainingRoutine WHERE state='draft'\")")


# Zwift and the photos
shot('zwift')(go('/zwift?done=1'))
shot('zwift-route')(go('/zwift/volcano-flat'))
shot('zwift-segments')(go('/zwift/segments?done=1'))
shot('zwift-ride')(go(lambda k: f'/activities/{k.zwift}', '#map'))
shot('gallery')(go('/gallery'))


@shot('login', instance='out')
def _(pg, k):
    pg.go('/login')


# The first run, on the empty instance
@shot('wizard-1-name', instance='empty')
def _(pg, k):
    pg.go('/setup')


def _wizard(step, before=None):
    def fn(pg, k):
        pg.go('/setup')
        if 'step=' not in pg.p.url and pg.p.query_selector('input[name="riders[]"]'):
            pg.p.fill('input[name="riders[]"]', 'Alex')
            pg.click('button[type=submit]')
        pg.go(f'/setup?step={step}')
    return fn


shot('wizard-2-units', instance='empty')(_wizard(2))
shot('wizard-3-address', instance='empty')(_wizard(3))
shot('wizard-4-garmin', instance='empty')(_wizard(4))
shot('wizard-5-home-assistant', instance='empty')(_wizard(5))
shot('wizard-6-done', instance='empty')(_wizard(6))

# Phones
for _name, _fn in (
        ('m-dashboard', go('/dashboard')), ('m-activities', go('/activities')), ('m-ride-detail', go(lambda k: f'/activities/{k.ride}', '#map')),
        ('m-heatmap', _heatmap), ('m-segment-leaderboard', go(lambda k: f'/segments/{k.segment}')), ('m-recovery', go('/recovery')),
        ('m-nutrition-day', go('/nutrition/')), ('m-nutrition-add-food', _food(lambda pg: pg.p.evaluate("openFindFood('lunch')"))),
        ('m-nutrition-meal-portion', _food(lambda pg: pg.p.evaluate("openMealSheet('breakfast')"))),
        ('m-nutrition-food-detail', _food(lambda pg: pg.p.click('.meal-entry'))), ('m-weight-trend', go('/nutrition/weight')),
        ('m-settings', go('/settings/')), ('m-gear', go('/gear/')), ('m-gear-assign', go('/gear/assign')), ('m-training', go('/training')),
        ('m-workout-builder', go('/training/builder')), ('m-workout', go(lambda k: f'/training/workout/{k.workout}', _EXERCISES)), ('m-gallery', go('/gallery')),
        ('m-zwift-route', go('/zwift/volcano-flat'))):
    shot(_name, size=PHONE)(_fn)


def take(demo, empty, only=None):
    """Take every shot (or those named in `only`), then the banners made from them. Returns the names that failed."""
    from playwright.sync_api import sync_playwright
    picks = Picks(demo.db)
    # The dashboard first: it lists the notices, and they are put away for the other pages
    wanted = sorted((s for s in SHOTS if not only or s[0] in only), key=lambda s: 'dashboard' not in s[0])
    failed, contexts, tidy = [], {}, False
    with sync_playwright() as pw:
        browser = pw.chromium.launch(env={**os.environ, 'LANGUAGE': 'en_GB', 'LANG': 'en_GB.UTF-8'}, args=['--lang=en-GB'])     # dates in the forms: day first
        try:
            for name, size, scheme, where, fn in wanted:
                key = (id(size), scheme, where)
                if key not in contexts:
                    ctx = browser.new_context(color_scheme=scheme, locale='en-GB', timezone_id='Europe/London', **size)
                    if where != 'out':
                        first = Page(ctx.new_page(), empty if where == 'empty' else demo)
                        first.login()
                        if where == 'demo':                # the empty one shows its wizard on every page
                            first.wait_for_work()
                        first.go('/settings/status')        # seen: the start-up repairs' notice and the Settings badge go from every page
                        first.p.close()
                    contexts[key] = ctx
                ctx = contexts[key]
                if where == 'demo' and 'dashboard' not in name and not tidy:
                    wide = browser.new_context(**DESKTOP)               # a phone does not show Not now
                    first = Page(wide.new_page(), demo)
                    first.login()
                    first.put_notices_away()
                    wide.close()
                    tidy = True
                page = ctx.new_page()
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                try:
                    fn(Page(page, empty if where == 'empty' else demo), picks)
                    out = os.path.join(DOCS, 'screenshots', name + '.jpg')
                    page.screenshot(path=out, type='jpeg', quality=82)
                    print(f'{name}: {page.url.split(":", 2)[-1].split("/", 1)[-1]}' + (f'  (page errors: {errors[:2]})' if errors else ''), flush=True)
                except Exception as e:
                    failed.append(name)
                    print(f'{name}: FAILED {str(e).splitlines()[0]}', flush=True)
                finally:
                    page.close()
            if not only or any(n in only for n in PROMOS):
                failed += promos(browser, [n for n in PROMOS if not only or n in only])
        finally:
            browser.close()
    return failed


# ---------------------------------------------------------------- the banners
PROMOS = {
    'headwind-hero': ('HEADWIND', 'Every sport. Your data.', 'A self-hosted training and health app: rides, runs, walks, swims and the rest, '
                      'on your own hardware.', ['dashboard', 'm-activities'], 'GARMIN • IPHONE & WATCH • FIT / GPX / TCX • STRAVA EXPORT • NO SUBSCRIPTION'),
    'riding-analytics': ('EVERY ACTIVITY', 'Every activity. Every place.',
                         'Maps, splits, segments, best efforts and the weather on every one, and a heatmap of the lot.', ['heatmap', 'm-segment-leaderboard'],
                         'RIDES • RUNS • WALKS • HIKES • SWIMS • PADDLES • STRENGTH'),
    'performance-context': ('AROUND THE TRAINING', 'The rest of the day counts too',
                            'Recovery, sleep, weight and a food diary beside your training, in one place.', ['recovery', 'm-nutrition-day'],
                            'GARMIN HEALTH • APPLE HEALTH • FOOD DIARY • WEIGHT TREND'),
}

_PROMO_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body { margin: 0; width: 1920px; height: 1080px; background: radial-gradient(circle at 75% 20%, #16263d, #0b1220 60%); color: #e8eef6;
       font-family: -apple-system, 'Segoe UI', Roboto, Helvetica, sans-serif; overflow: hidden; position: relative; }
.kicker { position: absolute; left: 110px; top: 78px; font-size: 26px; letter-spacing: .3em; font-weight: 700; color: #fc5200; }
h1 { position: absolute; left: 106px; top: 112px; margin: 0; font-size: 72px; max-width: 1180px; white-space: nowrap; font-weight: 800; letter-spacing: -.01em; }
p { position: absolute; left: 110px; top: 216px; margin: 0; font-size: 28px; color: #a9b7c9; width: 1150px; }
.desk { position: absolute; left: 110px; top: 318px; width: 1104px; height: 690px; border-radius: 14px; box-shadow: 0 30px 80px rgba(0,0,0,.55);
        border: 1px solid #23344d; }
.phone { position: absolute; left: 1330px; top: 150px; width: 380px; border-radius: 34px; border: 10px solid #1b2638;
         box-shadow: 0 30px 80px rgba(0,0,0,.6); }
.foot { position: absolute; left: 110px; bottom: 26px; font-size: 22px; letter-spacing: .12em; font-weight: 700; color: #8193aa; }
</style></head><body><div class="kicker">{kicker}</div><h1>{title}</h1><p>{text}</p>
<img class="desk" src="{desk}"><img class="phone" src="{phone}"><div class="foot">{foot}</div></body></html>"""


def promos(browser, names):
    """The README's banners: two of the pictures just taken, on a titled background, 1920x1080."""
    import base64
    import html
    failed = []
    page = browser.new_page(viewport={'width': 1920, 'height': 1080})
    try:
        for name in names:
            kicker, title, text, (desk, phone), foot = PROMOS[name]
            src = lambda n: 'data:image/jpeg;base64,' + base64.b64encode(open(os.path.join(DOCS, 'screenshots', n + '.jpg'), 'rb').read()).decode()
            try:
                page.set_content(_PROMO_PAGE.replace('{kicker}', html.escape(kicker)).replace('{title}', html.escape(title))
                                 .replace('{text}', html.escape(text)).replace('{foot}', html.escape(foot))
                                 .replace('{desk}', src(desk)).replace('{phone}', src(phone)))
                page.wait_for_timeout(300)
                page.screenshot(path=os.path.join(DOCS, 'promo', name + '.jpg'), type='jpeg', quality=85)
                print(f'{name}: banner', flush=True)
            except Exception as e:
                failed.append(name)
                print(f'{name}: FAILED {str(e).splitlines()[0]}', flush=True)
    finally:
        page.close()
    return failed


def checked():
    """Write that somebody looked at the pictures, and with which pages, for scripts/release.py. Refused if a picture is missing or not in use."""
    import json
    import release
    names = {s[0] for s in SHOTS}
    have = {f[:-4] for f in os.listdir(os.path.join(DOCS, 'screenshots')) if f.endswith('.jpg')}
    if names != have:
        raise SystemExit(f'Pictures that are not there: {", ".join(sorted(names - have)) or "none"}. '
                         f'Pictures without a shot: {", ".join(sorted(have - names)) or "none"}')
    if release.git('status', '--porcelain', '--', *release.PAGES):
        raise SystemExit('The pages have changes that are not in a commit: commit them first, and take the pictures again if they show them')
    with open(os.path.join(REPO, 'version.py'), encoding='utf-8') as f:
        version = f.read().split('"')[1]
    record = {'after': version, 'commit': release.git('rev-parse', 'HEAD'), 'pages': {p: release.git('rev-parse', f'HEAD:{p}') for p in release.PAGES}}
    with open(os.path.join(REPO, release.SCREENSHOTS), 'w', encoding='utf-8') as f:
        json.dump(record, f, indent=1)
        f.write('\n')
    print(f'{len(names)} pictures checked for the release after {version}. Commit {release.SCREENSHOTS} with them.')


def _answers(url):
    try:
        urllib.request.urlopen(url, timeout=3)
    except urllib.error.HTTPError:                                                      # BRouter says 400 to an address without a route
        pass
    except OSError:
        return False
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--build', default=os.path.expanduser('~/headwind-demo-build/full'), help='a demo build folder: pristine.db, bikeimg/ and rideimg/')
    ap.add_argument('--python', default=sys.executable, help="a Python with Headwind's requirements, to serve the pages")
    ap.add_argument('--cache', help='the folder with the photos of the demo (default: cache/ beside the build). Those that are not there come from Wikimedia Commons')
    ap.add_argument('--brouter', default='http://127.0.0.1:17777', help='the address of BRouter, for the route planner (demo/brouter.sh starts it there)')
    ap.add_argument('--maps', help='the folder with the map files of BRouter (default: brouter/segments4 beside the build)')
    ap.add_argument('--only', help='comma-separated names to take, as in SHOTS')
    ap.add_argument('--serve', action='store_true', help='start both instances, print where, and wait for Ctrl-C')
    ap.add_argument('--keep', action='store_true', help="keep the temporary folders (the servers' logs are there)")
    ap.add_argument('--checked', action='store_true', help='write that you looked at all the pictures, and take none')
    a = ap.parse_args()
    if a.checked:
        return checked()
    pristine = os.path.join(a.build, 'pristine.db')
    if not os.path.isfile(pristine):
        raise SystemExit(f'No pristine.db in {a.build}: build the demo first (demo/README.md)')
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))                              # so a kill still stops the servers and tidies up
    beside = os.path.dirname(os.path.abspath(a.build))
    maps = a.maps or os.path.join(beside, 'brouter', 'segments4')
    demo = Instance(a.python, pristine, a.build, a.cache or os.path.join(beside, 'cache'), (a.brouter, maps) if _answers(a.brouter) and os.path.isdir(maps) else None)
    empty = Instance(a.python, label='empty')
    try:
        demo.start()
        empty.start()
        if a.serve:
            for i in (demo, empty):
                print(f'{i.label}: {i.url}  user {i.user}  password {i.password}  folder {i.dir}', flush=True)
            try:
                while True:
                    time.sleep(3600)
            except KeyboardInterrupt:
                return
        failed = take(demo, empty, a.only.split(',') if a.only else None)
        if failed:
            raise SystemExit(f'{len(failed)} not taken: {", ".join(failed)}')
    finally:
        demo.stop(a.keep)
        empty.stop(a.keep)


if __name__ == '__main__':
    main()
