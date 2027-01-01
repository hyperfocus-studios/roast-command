"""Helpers for the release workflows (.github/workflows/release-start.yml, release-hotfix-start.yml and
release-branch-check.yml). The logic lives here so that it can be tested; the workflows only run git around it.

    python scripts/release_branch.py next-version --tags T --milestones M --labels L [--bump auto|patch|minor|major]
                                                                  # prints the version, then why (lines start with "# ")
    python scripts/release_branch.py next-hotfix --tags T [--line 0.2]
    python scripts/release_branch.py branch 0.3.0                 # prints release/0.3
    python scripts/release_branch.py set-version 0.3.0 [--file F] # sets __version__ in roastcmd/__init__.py (or in F)
    python scripts/release_branch.py version-of FILE              # prints the __version__ a file has
    python scripts/release_branch.py checklist 0.3.0 [--hotfix] [--why FILE]   # the tracking issue text
    python scripts/release_branch.py picked-from MESSAGE_FILE     # prints the commit ids a message says it came from
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
VERSION_FILE = Path(__file__).resolve().parent.parent / "roastcmd" / "__init__.py"
STABLE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
MILESTONE = re.compile(r"^v(\d+)\.(\d+)(?:\.(\d+))?(?![\d.])")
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


def next_version(tags: list[str], milestones: list[str], labels_per_pr: list[list[str]], bump: str = "auto",
                 explicit: str = "") -> tuple[str, list[str]]:
    """The version for a new release cut from master, and the reasons, one per line.

    The plan is the milestones: the lowest open milestone above the newest stable tag names the release (v0.2.2,
    or v0.3 for 0.3.0). With no such milestone, the labels on the pull requests merged since that tag decide.
    If the labels ask for more than the milestone says, that is a warning, not a change."""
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
    ahead = []
    for title in milestones:
        m = MILESTONE.match(title.strip())
        if m:
            v = (int(m[1]), int(m[2]), int(m[3] or 0))
            if v > latest:
                ahead.append((v, title.strip()))
    if ahead:
        chosen, title = min(ahead)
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


def picked_from(message: str) -> list[str]:
    """The commits a `git cherry-pick -x` message says it was copied from."""
    return PICKED.findall(message)


def checklist(version: str, hotfix: bool = False, why: str = "") -> str:
    branch = branch_for(version)
    major, minor, patch = parse_version(version)
    kind = "Hotfix" if hotfix else "Release"
    fix_line = ("Fix it on `master` first (normal pull request), then copy it with `git cherry-pick -x <commit>` in a "
                "pull request into `%s`." % branch)
    chosen = f"\nHow {version} was chosen:\n\n" + "\n".join(f"- {line}" for line in why.splitlines() if line) + "\n" if why else ""
    # Only a new minor version changes the image tag in compose.yaml. A candidate cannot show a wrong one, because the
    # release workflow rewrites the file attached to a candidate to the exact tag.
    compose_line = (f"- [ ] `compose.yaml` on `{branch}` names the image `:{major}.{minor}`. If not, fix it like any other "
                    "fix, before the candidate.\n" if patch == 0 else "")
    return f"""{kind} {version} on `{branch}`. Full steps: CONTRIBUTING.md, "Release candidates and release branches".
{chosen}
- [ ] CI is green on the tip of `{branch}` (the start workflow ran it; check the Actions tab).
- [ ] {fix_line} {'The fix goes in before the rc.' if hotfix else 'Only fixes go on the branch now.'}
{compose_line}- [ ] Tag the candidate: `git fetch origin && git tag -a v{version}-rc.1 -m "v{version}-rc.1" origin/{branch} && git push origin v{version}-rc.1`
- [ ] The Release workflow passed and published a pre-release and the image `{version}-rc.1`.
- [ ] Docker check list passed on a machine that is not the development machine (CONTRIBUTING.md).
- [ ] Release notes written (draft them from the generated list).
- [ ] Tag the release on the same commit: `git tag -a v{version} -m "v{version}" v{version}-rc.N^{{}} && git push origin v{version}`
- [ ] The image answers anonymously: `docker pull ghcr.io/hyperfocus-studios/roast-command:{version}`
- [ ] Master's `__version__` is ahead of `{version}` (a normal pull request) and this issue is closed.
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
                                        opts.get("bump", "auto"), opts.get("version", ""))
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
