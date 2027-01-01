"""UI-agnostic cook session: engine + cook store + undo + probe health.

Shared by the CLI (`roastcmd.cli.Session`) and the web server (`roastcmd.server`). No printing:
everything a UI needs to show is returned as text or sent to listeners as events:

    {"type": "readings", "readings": [Reading, ...], "pull_reached": bool}   (pull_reached: from the radio only)
    {"type": "state", "reason": str}            # events / plan / prediction / probe health changed
    {"type": "notice", "id": str, "level": "info"|"warn"|"alarm", "text": str, "t": datetime}

Listeners are called from whatever thread caused the change (radio thread, demo driver, caller);
they must be quick and thread-safe. All session state is guarded by one RLock (`session.lock`).
"""
from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable
from dataclasses import fields, replace
from datetime import datetime, timedelta
from typing import Any

from . import identity, notices
from .alerts import (BY_CLOCK, FIRST_READING, PULL_SOON, PULL_WARN_MIN, Kitchen, PullAlarm, ReadingRequests, active_alarm,
                     ended_steps, first_reading_request, moved_alerts, no_meat_reading, possible_steps, pull_alerts,
                     step_alerts, step_dues)
from .door_prompt import door_questions
from .engine import STALE_AFTER, CookEngine, _note_kind
from .limits import MINUTES, PULL_TEMP_F, SETPOINT_F, check_number, check_serve_temp
from .models import CookPlan, Phase, PhaseEvent, Prediction, ProbeRole, Reading
from .oven import oven_check, oven_ready_notice
from .planner import has_sear
from .probe_names import first_word, name_probes
from .radio import RadioError  # noqa: F401  (was defined here; the radio itself is in radio.py)
from .spikes import ProbeMove, SpikeFilter, confirm_note, confirmed_probe
from .store import CookStore, _dt, plan_to_dict, signal_to_dict
from .words import carve_check, clock, no_readings, phase_name, quiet_check

PROBES = {
    "m": ("manual-meat-1", ProbeRole.MEAT), "m1": ("manual-meat-1", ProbeRole.MEAT),
    "m2": ("manual-meat-2", ProbeRole.MEAT),
    "o": ("manual-ambient-1", ProbeRole.AMBIENT), "a": ("manual-ambient-1", ProbeRole.AMBIENT),
}
PULL_SAVE_F = 0.5   # a pull temp worked out from a serving temperature is saved again when it has moved this far
PULL_LOG_F = 1.0    # and goes in the plan history when it has moved this far since its last line there
RESUME_STEPS_WITHIN = timedelta(minutes=30)  # a cook step that came due while the app was down is still told this long after
RESUME_STEPS_WAIT = timedelta(seconds=20)    # and only once the pages have had time to connect again (they retry within 15 s)
HISTORY_EVERY = timedelta(minutes=5)
HISTORY_KEYS = ("computed_at", "pull_time", "pull_time_lo", "pull_time_hi", "dinner_ready_time")

Listener = Callable[[dict[str, Any]], None]


def now_local() -> datetime:
    return datetime.now().astimezone()


def fmt_t(t: datetime | None) -> str:
    return "--:--" if t is None else clock(t)


NO_FIRST_READING = timedelta(minutes=1)   # a roast that went in with no reading at all is told sooner than one that went quiet


class RealClock:
    speed = 1.0

    def now(self) -> datetime:
        return now_local()


class VirtualClock:
    """Virtual time running `speed` times faster than real time from `start`."""

    def __init__(self, start: datetime, speed: float = 60.0):
        self.start, self.speed = start, float(speed)
        self._m0 = time.monotonic()

    def now(self) -> datetime:
        return self.start + timedelta(seconds=(time.monotonic() - self._m0) * self.speed)

    def sleep_virtual(self, seconds: float) -> float:
        """Real seconds that correspond to `seconds` of virtual time."""
        return seconds / self.speed


