"""A page that connects after a notice was sent gets its cook's warnings that still hold, once each (#470)."""
import json
import sys
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from roastcmd.models import Phase, ProbeRole, Reading
from roastcmd.server.app import RECENT_S, Client, Hub, create_app
from roastcmd.store import CookStore

KEY = "k3y"
RIB = {"roast": {"weight_lb": 9, "length_in": 9, "girth_in": 19, "ribs": 4, "start_temp_f": 38},
       "plan": {"dinner_time": "2030-01-01T18:30:00-08:00"}}


@pytest.fixture
def live(tmp_path):
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        yield c, hub


def start(c, label="rib"):
    r = c.post("/api/cook", json={**RIB, "label": label}, headers={"X-Roast-Key": KEY}).json()
    assert r["ok"], r
    return r["cook_id"]


def sent(hub):
    """Wait until every notice so far has gone out to the pages."""
    end = time.monotonic() + 5
    while hub._notices:
        assert time.monotonic() < end
        time.sleep(0.02)
    time.sleep(0.05)


def notices_on_connect(c, hub, url, end="the end"):
    """The notices a new page gets, up to one raised now."""
    sent(hub)
    out = []
    with c.websocket_connect(url) as ws:
        assert ws.receive_json()["type"] == "snapshot"
        hub.notice(end)
        while (m := ws.receive_json()).get("text") != end:
            if m["type"] == "notice":
                out.append(m)
    return out


@pytest.mark.parametrize("key", ["", f"&key={KEY}"], ids=["view-only", "control"])
def test_a_late_page_gets_its_own_cooks_warnings_once(live, key):
    c, hub = live
    a, b = start(c), start(c, "other")
    hub.notice("Check rib-1", "warn", a)
    hub.notice("Check rib-2", "warn", a)
    hub.notice("Check rib-1", "warn", a)          # said twice: the newer one is enough
    hub.notice("Only news", "info", a)
    hub.notice("Take it out", "alarm", a)
    hub.notice("Check loin-1", "warn", b)
    hub.notice("The server", "warn")
    got = notices_on_connect(c, hub, f"/ws?cook={a}{key}")
    assert [n["text"] for n in got] == ["Check rib-2", "Check rib-1"]
    assert all(0 <= n["age_s"] < 30 and n["cook_id"] == a and n["level"] == "warn" for n in got)
    kept = hub.store.path(a) / "notices.jsonl"
    assert hub._notice_writer.flush() and kept.read_text(encoding="utf-8").count("Check rib-2") == 1   # not saved again
    assert "age_s" not in kept.read_text(encoding="utf-8")


def test_the_page_of_the_only_cook_needs_no_cook_id(live):
    c, hub = live
    a = start(c)
    hub.notice("Check rib-1", "warn", a)
    assert [n["text"] for n in notices_on_connect(c, hub, "/ws")] == ["Check rib-1"]


def test_a_warning_older_than_its_banner_is_not_sent(live):
    c, hub = live
    a = start(c)
    hub.notice("Check rib-1", "warn", a)
    sent(hub)
    with hub._mx:
        hub._recent = [(at - RECENT_S, n) for at, n in hub._recent]
    assert notices_on_connect(c, hub, f"/ws?cook={a}") == []


def test_what_an_old_warning_depends_on_is_forgotten(live):
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.notice("Old", "warn", about=("phase", "setup"))
    hub.notice("Old too", "warn", a, about=("once", ""))
    sent(hub)
    assert len(s.notice_about) == 2
    with hub._mx:
        hub._recent = [(at - RECENT_S, n) for at, n in hub._recent]
    s.notice("New", "warn", about=("phase", "setup"))
    sent(hub)
    assert len(s.notice_about) == 1
    assert [n["text"] for n in notices_on_connect(c, hub, f"/ws?cook={a}")] == ["New"]


