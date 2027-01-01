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


COMPOSE = "services:\n  roast:\n    # a comment about :0.1 stays\n    image: ghcr.io/hyperfocus-studios/roast-command:0.2\n    ports: ['8000']\n"


def test_the_image_tag_is_read_from_the_compose_file():
    assert rb.image_tag_in(COMPOSE) == "0.2"
    for bad in ("services: {}\n", COMPOSE + "  b:\n    image: ghcr.io/o/r:0.1\n", "image: ghcr.io/o/r:latest\n"):
        with pytest.raises(ValueError):
            rb.image_tag_in(bad)


@pytest.mark.parametrize("version,tag", [("0.3.0", "0.3"), ("0.3.4", "0.3"), ("1.0.0", "1.0")])
def test_the_image_tag_follows_the_minor_version_and_nothing_else_changes(version, tag):
    out = rb.set_image_tag(COMPOSE, version)
    assert out == COMPOSE.replace("roast-command:0.2", f"roast-command:{tag}")
    assert "# a comment about :0.1 stays" in out and rb.set_image_tag(out, version) == out


def test_the_real_compose_file_can_be_set():
    real = (Path(rb.VERSION_FILE).parent.parent / "compose.yaml").read_text(encoding="utf-8")
    assert rb.image_tag_in(rb.set_image_tag(real, "9.8.7")) == "9.8"


RC_TAGS = ["v0.2.2", "v0.3.0-rc.1", "v0.3.0-rc.2", "v0.3.0-rc.10", "v0.3.1-rc.1", "v0.4.0-rc.1", "v0.3.0", "junk"]


def test_the_next_candidate_number_counts_the_candidates_of_that_version_only():
    assert rb.next_rc(RC_TAGS, "0.3.0") == 11
    assert rb.next_rc(RC_TAGS, "0.3.1") == 2
    assert rb.next_rc(RC_TAGS, "0.5.0") == 1
    assert rb.candidates(RC_TAGS, "0.3.0")[-1] == (10, "v0.3.0-rc.10")      # 10 is after 2, not before


def test_the_previous_stable_version_can_stay_in_its_own_line():
    tags = ["v0.1.0", "v0.2.0", "v0.2.1", "v0.3.0", "v0.3.1", "v0.4.0-rc.1"]
    assert rb.previous_stable(tags, "0.3.1") == "0.3.0" and rb.previous_stable(tags, "0.3.1", same_line=True) == "0.3.0"
    assert rb.previous_stable(tags, "0.3.0") == "0.2.1" and rb.previous_stable(tags, "0.3.0", same_line=True) is None
    assert rb.previous_stable(tags, "0.1.0") is None


@pytest.mark.parametrize("released,current,expected", [
    ("0.3.0", "0.3.0", "0.4.0"),        # master still says the released version: move on
    ("0.3.0", "0.2.2", "0.4.0"),        # behind it: also move on
    ("0.3.0", "0.4.0", None),           # somebody already did
    ("0.2.3", "0.4.0", None),           # a patch of an older line never moves master back
    ("0.3.1", "0.3.1", "0.4.0"),
])
def test_master_moves_to_the_next_minor_unless_it_is_already_ahead(released, current, expected):
    assert rb.next_dev(released, current) == expected


BODY = "Release 0.3.0\n\n- [ ] CI is green\n- [ ] Release verify passed on the candidate\n- [x] Done already\n- [ ] Tag the release\n"


def test_ticking_changes_exactly_one_open_line():
    out = rb.tick(BODY, "Release verify passed")
    assert out == BODY.replace("- [ ] Release verify", "- [x] Release verify")
    assert rb.tick(out, "CI is green").count("- [x]") == 3


@pytest.mark.parametrize("item", ["Done already", "no such line", "- ", "e"])
def test_ticking_refuses_a_line_that_is_done_missing_or_ambiguous(item):
    with pytest.raises(ValueError):
        rb.tick(BODY, item)


def test_every_line_the_workflows_tick_is_in_the_checklist_once():
    """release-verify.yml, release-after.yml and release-tag.yml tick these parts of lines by their text."""
    for hotfix in (False, True):
        body = rb.checklist("0.3.0", hotfix=hotfix)
        for part in ("Release workflow passed", "Release verify passed on the candidate", "Release verify passed on `v0.3.0`",
                     "Master is ahead of `0.3.0`", "Release notes read and edited",
                     "CI is green on the tip", "names the image", "Tag the candidate", "Tag the release on the same commit"):
            assert rb.tick(body, part).count("- [x]") == 1, part


