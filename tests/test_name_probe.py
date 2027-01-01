"""Setting up probes on the Probes page (#114): the radio starts with an empty list, and a heard probe gets a name."""
import json
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from roastcmd import radio as radio_mod
from roastcmd.ingest import rtl433
from roastcmd.ingest.rtl433 import ProbeMap, RelinkProposal
from roastcmd.radio import RadioError, RadioService, clean_name
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore
from tests.test_multi_cook import cmd
from tests.test_shared_radio import KEY, LOIN, RIB, SIX, H, radio_hub, start

EMPTY = {"version": 1, "probes": []}
TP12, TP11 = "Thermopro-TP12", "Thermopro-TP11"
CENTER = {"model": TP12, "device_id": "201", "probe": 1, "confirm": True, "name": "Center", "role": "meat"}


def packet(model, dev, *temps_c):
    keys = ["temperature_C"] if model == TP11 else ["temperature_1_C", "temperature_2_C"]
    return json.dumps({"model": model, "id": dev, **dict(zip(keys, temps_c))})


def heard(hub, model, dev, *temps_c, ago_s=0.0):
    hub.radio._heard(packet(model, dev, *temps_c), datetime.now().astimezone() - timedelta(seconds=ago_s), None)


def saved(hub):
    return json.loads(open(hub.radio.probes_path, encoding="utf-8").read())["probes"]


@pytest.fixture
def fresh(tmp_path):
    """A server with an empty probe list that hears a TP12 and a TP11 nobody has named."""
    hub = radio_hub(tmp_path, EMPTY)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        heard(hub, TP12, 201, 21.0, 4.0)
        heard(hub, TP11, 777, 100.0)
        yield c, hub


@pytest.fixture
def six(tmp_path):
    """The six named probes of two ovens, and a TP12 with id 201 that is not in the list."""
    hub = radio_hub(tmp_path, SIX)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        heard(hub, TP12, 201, 21.0, 4.0)
        yield c, hub


def name(c, body=CENTER, **change):
    body = {k: v for k, v in {**body, **change}.items() if v is not None}
    return c.post("/api/radio/name", json=body, headers=H)


def existing(pid, **change):
    return {**CENTER, "name": None, "role": None, "probe_id": pid, **change}


def device(c, dev, headers=H):
    return next(d for d in c.get("/api/radio/heard", headers=headers).json()["devices"] if d["device_id"] == dev)


# ---------------------------------------------------------------- an empty list
def test_the_radio_starts_with_an_empty_list_and_says_where_to_name_probes(fresh):
    c, hub = fresh
    assert hub.radio.running
    assert any("Name them on the Probes page" in n["text"] for n in hub._notices)
    assert device(c, "201")["unnamed"] == [
        {"probe": 1, "temp_f": 69.8, "read_at": device(c, "201")["last_heard"]},
        {"probe": 2, "temp_f": 39.2, "read_at": device(c, "201")["last_heard"]}]


def test_a_missing_list_is_a_new_setup_only_for_the_default_path(tmp_path):
    path = tmp_path / "none.json"
    with pytest.raises(RadioError, match="there is no such file"):
        RadioService("x", str(path)).load_map()
    assert len(RadioService("x", str(path), new_ok=True).load_map()) == 0
    assert not path.exists()


@pytest.mark.parametrize("text, says", [("{", "can't load probe map"), ("{}", 'no "probes" list'), ("[]", "JSON object"), ("", "can't load")])
def test_a_damaged_list_is_still_an_error(tmp_path, text, says):
    path = tmp_path / "probes.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(RadioError, match=says):
        RadioService("x", str(path), new_ok=True).load_map()


def test_an_empty_list_is_read_again_until_the_radio_runs(tmp_path):
    path = tmp_path / "probes.json"
    r = RadioService("x", str(path), new_ok=True)
    assert r.roles() == {}
    path.write_text(json.dumps(SIX), encoding="utf-8")   # discover ran meanwhile
    assert len(r.roles()) == 6


# ---------------------------------------------------------------- the path of the list is for the server log only (#627)
def _empty(p):
    p.write_text(json.dumps(EMPTY), encoding="utf-8")


def _damaged(p):
    p.write_text("{", encoding="utf-8")


