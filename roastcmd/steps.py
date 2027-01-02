"""The current step of a cook, worked out once for the dashboard, the phone page and whoever reads the State (#561).

`current_step` is sent as State `step` (docs/VIEW_STATE.md "The current step"): its name, when it ends, and its words. The
times are the engine's (`CookEngine.rest_end`, `heated_at`, `sear_end`), the same ones the alerts go by
(`alerts.step_dues`), so a page cannot disagree with an alarm.

Pure functions: nothing here changes the cook.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from . import planner
from .models import Phase, Prediction
from .profiles import safe_spot, safe_temp_f
from .words import (LEAVE_PROBE, SEAR, STALLED, after, carve_check, cool_by, one_spot_line, preheat, preheat_at, tent,
                    tent_short)

if TYPE_CHECKING:
    from .engine import CookEngine

FINAL_REST = "final_rest"   # the rest after the sear. Every other step has the name of its phase


def _n(x: float) -> int:
    """To a whole number, a half up, as the pages round."""
    return math.floor(x + 0.5)


def _at(t: datetime) -> str:
    """A time inside a text. The page shows it in its own time zone: a server in a container is often on UTC."""
    return "{" + t.isoformat() + "}"


def _deg(text: str) -> str:
    """A shared line (roastcmd/words.py) as the pages write it: "500°F", where an alert says "500 F"."""
    return re.sub(r"(\d) F\b", r"\1°F", text)


def _words(label: str, headline: str | None = None, detail: str = "", line: str | None = None) -> dict[str, str | None]:
    return {"label": label, "headline": headline, "detail": detail, "line": line}


def current_step(eng: CookEngine, now: datetime, pred: Prediction | None) -> dict[str, Any]:
    """The step the cook is in at `now`: `name`, `ends_at` (when it is planned to end, None for a step with no clock), `rest_end`
    (when the rest is due to end; None until there is a pull or a forecast of one) and the words: `label` over the clock, `headline` and `detail` (what
    to do now) and `line` (the same in one short line). `over` has the words from `ends_at` on, for a page whose clock
    gets there before the next State; None when they do not change or something else is marked by then."""
    phase = eng.phase_at(now)
    name = FINAL_REST if eng.final_rest(now) else phase.value
    pull = eng.phase_start(Phase.REST) or (pred.pull_time if pred else None)
    ends_at = _ends_at(eng, now, name, pull, pred)
    words = _step_words(eng, now, now, name, ends_at, pred)
    over = None
    if ends_at is not None and phase not in (Phase.SETUP, Phase.LOW_ROAST):
        then = max(ends_at, now)
        if eng.phase_at(then) == phase:
            over = _step_words(eng, now, then, name, ends_at, pred)
    return {"name": name, "ends_at": ends_at, "rest_end": None if pull is None else eng.rest_end(pull), **words,
            "over": None if over == words else over}


def _ends_at(eng: CookEngine, now: datetime, name: str, pull: datetime | None, pred: Prediction | None) -> datetime | None:
    if name == Phase.LOW_ROAST:
        return pred.pull_time if pred else None
    if name == Phase.REST:
        end, sear = eng.rest_end(pull), eng.phase_start(Phase.SEAR)   # a sear marked some minutes ahead ends the rest
        return end if sear is None else min(end, sear)
    if name == Phase.SEAR_PREHEAT:
        return eng.post_pull_times(pull or eng.phase_start(Phase.SEAR_PREHEAT), now)[1]
    if name == Phase.SEAR:
        if (end := eng.sear_end()) is not None or pull is None:
            return end
        sear = eng.post_pull_times(pull, now)[1]   # the mark is before a preheat or rest mark that is still to come
        return None if sear is None else sear + timedelta(minutes=eng.plan.sear_min)
    return None


def _step_words(eng: CookEngine, now: datetime, t: datetime, name: str, ends_at: datetime | None,
                pred: Prediction | None) -> dict[str, str | None]:
    """The words of step `name` at `t`, which is `now` or the later time it ends, by the readings of `now`."""
    plan, cut, fitted = eng.plan, eng.roast.cut, pred.fitted_params if pred else {}
    seared = planner.has_sear(plan)
    safe, check = safe_temp_f(cut), _deg(carve_check(cut))
    not_yet = pred is not None and pred.safety == "not_yet"
    first = f"Check for {_n(safe)}°F before carving" if safe is not None else ""
    if name == Phase.SETUP:
        return _words(f"Not in the oven yet · est. {'low roast' if seared else 'roast'}")
    if name == Phase.LOW_ROAST:   # what to do is the recommendation; the pages show the pull time and temperature
        due = fitted.get("pull_due") or {}
        return _words("Pull is due · check the meat" if due.get("since") else
                      "Pull from oven now" if due.get("reading") and not due.get("doubt") else "Pull from oven in")
    if name == FINAL_REST:
        say = first or "Carve when you are ready"
        return _words("Sear is done", say, f"{check} {STALLED if not_yet else ''}".strip() or "Sear is done.", say)
    if name == Phase.REST and not seared:
        return _rest_words(eng, ends_at, bool(fitted.get("at_serve_temp")), first, check)
    if name in (Phase.REST, Phase.SEAR_PREHEAT):
        return _oven_words(eng, now, t, name, ends_at, check)
    if name == Phase.SEAR:
        line = f"Searing at {_n(plan.sear_oven_f)}°F · {_n(plan.sear_min)} min"
        if ends_at is not None and t >= ends_at:
            return _words("Sear time is up", "Take roast out now", "Sear time is up.", line)
        return _words("Out of the oven in", f"Out at {'--' if ends_at is None else _at(ends_at)}",
                      f"{_n(plan.sear_min)} min sear for the crust.", line)
    one, peak = one_spot_line(fitted.get("one_spot")), fitted.get("peak_temp_f")
    said = f"{check} {STALLED}" if not_yet else one
    if peak is not None:
        leaves_out = " without the sear" if seared and eng.phase_start(Phase.SEAR) else ""
        said += f" Expected peak if left to rest: {peak:.1f}°F{leaves_out}."
    return _words("Served", first if not_yet else "Ready to carve" if one else "Carve and serve", said.strip(),
                  first if not_yet else f"Ready to carve. {one}" if one else "Carve and enjoy")


def _rest_words(eng: CookEngine, end: datetime, at_serve: bool, first: str, check: str) -> dict[str, str | None]:
    """The rest of a cook with no sear."""
    plan = eng.plan
    if at_serve:
        carve = f"Carve now: at the serving temperature ({_n(plan.serve_temp_f)}°F)"
        return _words("Ready · planned rest ends in", carve,
                      f"That is by the probes. Check {safe_spot(eng.roast.cut)} with a thermometer you trust first.",
                      f"{carve} · check with a thermometer you trust")
    return _words("Rest ends in", f"Rest until {_at(end)}, then carve", f"{LEAVE_PROBE} {check} {STALLED}" if check else "",
                  f"{_resting(plan)} · {_low(first) or 'then carve and serve'}")


def _oven_words(eng: CookEngine, now: datetime, t: datetime, name: str, end: datetime | None, check: str) -> dict[str, str | None]:
    """The rest and the preheat of a cook with a sear: what to do about the sear oven, by `CookEngine.rest_oven`."""
    plan, ro = eng.plan, eng.rest_oven(now, t)
    back = "Roast back in for the sear in"
    if ro is None:   # a preheat with no pull marked
        return _words(back, f"Roast back in at {_at(end)}", f"When the oven reaches sear temperature. {check}".strip(),
                      f"Oven heating to {_n(plan.sear_oven_f)}°F")
    step, over, target = ro["step"], ro["rest_over"], _n(ro["target_f"])
    when = _deg(after(f"When oven is at {target} F", SEAR))
    if step == "in":
        say, why = ("Sear now", SEAR) if over else (f"Sear at {_at(end)}", ("Oven is hot. " if ro["heat_at"] else "") + LEAVE_PROBE)
    elif step == "check":
        say, why = "Check oven", when + ("" if ro["marked"] else " If not, heat it first.")
    elif step == "heating":   # with no oven reading there is nothing to see climbing
        say = f"Keep oven heating to {target}°F"
        why = LEAVE_PROBE if not over else when if ro["oven_f"] is None else after("If it has stopped climbing", SEAR)
    elif step == "wait":
        say, why = f"Heat oven at {_at(ro['heat_at'])}", f"{_deg(preheat_at(target, _at(ro['heat_at'])))} {LEAVE_PROBE}"
    else:
        say, why = "Preheat now", f"{_deg(preheat(target))} {LEAVE_PROBE}"
    cool = _at(plan.dinner_time) if ro["cool"] and plan.dinner_time else None
    line = say if over else f"{tent_short(plan.rest_uncovered) if ro['tent'] else _resting(plan)} · {_low(say)}"
    if ro["tent"]:   # past the planned rest, waiting for dinner: the foil comes first, unless the oven is to be heated now
        foil = tent(plan.rest_uncovered, cool is not None)
        why = f"{why} {foil}" if step == "heat" else f"{foil} {why}"
    if cool:
        why += f" {cool_by(cool)}"
        line += "" if over else f" · roast cool by {cool}"
    return _words(back if name == Phase.SEAR_PREHEAT else "Rest is over" if over else "Rest ends in", say, f"{why} {check}".strip(), line)


def _resting(plan) -> str:
    return f"Resting {'uncovered' if plan.rest_uncovered else 'tented with foil'}"


def _low(text: str) -> str:
    return text[:1].lower() + text[1:]
