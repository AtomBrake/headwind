"""The notices bar (services/notices.py, docs/NOTICES-PLAN.md): one line on every page from the frame's one statement, the full list on the
dashboard, Not now, the order, the page a notice is left out on, and a source that fails. Full app, throwaway DB."""
import re

import pytest

import database
from services import checks, features, notices, tasks, update_check
from services.checks import merged_gear
from tests.test_request_cost import FRAME, app, client, statements  # noqa: F401  (fixtures)


def _add(app, n, kind='uplift', prefix='u', version=1):
    with app.app_context():
        db = database.get_db()
        for i in range(n):
            db.execute("INSERT INTO Activity (id, name, riderId, sportType, startDateLocal) VALUES (?, 'x', 1, 'Ride', '2026-05-01T08:00:00')", [f'{prefix}{i}'])
            db.execute("INSERT INTO ActivityCheck (activityId, kind, status, version) VALUES (?, ?, 'open', ?)", [f'{prefix}{i}', kind, version])
        db.commit()


def _sql(app, sql, args=()):
    with app.app_context():
        db = database.get_db()
        rows = [tuple(r) for r in db.execute(sql, args).fetchall()]
        db.commit()
        return rows


def _bar(client, url='/settings/'):
    """The keys on a page's bar, in order; [] with no bar."""
    html = client.get(url).get_data(as_text=True)
    m = re.search(r'<section class="notices notices-bar.*?</section>', html, re.S)
    return re.findall(r'data-key="([^"]+)"', m.group(0)) if m else []


def _list(client):
    """The dashboard's list: [(key, put away)]."""
    html = client.get('/dashboard').get_data(as_text=True)
    assert 'notices-bar' not in html
    m = re.search(r'id="notices">(.*?)<div class="page-greeting"', html, re.S)
    parts = re.split(r'data-key="', m.group(1))[1:] if m else []
    return [(p.split('"')[0], 'Put away' in p) for p in parts]


def _not_now(client, key, left):
    return client.post('/notices/not-now', data={'key': key, 'left': left, 'next': '/settings/'})


def _dismissed(app):
    return dict(_sql(app, 'SELECT key, "count" FROM NoticeDismissed'))


@pytest.fixture
def every(app, monkeypatch):  # noqa: F811
    """A notice of every kind there is."""
    _add(app, 2)
    monkeypatch.setattr('version.__version__', '1.0.0-beta.5')
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Kim', 0)")
        db.execute("INSERT INTO News (kind, title, body, page) VALUES ('goal', 'Goal reached', 'x', '/goals')")
        tasks.record(db, 'startup:test', 'A repair', 'did a thing')
        update_check.save(db, {'running': '1.0.0-beta.5', 'channel': 'beta', 'latest': '1.0.0-beta.6', 'url': 'https://example.invalid/',
                               'newer': True, 'detail': None, 'error': None})


def test_every_kind_in_order_from_the_frames_one_statement(client, every, statements):  # noqa: F811
    client.get('/settings/')
    statements.clear()
    assert _bar(client) == ['news', 'check:uplift', 'leftover', 'update', 'startup']
    assert len([s for s in statements if any(m in s for m in FRAME)]) == 1
    assert not [s for s in statements if ('ActivityCheck' in s or 'NoticeDismissed' in s or 'FROM News' in s) and 'AS startupUnseen' not in s]
    assert not [s for s in statements if s.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))]
    assert _list(client) == [('news', False), ('check:uplift', False), ('leftover', False), ('update', False), ('startup', False)]


