"""Simulations for the setup page: cook the planned roast many times before it goes in.

Each simulated cook is a roast that measures the same but behaves a little differently: how fast it takes heat, how
far off the oven dial is, the thermostat's cycle, a door opening, where the probe sits. The real `CookEngine` watches
its (noisy) probes and gives advice: another oven temperature, or a check with a second thermometer. The simulated
person acts on it right away, acts late or misses it (RESPONSES), in turn. A cook can also borrow the trouble of one of
the cooking stories (presim_stories.py): a power cut, late guests, a probe that slips.

The point is the plan: how far the finish can move, and whether to put the roast in earlier (`start_earlier`).

The roast is drawn from the engine's own kind of heat model, so the engine finds these cooks easier than real ones.
`sim.py`, which uses a different model, stays the generator for backtests; it can't take a given roast or oven changes.

Nothing here reads or writes a cook: a simulated cook exists only in the numbers it returns. The server's side (who may
start a run, and when) is in server/simulation_routes.py.
"""
from __future__ import annotations

import math
import multiprocessing
import os
import signal
import sys
import threading
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta

import numpy as np

from . import planner
from .engine import CookEngine, unsafe_pull_note
from .fit import PRIOR_SD_LOG_H, PRIOR_SD_LOG_R
from .models import CookPlan, Phase, PhaseEvent, ProbeRole, Reading, Roast
from .oven import ROOM_F, OvenSchedule, nominal_air
from .physics import c2f, default_params, f2c, first_crossing, simulate, temp_at, with_fit
from .presim_stories import TWISTS, Twist

STEPS = planner.PRIOR_STEPS     # minutes simulated at most
# Spreads (1 sd) of what differs between simulations. All are judgment values except the first.
SD_SHARE = 0.55                 # of the fitter's priors; at full size they are wider than simulated prime ribs need
SD_OVEN_F = 10.0                # oven air against the dial
SD_FLUX_WM2 = 40.0              # surface heat the engine's model has no term for, fading over FLUX_TAU_H
FLUX_TAU_H = 2.0
SD_START_F = 1.5
DOOR_CHANCE = 0.5
CHECK_MIN = 15                  # the cook looks at the app this often
RECHECK_MIN = 10                # with a dead probe: this long between checks with another thermometer
READ_EVERY = 2                  # minutes between readings; often enough for the engine to see a probe slip
AJAR_SHARE = 0.25               # of the oven's heat above the room lost with the door open an inch (a guess)
CURVE_EVERY = 5
MAX_COOKS = 60
TEMP_OFF_F = 5.0                # pulled this far from the planned pull temperature = undercooked or overcooked
# What the person does with the app's advice. That each is as likely, and how late "late" is, are assumptions: no data.
RESPONSES = ("now", "late", "missed")
ACT_LATE_MIN = 15
ON_TIME_SHARE = 0.9             # an earlier start is worth suggesting until this share finishes by dinner
MIN_EARLIER_MIN, MAX_EARLIER_MIN = 10, 180
MAX_WORKERS = 4                 # processes
PLAIN = Twist("")


def _draw(roast: Roast, plan: CookPlan, seed: int) -> dict:
    rng = np.random.default_rng([seed, 2512])
    zr, zh, zo, zf, zs = rng.standard_normal(5)
    return {"size": float(np.exp(zr * PRIOR_SD_LOG_R * SD_SHARE)), "heat": float(np.exp(zh * PRIOR_SD_LOG_H * SD_SHARE)),
            "oven_off_f": float(zo * SD_OVEN_F), "flux": float(zf * SD_FLUX_WM2), "start_off_f": float(zs * SD_START_F),
            "cycle_f": float(rng.uniform(3, 12)), "cycle_min": float(rng.uniform(8, 18)), "cycle_at": float(rng.random()),
            "door_min": float(rng.uniform(30, 150)) if rng.random() < DOOR_CHANCE else None,
            "rho": float(min(0.3, abs(rng.normal(0, 0.12)))), "noise": rng.normal(0, 0.4, (2, STEPS + 1))}


