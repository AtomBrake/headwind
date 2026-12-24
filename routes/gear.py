"""Gear: bikes, the parts on them, a service log, and which bike rode which ride; and kit, the gear that isn't a bike (shoes first). See services/gear.py
and services/kit.py for the rules and docs/GEAR.md for the tour."""
import json
import logging
import os
import re

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, send_from_directory, url_for

from database import get_db, query_db
from services import gear, kit, whose
from services.gear_catalog import CATALOG, GROUPS

log = logging.getLogger(__name__)
bp = Blueprint('gear', __name__)
whose.hide_leftovers(bp, rid='Activity', bike_id='Bike', kit_id='Kit')     # a leftover athlete's: 404


def _units():
    r = query_db('SELECT units FROM Settings WHERE id=1', one=True)
    return (r['units'] if r and r['units'] else 'imperial')


def _rider_id():
    """The rider whose gear we are looking at, or adding to: always the request's own. A friend's gear is theirs to keep, and ?rider= is
    ignored here."""
    return whose.rider_id()


def _bike_or_404(bike_id):
    b = gear.get_bike(get_db(), bike_id)
    if not b:
        abort(404)
    return b


def _disp_dist(meters, units):
    """metres -> a tidy number in the user's units for form fields."""
    if meters is None:
        return ''
    return round(meters / 1000 / 10) * 10 if units == 'metric' and meters >= 10000 else (round(meters / 1000, 1) if units == 'metric' else round(meters / gear.MI))


def _catalog_for_ui(units):
    out = []
    for c in CATALOG:
        out.append(dict(c, check=_disp_dist(c['check_m'], units) if c['check_m'] else '', replace=_disp_dist(c['replace_m'], units) if c['replace_m'] else ''))
    return out


def _back(default):
    """Where a form says to go next (a list it was sent from), if it's a path on this site; otherwise the default."""
    back = request.form.get('back') or ''
    return back if back.startswith('/') and not back.startswith('//') else default


def _flash_redirect(url, error=None):
    from urllib.parse import quote
    if error:
        url += ('&' if '?' in url else '?') + 'error=' + quote(str(error))
    return redirect(url)


def _next_or(fallback):
    """The form's 'next' page, as routes/login.py checks it: a path on this server only, never //host or a scheme. Else fallback."""
    nxt = request.form.get('next') or ''
    if not nxt.startswith('/') or nxt.startswith('//') or '\\' in nxt:
        return fallback
    return nxt


# ---------- one shape for a bike and an item of kit, so one page, form and card show both ----------
def default_label(key):
    """What a person reads for one of a bike's or kit's defaults: a sport key, kit.COMMUTE or gear.ANY."""
    from services.sports import label
    if key == gear.ANY:
        return 'Every other ride'
    if key == kit.COMMUTE:
        return 'Commutes'
    s = re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', label(key))       # TrailRun -> Trail run
    return s[:1].upper() + s[1:].lower()


def _bike_wear(db, bike_id):
    """The bike's most worn part, as kit shows its wear: {'level', 'ratio', 'text'}, or None with no part that has an interval."""
    worst = None
    for p in gear.part_rows(db, bike_id):
        st = gear.part_status(db, p)
        what = 'check' if st['due'] == 'check' else 'replace'
        ratio = st[what]['ratio'] if st[what]['ratio'] is not None else st['check' if what == 'replace' else 'replace']['ratio']
        if ratio is None:
            continue
        key = (gear.LEVEL_ORDER[st['level']], ratio)
        if not worst or key > worst[0]:
            worst = (key, p, st, what, ratio)
    if not worst:
        return None
    _, p, st, what, ratio = worst
    text = (f"{p['name']} is {'nearly due' if st['level'] == 'soon' else 'overdue' if st['level'] == 'overdue' else 'due'} for "
            f"{'a check' if what == 'check' else 'replacing'}") if st['level'] != 'ok' else f"Most worn part: {p['name']}, {round(ratio * 100)}% of the way"
    return {'level': st['level'], 'ratio': ratio, 'text': text}


