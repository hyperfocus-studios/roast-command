"""What the Cookers page shows (#135): every run of each saved cooker, measured from its own air readings.

A cooker's runs come from two places:

* cooks that recorded it (`CookPlan.cookers`), measured here from their saved logs, and
* `data/cookers/<id>/profile.json`, written by whatever teaches the profile. It can hold runs that are not cooks
  (an empty-oven test) or that needed a correction, and the scores of the profile's forecasts. A cook listed there is
  not measured again.

The format of both is in docs/SERVER.md ("Cooker profiles"). Only the page reads this: no prediction does.
"""
from __future__ import annotations

import json
import logging
import math
import threading
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from .archive import own_cooks
from .cooker_profile import GAP_MIN, SETTLE_BAND_F, Command, Run, door_dips, load_run, measure
from .cookers import CookerStore, cooker_to_dict
from .debrief import cook_label
from .models import Cooker, Phase
from .store import CookStore

log = logging.getLogger(__name__)

RUN_POINTS = 200          # the small chart of a whole run
CHANGE_POINTS = 100       # one line of the set-point change chart
CHANGE_MIN = 60.0         # how long a change is followed
DOOR_BEFORE_MIN, DOOR_AFTER_MIN = 1.0, 15.0
COOL_MIN = 30.0
END_MARGIN_MIN = 2.0      # the door is already open when the last step is marked
READY_RUNS = 3            # fewer scored runs than this say little about the next one


def _thin(m: np.ndarray, f: np.ndarray, points: int, digits: int = 1) -> list[list[float]]:
    """At most ``points`` readings, evenly picked, with the first, the last and the highest kept."""
    if len(m) > points:
        keep = np.linspace(0, len(m) - 1, points - 1).round().astype(int)
        keep = np.unique(np.append(keep, int(np.argmax(f))))
        m, f = m[keep], f[keep]
    return [[round(float(a), 2), round(float(b), digits)] for a, b in zip(m, f)]


def _next(run: Run, at: float) -> float:
    return min((c.m for c in run.commands if c.m > at + 1e-6), default=np.inf)


