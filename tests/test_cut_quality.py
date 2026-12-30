"""Roast.cut_quality: the cook's own word about the cut. Saved, shown, exported, and never an input to the forecast."""
import io
import json
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from roastcmd import archive
from roastcmd.archive import ArchiveError, export_cook, import_cook
from roastcmd.engine import CookEngine
from roastcmd.limits import check_cook
from roastcmd.models import CUT_QUALITIES, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.server.app import plan_preview
from roastcmd.store import CookStore, roast_from_dict, roast_to_dict

T0 = datetime.now().astimezone() - timedelta(hours=3)


def _cook(store, **roast_kw):
    cid = store.create(Roast(9, 9, 22, ribs=4, start_temp_f=38, **roast_kw), plan_for(), T0, "q")
    store.append_event(cid, PhaseEvent(T0, Phase.LOW_ROAST, 250))
    for m in range(0, 60, 10):
        store.append_reading(cid, Reading(T0 + timedelta(minutes=m), "p1", ProbeRole.MEAT, 38 + m / 4, "rtl_433"))
    return cid


def _zip_with(data, roast_edit):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    d = json.loads(files["roast.json"])
    roast_edit(d)
    files["roast.json"] = json.dumps(d).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def test_a_roast_saved_before_the_field_reads_as_not_stated(tmp_path):
    store = CookStore(tmp_path)
    cid = _cook(store)
    path = store.path(cid) / "roast.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    d.pop("cut_quality")
    path.write_text(json.dumps(d), encoding="utf-8")                 # the file as an older version wrote it
    assert "cut_quality" not in path.read_text(encoding="utf-8")
    assert store.load(cid)[0].cut_quality == "unstated"
    assert path.read_text(encoding="utf-8") == json.dumps(d)         # reading rewrites nothing


def test_the_cut_quality_is_saved_and_loads_back(tmp_path):
    store = CookStore(tmp_path)
    cid = _cook(store, cut_quality="budget")
    assert json.loads((store.path(cid) / "roast.json").read_text(encoding="utf-8"))["cut_quality"] == "budget"
    assert store.load(cid)[0].cut_quality == "budget"
    assert roast_from_dict(roast_to_dict(Roast(9, 9, 22, cut_quality="premium"))).cut_quality == "premium"


def test_an_invalid_cut_quality_is_refused_where_it_is_entered():
    assert CUT_QUALITIES == ("unstated", "budget", "typical", "premium")
    for ok in CUT_QUALITIES:
        check_cook(Roast(9, 9, 22, cut_quality=ok), plan_for())
    for bad in ("cheap", "", None, True, 1):
        with pytest.raises(ValueError, match="cut_quality"):
            check_cook(Roast(9, 9, 22, cut_quality=bad), plan_for())


def test_export_and_import_keep_the_cut_quality(tmp_path):
    src, dst = CookStore(tmp_path / "a"), CookStore(tmp_path / "b")
    cid = _cook(src, cut_quality="budget")
    new = import_cook(dst, export_cook(src, cid)).cook_id
    assert dst.load(new)[0].cut_quality == "budget"


def test_an_archive_without_the_key_still_imports_as_not_stated(tmp_path):
    src, dst = CookStore(tmp_path / "a"), CookStore(tmp_path / "b")
    data = _zip_with(export_cook(src, _cook(src, cut_quality="budget")), lambda d: d.pop("cut_quality"))
    assert dst.load(import_cook(dst, data).cook_id)[0].cut_quality == "unstated"


def test_an_archive_with_an_invalid_cut_quality_is_refused_and_writes_nothing(tmp_path):
    src, dst = CookStore(tmp_path / "a"), CookStore(tmp_path / "b")
    data = _zip_with(export_cook(src, _cook(src)), lambda d: d.update(cut_quality="cheap"))
    with pytest.raises(ArchiveError, match="cut_quality"):
        import_cook(dst, data)
    assert dst.list_cooks() == []
    assert archive.is_imported(dst, "nothing") is False


def test_the_forecast_is_the_same_with_and_without_the_flag(tmp_path):
    store = CookStore(tmp_path)
    cid = _cook(store)
    roast, plan, readings, events = store.load(cid)
    out = []
    for q in CUT_QUALITIES:
        eng = CookEngine(replace(roast, cut_quality=q), plan)
        for e in events:
            eng.add_event(e)
        for r in readings:
            eng.add_reading(r)
        out.append(eng.predict(T0 + timedelta(minutes=55)).to_dict())
    assert out[0] == out[1] == out[2]
    assert out[0]["pull_time"] is not None


def test_the_setup_preview_takes_no_cut_quality(tmp_path):
    q = {"weight_lb": "9", "length_in": "9", "girth_in": "22", "profile": "prime-rib-cold-start"}
    now = datetime.now().astimezone()
    assert plan_preview({**q, "cut_quality": "budget"}, now) == plan_preview(q, now)
