"""The dated target on the weight graph (services/weight_target.py): its units, its dates against the graph's, editing and removing it, the
phone's copy of it, and upstream's own brought over. Full app, throwaway database."""
import sqlite3
from datetime import date, timedelta

import pytest

import database
from services import features, weight_target
from services.weight_trend import stone_lb_to_kg
from tests.test_migrations import FIXTURES, _migrate
from tests.test_weight_page import _phone, client  # noqa: F401  (weigh-ins 40, 10, 5, 3 and 1 days ago, 90 to 88.8 kg)

URL = '/nutrition/api/weight/target'


def day(n):
    return (date.today() + timedelta(days=n)).isoformat()


def target(client, query='period=M'):
    return client.get(f'/nutrition/api/weight/graph?{query}').get_json()['target']


def test_set_edit_and_remove(client):
    assert target(client) is None
    assert client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(20), 'label': '  Christmas \n party '}).status_code == 200
    t = target(client)
    assert (t['kg'], t['date'], t['label'], t['daysLeft']) == (85, day(20), 'Christmas party', 20)
    assert t['diffKg'] == pytest.approx(t['trendKg'] - 85, abs=0.01) and t['diffKg'] > 0

    client.post(URL, json={'unit': 'kg', 'kg': '84.5', 'date': day(30), 'label': ''})                       # an edit replaces it whole
    t = target(client)
    assert (t['kg'], t['date'], t['label']) == (84.5, day(30), None)

    assert client.delete(URL).status_code == 200
    assert target(client) is None
    assert client.delete(URL).status_code == 200                                                            # nothing left to remove


def test_stone_and_lb_come_back_as_typed(client):
    client.post(URL, json={'stone': 13, 'lb': 5.5, 'date': day(20)})
    lb = target(client)['kg'] * 2.2046226218488
    assert (int(lb // 14), round(lb % 14, 1)) == (13, 5.5)
    client.post(URL, json={'stone': '13', 'lb': '', 'date': day(20)})
    assert target(client)['kg'] == pytest.approx(stone_lb_to_kg(13, 0), abs=0.001)


@pytest.mark.parametrize('body', [
    {'unit': 'kg', 'date': '2027-01-01'}, {'unit': 'kg', 'kg': 'x', 'date': '2027-01-01'}, {'unit': 'kg', 'kg': 'nan', 'date': '2027-01-01'},
    {'unit': 'kg', 'kg': 5, 'date': '2027-01-01'}, {'stone': 60, 'date': '2027-01-01'}, {'stone': 'x', 'date': '2027-01-01'}, {'date': '2027-01-01'},
    {'unit': 'kg', 'kg': 80}, {'unit': 'kg', 'kg': 80, 'date': '2027-02-30'}, {'unit': 'kg', 'kg': 80, 'date': '0026-12-25'},
])
def test_what_cannot_be_a_target_is_refused_and_leaves_the_one_there_is(client, body):
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(20)})
    r = client.post(URL, json=body)
    assert r.status_code == 400 and r.get_json()['error'].endswith('.')
    assert target(client)['kg'] == 85


def test_a_past_date_is_held_against_the_trend_on_that_day(client):
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(-5)})
    trend = {p['date']: p['kg'] for p in client.get('/nutrition/api/weight/graph?period=M').get_json()['trend']}
    t = target(client)
    assert t['daysLeft'] == -5 and t['trendKg'] == trend[day(-5)] != trend[day(0)]
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(-400)})                                      # before the first weigh-in
    t = target(client)
    assert t['daysLeft'] == -400 and t['trendKg'] is None and t['diffKg'] is None


def test_a_date_beyond_the_graph_and_any_period_get_the_same_target(client):
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(900)})
    assert target(client) == target(client, 'period=W') == target(client, 'period=ALL') == target(client, f'period=M&end={day(-300)}')
    assert target(client)['daysLeft'] == 900


def test_a_target_above_the_trend_and_today_as_the_date(client):
    client.post(URL, json={'unit': 'kg', 'kg': 95, 'date': day(0)})
    t = target(client)
    assert t['daysLeft'] == 0 and t['diffKg'] < 0


def test_without_weigh_ins_the_target_still_shows(client):
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(20)})
    with client.application.app_context():
        db = database.get_db()
        db.execute('DELETE FROM WeightLog')
        db.commit()
    t = target(client)
    assert t['kg'] == 85 and t['trendKg'] is None


def test_it_is_apart_from_the_goal_weight_and_the_other_settings(client):
    client.post('/nutrition/api/weight/settings', json={'unit': 'kg', 'goalWeightKg': 80})
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(20)})
    client.post('/nutrition/api/weight/settings', json={'unit': 'stlb', 'goalWeightKg': 81})
    assert target(client)['kg'] == 85
    client.delete(URL)
    assert client.get('/nutrition/api/weight/settings').get_json()['goalWeightKg'] == 81


def test_the_phone_gets_it_and_the_weight_switch_covers_it(client, monkeypatch):
    client.post(URL, json={'unit': 'kg', 'kg': 85, 'date': day(20), 'label': 'Race'})
    h = _phone(client, monkeypatch)
    assert client.get('/api/v1/weight', headers=h).get_json()['target'] == target(client)
    client.post('/settings/features', data={'on': [n for n in features.NAMES if n != 'weight']})
    client.delete(URL)
    client.post('/settings/features', data={'on': list(features.NAMES)})
    assert target(client)['label'] == 'Race'


@pytest.mark.parametrize('lb, day_, label, want', [
    (165.0, '2026-12-25', 'Christmas', (165 / 2.2046226218488, '2026-12-25', 'Christmas')),
    (165.0, None, 'Christmas', (None, None, None)),                                                         # no date: not a target there either
    (3.0, '2026-12-25', None, (None, None, None)),
])
def test_upstreams_dated_target_comes_over_in_kg(tmp_path, lb, day_, label, want):
    path = tmp_path / 'old.db'
    conn = sqlite3.connect(path)
    conn.executescript((FIXTURES / 'schema_upstream_0.9.1.sql').read_text(encoding='utf-8'))
    conn.execute('INSERT INTO Settings (id, milestoneLb, milestoneDate, milestoneLabel) VALUES (1, ?, ?, ?)', [lb, day_, label])
    conn.commit()
    conn.close()
    _migrate(path)
    conn = sqlite3.connect(path)
    get = lambda: conn.execute('SELECT weightTargetKg, weightTargetDate, weightTargetLabel FROM Settings').fetchone()
    assert get() == (pytest.approx(want[0]) if want[0] else None, *want[1:])
    conn.execute('UPDATE Settings SET weightTargetKg=NULL, weightTargetDate=NULL, weightTargetLabel=NULL')
    weight_target.ensure_schema(conn)                                                                       # once: a removed one stays removed
    assert get() == (None, None, None)
    conn.close()
