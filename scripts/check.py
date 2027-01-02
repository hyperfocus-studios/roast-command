"""Run the checks CI runs, and the repo rules that are easy to forget (AGENTS.md).

    python scripts/check.py              ruff, repo rules, unit tests
    python scripts/check.py --quick      ruff and repo rules only (a few seconds)
    python scripts/check.py --browser    also the browser tests (needs requirements-browser.txt)
    python scripts/check.py --backtest   also the backtest, as CI runs it
    python scripts/check.py --all        everything
    python scripts/check.py --coverage   unit tests under coverage, with a per-package summary (never fails)
    python scripts/check.py --identity   note commit emails that are new to the project (the commit-msg hook runs it)
    python scripts/check.py --install-hooks    run --quick before each push, and check commit subjects
    python scripts/check.py --uninstall-hooks  undo that

It compares your branch with `origin/master` (or `master`; `--base` to choose). Exit code 0 means
nothing failed. It is plain Python so it works the same on Windows, macOS and Linux.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_rules  # noqa: E402  (same folder)

ROOT = Path(__file__).resolve().parents[1]
RUFF_VERSION = "0.17.8"          # keep equal to lint.yml and rules-comment.yml in .github/workflows (tests check)
MAX_SUBJECT = 80
COVERAGE_DATA = "data/analysis/coverage.data"   # data/analysis/ is gitignored, so nothing is committed
UNCHECKED_SUBJECTS = ("Merge ", "Revert ")   # git writes these; the commit-msg hook skips them too

# AGENTS.md: "Engine changes need numbers" (the heat model, fitter and planner).
ENGINE_FILES = ("roastcmd/physics.py", "roastcmd/fit.py", "roastcmd/planner.py", "roastcmd/engine.py")


@dataclass
class Finding:
    level: str   # "error" fails the check, "note" does not
    text: str


def rules(files: set[str], untracked: set[str] = frozenset()) -> list[Finding]:
    """The AGENTS.md rules a list of changed paths (repo-relative, with /) can break.

    `files` are committed, staged or modified tracked files. `untracked` are files git does not track: they
    can complete a pair (a new fixture) but are never "committed", so the data/ rule ignores them.
    """
    out: list[Finding] = []
    files = set(files)
    local = sorted(f for f in files if f.startswith("data/") and f != "data/cooks/.gitkeep")
    files |= set(untracked)
    if "roastcmd/models.py" in files and "CONTRACT.md" not in files:
        out.append(Finding("error", "roastcmd/models.py changed but CONTRACT.md did not. "
                                    "models.py is the shared contract; update both."))
    fixtures = ("web/fixtures/state.json", "web/fixtures/state_safety.json", "web/fixtures/overview.json", "web/fixtures/debrief.json",
                "web/fixtures/awards.json", "web/fixtures/cook_timeline.json", "web/fixtures/cookers.json",
                "web/fixtures/plan_preview.json")
    if "docs/VIEW_STATE.md" in files and not any(f in files for f in fixtures):
        out.append(Finding("error", "docs/VIEW_STATE.md changed but no fixture did (state.json, state_safety.json, overview.json, "
                                    "debrief.json, awards.json, cook_timeline.json, cookers.json or plan_preview.json, whichever "
                                    "the change describes). Update it in the same change."))
    vendored = sorted(f for f in files if f.startswith("web/vendor/") and f != "web/vendor/README.md"
                      and not f.startswith("web/vendor/qrcode-generator/"))   # the QR library: its own folder, not three.js (#512)
    if vendored:
        out.append(Finding("error", "web/vendor/ is vendored three.js and is not edited: " + ", ".join(vendored)))
    if local:
        out.append(Finding("error", "data/ is local and is never committed: " + ", ".join(local)))
    hit = [f for f in ENGINE_FILES if f in files]
    if hit:
        out.append(Finding("note", "The heat model, fitter or planner changed (" + ", ".join(hit) + "). Run "
                                   "`python -m roastcmd.backtest` on master and on this branch and put both "
                                   "results in the PR."))
    seen = sorted(f for f in files if f.startswith(("web/", "site/"))
                  and not f.startswith(("web/vendor/", "web/fixtures/")))
    if seen:
        out.append(Finding("note", "This touches something a person sees (" + ", ".join(seen[:3])
                                   + (", ..." if len(seen) > 3 else "") + "). Put before and after screenshots "
                                   "of each view that changed in the PR (phone width only if it changed), or say "
                                   "\"no visible change\"."))
    if any(f.startswith(".github/workflows/") for f in files):
        out.append(Finding("note", "A workflow changed. Pushing it needs a token with the `workflow` scope."))
    return out


def subjects(lines: list[str]) -> list[Finding]:
    """Commit subjects over the limit. (Imperative mood is for the reviewer.)"""
    return [Finding("error", f"commit subject is {len(s)} characters, the limit is {MAX_SUBJECT}: {s}")
            for s in lines if len(s) > MAX_SUBJECT and not s.startswith(UNCHECKED_SUBJECTS)]


@dataclass
class Commit:
    sha: str
    author: str      # emails
    committer: str
    signed: bool     # has a signature at all; whether it verifies is not checked
    subject: str


FIX_IDENTITY = ("Fix: `git config user.email <the address you use for this project>`, then for the last commit "
                "`git commit --amend --no-edit --reset-author`. Older or already pushed commits need more care: "
                "ask before rewriting them.")


def _fine(email: str) -> bool:
    return email.lower().endswith("@users.noreply.github.com") or email.lower() == "noreply@github.com"


def identity(commits: list[Commit], known: set[str] | None) -> list[Finding]:
    """Notes about who made the commits. Never errors, so a first-time contributor is not blocked.

    `known` is every author and committer email in the base branch's history, or None when that history is
    not all here (a shallow clone): then the "new address" note is skipped.
    """
    out: list[Finding] = []
    seen = {e.lower() for e in known} if known is not None else None
    reported: set[str] = set()   # one note per new address, naming its first commit
    for c in commits:
        if seen is not None:
            for email in dict.fromkeys((c.author, c.committer)):
                if email and not _fine(email) and email.lower() not in seen | reported:
                    reported.add(email.lower())
                    out.append(Finding("note", f"commit {c.sha} ({c.subject}) is by {email}, an address that is not "
                                               f"in the base branch's history. If it is not the one you use for this "
                                               f"project, it is probably a leak. " + FIX_IDENTITY))
        if c.author.lower() != c.committer.lower() and not _fine(c.committer):
            out.append(Finding("note", f"commit {c.sha} ({c.subject}) has author {c.author} but committer "
                                       f"{c.committer}."))
    unsigned = [c for c in commits if not c.signed]
    if unsigned:   # one line per run: someone who never signs would otherwise get one per commit
        out.append(Finding("note", f"{len(unsigned)} of {len(commits)} commits are not signed, starting with "
                                   f"{unsigned[0].sha} (`git commit -S` signs; ignore this if you do not sign)."))
    return out


def known_emails(base: str) -> set[str] | None:
    """Author and committer emails in `base`'s history, or None if the clone is shallow (history missing)."""
    if git("rev-parse", "--is-shallow-repository").strip() == "true":
        return None
    return {e for e in git("log", "--format=%ae%n%ce", base).split() if e}


