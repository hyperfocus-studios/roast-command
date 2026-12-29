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
    assert cookers.add("Kitchen oven").id == OVEN
    fx.write_cook(store, CID, OVEN, STEPS, 230, 1)
    return store, cookers


POINT = {"now_min": 11, "t_min": [12], "with_f": [225], "without_f": [230], "with_err_f": 9.0, "without_err_f": 20.0}


def runs_of(kitchen, **kw):
    [c] = CookerRuns(*kitchen).catalog(**kw)["cookers"]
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


def _events(store, minutes_phases):
    """Replace the cook's events: (minute, phase, set point, note)."""
    t = [json.loads(x)["t"] for x in (store.path(CID) / "readings.jsonl").read_text(encoding="utf-8").splitlines()]
    edit(store, "events.jsonl", lambda _: [{"t": t[int(m * 5)], "phase": p, "oven_setpoint_f": sp, "note": n} for m, p, sp, n in minutes_phases])


def test_a_door_before_the_roast_goes_in_does_not_end_the_run(kitchen):
    _events(kitchen[0], [(0.4, "setup", None, "door"), (1, "low_roast", 225, ""), (95, "low_roast", 250, "setpoint")])
    [r] = runs_of(kitchen)
    assert [c["how"] for c in r["changes"]] == ["cold", "up"] and r["minutes"] > 200


def test_doors_and_set_points_after_the_pull_are_not_the_roast_moving(kitchen):
    """The oven of this log is raised at 95 min and its door opened at 170, whatever phase the cook is in."""
    store, _ = kitchen
    _events(store, [(1, "low_roast", 225, ""), (80, "rest", None, ""), (95, "rest", 250, "setpoint"), (170, "rest", None, "door")])
    [r] = runs_of(kitchen)
    assert [(c["how"], c["setpoint_f"], c["roast"]) for c in r["changes"]] == [("cold", 225, True), ("up", 250, False)]
    assert [d["logged"] for d in r["doors"]] == [True]
    _events(store, [(1, "low_roast", 225, ""), (80, "rest", None, ""), (95, "sear_preheat", 250, ""), (140, "sear", None, ""),
                    (170, "sear", None, "door"), (215, "done", None, "")])
    [r] = runs_of(kitchen)
    assert [(c["how"], c["setpoint_f"], c["roast"]) for c in r["changes"]] == [("cold", 225, True), ("up", 250, False)]
    assert [d["logged"] for d in r["doors"]] == [True] and r["minutes"] == 213


@pytest.mark.parametrize("probe,source,every,off", [("manual-ambient-1", "manual", 100, -25), ("oven-2", "rtl_433", 1, -20)])
def test_only_one_probe_is_measured(kitchen, probe, source, every, off):
    """Typed readings, or a second air probe, 20 F away from the first."""
    [alone] = runs_of(kitchen)

    def mix(rows):
        more = [{**r, "probe_id": probe, "source": source, "temp_f": r["temp_f"] + off} for r in rows[5::every]]
        return [x for pair in zip(rows, [*more, *[None] * len(rows)]) for x in pair if x]

    edit(kitchen[0], "readings.jsonl", mix)
    assert runs_of(kitchen) == [alone]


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
    saved += [{**r, "id": f"test-{i}", "date": "2026-10-02"} for i in (2, 3)]
    score = {"run": CID, "start_min": 1, "end_min": 200, "with_f": 9.0, "without_f": 20.0, "points": [POINT]}

    def catalog(forecast):
        (cookers.root / OVEN / "profile.json").write_text(json.dumps({"runs": saved, "forecast": forecast}), encoding="utf-8")
        return CookerRuns(*kitchen).catalog()["cookers"][0]

    got = catalog([score, {**score, "run": "gone"}])
    assert [x["id"] for x in got["runs"]] == ["test-1", "test-2", "test-3", CID]           # oldest first, the cook once
    assert got["runs"][-1]["name"] == "Corrected"
    assert [t["run"] for t in got["forecast"]] == [CID]                                    # a score needs its run
    assert got["status"] == {"ready": False, "runs": 4, "with_roast": 3}                   # one score is not enough
    three = [{**score, "run": k} for k in (CID, "test-1", "test-2")]
    assert catalog(three)["status"]["ready"] is True
    assert catalog([{**t, "with_f": 21.0} for t in three])["status"]["ready"] is False     # no better than the app's own
    assert catalog([score] * 3)["forecast"] == []                                          # one run three times is not three


def _broken(change):
    """The kitchen oven of the fixture as a profile.json, with one thing wrong."""
    c = next(c for c in json.loads((FIXTURES / "cookers.json").read_text(encoding="utf-8"))["cookers"] if c["id"] == OVEN)
    d = {"runs": c["runs"], "forecast": c["forecast"]}
    change(d)
    return json.dumps(d)


@pytest.mark.parametrize("change", [
    lambda d: d["runs"][0].update(id=["x"]), lambda d: d["forecast"][0].update(run=[]), lambda d: d["runs"][0].update(date=5),
    lambda d: d["runs"][0].update(changes=[{}]), lambda d: d["runs"][0]["holds"][0].update(offset_f=float("nan")),
    lambda d: d["runs"][0].update(air=[]), lambda d: d["runs"].append(d["runs"][0]),
    lambda d: d["forecast"][0]["points"][0].pop("t_min"), lambda d: d["forecast"][0]["points"][0]["with_f"].pop(),
    lambda d: d["forecast"][0].update(points=[])])
def test_one_wrong_field_drops_the_file_and_not_the_page(kitchen, change):
    path = kitchen[1].root / OVEN / "profile.json"
    path.write_text(_broken(lambda d: None), encoding="utf-8")
    assert len(runs_of(kitchen)) == 4                                                      # as it is, the file is fine
    path.write_text(_broken(change), encoding="utf-8")
    assert [r["id"] for r in runs_of(kitchen)] == [CID]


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
    assert CookerRuns(*kitchen).catalog() == {"cookers": [], "orphans": []}


def test_moved_runs_join_the_other_cookers_own(kitchen):
    """Two profiles can use one id for different runs; the same run in both is counted once."""
    store, cookers = kitchen
    fixture = json.loads((Path(__file__).resolve().parents[1] / "web" / "fixtures" / "cookers.json").read_text(encoding="utf-8"))
    a, b, c = [r for x in fixture["cookers"] for r in x["runs"]][:3]
    score = next(x["forecast"][0] for x in fixture["cookers"] if x["forecast"])
    other = cookers.add("Other").id
    for cid, runs in ((OVEN, [{**a, "id": "r1"}, {**c, "id": "r2"}]), (other, [{**b, "id": "r1"}, {**c, "id": "r2"}])):
        (cookers.root / cid / "profile.json").write_text(json.dumps({"runs": runs, "forecast": [{**score, "run": "r1"}]}), encoding="utf-8")
    cookers.remove(other, False)
    got = CookerRuns(store, cookers).catalog()
    assert [(o["id"], o["runs"], o["cooks"]) for o in got["orphans"]] == [(other, 2, 0)] and len(got["cookers"][0]["runs"]) == 3   # with the kitchen's own cook
    cookers.move(other, OVEN)
    got = CookerRuns(store, cookers).catalog()
    [one] = got["cookers"]
    assert got["orphans"] == [] and one["moved_in"] == [{"id": other, "name": "Other"}]
    assert {r["id"]: r["name"] for r in one["runs"] if r["id"] not in store.list_cooks()} == {"r1": a["name"], "r2": c["name"], f"{other}-r1": b["name"]}
    assert {t["run"] for t in one["forecast"]} == {"r1", f"{other}-r1"}
