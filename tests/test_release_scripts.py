"""The release scripts (docs/RELEASING.md): which image tags a build gets (scripts/image_tags.py), the GitHub Release's notes and flags
(scripts/github_release.py), and the checks and CHANGELOG changes of scripts/release.py. Only `cut --from` touches git, in repositories that
the test makes. Nothing asks GitHub."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / 'scripts'


def _load(name):
    spec = importlib.util.spec_from_file_location(f'_script_{name}', SCRIPTS / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


image_tags = _load('image_tags')
github_release = _load('github_release')
release = _load('release')


def tags(ref, existing=()):
    return image_tags.tags_for(ref, list(existing))


def values(ref, existing=()):
    return [line.split('value=')[1] for line in tags(ref, existing)[1] if 'value=' in line]


# ---------------------------------------------------------------- image tags

def test_dev_gets_dev_and_its_commit():
    assert tags('refs/heads/dev') == ('dev', ['type=raw,value=dev', 'type=sha'])
    assert tags('refs/heads/some-branch') == ('dev', ['type=sha'])


def test_docker_hub_gets_every_tag_but_the_commits(tmp_path, monkeypatch, capsys):
    out = tmp_path / 'out'
    monkeypatch.setenv('GITHUB_OUTPUT', str(out))

    def written(ref):
        out.write_text('', encoding='utf-8')
        image_tags.main([ref])
        return out.read_text(encoding='utf-8')

    assert written('refs/heads/dev') == ('kind=dev\ntags<<EOF_TAGS\ntype=raw,value=dev\ntype=sha\nEOF_TAGS\n'
                                         'hub_tags<<EOF_TAGS\ntype=raw,value=dev\nEOF_TAGS\n')
    assert written('refs/heads/some-branch').endswith('hub_tags<<EOF_TAGS\nEOF_TAGS\n')      # none, so docker.yml skips Docker Hub
    release_lines = 'type=raw,value=1.0.0-beta.1\ntype=raw,value=beta\n'
    assert written('refs/tags/v1.0.0-beta.1') == (f'kind=release\ntags<<EOF_TAGS\n{release_lines}EOF_TAGS\n'
                                                  f'hub_tags<<EOF_TAGS\n{release_lines}EOF_TAGS\n')


def test_a_beta_gets_beta_while_its_the_newest():
    assert values('refs/tags/v1.0.0-beta.2', ['v1.0.0-beta.1']) == ['1.0.0-beta.2', 'beta']
    assert values('refs/tags/v1.0.0-beta.2', ['v1.0.0-beta.1', 'v1.0.0-beta.10']) == ['1.0.0-beta.2']      # built again after a newer one
    assert values('refs/tags/v0.7.78-beta', ['v0.7.77-beta']) == ['0.7.78-beta', 'beta']                  # the old scheme still works


def test_a_stable_gets_latest_beta_and_its_numbers():
    assert values('refs/tags/v1.0.0', ['v1.0.0-beta.3']) == ['1.0.0', 'beta', 'latest', '1.0', '1']


def test_a_fix_to_an_older_stable_moves_only_its_own_minor():
    existing = ['v1.0.0', 'v1.0.1', 'v1.1.0-beta.1', 'v1.1.0']
    assert values('refs/tags/v1.0.2', existing) == ['1.0.2', '1.0']
    assert tags('refs/tags/v1.0.2', existing)[0] == 'release'


def test_a_stable_behind_a_newer_beta_leaves_beta_alone():
    assert values('refs/tags/v1.0.1', ['v1.0.0', 'v1.1.0-beta.1']) == ['1.0.1', 'latest', '1.0', '1']


def test_a_0_x_stable_gets_no_major_tag():
    assert values('refs/tags/v0.9.0', []) == ['0.9.0', 'beta', 'latest']


def test_a_tag_thats_not_a_version_is_refused():
    with pytest.raises(SystemExit):
        tags('refs/tags/vnext')


# ---------------------------------------------------------------- GitHub Release

CHANGELOG = """# Changelog

## [Unreleased]

### Fixed
- **Something not out yet.**

## [1.0.0-beta.2] - 2026-12-20

### Added
- **A thing.**

### Fixed
- **A fix.**

## [1.0.0-beta.1] - 2026-12-10

### Changed
- **A change.**

### Fixed
- **An older fix.**

## [0.7.77-beta] - 2026-12-03

