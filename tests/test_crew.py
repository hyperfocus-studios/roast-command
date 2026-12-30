"""Crew on a cook (#221): old roast.json files load unchanged, an import keeps what it can read, exports can leave the names out."""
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


def test_crew_round_trips_as_names_only(tmp_path):
    store = CookStore(tmp_path)
    cid = finished(store, crew=[CrewMember("Mike"), CrewMember("Ana")])
    assert json.loads((store.path(cid) / "roast.json").read_text())["crew"] == [{"name": "Mike"}, {"name": "Ana"}]
    assert store.load(cid)[0].crew == (CrewMember("Mike"), CrewMember("Ana"))


def test_a_hand_edited_crew_never_refuses_the_cook(tmp_path):
    store = CookStore(tmp_path)
    cid = finished(store)
    path = store.path(cid) / "roast.json"
    d = json.loads(path.read_text())
    d["crew"] = [{"name": "Ana", "role": "boss"}, {"name": "ana"}, 7, {"name": ""}, {"name": "x\u0000y"}, {"name": "Lee"}]
    path.write_text(json.dumps(d))
    assert store.load(cid)[0].crew == (CrewMember("Ana"), CrewMember("Lee"))
    d["crew"] = "Mike"
    path.write_text(json.dumps(d))
    assert store.load(cid)[0].crew == ()


@pytest.mark.parametrize("bad", ["Mike", [{"name": "Mike", "phone": "555"}], [{"name": ""}], [{"name": "a" * 41}],
                                 [{"name": "Mike", "role": "host"}], [{"name": "Mike"}, {"name": "MIKE"}],
                                 [{"name": 5}], [{"name": "a\u0000b"}], ["Mike"], [{"name": "p"}] * (CREW_MAX + 1)])
def test_check_crew_refuses(bad):
    with pytest.raises(ValueError):
        check_crew(bad)


def test_check_crew_tidies_names():
    assert check_crew([{"name": "  Mike   B "}, {"name": "Ana"}]) == (CrewMember("Mike B"), CrewMember("Ana"))
    assert check_crew([]) == ()


def test_names_with_joiners_are_kept():
    assert check_crew([{"name": "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"}, {"name": "\U0001f469\u200d\U0001f373"}])[0].name.count("\u200c") == 1


def test_export_can_leave_the_names_out_and_import_keeps_them(tmp_path):
    store = CookStore(tmp_path / "a")
    cid = finished(store, crew=[CrewMember("Mike")])
    full, bare = archive.export_cook(store, cid), archive.export_cook(store, cid, with_names=False)
    assert json.loads(zipfile.ZipFile(io.BytesIO(full)).read("roast.json"))["crew"][0]["name"] == "Mike"
    assert "crew" not in json.loads(zipfile.ZipFile(io.BytesIO(bare)).read("roast.json"))
    assert b"Mike" not in bare
    other = CookStore(tmp_path / "b")
    got = archive.import_cook(other, full).cook_id
    assert other.load(got)[0].crew == (CrewMember("Mike"),)
    assert other.load(archive.import_cook(other, bare).cook_id)[0].crew == ()


def _with_crew(good, crew):
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(good)) as zin, zipfile.ZipFile(buf, "w") as z:
        for n in zin.namelist():
            data = zin.read(n)
            if n == "roast.json":
                data = json.dumps({**json.loads(data), "crew": crew}).encode()
            z.writestr(n, data)
    return buf.getvalue()


def test_import_keeps_what_it_can_read_and_stores_the_cleaned_list(tmp_path):
    store = CookStore(tmp_path / "a")
    good = archive.export_cook(store, finished(store))
    other = CookStore(tmp_path / "b")
    crew = [{"name": "Mike", "role": "sous chef", "email": "m@x.com"}, {"name": "mike"}, {"name": "x" * 500}, 7, {"name": "Ana"}]
    got = archive.import_cook(other, _with_crew(good, crew)).cook_id   # not refused: the reader opens the same file here
    assert other.load(got)[0].crew == (CrewMember("Mike"), CrewMember("Ana"))
    assert json.loads((other.path(got) / "roast.json").read_text())["crew"] == [{"name": "Mike"}, {"name": "Ana"}]
    got = archive.import_cook(other, _with_crew(good, "Mike")).cook_id
    assert other.load(got)[0].crew == () and "crew" not in json.loads((other.path(got) / "roast.json").read_text())
    many = [{"name": f"p{i}"} for i in range(CREW_MAX + 5)]
    got = archive.import_cook(other, _with_crew(good, many)).cook_id
    assert len(other.load(got)[0].crew) == CREW_MAX


