"""Post-cook debrief: what a saved cook folder says about how the cook went.

    debrief(CookStore(), "20261224-1340-xmas")    # one cook
    list_cooks(CookStore())                       # a line per cook, newest first

Never saved, so a fix here also applies to old cooks: a debrief is computed each time it is opened, and the
list keeps its entries in memory until a cook's files change. It only reports what was recorded: the
forecasts are the ones in predictions.jsonl, as shown on the day, not a re-run of today's engine
(`roastcmd.backtest --cook` does that). A value that was not recorded is None, with a short reason in the
`why` beside it where that helps.

Signs: `error_min` is forecast minus actual, as in the backtest (+ = the forecast was too late).
`late_min` is actual minus target (+ = it happened late).

The plan can change during a cook (plans.jsonl, #132). The pull, dinner and the rest are each judged by the plan that was in
force when they happened (`store.plan_at`); `plan` is the plan as it was last saved.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from . import notices, planner, profiles, timed_notes
from .engine import MARKERS, CookEngine, _note_kind
from .models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading
from .oven import door_recovery
from .probe_names import typed_name
from .session import HISTORY_EVERY, STALE_AFTER
from .safecheck import RECENT, around_pull, safe_result, settled_probes, silent_probes
from .store import PlanChange, plan_at
from .store import CookStore, _dt, plan_from_dict, plan_to_dict, roast_from_dict, roast_to_dict
from .words import clock, silent_settled, skipped_events

CHECKPOINTS = (0.0, 0.25, 0.5, 0.75, 1.0)   # fractions of the time from roast in to pull
OPEN_COOK_TAIL = timedelta(minutes=30)      # a cook without a pull ends this long after its last entry
OVEN_SETTLE = timedelta(minutes=15)         # time to ignore after a set point change or loading the oven
COLD_SETTLE = timedelta(minutes=30)         # and after switching on a cold oven (as in oven.ambient_offset)
OVEN_REACHED_F = 10.0                       # this close below the set point counts as at temperature
OVEN_HOLD_F = 10.0                          # this close to the set point, either way, counts as holding it

NOTES_FILE = "notes.txt"
NOTES_MAX = 10_000                          # characters


@dataclass(frozen=True)
class Forecast:
    computed_at: datetime
    pull_time: datetime
    lo: datetime | None
    hi: datetime | None
    peak_temp_f: float | None


def _is_marker(e: PhaseEvent) -> bool:
    """An event that notes something during a phase (a door opening, a set point change, a confirmed probe) without
    changing the phase. The one place this module decides that; design note #76 replaces it with
    the engine's `is_marker`."""
    return _note_kind(e) in MARKERS


def _is_door(e: PhaseEvent) -> bool:
    return _note_kind(e) == "door"


def _minutes(d: timedelta) -> float:
    return round(d.total_seconds() / 60, 1)


def _aware(t: datetime | None) -> datetime | None:
    return t.astimezone() if t is not None and t.tzinfo is None else t


# ------------------------------------------------------------------ forecasts

def _forecasts(records: list[Any], t_in: datetime, end: datetime) -> list[Forecast]:
    """The forecasts shown from roast in up to (not including) `end`, oldest first.

    Only those made in the low roast. A setup estimate assumes the roast goes in at that moment, and
    after the pull `pull_time` is the logged time. Going by the phase as well as the clock also drops
    the ones made while a button pressed by mistake (and then undone) was in effect. Records that
    can't be used are skipped.
    """
    out = []
    for d in records:
        try:
            fp = d.get("fitted_params") or {}
            if fp.get("phase") != Phase.LOW_ROAST.value:
                continue
            f = Forecast(_dt(d["computed_at"]), _dt(d["pull_time"]), _dt(d.get("pull_time_lo")),
                         _dt(d.get("pull_time_hi")), fp.get("peak_temp_f"))
            if None in (f.computed_at, f.pull_time) or any(
                    t is not None and t.tzinfo is None for t in (f.computed_at, f.pull_time, f.lo, f.hi)):
                continue
            if t_in <= f.computed_at < end:
                out.append(f)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return sorted(out, key=lambda f: f.computed_at)


def _forecast_dict(f: Forecast, pull: datetime | None) -> dict[str, Any]:
    return {"computed_at": f.computed_at, "pull_time": f.pull_time, "pull_time_lo": f.lo, "pull_time_hi": f.hi,
            "error_min": None if pull is None else _minutes(f.pull_time - pull)}


def _last_before(fs: list[Forecast], t: datetime) -> Forecast | None:
    return next((f for f in reversed(fs) if f.computed_at <= t), None)


