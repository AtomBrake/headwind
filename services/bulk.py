"""Many activities at once, picked on an activity list (rides and workouts can be mixed). Every action goes through the code a single activity uses,
so derived data stays right: deletes leave tombstones and re-pick segment PRs, a type change between a ride and a workout drops or rebuilds what only a ride has, and so on.
Each activity is committed on its own: a long run doesn't keep a sync waiting to write, and one cut short keeps what it did.
services/bulk_jobs.py runs it, in the background when there are many."""
MAX_IDS = 5000
ACTIONS = ('delete', 'sport', 'bike', 'kit', 'rename', 'commute', 'uplift', 'recording')     # a kind of check's answers: routes/checks.answer_many


def check(action, sport=None, bike_id=None, name=None, commute=None, kit_id=None, uplift_day=None):
    """Raises ValueError for a bad action or a missing parameter."""
    from services import convert
    if action not in ACTIONS:
        raise ValueError('unknown action')
    if action == 'sport' and sport not in convert.SPORTS:
        raise ValueError('select one of: ' + ', '.join(convert.SPORTS))
    if action == 'rename' and not (name or '').strip():
        raise ValueError('type a name')
    if action == 'commute' and commute not in ('0', '1'):
        raise ValueError('select commute or not a commute')
    if action == 'uplift' and uplift_day not in ('0', '1'):
        raise ValueError('select uplift day or not an uplift day')


def apply(db, action, ids, sport=None, bike_id=None, name=None, commute=None, kit_id=None, how='list', uplift_day=None, on_each=None):
    """Returns {'done': n, 'skipped': n, 'friends': n of those skipped as a friend's, 'no_lifts': n of those skipped as uplift days with no
    climb that looks like a lift, 'same': n of those skipped as that sport already, 'alone': n of those skipped with no other recording set
    aside, 'several': n of those skipped with more than one, 'kinds': {'ride', 'workout'}
    touched}. Raises ValueError for a bad action or missing parameter. how: for a delete, how it was asked for, as Recently deleted lists it (recently_deleted.HOW). uplift_day: for 'uplift', '1' to count each ride or ski
    day as an uplift day with the lifts the activity page would tick (one already counted keeps the lifts it has), '0' for not one.
    on_each: see services/checks.each."""
    from services import duplicates, friend_rides, gear, kit, recently_deleted, uplift, workouts
    from services.checks import each
    from services.checks import sport as sport_check
    from services.checks import uplift as uplift_check
    from services import streams as stream_store
    from services.sports import kind_of
    check(action, sport, bike_id, name, commute, kit_id, uplift_day)
    at = recently_deleted.moment(db)
    done = skipped = friends = no_lifts = same = alone = several = 0
    kinds = set()
    for act_id in each(list(dict.fromkeys(ids))[:MAX_IDS], on_each):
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
                recently_deleted.deleted_at(db, act_id, at)      # one bunch there, however long this takes
            elif action == 'sport':
                res = sport_check.change(db, act_id, sport, kind=kind)     # kept in its history, settling its sport's question
                kinds.add(res['kind'])
                if not res.get('changed'):
                    skipped += 1
                    same += 1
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
            elif action == 'recording':                     # as "Use that recording instead" on its page; the one kept until now is set aside
                others = duplicates.parked_for(db, act_id)
                if len(others) != 1:                         # with several, which one is for the athlete to say, on its page
                    skipped += 1
                    alone += not others
                    several += len(others) > 1
                    continue
                now = duplicates.swap(db, others[0]['id'])
                if not now:
                    skipped += 1
                    continue
                kinds.add(kind_of(db, now))                  # the other recording can be of another sport
        except ValueError:                                   # e.g. a bike that belongs to another rider, a ride with a duplicate parked under it
            db.rollback()
            skipped += 1
            continue
        db.commit()
        kinds.add(kind)
        done += 1
    return {'done': done, 'skipped': skipped, 'friends': friends, 'no_lifts': no_lifts, 'same': same, 'alone': alone, 'several': several,
            'kinds': kinds}
