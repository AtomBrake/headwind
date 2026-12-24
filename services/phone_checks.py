"""What the checks found (services/checks), as the phone API gives it beyond a finding's own words (routes/api_v1, api 17): where to pick a
finding out on the activity's map and charts (add_places), the activity's history (changes), and the To check list (listed)."""
from database import query_db

MAX_RUNS = 5                       # of one spike's places, as the web page's Show on the map (templates/_check_looks_wrong.html)
LINE_POINTS = 200                  # of a stretch's line on the map
STATUSES = ('open', 'fixed', 'auto', 'kept')


def _data(streams, key):
    return (streams.get(key) or {}).get('data') or []


def _first_at(values, at):
    """The first index whose value is `at` or more (static/js/activity.js distToCoord, timeToCoord): the last when there is none."""
    return next((i for i, v in enumerate(values) if v is not None and v >= at), len(values) - 1)


def _spans(f, streams):
    """[(label, i0, i1)] of one finding: a climb's stretches, the readings behind a top speed or heart rate, an uplift day's climbs."""
    from services import units
    dist, time = _data(streams, 'distance'), _data(streams, 'time')
    if f['kind'] == 'climb' and dist:
        return [(f"{units.dist(s['start_m']):,.1f} to {units.fmt_dist(s['end_m'])}", _first_at(dist, s['start_m']), _first_at(dist, s['end_m']))
                for s in f['climb']['stretches']]
    if f['kind'] == 'looks_wrong':
        found = [(s['kind'], r) for s in f['looks_wrong']['spikes'] for r in s['runs'][:MAX_RUNS]]
        return [(('the heart rate ' if kind == 'hr' and len(found) > 1 else '') + r['at'], r['i0'], r['i1']) for kind, r in found]
    if f['kind'] == 'uplift' and time:
        return [('+' + _clock(c['t0']), _first_at(time, c['t0']), _first_at(time, c['t1'])) for c in f['uplift']['climbs']]
    return []


def _clock(secs):
    h, rem = divmod(int(secs), 3600)
    return f'{h}:{rem // 60:02d}:{rem % 60:02d}' if h else f'{rem // 60}:{rem % 60:02d}'


def add_places(findings, streams, thin):
    """Give each finding waiting for an answer its `show`: [{label, from_d, to_d, line}], what the web page's Show on the map picks out.
    from_d and to_d are places on the detail's charts (its series' d), line the track between them at full detail ([] with no GPS stream), as
    the detail's own track is thinned and can miss a bad reading. An uplift day's are in the order of its climbs. thin: routes/api_v1._downsample."""
    coords, dist = _data(streams, 'latlng'), _data(streams, 'distance')

    def along(i):
        return round(dist[i]) if i < len(dist) and dist[i] is not None else i
    n = max(len(coords), len(dist), len(_data(streams, 'time')))
    for f in findings:
        f['show'] = []
        for label, i0, i1 in _spans(f, streams) if f['waiting'] else ():
            if i0 >= n:
                continue
            line = coords[i0:max(i0, i1) + 1] if i0 < len(coords) else []
            f['show'].append({'label': label, 'from_d': along(i0), 'to_d': along(max(i0, min(i1, n - 1))),
                              'line': [[round(c[0], 6), round(c[1], 6)] for c in thin(line, LINE_POINTS) if c and None not in c]})
    return findings


def spike_points(findings, key):
    """The indices in a stream of the readings a finding is about, and those either side: kept in the detail's chart, whose thinning would
    leave a spike of one reading out."""
    return {i for f in findings if f['waiting'] and f['kind'] == 'looks_wrong' for s in f['looks_wrong']['spikes'] if s['stream'] == key
            for r in s['runs'][:MAX_RUNS] for i in range(r['i0'] - 1, min(r['i1'], r['i0'] + 20) + 2) if i >= 0}


