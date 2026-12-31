"""Cook alerts (#51), the pull and the steps after it: when they fire, once each, and when they re-arm."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from roastcmd import planner
from roastcmd.alerts import (Kitchen, ReadingRequests, ended_steps, first_reading_request, no_meat_reading, possible_steps,
                           pull_alerts, step_alerts, step_dues)
from roastcmd.engine import CookEngine
from roastcmd.models import CookPlan, Note, Phase, PhaseEvent, Prediction, ProbeRole, Reading, Roast, Status
from roastcmd.physics import c2f, default_params, f2c, simulate
from roastcmd.server.app import schedule_for

# Written out, not imported from roastcmd/words.py: a wrong edit to a shared line must fail here.
PULL_FIRST = "Pull roast now and confirm meat temperature with a thermometer you trust."
PULL = "Pull roast now and mark it pulled."
PULL_DOUBT = "Check center with another thermometer before you pull. Probe move suspected."
CHECK_CENTER = "Check center with a thermometer and enter reading."
SEAR = "Take meat probe out, put roast in oven, and mark the sear."
CARVE = {"pork_loin": "Before carving, check the thickest part with a thermometer you trust. It must read 145 F or higher.",
         "chicken": "Before carving, check the thickest breast and thigh with a thermometer you trust. Both must read 165 F or higher."}
HEAT = "Heat oven to 500 F for the sear and mark the preheat."
HEAT_UNKNOWN = f"{HEAT} If oven is already at 500 F, take meat probe out, put roast in oven, and mark the sear."
SEAR_WHEN = "When oven is at 500 F, take meat probe out, put roast in oven, and mark the sear."

T0 = datetime(2026, 12, 24, 16, 0, tzinfo=timezone(timedelta(hours=-8)))


PULL_DUE = {"reading": True, "doubt": False, "estimated": False, "past_f": 0.0, "read_at": None}


def pred(left_min, due=None, at=T0):
    pull = None if left_min is None else at + timedelta(minutes=left_min)
    return Prediction(computed_at=at, status=Status.ON_TRACK,
                      pull_time=pull, pull_time_lo=pull, pull_time_hi=pull, dinner_ready_time=None,
                      minutes_vs_target=None, recommendation=None, fitted_params={"pull_due": due})


def run(lefts, phase=Phase.LOW_ROAST):
    fired, alarms, out = set(), {}, []
    for x in lefts:
        p = pred(*x) if isinstance(x, tuple) else pred(x)
        out.append([(level, text) for level, text, _ in pull_alerts(p, phase, fired, alarms, 118.0)])
    return out


def test_warns_at_15_then_5_minutes_once_each():
    out = run([40, 20, 14, 12, 6, 4.5, 3])
    assert [len(o) for o in out] == [0, 0, 1, 0, 0, 1, 0]
    assert out[2][0][0] == "warn" and out[2][0][1] == "Pull roast in 14 min."
    assert out[5][0][1] in ("Pull roast in 5 min.", "Pull roast in 4 min.")


def test_a_first_forecast_inside_5_minutes_gives_one_warning_not_two():
    out = run([3, 2])
    assert [len(o) for o in out] == [1, 0]


def test_pull_now_is_an_alarm_and_ends_the_warnings():
    out = run([20, (0, PULL_DUE), 0, 0])
    assert out[1] == [("alarm", "Pull roast now and confirm meat temperature with a thermometer you trust.")]
    assert out[2:] == [[], []]


def test_pull_now_that_goes_away_and_comes_back_sounds_again():
    """A silent cooler probe can raise PULL NOW early; when it is heard again the note goes, and the
    real PULL NOW must still sound."""
    now = (0, PULL_DUE)
    out = run([30, now, now, 6, 3, now, now])
    assert [len(o) for o in out] == [0, 1, 0, 0, 0, 1, 0]
    assert out[1][0][0] == "alarm" and out[5][0][0] == "alarm"


def test_a_slipping_forecast_warns_again():
    out = run([14, 30, 14])
    assert [len(o) for o in out] == [1, 0, 1]


def test_small_wobbles_do_not_rewarn():
    out = run([14, 20, 13])  # 20 is inside 15 + REARM_MIN
    assert [len(o) for o in out] == [1, 0, 0]


@pytest.mark.parametrize("phase", [Phase.SETUP, Phase.REST, Phase.SEAR, Phase.DONE])
def test_only_during_the_low_roast(phase):
    assert run([14, (0, PULL_DUE)], phase) == [[], []]


def test_no_forecast_no_warning():
    assert run([None]) == [[]]


def below(m, read):
    """A prediction at minute m with a fresh reading below the pull."""
    p = pred(20, at=at(m))
    p.fitted_params["coolest_f"] = read
    return p


def due(m, read=None, est=None, read_min=0.0, pull=160.0, doubt=False):
    """A prediction at minute m: the pull is due from a reading, or with only an estimate."""
    reading = read is not None and read >= pull
    guess = not reading or read_min > 3
    p = pred(0, at=at(m))
    est = read if est is None else est
    p.fitted_params["coolest_f"] = read
    p.fitted_params["pull_due"] = {"reading": reading, "doubt": doubt,
                                   "read_at": None if read is None else at(m - read_min).isoformat(), "estimated": guess, "past_f": (est if guess else read) - pull,
                                   "estimate_f": est, "read_f": read, "read_min": None if read is None else read_min, "since": None}
    return p


class Pull:
    def __init__(self):
        self.fired, self.alarms = set(), {}

    def __call__(self, p, pull=160.0, phase=Phase.LOW_ROAST):
        return [(text, i) for level, text, i in pull_alerts(p, phase, self.fired, self.alarms, pull) if level == "alarm"]


@pytest.mark.scenario(173)
def test_a_missed_pull_alarm_repeats_with_the_reading_now():   # #196
    go = Pull()
    got = {m: a[0] for m in range(0, 16) if (a := go(due(m, 161 + m)))}
    assert list(got) == [0, 5, 10, 15]
    assert got[15][0] == PULL
    assert len({i for _, i in got.values()}) == 1   # one id, so that silencing one silences the rest
    assert go(due(20, 181), phase=Phase.REST) == []


def test_a_silenced_pull_alarm_stays_silent_through_a_wobble_but_not_for_a_new_target():
    go = Pull()
    first = go(due(0, 160))[0][1]
    go.alarms["pull-now"].silenced = True
    assert not any(go(due(m, 160 + m)) for m in range(1, 30))
    assert go(pred(1, at=at(30))) == [] and go(due(32, 160)) == []   # the reading fell below the pull and came back
    go(pred(20, at=at(33)))
    again = go(due(34, 170, pull=170), pull=170)      # the cook chose a hotter pull, and the roast is there
    assert len(again) == 1 and again[0][1] != first
    go.alarms["pull-now"].silenced = True
    go(pred(20, at=at(35)))                           # well below the pull for a while, then really there
    assert len(go(due(50, 170, pull=170), pull=170)) == 1


@pytest.mark.parametrize("silenced", [False, True])
def test_a_pull_alarm_keeps_its_id_through_a_short_dip(silenced):
    """A view-only screen can only remember the id, so a reading that hovers at the pull must not make a new one."""
    go = Pull()
    first = go(due(0, 160))[0][1]
    go.alarms["pull-now"].silenced = silenced
    got = {m: a[0][1] for m in range(1, 40) if (a := go(below(m, 159) if m % 2 else due(m, 160)))}
    assert set(got.values()) == (set() if silenced else {first})
    if not silenced:
        assert list(got) == list(range(2, 40, 2))   # nobody told the server: it still sounds as soon as the pull is reached again


@pytest.mark.parametrize("dip", [[(1, 157.9)], [(m, 159) for m in range(1, 7)]])
def test_a_pull_alarm_after_a_real_dip_is_a_new_one(dip):
    """Clearly below the pull, or below it for 5 min: no screen has silenced the alarm that comes next."""
    go = Pull()
    first = go(due(0, 160))[0][1]
    assert not any(go(below(*x)) for x in dip)
    assert [i != first for _, i in go(due(dip[-1][0] + 1, 160))] == [True]


@pytest.mark.parametrize("silenced", [False, True])
@pytest.mark.parametrize("to", [122.0, 128.0])
def test_a_changed_pull_starts_a_new_alarm_while_the_old_one_still_holds(to, silenced):
    go = Pull()
    first = go(due(0, 131, pull=125), pull=125)[0][1]
    go.alarms["pull-now"].silenced = silenced
    assert go(due(1, 131, pull=126), pull=126) == []   # a small change is not a new alarm
    again = go(due(2, 131, pull=to), pull=to)
    assert len(again) == 1 and again[0][1] != first and again[0][0] == PULL_FIRST


def test_a_check_after_a_newer_reading_has_a_new_id_even_if_the_server_was_not_told_of_a_silence():
    """Else a view-only screen that silenced the first request would never sound for the later ones."""
    go = Pull()
    first = go(due(0, 113, est=119, read_min=5, pull=118), pull=118)[0][1]
    assert go(due(10, 113, est=120, read_min=15, pull=118), pull=118)[0][1] == first   # the same gap: the same request
    assert go(below(12, 113), pull=118) == []
    assert go(due(16, 113, est=119, read_min=4, pull=118), pull=118) == []              # never within 10 min of the last
    ids = [i for m in range(17, 41) for _, i in go(due(m, 113, est=119, read_min=m - 12, pull=118), pull=118)]
    assert len(ids) == 3 and len(set(ids)) == 1 and ids[0] != first


@pytest.mark.scenario(177)
@pytest.mark.parametrize("back", [2, 6, 12])
@pytest.mark.parametrize("silenced_at", [1, 30])
def test_a_silenced_check_asks_again_when_the_probe_comes_back_and_dies_again(back, silenced_at):
    """The silence is for the readings that were missing then, not for the rest of the roast."""
    go, got = Pull(), []
    for m in range(0, 120):
        start = silenced_at + 2
        if start <= m < start + back:
            got += [(m, x) for x in go(below(m, 113), pull=118)]
            continue
        last = -5 if m < start else start + back - 1
        # the engine calls a probe silent after 3 min
        p = below(m, 113) if last >= 0 and m - last <= 3 else due(m, 113, est=119 + m / 5, read_min=m - last, pull=118)
        got += [(m, x) for x in go(p, pull=118)]
        if m == silenced_at:
            go.alarms["check"].silenced = True
            silenced = go.alarms["check"].id
    after = [(m, i) for m, (_, i) in got if m > silenced_at]
    first = max(silenced_at + 2 + back + 3, ([m for m, _ in got if m <= silenced_at][-1]) + 10)
    assert after[0][0] == first and all(b[0] - a[0] == 10 for a, b in zip(after, after[1:])) and after[-1][0] > 105
    assert silenced not in {i for _, i in after}   # a new id: the browsers remember the silenced one


def test_a_silenced_check_stays_silent_while_the_estimate_wobbles_and_no_reading_comes():
    go = Pull()
    go(due(0, 113, est=118.1, read_min=5, pull=118), pull=118)
    go.alarms["check"].silenced = True
    for m in range(1, 60):
        assert go(below(m, 113) if m % 7 == 0 else due(m, 113, est=118.1, read_min=5 + m, pull=118), pull=118) == []


@pytest.mark.scenario(173)
def test_a_silenced_pull_alarm_sounds_again_after_a_clearly_lower_reading():
    """A cooler probe was silent, the cook silenced the early alarm, and that probe came back for a moment."""
    go = Pull()
    go(due(0, 161))
    go.alarms["pull-now"].silenced = True
    assert go(due(1, 162)) == [] and go(below(2, 159)) == [] and go(due(3, 161)) == []   # a wobble
    assert go(below(4, 150)) == []
    assert len(go(due(5, 162))) == 1


def test_silencing_a_doubtful_alarm_does_not_silence_the_real_one():
    go = Pull()
    text, doubtful = go(due(0, 170, est=100, doubt=True))[0]
    assert text == PULL_DOUBT
    go.alarms["pull-doubt"].silenced = True
    assert not any(go(due(m, 170, est=100 + m, doubt=True)) for m in range(1, 60))
    real = {m: a[0][1] for m in range(60, 71) if (a := go(due(m, 170, est=160 + (m % 2) * -1, doubt=True)))}
    assert list(real) == [60, 65, 70] and doubtful not in real.values()   # the estimate got there; its wobble changes nothing


def test_the_alarm_comes_from_the_flags_not_from_the_words_of_a_note():   # #205, #561
    go = Pull()
    p = due(0, 170, est=100, doubt=True)
    p.notes = [Note("PULL NOW: the coolest probe reads 170 F, check where its tip is.", "pull-doubt", "alarm")]   # no "may have moved"
    text = go(p)[0][0]
    assert text == PULL_DOUBT
    plain = due(0, 170, est=170)    # a trusted probe: the same alarm is a plain pull now
    assert Pull()(plain)[0][0] == PULL_FIRST
    reworded = due(0, 170, est=170)
    reworded.notes = [Note("The probe may have moved, says this text.", "pull-now", "alarm")]   # the words alone do not make it doubtful
    assert Pull()(reworded)[0][0] == PULL_FIRST
    early = pred(60)
    early.notes = [Note("PULL NOW: only words.", "resting")]
    assert Pull()(early) == []


@pytest.mark.parametrize("jumped", [False, True])
def test_every_pull_note_from_a_reading_comes_with_the_flag_the_alarm_goes_by(jumped):
    """#561: the alarm no longer falls back to the words "PULL NOW", so the engine must set `pull_due.reading` with the note,
    also for a probe that may have moved, whose note says CHECK NOW."""
    eng = CookEngine(Roast(9.6, 9.5, 23.0, ribs=4, start_temp_f=38), CookPlan(pull_temp_f=118))
    eng.add_event(PhaseEvent(at(0), Phase.LOW_ROAST, 250.0))
    for m in range(0, 101, 5):
        eng.add_reading(Reading(at(m), "m1", ProbeRole.MEAT, 38 + m * (0.4 if jumped else 0.79), "rtl_433"))
    before = eng.predict(at(100))
    assert before.fitted_params["pull_due"] is None and Pull()(before, 118) == []
    eng.add_reading(Reading(at(102), "m1", ProbeRole.MEAT, 119.0, "rtl_433"))
    p = eng.predict(at(102))
    assert [n.code for n in p.notes if n.level == "alarm"] == ["pull-doubt" if jumped else "pull-now"]
    due = p.fitted_params["pull_due"]
    assert due["reading"] is True and due["doubt"] is jumped
    told = pull_alerts(p, Phase.LOW_ROAST, set(), {}, 118)
    assert [(level, i.startswith("pull-doubt-" if jumped else "pull-now-")) for level, _, i in told] == [("alarm", True)]


def test_a_repeated_alarm_keeps_the_doubt_about_a_probe_that_may_have_moved():
    go = Pull()
    go(due(0, 161, doubt=True))
    text = go(due(5, 165, doubt=True))[0][0]
    assert text == PULL_DOUBT


def test_an_old_reading_is_never_called_the_reading_now():
    """A typed reading at the pull, or a probe that died just after it: repeated less often, and as the last reading."""
    go = Pull()
    got = {m: a[0][0] for m in range(0, 21) if (a := go(due(m, 161, est=161 + m, read_min=m)))}
    assert list(got) == [0, 10, 20]
    assert got[20] == "Confirm roast still in oven. No meat reading for 20 min."


@pytest.mark.scenario(174, 177)
def test_a_check_is_asked_for_as_an_estimate_and_silencing_it_does_not_silence_the_pull():   # #195
    go = Pull()
    got = {m: a[0][0] for m in range(0, 21) if (a := go(due(m, 120, est=125 + m / 2, read_min=5 + m, pull=125)))}
    assert list(got) == [0, 10, 20]
    assert got[0] == "Check center with a thermometer and enter reading. No meat reading for 5 min."
    go.alarms["check"].silenced = True
    assert go(due(40, 120, est=140, read_min=45, pull=125)) == []
    assert go(due(41, 126, pull=125))[0][0] == PULL_FIRST


def test_a_probe_that_comes_and_goes_does_not_ask_for_a_check_each_time():
    go, asked = Pull(), []
    for m in range(0, 30):
        # heard for one minute in every five
        asked += [m] * len(go(pred(2, at=at(m)) if m % 5 == 0 else due(m, 124, est=125.2, read_min=4, pull=125)))
    assert asked == [1, 11, 21]


# ---------------------------------------------------------------- after the pull (step_alerts)
def cook(rest=15, preheat=15, sear=3, cut="tri_tip", pull=0):
    """A roast pulled at T0. Minutes below are from T0."""
    eng = CookEngine(Roast(2.4, 11, 13.5, bone_in=False, cut=cut),
                     CookPlan(rest_min=rest, sear_preheat_min=preheat, sear_min=sear, sear_oven_f=500))
    eng.add_event(PhaseEvent(at(-90), Phase.LOW_ROAST, 225.0))
    if pull is not None:
        eng.add_event(PhaseEvent(at(pull), Phase.REST))
    return eng


def at(m):
    return T0 + timedelta(minutes=m)


def mark(eng, phase, m, sp=None):
    e = PhaseEvent(at(m), phase, sp)
    eng.add_event(e)
    return e


def air(eng, m, f, source="rtl_433"):
    eng.add_reading(Reading(at(m), "tp07s-1", ProbeRole.AMBIENT, f, source))


def steps(eng, minutes, fired=None, kitchen=Kitchen()):
    """[(minute, level, text)] for checks at those minutes."""
    fired = {} if fired is None else fired
    return [(m, level, text) for m in minutes for level, text, _ in step_alerts(eng, at(m), fired, kitchen)]


def test_the_missed_sear_of_2026_12_22():
    """Preheat marked with the pull, the oven hot before the rest ends, the sear marked and never ended."""
    eng = cook()
    mark(eng, Phase.SEAR_PREHEAT, 0)
    for m in range(0, 20):
        air(eng, m, min(500, 225 + 25 * m))
    out = steps(eng, range(0, 17))
    assert [(m, lv) for m, lv, _ in out] == [(15, "alarm")]
    assert out[0][2] == SEAR
    mark(eng, Phase.SEAR, 16)
    out = steps(eng, [16, 18.9, 19, 19.1, 25, 60])
    assert [(m, lv) for m, lv, _ in out] == [(19, "alarm")]
    assert out[0][2] == "Take roast out now. Sear time is up."


def test_preheat_is_warned_about_once_when_due_and_not_marked():
    out = steps(cook(rest=30), range(0, 30))
    assert [(m, lv) for m, lv, _ in out] == [(15, "warn")]
    assert out[0][2] == HEAT
    # due at the pull itself: a moment to put the roast down first
    assert [m for m, *_ in steps(cook(rest=15), range(0, 15))] == [2]
    marked = cook(rest=30)
    mark(marked, Phase.SEAR_PREHEAT, 10)      # marked before it was due: no warning
    assert steps(marked, range(0, 30)) == []


def test_preheat_never_marked_and_no_probe_is_an_alarm_when_the_rest_ends():
    eng = cook(rest=30)
    out = steps(eng, range(16, 60))
    assert [(m, lv) for m, lv, _ in out] == [(16, "warn"), (30, "alarm")]
    assert out[1][2] == HEAT_UNKNOWN


def test_preheat_never_marked_but_the_probe_says_hot():
    eng, fired = cook(rest=30), {}
    for m in range(0, 40):
        air(eng, m, 495)
    out = steps(eng, range(0, 36), fired)
    assert [(m, lv) for m, lv, _ in out] == [(30, "alarm")] and out[0][2] == SEAR
    mark(eng, Phase.SEAR_PREHEAT, 35)   # marked late, after the alarm: nothing to repeat
    assert steps(eng, range(36, 40), fired) == []


def test_oven_not_hot_when_the_rest_ends_waits_then_says_so_then_sears():
    eng, fired = cook(), {}
    mark(eng, Phase.SEAR_PREHEAT, 5)          # planned to be hot at 20
    for m in range(5, 27):
        air(eng, m, 400)
    out = steps(eng, range(5, 27), fired)
    assert [(m, lv) for m, lv, _ in out] == [(25, "alarm")]
    assert out[0][2] == ("Check oven. It reads 400 F and should be at 500 F. If it has stopped climbing, take meat probe out, "
                         "put roast in oven, and mark the sear.")
    for m in range(27, 40):
        air(eng, m, 490)
    out = steps(eng, range(27, 40), fired)
    assert [m for m, *_ in out] == [27] and out[0][2] == SEAR


@pytest.mark.parametrize("probe", ["none", "silent"])
def test_no_oven_probe_goes_by_the_planned_preheat(probe):
    eng = cook()
    mark(eng, Phase.SEAR_PREHEAT, 5)
    if probe == "silent":
        air(eng, 6, 300)      # and nothing since: an old reading must not hold the alarm back
    out = steps(eng, range(5, 60))
    assert [(m, lv) for m, lv, _ in out] == [(20, "alarm")]
    assert out[0][2] == SEAR_WHEN


def test_a_cycling_oven_counts_as_hot_and_a_set_point_the_cook_chose_is_used():
    eng = cook()
    mark(eng, Phase.SEAR_PREHEAT, 0, 450)     # dialed 450, not the plan's 500
    for m, f in ((10, 440), (12, 452), (14, 425), (15, 422)):
        air(eng, m, f)
    assert [m for m, *_ in steps(eng, range(0, 18))] == [15]


def test_no_sear_gets_only_rest_over():
    eng = cook(rest=20, sear=0)
    out = steps(eng, range(0, 90))
    assert [(m, lv) for m, lv, _ in out] == [(20, "warn")] and out[0][2] == "Carve when you are ready. Rest is over."


@pytest.mark.parametrize("cut", ["chicken", "pork_loin"])
def test_a_cut_with_a_safe_temperature_is_told_to_check_never_that_it_is_safe(cut):
    eng = cook(rest=20, sear=0, cut=cut)
    assert steps(eng, [20])[0][2] == f"Rest is over. {CARVE[cut]}"
    eng = cook(rest=20, cut=cut)
    mark(eng, Phase.SEAR, 25)
    text = steps(eng, [60])[0][2]
    assert text == f"Take roast out now. Sear time is up. {CARVE[cut]}"


def test_undo_and_a_new_time_for_the_sear():
    eng, fired = cook(), {}
    e = mark(eng, Phase.SEAR, 16)
    assert [m for m, *_ in steps(eng, [18, 19, 20], fired)] == [19]
    eng.events.remove(e)
    mark(eng, Phase.SEAR, 15)                 # corrected to earlier: it was up already, and that was said
    assert steps(eng, [21, 22], fired) == []
    eng.events.remove(eng.events[-1])
    mark(eng, Phase.SEAR, 22)                 # the real sear, later: it is told again
    assert [m for m, *_ in steps(eng, [22, 24, 25, 26], fired)] == [25]
    eng.events.remove(eng.events[-1])
    mark(eng, Phase.SEAR, 30)                 # entered late, already over, but never announced
    assert [m for m, *_ in steps(eng, [40, 41], fired)] == [40]


def test_a_longer_rest_tells_again_and_a_shorter_one_does_not():
    eng, fired = cook(), {}
    mark(eng, Phase.SEAR_PREHEAT, 0)
    for m in range(0, 60):
        air(eng, m, 500)
    assert [m for m, *_ in steps(eng, range(0, 18), fired)] == [15]
    eng.plan.rest_min = 25
    assert [m for m, *_ in steps(eng, range(18, 30), fired)] == [25]
    eng.plan.rest_min = 10
    assert steps(eng, range(30, 40), fired) == []


def test_undoing_the_pull_stops_the_steps():
    eng, fired = cook(), {}
    eng.events.pop()
    assert steps(eng, range(0, 60), fired) == [] and fired == {}


def test_the_text_says_which_roast_and_names_one_still_roasting():
    out = steps(cook(rest=30), [15, 30], kitchen=Kitchen("2.4 lb roast", ("Top loin",)))
    assert all(t.startswith("2.4 lb roast: ") and "If Top loin is still in this oven, don't turn it up. Heat oven" in t for *_, t in out)


# ---------------------------------------------------------------- the forecast and its note agree with the alerts (#219)
def forecast(eng, m):
    """(the note about the oven, or None when only an alarm gives the step; minutes from T0 to dinner ready) at minute m."""
    p = eng.predict(at(m))
    note = next((n for n in p.notes if "oven" in n.lower() or n.startswith(("Preheating", "Sear at", "Resting"))), None)
    return note, (p.dinner_ready_time - T0).total_seconds() / 60


def test_unmarked_preheat_with_a_hot_oven_needs_no_preheat():
    eng = cook()
    for m in range(0, 17):
        air(eng, m, 495)
    note, ready = forecast(eng, 10)
    assert note == "Resting: 5 min left. Sear at 4:15 PM." and ready == 18
    note, ready = forecast(eng, 16)      # the steps in the issue: was 34
    assert note is None and ready == 19
    assert [(m, lv) for m, lv, _ in steps(eng, [14, 16])] == [(16, "alarm")]
    sched = {s["phase"]: s["start"] for s in schedule_for(eng, eng.predict(at(16)))}
    assert sched["sear"] == at(16) and sched["done"] == at(19)


@pytest.mark.parametrize("temps", [{}, {0: 495, 5: 495}, {-1: 495}, {m: 225 for m in range(17)}],
                         ids=["no probe", "silent", "only before the pull", "low"])
def test_unmarked_preheat_without_a_hot_oven_still_adds_one(temps):
    eng = cook()
    for m, f in temps.items():
        air(eng, m, f)
    note, ready = forecast(eng, 16)
    assert note == (HEAT if 16 in temps else None) and ready == 16 + 15 + 3
    assert steps(eng, [16])[0][2] == (HEAT if 16 in temps else HEAT_UNKNOWN)


def test_an_oven_hot_from_the_roast_counts_until_it_has_cooled():
    eng = cook(rest=30)
    for m in range(0, 31):
        air(eng, m, 500 - 6 * m)         # roasted at 500 and switched off at the pull: below 485 after 2 min
    assert "Sear at 4:30 PM" in forecast(eng, 5)[0] and forecast(eng, 5)[1] == 33
    note, ready = forecast(eng, 30)
    assert note == HEAT and ready == 48
    assert steps(eng, [30])[0][2] == HEAT


def test_a_marked_preheat_forecast_uses_the_same_check_as_the_alert():
    eng = cook()
    mark(eng, Phase.SEAR_PREHEAT, 0, 450)     # dialed 450, not the plan's 500, and cycling
    for m, f in ((5, 330), (10, 440), (12, 452), (14, 425), (16, 422)):
        air(eng, m, f)
    assert forecast(eng, 5) == ("Preheating for the sear.", 18)
    assert forecast(eng, 12) == ("Sear at 4:15 PM.", 18)
    assert forecast(eng, 16) == (None, 19)
    assert steps(eng, [16])[0][2] == SEAR
    note, ready = forecast(eng, 25)           # silent since 16, and the planned preheat is over
    assert note is None and ready == 28
    assert steps(eng, [25])[0][2] == SEAR_WHEN.replace("500", "450")


def test_a_hot_oven_changes_nothing_without_a_sear():
    eng = cook(rest=20, sear=0)
    air(eng, 9, 495)
    p = eng.predict(at(10))
    assert p.dinner_ready_time == at(20) and not any("oven" in n.lower() or "sear" in n.lower() for n in p.notes)


@pytest.mark.parametrize("source", ["rtl_433", "manual"])
def test_marking_the_preheat_of_a_hot_oven_keeps_it_hot(source):
    eng = cook()
    for m in range(0, 17) if source == "rtl_433" else [12]:
        air(eng, m, 495, source)
    assert forecast(eng, 16)[1] == 19
    mark(eng, Phase.SEAR_PREHEAT, 16)
    assert forecast(eng, 16) == (None, 19)
    assert [m for m, *_ in steps(eng, [16])] == [16]


@pytest.mark.parametrize("source", ["rtl_433", "manual"])
def test_marking_the_preheat_of_an_oven_that_is_not_hot_counts_from_the_mark(source):
    eng = cook()
    air(eng, 15, 300, source)
    mark(eng, Phase.SEAR_PREHEAT, 16)
    assert forecast(eng, 16) == ("Preheating for the sear.", 34) and steps(eng, [16]) == []
    air(eng, 20, 490, source)
    assert forecast(eng, 20) == (None, 23) and [m for m, *_ in steps(eng, [20])] == [20]


@pytest.mark.parametrize("now_f, hot", [(425, True), (424, False), (300, False)])
@pytest.mark.parametrize("marked", [False, True])
def test_an_oven_far_below_sear_temperature_is_no_longer_hot(now_f, hot, marked):
    eng = cook()
    if marked:
        mark(eng, Phase.SEAR_PREHEAT, 2)
    air(eng, 14, 495)
    air(eng, 16, now_f)
    note, ready = forecast(eng, 16)
    assert (note is None) is hot
    assert ready == (19 if hot else 20 if marked else 34)    # marked at 2: planned to be hot at 17
    assert any(t == SEAR for *_, t in steps(eng, [16])) is hot


@pytest.mark.parametrize("source, minutes", [("rtl_433", 3), ("manual", 10)])
def test_how_long_an_oven_reading_counts_in_the_forecast(source, minutes):
    eng = cook()
    air(eng, 15, 495, source)
    assert forecast(eng, 15 + minutes)[1] == 15 + minutes + 3
    assert forecast(eng, 15 + minutes + 1)[1] == 15 + minutes + 1 + 15 + 3


def requests(minutes, pull, lo=None, unread=lambda m: True, asks=None):
    """The minutes at which a first reading is asked for. ``pull`` and ``lo``: minute of the forecast, or a function of now."""
    asks = ReadingRequests() if asks is None else asks
    pull_at = pull if callable(pull) else lambda m: pull
    lo_at = lo if callable(lo) else lambda m: pull_at(m) - 20 if lo is None else lo
    return [m for m in minutes
            if first_reading_request(at(m), at(0), at(pull_at(m)), at(lo_at(m)), "None yet." if unread(m) else None, asks) is not None]


def test_a_first_reading_is_asked_for_halfway_and_before_the_early_end():   # #231
    assert requests(range(0, 100), 100) == [50, 65]
    assert requests(range(0, 600), 600, 500) == [300, 485]   # a long cook: still only two


@pytest.mark.parametrize("pull, asked", [(30, []), (45, []), (50, [20]), (60, [25]), (75, [38])])
def test_a_short_cook_is_asked_once_at_most_and_never_right_after_roast_in(pull, asked):
    assert requests(range(0, pull), pull) == asked


def test_a_forecast_that_moves_does_not_repeat_a_request():
    later = requests(range(0, 200), lambda m: 100 if m < 70 else 200)
    assert later == [50, 65]
    wobbling = requests(range(0, 100), lambda m: 100 + (12 if m % 2 else -12))
    assert len(wobbling) == 2 and wobbling[1] - wobbling[0] >= 15
    earlier = requests(range(0, 100), lambda m: 200 if m < 60 else 100)   # both moments are over at once
    assert earlier == [60]   # 25 min to the pull from 75 on: the warnings ask


def test_no_request_while_there_is_a_reading_nor_at_once_when_it_is_removed():
    assert requests(range(0, 100), 100, unread=lambda m: False) == []
    assert requests(range(0, 100), 100, unread=lambda m: not 40 <= m < 55) == [65]   # there at 50, removed at 55
    assert requests(range(0, 100), 100, unread=lambda m: not 40 <= m < 70) == []


def test_a_request_never_reads_like_a_measurement_or_says_the_food_is_safe():
    eng = cook()
    for typed in (False, True):
        if typed:
            eng.add_reading(Reading(at(-89), "manual-meat-1", ProbeRole.MEAT, 38, "manual"))
        text = first_reading_request(at(-40), at(-90), at(10), at(-10), no_meat_reading(eng, at(-40)), ReadingRequests())
        assert text == f"{CHECK_CENTER} No meat reading for {49 if typed else 50} min."   # from the last one, or from when it went in


def test_what_counts_as_a_meat_reading():
    eng = cook()                        # in at -90
    now = at(-20)
    eng.add_reading(Reading(at(-95), "manual-meat-1", ProbeRole.MEAT, 38, "manual"))   # the start temperature
    eng.add_reading(Reading(at(-30), "tp12-0", ProbeRole.AMBIENT, 250, "rtl_433"))
    assert no_meat_reading(eng, now) == "No meat reading for 70 min."
    eng.add_reading(Reading(at(-71), "manual-meat-1", ProbeRole.MEAT, 40, "manual"))   # typed 19 min in: still the start
    assert no_meat_reading(eng, now) == "No meat reading for 51 min."
    late = cook()
    late.add_reading(Reading(at(-70), "manual-meat-1", ProbeRole.MEAT, 45, "manual"))
    assert no_meat_reading(late, now) is None
    eng.add_reading(Reading(at(-89), "tp08s-1", ProbeRole.MEAT, 38, "rtl_433"))        # a probe counts from the start
    assert no_meat_reading(eng, now) is None


def test_the_pull_warnings_say_that_no_temperature_was_entered():
    for unread in ("No meat reading for 40 min.", None):
        fired = set()
        for left in (14, 4):
            (level, text, _), = pull_alerts(pred(left), Phase.LOW_ROAST, fired, {}, 118.0, unread)
            assert level == "warn"
            assert text == (f"{CHECK_CENTER} Estimated pull in {left} min." if unread else f"Pull roast in {left} min.")


def test_a_check_alarm_is_the_same_with_or_without_the_request():
    for unread in ("None yet.", None):
        (level, _, alarm), = pull_alerts(due(0, est=161), Phase.LOW_ROAST, set(), {}, 160.0, unread)
        assert level == "alarm" and alarm.startswith("check-")


# ---------------------------------------------------------------- what to do about the oven in the rest (#229, #233)
@pytest.mark.parametrize("temps, step", [({}, "check"), ({29: 250}, "heat"), ({2: 250}, "check"), ({29: 495}, "in")],
                         ids=["no probe", "low", "silent", "hot"])
def test_the_rest_note_after_the_rest_puts_the_action_first(temps, step):
    eng = cook(rest=30)
    for m, f in temps.items():
        air(eng, m, f)
    running = forecast(eng, 29.8)[0]
    assert running.startswith("Resting: 1 min left. ") and eng.rest_oven(at(29.8))["rest_over"] is False
    note = forecast(eng, 30)[0]
    assert eng.rest_oven(at(30))["step"] == step and eng.rest_oven(at(30))["rest_over"] is True
    assert note == (HEAT if step == "heat" else None)   # with "in" and "check" the alarm gives the step


def test_a_preheat_marked_before_the_pull():
    eng = cook(rest=20, pull=None)
    mark(eng, Phase.SEAR_PREHEAT, -2, 450)     # not the plan's 500
    mark(eng, Phase.REST, 0)
    assert eng.rest_oven(at(5)) == {"step": "heating", "rest_over": False, "marked": True, "target_f": 450, "oven_f": None,
                                    "rest_end": at(20), "heat_at": None, "tent": False, "cool": False}
    assert "Keep oven heating to 450 F." in forecast(eng, 5)[0]
    assert forecast(eng, 20)[0] is None and steps(eng, [20])[0][2] == SEAR_WHEN.replace("500", "450")
    air(eng, 21, 300)
    assert forecast(eng, 21)[0].startswith("Keep oven heating to 450 F. If it has stopped climbing, take meat probe out")
    air(eng, 22, 440)
    assert forecast(eng, 22)[0] is None and steps(eng, [22])[0][2] == SEAR


def test_rest_oven_also_answers_in_the_preheat_phase():   # #298
    eng = cook(rest=20, pull=None)
    mark(eng, Phase.REST, 0)
    mark(eng, Phase.SEAR_PREHEAT, 5, 450)
    assert eng.rest_oven(at(6)) == {"step": "heating", "rest_over": False, "marked": True, "target_f": 450, "oven_f": None,
                                    "rest_end": at(20), "heat_at": None, "tent": False, "cool": False}
    air(eng, 7, 445)
    assert eng.rest_oven(at(8))["step"] == "in" and eng.rest_oven(at(8))["target_f"] == 450
    assert eng.rest_oven(at(25))["rest_over"] is True
    mark(eng, Phase.SEAR, 26)
    assert eng.rest_oven(at(27)) is None


def test_no_oven_probe_keeps_heating_until_the_planned_preheat_is_over():   # #324: Mike's example
    eng = cook(rest=30, pull=None)
    mark(eng, Phase.REST, 0)
    mark(eng, Phase.SEAR_PREHEAT, 20, 500)
    assert eng.rest_oven(at(31))["step"] == "heating" and forecast(eng, 31)[0] == "Preheating for the sear."
    assert not steps(eng, [31, 34])
    assert eng.rest_oven(at(35))["step"] == "check" and forecast(eng, 35)[0] is None
    assert steps(eng, [35])[0][2] == SEAR_WHEN


def test_an_oven_that_was_hot_and_has_cooled_is_to_be_heated():
    eng = cook()
    air(eng, 14, 495)
    assert eng.rest_oven(at(14))["step"] == "in"
    air(eng, 16, 300)
    assert eng.rest_oven(at(16))["step"] == "heat" and forecast(eng, 16)[0] == HEAT


def test_rest_oven_is_only_for_the_rest_of_a_cook_with_a_sear():
    assert cook(sear=0).rest_oven(at(5)) is None and cook(pull=None).rest_oven(at(5)) is None
    eng = cook(cut="pork_loin")
    assert eng.rest_oven(at(5))["step"] == "heat" and any(n.startswith("NOT SAFE YET") for n in eng.predict(at(5)).notes)
    mark(eng, Phase.SEAR, 6)
    assert eng.rest_oven(at(7)) is None


def test_the_rest_oven_answer_agrees_with_the_alarm_at_every_minute():
    late = False
    for marked in (None, -2, 10, 20):   # not marked, before the pull, during the rest, after the rest (15 min)
        for temps in ({}, {m: 495 for m in range(40)}, {m: 250 for m in range(40)}, {m: 250 + 10 * m for m in range(40)}, {3: 495},
                      {m: min(250 + 20 * m, 470) for m in range(40)}):   # the last one levels off below 485
            eng, fired = cook(pull=None), {}
            if marked is not None:
                mark(eng, Phase.SEAR_PREHEAT, marked)
            mark(eng, Phase.REST, 0)
            for m, f in temps.items():
                air(eng, m, f)
            for m in range(40):
                ro = eng.rest_oven(at(m))
                if ro and not temps and marked is not None and ro["rest_over"]:   # no oven probe: go by the clock (Mike, #324)
                    heated = max(15, marked + 15)
                    assert (ro["step"] == "check") is (m >= heated)
                    if eng.phase_at(at(m)) == Phase.SEAR_PREHEAT:
                        assert (forecast(eng, m)[0] is None) is (m >= heated)
                for *_, text in steps(eng, [m], fired):
                    if text in (SEAR, SEAR_WHEN):
                        assert ro["rest_over"] and ro["step"] == ("in" if text == SEAR else "check")
                    elif text.startswith(HEAT):
                        assert ro["step"] in ("heat", "check") and (text == HEAT or ro["rest_over"])
                    else:
                        assert text.startswith("Check oven. It reads") and ro["step"] == "heating" and ro["rest_over"]
                        assert "If it has stopped climbing" in text and "If it has stopped climbing" in forecast(eng, m)[0][:90]
                        late = True
    assert late


def test_a_sear_taken_back_is_timed_from_the_second_mark():
    """#299: sear marked, roast out again (preheat marked again), sear marked for real. The 8 min run from the
    real sear: no false 'time is up' at the first mark plus 8 min, and the real one still sounds."""
    eng = cook(sear=8)
    mark(eng, Phase.SEAR_PREHEAT, 0)
    mark(eng, Phase.SEAR, 3)               # false start
    mark(eng, Phase.SEAR_PREHEAT, 5)       # taken back out
    mark(eng, Phase.SEAR, 12)              # the real sear
    assert eng.phase_start(Phase.SEAR) == at(12)
    assert eng.phase_start(Phase.SEAR_PREHEAT) == at(0)    # the preheat keeps its first mark
    assert eng.phase_start(Phase.REST) == at(0)
    out = steps(eng, [8.5, 11, 12.5, 15, 19.9, 20, 25])
    assert [(m, lv) for m, lv, _ in out] == [(20, "alarm")]
    assert "Sear time is up." in out[0][2]


def test_a_sear_taken_back_and_not_yet_remarked_has_no_sear_alarm():
    eng = cook(sear=8)
    mark(eng, Phase.SEAR_PREHEAT, 0)
    mark(eng, Phase.SEAR, 3)
    mark(eng, Phase.SEAR_PREHEAT, 5)
    assert eng.phase_start(Phase.SEAR) is None
    assert "sear-out" not in step_dues(eng)
    assert all("Sear time is up" not in t for _, _, t in steps(eng, [11.5, 12, 20, 40]))


def test_a_preheat_marked_again_restarts_its_timers():
    """#299: pull 5, preheat 37, preheat 39. The planned 15 min run from 39, so the preheat is over at 54, not 52.
    The first preheat mark is still the first (callers use it as the pull when none was logged)."""
    eng = cook(rest=20, preheat=15, sear=8, pull=5)
    mark(eng, Phase.SEAR_PREHEAT, 37)
    mark(eng, Phase.SEAR_PREHEAT, 39)
    assert eng.phase_start(Phase.SEAR_PREHEAT) == at(37) and eng.latest_preheat() == at(39)
    assert step_dues(eng)["heated"] == at(54)
    assert eng.post_pull_times(at(5), at(40))[0] == at(39)
    assert eng.post_pull_times(at(5), at(40))[1] == at(54)
    assert eng.rest_oven(at(53))["step"] == "heating" and eng.rest_oven(at(54))["step"] == "check"
    assert [m for m, _, _ in steps(eng, [52, 53, 54, 70], {})] == [54]    # the "no oven reading" sear alarm


def test_a_restarted_preheat_without_a_pull_still_counts_from_its_first_mark_as_the_pull():
    eng = cook(rest=20, preheat=15, sear=8, pull=None)
    mark(eng, Phase.SEAR_PREHEAT, 0)
    mark(eng, Phase.SEAR_PREHEAT, 3)
    assert step_dues(eng)["rest-over"] == at(20)


def test_a_sear_and_a_preheat_marked_for_the_same_minute_keep_their_order():
    """#299: `preheat @14:31` then `sear @14:31` on the command line: the sear stands and its alarm sounds."""
    eng = cook(sear=8)
    mark(eng, Phase.SEAR_PREHEAT, 14)
    mark(eng, Phase.SEAR, 14)
    assert eng.phase_start(Phase.SEAR) == at(14)
    out = steps(eng, [20, 21.9, 22, 30])
    assert [(m, lv) for m, lv, _ in out] == [(22, "alarm")] and "Sear time is up." in out[0][2]


