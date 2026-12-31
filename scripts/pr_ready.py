"""Run before asking for a review: the problems reviews keep finding by hand (#532, first slice).

    python scripts/pr_ready.py                  check this branch against origin/master and the open PRs
    python scripts/pr_ready.py --body-file d.md check the PR description in d.md (default: the open PR for this branch)
    python scripts/pr_ready.py --no-prs         skip the open-PR lookup (no network, no gh)

It only reports, and reads committed work (HEAD), so commit first (a note says when the tree is not clean). It never pushes, posts or changes your branch or files (it does fetch other PRs' commits, with
`git fetch`, to try them). Exit code 1 means an ERROR; NOTEs are advice. Plain Python, no packages; the open-PR lookup
needs the `gh` command, and is skipped with a note without it. Text conflicts are what git merge-tree sees; two PRs can
still break each other without one. What this does not do yet: undo each change and see if a test notices.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402  (same folder; check.py has git(), find_base(), rules(), subjects(), Finding)

Finding = check.Finding
REPO = "hyperfocus-studios/roast-command"
REMOTE = "origin"

SEEN_PREFIXES = ("web/", "site/")
NOT_SEEN = ("web/vendor/", "web/fixtures/")
SHOT = re.compile(r"!\[[^\]]*\]\(|<img\b|user-attachments|pr-shots|\.(png|jpe?g|gif|webp)\b", re.I)
NO_VISIBLE = re.compile(r"no\s+visible\s+change", re.I)
NO_FIXTURE = re.compile(r"no\s+fixture\s+(?:is\s+|are\s+)?(?:needed|required)", re.I)
BEFORE_AFTER = re.compile(r"\bbefore\b.*\bafter\b|\bafter\b.*\bbefore\b", re.I | re.S)
BACKTEST = re.compile(r"backtest", re.I)
# a line of added JS that probably sets text a person reads
COPY_JS = re.compile(r"textContent|innerText|innerHTML|placeholder|aria-label|\.title\s*=|\btitle:|`[^`]*[A-Za-z]{2,} [A-Za-z]{2,}"
                     r"|['\"][A-Z][a-z]+ [a-z]+[^'\"]*['\"]")
CONSTANT = re.compile(r"^([A-Z][A-Z0-9_]*VERSION[A-Z0-9_]*)[ \t]*=[ \t]*([^#\n]+?)[ \t]*(?:#.*)?$", re.M)


def strip_comments(body: str) -> str:
    """The template's <!-- hints --> mention "no visible change" and screenshots; they are not the author's words."""
    return re.sub(r"<!--.*?-->", "", body or "", flags=re.S)


def seen_files(files) -> list[str]:
    return sorted(f for f in files if f.startswith(SEEN_PREFIXES) and not f.startswith(NOT_SEEN))


def description(files: set[str], body: str | None) -> list[Finding]:
    """The description against the changed files. `body` None means there is none to read."""
    out: list[Finding] = []
    engine = [f for f in check.ENGINE_FILES if f in files]
    seen = seen_files(files)
    if body is None:
        if engine or seen:
            out.append(Finding("note", "No PR description to read (none open for this branch; use --body-file). "
                                       "Not checked: backtest numbers and screenshots."))
        return out
    text = strip_comments(body)
    if engine and not BACKTEST.search(text):
        out.append(Finding("error", f"The heat model, fitter or planner changed ({', '.join(engine)}) but the description "
                                    "does not mention the backtest. Run `python -m roastcmd.backtest` on master and on "
                                    "this branch and put both results in the PR."))
    if seen and not SHOT.search(text) and not NO_VISIBLE.search(text):
        words = BEFORE_AFTER.search(text) is not None   # before/after in words: AGENTS.md allows it, a person checks it
        out.append(Finding("note" if words else "error", f"This touches something a person sees ({', '.join(seen[:3])}"
                                    f"{', ...' if len(seen) > 3 else ''}) but the description has no screenshots and "
                                    "does not say \"no visible change\"."
                                    + (" It does give before and after in words; check that is enough." if words else "")))
    return out


def claims_no_change(files: set[str], added: dict[str, list[str]], body: str | None) -> list[Finding]:
    """The description says "no visible change" but a stylesheet, page or visible-looking string changed.

    `added` maps a web/ or site/ path to its added lines. A stylesheet or page changing is a flag by itself; for
    scripts only a line that looks like it sets text counts, so a refactor does not trip it."""
    if body is None or not NO_VISIBLE.search(strip_comments(body)):
        return []
    hits = []
    for f in seen_files(files):
        if f.endswith((".css", ".html")):
            hits.append(f)
        elif f.endswith((".js", ".mjs")) and any(COPY_JS.search(line) for line in added.get(f, [])):
            hits.append(f + " (text)")
    if not hits:
        return []
    return [Finding("note", "The description says \"no visible change\" but these changed: " + ", ".join(hits[:5])
                    + (", ..." if len(hits) > 5 else "") + ". Fine for a refactor with pixel diffs or one page only; otherwise add before and after screenshots.")]


def constants(text: str) -> dict[str, str]:
    """Version-like constants (RULES_VERSION = 10) assigned at the top level of a Python file."""
    return {m.group(1): m.group(2).strip() for m in CONSTANT.finditer(text or "")}


def collisions(base: dict[str, str], mine: dict[str, str], theirs: dict[str, str]) -> list[str]:
    """Constants both sides moved off the base value: equal new values are a collision, unequal ones a conflict."""
    out = []
    for name in sorted(mine.keys() & theirs.keys()):
        if mine[name] == base.get(name) or theirs[name] == base.get(name):
            continue
        if mine[name] == theirs[name]:
            out.append(f"{name} is set to {mine[name]} in both (it was {base.get(name, 'new')})")
        else:
            out.append(f"{name} is {mine[name]} here and {theirs[name]} there (it was {base.get(name, 'new')})")
    return out


def conflict_files(output: str) -> list[str]:
    """Paths from `git merge-tree --write-tree --name-only`: line 1 is the tree, then the conflicted paths, then a blank."""
    lines = output.split("\n")[1:]
    files = []
    for line in lines:
        if not line.strip():
            break
        files.append(line.strip())
    return files


def merge_tree(a: str, b: str) -> list[str] | None:
    """Conflicted paths when merging b into a (no checkout, nothing written but objects), [] if clean, None if it failed."""
    r = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", a, b], cwd=check.ROOT,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0:
        return []
    if r.returncode == 1:
        return conflict_files(r.stdout) or ["(a conflict)"]
    return None


def read_at(ref: str, path: str) -> str:
    try:
        return check.git("show", f"{ref}:{path}")
    except RuntimeError:
        return ""


def added_lines(base: str, paths: list[str]) -> dict[str, list[str]]:
    if not paths:
        return {}
    fork = check.git("merge-base", base, "HEAD").strip()
    out: dict[str, list[str]] = {}
    cur = None
    for line in check.git("diff", "-U0", fork, "HEAD", "--", *paths).splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:]
        elif line.startswith("+") and not line.startswith("+++") and cur:
            out.setdefault(cur, []).append(line[1:])
    return out


def refresh_base(base: str, network: bool) -> list[Finding]:
    """Fetch master when `base` is a remote branch, so the conflict check is not run on an old copy."""
    if not base.startswith(REMOTE + "/"):
        return []
    if not network:
        return [Finding("note", f"{base} was not fetched (--no-prs); it may be old, so a conflict with master can be missed.")]
    try:
        check.git("fetch", "-q", REMOTE, base[len(REMOTE) + 1:])
    except RuntimeError as e:
        return [Finding("note", f"could not fetch {base} ({e}); it may be old, so a conflict with master can be missed.")]
    return []


def open_prs() -> list[dict]:
    r = subprocess.run(["gh", "api", f"repos/{REPO}/pulls?state=open&per_page=100", "--jq",
                        "[.[] | {number, title, ref: .head.ref, sha: .head.sha, body}]"],
                       cwd=check.ROOT, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "gh failed")
    return json.loads(r.stdout)


def against_prs(base: str, prs: list[dict], mine: set[str]) -> list[Finding]:
    out: list[Finding] = []
    mine_consts = {f: constants(read_at("HEAD", f)) for f in mine if f.endswith(".py")}
    for pr in prs:
        label = f"#{pr['number']} ({pr['title'][:50]})"
        try:
            check.git("fetch", "-q", REMOTE, f"pull/{pr['number']}/head")
            sha = check.git("rev-parse", "FETCH_HEAD").strip()
        except RuntimeError as e:
            out.append(Finding("note", f"could not fetch PR {label}: {e}"))
            continue
        bad = merge_tree("HEAD", sha)
        if bad is None:
            out.append(Finding("note", f"could not try this branch against PR {label}."))
            bad = []
        else:   # not yours: what that PR already has with master, and what this branch already has with master
            skip = set(merge_tree(base, sha) or []) | set(merge_tree("HEAD", base) or [])
            bad = [f for f in bad if f not in skip]
        if bad:
            out.append(Finding("note", f"text conflict with open PR {label} in: {', '.join(bad[:5])}."))
        common = check.git("merge-base", "HEAD", sha).strip()
        for path, mc in sorted(mine_consts.items()):
            tc = constants(read_at(sha, path))
            if not tc:
                continue
            for line in collisions(constants(read_at(common, path)), mc, tc):
                out.append(Finding("note", f"shared constant with open PR {label}: {path}: {line}. "
                                           "Whichever merges second needs a new value."))
    return out


def run(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="branch to compare with (default origin/master, then master)")
    ap.add_argument("--body-file", help="the PR description as a file (default: the open PR for this branch)")
    ap.add_argument("--no-prs", action="store_true", help="skip the open-PR lookup and the checks against other PRs")
    a = ap.parse_args(argv)

    base = check.find_base(a.base)
    if base is None:
        print("No origin/master or master to compare with.")
        return 1
    findings: list[Finding] = refresh_base(base, not a.no_prs)
    tracked, untracked = check.changed_files(base)
    files = tracked | untracked
    branch = check.git("rev-parse", "--abbrev-ref", "HEAD").strip()
    head = check.git("rev-parse", "HEAD").strip()

    body = Path(a.body_file).read_text(encoding="utf-8") if a.body_file else None
    prs: list[dict] = []
    if not a.no_prs:
        try:
            prs = open_prs()
        except (RuntimeError, OSError, ValueError) as e:
            findings.append(Finding("note", f"open PRs not read ({e}); skipped the checks against them."))
    own = [p for p in prs if p["sha"] == head or p["ref"] == branch]
    if body is None and own:
        body = own[0]["body"] or ""
    others = [p for p in prs if p not in own]

    print(f"== PR ready? (this branch since {base})")
    for f in check.rules(tracked, untracked):   # models/CONTRACT, VIEW_STATE/fixture, vendor, data
        if f.level != "error":
            continue
        if f.text.startswith("docs/VIEW_STATE.md changed but no fixture") and NO_FIXTURE.search(strip_comments(body)):
            f = Finding("note", f.text + " The description says no fixture is needed; check the reason.")
        findings.append(f)
    if check.git("status", "--porcelain").strip():
        findings.append(Finding("note", "The working tree is not clean. Most checks read committed work, but the file "
                                        "rules also count uncommitted files, so commit first and run this again."))
    findings += check.subjects([s for s in check.git("log", "--format=%s", f"{base}..HEAD").split("\n") if s])
    findings += description(files, body)
    findings += claims_no_change(files, added_lines(base, seen_files(files)), body)

    bad = merge_tree("HEAD", base)
    if bad is None:
        findings.append(Finding("note", f"could not try this branch against {base} (needs git 2.38 or newer)."))
    elif bad:
        findings.append(Finding("error", f"text conflict with {base} in: {', '.join(bad[:8])}. Merge it in "
                                         "(`git merge`, not rebase) and resolve. Then run this again: until then a clash "
                                         "in the same file with another PR can be hidden."))
    if others:
        findings += against_prs(base, others, tracked)
    elif not a.no_prs and not prs:
        findings.append(Finding("note", "no other open PRs to try."))

    for f in findings:
        check.emit(f"   {f.level.upper()}: {f.text}")
    if not findings:
        print("   ok")
    print("\nNot checked here: that the new tests notice each change, and that the description matches the diff in "
          "words (including \"Fixes #N\" lines). Read the diff once as the reviewer.")
    return 1 if any(f.level == "error" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(run())
