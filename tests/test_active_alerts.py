"""One list of the alerts that still hold, in State and in the `alerts` message (#561, part 2)."""
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from roastcmd.models import Phase, ProbeRole, Reading
from roastcmd.server.app import Hub, create_app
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


def texts(hub, cid):
    return [a["text"] for a in hub.state(cook_id=cid)["alerts"]]


def next_list(ws, cook, want):
    """The cook's next list of alerts with these texts, and what came before it."""
    before = []
    while True:
        m = ws.receive_json()
        if m["type"] == "alerts" and m["cook_id"] == cook and [a["text"] for a in m["alerts"]] == want:
            return m, before
        before.append(m)


def test_only_an_alert_with_an_end_is_on_the_list(live):
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.notice("Only news")
    s.notice("Said once", "warn", about=("once", ""))
    s.notice("No end known", "warn")
    hub.notice("command failed", "warn", a, about=("once", ""))
    assert texts(hub, a) == []
    s.notice("Oven ready", "warn", about=("phase", "setup"))
    (n,) = hub.state(cook_id=a)["alerts"]
    assert n["id"].startswith(f"{a}/n") and (n["level"], n["cook_id"]) == ("warn", a) and n["cook_name"] and 0 <= n["age_s"] < 30
    assert not {"about", "at"} & set(n)


def test_what_ended_leaves_the_list(live):
    c, hub = live
    a = start(c)
    s, now = hub.find(a), hub.now()
    s.check_steps = lambda *x, **k: None                                  # this test says which steps are up
    s.expect_probes({"rib-1": "meat"}, {}, now - timedelta(minutes=30))
    s.check_probes()
    s.steps_up |= {"first-reading"}
    s.notice("Enter a reading", "warn", step_alert="first-reading")
    s.notice("Oven ready", "warn", about=("phase", "setup"))
    s.no_readings_up = True
    s.notice("No meat reading", "warn", about=("noreading", ""))
    s.notice("Moved", "warn", moved_probe="rib-1", moved_at=now)           # not in doubt: already settled
    quiet = texts(hub, a)[0]
    assert quiet.startswith("Check probe 1") and texts(hub, a) == [quiet, "Enter a reading", "Oven ready", "No meat reading"]
    s.ingest_reading(Reading(now, "rib-1", ProbeRole.MEAT, 60.0, "rtl_433"))
    assert texts(hub, a) == ["Enter a reading", "Oven ready", "No meat reading"]
    s.no_readings_up = False                                              # no message ever said that this one was over
    assert texts(hub, a) == ["Enter a reading", "Oven ready"]
    s.end_notices("phase", "setup")
    s.steps_up -= {"first-reading"}
    assert texts(hub, a) == []


def test_a_warning_still_ends_after_its_banner_is_forgotten(live):
    """`notice_about` is dropped after 15 min; the list keeps its own."""
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.notice("Check probe 1", "warn", about=("quiet", "rib-1"))
    s.notice_about.clear()
    s.end_notices("quiet", "rib-1")
    assert texts(hub, a) == []


def test_a_quiet_probe_is_off_the_list_once_it_is_read_or_the_cook_is_done(live):
    c, hub = live
    a = start(c)
    s, now = hub.find(a), hub.now()
    s.notice("Check probe 1", "warn", about=("quiet", "rib-1"))             # a reading came between the check and its warning
    assert texts(hub, a) == []
    s.add_event(Phase.LOW_ROAST, now - timedelta(hours=3), 250.0)
    s.expect_probes({"rib-1": "meat"}, {}, now - timedelta(minutes=30))
    s.check_probes()
    assert any(x.startswith("Check probe 1") for x in texts(hub, a))
    s.add_event(Phase.DONE, now, None)                                    # unplugged to serve; beef has no safe temperature to wait for
    s.predict()
    assert texts(hub, a) == []


def test_a_repeated_pull_alarm_is_on_the_list_once(live):
    c, hub = live
    a = start(c)
    s, now = hub.find(a), hub.now()
    s.add_event(Phase.LOW_ROAST, now - timedelta(hours=3), 250.0)
    s.ingest_reading(Reading(now, "rib-1", ProbeRole.MEAT, 140.0, "sim"))
    s.predict()
    alarms = [n for n in hub.state(cook_id=a)["alerts"] if n.get("pull_alarm")]
    assert len(alarms) == 1 and alarms[0]["level"] == "alarm" and not alarms[0].get("silenced")
    alarm = alarms[0]["pull_alarm"]
    s.notice("Again", "alarm", pull_alarm=alarm)
    assert [n["text"] for n in hub.state(cook_id=a)["alerts"] if n.get("pull_alarm")] == ["Again"]
    hub.silence({"pull_alarm": alarm}, a)
    held = [n for n in hub.state(cook_id=a)["alerts"] if n.get("pull_alarm")]
    assert len(held) == 1 and held[0]["silenced"] is True                 # heard, not answered
    s.phase_change(Phase.REST, now, None)
    s.predict()
    assert not [n for n in hub.state(cook_id=a)["alerts"] if n.get("pull_alarm")]


def test_silencing_names_one_alert(live):
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.check_steps = lambda *x, **k: None
    s.steps_up |= {"sear-out", "sear-in"}
    for k in ("sear-in", "sear-out"):
        s.notice(k, "alarm", step_alert=k)
    _, out = hub.state(cook_id=a)["alerts"]
    hub.silence({"id": out["id"], "t": "2020-01-01T00:00:00+00:00"}, a)    # an old one with the same id
    assert not any(n.get("silenced") for n in hub.state(cook_id=a)["alerts"])
    hub.silence({"id": out["id"], "t": out["t"]}, a)
    assert [bool(n.get("silenced")) for n in hub.state(cook_id=a)["alerts"]] == [False, True]


