"""Cut a release, or promote a beta to stable (docs/RELEASING.md says when and why; this is how).

    python3 scripts/release.py cut [<version>] [--dry-run] [--no-ci-check] [--old-screenshots]
    python3 scripts/release.py cut [<version>] --from <commit> [--dry-run] [--no-ci-check] [--old-screenshots]
    python3 scripts/release.py promote [--dry-run] [--early]

cut, on dev: a beta from dev's head. Run it in a clean checkout of dev that matches origin/dev. It checks that tests.yml passed on that
commit and that main has nothing dev lacks, names CHANGELOG.md's `## [Unreleased]` section after the version and sets version.py,
commits "Release <version>", pushes dev, fast-forwards main to it, and pushes the tag v<version>, which builds the images and the GitHub
Release (docker.yml). <version> defaults to the next beta (1.0.0-beta.2 after 1.0.0-beta.1).

cut --from <commit>: a beta from an earlier state of dev, without the work that dev got after it. It makes the same checks on that commit,
and works in temporary worktrees, so your checkout does not matter. The release commit goes on top of <commit>. The script then merges it
into dev, where the CHANGELOG entries that are not in the release stay below `## [Unreleased]`. It pushes main, dev and the tag together:
all of them change, or none.

cut, on release/<major>.<minor>: a fix to a stable, the same way, except that the version has no suffix and main is left where it is (it
follows dev). Cherry-pick the fix to dev as well.

promote, on dev: the beta that main holds becomes the stable of the same number (1.0.0-beta.3 -> 1.0.0), the same code. In a temporary
worktree of main it drops the suffix from version.py, adds a CHANGELOG section that gathers the betas' entries since the last stable,
commits "Release <version>", pushes main and the tag, then merges main into dev, so the next cut can fast-forward main again. It refuses a
beta that has been out less than a week unless --early (the rule in docs/RELEASING.md).

A beta must have a TL;DR at the top of its CHANGELOG section, and pictures in docs/screenshots that somebody took and looked at after the last
release and after the last change to a page (scripts/screenshots.py --checked). cut refuses without them. --old-screenshots releases with the
pictures as they are: only if Tom says so. With --from, the TL;DR is the one in dev, and the pictures are those of the commit.

--dry-run does every check and shows what it would change, and pushes nothing.

Both say if the routes of Zwift in the release are older than the newest zwift-data (scripts/zwift_routes.py). This never stops a release.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from urllib.request import urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from services import versions  # noqa: E402

REPO = 'AtomBrake/headwind'
SOAK_DAYS = 7
ZWIFT_ROUTES = 'services/zwift_data/routes.json'
SCREENSHOTS = 'docs/screenshots/checked.json'      # written by scripts/screenshots.py --checked
PAGES = ('templates', 'static')                    # what the pictures show
TLDR = 'TL;DR'
UNRELEASED = re.compile(r'^## \[Unreleased\][^\n]*\n', re.M)
VERSION_LINE = re.compile(r'^__version__ = "[^"]*"$', re.M)


class Refused(Exception):
    pass


# ---------------------------------------------------------------- pure parts (tests/test_release_scripts.py)

def next_beta(current):
    """The beta after this version: 1.0.0-beta.1 -> 1.0.0-beta.2; a stable 1.0.0 -> 1.1.0-beta.1. None for the old 0.7.x-beta scheme."""
    m = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)-beta\.(\d+)', current)
    if m:
        return f'{m[1]}.{m[2]}.{m[3]}-beta.{int(m[4]) + 1}'
    m = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', current)
    if m:
        return f'{m[1]}.{int(m[2]) + 1}.0-beta.1'
    return None


def check_new_version(new, current, tags, branch):
    """Refused unless new is a version of the scheme, newer than current, not tagged yet, and right for the branch."""
    if not versions.key(new):
        raise Refused(f'{new} is not a version')
    if branch == 'dev' and not re.fullmatch(r'\d+\.\d+\.\d+-beta\.\d+', new):
        raise Refused(f'a release from dev is a beta, <major>.<minor>.<patch>-beta.<n>, not {new}')
    if branch.startswith('release/'):
        if versions.is_prerelease(new) or '.'.join(new.split('.')[:2]) != branch[len('release/'):]:
            raise Refused(f'a release from {branch} is a fix, {branch[len("release/"):]}.<patch> with no suffix, not {new}')
    if versions.key(current) and versions.key(new) <= versions.key(current):
        raise Refused(f'{new} is not newer than {current}')
    if new in {versions.clean(t) for t in tags}:
        raise Refused(f'v{new} is already a tag')


def name_unreleased(changelog, version, day):
    """CHANGELOG.md with `## [Unreleased]` renamed `## [<version>] - <day>`. Refused if there's no such section or it's empty."""
    m = UNRELEASED.search(changelog)
    if not m:
        raise Refused('CHANGELOG.md has no ## [Unreleased] section: write what this release changes there first')
    nxt = re.compile(r'^## ', re.M).search(changelog, m.end())
    if not changelog[m.end():nxt.start() if nxt else len(changelog)].strip():
        raise Refused('the ## [Unreleased] section of CHANGELOG.md is empty')
    return changelog[:m.start()] + f'## [{version}] - {day}\n' + changelog[m.end():]


def _unreleased(changelog):
    """(start, end, body) of the Unreleased section."""
    m = UNRELEASED.search(changelog)
    if not m:
        raise Refused('CHANGELOG.md has no ## [Unreleased] section')
    nxt = re.compile(r'^## ', re.M).search(changelog, m.end())
    end = nxt.start() if nxt else len(changelog)
    return m.start(), end, changelog[m.end():end]


def _entries(body):
    """[(group, entry)] of a section: each entry is its `- ` line with the lines below it."""
    out, group = [], None
    for line in body.splitlines():
        h = re.match(r'### (.+)', line)
        if h:
            group = h[1].strip()
        elif line.startswith('- '):
            out.append((group, line))
        elif line.strip():
            if not out or out[-1][0] != group:
                raise Refused(f'the ## [Unreleased] section has a line that is not in an entry: {line[:80]}')
            out[-1] = (group, out[-1][1] + '\n' + line)
    return out


def split_unreleased(dev_log, from_log, version, day):
    """dev's CHANGELOG after a release from an earlier commit, whose CHANGELOG is from_log: the entries of that commit are in the section of
    the release, and the later ones stay under Unreleased. Refused if dev changed an entry of that commit, or put one in another group."""
    start, end, body = _unreleased(dev_log)
    released_body = _unreleased(from_log)[2]
    released, left = _entries(released_body), _entries(body)
    for entry in released:
        if entry not in left:
            raise Refused(f'dev changed or removed an entry of the release after the commit: {entry[1].splitlines()[0][:100]}')
        left.remove(entry)
    out, group = [], None
    for g, entry in left:
        if g != group:
            out += ['', f'### {g}'] if g else ['']
            group = g
        out.append(entry)
    unreleased = '\n'.join(['## [Unreleased]', *out, '', '']) if left else ''
    return dev_log[:start] + unreleased + f'## [{version}] - {day}\n' + released_body + dev_log[end:]


def tldr(changelog):
    """The TL;DR of the Unreleased section, as its lines. Refused if it isn't there, is empty, or isn't the first thing in the section."""
    body = _unreleased(changelog)[2]
    m = re.match(rf'\s*### {re.escape(TLDR)}[ \t]*\n(.*?)(?=^### |\Z)', body, re.M | re.S)
    if not m or not re.search(r'^- \S', m[1], re.M):
        raise Refused(f'the ## [Unreleased] section of CHANGELOG.md does not start with a ### {TLDR}: write a short overview of the new features and '
                      'changes there first (docs/RELEASING.md)')
    return m[1].strip()


def with_tldr(changelog, text):
    """The CHANGELOG with this TL;DR at the top of its Unreleased section, in place of one that is there."""
    start, end, body = _unreleased(changelog)
    body = re.sub(rf'\A\s*### {re.escape(TLDR)}[ \t]*\n.*?(?=^### |\Z)', '', body, flags=re.M | re.S)
    return changelog[:start] + f'## [Unreleased]\n\n### {TLDR}\n{text}\n\n' + body.lstrip('\n') + changelog[end:]


def set_version(source, version):
    if not VERSION_LINE.search(source):
        raise Refused('version.py has no __version__ line')
    return VERSION_LINE.sub(f'__version__ = "{version}"', source, count=1)


def _sections(changelog):
    """[(version, body)] of the CHANGELOG's release sections, newest first."""
    heads = list(re.finditer(r'^## \[([^\]]+)\][^\n]*\n', changelog, re.M))
    return [(h[1], changelog[h.end():(heads[i + 1].start() if i + 1 < len(heads) else len(changelog))]) for i, h in enumerate(heads)]


