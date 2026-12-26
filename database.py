import logging
import os
import sqlite3
from flask import current_app, g


def _merge_workouts(db):
    """Once, on an install from before 0.7.0: copy every Workout row into Activity (its sport into type and sportType) and drop the old table.
    An id in both tables is one recording (ids come from the source, or from a hash of it), so the Activity row stays. The copy and the drop are one
    transaction, so a crash halfway leaves the old table as it was. Before anything changes, the whole database is copied to <database>.pre-0.7.0
    (0.6 can't open a merged database, so going back means restoring that file). Commits.
    Returns {'moved', 'same_id', 'copy'} or None when there is nothing to merge."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='Workout'").fetchone():
        return None
    copy = None
    path = db.execute('PRAGMA database_list').fetchone()[2]
    if path:                                            # '' for an in-memory database
        copy = path + '.pre-0.7.0'
        if not os.path.exists(copy):                    # a second attempt after a crash keeps the first, untouched, copy
            db.commit()
            out = sqlite3.connect(copy)
            try:
                db.backup(out)
            finally:
                out.close()
    wcols = [r[1] for r in db.execute('PRAGMA table_info(Workout)').fetchall()]
    acols = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    same = [c for c in wcols if c in acols]
    cols = same + ['type', 'sportType', 'rawData', 'updatedAt']
    sel = [f'w.{c}' for c in same] + ['w.sport', 'w.sport', "'{}'", "COALESCE(w.createdAt, datetime('now'))" if 'createdAt' in wcols else "datetime('now')"]
    same_id = db.execute('SELECT COUNT(*) FROM Workout w JOIN Activity a ON a.id = w.id').fetchone()[0]
    moved = db.execute(f"INSERT OR IGNORE INTO Activity ({', '.join(cols)}) SELECT {', '.join(sel)} FROM Workout w").rowcount
    db.execute('DROP VIEW IF EXISTS SegActivity')       # 0.6's reads the Workout table; migrate_db makes it again from Activity
    db.execute('DROP TABLE Workout')
    db.commit()
    return {'moved': moved, 'same_id': same_id, 'copy': copy}


def _drop_merge_leftovers(db):
    """What 0.7.0 kept while the code moved over to one table: the Workout view and the old table, renamed WorkoutPreMerge (the whole database as it
    was is still in <database>.pre-0.7.0). Returns the backup tables dropped. Does not commit."""
    left = db.execute("SELECT type, name FROM sqlite_master WHERE (type='view' AND name='Workout') OR (type='table' AND name LIKE 'WorkoutPreMerge%')").fetchall()
    for kind, name in left:                             # looked up first, so a start-up with nothing to drop writes nothing
        db.execute(f'DROP {kind.upper()} "{name}"')
    return [name for kind, name in left if kind == 'table']


def _drop_dead_secrets(db):
    """Columns that held a secret nothing reads any more: upstream's Strava API tokens (services/vault.DEAD), and Settings.feedToken once
    services/feed_tokens.py has moved it to a FeedToken row. Emptied with secure_delete on, so their bytes go too, then dropped. feedToken
    stays while it still holds a value (encrypted with a key this server doesn't have: a restore from another server), so it isn't lost.
    An older Headwind adds feedToken back, empty, and never reads the Athlete ones. Commits when it drops something."""
    from services import vault
    gone = [(t, c) for t, cols in vault.DEAD.items() for c in vault.present(db, t, cols)]
    if vault.present(db, 'Settings', ['feedToken']):
        if not db.execute("SELECT 1 FROM Settings WHERE feedToken <> ''").fetchone():
            gone.append(('Settings', 'feedToken'))
    if not gone:
        return
    db.commit()
    with vault.secure_delete(db):
        for table, col in gone:
            db.execute(f'UPDATE {table} SET {col}=NULL')
            try:
                db.execute(f'ALTER TABLE {table} DROP COLUMN {col}')
            except sqlite3.OperationalError as e:       # SQLite before 3.35: left empty
                logging.getLogger(__name__).info('Left %s.%s empty, not dropped: %s', table, col, e)
        db.commit()
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')


# Columns that can hold most of a megabyte, kept at the end of their table. SQLite stores a large row as a chain of overflow pages and reads its
# columns in order, so reading any column that comes after a large one means reading the whole chain: `source` or `bikeId` for every activity read
# every activity's GPS streams. A column added later with ALTER TABLE lands after these, and the next start moves it in front (heavy_last).
HEAVY_COLUMNS = {
    'Activity':    ['summaryPolyline', 'description', 'notes', 'aiKudos', 'rawData', 'laps'],
    'GarminDaily': ['hrStream', 'bodyBatteryStream'],
}
_HEAVY_BATCH = 50       # rows moved per commit: a big activity's streams are ~1 MB


def _coldef(col, fks, one_pk):
    _, name, typ, notnull, dflt, pk = col
    s = f'"{name}" {typ}'.rstrip()
    if pk and one_pk:
        s += ' PRIMARY KEY'
    if notnull:
        s += ' NOT NULL'
    if dflt is not None:
        s += f' DEFAULT ({dflt})'
    if name in fks:
        s += f' REFERENCES {fks[name][0]}({fks[name][1]})'
    return s


def heavy_last(db, table, heavy):
    """Rebuild `table` with the `heavy` columns (in that order) after every other one, when they aren't already. Rows move to <table>_new
    _HEAVY_BATCH at a time, each batch one commit (the copy and the delete together), so a start-up stopped halfway carries on from there next
    time and the file never holds two copies: the pages a batch frees take the next one. The swap at the end (drop the empty old table, rename,
    indexes, triggers, the views over it) is one transaction. Returns the rows moved, or None when nothing needed doing. Commits."""
    new = f'{table}_new'
    cols = db.execute(f'PRAGMA table_info({table})').fetchall()
    if not cols:
        return None
    names = [c[1] for c in cols]
    heavy = [h for h in heavy if h in names]
    resuming = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", [new]).fetchone()
    if not resuming and names[len(names) - len(heavy):] == heavy:
        return None
    if not resuming:
        fks = {r[3]: (r[2], r[4]) for r in db.execute(f'PRAGMA foreign_key_list({table})')}
        order = [c for c in cols if c[1] not in heavy] + [c for h in heavy for c in cols if c[1] == h]
        pk = [c[1] for c in sorted((c for c in cols if c[5]), key=lambda c: c[5])]
        defs = [_coldef(c, fks, len(pk) == 1) for c in order] + ([f"PRIMARY KEY ({', '.join(pk)})"] if len(pk) > 1 else [])
        db.execute(f"CREATE TABLE {new} ({', '.join(defs)})")
        db.commit()
    keep = [c[1] for c in db.execute(f'PRAGMA table_info({new})').fetchall()]
    keep = ', '.join(f'"{c}"' for c in keep if c in names)
    # Triggers on the old table would fire on every row moved (services/tracks.py drops a track summary on delete); its ensure_schema makes them
    # again on the new table. Kept with the indexes and views, put back at the swap.
    triggers = db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", [table]).fetchall()
    for name, _ in triggers:
        db.execute(f'DROP TRIGGER "{name}"')
    db.commit()
    log = logging.getLogger(__name__)
    moved, total = 0, db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
    while True:
        ids = [r[0] for r in db.execute(f'SELECT rowid FROM {table} ORDER BY rowid LIMIT ?', [_HEAVY_BATCH])]
        if not ids:
            break
        marks = ','.join('?' * len(ids))
        db.execute(f'INSERT INTO {new} (rowid, {keep}) SELECT rowid, {keep} FROM {table} WHERE rowid IN ({marks})', ids)
        db.execute(f'DELETE FROM {table} WHERE rowid IN ({marks})', ids)
        db.commit()
        moved += len(ids)
        if moved % (_HEAVY_BATCH * 20) < _HEAVY_BATCH:
            log.warning('%s: large columns moved to the end of the row, %d of %d rows', table, moved, total)
    others = db.execute("SELECT type, name, sql FROM sqlite_master WHERE type IN ('index', 'trigger') AND tbl_name=? AND sql IS NOT NULL",
                        [table]).fetchall()
    views = db.execute("SELECT name, sql FROM sqlite_master WHERE type='view'").fetchall()   # any of them can read the table
    # A trigger on another table that writes to this one (services/streams.py's) stops the rename too while the table is gone
    writers = [(n, s) for n, s in db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name<>? AND sql IS NOT NULL",
                                             [table]).fetchall() if f' {table} ' in f' {s} '.replace('(', ' ').replace('.', ' ')]
    db.execute('BEGIN IMMEDIATE')
    for name, _ in views:
        db.execute(f'DROP VIEW "{name}"')
    for name, _ in writers:
        db.execute(f'DROP TRIGGER "{name}"')
    db.execute(f'DROP TABLE {table}')
    db.execute(f'ALTER TABLE {new} RENAME TO {table}')
    for _, _, sql in others:
        db.execute(sql)
    for _, sql in triggers + writers:
        db.execute(sql)
    for _, sql in views:
        db.execute(sql)
    db.commit()
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    return moved


# Settings flags of the once-only start-up repairs in migrate_db, all set on a new database. Not garminHistoryDone or garminWeightsDone: those
# are downloads still to do. Step 1 sets those it made (_STEP_1_FLAGS, as they were then); a later one's step adds its column, and sets it done
# where there are no activities to repair.
_STEP_1_FLAGS = ('distanceBackfillDone', 'utcStartFixDone', 'awayStartRecheckDone', 'localZoneFixDone', 'workoutDupCheckDone', 'dupNameFixDone',
                 'segmentFamiliesDone', 'segmentBikesMergedDone', 'movingTimeFixDone', 'segmentMatchFixDone', 'sportEffortsDone',
                 'movingTimePausedDone', 'bestEffortsCleanDone', 'sensorTopSpeedDone', 'mmDistancesDone', 'stravaManualDone', 'sanityAllSportsDone',
                 'liveParkedFixDone', 'strandedParkedFixDone', 'segmentClimbFloorDone', 'ebikeSportDone', 'segmentStopsDone',
                 'segmentRouteDone', 'segmentLapsDone', 'dupMatchFixDone')
# sanityAllSportsDone is no repair's since step 49: the "looks wrong" kind's VERSION took its place (services/checks/looks_wrong.fill)
_REPAIR_FLAGS = tuple(f for f in _STEP_1_FLAGS if f != 'sanityAllSportsDone') + (
    'bestEffortsKmDone', 'upstreamExtrasDone', 'sensorDistanceDone', 'bestEffortsSpreadDone', 'appRouteFixDone', 'averageTopSpeedDone',
    'stravaMovingDone', 'gpxTotalsDone', 'trackClimbDone', 'movingTimeOverDone', 'topsFilledDone', 'leadInDone',
    'dupTracksDone', 'fileFiguresDone')


# One row per effort: an activity that rides a segment twice (two laps of a trail centre's loop) has two, told apart by startSecs, the seconds
# into the activity's time stream where each starts (services/segments.match_segment_efforts). NULL on an effort kept from before laps counted.
_SEGMENT_EFFORT_SQL = '''
    CREATE TABLE IF NOT EXISTS {name} (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        segmentId    INTEGER NOT NULL REFERENCES Segment(id) ON DELETE CASCADE,
        activityId   TEXT NOT NULL,
        activityDate TEXT,
        elapsedSecs  INTEGER NOT NULL,
        avgSpeedMps  REAL,
        isPR         INTEGER DEFAULT 0,
        createdAt    TEXT DEFAULT (datetime('now')),
        approx       INTEGER DEFAULT 0,
        startSecs    INTEGER,
        UNIQUE(segmentId, activityId, startSecs)
    )
'''


def _efforts_per_lap(db):
    """SegmentEffort as it was before laps counted (UNIQUE(segmentId, activityId): one effort per activity, its fastest lap) rebuilt as
    _SEGMENT_EFFORT_SQL, rows and ids kept. Small (a row per effort), so one transaction. Its index and triggers are made again further on in
    migrate_db (idx_effort_activity, services/data_version.ensure_schema); services/segments.rematch_laps finds the other laps. Commits."""
    cols = 'id, segmentId, activityId, activityDate, elapsedSecs, avgSpeedMps, isPR, createdAt, approx'
    db.commit()
    db.execute('BEGIN IMMEDIATE')
    db.execute('DROP TABLE IF EXISTS SegmentEffort_new')
    db.execute(_SEGMENT_EFFORT_SQL.format(name='SegmentEffort_new'))
    db.execute(f'INSERT INTO SegmentEffort_new ({cols}) SELECT {cols} FROM SegmentEffort')
    db.execute('DROP TABLE SegmentEffort')
    db.execute('ALTER TABLE SegmentEffort_new RENAME TO SegmentEffort')
    db.commit()


def _step_1(db):
    """The tables of database.py, as every start made them before the steps were numbered (0.7.42): on a new database, everything; on any older
    one, upstream's 0.5 included, what's missing, found from what's there, with the moves between tables (walks and runs into Activity, one
    segment effort per lap). Commits as it goes, and is safe to run again after being stopped halfway."""
    # ── Create all tables first ──────────────────────────────────────
    db.execute('''
        CREATE TABLE IF NOT EXISTS Rider (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            avatarPath TEXT,
            isDefault  INTEGER DEFAULT 0,
            haDevice   TEXT
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS Activity (
            id                  TEXT PRIMARY KEY,
            name                TEXT,
            type                TEXT,
            sportType           TEXT,
            startDate           TEXT,
            startDateLocal      TEXT,
            timezone            TEXT,
            distance            REAL,
            movingTime          INTEGER,
            elapsedTime         INTEGER,
            totalElevationGain  REAL,
            averageSpeed        REAL,
            maxSpeed            REAL,
            averageHeartrate    REAL,
            maxHeartrate        REAL,
            averageWatts        REAL,
            maxWatts            REAL,
            weightedAvgWatts    REAL,
            kilojoules          REAL,
            averageCadence      REAL,
            calories            REAL,
            sufferScore         REAL,
            startLat            REAL,
            startLng            REAL,
            city                TEXT,
            country             TEXT,
            summaryPolyline     TEXT,
            kudosCount          INTEGER,
            streams             TEXT,
            rawData             TEXT,
            description         TEXT,
            notes               TEXT,
            riderId             INTEGER REFERENCES Rider(id),
            weatherTempC        REAL,
            weatherWindKph      REAL,
            weatherGustKph      REAL,
            weatherWindDir      INTEGER,
            weatherHumidity     INTEGER,
            weatherRainMm       REAL,
            weatherCode         INTEGER,
            weatherSummary      TEXT,
            weatherWindRel      TEXT,
            aiKudos             TEXT,
            createdAt           TEXT DEFAULT (datetime('now')),
            updatedAt           TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS Settings (
            id               INTEGER PRIMARY KEY,
            aiProvider       TEXT,
            openaiKey        TEXT,
            openaiModel      TEXT,
            ollamaUrl        TEXT,
            ollamaModel      TEXT,
            ntfyUrl          TEXT,
            webhookSubId     TEXT,
            mqttHost         TEXT,
            mqttPort         INTEGER DEFAULT 1883,
            mqttUser         TEXT,
            mqttPassword     TEXT,
            coachingGoals    TEXT,
            coachPersonality TEXT DEFAULT 'default',
            garminEmail      TEXT,
            garminPassword   TEXT,
            garminSyncHours  REAL DEFAULT 0.5
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS GarminDaily (
            date         TEXT PRIMARY KEY,
            restingHR    INTEGER,
            hrv          INTEGER,
            hrvBalanced  INTEGER DEFAULT 0,
            sleepHours   REAL,
            sleepScore   INTEGER,
            bodyBattery  INTEGER,
            steps        INTEGER,
            stressScore  INTEGER
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS Segment (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            name             TEXT NOT NULL,
            startLat         REAL NOT NULL,
            startLng         REAL NOT NULL,
            endLat           REAL NOT NULL,
            endLng           REAL NOT NULL,
            distanceM        REAL,
            elevationGainM   REAL,
            sourceActivityId TEXT,
            polyline         TEXT,
            createdAt        TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute(_SEGMENT_EFFORT_SQL.format(name='SegmentEffort'))

    db.execute('''
        CREATE TABLE IF NOT EXISTS RideMemory (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            rideId      TEXT UNIQUE NOT NULL,
            rideDate    TEXT,
            rideName    TEXT,
            distanceMi  REAL,
            movingTime  INTEGER,
            elevationFt REAL,
            avgSpeedMph REAL,
            avgPower    REAL,
            normPower   REAL,
            avgHR       REAL,
            calories    REAL,
            userNotes   TEXT,
            aiSummary   TEXT,
            tags        TEXT,
            createdAt   TEXT DEFAULT (datetime('now')),
            updatedAt   TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS Athlete (
            id           INTEGER PRIMARY KEY,
            firstname    TEXT,
            lastname     TEXT,
            profile      TEXT,
            expiresAt    INTEGER
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS BestEffort (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            activityId   TEXT NOT NULL,
            activityDate TEXT NOT NULL,
            distanceMi   REAL NOT NULL,
            elapsedSecs  INTEGER NOT NULL,
            avgSpeedMps  REAL,
            UNIQUE(activityId, distanceMi)
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS FoodLog (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId    INTEGER REFERENCES Rider(id),
            logDate    TEXT NOT NULL,
            barcode    TEXT,
            foodName   TEXT NOT NULL,
            calories   REAL,
            protein    REAL,
            carbs      REAL,
            fat        REAL,
            servingG   REAL,
            quantity   REAL DEFAULT 1,
            createdAt  TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS HydrationLog (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId   INTEGER REFERENCES Rider(id),
            logDate   TEXT NOT NULL,
            ml        INTEGER NOT NULL,
            createdAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.commit()

    # ── Backfill columns added after initial release ─────────────────
    # (Safe to run on old DBs that predate the CREATE TABLE above)

    rider_cols = {r[1] for r in db.execute('PRAGMA table_info(Rider)').fetchall()}
    if 'haDevice' not in rider_cols:
        db.execute('ALTER TABLE Rider ADD COLUMN haDevice TEXT')

    act_cols = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    for col, defn in [
        ('riderId',         'INTEGER REFERENCES Rider(id)'),
        ('description',     'TEXT'),
        ('notes',           'TEXT'),
        ('weatherTempC',    'REAL'),
        ('weatherWindKph',  'REAL'),
        ('weatherGustKph',  'REAL'),
        ('weatherWindDir',  'INTEGER'),
        ('weatherHumidity', 'INTEGER'),
        ('weatherRainMm',   'REAL'),
        ('weatherCode',     'INTEGER'),
        ('weatherSummary',  'TEXT'),
        ('weatherWindRel',  'TEXT'),
        ('weatherSource',   'TEXT'),
        ('flagReason',      'TEXT'),
        ('flagDismissed',   'INTEGER'),
        ('aiKudos',         'TEXT'),
        ('aiKudosAt',       'TEXT'),
        ('caloriesRaw',     'REAL'),
        ('originId',        'TEXT'),     # a ride that was a workout: the id it first came in with (services/origin.py)
        ('steps',           'INTEGER'),  # walks, runs, hikes: from the phone or watch
        ('source',          'TEXT'),     # how a walk, run, ... arrived: 'android', 'garmin', 'manual', 'converted', ... (was Workout.source)
        ('commute',         'INTEGER'),  # 1 a commute, 0 the rider said it isn't, NULL never said (a Strava import may then tick it)
        ('srcUpdatedAt',    'TEXT'),     # a friend's ride: their updatedAt for it once matched here, '' until then, NULL from before 0.7.6 (routes/friends.py)
        ('laps',            'TEXT'),     # the device's laps and a pool swim's lengths, JSON (services/parser.fit_laps); NULL for one lap and no lengths
    ]:
        if col not in act_cols:
            db.execute(f'ALTER TABLE Activity ADD COLUMN {col} {defn}')

    if 'riderId' in act_cols and 'riderId' not in act_cols:
        default = db.execute('SELECT id FROM Rider WHERE isDefault=1 LIMIT 1').fetchone()
        if default:
            db.execute('UPDATE Activity SET riderId=? WHERE riderId IS NULL', [default[0]])

    settings_cols = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    for col, defn in [
        ('ntfyUrl',          'TEXT'),
        ('webhookSubId',     'TEXT'),
        ('mqttHost',         'TEXT'),
        ('mqttPort',         'INTEGER DEFAULT 1883'),
        ('mqttUser',         'TEXT'),
        ('mqttPassword',     'TEXT'),
        ('mqttTls',          'INTEGER DEFAULT 0'),     # Settings → Home Assistant: connect over TLS (services/mqtt.connection)
        ('mqttCaFile',       'TEXT'),                  # the CA file for the broker's certificate, on this server; blank = the system's
        ('coachingGoals',    'TEXT'),
        ('coachPersonality', "TEXT DEFAULT 'default'"),
        ('aiAutoAnalyse',    'INTEGER DEFAULT 0'),     # analyse each new ride as it's imported (services/auto_analyse.py)
        ('garminEmail',      'TEXT'),
        ('garminPassword',   'TEXT'),      # no longer kept: only an older install's, until services/garmin._client swaps it for tokens
        ('garminSyncHours',  'REAL DEFAULT 0.5'),
        ('garminSignInNeeded',   'TEXT'),      # when Garmin stopped accepting the saved sign-in (services/garmin._client); NULL = fine
        ('friendSyncInterval',       'INTEGER DEFAULT 15'),
        ('garminActivitySyncDate',   'TEXT'),
        ('garminSyncMode',           "TEXT DEFAULT 'health'"),
        ('heightCm',             'REAL'),
        ('sex',                  'TEXT'),
        ('birthYear',            'INTEGER'),
        ('activityFactor',       'REAL'),
        ('lossLbPerWeek',        'REAL'),
        ('stepGoal',             'INTEGER'),
        ('stepsSource',          'TEXT'),        # 'garmin' / 'phone', NULL = automatic (services/steps.py)
        ('goalAuto',             'INTEGER DEFAULT 0'),
        ('goalAutoLast',         'TEXT'),
        ('rideKcalWeek',         'REAL'),
        ('rideGoalWeek',         'INTEGER'),
        ('goalWeightKg',         'REAL'),
        ('holidayStart',         'TEXT'),
        ('holidayEnd',           'TEXT'),
        ('garminLastOk',         'TEXT'),
        ('garminLastError',      'TEXT'),
        ('garminDeviceSync',     'TEXT'),
        ('garminSweepAt',        'TEXT'),      # when the Garmin sync last read all its recent days (services/garmin.health_days)
        ('garminChangesBefore',  'TEXT'),      # the older block the daily check for changes in Garmin reads next ends here (services/garmin_changes.run)
        ('garminFailCount',      'INTEGER DEFAULT 0'),
        ('garminHistoryFrom',    'TEXT'),      # how far back to pull health history: NULL = not asked yet, 'all', 'none' or a YYYY-MM-DD
        ('garminHistoryCursor',  'TEXT'),      # oldest day the history backfill has covered so far
        ('garminHistoryDone',    'INTEGER DEFAULT 0'),
        ('garminHistoryStatus',  'TEXT'),
        ('garminHistoryRetryAt', 'TEXT'),      # after a rate limit or outage, don't try again before this (UTC ISO)
        ('utcStartFixDone',      'INTEGER DEFAULT 0'),
        ('awayStartRecheckDone', 'INTEGER DEFAULT 0'),
        ('localZoneFixDone',     'INTEGER DEFAULT 0'),   # local times taken where each activity happened, Garmin's zoneless times read as UTC, pieces of rides matched (services/start_times.fix_local_zones)
        ('workoutDupCheckDone',  'INTEGER DEFAULT 0'),   # walks, runs, ... checked once for duplicates after the merge (services/duplicates.recheck_workouts)   # duplicates re-checked on the UTC instant for rides recorded abroad (services/start_times.py)
        ('dupNameFixDone',       'INTEGER DEFAULT 0'),   # merged activities given back the name chosen on the copy set aside (services/duplicates.recover_names)
        ('segmentFamiliesDone',  'INTEGER DEFAULT 0'),   # segments split into ride / on foot, efforts and PRs picked again (services/segments.regroup)
        ('segmentBikesMergedDone', 'INTEGER DEFAULT 0'), # 0.7.3's e-bike segments merged into the ride ones, PRs per pedal / e-bike (services/segments.merge_bikes)
        ('movingTimeFixDone',      'INTEGER DEFAULT 0'), # moving times a broken lap timer made a few seconds, taken from the track (services/moving_time.repair)
        ('segmentMatchFixDone',    'INTEGER DEFAULT 0'), # 0.7.7's matching fixes: loops cut again, tracks realigned, every segment matched again (services/segments.repair_matching)
        ('sportEffortsDone',       'INTEGER DEFAULT 0'), # best times worked out for every run and swim already saved (services/sport_records.ensure)
        ('movingTimePausedDone',   'INTEGER DEFAULT 0'), # moving times that counted the stops (auto-pause off) taken from the track (services/moving_time.repair_paused)
        ('bestEffortsCleanDone',   'INTEGER DEFAULT 0'), # best times worked out again without GPS jumps and speed-sensor faults (services/best_times_redo.py)
        ('sensorTopSpeedDone',     'INTEGER DEFAULT 0'), # top speeds from the GPS where the speed sensor went wrong (services/max_stats.fix_sensor_top_speed)
        ('mmDistancesDone',        'INTEGER DEFAULT 0'), # distances an old Strava import stored in mm, of every sport (services/mm_distances.fix)
        ('stravaManualDone',       'INTEGER DEFAULT 0'), # manual entries an old Strava import saved unmarked, marked and brought back (services/strava_manual.fix)
        ('liveParkedFixDone',      'INTEGER DEFAULT 0'), # activities both live and set aside as a copy (a Strava export before 0.7.11), decided again (services/duplicates.repair_live_parked)
        ('strandedParkedFixDone',  'INTEGER DEFAULT 0'), # copies left behind a deleted activity moved behind the live one of the same ride (services/duplicates.repair_stranded_parked)
        ('dupMatchFixDone',        'INTEGER DEFAULT 0'), # copies set aside checked against the one kept, every activity against the 0.7.41 matching rules (services/duplicates.recheck_matching)
        ('sanityAllSportsDone',    'INTEGER DEFAULT 0'), # every sport checked once against the "looks wrong" limits: since step 49 that kind's VERSION (checks/looks_wrong.fill)
        ('segmentClimbFloorDone',  'INTEGER DEFAULT 0'), # steep segments matched again with a speed floor that drops on a climb (services/segments.rematch_climbs)
        ('segmentStopsDone',       'INTEGER DEFAULT 0'), # every segment matched again with stops left out of the speed floor and waits at the ends out of the time (services/segments.rematch_stops)
        ('segmentRouteDone',       'INTEGER DEFAULT 0'), # every segment matched again with efforts that must follow its shape (services/segments.rematch_routes)
        ('segmentLapsDone',        'INTEGER DEFAULT 0'), # every segment matched again with an effort for each lap, not one per activity (services/segments.rematch_laps)
        ('ebikeSportDone',         'INTEGER DEFAULT 0'), # rides on an e-bike made e-bike rides (services/gear.ebike_rides)
        ('garminWeightsDone',    'INTEGER DEFAULT 0'),   # weigh-in history fetched on its own (services/garmin.backfill_weigh_ins)
        ('garminWeightsRetryAt', 'TEXT'),
        ('garminWeightsStatus',  'TEXT'),   # imported rides' UTC start times moved to local time (services/start_times.py)
        ('haUrl',                'TEXT'),
        ('haToken',              'TEXT'),
        ('haEntityMap',          'TEXT'),
        ('haSyncMinutes',        'INTEGER'),
        ('haLastSync',           'TEXT'),
        ('haLastResult',         'TEXT'),
        ('haWeatherEntity',      'TEXT'),
        ('haWeatherCondition',   'TEXT'),
        ('haWeatherTempC',       'REAL'),
        ('haWeatherUpdatedAt',   'TEXT'),
        ('installId',            'TEXT'),
        ('telemetryOptOut',      'INTEGER DEFAULT 0'),
        ('telemetryPingedAt',    'TEXT'),
        ('nutritionCalGoal',     'INTEGER'),
        ('nutritionProteinGoal', 'INTEGER'),
        ('nutritionCarbGoal',    'INTEGER'),
        ('nutritionFatGoal',     'INTEGER'),
        ('nutritionSugarGoal',   'INTEGER'),
        ('nutritionAlcoholWeekGoal', 'REAL'),
        ('nutritionWaterGoalMl', 'INTEGER DEFAULT 2500'),
        ('nutritionBmrKcal',     'INTEGER'),
        ('units',                "TEXT DEFAULT 'imperial'"),
        ('appearance',           "TEXT DEFAULT 'auto'"),     # the web UI: auto (follows the device), light or dark (routes/settings.APPEARANCES)
        ('distanceBackfillDone', 'INTEGER DEFAULT 0'),
        ('nutritionWeightUnit',     "TEXT DEFAULT 'stlb'"),
        ('nutritionWeightEmaAlpha', 'REAL DEFAULT 0.1'),
        ('dietStartDate',           'TEXT'),
        ('weightMilestoneLines',    'INTEGER DEFAULT 1'),    # 0 = the weight graph hides its every-stone / every-5-kg lines
        ('calorieAdjustPct',       'REAL DEFAULT 0'),
        ('claudeKey',              'TEXT'),
        ('claudeModel',            'TEXT'),
        ('timeZone',               'TEXT'),     # IANA name; blank = the server's zone (services/tz.py)
        ('birthDate',              'TEXT'),     # YYYY-MM-DD; replaces birthYear for the age (services/goal_model.profile)
        ('birthDateGuessed',       'INTEGER DEFAULT 0'),    # 1 = filled in as 1 January from birthYear; the profile forms ask for the real date
        ('thunderforestKey',       'TEXT'),     # optional map keys (services/map_tiles.py), sealed by services/vault.py
        ('osMapsKey',              'TEXT'),
        ('externalUrl',            'TEXT'),     # the outside address (services/external_url.py); blank = APP_URL
    ]:
        if col not in settings_cols:
            db.execute(f'ALTER TABLE Settings ADD COLUMN {col} {defn}')
    if 'timeZone' not in settings_cols:                 # an install from before the setting: keep the zone it has always used
        db.execute("UPDATE Settings SET timeZone='Europe/London' WHERE id=1")
    if 'birthDate' not in settings_cols:                # only the year was known: 1 January of it, until the real date is entered
        db.execute("UPDATE Settings SET birthDate=printf('%04d-01-01', birthYear), birthDateGuessed=1 WHERE birthYear BETWEEN 1900 AND 2100")

    db.execute('''
        CREATE TABLE IF NOT EXISTS Friend (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            url         TEXT NOT NULL,
            token       TEXT,
            riderId     INTEGER REFERENCES Rider(id),
            lastSynced  TEXT,
            createdAt   TEXT DEFAULT (datetime('now'))
        )
    ''')

    garmin_cols = {r[1] for r in db.execute('PRAGMA table_info(GarminDaily)').fetchall()}
    for col, defn in [
        ('steps',              'INTEGER'),
        ('stressScore',        'INTEGER'),
        ('hrStream',           'TEXT'),
        ('bodyBatteryStream',  'TEXT'),
        ('totalCalories',  'INTEGER'),
        ('activeCalories', 'INTEGER'),
        ('totalCaloriesRaw',  'REAL'),
        ('activeCaloriesRaw', 'REAL'),
    ]:
        if col not in garmin_cols:
            db.execute(f'ALTER TABLE GarminDaily ADD COLUMN {col} {defn}')

    seg_cols = {r[1] for r in db.execute('PRAGMA table_info(Segment)').fetchall()}
    for col, defn in [
        ('polyline',       'TEXT'),
        ('elevationGainM', 'REAL'),
        ('friendId',       'INTEGER REFERENCES Friend(id)'),
        ('sourceSegId',    'INTEGER'),
        ('matchPending',   'INTEGER'),   # a friend's segment that is new or moved and not matched yet (routes/friends.py)
    ]:
        if col not in seg_cols:
            db.execute(f'ALTER TABLE Segment ADD COLUMN {col} {defn}')

    eff_cols = {r[1] for r in db.execute('PRAGMA table_info(SegmentEffort)').fetchall()}
    if 'approx' not in eff_cols:        # 1 = close-but-not-exact match (time estimated); see services/segments.match_segment_close
        db.execute('ALTER TABLE SegmentEffort ADD COLUMN approx INTEGER DEFAULT 0')
    if 'startSecs' not in eff_cols:
        _efforts_per_lap(db)

    friend_cols = {r[1] for r in db.execute('PRAGMA table_info(Friend)').fetchall()}
    if 'riderName' not in friend_cols:
        db.execute('ALTER TABLE Friend ADD COLUMN riderName TEXT')
    if 'lastFoodSync' not in friend_cols:
        db.execute('ALTER TABLE Friend ADD COLUMN lastFoodSync TEXT')

    db.execute('''
        CREATE TABLE IF NOT EXISTS PlannedRoute (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            name      TEXT NOT NULL,
            waypoints TEXT NOT NULL,
            createdAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS FoodOverride (
            barcode     TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            brand       TEXT,
            kcal100g    REAL,
            protein100g REAL,
            carbs100g   REAL,
            fat100g     REAL,
            servingG    REAL,
            updatedAt   TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS SavedMeal (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            name      TEXT NOT NULL,
            createdAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS SavedMealItem (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            mealId   INTEGER NOT NULL REFERENCES SavedMeal(id) ON DELETE CASCADE,
            foodName TEXT NOT NULL,
            calories REAL,
            protein  REAL,
            carbs    REAL,
            fat      REAL,
            servingG REAL,
            barcode  TEXT
        )
    ''')

    food_log_cols = {r[1] for r in db.execute('PRAGMA table_info(FoodLog)').fetchall()}
    for col, defn in [
        ('mealType',        "TEXT DEFAULT 'uncategorised'"),
        ('source',          "TEXT DEFAULT 'manual'"),
        ('brand',           'TEXT'),
        ('imageUrl',        'TEXT'),
        ('nutriScoreGrade', 'TEXT'),
        ('fibre',           'REAL'),
        ('sugar',           'REAL'),
        ('alcoholUnits',    'REAL'),
    ]:
        if col not in food_log_cols:
            db.execute(f'ALTER TABLE FoodLog ADD COLUMN {col} {defn}')

    food_override_cols = {r[1] for r in db.execute('PRAGMA table_info(FoodOverride)').fetchall()}
    for col, defn in [
        ('imageUrl',        'TEXT'),
        ('nutriScoreGrade', 'TEXT'),
        ('fibre100g',       'REAL'),
    ]:
        if col not in food_override_cols:
            db.execute(f'ALTER TABLE FoodOverride ADD COLUMN {col} {defn}')

    cf_cols = {r[1] for r in db.execute('PRAGMA table_info(CustomFood)').fetchall()}
    if cf_cols and 'fibre100g' not in cf_cols:      # (cf_cols empty = brand-new DB; the table is created below with the column)
        db.execute('ALTER TABLE CustomFood ADD COLUMN fibre100g REAL')
    fc_cols = {r[1] for r in db.execute('PRAGMA table_info(FoodCache)').fetchall()}
    if fc_cols and 'fibre100g' not in fc_cols:
        db.execute('ALTER TABLE FoodCache ADD COLUMN fibre100g REAL')

    saved_meal_item_cols = {r[1] for r in db.execute('PRAGMA table_info(SavedMealItem)').fetchall()}
    if saved_meal_item_cols and 'fibre' not in saved_meal_item_cols:
        db.execute('ALTER TABLE SavedMealItem ADD COLUMN fibre REAL')
    if saved_meal_item_cols and 'sugar' not in saved_meal_item_cols:
        db.execute('ALTER TABLE SavedMealItem ADD COLUMN sugar REAL')

    db.execute('''
        CREATE TABLE IF NOT EXISTS WeightLog (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId   INTEGER REFERENCES Rider(id),
            logDate   TEXT NOT NULL,
            weightKg  REAL NOT NULL,
            source    TEXT DEFAULT 'manual',
            sourceDetail TEXT,
            createdAt TEXT DEFAULT (datetime('now')),
            UNIQUE(riderId, logDate)
        )
    ''')
    # Garmin's own sourceType for a 'garmin' row (MANUAL = typed into Garmin Connect, anything else a scale); NULL for other sources
    if 'sourceDetail' not in {r[1] for r in db.execute('PRAGMA table_info(WeightLog)').fetchall()}:
        db.execute('ALTER TABLE WeightLog ADD COLUMN sourceDetail TEXT')

    db.execute('''
        CREATE TABLE IF NOT EXISTS FoodFavourite (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId   INTEGER REFERENCES Rider(id),
            barcode   TEXT,
            foodName  TEXT NOT NULL,
            brand     TEXT,
            calories  REAL,
            protein   REAL,
            carbs     REAL,
            fat       REAL,
            servingG  REAL,
            imageUrl  TEXT,
            createdAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS CustomFood (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId   INTEGER REFERENCES Rider(id),
            name      TEXT NOT NULL,
            brand     TEXT,
            calories  REAL,
            protein   REAL,
            carbs     REAL,
            fat       REAL,
            servingG  REAL,
            imageUrl  TEXT,
            createdAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS RecipeBook (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId   INTEGER REFERENCES Rider(id),
            name      TEXT NOT NULL,
            nameKey   TEXT NOT NULL,
            calories  REAL NOT NULL,
            protein   REAL,
            carbs     REAL,
            fat       REAL,
            createdAt TEXT DEFAULT (datetime('now')),
            updatedAt TEXT DEFAULT (datetime('now'))
        )
    ''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_recipebook_key ON RecipeBook(riderId, nameKey)')

    db.execute('''
        CREATE TABLE IF NOT EXISTS BodyMetric (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId   INTEGER REFERENCES Rider(id),
            logDate   TEXT NOT NULL,
            metric    TEXT NOT NULL,
            value     REAL NOT NULL,
            unit      TEXT,
            source    TEXT DEFAULT 'homeassistant',
            updatedAt TEXT DEFAULT (datetime('now')),
            UNIQUE(riderId, logDate, metric)
        )
    ''')

    db.execute('''
        CREATE TABLE IF NOT EXISTS FoodImage (
            nameKey   TEXT PRIMARY KEY,
            name      TEXT NOT NULL,
            imageUrl  TEXT NOT NULL,
            updatedAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    # Every activity, of every sport, is a row in Activity. Walks, runs, swims, ... used to have a table of their own (Workout); _merge_workouts
    # moves an old install's rows across once. Ride is a view of the rides in Activity (services/sports.RIDE_SQL): about 80 queries read rides only.
    if 'sport' not in {r[1] for r in db.execute('PRAGMA table_info(Segment)').fetchall()}:
        db.execute("ALTER TABLE Segment ADD COLUMN sport TEXT DEFAULT 'ride'")
    merged = _merge_workouts(db)
    dropped = _drop_merge_leftovers(db)
    if dropped:
        import logging
        logging.getLogger(__name__).warning('One table for every activity: dropped the Workout view and %s (kept by 0.7.0)', ', '.join(dropped))
    db.execute('CREATE INDEX IF NOT EXISTS idx_activity_rider_date ON Activity(riderId, startDateLocal)')
    # SegmentEffort's own index starts with segmentId, so an activity's efforts (re-matching or deleting it, its page) scanned the whole table;
    # the food and water logs are read by rider and day and had no index at all.
    db.execute('CREATE INDEX IF NOT EXISTS idx_effort_activity ON SegmentEffort(activityId)')
    db.execute('CREATE INDEX IF NOT EXISTS idx_foodlog_rider_date ON FoodLog(riderId, logDate)')
    db.execute('CREATE INDEX IF NOT EXISTS idx_hydration_rider_date ON HydrationLog(riderId, logDate)')
    # Phone sensor recordings kept beside rides (see services/sensors.py): one row per recording, attached to the overlapping ride by time.
    db.execute('''
        CREATE TABLE IF NOT EXISTS RideSensor (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            riderId     INTEGER NOT NULL,
            clientId    TEXT NOT NULL UNIQUE,
            startUtc    TEXT NOT NULL,
            endUtc      TEXT NOT NULL,
            data        TEXT NOT NULL,
            summary     TEXT,
            device      TEXT,
            mount       TEXT,
            sensorsOnly INTEGER DEFAULT 0,
            rideKind    TEXT,
            rideId      TEXT,
            createdAt   TEXT DEFAULT (datetime('now'))
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_ridesensor_ride ON RideSensor(rideId)')
    db.commit()

    # One row per paired phone/app. Only a SHA-256 of the token is stored; the token itself is shown once at pairing time.
    db.execute('''
        CREATE TABLE IF NOT EXISTS DeviceToken (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT NOT NULL,
            tokenHash  TEXT NOT NULL UNIQUE,
            createdAt  TEXT DEFAULT (datetime('now')),
            lastUsedAt TEXT,
            revokedAt  TEXT
        )
    ''')
    # A token a phone made for its Apple Watch (services/device_auth.create_child) names the phone's; revoking the phone revokes it too
    if 'parentId' not in {r[1] for r in db.execute('PRAGMA table_info(DeviceToken)').fetchall()}:
        db.execute('ALTER TABLE DeviceToken ADD COLUMN parentId INTEGER')

    # Phone-generated ids for queued offline writes, so a retried food/water log is applied once (see routes/nutrition.py log_food / add_water)
    db.execute('''
        CREATE TABLE IF NOT EXISTS ClientOp (
            clientId  TEXT PRIMARY KEY,
            kind      TEXT NOT NULL,
            entryId   INTEGER,
            createdAt TEXT DEFAULT (datetime('now'))
        )
    ''')

    # Foods friends' instances shared with us (their corrected products + barcode-less custom foods); see services/shared_foods.py
    db.execute('''
        CREATE TABLE IF NOT EXISTS SharedFood (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            friendId     INTEGER NOT NULL,
            origin       TEXT,
            kind         TEXT NOT NULL,
            key          TEXT NOT NULL,
            barcode      TEXT,
            name         TEXT NOT NULL,
            brand        TEXT,
            kcal100g     REAL, protein100g REAL, carbs100g REAL, fat100g REAL, fibre100g REAL,
            servingG     REAL,
            imageUrl     TEXT,
            nutriScoreGrade TEXT,
            srcUpdatedAt TEXT,
            syncedAt     TEXT,
            UNIQUE (friendId, kind, key)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_sharedfood_barcode ON SharedFood(barcode)')

    db.execute('''
        CREATE TABLE IF NOT EXISTS FoodCache (
            key             TEXT PRIMARY KEY,
            barcode         TEXT,
            name            TEXT NOT NULL,
            brand           TEXT,
            searchText      TEXT NOT NULL,
            kcal100g        REAL NOT NULL,
            protein100g     REAL,
            carbs100g       REAL,
            fat100g         REAL,
            sugars100g      REAL,
            fibre100g       REAL,
            servingG        REAL,
            imageUrl        TEXT,
            nutriScoreGrade TEXT,
            useCount        INTEGER DEFAULT 0,
            lastUsed        TEXT,
            fetchedAt       TEXT DEFAULT (datetime('now'))
        )
    ''')

    db.commit()

    # A brand-new DB gets these tables from the CREATE statements above, which predate some later columns, and the column checks
    # earlier in this function ran before the tables existed. Add anything still missing now that every table is there.
    for table, col, defn in (('CustomFood', 'fibre100g', 'REAL'), ('SavedMealItem', 'fibre', 'REAL'), ('FoodCache', 'fibre100g', 'REAL'), ('FoodCache', 'abv', 'REAL')):
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        if have and col not in have:
            db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {defn}')
    db.commit()

    # A new database (no Settings row, no activities) has nothing older to repair: its row starts with every once-only repair done. Otherwise
    # each repair returns early for want of the row, and the second start runs them all against the first import, which needed none of them.
    # The wizard's upsert copes with the row being there; a restored backup brings its own.
    if not db.execute('SELECT 1 FROM Settings WHERE id=1').fetchone() and not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('INSERT INTO Settings (id) VALUES (1)')
        db.execute(f"UPDATE Settings SET {', '.join(f'{f}=1' for f in _STEP_1_FLAGS)} WHERE id=1")
        db.commit()
    if merged:
        from services import tasks as _tasks
        _tasks.ensure_schema(db)
        _tasks.record(db, 'startup:merge_workouts', 'Walks, runs and other workouts moved in with the rides',
                      f"{merged['moved']} moved into one table of activities"
                      + (f"; {merged['same_id']} already there under the same id (that copy kept)" if merged['same_id'] else '')
                      + (f". The whole database as it was is in {merged['copy']}" if merged['copy'] else ''))
        db.commit()


def _ensure_service_tables(db):
    """The tables each service keeps for itself, made or brought up to date by its own ensure_schema (as the services also do before using them).
    Every start, after the steps: a service's new column goes in its ensure_schema, as before. Does not commit."""
    from services import (backup_tokens, best_efforts, challenges, connect, contacts, duplicates, feed_tokens, garmin_changes, garmin_failures, gear,
                          goal_news, goals, import_folder, jobs, kit, live_share, originals, photos, privacy_zones, reimport, segment_choice, segment_sources,
                          sport_records, storms, strava_export, strava_gear, streams, tasks, update_check)
    for mod in (streams, sport_records, best_efforts, duplicates, gear, kit, strava_gear, photos, feed_tokens, tasks, garmin_failures, reimport,
                strava_export, garmin_changes, goals, goal_news, challenges, connect, jobs, live_share, contacts, privacy_zones, segment_sources,
                segment_choice, storms, import_folder, originals, update_check, backup_tokens):
        mod.ensure_schema(db)


