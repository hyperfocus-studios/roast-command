"""Helpers for the release workflows (.github/workflows/release-start.yml, release-hotfix-start.yml and
release-branch-check.yml). The logic lives here so that it can be tested; the workflows only run git around it.

    python scripts/release_branch.py next-version --tags T --milestones M --labels L [--bump auto|patch|minor|major]
                                                                  [--declared MASTER_VERSION]
                                                                  # prints the version, then why (lines start with "# ")
    python scripts/release_branch.py next-hotfix --tags T [--line 0.2]
    python scripts/release_branch.py branch 0.3.0                 # prints release/0.3
    python scripts/release_branch.py set-version 0.3.0 [--file F] # sets __version__ in roastcmd/__init__.py (or in F)
    python scripts/release_branch.py version-of FILE              # prints the __version__ a file has
    python scripts/release_branch.py checklist 0.3.0 [--hotfix] [--why FILE]   # the tracking issue text
    python scripts/release_branch.py picked-from MESSAGE_FILE     # prints the commit ids a message says it came from
    python scripts/release_branch.py categorized "bug,ci"         # exit 0 if a label gives a heading in the release notes
    python scripts/release_branch.py milestone-of --milestones M 0.3.0   # the open milestone that names the version
    python scripts/release_branch.py set-image-tag 0.3.0 [--file F]   # makes the image line of compose.yaml say :0.3
    python scripts/release_branch.py image-tag-of FILE            # prints the tag the image line of a compose file has
    python scripts/release_branch.py next-rc --tags T 0.3.0       # prints the number of the next candidate (1 when none)
    python scripts/release_branch.py latest-rc --tags T 0.3.0     # prints the newest candidate tag, or nothing
    python scripts/release_branch.py previous-stable --tags T 0.3.0 [--line]   # the stable tag before it (in its line)
    python scripts/release_branch.py next-dev 0.3.0 0.3.0         # the version master moves to after a release, or nothing
    python scripts/release_branch.py tick FILE --item TEXT        # prints a checklist with the line containing TEXT ticked
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
VERSION_FILE = Path(__file__).resolve().parent.parent / "roastcmd" / "__init__.py"
STABLE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
MILESTONE = re.compile(r"^v(\d+)\.(\d+)(?:\.(\d+))?(?![\d.])")
RC_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)-rc\.(0|[1-9]\d*)$")
IMAGE_LINE = re.compile(r"^(\s*image: ghcr\.io/[^:\s]+):(\d+\.\d+)[ \t]*$", re.M)
PICKED = re.compile(r"\(cherry picked from commit ([0-9a-f]{7,40})\)")


def parse_version(text: str) -> tuple[int, int, int]:
    m = VERSION.match(text.strip())
    if not m:
        raise ValueError(f"'{text}' is not a version like 0.3.0 (MAJOR.MINOR.PATCH, no leading v, no -rc)")
    return int(m[1]), int(m[2]), int(m[3])


def stable_versions(tags: list[str]) -> list[tuple[int, int, int]]:
    """The versions of the stable tags (v0.2.1, not v0.3.0-rc.1), oldest first."""
    found = [tuple(int(n) for n in m.groups()) for t in tags if (m := STABLE_TAG.match(t.strip()))]
    return sorted(found)  # type: ignore[arg-type]


def text(v: tuple[int, int, int]) -> str:
    return ".".join(str(n) for n in v)


# The labels that put a pull request under a heading of the release notes (.github/release.yml); any other lands in
# "Other changes". `breaking` and the area: labels do not count: they say what it touches, not what kind of change it is.
NOTE_LABELS = {"security", "accuracy", "enhancement", "bug", "documentation", "ci", "tests", "dependencies", "github_actions"}


def is_categorized(labels: list[str]) -> bool:
    """Whether a pull request has a label that gives it a heading in the release notes."""
    return any(label.strip().lower() in NOTE_LABELS for label in labels)


def bump_from_labels(labels_per_pr: list[list[str]], major: int) -> str | None:
    """What the labels on the merged pull requests ask for: minor for a feature, patch for anything else.
    `breaking` asks for a major version, which before 1.0 is a minor one. None when nothing was merged."""
    if not labels_per_pr:
        return None
    every = {label.strip().lower() for labels in labels_per_pr for label in labels}
    if "breaking" in every:
        return "major" if major >= 1 else "minor"
    return "minor" if "enhancement" in every else "patch"


def apply_bump(v: tuple[int, int, int], bump: str) -> tuple[int, int, int]:
    major, minor, patch = v
    if bump == "major":
        return (major + 1, 0, 0)
    if bump == "minor":
        return (major, minor + 1, 0)
    if bump == "patch":
        return (major, minor, patch + 1)
    raise ValueError(f"bump must be auto, patch, minor or major, not '{bump}'")


def open_milestones_above(milestones: list[str], latest: tuple[int, int, int]) -> list[tuple[tuple[int, int, int], str]]:
    ahead = []
    for title in milestones:
        m = MILESTONE.match(title.strip())
        if m:
            v = (int(m[1]), int(m[2]), int(m[3] or 0))
            if v > latest:
                ahead.append((v, title.strip()))
    return sorted(ahead)


def milestone_for(milestones: list[str], version: str) -> str | None:
    """The title of the milestone that names `version` (v0.3 or v0.3.0 for 0.3.0; v0.2.2 for 0.2.2), or None."""
    want = parse_version(version)
    for title in milestones:
        m = MILESTONE.match(title.strip())
        if m and (int(m[1]), int(m[2]), int(m[3] or 0)) == want:
            return title.strip()
    return None


def next_version(tags: list[str], milestones: list[str], labels_per_pr: list[list[str]], bump: str = "auto",
                 explicit: str = "", declared: str = "") -> tuple[str, list[str]]:
    """The version for a new release cut from master, and the reasons, one per line.

    With `declared` (master's `__version__`, which Release after keeps ahead of the last release) that is the version:
    it is a file in the repository, changed in a reviewed pull request, and the tag is checked against it again later.
    A declared version that is not above the newest stable tag is refused, not guessed around. The milestones and the
    labels on the merged pull requests are only cross-checks: a disagreement is a WARNING line, never a change.
    Without `declared` (older callers) the plan is the milestones: the lowest open milestone above the newest stable tag
    names the release (v0.2.2, or v0.3 for 0.3.0); with none, the labels decide."""
    stable = stable_versions(tags)
    if not stable:
        raise ValueError("no stable tag like v0.2.1 found, so there is nothing to count from")
    latest = stable[-1]
    why = [f"newest stable tag: v{text(latest)}"]
    if explicit.strip():
        chosen = parse_version(explicit)
        if chosen <= latest:
            raise ValueError(f"{explicit} is not above the newest stable tag v{text(latest)}")
        return text(chosen), why + [f"version given by hand: {text(chosen)}"]
    wanted = bump_from_labels(labels_per_pr, latest[0])
    by_labels = apply_bump(latest, wanted) if wanted else None
    if bump != "auto":
        chosen = apply_bump(latest, bump)
        return text(chosen), why + [f"bump chosen by hand: {bump}"]
    ahead = open_milestones_above(milestones, latest)
    if declared.strip():
        chosen = parse_version(declared)
        if chosen <= latest:
            raise ValueError(f"master's __version__ is {text(chosen)}, which is not above the newest stable tag "
                             f"v{text(latest)}. Set it to the next version in a pull request, or give the version or "
                             "the bump by hand")
        why.append(f"master's __version__ says {text(chosen)}, above it")
        if chosen[2] != 0 and chosen[:2] > latest[:2]:
            why.append(f"WARNING: {text(chosen)} starts a new minor line but does not end in .0")
        if chosen[0] == latest[0] and chosen[1] > latest[1] + 1:
            why.append(f"WARNING: {text(chosen)} skips a minor version after v{text(latest)}")
        named = [t for v, t in ahead if v == chosen]
        if named:
            why.append(f"the open milestone '{named[0]}' names it too")
        elif ahead:
            why.append(f"WARNING: no open milestone names {text(chosen)}; the lowest open one above the tag is "
                       f"'{ahead[0][1]}'. Check which is right before tagging.")
        else:
            why.append(f"WARNING: no open milestone names {text(chosen)}.")
        lower = [t for v, t in ahead if v < chosen]
        if lower:
            why.append(f"WARNING: the open milestone '{lower[0]}' is for an earlier version, so that release is not out "
                       f"yet. Check that {text(chosen)} should go first.")
        if by_labels and by_labels > chosen:
            why.append(f"WARNING: the labels on the {len(labels_per_pr)} pull requests merged since then ask for "
                       f"{text(by_labels)} (a '{wanted}' change), more than master's version. Check before tagging.")
        elif not labels_per_pr:
            why.append("WARNING: no pull requests were merged since that tag.")
        return text(chosen), why
    if ahead:
        chosen, title = ahead[0]
        why.append(f"lowest open milestone above it: '{title}', so {text(chosen)}")
        if by_labels and by_labels > chosen:
            why.append(f"WARNING: the labels on the {len(labels_per_pr)} pull requests merged since then ask for "
                       f"{text(by_labels)} (a '{wanted}' change), more than the milestone. Check before tagging.")
        elif not labels_per_pr:
            why.append("WARNING: no pull requests were merged since that tag.")
        return text(chosen), why
    if by_labels is None:
        raise ValueError(f"nothing has been merged since v{text(latest)} and no open milestone names the next "
                         "version, so there is nothing to release")
    why.append(f"no open milestone above it; {len(labels_per_pr)} pull requests merged since then ask for a "
               f"'{wanted}' bump, so {text(by_labels)}")
    return text(by_labels), why


def next_hotfix(tags: list[str], line: str = "") -> tuple[str, list[str]]:
    """The next patch of a release line already out: the newest line, or `line` (like 0.2)."""
    stable = stable_versions(tags)
    if not stable:
        raise ValueError("no stable tag like v0.2.1 found, so there is nothing to patch")
    if line.strip():
        m = re.match(r"^(\d+)\.(\d+)$", line.strip())
        if not m:
            raise ValueError(f"'{line}' is not a release line like 0.2")
        want = (int(m[1]), int(m[2]))
    else:
        want = stable[-1][:2]
    in_line = [v for v in stable if v[:2] == want]
    if not in_line:
        raise ValueError(f"no stable tag in the {want[0]}.{want[1]} line; for a new minor version run 'Release start'")
    latest = in_line[-1]
    chosen = (latest[0], latest[1], latest[2] + 1)
    return text(chosen), [f"release line: {want[0]}.{want[1]}", f"newest stable tag in it: v{text(latest)}, so {text(chosen)}"]


def branch_for(version: str) -> str:
    major, minor, _ = parse_version(version)
    return f"release/{major}.{minor}"


def version_in(source: str) -> str:
    m = re.search(r'^__version__ = "([^"]*)"', source, flags=re.M)
    if not m:
        raise ValueError('no line like __version__ = "x.y.z" found')
    return m[1]


def set_version(source: str, version: str) -> str:
    parse_version(version)
    new, n = re.subn(r'^__version__ = "[^"]*"', f'__version__ = "{version}"', source, count=1, flags=re.M)
    if n != 1:
        raise ValueError('no line like __version__ = "x.y.z" found')
    return new


def image_tag_in(source: str) -> str:
    """The `X.Y` tag the image line of a compose file names."""
    found = IMAGE_LINE.findall(source)
    if len(found) != 1:
        raise ValueError(f"expected exactly one 'image: ghcr.io/...:X.Y' line, found {len(found)}")
    return found[0][1]


def set_image_tag(source: str, version: str) -> str:
    """The compose file with its image line on the minor version of `version` (0.3.1 gives :0.3)."""
    major, minor, _ = parse_version(version)
    image_tag_in(source)          # refuses a file without exactly one such line
    return IMAGE_LINE.sub(lambda m: f"{m[1]}:{major}.{minor}", source, count=1)


def candidates(tags: list[str], version: str) -> list[tuple[int, str]]:
    """The release candidates of `version` among the tags, as (number, tag), oldest first."""
    want = parse_version(version)
    found = []
    for t in tags:
        m = RC_TAG.match(t.strip())
        if m and tuple(int(n) for n in m.groups()[:3]) == want:
            found.append((int(m[4]), t.strip()))
    return sorted(found)


def latest_candidate(tags: list[str], version: str) -> str | None:
    """The newest release candidate tag of `version` (v0.3.0-rc.2), or None."""
    found = candidates(tags, version)
    return found[-1][1] if found else None


def next_rc(tags: list[str], version: str) -> int:
    found = candidates(tags, version)
    return found[-1][0] + 1 if found else 1


def previous_stable(tags: list[str], version: str, same_line: bool = False) -> str | None:
    """The newest stable version below `version` (in its own minor line when `same_line`), or None."""
    want = parse_version(version)
    below = [v for v in stable_versions(tags) if v < want and (not same_line or v[:2] == want[:2])]
    return text(below[-1]) if below else None


def next_dev(released: str, current: str) -> str | None:
    """The version master moves to once `released` is out: the next minor version, unless master is already ahead of
    it (a patch of an older line, or a version somebody set by hand), when nothing changes."""
    done, now = parse_version(released), parse_version(current)
    if now > done:
        return None
    return text((done[0], done[1] + 1, 0))


def tick(body: str, item: str) -> str:
    """The checklist with the one open line that contains `item` ticked. Refuses text that matches no open line or
    several, so a typo cannot tick the wrong box."""
    lines = body.split("\n")
    hits = [i for i, line in enumerate(lines) if line.startswith("- [ ] ") and item in line]
    if len(hits) != 1:
        raise ValueError(f"'{item}' matches {len(hits)} open lines of the checklist, expected exactly one")
    lines[hits[0]] = "- [x] " + lines[hits[0]][len("- [ ] "):]
    return "\n".join(lines)


def picked_from(message: str) -> list[str]:
    """The commits a `git cherry-pick -x` message says it was copied from."""
    return PICKED.findall(message)


def checklist(version: str, hotfix: bool = False, why: str = "") -> str:
    """The tracking issue. The workflows tick lines by part of their text (see `tick`), so the parts named in
    .github/workflows/release-verify.yml and release-after.yml must stay in these lines."""
    branch = branch_for(version)
    major, minor, patch = parse_version(version)
    kind = "Hotfix" if hotfix else "Release"
    fix_line = ("Fix it on `master` first (normal pull request), then copy it with `git cherry-pick -x <commit>` in a "
                "pull request into `%s`." % branch)
    chosen = f"\nHow {version} was chosen:\n\n" + "\n".join(f"- {line}" for line in why.splitlines() if line) + "\n" if why else ""
    # Release start sets the image tag of a new branch, and Release tag refuses a branch whose compose.yaml names
    # another one. Only a new minor version changes it; a patch stays on its line.
    compose_line = (f"- [ ] `compose.yaml` on `{branch}` names the image `:{major}.{minor}` (Release start sets it; "
                    "Release tag refuses to tag without it).\n" if patch == 0 else "")
    return f"""{kind} {version} on `{branch}`. Full steps: CONTRIBUTING.md, "Release candidates and release branches".
{chosen}
- [ ] CI is green on the tip of `{branch}` (the start workflow ran it; check the Actions tab).
- [ ] {fix_line} {'The fix goes in before the rc.' if hotfix else 'Only fixes go on the branch now.'}
{compose_line}- [ ] Tag the candidate: **Actions > Release tag > Run workflow** (version `{version}`, kind `rc`). By hand: `git fetch origin && git tag -a v{version}-rc.1 -m "v{version}-rc.1" origin/{branch} && git push origin v{version}-rc.1`
- [ ] The Release workflow passed and published a pre-release and the image `{version}-rc.N`.
- [ ] Release verify passed on the candidate (it pulls the image with no login on a clean runner and runs `scripts/qa_docker.py`). Anything it cannot check: the bind-mount and backup steps of the Docker check list in CONTRIBUTING.md, on a machine that is not the development machine.
- [ ] Tag the release on the same commit: **Actions > Release tag > Run workflow** (version `{version}`, kind `final`; it waits for an approval). By hand: `git tag -a v{version} -m "v{version}" v{version}-rc.N^{{}} && git push origin v{version}`
- [ ] Release verify passed on `v{version}`, and the image answers anonymously: `docker pull ghcr.io/hyperfocus-studios/roast-command:{version}`
- [ ] Release published with notes generated from the merged pull requests (Release verify does it once the image checks pass, unless this issue has the label `release-draft`). The notes can be edited any time after.
- [ ] Master is ahead of `{version}` (Release after opens the pull request; merging it closes this issue).
"""


def options(args: list[str]) -> dict[str, str]:
    """`--name value` pairs."""
    if len(args) % 2 or any(not a.startswith("--") for a in args[::2]):
        raise ValueError(f"expected --name value pairs, got {args}")
    return {a[2:]: v for a, v in zip(args[::2], args[1::2])}


def lines(path: str | None) -> list[str]:
    return Path(path).read_text(encoding="utf-8").splitlines() if path else []


def main(argv: list[str]) -> int:
    try:
        cmd, *rest = argv
        if cmd == "next-version":
            opts = options(rest)
            labels = [[x for x in line.split(",") if x.strip()] for line in
                      Path(opts["labels"]).read_text(encoding="utf-8").splitlines()] if "labels" in opts else []
            version, why = next_version(lines(opts["tags"]), lines(opts.get("milestones")), labels,
                                        opts.get("bump", "auto"), opts.get("version", ""), opts.get("declared", ""))
            print(version)
            for line in why:
                print(f"# {line}")
        elif cmd == "next-hotfix":
            opts = options(rest)
            version, why = next_hotfix(lines(opts["tags"]), opts.get("line", ""))
            print(version)
            for line in why:
                print(f"# {line}")
        elif cmd == "branch":
            print(branch_for(rest[0]))
        elif cmd == "set-version":
            target = Path(options(rest[1:]).get("file", VERSION_FILE))
            target.write_text(set_version(target.read_text(encoding="utf-8"), rest[0]), encoding="utf-8")
        elif cmd == "version-of":
            print(version_in(Path(rest[0]).read_text(encoding="utf-8")))
        elif cmd == "checklist":
            opts = options([a for a in rest[1:] if a != "--hotfix"])
            why = Path(opts["why"]).read_text(encoding="utf-8") if "why" in opts else ""
            print(checklist(rest[0], "--hotfix" in rest[1:], why.replace("# ", "")), end="")
        elif cmd == "categorized":          # exit code 0 when the comma-separated labels give a heading, 2 when not
            return 0 if is_categorized([x for x in rest[0].split(",") if x]) else 2
        elif cmd == "milestone-of":
            opts = options(rest[:-1])
            print(milestone_for(lines(opts["milestones"]), rest[-1]) or "")
        elif cmd == "set-image-tag":
            target = Path(options(rest[1:]).get("file", "compose.yaml"))
            target.write_text(set_image_tag(target.read_text(encoding="utf-8"), rest[0]), encoding="utf-8")
        elif cmd == "image-tag-of":
            print(image_tag_in(Path(rest[0]).read_text(encoding="utf-8")))
        elif cmd == "next-rc":
            opts = options(rest[:-1])
            print(next_rc(lines(opts["tags"]), rest[-1]))
        elif cmd == "latest-rc":
            opts = options(rest[:-1])
            found = candidates(lines(opts["tags"]), rest[-1])
            print(found[-1][1] if found else "")
        elif cmd == "previous-stable":
            same_line = "--line" in rest
            args = [a for a in rest if a != "--line"]
            opts = options(args[:-1])
            found = previous_stable(lines(opts["tags"]), args[-1], same_line)
            print(f"v{found}" if found else "")
        elif cmd == "next-dev":
            print(next_dev(rest[0], rest[1]) or "")
        elif cmd == "tick":
            opts = options(rest[1:])
            print(tick(Path(rest[0]).read_text(encoding="utf-8"), opts["item"]), end="")
        elif cmd == "picked-from":
            for sha in picked_from(Path(rest[0]).read_text(encoding="utf-8")):
                print(sha)
        else:
            raise ValueError(f"unknown command '{cmd}'")
    except (ValueError, IndexError, KeyError, OSError) as e:
        print(f"release_branch.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
