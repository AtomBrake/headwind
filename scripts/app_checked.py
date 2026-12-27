"""Did this check already pass with the same files? (.github/workflows/ios.yml, android.yml and tests.yml)

    python3 scripts/app_checked.py ios.yml

A push that brings dev into a branch looks to GitHub as if the branch changed the app files that came with it, and a merge into dev checks what
its branch just passed. This compares the files under the workflow's own `paths` with those of its latest successful runs in this repository.
The Python tests (tests.yml) run on every push, so for them it compares everything but the documents: a push of only documents then has nothing
to test, unless the code before it never passed, as when that push cancelled its run.

Only pushes count: a pull request from a fork runs the fork's copy of the workflow. A run that skipped the work counts too, as its files
equal those of a run that did it.

Writes `passed` (true or false) to GITHUB_OUTPUT. Whatever goes wrong here, the answer is false, and the check runs. Needs GH_TOKEN and
GITHUB_REPOSITORY, and only a shallow checkout. Do not run it in your own clone: its fetches leave the clone shallow.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / '.github' / 'workflows'
RUNS = 30   # each costs a small fetch, until one matches
DOCUMENTS_TESTED = ['docs/BACKUPS.md', 'docs/SCREENSHOTS.md']   # a test reads them (tests/test_backup_script.py, tests/test_screenshots.py)
# groups of pathspecs, as git can't take back a file that an exclusion covers
TESTS = [[':(glob)**', ':(exclude,glob)**/*.md'], DOCUMENTS_TESTED]


def pathspecs(workflow_text):
    """The workflow's `paths` as git pathspecs."""
    found = re.search(r"^ +paths: &paths\n((?: +- '[^'\n]+'.*\n)+)", workflow_text, re.M)
    if not found:
        raise ValueError('no paths list in the workflow')
    globs = re.findall(r"^ +- '([^']+)'", found.group(1), re.M)
    return [f':(exclude,glob){g[1:]}' if g.startswith('!') else f':(glob){g}' for g in globs]


def groups(workflow):
    """The files that the check depends on: lists of pathspecs, each compared on its own."""
    return TESTS if workflow == 'tests.yml' else [pathspecs((WORKFLOWS / workflow).read_text(encoding='utf-8'))]


def same_files(commit, spec_groups, cwd=None):
    """True if commit has the same files as HEAD under every group of pathspecs. Fetches the commit, without the contents of its files."""
    fetched = subprocess.run(['git', 'fetch', '-q', '--depth=1', '--filter=blob:none', 'origin', commit], cwd=cwd)
    if fetched.returncode:   # a commit GitHub no longer has
        return False
    for specs in spec_groups:
        diff = subprocess.run(['git', 'diff-tree', '-r', '--no-renames', '--name-only', commit, 'HEAD', '--', *specs],
                              cwd=cwd, capture_output=True, text=True, encoding='utf-8')
        if diff.returncode or diff.stdout.strip():
            return False
    return True


def passed_runs(workflow):
    """The latest successful push runs of the workflow, the newest first."""
    out = subprocess.run(['gh', 'api', f'repos/{os.environ["GITHUB_REPOSITORY"]}/actions/workflows/{workflow}/runs'
                          f'?event=push&status=success&per_page={RUNS}'],
                         check=True, capture_output=True, text=True, encoding='utf-8').stdout
    return json.loads(out)['workflow_runs']


def earlier_pass(workflow):
    """The run that already passed with these files, or None."""
    files = groups(workflow)
    seen = set()
    for run in passed_runs(workflow):
        if run['head_sha'] not in seen and same_files(run['head_sha'], files):
            return run
        seen.add(run['head_sha'])
    return None


def main(argv):
    if len(argv) != 1:
        raise SystemExit(__doc__)
    try:
        run = earlier_pass(argv[0])
    except Exception as e:   # noqa: BLE001 - a needless run is better than a missing one
        print(f'Could not look for an earlier pass, so the check runs: {e!r}')
        run = None
    else:
        print(f'The same files passed on {run["head_branch"]}: {run["html_url"]}' if run else 'No earlier pass with these files.')
    out = os.environ.get('GITHUB_OUTPUT')
    if out:
        with open(out, 'a', encoding='utf-8') as f:
            f.write(f'passed={"true" if run else "false"}\n')


if __name__ == '__main__':
    main(sys.argv[1:])
