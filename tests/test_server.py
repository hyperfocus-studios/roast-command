"""Web server: State shape per docs/VIEW_STATE.md, control key, pushes, demo mode, plan preview."""
import json
import time
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roastcmd import planner, profiles
from roastcmd.engine import CookEngine
from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import DEFAULT_PROFILE, catalog, plan_for
from roastcmd.server.app import Hub, create_app, schedule_for
from roastcmd.archive import export_cook, import_cook
from roastcmd.server.demo import demo_driver
from roastcmd.store import CookStore

KEY = "k3y"
TOP = {"now": str, "speed": (int, float), "mode": str, "can_control": bool, "cook_id": (str, type(None)),
       "cook_name": (str, type(None)),
       "phase": str, "oven_setpoint_f": (int, float, type(None)), "roast": (dict, type(None)),
       "plan": (dict, type(None)), "profile": (dict, type(None)), "events": list, "readings": list, "prediction": (dict, type(None)),
       "prediction_history": list, "probes": list, "schedule": list, "radio": dict,
       "peak_temp_f": (int, float, type(None)), "pull_alarm": (str, type(None)), "step_alerts": list, "moved_probes": list, "rest_oven": (dict, type(None)), "cookers": dict}
PHASES = {"setup", "low_roast", "rest", "sear_preheat", "sear", "done"}


def check_state(st, readings=True):
    keys = set(TOP) if readings else set(TOP) - {"readings"}
    assert set(st) == keys
    for k in keys:
        assert isinstance(st[k], TOP[k]), (k, st[k])
    datetime.fromisoformat(st["now"])
    assert st["mode"] in ("live", "demo", "replay") and st["phase"] in PHASES
    assert set(st["radio"]) == {"enabled", "running", "gain", "last_packet", "silent_since", "relink"}
    assert isinstance(st["radio"]["relink"], list)
    for p in st["probes"]:
        assert set(p) == {"probe_id", "role", "label", "source", "last_seen", "last_temp_f", "stale", "signal"}
        assert p["role"] in ("meat", "ambient") and isinstance(p["stale"], bool)
        assert p["signal"] is None or isinstance(p["signal"].get("scale"), str)
    for s in st["schedule"]:
        assert set(s) == {"phase", "start", "estimated"} and s["phase"] in PHASES
        datetime.fromisoformat(s["start"])
    for e in st["events"]:
        assert set(e) == {"t", "phase", "oven_setpoint_f", "note"}
    for r in st.get("readings", []):
        assert set(r) == {"t", "probe_id", "role", "temp_f", "source"}
    for h in st["prediction_history"]:
        assert set(h) == {"computed_at", "pull_time", "pull_time_lo", "pull_time_hi", "dinner_ready_time"}
    p = st["prediction"]
    if p is not None:
        for k in ("computed_at", "status", "pull_time", "pull_time_lo", "pull_time_hi", "dinner_ready_time",
                  "minutes_vs_target", "recommendation", "core_forecast", "profile", "notes"):
            assert k in p
        assert p["status"] in ("insufficient_data", "ahead", "on_track", "behind")


COOK = {"roast": {"weight_lb": 9, "length_in": 9, "girth_in": 19, "ribs": 4, "start_temp_f": 38},
        "plan": {"dinner_time": "2030-01-01T18:30:00-08:00"}, "label": "t"}


def wait_for(ws, pred, n=200):
    for _ in range(n):
        m = ws.receive_json()
        if pred(m):
            return m
    raise AssertionError("message not seen")


@pytest.fixture
def live(tmp_path):
    hub = Hub(CookStore(tmp_path), mode="live", key=KEY)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        yield c, hub


def test_empty_state_and_key(live):
    c, _ = live
    st = c.get("/api/state").json()
    check_state(st)
    assert st["cook_id"] is None and st["can_control"] is False
    assert c.get("/api/state", headers={"X-Roast-Key": KEY}).json()["can_control"] is True
    r = c.post("/api/command", json={"cmd": "door", "args": {}})
    assert r.status_code == 403 and r.json()["ok"] is False
    assert c.post("/api/cook", json=COOK, headers={"X-Roast-Key": "wrong"}).status_code == 403


@pytest.mark.parametrize("bad", ["%C3%A9", "%F0%9F%94%A5", "%ED%A0%80"])
def test_a_key_with_a_non_ascii_character_is_a_wrong_key_not_a_500(live, bad):   # #260
    c, _ = live
    assert c.get(f"/api/state?key={bad}").json()["can_control"] is False
    assert c.get(f"/api/overview?key={bad}").json()["can_control"] is False
    for path in ("/api/command", "/api/radio/relink", "/api/probes/assign"):
        assert c.post(f"{path}?key={bad}", json={"cmd": "door", "args": {}}).status_code == 403, path
    with c.websocket_connect(f"/ws?key={bad}") as ws:
        assert ws.receive_json()["state"]["can_control"] is False


def test_a_non_ascii_key_set_on_the_server_still_works(tmp_path):   # #260
    hub = Hub(CookStore(tmp_path), mode="live", key="clé-é")
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        assert c.get("/api/state", params={"key": "clé-é"}).json()["can_control"] is True
        assert c.get("/api/state", params={"key": "cle-e"}).json()["can_control"] is False


def test_a_new_cook_gets_the_profiles_buffer_and_a_saved_one_keeps_its_own(live):   # #243
    c, hub = live
    h = {"X-Roast-Key": KEY}

    def start(**plan):
        hub.set_session(None)
        return c.post("/api/cook", json={**COOK, "plan": {**COOK["plan"], **plan}}, headers=h).json()["cook_id"]
    start()
    assert hub.session.eng.plan.buffer_min == 0
    start(profile="tri-tip")
    assert hub.session.eng.plan.buffer_min == 10
    start(profile="tri-tip", buffer_min=0)                      # 0 is a choice, not a missing value
    assert hub.session.eng.plan.buffer_min == 0
    for buffer in (20, 0):
        cid = start(buffer_min=buffer)
        hub.set_session(None)
        assert c.post("/api/cook/resume", json={"cook_id": cid}, headers=h).json()["ok"]
        assert hub.session.eng.plan.buffer_min == buffer
    saved = hub.store.path(cid) / "plan.json"                   # a plan from before the buffer was saved
    saved.write_text(json.dumps({k: v for k, v in json.loads(saved.read_text(encoding="utf-8")).items() if k != "buffer_min"}),
                     encoding="utf-8")
    hub.set_session(None)
    assert c.post("/api/cook/resume", json={"cook_id": cid}, headers=h).json()["ok"]
    assert hub.session.eng.plan.buffer_min == 20


