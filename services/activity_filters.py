"""More filters for the activity lists (routes/dashboard._activity_list), beside the name, dates, distance, gear and sports: what an activity has
(power, heart rate, cadence, a GPS track), indoors or out, where it came from, uplift days, climbs checked against the map, who it was done with,
and the order of the list. All from the URL (power=1, hr=0, gps=1, place=indoor, source=garmin, uplift=yes, with=any, with=none, with=2, check=uplift, check=looks_wrong&why=speed, check=sport&why=garmin, check=auto&why=distance, climb=map, sort=distance,
page=2), so a filtered list can be bookmarked and linked. With any of them on, the list is one flat,
paged list rather than the history tree of years and months, which only ever runs newest first."""
from services import checks, sanity, sports, together
from services.checks import auto
from services.sport_filter import speed_sql

# (key, label, SQL for "has it"): power=1 keeps the activities with power, power=0 the ones without
DATA = (('power', 'Power', 'a.averageWatts > 0'),
        ('hr', 'Heart rate', 'a.averageHeartrate > 0'),
        ('cadence', 'Cadence', 'a.averageCadence > 0'),
        ('gps', 'GPS track', 'a.startLat IS NOT NULL'))
PLACES = (('indoor', 'Indoors', sports.virtual_sql('a.sportType')), ('outdoor', 'Outdoors', f"NOT {sports.virtual_sql('a.sportType')}"))
# Where it came from, by its id (services/origin.py: a Garmin sync's garmin_<id>, a Strava export's number, a file's imp_<hash>), or the id it
# had before it was changed into a workout (originId); the phone app and typing one in say so in source.
_PHONE = "('android', 'ios', 'phone', 'sensor-recovery')"
SOURCES = (('garmin', 'Garmin', r"(a.id LIKE 'garmin\_%' ESCAPE '\' OR a.originId LIKE 'garmin\_%' ESCAPE '\')"),
           ('strava', 'Strava', "(a.id GLOB '[0-9]*' OR a.originId GLOB '[0-9]*')"),
           ('file', 'File import', rf"((a.id LIKE 'imp\_%' ESCAPE '\' OR a.originId LIKE 'imp\_%' ESCAPE '\') AND COALESCE(a.source, '') NOT IN {_PHONE})"),
           ('phone', 'Phone app', f'a.source IN {_PHONE}'),
           ('manual', 'Typed in', "a.source = 'manual'"))
# Uplift days (services/uplift.py): counted as one. One that might be is a question, check=uplift (uplift=maybe before, OLD_ARGS)
UPLIFT = (('yes', 'Uplift days', 'a.uplift = 1'),)
# Heights put right from the map (services/elevation.py)
CLIMB = (('map', 'Heights from the map', "a.elevationSource IN ('ground', 'patched')"),)
# What the checks found (services/checks): waiting for an answer, one kind at a time; or answered, fixed or kept as recorded; or put right
# without asking (services/checks/auto.py), never asked so never counted
CHECK = tuple((k, m.LIST_LABEL, checks.open_sql('a', k)) for k, m in checks.asked().items()) + (
    ('fixed', 'Fixed after a check', checks.status_sql('a', (checks.FIXED,))),
    ('auto', auto.LIST_LABEL, checks.status_sql('a', (checks.AUTO,))),
    ('kept', 'Kept as recorded', checks.status_sql('a', (checks.KEPT,))))
# Who it was done with (services/together.py): with someone, with no one, or with one athlete, with=<their rider id> (ActivityFilters.with_choices)
WITH = (('any', 'Anyone', together.with_sql()), ('none', 'No one', f'NOT {together.with_sql()}'))


def _why(key):
    return (f"EXISTS (SELECT 1 FROM ActivityCheck c, json_each(c.detail, '$.groups') g WHERE c.activityId = a.id AND c.kind = 'looks_wrong' "
            f"AND c.status = 'open' AND g.value = '{key}')")


def _source(key):
    return (f"EXISTS (SELECT 1 FROM ActivityCheck c, json_each(c.detail, '$.says') e WHERE c.activityId = a.id AND c.kind = 'sport' "
            f"AND c.status = 'open' AND json_extract(e.value, '$.by') = '{key}')")


# Why it's asked, a choice inside check=<kind>: for looks_wrong the reason groups (services/sanity.GROUPS) the dashboard's card picked by
# before; for the sport where the evidence came from (services/checks/sport.WHY); for what was fixed without asking, which fix (auto.KINDS)
WHY = {'looks_wrong': tuple((key, label, _why(key)) for key, _, label in sanity.GROUPS),
       'sport': tuple((key, label, _source(key)) for key, label in checks.kind('sport').WHY),
       'auto': tuple((k, checks.kind(k).LIST_LABEL, checks.status_sql('a', (checks.AUTO,), k)) for k in auto.KINDS)}
