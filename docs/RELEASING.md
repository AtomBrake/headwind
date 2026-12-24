# Releasing Headwind

How work gets from a branch into a release, and from a beta into a stable. `scripts/release.py` does the git side; this says when to run it
and what to check first. Follow it word for word, and fix this document wherever it turns out to be wrong.

## Branches

| Branch | What's on it | How it moves |
|---|---|---|
| `dev` | Everything merged and waiting for the next release. Worktrees branch from it, and pull requests go against it. | Merges and pushes, as `main` used to. |
| `main` | Released code only: its head is always the newest beta or stable. | Only `scripts/release.py`, which fast-forwards it to `dev` (a beta) or adds the one promotion commit (a stable). |
| `release/<major>.<minor>` | Fixes to a stable after `dev` has moved on. Made only when one is needed. | A fix, then `scripts/release.py cut` on it. |

`main` is never pushed to by hand, and nothing goes to `main` first, hotfixes included: a fix lands on `dev` and goes out as the next
beta, or, for a stable, on its `release/` branch as well. So `main` never has a commit `dev` lacks, and every release is a fast-forward,
one history with no merge commits on `main`. `release.py cut` refuses if that's ever not so.

The ruleset **Protect main** blocks force pushes and deletion on `main`, `dev` and `release/*`. There's no pull-request or status-check
rule, so `dev` takes direct pushes.

## Version numbers

`version.py` is the one place the version is written. Semver: `MAJOR.MINOR.PATCH`, a beta with a suffix.

- The first stable is `1.0.0`, and the betas before it are `1.0.0-beta.1`, `1.0.0-beta.2` and so on. The project's own `0.x` stopped at
  `0.7.77-beta`; upstream's rewrite already used 0.8 and 0.9, so this one skips them.
- After a stable, the next feature release starts at `1.1.0-beta.1`. A fix to a stable is `1.0.1`, with no beta.
- Versions are compared by semver's rule (`services/versions.py`): `beta.2` before `beta.10`, and a release after all its betas.
- The iPhone app checks the server's API level (`/api/v1/ping`), not its version, so a version change doesn't affect it.

On `dev`, `version.py` holds the last release cut from it. A `:dev` image says it's a dev build of that version, and which commit.

## Channels and images

Every image is published to `ghcr.io/atombrake/headwind` and `docker.io/atombrake/headwind` for amd64 and arm64 by `.github/workflows/docker.yml`,
which runs the tests and a smoke test of the image first. `scripts/image_tags.py` picks the tags.

| Tag | Follows | Built from |
|---|---|---|
| `:latest` | The newest stable. | A `v*` tag without a suffix, if it's the newest stable. |
| `:1`, `:1.0` | The newest stable of that major or minor version. | The same. A fix to an older line moves only its own `:1.0`. |
| `:beta` | The newest release, beta or stable, so nobody on it is left behind once a stable comes out. | Any `v*` tag that's the newest of all. |
| `:<version>` | That one release. | Its `v*` tag. |
| `:dev` | What's coming in the next release. It can break. | Each push to `dev`, unless it only changes files the image leaves out, such as `docs/`, `ios/` and `CHANGELOG.md` (`paths-ignore` in `docker.yml`). |
| `:sha-<commit>` | One `dev` build. On `ghcr.io` only. | The same. |

The image's labels (`org.opencontainers.image.version`, `.revision`, `.source`) say the version (or `dev`), the commit and this repository.
Its `/app/build.json` says whether it's a release or a `dev` build, which Settings shows.

**The update check** (Settings → Updates → **Check for update**, `routes/settings.version_check`) reads this repository's published
GitHub Releases. A Release is published only after its images are pushed, so nobody is told about a version they can't pull yet. The
**Release channel** beside it chooses what it offers: **Stable**, the releases without a suffix, **Beta**, all of them, or **Dev**, the
newest `:dev` image, which is the commit of the last successful `docker.yml` run on the `dev` branch, compared with the commit the running
build was made from (`/app/build.json`). It starts as the running build's own: a suffix means Beta, a `:dev` build Dev. A `:dev` build that
chooses Beta is offered only releases newer than the version it's built from; a build that doesn't say its commit can't follow Dev, and
says so. Changing it doesn't change the image: the page says which tag to run.

