import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import release_branch as rb  # noqa: E402


def test_the_branch_is_named_for_the_minor_version():
    assert rb.branch_for("0.3.0") == "release/0.3"
    assert rb.branch_for("0.2.2") == "release/0.2"
    assert rb.branch_for("1.10.4") == "release/1.10"


@pytest.mark.parametrize("bad", ["0.3", "v0.3.0", "0.3.0-rc.1", "0.3.x", "", "0.3.0.1", " "])
def test_only_a_plain_version_is_accepted(bad):
    with pytest.raises(ValueError):
        rb.parse_version(bad)


def test_set_version_changes_only_the_version_line():
    src = '"""Roast Command."""\n\n__version__ = "0.2.1"\nOTHER = "0.2.1"\n'
    out = rb.set_version(src, "0.3.0")
    assert out == '"""Roast Command."""\n\n__version__ = "0.3.0"\nOTHER = "0.2.1"\n'


def test_set_version_refuses_a_file_without_one_and_a_bad_number():
    with pytest.raises(ValueError):
        rb.set_version("x = 1\n", "0.3.0")
    with pytest.raises(ValueError):
        rb.set_version('__version__ = "0.2.1"\n', "0.3")


def test_the_real_version_file_can_be_set(tmp_path):
    real = Path(rb.VERSION_FILE).read_text(encoding="utf-8")
    assert rb.set_version(real, "9.9.9").count('__version__ = "9.9.9"') == 1


def test_cherry_pick_sources_are_read_from_the_message():
    msg = "Fix the thing\n\nBody.\n\n(cherry picked from commit 0123abc4def5)\n"
    assert rb.picked_from(msg) == ["0123abc4def5"]
    assert rb.picked_from("A plain commit\n") == []
    assert rb.picked_from("(cherry picked from commit ZZZ)") == []


def test_the_checklist_names_the_branch_and_the_tag_commands():
    text = rb.checklist("0.3.0")
    assert "release/0.3" in text and "v0.3.0-rc.1" in text and "git tag -a v0.3.0 " in text
    assert "cherry-pick -x" in rb.checklist("0.2.2", hotfix=True) and rb.checklist("0.2.2", hotfix=True).startswith("Hotfix 0.2.2")


def test_the_command_line(capsys):
    assert rb.main(["branch", "0.4.1"]) == 0 and capsys.readouterr().out.strip() == "release/0.4"
    assert rb.main(["branch", "0.4"]) == 1
    assert rb.main(["nope"]) == 1
