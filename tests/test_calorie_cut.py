"""A set amount off the calorie goal from a date (services/goal_model.cut_of): taken off the worked-out goal once, never below the floor, on
its date and not before; and the plan, the saved goal and macros, the daily update, the phone's API and Home Assistant all agreeing. Full app,
throwaway database."""
import io
import json
import sqlite3
from datetime import date, timedelta

import pytest

import database
from services import goal_model, mqtt
from tests.test_migrations import FIXTURES, _migrate
from tests.test_weight_page import _phone, client  # noqa: F401  (88.8 kg yesterday, 88.6 to 89 kg the week before)

TODAY = date(2026, 12, 23)


def day(n):
    return (TODAY + timedelta(days=n)).isoformat()


@pytest.fixture
def web(client, monkeypatch):
    """The Goals form's requests, with a complete profile, on TODAY."""
    clock = {'today': TODAY}
    monkeypatch.setattr(goal_model, '_today', lambda: clock['today'])

    class Web:
        app = client.application

        def on(self, d):
            clock['today'] = date.fromisoformat(d)

        def save(self, **body):
            r = client.post('/nutrition/api/goal-profile', json=body)
            assert r.status_code == 200, r.get_json()
            return r.get_json()

        def plan(self):
            return client.get('/nutrition/api/goal-plan').get_json()['plan']

        def goals(self):
            return client.get('/nutrition/api/goals').get_json()

        def use(self):
            assert client.post('/nutrition/api/goal-plan/apply').status_code == 200

        def daily(self):
            with self.app.app_context():
                return goal_model.auto_update(1)

        def ha(self):
            with self.app.app_context():
                return json.loads(mqtt._history_payloads(1)['nutrition_plan']), mqtt._gather_nutrition(1)

    w = Web()
    w.save(sex='male', birth_date='1985-06-15', height_cm=180, loss_lb_week=0.5, step_goal=8000, ride_kcal_week=3500)
    return w


def test_it_comes_off_the_plan_once_however_often_it_is_used(web):
    before = web.plan()['goal']
    d = web.save(cut_kcal=100, cut_from=day(0))
    assert d['plan']['goal'] == before - 100 and d['plan']['cut']['text'] == 'Your goal decreases by 100 kcal a day, since 23 Dec 2026.'
    for _ in range(3):
        web.use()
        web.save(cut_kcal=100, cut_from=day(0))
        web.daily()
        assert web.plan()['goal'] == web.goals()['cal'] == before - 100


def test_the_deficit_shown_is_the_loss_rates_and_the_macros_follow_the_goal(web):
    without = web.plan()
    pl = web.save(cut_kcal=100)['plan']
    assert pl['deficit'] == without['deficit'] and pl['protein'] == without['protein']
    assert pl['fat'] < without['fat'] and pl['carbs'] < without['carbs']
    assert abs(pl['protein'] * 4 + pl['carbs'] * 4 + pl['fat'] * 9 - pl['goal']) <= 10


def test_a_date_to_come_changes_nothing_until_it_comes(web):
    before = web.plan()['goal']
    web.use()
    cut = web.save(cut_kcal=100, cut_from=day(3), auto=True)['plan']['cut']
    assert not cut['active'] and cut['goal'] == before - 100
    assert cut['text'] == f'From 26 Dec 2026, your goal decreases by 100 kcal a day, for a goal of {before - 100:,}.'
    assert web.plan()['goal'] == web.goals()['cal'] == before
    for n in (1, 2):
        web.on(day(n))
        assert web.daily() is None and web.goals()['cal'] == before
    web.on(day(3))
    assert web.daily()['goal'] == before - 100
    assert web.goals()['cal'] == web.plan()['goal'] == before - 100
    web.on(day(4))
    assert web.daily() is None and web.goals()['cal'] == before - 100


def test_a_small_one_still_starts_on_its_date_and_is_not_missed_when_the_server_was_off(web):
    """10 kcal is under the 20 the daily update otherwise waits for."""
    before = web.plan()['goal']
    web.use()
    web.save(cut_kcal=10, cut_from=day(2), auto=True)
    web.daily()                                                             # today's check, then nothing until after the date
    web.on(day(5))
    assert web.daily()['goal'] == web.goals()['cal'] == before - 10


def test_with_automatic_updates_a_change_shows_at_once_and_so_does_clearing_it(web):
    before = web.plan()['goal']
    web.use()
    d = web.save(cut_kcal=100, auto=True)
    assert d['applied'] and d['profile']['cut']['from'] == day(0) and web.goals()['cal'] == before - 100
    assert web.save(cut_kcal=150, cut_from=day(0), auto=True)['applied'] and web.goals()['cal'] == before - 150
    assert not web.save(cut_kcal=150, cut_from=day(0), auto=True)['applied']
    d = web.save(cut_kcal='', cut_from=day(0), auto=True)
    assert d['applied'] and d['plan']['cut'] is None and web.goals()['cal'] == before == web.plan()['goal']
    with web.app.app_context():
        assert tuple(database.query_db('SELECT calGoalTrim, calGoalTrimFrom FROM Settings', one=True)) == (None, None)


def test_a_goal_set_by_hand_is_left_alone(web, client):
    """Never cut: only Use these goals, or the daily update when it's on (as before there were cuts), puts the worked-out goal in its place."""
    client.post('/nutrition/api/goals', json={'cal': 2345, 'protein': 150})
    d = web.save(cut_kcal=100)
    assert not d['applied'] and web.daily() is None and web.goals()['cal'] == 2345
    web.save(cut_kcal=0)
    d = web.save(cut_kcal=100, cut_from=day(9), auto=True)                  # not in force yet, so nothing to show at once either
    assert not d['applied'] and web.goals()['cal'] == 2345
    assert 'do not update automatically' in web.save(cut_kcal=100, cut_from=day(9))['plan']['cut']['text']


