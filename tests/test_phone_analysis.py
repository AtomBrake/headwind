"""The AI coach's analysis written from the phone apps: POST /api/v1/activities/<id>/analysis (api 25), as the web page's button (routes/kudos.py)."""
import pytest

import database
from services import ai, auto_analyse, jobs
from tests.test_phone_sport_bike import phone  # noqa: F401  (a fixture)


@pytest.fixture
def ask(phone, monkeypatch):  # noqa: F811
    with phone.application.app_context():
        d = database.get_db()
        d.executemany("INSERT INTO Activity (id, name, sportType, riderId, startDateLocal, distance, movingTime) VALUES (?, ?, 'Ride', ?, '2026-02-01T09:00:00', 5000, 900)",
                      [('mine', 'Mine', 1), ('sams', "Sam's", 2)])
        d.execute("UPDATE Settings SET coachPersonality='yoda' WHERE id=1")
        d.commit()

    def go(path, method='GET', **kw):
        return phone.open(f'/api/v1/{path}', method=method, headers=phone.H, **kw)
    go.app = phone.application
    go.calls = []

    def chat(messages, system=None, **kw):
        go.calls.append(messages)
        return f'Good climb.\n\nText {len(go.calls)}.'
    go.chat = chat
    monkeypatch.setattr('services.ai.get_chat', lambda: go.chat)
    return go


def test_written_and_written_again(ask):
    assert ask('activities/mine').get_json()['kudos'] is None
    assert ask('activities/mine/analysis', 'POST', json={}).get_json() == {'kudos': 'Good climb.\n\nText 1.'}
    assert ask('activities/mine/analysis', 'POST').get_json() == {'kudos': 'Good climb.\n\nText 2.'}
    now = ask('activities/mine').get_json()
    assert now['kudos'] == 'Good climb.\n\nText 2.' and now['analysing'] is False
    with ask.app.app_context():                             # the personality last chosen on the web stays as it was
        assert database.get_db().execute('SELECT coachPersonality FROM Settings').fetchone()[0] == 'yoda'


def test_only_your_own(ask):
    assert ask('activities/sams/analysis', 'POST').status_code == 404 and ask('activities/none/analysis', 'POST').status_code == 404
    assert not ask.calls


def test_what_goes_wrong_is_said_and_the_text_stays(ask, monkeypatch):
    ask('activities/mine/analysis', 'POST')

    def broken(*a, **kw):
        raise RuntimeError('sk-secret')
    ask.chat = broken
    r = ask('activities/mine/analysis', 'POST')
    assert r.status_code == 500 and 'sk-secret' not in r.get_data(as_text=True)
    ask.chat = None                                         # no provider set up
    r = ask('activities/mine/analysis', 'POST')
    with ask.app.app_context():
        assert r.status_code == 400 and r.get_json()['error'] == ai.missing_key_message('to enable AI coaching')
    assert ask('activities/mine').get_json()['kudos'] == 'Good climb.\n\nText 1.'


def test_not_while_a_new_activitys_is_on_its_way(ask):
    with ask.app.app_context():
        d = database.get_db()
        jobs.enqueue(d, auto_analyse.KIND, {'ride': 'mine'}, once=False)
        d.commit()
    assert ask('activities/mine').get_json()['analysing'] is True
    assert ask('activities/mine/analysis', 'POST').status_code == 409 and not ask.calls


def test_refused_with_the_coach_off(ask):
    from services import features
    with ask.app.app_context():
        d = database.get_db()
        features.save(d, 1, {'coach'})
        d.commit()
    r = ask('activities/mine/analysis', 'POST')
    assert r.status_code == 403 and r.get_json()['feature_off'] == 'coach' and not ask.calls
