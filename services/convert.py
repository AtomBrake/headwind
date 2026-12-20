"""Change what kind of activity something is: a walk that was recorded as a ride, a ride that was typed in as a run, and so on.

Every sport is a row in Activity, so a change keeps the row and its id. Between the two families (rides, and the rest: services/sports.is_ride) it
is more than a label: what only a ride has (best efforts, ride segments, the bike) goes or comes back, as does the kit (shoes and the like), and calories are re-estimated for the new sport
(a walk logged as a ride carries a cycling estimate, which badly over-counts). Nothing here commits: the caller does.
"""

from services.sports import SPORTS, is_ride
from services import streams as _streams

_GENERIC_NAMES = {'', 'ride', 'walk', 'run', 'hike', 'virtualride', 'garmin activity', 'ride activity'}


def _kg(rider_id):
    try:
        from services import goal_model
        return goal_model.current_weight_kg(rider_id) or 70.0
    except Exception:
        return 70.0


def _ride_to_workout(db, row, sport, discard_parked=False, keep_parked=False):
    """Same row, new sport: what only a ride has goes (best efforts, ride segment efforts, the AI's ride memory, the bike), calories are re-estimated
    for the new sport, and a run gets its best times, and a walk, run or hike its foot-segment efforts."""
    from services import duplicates
    from services.segments import _refresh_prs
    from services.workouts import estimate_calories
    parked = [] if keep_parked else [d['id'] for d in duplicates.parked_for(db, row['id'])]
    if parked and not discard_parked:
        raise ValueError('this ride has another recording set aside under it: settle that first (open the ride and choose which recording to keep)')
    for dup_id in parked:                                # another device's copy of the same session: not a ride either, so it goes (its id stays remembered)
        duplicates.discard(db, dup_id)
    dist, secs, gain = row['distance'] or 0, int(row['movingTime'] or 0), row['totalElevationGain'] or 0
    from services.calorie_adjust import pair as _kcal_pair
    kcal_raw, kcal = _kcal_pair(estimate_calories(sport, dist, secs, gain, _kg(row['riderId'])))
    if kcal is None:                                     # no estimate possible: keep the ride's figure
        kcal_raw, kcal = row['caloriesRaw'], row['calories']
    name = row['name'] if (row['name'] or '').strip().lower() not in _GENERIC_NAMES else None
    for sid in duplicates._drop_derived(db, row['id']):  # best efforts, segment efforts, ride memory
        _refresh_prs(db, sid)
    db.execute("UPDATE Activity SET type=?, sportType=?, name=?, calories=?, caloriesRaw=?, bikeId=NULL, source=COALESCE(source, 'converted'), "
               "updatedAt=datetime('now') WHERE id=?", [sport, sport, name, kcal, kcal_raw, row['id']])
    from services import workouts as _wk, kit
    _wk.refresh_derived(db, row['id'])
    kit.stamp_new_activity(db, row['id'])                # the rider's default shoes (or other kit) for the new sport
    return {'kind': 'workout', 'id': row['id'], 'sport': sport}


def _workout_to_ride(db, row, sport):
    from services import duplicates, gear, workouts
    from services.parser import estimate_ride_calories
    dist, secs = row['distance'] or 0, int(row['movingTime'] or 0)
    from services.calorie_adjust import pair as _kcal_pair
    kcal_raw, kcal = _kcal_pair(estimate_ride_calories(dist, secs, _kg(row['riderId'])))
    if kcal is None:                                     # no estimate possible: keep the workout's figure
        kcal_raw, kcal = row['caloriesRaw'], row['calories']
    name = row['name'] if (row['name'] or '').strip() else workouts.label({'name': None, 'sport': row['sportType'], 'startDateLocal': row['startDateLocal']})
    workouts.forget(db, row['id'])                       # run best times and foot-segment efforts
    db.execute("UPDATE Activity SET type=?, sportType=?, name=?, calories=?, caloriesRaw=?, kitId=NULL, updatedAt=datetime('now') WHERE id=?",
               [sport, sport, name, kcal, kcal_raw, row['id']])        # a ride has a bike, not shoes
    duplicates.rebuild_derived(db, row['id'])           # best efforts + segment efforts, now that it is a ride
    gear.on_ride_added(db, row['id'])                   # the rider's default bike
    return {'kind': 'ride', 'id': row['id'], 'sport': sport}