def test_gear_that_is_due(client, app, statements):  # noqa: F811
    from services import gear, kit
    with app.app_context():
        db = database.get_db()
        bike = gear.create_bike(db, 1, 'R<b>x')
        part = gear.add_part(db, bike, 'chain', name='Chain', installed_on='2026-01-01', replace_m=100_000, initial_meters=200_000)
        db.commit()
    text = lambda url: ' '.join(re.sub(r'<[^>]+>', ' ', client.get(url).get_data(as_text=True)).split())      # noqa: E731
    assert _bar(client) == ['gear'] and 'Chain on R&lt;b&gt;x needs replacing. Open Gear' in text('/settings/')
    statements.clear()
    assert _bar(client) == ['gear']                                               # kept now: from the frame's one statement
    assert not [s for s in statements if ('GearDue' in s or 'FROM Part' in s) and 'AS startupUnseen' not in s]
    assert _bar(client, '/gear/') == [] and _list(client) == [('gear', False)]
    assert 'Gear needs attention' not in client.get('/dashboard').get_data(as_text=True)
    _not_now(client, 'gear', 1)
    assert _bar(client) == [] and _list(client) == [('gear', True)]
    with app.app_context():
        db = database.get_db()
        for i in range(4):
            kit.create(db, 1, f'Shoes {i}', start_meters=900_000, replace_m=700_000)
        db.commit()
    assert _bar(client) == ['gear']                                               # more than when it was put away
    assert '5 pieces of gear need attention. Shoes 0 (replace), Shoes 1 (replace), Shoes 2 (replace), Shoes 3 (replace) and 1 more.' in text('/dashboard')
    with app.app_context():
        features.save(database.get_db(), 1, ['maintenance'])
        database.get_db().commit()
    assert _bar(client) == [] and _list(client) == []
    with app.app_context():
        db = database.get_db()
        features.save(db, 1, [])
        db.execute('DELETE FROM Kit')
        gear.log_service(db, bike, 'replaced', part_id=part)
        db.commit()
    assert _bar(client) == [] and _dismissed(app) == {}


def test_nothing_waiting_is_no_bar_and_the_bar_never_refreshes(client, app, monkeypatch):  # noqa: F811
    assert _bar(client) == [] and _list(client) == []
    called = []
    monkeypatch.setattr(checks, 'refresh', lambda *a, **kw: called.append(a))
    _add(app, 1)
    assert _bar(client) == ['check:uplift'] and not called
    client.get('/dashboard')
    assert called


