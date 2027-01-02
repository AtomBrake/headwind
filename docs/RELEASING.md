# Releasing Headwind

This document tells you how work goes from a branch into a release, and from a beta into a stable release. `scripts/release.py` does the git work. This document tells you when to run it
and what to check first. Do each step exactly as written. If this document is wrong, correct it.

## Branches

| Branch | Contents | How it changes |
|---|---|---|
| `dev` | All merged work for the next release. Worktrees start from it, and pull requests go to it. | Merges, usually of [a batch of finished branches](DEVELOPMENT.md#merge-finished-branches-in-a-batch), and pushes. |
| `main` | Released code only. Its head is always the newest beta or stable release. | Only `scripts/release.py` changes it. For a beta, the script fast-forwards it to `dev`, or to [an earlier commit of `dev`](#a-beta-without-the-newest-work). For a stable release, it adds the one promotion commit. |
| `release/<major>.<minor>` | Fixes to a stable release after `dev` moved on. Make it only when you need it. | A fix, then `scripts/release.py cut` on it. |

Never push to `main` by hand, and never put a change on `main` first. This rule includes hotfixes.

A fix goes on `dev` and comes out in the next
beta. A fix for a stable release goes on its `release/` branch also. Thus `main` never has a commit that `dev` does not have. Each release is a fast-forward,
and `main` has one history without merge commits. If this is not true, `release.py cut` refuses to run.

The ruleset **Protect main** prevents force pushes and deletion on `main`, `dev` and `release/*`. There is no rule for pull requests or status
checks, so you can push directly to `dev`.

## Version numbers

The version is only in `version.py`. It uses semver: `MAJOR.MINOR.PATCH`, and a beta has a suffix.

- The first stable release is `1.0.0`. The betas before it are `1.0.0-beta.1`, `1.0.0-beta.2` and so on. The `0.x` versions of this project stopped at
  `0.7.77-beta`. This project does not use 0.8 and 0.9, because the rewrite of the original project already used them.
- After a stable release, the next feature release starts at `1.1.0-beta.1`. A fix to a stable release is `1.0.1`, without a beta.
- Headwind compares versions with the semver rule (`services/versions.py`): `beta.2` is before `beta.10`, and a release is after all its betas.
- The iPhone app checks the API level of the server (`/api/v1/ping`), and not its version. Thus a version change has no effect on the app.

On `dev`, `version.py` has the last release that came from it. A `:dev` image shows that it is a dev build of that version, and shows its commit.

## Channels and images

`.github/workflows/docker.yml` publishes each image to `ghcr.io/atombrake/headwind` and `docker.io/atombrake/headwind`, for amd64 and arm64.
Before that, it runs the tests and a smoke test of the image. `scripts/image_tags.py` selects the tags.

| Tag | What it follows | Its source |
|---|---|---|
| `:latest` | The newest stable release. | A `v*` tag without a suffix, if it is the newest stable release. |
| `:1`, `:1.0` | The newest stable release of that major or minor version. | The same. A fix to an older line moves only its own `:1.0`. |
| `:beta` | The newest release, beta or stable. Thus its users also get a stable release when it comes out. | Any `v*` tag that is the newest of all. |
| `:<version>` | That one release. | Its `v*` tag. |
| `:dev` | The contents of the next release. It can fail. | Each push to `dev`, unless it changes only files that are not in the image, such as `docs/`, `ios/`, `android/` and `CHANGELOG.md` (`paths-ignore` in `docker.yml`). |
| `:sha-<commit>` | One `dev` build. On `ghcr.io` only. | The same. |

The labels of the image (`org.opencontainers.image.version`, `.revision`, `.source`) contain the version (or `dev`), the commit and this repository.
`/app/build.json` in the image shows if it is a release or a `dev` build. Settings shows this value.

**The update check** (Settings → Updates → **Check for update**, `routes/settings.version_check`) reads the published
GitHub Releases of this repository. `docker.yml` publishes a Release only after it pushes the images. Thus Headwind never offers a version that users cannot pull yet. The
adjacent **Release channel** sets what the check offers:

- **Stable**: the releases without a suffix.
- **Beta**: all releases.
- **Dev**: the newest `:dev` image. This is the commit of the last successful `docker.yml` run on the `dev` branch. The check compares it with the commit of the current
  build (`/app/build.json`).

The initial value is the channel of the current build: a suffix means Beta, and a `:dev` build means Dev. If a `:dev` build uses the
Beta channel, the check offers only releases that are newer than its version. A build without a commit cannot follow Dev, and
the page tells you this. The channel does not change the image. The page tells you which tag to run.

The check also runs automatically (`services/update_check.py`, a loop of the worker):

- one time each day
- six hours after a check that could not connect to GitHub
- immediately after you change the channel.

`UpdateCheck` keeps the last answer. While the answer is newer than the current version, each page shows a notice. The notice goes after the update or
after **Not now**, which hides that version but not a later one. **Check every day** turns off the daily check and
the notice. The check never runs in demo mode.

**Who runs what:** the live server runs `:beta`, so it is the first real use of a beta. The public demo runs `:latest` when there
is a stable release, and `:beta` until then. Never run `:dev` on data without a backup. The release before it possibly cannot open a database that a `dev` build changed
(`SchemaTooNew`).

## CHANGELOG.md

**When you make a change:** add its lines under `## [Unreleased]` at the top, on `dev`, in the same commit. Use `### Added`,
`### Changed`, `### Fixed` or `### Security`. If the change adds a database step, tell this in the entry, and tell if an older version can still open the
database. Write the entry in Simplified Technical English ([the rules](WRITING.md)). Never change the entries of a released version.

**Just before a beta:** write a short overview as the first part of `## [Unreleased]`, below the heading `### TL;DR`. A user must see from it what is new, without the full list.

- Write 3 to 8 bullets, each in one or two short sentences. Start with the new features, then the changes, then the important corrections.
- Tell the user what they must do, for example to update the server before the apps.
- Leave out database steps, API levels and small corrections. These stay in the entries below.

```markdown
## [Unreleased]

### TL;DR
- **New: a Workout builder.** It makes strength and flexibility workouts from your goals and your equipment.
- **Changed:** the dashboard shows your training plan.

### Added
```

`release.py cut` refuses if this part is not there or has no bullets. The overview is for new releases. Do not add it to a version that is already released. A fix on a `release/` branch does not need it.

**When you make a release:** `release.py cut` changes the section heading to `## [<version>] - <date>`. If the section is missing or empty, it refuses. The text of the section becomes the
notes of the GitHub Release (`scripts/github_release.py`).

**The section of a stable release** is a summary of all betas since the last stable release, in groups. It has a link to the Release of each beta. If the
database changed since the last stable release, it also has a `### Database` part. `release.py promote` writes the section from the sections of the betas and the number of steps. It puts the overviews of the betas together at the top. Thus the users of stable releases read
one section for each upgrade.

## Before every release

1. Merge all the work for the release into `dev` and push it. Make sure that **tests.yml** passed on the head of `dev` (the script also checks this).
2. Run the `:dev` image on a test instance with a copy of real data. Never use the only copy.
   - Start it and sign in.
   - Open the dashboard, an activity, the heatmap, Settings, and its Status and logs page.
   - Run a sync. If the copy has nothing to sync from, run a job from Status and logs, such as **Check now** for named storms.
   - If the bar at the top of the pages shows **Update in progress**, open some pages during the corrections, and wait until they are complete.
   - Read the log to see the steps that ran, because the first start migrates the copy.

   You can use more than one of the local instances at the same time.
   ```bash
   docker pull ghcr.io/atombrake/headwind:dev
   docker run -d --name headwind-dev -p 5099:5001 -v <a copy of a data folder>:/data ghcr.io/atombrake/headwind:dev
   ```
3. Run the tests as CI does: `PYTHONWARNDEFAULTENCODING=1 python -m pytest tests -q -n auto` (not with `-p no:warnings`).
4. Make sure that the README and the pages in `docs/` describe the changes in this release. Include each line of `## [Unreleased]` that a user would see. Each new page or feature needs a picture.
   - Add a shot to `SHOTS` in `scripts/screenshots.py`, and put the picture in `docs/SCREENSHOTS.md` and in the page that describes the feature. If the demo has no data for it, add the data to `scripts/screenshot_data.py`.
   - Pictures of the phone apps are in `docs/screenshots-apps/`. `scripts/screenshots.py` does not take them: they come from the UI tests, with generated data. Take a new one if the screen changed.
   - Run `demo/brouter.sh start`, because the route planner needs it. Then take all the pictures: `python3 scripts/screenshots.py --build <a demo build that passed its audit> --python <a Python with requirements.txt>`. Use only generated data.
   - Look at each picture. If one is wrong, correct the cause and take it again with `--only <name>`.
   - Run `python3 scripts/screenshots.py --checked`. It writes in `docs/screenshots/checked.json` which pages the pictures show. Commit this file with the pictures.

   `release.py cut` refuses if this was not done after the last release, or if a file in `templates/` or `static/` changed after it. It lists these files. If a change is not visible in a picture, look at the pictures of that page and run `--checked` again. `--old-screenshots` ignores this check. Use it only if Tom says so.
5. Make sure that `## [Unreleased]` in CHANGELOG.md has all the changes, and that it starts with the [overview](#changelogmd).
6. Make sure that the routes of Zwift are up to date. `scripts/release.py` tells you in its dry run, for a beta and for a stable. Servers get new routes themselves each week, but a new server starts with the routes in the release. If zwift-data has a newer version:
   - For a beta: merge the open pull request with new routes, or run `python3 scripts/zwift_routes.py` and `tests/test_zwift_routes.py`, and push to `dev`. Then cut the beta.
   - For a stable: it has the same code as its beta. To include the new routes, cut a new beta first.

## Cutting a beta

Use a clean checkout of `dev` that agrees with `origin/dev`:

```bash
python3 scripts/release.py cut --dry-run      # every check, and the version it would release; pushes nothing
python3 scripts/release.py cut                # or: cut 1.0.0-beta.1 (the first of the new scheme is named by hand)
```

The script does these steps:

1. It commits `Release <version>` (version.py and the CHANGELOG heading).
2. It pushes `dev`, and fast-forwards `main` to it.
3. It pushes the tag `v<version>`.

Then `docker.yml` builds the images and publishes the GitHub Release as a pre-release. Monitor it with `gh run watch -R
AtomBrake/headwind`. Then pull `:beta` on the live server.

If the image build fails, correct the fault on `dev` and cut the next beta. Do not move or delete a tag that you pushed.

### A beta without the newest work

Use `--from` to release an earlier state of `dev`, for example if the newest work needs more tests. Find the commit in the first-parent history, which shows each merge into `dev`:

```bash
git log --first-parent --oneline origin/dev
python3 scripts/release.py cut --from <commit> --dry-run
python3 scripts/release.py cut --from <commit>
```

Do **Before every release** for that commit, and not for the head of `dev`. Its image is `ghcr.io/atombrake/headwind:sha-<commit>`, with the first 7 characters of the commit. If the merge of that commit made no image, choose a commit that has one.

The script does these steps in a temporary worktree:

1. It commits `Release <version>` on top of `<commit>`. The section of the release has only the CHANGELOG entries of that commit. The overview comes from the CHANGELOG of `dev`, because you write it just before the release. Write it only about the entries of that commit. The pictures must agree with that commit.
2. It merges the release into `dev`. The later entries stay below `## [Unreleased]`.
3. It pushes `main`, `dev` and the tag together. If GitHub refuses one of them, none of them changes.

The script refuses if `dev` changed the text of an entry after `<commit>`, because it cannot know which text is correct. The commit must also be after the last release.

## Promoting a beta to stable

A beta becomes the stable release with the same number and the same code. For example, `1.0.0-beta.3` becomes `1.0.0`. Promote it when all of these conditions are true:

- It is the beta on `main`. It ran for a minimum of one week on the live server and on the test instances, with real data.
- It has no open P1 bug that loses data or counts data incorrectly.
- A database from the last stable release upgrades to it. The empty schema of that release is in `tests/fixtures/schema_<version>.sql`, with a test similar to
  `test_an_upstream_0_5_database_reaches_the_latest_step` in `tests/test_migrations.py`. (For `1.0.0`, the upstream tests do this job.)
- The upstream move test (TODO.md, **Test moving from upstream's newest release**) still passes.

Use a clean checkout of `dev`:

```bash
python3 scripts/release.py promote --dry-run  # prints the CHANGELOG section it would add: read it
python3 scripts/release.py promote
```

The script does these steps:

1. In a temporary worktree of `main`, it removes the suffix from version.py and adds the CHANGELOG section of the stable release.
2. It commits `Release <version>`, and pushes `main` and the tag.
3. It merges `main` into `dev` and pushes `dev`, so that the next cut can fast-forward again.

If the merge stops on the CHANGELOG, keep the two sections, commit, and push `dev`. `docker.yml` then builds `:<version>`, `:latest`, `:1.0`, `:1`
and `:beta`, and publishes the Release as **Latest**.

After the promotion, prepare the next one on `dev`:

1. Add `tests/fixtures/schema_<version>.sql`, which is the schema of a new, empty database of this version.
2. Add a test that this schema gets to the latest step.

`--early` ignores the wait of one week. Use it only for a release with an urgent fix.

## A fix to a stable

Use this procedure when a stable release needs a fix and `dev` already has the next betas:

```bash
git switch -c release/1.0 v1.0.0      # once, from the stable's tag; push it, and the ruleset covers it
# fix it there, or git cherry-pick the fix from dev; add a ## [Unreleased] section with it to CHANGELOG.md
git push origin release/1.0
python3 scripts/release.py cut 1.0.1
```

On a `release/` branch, `cut` accepts only the next patch version of that line, and does not change `main`. The fix must also be on `dev`. If you made it
on the release branch, cherry-pick it to `dev`, and copy its CHANGELOG lines into `## [Unreleased]` on `dev`. The tag of this release is
`:1.0`. It is also `:latest` and `:1`, but only if it is the newest stable release.

## GitHub Releases

The last job of `docker.yml` publishes the Release of each tag after it pushes the images (`scripts/github_release.py`). The notes are the CHANGELOG section of the version.
A beta is marked as a pre-release, and the newest stable release is marked **Latest**. The Release has no files, except the source
archives from GitHub, because the Docker image is the only method of installation.
