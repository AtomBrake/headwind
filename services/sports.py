"""Which activities are rides. Every activity, of every sport, is a row in Activity; the rides are the ones whose sport says so. The Ride view
(database.migrate_db) is built from RIDE_SQL and Python code asks is_ride, so the two can never disagree. Nothing else should test a sport for "ride".

A sport is a ride when it contains "ride" or "cycl", ignoring case: Headwind's own Ride and VirtualRide, Strava's "Virtual Ride", "E-Bike Ride",
"Gravel Ride" and "Mountain Bike Ride", Garmin's cycling types. A row with no sport counts as a ride, as the import treats it (routes/import_rides._insert).

Sports come in families (TREE: rides, runs, walks and hikes, swims, water, snow, gym, racket and other sports), which every sport menu,
filter and picker shows; family() places any name in one.

Segments come in segment families, and an activity is only matched against segments of its own (segment_family): rides, e-bike rides included;
anything on foot; open-water swims; paddles and rows; sails, kites and boards under a sail (wind); snow sports; and skates. Each family is sports that
would race each other along the same line. Indoor rides and runs, pool swims, surfs, gym and court sports, golf and the rest have no family and no
segments. On a ride segment, pedal and e-bike efforts are told apart by segment_class: each keeps its own PRs and badges, and the leaderboards can
show either or both.

Totals and charts add distances up by stat_group, which is wider: every ride (indoor and e-bike too), everything on foot, swims, and any other sport on
its own. A swim's distance never adds to a ride's (services/sport_filter)."""

RIDE_SQL = "(sportType IS NULL OR sportType = '' OR lower(sportType) LIKE '%ride%' OR lower(sportType) LIKE '%cycl%')"

# Every sport Headwind has a name for, in two tiers: a family (tier 1), then its sports (tier 2), each (stored name, what a menu calls it). Every sport
# menu, filter and picker reads this, so a sport or a family added here shows up in each. The family is what's picked (favourites, goals, the
# filter's "Only" links, kit defaults); stat_group, further down, is what adds distances up, and segment_family which segments an activity races.
# The ride family is exactly is_ride; a sport this doesn't know is placed by family() (a Strava or Garmin name through from_type, else Other).
TREE = (
    ('ride', 'Rides', '🚴', (('Ride', 'Road ride'), ('GravelRide', 'Gravel ride'), ('MountainBikeRide', 'Mountain bike ride'),
                             ('EBikeRide', 'E-bike ride'), ('EMountainBikeRide', 'E-mountain bike ride'), ('VirtualRide', 'Indoor ride'))),
    ('run', 'Runs', '🏃', (('Run', 'Run'), ('TrailRun', 'Trail run'), ('VirtualRun', 'Indoor run'))),
    ('walk', 'Walks and hikes', '🥾', (('Walk', 'Walk'), ('Hike', 'Hike'))),
    ('swim', 'Swims', '🏊', (('Swim', 'Swim'), ('PoolSwim', 'Pool swim'), ('OpenWaterSwim', 'Open-water swim'))),
    ('water', 'Water sports', '🏄', (('Surf', 'Surf'), ('Kitesurf', 'Kitesurf'), ('Wingfoil', 'Wingfoil'), ('Windsurf', 'Windsurf'), ('Sail', 'Sail'),
                                     ('StandUpPaddle', 'Stand-up paddle'), ('Kayak', 'Kayak'), ('Canoe', 'Canoe'), ('Row', 'Row'),
                                     ('VirtualRow', 'Indoor row'), ('Paddle', 'Paddle'), ('WaterSport', 'Water sport'))),
    ('snow', 'Snow sports', '⛷️', (('AlpineSki', 'Alpine ski'), ('BackcountrySki', 'Backcountry ski'), ('NordicSki', 'Nordic ski'),
                                   ('Snowboard', 'Snowboard'), ('Snowshoe', 'Snowshoe'), ('Ski', 'Ski'))),
    ('gym', 'Gym sessions', '🏋️', (('Strength', 'Strength'), ('HIIT', 'HIIT'), ('Yoga', 'Yoga'), ('Pilates', 'Pilates'), ('Elliptical', 'Elliptical'),
                                   ('StairStepper', 'Stair stepper'), ('Workout', 'Workout'))),
    ('racket', 'Racket sports', '🎾', (('Tennis', 'Tennis'), ('Padel', 'Padel'), ('Pickleball', 'Pickleball'), ('Squash', 'Squash'),
                                       ('Badminton', 'Badminton'), ('Racquetball', 'Racquetball'), ('TableTennis', 'Table tennis'))),
    ('other', 'Other sports', '🏅', (('Climb', 'Climb'), ('Golf', 'Golf'), ('IceSkate', 'Ice skate'), ('InlineSkate', 'Inline skate'), ('Skate', 'Skate'),
                                     ('Other', 'Other'))),
)
FAMILIES = tuple(f for f, _, _, _ in TREE)
FAMILY_LABELS = {f: lab for f, lab, _, _ in TREE}           # plural nouns: 'Rides', 'Walks and hikes', 'Gym sessions'
FAMILY_ICONS = {f: ic for f, _, ic, _ in TREE}
FAMILY_SPORTS = {f: tuple(s for s, _ in ss) for f, _, _, ss in TREE}
MENU_LABELS = {s: lab for _, _, _, ss in TREE for s, lab in ss}     # 'Road ride' for Ride: in a menu under Rides. label() is what a page says
_FAMILY_OF = {s: f for f, ss in FAMILY_SPORTS.items() for s in ss}
FOOT = ('run', 'walk')                                       # what 'foot' (group:foot, group=foot) stood for before there were families

