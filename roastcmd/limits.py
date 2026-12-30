"""Plausible ranges for numbers and times a person or an API client enters.

Wide on purpose: they catch typos (12 for 120, 2500 for 250), NaN and wrong years, not unusual
cooks. Applied where values are entered, never when a saved cook is loaded, so a cook on disk
always resumes.
"""
from __future__ import annotations

import math
import unicodedata
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from .models import CUT_QUALITIES, CookPlan, CrewMember, Phase, Roast
from .profiles import CUTS, cut_name, safe_temp_f, serve_rise_share
from .words import clock

PULL_TEMP_F = (90, 210)
SETPOINT_F = (60, 700)       # 60-ish allows logging "oven off" as room temperature
MINUTES = (0, 600)
MAX_FUTURE = timedelta(minutes=5)
MAX_BACKDATE = timedelta(hours=48)

ROAST_LIMITS = {"weight_lb": (0.5, 60), "length_in": (1, 60), "girth_in": (4, 80), "ribs": (0, 14),
                "start_temp_f": (20, 100)}
PLAN_LIMITS = {"pull_temp_f": PULL_TEMP_F, "serve_temp_f": PULL_TEMP_F, "low_oven_f": SETPOINT_F,
               "oven_min_f": SETPOINT_F, "oven_max_f": SETPOINT_F, "sear_oven_f": SETPOINT_F, "rest_min": MINUTES,
               "sear_preheat_min": MINUTES, "sear_min": MINUTES, "buffer_min": MINUTES}
COOKER_PHASES = (Phase.LOW_ROAST, Phase.SEAR_PREHEAT, Phase.SEAR)   # the phases that can name a cooker
OPTIONAL = ("ribs", "start_temp_f", "serve_temp_f")
CREW_MAX = 12
NAME_MAX = 40


JOINERS = "\u200c\u200d"   # zero-width non-joiner and joiner: Persian names and joined emoji need them


def _bad_char(c: str) -> bool:
    return unicodedata.category(c).startswith("C") and c not in JOINERS


def clean_name(name: Any) -> str | None:
    """A name as it is kept (one line, single spaces), or None if it can't be one."""
    if not isinstance(name, str):
        return None
    name = " ".join(name.split())
    if not name or len(name) > NAME_MAX or any(_bad_char(c) for c in name):
        return None
    return name


def check_crew(crew: Any) -> tuple[CrewMember, ...]:
    """The crew a person gives, as `CrewMember`s. ValueError, saying why, for anything else.
    Names are labels only: no more than CREW_MAX of them, NAME_MAX characters each, once each (capital letters don't count).
    Only a person typing or posting a list is held to this; a saved or imported file is read by `store.crew_from_list`."""
    if not isinstance(crew, (list, tuple)):
        raise ValueError("crew must be a list of people")
    if len(crew) > CREW_MAX:
        raise ValueError(f"crew can have at most {CREW_MAX} people")
    out: list[CrewMember] = []
    for p in crew:
        if not isinstance(p, dict) or not set(p) <= {"name"}:
            raise ValueError("each person needs a name")
        name = clean_name(p.get("name"))
        if name is None:
            raise ValueError(f"a name must be 1 to {NAME_MAX} characters of plain text")
        if any(m.name.casefold() == name.casefold() for m in out):
            raise ValueError(f"{name} is listed twice")
        out.append(CrewMember(name))
    return tuple(out)


def check_number(name: str, v: Any, limits: tuple[float, float]) -> None:
    """Raise ValueError unless v is a real number inside limits (NaN never is)."""
    lo, hi = limits
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name} must be a number, not {v!r}")
    if not lo <= v <= hi:
        raise ValueError(f"{name} {v:g} looks wrong (expected {lo:g} to {hi:g})" if math.isfinite(v)
                         else f"{name} must be a finite number")


def check_cook(roast: Roast, plan: CookPlan, cooker_ids: Collection[str] = ()) -> None:
    """Raise ValueError, naming the field, if these cannot describe a new cook. `cooker_ids`: the saved cookers."""
    for obj, limits in ((roast, ROAST_LIMITS), (plan, PLAN_LIMITS)):
        for name, lim in limits.items():
            v = getattr(obj, name)
            if v is not None or name not in OPTIONAL:
                check_number(name, v, lim)
    if plan.serve_temp_f is not None:
        check_serve_temp(roast.cut, plan.serve_temp_f)
    if roast.cut_quality not in CUT_QUALITIES:
        raise ValueError(f"cut_quality must be one of {', '.join(CUT_QUALITIES)}, not {roast.cut_quality!r}")
    for obj, name in ((roast, "bone_in"), (plan, "convection"), (plan, "cold_start"),
                      (plan, "rest_uncovered")):
        if not isinstance(getattr(obj, name), bool):
            raise ValueError(f"{name} must be true or false")
    if plan.oven_min_f > plan.oven_max_f:
        raise ValueError("oven_min_f is above oven_max_f")
    if plan.dinner_time is not None and not isinstance(plan.dinner_time, datetime):
        raise ValueError("dinner_time must be a time")
    for phase, cooker_id in plan.cookers:
        if phase not in COOKER_PHASES:
            raise ValueError(f"cookers: {phase.value} is not spent in a cooker")
        if cooker_id not in cooker_ids:
            raise ValueError(f"cookers: there is no saved cooker {cooker_id!r}")


def check_serve_temp(cut: str, f: float) -> None:
    """Raise ValueError if this cut can't be planned from a serving temperature of f."""
    check_number("serve_temp_f", f, PULL_TEMP_F)
    if cut not in CUTS:
        raise ValueError(f"unknown cut {cut!r}")
    if serve_rise_share(cut) is None:
        raise ValueError(f"serve_temp_f can't be used for {cut_name(cut)}: set pull_temp_f")
    safe = safe_temp_f(cut)
    if safe is not None and f < safe:
        raise ValueError(f"serve_temp_f {f:g} is not safe: {cut_name(cut)} must reach {safe:g}")


def check_when(t: datetime, now: datetime) -> None:
    """Raise ValueError for an entry time in the future or too long ago. The engine simulates every
    minute since the roast went in, so a wrong year would take gigabytes and never finish."""
    if t > now + MAX_FUTURE:
        raise ValueError(f"{clock(t)} is in the future")
    if t < now - MAX_BACKDATE:
        raise ValueError(f"{t:%Y-%m-%d} {clock(t)} is more than {MAX_BACKDATE.total_seconds() / 3600:.0f} hours ago")
