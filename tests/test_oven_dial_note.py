"""The oven air probe note (#509): how far the probe reads from the dial, and what to set the dial to."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest

from roastcmd.engine import CookEngine
from roastcmd.models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.oven import OvenSchedule, dial_note, nominal_air

T0 = datetime(2026, 12, 29, 16, 0).astimezone()
ROAST = Roast(weight_lb=9, length_in=8, girth_in=22, ribs=4, start_temp_f=40)


def mins(m: float) -> timedelta:
    return timedelta(minutes=float(m))


def sched(sp=220.0, extra_sps=(), delta=0.0, minutes=120, dips=()):
    """A preheated oven set to `sp` whose air probe reads `delta` F off the model's air, a reading every minute."""
    s = OvenSchedule(T0, [(T0, sp)] + [(T0 + mins(m), v) for m, v in extra_sps])
    nom = nominal_air(s, minutes + 5)
    s.ambient = [(T0 + mins(m), float(nom[m] + delta - dips_f(dips, m))) for m in range(0, minutes)]
    s.spec = dict(sp=sp, extra_sps=extra_sps, minutes=minutes, dips=dips)   # so note() can move the probe to match
    return s


def dips_f(dips, m):
    return next((d for lo, hi, d in dips if lo <= m < hi), 0.0)


def note(s, off, at_min, shown=False):
    """The note for an oven air probe that reads `off` F off the model's air."""
    s = sched(delta=off, **s.spec)
    return dial_note(s, T0 + mins(at_min), shown)


# --- threshold and hysteresis

def test_no_note_under_10_f():
    s = sched()
    assert note(s, 9.0, 90) == (None, False)
    assert note(s, -9.4, 90) == (None, False)
    assert note(s, 9.9, 90)[0] is None


def test_note_at_10_f_steady_and_it_says_what_to_set():
    s = sched(220)
    text, on = note(s, 10.0, 90)
    assert on and text == "Oven air probe reads 10 F hot. Set the dial to 210 F for a true 220 F."
    text, on = note(s, -15.0, 90)
    assert text == "Oven air probe reads 15 F cool. Set the dial to 235 F for a true 220 F."


def test_hysteresis_between_5_and_10():
    s = sched()
    on = False
    for off, want in [(8.0, False), (10.0, True), (7.0, True), (5.0, True), (4.9, False), (7.0, False), (10.0, True)]:
        text, on = note(s, off, 90, on)
        assert on is want and (text is not None) is want, off


def test_dial_is_worked_from_the_unrounded_offset():
    s = sched(220)
    text, _ = note(s, 12.6, 90)    # shown as 13 F; dial from 12.6: 207.4 F -> 205 F
    assert "reads 13 F hot" in text and "Set the dial to 205 F" in text
    text, _ = note(s, 12.4, 90)    # shown as 12 F; dial from 12.4: 207.6 F -> 210 F
    assert "reads 12 F hot" in text and "Set the dial to 210 F" in text


def test_dial_arithmetic_rounds_to_the_dial_step():
    s = sched(250)
    assert "Set the dial to 235 F for a true 250 F" in note(s, 15.0, 90)[0]
    assert "Set the dial to 230 F for a true 250 F" in note(s, 18.0, 90)[0]   # 232 F
    assert "Set the dial to 260 F for a true 250 F" in note(s, -12.0, 90)[0]  # 262 F


# --- quiet periods

def test_quiet_for_30_min_after_the_roast_goes_in():
    s = sched()
    assert note(s, 41.0, 20)[0] is None
    assert note(s, 41.0, 29)[0] is None
    assert note(s, 41.0, 31)[0] is not None


def test_quiet_for_30_min_after_a_set_point_change_and_it_clears_the_note():
    s = sched(220, extra_sps=[(60, 200.0)])
    text, on = note(s, 15.0, 59, shown=True)
    assert text is not None
    assert note(s, 15.0, 61, shown=True) == (None, False)
    assert note(s, 15.0, 89, shown=True) == (None, False)
    text, on = note(s, 15.0, 91)
    assert on and "for a true 200 F" in text   # the new set point, not the old one