def _views_and_triggers(db):
    """The views and triggers made from code (services/sports.RIDE_SQL, the columns a friend's feed shares): made again whenever the code's differ
    from the database's. They hold no data, so this is every start, not a step. Does not commit."""
    from services.sports import RIDE_SQL
    views = {
        'Ride': f'CREATE VIEW Ride AS SELECT * FROM Activity WHERE {RIDE_SQL}',
        # segment leaderboards: no streams (heavy), only what they need (bikeId: pedal or e-bike, services/sports.segment_class)
        'SegActivity': '''CREATE VIEW SegActivity AS SELECT id, name, riderId, startDateLocal, sportType, bikeId FROM Activity''',
    }
    for name, sql in views.items():
        cur = db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name=?", [name]).fetchone()
        if not cur or ' '.join((cur[0] or '').split()) != ' '.join(sql.split()):      # only write when missing or changed, so start-up never takes a write lock needlessly
            db.execute(f'DROP VIEW IF EXISTS {name}')
            db.execute(sql)
    # A change to anything a friend's feed shares moves updatedAt on, so the feed's manifest tells friends which rides to fetch again
    # (routes/friends.py). Only a value that really changed: SQLite fires UPDATE OF for a column that was only rewritten. One that sets
    # updatedAt itself is left alone. Not calories: the calorie setting (services/calorie_adjust) rewrites every activity's, and that would
    # send every friend every ride again.
    shared = ('name', 'type', 'sportType', 'startDate', 'startDateLocal', 'distance', 'movingTime', 'elapsedTime', 'totalElevationGain',
              'averageSpeed', 'maxSpeed', 'averageHeartrate', 'maxHeartrate', 'averageWatts', 'weightedAvgWatts', 'averageCadence',
              'startLat', 'startLng', 'weatherTempC', 'weatherWindKph', 'weatherGustKph', 'weatherWindDir', 'weatherHumidity',
              'weatherRainMm', 'weatherCode', 'weatherSummary', 'weatherWindRel', 'steps', 'riderId')
    touch = (f"CREATE TRIGGER Activity_touch AFTER UPDATE OF {', '.join(shared)} ON Activity "
             f"WHEN NEW.updatedAt IS OLD.updatedAt AND ({' OR '.join(f'NEW.{c} IS NOT OLD.{c}' for c in shared)}) "
             "BEGIN UPDATE Activity SET updatedAt = strftime('%Y-%m-%d %H:%M:%f', 'now') WHERE id = NEW.id; END")
    cur = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='Activity_touch'").fetchone()
    if not cur or ' '.join((cur[0] or '').split()) != ' '.join(touch.split()):
        db.execute('DROP TRIGGER IF EXISTS Activity_touch')
        db.execute(touch)


