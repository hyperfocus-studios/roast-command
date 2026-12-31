"""The guided empty-oven test (#432): steps, readings, restarts, and what is saved to profile.json. All readings are simulated."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from roastcmd.cooker_profile import load_run
from roastcmd.cooker_runs import read_profile, run_data
from roastcmd.cooker_test import COLD_F, CookerTests, TestBusy
from roastcmd.cookers import CookerStore
from roastcmd.models import ProbeRole, Reading
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_cookers", ROOT / "web" / "fixtures" / "make_cookers.py")
fx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fx)

T0 = datetime(2026, 11, 2, 9, 0, tzinfo=timezone(timedelta(hours=-8)))
KEY = {"X-Roast-Key": "k"}
# minutes from the start of the test
WHOLE = [("on", 1), ("preheated", 16), ("door", 70), ("door_closed", 71), ("off", 90)]
MINUTES, AIR = fx.air(fx.OVENS["kitchen-oven"], [(1, "setpoint", 350), (70, "door", 350), (90, "off", None)], 125, 1)


def at(minute):
    return T0 + timedelta(minutes=minute)


def reading(minute, temp, probe="oven-air", role=ProbeRole.AMBIENT):
    return Reading(at(minute), probe, role, round(float(temp), 1), "rtl_433")


def air_until(tests, begin, end, but=()):
    for m, f in zip(MINUTES, AIR):
        if begin <= m < end and not any(a <= m < b for a, b in but):
            tests.feed(reading(m, f))


@pytest.fixture
def oven(tmp_path):
    cookers = CookerStore(tmp_path / "cookers")
    cookers.add("Top")
    return cookers


def begin(cookers, setpoint=350):
    tests = CookerTests(cookers)
    tests.start("top-oven", reading(0, 70), setpoint, at(0))
    return tests, tests._test.id


def run_through(tests, tid, steps=WHOLE, end=125, but=()):
    last = 0
    for step, m in steps:
        air_until(tests, last, m, but)
        tests.mark("top-oven", tid, step, at(m))
        last = m
    air_until(tests, last, end, but)


def profile(cookers):
    return cookers.root / "top-oven" / "profile.json"


def test_a_whole_test_is_saved_as_a_run_like_the_others(oven):
    tests, tid = begin(oven)
    run_through(tests, tid)
    assert tests.save("top-oven", tid) == "Run saved: Empty oven, Nov 2"
    (run,), forecast = read_profile(profile(oven))
    assert forecast == [] and run["empty"] and run["date"] == "2026-11-02" and run["id"] == tid
    assert [(c["kind"], c["setpoint_f"]) for c in run["commands"]] == [("setpoint", 350), ("door", 350), ("off", None)]
    assert run["changes"][0]["how"] == "cold" and 30 < run["changes"][0]["overshoot_f"] < 90
    assert run["holds"] and run["doors"][0]["logged"] and 30 < run["cooldowns"][0]["tau_min"] < 55
    assert tests.running() is None
    # the raw log measures to the same run again
    folder = oven.root / "top-oven" / "tests" / tid
    assert run_data(load_run(folder / "measured.jsonl"), tid, run["name"]) == run
    assert len((folder / "readings.jsonl").read_text().splitlines()) == run["readings"]


def test_a_restart_in_every_step_loses_nothing(oven):
    whole, tid = begin(oven)
    run_through(whole, tid)
    want = whole.measure(whole._test)
    whole.cancel("top-oven", tid)

    tests, tid = begin(oven)
    last = 0
    for step, m in WHOLE:
        air_until(tests, last, m)
        tests = CookerTests(oven)
        tests.mark("top-oven", tid, step, at(m))
        last = m
    air_until(tests, last, 125)
    got = CookerTests(oven)
    assert {**got.measure(got._test), "id": 0} == {**want, "id": 0}


def test_a_line_cut_short_by_a_power_outage_costs_one_reading(oven):
    tests, tid = begin(oven)
    air_until(tests, 0, 3)
    log = oven.root / "top-oven" / "tests" / tid / "readings.jsonl"
    n = len(tests._test.readings)
    log.write_bytes(log.read_bytes()[:-20])
    tests = CookerTests(oven)
    assert len(tests._test.readings) == n - 1
    tests.feed(reading(3, 80))
    assert len(CookerTests(oven)._test.readings) == n


def test_saving_keeps_everything_in_the_profile(oven):
    old = fx.empty_run(oven.root.parent, "upper-oven", "2026-10-24", "By hand", [(0.5, "setpoint", 350), (60, "off", None)], 90, 3)
    score = fx.forecast(old, 9, 24, 1)
    profile(oven).write_text(json.dumps({"note": "mine", "runs": [{**old, "why": "é"}], "forecast": [score]}), encoding="utf-8")
    tests, tid = begin(oven)
    run_through(tests, tid)
    tests.save("top-oven", tid)
    d = json.loads(profile(oven).read_text(encoding="utf-8"))
    assert d["note"] == "mine" and d["forecast"] == [score] and d["runs"][0] == {**old, "why": "é"}
    assert [r["id"] for r in d["runs"]] == [old["id"], tid]


@pytest.mark.parametrize("text", ["{", "[]", '{"runs": [{"id": "x"}]}', '{"runs": 3}', ""])
def test_a_damaged_profile_is_not_written_over_and_the_test_can_be_saved_later(oven, text):
    profile(oven).write_text(text, encoding="utf-8")
    tests, tid = begin(oven)
    run_through(tests, tid)
    with pytest.raises(ValueError, match="damaged"):
        tests.save("top-oven", tid)
    assert profile(oven).read_text(encoding="utf-8") == text and tests.running() == "top-oven"
    profile(oven).unlink()
    tests.save("top-oven", tid)
    assert len(read_profile(profile(oven))[0]) == 1


def test_a_crash_between_the_profile_and_the_test_does_not_add_the_run_twice(oven, monkeypatch):
    tests, tid = begin(oven)
    run_through(tests, tid)
    monkeypatch.setattr(tests, "_keep", lambda t: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        tests.save("top-oven", tid)
    tests = CookerTests(oven)
    tests.save("top-oven", tid)
    assert len(read_profile(profile(oven))[0]) == 1 and CookerTests(oven).running() is None


def test_a_canceled_test_saves_no_run_and_keeps_its_log(oven):
    tests, tid = begin(oven)
    run_through(tests, tid)
    tests.cancel("top-oven", tid)
    assert not profile(oven).exists() and tests.running() is None and CookerTests(oven).running() is None
    assert (oven.root / "top-oven" / "tests" / tid / "readings.jsonl").exists()
    with pytest.raises(TestBusy):
        tests.save("top-oven", tid)


def test_late_skipped_and_undone_steps(oven):
    tests, tid = begin(oven)
    air_until(tests, 0, 5)
    tests.mark("top-oven", tid, "on", at(5), ago_min=4)
    assert tests._test.steps[0]["t"] == at(1)
    with pytest.raises(ValueError, match="before the last step"):
        tests.mark("top-oven", tid, "preheated", at(5), ago_min=5)
    with pytest.raises(TestBusy):                                 # the other screen pressed it first
        tests.mark("top-oven", tid, "on", at(6))
    with pytest.raises(ValueError, match="cannot be skipped"):
        tests.mark("top-oven", tid, "preheated", at(6), skip=True)
    with pytest.raises(TestBusy):
        tests.save("top-oven", tid)
    air_until(tests, 5, 60)
    tests.mark("top-oven", tid, "preheated", at(16))
    tests.mark("top-oven", tid, "door", at(60), skip=True)
    assert tests._test.next == "off"                              # a door that never opened is not closed
    tests.undo("top-oven", tid, "door")
    assert tests._test.next == "door"
    with pytest.raises(TestBusy):
        tests.undo("top-oven", tid, "door")
    tests.mark("top-oven", tid, "door", at(60), skip=True)
    tests.mark("top-oven", tid, "off", at(60), skip=True)
    n = len(tests._test.readings)
    air_until(tests, 60, 70)                                      # dinner may be in there now
    assert len(tests._test.readings) == n
    tests.save("top-oven", tid)
    (run,), _ = read_profile(profile(oven))
    assert [c["kind"] for c in run["commands"] if c["logged"]] == ["setpoint"] and not run["cooldowns"]


@pytest.mark.parametrize("ago", [-1, 1e9, "5", None, True, float("nan")])
def test_a_time_that_makes_no_sense_is_refused(oven, ago):
    tests, tid = begin(oven)
    with pytest.raises(ValueError):
        tests.mark("top-oven", tid, "on", at(5), ago_min=ago)


def test_the_oven_must_be_cold_and_the_probe_heard(oven):
    tests = CookerTests(oven)
    for last, sp, why in ((None, 350, "no recent reading"), (reading(-3, 70), 350, "no recent reading"), (reading(0, COLD_F + 1), 350, "cool below"),
                          (reading(0, 70), 550, "set point"), (reading(0, 70), "350", "set point")):
        with pytest.raises(ValueError, match=why):
            tests.start("top-oven", last, sp, at(0))
    assert not (oven.root / "top-oven" / "tests").exists()
    tests, tid = begin(oven)
    air_until(tests, 0, 10)                                       # turned on at 1, but marked at 10
    with pytest.raises(ValueError, match="already at"):
        tests.mark("top-oven", tid, "on", at(10))
    tests.mark("top-oven", tid, "on", at(10), ago_min=9)


def test_only_ovens_and_one_test_at_a_time(oven):
    oven.add("Weber", "grill")
    oven.add("Lower")
    tests, _ = begin(oven)
    with pytest.raises(TestBusy):
        tests.start("lower-oven", reading(0, 70), 350, at(0))
    with pytest.raises(ValueError, match="for ovens"):
        tests.start("weber-grill", reading(0, 70), 350, at(0))


def test_a_silent_stretch_and_a_bad_reading_do_not_spoil_the_run(oven):
    tests, tid = begin(oven)
    run_through(tests, tid, but=[(30, 36)])
    tests._test.readings[100] = reading((tests._test.readings[100].t - T0).total_seconds() / 60, 590)
    run = tests.measure(tests._test)
    assert run["changes"] and run["doors"] and run["cooldowns"] and max(f for _, f in run["air"]) < 450


def test_only_the_tests_own_probe_is_recorded_and_not_for_ever(oven):
    tests, tid = begin(oven)
    tests.feed(reading(1, 71, "other-air"))
    tests.feed(reading(0, 71))                                    # the reading it started with, again
    assert len(tests._test.readings) == 1
    tests.feed(reading(13 * 60, 71))
    assert len(tests._test.readings) == 1
    with pytest.raises(ValueError, match="too old"):
        tests.mark("top-oven", tid, "on", at(13 * 60))


# ---------------------------------------------------------------- over HTTP, next to a cook
class Clock:
    speed, t = 1.0, T0

    def now(self):
        return self.t


@pytest.fixture
def site(tmp_path):
    clock = Clock()
    hub = Hub(CookStore(tmp_path / "cooks"), key="k", clock=clock)
    hub.cookers.add("Top")
    hub.radio = SimpleNamespace(running=True, roles=lambda: {"oven-air": "ambient", "meat-1": "meat"}, labels=lambda: {"oven-air": "Rack"}, gain=None,
                                last_packet=None, silent_since=None, pending=lambda: [], stop=lambda: None)
    c = TestClient(create_app(hub))

    def do(what, headers=KEY, cooker="top-oven", **kw):
        test = (c.get("/api/cookers/test").json()["test"] or {}).get("id")
        return c.post(f"/api/cookers/{cooker}/test", json={"do": what, "test": test, **kw}, headers=headers)
    return SimpleNamespace(hub=hub, clock=clock, c=c, do=do)


def test_the_whole_test_over_http_leaves_no_cook_behind(site):
    hub, do = site.hub, site.do
    assert do("start", probe_id="oven-air", setpoint_f=350).status_code == 400          # nothing heard yet
    hub._on_radio_reading(reading(0, 70))
    assert do("start", headers={}, probe_id="oven-air", setpoint_f=350).status_code == 403
    assert do("start", probe_id="meat-1", setpoint_f=350).status_code == 400
    assert do("start", cooker="none", probe_id="oven-air", setpoint_f=350).status_code == 404
    r = do("start", probe_id="oven-air", setpoint_f=350)
    assert r.json()["ok"] and r.json()["test"]["next"] == "on" and r.json()["test"]["probe_label"] == "Rack"
    todo = [(m, lambda m=m, f=f: hub._on_radio_reading(reading(m, f))) for m, f in zip(MINUTES, AIR) if m > 0]
    todo += [(m - 0.01, lambda s=s: do("mark", step=s).raise_for_status()) for s, m in WHOLE]
    for m, go in sorted(todo, key=lambda x: x[0]):
        site.clock.t = at(m)
        go()
    seen = site.c.get("/api/cookers/test").json()["test"]
    assert seen["next"] == "save" and seen["radio"] and seen["cook"] is None and len(seen["air"]) > 100
    assert site.c.post("/api/cookers/top-oven/delete", json={}, headers=KEY).status_code == 409
    assert do("save").json() == {"ok": True, "message": "Run saved: Empty oven, Nov 2", "now": site.clock.t.isoformat(), "test": None}
    (cooker,) = site.c.get("/api/cookers/profiles").json()["cookers"]
    assert [r["name"] for r in cooker["runs"]] == ["Empty oven, Nov 2"] and cooker["runs"][0]["cooldowns"]
    over = site.c.get("/api/overview").json()
    assert hub.store.list_cooks() == [] and over["cooks"] == [] and over["resumable"] == []
    assert site.c.get("/api/cookers/cooks").json() == {"cooks": []}


def test_a_probe_in_a_running_cook_cannot_start_a_test_but_can_join_later(site, monkeypatch):
    hub, do = site.hub, site.do
    hub._on_radio_reading(reading(0, 70))
    got = []
    session = SimpleNamespace(cid="c1", eng=SimpleNamespace(phase_at=lambda now: "low_roast"), ingest_reading=got.append)
    slot = SimpleNamespace(name="Prime rib", session=session)
    monkeypatch.setattr(hub.assignments, "holders", lambda pid: ["c1"])
    hub.slots["c1"] = slot
    r = do("start", probe_id="oven-air", setpoint_f=350)
    assert r.status_code == 409 and "in use by Prime rib" in r.json()["message"]
    del hub.slots["c1"]
    assert do("start", probe_id="oven-air", setpoint_f=350).json()["ok"]
    hub.slots["c1"] = slot
    monkeypatch.setattr(hub.cooker_tests, "_append", lambda t, r: 1 / 0)                 # a broken test costs the cook nothing
    hub._on_radio_reading(reading(1, 71))
    assert len(got) == 1 and site.c.get("/api/cookers/test").json()["test"]["cook"] == "Prime rib"
    hub.slots.clear()


def test_no_radio_and_unknown_requests(site):
    assert site.do("dance").status_code == 400
    assert site.do("mark", step="on").status_code == 409
    site.hub.radio = None
    r = site.do("start", probe_id="oven-air", setpoint_f=350)
    assert r.status_code == 400 and r.json()["message"] == "the radio is off"


def test_the_chart_ends_at_the_newest_reading(oven):
    tests, tid = begin(oven)
    tests.mark("top-oven", tid, "on", at(1))
    for i in range(1, 631):
        tests.feed(reading(i / 5, 70 + i / 5))
    air = tests.view(at(126), lambda _: {})["test"]["air"]
    assert air[0][0] == 0 and air[-1] == [126, 196] and len(air) < 300
