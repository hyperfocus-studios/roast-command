"""A log line cut short by a power cut costs only itself, and a damaged event is never skipped without a word (#650)."""
import json
from datetime import datetime, timedelta

import pytest
from starlette.testclient import TestClient

from roastcmd import cli
from roastcmd.archive import export_cook, import_cook
from roastcmd.debrief import debrief, list_cooks
from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.radio import ProbeAssignments
from roastcmd.server.app import Hub, create_app
from roastcmd.server.launch import unfinished_cooks
from roastcmd.session import CookSession
from roastcmd.store import CookStore
from roastcmd.words import CHECK_PHASE, skipped_events

T0 = datetime.now().astimezone().replace(microsecond=0) - timedelta(hours=2)
TORN = b'{"t": "2026-12-31T15:16:10-08:00", "phase": "low_ro'
NOT_JSON = [TORN, b"\0" * 40, b"\xff\xfe\x00bad", b'{"t": "2026-12-31T15:16:10-08:00", "phase": "rest", "note": "\xff"}', b"[" * 200_000]
IN = PhaseEvent(T0, Phase.LOW_ROAST, 225.0)
REST = PhaseEvent(T0 + timedelta(hours=1), Phase.REST)


def reading(minutes, temp_f=60.0):
    return Reading(T0 + timedelta(minutes=minutes), "p", ProbeRole.MEAT, temp_f, "manual")


@pytest.fixture
def cook(tmp_path):
    store = CookStore(tmp_path / "cooks")
    cid = store.create(Roast(9, 9, 19, ribs=4, start_temp_f=38), plan_for(), T0)
    store.append_event(cid, IN)
    store.append_reading(cid, reading(5))
    return store, cid, store.path(cid) / "events.jsonl"


def add(file, raw):
    with open(file, "ab") as f:
        f.write(raw)


def notices(hub):
    return [n["text"] for n in hub._notices if n["type"] == "notice" and n["level"] == "warn"]


def test_what_follows_a_half_written_line_is_kept(cook):
    store, cid, file = cook
    for name in ("events.jsonl", "readings.jsonl", "predictions.jsonl"):
        add(store.path(cid) / name, TORN)
    store.append_event(cid, REST)
    store.append_reading(cid, reading(61, 121.0))
    store.append_prediction(cid, store.load_engine(cid).predict(T0 + timedelta(minutes=62)))
    _, _, readings, events = store.load(cid)
    assert events == [IN, REST] and [r.temp_f for r in readings] == [60.0, 121.0]
    assert len(store.load_predictions(cid)) == 1
    assert [b.raw for b in store.bad_events(cid)] == [b.raw for b in store.bad_readings(cid)] == [TORN]


@pytest.mark.parametrize("before, lines", [(b"", 1), (b'{"a": 1}', 2), (b'{"a": 1}\n', 2), (b'{"a": 1}\r\n', 2), (None, 1)])
def test_an_append_adds_a_line_break_only_where_one_is_missing(cook, before, lines):
    store, cid, file = cook
    file.unlink() if before is None else file.write_bytes(before)
    store.append_event(cid, REST)
    data = file.read_bytes()
    assert data.startswith(before or b"") and len(data.splitlines()) == lines and data.endswith(b"}\n")
    assert store.bad_events(cid) == []


def test_a_probe_assignment_after_a_half_written_line_is_kept(tmp_path):
    p = tmp_path / "radio" / "assignments.jsonl"
    ProbeAssignments(p).set("air-a", "x", True, T0)
    add(p, b'{"t": "2026-12-24T15:00')
    ProbeAssignments(p).set("air-a", "y", True, T0)
    ProbeAssignments(p).choose("z", ["rib-1"], T0)
    again = ProbeAssignments(p)
    assert again.holders("air-a") == ["x", "y"] and again.ever_assigned("z")


@pytest.mark.parametrize("raw", NOT_JSON, ids=lambda b: repr(b[:60]))
def test_a_line_that_is_not_json_is_skipped_and_listed(cook, raw):
    store, cid, file = cook
    add(file, b"\n" + raw + b"\n")
    store.append_event(cid, REST)
    assert store.load(cid)[3] == [IN, REST]
    (bad,) = store.bad_events(cid)
    assert bad.line == 3 and bad.raw == raw and bad.why