def test_the_new_commands(tmp_path, capsys):
    tags = tmp_path / "tags.txt"
    tags.write_text("\n".join(RC_TAGS), encoding="utf-8")
    assert rb.main(["next-rc", "--tags", str(tags), "0.3.0"]) == 0 and capsys.readouterr().out.strip() == "11"
    assert rb.main(["latest-rc", "--tags", str(tags), "0.3.0"]) == 0 and capsys.readouterr().out.strip() == "v0.3.0-rc.10"
    assert rb.main(["latest-rc", "--tags", str(tags), "0.9.0"]) == 0 and capsys.readouterr().out.strip() == ""
    assert rb.main(["previous-stable", "--tags", str(tags), "0.3.0"]) == 0 and capsys.readouterr().out.strip() == "v0.2.2"
    assert rb.main(["next-dev", "0.3.0", "0.3.0"]) == 0 and capsys.readouterr().out.strip() == "0.4.0"
    assert rb.main(["next-dev", "0.3.0", "0.4.0"]) == 0 and capsys.readouterr().out.strip() == ""
    compose = tmp_path / "compose.yaml"
    compose.write_text(COMPOSE, encoding="utf-8")
    assert rb.main(["set-image-tag", "0.3.0", "--file", str(compose)]) == 0
    assert rb.main(["image-tag-of", str(compose)]) == 0 and capsys.readouterr().out.strip() == "0.3"
    body = tmp_path / "body.md"
    body.write_text(BODY, encoding="utf-8")
    assert rb.main(["tick", str(body), "--item", "CI is green"]) == 0
    assert "- [x] CI is green" in capsys.readouterr().out
    assert rb.main(["tick", str(body), "--item", "nothing like this"]) == 1


def test_master_s_version_is_the_release_and_the_milestones_only_cross_check_it():
    version, why = rb.next_version(TAGS, MILESTONES, [["bug"]], declared="0.3.0")
    assert version == "0.3.0"                                   # the lowest open milestone says 0.2.2: it only warns
    assert any("WARNING" in line and "0.2.2" in line for line in why)
    version, why = rb.next_version(TAGS, ["v0.3"], [["bug"]], declared="0.3.0")
    assert version == "0.3.0" and not any("WARNING" in line for line in why) and any("v0.3" in line for line in why)


def test_a_declared_version_that_is_not_ahead_is_refused_not_guessed_around():
    for stale in ("0.2.1", "0.2.0", "0.1.9"):
        with pytest.raises(ValueError, match="not above the newest stable tag"):
            rb.next_version(TAGS, MILESTONES, [["enhancement"]], declared=stale)
    with pytest.raises(ValueError):
        rb.next_version(TAGS, MILESTONES, [["bug"]], declared="0.3")


def test_a_declared_version_still_warns_about_odd_jumps_and_labels():
    _, why = rb.next_version(TAGS, ["v0.3"], [["bug"]], declared="0.3.4")
    assert any("WARNING" in line and "does not end in .0" in line for line in why)
    _, why = rb.next_version(TAGS, [], [["bug"]], declared="0.5.0")
    assert any("skips a minor version" in line for line in why)
    _, why = rb.next_version(TAGS, ["v0.2.2"], [["enhancement"]], declared="0.2.2")
    assert any("WARNING" in line and "0.3.0" in line for line in why)
    _, why = rb.next_version(TAGS, ["v0.3"], [], declared="0.3.0")
    assert any("no pull requests were merged" in line for line in why)


def test_a_hand_given_version_or_bump_still_beats_the_declared_one():
    assert rb.next_version(TAGS, MILESTONES, [["bug"]], explicit="0.4.0", declared="0.3.0")[0] == "0.4.0"
    assert rb.next_version(TAGS, MILESTONES, [["bug"]], bump="major", declared="0.3.0")[0] == "1.0.0"


@pytest.mark.parametrize("version,expected", [
    ("0.3.0", "v0.3"), ("0.2.2", "v0.2.2 Docker first run"), ("0.4.0", None), ("0.2.0", None)])
def test_the_milestone_that_names_a_version_is_found_by_its_number(version, expected):
    titles = ["v0.2.2 Docker first run", "v0.3", "Someday", "0.4 no v"]
    assert rb.milestone_for(titles, version) == expected


def test_the_declared_version_and_the_milestone_commands(tmp_path, capsys):
    (tmp_path / "tags").write_text("v0.2.1\n")
    (tmp_path / "ms").write_text("v0.3\n")
    assert rb.main(["next-version", "--tags", str(tmp_path / "tags"), "--milestones", str(tmp_path / "ms"),
                    "--declared", "0.3.0"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "0.3.0"
    assert rb.main(["next-version", "--tags", str(tmp_path / "tags"), "--declared", "0.2.1"]) == 1
    assert rb.main(["milestone-of", "--milestones", str(tmp_path / "ms"), "0.3.0"]) == 0
    assert capsys.readouterr().out.strip() == "v0.3"


@pytest.mark.parametrize("labels,expected", [
    (["bug"], True), (["area:engine", "Enhancement"], True), ([" ci "], True), (["breaking"], False),
    (["area:server"], False), ([], False), (["improvement"], False)])
def test_a_pull_request_has_a_heading_in_the_release_notes_when_it_has_a_type_label(labels, expected):
    assert rb.is_categorized(labels) is expected


def test_the_labels_of_the_release_notes_are_the_ones_the_config_groups_by():
    config = (Path(rb.VERSION_FILE).parent.parent / ".github" / "release.yml").read_text(encoding="utf-8")
    import re as _re
    grouped = set(_re.findall(r"labels: \[([^\]]*)\]", config))
    named = {x.strip() for g in grouped for x in g.split(",") if x.strip() and x.strip() != '"*"'}
    assert named == rb.NOTE_LABELS


def test_the_categorized_command_uses_exit_code_2_for_no(capsys):
    assert rb.main(["categorized", "bug,ci"]) == 0
    assert rb.main(["categorized", "area:engine"]) == 2
    assert rb.main(["categorized", ""]) == 2