def branch_commits(base: str) -> list[Commit]:
    """The non-merge commits in base..HEAD. (Merges are made by git or GitHub, not by the person.)"""
    out = []
    for line in git("log", "--no-merges", "--reverse", "--format=%H%x1f%h%x1f%ae%x1f%ce%x1f%s", f"{base}..HEAD").split("\n"):
        if not line:
            continue
        full, short, author, committer, subject = line.split("\x1f", 4)
        raw = git("cat-file", "commit", full).split("\n\n", 1)[0]
        out.append(Commit(short, author, committer, bool(re.search(r"^gpgsig", raw, re.M)), subject))
    return out


def pending_identity(base: str) -> list[Finding]:
    """For the commit-msg hook: the address the commit about to be made will carry."""
    known = known_emails(base)
    if known is None:
        return []
    out = []
    for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        m = re.search(r"<([^>]*)>", git("var", var))
        email = m.group(1) if m else ""
        if email and not _fine(email) and email.lower() not in {e.lower() for e in known}:
            out.append(Finding("note", f"this commit is by {email}, an address that is not in {base}'s history. "
                                       f"If it is not the one you use for this project, fix it after this commit: "
                                       f"`git config user.email <address>`, then "
                                       f"`git commit --amend --no-edit --reset-author`."))
            break
    return out


def emit(text: str, stream=None) -> None:
    """Print one line that cannot crash on the console's encoding (a Windows console may not hold "→")."""
    stream = stream or sys.stdout
    enc = getattr(stream, "encoding", None) or "utf-8"
    stream.write(text.encode(enc, errors="replace").decode(enc, errors="replace") + "\n")
    stream.flush()


def safe_identity(make) -> list[Finding]:
    """Run an identity check; if it fails for any reason, that is one line, never a stopped push."""
    try:
        return make()
    except Exception as e:   # noqa: BLE001 (a note must never block a push)
        return [Finding("note", f"the commit identity check could not run ({type(e).__name__}: {e}); skipped.")]


