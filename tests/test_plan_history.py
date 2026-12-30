"""plans.jsonl: what changed in a cook's plan, and when (#132)."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd.models import Phase, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.session import PULL_LOG_F, CookSession
from roastcmd.store import PLANS_FILE, CookStore

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone(timedelta(hours=-8)))
ROAST = Roast(9.6, 9.5, 23, ribs=4, start_temp_f=38)


class Clock:
    speed = 1.0
    t = T0

    def now(self):
        return self.t


@pytest.fixture
def s(tmp_path):
    return start(tmp_path)


def start(tmp_path, **kw):
    store = CookStore(tmp_path / "cooks")
    cid = store.create(ROAST, plan_for("prime-rib-preheated", **kw), T0)
    return CookSession(store, cid, store.load_engine(cid), clock=Clock())


def resume(s):
    return CookSession(s.store, s.cid, s.store.load_engine(s.cid), clock=s.clock)


def path(s):
    return s.store.path(s.cid) / PLANS_FILE


def lines(s):
    return [json.loads(x) for x in path(s).read_text(encoding="utf-8").splitlines()] if path(s).exists() else []


def changes(s):
    return [(x["field"], x["old"], x["new"], x["by"]) for x in lines(s)]


def test_each_change_is_kept_with_its_time_and_both_values(s):
    was = s.eng.plan.pull_temp_f, s.eng.plan.low_oven_f, s.eng.plan.rest_min
    first, second = T0 + timedelta(hours=7), T0 + timedelta(hours=5, minutes=30)
    assert not path(s).exists()
    s.set_dinner(first)
    s.clock.t = T0 + timedelta(minutes=12)
    s.set_dinner(second)
    s.set_pull_temp(121)
    s.set_setpoint(240, s.now())
    s.set_rest_min(41)
    assert changes(s) == [("dinner_time", None, first.isoformat(), "cook"),
                          ("dinner_time", first.isoformat(), second.isoformat(), "cook"),
                          ("pull_temp_f", was[0], 121.0, "cook"), ("low_oven_f", was[1], 240, "cook"),
                          ("rest_min", was[2], 41.0, "cook")]
    assert [x["t"] for x in lines(s)] == [T0.isoformat()] + [s.clock.t.isoformat()] * 4
    assert s.store.load(s.cid)[1] == s.eng.plan          # plan.json is still the current plan


def test_the_same_value_again_is_not_a_change(s):
    s.set_dinner(T0 + timedelta(hours=7))
    s.set_dinner((T0 + timedelta(hours=7)).astimezone(timezone.utc))    # the same moment
    s.set_pull_temp(s.eng.plan.pull_temp_f)
    s.set_rest_min(s.eng.plan.rest_min)
    s.set_setpoint(s.eng.plan.low_oven_f, s.now())
    assert [x[0] for x in changes(s)] == ["dinner_time"]


def test_a_set_point_once_the_roast_is_in_is_an_event_not_a_plan_change(s):
    s.phase_change(Phase.LOW_ROAST, s.now())
    s.set_setpoint(240, s.now())
    assert lines(s) == [] and s.eng.events[-1].oven_setpoint_f == 240


def test_a_worked_out_pull_is_the_apps_and_its_small_moves_are_left_out(s, monkeypatch):
    s.set_pull_temp(120)
    s.set_serve_temp(130)
    saves = []
    monkeypatch.setattr(s.store, "save_plan", lambda cid, plan, typed=None: saves.append(plan.pull_temp_f))
    for f in (120.6, 120.0, 120.6, 121.2, 121.8, 122.3):
        s.eng.plan.pull_temp_f = f
        s._save_derived_pull(s.now())
    s.set_rest_min(41)                                     # saves the pull too: still no line for it
    assert len(saves) == 7
    assert changes(s)[1:] == [("serve_temp_f", None, 130.0, "cook"), ("pull_temp_f", 120.0, 121.2, "app"),
                              ("pull_temp_f", 121.2, 122.3, "app"), ("rest_min", 30.0, 41.0, "cook")]
    s.set_pull_temp(119)
    assert changes(s)[-2:] == [("pull_temp_f", 122.3, 119.0, "cook"), ("serve_temp_f", 130.0, None, "cook")]


def test_forecasts_of_a_cook_planned_from_a_serving_temperature(tmp_path):
    s = start(tmp_path, serve_temp_f=130.0, low_oven_f=225.0)
    s.predict()
    s.phase_change(Phase.LOW_ROAST, s.now())
    for m in range(0, 200, 5):
        s.clock.t = T0 + timedelta(minutes=m)
        s.ingest_reading(Reading(s.clock.t, "p1", ProbeRole.MEAT, 38 + max(0, m - 30) * 0.4, "sim"))
        s.predict()
    got = lines(s)
    assert got and {(x["field"], x["by"]) for x in got} == {("pull_temp_f", "app")}
    assert all(abs(x["new"] - x["old"]) >= PULL_LOG_F for x in got)
    assert [a["new"] for a in got[:-1]] == [b["old"] for b in got[1:]]
    assert abs(got[-1]["new"] - s.eng.plan.pull_temp_f) < PULL_LOG_F


def test_a_resumed_cook_goes_on_with_the_history(s):
    s.set_rest_min(41)
    s = resume(s)
    s.set_rest_min(41)
    s.set_rest_min(42)
    assert changes(s) == [("rest_min", 30.0, 41.0, "cook"), ("rest_min", 41.0, 42.0, "cook")]


@pytest.mark.parametrize("logged", [True, False], ids=["a line before", "no line yet"])
def test_small_moves_of_a_worked_out_pull_add_up_across_resumes(s, logged):
    if logged:
        s.set_pull_temp(121)
    first = s.eng.plan.pull_temp_f
    s.set_serve_temp(130)
    with open(path(s), "ab") as f:                         # damaged lines after the last good one are skipped
        f.write(b'\xff\n[1]\n{"field": "pull_temp_f", "new": NaN}\n{"field": "pull_temp_f", "new": "9"}\n{"fie')
    for n in range(1, 4):
        s = resume(s)
        s.eng.plan.pull_temp_f = first + 0.6 * n
        s._saved_pull_f = first + 0.6 * (n - 1)
        s._save_derived_pull(s.now())
    good = [json.loads(x) for x in path(s).read_bytes().split(b"\n") if x.startswith(b'{"t"')]
    assert [(x["old"], x["new"]) for x in good if x["by"] == "app"] == (
        [(first, first + 1.2)] if logged else [(first, first + 0.6), (first + 0.6, first + 1.8)])


def test_a_history_that_cannot_be_written_does_not_stop_anything(s):
    path(s).mkdir()                                        # open() fails on every platform
    heard = []
    s.add_listener(heard.append)
    s.set_rest_min(41)
    s.set_pull_temp(121)
    assert s.predict() is not None
    assert [e["reason"] for e in heard if e["type"] == "state"][:2] == ["plan", "plan"]
    again = resume(s)
    assert (again.eng.plan.rest_min, again.eng.plan.pull_temp_f) == (41, 121)
    path(s).rmdir()
    again.set_rest_min(42)
    assert changes(again) == [("rest_min", 41.0, 42.0, "cook")]


def test_a_damaged_history_does_not_stop_a_resume_or_swallow_the_next_line(s):
    path(s).write_bytes(b'\xff\n{"t": "2026-12-0')
    s = resume(s)
    s.set_rest_min(41)
    s.set_rest_min(42)
    raw = path(s).read_bytes().split(b"\n")
    assert raw[:2] == [b"\xff", b'{"t": "2026-12-0'] and [json.loads(x)["new"] for x in raw[2:-1]] == [41.0, 42.0]


def test_a_change_whose_save_failed_is_in_the_history_once_it_is_saved(s, monkeypatch):
    def full(*_):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(s.store, "save_plan", full)
        with pytest.raises(OSError):
            s.set_rest_min(41)
    assert lines(s) == []
    s.set_dinner(T0 + timedelta(hours=7))
    assert {x[0] for x in changes(s)} == {"rest_min", "dinner_time"}


def test_undo_leaves_the_plan_and_its_history_alone(s):
    s.phase_change(Phase.LOW_ROAST, s.now())
    s.set_rest_min(41)
    before = path(s).read_bytes()
    assert s.undo().startswith("removed event: low roast")
    assert path(s).read_bytes() == before and s.eng.plan.rest_min == 41 and s.eng.events == []
