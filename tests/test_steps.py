"""The current step (#561): the one answer behind the dashboard, the phone page and the alerts. Cases from #219, #229, #298, #299,
#361, #387 and #398 are here as the pages show them."""
import re
from datetime import datetime, timedelta, timezone

import pytest

from roastcmd.alerts import step_alerts, step_dues
from roastcmd.engine import CookEngine
from roastcmd.models import CookPlan, Phase, PhaseEvent, Prediction, ProbeRole, Reading, Roast, Status
from roastcmd.steps import current_step

# Written out, not imported from roastcmd/words.py: a wrong edit to a shared line must fail here.
SEAR = "Take meat probe out, put roast in oven, and mark the sear."
LEAVE = "Leave meat probe in."
CHECK_PORK = "Before carving, check the thickest part with a thermometer you trust. It must read 145°F or higher."
CHECK_BIRD = "Before carving, check the thickest breast and thigh with a thermometer you trust. Both must read 165°F or higher."
STALLED = "If the temperature stops rising before that, put the roast back in the oven."
T0 = datetime(2026, 12, 24, 16, 0, tzinfo=timezone(timedelta(hours=-8)))


def at(m):
    return T0 + timedelta(minutes=m)


def cook(marks, cut="prime_rib", oven=None, preheat_f=None, **plan):
    """Marks are (minutes, phase); `oven`: {minute: air temperature}."""
    eng = CookEngine(Roast(4.5, 9, 13, bone_in=False, cut=cut),
                     CookPlan(**{"rest_min": 30, "sear_preheat_min": 15, "sear_min": 8, "sear_oven_f": 500, "dinner_time": None, "rest_uncovered": True, **plan}))
    eng.add_event(PhaseEvent(at(-120), Phase.LOW_ROAST, 250))
    for m, phase in marks:
        eng.add_event(PhaseEvent(at(m), phase, preheat_f if phase == Phase.SEAR_PREHEAT else None))
    for m, f in (oven or {}).items():
        eng.add_reading(Reading(at(m), "tp07s-1", ProbeRole.AMBIENT, f, "rtl_433"))
    return eng


def pred(pull=0, safety=None, **fitted):
    t = at(pull)
    return Prediction(computed_at=t, status=Status.ON_TRACK, pull_time=t, pull_time_lo=t, pull_time_hi=t, dinner_ready_time=None,
                      minutes_vs_target=None, recommendation=None, fitted_params=fitted, safety=safety)


def step(eng, m, p=None):
    return current_step(eng, at(m), p)


def words(s):
    """(label, headline, detail, line) with the times as minutes after the pull: "{29}"."""
    def short(text):
        return re.sub(r"\{([^}]*)\}", lambda x: "{%g}" % ((datetime.fromisoformat(x[1]) - T0).total_seconds() / 60), text or "")
    return tuple(short(s[k]) for k in ("label", "headline", "detail", "line"))


REST, PRE, GO, DONE = Phase.REST, Phase.SEAR_PREHEAT, Phase.SEAR, Phase.DONE
HOT = {m: 495 for m in range(0, 120, 2)}
LOW = {m: 300 for m in range(0, 120, 2)}


def test_before_the_pull_the_label_says_what_the_clock_shows():
    eng = CookEngine(Roast(4.5, 9, 13, bone_in=False), CookPlan())
    s = step(eng, 0, pred(90))
    assert s["name"] == "setup" and s["label"] == "Not in the oven yet · est. low roast" and s["ends_at"] is None
    eng = cook([])
    for due, label in ((None, "Pull from oven in"), ({"since": None, "reading": True, "doubt": False}, "Pull from oven now"),
                       ({"since": None, "reading": True, "doubt": True}, "Pull from oven in"),
                       ({"since": "2026-12-24T16:00:00-08:00", "reading": False, "doubt": False}, "Pull is due · check the meat")):
        s = step(eng, -30, pred(0, pull_due=due))
        assert (s["name"], s["label"], s["ends_at"], s["headline"], s["over"]) == ("low_roast", label, at(0), None, None)
        assert s["rest_end"] == at(30)                     # the plan's rest, after the forecast pull
    assert step(eng, -30)["ends_at"] is None               # no forecast yet


