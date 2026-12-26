"""The top heart rate and power, saved with an activity from Garmin and from the phone, and filled in once for those saved with only the average
(services/max_stats.fill_tops). Data made here."""
import database
from services import garmin, max_stats, workouts
from tests.test_checks_auto import _ins, db  # noqa: F401  (db is a fixture)
from tests.test_max_stats import _gpx

HR = [120, 150, 180, 140]
WATTS = [100, 300, 250, 150]


def streams(hr=HR, watts=WATTS):
    n = len(hr)
    return {'time': {'data': list(range(n))}, 'latlng': {'data': [[50.6 + i / 1e4, -3.5] for i in range(n)]}, 'heartrate': {'data': hr},
            'watts': {'data': watts}}


def add(d, aid, sport='Ride', hr=HR, avg_hr=147, avg_w=200, **cols):
    _ins(d, aid, sport=sport, streams=streams(hr))
    cols = {'averageHeartrate': avg_hr, 'averageWatts': avg_w, 'maxHeartrate': None, 'maxWatts': None, **cols}
    d.execute(f"UPDATE Activity SET {', '.join(f'{c}=?' for c in cols)} WHERE id=?", [*cols.values(), aid])


def tops(d, aid):
    return tuple(d.execute('SELECT maxHeartrate, maxWatts FROM Activity WHERE id=?', [aid]).fetchone())


def test_filled_once_for_every_sport_and_nothing_replaced(db):  # noqa: F811
    add(db, 'ride')
    add(db, 'run', 'Run', avg_w=None)
    add(db, 'recorded', maxHeartrate=175, maxWatts=900)
    add(db, 'half', maxHeartrate=0, maxWatts=900)
    add(db, 'no_average', avg_hr=None, avg_w=None)
    add(db, 'spike', hr=[120, 240, 170, 140], avg_w=None)
    add(db, 'odd', avg_hr=190, avg_w=None)                     # an average over everything in the stream: not its own
    db.execute("INSERT INTO Rider (id, name) VALUES (2, 'Sam')")
    db.execute("INSERT INTO Friend (name, url, riderId) VALUES ('Sam', 'https://sam.example', 2)")
    add(db, 'friends', riderId=2)
    db.execute('UPDATE Settings SET topsFilledDone=0')
    assert max_stats.fill_tops(db) == {'maxHeartrate': 4, 'maxWatts': 1}
    assert {a: tops(db, a) for a in ('ride', 'run', 'recorded', 'half', 'no_average', 'spike', 'odd', 'friends')} == {
        'ride': (180, 300), 'run': (180, None), 'recorded': (175, 900), 'half': (180, 900), 'no_average': (None, None), 'spike': (170, None),
        'odd': (None, None), 'friends': (None, None)}
    assert max_stats.fill_tops(db) is None


def test_the_step_marks_an_empty_database_done(db):  # noqa: F811
    assert database.STEPS[70] == (database._step_71, False)
    db.execute('UPDATE Settings SET topsFilledDone=0')
    database._step_71(db)
    assert db.execute('SELECT topsFilledDone FROM Settings').fetchone()[0] == 1


def test_a_walk_from_the_phone(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr('services.weather.fetch_weather', lambda *a, **k: None)
    got, created = workouts.save_from_gpx(1, _gpx([1.4] * 300, hr=[100 + i % 40 for i in range(300)]), sport='Walk', client_id='w1')
    assert created and tops(db, got['id'])[0] == 139


def test_a_workout_from_garmin(db):  # noqa: F811
    parsed = garmin._from_summary({'duration': 1800, 'elapsedDuration': 1800, 'averageHR': 121, 'maxHR': 158})
    garmin._save_workout(db, 'garmin_1', 1, 'Yoga', 'Yoga', '2026-05-01T08:00:00', '2026-05-01T09:00:00', parsed, 0)
    assert tops(db, 'garmin_1')[0] == 158