def _every_start(db):
    """After the steps, at every start: the services' tables, the views and triggers, the large columns put last, the secrets nothing reads
    dropped, then the repairs, each once-only one guarded by its flag in Settings. Pages don't open until this is done, so a repair that
    reads every activity's streams and that nothing here depends on goes to the worker (services/best_times_redo.py). (What a stopped
    process left running is closed by the worker as it starts, services/worker.py: a web server starting again mustn't fail the jobs the worker
    is running.) Commits."""
    _ensure_service_tables(db)
    _views_and_triggers(db)
    db.commit()
    # Every Activity column is there now: put the large ones last (heavy_last), then the track summaries and their triggers (services/tracks.py).
    rebuilt = {t: heavy_last(db, t, cols) for t, cols in HEAVY_COLUMNS.items()}
    from services.tracks import ensure_schema as _tracks_schema
    _tracks_schema(db)
    from services.training_load import ensure_schema as _training_load_schema
    _training_load_schema(db)                           # the training figures: their triggers on Activity and ActivityStream
    from services.trail import ensure_schema as _trail_schema
    _trail_schema(db)                                   # its triggers on Activity too, which a rebuild drops
    from services.together import ensure_schema as _together_schema
    _together_schema(db)                                # activities done together: their triggers on Activity and ActivityStream
    from services.friend_photos import ensure_schema as _friend_photos_schema
    _friend_photos_schema(db)                           # the photos on friends' activities: its trigger on Activity
    from services import checks as _checks
    _checks.ensure_schema(db)                           # what the checks found and changed: their triggers on Activity and ActivityStream too
    from services.ebike_guess import ensure_schema as _ebike_guess_schema
    _ebike_guess_schema(db)                             # the rides looked at for a motor's help
    _checks.prune(db)                                   # ... and the rows of activities gone for good
    from services import news as _news
    _news.prune(db)                                     # news older than its page shows
    from services.data_version import ensure_schema as _data_version_schema
    _data_version_schema(db)
    from services.gear_due import ensure_schema as _gear_due_schema
    _gear_due_schema(db)                                # what gear is due: its triggers on Activity too
    _drop_dead_secrets(db)
    db.commit()

    # Start-up repairs below record what they did for Settings → Status and logs (services/tasks.py); what they put right without asking is in each
    # activity's history, and one notice for all of it (services/checks/auto.notice, after the last of them) links to check=auto
    from services import tasks as _tasks
    from services.checks import auto as _auto
    auto_since, auto_why = _auto.last_change_id(db), []
    if rebuilt.get('Activity'):
        _tasks.record(db, 'startup:heavy_last', 'Activities stored for faster pages',
                      f"{rebuilt['Activity']:,} activit{'y' if rebuilt['Activity'] == 1 else 'ies'} rewritten with their GPS data at the end of the row, "
                      "so lists and totals no longer read it")
        db.commit()

    # ── Backfill corrupted distance data (mm vs m) ──────────────────
    settings = db.execute("SELECT distanceBackfillDone FROM Settings WHERE id=1").fetchone()
    if not settings or not settings[0]:
        n_mm = db.execute("""
            UPDATE Activity SET distance = distance / 1000
            WHERE distance > 500000
              AND (lower(sportType) LIKE '%walk%'
                OR lower(sportType) LIKE '%hike%'
                OR lower(sportType) LIKE '%run%')
        """).rowcount
        db.execute("UPDATE Settings SET distanceBackfillDone=1 WHERE id=1")
        if settings and n_mm:
            _tasks.record(db, 'startup:mm_distances', 'Walk, run and hike distances stored in mm', f'{n_mm} divided by 1,000')
        db.commit()
    from services import mm_distances as _mm_distances
    res = _mm_distances.fix(db)                 # before the duplicate checks below, which compare distances
    if res:
        from services import units as _units
        _tasks.record(db, 'startup:mm_distances_all', 'Distances stored in millimetres',
                      f"{len(res)} activit{'y' if len(res) == 1 else 'ies'} imported from a Strava export without a track had {'its' if len(res) == 1 else 'their'} "
                      "distance stored 1,000 times too long, and now have the real one: "
                      + '; '.join(f"{f[1] or f[0]} ({_units.fmt_dist(f[2], places=0)} → {_units.fmt_dist(f[3])})" for f in res[:5])
                      + ('…' if len(res) > 5 else '') + '.')
        db.commit()
    from services.max_stats import fix_sensor_distance as _fix_sensor_distance
    _fix_sensor_distance(db, _auto.faults_found(db))        # before the duplicate checks too; in the notice for what was fixed without asking
    from services import strava_manual as _strava_manual
    res = _strava_manual.fix(db)                # also before the duplicate checks: a manual entry is never a recording, nor a whole with pieces
    if res and (res['marked'] or res['restored']):
        n, back = res['marked'], res['restored']
        _tasks.record(db, 'startup:strava_manual', 'Manual entries from Strava',
                      f"{n} activit{'y' if n == 1 else 'ies'} typed in on Strava (no track, and one duration for moving and elapsed time) "
                      f"now count as manual entries, which the duplicate check never takes for a recording of a ride"
                      + (f"; {len(back)} set aside as a copy of a ride {'is' if len(back) == 1 else 'are'} back as {'its' if len(back) == 1 else 'their'} own: "
                         + '; '.join(b[1] or b[0] for b in back[:5]) + ('…' if len(back) > 5 else '') if back else '') + '.')
        db.commit()
    from services import upstream_extras as _upstream_extras
    res = _upstream_extras.fix(db, db.execute('PRAGMA database_list').fetchone()[2])     # before the duplicate checks, which take photos along
    if res and (res['photos'] or res['faults'] or res['missing'] or res['gone']):
        _tasks.record(db, 'startup:upstream_extras', 'Photos and faults from the original Headwind', _upstream_extras.summary(res))
        db.commit()

    # ── Strava's "Virtual Ride", "E-Bike Ride", "Weight Training", ... saved as Headwind's VirtualRide, EBikeRide, Strength, ...: one sport, not two ──
    from services import sport_fix as _sport_fix
    res = _sport_fix.fix_spellings(db)
    if res:
        from services.sports import label as _sport_label, canonical as _canonical
        n = sum(res.values())
        _tasks.record(db, 'startup:strava_spellings', "Strava's names for sports",
                      f"{n:,} activit{'y' if n == 1 else 'ies'} saved under Strava's name for a sport now {'has' if n == 1 else 'have'} Headwind's, "
                      "so each sport is listed and counted as one: "
                      + '; '.join(f"{c:,} {s} → {_canonical(s)} ({_sport_label(_canonical(s))})" for s, c in res.items()) + '.')
        db.commit()

    # ── Rides and runs in Zwift's made-up worlds saved as outdoor ones: indoor ones now; indoor activities' segment efforts gone ──
    res = _sport_fix.fix_misfiled(db)
    if res['moved']:
        auto_why.append("Rides and runs in Zwift's made-up worlds count as indoor ones: their best times are the indoor ones', their start "
                        "time is on your clock, and they have no weather or segments.")
    if res['efforts']:
        _tasks.record(db, 'startup:zwift_misfiled', 'Segment efforts on indoor activities',
                      f"{res['efforts']} segment effort{'s' if res['efforts'] != 1 else ''} on indoor rides and runs removed: Zwift's roads "
                      "aren't the segments' roads.")
    db.commit()

    # ── Weather on virtual rides: looked up at the Zwift world's spot (Watopia is open sea near the Solomon Islands), never where the rider was ──
    from services.sports import virtual_sql as _virtual_sql
    n_wx = db.execute(f"""UPDATE Activity SET weatherTempC=NULL, weatherWindKph=NULL, weatherGustKph=NULL, weatherWindDir=NULL, weatherHumidity=NULL,
                                  weatherRainMm=NULL, weatherCode=NULL, weatherSummary=NULL, weatherWindRel=NULL, weatherSource=NULL
                          WHERE {_virtual_sql()} AND (weatherSummary IS NOT NULL OR weatherTempC IS NOT NULL)""").rowcount
    if n_wx:
        _tasks.record(db, 'startup:virtual_weather', 'Weather taken off Zwift activities',
                      f"{n_wx} indoor ride{'s' if n_wx != 1 else ''} or run{'s' if n_wx != 1 else ''} had the weather of the Zwift world's spot on the "
                      "globe (Watopia is out at sea near the Solomon Islands), not yours; it's gone, and indoor activities stay out of the weather analytics")
        db.commit()

    # ── Top speeds that are one GPS spike (old Garmin syncs): recomputed from the ride's streams, then re-checked ──
    from services.max_stats import fix_spiky_max_speed
    fix_spiky_max_speed(db)                             # in the notice for what was fixed without asking
    db.commit()
    from services.start_times import fix_utc_starts
    res = fix_utc_starts(db)
    if res.get('ran') and (res['moved'] or db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone()):     # a new, empty install has nothing to report
        one = res['moved'] == 1
        _tasks.record(db, 'startup:utc_starts', 'Start times of imported activities',
                      f"{res['moved']} activit{'y' if one else 'ies'} moved from UTC to the local time where {'it' if one else 'each'} began; "
                      f"{res['duplicates']} turned out to be an activity already here (the weaker copy was set aside)" if res['moved']
                      else 'Nothing needed moving')
        db.commit()
    from services.duplicates import recheck_workouts
    res = recheck_workouts(db)
    if res.get('ran') and res['checked']:
        _tasks.record(db, 'startup:workout_duplicates', 'Duplicates of walks, runs and other workouts',
                      f"{res['checked']} checked; {res['duplicates']} turned out to be an activity already here (the weaker copy was set aside)")
        db.commit()
    from services.start_times import recheck_away_starts
    res = recheck_away_starts(db)
    if res.get('ran') and res['checked']:
        _tasks.record(db, 'startup:away_starts', 'Duplicates of activities recorded in another time zone',
                      f"{res['checked']} checked again on their real start time; "
                      f"{res['duplicates']} turned out to be a ride already here (the weaker copy was set aside)")
        db.commit()
    from services.start_times import fix_local_zones
    res = fix_local_zones(db)
    if res.get('ran') and (res['moved'] or res['fragments'] or res['repointed']):
        n = res['moved']
        _tasks.record(db, 'startup:local_zones', 'Start times where each activity happened',
                      f"{n:,} activit{'y' if n == 1 else 'ies'} moved to the local time where {'it' if n == 1 else 'they'} started (a Garmin activity with no "
                      "time zone of its own had been read as home time, and every import used the home zone); their weather will be looked up again for "
                      f"the right hour. Every activity was then checked for duplicates again: {res['duplicates']} turned out to be an activity already here, and {res['fragments']} "
                      f"{'was a piece' if res['fragments'] == 1 else 'were pieces'} of a ride (a phone app with a speed sensor), so the weaker copy was "
                      f"set aside. {res['bikes']} ride{'s' if res['bikes'] != 1 else ''} put on {'their' if res['bikes'] != 1 else 'its'} Strava bike and "
                      f"{res['kit']} activit{'y' if res['kit'] == 1 else 'ies'} on {'their' if res['kit'] != 1 else 'its'} shoes"
                      + (f"; {res['repointed']} cop{'y' if res['repointed'] == 1 else 'ies'} set aside moved to the activity kept in the end" if res['repointed'] else '')
                      + '.')
        db.commit()
    from services.start_times import fill_zones
    fill_zones(db)                                      # the zone of each activity saved before it was kept, once each
    from services.sanity import flag_early
    early = flag_early(db)                              # a clock that was wrong: dated before services/dates.EARLIEST_ACTIVITY
    if early:
        _tasks.record(db, 'startup:early_starts', 'Activities dated too early',
                      f"{len(early)} activit{'y' if len(early) == 1 else 'ies'} dated before 2000 flagged: the device's clock was wrong. Give "
                      f"{'its' if len(early) == 1 else 'each one its'} real date from {'its' if len(early) == 1 else 'their'} page.")
    db.commit()
    from services.duplicates import recover_names
    res = recover_names(db)
    if res.get('ran') and res['checked']:
        _tasks.record(db, 'startup:dup_names', 'Names of merged activities',
                      f"{res['checked']} copies set aside checked; {res['renamed']} activit{'y' if res['renamed'] == 1 else 'ies'} "
                      "took back the name chosen on the copy" if res['renamed'] else f"{res['checked']} copies set aside checked; no names needed changing")
        db.commit()
    from services.duplicates import repair_live_parked
    res = repair_live_parked(db)
    if res['ran'] and (res['decided'] or res['apart'] or res['orphans'] or res['discarded']):
        n = len(res['decided'])
        names = {r[0]: r[1] for r in db.execute(f"SELECT id, name FROM Activity WHERE id IN ({','.join('?' * n)})", [k for k, _, _ in res['decided']])} if n else {}
        msg = ((f"{n} activit{'y was' if n == 1 else 'ies were'} saved twice: once as {'its' if n == 1 else 'their'} own and once set aside as a copy "
                "of another recording (a Strava export imported before 0.7.11), so the session counted twice in every total. Each pair was "
                "decided again as an import would, and the other recording set aside with its photos, commute and gear moved to the one kept: "
                + '; '.join(names.get(k) or k for k, _, _ in res['decided'][:5]) + ('…' if n > 5 else '') + '. ' if n else '')
               + (f"{len(res['apart'])} no longer match the recording they were set aside behind, and both are kept. " if res['apart'] else '')
               + (f"{res['orphans']} had been set aside behind an activity since deleted, and stay as their own. " if res['orphans'] else '')
               + (f"{res['discarded']} recording{'s' if res['discarded'] != 1 else ''} thrown away and imported again since "
                  f"{'are' if res['discarded'] != 1 else 'is'} no longer remembered as thrown away." if res['discarded'] else ''))
        _tasks.record(db, 'startup:live_parked', 'Activities counted twice', msg.strip())
        db.commit()
    from services.duplicates import repair_stranded_parked
    res = repair_stranded_parked(db)
    if res['ran'] and (res['moved'] or res['unmatched']):
        n, left = len(res['moved']), res['unmatched']
        msg = ((f"{n} recording{'s' if n != 1 else ''} set aside as a copy of an activity since deleted (most by deleting what was deleted in "
                f"Garmin) {'were' if n != 1 else 'was'} out of sight; each now sits behind the activity of the same session that's still here, "
                "where you can swap it in. " if n else '')
               + (f"{len(left)} match{'' if len(left) != 1 else 'es'} nothing still here and {'are' if len(left) != 1 else 'is'} left as "
                  f"{'they are' if len(left) != 1 else 'it is'}: " + '; '.join(f"{u[1] or u[0]}" for u in left[:5]) + ('…' if len(left) > 5 else '') + '.'
                  if left else ''))
        _tasks.record(db, 'startup:stranded_parked', 'Copies left behind deleted activities', msg.strip())
        db.commit()
    from services.duplicates import recheck_matching
    res = recheck_matching(db)
    if res['ran'] and (res['back'] or res['merged'] or res['empty']):
        nb, nm, ne = len(res['back']), len(res['merged']), res['empty']
        msg = ((f"{nb} recording{'s' if nb != 1 else ''} set aside as a copy of an activity {'they were' if nb != 1 else 'it was'} not the same as "
                f"(a Zwift race behind its warm-up, say) {'are' if nb != 1 else 'is'} back as {'their' if nb != 1 else 'its'} own: "
                + '; '.join(name or i for i, name in res['back'][:5]) + ('…' if nb > 5 else '') + '. ' if nb else '')
               + (f"{nm} more duplicate{'s' if nm != 1 else ''} found and the weaker copy set aside: recordings with nothing in them beside a real one, "
                  "two that started the same second, a start out by a time zone, or a long piece of a longer recording. " if nm else '')
               + (f"{ne} recording{'s' if ne != 1 else ''} with nothing in {'them' if ne != 1 else 'it'} and nothing beside {'them' if ne != 1 else 'it'} "
                  f"{'are' if ne != 1 else 'is'} listed under Activities that look wrong on the dashboard, to delete." if ne else ''))
        _tasks.record(db, 'startup:dup_matching', 'Duplicates checked again', msg.strip())
        db.commit()
    from services.duplicates import repair_app_routes
    res = repair_app_routes(db)
    if res['ran'] and res['swapped']:
        n = len(res['swapped'])
        names = {r[0]: r[1] for r in db.execute(f"SELECT id, name FROM Activity WHERE id IN ({','.join('?' * n)})", [k for k, _ in res['swapped']])}
        _tasks.record(db, 'startup:app_routes', 'Zwift rides kept with their route',
                      f"{n} Zwift ride{'s' if n != 1 else ''} (or other app's) merged before 0.7.11 kept the watch's copy, with no map, in place of "
                      f"the app's recording with its route. The app's {'are' if n != 1 else 'is'} kept now, and the watch's set aside, where you can "
                      "swap it back: " + '; '.join(names.get(k) or k for k, _ in res['swapped'][:5]) + ('…' if n > 5 else '') + '.')
        db.commit()
    from services.segments import regroup as _regroup_segments
    res = _regroup_segments(db)
    if res.get('ran') and db.execute('SELECT 1 FROM Segment LIMIT 1').fetchone():
        _tasks.record(db, 'startup:segment_families', 'Segments split into ride and on foot',
                      f"{res['removed']} effort{'s' if res['removed'] != 1 else ''} by walks, hikes and indoor rides left the ride segments; "
                      f"{res['foot']} new effort{'s' if res['foot'] != 1 else ''} on foot segments from {res['scanned']} walks, runs and hikes; "
                      f"{res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} changed")
        db.commit()
    from services.segments import merge_bikes as _merge_bikes
    res = _merge_bikes(db)
    if res.get('ran') and db.execute('SELECT 1 FROM Segment LIMIT 1').fetchone():
        _tasks.record(db, 'startup:segment_bikes', 'Bike and e-bike rides share segments',
                      f"{res['merged']} e-bike segment{'s' if res['merged'] != 1 else ''} became ride segment{'s' if res['merged'] != 1 else ''}; "
                      f"{res['found']} new effort{'s' if res['found'] != 1 else ''} from {res['scanned']} ride{'s' if res['scanned'] != 1 else ''}; "
                      f"{res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} changed (pedal and e-bike PRs are kept apart)")
        db.commit()
    from services import moving_time as _moving_time
    _moving_time.repair(db)                             # in the notice for what was fixed without asking
    from services.segments import repair_matching as _repair_matching
    res = _repair_matching(db)
    if res.get('ran') and db.execute('SELECT 1 FROM Segment LIMIT 1').fetchone():
        _tasks.record(db, 'startup:segment_matching', 'Segment times checked again',
                      f"Every segment was matched again with the impossible-time fixes: {res['before']:,} efforts before, {res['after']:,} now; "
                      f"{res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} changed. "
                      f"{res['loops']} loop segment{'s' if res['loops'] != 1 else ''} cut again from the ride{'s' if res['loops'] != 1 else ''} "
                      f"{'they were' if res['loops'] != 1 else 'it was'} made on. {res['realigned']} track{'s' if res['realigned'] != 1 else ''} "
                      "whose GPS and times were out of step put right"
                      + (f"; {res['misaligned']} more can't be put right here, and their segment times are left out until they're imported "
                         "again from their files (the same Strava export or file: they're repaired as they come in)" if res['misaligned'] else '') + '.')
        db.commit()
    from services.segments import rematch_climbs as _rematch_climbs
    res = _rematch_climbs(db)
    if res.get('found'):
        _tasks.record(db, 'startup:segment_climbs', 'Slow climbs matched',
                      f"{res['found']:,} new effort{'s' if res['found'] != 1 else ''} on {res['segments']} steep segment{'s' if res['segments'] != 1 else ''}: "
                      "a climb ridden or pushed up slowly now counts as long as it keeps climbing, where before a bike slower than a brisk walk "
                      "was turned away.")
        db.commit()
    from services.segments import rematch_routes as _rematch_routes
    res = _rematch_routes(db)
    if res.get('found') or res.get('removed') or res.get('shorter') or res.get('laps'):
        s_ = lambda n, one, many: f"{n:,} {one if n == 1 else many}"
        _tasks.record(db, 'startup:segment_routes', 'Segments follow their own line',
                      f"Every segment was matched again: {s_(res['removed'], 'effort', 'efforts')} that took another way between the same start and "
                      f"finish (a road round instead of the path, the other of two lines down a hill) {'was' if res['removed'] == 1 else 'were'} removed, "
                      f"{s_(res['found'], 'new effort', 'new efforts')} found, {s_(res['shorter'], 'time', 'times')} shorter, "
                      f"{s_(res['prs_moved'], 'segment PR', 'segment PRs')} changed. An effort now has to follow the segment's own line, not only "
                      "pass near its start, finish and a few points along it."
                      + (" A stop part way along a segment no longer turns the effort away, and counts in its time; a wait at the top before "
                         "setting off, or at the bottom after finishing, doesn't." if res['stops'] else '')
                      + (f" Every lap counts now, not only an activity's fastest: {s_(res['laps'], 'more lap', 'more laps')} found."
                         if res['laps'] else ''))
        db.commit()
    from services.segments import rematch_laps as _rematch_laps
    res = _rematch_laps(db)
    if res.get('laps') or res.get('found'):
        _tasks.record(db, 'startup:segment_laps', 'Every lap of a segment',
                      f"Every segment was matched again: {res['laps']:,} more lap{'s' if res['laps'] != 1 else ''} found, "
                      f"{res['found']:,} new effort{'s' if res['found'] != 1 else ''}, {res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} "
                      "changed. An activity that rides a segment more than once (laps of a trail centre's loop, a climb ridden twice) now has an "
                      "effort for each time round, as on Strava, where only the fastest was kept.")
        db.commit()
    from services.segments import rematch_stops as _rematch_stops
    res = _rematch_stops(db)
    if res.get('found') or res.get('shorter'):
        _tasks.record(db, 'startup:segment_stops', 'Segments with a stop on them',
                      f"Every segment was matched again: {res['found']:,} new effort{'s' if res['found'] != 1 else ''}, "
                      f"{res['shorter']:,} shorter time{'s' if res['shorter'] != 1 else ''}, {res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} changed. "
                      "A stop part way along a segment (waiting for a mate half way down a trail) no longer turns the effort away, even on the ride "
                      "the segment was made on; the stop still counts in its time. A wait at the top before setting off, or at the bottom after "
                      "finishing, no longer counts in it.")
        db.commit()
    from services.trail import rework as _trail_rework
    _trail_rework(db)                                   # trail challenges worked out by an older matcher: again, in the worker
    db.commit()
    res = _moving_time.repair_paused(db)
    if res.get('fixed'):
        from services.checks.moving_time import logged as _logged
        n, saved_h = len(res['fixed']), sum(f[2] - f[3] for f in res['fixed']) / 3600
        small = sum(not _logged(f[2], f[3]) for f in res['fixed'])
        auto_why.append(f"{n} activit{'y' if n == 1 else 'ies'} recorded with auto-pause off counted every stop as moving, and now take the "
                        f"moving time from the track, as Strava does ({saved_h:,.0f} hours in all, so average speeds go up)"
                        + (f"; {small} of them {'was' if small == 1 else 'were'} close enough to the device's not to be kept in "
                           f"{'its' if small == 1 else 'their'} history" if small else '') + '.')
    res = _moving_time.repair_stravas(db)
    if res.get('fixed'):
        n, saved_h = len(res['fixed']), sum(f[2] - f[3] for f in res['fixed']) / 3600
        auto_why.append(f"{n} activit{'y' if n == 1 else 'ies'} from a Strava export had a moving time that counted every stop, and now "
                        f"{'takes' if n == 1 else 'take'} it from the track ({saved_h:,.1f} hours less in all, so average speeds go up).")
    res = _moving_time.repair_over_elapsed(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        _tasks.record(db, 'startup:moving_time_over', 'Moving times longer than the elapsed time',
                      f"{n:,} activit{'y' if n == 1 else 'ies'} had a moving time longer than the elapsed time, because of the timer of the device. "
                      f"The moving time of {'this activity' if n == 1 else 'these activities'} is now the elapsed time. The average speed did not change.")
        db.commit()
    res = _moving_time.repair_lead_in(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        auto_why.append(f"{n:,} activit{'y' if n == 1 else 'ies'} had an average speed that was too high, because the GPS track starts late. The "
                        "moving time now includes the time before the track.")
    from services.gpx_totals import repair as _gpx_totals
    res = _gpx_totals(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        km = sum(b['distance'] - a['distance'] for _, b, a in res['fixed'] if 'distance' in a) / 1000
        auto_why.append(f"{n:,} GPX recording{'' if n == 1 else 's'} had noise from the GPS altitude in the distance or the climb, and now "
                        f"{'has' if n == 1 else 'have'} the figures without it ({km:,.1f} km less in all).")
    from services.file_figures import repair as _file_figures
    res = _file_figures(db)
    for col, one, many in (('calories', 'activity had only the work at the pedals as its calories, and now has the calories burned',
                            'activities had only the work at the pedals as their calories, and now have the calories burned'),
                           ('distance', 'activity had a distance of 0, and now has the distance of its track',
                            'activities had a distance of 0, and now have the distance of their track'),
                           ('movingTime', 'activity had stops in its moving time, and now has the moving time of the track',
                            'activities had stops in their moving time, and now have the moving time of the track')):
        n = sum(col in new for _, _, new in res.get('fixed', ()))
        if n:
            auto_why.append(f'{n:,} {one if n == 1 else many}.')
    from services.track_climb import repair as _track_climb
    res = _track_climb(db)                              # after the false heights are out, with which it can't tell a climb
    if res.get('fixed'):
        n = len(res['fixed'])
        auto_why.append(f"{n:,} activit{'y' if n == 1 else 'ies'} had a climb of 0, because the device did not write one in the file, and now "
                        f"{'has' if n == 1 else 'have'} the climb of the track, or the climb from Strava.")
    from services.max_stats import fix_sensor_top_speed as _fix_sensor_top_speed
    _fix_sensor_top_speed(db)
    from services.max_stats import fix_average_top_speed as _fix_average_top_speed
    res = _fix_average_top_speed(db)                    # after the moving times above, which the average speed follows
    if res:
        n, none = len(res), sum(not f[2] for f in res)
        auto_why.append(f"{n:,} activit{'y' if n == 1 else 'ies'} from an old import had no top speed, or the average speed as the top speed"
                        f"{f' ({none:,} had none)' if none else ''}, and now {'has' if n == 1 else 'have'} the one the recording shows.")
    from services.duplicates import recheck_tracks as _recheck_tracks
    res = _recheck_tracks(db)                           # after the figures above, which decide the copy to keep
    if res['merged']:
        n = len(res['merged'])
        names = {r[0]: r[1] for r in db.execute(f"SELECT id, name FROM Activity WHERE id IN ({','.join('?' * n)})", [k for k, _ in res['merged']])}
        _tasks.record(db, 'startup:dup_tracks', 'Activities counted twice',
                      f"{n} activit{'y was' if n == 1 else 'ies were'} saved two times, from two recordings of the same session. Headwind now keeps the "
                      f"better recording and puts the other one aside. You can get it back on the page of the activity: "
                      + '; '.join(names.get(k) or k for k, _ in res['merged'][:5]) + ('…' if n > 5 else '.'))
        db.commit()
    from services.max_stats import fill_tops as _fill_tops
    res = _fill_tops(db)
    if res and any(res.values()):
        n, w = res['maxHeartrate'], res['maxWatts']
        _tasks.record(db, 'startup:tops_filled', 'Top heart rate and top power',
                      f"Headwind added the top heart rate to {n:,} activit{'y' if n == 1 else 'ies'}, and the top power to {w:,}. "
                      "They had only the average. The top figures come from the recordings.")
        db.commit()
    _auto.notice(db, auto_since, auto_why)              # the last of the fixes made without asking: one notice for them, linked to check=auto
    db.commit()
    from services import best_times_redo as _best_times_redo
    _best_times_redo.queue(db)                                 # every best time worked out again, once: in the worker, as pages needn't wait for it
    from services import ebike_guess as _ebike_guess
    _ebike_guess.queue(db)                                     # rides whose power says e-bike, among those not looked at yet, likewise
    from services import sport_records as _sport_records
    done = db.execute('SELECT sportEffortsDone FROM Settings WHERE id=1').fetchone()
    n_efforts = _sport_records.ensure(db)              # every start: anything that came in without its best times; the first time, every run and swim
    if done is not None and not done[0]:
        db.execute('UPDATE Settings SET sportEffortsDone=1 WHERE id=1')
        if n_efforts:
            _tasks.record(db, 'startup:sport_efforts', 'Best times for runs and swims',
                          f"Worked out for {n_efforts} run{'s' if n_efforts != 1 else ''} and swim{'s' if n_efforts != 1 else ''}: "
                          "1 km to the marathon on foot, 100 m to 3.8 km in the water. They're on the Data page and your profile.")
        db.commit()
    from services import sanity as _sanity              # after the repairs above: a flag set before one put the ride right is out of date
    future = [r for r in db.execute(f'SELECT id, name, startDateLocal, riderId IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL) AS friend '
                                    f'FROM Activity WHERE {_sanity.FUTURE_SQL} AND flagReason IS NULL AND COALESCE(flagDismissed, 0) = 0').fetchall()
              if _sanity.flag(db, r[0])]
    if future:                                          # saved before the check existed: every start, so one from any path is caught
        mine = [r for r in future if not r['friend']]
        n, nf = len(future), len(future) - len(mine)
        _tasks.record(db, 'startup:future_starts', 'Activities dated in the future',
                      f"{n} activit{'y starts' if n == 1 else 'ies start'} after today, from a device whose clock was wrong, and "
                      f"{'is' if n == 1 else 'are'} left out of the speed and weather analytics. "
                      + (f"Give {'it' if len(mine) == 1 else 'them'} the real date from the dashboard's list of activities that look wrong. " if mine else '')
                      + (f"{'It is' if nf == 1 else f'{nf} are'} a friend's, which only they can put right. " if nf else '')
                      + '; '.join(f"{r['name'] or '(no name)'} ({_sanity._day(str(r['startDateLocal'])[:10])})" for r in future[:5])
                      + ('…' if n > 5 else '.'))
    cleared = [r[1] for r in db.execute('SELECT id, name FROM Activity WHERE flagReason IS NOT NULL AND COALESCE(flagDismissed, 0) = 0').fetchall()
               if _sanity.flag(db, r[0]) is None]
    from services.checks import looks_wrong as _looks_wrong
    flagged = _looks_wrong.fill(db)                     # any activity not checked yet (one swapped in for its copy by a repair above, say), or
    if flagged:                                         # checked at another version of the limits
        n = len(flagged)
        _tasks.record(db, 'startup:sanity_all_sports', 'Activities that look wrong',
                      f"Checked against the limits for what can't be real: {n} activit{'y' if n == 1 else 'ies'} flagged, left out of the speed "
                      "charts until you look at them in To check on the dashboard: " + '; '.join(f"{f[1] or f[0]} ({f[3]})" for f in flagged[:5])
                      + ('…' if n > 5 else '') + '.')
    if cleared:
        _tasks.record(db, 'startup:stale_flags', 'Rides that no longer look wrong',
                      f"{len(cleared)} ride{'s' if len(cleared) != 1 else ''} flagged before a repair put {'them' if len(cleared) != 1 else 'it'} right "
                      f"{'are' if len(cleared) != 1 else 'is'} off the list: " + '; '.join(n or '(no name)' for n in cleared[:5]) + ('…' if len(cleared) > 5 else '') + '.')
    db.commit()
    from services.origin import backfill as _origin_backfill
    _origin_backfill(db)
    db.commit()

    # ── Rides on an e-bike are e-bike rides (once for those already here), then Garmin activities saved with another sport than Garmin's type ──
    from services.gear import ebike_rides as _ebike_rides
    res = _ebike_rides(db)
    if res['changed']:
        from services.sports import label as _sport_label
        ch = res['changed']
        _tasks.record(db, 'startup:ebike_sport', 'Rides on an e-bike',
                      f"{len(ch):,} ride{'s' if len(ch) != 1 else ''} on a bike of kind E-bike {'is' if len(ch) == 1 else 'are'} now "
                      f"{'an e-bike ride' if len(ch) == 1 else 'e-bike rides'}, so {'it shows' if len(ch) == 1 else 'they show'} and count{'s' if len(ch) == 1 else ''} "
                      f"as {'one' if len(ch) == 1 else 'such'} in the lists, the sport filter and the totals ({'its' if len(ch) == 1 else 'their'} segment times counted as e-bike ones already). "
                      "Put on a bike that isn't an e-bike, a ride goes back to what it was: "
                      + '; '.join(f"{c[1] or c[0]} on {str(c[3])[:10]} ({_sport_label(c[2])})" for c in ch[:5]) + ('…' if len(ch) > 5 else '') + '.')
        db.commit()
    from services.sport_fix import from_seen as _sport_from_seen
    res = _sport_from_seen(db)                          # Garmin's evidence for the sport check, which it brings up to date first
    from services.checks import merged_gear as _merged_gear
    _merged_gear.fill(db)                               # ... and the gear of activities recorded twice
    db.commit()
    if res:
        n = sum(res.values())
        _tasks.record(db, 'startup:garmin_sports', 'Garmin activities with another sport',
                      f"{n:,} Garmin activit{'y is' if n == 1 else 'ies are'} saved with another sport than the type Garmin lists for "
                      f"{'it' if n == 1 else 'them'} (e-bike or mountain bike rides saved as plain rides, say, before Headwind knew those types). "
                      "Nothing has changed: each is asked in To check, on the dashboard and on its page.")
        db.commit()


def _step_2(db):
    """The streams out of Activity into ActivityStream, compressed (services/streams.py). Rows move _HEAVY_BATCH at a time, each batch one
    commit, so a start stopped halfway carries on from there. Then the column goes and, when the disk has room, the file is compacted."""
    log = logging.getLogger(__name__)
    import zlib
    db.execute('''CREATE TABLE IF NOT EXISTS ActivityStream (
        activityId TEXT PRIMARY KEY,
        format     INTEGER NOT NULL DEFAULT 1,
        data       BLOB NOT NULL
    )''')
    if 'streams' not in {r[1] for r in db.execute('PRAGMA table_info(Activity)')}:
        return
    # What reads the column goes first (made again from the code at every start, services/tracks.py and _views_and_triggers), and with it the
    # trigger that would move every activity's updatedAt on, and so send it to every friend again.
    for kind, name in db.execute("SELECT type, name FROM sqlite_master WHERE (type='trigger' AND name IN ('Activity_touch', 'ActivityTrack_update')) "
                                 "OR (type='trigger' AND name LIKE 'ActivityStream_touch%') OR (type='view' AND name IN ('Ride', 'SegActivity'))").fetchall():
        db.execute(f'DROP {kind.upper()} "{name}"')
    db.commit()
    total = db.execute('SELECT COUNT(*) FROM Activity WHERE streams IS NOT NULL').fetchone()[0]
    moved = 0
    while True:
        rows = db.execute('SELECT rowid, id, streams FROM Activity WHERE streams IS NOT NULL LIMIT ?', [_HEAVY_BATCH]).fetchall()
        if not rows:
            break
        for _, aid, text in rows:
            if text not in ('', 'null', '{}'):
                db.execute('INSERT OR REPLACE INTO ActivityStream (activityId, format, data) VALUES (?, 1, ?)',
                           [aid, zlib.compress(text.encode() if isinstance(text, str) else text, 6)])
        db.execute(f"UPDATE Activity SET streams=NULL WHERE rowid IN ({','.join('?' * len(rows))})", [r[0] for r in rows])
        db.commit()
        moved += len(rows)
        if moved % (_HEAVY_BATCH * 20) < _HEAVY_BATCH:
            log.warning('Streams moved to their own table: %d of %d activities', moved, total)
    try:
        db.execute('ALTER TABLE Activity DROP COLUMN streams')
    except sqlite3.OperationalError as e:               # SQLite before 3.35: renamed, so SELECT * has no `streams` of its own beside streams.sql()
        log.info('Activity.streams emptied and renamed streamsMoved, not dropped: %s', e)
        db.execute('ALTER TABLE Activity RENAME COLUMN streams TO streamsMoved')
    db.commit()
    _compact(db)


def _step_3(db):
    """Settings for favourite sports, the weather's °C or °F, and the flag for the best efforts in km. A database that ran a build from
    between 0.7.42 and the numbered steps has them already."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    for col, defn in [
        ('bestEffortsKmDone',    'INTEGER DEFAULT 0'),       # every ride's best efforts in km as well as miles, once, in the background (services/best_efforts.fill_km)
        ('favouriteSports',      'TEXT'),                    # JSON list of services/favourites keys ('group:ride', 'sport:Run'): sidebar items
        ('tempUnit',             "TEXT DEFAULT 'C'"),        # the weather's temperature, C or F, apart from units: a UK rider rides in miles and °C
    ]:
        if col not in have:
            db.execute(f'ALTER TABLE Settings ADD COLUMN {col} {defn}')
    if 'bestEffortsKmDone' not in have and not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET bestEffortsKmDone=1')


def _step_4(db):
    """Routes that follow a line (services/planned_routes.py): PlannedRoute gets a track, where it came from, its rider, sport, distance and
    climb. A route made before this is the owner's, from the planner, with its distance measured now."""
    have = {r[1] for r in db.execute('PRAGMA table_info(PlannedRoute)').fetchall()}
    for col, defn in [
        ('riderId',       'INTEGER REFERENCES Rider(id)'),
        ('source',        "TEXT DEFAULT 'planner'"),     # planner, gpx, activity, strava
        ('sourceId',      'TEXT'),                       # the activity's id, for source 'activity'
        ('sportType',     'TEXT'),                       # from the file's <type> or the activity; NULL from the planner
        ('track',         'TEXT'),                       # JSON [[lat, lng, ele], ...], or NULL for a route of waypoints
        ('distance',      'REAL'),                       # metres
        ('elevationGain', 'REAL'),                       # metres, from the track's heights
    ]:
        if col not in have:
            db.execute(f'ALTER TABLE PlannedRoute ADD COLUMN {col} {defn}')
    db.execute('UPDATE PlannedRoute SET riderId=(SELECT id FROM Rider WHERE isDefault=1 ORDER BY id LIMIT 1) WHERE riderId IS NULL')
    import json
    from services.planned_routes import distance_m
    for rid, wps in db.execute('SELECT id, waypoints FROM PlannedRoute WHERE distance IS NULL').fetchall():
        try:
            d = round(distance_m(json.loads(wps or '[]')), 1)
        except (ValueError, TypeError, KeyError, IndexError):
            d = 0
        db.execute('UPDATE PlannedRoute SET distance=? WHERE id=?', [d, rid])


def _step_6(db):
    """Garmin's sleep stages: GarminDaily gets the night's deep, REM, light and awake hours (services/garmin._parse_sleep)."""
    have = {r[1] for r in db.execute('PRAGMA table_info(GarminDaily)').fetchall()}
    for col in ('sleepDeep', 'sleepRem', 'sleepLight', 'sleepAwake'):
        if col not in have:
            db.execute(f'ALTER TABLE GarminDaily ADD COLUMN {col} REAL')


def _step_5(db):
    """The streams of copies set aside or in the bin (ActivityDuplicate.rowJson) and of imports waiting under To review (ImportChange.act)
    out of their JSON into a streams column of their own, compressed (services/streams.apart): 460 MB of proposals from one Strava export
    imported again. In SQL, _HEAVY_BATCH rows to a commit, so a start stopped halfway carries on from there. Then the file is compacted."""
    log = logging.getLogger(__name__)
    from services import streams
    streams.register(db)
    moved = 0
    for table, col in (('ActivityDuplicate', 'rowJson'), ('ImportChange', 'act')):
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        if not have:                                    # made with the column by its ensure_schema
            continue
        if 'streams' not in have:
            db.execute(f'ALTER TABLE {table} ADD COLUMN streams BLOB')
        db.commit()
        total, last, done = db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0, 0
        while True:
            ids = [r[0] for r in db.execute(f'SELECT rowid FROM {table} WHERE rowid > ? ORDER BY rowid LIMIT ?', [last, _HEAVY_BATCH])]
            if not ids:
                break
            last = ids[-1]
            # json_extract gives a string's text (how a row's streams are kept) and an object's JSON alike
            moved += db.execute(f"""UPDATE {table} SET streams = COALESCE(streams_pack(json_extract({col}, '$.streams')), streams),
                                                       {col} = json_remove({col}, '$.streams')
                                    WHERE rowid IN ({','.join('?' * len(ids))}) AND json_valid({col})
                                      AND json_type({col}, '$.streams') IS NOT NULL""", ids).rowcount
            db.commit()
            done += len(ids)
            if done % (_HEAVY_BATCH * 20) < _HEAVY_BATCH:
                log.warning('%s: streams compressed, %d of %d rows', table, done, total)
    if moved:
        _compact(db)


def _step_7(db):
    """Friend.newFrom: when the first sync that brought activities not yet dismissed on the Friends page began (routes/friends.py)."""
    if 'newFrom' not in {r[1] for r in db.execute('PRAGMA table_info(Friend)').fetchall()}:
        db.execute('ALTER TABLE Friend ADD COLUMN newFrom TEXT')


def _step_8(db):
    """Activity.clientId: the id a phone, the Watch or Apple Health gave an upload (services/uploads.py), so the same one sent again is found by
    it and the phone can ask which it has sent. An activity uploaded before this gets it the next time it's sent."""
    if 'clientId' not in {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}:
        db.execute('ALTER TABLE Activity ADD COLUMN clientId TEXT')
    db.execute('CREATE INDEX IF NOT EXISTS idx_activity_client ON Activity(riderId, clientId) WHERE clientId IS NOT NULL')


def _step_9(db):
    """What one web process kept in its memory, in the database, so more than one can serve pages: a live ride's last reading per rider
    (services/live.py) and the recent failed sign-ins (routes/login.py)."""
    db.execute('''CREATE TABLE IF NOT EXISTS LiveReading (
        riderId     INTEGER PRIMARY KEY,
        reading     TEXT NOT NULL,              -- JSON: services/live.clean of the phone's last POST
        state       TEXT NOT NULL,              -- riding | idle
        ts          REAL NOT NULL,              -- when it came, epoch seconds
        publishedAt REAL NOT NULL DEFAULT 0     -- when a reading last went to Home Assistant
    )''')
    db.execute('CREATE TABLE IF NOT EXISTS SignInFail (ip TEXT, at REAL NOT NULL)')    # at: epoch seconds; ip NULL once that address signed in
    db.execute('CREATE INDEX IF NOT EXISTS idx_signinfail_ip ON SignInFail(ip, at)')
    db.execute('CREATE INDEX IF NOT EXISTS idx_signinfail_at ON SignInFail(at)')


# Step 10's renames: (table, [(old column, new column)]), for tables that hold every sport but kept names from when rides and workouts were
# apart. The tables a service makes (ImportChange and the rest) are made with the new names since; one not made yet is left to it.
_STEP_10_COLUMNS = (
    ('ActivityMemory', [('rideId', 'activityId'), ('rideDate', 'activityDate'), ('rideName', 'activityName')]),
    ('ActivitySensor', [('rideId', 'activityId'), ('rideKind', 'activityKind')]),
    ('ImportChange',   [('rideId', 'activityId'), ('rideName', 'activityName')]),
    ('ImportProblem',  [('rideId', 'activityId'), ('rideName', 'activityName')]),
    ('GarminChange',   [('rideId', 'activityId'), ('rideName', 'activityName')]),
    ('SportFix',       [('rideId', 'activityId')]),
    ('FeedToken',      [('shareRides', 'shareActivities')]),
)


def _step_10(db):
    """Names that say ride for what holds every sport: RideMemory (the AI coach's notes) and RideSensor (the phone's sensor recordings)
    become ActivityMemory and ActivitySensor, and rideId, rideName, rideDate and rideKind become activity... in them and in ImportChange,
    ImportProblem, GarminChange and SportFix; FeedToken.shareRides becomes shareActivities. A rename keeps every row, and the indexes follow."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for old, new in (('RideMemory', 'ActivityMemory'), ('RideSensor', 'ActivitySensor')):
        if old in tables and new not in tables:
            db.execute(f'ALTER TABLE {old} RENAME TO {new}')
            tables = (tables - {old}) | {new}
    for table, pairs in _STEP_10_COLUMNS:
        if table not in tables:
            continue
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        for old, new in pairs:
            if old in have and new not in have:
                db.execute(f'ALTER TABLE {table} RENAME COLUMN {old} TO {new}')
    db.execute('DROP INDEX IF EXISTS idx_ridesensor_ride')
    if 'ActivitySensor' in tables:
        db.execute('CREATE INDEX IF NOT EXISTS idx_activitysensor_activity ON ActivitySensor(activityId)')


def _step_11(db):
    """The install ping is gone: Settings.installId, telemetryOptOut and telemetryPingedAt (its random id, and whether it was sent or refused)
    are dropped. Left in place on SQLite before 3.35, which can't drop a column; nothing reads them."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    for col in ('installId', 'telemetryOptOut', 'telemetryPingedAt'):
        if col in have:
            try:
                db.execute(f'ALTER TABLE Settings DROP COLUMN {col}')
            except sqlite3.OperationalError as e:
                logging.getLogger(__name__).info('Left Settings.%s in place, not dropped: %s', col, e)


_STEP_12_COLUMNS = (
    ('smtpHost',     'TEXT'),       # the mail server
    ('smtpPort',     'INTEGER'),    # NULL: the usual one for smtpSecurity
    ('smtpSecurity', 'TEXT'),       # starttls | ssl | none
    ('smtpUser',     'TEXT'),
    ('smtpPassword', 'TEXT'),       # sealed (services/vault.py)
    ('smtpFrom',     'TEXT'),       # the address the emails come from
)


def _step_12(db):
    """Settings → Notifications and email: the mail server Headwind sends through (services/mail.py), for the live tracking link emailed to the rider's
    contacts (services/contacts.py, whose tables its ensure_schema makes)."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    for col, defn in _STEP_12_COLUMNS:
        if col not in have:
            db.execute(f'ALTER TABLE Settings ADD COLUMN {col} {defn}')


def _step_13(db):
    """RiderSettings: each rider's own preferences, one row per rider, made when one is first
    saved. A rider with no row, or a NULL column, takes the instance's default from the Settings column of the same name.
    featuresOff: the features switched off (services/features.py), a JSON list of names (NULL in Settings: everything on).
    periodMode and weekStart: whether "this week" and "this month" are the past 7 and 28 days ('rolling') or calendar weeks and months
    ('calendar'), and the day a calendar week starts on, 0 Monday to 6 Sunday (services/periods.py). An install from before this keeps
    calendar weeks from Monday; a new one starts rolling (NULL)."""
    db.execute('''CREATE TABLE IF NOT EXISTS RiderSettings (
        riderId     INTEGER PRIMARY KEY REFERENCES Rider(id) ON DELETE CASCADE,
        featuresOff TEXT,
        periodMode  TEXT,
        weekStart   INTEGER)''')
    cols = (('featuresOff', 'TEXT'), ('periodMode', 'TEXT'), ('weekStart', 'INTEGER'))
    for table in ('RiderSettings', 'Settings'):
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        for col, defn in cols:
            if col not in have:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {defn}')
    if db.execute('SELECT 1 FROM Rider LIMIT 1').fetchone():          # an install from before this: keeps its calendar weeks starting on Monday
        db.execute("UPDATE Settings SET periodMode='calendar', weekStart=0 WHERE id=1")


def _step_14(db):
    """Settings.aiAutoSports: which sports the AI coach analyses as they arrive (services/auto_analyse.py), a JSON list of keys as favourites have
    them ('group:ride', 'sport:Run'); NULL is every sport. Until now it analysed rides only, so an install from before this keeps that: Cycling
    ticked on the AI page. A new one starts with every sport."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'aiAutoSports' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN aiAutoSports TEXT')
    if db.execute('SELECT 1 FROM Rider LIMIT 1').fetchone():
        db.execute('''UPDATE Settings SET aiAutoSports='["group:ride"]' WHERE id=1''')


def _step_15(db):
    """Settings.coachProgressFrom: how far back the AI coach's progress by month goes (services/context.py): '6m' or '12m' before the activity,
    a date ('2026-01-01') for a comeback, or 'off'; NULL is '6m'. It was fixed at 1 January 2026 and called a comeback, so an install from
    before this keeps that until it's changed on the AI page. A new one starts on the last 6 months."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'coachProgressFrom' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN coachProgressFrom TEXT')
    if db.execute('SELECT 1 FROM Rider LIMIT 1').fetchone():
        db.execute("UPDATE Settings SET coachProgressFrom='2026-01-01' WHERE id=1")


def _step_16(db):
    """Settings.upstreamExtrasDone: the flag of the once-only repair that brings over the photos and faults of a database from upstream's
    0.8 onwards and asks for its Strava export again (services/upstream_extras.py). Set done on every database but one of those."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'upstreamExtrasDone' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN upstreamExtrasDone INTEGER DEFAULT 0')
    from services import upstream_extras
    if not upstream_extras.from_rewrite(db):
        db.execute('UPDATE Settings SET upstreamExtrasDone=1')


def _step_17(db):
    """Goals count any set of sports, and the rider has only the goals they chose (services/goals.py). Goal.sports: the keys a goal counts, as
    favourites have them (services/favourites.parse_set), NULL for every sport; each goal's one group becomes a one-item list. Settings.rideGoalWeek
    (rides a week, read by Home Assistant's weekly activity sensor) becomes an ordinary goal of the default rider's, a count of rides each week,
    unless they have that goal already; an install that never set it gets none, not the old default of 2. The column is left for an older
    Headwind. Settings.exerciseSports: the sports whose calories the Nutrition page offers as the typical week's exercise (rideKcalWeek),
    NULL for every sport; it was rides, so an install from before this keeps Cycling."""
    from services import goals
    goals.ensure_schema(db)
    have = {r[1] for r in db.execute('PRAGMA table_info(Goal)').fetchall()}
    if 'sports' not in have:
        db.execute('ALTER TABLE Goal ADD COLUMN sports TEXT')
    for group in ('ride', 'foot', 'swim'):
        db.execute('UPDATE Goal SET sports=? WHERE sport=? AND sports IS NULL', [f'["group:{group}"]', group])
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'exerciseSports' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN exerciseSports TEXT')
    if not db.execute('SELECT 1 FROM Rider LIMIT 1').fetchone():
        return
    db.execute('''UPDATE Settings SET exerciseSports='["group:ride"]' WHERE id=1''')
    s = db.execute('SELECT rideGoalWeek FROM Settings WHERE id=1').fetchone() if 'rideGoalWeek' in have else None
    rider = db.execute('SELECT id FROM Rider ORDER BY isDefault DESC, id LIMIT 1').fetchone()
    if s and s[0] and s[0] > 0 and not db.execute(
            '''SELECT 1 FROM Goal WHERE riderId=? AND metric='count' AND period='week' AND sports='["group:ride"]' ''', [rider[0]]).fetchone():
        db.execute('''INSERT INTO Goal (riderId, metric, period, sport, sports, target) VALUES (?, 'count', 'week', 'ride', '["group:ride"]', ?)''',
                   [rider[0], int(s[0])])


def _step_18(db):
    """Challenges have their own feature switch, 'challenges' (services/features.py), and their own page; the Goals switch covered both until
    now. A rider, or the instance default (Settings), with Goals off gets Challenges off too, so a page they had hidden doesn't appear. An older
    Headwind reading the list leaves out the name it doesn't know."""
    import json
    for table, key in (('RiderSettings', 'riderId'), ('Settings', 'id')):
        if 'featuresOff' not in {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}:
            continue
        for row_id, text in db.execute(f'SELECT {key}, featuresOff FROM {table} WHERE featuresOff IS NOT NULL').fetchall():
            try:
                names = json.loads(text)
            except (TypeError, ValueError):
                continue
            if isinstance(names, list) and 'goals' in names and 'challenges' not in names:
                db.execute(f'UPDATE {table} SET featuresOff=? WHERE {key}=?', [json.dumps(sorted(names + ['challenges'])), row_id])


def _step_19(db):
    """Segment races (services/segment_race.py): Challenge.segClass, a race's class ('bike', 'ebike' or 'foot'); its segments as they were sent
    (ChallengeSegment) and the boards as each rider last saw them (ChallengeSeen); and Segment.challengeOnly, a segment here only because a
    race has it, which the Segments page leaves out and the feed never sends. An older Headwind sees a race as a challenge it can't measure
    and leaves it out, and a challengeOnly segment as a friend's."""
    from services import challenges
    challenges.ensure_schema(db)
    if 'segClass' not in {r[1] for r in db.execute('PRAGMA table_info(Challenge)').fetchall()}:
        db.execute('ALTER TABLE Challenge ADD COLUMN segClass TEXT')
    if 'challengeOnly' not in {r[1] for r in db.execute('PRAGMA table_info(Segment)').fetchall()}:
        db.execute('ALTER TABLE Segment ADD COLUMN challengeOnly INTEGER DEFAULT 0')


def _step_20(db):
    """Linking with someone in a challenge (services/connect.py): FeedToken.pending, a token made for a link request that reads nothing until
    it's accepted; ChallengeMember.inviteKey (what their line says about the token they read the starter with), .tokenId and .ref (on the
    starter's instance: that token, and how the others in it name them asking to link); the people in a friend's challenge as its starter lists
    them (ChallengePerson); and the requests (ConnectRequest). An older Headwind ignores the columns and tables, but would let a pending token
    read like any other (it isn't revoked): a backup restored onto one loses that hold."""
    from services import challenges, connect, feed_tokens
    feed_tokens.ensure_schema(db)
    challenges.ensure_schema(db)
    connect.ensure_schema(db)
    if 'pending' not in {r[1] for r in db.execute('PRAGMA table_info(FeedToken)').fetchall()}:
        db.execute('ALTER TABLE FeedToken ADD COLUMN pending INTEGER NOT NULL DEFAULT 0')
    have = {r[1] for r in db.execute('PRAGMA table_info(ChallengeMember)').fetchall()}
    for col, kind in (('inviteKey', 'TEXT'), ('tokenId', 'INTEGER'), ('ref', 'TEXT')):
        if col not in have:
            db.execute(f'ALTER TABLE ChallengeMember ADD COLUMN {col} {kind}')
    db.execute('UPDATE ChallengeMember SET ref = lower(hex(randomblob(8))) WHERE ref IS NULL')     # how the others in it will name them


def _step_21(db):
    """One row for one segment, however many have it (services/segment_sources.py): SegmentSource, a friend's segment line by its id there,
    made for every friend's segment here; then each friend's segment that is the same as another (services/segments.same_segment) merged into
    it, ours first, else the oldest, with its sources, race links and efforts. Segment.friendId stays filled, the friend whose copy the row
    follows (NULL for ours, as before), so an older Headwind still sends ours, and still says "from Sam" and drops it with Sam; it only adds a
    second friend's copy again."""
    from services import segment_sources
    n = segment_sources.merge_all(db)
    if n:
        logging.getLogger(__name__).warning('Segments: %d copies of the same segment made one with the other', n)


def _step_22(db):
    """Private segments (services/segment_sources.py): Segment.private, one of ours that never goes to friends (the feed leaves it out, and a
    race can't be started on it), and Settings.newSegmentsPrivate, whether the segments we make, import or keep from a friend start private.
    An older Headwind ignores both, and so sends a private segment again."""
    if 'private' not in {r[1] for r in db.execute('PRAGMA table_info(Segment)').fetchall()}:
        db.execute('ALTER TABLE Segment ADD COLUMN private INTEGER NOT NULL DEFAULT 0')
    if 'newSegmentsPrivate' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN newSegmentsPrivate INTEGER NOT NULL DEFAULT 0')


def _step_23(db):
    """Settings.placeSearch, where a typed place name is looked up (services/place_search.py): NULL for OpenStreetMap's Nominatim, 'off' for
    nowhere, else the address of a self-hosted Nominatim. An older Headwind ignores it."""
    if 'placeSearch' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN placeSearch TEXT')


def _step_24(db):
    """Trail challenges (services/trail.py): Challenge rebuilt with startDate and endDate nullable (a trail may have no start, counting
    activities from any date, and no end, open until it's done) and with sports (a trail's, as Goal.sports keeps them); the trail as it was
    sent (ChallengeTrail), the pieces each activity covers (TrailCoverage), the activities left out (TrailExclude) and those to work out again
    (TrailPending, filled by triggers). An older Headwind can't take a challenge with no dates (its Challenges page fails on one), hence
    the copy kept first."""
    from services import challenges
    cols = {r[1]: r for r in db.execute('PRAGMA table_info(Challenge)').fetchall()}
    if cols and (cols['startDate'][3] or cols['endDate'][3] or 'sports' not in cols):
        keep = ', '.join(c for c in cols if c != 'sports')
        db.execute('DROP TABLE IF EXISTS Challenge_new')
        db.execute(challenges.CHALLENGE_SQL.format(name='Challenge_new', exists=''))
        db.execute(f'INSERT INTO Challenge_new ({keep}) SELECT {keep} FROM Challenge')
        db.execute('DROP TABLE Challenge')                  # foreign keys aren't enforced: the tables that refer to it keep their rows
        db.execute('ALTER TABLE Challenge_new RENAME TO Challenge')
    challenges.ensure_schema(db)


def _step_25(db):
    """Settings.ntfyToken, the access token for an ntfy server whose topics need one (services/notify.py, Settings → Notifications), sealed
    by services/vault.py. An older Headwind ignores it."""
    if 'ntfyToken' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN ntfyToken TEXT')


def _step_26(db):
    """Sports in tiers (services/sports.TREE): each family, then its sports, with as much detail as the sources give. Strava's spellings take the
    tree's names (sport_fix.fix_spellings: "Alpine Ski" AlpineSki, "Stand Up Paddling" StandUpPaddle, "Kayaking" Kayak, and a gear default
    kept under the old name moves with them). A Garmin activity saved under the coarser name an older Headwind gave its type (sports.OLD_NAMES:
    resort_skiing saved as Ski, stand_up_paddleboarding as Paddle, trail_running as Run, e_enduro_mtb as EBikeRide) takes the detailed one,
    unless the athlete said to keep its sport (SportFix 'kept'). An e-bike ride that was a mountain bike ride before its e-bike made it one is an
    EMountainBikeRide. A stored set of sports that says 'group:foot' (runs and walks, before there were families) says 'group:run' and
    'group:walk' instead (Goal.sports, Challenge.sports, Settings.favouriteSports, aiAutoSports and exerciseSports); one that names a sport by
    Strava's spelling takes the tree's, and one that names a coarse sport counts its detailed ones too ('sport:Run' also 'sport:TrailRun'), as
    does a gear default, so nothing that counted before stops counting. An older Headwind reads the new names as sports of their own, and a
    set of keys of families it doesn't know as no sports."""
    import json
    from services import sport_fix, sports
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'Activity' not in tables:
        return
    log = logging.getLogger(__name__)
    sport_fix.fix_spellings(db)
    moved = {}
    if 'GarminSeen' in tables:
        kept = {r[0] for r in db.execute("SELECT activityId FROM SportFix WHERE status='kept'")} if 'SportFix' in tables else set()
        friends = "a.riderId NOT IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)" if 'Friend' in tables else '1=1'
        rows = db.execute(rf"""SELECT a.id, a.sportType, s.summary FROM Activity a JOIN GarminSeen s ON a.id = 'garmin_' || s.garminId WHERE {friends}
                               UNION ALL
                               SELECT a.id, a.sportType, s.summary FROM Activity a JOIN GarminSeen s ON a.originId = 'garmin_' || s.garminId
                               WHERE a.id NOT LIKE 'garmin\_%' ESCAPE '\' AND {friends}""").fetchall()
        for r in rows:
            try:
                key = (json.loads(r[2]) or {}).get('typeKey')
            except (TypeError, ValueError, AttributeError):
                continue
            new = sports.from_type(key) if key else None
            if new and r[0] not in kept and r[1] in sports.OLD_NAMES.get(new, ()):
                db.execute('UPDATE Activity SET sportType=?, type=? WHERE id=?', [new, new, r[0]])
                moved[(r[1], new)] = moved.get((r[1], new), 0) + 1
    if 'sportBeforeBike' in {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}:
        n = db.execute("""UPDATE Activity SET sportType='EMountainBikeRide', type='EMountainBikeRide'
                          WHERE sportType='EBikeRide' AND sportBeforeBike IN ('MountainBikeRide', 'Mountain Bike Ride')""").rowcount
        if n:
            moved[('EBikeRide', 'EMountainBikeRide')] = moved.get(('EBikeRide', 'EMountainBikeRide'), 0) + n
    if moved:
        log.warning('Sports: %s', ', '.join(f'{n} {old} made {new}' for (old, new), n in sorted(moved.items())))

    # What a coarse name now stands for as well (sports.OLD_NAMES the other way): a set that counted Run counts trail runs too, as it did when
    # they were saved as runs. Only within a family: Garmin's paddle tennis was a Paddle once, but a set of paddles doesn't take in padel.
    wider = {}
    for new_name, olds in sports.OLD_NAMES.items():
        for o in olds:
            if sports.family(o) == sports.family(new_name):
                wider.setdefault(o, []).append(new_name)

    def rewrite(raw, widen):
        try:
            keys = json.loads(raw)
        except (TypeError, ValueError):
            return raw
        if not isinstance(keys, list):
            return raw
        out = []
        for k in keys:
            if k == 'group:foot':
                out += ['group:run', 'group:walk']
            elif isinstance(k, str) and k.startswith('sport:'):
                name = sports.canonical(k[6:])
                out += [f'sport:{name}'] + ([f'sport:{w}' for w in wider.get(name, ())] if widen else [])
            else:
                out.append(k)
        out = list(dict.fromkeys(out))
        return raw if out == keys else json.dumps(out)
    # favouriteSports: each key is an item in the sidebar, so "Run" stays one item, not two; the rest are sets of sports that count.
    places = [('Goal', 'sports', True), ('Challenge', 'sports', True), ('Settings', 'favouriteSports', False),
              ('Settings', 'aiAutoSports', True), ('Settings', 'exerciseSports', True)]
    for table, col, widen in places:
        if table not in tables or col not in {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}:
            continue
        for row in db.execute(f"SELECT rowid, {col} FROM {table} WHERE {col} LIKE '%group:foot%' OR {col} LIKE '%sport:%'").fetchall():
            new = rewrite(row[1], widen)
            if new != row[1]:
                db.execute(f'UPDATE {table} SET {col}=? WHERE rowid=?', [new, row[0]])
    # A gear default for a coarse name serves its detailed ones too (a Paddle's board for a stand-up paddle, a Ski's skis for an alpine ski),
    # as it did when they were saved under it; one the detailed sport already has stays.
    from services.kit import sport_key
    for table in ('KitDefault', 'BikeDefault'):
        if table not in tables:
            continue
        for old, news in wider.items():
            for n in news:
                db.execute(f'INSERT OR IGNORE INTO {table} (riderId, sport, {"kitId" if table == "KitDefault" else "bikeId"}) '
                           f'SELECT riderId, ?, {"kitId" if table == "KitDefault" else "bikeId"} FROM {table} WHERE sport=?',
                           [sport_key(n), sport_key(old)])


def _step_27(db):
    """Settings.releaseChannel, the releases Check for update tells you about (routes/settings.release_channel, services/versions.py):
    'stable', 'beta', or NULL for the running version's own. An older Headwind ignores it."""
    if 'releaseChannel' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN releaseChannel TEXT')


def _step_28(db):
    """FeedToken.paused: a feed code shares the owner and nobody else, so one that didn't share the owner is paused rather than widened. Until
    now a code shared the athletes ticked for it (FeedTokenRider); one shared only a leftover athlete, or nobody. Turned into "shares the
    owner", it would start showing the owner's activities to someone they chose not to show them to, so it reads nothing until the owner
    says otherwise on the Friends page (services/feed_tokens.py). Every code that shared the owner carries on as it was. A database from
    before codes chose athletes has no FeedTokenRider, and its codes shared every athlete: none is paused. FeedTokenRider is left as it is,
    for an older Headwind after a downgrade, which ignores the column."""
    from services import feed_tokens
    feed_tokens.ensure_schema(db)
    if 'paused' not in {r[1] for r in db.execute('PRAGMA table_info(FeedToken)').fetchall()}:
        db.execute('ALTER TABLE FeedToken ADD COLUMN paused INTEGER NOT NULL DEFAULT 0')
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='FeedTokenRider'").fetchone():
        db.execute('''UPDATE FeedToken SET paused=1 WHERE revokedAt IS NULL AND id NOT IN
                      (SELECT tokenId FROM FeedTokenRider WHERE riderId=(SELECT id FROM Rider WHERE isDefault=1 ORDER BY id LIMIT 1))''')
    db.execute('''CREATE TABLE IF NOT EXISTS FeedTokenRider (
                      tokenId INTEGER NOT NULL,
                      riderId INTEGER NOT NULL,
                      PRIMARY KEY (tokenId, riderId)
                  )''')                         # kept, empty on a new install, until a step after 1.0.0 drops it (TODO.md)


def _step_29(db):
    """Settings.mqttPrefix, the start of this Headwind's MQTT topics and Home Assistant entity ids (services/mqtt_prefix.py). Each Headwind gets one
    of its own when MQTT is first saved, so two on one broker no longer overwrite each other's sensors. An install that already has a broker
    keeps what it publishes under now, so its entities, dashboards and automations stay as they are: HEADWIND_MQTT_PREFIX when that's set,
    which is then stored too and so stays after the variable is taken away, else 'bike_tracker'. Without a broker it stays empty until one is
    saved. An older Headwind ignores the column."""
    from services import mqtt_prefix
    if 'mqttPrefix' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN mqttPrefix TEXT')
    db.execute("UPDATE Settings SET mqttPrefix=? WHERE mqttPrefix IS NULL AND TRIM(COALESCE(mqttHost, '')) != ''",
               [mqtt_prefix.env() or mqtt_prefix.LEGACY])


def _step_30(db):
    """ActivityMemory goes, the last table kept in miles, mph and feet. It held a copy of each analysed activity's figures and of its analysis,
    which the activity keeps itself (Activity.aiKudos), and only the AI page's Working Memory card read it; that is built from Activity now
    (routes/ai_page.py). A row of an activity since deleted goes with it, as the analysis it copied went with the activity."""
    db.execute('DROP TABLE IF EXISTS ActivityMemory')


def _step_31(db):
    """Settings.keepOriginals: whether the file each activity came in is kept (services/originals.py, Settings → Backup & Restore). NULL, as
    every install starts, is on; 0 off. An older Headwind ignores it, and the ActivityOriginal table its service makes."""
    if 'keepOriginals' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN keepOriginals INTEGER')


def _step_32(db):
    """Uplift days (services/uplift.py): Activity.uplift (1 an uplift day, 0 the athlete said it isn't, NULL never said), upliftSpans (its lift
    stretches, JSON [[t0, t1], ...] in seconds of its time stream) and upliftRaw (its figures as recorded, JSON, put back when it stops being
    one). An older Headwind ignores them, and shows an uplift day's figures without the lifts."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Activity)').fetchall()}
    for col, kind in (('uplift', 'INTEGER'), ('upliftSpans', 'TEXT'), ('upliftRaw', 'TEXT')):
        if col not in have:
            db.execute(f'ALTER TABLE Activity ADD COLUMN {col} {kind}')


def _step_33(db):
    """Routes sent to Garmin Connect as courses (services/garmin_courses.py): PlannedRoute.garminCourseId, the course a route was last sent as,
    which a second send replaces, and garminSentAt, when. An older Headwind ignores them."""
    have = {r[1] for r in db.execute('PRAGMA table_info(PlannedRoute)').fetchall()}
    for col in ('garminCourseId', 'garminSentAt'):
        if col not in have:
            db.execute(f'ALTER TABLE PlannedRoute ADD COLUMN {col} TEXT')


def _step_34(db):
    """FeedToken.shareOutNow: whether a feed code tells the friend's Headwind that the owner is out now, with the live tracking link they're
    sharing (GET /api/out-now, services/live_share.out_now). Off on every code until the owner ticks it on the Friends page. An older
    Headwind ignores it, and never asks."""
    from services import feed_tokens
    feed_tokens.ensure_schema(db)
    if 'shareOutNow' not in {r[1] for r in db.execute('PRAGMA table_info(FeedToken)').fetchall()}:
        db.execute('ALTER TABLE FeedToken ADD COLUMN shareOutNow INTEGER NOT NULL DEFAULT 0')


def _step_35(db):
    """Saturated fat and salt, in grams, wherever a food's figures are kept: satFat and salt on FoodLog, SavedMealItem and FoodFavourite (for
    the amount logged or saved), satFat100g and salt100g on FoodCache, FoodOverride, CustomFood and SharedFood (per 100 g), and
    Settings.nutritionSatFatGoal and nutritionSaltGoal, the daily limits (NULL: the UK reference intakes, 20 g and 6 g). NULL is not known,
    as for fibre. An older Headwind ignores them, and a food it logs or saves has none."""
    for table, cols in (('FoodLog', ('satFat', 'salt')), ('SavedMealItem', ('satFat', 'salt')), ('FoodFavourite', ('satFat', 'salt')),
                        ('FoodCache', ('satFat100g', 'salt100g')), ('FoodOverride', ('satFat100g', 'salt100g')),
                        ('CustomFood', ('satFat100g', 'salt100g')), ('SharedFood', ('satFat100g', 'salt100g')),
                        ('Settings', ('nutritionSatFatGoal', 'nutritionSaltGoal'))):
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        for col in cols:
            if col not in have:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} REAL')


def _step_36(db):
    """Photos on the activity's map (services/photos.place): ActivityPhoto.lat and lng, where a photo is pinned, takenAt, when it was taken, and
    placedBy, how it got there ('exif', 'time' or 'manual'). A photo brought over from upstream's rewrite takes the place it had there
    (upstream_extras.bring_places), which its RidePhoto row still holds. An older Headwind ignores them, and pins nothing."""
    from services import photos, upstream_extras
    photos.ensure_schema(db)
    have = {r[1] for r in db.execute('PRAGMA table_info(ActivityPhoto)').fetchall()}
    for col, kind in (('lat', 'REAL'), ('lng', 'REAL'), ('takenAt', 'TEXT'), ('placedBy', 'TEXT')):
        if col not in have:
            db.execute(f'ALTER TABLE ActivityPhoto ADD COLUMN {col} {kind}')
    upstream_extras.bring_places(db)


def _step_37(db):
    """Terrain elevation checks (services/elevation.py): an opt-in to look up terrain and a review record for each activity. An applied
    correction keeps the recorded altitude stream and climb for undo; an older Headwind ignores the estimated stream."""
    for table, columns in (
        ('Settings', (('elevationCheckOptIn', 'INTEGER NOT NULL DEFAULT 0'),)),
        ('Activity', (('elevationSource', "TEXT NOT NULL DEFAULT 'recorded'"), ('elevationGainRecorded', 'REAL'))),
    ):
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        for col, kind in columns:
            if col not in have:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {kind}')
    from services import elevation
    elevation.ensure_schema(db)


def _step_38(db):
    """Where the climb checks get the ground's heights (services/elevation.SOURCES): 'open-meteo' (as before) or 'glo30', Copernicus squares
    kept on this server (services/dem_tiles.py). An older Headwind ignores it and asks Open-Meteo."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'terrainSource' not in have:
        db.execute("ALTER TABLE Settings ADD COLUMN terrainSource TEXT NOT NULL DEFAULT 'open-meteo'")


def _step_39(db):
    """Whether the terrain squares stay on this server once their activities are checked (1, as before) or are deleted then (0), so only a
    few are here at a time (services/elevation._backfill_by_square)."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'terrainKeep' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN terrainKeep INTEGER NOT NULL DEFAULT 1')


def _step_40(db):
    """A third answer to Settings.terrainKeep, 2: keep only the squares the athlete's latest terrainKeepRecent activities pass through, so a
    new activity in the same places needs no download while the rest go once checked (services/elevation.recent_squares). An older Headwind
    reads 2 as keeping them all."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'terrainKeepRecent' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN terrainKeepRecent INTEGER NOT NULL DEFAULT 10')


def _step_41(db):
    """Settings.sensorDistanceDone: the flag of the once-only repair that takes out the distance a faulty speed sensor made up
    (services/max_stats.fix_sensor_distance). Set done where there are no activities to repair."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'sensorDistanceDone' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN sensorDistanceDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET sensorDistanceDone=1')


def _step_42(db):
    """Settings.bestEffortsSpreadDone: the flag of the once-only repair that works every best time out again with the device's distance read
    from one change to the next (services/best_efforts.effort_series). Set done where there are no activities to repair."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'bestEffortsSpreadDone' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN bestEffortsSpreadDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET bestEffortsSpreadDone=1')


def _step_43(db):
    """Activities done together (services/together.py): RodeWith, one row each way round for two athletes' activities found together from
    their tracks, with the time together and each one's distance in it, and RodeWithChecked, the activities compared so far. Both are worked
    out from the activities, so the start-up pass fills them; their triggers on Activity are made at every start. An older Headwind ignores
    them."""
    from services import together
    together.ensure_schema(db)


def _step_44(db):
    """Settings.appRouteFixDone: the flag of the once-only repair that keeps Zwift's recording, with its route, where a merge from before 0.7.11
    kept the watch's copy with none (services/duplicates.repair_app_routes). Set done where there are no activities to repair."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'appRouteFixDone' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN appRouteFixDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET appRouteFixDone=1')


def _step_45(db):
    """One way for every kind of check (services/checks, docs/CHECKS-PLAN.md): ActivityCheck, what each kind of check found about each
    activity and whether the athlete answered it, and ActivityChange, each activity's history of what was changed and why. The climb checked
    against the map moves onto them from ActivityElevationCheck, its answers with it (services/checks/climb.migrate), and the old table goes:
    an older Headwind would make it again empty, so the climbs checked would be checked again and their answers asked again."""
    from services import checks
    from services.checks import climb
    checks.ensure_schema(db)
    climb.migrate(db)


def _step_46(db):
    """The uplift day moves onto services/checks (docs/CHECKS-PLAN.md, step 2): UpliftGuess's guesses and the answers on Activity.uplift become
    ActivityCheck rows, a day counted as one with its history from the figures as recorded (services/checks/uplift.migrate), and UpliftGuess
    and its triggers go. Activity.uplift, upliftSpans and upliftRaw stay. An older Headwind would make UpliftGuess again, empty, and fill it."""
    from services import checks
    from services.checks import uplift
    checks.ensure_schema(db)
    uplift.migrate(db)


def _step_47(db):
    """"Looks wrong" moves onto services/checks (docs/CHECKS-PLAN.md, step 3): flagReason and flagDismissed become ActivityCheck rows (open,
    kept, or fine), the answer kept in each one's history, and the file's moving time and start that "Use the elapsed time" and "Set the date"
    kept in rawData (fileMoving, fileStart) become history entries that undo to them (services/checks/looks_wrong.migrate). flagReason and
    flagDismissed stay, as the mirror the analytics read, so an older Headwind still finds what was flagged and kept; it loses only the small
    "the file said" line under a moving time put right."""
    from services import checks
    from services.checks import looks_wrong
    checks.ensure_schema(db)
    looks_wrong.migrate(db)


def _step_48(db):
    """The sport questions move onto services/checks (docs/CHECKS-PLAN.md, step 4): one kind, the sport, whose evidence is the pace of an
    upload that can't be trusted (SportGuess), Garmin's type (SportFix) and the other recording's sport, and one for the gear of an activity
    recorded twice. A guess or a proposal still waiting becomes an open row with its evidence; one the athlete kept, and a copy set aside whose
    sport or gear they said was right (ActivityDuplicate.sportChecked, gearChecked), a kept row with its answer in the history
    (services/checks/sport.migrate, merged_gear.migrate). SportGuess and SportFix go; the two columns stay, read no more. An older Headwind would
    make the tables again, empty, and ask again what was answered."""
    from services import checks
    from services.checks import merged_gear, sport
    checks.ensure_schema(db)
    sport.migrate(db)
    merged_gear.migrate(db)


def _step_49(db):
    """The fixes Headwind makes without asking move onto services/checks (docs/CHECKS-PLAN.md, step 5), each a kind of its own with a row
    and a history entry: the one-off pass finds those already made where what they replaced survives. A distance a speed sensor made up, from
    the device's distance the streams keep, and a top speed taken from the GPS where the sensor went wrong, found from the streams too, with
    no Undo, as nothing kept what it replaced (services/checks/auto.migrate, one read of each track); and rawData.fileClimb, Strava's climb in
    place of an impossible one, told apart from "looks wrong"'s answer by when the activity was saved, which leaves rawData
    (file_climb.migrate). One Tasks page notice links to check=auto. The once-only check of every sport against the "looks wrong" limits
    (Settings.sanityAllSportsDone) is now that kind's version: where it hadn't run, every row is checked again at the next start
    (looks_wrong.fill). No copy first: an older Headwind needs nothing moved here back, and would only lose the small "the file said" line
    under a climb Strava's figure replaced, and make again a fix undone here (its start-up repairs don't read the rows)."""
    from services import checks
    from services.checks import auto, file_climb, looks_wrong
    checks.ensure_schema(db)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='Activity'").fetchone():
        return
    since = auto.last_change_id(db)
    auto.migrate(db)
    file_climb.migrate(db)
    auto.notice(db, since, ['You cannot undo the correction of a top speed from before this version, because Headwind did not keep the old '
                            'value. For moving times and for activities in the virtual worlds of Zwift, the list shows only the corrections from '
                            'now on.'])
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'sanityAllSportsDone' in have and db.execute('SELECT 1 FROM Settings WHERE id=1 AND COALESCE(sanityAllSportsDone, 0) = 0').fetchone():
        db.execute(f"UPDATE ActivityCheck SET version=0 WHERE kind='{looks_wrong.KIND}'")
        db.execute('UPDATE Settings SET sanityAllSportsDone=1 WHERE id=1')


def _step_50(db):
    """ActivityCrop, the whole recording of each activity cropped here, for its undo (services/crop.py)."""
    from services import checks
    checks.ensure_schema(db)


def _step_51(db):
    """Settings.averageTopSpeedDone: the flag of the once-only repair that works out the top speed of activities an old import saved with none,
    or with their average speed as it (services/max_stats.fix_average_top_speed). Set done where there are no activities to repair."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'averageTopSpeedDone' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN averageTopSpeedDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET averageTopSpeedDone=1')


def _step_52(db):
    """FeedToken.friendId: which friend holds a code we gave out, learnt from their feed (services/feed_tokens.tie), so a change here can tell
    their Headwind to sync now, and we know whom to sync when theirs tells us (services/nudge.py). Empty until each friend's next sync. An older
    Headwind ignores it."""
    from services import feed_tokens
    feed_tokens.ensure_schema(db)
    if 'friendId' not in {r[1] for r in db.execute('PRAGMA table_info(FeedToken)').fetchall()}:
        db.execute('ALTER TABLE FeedToken ADD COLUMN friendId INTEGER')


def _step_53(db):
    """ChallengeSuggestion, the changes suggested to friends' challenges from here, and by friends to those started here
    (services/suggestions.py). An older Headwind ignores it."""
    from services import suggestions
    suggestions.ensure_schema(db)


def _step_54(db):
    """Friends inviting friends to a challenge (services/challenge_invites.py): Challenge.friendsInvite, the starter's switch, off for the
    challenges there are; ChallengeInvitation; and ConnectRequest.joining and .invite, for a link request that comes of one. An older Headwind
    ignores them."""
    from services import challenges, connect
    challenges.ensure_schema(db)
    connect.ensure_schema(db)
    for table, cols in (('Challenge', (('friendsInvite', 'INTEGER NOT NULL DEFAULT 0'),)),
                        ('ConnectRequest', (('joining', 'INTEGER NOT NULL DEFAULT 0'), ('invite', 'TEXT')))):
        have = {r[1] for r in db.execute(f'PRAGMA table_info({table})').fetchall()}
        for col, kind in cols:
            if col not in have:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {kind}')


def _step_55(db):
    """SharedLink, the links to a route or an activity's track that anyone can open (services/share_links.py). An older Headwind ignores it, and
    the links don't open there."""
    from services import share_links
    share_links.ensure_schema(db)


def _step_56(db):
    """Photos for friends (services/friend_photos.py): FeedToken.sharePhotos, whether a feed code gets the photos on the activities it can see,
    off for every code there is until it's ticked; and FriendPhoto, the photos friends share with us, listed. An older Headwind ignores both."""
    from services import feed_tokens, friend_photos
    feed_tokens.ensure_schema(db)
    if 'sharePhotos' not in {r[1] for r in db.execute('PRAGMA table_info(FeedToken)').fetchall()}:
        db.execute('ALTER TABLE FeedToken ADD COLUMN sharePhotos INTEGER NOT NULL DEFAULT 0')
    friend_photos.ensure_schema(db)


def _step_57(db):
    """One-time friend codes (services/friend_codes.py): FeedToken.inviteHash, inviteExpiresAt and inviteUsedAt, the code a token is given by.
    The tokens there are have none, and work as before. An older Headwind ignores them, and a code not used yet reads nothing there."""
    from services import feed_tokens
    feed_tokens.ensure_schema(db)
    have = {r[1] for r in db.execute('PRAGMA table_info(FeedToken)').fetchall()}
    for col, kind in (('inviteHash', 'TEXT'), ('inviteExpiresAt', 'REAL'), ('inviteUsedAt', 'REAL')):
        if col not in have:
            db.execute(f'ALTER TABLE FeedToken ADD COLUMN {col} {kind}')


def _step_58(db):
    """Settings.stravaMovingDone: the flag of the once-only repair of moving times from a Strava export that counted every stop
    (services/moving_time.repair_stravas). Set done where there are no activities to repair."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'stravaMovingDone' not in have:
        db.execute('ALTER TABLE Settings ADD COLUMN stravaMovingDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET stravaMovingDone=1')


def _step_59(db):
    """Gear from Garmin Connect (services/garmin_gear.py): GarminGearItem, GarminGearSeen and GarminGearUse, its switch, off (Settings.garminGear),
    and where its reading has got to. An older Headwind ignores them."""
    from services import garmin_gear
    garmin_gear.ensure_schema(db)
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    for col, kind in (('garminGear', 'INTEGER NOT NULL DEFAULT 0'), ('garminGearPast', 'INTEGER NOT NULL DEFAULT 0'),    # past activities too
                      ('garminGearReadAt', 'TEXT'),           # when the read of every item's whole list, not finished yet, began
                      ('garminGearRetryAt', 'TEXT')):         # after a rate limit: not before this
        if col not in have:
            db.execute(f'ALTER TABLE Settings ADD COLUMN {col} {kind}')


def _step_60(db):
    """A dated target on the weight graph (services/weight_target.py) and a set amount off the calorie goal from a date
    (services/goal_model.py): the Settings columns of each, with the values a database from upstream's rewrite has saved. An older Headwind
    ignores them."""
    from services import goal_model, weight_target
    weight_target.ensure_schema(db)
    goal_model.ensure_schema(db)


def _step_61(db):
    """NoticeDismissed, the notices put away with Not now (services/notices.py). An older Headwind ignores it."""
    from services import notices
    notices.ensure_schema(db)


def _step_62(db):
    """News, what has happened (a goal reached, a friend overtaking you, ...), kept for the News page (services/news.py). It starts empty. An
    older Headwind ignores it."""
    from services import news
    news.ensure_schema(db)


def _step_63(db):
    """What gear is due, kept for every page to read (services/gear_due.py): GearDue. The triggers that empty it when gear changes are
    made at every start (_every_start). An older Headwind ignores it."""
    from services import gear_due
    gear_due.ensure_table(db)


def _step_64(db):
    """Training: each activity's training figures and the athlete's thresholds (services/training_load.py), their plans and planned workouts
    (services/training_plan.py), and the vitals of the night in GarminDaily: breathing rate, blood oxygen and skin temperature
    (services/readiness.py). An older Headwind ignores them."""
    from services import training_plan
    training_plan.ensure_schema(db)                     # training_load's need the streams' triggers in place: made at every start (_every_start)
    have = {r[1] for r in db.execute('PRAGMA table_info(GarminDaily)').fetchall()}
    for col in ('sleepRespiration', 'sleepSpo2', 'sleepTempDelta'):
        if col not in have:
            db.execute(f'ALTER TABLE GarminDaily ADD COLUMN {col} REAL')


def _step_65(db):
    """SegmentEffort.pausedSecs, how long an effort stood still part way along (services/segments.paused_secs), worked out for the efforts there
    are from their tracks. NULL where it isn't known. An older Headwind ignores it, and efforts it adds have none."""
    from services import segments
    if 'pausedSecs' not in {r[1] for r in db.execute('PRAGMA table_info(SegmentEffort)').fetchall()}:
        db.execute('ALTER TABLE SegmentEffort ADD COLUMN pausedSecs INTEGER')
    segments.fill_paused(db)



def _step_66(db):
    """PlannedWorkout.activityId (services/training_plan.link): the activity that the phone or the Watch recorded as a planned workout. NULL: it
    is found by its day and sport, as before. An older Headwind ignores it."""
    if 'activityId' not in {r[1] for r in db.execute('PRAGMA table_info(PlannedWorkout)').fetchall()}:
        db.execute('ALTER TABLE PlannedWorkout ADD COLUMN activityId TEXT')


def _step_67(db):
    """Settings.gpxTotalsDone: the flag of the once-only repair of the figures of GPX recordings (services/gpx_totals.repair). Set done where there
    are no activities to repair. An older Headwind ignores it."""
    if 'gpxTotalsDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN gpxTotalsDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET gpxTotalsDone=1')