@pytest.mark.parametrize("marks,oven,m,want", [
    ([(0, REST)], HOT, 10, ("Rest ends in", "Sear at {30}", LEAVE, "Resting uncovered · sear at {30}")),                   # #219, #229
    ([(0, REST)], HOT, 35, ("Rest is over", "Sear now", SEAR, "Sear now")),
    ([(0, REST)], LOW, 10, ("Rest ends in", "Preheat now", f"Heat oven to 500°F for the sear and mark the preheat. {LEAVE}",
                            "Resting uncovered · preheat now")),
    ([(0, REST)], None, 35, ("Rest is over", "Check oven", f"When oven is at 500°F, t{SEAR[1:]} If not, heat it first.", "Check oven")),
    ([(0, REST), (5, PRE)], HOT, 10, ("Roast back in for the sear in", "Sear at {30}", LEAVE, "Resting uncovered · sear at {30}")),   # #298
    ([(0, REST), (5, PRE)], LOW, 10, ("Roast back in for the sear in", "Keep oven heating to 500°F", LEAVE,
                                      "Resting uncovered · keep oven heating to 500°F")),
    ([(0, REST), (5, PRE)], LOW, 35, ("Roast back in for the sear in", "Keep oven heating to 500°F",
                                      f"If it has stopped climbing, t{SEAR[1:]}", "Keep oven heating to 500°F")),
    ([(0, REST), (25, PRE)], None, 35, ("Roast back in for the sear in", "Keep oven heating to 500°F", f"When oven is at 500°F, t{SEAR[1:]}",
                                        "Keep oven heating to 500°F")),
    ([(0, REST), (25, PRE)], None, 40, ("Roast back in for the sear in", "Check oven", f"When oven is at 500°F, t{SEAR[1:]}", "Check oven")),
    ([(0, PRE)], LOW, 5, ("Roast back in for the sear in", "Roast back in at {30}", "When the oven reaches sear temperature.",
                          "Oven heating to 500°F")),      # a preheat with no pull marked
    ([(0, REST), (30, GO)], HOT, 34, ("Out of the oven in", "Out at {38}", "8 min sear for the crust.", "Searing at 500°F · 8 min")),
    ([(0, REST), (30, GO)], HOT, 41, ("Sear time is up", "Take roast out now", "Sear time is up.", "Searing at 500°F · 8 min")),       # #387
    ([(0, REST), (30, GO), (38, REST)], HOT, 41, ("Sear is done", "Carve when you are ready", "Sear is done.", "Carve when you are ready")),  # #361
    ([(0, REST), (30, GO), (32, REST)], HOT, 33, ("Rest is over", "Sear now", SEAR, "Sear now")),                          # back to the rest
    ([(0, REST), (30, GO), (38, DONE)], HOT, 39, ("Served", "Carve and serve", "", "Carve and enjoy")),
])
def test_the_words_of_each_step_of_a_cook_with_a_sear(marks, oven, m, want):
    assert words(step(cook(marks, oven=oven), m)) == want


def test_the_sear_temperature_logged_with_the_preheat_is_the_one_shown():   # #298
    s = step(cook([(0, REST), (5, PRE)], oven=LOW, preheat_f=450), 10)
    assert s["headline"] == "Keep oven heating to 450°F" and "450°F" in s["line"] and "500" not in str(s)


def test_a_rest_that_waits_for_a_later_dinner():   # #398: dinner at 73, so the rest ends at 65 and the oven goes on at 50
    eng = cook([(0, REST)], oven=LOW, dinner_time=at(73))
    s = step(eng, 20)
    assert s["ends_at"] == s["rest_end"] == at(65)
    assert words(s) == ("Rest ends in", "Heat oven at {50}", f"Heat oven to 500°F at {{50}}. {LEAVE}", "Resting uncovered · heat oven at {50}")
    foil = "Tent roast with foil until the sear. It cools while it waits for dinner."
    assert words(step(eng, 40))[2:] == (f"{foil} Heat oven to 500°F at {{50}}. {LEAVE}", "Tent roast with foil · heat oven at {50}")
    assert words(step(eng, 52))[1:] == ("Preheat now", f"Heat oven to 500°F for the sear and mark the preheat. {LEAVE} {foil}",
                                        "Tent roast with foil · preheat now")
    eng._wait_cools = lambda pull, end: True
    cool = "To serve roast warmer, move dinner earlier. It will be cool by {73}."
    assert words(step(eng, 40))[2:] == (f"Tent roast with foil until the sear. Heat oven to 500°F at {{50}}. {LEAVE} {cool}",
                                        "Tent roast with foil · heat oven at {50} · roast cool by {73}")
    tented = cook([(0, REST)], oven=HOT, dinner_time=at(73), rest_uncovered=False)
    assert words(step(tented, 40))[2:] == (f"Keep roast tented with foil until the sear. It cools while it waits for dinner. Oven is hot. {LEAVE}",
                                           "Keep roast tented with foil · sear at {65}")
    eng.plan.dinner_time = at(60)                          # dinner moved during the rest: every time moves with it
    assert step(eng, 40)["ends_at"] == at(52) == step_dues(eng)["rest-over"]
    eng.add_event(PhaseEvent(at(52), GO))
    assert step(eng, 53)["rest_end"] == at(52)             # and the rest keeps its end once the sear has started