@pytest.mark.parametrize("make, says", [
    (_empty, "No probes are set up yet. Name them on the Probes page."),
    (lambda p: None, "the probe list is missing"),
    (_damaged, "the probe list can't be read: Expecting property name"),
    (lambda p: p.mkdir(), "the probe list can't be read: "),   # the system's own error text holds the path
], ids=["empty", "missing", "damaged", "not-readable"])
def test_the_path_of_the_list_is_in_the_log_and_not_shown_without_a_key(tmp_path, monkeypatch, caplog, make, says):
    monkeypatch.chdir(tmp_path)
    hub = radio_hub(tmp_path)
    (tmp_path / "probes.json").unlink()
    make(tmp_path / "private-list.json")
    hub.radio.probes_path = "private-list.json"   # a relative path, like the default: the log has it in full
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()   # by now the start-up notices have gone out
            for _ in range(100):
                kept = c.get("/api/notices").json()["app"]
                if kept:
                    break
                time.sleep(0.05)
        heard_ = c.get("/api/radio/heard").json()
        seen = json.dumps([kept, heard_, c.get("/api/state").json(), c.get("/api/overview").json()])
    assert any(says in n["text"] for n in kept)
    assert heard_["full"] is False
    if make is _empty:
        assert heard_["summary"]["start_error"] is None
    else:
        assert says in heard_["summary"]["start_error"]
    assert "private-list" not in seen and tmp_path.name not in seen
    assert str((tmp_path / "private-list.json").resolve()) in caplog.text


def test_another_failure_to_start_shows_no_path_either(tmp_path, monkeypatch, caplog):
    hub = radio_hub(tmp_path)

    def refused(*_a, **_k):
        raise PermissionError(13, "Permission denied", str(tmp_path / "radio"))
    monkeypatch.setattr(RadioService, "start", refused)
    hub.start_radio()
    text, = [n["text"] for n in hub._notices]
    assert text == "radio: it did not start. The server log says why."
    assert "Permission denied" in caplog.text


def test_the_command_line_still_names_the_file(tmp_path):
    path = tmp_path / "none.json"
    with pytest.raises(RadioError) as e:
        RadioService("x", str(path)).load_map()
    assert str(path) in str(e.value) and str(path) not in e.value.shown


def test_listen_runs_with_an_empty_list(tmp_path, capsys):
    (tmp_path / "p.json").write_text(json.dumps(EMPTY), encoding="utf-8")
    (tmp_path / "in.jsonl").write_text(packet(TP12, 201, 21.0, 4.0) + "\n", encoding="utf-8")
    assert rtl433.main(["listen", "--map", str(tmp_path / "p.json"), "--input", str(tmp_path / "in.jsonl")]) == 0
    out = capsys.readouterr()
    assert out.out == "" and "no probes yet" in out.err


# ---------------------------------------------------------------- naming
def test_a_new_name_is_saved_and_read_at_once(tmp_path):
    """With a stand-in rtl_433 that keeps sending: the first reading comes without a restart."""
    code = f"import time\nwhile True:\n    print({packet(TP12, 201, 21.0, 4.0)!r}, flush=True); time.sleep(0.1)"
    hub = radio_hub(tmp_path, EMPTY, [sys.executable, "-c", code])
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        def wait(ok):
            end = time.monotonic() + 15
            while not ok() and time.monotonic() < end:
                time.sleep(0.05)
            assert ok()
        wait(lambda: c.get("/api/radio/heard", headers=H).json()["devices"])
        r = name(c)
        assert r.status_code == 200 and r.json()["probe_id"] == "tp08s-1"
        assert r.json()["message"] == "Center now reads probe 1 of id 201."
        wait(lambda: "tp08s-1" in hub.radio_last)
        assert hub.radio_last["tp08s-1"].temp_f == pytest.approx(69.8)
        d = device(c, "201")
        assert d["ours"] and [p["label"] for p in d["probes"]] == ["Center"] and [p["probe"] for p in d["unnamed"]] == [2]
    assert saved(hub) == [{"model": TP12, "id": 201, "channel": None, "probe": 1, "probe_id": "tp08s-1", "role": "meat", "label": "Center"}]
    assert ProbeMap.load(hub.radio.probes_path).assignments[0].id == "201"


def test_the_two_probes_of_one_transmitter_can_be_meat_and_air(fresh):
    c, hub = fresh
    assert name(c).status_code == 200
    r = name(c, probe=2, name="Oven", role="ambient")
    assert r.status_code == 200
    assert hub.radio.roles() == {"tp08s-1": "meat", "tp08s-2": "ambient"}
    # and a cook can take the new probes without a restart
    assert start(c, RIB, probes=["tp08s-1", "tp08s-2"])


def test_an_existing_name_moves_with_its_label_and_role(six):
    c, hub = six
    r = name(c, existing("rib-1"))
    assert r.status_code == 200 and "rib center now reads probe 1 of id 201" in r.json()["message"]
    entry = next(p for p in saved(hub) if p["probe_id"] == "rib-1")
    assert (entry["id"], entry["probe"], entry["label"], entry["role"]) == (201, 1, "rib center", "meat")
    assert len(saved(hub)) == 6
    assert [p["probe_id"] for p in device(c, "201")["probes"]] == ["rib-1"]


