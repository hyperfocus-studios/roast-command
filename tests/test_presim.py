"""Simulations for the setup page (roastcmd/presim.py). The server's side is in test_simulation_routes.py."""
import math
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
    a, b = (presim.one_run(ROAST, plan, DINNER - timedelta(hours=5), 4) for _ in range(2))
    assert a == b
    assert plan == _plan(dinner_time=DINNER)


def test_the_app_raises_the_oven_when_a_start_is_late_and_missing_it_costs_time():
    plan = _plan(dinner_time=DINNER)
    start = planner.put_in_time(ROAST, plan)["put_in_at"] + timedelta(minutes=70)
    now, late, missed = (presim.one_run(ROAST, plan, start, 1, response=r) for r in presim.RESPONSES)
    assert missed["sets"] == [[0.0, plan.low_oven_f]]
    assert now["sets"][-1][1] > plan.low_oven_f and now["early_min"] > missed["early_min"]
    assert late["sets"][1][0] == now["sets"][1][0] + presim.ACT_LATE_MIN


def test_without_a_dinner_time_the_oven_is_left_alone():
    c = presim.one_run(ROAST, _plan(), DINNER, 1)
    assert c["response"] is None and c["early_min"] is None and c["pull_min"] > 60 and len(c["sets"]) == 1


def test_a_roast_that_never_gets_there_has_no_pull():
    c = presim.one_run(ROAST, replace(_plan(), low_oven_f=110.0), DINNER, 1)
    assert c["pull_min"] is None and not presim.on_time(c)


def _story(sid, seed=0, response="now", **kw):
    plan = _plan(dinner_time=DINNER)
    return presim.one_run(ROAST, plan, planner.put_in_time(ROAST, plan)["put_in_at"], seed, sid, None, response, **kw)


def _cook(early, finished=True):
    return {"early_min": early, "finished": finished and early is not None}


def test_an_earlier_start_is_suggested_only_when_too_few_finish_by_dinner():
    assert presim.start_earlier([_cook(5)] * 9 + [_cook(-60)]) is None          # 9 of 10 already do
    assert presim.start_earlier([_cook(5)] * 8 + [_cook(-22), _cook(-60)]) == 25     # enough for the ninth, in steps of 5 min
    assert presim.start_earlier([_cook(5)] * 8 + [_cook(-4), _cook(-60)]) is None    # too little to matter
    assert presim.start_earlier([_cook(-900)]) == presim.MAX_EARLIER_MIN
    assert presim.start_earlier([_cook(None), _cook(-30, finished=False)]) is None    # nothing that an earlier start would fix


def _pulled(profile, pull_f, minute=None, **kw):
    """`_result` for a roast that is pulled when its center is at pull_f, well before dinner, or at a given minute."""
    p = profiles.get_profile(profile)
    roast = Roast(*profiles.CUTS[p.cut].example, bone_in=p.bone_in, cut=p.cut, start_temp_f=38.0)
    plan = profiles.plan_for(profile, dinner_time=DINNER, **kw)
    oven = presim._Oven(roast, plan, presim._draw(roast, plan, 0), DINNER - timedelta(hours=9), presim.PLAIN, 200)
    if minute is None:
        minute = presim.first_crossing(presim.np.arange(presim.STEPS + 1.0), oven.core, pull_f)
    return presim._result(oven, minute, [], DINNER)


@pytest.mark.parametrize("profile,off,not_safe,off_plan,finished", [
    ("prime-rib-cold-start", 0, False, None, True), ("prime-rib-cold-start", -4.5, False, None, True),
    ("prime-rib-cold-start", -5.5, False, "under", False), ("prime-rib-cold-start", 5.5, False, "over", True),
    ("pork-loin", 0, False, None, True), ("pork-loin", -2, True, None, False), ("pork-loin", -9, True, "under", False),
    ("pork-loin", 9, False, "over", True)])
def test_a_pull_that_is_too_early_never_counts_as_finished(profile, off, not_safe, off_plan, finished):
    """Not safe, or more than 5 F under the plan: beef has no safe temperature in the app, so only the second catches it."""
    pull = profiles.plan_for(profile).pull_temp_f
    c = _pulled(profile, pull + off, pull_temp_f=pull)
    assert c["early_min"] > 0
    assert (c["not_safe"], c["off_plan"], c["finished"], presim.on_time(c)) == (not_safe, off_plan, finished, finished)
    assert presim.start_earlier([{**c, "early_min": -60}]) == (60 if finished else None)
    assert not presim.on_time({**c, "early_min": -1})