def _item(db, what, row, stats, full=False):
    """A bike (what='bike') or an item of kit ('kit') as the gear card, page and form show it. stats: gear.bike_stats / kit.stats, or a row of
    kit.all_stats on the Gear page. full adds what only the item's own page needs."""
    from services import strava_gear
    is_bike = what == 'bike'
    iid = row['id']
    from services import features
    upkeep = features.on('maintenance')               # off: no wear, as the parts and replace-at that give it are hidden
    if is_bike:
        kit_st = None
        odo = gear.odometer(db, row)
        wear = _bike_wear(db, iid) if upkeep else None
        defaults = gear.bike_defaults_of(db, iid)
        retired, retired_on = bool(row['archived']), row['retiredOn']
        sub = [row['brand'], row['model'], row['year']]
        icon, kind_label = None, dict(gear.BIKE_KINDS).get(row['kind'], 'Bike')
        strava = strava_gear.strava_name(db, iid)
    else:
        kit_st = kit.status(db, row, stats.get('distance', 0))
        odo = kit_st['meters']
        wear = None if not upkeep or not row['replaceAtM'] or row['retiredOn'] else \
            {'level': kit_st['level'], 'ratio': kit_st['ratio'], 'text': f"Replace at {_fmt_dist(row['replaceAtM'])}"}
        defaults = kit.defaults_of(db, iid)
        retired, retired_on = bool(row['retiredOn']), row['retiredOn']
        sub = [row['brand'], row['model']]
        icon, kind_label = kit.KIND_ICONS.get(row['kind'], ''), kit.kind_label(row['kind'])
        strava = strava_gear.strava_kit_name(db, iid)
    page = url_for('gear.bike', bike_id=iid) if is_bike else url_for('gear.kit_page', kit_id=iid)
    out = {'what': what, 'id': iid, 'row': row, 'name': row['name'], 'kind_label': kind_label, 'icon': icon,
           'photo': url_for('gear.photo', name=row['photo']) if row['photo'] else None, 'sub': ' '.join(str(x) for x in sub if x),
           'bought': row['boughtOn'], 'strava': strava, 'odometer': odo, 'start': row['startMeters'], 'notes': row['notes'],
           'retired': retired, 'retired_on': retired_on, 'defaults': [default_label(k) for k in defaults], 'wear': wear,
           'quiet': upkeep and bool(row['noWarnings']),      # its warnings off: wear still shown, but no Due chip, due list or alert
           'n': stats.get('n') or 0, 'moving': stats.get('moving') or 0, 'first': stats.get('first'), 'last': stats.get('last'), 'stats': stats,
           'noun': ('ride', 'rides') if is_bike else ('activity', 'activities'), 'gear_word': 'bike' if is_bike else 'gear', 'url': page}
    if full:
        out.update(urls={'edit': url_for('gear.bike_form', bike_id=iid) if is_bike else url_for('gear.kit_form', kit_id=iid),
                         'retire': url_for('gear.bike_archive', bike_id=iid) if is_bike else url_for('gear.kit_retire', kit_id=iid),
                         'delete': url_for('gear.bike_delete', bike_id=iid) if is_bike else url_for('gear.kit_delete', kit_id=iid),
                         'all': url_for('dashboard.activities_page', gear=f'{what}-{iid}')},
                   sport=(stats['by_sport'][0]['sport'] if stats.get('by_sport') else ('Ride' if is_bike else None)))
        from services.sports import rate_style
        out['rate_label'] = 'Average speed' if rate_style(out['sport']) == 'speed' else 'Average pace'     # its most done sport's (sports.rate_style)
    return out


def _fmt_dist(m):
    from services import units
    return units.fmt_dist(m, places=0)


# ---------- overview ----------
@bp.route('/')
def index():
    db = get_db()
    rid = _rider_id()
    units = _units()
    bikes = [_item(db, 'bike', b, gear.bike_stats(db, b['id'])) for b in gear.list_bikes(db, rid, include_archived=request.args.get('archived') == '1')]
    from services import strava_gear
    strava = {'pending': strava_gear.pending(db, rid), 'any': bool(query_db('SELECT 1 FROM StravaBike WHERE riderId=?', [rid], one=True))}
    from services import garmin_gear
    garmin = {'on': garmin_gear.on(db, rid), 'pending': garmin_gear.pending(db, rid)}
    used = kit.all_stats(db, rid)
    items = [_item(db, 'kit', k, used.get(k['id'], {})) for k in kit.list_kit(db, rid, include_retired=request.args.get('retired') == '1')]
    from services import features
    upkeep = features.on('maintenance')               # off: no "Needs attention" list
    return render_template('gear.html', bikes=bikes, kit_items=items, no_gear=_no_gear(db, rid), kit_due=kit.due_items(db, rid) if upkeep else [], show_retired=request.args.get('retired') == '1',
                           has_retired=bool(query_db('SELECT 1 FROM Kit WHERE riderId=? AND retiredOn IS NOT NULL', [rid], one=True)), strava=strava, garmin=garmin, due=gear.due_items(db, rid) if upkeep else [], span=gear.ride_span(db, rid), rid=rid,
                           error=request.args.get('error'), units=units,
                           show_archived=request.args.get('archived') == '1', has_archived=bool(query_db('SELECT 1 FROM Bike WHERE riderId=? AND archived=1', [rid], one=True)),
                           defaults=_defaults_card(db, rid), done=request.args.get('done'), merged=_merged(db, rid))


def _defaults_card(db, rid):
    """The Gear page's "Defaults for new activities": a line per kind of ride (commutes first, every other ride last) with a bike picker, and
    one per sport with a kit picker; and what applying them to past activities would change (gear.apply_defaults, kit.apply_defaults)."""
    bikes = gear.list_bikes(db, rid)
    items = kit.list_kit(db, rid)
    bike_d, kit_d = gear.bike_defaults(db, rid), kit.defaults(db, rid)
    fallback = query_db('SELECT defaultBikeId FROM Rider WHERE id=?', [rid], one=True)
    ride_lines = [] if not bikes else \
        [(kit.COMMUTE, 'Commutes', bike_d.get(kit.COMMUTE))] + \
        [(key, default_label(key) if key in RIDE_LABEL_KEYS else _sport_label(s), bike_d.get(key)) for key, s in gear.ride_sport_choices(db, rid, bike_d)
         if key != kit.COMMUTE] + [(gear.ANY, 'Every other ride', fallback['defaultBikeId'] if fallback else None)]
    kit_lines = [] if not items else \
        [(kit.COMMUTE, 'Commutes', kit_d.get(kit.COMMUTE))] + \
        [(key, default_label(key), kit_d.get(key)) for key, s in _sport_choices(db, rid, kit_d, usual=False) if key != kit.COMMUTE]
    names = {('bike', b['id']): b['name'] for b in bikes} | {('kit', k['id']): k['name'] for k in items}
    plan = []
    for what, p in (('bike', gear.apply_defaults(db, rid) if bikes else {}), ('kit', kit.apply_defaults(db, rid) if items else {})):
        for gid, n in p.items():
            plan.append({'name': names.get((what, gid), '?'), 'noun': 'ride' if what == 'bike' else 'activity', **n})
    plan.sort(key=lambda x: -(x['none'] + x['auto'] + x['other']))
    return {'bikes': bikes, 'kits': items, 'ride_lines': ride_lines, 'kit_lines': kit_lines, 'plan': plan,
            'easy': sum(x['none'] + x['auto'] for x in plan), 'chosen': sum(x['other'] for x in plan)}


