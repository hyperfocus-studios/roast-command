"""The guided test of an empty oven (#432): heat it from cold, hold, open the door, turn it off, with one radio probe in its air.

It teaches a cooker's profile what a cook cannot: how the oven cools once it is off. An empty oven is not a cook, so nothing
here touches `data/cooks/`: a test lives in its cooker's folder, `data/cookers/<id>/tests/<test id>/`:

* `test.json`: the probe, the set point and when each step happened. It is the truth about the test.
* `readings.jsonl`: every reading as the radio gave it, written as it arrives, so a restart loses none.
* `measured.jsonl` and `measured.events.jsonl`: both of the above as `cooker_profile.load_run` takes them, written when the
  run is measured. The readings go through the spike filter first, as a cook's do.

Saving measures the run with the code that measures cooks (`cooker_runs.run_data`) and adds it to the cooker's
`profile.json`. A finished or canceled test keeps its folder, so a run can be measured again.
"""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from .cooker_profile import load_run
from .cooker_runs import RUN_POINTS, _thin, add_run, run_data
from .cookers import CookerStore, NoCooker
from .models import CookerKind, Reading
from .spikes import drop_spikes
from .store import _write_whole, reading_from_dict, reading_to_dict

log = logging.getLogger(__name__)

STEPS = ("on", "preheated", "door", "door_closed", "off")
SKIPPABLE = ("door", "off")           # the run is worth saving without these two
EVENTS = {"on": "setpoint", "door": "door", "off": "off"}   # what load_run reads; it passes over any other kind
SAID = {"on": "Oven is on", "preheated": "Oven is preheated", "door": "Door is open", "door_closed": "Door is closed", "off": "Oven is off"}
# How long the page asks for before each step. The hold needs three or more thermostat cycles, and the cooldown is charted for 30 min.
WAIT_MIN = {"door": 45, "off": 15, "save": 30}
SETPOINT_F = (200, 500)               # above this an oven can pass what the air probe can read (cooker_profile.SATURATED_F)
COLD_F = 120.0                        # warmer air than this at the start is an oven that was already on
FRESH = timedelta(minutes=2)          # a probe heard from this recently is in range
COOLED = timedelta(minutes=60)        # readings later than this after the oven went off add nothing
LONGEST = timedelta(hours=12)         # a test nobody came back to


class TestBusy(ValueError):
    """The test is not at the point the request was made for: another screen was first, or it is over."""
    __test__ = False                  # not a pytest class


@dataclass
class Test:
    __test__ = False
    id: str
    cooker_id: str
    probe_id: str
    setpoint_f: float
    started: datetime
    steps: list[dict[str, Any]] = field(default_factory=list)   # {"step", "t": datetime, "skipped"}, in order
    ended: str | None = None          # "saved" or "canceled"
    readings: list[Reading] = field(default_factory=list)

    @property
    def next(self) -> str:
        """The step to do now, or "save" once there is none left."""
        done = {s["step"] for s in self.steps}
        if any(s["step"] == "door" and s["skipped"] for s in self.steps):
            done.add("door_closed")
        return next((s for s in STEPS if s not in done), "save")

    def records(self, now: datetime) -> bool:
        """Is a reading taken now still part of the run?"""
        last = self.steps[-1] if self.steps else None
        if last and last["step"] == "off" and (last["skipped"] or now - last["t"] > COOLED):
            return False
        return now - self.started <= LONGEST

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "cooker_id": self.cooker_id, "probe_id": self.probe_id, "setpoint_f": self.setpoint_f,
                "started": self.started.isoformat(), "steps": [{**s, "t": s["t"].isoformat()} for s in self.steps], "ended": self.ended}


def _when(raw: Any) -> datetime:
    t = datetime.fromisoformat(raw)
    if t.tzinfo is None:
        raise ValueError("a time has no time zone")
    return t


