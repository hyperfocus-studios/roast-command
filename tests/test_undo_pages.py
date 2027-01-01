"""After an undo every open page of the cook gets its readings again, without the undone one (#649)."""
import threading
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from roastcmd.models import ProbeRole, Reading
from roastcmd.server import app
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore

KEY = "k3y"
ROAST = {"roast": {"weight_lb": 9, "length_in": 9, "girth_in": 19, "ribs": 4, "start_temp_f": 38},
         "plan": {"dinner_time": "2030-01-01T18:30:00-08:00"}, "probes": []}


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "STATE_HEARTBEAT_S", 0.5)   # a message that never comes is a failure soon, not a long wait
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        yield c, hub


def start(c, label):
    return c.post("/api/cook", json={**ROAST, "label": label}, headers={"X-Roast-Key": KEY}).json()["cook_id"]


def cmd(c, cook, name, **args):
    r = c.post(f"/api/cooks/{cook}/command", json={"cmd": name, "args": args}, headers={"X-Roast-Key": KEY}).json()
    assert r["ok"], r
    return r["message"]


def page(c, cook):
    return c.websocket_connect(f"/ws?cook={cook}")


class Screen:
    """Keeps the readings as the pages do (setState and addReadings in web/js/state.js)."""

    def __init__(self, ws):
        self.ws, self.temps, self.kinds = ws, [], []
        self.take()

    def take(self):
        m = self.ws.receive_json()
        self.kinds.append(m["type"])
        if m["type"] == "snapshot":
            self.temps = [r["temp_f"] for r in m["state"]["readings"]]
        elif m["type"] == "readings":
            self.temps += [r["temp_f"] for r in m["readings"]]
        return m

    def until(self, pred):
        for _ in range(60):
            m = self.take()
            if pred(m):
                return m
        raise AssertionError(f"message not seen, only {self.kinds}")


def is_snapshot(m):
    return m["type"] == "snapshot"


def radio(hub, cook, temp):
    s = hub.find(cook)
    s.ingest_reading(Reading(s.now(), "rib-1", ProbeRole.MEAT, temp, "sim"))


def wait(cond):
    end = time.monotonic() + 20
    while not cond():
        assert time.monotonic() < end, "condition not reached"
        time.sleep(0.01)


def test_undo_sends_the_readings_again_to_every_page_of_that_cook_only(live):
    c, hub = live
    a, b = start(c, "a"), start(c, "b")
    cmd(c, a, "in")
    cmd(c, a, "reading", probe="m", temp_f=60)
    cmd(c, b, "reading", probe="m", temp_f=45)
    with page(c, a) as w1, page(c, a) as w2, page(c, b) as w3:
        screens, other = [Screen(w1), Screen(w2)], Screen(w3)
        cmd(c, a, "reading", probe="m", temp_f=160)
        for s in screens:
            s.until(lambda m: m["type"] == "readings" and m["readings"][-1]["temp_f"] == 160)
        cmd(c, a, "undo")
        for s in screens:
            m = s.until(is_snapshot)
            assert s.temps == [60] and m["state"]["cook_id"] == a and m["state"]["can_control"] is False
            s.until(lambda m: m["type"] == "state" and m["state"]["prediction"])   # the new forecast follows as usual
            assert s.temps == [60]
        cmd(c, b, "door")
        other.until(lambda m: m["type"] == "state" and m["state"]["events"])
        assert other.kinds.count("snapshot") == 1 and set(other.temps) == {45}   # only the one on connect


def test_undo_of_the_only_reading_and_of_a_phase(live):
    c, hub = live
    a = start(c, "a")
    cmd(c, a, "reading", probe="m", temp_f=160)
    with page(c, a) as ws:
        s = Screen(ws)
        assert s.temps == [160]
        cmd(c, a, "undo")
        m = s.until(is_snapshot)
        assert s.temps == [] and m["state"]["probes"] == []
        cmd(c, a, "reading", probe="m", temp_f=50)
        cmd(c, a, "in")
        s.until(lambda m: m["type"] == "state" and m["state"]["phase"] == "low_roast")
        cmd(c, a, "undo")
        m = s.until(lambda m: m["type"] in ("snapshot", "state") and m["state"]["phase"] == "setup")
        assert m["type"] == "snapshot" and s.temps == [50]


