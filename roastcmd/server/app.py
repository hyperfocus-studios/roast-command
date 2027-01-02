"""FastAPI app + Hub: a CookSession per active cook, browsers over HTTP/WebSocket (docs/VIEW_STATE.md)."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import math
import mimetypes
import re
import os
import secrets
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, fields, is_dataclass
from datetime import datetime, timedelta
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from .. import SOURCE_URL, __version__, device_models, notices as notices_mod
from .. import planner, profiles, what_if
from ..alerts import STEP_PHASES, Kitchen, active_alarm
from ..archive import is_imported, own_cooks
from ..cli import PHASE_CMDS, parse_clock
from ..cooker_runs import CookerRuns, cooks_with_cookers, set_cooker
from ..cookers import CookerExists, CookerStore, NoCooker, cooker_to_dict, cookers_dir
from ..debrief import cook_label
from ..engine import CookEngine, unsafe_pull_note
from ..limits import check_cook, check_crew, check_serve_temp, check_when
from ..models import Cooker, CrewMember, CookPlan, Note, Phase, Reading, Roast
from ..probe_names import first_word
from ..radio import ASSIGNMENTS, RECEIVER_WORDS, UNASSIGNED, NameRefused, ProbeAssignments, RadioError, RadioService, radio_dir
from ..session import PROBES, CookSession, RealClock
from ..store import CookStore, event_to_dict, plan_from_dict, plan_to_dict, reading_to_dict, roast_from_dict, roast_to_dict
from ..steps import current_step
from ..words import CHECK_PHASE, MARK_IN, skipped_events, skipped_readings
from .awards_routes import add_awards_routes
from .debrief_routes import add_debrief_routes
from .guard import BodyTooLarge, Guard, read_json
from .notices_routes import add_notices_routes
from .simulation_routes import add_simulation_routes
from .archive_routes import add_archive_routes
from .launch import unfinished_cooks

ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / "web"
ASSETS_DIR = ROOT / "assets"

LIVE_PREDICT_EVERY_S = 30.0       # real seconds
VIRTUAL_PREDICT_EVERY = timedelta(minutes=1)
MAX_WHAT_IFS_WAITING = 8           # one what-if runs at a time: anyone on the network may ask
READINGS_EVERY_S = 1.0
STATE_HEARTBEAT_S = 60.0
TICK_S = 0.2
RECENT_S = 15 * 60.0              # how long a warning's banner stays on a page (EXPIRE_MS in web/js/banners.js)


def jsonable(v: Any) -> Any:
    if isinstance(v, Note):
        return v.to_dict()
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if is_dataclass(v) and not isinstance(v, type):
        return jsonable(asdict(v))
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if hasattr(v, "item"):  # numpy scalar
        return jsonable(v.item())
    if hasattr(v, "tolist"):
        return jsonable(v.tolist())
    return v


def dumps(v: Any) -> str:
    return json.dumps(jsonable(v), separators=(",", ":"))


def _aware(t: datetime) -> datetime:
    try:
        return t if t.tzinfo else t.astimezone()
    except (OSError, OverflowError):  # Windows has no local time zone for years before 1970
        raise ValueError(f"can't use the date {t:%Y-%m-%d}") from None


def schedule_for(eng: CookEngine, pred) -> list[dict[str, Any]]:
    """Phase starts: actual where the event exists, else estimated from the predicted pull.
    The post-pull estimates are the engine's, so they agree with prediction.dinner_ready_time."""
    actual = {ph: eng.phase_start(ph) for ph in Phase}
    out = []

    def put(ph: Phase, est: datetime | None) -> datetime | None:
        t = actual.get(ph) or est
        if t is not None:
            out.append({"phase": ph.value, "start": t, "estimated": actual.get(ph) is None})
        return t

    put(Phase.LOW_ROAST, None)
    pull = put(Phase.REST, pred.pull_time if pred else None)
    if pull is None:
        return out
    pre, sear, done = eng.post_pull_times(pull, pred.computed_at if pred else pull)
    put(Phase.SEAR_PREHEAT, pre)   # pre and sear are None for a cook without a sear
    put(Phase.SEAR, sear)
    put(Phase.DONE, done)
    return out


class CookLookupError(LookupError):
    """A request named no cook, or a cook that is not active. `status` is the HTTP status."""

    def __init__(self, message: str, cook_ids: list[str], status: int):
        super().__init__(message)
        self.message, self.cook_ids, self.status = message, cook_ids, status


class CookLoadError(ValueError):
    """A saved cook exists but its files are damaged. The API answers 400, `--resume` prints it."""


@contextmanager
def _load_errors(cid: str):
    """Damaged files raise all of these. One error for them, so they are not taken for "no such cook" (a 404 in the
    API). A missing file is named without its path; for any other error the message is the exception's own text,
    which can include one (a permission error does)."""
    try:
        yield
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as e:
        what = f"{Path(e.filename).name} is missing" if isinstance(e, FileNotFoundError) and e.filename \
            else f"{type(e).__name__}: {e}"
        raise CookLoadError(f"cook {cid!r} could not be loaded: {what}") from e


class CookBusy(ValueError):
    """The cooker of a cook that is open, or not finished, cannot be changed: what runs it writes its plan back."""


class ProbeConflict(ValueError):
    """A new cook names a probe another active cook holds, without saying to move or share it."""


