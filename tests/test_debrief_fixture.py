"""web/fixtures/debrief.json still comes out of its generator (#381)."""
import importlib.util
import json
from datetime import timedelta
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "web" / "fixtures"
_spec = importlib.util.spec_from_file_location("make_debrief_fixture", FIXTURES / "make_debrief_fixture.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

AGAIN = "run python web/fixtures/make_debrief_fixture.py and commit debrief.json"


@pytest.fixture(scope="module")
def made():
    """The generator's output, with few forecasts to be quick: no test here compares a forecast."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(fx, "PREDICT_EVERY", timedelta(hours=1))
        return fx.build()


@pytest.fixture(scope="module")
def committed():
    return json.loads((FIXTURES / "debrief.json").read_text(encoding="utf-8"))


# What the engine forecast: it moves with every engine change, so only its fields are compared, not its values.
FORECAST = {"accuracy", "forecast", "error_min", "forecast_peak_f"}


def differences(new, old, at="", values=True):
    """Where the two differ, as paths. Simulated numbers and times can differ in their last digits between machines
    (#42), so times are compared to the second and numbers to 0.11."""
    if isinstance(new, dict) and isinstance(old, dict):
        out = [f"{at}.{k}" for k in set(new) ^ set(old)]
        for k in set(new) & set(old):
            out += differences(new[k], old[k], f"{at}.{k}", values and k not in FORECAST)
        return out
    if isinstance(new, list) and isinstance(old, list):
        same = len(new) == len(old) or not values     # fewer forecasts here than in the file
        return ([] if same else [at]) + [d for i, (a, b) in enumerate(zip(new, old)) for d in differences(a, b, f"{at}[{i}]", values)]
    if (new is None) != (old is None):
        return [at]
    if not values:
        return []
    if type(new) in (int, float) and type(old) in (int, float):
        return [] if abs(new - old) <= 0.11 else [at]
    if isinstance(new, str) and isinstance(old, str) and new[:2] == "20" and new[10:11] == "T":
        new, old = new[:19], old[:19]
    return [] if new == old else [at]


def test_the_generator_still_makes_the_committed_file(made, committed):
    assert differences(made, committed) == [], AGAIN


@pytest.mark.parametrize("path,value", [
    (("cooks", 0, "weight_lb"), 1.0), (("cooks", 0, "setup"), None), (("debriefs", 0, "oven"), {}),
    (("debriefs", 0, "phases"), []), (("debriefs", 0, "alerts"), []), (("debriefs", 0, "accuracy"), {})])
def test_a_stale_part_of_the_file_is_noticed(committed, path, value):
    stale = json.loads(json.dumps(committed))
    top, i, key = path
    part = stale[top][i] if top == "cooks" else stale[top]["20261126-1410-simulated-roast"]   # the one with alerts and oven readings
    assert part[key] != value
    part[key] = value
    assert differences(committed, stale)


def test_a_debrief_and_the_notifications_page_have_the_same_alerts(committed):
    kept = json.loads((FIXTURES / "notices.json").read_text(encoding="utf-8"))["cooks"]
    for cid, d in committed["debriefs"].items():
        want = [n for n in kept if n["cook_id"] == cid]
        assert d["alerts"] == want[::-1]     # newest first there, oldest first here
    assert any(d["alerts"] for d in committed["debriefs"].values())


def test_one_cook_has_a_damaged_event_line_and_says_so(committed):   # #650
    said = {cid: d["problems"] for cid, d in committed["debriefs"].items() if d["problems"]}
    assert said == {"20261114-1410-simulated-stop": ["Skipped line 2 of events.jsonl: damaged entry."]}, AGAIN


def test_every_record_on_the_record_page_opens_a_cook_in_the_fixture(committed):
    """The Record page links each personal record to that cook's debrief (#385)."""
    records = json.loads((FIXTURES / "awards.json").read_text(encoding="utf-8"))["stats"]["records"]
    assert records
    assert [r["cook_id"] for r in records if r["cook_id"] not in committed["debriefs"]] == [], AGAIN
    by_id = {r["id"]: r for r in records}
    heaviest, longest = by_id["heaviest-roast"], by_id["longest-rest"]
    assert committed["debriefs"][heaviest["cook_id"]]["weight_lb"] == heaviest["value"], AGAIN
    assert committed["debriefs"][longest["cook_id"]]["rest"]["minutes"] == longest["value"], AGAIN