def test_a_reading_undone_before_it_was_sent_is_never_sent_after(live):
    """Readings go out once a second, so a quick undo finds the typo still waiting."""
    c, hub = live
    a = start(c, "a")
    with page(c, a) as ws:
        s = Screen(ws)
        sl = hub.slots[a]
        sl.last_readings = time.monotonic() + 1000   # nothing is sent yet
        cmd(c, a, "reading", probe="m", temp_f=160)
        gone = sl.session.eng.readings[-1]
        cmd(c, a, "undo")
        s.until(is_snapshot)
        # its message can also come in late, after the undo's: another thread
        sl.session.emit({"type": "readings", "readings": [gone]})
        radio(hub, a, 61)
        sl.last_readings = 0.0
        s.until(lambda m: m["type"] == "readings")
        assert s.temps == [61]


def test_a_reading_that_comes_during_the_undo_is_not_lost(live, monkeypatch):
    c, hub = live
    a = start(c, "a")
    with page(c, a) as ws:
        s = Screen(ws)
        cmd(c, a, "reading", probe="m", temp_f=160)
        s.until(lambda m: m["type"] == "readings")
        state, made, go = hub.state, threading.Event(), threading.Event()

        def slow(include_readings=True, cook_id=None):
            st = state(include_readings, cook_id)
            if include_readings:
                made.set()
                assert go.wait(20)
            return st
        monkeypatch.setattr(hub, "state", slow)
        cmd(c, a, "undo")
        assert made.wait(20)
        radio(hub, a, 61)                          # after the snapshot was made, before it is sent
        hub.slots[a].last_readings = 0.0           # due now
        time.sleep(0.6)                            # a few turns of the push loop
        go.set()
        s.until(is_snapshot)
        assert s.temps == []
        s.until(lambda m: m["type"] == "readings")
        assert s.temps == [61]


def test_the_snapshot_goes_before_the_forecast_also_when_a_state_is_on_its_way(live, monkeypatch):
    c, hub = live
    a = start(c, "a")
    cmd(c, a, "reading", probe="m", temp_f=160)
    sl, state, order = hub.slots[a], hub.state, []
    wait(lambda: hub.find(a).prediction and not sl.predict_now and not sl.predicting)
    made, go = threading.Event(), threading.Event()

    def slow(include_readings=True, cook_id=None):
        st = state(include_readings, cook_id)
        order.append("snapshot" if include_readings else "state")
        if not include_readings and not made.is_set():
            made.set()
            assert go.wait(20)
        return st
    predict = sl.session.predict
    monkeypatch.setattr(hub, "state", slow)
    monkeypatch.setattr(sl.session, "predict", lambda *x, **k: (order.append("forecast"), predict(*x, **k))[1])
    assert made.wait(20)                           # a plain state, by the heartbeat
    order.clear()
    cmd(c, a, "undo")
    time.sleep(0.6)
    go.set()
    wait(lambda: "forecast" in order)
    assert "snapshot" in order[:order.index("forecast")]


def test_an_undo_while_a_page_connects_reaches_it(live, monkeypatch):
    c, hub = live
    a = start(c, "a")
    cmd(c, a, "reading", probe="m", temp_f=160)
    wait(lambda: hub.find(a).prediction and not hub.slots[a].dirty and not hub.slots[a].pushing)
    state, sl, first = hub.state, hub.slots[a], []

    def undone_meanwhile(include_readings=True, cook_id=None):
        st = state(include_readings, cook_id)
        if not first:                              # the page's own State: made, not sent yet
            first.append(1)
            sl.session.undo()
            wait(lambda: not sl.resend and not sl.resending)   # the undo's snapshot has gone out, without this page
        return st
    monkeypatch.setattr(hub, "state", undone_meanwhile)
    with page(c, a) as ws:
        s = Screen(ws)
        assert s.temps == [160]
        s.until(is_snapshot)
        assert s.temps == []


def test_a_snapshot_that_fails_is_sent_with_the_next_state(live, monkeypatch):
    c, hub = live
    a = start(c, "a")
    with page(c, a) as ws:
        s = Screen(ws)
        cmd(c, a, "reading", probe="m", temp_f=160)
        s.until(lambda m: m["type"] == "readings")
        state, failed = hub.state, []

        def fails_once(include_readings=True, cook_id=None):
            if include_readings and not failed:
                failed.append(1)
                raise RuntimeError("no")
            return state(include_readings, cook_id)
        monkeypatch.setattr(hub, "state", fails_once)
        cmd(c, a, "undo")
        s.until(is_snapshot)                       # the forecast still ran, and its push carries the readings
        assert failed and s.temps == []


def test_readings_go_on_as_before_without_an_undo(live):
    c, hub = live
    a = start(c, "a")
    with page(c, a) as ws:
        s = Screen(ws)
        for i in range(3):
            radio(hub, a, 50 + i)
        end = hub.find(a).now() + timedelta(seconds=20)
        while len(s.temps) < 3:
            s.take()
            assert hub.find(a).now() < end
        assert s.temps == [50, 51, 52] and s.kinds.count("snapshot") == 1
