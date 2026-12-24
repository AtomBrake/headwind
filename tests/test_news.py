"""News (services/news.py, routes/news.py): each thing that happened kept once, whether or not ntfy or Home Assistant is set up, and sent as
it always was; seen when opened or dismissed; off the bar's value after 7 days, off the News page and deleted after 90. Throwaway DBs."""
import re
import sqlite3
from datetime import date

import pytest

import database
from services import challenge_invites, features, goal_news, goals, mqtt, news, notify, segment_race, suggestions
from tests.test_challenges import start
from tests.test_goals import client, on, pair, ride, sync      # noqa: F401  (fixtures)


def kept(app):
    return on(app, lambda d: [tuple(r) for r in d.execute('SELECT kind, title, page FROM News ORDER BY id')])


def add(db, title='Something', days=0, page='/goals', kind='goal'):
    db.execute("INSERT INTO News (kind, title, body, page, at) VALUES (?,?,'Words.',?,datetime('now', ?))", [kind, title, page, f'-{days} days'])
    db.commit()
    return db.execute('SELECT MAX(id) FROM News').fetchone()[0]


def bar(db):
    r = db.execute(news.UNSEEN_SQL).fetchone()
    return news.unseen(r[0] if r else None)


@pytest.fixture
def sent(monkeypatch):
    """What goes out: ('ntfy', title, body, url) and ('ha', title, body, page, rider, kind)."""
    out = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: out.append(('ntfy', title, body, url)))
    monkeypatch.setattr(mqtt, 'push_news', lambda *a: out.append(('ha', *a)))
    monkeypatch.setattr('services.external_url.get', lambda: 'https://h.example')
    return out


def _reach_a_goal(app):
    on(app, lambda d: goals.add_goal(d, 1, 'count', 'year', 'ride', '1'))
    on(app, lambda d: goal_news.check_goals(d, today=date(2026, 10, 19)))
    on(app, lambda d: ride(d, 'a', '2026-10-20'))
    for _ in range(2):
        on(app, lambda d: goal_news.check_goals(d, today=date(2026, 10, 20)))


GOAL = 'Goal reached: 1 activity (rides) a year'


# ── Kept, and sent as before ──────────────────────────────────────

def test_a_goal_is_kept_once_with_nothing_set_up(pair):
    tom, _ = pair
    _reach_a_goal(tom)
    assert kept(tom) == [('goal', GOAL, '/goals')]


def test_a_goal_is_sent_as_before(pair, sent):
    tom, _ = pair
    _reach_a_goal(tom)
    body = sent[0][2]
    assert body.startswith('1 activity of 1 activity')
    assert sent == [('ntfy', GOAL, body, 'https://h.example/goals'), ('ha', GOAL, body, '/goals', 1, 'goal')]


def test_with_goals_off_nothing_is_kept_or_sent(pair, sent, monkeypatch):
    tom, _ = pair
    monkeypatch.setattr(features, 'off', lambda rid: {'goals'})
    _reach_a_goal(tom)
    assert kept(tom) == [] and sent == []


def test_a_friend_overtaking_is_kept_once(pair, sent):
    from services import challenges
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', dist=10000))
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', dist=5000))
    assert start(tom, metric='distance', sport='ride', startDate='2026-01-01', endDate='2027-12-31', name='Miles') is None
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, d.execute('SELECT id FROM Challenge').fetchone()[0], True))
    sync(tom)
    assert kept(tom) == []
    on(alex, lambda d: ride(d, 'a2', '2026-10-07', dist=20000))
    sync(tom)
    sync(tom)
    assert kept(tom) == [('challenge', 'Miles: Alex overtook you', '/challenges')]
    assert [(s[0], s[1]) for s in sent] == [('ntfy', 'Miles: Alex overtook you'), ('ha', 'Miles: Alex overtook you')]
    assert sent[1][3:] == ('/challenges', 1, 'challenge')


def _new_leader(app, monkeypatch):
    """A race whose one segment has just gone from Alex to Tom, as notify_leaders reads it."""
    lead = {'rider_id': 1, 'secs': 75, 'me': True, 'name': 'Tom'}
    monkeypatch.setattr(segment_race, 'boards', lambda *a: {'segments': [{'leader': lead, 'leader_was': (2, 80), 'position': 0, 'name': 'Hill'}]})

    def go(d):
        d.execute("INSERT INTO Challenge (id, uid, riderId, name, metric, joined, dismissed, startDate, endDate) "
                  "VALUES (4, 'abcdef0123', 1, 'Hills', 'segments', 1, 0, '2026-01-01', '2999-01-01')")
        assert segment_race.notify_leaders(d) == ['Hills: Tom took Hill']
    on(app, go)