def test_a_preheat_marked_ahead_of_the_sear_gives_no_sear_alarm_and_no_error():
    """#299: the sear is marked now, the preheat for 4 min ahead. No sear to time until a later sear mark."""
    eng = cook(sear=8)
    mark(eng, Phase.SEAR, 10)
    mark(eng, Phase.SEAR_PREHEAT, 14)
    assert eng.phase_start(Phase.SEAR) is None and eng.phase_at(at(12)) == Phase.SEAR
    assert steps(eng, [12, 13]) == []


def test_a_return_to_the_rest_restarts_the_sear():
    """#299: sear 30, rest marked again 32, sear 45: the alarm comes at 45 + 8 = 53, not at 38."""
    eng = cook(sear=8, rest=15, preheat=15)
    mark(eng, Phase.SEAR, 30)
    mark(eng, Phase.REST, 32)
    mark(eng, Phase.SEAR, 45)
    assert eng.phase_start(Phase.SEAR) == at(45)
    assert eng.phase_start(Phase.REST) == at(0)    # the pull keeps its first mark
    out = steps(eng, [31, 38.5, 40, 52.9, 53, 60])
    assert [(m, lv) for m, lv, _ in out if lv == "alarm" and "Sear time is up" in _] == [(53, "alarm")]


def test_the_dinner_time_follows_a_sear_taken_back_and_remarked():
    eng = cook(sear=8, rest=15, preheat=15)
    mark(eng, Phase.SEAR_PREHEAT, 1)
    mark(eng, Phase.SEAR, 3)
    mark(eng, Phase.SEAR_PREHEAT, 5)
    ready = lambda m: (eng.predict(at(m)).dinner_ready_time - T0).total_seconds() / 60
    assert ready(6) == 28          # preheat from 5 -> 20, then 8 min of sear: not 3 + 8 = 11
    mark(eng, Phase.SEAR, 12)
    assert ready(13) == 20         # the sear that stuck, 12 + 8


