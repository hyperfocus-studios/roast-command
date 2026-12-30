"""The start temperature the forecast goes by: a meat probe also transmits while it lies in room air (#529)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from roastcmd.engine import CookEngine, start_reading_f
from roastcmd.models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading, Roast
from roastcmd.store import CookStore

T0 = datetime(2026, 12, 13, 12, 0).astimezone()


def _r(minute: float, temp_f: float, pid: str = "tp08s-1", source: str = "rtl_433") -> Reading:
    return Reading(T0 + timedelta(minutes=minute), pid, ProbeRole.MEAT, temp_f, source)


def _typed(minute: float, temp_f: float) -> Reading:
    return _r(minute, temp_f, "manual-meat-1", "manual")


def _start(*readings: Reading, entered: float | None = 38.0) -> float | None:
    return start_reading_f(sorted(readings, key=lambda r: r.t), T0, entered)


AIR = [_r(m, 70.0) for m in range(-5, 0)]
MEAT = [_r(m, 38.0) for m in range(4)]
# pushed in at +2: the tip takes a few minutes to cool to the meat
PUSHED_IN = [_r(0, 70.0), _r(1, 70.0), _r(2, 56.0), _r(3, 44.0), _r(4, 39.5), _r(5, 38.6), _r(6, 38.4)]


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
    late = [_r(m, 70.0) for m in range(20)] + [_r(20, 50.0), _r(21, 43.0), _r(22, 42.8), _r(23, 42.9)]
    assert _start(*late) is None


def test_a_warm_roast_is_not_forced_cold():
    assert _start(*(_r(m, 60.0 + 0.1 * abs(m)) for m in range(-5, 6))) == 60.0
    assert _start(_typed(0, 60.0), _typed(30, 52.0)) == 60.0    # a later hand check in another spot


def test_the_pull_forecast_of_a_warm_roast_follows_its_reading():
    warm = [_r(m, 60.0) for m in range(-5, 4)]
    assert _pull_min(warm, 3) == pytest.approx(_pull_min([r for r in warm if r.t >= T0], 3), abs=0.01)
    assert _pull_min(warm, 3) < _pull_min(MEAT, 3) - 10
