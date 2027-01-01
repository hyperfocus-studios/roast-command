"""Cook persistence: data/cooks/<cook_id>/{roast,plan}.json + {readings,events,predictions}.jsonl."""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from .limits import CREW_MAX, clean_name
from .models import CookPlan, CrewMember, Phase, PhaseEvent, Prediction, ProbeRole, Reading, Roast, Signal
from .spikes import drop_spikes

PLANS_FILE = "plans.jsonl"   # how plan.json changed during the cook; the format is in CONTRACT.md
DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "data" / "cooks"


def _dt(s: str | None) -> datetime | None:
    return None if s in (None, "") else datetime.fromisoformat(s)


def crew_to_list(crew: tuple[CrewMember, ...]) -> list[dict[str, str]]:
    return [{"name": m.name} for m in crew]


def roast_to_dict(r: Roast) -> dict[str, Any]:
    d = asdict(r)
    d["crew"] = crew_to_list(r.crew)
    if not d["crew"]:
        del d["crew"]  # a roast with no crew is saved as before
    return d


def crew_from_list(v: Any) -> tuple[CrewMember, ...]:
    """The crew in a saved or imported roast.json. An entry that can't be read, and any key but `name` (a role from a newer
    version, say), is skipped, so one never refuses the cook."""
    out: list[CrewMember] = []
    for p in v[:CREW_MAX * 4] if isinstance(v, list) else ():
        name = clean_name(p.get("name")) if isinstance(p, dict) else None
        if name is None or any(m.name.casefold() == name.casefold() for m in out) or len(out) >= CREW_MAX:
            continue
        out.append(CrewMember(name))
    return tuple(out)


def roast_from_dict(d: dict[str, Any]) -> Roast:
    names = {f.name for f in fields(Roast)} - {"crew"}
    return Roast(**{k: v for k, v in d.items() if k in names}, crew=crew_from_list(d.get("crew")))


def plan_to_dict(p: CookPlan) -> dict[str, Any]:
    d = asdict(p)
    d["dinner_time"] = p.dinner_time.isoformat() if p.dinner_time else None
    d["cookers"] = {phase.value: cooker_id for phase, cooker_id in p.cookers}
    if not d["cookers"]:
        del d["cookers"]  # cooks that name no cooker are saved and sent as before
    return d


def plan_from_dict(d: dict[str, Any]) -> CookPlan:
    names = {f.name for f in fields(CookPlan)}
    d = {k: v for k, v in d.items() if k in names}
    # cooks saved before rest_uncovered existed: the rest style followed the oven start
    d.setdefault("rest_uncovered", d.get("cold_start", False))
    d["dinner_time"] = _dt(d.get("dinner_time"))
    d["cookers"] = tuple((Phase(phase), cooker_id) for phase, cooker_id in (d.get("cookers") or {}).items())
    return CookPlan(**d)


@dataclass(frozen=True)
class PlanChange:
    """One line of plans.jsonl (CONTRACT.md), its values as a CookPlan holds them."""
    t: datetime
    field: str
    old: Any
    new: Any
    by: str      # "cook", or "app" for a pull temperature worked out from a serving temperature


_PLAN_DEFAULTS = {f.name: f.default for f in fields(CookPlan)}
_PLAN_OPTIONAL = ("dinner_time", "profile", "serve_temp_f")


def _plan_value(name: str, v: Any) -> Any:
    """A value from plans.jsonl as CookPlan holds it. Raises on one that this field can't have."""
    if v is None and name in _PLAN_OPTIONAL:
        return None
    if name == "dinner_time":
        t = datetime.fromisoformat(v)
        return t if t.tzinfo else t.astimezone()   # the engine takes no time without a zone
    if name == "cookers":
        return tuple((Phase(phase), str(cooker_id)) for phase, cooker_id in (v or {}).items())
    kind = str if name == "profile" else bool if isinstance(_PLAN_DEFAULTS[name], bool) else (int, float)
    if not isinstance(v, kind) or (isinstance(v, bool) and kind is not bool):
        raise ValueError(f"{name} can't be {v!r}")
    if kind != (int, float):
        return v
    if not math.isfinite(v):
        raise ValueError(f"{name} is not a finite number")
    return float(v)


def _plan_change(d: dict[str, Any]) -> PlanChange:
    name, t = d["field"], datetime.fromisoformat(d["t"])
    if name not in _PLAN_DEFAULTS or t.tzinfo is None:
        raise ValueError("not a field of this version's plan, or a time without a zone")
    return PlanChange(t, name, _plan_value(name, d["old"]), _plan_value(name, d["new"]), str(d.get("by", "cook")))


