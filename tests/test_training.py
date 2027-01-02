"""Training: load and thresholds (services/training_load.py), readiness and vitals (readiness.py), intervals (intervals.py), planned workouts and
the AI's plans (training_plan.py), the weigh-in verdict (weighin.py), and the pages. Throwaway databases, and a stand-in for the AI."""
import json
import re
from datetime import date, timedelta

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import credentials, features, intervals, jobs, readiness, streams, training_load, training_plan, tz, weighin

STEADY = [{'kind': 'work', 'secs': 3600}]
HARD = [{'kind': 'warmup', 'secs': 600}, {'repeat': 4, 'steps': [{'kind': 'work', 'secs': 300, 'target': {'metric': 'power', 'low': 95, 'high': 105}},
                                                                {'kind': 'recovery', 'secs': 120}]}]


class _NoThread:
    def __init__(self, *a, **k):
        pass

    def start(self):
        pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Me', 1), (2, 'Other', 0)")
        d.commit()
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    return app_module.create_app()


@pytest.fixture
def client(app):
    with app.app_context():
        version = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = version
    return c


@pytest.fixture
def db(app):
    with app.test_request_context('/'):
        yield database.get_db()


def day(n=0):
    return (tz.today() + timedelta(days=n)).isoformat()


def activity(db, aid, on, sport='Ride', secs=3600, watts=None, hr=None, rider=1, dist=30000):
    db.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, elapsedTime, riderId, rawData, averageWatts) "
               "VALUES (?,?,?,?,?,?,?,?,'{}',?)", [aid, aid, sport, f'{on}T08:00:00', dist, secs, secs, rider, watts])
    s = {'time': {'data': list(range(secs))}}
    for key, v in (('watts', watts), ('heartrate', hr)):
        if v:
            s[key] = {'data': [v] * secs}
    if watts or hr:
        streams.save(db, aid, s)
    db.commit()


def workout(db, on, sport='Ride', steps=STEADY, important=False, title='Session'):
    wid = training_plan.add(db, 1, training_plan.clean_workout({'day': on, 'sport': sport, 'title': title, 'steps': steps, 'important': important}))
    db.commit()
    return wid


def one(db, wid):
    th = training_load.rated(db, 1)[1]
    return next(w for w in training_plan.workouts(db, 1, day(-30), day(30), th) if w['id'] == wid)


# ── Load ────────────────────────────────────────────────────────────────────

def test_an_hour_at_the_ftp_is_a_load_of_100(db):
    activity(db, 'a', day(-1), watts=250)
    training_load.set_threshold(db, 1, 'ftp', 250, day(-10))
    assert training_load.ready(db, 1)
    row = training_load.rated(db, 1)[0][0]
    assert row['source'] == 'power' and row['load'] == pytest.approx(100, abs=2)


def test_a_threshold_counts_from_its_own_day(db):
    training_load.set_threshold(db, 1, 'ftp', 200, day(-20))
    training_load.set_threshold(db, 1, 'ftp', 250, day(-5))
    th = training_load.rated(db, 1)[1]
    assert th.on('ftp', day(-6)) == (200, 'set') and th.on('ftp', day(-5)) == (250, 'set')
    for bad in ('nan', 'x', 20, None):
        with pytest.raises(ValueError):
            training_load.set_threshold(db, 1, 'ftp', bad, day())
    with pytest.raises(ValueError):
        training_load.set_threshold(db, 1, 'ftp', 200, day(1))


def test_new_streams_are_worked_out_again_and_a_deleted_activity_goes(db):
    activity(db, 'a', day(-1), watts=200)
    training_load.fill(db, 1)
    assert training_load.missing(db, 1) == 0
    streams.save(db, 'a', {'time': {'data': list(range(3600))}, 'watts': {'data': [150] * 3600}})
    db.commit()
    assert training_load.missing(db, 1) == 1
    training_load.fill(db, 1)
    db.execute("DELETE FROM Activity WHERE id='a'")
    assert db.execute('SELECT COUNT(*) FROM ActivityLoad').fetchone()[0] == 0


def test_many_activities_are_a_job(db):
    for n in range(training_load.INLINE + 1):
        activity(db, f'a{n}', day(-n - 1))
    assert training_load.ready(db, 1) is False and jobs.last(db, training_load.JOB)['state'] == 'queued'


def test_fitness_rises_with_training_and_form_is_from_the_day_before(db):
    rows = [{'day': day(-n), 'load': 100} for n in range(60, 0, -1)]
    days = training_load.form_series(rows)
    assert days[-1]['fitness'] > 70 and days[-1]['load'] == 0
    assert days[0]['form'] == 0 and days[-2]['form'] < 0


