"""Crew on a cook (#221): old roast.json files load unchanged, imports are checked, exports can leave the names out."""
import io
import json
import zipfile
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from roastcmd import archive, debrief
from roastcmd.limits import CREW_MAX, check_crew
from roastcmd.models import CrewMember, Phase, PhaseEvent, Roast
from roastcmd.profiles import plan_for
from roastcmd.server.app import Hub, create_app
from roastcmd.store import CookStore, roast_from_dict, roast_to_dict

KEY = "k3y"
AUTH = {"X-Roast-Key": KEY}
NOW = datetime.now().astimezone()
T0 = NOW - timedelta(hours=30)


def finished(store, label="xmas", crew=()):
    cid = store.create(Roast(9, 9, 22, ribs=4, start_temp_f=38, crew=tuple(crew)), plan_for(), T0, label)
    store.append_event(cid, PhaseEvent(T0, Phase.LOW_ROAST, 250, ""))
    store.append_event(cid, PhaseEvent(T0 + timedelta(hours=5), Phase.DONE))
    return cid


@pytest.fixture
def live(tmp_path):
    hub = Hub(CookStore(tmp_path / "cooks"), mode="live", key=KEY)
    (tmp_path / "web").mkdir()
    with TestClient(create_app(hub, web_dir=tmp_path / "web", assets_dir=tmp_path / "assets")) as c:
        yield c, hub


def test_a_roast_without_crew_is_saved_and_read_as_before(tmp_path):
    store = CookStore(tmp_path)
    cid = finished(store)
    d = json.loads((store.path(cid) / "roast.json").read_text())
    assert "crew" not in d and "crew" not in roast_to_dict(Roast(9, 9, 22))
    assert store.load(cid)[0].crew == ()
    old = {"weight_lb": 9, "length_in": 9, "girth_in": 22}   # a roast.json from before
    assert roast_from_dict(old).crew == ()


def test_crew_round_trips_and_an_empty_role_is_left_out(tmp_path):
    store = CookStore(tmp_path)
    cid = finished(store, crew=[CrewMember("Mike", "host"), CrewMember("Ana")])
    assert json.loads((store.path(cid) / "roast.json").read_text())["crew"] == [{"name": "Mike", "role": "host"}, {"name": "Ana"}]
    assert store.load(cid)[0].crew == (CrewMember("Mike", "host"), CrewMember("Ana", ""))


def test_a_hand_edited_crew_never_refuses_the_cook(tmp_path):
    store = CookStore(tmp_path)
    cid = finished(store)
    path = store.path(cid) / "roast.json"
    d = json.loads(path.read_text())
    d["crew"] = [{"name": "Ana", "role": "boss"}, {"name": "ana"}, 7, {"name": ""}, {"name": "x\u0000y"}, {"name": "Lee"}]
    path.write_text(json.dumps(d))
    assert store.load(cid)[0].crew == (CrewMember("Ana", ""), CrewMember("Lee", ""))
    d["crew"] = "Mike"
    path.write_text(json.dumps(d))
    assert store.load(cid)[0].crew == ()


@pytest.mark.parametrize("bad", ["Mike", [{"name": "Mike", "phone": "555"}], [{"name": ""}], [{"name": "a" * 41}],
                                 [{"name": "Mike", "role": "boss"}], [{"name": "Mike"}, {"name": "MIKE"}],
                                 [{"name": 5}], [{"name": "a\u0000b"}], ["Mike"], [{"name": "p"}] * (CREW_MAX + 1)])
def test_check_crew_refuses(bad):
    with pytest.raises(ValueError):
        check_crew(bad)


def test_check_crew_tidies_names():
    assert check_crew([{"name": "  Mike   B ", "role": "carver"}, {"name": "Ana", "role": ""}]) == (
        CrewMember("Mike B", "carver"), CrewMember("Ana", ""))
    assert check_crew([]) == ()