class _Oven:
    """One roast in its oven, with everything the story does to them. `sets` is what the dial is turned to."""

    def __init__(self, roast: Roast, plan: CookPlan, d: dict, t_in: datetime, twist: Twist, expected_min: float):
        self.roast, self.plan, self.d, self.t_in, self.twist = roast, plan, d, t_in, twist
        self.sets = [(0.0, plan.low_oven_f)]
        self.out = None                 # (from, power back, on again) in minutes
        if twist.heat_out:
            a, power, notice = twist.heat_out
            self.out = [a * expected_min, a * expected_min + power, a * expected_min + power + notice]
        self.ajar = None if twist.ajar is None else (twist.ajar[0] * expected_min, twist.ajar[1])
        self.cook()

    def set(self, minute: float, sp: float) -> None:
        self.sets.append((minute, sp))
        if self.out and self.out[1] <= minute < self.out[2]:
            self.out[2] = minute        # turning the dial shows that the oven is off
        self.cook()

    def _schedule(self) -> OvenSchedule:
        sets = self.sets
        if self.out:
            a, _, b = self.out
            again = [sp for m, sp in sets if m <= b][-1]
            sets = [x for x in sets if not a <= x[0] <= b] + [(a, ROOM_F), (b, again)]
        at = lambda m: self.t_in + timedelta(minutes=m)     # noqa: E731
        door = self.d["door_min"]
        return OvenSchedule(t_in=self.t_in, setpoints=sorted((at(m), sp) for m, sp in sets),
                            doors=[at(door)] if door else [], preheated=not self.plan.cold_start)

    def cook(self) -> None:
        d, minutes = self.d, np.arange(STEPS)
        off = d["oven_off_f"] if self.twist.oven_off_f is None else self.twist.oven_off_f + 0.3 * d["oven_off_f"]
        wave = d["cycle_f"] * np.sin(2 * np.pi * (minutes / d["cycle_min"] + d["cycle_at"])) + off
        if self.plan.cold_start:
            wave = wave * np.minimum(1.0, minutes / 20)     # a cold oven starts at room temperature
        if self.out:
            wave = np.where((minutes >= self.out[0]) & (minutes < self.out[2]), 0.0, wave)
        sched = self._schedule()
        walls, self.air = (nominal_air(sched, STEPS, walls=w) + wave for w in (True, False))
        if self.ajar:
            m = (minutes >= self.ajar[0]) & (minutes < sum(self.ajar))
            walls, self.air = (np.where(m, x - AJAR_SHARE * (x - ROOM_F), x) for x in (walls, self.air))
        p = replace(with_fit(default_params(self.roast, self.plan.convection), d["size"], d["heat"]),
                    evap_wm2=d["flux"], evap_tau_s=FLUX_TAU_H * 3600)
        start = (38.0 if self.roast.start_temp_f is None else self.roast.start_temp_f) + d["start_off_f"]
        self.core = c2f(temp_at(simulate(p, f2c(start), f2c(walls)), d["rho"]))     # where the probe was put


def _pull_unadvised(oven: _Oven, expected_min: float) -> tuple[float | None, list]:
    """The app's advice is missed: the oven is left alone, and the roast comes out when the thermometer says so.
    Returns the same as `_pull_advised`."""
    pull_f, tw, did = oven.plan.pull_temp_f, oven.twist, []
    if tw.turned_up:
        m, sp = round(tw.turned_up[0] * expected_min), oven.sets[-1][1] + tw.turned_up[1]
        oven.set(float(m), sp)
        did.append([m, "turned_up", sp])
    reaches = lambda f: first_crossing(np.arange(STEPS + 1.0), oven.core, f)     # noqa: E731
    due = reaches(pull_f)
    if tw.probe_dies is not None and (due is None or tw.probe_dies * expected_min < due):
        did.append([math.ceil(tw.probe_dies * expected_min), "dies", None])
        return expected_min, did        # nothing left to read, so by the clock
    if tw.slip and (at := reaches(pull_f - tw.slip[0])) is not None:
        did.append([math.ceil(at), "slip", tw.slip[1]])
        reads = reaches(pull_f - tw.slip[1])        # when it would read the pull temperature
        if not tw.doubts_slip:
            due = at + 1 if tw.slip[1] >= tw.slip[0] else reads
        elif reads is not None:
            m = math.ceil(max(at, reads))
            did.append([m, "own_check", round(float(oven.core[m]))])
    return (None if due is None else due + tw.hears_late_min + tw.looks_late_min), did


