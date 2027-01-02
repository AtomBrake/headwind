"""What an athlete owns: the one map of it, and deleting an athlete through it.

Every table in the schema is in exactly one of OWNED, SHARED and INSTANCE (tests/test_athlete_data.py fails on a table in none of them):

  OWNED     a table whose rows are an athlete's. Each lists its links: how a row leads to the athlete it belongs to, either straight (a column
            holding a Rider id) or through a parent row (an Activity, a Bike, a Goal, ...) that does. A row is the athlete's when any of its
            links leads to them. A row whose links are all empty (NULL) is nobody's: a planned route with no rider is everyone's.
  SHARED    rows every athlete here uses alike (segments, the foods corrected or pictured here, saved meals), which stay whoever goes.
  INSTANCE  the Headwind's own: its settings, Garmin account, paired phones, friends, feed codes, jobs and caches.

REFERENCES are columns that name an athlete's row without belonging to it (an activity's bike, the activity a segment was made from): they are
emptied when the row they name goes. FILES are the files rows name, in the folders next to the database and the avatars folder.

It works in two directions:
  delete_athlete(db, rid, ...)  everything of one athlete goes (Delete athlete), with the clean-up the services do for themselves first.
  keep_only(db, rid)            on a copy of the database: every row that is anyone else's goes, so only that athlete's are left, with what's
                                shared and the instance's. For moving an athlete to a Headwind of their own (services/athlete_move.py, which
                                resets the instance's part); it deletes rows only.

Nothing turns SQLite's foreign keys on here, so the links are the only thing that says what goes with what."""
import logging
import os
import re
from collections import namedtuple

log = logging.getLogger(__name__)

RIDER = 'Rider'

# column: in this table; parent: the table it names a row of (RIDER for a rider's id); key: the parent's column it holds; only: the link holds
# only for rows with these values ({'kind': 'goal'}): a column that names rows of different tables by kind
Link = namedtuple('Link', 'column parent key only', defaults=(RIDER, 'id', None))


def _by(column='riderId'):
    return (Link(column),)


def _of(column, parent, key='id', only=None):
    return Link(column, parent, key, only)


_ACT = _of('activityId', 'Activity')
_BIN = _of('activityId', 'ActivityDuplicate')       # an activity in Recently deleted keeps its photos, and what imported it, under its id
_CHALLENGE = _of('challengeId', 'Challenge')