def plan_at(plan: CookPlan, changes: list[PlanChange], t: datetime) -> CookPlan:
    """The plan in force at `t`, as a copy. `plan` is the saved plan and `changes` its history, oldest first
    (CookStore.plan_changes). Each field has the `old` of its first change after `t`, or what the saved plan says if
    there is none. A change made at `t` itself counts."""
    values: dict[str, Any] = {}
    for c in changes:
        if c.t > t:
            values.setdefault(c.field, c.old)
    if values.get("serve_temp_f", 0) is None and "pull_temp_f" not in values:
        # A serving temperature was set later on, and the saved pull can have moved up to session.PULL_LOG_F with no line.
        past = [c.new for c in changes if c.field == "pull_temp_f" and c.t <= t]
        if past:
            values["pull_temp_f"] = past[-1]
    return replace(plan, **values)


def signal_to_dict(s: Signal) -> dict[str, Any]:
    return {k: v for k, v in asdict(s).items() if v is not None}


def signal_from_dict(d: dict[str, Any] | None) -> Signal | None:
    if not isinstance(d, dict) or not isinstance(d.get("scale"), str):
        return None  # missing or hand-edited: the reading is still good without it
    num = {k: float(d[k]) for k in ("rssi_db", "snr_db", "noise_db", "age_s")
           if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool)}
    return Signal(scale=d["scale"], **num)


def reading_to_dict(r: Reading) -> dict[str, Any]:
    d = {"t": r.t.isoformat(), "probe_id": r.probe_id, "role": r.role.value,
         "temp_f": r.temp_f, "source": r.source}
    if r.signal is not None:  # left out otherwise, so readings without one are saved as before
        d["signal"] = signal_to_dict(r.signal)
    return d


def reading_from_dict(d: dict[str, Any]) -> Reading:
    pid = d["probe_id"]
    if isinstance(pid, bool) or not isinstance(pid, (str, int)):
        raise ValueError(f"probe_id must be text, not {pid!r}")  # a number is read as its text
    t, temp, source = datetime.fromisoformat(d["t"]), d["temp_f"], d.get("source", "manual")
    if t.tzinfo is None:
        raise ValueError("t has no time zone")
    if temp is None or isinstance(temp, bool) or not math.isfinite(float(temp)):
        raise ValueError(f"temp_f must be a number, not {temp!r}")   # one NaN stops every forecast (#448)
    if not isinstance(source, str):
        raise ValueError(f"source must be text, not {source!r}")
    return Reading(t=t, probe_id=str(pid), role=ProbeRole(d["role"]), temp_f=float(temp), source=source,
                   signal=signal_from_dict(d.get("signal")))


@dataclass(frozen=True)
class BadLine:
    """A line of `readings.jsonl` that is not a usable reading, or one of `events.jsonl` that is not JSON."""
    line: int       # as an editor counts them, from 1: blank and bad lines count too
    raw: bytes      # without its line break
    why: str


