"""Move an athlete to a Headwind of their own: a backup zip that holds that one athlete, as its owner, for a new container to restore through
its setup wizard (Restore, routes/setup.py). Afterwards Delete athlete (services/athlete_data.delete_athlete) removes them here. The live
database and its files are never changed: the work is done on a copy.

  1. The live database is copied with SQLite's backup API (as the backup is).
  2. athlete_data.keep_only takes every row that is someone else's: other local athletes, friends' athletes, rows left by athletes deleted
     before. Then what is this Headwind's own goes (_reset):
       segments    SHARED here, but a Headwind of their own has only the athlete's: those they have a time on, drew on one of their
                   activities, or race in a challenge of theirs. The rest are the other athletes' places, the private ones among them;
                   so are the deleted ones (SegmentDeleted).
       friends     Friend, SharedFood, SegmentSource. The segments friends brought become the new Headwind's own first (segment_sources
                   keep_all), so the athlete's times on them stay; the challenges forget them as removing a friend does.
       links       feed codes (FeedToken and FeedTokenRider), paired phones (DeviceToken), backup scripts' tokens (BackupToken), challenge link requests (ConnectRequest, whose
                   codes are for friends' Headwinds) and friends' invitations to challenges (ChallengeInvitation).
       live        LiveShare, LivePoint and LiveReading: a live link is an address on this Headwind, posted to by phones paired here.
                   SharedLink, a route's or an activity's share link, is one too.
                   ContactSend, whom each live link was emailed to, goes with them. The athlete's Contact list stays: it's theirs.
       Garmin      the garmin* columns in Settings, GarminDaily, GarminSeen and GarminFailure. Its token file is beside this Headwind's
                   data and never goes in a backup zip.
       the rest    every INSTANCE table but KEEP_TABLES: jobs, the Tasks log, the import folder, sign-in failures, the food lookup cache, the
                   Strava account's athlete from before, when the loops last ran. Home Assistant's GoalNews rows, and Rider.haDevice.
  3. Settings keeps the plain preferences (KEPT). Every other column goes back to its default, so the new Headwind asks for it again:
     CLEARED says why, by group. tests/test_athlete_move.py fails on a column in neither, so a new one is decided on.
  4. The athlete becomes the owner (isDefault=1). Their RiderSettings stay, as keep_only left them.
  5. VACUUM INTO writes the copy out again, so nothing deleted is left in its free pages. backup.build zips it with only the files the
     copy's rows name (athlete_data.files), never a secrets key.

Ids don't change: it's a copy with rows deleted, not a merge. A Strava export kept for Import again stays behind, as it does in a backup:
the row says so (strava_export.kept)."""
import logging
import os
import re
import sqlite3
from datetime import datetime

from services import athlete_data, backup, downloads

log = logging.getLogger(__name__)

KIND = 'move'                   # its job in services/downloads.py

# INSTANCE tables the new Headwind keeps; every other one is emptied.
KEEP_TABLES = {
    'Settings': 'reset column by column below',
    'NamedStorm': 'the named storms, the same list on every Headwind',
    'DataVersion': 'one counter that worked-out figures are cached against; a new process has nothing cached',
}

# Settings columns the new Headwind keeps: how things look and read, what the athlete chose to see, and the one-off repairs already done
# on their activities (every *Done column outside the groups below), which must not run again.
KEPT = (
    'id', 'units', 'tempUnit', 'appearance', 'timeZone', 'favouriteSports', 'exerciseSports', 'featuresOff', 'periodMode', 'weekStart',
    'nutritionWeightUnit', 'nutritionWeightEmaAlpha', 'weightMilestoneLines', 'newSegmentsPrivate', 'friendSyncInterval', 'releaseChannel', 'keepOriginals',
    'aiProvider', 'openaiModel', 'claudeModel', 'ollamaModel', 'coachPersonality', 'aiAutoAnalyse', 'aiAutoSports', 'aiDailyLimit',
    'trainingAuto', 'trainingAutoAi',
)
_DONE = re.compile(r'Done$')