# ── Readiness ───────────────────────────────────────────────────────────────

TODAY = '2026-06-30'


def nights(n, **last):
    """{date: a GarminDaily row} for n usual nights and today's."""
    end, usual = date.fromisoformat(TODAY), {'hrv': 60, 'restingHR': 50, 'sleepHours': 7.5}
    rows = {(end - timedelta(days=k)).isoformat(): {**usual, 'hrv': 60 + k % 3, 'sleepRespiration': 14} for k in range(1, n + 1)}
    return {**rows, TODAY: {**usual, 'sleepRespiration': 14, **last}}


def score(garmin, apple=None):
    return readiness.score(readiness.gather(garmin, apple or {}, TODAY), TODAY)


def test_no_readiness_before_there_is_a_baseline():
    assert score(nights(readiness.MIN_DAYS - 1)) is None
    assert score(nights(readiness.MIN_DAYS)) is not None


def test_low_hrv_and_a_short_night_score_lower_and_say_why():
    usual, bad = score(nights(30)), score(nights(30, hrv=40, sleepHours=5))
    assert bad['score'] < 45 < usual['score']
    assert any('HRV' in r for r in bad['reasons']) and any('slept' in r for r in bad['reasons'])


def test_a_garmin_morning_is_not_compared_with_an_apple_baseline():
    end = date.fromisoformat(TODAY)
    apple = {(end - timedelta(days=k)).isoformat(): {'resting_hr_apple': 50, 'sleep_apple': 7, 'hrv_sdnn_apple': 40} for k in range(1, 31)}
    assert score({TODAY: {'hrv': 60, 'restingHR': 50, 'sleepHours': 7}}, apple) is None


def test_an_unusual_breathing_rate_is_marked():
    for rate, said in ((14, None), (18, 'high')):
        v = readiness.vitals(readiness.gather(nights(30, sleepRespiration=rate), {}, TODAY), TODAY)
        assert next(x for x in v if x['key'] == 'respiration')['unusual'] == said


def test_garmins_night_vitals_are_kept(db):
    from services import health
    for k in range(20):
        db.execute('INSERT INTO GarminDaily (date, restingHR, hrv, sleepHours, sleepRespiration) VALUES (?,?,?,?,?)', [day(-k), 50, 60 + k % 3, 7.5, 14.0])
    db.commit()
    now = health.latest_recovery(1)
    assert now['readiness'] is not None and [v['key'] for v in now['vitals']] == ['respiration']
    assert now['readiness_word'] == readiness.words(now['readiness'])          # the Recovery page's word, for the apps


# ── Intervals ───────────────────────────────────────────────────────────────

def session(*blocks):
    watts = [w for secs, w in blocks for _ in range(secs)]
    return {'time': {'data': list(range(len(watts)))}, 'watts': {'data': watts}}


def test_repeats_are_found_and_a_steady_ride_has_none():
    by, found = intervals.find(session((600, 120), *[(240, 280), (120, 110)] * 5, (600, 120)), 'VirtualRide')
    assert by == 'power' and len(found) == 5
    assert all(abs(e['secs'] - 240) <= 15 and e['value'] == pytest.approx(280, rel=0.05) for e in found)
    assert intervals.find(session((3600, 200)), 'VirtualRide') == (None, [])


def test_laps_for_every_mile_are_not_the_athletes_own():
    assert not intervals.by_hand([{'dist': 1609, 'secs': 400 + n * 9} for n in range(5)] + [{'dist': 300, 'secs': 90}])
    assert not intervals.by_hand([])
    assert intervals.by_hand([{'dist': 2000, 'secs': 600}, {'dist': 1000, 'secs': 200}, {'dist': 300, 'secs': 120}])


# ── Workouts ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('steps', [
    [], 'x', [{'kind': 'sprint', 'secs': 60}], [{'kind': 'work'}], [{'kind': 'work', 'secs': 60, 'metres': 100}], [{'kind': 'work', 'secs': True}],
    [{'kind': 'work', 'secs': 60, 'target': {'metric': 'watts', 'low': 200, 'high': 210}}], [{'repeat': 3, 'steps': []}],
    [{'repeat': 2, 'steps': [{'repeat': 2, 'steps': STEADY}]}], [{'kind': 'work', 'secs': 60}] * 41, [{'kind': 'work', 'secs': 28800}] * 5,
])
def test_defective_steps_are_refused(steps):
    with pytest.raises(ValueError):
        training_plan.clean_steps(steps)


