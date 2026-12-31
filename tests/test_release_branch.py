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


@pytest.mark.parametrize("version,tag", [("0.3.0", ":0.3`"), ("1.0.0", ":1.0`")])
def test_a_new_minor_version_checks_the_compose_file_before_the_candidate(version, tag):
    steps = [line for line in rb.checklist(version).splitlines() if line.startswith("- [ ]")]
    compose = [i for i, line in enumerate(steps) if "`compose.yaml`" in line]
    assert len(compose) == 1 and tag in steps[compose[0]] and rb.branch_for(version) in steps[compose[0]]
    assert compose[0] < next(i for i, line in enumerate(steps) if "Tag the candidate" in line)


@pytest.mark.parametrize("version,hotfix", [("0.2.2", False), ("0.3.1", True)])
def test_a_patch_version_does_not_ask_about_the_compose_file(version, hotfix):
    text = rb.checklist(version, hotfix=hotfix)
    assert "compose.yaml" not in text and "\n\n- [ ] CI is green" in text and "\n\n- [ ] Tag" not in text


def test_the_command_line(capsys):
    assert rb.main(["branch", "0.4.1"]) == 0 and capsys.readouterr().out.strip() == "release/0.4"
    assert rb.main(["branch", "0.4"]) == 1
    assert rb.main(["nope"]) == 1


TAGS = ["v0.1.0", "v0.2.0", "v0.2.1", "v0.3.0-rc.1", "not-a-version"]
MILESTONES = ["v0.2 Hardening", "v0.2.2 Docker first run and release flow", "v0.3", "Someday", "0.4 no v, so not a release"]


def test_the_lowest_open_milestone_above_the_newest_tag_names_the_release():
    version, why = rb.next_version(TAGS, MILESTONES, [["bug"], ["documentation"]])
    assert version == "0.2.2"
    assert not any("WARNING" in line for line in why)


def test_release_candidates_and_odd_tags_do_not_count_as_stable():
    assert rb.stable_versions(TAGS) == [(0, 1, 0), (0, 2, 0), (0, 2, 1)]


def test_a_feature_label_beyond_the_milestone_is_a_warning_not_a_change():
    version, why = rb.next_version(TAGS, MILESTONES, [["enhancement"], ["bug"]])
    assert version == "0.2.2"
    assert any("WARNING" in line and "0.3.0" in line for line in why)


def test_without_a_milestone_the_labels_decide():
    assert rb.next_version(TAGS, [], [["bug"], ["ci"]])[0] == "0.2.2"
    assert rb.next_version(TAGS, [], [["bug"], ["enhancement"]])[0] == "0.3.0"
    assert rb.next_version(TAGS, ["v0.2 Hardening"], [["enhancement"]])[0] == "0.3.0"


def test_breaking_is_a_minor_bump_before_one_point_zero_and_a_major_after():
    assert rb.next_version(["v0.9.0"], [], [["breaking"]])[0] == "0.10.0"
    assert rb.next_version(["v1.4.2"], [], [["breaking"]])[0] == "2.0.0"


def test_versions_sort_by_number_not_by_text():
    assert rb.next_version(["v0.9.0", "v0.10.0", "v0.2.1"], [], [["bug"]])[0] == "0.10.1"


def test_nothing_merged_and_no_milestone_is_refused():
    with pytest.raises(ValueError, match="nothing has been merged"):
        rb.next_version(TAGS, [], [])
    with pytest.raises(ValueError, match="no stable tag"):
        rb.next_version(["v0.3.0-rc.1"], MILESTONES, [["bug"]])


def test_a_milestone_with_nothing_merged_still_gives_its_version_with_a_warning():
    version, why = rb.next_version(TAGS, MILESTONES, [])
    assert version == "0.2.2"
    assert any("WARNING" in line for line in why)


def test_a_bump_or_a_version_by_hand_overrides_the_plan():
    assert rb.next_version(TAGS, MILESTONES, [["bug"]], bump="minor")[0] == "0.3.0"
    assert rb.next_version(TAGS, MILESTONES, [["bug"]], bump="major")[0] == "1.0.0"
    assert rb.next_version(TAGS, MILESTONES, [["bug"]], explicit="0.4.0")[0] == "0.4.0"
    with pytest.raises(ValueError):
        rb.next_version(TAGS, MILESTONES, [["bug"]], explicit="0.2.1")  # not above the newest tag
    with pytest.raises(ValueError):
        rb.next_version(TAGS, MILESTONES, [["bug"]], bump="huge")


def test_a_hotfix_is_the_next_patch_of_the_newest_line_or_of_the_line_asked_for():
    assert rb.next_hotfix(["v0.2.0", "v0.2.1"])[0] == "0.2.2"
    out = ["v0.2.0", "v0.2.1", "v0.3.0", "v0.3.1-rc.1"]
    assert rb.next_hotfix(out)[0] == "0.3.1"
    assert rb.next_hotfix(out, line="0.2")[0] == "0.2.2"
    with pytest.raises(ValueError):
        rb.next_hotfix(out, line="0.1")
    with pytest.raises(ValueError):
        rb.next_hotfix(out, line="0.2.1")


def test_the_command_line_picks_the_version_and_the_checklist_says_why(tmp_path, capsys):
    (tmp_path / "tags").write_text("v0.2.0\nv0.2.1\n")
    (tmp_path / "ms").write_text("v0.2.2 Docker first run\nv0.3\n")
    (tmp_path / "labels").write_text("bug,documentation\n\nci\n")  # a pull request with no labels is an empty line
    assert rb.main(["next-version", "--tags", str(tmp_path / "tags"), "--milestones", str(tmp_path / "ms"),
                    "--labels", str(tmp_path / "labels")]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "0.2.2"
    assert all(line.startswith("# ") for line in out[1:]) and len(out) > 1
    (tmp_path / "why").write_text("\n".join(out[1:]))
    assert rb.main(["checklist", "0.2.2", "--why", str(tmp_path / "why")]) == 0
    text = capsys.readouterr().out
    assert "How 0.2.2 was chosen" in text and "lowest open milestone" in text
    assert rb.main(["next-hotfix", "--tags", str(tmp_path / "tags")]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "0.2.2"
    assert rb.main(["next-version", "--tags", str(tmp_path / "tags"), "--bump", "nope"]) == 1


def test_a_milestone_without_a_v_is_not_a_release_name():
    assert rb.next_version(TAGS, ["0.3 ideas", "1.0 maybe"], [["bug"]])[0] == "0.2.2"


def test_the_version_can_be_read_and_set_in_any_file(tmp_path, capsys):
    f = tmp_path / "init.py"
    f.write_text('"""x"""\n__version__ = "0.2.1"\n', encoding="utf-8")
    assert rb.version_in(f.read_text(encoding="utf-8")) == "0.2.1"
    assert rb.main(["version-of", str(f)]) == 0 and capsys.readouterr().out.strip() == "0.2.1"
    assert rb.main(["set-version", "0.2.2", "--file", str(f)]) == 0
    assert rb.version_in(f.read_text(encoding="utf-8")) == "0.2.2"
    assert rb.main(["version-of", str(tmp_path / "missing.py")]) == 1
    with pytest.raises(ValueError):
        rb.version_in("x = 1")


def test_the_final_tag_command_peels_the_candidate_tag():
    assert "v0.3.0-rc.N^{}" in rb.checklist("0.3.0")