def _accuracy(fs: list[Forecast], t_in: datetime | None, pull: datetime | None) -> dict[str, Any]:
    """The one accuracy number for a cook: the error of the last forecast made at or before the
    halfway point between roast in and pull."""
    out: dict[str, Any] = {"error_min": None, "halfway": None, "forecast": None, "in_window": None, "why": None}
    if t_in is None:
        out["why"] = "The roast was never marked in the oven."
    elif pull is None:
        out["why"] = "No pull was logged, so there is nothing to compare the forecast with."
    elif pull <= t_in:
        out["why"] = "The pull is logged before the roast went in."
    else:
        half = out["halfway"] = t_in + (pull - t_in) / 2
        f = _last_before(fs, half)
        if f is None:
            out["why"] = "No forecast was recorded in the first half of the cook."
        else:
            out["forecast"] = _forecast_dict(f, pull)
            out["error_min"] = out["forecast"]["error_min"]
            if f.lo is not None and f.hi is not None:
                out["in_window"] = f.lo <= pull <= f.hi
    return out


def _chart_points(fs: list[Forecast], keep: list[Forecast]) -> list[Forecast]:
    """At most one forecast per HISTORY_EVERY, like the dashboard's history, plus the ones in `keep`."""
    out: list[Forecast] = []
    last = None
    for f in fs:
        if last is None or f.computed_at - last >= HISTORY_EVERY:
            last = f.computed_at
            out.append(f)
        elif f in keep:
            out.append(f)
    return out


def _forecast_section(fs: list[Forecast], t_in: datetime | None, pull: datetime | None) -> dict[str, Any]:
    marks: list[tuple[float, Forecast]] = []
    if fs and pull is not None:
        for frac in CHECKPOINTS:
            f = fs[0] if frac == 0 else _last_before(fs, t_in + (pull - t_in) * frac)
            if f is not None:
                marks.append((frac, f))
    return {"points": [_forecast_dict(f, pull) for f in _chart_points(fs, [f for _, f in marks] or fs[-1:])],
            "checkpoints": [{"fraction": frac, **_forecast_dict(f, pull)} for frac, f in marks],
            "why": None if fs else "No forecasts were recorded while the roast was in the oven."}


# ------------------------------------------------------------------ phases

def _phases(eng: CookEngine) -> list[dict[str, Any]]:
    """Time in each phase, in order. The last one of an unfinished cook has no end."""
    starts: list[tuple[Phase, datetime]] = []
    for e in eng.events:
        if not _is_marker(e) and (not starts or starts[-1][0] != e.phase):
            starts.append((e.phase, e.t))
    ends = [t for _, t in starts[1:]] + [None]
    return [{"phase": ph.value, "start": t, "end": end, "minutes": None if end is None else _minutes(end - t)}
            for (ph, t), end in zip(starts, ends) if ph != Phase.DONE]


def plan_at_pull(plan: CookPlan, changes: list[PlanChange], pull: datetime) -> CookPlan:
    """The plan in force at the pull. A pull temperature worked out from a serving temperature stops moving at the pull, and
    its exact value is saved, and sometimes logged, just after it. So the app's lines after the pull are not changes, up to
    a new serving temperature."""
    if plan_at(plan, changes, pull).serve_temp_f is not None:
        until = next((c.t for c in changes if c.field == "serve_temp_f" and c.t > pull), None)
        changes = [c for c in changes if not (c.field == "pull_temp_f" and c.by == "app" and c.t > pull and (until is None or c.t < until))]
    return plan_at(plan, changes, pull)


def _plan_for_pull(eng: CookEngine, changes: list[PlanChange], pull: datetime | None) -> CookPlan:
    """The plan the pull is judged by: the one in force when the roast came out. For a cut with a safe temperature the pull
    temperature is the higher of that one and the last saved one, so a change can only make the check stricter."""
    if pull is None:
        return eng.plan
    plan = plan_at_pull(eng.plan, changes, pull)
    if profiles.safe_temp_f(eng.roast.cut) is not None:
        plan.pull_temp_f = max(plan.pull_temp_f, eng.plan.pull_temp_f)
    return plan