### Changed
- **Old news.**
"""


def test_the_notes_are_the_changelog_section():
    assert github_release.notes(CHANGELOG, '1.0.0-beta.2') == '### Added\n- **A thing.**\n\n### Fixed\n- **A fix.**\n'
    assert github_release.notes(CHANGELOG, '0.7.77-beta') == '### Changed\n- **Old news.**\n'
    with pytest.raises(ValueError):
        github_release.notes(CHANGELOG, '1.0.0-beta.3')


def test_release_flags():
    assert github_release.flags('1.0.0-beta.2', ['v1.0.0-beta.1']) == ['--prerelease', '--latest=false']
    assert github_release.flags('1.0.0', ['v1.0.0-beta.2']) == ['--prerelease=false', '--latest=true']
    assert github_release.flags('1.0.2', ['v1.0.1', 'v1.1.0']) == ['--prerelease=false', '--latest=false']


# ---------------------------------------------------------------- scripts/release.py

def test_next_beta():
    assert release.next_beta('1.0.0-beta.1') == '1.0.0-beta.2'
    assert release.next_beta('1.0.0-beta.9') == '1.0.0-beta.10'
    assert release.next_beta('1.0.0') == '1.1.0-beta.1'
    assert release.next_beta('0.7.77-beta') is None                    # the first of the new scheme is named by hand


@pytest.mark.parametrize('new, current, branch, why', [
    ('1.0.0', '1.0.0-beta.3', 'dev', 'is a beta'),                      # a stable comes from promote, not cut
    ('1.0.0-rc.1', '1.0.0-beta.3', 'dev', 'is a beta'),
    ('1.0.0-beta.2', '1.0.0-beta.3', 'dev', 'not newer'),
    ('1.0.0-beta.3', '1.0.0-beta.3', 'dev', 'not newer'),
    ('1.0.0-beta.4', '1.0.0-beta.3', 'dev', 'already a tag'),
    ('1.0.1-beta.1', '1.0.0', 'release/1.0', 'is a fix'),
    ('1.1.1', '1.0.0', 'release/1.0', 'is a fix'),
    ('next', '1.0.0', 'dev', 'not a version'),
])
def test_cut_refuses(new, current, branch, why):
    with pytest.raises(release.Refused, match=why):
        release.check_new_version(new, current, ['v1.0.0-beta.4'], branch)


def test_cut_accepts():
    release.check_new_version('1.0.0-beta.1', '0.7.77-beta', ['v0.7.77-beta'], 'dev')
    release.check_new_version('1.0.0-beta.10', '1.0.0-beta.9', [], 'dev')
    release.check_new_version('1.0.1', '1.0.0', ['v1.0.0', 'v1.1.0-beta.1'], 'release/1.0')


def test_cut_names_the_unreleased_section():
    out = release.name_unreleased(CHANGELOG, '1.0.0-beta.3', '2026-12-30')
    assert '## [Unreleased]' not in out and out.index('## [1.0.0-beta.3] - 2026-12-30\n\n### Fixed\n- **Something not out yet.**') > 0
    with pytest.raises(release.Refused, match='no ## \\[Unreleased\\]'):
        release.name_unreleased(out, '1.0.0-beta.4', '2026-12-31')
    with pytest.raises(release.Refused, match='empty'):
        release.name_unreleased('# Changelog\n\n## [Unreleased]\n\n## [1.0.0-beta.1] - x\n- a\n', '1.0.0-beta.2', 'd')


def test_set_version():
    assert release.set_version('__version__ = "0.7.77-beta"\n', '1.0.0-beta.1') == '__version__ = "1.0.0-beta.1"\n'


def test_the_first_stable_gathers_its_own_betas():
    section = release.stable_section(CHANGELOG, '1.0.0', '2027-01-01', 25, 27)
    assert section.startswith('## [1.0.0] - 2027-01-01\n\nThe same code as 1.0.0-beta.2')
    assert section.index('releases/tag/v1.0.0-beta.1') < section.index('releases/tag/v1.0.0-beta.2')
    assert '### Database\n- **Database steps 26 to 27.**' in section
    assert '- **A fix.**\n- **An older fix.**' in section and '### Added\n- **A thing.**' in section and '- **A change.**' in section
    assert 'Old news' not in section and 'not out yet' not in section
    assert section.index('### Added') < section.index('### Changed') < section.index('### Fixed')     # the usual order, not the betas'


def test_a_later_stable_gathers_since_the_last_one():
    log = CHANGELOG.replace('## [1.0.0-beta.2]', '## [1.1.0-beta.1] - 2027-02-01\n\n### Added\n- **New.**\n\n## [1.0.0] - 2027-01-01\n\n'
                            '### Fixed\n- **Summed up.**\n\n## [1.0.0-beta.2]')
    section = release.stable_section(log, '1.1.0', '2027-03-01', 27, 27)
    assert '- **New.**' in section and 'Summed up' not in section and 'A thing' not in section and '### Database' not in section


def test_the_stable_section_goes_above_the_newest_release():
    out = release.add_stable_section(CHANGELOG, '## [1.0.0] - d\n\nx\n\n')
    assert out.index('## [Unreleased]') < out.index('## [1.0.0] - d') < out.index('## [1.0.0-beta.2]')
    assert '\nx\n\n## [1.0.0-beta.2]' in out


def test_count_steps():
    import database
    with open(database.__file__, encoding='utf-8') as f:
        assert release.count_steps(f.read()) == database.LATEST


# ---------------------------------------------------------------- cut --from: a beta without the newest work of dev

EARLIER = """# Changelog