# Settings columns that go back to their default, and why. A pattern takes a group of columns; the secrets (services/vault.COLUMNS) go
# whatever these say.
CLEARED = {
    'personal': ("the owner's own figures and goals, not the athlete's: the new Headwind asks for them", (
        'heightCm', 'sex', 'birthYear', 'birthDate', 'birthDateGuessed', 'activityFactor', 'lossLbPerWeek', 'goalWeightKg', 'dietStartDate',
        'calorieAdjustPct', 'goalAuto', 'goalAutoLast', 'rideKcalWeek', 'rideGoalWeek', 'stepGoal', 'stepsSource', r'nutrition\w*Goal\w*',
        'nutritionBmrKcal', 'calGoalTrim', 'calGoalTrimFrom', r'weightTarget\w+', 'holidayStart', 'holidayEnd', 'coachingGoals', 'coachProgressFrom')),
    'address': ("this Headwind's outside address and its id for friends: the new one has its own", ('externalUrl', 'headwindId', 'webhookSubId')),
    'Home Assistant and MQTT': ('two Headwinds would publish the same entities to the same broker', (r'mqtt\w+', r'ha[A-Z]\w*')),
    'Garmin': ("this Headwind's Garmin account, its sign-in and how far its sync has got", (r'garmin\w+',)),
    'terrain lookup': ("the opt-in belongs to this Headwind; ask again before the new one looks up terrain",
                       (r'elevation\w*', 'terrainSource', r'terrainKeep\w*')),
    'keys and servers': ("API keys, the AI, notification, mail and place search servers: this Headwind's accounts", (
        'openaiKey', 'claudeKey', 'thunderforestKey', 'osMapsKey', 'ollamaUrl', 'ntfyUrl', 'ntfyToken', r'smtp\w+', 'placeSearch')),
}


def cleared_group(column):
    """The CLEARED group a Settings column is in, or None."""
    for group, (_, patterns) in CLEARED.items():
        if any(re.fullmatch(p, column) for p in patterns):
            return group
    return None


def _kept(column):
    from services import vault
    if column in vault.COLUMNS['Settings'] or cleared_group(column):
        return False
    return column in KEPT or bool(_DONE.search(column))


# ── Who can move ────────────────────────────────────────────────────────────

def refused(db, rid):
    """Why this athlete can't be moved, as (HTTP status, reason), or None. The owner is this Headwind's; a friend's athlete lives on their
    friend's Headwind already."""
    from services import friend_rides
    row = db.execute('SELECT isDefault FROM Rider WHERE id=?', [rid]).fetchone()
    if not row:
        return 404, 'No such athlete.'
    if row['isDefault']:
        return 400, "The owner can't be moved: this Headwind is theirs."
    if friend_rides.is_friend_rider(db, rid):
        return 400, "A friend's athlete lives on their own Headwind already."
    return None


def page(rid):
    return f'/athletes/{int(rid)}#move'


def notice_page(rid):
    """Where a move started from the notice on the owner's profile comes back to: the profile, at this athlete's line."""
    from services import whose
    return f'/athletes/{whose.owner_rider_id()}#leftover-{int(rid)}'


def start(db, rid, database, avatar_dir, back=None):
    """Queue the zip for this athlete (refused() first: the caller checks). back: the page that shows its progress and offers it, the athlete's
    own by default. Returns False when a move is being made already, for this athlete or another."""
    from flask import url_for
    name = db.execute('SELECT name FROM Rider WHERE id=?', [rid]).fetchone()['name'] or f'Athlete {rid}'
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or f'athlete-{rid}'
    download = f'headwind-{slug}-{datetime.now():%Y-%m-%d}.zip'
    return downloads.start(KIND, f"{name}'s move", {'database': database, 'avatars': avatar_dir, 'rid': int(rid)}, download,
                           back or page(rid), url_for('riders.move_download', name=download), notify=True)


def status(rid):
    """The move's state for this athlete's page and their line in the profile's notice: downloads.status, or {'state': 'none'} when the latest
    move is someone else's. Started from either, it's on both."""
    s = downloads.status(KIND)
    return s if s['state'] == 'none' or s.get('page') in (page(rid), notice_page(rid)) else {'state': 'none'}


# ── The copy ────────────────────────────────────────────────────────────────

def _empty(db, table):
    if table in athlete_data._tables(db):
        db.execute(f'DELETE FROM "{table}"')