def stable_section(changelog, stable, day, steps_before=None, steps_now=None):
    """The CHANGELOG section for promoting to `stable`: each beta's entries since the last stable (or, for the first, the betas of this
    number), gathered under their headings, a link to each beta's own section, and the database steps it adds, if it adds any."""
    betas, groups = [], {}
    sections = [(v, body) for v, body in _sections(changelog) if versions.key(v)]
    first = all(versions.is_prerelease(v) for v, _ in sections)       # no stable yet: gather only this number's betas, not the 0.x ones
    core = versions.key(stable)[:3]
    for version, body in sections:
        if not versions.is_prerelease(version):
            break                                                   # the last stable: everything after it is in this one
        if versions.key(version)[:3] > core:
            continue                                                # a newer beta than the one promoted
        if first and versions.key(version)[:3] != core:
            break
        betas.append(version)
        group = None
        for line in body.splitlines():
            h = re.match(r'### (.+)', line)
            if h:
                group = h[1].strip()
                groups.setdefault(group, [])
            elif group and line.strip():
                groups[group].append(line)
    if not betas:
        raise Refused(f'CHANGELOG.md has no beta sections for {stable}')
    links = ', '.join(f'[{v}](https://github.com/{REPO}/releases/tag/v{v})' for v in reversed(betas))
    out = [f'## [{stable}] - {day}', '',
           f'The same code as {betas[0]}, after it ran as a beta. Everything since the last stable, from the betas: {links}.', '']
    if groups.get(TLDR):
        out += [f'### {TLDR}', *groups.pop(TLDR), '']
    if steps_before is not None and steps_now is not None and steps_now > steps_before:
        out += ['### Database', f'- **Database steps {steps_before + 1} to {steps_now}.** Headwind changes the database the first time it starts '
                f'on this version, and an older version won\'t open it afterwards (`SchemaTooNew`). Keep a backup from before the upgrade.', '']
    order = ['Security', 'Added', 'Changed', 'Fixed']
    for group, lines in sorted(groups.items(), key=lambda g: order.index(g[0]) if g[0] in order else len(order)):
        if lines:
            out += [f'### {group}', *lines, '']
    return '\n'.join(out) + '\n'


