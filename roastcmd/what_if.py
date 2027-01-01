"""What if the plan changed now? The forecast of a running cook, with and without a change (#378).

`copy_engine` under the cook's lock, then `compare` outside it. Everything runs on copies: `CookEngine.predict` writes to
its engine (the pull temperature of a serving temperature, the warm start, the last oven advice), so the forecast of the
plan as it is can't run on the live one either. Nothing here logs, saves or alerts.
`_gray_band` also uses the engine's `_build` and `_outcome_fn`, because `predict` does not return the depth.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from typing import Any

from . import planner
from .engine import STALE_AFTER, CookEngine, safety_of, unsafe_pull_note
from .limits import MINUTES, PULL_TEMP_F, SETPOINT_F, check_number, check_serve_temp
from .models import Phase, PhaseEvent, Prediction, ProbeRole
from .profiles import fixed_carryover_f

MAX_DINNER_AHEAD = timedelta(days=7)
NEVER = "never-reaches-pull"      # the code of the engine's note; the pull time beside it is only where the model stops


@dataclass(frozen=True)
class Changes:
    """What to change from now on. None = as it is."""
    oven_f: float | None = None
    dinner_time: datetime | None = None
    pull_temp_f: float | None = None
    serve_temp_f: float | None = None
    rest_min: float | None = None
    rest_uncovered: bool | None = None

    def given(self) -> dict[str, Any]:
        return {f.name: v for f in fields(self) if (v := getattr(self, f.name)) is not None}


def copy_engine(eng: CookEngine) -> CookEngine:
    """A copy that can be changed and asked for a forecast without a trace in `eng`. The readings and events themselves
    are frozen, so they are shared: a radio cook has tens of thousands."""
    c = copy.copy(eng)
    c.roast, c.plan = replace(eng.roast), replace(eng.plan)
    c.readings, c.events, c.released = list(eng.readings), list(eng.events), dict(eng.released)
    return c


def check(eng: CookEngine, now: datetime, ch: Changes) -> None:
    """Raise ValueError, in words for a person, for a change that makes no sense or comes too late."""
    given = ch.given()
    if not given:
        raise ValueError(f"name at least one change: {', '.join(f.name for f in fields(Changes))}")
    for name, limits in (("oven_f", SETPOINT_F), ("pull_temp_f", PULL_TEMP_F), ("rest_min", MINUTES)):
        if name in given:
            check_number(name, given[name], limits)
    if ch.serve_temp_f is not None:
        check_serve_temp(eng.roast.cut, ch.serve_temp_f)
        if ch.pull_temp_f is not None:
            raise ValueError("give pull_temp_f or serve_temp_f, not both: the pull is worked out from a serving temperature")
    if ch.dinner_time is not None and not now <= ch.dinner_time <= now + MAX_DINNER_AHEAD:
        raise ValueError("dinner_time has already passed" if ch.dinner_time < now else "dinner_time is more than a week away")
    phase = eng.phase_at(now)
    if phase == Phase.DONE:
        raise ValueError("this cook is done, so no change can matter any more")
    if phase in (Phase.SETUP, Phase.LOW_ROAST):
        return
    if late := [n for n in ("oven_f", "pull_temp_f", "serve_temp_f") if n in given]:
        raise ValueError(f"the roast is already out of the low oven, so {' and '.join(late)} can't change the pull any more. "
                         "The dinner time can still change, and the rest until the sear")
    if (phase == Phase.SEAR or eng.final_rest(now)) and (late := [n for n in ("rest_min", "rest_uncovered") if n in given]):
        raise ValueError(f"the rest before the sear is over, so {' and '.join(late)} can't change it any more. "
                         "Only the dinner time can still change")


def apply(eng: CookEngine, now: datetime, ch: Changes) -> None:
    """Change a copy the way `CookSession` changes the cook. `check` comes first."""
    plan = eng.plan
    if ch.oven_f is not None:
        if eng.phase_at(now) == Phase.SETUP:
            plan.low_oven_f = float(ch.oven_f)
        else:
            eng.add_event(PhaseEvent(now, eng.phase_at(now), float(ch.oven_f), "setpoint"))
    if ch.dinner_time is not None:
        plan.dinner_time = ch.dinner_time
    if ch.pull_temp_f is not None:      # a typed pull temperature replaces a serving temperature
        plan.pull_temp_f, plan.serve_temp_f = float(ch.pull_temp_f), None
    if ch.serve_temp_f is not None:
        plan.serve_temp_f = float(ch.serve_temp_f)
    if ch.rest_min is not None:
        plan.rest_min = float(ch.rest_min)
    if ch.rest_uncovered is not None:
        plan.rest_uncovered = ch.rest_uncovered


def compare(eng: CookEngine, now: datetime, ch: Changes) -> dict[str, Any]:
    """The plan as it is and the changed one, forecast at the same moment. `eng` is a copy from `copy_engine`; it is
    copied again for each side, so it stays as it is."""
    check(eng, now, ch)
    changed = copy_engine(eng)
    apply(changed, now, ch)
    return {"now": now, "phase": eng.phase_at(now).value, "changes": ch.given(),
            "current": _side(copy_engine(eng), now), "changed": _side(changed, now)}


def _side(eng: CookEngine, now: datetime) -> dict[str, Any]:
    p, phase = eng.predict(now), eng.phase_at(now)
    plan, cut, fitted, notes = eng.plan, eng.roast.cut, p.fitted_params, list(p.notes)
    never = phase == Phase.LOW_ROAST and any(n.code == NEVER for n in notes)
    # the engine checks a typed pull temperature only once the roast is in
    if phase == Phase.SETUP and planner.serve_target_f(plan, cut) is None and (unsafe := unsafe_pull_note(cut, plan.pull_temp_f)):
        notes.insert(0, unsafe)
    rec = p.recommendation
    return {
        "plan": {"oven_f": plan.low_oven_f if phase == Phase.SETUP else fitted.get("oven_setpoint_f"),
                 "pull_temp_f": plan.pull_temp_f, "serve_temp_f": planner.serve_target_f(plan, cut), "dinner_time": plan.dinner_time,
                 "buffer_min": plan.buffer_min, "rest_min": plan.rest_min, "rest_uncovered": plan.rest_uncovered,
                 "sear_min": plan.sear_min},
        "prediction": {
            "computed_at": p.computed_at, "status": p.status,
            **({"pull_time": None, "pull_time_lo": None, "pull_time_hi": None, "dinner_ready_time": None, "minutes_vs_target": None}
               if never else {"pull_time": p.pull_time, "pull_time_lo": p.pull_time_lo, "pull_time_hi": p.pull_time_hi,
                              "dinner_ready_time": p.dinner_ready_time, "minutes_vs_target": p.minutes_vs_target}),
            # the reason counts the minutes to where the model stops, which mean nothing
            "recommendation": rec and {"oven_setpoint_f": rec.oven_setpoint_f, "action": rec.action,
                                       "reason": "" if never else rec.reason, "gray_band_note": rec.gray_band_note},
            "fitted_params": {k: fitted.get(k) for k in ("phase", "pull_due", "peak_temp_f", "coolest_f")}, "notes": notes,
            "safety": safety_of(cut, notes, reached=p.safety == "reached")},
        "end_of_rest": _end_of_rest(eng, now, p, never) if phase == Phase.LOW_ROAST else {"why_not": "after_pull" if phase != Phase.SETUP
                                                                                   else "not_in_oven"},
        "gray_band_in": _gray_band(eng, now) if phase == Phase.LOW_ROAST and not never else None,
    }


def _end_of_rest(eng: CookEngine, now: datetime, p: Prediction, never: bool) -> dict[str, Any]:
    """The center when the rest ends. `kind`: "modeled", or "counted" for a serving temperature (the rise the plan counts on
    up to the plate, with any sear). Else `why_not`; "rule_of_thumb" has only the `rise_f` that the app uses for that cut."""
    plan, cut, fitted = eng.plan, eng.roast.cut, p.fitted_params
    serve, due, rise = planner.serve_target_f(plan, cut), fitted.get("pull_due"), fitted["carryover_f"]
    if never:
        return {"why_not": "never_reaches_pull"}
    if serve is None and fixed_carryover_f(cut) is not None:
        return {"why_not": "rule_of_thumb", "rise_f": rise}
    if (due and due["doubt"]) or eng.probe_moves(now)[1]:
        return {"why_not": "probe_in_doubt"}
    last = max((r for r in eng._readings_in_cook(now) if r.role == ProbeRole.MEAT), key=lambda r: r.t, default=None)
    # hand checks are far apart by nature; a radio probe that stopped may hide anything
    silent = last is None or (last.source != "manual" and now - last.t > STALE_AFTER)
    if silent or fitted.get("coolest_f") is None or (due and not due["reading"]):
        return {"why_not": "no_recent_reading"}
    at_pull = plan.pull_temp_f + max(0.0, due["past_f"] if due else 0.0)     # already past it: the rise starts from there
    return {"temp_f": round(at_pull + rise, 1), "rise_f": rise, "kind": "modeled" if serve is None else "counted",
            "rest_min": plan.rest_min if serve is None else planner.rest_minutes(plan)}


def _gray_band(eng: CookEngine, now: datetime) -> float | None:
    """Depth (in) of the overcooked edge at the pull, before any sear, at the oven's set point."""
    if not planner.shows_gray_band(eng.plan, eng.roast.cut):
        return None
    fc = eng._build(now)
    o = eng._outcome_fn(fc, now, 0.0)(fc.sched.setpoint_at(now))
    return None if o.pull is None else round(float(o.gray_band_in), 2)
