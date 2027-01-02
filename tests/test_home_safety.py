"""What Home's cards say about food safety and silent probes: the overview's `check_f`, `unsafe_note` and `silent_meat` (#725, #728)."""
import json
import sys
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_shared_radio import H, KEY, SIX

from roastcmd.models import ProbeRole, Reading
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore

CUTS = {"chicken": ("roast-chicken", 165), "pork": ("pork-loin", 145), "beef": ("top-loin-low-slow", None)}


@pytest.fixture
def live(tmp_path):
    probes = tmp_path / "probes.json"
    probes.write_text(json.dumps(SIX), encoding="utf-8")
    # a radio that hears nothing: every reading is handed in below
    radio = {"exe": sys.executable, "probes": str(probes), "args": ["-c", "import time; time.sleep(600)"], "max_restarts": 0}
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY, radio=radio)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        yield c, hub


def start(c, hub, cut, probes=("rib-1", "rib-2"), label="cook"):
    """A cook that went in 100 min ago."""
    now = hub.now()
    r = c.post("/api/cook", headers=H, json={"roast": {"weight_lb": 4.5, "length_in": 9, "girth_in": 15, "start_temp_f": 40}, "label": label, "probes": list(probes),
                                             "plan": {"profile": CUTS[cut][0], "dinner_time": (now + timedelta(hours=1)).isoformat()}}).json()
    assert r["ok"], r
    mark(c, hub, r["cook_id"], "in", 100)
    return r["cook_id"]


def mark(c, hub, cid, cmd, ago=0.0):
    r = c.post(f"/api/cooks/{cid}/command", json={"cmd": cmd, "args": {}, "t": (hub.now() - timedelta(minutes=ago)).isoformat()}, headers=H).json()
    assert r["ok"], r


def hear(hub, cid, pid, *readings):
    """(minutes ago, temp) from a radio probe."""
    for ago, f in readings:
        hub.find(cid).ingest_reading(Reading(hub.now() - timedelta(minutes=ago), pid, ProbeRole.MEAT, f, "rtl_433"))


def card(c, cid, headers=H):
    return next(x for x in c.get("/api/overview", headers=headers).json()["cooks"] if x["cook_id"] == cid)


def settled(c, hub, cid, phase):
    """The card once a forecast for this phase is in."""
    end = time.monotonic() + 30
    while True:
        p = hub.find(cid).prediction
        if p and p.fitted_params.get("phase") == phase and not hub.slots[cid].predicting and not hub.slots[cid].predict_now:
            return card(c, cid)
        assert time.monotonic() < end, p
        time.sleep(0.05)


WARM = ((80, 66), (60, 90), (40, 110), (20, 130))


@pytest.mark.parametrize("cut,last,check", [("chicken", 158, 165), ("chicken", 170, None), ("pork", 140, 145), ("pork", 150, None), ("beef", 120, None)])
@pytest.mark.parametrize("phase", ["rest", "done"])
def test_a_cook_past_the_pull_asks_for_the_check_until_its_readings_reach_the_safe_temperature(live, cut, last, check, phase):
    c, hub = live
    cid = start(c, hub, cut)
    for pid in ("rib-1", "rib-2"):
        hear(hub, cid, pid, *WARM)
    assert card(c, cid)["check_f"] is None                    # before the pull there is nothing to carve
    mark(c, hub, cid, "pull", 5)
    assert card(c, cid)["check_f"] == CUTS[cut][1]            # no forecast since the pull yet
    for pid in ("rib-1", "rib-2"):
        hear(hub, cid, pid, (4, last), (0, last))
    if phase == "done":
        mark(c, hub, cid, "done")
    now = settled(c, hub, cid, phase)
    assert (now["check_f"], now["silent_meat"]) == (check, [])
    assert (now["unsafe_note"] or "").startswith("NOT SAFE YET") == (check is not None)
    viewer = card(c, cid, headers={})                         # view-only: the same
    assert all(viewer[k] == now[k] for k in ("check_f", "unsafe_note", "silent_meat"))


