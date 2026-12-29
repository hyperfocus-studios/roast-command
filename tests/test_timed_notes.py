"""Notes with a time (#463): saving, correcting and deleting them, and the log they are listed in."""
import json
import threading
from datetime import datetime, timedelta

import pytest
from test_debrief import H, KEY, at, client, save, store   # noqa: F401  (client and store are fixtures)

from roastcmd import debrief as db
from roastcmd import timed_notes as tn

NOW = at(300)


def note(m=100, text="added water", nid="n-1"):
    return {"id": nid, "t": at(m).isoformat() if isinstance(m, (int, float)) else m, "text": text}


def was(n):
    return {"t": n["t"], "text": n["text"]}


@pytest.fixture
def cook(store):   # noqa: F811
    cid = save(store)
    return store.path(cid)


def post(client, cid, body, path="timed_notes", headers=H):   # noqa: F811
    return client.post(f"/api/cooks/{cid}/{path}", json=body, headers=headers)


def in_log(store, cid):   # noqa: F811
    return [(x["t"], x["text"]) for x in db.debrief(store, cid)["log"] if x["kind"] == "note"]


def test_a_note_is_added_corrected_and_deleted(client, store):   # noqa: F811
    cid = save(store)
    db.write_notes(store.path(cid), "free text")
    others = {p.name: p.read_bytes() for p in store.path(cid).iterdir()}
    before = db.debrief(store, cid)
    a = note(202, " swapped the probe\r\n<b>now</b> ")
    r = post(client, cid, {"note": a, "was": None})
    saved = [{"t": at(202).isoformat(), "kind": "note", "id": "n-1", "text": "swapped the probe\n<b>now</b>"}]
    assert r.json() == {"ok": True, "message": "note saved", "timed_notes": saved}
    log = client.get(f"/api/cooks/{cid}/debrief").json()["log"]
    assert [x["kind"] for x in log if x["t"] == at(202).isoformat()] == ["phase", "setpoint", "note"]     # after what was logged then
    assert next(x for x in log if x["kind"] == "note") == saved[0]
    r = post(client, cid, {"note": note(50, "moved the probe"), "was": was(saved[0])})
    assert r.json()["ok"] and in_log(store, cid) == [(at(50), "moved the probe")]
    after = db.debrief(store, cid)
    assert {**after, "log": [x for x in after["log"] if x["kind"] != "note"]} == before        # nothing else on the page changes
    r = post(client, cid, {"id": "n-1", "was": was(note(50, "moved the probe"))}, "timed_notes/delete")
    assert r.json() == {"ok": True, "message": "note deleted", "timed_notes": []} and in_log(store, cid) == []
    assert {p.name: p.read_bytes() for p in store.path(cid).iterdir() if p.name != tn.TIMED_NOTES_FILE} == others


def test_changing_a_note_needs_the_key(client, store):   # noqa: F811
    cid = save(store)
    tn.save(store.path(cid), note(), None, NOW)
    assert post(client, cid, {"note": note(nid="n-2"), "was": None}, headers={}).status_code == 403
    assert post(client, cid, {"id": "n-1", "was": was(note())}, "timed_notes/delete", {}).status_code == 403
    assert in_log(store, cid) == [(at(100), "added water")]
    d = client.get(f"/api/cooks/{cid}/debrief").json()          # reading does not
    assert d["can_control"] is False and any(x["kind"] == "note" for x in d["log"])


@pytest.mark.parametrize("body, says", [
    ([], "JSON object"), ({}, "JSON object"), ({"note": note(text=" \n ")}, "empty"), ({"note": note(text=5)}, "must be text"),
    ({"note": note(text="a" * 1001)}, "1,000 characters"), ({"note": note(text="\ud800")}, "can't be saved"),
    ({"note": note("2026-03-01T13:00:00")}, "no time zone"), ({"note": note("2026-03-01T13:00:00-08:00:30")}, "whole minutes"), ({"note": note("noon")}, "date and a time"), ({"note": note(None)}, "date and a time"),
    ({"note": note("2019-03-01T13:00:00-08:00")}, "year 2019"), ({"note": note("0001-01-01T00:00:00+14:00")}, "year 1"),
    ({"note": note((datetime.now().astimezone() + timedelta(hours=1)).isoformat())}, "in the future"),
    ({"note": note(nid="../x")}, "not a note id"), ({"note": note(nid=None)}, "not a note id"), ({"note": note(), "was": "x"}, "JSON object")])
def test_a_note_that_cannot_be_saved(client, store, body, says):   # noqa: F811
    cid = save(store)
    r = client.post(f"/api/cooks/{cid}/timed_notes", content=json.dumps(body).encode(), headers=H)
    assert r.status_code == 400 and r.json()["ok"] is False and says in r.json()["message"]
    assert not (store.path(cid) / tn.TIMED_NOTES_FILE).exists()