def _reset(db, rid):
    """What is this Headwind's own, out of the copy (the module's docstring). Runs with get_db() on the copy. Does not commit."""
    from services import challenges, segment_sources
    for table in ('Job', 'JobEvent'):                  # first: what the friends' clean-up queues (a kept segment's scan) is the new one's
        _empty(db, table)
    # keep_only has left only the athlete's efforts, activities and challenges
    db.execute('''DELETE FROM Segment WHERE id NOT IN (SELECT segmentId FROM SegmentEffort)
                  AND COALESCE(sourceActivityId, '') NOT IN (SELECT id FROM Activity)
                  AND id NOT IN (SELECT segmentId FROM ChallengeSegment WHERE segmentId IS NOT NULL)''')
    for (fid,) in db.execute('SELECT id FROM Friend').fetchall():
        segment_sources.forget_friend(db, fid, keep=True)
        challenges.forget_friend(db, fid)
    for table in ('ConnectRequest', 'ChallengeSuggestion', 'ChallengeInvitation', 'FeedTokenRider', 'LivePoint', 'LiveShare', 'LiveReading', 'ContactSend',
                  'SharedLink', 'SegmentDeleted'):
        _empty(db, table)
    for table in athlete_data.INSTANCE:
        if table not in KEEP_TABLES and table not in ('Job', 'JobEvent'):
            _empty(db, table)
    db.execute("DELETE FROM GoalNews WHERE kind IN ('ha', 'ha_gone')")  # the Home Assistant entities published from here
    cols = db.execute('PRAGMA table_info(Settings)').fetchall()
    reset = [f'"{c[1]}" = {c[4] if c[4] is not None else "NULL"}' for c in cols if not _kept(c[1]) and c[1] != 'placeSearch']
    db.execute(f'UPDATE Settings SET {", ".join(reset)}')
    db.execute("UPDATE Settings SET placeSearch = CASE WHEN placeSearch = 'off' THEN 'off' END")   # an address goes; turned off stays off
    db.execute('UPDATE Rider SET isDefault=1, haDevice=NULL WHERE id=?', [rid])


def copy_for(source, rid, dest):
    """Write the database for a Headwind of the athlete's own to dest (a path that doesn't exist yet): source, the live database, is only
    read. Returns {folder: file names} its rows name (athlete_data.files)."""
    from flask import Flask
    from database import close_db, get_db
    work = dest + '.work'
    for p in (work, work + '-wal', work + '-shm'):
        if os.path.exists(p):
            os.remove(p)
    src = sqlite3.connect(source, timeout=60)
    dst = sqlite3.connect(work)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    app = Flask(__name__)                               # get_db() is the copy's for whatever the services' clean-up reads
    app.config['DATABASE'] = work
    app.teardown_appcontext(close_db)
    try:
        with app.app_context():
            db = get_db()
            gone = athlete_data.keep_only(db, rid)
            _reset(db, rid)
            db.commit()
            left = db.execute('SELECT id FROM Rider').fetchall()
            if [r[0] for r in left] != [int(rid)]:
                raise RuntimeError(f'the copy should hold athlete {rid} alone, and holds {[r[0] for r in left]}')
            db.execute('VACUUM INTO ?', [dest])         # nothing deleted left in free pages
        conn = sqlite3.connect(dest)
        try:
            names = athlete_data.files(conn)
        finally:
            conn.close()
    finally:
        for p in (work, work + '-wal', work + '-shm'):
            if os.path.exists(p):
                os.remove(p)
    log.warning('Athlete %s copied for a Headwind of their own: took %s', rid,
                ', '.join(f'{n} {t}' for t, n in sorted(gone.items())) or 'nobody else\'s rows')
    return names


@downloads.maker(KIND)
def _make(args, work_dir, report):
    report('Copying the database')
    clean = os.path.join(work_dir, 'athlete.db')
    names = copy_for(args['database'], args['rid'], clean)
    report('Copied, everyone else taken out')
    photos = backup.files(args['database'], args['avatars'], only=names)    # from beside the live database: the copy names them
    try:
        return backup.build(clean, work_dir, args['avatars'], report=report, photos=photos)
    finally:
        if os.path.exists(clean):
            os.remove(clean)