def _until_gap(m: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    gaps = np.flatnonzero(np.diff(m) > GAP_MIN)
    return (m[:gaps[0] + 1], f[:gaps[0] + 1]) if len(gaps) else (m, f)


def _settle_min(m: np.ndarray, f: np.ndarray, peak_min: float, setpoint_f: float) -> float | None:
    """Minutes from the change until the air, past its peak, is within 10 F of the set point. None: not seen."""
    back = np.flatnonzero((m >= peak_min - 1e-6) & (f <= setpoint_f + SETTLE_BAND_F))
    return round(float(m[back[0]]), 1) if len(back) else None


def _how(run: Run, c: Command) -> str:
    if c.kind == "load":
        return "cold" if c.from_cold else "in"
    before = [x for x in run.commands if x.m < c.m - 0.05 and x.kind in ("setpoint", "load")]
    if not before:
        return "cold"
    return "down" if (before[-1].setpoint_f or 0) > (c.setpoint_f or 0) else "up"


def _roast_in(run: Run, at: float) -> bool:
    moves = [c.kind for c in run.commands if c.m <= at + 1e-6 and c.kind in ("load", "unload")]
    return bool(moves) and moves[-1] == "load"


def run_data(run: Run, run_id: str, name: str) -> dict[str, Any]:
    """One run as the page takes it. Minutes are from the first reading; temperatures are deg F."""
    got = measure(run)
    changes, doors, cooldowns = [], [], []
    for x in got.climbs:
        c = next(c for c in run.commands if c.m == x.m and c.kind in ("setpoint", "load"))
        keep = (run.m >= x.m) & (run.m < min(_next(run, x.m), x.m + CHANGE_MIN))
        m, f = _until_gap(run.m[keep] - x.m, run.f[keep])
        changes.append({"at_min": round(x.m, 1), "how": _how(run, c), "setpoint_f": x.setpoint_f,
                        "overshoot_f": round(x.overshoot_f), "at_least": bool(x.cut_short), "peak_min": round(x.heat_min, 1),
                        "settle_min": None if x.cut_short else _settle_min(m, f, x.heat_min, x.setpoint_f),
                        "roast": _roast_in(run, x.m), "air": _thin(m, f - x.setpoint_f, CHANGE_POINTS)})
    bottoms = {float(run.m[a]): float(run.m[b]) for a, b in door_dips(run.m, run.f)}
    for x in got.dips:
        bottom = bottoms[x.m]
        end = min(_next(run, bottom + 1.0), min((a for a in bottoms if a > bottom), default=np.inf), x.m + DOOR_AFTER_MIN)
        keep = (run.m >= x.m - DOOR_BEFORE_MIN) & (run.m < end)
        doors.append({"at_min": round(x.m, 1), "from_f": round(x.from_f), "to_f": round(x.to_f), "share": round(x.frac, 2),
                      "back_min": None if x.back_min is None else round(bottom - x.m + x.back_min, 1),
                      "logged": x.logged, "air": _thin(run.m[keep] - x.m, run.f[keep] - x.from_f, CHANGE_POINTS)})
    empty = not any(c.kind == "load" for c in run.commands)
    # In a cook nobody logs the oven going off, so only an empty run shows a cooldown.
    off = [(c.m, _next(run, c.m)) for c in run.commands if c.kind == "off"] if empty else []
    for x in got.cools:
        span = next(((a, b) for a, b in off if a <= x.m < b), None)
        if span is None:
            continue
        keep = (run.m >= x.m) & (run.m < min(span[1], x.m + COOL_MIN))
        cooldowns.append({"at_min": round(x.m, 1), "from_f": round(x.from_f), "tau_min": round(x.tau_min, 1),
                          "air": _thin(run.m[keep] - x.m, run.f[keep], 50)})
    return {
        "id": run_id, "name": name, "date": run.t0.date().isoformat(), "empty": empty,
        "minutes": round(float(run.m[-1])), "readings": len(run.m), "air": _thin(run.m, run.f, RUN_POINTS),
        "commands": [{"at_min": round(c.m, 1), "kind": c.kind, "setpoint_f": c.setpoint_f, "logged": c.logged} for c in run.commands],
        "changes": changes, "doors": doors, "cooldowns": cooldowns,
        "holds": [{"at_min": round(h.m, 1), "setpoint_f": h.setpoint_f, "offset_f": round(h.offset_f, 1),
                   "swing_f": round(h.swing_f, 1), "period_min": round(h.period_min, 1), "cycles": h.cycles} for h in got.holds],
    }


def _cook_run(store: CookStore, cid: str, one_cooker: bool) -> dict[str, Any] | None:
    """A cook as a run, or None when its oven air cannot be measured."""
    path = store.path(cid)
    if not ((path / "readings.jsonl").exists() and (path / "events.jsonl").exists()):
        return None
    run = load_run(path)
    # The oven's part ends when the roast is served, or at the pull when the sear was somewhere else.
    last = ("off",) if one_cooker else ("off", "unload")
    end = next((c.m for c in run.commands if c.kind in last), None)
    if end is not None:
        keep = run.m < end - END_MARGIN_MIN
        run.m, run.f, run.commands = run.m[keep], run.f[keep], [c for c in run.commands if c.m < end]
    if len(run.m) < 20 or np.median(np.diff(run.m)) > GAP_MIN:
        return None        # typed readings: too few to see a thermostat
    if not any(c.kind == "load" for c in run.commands):
        return None        # the roast never went in
    label = cook_label(cid) or "cook"
    return run_data(run, cid, f"{label[0].upper()}{label[1:]}, {run.t0:%b} {run.t0.day}")


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num_or_none(v: Any) -> bool:
    return v is None or _num(v)


def _text(v: Any) -> bool:
    return isinstance(v, str) and bool(v)


def _flag(v: Any) -> bool:
    return isinstance(v, bool)


def _day(v: Any) -> bool:
    try:
        return isinstance(v, str) and date.fromisoformat(v).isoformat() == v
    except ValueError:
        return False


def _nums(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(map(_num, v))


def _air(v: Any) -> bool:
    return isinstance(v, list) and all(_nums(p) and len(p) == 2 for p in v)


# What profile.json must hold, as in docs/SERVER.md "Cooker profiles": a check, or [fields] for a list of rows.
RUN = {
    "id": _text, "name": _text, "date": _day, "empty": _flag, "minutes": _num, "readings": _num,
    "air": lambda v: _air(v) and bool(v),
    "commands": [{"at_min": _num, "kind": _text, "setpoint_f": _num_or_none, "logged": _flag}],
    "changes": [{"at_min": _num, "how": lambda v: v in ("cold", "in", "up", "down"), "setpoint_f": _num, "overshoot_f": _num,
                 "at_least": _flag, "peak_min": _num, "settle_min": _num_or_none, "roast": _flag, "air": _air}],
    "holds": [dict.fromkeys(("at_min", "setpoint_f", "offset_f", "swing_f", "period_min", "cycles"), _num)],
    "doors": [{"at_min": _num, "from_f": _num, "to_f": _num, "share": _num, "back_min": _num_or_none, "logged": _flag, "air": _air}],
    "cooldowns": [{"at_min": _num, "from_f": _num, "tau_min": lambda v: _num(v) and v > 0, "air": _air}],
}
SCORE = {
    "run": _text, "start_min": _num, "end_min": _num, "with_f": _num, "without_f": _num,
    "points": [{"now_min": _num, "t_min": _nums, "with_f": _nums, "without_f": _nums, "with_err_f": _num, "without_err_f": _num}],
}


def _check(row: Any, fields: dict[str, Any], where: str) -> None:
    """ValueError naming the first field that is missing or is not what the page needs."""
    if not isinstance(row, dict):
        raise ValueError(f"{where} is not an object")
    for name, want in fields.items():
        v, at = row.get(name), f"{where}.{name}"
        if isinstance(want, list):
            if not isinstance(v, list):
                raise ValueError(f"{at} is not a list")
            for i, x in enumerate(v):
                _check(x, want[0], f"{at}[{i}]")
        elif name not in row or not want(v):
            raise ValueError(f"{at} is missing or not usable")


def read_profile(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(runs, forecast) of a profile.json. ValueError when any part is not in the format, so the page can trust the rest."""
    d = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError("it is not an object")
    runs, forecast = d.get("runs", []), d.get("forecast", [])
    _check({"runs": runs, "forecast": forecast}, {"runs": [RUN], "forecast": [SCORE]}, "profile")
    if len({r["id"] for r in runs}) < len(runs) or len({t["run"] for t in forecast}) < len(forecast):
        raise ValueError("a run is listed twice")
    for t in forecast:
        if not t["points"] or any(not len(p["t_min"]) == len(p["with_f"]) == len(p["without_f"]) for p in t["points"]):
            raise ValueError(f"the forecast of {t['run']} has no points, or lists of different lengths")
    return runs, forecast


def status(runs: list[dict[str, Any]], forecast: list[dict[str, Any]]) -> dict[str, Any]:
    """Ready only when the profile's forecasts beat the app's own on runs it had not learned from."""
    ready = len({t["run"] for t in forecast}) >= READY_RUNS and (
        sum(t["with_f"] for t in forecast) < sum(t["without_f"] for t in forecast))
    return {"ready": ready, "runs": len(runs), "with_roast": sum(not r["empty"] for r in runs)}


def cooks_with_cookers(store: CookStore) -> list[tuple[str, dict[str, str]]]:
    """(cook id, its `plan.cookers`) of every cook recorded here that names a cooker, oldest first. An imported cook's
    ids belong to another computer, so it is never counted."""
    out = []
    for cid in own_cooks(store):
        try:
            used = json.loads((store.path(cid) / "plan.json").read_text(encoding="utf-8")).get("cookers")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(used, dict) and (used := {k: v for k, v in used.items() if isinstance(v, str)}):
            out.append((cid, used))
    return out


class CookerRuns:
    """The runs of every saved cooker. A cook is measured once, and again only when its files change."""

    def __init__(self, store: CookStore, cookers: CookerStore):
        self.store, self.cookers = store, cookers
        self._mx = threading.Lock()
        self._seen: dict[str, tuple[tuple, dict[str, Any] | None]] = {}

    def catalog(self, running: set[str] = frozenset()) -> dict[str, list[dict[str, Any]]]:
        """``cookers``: every saved cooker with its runs, oldest first, and those of the deleted cookers moved to it.
        ``orphans``: the deleted cookers whose data has not been moved. ``running`` cooks are left out until they are closed."""
        with self._mx:
            homes = self.cookers.homes()
            named = [(cid, {ph: homes[i].id if i in homes else i for ph, i in used.items()}) for cid, used in cooks_with_cookers(self.store)]
            cooks = {i: sum(i in used.values() for _, used in named) for i in homes}
            mine = self._cooks_by_cooker(named, running)
            out = []
            for c in self.cookers.list():
                runs, forecast = self._runs_of(c.id, homes, mine)
                out.append({**cooker_to_dict(c), "cooks": cooks[c.id],
                            "moved_in": [{"id": m.id, "name": m.name} for m in self.cookers.moved_in(c.id)],
                            "status": status(runs, forecast), "runs": runs, "forecast": forecast})
            live = {c["id"] for c in out}
            lost = [c for i, c in homes.items() if c.id == i and i not in live]   # deleted, and not moved anywhere
            orphans = [{"id": c.id, "name": c.name, "kind": c.kind.value, "cooks": cooks[c.id], "runs": len(self._runs_of(c.id, homes, mine)[0])}
                       for c in sorted(lost, key=lambda c: c.name.casefold())]
            return {"cookers": out, "orphans": [o for o in orphans if o["cooks"] or o["runs"]]}

    def _runs_of(self, cooker_id: str, homes: dict[str, Cooker], mine: dict[str, list[tuple[str, bool]]]) -> tuple[list, list]:
        """(runs, forecast) of a cooker and of the ones moved to it."""
        runs: dict[str, dict[str, Any]] = {}
        forecast = []
        for src in sorted((i for i, c in homes.items() if c.id == cooker_id), key=lambda i: (i != cooker_id, i)):
            saved, scores = self._saved(src)
            new = {}   # a run's id here: two cookers can use one id for different runs
            for r in saved:
                if r["id"] in runs and runs[r["id"]] == r:
                    continue
                new[r["id"]] = r["id"] if r["id"] not in runs else f"{src}-{r['id']}"
                runs[new[r["id"]]] = {**r, "id": new[r["id"]]}
            forecast += [{**t, "run": new[t["run"]]} for t in scores if t["run"] in new]
            # a score can also be for a cook that is measured below, and not listed in the profile
            forecast += [t for t in scores if t["run"] not in {r["id"] for r in saved}]
        for cid, one in mine.get(cooker_id, []):
            if cid not in runs and (r := self._measured(cid, one)):
                runs[cid] = r
        return sorted(runs.values(), key=lambda r: r["date"]), [t for t in forecast if t["run"] in runs]

    @staticmethod
    def _cooks_by_cooker(named: list[tuple[str, dict[str, str]]], running: set[str]) -> dict[str, list[tuple[str, bool]]]:
        """(cook id, whether the sear was in the same cooker) by the cooker of the low roast."""
        out: dict[str, list[tuple[str, bool]]] = {}
        for cid, used in named:
            roast, sear = used.get(Phase.LOW_ROAST.value), used.get(Phase.SEAR.value)
            if roast is not None and cid not in running:
                out.setdefault(roast, []).append((cid, sear in (None, roast)))
        return out

    def _measured(self, cid: str, one_cooker: bool) -> dict[str, Any] | None:
        path = self.store.path(cid)
        try:
            now = tuple((s.st_mtime_ns, s.st_size) for s in ((path / n).stat() for n in ("readings.jsonl", "events.jsonl", "plan.json")))
        except OSError:
            return None
        key = (one_cooker, *now)
        if cid not in self._seen or self._seen[cid][0] != key:
            try:
                got = _cook_run(self.store, cid, one_cooker)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as e:   # one damaged log must not hide the rest
                log.warning("cook %s could not be measured for its cooker: %s", cid, e)
                got = None
            self._seen[cid] = (key, got)
        return self._seen[cid][1]

    def _saved(self, cooker_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        path: Path = self.cookers.root / cooker_id / "profile.json"
        try:
            return read_profile(path)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError) as e:
            log.warning("%s is not a cooker profile, so nothing in it is shown: %s", path, e)
        return [], []