def _step_68(db):
    """Settings.trackClimbDone: the flag of the once-only repair of activities saved with no climb (services/track_climb.repair). Set done where
    there are no activities to repair. An older Headwind ignores it."""
    if 'trackClimbDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN trackClimbDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET trackClimbDone=1')


def _step_69(db):
    """Settings.movingTimeOverDone: the flag of the once-only repair of moving times longer than the elapsed time
    (services/moving_time.repair_over_elapsed). Set done where there are no activities to repair. An older Headwind ignores it."""
    if 'movingTimeOverDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN movingTimeOverDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET movingTimeOverDone=1')


def _step_70(db):
    """Friends' activities are asked for again, all of them, at the next sync. Until now a copy from before 0.7.6 was taken for current when the
    manifest first listed it, though syncs then never brought an edit to an older ride: a corrected start time, name or distance stayed as it
    was here, with the friend's updatedAt beside it. Nothing kept says which, so srcUpdatedAt goes back to '' (routes/friends._do_ride_sync).
    An older Headwind reads '' the same way."""
    db.execute("""UPDATE Activity SET srcUpdatedAt='' WHERE COALESCE(srcUpdatedAt, 'none') <> ''
                  AND riderId IN (SELECT riderId FROM Friend WHERE riderId IS NOT NULL)""")