def _pull_section(eng: CookEngine, t_in: datetime | None, pull: datetime | None, plan: CookPlan) -> dict[str, Any]:
    target = planner.target_pull_time(plan)
    out: dict[str, Any] = {
        "t": pull, "target": target, "late_min": None if pull is None or target is None else _minutes(pull - target),
        "temp_target_f": plan.pull_temp_f, "reached": None, "reached_why": None, "why": None}
    if pull is None:
        out["why"] = "No pull was logged."
    # When every meat probe was at pull temperature: the coolest one decides, as in the engine. A probe
    # with nothing recent is left out, or one reading typed in hours ago would hold this back for good.
    latest: dict[str, Reading] = {}
    for r in eng.readings:
        if r.role != ProbeRole.MEAT or t_in is None or r.t < t_in or (pull is not None and r.t > pull):
            continue
        latest[r.probe_id] = r
        if min(x.temp_f for x in latest.values() if r.t - x.t <= STALE_AFTER) >= plan.pull_temp_f:
            out["reached"] = r.t
            break
    if out["reached"] is None:
        out["reached_why"] = (f"No meat reading had reached {plan.pull_temp_f:.0f} F by the pull." if latest and pull
                              else f"No meat reading reached {plan.pull_temp_f:.0f} F." if latest
                              else "No meat readings in the oven.")
    return out


# ------------------------------------------------------------------ temperatures

def _temps(eng: CookEngine, fs: list[Forecast], pull: datetime | None) -> dict[str, Any]:
    """What each meat probe read at the pull and at its highest in the rest.

    The rest ends at the sear, or at done without one, as in CookEngine._predict_post: what a probe
    reads in a sear, or on the counter afterwards, is not carryover.
    """
    safe_f = profiles.safe_temp_f(eng.roast.cut)
    out: dict[str, Any] = {"probes": [], "forecast_peak_f": fs[-1].peak_temp_f if fs and pull else None,
                           "safe_temp_f": safe_f, "reached_safe": None,
                           "safe_why": None, "safe_skipped_f": [], "one_spot": None, "why": None}
    if pull is None:
        out["why"] = "No pull was logged."
        return out
    end = eng.phase_start(Phase.SEAR) or eng.phase_start(Phase.DONE)
    trusted, moves = eng.unchecked_moves(end)   # without the readings of a probe that may have moved (#194)
    for pid in eng.meat_probe_ids():
        rs = [r for r in eng.readings if r.probe_id == pid]
        _, rest, at_pull = around_pull(rs, pull, end)
        peak = max(rest, key=lambda r: r.temp_f) if rest else None
        why = None
        if peak is None:
            why = "No readings in the rest."
        elif at_pull is None:
            why = f"No reading in the {RECENT.seconds // 60} min before the pull."
        out["probes"].append({
            "probe_id": pid, "manual": all(r.source == "manual" for r in rs),
            "at_pull_f": at_pull and at_pull.temp_f, "peak_f": peak and peak.temp_f, "peak_t": peak and peak.t,
            "carryover_f": round(peak.temp_f - at_pull.temp_f, 1) if peak and at_pull else None,
            # the rest was cut short: the real peak may have been higher
            "still_rising": bool(peak and at_pull and end and peak.temp_f > at_pull.temp_f
                                 and end - peak.t <= STALE_AFTER),
            "why": why})
    if not out["probes"]:
        out["why"] = "No meat readings."
    if safe_f is not None:
        # the same rule as the live page (safecheck.py, #224, #235)
        held: dict[str, tuple[Reading, list[Reading]]] = {}
        highest, doubt, skipped = safe_result(eng.readings, eng.meat_probe_ids(), trusted, moves, eng.first_jumps(end),
                                              pull, end, safe_f, held)
        if doubt is not None and eng.confirmed_only(doubt, end):
            out["safe_why"] = (f"{typed_name(doubt.probe_id)} jumped {doubt.to_f - doubt.from_f:.0f} F at {clock(doubt.t)}. Its position was "
                               "confirmed, but no other thermometer reading was entered to check it.")
        elif doubt is not None:
            out["safe_why"] = (f"{typed_name(doubt.probe_id)} jumped {doubt.to_f - doubt.from_f:.0f} F at {clock(doubt.t)} and may have "
                               "moved. No other thermometer reading was entered to check it.")
        elif highest:
            out["reached_safe"] = min(highest.values()) >= safe_f
            if out["reached_safe"] and (gone := silent_probes(eng.readings, eng.meat_probe_ids(), pull, end, safe_f, eng.t_in)):
                r = min(gone, key=lambda r: r.temp_f)   # not known: the probe may have ended colder than any other
                out["reached_safe"] = None
                out["safe_why"] = (f"{typed_name(r.probe_id)} last read {r.temp_f:.0f} F at {clock(r.t)} and then went silent. No "
                                   f"hand check of {safe_f:.0f} F or more was entered in the rest after that to settle it.")
            elif out["reached_safe"]:
                out["safe_skipped_f"] = [c.temp_f for c in skipped]
                settled = settled_probes(eng.readings, eng.meat_probe_ids(), pull, end, safe_f, eng.t_in)
                if profiles.two_spots(eng.roast.cut) and (settled or len(highest) == 1):   # as the live note `one-spot-reached` (#647)
                    out["one_spot"] = eng.one_spot()
                if settled:   # the page shows this first (#606)
                    out["safe_why"] = " ".join(silent_settled(typed_name(last.probe_id), last.temp_f, c.temp_f, c.t) for last, c in settled)
                    if profiles.two_spots(eng.roast.cut):   # #605
                        out["safe_why"] += " A hand check does not say which spot it read, so check both before carving."
                    if skipped:   # safe_why replaces the page's own line, so the left-out check is said here
                        one = len(skipped) == 1
                        out["safe_why"] += (f" The {' and '.join(f'{c.temp_f:.0f}°F' for c in skipped)} hand {'check' if one else 'checks'} "
                                            f"before the pull {'was' if one else 'were'} not counted.")
            elif min(highest, key=highest.__getitem__) in held:   # name the spot that read low, so the page does not say "never read that high" of a 147 F peak
                lowest = min(highest, key=highest.__getitem__)
                spot, ignored = held[lowest]
                name = typed_name(lowest)
                out["safe_why"] = (f"{name} {'read' if spot.source == 'manual' else 'peaked at'} {spot.temp_f:.0f} F at "
                                   f"{clock(spot.t)}, below {safe_f:.0f} F."
                                   + (f" A higher reading, {ignored[-1].temp_f:.0f} F at {clock(ignored[-1].t)}, did not count: "
                                      "meat does not warm that fast." if ignored else ""))
    return out