RIDE_LABEL_KEYS = set(gear.RIDE_DEFAULT_SPORTS)


def _sport_label(sport):
    from services.sports import label
    return label(sport)


@bp.route('/defaults', methods=['POST'])
def defaults_save():
    """The Gear page's defaults: bike_<key> and kit_<key> = an id, or '' for none."""
    db = get_db()
    rid = _rider_id()
    try:
        for name, value in request.form.items():
            gid = int(value) if value.isdigit() else None
            if name.startswith('bike_'):
                gear.set_default_for(db, rid, name[5:], gid)
            elif name.startswith('kit_'):
                kit.set_default_for(db, rid, name[4:], gid)
        db.commit()
    except ValueError as e:
        db.rollback()
        return _flash_redirect(url_for('gear.index'), e)
    return redirect(url_for('gear.index', done='Defaults saved.') + '#defaults')


@bp.route('/defaults/apply', methods=['POST'])
def defaults_apply():
    """Put past activities on the gear the defaults give now: those with none or with what they were given automatically, and with
    include_chosen those on other gear too."""
    db = get_db()
    rid = _rider_id()
    chosen = request.form.get('include_chosen') == '1'
    plans = [gear.apply_defaults(db, rid, include_chosen=chosen, dry_run=False), kit.apply_defaults(db, rid, include_chosen=chosen, dry_run=False)]
    n = sum(v['none'] + v['auto'] + (v['other'] if chosen else 0) for p in plans for v in p.values())
    db.commit()
    gear.evaluate_alerts(db, rider_id=rid)
    db.commit()
    return redirect(url_for('gear.index', done=f"{n:,} activit{'y' if n == 1 else 'ies'} put on {'its' if n == 1 else 'their'} default gear.") + '#defaults')


def _no_gear(db, rid):
    """The Gear page's note on activities with no gear: {'href': the Activities page filtered to them, 'n', 'types': [(sport, n, href)]},
    each type linking to that sport alone. Rides count once there's a bike, the rest once there's kit for their sport (gear.no_gear_kind,
    gear.kit_sports); None for nothing."""
    from urllib.parse import urlencode
    from werkzeug.datastructures import MultiDict
    from services.sport_filter import SportFilter
    which = gear.no_gear_kind(db, rid)
    counts = gear.no_gear_counts(db, rid, which) if which else []
    if not counts:
        return None
    names = [s for s, _ in SportFilter(db, rid, MultiDict()).sports]
    href = lambda skip=(): url_for('dashboard.activities_page') + '?' + urlencode([('gear', which)] + [('skip', x) for x in skip])
    return {'href': href(), 'n': sum(n for _, n in counts), 'types': [(s, n, href([x for x in names if x != s])) for s, n in counts]}


@bp.route('/photo/<name>')
def photo(name):
    if not gear.valid_photo_name(name):
        abort(404)
    return send_from_directory(gear.photo_dir(current_app.config['DATABASE']), name, max_age=3600)


# ---------- bikes ----------
@bp.route('/bike/new')
@bp.route('/bike/<int:bike_id>/edit')
def bike_form(bike_id=None):
    db = get_db()
    b = _bike_or_404(bike_id) if bike_id else None
    units = _units()
    rid = b['riderId'] if b else _rider_id()
    if b:
        have = gear.bike_defaults_of(db, bike_id)
    else:                                                   # a first bike is every ride's default (gear.create_bike)
        d = query_db('SELECT defaultBikeId FROM Rider WHERE id=?', [rid], one=True)
        have = [] if d and d['defaultBikeId'] else [gear.ANY]
    taken = {k: bid for k, bid in gear.bike_defaults(db, rid).items() if bid != bike_id}
    d = query_db('SELECT defaultBikeId FROM Rider WHERE id=?', [rid], one=True)
    if d and d['defaultBikeId'] and d['defaultBikeId'] != bike_id:
        taken[gear.ANY] = d['defaultBikeId']
    names = {x['id']: x['name'] for x in gear.list_bikes(db, rid, include_archived=True)}
    sports = [(kit.COMMUTE, 'Commutes')] + [(k, default_label(k) if k in RIDE_LABEL_KEYS else _sport_label(s)) for k, s in gear.ride_sport_choices(db, rid, have)
                                            if k not in (kit.COMMUTE, gear.ANY)] + [(gear.ANY, 'Every other ride')]
    return render_template('gear_form.html', what='bike', item=b, kinds=gear.BIKE_KINDS, kind=(b['kind'] if b else 'road'), units=units, rid=rid,
                           error=request.args.get('error'), sports=sports, have=set(have), taken={k: names.get(v, '') for k, v in taken.items()},
                           start_disp=_disp_dist(b['startMeters'], units) if b and b['startMeters'] else '', retired=bool(b and b['archived']))


