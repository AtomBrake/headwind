"""Merged activities whose two recordings disagree about the gear: worth a look, since only one of them can be right.

When the same activity is recorded twice (services/duplicates.py) the copy set aside hands its bike or kit to the one kept only when that one has
none. When both have one and they differ, the one kept wins without a word, and that is often the wrong way round: a Garmin ride given the
default bike, its Strava copy naming the bike actually ridden. So the difference is asked about (services/checks/merged_gear.py: the To check
card, the list of them) for the athlete to settle: use the other recording's gear, or say the kept one is right. One answered there is not
listed again.

The other recording's gear is what was chosen on it (ActivityDuplicate.bikeId / kitId: duplicates.chosen_gear, never a default it was given), else
the Strava bike or shoes its Strava export names (StravaGear), once matched to one of the rider's. A ride is compared by bike, anything else by
kit, by the sport of the activity kept (as duplicates.park does). Gear since deleted doesn't count.

With the gear from Garmin Connect on (services/garmin_gear.py), an activity on the gear its Strava export names while Garmin says other gear is one
too (fromGarmin), whichever recording was kept. Off, what Garmin said doesn't count.
"""
from services import duplicates, garmin_gear, gear, kit, strava_gear
from services.friend_rides import FRIEND_RIDERS_SQL
from services.sports import is_ride


def _rows(db, rider_id=None, primary_id=None, dup_ids=None):
    duplicates.ensure_schema(db)
    strava_gear.ensure_schema(db)
    garmin_gear.ensure_schema(db)
    where, args = ["d.status='parked'", f'a.riderId NOT IN ({FRIEND_RIDERS_SQL})'], []     # a friend's: not ours to change
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ActivityCheck'").fetchone():
        where.append("NOT EXISTS (SELECT 1 FROM ActivityCheck c WHERE c.activityId = a.id AND c.kind = 'merged_gear' AND c.status IN ('fixed', 'kept', 'auto'))")     # answered: never asked again
    if rider_id is not None:
        where.append('a.riderId=?'); args.append(rider_id)
    if primary_id is not None:
        where.append('d.primaryId=?'); args.append(primary_id)
    if dup_ids is not None:
        where.append(f"d.id IN ({','.join('?' * len(dup_ids))})"); args += list(dup_ids)
    return db.execute(f'''SELECT d.id AS dupId, d.source, d.bikeId AS copyBike, d.kitId AS copyKit, gs.given AS garminGave, g.gear AS stravaName,
                                 sb.bikeId AS stravaBike, sk.kitId AS stravaKit,
                                 a.id, a.riderId, a.name, a.sportType, a.startDateLocal, a.bikeId, a.kitId
                          FROM ActivityDuplicate d JOIN Activity a ON a.id = d.primaryId
                          LEFT JOIN GarminGearSeen gs ON gs.activityId = d.id
                          LEFT JOIN StravaGear g ON g.activityId = d.id
                          LEFT JOIN StravaBike sb ON sb.riderId = a.riderId AND sb.name = g.gear AND sb.status = 'matched'
                          LEFT JOIN StravaKit sk ON sk.riderId = a.riderId AND sk.name = g.gear AND sk.status = 'matched'
                          WHERE {' AND '.join(where)}
                          ORDER BY a.startDateLocal DESC''', args).fetchall()


def conflicts(db, rider_id=None, primary_id=None, dup_ids=None):
    """Every copy set aside whose gear differs from the activity kept in its place, newest first: dicts of the activity (id, name, sportType,
    startDateLocal), dupId, source, ride (bike or kit), kept and other ({'id', 'name', 'retired'}), and fromStrava (the other's gear is the one
    its Strava export names); fromGarmin instead when it is what Garmin Connect says."""
    rows = _rows(db, rider_id, primary_id, dup_ids)
    if not rows:
        return []
    names = {}
    for r in {r['riderId'] for r in rows}:
        names.update({('bike', b['id']): {'id': b['id'], 'name': b['name'], 'retired': bool(b['archived'])} for b in gear.list_bikes(db, r, include_archived=True)})
        names.update({('kit', k['id']): {'id': k['id'], 'name': k['name'], 'retired': bool(k['retiredOn'])} for k in kit.list_kit(db, r, include_retired=True)})
    garmin = {}
    for r in {r['riderId'] for r in rows}:
        garmin.update(garmin_gear.disputed(db, r))
    out = []
    for r in rows:
        ride = is_ride(r['sportType'])
        what = 'bike' if ride else 'kit'
        kept = names.get((what, r['bikeId'] if ride else r['kitId']))
        own = r['copyBike'] if ride else r['copyKit']
        own = names.get((what, own)) if own != r['garminGave'] else None     # given by Garmin's word, not chosen on it: asked below while that's on
        other = own or names.get((what, r['stravaBike'] if ride else r['stravaKit']))
        said = names.get((what, garmin.get(r['id'])))
        by_garmin = bool(kept and said and (not other or kept['id'] == other['id']))
        if by_garmin:
            own, other = said, said
        if not kept or not other or kept['id'] == other['id']:
            continue
        out.append({'id': r['id'], 'name': r['name'], 'sportType': r['sportType'], 'startDateLocal': r['startDateLocal'], 'dupId': r['dupId'],
                    'source': r['source'], 'ride': ride, 'kept': kept, 'other': other, 'fromStrava': not own,
                    **({'fromGarmin': True} if by_garmin else {})})
    return out