def _step_71(db):
    """Settings.topsFilledDone: the flag of the once-only repair of activities with an average heart rate or power and no top one
    (services/max_stats.fill_tops). Set done where there are no activities to repair. An older Headwind ignores it."""
    if 'topsFilledDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN topsFilledDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET topsFilledDone=1')


def _step_72(db):
    """Settings.leadInDone: the flag of the once-only repair of moving times that left out the time before a track that starts late
    (services/moving_time.repair_lead_in). Set done where there are no activities to repair. An older Headwind ignores it."""
    if 'leadInDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN leadInDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET leadInDone=1')


def _step_73(db):
    """Settings.dupTracksDone: the flag of the once-only check for sessions counted twice, by their tracks (services/duplicates.recheck_tracks).
    Set done where there are no activities to check. An older Headwind ignores it."""
    if 'dupTracksDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN dupTracksDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET dupTracksDone=1')


def _step_74(db):
    """Settings.fileFiguresDone: the flag of the once-only repair of calories, distances, average speeds and heights that a file had wrong
    (services/file_figures.repair). Set done where there are no activities to repair. An older Headwind ignores it."""
    if 'fileFiguresDone' not in {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}:
        db.execute('ALTER TABLE Settings ADD COLUMN fileFiguresDone INTEGER DEFAULT 0')
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        db.execute('UPDATE Settings SET fileFiguresDone=1')