def _photo_upload(db, what, gid):
    """The form's picture: a new one, or 'remove_photo' ticked. The public demo never writes uploaded files."""
    if request.form.get('remove_photo'):
        gear.remove_photo(db, gid, current_app.config['DATABASE'], what)
    upload = request.files.get('photo')
    if upload and upload.filename and os.environ.get('HEADWIND_DEMO') != '1':
        gear.save_photo(db, gid, upload.read(gear.MAX_PHOTO_BYTES + 1), current_app.config['DATABASE'], what)


@bp.route('/bike/save', methods=['POST'])
def bike_save():
    db = get_db()
    f = request.form
    units = _units()
    bike_id = f.get('id', type=int)
    try:
        start = gear.to_meters(f['start'], units) if f.get('start') not in (None, '') else 0
        fields = dict(name=f.get('name'), kind=f.get('kind'), brand=f.get('brand'), model=f.get('model'), year=f.get('year'), boughtOn=f.get('boughtOn'), startMeters=start, notes=f.get('notes'))
        if f.get('warnings_shown'):                     # the form had the box (Gear maintenance on); without it what was set stays
            fields['noWarnings'] = not f.get('warnings')
        if bike_id:
            _bike_or_404(bike_id)
            gear.update_bike(db, bike_id, **fields)
        else:
            bike_id = gear.create_bike(db, _rider_id(), f.get('name'), f.get('kind') or 'road', f.get('brand'), f.get('model'), f.get('year'), f.get('boughtOn') or None, start, f.get('notes'))
            if 'noWarnings' in fields:
                gear.update_bike(db, bike_id, noWarnings=fields['noWarnings'])
        if f.get('defaults') and not gear.get_bike(db, bike_id)['archived']:          # the form had the "Default for" boxes
            gear.set_bike_defaults(db, bike_id, f.getlist('sport'))
        _photo_upload(db, 'bike', bike_id)
        db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return _flash_redirect(url_for('gear.bike_form', bike_id=f.get('id', type=int)) if f.get('id') else url_for('gear.bike_form'), e)
    return redirect(url_for('gear.bike', bike_id=bike_id))


@bp.route('/bike/<int:bike_id>')
def bike(bike_id):
    db = get_db()
    b = _bike_or_404(bike_id)
    units = _units()
    st = gear.bike_stats(db, bike_id)
    from services.gear_catalog import BY_KIND
    def _group(p):
        return (BY_KIND.get(p['kind']) or BY_KIND['custom'])['group']
    parts = sorted(({'part': p, 'status': gear.part_status(db, p), 'group': _group(p), 'label': (BY_KIND.get(p['kind']) or BY_KIND['custom'])['label']} for p in gear.part_rows(db, bike_id)),
                   key=lambda x: (GROUPS.index(x['group']) if x['group'] in GROUPS else 99, x['part']['kind'], x['part']['installedOn']))
    retired = [{'part': p, 'status': gear.part_status(db, p)} for p in gear.part_rows(db, bike_id, include_retired=True) if p['retiredOn']]
    return render_template('gear_item.html', item=_item(db, 'bike', b, st, full=True), recent=_recent(db, 'bikeId', bike_id), parts=parts, retired=retired,
                           log=gear.service_log(db, bike_id), units=units, catalog=_catalog_for_ui(units), groups=GROUPS, actions=gear.ACTIONS,
                           today=gear.today().isoformat(), by_year=json.dumps(st['by_year']), error=request.args.get('error'), assign_sports=[])


RECENT = 10                 # activities listed on a bike's or kit's page; "See all" opens the Activities page filtered to it


def _recent(db, col, gid):
    return db.execute(f'SELECT id, name, sportType, startDateLocal, distance, movingTime, averageSpeed, totalElevationGain FROM Activity WHERE {col}=? '
                      f'ORDER BY startDateLocal DESC LIMIT {RECENT}', [gid]).fetchall()


@bp.route('/strava')
def strava_page():
    """Match the bikes a Strava export named to the rider's bikes (services/strava_gear.py)."""
    from services import strava_gear
    db = get_db()
    rid = _rider_id()
    rows = strava_gear.overview(db, rid)
    return render_template('gear_strava.html', rows=rows, bikes=gear.list_bikes(db, rid, include_archived=True), kinds=gear.BIKE_KINDS, rid=rid,
                           error=request.args.get('error'),
                           elsewhere=sum(r['elsewhere'] for r in rows), done=request.args.get('done'))


