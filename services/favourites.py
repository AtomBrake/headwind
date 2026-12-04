"""Favourite sports: each is an item in the sidebar, under Activity, that opens the Activities page with only that sport left in. A favourite is a
family of sports (services/sports.TREE: 'group:ride', every kind of ride, so an e-bike or gravel ride first done tomorrow is in it too;
'group:run', 'group:water', ...) or one sport ('sport:Run': runs without the trail runs). 'group:foot', runs and walks together, is what an older
Headwind stored (database._step_26 turned it into 'group:run' and 'group:walk'), and is still read. The list opened says what it keeps (group=ride,
only=Run: services/sport_filter.py), never what it leaves out.

The same keys are a set of sports for goals, challenges, the coach's automatic analysis and the nutrition goals (parse_set), picked in the same
tree (grouped, templates/_sport_picker.html).

Kept for the instance in Settings.favouriteSports (a JSON list, in the order picked), chosen in Settings → Display. The phone app gets them from
/api/v1/ping as favourite_sports: {label, icon, group} or {label, icon, sport}, the arguments its activity list (/api/v1/activities) takes."""
import json

from services import sports

GROUP_NAMES = dict(sports.FAMILY_LABELS)      # the families: 'Rides', 'Runs', 'Walks and hikes', ...
OLD_GROUPS = ('foot',)                          # still read, never offered: runs and walks, from before there were families
MAX = 8


def parse(raw):
    """The stored list, without anything unreadable: ['group:ride', 'sport:Run', ...]."""
    try:
        keys = json.loads(raw or '[]')
    except ValueError:
        return []
    return [k for k in keys if isinstance(k, str) and _split(k)][:MAX] if isinstance(keys, list) else []


def _split(key):
    kind, _, value = key.partition(':')
    return (kind, value) if kind in ('group', 'sport') and value and (kind == 'sport' or value in GROUP_NAMES or value in OLD_GROUPS) else None


def describe(key):
    """{key, label, icon, arg: (name, value) for the list's URL}, or None for a key that isn't one."""
    parts = _split(key)
    if not parts:
        return None
    kind, value = parts
    if kind == 'group':
        return {'key': key, 'label': sports.group_label(value), 'icon': sports.group_icon(value), 'arg': ('group', value)}
    return {'key': key, 'label': sports.label(value), 'icon': sports.icon(value), 'arg': ('only', value)}


def parse_set(raw):
    """A stored set of sports (Settings.aiAutoSports, Goal.sports, Settings.exerciseSports): None for every sport (NULL or ''), else the list of
    keys ('group:ride', 'sport:Run'), anything unreadable dropped. Unlike parse() there's no limit: a goal can count as many sports as it likes."""
    if raw is None or raw == '':
        return None
    try:
        keys = json.loads(raw)
    except ValueError:
        return None
    return list(dict.fromkeys(k for k in keys if isinstance(k, str) and _split(k))) if isinstance(keys, list) else None


def dump_set(keys):
    """parse_set the other way: NULL for every sport (None), else the keys as JSON, repeats and anything that isn't one dropped."""
    return None if keys is None else json.dumps(list(dict.fromkeys(k for k in keys if _split(k))))


def covers(keys, sport):
    """Whether a set of sports (parse_set) takes in this sport. A group is a family (services/sports.family), or 'foot' for runs and walks; a sport
    is matched by its canonical name, a row with no sport as a ride."""
    if keys is None:
        return True
    sport = sports.canonical(sport or 'Ride')
    return f'sport:{sport}' in keys or any(k.startswith('group:') and sports.in_group(sport, k[6:]) for k in keys)


def stat_groups(key):
    """The stat groups (services/sports.stat_group) a key's distances fall in: {'ride'} for rides, {'foot'} for runs or walks, one for each sport
    of a family whose distances don't add up ('group:water': a surf's, a kayak's, ...)."""
    kind, value = _split(key)
    if kind == 'sport':
        return {sports.stat_group(sports.canonical(value))}
    if value in OLD_GROUPS:
        return {value}
    return {sports.stat_group(s) for s in sports.FAMILY_SPORTS[value]}


def group_of(key):
    """The one stat group a key's distances add to: 'ride', 'foot' (runs, walks), 'swim', the sport itself ('Paddle'), or for a family whose
    distances don't add up, the family ('water', 'snow')."""
    groups = stat_groups(key)
    return next(iter(groups)) if len(groups) == 1 else _split(key)[1]


_COUNTABLE = ('ride', 'run', 'walk', 'hike', 'swim', 'row', 'paddle', 'surf', 'climb', 'skate', 'session', 'workout')


