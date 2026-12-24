"""Send to Garmin on a route's page (services/garmin_courses.py, routes/saved_routes.send_garmin): the route goes to Garmin Connect as a course,
a second send replaces that course, a route from Garmin isn't sent back, and a course sent from here isn't brought back in as a copy.
Throwaway DB; Garmin is a fake that keeps the files it was sent."""
import json

import pytest
from garminconnect import GarminConnectConnectionError, GarminConnectNotFoundError

from services import garmin_courses, planned_routes
from tests.test_planned_routes import app, client, db, trk     # noqa: F401  (fixtures)


class FakeGarmin:
    """import_course answers as Garmin's web importer does, with the course read from the file and not saved (saved=False), or saved already."""
    def __init__(self, saved=False, first=101, delete_fails=None):
        self.saved, self.next, self.delete_fails = saved, first, delete_fails
        self.courses, self.files, self.created, self.deleted = {}, [], [], []

    def _new(self, course):
        cid, self.next = self.next, self.next + 1
        self.courses[cid] = course
        return dict(course, courseId=cid)

    def import_course(self, path):
        assert path.endswith('.gpx')
        with open(path, encoding='utf-8') as f:
            self.files.append(f.read())
        read = {'courseName': 'from the file', 'activityTypePk': 4, 'geoPoints': [{'latitude': 50.4, 'longitude': -4.7}]}
        return self._new(read) if self.saved else dict(read, courseId=None)

    def create_course(self, course):
        self.created.append(course)
        return self._new(course)

    def delete_course(self, cid):
        self.deleted.append(cid)
        if self.delete_fails:
            raise self.delete_fails
        if int(cid) not in self.courses:
            raise GarminConnectNotFoundError('API Error 404')
        del self.courses[int(cid)]

    def get_courses(self):
        return [{'courseId': cid, 'courseName': c.get('courseName')} for cid, c in self.courses.items()]


def a_route(db, name='Bodmin loop', sport='MountainBikeRide', source='gpx', source_id=None, n=50):
    rid, _ = planned_routes.save(db, 1, name, track=planned_routes.from_gpx(trk(n, name=name))['track'], source=source, source_id=source_id,
                                 sport=sport)
    db.commit()
    return rid


def test_a_route_goes_as_a_gpx_track_and_is_saved_under_its_name_and_sport(db):
    rid, api = a_route(db), FakeGarmin()
    assert garmin_courses.send(db, api, rid) == {'courseId': '101', 'replaced': None, 'oldLeft': False}
    assert '<trk>' in api.files[0] and '<name>Bodmin loop</name>' in api.files[0] and api.files[0].count('<trkpt') == 50
    assert api.created[0]['courseName'] == 'Bodmin loop' and api.created[0]['activityTypePk'] == 5 and 'courseId' not in api.created[0]
    assert tuple(db.execute('SELECT garminCourseId, garminSentAt IS NOT NULL FROM PlannedRoute WHERE id=?', [rid]).fetchone()) == ('101', 1)


def test_a_course_garmin_saves_on_import_is_taken_as_it_is(db):
    rid, api = a_route(db), FakeGarmin(saved=True)
    assert garmin_courses.send(db, api, rid)['courseId'] == '101' and api.created == []


def test_a_sport_garmin_has_no_type_for_keeps_the_one_garmin_gave(db):
    api = FakeGarmin()
    garmin_courses.send(db, api, a_route(db, sport='Kayaking'))
    assert api.created[0]['activityTypePk'] == 4


def test_a_second_send_replaces_the_course_rather_than_adding_another(db):
    rid, api = a_route(db), FakeGarmin()
    garmin_courses.send(db, api, rid)
    assert garmin_courses.send(db, api, rid) == {'courseId': '102', 'replaced': '101', 'oldLeft': False}
    assert list(api.courses) == [102] and api.deleted == ['101']
    assert db.execute('SELECT garminCourseId FROM PlannedRoute WHERE id=?', [rid]).fetchone()[0] == '102'


def test_a_course_deleted_on_garmin_already_is_no_trouble(db):
    rid, api = a_route(db), FakeGarmin()
    garmin_courses.send(db, api, rid)
    api.courses.clear()
    assert garmin_courses.send(db, api, rid) == {'courseId': '102', 'replaced': '101', 'oldLeft': False}


def test_an_old_course_that_cant_be_deleted_is_left_and_the_send_says_so(db):
    rid, api = a_route(db), FakeGarmin()
    garmin_courses.send(db, api, rid)
    api.delete_fails = GarminConnectConnectionError('API Error 500')
    assert garmin_courses.send(db, api, rid) == {'courseId': '102', 'replaced': '101', 'oldLeft': True}
    assert db.execute('SELECT garminCourseId FROM PlannedRoute WHERE id=?', [rid]).fetchone()[0] == '102'    # the new one is kept


def test_a_send_that_fails_keeps_the_course_sent_before(db):
    rid, api = a_route(db), FakeGarmin()
    garmin_courses.send(db, api, rid)
    api.create_course = lambda course: {'message': 'refused'}
    with pytest.raises(garmin_courses.NotSent):
        garmin_courses.send(db, api, rid)
    assert db.execute('SELECT garminCourseId FROM PlannedRoute WHERE id=?', [rid]).fetchone()[0] == '101' and api.deleted == []


