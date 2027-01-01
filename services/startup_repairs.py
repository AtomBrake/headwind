"""The repairs of saved activities after an update, each once (its flag in Settings) or at every start where that's cheap: distances, start times,
duplicates, moving times and the rest. They run in the worker while pages are open (JOB), with a progress bar on every page (services/notices.py,
key 'updating') and on Settings → Status and logs. What pages can't open without, the tables and the numbered steps, is database.migrate_db's.

What makes that safe, on a database that pages write to meanwhile:
- They run in the order of REPAIRS, some depending on one before (false heights go before a missing climb is worked out).
- The job's connection (InTurns) holds the write lock from one commit to the next. What a repair reads, works out and writes is then one piece:
  a save from a page waits for the batch and goes between two, never into the middle of one. Reading never waits. So a repair of many
  activities commits every batch (services/batches.py), and no batch may take longer than a page waits for the lock (60 s, database.get_db).
- Nothing else that changes activities in bulk runs until they're done: imports and changes to many activities wait their turn (jobs.IN_TURN),
  the worker starts only the quick jobs a page waits for, and its loops wait (wait()).
- Stopped partway, the job is queued again at the next start and carries on: a repair that finished has its flag, and one that didn't starts again,
  which comes to the same.

That holds for every version a database can come from, 0.7 and the original Headwind included: the repairs of those days commit every batch too.

To add one: a step in database.STEPS adds its flag, the repair goes in its service, committing every batch and setting the flag last, and a
function here calls it and says what it did, with a line in REPAIRS."""
import logging
import sqlite3
import time
from collections import namedtuple

from services import batches, jobs, tasks

log = logging.getLogger(__name__)

JOB = 'update_repairs'
LABEL = 'Corrections after the update'
SHOWN_AFTER_S = 5       # a start with nothing due says nothing on the pages, unless it takes longer than this

# what: what it's about, in the progress bar's words. run(db, why): does it, records it for Settings → Status and logs, and adds a sentence to why for
# the one notice of what was fixed without asking (_notice). flag: its column in Settings; None for one that runs at every start.
Repair = namedtuple('Repair', 'what run flag', defaults=(None,))


# ---------- the repairs, in order ----------

def _mm_backfill(db, why):
    from services import tasks as _tasks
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


def _mm_distances(db, why):
    from services import tasks as _tasks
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


def _sensor_distance(db, why):
    from services.checks import auto as _auto
    from services.max_stats import fix_sensor_distance as _fix_sensor_distance
    _fix_sensor_distance(db, _auto.faults_found(db))        # before the duplicate checks too; in the notice for what was fixed without asking


def _strava_manual(db, why):
    from services import tasks as _tasks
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


def _upstream_extras(db, why):
    from services import tasks as _tasks
    from services import upstream_extras as _upstream_extras
    res = _upstream_extras.fix(db, db.execute('PRAGMA database_list').fetchone()[2])     # before the duplicate checks, which take photos along
    if res and (res['photos'] or res['faults'] or res['missing'] or res['gone']):
        _tasks.record(db, 'startup:upstream_extras', 'Photos and faults from the original Headwind', _upstream_extras.summary(res))
        db.commit()


def _spellings(db, why):
    from services import tasks as _tasks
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


def _misfiled(db, why):
    from services import tasks as _tasks
    from services import sport_fix as _sport_fix
    # ── Rides and runs in Zwift's made-up worlds saved as outdoor ones: indoor ones now; indoor activities' segment efforts gone ──
    res = _sport_fix.fix_misfiled(db)
    if res['moved']:
        why.append("Rides and runs in Zwift's made-up worlds count as indoor ones: their best times are the indoor ones', their start "
                        "time is on your clock, and they have no weather or segments.")
    if res['efforts']:
        _tasks.record(db, 'startup:zwift_misfiled', 'Segment efforts on indoor activities',
                      f"{res['efforts']} segment effort{'s' if res['efforts'] != 1 else ''} on indoor rides and runs removed: Zwift's roads "
                      "aren't the segments' roads.")
    db.commit()