@bp.route('/strava', methods=['POST'])
def strava_save():
    from services import strava_gear
    db = get_db()
    f = request.form
    rid = _rider_id()
    names = f.getlist('name')
    choices = {n: {'match': f.get(f'match_{i}'), 'kind': f.get(f'kind_{i}'), 'retired': bool(f.get(f'retired_{i}'))} for i, n in enumerate(names)}
    try:
        res = strava_gear.save(db, rid, choices, replace=bool(f.get('replace')))
        db.commit()
    except ValueError as e:
        db.rollback()
        return _flash_redirect(url_for('gear.strava_page'), e)
    try:
        from services.mqtt import push_later
        push_later()
    except Exception:
        log.warning('Home Assistant update after matching Strava bikes failed', exc_info=True)
    n, m = len(res['created']), res['moved']
    done = (f"Added {n} bike{'s' if n != 1 else ''}. " if n else '') + (f"{m:,} rides are now on their Strava bikes." if m != 1 else "1 ride is now on its Strava bike.")
    return redirect(url_for('gear.strava_page', done=done))


@bp.route('/garmin')
def garmin_page():
    """Match the gear Garmin Connect has to the athlete's (services/garmin_gear.py)."""
    from services import garmin, garmin_gear, jobs, tasks
    db = get_db()
    rid = _rider_id()
    on = garmin_gear.on(db, rid)
    rows, strava = garmin_gear.overview(db, rid) if on else ([], 0)
    s = query_db('SELECT garminEmail, garminPassword, garminGearPast, garminGearReadAt FROM Settings WHERE id=1', one=True)
    return render_template('gear_garmin.html', on=on, rows=rows, strava=strava, bikes=gear.list_bikes(db, rid, include_archived=True),
                           items=kit.list_kit(db, rid, include_retired=True), bike_kinds=gear.BIKE_KINDS, kit_kinds=kit.KINDS,
                           elsewhere=sum(r['elsewhere'] for r in rows), signed_in=garmin.connected(s), past=bool(s and s['garminGearPast']),
                           unfinished=bool(s and s['garminGearReadAt']), running=bool(jobs.active(db, garmin_gear.JOB)), last=tasks.last(db, garmin_gear.TASK),
                           error=request.args.get('error'), done=request.args.get('done'))


@bp.route('/garmin', methods=['POST'])
def garmin_save():
    from services import garmin_gear
    db = get_db()
    f = request.form
    rid = _rider_id()
    if not garmin_gear.on(db, rid):
        return _flash_redirect(url_for('gear.garmin_page'), 'Gear from Garmin Connect is set to off')
    choices = {u: {'match': f.get(f'match_{i}'), 'was': f.get(f'was_{i}'), 'kind': f.get(f'kind_{i}'), 'retired': bool(f.get(f'retired_{i}'))}
               for i, u in enumerate(f.getlist('uuid'))}
    try:
        res = garmin_gear.save(db, rid, choices, replace=bool(f.get('replace')))
        db.commit()
    except ValueError as e:
        db.rollback()
        return _flash_redirect(url_for('gear.garmin_page'), e)
    try:
        from services.mqtt import push_later
        push_later()
    except Exception:
        log.warning('Home Assistant update after matching Garmin gear failed', exc_info=True)
    n, m = len(res['created']), res['moved']
    done = 'Saved. ' + (f"Added {n} new: {', '.join(res['created'])}. " if n else '') + f"{m:,} activit{'y' if m == 1 else 'ies'} changed gear."
    return redirect(url_for('gear.garmin_page', done=done))


@bp.route('/garmin/past', methods=['POST'])
def garmin_past():
    """Check past activities: read every piece of Garmin gear's whole list, in the worker."""
    from services import garmin, garmin_gear, jobs
    db = get_db()
    rid = _rider_id()
    back = url_for('gear.garmin_page')
    if not garmin_gear.on(db, rid):
        return _flash_redirect(back, 'Gear from Garmin Connect is set to off')
    if not garmin.connected(query_db('SELECT garminEmail, garminPassword FROM Settings WHERE id=1', one=True)):
        return _flash_redirect(back, 'First sign in to Garmin Connect in Settings')
    garmin_gear.start_past(db)
    db.commit()
    jobs.enqueue(db, garmin_gear.JOB, {'rider': rid})
    return redirect(back)


def _merged(db, rid):
    """How many of the rider's activities recorded twice on different gear are asked about in To check (services/checks/merged_gear.py)."""
    from services import checks
    return next((c['n'] for c in checks.counts(db, rid) if c['kind'] == 'merged_gear'), 0)


@bp.route('/bike/<int:bike_id>/default', methods=['POST'])
def bike_default(bike_id):
    db = get_db()
    b = _bike_or_404(bike_id)
    try:
        gear.set_default(db, b['riderId'], bike_id)
        db.commit()
    except ValueError as e:
        return _flash_redirect(url_for('gear.bike', bike_id=bike_id), e)
    return redirect(_next_or(url_for('gear.bike', bike_id=bike_id)))


@bp.route('/default', methods=['POST'])
def set_default():
    db = get_db()
    rid = _rider_id()
    bid = request.form.get('bike', type=int)
    try:
        gear.set_default(db, rid, bid)
        db.commit()
    except ValueError as e:
        return _flash_redirect(url_for('gear.index'), e)
    return redirect(_next_or(url_for('gear.index')))


@bp.route('/bike/<int:bike_id>/archive', methods=['POST'])
def bike_archive(bike_id):
    db = get_db()
    _bike_or_404(bike_id)
    gear.archive_bike(db, bike_id, request.form.get('undo') != '1')
    db.commit()
    return redirect(url_for('gear.bike', bike_id=bike_id))