def _compact(db):
    """VACUUM, giving the space freed inside the file back to the disk, when the disk has room for it: it writes the compacted database once to
    a temporary file and once through the WAL. Logged either way. Commits."""
    import shutil
    log = logging.getLogger(__name__)
    path = db.execute('PRAGMA database_list').fetchone()[2]
    if not path:
        return
    page = db.execute('PRAGMA page_size').fetchone()[0]
    used = (db.execute('PRAGMA page_count').fetchone()[0] - db.execute('PRAGMA freelist_count').fetchone()[0]) * page
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
    if free < 2 * used + 200 * 2**20:
        log.warning('The database was not compacted: %d MB free on the disk, %d MB needed. The space freed inside it is used again as it '
                    'grows.', free >> 20, (2 * used) >> 20)
        return
    before = os.path.getsize(path)
    db.commit()
    tmp = os.environ.get('SQLITE_TMPDIR')
    os.environ['SQLITE_TMPDIR'] = os.path.dirname(os.path.abspath(path))     # beside the database, not a container's /tmp or memory
    try:
        db.execute('PRAGMA temp_store = FILE')
        db.execute('VACUUM')
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    finally:
        db.execute('PRAGMA temp_store = MEMORY')
        if tmp is None:
            os.environ.pop('SQLITE_TMPDIR', None)
        else:
            os.environ['SQLITE_TMPDIR'] = tmp
    log.warning('Database compacted: %d MB to %d MB', before >> 20, os.path.getsize(path) >> 20)