def style(base: str, files: set[str]) -> list[Finding]:
    """New typed-in colors, undefined CSS names and ruled-out words (style_rules.py). Notes only, so a problem in the
    scan itself is one line and never a stopped push."""
    if not any(f.startswith(tuple(s + "/" for s in style_rules.SCOPE)) for f in files):
        return []
    try:
        return [Finding("note", text) for text in style_rules.check(ROOT, git("merge-base", base, "HEAD").strip())]
    except Exception as e:
        return [Finding("note", f"The color and wording check did not run ({type(e).__name__}: {' '.join(str(e).split())[:200]}).")]


def git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def find_base(wanted: str | None) -> str | None:
    for ref in ([wanted] if wanted else ["origin/master", "master"]):
        try:
            git("rev-parse", "--verify", "--quiet", ref)
            return ref
        except RuntimeError:
            continue
    return None


def changed_files(base: str) -> tuple[set[str], set[str]]:
    """(tracked, untracked): paths changed since the branch left `base`, and new files git does not track."""
    fork = git("merge-base", base, "HEAD").strip()
    tracked = git("diff", "--name-only", fork).splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    return {n.strip() for n in tracked if n.strip()}, {n.strip() for n in untracked if n.strip()}


def run(title: str, cmd: list[str], env: dict[str, str] | None = None) -> bool:
    print(f"\n== {title}\n   $ {' '.join(cmd)}", flush=True)
    r = subprocess.run(cmd, cwd=ROOT, env={**os.environ, **(env or {})})
    return r.returncode == 0


def ruff_cmd() -> list[str] | None:
    if importlib.util.find_spec("ruff"):
        return [sys.executable, "-m", "ruff"]
    if shutil.which("ruff"):
        return ["ruff"]
    if shutil.which("uvx"):
        return ["uvx", f"ruff@{RUFF_VERSION}"]
    return None


def coverage_summary(data_file: Path) -> list[tuple[str, int, int]]:
    """(path, statements, covered) for every roastcmd/ module in a coverage data file, sorted by path."""
    import coverage   # optional dev dependency, imported only here

    cov = coverage.Coverage(data_file=str(data_file))
    cov.load()
    rows = []
    for name in cov.get_data().measured_files():
        try:
            rel = Path(name).resolve().relative_to(ROOT).as_posix()
        except ValueError:
            continue
        if not rel.startswith("roastcmd/"):
            continue
        if not Path(name).exists():   # a module removed since the data was written
            continue
        _, statements, _, missing, _ = cov.analysis2(name)
        rows.append((rel, len(statements), len(statements) - len(missing)))
    return sorted(rows)


def coverage_report(rows: list[tuple[str, int, int]], lowest: int = 5) -> list[str]:
    """Printable lines: coverage per package (directory), the total, and the least covered modules."""
    def pct(covered: int, total: int) -> str:
        return f"{100 * covered / total:5.1f}%" if total else "  n/a "

    packages: dict[str, list[int]] = {}
    for path, total, covered in rows:
        pkg = path.rsplit("/", 1)[0] + "/"
        agg = packages.setdefault(pkg, [0, 0])
        agg[0] += total
        agg[1] += covered
    lines = [f"   {pkg:<20} {pct(c, t)}  ({c}/{t} statements)" for pkg, (t, c) in sorted(packages.items())]
    all_t = sum(t for _, t, _ in rows)
    all_c = sum(c for _, _, c in rows)
    lines.append(f"   {'total':<20} {pct(all_c, all_t)}  ({all_c}/{all_t} statements)")
    worst = sorted((r for r in rows if r[1]), key=lambda r: (r[2] / r[1], r[0]))[:lowest]
    if worst:
        lines.append("   lowest: " + ", ".join(f"{p.removeprefix('roastcmd/')} {pct(c, t).strip()}" for p, t, c in worst))
    return lines


def coverage_run() -> None:
    """Run the unit tests under coverage and print the summary. Only ever a note: no threshold, no failure."""
    print("\n== coverage (unit tests, roastcmd/)")
    if not importlib.util.find_spec("coverage"):
        print("   NOTE: coverage is not installed: python -m pip install -r requirements-dev.txt")
        return
    data = ROOT / COVERAGE_DATA
    data.parent.mkdir(parents=True, exist_ok=True)
    data.unlink(missing_ok=True)   # a run that dies early must not show the last run's numbers
    cmd = [sys.executable, "-m", "coverage", "run", f"--data-file={data}", "--source=roastcmd",
           "-m", "pytest", "-q", "--ignore=tests/browser"]
    print(f"   $ {' '.join(cmd)}", flush=True)
    code = subprocess.run(cmd, cwd=ROOT).returncode
    if not data.exists():
        print("   NOTE: no coverage data was written.")
        return
    if code:
        print("   NOTE: some tests failed, so these numbers are partial.")
    for line in coverage_report(coverage_summary(data)):
        print(line)
    print(f"   NOTE: data in {COVERAGE_DATA} (gitignored). Informational only: there is no threshold.")


