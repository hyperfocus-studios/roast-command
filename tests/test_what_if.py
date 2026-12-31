"""The forecast of a running cook with a changed plan (#378): roastcmd/what_if.py and its route."""
import copy
import threading
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from roastcmd import sim, what_if
from roastcmd.engine import CookEngine
from roastcmd.models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.server import app as server
from roastcmd.store import CookStore
from roastcmd.what_if import Changes, compare, copy_engine

COOK = sim.make_cook(3)
T0 = COOK.t_in


def at(minutes=120, plan=None, **changes):
    """The synthetic cook as it stands `minutes` after it went in."""
    now = T0 + timedelta(minutes=minutes)
    e = CookEngine(copy.deepcopy(COOK.roast), plan or replace(COOK.plan, **changes))
    for ev in COOK.events:
        if ev.t <= now and ev.phase == Phase.LOW_ROAST:
            e.add_event(ev)
    for r in COOK.readings:
        if r.t <= now:
            e.add_reading(r)
    return e, now


def pork(pull_f=140.0, last=100.0, minutes=60, silent=0, **plan):
    """A pork loin with a steady climb to `last`, heard until `silent` minutes ago."""
    e = CookEngine(Roast(weight_lb=4.2, length_in=10, girth_in=12.5, bone_in=False, cut="pork_loin", start_temp_f=40),
                   CookPlan(pull_temp_f=pull_f, low_oven_f=250, oven_max_f=300, dinner_time=T0 + timedelta(hours=4), **plan))
    e.add_event(PhaseEvent(T0, Phase.LOW_ROAST, 250.0))
    for m in range(minutes - silent + 1):
        e.add_reading(Reading(T0 + timedelta(minutes=m), "p1", ProbeRole.MEAT, 40 + (last - 40) * m / minutes, "manual"))
    return e, T0 + timedelta(minutes=minutes)


def everything_in(e):
    return copy.deepcopy({k: v for k, v in vars(e).items() if k not in ("base", "geom", "fitter", "_warm", "_peak_cache", "probe_name")}), \
        id(e._warm), id(e.plan), id(e.readings)


ALL = Changes(oven_f=230, dinner_time=T0 + timedelta(hours=7), serve_temp_f=130, rest_min=40, rest_uncovered=True)


def test_the_engine_is_left_as_it_was():
    e, now = at(serve_temp_f=128.0)
    e.predict(now)
    before = everything_in(e)
    compare(copy_engine(e), now, ALL)
    compare(copy_engine(e), now, Changes(pull_temp_f=112))
    compare(e, now, ALL)          # nor the copy it is given
    assert everything_in(e) == before


def test_no_real_change_is_the_engines_own_forecast():
    e, now = at()
    own = copy_engine(e).predict(now)
    out = compare(e, now, Changes(rest_min=e.plan.rest_min))
    assert out["current"] == out["changed"]
    p = out["changed"]["prediction"]
    for k in ("pull_time", "pull_time_lo", "pull_time_hi", "dinner_ready_time", "minutes_vs_target", "status", "notes"):
        assert p[k] == getattr(own, k), k


def test_each_change_moves_the_forecast_the_right_way():
    e, now = at()

    def pull(**ch):
        out = compare(e, now, Changes(**ch))
        return out["changed"]["prediction"]["pull_time"], out["current"]["prediction"]["pull_time"], out
    times = [pull(oven_f=f)[0] for f in (180, 200, 220, 250)]
    assert times == sorted(times, reverse=True) and len(set(times)) == 4
    hot, was, out = pull(oven_f=250)
    assert hot < was and out["changed"]["gray_band_in"] > out["current"]["gray_band_in"] > 0
    assert out["changed"]["end_of_rest"]["temp_f"] > out["current"]["end_of_rest"]["temp_f"]
    assert pull(pull_temp_f=112)[0] < was < pull(pull_temp_f=124)[0]
    same, was, out = pull(rest_min=60, rest_uncovered=True)
    assert same == was and out["changed"]["prediction"]["dinner_ready_time"] - out["current"]["prediction"]["dinner_ready_time"] == timedelta(minutes=30)
    out = compare(e, now, Changes(dinner_time=e.plan.dinner_time + timedelta(minutes=30)))
    a, b = (out[k]["prediction"]["minutes_vs_target"] for k in ("current", "changed"))
    assert b - a == pytest.approx(30, abs=0.2)