OWNED = {
    RIDER: _by('id'),
    'RiderSettings': _by(),                          # their feature switches and periods (services/features.py)

    # Activities, and what is kept or worked out for each
    'Activity': _by(),
    'ActivityDuplicate': _by(),                      # copies set aside, Recently deleted and the tombstones that keep a deleted id from coming back
    'UploadAlias': _by(),                            # the later ids of a workout that Apple Health has more than once (services/rewritten.py)
    'ActivityStream': (_ACT,),
    'ActivityTrack': (_ACT,),
    'ActivityLoad': (_ACT,),                         # normalised power, power curve and heart rate times (services/training_load.py)
    'ActivityCheck': (_ACT, _BIN),                   # what each kind of check found and its answer (services/checks), kept through the bin
    'EbikeGuess': (_ACT,),                           # the rides looked at for a motor's help (services/ebike_guess.py)
    'ZwiftLap': (_ACT,),                             # the laps of Zwift's routes in it (services/zwift_routes.py)
    'ZwiftLooked': (_ACT,),
    'ActivityChange': (_ACT, _BIN),                  # an activity's history of what the checks changed
    'ActivityCrop': (_ACT, _BIN),                    # the whole recording of an activity cropped here, for its undo (services/crop.py)
    'ActivityPhoto': (_ACT, _BIN),
    'ActivityOriginal': (_ACT, _BIN),                # the file it came in (services/originals.py)
    'FriendPhoto': (_ACT,),                          # the photos on a friend's activity, listed (services/friend_photos.py)
    'BestEffort': (_ACT,),
    'BestEffortKm': (_ACT,),
    'SportEffort': (_ACT,),
    'SegmentEffort': (_ACT,),
    'RodeWith': (_ACT, _of('otherActivityId', 'Activity')),     # activities done together (services/together.py): either side's
    'RodeWithChecked': (_ACT,),
    'StravaGear': (_ACT,),
    'TrailPending': (_ACT,),
    'ImportSeen': (_ACT, _BIN),
    'ActivitySensor': _by(),                         # a phone's sensor recording, attached to an activity or waiting for one
    'ImportChange': _by(),
    'ImportProblem': _by(),
    'GarminChange': _by(),
    'GarminMissing': _by(),
    'StravaExport': _by(),                           # the export kept for Import again (its zip: FILES)
    'StravaExportRead': _by(),
    'StravaBike': _by(),
    'StravaKit': _by(),
    'GarminGearItem': _by(),
    'GarminGearSeen': (_ACT, _BIN),
    'GarminGearUse': (_ACT, _BIN),

    # Gear
    'Bike': _by(),
    'BikeDefault': (Link('riderId'), _of('bikeId', 'Bike')),
    'Part': (_of('bikeId', 'Bike'),),
    'PartAlert': (_of('partId', 'Part'),),
    'ServiceLog': (_of('bikeId', 'Bike'), _of('partId', 'Part')),
    'Kit': _by(),
    'KitDefault': (Link('riderId'), _of('kitId', 'Kit')),
    'KitAlert': (_of('kitId', 'Kit'),),

    # Food, weight and the body
    'FoodLog': _by(),
    'HydrationLog': _by(),
    'ClientOp': (_of('entryId', 'FoodLog', only={'kind': 'food'}), _of('entryId', 'HydrationLog', only={'kind': 'water'}),
                 _of('entryId', 'CustomFood', only={'kind': 'my_food'})),   # a phone's retried log
    'CustomFood': _by(),
    'FoodFavourite': _by(),
    'RecipeBook': _by(),
    'WeightLog': _by(),
    'BodyMetric': _by(),

    # Training
    'TrainingThreshold': _by(),
    'TrainingPlan': _by(),
    'PlannedWorkout': _by(),
    'TrainingRoutine': _by(),

    # Goals and challenges
    'Goal': _by(),
    'GoalNews': (_of('ref', 'Goal', only={'kind': 'goal'}), _of('ref', 'Challenge', only={'kind': 'ahead'})),   # 'ha' is Home Assistant's: INSTANCE_ROWS
    'Challenge': _by(),
    'ChallengeSeen': (Link('riderId'), _CHALLENGE),
    'ChallengeMember': (_CHALLENGE,),
    'ChallengePerson': (_CHALLENGE,),
    'ChallengeInvite': (_CHALLENGE,),
    'ChallengeSegment': (_CHALLENGE,),
    'ChallengeTrail': (_CHALLENGE,),
    'TrailCoverage': (_CHALLENGE, _ACT),
    'TrailExclude': (_CHALLENGE, _ACT),
    'ConnectRequest': (_CHALLENGE,),
    'ChallengeSuggestion': (_CHALLENGE,),
    'ChallengeInvitation': (_CHALLENGE,),

    # Routes, live sharing, contacts, privacy, feed codes
    'PlannedRoute': _by(),
    'LiveShare': _by(),
    'LivePoint': (_of('shareId', 'LiveShare'),),
    'LiveReading': _by(),
    'SharedLink': _by(),                             # links to a route or an activity's track (services/share_links.py)
    'Contact': _by(),
    'ContactSend': (Link('riderId'), _of('contactId', 'Contact')),
    'ContactSettings': _by(),                        # how long stopped before a safety alert (services/contacts.py)
    'PrivacyZone': _by(),
    'FeedTokenRider': _by(),                         # which athletes a feed code shared, before codes shared the owner only (database step 28):
                                                     # no longer read or written, kept for a downgrade; dropped with its table after 1.0.0
}

SHARED = {
    'Segment': 'every athlete is timed on every segment; only their efforts are theirs',
    'SegmentChoice': "Strava segments done on foot and by bike, waiting for a choice of which to make (shared segments), or answered",
    'SegmentDeleted': 'segments deleted here (shared segments), so that no import and no sync with a friend brings one back without asking',
    'FoodOverride': 'a food corrected here, for everyone',
    'FoodImage': 'the picture chosen for a food, for everyone',
    'SavedMeal': 'saved meals, for everyone',
    'SavedMealItem': 'the foods in a saved meal',
}

