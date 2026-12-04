"""Check for update and the release channels: the newest published release the channel offers against the version running (services/versions.py,
routes/settings.version_check), not upstream's Docker Hub image."""
import json

import pytest
from flask import Flask

from routes import settings
from services import versions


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
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class Row(dict):
    pass


@pytest.fixture
def check(monkeypatch):
    app = Flask(__name__)

    def run(tags, version='0.7.36-beta', chosen=None, kind='release', releases=True):
        monkeypatch.setattr('version.__version__', version)
        monkeypatch.setattr(settings, 'query_db', lambda *a, **kw: Row(releaseChannel=chosen))
        monkeypatch.setattr(versions, 'build', lambda: {'kind': kind, 'commit': 'abc1234' if kind == 'dev' else None, 'time': None})

        def get(url, **kw):
            if url.endswith('/releases'):
                return Reply([{'tag_name': t, 'html_url': f'https://example.test/{t}', 'draft': t.endswith('-draft')} for t in tags]
                             if releases else [])
            return Reply([{'name': t} for t in tags])
        monkeypatch.setattr('requests.get', get)
        with app.test_request_context():
            r = settings.version_check()
            return r[0].get_json() if isinstance(r, tuple) else r.get_json()
    return run


def test_a_newer_release_is_an_update(check):
    d = check(['v0.7.35-beta', 'v0.7.37-beta', 'v0.7.36-beta', 'not-a-version'])
    assert d['latest'] == '0.7.37-beta' and d['newer'] is True and d['channel'] == 'beta' and d['image'] == 'beta'
    assert d['url'] == 'https://example.test/v0.7.37-beta'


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
    d = check(tags, version='1.0.0', chosen='beta')                 # chose beta in Settings
    assert d['channel'] == 'beta' and d['latest'] == '1.1.0-beta.2' and d['newer'] is True


def test_a_beta_that_chose_stable_waits_for_one(check):
    d = check(['v0.7.77-beta', 'v1.0.0-beta.1'], version='1.0.0-beta.1', chosen='stable')
    assert d['latest'] is None and d['error'] == 'No stable release yet'
    d = check(['v1.0.0-beta.3', 'v1.0.0'], version='1.0.0-beta.3', chosen='stable')
    assert d['latest'] == '1.0.0' and d['newer'] is True


def test_a_dev_build_isnt_offered_its_own_version(check):
    d = check(['v1.0.0-beta.1'], version='1.0.0-beta.1', kind='dev')
    assert d['kind'] == 'dev' and d['commit'] == 'abc1234' and d['channel'] == 'beta' and d['newer'] is False
    assert check(['v1.0.0-beta.1', 'v1.0.0-beta.2'], version='1.0.0-beta.1', kind='dev')['newer'] is True


def test_no_releases_is_an_error(check):
    assert 'error' in check([])


def test_github_unreachable(check, monkeypatch):
    app = Flask(__name__)
    monkeypatch.setattr(settings, 'query_db', lambda *a, **kw: None)

    def fail(*a, **kw):
        raise OSError('no network')
    monkeypatch.setattr('requests.get', fail)
    with app.test_request_context():
        body, status = settings.version_check()
    assert status == 502 and body.get_json()['error'] == 'Could not reach GitHub'
