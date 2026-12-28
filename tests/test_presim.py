"""Practice cooks for the setup page (roastcmd/presim.py). The server's side is in test_practice_routes.py."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd import planner, presim, presim_stories, profiles
from roastcmd.models import Roast

DINNER = datetime(2026, 12, 25, 18, 0, tzinfo=timezone.utc)
ROAST = Roast(9.6, 9.5, 23.0, ribs=4, start_temp_f=38.0)


def _plan(**kw):
    return profiles.plan_for("prime-rib-cold-start", **kw)


def test_the_same_seed_is_the_same_cook():
    plan = _plan(dinner_time=DINNER)
    a, b = (presim.practice_cook(ROAST, plan, DINNER - timedelta(hours=5), 4) for _ in range(2))
    assert a == b
    assert plan == _plan(dinner_time=DINNER)


def test_a_cook_that_starts_late_raises_the_oven_and_gains_time():
    plan = _plan(dinner_time=DINNER)
    start = planner.put_in_time(ROAST, plan)["put_in_at"] + timedelta(minutes=70)
    c = presim.practice_cook(ROAST, plan, start, 1)
    assert c["fixed"]["sets"] == [[0.0, plan.low_oven_f]]
    assert c["steered"]["sets"][-1][1] > plan.low_oven_f
    assert c["steered"]["early_min"] > c["fixed"]["early_min"]


def test_without_a_dinner_time_the_oven_is_left_alone():
    c = presim.practice_cook(ROAST, _plan(), DINNER, 1)
    assert c["steered"] is None and c["fixed"]["early_min"] is None and c["fixed"]["pull_min"] > 60


def test_a_roast_that_never_gets_there_has_no_pull():
    c = presim.practice_cook(ROAST, replace(_plan(), low_oven_f=110.0), DINNER, 1)
    assert c["fixed"]["pull_min"] is None


def _story(sid, seed=0):
    plan = _plan(dinner_time=DINNER)
    return presim.practice_cook(ROAST, plan, planner.put_in_time(ROAST, plan)["put_in_at"], seed, sid)


def test_every_story_is_cooked_or_says_why_not_and_keeps_its_words():
    files = {f.stem: f.read_text(encoding="utf-8") for f in presim_stories.STORY_DIR.glob("*.md")}
    got = {s["id"]: s for s in presim_stories.stories()}
    assert set(got) == set(files)
    for sid, s in got.items():
        assert bool(s["yours"]) != bool(s["not_cooked"])
        for p in s["story"] + s["good_outcome"] + s["behind"]:
            assert p in files[sid]


def test_a_slipped_probe_ruins_the_roast_only_without_the_app():
    c = _story("168-suspicious-reading")
    assert c["fixed"]["pull_f"] < 100
    assert [k for _, k, _ in c["steered"]["did"] if k in ("slip", "check")] == ["slip", "check"]
    assert abs(c["steered"]["pull_f"] - 118) < 2


def test_a_power_cut_cools_the_oven_and_costs_time():
    plan = _plan(dinner_time=DINNER)
    d = presim._draw(ROAST, plan, 0)
    cut, plain = (presim._Oven(ROAST, plan, d, DINNER, t, 200) for t in (presim.TWISTS["176-lights-out"], presim.PLAIN))
    assert cut.out == [84, 129, 154]
    assert cut.air[150] < 160 < 220 < plain.air[150] and cut.air[190] > 220
    cut.set(140.0, 300.0)       # somebody turns the dial once the power is back
    assert cut.out[2] == 140 and cut.air[185] > 270
    assert _story("176-lights-out")["fixed"]["pull_min"] > presim.practice_cook(
        ROAST, plan, planner.put_in_time(ROAST, plan)["put_in_at"], 0)["fixed"]["pull_min"]


def test_a_dinner_that_moves_is_judged_against_its_last_time():
    c = _story("163-the-late-guests")
    assert datetime.fromisoformat(c["dinner"]) == DINNER + timedelta(minutes=45)
    assert ["dinner", 45] in [e[1:] for e in c["steered"]["did"]]


def test_a_dead_probe_leads_to_a_check_before_the_roast_comes_out():
    c = _story("177-the-handoff", 2)
    assert c["steered"]["did"][-1][1] == "check" and abs(c["steered"]["pull_f"] - 118) < 5


def test_somebody_turning_the_oven_up_is_undone_only_with_the_app():
    c = _story("late-then-early", 1)
    assert c["fixed"]["sets"][-1][1] == 325 and [k for _, k, _ in c["fixed"]["did"]] == ["turned_up"]
    assert [k for _, k, _ in c["steered"]["did"]].count("turned_up") == 1
    assert c["steered"]["sets"][-1][1] < 325
    assert 0 <= c["steered"]["early_min"] < c["fixed"]["early_min"]


@pytest.mark.parametrize("p", profiles.PROFILES, ids=lambda p: p.id)
def test_every_profile_can_be_practiced(p):
    """Every cut: with and without a sear, with a safe temperature, from a cold and a preheated oven."""
    w, length, girth = profiles.CUTS[p.cut].example
    roast = Roast(w, length, girth, bone_in=p.bone_in, cut=p.cut, start_temp_f=38.0)
    plan = profiles.plan_for(p.id, dinner_time=DINNER)
    presim.check(roast, plan, True)
    c = presim.practice_cook(roast, plan, planner.put_in_time(roast, plan)["put_in_at"], 0)
    for k in ("fixed", "steered"):
        assert abs(c[k]["pull_f"] - plan.pull_temp_f) < 3 and c[k]["early_min"] > -60


def test_a_pull_the_app_calls_not_safe_is_marked():
    """Pork must reach 145 F and counts on 5 F in the rest, so nothing under 140 F is good enough, whatever was planned."""
    roast = Roast(*profiles.CUTS["pork_loin"].example, bone_in=False, cut="pork_loin", start_temp_f=38.0)
    seen = set()
    for pull_f in (140.0, 125.0):
        plan = profiles.plan_for("pork-loin", dinner_time=DINNER, pull_temp_f=pull_f)
        at = planner.put_in_time(roast, plan)["put_in_at"]
        for seed in range(6):
            c = presim.practice_cook(roast, plan, at, seed, "177-the-handoff")
            for k in ("fixed", "steered"):
                assert c[k]["not_safe"] == (c[k]["pull_f"] < 140), c[k]["pull_f"]
                seen.add((pull_f, k, c[k]["not_safe"]))
    # planned at 140: by the clock some come out too early; with the app none does. Planned at 125: with the app all do.
    assert (140.0, "fixed", True) in seen and (140.0, "steered", True) not in seen and (125.0, "steered", False) not in seen
    assert not _story("168-suspicious-reading")["fixed"]["not_safe"]    # beef has no safe temperature in the app


def test_a_plan_that_cannot_be_practiced_says_why():
    for plan, stories, why in ((_plan(serve_temp_f=130.0), False, "serving temperature"), (_plan(), True, "dinner time"),
                               (replace(_plan(), low_oven_f=110.0), False, "16 hours")):
        with pytest.raises(ValueError, match=why):
            presim.check(ROAST, plan, stories)


def test_a_missing_stories_folder_gives_no_stories(monkeypatch, tmp_path):
    monkeypatch.setattr(presim_stories, "STORY_DIR", tmp_path)
    presim_stories.stories.cache_clear()
    try:
        assert presim_stories.stories() == []
    finally:
        presim_stories.stories.cache_clear()


def test_the_docker_image_gets_the_stories():
    root = presim_stories.STORY_DIR.parents[1]
    assert "COPY scenarios/stories ./scenarios/stories" in (root / "Dockerfile").read_text(encoding="utf-8")
    ignored = (root / ".dockerignore").read_text(encoding="utf-8").split()
    assert "scenarios" not in ignored and ignored.index("scenarios/*") < ignored.index("!scenarios/stories")