@bp.route('/bike/<int:bike_id>/delete', methods=['POST'])
def bike_delete(bike_id):
    db = get_db()
    _bike_or_404(bike_id)
    gear.remove_photo(db, bike_id, current_app.config['DATABASE'])
    gear.delete_bike(db, bike_id)
    db.commit()
    return redirect(url_for('gear.index'))


@bp.route('/bike/<int:bike_id>/photo', methods=['POST'])
def bike_photo(bike_id):
    db = get_db()
    _bike_or_404(bike_id)
    if os.environ.get('HEADWIND_DEMO') == '1':
        return _flash_redirect(url_for('gear.bike', bike_id=bike_id), 'Picture uploads are switched off in the demo.')
    try:
        if request.form.get('remove'):
            gear.remove_photo(db, bike_id, current_app.config['DATABASE'])
        else:
            up = request.files.get('photo')
            if not up or not up.filename:
                raise ValueError('first select a picture')
            gear.save_photo(db, bike_id, up.read(gear.MAX_PHOTO_BYTES + 1), current_app.config['DATABASE'])
        db.commit()
    except ValueError as e:
        return _flash_redirect(url_for('gear.bike', bike_id=bike_id), e)
    return redirect(url_for('gear.bike', bike_id=bike_id))


# ---------- parts and service ----------
def _meters_field(name, units):
    v = request.form.get(name)
    return gear.to_meters(v, units) if v not in (None, '') else None


@bp.route('/bike/<int:bike_id>/part', methods=['POST'])
def part_add(bike_id):
    db = get_db()
    _bike_or_404(bike_id)
    units = _units()
    f = request.form
    try:
        gear.add_part(db, bike_id, f.get('kind'), f.get('name'), f.get('installedOn') or None, _meters_field('initial', units) or 0, _meters_field('checkEvery', units), _meters_field('replaceEvery', units),
                            f.get('checkDays') or None, f.get('replaceDays') or None, f.get('notify') == '1', f.get('cost') or None, f.get('notes'))
        db.commit()
        gear.evaluate_alerts(db)
        db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return _flash_redirect(url_for('gear.bike', bike_id=bike_id), e)
    return redirect(url_for('gear.bike', bike_id=bike_id) + '#parts')


@bp.route('/part/<int:part_id>/edit', methods=['POST'])
def part_edit(part_id):
    db = get_db()
    p = db.execute('SELECT * FROM Part WHERE id=?', [part_id]).fetchone()
    if not p:
        abort(404)
    units = _units()
    f = request.form
    try:
        gear.update_part(db, part_id, name=f.get('name'), installedOn=f.get('installedOn') or p['installedOn'], initialMeters=_meters_field('initial', units) or 0,
                         checkEveryM=_meters_field('checkEvery', units), replaceEveryM=_meters_field('replaceEvery', units), checkEveryDays=f.get('checkDays') or None,
                         replaceEveryDays=f.get('replaceDays') or None, notify=f.get('notify') == '1', notes=f.get('notes'))
        db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return _flash_redirect(url_for('gear.bike', bike_id=p['bikeId']), e)
    return redirect(url_for('gear.bike', bike_id=p['bikeId']) + '#parts')


@bp.route('/bike/<int:bike_id>/service', methods=['POST'])
def service_add(bike_id):
    db = get_db()
    _bike_or_404(bike_id)
    f = request.form
    try:
        new_part = False if f.get('fit_new') == '0' else {'name': f.get('new_name') or None, 'cost': f.get('cost') or None}
        gear.log_service(db, bike_id, f.get('action'), f.get('date') or None, f.get('part', type=int) or None, f.get('cost') or None, f.get('notes'), new_part)
        db.commit()
        gear.evaluate_alerts(db)
        db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return _flash_redirect(url_for('gear.bike', bike_id=bike_id), e)
    return redirect(url_for('gear.bike', bike_id=bike_id) + '#log')


@bp.route('/log/<int:log_id>/delete', methods=['POST'])
def log_delete(log_id):
    db = get_db()
    row = db.execute('SELECT bikeId FROM ServiceLog WHERE id=?', [log_id]).fetchone()
    if not row:
        abort(404)
    gear.delete_log(db, log_id)
    db.commit()
    return redirect(url_for('gear.bike', bike_id=row['bikeId']) + '#log')


# ---------- kit: shoes and the other gear that isn't a bike (services/kit.py) ----------
def _kit_or_404(kit_id):
    k = kit.get(get_db(), kit_id)
    if not k:
        abort(404)
    return k


def _sport_choices(db, rider_id, have=(), usual=True):
    """The sports a default can be set for: the rider's own non-ride sports, most done first, then the usual ones (unless usual=False), then any
    already picked."""
    from services.sports import is_ride
    seen, out = {kit.COMMUTE}, []
    rows = db.execute('SELECT sportType, COUNT(*) n FROM Activity WHERE riderId=? GROUP BY sportType ORDER BY n DESC', [rider_id]).fetchall()
    for s in [r['sportType'] for r in rows if not is_ride(r['sportType'])] + (kit.DEFAULT_SPORTS if usual else []) + list(have):
        key = kit.sport_key(s)
        if s and key and key not in seen:
            seen.add(key)
            out.append((key, s))
    return out


