"""Run `check.py --quick` for a pull request and keep one comment there with what it found.

    python scripts/rules_comment.py --dry-run --base origin/master    print the comment, post nothing

.github/workflows/rules-comment.yml runs it on every push to a pull request. It is information only: it exits 0
whatever the check finds. The check's output quotes commit subjects, file names and source lines, which anyone who
can push may choose, so it goes in a code block it cannot close, and email addresses are taken out.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER = "<!-- repo-rules-comment -->"
BOT = "github-actions[bot]"        # who the workflow's token posts as
TIMEOUT_S = 300
MAX_CHARS = 20_000                 # GitHub refuses a comment over 65,536 characters
HIDDEN = "(email hidden)"


@dataclass
class Result:
    state: str     # "clean", "notes", "failed" (it found something) or "crashed" (no full result)
    output: str


def judge(code: int | None, stdout: str, stderr: str) -> Result:
    """What a run of check.py means. Python also exits 1 on a crash, so the exit code must agree with the last line.

    `code` is None when the check was stopped for taking too long.
    """
    output = stdout.rstrip() + ("\n\n" + stderr.strip() if stderr.strip() else "")
    lines = stdout.rstrip().split("\n")
    finished = (code == 0 and lines[-1] == "All checks passed.") or (code == 1 and lines[-1].startswith("FAILED: "))
    # Without a base branch the check skips the rules and still says that all passed,
    # and without ruff it is this job's install that failed, not something in the pull request.
    if (not finished or not any(line.startswith("== Repo rules") for line in lines)
            or lines[-1].endswith("ruff (not installed)")):
        return Result("crashed", output)
    if code == 1:
        return Result("failed", output)
    return Result("notes" if any(line.startswith("   NOTE: ") for line in lines) else "clean", output)


def _text(raw: str | bytes | None) -> str:
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw or ""


def run_check(base: str) -> Result:
    cmd = [sys.executable, "scripts/check.py", "--quick", "--base", base]
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    try:
        r = subprocess.run(cmd, cwd=ROOT, env={**env, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired as e:
        return judge(None, _text(e.stdout), _text(e.stderr) + f"\nStopped after {TIMEOUT_S} seconds.")
    return judge(r.returncode, r.stdout, r.stderr)


def commit_emails(base: str) -> set[str]:
    """The addresses check.py may name. Empty if git cannot say; `redact` still finds ordinary addresses."""
    r = subprocess.run(["git", "log", "--format=%ae%n%ce", f"{base}..HEAD"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return {e.strip() for e in r.stdout.split("\n") if e.strip()} if r.returncode == 0 else set()


def redact(text: str, emails: set[str]) -> str:
    """Take out the commits' own addresses, however odd (`me@my-pc`), then anything else that looks like one."""
    for email in sorted(emails, key=len, reverse=True):
        if "@" in email:
            text = re.sub(re.escape(email), HIDDEN, text, flags=re.I)
    return re.sub(r"(?<![\w.+%'-])[\w.+%'-]+@[\w-]+(?:\.[\w-]+)+", HIDDEN, text)


def code_block(text: str) -> str:
    """`text` in a Markdown code block that nothing in it can close. Mentions and HTML do nothing in there."""
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text).strip("\n")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n... (cut here; run the check yourself for the rest)"
    fence = "`" * max([3, *(len(run) + 1 for run in re.findall("`+", text))])
    return f"{fence}text\n{text}\n{fence}"


HEADLINES = {
    "clean": "**Repo rules: nothing found.**",
    "notes": "**Repo rules: nothing to fix, but there are notes to read.**",
    "failed": "**Repo rules: something to fix.** The last line says which part.",
    "crashed": "**Repo rules: the check did not finish, so this is not a pass.** What it printed:",
}


def comment_body(result: Result, sha: str, emails: set[str]) -> str:
    parts = [MARKER, HEADLINES[result.state]]
    if result.state != "clean":
        parts.append(code_block(redact(result.output, emails) or "(nothing)"))
    parts.append(f"<sub>`python scripts/check.py --quick` at {sha[:7]}, merged with the base branch. Each push updates "
                 "this comment. It is information only: it does not block the merge and is not a review.</sub>")
    return "\n\n".join(parts)


def gh(*args: str, payload: dict | None = None) -> str:
    r = subprocess.run(["gh", "api", *args, *(["--input", "-"] if payload else [])], capture_output=True, text=True,
                       encoding="utf-8", input=json.dumps(payload) if payload else None)
    if r.returncode:
        raise RuntimeError(f"gh api {args[0]}: {r.stderr.strip()}")
    return r.stdout


def find_comment(repo: str, number: int) -> int | None:
    """Our comment on the pull request. A person's comment that quotes the marker is not ours."""
    out = gh(f"repos/{repo}/issues/{number}/comments?per_page=100", "--paginate",
             "--jq", ".[] | {id, login: .user.login, body}")
    for line in out.split("\n"):   # not splitlines(): it also splits on characters that a comment may contain
        if not line:
            continue
        c = json.loads(line)
        if c["login"] == BOT and (c["body"] or "").startswith(MARKER):
            return c["id"]
    return None


def publish(repo: str, number: int, sha: str, result: Result, emails: set[str]) -> str:
    """Post or update the comment; returns what was done, for the log."""
    # The workflow cancels an older run, but someone can still start one again by hand
    if gh(f"repos/{repo}/pulls/{number}", "--jq", ".head.sha").strip() != sha:
        return "The pull request has a newer commit; left the comment alone."
    body = {"body": comment_body(result, sha, emails)}
    existing = find_comment(repo, number)
    if existing is not None:
        gh(f"repos/{repo}/issues/comments/{existing}", "--method", "PATCH", payload=body)
        return f"Updated comment {existing} ({result.state})."
    if result.state == "clean":
        return "Nothing found and no earlier comment; posted nothing."
    gh(f"repos/{repo}/issues/{number}/comments", "--method", "POST", payload=body)
    return f"Posted a comment ({result.state})."


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="what to compare with (default: origin/ and the BASE_REF variable, or master)")
    ap.add_argument("--dry-run", action="store_true", help="print the comment instead of posting it")
    a = ap.parse_args(argv)
    base = a.base or "origin/" + os.environ.get("BASE_REF", "master")
    result, emails = run_check(base), commit_emails(base)
    if a.dry_run:
        sys.stdout.reconfigure(encoding="utf-8")
        print(comment_body(result, os.environ.get("HEAD_SHA", "HEAD"), emails))
        return 0
    try:
        print(publish(os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"]), os.environ["HEAD_SHA"],
                      result, emails))
    except (RuntimeError, OSError, ValueError) as e:   # GitHub or the network: worth a warning, not a red check on the PR
        print("::warning::Could not post the repo rules comment: " + " ".join(str(e).split()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