def test_a_warning_that_is_over_is_not_sent(live):
    c, hub = live
    a = start(c)
    s = hub.find(a)
    t = s.now()
    s.check_steps = lambda *a, **k: None          # keep "first-reading" up
    s.steps_up |= {"first-reading"}
    s.notice("Enter a reading", "warn", step_alert="first-reading")
    s.notice("Pull soon", "warn", step_alert="pull-soon")                       # not in steps_up: ended
    s.notice("Moved", "warn", moved_probe="rib-1", moved_at=t)                  # not in doubt any more
    s.notice("Oven ready", "warn", about=("phase", Phase.LOW_ROAST.value))      # the cook is in another phase
    s.notice("Still so", "warn", about=("phase", Phase.SETUP.value))
    sent(hub)
    assert [n["text"] for n in notices_on_connect(c, hub, f"/ws?cook={a}")] == ["Enter a reading", "Still so"]
    s.emit({"type": "alarm_over", "step_alert": "first-reading"})
    assert [n["text"] for n in notices_on_connect(c, hub, f"/ws?cook={a}", "end 2")] == ["Still so"]


def test_a_quiet_probe_warning_ends_when_the_probe_is_back(live):
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.expect_probes({"rib-1": "meat"}, {}, s.now() - timedelta(minutes=30))
    s.check_probes()
    got = notices_on_connect(c, hub, f"/ws?cook={a}")
    assert len(got) == 1 and got[0]["text"].startswith("Check probe 1: plug")
    s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
    assert notices_on_connect(c, hub, f"/ws?cook={a}", "end 2") == []


def test_open_pages_are_told_when_a_quiet_probe_warning_is_over(live):   # #560
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.expect_probes({"rib-1": "meat"}, {}, s.now() - timedelta(minutes=30))
    s.check_probes()
    sent(hub)
    with c.websocket_connect(f"/ws?cook={a}") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
        seen = []
        while (m := ws.receive_json()).get("type") != "notice" or "is back" not in m["text"]:
            seen.append(m)
        over = [m for m in seen if m["type"] == "notice_over"]
        assert len(over) == 1 and over[0]["cook_id"] == a and over[0]["id"].startswith(a + "/")
    assert not s.notice_about


def test_notice_over_names_the_notice_by_id_and_time(live):   # #560
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.expect_probes({"rib-1": "meat"}, {}, s.now() - timedelta(minutes=30))
    s.check_probes()
    first = [n for n in notices_on_connect(c, hub, f"/ws?cook={a}")][0]
    sent(hub)
    s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
    sent(hub)
    with c.websocket_connect(f"/ws?cook={a}") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        hub.notice("after the snapshot")
        seen = []
        while (m := ws.receive_json()).get("text") != "after the snapshot":
            seen.append(m)
    over = [m for m in seen if m["type"] == "notice_over"]
    assert len(over) == 1 and over[0]["id"] == first["id"] and over[0]["t"] == first["t"]   # a page that was away is told
    assert not [m for m in seen if m["type"] == "notice" and m["id"] == first["id"]]


def test_only_the_newest_notice_overs_are_kept_for_a_page_that_was_away(live):   # #560
    c, hub = live
    a = start(c)
    s = hub.find(a)
    for i in range(25):
        s.notice(f"Check probe {i}", "warn", about=("quiet", f"p{i}"))
        s.end_notices("quiet", f"p{i}")
    sent(hub)
    with c.websocket_connect(f"/ws?cook={a}") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        hub.notice("after the snapshot")
        ids = []
        while (m := ws.receive_json()).get("text") != "after the snapshot":
            if m["type"] == "notice_over":
                ids.append(m["id"])
    assert len(ids) == 20 and ids[-1] == f"{a}/n25"


def test_a_moved_probe_warning_is_sent_until_it_is_settled(live):
    c, hub = live
    a = start(c)
    s, now = hub.find(a), hub.now()
    s.add_event(Phase.LOW_ROAST, now - timedelta(minutes=60), 250.0)
    for m, f in ((9, 100), (8, 100), (7, 125), (6, 125)):
        s.ingest_reading(Reading(now - timedelta(minutes=m), "rib-1", ProbeRole.MEAT, float(f), "sim"))
    s.predict()                                   # raises it, if the push loop has not yet

    def moved(end):
        return [n for n in notices_on_connect(c, hub, f"/ws?cook={a}", end) if n.get("moved_probe")]
    got = moved("end 1")
    assert [n["moved_probe"] for n in got] == ["rib-1"] and "age_s" in got[0]
    s.confirm_probe("rib-1")
    assert moved("end 2") == []