def _by_family(choices):
    """[(key, sport)] grouped as the sport tree has them (services/sports.TREE): [{key, label, icon, sports: [(key, label)]}], the families in
    the tree's order and each one's sports in theirs. The Gear page's "default for" ticks a whole family at once."""
    from services import sports
    by = {}
    for key, s in choices:
        by.setdefault(sports.family(s), []).append((key, s))
    return [{'key': f, 'label': sports.family_label(f), 'icon': sports.family_icon(f),
             'sports': [(key, sports.menu_label(s) if sports.canonical(s) in sports.MENU_LABELS else default_label(key))
                        for key, s in sorted(ss, key=lambda ks: sports.sport_order(ks[1]))]}
            for f, ss in sorted(by.items(), key=lambda kv: sports.family_order(kv[0]))]


@bp.route('/kit/new')
@bp.route('/kit/<int:kit_id>/edit')
def kit_form(kit_id=None):
    db = get_db()
    k = _kit_or_404(kit_id) if kit_id else None
    units = _units()
    rid = k['riderId'] if k else _rider_id()
    have = kit.defaults_of(db, kit_id) if k else []
    taken = {s: kid for s, kid in kit.defaults(db, rid).items() if kid != kit_id}
    names = {x['id']: x['name'] for x in kit.list_kit(db, rid, include_retired=True)}
    sports = [(kit.COMMUTE, 'Commutes')]
    sport_tree = _by_family(_sport_choices(db, rid, have))
    return render_template('gear_form.html', what='kit', sport_tree=sport_tree, item=k, kinds=kit.KINDS, units=units, rid=rid, error=request.args.get('error'),
                           kind=(k['kind'] if k else request.args.get('kind') or 'shoes'), sports=sports, have=set(have),
                           taken={s: names.get(kid, '') for s, kid in taken.items()}, retired=bool(k and k['retiredOn']),
                           start_disp=_disp_dist(k['startMeters'], units) if k and k['startMeters'] else '',
                           replace_disp=(_disp_dist(k['replaceAtM'], units) if k['replaceAtM'] else '') if k else _disp_dist(kit.REPLACE_DEFAULT_M['shoes'], units))


@bp.route('/kit/save', methods=['POST'])
def kit_save():
    db = get_db()
    f = request.form
    units = _units()
    kit_id = f.get('id', type=int)
    try:
        start = gear.to_meters(f['start'], units) if f.get('start') not in (None, '') else 0
        if 'replace' in f:
            replace = gear.to_meters(f['replace'], units) if f['replace'] != '' else 0      # blank: never
        else:                                           # Gear maintenance off: the form has no replace-at, and what was set stays
            replace = (_kit_or_404(kit_id)['replaceAtM'] or 0) if kit_id else 0
        fields = dict(name=f.get('name'), kind=f.get('kind'), brand=f.get('brand'), model=f.get('model'), boughtOn=f.get('boughtOn'),
                      startMeters=start, replaceAtM=replace, notes=f.get('notes'))
        if f.get('warnings_shown'):                     # as bike_save
            fields['noWarnings'] = not f.get('warnings')
        if kit_id:
            _kit_or_404(kit_id)
            kit.update(db, kit_id, **fields)
        else:
            kit_id = kit.create(db, _rider_id(), f.get('name'), f.get('kind') or 'shoes', f.get('brand'), f.get('model'),
                                f.get('boughtOn') or None, start, replace, f.get('notes'))
            if 'noWarnings' in fields:
                kit.update(db, kit_id, noWarnings=fields['noWarnings'])
        if not kit.get(db, kit_id)['retiredOn']:
            kit.set_defaults(db, kit_id, f.getlist('sport'))
        _photo_upload(db, 'kit', kit_id)
        kit.evaluate_alerts_for(db, kit_id)
        db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return _flash_redirect(url_for('gear.kit_form', kit_id=f.get('id', type=int)) if f.get('id') else url_for('gear.kit_form'), e)
    return redirect(url_for('gear.kit_page', kit_id=kit_id))


@bp.route('/kit/<int:kit_id>')
def kit_page(kit_id):
    db = get_db()
    k = _kit_or_404(kit_id)
    st = kit.stats(db, kit_id)
    picked = {kit.sport_key(s['sport']) for s in st['by_sport']} | set(kit.defaults_of(db, kit_id))
    assign_sports = [(key, default_label(key), key in picked) for key, s in _sport_choices(db, k['riderId'], usual=False)]
    return render_template('gear_item.html', item=_item(db, 'kit', k, st, full=True), recent=_recent(db, 'kitId', kit_id), today=gear.today().isoformat(),
                           by_year=json.dumps(st['by_year']), error=request.args.get('error'), assign_sports=assign_sports)


@bp.route('/kit/<int:kit_id>/retire', methods=['POST'])
def kit_retire(kit_id):
    db = get_db()
    _kit_or_404(kit_id)
    kit.retire(db, kit_id, request.form.get('undo') != '1')
    db.commit()
    return redirect(url_for('gear.kit_page', kit_id=kit_id))