SORTS = (('newest', 'Newest first', 'a.startDateLocal DESC'),
         ('oldest', 'Oldest first', 'a.startDateLocal'),
         ('distance', 'Distance', 'a.distance DESC, a.startDateLocal DESC'),
         ('time', 'Moving time', 'a.movingTime DESC, a.startDateLocal DESC'),
         ('climb', 'Climbing', f"{sports.climb_sql('a.totalElevationGain', 'a.sportType')} DESC, a.startDateLocal DESC"),
         ('speed', 'Speed', f"{speed_sql('a.')} IS NULL, {speed_sql('a.')} DESC, a.startDateLocal DESC"))
PAGE = 100
# The filters' old names, from links and bookmarks made before they moved onto services/checks: {(arg, value): (arg, value)}, sent on by the
# lists (routes/dashboard._old_filter)
OLD_ARGS = {('climb', 'check'): ('check', 'climb'), ('uplift', 'maybe'): ('check', 'uplift')}
# What a list filtered to one kind of check offers to answer for the rows picked (the selection bar, routes/checks.answer_many): [(id, label,
# confirm with {n} for how many are picked)] from the kind's MANY. The uplift day's are the bar's own Uplift… choice, on every list.
_UPLIFT_BAR = 'uplift'


class ActivityFilters:
    data_choices, place_choices, source_choices, uplift_choices, check_choices, climb_choices, sort_choices = \
        DATA, PLACES, SOURCES, UPLIFT, CHECK, CLIMB, SORTS

    def __init__(self, args, people=()):
        """people: [(rider id, name)] the list's activities were done with (services/together.people), each a with= choice."""
        self.with_choices = WITH + tuple((str(rid), name, together.with_sql(rid)) for rid, name in people)
        self.data = {k: args.get(k) for k, _, _ in DATA if args.get(k) in ('1', '0')}
        self.place = args.get('place') if args.get('place') in dict((k, l) for k, l, _ in PLACES) else ''
        self.source = args.get('source') if args.get('source') in dict((k, l) for k, l, _ in SOURCES) else ''
        self.uplift = args.get('uplift') if args.get('uplift') in dict((k, l) for k, l, _ in UPLIFT) else ''
        self.check = args.get('check') if args.get('check') in dict((k, l) for k, l, _ in CHECK) else ''
        for (k, v), (_, now) in OLD_ARGS.items():                     # a filter's old name (the lists redirect it, but not every caller is a list)
            if not self.check and args.get(k) == v:
                self.check = now
        self.why = args.get('why') if args.get('why') in dict((k, l) for k, l, _ in self.why_choices) else ''
        self.climb = args.get('climb') if args.get('climb') in dict((k, l) for k, l, _ in CLIMB) else ''
        self.with_ = args.get('with') if args.get('with') in dict((k, l) for k, l, _ in self.with_choices) else ''
        self.sort = args.get('sort') if args.get('sort') in dict((k, l) for k, l, _ in SORTS) else 'newest'
        try:
            self.page = max(1, int(args.get('page') or 1))
        except ValueError:
            self.page = 1

    @property
    def why_choices(self):
        """The why= choices beside the kind of check this list is filtered to (WHY), () for one with none."""
        return WHY.get(self.check, ())

    @property
    def on(self):
        """How many of the filters here are on (the sort aside): the "More filters" count."""
        return len(self.data) + bool(self.place) + bool(self.source) + bool(self.uplift) + bool(self.check) + bool(self.climb) + bool(self.with_)

    @property
    def flat(self):
        """True when the list is a flat, paged one: a filter here is on, or another order than newest first."""
        return bool(self.on) or self.sort != 'newest'

    def sql(self):
        """[SQL conditions] for the filters that are on (no parameters: every value is one of the fixed choices)."""
        conds = [(sql if self.data[k] == '1' else f'NOT COALESCE({sql}, 0)') for k, _, sql in DATA if k in self.data]
        conds += [sql for k, _, sql in PLACES if k == self.place] + [sql for k, _, sql in SOURCES if k == self.source]
        conds += [sql for k, _, sql in UPLIFT if k == self.uplift] + [sql for k, _, sql in CHECK if k == self.check]
        conds += [sql for k, _, sql in self.why_choices if k == self.why] + [sql for k, _, sql in CLIMB if k == self.climb]
        conds += [sql for k, _, sql in self.with_choices if k == self.with_]
        return conds

    @property
    def answers(self):
        """The selection bar's answers for the kind of check this list is filtered to: [(kind, id, label, confirm)], [] for none."""
        m = checks.kind(self.check) if self.check != _UPLIFT_BAR else None
        return [(self.check, a, label, confirm) for a, label, confirm in getattr(m, 'MANY', ())]

    @property
    def order(self):
        return dict((k, o) for k, _, o in SORTS)[self.sort]

    def args(self):
        """The query args that keep these filters and the order on links (not the page)."""
        return list(self.data.items()) + [(k, v) for k, v in (('place', self.place), ('source', self.source), ('uplift', self.uplift), ('check', self.check),
                                                                ('why', self.why), ('climb', self.climb), ('with', self.with_)) if v] + \
            ([('sort', self.sort)] if self.sort != 'newest' else [])
