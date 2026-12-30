"""A page that connects after a notice was sent gets its cook's warnings that still hold, once each (#470)."""
import json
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
    assert len(got) == 1 and got[0]["text"].startswith("Check rib-1: plug")
    s.ingest_reading(Reading(t=s.now(), probe_id="rib-1", role=ProbeRole.MEAT, temp_f=60, source="rtl_433"))
    assert notices_on_connect(c, hub, f"/ws?cook={a}", "end 2") == []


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