def test_a_lost_probe_warning_ends_when_the_cook_has_the_probe_again(tmp_path):
    probes = {"version": 1, "probes": [{"model": "Thermopro-TP12", "id": 56 + i, "probe": 1, "probe_id": p, "role": "meat",
                                        "label": p} for i, p in enumerate(("rib-1", "loin-1"))]}
    pfile = tmp_path / "probes.json"
    pfile.write_text(json.dumps(probes), encoding="utf-8")
    radio = {"exe": sys.executable, "probes": str(pfile), "args": ["-c", "import time; time.sleep(60)"], "max_restarts": 0}
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY, radio=radio)

    def lost(c, cid, end):
        return [n["text"] for n in notices_on_connect(c, hub, f"/ws?cook={cid}", end) if n["text"].startswith("rib-1 ")]

    def move(c, cid):
        r = c.post("/api/probes/assign", json={"probe_id": "rib-1", "cook_id": cid, "action": "move"},
                   headers={"X-Roast-Key": KEY}).json()
        assert r["ok"], r
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        a, b = (c.post("/api/cook", json={**RIB, "label": n, "probes": [p]}, headers={"X-Roast-Key": KEY}).json()["cook_id"]
                for n, p in (("rib", "rib-1"), ("loin", "loin-1")))
        move(c, b)
        assert len(got := lost(c, a, "end 1")) == 1 and "no longer waits for that probe" in got[0]
        move(c, a)
        assert lost(c, a, "end 2") == []
        move(c, b)
        sent(hub)
        hub.close(a)
        hub.resume_cook(a)
        assert len(got := lost(c, a, "end 3")) == 1 and "goes on without it" in got[0]
        move(c, a)
        assert lost(c, a, "end 4") == []


def test_a_failed_command_is_not_sent_again(live):
    c, hub = live
    a = start(c)
    r = c.post(f"/api/cooks/{a}/command", json={"cmd": "reading", "args": {}}, headers={"X-Roast-Key": KEY}).json()
    assert not r["ok"]
    assert any(n["text"].startswith("command failed") for n in hub._notices + [x for _, x in hub._recent])
    assert notices_on_connect(c, hub, f"/ws?cook={a}") == []


def test_a_resumed_cook_starts_without_the_warnings_from_before_it_was_closed(live):
    c, hub = live
    a = start(c)
    hub.notice("Check rib-1", "warn", a)
    sent(hub)
    hub.close(a)
    hub.resume_cook(a)
    assert notices_on_connect(c, hub, f"/ws?cook={a}") == []


@pytest.mark.parametrize("moment", ["before the tick", "after the tick"])
def test_a_notice_raised_while_a_page_connects_comes_once_and_as_new(tmp_path, moment):
    """Any level, and from any cook: every other page got it, so this one does too, with its sound."""
    hub = Hub(CookStore(tmp_path), mode="live", key=KEY)
    since, st = time.monotonic(), hub.state(True, None)
    with hub._mx:
        hub._notices.append({"type": "notice", "id": "x/n1", "level": "alarm", "text": "Take it out", "t": hub.now(),
                             "cook_id": "x", "cook_name": "X"})
    c, ws = Client(False, None), object()

    def connect():
        hub.clients[ws] = c
        hub.send_recent(c, st, since)
    for step in (connect, hub._tick) if moment == "before the tick" else (hub._tick, connect):
        step()
    got = []
    while not c.q.empty():
        got.append(json.loads(c.q.get_nowait()))
    got = [m for m in got if m["type"] == "notice"]
    assert [m["text"] for m in got] == ["Take it out"] and "age_s" not in got[0]
    assert hub._notice_writer.flush()
    hub.shutdown()


def test_a_silenced_alarm_holds_up_no_notice_and_forgets_no_warning(live):   # #487: the message names no alert to end
    c, hub = live
    a = start(c)
    hub.notice("Check rib-1", "warn", a)
    sent(hub)
    with hub._mx:   # one tick sends both
        hub.silence({"id": "n1", "t": "2030-01-01T18:30:00-08:00"}, a)
        hub.notice("Check rib-2", "warn", a)
    assert [n["text"] for n in notices_on_connect(c, hub, f"/ws?cook={a}")] == ["Check rib-1", "Check rib-2"]
