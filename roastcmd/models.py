"""Shared data contract for Roast Command.

Every module (engine, ingest, server, UI) exchanges these types. Change them only
deliberately, and update CONTRACT.md alongside.

Conventions:
- All datetimes are timezone-aware (local tz is fine, but never naive).
- Temperatures crossing module boundaries are degrees Fahrenheit (`_f` suffix).
  Internal physics may use SI; convert at the edges.
- Lengths at the boundary are inches (`_in`), weights pounds (`_lb`).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


CUT_QUALITIES = ("unstated", "budget", "typical", "premium")


class ProbeRole(str, Enum):
    MEAT = "meat"        # tip in the roast's thermal center (or as close as possible)
    AMBIENT = "ambient"  # oven air, clipped near the roast at its height


class Phase(str, Enum):
    SETUP = "setup"                # roast measured, not in oven yet
    LOW_ROAST = "low_roast"        # low oven (~170-250 F) until pull temp
    REST = "rest"                  # out of oven / tented; carryover rise
    SEAR_PREHEAT = "sear_preheat"  # oven climbing to sear temp (~500 F)
    SEAR = "sear"                  # roast back in for the sear
    DONE = "done"                  # served


class CookerKind(str, Enum):
    OVEN = "oven"
    SMOKER = "smoker"
    GRILL = "grill"


class Status(str, Enum):
    INSUFFICIENT_DATA = "insufficient_data"
    AHEAD = "ahead"
    ON_TRACK = "on_track"
    BEHIND = "behind"


@dataclass(frozen=True)
class Signal:
    """How strongly the packet behind a reading was received.

    Values are only comparable within one ``scale``: rtl_433 reports dB relative to the
    receiver's full scale ("dbfs"), and a Bluetooth LE source would report dBm ("dbm").
    Turning them into "strong", "weak" or "lost" is up to each source (#48).
    """
    scale: str                    # "dbfs" (rtl_433) | "dbm" (Bluetooth LE)
    rssi_db: float | None = None  # received signal strength
    snr_db: float | None = None   # signal over noise
    noise_db: float | None = None  # noise floor, same scale as rssi_db
    age_s: float | None = None    # how long before this packet the strength was measured (Bluetooth: taken before connecting)


@dataclass(frozen=True)
class Reading:
    t: datetime
    probe_id: str      # stable id, e.g. "tp08s-1", "tp08s-2", "tp07s-1", "manual-meat-1"
    role: ProbeRole
    temp_f: float
    source: str        # "manual" | "rtl_433" | "sim"
    signal: Signal | None = None  # None when the source reports no signal level (manual, sim)


@dataclass(frozen=True)
class PhaseEvent:
    t: datetime
    phase: Phase
    oven_setpoint_f: float | None = None  # set point the user dialed, if known
    note: str = ""


@dataclass(frozen=True)
class CrewMember:
    """Someone who took part in a cook (#221). A label typed by the user: no account, login or contact details."""
    name: str


@dataclass
class Roast:
    weight_lb: float
    length_in: float           # along the spine (roughly 2-2.5 in per rib for bone-in; measure it)
    girth_in: float            # string/tape circumference around the thickest cross-section
    bone_in: bool = True
    ribs: int | None = None
    start_temp_f: float | None = None  # core temp when it goes in the oven
    cut: str = "prime_rib"
    # Who took part (#221). Optional: a cook saved before has none, and roast.json leaves the key out when empty.
    # A tuple so a roast stays hashable.
    crew: tuple[CrewMember, ...] = ()
    # What the cook says about the cut: "unstated" (also every cook saved before this), "budget" (budget or tough), "typical" or "premium". The planner, the
    # engine and every alarm ignore it; only the Record reads it (awards.py).
    cut_quality: str = "unstated"


@dataclass(frozen=True)
class Cooker:
    """Something a cook sits in. Several cooks can share one, and one cook can use several."""
    id: str                          # stable id, e.g. "kitchen-oven"
    name: str                        # what people see, e.g. "Kitchen oven"
    kind: CookerKind = CookerKind.OVEN
    temp_min_f: float | None = None  # range it can hold; None = not known
    temp_max_f: float | None = None
    convection: bool = False


@dataclass
class CookPlan:
    pull_temp_f: float = 118.0         # with a serve_temp_f, the engine keeps this up to date until the pull
    dinner_time: datetime | None = None
    low_oven_f: float = 200.0          # initial / planned low-roast set point
    oven_min_f: float = 170.0          # planner may not recommend outside this range
    oven_max_f: float = 250.0
    rest_min: float = 30.0
    sear_oven_f: float = 500.0
    sear_preheat_min: float = 15.0     # refined from ambient-probe data when available
    sear_min: float = 8.0
    buffer_min: float = 20.0           # aim to finish the low roast this much early
    convection: bool = False
    cold_start: bool = False           # roast goes into a cold oven, then it is switched on
    rest_uncovered: bool = False       # rest bare in a warm spot instead of tented with foil
    profile: str | None = None         # profiles.Profile id the plan started from (values are copied, not linked)
    # The coolest meat probe's spot when it is carved: after the sear and planner.STAND_MIN, or with no sear at the end
    # of the rest. None = pull at pull_temp_f as
    # entered. Which cuts can have one, and the rise counted on: profiles.Cut.serve_rise_share.
    serve_temp_f: float | None = None
    # Cooker.id for each phase spent in a cooker, e.g. ((Phase.LOW_ROAST, "smoker"), (Phase.SEAR, "kitchen-oven")).
    # Empty = one unnamed oven throughout. Pairs, not a dict, so plan values stay hashable.
    cookers: tuple[tuple[Phase, str], ...] = ()


@dataclass
class Recommendation:
    oven_setpoint_f: float
    action: str            # short human text, e.g. "Raise oven to 225 F now"
    reason: str            # why, e.g. "Projected 18 min behind dinner target"
    gray_band_note: str = ""  # doneness cost of the change, if any


class Note(str):
    """A sentence for the cook, with what it means in fields. It is a string, so it prints and compares as its text, but
    code must go by the fields and never search the words: rewording a note must not change what it does (#561).

    code: what the note is about, e.g. "pull-now". The list is in docs/VIEW_STATE.md.
    level: "info", "warn" or "alarm", as for alerts.
    unsafe: a food-safety warning. Pages always show it, whatever else they leave out.
    """
    code: str
    level: str
    unsafe: bool

    def __new__(cls, text: str, code: str, level: str = "info", unsafe: bool = False) -> Note:
        if level not in ("info", "warn", "alarm"):
            raise ValueError(f"not a note level: {level!r}")
        note = super().__new__(cls, text)
        note.code, note.level, note.unsafe = code, level, unsafe
        return note

    def __getnewargs__(self) -> tuple[str, str, str, bool]:   # for copy and pickle
        return str(self), self.code, self.level, self.unsafe

    def __str__(self) -> str:
        return "".join(self)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "level": self.level, "unsafe": self.unsafe, "text": str(self)}


@dataclass
class Prediction:
    computed_at: datetime
    status: Status
    pull_time: datetime | None            # median estimate of hitting pull_temp_f
    pull_time_lo: datetime | None         # 10th percentile
    pull_time_hi: datetime | None         # 90th percentile
    dinner_ready_time: datetime | None    # pull + rest (oven preheats during it) + sear
    minutes_vs_target: float | None       # + = ahead of dinner target, - = behind
    recommendation: Recommendation | None
    # Forecast of the center (coldest) temperature from now until pull: (time, temp_f)
    core_forecast: list[tuple[datetime, float]] = field(default_factory=list)
    # Temperature vs depth right now, for the 3D/cutaway view:
    # (depth_fraction 0=surface .. 1=center, temp_f)
    profile: list[tuple[float, float]] = field(default_factory=list)
    fitted_params: dict[str, Any] = field(default_factory=dict)
    notes: list[Note] = field(default_factory=list)
    # The check against the cut's safe temperature: None for a cut without one, "unknown" before the pull, "not_yet" while an
    # `unsafe` note is up (also before the pull, for a plan that may never get there), "reached" when the readings show it.
    safety: str | None = None

    def to_dict(self) -> dict[str, Any]:
        def conv(v: Any) -> Any:
            if isinstance(v, Note):
                return v.to_dict()
            if isinstance(v, datetime):
                return v.isoformat()
            if isinstance(v, Enum):
                return v.value
            if isinstance(v, (list, tuple)):
                return [conv(x) for x in v]
            if isinstance(v, dict):
                return {k: conv(x) for k, x in v.items()}
            return v
        return conv(asdict(self))
