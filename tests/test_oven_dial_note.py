"""The oven probe note (#509): how far the probe reads from the set point. The forecast already allows for it."""
from __future__ import annotations

import math
import re
from dataclasses import replace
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


def test_note_at_10_f_steady_and_it_states_the_reading():
    s = sched(220)
    text, on = note(s, 10.0, 90)
    assert on and text == "Oven probe reads 10 F hot. Forecast allows for it."
    text, on = note(s, -15.0, 90)
    assert text == "Oven probe reads 15 F cool. Forecast allows for it."


def test_hysteresis_between_5_and_10():
    s = sched()
    on = False
    for off, want in [(8.0, False), (10.0, True), (7.0, True), (5.0, True), (4.9, False), (7.0, False), (10.0, True)]:
        text, on = note(s, off, 90, on)
        assert on is want and (text is not None) is want, off


def test_the_note_gives_no_dial_number():
    # the forecast counts the offset, so a dial instruction would disagree with the oven advice (#514 review)
    text, _ = note(sched(250), 15.0, 90)
    assert "dial" not in text and "true" not in text


def test_the_shown_offset_is_rounded_to_1_f():
    assert "reads 13 F hot" in note(sched(220), 12.6, 90)[0]
    assert "reads 12 F hot" in note(sched(220), 12.4, 90)[0]


# --- quiet periods

def test_quiet_for_30_min_after_the_roast_goes_in():
    s = sched()
    assert note(s, 41.0, 20)[0] is None
    assert note(s, 41.0, 29)[0] is None
    assert note(s, 41.0, 49)[0] is None    # settled, but the readings since then span under 20 min
    assert note(s, 41.0, 51)[0] is not None


def test_settling_readings_do_not_count():
    # an overshoot that fades: hot for the first 45 min, true afterwards. The old note showed 18 F hot for about 50 min.
    s = sched(250, minutes=120)
    nom_hot = [(t, f + (40.0 if (t - T0) < mins(45) else 0.0)) for t, f in s.ambient]
    s.ambient = nom_hot
    assert dial_note(s, T0 + mins(60), False) == (None, False)
    assert dial_note(s, T0 + mins(100), False) == (None, False)


def test_quiet_for_30_min_after_a_set_point_change_and_it_clears_the_note():
    s = sched(220, extra_sps=[(60, 200.0)])
    text, on = note(s, 15.0, 59, shown=True)
    assert text is not None
    assert note(s, 15.0, 61, shown=True) == (None, False)
    assert note(s, 15.0, 89, shown=True) == (None, False)
    assert note(s, 15.0, 109, shown=True) == (None, False)   # settled at 90, but under 20 min of readings since
    text, on = note(s, 15.0, 111)
    assert on and text == "Oven probe reads 15 F hot. Forecast allows for it."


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
    return [n for n in p.notes if n.startswith("Oven probe reads")]


@pytest.mark.parametrize("delta", [15.0, -15.0])
def test_engine_note_uses_the_probe_reading(delta):
    p = _engine(delta).predict(T0 + mins(100))
    (n,) = _dial_notes(p)
    m = re.fullmatch(r"Oven probe reads (\d+) F (hot|cool)\. Forecast allows for it\.", n)
    assert m, n
    assert abs(int(m[1]) - 15) <= 1 and m[2] == ("hot" if delta > 0 else "cool")


def test_engine_note_ignores_the_fit_term():
    # oven_offset_f adds the fit's own term to the probe's; the note does not follow it
    e = _engine(15.0)
    p = e.predict(T0 + mins(100))
    assert len(_dial_notes(p)) == 1
    orig = e.fitter.fit
    def shifted(*a, **k):
        r = orig(*a, **k)
        r.theta[3] -= 14.0   # about -25 F more fit term, as after an oven that was off
        return r
    e.fitter.fit = shifted
    p2 = e.predict(T0 + mins(101))
    assert p2.fitted_params["oven_offset_f"] < p.fitted_params["oven_offset_f"] - 10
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


def test_engine_no_note_beside_pull_now():
    e = _engine(15.0)
    assert _dial_notes(e.predict(T0 + mins(100)))
    e.add_reading(Reading(T0 + mins(101), "m1", ProbeRole.MEAT, 200.0, "manual"))
    p = e.predict(T0 + mins(102))
    assert any(n.startswith(("PULL NOW", "CHECK NOW")) for n in p.notes)
    assert not _dial_notes(p)


def test_engine_no_note_beside_check_now_when_the_meat_probe_is_silent():
    # the meat probe goes quiet and the model says the roast is due: CHECK NOW, not PULL NOW
    e = CookEngine(ROAST, CookPlan(dinner_time=T0 + timedelta(hours=7)))
    e.add_event(PhaseEvent(T0, Phase.LOW_ROAST, oven_setpoint_f=220))
    for t, f in sched(220, delta=15.0, minutes=200).ambient:
        e.add_reading(Reading(t, "o", ProbeRole.AMBIENT, round(f, 1), "manual"))
    for m in range(0, 60, 5):
        e.add_reading(Reading(T0 + mins(m), "m1", ProbeRole.MEAT, 40.0 + m * 0.9, "manual"))
    shown = []
    for m in range(60, 200, 2):
        p = e.predict(T0 + mins(m))
        checks = any(n.startswith("CHECK NOW") for n in p.notes)
        shown.append((m, checks, bool(_dial_notes(p))))
    assert any(c for _, c, _ in shown), shown
    assert any(d for _, c, d in shown if not c), shown   # the note does come on while the roast is not due
    assert not any(c and d for _, c, d in shown), shown


def test_note_waits_until_the_forecast_allows_for_the_offset():
    # #541: after a big set point drop the probe reads 15 F hot once settled, but the forecast's offset still counts the
    # settling readings. The note must not say "Forecast allows for it" until the two agree within 5 F.
    s = OvenSchedule(T0, [(T0, 300.0), (T0 + mins(60), 200.0)])
    amb, temp = [], 315.0
    for m in range(125):
        if m >= 60:
            temp = 215.0 + (temp - 215.0) * math.exp(-1 / 8.0)
        amb.append((T0 + mins(m), temp + 3 * math.sin(m)))
    s.ambient = amb

    def at(m):
        now = T0 + mins(m)
        s2 = replace(s, ambient=[a for a in amb if a[0] <= now])
        return dial_note(s2, now, False)

    assert at(110) == (None, False)
    assert at(122)[0] == "Oven probe reads 15 F hot. Forecast allows for it."


def test_note_stays_on_while_the_forecast_gap_is_between_5_and_10_f():
    # The same cook as above at minute 111: the forecast's offset is about 6.5 F from the note's. That is too far to
    # come on (5 F) but not far enough to go off (10 F), so a shown note does not flicker.
    s = OvenSchedule(T0, [(T0, 300.0), (T0 + mins(60), 200.0)])
    amb, temp = [], 315.0
    for m in range(125):
        if m >= 60:
            temp = 215.0 + (temp - 215.0) * math.exp(-1 / 8.0)
        amb.append((T0 + mins(m), temp + 3 * math.sin(m)))
    now = T0 + mins(111)
    s2 = replace(s, ambient=[a for a in amb if a[0] <= now])
    assert dial_note(s2, now, False) == (None, False)
    text, on = dial_note(s2, now, True)
    assert on and text.startswith("Oven probe reads 15 F hot")