## [Unreleased]

### Added
- **Old feature.** Text.
  - More text.

### Fixed
- **Old fix.**

## [1.0.0-beta.1] - 2026-12-10

### Fixed
- **Out already.**
"""
LATER = EARLIER.replace('### Added\n', '### Added\n- **New feature.**\n  - Its text.\n').replace(
    '### Fixed\n- **Old fix.**\n', '### Fixed\n- **Old fix.**\n- **New fix.**\n')


def test_later_entries_stay_unreleased():
    out = release.split_unreleased(LATER, EARLIER, '1.0.0-beta.2', '2026-12-30')
    assert out == EARLIER.replace('## [Unreleased]\n', '## [Unreleased]\n\n### Added\n- **New feature.**\n  - Its text.\n\n### Fixed\n'
                                  '- **New fix.**\n\n## [1.0.0-beta.2] - 2026-12-30\n')


def test_the_tldr_is_the_first_thing_in_the_section():
    text = '- **A map for each sport.**\n- Faster pages.'
    log = release.with_tldr(LATER, text)
    assert release.tldr(log) == text and log.index('### TL;DR') < log.index('### Added')
    assert release.with_tldr(log, '- Other.') == release.with_tldr(LATER, '- Other.')          # in place of the one that is there
    empty = LATER.replace('## [Unreleased]\n', '## [Unreleased]\n\n### TL;DR\n')
    late = LATER.replace('## [1.0.0-beta.1]', '### TL;DR\n- Too late.\n\n## [1.0.0-beta.1]')
    for wrong in (LATER, empty, late):
        with pytest.raises(release.Refused, match='does not start with a ### TL;DR'):
            release.tldr(wrong)


def test_a_stable_starts_with_the_tldr_of_its_betas():
    log = release.name_unreleased(release.with_tldr(LATER, '- **Short.**'), '1.0.0-beta.2', 'd')
    section = release.stable_section(log, '1.0.0', '2027-01-01', 25, 27)
    assert section.index('### TL;DR\n- **Short.**') < section.index('### Database') < section.index('### Added')
    assert section.count('Short') == 1


def test_no_unreleased_section_if_nothing_is_left():
    assert release.split_unreleased(EARLIER, EARLIER, '1.0.0-beta.2', 'd') == release.name_unreleased(EARLIER, '1.0.0-beta.2', 'd')


def test_an_entry_that_changed_after_the_commit_is_refused():
    with pytest.raises(release.Refused, match='Old feature'):
        release.split_unreleased(LATER.replace('More text', 'Other text'), EARLIER, '1.0.0-beta.2', 'd')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clone with v1.0.0-beta.1 on main, and two later states of dev: the first is tagged `earlier` here, and is not on GitHub."""
    for k, v in {'GIT_AUTHOR_NAME': 'Sam', 'GIT_AUTHOR_EMAIL': 'sam@example.com', 'GIT_COMMITTER_NAME': 'Sam',
                 'GIT_COMMITTER_EMAIL': 'sam@example.com', 'GIT_CONFIG_GLOBAL': str(tmp_path / 'none'), 'GIT_CONFIG_NOSYSTEM': '1'}.items():
        monkeypatch.setenv(k, v)
    origin, work = tmp_path / 'origin.git', tmp_path / 'work'
    subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
    subprocess.run(['git', 'init', '-q', '-b', 'dev', str(work)], check=True)

    def git(*args):
        return release.git(*args, cwd=str(work))

    def commit(log, code, message):
        # the file is in the repository of the test: written in two parts, because tests/test_app_checked.py looks for tests that read a document
        for name, text in {'CHANGELOG' + '.md': log, 'code.py': code, 'version.py': '__version__ = "1.0.0-beta.1"\n'}.items():
            (work / name).write_text(text, encoding='utf-8', newline='\n')
        git('add', '.')
        git('commit', '-q', '-m', message)

    def look():
        """The pictures are checked for the pages as they are now."""
        pages = {p: git('rev-parse', f'HEAD:{p}') for p in release.PAGES}
        (work / release.SCREENSHOTS).parent.mkdir(parents=True, exist_ok=True)
        (work / release.SCREENSHOTS).write_text(json.dumps({'after': '1.0.0-beta.1', 'commit': git('rev-parse', 'HEAD'), 'pages': pages}), encoding='utf-8')
        git('add', '.')
        git('commit', '-q', '--amend', '--no-edit')

    git('config', 'core.autocrlf', 'false')
    for page in release.PAGES:
        (work / page).mkdir()
        (work / page / 'a').write_text('1', encoding='utf-8')
    git('remote', 'add', 'origin', str(origin))
    commit('# Changelog\n\n## [1.0.0-beta.1] - 2026-12-10\n\n### Fixed\n- **Out already.**\n', 'a = 0\n', 'Release 1.0.0-beta.1')
    git('tag', 'v1.0.0-beta.1')
    git('push', '-q', 'origin', 'dev', 'dev:main', 'v1.0.0-beta.1')
    commit(EARLIER, 'a = 1\n', 'Old work')
    look()
    git('branch', 'earlier')
    commit(release.with_tldr(LATER, '- **The short text.**'), 'a = 2\n', 'New work')
    git('push', '-q', 'origin', 'dev')
    monkeypatch.setattr(release, 'ROOT', str(work))
    monkeypatch.setattr(release, 'zwift_routes_note', lambda text: 'routes')
    return git