@pytest.mark.parametrize("late", [0.5, 4, 14])     # a curve point is due every 5 min, also after the last minute
def test_a_pull_after_the_last_simulated_minute_counts_as_none(late):
    c = _pulled("prime-rib-cold-start", None, presim.STEPS + late)
    assert c["pull_min"] is None and c["pull_f"] is None and c["early_min"] is None and not presim.on_time(c)
    assert c["curve"][-1][0] == presim.STEPS
    assert _pulled("prime-rib-cold-start", None, presim.STEPS)["pull_min"] == presim.STEPS


@pytest.mark.parametrize("response", ["now", "missed"])
def test_an_alarm_heard_after_the_last_simulated_minute_is_the_same_with_and_without_the_app(response, monkeypatch):
    plan, story = _plan(dinner_time=DINNER), "173-the-beep-nobody-heard"
    due = presim.one_run(ROAST, plan, DINNER - timedelta(hours=5), 0, story, None, response)["pull_min"] - 15
    monkeypatch.setattr(presim, "STEPS", math.ceil(due) + 5)    # it is ready 5 min before the end, and heard 15 min later
    c = presim.one_run(ROAST, plan, DINNER - timedelta(hours=5), 0, story, None, response)
    assert c["pull_min"] is None and not c["finished"]


def test_every_story_meets_every_response():
    n = 3 * len(presim.TWISTS)
    run = presim.Run(ROAST, _plan(dinner_time=DINNER), DINNER, n)
    assert len({(c[4], r) for c, r in zip(run.cooks, run._responses)}) == n


def test_a_shortened_run_has_every_story_and_the_slipped_probe_with_the_advice_missed():
    run = presim.Run(ROAST, _plan(dinner_time=DINNER), DINNER, 42)
    assert sorted(c[3] for c in run.cooks) == list(range(42))
    for started, keep in ((1, 14), (14, 14), (15, 28), (29, 42)):
        run = presim.Run(ROAST, _plan(dinner_time=DINNER), DINNER, 42)
        run.futures = [presim.Future() for _ in run.cooks]
        for f in run.futures[:started]:
            f.set_running_or_notify_cancel()
        assert run.shorten() == keep == len(run.cooks) == len(run._responses)
        assert [f.cancelled() for f in run.futures] == [i >= keep for i in range(42)]
        assert {c[4] for c in run.cooks} == set(presim.TWISTS)
        assert ("168-suspicious-reading", "missed") in {(c[4], r) for c, r in zip(run.cooks, run._responses)}


def test_the_slipped_probe_that_a_short_run_keeps_is_not_safe_for_pork():
    roast = Roast(*profiles.CUTS["pork_loin"].example, bone_in=False, cut="pork_loin", start_temp_f=38.0)
    plan = profiles.plan_for("pork-loin", dinner_time=DINNER)
    run = presim.Run(roast, plan, planner.put_in_time(roast, plan)["put_in_at"], 42)
    i = [c[4] for c in run.cooks].index("168-suspicious-reading")
    assert i < 14 and presim.one_run(*run.cooks[i], None, run._responses[i])["not_safe"]


def test_every_story_is_cooked_or_says_why_not_and_keeps_its_words():
    files = {f.stem: f.read_text(encoding="utf-8") for f in presim_stories.STORY_DIR.glob("*.md")}
    got = {s["id"]: s for s in presim_stories.stories()}
    assert set(got) == set(files)
    for sid, s in got.items():
        assert bool(s["yours"]) == bool(s["trouble"]) != bool(s["not_cooked"])
        for p in s["story"] + s["good_outcome"] + s["behind"]:
            assert p in files[sid]


def test_a_slipped_probe_ruins_the_roast_only_if_the_warning_is_missed():
    assert _story("168-suspicious-reading", response="missed")["pull_f"] < 100
    for how in ("now", "late"):
        c = _story("168-suspicious-reading", response=how)
        assert [k for _, k, _ in c["did"] if k in ("slip", "check")] == ["slip", "check"] and abs(c["pull_f"] - 118) < 2


def _did(c, *kinds):
    return [e for e in c["did"] if e[1] in kinds]


def test_a_missed_warning_still_shows_what_went_wrong_and_when():
    """At the same minute as in the run that follows the app, whose oven is the same until then."""
    slip = _story("168-suspicious-reading", response="missed")
    assert _did(slip, "slip", "check", "own_check") == [[slip["did"][0][0], "slip", 31]]
    assert 0 <= slip["pull_min"] - slip["did"][0][0] <= 1       # it reads far too high, so out it comes
    plan = _plan(dinner_time=DINNER)
    expected = planner.prior_cook_minutes(ROAST, plan, plan.low_oven_f)[1]
    dead = _story("177-the-handoff", response="missed")
    assert dead["did"] == [[math.ceil(0.8 * expected), "dies", None]] == _did(_story("177-the-handoff"), "dies")
    turkey = _story("180-the-first-turkey", response="missed")
    (m, _, by), (checked, _, really) = turkey["did"]
    assert [k for _, k, _ in turkey["did"]] == ["slip", "own_check"] and by == 19 and m <= checked < turkey["pull_min"]
    assert abs(really - (118 - 16)) <= 1 and abs(turkey["pull_f"] - 118) < 1    # so the roast stays in until it is ready