The check also runs by itself once a day (`services/update_check.py`, a loop of the worker's), six hours after one that couldn't reach
GitHub, and straight away after a change of channel. Its last answer is kept in `UpdateCheck`; while it's newer, every page shows a notice
saying so, until the update or **Not now**, which hides that version but not a later one. **Check every day** turns the daily check and
the notice off. Never in demo mode.

**Who runs what:** the live server runs `:beta`, so it's the first place a beta is used for real. The public demo runs `:latest` once there
is a stable, and `:beta` until then. Never run `:dev` on data without a backup: a database a `dev` build has changed may not open on the
release before it (`SchemaTooNew`).

## CHANGELOG.md

Each change adds its lines under `## [Unreleased]` at the top, on `dev`, in the commit that makes the change, under `### Added`,
`### Changed`, `### Fixed` or `### Security`. A database step is said in its entry, with whether an older version can still open the
database. `release.py cut` renames the section to `## [<version>] - <date>`, and refuses if it's missing or empty. Its body becomes the
GitHub Release's notes (`scripts/github_release.py`).

A stable's section sums up every beta since the last stable, grouped, links each beta's Release, and has a `### Database` part when the
database changed since the last stable (`release.py promote` writes it, from the betas' sections and the number of steps). Stable users read
one section per upgrade.

## Before every release

1. Everything for it is merged into `dev` and pushed, and **tests.yml** has passed on `dev`'s head (the script checks).
2. Run the `:dev` image on a test instance against a copy of real data, never the only copy: start it, sign in, open the dashboard, an
   activity, the heatmap, Settings and its Status and logs page, and run a sync (on a copy with nothing to sync from, run a job from Status and logs instead, such as **Check now** for named storms). Several of the local instances can take it at once. The first start
   migrates the copy; check the log for the steps it ran.
   ```bash
   docker pull ghcr.io/atombrake/headwind:dev
   docker run -d --name headwind-dev -p 5099:5001 -v <a copy of a data folder>:/data ghcr.io/atombrake/headwind:dev
   ```
3. Run the tests as CI does: `PYTHONWARNDEFAULTENCODING=1 python -m pytest tests -q -n auto` (not with `-p no:warnings`).
4. The README and the pages under `docs/` say what this release changes (each line of `## [Unreleased]` that a user would notice), and the screenshots are current
   (`scripts/screenshots.py`; look at each before committing).
5. `## [Unreleased]` in CHANGELOG.md has every change in it.

## Cutting a beta

On a clean checkout of `dev` that matches `origin/dev`:

```bash
python3 scripts/release.py cut --dry-run      # every check, and the version it would release; pushes nothing
python3 scripts/release.py cut                # or: cut 1.0.0-beta.1 (the first of the new scheme is named by hand)
```

It commits `Release <version>` (version.py and the CHANGELOG heading), pushes `dev`, fast-forwards `main` to it, and pushes the tag
`v<version>`. Then `docker.yml` builds the images and publishes the GitHub Release as a pre-release. Watch it with `gh run watch -R
AtomBrake/headwind`, then pull `:beta` on the live server.

If the image build fails, fix it on `dev` and cut the next beta. Don't move or delete a pushed tag.

## Promoting a beta to stable

A beta becomes the stable of the same number (`1.0.0-beta.3` becomes `1.0.0`), the same code. Promote it when all of these hold:

- It's the beta `main` holds, and it has run for at least a week on the live server and on the test instances, against real data.
- No P1 bug that loses or miscounts data is open against it.
- A database from the last stable upgrades to it: its empty schema is in `tests/fixtures/schema_<version>.sql`, with a test like
  `test_an_upstream_0_5_database_reaches_the_latest_step` in `tests/test_migrations.py`. (For `1.0.0`, the upstream tests stand in.)
- The upstream move test (TODO.md, **Test moving from upstream's newest release**) still passes.

On a clean checkout of `dev`:

```bash
python3 scripts/release.py promote --dry-run  # prints the CHANGELOG section it would add: read it
python3 scripts/release.py promote
```

In a temporary worktree of `main`, it drops the suffix from version.py and adds the stable's CHANGELOG section, commits `Release
<version>`, pushes `main` and the tag, and then merges `main` into `dev` and pushes `dev`, so the next cut can fast-forward again. If the
merge stops on the CHANGELOG, keep both sections, commit, and push `dev`. `docker.yml` then builds `:<version>`, `:latest`, `:1.0`, `:1`
and `:beta`, and publishes the Release as **Latest**.

Afterwards, on `dev`: add `tests/fixtures/schema_<version>.sql` (the schema of a new, empty database of this version) and a test that it
reaches the latest step, for the next promotion. `--early` skips the week's wait; use it only for a release that fixes something urgent.

## A fix to a stable

When a stable needs a fix and `dev` has moved on to the next betas:

```bash
git switch -c release/1.0 v1.0.0      # once, from the stable's tag; push it, and the ruleset covers it
# fix it there, or git cherry-pick the fix from dev; add a ## [Unreleased] section with it to CHANGELOG.md
git push origin release/1.0
python3 scripts/release.py cut 1.0.1
```

`cut` on a `release/` branch takes only that line's next patch version and leaves `main` alone. The fix must be on `dev` too: cherry-pick
it there if it started on the release branch, and copy its CHANGELOG lines into `dev`'s `## [Unreleased]`. A fix released this way is
`:1.0` (and `:latest` and `:1` only if it's the newest stable).

## GitHub Releases

`docker.yml`'s last job publishes each tag's Release once the images are pushed (`scripts/github_release.py`): its CHANGELOG section as
the notes, a beta marked as a pre-release, the newest stable marked **Latest**. Nothing is uploaded to it beyond GitHub's own source
archives: the Docker image is the one way to install.
