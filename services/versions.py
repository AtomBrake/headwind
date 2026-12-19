"""Version numbers, release channels and what this build is (docs/RELEASING.md).

A version is MAJOR.MINOR.PATCH with an optional pre-release suffix: 1.0.0-beta.1, 1.0.0-beta.2, then 1.0.0. They're ordered by semver's
rule: the numbers as numbers, a release after any pre-release of it, and a dotted suffix compared part by part, numeric parts as numbers and
before text ones, so beta.2 comes before beta.10 and beta before beta.2. The old 0.7.x-beta tags read the same way.

Three channels. Stable is the versions without a suffix, the :latest image; beta is every version, the :beta image, which follows whichever
is newest, beta or stable; dev is the :dev image, built from each push to the dev branch: the version in version.py plus the commits after it.
The update check (services/update_check.py) compares stable and beta by version, and dev by commit.

Nothing here imports Flask, so the release script (scripts/release.py) and the workflows' tag logic (scripts/image_tags.py) share it.
"""
import json
import os
import re

CHANNELS = ('stable', 'beta', 'dev')
IMAGE_TAG = {'stable': 'latest', 'beta': 'beta', 'dev': 'dev'}     # the image tag that follows each channel

_VERSION = re.compile(r'v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?')


def key(v):
    """'1.0.0-beta.2' (or 'v1.0.0-beta.2') -> a key that sorts by semver precedence, or None for a string that isn't a version."""
    m = _VERSION.fullmatch((v or '').strip())
    if not m:
        return None
    pre = m[4]
    parts = () if pre is None else tuple((0, int(p), '') if p.isdigit() else (1, 0, p) for p in pre.split('.'))
    return int(m[1]), int(m[2]), int(m[3]), pre is None, parts


def is_prerelease(v):
    """True for a version with a suffix (1.0.0-beta.1), False for a release (1.0.0). None isn't a version."""
    k = key(v)
    return None if k is None else not k[3]


def channel_of(v):
    """The channel a version belongs to: 'beta' with a suffix, 'stable' without."""
    return 'beta' if is_prerelease(v) else 'stable'


def newest(versions, channel='beta'):
    """The newest of these (tags or versions; anything else is skipped) a channel offers: stable takes releases only, beta (and dev) all."""
    ok = [v for v in versions if key(v) and (channel != 'stable' or not is_prerelease(v))]
    return max(ok, key=key) if ok else None


def clean(v):
    return (v or '').strip().lstrip('v')


# ---------------------------------------------------------------- this build

_FOLDERS = ('/app', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # the image's, then a checkout's


def build():
    """What this copy of Headwind was built as: {'kind', 'commit', 'time'}.

    kind is 'release' (an image built from a v* tag), 'dev' (the :dev image, from a push to the dev branch) or 'source' (no build stamp:
    running from a git checkout). The Dockerfile writes build.json from the workflow's build arguments; one built
    without them (docker build on your own machine) counts as a release.
    """
    for folder in _FOLDERS:
        try:
            with open(os.path.join(folder, 'build.json'), encoding='utf-8') as f:
                d = json.load(f)
            kind = d.get('kind') if d.get('kind') in ('release', 'dev') else 'release'
            return {'kind': kind, 'commit': (d.get('commit') or '')[:12] or None, 'time': d.get('time') or None}
        except (OSError, ValueError, AttributeError):
            pass
    return {'kind': 'source', 'commit': None, 'time': None}