def _load(folder: Path) -> Test:
    d = json.loads((folder / "test.json").read_text(encoding="utf-8"))
    t = Test(folder.name, folder.parent.parent.name, str(d["probe_id"]), float(d["setpoint_f"]), _when(d["started"]),
             [{"step": s["step"], "t": _when(s["t"]), "skipped": bool(s["skipped"])} for s in d["steps"]], d.get("ended"))
    if any(s["step"] not in STEPS for s in t.steps):
        raise ValueError("it has a step this version does not know")
    if t.ended:
        return t
    try:
        lines = (folder / "readings.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            t.readings.append(reading_from_dict(json.loads(line)))
        except (ValueError, KeyError, TypeError, AttributeError):   # cut short when the power went: the rest is good
            log.warning("test %s: skipped a damaged reading", t.id)
    return t


def _number(raw: Any, low: float, high: float, say: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not low <= raw <= high:
        raise ValueError(say)
    return float(raw)


class CookerTests:
    """The one test that can run at a time. `feed` is called from the radio thread, the rest from requests."""

    def __init__(self, cookers: CookerStore):
        self.cookers = cookers
        self._mx = threading.RLock()
        self._test: Test | None = self._unfinished()

    def _unfinished(self) -> Test | None:
        """The test that was running when the server stopped."""
        found = []
        for path in self.cookers.root.glob("*/tests/*/test.json"):
            try:
                t = _load(path.parent)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
                log.warning("%s cannot be read, so its test is not continued: %s", path, e)
                continue
            if not t.ended and self.cookers.get(t.cooker_id):
                found.append(t)
        return max(found, key=lambda t: t.started, default=None)

    def folder(self, t: Test) -> Path:
        return self.cookers.root / t.cooker_id / "tests" / t.id

    def _keep(self, t: Test) -> None:
        _write_whole(self.folder(t) / "test.json", json.dumps(t.as_dict(), indent=2))

    def running(self) -> str | None:
        """The id of the cooker under test."""
        with self._mx:
            return self._test.cooker_id if self._test else None

    def _at(self, cooker_id: str, test_id: Any) -> Test:
        t = self._test
        if t is None or t.cooker_id != cooker_id or t.id != test_id:
            raise TestBusy("this test is over")
        return t

    # -------------------------------------------------------------- readings
    def feed(self, r: Reading) -> None:
        with self._mx:
            t = self._test
            if t is None or r.probe_id != t.probe_id or not t.records(r.t) or (t.readings and r.t <= t.readings[-1].t):
                return
            try:
                self._append(t, r)
            except OSError as e:      # the page then shows that readings stopped
                log.error("test %s: a reading could not be saved: %s", t.id, e)

    def _append(self, t: Test, r: Reading) -> None:
        path = self.folder(t) / "readings.jsonl"
        with open(path, "a+b") as f:
            if f.tell():              # a line cut short by a power outage must not take the next one with it
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            f.write((json.dumps(reading_to_dict(r)) + "\n").encode("utf-8"))
        t.readings.append(r)

    # -------------------------------------------------------------- steps
    def start(self, cooker_id: str, last: Reading | None, setpoint_f: Any, now: datetime) -> str:
        """Start a test with the probe that gave ``last``. The oven is still off."""
        with self._mx:
            c = self.cookers.get(cooker_id)
            if c is None:
                raise NoCooker(cooker_id)
            if c.kind != CookerKind.OVEN:
                raise ValueError("the test is for ovens")
            if self._test is not None:
                raise TestBusy("a test is already running")
            sp = _number(setpoint_f, *SETPOINT_F, f"set point must be from {SETPOINT_F[0]} to {SETPOINT_F[1]}°F")
            if last is None or now - last.t > FRESH:
                raise ValueError("no recent reading from the oven probe. Check its plug, distance, and batteries, then try again")
            if last.temp_f > COLD_F:
                raise ValueError(f"the oven probe reads {last.temp_f:.0f}°F. Let the oven cool below {COLD_F:.0f}°F first")
            local = now.astimezone()
            base = f"{c.id}-{local:%Y-%m-%d-%H%M}"
            tid, i = base, 2
            while (self.cookers.root / c.id / "tests" / tid).exists():
                tid, i = f"{base}-{i}", i + 1
            t = Test(tid, c.id, last.probe_id, sp, now)
            self.folder(t).mkdir(parents=True)
            self._append(t, last)
            self._keep(t)
            self._test = t
            return "Test started"

    def mark(self, cooker_id: str, test_id: Any, step: Any, now: datetime, ago_min: Any = 0, skip: bool = False) -> str:
        """Record that ``step`` happened ``ago_min`` minutes ago, or that it is left out."""
        with self._mx:
            t = self._at(cooker_id, test_id)
            if step not in STEPS or step != t.next:
                raise TestBusy("that step is already marked")
            if skip and step not in SKIPPABLE:
                raise ValueError("this step cannot be skipped")
            if not skip and not t.records(now):
                raise ValueError("this test is too old to continue. Cancel it, or skip the steps left and save")
            at = now if skip else now - timedelta(minutes=_number(ago_min, 0, 240, "minutes must be from 0 to 240"))
            if at < (t.steps[-1]["t"] if t.steps else t.started):
                raise ValueError(f"that is before the {'last step' if t.steps else 'test started'}. Pick a later time")
            if step == "on" and (air := [r.temp_f for r in drop_spikes(t.readings) if r.t <= at]) and air[-1] > COLD_F:
                raise ValueError(f"oven was already at {air[-1]:.0f}°F. Cancel the test, let oven cool, then start again")
            self._change(t, [*t.steps, {"step": step, "t": at, "skipped": skip}])
            return f"{SAID[step]}: {'skipped' if skip else 'marked'}"

    def undo(self, cooker_id: str, test_id: Any, step: Any) -> str:
        """Take back the last step, which must be ``step``: a second screen may have undone it already."""
        with self._mx:
            t = self._at(cooker_id, test_id)
            if not t.steps or t.steps[-1]["step"] != step:
                raise TestBusy("that is not the last step")
            self._change(t, t.steps[:-1])
            return f"{SAID[step]}: undone"

    def _change(self, t: Test, steps: list[dict[str, Any]]) -> None:
        was, t.steps = t.steps, steps
        try:
            self._keep(t)
        except OSError:
            t.steps = was
            raise

    def _end(self, t: Test, how: str) -> None:
        t.ended = how
        try:
            self._keep(t)
        except OSError:
            t.ended = None
            raise
        self._test = None

    def cancel(self, cooker_id: str, test_id: Any) -> str:
        with self._mx:
            self._end(self._at(cooker_id, test_id), "canceled")
            return "Test canceled. No run was saved"

    # -------------------------------------------------------------- the run
    def measure(self, t: Test) -> dict[str, Any]:
        """The run as profile.json holds it, from the test's own log."""
        folder = self.folder(t)
        events = [{"t": s["t"].isoformat(), "kind": EVENTS.get(s["step"], s["step"]), "text": SAID[s["step"]],
                   **({"setpoint_f": t.setpoint_f} if s["step"] == "on" else {})} for s in t.steps if not s["skipped"]]
        _write_whole(folder / "measured.jsonl", "".join(json.dumps(reading_to_dict(r)) + "\n" for r in drop_spikes(t.readings)))
        _write_whole(folder / "measured.events.jsonl", "".join(json.dumps(e) + "\n" for e in events))
        run = load_run(folder / "measured.jsonl")
        return run_data(run, t.id, f"Empty oven, {run.t0:%b} {run.t0.day}")

    def save(self, cooker_id: str, test_id: Any) -> str:
        """Measure the run and add it to the cooker's profile.json. Whatever goes wrong, the test and its log stay."""
        with self._mx:
            t = self._at(cooker_id, test_id)
            if t.next != "save":
                raise TestBusy("mark or skip every step first")
            try:
                run = self.measure(t)
            except (ValueError, KeyError, IndexError, TypeError, ArithmeticError) as e:
                log.warning("test %s could not be measured", t.id, exc_info=True)
                raise ValueError("this run could not be measured. Its readings are kept") from e
            if not any(run[k] for k in ("changes", "holds", "doors", "cooldowns")):
                raise ValueError("there are too few readings to measure. Cancel the test and start again")
            add_run(self.cookers.root / t.cooker_id / "profile.json", run)
            self._end(t, "saved")
            return f"Run saved: {run['name']}"

    # -------------------------------------------------------------- the page
    def view(self, now: datetime, probe: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
        """What GET /api/cookers/test returns. ``probe`` gives what the hub knows about a probe."""
        with self._mx:
            t = self._test
            if t is None:
                return {"now": now, "test": None}
            step, readings = t.next, drop_spikes(t.readings)
            since = t.steps[-1]["t"] if t.steps else t.started
            minutes = np.array([(r.t - t.started).total_seconds() / 60 for r in readings])
            last = t.readings[-1] if t.readings else None
            c = self.cookers.get(t.cooker_id)
            out = {"id": t.id, "cooker_id": t.cooker_id, "cooker_name": c.name if c else "", "setpoint_f": t.setpoint_f, "started": t.started,
                   "steps": t.steps, "next": step, "since": since, "wait_min": WAIT_MIN.get(step), "can_skip": step in SKIPPABLE,
                   "recording": t.records(now), "last_seen": last.t if last else None, "last_temp_f": last.temp_f if last else None,
                   "air": _thin(minutes, np.array([r.temp_f for r in readings]), RUN_POINTS)}
            pid = t.probe_id
        return {"now": now, "test": {**out, "probe_id": pid, **probe(pid)}}   # outside the lock: the hub takes its own