def test_a_route_from_garmin_isnt_sent_back(db):
    rid, api = a_route(db, source='garmin', source_id='55'), FakeGarmin()
    with pytest.raises(garmin_courses.FromGarmin):
        garmin_courses.send(db, api, rid)
    assert api.files == []


def test_a_route_of_waypoints_goes_as_a_track_with_its_heights_looked_up(db, monkeypatch):
    monkeypatch.setattr('routes.route_builder._fetch_elevation_m', lambda wps: [12.0, None])
    rid, _ = planned_routes.save(db, 1, 'Drawn', waypoints=[{'lat': 50.1, 'lng': -5.0}, {'lat': 50.2, 'lng': -5.1}])
    api = FakeGarmin()
    garmin_courses.send(db, api, rid)
    assert '<trkpt lat="50.1" lon="-5.0"><ele>12.0</ele></trkpt>' in api.files[0] and '<trkpt lat="50.2" lon="-5.1"></trkpt>' in api.files[0]


def test_a_course_sent_from_here_isnt_brought_back_in_as_a_copy(db):
    rid, api = a_route(db), FakeGarmin()
    garmin_courses.send(db, api, rid)
    api.download_course = lambda cid, fmt='gpx': pytest.fail('downloaded a course sent from here')
    assert [c['here'] for c in planned_routes.garmin_course_list(db, api, 1)] == [True]
    assert planned_routes.import_garmin(db, api, 1)['existing'] == 1
    assert db.execute('SELECT COUNT(*) FROM PlannedRoute').fetchone()[0] == 1


# ---------- The route's page ----------

def test_the_button_shows_only_when_garmin_is_connected_and_the_route_isnt_from_it(app, client, monkeypatch):
    with app.app_context():
        from database import get_db
        mine, theirs = a_route(get_db()), a_route(get_db(), name='Tamar trail', source='garmin', source_id='55', n=30)
    assert 'id="garminSend"' not in client.get(f'/routes/{mine}').get_data(as_text=True)          # not connected
    monkeypatch.setattr('routes.saved_routes._garmin_on', lambda: True)
    page = client.get(f'/routes/{mine}').get_data(as_text=True)
    assert 'id="garminSend"' in page and 'id="garminFact" hidden' in page
    page = client.get(f'/routes/{theirs}').get_data(as_text=True)
    assert 'id="garminSend"' not in page and 'href="https://connect.garmin.com/modern/course/55"' in page


def test_send_to_garmin_from_the_page(app, client, monkeypatch):
    with app.app_context():
        from database import get_db
        rid, theirs = a_route(get_db()), a_route(get_db(), name='Tamar trail', source='garmin', source_id='55', n=30)
    assert client.post(f'/routes/{rid}/garmin').status_code == 400                                 # not connected
    api = FakeGarmin()
    monkeypatch.setattr('routes.saved_routes._garmin_on', lambda: True)
    monkeypatch.setattr('services.garmin._client', lambda: api)
    got = client.post(f'/routes/{rid}/garmin').get_json()
    assert got['courseId'] == '101' and got['url'] == 'https://connect.garmin.com/modern/course/101' and got['sentAt'] and not got['replaced']
    page = client.get(f'/routes/{rid}').get_data(as_text=True)
    assert 'id="garminFact" hidden' not in page and 'href="https://connect.garmin.com/modern/course/101"' in page
    assert client.post(f'/routes/{rid}/garmin').get_json()['replaced'] == '101' and list(api.courses) == [102]
    r = client.post(f'/routes/{theirs}/garmin')
    assert r.status_code == 400 and 'came from Garmin' in r.get_json()['error']
    assert client.post('/routes/999/garmin').status_code == 404


def test_a_send_that_fails_says_so(app, client, monkeypatch):
    from services.garmin import SIGN_IN_AGAIN, SignInNeeded
    with app.app_context():
        from database import get_db
        rid = a_route(get_db())
    monkeypatch.setattr('routes.saved_routes._garmin_on', lambda: True)

    def refuse():
        raise SignInNeeded(SIGN_IN_AGAIN)
    monkeypatch.setattr('services.garmin._client', refuse)
    r = client.post(f'/routes/{rid}/garmin')
    assert r.status_code == 400 and r.get_json()['error'] == SIGN_IN_AGAIN
    api = FakeGarmin()
    api.import_course = lambda path: (_ for _ in ()).throw(GarminConnectConnectionError('API Error 500'))
    monkeypatch.setattr('services.garmin._client', lambda: api)
    r = client.post(f'/routes/{rid}/garmin')
    assert r.status_code == 502 and 'Headwind could not send it to Garmin' in r.get_json()['error']
    with app.app_context():
        from database import get_db
        assert get_db().execute('SELECT garminCourseId FROM PlannedRoute WHERE id=?', [rid]).fetchone()[0] is None


def test_the_send_is_off_in_the_demo():
    from services import demo
    assert demo.decide('POST', 'saved_routes.send_garmin')