def test_no_reading_since_the_pull_is_not_safe(live):
    c, hub = live
    cid = start(c, hub, "chicken", probes=())
    mark(c, hub, cid, "pull", 5)
    mark(c, hub, cid, "done")
    now = settled(c, hub, cid, "done")
    assert now["check_f"] == 165 and "no reading since the pull" in now["unsafe_note"] and now["silent_meat"] == []


@pytest.mark.parametrize("silent", [("rib-2",), ("rib-1", "rib-2")])
def test_silent_meat_probes_are_named_with_their_last_reading(live, silent):
    c, hub = live
    cid = start(c, hub, "chicken")
    hear(hub, cid, "rib-1", (80, 66), (40, 110), (13, 158), *([] if "rib-1" in silent else [(0, 158)]))
    hear(hub, cid, "rib-2", (80, 60), (40, 90), (13, 110))
    for phase in ("low_roast", "rest", "done"):
        if phase != "low_roast":
            mark(c, hub, cid, {"rest": "pull", "done": "done"}[phase], {"rest": 1, "done": 0}[phase])
        now = card(c, cid)
        assert [(p["probe_id"], p["last_temp_f"]) for p in now["silent_meat"]] == [
            x for x in (("rib-1", 158), ("rib-2", 110)) if x[0] in silent], phase
        names = {p["probe_id"]: p["label"] for p in c.get(f"/api/cooks/{cid}/state").json()["probes"]}
        assert all(p["label"] == names[p["probe_id"]] and p["last_seen"] for p in now["silent_meat"])   # as the dashboard names it
        assert now["meat_f"] == (None if "rib-1" in silent else 158)
    assert settled(c, hub, cid, "done")["check_f"] == 165     # 158 F and a silent probe: not safe


def test_a_probe_that_went_silent_below_the_safe_temperature_keeps_the_check(live):
    c, hub = live
    cid = start(c, hub, "chicken")
    hear(hub, cid, "rib-1", *WARM)
    hear(hub, cid, "rib-2", (80, 60), (40, 90), (13, 110))
    mark(c, hub, cid, "pull", 5)
    hear(hub, cid, "rib-1", (4, 170), (0, 171))
    mark(c, hub, cid, "done")
    now = settled(c, hub, cid, "done")
    assert now["check_f"] == 165 and [p["probe_id"] for p in now["silent_meat"]] == ["rib-2"]


@pytest.mark.parametrize("cut,checks,note,spot", [
    ("chicken", [(2, 170)], None, "maybe"),                   # one check settles it, but does not say which spot it read
    ("chicken", [(2, 158)], "NOT SAFE YET", None), ("chicken", [], "NOT SAFE YET", None)])
def test_a_hand_check_that_settles_a_silent_probe_ends_its_line(live, cut, checks, note, spot):
    c, hub = live
    cid = start(c, hub, cut)
    hear(hub, cid, "rib-1", (80, 66), (40, 120), (13, 155), (4, 166), (0, 168))
    hear(hub, cid, "rib-2", (80, 60), (50, 90), (35, 110))
    assert [p["probe_id"] for p in card(c, cid)["silent_meat"]] == ["rib-2"]      # never dropped before the pull
    mark(c, hub, cid, "pull", 5)
    for ago, f in checks:
        hub.find(cid).ingest_reading(Reading(hub.now() - timedelta(minutes=ago), "manual-meat-1", ProbeRole.MEAT, f, "manual"))
    for phase in ("rest", "done"):
        if phase == "done":
            mark(c, hub, cid, "done")
        hub.find(cid).predict()
        now = settled(c, hub, cid, phase)
        assert (now["unsafe_note"] or "").startswith(note or "") and (now["check_f"] is None) == (note is None), now
        assert now["one_spot"] == spot and [p["probe_id"] for p in now["silent_meat"]] == (["rib-2"] if note else [])


