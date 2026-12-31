"""Cook alerts: which moments in a cook deserve a sound on every screen (#51).

Pure functions, so they are easy to test. The session raises a notice for each alert they
return; the pages play a sound for notices of level "warn" (once) and "alarm" (until silenced).

* `pull_alerts`: the low roast, after each prediction.
* `first_reading_request`: the low roast, while no meat temperature has been entered or heard (#231).
* `step_alerts`: the rest, the sear preheat and the sear. They go by the clock, the marked phases and
  the oven probe, not by a forecast, so they can be checked every moment: a sear is only a few minutes.

Probe and radio problems are already raised as notices by the session's radio watchdog.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from .models import Phase, Prediction, ProbeRole
from .planner import has_sear
from .probe_names import typed_name
from .spikes import ProbeMove
from .words import CHECK_BEFORE_PULL, CHECK_CENTER, MOVED, PULL, SEAR, after, carve_check, no_reading, preheat, sear_when

if TYPE_CHECKING:
    from .engine import CookEngine

PULL_WARN_MIN = (15, 5)  # minutes before the forecast pull
PULL_REPEAT_MIN = 5      # a missed pull alarm sounds again this often while the readings go on (#196)
CHECK_REPEAT_MIN = 10    # and an alarm that goes by the model, with no fresh reading, this often (#195)
SAME_ALARM_MIN = 5       # a pull alarm back within this long is the same one, silenced or not: readings wobble around the pull temp
CLEAR_F = 2.0            # but not once the coolest reading was this far below the pull, or the pull temp moved this far
REARM_MIN = 10           # a warning fires again if the forecast moves this far past its threshold
ASK_BEFORE_LO_MIN = 15   # the second request for a first reading comes this long before the early end of the forecast range
ASK_AFTER_IN_MIN = 20    # no request sooner than this after the roast went in, and a temperature typed in sooner answers none
ASK_GAP_MIN = 15         # nor sooner than this after the other one
ASK_LEFT_MIN = 25        # nor this close to the forecast pull: the first "min to the pull" warning is near, and asks too
PREHEAT_GRACE_MIN = 2    # after the pull, before saying the preheat is not marked: time to put the roast down
OVEN_LATE_MIN = 5        # rest and planned preheat both over for this long, and the oven probe still reads low

PULL_SOON = "pull-soon"  # the kind of both "min to the pull" warnings
FIRST_READING = "first-reading"   # the kind of the requests for a first meat reading
# Kind of step alert -> the first and last phase it can be about. Marking a later phase answers it.
STEP_PHASES = {
    PULL_SOON: (Phase.LOW_ROAST, Phase.LOW_ROAST),
    FIRST_READING: (Phase.LOW_ROAST, Phase.LOW_ROAST),   # a reading ends it too
    "preheat": (Phase.REST, Phase.REST),
    "preheat-missed": (Phase.REST, Phase.REST),
    "rest-over": (Phase.REST, Phase.REST),
    "sear-in": (Phase.REST, Phase.SEAR_PREHEAT),   # a preheat marked late does not put the roast in
    "oven-late": (Phase.REST, Phase.SEAR_PREHEAT),   # in the rest: the preheat was marked before the pull
    "sear-out": (Phase.SEAR, Phase.SEAR),
}
BY_CLOCK = "sear-in by the clock"   # in ``fired`` with "sear-in" when that went by the planned preheat, not by a hot oven
_ORDER = {p: i for i, p in enumerate(Phase)}


@dataclass
class PullAlarm:
    """A pull alarm that has sounded, and repeats until the roast is logged as out or the cook silences it."""
    id: str
    last: datetime                  # when it last sounded
    pull_f: float
    silenced: bool = False
    snooze_until: datetime | None = None   # Not yet at the pull question: quiet until then, then it asks again (#586)
    gone: datetime | None = None    # its reason went away then
    fell: bool = False              # and the coolest reading was clearly below the pull: more than a wobble
    read_at: str | None = None      # "check": the newest meat reading when it last sounded


def _sound(alarms: dict[str, PullAlarm], kind: str, now: datetime, pull_f: float, every_min: float,
           read_at: str | None) -> str | None:
    """"first" or "again" if this alarm is to sound now, else None. Updates ``alarms`` in place. An alarm that is back
    after a short dip is "first" too, for its text, but keeps its id.

    No silence outlasts what the cook silenced: a silence is for one id, and what ends it gives the next alarm a new one.
    The server may not know of a silence (a view-only screen keeps its own), so the id never depends on `silenced`.
    A snooze (`snooze_until`) is a silence that ends by itself: a real pull alarm then sounds again with the same id.
    A "check" ends with a newer meat reading: if the readings stop again, it asks again, but never within `every_min` of
    the last time, so a probe that comes and goes does not nag. A pull alarm ends when the reading has been clearly
    below the pull, or below it at all for a while. A changed pull temp ends either.
    """
    a = alarms.get(kind)
    if a is not None:
        over = abs(pull_f - a.pull_f) >= CLEAR_F
        soon = now - a.last < timedelta(minutes=every_min)
        if kind == "check":
            over = over or (read_at is not None and (
                a.read_at is None or datetime.fromisoformat(read_at) > datetime.fromisoformat(a.read_at)))
            wait = soon or (a.silenced and not over)
        else:   # a real pull alarm that comes back, or is for a new pull temp, sounds at once
            over = over or a.fell or (a.gone is not None and now - a.gone >= timedelta(minutes=SAME_ALARM_MIN))
            snoozed = a.snooze_until is not None and now < a.snooze_until
            if not snoozed:
                a.snooze_until = None   # over: it asks again
            wait = not over and (snoozed or a.silenced or (soon and a.gone is None))
        back, a.gone = a.gone is not None, None
        if wait:
            return None
        if not over:
            a.last, a.read_at = now, read_at
            return "first" if back else "again"
    alarms[kind] = PullAlarm(f"{kind}-{now.isoformat()}", now, pull_f, read_at=read_at)
    return "first"


def active_alarm(alarms: dict[str, PullAlarm]) -> str | None:
    """The id of the pull alarm whose reason still holds (silenced or not). At most one does."""
    return next((a.id for a in alarms.values() if a.gone is None), None)


def _still_in(due: dict, doubt: bool) -> str:
    """The pull alarm again: with the reading now, or with what is known when the readings have stopped."""
    if due["estimated"]:
        return f"Confirm roast still in oven. {no_reading(due['read_min'])}"
    return f"{CHECK_BEFORE_PULL} {MOVED}" if doubt else PULL


def _check_text(due: dict) -> str:
    """Asks for a reading. It must never read as one, nor say that the food is safe."""
    return f"{CHECK_CENTER} {no_reading(due.get('unread_min') or due['read_min'] or 0)}"


@dataclass
class ReadingRequests:
    """The requests for a first meat reading since the roast went in at ``t_in``: how many of the two moments are over,
    and the last request."""
    t_in: datetime | None = None
    over: int = 0
    last: datetime | None = None


def no_meat_reading(eng: CookEngine, now: datetime) -> str | None:
    """What is missing, as a sentence for the cook, while no meat reading shows how fast the roast heats; else None.

    A temperature typed in before the roast went in, or in its first ``ASK_AFTER_IN_MIN``, is only the start temperature.
    Any probe heard since the roast went in counts, also one that then went silent: CHECK NOW covers that."""
    t_in = eng.t_in
    if t_in is None:
        return None
    seen = t_in
    for r in eng.readings:
        if r.role == ProbeRole.MEAT and t_in <= r.t <= now:
            if r.source != "manual" or r.t - t_in >= timedelta(minutes=ASK_AFTER_IN_MIN):
                return None
            seen = max(seen, r.t)
    return no_reading((now - seen).total_seconds() / 60)


def first_reading_request(now: datetime, t_in: datetime, pull: datetime | None, pull_lo: datetime | None, unread: str | None,
                          asks: ReadingRequests) -> str | None:
    """The text of a request for a first meat reading, if one is due now (#231). Updates ``asks`` in place.
    ``unread``: what is missing (`no_meat_reading`), or None when there is a reading.

    At most two in a cook: about halfway to the forecast pull, and ``ASK_BEFORE_LO_MIN`` before the early end of its range.
    With no reading the forecast goes by the roast's size alone, so a roast that heats faster would be past its pull
    before the warnings that go by that forecast. A moment that is over does not come back when the forecast moves, nor
    when a reading that was there at the time is removed.
    """
    if pull is None or pull_lo is None:
        return None
    elapsed, left = ((b - a).total_seconds() / 60 for a, b in ((t_in, now), (now, pull)))
    if elapsed < ASK_AFTER_IN_MIN:
        return None
    due = (elapsed >= left) + (now >= pull_lo - timedelta(minutes=ASK_BEFORE_LO_MIN))
    if unread is None:
        asks.over = max(asks.over, due)
        return None
    if (due <= asks.over or left <= ASK_LEFT_MIN
            or (asks.last is not None and now - asks.last < timedelta(minutes=ASK_GAP_MIN))):
        return None
    asks.over, asks.last = asks.over + 1, now
    return f"{CHECK_CENTER} {unread}"


def pull_alerts(p: Prediction, phase: Phase, fired: set[str], alarms: dict[str, PullAlarm],
                pull_f: float, unread: str | None = None) -> list[tuple[str, str, str | None]]:
    """(level, text, alarm id) for each pull alert that is due now. Updates ``fired`` and ``alarms`` in place.

    Only during the low roast. A warning fires once, and again if the forecast later slips well past its
    threshold, so a stalled roast warns again when it gets close. The alarms (`_sound`) repeat, each time
    with the same id, until the roast is out or that id is silenced:
    "pull-now", from a reading; "pull-doubt", from a probe that may have moved while the model says the meat is not there
    yet; and "check", when only the model says that the pull is due. Silencing one does not silence another.
    ``unread``: what is missing when there is no meat reading yet (`no_meat_reading`); the warnings then ask for one.
    """
    if phase != Phase.LOW_ROAST:
        alarms.clear()
        return []
    out: list[tuple[str, str, str | None]] = []
    due = p.fitted_params.get("pull_due")
    # by the engine's flag: the note says CHECK NOW for a probe that may have moved
    pull_now = bool(due and due.get("reading")) or any(n.startswith("PULL NOW") for n in p.notes)
    kind = "pull-now" if pull_now else "check" if due else None
    if kind == "pull-now" and due and due["doubt"] and due["estimate_f"] < pull_f:
        real = alarms.get("pull-now")
        if real is None or real.gone is not None:   # once it is the real alarm it stays so: the estimate wobbles
            kind = "pull-doubt"
    coolest_f = p.fitted_params.get("coolest_f")
    for k, a in alarms.items():
        # PULL NOW went away (a probe that touched the pull temp and fell back, or a cooler probe that
        # was silent and is heard again): the alarm is armed again, so if it returns it sounds again.
        if k == kind:
            continue
        if a.gone is None:
            a.gone, a.fell = p.computed_at, False
        a.fell = a.fell or (coolest_f is not None and coolest_f < pull_f - CLEAR_F)
    if kind is not None:
        fired.update(f"pull-{m}" for m in PULL_WARN_MIN)  # nothing left to warn about
        # readings that have stopped, or are typed in, have nothing new to say every few minutes
        every = CHECK_REPEAT_MIN if due and due["estimated"] else PULL_REPEAT_MIN
        turn = _sound(alarms, kind, p.computed_at, pull_f, every, due and due["read_at"])
        if turn is None:
            return out
        if kind == "check":
            text = _check_text(due)
        else:
            doubt = bool(due and due.get("doubt"))   # the engine's own flag, not its wording (#205)
            if turn == "again":
                text = _still_in(due, doubt)
            else:
                text = (f"{CHECK_BEFORE_PULL} {MOVED}" if doubt else
                        "Pull roast now and confirm meat temperature with a thermometer you trust.")
        return [("alarm", text, alarms[kind].id)]
    if p.pull_time is None:
        return out
    left = (p.pull_time - p.computed_at).total_seconds() / 60
    for m in sorted(PULL_WARN_MIN, reverse=True):
        key = f"pull-{m}"
        if left > m + REARM_MIN:
            fired.discard(key)
        elif left <= m and key not in fired:
            fired.update(f"pull-{x}" for x in PULL_WARN_MIN if x >= m)  # don't play the 15 after the 5
            mins = max(1, round(left))
            out = [("warn", f"{CHECK_CENTER} Estimated pull in {mins} min." if unread else f"Pull roast in {mins} min.", None)]
    return out


def moved_alerts(moves: dict[str, ProbeMove], fired: set[str],
                 name: Callable[[str], str] = typed_name) -> list[tuple[str, str, ProbeMove]]:
    """A warning, once per jump, for each meat probe that may have moved, with the move.
    `name` gives what the text calls a probe. Updates ``fired`` in place."""
    out = []
    for m in moves.values():
        key = f"moved-{m.probe_id}-{m.t.isoformat()}"
        if key not in fired:
            fired.add(key)
            out.append(("warn", f"Check center with another thermometer and enter reading. Probe move suspected: {name(m.probe_id)} "
                                f"jumped {m.to_f - m.from_f:.0f} F in {max(1, round(m.minutes))} min.", m))
    return out


@dataclass(frozen=True)
class Kitchen:
    """What a cook's step alerts need to know about the other active cooks. The server fills it in."""
    roast: str = ""                  # which roast this is ("2.4 lb roast"), when another cook has the same name
    roasting: tuple[str, ...] = ()   # other cooks still in the low roast, maybe in this oven


def step_dues(eng: CookEngine) -> dict[str, datetime]:
    """Kind -> the earliest time it can be due, for the steps whose phases are marked."""
    plan, due = eng.plan, {}
    sear = eng.phase_start(Phase.SEAR)
    if sear is not None:
        due["sear-out"] = sear + timedelta(minutes=plan.sear_min)
    pre = eng.phase_start(Phase.SEAR_PREHEAT)
    pull = eng.phase_start(Phase.REST) or pre
    if pull is None:
        return due
    rest_end = eng.rest_end(pull)   # later than planned when it waits for dinner (#398)
    first = pull + timedelta(minutes=PREHEAT_GRACE_MIN)
    due["rest-over"] = due["sear-in"] = rest_end   # with no oven reading it waits for "heated"
    due["preheat-missed"] = max(rest_end, first)
    due["preheat"] = max(rest_end - timedelta(minutes=plan.sear_preheat_min), first)
    last_pre = eng.latest_preheat()   # marking the preheat again restarts its timer (#299)
    if last_pre is not None:
        due["heated"] = max(rest_end, last_pre + timedelta(minutes=plan.sear_preheat_min))   # not an alert: the planned preheat is over too
        due["oven-late"] = due["heated"] + timedelta(minutes=OVEN_LATE_MIN)
    return due


def ended_steps(up: Iterable[str], eng: CookEngine, now: datetime, fired: dict[str, datetime]) -> set[str]:
    """The kinds in ``up`` that no longer hold: a later step or the final rest is marked, or the due time is now
    after the alert was raised (it is raised again then). A meat reading ends the request for a first one. An undo of the pull ends all that came after it: the roast is still in the oven. Any other
    undo ends nothing: the mark is usually put back with another time, and an alert that still holds then is not raised a
    second time."""
    if eng.final_rest(now):   # the roast is out of the sear: every step is done
        return set(up)
    phase, due = _ORDER[eng.phase_at(now)], step_dues(eng)
    if BY_CLOCK in fired and "heated" in due:   # one raised by a hot oven stays when the preheat is marked late
        due["sear-in"] = due["heated"]
    pulled = _ORDER[Phase.REST]

    def over(k: str) -> bool:
        first, last = (_ORDER[p] for p in STEP_PHASES[k])
        return (phase > last or phase < pulled <= first or (k in due and fired.get(k, now) < due[k])
                or (k == FIRST_READING and no_meat_reading(eng, now) is None))
    return {k for k in up if over(k)}


def possible_steps(eng: CookEngine, now: datetime) -> set[str]:
    """The kinds that may be up on a page now, when what was raised is not known (the app was restarted)."""
    phase, due = _ORDER[eng.phase_at(now)], step_dues(eng)
    up = {k for k, (a, b) in STEP_PHASES.items() if _ORDER[a] <= phase <= _ORDER[b] and (k in due or k in (PULL_SOON, FIRST_READING))}
    return up - ended_steps(up, eng, now, {})


def step_alerts(eng: CookEngine, now: datetime, fired: dict[str, datetime],
                kitchen: Kitchen = Kitchen()) -> list[tuple[str, str, str]]:
    """(level, text, kind) for each alert due now after the pull. ``fired`` (kind -> when it was raised) is updated in place.

    Each alert has a due time worked out from the marked phases and the plan. It is raised once for that due
    time, and again only if a change (an undo and a new mark, a corrected time, a longer rest) moves the due
    time to after it was last raised. So a correction into the past does not repeat it. The session drops an alert
    from ``fired`` when it takes it down (`ended_steps`): if the mark that ended it is undone, it is raised again.
    """
    plan, phase, dues = eng.plan, eng.phase_at(now), step_dues(eng)
    if phase not in (Phase.REST, Phase.SEAR_PREHEAT, Phase.SEAR) or eng.final_rest(now):
        return []

    def raise_(key: str, level: str, due: datetime, text: str, again_after: datetime | None = None) -> list[tuple[str, str, str]]:
        last = fired.get(key)
        if now < due or (last is not None and last >= (again_after or due)):
            return []
        fired[key] = now
        return [(level, f"{kitchen.roast}: {text}" if kitchen.roast else text, key)]

    check = carve_check(eng.roast.cut)

    if phase == Phase.SEAR:
        out_at = dues.get("sear-out")
        if out_at is None:   # the sear mark is before a preheat or rest mark that is still to come: no sear to time yet
            return []
        return raise_("sear-out", "alarm", out_at, f"Take roast out now. Sear time is up. {check}".rstrip())

    pre = eng.latest_preheat()
    rest_end = dues["rest-over"]
    if not has_sear(plan):
        return raise_("rest-over", "warn", rest_end, f"Rest is over. {check}" if check else "Carve when you are ready. Rest is over.")

    oven, oven_f, target = eng.sear_oven(now)
    if oven == "hot":
        out = raise_("sear-in", "alarm", rest_end, SEAR)
        if out:
            fired.pop(BY_CLOCK, None)
        return out
    if pre is None:
        others = "" if not kitchen.roasting else f"If {' or '.join(kitchen.roasting)} is still in this oven, don't turn it up. "
        if now >= dues["preheat-missed"]:
            return raise_("preheat-missed", "alarm", dues["preheat-missed"],
                          others + preheat(target) + ("" if oven == "low" else " " + after(f"If oven is already at {target:.0f} F", SEAR)))
        return raise_("preheat", "warn", dues["preheat"],
                      others + preheat(target))
    if oven == "unknown":
        out = raise_("sear-in", "alarm", dues["heated"],
                     sear_when(f"{target:.0f} F"),
                     again_after=max(rest_end, pre))
        if out:
            fired[BY_CLOCK] = now
        return out
    if "sear-in" in fired and fired["sear-in"] >= rest_end:
        return []   # already told to sear; the probe came back, or the oven has cooled since
    return raise_("oven-late", "alarm", dues["oven-late"],
                  f"Check oven. It reads {oven_f:.0f} F and should be at {target:.0f} F. {after('If it has stopped climbing', SEAR)}")
