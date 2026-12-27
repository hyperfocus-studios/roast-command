"""The Cookers page's data (#135): which cooks count for a cooker, what is measured, and the format the page reads."""
import importlib.util
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roastcmd.cooker_runs import CookerRuns
from roastcmd.cookers import CookerStore
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore

FIXTURES = Path(__file__).resolve().parents[1] / "web" / "fixtures"
_spec = importlib.util.spec_from_file_location("make_cookers", FIXTURES / "make_cookers.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

OVEN = "kitchen-oven"
CID = "20261003-1510-prime-rib"
STEPS = [(1, "load", 225), (95, "setpoint", 250), (170, "door", 250)]


@pytest.fixture
def kitchen(tmp_path):
    """A saved oven and one closed cook in it."""
    store, cookers = CookStore(tmp_path / "cooks"), CookerStore(tmp_path / "cookers")
    assert cookers.add_oven("Kitchen oven").id == OVEN
    fx.write_cook(store, CID, OVEN, STEPS, 230, 1)
    return store, cookers


def runs_of(kitchen, **kw):
    [c] = CookerRuns(*kitchen).catalog(**kw)
    return c["runs"]


def edit(store, name, change, cid=CID):
    path = store.path(cid) / name
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    path.write_text("".join(json.dumps(r) + "\n" for r in change(rows)), encoding="utf-8")


def test_a_cook_is_measured_for_the_oven_it_recorded(kitchen):
    [r] = runs_of(kitchen)
    assert (r["id"], r["name"], r["date"], r["empty"]) == (CID, "Prime rib, Oct 3", "2026-10-03", False)
    cold, raised = r["changes"]
    assert (cold["how"], cold["setpoint_f"], cold["roast"]) == ("cold", 225, True)
    assert (raised["how"], raised["setpoint_f"]) == ("up", 250)
    for c in (cold, raised):      # the made-up oven sails 62 F past the set point, give or take 20%
        assert 45 < c["overshoot_f"] < 80 and c["settle_min"] > c["peak_min"] and not c["at_least"]
    assert all(h["offset_f"] == pytest.approx(fx.OVENS[OVEN]["offset"], abs=1) for h in r["holds"])
    [door] = r["doors"]
    assert door["logged"] and door["share"] == pytest.approx(fx.OVENS[OVEN]["door"], abs=0.04) and door["back_min"] > 0


def test_a_cook_that_cannot_teach_the_oven_is_left_out(kitchen):
    store, _ = kitchen
    fx.write_cook(store, "20261004-1500-other", "smoker", STEPS, 200, 2)                   # another cooker
    fx.write_cook(store, "20261005-1500-typed", OVEN, STEPS, 200, 3)
    edit(store, "readings.jsonl", lambda rows: rows[::50], "20261005-1500-typed")          # one reading every 10 min
    fx.write_cook(store, "20261006-1500-imported", OVEN, STEPS, 200, 4)
    (store.path("20261006-1500-imported") / "imported.json").write_text("{}", encoding="utf-8")
    fx.write_cook(store, "20261007-1500-damaged", OVEN, STEPS, 200, 5)
    (store.path("20261007-1500-damaged") / "events.jsonl").write_text("{not json", encoding="utf-8")
    assert [r["id"] for r in runs_of(kitchen)] == [CID]
    assert runs_of(kitchen, running={CID}) == []


def test_a_run_ends_when_the_roast_is_served_or_leaves_for_another_cooker(kitchen):
    store, _ = kitchen
    t = [r["t"] for r in map(json.loads, (store.path(CID) / "readings.jsonl").read_text(encoding="utf-8").splitlines())]
    pull, served = t[600], t[1000]                                                         # 120 and 200 min in
    edit(store, "events.jsonl", lambda rows: [*rows[:2], {"t": pull, "phase": "rest"}, {"t": served, "phase": "done"}])
    assert runs_of(kitchen)[0]["minutes"] == 198
    plan = {"cold_start": True, "cookers": {"low_roast": OVEN, "sear": "smoker"}}
    (store.path(CID) / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    assert runs_of(kitchen)[0]["minutes"] == 118


def test_a_cook_is_measured_again_only_when_its_files_change(kitchen, monkeypatch):
    import roastcmd.cooker_runs as M
    calls, real = [], M.load_run
    monkeypatch.setattr(M, "load_run", lambda p: calls.append(p) or real(p))
    runs = CookerRuns(*kitchen)
    runs.catalog(), runs.catalog()
    assert len(calls) == 1
    edit(kitchen[0], "readings.jsonl", lambda rows: rows[:-10])
    runs.catalog()
    assert len(calls) == 2


def test_a_saved_profile_adds_runs_and_scores_and_wins_over_the_cook(kitchen):
    _, cookers = kitchen
    [r] = runs_of(kitchen)
    saved = [{**r, "name": "Corrected"}, {**r, "id": "test-1", "empty": True, "date": "2026-10-01"}]
    score = {"run": CID, "start_min": 1, "end_min": 200, "with_f": 9.0, "without_f": 20.0, "points": [{"now_min": 11}]}

    def catalog(forecast):
        (cookers.root / OVEN / "profile.json").write_text(json.dumps({"runs": saved, "forecast": forecast}), encoding="utf-8")
        return CookerRuns(*kitchen).catalog()[0]

    got = catalog([score, {**score, "run": "gone"}])
    assert [x["name"] for x in got["runs"]] == [r["name"], "Corrected"]                    # oldest first, the cook once
    assert [t["run"] for t in got["forecast"]] == [CID]                                    # a score needs its run
    assert got["status"] == {"ready": False, "runs": 2, "with_roast": 1}                   # one score is not enough
    assert catalog([score] * 3)["status"]["ready"] is True
    assert catalog([{**score, "with_f": 21.0}] * 3)["status"]["ready"] is False            # no better than the app's own


@pytest.mark.parametrize("text", ["{", "[]", '{"runs": [{"id": "x"}]}', '{"runs": 5}', '{"forecast": [{}]}'])
def test_a_damaged_profile_does_not_hide_the_cooks(kitchen, text):
    (kitchen[1].root / OVEN / "profile.json").write_text(text, encoding="utf-8")
    assert [r["id"] for r in runs_of(kitchen)] == [CID]


def _shape(v):
    """The keys all the way down, with lists merged, so two answers can be compared for format alone."""
    if isinstance(v, dict):
        return {k: _shape(x) for k, x in v.items()}
    if isinstance(v, list) and v and isinstance(v[0], dict):
        return [_shape(v[0])]
    return None


def test_the_fixture_has_the_format_the_server_sends(kitchen, tmp_path):
    hub = Hub(kitchen[0], mode="live", key="k")
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        live = c.get("/api/cookers/profiles").json()["cookers"][0]
    fixture = json.loads((FIXTURES / "cookers.json").read_text(encoding="utf-8"))["cookers"]
    kept = next(c for c in fixture if c["id"] == OVEN)
    assert set(live) == set(kept)
    assert _shape(live["runs"][0]) == _shape(next(r for r in kept["runs"] if r["id"] == CID))


def test_no_cookers_and_a_removed_cooker(kitchen):
    shutil.rmtree(kitchen[1].root)
    assert CookerRuns(*kitchen).catalog() == []