def noun(key):
    """A key as a plural noun for a sentence: 'rides', 'swims', 'on foot', 'runs', 'indoor rides', 'yoga'."""
    kind, value = _split(key)
    if kind == 'group':
        return sports.group_label(value).lower()         # 'rides', 'walks and hikes', 'water sports', 'on foot': the names live in services/sports
    text = sports.label(value).lower()
    return text + 's' if text.split()[-1] in _COUNTABLE else text


def nouns(keys, every='every sport'):
    """A set of sports in words: 'rides', 'rides or runs', 'rides, runs or swims'; `every` for None."""
    if keys is None:
        return every
    words = [noun(k) for k in keys]
    return words[0] if len(words) == 1 else ', '.join(words[:-1]) + ' or ' + words[-1]


def icons(keys):
    """The icons of a set of sports, at most three: '🏅' for every sport."""
    if keys is None:
        return '🏅'
    return ''.join(list(dict.fromkeys(describe(k)['icon'] for k in keys))[:3]) or '🏅'


def choices_with(db, rider_id, keys):
    """choices(), plus any of keys the rider has nothing of now (a sport picked once still shows ticked)."""
    out = choices(db, rider_id)
    have = {c['key'] for c in out}
    return out + [describe(k) for k in keys or [] if k not in have and describe(k)]


def _have(db, rider_id, gps=False):
    where = ' AND startLat IS NOT NULL AND NOT ' + sports.virtual_sql() if gps else ''
    return {sports.canonical(r[0]) for r in db.execute(
        f"SELECT DISTINCT COALESCE(NULLIF(sportType, ''), 'Ride') FROM Activity WHERE riderId=?{where}", [rider_id])}


def choices(db, rider_id, every_group=False):
    """What can be picked, as a flat list of describe() dicts: each family the rider has a sport of (every family with every_group, for a goal of
    a sport not started yet), each followed by the sports of it they have."""
    have = {f'sport:{s}' for s in _have(db, rider_id)}
    out = []
    for g in grouped(db, rider_id, whole=every_group)['groups']:
        out += [{k: v for k, v in g.items() if k != 'sports'}] + [d for d in g['sports'] if d['key'] in have]
    return out


def grouped(db, rider_id, keys=None, gps=False, whole=False):
    """The picker (templates/_sport_picker.html): {'groups': [each family, a describe() dict with its 'sports'], 'open': True when one of keys
    is a sport}. whole: every family and every sport of the tree, and any other sport the rider has, under its family; else only the families
    and sports the rider has. gps: only sports the rider has done outdoors with a track, what a trail can count. Any of keys the rider has
    nothing of now still shows, so a sport picked once stays ticked."""
    have = _have(db, rider_id, gps)
    have |= {_split(k)[1] for k in keys or [] if _split(k) and _split(k)[0] == 'sport'}
    tree = sports.tree(set(sports.SPORTS) | have if whole else have)
    named = {_split(k)[1] for k in keys or [] if _split(k) and _split(k)[0] == 'group' and _split(k)[1] in GROUP_NAMES}
    tree += [{'key': f, 'sports': []} for f in named - {f['key'] for f in tree}]          # a family picked once, of which nothing is left
    groups = [{**describe(f"group:{f['key']}"), 'sports': [dict(describe(f'sport:{s}'), menu=lab) for s, lab in f['sports']]}   # menu: 'Road ride'
              for f in sorted(tree, key=lambda f: sports.family_order(f['key']))]
    return {'groups': groups, 'open': any(k.startswith('sport:') for k in keys or []),
            'old': [describe(k) for k in keys or [] if _split(k) and _split(k)[1] in OLD_GROUPS]}


def save(db, keys):
    """Store the picked keys (anything that isn't one is dropped, as are repeats). Does not commit."""
    keys = [k for k in dict.fromkeys(keys or []) if _split(k)][:MAX]
    db.execute('UPDATE Settings SET favouriteSports=? WHERE id=1', [json.dumps(keys) if keys else None])
    return keys


def sidebar(raw, endpoint, args):
    """The sidebar's items: [{label, icon, url, active}], active while the Activities page shows that filter and nothing else (the rider and
    commute filters aside)."""
    from urllib.parse import urlencode
    shown = endpoint == 'dashboard.activities_page' and \
        {(k, v) for k, v in args.items(multi=True) if v and k not in ('rider', 'commute', 'page')}     # every other filter that's on
    out = []
    for key in parse(raw):
        d = describe(key)
        out.append(dict(d, url='/activities?' + urlencode([d['arg']]), active=shown == {d['arg']}))
    return out