def test_a_target_is_watts_from_the_ftp_on_that_day(db):
    training_load.set_threshold(db, 1, 'ftp', 200, day(-20))
    training_load.set_threshold(db, 1, 'ftp', 300, day(-5))
    th = training_load.rated(db, 1)[1]
    target = {'metric': 'power', 'low': 90, 'high': 100}
    assert training_plan.target_text(target, th, day(-10)) == '180–200 W'
    assert training_plan.target_text(target, th, day()) == '270–300 W'


def test_a_workout_is_matched_by_sport_and_a_missed_one_says_so(db):
    ride, run = workout(db, day(-1)), workout(db, day(-1), sport='Run')
    activity(db, 'a', day(-1), sport='VirtualRide', secs=3500)
    assert one(db, ride)['status'] == 'done' and one(db, ride)['activity']['id'] == 'a'
    assert one(db, run)['status'] == 'missed' and one(db, run)['activity'] is None
    assert one(db, workout(db, day(1)))['status'] == 'planned'


def test_one_activity_is_one_workout_and_another_athletes_is_none(db):
    ids = [workout(db, day(-1)), workout(db, day(-1))]
    activity(db, 'a', day(-1), secs=1200)
    activity(db, 'b', day(-1), rider=2)
    assert sorted(one(db, w)['status'] for w in ids) == ['missed', 'partly']


def test_compliance_is_the_share_of_each_step_in_its_target(db):
    training_load.set_threshold(db, 1, 'ftp', 200, day(-20))
    th = training_load.rated(db, 1)[1]
    steps = training_plan.clean_steps([{'kind': 'work', 'secs': 100, 'target': {'metric': 'power', 'low': 95, 'high': 105}}] * 3)
    got = training_plan.compliance(steps, session((100, 200), (50, 200), (50, 100)), th, day())
    assert [s['pct'] for s in got] == [100, 50, 0] and got[2]['average'] is None        # the recording ended before the third


# ── Suggestions ─────────────────────────────────────────────────────────────

def test_a_bad_night_makes_todays_session_easier_and_undo_restores_it(db, monkeypatch):
    from services import health
    monkeypatch.setattr(health, 'latest_recovery', lambda rid: {'date': day(), 'readiness': 25, 'readiness_reasons': ['HRV is 30% below your usual']})
    wid = workout(db, day(), steps=HARD, title='Intervals')
    before = dict(training_plan.get(db, 1, wid))
    s, = training_plan.suggestions(db, 1)
    assert s['action'] == 'ease' and '25 of 100' in s['reason'] and 'HRV' in s['reason']
    assert dict(training_plan.get(db, 1, wid)) == before                    # nothing changes until it's accepted
    training_plan.accept(db, 1, wid, 'ease')
    now = one(db, wid)
    assert not now['hard'] and now['changed'] == s['reason'] and training_plan.suggestions(db, 1) == []
    training_plan.undo(db, 1, wid)
    assert dict(training_plan.get(db, 1, wid)) == before


def test_a_good_night_or_an_easy_session_gets_no_suggestion(db, monkeypatch):
    from services import health
    monkeypatch.setattr(health, 'latest_recovery', lambda rid: {'date': day(), 'readiness': 75, 'readiness_reasons': []})
    workout(db, day(), steps=HARD)
    assert training_plan.suggestions(db, 1) == []
    monkeypatch.setattr(health, 'latest_recovery', lambda rid: {'date': day(-1), 'readiness': 10, 'readiness_reasons': []})
    assert training_plan.suggestions(db, 1) == []                           # yesterday's figure


def test_a_missed_important_workout_moves_to_a_free_day(db):
    wid = workout(db, day(-1), steps=HARD, important=True)
    workout(db, day())
    s, = training_plan.suggestions(db, 1)
    assert s['action'] == 'move' and s['to'] == day(1)
    training_plan.accept(db, 1, wid, 'move')
    assert training_plan.get(db, 1, wid)['day'] == day(1)
    with pytest.raises(ValueError):
        training_plan.accept(db, 1, wid, 'move')


# ── The AI's plans ──────────────────────────────────────────────────────────

OPTIONS = {'sports': ['Ride', 'Run'], 'days': list(range(7)), 'hours': 5, 'weeks': 8}


def answer(workouts=None, **more):
    return json.dumps({'name': 'Plan', 'summary': 'A plan.', 'goals': [{'kind': 'event', 'text': '100 miles', 'date': day(50)}],
                       'weeks': [{'start': day(1), 'focus': 'Base', 'hours': 4}],
                       'workouts': workouts or [{'day': day(2), 'sport': 'Ride', 'title': 'Easy', 'steps': STEADY}], **more})