INSTANCE = {
    'Settings': "the settings, the Garmin account and the owner's body and goals",
    'GarminDaily': "the Garmin account's daily health",
    'GarminSeen': "what the Garmin account's activities were when last read",
    'GarminFailure': "the Garmin account's activities that would not import",
    'DeviceToken': 'paired phones and watches',
    'PairCode': 'one-time codes to pair a phone with',
    'FeedToken': 'feed codes given to friends',
    'BackupToken': 'tokens for scripts that fetch backups',
    'Friend': 'friends',
    'SharedFood': 'the foods friends share',
    'SegmentSource': "the segments friends' lines bring",
    'SegmentDeletedSource': "friends' lines for segments deleted here (services/segment_deleted.py)",
    'NamedStorm': 'the named storms',
    'Athlete': "the Strava account's athlete, from before Strava sign-in went",
    'FoodCache': 'looked-up foods',
    'News': "what has happened in the owner's goals and challenges, for the News page (services/news.py)",
    'Job': 'background jobs',
    'JobEvent': "a job's progress",
    'TaskLog': 'Settings → Status and logs',
    'Wake': 'when the background loops last ran',
    'DataVersion': 'counts writes, so worked-out figures are kept until they change',
    'GearDue': 'today\'s summary of what gear is due, emptied for everyone by any change to gear and worked out again when read',
    'SignInFail': 'failed sign-ins, by address',
    'WebSession': 'the browsers signed in (services/sessions.py)',
    'UsedCode': 'sign-in codes that were used, for a day (services/totp.py)',
    'AiCall': 'how many requests went to the AI provider each day (services/ai_budget.py)',
    'StormCheck': 'the named-storm check',
    'ZwiftCheck': 'the check for new routes of Zwift',
    'UpdateCheck': 'the update check: its last answer, the daily switch and the version put off with Not now',
    'NoticeDismissed': 'the notices put away with Not now, and how many were waiting then (services/notices.py)',
    'ImportFolder': 'the import folder (HEADWIND_IMPORT_DIR) and who its files are for',
    'ImportFolderFile': "every file the import folder has read, so one it couldn't move isn't imported twice",
    'ElevationRequestDay': 'the per-instance daily terrain lookup request budget (services/elevation.py)',
}

# Rows of an OWNED table that no link covers are the instance's: GoalNews 'ha' notes which Home Assistant entities are published, so one
# whose goal has gone is taken down (services/goal_news.py); it goes then.

Ref = namedtuple('Ref', 'table column parent key also', defaults=('id', ()))
REFERENCES = (
    Ref('Activity', 'bikeId', 'Bike'),               # another athlete's activity on their bike: it has no bike then, as when a bike is deleted
    Ref('Activity', 'kitId', 'Kit'),
    Ref('ActivityDuplicate', 'bikeId', 'Bike'),
    Ref('ActivityDuplicate', 'kitId', 'Kit'),
    Ref('ActivitySensor', 'activityId', 'Activity', also=('activityKind',)),   # as a deleted activity lets go of it (duplicates.delete_activity)
    Ref('StravaBike', 'bikeId', 'Bike'),
    Ref('StravaKit', 'kitId', 'Kit'),
    Ref('GarminGearItem', 'bikeId', 'Bike'),
    Ref('GarminGearItem', 'kitId', 'Kit'),
    Ref(RIDER, 'defaultBikeId', 'Bike'),
    Ref('LiveShare', 'routeId', 'PlannedRoute'),
    Ref('Segment', 'sourceActivityId', 'Activity'),  # the activity a segment was drawn on
    Ref('ChallengeSegment', 'leaderRiderId', RIDER),
    Ref('Friend', 'riderId', RIDER),                 # a friend's athlete here: the next sync makes it again
    Ref('GearDue', 'riderId', RIDER),                # a summary of the gear of someone who's gone: no one reads it, and the next change empties it
    Ref('ImportFolder', 'riderId', RIDER),           # the folder's files go to the default athlete then
    Ref('ImportFolderFile', 'riderId', RIDER),       # the file stays read, so it isn't imported again for someone else
    Ref('ImportFolderFile', 'activityId', 'Activity'),
)


def _local_food(value):
    m = re.match(r'^local:([0-9a-f]{40}\.(?:jpg|png|webp|gif))$', value or '')
    return [m.group(1)] if m else []


def _photo(value):
    from services import photos
    return photos.files_of(value) if photos.valid_name(value) else []


def _original(value):
    from services import originals
    return [value] if originals.NAME_RE.match(value or '') else []


def _gear(value):
    from services import gear
    return [value] if gear.valid_photo_name(value) else []


def _avatar(value):
    from services import friend_avatars
    return [value] if friend_avatars.NAME_RE.match(value or '') else []


def _export(value):
    return [f'{int(value)}.zip'] if value is not None else []