# ---------------------------------------------------------------- a sear that runs over, and the final rest (#387, #361)
def seared(rest_at=None, sear=8, cut="tri_tip", dinner=60, pull=0, preheat=5):
    """Pulled 0, preheat 5, sear 30, oven at 500 F, dinner at 60 with no buffer, and a rest marked at `rest_at`."""
    eng = cook(rest=30, sear=sear, cut=cut, pull=pull)
    eng.plan.dinner_time, eng.plan.buffer_min = at(dinner), 0
    if preheat is not None:
        mark(eng, Phase.SEAR_PREHEAT, preheat, 500)
    for m in range(10, 100):
        air(eng, m, 500)
    mark(eng, Phase.SEAR, 30)
    if rest_at is not None:
        mark(eng, Phase.REST, rest_at)
    return eng


def ready_at(eng, m):
    """(minutes from T0 to dinner ready, status) at minute m. The server's schedule must agree."""
    p = eng.predict(at(m))
    assert next(s["start"] for s in schedule_for(eng, p) if s["phase"] == "done") == p.dinner_ready_time
    return (p.dinner_ready_time - T0).total_seconds() / 60, p.status


def test_a_sear_that_runs_over_moves_dinner_with_the_clock():   # #387
    eng = seared(sear=5)
    assert ready_at(eng, 31) == (35, Status.AHEAD) and ready_at(eng, 35)[0] == 35
    assert [ready_at(eng, m)[0] for m in (40, 50, 65)] == [40, 50, 65]
    assert ready_at(eng, 65)[1] != Status.AHEAD and ready_at(eng, 90)[1] == Status.BEHIND
    says = lambda m: next(n for n in eng.predict(at(m)).notes if n.startswith("Searing"))
    assert says(35) == "Searing: out at 4:35 PM."
    assert says(35.5) == says(36.5) == "Searing: 1 min over the planned time."
    assert says(50) == "Searing: 15 min over the planned time."
    mark(eng, Phase.DONE, 52)
    assert ready_at(eng, 70)[0] == 52