# The sports Headwind itself writes: typed in by hand, recorded by the phone, picked in "change the type", saved by the Garmin sync.
SPORTS = tuple(_FAMILY_OF)
RIDES = FAMILY_SPORTS['ride']                          # a default bike can follow any of them (services/gear.pick_bike)
ON_FOOT = ('Walk', 'Run', 'Hike')                     # what the phone records, and what calories can be estimated for (workouts.estimate_calories)
INDOOR_RUN = 'VirtualRun'                              # a treadmill, or Zwift's running: Garmin's, a FIT file's and Strava's name for it
OTHER = tuple(s for s in SPORTS if s not in RIDES + ON_FOOT + (INDOOR_RUN,))     # neither rides nor on foot
# timed only: no distance, pace or climb (a pool swim has a distance, so it isn't here). A court's GPS distance means nothing in a total.
NO_DISTANCE = ('Strength', 'HIIT', 'Yoga', 'Pilates') + FAMILY_SPORTS['racket']
WORKOUTS = ON_FOOT + (INDOOR_RUN,) + OTHER
LABELS = {s: lab for s, lab in MENU_LABELS.items() if s != 'Ride' and lab != s}
LABELS.update({'Virtual Ride': 'Indoor ride', 'Virtual Run': 'Indoor run'})     # Strava's spellings read the same
# Strava's names for sports Headwind has a name of its own for: saved under Headwind's (canonical, sport_fix.fix_spellings), so one sport is never
# two in the sport filter. Spellings from Strava exports: "Alpine Ski" beside the Garmin sync's AlpineSki, "Surfing" beside Surf.
STRAVA_NAMES = {'Virtual Ride': 'VirtualRide', 'Virtual Run': 'VirtualRun', 'E-Bike Ride': 'EBikeRide', 'Mountain Bike Ride': 'MountainBikeRide',
                'Gravel Ride': 'GravelRide', 'E-Mountain Bike Ride': 'EMountainBikeRide', 'Trail Run': 'TrailRun',
                'Alpine Ski': 'AlpineSki', 'Backcountry Ski': 'BackcountrySki', 'Nordic Ski': 'NordicSki',
                'Stand Up Paddling': 'StandUpPaddle', 'StandUpPaddling': 'StandUpPaddle', 'Kayaking': 'Kayak', 'Canoeing': 'Canoe',
                'Surfing': 'Surf', 'Rowing': 'Row', 'Virtual Row': 'VirtualRow', 'Water Sport': 'WaterSport',
                'Ice Skate': 'IceSkate', 'Inline Skate': 'InlineSkate', 'Skateboard': 'Skate', 'Rock Climb': 'Climb', 'Rock Climbing': 'Climb',
                'RockClimbing': 'Climb', 'Stair-Stepper': 'StairStepper', 'Stair Stepper': 'StairStepper', 'Table Tennis': 'TableTennis'}
# ... and for the timed-only ones (NO_DISTANCE), which aren't merely spelt differently: renamed, they lose a distance and pace and take Strength's
# MET figure and stat group, as from_type already gives a file of theirs. Strava's "Workout" stays as it is: no sport in particular.
STRAVA_NAMES.update({'Weight Training': 'Strength', 'WeightTraining': 'Strength', 'Crossfit': 'Strength',
                     'High Intensity Interval Training': 'HIIT', 'HighIntensityIntervalTraining': 'HIIT'})
