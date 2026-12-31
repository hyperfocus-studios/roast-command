"""What a note means is in its fields (#561). Nothing may search its words, so rewording one can't change what the app does."""
import ast
import copy
import json
import pickle
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from roastcmd.engine import CookEngine
from roastcmd.models import Note, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.server.app import dumps
from roastcmd.what_if import Changes, compare

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 24, 12, 0, tzinfo=timezone(timedelta(hours=-8)))
UNSAFE = Note("Not yet safe.", "not-safe-yet", "warn", unsafe=True)


def at(m):
    return T0 + timedelta(minutes=m)


def pork(pull_f=140.0, peak_f=150.0):
    """A pork loin that is pulled at 60 min and then rises to `peak_f`."""
    eng = CookEngine(Roast(4.5, 9, 13, cut="pork_loin", bone_in=False, start_temp_f=40), plan_for("pork-loin", pull_temp_f=pull_f, sear_min=0.0))
    eng.add_event(PhaseEvent(T0, Phase.LOW_ROAST, 325.0))
    for m in range(0, 61, 2):
        eng.add_reading(Reading(at(m), "m1", ProbeRole.MEAT, 40 + (pull_f - 40) * m / 60, "test"))
    eng.add_event(PhaseEvent(at(60), Phase.REST))
    for m in range(61, 80):
        eng.add_reading(Reading(at(m), "m1", ProbeRole.MEAT, min(peak_f, pull_f + (m - 60)), "test"))
    return eng


def test_a_note_keeps_its_fields_when_it_is_copied_saved_or_sent():
    want = {"code": "not-safe-yet", "level": "warn", "unsafe": True, "text": "Not yet safe."}
    for n in (UNSAFE, copy.copy(UNSAFE), copy.deepcopy(UNSAFE), pickle.loads(pickle.dumps(UNSAFE))):
        assert n == "Not yet safe." and type(str(n)) is str and n.to_dict() == want
    assert json.loads(dumps({"notes": [UNSAFE]})) == {"notes": [want]}
    with pytest.raises(ValueError):
        Note("x", "x", "unsafe")


def test_the_safety_field_through_a_cook():
    eng = pork()
    assert CookEngine(eng.roast, eng.plan).predict(T0).safety == "unknown"
    assert eng.predict(at(30)).safety == "unknown"            # nothing is judged before the pull
    p = eng.predict(at(62))
    assert p.safety == "not_yet" and p.notes[0].code == "not-safe-yet" and p.notes[0].unsafe
    p = eng.predict(at(75))
    assert p.safety == "reached" and p.notes[0].code == "safe-temp-reached" and not any(n.unsafe for n in p.notes)
    sent = p.to_dict()
    assert sent["safety"] == "reached" and all(set(n) == {"code", "level", "unsafe", "text"} for n in sent["notes"])


def test_a_plan_that_may_never_be_safe_is_not_yet_before_the_pull():
    p = pork(pull_f=125.0).predict(at(30))
    assert p.safety == "not_yet" and [n.code for n in p.notes if n.unsafe] == ["unsafe-plan"]


def test_no_safety_answer_for_a_cut_without_a_safe_temperature():
    eng = CookEngine(Roast(9.6, 9.5, 23, ribs=4, start_temp_f=38), plan_for("prime-rib-cold-start"))
    assert eng.predict(T0).safety is None                       # no check is not the same as safe
    eng.add_event(PhaseEvent(T0, Phase.REST))
    assert eng.predict(at(5)).safety is None


def test_what_if_sends_the_safety_of_each_plan():
    eng = CookEngine(Roast(4.5, 9, 13, cut="pork_loin", bone_in=False, start_temp_f=40), plan_for("pork-loin"))
    out = compare(eng, T0, Changes(pull_temp_f=120))
    assert [out[k]["prediction"]["safety"] for k in ("current", "changed")] == ["unknown", "not_yet"]


def test_every_code_is_in_the_contract():
    made = set()
    for f in ("roastcmd/engine.py", "roastcmd/server/app.py"):
        for call in ast.walk(ast.parse((ROOT / f).read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "Note":
                made.add(ast.literal_eval(call.args[1]))
    table = (ROOT / "docs/VIEW_STATE.md").read_text(encoding="utf-8").split("| Note `code` |")[1].split("\n\n")[0]
    assert made == set(re.findall(r"^\| `([a-z-]+)`", table, re.M))


def test_nothing_searches_the_words_of_a_note():
    """The words the notes start with. Only the code that writes them, and its comments, may hold them."""
    words = re.compile(r"""(?:startswith\(|/\^|\bin n\b).*(?:NOT SAFE|PULL NOW|CHECK NOW|PULL\|CHECK)|(?:NOT SAFE|PULL NOW|CHECK NOW)["'] in """)
    files = [*(ROOT / "roastcmd").rglob("*.py"), *(ROOT / "web/js").glob("*.js")]
    found = [f"{f.name}: {line.strip()}" for f in files for line in f.read_text(encoding="utf-8").splitlines() if words.search(line)]
    assert len(files) > 50 and found == []
