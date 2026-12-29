"""Tests that only story 171 needs. Run with: py -3.14 -m pytest tests
"""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import simulate as sim  # noqa: E402

SCRIPT = sim.load_scripts()["171-the-old-hand"]


def run(version, script=SCRIPT, **options):
    rows, events, ledger = sim.simulate(script, version, **options)
    return {r["time"]: r for r in rows}, events, sim.slowest_point_peak(ledger["fields"]["lamb"])


def with_oven_error(offset_f):
    script = copy.deepcopy(SCRIPT)
    script["cooker"]["offset_f"] = offset_f
    return script


def test_oven_holds_about_285_as_the_story_says():
    rows = list(run("does_nothing")[0].values())
    air = [r["cooker_true_f"] for r in rows if "16:35" <= r["time"] < "17:30"]
    assert sum(air) / len(air) == pytest.approx(285, abs=3)
    assert max(air) < 305


def test_moved_thermometer_shows_ice_water_then_the_oven_then_the_lamb():
    rows = run("responds_well")[0]
    assert rows["17:35"]["probe_reads_f"] == 32
    in_oven = [r["probe_reads_f"] for t, r in rows.items() if "17:41" <= t <= "17:50"]
    assert max(in_oven) == 306 and 270 <= min(in_oven) < 280
    for t, r in rows.items():  # the lamb is coldest at its middle until it comes out
        if t <= "17:32" or "17:54" <= t <= "18:23":
            assert r["probe_reads_f"] == pytest.approx(r["lamb_coldest_f"], abs=1.5)


def test_probe_in_air_lags_behind_the_oven():
    rows = run("responds_well", noise_f=0)[0]
    assert rows["17:36"]["probe_reads_f"] < rows["17:36"]["cooker_true_f"] - 50


def test_moving_a_thermometer_never_touches_the_food():
    script = copy.deepcopy(SCRIPT)
    for action in script["versions"]["responds_well"]["actions"]:
        if "effect" in action:
            action["effect"] = [x for x in sim.effects_of(action) if x["type"] != "move_thermometer"]
    moved, left = run("responds_well")[0], run("responds_well", script)[0]
    assert [r["lamb_coldest_f"] for r in moved.values()] == [r["lamb_coldest_f"] for r in left.values()]


def test_a_thermometer_cannot_go_just_anywhere():
    script = copy.deepcopy(SCRIPT)
    script["timeline"][2]["effect"] = {"type": "move_thermometer", "thermometer": "probe", "to": "soup"}
    with pytest.raises(ValueError, match="cannot move"):
        run("does_nothing", script)


def test_the_oven_explains_only_part_of_the_gap():
    assert run("does_nothing", with_oven_error(0))[0]["17:30"]["probe_reads_f"] == 78
    assert run("does_nothing", with_oven_error(140))[0]["17:30"]["probe_reads_f"] == 99


def test_both_versions_end_pink_but_the_old_plan_only_just():
    rows, _, peak = run("does_nothing")
    assert rows["18:15"]["probe_reads_f"] == 109 and peak == pytest.approx(132, abs=0.5)
    assert run("responds_well")[2] == pytest.approx(137, abs=0.5)


def test_true_answer_matches_the_simulation():
    rows, events, _ = run("responds_well")
    out = sim.to_clock(sim.when(events, "take_out"))
    known = sim.to_clock(sim.when(events, tag="knows_the_oven_is_low"))
    assert SCRIPT["helper_questions"][3]["true_answer"]["value"] == \
        f"Dial to 365 F at {known}, lamb out at {out}, at {rows[out]['probe_reads_f']} F."