# What a sport was saved as before Headwind had its own name for it (from_type gave the coarser one). database._step_26 re-derives such rows
# from the Garmin type saved for them; an activity whose saved sport is the old name of its Garmin type's is moved to the new one.
OLD_NAMES = {'AlpineSki': ('Ski',), 'BackcountrySki': ('Ski',), 'NordicSki': ('Ski',), 'Snowboard': ('Ski',), 'Snowshoe': ('Other',),
             'StandUpPaddle': ('Paddle',), 'Kayak': ('Paddle',), 'Canoe': ('Paddle',), 'Windsurf': ('Surf',), 'Sail': ('Other',),
             'TrailRun': ('Run',), 'PoolSwim': ('Swim',), 'OpenWaterSwim': ('Swim',), 'EMountainBikeRide': ('EBikeRide',),
             'VirtualRow': ('Row',), 'IceSkate': ('Skate',), 'InlineSkate': ('Skate',), 'Pilates': ('Other',), 'Elliptical': ('Other',),
             'StairStepper': ('Climb', 'Other'), 'Padel': ('Paddle', 'Other'), 'Tennis': ('Other',), 'Pickleball': ('Other',),
             'Squash': ('Other',), 'Badminton': ('Other',), 'Racquetball': ('Other',), 'TableTennis': ('Other',)}

SEGMENT_FAMILIES = ('ride', 'foot', 'swim', 'paddle', 'wind', 'snow', 'skate')    # segment_family: which segments an activity is matched against
SEGMENT_FAMILY_LABELS = {'ride': 'Ride', 'foot': 'On foot', 'swim': 'Swim', 'paddle': 'Paddle', 'wind': 'Wind', 'snow': 'Snow', 'skate': 'Skate'}
SEGMENT_FAMILY_ICONS = {'ride': '🚴', 'foot': '🏃', 'swim': '🏊', 'paddle': '🛶', 'wind': '🪁', 'snow': '⛷️', 'skate': '🛼'}
# What each family's activities are, for a sentence: "Open a kayak, canoe, row or paddle that has a map", "Only paddling efforts count"
SEGMENT_FAMILY_SPORTS = {'ride': 'rides and e-bike rides', 'foot': 'runs, walks and hikes', 'swim': 'open-water swims',
                         'paddle': 'kayaks, canoes, rows and paddles', 'wind': 'kitesurfs, wingfoils, windsurfs and sails',
                         'snow': 'ski, snowboard and snowshoe days', 'skate': 'inline skates, ice skates and skateboards'}
SEGMENT_FAMILY_NOUNS = {'ride': 'ride', 'foot': 'on-foot', 'swim': 'swim', 'paddle': 'paddle', 'wind': 'wind', 'snow': 'snow', 'skate': 'skate'}
# Each sport outside the ride and foot families that has segments, by its saved name (canonical, else from_type). A surf goes back and forth
# on one break and a pool swim has no track, so neither has any; nor do the gym, court and other sports.
_SEGMENT_SPORTS = {'OpenWaterSwim': 'swim', 'Swim': 'swim',
                   'Kayak': 'paddle', 'Canoe': 'paddle', 'Row': 'paddle', 'StandUpPaddle': 'paddle', 'Paddle': 'paddle',
                   'Kitesurf': 'wind', 'Wingfoil': 'wind', 'Windsurf': 'wind', 'Sail': 'wind',
                   'AlpineSki': 'snow', 'BackcountrySki': 'snow', 'NordicSki': 'snow', 'Snowboard': 'snow', 'Snowshoe': 'snow', 'Ski': 'snow',
                   'InlineSkate': 'skate', 'IceSkate': 'skate', 'Skate': 'skate'}
CLASSES = ('bike', 'ebike') + SEGMENT_FAMILIES[1:]      # segment_class: who an effort races for a PR (a family's own name past rides)
CLASS_LABELS = {'bike': 'Bike', 'ebike': 'E-bike', **{f: SEGMENT_FAMILY_LABELS[f] for f in SEGMENT_FAMILIES[1:]}}
CLASS_ICONS = {'bike': '🚴', 'ebike': '⚡', **{f: SEGMENT_FAMILY_ICONS[f] for f in SEGMENT_FAMILIES[1:]}}
_FOOT = {'walk', 'run', 'hike', 'trailrun', 'virtualrun'}      # Strava's "Trail Run" and "Virtual Run" squashed (_squash)


def family(sport):
    """The family (tier 1 of TREE) a sport is in: 'ride' for anything is_ride; else its family in the tree, by its own or Headwind's name for it
    (canonical); else the one from_type places it in (Garmin's 'resort_skiing', Strava's "Ice Skate"); else 'other', under its own name."""
    if is_ride(sport):
        return 'ride'
    f = _FAMILY_OF.get(canonical(sport))
    if f:
        return f
    return _FAMILY_OF.get(from_type(sport), 'other')


def family_label(fam):
    return FAMILY_LABELS.get(fam, fam)


def family_icon(fam):
    return FAMILY_ICONS.get(fam, '🏅')


