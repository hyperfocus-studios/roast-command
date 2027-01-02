# Contributing

1. Read `CONTRACT.md` (who owns what, and the interfaces) and `AGENTS.md` (how to work here).
2. Set up: Python 3.14, then `python -m pip install -r requirements.txt`.
3. Make your change on a branch. Run `python scripts/check.py --quick` and the test files
   for what you changed; CI runs the rest on the pull request.
4. Open a pull request against `master` and fill in the template. If the change is visible on a
   page (layout, colors, wording, a number on screen), add before and after screenshots of each view that
   changed, and one at phone width when the phone page changes. If a change reworks wording in many places, list the
   before and after text instead, and add screenshots only where the new text wraps or changes the layout.

No hardware is needed for most work: `python -m roastcmd.server --demo --open` plays a simulated
cook, and the dashboard pages load from fixtures with `?fixture=1`.

`python scripts/check.py` runs lint and the unit tests (it needs `ruff`, which `requirements.txt` does not
install). Add `--all` for the browser tests and the backtest that CI also runs. `--coverage` shows how much of
`roastcmd/` the unit tests cover (`python -m pip install -r requirements-dev.txt` first; it never fails, and it
cannot be combined with `--all`).
Before asking for a review, `python scripts/pr_ready.py` checks your committed branch and PR description for what reviews
keep finding (screenshots, backtest numbers, conflicts with master and the open PRs). It only reports.
Separately, the repo rules in `check.py` print a note when a commit uses an email address that is new to the
project, so a work address does not leak into your commits. Fix the last commit with
`git config user.email ...` and `git commit --amend --no-edit --reset-author`.

