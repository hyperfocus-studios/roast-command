"""What a probe is called in the text a cook reads: its name on the pages, not its id (#435)."""
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd import debrief
from roastcmd.engine import CookEngine
from roastcmd.models import Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.probe_names import first_word, name_probes, typed_name
from roastcmd.profiles import plan_for
from roastcmd.session import CookSession
from roastcmd.store import CookStore

T0 = datetime(2026, 12, 24, 16, 0, tzinfo=timezone(timedelta(hours=-8)))
P1, P2 = "tp08s-1", "tp08s-2"
MEAT = {P1: "meat", P2: "meat"}


def at(m):
    return T0 + timedelta(minutes=m)


class Clock:
    m = 0.0

    def now(self):
        return at(self.m)


@pytest.mark.parametrize("roles, labels, want", [
    (MEAT, {P1: "Meat 1", P2: "end"}, {P1: "Meat 1", P2: "end"}),
    (MEAT | {"air": "ambient"}, {}, {P1: "probe 1", P2: "probe 2", "air": "oven air"}),
    (MEAT, {P1: "center", P2: " Center "}, {P1: "center (tp08s-1)", P2: "Center (tp08s-2)"}),   # the same label twice
    (MEAT, {P1: "probe 2"}, {P1: "probe 2 (tp08s-1)", P2: "probe 2 (tp08s-2)"}),
    ({P1: "meat", "manual-meat-1": "meat", "manual-ambient-1": "ambient"}, {P1: "Meat 1"},
     {P1: "Meat 1", "manual-meat-1": "Meat 1 (manual)", "manual-ambient-1": "oven air (manual)"}),
])
def test_names(roles, labels, want):
    assert name_probes(roles, labels) == want


def test_names_that_are_not_for_one_cook_keep_the_id_of_an_unlabeled_probe():
    assert name_probes(MEAT, {P1: "end"}, numbered=False) == {P1: "end", P2: P2}
    assert [typed_name(p) for p in ("manual-meat-2", P1)] == ["Meat 2", P1]
    assert [first_word("oven A", "air-a"), first_word(P1, P1), first_word("iGrill", P1)] == ["Oven A", P1, "iGrill"]


@pytest.fixture
def cook(tmp_path):
    roast, plan = Roast(9, 9, 19, ribs=4), plan_for("prime-rib-preheated", low_oven_f=250)
    store = CookStore(tmp_path / "cooks")
    s = CookSession(store, store.create(roast, plan, T0), CookEngine(roast, plan), clock=Clock())
    s.said = []
    s.add_listener(lambda ev: s.said.append(ev) if ev["type"] == "notice" else None)
    s.add_event(Phase.LOW_ROAST, T0)
    label(s, "Meat 1", "Meat 2")
    return s


def label(s, *labels):
    s.expect_probes(MEAT, dict(zip(MEAT, labels)), T0)


def hear(s, m, f, pid=P1):
    s.clock.m = m
    s.ingest_reading(Reading(at(m), pid, ProbeRole.MEAT, f, "rtl_433"))


def texts(s):
    return [ev["text"] for ev in s.said]


def test_the_notes_and_alerts_use_the_names_on_the_page(cook):
    for m in range(30):
        hear(cook, m, 60 + m / 4)
        hear(cook, m + .1, 75 + m / 4, P2)
    notes = cook.predict(at(29.2)).notes
    assert any(n.startswith("Check that Meat 2 is in center. It reads 15 F hotter than Meat 1.") for n in notes)
    # a new label is used from the next text on, and is the page's too
    label(cook, "center", "center")
    assert [p["label"] for p in cook.probes()] == ["center (tp08s-1)", "center (tp08s-2)"]
    assert any("Check that center (tp08s-2) is in center." in n for n in cook.predict(at(29.4)).notes)
    label(cook, "oven side")   # the other has none
    cook.said.clear()
    cook.clock.m = 34
    cook.check_probes()
    assert texts(cook) == ["Check oven side: plug, distance, and batteries. No reading for 5 min.",
                           "Check probe 2: plug, distance, and batteries. No reading for 4 min."]
    cook.said.clear()
    hear(cook, 35, 70)
    assert texts(cook) == ["Oven side is back: 70.0 F"]


def test_a_moved_probe_is_named_and_its_keys_keep_the_id(cook):
    for m in range(60):
        hear(cook, m, 60 + m)
    hear(cook, 60, 142)
    hear(cook, 61, 142)
    cook.predict(at(61))
    ev = next(e for e in cook.said if " jumped " in e["text"])
    assert "Probe move suspected: Meat 1 jumped 23 F in 1 min." in ev["text"] and ev["moved_probe"] == P1
    assert [k for k in cook.alerts_fired if k.startswith("moved-")] == [f"moved-{P1}-{at(60).isoformat()}"]
    label(cook, "center")     # a new name is not a new alert
    cook.said.clear()
    cook.predict(at(61.5))
    assert not any(" jumped " in t for t in texts(cook))
    assert cook.confirm_probe(P1).startswith("Correct probe position confirmed: center at ")
    assert cook.said[-1]["confirmed_probe"] == P1 and cook.eng.events[-1].note == f"probe_confirmed {P1}"
    assert cook.undo().startswith("removed confirmed position of center at ")
    with pytest.raises(ValueError, match="^Probe 2 is not in doubt"):
        cook.confirm_probe(P2)


