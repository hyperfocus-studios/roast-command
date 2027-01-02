# Releasing

How a release goes out, in the order you click. The rules behind it (why candidates, why roll forward) are in
[CONTRIBUTING.md](../CONTRIBUTING.md), "Release candidates and release branches" and in
[ADR 0002](adr/0002-release-process.md). This page is the short version, the one-time setup, and what to do when a step stops.

## The flow

Everything is **Actions > (workflow name) > Run workflow** on `master`, unless it says it runs by itself.

| # | You | What happens |
|---|---|---|
| 1 | **Release start** (leave the inputs alone) | Works out the version, cuts `release/X.Y`, sets `__version__` and the image tag in `compose.yaml`, runs CI, opens the "Release X.Y.Z" checklist issue. |
| 2 | Fix what testing finds on `master`, copy it to the branch with `cherry-pick -x` | Only fixes go on the branch. |
| 3 | Nothing: Release start runs **Release tag**, kind `rc`, when CI on the branch is green (box `auto_rc`; off, or after a fix, run it yourself) | Checks the branch, then tags `vX.Y.Z-rc.N` and starts **Release**: tests, backtest, a pre-release, the image `X.Y.Z-rc.N`. It only makes the first candidate: if one exists, Release start does not tag another. |
| 4 | Nothing: **Release verify** is started by the end of Release | Pulls the image with no login, checks amd64 and arm64 and the tags, scans it, runs `scripts/qa_docker.py`, ticks the checklist, says the result on the issue. |
| 5 | Run the rest of the Docker check list by hand | The bind mount and the volume backup, on a machine that is not the development machine. |
| 6 | **Release tag**, kind `final`, then approve it | Refuses unless a candidate passed on this very commit. After the approval it tags `vX.Y.Z` and starts **Release**: a **draft** release, and the tags `X.Y.Z`, `X.Y` and `latest` pointed at the **candidate's own image** (same digest, nothing rebuilt; `scripts/promote_image.py`). It builds only when no candidate was built from this commit. |
| 7 | Nothing: **Release verify** is started again | The same checks on the final image, that `:X.Y` and `:latest` moved to it, and that it is the candidate's image. |
| 8 | Read the generated notes in the draft release, edit them, **publish** it. Or tick `publish` on Release tag (step 6) and Release verify publishes it by itself | People who watch the repository are emailed the notes when it is published, and editing them later does not correct the email: publish without reading them only when the generated notes are fine as they are. |
| 9 | Nothing starts it but Release verify: approve the pull request **Release after** opened (it merges itself when its checks pass; by hand if auto-merge is off) | Master moves to the next version and `compose.yaml` to the new image; the checklist issue closes, unless the release is still a draft: then the pull request only refers to the issue, and you close it after publishing. |

A hotfix is the same from step 2, starting with **Release hotfix start** instead of Release start.

If a release turns out bad, run **Release yank** (see below). The fix is always the next patch version.

## One-time setup

1. **Environment `release`** (Settings > Environments > New environment, named exactly `release`: the workflows use that
   name, and a different one is silently made with no protection). A final tag and a real yank wait for it. Set:
   - **Required reviewers**: on, with you and Mike. Turn on "Prevent self-review" if the person who starts a release
     must not be the one who approves it (with two maintainers, then the other one approves).
   - **Allow administrators to bypass configured protection rules**: off, or the approval does not stop an admin.
   - **Deployment branches and tags**: "Selected branches and tags", add `master`. The workflows are run from `master`.
   - **Wait timer**: none. **Secrets and variables**: none for now (see the note on `RELEASE_TOKEN` below).
2. **Actions may open pull requests** (Settings > Actions > General > "Allow GitHub Actions to create and approve pull
   requests"). Release after needs it. An organization can switch this off for all its repositories (Organization settings >
   Actions > General), and then it is greyed out here. Without it, Release after still makes the branch and says so on the
   checklist issue with a link to open the pull request by hand; or set `RELEASE_TOKEN` and it opens the pull request itself.
   Also set **Allow auto-merge** (Settings > General > Pull Requests): Release after then turns on auto-merge for that pull
   request, and it merges by itself after its checks and the approval the ruleset asks for. Without it, merge it by hand.
3. **Tags.** The ruleset "Protect release tags" must let the workflow create tags, or you need a token (next point).
   A tag pushed with the workflow's own token does not start other workflows, so Release tag starts Release itself with
   `gh workflow run release.yml --ref <tag> -f publish=true`. That run only works on a tag, never on a branch.
4. **Optional: the secret `RELEASE_TOKEN`.** A fine-grained token for this repository with Contents, Pull requests,
   Issues and Actions read and write. With it, tags and pull requests are made as a person would make them: the tag push
   starts Release, and the pull request starts its own checks. Set it if step 3 or the checks on the Release after pull
   request give you trouble. Do not give it more than that.