Found a problem you are not fixing? Open an issue with the steps to reproduce it. Questions and ideas go in
[Discussions](https://github.com/hyperfocus-studios/roast-command/discussions).

By sending a pull request you agree that your change is released under the project's license, the
[AGPL-3.0, version 3 only](LICENSE). You keep the copyright on what you wrote.
Fixes for 0.2.x are copied from `master` into the 0.2 branch, which is released under the MIT license. When a fix of
yours is copied there, you also offer that copy under the MIT license.

## Releasing

Versions are `MAJOR.MINOR.PATCH` and follow the milestones (`v0.2 Hardening` is released as
`0.2.0`). The number lives in `roastcmd/__init__.py`.

1. Open a pull request that sets `__version__` to the new number, and merge it. For a new minor version (0.3),
   the same pull request also updates the image tag in `compose.yaml` (for example `:0.2` to `:0.3`).
2. Tag that commit on `master` and push the tag:

   ```
   git switch master && git pull
   git tag -a v0.2.0 -m "v0.2.0"
   git push origin v0.2.0
   ```

   The Release workflow refuses a tag whose commit is not on `master` or a `release/*` branch, or whose four
   required checks are not green, so tag a merged commit after CI has finished. A signed tag (`git tag -s`) is
   welcome but not required.
3. The Release workflow runs the tests and the backtest again, publishes a GitHub release, and then builds and
   pushes the container image for that tag. Its notes are generated from the merged pull requests, grouped
   by label, so label pull requests before merging them.

If the tag does not look like `vX.Y.Z` or `vX.Y.Z-rc.N`, the tag and `__version__` disagree, or a check fails, nothing is published. If only the image job fails, the
release is already made (a draft, for a stable tag): use "Re-run failed jobs" (not "Re-run all jobs", which stops at the existing release). Release tags are
protected: once pushed, a `v*` tag cannot be deleted, moved or force-pushed, and there are no
bypass actors. So check before you push the tag: `__version__` is the number you are tagging, `master`
is up to date, and `python scripts/check.py --all` passes. If the workflow fails anyway and the
cause was not in the code (a failed download, a GitHub outage), re-run the failed run from the Actions
page. Otherwise, fix the problem in a pull request that also raises `__version__` to the next patch
version, and tag that. If the tag itself was a mistake, a repository admin can lift the tag rule for
as long as it takes to remove it.

### Release candidates and release branches

A tag cannot be taken back, and the container image is only really tested once it is built from a tag. So for a
release with changes that need a real run (a new minor version, anything touching Docker or the release workflow),
publish a release candidate first and tag the stable version only when the candidate has passed.

1. **Cut the branch.** Run **Actions > Release start > Run workflow**. It works out the version, cuts `release/X.Y`
   from `master`, sets `__version__` and the image tag in `compose.yaml`, runs CI on the branch and opens a
   "Release X.Y.Z" issue with the commands for the rest and a line saying how the version was chosen. The version is
   master's `__version__` (Release after moves it on after each release), which must be above the newest stable tag. The
   milestones and the labels on the merged pull requests only cross-check it: if the milestone names another version, or
   the labels ask for more (a feature in a patch), the issue says so, and you check that before tagging. To override, pick
   a `bump` or type a `version`. By hand it is the same: branch from an up-to-date `master` as `release/X.Y` and push it.
   Pushes to `release/**` run the same checks as `master`. From now on only fixes go on the branch.
2. **Tag the candidate.** The branch already has `__version__` at the final number (`0.3.0`, not an rc number) and
   `compose.yaml` on the `X.Y` image. Release start tags the first candidate by itself when CI on the branch is green (box
   `auto_rc`); for a later candidate, or with the box off, run **Actions > Release tag > Run workflow** with kind `rc`.
   It checks the version, the image tag, the required checks and that no pull request into the branch is open, then
   tags `vX.Y.Z-rc.N` on the tip and starts the Release workflow (by hand: tag it and push the tag, as the checklist
   says). The workflow runs the same checks, publishes a
   GitHub **pre-release** (never the latest release) and pushes the image tagged `X.Y.Z-rc.N` only: `latest` and
   the `X.Y` tag do not move. The `compose.yaml` attached to a candidate names its exact tag, and the generated
   notes list everything since the last stable release. If CI on that commit is still running, was cancelled or
   failed, the workflow stops: wait for it (or re-run it from Actions > Tests > Run workflow), then re-run the
   Release workflow.
3. **Test the real image.** **Release verify** starts by itself when the Release workflow ends: it pulls the image with
   no login, checks both platforms and the tags, scans it with Trivy and runs `scripts/qa_docker.py` on it, then
   ticks the checklist issue and writes the result there. Run the rest of the Docker check list below (the bind mount
   and the volume backup on real hardware) on a machine that is not your development machine
   (`docker pull ghcr.io/hyperfocus-studios/roast-command:X.Y.Z-rc.N`).
4. **Fix on `master` first.** A fix found in testing is merged to `master` through a normal pull request, then copied
   to the branch with `git cherry-pick -x <commit>` in a pull request into `release/X.Y`. The `-x` records where it
   came from. Then tag `vX.Y.Z-rc.2` and test again.
5. **Release.** When a candidate passes, run **Release tag** with kind `final`. It refuses unless the newest candidate is
   on the tip of the branch, its release was published and Release verify passed on its image; then it waits for an
   approval (environment `release`) and tags `vX.Y.Z` on that same commit. The release's image is the candidate's own
   image, given the new tags (not built again), so what you tested is what ships. The release is a **draft**: read the generated notes, edit them and publish it
   after Release verify has passed on the final image (or tick `publish` on Release tag and Release verify publishes it by itself;
   watchers of the repository are emailed the notes at publish time). Merge nothing
   else first. The branch stays for patches. **Release after** then opens the pull request that moves master to the next
   version and `compose.yaml` to the new image; merging it closes the checklist issue.

A **hotfix** for a release already out is the same shape: fix on `master`, cherry-pick to `release/X.Y`, tag
`vX.Y.Z+1` (or an rc first if the fix is risky). **Actions > Release hotfix start** does the set-up: it works out the
next patch of the newest release line (or the `line` you type, like `0.2`), creates `release/X.Y` from the newest
stable tag if it does not exist, sets `__version__`, runs CI and opens the checklist. A pull request into `release/**`
fails its check unless every commit is a `cherry-pick -x` of a commit on `master` (label it `release-only` for the
rare change that is only for the branch, such as the version). A patch of an older line is never marked the latest
release and never moves the image's `latest` tag.

A **bad release** is never deleted or moved. **Actions > Release yank** (a dry run unless you turn that off, and it
waits for an approval) marks its GitHub release as withdrawn with your reason, points `:latest` and `:X.Y` back at the last
good image and opens the roll-forward issue. The one-time setup of all this (environment, permissions, the optional
token) and what to do when a step stops is in [docs/RELEASING.md](docs/RELEASING.md).

Two rules to know. **Release start cuts from `master` only while the branch does not exist.** Once `release/X.Y` exists,
later patches (0.2.3 after 0.2.2) are cherry-picks only, so they cannot pick up unreleased work from `master`; Release
start says so and points to Release hotfix start. **Release hotfix start stops if its starting tag is older than the
release candidate rules** (a tag made before them, like v0.2.1, has a release workflow that would refuse an rc tag):
use Release start for the first release of a line that way, as for 0.2.2. If a start workflow stops part-way after it
made the branch, run it again: it carries on when the branch already has that version and there is no tag. A **roll forward** is always a new patch version. Never
move or reuse a tag.

**Docker check list** (a candidate must pass all of it; a patch release that only changes docs can skip it):

- It pulls with no login and shows healthy within about 15 seconds, as user 10001.
- A folder with only `compose.yaml` and `example.env` works: `docker compose up -d`, page answers 200.
- The links in `docker compose logs` are correct (the placeholder, or `ROAST_PUBLIC_URL` when set).
- An unknown `Host` gets 421, a cross-origin POST gets 403, and a missing or wrong key gets 403.
- Start a cook with the API, send readings, restart the container, resume the cook, export it, and check that a
  volume backup (`tar`) works.
- A bind-mounted `./data` folder works after `chown 10001:10001 data`.
- Tear it all down and check that nothing is left over.