def family_order(fam):
    """Sort key: the tree's order, then anything else by name."""
    return (FAMILIES.index(fam), '') if fam in FAMILIES else (len(FAMILIES), fam)


def sport_order(sport):
    """Sort key for a list of sports: by family, then the tree's order within it, then the ones the tree doesn't know by name."""
    fam = family(sport)
    within = FAMILY_SPORTS.get(fam, ())
    s = canonical(sport or 'Ride')
    return family_order(fam) + ((within.index(s), '') if s in within else (len(within), label(s)))


def coarse_sport(sport):
    """A sport as from_type gave it before it kept the detail (OLD_NAMES): Strava's "Alpine Ski" and a watch's older "Ski" are one sport, as are a
    trail run and a run. For telling whether two recordings are of one sport (services/duplicates)."""
    s = from_type(canonical(sport))
    return OLD_NAMES.get(s, (s,))[0]


def menu_label(sport):
    """What a menu under the sport's family calls it: 'Road ride' for Ride, 'Alpine ski' for AlpineSki, else label()."""
    return MENU_LABELS.get(canonical(sport)) or label(sport)


def in_group(sport, group):
    """Whether a sport is in a group as a link or a favourite names one: a family ('run', 'water'), 'foot' (runs and walks, as before families),
    or a stat group ('ride', 'swim', or one sport's own, 'Golf', from an older link)."""
    if group in FAMILIES:
        return family(sport) == group
    if group == 'foot':
        return family(sport) in FOOT
    return stat_group(sport) == group


def group_label(group):
    """'Rides', 'Water sports', 'On foot' (group 'foot'), or a stat group's label."""
    return FAMILY_LABELS.get(group) or stat_label(group)


def group_icon(group):
    return FAMILY_ICONS.get(group) or STAT_ICONS.get(group) or icon(group)


def tree(have=None):
    """The tree for a menu: [{key, label, icon, sports: [(sport, menu label)]}]. have: only these sports (a set of names), each under its
    family, any the tree doesn't know under Other; families with none left out. None: the whole tree."""
    if have is None:
        return [{'key': f, 'label': lab, 'icon': ic, 'sports': [(s, menu_label(s)) for s, _ in ss]} for f, lab, ic, ss in TREE]
    by = {}
    for s in have:
        by.setdefault(family(s), set()).add(s)
    return [{'key': f, 'label': family_label(f), 'icon': family_icon(f), 'sports': [(s, menu_label(s)) for s in sorted(ss, key=sport_order)]}
            for f, ss in sorted(by.items(), key=lambda kv: family_order(kv[0]))]


def is_ride(sport):
    s = (sport or '').lower()
    return not s or 'ride' in s or 'cycl' in s


def kind(sport):
    """'ride' or 'workout'."""
    return 'ride' if is_ride(sport) else 'workout'


def kind_of(db, act_id):
    """'ride' or 'workout' for an activity id, or None when there is no such activity."""
    row = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    return kind(row[0]) if row else None


def icon(sport):
    """An emoji for a sport, for lists and badges."""
    t = (sport or '').lower()
    if 'ride' in t or 'cycling' in t: return '🚴'
    if 'run'  in t: return '🏃'
    if 'swim' in t: return '🏊'
    if 'kite' in t: return '🪁'
    if 'foil' in t: return '🪽'
    if 'surf' in t: return '🏄'
    if 'tennis' in t and 'table' in t or 'pickleball' in t: return '🏓'
    if 'badminton' in t: return '🏸'
    if 'tennis' in t or 'padel' in t or 'squash' in t or 'racquet' in t: return '🎾'
    if 'paddl' in t or 'row' in t or 'kayak' in t or 'canoe' in t or 'water' in t: return '🛶'     # Strava's "Water Sport"
    if 'snowboard' in t: return '🏂'
    if 'ski' in t: return '⛷️'
    if 'golf' in t: return '⛳'
    if 'stair' in t or 'elliptical' in t: return '🏋️'
    if 'climb' in t: return '🧗'
    if 'walk' in t or 'hike' in t or 'snowshoe' in t: return '🥾'
    if 'sail' in t: return '⛵'
    if 'yoga' in t or 'pilates' in t: return '🧘'
    if 'weight' in t or 'strength' in t or 'workout' in t: return '🏋️'
    if 'hiit' in t: return '🔥'
    if 'ice' in t and 'skat' in t: return '⛸️'
    if 'skat' in t: return '🛼'
    return '🏅'


_WATER = ('swim', 'surf', 'foil', 'sail', 'paddl', 'kayak', 'canoe', 'row', 'water')     # 'water': Strava's "Water Sport" (whitewater kayaking, say)


