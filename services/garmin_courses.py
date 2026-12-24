"""Sending a saved route (PlannedRoute) to Garmin Connect as a course, from the Send to Garmin button on the route's page
(routes/saved_routes.send_garmin). The route goes as a GPX file, written as its GPX export is (routes/route_builder.py), to garminconnect's
import_course. The course id that comes back is kept on the route (PlannedRoute.garminCourseId, database step 33), so:

- a second send replaces that course: the new course is made first, then the old one deleted, so a send that fails part way never leaves the
  route with no course on Garmin. One already deleted on Garmin is fine. One that can't be deleted is left there, and the send says so.
- a route that came from Garmin (source 'garmin') isn't sent back: it's there already, as its sourceId.
- bringing in Garmin's courses (services/planned_routes.import_garmin) doesn't make a copy of a route sent from here (sent_ids).

Garmin's web importer answers with the course read from the file, which it then saves as a second step; it may also answer with the course
saved already. Both are taken: one with a course id is saved, one without is saved with create_course, under the route's name and sport."""
import logging
import os
import re
import tempfile
from datetime import datetime, timezone

log = logging.getLogger(__name__)

# Garmin Connect's activity type ids (activityTypePk on a course) for the sports a course is made for. A sport not here keeps whatever type
# Garmin gave the course on reading the file.
_TYPE_PK = {
    'Ride': 2, 'EBikeRide': 2, 'GravelRide': 143, 'MountainBikeRide': 5, 'EMountainBikeRide': 5,
    'Run': 1, 'TrailRun': 6, 'Walk': 9, 'Hike': 3,
}


class FromGarmin(ValueError):
    """The route came from Garmin Connect: it's a course there already."""


class NotSent(RuntimeError):
    """Garmin took the file but didn't give back a course."""


def sent_ids(db, rider_id):
    """The Garmin course ids of the rider's routes sent from here, as strings."""
    return {r[0] for r in db.execute('SELECT garminCourseId FROM PlannedRoute WHERE riderId IS ? AND garminCourseId IS NOT NULL', [rider_id])}


def _course_id(got):
    if not isinstance(got, dict):
        return None
    cid = got.get('courseId') or got.get('id')
    if isinstance(cid, bool) or not isinstance(cid, (int, str)) or not str(cid).isdigit() or int(cid) <= 0:
        return None
    return str(int(cid))


def gpx(row):
    """The route as a GPX track: its own line, or its waypoints joined up, with heights looked up as the GPX export does."""
    import json
    from routes.route_builder import _fetch_elevation_m
    from services.planned_routes import track_gpx
    if row['track']:
        track = json.loads(row['track'])
    else:
        wps = json.loads(row['waypoints'] or '[]')
        eles = _fetch_elevation_m(wps)
        track = [[w['lat'], w['lng'], eles[i] if i < len(eles) else None] for i, w in enumerate(wps)]
    return track_gpx(row['name'], [track])


def _file_name(name):
    return (re.sub(r'[^A-Za-z0-9_-]+', '_', name).strip('_')[:60] or 'route') + '.gpx'


def send(db, api, route_id):
    """Send the route to Garmin as a course, or replace the course it was sent as before. {courseId, replaced, oldLeft}: replaced is the old
    course's id when there was one, oldLeft True when it couldn't be deleted. Raises LookupError (no such route), FromGarmin, NotSent, or
    whatever garminconnect raises. Commits once the new course is made."""
    row = db.execute('SELECT id, name, waypoints, track, source, sourceId, sportType, garminCourseId FROM PlannedRoute WHERE id=?',
                     [route_id]).fetchone()
    if not row:
        raise LookupError(route_id)
    if row['source'] == 'garmin':
        raise FromGarmin(row['sourceId'])
    text = gpx(row)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, _file_name(row['name']))
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        got = api.import_course(path)
    cid = _course_id(got)
    if cid is None:
        if not isinstance(got, dict) or not got:
            raise NotSent('Garmin read the route but did not return a course')
        course = {k: v for k, v in got.items() if k not in ('courseId', 'id')}
        course['courseName'] = row['name']
        if row['sportType'] in _TYPE_PK:
            course['activityTypePk'] = _TYPE_PK[row['sportType']]
        cid = _course_id(api.create_course(course))
        if cid is None:
            raise NotSent('Garmin did not save the course')
    old = row['garminCourseId']
    db.execute('UPDATE PlannedRoute SET garminCourseId=?, garminSentAt=? WHERE id=?',
               [cid, datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'), route_id])
    db.commit()
    left = False
    if old and old != cid:
        from garminconnect import GarminConnectNotFoundError
        try:
            api.delete_course(old)
        except GarminConnectNotFoundError:
            pass                                        # deleted on Garmin already
        except Exception as e:
            log.warning('Send to Garmin: route %s is course %s now; the course it was before, %s, could not be deleted (%s)',
                        route_id, cid, old, e)
            left = True
    log.info('Send to Garmin: route %s sent as course %s%s', route_id, cid, f', replacing {old}' if old and old != cid else '')
    return {'courseId': cid, 'replaced': old if old and old != cid else None, 'oldLeft': left}