def test_pull_and_serving_temperature_replace_each_other():
    e, now = at(serve_temp_f=128.0)
    out = compare(e, now, Changes(pull_temp_f=115))
    assert out["changed"]["plan"]["serve_temp_f"] is None and out["changed"]["plan"]["pull_temp_f"] == 115
    assert out["current"]["plan"]["serve_temp_f"] == 128 and out["current"]["end_of_rest"]["kind"] == "counted"
    assert out["changed"]["end_of_rest"]["kind"] == "modeled"
    with pytest.raises(ValueError, match="not both"):
        compare(e, now, Changes(pull_temp_f=115, serve_temp_f=128))


def test_unsafe_and_due_notes_stay_on_the_changed_side():
    e, now = pork()
    out = compare(e, now, Changes(pull_temp_f=120))
    assert any(n.startswith("NOT SAFE: pulling at 120 F") for n in out["changed"]["prediction"]["notes"])
    assert not any(n.startswith("NOT SAFE") for n in out["current"]["prediction"]["notes"])
    e, now = pork(last=130)
    out = compare(e, now, Changes(pull_temp_f=125))
    p = out["changed"]["prediction"]
    assert any(n.startswith("PULL NOW") for n in p["notes"]) and p["fitted_params"]["pull_due"]["reading"]
    assert not any(n.startswith("PULL NOW") for n in out["current"]["prediction"]["notes"])


def test_the_rise_starts_from_the_meat_when_it_is_past_the_pull():
    e, now = at(170)
    e.add_reading(Reading(now, "sim-meat-1", ProbeRole.MEAT, 91.0, "sim"))
    coolest = compare(e, now, Changes(rest_min=20))["current"]["prediction"]["fitted_params"]["coolest_f"]
    end = compare(e, now, Changes(pull_temp_f=max(90, coolest - 1)))["changed"]["end_of_rest"]
    assert end["temp_f"] == pytest.approx(coolest + end["rise_f"], abs=0.2)


def test_a_rule_of_thumb_is_not_a_center_temperature():
    e, now = pork()
    assert compare(e, now, Changes(rest_min=20))["current"]["end_of_rest"]["why_not"] == "rule_of_thumb"


def test_a_forecast_that_never_gets_there_has_no_time():
    """Pins the engine's words: `what_if.NEVER` goes by them."""
    e, now = at()
    side = compare(e, now, Changes(oven_f=100))["changed"]
    p = side["prediction"]
    assert any(what_if.NEVER in n for n in p["notes"]) and side["end_of_rest"] == {"why_not": "never_reaches_pull"}
    assert p["pull_time"] is p["pull_time_hi"] is p["dinner_ready_time"] is p["minutes_vs_target"] is side["gray_band_in"] is None


def test_a_silent_probe_and_no_readings_give_a_shorter_answer():
    e, now = at()
    now += timedelta(minutes=60)         # last heard an hour ago at 70 F
    due = compare(e, now, Changes(pull_temp_f=90))["changed"]
    assert due["prediction"]["fitted_params"]["pull_due"]["reading"] is False
    assert due["end_of_rest"] == {"why_not": "no_recent_reading"} and any(n.startswith("CHECK NOW") for n in due["prediction"]["notes"])
    e.readings, e.plan.dinner_time = [], None
    out = compare(e, now, Changes(oven_f=220))["changed"]
    assert out["prediction"]["status"].value == "insufficient_data" and out["prediction"]["minutes_vs_target"] is None
    assert out["end_of_rest"] == {"why_not": "no_recent_reading"}