def on_water(sport):
    """Swims, surfs, foils, sails, paddles, rows."""
    t = (sport or '').lower()
    return any(w in t for w in _WATER)


def has_climbing(sport):
    """False on the water, where a track's "climbing" is the GPS bobbing up and down (a kitesurf with thousands of feet of it)."""
    return not on_water(sport)


def on_snow(sport):
    """Downhill snow sports, where the way up is a lift."""
    s = (sport or '').lower()
    return 'alpine' in s or 'snowboard' in s or s in ('ski', 'downhillski', 'resortski', 'resortskiing')


def climb_sql(col='totalElevationGain', sport='sportType'):
    """SQL for an activity's climb that counts as climbing (has_climbing): 0 on the water, so a river's GPS noise doesn't add to a total."""
    water = ' OR '.join(f"lower(COALESCE({sport}, '')) LIKE '%{w}%'" for w in _WATER)
    return f'(CASE WHEN {water} THEN 0 ELSE {col} END)'


def is_virtual(sport):
    """Indoors: Zwift and the like, a turbo trainer, a treadmill. VirtualRide, VirtualRun, Strava's "Virtual Ride" and "Virtual Run", "Indoor
    Cycling". Its track, if any, is in a game world (services/zwift), not where the rider was; its best times are its own, never an outdoor
    one's (services/sport_records, services/best_efforts); it has no weather and no segments."""
    s = (sport or '').lower()
    return 'virtual' in s or 'indoor' in s


def virtual_sql(sport='sportType'):
    """is_virtual as SQL."""
    return f"(lower(COALESCE({sport}, '')) LIKE '%virtual%' OR lower(COALESCE({sport}, '')) LIKE '%indoor%')"


def indoor_sql(indoor, sport='a.sportType'):
    """SQL keeping the indoor activities (indoor=True) or the outdoor ones, for best times: an indoor ride's or run's never count as an outdoor
    one's, and each has its own table."""
    return virtual_sql(sport) if indoor else f'NOT {virtual_sql(sport)}'


def label(sport):
    """What a person reads for a sport: 'Indoor ride' for VirtualRide, 'E-bike ride' for EBikeRide, else the sport itself. 'Activity' when there is
    no sport: is_ride still counts such a row as a ride for totals, segments and gear, but nothing says it was one, so its name doesn't claim it.
    A caller that groups rows by this label, wanting the no-sport ones with the rides, passes `sport or 'Ride'` (routes/data._sport_records)."""
    return LABELS.get(sport, sport or 'Activity')


def canonical(sport):
    """The name a sport is saved under: Headwind's for Strava's "Virtual Ride", "E-Bike Ride", ... (STRAVA_NAMES), else the sport itself."""
    return STRAVA_NAMES.get(sport, sport)


def _squash(sport):
    return ''.join(c for c in (sport or '').lower() if c.isalpha())


def is_ebike(sport):
    """Headwind's and Garmin's EBikeRide, Strava's "E-Bike Ride" and "E-Mountain Bike Ride"."""
    s = _squash(sport)
    return s.startswith('ebike') or s.startswith('emountainbike')


