"""scripts/rules_comment.py: what the pull request comment says, what it must not contain, and which one it edits."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check  # noqa: E402
import rules_comment as rc  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "rules-comment.yml").read_text(encoding="utf-8")
SHA = "a" * 40
RULES = "== Repo rules (changes since origin/master)\n"
CLEAN = RULES + "   ok\n\n== ruff\nAll checks passed!\n\nAll checks passed.\n"
NOTES = RULES + "   NOTE: a note\n\nAll checks passed.\n"
FAILED = RULES + "   ERROR: a rule\n\nFAILED: repo rules\n"


@pytest.mark.parametrize("code, stdout, stderr, state", [
    (0, CLEAN, "", "clean"),
    (0, NOTES, "", "notes"),
    (1, FAILED, "", "failed"),
    (1, RULES, "Traceback (most recent call last):\nRuntimeError: git", "crashed"),   # a crash also exits 1
    (1, "", "SyntaxError: invalid syntax", "crashed"),
    (0, "", "", "crashed"),
    (1, RULES + "   ok\n\n== ruff\n   not installed\n\nFAILED: ruff (not installed)\n", "", "crashed"),
    (0, "No origin/master or master to compare with: skipping the repo rules.\n\nAll checks passed.\n", "", "crashed"),
    (None, CLEAN, "Stopped after 300 seconds.", "crashed"),
    (-9, CLEAN, "", "crashed"),
])
def test_only_a_finished_check_counts_as_a_result(code, stdout, stderr, state):
    result = rc.judge(code, stdout, stderr)
    assert result.state == state
    assert stderr in result.output


def test_a_crash_is_said_and_shown():
    body = rc.comment_body(rc.judge(1, "", "SyntaxError: invalid syntax"), SHA, set())
    assert "did not finish" in body and "SyntaxError: invalid syntax" in body


def test_every_state_starts_with_the_marker_and_names_the_commit():
    for state in rc.HEADLINES:
        body = rc.comment_body(rc.Result(state, "x"), SHA, set())
        assert body.startswith(rc.MARKER) and SHA[:7] in body


@pytest.mark.parametrize("hostile", [
    "```\n@everyone <img src=x>\n```",
    "`````\n@everyone",
    "a\r```\r@everyone",
    "~~~\n@everyone",
])
def test_the_output_cannot_close_its_code_block(hostile):
    lines = rc.code_block(hostile).split("\n")
    fence = lines[0].removesuffix("text")
    assert set(fence) == {"`"} and lines[-1] == fence
    assert not any("\r" in line for line in lines)
    # A closing fence is a line of at least as many of the same character
    assert not any(re.match(r"\s*`{%d,}\s*$" % len(fence), line) for line in lines[1:-1])


def test_long_output_is_cut_below_githubs_limit():
    body = rc.comment_body(rc.Result("failed", "`" * 100_000), SHA, set())
    assert len(body) < 65_536 and "cut here" in body


def test_no_email_address_reaches_the_comment():
    commits = [check.Commit("abc1234", "First.Last+x@example.co.uk", "me@my-pc", False, "Ask other@example.com")]
    text = "\n".join(f.text for f in check.identity(commits, set()))
    assert "@example" in text and "me@my-pc" in text
    body = rc.comment_body(rc.Result("notes", text), SHA, {"first.last+x@example.co.uk", "me@my-pc"})
    assert "@" not in body and rc.HIDDEN in body
    assert "abc1234" in body


def test_the_check_really_runs_and_does_not_get_the_token(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check.py").write_text(
        "import os, sys\nprint('== Repo rules')\nprint('   NOTE:', sys.argv[1:], 'GH_TOKEN' in os.environ)\n"
        "print('All checks passed.')\n", encoding="utf-8")
    monkeypatch.setattr(rc, "ROOT", tmp_path)
    monkeypatch.setenv("GH_TOKEN", "secret")
    result = rc.run_check("origin/master")
    assert result.state == "notes"
    assert "['--quick', '--base', 'origin/master'] False" in result.output


def test_a_check_that_hangs_is_a_crash(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    monkeypatch.setattr(rc, "ROOT", tmp_path)
    monkeypatch.setattr(rc, "TIMEOUT_S", 1)
    result = rc.run_check("origin/master")
    assert result.state == "crashed" and "Stopped after 1 seconds" in result.output


class GitHub:
    """Stands in for `gh api`: a pull request at `head` with some comments."""

    def __init__(self, comments=(), head=SHA):
        self.comments, self.head, self.writes = list(comments), head, []

    def __call__(self, path, *args, payload=None):
        if payload:
            self.writes.append((args[args.index("--method") + 1], path, payload["body"]))
            return ""
        if "/pulls/" in path:
            return self.head + "\n"
        return "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in self.comments)


def _publish(monkeypatch, github, state):
    monkeypatch.setattr(rc, "gh", github)
    rc.publish("o/r", 7, SHA, rc.Result(state, "text"), set())
    return [(method, path) for method, path, _ in github.writes]


OURS = {"id": 3, "login": rc.BOT, "body": rc.MARKER + "\n\nold"}
QUOTED = {"id": 1, "login": "someone", "body": rc.MARKER + "\n\nlook at this"}
OTHER_BOT = {"id": 2, "login": rc.BOT, "body": "another workflow, quoting " + rc.MARKER}
GHOST = {"id": 4, "login": None, "body": None}


@pytest.mark.parametrize("state", list(rc.HEADLINES))
def test_our_comment_is_updated_whatever_the_result(monkeypatch, state):
    github = GitHub([QUOTED, OTHER_BOT, GHOST, OURS])
    assert _publish(monkeypatch, github, state) == [("PATCH", "repos/o/r/issues/comments/3")]


def test_a_comment_that_only_quotes_the_marker_is_left_alone(monkeypatch):
    github = GitHub([QUOTED, OTHER_BOT, GHOST])
    assert _publish(monkeypatch, github, "failed") == [("POST", "repos/o/r/issues/7/comments")]


def test_an_odd_line_break_in_a_comment_does_not_stop_the_search(monkeypatch):
    odd = {"id": 5, "login": "someone", "body": "pasted\x85text\u2028here"}
    assert _publish(monkeypatch, GitHub([odd, OURS]), "clean") == [("PATCH", "repos/o/r/issues/comments/3")]


def test_a_clean_pull_request_gets_no_first_comment(monkeypatch):
    assert _publish(monkeypatch, GitHub(), "clean") == []


@pytest.mark.parametrize("state", ["notes", "failed", "crashed"])
def test_anything_else_gets_a_first_comment(monkeypatch, state):
    assert _publish(monkeypatch, GitHub(), state) == [("POST", "repos/o/r/issues/7/comments")]


def test_an_old_run_started_again_does_not_replace_a_newer_result(monkeypatch):
    assert _publish(monkeypatch, GitHub([OURS], head="b" * 40), "failed") == []


def test_a_refused_post_is_a_warning_not_a_red_check(monkeypatch, capsys):
    def refuse(*args, **kwargs):
        raise RuntimeError("HTTP 403\nno access")
    monkeypatch.setattr(rc, "gh", refuse)
    monkeypatch.setattr(rc, "run_check", lambda base: rc.Result("failed", "text"))
    for name, value in {"GITHUB_REPOSITORY": "o/r", "PR_NUMBER": "7", "HEAD_SHA": SHA}.items():
        monkeypatch.setenv(name, value)
    assert rc.main(["--base", "HEAD"]) == 0
    assert capsys.readouterr().out == "::warning::Could not post the repo rules comment: HTTP 403 no access\n"


def test_the_workflow_keeps_its_limits():
    config = "\n".join(line for line in WORKFLOW.splitlines() if not line.lstrip().startswith("#"))
    assert "pull_request_target" not in config and "secrets." not in config
    permissions = re.search(r"^permissions:\n((?:  .*\n)+)", config, re.M).group(1)
    assert permissions.split("\n")[:-1] == ["  contents: read", "  pull-requests: write"]
    assert config.count("permissions:") == 1
    assert "if: github.event.pull_request.head.repo.full_name == github.repository" in config
    assert not re.search(r"run:.*\$\{\{", config)
    assert f"ruff=={check.RUFF_VERSION}\n" in config


def test_dry_run_prints_the_comment(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "rules_comment.py"), "--dry-run", "--base", "no-such"],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0 and r.stdout.startswith(rc.MARKER) and "did not finish" in r.stdout