@pytest.mark.parametrize("marked", [36, 38, 45])   # nearly up (75% of 8 min), up, over
def test_a_rest_marked_once_the_sear_is_done_is_the_final_rest(marked):   # #361
    eng = seared(marked)
    assert eng.phase_start(Phase.SEAR) == at(30) and eng.phase_start(Phase.REST) == at(0)
    assert steps(eng, [marked, marked + .5, 60, 90]) == []
    assert possible_steps(eng, at(marked + 1)) == set()   # after a restart
    for m in (marked, 50, 90):
        assert ready_at(eng, m) == (marked, Status.AHEAD)
        assert eng.rest_oven(at(m)) is None
        notes = eng.predict(at(m)).notes
        assert "Carve when you are ready. Sear is done." in notes
        assert not any(w in n.lower() for n in notes for w in ("oven", "until the sear", "resting"))


@pytest.mark.parametrize("sear, early, late", [(8, 35.9, 36), (3, 32.2, 32.25)])
def test_a_rest_marked_early_in_the_sear_is_a_return_to_the_rest(sear, early, late):
    assert seared(late, sear).phase_start(Phase.SEAR) == at(30)
    eng = seared(early, sear, dinner=35)
    assert eng.phase_start(Phase.SEAR) is None and not eng.final_rest(at(early))
    assert steps(eng, [40])[0][2] == SEAR