def add_stable_section(changelog, section):
    """The section put above the newest release section (below the title and any Unreleased one)."""
    first = next((m for m in re.finditer(r'^## \[([^\]]+)\]', changelog, re.M) if m[1] != 'Unreleased'), None)
    if not first:
        raise Refused('CHANGELOG.md has no release sections')
    return changelog[:first.start()] + section.rstrip('\n') + '\n\n' + changelog[first.start():]


def count_steps(database_source):
    """How many numbered steps database.py's STEPS has (database.LATEST), read from its source."""
    m = re.search(r'^STEPS = \((.*?)^\)', database_source, re.M | re.S)
    return len(re.findall(r'^\s+\(_step_\w+,', m[1], re.M)) if m else None


# ---------------------------------------------------------------- git and gh

def git(*args, cwd=None, check=True):
    r = subprocess.run(['git', *args], cwd=cwd or ROOT, capture_output=True, text=True, encoding='utf-8')
    if check and r.returncode:
        raise Refused(f'git {" ".join(args)} failed: {r.stderr.strip()}')
    return r.stdout.strip()


def tests_passed(sha):
    r = subprocess.run(['gh', 'run', 'list', '-R', REPO, '--workflow', 'tests.yml', '--commit', sha, '--json', 'status,conclusion',
                        '--jq', '.[] | .status + " " + (.conclusion // "")'], capture_output=True, text=True, encoding='utf-8')
    if r.returncode:
        raise Refused(f'could not ask GitHub about the tests: {r.stderr.strip()}')
    runs = r.stdout.split('\n')
    if any(x.strip() == 'completed success' for x in runs):
        return
    raise Refused(f'tests.yml has not passed on {sha[:7]} ({", ".join(x for x in runs if x) or "no run yet"}): wait for it, or fix it')


def screenshots_checked(sha, current):
    """Refused unless somebody made the pictures of the docs for this release: after the last one (current), and with the pages of this commit."""
    how = 'Do the screenshots step of docs/RELEASING.md, or use --old-screenshots if Tom says so.'
    try:
        checked = json.loads(git('show', f'{sha}:{SCREENSHOTS}', check=False) or 'null')
        after, commit, pages = checked['after'], checked['commit'], checked['pages']
    except (ValueError, TypeError, KeyError):
        raise Refused(f'nobody checked the pictures in docs/screenshots yet. {how}') from None
    if after != current:
        raise Refused(f'the pictures in docs/screenshots are from before {current}. {how}')
    if pages != {p: git('rev-parse', f'{sha}:{p}') for p in PAGES}:
        changed = git('diff', '--name-only', commit, sha, '--', *PAGES, check=False).split()
        raise Refused(f'pages changed after somebody checked the pictures in docs/screenshots ({", ".join(changed[:8]) or "the commit is not here"}'
                      f'{" and more" if len(changed) > 8 else ""}). {how}')