def test_undo_keeps_the_damaged_line(cook):
    store, cid, file = cook
    add(file, NOT_JSON[2])
    s = CookSession(store, cid, store.load_engine(cid))
    s.add_event(Phase.REST, REST.t)
    bad = store.bad_events(cid)
    s.undo()
    assert store.load(cid)[3] == [IN]
    assert store.bad_events(cid) == bad and [b.raw for b in bad] == [NOT_JSON[2]]


@pytest.mark.parametrize("raw", NOT_JSON, ids=lambda b: repr(b[:60]))
def test_export_and_import_hold_the_same_events(cook, tmp_path, raw):
    store, cid, file = cook
    add(file, raw)
    store.append_event(cid, REST)
    other = CookStore(tmp_path / "other")
    new = import_cook(other, export_cook(store, cid)).cook_id
    assert other.load(new)[3] == store.load(cid)[3] == [IN, REST]
    assert raw in file.read_bytes()


def test_the_pull_survives_two_restarts_and_each_resume_warns(cook, caplog):
    """The steps of #650, through the server."""
    store, cid, file = cook
    add(file, TORN)
    hub = Hub(store, mode="live", key="k" * 20)
    with TestClient(create_app(hub), base_url="http://localhost") as c, caplog.at_level("WARNING", logger="roastcmd.server"):
        assert c.post("/api/cook/resume", json={"cook_id": cid}, headers={"X-Roast-Key": hub.key}).status_code == 200
        said = f"{CHECK_PHASE} {skipped_events([2])}"
        assert notices(hub).count(said) == 1
        assert f"cook {cid}: skipped 1 damaged line(s) of events.jsonl: line 2: " in caplog.text
        hub.session.add_event(Phase.REST, REST.t)
        for _ in range(3):   # the pages load the cook all the time: no more warnings
            assert c.get(f"/api/cooks/{cid}/debrief").status_code == 200
            assert c.get("/api/state").status_code == 200
        assert notices(hub).count(said) == 1 and caplog.text.count("events.jsonl") == 1
    hub = Hub(store, mode="live", key="k" * 20)
    hub.resume_cook(cid)
    assert hub.session.eng.phase_at(datetime.now().astimezone()) == Phase.REST
    assert said in notices(hub)


def test_an_undamaged_cook_gives_no_warning(cook):
    store, cid, _ = cook
    hub = Hub(store, mode="live", key="k" * 20)
    hub.resume_cook(cid)
    assert notices(hub) == [] and debrief(store, cid)["problems"] == []


def test_the_terminal_app_warns_on_resume(cook, capsys, monkeypatch):
    store, cid, file = cook
    add(file, TORN)
    monkeypatch.setattr(cli.Session, "loop", lambda self: None)
    assert cli.main(["--data", str(store.root), "resume", cid]) == 0
    assert f"{CHECK_PHASE} Skipped line 2 of events.jsonl: damaged entry." in capsys.readouterr().out


def test_the_debrief_lists_the_damaged_line_and_the_list_still_has_the_cook(cook):
    store, cid, file = cook
    add(file, NOT_JSON[2])
    assert debrief(store, cid)["problems"] == ["Skipped line 2 of events.jsonl: damaged entry."]
    assert list_cooks(store)[0]["problem"] is None


def test_a_cook_whose_only_event_was_cut_short_is_still_offered(cook):
    store, cid, file = cook
    assert unfinished_cooks(store) == [cid]
    file.write_bytes(TORN)
    assert unfinished_cooks(store) == [cid]
    file.write_bytes(b"")   # never went in the oven
    assert unfinished_cooks(store) == []


def test_an_event_with_a_value_that_makes_no_sense_still_refuses_the_cook(cook):
    store, cid, file = cook
    add(file, json.dumps({"t": T0.isoformat(), "phase": "nope"}).encode())
    assert store.bad_events(cid) == []
    with pytest.raises(ValueError, match="nope"):
        store.load(cid)


def test_wording():
    assert skipped_events([3, 9]) == "Skipped 2 damaged entries in events.jsonl. The first is line 3."
