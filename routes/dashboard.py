from calendar import month_name, monthrange
from datetime import date, datetime, timezone

from urllib.parse import urlencode

from flask import Blueprint, redirect, render_template, request, session

from database import get_db, query_db
from services import features, friend_rides, periods, sports, tz, whose
from services.dates import day_month
from services.sport_filter import SportFilter, chart_groups, speed_sql

bp = Blueprint('dashboard', __name__)


def _weekly_data(rider_id, sf=None, p=None):
    """The last 12 weeks of the sports the filter leaves in: totals, and the same per stat group ('by') for the stacked bars. Without a filter, rides
    only (the phone app's weekly bars). The week's own distance is None when the sports don't share one: a swim's doesn't add to a ride's.
    rider_id is one rider's id or a list of them (the Friends list). A week is the viewer's (services/periods, p: their Prefs): 7 days back to
    back ending today, so the last bar is the past 7 days, or calendar weeks from their chosen day."""
    ids = rider_id if isinstance(rider_id, (list, tuple)) else [rider_id]
    blocks = periods.blocks('week', 12, p or periods.resolve(ids[0]), tz.today())
    first, last = blocks[0].first, blocks[-1].last
    clause, cparams = sf.sql() if sf else (sports.RIDE_SQL, [])
    rows = query_db(
        f"SELECT date(startDateLocal) AS d, sportType, distance, movingTime, {sports.climb_sql()} AS totalElevationGain, calories FROM Activity "
        f"WHERE riderId IN ({','.join('?' * len(ids))}) AND date(startDateLocal) BETWEEN ? AND ? AND {clause}",
        ids + [first.isoformat(), last.isoformat()] + cparams,
    )
    keys = ('dist_m', 'secs', 'elev_m', 'cals')
    weeks = [{'label': b.dates, 'from': b.first.isoformat(), 'to': b.last.isoformat(),   # metres: the page shows them in the rider's units
              'current': i == len(blocks) - 1, 'by': {}, **dict.fromkeys(keys, 0)} for i, b in enumerate(blocks)]
    for r in rows:
        w = weeks[(date.fromisoformat(r['d']) - first).days // 7]           # every block is 7 days, back to back
        g = w['by'].setdefault(sports.stat_group(r['sportType']), dict.fromkeys(keys, 0))
        for k, v in zip(keys, (r['distance'], r['movingTime'], r['totalElevationGain'], r['calories'])):
            g[k] += v or 0
            w[k] += v or 0
    for w in weeks:
        for t in [w] + list(w['by'].values()):
            for k in keys:
                t[k] = round(t[k])
        if sf and not sf.group:
            w['dist_m'] = None
    return weeks


def _name(a):
    """A walk or run without a name of its own gets "Morning walk"."""
    if (a['name'] or '').strip() or sports.is_ride(a['sportType']):
        return a['name']
    from services.workouts import label
    return label({'name': None, 'sport': a['sportType'], 'startDateLocal': a['startDateLocal']})


def _group_totals(where, params, sf, link):
    """Each stat group's activities, distance and time under the same filters, for the "every sport" headline (no one mixed distance)."""
    out = {}
    for r in query_db(f"SELECT a.sportType, COUNT(*) AS n, SUM(a.distance) AS dist, SUM(a.movingTime) AS secs FROM Activity a "
                      f"WHERE {' AND '.join(where)} GROUP BY a.sportType", params):
        g = out.setdefault(sports.stat_group(r['sportType']), {'n': 0, 'dist': 0, 'secs': 0})
        g['n'] += r['n']; g['dist'] += r['dist'] or 0; g['secs'] += r['secs'] or 0
    return [dict(v, group=k, label=sports.stat_label(k), icon=sports.STAT_ICONS.get(k, ''), href=link(group=k))
            for k, v in sorted(out.items(), key=lambda kv: -kv[1]['secs'])]


def dist_filters(args):
    """The search form's distance range, typed in the rider's unit: (min text, max text, min metres or None, max metres or None). Old links that
    still say min_mi / max_mi are read as miles."""
    from services import units
    out = []
    for new, old in (('min_dist', 'min_mi'), ('max_dist', 'max_mi')):
        text, system = (args.get(new) or '').strip(), None
        if not text and (args.get(old) or '').strip():
            text, system = args.get(old).strip(), 'imperial'
        try:
            metres = units.to_metres(text, system) if text else None
        except ValueError:
            metres = None
        out.append((text, metres))
    return out[0][0], out[1][0], out[0][1], out[1][1]


def climb(a):
    """An activity row's climb as it adds to a total: none on the water (services/sports.has_climbing). Takes the dashboard's rows (sportType)
    and rows that carry the sport as `sport`."""
    keys = a.keys()
    sport = a['sportType'] if 'sportType' in keys else (a['sport'] if 'sport' in keys else None)
    return (a['totalElevationGain'] or 0) if sports.has_climbing(sport) else 0


def _group_activities(activities):
    today = date.today()
    tree = {}

    for a in activities:
        raw = str(a['startDateLocal'])[:19]
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            continue
        y, m, d = dt.year, dt.month, dt.day
        tree.setdefault(y, {}).setdefault(m, {}).setdefault(d, []).append(a)

    result = []
    for year in sorted(tree, reverse=True):
        yr_rides = yr_dist = yr_elev = 0
        months = []
        for mo in sorted(tree[year], reverse=True):
            mo_rides = mo_dist = mo_elev = 0
            days = []
            mo_secs = 0
            for dy in sorted(tree[year][mo], reverse=True):
                acts = tree[year][mo][dy]
                d_dist = sum(a['distance'] or 0 for a in acts)
                d_elev = sum(climb(a) for a in acts)
                d_secs = sum(a['movingTime'] or 0 for a in acts)
                dt_day = datetime(year, mo, dy)
                days.append({
                    'label':      day_month(dt_day),
                    'from':       dt_day.date().isoformat(),
                    'activities': acts,
                    'count':      len(acts),
                    'dist':       d_dist,
                    'elev':       d_elev,
                    'secs':       d_secs,
                })
                mo_rides += len(acts)
                mo_dist  += d_dist
                mo_elev  += d_elev
                mo_secs  += d_secs
            months.append({
                'name':       month_name[mo],
                'from':       date(year, mo, 1).isoformat(),
                'to':         date(year, mo, monthrange(year, mo)[1]).isoformat(),
                'num':        mo,
                'days':       days,
                'count':      mo_rides,
                'dist':       mo_dist,
                'elev':       mo_elev,
                'secs':       mo_secs,
                'is_current': year == today.year and mo == today.month,
            })
            yr_rides += mo_rides
            yr_dist  += mo_dist
            yr_elev  += mo_elev
        result.append({
            'year':       year,
            'months':     months,
            'count':      yr_rides,
            'dist':       yr_dist,
            'elev':       yr_elev,
            'secs':       sum(m['secs'] for m in months),
            'is_current': year == today.year,
        })
    return result


@bp.route('/')
def index():
    return redirect('/dashboard')


FRIENDS = whose.FRIENDS     # ?rider=friends on the dashboard and Activities: every friend's activities together, newest first, read-only


def _riders(args, friends=False):
    """(every rider, the rider shown, their id): ?rider= as whose.viewable allows it, or the request's own rider. With friends (the activity
    list's pages), ?rider=friends gives a stand-in for every friend synced here together, {'id': 'friends', 'name': 'Friends', 'isDefault': 0,
    'avatarPath': None, 'ids': [their rider ids]}, and no id: see _ids. Another rider who lives here is never one of them
    (services/friend_rides.friend_riders). With no friend synced it's the request's own rider, as for any rider that isn't there."""
    all_riders = query_db(f'SELECT * FROM Rider WHERE {whose.shown("id")} ORDER BY isDefault DESC, name')   # never a leftover
    view = whose.viewable(args.get('rider'), friends=friends) or whose.viewable(None)
    if not features.on('friends'):                     # Friends off: no friend's riders to pick, and ?rider= one of them is your own list
        mine = set(friend_rides.friend_riders(get_db()))
        all_riders = [r for r in all_riders if r['id'] not in mine]
        if view.how in (whose.FRIEND, whose.FRIENDS):
            view = whose.viewable(None)
    if view.how == whose.FRIENDS:
        return all_riders, {'id': FRIENDS, 'name': 'Friends', 'isDefault': 0, 'avatarPath': None, 'ids': list(view.ids)}, None
    active_rider = query_db('SELECT * FROM Rider WHERE id=?', [view.id], one=True) if view.id is not None else None
    return all_riders, active_rider, view.id


def _rider_args(active_rider):
    return [] if not active_rider or active_rider['isDefault'] else [('rider', active_rider['id'])]


def _is_friends(active_rider):
    return bool(active_rider) and active_rider['id'] == FRIENDS


def _ids(active_rider, rid):
    """The rider ids whose activities the list shows: the one rider's, or every friend's for the Friends list."""
    return list(active_rider['ids']) if _is_friends(active_rider) else [rid]


def _whose_sql(ids):
    """(condition on a.riderId, params) for these riders. A friend's activity that starts more than a day ahead (sanity.future_start: a clock that
    was wrong, sent by a friend on a version that still shares them) is left out, as it would top the list until then; it keeps its own page.
    Your own stays, flagged for you to fix."""
    from services import sanity
    whose, params = f"a.riderId IN ({','.join('?' * len(ids))})", list(ids)
    friends = friend_rides.friend_riders(get_db())
    theirs = [i for i in ids if i in friends]
    if theirs:
        held, held_args = sanity.not_future_sql(get_db(), f"riderId IN ({','.join('?' * len(theirs))})", theirs, col='a.id')
        whose, params = f'{whose} AND {held}', params + held_args
    return whose, params


def _activities(where, params, order='a.startDateLocal DESC', limit=None, offset=0):
    """The history list's activities under these filters, newest first or in `order`, all of them or a page."""
    page = f' LIMIT {int(limit)} OFFSET {int(offset)}' if limit else ''
    rows = query_db(f'''
        SELECT a.id, a.name, a.sportType, a.startDateLocal, a.distance, a.movingTime,
               a.totalElevationGain, {speed_sql('a.')} AS averageSpeed, a.averageWatts, a.averageHeartrate,
               a.city, a.country, a.aiKudos, a.uplift, a.flagReason, a.flagDismissed,
               r.name AS riderName, r.avatarPath AS riderAvatar, r.isDefault AS riderIsDefault,
               r.id AS riderId
        FROM Activity a
        LEFT JOIN Rider r ON r.id = a.riderId
        WHERE {' AND '.join(where)}
        ORDER BY {order}{page}
    ''', params)
    return [dict(a, name=_name(a), isRide=sports.is_ride(a['sportType'])) for a in rows]


@bp.route('/dashboard/history')
def history():
    """The days of one stretch of the history tree (a month, from= to=), drawn when it is opened: the dashboard draws only the open month, so it
    doesn't carry every activity ever recorded. Same rider, sport and gear filter as the dashboard it came from."""
    _, active_rider, rid = _riders(request.args, friends=True)
    ids = _ids(active_rider, rid)
    sf = SportFilter(get_db(), ids, request.args)
    gf = _gear_filter(get_db(), rid, request.args.get('gear', '').strip())
    date_from, date_to = request.args.get('from', '').strip(), request.args.get('to', '').strip()
    clause, cparams = sf.sql('a.sportType')
    whose, wparams = _whose_sql(ids)
    where, params = [whose, clause], wparams + cparams
    if gf['sql']:
        where.append(gf['sql']); params += gf['params']
    if date_from:
        where.append('date(a.startDateLocal) >= ?'); params.append(date_from)
    if date_to:
        where.append('date(a.startDateLocal) <= ?'); params.append(date_to)
    days = [d for yr in _group_activities(_activities(where, params)) for mo in yr['months'] for d in mo['days']]
    rider_query = urlencode(_rider_args(active_rider) + sf.args() + gf['args'])
    return render_template('_history_days.html', days=days, sf=sf, rider_query=rider_query, list_path='/dashboard', row_picker=gf['row_picker'],
                           gear_pickers=gf['pickers'], back_url='/dashboard' + ('?' + rider_query if rider_query else ''))


def _gear_filter(db, rid, value):
    """The list's gear filter, from ?gear=: none (no gear: a ride with no bike, or anything else with no shoes or other kit in a sport that has
    some), bike-none, kit-none (services/gear.no_gear_sql), bike-<id> or kit-<id>. Returns {value, sql (None for no filter), params, args (to keep it on links), choices
    for the form as [(group, [(value, label)])], row_picker (a bike or kit picker on each row, to deal with them one by one), pickers (the
    rider's bikes and kit for it, the retired ones last: an old activity may have been on one)}."""
    from services import gear, kit
    if rid is None:                                     # the Friends list: gear is one rider's own
        return dict(value='', sql=None, params=[], args=[], choices=[], row_picker=False, pickers={'bike': [], 'kit': []})
    bikes = gear.list_bikes(db, rid, include_archived=True)
    items = kit.list_kit(db, rid, include_retired=True)
    choices = [('', [('none', 'No gear (every sport)')])] if bikes or items else []
    if bikes:
        choices.append(('Bikes', [('bike-none', 'Rides with no bike')] + [(f"bike-{b['id']}", b['name'] + (' (retired)' if b['archived'] else '')) for b in bikes]))
    if items:
        choices.append(('Shoes and other gear', [('kit-none', 'Other sports with no gear')] + [(f"kit-{k['id']}", k['name'] + (' (retired)' if k['retiredOn'] else '')) for k in items]))
    out = dict(value='', sql=None, params=[], args=[], choices=choices, row_picker=False,
               pickers={'bike': bikes, 'kit': items})
    kind, _, which = (value or '').partition('-')
    if value in gear.NO_GEAR:
        sql, params = gear.no_gear_sql(db, rid, value)
        out.update(value=value, sql=sql, params=params, row_picker=True)
    elif kind in ('bike', 'kit') and which.isdigit():
        out.update(value=value, sql=f'a.{kind}Id = ?', params=[int(which)])
    if out['value']:
        out['args'] = [('gear', out['value'])]
    return out


def _open_newest(grouped):
    """Open the newest year and month of a history tree that has nothing in the current one (on the 1st, before anything's recorded, or a
    gear filter's list), so it starts on something; the other months are still fetched when they're opened."""
    if grouped and not any(y['is_current'] for y in grouped):
        grouped[0]['is_current'] = True
    for y in grouped:
        if y['is_current'] and y['months'] and not any(m['is_current'] for m in y['months']):
            y['months'][0]['is_current'] = True
    return grouped


def _gear_types(db, rid, value, sf, link):
    """For a "no gear" list: [(sport, n, link to that sport alone, active)] of the activities it has, the "All" link first (sport None)."""
    from services import gear
    if not value:
        return []
    counts = gear.no_gear_counts(db, rid, value)
    if not counts:
        return []
    names = [s for s, _ in sf.sports]
    only = sf.kept[0] if len(sf.kept) == 1 else None
    return [(None, sum(n for _, n in counts), link([]), not sf.skip)] + \
           [(s, n, link([x for x in names if x != s]), s == only) for s, n in counts]


UPLIFT_WAIT_S = 8      # the most the "Might be an uplift day" filter spends looking at tracks not worked out yet before the list shows


def _page_numbers(page, pages):
    """The pager's page numbers: the first, the last and those around this one, None where some are left out."""
    near = sorted({1, pages} | set(range(max(1, page - 2), min(pages, page + 2) + 1)))
    out = []
    for n in near:
        if out and n - out[-1] == 2:
            out.append(n - 1)                           # a gap of one page is that page
        elif out and n - out[-1] > 2:
            out.append(None)
        out.append(n)
    return out


def _per_page():
    """How many activities the Activities table has to a page: per= when it's chosen, then remembered for this login, so no link has to carry it.
    One of activity_filters.PER_PAGE, or None while nothing's been chosen (PAGE)."""
    from services.activity_filters import PER_PAGE
    per = request.args.get('per')
    if per in PER_PAGE:
        session['per_page'] = per
    else:
        per = session.get('per_page')
    return per if per in PER_PAGE else None


def _shown_columns():
    """The keys of the Activities table's columns to show, in their order: cols= (one for each, and an empty one so that none ticked still says so) when they're
    picked, then remembered for this login as _per_page is; until then the ones COLUMNS shows."""
    from services.activity_filters import COLUMNS
    if 'cols' in request.args:
        keys = {c[0] for c in COLUMNS}
        session['columns'] = [k for k in dict.fromkeys(request.args.getlist('cols')) if k in keys]
    if 'columns' in session:
        return session['columns']
    return [c[0] for c in COLUMNS if c[4]]


def _activity_list(args, list_path, table=False):
    """The activity list's filters and rows, shared by the dashboard and the Activities page: (the template's values, where, params, the rider
    links' args). Name, dates, distance, gear, the sports left in (services/sport_filter), what each has, where it came from and the order
    (services/activity_filters) all come from the URL, so a filtered list can be linked. With table (the Activities page) it's always one
    table of every year's, a page at a time, whose headings sort it. Otherwise (the dashboard) a search or one of the more filters gives one flat
    list, a page at a time, and with none it's the history tree. ?rider=friends lists every friend's activities together, each row with its rider's
    avatar: nothing on it can be changed here, so it has no Select bar, gear filter or "change the type of all results"."""
    from services import together
    from services.activity_filters import COLUMNS, PAGE, PER_PAGE, ActivityFilters, worlds_been_in
    all_riders, active_rider, rid = _riders(args, friends=True)
    ids       = _ids(active_rider, rid)
    q         = args.get('q', '').strip()
    date_from = args.get('from', '').strip()
    date_to   = args.get('to', '').strip()
    min_dist, max_dist, min_m, max_m = dist_filters(args)
    sf        = SportFilter(get_db(), ids, args)     # the sports left in, for the totals, the chart and the list alike
    gf        = _gear_filter(get_db(), rid, args.get('gear', '').strip())    # kept in the dashboard's history tree: a gear filter's list is by month there
    theirs    = _whose_sql(ids)                      # with= and world= offer whoever these riders' activities were done with, and the Zwift worlds they were in
    af        = ActivityFilters(args, together.people(get_db(), *theirs), worlds_been_in(get_db(), *theirs))
    uplift_left = 0
    if af.check == 'uplift':                            # the days the start-up pass and imports haven't worked out yet (services/checks/uplift.fill)
        from services.checks import uplift
        uplift_left = uplift.fill(get_db(), seconds=UPLIFT_WAIT_S)
    elif af.check in ('sport', 'merged_gear'):            # their evidence changes as copies are set aside and swapped (services/checks.refresh)
        from services import checks
        checks.refresh(get_db(), rid if isinstance(rid, int) else None, af.check)
    is_filtered = any([q, date_from, date_to, min_dist, max_dist]) or af.flat
    flat = table or is_filtered

    whose, params = theirs[0], list(theirs[1])
    where  = [whose]
    if q:
        where.append('a.name LIKE ?');  params.append(f'%{q}%')
    if date_from:
        where.append('date(a.startDateLocal) >= ?'); params.append(date_from)
    if date_to:
        where.append('date(a.startDateLocal) <= ?'); params.append(date_to)
    if min_m is not None:
        where.append('a.distance >= ?'); params.append(min_m)
    if max_m is not None:
        where.append('a.distance <= ?'); params.append(max_m)
    if gf['sql']:
        where.append(gf['sql']); params += gf['params']
    clause, cparams = sf.sql('a.sportType')
    where.append(clause); params += cparams
    where += af.sql()

    rider_args = _rider_args(active_rider)
    def link(skip=None, group=None):
        args_ = rider_args + sf.args(skip, group) + gf['args'] + af.args()
        return list_path + ('?' + urlencode(args_) if args_ else '')

    total, ids, page = None, [], 1
    per, size = _per_page() if table else None, PAGE
    if flat:                                            # one flat list, a page at a time
        ids = [r[0] for r in query_db(f"SELECT a.id FROM Activity a WHERE {' AND '.join(where)}", params)]
        total = len(ids)
        if per:
            size = max(1, total) if per == 'all' else int(per)
        page = min(af.page, max(1, -(-total // size)))    # an old link past the end: the last page
        activities = _activities(where, params, af.order, size, (page - 1) * size)
    else:
        activities = _activities(where, params)
    pages = -(-(total or 0) // size)
    keep = rider_args + sf.args() + gf['args'] + af.args() + [(k, v) for k in ('q', 'from', 'to', 'min_dist', 'max_dist') for v in [args.get(k, '').strip()] if v]
    page_url = lambda n: list_path + '?' + urlencode(keep + ([('page', n)] if n > 1 else [])) + '#ride-history'
    def sort_url(key):                                  # this list in another order, from its first page
        args_ = [(k, v) for k, v in keep if k != 'sort'] + ([('sort', key)] if key != 'newest' else [])
        return list_path + ('?' + urlencode(args_) if args_ else '') + '#ride-history'
    # the table's headings: (key, label, link, aria-sort when it's the order now, whether a click gives the biggest or newest first)
    shown, by_key = _shown_columns() if table else [], {c[0]: c for c in COLUMNS}
    columns = [(key, label, sort_url(back if af.sort == first else first), {first: 'descending', back: 'ascending'}.get(af.sort), af.sort != first)
               for key, label, first, back, _ in (by_key[k] for k in shown)]
    ctx = dict(
        table=table, flat=flat, columns=columns,
        per_page=per or str(PAGE), per_choices=PER_PAGE, 
        col_choices=[(k, by_key[k][1], k in shown) for k in shown + [k for k in by_key if k not in shown]],     # the menu: the ones shown in their order, then the rest
        picker_keep=keep,     # what the per-page and column pickers' forms keep in the address
        rid=rid,
        list_path=list_path,
        back_url=list_path + '?' + urlencode(list(args.items(multi=True))),
        sport_choices=[('Ride', 'Ride'), ('MountainBikeRide', 'Mountain bike ride'), ('GravelRide', 'Gravel ride'), ('VirtualRide', 'Indoor ride'), ('Walk', 'Walk'), ('Run', 'Run'), ('VirtualRun', 'Indoor run'), ('Hike', 'Hike')],
        activities=activities,
        grouped=_open_newest(_group_activities(activities)) if not flat else [],
        search_results=activities if flat else [],
        result_ids=ids, result_total=total, af=af, uplift_left=uplift_left,
        narrowed=any([q, date_from, date_to, min_dist, max_dist]) or bool(af.on),     # not merely in another order: "change the type of all results" is offered
        page=page, pages=pages, prev_url=page_url(page - 1) if page > 1 else None, next_url=page_url(page + 1) if page < pages else None,
        page_links=[n and (n, page_url(n)) for n in _page_numbers(page, pages)],
        is_filtered=is_filtered,
        q=q, date_from=date_from, date_to=date_to,
        min_dist=min_dist, max_dist=max_dist,
        gear=gf['value'], gear_choices=gf['choices'], row_picker=gf['row_picker'], gear_pickers=gf['pickers'],
        gear_types=_gear_types(get_db(), rid, gf['value'], sf, link),
        sf=sf,
        sport_links=[(label, icon, link(group=g), active) for label, icon, g, active in sf.shortcuts()],
        all_riders=all_riders,
        active_rider=active_rider,
        friends_list=_is_friends(active_rider),
        friend_riders=len(friend_rides.friend_riders(get_db())) if features.on('friends') else 0,     # the Friends button is offered once two have synced
        rider_query=urlencode(rider_args + sf.args() + gf['args'] + af.args()),     # kept on every link the page makes: the rider, the sports left out, the gear, the more filters
        clear_url=list_path + ('?' + urlencode(rider_args + sf.args()) if rider_args or sf.args() else ''),     # Clear drops the search and the gear
    )
    return ctx, where, params, link


def remember_list(label):
    """Note this list page and its filters as the way back from an activity (the crumb on templates/activity.html), so going back from an activity
    (after any Prev and Next) lands on the list as it was left. A one-off notice (error=) isn't kept."""
    args = [(k, v) for k, v in request.args.items(multi=True) if k != 'error']
    session['list_back'] = {'label': label, 'url': request.path + ('?' + urlencode(args) if args else '')}


def _old_filter():
    """A redirect to the same list with a filter's old name (services/activity_filters.OLD_ARGS: uplift=maybe, climb=check) put as it is
    now, from a link or bookmark made before the checks moved onto services/checks; None when there's none."""
    from services.activity_filters import OLD_ARGS
    args = list(request.args.items(multi=True))
    new = [OLD_ARGS.get((k, v), (k, v)) for k, v in args]
    if new == args:
        return None
    new = list(dict.fromkeys(new))                      # check=uplift once, if it was there as well
    return redirect(request.path + '?' + urlencode(new))


@bp.route('/activities')
def activities_page():
    """Every activity, rides and the rest together, of every year, in one table that sorts by its headings (_activity_list with table)."""
    old = _old_filter()
    if old:
        return old
    ctx, where, params, _ = _activity_list(request.args, '/activities', table=True)
    remember_list('Activities')
    totals = query_db(f"SELECT COUNT(*) AS n, SUM(a.movingTime) AS secs, SUM(a.calories) AS kcal FROM Activity a WHERE {' AND '.join(where)}",
                      params, one=True)
    st = query_db('SELECT units FROM Settings WHERE id=1', one=True)
    return render_template('activities.html', totals=totals, today=tz.today().isoformat(), now=tz.now().strftime('%H:%M'),
                           units=(st['units'] if st and st['units'] else 'imperial'), error=request.args.get('error'),
                           can_add=bool(ctx['rid']) and not friend_rides.is_friend_rider(get_db(), ctx['rid']),
                           **ctx)


@bp.route('/activities/new', methods=['POST'])
def activities_new():
    """An activity typed in by hand (services/manual_activity.py), for the rider whose list it was added from."""
    from services import manual_activity
    f = request.form
    _, rider, rid = _riders(f)
    back = '/activities' + ('?' + urlencode(_rider_args(rider)) if _rider_args(rider) else '')
    km = f.get('unit') == 'km'
    try:
        if not rider or friend_rides.is_friend_rider(get_db(), rider['id']):
            raise ValueError("that athlete's activities come from their own Headwind")
        dur = (float(f.get('hours') or 0) * 3600) + (float(f.get('minutes') or 0) * 60)
        dist = float(f.get('distance') or 0) * (1000 if km else 1609.344)
        elev = float(f['elevation']) * (1 if km else 0.3048) if f.get('elevation') else None
        manual_activity.create(get_db(), rider['id'], f.get('sport'), f"{f.get('date')}T{(f.get('time') or '12:00')[:5]}:00", dur, dist, elev,
                               f.get('calories') or None, f.get('name'), f.get('notes'))
    except (ValueError, TypeError) as e:
        return redirect(back + ('&' if '?' in back else '?') + urlencode({'error': str(e)}))
    from routes.api_v1 import _refresh_after_change
    _refresh_after_change(sports.kind(f.get('sport')))
    return redirect(back)


@bp.route('/workouts')
def workouts_page():
    """The Workouts page went into Activities: an old link or bookmark lands on the Activities list with the rides left out, keeping its filters."""
    _, rider, rid = _riders(request.args)
    sf = SportFilter(get_db(), rid, request.args)
    args = [(k, v) for k in ('q', 'from', 'to', 'min_dist', 'max_dist') for v in request.args.getlist(k) if v]
    if request.args.get('sport'):
        args.append(('sport', request.args['sport']))           # one sport, matched on part of its name (services/sport_filter)
    else:
        args += sf.args([s for s, _ in sf.sports if sports.stat_group(s) == 'ride'])
    args = _rider_args(rider) + args
    return redirect('/activities' + ('?' + urlencode(args) if args else ''))


@bp.route('/dashboard')
def dashboard():
    old = _old_filter()
    if old:
        return old
    athlete = query_db('SELECT * FROM Athlete LIMIT 1', one=True)

    ctx, where, params, link = _activity_list(request.args, '/dashboard')
    active_rider, sf, rid = ctx['active_rider'], ctx['sf'], ctx['rid']
    ids = _ids(active_rider, rid)
    whose, wparams = _whose_sql(ids)

    # The headline numbers are for the sports left in. A distance only when they all share one (sf.group): a swim's doesn't add to a ride's.
    totals = query_db(f'''
        SELECT COUNT(*) as rides, SUM(a.distance) as dist,
               SUM({sports.climb_sql('a.totalElevationGain', 'a.sportType')}) as elev, SUM(a.movingTime) as secs,
               SUM(a.calories) as cals
        FROM Activity a
        WHERE {' AND '.join(where)}
    ''', params, one=True)
    group_totals = [] if sf.group else _group_totals(where, params, sf, link)

    # Speed (or pace) per activity this year: only when the sports left in share one, so a walk's pace never sits on a line of ride speeds.
    year_speed = []
    if sf.group:
        fclause, fparams = sf.sql('a.sportType')
        year_speed = [
            {'id': r['id'], 'd': r['d'], 'mps': float(r['mps']), 'name': _name(r)}
            for r in query_db(
                f"SELECT a.id, date(a.startDateLocal) as d, {speed_sql('a.')} AS mps, a.name, a.sportType, a.startDateLocal FROM Activity a "
                f"WHERE {whose} AND strftime('%Y', a.startDateLocal) = strftime('%Y', 'now') AND {speed_sql('a.')} > 0 AND {fclause} "
                f"ORDER BY a.startDateLocal",
                wparams + fparams,
            )
        ]

    recovery = None
    if active_rider and active_rider['isDefault'] and features.on('recovery'):
        from services import health
        recovery = health.latest_recovery(active_rider['id'])      # Garmin's, or Apple Health's for a rider without one

    # Live-ish current conditions from Home Assistant (services/homeassistant.sync_weather, refreshed
    # every ~5 min by the background heartbeat) — stale beyond a few hours means HA/the entity is
    # probably unreachable, so hide it rather than show a misleading old reading.
    weather = None
    ha_row = query_db(
        'SELECT haWeatherCondition, haWeatherTempC, haWeatherUpdatedAt FROM Settings WHERE id=1', one=True
    )
    if ha_row and ha_row['haWeatherCondition'] and ha_row['haWeatherUpdatedAt']:
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(ha_row['haWeatherUpdatedAt'])
            if age.total_seconds() < 3 * 3600:
                weather = {'condition': ha_row['haWeatherCondition'], 'temp_c': ha_row['haWeatherTempC']}
        except ValueError:
            pass

    if _is_friends(active_rider):                       # the Friends list: what follows is one rider's own, and none of it is changed here
        return render_template('dashboard.html', athlete=athlete, totals=totals, group_totals=group_totals, weekly=_weekly_data(ids, sf),
                               year_speed=year_speed, chart_groups=chart_groups(sf.groups), now=date.today(), weather=weather, **ctx)

    # One friend's own list: their activities are changed on their Headwind, not here, so none of the things to fix below is offered.
    gear_due, blips, own = [], 0, {}
    friend_view = friend_rides.is_friend_rider(get_db(), rid)     # the heading names whose dashboard it is, with no greeting: it isn't them looking
    if not friend_view:
        if features.on('maintenance'):                 # the due list is maintenance's
            try:
                from services import gear
                from services import kit
                gear_due = (kit.due_items(get_db(), rid, include_soon=False) + gear.due_items(get_db(), rid, include_soon=False))[:4]   # shoes and the like, then bike parts
            except Exception:
                gear_due = []
        from services import checks, news, notices, page_facts
        before = get_db().total_changes
        checks.refresh(get_db(), rid)                       # the bar never does: the sport's and the gear's counts are brought up to date here
        if get_db().total_changes != before:
            page_facts.forget()
        own['notice_list'] = notices.current()              # in full, in place of the bar
        own['news_link'] = news.any_kept(get_db())          # to the News page, once there's something on it
        if any(n['key'] == 'check:looks_wrong' for n in own['notice_list']):
            from services import sanity
            blips = len(sanity.blip_ids(get_db(), rid))     # "looks wrong"'s line offers to delete them all

    from services import challenges, goals
    rider_goals = goals.goals(get_db(), rid) if features.on('goals') else []
    rider_challenges = challenges.challenges(get_db(), rid) if features.on('challenges') else []
    live_challenges = [c for c in rider_challenges if c['status'] == 'on' and c['joined']]
    invitations = sum(1 for c in rider_challenges if c['invitation'] and c['status'] != 'finished')

    return render_template(
        'dashboard.html',
        friend_view=friend_view,
        gear_due=gear_due,
        blips=blips,
        **own,
        rider_goals=rider_goals,
        live_challenges=live_challenges,
        invitations=invitations,
        garmin_full=bool(query_db("SELECT 1 FROM Settings WHERE id=1 AND garminSyncMode='full'", one=True)),
        athlete=athlete,
        totals=totals,
        group_totals=group_totals,
        weekly=_weekly_data(rid, sf),
        year_speed=year_speed,
        chart_groups=chart_groups(sf.groups),
        now=date.today(),
        recovery=recovery,
        weather=weather,
        **ctx,
    )