def test_bad_requests(client, store):   # noqa: F811
    cid = save(store)
    for path in ("timed_notes", "timed_notes/delete"):
        assert client.post(f"/api/cooks/{cid}/{path}", content=b"{", headers=H).status_code == 400
        assert client.post(f"/api/cooks/{cid}/{path}", content=b" " * 70_000, headers=H).status_code == 413
        for bad in ("nope", "..%5Coutside", "%2E%2E", "C:"):
            assert post(client, bad, {"note": note(), "id": "n-1", "was": None}, path).status_code in (404, 405), bad


def test_a_time_a_little_ahead_of_the_servers_clock_is_not_the_future(cook):
    assert tn.save(cook, note(304), None, NOW)
    with pytest.raises(ValueError, match="future"):
        tn.save(cook, note(306, nid="n-2"), None, NOW)


def test_the_same_save_twice_is_one_note(cook):
    a = tn.save(cook, note(), None, NOW)
    assert tn.save(cook, note(), None, NOW) == a and len(a) == 1
    fix = note(text="added stock")
    b = tn.save(cook, fix, was(note()), NOW)
    assert tn.save(cook, fix, was(note()), NOW) == b == [{"id": "n-1", "t": at(100), "text": "added stock"}]
    assert tn.delete(cook, "n-1", was(fix)) == tn.delete(cook, "n-1", was(fix)) == []


def test_a_change_made_on_another_device_is_not_overwritten(client, store):   # noqa: F811
    cid = save(store)
    post(client, cid, {"note": note(), "was": None})
    theirs = note(text="theirs")
    post(client, cid, {"note": theirs, "was": was(note())})
    for path, body in (("timed_notes", {"note": note(text="mine"), "was": was(note())}), ("timed_notes", {"note": note(), "was": None}),
                       ("timed_notes/delete", {"id": "n-1", "was": was(note())})):
        r = post(client, cid, body, path)
        assert r.status_code == 409 and "changed since you opened it" in r.json()["message"]
        assert [n["text"] for n in r.json()["timed_notes"]] == ["theirs"]
    assert in_log(store, cid) == [(at(100), "theirs")]
    # deleted elsewhere: a correction does not bring it back unasked
    post(client, cid, {"id": "n-1", "was": was(theirs)}, "timed_notes/delete")
    r = post(client, cid, {"note": note(text="mine"), "was": was(theirs)})
    assert r.status_code == 409 and "deleted since you opened it" in r.json()["message"] and r.json()["timed_notes"] == []
    assert post(client, cid, {"note": note(text="mine"), "was": None}).json()["ok"]


def test_the_time_is_compared_as_a_moment_not_as_text(cook):
    tn.save(cook, note(), None, NOW)
    utc = {"t": "2026-03-01T21:40:00+00:00", "text": "added water"}      # 100 min after noon in UTC-8
    assert tn.delete(cook, "n-1", utc) == []


def test_notes_saved_at_once_are_all_kept(cook):
    ts = [threading.Thread(target=tn.save, args=(cook, note(i, f"note {i}", f"n-{i}"), None, NOW)) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [n["text"] for n in tn.read(cook)] == [f"note {i}" for i in range(20)]


def test_damaged_lines_are_skipped_and_kept(cook):
    bad = [b'{"id": "n-9", "t"', b"\xff\xfe", b"[1]", json.dumps(note("2026-03-01T13:00:00", nid="n-8")).encode()]
    ok = json.dumps({**note(5, "sep\u2028arated"), "later": 1}, ensure_ascii=False).encode()
    (cook / tn.TIMED_NOTES_FILE).write_bytes(b"\r\n".join([*bad, ok]))        # and no line break at the end
    assert [n["text"] for n in tn.read(cook)] == ["sep\u2028arated"]
    tn.save(cook, note(nid="n-2"), None, NOW)
    tn.delete(cook, "n-2", was(note()))
    assert [x.strip() for x in (cook / tn.TIMED_NOTES_FILE).read_bytes().strip().split(b"\n")] == [*bad, ok]


def test_a_failed_save_keeps_the_old_file(client, store, monkeypatch):   # noqa: F811
    cid = save(store)
    post(client, cid, {"note": note(), "was": None})

    def fail(*a):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(tn, "_replace", fail)
    r = post(client, cid, {"note": note(nid="n-2"), "was": None})
    assert r.status_code == 500 and "could not be saved" in r.json()["message"]
    assert in_log(store, cid) == [(at(100), "added water")] and not list(store.path(cid).glob("*.tmp"))


def test_there_is_a_limit_to_the_number_of_notes(cook, monkeypatch):
    monkeypatch.setattr(tn, "MAX_NOTES", 1)
    tn.save(cook, note(), None, NOW)
    with pytest.raises(ValueError, match="at most 1 notes"):
        tn.save(cook, note(nid="n-2"), None, NOW)
    assert tn.save(cook, note(text="still correctable"), was(note()), NOW)


def test_notes_never_reach_the_engine(store):   # noqa: F811
    cid = save(store)
    was_eng = store.load_engine(cid)
    tn.save(store.path(cid), note(), None, NOW)
    eng = store.load_engine(cid)
    assert (eng.events, eng.readings) == (was_eng.events, was_eng.readings) and eng.predict(at(100)) == was_eng.predict(at(100))