@pytest.fixture
def ask(app, monkeypatch):
    """ask(answer, ..., **args): the job run with those answers from the AI, one for each call. Gives (its progress, the prompts)."""
    from services import ai

    def run(*answers, **args):
        left, prompts = list(answers), []

        def chat(messages, **kw):
            prompts.append(messages[-1]['content'])
            return left.pop(0)
        monkeypatch.setattr(ai, 'get_chat', lambda: chat)
        with app.app_context():
            db = database.get_db()
            training_plan.queue(db, 1, **args)
            db.commit()
        jobs.run_queued(app)
        with app.app_context():
            return jobs.last(database.get_db(), training_plan.JOB)['progress'], prompts
    return run


def test_a_draft_is_on_no_calendar_until_it_is_used(app, ask):
    done, prompts = ask(answer(), what='draft', goal='Ride 100 miles', options=OPTIONS)
    assert 'Ride 100 miles' in prompts[0]
    with app.test_request_context('/'):
        db = database.get_db()
        assert training_plan.workouts(db, 1, day(), day(20)) == []
        training_plan.use(db, 1, done['plan'])
        assert [w['title'] for w in training_plan.workouts(db, 1, day(), day(20))] == ['Easy']
        assert training_plan.progress(db, 1, training_plan.plan(db, 1, done['plan']))['goals'][0]['days'] == 50


@pytest.mark.parametrize('bad', [
    'I cannot do that', '[]', '{"workouts": []}',
    answer([{'day': day(2), 'sport': 'Swim', 'title': 'x', 'steps': STEADY}]),              # not permitted
    answer([{'day': day(200), 'sport': 'Ride', 'title': 'x', 'steps': STEADY}]),            # after the period
    answer([{'day': day(2), 'sport': 'Ride', 'title': 'x', 'steps': [{'kind': 'work', 'secs': 60, 'target': {'metric': 'power', 'low': 250, 'high': 900}}]}]),
])
def test_a_defective_plan_is_refused_and_not_saved(app, ask, bad):
    done, prompts = ask(bad, bad, what='draft', goal='Ride 100 miles', options=OPTIONS)
    assert done['step'].startswith('The first answer was not correct')         # what the page that waits shows
    assert 'cannot use' in done['error'] and 'plan' not in done and len(prompts) == 2 and 'not correct' in prompts[1]
    with app.app_context():
        assert database.get_db().execute('SELECT (SELECT COUNT(*) FROM TrainingPlan) + (SELECT COUNT(*) FROM PlannedWorkout)').fetchone()[0] == 0


def test_a_corrected_answer_is_used(ask):
    assert 'plan' in ask('nonsense', answer(), what='draft', goal='Ride 100 miles', options=OPTIONS)[0]


def test_revise_replaces_the_draft_and_extend_adds_to_the_active_plan(app, ask):
    first = ask(answer(), what='draft', goal='Ride 100 miles', options=OPTIONS)[0]['plan']
    done, prompts = ask(answer(name='Second'), what='revise', plan=first, words='No runs please')
    assert 'No runs please' in prompts[0] and done['plan'] != first
    with app.app_context():
        db = database.get_db()
        assert [p['name'] for p in training_plan.plans(db, 1)] == ['Second']
        training_plan.use(db, 1, done['plan'])
        db.commit()
    ask(json.dumps({'workouts': [{'day': day(10), 'sport': 'Ride', 'title': 'Next', 'steps': STEADY}]}), what='extend', plan=done['plan'])
    with app.test_request_context('/'):
        assert [w['title'] for w in training_plan.workouts(database.get_db(), 1, day(), day(30))] == ['Easy', 'Next']


# ── A weigh-in ──────────────────────────────────────────────────────────────

def verdict(db, *kgs, unit='kg'):
    from services.weight_trend import compute_trend
    today = tz.today()
    entries = [(today - timedelta(days=len(kgs) - 1 - n), kg) for n, kg in enumerate(kgs)]
    return weighin.verdict(db, 1, entries, compute_trend(entries, end_date=today), unit, today)


def test_a_weigh_in_is_judged_by_the_usual_swing(db):
    usual = [80, 80.4, 79.7, 80.2, 79.8, 80.3, 79.9, 80.1]
    assert 'normal swing' in verdict(db, *usual, 80.7)['headline']
    big = verdict(db, *usual, 83)
    assert big['headline'].startswith('Up 2.9 kg') and 'more than your usual swing' in big['headline']
    assert 'No change' in verdict(db, *usual, 80.1)['headline']
    assert verdict(db) is None and 'first weigh-in' in verdict(db, 80)['headline']


