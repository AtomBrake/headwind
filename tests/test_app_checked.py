"""scripts/app_checked.py: a check skips the work whose files already passed, and nothing else."""
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('_script_app_checked', ROOT / 'scripts' / 'app_checked.py')
app_checked = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app_checked)


def git(cwd, *args):
    return subprocess.run(['git', '-c', 'user.name=Sam', '-c', 'user.email=sam@example.com', '-c', 'commit.gpgsign=false', *args],
                          cwd=cwd, check=True, capture_output=True, text=True, encoding='utf-8').stdout.strip()


@pytest.fixture
def commit(tmp_path):
    """commit(path=text, ...) writes the files and returns the new commit. The repository is its own origin."""
    git(tmp_path, 'init', '-q')
    git(tmp_path, 'config', 'uploadpack.allowAnySHA1InWant', 'true')
    git(tmp_path, 'remote', 'add', 'origin', str(tmp_path))

    def make(files):
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        git(tmp_path, 'add', '-A')
        git(tmp_path, 'commit', '-q', '-m', 'x')
        return git(tmp_path, 'rev-parse', 'HEAD')
    make.root = tmp_path
    return make


def specs(workflow):
    return app_checked.groups(workflow)


def test_the_paths_come_from_the_workflows():
    assert specs('ios.yml') == [[':(glob)ios/**', ':(exclude,glob)ios/**/*.md', ':(glob).github/workflows/ios.yml']]
    assert ':(glob)ios/HeadwindTests/Fixtures/**' in specs('android.yml')[0]


@pytest.mark.parametrize('workflow, change, same', [
    ('ios.yml', 'app.py', True),
    ('ios.yml', 'ios/README.md', True),
    ('ios.yml', 'android/app/Main.kt', True),
    ('ios.yml', 'ios/Headwind/App.swift', False),
    ('ios.yml', 'ios/New.swift', False),
    ('ios.yml', '.github/workflows/ios.yml', False),
    ('android.yml', 'ios/Headwind/App.swift', True),
    ('android.yml', 'ios/HeadwindTests/Fixtures/a.json', False),
    ('android.yml', 'android/app/Main.kt', False),
    ('tests.yml', 'TODO.md', True),
    ('tests.yml', 'docs/UI.md', True),
    ('tests.yml', 'docs/BACKUPS.md', False),
    ('tests.yml', 'app.py', False),
    ('tests.yml', 'tests/test_new.py', False),
    ('tests.yml', '.github/workflows/tests.yml', False),
    ('tests.yml', 'ios/Headwind/App.swift', False),
])
def test_only_the_files_of_the_app_count(commit, workflow, change, same):
    before = commit({'app.py': '1', 'ios/README.md': '1', 'ios/Headwind/App.swift': '1', 'android/app/Main.kt': '1'})
    commit({change: '2'})
    assert app_checked.same_files(before, specs(workflow), commit.root) is same


def test_a_document_pushed_after_code_leaves_the_code_to_test(commit):
    """The code's own run may have been cancelled by the push of the document, so only a commit that passed counts."""
    passed = commit({'app.py': '1', 'TODO.md': '1'})
    commit({'app.py': '2'})
    commit({'TODO.md': '2'})
    assert app_checked.same_files(passed, specs('tests.yml'), commit.root) is False


@pytest.mark.guard
def test_every_document_a_test_reads_is_compared():
    documents = {p.name for p in (*ROOT.glob('*.md'), *(ROOT / 'docs').rglob('*.md'))}
    known = {p.rsplit('/', 1)[-1] for p in app_checked.DOCUMENTS_TESTED}
    for path in (ROOT / 'tests').rglob('*.py'):
        if path.name != Path(__file__).name:
            named = {n.rsplit('/', 1)[-1] for n in re.findall(r"""['"]([\w./-]+\.md)['"]""", path.read_text(encoding='utf-8'))}
            assert not named & documents - known, f'{path.name} reads a document: add it to DOCUMENTS_TESTED in scripts/app_checked.py'


def test_a_commit_that_is_gone_is_no_pass(commit):
    commit({'app.py': '1'})
    assert app_checked.same_files('0' * 40, specs('ios.yml'), commit.root) is False


def answer(monkeypatch, tmp_path, runs, same):
    out = tmp_path / 'out'
    monkeypatch.setenv('GITHUB_OUTPUT', str(out))
    monkeypatch.setattr(app_checked, 'passed_runs', runs)
    monkeypatch.setattr(app_checked, 'same_files', lambda sha, _specs: sha in same)
    app_checked.main(['ios.yml'])
    return out.read_text(encoding='utf-8')


def test_the_answer(monkeypatch, tmp_path):
    runs = [{'head_sha': s, 'head_branch': 'dev', 'html_url': 'u'} for s in ('a', 'b')]
    assert answer(monkeypatch, tmp_path, lambda _w: runs, {'b'}) == 'passed=true\n'


def test_no_match_or_an_error_builds_the_app(monkeypatch, tmp_path):
    def broken(_workflow):
        raise OSError('no network')
    assert answer(monkeypatch, tmp_path, lambda _w: [], set()) == 'passed=false\n'
    assert answer(monkeypatch, tmp_path, broken, set()).endswith('passed=false\n')