# ------------------------------------------------------------------ oven

def _longest_hold(amb: list[Reading], periods: list[dict[str, Any]], doors: list[datetime],
                  recovering: list[tuple[datetime, datetime]]) -> dict[str, Any] | None:
    """The longest stretch in which the oven probe stayed within OVEN_HOLD_F of its own settled reading (`read_f`, the median)
    at one set point, from roast in to the end of `periods`. It is measured from the oven's usual reading and not from the dial,
    so an oven that reads 19 F above its set point still holds it. A set point change, a logged door opening or a silence of
    more than STALE_AFTER ends a stretch, and readings from the climb back after a door (`recovering`) are left out, as in the
    periods. The stretch runs from its first to its last reading. None when no period has a settled reading."""
    best: dict[str, Any] | None = None
    run: tuple[datetime, datetime, int] | None = None   # first and last reading of the stretch, and its period
    for r in amb:
        i = next((i for i, p in enumerate(periods) if p["start"] <= r.t < p["end"]), None)
        if i is None or periods[i]["read_f"] is None or any(a <= r.t < b for a, b in recovering):
            continue
        if abs(r.temp_f - periods[i]["read_f"]) > OVEN_HOLD_F:
            run = None
            continue
        if run is None or run[2] != i or r.t - run[1] > STALE_AFTER or any(run[1] <= d < r.t for d in doors):
            run = (r.t, r.t, i)
        else:
            run = (run[0], r.t, i)
        if best is None or _minutes(run[1] - run[0]) > best["minutes"]:
            best = {"start": run[0], "end": run[1], "minutes": _minutes(run[1] - run[0]), "setpoint_f": periods[i]["setpoint_f"],
                    "read_f": periods[i]["read_f"], "within_f": OVEN_HOLD_F}
    return best


