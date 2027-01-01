"""The demo's simulated past cooks (`--demo --history`)."""
from datetime import date, timedelta

import pytest
from build_once import build_once, run_folder

import roastcmd.server.__main__ as server_main
from roastcmd import awards, debrief, notices
from roastcmd.server import demo_history as h
from roastcmd.store import CookStore

TODAY = date(2026, 12, 27)


def build_history(folder):
    assert len(h.add_history(CookStore(folder), TODAY, say=lambda text: None)) == len(h.COOKS)


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    """Shared by every worker of a parallel test run, so tests must only read it."""
    return CookStore(build_once(run_folder(tmp_path_factory) / "demo-history", build_history))


@pytest.mark.parametrize("today", [date(2026, 1, 1), date(2026, 12, 25), date(2027, 1, 1), date(2027, 7, 5), date(2028, 2, 29)])
def test_every_cook_is_in_the_past_year_and_holidays_are_real(today):
    windows = {s.id: s.window for s in awards.SEASONAL}
    assert {c.when for c in h.COOKS if isinstance(c.when, str)} == set(windows)
    for c in h.COOKS:
        d = h.cook_day(c, today)
        assert today - timedelta(days=375) < d < today
        if isinstance(c.when, str):
            assert any(lo <= d <= hi for lo, hi in (windows[c.when](y) for y in (d.year, d.year + 1)))


def test_the_record_is_one_cook_short_of_lieutenant(store):
    a = awards.awards(store, True, TODAY)
    assert a["counted_cooks"] == sum(c.finished for c in h.COOKS)
    assert a["rank"]["next"]["name"] == "Lieutenant" and a["rank"]["next"]["left"] == 1
    assert [s["why"] for s in a["skipped"]] == ["The cook was not finished."]
    assert a["stats"]["streak"]["current"] >= 7
    assert all(s["editions"] for s in a["seasonal"])


def test_every_cook_has_a_debrief_with_a_forecast_and_the_cut_of_its_profile(store):
    listed = debrief.list_cooks(store)
    assert len(listed) == len(h.COOKS) and not [c for c in listed if c["problem"] or c["error_min"] is None]
    assert {c["cut_name"] for c in listed} >= {"whole chicken", "bone-in pork rib roast", "tri-tip roast"}
    assert all(any(n["level"] == "alarm" for n in notices.read_cook(store.path(c["id"]))) for c in listed)


def test_dinner_is_missed_by_what_the_cook_says_and_its_note_is_kept(store):
    ids = {(c["start"].date(), c["label"]): c["id"] for c in debrief.list_cooks(store)}
    for c in h.COOKS:
        cid = ids[h.cook_day(c, TODAY), c.label.replace("'", "").replace("-", " ").lower()]
        assert debrief.read_notes(store.path(cid)) == c.note
        if c.finished:
            assert debrief.debrief(store, cid)["dinner"]["late_min"] == pytest.approx(c.missed_min, abs=0.1)


def test_a_live_server_counts_none_of_them(store):
    assert not [f for f in awards.all_facts(store, False) if f["counted"]]


def test_chicken_has_no_sear(store):
    cid = next(c for c in store.list_cooks() if c.endswith("crisp-chicken"))
    assert [e.phase.value for e in store.load(cid)[3]] == ["low_roast", "rest", "done"]


def test_a_folder_with_cooks_is_refused_and_left_alone(store, capsys, monkeypatch):
    before = store.list_cooks()
    monkeypatch.setattr(server_main, "port_in_use", lambda port: False)
    assert server_main.main(["--demo", "--history", "--data", str(store.root)]) == 1
    assert "no cooks in it" in capsys.readouterr().out
    assert store.list_cooks() == before


def test_history_is_only_for_the_demo(capsys):
    with pytest.raises(SystemExit):
        server_main.main(["--history"])
    assert "--history is for --demo" in capsys.readouterr().err