_TYPE_NEEDLES = (('trail_run', 'TrailRun'), ('trailrun', 'TrailRun'), ('trail run', 'TrailRun'), ('run', 'Run'), ('walk', 'Walk'),
                 ('snowshoe', 'Snowshoe'), ('hik', 'Hike'), ('mountaineer', 'Hike'),
                 ('open_water', 'OpenWaterSwim'), ('openwater', 'OpenWaterSwim'), ('open water', 'OpenWaterSwim'),
                 ('lap_swim', 'PoolSwim'), ('pool', 'PoolSwim'), ('swim', 'Swim'),
                 ('kitesurf', 'Kitesurf'), ('kite_surf', 'Kitesurf'), ('kite surf', 'Kitesurf'), ('kiteboard', 'Kitesurf'), ('wingfoil', 'Wingfoil'), ('wing_foil', 'Wingfoil'), ('wing foil', 'Wingfoil'),
                 ('windsurf', 'Windsurf'), ('wind_surf', 'Windsurf'), ('wind surf', 'Windsurf'), ('surf', 'Surf'), ('sail', 'Sail'),
                 # rackets before 'paddl': Garmin's paddle tennis isn't a paddle on the water, nor Padel spelt Paddle
                 ('table_tennis', 'TableTennis'), ('tabletennis', 'TableTennis'), ('table tennis', 'TableTennis'), ('pickleball', 'Pickleball'),
                 ('padel', 'Padel'), ('paddle_tennis', 'Padel'), ('paddletennis', 'Padel'), ('paddle tennis', 'Padel'), ('paddelball', 'Padel'),
                 ('tennis', 'Tennis'), ('squash', 'Squash'), ('badminton', 'Badminton'), ('racquetball', 'Racquetball'), ('racketball', 'Racquetball'),
                 ('stand_up_paddl', 'StandUpPaddle'), ('standuppaddl', 'StandUpPaddle'), ('stand up paddl', 'StandUpPaddle'), ('stand-up paddl', 'StandUpPaddle'),
                 ('kayak', 'Kayak'), ('canoe', 'Canoe'), ('paddl', 'Paddle'), ('raft', 'Paddle'),
                 ('indoor_row', 'VirtualRow'), ('indoorrow', 'VirtualRow'), ('virtual_row', 'VirtualRow'), ('virtualrow', 'VirtualRow'), ('virtual row', 'VirtualRow'),
                 ('row', 'Row'), ('watersport', 'WaterSport'), ('water_sport', 'WaterSport'), ('water sport', 'WaterSport'),
                 ('resort_ski', 'AlpineSki'), ('snowboard', 'Snowboard'), ('backcountry', 'BackcountrySki'), ('cross_country', 'NordicSki'), ('crosscountry', 'NordicSki'),
                 ('cross country ski', 'NordicSki'), ('nordic', 'NordicSki'), ('skate_ski', 'NordicSki'), ('skateski', 'NordicSki'),
                 ('alpine', 'AlpineSki'), ('resort_ski', 'AlpineSki'), ('downhill_ski', 'AlpineSki'), ('downhillski', 'AlpineSki'), ('ski', 'Ski'),
                 ('ice_skat', 'IceSkate'), ('iceskat', 'IceSkate'), ('ice skat', 'IceSkate'), ('inline', 'InlineSkate'), ('skat', 'Skate'),
                 ('golf', 'Golf'), ('pilates', 'Pilates'), ('elliptical', 'Elliptical'), ('stair', 'StairStepper'), ('climb', 'Climb'),
                 # last, so they only ever take what would have been Other: Garmin's strength_training, Strava's "Weight Training" and "Crossfit",
                 # Apple's TraditionalStrengthTraining / FunctionalStrengthTraining / CoreTraining / HighIntensityIntervalTraining / Yoga.
                 # Apple's MindAndBody stays Other: it isn't quite yoga.
                 ('strength', 'Strength'), ('weight', 'Strength'), ('crossfit', 'Strength'), ('coretraining', 'Strength'), ('core_training', 'Strength'),
                 ('hiit', 'HIIT'), ('highintensity', 'HIIT'), ('high_intensity', 'HIIT'), ('high intensity', 'HIIT'), ('yoga', 'Yoga'), ('workout', 'Workout'))
_INDOOR_SUBS = ('indoor_cycling', 'virtual_activity')
_INDOOR_RUN_SUBS = ('treadmill', 'indoor_running', 'virtual_activity')
# FIT's sports that only say "a workout of some kind": the sub-sport says which. A Garmin watch writes a strength session as training +
# strength_training, and one paired with a gym's bike, treadmill or rower as fitness_equipment + indoor_cycling / treadmill / indoor_rowing.
# Sub-sports not here (cardio_training, flexibility_training, indoor_skiing) stay Other, as Garmin Connect's types of the same names do: a ski
# machine isn't a Ski.
_WORKOUT_SPORTS = ('training', 'fitness_equipment')
_WORKOUT_SUBS = {'strength_training': 'Strength', 'yoga': 'Yoga', 'hiit': 'HIIT', 'amrap': 'HIIT', 'emom': 'HIIT', 'tabata': 'HIIT',
                 'pilates': 'Pilates', 'elliptical': 'Elliptical', 'stair_climbing': 'StairStepper',
                 'indoor_cycling': 'VirtualRide', 'treadmill': INDOOR_RUN, 'indoor_running': INDOOR_RUN, 'indoor_rowing': 'VirtualRow',
                 'indoor_walking': 'Walk'}
# FIT's sub-sports that say more than its sport does: running + trail, swimming + lap_swimming / open_water, racket + padel, ...
_SUB_SPORTS = {('running', 'trail'): 'TrailRun', ('swimming', 'lap_swimming'): 'PoolSwim', ('swimming', 'open_water'): 'OpenWaterSwim',
               ('rowing', 'indoor_rowing'): 'VirtualRow', ('cross_country_skiing', 'skate_skiing'): 'NordicSki',
               ('alpine_skiing', 'backcountry'): 'BackcountrySki', ('snowboarding', 'backcountry'): 'Snowboard'}
_RACKETS = ('racket', 'racquet')                        # FIT's racket sport: the sub-sport says which (pickleball, padel, squash, ...)