def _oven(eng: CookEngine, t_in: datetime | None, end: datetime | None, done: datetime | None) -> dict[str, Any]:
    plan = eng.plan
    out: dict[str, Any] = {"periods": [], "offset_f": None, "why": None,
                           "cold_start": plan.cold_start, "heatup_min": None, "heatup_setpoint_f": None,
                           "heatup_why": None, "sear_setpoint_f": None, "sear_highest_f": None,
                           "longest_hold": None, "hold_why": None}
    amb = [r for r in eng.readings if r.role == ProbeRole.AMBIENT]
    if t_in is None or end is None or end <= t_in:
        out["why"] = ("The roast was never marked in the oven." if t_in is None
                      else "Nothing was recorded after the roast went in." if done is None and _logged_pull(eng) is None
                      else "No time in the oven was recorded.")
        return out
    sched = eng.schedule(t_in)
    sps: list[tuple[datetime, float]] = []
    for t, sp in sched.setpoints:
        if t < end and (not sps or sps[-1][1] != sp):
            sps.append((t, sp))
    # Readings while the oven climbs back from a door opening say nothing about where it holds (#136).
    recovering = [(d, d + door_recovery(sched.setpoint_at(d))) for d in sched.doors]
    diffs: list[float] = []
    for i, (t, sp) in enumerate(sps):
        t_end = sps[i + 1][0] if i + 1 < len(sps) else end
        settled = t + (COLD_SETTLE if i == 0 and plan.cold_start else OVEN_SETTLE)
        rs = [r for r in amb if settled <= r.t < t_end]
        vals = [r.temp_f for r in rs if not any(a <= r.t < b for a, b in recovering)]
        diffs += [v - sp for v in vals]
        out["periods"].append({"start": t, "end": t_end, "setpoint_f": sp,
                               "read_f": round(median(vals), 1) if vals else None,
                               "why": None if vals else "No oven readings." if not amb
                               else "Changed before the oven settled." if t_end < settled
                               else "Every settled oven reading was just after a door opening." if rs
                               else "No oven readings once it settled."})
    out["longest_hold"] = _longest_hold(amb, out["periods"], sched.doors, recovering)
    if out["longest_hold"] is None:
        out["hold_why"] = "No oven probe readings." if not amb else "No set point had settled oven readings."
    if diffs:
        out["offset_f"] = round(median(diffs), 1)
    elif not amb:
        out["why"] = "No oven probe readings."

    if plan.cold_start:
        prev = None
        for r in amb:
            if r.t > end:
                break
            if r.t >= t_in and r.temp_f >= sched.setpoint_at(r.t) - OVEN_REACHED_F:
                # without a cooler reading just before, the oven got there at some earlier, unknown time
                if prev is None or r.t - prev.t > RECENT:
                    out["heatup_why"] = "No oven readings while it heated up."
                elif prev.t < t_in and prev.temp_f >= sched.setpoint_at(t_in) - OVEN_REACHED_F:
                    out["heatup_why"] = "The oven was already hot when the roast went in."
                else:
                    out["heatup_min"] = _minutes(r.t - t_in)
                    out["heatup_setpoint_f"] = sched.setpoint_at(r.t)
                break
            prev = r
        else:
            out["heatup_why"] = "The oven probe never read the set point." if amb else "No oven probe readings."

    hot = [e for e in eng.events if e.phase in (Phase.SEAR_PREHEAT, Phase.SEAR)]
    if hot:
        out["sear_setpoint_f"] = next((e.oven_setpoint_f for e in reversed(hot) if e.oven_setpoint_f is not None),
                                      plan.sear_oven_f)
        vals = [r.temp_f for r in amb if r.t >= hot[0].t and (done is None or r.t <= done)]
        out["sear_highest_f"] = max(vals) if vals else None
    return out


# ------------------------------------------------------------------ probes

def _gaps(eng: CookEngine, t_in: datetime | None, last_entry: datetime | None) -> list[dict[str, Any]]:
    """Silences longer than the dashboard's stale limit, from roast in until the probe was no longer
    needed: the sear for a meat probe, done for the oven probe. A cook never marked done ends at its
    last entry of any kind, typed-in readings and button presses included. Typed-in readings are not
    expected to be regular, so they get no gaps of their own."""
    if t_in is None:
        return []
    done = eng.phase_start(Phase.DONE)
    by: dict[str, list[Reading]] = {}
    for r in eng.readings:
        if r.source != "manual":
            by.setdefault(r.probe_id, []).append(r)
    out = []
    for pid, rs in by.items():
        end = done or last_entry or t_in
        if rs[0].role == ProbeRole.MEAT:
            end = eng.phase_start(Phase.SEAR) or end
        ts = [t_in] + [r.t for r in rs if t_in < r.t < end] + [end]
        # a reading from just before roast in means the probe was there when it went in
        ts[0] = max([r.t for r in rs if r.t <= t_in], default=t_in)
        out += [{"probe_id": pid, "start": max(a, t_in), "end": b, "minutes": _minutes(b - max(a, t_in))}
                for a, b in zip(ts, ts[1:]) if b - max(a, t_in) > STALE_AFTER]
    return sorted(out, key=lambda g: g["start"])


# ------------------------------------------------------------------ log

def _alert_time(s: str | None) -> datetime | None:
    """When a kept alert was raised, or None if its line does not say in a way that can be put in order."""
    try:
        return _aware(_dt(s))
    except (ValueError, OSError, OverflowError):
        return None


