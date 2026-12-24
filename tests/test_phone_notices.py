"""The phone API's notices and news (api 16; services/notices.for_phone): the web's words, order, switches and put-away rules, from a device
token. Full app, throwaway DB."""
import re

import pytest

import database
from services import checks, device_auth, features, news, notices, whose
from tests.test_notices import EVERY, _add, _bar, _list, _not_now, _people, _sql, every  # noqa: F401  (every: a fixture)
from tests.test_request_cost import app, client  # noqa: F401  (fixtures)


@pytest.fixture
def phone(app):  # noqa: F811
    """get(path) and post(path, json), signed in with a token alone."""
    with app.app_context():
        token, _ = device_auth.create('iPhone')
    c = app.test_client()

    class Phone:
        headers = {'Authorization': f'Bearer {token}'}

        def get(self, path='notices'):
            return c.get(f'/api/v1/{path}', headers=self.headers)

        def post(self, path, body=None):
            return c.post(f'/api/v1/{path}', json=body, headers=self.headers)

        def keys(self):
            return [n['key'] for n in self.get().get_json()['notices'] if not n['hidden']]

        def away(self, key):
            n = next(n for n in self.get().get_json()['notices'] if n['key'] == key)
            return self.post('notices/away', {'key': key, 'mark': n['away']['mark']}).get_json()
    return Phone()


def _news(app, title, page='/goals', at="datetime('now')", kind='goal'):  # noqa: F811
    _sql(app, f"INSERT INTO News (kind, title, body, page, at) VALUES (?, ?, 'Words.', ?, {at})", [kind, title, page])


def test_the_dashboards_list_in_its_words_and_order(phone, client, every):  # noqa: F811
    assert phone.get('ping').get_json()['api'] >= 16
    got = phone.get().get_json()
    assert [n['key'] for n in got['notices']] == EVERY == [k for k, _ in _list(client)]
    assert got['count'] == len(EVERY) == len(_bar(client))
    page = client.get('/dashboard').get_data(as_text=True)
    said = [' '.join(re.sub(r'<[^>]+>', '', t).split()) for t in re.findall(r'<span class="notice-text">(.*?)<span class="hint">', page, re.S)]
    import html
    assert [html.unescape(t) for t in said] == [n['text'] for n in got['notices']]
    for n in got['notices']:
        assert '<' not in n['text'].replace('S<b>x', '') and '&' not in n['hint'].replace(' && ', '')       # the web's markup is out, a name's own stays
        assert n['action']['label'] and n['action']['url'].startswith('https://' if n['action']['external'] else '/')
    by = {n['key']: n for n in got['notices']}
    assert by['update']['text'] == 'Headwind 1.0.0-beta.6 is available. You have 1.0.0-beta.5.'
    assert 'docker compose pull && docker compose up -d' in by['update']['hint']
    assert by['invitation']['text'] == 'Sam invites you to S<b>x.'
    assert by['check:uplift']['action'] == {'url': '/activities?check=uplift', 'label': 'Check them', 'external': False}
    assert (by['news']['away']['label'], by['gear']['away']['label']) == ('Dismiss', 'Not now')


def test_needs_a_token_and_an_athlete(phone, app, monkeypatch):  # noqa: F811
    c = app.test_client()
    for r in (c.get('/api/v1/notices'), c.get('/api/v1/notices', headers={'Authorization': 'Bearer hw_no'}),
              c.post('/api/v1/notices/away', json={'key': 'gear', 'mark': '1'}), c.post('/api/v1/news/1/open')):
        assert r.status_code == 401
    assert phone.get().get_json() == {'count': 0, 'notices': [], 'news': []}
    monkeypatch.setattr(whose, 'rider', lambda: None)
    assert phone.get().status_code == 409


def test_not_now_is_the_webs(phone, client, app):  # noqa: F811
    _add(app, 3)
    got = phone.away('check:uplift')
    assert got['count'] == 0 and [(n['key'], n['hidden']) for n in got['notices']] == [('check:uplift', True)]
    assert _bar(client) == [] and _list(client) == [('check:uplift', True)]        # put away on the web too
    _add(app, 1, prefix='new')
    assert phone.keys() == ['check:uplift'] == _bar(client)                        # one more brings it back
    _not_now(client, 'check:uplift', 4)
    assert phone.keys() == [] and phone.get().get_json()['notices'][0]['hidden']   # and the web's Not now counts here


