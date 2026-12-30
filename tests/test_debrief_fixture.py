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


def to_the_second(x):
    """Times cut to the second: the last digits of a simulated time can differ between machines (#42)."""
    if isinstance(x, dict):
        return {k: to_the_second(v) for k, v in x.items()}
    if isinstance(x, list):
        return [to_the_second(v) for v in x]
    return x[:19] if isinstance(x, str) and x[:2] == "20" and x[10:11] == "T" else x


def test_the_generator_still_makes_the_committed_debriefs(made, committed):
    """Everything but the forecast numbers, which move with the engine and need not be regenerated each time."""
    assert [c["id"] for c in made["cooks"]] == [c["id"] for c in committed["cooks"]]
    assert list(made["debriefs"]) == list(committed["debriefs"])
    for cid, new in made["debriefs"].items():
        old = committed["debriefs"][cid]
        assert set(new) == set(old), AGAIN
        for part in ("roast", "plan", "alerts", "log", "notes"):
            assert to_the_second(new[part]) == to_the_second(old[part]), f"{cid} {part}: {AGAIN}"


def test_a_debrief_and_the_notifications_page_have_the_same_alerts(committed):
    kept = json.loads((FIXTURES / "notices.json").read_text(encoding="utf-8"))["cooks"]
    for cid, d in committed["debriefs"].items():
        want = [n for n in kept if n["cook_id"] == cid]
        assert d["alerts"] == want[::-1]     # newest first there, oldest first here
    assert any(d["alerts"] for d in committed["debriefs"].values())