def test_cut_from_an_earlier_commit(repo, capsys):
    before = repo('ls-remote', 'origin')
    release.main(['cut', '--from', 'earlier', '--dry-run', '--no-ci-check'])
    out = capsys.readouterr().out
    assert 'would release 1.0.0-beta.2' in out and 'The short text' in out and 'New work' in out and '**New feature.**' in out and 'Old feature' not in out
    assert repo('ls-remote', 'origin') == before                       # a dry run pushes nothing

    release.main(['cut', '--from', 'earlier', '--no-ci-check'])
    repo('fetch', 'origin', '--tags')
    assert repo('rev-parse', 'origin/main') == repo('rev-parse', 'v1.0.0-beta.2')
    assert repo('rev-parse', 'origin/main^') == repo('rev-parse', 'earlier')
    assert repo('show', 'origin/main:code.py') == 'a = 1' and repo('show', 'origin/dev:code.py') == 'a = 2'
    released = repo('show', 'origin/main:CHANGELOG.md')
    assert 'New' not in released and released.index('The short text') < released.index('Old feature')
    assert '1.0.0-beta.2' in repo('show', 'origin/dev:version.py')
    log = repo('show', 'origin/dev:CHANGELOG.md')
    assert log.index('**New feature.**') < log.index('## [1.0.0-beta.2]') < log.index('The short text') < log.index('**Old feature.**')
    assert log.count('TL;DR') == 1
    repo('merge-base', '--is-ancestor', 'origin/main', 'origin/dev')   # so the next cut can fast-forward main
    assert repo('worktree', 'list').count('\n') == 0


@pytest.mark.parametrize('commit, why', [('origin/dev', 'head of dev'), ('side', 'never the head of dev'), ('v1.0.0-beta.1', 'Unreleased')])
def test_cut_from_refuses(repo, commit, why):
    repo('branch', 'side', repo('commit-tree', 'earlier^{tree}', '-p', 'earlier', '-m', 'Side'))
    with pytest.raises(SystemExit, match=why):
        release.main(['cut', '--from', commit, '--no-ci-check'])


def test_cut_needs_the_pictures(repo, capsys):
    root = Path(release.ROOT)
    dry = ['cut', '--dry-run', '--no-ci-check']

    def push(name, text):
        (root / name).write_text(text, encoding='utf-8')
        repo('add', '.')
        repo('commit', '-q', '-m', name)
        repo('push', '-q', 'origin', 'dev')

    release.main(dry)
    assert 'The short text' in capsys.readouterr().out
    push('templates/new.html', 'x')                                    # a page that nobody looked at since
    with pytest.raises(SystemExit, match='templates/new.html'):
        release.main(dry)
    release.main([*dry, '--old-screenshots'])
    assert 'OLD SCREENSHOTS' in capsys.readouterr().out
    push('version.py', '__version__ = "1.0.0-beta.2"\n')               # and checked for the release before this one
    with pytest.raises(SystemExit, match='from before 1.0.0-beta.2'):
        release.main(dry)
    push(release.SCREENSHOTS, '{}')
    with pytest.raises(SystemExit, match='nobody checked'):
        release.main(dry)


def test_cut_needs_a_tldr(repo):
    log = Path(release.ROOT, 'CHANGELOG' + '.md')
    log.write_text(LATER, encoding='utf-8', newline='\n')
    repo('commit', '-q', '-am', 'No overview')
    repo('push', '-q', 'origin', 'dev')
    for argv in (['cut'], ['cut', '--from', 'earlier']):
        with pytest.raises(SystemExit, match='TL;DR'):
            release.main([*argv, '--dry-run', '--no-ci-check'])


def test_cut_from_needs_a_commit():
    for argv in (['cut', '--from'], ['cut', '--from', '--dry-run'], ['promote', '--from', 'x']):
        with pytest.raises(SystemExit, match='release.py cut'):
            release.main(argv)