def test_http_sets_crew_on_a_finished_cook_and_keeps_other_keys(live):
    c, hub = live
    cid = finished(hub.store)
    path = hub.store.path(cid) / "roast.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "future_key": 1}))
    r = c.post(f"/api/cooks/{cid}/crew", json={"crew": [{"name": "Ana"}]}, headers=AUTH)
    assert r.status_code == 200 and r.json()["crew"] == [{"name": "Ana"}] and r.json()["crew_names"] == ["Ana"]
    saved = json.loads(path.read_text())
    assert saved["future_key"] == 1 and saved["crew"] == [{"name": "Ana"}]
    d = c.get(f"/api/cooks/{cid}/debrief", headers=AUTH).json()
    assert d["roast"]["crew"] == [{"name": "Ana"}] and d["crew_names"] == ["Ana"]
    assert "crew_names" not in c.get(f"/api/cooks/{cid}/debrief").json()   # a view-only viewer has no form to use them in
    assert "crew_names" not in debrief.debrief(hub.store, cid)             # the Record builds this for every cook
    r = c.post(f"/api/cooks/{cid}/crew", json={"crew": []}, headers=AUTH)
    assert r.status_code == 200 and "crew" not in json.loads(path.read_text())
    assert "crew" not in c.get(f"/api/cooks/{cid}/debrief").json()["roast"]


def test_http_refuses(live):
    c, hub = live
    cid = finished(hub.store)
    assert c.post(f"/api/cooks/{cid}/crew", json={"crew": []}).status_code == 403
    assert c.post(f"/api/cooks/{cid}/crew", json={"crew": [{"name": "Ana", "role": "host"}]}, headers=AUTH).status_code == 400
    assert c.post(f"/api/cooks/{cid}/crew", json={"crew": "Ana"}, headers=AUTH).status_code == 400
    assert c.post("/api/cooks/nope/crew", json={"crew": []}, headers=AUTH).status_code == 400
    assert c.post(f"/api/cooks/{cid}/crew", content=b"x" * 9000, headers=AUTH).status_code == 413
    open_cook = hub.store.create(Roast(9, 9, 22), plan_for(), NOW, "now")   # no DONE event, in the last day
    hub.store.append_event(open_cook, PhaseEvent(NOW - timedelta(minutes=5), Phase.LOW_ROAST, 250, ""))
    assert c.post(f"/api/cooks/{open_cook}/crew", json={"crew": [{"name": "Ana"}]}, headers=AUTH).status_code == 409


def test_http_crew_on_an_imported_cook_and_on_an_old_unserved_one(live, tmp_path):
    c, hub = live
    src = CookStore(tmp_path / "src")
    imported = archive.import_cook(hub.store, archive.export_cook(src, finished(src))).cook_id
    r = c.post(f"/api/cooks/{imported}/crew", json={"crew": [{"name": "Ana"}]}, headers=AUTH)
    assert r.status_code == 200 and hub.store.load(imported)[0].crew == (CrewMember("Ana"),)
    assert c.get(f"/api/cooks/{imported}/debrief", headers=AUTH).json()["finished"] is True
    old = hub.store.create(Roast(9, 9, 22), plan_for(), T0, "never-served")   # went in 30 hours ago, never served
    hub.store.append_event(old, PhaseEvent(T0, Phase.LOW_ROAST, 250, ""))
    assert c.post(f"/api/cooks/{old}/crew", json={"crew": [{"name": "Ana"}]}, headers=AUTH).status_code == 409
    never = hub.store.create(Roast(9, 9, 22), plan_for(), T0, "never-in")   # no event at all
    assert c.post(f"/api/cooks/{never}/crew", json={"crew": [{"name": "Ana"}]}, headers=AUTH).status_code == 409


def test_http_export_without_names(live):
    c, hub = live
    cid = finished(hub.store, crew=[CrewMember("Mike")])
    for q, has in (("", True), ("?names=1", True), ("?names=0", False)):
        z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/cooks/{cid}/export{q}", headers=AUTH).content))
        assert ("crew" in json.loads(z.read("roast.json"))) is has
    assert c.get(f"/api/cooks/{cid}/export?names=off", headers=AUTH).status_code == 400   # not a way to keep the names by mistake



def test_crew_names_are_suggested_once_each_across_cooks(tmp_path):
    store = CookStore(tmp_path)
    finished(store, "a", [CrewMember("Mike"), CrewMember("ana")])
    finished(store, "b", [CrewMember("Ana"), CrewMember("Lee")])
    assert debrief.crew_names(store) == ["ana", "Lee", "Mike"]
