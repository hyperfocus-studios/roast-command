"""The start temperature the forecast goes by: a meat probe also transmits while it lies in room air (#529)."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np
import pytest

from roastcmd.engine import CookEngine, drop_air_readings, start_reading_f
from roastcmd.physics import c2f, default_params, f2c, simulate, temp_at
from roastcmd.models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.store import CookStore

T0 = datetime(2026, 12, 13, 12, 0).astimezone()


def _r(minute: float, temp_f: float, pid: str = "tp08s-1", source: str = "rtl_433") -> Reading:
    return Reading(T0 + timedelta(minutes=minute), pid, ProbeRole.MEAT, temp_f, source)


def _typed(minute: float, temp_f: float) -> Reading:
    return _r(minute, temp_f, "manual-meat-1", "manual")


def _start(*readings: Reading, entered: float | None = 38.0) -> float | None:
    rs = sorted(readings, key=lambda r: r.t)
    return start_reading_f(rs, T0, rs[-1].t if rs else T0, entered)


AIR = [_r(m, 70.0) for m in range(-5, 0)]
MEAT = [_r(m, 38.0) for m in range(4)]
# pushed in at +2: the tip takes a few minutes to cool to the meat
PUSHED_IN = [_r(0, 70.0), _r(1, 70.0), _r(2, 56.0), _r(3, 44.0), _r(4, 39.5), _r(5, 38.6), _r(6, 38.4), _r(7, 38.4)]


def _roast() -> Roast:
    return Roast(weight_lb=8, length_in=9, girth_in=22, start_temp_f=38)


def _plan() -> CookPlan:
    return CookPlan(pull_temp_f=118, low_oven_f=225)


def _pull_min(readings: list[Reading], minute: float) -> float:
    eng = CookEngine(_roast(), _plan())
    eng.add_event(PhaseEvent(T0, Phase.LOW_ROAST, oven_setpoint_f=225))
    for r in readings:
        eng.add_reading(r)
    return (eng.predict(T0 + timedelta(minutes=minute)).pull_time - T0).total_seconds() / 60


def test_room_air_before_put_in_does_not_change_the_first_forecast():
    assert _pull_min(AIR + MEAT, 3) == pytest.approx(_pull_min(MEAT, 3), abs=0.01)


def test_the_forecast_is_the_same_after_a_resume(tmp_path):
    store = CookStore(tmp_path)
    cid = store.create(_roast(), _plan(), T0)
    eng = CookEngine(_roast(), _plan())
    now = T0 + timedelta(minutes=3)
    for r in AIR + MEAT:
        eng.add_reading(r)
        store.append_reading(cid, r)
    e = PhaseEvent(T0, Phase.LOW_ROAST, oven_setpoint_f=225)
    eng.add_event(e)
    store.append_event(cid, e)
    assert store.load_engine(cid).predict(now).pull_time == eng.predict(now).pull_time


def test_two_probes_with_one_in_room_air():
    air = [_r(m, 70.0, "tp07s-1") for m in range(-5, 8)]
    assert _start(*air, *MEAT) == 38.0
    assert _start(*air, _typed(2, 39.0)) == 39.0
    # both in the meat: the first one heard counts, not the colder one
    assert _start(_r(0, 41.0), _r(0.1, 39.5, "tp08s-2"), _r(1, 41.1), _r(1.1, 39.6, "tp08s-2")) == 41.0


def test_readings_from_before_put_in_that_are_good():
    assert _start(_r(-2, 41.0), _r(-1, 41.2)) == 41.2                 # a probe already in the meat
    assert _start(_typed(-20, 55.0), _typed(-10, 57.0)) == 57.0       # typed in: the last one, also when warm
    assert _start(_typed(-3, 40.0), *(_r(m, 70.0) for m in range(3))) == 40.0
    assert _start(_typed(-60, 40.0)) is None


@pytest.mark.parametrize("entered", [38.0, None])
def test_only_room_air_so_far_goes_by_the_entered_temperature(entered):
    assert _start(entered=entered) is None
    assert _start(*AIR, entered=entered) is None


def test_a_probe_pushed_in_after_put_in():
    assert _start(*PUSHED_IN[:4]) is None      # still falling: not the meat yet
    assert _start(*PUSHED_IN) == pytest.approx(38.4, abs=1.0)
    # room air through the first minutes, then pushed in at +20 into meat that may have warmed
    late = [_r(m, 70.0) for m in range(20)] + [_r(20, 50.0), _r(21, 43.0), _r(22, 42.8), _r(23, 42.9), _r(24, 42.9)]
    assert _start(*late) is None


@pytest.mark.parametrize("tau_min", [0.5, 2.0, 3.0])
def test_a_falling_probe_does_not_count_at_the_real_packet_rate(tau_min):
    """A packet every 12 s: from one to the next a cooling probe falls only a little."""
    packets = [_r(m, round(38 + 32 * math.exp(-max(0.0, m + 0.5) / tau_min), 1)) for m in (i / 5 for i in range(-10, 101))]
    used = [_start(*packets[:n]) for n in range(1, len(packets) + 1)]
    assert all(f is None or f <= 40.5 for f in used)
    assert used[-1] is not None


def test_before_put_in_the_newest_reading_that_counts_is_used():
    assert _start(_typed(-20, 45.0), _r(-1, 55.0), entered=55.0) == 55.0
    assert _start(_typed(-20, 45.0), _r(-1, 70.0), entered=45.0) == 45.0    # that probe may be in room air


def test_one_cold_reading_does_not_change_the_start():
    assert _start(*(_r(m, f) for m, f in enumerate([45.0, 45.0, 36.0, 45.0, 45.0]))) == 45.0
    warm = [_r(m, 60.0) for m in range(10)]
    assert _start(*warm, _r(60, 54.0), _r(61, 54.0)) == 60.0    # moved long after put-in


def test_a_warm_roast_is_not_forced_cold():
    assert _start(*(_r(m, 60.0 + 0.1 * abs(m)) for m in range(-5, 6))) == pytest.approx(60.0, abs=0.2)
    assert _start(_typed(0, 60.0), _typed(30, 52.0)) == 60.0    # a later hand check in another spot


def test_the_pull_forecast_of_a_warm_roast_follows_its_reading():
    warm = [_r(m, 60.0) for m in range(-5, 4)]
    assert _pull_min(warm, 3) == pytest.approx(_pull_min([r for r in warm if r.t >= T0], 3), abs=0.01)
    assert _pull_min(warm, 3) < _pull_min(MEAT, 3) - 10


# ---------------------------------------------------------------- a probe pushed in long after put-in (#543)

def _air_then_meat(push_min: int, roast: Roast, sp: float = 225.0, upto: int = 120) -> tuple[list[Reading], list[Reading]]:
    """One probe reads the oven air until `push_min`, then the meat (a model-exact cook); and the same without the air."""
    fld = simulate(default_params(roast), f2c(roast.start_temp_f), f2c(np.full(400, sp)))
    meat = [_r(m, round(float(c2f(temp_at(fld[m:m + 1], 0.0)[0])), 1)) for m in range(upto + 1)]
    # the tip is in the air up to push_min, then within 5 minutes it is at the meat's temperature
    air = [_r(m, sp) for m in range(push_min)] + [_r(push_min + k, sp + (meat[push_min + k].temp_f - sp) * min(1.0, (k + 1) / 5))
                                                 for k in range(5)]
    return air + meat[push_min + 5:], meat[push_min + 5:]


def test_a_probe_left_in_the_oven_air_past_30_minutes_does_not_spoil_the_forecast():
    roast = Roast(weight_lb=8, length_in=9, girth_in=22, start_temp_f=38)
    with_air, without = _air_then_meat(35, roast)
    for minute in (60, 120):
        got = _pull_min([r for r in with_air if r.t <= T0 + timedelta(minutes=minute)], minute)
        want = _pull_min([r for r in without if r.t <= T0 + timedelta(minutes=minute)], minute)
        assert got == pytest.approx(want, abs=3.0), minute


def test_the_pull_temperature_for_a_serving_temperature_after_a_late_push_in():
    roast = Roast(weight_lb=8, length_in=9, girth_in=22, start_temp_f=38)
    with_air, without = _air_then_meat(35, roast)

    def pull_temp(rs: list[Reading]) -> float:
        plan = CookPlan(pull_temp_f=118, low_oven_f=225, serve_temp_f=130.0)
        eng = CookEngine(roast, plan)
        eng.add_event(PhaseEvent(T0, Phase.LOW_ROAST, oven_setpoint_f=225))
        for r in rs:
            eng.add_reading(r)
        eng.predict(T0 + timedelta(minutes=120))
        return plan.pull_temp_f
    assert pull_temp(with_air) == pytest.approx(pull_temp(without), abs=1.0)
    assert pull_temp(with_air) > 112.0


def test_a_slip_a_dip_or_a_hand_check_is_not_taken_for_a_probe_that_was_in_the_air():
    meat = [_r(m, 60.0 + 0.5 * m) for m in range(60)]
    assert drop_air_readings(meat, T0) == meat
    # a slip reads high at the end, not at the start: the readings before it stay
    slip = meat[:50] + [_r(m, 120.0) for m in range(50, 55)]
    assert drop_air_readings(slip, T0) == slip
    # a single cold reading is not a fall
    dip = meat[:40] + [_r(40, 20.0)] + meat[41:]
    assert drop_air_readings(dip, T0) == dip
    typed = [_typed(10, 225.0), _typed(40, 60.0)]
    assert drop_air_readings(typed, T0) == typed


def test_a_slip_after_a_late_push_in_is_left_to_the_slip_rules():    # #538 with #543
    # air until +35, then the meat; at +90 the probe jumps up and falls out again, below where the meat read before
    with_air, without = _air_then_meat(35, Roast(weight_lb=8, length_in=9, girth_in=22, start_temp_f=38))
    mine = [r for r in with_air if r.t < T0 + timedelta(minutes=90)]
    base = mine[-1].temp_f
    slip = mine + [_r(90 + k, base + 20 + 3 * k) for k in range(3)] + [_r(93, base - 15), _r(94, base - 17)]
    kept = drop_air_readings(slip, T0)
    assert min(r.t for r in kept) > T0 + timedelta(minutes=34)      # the air is still left out
    assert any(r.t == T0 + timedelta(minutes=89) for r in kept)     # the readings before the slip are not
    # without the late push-in, the fall out again is no reason to drop the meat that came before it
    plain = [r for r in without if r.t < T0 + timedelta(minutes=90)] + slip[len(mine):]
    assert drop_air_readings(plain, T0) == plain


def test_a_probe_that_warms_from_room_air_and_is_pushed_in_late_is_still_dropped():    # Mike's review of #571
    roast = Roast(weight_lb=8, length_in=9, girth_in=22, start_temp_f=38)
    with_air, without = _air_then_meat(35, roast)
    for tau in (1.0, 4.0, 15.0):
        warm = [_r(m, 225.0 - 155.0 * math.exp(-m / tau)) for m in range(35)]
        rs = warm + [r for r in with_air if r.t >= T0 + timedelta(minutes=35)]
        kept = drop_air_readings(rs, T0)
        assert min(r.t for r in kept) > T0 + timedelta(minutes=34), tau
        got = _pull_min([r for r in rs if r.t <= T0 + timedelta(minutes=120)], 120)
        want = _pull_min([r for r in without if r.t <= T0 + timedelta(minutes=120)], 120)
        assert got == pytest.approx(want, abs=3.0), tau


def test_a_low_newest_reading_does_not_drop_the_history():
    meat = [_r(m, 60.0 + 0.5 * m) for m in range(100)]
    low = meat + [_r(100, meat[-1].temp_f - 7.0)]
    assert drop_air_readings(low, T0) == low


def test_a_roast_that_rested_and_went_back_in_is_not_taken_for_air():
    # in the meat, out to rest (reads lower than before), back in: the readings before the rest stay
    up = [_r(m, 100.0 + 1.0 * m) for m in range(60)]
    rest = [_r(60 + k, 159.0 - 0.6 * k) for k in range(40)]
    rs = up + rest
    assert drop_air_readings(rs, T0) == rs