def _pull_advised(oven: _Oven, expected_min: float, wait_min: int) -> tuple[float | None, list]:
    """The engine watches, and the person does what it says, wait_min after it first says so.
    (pull minute, what happened: [minute, kind, value])."""
    tw, d, t_in = oven.twist, oven.d, oven.t_in
    plan = replace(oven.plan)           # the dinner time moves in this one
    eng = CookEngine(oven.roast, plan)
    eng.add_event(PhaseEvent(t_in, Phase.LOW_ROAST, oven_setpoint_f=plan.low_oven_f))
    first_dinner, moves = plan.dinner_time, [(share * expected_min, by) for share, by in tw.dinner]
    dies = tw.probe_dies and tw.probe_dies * expected_min
    turned_up = round(tw.turned_up[0] * expected_min) if tw.turned_up else None
    slipped = fixed = checked = None
    said_dead = False
    check_seen = oven_seen = None       # since when the app has been asking
    did: list = []
    for m in range(STEPS):
        now = t_in + timedelta(minutes=m)
        true_f = float(oven.core[m])
        if tw.slip and slipped is None and true_f >= plan.pull_temp_f - tw.slip[0]:
            slipped = m
            did.append([m, "slip", tw.slip[1]])
        dead = dies is not None and m >= dies
        if dead and not said_dead:
            said_dead = True
            did.append([m, "dies", None])
        shown = true_f + (tw.slip[1] if slipped is not None and fixed is None else 0.0)
        due = not dead and shown >= plan.pull_temp_f
        if not dead and (m % READ_EVERY == 0 or due):
            eng.add_reading(Reading(now, "sim-meat-1", ProbeRole.MEAT, shown + (0.0 if due else d["noise"][0, m]), "sim"))
        if m % READ_EVERY == 0:
            eng.add_reading(Reading(now, "sim-ambient-1", ProbeRole.AMBIENT, float(oven.air[m] + d["noise"][1, m]), "sim"))
        if d["door_min"] and m == round(d["door_min"]):
            eng.add_event(PhaseEvent(now, Phase.LOW_ROAST, note="door"))
        while moves and m >= moves[0][0]:
            by = moves.pop(0)[1]
            plan.dinner_time = first_dinner + timedelta(minutes=by)
            did.append([m, "dinner", by])
        if turned_up is not None and m >= turned_up:
            sp, turned_up = oven.sets[-1][1] + tw.turned_up[1], None
            oven.set(float(m), sp)
            did.append([m, "turned_up", sp])
            eng.add_event(PhaseEvent(now, Phase.LOW_ROAST, oven_setpoint_f=sp, note="setpoint"))
        ask_check = slipped is not None and fixed is None and not dead
        look = m and m % CHECK_MIN == 0
        if not (due or ask_check or look or (dead and m % 5 == 0)):
            continue
        p = eng.predict(now)
        state = p.fitted_params.get("pull_due")
        doubt = ask_check and bool(eng.probe_moves(now)[1])
        wants_check = doubt or bool(state and not state["reading"])
        if not wants_check:
            check_seen = None
        elif check_seen is None:
            check_seen = m
        # late: but somebody about to pull the roast looks at the app first
        if wants_check and (due or m >= check_seen + wait_min) and (doubt or checked is None or m >= checked + RECHECK_MIN):
            # the app asks for a second thermometer, so the cook gets one and types in what it says
            checked = m
            did.append([m, "check", round(true_f)])
            eng.add_reading(Reading(now, "manual-meat-1", ProbeRole.MEAT, true_f, "manual"))
            if doubt:
                fixed = m               # and puts the probe back where it was
            if true_f >= plan.pull_temp_f:
                return m + tw.hears_late_min, did
        elif due and not (ask_check and tw.doubts_slip):
            return m + tw.hears_late_min, did
        elif due:
            fixed = m                   # checked without being asked
            did.append([m, "own_check", round(true_f)])
        rec = p.recommendation
        away = tw.away and tw.away[0] * expected_min <= m < tw.away[1] * expected_min
        advised = not away and rec is not None and not state and rec.oven_setpoint_f != oven.sets[-1][1]
        if look:
            oven_seen = None if not advised else m if oven_seen is None else oven_seen
        if look and advised and m >= oven_seen + wait_min:
            oven_seen = None
            found = bool(oven.out and oven.out[1] <= m < oven.out[2])
            oven.set(float(m), rec.oven_setpoint_f)
            did.append([m, "oven_found_off" if found else "oven", rec.oven_setpoint_f])
            eng.add_event(PhaseEvent(now, Phase.LOW_ROAST, oven_setpoint_f=rec.oven_setpoint_f, note="setpoint"))
    return None, did


