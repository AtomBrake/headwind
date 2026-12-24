"""The update check and the release channels (services/update_check.py, services/versions.py): the newest published release the channel offers
against the version running, or for dev the newest :dev image against this build's commit; the daily check's answer kept in UpdateCheck, and
the notice at the top of every page it makes."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import app as app_module
import config
import database
from services import credentials, update_check, versions


def test_versions_sort_by_semver():
    k = versions.key
    assert k('v0.7.37-beta') > k('0.7.36-beta') > k('0.7.9-beta')        # numbers, not text
    assert k('0.8.0') > k('0.8.0-beta')                                    # a release after its beta
    assert k('1.0.0-beta') < k('1.0.0-beta.2') < k('1.0.0-beta.10') < k('1.0.0')   # a dotted suffix part by part, numbers as numbers
    assert k('1.0.0-beta.10') > k('1.0.0-beta.9')
    assert k('1.0.0-alpha.5') < k('1.0.0-beta.1')                          # text parts as text
    assert k('1.0.0-beta.2') < k('1.0.0-beta.x')                           # a number before text
    assert k('1.0.1') > k('1.0.0') and k('1.1.0-beta.1') > k('1.0.9')
    assert k('0.7.77-beta') < k('1.0.0-beta.1')                            # the old scheme into the new one
    assert k('latest') is None and k('') is None and k(None) is None and k('1.0') is None


def test_channels():
    assert versions.channel_of('1.0.0-beta.1') == 'beta' and versions.channel_of('1.0.0') == 'stable'
    assert versions.CHANNELS == ('stable', 'beta', 'dev') and versions.IMAGE_TAG['dev'] == 'dev'
    tags = ['v0.7.77-beta', 'v1.0.0-beta.2', 'v1.0.0', 'v1.0.1', 'v1.1.0-beta.1', 'not-a-version']
    assert versions.newest(tags, 'beta') == 'v1.1.0-beta.1'
    assert versions.newest(tags, 'stable') == 'v1.0.1'
    assert versions.newest(['v0.7.77-beta'], 'stable') is None


def test_build_stamp(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, '_FOLDERS', (str(tmp_path / 'app'), str(tmp_path)))
    assert versions.build() == {'kind': 'source', 'commit': None, 'time': None}
    (tmp_path / 'build.json').write_text(json.dumps({'kind': 'dev', 'commit': 'abcdef0123456789', 'time': 'T'}), encoding='utf-8')
    assert versions.build() == {'kind': 'dev', 'commit': 'abcdef012345', 'time': 'T'}
    (tmp_path / 'build.json').write_text('{"kind": "", "commit": "", "time": "T"}', encoding='utf-8')   # a local docker build
    assert versions.build() == {'kind': 'release', 'commit': None, 'time': 'T'}


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(f'HTTP {self.status_code}')

    def json(self):
        return self.body


def github(tags=(), releases=True, dev_head=None, compare=None, calls=None):
    """A stand-in for requests.get against GitHub's API: the releases (or only tags), the dev branch's last image build, and a comparison."""
    def get(url, params=None, **kw):
        if calls is not None:
            calls.append(url)
        if url.endswith('/releases'):
            return Reply([{'tag_name': t, 'html_url': f'https://example.test/{t}', 'draft': t.endswith('-draft')} for t in tags]
                         if releases else [])
        if url.endswith('/tags'):
            return Reply([{'name': t} for t in tags])
        if url.endswith('/actions/workflows/docker.yml/runs'):
            assert params['branch'] == 'dev' and params['status'] == 'success'
            return Reply({'workflow_runs': [{'head_sha': dev_head}] if dev_head else []})
        if '/compare/' in url:
            return compare if isinstance(compare, Reply) else Reply(compare)
        raise AssertionError(url)
    return get


@pytest.fixture
def check(monkeypatch):
    def run(tags=(), version='0.7.36-beta', chan=None, kind='release', commit=None, **gh):
        monkeypatch.setattr('version.__version__', version)
        b = {'kind': kind, 'commit': commit or ('abc1234' if kind == 'dev' else None), 'time': None}
        monkeypatch.setattr(versions, 'build', lambda: b)
        chan = chan or update_check.channel(None)
        return update_check.check(chan, get=github(tags, **gh), build=b)
    return run


def test_a_newer_release_is_an_update(check):
    d = check(['v0.7.35-beta', 'v0.7.37-beta', 'v0.7.36-beta', 'not-a-version'])
    assert d['latest'] == '0.7.37-beta' and d['newer'] is True and d['channel'] == 'beta' and d['image'] == 'beta'
    assert d['url'] == 'https://example.test/v0.7.37-beta' and d['error'] is None


def test_the_newest_release_is_up_to_date(check):
    assert check(['v0.7.36-beta', 'v0.7.10-beta'])['newer'] is False


def test_before_any_release_the_tags_are_read(check):
    d = check(['v0.7.37-beta'], releases=False)
    assert d['latest'] == '0.7.37-beta' and d['url'].endswith('/releases/tag/v0.7.37-beta')


def test_a_draft_release_isnt_offered(check):
    assert check(['v0.7.36-beta', 'v0.7.37-beta-draft'])['newer'] is False


def test_beta_ten_is_newer_than_beta_nine(check):
    assert check(['v1.0.0-beta.9', 'v1.0.0-beta.10'], version='1.0.0-beta.9')['latest'] == '1.0.0-beta.10'


def test_stable_is_told_only_about_stables(check):
    tags = ['v1.0.0', 'v1.1.0-beta.1', 'v1.1.0-beta.2']
    d = check(tags, version='1.0.0')                                # no suffix: stable by default
    assert d['channel'] == 'stable' and d['image'] == 'latest' and d['latest'] == '1.0.0' and d['newer'] is False
    d = check(tags, version='1.0.0', chan='beta')                   # chose beta in Settings
    assert d['channel'] == 'beta' and d['latest'] == '1.1.0-beta.2' and d['newer'] is True


def test_a_beta_that_chose_stable_waits_for_one(check):
    d = check(['v0.7.77-beta', 'v1.0.0-beta.1'], version='1.0.0-beta.1', chan='stable')
    assert d['latest'] is None and d['newer'] is False and d['detail'] == 'No stable release yet' and d['error'] is None
    d = check(['v1.0.0-beta.3', 'v1.0.0'], version='1.0.0-beta.3', chan='stable')
    assert d['latest'] == '1.0.0' and d['newer'] is True


def test_a_dev_build_on_beta_isnt_offered_its_own_version(check):
    d = check(['v1.0.0-beta.1'], version='1.0.0-beta.1', kind='dev', chan='beta')
    assert d['kind'] == 'dev' and d['commit'] == 'abc1234' and d['channel'] == 'beta' and d['newer'] is False
    assert check(['v1.0.0-beta.1', 'v1.0.0-beta.2'], version='1.0.0-beta.1', kind='dev', chan='beta')['newer'] is True


def test_the_channel_follows_the_choice_else_the_build(monkeypatch):
    monkeypatch.setattr('version.__version__', '1.0.0-beta.1')
    monkeypatch.setattr(versions, 'build', lambda: {'kind': 'release', 'commit': None, 'time': None})
    assert update_check.channel(None) == 'beta' and update_check.channel({'releaseChannel': 'stable'}) == 'stable'
    assert update_check.channel({'releaseChannel': 'nonsense'}) == 'beta'
    monkeypatch.setattr('version.__version__', '1.0.0')
    assert update_check.channel(None) == 'stable'
    monkeypatch.setattr(versions, 'build', lambda: {'kind': 'dev', 'commit': 'abc', 'time': None})
    assert update_check.channel(None) == 'dev'                     # a :dev build follows dev, unless you choose otherwise
    assert update_check.channel({'releaseChannel': 'beta'}) == 'beta'


def test_dev_is_told_about_a_newer_dev_image(check):
    head = 'f00dfeed' + '0' * 32
    d = check(kind='dev', commit='abc1234abc12', chan='dev', dev_head=head,
              compare={'status': 'ahead', 'ahead_by': 3, 'html_url': 'https://example.test/compare'})
    assert d['channel'] == 'dev' and d['image'] == 'dev' and d['newer'] is True and d['latest'] == 'f00dfee'
    assert d['detail'] == '3 changes since yours' and d['url'] == 'https://example.test/compare'


def test_dev_on_the_newest_image_is_up_to_date(check):
    calls = []
    d = check(kind='dev', commit='abc1234abc12', chan='dev', dev_head='abc1234abc12' + '0' * 28, calls=calls)
    assert d['newer'] is False and d['latest'] == 'abc1234' and not any('/compare/' in c for c in calls)   # the same commit: no comparison
    assert check(kind='dev', commit='abc1234abc12', chan='dev', dev_head='9' * 40, compare={'status': 'behind', 'ahead_by': 0})['newer'] is False


def test_dev_after_a_history_rewrite_is_told(check):
    d = check(kind='dev', commit='abc1234abc12', chan='dev', dev_head='9' * 40, compare={'status': 'diverged', 'ahead_by': 0})
    assert d['newer'] is True and d['detail'] == 'The dev branch has newer changes than yours'


def test_dev_without_a_commit_says_it_cant_compare(check):
    d = check(kind='source', chan='dev', dev_head='9' * 40)
    assert d['newer'] is False and "does not contain the name of its commit" in d['detail'] and d['error'] is None
    d = check(kind='release', commit='0123456789ab', chan='dev', dev_head='9' * 40, compare=Reply({'message': 'Not Found'}, 404))
    assert d['newer'] is False and "is not on GitHub" in d['detail'] and d['error'] is None


def test_no_releases_is_an_error(check):
    assert check([])['error'] == 'No releases found'


def test_github_unreachable(monkeypatch):
    def fail(*a, **kw):
        raise OSError('no network')
    d = update_check.check('beta', get=fail, build={'kind': 'release', 'commit': None})
    assert d['error'] == 'Headwind could not connect to GitHub' and d['newer'] is False


# ---------------------------------------------------------------- kept, due, and the notice on every page

class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The whole app on a throwaway database, signed in, on 1.0.0-beta.5 (a release build), with GitHub replaced by tags."""
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.setattr('version.__version__', '1.0.0-beta.5')
    monkeypatch.setattr(versions, 'build', lambda: {'kind': 'release', 'commit': None, 'time': None})
    app = app_module.create_app()
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Tom', 1)")
        db.commit()
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    tags = ['v1.0.0-beta.5', 'v1.0.0-beta.6']

    def github_now(*a, **kw):
        return github(tags)(*a, **kw)
    monkeypatch.setattr('requests.get', github_now)
    return app, c, tags