def test_a_reason_goes_the_way_the_weight_did(db):
    for n in range(1, 20):
        db.execute("INSERT INTO FoodLog (riderId, logDate, mealType, foodName, calories, carbs, salt) VALUES (1,?,'dinner','x',2000,200,?)",
                   [day(-n), 14 if n == 1 else 5])
    db.commit()
    usual = [80, 80.4, 79.7, 80.2, 79.8, 80.3, 79.9, 80.1]
    assert any('salt' in r for r in verdict(db, *usual, 80.7)['reasons'])
    assert not any('salt' in r for r in verdict(db, *usual, 79.5)['reasons'])


# ── The pages ───────────────────────────────────────────────────────────────

def test_the_pages_open(client, db):
    training_load.set_threshold(db, 1, 'ftp', 250, day(-10))
    activity(db, 'a', day(-1), watts=250, hr=150)
    wid = workout(db, day(-1), steps=HARD)
    c = client
    for url in ('/training', '/training?month=2026-02', '/training?month=x', '/training/fitness', '/training/fitness?days=0', '/training/plan', '/training/workout/new',
                f'/training/workout/{wid}', f'/training/workout/{wid}/edit', '/recovery'):
        assert c.get(url).status_code == 200, url
    page = c.get('/activities/a').get_data(as_text=True)
    assert 'id="trainingCard"' in page and 'Planned workout' in page
    assert c.get('/training/workout/999').status_code == 404


def test_each_figure_of_the_power_curve_opens_its_ride(client, db):
    activity(db, 'old', day(-200), watts=300)
    activity(db, 'new', day(-5), watts=200)
    page = client.get('/training/fitness').get_data(as_text=True)
    assert re.search(r'<a href="/activities/new" title="[^"]+">200 W</a>', page)
    assert '<td class="num">300 W</td>' in page and '<a href="/activities/old">' in page


def test_the_power_curve_has_no_link_without_a_recent_ride(client, db):
    activity(db, 'old', day(-200), watts=300)
    page = client.get('/training/fitness').get_data(as_text=True)
    assert '<td class="num">—</td>' in page and '<a href="/activities/old">' in page


def test_a_workout_by_hand_from_the_form(client, db):
    c = client
    form = {'day': day(1), 'sport': 'Run', 'title': 'Tempo', 'steps': json.dumps(STEADY)}
    r = c.post('/training/workout/new', data={**form, 'steps': 'x'})
    assert r.status_code == 400 and 'one step or more' in r.get_data(as_text=True)
    url = c.post('/training/workout/new', data=form).headers['Location']
    wid = int(url.rsplit('/', 1)[1])
    assert c.post(f'/training/workout/{wid}/move', data={'day': 'x'}).status_code == 400
    assert c.post(f'/training/workout/{wid}/move', data={'day': day(3)}).json == {'ok': True}
    assert training_plan.get(db, 1, wid)['day'] == day(3)
    c.post(f'/training/workout/{wid}/skip')
    assert one(db, wid)['status'] == 'skipped'
    c.post(f'/training/workout/{wid}/delete')
    assert training_plan.get(db, 1, wid) is None


def test_another_athletes_workout_is_not_there(client, db):
    wid = training_plan.add(db, 2, training_plan.clean_workout({'day': day(), 'sport': 'Ride', 'title': 'Theirs', 'steps': STEADY}))
    db.commit()
    c = client
    assert c.get(f'/training/workout/{wid}').status_code == 404 and c.post(f'/training/workout/{wid}/delete').status_code == 404
    assert 'Theirs' not in c.get('/training').get_data(as_text=True)


def test_the_builder_needs_an_ai_and_an_exact_form(client, db):
    c = client
    good = {'goal': 'Ride 100 miles in June', 'sports': 'Ride', 'days': ['0', '2'], 'hours': '5', 'weeks': '8'}
    text = 'Set up an AI provider in Settings → AI to get a training plan.'
    assert text in c.post('/training/plan', data=good).get_data(as_text=True)
    page = c.get('/training/plan').get_data(as_text=True)
    assert text in page and '<a href="/settings/ai">Open the AI settings</a>' in page
    for change in ({'goal': 'x'}, {'sports': 'Nonsense'}, {'days': []}, {'hours': 'nan'}, {'weeks': '99'}):
        assert c.post('/training/plan', data={**good, **change}).status_code == 400, change
    assert jobs.last(db, training_plan.JOB) is None


def test_training_off_leaves_the_pages_out(client, db):
    features.save(db, 1, ['training'])
    db.commit()
    page = client.get('/training').get_data(as_text=True)
    assert 'trainingCal' not in page and 'href="/training"' not in client.get('/dashboard').get_data(as_text=True)