def test_the_final_rest_ends_the_sear_alarm_and_an_undo_brings_it_back():
    eng, fired = seared(), {}
    assert [m for m, *_ in steps(eng, [37, 38, 39, 50], fired)] == [38]
    rest = mark(eng, Phase.REST, 51)
    assert ended_steps({"sear-out"}, eng, at(51), fired) == {"sear-out"}
    eng.events.remove(rest)
    assert ended_steps({"sear-out"}, eng, at(52), fired) == set() and ready_at(eng, 52)[0] == 52


def test_a_sear_marked_after_a_final_rest_is_a_new_sear():
    eng = seared(38)
    mark(eng, Phase.SEAR, 45)
    assert eng.phase_start(Phase.SEAR) == at(45) and ready_at(eng, 46)[0] == 53
    assert [m for m, *_ in steps(eng, [46, 52, 53, 60])] == [53]
    mark(eng, Phase.REST, 53)
    assert ready_at(eng, 70)[0] == 53 and eng.final_rest(at(70))


def test_a_preheat_marked_after_the_sear_time_still_takes_the_roast_back_out():
    eng = seared(dinner=35)
    mark(eng, Phase.SEAR_PREHEAT, 40, 500)
    assert eng.phase_start(Phase.SEAR) is None and steps(eng, [41])[0][2] == SEAR