def changes(db, act_id):
    """The activity's history (services/checks.history) as its web page's Changes card shows it, newest first: [{id, kind, what, figures:
    [{column, label, before, after}], by_athlete, at, note ("You chose this, 24 Oct 2026, 14:05"), undone, can_undo, blocked_by}]. before and
    after are words in the athlete's units, from the card's own macros, so an app needs to know no column."""
    from flask import get_template_attribute
    from services import checks
    figure = get_template_attribute('_change_figures.html', 'figure')
    label = get_template_attribute('_change_figures.html', 'label')
    note = get_template_attribute('_change_figures.html', 'note')

    def words(macro, *args):
        return ' '.join(macro(*args).unescape().split())
    return [{'id': c['id'], 'kind': c['kind'], 'what': c['what'],
             'figures': [{'column': x['column'], 'label': words(label, x['column']), 'before': words(figure, x['column'], x['before']),
                          'after': words(figure, x['column'], x['after'])} for x in c['figures']],
             'by_athlete': c['byAthlete'], 'at': c['at'], 'note': words(note, c), 'undone': bool(c['undone']),
             'can_undo': c['can_undo'], 'blocked_by': c['blocked_by']} for c in checks.history(db, act_id)]


def _says(f):
    """A line on what was found, for the list: figures where the kind has them, else None (the title says it)."""
    from services import units
    if f['kind'] == 'climb' and f['climb']['map_m'] is not None:
        rec = f['climb']['recorded_m']
        return f"{'No climb' if rec is None else units.fmt_elev(rec)} recorded, {units.fmt_elev(f['climb']['map_m'])} by the map"
    if f['kind'] == 'looks_wrong':
        said = '; '.join(f['looks_wrong']['reasons'])
        return said[:1].upper() + said[1:]
    if f['kind'] == 'uplift':
        lifts = [c for c in f['uplift']['climbs'] if c['lift']]
        return f"{units.fmt_elev(sum(c['gain_m'] for c in lifts))} on what look like lifts, in {len(lifts)} climb{'' if len(lifts) == 1 else 's'}"
    return None


def listed(db, rider_id, status='open', kind=None, offset=0, limit=30):
    """The athlete's activities with a finding in this status (of one kind, or any), newest first: {total, offset, counts (checks.counts:
    what waits, by kind, whatever is listed), items: [{id, name, sport, label, group, date, distance_m, moving_s, elev_m, city, findings:
    [{kind, title, says}] (those waiting, when status is open)}]}. Raises ValueError for a status or kind there isn't."""
    from services import checks, sports
    if status not in STATUSES:
        raise ValueError(f'There is no status {status!r}')
    known = checks.kinds() if status in ('auto', 'kept') else checks.asked()
    if kind and kind not in known:
        raise ValueError(f'There is no kind of check {kind!r}')
    counts = checks.counts(db, rider_id)                # brings the kinds that need it up to date first
    on = [k for k, m in known.items() if checks.enabled(m, rider_id) and kind in (None, '', k)]
    where = 'a.riderId = ? AND (' + (' OR '.join(checks.status_sql('a', (status,), k) for k in on) or '0') + ')'
    total = query_db(f'SELECT COUNT(*) n FROM Activity a WHERE {where}', [rider_id], one=True)['n']
    rows = query_db(f'''SELECT a.id, a.name, a.sportType, a.startDateLocal, a.distance, a.movingTime, a.totalElevationGain, a.city FROM Activity a
                        WHERE {where} ORDER BY a.startDateLocal DESC, a.id LIMIT ? OFFSET ?''', [rider_id, limit, offset])
    items = []
    for r in rows:
        found = [f for f in checks.findings(db, r['id'], rider_id) if f['waiting'] and kind in (None, '', f['kind'])] if status == 'open' else []
        items.append({'id': str(r['id']), 'name': r['name'], 'sport': r['sportType'], 'label': sports.label(r['sportType']),
                      'group': sports.stat_group(r['sportType']), 'date': str(r['startDateLocal'])[:19], 'distance_m': round(r['distance'] or 0),
                      'moving_s': int(r['movingTime'] or 0), 'elev_m': round(r['totalElevationGain'] or 0), 'city': r['city'], 'own': True,
                      'findings': [{'kind': f['kind'], 'title': f['title'], 'says': _says(f)} for f in found]})
    return {'total': total, 'offset': offset, 'counts': counts, 'items': items}