def test_export_can_leave_the_names_out_and_import_keeps_them(tmp_path):
    store = CookStore(tmp_path / "a")
    cid = finished(store, crew=[CrewMember("Mike", "host")])
    full, bare = archive.export_cook(store, cid), archive.export_cook(store, cid, with_names=False)
    assert json.loads(zipfile.ZipFile(io.BytesIO(full)).read("roast.json"))["crew"][0]["name"] == "Mike"
    assert "crew" not in json.loads(zipfile.ZipFile(io.BytesIO(bare)).read("roast.json"))
    assert b"Mike" not in bare
    other = CookStore(tmp_path / "b")
    got = archive.import_cook(other, full).cook_id
    assert other.load(got)[0].crew == (CrewMember("Mike", "host"),)
    assert other.load(archive.import_cook(other, bare).cook_id)[0].crew == ()


def test_import_refuses_a_crew_it_would_not_accept(tmp_path):
    store = CookStore(tmp_path / "a")
    cid = finished(store)
    good = archive.export_cook(store, cid)
    for crew in ("Mike", [{"name": "Mike", "email": "m@x.com"}], [{"name": "x" * 500}]):
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(good)) as zin, zipfile.ZipFile(buf, "w") as z:
            for n in zin.namelist():
                data = zin.read(n)
                if n == "roast.json":
                    data = json.dumps({**json.loads(data), "crew": crew}).encode()
                z.writestr(n, data)
        with pytest.raises(archive.ArchiveError):
            archive.import_cook(CookStore(tmp_path / "b"), buf.getvalue())


def test_http_sets_crew_on_a_finished_cook_and_keeps_other_keys(live):
    c, hub = live
    cid = finished(hub.store)
    path = hub.store.path(cid) / "roast.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "future_key": 1}))
    r = c.post(f"/api/cooks/{cid}/crew", json={"crew": [{"name": "Ana", "role": "carver"}]}, headers=AUTH)
    assert r.status_code == 200 and r.json()["crew"] == [{"name": "Ana", "role": "carver"}] and r.json()["crew_names"] == ["Ana"]
    saved = json.loads(path.read_text())
    assert saved["future_key"] == 1 and saved["crew"] == [{"name": "Ana", "role": "carver"}]
    d = c.get(f"/api/cooks/{cid}/debrief").json()
    assert d["roast"]["crew"] == [{"name": "Ana", "role": "carver"}] and d["crew_names"] == ["Ana"]
    r = c.post(f"/api/cooks/{cid}/crew", json={"crew": []}, headers=AUTH)
    assert r.status_code == 200 and "crew" not in json.loads(path.read_text())
    assert "crew" not in c.get(f"/api/cooks/{cid}/debrief").json()["roast"]


def test_http_refuses(live):
    c, hub = live
    cid = finished(hub.store)
    assert c.post(f"/api/cooks/{cid}/crew", json={"crew": []}).status_code == 403
    assert c.post(f"/api/cooks/{cid}/crew", json={"crew": [{"name": "Ana", "role": "boss"}]}, headers=AUTH).status_code == 400
    assert c.post(f"/api/cooks/{cid}/crew", json={"crew": "Ana"}, headers=AUTH).status_code == 400
    assert c.post("/api/cooks/nope/crew", json={"crew": []}, headers=AUTH).status_code == 400
    assert c.post(f"/api/cooks/{cid}/crew", content=b"x" * 9000, headers=AUTH).status_code == 413
    open_cook = hub.store.create(Roast(9, 9, 22), plan_for(), NOW, "now")   # no DONE event, in the last day
    hub.store.append_event(open_cook, PhaseEvent(NOW - timedelta(minutes=5), Phase.LOW_ROAST, 250, ""))
    assert c.post(f"/api/cooks/{open_cook}/crew", json={"crew": [{"name": "Ana"}]}, headers=AUTH).status_code == 409


def test_http_export_without_names(live):
    c, hub = live
    cid = finished(hub.store, crew=[CrewMember("Mike")])
    for q, has in (("", True), ("?names=0", False)):
        z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/cooks/{cid}/export{q}", headers=AUTH).content))
        assert ("crew" in json.loads(z.read("roast.json"))) is has


def test_crew_names_are_suggested_once_each_across_cooks(tmp_path):
    store = CookStore(tmp_path)
    finished(store, "a", [CrewMember("Mike"), CrewMember("ana")])
    finished(store, "b", [CrewMember("Ana"), CrewMember("Lee")])
    assert debrief.crew_names(store) == ["ana", "Lee", "Mike"]
