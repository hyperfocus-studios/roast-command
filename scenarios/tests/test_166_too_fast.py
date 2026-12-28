"""What only story 166 needs: a roast that is far too early, and an oven that runs hot."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import simulate as sim  # noqa: E402

SCRIPT = sim.load_scripts()["166-too-fast"]
QUESTIONS = SCRIPT["helper_questions"]


def run(version="responds_well", change=None):
    """Rows by time, the middle by time, and the peak of the slowest-heating point, without sensor noise."""
    script = copy.deepcopy(SCRIPT)
    if change:
        change(script)
    rows, _, ledger = sim.simulate(script, version, noise_f=0)
    fields = ledger["fields"]["beef"]
    middle = {r["time"]: f[0, 0] for r, f in zip(rows, fields)}
    return {r["time"]: r for r in rows}, middle, sim.slowest_point_peak(fields)


def action(script, clock):
    return next(a for a in script["versions"]["responds_well"]["actions"] if a["at"] == clock)


def moved(old, new):
    return lambda script: action(script, old).update(at=new)


def test_true_answers_match_the_simulation():
    _, middle, _ = run("does_nothing")
    ready = next(t for t, f in middle.items() if f >= 130)
    assert QUESTIONS[0]["true_answer"]["value"] == f"Left in, the middle reaches 130 F at {ready}."
    assert middle["15:45"] == pytest.approx(72, abs=1)

    rows, events, _ = sim.simulate(SCRIPT, "responds_well")
    out = sim.to_clock(sim.when(events, "take_out"))
    reads = {r["time"]: r["instant_reads_f"] for r in rows}[out]
    assert QUESTIONS[1]["true_answer"]["value"] == f"Out at {out}, at {reads} F"

    rows, middle, _ = run()
    assert max(f for t, f in middle.items() if "16:20" <= t <= "17:25") == pytest.approx(132, abs=0.6)
    for start, end, true_f in (("15:20", "16:15", 285), ("17:30", "18:30", 205)):
        oven = [r["cooker_true_f"] for t, r in rows.items() if start <= t <= end]
        assert sum(oven) / len(oven) == pytest.approx(true_f, abs=6)


def test_the_deadline_for_taking_it_out():
    assert QUESTIONS[1]["useful_until"]["at"] == "16:25"
    assert run(change=moved("16:20", "16:25"))[2] <= 135
    assert run(change=moved("16:20", "16:26"))[2] > 135


def test_turning_the_oven_down_is_not_enough():
    def stays_in(script):
        action(script, "16:20")["effect"] = {"type": "oven_on", "set_f": 170}
        action(script, "17:25").pop("effect")
    assert run(change=stays_in)[2] == pytest.approx(150, abs=1)


def test_the_counter_alone_leaves_it_lukewarm():
    rows, _, peak = run(change=lambda s: action(s, "17:25").pop("effect"))
    assert 130 <= peak <= 135
    assert rows["18:30"]["beef_coldest_f"] == pytest.approx(90, abs=1)


def test_the_holding_has_small_margins():
    assert run(change=moved("17:25", "17:15"))[2] == pytest.approx(136, abs=0.6)
    assert run(change=moved("17:25", "17:35"))[0]["18:30"]["beef_coldest_f"] == pytest.approx(129, abs=0.6)


def test_an_exact_oven_would_still_be_far_ahead_of_the_recipe():
    _, middle, _ = run("does_nothing", lambda s: s["cooker"].update(offset_f=0))
    assert middle["16:15"] == pytest.approx(97, abs=1)
    assert next(t for t, f in middle.items() if f >= 130) == "17:03"