def _virtual_weather(db, why):
    from services import tasks as _tasks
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


def _spiky_top_speed(db, why):
    # ── Top speeds that are one GPS spike (old Garmin syncs): recomputed from the ride's streams, then re-checked ──
    from services.max_stats import fix_spiky_max_speed
    fix_spiky_max_speed(db)                             # in the notice for what was fixed without asking
    db.commit()


def _utc_starts(db, why):
    from services import tasks as _tasks
    from services.start_times import fix_utc_starts
    res = fix_utc_starts(db)
    if res.get('ran') and (res['moved'] or db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone()):     # a new, empty install has nothing to report
        one = res['moved'] == 1
        _tasks.record(db, 'startup:utc_starts', 'Start times of imported activities',
                      f"{res['moved']} activit{'y' if one else 'ies'} moved from UTC to the local time where {'it' if one else 'each'} began; "
                      f"{res['duplicates']} turned out to be an activity already here (the weaker copy was set aside)" if res['moved']
                      else 'Nothing needed moving')
        db.commit()


def _workout_duplicates(db, why):
    from services import tasks as _tasks
    from services.duplicates import recheck_workouts
    res = recheck_workouts(db)
    if res.get('ran') and res['checked']:
        _tasks.record(db, 'startup:workout_duplicates', 'Duplicates of walks, runs and other workouts',
                      f"{res['checked']} checked; {res['duplicates']} turned out to be an activity already here (the weaker copy was set aside)")
        db.commit()


def _away_starts(db, why):
    from services import tasks as _tasks
    from services.start_times import recheck_away_starts
    res = recheck_away_starts(db)
    if res.get('ran') and res['checked']:
        _tasks.record(db, 'startup:away_starts', 'Duplicates of activities recorded in another time zone',
                      f"{res['checked']} checked again on their real start time; "
                      f"{res['duplicates']} turned out to be a ride already here (the weaker copy was set aside)")
        db.commit()


def _local_zones(db, why):
    from services import tasks as _tasks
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


def _zones_and_early(db, why):
    from services import tasks as _tasks
    from services.start_times import fill_zones
    fill_zones(db)                                      # the zone of each activity saved before it was kept, once each
    from services.sanity import flag_early
    early = flag_early(db)                              # a clock that was wrong: dated before services/dates.EARLIEST_ACTIVITY
    if early:
        _tasks.record(db, 'startup:early_starts', 'Activities dated too early',
                      f"{len(early)} activit{'y' if len(early) == 1 else 'ies'} dated before 2000 flagged: the device's clock was wrong. Give "
                      f"{'its' if len(early) == 1 else 'each one its'} real date from {'its' if len(early) == 1 else 'their'} page.")
    db.commit()


def _dup_names(db, why):
    from services import tasks as _tasks
    from services.duplicates import recover_names
    res = recover_names(db)
    if res.get('ran') and res['checked']:
        _tasks.record(db, 'startup:dup_names', 'Names of merged activities',
                      f"{res['checked']} copies set aside checked; {res['renamed']} activit{'y' if res['renamed'] == 1 else 'ies'} "
                      "took back the name chosen on the copy" if res['renamed'] else f"{res['checked']} copies set aside checked; no names needed changing")
        db.commit()


def _live_parked(db, why):
    from services import tasks as _tasks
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


def _stranded_parked(db, why):
    from services import tasks as _tasks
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


def _dup_matching(db, why):
    from services import tasks as _tasks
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


def _app_routes(db, why):
    from services import tasks as _tasks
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


def _segment_families(db, why):
    from services import tasks as _tasks
    from services.segments import regroup as _regroup_segments
    res = _regroup_segments(db)
    if res.get('ran') and db.execute('SELECT 1 FROM Segment LIMIT 1').fetchone():
        _tasks.record(db, 'startup:segment_families', 'Segments split into ride and on foot',
                      f"{res['removed']} effort{'s' if res['removed'] != 1 else ''} by walks, hikes and indoor rides left the ride segments; "
                      f"{res['foot']} new effort{'s' if res['foot'] != 1 else ''} on foot segments from {res['scanned']} walks, runs and hikes; "
                      f"{res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} changed")
        db.commit()