RACE_SENT = [('ntfy', 'Hills: you took Hill', '1:15, the fastest on Hill now.', 'https://h.example/challenges/4')]


def test_a_races_new_leader_is_kept_and_goes_to_ntfy_alone(pair, sent, monkeypatch):
    tom, _ = pair
    _new_leader(tom, monkeypatch)
    assert kept(tom) == [('race', 'Hills: you took Hill', '/challenges/4')] and sent == RACE_SENT


def test_a_race_with_challenges_off_is_sent_as_before_but_not_kept(pair, sent, monkeypatch):
    tom, _ = pair
    monkeypatch.setattr(features, 'off', lambda rid: {'challenges'})
    _new_leader(tom, monkeypatch)
    assert kept(tom) == [] and sent == RACE_SENT


def test_what_waits_for_an_answer_is_sent_and_not_kept(pair, sent):
    """goal_news._send, which invitations, link requests and suggestions use, keeps nothing."""
    tom, _ = pair
    on(tom, lambda d: goal_news._send('Sam invites you to Miles', 'Alex started it.', '/challenges', 1, 'challenge'))
    assert [s[0] for s in sent] == ['ntfy', 'ha'] and kept(tom) == []
    for mod in (challenge_invites, suggestions):
        with open(mod.__file__, encoding='utf-8') as f:
            text = f.read()
        assert 'goal_news._send(' in text and 'news.tell(' not in text


def test_a_leftover_athletes_news_isnt_kept(pair, sent):
    tom, _ = pair
    on(tom, lambda d: news.tell(d, 'race', 'T', 'B', '/challenges/1', 9))
    assert kept(tom) == [] and len(sent) == 1


def test_news_that_cant_be_kept_is_still_sent(pair, sent):
    tom, _ = pair
    on(tom, lambda d: d.execute('DROP TABLE News'))
    on(tom, lambda d: news.tell(d, 'goal', 'T', 'B', '/goals', 1))
    assert [s[0] for s in sent] == ['ntfy', 'ha']


# ── Seen, and how long it lasts ───────────────────────────────────

def test_the_bars_value_is_the_newest_unseen_and_how_many(pair):
    tom, _ = pair
    assert on(tom, bar) is None
    on(tom, lambda d: (add(d, 'Old', 8), add(d, 'One', 6), add(d, 'Two "quoted"', page='/challenges/3', kind='race')))
    b = on(tom, bar)
    assert b == {'id': 3, 'kind': 'race', 'title': 'Two "quoted"', 'body': 'Words.', 'count': 2}
    on(tom, lambda d: d.execute("UPDATE News SET seenAt=datetime('now') WHERE id=3"))
    b = on(tom, bar)
    assert (b['title'], b['count']) == ('One', 1)
    on(tom, lambda d: d.execute("UPDATE News SET at=datetime('now', '-7 days') WHERE id=2"))
    assert on(tom, bar) is None


def test_opening_an_item_marks_it_seen_and_goes_to_its_page(client):
    app = client.application
    first, second = on(app, lambda d: (add(d, 'First'), add(d, 'Second')))
    client.get('/news')
    assert on(app, bar)['count'] == 2                                  # looking at the list isn't seeing them
    r = client.get(f'/news/{first}')
    assert r.status_code == 302 and r.headers['Location'] == '/goals'
    assert (on(app, bar)['id'], on(app, bar)['count']) == (second, 1)
    assert client.get('/news/999').status_code == 404
    page = client.get('/news').get_data(as_text=True)
    assert 'First' in page and 'Second' in page and page.count('>New<') == 1


def test_news_of_a_challenge_thats_gone_opens_the_challenges_page(client):
    app = client.application
    nid = on(app, lambda d: add(d, page='/challenges/3', kind='race'))
    assert client.get(f'/news/{nid}').headers['Location'] == '/challenges'
    on(app, lambda d: d.execute("INSERT INTO Challenge (id, uid, riderId, name, metric, joined, dismissed) VALUES (3, 'abcdef0123', 1, 'R', 'trail', 1, 0)"))
    assert client.get(f'/news/{nid}').headers['Location'] == '/challenges/3'