# ── Numbered steps ───────────────────────────────────────────────
# PRAGMA user_version is the number of the last step a database has had. migrate_db runs the steps after it, in order, then _every_start.
# A new table or column of database.py, a rename, a move between tables, anything that changes what's stored for good: a new function at the
# end of STEPS, never an edit to an earlier one, which a database that has had it never runs again (tests/test_migrations.py checks). A step
# runs in one transaction, so one that fails leaves the database as it was; one that moves a lot of data may commit in batches instead, and
# must then carry on from wherever it stopped when it's run again. keep_copy: an older Headwind can't open the result, so the whole database
# is copied beside itself first, as <database>.pre-<version>, before the first of the steps an upgrade runs: a copy that had had some of them
# would be too new for the Headwind being upgraded from. Docker runs them before Gunicorn starts (`python -m database migrate`, from
# docker_entrypoint.py), so a long one isn't cut short by its worker timeout; create_app runs any still to do (`python app.py`).
STEPS = (
    # (function, keep_copy)
    (_step_1, False),
    (_step_2, True),         # an older Headwind reads Activity.streams
    (_step_3, False),
    (_step_4, False),
    (_step_5, True),         # an older Headwind puts a copy set aside back without its streams
    (_step_6, False),
    (_step_7, False),
    (_step_8, False),
    (_step_9, False),
    (_step_10, True),        # an older Headwind reads RideMemory, RideSensor and the rideId columns
    (_step_11, False),
    (_step_12, False),
    (_step_13, False),
    (_step_14, False),
    (_step_15, False),
    (_step_16, False),
    (_step_17, False),
    (_step_18, False),
    (_step_19, False),
    (_step_20, False),
    (_step_21, False),
    (_step_22, False),
    (_step_23, False),
    (_step_24, True),        # an older Headwind fails on a challenge with no dates
    (_step_25, False),
    (_step_26, False),
    (_step_27, False),
    (_step_28, False),
    (_step_29, False),
    (_step_30, True),        # an older Headwind writes ActivityMemory when it analyses an activity
    (_step_31, False),
    (_step_32, False),
    (_step_33, False),
    (_step_34, False),
    (_step_35, False),
    (_step_36, False),
    (_step_37, False),
    (_step_38, False),
    (_step_39, False),
    (_step_40, False),
    (_step_41, False),
    (_step_42, False),
    (_step_43, False),
    (_step_44, False),
    (_step_45, True),        # an older Headwind has lost the climb checks' answers
    (_step_46, True),        # an older Headwind no longer finds the uplift days waiting for an answer until it has looked again
    (_step_47, False),
    (_step_48, True),        # an older Headwind makes SportGuess and SportFix again, empty, and asks again what was answered
    (_step_49, False),
    (_step_50, False),
    (_step_51, False),
    (_step_52, False),
    (_step_53, False),
    (_step_54, False),
    (_step_55, False),
    (_step_56, False),
    (_step_57, False),
    (_step_58, False),
    (_step_59, False),
    (_step_60, False),
    (_step_61, False),
    (_step_62, False),
    (_step_63, False),
    (_step_64, False),
    (_step_65, False),
    (_step_66, False),
    (_step_67, False),
    (_step_68, False),
    (_step_69, False),
    (_step_70, False),
    (_step_71, False),
    (_step_72, False),
    (_step_73, False),
    (_step_74, False),
)
LATEST = len(STEPS)