HOOKS = "scripts/hooks"


def hooks(install: bool) -> int:
    """Point git at scripts/hooks (or back). It is a setting of this clone, shared by its worktrees."""
    try:
        current = git("config", "--get", "core.hooksPath").strip()
    except RuntimeError:   # not set
        current = ""
    if install:
        if current and current != HOOKS:
            print(f"core.hooksPath is already {current!r}. Not changing it; call scripts/hooks/* from your hooks.")
            return 1
        git("config", "core.hooksPath", HOOKS)
        print("Hooks on: pre-push runs `check.py --quick`, commit-msg checks the subject and notes a new email address. "
              "Skip once with --no-verify.")
    elif current == HOOKS:
        git("config", "--unset", "core.hooksPath")
        print("Hooks off.")
    else:
        print("Hooks were not on.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="ruff and repo rules only")
    ap.add_argument("--browser", action="store_true", help="also run tests/browser")
    ap.add_argument("--backtest", action="store_true", help="also run the backtest")
    ap.add_argument("--all", action="store_true", help="everything")
    ap.add_argument("--coverage", action="store_true", help="run the unit tests under coverage and summarize")
    ap.add_argument("--identity", action="store_true", help="note if the address a new commit will carry is new here")
    ap.add_argument("--install-hooks", action="store_true", help="run --quick before every push (opt in)")
    ap.add_argument("--uninstall-hooks", action="store_true", help="undo --install-hooks")
    ap.add_argument("--base", help="branch to compare with (default origin/master, then master)")
    a = ap.parse_args(argv)
    if a.coverage and (a.quick or a.browser or a.backtest or a.all):
        ap.error("--coverage runs the unit tests only and skips the other checks; run it on its own, "
                 "and run --all separately")
    if a.install_hooks or a.uninstall_hooks:
        return hooks(a.install_hooks)
    if a.identity:   # for the commit-msg hook; a note at most, never fails
        base = find_base(a.base)
        for f in safe_identity(lambda: pending_identity(base)) if base else []:
            emit(f"{f.level.upper()}: {f.text}", sys.stderr)
        return 0
    if a.coverage:
        coverage_run()
        return 0
    failed: list[str] = []

    base = find_base(a.base)
    if base is None:
        print("No origin/master or master to compare with: skipping the repo rules.")
    else:
        print(f"== Repo rules (changes since {base})")
        tracked, untracked = changed_files(base)
        findings = rules(tracked, untracked) + style(base, tracked | untracked)
        findings += subjects([s for s in git("log", "--format=%s", f"{base}..HEAD").split("\n") if s])
        findings += safe_identity(lambda: identity(branch_commits(base), known_emails(base)))
        for f in findings:
            emit(f"   {f.level.upper()}: {f.text}")
        if not findings:
            print("   ok")
        if any(f.level == "error" for f in findings):
            failed.append("repo rules")

    ruff = ruff_cmd()
    if ruff is None:
        print(f"\n== ruff\n   not installed: python -m pip install ruff=={RUFF_VERSION}")
        failed.append("ruff (not installed)")
    elif not run("ruff (the F rules in ruff.toml)", [*ruff, "check"]):
        failed.append("ruff")

    if not a.quick:
        if not run("unit tests", [sys.executable, "-m", "pytest", "-q", "--ignore=tests/browser"]):
            failed.append("unit tests")
    if a.browser or a.all:
        if not importlib.util.find_spec("playwright"):
            print("\n== browser tests\n   playwright is not installed: python -m pip install -r requirements-browser.txt "
                  "&& python -m playwright install chromium (or set PW_CHANNEL=chrome)")
            failed.append("browser tests (playwright not installed)")
        # CI runs in UTC and some tests read the machine's zone, so pin it (ignored on Windows).
        elif not run("browser tests", [sys.executable, "-m", "pytest", "-q", "tests/browser"], env={"TZ": "UTC"}):
            failed.append("browser tests")
    if a.backtest or a.all:
        r = subprocess.run([sys.executable, "-m", "roastcmd.backtest"], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8")
        print("\n== backtest\n" + r.stdout[-1500:])
        if r.returncode or "-> MET" not in r.stdout:
            failed.append("backtest")

    print("\n" + ("FAILED: " + ", ".join(failed) if failed else "All checks passed."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