5. **Recommended: a GitHub App for the release workflows** (instead of `RELEASE_TOKEN`). The App is private: install it
   only on this repository, and it is not listed anywhere. Tokens it makes last about an hour and are made per run.
   - Create it under the organization (Organization settings > Developer settings > GitHub Apps > New). Name
     for the organization, not this repository (say `Roast Command Mess Sergeant`; names are unique across GitHub and become the
     bot's login, `roast-command-mess-sergeant[bot]`). The App can serve other repositories of the organization, but each one needs its own
     install and its own `release-app` environment. The key is the same everywhere, so rotate it
     in every repository. Homepage the organization or this repository, **untick Webhook > Active**, "Where can this be installed":
     **Only on this account**.
   - Repository permissions: **Contents** read and write, **Pull requests** read and write, **Issues** read and write,
     **Metadata** read. Nothing else (no step uses Actions, and not Workflows). Each job asks for a token with only what it
     uses: Release tag, contents; Release after, contents, pull requests and issues.
   - Generate a private key (it downloads a `.pem`), then install the App on this repository only.
   - Settings > Environments > New environment `release-app`: no reviewers, Deployment branches "Selected branches and
     tags": `master`. Add the secret `RELEASE_APP_PRIVATE_KEY` (the whole `.pem`) to that environment. Add the **variable**
     `RELEASE_APP_ID` (the App ID, not secret) under Settings > Secrets and variables > Actions > Variables. Make the
     environment before the first run: GitHub creates `release-app` with no protection if a workflow names it first.
   - Rulesets: **do not** put the App on the bypass list of **Protect master**. GitHub's auto-merge ignores a bypass (only a
     direct merge call uses it), so it would not remove the approval, and it would let the App's token merge past every rule,
     the four checks included. The App opens the pull request, so either maintainer approves it: one click per release.
     Leave **Protect release tags** as it is, unless its tag push is refused (then add the App there).
   - Delete the `.pem` from your machine once it is stored. If a person who had the key leaves, generate a new key and
     remove the old one (the App's settings page).
   Without `RELEASE_APP_ID` the workflows use `RELEASE_TOKEN`, then the workflow's own token, as before. With the App: Release
   tag pushes the tag as the App (a tag push starts Release), Release after opens the bump pull request as the App (which
   starts its own checks), and it turns on auto-merge only when the pull request changes nothing but `roastcmd/__init__.py`
   and `compose.yaml`; the pull request then waits for the one approval the ruleset asks for. **With the App the explicit
   starts do not run** (the last job of Release and the last step of Release verify act only for a run started by the
   workflow's own token), so Release verify and Release after start from the `workflow_run` triggers alone. If one does not
   start, run it by hand with the tag: Actions > Release verify (or Release after) > Run workflow. Only the manual Tests and
   Lint runs on the bump branch still happen.
6. **The image must be public** (Packages > roast-command > Package settings > Visibility). Release verify pulls it
   with no login, on purpose.
7. **The four required checks** named in `release.yml` and `release-tag.yml` (`pytest (windows-latest)`,
   `pytest (ubuntu-latest)`, `unused and undefined names`, `browser smoke test`) must match the "Protect master" ruleset.
8. **Announcements (optional).** `announce.yml` says when a release is published or drafted, when a release workflow
   fails, and when a scheduled run (weekly backtest, image scan, CodeQL) fails. To get the lines in Discord, make a
   server, then for each channel: Channel settings > Integrations > Webhooks > New Webhook. Save the addresses as two
   repository secrets (plain repository secrets, not in `release-app`, because tag runs cannot use an environment
   limited to `master`):
   - `DISCORD_WEBHOOK_ALERTS`: a private channel for the maintainers. Failures, cancellations, failed scheduled runs,
     and "passed Release verify, a draft is waiting".
   - `DISCORD_WEBHOOK_ANNOUNCEMENTS`: a public channel. Only "X is published". If it is not set, those lines go to the
     alerts channel, and a failure never goes to the public one.

   Without either secret nothing is posted. A failed scheduled run also opens one issue per workflow, assigned to both
   maintainers, and adds a comment to it on each new failure. The checklist issue stays the record of a release.

## Rulesets

Rulesets (not the older branch protection rules) hold the branch rules. **Protect master** needs a reviewed pull request
and the four required checks. **Protect release branches** (`release/**`) blocks deleting and force-pushing, and does
not require a pull request, because Release start and Release hotfix start push to it. **Protect release tags**
(`v*`) blocks deleting, moving and updating a tag. **Reserved hotfix and roll-forward branches** (`hotfix/**`,
`rollforward/**`) blocks force-pushing only, and is for branch names nothing creates yet: a hotfix and a roll-forward
both happen on `release/X.Y`. It does not block deleting, so an ordinary fix branch that happens to be named
`hotfix/...` can still be cleaned up.

## When a step stops

- **Release tag says a check is red or missing.** Start CI on the tip of the branch (Actions > Tests > Run workflow, ref
  `release/X.Y`, and the same for Lint), wait, run it again.
- **Release tag says a pull request is open.** Merge or close it. Nothing open may target the branch when you tag.
- **Release tag says the milestone still has open issues** (final only). Finish them or move them to a later milestone.
  The checklist issue of the release is labeled `release-tracking` and is not counted; give the same label to an issue
  like "v0.3.0 release testing" that stays open until the release ships. The box `ignore_open_milestone` is for a
  reason you can say out loud, not for those.
- **Release tag says the candidate is on another commit.** The branch moved after the candidate. Tag a new candidate.
- **A candidate failed (Release or Release verify).** Read the log. Fix on `master`, copy to the branch, tag the next
  candidate. Never move a tag. To run Release verify again on the same tag: Actions > Release verify > Run workflow with the tag.
- **The final release failed (Release or Release verify).** The tag `vX.Y.Z` exists and is never moved, and Release tag will
  not make another candidate for that version. If the cause was not in the code (a runner, the registry), re-run the failed
  jobs of the run that failed (for a failed Release, the Release run, not the Release verify run that reports it). If it
  was, run **Release yank** on `vX.Y.Z` (it puts `:latest` and `:X.Y` back on the last good image), then **Release hotfix
  start** for the next patch. If Release yank refuses because the release or the image does not exist, Release stopped
  before it moved any image tag: there is nothing to put back, so go straight to Release hotfix start. The image job has
  promoted the candidate's image, or stopped before building anything, when it cannot read it: it does not build a new
  image that nobody tested when a candidate is on the commit, so running it again is safe.
- **A start workflow stopped half way.** Run it again; it carries on from the branch it made. Release after does too.
- **A patch of an older line.** When you publish the draft by hand, tick "Set as the latest release" only if no newer release exists: GitHub does not keep that on a draft. With `publish` ticked, Release verify decides it (latest only for the newest stable tag).
- **Release tag stops with "no open issue ... to record the request to publish on".** For every final, the box of that run is recorded as the label `release-publish` on the checklist issue before the tag is made: put there when `publish` is ticked, taken off when it is not (so an old run or a hand-added label never publishes unread notes). If that cannot be done, nothing is tagged. Open the issue (Release start does), or untick `publish`.
- **Release verify fails with "no open issue" on a stable tag.** The release was not published and Release after was not started. Publish the draft by hand, then run Release after with the tag.
- **Release failed, ran out of time, or could not start Release verify on a tag that Release tag started.** The last job of Release comments on the checklist issue, because Release verify does not start after a run started that way. Its `release` job has 25 minutes (it took 10 to 11 for v0.3.0).
- **Auto-merge of the Release after pull request starts no push workflows on `master`** (Tests, Lint) unless `RELEASE_TOKEN` or an App made the merge: the pull request's own checks already passed. A patch of the old line, `release/0.3`, has the old `release.yml`: start Release verify by hand for it.

## Yank

**Release yank** with the tag and one sentence of reason. It is a dry run unless you turn that off: read the plan in the
run summary first. The real run waits for the approval, marks the release as withdrawn (a pre-release with your reason at
the top of the notes), makes the newest earlier good release the latest one, points `:latest` and `:X.Y` back at the last
good image if they named the bad one, and opens the issue with the roll-forward steps. It does **not** delete the tag or
the image `:X.Y.Z`: a pinned compose file keeps working, and the notice tells people not to use it.

## For an agent

All of it can be driven with `gh`, with a token that can run workflows and read Actions. The approvals stay with a person.

```
gh workflow run release-start.yml                     # step 1
gh workflow run release-tag.yml -f kind=rc            # step 3
gh workflow run release-tag.yml -f kind=final         # step 6, then a person approves
gh run list --workflow release-verify.yml --limit 3   # step 4 and 7; the title of each run names its tag
gh release view vX.Y.Z --json isDraft                 # step 8: true until a person (or Release verify, with `publish`) publishes it
```

Every workflow refuses, with the reason on the run page, rather than doing half of the job. If one refuses, read the reason
and fix that; do not look for another way round it. Never move, delete or re-push a tag.

## Good to know

The approval gates the button, not the tag: anyone with write access can still push `vX.Y.Z` by hand, and that publishes
(the Release workflow still checks the commit, CI and the version). That is fine for two maintainers. To make the approval
binding, add a "creation" rule to the tag ruleset with a GitHub App as the only bypass actor and push tags as that App.

## Not automated

- Reading and publishing the release notes (step 8, unless `publish` was ticked) and approving a final tag or a yank (step 6, Release yank): a person decides.
- The hardware parts of the Docker check list (step 5), and anything that needs a real radio or probe.
- Announcing the release anywhere.
