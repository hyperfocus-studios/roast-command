"""CookEngine: readings + events in, Prediction out.

    eng = CookEngine(roast, plan)
    eng.add_event(PhaseEvent(t, Phase.LOW_ROAST, oven_setpoint_f=200))
    eng.add_reading(Reading(t, "manual-meat-1", ProbeRole.MEAT, 41.0, "manual"))
    pred = eng.predict(now)

Event conventions (all expressible with models.PhaseEvent):
* A phase change is a PhaseEvent with that phase.
* A set-point change without a phase change: PhaseEvent(t, <current phase>, oven_setpoint_f=X,
  note="setpoint").
* A door opening: PhaseEvent(t, <current phase>, note="door").
* A confirmed probe position (#455): PhaseEvent(t, <current phase>, note="probe_confirmed <probe id>").

Pull time / core_forecast refer to the temperature at the fitted position of the coolest
meat probe (what the cook will actually see hit the pull temp); with one well-placed probe
this is the roast center. profile is the fitted radial profile right now.

A plan with a serving temperature (CookPlan.serve_temp_f): predict() also updates plan.pull_temp_f, on every
call until the pull. It is never locked, because a late oven change moves the rise in the rest a lot.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import numpy as np

from . import planner
from .fit import NFIX, PRIOR_SD_OVEN_AMB_C, PRIOR_SD_OVEN_C, Fitter, FitResult, Obs, bin_readings, structural_sd_min, t0_prior
from .models import (CookPlan, Note, Phase, PhaseEvent, Prediction, ProbeRole, Reading, Roast, Status)
from .oven import OvenSchedule, air_series, dial_note, nominal_air, oven_check, sear_oven_state
from .probe_names import first_word, typed_name
from .profiles import fixed_carryover_f, safe_spot, safe_temp_f, serve_rise_share, two_spots
from .words import SEAR, STALLED, after, carve_check, clock, cool_by, preheat, preheat_at, pull_ask, silent_settled, tent
from .physics import (IN, c2f, default_params, depth_profile, f2c, first_crossing, gray_band_in, roast_geometry, simulate, temp_at)
from .safecheck import radio_reported, safe_result, settled_probes, silent_probes
from .spikes import CONFIRMED, HAND_OLD, SETTLE_FOR, ProbeMove, confirmations, dipped, moved_probes, still_settling

DT = 60.0
HORIZON_MIN = 14 * 60
ENSEMBLE = 40
DISAGREE_F = 5.0
# No ahead/behind call or oven advice until the coolest probe is this far from its start to the pull
# temp. Before that the forecast is mostly the prior: in 40 simulated radio cooks 60 of 355 oven
# changes advised earlier pointed the wrong way, against 1 of 559 later.
# One exception: a cook that is late even at the early end of the range (p10) is called behind sooner (#123).
# In 160 simulated cooks (forecasts every 5 min with radio probes, else at each manual reading) p10 was more
# than 10 min later than the true pull in 1 of 1226 such early forecasts.
SETTLED_RISE = 0.2
NOWCAST_W = 0.5
NOWCAST_GAP_F = 25.0
# The last minutes to the pull: the alarm goes by the coolest probe, so the forecast must too, or its countdown ends before
# or after the alarm. From NEAR_START_MIN before the pull to NEAR_FULL_MIN it hands over to that probe's own recent line.
NEAR_START_MIN = 10.0
NEAR_FULL_MIN = 5.0
NEAR_WINDOWS_MIN = (5, 10, 15)   # the shortest with NEAR_RISE_F in it: probes read in steps of 0.18 F
NEAR_RISE_F = 1.0
STALE_AFTER = timedelta(minutes=3)   # a probe silent for longer is stale: shown as such, and the pull stops waiting for it
MANUAL_STALE_AFTER = timedelta(minutes=10)   # a hand check is made once, so the pull waits for it longer
WELL_PAST_F = 5.0   # this far past the pull temp, "on track" or "ahead" of dinner is no longer true of the roast (#196)
# A rest marked once this share of the planned sear time is over is the final rest. An earlier one is a return to the rest,
# with the sear still to come (#361). A share, not minutes, because planned sears run from 3 to 10 min.
SEAR_DONE_SHARE = 0.75
PAST_CLEAR_F = 2.0  # the status keeps saying "due" or "well past" until the meat reads this far below the line, so it does not flip
# The expected peak in the rest follows the probe once it has this much to go on: the model's rest curve
# is scaled to the rise read since the pull. On the 2026-12-20 pork rib roast (local log) the model's rise
# 12 min in was 1.35 times the probe's; on the 2026-12-19 beef cook 0.84 times. The clamp keeps one
# bad reading from sending it anywhere.
# PROVISIONAL: these values come from those two cooks only, and neither was logged to its peak. Check them
# against a cook logged through its whole rest (#128).
LIVE_PEAK_MIN = 5.0
LIVE_PEAK_RISE_F = 2.0
LIVE_PEAK_SCALE = (0.3, 2.0)
# A typed pull temperature is called too low for a cooler oven when the roast would be served this much under what it meant.
PULL_SHORT_F = 3.0
PULL_READING_S = 120   # a probe reading this close to the pull is its temperature at the pull


# Which meat reading is the start temperature (`start_reading_f`), in minutes from put-in.
# PROVISIONAL: the last five were tuned on simulated readings, not measured: no real cook had a probe in air at put-in.
START_BEFORE_MIN = 45.0
START_NEAR_MIN = 5.0   # a typed-in reading this close before put-in counts as much as one after it
START_AFTER_MIN = 8.0  # a probe has to be heard this soon after put-in to show the start temperature
START_LATE_MIN = 30.0  # a probe pushed in up to here shows that its first readings were room air; later it is just a moved probe
START_SAME_F = 1.0     # readings this close are the same but for noise
START_FALL_MIN = 2.0   # a probe that fell more than that in this long is still cooling from room air
START_AIR_F = 5.0      # this much warmer than the meat turns out to be: the probe was in the air


MARKERS = ("door", "setpoint", CONFIRMED)   # kinds of note logged during a phase that do not start one


def _note_kind(e: PhaseEvent) -> str:
    return (e.note or "").strip().lower().split(" ")[0] if e.note else ""


def _max_age(r: Reading) -> timedelta:
    return MANUAL_STALE_AFTER if r.source == "manual" else STALE_AFTER


def _probe_start(rs: list[tuple[float, float]], end: float) -> tuple[float, float] | None:
    """One probe's reading of the meat as it went in, or None if it does not show that (yet).

    `rs`: its readings as (minutes from put-in, deg F), oldest first. `end`: now, in the same minutes.
    """
    # 1. A single reading below both its neighbors is a bad one, not the meat: raise it to the lower neighbor.
    level = list(rs)
    for i in range(1, len(rs) - 1):
        level[i] = (rs[i][0], max(rs[i][1], min(rs[i - 1][1], rs[i + 1][1])))
    # 2. It has to be heard in the first minutes after put-in.
    since = [(m, f) for m, f in level if m >= 0]
    early = [f for m, f in since if m <= START_AFTER_MIN]
    if not early:
        return None
    # 3. Its coldest level since put-in is the meat, unless it only just got there and is still cooling from room air.
    # "Just" is the last minutes up to now, and at least the reading before the coldest, however long ago that was.
    at, coldest = min(since, key=lambda x: x[1])
    if at >= end - START_FALL_MIN:
        lately = [f for m, f in level if m >= end - START_FALL_MIN]
        lately += [f for (_, f), (following, _) in zip(level, level[1:]) if following == at]
        if max(lately) - coldest > START_SAME_F:
            return None
    # 4. Far colder later than in the first minutes: it was pushed in after them, when the meat may have warmed already.
    if min(early) - coldest > START_AIR_F:
        return None
    # 5. The first reading near the coldest level: the coldest one itself is low by the noise.
    return next((m, f) for m, f in since if f <= coldest + START_SAME_F)


def drop_air_readings(meat: list[Reading], t_in: datetime) -> list[Reading]:
    """The meat readings without the ones a probe took in the air, before it was pushed in more than START_LATE_MIN after put-in.

    Meat in the oven does not get colder. So when a probe's level falls for good, to START_AIR_F or more below what it read
    before, and the fall is later than `start_reading_f` looks, everything it read up to then was air, not meat (#543). Left
    in, those readings pin the start at the oven's temperature and the fit never recovers. Typed-in readings are each taken
    in a different spot by hand, so they stay.

    A probe that was in the meat before the fall (it read colder than its new level after minute START_LATE_MIN) is not
    dropped: that is a slip and the probe falling out again, or a roast that went back in, and the slip rules handle it.
    """
    late = timedelta(minutes=START_LATE_MIN)
    cut: dict[str, datetime] = {}
    for pid in {r.probe_id for r in meat if r.source != "manual"}:
        rs = [r for r in meat if r.probe_id == pid]
        # a single reading below both its neighbors is a bad one, not a fall (as in `_probe_start`)
        lvl = [max(r.temp_f, min(a.temp_f, b.temp_f)) if 0 < i < len(rs) - 1 else r.temp_f
               for i, (a, r, b) in enumerate(zip([rs[0], *rs], rs, [*rs[1:], rs[-1]]))]
        later = float("inf")
        for i in range(len(rs) - 1, -1, -1):
            # a probe in the air never read colder than its new level before the fall, one that was in the meat did
            if (rs[i].t - t_in > late and lvl[i] - later > START_AIR_F
                    and min(r.temp_f for r in rs[:i + 1] if r.t - t_in > late) > later):
                cut[pid] = rs[i].t
                break
            later = min(later, lvl[i])
    return [r for r in meat if r.probe_id not in cut or r.source == "manual" or r.t > cut[r.probe_id]]


def start_reading_f(meat: list[Reading], t_in: datetime, now: datetime, entered_f: float | None) -> float | None:
    """The meat's temperature as it went in, from the readings around put-in, or None to go by the entered one.

    `meat`: meat readings up to now, oldest first. A probe also transmits while it lies in room air, and one reading cannot
    show that (#529). But meat in the oven does not get colder, so each probe counts with its coldest level since put-in
    (the first reading near it: the coldest one itself is low by the noise), and one much warmer than the others is left
    out. The rest all read the meat, so the earliest of these readings is used. A typed-in reading was taken in the meat on
    purpose, so it counts from just before put-in.
    """
    probes: dict[str, list[tuple[float, float]]] = {}
    typed: list[tuple[float, float]] = []
    for r in meat:
        m = (r.t - t_in).total_seconds() / 60.0
        if -START_BEFORE_MIN <= m <= START_LATE_MIN:
            (typed if r.source == "manual" else probes.setdefault(r.probe_id, [])).append((m, r.temp_f))
    found = [(m, f) for m, f in typed if -START_NEAR_MIN <= m <= START_AFTER_MIN]
    end = (now - t_in).total_seconds() / 60.0
    found += [x for rs in probes.values() if (x := _probe_start(rs, end)) is not None]
    if found:
        limit = min(f for _, f in found) + START_AIR_F
        return min((x for x in found if x[1] <= limit), key=lambda x: x[0])[1]
    # Nothing from after put-in: the newest from before it. A probe that reads warmer than the entered temperature may be
    # in room air, so it does not count.
    limit = (38.0 if entered_f is None else entered_f) + START_AIR_F
    before = [x for x in typed if x[0] < 0] + [rs[-1] for rs in probes.values() if rs[-1][0] < 0 and rs[-1][1] <= limit]
    return max(before, key=lambda x: x[0])[1] if before else None


# A cut with a safe temperature also has to stay out of the oven for 3 min once it is there (USDA: 145 F, then a 3 min
# rest) before the app says that it is at the serving temperature.
SAFE_HOLD = timedelta(minutes=3)
OVEN_START_WARNS = ("warm", "off_target")   # the states of `oven.oven_check` that ask for something
PREHEAT_WITH_PULL_MIN = 15   # a Yes at the pull temp also marks the preheat when the oven is due within this long of the pull (#586)
SERVE_CLEAR_F = 1.0   # a probe that got to the serving temperature is there until it reads this much below it


def _check_as(m: ProbeMove) -> str:
    """The typed-in probe a hand check goes to: not the one that is in doubt."""
    return "manual-meat-2" if m.probe_id == "manual-meat-1" else "manual-meat-1"


def unsafe_pull_note(cut: str, pull_f: float) -> Note | None:
    """The warning for a chosen pull temperature that may never reach the cut's safe minimum, or None."""
    safe, fixed = safe_temp_f(cut), fixed_carryover_f(cut)
    if safe is None or fixed is None or pull_f + fixed >= safe:
        return None
    return Note(f"NOT SAFE: pulling at {pull_f:.0f} F may never reach {safe:.0f} F. "
                f"Raise the pull temp to at least {safe - fixed:.0f} F.", "unsafe-plan", "warn", unsafe=True)


def safety_of(cut: str, notes: list[Note], reached: bool = False) -> str | None:
    """`Prediction.safety`. "Not yet" goes with an unsafe note, so that the two can't disagree."""
    unsafe = any(n.unsafe for n in notes)   # for every cut, so that a note added as a plain string fails in any test
    if safe_temp_f(cut) is None:
        return None
    return "not_yet" if unsafe else "reached" if reached else "unknown"


def _came_back(after: list[Reading], m: ProbeMove, when: datetime) -> bool:
    """Did a slipped probe go back to its earlier spot, by the time its position was confirmed? `after`: its readings since
    the slip began. Yes if it then reads lower than at the top of the slip by half the jump or more. The earlier level
    itself is no test: the meat goes on heating during a long slip."""
    settled = next((r for r in after if r.t > when + SETTLE_FOR), after[-1])
    return max(r.temp_f for r in after if r.t <= when) - settled.temp_f >= (m.to_f - m.from_f) / 2


@dataclass
class _Forecast:
    """Everything derived from one fit, reused by the planner."""
    fit: FitResult
    air_c: np.ndarray
    sched: OvenSchedule
    now_step: float
    rho_pull: float


class CookEngine:
    def __init__(self, roast: Roast, plan: CookPlan):
        self.roast = roast
        self.plan = plan
        self.readings: list[Reading] = []
        self.events: list[PhaseEvent] = []
        self.base = default_params(roast, plan.convection)
        self.geom = roast_geometry(roast)
        self.fitter = Fitter(self.base, DT)
        self._warm: np.ndarray | None = None
        self._warm_key: tuple | None = None
        self._last_rec_sp: float | None = None
        self._last_rec_from_sp: float | None = None
        # when the cook typed the pull temperature during the roast: it was chosen for the oven as set then (else as it
        # went in). Saved in plan.json.
        self.pull_typed_at: datetime | None = None
        self._surely_late = False  # called behind before the forecast settled
        # what the last low-roast forecast said of the pull, so that a wobble does not flip the status; a restart forgets it
        self._was_due = self._well_past = False
        self._dial_note_on = False   # the oven note's hysteresis (oven.dial_note)
        self._peak_cache: tuple[tuple, tuple[str, float, np.ndarray], np.ndarray] | None = None  # (inputs, result, change in a stretched rest)
        # probe_id -> when the probe left this cook (moved to another one). Its readings stay in the
        # fit and the chart, but from then on the pull no longer waits for it or warns about it.
        self.released: dict[str, datetime] = {}
        # what the notes call a probe. A cook session sets its own, which knows the labels
        self.probe_name: Callable[[str], str] = typed_name

    # ------------------------------------------------------------------ inputs
    def add_reading(self, r: Reading) -> None:
        if r.t.tzinfo is None:
            raise ValueError("Reading.t must be timezone-aware")
        self.readings.append(r)
        if len(self.readings) > 1 and self.readings[-2].t > r.t:
            self.readings.sort(key=lambda x: x.t)

    def add_event(self, e: PhaseEvent) -> None:
        if e.t.tzinfo is None:
            raise ValueError("PhaseEvent.t must be timezone-aware")
        self.events.append(e)
        self.events.sort(key=lambda x: x.t)

    # ------------------------------------------------------------------ state
    def probe_moves(self, now: datetime | None = None) -> tuple[list[Reading], dict[str, ProbeMove]]:
        """`spikes.moved_probes` for this cook since the roast went in. Worked out from the readings each
        time, so it is the same after a resume or an undo. A probe whose position the cook confirmed is trusted
        again (#455). That is enough for the pull, never for the safe temperature: see `unchecked_moves`."""
        return moved_probes(self._readings_in_cook(now), self._confirmations(now))

    def _confirmations(self, now: datetime | None) -> list[tuple[datetime, str]]:
        t_in = self.t_in
        return [(t, pid) for t, pid in confirmations(self.events) if t_in is not None and t >= t_in and (now is None or t <= now)]

    def _pull_in_doubt(self, probe_id: str, now: datetime) -> bool:
        """Is this probe's newest reading no proof for the pull? It may have moved, or its position was confirmed and it
        has not yet read what the meat is there."""
        if probe_id in self.probe_moves(now)[1]:
            return True
        # a hand check that agreed needs no wait
        return (probe_id in self.unchecked_moves(now)[1]
                and still_settling(self._readings_in_cook(now), probe_id, self._confirmations(now)))

    def unchecked_moves(self, now: datetime | None = None) -> tuple[list[Reading], dict[str, ProbeMove]]:
        """The same for the safe temperature: only another thermometer clears a probe, a confirmed position does not."""
        return moved_probes(self._readings_in_cook(now))

    def confirmed_only(self, move: ProbeMove, now: datetime | None = None) -> bool:
        """Is this move, from `unchecked_moves`, of a probe whose position was confirmed and that has not jumped since?"""
        return move.probe_id not in self.probe_moves(now)[1]

    def first_jumps(self, now: datetime | None = None) -> dict[str, datetime]:
        """The last reading before each meat probe's first jump, as `probe_moves` finds it, also if a hand check has
        cleared it since. Readings after this may be from partway through the slip."""
        rs = self._readings_in_cook(now)
        # one probe at a time: only another line's hand check can clear a jump
        moves = [moved_probes(r for r in rs if r.probe_id == pid)[1] for pid in {r.probe_id for r in rs}]
        return {pid: m.began for found in moves for pid, m in found.items()}

    def one_spot(self, now: datetime | None = None) -> str:
        """For a cut with two spots whose safe temperature was reached, but not at both: was the other one left unchecked (#647)?

        "one": every meat reading since the roast went in is from one probe that shows no sign of a move. "maybe": a hand check, another
        probe or a probe that jumped, or dipped and climbed again (`spikes.dipped`), may have read the other spot; the app cannot tell.
        The Done screens say which. A probe moved to a colder spot that only falls looks like one taken out to carve: "one"."""
        meat = [r for r in self._readings_in_cook(now) if r.role == ProbeRole.MEAT]
        same = len({r.probe_id for r in meat}) == 1 and not self.first_jumps(now) and not dipped(meat)
        return "one" if same and (len(meat) == 1 or all(r.source != "manual" for r in meat)) else "maybe"

    def _readings_in_cook(self, now: datetime | None) -> list[Reading]:
        t_in = self.t_in
        return [] if t_in is None else [
            r for r in self.readings if r.t >= t_in and (now is None or r.t <= now)
            and not (r.probe_id in self.released and self.released[r.probe_id] <= r.t)]

    def phase_at(self, t: datetime) -> Phase:
        ph = Phase.SETUP
        for e in self.events:
            if e.t <= t and _note_kind(e) not in MARKERS:
                ph = e.phase
        return ph

    def _marks(self) -> list[PhaseEvent]:
        return [e for e in self.events if _note_kind(e) not in MARKERS]

    def phase_start(self, phase: Phase) -> datetime | None:
        """When the phase began: its first mark. The low roast, the pull and the first preheat keep their first
        mark: it is the real one, and callers use the preheat as the pull time when no pull was logged. The
        exception is the sear, which can be taken back and marked again (`_sear`)."""
        if phase == Phase.SEAR:
            return self._sear()[0]
        return next((e.t for e in self._marks() if e.phase == phase), None)

    def _sear(self) -> tuple[datetime | None, datetime | None]:
        """(when the sear began, when the roast came out of it for its final rest), None for what has not happened.

        The one rule for a preheat or rest mark after the sear, behind the forecast, the alerts and the debrief:
        * a preheat, or a rest marked early in the sear, takes the roast back out: the sear is still to come (#299);
        * a rest marked once SEAR_DONE_SHARE of the planned sear time is over is the final rest: the sear stands (#361).
        Once Done is marked the last sear stands, whatever was marked after it. A sear marked after a final rest is a
        new sear. Marks are compared by their place in the log, not their time, so a sear and a preheat marked for the
        same minute keep the order they were marked in."""
        marks = self._marks()
        done = any(e.phase == Phase.DONE for e in marks)
        last = max((i for i, e in enumerate(marks) if e.phase == Phase.SEAR), default=-1)
        enough = timedelta(minutes=SEAR_DONE_SHARE * self.plan.sear_min)
        sear = out = None
        for i, e in enumerate(marks):
            stands = done and i > last
            if e.phase == Phase.SEAR and (sear is None or out is not None):
                sear, out = e.t, None
            elif e.phase == Phase.SEAR_PREHEAT and not stands:
                sear = out = None
            elif e.phase == Phase.REST and sear is not None and out is None:
                if stands or e.t >= sear + enough:
                    out = e.t
                else:
                    sear = None
        return sear, out

    def final_rest(self, now: datetime) -> bool:
        """True while the roast is on its final rest, after the sear: no step is left but to carve."""
        out = self._sear()[1]
        return out is not None and out <= now and self.phase_at(now) == Phase.REST and planner.has_sear(self.plan)

    def latest_preheat(self) -> datetime | None:
        """The latest sear preheat mark, for the preheat timers: marking the preheat again restarts them (#299).
        `phase_start(SEAR_PREHEAT)` is still the first mark."""
        return next((e.t for e in reversed(self._marks()) if e.phase == Phase.SEAR_PREHEAT), None)

    @property
    def t_in(self) -> datetime | None:
        return self.phase_start(Phase.LOW_ROAST)

    def rest_rising(self, now: datetime) -> bool:
        """True while a roast that was pulled and not seared may still be rising in the rest: up to the
        end of the model's rest curve (planner.REST_CURVE_EXTRA_MIN past the rest). Marking a cook done early must
        not freeze its expected peak."""
        pull = self.phase_start(Phase.REST) or self.phase_start(Phase.SEAR_PREHEAT)
        sear = self.phase_start(Phase.SEAR)
        if pull is None or (sear is not None and sear <= now):
            return False
        return now < pull + timedelta(minutes=planner.rest_minutes(self.plan) + planner.REST_CURVE_EXTRA_MIN)

    def schedule(self, t_in: datetime) -> OvenSchedule:
        sps: list[tuple[datetime, float]] = []
        first = None
        for e in self.events:
            if e.phase == Phase.LOW_ROAST and e.oven_setpoint_f is not None:
                if e.t <= t_in:
                    first = e.oven_setpoint_f
                else:
                    sps.append((e.t, float(e.oven_setpoint_f)))
            # leaving the low roast ends the schedule we model
        sp0 = first if first is not None else self.plan.low_oven_f
        sps = [(t_in, float(sp0))] + sps
        doors = [e.t for e in self.events if _note_kind(e) == "door" and e.t > t_in]
        amb = [(r.t, r.temp_f) for r in self.readings if r.role == ProbeRole.AMBIENT and r.t >= t_in]
        return OvenSchedule(t_in=t_in, setpoints=sps, doors=doors, ambient=amb,
                            preheated=not self.plan.cold_start)

    def meat_probe_ids(self) -> list[str]:
        ids: list[str] = []
        for r in self.readings:
            if r.role == ProbeRole.MEAT and r.probe_id not in ids:
                ids.append(r.probe_id)
        return ids

    def _entry(self, typed: str) -> str:
        """Where to enter a hand check: "Meat 1", or "Meat 1 (manual)" when a radio probe is called Meat 1 too."""
        name = typed_name(typed)
        radio = [self.probe_name(p).casefold() for p in self.meat_probe_ids() if not p.startswith("manual-")]
        clash = any(n == name.casefold() or n.startswith(f"{name.casefold()} (") for n in radio)   # "Meat 1 (tp08s-1)": two of them
        return f"{name} (manual)" if clash else name

    # ------------------------------------------------------------------ predict
    def predict(self, now: datetime) -> Prediction:
        phase = self.phase_at(now)
        if phase != Phase.LOW_ROAST:
            self._was_due = self._well_past = False   # a pull that is undone starts from the reading
        if phase == Phase.SETUP:
            return self._predict_setup(now)
        if phase == Phase.LOW_ROAST:
            return self._predict_low(now)
        return self._predict_post(now, phase)

    # --- phase: setup (roast not in yet) ---------------------------------------
    def _predict_setup(self, now: datetime) -> Prediction:
        plan, roast = self.plan, self.roast
        meat = [r for r in self.readings if r.role == ProbeRole.MEAT and r.t <= now]
        start_f = meat[-1].temp_f if meat else roast.start_temp_f
        serve = planner.serve_target_f(plan, roast.cut)
        if serve is not None:
            plan.pull_temp_f = round(planner.prior_pull_temp_f(roast, plan, plan.low_oven_f, start_f), 1)
        q = planner.prior_cook_minutes(roast, plan, plan.low_oven_f, start_f)
        tgt = planner.target_pull_time(plan)
        # Too late for the planned put-in time: the range for a steered cook counts on going in by then.
        steered = tgt is not None and now + timedelta(minutes=planner.slow_side_minutes(q[1], q[2])) <= tgt
        lo, hi = planner.setup_range_minutes(roast, plan, plan.low_oven_f, q, steered, start_f)
        oven_state, oven_text = oven_check(plan, self.readings, now)
        notes = [Note(f"Not in the oven yet. Uncalibrated estimate at {plan.low_oven_f:.0f} F "
                      f"({planner.oven_start_text(plan)}): "
                      f"{_hm(q[1])} (80% range {_hm(lo)}-{_hm(hi)}{' if you follow the oven advice' if steered else ''}) from start temp "
                      f"{(start_f if start_f is not None else 38):.0f} F.", "setup-estimate"),
                 Note(oven_text, "oven-start", "warn" if oven_state in OVEN_START_WARNS else "info")]
        if serve is not None:
            notes.append(Note(f"Pull at {plan.pull_temp_f:.0f} F to serve at {serve:.0f} F. "
                              "The app updates this during the cook." + self._low_pull_text(), "serve-plan"))
        pull = now + timedelta(minutes=q[1])
        rec = None
        mvt = None
        status = Status.INSUFFICIENT_DATA
        if tgt is not None:
            pi = planner.put_in_time(roast, plan, plan.low_oven_f)
            if pi:
                put = pi["put_in_at"]
                mvt = (tgt - pull).total_seconds() / 60.0 + plan.buffer_min
                lead = (put - now).total_seconds() / 60.0
                if lead >= 0:
                    action = (f"Put the roast in the cold oven and turn it on to {plan.low_oven_f:.0f} F at {clock(put)}"
                              if plan.cold_start else
                              f"Put the roast in at {clock(put)} at {plan.low_oven_f:.0f} F (preheated)")
                    reason = f"Planned to pull by {clock(tgt)}."
                    rec = planner.Recommendation(plan.low_oven_f, action, reason)
                else:
                    # The colder of the reading and the planned start temp: a probe still in room air reads warm, and
                    # would make a late cook look on time.
                    planned_f = roast.start_temp_f if roast.start_temp_f is not None else 38.0
                    o = planner.oven_for_start(roast, plan, now, planned_f if start_f is None else min(start_f, planned_f))
                    # the forecast shown does count the warmer reading, so say why this can differ from it
                    basis = (f", counting from the planned {planned_f:.0f} F start,"
                             if start_f is not None and start_f > planned_f else "")
                    if o and not o["late"]:
                        used = round(o["buffer_used_min"])
                        action = (f"Put the roast in the cold oven now and turn it on to {o['oven_f']:.0f} F"
                                  if plan.cold_start else f"Put the roast in now at {o['oven_f']:.0f} F (preheated)")
                        warning = ""
                        if o["no_margin"]:
                            # in the action too: a page that dismissed the calm advice shows it again when that changes
                            action += ": almost no margin left"
                            warning = f"50/50 chance of a late dinner at {o['oven_f']:.0f} F. "
                        rec = planner.Recommendation(
                            o["oven_f"], action,
                            f"{warning}It is past the planned put-in time ({clock(put)}), but the most likely "
                            f"time{basis} still makes dinner if it goes in by {clock(o['latest_start'])}."
                            + (f" Going in now uses {used} min of your {plan.buffer_min:.0f} min buffer." if used else ""))
                    elif o:
                        late = "" if o["feasible"] else ". Expect a late dinner."
                        action = (f"Put the roast in the cold oven now and turn it on to {o['oven_f']:.0f} F" if plan.cold_start else
                                  f"Put the roast in now at {o['oven_f']:.0f} F")
                        rec = planner.Recommendation(
                            o["oven_f"], action + late,
                            f"At {plan.low_oven_f:.0f} F it most likely had to go in by {clock(o['latest_start'])} to make "
                            f"dinner{basis.rstrip(',')}.",
                            planner.gray_band_note(plan.low_oven_f, o["oven_f"])
                            if o["oven_f"] > plan.low_oven_f and planner.shows_gray_band(plan, self.roast.cut) else "")
        if rec is not None:
            rec = planner.with_uneven_note(rec, plan.low_oven_f, roast.cut)
        return Prediction(
            computed_at=now, status=status, pull_time=pull,
            pull_time_lo=now + timedelta(minutes=lo), pull_time_hi=now + timedelta(minutes=hi),
            dinner_ready_time=planner.dinner_ready_from_pull(plan, pull),
            minutes_vs_target=mvt, recommendation=rec, core_forecast=[],
            profile=[(d, float(start_f if start_f is not None else 38.0)) for d in np.linspace(0, 1, 11).round(2).tolist()],
            fitted_params={"phase": Phase.SETUP.value, "geometry": self.geom.describe()}, notes=notes,
            safety=safety_of(roast.cut, notes))

    # --- phase: low roast ------------------------------------------------------
    def _without_slips(self, readings: list[Reading], now: datetime) -> list[Reading]:
        """These readings as the forecast uses them: without a probe's readings from the start of a slip up to the
        confirmation of its position (#466). They were taken in the wrong spot. The chart, the log and the safe
        temperature still use them. A slip that is not confirmed, or that a hand check cleared, leaves nothing out.
        Nor does one that the probe did not come back from: those readings are from where it is now, and without
        them the forecast would go by the old spot.

        The `SETTLE_FOR` after the confirmation is always left out, as a tip put back cold reads far too low at first.
        Typed-in readings then do count: they are taken once the thermometer is steady, and the next may be far off."""
        confirmed = self._confirmations(now)
        if not confirmed:
            return readings
        slips: list[tuple[ProbeMove, datetime]] = []
        cook = self._readings_in_cook(now)
        moved_probes(cook, confirmed, slips)
        out: list[tuple[str, datetime, datetime]] = []   # probe, after, up to and including
        for m, when in slips:
            rs = [r for r in cook if r.role == ProbeRole.MEAT and r.probe_id == m.probe_id and r.t > m.began]
            out.append((m.probe_id, m.began if _came_back(rs, m, when) else when, when))

        def left_out(r: Reading) -> bool:
            settle = timedelta(0) if r.source == "manual" else SETTLE_FOR
            return any(r.probe_id == pid and after < r.t <= when + settle for pid, after, when in out)

        return [r for r in readings if not left_out(r)]

    def _build(self, now: datetime) -> _Forecast:
        t_in = self.t_in
        assert t_in is not None
        sched = self.schedule(t_in)
        now_step = max(0.0, (now - t_in).total_seconds() / DT)
        steps = int(np.ceil(now_step)) + HORIZON_MIN
        air_f, off = air_series(sched, steps, DT)
        self._oven_offset = off
        air_c = f2c(air_f)
        ids = self.meat_probe_ids()
        meat = drop_air_readings([r for r in self.readings if r.role == ProbeRole.MEAT and r.t <= now], t_in)
        # start temp prior: a meat reading taken around the time it went in
        t0m, t0s = t0_prior(self.roast.start_temp_f, start_reading_f(meat, t_in, now, self.roast.start_temp_f))
        fitted = self._without_slips(meat, now)
        ts, ys, used = [], [], []
        for pid in ids:
            rs = [r for r in fitted if r.probe_id == pid and r.t >= t_in]
            if not rs:
                continue
            t = np.array([(r.t - t_in).total_seconds() for r in rs])
            y = f2c(np.array([r.temp_f for r in rs]))
            t, y = bin_readings(t, y)
            ts.append(t)
            ys.append(y)
            used.append(pid)
        obs = Obs(used, ts, ys)
        key = tuple(used)
        warm = self._warm if self._warm_key == key else None
        # a few manual ambient readings catch random points of the thermostat cycle, so the
        # offset they give is only trusted as more of them come in
        n_amb = len(sched.ambient)
        oven_sd = (max(PRIOR_SD_OVEN_AMB_C, PRIOR_SD_OVEN_C / np.sqrt(n_amb)) if n_amb else PRIOR_SD_OVEN_C)
        fit = self.fitter.fit(obs, air_c, t0m, t0s, warm=warm, oven_sd_c=oven_sd)
        self._warm, self._warm_key = fit.theta.copy(), key
        rho = fit.rho()
        rho_pull = float(rho.min()) if len(rho) else 0.0
        return _Forecast(fit, air_c, sched, now_step, rho_pull)

    def _simulate(self, fc: _Forecast, theta: np.ndarray, air_c: np.ndarray | None = None):
        p = fc.fit.params(self.base, theta)
        air = fc.air_c if air_c is None else air_c
        return p, simulate(p, theta[2], air + theta[3], DT)

    def _crossing(self, p, fld: np.ndarray, rho: float, now_step: float) -> tuple[float | None, float]:
        """(minutes after now when the spot at rho can be pulled, pull temp F), searching from now."""
        tc, pull_f = planner.pull_step(p, fld, rho, self.plan, self.roast.cut, int(np.floor(now_step)))
        return None if tc is None else max(0.0, (tc - now_step) * DT / 60.0), pull_f

    def _low_pull_text(self) -> str:
        """For a serving temperature whose pull is below what a typed pull temp may be: when it is safe to eat."""
        note = planner.low_pull_note(self.roast.cut, self.plan.pull_temp_f)
        return " " + note if note else ""

    def _derived_pull_f(self, fc: _Forecast, p, fld: np.ndarray, at_crossing_f: float,
                        coolest: Reading | None) -> float:
        """The pull temp for a serving temperature: the one at the forecast pull, until the coolest probe gets
        there. From then on it is the one for a pull right now, at that probe's own spot."""
        if coolest is None:
            return round(at_crossing_f, 1)
        i = int(min(len(fld) - 1, round(fc.now_step)))
        rho = dict(zip(fc.fit.probe_ids, fc.fit.rho())).get(coolest.probe_id, fc.rho_pull)
        now_f = round(float(planner.pull_temps_f(p, fld[i:i + 1], float(rho), self.plan, self.roast.cut)[0]), 1)
        return now_f if coolest.temp_f >= min(now_f, at_crossing_f) else round(at_crossing_f, 1)

    def _pull_too_low(self, fc: _Forecast, p, fld: np.ndarray, coolest: Reading | None) -> bool:
        """Has the oven been turned down since the pull temperature was chosen, so far that the roast would be served
        PULL_SHORT_F cooler than that pull meant? Compares the rise after the pull with the one had the oven been left."""
        plan, cut, s = self.plan, self.roast.cut, fc.sched
        chosen = max(s.t_in, self.pull_typed_at or s.t_in)
        was = s.setpoint_at(chosen)
        if plan.serve_temp_f is not None or serve_rise_share(cut) is None or s.setpoints[-1][1] > was - planner.MIN_CHANGE_F:
            return False
        n = len(fc.air_c)
        left = replace(s, setpoints=[x for x in s.setpoints if x[0] <= chosen])
        air_c = fc.air_c + (nominal_air(left, n, DT, walls=True) - nominal_air(s, n, DT, walls=True)) * 5 / 9
        _, left_fld = self._simulate(fc, fc.fit.theta, air_c)
        step, _ = planner.pull_step(p, left_fld, fc.rho_pull, plan, cut)
        if step is None:
            return False
        now_step, _ = planner.pull_step(p, fld, fc.rho_pull, plan, cut, int(fc.now_step))
        if now_step is None:
            return False

        def rise_f(field: np.ndarray, at: float) -> float:
            _, rise = planner.serve_rises_f(p, field[int(at):int(at) + 1], fc.rho_pull, plan)
            return float(planner.counted_rise_f(cut, rise[0]))
        past_f = max(0.0, coolest.temp_f - plan.pull_temp_f) if coolest else 0.0
        return rise_f(left_fld, step) - rise_f(fld, now_step) - past_f >= PULL_SHORT_F

    def _outcome_fn(self, fc: _Forecast, now: datetime, median_shift_min: float):
        cache: dict[float, planner.SetpointOutcome] = {}

        def outcome(sp: float) -> planner.SetpointOutcome:
            sp = float(sp)
            if sp in cache:
                return cache[sp]
            sched = fc.sched.with_future_setpoint(now, sp)
            air_f, _ = air_series(sched, len(fc.air_c), DT)
            p, fld = self._simulate(fc, fc.fit.theta, f2c(air_f))
            m, _ = self._crossing(p, fld, fc.rho_pull, fc.now_step)
            if m is None:
                o = planner.SetpointOutcome(sp, None, 0.0)
            else:
                m2 = max(0.0, m + median_shift_min)
                end = int(min(len(fld) - 1, np.ceil(fc.now_step + m * 60 / DT)))
                peak = fld[: end + 1].max(axis=0)
                o = planner.SetpointOutcome(sp, now + timedelta(minutes=m2), gray_band_in(peak, p.radius_m, planner.GRAY_BAND_THRESHOLD_F))
            cache[sp] = o
            return o
        return outcome

    def _predict_low(self, now: datetime) -> Prediction:
        plan = self.plan
        fc = self._build(now)
        fit = fc.fit
        notes: list[Note] = []
        t_in = self.t_in
        elapsed_min = (now - t_in).total_seconds() / 60.0

        # ensemble
        thetas = fit.samples(ENSEMBLE)
        cross = []
        map_fld = map_p = None
        for i, th in enumerate(thetas):
            p, fld = self._simulate(fc, th)
            rho_i = float(np.clip(th[NFIX:], 0, 0.75).min()) if len(th) > NFIX else 0.0
            m, pull_f = self._crossing(p, fld, rho_i, fc.now_step)
            cross.append(np.nan if m is None else m)
            if i == 0:
                map_fld, map_p, map_pull_f = fld, p, pull_f
        cross = np.array(cross)
        horizon = HORIZON_MIN
        never = np.isnan(cross)
        cross = np.where(never, horizon, cross)
        map_min = cross[0]
        med0 = float(np.median(cross))
        rng = np.random.default_rng(11)
        jitter = rng.standard_normal((len(cross), 5)) * structural_sd_min(med0)
        allc = np.maximum(0.0, (cross[:, None] + jitter).ravel())
        p10, p50, p90 = np.percentile(allc, [10, 50, 90])
        median_shift = p50 - map_min

        # observed: already at pull temp?
        meat_now = [r for r in self.readings if r.role == ProbeRole.MEAT and r.t <= now and r.t >= t_in]
        latest = self._latest_meat(meat_now, now)
        newest = max(latest.values(), key=lambda r: r.t, default=None)
        fresh = any(now - r.t <= _max_age(r) for r in latest.values())
        latest, silent = self._split_silent(latest)
        pull_now = in_doubt = False
        serve = planner.serve_target_f(plan, self.roast.cut)
        coolest = min(latest.values(), key=lambda r: r.temp_f, default=None)
        if serve is not None:
            plan.pull_temp_f = self._derived_pull_f(fc, map_p, map_fld, map_pull_f, coolest)
        if latest:
            if coolest.temp_f >= plan.pull_temp_f:
                pull_now = True
                p10 = p50 = p90 = 0.0
                # the alarm still sounds for a probe that may have moved: a missed real one is bad too
                in_doubt = self._pull_in_doubt(coolest.probe_id, now)
                # numbers stay out: the page shows the reading and the pull temperature beside this
                notes.append(Note("CHECK NOW: pull temperature reached, but probe move suspected.", "pull-doubt", "alarm") if in_doubt else
                             Note("PULL NOW: pull temperature reached.", "pull-now", "alarm"))
        # past due by the model: a forecast can only say "now" from here on, so say that it is overdue (#195)
        s_pull = temp_at(map_fld, fc.rho_pull)
        i_now = int(min(len(map_fld) - 1, round(fc.now_step)))
        est_f = float(c2f(float(s_pull[i_now])))
        check_now = est_f >= plan.pull_temp_f and not pull_now and not fresh
        if check_now:
            p10 = p50 = 0.0
            step = first_crossing(np.arange(i_now + 1.0), s_pull[:i_now + 1], f2c(plan.pull_temp_f))
            since = t_in + timedelta(seconds=step * DT)
            notes.append(Note("CHECK NOW: pull temperature reached, by estimate only.", "pull-estimate", "alarm"))
        notes.extend(self._silent_notes(silent, now, pull_now))
        if not pull_now and not check_now and latest and NOWCAST_W > 0:
            fitted = self._without_slips(meat_now, now)
            shift = self._nowcast_shift(fitted, coolest, now, float(p50))
            shift += self._near_shift(fitted, coolest, now, max(0.0, float(p50) + shift))
            p10, p50, p90 = (max(0.0, float(x) + shift) for x in (p10, p50, p90))
        if never.mean() > 0.5 and not pull_now:
            notes.append(Note("Check that oven is on and hot enough. Forecast never reaches pull temperature.", "never-reaches-pull", "warn"))

        pull = now + timedelta(minutes=float(p50))
        lo = now + timedelta(minutes=float(p10))
        hi = now + timedelta(minutes=float(p90))
        n_bins = fit.n_points
        enough = n_bins >= 2 and elapsed_min >= 20 and len(meat_now) >= 2
        start_f = float(c2f(float(fit.theta[2])))
        settle_f = start_f + SETTLED_RISE * (plan.pull_temp_f - start_f)
        settled = enough and (pull_now or (coolest is not None and coolest.temp_f >= settle_f))
        tgt = planner.target_pull_time(plan)
        mvt = ((tgt - pull).total_seconds() / 60.0 + plan.buffer_min) if tgt else None   # of dinner, not of the plan (#262)
        # too early to trust the middle of the forecast, but even its early end misses the target: by the
        # on-track band to make the call, then by anything at all to keep it, so it does not come and go
        self._surely_late = (enough and not settled and tgt is not None and lo > tgt + timedelta(
            minutes=0.0 if self._surely_late else planner.status_tolerance_min(float(p10))))
        can_advise = settled or self._surely_late
        status = planner.classify(mvt, float(p50), can_advise, plan.buffer_min)

        pull_due = None
        well_past = False
        if pull_now or check_now:
            read = coolest if pull_now else newest
            # an old reading, typed in or from a probe that died: the meat has gone on heating since
            guess = not pull_now or now - read.t > STALE_AFTER
            # a probe that may have moved says nothing certain about the meat: only the model does (#194)
            meat_f = est_f if not pull_now or in_doubt else max(est_f, read.temp_f) if guess else read.temp_f
            past_f = meat_f - plan.pull_temp_f
            well_past = past_f >= WELL_PAST_F - (PAST_CLEAR_F if self._well_past else 0.0)
            pull_due = {"reading": pull_now, "estimated": guess, "doubt": in_doubt, "past_f": round(past_f, 1), "estimate_f": round(est_f, 1),
                        "read_f": None if read is None else round(read.temp_f, 1),
                        "read_min": None if read is None else round((now - read.t).total_seconds() / 60.0, 1),
                        "unread_min": round((now - (t_in if read is None else read.t)).total_seconds() / 60.0, 1),
                        "read_at": None if read is None else read.t.isoformat(),
                        "since": since.isoformat() if check_now else None, "well_past": well_past}
            if well_past:   # late for the roast, whatever dinner says; and not by any number of dinner minutes
                status, mvt = Status.BEHIND, None
            elif in_doubt:   # neither "past it" nor "on track": it is not known until the probe is checked
                status, mvt = Status.INSUFFICIENT_DATA, None
            self._was_due = not in_doubt
        else:
            self._was_due = self._was_due and coolest is not None and coolest.temp_f >= plan.pull_temp_f - PAST_CLEAR_F
        self._well_past = well_past
        # the roast is ready now: no time in hand, however late dinner is
        if self._was_due and status in (Status.AHEAD, Status.ON_TRACK) and mvt is not None and mvt > 0:
            status, mvt = Status.ON_TRACK, None

        # recommendation
        current_sp = fc.sched.setpoint_at(now)
        if self._last_rec_from_sp is not None and current_sp != self._last_rec_from_sp:
            self._last_rec_sp = None  # user changed the oven: start fresh
        outcome = self._outcome_fn(fc, now, median_shift)
        rec = None if pull_now or check_now else planner.recommend(
            plan, now, current_sp, pull, float(p50), outcome, self._last_rec_sp, can_advise, cut=self.roast.cut,
            pull_due=est_f >= plan.pull_temp_f or p50 < 1.0)
        if rec is not None and rec.oven_setpoint_f != current_sp:
            self._last_rec_sp, self._last_rec_from_sp = rec.oven_setpoint_f, current_sp
            rec = planner.with_uneven_note(rec, current_sp, self.roast.cut)
        elif rec is not None:
            self._last_rec_sp = None
        # forecast curve & profile (MAP)
        end_step = int(min(len(map_fld) - 1, np.ceil(fc.now_step + (map_min + 20) * 60 / DT)))
        core = []
        for i in range(i_now, end_step + 1, 5):
            core.append((t_in + timedelta(seconds=i * DT), round(float(c2f(float(s_pull[i]))), 1)))
        profile = depth_profile(map_fld[i_now])

        # carryover from the MAP state at pull
        i_pull = int(min(len(map_fld) - 1, round(fc.now_step + map_min * 60 / DT)))
        rest_min = plan.rest_min if serve is None else planner.rest_minutes(plan)
        co, co_peak, _ = planner.carryover_f(map_p, map_fld[i_pull], fc.rho_pull, rest_min,
                                                uncovered=plan.rest_uncovered)
        fixed = fixed_carryover_f(self.roast.cut)
        if serve is not None:
            _, rise = planner.serve_rises_f(map_p, map_fld[i_pull:i_pull + 1], fc.rho_pull, plan)
            counted = float(planner.counted_rise_f(self.roast.cut, rise[0]))
            held = (plan.pull_temp_f <= planner.min_pull_f(self.roast.cut)
                    and plan.pull_temp_f + counted > serve + 0.5)
            if not held:
                counted = serve - plan.pull_temp_f
            text = (f"Pull at {plan.pull_temp_f:.0f} F to serve at {serve:.0f} F: counts on "
                    f"+{counted:.0f} F in the {rest_min:.0f} min rest{' and the sear' if planner.has_sear(plan) else ''}.")
            if held:
                text += f" The pull is never set below {plan.pull_temp_f:.0f} F, so it may be served hotter."
            if fixed is not None:
                text += " Go by the probe."
            notes.append(Note(text + self._low_pull_text(), "serve-plan", "warn" if held else "info"))
            co = counted
        elif fixed is None:   # the peak: by the end of a long rest a small roast can be cooler than at the pull
            notes.append(Note(f"Expected rise in the rest: {co_peak:.0f} F.", "expected-rise"))
        else:
            co = fixed
            notes.append(Note(f"Expected rise in the rest: {co:.0f} F.", "expected-rise"))
        safe = safe_temp_f(self.roast.cut)
        if serve is not None:  # its pull is below this check's limit by design: at least Cut.serve_min_pull_f
            if safe is not None and serve < safe:   # refused when entered (limits.check_serve_temp)
                notes.append(Note(f"NOT SAFE: serving at {serve:.0f} F. It must reach {safe:.0f} F.", "unsafe-plan", "warn", unsafe=True))
        elif unsafe := unsafe_pull_note(self.roast.cut, plan.pull_temp_f):
            notes.append(unsafe)

        if self._pull_too_low(fc, map_p, map_fld, None if in_doubt else coolest):
            notes.append(Note("Check pull temperature or set a serving temperature. Roast rises less after a cooler oven.", "pull-too-low", "warn"))

        # probe sanity
        notes.extend(self._probe_notes(latest, fit))
        if not enough:
            notes.append(Note("Early forecast.", "early-forecast"))
        elif self._surely_late:
            misses = lo > tgt + timedelta(minutes=plan.buffer_min)
            notes.append(Note("Still learning how fast this roast heats, but even the early end of the estimate "
                              + ("misses the dinner target." if misses else f"cuts into your {plan.buffer_min:.0f} min buffer."), "surely-late"))
        elif not settled:
            notes.append(Note(f"Early forecast until coolest meat probe reads {settle_f:.0f} F.", "early-forecast"))
        if fit.chi2_red > 6 and fit.n_points >= 4:
            notes.append(Note("Check meat probes and log any oven change. Readings do not match the forecast.", "readings-mismatch", "warn"))
        if self.base.h and np.exp(fit.theta[1]) > 2.2:
            notes.append(Note("Check oven and meat probe. Roast is heating faster than expected.", "heating-fast", "warn"))
        off = getattr(self, "_oven_offset", 0.0)
        dial, self._dial_note_on = dial_note(fc.sched, now, self._dial_note_on)   # from the probe alone, not oven_offset_f
        if dial and not (pull_now or check_now):   # nothing to say about the oven once the roast is due out
            notes.append(Note(dial, "oven-offset", "warn"))

        fp = {
            "phase": Phase.LOW_ROAST.value,
            "elapsed_min": round(elapsed_min, 1),
            "radius_mult": round(float(np.exp(fit.theta[0])), 3),
            "effective_radius_in": round(map_p.radius_m / IN, 2),
            "h_w_m2k": round(map_p.h, 1),
            "start_temp_f": round(float(c2f(float(fit.theta[2]))), 1),
            "probe_depth_frac": {pid: round(float(1 - r), 2) for pid, r in zip(fit.probe_ids, fit.rho())},
            "pull_probe_rho": round(fc.rho_pull, 2),
            "n_points": fit.n_points,
            "chi2_red": round(fit.chi2_red, 2),
            "oven_offset_f": round(off + float(fit.theta[3]) * 9 / 5, 1),
            "oven_setpoint_f": current_sp,
            "carryover_f": round(co, 1),
            # nothing to add the rise to without a meat probe, or if the model never gets to pull temp;
            # no peak for a rule-of-thumb carryover either: it is not a prediction (see _carryover_peak)
            "peak_temp_f": (round(max(plan.pull_temp_f, coolest.temp_f) + co_peak, 1)
                            if latest and not never[0] and fixed is None else None),
            "target_pull_time": tgt.isoformat() if tgt else None,
            "pull_due": pull_due,
            "coolest_f": None if coolest is None else round(coolest.temp_f, 1),
            "geometry": self.geom.describe(),
        }
        return Prediction(computed_at=now, status=status, pull_time=pull, pull_time_lo=lo, pull_time_hi=hi,
                          dinner_ready_time=planner.dinner_ready_from_pull(plan, pull),
                          minutes_vs_target=None if mvt is None else round(mvt, 1),
                          recommendation=rec, core_forecast=core, profile=profile,
                          fitted_params=fp, notes=notes, safety=safety_of(self.roast.cut, notes))

    def _nowcast_shift(self, meat_now: list[Reading], coolest: Reading, now: datetime, p50: float) -> float:
        """Near the end, blend in a local linear extrapolation of the coolest probe.

        The physics fit tends to run slightly late in the last stretch, a straight-line
        extrapolation slightly early (heating decelerates); a partial blend cancels most of
        both. Weight ramps from 0 at NOWCAST_GAP_F below pull to NOWCAST_W at pull.
        """
        pull_f = self.plan.pull_temp_f
        rs = [r for r in meat_now if r.probe_id == coolest.probe_id and r.t >= now - timedelta(minutes=50)]
        if len(rs) < 3 or (rs[-1].t - rs[0].t).total_seconds() < 20 * 60:
            return 0.0
        x = np.array([(r.t - now).total_seconds() / 60 for r in rs])
        y = np.array([r.temp_f for r in rs])
        slope, icpt = np.polyfit(x, y, 1)
        if slope <= 0.05:
            return 0.0
        t_lin = max(0.0, (pull_f - icpt) / slope)
        gap = pull_f - coolest.temp_f
        w = NOWCAST_W * float(np.clip(1 - gap / NOWCAST_GAP_F, 0.0, 1.0))
        return w * (t_lin - p50)

    def _near_shift(self, meat_now: list[Reading], coolest: Reading, now: datetime, p50: float) -> float:
        """In the last minutes, move the forecast to when the coolest probe itself reaches the pull temperature.

        The model's core can be a degree or more off the probe, which is minutes on the clock, and the alarm waits for
        the probe. Without enough recent readings (typed-in cooks), or from a probe that may have moved, no change.
        """
        for window in NEAR_WINDOWS_MIN:
            rs = [r for r in meat_now if r.probe_id == coolest.probe_id and r.t >= now - timedelta(minutes=window)]
            if len(rs) < 5 or (rs[-1].t - rs[0].t).total_seconds() < window * 60 / 2:
                continue   # a radio gap: a longer window still has the line
            slope, icpt = np.polyfit([(r.t - now).total_seconds() / 60 for r in rs], [r.temp_f for r in rs], 1)
            if slope * window >= NEAR_RISE_F:
                # the alarm waits for the next reading after that, on average half the time between two
                wait = float(np.median(np.diff([r.t.timestamp() for r in rs]))) / 60 / 2
                left = max(0.0, float((self.plan.pull_temp_f - icpt) / slope) + wait)
                # the sooner of the two starts it: either one alone can be late, and then it would never take over
                w = float(np.clip((NEAR_START_MIN - min(p50, left)) / (NEAR_START_MIN - NEAR_FULL_MIN), 0.0, 1.0))
                return 0.0 if w == 0.0 or self._pull_in_doubt(coolest.probe_id, now) else w * (left - p50)
        return 0.0

    def _latest_meat(self, meat_now: list[Reading], now: datetime) -> dict[str, Reading]:
        """The newest reading of each meat probe that has not been released."""
        latest: dict[str, Reading] = {}
        for r in meat_now:
            if not (r.probe_id in self.released and self.released[r.probe_id] <= now):
                latest[r.probe_id] = r
        return latest

    def pull_reached(self, now: datetime) -> bool:
        """Has the coolest meat probe reached the pull temperature in the low roast? The test `predict` uses, without a forecast."""
        if self.phase_at(now) != Phase.LOW_ROAST:
            return False
        latest, _ = self._split_silent(self._latest_meat(
            [r for r in self._readings_in_cook(now) if r.role == ProbeRole.MEAT], now))
        return bool(latest) and min(r.temp_f for r in latest.values()) >= self.plan.pull_temp_f

    @staticmethod
    def _split_silent(latest: dict[str, Reading]) -> tuple[dict[str, Reading], list[Reading]]:
        """(the readings that decide the pull, the ones too old to).

        An old reading is lower than the meat is now, so as "the coolest probe" it would hold back
        PULL NOW for good. Age counts from the newest meat reading, not from now: typed-in cooks have
        long gaps, and when every probe goes silent their last readings must still count, or the alarm
        would stop just then. A hand check of a colder spot isn't repeated every few seconds like a radio
        reading, so it counts for longer.
        """
        newest = max((r.t for r in latest.values()), default=None)
        fresh = {pid: r for pid, r in latest.items() if newest - r.t <= _max_age(r)}
        return fresh, [r for pid, r in latest.items() if pid not in fresh]

    def _silent_notes(self, silent: list[Reading], now: datetime, pull_now: bool) -> list[Note]:
        """Name the probes the pull no longer waits for. A typed-in reading is a single check and not
        expected to repeat, so it is only mentioned when it could have held back the pull."""
        return [Note(f"Check the meat at {self.probe_name(r.probe_id)} with a thermometer and enter reading. "
                     f"No reading for {(now - r.t).total_seconds() / 60:.0f} min.", "silent-probe", "warn")
                for r in silent if r.source != "manual" or (pull_now and r.temp_f < self.plan.pull_temp_f)]

    def _probe_notes(self, latest: dict[str, Reading], fit: FitResult) -> list[Note]:
        notes = []
        if len(latest) >= 2:
            items = sorted(latest.values(), key=lambda r: r.temp_f)
            cool, hot = items[0], items[-1]
            if abs((hot.t - cool.t).total_seconds()) <= 20 * 60 and hot.temp_f - cool.temp_f > DISAGREE_F:
                cool_name, hot_name = self.probe_name(cool.probe_id), self.probe_name(hot.probe_id)
                if two_spots(self.roast.cut):
                    return [Note(f"{first_word(cool_name, cool.probe_id)} is the slower spot ({cool.temp_f:.0f} F, {hot_name} "
                                 f"{hot.temp_f:.0f} F): the pull waits for it.", "slower-spot")]
                notes.append(Note(f"Check that {hot_name} is in center. It reads {hot.temp_f - cool.temp_f:.0f} F hotter than "
                                  f"{cool_name}.", "probes-disagree", "warn"))
        return notes

    # --- phases after the low roast ---------------------------------------------
    def sear_oven(self, now: datetime) -> tuple[str, float | None, float]:
        """("hot" | "low" | "unknown", last oven probe reading, sear temperature) since the preheat was marked,
        or since the pull if it was not, or if the oven was already hot at the mark: marking it must not make a
        hot oven look cold. The one check behind the forecast, the notes and alerts.step_alerts.
        The sear temperature is the set point logged with the preheat, else the plan's."""
        target = next((e.oven_setpoint_f for e in reversed(self.events) if e.phase == Phase.SEAR_PREHEAT and e.t <= now
                       and e.oven_setpoint_f is not None), self.plan.sear_oven_f)
        pre, pull = self.phase_start(Phase.SEAR_PREHEAT), self.phase_start(Phase.REST)
        since = pre or pull
        if since is None:
            return "unknown", None, target
        if pre and pull and pull < pre and sear_oven_state(self.readings, pull, target, pre)[0] == "hot":
            since = pull
        return *sear_oven_state(self.readings, since, target, now), target

    def rest_end(self, pull: datetime, assume_pulled: bool = False) -> datetime:
        """When the rest ends: the one answer behind the notes, the alerts, the pages and the schedule (#398).

        The planned rest. When dinner is later than that rest, the sear preheat and the sear need, the rest is stretched so that the sear
        ends at dinner, up to planner.MAX_STRETCHED_REST_MIN after the pull. It is never shorter than planned, so with no
        dinner time, or on a late cook, nothing changes. Nor does it for a cook with no sear or one that is done, or before a
        pull is logged: the forecast then counts the planned rest (planner.dinner_ready_from_pull).
        `assume_pulled`: the answer for a pull that is about to be logged at `pull`, for the question at the pull temp.
        """
        plan = self.plan
        planned = pull + timedelta(minutes=plan.rest_min)
        logged = self.phase_start(Phase.REST) or self.phase_start(Phase.SEAR_PREHEAT)
        if plan.dinner_time is None or (logged is None and not assume_pulled) or not planner.has_sear(plan) or self.phase_start(Phase.DONE):
            return planned
        limit = pull + timedelta(minutes=planner.MAX_STRETCHED_REST_MIN)
        if plan.dinner_time <= pull + timedelta(minutes=planner.post_pull_minutes(plan)):   # a preheat can outlast the rest
            return planned
        return max(planned, min(plan.dinner_time - timedelta(minutes=plan.sear_min), limit))

    def heated_at(self, pull: datetime) -> datetime | None:
        """When the rest and the planned preheat are both over, or None with no preheat marked. With no oven reading the
        roast goes in then. Marking the preheat again restarts its timer (#299)."""
        pre = self.latest_preheat()
        return None if pre is None else max(self.rest_end(pull), pre + timedelta(minutes=self.plan.sear_preheat_min))

    def sear_end(self) -> datetime | None:
        """The planned end of the marked sear. Dinner moves with the clock once the sear runs over (#387), this does not."""
        sear = self.phase_start(Phase.SEAR)
        return None if sear is None else sear + timedelta(minutes=self.plan.sear_min)

    def heat_oven_at(self, pull: datetime) -> datetime | None:
        """When to heat the oven in a rest that is stretched for a later dinner, or None in a planned rest: the oven can
        then be heated from the pull on."""
        end = self.rest_end(pull)
        if end <= pull + timedelta(minutes=self.plan.rest_min):
            return None
        return max(pull, end - timedelta(minutes=self.plan.sear_preheat_min))

    def pull_next(self, pull: datetime, roasting: tuple[str, ...] = ()) -> dict[str, str | float | bool | None]:
        """What a Yes at the question at the pull temp starts, for a pull logged at `pull` (#586).

        The rest, and for a cook with a sear the sear oven too, but only when it is due soon: the oven is due at the
        end of the rest less the planned preheat (the same time as the "preheat" alert, and `heat_oven_at` in a rest
        stretched for dinner), and `PREHEAT_WITH_PULL_MIN` after the pull is soon. Later, Yes starts only the rest and
        the question says when to heat the oven. `roasting`: other roasts that may be in that oven.
        `preheat` is whether Yes marks the preheat, `heat_at` when to heat the oven when it does not, as local ISO text.
        """
        plan = self.plan
        planned = pull + timedelta(minutes=plan.rest_min)
        if not planner.has_sear(plan):
            return {"ask": pull_ask(f"{plan.rest_min:.0f} min", None, False, None), "rest_min": plan.rest_min,
                    "preheat_f": None, "preheat": False, "heat_at": None}
        end = self.rest_end(pull, assume_pulled=True)
        heat_at = max(pull, end - timedelta(minutes=plan.sear_preheat_min))
        now_ = heat_at - pull <= timedelta(minutes=PREHEAT_WITH_PULL_MIN)
        rest = f"until {clock(end)}" if end > planned else f"{plan.rest_min:.0f} min"
        return {"ask": pull_ask(rest, plan.sear_oven_f, now_, heat_at, roasting), "rest_min": plan.rest_min,
                "preheat_f": plan.sear_oven_f, "preheat": now_, "heat_at": None if now_ else heat_at.isoformat()}

    def rest_oven(self, now: datetime, then: datetime | None = None) -> dict[str, str | bool | float | datetime | None] | None:
        """What to do about the sear oven in the rest and the preheat, or None in any other phase, in the final rest
        after the sear, and for a cook with no sear.

        The one answer behind the rest note and the pages (state `rest_oven`), from `sear_oven`. `step`:
        "in" (at sear temperature: roast in when the rest ends, or now if `rest_over`), "check" (the rest is over and so
        is the planned preheat, with no recent oven reading, so it may be there already), "heating" (not there, preheat
        marked; also with no oven reading until the planned preheat is over, as the alarm waits), "wait" (not there, and
        the rest is stretched for a later dinner: heat it at `heat_at`), "heat" (not there).
        `tent`: the planned rest is over and the roast is still waiting for dinner, so it should be under foil.
        `cool`: the rest is stretched so long that the roast will be cool at dinner (`_wait_cools`). The cook can move dinner earlier.
        `then`: the answer for that later time, by the oven readings of `now`.
        """
        pull = self.phase_start(Phase.REST)
        if self.phase_at(now) not in (Phase.REST, Phase.SEAR_PREHEAT) or pull is None or not planner.has_sear(self.plan):
            return None
        if self.final_rest(now):
            return None
        end, heat_at = self.rest_end(pull), self.heat_oven_at(pull)
        t = then or now
        over = t >= end
        heated = self.heated_at(pull)
        marked = heated is not None
        oven, oven_f, target = self.sear_oven(now)
        # with no oven reading the alarm and the note go by the clock: the rest and the planned preheat
        checked = t >= (heated or end)
        step = "in" if oven == "hot" else "check" if oven == "unknown" and checked else "heating" if marked else (
            "wait" if heat_at is not None and t < heat_at else "heat")
        return {"step": step, "rest_over": over, "marked": marked, "target_f": target, "oven_f": oven_f,
                "rest_end": end, "heat_at": heat_at,
                "tent": heat_at is not None and not over and t >= pull + timedelta(minutes=self.plan.rest_min),
                "cool": heat_at is not None and not over and self._wait_cools(pull, end)}

    def _wait_cools(self, pull: datetime, end: datetime) -> bool:
        """Does a rest stretched to `end` leave the center planner.COOL_BELOW_PULL_F or more below where it was at the pull? By the model,
        fitted to this cook. False with no meat reading to fit, and for a bird, which the model has the wrong shape for."""
        if two_spots(self.roast.cut) or self._rest_model(pull) is None:
            return False
        change = self._peak_cache[2]
        return bool(change[min(len(change) - 1, round((end - pull).total_seconds() / 60))] <= -planner.COOL_BELOW_PULL_F)

    def _rest_oven_note(self, now: datetime, pull: datetime) -> str | None:
        """The rest note of a cook with a sear, or None when an alarm already gives the step (alerts.step_alerts)."""
        ro = self.rest_oven(now)
        end, heat_at = ro["rest_end"], ro["heat_at"]
        step, over, target = ro["step"], ro["rest_over"], ro["target_f"]
        if over and step in ("in", "check"):
            return None
        keep = f"Keep oven heating to {target:.0f} F."
        if over:
            # an oven that levels off lower must not hold up the sear: the same words as the "oven-late" alarm
            return preheat(target) if step == "heat" else keep if ro["oven_f"] is None else (
                f"{keep} {after('If it has stopped climbing', SEAR)}")
        # never "0 min left" while the rest is still running
        left = max(1.0, (end - now).total_seconds() / 60)
        todo = {"in": self._sear_at(end, heat_at), "heating": keep, "wait": heat_at and preheat_at(target, heat_at),
                "heat": preheat(target)}[step]
        return f"Resting: {left:.0f} min left. {todo}"

    @staticmethod
    def _sear_at(sear: datetime, heat_at: datetime | None) -> str:
        """For a hot oven. In a rest stretched for a later dinner, also that the oven is ready: the sear can be far off."""
        return f"{'Oven is hot. ' if heat_at else ''}Sear at {clock(sear)}."

    def post_pull_times(self, pull: datetime, now: datetime) -> tuple[datetime | None, datetime | None, datetime]:
        """(preheat start, sear start, done): actual where logged, else estimated.

        The single source for "dinner ready" (predictions and the server's schedule). The oven
        preheats during the rest, which waits for a later dinner once the pull is logged (`rest_end`).
        A preheat that hasn't been logged can't start before `now`, but an oven probe that reads sear
        temperature means none is needed.
        Dinner is never ready before `now` while the roast is in the sear (#387). On the final rest it was ready when
        the roast came out of the sear, or when it was safe to eat (`_out_and_safe`).
        Without a sear, preheat and sear are None and dinner is ready when the rest ends.
        """
        plan = self.plan
        if not planner.has_sear(plan):
            return None, None, (self.phase_start(Phase.DONE)
                                or max(pull + timedelta(minutes=plan.rest_min), now))
        pre, sear = self.latest_preheat(), self.phase_start(Phase.SEAR)
        hot = sear is None and self.sear_oven(now)[0] == "hot"
        if pre is None:
            pre = pull if sear else max(pull, now, (None if hot else self.heat_oven_at(pull)) or pull)
        if sear is None:
            sear = max(self.rest_end(pull), now if hot else max(now, pre + timedelta(minutes=plan.sear_preheat_min)))
        done = self.phase_start(Phase.DONE) or self._out_and_safe(now) or max(sear + timedelta(minutes=plan.sear_min), now)
        return pre, sear, done

    def _out_and_safe(self, now: datetime) -> datetime | None:
        """When dinner was ready on the final rest, or None if there is none: when the roast came out of the sear, but for a
        cut with a safe temperature not before the reading that cleared "NOT SAFE YET", and `now` until one has."""
        out, safe = self._sear()[1], safe_temp_f(self.roast.cut)
        if out is None or safe is None or not self.final_rest(now):
            return out
        pull = self.phase_start(Phase.REST)
        unsafe = lambda t: self._safe_note(pull, t, safe).unsafe   # noqa: E731
        if unsafe(now):
            return now
        # The answer changes only at a hand check, a jump, or a probe's first reading at the safe temperature, or its first
        # after a hand check, which may have cleared a jump. Go back through them to the last time it was not safe: a low
        # hand check can undo an earlier "Reached".
        times, heard = {out} | {m.t for m in self.unchecked_moves(now)[1].values()}, set()
        for r in sorted(self.readings, key=lambda r: r.t):
            if r.role == ProbeRole.MEAT and r.t > out and (r.source == "manual" or (r.temp_f >= safe and r.probe_id not in heard)):
                heard = set() if r.source == "manual" else heard | {r.probe_id}
                times.add(r.t)
        ready = now
        for t in sorted((t for t in times if out <= t <= now), reverse=True):
            if unsafe(t):
                break
            ready = t
        return ready

    def _safe_note(self, pull: datetime, now: datetime, safe: float) -> Note:
        """Has the coolest meat probe reached the safe temperature? The same rule as the debrief (`safecheck`): a low
        hand check from just before the pull counts too, until the rest shows that spot is safe (#235).

        A reading typed after the cook was marked done can't undo "Reached" (as in the debrief), but can still clear
        "NOT SAFE YET": the note as of done is kept if it says Reached, else every reading counts. With no pull logged,
        done stands in for the pull, so a later low reading is a rest check and can undo "Reached", as before."""
        done = self.phase_start(Phase.DONE)
        pull_logged = (self.phase_start(Phase.REST) or self.phase_start(Phase.SEAR_PREHEAT)) is not None
        if done is not None and pull < done < now and pull_logged:
            note, reached = self._safe_note_to(pull, now, safe, done)
            if reached:
                return note
        return self._safe_note_to(pull, now, safe, None)[0]

    def _safe_note_to(self, pull: datetime, now: datetime, safe: float, end: datetime | None) -> tuple[Note, bool]:
        """(the note, whether it says the safe temperature was reached), counting readings up to `end` (None: all)."""
        def not_yet(text: str) -> tuple[Note, bool]:
            return Note(text, "not-safe-yet", "warn", unsafe=True), False

        # unlike the debrief, a reading in the sear counts: the probe comes out for it, so the first safe reading can
        # come from a hand check then
        look = end or now   # a jump after `end` must not change what the note said as of then
        trusted, moves = self.unchecked_moves(look)
        held: dict[str, tuple[Reading, list[Reading]]] = {}
        peaks, doubt, _ = safe_result([r for r in self.readings if r.t <= now], self.meat_probe_ids(), trusted, moves,
                                      self.first_jumps(look), pull, end, safe, held)
        if doubt is not None and self.confirmed_only(doubt, look):
            return not_yet(f"NOT SAFE YET: {self.probe_name(doubt.probe_id)} jumped {doubt.to_f - doubt.from_f:.0f} F at {clock(doubt.t)}, so it does "
                    f"not count, even with its position confirmed. Check {safe_spot(self.roast.cut)} with another "
                    f"thermometer and enter it as {self._entry(_check_as(doubt))}: it needs {safe:.0f} F.")
        if doubt is not None:
            return not_yet(f"NOT SAFE YET: {self.probe_name(doubt.probe_id)} jumped {doubt.to_f - doubt.from_f:.0f} F at {clock(doubt.t)} and may "
                    f"have moved, so it does not count. Check {safe_spot(self.roast.cut)} with another thermometer and "
                    f"enter it as {self._entry(_check_as(doubt))}: it needs {safe:.0f} F.")
        low = min(peaks.values(), default=None)
        if low is not None and low < safe:
            lowest = min(peaks, key=peaks.__getitem__)
            spot, ignored = held.get(lowest, (None, []))
            if spot is not None and spot.source == "manual" and lowest.startswith("manual-meat-"):   # the low number is a hand check: say which, and where to enter the next
                # A low check from before the pull is dropped once it is too old, and then the ones it kept from counting are
                # judged by themselves (`safecheck`): wait until those still too low are too old as well
                old = max([spot, *(r for r in ignored if spot.t <= pull and r.temp_f < safe)], key=lambda r: r.t).t + HAND_OLD
                note = (f"NOT SAFE YET: your hand check read {low:.0f} F at {clock(spot.t)}, needs {safe:.0f} F. Check "
                        f"{safe_spot(self.roast.cut)} again{f' after {clock(old)}' if ignored else ''} and enter it as "
                        f"{self._entry(lowest)}.")
                if ignored:   # a higher reading on that line did not count: say why, and what does
                    note += (f" Your {ignored[-1].temp_f:.0f} F at {clock(ignored[-1].t)} did not count: meat does not warm that fast.")
                return not_yet(note)
        if low is None or low < safe:
            seen = "no reading since the pull" if low is None else f"peak so far {low:.0f} F"
            return not_yet(f"NOT SAFE YET: {seen}, needs {safe:.0f} F. {carve_check(self.roast.cut)} {STALLED}")
        if gone := silent_probes([r for r in self.readings if r.t <= now], self.meat_probe_ids(), pull, end, safe, self.t_in):
            r = min(gone, key=lambda r: r.temp_f)   # a probe that went quiet may have ended anywhere colder: the coolest speaks
            return not_yet(f"NOT SAFE YET: {self.probe_name(r.probe_id)} last read {r.temp_f:.0f} F at {clock(r.t)} and then went silent, so "
                           f"it is not confirmed. Check {safe_spot(self.roast.cut)} with another thermometer and enter it as "
                           f"{self._entry('manual-meat-1')}: it needs {safe:.0f} F."
                           + (f" Both spots must read {safe:.0f} F: enter the lower reading." if two_spots(self.roast.cut) else ""))
        if settled := settled_probes([r for r in self.readings if r.t <= now], self.meat_probe_ids(), pull, end, safe, self.t_in):
            # a hand check settled it, so say so: "all" probes would leave the silent one out. A check does not say which spot
            # it read, so on a cut with two spots the carving check stays (#605)
            # no radio probe read at the pull or in the rest: only the hand check reached it, so do not say "every probe"
            who = ("at every probe that reported" if radio_reported([r for r in self.readings if r.t <= now], self.meat_probe_ids(), pull, end) else "by hand check")
            text = (f"Reached {safe:.0f} F {who}. "
                    + " ".join(silent_settled(self.probe_name(last.probe_id), last.temp_f, c.temp_f, c.t) for last, c in settled))
            if two_spots(self.roast.cut):
                return Note(f"{text} {carve_check(self.roast.cut)}", "one-spot-reached"), True
            return Note(text, "safe-temp-reached"), True
        if len(peaks) > 1:
            return Note(f"Reached {safe:.0f} F at all {len(peaks)} meat probes.", "safe-temp-reached"), True
        if two_spots(self.roast.cut):
            return Note(f"One spot reached {safe:.0f} F. {carve_check(self.roast.cut)}", "one-spot-reached"), True
        return Note(f"Reached {safe:.0f} F at the probe.", "safe-temp-reached"), True

    # scripts/post_roast.py also calls this: if you rename it or change what it returns, change it there too
    def _rest_model(self, pull: datetime) -> tuple[str, float, np.ndarray] | None:
        """(pull probe id, fitted temp F at that probe at the pull, model rise F a minute from the pull).

        Refits the low roast from what was logged up to the pull, so it is the same after a
        resume and is not disturbed by rest or sear readings. None if there is nothing to fit.
        """
        t_in = self.t_in
        before = [r for r in self.readings if r.t <= pull]
        if t_in is None or pull <= t_in or not any(r.role == ProbeRole.MEAT and r.t >= t_in for r in before):
            return None
        # one fit per pull: redo it only when something it depends on changed (undo, late entries, plan)
        events = [e for e in self.events if e.t <= pull]
        key = (pull, before, events, replace(self.plan))
        if self._peak_cache is None or self._peak_cache[0] != key:
            eng = CookEngine(self.roast, self.plan)
            eng.readings, eng.events = before, events
            fc = eng._build(pull)
            p, fld = eng._simulate(fc, fc.fit.theta)
            at_pull, rho = fld[round(fc.now_step)], fc.rho_pull
            rise = planner.rest_rise_f(p, at_pull, rho, planner.rest_minutes(self.plan),
                                       uncovered=self.plan.rest_uncovered)
            pid = fc.fit.probe_ids[int(np.argmin(fc.fit.rho()))]
            self._peak_cache = (key, (pid, float(c2f(temp_at(at_pull[None, :], rho)[0])), rise),
                                planner.wait_change_f(p, at_pull, rho, self.plan))
        return self._peak_cache[1]

    def _carryover_peak(self, pull: datetime, now: datetime) -> tuple[str, float, datetime, bool] | None:
        """(pull probe id, predicted peak F, when, live) for a roast pulled at `pull`.

        live = the model's rest curve was scaled to the rise that probe has read since the pull, which
        needs LIVE_PEAK_MIN of rest and a rise of LIVE_PEAK_RISE_F. Readings from the sear on don't count.
        Before that the peak is the model's alone, which is None for a cut with a fixed carryover:
        the rule of thumb is there because the model's rise is not trusted. Never for a bird
        (two_spots): it is hollow, so the curve has the wrong shape and no scale fixes it.
        A silent probe keeps its last scale, whatever its age: the rest goes on without it. One that reads
        less than LIVE_PEAK_RISE_F above the pull again (out of the meat) is no longer followed.
        """
        if two_spots(self.roast.cut):
            return None
        model = self._rest_model(pull)
        if model is None:
            return None
        pid, fitted, rise = model
        end = min(now, self.phase_start(Phase.SEAR) or now)
        rs = [r for r in self.readings if r.probe_id == pid and r.role == ProbeRole.MEAT]
        # its own reading at the pull, the last one before it if there is one (after it, it has started to rise)
        near = [r for r in rs if abs((r.t - pull).total_seconds()) <= PULL_READING_S]
        near.sort(key=lambda r: (r.t > pull, abs((r.t - pull).total_seconds())))
        base = near[0].temp_f if near else fitted
        rest = [r for r in rs if pull < r.t <= end]
        minutes = np.array([(r.t - pull).total_seconds() / 60 for r in rest])
        y = np.array([r.temp_f - base for r in rest])
        live = bool(len(rest)) and minutes[-1] >= LIVE_PEAK_MIN and y[-1] >= LIVE_PEAK_RISE_F
        if live:
            m = np.interp(minutes, np.arange(len(rise)), rise)
            k = float(np.clip(m @ y / max(m @ m, 1e-9), *LIVE_PEAK_SCALE))
        elif fixed_carryover_f(self.roast.cut) is not None:
            return None
        else:
            k, base = 1.0, fitted
        i = int(np.argmax(rise))
        return pid, base + k * float(rise[i]), pull + timedelta(minutes=i), live

    def _last_out(self, now: datetime) -> datetime | None:
        """When the roast last came out of the oven to rest: a stalled one may have gone back in since the first pull."""
        out, before = None, None
        for e in self.events:
            if e.t > now or _note_kind(e) in MARKERS:
                continue
            if e.phase == Phase.REST and before != Phase.REST:
                out = e.t
            before = e.phase
        return out

    def _at_serve_temp(self, now: datetime, trusted: list[Reading], safe_ok: bool) -> bool:
        """In the rest of a cook with no sear, by readings since the roast last came out: is every meat probe at the
        serving temperature now? With a sear the serving temperature is the one after it, so there is nothing to say yet.

        A probe that got there still counts until it reads SERVE_CLEAR_F below, so that a wobble does not flip the
        answer, but never below the cut's safe temperature. For a cut with one, every probe must also have stayed at it
        for SAFE_HOLD. A silent or moved radio probe may be in a colder spot, so then the answer is no. So may a spot
        that a hand check in this rest found too cold, until it is checked again. Other old hand checks don't count.
        """
        serve, safe, out = planner.serve_target_f(self.plan, self.roast.cut), safe_temp_f(self.roast.cut), self._last_out(now)
        if serve is None or out is None or not safe_ok or planner.has_sear(self.plan):
            return False
        stays = max(serve - SERVE_CLEAR_F, safe or 0.0)
        rest: dict[str, list[Reading]] = {pid: [] for pid in self.meat_probe_ids()}
        for r in sorted(trusted, key=lambda r: r.t):
            if out <= r.t <= now and r.probe_id in rest:
                rest[r.probe_id].append(r)
        seen = 0
        for pid, rs in rest.items():
            hand = pid.startswith("manual-")
            if not rs:
                if hand:
                    continue
                return False
            if rs[-1].temp_f < stays or max(r.temp_f for r in rs) < serve:
                return False
            if now - rs[-1].t > _max_age(rs[-1]):
                if hand:
                    continue
                return False
            if safe is not None:
                low = max((i for i, r in enumerate(rs) if r.temp_f < safe), default=-1)
                if rs[low + 1].t > now - SAFE_HOLD:
                    return False
            seen += 1
        return seen > 0

    def _predict_post(self, now: datetime, phase: Phase) -> Prediction:
        plan = self.plan
        logged_pull = self.phase_start(Phase.REST) or self.phase_start(Phase.SEAR_PREHEAT)
        pull = logged_pull or now
        notes: list[Note] = []
        _, sear, ready = self.post_pull_times(pull, now)
        safe = safe_temp_f(self.roast.cut)
        # for a cut with a safe temperature a confirmed position is not enough: another thermometer has to agree
        trusted, _ = self.probe_moves(now) if safe is None else self.unchecked_moves(now)
        meat = [r for r in trusted if r.t >= pull]
        safe_ok = True
        if safe is not None:
            # marked done with no pull logged: the pull is when it was marked, not now (now moves, and the note flipped
            # from "Reached" back to "NOT SAFE YET" when the last reading was 10 minutes old)
            notes.append(self._safe_note(logged_pull or self.phase_start(Phase.DONE) or now, now, safe))
            safe_ok = not notes[-1].unsafe
        one_spot = self.one_spot(now) if any(n.code == "one-spot-reached" for n in notes) else None
        at_serve = phase == Phase.REST and self._at_serve_temp(now, trusted, safe_ok)
        if at_serve:
            notes.append(Note(f"At the serving temperature ({plan.serve_temp_f:.0f} F): carve now.", "carve-now"))
        if phase == Phase.REST and not planner.has_sear(plan):
            rest_left = (pull + timedelta(minutes=plan.rest_min) - now).total_seconds() / 60
            if not at_serve:   # "carve now" is said already
                notes.append(Note(f"Resting: {max(0, rest_left):.0f} min left, probe left in. Then carve and serve.", "resting"))
        elif self.final_rest(now):
            check = carve_check(self.roast.cut)
            if safe_ok and not any(n.code == "one-spot-reached" for n in notes):   # else the safe note says what to do
                notes.append(Note(f"Sear is done. {check}" if check else "Carve when you are ready. Sear is done.", "sear-done"))
        elif phase == Phase.REST:
            ro = self.rest_oven(now)
            if ro["tent"]:
                notes.append(Note(tent(plan.rest_uncovered, ro["cool"]), "rest-tent"))
            elif plan.rest_uncovered:
                notes.append(Note("Rest roast uncovered in a warm spot. Leave meat probe in until the sear.", "rest-uncovered"))
            if ro["cool"]:
                notes.append(Note(cool_by(plan.dinner_time), "cool-by-dinner"))
            if note := self._rest_oven_note(now, pull):
                notes.append(Note(note, "rest-oven"))
        elif phase == Phase.SEAR_PREHEAT:
            ro = self.rest_oven(now)
            if ro and ro["tent"]:
                notes.append(Note(tent(plan.rest_uncovered, ro["cool"]), "rest-tent"))
            elif ro and not ro["rest_over"] and plan.rest_uncovered:   # the rest goes on beside the preheat (#586)
                notes.append(Note("Rest roast uncovered in a warm spot. Leave meat probe in until the sear.", "rest-uncovered"))
            if ro and ro["cool"]:
                notes.append(Note(cool_by(plan.dinner_time), "cool-by-dinner"))
            oven = self.sear_oven(now)[0]
            if oven != "hot" and not (oven == "unknown" and sear <= now):   # then the alarm says to check the oven and sear
                # the rest is over and the oven reads low: the same words as the pages and the "oven-late" alarm
                notes.append(Note((self._rest_oven_note(now, pull) if ro and ro["rest_over"] and oven == "low" else None)
                                  or "Preheating for the sear.", "rest-oven"))
            elif oven == "hot" and sear > now:
                notes.append(Note(self._sear_at(sear, self.heat_oven_at(pull)), "sear-at"))
        elif phase == Phase.SEAR:
            # no planned sear (an edited or imported plan): there is no time to run over
            over = 0.0 if sear is None else (now - sear).total_seconds() / 60 - plan.sear_min
            notes.append(Note(f"Searing: {max(1, int(over))} min over the planned time." if over > 0 else
                              f"Searing: out at {clock(self.sear_end() or ready)}.", "searing"))
        else:
            notes.append(Note("Done. Enjoy!", "done"))
        mvt = None
        status = Status.ON_TRACK
        if plan.dinner_time:
            # + = before the dinner time, buffer not included, as in the low roast (#243, #262)
            mvt = (plan.dinner_time - ready).total_seconds() / 60.0
            status = planner.classify(mvt, 0.0, True, plan.buffer_min)
        if meat:
            peak = max(r.temp_f for r in meat)
            notes.append(Note(f"Meat peak since pull: {peak:.0f} F.", "peak-since-pull"))
        peak_f = None
        carry = self._carryover_peak(logged_pull, now) if logged_pull else None
        if carry:
            # never below what the same probe has already read in the rest; the sear is not carryover
            pid, peak_f, peak_t, live = carry
            sear_t = self.phase_start(Phase.SEAR)
            seen = [r.temp_f for r in meat if r.probe_id == pid and (sear_t is None or r.t < sear_t)]
            peak_f = round(max([peak_f] + seen), 1)
            if live and (sear_t is None or sear_t > now):
                when = f" at {clock(peak_t)}" if peak_t > now else ""
                # "without", not "before": the peak time is often after the planned sear (#302)
                ahead = planner.has_sear(plan) and phase in (Phase.REST, Phase.SEAR_PREHEAT)
                notes.append(Note(f"Expected peak{' without the sear' if ahead else ''}: {peak_f:.0f} F{when}.", "expected-peak"))
        return Prediction(computed_at=now, status=status, pull_time=pull, pull_time_lo=pull, pull_time_hi=pull,
                          dinner_ready_time=ready, minutes_vs_target=None if mvt is None else round(mvt, 1),
                          recommendation=None, fitted_params={"phase": phase.value, "peak_temp_f": peak_f,
                                                              "at_serve_temp": at_serve, "one_spot": one_spot}, notes=notes,
                          safety=safety_of(self.roast.cut, notes, reached=safe_ok))


def _hm(minutes: float) -> str:
    m = int(round(minutes))
    return f"{m // 60}h{m % 60:02d}m"