def _segment_bikes(db, why):
    from services import tasks as _tasks
    from services.segments import merge_bikes as _merge_bikes
    res = _merge_bikes(db)
    if res.get('ran') and db.execute('SELECT 1 FROM Segment LIMIT 1').fetchone():
        _tasks.record(db, 'startup:segment_bikes', 'Bike and e-bike rides share segments',
                      f"{res['merged']} e-bike segment{'s' if res['merged'] != 1 else ''} became ride segment{'s' if res['merged'] != 1 else ''}; "
                      f"{res['found']} new effort{'s' if res['found'] != 1 else ''} from {res['scanned']} ride{'s' if res['scanned'] != 1 else ''}; "
                      f"{res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} changed (pedal and e-bike PRs are kept apart)")
        db.commit()


def _moving_time(db, why):
    from services import moving_time as _moving_time
    _moving_time.repair(db)                             # in the notice for what was fixed without asking


def _segment_matching(db, why):
    from services import tasks as _tasks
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


def _segment_climbs(db, why):
    from services import tasks as _tasks
    from services.segments import rematch_climbs as _rematch_climbs
    res = _rematch_climbs(db)
    if res.get('found'):
        _tasks.record(db, 'startup:segment_climbs', 'Slow climbs matched',
                      f"{res['found']:,} new effort{'s' if res['found'] != 1 else ''} on {res['segments']} steep segment{'s' if res['segments'] != 1 else ''}: "
                      "a climb ridden or pushed up slowly now counts as long as it keeps climbing, where before a bike slower than a brisk walk "
                      "was turned away.")
        db.commit()


def _segment_routes(db, why):
    from services import tasks as _tasks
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


def _segment_laps(db, why):
    from services import tasks as _tasks
    from services.segments import rematch_laps as _rematch_laps
    res = _rematch_laps(db)
    if res.get('laps') or res.get('found'):
        _tasks.record(db, 'startup:segment_laps', 'Every lap of a segment',
                      f"Every segment was matched again: {res['laps']:,} more lap{'s' if res['laps'] != 1 else ''} found, "
                      f"{res['found']:,} new effort{'s' if res['found'] != 1 else ''}, {res['prs_moved']} segment PR{'s' if res['prs_moved'] != 1 else ''} "
                      "changed. An activity that rides a segment more than once (laps of a trail centre's loop, a climb ridden twice) now has an "
                      "effort for each time round, as on Strava, where only the fastest was kept.")
        db.commit()


def _segment_stops(db, why):
    from services import tasks as _tasks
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


def _segment_paused(db, why):
    from services.segments import fill_paused
    fill_paused(db)


def _trails(db, why):
    from services.trail import rework as _trail_rework
    _trail_rework(db)                                   # trail challenges worked out by an older matcher: again, in the worker
    db.commit()


def _moving_time_paused(db, why):
    from services import moving_time as _moving_time
    res = _moving_time.repair_paused(db)
    if res.get('fixed'):
        from services.checks.moving_time import logged as _logged
        n, saved_h = len(res['fixed']), sum(f[2] - f[3] for f in res['fixed']) / 3600
        small = sum(not _logged(f[2], f[3]) for f in res['fixed'])
        why.append(f"{n} activit{'y' if n == 1 else 'ies'} recorded with auto-pause off counted every stop as moving, and now take the "
                        f"moving time from the track, as Strava does ({saved_h:,.0f} hours in all, so average speeds go up)"
                        + (f"; {small} of them {'was' if small == 1 else 'were'} close enough to the device's not to be kept in "
                           f"{'its' if small == 1 else 'their'} history" if small else '') + '.')


