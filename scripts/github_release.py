"""Publish the GitHub Release for a version tag, once its images are pushed (.github/workflows/docker.yml, docs/RELEASING.md).

    python3 scripts/github_release.py v<version>            # needs gh, GH_TOKEN and the repo's tags fetched
    python3 scripts/github_release.py --notes <version>     # print the release notes only

The notes are the version's CHANGELOG.md section. A beta is marked as a pre-release; a stable is marked Latest if it's the newest stable
(a fix to an older one isn't). The Windows build (windows.yml) may have made the Release already, as a draft to attach its zip to: it's
published here with the same notes. The update check reads published Releases only (routes/settings.version_check), so nobody is told
about a version before its image can be pulled.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from services import versions  # noqa: E402

REPO = os.environ.get('GITHUB_REPOSITORY', 'AtomBrake/headwind')


def notes(changelog, version):
    """The body of CHANGELOG.md's `## [<version>] - <date>` section, without its heading. ValueError if there's none."""
    m = re.search(rf'^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |\Z)', changelog, re.M | re.S)
    if not m or not m[1].strip():
        raise ValueError(f'CHANGELOG.md has no section for {version}')
    return m[1].strip() + '\n'


def flags(version, tags):
    """gh's flags for this version: pre-release or not, Latest or not."""
    if versions.is_prerelease(version):
        return ['--prerelease', '--latest=false']
    newest = versions.newest([versions.clean(t) for t in tags] + [version], 'stable')
    return ['--prerelease=false', f'--latest={"true" if newest == version else "false"}']


def _gh(*args, check=True):
    return subprocess.run(['gh', *args, '-R', REPO], check=check, capture_output=True, text=True, encoding='utf-8')


def publish(tag):
    version = versions.clean(tag)
    if not versions.key(version):
        raise SystemExit(f'{tag} is not a version')
    with open(os.path.join(ROOT, 'CHANGELOG.md'), encoding='utf-8') as f:
        body = notes(f.read(), version)
    tags = subprocess.run(['git', 'tag', '-l', 'v*'], check=True, capture_output=True, text=True, encoding='utf-8', cwd=ROOT).stdout.split()
    path = os.path.join(os.environ.get('RUNNER_TEMP') or ROOT, f'notes-{version}.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(body)
    title = f'Headwind {version}'
    if _gh('release', 'view', tag, check=False).returncode == 0:
        _gh('release', 'edit', tag, '--draft=false', '--title', title, '--notes-file', path, *flags(version, tags))
    else:
        _gh('release', 'create', tag, '--verify-tag', '--title', title, '--notes-file', path, *flags(version, tags))
    print(f'Published the release {tag}')


def main(argv):
    if len(argv) == 2 and argv[0] == '--notes':
        with open(os.path.join(ROOT, 'CHANGELOG.md'), encoding='utf-8') as f:
            sys.stdout.write(notes(f.read(), versions.clean(argv[1])))
    elif len(argv) == 1:
        publish(argv[0])
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