@pytest.mark.parametrize("pull, preheat", [(None, 5), (0, None), (None, None)])
def test_a_final_rest_with_steps_not_marked(pull, preheat):
    eng = seared(38, pull=pull, preheat=preheat)
    assert steps(eng, [38, 60]) == [] and ready_at(eng, 60)[0] == 38


def test_the_final_rest_never_hides_the_safe_temperature():
    eng = seared(38, cut="pork_loin")
    eng.add_reading(Reading(at(20), "m", ProbeRole.MEAT, 138.0, "rtl_433"))
    notes = eng.predict(at(40)).notes
    assert notes[0].startswith("NOT SAFE YET") and CARVE["pork_loin"] in notes[0]
    assert not any("Carve when" in n or "Sear is done" in n for n in notes)
    assert [ready_at(eng, m)[0] for m in (38, 40, 70)] == [38, 40, 70] and ready_at(eng, 70)[1] != Status.AHEAD
    eng.add_reading(Reading(at(41), "m", ProbeRole.MEAT, 147.0, "rtl_433"))
    assert [ready_at(eng, m)[0] for m in (41, 45, 70)] == [41, 41, 41]   # ready when it was safe, not before
    notes = eng.predict(at(41)).notes
    assert notes[0].startswith("Reached 145 F") and f"Sear is done. {CARVE['pork_loin']}" in notes


def test_a_sear_marked_in_a_plan_without_one_still_gives_a_forecast():
    eng = cook(sear=0, cut="pork_loin")
    mark(eng, Phase.SEAR, 5)
    assert eng.predict(at(6)).notes[0].startswith("NOT SAFE YET")


def test_a_roast_that_was_safe_before_the_final_rest_was_ready_when_it_came_out():
    eng = seared(38, cut="pork_loin")
    eng.add_reading(Reading(at(25), "m", ProbeRole.MEAT, 146.0, "rtl_433"))
    assert ready_at(eng, 60)[0] == 38