def _moving_time_strava(db, why):
    from services import moving_time as _moving_time
    res = _moving_time.repair_stravas(db)
    if res.get('fixed'):
        n, saved_h = len(res['fixed']), sum(f[2] - f[3] for f in res['fixed']) / 3600
        why.append(f"{n} activit{'y' if n == 1 else 'ies'} from a Strava export had a moving time that counted every stop, and now "
                        f"{'takes' if n == 1 else 'take'} it from the track ({saved_h:,.1f} hours less in all, so average speeds go up).")


def _moving_time_over(db, why):
    from services import tasks as _tasks
    from services import moving_time as _moving_time
    res = _moving_time.repair_over_elapsed(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        _tasks.record(db, 'startup:moving_time_over', 'Moving times longer than the elapsed time',
                      f"{n:,} activit{'y' if n == 1 else 'ies'} had a moving time longer than the elapsed time, because of the timer of the device. "
                      f"The moving time of {'this activity' if n == 1 else 'these activities'} is now the elapsed time. The average speed did not change.")
        db.commit()


def _lead_in(db, why):
    from services import moving_time as _moving_time
    res = _moving_time.repair_lead_in(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        why.append(f"{n:,} activit{'y' if n == 1 else 'ies'} had an average speed that was too high, because the GPS track starts late. The "
                        "moving time now includes the time before the track.")


def _uplift_trace(db, why):
    from services import tasks as _tasks
    from services.uplift import repair_trace as _repair_trace
    res = _repair_trace(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        _tasks.record(db, 'startup:uplift_trace', 'Moving times of uplift days',
                      f"{n:,} uplift day{' has' if n == 1 else 's have'} new figures. The moving time now comes from the track without the lifts. If "
                      "the device paused on the lifts, the climb and the calories are also correct now.")
        db.commit()


def _gpx_totals(db, why):
    from services.gpx_totals import repair as _gpx_totals
    res = _gpx_totals(db)
    if res.get('fixed'):
        n = len(res['fixed'])
        km = sum(b['distance'] - a['distance'] for _, b, a in res['fixed'] if 'distance' in a) / 1000
        why.append(f"{n:,} GPX recording{'' if n == 1 else 's'} had noise from the GPS altitude in the distance or the climb, and now "
                        f"{'has' if n == 1 else 'have'} the figures without it ({km:,.1f} km less in all).")


def _file_figures(db, why):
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
            why.append(f'{n:,} {one if n == 1 else many}.')


def _track_climb(db, why):
    from services.track_climb import repair as _track_climb
    res = _track_climb(db)                              # after the false heights are out, with which it can't tell a climb
    if res.get('fixed'):
        n = len(res['fixed'])
        why.append(f"{n:,} activit{'y' if n == 1 else 'ies'} had a climb of 0, because the device did not write one in the file, and now "
                        f"{'has' if n == 1 else 'have'} the climb of the track, or the climb from Strava.")


def _sensor_top_speed(db, why):
    from services.max_stats import fix_sensor_top_speed as _fix_sensor_top_speed
    _fix_sensor_top_speed(db)


def _average_top_speed(db, why):
    from services.max_stats import fix_average_top_speed as _fix_average_top_speed
    res = _fix_average_top_speed(db)                    # after the moving times above, which the average speed follows
    if res:
        n, none = len(res), sum(not f[2] for f in res)
        why.append(f"{n:,} activit{'y' if n == 1 else 'ies'} from an old import had no top speed, or the average speed as the top speed"
                        f"{f' ({none:,} had none)' if none else ''}, and now {'has' if n == 1 else 'have'} the one the recording shows.")


def _dup_tracks(db, why):
    from services import tasks as _tasks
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


def _health_copies(db, why):
    from services import rewritten as _rewritten, tasks as _tasks
    n = len(_rewritten.tidy(db)['removed'])             # after the repairs that set copies aside
    if n:
        _tasks.record(db, 'startup:health_copies', 'Copies from Apple Health',
                      f"Headwind removed {n:,} {'copy' if n == 1 else 'copies'} that came from Apple Health. Each one had no route, or was equal to a "
                      f"recording that Headwind keeps.")
        db.commit()


def _tops_filled(db, why):
    from services import tasks as _tasks
    from services.max_stats import fill_tops as _fill_tops
    res = _fill_tops(db)
    if res and any(res.values()):
        n, w = res['maxHeartrate'], res['maxWatts']
        _tasks.record(db, 'startup:tops_filled', 'Top heart rate and top power',
                      f"Headwind added the top heart rate to {n:,} activit{'y' if n == 1 else 'ies'}, and the top power to {w:,}. "
                      "They had only the average. The top figures come from the recordings.")
        db.commit()


def _notice(db, why):
    """The last of the fixes made without asking: one notice for them all, linked to check=auto (run() writes it, as it knows since when)."""


def _then(db, why):
    """What goes through activities in jobs of their own, after these: every best time again, once, the rides whose power says e-bike, and
    the laps of Zwift's routes, among those not looked at yet."""
    from services import best_times_redo, ebike_guess, zwift_routes
    best_times_redo.queue(db)
    ebike_guess.queue(db)
    zwift_routes.queue(db)


def _sport_efforts(db, why):
    from services import tasks as _tasks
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


def _looks_wrong(db, why):
    from services import tasks as _tasks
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


def _origins(db, why):
    from services.origin import backfill as _origin_backfill
    _origin_backfill(db)
    db.commit()


def _video_thumbs(db, why):
    from flask import current_app
    from services import photos as _photos, tasks as _tasks
    n = _photos.thumbs_for_videos(db, current_app.config['DATABASE'])
    if n:
        _tasks.record(db, 'startup:video_thumbs', 'Thumbnails of videos', f"{n:,} video{'' if n == 1 else 's'} now {'has' if n == 1 else 'have'} a thumbnail")
        db.commit()


def _ebike_sport(db, why):
    from services import tasks as _tasks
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


def _garmin_sports(db, why):
    from services import tasks as _tasks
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


REPAIRS = (
    Repair('Distances in millimetres', _mm_backfill, 'distanceBackfillDone'),
    Repair('Distances in millimetres', _mm_distances, 'mmDistancesDone'),
    Repair('Distances from speed sensors', _sensor_distance, 'sensorDistanceDone'),
    Repair('Manual entries from Strava', _strava_manual, 'stravaManualDone'),
    Repair('Photos from the original Headwind', _upstream_extras, 'upstreamExtrasDone'),
    Repair('Names of sports', _spellings),
    Repair('Indoor activities', _misfiled),
    Repair('Indoor activities', _virtual_weather),
    Repair('Top speeds', _spiky_top_speed),
    Repair('Start times', _utc_starts, 'utcStartFixDone'),
    Repair('Duplicates', _workout_duplicates, 'workoutDupCheckDone'),
    Repair('Start times', _away_starts, 'awayStartRecheckDone'),
    Repair('Start times', _local_zones, 'localZoneFixDone'),
    Repair('Start times', _zones_and_early),
    Repair('Names of merged activities', _dup_names, 'dupNameFixDone'),
    Repair('Duplicates', _live_parked, 'liveParkedFixDone'),
    Repair('Duplicates', _stranded_parked, 'strandedParkedFixDone'),
    Repair('Duplicates', _dup_matching, 'dupMatchFixDone'),
    Repair('Routes of indoor rides', _app_routes, 'appRouteFixDone'),
    Repair('Names of sports', _spellings),              # again: a copy the duplicate repairs brought back has the name it was saved with
    Repair('Segments', _segment_families, 'segmentFamiliesDone'),
    Repair('Segments', _segment_bikes, 'segmentBikesMergedDone'),
    Repair('Moving times', _moving_time, 'movingTimeFixDone'),
    Repair('Segments', _segment_matching, 'segmentMatchFixDone'),
    Repair('Segments', _segment_climbs, 'segmentClimbFloorDone'),
    Repair('Segments', _segment_routes, 'segmentRouteDone'),
    Repair('Segments', _segment_laps, 'segmentLapsDone'),
    Repair('Segments', _segment_stops, 'segmentStopsDone'),
    Repair('Segments', _segment_paused, 'segmentPausedDone'),
    Repair('Trail challenges', _trails),
    Repair('Moving times', _moving_time_paused, 'movingTimePausedDone'),
    Repair('Moving times from Strava', _moving_time_strava, 'stravaMovingDone'),
    Repair('Moving times', _moving_time_over, 'movingTimeOverDone'),
    Repair('Moving times of tracks that start late', _lead_in, 'leadInDone'),
    Repair('Figures of GPX recordings', _gpx_totals, 'gpxTotalsDone'),
    Repair('Calories, distances and heights', _file_figures, 'fileFiguresDone'),
    Repair('Climbs', _track_climb, 'trackClimbDone'),
    Repair('Top speeds', _sensor_top_speed, 'sensorTopSpeedDone'),
    Repair('Top speeds', _average_top_speed, 'averageTopSpeedDone'),
    Repair('Uplift days', _uplift_trace, 'upliftTraceDone'),      # after the repairs of the figures as recorded, which it starts from
    Repair('Duplicates', _dup_tracks, 'dupTracksDone'),
    Repair('Duplicates', _health_copies, 'healthCopiesDone'),
    Repair('Top heart rate and top power', _tops_filled, 'topsFilledDone'),
    Repair('Your activities', _notice),
    Repair('Best times of runs and swims', _sport_efforts, 'sportEffortsDone'),
    Repair('Activities that look wrong', _looks_wrong),
    Repair('Links to Garmin and Strava', _origins),
    Repair('E-bike rides', _ebike_sport, 'ebikeSportDone'),
    Repair('Sports and gear', _garmin_sports),
    Repair('Thumbnails of videos', _video_thumbs, 'videoThumbsDone'),
    Repair('Your activities', _then),
)


# ---------- running them ----------

def _flags(db):
    """The flags of the once-only repairs still to do."""
    s = db.execute('SELECT * FROM Settings WHERE id=1').fetchone()
    return {r.flag for r in REPAIRS if r.flag and not s[r.flag]} if s else set()


def run(db, since=None, why=None, on_repair=None):
    """Every repair, in order. since: the newest entry of the activities' history before the first of them, and why: what an earlier run that was
    stopped had to say, for the notice of what was fixed without asking. on_repair(done, total, what, why) before each that counts for the
    progress: those due, and the ones of every start together as one more. Commits."""
    from services.checks import auto
    why = [] if why is None else why
    due = _flags(db)
    total, done = len(due) + 1, 0
    since = auto.last_change_id(db) if since is None else since
    for r in REPAIRS:
        if on_repair and (r.flag in due or not r.flag):
            on_repair(done, total, r.what, why)
        if r.run is _notice:
            auto.notice(db, since, why)
        else:
            r.run(db, why)
        db.commit()
        done += r.flag in due


class InTurns(sqlite3.Connection):
    """A connection that has the write lock from one commit to the next (hold(True)), so that what is read between them is what is written
    over. After LONG_S of turns, however short each one is, it waits a moment: a page's save looks for the lock only every tenth of a second,
    and would never get it."""
    LONG_S, PAUSE_S = 0.2, 0.15
    _holding, _rested = False, 0.0

    def hold(self, on):
        super().commit()
        self._holding = on
        if on:
            self.execute('BEGIN IMMEDIATE')
            self._rested = time.monotonic()

    def commit(self):
        super().commit()
        if self._holding:
            rest = time.monotonic() - self._rested > self.LONG_S
            if rest:
                time.sleep(self.PAUSE_S)
            self.execute('BEGIN IMMEDIATE')
            if rest:
                self._rested = time.monotonic()


def queue(db):
    """Queue them for the worker: as the database is brought up to date (database.main), so the first page has the bar, and by the worker as it
    starts, when a run that the last one was stopped in counts as over (jobs.fail_orphans); this one then carries on from it. Commits."""
    from services.checks import auto
    if not db.execute('SELECT 1 FROM Activity LIMIT 1').fetchone():
        run(db)                                         # nothing to go through: the flags, at once
        return None
    last = jobs.last(db, JOB)
    if last and last['state'] == 'failed':
        args = {**last['args'], 'why': (last['progress'] or {}).get('why') or last['args'].get('why') or []}
    else:
        args = {'since': auto.last_change_id(db), 'why': []}
    return jobs.enqueue(db, JOB, {**args, 'update': bool(_flags(db))})


def active(db):
    return jobs.active(db, JOB)


# What a Sync button answers until they're done. Short: the dashboard's shows it on the button itself
SYNC_LATER = 'Update in progress: sync later'


def wait(app):
    """For a loop of the worker that changes activities, or reports on them: until the repairs are done."""
    from database import get_db
    while True:
        try:
            with app.app_context():
                if not active(get_db()):
                    return
        except sqlite3.Error:
            log.debug('Looking for the repairs failed: database busy', exc_info=True)
        time.sleep(2)


def settled(db):
    """After they were all run on a database that has a job of them, as a backup made in the middle has: that job is over. Commits."""
    db.execute("UPDATE Job SET state='done', finishedAt=? WHERE kind=? AND state IN ('queued', 'running')", [jobs.now(), JOB])
    db.commit()


# The job under way, for the notice of every page (services/notices.py), in its one statement
ACTIVE_SQL = f"""SELECT json_object('state', state, 'update', json_extract(args, '$.update'), 'progress', json(progress),
                                    'secs', strftime('%s', 'now') - strftime('%s', startedAt))
                 FROM Job WHERE kind='{JOB}' AND state IN ('queued', 'running') ORDER BY id LIMIT 1"""


def shown(j):
    """What a page says of the job in ACTIVE_SQL's row (read from its JSON), or None: {'pct', 'what', 'step', 'steps'}."""
    if not j or not (j['update'] or (j['secs'] or 0) > SHOWN_AFTER_S):
        return None
    p = j['progress'] or {}                              # none until the worker has begun
    steps, done = p.get('steps') or 1, p.get('done') or 0
    return {'pct': min(99, int(100 * (done + (p.get('part') or 0)) / steps)), 'what': p.get('what') or '', 'step': min(done + 1, steps), 'steps': steps}


def status(db):
    """shown(), for the page that follows it (routes/tasks.update_progress), or None when there's nothing to show."""
    import json
    r = db.execute(ACTIVE_SQL).fetchone()
    return shown(json.loads(r[0])) if r else None


@jobs.handler(JOB)
def _job(job):
    """run() on a connection that takes turns with the pages, and its progress."""
    from flask import current_app, g
    import database
    database.close_db()
    db = g.db = database.connect(current_app.config['DATABASE'], factory=InTurns)
    update = job['args'].get('update')
    row = tasks.start(db, JOB, LABEL) if update else None
    steps = 1

    def on_repair(done, total, what, why):
        nonlocal steps
        steps = total
        tasks.progress(db, row, done, total)
        jobs.progress(db, job['id'], done=done, steps=total, what=what, part=0, why=why)

    def on_batch(done, total):                          # goes with the next batch's commit
        db.execute("UPDATE Job SET progress=json_set(progress, '$.part', ?) WHERE id=?", [round(done / total, 3), job['id']])

    token = batches.report(on_batch)
    try:
        db.hold(True)
        run(db, job['args'].get('since'), list(job['args'].get('why') or []), on_repair)
        db.hold(False)
    except Exception as e:
        db.rollback()                                   # what the repair hadn't committed, before the outcome is written
        db.hold(False)
        tasks.finish(db, row if update else tasks.start(db, JOB, LABEL), error=f'{str(e)[:250] or type(e).__name__}. Headwind tries again at the next start')
        raise
    finally:
        batches.done(token)
    if update:
        tasks.progress(db, row, steps, steps)
        tasks.finish(db, row, 'All corrections are complete')
