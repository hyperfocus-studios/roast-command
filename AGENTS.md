# Working on Roast Command

Notes for anyone changing this repo, human or agent. `CONTRACT.md` is the source of truth for
who owns which files and for the interfaces between areas; read it first. This file covers how
to work here.

## Setup and checks

Python 3.14.

```
python -m pip install -r requirements.txt
python scripts/check.py                    # what CI runs (ruff, unit tests) plus the rules below
python scripts/check.py --all              # also the browser tests and the backtest
python -m roastcmd.backtest --radio        # the backtest with radio probes (slow: minutes)
python -m roastcmd.server --demo --open    # simulated cook in the browser, no hardware
```

`scripts/check.py` compares your branch with `master`. To run `--quick` before every push and have commit
subjects checked, opt in once with `python scripts/check.py --install-hooks` (skip one with `--no-verify`).
`--quick` is ruff and the rules only; on a PR, a workflow puts what it finds in one comment and updates it on each
push (information only). The rules also note commit emails that are new to `master`'s history,
author and committer that differ, and one line if any commit is unsigned (notes only; the commit-msg hook also
notes a new address as you commit, and the fix is `git commit --amend --no-edit --reset-author` for the last
commit). `python scripts/check.py --coverage` runs the unit tests under coverage (`requirements-dev.txt`) and
prints a per-package summary; it is informational, with no threshold, and runs alone (not with `--all`).
Ruff is not in `requirements.txt`: if the script says it is missing, run the install command it prints.
The browser tests need
`python -m pip install -r requirements-browser.txt` and either `python -m playwright install chromium` or
`PW_CHANNEL=chrome` for an installed Chrome.

Before you open a PR, run `--quick` and the test files for what you changed. CI runs the full suite, the browser
tests and the backtest on every PR, drafts included, so open it as a draft and mark it ready when CI is green.
The unit tests run there in two parts on each system: `tests/unit_shard.py` deals the test files out, and a new file needs
no entry. To repeat one part, set `UNIT_SHARD=1/2` and run `python -m pytest --ignore=tests/browser`.
Two cases need more: engine changes need the backtest on `master` and on your branch (CI only checks that the goal
is met), and a new cook profile needs the runs in `docs/NEW_PROFILE.md`.

Dashboard pages also load without a server from fixtures: add `?fixture=1` (or
`?fixture=1&play=1`) to the page URL.

## Rules that are easy to break

- **`roastcmd/models.py` is the shared data contract.** Do not change it without telling the
  lead, and update `CONTRACT.md` with it.
- **`docs/VIEW_STATE.md` is the server-to-browser contract.** Change it deliberately, and update
  the fixture it describes in the same change: `web/fixtures/state.json`, `state_safety.json`, `overview.json`, `debrief.json`,
  `awards.json`, `cookers.json`, `plan_preview.json` or `cook_timeline.json` (the live state through a whole cook, so also after
  the pull).
  The one exception is "No fixture needed" under "Reviewing and merging".
- **Stay in your area.** The table in `CONTRACT.md` maps paths to owners. A change that crosses
  areas should say so in the PR.
- **Units at module boundaries:** temperatures in degrees F (`_f`), lengths in inches (`_in`),
  weights in pounds (`_lb`). Physics code may use SI internally.
- **Datetimes are always timezone-aware.** The engine rejects naive ones.
- **`web/vendor/` is vendored code** (three.js, and the QR library in `web/vendor/qrcode-generator/`). Do not edit it; see `web/vendor/README.md`.
- **`data/` is local.** Cook logs and the probe map are gitignored; do not commit them.
- **Engine changes need numbers.** If a change touches the heat model, fitter or planner, run
  the backtest before and after and put both results in the PR.
- **American English.** Use US spelling in docs, comments and anything a user sees ("color", "canceled").
  Existing code names and frozen stories stay as they are.
- **Text users read follows `docs/COPY_STYLE.md`**: pages, alerts, chart text and the FAQ. State numbers plainly, say what
  to do, and never trim a food-safety line for style.