def _checked(db, res, by=None):
    """The checks that read the sport look again (services/checks.changed): the new sport's "looks wrong" limits (a 140 m swim saved as a ride
    is no blip, a walk at 20 km/h is wrong where a ride at that speed isn't), an uplift day's, and the sport's own question (unless `by` is the
    kind whose answer this is)."""
    from services import checks
    checks.changed(db, res['id'], {'sport'}, by=by)
    return res


def change_sport(db, kind, act_id, sport, discard_parked=False, keep_parked=False, any_sport=False, by=None):
    """Returns {'kind', 'id', 'sport', 'changed'}. `kind` is what the caller has in hand ('ride' or 'workout'), checked against the row, or None to
    take the row as it is; the id never changes now that every sport is a row in Activity. Raises ValueError with a readable reason. A ride with
    another recording set aside under it is refused unless `discard_parked`, which throws those recordings away as it changes the ride, or
    `keep_parked` (the recording set aside is the one that says the new sport: services/merged_sport.py). `any_sport` takes a sport that isn't
    one of SPORTS, as another recording of the activity has it (Strava's "Windsurf"). A ride its e-bike made an e-bike ride
    (gear.ebike_sport) no longer goes back once its sport is changed here. Then every check that reads the sport looks again (_checked; `by`,
    the kind of check whose answer this is, doesn't): a change the athlete chose is recorded by services/checks/sport.change, which calls this."""
    if sport not in SPORTS and not (any_sport and isinstance(sport, str) and sport.strip()):
        raise ValueError('pick one of: ' + ', '.join(SPORTS))
    if kind not in ('ride', 'workout', None):
        raise ValueError('kind must be ride or workout')
    row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
    if row and kind is None:
        kind = 'ride' if is_ride(row['sportType']) else 'workout'
    if not row or is_ride(row['sportType']) != (kind == 'ride'):
        raise ValueError('that ride was not found' if kind == 'ride' else 'that activity was not found')
    from services import friend_rides
    friend_rides.refuse(db, act_id)
    if (row['sportType'] or '') == sport:
        return {'kind': kind, 'id': act_id, 'sport': sport, 'changed': False}
    if 'sportBeforeBike' in row.keys():
        db.execute('UPDATE Activity SET sportBeforeBike=NULL WHERE id=?', [act_id])
    from services import uplift
    from services.checks import uplift as uplift_check
    if not uplift.applies(sport):                        # nothing to ask of what has no lifts; an uplift day's figures as recorded, lifts and all,
        uplift_check.forget(db, act_id)                  # before it becomes one
        row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
    if kind == 'ride' and is_ride(sport):                # Ride <-> VirtualRide <-> EBikeRide (or an MTB ride becoming a plain Ride): the label,
        from services.segments import reclassed         # and its segments (none indoors) or its PRs (pedal or e-bike: services/sports.segment_class)
        from services.sports import class_of
        before = class_of(db, act_id)
        db.execute('UPDATE Activity SET sportType=?, type=? WHERE id=?', [sport, sport, act_id])
        reclassed(db, act_id, before)
        from services import gear
        gear.regear(db, act_id)                         # a bike it was given automatically follows the new sport (a mountain bike ride: the MTB)
        return _checked(db, {'kind': 'ride', 'id': act_id, 'sport': sport, 'changed': True}, by)
    if kind == 'ride':
        return _checked(db, dict(_ride_to_workout(db, row, sport, discard_parked, keep_parked), changed=True), by)
    if is_ride(sport):
        return _checked(db, dict(_workout_to_ride(db, row, sport), changed=True), by)
    db.execute('UPDATE Activity SET sportType=?, type=? WHERE id=?', [sport, sport, act_id])
    from services import workouts as _wk
    _wk.refresh_derived(db, act_id)                      # walks, runs and hikes share foot segments; a swim has none; runs and swims have best times
    from services.workouts import estimate_calories
    from services.calorie_adjust import pair as _kcal_pair
    kcal_raw, kcal = _kcal_pair(estimate_calories(sport, row['distance'] or 0, int(row['movingTime'] or 0), row['totalElevationGain'] or 0, _kg(row['riderId'])))
    if kcal is not None and (row['source'] != 'manual' or not row['calories']):
        db.execute('UPDATE Activity SET calories=?, caloriesRaw=? WHERE id=?', [kcal, kcal_raw, act_id])
    from services import gear
    gear.regear(db, act_id)                              # shoes it was given automatically follow the new sport (a hike: the boots)
    return _checked(db, {'kind': 'workout', 'id': act_id, 'sport': sport, 'changed': True}, by)