def test_probes_that_go_silent_after_the_safe_temperature_are_not_named(live):
    c, hub = live
    cid = start(c, hub, "pork")
    for pid in ("rib-1", "rib-2"):
        hear(hub, cid, pid, *WARM, (13, 146), (8, 150))
    assert len(card(c, cid)["silent_meat"]) == 2              # before the pull they are
    mark(c, hub, cid, "pull", 10)
    now = settled(c, hub, cid, "rest")
    assert (now["check_f"], now["one_spot"], now["silent_meat"]) == (None, None, [])


@pytest.mark.parametrize("pulled_ago,named", [(5, 2), (95, 0)])
def test_beef_with_no_sear_names_a_silent_probe_until_its_rest_is_over(live, pulled_ago, named):
    c, hub = live
    cid = start(c, hub, "beef")
    hub.find(cid).eng.plan.sear_min = 0
    for pid in ("rib-1", "rib-2"):
        hear(hub, cid, pid, (98, 60), (96, 66))
    mark(c, hub, cid, "pull", pulled_ago)
    now = card(c, cid)
    assert (now["phase"], len(now["silent_meat"])) == ("rest", named)


def test_beef_marked_done_keeps_its_card_with_a_probe_out(live):
    c, hub = live
    cid = start(c, hub, "beef")
    hear(hub, cid, "rib-1", *WARM)
    hear(hub, cid, "rib-2", *WARM)
    assert len(card(c, cid)["silent_meat"]) == 2              # still in the oven: both are missed
    mark(c, hub, cid, "pull", 5)
    mark(c, hub, cid, "done")
    now = card(c, cid)
    assert (now["check_f"], now["unsafe_note"], now["silent_meat"]) == (None, None, [])


def test_a_restarted_done_cook_is_not_confirmed_until_its_forecast(live, monkeypatch):
    c, hub = live
    cid = start(c, hub, "pork", probes=())
    for ago, f in (*WARM, (4, 150)):
        hub.find(cid).ingest_reading(Reading(hub.now() - timedelta(minutes=ago), "m", ProbeRole.MEAT, f, "manual"))
    mark(c, hub, cid, "pull", 5)
    mark(c, hub, cid, "done")
    assert settled(c, hub, cid, "done")["check_f"] is None
    due = hub._predict_due
    monkeypatch.setattr(hub, "_predict_due", lambda sl: False)
    c.post(f"/api/cooks/{cid}/close", json={}, headers=H)
    c.post("/api/cook/resume", json={"cook_id": cid}, headers=H)
    assert hub.find(cid).prediction is None
    assert (card(c, cid)["status"], card(c, cid)["check_f"], card(c, cid)["silent_meat"]) == (None, 145, [])
    monkeypatch.setattr(hub, "_predict_due", due)
    assert settled(c, hub, cid, "done")["check_f"] is None


def test_each_cook_has_its_own_check(live):
    c, hub = live
    bird, beef = start(c, hub, "chicken", label="bird"), start(c, hub, "beef", ("loin-1", "loin-2"), "beef")
    for cid, pids in ((bird, ("rib-1", "rib-2")), (beef, ("loin-1", "loin-2"))):
        for pid in pids:
            hear(hub, cid, pid, *WARM, (0, 131))
        mark(c, hub, cid, "pull")
    assert (card(c, bird)["check_f"], card(c, beef)["check_f"]) == (165, None)


def test_the_sear_expects_silence_but_still_asks_for_the_check(live):
    c, hub = live
    cid = start(c, hub, "pork")
    hear(hub, cid, "rib-1", *WARM)
    hear(hub, cid, "rib-2", *WARM)
    mark(c, hub, cid, "pull", 10)
    mark(c, hub, cid, "sear", 1)
    assert (card(c, cid)["phase"], card(c, cid)["check_f"], card(c, cid)["silent_meat"]) == ("sear", 145, [])