def test_no_center_from_a_silent_or_moved_probe_before_the_pull_is_due():
    e, now = at()
    assert "temp_f" in compare(e, now, Changes(rest_min=40))["changed"]["end_of_rest"]
    late = now + timedelta(minutes=5)
    side = compare(e, late, Changes(rest_min=40))["changed"]
    assert side["prediction"]["fitted_params"]["pull_due"] is None and side["end_of_rest"] == {"why_not": "no_recent_reading"}
    e.readings = [replace(r, source="manual") for r in e.readings]      # hand checks are minutes apart
    assert "temp_f" in compare(e, late, Changes(rest_min=40))["changed"]["end_of_rest"]
    e, now = at()
    for m in (1, 2):
        e.add_reading(Reading(now + timedelta(minutes=m), "sim-meat-1", ProbeRole.MEAT, 95.0 + m / 4, "rtl_433"))
    now += timedelta(minutes=2)
    assert e.probe_moves(now)[1]
    side = compare(e, now, Changes(rest_min=40))["changed"]
    assert side["prediction"]["fitted_params"]["pull_due"] is None and side["end_of_rest"] == {"why_not": "probe_in_doubt"}


def test_what_can_change_in_each_phase():
    e, now = at()
    before = CookEngine(e.roast, replace(e.plan))
    out = compare(before, T0, Changes(oven_f=250))
    assert out["phase"] == "setup" and out["changed"]["plan"]["oven_f"] == 250
    assert out["changed"]["prediction"]["pull_time"] < out["current"]["prediction"]["pull_time"]
    raw, t = pork()
    raw.events, raw.readings = [], []
    assert compare(raw, t, Changes(pull_temp_f=120))["changed"]["prediction"]["notes"][0].startswith("NOT SAFE")

    later = now + timedelta(minutes=10)
    for phase in (Phase.REST, Phase.SEAR_PREHEAT):
        e.add_event(PhaseEvent(now, phase, None))
        out = compare(e, later, Changes(rest_min=100, dinner_time=e.plan.dinner_time + timedelta(hours=1)))
        assert out["changed"]["prediction"]["dinner_ready_time"] > out["current"]["prediction"]["dinner_ready_time"]
        assert out["changed"]["end_of_rest"] == {"why_not": "after_pull"}
        for late in (Changes(oven_f=250), Changes(pull_temp_f=120), Changes(serve_temp_f=130, rest_min=10)):
            with pytest.raises(ValueError, match="already out of the low oven"):
                compare(e, later, late)
    for phase in (Phase.SEAR, Phase.REST):          # the rest after a sear is not the one that the plan sets
        e.add_event(PhaseEvent(later, phase, None))
        later += timedelta(minutes=e.plan.sear_min + 1)
        with pytest.raises(ValueError, match="rest before the sear is over"):
            compare(e, later, Changes(rest_uncovered=True))
        compare(e, later, Changes(dinner_time=e.plan.dinner_time + timedelta(hours=1)))
    e.add_event(PhaseEvent(later, Phase.DONE, None))
    with pytest.raises(ValueError, match="this cook is done"):
        compare(e, later, Changes(dinner_time=e.plan.dinner_time + timedelta(hours=1)))


# ------------------------------------------------------------------ the route

@pytest.fixture
def web(tmp_path):
    hub = server.Hub(CookStore(tmp_path / "cooks"), mode="live", key="k3y")
    with TestClient(server.create_app(hub), client=("192.168.1.50", 5000)) as c:       # not this computer: no key, reads only
        yield hub, c