# folder: where the files are (_folder), names(value): the files a value names. A photo the athlete took of a food is named 'local:<sha>.<ext>'
# and may be named by anyone's rows (it is kept by its content), so it goes only once no row names it; an https picture's copy on disk is
# FoodCache's, the instance's.
File = namedtuple('File', 'table column folder names')
FILES = (
    File(RIDER, 'avatarPath', 'avatars', _avatar),
    File('ActivityPhoto', 'filename', 'rideimg', _photo),
    File('ActivityOriginal', 'file', 'originals', _original),
    File('Bike', 'photo', 'bikeimg', _gear),
    File('Kit', 'photo', 'bikeimg', _gear),
    File('StravaExport', 'riderId', 'strava_exports', _export),
    *(File(t, 'imageUrl', 'foodimg', _local_food) for t in (
        'FoodLog', 'CustomFood', 'FoodFavourite', 'FoodOverride', 'FoodImage', 'FoodCache', 'SharedFood')),
)


def _folder(folder, db_path, avatar_dir):
    return avatar_dir if folder == 'avatars' else os.path.join(os.path.dirname(os.path.abspath(db_path)), folder)


# ── The SQL the map makes ───────────────────────────────────────────────────

def _ids(riders):
    return ','.join(str(int(r)) for r in riders) or 'NULL'


def _when(link, cond):
    if not link.only:
        return cond
    return '(' + ' AND '.join([*(f"{k}='{v}'" for k, v in link.only.items()), cond]) + ')'


def _rows(table, link, riders):
    """SQL: the rows of `parent` this link may name, those that are riders' (inside the link's table)."""
    if link.parent == RIDER:
        return riders
    return f'SELECT {link.key} FROM {link.parent} WHERE {mine(link.parent, riders)}'


def mine(table, riders):
    """SQL condition on a row of an OWNED table: it is one of these athletes' (riders: their ids, or SQL that lists them). True when any
    link leads to them."""
    riders = riders if isinstance(riders, str) else _ids(riders)
    return '(' + ' OR '.join(_when(l, f'{l.column} IN ({_rows(table, l, riders)})') for l in OWNED[table]) + ')'


def others(table, rider):
    """SQL condition on a row of an OWNED table: some column of its links leads to someone other than this athlete, or to a row that is gone.
    Links on the same column are alternatives (a photo's activity is live or in the bin; a phone's log is a food or a drink, by kind): the
    value is someone else's when none of them leads to this athlete. A column left empty, or a row no link holds for (only), is nobody's."""
    keep = _ids([rider])
    parts = []
    for col in dict.fromkeys(l.column for l in OWNED[table]):
        links = [l for l in OWNED[table] if l.column == col]
        held = ' OR '.join(_when(l, '1') for l in links)
        theirs = ' OR '.join(_when(l, f'{col} IN ({_rows(table, l, keep)})') for l in links)
        parts.append(f'({col} IS NOT NULL AND ({held}) AND NOT COALESCE({theirs}, 0))')
    return '(' + ' OR '.join(parts) + ')'


def _parents(table):
    return {l.parent for l in OWNED[table] if l.parent != table}


def order():
    """OWNED's tables, each before every table its rows lead through: the order to delete in, while every row can still be traced to its
    athlete."""
    done, out = set(), []

    def visit(t, path=()):
        if t in done:
            return
        if t in path:
            raise ValueError(f'athlete_data: the links go round in a circle through {t}')
        for other in OWNED:
            if t in _parents(other):
                visit(other, path + (t,))
        done.add(t)
        out.append(t)
    for t in OWNED:
        visit(t)
    return out


def _tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _remove(db, where):
    """Empty the REFERENCES to rows that go, then delete them, children first. where(table): the SQL condition of rows that go. Returns
    {table: rows deleted}."""
    have = _tables(db)
    for r in REFERENCES:
        if r.table in have and r.parent in have:
            cols = ', '.join(f'{c}=NULL' for c in (r.column, *r.also))
            db.execute(f'UPDATE {r.table} SET {cols} WHERE {r.column} IN (SELECT {r.key} FROM {r.parent} WHERE {where(r.parent)})')
    gone = {}
    for table in order():
        if table in have:
            n = db.execute(f'DELETE FROM {table} WHERE {where(table)}').rowcount
            if n:
                gone[table] = n
    return gone


def _noted(db, riders):
    """Note the keys of the athletes' rows that others lead through (their activities, bikes, goals, ...) in temp tables, and return a
    where(table) that finds their rows by those, and the temp tables' names. The services delete some of those parents first (a goal, a
    challenge): the rows hanging off them can still be found then."""
    ids = _ids(riders)
    have = _tables(db)
    made = []
    for p in sorted({l.parent for links in OWNED.values() for l in links} - {RIDER}):
        if p in have:
            keys = ', '.join(sorted({l.key for links in OWNED.values() for l in links if l.parent == p}))
            db.execute(f'DROP TABLE IF EXISTS temp.gone_{p}')
            db.execute(f'CREATE TEMP TABLE gone_{p} AS SELECT {keys} FROM main.{p} WHERE {mine(p, ids)}')
            made.append(f'gone_{p}')

    def where(table):
        return '(' + ' OR '.join(_when(l, f"{l.column} IN ({ids if l.parent == RIDER else f'SELECT {l.key} FROM temp.gone_{l.parent}'})")
                                 for l in OWNED[table]) + ')'
    return where, made