def test_dismiss_marks_all_the_page_showed(client):
    app = client.application
    on(app, lambda d: (add(d, 'First'), add(d, 'Second')))
    assert 'name="upto" value="2"' in client.get('/news').get_data(as_text=True)
    on(app, lambda d: add(d, 'Came since'))
    r = client.post('/news/dismiss', data={'upto': '2'})
    assert r.status_code == 302 and r.headers['Location'] == '/news'
    assert (on(app, bar)['title'], on(app, bar)['count']) == ('Came since', 1)
    assert client.post('/news/dismiss', data={'next': '//evil.example'}).headers['Location'] == '/news'
    assert on(app, bar) is None
    assert client.post('/news/dismiss', data={'next': '/gear/'}).headers['Location'] == '/gear/'
    page = client.get('/news').get_data(as_text=True)
    assert 'Came since' in page and 'news/dismiss' not in page          # still listed, nothing left to dismiss


def _bar_html(client, url='/settings/'):
    html = client.get(url).get_data(as_text=True)
    m = re.search(r'<section class="notices notices-bar.*?</section>', html, re.S)
    return m.group(0) if m else ''


def test_the_bars_line(client):
    app = client.application
    assert _bar_html(client) == ''
    first = on(app, lambda d: add(d, '<i>First</i>'))
    line = _bar_html(client)
    assert 'notices-news' in line and '&lt;i&gt;First&lt;/i&gt;' in line and f'href="/news/{first}"' in line and 'Words.' in line
    assert 'Dismiss' in line and 'Not now' not in line and 'action="/news/dismiss"' in line
    second = on(app, lambda d: add(d, 'Second'))
    line = _bar_html(client)
    assert 'Second, and 1 more' in line and 'href="/news"' in line and f'name="upto" value="{second}"' in line
    assert _bar_html(client, '/news') == ''                            # its own page
    client.get(f'/news/{second}')
    assert f'href="/news/{first}"' in _bar_html(client)                 # one left, by its own link
    client.post('/news/dismiss', data={'upto': first, 'next': '/settings/?'})
    assert _bar_html(client) == ''


def test_the_dashboard_lists_it_and_links_to_the_news_page(client):
    app = client.application
    assert 'href="/news"' not in client.get('/dashboard').get_data(as_text=True)        # nothing on it yet
    nid = on(app, lambda d: add(d, 'First'))
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'data-key="news"' in html and f'href="/news/{nid}"' in html and html.count('href="/news"') == 1
    client.post('/news/dismiss')
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'data-key="news"' not in html and html.count('href="/news"') == 1            # seen: still a way to the page


def test_the_page_has_90_days_newest_first(client):
    app = client.application
    assert 'No news yet' in client.get('/news').get_data(as_text=True)
    on(app, lambda d: (add(d, 'Too old', 91), add(d, 'Long ago', 89), add(d, '<b>Lately</b>', 1)))
    page = client.get('/news').get_data(as_text=True)
    assert 'Too old' not in page and '<b>Lately' not in page
    assert page.index('&lt;b&gt;Lately') < page.index('Long ago')


def test_old_rows_go_at_start_up(pair):
    tom, _ = pair
    on(tom, lambda d: (add(d, 'Too old', 91), add(d, 'Long ago', 89)))
    with tom.app_context():
        database.migrate_db()
    assert [t for _, t, _ in kept(tom)] == ['Long ago']


def test_the_step_adds_an_empty_table(tmp_path, pair):
    tom, _ = pair
    _reach_a_goal(tom)
    step = [fn for fn, _ in database.STEPS].index(database._step_62) + 1
    path = tom.config['DATABASE']
    conn = sqlite3.connect(path)
    conn.execute('DROP TABLE News')
    conn.execute(f'PRAGMA user_version = {step - 1}')
    conn.commit()
    conn.close()
    with tom.app_context():
        database.migrate_db()
        assert database.schema_version(database.get_db()) == database.LATEST
    on(tom, lambda d: goal_news.check_goals(d, today=date(2026, 10, 20)))
    assert kept(tom) == []                                             # what happened before the update isn't news