def test_the_floor_holds_and_says_how_much_of_the_cut_is_left(web):
    pl = web.plan()
    room = pl['tdee'] - pl['deficit'] - pl['floor']
    assert room > 50 and not pl['floored']
    d = web.save(cut_kcal=1000)['plan']
    assert d['floored'] and d['cut']['limited'] and abs(d['cut']['taken'] - room) <= 1 and abs(d['goal'] - d['floor']) <= 5
    assert d['cut']['text'] == (f"Your goal decreases by only {d['cut']['taken']} of the 1,000 kcal a day, because the minimum goal is {d['floor']:,} "
                                'kcal (1.1 × BMR).')
    web.save(loss_lb_week=2.5)                                              # at the floor before the cut
    d = web.save(cut_kcal=100)['plan']
    assert d['cut']['taken'] == 0 and d['cut']['text'].startswith('Your goal does not decrease by the 100 kcal a day, because the minimum goal is')
    future = web.save(cut_kcal=100, cut_from=day(5), auto=True)['plan']
    assert future['floored'] and future['cut']['text'].startswith('From 28 Dec 2026, your goal does not decrease by the 100 kcal')


def test_home_assistant_and_the_phone_say_the_same(web, client, monkeypatch):
    web.save(cut_kcal=100)
    web.use()
    pl, saved = web.plan(), web.goals()
    status, now = web.ha()
    assert status['plan_goal'] == status['saved_goal'] == now['cal_goal'] == saved['cal'] == pl['goal']
    assert (status['protein'], status['carbs'], status['fat']) == (now['protein_goal'], now['carbs_goal'], now['fat_goal']) == (pl['protein'], pl['carbs'], pl['fat'])
    assert status['cut'] == pl['cut'] and status['floored'] == pl['floored']
    assert status['next_down'][0]['goal'] <= saved['cal'] - goal_model.APPLY_DRIFT       # the next change is worked out with the cut in too
    assert status['next_down'][0]['goal'] >= saved['cal'] - 2 * goal_model.APPLY_DRIFT
    phone = client.get('/api/v1/sync/nutrition', headers=_phone(client, monkeypatch)).get_json()
    assert phone['goals'] == saved
    assert client.get('/nutrition/api/profile').get_json()['plan'] == pl
    assert client.get(f'/nutrition/api/day/{date.today().isoformat()}').get_json()['goals']['cal'] == saved['cal']


@pytest.mark.parametrize('body', [{'cut_kcal': -50}, {'cut_kcal': 1001}, {'cut_kcal': 'x'}, {'cut_kcal': 'nan'}, {'cut_kcal': 100, 'cut_from': '2026-02-30'}])
def test_what_cannot_be_taken_off_is_refused(web, client, body):
    web.save(cut_kcal=100)
    assert client.post('/nutrition/api/goal-profile', json=body).status_code == 400
    assert web.plan()['cut']['kcal'] == 100


def test_a_form_that_does_not_send_it_leaves_it_alone(web):
    web.save(cut_kcal=100, cut_from=day(2))
    assert web.save(step_goal=9000)['profile']['cut'] == {'kcal': 100, 'from': day(2), 'active': False}     # Settings' profile card


def _upstream(path, trim, start):
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_upstream_0.9.1.sql').read_text(encoding='utf-8'))
    conn.execute('INSERT INTO Settings (id, calGoalTrim, calGoalTrimFrom) VALUES (1, ?, ?)', [trim, start])
    conn.commit()
    conn.close()
    _migrate(path)
    conn = sqlite3.connect(path)
    row = conn.execute('SELECT calGoalTrim, calGoalTrimFrom FROM Settings').fetchone()
    conn.close()
    return row


@pytest.mark.parametrize('trim, start, want', [(150, '2026-11-01', (150, '2026-11-01')), (150, None, (150, None)), (150, '', (150, '')),
                                               (0, '2026-11-01', (None, None)), (5000, None, (None, None)), (100, 'soon', (None, None))])
def test_upstreams_trim_comes_over(tmp_path, trim, start, want):
    assert _upstream(tmp_path / 'old.db', trim, start) == want


def test_one_from_upstream_with_no_date_counts_and_stays_undated(web):
    before = web.plan()['goal']
    with web.app.app_context():
        db = database.get_db()
        db.execute('UPDATE Settings SET calGoalTrim=150')
        db.commit()
    pl = web.plan()
    assert pl['goal'] == before - 150 and pl['cut']['text'] == 'Your goal decreases by 150 kcal a day.'
    assert web.save(cut_kcal=150, cut_from='')['profile']['cut'] == {'kcal': 150, 'from': None, 'active': True}


def test_a_backup_brings_both_back(web, client, backup_zip):
    """The cut and the dated weight target, through a backup and a restore over other values."""
    target = {'unit': 'kg', 'kg': 82.5, 'date': '2027-03-01', 'label': 'Spring'}
    web.save(cut_kcal=100, cut_from=day(9))
    client.post('/nutrition/api/weight/target', json=target)
    zipped = backup_zip(client).data
    pl = web.plan()
    web.save(cut_kcal=0)
    client.delete('/nutrition/api/weight/target')
    r = client.post('/settings/backup/import', data={'backup': (io.BytesIO(zipped), 'headwind-backup.zip')}, content_type='multipart/form-data')
    assert r.status_code == 302
    assert web.plan() == pl and pl['cut']['from'] == day(9)
    t = client.get('/nutrition/api/weight/graph').get_json()['target']
    assert (t['kg'], t['date'], t['label']) == (82.5, '2027-03-01', 'Spring')