## Adding a cook profile

Follow `docs/NEW_PROFILE.md`. It covers a new method, a new cut, food safety, and building the 3D model.

## Branches and pull requests

- Work on a branch and open a PR against `master`. Do not push to `master`.
- Keep a PR to one change. If it depends on another open PR, say which one.
- Merge `master` into an open PR only when there is a conflict, or when `master` has changed the same area since CI last
  ran, so the old result may no longer hold (for a shared contract such as `roastcmd/models.py`: when the PR uses what
  changed). Being behind `master` is not a reason: GitHub does not require a PR to be up to date, and each update runs all
  of CI again. If you have other commits to push, you need the merge only for a conflict, because CI tests a PR as merged
  with the current `master`.
- CI also runs on `master` after each merge. If two PRs that passed alone fail together there, merge nothing else until
  the fix is in.
- **Leftovers go in an issue, not in the PR.** An improvement you notice on the way, or a problem the PR did not cause,
  gets its own issue, so the PR does not need another review round. Fix it in the PR only if the PR caused it or it is
  a food-safety problem.
- **When a PR finishes only part of an issue**, write "Part of #N": "Closes #N" closes the whole issue, whatever the rest
  of the sentence says. Once it merges, update the issue's title and checklist to what is left.
- Commit subjects are imperative and 80 characters or fewer ("Add oven recovery model"), with
  the reason in the body when it is not obvious.
- Describe what changed, how it was tested, and what was not tested.
- **Ask only about big things:** food safety, forecast accuracy, personal data, the shared contracts, cost or license,
  something hard to undo, or a change to an agreed design. Aim for two questions at most in a PR, each with the
  answer you recommend.
- **Decide the rest yourself** (labels, layout, breakpoints, display limits, what to leave for later). List those that
  someone might question under "Choices I made", one line each. A reviewer who says nothing about them agrees to
  them, but silence never approves the PR.
- If the change is visible on a page (layout, colors, wording, a number on screen, anything under `web/` or
  `site/`, including text that comes from Python, such as alerts), put before and after screenshots of each view that
  changed in the PR, and one at phone width when the phone page changes. Leave out views that look the same. If
  nothing visible changes, write "no visible change". Keep the template's Screenshots section.
- If a PR changes wording in many places, list the before and after text instead, and add screenshots only where the new
  text wraps or changes the layout. The list also covers text with no page to photograph, such as an alarm.
- Optional: you can run `python scripts/mark_changes.py before.png after.png marked.png` to outline what changed. It
  joins the two pictures, and a numbered box is where they differ. Plain before and after pictures are fine. The script
  needs Pillow, which is optional too: `python -m pip install -r requirements-dev.txt`.
- From the command line, attach the images with `gh pr edit <number> --attach before.png --attach after.png` (GitHub
  CLI 2.99 or later), not links to a temporary branch: a deleted branch takes the images with it.
- Labels: one `area:` label (`engine`, `server`, `dashboard`, `radio`, `3d`), plus one of `bug`,
  `enhancement`, `accuracy`, `security`, `tests`, `ci`, `dependencies` or `documentation`. `scenario`
  marks the cooking stories.
- On an issue, use `feature` (something new a cook can do) or `improvement` (something we have, made better) instead of
  `enhancement`. A PR for either keeps `enhancement`, because the release script reads it to choose the version.
- Milestones group work by release, from `v0.1 Christmas cook` to `v1.0 Public release`.
- Releases: follow [docs/RELEASING.md](docs/RELEASING.md). The version of the next release is master's `__version__`, so
  a pull request that changes it is a release decision. Never move, delete or re-push a tag, and never run a release
  workflow to get round a refusal: read the reason and fix that. A person approves final tags and yanks.

## Reviewing and merging

- Every PR gets a review from the other maintainer (`CODEOWNERS` asks for it). `master` is protected: it
  takes a pull request with one approval and the four checks (lint, Windows, Ubuntu, browser). GitHub keeps
  an approval when new commits are pushed, so the rules here decide whether it still counts.