def test_one_that_arrived_since_the_list_was_read_brings_it_back(phone, app):  # noqa: F811
    _add(app, 2)
    mark = phone.get().get_json()['notices'][0]['away']['mark']
    _add(app, 1, prefix='new')
    assert phone.post('notices/away', {'key': 'check:uplift', 'mark': mark}).get_json()['count'] == 1


def test_every_one_can_be_put_away(phone, every):  # noqa: F811
    for key in EVERY:
        assert key not in [n['key'] for n in phone.away(key)['notices'] if not n['hidden']], key
    left = phone.get().get_json()
    assert left['count'] == 0
    assert [n['key'] for n in left['notices']] == [k for k in EVERY if k not in ('news', 'update')]       # those two go from the dashboard as well


def test_a_mark_that_isnt_one(phone, app):  # noqa: F811
    _add(app, 1)
    _news(app, 'One')
    for body in (None, {}, [], {'key': 'check:uplift'}, {'key': 'check:uplift', 'mark': 'x'}, {'key': 'news'}, {'key': 'news', 'mark': 'x'}, {'mark': '1'}, {'key': 'update'}):
        r = phone.post('notices/away', body)
        assert r.status_code == (200 if body == {'mark': '1'} else 400), body         # no such notice: nothing to put away, and the list
    assert phone.keys() == ['news', 'check:uplift']


def test_the_news(phone, client, app):  # noqa: F811
    _news(app, 'Too old', at="datetime('now', '-91 days')")
    _news(app, 'Old', at="datetime('now', '-8 days')")
    _news(app, 'Goal reached')
    _news(app, 'Sam overtook you', page='/challenges/3', kind='challenge')
    got = phone.get().get_json()
    assert [(n['title'], n['kind'], n['seen']) for n in got['news']] == [('Sam overtook you', 'challenge', False), ('Goal reached', 'goal', False), ('Old', 'goal', False)]
    assert got['notices'][0]['text'] == 'Sam overtook you, and 1 more' and got['notices'][0]['count'] == 2
    assert phone.get().get_json()['news'] == got['news']                           # reading the list marks nothing seen

    first, second = (n['id'] for n in got['news'][:2])
    assert phone.post(f'news/{first}/open').get_json() == {'url': '/challenges'}    # one that's gone: the Challenges page, as on the web
    assert phone.post(f'news/{second}/open').get_json() == {'url': '/goals'}
    assert phone.post('news/999/open').status_code == 404
    assert [n['seen'] for n in phone.get().get_json()['news']] == [True, True, False]
    assert phone.keys() == [] == _bar(client)


def test_dismiss_leaves_news_that_came_since(phone, app):  # noqa: F811
    _news(app, 'One')
    mark = phone.get().get_json()['notices'][0]['away']['mark']
    _news(app, 'Two')
    got = phone.post('notices/away', {'key': 'news', 'mark': mark}).get_json()
    assert [n['text'] for n in got['notices']] == ['Two'] and [n['seen'] for n in got['news']] == [False, True]


def test_the_feature_switches(phone, app):  # noqa: F811
    _people(app)
    assert phone.keys() == ['link', 'suggestion', 'invitation']
    with app.app_context():
        features.save(database.get_db(), 1, ['challenges'])
        database.get_db().commit()
    assert phone.keys() == ['link']


def test_a_source_that_fails_is_left_out(phone, app, monkeypatch):  # noqa: F811
    _add(app, 1)
    _news(app, 'One')
    monkeypatch.setattr(news, 'unseen', lambda raw: 1 / 0)
    assert phone.keys() == ['check:uplift']


def test_counts_what_its_refresh_found(phone, app, monkeypatch):  # noqa: F811
    """As the dashboard's: the bar never refreshes, so someone who only uses the app would have old counts of two kinds."""
    monkeypatch.setattr(checks, 'refresh', lambda db, rid=None: (db.execute(
        "INSERT INTO Activity (id, name, riderId, sportType, startDateLocal) VALUES ('m', 'x', 1, 'Ride', '2026-05-01T08:00:00')"),
        db.execute("INSERT INTO ActivityCheck (activityId, kind, status, version) VALUES ('m', 'uplift', 'open', 1)"), db.commit()) and None)
    assert phone.keys() == ['check:uplift']


def test_put_away_has_a_line_for_each_source_with_its_own(app, client, every):  # noqa: F811
    with app.test_request_context():
        from flask import session
        session['logged_in'] = True
        assert {n['key'] for n in notices.current() if n['put_away']} == set(notices.PUT_AWAY)