# How an activity's sport is decided, source by source:
# - Garmin sync: Garmin's list type (services/garmin.garmin_sport, which is from_type) wins over the FIT file's sport and sub-sport, which are read
#   only when the list has none (services/parser._map_sport). The list type is the device's and any edit made in Garmin Connect; files from
#   other head units don't mark an e-bike at all (Wahoo and Avinox files say cycling / generic), so the file has nothing better to offer.
# - Strava export: "Activity Type" as written, Strava's spellings renamed to Headwind's at start (STRAVA_NAMES, sport_fix.fix_spellings).
# - A file: from_type on its own sport. The phone: the sport picked on it.
# - Then, whatever the source: a ride or run in one of Zwift's made-up worlds is an indoor one (services/zwift.indoor_sport), and a ride on an
#   e-bike chosen for it is an e-bike ride (services/gear.ebike_sport; a default bike given automatically doesn't count, being a guess).
# - Two recordings of one activity (services/duplicates.park): the one kept keeps its own sport. When the copy set aside says another, the
#   athlete is asked (services/checks/sport.py, from merged_sport.conflicts); so is a Garmin activity whose saved sport isn't Garmin's type
#   (sport_fix.from_seen), and an upload whose pace isn't its file's sport (sport_guess).
GENERIC = ('Other', 'Workout')                         # no sport in particular: Headwind's catch-all, and Strava's


def differ(kept, other):
    """True when the copy set aside of a merged activity says another sport than the one kept, one worth asking about: Strava's "Virtual Ride"
    against VirtualRide is one sport, and a copy that says only Other or Workout has nothing to offer."""
    a, b = canonical(kept or ''), canonical(other or '')
    return bool(b) and a != b and b not in GENERIC


def from_type(type_key, sub=None):
    """A device's or service's name for a sport -> one of SPORTS. Garmin Connect's activity type ('mountain_biking', 'lap_swimming'), a FIT
    file's sport with its sub-sport ('cycling' + 'e_bike_mountain', 'alpine_skiing', 'training' + 'strength_training'), a GPX <type> ('EMountainBikeRide', 'trail_running',
    'StandUpPaddling') or a TCX Sport. Rides are Ride / VirtualRide / EBikeRide / EMountainBikeRide / MountainBikeRide / GravelRide; the rest keep
    as much detail as the name gives (AlpineSki, StandUpPaddle, Kayak, TrailRun, PoolSwim), and a run on a treadmill or in
    Zwift (Garmin's virtual_run and treadmill_running, a FIT file's running + treadmill, a GPX's VirtualRun) is VirtualRun; anything not recognised is
    'Other', never a ride: a ski day saved as a ride breaks the ride totals, the segments and the bike's mileage. Mountain and gravel rides keep
    their kind, so the rider's default bike for them can be picked (services/gear.pick_bike)."""
    k = str(type_key if type_key is not None else '').lower()
    s = str(sub if sub is not None else '').lower()
    if 'motor' in k or 'snowmobil' in k:                      # motorcycling, motocross: 'cycl' but not a bike ride
        return 'Other'
    if k in _WORKOUT_SPORTS:
        return _WORKOUT_SUBS.get(s, 'Other')
    if 'ski' in k and ('water' in k or 'jet' in k):           # water_skiing, jet skis: 'ski' but not on snow
        return 'Other'
    if (k, s) in _SUB_SPORTS:
        return _SUB_SPORTS[(k, s)]
    if k in _RACKETS:
        return next((sport for needle, sport in _TYPE_NEEDLES if needle in s and sport in FAMILY_SPORTS['racket']), 'Other')
    bike = 'cycl' in k or 'bik' in k or 'mtb' in k or k.endswith('ride') or k == 'bmx'      # Strava's GPX GravelRide too
    if k in ('indoor_cycling', 'virtual_ride') or ('virtual' in k and (bike or 'ride' in k)) or (bike and s in _INDOOR_SUBS):
        return 'VirtualRide'
    if is_ebike(k) or (k.startswith('e_') and ('bik' in k or 'mtb' in k)) or (bike and s.startswith('e_bike')):
        if 'mountain' in k or 'mtb' in k or 'mountain' in s:   # Garmin's e_enduro_mtb and e_mtb, Strava's EMountainBikeRide, FIT's cycling + e_bike_mountain
            return 'EMountainBikeRide'
        return 'EBikeRide'                                    # e_bike_fitness, Strava's EBikeRide, FIT's cycling + e_bike_fitness
    if bike and ('mountain' in k or 'mtb' in k or 'downhill' in k or s in ('mountain', 'downhill', 'cross_country', 'enduro')):
        return 'MountainBikeRide'                             # Garmin's mountain_biking, FIT's cycling + mountain, a GPX's MountainBikeRide
    if bike and ('gravel' in k or 'gravel' in s):
        return 'GravelRide'
    if bike:
        return 'Ride'
    if 'run' in k and ('virtual' in k or 'treadmill' in k or 'indoor' in k or s in _INDOOR_RUN_SUBS):
        return INDOOR_RUN
    for needle, sport in _TYPE_NEEDLES:
        if needle in k:
            return sport
    return 'Other'