def one_run(roast: Roast, plan: CookPlan, t_in: datetime, seed: int, story: str | None = None,
                  expected_min: float | None = None, response: str = "now", cost: bool = False) -> dict:
    """One simulated cook. Minutes count from the roast going in.

    ``story``: a presim_stories.TWISTS id, whose events happen to this roast (it needs a dinner time).
    ``expected_min``: the planned roast time.
    ``response``: one of RESPONSES. Without a dinner time the app gives no oven advice, so nothing is acted on.
    ``cost``: also cook it without the story, for ``delay_min``: how much closer to dinner, or later, the story made it.
    """
    if expected_min is None:
        expected_min = planner.prior_cook_minutes(roast, plan, plan.low_oven_f)[1]
    d = _draw(roast, plan, seed)

    def cook(twist: Twist) -> tuple[dict, datetime | None]:
        start = t_in + timedelta(minutes=twist.starts_late_min)
        dinner = plan.dinner_time and plan.dinner_time + timedelta(minutes=twist.dinner[-1][1] if twist.dinner else 0)
        oven = _Oven(roast, plan, d, start, twist, expected_min)
        if plan.dinner_time is None or response == "missed":
            pull = _pull_unadvised(oven, expected_min)
        else:
            pull = _pull_advised(oven, expected_min, ACT_LATE_MIN if response == "late" else 0)
        return _result(oven, *pull, dinner), dinner
    twist = TWISTS[story] if story else PLAIN
    r, dinner = cook(twist)
    delay = None
    if cost and story and r["finished"]:        # a roast pulled too early has not saved any time
        plain = cook(PLAIN)[0]["early_min"]
        delay = None if plain is None else round(plain - r["early_min"], 1)
    return {"seed": seed, "story": story, "response": None if plan.dinner_time is None else response,
            "start_min": twist.starts_late_min, "dinner": dinner and dinner.isoformat(), "delay_min": delay,
            "oven_off_f": round(d["oven_off_f"] if twist.oven_off_f is None else twist.oven_off_f + 0.3 * d["oven_off_f"], 1),
            "door_min": d["door_min"] and round(d["door_min"]), **r}


def on_time(cook: dict) -> bool:
    """Finished by dinner. A roast pulled too early is not finished (`_result`)."""
    return cook["finished"] and cook["early_min"] >= 0


def start_earlier(cooks: list[dict]) -> int | None:
    """How many minutes earlier the roast should go in, for ON_TIME_SHARE of the cooks to finish by dinner; None if they
    already do, or nearly. A first estimate: with an earlier start the app also gives other advice, so cook them again to see."""
    early = sorted((c["early_min"] for c in cooks if c["finished"]), reverse=True)
    if not early:
        return None
    short = -early[math.ceil(ON_TIME_SHARE * len(early)) - 1]
    earlier = min(MAX_EARLIER_MIN, 5 * math.ceil(short / 5))
    return earlier if earlier >= MIN_EARLIER_MIN else None


def _result(oven: _Oven, pull: float | None, did: list, dinner: datetime | None) -> dict:
    """early_min: how long before dinner it is ready to serve (negative = late), None without a dinner time or a pull.
    pull_f: how hot the center really is when it comes out, whatever the probe says. not_safe: the app's own rule for a
    pull temperature (`unsafe_pull_note`), applied to pull_f: a cut with a safe temperature may never reach it.
    off_plan: "under" or "over" for a pull more than TEMP_OFF_F from the planned pull temperature, else None.
    finished: pulled, and neither not_safe nor "under". The page uses it too, so what counts is decided only here.
    A pull after the last simulated minute, which a late one can be, counts as none: the roast has no temperature then."""
    if pull is not None and pull > STEPS:
        pull = None
    end = STEPS if pull is None else int(pull)
    curve = [[m, round(float(oven.core[m]), 1)] for m in range(0, end + 1, CURVE_EVERY)]
    early = pull_f = off = None
    if pull is not None:
        pull_f = round(float(np.interp(pull, np.arange(STEPS + 1), oven.core)), 1)
        curve.append([round(pull, 1), pull_f])
        gap = pull_f - oven.plan.pull_temp_f
        off = "under" if gap < -TEMP_OFF_F else "over" if gap > TEMP_OFF_F else None
        if dinner is not None:
            ready = planner.dinner_ready_from_pull(oven.plan, oven.t_in + timedelta(minutes=pull))
            early = round((dinner - ready).total_seconds() / 60, 1)
    not_safe = pull_f is not None and unsafe_pull_note(oven.roast.cut, pull_f) is not None
    return {"pull_min": None if pull is None else round(pull, 1), "pull_f": pull_f, "early_min": early,
            "not_safe": not_safe, "off_plan": off, "finished": pull is not None and not not_safe and off != "under",
            "sets": [[m, sp] for m, sp in oven.sets], "out": oven.out and [round(x) for x in oven.out], "did": did,
            "curve": curve}


