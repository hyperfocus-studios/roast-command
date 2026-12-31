"""A dip in the oven air during the cook is asked about once, and a yes logs the door where the dip began (#590)."""
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd.door_prompt import door_questions
from roastcmd.engine import CookEngine
from roastcmd.models import Phase, ProbeRole, Reading, Roast
from roastcmd.profiles import plan_for
from roastcmd.session import CookSession
from roastcmd.store import CookStore

T0 = datetime(2026, 12, 30, 12, 0, tzinfo=timezone(timedelta(hours=-8)))
SP = 325.0


def at(m):
    return T0 + timedelta(minutes=m)


def air(shape, until, every=0.2, pid="oven"):
    """Oven readings from minute 0 to `until`; `shape` gives the temperature at a minute."""
    return [Reading(at(k * every), pid, ProbeRole.AMBIENT, float(shape(k * every)), "rtl_433") for k in range(round(until / every) + 1)]


def door_at(m0):
    """Steady at the set point, a door at minute m0: down 60 F in 2 min, back in about 2 more."""
    def f(m):
        d = m - m0
        if d < 0:
            return SP
        return SP - 30 * d if d < 2 else SP - 60 + 30 * (d - 2) if d < 4 else SP
    return f


def ask(rs, doors=(), now=None, asked=None):
    return door_questions(rs, list(doors), SP, now or rs[-1].t, set() if asked is None else asked)


def test_a_dip_that_is_recovering_is_asked_about_once_at_its_start():
    asked = set()
    [q] = ask(air(door_at(10), 13), asked=asked)
    assert q["text"] == "The oven air dropped from 325 to 265 F. Was the door opened?"
    assert abs((q["at"] - at(10)).total_seconds()) <= 12
    assert ask(air(door_at(10), 14), asked=asked) == []


def test_it_waits_until_the_air_has_started_back():
    assert ask(air(door_at(10), 11.8)) == []     # still falling
    assert ask(air(door_at(10), 12.0)) == []     # at the bottom


def test_a_dip_next_to_a_logged_door_is_not_asked_about():
    assert ask(air(door_at(10), 14), doors=[at(10.5)]) == []
    assert ask(air(door_at(10), 14), doors=[at(11.5)]) == []
    assert len(ask(air(door_at(10), 14), doors=[at(5)])) == 1      # an earlier door is another one


def test_the_probe_pulled_out_is_not_a_door():
    def pulled(m):
        return SP if m < 10 else max(60.0, SP - 40 * (m - 10)) if m < 15 else 60 + 20 * (m - 15)
    assert ask(air(pulled, 17)) == []


def test_the_thermostat_cycling_is_not_a_door():
    import math
    assert ask(air(lambda m: SP + 12 * math.sin(m / 2), 30)) == []


@pytest.fixture
def cook(tmp_path):
    store, plan = CookStore(tmp_path / "cooks"), plan_for("pork-loin", pull_temp_f=140.0)
    roast = Roast(4.0, 10, 13, start_temp_f=40, bone_in=False, cut="pork_loin")
    cid = store.create(roast, plan, T0)
    s = CookSession(store, cid, CookEngine(roast, plan))
    s.add_event(Phase.LOW_ROAST, at(-5), SP)
    said = []
    s.add_listener(lambda e: said.append(e) if e["type"] == "notice" else None)
    return s, said


def doors(s):
    return [e.t for e in s.eng.events if e.note == "door"]


def test_the_cook_is_asked_during_the_low_roast_and_yes_logs_the_door_at_the_dip(cook):
    s, said = cook
    for r in air(door_at(10), 13):
        s.eng.add_reading(r)
    s.predict(at(13))
    [n] = [n for n in said if "Was the door opened?" in n["text"]]
    assert n["level"] == "warn" and n["door_dip"]["from_f"] == 325 and n["door_dip"]["to_f"] == 265
    s.predict(at(13.5))
    assert len([n for n in said if "Was the door opened?" in n["text"]]) == 1
    s.door(n["door_dip"]["at"])                   # what the Yes button sends
    [d] = doors(s)
    assert abs((d - at(10)).total_seconds()) <= 12


def test_a_dip_before_the_roast_is_in_is_not_asked_about(cook):
    s, said = cook
    s.eng.events.clear()
    for r in air(door_at(10), 13):
        s.eng.add_reading(r)
    s.predict(at(13))
    assert not [n for n in said if "Was the door opened?" in n["text"]]


def test_the_same_dip_is_not_asked_again_as_the_window_slides_past_its_start():
    asked, rs, n = set(), air(door_at(10), 45), 0
    for m in range(13 * 2, 45 * 2 + 1):          # every 30 s, for 30 min after the question and more
        n += len(door_questions(rs, [], SP, at(m / 2), asked))
    assert n == 1


def put_in_at(cook, m):
    s, said = cook
    s.eng.events.clear()
    s.add_event(Phase.LOW_ROAST, at(m), SP)
    return s, said


def test_putting_the_roast_into_a_hot_oven_is_not_asked_about(cook):
    s, said = put_in_at(cook, 10.0)
    for r in air(door_at(10.4), 14):             # the oven falls just after the roast goes in
        s.eng.add_reading(r)
    s.predict(at(13.6))
    assert not [n for n in said if "Was the door opened?" in n["text"]]
    assert not doors(s)


def test_a_dip_that_began_before_the_roast_went_in_is_not_asked_about(cook):
    s, said = put_in_at(cook, 10.3)
    for r in air(door_at(10), 14):
        s.eng.add_reading(r)
    s.predict(at(13.6))
    assert not [n for n in said if "Was the door opened?" in n["text"]]


def test_a_dip_well_after_the_roast_went_in_is_still_asked_about(cook):
    s, said = put_in_at(cook, 2.0)
    for r in air(door_at(10), 14):
        s.eng.add_reading(r)
    s.predict(at(13.6))
    assert len([n for n in said if "Was the door opened?" in n["text"]]) == 1