def cook(hub, minutes=60, **plan):
    cid = hub.new_cook({"roast": {"weight_lb": 4.2, "length_in": 10, "girth_in": 12.5, "start_temp_f": 40}, "plan": {"profile": "pork-loin", **plan}})
    now = datetime.now().astimezone()
    hub.command("in", {}, now - timedelta(minutes=minutes), cid)
    for m in range(minutes, 0, -1):
        hub.find(cid).ingest_reading(Reading(now - timedelta(minutes=m), "p-1", ProbeRole.MEAT, 100 - m, "rtl_433"))
    return cid


def test_the_route_needs_no_key_and_names_the_cook(web):
    hub, c = web
    a, b = cook(hub), cook(hub, minutes=30)
    before = [everything_in(hub.find(x).eng) for x in (a, b)]
    for cid in (a, b):
        r = c.get(f"/api/cooks/{cid}/what_if", params={"oven_f": 275, "rest_uncovered": "true"})
        out = r.json()
        assert r.status_code == 200 and out["cook_id"] == cid and out["changes"] == {"oven_f": 275, "rest_uncovered": True}
        assert out["changed"]["prediction"]["pull_time"] < out["current"]["prediction"]["pull_time"]
    after = [everything_in(hub.find(x).eng) for x in (a, b)]
    for was, now in zip(before, after):       # the server's own forecast may run in between; the cook itself may not change
        assert [was[0][k] for k in ("roast", "plan", "events", "readings")] == [now[0][k] for k in ("roast", "plan", "events", "readings")]
    r = c.get("/api/cooks/nope/what_if", params={"oven_f": 275})
    assert r.status_code == 404 and "no active cook" in r.json()["message"]


@pytest.mark.parametrize("query, says", [
    ({}, "at least one change"), ({"oven_f": "hot"}, "oven_f must be a number"), ({"oven_f": 2000}, "oven_f 2000 looks wrong"),
    ({"pull_temp_f": "nan"}, "finite"), ({"pull_temp_f": 20}, "pull_temp_f 20 looks wrong"), ({"rest_min": -5}, "rest_min -5"),
    ({"serve_temp_f": 20}, "20"), ({"rest_uncovered": "maybe"}, "true or false"), ({"dinner_time": "soon"}, ""),
    ({"dinner_time": "2020-01-01T18:00:00+00:00"}, "already passed"), ({"dinner_time": "2999-01-01T18:00:00+00:00"}, "a week away"),
    ({"oven": 250}, "no change 'oven'"), ({"pull_temp_f": 140, "serve_temp_f": 150}, "not both")])
def test_a_bad_value_is_a_400_with_words(web, query, says):
    hub, c = web
    r = c.get(f"/api/cooks/{cook(hub, minutes=10)}/what_if", params=query)
    assert r.status_code == 400 and r.json()["message"] and says in r.json()["message"]


def test_one_runs_at_a_time_and_a_crowd_is_sent_away(web, monkeypatch):
    hub, c = web
    cid, go, real = cook(hub, minutes=10), threading.Event(), what_if.compare
    running, most, got = [], [], []

    def slow(*a):
        running.append(1)
        most.append(len(running))
        assert hub.find(cid).lock.acquire(timeout=5)        # an alarm never waits for a what-if
        hub.find(cid).lock.release()
        go.wait(20)
        running.pop()
        return real(*a)
    monkeypatch.setattr(what_if, "compare", slow)

    def ask():
        got.append(c.get(f"/api/cooks/{cid}/what_if", params={"rest_min": 20}).status_code)
    crowd = [threading.Thread(target=ask) for _ in range(server.MAX_WHAT_IFS_WAITING + 3)]
    for t in crowd:
        t.start()
    for _ in range(200):
        if len(got) == 3:
            break
        threading.Event().wait(0.05)
    assert got == [503] * 3
    go.set()
    for t in crowd:
        t.join(60)
    assert sorted(got) == [200] * server.MAX_WHAT_IFS_WAITING + [503] * 3 and max(most) == 1
    assert c.get(f"/api/cooks/{cid}/what_if", params={"rest_min": 20}).status_code == 200