def zwift_routes_note(routes_json):
    """A line that says if the routes of Zwift in a release (the text of its routes.json, '' for a release with none) are the newest."""
    if not routes_json:
        return 'Zwift routes: this release has none.'
    ours = json.loads(routes_json)['version']
    try:
        with urlopen('https://registry.npmjs.org/zwift-data/latest', timeout=20) as r:
            newest = json.load(r)['version']
    except (OSError, ValueError, KeyError) as e:
        return f'Zwift routes: could not look for a newer version than zwift-data {ours} ({e}). Look at https://www.npmjs.com/package/zwift-data'
    if newest == ours:
        return f'Zwift routes: up to date (zwift-data {ours}).'
    return (f'ZWIFT ROUTES ARE NOT UP TO DATE: this release has zwift-data {ours}, and {newest} is out. '
            'To include it, run scripts/zwift_routes.py on dev first (docs/RELEASING.md).')


def _say(dry, what):
    print(('would ' if dry else '') + what)


def _pictures(sha, current, wanted):
    if wanted:
        screenshots_checked(sha, current)
    else:
        print('OLD SCREENSHOTS: nobody checked the pictures in docs/screenshots for this release (--old-screenshots).')


def cut(version=None, dry=False, ci=True, pictures=True):
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    if branch != 'dev' and not branch.startswith('release/'):
        raise Refused(f'cut runs on dev (a beta) or a release/<x.y> branch (a fix), not {branch}')
    if git('status', '--porcelain'):
        raise Refused('the working tree has changes: commit or move them first')
    git('fetch', 'origin', '--tags', '--prune')
    if git('rev-parse', 'HEAD') != git('rev-parse', f'origin/{branch}'):
        raise Refused(f'{branch} and origin/{branch} differ: push or pull first')
    if branch == 'dev' and subprocess.run(['git', 'merge-base', '--is-ancestor', 'origin/main', 'HEAD'], cwd=ROOT).returncode:
        raise Refused('main has commits dev lacks (a hotfix?): merge origin/main into dev first')
    with open(os.path.join(ROOT, 'version.py'), encoding='utf-8') as f:
        vsrc = f.read()
    current = re.search(r'"([^"]*)"', vsrc)[1]
    tags = git('tag', '-l', 'v*').split()
    if not version:
        version = next_beta(current) if branch == 'dev' else None
        if not version:
            raise Refused(f'say which version: there is no next beta after {current}')
    version = versions.clean(version)
    check_new_version(version, current, tags, branch)
    if ci:
        tests_passed(git('rev-parse', 'HEAD'))
    with open(os.path.join(ROOT, 'CHANGELOG.md'), encoding='utf-8') as f:
        log = f.read()
    named = name_unreleased(log, version, date.today().isoformat())
    if branch == 'dev':
        print(f'{TLDR}:\n{tldr(log)}')
        _pictures(git('rev-parse', 'HEAD'), current, pictures)
    log = named
    vsrc = set_version(vsrc, version)
    print(zwift_routes_note(git('show', f'HEAD:{ZWIFT_ROUTES}', check=False)))
    _say(dry, f'release {version} from {branch} ({current} before)')
    if dry:
        return
    with open(os.path.join(ROOT, 'CHANGELOG.md'), 'w', encoding='utf-8') as f:
        f.write(log)
    with open(os.path.join(ROOT, 'version.py'), 'w', encoding='utf-8') as f:
        f.write(vsrc)
    git('commit', '-m', f'Release {version}', '--', 'CHANGELOG.md', 'version.py')
    git('tag', f'v{version}')
    git('push', 'origin', branch)
    if branch == 'dev':
        git('push', 'origin', 'HEAD:main')                  # a fast-forward: git refuses anything else without --force
    git('push', 'origin', f'v{version}')
    print(f'Pushed v{version}. docker.yml builds the images and then the GitHub Release: gh run watch -R {REPO}')