def segment_family(sport):
    """One of SEGMENT_FAMILIES, or None (no segments). Pedal and e-bike rides share the ride segments; an indoor ride, run or row has none: Zwift's
    London and New York sit roughly on the real ones, and a treadmill has no track. A sport past rides and on foot is placed by its saved name, or
    a device's name for it (from_type): Strava's "Alpine Ski", Garmin's resort_skiing."""
    s = _squash(sport)
    if is_virtual(sport):
        return None
    if s in _FOOT:
        return 'foot'
    if is_ride(sport):
        return 'ride'
    c = canonical(sport)
    return _SEGMENT_SPORTS.get(c) or (None if c in _FAMILY_OF else _SEGMENT_SPORTS.get(from_type(sport)))


def segment_class(sport, bike_kind=None):
    """'bike', 'ebike', the family past rides ('foot', 'snow', ...) or None (no segments). Anything ridden on an e-bike is an e-bike effort,
    whether the sport says so or the bike does (services/gear.BIKE_KINDS 'ebike'). ebike_sql is the same test for a query."""
    fam = segment_family(sport)
    if fam != 'ride':
        return fam
    return 'ebike' if is_ebike(sport) or bike_kind == 'ebike' else 'bike'


def ebike_sql(sport='a.sportType', bike_kind='b.kind'):
    """SQL that is true for an e-bike ride (segment_class 'ebike'), on a query that has the activity's sport and its bike's kind (a LEFT JOIN Bike)."""
    s = f"replace(replace(replace(lower(COALESCE({sport}, '')), ' ', ''), '-', ''), '_', '')"
    return f"(COALESCE({bike_kind}, '') = 'ebike' OR {s} LIKE 'ebike%' OR {s} LIKE 'emountainbike%')"


def class_sql(cls, sport='a.sportType', bike_kind='b.kind'):
    """SQL that keeps one segment_class's efforts on a ride segment: 'bike' (pedal) or 'ebike'. Anything else ('foot', 'snow', ..., None: every
    effort) keeps all: a segment's efforts are all of its own family."""
    if cls == 'ebike':
        return ebike_sql(sport, bike_kind)
    if cls == 'bike':
        return f'NOT {ebike_sql(sport, bike_kind)}'
    return '1=1'


STAT_LABELS = {'ride': 'Rides', 'foot': 'On foot', 'swim': 'Swims'}
STAT_ICONS = {'ride': '🚴', 'foot': '🏃', 'swim': '🏊'}
_STAT_ORDER = {'ride': 0, 'foot': 1, 'swim': 2}


def stat_group(sport):
    """Which distances a sport's distance adds to: 'ride', 'foot', 'swim', or the sport itself ('Paddle', 'Ski', ...)."""
    if is_ride(sport):
        return 'ride'
    s = _squash(sport)
    if s in _FOOT:
        return 'foot'
    if 'swim' in s:
        return 'swim'
    return sport


def stat_label(group):
    """What a page calls a stat group: 'On foot', and for a sport on its own its label ('Alpine ski' for AlpineSki)."""
    return STAT_LABELS.get(group) or label(group)


def stat_order(group):
    """Sort key: rides, on foot, swims, then the other sports by name."""
    return (_STAT_ORDER.get(group, 3), group)


def rate_style(sport=None, group=None):
    """How a sport's speed reads: 'speed' (mph / km/h) for rides and the rest, 'pace' (per mile / km) on foot, 'swim' (per 100 m) for swims."""
    g = group if group is not None else stat_group(sport)
    return {'foot': 'pace', 'swim': 'swim'}.get(g, 'speed')


def family_of(db, act_id):
    """segment_family for an activity id. None when there is no such activity, or it has no segments."""
    row = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    return segment_family(row[0]) if row else None


def class_of(db, act_id):
    """segment_class for an activity id, from its sport and its bike. None when there is no such activity, or it has no segments."""
    try:
        row = db.execute('SELECT a.sportType, b.kind FROM Activity a LEFT JOIN Bike b ON b.id = a.bikeId WHERE a.id=?', [act_id]).fetchone()
    except Exception:                                     # no Bike table (a bare test database)
        row = db.execute('SELECT sportType, NULL FROM Activity WHERE id=?', [act_id]).fetchone()
    return segment_class(row[0], row[1]) if row else None
