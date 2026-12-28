"""Helpers for the release workflows (.github/workflows/release-start.yml, release-hotfix-start.yml and
release-branch-check.yml). The logic lives here so that it can be tested; the workflows only run git around it.

    python scripts/release_branch.py branch 0.3.0                 # prints release/0.3
    python scripts/release_branch.py set-version 0.3.0            # sets __version__ in roastcmd/__init__.py
    python scripts/release_branch.py checklist 0.3.0 [--hotfix]   # the tracking issue text
    python scripts/release_branch.py picked-from MESSAGE_FILE     # prints the commit ids a message says it came from
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
VERSION_FILE = Path(__file__).resolve().parent.parent / "roastcmd" / "__init__.py"
PICKED = re.compile(r"\(cherry picked from commit ([0-9a-f]{7,40})\)")


def parse_version(text: str) -> tuple[int, int, int]:
    m = VERSION.match(text.strip())
    if not m:
        raise ValueError(f"'{text}' is not a version like 0.3.0 (MAJOR.MINOR.PATCH, no leading v, no -rc)")
    return int(m[1]), int(m[2]), int(m[3])


def branch_for(version: str) -> str:
    major, minor, _ = parse_version(version)
    return f"release/{major}.{minor}"


def set_version(source: str, version: str) -> str:
    parse_version(version)
    new, n = re.subn(r'^__version__ = "[^"]*"', f'__version__ = "{version}"', source, count=1, flags=re.M)
    if n != 1:
        raise ValueError('no line like __version__ = "x.y.z" found')
    return new


def picked_from(message: str) -> list[str]:
    """The commits a `git cherry-pick -x` message says it was copied from."""
    return PICKED.findall(message)


def checklist(version: str, hotfix: bool = False) -> str:
    branch = branch_for(version)
    kind = "Hotfix" if hotfix else "Release"
    fix_line = ("Fix it on `master` first (normal pull request), then copy it with `git cherry-pick -x <commit>` in a "
                "pull request into `%s`." % branch)
    return f"""{kind} {version} on `{branch}`. Full steps: CONTRIBUTING.md, "Release candidates and release branches".

- [ ] CI is green on the tip of `{branch}` (the start workflow ran it; check the Actions tab).
- [ ] {fix_line} {'The fix goes in before the rc.' if hotfix else 'Only fixes go on the branch now.'}
- [ ] Tag the candidate: `git fetch origin && git tag -a v{version}-rc.1 -m "v{version}-rc.1" origin/{branch} && git push origin v{version}-rc.1`
- [ ] The Release workflow passed and published a pre-release and the image `{version}-rc.1`.
- [ ] Docker check list passed on a machine that is not the development machine (CONTRIBUTING.md).
- [ ] Release notes written (draft them from the generated list).
- [ ] Tag the release on the same commit: `git tag -a v{version} -m "v{version}" v{version}-rc.N && git push origin v{version}`
- [ ] The image answers anonymously: `docker pull ghcr.io/hyperfocus-studios/roast-command:{version}`
- [ ] Master's `__version__` is ahead of `{version}` (a normal pull request) and this issue is closed.
"""


def main(argv: list[str]) -> int:
    try:
        cmd, *rest = argv
        if cmd == "branch":
            print(branch_for(rest[0]))
        elif cmd == "set-version":
            VERSION_FILE.write_text(set_version(VERSION_FILE.read_text(encoding="utf-8"), rest[0]), encoding="utf-8")
        elif cmd == "checklist":
            print(checklist(rest[0], "--hotfix" in rest[1:]), end="")
        elif cmd == "picked-from":
            for sha in picked_from(Path(rest[0]).read_text(encoding="utf-8")):
                print(sha)
        else:
            raise ValueError(f"unknown command '{cmd}'")
    except (ValueError, IndexError, OSError) as e:
        print(f"release_branch.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