def _ids(v: Any, field: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError(f"{field} must be a list of probe ids")
    return list(dict.fromkeys(v))


class Slot:
    """One active cook in the hub: its session and its own push and forecast schedule, so a slow
    forecast for one cook never holds up another."""

    def __init__(self, session: CookSession):
        self.session = session
        self.cid = session.cid
        self.name = cook_name(session)
        self.readings: list = []
        self.dirty = True
        self.predict_now = True
        self.predicting = False
        self.steps_failed = False
        self.alerts_rev = session.active[0]   # the newest list of active alerts sent to the pages
        self.told = {(a["id"], a["t"]) for a in session.active[1]}   # the active alerts whose own notice has gone out (or did before a restart)
        self.pushing = False
        # after an undo the pages need the whole reading history again: nothing else takes a reading off them (#649)
        self.resend = False      # the next push is a snapshot, not a state
        self.resending = False   # it is being made: new readings and the next forecast wait for it
        self.last_undo = 0.0
        self.last_pred_real = 0.0
        self.last_pred_virtual: datetime | None = None
        self.last_state = 0.0
        self.last_readings = 0.0
        self.headline: dict[str, Any] | None = None  # last overview entry, used while the cook is busy
        self.attention: dict[str, Any] | None = None  # newest alarm or warning: {"level", "id", "t"}, for the overview


def _question(ids: dict[str, Any]) -> tuple[str, ...]:
    """Which battery-change question: from a notice's `relink`, or from the answer."""
    return tuple(str(ids[k]) for k in ("model", "old_id", "new_id"))


def cook_name(s: CookSession) -> str:
    """A cook's own short name: the profile's name, else the cut's, else the id. Two cooks can share it, so what people
    read uses `Hub.name_of`."""
    info = profiles.display_info(s.eng.roast, s.eng.plan)
    name = info.get("name") or info.get("cut_name") or s.cid
    return name.removesuffix(" (changed)")


class Client:
    """A browser socket. `cook` is the cook id it asked for, or None for a bare /ws."""

    def __init__(self, ctl: bool, cook: str | None):
        self.q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.ctl, self.cook = ctl, cook
        self.close_code = 1000


class Hub:
    """Holds a CookSession per active cook and fans their events out to browsers."""

    def __init__(self, store: CookStore, mode: str = "live", key: str | None = None, clock=None,
                 radio: dict | None = None):
        self.store = store
        self.mode = mode
        self.temp_data = False  # the cooks folder is a temp one (a simulated radio without --data): always new
        self.key = key or secrets.token_urlsafe(9)
        self.clock = clock or RealClock()
        self.radio_cfg = radio  # {"exe", "probes", "gain"} (tests: also "args", "max_restarts") or None
        self.radio: RadioService | None = None
        self.radio_dir = radio_dir(store)
        self.cookers = CookerStore(cookers_dir(store))
        self.cooker_runs = CookerRuns(store, self.cookers)
        self.assignments = ProbeAssignments(None)
        self.radio_last: dict[str, Reading] = {}  # every mapped probe's last reading, assigned or not
        if radio:
            self.radio = RadioService(radio["exe"], radio["probes"], radio.get("gain"), folder=self.radio_dir,
                                      notice=self._radio_notice, args=radio.get("args"),
                                      max_restarts=radio.get("max_restarts"), new_ok=radio.get("new_ok", False))
            self.assignments = ProbeAssignments(self.radio_dir / ASSIGNMENTS)
        self.slots: dict[str, Slot] = {}  # cook id -> Slot, in the order they were started
        self.driver = None  # demo / replay driver (has .stop())
        self._mx = threading.RLock()
        self._notices: list[dict] = []
        self._silences: deque[dict] = deque(maxlen=20)   # the newest `silenced` messages, for a page that was away
        self._overs: deque[dict] = deque(maxlen=20)   # the newest `notice_over` messages, for a page that was away
        self._answered: deque[dict] = deque(maxlen=20)   # the same for answered questions: apart, so they push no SILENCE out
        self._asked: dict[tuple[str, ...], deque[dict]] = {}   # battery-change question -> its newest notices, for its answer
        self._recent: list[tuple[float, dict]] = []   # notices sent in the last RECENT_S, with when: see send_recent
        self._notice_writer = notices_mod.NoticeWriter(store)   # saves alerts off the server loop
        self._roster_changed = True  # cooks added or closed: settle the sockets in the push loop
        self._empty_state = 0.0
        self.clients: dict[Any, Client] = {}

    # ------------------------------------------------------------------ sessions
    def now(self) -> datetime:
        return self.clock.now()

    @property
    def speed(self) -> float:
        return float(self.clock.speed)

    @property
    def sessions(self) -> list[CookSession]:
        with self._mx:
            return [sl.session for sl in self.slots.values()]

    def cook_ids(self) -> list[str]:
        with self._mx:
            return list(self.slots)

    @property
    def session(self) -> CookSession | None:
        """The active cook's session when there is exactly one, else None."""
        with self._mx:
            return next(iter(self.slots.values())).session if len(self.slots) == 1 else None

    def find(self, cid: str) -> CookSession | None:
        with self._mx:
            sl = self.slots.get(cid)
            return sl.session if sl else None

    def resolve(self, cid: str | None) -> str | None:
        """The cook a request means: `cid` if it is active; with no id, the only active cook (None
        when there is none). Never guesses between several."""
        with self._mx:
            ids = list(self.slots)
        if cid is None:
            if len(ids) > 1:
                raise CookLookupError(f"{len(ids)} cooks are active: name one ({', '.join(ids)})", ids, 409)
            return ids[0] if ids else None
        if cid not in ids:
            raise CookLookupError(f"no active cook {cid!r}", ids, 404)
        return cid

    def add_session(self, s: CookSession) -> None:
        """Make `s` an active cook. It replaces a session of the same cook, and cooks already
        done are closed, as starting a new cook did when the server held one."""
        self._insert(s)
        self._settle_new(s)

    def _settle_new(self, s: CookSession) -> None:
        """After `_insert`, outside the hub lock: it takes cooks' locks."""
        if self.radio is not None:
            self.start_radio()
            self._refresh_probes(s.cid)

    def _insert(self, s: CookSession) -> None:
        with self._mx:
            now = self.now()
            self._drop(s.cid)
            done = [x for x in self.slots.values() if x.session.eng.phase_at(now) == Phase.DONE]
            self._recent = [(at, n) for at, n in self._recent if n["cook_id"] != s.cid]   # from before it was closed
            sl = Slot(s)
            s.add_listener(lambda ev, sl=sl: self._on_event(sl, ev))  # before readings can be routed to it
            s.kitchen = lambda sl=sl: self._kitchen(sl)
            self.slots[s.cid] = sl
            for x in done:   # after the new cook is in, so that a done one with the same name is told apart from it
                # its pages lose the cook: say why before they are sent to the list of cooks
                self._cook_notice(x, f"{self.name_of(x)} is done and was closed because another cook started. "
                                     "Resume it to see it again.")
            for x in done:
                self._drop(x.cid)
            self._roster_changed = True
            self._names_changed()

    def tag_of(self, sl: Slot) -> str:
        """Which cook this is, when another active cook has the same name: its label, else its weight, else its id.
        "" when the name is enough. This is the one rule for it. It is worked out each time, because the other
        cook may start or close at any moment, and it takes no lock: the list is copied in one step."""
        twins = [x for x in list(self.slots.values()) if x is not sl and x.name == sl.name]
        if not twins:
            return ""

        def ways(x: Slot) -> list[str]:
            label = cook_label(x.cid) or ""
            return [label[:1].upper() + label[1:], f"{x.session.eng.roast.weight_lb:g} lb roast"]
        taken = {w for x in twins for w in ways(x)}   # a label can read like another cook's weight
        return next((w for w in ways(sl) if w and w not in taken), f"Cook {sl.cid}")

    def name_of(self, sl: Slot) -> str:
        """The name people read: no two active cooks have the same one. What differs comes first, so that a narrow
        screen that cuts the name keeps it."""
        tag = self.tag_of(sl)
        return f"{tag} ({sl.name})" if tag else sl.name

    def _about(self, sl: Slot) -> dict[str, Any]:
        """Which cook a notice is about. `cook_tag` is there only while another active cook has the same name."""
        tag = self.tag_of(sl)
        return {"cook_id": sl.cid, "cook_name": self.name_of(sl), **({"cook_tag": tag} if tag else {})}

    def _names_changed(self) -> None:
        """A cook started or closed: another one's name may be different now, so every page gets its State again."""
        for sl in list(self.slots.values()):
            sl.dirty = True

    def _kitchen(self, sl: Slot) -> Kitchen:
        """What this cook's step alerts say about the other active cooks. Called with the cook's lock held, so it
        takes no lock: the list is copied in one step."""
        slots = list(self.slots.values())

        def air(x: Slot) -> set[str]:
            return {pid for pid, role in list(x.session.radio_expected.items()) if role == "ambient"}

        roasting = []
        for x in slots:
            if x is sl or x.session.eng.phase_at(x.session.now()) != Phase.LOW_ROAST:
                continue
            if air(sl) and air(x) and not air(sl) & air(x):
                continue   # each has its own oven probe: another oven
            roasting.append(self.name_of(x))
        return Kitchen(tuple(roasting))

    def _drop(self, cid: str) -> CookSession | None:
        """Take a cook out of the hub (call with `_mx` held). Since the radio moved to the hub, a
        session has nothing of its own to stop; the radio is stopped only at shutdown."""
        sl = self.slots.pop(cid, None)
        if sl is None:
            return None
        sl.session.listeners.clear()
        self._roster_changed = True
        self._names_changed()
        return sl.session

    ATTENTION_FOR = timedelta(minutes=10)   # how long an alarm or warning keeps its cook flagged in the overview

    def _flag(self, sl: Slot, level: str, nid: str, t: Any) -> None:
        """Remember the newest alarm or warning of a cook, so the overview can point at it. Caller holds `_mx`."""
        if level in ("alarm", "warn"):
            sl.attention = {"level": level, "id": nid, "t": t}

    def _attention(self, sl: Slot) -> dict[str, Any] | None:
        a = sl.attention
        if a is not None and self.now() - a["t"] > self.ATTENTION_FOR:
            sl.attention = a = None
        return dict(a) if a else None

    def _cook_notice(self, sl: Slot, text: str, level: str = "info", about: tuple[str, str] | None = None,
                     **extra: Any) -> None:
        with self._mx:
            nid, now = f"{sl.cid}/h{time.monotonic_ns()}", self.now()     # one id and one time: the flag and the notice are the same event
            self._flag(sl, level, nid, now)
            rev = sl.session.activate({"id": nid.partition("/")[2], "level": level, "text": text, "t": now, **extra}, about)
            if rev is not None:
                extra["alerts_rev"] = rev
            if about:
                sl.session.notice_about[nid.partition("/")[2]] = about
                sl.session.notice_at[nid.partition("/")[2]] = now   # notice_over names the notice by id and t
            self._notices.append({"type": "notice", "id": nid, "level": level,
                                  "text": text, "t": now, **self._about(sl),
                                  **extra})

    def close(self, cid: str) -> str:
        """Stop holding a cook. Its files stay, and it can be resumed."""
        with self._mx:
            if cid not in self.slots:
                raise CookLookupError(f"no active cook {cid!r}", list(self.slots), 404)
            self._drop(cid)
        return f"closed {cid}"

    def set_session(self, s: CookSession | None) -> None:
        """Close every cook, then hold `s` alone (None: no cook)."""
        with self._mx:
            for cid in list(self.slots):
                self._drop(cid)
            self._roster_changed = True
        if s is not None:
            self.add_session(s)

    # ------------------------------------------------------------------ radio
    def start_radio(self) -> None:
        """Start the one rtl_433 if it is not running. A failure is a notice: manual entry still works."""
        if self.radio is None or (self.radio.running and self.radio.check()):
            return
        try:
            self.radio.start(self._on_radio_reading, on_watch=self._check_probes)
        except (RadioError, OSError) as e:
            logging.getLogger("roastcmd.server").warning("radio is off: %s", e)
            # `e` itself can hold a path of this computer, and anyone with the view link reads the notices (#627)
            self.notice(f"radio: {e.shown if isinstance(e, RadioError) else 'it did not start. The server log says why.'}", "alarm")
            return
        for cid in self.cook_ids():
            self._refresh_probes(cid)

    def _radio_notice(self, text: str, level: str, probe_ids: list[str] | None = None,
                      relink: dict | None = None) -> None:
        """A notice from the radio. One about probes (`probe_ids`) goes once to each active cook
        holding any of them; with none held, or about no probe, it is the hub's own."""
        extra = {"relink": relink} if relink else {}
        with self._mx:
            held = {c for p in probe_ids or () for c in self.assignments.holders(p)}
            to = [sl for cid, sl in self.slots.items() if cid in held]
            for sl in to:
                self._cook_notice(sl, text, level, **extra)
            if not to:
                self._notices.append({"type": "notice", "id": f"h{time.monotonic_ns()}", "level": level,
                                      "text": text, "t": self.now(), "cook_id": None, "cook_name": None,
                                      **extra})
            if relink:   # one notice per cook just told, or the hub's own; it is asked again every 20 min
                self._asked.setdefault(_question(relink), deque(maxlen=10)).extend(self._notices[-(len(to) or 1):])
            for sl in self.slots.values():
                sl.dirty = True  # radio.running or the open questions may have changed
            self._empty_state = 0.0  # and the no-cook State too

    def _on_radio_reading(self, r: Reading) -> None:
        """From the radio thread: to every active cook holding the probe, else to unassigned.jsonl."""
        self.radio_last[r.probe_id] = r
        with self._mx:
            to = [self.slots[c].session for c in self.assignments.holders(r.probe_id) if c in self.slots]
        if not to:
            try:
                self.radio_dir.mkdir(parents=True, exist_ok=True)
                with open(self.radio_dir / UNASSIGNED, "a", encoding="utf-8") as f:
                    f.write(json.dumps(reading_to_dict(r)) + "\n")
            except OSError:
                pass
            return
        for s in to:  # one cook failing must not cost the next cook sharing an air probe its reading
            try:
                s.ingest_reading(r)
            except Exception as e:
                print(f"  ! radio reading for {s.cid}: {type(e).__name__}: {e}")

    def _check_probes(self) -> None:
        # the radio first: a cook's own check failing must not keep the radio notice from coming
        if self.radio is not None:
            try:
                with self._mx:
                    started = [self.slots[c].session.radio_started for c in self._active_others()
                               if self.assignments.probes_of(c) and self.slots[c].session.radio_started is not None]
                self.radio.check_silence(min(started) if started else None)
            except Exception:
                logging.getLogger("roastcmd.server").exception("radio silence check failed")
        for s in self.sessions:
            s.check_probes()

    def _refresh_probes(self, cid: str) -> None:
        """Tell a cook which radio probes it holds now."""
        s = self.find(cid)
        if s is None or self.radio is None:
            return
        roles = self.radio.roles()
        held = {p: roles[p] for p in roles if p in set(self.assignments.probes_of(cid))}
        s.expect_probes(held, self.radio.labels(), self.now() if self.radio.running else None,
                        self.assignments.released(cid), ble=self.radio.bluetooth_probes())

    def _probe_names(self) -> dict[str, dict[str, str]]:
        """What each active cook calls the probes it shows: read it before a probe moves, and never under the hub lock
        (it takes cooks' locks, and a cook calls the hub while it holds its own)."""
        return {s.cid: s.probe_names() for s in self.sessions}

    def _active_others(self, cid: str | None = None) -> set[str]:
        """Active cooks other than `cid` that are not done (a done cook is closed when one starts)."""
        now = self.now()
        return {c for c, sl in self.slots.items() if c != cid and sl.session.eng.phase_at(now) != Phase.DONE}

    def _probe_claims(self, body: dict) -> list[tuple[str, str]]:
        """[(probe_id, how)] for a new cook, how = "take" | "move" | "share". With no `probes`, the
        only cook gets every mapped probe; with other cooks running it must name them."""
        names, move, share = body.get("probes"), _ids(body.get("move"), "move"), _ids(body.get("share"), "share")
        if self.radio is None:
            if names or move or share:
                raise ValueError("probes: the radio is off (start the server with --radio)")
            return []
        roles = self.radio.roles()
        others = self._active_others()
        if names is None:
            if others:
                raise ValueError(f"probes: another cook is running ({', '.join(sorted(others))}): name this "
                                 f"cook's probes ({', '.join(roles) or 'none mapped'}), or [] for none")
            names = list(roles)
        names = _ids(names, "probes")
        for pid in [*names, *move, *share]:
            if pid not in roles:
                raise ValueError(f"probes: unknown probe {pid!r} (data/probes.json has "
                                 f"{', '.join(roles) or 'none'})")
        if not set(move) | set(share) <= set(names):
            raise ValueError("move and share may only name probes that are in probes")
        claims = []
        for pid in names:
            held = [c for c in self.assignments.holders(pid) if c in others]
            if not held:
                claims.append((pid, "take"))
            elif pid in move:
                claims.append((pid, "move"))
            elif pid in share and roles[pid] == "ambient":
                claims.append((pid, "share"))
            elif pid in share:
                raise ValueError(f"probes: {pid} is a meat probe and is in cook {held[0]}: a meat probe can "
                                 "be in one cook only (move it instead)")
            else:
                raise ProbeConflict(f"probes: {pid} is in cook {held[0]}: say to move it, or for an oven air "
                                    "probe to share it")
        return claims

    def _give(self, pid: str, cid: str, how: str, t: datetime) -> list[str]:
        """Assign a probe to a cook; returns the cooks that lost it. "share" keeps other active holders."""
        lost = [c for c in self.assignments.holders(pid) if c != cid and (how != "share" or c not in self.slots)]
        for c in lost:
            self.assignments.set(pid, c, False, t)
        self.assignments.set(pid, cid, True, t)
        return lost

    def assign_probe(self, pid: str, cid: str | None, action: str) -> tuple[str, list[str]]:
        """Move, share or remove one probe during a cook. Readings already logged stay where they are.
        Returns (message, the active cooks holding it now)."""
        if self.radio is None:
            raise ValueError("the radio is off (start the server with --radio)")
        roles = self.radio.roles()
        if pid not in roles:
            raise ValueError(f"unknown probe {pid!r} (data/probes.json has {', '.join(roles) or 'none'})")
        if action not in ("move", "share", "remove"):
            raise ValueError("action must be move, share or remove")
        t, called = self.now(), self._probe_names()
        with self._mx:
            before = self.assignments.holders(pid)
            name = self.radio.names().get(pid, pid)
            if action == "remove":
                if cid is not None and cid not in before:
                    raise ValueError(f"{pid} is not in cook {cid}")
                for c in [cid] if cid else before:
                    self.assignments.set(pid, c, False, t)
            else:
                if cid is None:
                    raise ValueError(f"{action} needs a cook_id")
                self.resolve(cid)
                if action == "share" and roles[pid] != "ambient":
                    held = [c for c in before if c in self.slots and c != cid]
                    if held:
                        raise ValueError(f"{pid} is a meat probe and is in cook {held[0]}: a meat probe can be "
                                         "in one cook only (move it instead)")
                self._give(pid, cid, action, t)
            now_held = [c for c in self.assignments.holders(pid) if c in self.slots]
        for c in set(before) | set(now_held):
            self._refresh_probes(c)
        msg = f"{first_word(name, pid)} " + (f"now in {', '.join(now_held)}" if now_held else "is unassigned")
        for c in [c for c in before if c not in self.assignments.holders(pid) and c in self.slots]:
            note = self._tell_moved(c, pid, called.get(c, {}).get(pid, name), now_held[0] if now_held else None)
            if action == "remove" and roles[pid] == "meat":
                msg += ". " + note
        return msg, now_held

    def _tell_moved(self, cid: str, pid: str, name: str, to: str | None) -> str:
        """A notice on the cook that lost a probe, so the person watching it knows why it went quiet."""
        with self._mx:
            sl = self.slots.get(cid)
            other = self.name_of(self.slots[to]) if to in self.slots else to
            mine = (self.tag_of(sl) or sl.name) if sl else cid
            meat = self.radio is not None and self.radio.roles().get(pid) == "meat"
        where = f"moved to {other}" if to else "was removed"
        text = f"{first_word(name, pid)} {where}. " + (f"{mine}'s pull no longer waits for that probe: check that spot "
                                    "by hand before you pull." if meat else "This cook no longer gets its readings.")
        if sl is not None:
            self._cook_notice(sl, text, "warn" if meat else "info", about=("lost", pid))
        return text

    def _on_event(self, sl: Slot, ev: dict) -> None:
        with self._mx:
            if ev["type"] == "readings":
                sl.readings.extend(ev["readings"])
                # a reading that reaches the pull must sound the alarm, and a typed one may answer it: neither waits for
                # the next forecast
                if ev.get("pull_reached") or any(r.source == "manual" for r in ev["readings"]):
                    sl.predict_now = True
            elif ev["type"] == "notice":
                extra = {k: ev[k] for k in ("pull_alarm", "step_alert", "moved_probe", "moved_at", "confirmed_probe", "door_dip", "pull_next", "alerts_rev") if k in ev}
                self._flag(sl, ev["level"], f"{sl.cid}/{ev['id']}", ev["t"])
                self._notices.append({"type": "notice", "id": f"{sl.cid}/{ev['id']}", "level": ev["level"],
                                      "text": ev["text"], "t": ev["t"], **self._about(sl), **extra})
                if STEP_PHASES.get(extra.get("step_alert"), (None,))[0] == Phase.REST:
                    sl.dirty = sl.predict_now = True   # the pages' text and the rest note change with the alarm, not up to 30 s later
            elif ev["type"] == "alarm_over":
                self._notices.append({**ev, "cook_id": sl.cid})
            elif ev["type"] == "notice_over":
                self._notices.append({"type": "notice_over", "id": f"{sl.cid}/{ev['id']}", "t": ev["t"], "cook_id": sl.cid})
            else:
                sl.dirty = True
                if ev.get("reason") in ("event", "plan", "undo"):
                    sl.predict_now = True
                if ev.get("reason") == "undo":
                    sl.dirty = sl.resend = True
                    sl.last_undo = time.monotonic()

    def heard(self, full: bool = False) -> dict[str, Any]:
        """The devices the radio hears that send a temperature, ours first (#114). Without the control key only our own
        are listed, with a count of the others, because their ids are the neighbors' (as in the raw log export).
        Without a radio the list is empty and says so."""
        r = self.radio
        rows = r.heard_devices() if r is not None else []
        ours = [d for d in rows if d["ours"]]
        missing = r.not_heard(ours) if r is not None else []

        def with_probes(d: dict) -> dict:
            """The probes each of our transmitters feeds, with what they read and who holds them."""
            d["probes"] = [
                {"probe_id": a.probe_id, "probe": a.probe, "label": a.label, "role": a.role.value,
                 "cook_ids": self.assignments.holders(a.probe_id),
                 "temp_f": self.radio_last[a.probe_id].temp_f if a.probe_id in self.radio_last else None,
                 "read_at": self.radio_last[a.probe_id].t.isoformat() if a.probe_id in self.radio_last else None}
                for a in (r.probe_map.assignments if d["ours"] and r.probe_map is not None else ())
                if a.model == d["model"] and (a.id is None or str(a.id) == d["device_id"])]
            return d
        for d in rows:
            d["probes"] = []
            # the probes on it without a name, for a page that may give them one
            d["unnamed"] = r.unnamed(d["model"], d["device_id"]) if full else []
        for d in (*ours, *missing):
            with_probes(d)
        # worst first: a mapped transmitter never heard, then lost, weak, connected; among equals one with a hint
        rank = {"not_heard": 0, "lost": 1, "weak": 2, "connected": 3}
        cands = [*missing, *ours]
        worst = min(cands, key=lambda d: (rank[d["status"]], d["hint"] is None, -d["seconds_since"]), default=None)
        return {"radio": r is not None, "running": bool(r and r.running), "full": full,
                "devices": rows if full else [*ours],
                # for the dashboard card. `ours` counts the transmitters in the probe map, heard or not; "connected" means the
                # transmitter is heard, not that a probe is plugged in. `radio_silent`: rtl_433 itself has printed nothing.
                "summary": {"ours": len(cands), "others": len(rows) - len(ours),
                            **{k: sum(1 for d in cands if d["status"] == k) for k in rank},
                            "radio_silent": bool(r and r.silent_since),
                            "start_error": getattr(r, "start_error", None),   # why the radio is not running: the probe map (#584)
                            "receiver_error": getattr(r, "receiver_error", None),   # the USB receiver can't be used (#274)
                            # what is wrong with it, in the words of the notice (#312); null while receiver_error is
                            "receiver_message": (RECEIVER_WORDS.get(getattr(r, "receiver_kind", ""), RECEIVER_WORDS["other"])[0]
                                                 if getattr(r, "receiver_error", None) is not None else None),
                            "worst": None if worst is None else {k: worst[k] for k in ("transport", "model", "device_id", "name", "status", "hint")}},
                "unheard": missing,
                "others": len(rows) - len(ours)}

    def name_probe(self, body: dict) -> tuple[str, str]:
        """Name a probe of a heard transmitter (#114): {model, device_id, probe, confirm: true} with either a new `name` and
        `role`, or `probe_id` to give it an existing name. Returns (probe_id, message). ValueError for a bad body,
        LookupError when the radio is off, NameRefused when it does not fit what is there now."""
        model, dev, n = body.get("model"), body.get("device_id"), body.get("probe")
        pid, name, role = body.get("probe_id"), body.get("name"), body.get("role")
        if body.get("confirm") is not True:
            raise ValueError("Confirm that this transmitter is yours.")
        if not isinstance(model, str) or not isinstance(dev, str) or type(n) is not int:
            raise ValueError("model (text), device_id (text) and probe (number) are required")
        if not all(v is None or isinstance(v, str) for v in (pid, name, role)):
            raise ValueError("probe_id, name and role must be text")
        if self.radio is None:
            raise LookupError("The radio is off.")

        def held() -> dict[str, str]:   # called with _mx held; a done cook holds nothing back
            return {p: self.name_of(self.slots[cid]) for cid in self._active_others() for p in self.assignments.probes_of(cid)}
        pid, msg = self.radio.name_probe(model, dev, n, probe_id=pid, name=name or "", role=role, held=held, guard=self._mx)
        with self._mx:
            self.radio_last.pop(pid, None)   # read by the transmitter that had the name before
            for sl in self.slots.values():
                sl.dirty = True
            self._empty_state = 0.0
        return pid, msg

    def answer_relink(self, body: dict) -> str:
        """Answer the radio's question after a battery change: {model, old_id, new_id, accept}.
        ValueError for a bad body; LookupError when the radio is off or the question is not open."""
        if not isinstance(body.get("accept"), bool):
            raise ValueError("accept must be true or false")
        ids = {k: body.get(k) for k in ("model", "old_id", "new_id")}
        if not all(isinstance(v, (str, int)) and str(v) for v in ids.values()):
            raise ValueError("model, old_id and new_id are required")
        if self.radio is None:
            raise LookupError("the radio is off")
        try:  # not under _mx: the relinker calls back into the hub while holding its own lock
            msg = self.radio.answer_relink(body["accept"], str(ids["model"]), str(ids["old_id"]),
                                           str(ids["new_id"]))
            with self._mx:   # its alarms stop on every screen (#507); a refused answer raised above
                for n in self._asked.pop(_question(ids), ()):
                    self._send_silence({"cook_id": n["cook_id"], "id": n["id"], "t": n["t"], "answered": True})
            return msg
        finally:
            with self._mx:
                for sl in self.slots.values():
                    sl.dirty = True  # the open questions in State changed

    def notice(self, text: str, level: str = "info", cook_id: str | None = None,
               about: tuple[str, str] | None = None) -> None:
        s = self.find(cook_id) if cook_id else None
        if s is not None:
            s.notice(text, level, about)
            return
        with self._mx:
            self._notices.append({"type": "notice", "id": f"h{time.monotonic_ns()}", "level": level,
                                  "text": text, "t": self.now(), "cook_id": None, "cook_name": None})

    # ------------------------------------------------------------------ state
    def _base_state(self, include_readings: bool) -> dict[str, Any]:
        radio = self._radio_block()
        base = {"now": self.now(), "speed": self.speed, "mode": self.mode, "can_control": False,
                "cook_id": None, "cook_name": None, "phase": Phase.SETUP.value, "oven_setpoint_f": None,
                "roast": None, "plan": None, "profile": None, "events": [], "prediction": None,
                "prediction_history": [], "probes": [], "schedule": [], "radio": radio, "peak_temp_f": None,
                "pull_alarm": None, "step_alerts": [], "alerts": [], "alerts_rev": 0, "moved_probes": [], "rest_oven": None,
                "step": None, "cookers": {}}
        if include_readings:
            base["readings"] = []
        return base

    def state(self, include_readings: bool = True, cook_id: str | None = None) -> dict[str, Any]:
        """A cook's State. With no id: the only active cook's, or the no-cook State when there is
        none; CookLookupError with two or more."""
        cid = self.resolve(cook_id)
        with self._mx:
            sl = self.slots.get(cid) if cid else None
        base = self._base_state(include_readings)
        if sl is None:
            return jsonable(base)
        s, radio = sl.session, base["radio"]
        imported = is_imported(self.store, sl.cid)   # its oven ids are another computer's: never name a local oven for them
        radio["relink"] = self._questions(sl.cid)
        with s.lock:
            now = s.now()
            eng = s.eng
            phase = eng.phase_at(now)
            pred = s.prediction
            radio.update(last_packet=s.radio_last_packet)
            base.update(
                now=now, cook_id=s.cid, cook_name=self.name_of(sl), phase=phase.value,
                oven_setpoint_f=self._setpoint(eng, now, phase),
                roast=roast_to_dict(eng.roast), plan=plan_to_dict(eng.plan),
                profile=profiles.display_info(eng.roast, eng.plan),
                events=[event_to_dict(e) for e in eng.events],
                prediction=pred.to_dict() if pred else None,
                prediction_history=list(s.prediction_history),
                probes=s.probes(now), schedule=schedule_for(eng, pred),
                peak_temp_f=(pred.fitted_params.get("peak_temp_f") if pred else None),
                pull_alarm=active_alarm(s.pull_alarms), step_alerts=sorted(s.steps_up),
                moved_probes=[{"probe_id": m.probe_id, "t": m.t, "from_f": m.from_f, "to_f": m.to_f}
                              for m in s.probes_in_doubt(now).values()],
                **self._alerts_of(sl, s.active_alerts(now)),
                rest_oven=eng.rest_oven(now), step=current_step(eng, now, pred),
                cookers={} if imported else self.cookers.for_plan(eng.plan.cookers))
            if include_readings:
                base["readings"] = [reading_to_dict(r) for r in eng.readings]
        return jsonable(base)

    def _alerts_of(self, sl: Slot, active: tuple[int, tuple[dict[str, Any], ...]]) -> dict[str, Any]:
        """A cook's active alerts (#561) as the pages get them: each is its notice, with its age in real seconds. Takes only
        what one reading of the slots gives, so it is safe with the cook's lock held."""
        rev, alerts = active
        about, now = self._about(sl), time.monotonic()
        return {"alerts_rev": rev, "alerts": [
            {**{k: v for k, v in a.items() if k not in ("about", "at")}, "id": f"{sl.cid}/{a['id']}", **about,
             "alerts_rev": rev, "age_s": round(max(0.0, now - a["at"]), 1),
             **({} if (a["id"], a["t"]) in sl.told else {"pending": True})} for a in alerts]}

    def _radio_block(self, cook_id: str | None = None) -> dict[str, Any]:
        """The radio, with its open battery-change questions (see `_questions`)."""
        r = self.radio
        return {"enabled": r is not None, "running": bool(r and r.running),
                "gain": r.gain if r else None, "last_packet": r.last_packet if r else None,
                "silent_since": r.silent_since if r else None,
                "relink": self._questions(cook_id)}

    def _questions(self, cook_id: str | None) -> list[dict[str, Any]]:
        """Open battery-change questions. For a cook: those about probes it holds, and those about
        probes no active cook holds. Without one: all."""
        if self.radio is None:
            return []
        qs = self.radio.pending()  # before _mx: the relinker's lock comes first
        if cook_id is None or not qs:
            return qs
        with self._mx:
            def held_by(q):
                return {c for p in q["probe_ids"] for c in self.assignments.holders(p) if c in self.slots}
            return [q for q in qs if not held_by(q) or cook_id in held_by(q)]

    @staticmethod
    def _setpoint(eng: CookEngine, now: datetime, phase: Phase) -> float | None:
        sp = eng.plan.low_oven_f if phase == Phase.SETUP else None
        for e in eng.events:
            if e.t <= now and e.oven_setpoint_f is not None:
                sp = e.oven_setpoint_f
        return sp

    def _headline(self, sl: Slot) -> dict[str, Any]:
        s = sl.session
        with s.lock:
            now = s.now()
            eng, pred = s.eng, s.prediction
            phase = eng.phase_at(now)
            probes = s.probes(now)
            meat = [p["last_temp_f"] for p in probes if p["role"] == "meat" and not p["stale"]
                    and p["last_temp_f"] is not None]
            oven = [p["last_temp_f"] for p in probes if p["role"] == "ambient" and not p["stale"]
                    and p["last_temp_f"] is not None]
            return jsonable({
                "cook_id": s.cid, "phase": phase.value,
                "profile": profiles.display_info(eng.roast, eng.plan),
                "meat_f": min(meat) if meat else None, "oven_f": oven[-1] if oven else None,
                "oven_setpoint_f": self._setpoint(eng, now, phase), "pull_temp_f": eng.plan.pull_temp_f,
                "serve_temp_f": planner.serve_target_f(eng.plan, eng.roast.cut), "status": pred.status if pred else None,
                "pull_time": pred.pull_time if pred else None,
                "pull_due": pred.fitted_params.get("pull_due") if pred and phase == Phase.LOW_ROAST else None,
                "dinner_ready_time": pred.dinner_ready_time if pred else None,
                "probe_ids": list(s.radio_expected)})

    def overview(self, busy_wait_s: float = 0.5) -> dict[str, Any]:
        """Active cooks with their headline numbers, and unfinished cooks that could be resumed.
        A cook busy forecasting for longer than `busy_wait_s` shows its last numbers."""
        with self._mx:
            slots = list(self.slots.values())
        cooks = []
        for sl in slots:
            if sl.session.lock.acquire(timeout=busy_wait_s):
                try:
                    sl.headline = self._headline(sl)
                finally:
                    sl.session.lock.release()
            with self._mx:
                attention = self._attention(sl)
            cooks.append({**(sl.headline or {  # busy since it started: nothing measured to show yet
                "cook_id": sl.cid, "phase": None, "profile": None, "meat_f": None,
                "oven_f": None, "oven_setpoint_f": None, "pull_temp_f": None, "serve_temp_f": None, "status": None,
                "pull_time": None, "pull_due": None, "dinner_ready_time": None, "probe_ids": []}),
                          "name": self.name_of(sl), "tag": self.tag_of(sl) or None, "attention": jsonable(attention)})
        active = {sl.cid for sl in slots}
        probes = []
        if self.radio is not None:
            labels = self.radio.labels()
            for pid, role in self.radio.roles().items():
                last = self.radio_last.get(pid)
                probes.append({"probe_id": pid, "role": role, "label": labels.get(pid, ""),
                               "cook_ids": [c for c in self.assignments.holders(pid) if c in active],
                               "last_seen": last.t if last else None,
                               "last_temp_f": last.temp_f if last else None})
        return jsonable({"now": self.now(), "speed": self.speed, "mode": self.mode, "can_control": False,
                         "radio": self._radio_block(), "probes": probes, "cooks": cooks,
                         "resumable": [c for c in unfinished_cooks(self.store, self.now()) if c not in active]})

    # ------------------------------------------------------------------ push loop
    def broadcast(self, payload_by_ctl: dict[bool, str], cook: str | None = None, everyone: bool = False) -> None:
        """Queue a message for the sockets of `cook` (plus bare sockets while it is the only cook);
        with `everyone`, for every socket; with neither, for bare sockets."""
        single = len(self.slots) == 1 and cook in self.slots
        for ws, c in list(self.clients.items()):
            if everyone or c.cook == cook or (c.cook is None and single):
                try:
                    c.q.put_nowait(payload_by_ctl[c.ctl])
                except asyncio.QueueFull:
                    self.clients.pop(ws, None)

    def catch_up(self, c: Client) -> None:
        """A page that reconnects gets State for its own cook only. For the others, name every step alert that is not
        up, in case the page still shows one that ended while it was away."""
        with self._mx:
            others = [sl for sl in self.slots.values() if sl.cid != c.cook]
        if c.cook is None:   # the only cook's page, or about to be sent away
            return
        for sl in others:
            for kind in sorted(set(STEP_PHASES) - sl.session.steps_up):
                c.q.put_nowait(dumps({"type": "alarm_over", "step_alert": kind, "cook_id": sl.cid}))
            c.q.put_nowait(self._alerts_message(sl, sl.session.active))

    def _alerts_message(self, sl: Slot, active: tuple[int, tuple[dict[str, Any], ...]]) -> str:
        return dumps({"type": "alerts", "cook_id": sl.cid, **self._alerts_of(sl, active)})

    def tell_silences(self, c: Client) -> None:
        """A page that reconnects may still ring for an alarm that was silenced while it was away."""
        with self._mx:
            silences = [*self._silences, *self._answered]
        for m in silences:
            c.q.put_nowait(dumps(m))

    def tell_overs(self, c: Client) -> None:
        """A page that reconnects may still show a warning that ended while it was away. A page that never had it ignores this."""
        with self._mx:
            overs = list(self._overs)
        for m in overs:
            c.q.put_nowait(dumps(m))

    def _keep_recent(self, n: dict) -> None:
        """Remember a notice that was just sent, for pages that connect later. The end of an alert forgets it."""
        now = time.monotonic()
        with self._mx:
            for at, x in self._recent:
                if now - at >= RECENT_S and x["cook_id"] in self.slots:   # too old to be sent again: forget what it depends on
                    self.slots[x["cook_id"]].session.notice_about.pop(x["id"].partition("/")[2], None)
                    self.slots[x["cook_id"]].session.notice_at.pop(x["id"].partition("/")[2], None)
            self._recent = [(at, x) for at, x in self._recent if now - at < RECENT_S]
            if n["type"] == "notice":
                self._recent.append((now, n))
            elif n["type"] == "notice_over":
                self._recent = [(at, x) for at, x in self._recent if (x["id"], x["t"]) != (n["id"], n["t"])]
            else:
                key = "pull_alarm" if "pull_alarm" in n else "step_alert"
                self._recent = [(at, x) for at, x in self._recent
                                if x["cook_id"] != n["cook_id"] or x.get(key) != n[key]]

    def _still_holds(self, n: dict, st: dict[str, Any]) -> bool:
        """Whether a cook's warning is still true, by the State its page was just sent."""
        if n.get("step_alert"):
            return n["step_alert"] in st["step_alerts"]
        if n.get("moved_probe"):
            return any(m["probe_id"] == n["moved_probe"] and m["t"] == jsonable(n["moved_at"]) for m in st["moved_probes"])
        s = self.find(n["cook_id"])
        kind, what = (s.notice_about.get(n["id"].partition("/")[2]) if s else None) or ("", "")
        if kind == "quiet":
            return any(p["probe_id"] == what and p["stale"] for p in st["probes"])
        if kind == "lost":
            return n["cook_id"] not in self.assignments.holders(what)
        if kind == "once":
            return False
        if kind == "noreading":
            return bool(s and s.no_readings_up)
        return kind != "phase" or st["phase"] == what

    def send_recent(self, c: Client, st: dict[str, Any], since: float) -> None:
        """What a page that just connected has missed (#470). `st` is the State it was sent, `since` when that was asked for.

        Notices sent since then came while the page was connecting: it gets them as every other page did. Of the older
        ones it gets its own cook's warnings that still hold, each text once, with their age (`age_s`), so that the page
        shows the banner for the time that is left and plays no sound. Called on the server loop right after the
        socket joins `clients`, with no await between, so a tick sends a notice either before (it is here) or after."""
        now, texts, out = time.monotonic(), set(), []
        with self._mx:
            recent = list(self._recent)
            mine = self.slots.get(st["cook_id"])
            about = self._about(mine) if mine else {}   # the name may have changed since the notice was sent
        for at, n in reversed(recent):
            if at >= since:
                out.append(n)
            elif (n["level"] == "warn" and st["cook_id"] and n["cook_id"] == st["cook_id"] and now - at < RECENT_S
                  and n["text"] not in texts and self._still_holds(n, st)):
                out.append({**n, **about, "age_s": round(now - at, 1)})
            else:
                continue
            texts.add(n["text"])
        for n in reversed(out):
            c.q.put_nowait(dumps(n))

    def _send_away(self, c: Client, ws, text: str, code: int) -> None:
        """Tell a socket which cooks there are, then close it."""
        m = dumps({"type": "cooks", "cook_ids": self.cook_ids(), "message": text})
        self.clients.pop(ws, None)
        c.close_code = code
        try:
            c.q.put_nowait(m)
            c.q.put_nowait(None)  # None: the sender closes the socket
        except asyncio.QueueFull:  # a stuck client: close it now rather than leave it open, silent
            asyncio.get_running_loop().create_task(self._close_ws(ws, code))

    @staticmethod
    async def _close_ws(ws, code: int) -> None:
        try:
            await ws.close(code=code)
        except Exception:  # already gone
            pass

    def _settle_roster(self) -> None:
        """After cooks were added or closed: sockets of a closed cook, and bare sockets once two
        or more cooks are active, get the list of cooks and are closed."""
        with self._mx:
            self._roster_changed = False
            ids = set(self.slots)
        for ws, c in list(self.clients.items()):
            if c.cook is None and len(ids) > 1:
                self._send_away(c, ws, f"{len(ids)} cooks are active: open one", 4409)
            elif c.cook is not None and c.cook not in ids:
                self._send_away(c, ws, f"cook {c.cook} is no longer active", 4404)
        if not ids:
            self._empty_state = 0.0  # push the no-cook State to bare sockets now

    async def _push_state(self, sl: Slot) -> None:
        """Send a cook's State to its pages: after an undo as a snapshot, with every reading, so that the undone one goes."""
        full = sl.resending
        try:
            sl.dirty = sl.resend and not full   # an undo since this push was planned: a snapshot follows it
            sl.last_state = time.monotonic()
            if full:
                with self._mx:   # those waiting to be sent will be in the snapshot, or are undone; later ones follow it (one may be in both)
                    sl.resend, sl.readings = False, []
            st = await asyncio.to_thread(self.state, full, sl.cid)
            if self.slots.get(sl.cid) is not sl:
                return
            out = {}
            for ctl in (False, True):
                st["can_control"] = ctl
                out[ctl] = dumps({"type": "snapshot" if full else "state", "state": st})
            self.broadcast(out, cook=sl.cid)
            full = False
        except CookLookupError:
            pass
        finally:
            sl.resend = sl.resend or full   # not sent: the next push tries again
            sl.pushing = sl.resending = False

    def resend_if_undone(self, cook_id: str | None, since: float) -> None:
        """An undo while a page was connecting: its snapshot may have the undone reading, and the one sent for the undo may
        have missed it. Send another."""
        with self._mx:
            sl = self.slots.get(cook_id) if cook_id else None
            if sl is not None and sl.last_undo >= since:
                sl.resend = sl.dirty = True

    def _push_empty(self) -> None:
        self._empty_state = time.monotonic()
        st = self._base_state(False)
        out = {}
        for ctl in (False, True):
            st["can_control"] = ctl
            out[ctl] = dumps({"type": "state", "state": st})
        self.broadcast(out)

    def _predict_due(self, sl: Slot) -> bool:
        s = sl.session
        if sl.predicting:
            return False
        if sl.predict_now:
            return True
        if s.eng.phase_at(s.now()) == Phase.DONE and not s.eng.rest_rising(s.now()):
            return False
        if self.mode == "live":
            return time.monotonic() - sl.last_pred_real >= LIVE_PREDICT_EVERY_S
        return sl.last_pred_virtual is None or s.now() - sl.last_pred_virtual >= VIRTUAL_PREDICT_EVERY

    async def _predict(self, sl: Slot) -> None:
        try:
            await asyncio.to_thread(sl.session.predict)
        except Exception as e:  # engine trouble must not kill the server
            self.notice(f"prediction failed: {type(e).__name__}: {e}", "warn", sl.cid, about=("once", ""))
        finally:
            sl.predicting = False

    def _tick(self) -> None:
        with self._mx:
            notices, self._notices = self._notices, []
            roster = self._roster_changed
            slots = list(self.slots.values())
        for n in notices:
            m = dumps(n)
            self.broadcast({False: m, True: m}, everyone=True)
            if n.get("alerts_rev") is not None and (of := self.slots.get(n["cook_id"])):
                of.told = {*of.told, (n["id"].partition("/")[2], n["t"])}
            if n["type"] == "notice_over":
                self._overs.append(n)
            if n["type"] != "silenced":   # that ends no alert, and may name none
                self._keep_recent(n)
            if n["type"] == "notice":   # not `alarm_over` or `silenced`: they are about an alert, not one themselves
                self._notice_writer.submit(n)   # kept for the debrief and the Notifications page, off this loop: a slow disk must not delay an alarm
        for sl in slots:   # after the notices: an alert is put on the list before its notice is queued, so this has all of those
            active = sl.session.active
            if active[0] != sl.alerts_rev:
                sl.alerts_rev = active[0]
                sl.told = sl.told & {(a["id"], a["t"]) for a in sl.session.active[1]}   # forget the ones that are over
                m = self._alerts_message(sl, active)
                self.broadcast({False: m, True: m}, everyone=True)
        if roster:
            self._settle_roster()
        if not slots and time.monotonic() - self._empty_state >= STATE_HEARTBEAT_S:
            self._push_empty()
        for sl in slots:
            if sl.readings and not sl.resending and time.monotonic() - sl.last_readings >= READINGS_EVERY_S:
                sl.last_readings = time.monotonic()
                with self._mx:
                    rs, sl.readings = sl.readings, []
                kept = {id(r) for r in list(sl.session.eng.readings)}   # an undo can come before its reading was sent
                if rs := [r for r in rs if id(r) in kept]:
                    m = dumps({"type": "readings", "readings": [reading_to_dict(r) for r in rs]})
                    self.broadcast({False: m, True: m}, cook=sl.cid)
            self._check_steps(sl)
            if sl.resend and sl.dirty and not sl.pushing:   # before the forecast, which can hold the cook's lock for seconds
                sl.pushing = sl.resending = True
                asyncio.create_task(self._push_state(sl))
            if not (sl.resending or sl.resend and sl.dirty) and self._predict_due(sl):   # not dirty: the snapshot failed, go on
                sl.predicting, sl.predict_now = True, False
                sl.last_pred_real, sl.last_pred_virtual = time.monotonic(), sl.session.now()
                asyncio.create_task(self._predict(sl))
            if not sl.pushing and (sl.dirty or time.monotonic() - sl.last_state >= STATE_HEARTBEAT_S):
                sl.pushing, sl.resending = True, sl.resend
                asyncio.create_task(self._push_state(sl))

    def _check_steps(self, sl: Slot) -> None:
        """The alerts after the pull, on every tick: they must not wait for the next forecast or reading."""
        try:
            sl.session.check_steps(wait=False)
            sl.session.check_readings(wait=False)
        except Exception as e:  # one cook's trouble must not stop the others; say so once, not on every tick
            if not sl.steps_failed:
                sl.steps_failed = True
                self.notice(f"the rest and sear alerts are not working: {type(e).__name__}: {e}. Watch the times "
                            "on the screen.", "warn", sl.cid)

    async def run(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self._tick()
            except Exception as e:  # keep pushing whatever happens
                print(f"  ! push loop: {type(e).__name__}: {e}")

    # ------------------------------------------------------------------ commands
    def silence(self, args: dict, cook_id: str | None) -> str:
        """Stop one alarm on every screen: the notice with this `id` and `t`, and every repeat of its `pull_alarm`.

        `cook_id` is the cook of the alarm: None for one about no cook, and it may have been closed since. The server
        does not look the notice up: pages stop only an alarm that matches, so an old or unknown one changes nothing."""
        which = {k: args[k] for k in ("id", "t", "pull_alarm") if args.get(k) is not None}
        if not ("pull_alarm" in which or {"id", "t"} <= set(which)):
            raise ValueError("name the alarm: its notice's id and t, or its pull_alarm")
        if not all(isinstance(v, str) and len(v) <= 200 for v in which.values()):
            raise ValueError("id, t and pull_alarm must be short text")
        snooze = args.get("snooze_min")   # Not yet at the pull question: quiet for this long, on every screen, then it asks again
        if snooze is not None:
            if "pull_alarm" not in which or isinstance(snooze, bool) or not isinstance(snooze, (int, float)) or not 0 < snooze <= 60:
                raise ValueError("snooze_min is minutes from 0 to 60, for a pull alarm")
            which["snooze"] = True
        with self._mx:
            self._send_silence({"cook_id": cook_id, **which})
            sl = self.slots.get(cook_id) if cook_id else None
        if sl is not None:
            sl.session.hush_alert((which.get("id") or "").partition("/")[2], which.get("t"), which.get("pull_alarm"))
        s = self.find(cook_id) if cook_id and "pull_alarm" in which else None   # last: a forecast may hold the cook's lock
        if s is None:
            return "alarm silenced"
        return s.silence_alarm(which["pull_alarm"]) if snooze is None else s.silence_alarm(which["pull_alarm"], float(snooze))

    def _send_silence(self, about: dict) -> None:
        """Tell every screen, and the pages that connect later. The caller holds `_mx`."""
        m = {"type": "silenced", **about}
        (self._answered if about.get("answered") else self._silences).append(m)
        self._notices.append(m)   # in line with the notices, so that it cannot overtake its own alarm

    def command(self, cmd: str, args: dict, t: datetime | None, cook_id: str | None = None) -> str:
        cid = self.resolve(cook_id)
        s = self.find(cid) if cid else None
        if s is None and cid is not None:  # closed between the two lookups
            raise CookLookupError(f"no active cook {cid!r}", self.cook_ids(), 404)
        if s is None:
            raise ValueError("no active cook (start one on the setup page)")
        now = s.now()
        t = _aware(t) if t else now
        check_when(t, now)
        sp = args.get("setpoint_f")
        sp = None if sp is None else float(sp)
        if cmd == "pull" and args.get("prompt"):
            preheat = args.get("preheat")   # what the question on that screen said (#644)
            if preheat is not None and not isinstance(preheat, bool):
                raise ValueError("preheat must be true or false")
            return " ".join(s.pull_from_prompt(t, preheat))   # the question at the pull temp: Yes or Earlier (#586)
        if cmd in PHASE_CMDS:
            return " ".join(s.phase_change(PHASE_CMDS[cmd], t, sp))
        if cmd == "setpoint":
            if sp is None:
                raise ValueError("setpoint needs setpoint_f")
            return s.set_setpoint(sp, t)
        if cmd == "door":
            return s.door(t)
        if cmd == "confirm_probe":
            return s.confirm_probe(str(args["probe_id"]))   # about the probe as it is now: `t` is not used
        if cmd == "reading":
            key = str(args.get("probe", "m"))
            if key not in PROBES:
                raise ValueError(f"unknown probe {key!r} (m, m2 or o)")
            msg = s.add_reading(key, float(args["temp_f"]), t)
            return "ok" + (f" {msg}" if msg else "")
        if cmd == "dinner":
            raw = str(args["time"])
            try:
                dt = _aware(datetime.fromisoformat(raw))
            except ValueError:
                dt = parse_clock(raw, now)
            return s.set_dinner(dt)
        if cmd == "pulltemp":
            return s.set_pull_temp(float(args["temp_f"]))
        if cmd == "servetemp":
            return s.set_serve_temp(float(args["temp_f"]))
        if cmd == "undo":
            return s.undo()
        if cmd == "silence":
            return self.silence(args, cid)
        raise ValueError(f"unknown command {cmd!r}")

    def last_cooker(self) -> str | None:
        """The cooker the newest cook that names one roasted in, or the one its data was moved to. Setup starts with it."""
        homes, saved = self.cookers.homes(), {c.id for c in self.cookers.list()}
        for _, used in reversed(cooks_with_cookers(self.store)):
            if (c := homes.get(used.get(Phase.LOW_ROAST.value))) is not None and c.id in saved:
                return c.id
        return None

    def delete_cooker(self, cooker_id: str, move_to: Any = None) -> Cooker:
        """Delete a cooker and keep its cooks and runs, moved to another cooker if one is named. The hub lock keeps a
        new cook from naming it in between."""
        with self._mx:
            if move_to is not None and (move_to == cooker_id or self.cookers.get(move_to) is None):
                raise ValueError("move_to must be another saved cooker")   # before anything is deleted
            c = self.cookers.remove(cooker_id, any(cooker_id in used.values() for _, used in cooks_with_cookers(self.store)))
            if move_to is not None and cooker_id in self.cookers.homes():   # one with no data is gone: nothing to move
                self.cookers.move(cooker_id, move_to)
            return c

    def set_crew(self, cook_id: str, crew: Any) -> tuple[CrewMember, ...]:
        """Say who was on a finished cook (#221), replacing the list, imported cooks included. Only roast.json's `crew` changes.
        The hub lock keeps the cook from being resumed in between."""
        crew = check_crew(crew)   # before anything is read
        if cook_id not in self.store.list_cooks():   # an imported cook too: the crew is a label on this copy
            raise ValueError(f"there is no cook {cook_id!r} recorded on this computer")
        with self._mx:
            if cook_id in self.slots:
                raise CookBusy(f"cook {cook_id} is open. Close it first")
            try:
                events = self.store.load(cook_id)[3]
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                raise ValueError(f"cook {cook_id} can't be read: {e}") from None
            if not any(e.phase == Phase.DONE for e in events):   # not only the cooks of the last day
                raise CookBusy(f"cook {cook_id} is not finished. Mark it served first")
            self.store.save_crew(cook_id, crew)
            return crew

    def set_cooks_of(self, cooker_id: str, cooks: Any) -> Cooker:
        """Record a cooker on finished cooks, or take it off: `{cook id: {"low_roast"?: bool, "sear"?: bool}}`. All of them or,
        when one is refused, none. The hub lock keeps a cook from being resumed, and the cooker from being deleted, in between."""
        phases = {Phase.LOW_ROAST.value, Phase.SEAR.value}
        if not isinstance(cooks, dict) or not all(isinstance(w, dict) and w and phases >= w.keys() and
                                                  all(isinstance(v, bool) for v in w.values()) for w in cooks.values()):
            raise ValueError("cooks must give low_roast or sear, true or false, for each cook id")
        known, unfinished = set(own_cooks(self.store)), unfinished_cooks(self.store, self.now())
        for cid in cooks:   # the ids come from a request body: only a folder that is there is ever joined to the path
            if cid not in known:
                raise ValueError(f"there is no cook {cid!r} recorded on this computer")
        with self._mx:
            c = self.cookers.get(cooker_id)
            if c is None:
                raise NoCooker(cooker_id)
            for cid in cooks:
                if cid in self.slots:
                    raise CookBusy(f"cook {cid} is open. Close it first")
                if cid in unfinished:   # the command line may be running it
                    raise CookBusy(f"cook {cid} is not finished. Mark it served first")
            set_cooker(self.store, cooker_id, self.cookers.homes(), cooks)
            return c

    def new_cook(self, body: dict) -> str:
        """Start a cook alongside any already active."""
        now = self.now()
        plan = plan_from_body(body.get("plan") or {}, now)
        p = profiles.get_profile(plan.profile)
        roast = roast_from_dict({"cut": p.cut, "bone_in": p.bone_in, **{k: v for k, v in (body.get("roast") or {}).items() if k != "crew"}})   # crew is added after a cook
        profiles.check_cut(roast.cut)
        check_cook(roast, plan, [c.id for c in self.cookers.list()] if plan.cookers else ())
        eng = CookEngine(roast, plan)  # rejects a bad roast, so build it before anything is on disk
        called = self._probe_names()
        # One hub lock from the probe check to the assignment, so no other cook can claim the probes in
        # between, and the cook is in `slots` before it holds them: no reading falls in a gap.
        with self._mx:
            for _, c in plan.cookers:   # it may have been deleted since the check above (delete_cooker holds the same lock)
                if self.cookers.get(c) is None:
                    raise ValueError(f"cookers: there is no saved cooker {c!r}")
            claims = self._probe_claims(body)
            cid = self.store.create(roast, plan, now, str(body.get("label") or ""))
            try:
                s = CookSession(self.store, cid, eng, clock=self.clock)
            except Exception:
                shutil.rmtree(self.store.path(cid), ignore_errors=True)  # no half-made cook to resume
                raise
            self._insert(s)
            lost = [(pid, c) for pid, how in claims for c in self._give(pid, cid, how, now)]
            if self.radio is not None:
                self.assignments.choose(cid, [pid for pid, _ in claims], now)
        # Outside the hub lock: it takes cooks' locks, and a cook's lock is never held while waiting for it.
        self._settle_new(s)
        for pid, c in lost:
            if c in self.slots:
                self._tell_moved(c, pid, called.get(c, {}).get(pid, pid), cid)
        for c in {c for _, c in lost}:
            self._refresh_probes(c)
        return cid

    def _saved_cookers(self, cid: str) -> tuple[tuple[Phase, str], ...]:
        return plan_from_dict(json.loads((self.store.path(cid) / "plan.json").read_text(encoding="utf-8"))).cookers

    def resume(self, cid: str | None) -> str:
        return self.resume_cook(cid)[0]

    def resume_cook(self, cid: str | None) -> tuple[str, list[str]]:
        """Make a saved cook active again, alongside any others. A cook that is already active is left
        as it is: a second session would write to the same folder. Returns (cook id, notes about
        probes it does not get back because another active cook holds them now)."""
        cooks = self.store.list_cooks()
        cid = cid or next(reversed(own_cooks(self.store)), None)
        if not cid:
            raise ValueError("no cooks to resume")
        if cid not in cooks:
            # The id arrives in a request body. Joined to the store root unchecked, "../x" or an
            # absolute path would load, and then log readings into, a directory outside it.
            raise FileNotFoundError(f"No cook {cid!r} in {self.store.root}")
        if self.find(cid) is not None:
            return cid, []
        with _load_errors(cid):
            eng = self.store.load_engine(cid)
            bad, lost = self.store.bad_readings(cid), self.store.bad_events(cid)
        notes: dict[str, str] = {}   # probe id -> note
        with self._mx:
            with _load_errors(cid):   # before a probe is given: a cook that does not load must not hold any
                eng.plan.cookers = self._saved_cookers(cid)   # set_cooks_of may have changed them since the load
            now = self.now()
            if self.radio is not None and not self.assignments.ever_assigned(cid) and not self._active_others(cid):
                # a cook from before probes were assigned, resumed on its own: it gets every probe.
                # Any other cook gets back exactly the probes it holds in the log, even none.
                for pid in self.radio.roles():
                    self._give(pid, cid, "take", now)
            if self.radio is not None:
                roles, names = self.radio.roles(), self.radio.names()
                for pid in self.assignments.probes_of(cid):
                    held = [c for c in self.assignments.holders(pid) if c != cid and c in self.slots]
                    if held and roles.get(pid) != "ambient":  # a meat probe is in one cook only
                        self.assignments.set(pid, cid, False, now)
                        notes[pid] = (f"{first_word(names.get(pid, pid), pid)} is in cook {held[0]} now, so this cook goes on without it. "
                                      "Move it back if it belongs here.")
                for pid, t in self.assignments.released(cid).items():
                    held = [c for c in self.assignments.holders(pid) if c in self.slots]
                    if held and pid not in notes:
                        notes[pid] = f"{first_word(names.get(pid, pid), pid)} is in cook {held[0]} now, so this cook goes on without it."
            s = CookSession(self.store, cid, eng, clock=self.clock)
            self._insert(s)
        self._settle_new(s)
        for pid, text in notes.items():
            s.notice(text, "warn", about=("lost", pid))
        if bad:
            s.notice(skipped_readings([b.line for b in bad]), "warn")
        if lost:
            todo = MARK_IN if eng.phase_at(now) == Phase.SETUP else CHECK_PHASE
            s.notice(f"{todo} {skipped_events([b.line for b in lost])}", "warn")
        for name, lines in (("readings.jsonl", bad), ("events.jsonl", lost)):
            if lines:
                logging.getLogger("roastcmd.server").warning(
                    "cook %s: skipped %d damaged line(s) of %s: %s%s", cid, len(lines), name,
                    "; ".join(f"line {b.line}: {b.why}" for b in lines[:5]), "; ..." if len(lines) > 5 else "")
        return cid, list(notes.values())

    def shutdown(self) -> None:
        self._notice_writer.flush(3.0)
        self._notice_writer.stop()
        if self.driver is not None:
            self.driver.stop()
        if self.radio is not None:
            self.radio.stop()


def plan_from_body(d: dict, now: datetime) -> CookPlan:
    names = {f.name for f in fields(CookPlan)}
    kw = {k: v for k, v in d.items() if k in names and v is not None}
    if isinstance(kw.get("dinner_time"), str):
        kw["dinner_time"] = parse_dinner(kw["dinner_time"], now)
    if "cookers" in kw:   # {"low_roast": "top-oven"}, as plan.json has it
        if not isinstance(kw["cookers"], dict) or not all(isinstance(v, str) for v in kw["cookers"].values()):
            raise ValueError("cookers must give a cooker id for each phase")
        kw["cookers"] = tuple((Phase(k), v) for k, v in kw["cookers"].items())
    return profiles.plan_for(kw.pop("profile", None), **kw)


def parse_dinner(raw: str | None, now: datetime) -> datetime | None:
    if not raw:
        return None
    try:
        return _aware(datetime.fromisoformat(raw))
    except ValueError:
        dt = parse_clock(raw, now)
        return dt + timedelta(days=1) if dt < now else dt


@lru_cache(maxsize=64)
def _prior(roast_key: tuple, plan_key: tuple, oven_f: float, steered: bool):
    roast = Roast(**dict(roast_key))
    plan = CookPlan(**dict(plan_key))
    prior = planner.prior_cook_minutes(roast, plan, oven_f)
    return prior, planner.setup_range_minutes(roast, plan, oven_f, prior, steered)


@lru_cache(maxsize=64)
def _prior_pull(roast_key: tuple, plan_key: tuple, oven_f: float) -> float:
    return planner.prior_pull_temp_f(Roast(**dict(roast_key)), CookPlan(**dict(plan_key)), oven_f)


def _flag(v: str) -> bool:
    return v.strip().lower() in ("1", "true", "yes", "y", "on")


def plan_preview(q: dict[str, str], now: datetime) -> dict[str, Any]:
    """Setup-page numbers. Takes any Roast / CookPlan field, with the same defaults as POST /api/cook."""
    q = {k: v for k, v in q.items() if v != ""}

    def num(k, default=None):
        v = q.get(k)
        return default if v is None else float(v)
    weight, length, girth = num("weight_lb"), num("length_in"), num("girth_in")
    if not (weight and length and girth):
        raise ValueError("weight_lb, length_in and girth_in are required")
    ribs = q.get("ribs")
    p = profiles.get_profile(q.get("profile"))
    roast = Roast(weight_lb=weight, length_in=length, girth_in=girth,
                  bone_in=_flag(q["bone_in"]) if "bone_in" in q else p.bone_in, cut=q.get("cut", p.cut),
                  ribs=int(float(ribs)) if ribs is not None else None,
                  start_temp_f=num("start_temp_f", 38.0))
    profiles.check_cut(roast.cut)
    flags = ("cold_start", "convection", "rest_uncovered")
    plan = plan_from_body({f.name: q[f.name] if f.name in ("dinner_time", "profile") else
                           _flag(q[f.name]) if f.name in flags else float(q[f.name])
                           for f in fields(CookPlan) if f.name in q and f.name != "cookers"}, now)   # no estimate depends on the cooker
    if plan.serve_temp_f is not None:
        check_serve_temp(roast.cut, plan.serve_temp_f)
    rk = tuple(sorted(asdict(roast).items()))
    pk = tuple(sorted((k, v) for k, v in asdict(plan).items() if k != "dinner_time"))
    tgt = planner.target_pull_time(plan)

    def row(oven_f: float) -> dict[str, Any]:
        # The app only gives oven advice for a cook with a dinner time. The put-in time doesn't count on it.
        (_, p50, slow), (p10, p90) = _prior(rk, pk, float(oven_f), tgt is not None)
        put = tgt - timedelta(minutes=planner.slow_side_minutes(p50, slow)) if tgt else None
        return {"oven_f": oven_f, "p10": round(p10, 1), "p50": round(p50, 1), "p90": round(p90, 1),
                "put_in_by": put}
    main = row(plan.low_oven_f)
    table = [row(float(f)) for f in range(int(plan.oven_min_f), int(plan.oven_max_f) + 1, 10)]
    if planner.serve_target_f(plan, roast.cut) is None:
        pull, note = plan.pull_temp_f, unsafe_pull_note(roast.cut, plan.pull_temp_f)
    else:
        pull = round(_prior_pull(rk, pk, plan.low_oven_f), 1)
        text = planner.low_pull_note(roast.cut, pull)
        if pull <= planner.min_pull_f(roast.cut):
            text += f"{' ' if text else ''}The pull is never set below {pull:.0f} F, so it may be served hotter."
        note = text and Note(text, "serve-plan")
    uneven = planner.uneven_setup_note(roast.cut, plan.low_oven_f, p.low_oven_f)
    uneven = uneven and Note(uneven, "uneven-oven")
    return jsonable({"prior_minutes": {k: main[k] for k in ("p10", "p50", "p90")},
                     "put_in_by": main["put_in_by"], "table": table, "pull_temp_f": pull, "notes": [n for n in (note, uneven) if n]})


def what_if_changes(q: dict[str, str], now: datetime) -> what_if.Changes:
    """The query of a what-if. An unknown name is refused: skipping a typo would answer a question that nobody asked."""
    known = [f.name for f in fields(what_if.Changes)]
    if unknown := sorted(set(q) - {*known, "key"}):
        raise ValueError(f"there is no change {unknown[0]!r}: use {', '.join(known)}")
    out: dict[str, Any] = {}
    for k in (k for k in known if q.get(k, "") != ""):
        if k == "dinner_time":
            out[k] = parse_dinner(q[k], now)
        elif k == "rest_uncovered":
            if q[k].strip().lower() not in ("1", "true", "yes", "y", "on", "0", "false", "no", "n", "off"):
                raise ValueError("rest_uncovered must be true or false")
            out[k] = _flag(q[k])
        else:
            try:
                out[k] = float(q[k])
            except ValueError:
                raise ValueError(f"{k} must be a number, not {q[k]!r}") from None
    return what_if.Changes(**out)


# ---------------------------------------------------------------------- app

def source_link(tag: str | None = None) -> str:
    """Where this copy's source is: SOURCE_URL at the tag the build names, else at the commit it was built from (a release
    image knows its commit, not the tag it will be given), else SOURCE_URL as written."""
    tag = (os.environ.get("ROAST_SOURCE_TAG", "") if tag is None else tag).strip()
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", tag):
        return f"{SOURCE_URL.rstrip('/')}/tree/{tag}"
    commit = os.environ.get("ROAST_SOURCE_COMMIT", "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        return f"{SOURCE_URL.rstrip('/')}/tree/{commit}"
    return SOURCE_URL


def create_app(hub: Hub, web_dir: Path = WEB_DIR, assets_dir: Path = ASSETS_DIR,
               allow_hosts: list[str] | tuple[str, ...] = ()) -> FastAPI:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(hub.run())
        await asyncio.to_thread(hub.start_radio)  # listen from the start: the overview shows unassigned probes
        if hub.driver is not None:
            hub.driver.start()
        yield
        task.cancel()
        try:
            await asyncio.to_thread(simulations.stop)
        finally:
            await asyncio.to_thread(hub.shutdown)   # it ends the radio process (#620)

    app = FastAPI(title="Roast Command", lifespan=lifespan)
    app.state.hub = hub
    app.add_middleware(Guard, allow_hosts=allow_hosts)  # Host and Origin checks, security headers (guard.py)

    @app.exception_handler(BodyTooLarge)
    async def too_large(request: Request, exc: BodyTooLarge):
        return Response(dumps({"ok": False, "message": "the request body is too large"}), status_code=413,
                        media_type="application/json")

    @app.middleware("http")
    async def revalidate(request: Request, call_next):
        """Browsers must check for a newer file each time, so an update never runs with old scripts."""
        r = await call_next(request)
        r.headers.setdefault("Cache-Control", "no-cache")
        return r

    def has_key(req_key: str | None) -> bool:
        # bytes, not str: compare_digest raises TypeError on a str with a non-ASCII character, which was a 500 (#260)
        return bool(req_key) and secrets.compare_digest(req_key.encode("utf-8", "surrogatepass"), hub.key.encode("utf-8", "surrogatepass"))

    def key_of(request: Request) -> str | None:
        return request.headers.get("x-roast-key") or request.query_params.get("key")

    def j(obj: Any, status: int = 200) -> Response:
        return Response(dumps(obj), status_code=status, media_type="application/json")

    def not_found(e: CookLookupError) -> Response:
        return j({"ok": False, "message": e.message, "cook_ids": e.cook_ids}, e.status)

    async def state_response(request: Request, cook_id: str | None) -> Response:
        try:
            st = await asyncio.to_thread(hub.state, True, cook_id)
        except CookLookupError as e:
            return not_found(e)
        st["can_control"] = has_key(key_of(request))
        return j(st)

    @app.get("/api/state")
    async def get_state(request: Request):
        return await state_response(request, None)

    @app.get("/api/cooks/{cook_id}/state")
    async def get_cook_state(request: Request, cook_id: str):
        return await state_response(request, cook_id)

    @app.get("/api/overview")
    async def get_overview(request: Request):
        ov = await asyncio.to_thread(hub.overview)
        ov["can_control"] = has_key(key_of(request))
        return j(ov)

    async def body_of(request: Request) -> dict:
        return await read_json(request)  # {} for anything but a JSON object; BodyTooLarge (413) past 256 KB

    async def command_response(request: Request, cook_id: str | None) -> Response:
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        b = await body_of(request)
        cmd = str(b.get("cmd", "")).strip().lower()
        args = b.get("args") or {}
        # an alarm named by its notice may be about no cook, or about one that was closed since; a pull alarm has a cook
        one_notice = cmd == "silence" and isinstance(args, dict) and "id" in args and (cook_id or not args.get("pull_alarm"))
        try:
            cook_id = cook_id if one_notice else hub.resolve(cook_id)
        except CookLookupError as e:
            return not_found(e)
        try:
            if one_notice:
                return j({"ok": True, "message": await asyncio.to_thread(hub.silence, args, cook_id)})
            t = datetime.fromisoformat(b["t"]) if b.get("t") else None
            msg = await asyncio.to_thread(hub.command, cmd, args, t, cook_id)
        except CookLookupError as e:  # closed while the command waited
            return not_found(e)
        except (ValueError, KeyError, TypeError) as e:
            text = f"{cmd}: {e}"
            hub.notice(f"command failed: {text}", "warn", cook_id, about=("once", ""))
            return j({"ok": False, "message": text})
        return j({"ok": True, "message": msg})

    @app.post("/api/command")
    async def post_command(request: Request):
        return await command_response(request, None)

    @app.post("/api/cooks/{cook_id}/command")
    async def post_cook_command(request: Request, cook_id: str):
        return await command_response(request, cook_id)

    @app.post("/api/cooks/{cook_id}/close")
    async def post_close(request: Request, cook_id: str):
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        try:
            msg = await asyncio.to_thread(hub.close, cook_id)
        except CookLookupError as e:
            return not_found(e)
        return j({"ok": True, "message": msg})

    @app.post("/api/cook")
    async def post_cook(request: Request):
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        try:
            cid = await asyncio.to_thread(hub.new_cook, await body_of(request))
        except (ValueError, KeyError, TypeError) as e:
            return j({"ok": False, "message": str(e)}, 409 if isinstance(e, ProbeConflict) else 400)
        return j({"ok": True, "message": f"new cook {cid}", "cook_id": cid,
                  "probe_ids": list(hub.assignments.probes_of(cid))})

    @app.post("/api/probes/assign")
    async def post_assign(request: Request):
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        b = await body_of(request)
        pid, cid = b.get("probe_id"), b.get("cook_id")
        if not isinstance(pid, str) or not (cid is None or isinstance(cid, str)):
            return j({"ok": False, "message": "probe_id (text) and cook_id (text or null) are required"}, 400)
        try:
            msg, held = await asyncio.to_thread(hub.assign_probe, pid, cid, str(b.get("action", "move")))
        except CookLookupError as e:
            return not_found(e)
        except ValueError as e:
            return j({"ok": False, "message": str(e)}, 400)
        return j({"ok": True, "message": msg, "cook_ids": held})

    @app.post("/api/cook/resume")
    async def post_resume(request: Request):
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        b = await body_of(request)
        try:
            cid, notes = await asyncio.to_thread(hub.resume_cook, b.get("cook_id"))
        except CookLoadError as e:  # a ValueError, so it must come before the not-found case
            # The reply names the error, not where it came from. A bug of ours would read the same, so the
            # traceback goes in the log here (not in resume_cook: `--resume` prints the message and stays clean).
            logging.getLogger("roastcmd.server").exception("cook %s could not be loaded", b.get("cook_id"))
            return j({"ok": False, "message": str(e)}, 400)
        except (ValueError, FileNotFoundError) as e:
            return j({"ok": False, "message": str(e)}, 404)
        except (TypeError, KeyError) as e:  # the cook's files are there but do not load
            return j({"ok": False, "message": f"cook could not be loaded: {e}"}, 400)
        return j({"ok": True, "message": " ".join([f"resumed {cid}.", *notes]) if notes else f"resumed {cid}",
                  "cook_id": cid, "probe_notes": notes})

    @app.get("/api/radio/heard")
    async def get_heard(request: Request):
        return j(await asyncio.to_thread(hub.heard, has_key(key_of(request))))

    @app.get("/api/radio/models")
    async def get_radio_models():
        return j(device_models.catalog())

    @app.get("/api/about")
    async def get_about():
        return j({"version": __version__, "source": source_link()})

    @app.post("/api/radio/name")
    async def post_name(request: Request):
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        try:
            pid, msg = await asyncio.to_thread(hub.name_probe, await body_of(request))
        except NameRefused as e:
            return j({"ok": False, "message": str(e)}, 409)
        except LookupError as e:
            return j({"ok": False, "message": str(e.args[0]) if e.args else "The radio is off."}, 404)
        except ValueError as e:
            return j({"ok": False, "message": str(e)}, 400)
        return j({"ok": True, "message": msg, "probe_id": pid})

    @app.post("/api/radio/relink")
    async def post_relink(request: Request):
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        try:
            msg = await asyncio.to_thread(hub.answer_relink, await body_of(request))
        except LookupError as e:
            return j({"ok": False, "message": str(e)}, 404)
        except ValueError as e:
            return j({"ok": False, "message": str(e)}, 400)
        return j({"ok": True, "message": msg})

    @app.get("/api/profiles")
    async def get_profiles():
        return j(profiles.catalog())

    @app.get("/api/cookers")
    async def get_cookers():
        saved, last = await asyncio.to_thread(lambda: (hub.cookers.list(), hub.last_cooker()))
        return j({"cookers": [cooker_to_dict(c) for c in saved], "last_used": last})

    @app.get("/api/cookers/profiles")
    async def get_cooker_profiles():
        return j(await asyncio.to_thread(hub.cooker_runs.catalog, set(hub.cook_ids())))

    @app.get("/api/cookers/cooks")
    async def get_cooker_cooks():
        return j({"cooks": await asyncio.to_thread(
            lambda: hub.cooker_runs.past_cooks(set(hub.cook_ids()), set(unfinished_cooks(hub.store, hub.now()))))})

    async def change_cooker(request: Request, done: str, change) -> Response:
        """`change(body)` adds, edits or deletes a cooker and returns it; `done` starts the message."""
        if not has_key(key_of(request)):
            return j({"ok": False, "message": "control key required"}, 403)
        body = await body_of(request)
        try:
            c = await asyncio.to_thread(change, body)
        except NoCooker:
            return j({"ok": False, "message": "there is no such cooker"}, 404)
        except ValueError as e:
            return j({"ok": False, "message": str(e)}, 409 if isinstance(e, (CookerExists, CookBusy)) else 400)
        except OSError as e:
            return j({"ok": False, "message": f"the change could not be saved: {e.strerror}"}, 500)
        return j({"ok": True, "message": f"{done} {c.name}", "cooker": cooker_to_dict(c)})

    @app.post("/api/cookers")
    async def post_cooker(request: Request):
        return await change_cooker(request, "saved", lambda b: hub.cookers.add(b.get("name"), b.get("kind", "oven")))

    @app.post("/api/cookers/{cooker_id}")
    async def edit_cooker(cooker_id: str, request: Request):
        return await change_cooker(request, "saved", lambda b: hub.cookers.edit(cooker_id, b.get("name"), b.get("kind")))

    @app.post("/api/cookers/{cooker_id}/delete")
    async def delete_cooker(cooker_id: str, request: Request):
        return await change_cooker(request, "deleted", lambda b: hub.delete_cooker(cooker_id, b.get("move_to")))

    @app.post("/api/cookers/{cooker_id}/cooks")
    async def set_cooker_cooks(cooker_id: str, request: Request):
        return await change_cooker(request, "saved the cooks of", lambda b: hub.set_cooks_of(cooker_id, b.get("cooks")))

    @app.post("/api/cookers/{cooker_id}/move")
    async def move_cooker(cooker_id: str, request: Request):
        return await change_cooker(request, "moved the runs of", lambda b: hub.cookers.move(cooker_id, b.get("to")))

    @app.get("/api/plan_preview")
    async def get_plan_preview(request: Request):
        try:
            out = await asyncio.to_thread(plan_preview, dict(request.query_params), hub.now())
        except (ValueError, TypeError) as e:
            return j({"ok": False, "message": str(e)}, 400)
        return j(out)

    what_if_slot, what_ifs = asyncio.Semaphore(1), 0

    @app.get("/api/cooks/{cook_id}/what_if")
    async def get_what_if(request: Request, cook_id: str):
        """The forecast as it is and with some changes (what_if.py). Read only, so it needs no key."""
        nonlocal what_ifs

        def answer():
            with s.lock:        # only the copy: an alarm never waits for the forecasts
                now, eng = s.now(), what_if.copy_engine(s.eng)
            try:
                what_if.check(eng, now, changes)
            except ValueError as e:
                return j({"ok": False, "message": str(e)}, 400)
            return j({"cook_id": cook_id, **what_if.compare(eng, now, changes)})
        try:
            hub.resolve(cook_id)
            s = hub.find(cook_id)
            if s is None:       # closed a moment ago
                raise CookLookupError(f"no active cook {cook_id!r}", hub.cook_ids(), 404)
            changes = what_if_changes(dict(request.query_params), s.now())
        except CookLookupError as e:
            return not_found(e)
        except (ValueError, TypeError, OverflowError) as e:
            return j({"ok": False, "message": str(e)}, 400)
        if what_ifs >= MAX_WHAT_IFS_WAITING:
            return j({"ok": False, "message": "too many what-if questions at once. Try again in a few seconds"}, 503)
        what_ifs += 1
        try:
            async with what_if_slot:
                return await asyncio.to_thread(answer)
        finally:
            what_ifs -= 1

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        ctl = has_key(ws.query_params.get("key"))
        cook = ws.query_params.get("cook") or None
        since = time.monotonic()
        try:
            st = await asyncio.to_thread(hub.state, True, cook)
        except CookLookupError as e:
            await ws.send_text(dumps({"type": "cooks", "cook_ids": e.cook_ids, "message": e.message}))
            await ws.close(code=4409 if e.status == 409 else 4404)
            return
        st["can_control"] = ctl
        await ws.send_text(dumps({"type": "snapshot", "state": st}))
        c = Client(ctl, cook)
        hub.clients[ws] = c
        hub.catch_up(c)
        hub.tell_silences(c)
        hub.tell_overs(c)
        hub.send_recent(c, st, since)
        hub.resend_if_undone(st["cook_id"], since)
        hub._roster_changed = True  # a cook may have started or closed since the snapshot

        async def sender():
            while True:
                m = await c.q.get()
                if m is None:
                    await ws.close(code=c.close_code)
                    return
                await ws.send_text(m)

        async def receiver():
            while True:
                await ws.receive_text()  # clients don't send anything we need; detects close

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.pop(ws, None)
            for tk in tasks:
                tk.cancel()

    add_debrief_routes(app, hub, lambda request: has_key(key_of(request)), j)
    add_notices_routes(app, hub, j)
    add_awards_routes(app, hub, j)
    add_archive_routes(app, hub, lambda request: has_key(key_of(request)), j)
    simulations = app.state.simulations = add_simulation_routes(app, hub, lambda request: has_key(key_of(request)), j, plan_from_body)

    # On Windows Python takes file types from the registry, where another program can have changed or removed this one.
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    assets_dir.mkdir(exist_ok=True)
    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    app.mount("/", StaticFiles(directory=web_dir, html=True, check_dir=False), name="web")
    return app
