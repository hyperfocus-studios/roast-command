"""One damaged line in readings.jsonl costs that reading, not the cook (#448)."""
import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd import cli
from roastcmd.archive import export_cook, import_cook
from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.session import CookSession
from roastcmd.store import CookStore
from roastcmd.words import skipped_readings

T0 = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
GOOD = {"t": (T0 + timedelta(minutes=61)).isoformat(), "probe_id": "p", "role": "meat", "temp_f": 60.0, "source": "rtl_433"}


def without(key):
    return {k: v for k, v in GOOD.items() if k != key}


BAD = [json.dumps(d).encode() for d in (
    {**GOOD, "temp_f": None}, {**GOOD, "temp_f": math.nan}, {**GOOD, "temp_f": math.inf}, {**GOOD, "temp_f": -math.inf},
    {**GOOD, "temp_f": "nan"}, {**GOOD, "temp_f": "hot"}, {**GOOD, "temp_f": True}, {**GOOD, "temp_f": 10 ** 400},
    {**GOOD, "t": "2026-12-19T13:01:00"}, {**GOOD, "t": "nonsense"}, {**GOOD, "t": 5}, {**GOOD, "probe_id": None},
    {**GOOD, "role": "spoon"}, {**GOOD, "role": []}, {**GOOD, "source": []}, without("t"), without("temp_f"),
    without("probe_id"), without("role"), [], "text", 5, None)]
BAD += [b'{"t": "2026-12-19T12:0', json.dumps(GOOD).replace("60.0", "1e999").encode(), b"\0" * 40, b"\xff\xfe\x00bad",
        json.dumps(GOOD).encode().replace(b'"p"', b'"\xff"'), b"[" * 200_000]


@pytest.fixture
def cook(tmp_path):
    store = CookStore(tmp_path / "cooks")
    cid = store.create(Roast(9, 9, 19, ribs=4, start_temp_f=38), plan_for(), T0)
    store.append_event(cid, PhaseEvent(T0, Phase.LOW_ROAST, 225.0))
    for i in range(12):
        store.append_reading(cid, Reading(T0 + timedelta(minutes=5 * i), "p", ProbeRole.MEAT, 38.0 + i, "rtl_433"))
    return store, cid, store.path(cid) / "readings.jsonl"


def put(file, at, *raw):
    """Insert raw lines so that the first becomes line `at` (from 1)."""
    lines = file.read_bytes().splitlines()
    lines[at - 1:at - 1] = raw
    file.write_bytes(b"\n".join(lines) + b"\n")


@pytest.mark.parametrize("raw", BAD, ids=lambda b: repr(b[:90]))
def test_a_bad_line_is_skipped_and_the_forecast_works(cook, raw):
    store, cid, file = cook
    before = store.load(cid)
    put(file, 5, raw)
    assert store.load(cid) == before
    (bad,) = store.bad_readings(cid)
    assert bad.line == 5 and bad.raw == raw and bad.why
    eng = store.load_engine(cid)
    assert eng.predict(eng.readings[-1].t).pull_time is not None


def test_line_numbers_are_those_of_the_file(cook):
    store, cid, file = cook
    put(file, 2, b"", BAD[0], b"   ", b'{"cut": "sho', BAD[1])
    assert [b.line for b in store.bad_readings(cid)] == [3, 5, 6]


def test_every_line_bad_loads_with_no_readings(cook):
    store, cid, file = cook
    file.write_bytes(b"\n".join(BAD))
    assert store.load(cid)[2] == [] and len(store.bad_readings(cid)) == len(BAD)
    store.load_engine(cid).predict(T0 + timedelta(minutes=5))


def test_undo_keeps_the_bad_lines_where_they_were(cook):
    store, cid, file = cook
    put(file, 3, b"\xff not text", BAD[1])
    s = CookSession(store, cid, store.load_engine(cid))
    s.ingest_reading(Reading(T0 + timedelta(minutes=60), "manual-meat-1", ProbeRole.MEAT, 50.0, "manual"))
    typed = s.eng.readings[-1]
    s.undo_stack.append(("reading", typed))
    bad, good = store.bad_readings(cid), [r for r in store.load(cid)[2] if r != typed]
    assert "removed reading" in s.undo()
    assert store.bad_readings(cid) == bad and [b.line for b in bad] == [3, 4]
    assert store.load(cid)[2] == good


def test_undo_with_bad_lines_past_the_end_keeps_them(cook):
    store, cid, file = cook
    file.write_bytes(b"\n" * 20 + BAD[0] + b"\n" + BAD[1] + b"\n")
    store.rewrite_readings(cid, [])
    assert [b.raw for b in store.bad_readings(cid)] == BAD[:2]


def test_export_leaves_out_the_bad_lines_so_the_import_works(cook, tmp_path):
    store, cid, file = cook
    put(file, 4, *BAD)
    other = CookStore(tmp_path / "other")
    new = import_cook(other, export_cook(store, cid)).cook_id
    assert other.load(new) == store.load(cid) and other.bad_readings(new) == []


def test_the_terminal_app_warns_on_resume(cook, capsys, monkeypatch):
    store, cid, file = cook
    put(file, 5, BAD[0])
    monkeypatch.setattr(cli.Session, "loop", lambda self: None)
    assert cli.main(["--data", str(store.root), "resume", cid]) == 0
    assert "Skipped line 5 of readings.jsonl: damaged reading." in capsys.readouterr().out


def test_server_resume_option_opens_a_damaged_cook(cook, monkeypatch, caplog):
    from roastcmd.server import __main__ as server
    store, cid, file = cook
    put(file, 5, BAD[0])
    hubs, real = [], server.create_app
    monkeypatch.setattr(server, "create_app", lambda hub, **kw: hubs.append(hub) or real(hub, **kw))
    monkeypatch.setattr(server, "port_in_use", lambda port: False)
    monkeypatch.setattr(server, "serve", lambda *a: None)
    assert server.main(["--data", str(store.root), "--allow-sleep", "--resume", cid]) == 0
    assert len(hubs[0].session.eng.readings) == 12
    assert "line 5: temp_f must be a number, not None" in caplog.text


def test_wording():
    assert skipped_readings([3, 9]) == "Skipped lines 3 and 9 of readings.jsonl: damaged readings."
    assert skipped_readings([3, 9, 12]) == "Skipped lines 3, 9, and 12 of readings.jsonl: damaged readings."
    assert skipped_readings(list(range(4, 14))) == "Skipped 10 damaged readings in readings.jsonl. The first is line 4."
