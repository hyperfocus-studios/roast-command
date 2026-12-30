"""scripts/check.py: the repo rules it enforces, and that its pinned ruff matches CI."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check  # noqa: E402


def _errors(files):
    return [f.text for f in check.rules(set(files)) if f.level == "error"]


def test_models_without_contract_is_an_error():
    assert _errors(["roastcmd/models.py"])
    assert not _errors(["roastcmd/models.py", "CONTRACT.md"])


def test_view_state_without_fixture_is_an_error():
    assert _errors(["docs/VIEW_STATE.md"])
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/state.json"])
    # the overview and debrief sections have their own fixtures
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/overview.json"])
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/debrief.json"])
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/awards.json"])
    # the live state through a whole cook, so also after the pull, where state.json has nothing to change
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/cook_timeline.json"])
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/cookers.json"])
    assert not _errors(["docs/VIEW_STATE.md", "web/fixtures/plan_preview.json"])   # GET /api/plan_preview (#273)
    assert _errors(["docs/VIEW_STATE.md", "web/fixtures/profiles.json"])   # some other fixture is not the one


def test_vendor_and_local_data_are_errors_but_their_readme_and_gitkeep_are_not():
    assert _errors(["web/vendor/three.module.js"])
    assert _errors(["data/probes.json"])
    assert not _errors(["web/vendor/README.md", "data/cooks/.gitkeep"])
    assert not _errors(["web/vendor/qrcode-generator/qrcode.mjs", "web/vendor/qrcode-generator/LICENSE"])   # the QR library has its own folder (#512)


def test_the_vendored_qr_library_is_the_published_file():
    """check.py lets web/vendor/qrcode-generator/ change (#512), so a hand edit is caught here: only an upgrade, which
    changes this hash on purpose, may change the file. Hash of dist/qrcode.mjs in qrcode-generator 2.0.4 on npm, LF endings."""
    raw = (ROOT / "web" / "vendor" / "qrcode-generator" / "qrcode.mjs").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == "ea91d7118a5395289170da848b7c6758b996163bfbccf312591ab65a4911b7c0"


def test_engine_change_is_a_note_not_a_failure():
    found = check.rules({"roastcmd/planner.py"})
    assert [f.level for f in found] == ["note"] and "backtest" in found[0].text


def test_an_ordinary_change_has_no_findings():
    assert check.rules({"roastcmd/server/app.py", "tests/browser/test_pages.py"}) == []


def test_a_visible_change_is_a_screenshot_note_not_a_failure():
    found = check.rules({"web/js/index.js", "tests/browser/test_pages.py"})
    assert [f.level for f in found] == ["note"] and "screenshots" in found[0].text
    assert [f.level for f in check.rules({"site/index.html"})] == ["note"]
    assert check.rules({"web/vendor/three.module.js"}) == [check.Finding(
        "error", "web/vendor/ is vendored three.js and is not edited: web/vendor/three.module.js")]


def test_long_commit_subjects_are_errors():
    assert check.subjects(["Add oven recovery model"]) == []
    assert len(check.subjects(["x" * 81])) == 1


def test_pinned_ruff_matches_the_lint_workflow():
    workflow = (ROOT / ".github" / "workflows" / "lint.yml").read_text(encoding="utf-8")
    assert re.search(rf"ruff=={re.escape(check.RUFF_VERSION)}\b", workflow)


def _commit_msg(tmp_path, subject):
    msg = tmp_path / "msg"
    msg.write_text(subject + "\n\nbody\n", encoding="utf-8")
    return subprocess.run(["sh", str(ROOT / "scripts" / "hooks" / "commit-msg"), str(msg)],
                          capture_output=True, text=True).returncode


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh (Git for Windows has one)")
def test_commit_msg_hook_limits_the_subject(tmp_path):
    assert _commit_msg(tmp_path, "x" * 80) == 0
    assert _commit_msg(tmp_path, "x" * 81) == 1
    assert _commit_msg(tmp_path, "Merge branch 'master' into " + "x" * 80) == 0


def test_an_untracked_file_in_data_is_not_a_commit_but_can_complete_a_pair():
    assert check.rules(set(), untracked={"data/analysis.csv"}) == []
    assert _errors(["data/probes.json"])                      # tracked: it is in the change
    assert not check.rules({"docs/VIEW_STATE.md"}, untracked={"web/fixtures/state.json"})


def test_merge_and_revert_subjects_are_not_checked_like_the_hook():
    long_merge = "Merge remote-tracking branch 'origin/master' into " + "x" * 60
    assert check.subjects([long_merge, 'Revert "' + "x" * 80 + '"']) == []
    assert len(check.subjects(["Add " + "x" * 80])) == 1


def test_every_requirements_file_pins_exact_versions():
    for path in sorted(ROOT.glob("requirements*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line:
                assert re.fullmatch(r"[A-Za-z0-9_.\-]+(\[[a-z,]+\])?==[0-9][0-9A-Za-z.]*", line), \
                    f"{path.name}: {line!r} is not pinned with =="


def test_coverage_report_groups_by_package_and_totals():
    rows = [("roastcmd/a.py", 10, 10), ("roastcmd/b.py", 10, 0), ("roastcmd/server/c.py", 20, 10),
            ("roastcmd/empty.py", 0, 0)]
    lines = check.coverage_report(rows, lowest=2)
    assert any(line.strip().startswith("roastcmd/ ") and " 50.0%" in line for line in lines)
    assert any(line.strip().startswith("roastcmd/server/") and " 50.0%" in line for line in lines)
    assert any(line.strip().startswith("total") and "(20/40" in line for line in lines)
    assert lines[-1].strip() == "lowest: b.py 0.0%, server/c.py 50.0%"


# --- identity: temp git repos with made-up addresses -------------------------------------------------


def _git(repo, *args, env=None):
    import os
    e = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, **(env or {})}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=e, check=True).stdout


def _commit(repo, name, author, committer=None, sign=False):
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", name)
    env = {"GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": author,
           "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": committer or author}
    _git(repo, "commit", "-q", "-m", f"Add {name}", *(["-S"] if sign else []), env=env)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "master")
    _commit(r, "one", "dev@example.com")
    _git(r, "switch", "-q", "-c", "topic")
    monkeypatch.setattr(check, "ROOT", r)
    return r


def _notes(base="master"):
    return [f.text for f in check.identity(check.branch_commits(base), check.known_emails(base))]


def test_identity_is_quiet_for_an_address_the_project_already_has(repo):
    _commit(repo, "two", "dev@example.com")
    assert [n for n in _notes() if "not in the base" in n or "committer" in n] == []


def test_identity_notes_a_new_address_naming_commit_email_and_fix(repo):
    _commit(repo, "two", "someone@example.com")
    _commit(repo, "three", "someone@example.com")
    notes = [n for n in _notes() if "someone@example.com" in n]
    assert len(notes) == 1 and "Add two" in notes[0] and "reset-author" in notes[0] and "user.email" in notes[0]
    assert all(f.level == "note" for f in check.identity(check.branch_commits("master"), check.known_emails("master")))


def test_identity_accepts_github_noreply_addresses(repo):
    _commit(repo, "two", "12345+dev@users.noreply.github.com", committer="noreply@github.com")
    assert [n for n in _notes() if "not in the base" in n or "committer" in n] == []


def test_identity_notes_author_and_committer_that_differ(repo):
    _commit(repo, "two", "dev@example.com", committer="other@example.com")
    assert any("author dev@example.com but committer other@example.com" in n for n in _notes())


def test_identity_ignores_merge_commits(repo):
    _git(repo, "switch", "-q", "master")
    _commit(repo, "side", "dev@example.com")
    _git(repo, "switch", "-q", "topic")
    _git(repo, "merge", "-q", "--no-edit", "master", env={"GIT_AUTHOR_NAME": "M", "GIT_AUTHOR_EMAIL": "merger@example.com",
                                                         "GIT_COMMITTER_NAME": "M", "GIT_COMMITTER_EMAIL": "merger@example.com"})
    assert check.branch_commits("master") == []


def test_identity_notes_unsigned_commits(repo):
    _commit(repo, "two", "dev@example.com")
    assert any("not signed" in n for n in _notes())


def test_identity_skips_the_new_address_note_in_a_shallow_clone(repo, tmp_path):
    _commit(repo, "two", "someone@example.com")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "topic", repo.as_uri(), str(shallow)],
                   capture_output=True, check=True)
    check.ROOT = shallow
    assert check.known_emails("HEAD") is None
    assert check.identity([check.Commit("abc", "someone@example.com", "someone@example.com", True, "x")], None) == []


def test_find_base_missing_means_no_identity_check(repo):
    assert check.find_base("nope") is None
    assert check.main(["--identity", "--base", "nope"]) == 0


def test_identity_for_the_pending_commit_uses_git_var(repo, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "A")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "someone@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "A")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "someone@example.com")
    assert len(check.pending_identity("master")) == 1
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "dev@example.com")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "dev@example.com")
    assert check.pending_identity("master") == []


# --- review fixes: console encodings, odd commit subjects, one unsigned note, hooks, coverage -------------


def test_emit_survives_a_console_that_cannot_print_the_character():
    import io
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
    check.emit("commit (Add C \u2192 F arrow) is not signed", out)
    assert b"Add C" in raw.getvalue() and b"arrow" in raw.getvalue()


def test_identity_reads_latin1_and_line_separator_subjects(repo, tmp_path):
    msg = tmp_path / "m"
    msg.write_bytes("Add caf\xe9 and\u2028split".encode("latin-1", errors="replace"))
    (repo / "x").write_text("x", encoding="utf-8")
    _git(repo, "add", "x")
    _git(repo, "commit", "-q", "-F", str(msg), env={"GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "dev@example.com",
                                                    "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": "dev@example.com"})
    (repo / "y").write_text("y", encoding="utf-8")
    _git(repo, "add", "y")
    _git(repo, "-c", "i18n.commitEncoding=utf-8", "commit", "-q", "-m", "Add a\u2028b line",
         env={"GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "dev@example.com",
              "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": "dev@example.com"})
    assert len(check.branch_commits("master")) == 2
    assert check.subjects([s for s in check.git("log", "--format=%s", "master..HEAD").split("\n") if s]) == []


def test_a_failing_identity_check_is_one_note_not_a_crash():
    def boom():
        raise UnicodeEncodeError("ascii", "\u2192", 0, 1, "ordinal not in range")
    found = check.safe_identity(boom)
    assert len(found) == 1 and found[0].level == "note" and "could not run" in found[0].text


def test_unsigned_commits_are_one_note_per_run(repo):
    _commit(repo, "two", "dev@example.com")
    _commit(repo, "three", "dev@example.com")
    notes = [n for n in _notes() if "not signed" in n]
    assert len(notes) == 1 and notes[0].startswith("2 of 2 commits")


def test_the_identity_fix_amends_only_the_last_commit_and_warns_about_older_ones():
    assert "rebase" not in check.FIX_IDENTITY
    assert "git commit --amend --no-edit --reset-author" in check.FIX_IDENTITY
    assert "ask before rewriting" in check.FIX_IDENTITY


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh (Git for Windows has one)")
@pytest.mark.parametrize("hook,arg", [("commit-msg", "msg"), ("pre-push", None)])
def test_hooks_skip_a_python_that_does_not_run(tmp_path, hook, arg):
    import os
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "python3"   # like the Microsoft Store stub: found, but it does not run Python
    stub.write_text("#!/bin/sh\nexit 9\n", encoding="utf-8")
    real = bin_dir / "python"
    real.write_text(f"#!/bin/sh\n[ \"$1\" = -c ] && exit 0\necho \"$@\" >> '{(tmp_path / 'ran').as_posix()}'\n", encoding="utf-8")
    for f in (stub, real):
        f.chmod(0o755)
    msg = tmp_path / "msg"
    msg.write_text("Add a thing\n", encoding="utf-8")
    args = ["sh", str(ROOT / "scripts" / "hooks" / hook)] + ([str(msg)] if arg else [])
    subprocess.run(args, cwd=tmp_path, env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
                   capture_output=True, text=True)
    assert "check.py" in (tmp_path / "ran").read_text(encoding="utf-8")


def test_coverage_discards_the_last_run_when_this_one_writes_nothing(repo, monkeypatch, capsys):
    pytest.importorskip("coverage")
    data = repo / check.COVERAGE_DATA
    data.parent.mkdir(parents=True)
    data.write_text("stale", encoding="utf-8")
    monkeypatch.setattr(check.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1))
    check.coverage_run()
    assert not data.exists()
    assert "no coverage data was written" in capsys.readouterr().out


def test_coverage_cannot_be_combined_with_the_other_checks():
    for other in ("--all", "--quick", "--browser", "--backtest"):
        with pytest.raises(SystemExit) as e:
            check.main(["--coverage", other])
        assert e.value.code == 2