def test_dinner_waits_for_the_last_probe_or_hand_check_to_be_safe():
    eng = seared(38, cut="pork_loin")
    for m, pid, f, src in [(20, "a", 138, "rtl_433"), (20, "b", 136, "rtl_433"), (41, "a", 146, "rtl_433"), (44, "a", 147, "rtl_433"),
                           (47, "b", 145, "rtl_433"), (50, "b", 146, "rtl_433")]:
        eng.add_reading(Reading(at(m), pid, ProbeRole.MEAT, f, src))
    assert ready_at(eng, 45)[0] == 45 and ready_at(eng, 60)[0] == 47


@pytest.mark.parametrize("first", [36, 41])   # safe before it came out, or on the final rest
def test_a_low_hand_check_on_the_final_rest_moves_dinner_to_the_check_that_clears_it(first):
    eng = seared(38, cut="pork_loin")
    typed = lambda m, f: eng.add_reading(Reading(at(m), "manual-meat-1", ProbeRole.MEAT, f, "manual"))   # noqa: E731
    typed(first, 146)
    assert ready_at(eng, 42)[0] == max(first, 38)
    typed(45, 139)
    assert ready_at(eng, 50)[0] == 50
    typed(56, 146)
    assert ready_at(eng, 70)[0] == 56


@pytest.mark.parametrize("confirmed", [False, True])   # confirming the position (#455) is for the pull, not for "safe"
def test_a_jumped_probe_cleared_on_the_final_rest_stops_dinner_at_its_next_reading(confirmed):
    eng = seared(38, cut="pork_loin")
    for m, pid, f, src in [(1, "a", 126, "rtl_433"), (9, "a", 158, "rtl_433"), (39, "a", 150, "rtl_433"),
                           (46, "manual-meat-2", 149, "manual"), (49, "a", 150, "rtl_433")]:
        eng.add_reading(Reading(at(m), pid, ProbeRole.MEAT, f, src))
    if confirmed:
        eng.add_event(PhaseEvent(at(40), Phase.REST, note="probe_confirmed a"))
        assert eng.final_rest(at(41))   # the confirmation starts no phase
    assert ready_at(eng, 45)[0] == 45 and ready_at(eng, 70)[0] == 49


# ---------------------------------------------------------------- a rest that waits for a later dinner (#398)
def waiting(dinner=75, rest=30, sear=10, **kw):
    """Pulled at 4:00 PM, rest 30, preheat 15, sear 10: the sear would end at 40. Dinner at 75 needs the roast in at 65."""
    eng = cook(rest=rest, sear=sear, **kw)
    eng.plan.dinner_time = None if dinner is None else at(dinner)
    return eng


def rest_ends(eng):
    return (eng.rest_end(at(0)) - T0).total_seconds() / 60


def test_the_preheat_and_the_sear_are_planned_back_from_a_later_dinner():
    eng, fired = waiting(), {}
    ro = eng.rest_oven(at(5))
    assert (ro["step"], ro["rest_over"], ro["rest_end"], ro["heat_at"]) == ("wait", False, at(65), at(50))
    assert forecast(eng, 5)[0] == "Resting: 60 min left. Heat oven to 500 F at 4:50 PM."
    assert ready_at(eng, 5) == (75, Status.ON_TRACK)
    assert eng.post_pull_times(at(0), at(5)) == (at(50), at(65), at(75))
    assert steps(eng, range(50), fired) == []
    assert possible_steps(eng, at(40)) == set() and possible_steps(eng, at(55)) == {"preheat"}   # after a restart
    assert steps(eng, range(50, 65), fired) == [(50, "warn", HEAT)]
    assert eng.rest_oven(at(50))["step"] == "heat" and forecast(eng, 50)[0].endswith(HEAT)
    assert [(m, lv) for m, lv, _ in steps(eng, range(65, 80), fired)] == [(65, "alarm")]


def test_the_notes_alarms_and_schedule_agree_at_every_minute_of_a_stretched_rest():
    for marked in (None, 5, 50, 60):
        for temps in ({}, {m: 495 for m in range(90)}, {m: 250 for m in range(90)}):
            eng, fired = waiting(), {}
            if marked is not None:
                mark(eng, Phase.SEAR_PREHEAT, marked)
            for m, f in temps.items():
                air(eng, m, f)
            for m in range(90):
                ro, out = eng.rest_oven(at(m)), steps(eng, [m], fired)
                assert ro["rest_over"] is (m >= 65)
                assert not out or m >= 50
                assert not any(SEAR in t or t == SEAR_WHEN for *_, t in out) or m >= 65
                assert ro["step"] != "wait" or (m < 50 and "at 4:50 PM" in forecast(eng, m)[0])
                assert eng.post_pull_times(at(0), at(m))[1] >= at(65)
                ready_at(eng, m)


@pytest.mark.parametrize("dinner, rest, ends", [
    (40, 30, 30), (41, 30, 31), (100, 30, 90), (101, 30, 90), (300, 30, 90),   # at most 90 min from the pull
    (300, 120, 120), (125, 120, 120),                                          # a longer planned rest wins, and isn't stretched
    (None, 30, 30), (20, 30, 30), (-60, 30, 30)])                              # no dinner, a late cook, dinner in the past
def test_how_long_a_rest_is_stretched(dinner, rest, ends):
    eng, plain = waiting(dinner, rest), waiting(None, rest)
    assert rest_ends(eng) == ends
    if ends == rest:   # exactly as with no dinner time
        assert step_dues(eng) == step_dues(plain) and eng.rest_oven(at(5)) == plain.rest_oven(at(5))
        assert forecast(eng, 5) == forecast(plain, 5) and eng.post_pull_times(at(0), at(5)) == plain.post_pull_times(at(0), at(5))


@pytest.mark.parametrize("dinner, ends", [(35, 15), (40, 15), (41, 31)])   # rest 15, preheat 30, sear 10: ready at 40
def test_a_preheat_longer_than_the_rest_is_not_an_early_cook(dinner, ends):
    eng, plain = waiting(dinner, 15), waiting(None, 15)
    for e in (eng, plain):
        e.plan.sear_preheat_min = 30
    assert rest_ends(eng) == ends
    if ends == 15:
        assert step_dues(eng) == step_dues(plain) and eng.post_pull_times(at(0), at(5)) == plain.post_pull_times(at(0), at(5))


def test_past_the_limit_the_steps_come_due_and_the_cook_is_still_ahead():
    eng = waiting(dinner=180)
    assert ready_at(eng, 5) == (100, Status.AHEAD) and eng.predict(at(5)).minutes_vs_target == 80
    assert [m for m, *_ in steps(eng, range(100))] == [75, 90]


def test_dinner_moved_later_takes_the_alarm_down_and_it_sounds_again():
    eng, fired = waiting(dinner=40), {}
    assert [(m, lv) for m, lv, _ in steps(eng, range(31), fired)] == [(15, "warn"), (30, "alarm")]
    eng.plan.dinner_time = at(75)
    up = {"preheat", "preheat-missed"}
    assert ended_steps(up, eng, at(31), fired) == up
    assert [(m, lv) for m, lv, _ in steps(eng, range(31, 70), fired)] == [(50, "warn"), (65, "alarm")]
    eng.plan.dinner_time = at(90)   # and once more
    assert ended_steps(up, eng, at(70), fired) == up


def test_dinner_moved_earlier_never_shortens_the_planned_rest():
    eng, fired = waiting(), {}
    assert steps(eng, range(20), fired) == []
    eng.plan.dinner_time = at(30)
    assert rest_ends(eng) == 30 and eng.rest_oven(at(20))["step"] == "heat"
    assert [(m, lv) for m, lv, _ in steps(eng, range(20, 35), fired)] == [(20, "warn"), (30, "alarm")]


@pytest.mark.parametrize("marked", [None, 5])
def test_an_oven_hot_early_is_said_to_be_ready_and_the_roast_waits(marked):
    eng, fired = waiting(), {}
    if marked is not None:
        mark(eng, Phase.SEAR_PREHEAT, marked)
    for m in range(10, 70):
        air(eng, m, 500)
    assert eng.rest_oven(at(20))["step"] == "in" and eng.rest_oven(at(20))["rest_over"] is False
    assert "Oven is hot. Sear at 5:05 PM." in " ".join(eng.predict(at(20)).notes)
    assert ready_at(eng, 20) == (75, Status.ON_TRACK)
    assert steps(eng, range(66), fired) == [(65, "alarm", SEAR)]
    eng.plan.dinner_time = at(90)
    assert ended_steps({"sear-in"}, eng, at(66), fired) == {"sear-in"}