def cut_from(commit, version=None, dry=False, ci=True, pictures=True):
    git('fetch', 'origin', '--tags', '--prune')
    sha = git('rev-parse', '--verify', f'{commit}^{{commit}}')
    dev, main_head = git('rev-parse', 'origin/dev'), git('rev-parse', 'origin/main')
    if sha == dev:
        raise Refused('that is the head of dev: use cut without --from')
    if sha not in git('rev-list', '--first-parent', dev).split():
        raise Refused(f'{sha[:7]} was never the head of dev: --from takes a commit from git log --first-parent origin/dev')
    if subprocess.run(['git', 'merge-base', '--is-ancestor', main_head, sha], cwd=ROOT).returncode:
        raise Refused(f'main has commits that {sha[:7]} lacks: choose a commit after the last release')
    vsrc = git('show', f'{sha}:version.py') + '\n'
    current = re.search(r'"([^"]*)"', vsrc)[1]
    version = versions.clean(version or next_beta(current) or '')
    if not version:
        raise Refused(f'say which version: there is no next beta after {current}')
    check_new_version(version, current, git('tag', '-l', 'v*').split(), 'dev')
    if ci:
        tests_passed(sha)
    day = date.today().isoformat()
    from_log, dev_log = (git('show', f'{c}:CHANGELOG.md') + '\n' for c in (sha, dev))
    name_unreleased(from_log, version, day)                       # refused if the commit has nothing to release
    text = tldr(dev_log)
    from_log = with_tldr(from_log, text)
    log = name_unreleased(from_log, version, day)
    dev_log = split_unreleased(dev_log, from_log, version, day)
    print(f'{TLDR}:\n{text}')
    _pictures(sha, current, pictures)
    print(zwift_routes_note(git('show', f'{sha}:{ZWIFT_ROUTES}', check=False)))
    _say(dry, f'release {version} from {sha[:7]} ({current} before)')
    print('Not in the release, and still in dev:')
    for line in git('log', '--first-parent', '--format=%h %s', f'{sha}..{dev}').splitlines():
        print(f'  {line}')
    kept = UNRELEASED.search(dev_log)
    print('Entries that stay below ## [Unreleased]:')
    for _, entry in _entries(_unreleased(dev_log)[2]) if kept else []:
        print(f'  {entry.splitlines()[0][:120]}')
    work = tempfile.mkdtemp(prefix='headwind-cut-')
    git('worktree', 'add', '--detach', work, sha)
    try:
        def write(name, text):
            with open(os.path.join(work, name), 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)

        write('CHANGELOG.md', log)
        write('version.py', set_version(vsrc, version))
        git('commit', '-m', f'Release {version}', '--', 'CHANGELOG.md', 'version.py', cwd=work)
        released = git('rev-parse', 'HEAD', cwd=work)
        git('checkout', '--detach', dev, cwd=work)
        git('merge', '--no-ff', '--no-commit', released, cwd=work, check=False)       # the CHANGELOG can conflict: it is written below
        write('CHANGELOG.md', dev_log)
        git('add', 'CHANGELOG.md', cwd=work)
        conflicts = git('diff', '--name-only', '--diff-filter=U', cwd=work)
        if conflicts:
            raise Refused(f'the release does not merge into dev: {conflicts}')
        git('commit', '-m', f'Merge {version} into dev', cwd=work)
        merged = git('rev-parse', 'HEAD', cwd=work)
        changed = set(git('diff', '--name-only', dev, merged, cwd=work).split())
        if changed != {'CHANGELOG.md', 'version.py'}:
            raise Refused(f'the merge into dev changes more than the CHANGELOG and the version: {", ".join(sorted(changed))}')
        git('push', '--atomic', *(['--dry-run'] if dry else []), 'origin', f'{released}:refs/heads/main', f'{merged}:refs/heads/dev',
            f'{released}:refs/tags/v{version}', cwd=work)
    finally:
        git('worktree', 'remove', '--force', work, check=False)
    if dry:
        print(f'The release commit {released[:7]} and the merge into dev {merged[:7]} are ready, and nothing was pushed.')
        return
    print(f'Pushed v{version} and merged it into dev. docker.yml builds the images and the GitHub Release: gh run watch -R {REPO}')


