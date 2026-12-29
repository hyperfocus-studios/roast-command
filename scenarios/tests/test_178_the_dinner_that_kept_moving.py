"""What only story 178 needs: a roast that rests, goes back in to brown, and a dinner time that keeps moving."""
import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import simulate as sim  # noqa: E402

SCRIPT = sim.load_scripts()["178-the-dinner-that-kept-moving"]
QUESTIONS = SCRIPT["helper_questions"]
DOOR = {"type": "door_open", "seconds": 30}


def run(script, version):
    rows, events, ledger = sim.simulate(script, version, noise_f=0)
    fields = ledger["fields"]["beef"]
    return {r["time"]: r for r in rows}, {r["time"]: f[0, 0] for r, f in zip(rows, fields)}, fields, events


@pytest.fixture(scope="module")
def cooks():
    return {v: run(SCRIPT, v) for v in SCRIPT["versions"]}


def taken_out_at(clock):
    """The peak of the slowest-heating point in `responds_well` with another take-out time."""
    script = copy.deepcopy(SCRIPT)
    next(e for e in script["timeline"] if e["at"] == "16:52")["at"] = clock
    return sim.slowest_point_peak(run(script, "responds_well")[2])


def other_plan(out, second_set_f, oven_up, brown, serve):
    """The same roast, with its own times for coming out, browning and dinner."""
    script = copy.deepcopy(SCRIPT)
    script["timeline"] = [e for e in script["timeline"] if e["at"] in ("12:45", "15:17")]
    script["timeline"][1]["effect"]["set_f"] = second_set_f
    done = sim.to_clock(sim.to_minutes(brown) + 10)
    script["versions"] = {"plan": {"actions": [
        {"at": out, "what": "", "effect": [DOOR, {"type": "take_out", "food": "beef", "tent": True}, {"type": "oven_off"}]},
        {"at": oven_up, "what": "", "effect": {"type": "oven_on", "set_f": 475}},
        {"at": brown, "what": "", "effect": [DOOR, {"type": "put_in", "food": "beef"}]},
        {"at": done, "what": "", "effect": [DOOR, {"type": "take_out", "food": "beef"}]},
        {"at": serve, "what": "", "effect": {"type": "serve", "food": "beef"}}]}}
    return run(script, "plan")


def test_both_versions_are_the_same_until_the_roast_has_rested(cooks):
    a, b = (cooks[v][1] for v in ("does_nothing", "responds_well"))
    assert all(a[t] == b[t] for t in a if t <= "17:20")


def test_browning_heats_the_outside_and_hardly_moves_the_middle(cooks):
    rows, middle, _, _ = cooks["responds_well"]
    assert rows["18:22"]["cooker_true_f"] > 450
    assert rows["18:22"]["beef_surface_f"] < 110 and rows["18:32"]["beef_surface_f"] > 190
    assert rows["18:22"]["beef_coldest_f"] < 100 < rows["18:37"]["beef_coldest_f"]
    assert middle["18:37"] == pytest.approx(middle["18:22"], abs=2)


def test_take_out_deadline():
    assert taken_out_at(QUESTIONS[2]["useful_until"]["at"]) <= 135
    assert taken_out_at("16:58") > 135
    assert taken_out_at("17:20") == pytest.approx(139, abs=1)


def test_half_past_five_was_just_possible():
    for brown, serve in (("17:15", "17:30"), ("17:20", "17:35")):
        fields = other_plan("16:52", 250, "16:53", brown, serve)[2]
        assert 129.5 <= sim.slowest_point_peak(fields) <= 131.5


def test_first_plan_would_have_worked():
    fields = other_plan("17:00", 225, "17:15", "17:45", "18:00")[2]
    assert 130 <= sim.slowest_point_peak(fields) <= 135


def test_turning_the_oven_up_a_little_gains_only_minutes(cooks):
    def reaches_118(middle):
        return sim.to_minutes(next(t for t, f in middle.items() if f >= 118))
    steady = other_plan("17:00", 225, "17:15", "17:45", "18:00")[1]
    assert 3 <= reaches_118(steady) - reaches_118(cooks["responds_well"][1]) <= 10


def test_true_answers_match_the_script(cooks):
    rows, middle, _, events = cooks["responds_well"]
    assert middle["15:15"] == pytest.approx(82, abs=1)
    assert middle["15:15"] - middle["15:05"] == pytest.approx(5, abs=0.5)
    answer = QUESTIONS[3]["true_answer"]["value"]
    for clock in ("17:52", "18:22", "18:32", "18:37"):
        assert clock in answer and any(e["at"] == clock for e in events)
    assert sim.to_clock(sim.when(events, "serve")) == "18:37"
    food = SCRIPT["food"][0]
    assert f"{food['weight_lb'] * 16 / 11:.1f} oz" in QUESTIONS[1]["true_answer"]["value"]