def test_resume_only_loads_cooks_inside_the_store(live, tmp_path_factory):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    outside = tmp_path_factory.mktemp("outside")
    for f in ("roast.json", "plan.json"):
        (outside / f).write_text((hub.store.path(cid) / f).read_text(encoding="utf-8"), encoding="utf-8")
    hub.set_session(None)
    for bad in (str(outside), f"../{outside.name}", f"{cid}/../{cid}", 7):
        r = c.post("/api/cook/resume", json={"cook_id": bad}, headers=h)
        assert r.status_code == 404 and r.json()["ok"] is False, bad
        assert hub.session is None
    assert c.post("/api/cook/resume", json={"cook_id": cid}, headers=h).json()["cook_id"] == cid
    hub.set_session(None)
    assert c.post("/api/cook/resume", json={}, headers=h).json()["cook_id"] == cid


def test_cook_command_pushes_state(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    assert c.post("/api/cook", json=COOK, headers=h).json()["ok"]
    with c.websocket_connect(f"/ws?key={KEY}") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        check_state(snap["state"])
        assert snap["state"]["can_control"] is True and snap["state"]["cook_id"]
        r = c.post("/api/command", json={"cmd": "reading", "args": {"probe": "m", "temp_f": 39}, "t": None},
                   headers=h).json()
        assert r["ok"], r
        r = c.post("/api/command", json={"cmd": "in", "args": {}}, headers=h).json()
        assert r["ok"] and "low roast at" in r["message"]
        m = wait_for(ws, lambda m: m["type"] == "state" and m["state"]["phase"] == "low_roast"
                     and m["state"]["prediction"] is not None)
        check_state(m["state"], readings=False)
        assert m["state"]["oven_setpoint_f"] == 250
        assert any(p["probe_id"] == "manual-meat-1" for p in m["state"]["probes"])
        bad = c.post("/api/command", json={"cmd": "bogus", "args": {}}, headers=h).json()
        assert bad["ok"] is False
        wait_for(ws, lambda m: m["type"] == "notice" and m["level"] == "warn")
    assert c.post("/api/command", json={"cmd": "undo"}, headers=h).json()["ok"]
    assert c.get("/api/state").json()["phase"] == "setup"


def test_rejected_cook_leaves_nothing_behind(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    bad = {**COOK, "roast": {**COOK["roast"], "weight_lb": "abc"}}
    assert c.post("/api/cook", json=bad, headers=h).status_code == 400
    assert list(hub.store.root.iterdir()) == []
    assert c.post("/api/cook/resume", json={}, headers=h).status_code == 404


@pytest.mark.parametrize("part, field, value", [
    ("plan", "low_oven_f", "hot"), ("plan", "low_oven_f", 2500), ("plan", "pull_temp_f", 12),
    ("plan", "pull_temp_f", float("nan")), ("plan", "rest_min", -1), ("plan", "sear_oven_f", float("inf")),
    ("plan", "serve_temp_f", 1300), ("plan", "serve_temp_f", "warm"),
    ("plan", "cold_start", "false"), ("plan", "rest_uncovered", "no"), ("plan", "oven_min_f", 400), ("plan", "dinner_time", 5),
    ("roast", "weight_lb", 0), ("roast", "length_in", -5), ("roast", "girth_in", None),
    ("roast", "ribs", "four"), ("roast", "start_temp_f", 380)])
def test_new_cook_rejects_values_that_cannot_be_a_cook(live, part, field, value):
    c, hub = live
    body = {**COOK, part: {**COOK[part], field: value}}
    r = c.post("/api/cook", content=json.dumps(body), headers={"X-Roast-Key": KEY})  # json= refuses NaN
    assert r.status_code == 400 and field in r.json()["message"]
    assert hub.session is None and list(hub.store.root.iterdir()) == []


def test_cook_planned_from_a_serving_temperature(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    pork = {"roast": {"weight_lb": 5, "length_in": 8, "girth_in": 15.5, "start_temp_f": 38},
            "plan": {"profile": "pork-rib-roast", "serve_temp_f": 140}}
    r = c.post("/api/cook", json=pork, headers=h)
    assert r.status_code == 400 and "not safe" in r.json()["message"]
    q = {"profile": "pork-rib-roast", "weight_lb": 5, "length_in": 8, "girth_in": 15.5}
    assert c.get("/api/plan_preview", params={**q, "serve_temp_f": 140}).status_code == 400
    pv = c.get("/api/plan_preview", params={**q, "serve_temp_f": 150}).json()
    assert 135 <= pv["pull_temp_f"] <= 145
    low = c.get("/api/plan_preview", params={**q, "serve_temp_f": 145, "low_oven_f": 400}).json()
    assert low["pull_temp_f"] == 135 and "don't carve until" in low["notes"][0]["text"] and "never set below 135" in low["notes"][0]["text"]
    assert c.get("/api/plan_preview", params={**q, "pull_temp_f": 142}).json()["pull_temp_f"] == 142
    pork["plan"]["serve_temp_f"] = 150
    assert c.post("/api/cook", json=pork, headers=h).json()["ok"]
    hub.session.predict()
    plan = c.get("/api/state").json()["plan"]
    assert plan["serve_temp_f"] == 150 and 135 <= plan["pull_temp_f"] <= 145 and plan["pull_temp_f"] != 140
    assert c.get("/api/overview").json()["cooks"][0]["serve_temp_f"] == 150
    r = c.post("/api/command", json={"cmd": "servetemp", "args": {"temp_f": 144}}, headers=h)
    assert not r.json()["ok"] and "not safe" in r.json()["message"]
    assert c.post("/api/command", json={"cmd": "servetemp", "args": {"temp_f": 155}}, headers=h).json()["ok"]
    assert c.get("/api/state").json()["plan"]["serve_temp_f"] == 155
    assert c.post("/api/command", json={"cmd": "pulltemp", "args": {"temp_f": 141}}, headers=h).json()["ok"]
    hub.session.predict()
    plan = c.get("/api/state").json()["plan"]
    assert (plan["pull_temp_f"], plan["serve_temp_f"]) == (141, None)


@pytest.mark.parametrize("cmd, args", [
    ("pulltemp", {"temp_f": 9999}), ("pulltemp", {"temp_f": 12}), ("pulltemp", {"temp_f": float("nan")}),
    ("setpoint", {"setpoint_f": -500}), ("setpoint", {"setpoint_f": float("nan")}),
    ("in", {"setpoint_f": 2500}), ("preheat", {"setpoint_f": float("inf")})])
def test_commands_reject_implausible_temperatures(live, cmd, args):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    before = hub.store.load(cid)
    r = c.post("/api/command", content=json.dumps({"cmd": cmd, "args": args}), headers=h)
    assert r.status_code == 200 and r.json()["ok"] is False
    assert hub.store.load(cid) == before
    assert hub.session.eng.plan == before[1] and hub.session.eng.events == []


def test_commands_cannot_be_backdated_past_the_limit(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    c.post("/api/cook", json=COOK, headers=h)
    now = datetime.now().astimezone()
    for t in ("1999-01-01T00:00:00+00:00", "1900-01-01T00:00:00", (now - timedelta(hours=49)).isoformat()):
        r = c.post("/api/command", json={"cmd": "in", "t": t}, headers=h)
        assert r.status_code == 200 and r.json()["ok"] is False, t
        assert hub.session.eng.events == []
    t = (now - timedelta(hours=47)).isoformat()
    assert c.post("/api/command", json={"cmd": "in", "t": t}, headers=h).json()["ok"]


def test_saved_cook_outside_the_limits_still_resumes(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.session.eng.plan.pull_temp_f = 80.0
    hub.store.save_plan(cid, hub.session.eng.plan)
    hub.set_session(None)
    assert c.post("/api/cook/resume", json={}, headers=h).json()["ok"]


def test_resume_reports_a_cook_that_does_not_load(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    roast = hub.store.path(cid) / "roast.json"
    roast.write_text(roast.read_text(encoding="utf-8").replace("9,", '"abc",', 1), encoding="utf-8")
    r = c.post("/api/cook/resume", json={}, headers=h)
    assert r.status_code == 400 and r.json()["ok"] is False and hub.session is None


def test_resume_reports_a_cook_whose_file_is_not_json(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    (hub.store.path(cid) / "roast.json").write_text("{broken", encoding="utf-8")
    r = c.post("/api/cook/resume", json={}, headers=h)
    assert r.status_code == 400 and "could not be loaded" in r.json()["message"] and hub.session is None


def _damage(hub, cid, name, fn):
    f = hub.store.path(cid) / name
    f.write_text(fn(f.read_text(encoding="utf-8")), encoding="utf-8")


def _event_line(note):
    return json.dumps({"t": "2030-01-01T10:00:00-08:00", "phase": "low_roast", "oven_setpoint_f": 200, "note": note}) + "\n"


def _reading_line(pid):
    return json.dumps({"t": "2030-01-01T10:00:00-08:00", "probe_id": pid, "role": "meat", "temp_f": 40.0,
                       "source": "manual"}) + "\n"


def test_resume_reads_a_number_note_as_text(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    _damage(hub, cid, "events.jsonl", lambda t: t + _event_line(4))
    assert c.post("/api/cook/resume", json={}, headers=h).json()["ok"]
    assert c.get("/api/state", headers=h).status_code == 200


def test_resume_reports_a_null_cut(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    _damage(hub, cid, "roast.json", lambda t: t.replace('"prime_rib"', "null"))
    r = c.post("/api/cook/resume", json={}, headers=h)
    assert r.status_code == 400 and "could not be loaded" in r.json()["message"] and hub.session is None


def test_resume_reads_a_number_probe_id_as_text(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    _damage(hub, cid, "readings.jsonl", lambda t: t + _reading_line(5))
    assert c.post("/api/cook/resume", json={}, headers=h).json()["ok"]
    assert c.get("/api/state", headers=h).status_code == 200
    assert c.get("/api/overview", headers=h).status_code == 200


def test_resume_skips_a_damaged_reading_and_names_its_line(live, caplog):   # #448
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    _damage(hub, cid, "readings.jsonl", lambda t: _reading_line("a") + "\n" + _reading_line(None) + _reading_line("a"))
    with caplog.at_level("WARNING", logger="roastcmd.server"):
        r = c.post("/api/cook/resume", json={}, headers=h)
        assert r.status_code == 200 and r.json()["ok"] and r.json()["probe_notes"] == []
        assert c.get("/api/state", headers=h).status_code == 200
        assert c.get(f"/api/cooks/{cid}/debrief", headers=h).status_code == 200
    assert len(hub.session.eng.readings) == 2
    # The server's loop sends the notice and takes it out of hub._notices at any moment, so wait for it among the sent ones (#718)
    end = time.monotonic() + 10
    while not (sent := [n["text"] for _, n in list(hub._recent) if n["level"] == "warn"]) and time.monotonic() < end:
        time.sleep(0.02)
    assert sent == ["Skipped line 3 of readings.jsonl: damaged reading."]
    logged = [x.getMessage() for x in caplog.records if "damaged line" in x.getMessage()]   # once, not on every page load
    assert len(logged) == 1 and cid in logged[0] and "line 3: probe_id must be text, not None" in logged[0]


def test_plan_preview(live):
    c, _ = live
    q = dict(weight_lb=9, length_in=9, girth_in=19, ribs=4, start_temp_f=38, low_oven_f=250,
             cold_start="true", dinner_time="2030-01-01T18:30:00-08:00")
    out = c.get("/api/plan_preview", params=q).json()
    pm = out["prior_minutes"]
    assert 90 < pm["p10"] < pm["p50"] < pm["p90"] < 600
    put = datetime.fromisoformat(out["put_in_by"])
    assert put < datetime.fromisoformat(q["dinner_time"])
    ovens = [r["oven_f"] for r in out["table"]]
    assert ovens[0] == 200 and ovens[-1] == 300
    p50s = [r["p50"] for r in out["table"]]
    assert p50s == sorted(p50s, reverse=True)  # hotter oven, shorter cook
    assert c.get("/api/plan_preview", params={"weight_lb": 9}).status_code == 400


def _field_types(x, path=""):
    """{(field path, JSON type)}. The entries of a list share one path, and a time is not just any text."""
    if isinstance(x, dict):
        return {(path, "object")}.union(*(_field_types(v, f"{path}.{k}") for k, v in x.items()))
    if isinstance(x, list):
        return {(path, "list")}.union(*(_field_types(v, path + "[]") for v in x))
    if isinstance(x, str):
        try:
            return {(path, "time" if datetime.fromisoformat(x).tzinfo else "time without a zone")}
        except ValueError:
            return {(path, "text")}
    return {(path, "null" if x is None else "bool" if isinstance(x, bool) else "number")}


def test_plan_preview_fixture_has_the_servers_fields(live):   # #273
    """web/fixtures/plan_preview.json is the answer to the first request here. Only names and types are compared: the
    numbers can differ between machines. If this fails, save the new answer there and update docs/VIEW_STATE.md."""
    c, _ = live
    fixture = json.loads((Path(__file__).resolve().parents[1] / "web/fixtures/plan_preview.json").read_text(encoding="utf-8"))
    want = _field_types(fixture)
    roast = dict(profile="pork-rib-roast", weight_lb=5, length_in=8, girth_in=15.5)
    dinner = dict(dinner_time="2026-12-25T18:00:00-08:00")

    def got(**kw):
        r = c.get("/api/plan_preview", params={**roast, **kw})
        assert r.status_code == 200, r.text
        return _field_types(r.json())
    assert got(**dinner, serve_temp_f=145) == want
    # no field comes or goes with the request: `notes` can be empty, and without a dinner time `put_in_by` is null
    no_notes = {(p, t) for p, t in want if not p.startswith(".notes[]")}
    assert len(no_notes) < len(want)
    assert got(**dinner) == no_notes
    no_time = {(p, "null" if t == "time" else t) for p, t in want}
    assert no_time - want == {(".put_in_by", "null"), (".table[].put_in_by", "null")}
    assert got(serve_temp_f=145) == no_time
    assert got(pull_temp_f=120) == no_time   # its note is the unsafe pull warning


def test_plan_preview_range_counts_on_oven_advice_but_the_put_in_time_does_not(live):
    c, _ = live
    q = dict(weight_lb=9.6, length_in=9.5, girth_in=23, ribs=4, start_temp_f=38, profile="prime-rib-cold-start")
    dinner = datetime.fromisoformat("2030-01-01T18:30:00-08:00")
    alone = c.get("/api/plan_preview", params=q).json()
    out = c.get("/api/plan_preview", params={**q, "dinner_time": dinner.isoformat()}).json()
    a, b = alone["prior_minutes"], out["prior_minutes"]
    assert a["p50"] == b["p50"] and b["p90"] - b["p10"] < a["p90"] - a["p10"]
    plan = plan_for("prime-rib-cold-start", dinner_time=dinner)
    roast = Roast(9.6, 9.5, 23, ribs=4, start_temp_f=38)
    want = planner.put_in_time(roast, plan)
    assert abs((datetime.fromisoformat(out["put_in_by"]) - want["put_in_at"]).total_seconds()) < 1
    # the live page shows the same range before the roast is in
    now = dinner - timedelta(hours=8)
    p = CookEngine(roast, plan).predict(now)
    for k, t in (("p10", p.pull_time_lo), ("p90", p.pull_time_hi)):
        assert (t - now).total_seconds() / 60 == pytest.approx(b[k], abs=0.1)


@pytest.mark.parametrize("profile, pull_f, safe", [
    ("roast-chicken", 159, 165), ("roast-chicken", 160, None), ("pork-rib-roast", 139, 145),
    ("pork-loin", 139, 145), ("pork-loin", 140, None), ("prime-rib-cold-start", 122, None)])
def test_plan_preview_has_the_engines_unsafe_pull_note(live, profile, pull_f, safe):
    c, _ = live
    q = {"weight_lb": 4.5, "length_in": 8, "girth_in": 16, "profile": profile, "pull_temp_f": pull_f}
    notes = c.get("/api/plan_preview", params=q).json()["notes"]
    assert notes == ([] if safe is None else [{
        "code": "unsafe-plan", "level": "warn", "unsafe": True,
        "text": f"NOT SAFE: pulling at {pull_f} F may never reach {safe} F. Raise the pull temp to at least {safe - 5} F."}])


@pytest.mark.parametrize("profile, oven, warned", [
    ("tri-tip", None, False), ("tri-tip", 250, False), ("tri-tip", 230, False), ("tri-tip", 260, True), ("tri-tip", 300, True),
    ("prime-rib-preheated", 250, False), ("pork-loin", 400, False)])
@pytest.mark.parametrize("serve", [None, 145])
def test_plan_preview_warns_that_a_hot_oven_cooks_a_tapered_roast_unevenly(live, profile, oven, warned, serve):
    # #158: not at the profile's own oven, or it would be on every tri-tip
    c, _ = live
    q = {"weight_lb": 3, "length_in": 12, "girth_in": 13, "profile": profile, "low_oven_f": oven or "", "serve_temp_f": serve or ""}
    notes = [n["text"] for n in c.get("/api/plan_preview", params=q).json()["notes"] if n["code"] == "uneven-oven"]
    assert notes == (["For a more even roast, set the oven to 250 F. The hotter the oven, the more done the thin end."]
                     if warned else [])


def test_plan_preview_uses_every_choice(live):
    """The preview must be for the cook that Start cook would create."""
    c, hub = live
    roast = dict(weight_lb=9.6, length_in=9.5, girth_in=23, ribs=4, start_temp_f=38)
    dinner = "2030-01-01T18:30:00-08:00"

    def preview(**kw):
        out = c.get("/api/plan_preview", params={**roast, "dinner_time": dinner, **kw}).json()
        return out["prior_minutes"]["p50"], datetime.fromisoformat(out["put_in_by"])
    p50, put = preview()
    assert preview(pull_temp_f=130)[0] > p50 + 10
    assert preview(bone_in="false")[0] < p50 - 10
    assert preview(convection="true")[0] < p50 - 10
    assert preview(rest_min=50) == (p50, put - timedelta(minutes=20))
    assert preview(sear_min=15) == (p50, put - timedelta(minutes=5))
    assert preview(buffer_min=0) == (p50, put)       # what the profile starts with (#243)
    assert preview(buffer_min=20) == (p50, put - timedelta(minutes=20))

    plan = dict(pull_temp_f=125, convection=True, cold_start=False, rest_min=20, dinner_time=dinner)
    body = {"roast": {**roast, "bone_in": False}, "plan": plan}
    assert c.post("/api/cook", json=body, headers={"X-Roast-Key": KEY}).json()["ok"]
    eng = hub.session.eng
    want = planner.put_in_time(eng.roast, eng.plan)
    got = preview(bone_in="false", **{k: str(v) for k, v in plan.items()})
    assert got[0] == pytest.approx(want["cook_min_p50"], abs=0.1)
    assert abs((got[1] - want["put_in_at"]).total_seconds()) < 1


@pytest.mark.parametrize("steps", [[], [(0, Phase.REST)], [(0, Phase.REST), (28, Phase.SEAR_PREHEAT)],
                                   [(0, Phase.REST), (2, Phase.SEAR_PREHEAT), (31, Phase.SEAR)]])
def test_schedule_agrees_with_prediction(steps):
    now = datetime(2026, 12, 25, 15, 0).astimezone()
    eng = CookEngine(Roast(9.6, 9.5, 23, ribs=4, start_temp_f=38), plan_for())
    eng.add_event(PhaseEvent(now - timedelta(hours=3), Phase.LOW_ROAST, 250))
    for m, ph in steps:
        eng.add_event(PhaseEvent(now + timedelta(minutes=m), ph))
    pred = eng.predict(now + timedelta(minutes=steps[-1][0] + 1 if steps else 0))
    sched = schedule_for(eng, pred)
    assert sched[-1]["phase"] == "done" and sched[-1]["start"] == pred.dinner_ready_time


def test_profiles_reach_the_pages(live, monkeypatch):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    assert c.get("/api/profiles").json() == json.loads(json.dumps(catalog()))
    size = dict(weight_lb=4, length_in=10, girth_in=12, start_temp_f=38)

    # a second profile, for a cut without ribs
    p2 = replace(DEFAULT_PROFILE, id="test-cut", name="Test cut", cut="test_cut", bone_in=False, visual="other",
                 pull_temp_f=125.0, low_oven_f=225.0, cold_start=False, rest_uncovered=False)
    monkeypatch.setitem(profiles._BY_ID, p2.id, p2)
    monkeypatch.setitem(profiles.CUTS, "test_cut", profiles.Cut("test_cut", "test cut", timing_checked=True))
    assert c.post("/api/cook", json={"roast": size, "plan": {"profile": p2.id, "rest_min": 20}}, headers=h).json()["ok"]
    st = c.get("/api/state").json()
    assert st["profile"] == {"id": "test-cut", "name": "Test cut", "cut": "test_cut", "cut_name": "test cut",
                             "safe_temp_f": None, "safe_spot": "the thickest part", "safe_two_spots": False, "can_serve_temp": False,
                             "visual": "other"}
    assert st["roast"]["cut"] == "test_cut" and st["roast"]["bone_in"] is False
    plan = st["plan"]
    assert (plan["pull_temp_f"], plan["low_oven_f"], plan["rest_min"]) == (125, 225, 20)
    assert plan["cold_start"] is False and plan["rest_uncovered"] is False

    # the preview uses the profile's defaults too
    q = {**size, "dinner_time": "2030-01-01T18:30:00-08:00"}
    a = c.get("/api/plan_preview", params={**q, "profile": p2.id}).json()
    b = c.get("/api/plan_preview", params={**q, "bone_in": "false", "pull_temp_f": 125, "low_oven_f": 225,
                                           "cold_start": "false"}).json()
    assert a == b

    # changing the profile later doesn't change the cook, only how it is shown
    monkeypatch.setitem(profiles._BY_ID, p2.id, replace(p2, pull_temp_f=140.0, name="Renamed"))
    hub.resume(st["cook_id"])
    st = c.get("/api/state").json()
    assert st["plan"]["pull_temp_f"] == 125 and st["profile"]["name"] == "Renamed (changed)"

    assert c.post("/api/cook", json={"roast": size, "plan": {"profile": "nope"}}, headers=h).status_code == 400
    assert c.get("/api/plan_preview", params={**q, "profile": "nope"}).status_code == 400


@pytest.mark.parametrize("change, changed", [
    ({}, False),
    ({"low_oven_f": 260, "rest_min": 45, "buffer_min": 10}, False),    # normal planner moves
    ({"pull_temp_f": 130}, True),
    ({"cold_start": False}, True),
    ({"rest_uncovered": False}, True),
    ({"sear_oven_f": 500}, True),
    ({"low_oven_f": 325}, True),
])
def test_profile_name_says_when_the_method_was_changed(change, changed):
    plan = plan_for("prime-rib-rare", **change)
    name = profiles.display_info(Roast(9, 9, 22, ribs=4), plan)["name"]
    assert name == "Prime rib, rare" + (" (changed)" if changed else "")


def test_unknown_cut_or_bad_profile_id_is_rejected(live):
    c, hub = live
    size = dict(weight_lb=9, length_in=9, girth_in=22, start_temp_f=38)
    def start(roast, plan):
        return c.post("/api/cook", json={"roast": {**size, **roast}, "plan": plan}, headers={"X-Roast-Key": KEY})
    before = hub.store.list_cooks()
    for cut in ("brisket", ["prime_rib"], None):
        r = start({"cut": cut}, {})
        assert r.status_code == 400 and "unknown cut" in r.json()["message"]
    assert c.get("/api/plan_preview", params={**size, "cut": "brisket"}).status_code == 400
    for pid in (["x"], [], 5):
        r = start({}, {"profile": pid})
        assert r.status_code == 400 and r.json()["message"] == "profile must be a profile id (text)"
    assert hub.store.list_cooks() == before     # nothing left on disk


def test_cook_saved_before_profiles_still_shows(live):
    _, hub = live
    cid = hub.store.create(Roast(9, 9, 22, ribs=4), plan_for(), datetime.now().astimezone())
    f = hub.store.path(cid) / "plan.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    del d["profile"], d["rest_uncovered"]
    f.write_text(json.dumps(d), encoding="utf-8")
    hub.resume(cid)
    st = hub.state()
    assert st["plan"]["rest_uncovered"] is True     # followed the cold start
    assert st["profile"] == {"id": None, "name": None, "cut": "prime_rib", "cut_name": "prime rib",
                             "safe_temp_f": None, "safe_spot": "the thickest part", "safe_two_spots": False, "can_serve_temp": True,
                                 "visual": "rib_roast"}


def test_browsers_revalidate_pages_after_an_update(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "a.js").write_text("old", encoding="utf-8")
    with TestClient(create_app(Hub(CookStore(tmp_path / "cooks"), key=KEY), web_dir=web)) as c:
        r = c.get("/a.js")
        assert r.headers["cache-control"] == "no-cache"
        seen = {"If-None-Match": r.headers["etag"]}
        assert c.get("/a.js", headers=seen).status_code == 304
        (web / "a.js").write_text("newer", encoding="utf-8")
        assert c.get("/a.js", headers=seen).text == "newer"


def test_demo_advances_and_predicts(tmp_path):
    store = CookStore(tmp_path)
    hub = Hub(store, mode="demo", key=KEY)
    hub.driver = demo_driver(hub, store, seed=3, speed=600)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        with c.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["state"]["mode"] == "demo" and snap["state"]["speed"] == 600
            assert snap["state"]["can_control"] is False
            wait_for(ws, lambda m: m["type"] == "readings" and m["readings"])
            m = wait_for(ws, lambda m: m["type"] == "state" and m["state"]["phase"] == "low_roast"
                         and m["state"]["prediction"] and m["state"]["prediction"]["pull_time"], n=2000)
            check_state(m["state"], readings=False)
        t0 = datetime.fromisoformat(c.get("/api/state").json()["now"])
        time.sleep(0.5)
        st = c.get("/api/state").json()
        check_state(st)
        assert (datetime.fromisoformat(st["now"]) - t0).total_seconds() > 200  # virtual clock runs fast
        assert {p["probe_id"] for p in st["probes"]} == {"tp08s-1", "tp08s-2", "tp07s-1"}
        assert st["schedule"] and st["schedule"][0]["phase"] == "low_roast"


@pytest.fixture
def kitchen(tmp_path):
    """A live server with a data folder of its own: ovens are saved beside the cooks folder."""
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        yield c, hub


HEAD = {"X-Roast-Key": KEY}


def test_a_cook_records_the_oven_it_uses(kitchen):
    c, hub = kitchen
    assert c.get("/api/cookers").json() == {"cookers": [], "last_used": None}
    oven = c.post("/api/cookers", json={"name": "Top"}, headers=HEAD).json()["cooker"]
    assert (oven["id"], oven["name"], oven["kind"]) == ("top-oven", "Top", "oven")
    assert c.get("/api/cookers").json() == {"cookers": [oven], "last_used": None}
    used = {"low_roast": "top-oven", "sear": "top-oven"}
    r = c.post("/api/cook", json={**COOK, "plan": {**COOK["plan"], "cookers": used}}, headers=HEAD)
    cid = r.json()["cook_id"]
    assert json.loads((hub.store.path(cid) / "plan.json").read_text(encoding="utf-8"))["cookers"] == used
    c.post("/api/command", json={"cmd": "pulltemp", "args": {"temp_f": 120}}, headers=HEAD)   # rewrites plan.json
    c.post(f"/api/cooks/{cid}/close", headers=HEAD)
    c.post("/api/cook/resume", json={"cook_id": cid}, headers=HEAD)
    st = c.get("/api/state").json()
    check_state(st)
    assert st["plan"]["cookers"] == used and st["cookers"] == {"top-oven": {"name": "Top", "kind": "oven"}}


def test_an_imported_cook_is_never_given_a_local_ovens_name(kitchen, tmp_path):
    """The same id on two computers is two ovens."""
    c, hub = kitchen
    c.post("/api/cookers", json={"name": "Top"}, headers=HEAD)
    used = {"low_roast": "top-oven"}
    cid = c.post("/api/cook", json={**COOK, "plan": {**COOK["plan"], "cookers": used}}, headers=HEAD).json()["cook_id"]
    other = Hub(CookStore(tmp_path / "other" / "cooks"), mode="live", key=KEY)
    other.cookers.add("Top!")
    got = import_cook(other.store, export_cook(hub.store, cid))
    other.resume(got.cook_id)
    st = other.state()
    assert st["plan"]["cookers"] == used and st["cookers"] == {}


def test_saving_an_oven_needs_the_key_and_a_new_name(kitchen):
    c, hub = kitchen
    assert c.post("/api/cookers", json={"name": "Top"}).status_code == 403
    assert c.post("/api/cookers", json={}, headers=HEAD).status_code == 400
    assert c.post("/api/cookers", json={"name": "Top"}, headers=HEAD).status_code == 200
    r = c.post("/api/cookers", json={"name": "top"}, headers=HEAD)
    assert r.status_code == 409 and "already a cooker" in r.json()["message"]


def test_a_cooker_is_edited_and_deleted_only_with_the_key(kitchen):
    c, hub = kitchen
    made = c.post("/api/cookers", json={"name": "Weber", "kind": "grill"}, headers=HEAD).json()["cooker"]
    url = f"/api/cookers/{made['id']}"
    assert made["kind"] == "grill" and c.post("/api/cookers", json={"name": "X", "kind": "kiln"}, headers=HEAD).status_code == 400
    assert c.post(url, json={"name": "Mine"}).status_code == 403 and c.post(url + "/delete").status_code == 403
    got = c.post(url, json={"name": "Big Weber", "kind": "smoker"}, headers=HEAD).json()["cooker"]
    assert (got["id"], got["name"], got["kind"]) == ("weber-grill", "Big Weber", "smoker")
    c.post("/api/cookers", json={"name": "Top"}, headers=HEAD)
    assert c.post(url, json={"name": "TOP"}, headers=HEAD).status_code == 409
    assert c.post("/api/cookers/none", json={"name": "Y"}, headers=HEAD).status_code == 404
    assert c.post("/api/cookers/none/delete", headers=HEAD).status_code == 404
    assert c.post(url + "/delete", headers=HEAD).json()["ok"] is True
    assert [x["id"] for x in c.get("/api/cookers").json()["cookers"]] == ["top-oven"]


def test_deleting_a_cooker_keeps_its_cooks_and_moves_them(kitchen):
    c, hub = kitchen
    for name in ("Top", "Bottom", "Spare"):
        c.post("/api/cookers", json={"name": name}, headers=HEAD)

    def cook(**cookers):
        r = c.post("/api/cook", json={**COOK, "plan": {**COOK["plan"], **({"cookers": cookers} if cookers else {})}}, headers=HEAD)
        assert r.status_code == 200, r.text
        return r.json()["cook_id"]

    def change(path, **body):
        return c.post(f"/api/cookers/{path}", json=body, headers=HEAD).status_code

    def page():
        got = c.get("/api/cookers/profiles").json()
        return {x["id"]: x["cooks"] for x in got["cookers"]}, {x["id"]: x["cooks"] for x in got["orphans"]}

    def last():
        return c.get("/api/cookers").json()["last_used"]

    cid = cook(low_roast="top-oven", sear="top-oven")
    cook()                                              # a later cook that names none changes nothing
    plan = (hub.store.path(cid) / "plan.json").read_bytes()
    assert last() == "top-oven"
    for bad in ("top-oven", "gone", 5):
        assert change("top-oven/delete", move_to=bad) == 400
    assert page() == ({"bottom-oven": 0, "spare-oven": 0, "top-oven": 1}, {})   # nothing was deleted
    assert change("top-oven/delete") == 200
    assert page() == ({"bottom-oven": 0, "spare-oven": 0}, {"top-oven": 1}) and last() is None
    assert c.post("/api/cookers/top-oven/move", json={"to": "bottom-oven"}).status_code == 403
    assert change("top-oven/move", to="top-oven") == 400 and change("spare-oven/move", to="bottom-oven") == 404
    assert change("top-oven/move", to="bottom-oven") == 200
    assert page() == ({"bottom-oven": 1, "spare-oven": 0}, {}) and last() == "bottom-oven"
    assert c.get(f"/api/cooks/{cid}/state").json()["cookers"] == {"top-oven": {"name": "Bottom", "kind": "oven"}}
    assert change("bottom-oven/delete", move_to="spare-oven") == 200             # with everything that was moved to it
    assert page() == ({"spare-oven": 1}, {})
    assert (hub.store.path(cid) / "plan.json").read_bytes() == plan              # no cook was rewritten
    c.post("/api/cookers", json={"name": "Unused"}, headers=HEAD)
    assert change("unused-oven/delete", move_to="spare-oven") == 200 and page() == ({"spare-oven": 1}, {})


def test_a_cooker_deleted_while_a_cook_starts_is_refused(kitchen, monkeypatch):
    c, hub = kitchen
    c.post("/api/cookers", json={"name": "Top"}, headers=HEAD)

    def engine(*args):                                  # built after the first check and before the hub lock
        hub.delete_cooker("top-oven")
        return CookEngine(*args)
    monkeypatch.setattr("roastcmd.server.app.CookEngine", engine)
    r = c.post("/api/cook", json={**COOK, "plan": {**COOK["plan"], "cookers": {"low_roast": "top-oven"}}}, headers=HEAD)
    assert r.status_code == 400 and "no saved cooker" in r.json()["message"] and hub.store.list_cooks() == []


@pytest.mark.parametrize("cookers", [{"low_roast": "smoker"}, {"low_roast": 5}, {"rest": "top-oven"},
                                     {"nowhere": "top-oven"}, {"sear": "../cookers/top-oven"}, 0, False, "", []])
def test_new_cook_refuses_cookers_it_cannot_use(kitchen, cookers):
    c, hub = kitchen
    c.post("/api/cookers", json={"name": "Top"}, headers=HEAD)
    body = {**COOK, "plan": {**COOK["plan"], "cookers": cookers}}
    assert c.post("/api/cook", json=body, headers=HEAD).status_code == 400
    assert hub.store.list_cooks() == [] and not list(hub.store.root.iterdir())  # no half-written cook to resume


def test_radio_relink_needs_the_key_and_a_radio(live):
    """The hub's radio answers it: tests/test_shared_radio.py has the question and its answers."""
    c, hub = live
    h = {"X-Roast-Key": KEY}
    body = {"model": "Thermopro-TP12", "old_id": "53", "new_id": "118", "accept": True}
    assert c.post("/api/radio/relink", json=body).status_code == 403
    assert c.post("/api/radio/relink", json=body, headers=h).status_code == 404  # no radio
    assert c.post("/api/radio/relink", json={**body, "accept": "yes"}, headers=h).status_code == 400
    assert c.post("/api/radio/relink", json={**body, "new_id": ""}, headers=h).status_code == 400


@pytest.mark.parametrize("pulled_min, seared, due", [(10, False, True), (90, False, False), (10, True, False)])
def test_a_done_cook_keeps_predicting_while_its_rest_may_still_rise(tmp_path, pulled_min, seared, due):
    # marked done early, as on the 2026-12-20 pork cook: the expected peak must keep following the probe
    from roastcmd.server.app import Slot
    from roastcmd.session import CookSession
    roast = Roast(5.0, 8.0, 15.5, bone_in=True, start_temp_f=38, cut="pork_rib_roast")
    plan = plan_for("pork-rib-roast")
    store = CookStore(tmp_path)
    now = datetime.now().astimezone()
    cid = store.create(roast, plan, now - timedelta(hours=4))
    eng = CookEngine(roast, plan)
    pull = now - timedelta(minutes=pulled_min)
    eng.add_event(PhaseEvent(now - timedelta(hours=3), Phase.LOW_ROAST, oven_setpoint_f=250))
    eng.add_event(PhaseEvent(pull, Phase.REST))
    if seared:
        eng.add_event(PhaseEvent(pull + timedelta(minutes=2), Phase.SEAR))
    eng.add_event(PhaseEvent(pull + timedelta(minutes=4), Phase.DONE))
    sl = Slot(CookSession(store, cid, eng))
    sl.predict_now = False
    hub = Hub(CookStore(tmp_path / "hub"), mode="live", key=KEY)
    assert hub._predict_due(sl) is due


def test_a_reading_that_reaches_the_pull_asks_for_a_forecast_at_once(tmp_path):
    """The alarm comes from the forecast, so waiting for the next one held it back by up to 30 s."""
    from roastcmd.server.app import Slot
    from roastcmd.session import CookSession
    roast, plan = Roast(5.0, 8.0, 15.5, start_temp_f=38), plan_for()
    now = datetime.now().astimezone()
    store = CookStore(tmp_path)
    cid = store.create(roast, plan, now - timedelta(hours=3))
    eng = CookEngine(roast, plan)
    eng.add_event(PhaseEvent(now - timedelta(hours=3), Phase.LOW_ROAST, oven_setpoint_f=250))
    s = CookSession(store, cid, eng)
    sl = Slot(s)
    hub = Hub(CookStore(tmp_path / "hub"), mode="live", key=KEY)
    s.listeners.append(lambda ev: hub._on_event(sl, ev))

    def asks(ago_s, under_f):
        sl.predict_now = False
        s.ingest_reading(Reading(now - timedelta(seconds=ago_s), "tp08s-1", ProbeRole.MEAT, plan.pull_temp_f - under_f, "rtl_433"))
        return sl.predict_now
    assert not asks(36, 0.2)
    assert asks(24, 0)
    s.predict(now)
    assert s.prediction.fitted_params["pull_due"]["reading"]
    assert not asks(12, -0.2)   # the alarm is up: back to a forecast every 30 s


@pytest.mark.parametrize("name, raw", [
    ("roast.json", b"\xff\xfe\x00bad"), ("plan.json", b"\xff\xfe\x00bad"),
    ("roast.json", b"[]"), ("plan.json", b"[]"), ("roast.json", b'["x"]'), ("plan.json", b"null"),
    ("roast.json", b""), ("plan.json", b'{"dinner_time": "nonsense"'),   # the last one is cut off
    ("plan.json", b'{"dinner_time": "nonsense"}'),   # whole JSON, a value that is no time
    ("events.jsonl", b'{"t": "nonsense", "phase": "low_roast"}\n'),
    ("events.jsonl", b'{"t": "2030-01-01T10:00:00+00:00", "phase": "nope"}\n'),   # a good time, an unknown phase
    ("events.jsonl", b'{"t": "2030-01-01T10:00:00", "phase": "low_roast"}\n')])   # a good phase, a time without a zone
def test_resume_gives_a_400_for_any_damaged_file(live, name, raw):   # #325
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    (hub.store.path(cid) / name).write_bytes(raw)
    r = c.post("/api/cook/resume", json={"cook_id": cid}, headers=h)
    assert r.status_code == 400 and r.json()["ok"] is False, r.text
    assert "could not be loaded" in r.json()["message"] and hub.session is None


def test_resume_logs_the_traceback_of_a_damaged_cook(live, caplog):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    (hub.store.path(cid) / "roast.json").write_bytes(b"[]")
    with caplog.at_level("ERROR", logger="roastcmd.server"):
        r = c.post("/api/cook/resume", json={"cook_id": cid}, headers=h)
    assert r.status_code == 400
    rec = [x for x in caplog.records if cid in x.getMessage()]
    assert rec and rec[0].exc_info and rec[0].exc_info[0].__name__ == "CookLoadError"
    assert "AttributeError" in caplog.text and "Traceback" in caplog.text


def test_resume_of_a_missing_plan_is_a_400_without_the_path(live):
    c, hub = live
    h = {"X-Roast-Key": KEY}
    cid = c.post("/api/cook", json=COOK, headers=h).json()["cook_id"]
    hub.set_session(None)
    (hub.store.path(cid) / "plan.json").unlink()
    r = c.post("/api/cook/resume", json={"cook_id": cid}, headers=h)
    assert r.status_code == 400 and "plan.json is missing" in r.json()["message"]
    assert str(hub.store.root) not in r.json()["message"]


def test_resume_cli_prints_a_damaged_cook_and_exits_nonzero(tmp_path, capsys):
    from roastcmd.server.__main__ import main
    store = CookStore(tmp_path / "cooks")
    cid = store.create(Roast(9, 9, 19, ribs=4, start_temp_f=38), plan_for(), datetime.now().astimezone())
    (store.path(cid) / "roast.json").write_bytes(b"[]")
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]   # a free port, so a server already running here does not answer first
    assert main(["--data", str(tmp_path / "cooks"), "--port", str(port), "--resume", cid]) == 1
    out = capsys.readouterr().out
    assert "resume:" in out and "could not be loaded" in out and "Traceback" not in out


def test_confirm_probe_for_one_of_two_cooks(live):
    """#455: the state names the probes in doubt, and the command settles one in its own cook only."""
    from datetime import timedelta as td

    from roastcmd.models import ProbeRole, Reading
    c, hub = live
    cids = [c.post("/api/cook", json={**COOK, "label": n}, headers={"X-Roast-Key": KEY}).json()["cook_id"] for n in ("a", "b")]
    now = hub.now()
    for cid in cids:
        s = hub.find(cid)
        s.add_event(Phase.LOW_ROAST, now - td(minutes=60), 250.0)
        for m, f in ((9, 100), (8, 100), (7, 125), (6, 125)):
            s.ingest_reading(Reading(now - td(minutes=m), f"{cid}-1", ProbeRole.MEAT, float(f), "sim"))

    def state(cid):
        st = hub.state(cook_id=cid)
        check_state(st)
        return st

    def confirm(cid, pid, key=KEY):
        return c.post(f"/api/cooks/{cid}/command", json={"cmd": "confirm_probe", "args": {"probe_id": pid}}, headers={"X-Roast-Key": key})

    a, b = cids
    assert [(m["probe_id"], m["from_f"], m["to_f"]) for m in state(a)["moved_probes"]] == [(f"{a}-1", 100, 125)]
    assert confirm(a, f"{a}-1", "wrong").status_code == 403
    assert confirm(a, f"{b}-1").json()["ok"] is False          # the other cook's probe
    r = confirm(a, f"{a}-1").json()
    assert r["ok"] and r["message"].startswith("Correct probe position confirmed: ")
    assert state(a)["moved_probes"] == [] and len(state(b)["moved_probes"]) == 1
    assert state(a)["events"][-1]["note"] == f"probe_confirmed {a}-1" and state(a)["phase"] == "low_roast"
    assert confirm(a, f"{a}-1").json()["ok"] is False          # no longer in doubt
    assert "not in doubt" in confirm(a, f"{a}-1").json()["message"]
    c.post(f"/api/cooks/{a}/command", json={"cmd": "undo"}, headers={"X-Roast-Key": KEY})
    assert len(state(a)["moved_probes"]) == 1


def test_about_gives_the_version_and_where_that_version_s_source_is(live):
    from roastcmd import SOURCE_URL, __version__
    c, _ = live
    a = c.get("/api/about").json()
    assert a["version"] == __version__
    assert a["source"].startswith(SOURCE_URL)


def test_source_link_uses_the_tag_the_image_was_built_from(monkeypatch):
    from roastcmd import SOURCE_URL
    from roastcmd.server.app import source_link
    monkeypatch.setenv("ROAST_SOURCE_TAG", "v0.3.0-rc.1")
    assert source_link() == f"{SOURCE_URL}/tree/v0.3.0-rc.1"
    for none in ("", "  ", "v1 /x", "../x", "a?b"):
        monkeypatch.setenv("ROAST_SOURCE_TAG", none)
        assert source_link() == SOURCE_URL     # no tag (or an odd one): SOURCE_URL as written, not a guessed tag
    monkeypatch.delenv("ROAST_SOURCE_TAG")
    assert source_link() == SOURCE_URL


def test_source_link_falls_back_to_the_commit_the_image_was_built_from(monkeypatch):
    from roastcmd import SOURCE_URL
    from roastcmd.server.app import source_link
    sha = "ab" * 20
    monkeypatch.delenv("ROAST_SOURCE_TAG", raising=False)
    monkeypatch.setenv("ROAST_SOURCE_COMMIT", sha)
    assert source_link() == f"{SOURCE_URL}/tree/{sha}"
    monkeypatch.setenv("ROAST_SOURCE_TAG", "v0.3.0")         # a build that names a tag still opens the tag
    assert source_link() == f"{SOURCE_URL}/tree/v0.3.0"
    monkeypatch.delenv("ROAST_SOURCE_TAG")
    for bad in ("", "abc", "AB" * 20 + "z", "../x", sha + "0"):
        monkeypatch.setenv("ROAST_SOURCE_COMMIT", bad)
        assert source_link() == SOURCE_URL                  # an odd value is not put into a link


def test_about_follows_the_build_tag(live, monkeypatch):
    from roastcmd import SOURCE_URL
    c, _ = live
    monkeypatch.setenv("ROAST_SOURCE_TAG", "v0.3.0-rc.1")
    assert c.get("/api/about").json()["source"] == f"{SOURCE_URL}/tree/v0.3.0-rc.1"
    monkeypatch.delenv("ROAST_SOURCE_TAG")
    assert c.get("/api/about").json()["source"] == SOURCE_URL


def test_past_cooks_say_which_folder_is_in_use_and_whether_it_is_new(tmp_path, monkeypatch):
    """#591: GET /api/cooks names the data folder; a live server whose folder has no cooks and no cookers calls it new."""
    monkeypatch.setattr("roastcmd.server.launch.in_container", lambda: False)
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)
    c = TestClient(create_app(hub))
    h = {"X-Roast-Key": KEY}
    d = c.get("/api/cooks", headers=h).json()["data_folder"]
    assert d == {"path": str((tmp_path / "cooks").resolve()), "cooks": 0, "cookers": 0, "container": False, "new": True}
    hub.cookers.add("Oven")
    d = c.get("/api/cooks", headers=h).json()["data_folder"]
    assert d["cookers"] == 1 and d["new"] is False
    demo = TestClient(create_app(Hub(CookStore(tmp_path / "other"), mode="demo", key=KEY)))
    assert demo.get("/api/cooks", headers=h).json()["data_folder"]["new"] is False


def test_the_data_folder_path_needs_the_control_key(tmp_path):
    """#591: a path can hold a person's name, so a view-only request gets the cooks and no path."""
    c = TestClient(create_app(Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)))
    for r in (c.get("/api/cooks"), c.get("/api/cooks?key=wrong"), c.get("/api/cooks", headers={"X-Roast-Key": "wrong"})):
        assert r.status_code == 200 and r.json() == {"cooks": [], "can_control": False}
        assert str(tmp_path) not in r.text
    assert "data_folder" in c.get(f"/api/cooks?key={KEY}").json()


def test_a_temp_data_folder_is_never_new(tmp_path):
    """#591: a simulated radio without --data runs live on a new temp folder: no 'different folder' note."""
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)
    hub.temp_data = True
    assert TestClient(create_app(hub)).get("/api/cooks", headers={"X-Roast-Key": KEY}).json()["data_folder"]["new"] is False