def parse_readings(data: bytes) -> tuple[list[Reading], list[BadLine]]:
    """(the readings in a `readings.jsonl`, the lines skipped). One damaged line costs that reading, not the cook (#448)."""
    good, bad = [], []
    for n, raw in enumerate(data.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            d = json.loads(raw.decode("utf-8"))
            if not isinstance(d, dict):
                raise ValueError("not a JSON object")
            good.append(reading_from_dict(d))
        except KeyError as e:
            bad.append(BadLine(n, raw, f"{e.args[0]} is missing"))
        except (ValueError, TypeError, OverflowError, RecursionError) as e:
            bad.append(BadLine(n, raw, str(e)[:200]))
    return good, bad


def event_to_dict(e: PhaseEvent) -> dict[str, Any]:
    return {"t": e.t.isoformat(), "phase": e.phase.value, "oven_setpoint_f": e.oven_setpoint_f, "note": e.note}


def event_from_dict(d: dict[str, Any]) -> PhaseEvent:
    return PhaseEvent(t=datetime.fromisoformat(d["t"]), phase=Phase(d["phase"]),
                      oven_setpoint_f=d.get("oven_setpoint_f"), note="" if d.get("note") is None else str(d["note"]))


def parse_events(data: bytes) -> tuple[list[dict[str, Any]], list[BadLine]]:
    """(the events in an `events.jsonl` as dicts, the lines that are not JSON, such as one cut short by a power cut: #650).
    A line that is JSON but no event is not judged here: `event_from_dict` raises on it, and that refuses the cook."""
    good, bad = [], []
    for n, raw in enumerate(data.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            good.append(json.loads(raw.decode("utf-8")))
        except (ValueError, RecursionError) as e:
            bad.append(BadLine(n, raw, str(e)[:200]))
    return good, bad


def append_lines(path: Path, objs: list[dict[str, Any]]) -> None:
    """Add a JSON line for each of `objs`. A last line cut short by a crash does not take the next one with it."""
    with open(path, "a+b") as f:   # every write goes to the end
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write("".join(json.dumps(o) + "\n" for o in objs).encode("utf-8"))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:30]


def _replace(tmp: Path, path: Path, tries: int = 10, wait_s: float = 0.02) -> None:
    """os.replace, trying again for a moment if Windows refuses because a reader (the debrief page, an export, a
    backup or virus scanner) has `path` open. Other errors, and a reader that never lets go, raise as before.
    The window stays short because some callers save while holding the hub lock, which the tick also needs."""
    for attempt in range(tries):
        try:
            os.replace(tmp, path)
            return
        except (PermissionError, FileNotFoundError) as e:
            # Windows also answers "not found" for a moment while another handle is deleting or replacing `path`;
            # only keep trying if our own temp file is still there, otherwise something else is wrong.
            if attempt == tries - 1 or (isinstance(e, FileNotFoundError) and not tmp.exists()):
                raise
            time.sleep(wait_s)


def _write_whole(path: Path, text: str) -> None:
    """Replace `path` with `text` so a crash or power outage leaves the old file or the new one, never half of it.
    plan.json is rewritten as the pull moves, and a cook whose file is cut short cannot be resumed."""
    # A name of its own, so two writers of one file (the live cook and a save from another thread) never share a temp
    # file: the second replace would find it already moved and fail with "file not found".
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class CookStore:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else DEFAULT_ROOT
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, cook_id: str) -> Path:
        return self.root / cook_id

    def new_cook_id(self, when: datetime, label: str = "") -> str:
        base = when.strftime("%Y%m%d-%H%M") + (f"-{_slug(label)}" if label else "")
        cid, i = base, 2
        while self.path(cid).exists():
            cid, i = f"{base}-{i}", i + 1
        return cid

    def create(self, roast: Roast, plan: CookPlan, when: datetime, label: str = "") -> str:
        cid = self.new_cook_id(when, label)
        d = self.path(cid)
        d.mkdir(parents=True)
        self.save_roast(cid, roast)
        self.save_plan(cid, plan)
        for f in ("readings.jsonl", "events.jsonl", "predictions.jsonl"):
            (d / f).touch()
        return cid

    def save_roast(self, cid: str, roast: Roast) -> None:
        _write_whole(self.path(cid) / "roast.json", json.dumps(roast_to_dict(roast), indent=2))

    def save_crew(self, cid: str, crew: tuple[CrewMember, ...]) -> None:
        """Set only the crew of a saved roast.json, leaving every other key as it is. Not for a cook that is open."""
        path = self.path(cid) / "roast.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("roast.json is not a JSON object")
        d.pop("crew", None)
        if crew:
            d["crew"] = crew_to_list(crew)
        _write_whole(path, json.dumps(d, indent=2))

    def save_plan(self, cid: str, plan: CookPlan, pull_typed_at: datetime | None = None) -> None:
        """``pull_typed_at``: when the pull temperature was typed during the roast (CookEngine.pull_typed_at)."""
        typed = {"pull_typed_at": pull_typed_at.isoformat()} if pull_typed_at else {}
        _write_whole(self.path(cid) / "plan.json", json.dumps(plan_to_dict(plan) | typed, indent=2))

    def load_plan(self, cid: str) -> CookPlan:
        return plan_from_dict(json.loads((self.path(cid) / "plan.json").read_text(encoding="utf-8")))

    def last_logged_pull(self, cid: str) -> float | None:
        """The pull temp in the last usable line about it in plans.jsonl, or None. Damaged lines are skipped."""
        try:
            lines = (self.path(cid) / PLANS_FILE).read_bytes().split(b"\n")
        except OSError:   # no file: the plan never changed
            return None
        for line in reversed(lines):
            try:
                d = json.loads(line)
                if d["field"] == "pull_temp_f" and math.isfinite(d["new"]):
                    return float(d["new"])
            except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                continue
        return None

    def plan_changes(self, cid: str) -> list[PlanChange]:
        """What changed in the plan, oldest first; empty for a cook without the file. A damaged line is skipped."""
        try:
            lines = (self.path(cid) / PLANS_FILE).read_bytes().split(b"\n")
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                out.append(_plan_change(json.loads(line)))
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError, RecursionError):
                continue
        return sorted(out, key=lambda c: c.t)   # stable: changes in the same moment stay in the order they were made

    def append_plan_changes(self, cid: str, changes: list[dict[str, Any]]) -> None:
        append_lines(self.path(cid) / PLANS_FILE, changes)

    def _append(self, cid: str, name: str, obj: dict[str, Any]) -> None:
        append_lines(self.path(cid) / name, [obj])

    def append_reading(self, cid: str, r: Reading) -> None:
        self._append(cid, "readings.jsonl", reading_to_dict(r))

    def append_event(self, cid: str, e: PhaseEvent) -> None:
        self._append(cid, "events.jsonl", event_to_dict(e))

    def append_prediction(self, cid: str, p: Prediction) -> None:
        self._append(cid, "predictions.jsonl", p.to_dict())

    def rewrite_readings(self, cid: str, readings: list[Reading]) -> None:
        self._rewrite(cid, "readings.jsonl", [reading_to_dict(r) for r in readings], self.bad_readings(cid))

    def rewrite_events(self, cid: str, events: list[PhaseEvent]) -> None:
        self._rewrite(cid, "events.jsonl", [event_to_dict(e) for e in events], self.bad_events(cid))

    def _rewrite(self, cid: str, name: str, objs: list[dict[str, Any]], bad: list[BadLine]) -> None:
        """Replace the lines of a log. Lines that could not be read stay in the file, at the same line number where the
        file is still long enough: they are the user's data, and a warning may have named them."""
        lines = [json.dumps(o) for o in objs]
        for b in bad:
            lines.insert(b.line - 1, b.raw.decode("utf-8", errors="surrogateescape"))
        with open(self.path(cid) / name, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.writelines(line + "\n" for line in lines)

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue  # tolerate a torn last line after a crash
        return out

    def _read_readings(self, cid: str) -> tuple[list[Reading], list[BadLine]]:
        path = self.path(cid) / "readings.jsonl"
        return parse_readings(path.read_bytes()) if path.exists() else ([], [])

    def bad_readings(self, cid: str) -> list[BadLine]:
        """The lines of `readings.jsonl` that `load` skips. `load` itself says nothing: the pages call it all the time."""
        return self._read_readings(cid)[1]

    def _read_events(self, cid: str) -> tuple[list[dict[str, Any]], list[BadLine]]:
        path = self.path(cid) / "events.jsonl"
        return parse_events(path.read_bytes()) if path.exists() else ([], [])

    def events(self, cid: str) -> list[PhaseEvent]:
        """The cook's events. Raises on a line that is JSON but no event; `bad_events` lists the lines it skips."""
        return [event_from_dict(x) for x in self._read_events(cid)[0]]

    def bad_events(self, cid: str) -> list[BadLine]:
        """The lines of `events.jsonl` that `load` skips. One may be a pull or another phase, so a resume must say so."""
        return self._read_events(cid)[1]

    def load(self, cid: str) -> tuple[Roast, CookPlan, list[Reading], list[PhaseEvent]]:
        """The cook. Damaged readings (`bad_readings` lists them) and event lines that are not JSON (`bad_events`) are
        skipped; any other damage raises."""
        d = self.path(cid)
        if not d.exists():
            raise FileNotFoundError(f"No cook {cid!r} in {self.root}")
        raw = json.loads((d / "roast.json").read_text(encoding="utf-8"))
        if isinstance(raw, dict) and not isinstance(raw.get("cut", ""), str):
            raise ValueError(f"roast.json: cut must be text, not {raw['cut']!r}")
        roast = roast_from_dict(raw)
        plan = self.load_plan(cid)
        # cooks logged before the live filter existed can hold spikes
        readings = drop_spikes(self._read_readings(cid)[0])
        events = self.events(cid)
        return roast, plan, readings, events

    def load_predictions(self, cid: str) -> list[dict[str, Any]]:
        return self._read_jsonl(self.path(cid) / "predictions.jsonl")

    def list_cooks(self) -> list[str]:
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and (p / "roast.json").exists())

    def load_engine(self, cid: str):
        from .engine import CookEngine
        roast, plan, readings, events = self.load(cid)
        eng = CookEngine(roast, plan)
        try:
            typed = _dt(json.loads((self.path(cid) / "plan.json").read_text(encoding="utf-8")).get("pull_typed_at"))
            eng.pull_typed_at = typed if typed and typed.tzinfo else None
        except (TypeError, ValueError):
            pass   # only a note depends on it
        for e in events:
            eng.add_event(e)
        for r in readings:
            eng.add_reading(r)
        return eng