def test_a_probe_that_left_the_cook_keeps_its_name(cook):
    """Its jump can still be in a NOT SAFE YET note after it moved to another cook."""
    for pid in MEAT:
        hear(cook, 1, 60, pid)
    cook.expect_probes({P2: "meat"}, {P1: "Meat 1", P2: "end"}, T0, {P1: at(2)})
    assert [p["probe_id"] for p in cook.probes()] == [P2]
    assert cook.eng.probe_name(P1) == "Meat 1"
    cook.expect_probes({P2: "meat"}, {P1: "Meat 1", P2: "meat 1"}, T0, {P1: at(2)})   # not mistaken for the one still in it
    assert cook.eng.probe_name(P1) == "Meat 1 (tp08s-1)" and cook.eng.probe_name(P2) == "meat 1"


def test_a_typed_in_probe_has_the_name_it_was_entered_with(cook):
    cook.add_reading("m", 70, at(10))
    assert [p["label"] for p in cook.probes(at(10))][-1] == "Meat 1 (manual)"
    assert cook.undo().startswith("removed reading Meat 1 (manual) 70 F at ")


def test_without_a_session_a_radio_probe_keeps_its_id():
    """The backtest, a replay and the debrief of an old or imported cook know no labels."""
    roast, plan = Roast(9, 9, 19, ribs=4), plan_for("prime-rib-preheated", low_oven_f=250)
    eng = CookEngine(roast, plan)
    rs = [Reading(at(0), pid, ProbeRole.MEAT, f, "manual") for pid, f in ((P1, 60), ("manual-meat-1", 75))]
    assert eng._probe_notes({r.probe_id: r for r in rs}, None) == ["Check that Meat 1 is in center. It reads 15 F hotter than tp08s-1."]


@pytest.mark.parametrize("labels, entry", [
    ({P1: "Meat 1"}, "Meat 1 (manual)"), ({P1: "meat 1", P2: "Meat 1"}, "Meat 1 (manual)"),
    ({P1: "breast", P2: "Meat 2"}, "Meat 1"), ({}, "Meat 1"),
])
@pytest.mark.parametrize("jump", [True, False])
def test_where_to_enter_a_hand_check_is_not_mistaken_for_a_radio_probe(labels, entry, jump):
    """The NOT SAFE YET line said "Meat 1 jumped 46 F ... enter it as Meat 1" about two different things."""
    roast, plan = Roast(4, 8, 14, cut="chicken"), plan_for("roast-chicken")
    eng = CookEngine(roast, plan)
    eng.probe_name = name_probes(MEAT | {"manual-meat-1": "meat"}, labels).get
    eng.add_event(PhaseEvent(T0, Phase.LOW_ROAST))
    after = 168 if jump else 124
    for m, f in ((50, 118), (55, 120), (60, 122), (65, after), (70, after + 1)):
        for pid in MEAT:
            eng.add_reading(Reading(at(m), pid, ProbeRole.MEAT, f if pid == P1 else 120, "rtl_433"))
    if not jump:   # the other line that says where to enter a check: a low one before the pull
        eng.add_reading(Reading(at(71), "manual-meat-1", ProbeRole.MEAT, 110, "manual"))
    eng.add_event(PhaseEvent(at(72), Phase.REST))
    eng.add_event(PhaseEvent(at(90), Phase.DONE))
    note = next(n for n in eng.predict(at(91)).notes if n.startswith("NOT SAFE YET"))
    assert ("jumped" in note) is jump and note.endswith(f"enter it as {entry}" + (": it needs 165 F." if jump else ".")), note


@pytest.mark.parametrize("pid, name", [(P1, P1), ("manual-meat-1", "Meat 1")])
def test_the_debrief_names_a_doubtful_probe_as_its_rows_do(tmp_path, pid, name):
    roast, plan = Roast(4, 8, 14, cut="chicken"), plan_for("roast-chicken")
    store = CookStore(tmp_path / "cooks")
    s = CookSession(store, store.create(roast, plan, T0), CookEngine(roast, plan), clock=Clock())
    source = "manual" if pid.startswith("manual") else "rtl_433"
    s.add_event(Phase.LOW_ROAST, T0)
    for m, f in ((50, 118), (55, 120), (60, 122), (65, 168), (70, 169)):
        r = Reading(at(m), pid, ProbeRole.MEAT, f, source)
        s.eng.add_reading(r)
        store.append_reading(s.cid, r)
    s.add_event(Phase.REST, at(72))
    s.add_event(Phase.DONE, at(90))
    assert debrief.debrief(store, s.cid)["temps"]["safe_why"].startswith(f"{name} jumped 46 F at ")