def refused(c, hub, status, says, body=CENTER, **change):
    before = (saved(hub), hub.radio.roles())
    r = name(c, body, **change)
    assert (r.status_code, r.json()["ok"]) == (status, False), r.json()
    assert says in r.json()["message"], r.json()
    assert (saved(hub), hub.radio.roles()) == before


@pytest.mark.parametrize("status, says, change", [
    (400, "Confirm", {"confirm": None}), (400, "Confirm", {"confirm": "yes"}),
    (400, "not a supported model", {"model": "Acurite-Tower"}),
    (400, "no probe 3", {"probe": 3}), (400, "no probe 0", {"probe": 0}), (400, "required", {"probe": True}),
    (400, "required", {"device_id": 201}), (400, "role must be", {"role": "oven"}), (400, "role must be", {"role": None}),
    (400, "new name or", {"name": None}), (400, "Type a name", {"name": "  "}), (400, "40 characters", {"name": "x" * 41}),
    (400, "plain punctuation", {"name": "a\u202eb"}), (400, "not both", {"probe_id": "rib-1"}),
    (409, "gone quiet", {"device_id": "999"}), (409, "already used", {"name": "RIB  center"}), (409, "already used", {"name": "loin-1"}),
])
def test_a_bad_request_changes_nothing(six, status, says, change):
    refused(*six, status, says, **change)


def test_only_the_control_link_may_name_or_see_the_unnamed(fresh):
    c, hub = fresh
    assert c.post("/api/radio/name", json=CENTER).status_code == 403
    assert saved(hub) == []
    assert name(c).status_code == 200
    d = device(c, "201", headers={})
    assert d["unnamed"] == []


def test_a_jack_with_a_name_keeps_it(fresh):
    c, hub = fresh
    assert name(c).status_code == 200
    refused(c, hub, 409, "already named Center", name="Other")


def test_a_transmitter_that_went_quiet_or_lost_its_probe_is_refused(fresh):
    c, hub = fresh
    heard(hub, TP12, 300, 20.0, 20.0, ago_s=200)
    refused(c, hub, 409, "gone quiet", device_id="300")
    heard(hub, TP12, 201, None)
    hub.radio._heard(json.dumps({"model": TP12, "id": 201, "temperature_1_C": 1300.0, "temperature_2_C": 4.0}),
                     datetime.now().astimezone(), None)
    refused(c, hub, 409, "unplugged")


def test_a_probe_in_a_cook_is_refused_until_the_cook_lets_go(six):
    c, hub = six
    cid = start(c, LOIN, probes=["loin-1", "air-b"])
    refused(c, hub, 409, "Remove it from that cook first", existing("loin-1"))
    refused(c, hub, 409, "Remove it from that cook first", existing("air-b"))
    assert c.post("/api/probes/assign", json={"probe_id": "loin-1", "cook_id": cid, "action": "remove"}, headers=H).status_code == 200
    assert name(c, existing("loin-1")).status_code == 200


def test_a_new_name_never_takes_the_id_of_a_probe_a_cook_holds(tmp_path):
    hub = radio_hub(tmp_path, SIX)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        cid = start(c, LOIN, probes=["loin-1"])
        hub.assignments.set("tp08s-1", cid, True, hub.now())   # its entry was taken out of the file since
        heard(hub, TP12, 201, 21.0, 4.0)
        heard(hub, TP12, 57, 20.0, 20.0)   # the cook's own is on the air
        assert name(c).json()["probe_id"] == "tp08s-2"


@pytest.mark.parametrize("body", [CENTER, existing("rib-1", device_id="202")])
def test_an_open_battery_question_comes_first(six, body):
    """The question asks whether id 201 is id 56 (rib-1 and rib-2) with new batteries."""
    c, hub = six
    heard(hub, TP12, 202, 21.0, 4.0)
    rl = hub.radio.relinker
    rl.proposals[(TP12, "201")] = RelinkProposal(TP12, "56", "201", {"probe_ids": ["rib-1", "rib-2"], "new_f": {}, "last_f": {}, "silent_s": 700}, deque())
    refused(c, hub, 409, "Answer the question about id 201", body)
    assert len(rl.pending()) == 1
    answer = {"model": TP12, "old_id": "56", "new_id": "201", "accept": False}
    assert c.post("/api/radio/relink", json=answer, headers=H).status_code == 200
    assert name(c, body).status_code == 200


def test_an_old_id_that_comes_back_does_not_take_a_probe_named_by_hand(six):
    c, hub = six
    rl = hub.radio.relinker
    rl.aliases[(TP12, "44")] = frozenset({"rib-1", "rib-2"})
    assert name(c, existing("rib-1")).status_code == 200
    assert rl.aliases == {(TP12, "44"): frozenset({"rib-2"})}
    rl.consider(rtl433.parse_message(packet(TP12, 44, 20.0, 20.0)), hub.now())
    ids = {a.probe_id: a.id for a in hub.radio.probe_map.assignments}
    assert (ids["rib-1"], ids["rib-2"]) == ("201", "44")