def test_the_rest_of_a_cook_with_no_sear():
    pork = cook([(0, REST)], cut="pork_loin", sear_min=0)
    s = step(pork, 10)
    assert words(s) == ("Rest ends in", "Rest until {30}, then carve", f"{LEAVE} {CHECK_PORK} {STALLED}",
                        "Resting uncovered · check for 145°F before carving")
    assert s["over"] is None and words(step(pork, 35)) == words(s)
    beef = cook([(0, REST)], sear_min=0, rest_uncovered=False, serve_temp_f=130)
    assert words(step(beef, 10)) == ("Rest ends in", "Rest until {30}, then carve", "", "Resting tented with foil · then carve and serve")
    assert words(step(beef, 10, pred(at_serve_temp=True))) == (
        "Ready · planned rest ends in", "Carve now: at the serving temperature (130°F)",
        "That is by the probes. Check the thickest part with a thermometer you trust first.",
        "Carve now: at the serving temperature (130°F) · check with a thermometer you trust")
    assert step(cook([], sear_min=0), -130)["label"] == "Not in the oven yet · est. roast"


@pytest.mark.parametrize("marks,m", [([(0, REST)], 10), ([(0, REST)], 35), ([(0, REST), (5, PRE)], 10), ([(0, REST), (5, PRE)], 50), ([(0, PRE)], 10)])
@pytest.mark.parametrize("oven", [None, HOT, LOW])
def test_a_cut_with_a_safe_temperature_always_has_the_check_before_carving(marks, m, oven):   # #324
    assert step(cook(marks, cut="pork_loin", oven=oven), m)["detail"].endswith(CHECK_PORK)
    assert "Before carving" not in step(cook(marks, oven=oven), m)["detail"]


def test_a_cook_that_is_not_safe_yet_is_never_told_to_carve():
    done, final = [(0, REST), (40, DONE)], [(0, REST), (30, GO), (38, REST)]
    for cut, f, check in (("pork_loin", 145, CHECK_PORK), ("chicken", 165, CHECK_BIRD)):
        s = step(cook(done, cut=cut, sear_min=0), 41, pred(safety="not_yet", peak_temp_f=f - 4.0))
        assert words(s) == ("Served", f"Check for {f}°F before carving", f"{check} {STALLED} Expected peak if left to rest: {f - 4}.0°F.",
                            f"Check for {f}°F before carving")
        s = step(cook(final, cut=cut), 41, pred(safety="not_yet"))
        assert s["name"] == "final_rest" and words(s)[1:] == (f"Check for {f}°F before carving", f"{check} {STALLED}", f"Check for {f}°F before carving")
        assert words(step(cook(final, cut=cut), 41, pred(safety="reached")))[2] == check


@pytest.mark.parametrize("one_spot,said", [("one", "Only one spot was checked."), ("maybe", "Only one spot may have been checked.")])
def test_done_says_when_only_one_spot_was_checked(one_spot, said):   # #647
    s = step(cook([(0, REST), (40, DONE)], cut="chicken", sear_min=0), 41, pred(safety="reached", one_spot=one_spot))
    assert words(s) == ("Served", "Ready to carve", said, f"Ready to carve. {said}")