@bp.route('/kit/<int:kit_id>/delete', methods=['POST'])
def kit_delete(kit_id):
    db = get_db()
    _kit_or_404(kit_id)
    gear.remove_photo(db, kit_id, current_app.config['DATABASE'], 'kit')
    kit.delete(db, kit_id)
    db.commit()
    return redirect(url_for('gear.index'))


@bp.route('/api/kit-assign', methods=['POST'])
def api_kit_assign():
    """JSON: {kit: id, sports: [keys], from, to, only_unassigned, dry_run}: put an item on every activity of those sports in a date range, as
    /api/assign does for a bike."""
    db = get_db()
    b = request.get_json(silent=True) or {}
    k = kit.get(db, int(b.get('kit') or 0))
    if not k:
        return jsonify({'error': 'that kit is not available'}), 404
    try:
        res = kit.assign(db, k['riderId'], k['id'], b.get('sports') or [], b.get('from') or None, b.get('to') or None,
                         bool(b.get('only_unassigned', True)), bool(b.get('dry_run')))
        if not b.get('dry_run'):
            db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return jsonify({'error': str(e)}), 400
    return jsonify(res)


@bp.route('/activity/<rid>/kit', methods=['POST'])
def activity_kit(rid):
    db = get_db()
    back = _back(url_for('activities.detail', rid=rid))
    try:
        kit.set_activity_kit(db, rid, request.form.get('kit', type=int))
        db.commit()
    except ValueError as e:
        db.rollback()
        return _flash_redirect(back, e)
    return redirect(back)


# ---------- which bike on which ride ----------
@bp.route('/ride/<rid>/bike', methods=['POST'])
def ride_bike(rid):
    db = get_db()
    bike_id = request.form.get('bike', type=int)
    back = _back(url_for('activities.detail', rid=rid))
    try:
        _set_bike(db, rid, bike_id)
    except ValueError as e:
        db.rollback()
        return _flash_redirect(back, e)
    return redirect(back)


def _set_bike(db, rid, bike_id):
    """Put one ride on a bike (or none) and commit, then see whether that brought a part due."""
    gear.set_ride_bike(db, rid, bike_id)
    db.commit()
    a = db.execute('SELECT riderId FROM Activity WHERE id=?', [rid]).fetchone()
    if bike_id and a:
        gear.evaluate_alerts(db, rider_id=a['riderId'])
        db.commit()


@bp.route('/assign')
def assign_page():
    db = get_db()
    rid = _rider_id()
    bikes = gear.list_bikes(db, rid, include_archived=True)     # retired last: old rides may have been on them
    from services import periods
    return render_template('gear_assign.html', week_start=periods.for_request().week_start, bikes=bikes, bike_names=[b['name'] + (' (retired)' if b['archived'] else '') for b in bikes], span=gear.ride_span(db, rid), rid=rid, today=gear.today().isoformat(), preselect=request.args.get('bike', type=int))


@bp.route('/api/calendar')
def api_calendar():
    rid = _rider_id()
    try:
        year, month = int(request.args['year']), int(request.args['month'])
        if not (1900 <= year <= 2100 and 1 <= month <= 12):
            raise ValueError
    except (KeyError, ValueError):
        return jsonify({'error': 'year and month are required'}), 400
    return jsonify({'days': gear.calendar_month(get_db(), rid, year, month)})


@bp.route('/api/day-rides')
def api_day_rides():
    """The rides on the days picked on the calendar (?dates=YYYY-MM-DD,...), so each can get its own bike: [{id, name, sport, when, distance,
    bike, bike_name}], at most gear.DAY_RIDES_MAX, and how many there are in all."""
    try:
        dates = [d for d in (request.args.get('dates') or '').split(',') if d]
        rides, total = gear.day_rides(get_db(), _rider_id(), dates)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'rides': rides, 'total': total})


@bp.route('/api/ride-bike', methods=['POST'])
def api_ride_bike():
    """JSON {ride: id, bike: id|null}: one ride's bike, from the calendar's list of a day's rides."""
    db = get_db()
    b = request.get_json(silent=True) or {}
    a = db.execute('SELECT a.id FROM Ride a WHERE a.id=? AND a.riderId=?', [str(b.get('ride') or ''), _rider_id()]).fetchone()
    if not a:
        return jsonify({'error': 'ride not found'}), 404
    try:
        _set_bike(db, a['id'], int(b['bike']) if b.get('bike') else None)
    except (ValueError, TypeError) as e:
        db.rollback()
        return jsonify({'error': str(e)}), 400
    return jsonify({'ok': True})


@bp.route('/api/assign', methods=['POST'])
def api_assign():
    """JSON: {bike: id|null, dates: [...], from: 'YYYY-MM-DD'|null, to: ...|null, only_unassigned: bool, dry_run: bool}. dry_run just counts."""
    db = get_db()
    b = request.get_json(silent=True) or {}
    rid = _rider_id()
    try:
        res = gear.assign_rides(db, rid, b.get('bike'), b.get('dates') or None, b.get('from') or None, b.get('to') or None, bool(b.get('only_unassigned', True)), bool(b.get('dry_run')))
        if not b.get('dry_run'):
            db.commit()
            if b.get('bike'):
                gear.evaluate_alerts(db, rider_id=rid)
                db.commit()
    except (ValueError, TypeError) as e:
        db.rollback()
        return jsonify({'error': str(e)}), 400
    return jsonify(res)