def test_a_preheat_marked_early_gives_no_alarm_before_the_later_sear():
    for temps in ({}, {m: 250 for m in range(90)}):   # no oven probe; an oven that stays low
        eng = waiting()
        mark(eng, Phase.SEAR_PREHEAT, 5)
        for m, f in temps.items():
            air(eng, m, f)
        assert [m for m, *_ in steps(eng, range(80))] == ([70] if temps else [65])


@pytest.mark.parametrize("marked", [None, 5, 50])
@pytest.mark.parametrize("core, start", [(138.0, "NOT SAFE YET"), (146.0, "Reached")])
def test_the_safe_temperature_notes_do_not_wait_for_dinner(core, start, marked):   # planned rest over at 30, sear at 65
    for m in (20, 29, 31, 45, 55, 64):
        notes = []
        for dinner in (None, 75):
            eng = waiting(dinner, cut="pork_loin")
            if marked is not None and marked <= m:
                mark(eng, Phase.SEAR_PREHEAT, marked)
            for k in range(1, m + 1):
                eng.add_reading(Reading(at(k), "m", ProbeRole.MEAT, core, "rtl_433"))
            notes.append([n for n in eng.predict(at(m)).notes if "SAFE" in n or n.startswith("Reached")])
            assert dinner is None or eng.rest_oven(at(m))["tent"] is (m >= 30)
        assert notes[0] == notes[1] and len(notes[1]) == 1 and notes[1][0].startswith(start), m


def test_a_cook_with_no_sear_does_not_wait_for_dinner():
    eng, plain = waiting(sear=0), waiting(None, sear=0)
    assert step_dues(eng) == step_dues(plain) and ready_at(eng, 5) == (30, Status.AHEAD)
    assert steps(eng, range(40)) == steps(plain, range(40))


def test_before_the_pull_and_after_an_undo_of_it_the_planned_rest_counts():
    eng = waiting(pull=None)
    plan_end = at(0) + timedelta(minutes=40)
    assert eng.post_pull_times(at(0), at(-20))[2] == plan_end
    pulled = mark(eng, Phase.REST, 0)
    assert eng.post_pull_times(at(0), at(5))[2] == at(75)
    eng.events.remove(pulled)
    assert eng.post_pull_times(at(0), at(5))[2] == plan_end and step_dues(eng) == {}


def test_a_longer_rest_set_by_hand_and_a_final_rest():
    eng = waiting()
    eng.plan.rest_min = 60
    assert rest_ends(eng) == 65
    eng.plan.rest_min = 70
    assert rest_ends(eng) == 70 and eng.rest_oven(at(5))["heat_at"] is None
    mark(eng, Phase.SEAR, 20)
    assert ready_at(eng, 21)[0] == 30
    mark(eng, Phase.REST, 30)
    assert eng.rest_oven(at(31)) is None and steps(eng, [31, 60, 90]) == []


def test_a_done_cook_no_longer_waits_for_dinner():
    eng = waiting()
    mark(eng, Phase.DONE, 45)
    assert rest_ends(eng) == 30 and eng.post_pull_times(at(0), at(50))[2] == at(45)


def test_the_other_roast_in_the_oven_is_named_when_the_later_preheat_is_due():
    (m, _, text), = steps(waiting(), range(65), kitchen=Kitchen(roasting=("Pork loin",)))
    assert m == 50 and text == "If Pork loin is still in this oven, don't turn it up. " + HEAT


@pytest.mark.parametrize("uncovered, line", [
    (True, "Tent roast with foil until the sear. It cools while it waits for dinner."),
    (False, "Keep roast tented with foil until the sear. It cools while it waits for dinner.")])
@pytest.mark.parametrize("marked", [None, 5, 40])
def test_a_roast_that_waits_past_its_planned_rest_goes_under_foil(uncovered, line, marked):
    eng = waiting()   # planned rest over at 30, sear at 65
    eng.plan.rest_uncovered = uncovered
    if marked is not None:
        mark(eng, Phase.SEAR_PREHEAT, marked)
    for m in range(80):
        notes = eng.predict(at(m)).notes
        foil = 30 <= m < 65
        assert eng.rest_oven(at(m))["tent"] is foil and (line in notes) is foil
        assert not (foil and any("uncovered" in n for n in notes))


@pytest.mark.parametrize("dinner, sear", [(None, 10), (40, 10), (20, 10), (75, 0)])
def test_a_planned_rest_never_asks_for_foil(dinner, sear):
    eng = waiting(dinner, sear=sear)
    eng.plan.rest_uncovered = True
    for m in range(80):
        assert not (eng.rest_oven(at(m)) or {}).get("tent") and not any("foil" in n for n in eng.predict(at(m)).notes)


def cooling(cut, weight, length, girth, pull_f, rest, uncovered, dinner):
    """A roast simulated to its pull at T0, with its readings, and dinner `dinner` minutes later."""
    roast = Roast(weight, length, girth, bone_in=cut in ("prime_rib", "pork_rib_roast"), cut=cut)
    eng = CookEngine(roast, CookPlan(pull_temp_f=pull_f, rest_min=rest, rest_uncovered=uncovered, sear_preheat_min=15, sear_min=8, sear_oven_f=500,
                                     low_oven_f=250, cold_start=False, dinner_time=None if dinner is None else at(dinner)))
    core = c2f(simulate(default_params(roast), f2c(38.0), np.full(900, f2c(250.0)))[:, 0])
    took = int(np.argmax(core >= pull_f))
    eng.add_event(PhaseEvent(at(-took), Phase.LOW_ROAST, 250.0))
    for m in range(0, took + 1, 5):
        eng.add_reading(Reading(at(m - took), "m", ProbeRole.MEAT, float(core[m]), "rtl_433"))
    eng.add_event(PhaseEvent(at(0), Phase.REST))
    return eng


TRI_TIP = ("tri_tip", 2.44, 11.0, 11.0, 110.0, 15, True)
PORK_LOIN = ("pork_loin", 4.0, 10.0, 13.0, 140.0, 25, False)
COOL = "To serve roast warmer, move dinner earlier. It will be cool by 5:38 PM."


@pytest.mark.parametrize("roast", [TRI_TIP, PORK_LOIN])
@pytest.mark.parametrize("marked", [None, 5])
def test_a_small_roast_that_waits_long_is_said_to_be_cool_at_dinner(roast, marked):   # dinner at 98: the rest ends at 90
    eng = cooling(*roast, dinner=98)
    assert rest_ends(eng) == 90
    if marked is not None:
        mark(eng, Phase.SEAR_PREHEAT, marked)
    for m in (0, 1, 10, 40, 80, 89, 90):
        notes = eng.predict(at(m)).notes
        assert eng.rest_oven(at(m))["cool"] is (m < 90) and notes.count(COOL) == (m < 90)
        foil = [n for n in notes if "foil" in n]
        assert len(foil) == (roast[5] <= m < 90) and all(n.endswith("with foil until the sear.") for n in foil)   # one reason, not two


def test_moving_dinner_earlier_takes_the_cool_line_down():
    eng = cooling(*TRI_TIP, dinner=98)
    assert eng.rest_oven(at(5))["cool"] is True
    eng.plan.dinner_time = at(40)
    assert eng.rest_oven(at(5))["heat_at"] is not None and eng.rest_oven(at(5))["cool"] is False
    assert not any("cool by" in n for n in eng.predict(at(5)).notes)


@pytest.mark.parametrize("roast, dinner", [
    (("prime_rib", 10.0, 10.0, 23.0, 118.0, 30, True), 98),    # a large roast stays warm
    (TRI_TIP, None), (TRI_TIP, 20), (TRI_TIP, -60)])           # a planned rest
def test_no_cool_line_for_a_large_roast_or_a_planned_rest(roast, dinner):
    eng = cooling(*roast, dinner=dinner)
    for m in (1, 14, 40, 80):
        assert eng.rest_oven(at(m))["cool"] is False and not any("cool by" in n for n in eng.predict(at(m)).notes)


def test_no_cool_line_with_no_meat_reading():
    assert waiting(dinner=100).rest_oven(at(5))["cool"] is False


def test_the_wait_goes_under_foil_after_the_planned_rest():
    roast = Roast(2.44, 11.0, 11.0, bone_in=False, cut="tri_tip")
    p, plan = default_params(roast), CookPlan(rest_min=15, rest_uncovered=True)
    fld = simulate(p, f2c(38.0), np.full(90, f2c(250.0)))[-1]
    wait, bare = planner.wait_change_f(p, fld, 0.0, plan), planner.rest_rise_f(p, fld, 0.0, 90, uncovered=True)
    assert len(wait) == 91 and wait[:16] == pytest.approx(bare[:16]) and wait[90] > bare[90] + 3
