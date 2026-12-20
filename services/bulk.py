"""Many activities at once, picked on an activity list (rides and workouts can be mixed). Every action goes through the code a single activity uses,
so derived data stays right: deletes leave tombstones and re-pick segment PRs, a type change between a ride and a workout drops or rebuilds what only a ride has, and so on.
Nothing here commits; the caller commits once."""
MAX_IDS = 5000
ACTIONS = ('delete', 'sport', 'bike', 'kit', 'rename', 'dismiss', 'commute', 'climb', 'elapsed', 'uplift')


def apply(db, action, ids, sport=None, bike_id=None, name=None, commute=None, kit_id=None, how='list', uplift_day=None):
    """Returns {'done': n, 'skipped': n, 'friends': n of those skipped as a friend's, 'no_lifts': n of those skipped as uplift days with no
    climb that looks like a lift, 'kinds': {'ride', 'workout'} touched}. Raises ValueError for a bad action or missing parameter. how: for a
    delete, how it was asked for, as Recently deleted lists it (recently_deleted.HOW). uplift_day: for 'uplift', '1' to count each ride or ski
    day as an uplift day with the lifts the activity page would tick (one already counted keeps the lifts it has), '0' for not one."""
    from services import convert, duplicates, friend_rides, gear, kit, sanity, uplift, workouts
    from services.checks import uplift as uplift_check
    from services import streams as stream_store
    from services.sports import kind_of
    if action not in ACTIONS:
        raise ValueError('unknown action')
    if action == 'sport' and sport not in convert.SPORTS:
        raise ValueError('pick one of: ' + ', '.join(convert.SPORTS))
    if action == 'rename' and not (name or '').strip():
        raise ValueError('type a name')
    if action == 'commute' and commute not in ('0', '1'):
        raise ValueError('pick commute or not a commute')
    if action == 'uplift' and uplift_day not in ('0', '1'):
        raise ValueError('pick uplift day or not an uplift day')
    done = skipped = friends = no_lifts = 0
    kinds = set()
    for act_id in list(dict.fromkeys(ids))[:MAX_IDS]:
        kind = kind_of(db, act_id)
        if not kind:
            skipped += 1
            continue
        if friend_rides.friend_of(db, act_id):            # shown here, changed only on their instance
            skipped += 1
            friends += 1
            continue
        try:
            if action == 'delete':
                if kind == 'ride':
                    duplicates.delete_activity(db, act_id, how=how)
                else:
                    owner = db.execute('SELECT riderId FROM Activity WHERE id=?', [act_id]).fetchone()['riderId']
                    workouts.delete(db, act_id, owner, how)
            elif action == 'sport':
                res = convert.change_sport(db, kind, act_id, sport)
                kinds.add(res['kind'])
                if not res.get('changed'):
                    skipped += 1
                    continue
            elif action == 'bike':
                if kind != 'ride':
                    skipped += 1                             # only rides have a bike
                    continue
                gear.set_ride_bike(db, act_id, bike_id)
            elif action == 'kit':
                if kind == 'ride':
                    skipped += 1                             # a ride has a bike, not shoes
                    continue
                kit.set_activity_kit(db, act_id, kit_id)
            elif action == 'rename':
                db.execute('UPDATE Activity SET name=? WHERE id=?', [name.strip()[:200], act_id])
            elif action == 'commute':                       # 0, not NULL, for "not a commute": a Strava import then leaves it alone (routes/activities.set_commute)
                db.execute('UPDATE Activity SET commute=? WHERE id=?', [int(commute), act_id])
                gear.regear(db, act_id)                      # a bike or shoes given automatically follow the tick (the commute default)
            elif action == 'dismiss':                       # "It's right", for any sport: sanity flags runs, walks and swims too
                sanity.dismiss(db, act_id)
            elif action in ('climb', 'elapsed'):            # the dashboard's fixes for a flagged activity, where they fit
                fix = sanity.use_strava_climb if action == 'climb' else sanity.use_elapsed_time
                if not fix(db, act_id):
                    skipped += 1
                    continue
            elif action == 'uplift':                        # the uplift check's answers (services/checks/uplift.py), as the To check card gives them
                row = db.execute('SELECT sportType, uplift FROM Activity WHERE id=?', [act_id]).fetchone()
                if not uplift.applies(row['sportType']):
                    skipped += 1                             # rides outdoors and ski days only
                    continue
                if uplift_day == '0':
                    uplift_check.not_one(db, act_id)
                elif row['uplift'] != 1:
                    spans = [(c['t0'], c['t1']) for c in uplift.climbs(stream_store.load(db, act_id), row['sportType']) if c['lift']]
                    if not spans:                            # nothing to leave out: counted so, it would only look like one
                        skipped += 1
                        no_lifts += 1
                        continue
                    uplift_check.count(db, act_id, spans)
        except ValueError:                                   # e.g. a bike that belongs to another rider, a ride with a duplicate parked under it
            skipped += 1
            continue
        kinds.add(kind)
        done += 1
    return {'done': done, 'skipped': skipped, 'friends': friends, 'no_lifts': no_lifts, 'kinds': kinds}