def test_every_page_gets_every_cooks_list_when_it_changes(live):
    c, hub = live
    a, b = start(c), start(c, "other")
    s = hub.find(b)
    with c.websocket_connect(f"/ws?cook={a}") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        first, _ = next_list(ws, b, [])                                  # where the other cook stands, when the page connects
        s.notice("Oven ready", "warn", about=("phase", "setup"))
        up, before = next_list(ws, b, ["Oven ready"])
        notice, = [m for m in before if m.get("text") == "Oven ready"]   # the notice first: it has the sound
        assert notice["alerts_rev"] <= up["alerts_rev"] and first["alerts_rev"] < up["alerts_rev"]
        s.end_notices("phase", "setup")
        assert next_list(ws, b, [])[0]["alerts_rev"] > up["alerts_rev"]


def test_an_alert_is_pending_until_its_notice_has_gone_out(tmp_path):
    """So that a page does not show an alarm without sound a moment before the notice that has the sound."""
    hub = Hub(CookStore(tmp_path), mode="live", key=KEY)                   # no push loop here: the test says when it ticks
    a = hub.new_cook(RIB)
    s = hub.find(a)
    s.notice("Oven ready", "warn", about=("phase", "setup"))
    assert hub.state(cook_id=a)["alerts"][0]["pending"] is True
    with hub._mx:
        sl, notices, hub._notices = hub.slots[a], hub._notices, []
    assert [n["text"] for n in notices] == ["Oven ready"]
    hub._notices = notices
    hub._predict_due = lambda sl: False
    sl.pushing = True                                                     # no State push: there is no event loop
    hub._tick()
    assert "pending" not in hub.state(cook_id=a)["alerts"][0]
    s.end_notices("phase", "setup")
    hub._tick()
    assert hub.state(cook_id=a)["alerts"] == [] and not sl.told
    hub.shutdown()


def test_the_list_goes_on_after_a_restart(live):
    """A step that is up is not raised again after a restart, so its words come from the kept alerts."""
    c, hub = live
    a = start(c)
    s, now = hub.find(a), hub.now()
    s.add_event(Phase.LOW_ROAST, now - timedelta(hours=4), 250.0)
    s.add_event(Phase.REST, now - timedelta(minutes=60), None)
    s.add_event(Phase.SEAR, now - timedelta(minutes=20), 500.0)
    s.check_steps()
    (was,) = [n for n in hub.state(cook_id=a)["alerts"] if n.get("step_alert") == "sear-out"]
    end = time.monotonic() + 5
    while hub._notices:
        assert time.monotonic() < end
        time.sleep(0.02)
    time.sleep(0.05)
    assert hub._notice_writer.flush()
    hub.close(a)
    hub.resume_cook(a)
    st = hub.state(cook_id=a)
    (now_,) = [n for n in st["alerts"] if n.get("step_alert")]
    assert {k: now_[k] for k in ("id", "t", "text", "level")} == {k: was[k] for k in ("id", "t", "text", "level")}
    assert st["alerts_rev"] > was["alerts_rev"]                            # a page tells the new list from the old one
    hub.find(a).add_event(Phase.DONE, hub.now(), None)
    hub.find(a).check_steps()
    assert hub.state(cook_id=a)["alerts"] == []


@pytest.mark.parametrize("wrong", [{"t": "2020-01-01T00:00:00+00:00"}, {"t": "not a time"}, {"t": None}, {"id": "n999"}])
def test_a_silence_that_matches_no_alert_silences_nothing(live, wrong):
    """The id and the time must both match. The list and its number stay as they were, so no page is told of a change."""
    c, hub = live
    a = start(c)
    s = hub.find(a)
    s.check_steps = lambda *x, **k: None
    s.steps_up |= {"sear-out"}
    s.notice("Sear time is up.", "alarm", step_alert="sear-out")
    was = s.active
    (n,) = was[1]
    right = {"id": n["id"], "t": n["t"].isoformat()}
    s.hush_alert(**{"nid" if k == "id" else k: v for k, v in {**right, **wrong}.items()}, pull_alarm=None)
    assert s.active is was and not n.get("silenced")
    s.hush_alert(right["id"], right["t"], None)
    assert s.active[1][0]["silenced"] is True and s.active[0] == was[0] + 1


def test_a_silence_is_forgotten_by_a_restart_and_works_again_after_it(live):
    """A choice made in #695: silences are not kept, so a step alarm that still holds is back on the list, not silenced. Its time
    then comes from the kept alerts, and a silence must still match it."""
    c, hub = live
    a = start(c)
    s, now = hub.find(a), hub.now()
    s.add_event(Phase.LOW_ROAST, now - timedelta(hours=4), 250.0)
    s.add_event(Phase.REST, now - timedelta(minutes=60), None)
    s.add_event(Phase.SEAR, now - timedelta(minutes=20), 500.0)
    s.check_steps()
    end = time.monotonic() + 5
    while hub._notices:
        assert time.monotonic() < end
        time.sleep(0.02)
    time.sleep(0.05)
    assert hub._notice_writer.flush()

    def out():
        (n,) = [n for n in hub.state(cook_id=a)["alerts"] if n.get("step_alert") == "sear-out"]
        return n
    was = out()
    hub.silence({"id": was["id"], "t": was["t"]}, a)
    assert out()["silenced"] is True
    hub.close(a)
    hub.resume_cook(a)
    back = out()
    assert (back["id"], back["t"]) == (was["id"], was["t"]) and not back.get("silenced")
    hub.silence({"id": back["id"], "t": back["t"]}, a)
    assert out()["silenced"] is True
