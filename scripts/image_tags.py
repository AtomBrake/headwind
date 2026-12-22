"""Which image tags a build gets (.github/workflows/docker.yml, docs/RELEASING.md).

    python3 scripts/image_tags.py <git ref> [<existing v* tag> ...]

Prints docker/metadata-action `tags:` lines. With GITHUB_OUTPUT set, also writes them there as `tags` (ghcr.io's), `hub_tags` (Docker Hub's:
the same less :sha-<short>, which nothing there would ever clear out; empty for a build with no other tag), and `kind` (dev or release) for
the image's build stamp (services/versions.build).

- refs/heads/dev: :dev and :sha-<short>.
- refs/tags/v<version>: :<version>, plus the moving tags it's the newest for. :beta follows the newest of every version, beta or stable, so
  someone on :beta isn't left behind once a stable comes out; :latest the newest stable; :1.0 and :1 the newest stable of that minor and
  major version. A fix to an older stable (1.0.2 after 1.1.0) gets :1.0 and nothing newer, and a tag built again after newer ones moves none.
- anything else (a manual run on a branch): :sha-<short> only.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import versions  # noqa: E402


def tags_for(ref, existing):
    """(kind, [metadata-action tag lines]) for a build of ref, given the repo's v* tags (this one included or not)."""
    if ref == 'refs/heads/dev':
        return 'dev', ['type=raw,value=dev', 'type=sha']
    if not ref.startswith('refs/tags/v'):
        return 'dev', ['type=sha']
    tag = ref[len('refs/tags/'):]
    k = versions.key(tag)
    if not k:
        raise SystemExit(f'{tag} is not a version (docs/RELEASING.md)')
    v = versions.clean(tag)
    known = {versions.clean(t) for t in existing if versions.key(t)} | {v}
    lines = [f'type=raw,value={v}']
    if v == versions.newest(known, 'beta'):
        lines.append('type=raw,value=beta')
    if not versions.is_prerelease(v):
        major, minor = k[0], k[1]
        stables = [s for s in known if not versions.is_prerelease(s)]
        if v == versions.newest(stables, 'stable'):
            lines.append('type=raw,value=latest')
        if major >= 1:
            if v == versions.newest([s for s in stables if versions.key(s)[:2] == (major, minor)], 'stable'):
                lines.append(f'type=raw,value={major}.{minor}')
            if v == versions.newest([s for s in stables if versions.key(s)[0] == major], 'stable'):
                lines.append(f'type=raw,value={major}')
    return 'release', lines


def hub_tags(lines):
    """The tag lines Docker Hub gets: all but the commit's."""
    return [line for line in lines if line != 'type=sha']


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    kind, lines = tags_for(argv[0], argv[1:])
    print('\n'.join(lines))
    out = os.environ.get('GITHUB_OUTPUT')
    if out:
        with open(out, 'a', encoding='utf-8') as f:
            f.write(f'kind={kind}\n')
            for name, some in (('tags', lines), ('hub_tags', hub_tags(lines))):
                f.write(f'{name}<<EOF_TAGS\n' + ''.join(line + '\n' for line in some) + 'EOF_TAGS\n')


if __name__ == '__main__':
    main(sys.argv[1:])