def _notice(c):
    html = c.get('/settings/updates').get_data(as_text=True)
    return 'data-key="update"' in html, html


def test_the_check_is_kept_and_shown_on_every_page(site):
    app, c, tags = site
    assert _notice(c)[0] is False                                   # nothing checked yet
    d = c.get('/settings/version-check').get_json()
    assert d['newer'] is True and d['latest'] == '1.0.0-beta.6'
    shown, html = _notice(c)
    assert shown and 'Headwind 1.0.0-beta.6</strong> is available' in html and 'You have 1.0.0-beta.5' in html
    assert 'Last checked just now: Headwind 1.0.0-beta.6 is available.' in html
    with app.app_context():
        st = update_check.state(database.get_db())
    assert st['running'] == '1.0.0-beta.5' and st['channel'] == 'beta' and st['newer'] == 1


def test_not_now_hides_that_version_until_a_newer_one(site):
    app, c, tags = site
    c.get('/settings/version-check')
    r = c.post('/settings/update-dismiss', data={'latest': '1.0.0-beta.6', 'next': '/settings'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/settings')
    assert _notice(c)[0] is False
    tags.append('v1.0.0-beta.7')
    c.get('/settings/version-check')
    shown, html = _notice(c)
    assert shown and '1.0.0-beta.7' in html
    assert c.post('/settings/update-dismiss', data={'latest': 'x', 'next': '//evil.test/'}).headers['Location'].endswith('/')


def test_the_switch_and_a_channel_change(site):
    app, c, tags = site
    c.get('/settings/version-check')
    c.post('/settings/update-check', data={})                       # Check every day unticked: no notice, and the loop doesn't ask
    assert _notice(c)[0] is False
    with app.app_context():
        assert update_check.due(database.get_db()) is False
    c.post('/settings/update-check', data={'on': '1'})
    assert _notice(c)[0] is True
    c.post('/settings/release-channel', data={'releaseChannel': 'stable'})     # the answer was about beta: dropped, asked again
    assert _notice(c)[0] is False
    with app.app_context():
        db = database.get_db()
        assert update_check.due(db) is True
        assert update_check.run(db)['detail'] == 'No stable release yet'
    assert _notice(c)[0] is False


def test_due_daily_and_sooner_after_a_failure(site):
    app, c, tags = site
    with app.app_context():
        db = database.get_db()
        assert update_check.due(db) is True
        at = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)
        update_check.save(db, update_check.check('beta', get=github(tags)), at=at)
        assert not update_check.due(db, at + timedelta(hours=23)) and update_check.due(db, at + timedelta(hours=24))
        update_check.save(db, update_check.check('beta', get=lambda *a, **kw: (_ for _ in ()).throw(OSError())), at=at)
        assert not update_check.due(db, at + timedelta(hours=5)) and update_check.due(db, at + timedelta(hours=6))


def test_an_answer_about_the_build_before_is_dropped(site, monkeypatch):
    app, c, tags = site
    c.get('/settings/version-check')
    monkeypatch.setattr('version.__version__', '1.0.0-beta.6')     # updated: the notice was about the version before
    assert _notice(c)[0] is False
    with app.app_context():
        db = database.get_db()
        update_check.forget_if_stale(db)
        assert update_check.state(db)['checkedAt'] is None and update_check.due(db) is True


def test_never_in_demo_mode(site, monkeypatch):
    app, c, tags = site
    c.get('/settings/version-check')
    from services import demo
    monkeypatch.setattr(demo, 'enabled', lambda: True)
    with app.app_context():
        db = database.get_db()
        assert update_check.due(db) is False
    assert _notice(c)[0] is False