class CookSession:
    def __init__(self, store: CookStore, cid: str, eng: CookEngine, clock=None):
        self.store, self.cid, self.eng = store, cid, eng
        self.clock = clock or RealClock()
        try:
            identity.note_run(store.path(cid), self.clock.now())
        except OSError:   # a cook that cannot save this still runs
            pass
        self.lock = threading.RLock()
        self.listeners: list[Listener] = []
        self.undo_stack: list[tuple[str, object]] = []
        self._ids = itertools.count(1)
        self.notice_at: dict[str, str] = {}   # notice id -> its `t`, for those in notice_about
        self.notice_about: dict[str, tuple[str, str]] = {}   # notice id -> what it depends on, see notice()
        # the alerts that still hold, oldest first (#561), and the number of this list: it goes up with every change, also
        # from one run of the app to the next, so a page can tell the newer of two lists. Swapped whole, never changed in place.
        self.active: tuple[int, tuple[dict[str, Any], ...]] = (int(time.time() * 1000), ())
        self._active_mx = threading.Lock()   # held only for the swap, so the server loop never waits for a forecast here
        # probe health, from every reading (radio, manual, sim)
        self.probe_last: dict[str, Reading] = {}
        # the radio probes this cook holds; the radio itself belongs to the hub or CLI (radio.py)
        self.radio_started: datetime | None = None  # listening for this cook's probes since
        self.radio_last_packet: datetime | None = None
        self.radio_expected: dict[str, str] = {}  # probe_id -> role
        self.radio_labels: dict[str, str] = {}
        self.radio_dropped: set[str] = set()
        self.radio_ble: set[str] = set()   # held probes that connect by Bluetooth: their notices do not talk about plugs
        self.no_readings_up = False        # the "no meat reading" warning is up (check_readings)
        eng.probe_name = self.probe_name   # the engine's notes use the pages' names
        self.radio_released: set[str] = set()  # moved to another cook: not shown any more (eng.released)
        # predictions
        self.prediction: Prediction | None = None
        self.prediction_history: list[dict[str, Any]] = []
        self.door_asked: set[str] = set()  # dips in the oven air already asked about (#590)
        self.alerts_fired: set[str] = set()  # pull alerts already raised (alerts.pull_alerts)
        self.pull_alarms: dict[str, PullAlarm] = {}  # the pull alarms that repeat until silenced
        self._confirmed_in_alarm = False   # a position was confirmed while the pull alarm only asked for a check
        self.reading_requests = ReadingRequests()  # requests for a first meat reading (alerts.first_reading_request)
        self.steps_fired: dict[str, datetime] = {}  # alerts after the pull, and when raised (alerts.step_alerts)
        self.steps_up: frozenset[str] = frozenset()  # kinds of step alert (alerts.STEP_PHASES) raised and still holding
        self.kitchen: Callable[[], Kitchen] = Kitchen  # what the other active cooks are doing; the server sets it
        self._last_alive: datetime | None = None    # when the app last ran this cook, from its logs
        self._steps_from: datetime | None = None    # no step alerts before this (just after a resume)
        self._restore_history()
        for r in eng.readings:
            self.probe_last[r.probe_id] = r
        self.spikes = SpikeFilter(eng.readings)
        self._saved_pull_f = eng.plan.pull_temp_f
        try:   # the engine may have worked out another pull temp since the save
            self._plan_was = store.load_plan(cid)   # as plan.json has it, to see what the next save changes
            self._logged_pull_f = store.last_logged_pull(cid)   # None: no line about it yet
        except Exception:   # only the history needs it
            self._plan_was, self._logged_pull_f = replace(eng.plan), None
        self._skip_old_steps()

    # ------------------------------------------------------------------ events
    def now(self) -> datetime:
        return self.clock.now()

    def add_listener(self, fn: Listener) -> None:
        self.listeners.append(fn)

    def emit(self, ev: dict[str, Any]) -> None:
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:  # a broken UI must not break the cook
                pass

    def notice(self, text: str, level: str = "info", about: tuple[str, str] | None = None, **extra: Any) -> None:
        """`about`: what the notice depends on when no message says that it is over: ("quiet", probe id), ("lost", probe
        id) for a probe this cook no longer holds, ("phase", phase), or ("once", "") for something that happened and is
        done with. The server reads it from `notice_about` to leave out one that no longer holds (#470).
        A notice that has an end, by `about` or by its step, pull alarm or moved probe, is also put on `active`."""
        nid, t = f"n{next(self._ids)}", self.now()
        rev = self.activate({"id": nid, "level": level, "text": text, "t": t, **extra}, about)
        if rev is not None:
            extra["alerts_rev"] = rev
        if about:
            self.notice_about[nid] = about
            self.notice_at[nid] = t
        self.emit({"type": "notice", "id": nid, "level": level, "text": text, "t": t, **extra})

    def activate(self, n: dict[str, Any], about: tuple[str, str] | None = None, age_s: float = 0.0) -> int | None:
        """Put a notice on the list of active alerts, if it has an end. The list's new number, or None if it has none."""
        if not (any(n.get(k) for k in ("pull_alarm", "step_alert", "moved_probe")) or (about and about[0] != "once")):
            return None
        with self._active_mx:
            rev, was = self.active
            if n.get("pull_alarm"):   # a repeat, or another pull alarm: the one before it is out of date
                was = tuple(a for a in was if not a.get("pull_alarm"))
            self.active = (rev + 1, (*was, {**n, "about": about, "at": time.monotonic() - age_s}))
            return rev + 1

    def _deactivate(self, over: Callable[[dict[str, Any]], bool]) -> None:
        """Take the alerts for which over(alert) is true off the list."""
        with self._active_mx:
            rev, was = self.active
            left = tuple(a for a in was if not over(a))
            if len(left) != len(was):
                self.active = (rev + 1, left)

    def _sweep_active(self, now: datetime) -> None:
        """Take off what no longer holds and has no moment of its own that says so. The caller holds `lock`."""
        pull = active_alarm(self.pull_alarms)
        watched = self.radio_dropped.intersection(self._probes_worth_watching(now))   # not one unplugged to serve, nor one read again meanwhile
        moved = {(m.probe_id, m.t) for m in self.probes_in_doubt(now).values()} if any(a.get("moved_probe") for a in self.active[1]) else set()

        def over(a: dict[str, Any]) -> bool:
            if a.get("pull_alarm"):
                return a["pull_alarm"] != pull
            if a.get("step_alert"):
                return a["step_alert"] not in self.steps_up
            if a.get("moved_probe"):
                return (a["moved_probe"], a["moved_at"]) not in moved
            kind, what = a["about"]
            return (kind == "quiet" and what not in watched) or (kind == "noreading" and not self.no_readings_up)
        self._deactivate(over)

    def active_alerts(self, now: datetime) -> tuple[int, tuple[dict[str, Any], ...]]:
        """The list and its number, with nothing on it that is over."""
        with self.lock:
            self._sweep_active(now)
            return self.active

    def hush_alert(self, nid: str | None, t: str | None, pull_alarm: str | None) -> None:
        """This alert was silenced: it still holds, but a page that opens now must not raise it as an alarm."""
        def same(a: dict[str, Any]) -> bool:
            return bool(pull_alarm and a.get("pull_alarm") == pull_alarm) or (a["id"] == nid and a["t"].isoformat() == t)
        with self._active_mx:
            rev, was = self.active
            if any(same(a) and not a.get("silenced") for a in was):
                self.active = (rev + 1, tuple({**a, "silenced": True} if same(a) else a for a in was))

    def _restore_active(self, now: datetime) -> None:
        """After a restart a step that is up is not raised again: put it back on the list, from the kept alerts. Every other
        kind is raised anew while it holds."""
        up = self.steps_up - {PULL_SOON}
        if not up:
            return
        due = step_dues(self.eng)
        try:
            last = {n["step_alert"]: n for n in notices.read_cook(self.store.path(self.cid)) if n.get("step_alert") in up}
            for kind, n in sorted(last.items(), key=lambda x: _dt(x[1]["t"])):
                t = _dt(n["t"])
                if t is None or t > now or (kind in due and t < due[kind]):   # raised for a time that has changed since
                    continue
                self.activate({"id": (n["id"] or "").partition("/")[2], "level": n["level"], "text": n["text"], "t": t, "step_alert": kind},
                              age_s=(now - t).total_seconds())
        except (OSError, TypeError, ValueError):   # a damaged list must not stop a resume
            pass

    def end_notices(self, kind: str, what: str) -> None:
        """The notices that depend on (kind, what) no longer hold: tell the pages, so they take them down."""
        self._deactivate(lambda a: a["about"] == (kind, what))
        for nid, a in list(self.notice_about.items()):   # a copy: the server loop may drop entries meanwhile
            if a == (kind, what):
                self.notice_about.pop(nid, None)
                # `t` too: ids start again at n1 after a restart, so a page may hold another notice with this id
                self.emit({"type": "notice_over", "id": nid, "t": self.notice_at.pop(nid, None)})

    def changed(self, reason: str) -> None:
        self.emit({"type": "state", "reason": reason})

    # ------------------------------------------------------------------ readings
    def ingest_reading(self, r: Reading) -> None:
        """A reading from the radio or a simulated source (not undoable). A radio reading that jumps
        is held until the probe's next one shows whether the jump is real (see spikes.py)."""
        with self.lock:
            if r.source == "rtl_433":
                self.radio_last_packet = r.t
            keep, spike = self.spikes.push(r)
            for x in keep:
                self.eng.add_reading(x)
                self.store.append_reading(self.cid, x)
                self.probe_last[x.probe_id] = x
            back = bool(keep) and r.probe_id in self.radio_dropped
            if keep:
                self.radio_dropped.discard(r.probe_id)
            # the pull alarm comes from a forecast: ask for one now, not at the next turn up to 30 s later
            due = self.prediction.fitted_params.get("pull_due") if self.prediction else None
            reached = bool(keep) and not (due and due["reading"]) and self.eng.pull_reached(self.now())
        if keep:
            self.emit({"type": "readings", "readings": keep, "pull_reached": reached})
        if spike is not None:
            self.notice(f"Ignored a bad reading from {self.probe_name(spike.probe_id)}: {spike.temp_f:.0f} F at "
                        f"{clock(spike.t)}. The next one didn't back it up.")
        if back:
            self.end_notices("quiet", r.probe_id)
            self.notice(f"{first_word(self.probe_name(r.probe_id), r.probe_id)} is back: {r.temp_f:.1f} F")
            self.changed("probe")

    add_radio_reading = ingest_reading

    def add_reading(self, key: str, val: float, t: datetime) -> str:
        """Manual reading (`m`, `m2`, `o`). Returns a warning text or ''."""
        pid, role = PROBES[key]
        if not (-20 <= val <= 700):
            raise ValueError(f"{val} F looks wrong")
        r = Reading(t=t, probe_id=pid, role=role, temp_f=val, source="manual")
        with self.lock:
            self.eng.add_reading(r)
            self.store.append_reading(self.cid, r)
            self.undo_stack.append(("reading", r))
            last = self.probe_last.get(pid)
            if last is None or last.t <= t:
                self.probe_last[pid] = r
            msg = ""
            prev = [x for x in self.eng.readings if x.probe_id == pid and x is not r and x.t <= t]
            if prev and abs(val - prev[-1].temp_f) > 25 and (t - prev[-1].t) <= timedelta(minutes=40):
                msg = (f"(that's a {val - prev[-1].temp_f:+.0f} F jump from {prev[-1].temp_f:.0f} F: "
                       "typo? type 'undo' to remove it)")
            if role == ProbeRole.MEAT and self.eng.phase_at(t) == Phase.SETUP:
                msg = "(roast not marked in the oven yet: this counts as the start temp. Type 'in' when it goes in.)"
        self.emit({"type": "readings", "readings": [r]})
        return msg

    # ------------------------------------------------------------------ events / plan
    def add_event(self, phase: Phase, t: datetime, sp: float | None = None, note: str = "") -> PhaseEvent:
        e = PhaseEvent(t=t, phase=phase, oven_setpoint_f=sp, note=note)
        with self.lock:
            self.eng.add_event(e)
            self.store.append_event(self.cid, e)
            self.undo_stack.append(("event", e))
        self.changed("event")
        return e

    def pull_next(self, now: datetime | None = None) -> dict[str, Any]:
        """What one Yes at the question at the pull temp starts (#586): `CookEngine.pull_next`, for a pull now."""
        return self.eng.pull_next(now or self.now(), self.kitchen().roasting)

    def pull_from_prompt(self, t: datetime, preheat: bool | None = None) -> list[str]:
        """Yes, or one of its Earlier choices, at the pull temp question (#586): mark the pull at `t` and, when the question
        said to turn the oven on now, the preheat now: the oven was not turned on in the minutes since an earlier pull.
        `preheat` is what that question said (its `pull_next.preheat`): worked out again at the tap, it can differ (#644).
        None, from a page that does not send it: worked out for a pull at `t`. Never a preheat for a cook with no sear.
        One Undo takes back both. A roast that is already out stays as it is: a second screen's Yes."""
        with self.lock:
            now = self.now()
            if self.eng.phase_at(now) != Phase.LOW_ROAST or self.eng.phase_start(Phase.REST) is not None:
                return ["ok: the roast is already out, nothing changed"]
            want = self.eng.pull_next(t, self.kitchen().roasting)["preheat"] if preheat is None else preheat and has_sear(self.eng.plan)
            out = self.phase_change(Phase.REST, t)
            if want:
                before = len(self.undo_stack)
                out += self.phase_change(Phase.SEAR_PREHEAT, t if now - t < timedelta(seconds=30) else now)   # Yes: the same time
                if len(self.undo_stack) == before + 1 and len(self.undo_stack) >= 2:   # the two marks are one step to undo
                    last, first = self.undo_stack.pop(), self.undo_stack.pop()
                    self.undo_stack.append(("group", [first[1], last[1]]))
            return out

    def phase_change(self, phase: Phase, t: datetime, sp: float | None = None) -> list[str]:
        if sp is not None:
            check_number("set point", sp, SETPOINT_F)
        with self.lock:
            if phase in (Phase.SEAR_PREHEAT, Phase.SEAR) and not has_sear(self.eng.plan):
                raise ValueError("this cook has no sear: after the rest, mark it done")
            if phase == Phase.LOW_ROAST and sp is None:
                sp = self.eng.plan.low_oven_f
            if phase == Phase.SEAR_PREHEAT and sp is None:
                sp = self.eng.plan.sear_oven_f
            self.add_event(phase, t, sp)
            out = [f"ok: {phase_name(phase, has_sear(self.eng.plan))} at {fmt_t(t)}" + (f", oven {sp:.0f} F" if sp else "")]
            if phase == Phase.REST and self.eng.final_rest(t):
                out = [f"ok: out of the sear at {clock(t)}. {carve_check(self.eng.roast.cut) or 'Carve when you are ready.'}"]
            elif phase == Phase.REST:
                rest = "Rest roast uncovered in a warm spot" if self.eng.plan.rest_uncovered else "Tent loosely with foil"
                out = [f"ok: pulled at {clock(t)}. {rest} and leave meat probe in."]
                if not has_sear(self.eng.plan) and (check := carve_check(self.eng.roast.cut)):
                    out.append(check)
            return out

    def set_setpoint(self, sp: float, t: datetime) -> str:
        check_number("set point", sp, SETPOINT_F)
        with self.lock:
            ph = self.eng.phase_at(t)
            if ph == Phase.SETUP:
                self.eng.plan.low_oven_f = sp
                self.store.save_plan(self.cid, self.eng.plan, self.eng.pull_typed_at)
                self._log_plan_changes()
                self.changed("plan")
                return f"planned low-oven set point now {sp:.0f} F"
            self.add_event(ph, t, sp, note="setpoint")
            return f"ok: oven set to {sp:.0f} F at {fmt_t(t)}"

    def door(self, t: datetime) -> str:
        with self.lock:
            self.add_event(self.eng.phase_at(t), t, None, note="door")
        return f"ok: door opened at {fmt_t(t)}"

    def probes_in_doubt(self, now: datetime | None = None) -> dict[str, ProbeMove]:
        """This cook's meat probes that may have moved, while it matters: from the low roast until the sear."""
        now = now or self.now()
        with self.lock:
            if self.eng.phase_at(now) not in (Phase.LOW_ROAST, Phase.REST, Phase.SEAR_PREHEAT):
                return {}
            return {pid: m for pid, m in self.eng.probe_moves(now)[1].items() if pid not in self.eng.released}

    def confirm_probe(self, probe_id: str) -> str:
        """The cook has checked that a probe that may have moved is in the right place: trust it again for the pull (#455).
        Never for the safe temperature, which needs another thermometer. Always from now on, never backdated."""
        with self.lock:
            now, name = self.now(), self.probe_name(probe_id)
            doubts = self.probes_in_doubt(now)
            if probe_id not in doubts:
                raise ValueError(f"{first_word(name, probe_id)} is not in doubt, so there is no position to confirm")
            due = self.prediction.fitted_params.get("pull_due") if self.prediction else None
            if due and due["doubt"]:
                self._confirmed_in_alarm = True
            self.add_event(self.eng.phase_at(now), now, None, note=confirm_note(probe_id))
        text = f"Correct probe position confirmed: {name} at {clock(now)}. Recalculating forecast for this position."
        self.notice(text, confirmed_probe=probe_id)
        return text

    def _save_plan(self) -> None:
        self.store.save_plan(self.cid, self.eng.plan, self.eng.pull_typed_at)
        self._saved_pull_f = self.eng.plan.pull_temp_f
        self._log_plan_changes()
        self.changed("plan")

    def _log_plan_changes(self) -> None:
        """After every save of the plan: add what it changed to plans.jsonl (CONTRACT.md). A pull temp worked out from a
        serving temperature is marked as the app's, and its small moves are left out. Never raises: a history line that
        can't be written is a gap in a record, not a cook that stops."""
        try:
            was, plan = self._plan_was, replace(self.eng.plan)
            self._plan_was = plan
            derived = plan.serve_temp_f is not None   # typing a pull temp clears the serving temperature
            before, after = plan_to_dict(was), plan_to_dict(plan)
            lines = []
            for name in (f.name for f in fields(CookPlan)):
                old, by = before.get(name), "cook"
                if name == "pull_temp_f" and derived:
                    last = self._logged_pull_f   # the first move always gets a line, so a resume knows where to count from
                    if plan.pull_temp_f == was.pull_temp_f if last is None else abs(plan.pull_temp_f - last) < PULL_LOG_F:
                        continue
                    old, by = old if last is None else last, "app"
                elif getattr(was, name) == getattr(plan, name):   # not the text: one time can be written in two zones
                    continue
                lines.append({"t": self.now().isoformat(), "field": name, "old": old, "new": after.get(name), "by": by})
            if any(x["field"] == "pull_temp_f" for x in lines):
                self._logged_pull_f = plan.pull_temp_f
            if lines:
                self.store.append_plan_changes(self.cid, lines)
        except Exception:
            pass

    def use_plan(self, values: dict[str, Any], t: datetime) -> None:
        """Replay only: the plan fields the recorded cook changed at `t`, all at once (server.demo.replay_timeline)."""
        with self.lock:
            cleared = "serve_temp_f" in values and values["serve_temp_f"] is None
            if self.eng.plan.serve_temp_f is not None and "serve_temp_f" not in values:
                values = {k: v for k, v in values.items() if k != "pull_temp_f"}   # this engine works the pull out itself
            for name, v in values.items():
                setattr(self.eng.plan, name, v)
            if "pull_temp_f" in values or cleared:
                self.eng.pull_typed_at = t
            self._save_plan()

    def set_dinner(self, dt: datetime) -> str:
        with self.lock:
            self.eng.plan.dinner_time = dt
            self._save_plan()
        return f"dinner target {dt:%a} {clock(dt)}"

    def set_pull_temp(self, f: float) -> str:
        check_number("pull temp", f, PULL_TEMP_F)
        with self.lock:
            cleared = self.eng.plan.serve_temp_f is not None
            self.eng.plan.pull_temp_f = float(f)
            self.eng.plan.serve_temp_f = None   # a typed pull temp is meant to stay
            self.eng.pull_typed_at = self.now()
            self._save_plan()
        return f"pull temp {float(f):.0f} F" + (" (no longer planned from a serving temperature)" if cleared else "")

    def set_serve_temp(self, f: float) -> str:
        """Plan from a serving temperature from now on: the next prediction works out the pull temp."""
        with self.lock:
            check_serve_temp(self.eng.roast.cut, f)
            if self.eng.phase_at(self.now()) not in (Phase.SETUP, Phase.LOW_ROAST):
                raise ValueError("the roast is already out, so a serving temperature can't change the pull any more")
            self.eng.plan.serve_temp_f = float(f)
            self._save_plan()
        return f"planned to serve at {float(f):.0f} F: the pull temp is worked out from it"

    def silence_alarm(self, alarm: str, snooze_min: float | None = None) -> str:
        """The cook has heard this pull alarm (its notice's `pull_alarm`): don't repeat it, on any screen. With `snooze_min`
        (Not yet at the pull question, #586) only for that long: then it asks again, with the reading then."""
        with self.lock:
            for a in self.pull_alarms.values():
                if a.id == alarm:
                    if snooze_min is None:
                        a.silenced = True
                        return "alarm silenced"
                    a.snooze_until = self.now() + timedelta(minutes=snooze_min)
                    return f"asking again in {snooze_min:.0f} min"
        return "that alarm is already over"

    def set_rest_min(self, m: float) -> None:
        check_number("rest", m, MINUTES)
        with self.lock:
            self.eng.plan.rest_min = float(m)
            self._save_plan()

    def _event_text(self, e: PhaseEvent) -> str:
        if pid := confirmed_probe(e.note):
            return f"confirmed position of {self.probe_name(pid)}"
        if e.note == "door":
            return "event: door opened"
        if e.note == "setpoint" and e.oven_setpoint_f is not None:
            return f"event: oven set to {e.oven_setpoint_f:.0f} F"
        return f"event: {phase_name(e.phase, has_sear(self.eng.plan))}"

    def undo(self) -> str:
        with self.lock:
            if not self.undo_stack:
                return "nothing to undo (this session)"
            kind, obj = self.undo_stack.pop()
            if kind == "reading":
                self.eng.readings.remove(obj)
                self.store.rewrite_readings(self.cid, self.eng.readings)
                if self.probe_last.get(obj.probe_id) is obj:
                    prev = [r for r in self.eng.readings if r.probe_id == obj.probe_id]
                    if prev:
                        self.probe_last[obj.probe_id] = prev[-1]
                    else:
                        del self.probe_last[obj.probe_id]
                msg = f"removed reading {self.probe_name(obj.probe_id)} {obj.temp_f:.0f} F at {fmt_t(obj.t)}"
            else:
                gone = obj if kind == "group" else [obj]
                for e in gone:
                    self.eng.events.remove(e)
                self.store.rewrite_events(self.cid, self.eng.events)
                self.eng._warm = None
                msg = f"removed {' and '.join(self._event_text(e) for e in gone)} at {fmt_t(gone[0].t)}"
        self.changed("undo")
        return msg

    # ------------------------------------------------------------------ prediction
    def predict(self, now: datetime | None = None, log: bool = True) -> Prediction:
        """Run the engine, log the prediction, keep the 5-min history, notify listeners."""
        with self.lock:
            now = now or self.now()
            p = self.eng.predict(now)
            self.prediction = p
            self._save_derived_pull(now)
            if log:
                try:
                    self.store.append_prediction(self.cid, p)
                except OSError:
                    pass
            self._add_history(vars(p))
            ringing = active_alarm(self.pull_alarms)
            pull_now = p.fitted_params.get("pull_due")
            if self._confirmed_in_alarm and pull_now and pull_now["reading"] and not pull_now["doubt"]:
                # the alarm so far only asked for a check, so silencing it must not silence the real one
                self.pull_alarms.clear()
                self._confirmed_in_alarm = False
            pull_due = pull_alerts(p, self.eng.phase_at(now), self.alerts_fired, self.pull_alarms, self.eng.plan.pull_temp_f,
                                   no_meat_reading(self.eng, now))
            due, moved = [], []
            ask, asked_before = None, FIRST_READING in self.steps_up
            if self._steps_from is None or now >= self._steps_from:   # just after a resume no page may be there to hear it
                ask = self._reading_request(now, p.pull_time, p.pull_time_lo)
                if ask:
                    self.steps_up |= {FIRST_READING}
            if self.eng.phase_at(now) in (Phase.LOW_ROAST, Phase.REST):
                moved = moved_alerts(self.eng.probe_moves(now)[1], self.alerts_fired, self.probe_name)
            dips = []
            if self.eng.phase_at(now) == Phase.LOW_ROAST and self.eng.t_in is not None:
                doors = [e.t for e in self.eng.events if _note_kind(e) == "door"] + [self.eng.t_in]   # putting the roast in opens the door too
                dips = door_questions(self.eng.readings, doors, self.eng.schedule(self.eng.t_in).setpoint_at(now), now,
                                      self.door_asked, since=self.eng.t_in)
            if self.eng.phase_at(now) != Phase.SETUP:
                self.end_notices("phase", Phase.SETUP.value)   # the oven-ready note: the roast is in, the pages take it down (#596)
            else:
                ready = oven_ready_notice(*oven_check(self.eng.plan, self.eng.readings, now), self.alerts_fired)
                if ready:
                    due.append(("warn", ready))
            # the probe is at the pull temp: ask, and say what comes next (#586). Not for a reading in doubt or one that has
            # stopped: those alarms ask for a check, and the question would invite a pull on them
            real = self.pull_alarms.get("pull-now")
            sure = pull_now and pull_now["reading"] and not pull_now["doubt"] and not pull_now["estimated"]
            asking = real.id if real is not None and real.gone is None and sure else None
            over = ringing if active_alarm(self.pull_alarms) != ringing else None
            if any(alarm is None for *_, alarm in pull_due):
                self.steps_up |= {PULL_SOON}
            self._sweep_active(now)
        self.changed("prediction")
        if over is not None:   # answered, or replaced by another: the pages take it down
            self.emit({"type": "alarm_over", "pull_alarm": over})
        for level, text, alarm in pull_due:
            extra = {"pull_alarm": alarm} if alarm else {"step_alert": PULL_SOON}
            if alarm and alarm == asking:
                extra["pull_next"] = self.pull_next(now)
            self.notice(text, level, **extra)
        if ask:
            if asked_before:   # the new request replaces the old one
                self._deactivate(lambda a: a.get("step_alert") == FIRST_READING)
                self.emit({"type": "alarm_over", "step_alert": FIRST_READING})
            self.notice(ask, "warn", step_alert=FIRST_READING)
        for level, text in due:
            self.notice(text, level, about=("phase", Phase.SETUP.value))
        for level, text, m in moved:   # the pages put the Confirm button on it, and take it down once that move is settled
            self.notice(text, level, moved_probe=m.probe_id, moved_at=m.t)
        for d in dips:   # the pages put Yes (a door at the dip's start) and No on it; a page that connects later is not asked
            self.notice(d["text"], "warn", about=("once", ""), door_dip={"at": d["at"], "from_f": d["from_f"], "to_f": d["to_f"]})
        self.check_steps(now)
        return p

    def _reading_request(self, now: datetime, pull: datetime | None, lo: datetime | None) -> str | None:
        """The request for a first meat reading that is due with this forecast, or None."""
        t_in = self.eng.t_in
        if t_in is None or self.eng.phase_at(now) != Phase.LOW_ROAST:
            return None
        if self.reading_requests.t_in != t_in:   # "in" was undone and pressed again: the requests start afresh
            self.reading_requests = ReadingRequests(t_in)
        return first_reading_request(now, t_in, pull, lo, no_meat_reading(self.eng, now), self.reading_requests)

    # ------------------------------------------------------------------ alerts after the pull
    def check_steps(self, now: datetime | None = None, wait: bool = True) -> None:
        """Raise the alerts for the steps after the pull that are due (preheat, sear in, sear out, rest over), and
        take down those that a new mark or a changed time has answered, with the warnings before the pull.

        Cheap, and apart from predict(), so that the server can call it on every tick: a sear is a few minutes
        and a forecast comes every 30 s. Needs no new readings. wait=False skips the check while something
        else (a slow forecast) holds the cook's lock."""
        if not self.lock.acquire(blocking=wait):
            return
        try:
            now = now or self.now()
            over = ended_steps(self.steps_up, self.eng, now, self.steps_fired)
            for kind in over:   # so that it is raised again if it holds again (the mark is undone)
                self.steps_fired.pop(kind, None)
            if "sear-in" in over:
                self.steps_fired.pop(BY_CLOCK, None)
            if PULL_SOON in over:
                self.alerts_fired -= {f"pull-{m}" for m in PULL_WARN_MIN}
            waiting = self._steps_from is not None and now < self._steps_from
            due = [] if waiting else step_alerts(self.eng, now, self.steps_fired, self.kitchen())
            again = {kind for *_, kind in due}
            over |= self.steps_up & again   # raised again while up: the new one replaces it
            self.steps_up = self.steps_up - over | again
        finally:
            self.lock.release()
        self._deactivate(lambda a: a.get("step_alert") in over)
        for kind in sorted(over):   # before the new ones: the pages take the old alarm down, then ring
            self.emit({"type": "alarm_over", "step_alert": kind})
        for level, text, kind in due:
            self.notice(text, level, step_alert=kind)

    def _skip_old_steps(self) -> None:
        """For a resumed cook: count the alerts that were due when the app last ran as raised already, so that
        they are not replayed. One that came due while the app was down was never heard: it is still raised,
        unless that was so long ago that it is no news."""
        now = self.now()
        self.steps_up = frozenset(possible_steps(self.eng, now))   # a page may still show one from before the restart
        self._restore_active(now)
        seen = [t for t in (self._last_alive, *(r.t for r in self.eng.readings), *(e.t for e in self.eng.events))
                if t is not None and t <= now]
        if not seen:
            return
        step_alerts(self.eng, max(seen), self.steps_fired)
        if now - max(seen) > RESUME_STEPS_WITHIN:
            step_alerts(self.eng, now, self.steps_fired)
        self._steps_from = now + RESUME_STEPS_WAIT

    def _save_derived_pull(self, now: datetime) -> None:
        """Keep plan.json's pull temp near the one the engine works out from a serving temperature, and exact
        once the roast is out. No "plan" event: that would ask for a new prediction, and this follows one."""
        moved = abs(self.eng.plan.pull_temp_f - self._saved_pull_f)
        if moved >= PULL_SAVE_F or (moved and self.eng.phase_at(now) not in (Phase.SETUP, Phase.LOW_ROAST)):
            try:
                self.store.save_plan(self.cid, self.eng.plan, self.eng.pull_typed_at)
                self._saved_pull_f = self.eng.plan.pull_temp_f
                self._log_plan_changes()
            except OSError:  # tried again after the next prediction
                pass

    def _add_history(self, p: dict[str, Any]) -> None:
        """Keep one point per HISTORY_EVERY. None once the cook is done: opening a finished cook
        predicts again, and that point would stretch the chart to today."""
        if p["pull_time"] is None or p["fitted_params"].get("phase") == Phase.DONE:
            return
        last = self.prediction_history[-1]["computed_at"] if self.prediction_history else None
        if last is None or p["computed_at"] - last >= HISTORY_EVERY:
            self.prediction_history.append({k: p[k] for k in HISTORY_KEYS})

    def _restore_history(self) -> None:
        """Refill the history of a resumed cook from its log, and count the requests for a first reading that those
        forecasts made, so that they are not repeated. Records that can't be used are skipped: a bad log must not
        stop a resume."""
        try:
            records = self.store.load_predictions(self.cid)
        except (OSError, ValueError):  # unreadable, or not UTF-8
            return
        now = self.now()
        for d in records:
            try:
                times = {k: _dt(d[k]) for k in HISTORY_KEYS}
                if any(t is not None and t.tzinfo is None for t in times.values()):
                    continue
                if times["computed_at"] > now:  # e.g. a demo's clock; would block new points until then
                    continue
                self._last_alive = max(self._last_alive or times["computed_at"], times["computed_at"])
                fitted = d.get("fitted_params") or {}
                self._add_history({**times, "fitted_params": fitted})
                self._reading_request(times["computed_at"], times["pull_time"], times["pull_time_lo"])
            except (AttributeError, KeyError, TypeError, ValueError):
                continue

    # ------------------------------------------------------------------ probe health
    def _shown_roles(self) -> dict[str, str]:
        """probe_id -> role of the probes the pages show: the radio probes this cook holds, then the others with a reading."""
        return {**self.radio_expected, **{p: r.role.value for p, r in self.probe_last.items()
                                          if p not in self.radio_expected and p not in self.radio_released}}

    def probe_name(self, probe_id: str) -> str:
        """What this cook's texts call a probe: its name on the pages (`probes`), as it is now."""
        with self.lock:
            shown = self.probe_names()
            if probe_id in shown:
                return shown[probe_id]
            # not shown any more: moved to another cook (a note can still be about its jump), or typed in and undone
            name = name_probes({probe_id: "meat"}, self.radio_labels, numbered=False)[probe_id]
            return f"{name} ({probe_id})" if name.casefold() in {n.casefold() for n in shown.values()} else name

    def probe_names(self) -> dict[str, str]:
        """probe_id -> name, for the probes the pages show."""
        with self.lock:
            return name_probes(self._shown_roles(), self.radio_labels)

    def probes(self, now: datetime | None = None) -> list[dict[str, Any]]:
        with self.lock:
            now = now or self.now()
            roles = self._shown_roles()
            names = self.probe_names()
            out = []
            for pid, role in roles.items():
                last = self.probe_last.get(pid)
                since = last.t if last else (self.radio_started if pid in self.radio_expected else None)
                stale = bool(since is not None and now - since > STALE_AFTER) or (
                    last is None and pid in self.radio_expected and self.radio_started is None)
                out.append({"probe_id": pid, "role": role, "label": names[pid],
                            "source": last.source if last else ("rtl_433" if pid in self.radio_expected else None),
                            "last_seen": last.t if last else None,
                            "last_temp_f": last.temp_f if last else None, "stale": stale,
                            "signal": signal_to_dict(last.signal) if last and last.signal else None})
            return out

    # ------------------------------------------------------------------ radio probes
    def expect_probes(self, expected: dict[str, str], labels: dict[str, str], since: datetime | None,
                      released: dict[str, datetime] | None = None, ble: set[str] | None = None) -> None:
        """The radio probes this cook holds (probe_id -> role), listened for since `since` (None:
        the radio is not running). `released`: probes it held before, with when it lost them; they
        stop being shown, and the pull stops waiting for them from then on."""
        released = {p: t for p, t in (released or {}).items() if p not in expected}
        with self.lock:
            self.radio_released = set(released)
            self.eng.released = released
            self.radio_expected = dict(expected)
            self.radio_labels = {p: labels[p] for p in (*expected, *released) if p in labels}
            self.radio_started = since
            self.radio_ble = set(ble or ()) & set(expected)
            self.radio_dropped &= set(expected)
        for pid in released:   # this cook no longer holds it: its quiet warning has no end of its own (#596)
            self.end_notices("quiet", pid)
        for pid in expected:   # it holds the probe again: "moved to another cook" no longer holds (#596)
            self.end_notices("lost", pid)
        self.changed("probe")

    def _probes_worth_watching(self, now: datetime) -> list[str]:
        """The radio probes a quiet spell is worth a warning for. After Done, only a meat probe while the roast
        may still be rising and is not shown to be at its safe temperature: that probe could clear it (#369)."""
        if self.eng.phase_at(now) != Phase.DONE:
            return list(self.radio_expected)
        p = self.prediction
        if not (self.eng.rest_rising(now) and p and p.safety == "not_yet"):
            return []
        return [pid for pid, role in self.radio_expected.items() if role == "meat"]

    def check_readings(self, now: datetime | None = None, wait: bool = True) -> None:
        """Warn when the roast is in and no meat probe has been read for a few minutes, whatever the cause: no probe mapped,
        no transmitter or bridge running, a radio that is off (#584). The per-probe warning above needs a mapped probe.
        Not while the latest reading is a typed one, and not when a mapped meat probe is on a running radio (check_probes
        warns about that one by name). One warning per spell: a new reading ends it."""
        if not self.lock.acquire(blocking=wait):   # wait=False: the server's tick must not stand behind a slow forecast
            return
        try:
            now = now or self.now()
            t_in = self.eng.t_in
            if t_in is None or self.eng.phase_at(now) != Phase.LOW_ROAST:   # the probe is out after the pull
                self.no_readings_up = False
                return
            meat = [r for r in self.eng.readings if r.role == ProbeRole.MEAT and t_in <= r.t <= now]
            if self.radio_started is not None and "meat" in self.radio_expected.values():
                return   # check_probes names the silent probe; this one is for no probe mapped or no radio (#584)
            if meat and max(meat, key=lambda r: r.t).source == "manual":
                return   # a handheld thermometer: a typed reading is not a probe gone quiet
            seen = [r.t for r in meat]
            since = max(seen, default=t_in)
            quiet = now - since
            if quiet < (STALE_AFTER if seen else NO_FIRST_READING):
                self.no_readings_up = self.no_readings_up and not seen   # a reading ends the spell
                return
            if self.no_readings_up:
                return
            self.no_readings_up = True
        finally:
            self.lock.release()
        self.notice(no_readings(quiet.total_seconds() / 60), "warn", about=("noreading", ""))
        self.changed("probe")

    def check_probes(self, now: datetime | None = None) -> None:
        """Warn once about each of this cook's radio probes that has gone quiet."""
        now = now or self.now()
        with self.lock:
            quiet = []
            for pid in self._probes_worth_watching(now):
                last = self.probe_last.get(pid)
                since = last.t if last else self.radio_started
                if since and (now - since) > STALE_AFTER and pid not in self.radio_dropped:
                    self.radio_dropped.add(pid)
                    quiet.append((pid, self.probe_name(pid), since))
        for pid, name, since in quiet:
            self.notice(f"{quiet_check(name, pid in self.radio_ble)} "
                        f"No reading for {int((now - since).total_seconds()) // 60} min.", "warn", about=("quiet", pid))
        if quiet:
            self.changed("probe")