class SchemaTooNew(RuntimeError):
    """The database has had steps this version doesn't know: a newer Headwind has opened it."""


def schema_version(db):
    return db.execute('PRAGMA user_version').fetchone()[0]


def _keep_copy(db, n):
    """<database>.pre-<version>, a copy of the whole database before step n, unless there is one already (a second try keeps the first) or the
    disk hasn't room for it, which is logged. Returns its path or None."""
    import shutil
    from version import __version__
    log = logging.getLogger(__name__)
    path = db.execute('PRAGMA database_list').fetchone()[2]
    if not path:                                        # in memory
        return None
    copy = f'{path}.pre-{__version__}'
    if os.path.exists(copy):
        return copy
    need = sum(os.path.getsize(p) for p in (path, path + '-wal') if os.path.exists(p))
    free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
    if free < need + 200 * 2**20:
        log.warning('Step %d: no copy of the database kept first, as there is no room for one (%d MB free, %d MB needed). Going back to an '
                    'older Headwind will need a backup.', n, free >> 20, need >> 20)
        return None
    db.commit()
    part = f'{path}.copying-{__version__}'              # not .pre-*, so an unfinished copy is never taken for one (services/vault.seal_copies)
    out = sqlite3.connect(part)
    try:
        db.backup(out)
    finally:
        out.close()
    os.replace(part, copy)
    log.warning('Step %d: the database as it was is kept in %s', n, copy)
    return copy


def migrate_db():
    """Bring the database up to this version: the steps it hasn't had, then _every_start. Raises SchemaTooNew when a newer Headwind has opened it,
    rather than guess at what that one changed. One process at a time (_one_at_a_time)."""
    db = get_db()
    with _one_at_a_time(db):
        _migrate(db)


def _one_at_a_time(db):
    """An exclusive lock on <database>.lock, held while a process migrates. Every process does at its start, each web worker and the
    background worker, and _every_start's once-only repairs read their flag and then act, which two processes at once would both do. Nothing
    to hold where there's no fcntl (Windows, running from source: one process) or no file (a database in memory)."""
    import contextlib
    try:
        import fcntl
    except ImportError:
        return contextlib.nullcontext()
    path = db.execute('PRAGMA database_list').fetchone()[2]
    if not path:
        return contextlib.nullcontext()

    @contextlib.contextmanager
    def held():
        with open(f'{path}.lock', 'a', encoding='utf-8') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
    return held()


def _first_sentence(step):
    """A step's docstring to its first full stop, for the log: the first line alone stops mid-sentence where the docstring wraps."""
    import re
    text = ' '.join((step.__doc__ or step.__name__).split())
    return re.split(r'(?<!\.)\.(?:\s|$)', text, maxsplit=1)[0] + '.'


def _migrate(db):
    log = logging.getLogger(__name__)
    db.execute('PRAGMA journal_mode = WAL')     # kept in the database file, so once here (and on a restored backup) rather than per connection
    have = schema_version(db)
    if have > LATEST:
        from version import __version__
        raise SchemaTooNew(f'This database has been opened by a newer Headwind (it has had step {have} of its changes; Headwind {__version__} '
                           f'knows {LATEST}). Run the newer version, or restore a backup made before it.')
    new = not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()     # nothing in it to keep a copy of
    if not new and any(keep_copy for _, keep_copy in STEPS[have:LATEST]):
        _keep_copy(db, have + 1)
    for n in range(have + 1, LATEST + 1):
        step, _ = STEPS[n - 1]
        log.info('Database: step %d of %d, %s', n, LATEST, _first_sentence(step))
        db.commit()
        db.execute('BEGIN IMMEDIATE')
        step(db)
        db.execute(f'PRAGMA user_version = {n}')
        db.commit()
    _every_start(db)


def _mmss(secs):
    if not secs:
        return '—'
    h, m, sec = secs // 3600, secs % 3600 // 60, secs % 60
    return f'{h}:{m:02d}:{sec:02d}' if h else f'{m}:{sec:02d}'


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(
            current_app.config['DATABASE'],
            detect_types=sqlite3.PARSE_DECLTYPES,
            timeout=60,
        )
        from services import streams, vault
        streams.register(g.db)                                                 # streams_json(), for services/streams.sql()
        g.db.row_factory = vault.row_factory(current_app.config['DATABASE'])   # sqlite3.Row, with the saved keys and passwords decrypted
        # The database is in WAL mode (set once, in migrate_db). With WAL, NORMAL can't corrupt the database: a power cut can only lose the last
        # commits, and it saves an fsync per commit (slow on an SD card). The sorts behind the badges and leaderboards use temporary tables, kept in memory; 8 MB of page cache per connection.
        g.db.execute('PRAGMA synchronous = NORMAL')
        g.db.execute('PRAGMA temp_store = MEMORY')
        g.db.execute('PRAGMA cache_size = -8000')
    return g.db


def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def query_db(query, args=(), one=False):
    cur = get_db().execute(query, args)
    rv = cur.fetchall()
    return (rv[0] if rv else None) if one else rv


def main(argv):
    """`python -m database migrate`: run the steps and the start-up work against the configured database (DATABASE_URL), and generate the
    first-login password if one is needed, then exit. Docker runs it before Gunicorn starts (docker_entrypoint.py). Exits 1, saying why, when
    the database is newer than this version."""
    import sys
    from flask import Flask
    from config import Config
    from services import logs
    if argv != ['migrate']:
        print('usage: python -m database migrate', file=sys.stderr)
        return 2
    app = Flask(__name__)
    app.config.from_object(Config)
    app.teardown_appcontext(close_db)
    logs.setup(app.config['DATABASE'])
    try:
        with app.app_context():
            migrate_db()
    except SchemaTooNew as e:
        logging.getLogger(__name__).error('%s', e)
        return 1
    # The first-login password, made and logged here, once, rather than by each of Gunicorn's processes as it starts
    from services import credentials
    credentials.admin_login()
    return 0


if __name__ == '__main__':
    import sys
    import database                                     # the module the services import, not a second copy of it as __main__
    sys.exit(database.main(sys.argv[1:]))