def test_a_missed_battery_warning_is_not_shown_when_the_roast_came_out_first(monkeypatch):
    monkeypatch.setitem(presim.TWISTS, "177-the-handoff", replace(presim.TWISTS["177-the-handoff"], probe_dies=3.0))
    assert _story("177-the-handoff", response="missed")["did"] == []


def test_a_power_cut_cools_the_oven_and_costs_time():
    plan = _plan(dinner_time=DINNER)
    d = presim._draw(ROAST, plan, 0)
    cut, plain = (presim._Oven(ROAST, plan, d, DINNER, t, 200) for t in (presim.TWISTS["176-lights-out"], presim.PLAIN))
    assert cut.out == [84, 129, 154]
    assert cut.air[150] < 160 < 220 < plain.air[150] and cut.air[190] > 220
    cut.set(140.0, 300.0)       # somebody turns the dial once the power is back
    assert cut.out[2] == 140 and cut.air[185] > 270
    assert _story("176-lights-out", response="missed", cost=True)["delay_min"] > 10


def test_a_dinner_that_moves_is_judged_against_its_last_time():
    c = _story("163-the-late-guests")
    assert datetime.fromisoformat(c["dinner"]) == DINNER + timedelta(minutes=45)
    assert ["dinner", 45] in [e[1:] for e in c["did"]]


def test_a_dead_probe_leads_to_a_check_before_the_roast_comes_out():
    c = _story("177-the-handoff", 2)
    assert c["did"][-1][1] == "check" and abs(c["pull_f"] - 118) < 5


def test_somebody_turning_the_oven_up_is_undone_only_by_following_the_app():
    now, missed = (_story("late-then-early", 1, how) for how in ("now", "missed"))
    assert missed["sets"][-1][1] == 325 and [k for _, k, _ in missed["did"]] == ["turned_up"]
    assert [k for _, k, _ in now["did"]].count("turned_up") == 1 and now["sets"][-1][1] < 325
    assert 0 <= now["early_min"] < missed["early_min"]


@pytest.mark.parametrize("p", profiles.PROFILES, ids=lambda p: p.id)
def test_every_profile_can_be_simulated(p):
    """Every cut: with and without a sear, with a safe temperature, from a cold and a preheated oven."""
    w, length, girth = profiles.CUTS[p.cut].example
    roast = Roast(w, length, girth, bone_in=p.bone_in, cut=p.cut, start_temp_f=38.0)
    plan = profiles.plan_for(p.id, dinner_time=DINNER)
    presim.check(roast, plan)
    for how in ("now", "missed"):
        c = presim.one_run(roast, plan, planner.put_in_time(roast, plan)["put_in_at"], 0, response=how)
        assert abs(c["pull_f"] - plan.pull_temp_f) < 3 and c["early_min"] > -60


def test_a_pull_the_app_calls_not_safe_is_marked():
    """Pork must reach 145 F and counts on 5 F in the rest, so nothing under 140 F is good enough, whatever was planned."""
    roast = Roast(*profiles.CUTS["pork_loin"].example, bone_in=False, cut="pork_loin", start_temp_f=38.0)
    seen = set()
    for pull_f in (140.0, 125.0):
        plan = profiles.plan_for("pork-loin", dinner_time=DINNER, pull_temp_f=pull_f)
        at = planner.put_in_time(roast, plan)["put_in_at"]
        for seed in range(6):
            for how in ("now", "missed"):
                c = presim.one_run(roast, plan, at, seed, "177-the-handoff", None, how)
                assert c["not_safe"] == (c["pull_f"] < 140), c["pull_f"]
                seen.add((pull_f, how, c["not_safe"]))
    # planned at 140: by the clock some come out too early, with the app none does. Planned at 125: with the app all do.
    assert (140.0, "missed", True) in seen and (140.0, "now", True) not in seen and (125.0, "now", False) not in seen
    assert not _story("168-suspicious-reading", response="missed")["not_safe"]    # beef has no safe temperature in the app


def test_a_plan_that_cannot_be_simulated_says_why():
    for plan, why in ((_plan(serve_temp_f=130.0), "serving temperature"), (_plan(), "dinner time"),
                      (replace(_plan(), low_oven_f=110.0), "16 hours")):
        with pytest.raises(ValueError, match=why):
            presim.check(ROAST, plan)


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