def test_a_future_set_point_does_not_silence_the_note():
    s = sched(220, extra_sps=[(100, 200.0)])
    assert note(s, 15.0, 80)[0] is not None


def test_silent_for_an_oven_that_is_off():
    # #392, story 176: the oven drops 40 F or more below its set point. The note must not call it 15 F cool.
    s = sched(250, delta=-15.0, dips=[(80, 120, 40.0)])
    assert note(s, -15.0, 70)[0] is not None
    assert note(s, -15.0, 100) == (None, False)
    assert note(s, -15.0, 100, shown=True) == (None, False)


def test_silent_with_no_recent_oven_reading():
    s = sched(minutes=60)
    assert dial_note(s, T0 + mins(110), False) == (None, False)
    assert dial_note(OvenSchedule(T0, [(T0, 220.0)]), T0 + mins(90), False) == (None, False)


# --- through the engine

def _engine(delta, minutes=120, meat=True):
    e = CookEngine(ROAST, CookPlan(dinner_time=T0 + timedelta(hours=7)))
    e.add_event(PhaseEvent(T0, Phase.LOW_ROAST, oven_setpoint_f=220))
    s = sched(220, delta=delta, minutes=minutes)
    for t, f in s.ambient:
        e.add_reading(Reading(t, "o", ProbeRole.AMBIENT, round(f, 1), "manual"))
    for m in range(0, minutes, 20):
        e.add_reading(Reading(T0 + mins(m), "m1", ProbeRole.MEAT, 40.0 + m * 0.35, "manual"))
    return e


def _dial_notes(p):
    return [n for n in p.notes if n.startswith("Oven air probe reads")]


@pytest.mark.parametrize("delta", [15.0, -15.0])
def test_engine_note_uses_the_probe_reading(delta):
    p = _engine(delta).predict(T0 + mins(100))
    (n,) = _dial_notes(p)
    m = re.fullmatch(r"Oven air probe reads (\d+) F (hot|cool)\. Set the dial to (\d+) F for a true 220 F\.", n)
    assert m, n
    assert abs(int(m[1]) - 15) <= 1 and m[2] == ("hot" if delta > 0 else "cool")
    assert int(m[3]) == (205 if delta > 0 else 235)


def test_engine_note_ignores_the_fit_term():
    # oven_offset_f adds the fit's own term to the probe's; the note does not follow it
    e = _engine(15.0)
    p = e.predict(T0 + mins(100))
    fit_term = p.fitted_params["oven_offset_f"] - e._oven_offset
    assert len(_dial_notes(p)) == 1
    orig = e.fitter.fit
    def shifted(*a, **k):
        r = orig(*a, **k)
        r.theta[3] -= 14.0   # about -25 F more fit term, as after an oven that was off
        return r
    e.fitter.fit = shifted
    p2 = e.predict(T0 + mins(101))
    assert p2.fitted_params["oven_offset_f"] < p.fitted_params["oven_offset_f"] - 10 or fit_term != 0
    assert len(_dial_notes(p2)) == 1 and "reads 15 F hot" in _dial_notes(p2)[0]


def test_engine_no_note_when_the_probe_agrees_or_is_close():
    assert not _dial_notes(_engine(0.0).predict(T0 + mins(100)))
    assert not _dial_notes(_engine(6.0).predict(T0 + mins(100)))


def test_engine_note_is_gone_for_a_lost_oven():
    e = _engine(-15.0, minutes=100)
    assert _dial_notes(e.predict(T0 + mins(95)))
    for m in range(100, 130):   # the oven goes out: the probe falls 80 F below the set point
        e.add_reading(Reading(T0 + mins(m), "o", ProbeRole.AMBIENT, 140.0, "manual"))
    assert not _dial_notes(e.predict(T0 + mins(125)))
