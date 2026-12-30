"""scripts/pr_ready.py: the description checks, constant collisions, and merge-tree conflicts in a temp repo."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pr_ready  # noqa: E402

TEMPLATE = "## Screenshots\n<!-- Write \"no visible change\" if it does not apply. Drag the images in here. -->\n"


def _levels(found):
    return [f.level for f in found]


def test_engine_change_needs_backtest_numbers_in_the_description():
    engine = {"roastcmd/planner.py"}
    assert _levels(pr_ready.description(engine, "Changes the plan.")) == ["error"]
    assert pr_ready.description(engine, "Backtest before 0.81, after 0.83.") == []
    assert _levels(pr_ready.description(engine, None)) == ["note"]     # no description to read: said, not failed


def test_ui_change_needs_screenshots_or_no_visible_change():
    ui = {"web/css/app.css"}
    assert _levels(pr_ready.description(ui, "Tidy.")) == ["error"]
    assert pr_ready.description(ui, "no visible change") == []
    assert pr_ready.description(ui, "Before ![a](https://github.com/user-attachments/assets/1)") == []
    assert pr_ready.description({"web/fixtures/state.json", "web/vendor/x.js"}, "Tidy.") == []   # not something seen


def test_the_templates_own_hint_does_not_count_as_no_visible_change():
    assert _levels(pr_ready.description({"web/index.html"}, TEMPLATE)) == ["error"]
    assert pr_ready.claims_no_change({"web/css/app.css"}, {}, TEMPLATE) == []


def test_no_visible_change_with_css_or_html_changed_is_an_error():
    found = pr_ready.claims_no_change({"web/css/app.css"}, {}, "No visible change.")
    assert _levels(found) == ["error"] and "web/css/app.css" in found[0].text
    assert _levels(pr_ready.claims_no_change({"web/cooks.html"}, {}, "no visible change")) == ["error"]
    assert pr_ready.claims_no_change({"web/css/app.css"}, {}, "Before and after: ![x](a.png)") == []
    assert pr_ready.claims_no_change({"web/css/app.css"}, {}, None) == []


def test_no_visible_change_with_new_script_text_is_flagged_but_a_refactor_is_not():
    files = {"web/js/banners.js"}
    assert _levels(pr_ready.claims_no_change(files, {"web/js/banners.js": ["el.textContent = 'Rest the roast';"]},
                                             "no visible change")) == ["error"]
    assert pr_ready.claims_no_change(files, {"web/js/banners.js": ["const n = items.length;"]}, "no visible change") == []


def test_version_constants_are_read_from_python_source():
    src = "RULES_VERSION = 10   # bump with the rules\nOTHER = 3\nSCHEMA_VERSION=2\n    INDENTED_VERSION = 5\n"
    assert pr_ready.constants(src) == {"RULES_VERSION": "10", "SCHEMA_VERSION": "2"}


def test_two_branches_setting_the_same_constant_collide():
    base = {"RULES_VERSION": "7"}
    assert "set to 8 in both" in pr_ready.collisions(base, {"RULES_VERSION": "8"}, {"RULES_VERSION": "8"})[0]
    assert "9 there" in pr_ready.collisions(base, {"RULES_VERSION": "8"}, {"RULES_VERSION": "9"})[0]
    assert pr_ready.collisions(base, {"RULES_VERSION": "7"}, {"RULES_VERSION": "8"}) == []   # only one side moved it
    assert pr_ready.collisions(base, {"RULES_VERSION": "8"}, {"OTHER_VERSION": "8"}) == []


def test_conflict_files_reads_name_only_output():
    out = "1a2b3c\nroastcmd/awards.py\nweb/js/app.js\n\nAuto-merging x\nCONFLICT (content): Merge conflict in y\n"
    assert pr_ready.conflict_files(out) == ["roastcmd/awards.py", "web/js/app.js"]


# --- merge-tree in a throwaway repo (needs git 2.38+) -----------------------------------------------


def _git(repo, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
           "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@example.com",
           "GIT_COMMITTER_NAME": "A", "GIT_COMMITTER_EMAIL": "a@example.com"}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env, check=True).stdout


def _commit(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", f"Edit {name}")


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_merge_tree_lists_text_conflicts_and_only_those(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "master")
    _commit(repo, "a.txt", "one\n")
    _commit(repo, "b.txt", "one\n")
    _git(repo, "checkout", "-q", "-b", "left")
    _commit(repo, "a.txt", "left\n")
    _commit(repo, "b.txt", "left only\n")
    _git(repo, "checkout", "-q", "-b", "right", "master")
    _commit(repo, "a.txt", "right\n")
    monkeypatch.setattr(pr_ready.check, "ROOT", repo)
    got = pr_ready.merge_tree("left", "right")
    if got is None:
        pytest.skip("git is older than 2.38 (no merge-tree --write-tree)")
    assert got == ["a.txt"]
    assert pr_ready.merge_tree("left", "master") == []
    assert pr_ready.read_at("left", "b.txt") == "left only\n"
    assert pr_ready.read_at("left", "missing.txt") == ""


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_run_reports_a_long_subject_and_a_missing_screenshot_and_exits_1(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "r"
    (repo / "web" / "css").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "master")
    _commit(repo, "README.md", "x\n")
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "web" / "css" / "app.css").write_text("a{}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "x" * 81)
    body = repo.parent / "body.md"
    body.write_text("Tidy.", encoding="utf-8")
    monkeypatch.setattr(pr_ready.check, "ROOT", repo)
    assert pr_ready.run(["--base", "master", "--no-prs", "--body-file", str(body)]) == 1
    out = capsys.readouterr().out
    assert "commit subject is 81" in out and "no screenshots" in out
    body.write_text("no visible change", encoding="utf-8")
    assert pr_ready.run(["--base", "master", "--no-prs", "--body-file", str(body)]) == 1   # css changed, so the claim is wrong
    assert "web/css/app.css" in capsys.readouterr().out
    body.write_text("Before and after: ![a](a.png)", encoding="utf-8")
    _git(repo, "commit", "-q", "--amend", "-m", "Edit the css")
    assert pr_ready.run(["--base", "master", "--no-prs", "--body-file", str(body)]) == 0