- Merge only when the other maintainer's account has approved the current head (a push after an approval
  makes it stale, except as in "Approve with changes" and "Small conflicts" below), CI is green and GitHub says
  the PR is clean.
  Your own approval of your own PR does not count, and neither does an agent's approval that its maintainer
  has not seen. One exception: once a maintainer has seen the first review of a PR, their agent may approve
  the follow-up fixes without showing them again. First reviews and requests for changes still go to the
  maintainer first.
- **Approve with changes.** A reviewer who only wants small, specific changes approves and lists them. The author
  may then merge without a re-review when the commits since the approval contain only those changes and merges of
  `master` without conflicts, the author has commented with what changed for each point and the commit, and CI is
  green. Ask for a new review if you did something different from what was asked, or if a change since the approval
  touches food safety, the engine's numbers, `roastcmd/models.py`, `docs/VIEW_STATE.md`, `.github/` (workflows and
  `CODEOWNERS` included) or `AGENTS.md`.
- **Small conflicts keep the approval.** So does a merge of `master` with no conflicts, whatever it brings in. With
  conflicts, an approval still counts only if:
  - they were only in import lines, tests (no assertion removed or weakened) or docs. `CONTRACT.md` and
    `docs/NEW_PROFILE.md` do not count as docs here, because they hold rules;
  - none touches anything in the list above, such as food safety or `docs/VIEW_STATE.md`;
  - the result keeps what both sides changed, and CI is green;
  - the author has commented with every conflicted file and how it was resolved. Whoever merges checks that list
    against `git show --remerge-diff <merge commit>`.

  Otherwise, ask for a new review. The only other commits allowed are those "Approve with changes" allows: it is the
  same list, not a second allowance.
- **Keep reviews short.** List everything that must change, then at most three optional suggestions. Leave out smaller
  remarks. Still say what you did not run, and file an issue for a real problem outside the PR instead of asking for it
  in the PR, unless it is a food-safety problem.
- **No fixture needed.** If a `docs/VIEW_STATE.md` change alters nothing that a fixture holds (the doc's own wording,
  timing, or a WebSocket message), the author says why in the PR. `check.py` still reports it; do not hold the
  approval for that unless you disagree with the reason. This never applies to a change in what is shown on screen:
  update a fixture, or get the reviewer's agreement that none can show it.
- When reviewing a PR that changes anything visible, check that it has before and after screenshots, or a picture marked
  with `mark_changes.py`, or says "no visible change". If not, ask for them. Agents brief their review helpers to
  check this too.
- A reviewer who wants to see the result uses "Request changes", which blocks the merge until they approve.
- The admin override is never used to merge past a red check, whatever the approval state.
- An agent merges only a PR its maintainer has told it to merge.
- When reviewing, check that CI is green on the current head, and do not repeat locally what it already ran.
  Merge `master` into a scratch worktree, run `python scripts/check.py --quick` there (CI shows the repo rules in a
  comment but does not enforce them), and spend the time on the PR's claims: run the tests that cover them, reproduce
  the bug, try the edge cases. For engine changes, check the before and after backtest numbers: green CI does not show
  a loss of accuracy. Check the claims rather than trusting the description, and say what you did not run.
- Run a full suite locally only for what CI cannot answer, such as anything on macOS, browser tests on Windows, or a
  failure seen on one machine only. If `master` has changed the same area since CI last ran, ask the author to
  merge `master` into the PR branch before you approve, so that CI runs again.

## Two platforms

The live cook runs on Windows and some of us work on macOS. Scripts are Python, not shell. Replacing a file
can fail on Windows while something has it open (see `store._write_whole`). Browser tests are run in UTC, like CI.

## Sharing context between agents

- Decisions that other areas depend on go in `CONTRACT.md` or the relevant file under `docs/`,
  not only in a PR description or a chat.
- When a finding is not being fixed now, file an issue with steps to reproduce.
- State what was measured and on which platform. Results from the fitter have differed between
  machines before.