def test_the_dashboard_counts_what_its_refresh_found(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(checks, 'refresh', lambda db, rid=None, k=None: (
        db.execute("INSERT OR IGNORE INTO Activity (id, name, riderId, sportType, startDateLocal) VALUES ('s', 'x', 1, 'Ride', '2026-05-01T08:00:00')"),
        db.execute("INSERT OR IGNORE INTO ActivityCheck (activityId, kind, status, version) VALUES ('s', 'sport', 'open', 1)"), db.commit()))
    assert _list(client) == [('check:sport', False)]


def test_not_now_until_there_are_more(client, app):  # noqa: F811
    _add(app, 5)
    assert _not_now(client, 'check:uplift', 5).headers['Location'].endswith('/settings/')
    assert _bar(client) == [] and _list(client) == [('check:uplift', True)]
    _sql(app, "UPDATE ActivityCheck SET status='kept' WHERE activityId IN ('u0', 'u1')")
    assert _bar(client) == [] and _dismissed(app) == {'check:uplift': 3}        # the kept count falls with it
    _add(app, 1, prefix='new')
    assert _bar(client) == ['check:uplift']
    _not_now(client, 'check:uplift', 4)
    assert _bar(client) == []
    _sql(app, "UPDATE ActivityCheck SET status='kept'")
    assert _bar(client) == [] and _dismissed(app) == {}                          # none left: the row goes


def test_one_that_arrives_before_the_press_brings_it_back(client, app):  # noqa: F811
    _add(app, 3)
    _not_now(client, 'check:uplift', 2)                                           # the page it was pressed on said 2
    assert _bar(client) == ['check:uplift']
    _not_now(client, 'check:uplift', 999)                                         # never more than there are
    assert _dismissed(app) == {'check:uplift': 3}
    _not_now(client, 'check:nonsense', 1)
    _not_now(client, 'update', 1)
    assert _dismissed(app) == {'check:uplift': 3}


def test_a_check_being_worked_out_again_stays_put_away(client, app):  # noqa: F811
    """A new version of the uplift check marks every open row stale until it's looked at again (checks._stale_triggers)."""
    _add(app, 3)
    _not_now(client, 'check:uplift', 3)
    _sql(app, 'UPDATE ActivityCheck SET version=NULL')
    assert _bar(client) == [] and _list(client) == [] and _dismissed(app) == {'check:uplift': 3}
    _sql(app, 'UPDATE ActivityCheck SET version=2')
    assert _bar(client) == []


def test_a_page_never_waits_to_settle_what_was_put_away(client, app):  # noqa: F811
    _add(app, 2)
    _not_now(client, 'check:uplift', 2)
    _sql(app, "UPDATE ActivityCheck SET status='kept' WHERE activityId='u0'")
    with app.app_context():
        db = database.get_db()
        db.execute('BEGIN IMMEDIATE')                                            # an import writing
        assert client.get('/settings/').status_code == 200
        db.rollback()
    assert _dismissed(app) == {'check:uplift': 2}
    client.get('/settings/')
    assert _dismissed(app) == {'check:uplift': 1}


def test_a_broken_one_is_put_away_for_a_day(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notices, 'SOURCES', dict(notices.SOURCES))
    notices.source('sync', notices.BROKEN)(lambda facts: notices.notice('It stopped.', '/tasks', 'Open Tasks', count=3))
    _add(app, 1)
    assert _bar(client) == ['sync', 'check:uplift'] and _bar(client, '/tasks') == ['check:uplift']      # first, and not on its own page
    _not_now(client, 'sync', 1)
    assert _bar(client) == ['check:uplift'] and _dismissed(app)['sync'] == 1           # 3 failures or 1: a day
    _sql(app, "UPDATE NoticeDismissed SET at=datetime('now', '-25 hours') WHERE key='sync'")
    assert _bar(client) == ['sync', 'check:uplift']


def test_a_source_that_fails_is_left_out(client, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notices, 'SOURCES', dict(notices.SOURCES))
    _add(app, 1)
    _not_now(client, 'check:uplift', 1)
    good = notices.SOURCES['check'].read
    notices.source('check', notices.TODO, sql=notices.SOURCES['check'].sql)(lambda facts: 1 / 0)
    assert client.get('/settings/').status_code == 200
    assert _dismissed(app) == {'check:uplift': 1}                                 # not taken for none left
    notices.source('check', notices.TODO, sql={'openChecks': 'SELECT x FROM NoSuchTable'})(good)
    html = client.get('/settings/').get_data(as_text=True)                         # the rest of the frame still reads
    assert 'notices-bar' not in html and 'data-theme="auto"' in html


def test_the_feature_switches(client, app, monkeypatch):  # noqa: F811
    _add(app, 1, kind=merged_gear.KIND)
    assert _bar(client) == ['check:merged_gear']
    _not_now(client, 'check:merged_gear', 1)
    with app.app_context():
        features.save(database.get_db(), 1, ['gear'])
        database.get_db().commit()
    assert _bar(client) == [] and _dismissed(app) == {'check:merged_gear': 1}
    monkeypatch.setattr(notices, 'SOURCES', dict(notices.SOURCES))
    notices.source('mine', notices.PERSON, feature='gear')(lambda facts: notices.notice('Hello.', '/gear', 'Open'))
    assert _bar(client) == []


def test_left_out_where_its_action_goes(client, every):  # noqa: F811
    assert 'check:uplift' not in _bar(client, '/activities?check=uplift&page=1')
    assert 'check:uplift' in _bar(client, '/activities') and 'check:uplift' in _bar(client, '/activities?check=climb')
    assert 'check:uplift' not in _bar(client, '/import')
    assert 'leftover' not in _bar(client, '/athletes/1')
    assert 'startup' not in _bar(client, '/tasks')


def test_a_friends_dashboard_has_the_bar(client, app):  # noqa: F811
    _add(app, 1)
    _sql(app, "INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Sam', 0)")
    _sql(app, "INSERT INTO Friend (id, name, url, token, riderId) VALUES (1, 'Sam', 'https://sam.example', 't', 2)")
    for url in ('/dashboard?rider=2', '/dashboard?rider=friends'):
        assert _bar(client, url) == ['check:uplift'], url


def test_not_on_the_login_page_and_not_now_only_goes_to_this_server(client, app):  # noqa: F811
    _add(app, 1)
    assert client.post('/notices/not-now', data={'next': '//evil.test/'}).headers['Location'] == '/'
    assert client.post('/notices/not-now', data={'next': '/\\evil.test/'}).headers['Location'] == '/'
    assert 'notices-bar' not in app.test_client().get('/login').get_data(as_text=True)
    assert app.test_client().post('/notices/not-now', data={'key': 'check:uplift'}).headers['Location'].endswith('/login')
    assert _dismissed(app) == {}


def test_the_demo_has_no_update_or_repair_notice(client, every, monkeypatch):  # noqa: F811
    monkeypatch.setenv('HEADWIND_DEMO', '1')
    assert _bar(client) == ['news', 'check:uplift', 'leftover']


def test_the_database_step():
    assert (database._step_61, False) in database.STEPS