def promote(dry=False, early=False):
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    if branch != 'dev':
        raise Refused(f'promote runs on dev, which it merges the release into afterwards, not {branch}')
    if git('status', '--porcelain'):
        raise Refused('the working tree has changes: commit or move them first')
    git('fetch', 'origin', '--tags', '--prune')
    beta = re.search(r'"([^"]*)"', git('show', 'origin/main:version.py'))[1]
    if not versions.is_prerelease(beta):
        raise Refused(f'main holds {beta}, which is not a beta')
    if git('rev-parse', 'origin/main') != git('rev-list', '-n', '1', f'v{beta}', check=False):
        raise Refused(f'main is not at the tag v{beta}: promote only the beta main holds')
    stable = '.'.join(str(n) for n in versions.key(beta)[:3])
    tags = git('tag', '-l', 'v*').split()
    if stable in {versions.clean(t) for t in tags}:
        raise Refused(f'v{stable} is already a tag')
    tagged = datetime.fromtimestamp(int(git('log', '-1', '--format=%ct', f'v{beta}')), timezone.utc)
    days = (datetime.now(timezone.utc) - tagged).days
    if days < SOAK_DAYS and not early:
        raise Refused(f'{beta} has been out {days} days; the rule is {SOAK_DAYS} (docs/RELEASING.md). --early overrides it')
    stables = [t for t in tags if versions.key(t) and not versions.is_prerelease(t)]
    last = versions.newest(stables, 'stable')
    before = count_steps(git('show', f'v{last}:database.py')) if last else None
    now = count_steps(git('show', 'origin/main:database.py'))
    work = tempfile.mkdtemp(prefix='headwind-promote-')
    git('worktree', 'add', '--detach', work, 'origin/main')
    try:
        with open(os.path.join(work, 'CHANGELOG.md'), encoding='utf-8') as f:
            log = f.read()
        section = stable_section(log, stable, date.today().isoformat(), before, now)
        with open(os.path.join(work, 'CHANGELOG.md'), 'w', encoding='utf-8') as f:
            f.write(add_stable_section(log, section))
        with open(os.path.join(work, 'version.py'), encoding='utf-8') as f:
            vsrc = set_version(f.read(), stable)
        with open(os.path.join(work, 'version.py'), 'w', encoding='utf-8') as f:
            f.write(vsrc)
        print(section)
        print(zwift_routes_note(git('show', f'origin/main:{ZWIFT_ROUTES}', check=False)))
        _say(dry, f'release {stable}, the code of {beta}, out {days} days')
        if dry:
            return
        git('commit', '-m', f'Release {stable}', '--', 'CHANGELOG.md', 'version.py', cwd=work)
        git('tag', f'v{stable}', cwd=work)
        git('push', 'origin', 'HEAD:main', cwd=work)
        git('push', 'origin', f'v{stable}', cwd=work)
    finally:
        git('worktree', 'remove', '--force', work, check=False)
    r = subprocess.run(['git', 'merge', '--no-edit', '-m', f'Merge {stable} into dev', 'origin/main'], cwd=ROOT, capture_output=True,
                       text=True, encoding='utf-8')
    if r.returncode:
        raise Refused(f'v{stable} is out, but merging main into dev stopped: {r.stdout.strip()} Resolve it (keep both CHANGELOG '
                      f'sections), commit and push dev.')
    git('push', 'origin', 'dev')
    print(f'Pushed v{stable} and merged it into dev. docker.yml builds the images and the GitHub Release: gh run watch -R {REPO}')


def main(argv):
    argv, start = list(argv), None
    if '--from' in argv:
        i = argv.index('--from')
        start = argv[i + 1] if len(argv) > i + 1 else ''
        del argv[i:i + 2]
        if not start or start.startswith('--') or argv[:1] != ['cut']:
            raise SystemExit(__doc__)
    flags = {a for a in argv if a.startswith('--')}
    args = [a for a in argv if not a.startswith('--')]
    unknown = flags - {'--dry-run', '--no-ci-check', '--early', '--old-screenshots'}
    if not args or args[0] not in ('cut', 'promote') or unknown:
        raise SystemExit(__doc__)
    try:
        if start:
            cut_from(start, args[1] if len(args) > 1 else None, dry='--dry-run' in flags, ci='--no-ci-check' not in flags,
                pictures='--old-screenshots' not in flags)
        elif args[0] == 'cut':
            cut(args[1] if len(args) > 1 else None, dry='--dry-run' in flags, ci='--no-ci-check' not in flags,
                pictures='--old-screenshots' not in flags)
        else:
            promote(dry='--dry-run' in flags, early='--early' in flags)
    except Refused as e:
        raise SystemExit(f'Not released: {e}')


if __name__ == '__main__':
    main(sys.argv[1:])