def check(roast: Roast, plan: CookPlan) -> None:
    """Raise ValueError, in words for the page, for a plan that can't be simulated. limits.check_cook comes first."""
    if plan.serve_temp_f is not None:
        raise ValueError("Choose a pull temperature first. Simulations can't use a serving temperature yet")
    if planner.prior_cook_minutes(roast, plan, plan.low_oven_f)[2] >= STEPS:
        raise ValueError(f"This roast would not reach {plan.pull_temp_f:.0f}°F in {STEPS // 60} hours, the longest a simulation "
                         "runs. Check the measurements, the oven and the pull temperature")
    if plan.dinner_time is None:
        raise ValueError("Set a dinner time first")


def _start_worker() -> None:
    """In each worker process: give way to everything else on this computer, and never outlive the server."""
    try:
        if sys.platform == "win32":
            import ctypes
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)    # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except OSError:
        pass            # it only gives way less
    signal.signal(signal.SIGINT, signal.SIG_DFL)    # Ctrl+C reaches the workers too: end without a traceback

    def follow_server() -> None:
        multiprocessing.parent_process().join()     # a server that was killed never got to stop its workers
        os._exit(1)
    threading.Thread(target=follow_server, daemon=True).start()


class Run:
    """n simulations, computed in up to MAX_WORKERS processes of their own: it is seconds of solid work, and the
    server must keep answering. With a dinner time, each cook takes the next story in turn, and each round the next response.
    A slow computer may do only the first rounds (`shorten`), so the second round goes first: it has the slipped probe with
    the advice missed, which for pork is a NOT SAFE pull that a short run must show too.

    `start` and `close` may come from different threads. After `close`, which can be called at any time and more than
    once, no process is left, whatever was still being computed.
    """

    def __init__(self, roast: Roast, plan: CookPlan, t_in: datetime, n: int):
        ids = list(TWISTS) if plan.dinner_time else [None]
        self._round = k = len(ids)
        seeds = [*range(k, 2 * k), *range(k), *range(2 * k, n)] if n >= 2 * k else range(n)
        self.cooks = [(roast, plan, t_in, s, ids[s % k]) for s in seeds]
        self._responses = [RESPONSES[(s % k + s // k) % len(RESPONSES)] for s in seeds]
        self.futures: list[Future] = []         # one a cook; each gives a `one_run` dict
        self._pool: ProcessPoolExecutor | None = None
        self._processes: list = []
        self._closed = False
        self._lock = threading.Lock()

    def start(self) -> None:
        roast, plan = self.cooks[0][:2]
        self._expected = planner.prior_cook_minutes(roast, plan, plan.low_oven_f)[1]
        with self._lock:
            if self._closed:
                return
            workers = max(1, min(MAX_WORKERS, len(self.cooks), (os.cpu_count() or 2) - 1))
            # spawn everywhere: the same behavior on every system, and never a fork of a server with threads
            self._pool = ProcessPoolExecutor(workers, multiprocessing.get_context("spawn"), _start_worker)
            self.futures = self._submit(0, True)
            self._processes = list(self._pool._processes.values())

    def _submit(self, earlier_min: int, cost: bool) -> list[Future]:
        return [self._pool.submit(one_run, roast, plan, t_in - timedelta(minutes=earlier_min), seed, story,
                                  self._expected, how, cost)
                for (roast, plan, t_in, seed, story), how in zip(self.cooks, self._responses)]

    def again(self, earlier_min: int) -> list[Future]:
        """The same cooks, put in earlier. Empty if the run was closed."""
        with self._lock:
            if self._pool is None:
                return []
            more = self._submit(earlier_min, False)
            self.futures += more
            return more

    def shorten(self) -> int:
        """Drop the cooks that have not started, but finish the round, so that every story is still in it as often as the
        others. How many cooks are left: the first ones of `futures`, and what `again` does."""
        with self._lock:
            started = max((i + 1 for i, f in enumerate(self.futures) if f.running() or f.done()), default=1)
            keep = min(len(self.cooks), math.ceil(started / self._round) * self._round)
            for f in self.futures[keep:]:
                f.cancel()
            self.cooks, self._responses = self.cooks[:keep], self._responses[:keep]
            return keep

    def close(self) -> None:
        with self._lock:
            self._closed = True
            pool, self._pool = self._pool, None
            if pool is not None:
                pool.kill_workers()
            for p in self._processes:
                p.join(5)
            self._processes = []