def test_an_expected_peak_leaves_out_a_sear_that_was_marked():   # #302
    peak = pred(peak_temp_f=128.24)
    assert step(cook([(0, REST), (30, GO), (38, DONE)]), 39, peak)["detail"] == "Expected peak if left to rest: 128.2°F without the sear."
    assert step(cook([(0, REST), (38, DONE)]), 39, peak)["detail"] == "Expected peak if left to rest: 128.2°F."


@pytest.mark.parametrize("marks,oven,m,end,label,headline", [
    ([(0, REST)], HOT, 29.5, 30, "Rest is over", "Sear now"),
    ([(0, REST)], LOW, 29.5, 30, "Rest is over", "Preheat now"),
    ([(0, REST)], None, 29.5, 30, "Rest is over", "Check oven"),
    ([(0, REST), (5, PRE)], HOT, 29.5, 30, "Roast back in for the sear in", "Sear now"),
    ([(0, REST), (5, PRE)], LOW, 29.5, 30, "Roast back in for the sear in", "Keep oven heating to 500°F"),   # only the detail changes
    ([(0, REST), (20, PRE)], None, 34.5, 35, "Roast back in for the sear in", "Check oven"),
    ([(0, REST), (30, GO)], HOT, 37.5, 38, "Sear time is up", "Take roast out now")])
def test_a_page_gets_the_words_for_after_the_step_ends(marks, oven, m, end, label, headline):
    """A page changes them by its own clock, so what it got before must be what the server says once the time has come."""
    eng = cook(marks, oven=oven)
    before, after = step(eng, m), step(eng, end)
    assert before["ends_at"] == at(end) and before["label"] != "Sear time is up"
    assert (before["over"]["label"], before["over"]["headline"]) == (label, headline)
    assert before["over"] == {k: after[k] for k in ("label", "headline", "detail", "line")} and after["over"] is None


def test_a_sear_marked_a_few_minutes_ahead_ends_the_rest_and_says_nothing_early():
    eng = cook([(0, REST), (20, GO)], oven=HOT)
    s = step(eng, 15)
    assert s["name"] == "rest" and s["ends_at"] == at(20) and s["over"] is None and s["label"] == "Rest ends in"
    assert step(eng, 21)["name"] == "sear" and step(eng, 21)["ends_at"] == at(28)
    eng.events.pop()                                       # taken back
    assert step(eng, 21)["ends_at"] == at(30) and step(eng, 21)["headline"] == "Sear at {" + at(30).isoformat() + "}"


def test_marking_the_preheat_or_the_sear_again_restarts_the_clock():   # #299
    eng = cook([(0, REST), (32, PRE), (33, GO), (34, PRE)])
    assert step(eng, 35)["ends_at"] == at(49) == step_dues(eng)["heated"]
    eng.add_event(PhaseEvent(at(41), GO))
    assert step(eng, 42)["ends_at"] == at(49) == step_dues(eng)["sear-out"] and step(eng, 42)["label"] == "Out of the oven in"


def test_the_step_and_the_alarms_change_at_the_same_moment():
    """Every half minute of several cooks: an alarm for the end of a step comes exactly when the step says it is over."""
    for oven in (None, HOT, LOW):
        for plan in ({}, {"dinner_time": at(75)}):
            eng, fired = cook([(0, REST), (10, PRE)], oven=oven, **plan), {}
            for m in range(0, 160):
                raised = [k for *_, k in step_alerts(eng, at(m / 2), fired)]
                s = step(eng, m / 2)
                if "sear-in" in raised:
                    assert s["headline"] in ("Sear now", "Check oven") and s["ends_at"] <= at(m / 2)
                if s["headline"] in ("Sear now", "Check oven"):
                    assert "sear-in" in fired
            eng, fired = cook([(0, REST), (30, GO)], oven=oven, **plan), {}
            for m in range(60, 100):
                step_alerts(eng, at(m / 2), fired)
                assert ("sear-out" in fired) is (step(eng, m / 2)["label"] == "Sear time is up")


def test_times_in_the_words_can_be_read_back():
    for m, marks in ((5, [(0, REST)]), (32, [(0, REST), (30, GO)])):
        s = step(cook(marks, oven=HOT), m)
        assert [datetime.fromisoformat(t) for t in re.findall(r"\{([^}]*)\}", s["headline"])] == [s["ends_at"]]