def _log_alerts(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The warnings and alarms. The repeats of one pull alarm are one entry, at the time it first sounded."""
    out: list[dict[str, Any]] = []
    alarms: dict[str, dict[str, Any]] = {}
    for a in alerts:
        if a["level"] == "info":
            continue
        t, alarm = _alert_time(a["t"]), a.get("pull_alarm")
        first = alarms.get(alarm) if alarm else None
        if first is not None:
            first["count"] += 1
            if t is not None:   # an edited or imported file may not be in order
                first.update(t=min(first["t"] or t, t), last_t=max(first["last_t"] or t, t))
            continue
        out.append({"t": t, "kind": "alert", "level": a["level"], "text": a["text"], "count": 1, "last_t": t})
        if alarm:
            alarms[alarm] = out[-1]
    return out


def log_notes(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The notes that have a time (timed_notes.py, #463), as entries of the log."""
    return [{"t": n["t"], "kind": "note", "id": n["id"], "text": n["text"]} for n in notes]


# The plan changes the log lists: what a cook can change once the roast is in, and the first oven temperature.
_LOG_PLAN = ("dinner_time", "pull_temp_f", "serve_temp_f", "rest_min", "low_oven_f")


def _log_plan(changes: list[PlanChange]) -> list[dict[str, Any]]:
    """The plan changes someone made. The app's own moves of a pull temperature it works out are not listed."""
    return [{"t": c.t, "kind": "plan", "field": c.field, "old": c.old, "new": c.new}
            for c in changes if c.by != "app" and c.field in _LOG_PLAN]


def _log(eng: CookEngine, gaps: list[dict[str, Any]], alerts: list[dict[str, Any]],
         notes: list[dict[str, Any]], changes: list[PlanChange]) -> list[dict[str, Any]]:
    """What happened in the cook as one list, oldest first (#212): phase changes, set points, door openings, typed-in
    readings, probe gaps (at their start), plan changes (#132), warnings and alarms, and the notes that have a time. Entries with the same time stay in that order, and in the
    order they were logged. An alert whose time can't be read goes last, with `t` None. The free-text note has no time,
    so it is not here."""
    out: list[dict[str, Any]] = []
    phase = setpoint = None
    for e in eng.events:
        if _is_door(e):
            out.append({"t": e.t, "kind": "door"})
        elif not _is_marker(e):
            out.append({"t": e.t, "kind": "phase", "phase": e.phase.value, "from": phase})
            phase = e.phase.value
        # a phase mark often carries the set point the oven already has: that is not a change
        if e.oven_setpoint_f is not None and (_is_marker(e) or e.oven_setpoint_f != setpoint):
            out.append({"t": e.t, "kind": "setpoint", "setpoint_f": e.oven_setpoint_f})
            setpoint = e.oven_setpoint_f
    out += [{"t": r.t, "kind": "reading", "probe_id": r.probe_id, "temp_f": r.temp_f}
            for r in eng.readings if r.source == "manual"]
    out += [{"t": g["start"], "kind": "gap", "probe_id": g["probe_id"], "end": g["end"], "minutes": g["minutes"]} for g in gaps]
    out += _log_plan(changes) + _log_alerts(alerts) + log_notes(notes)
    return sorted((x for x in out if x["t"] is not None), key=lambda x: x["t"]) + [x for x in out if x["t"] is None]


# ------------------------------------------------------------------ whole cook

def cook_label(cook_id: str) -> str | None:
    """The label typed at setup. Only its slug is saved, as part of the cook id."""
    m = re.fullmatch(r"\d{8}-\d{4}-(.+)", cook_id)
    return None if not m or re.fullmatch(r"\d+", m[1]) else m[1].replace("-", " ")


def _created(cook_id: str) -> datetime | None:
    """When the cook was set up, from its id. The id holds the wall clock time of the machine that set
    it up but not its time zone, so it is returned as that clock time in UTC, the same on any server;
    the page shows it in UTC, which gives back the clock time in the id."""
    try:
        return datetime.strptime(cook_id[:13], "%Y%m%d-%H%M").replace(tzinfo=UTC)
    except (ValueError, OSError, OverflowError):
        return None


def _predictions(store: CookStore, cid: str) -> tuple[list[Any], list[str]]:
    """(records, problems). A log that can't be read costs the forecasts, not the whole debrief."""
    try:
        return store.load_predictions(cid), []
    except (OSError, ValueError):
        return [], ["The forecast log (predictions.jsonl) could not be read."]


def _logged_pull(eng: CookEngine) -> datetime | None:
    """As in the engine: a cook that went straight to the sear preheat was pulled then."""
    return eng.phase_start(Phase.REST) or eng.phase_start(Phase.SEAR_PREHEAT)


def _cook_forecasts(eng: CookEngine, records: list[Any], last_entry: datetime | None) -> list[Forecast]:
    if eng.t_in is None:
        return []
    # Opening an abandoned cook again, even days later, logs more low-roast forecasts. Stop at its data.
    end = _logged_pull(eng) or eng.phase_start(Phase.DONE) or max(last_entry or eng.t_in, eng.t_in) + OPEN_COOK_TAIL
    return _forecasts(records, eng.t_in, end)


# What a new cook can copy from this one, by the names the profile and the plan use. The new roast's own numbers (weight,
# size, starting temperature), its dinner time and its probes are left out.
_SETUP_FIELDS = ("pull_temp_f", "cold_start", "low_oven_f", "rest_min", "rest_uncovered", "sear_oven_f",
                 "sear_preheat_min", "sear_min", "buffer_min", "convection")


def _setup(eng: CookEngine) -> dict[str, Any] | None:
    """The cook's settings, for starting another like it. None until the roast is pulled, and for a cook from
    before profiles were saved. The plan is not told when the oven is set differently during the cook, so the
    oven temperatures are the logged ones where there are any."""
    pull = _logged_pull(eng)
    if eng.plan.profile is None or eng.t_in is None or pull is None:
        return None
    logged = [e for e in eng.events if e.oven_setpoint_f]
    low = [e.oven_setpoint_f for e in logged if e.phase == Phase.LOW_ROAST and e.t <= pull]
    sear = [e.oven_setpoint_f for e in logged if e.phase in (Phase.SEAR_PREHEAT, Phase.SEAR)]
    out = {"profile": eng.plan.profile, "bone_in": eng.roast.bone_in,
           **{k: getattr(eng.plan, k) for k in _SETUP_FIELDS},
           "serve_temp_f": planner.serve_target_f(eng.plan, eng.roast.cut)}   # None for a cut that can't have one
    if low:
        out["low_oven_f"] = low[0]
    if sear:
        out["sear_oven_f"] = sear[0]
    steps = [f for i, f in enumerate(low) if i == 0 or f != low[i - 1]]
    return {**out, "oven_changes_f": steps[1:]}


def _summary(cid: str, eng: CookEngine) -> dict[str, Any]:
    return {"id": cid, "label": cook_label(cid), "created": _created(cid), "start": eng.t_in,
            "cut_name": profiles.cut_name(eng.roast.cut), "weight_lb": eng.roast.weight_lb,
            "finished": eng.phase_start(Phase.DONE) is not None,
            "phase": (eng.phase_at(eng.events[-1].t) if eng.events else Phase.SETUP).value,
            "setup": _setup(eng)}


def debrief(store: CookStore, cid: str) -> dict[str, Any]:
    eng = store.load_engine(cid)
    eng.plan.dinner_time = _aware(eng.plan.dinner_time)
    records, problems = _predictions(store, cid)
    if bad := store.bad_events(cid):
        problems.append(skipped_events([b.line for b in bad]))
    t_in, pull, done = eng.t_in, _logged_pull(eng), eng.phase_start(Phase.DONE)
    last_entry = max([r.t for r in eng.readings[-1:]] + [e.t for e in eng.events[-1:]], default=None)
    fs = _cook_forecasts(eng, records, last_entry)
    if pull is not None and t_in is not None and pull <= t_in:
        fs = []
    changes, sear = store.plan_changes(cid), eng.phase_start(Phase.SEAR)
    rest_end = sear or done
    dinner = (plan_at(eng.plan, changes, done) if done else eng.plan).dinner_time
    rest_min = (plan_at(eng.plan, changes, rest_end) if rest_end else eng.plan).rest_min
    gaps, alerts = _gaps(eng, t_in, last_entry), notices.read_cook(store.path(cid))
    return {
        **_summary(cid, eng),
        "profile": profiles.display_info(eng.roast, eng.plan), "roast": roast_to_dict(eng.roast), "plan": plan_to_dict(eng.plan),
        "accuracy": _accuracy(fs, t_in, pull),
        "forecast": _forecast_section(fs, t_in, pull),
        "pull": _pull_section(eng, t_in, pull, _plan_for_pull(eng, changes, pull)),
        "dinner": {"t": done, "target": dinner,
                   "late_min": None if done is None or dinner is None else _minutes(done - dinner),
                   "why": "The cook was never marked done." if done is None else
                   "No dinner time was set." if dinner is None else None},
        "phases": _phases(eng),
        "rest": {"minutes": None if pull is None or rest_end is None or rest_end < pull else _minutes(rest_end - pull),
                 "planned_min": rest_min},
        "temps": _temps(eng, fs, pull),
        "oven": _oven(eng, t_in, pull or done or last_entry, done),
        "gaps": gaps,
        "stale_after_min": _minutes(STALE_AFTER),
        "radio_probes": len({r.probe_id for r in eng.readings if r.source != "manual"}),
        "readings_received": sum(r.source != "manual" for r in eng.readings),
        "manual_readings": sum(r.source == "manual" for r in eng.readings),
        "door_openings": sum(_is_door(e) for e in eng.events),
        "notes": read_notes(store.path(cid)),
        "alerts": alerts,
        "log": _log(eng, gaps, alerts, timed_notes.read(store.path(cid)), changes),
        "problems": problems,
    }


def crew_names(store: CookStore) -> list[str]:
    """Every name on any cook here, once each, for the page to suggest. Nothing is saved: it is read off the cooks."""
    seen: dict[str, str] = {}
    for cid in store.list_cooks():
        try:
            roast = roast_from_dict(json.loads((store.path(cid) / "roast.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        for m in roast.crew:
            seen.setdefault(m.name.casefold(), m.name)
    return sorted(seen.values(), key=str.casefold)


def _list_entry(store: CookStore, cid: str) -> tuple[dict[str, Any], bool]:
    """(entry, whether to keep it). An entry whose forecast log could not be read is not kept: the cause may pass (a file
    lock on Windows), and the files of a finished cook do not change again, so a kept one would never be corrected."""
    # no readings: they are by far the longest file and nothing in the list needs them
    d = store.path(cid)
    eng = CookEngine(roast_from_dict(json.loads((d / "roast.json").read_text(encoding="utf-8"))),
                     plan_from_dict(json.loads((d / "plan.json").read_text(encoding="utf-8"))))
    for e in store.events(cid):
        eng.add_event(e)
    pull = _logged_pull(eng)
    records, problems = _predictions(store, cid) if eng.t_in and pull else ([], [])
    fs = _cook_forecasts(eng, records, None)
    return {**_summary(cid, eng), "error_min": _accuracy(fs, eng.t_in, pull)["error_min"], "problem": None}, not problems


# The list reads every cook's forecasts, which takes time that grows with the number and length of cooks (#138).
# An entry is rebuilt only when one of the files it is built from has changed (modification time or size).
_LIST_FILES = ("roast.json", "plan.json", "events.jsonl", "predictions.jsonl")
_list_cache: dict[tuple[str, str], tuple[tuple[Any, ...], dict[str, Any]]] = {}
_list_lock = threading.Lock()


def _list_key(folder: Path) -> tuple[Any, ...]:
    key: list[Any] = []
    for name in _LIST_FILES:
        try:
            st = (folder / name).stat()
            key.append((st.st_mtime_ns, st.st_size))
        except OSError:
            key.append(None)
    return tuple(key)


def list_cooks(store: CookStore) -> list[dict[str, Any]]:
    """One entry per cook, newest first. A cook that can't be read is listed with a `problem`."""
    out = []
    root = str(store.root.resolve())
    ids = store.list_cooks()
    with _list_lock:
        for gone in [k for k in _list_cache if k[0] == root and k[1] not in ids]:
            del _list_cache[gone]
    for cid in ids:
        try:
            key = _list_key(store.path(cid))
            with _list_lock:
                hit = _list_cache.get((root, cid))
            if hit is not None and hit[0] == key:
                out.append(dict(hit[1]))
                continue
            entry, keep = _list_entry(store, cid)
            if keep:
                with _list_lock:
                    _list_cache[(root, cid)] = (key, entry)
            out.append(dict(entry))
        except Exception as e:  # whatever is wrong with one folder, the others must still show
            out.append({"id": cid, "label": cook_label(cid), "created": _created(cid), "start": None, "cut_name": None,
                        "weight_lb": None, "finished": False, "phase": None, "setup": None, "error_min": None,
                        "problem": f"This cook's files could not be read ({type(e).__name__})."})

    def when(c: dict[str, Any]) -> tuple[float, str]:
        t = c["start"] or c["created"]
        return (t.timestamp() if t else 0.0, c["id"])
    return sorted(out, key=when, reverse=True)


# ------------------------------------------------------------------ notes

def read_notes(folder: Path) -> str:
    try:
        return (folder / NOTES_FILE).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def write_notes(folder: Path, text: Any) -> str:
    """Save the cook's notes and return them as saved. Written to a temporary file that then takes the
    old one's place, so a crash never leaves half a note. ValueError if the text can't be saved."""
    if not isinstance(text, str):
        raise ValueError("notes must be text")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > NOTES_MAX:
        raise ValueError(f"notes can be at most {NOTES_MAX:,} characters (this is {len(text):,})")
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("notes contain characters that can't be saved") from None
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".notes-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, folder / NOTES_FILE)
    except OSError:
        Path(tmp).unlink(missing_ok=True)
        raise
    return text