# ── Files ───────────────────────────────────────────────────────────────────

def files(db, where=None):
    """{folder: {file names}} the rows name: every row's, or only those `where(table)` picks (OWNED tables only; the rest are skipped)."""
    out = {}
    have = _tables(db)
    for f in FILES:
        if f.table not in have or (where and f.table not in OWNED):
            continue
        sql = f'SELECT {f.column} FROM {f.table} WHERE {f.column} IS NOT NULL' + (f' AND {where(f.table)}' if where else '')
        for (value,) in db.execute(sql):
            out.setdefault(f.folder, set()).update(f.names(value))
    return out


def remove_files(db, names, db_path, avatar_dir):
    """Delete these files ({folder: names}) unless a row still names them. Run after the rows are gone (and committed, or a failure would
    leave rows naming files that aren't there). Returns how many went."""
    named = files(db)
    n = 0
    for folder, these in names.items():
        d = _folder(folder, db_path, avatar_dir)
        for name in sorted(these - named.get(folder, set())):
            if os.path.basename(name) != name:      # a name from a restored database: never a way out of the folder
                continue
            try:
                os.remove(os.path.join(d, name))
                n += 1
            except FileNotFoundError:
                pass
            except OSError as e:                     # Windows won't remove a file still open: say so, not silently
                log.warning('Could not remove %s/%s (%s): nothing names it now, the file stays', folder, name, e)
    return n


# ── The two directions ─────────────────────────────────────────────────────

def delete_athlete(db, rid, db_path, avatar_dir):
    """Delete an athlete and everything of theirs: rows in every OWNED table, REFERENCES to them emptied, their files. The services' own
    clean-up runs first (segment PRs worked out again, Recently deleted emptied, the Strava export, challenges' pending link codes), then the
    map takes the rest. Never the owner: the caller checks. One transaction: the services take rows only (files=False), and the files they name,
    gathered first (named), go once that's committed, so a failure part-way leaves everything as it was. Returns {table: rows deleted} for the
    map's part."""
    from services import best_efforts, features, goals, photos, recently_deleted, strava_export
    from services.segments import _refresh_prs
    rid = int(rid)
    named = files(db, lambda t: mine(t, [rid]))
    picked, noted = _noted(db, [rid])
    seg_ids = [r[0] for r in db.execute(
        'SELECT DISTINCT e.segmentId FROM SegmentEffort e JOIN Activity a ON a.id=e.activityId WHERE a.riderId=?', [rid])]
    act_ids = [r[0] for r in db.execute('SELECT id FROM Activity WHERE riderId=?', [rid])]
    best_efforts.delete_for(db, 'activityId IN (SELECT id FROM Activity WHERE riderId=?)', [rid])
    photos.delete_for(db, act_ids, db_path, files=False)
    recently_deleted.empty(db, recently_deleted.ids_of(db, rid), db_path, everyone=True, files=False)   # the bin's (a leftover's: not listed)
    strava_export.forget(db, db_path, rid, files=False)
    strava_export.forget_read(db, rid)
    goals.forget_rider(db, rid)                      # their challenges: the race and trail parts, link requests and their pending codes
    features.forget_rider(db, rid)
    gone = _remove(db, picked)
    for name in noted:
        db.execute(f'DROP TABLE temp.{name}')
    for sid in seg_ids:
        _refresh_prs(db, sid)                        # the PRs their times held go to the next best
    db.commit()
    remove_files(db, named, db_path, avatar_dir)
    log.warning('Athlete %s deleted: %s', rid, ', '.join(f'{n} {t}' for t, n in sorted(gone.items())) or 'no rows left by the services')
    return gone


def keep_only(db, rid):
    """Delete every row that is someone else's, on a copy of the database: other athletes, friends' athletes, and rows left behind by athletes
    deleted before. What's shared and the instance's stays (resetting those is the caller's), and so do rows that are nobody's. Rows only:
    files(db) then says which files the copy still names. Does not commit. Returns {table: rows deleted}."""
    return _remove(db, lambda t: others(t, rid))