# ---------------------------------------------------------------- the file
def test_a_file_changed_by_hand_is_not_overwritten(fresh):
    c, hub = fresh
    with open(hub.radio.probes_path, "w", encoding="utf-8") as f:
        json.dump(SIX, f)
    r = name(c)
    assert r.status_code == 409 and "has changed since the radio started" in r.json()["message"]
    assert len(saved(hub)) == 6 and hub.radio.roles() == {}
    with open(hub.radio.probes_path, "w", encoding="utf-8") as f:
        f.write("{")
    r = name(c)
    assert r.status_code == 409 and "can't be read" in r.json()["message"]
    assert open(hub.radio.probes_path, encoding="utf-8").read() == "{"


def test_a_failed_save_changes_nothing(fresh, monkeypatch):
    c, hub = fresh

    def full(*_):
        raise OSError("disk full")
    monkeypatch.setattr("roastcmd.store._write_whole", full)
    refused(c, hub, 409, "disk full")


def test_the_save_waits_for_a_file_another_program_has_open(fresh):
    c, hub = fresh
    f = open(hub.radio.probes_path, encoding="utf-8")   # on Windows this blocks the replace until it is closed
    threading.Timer(0.06, f.close).start()
    assert name(c).status_code == 200
    assert len(saved(hub)) == 1


def test_two_people_naming_the_same_probe_get_one_name(fresh):
    c, hub = fresh
    got = []

    def go(n):
        try:
            got.append(hub.name_probe({**CENTER, "name": n})[0])
        except radio_mod.NameRefused as e:
            got.append(str(e))
    ts = [threading.Thread(target=go, args=(n,)) for n in ("One", "Two")]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert len(saved(hub)) == 1 and sum("already named" in g for g in got) == 1


def test_naming_without_a_radio_says_so(tmp_path):
    hub = Hub(CookStore(tmp_path / "cooks"), key=KEY)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        assert name(c).status_code == 404


def test_the_temperatures_kept_for_naming_are_bounded(fresh):
    _, hub = fresh
    for i in range(radio_mod.MAX_JACKS_KEPT + 20):
        heard(hub, TP11, 1000 + i, 20.0)
    assert len(hub.radio._jacks) == radio_mod.MAX_JACKS_KEPT


def test_a_name_is_one_clean_line():
    assert clean_name("  Rib \n center ") == "Rib center"


# ---------------------------------------------------------------- a new id that may be a running cook's transmitter
@pytest.mark.parametrize("body", [{**CENTER, "probe": 2}, existing("rib-2", probe=2), existing("loin-1", probe=2)])
@pytest.mark.parametrize("old_heard", [True, False])
def test_a_new_id_is_not_named_while_it_may_be_a_running_cooks_transmitter(tmp_path, body, old_heard):
    hub = radio_hub(tmp_path, SIX)
    with TestClient(create_app(hub, web_dir=tmp_path / "web")) as c:
        cid = start(c, RIB, probes=["rib-1"])
        if old_heard:
            heard(hub, TP12, 56, 20.0, 20.0, ago_s=60)
        heard(hub, TP12, 201, 21.0, 4.0)
        r = name(c, body)
        assert r.status_code == 409 and "new batteries" in r.json()["message"], r.json()
        assert not hub.radio.is_ours("rtl_433", TP12, "201")   # so it can still be asked about
        c.post("/api/probes/assign", json={"probe_id": "rib-1", "cook_id": cid, "action": "remove"}, headers=H)
        assert name(c, body).status_code == 200


def test_a_new_id_is_named_when_the_cooks_transmitter_was_heard_after_it(six):
    c, hub = six
    start(c, RIB, probes=["rib-1"])
    heard(hub, TP12, 56, 20.0, 20.0)
    assert name(c).status_code == 200


def test_a_done_cook_does_not_hold_a_name(six):
    c, hub = six
    cid = start(c, RIB, probes=["rib-1"])
    refused(c, hub, 409, "is in", existing("rib-1"))
    assert cmd(c, cid, "in").json()["ok"] and cmd(c, cid, "done").json()["ok"]
    assert name(c, existing("rib-1")).status_code == 200


def test_the_terminal_cook_says_where_to_name_probes_when_the_list_is_empty(tmp_path, capsys):
    from roastcmd.cli import Session
    f = tmp_path / "probes.json"
    f.write_text(json.dumps(EMPTY), encoding="utf-8")
    s = Session.__new__(Session)
    s.core = SimpleNamespace(store=CookStore(tmp_path / "cooks"))
    assert s.start_radio(sys.executable, str(f), 5.0) is False
    assert "Probes page" in capsys.readouterr().out
