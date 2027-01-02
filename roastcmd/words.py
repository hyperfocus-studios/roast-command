"""The lines several messages share (docs/COPY_STYLE.md, "Shared lines"), so that they stay word for word the same.
The pages have the same lines in web/js/words.js."""
from __future__ import annotations

from datetime import datetime

from .models import Phase
from .profiles import safe_spot, safe_temp_f, two_spots

CHECK_CENTER = "Check center with a thermometer and enter reading."
CHECK_BEFORE_PULL = "Check center with another thermometer before you pull."
MOVED = "Probe move suspected."
PULL = "Pull roast now and mark it pulled."
LEAVE_PROBE = "Leave meat probe in."
SEAR = "Take meat probe out, put roast in oven, and mark the sear."
RADIO_STOPPED = "Check that rtl_433 is installed, then restart the server."
STALLED = "If the temperature stops rising before that, put the roast back in the oven."
PHASE_NAMES = {Phase.SETUP: "setup", Phase.LOW_ROAST: "low roast", Phase.REST: "rest", Phase.SEAR_PREHEAT: "sear preheat",
               Phase.SEAR: "sear", Phase.DONE: "served"}


def clock(t: datetime) -> str:
    return f"{t:%I:%M %p}".lstrip("0")


def phase_name(phase: Phase, sear: bool) -> str:
    """A phase inside a sentence, as the pages name it (PHASE_NAME and roastName in web/js/util.js): a cook with no sear has a "roast"."""
    return "roast" if phase == Phase.LOW_ROAST and not sear else PHASE_NAMES[phase]


def after(condition: str, line: str) -> str:
    """A shared line after a condition: "If oven is hot, take meat probe out..."."""
    return f"{condition}, {line[0].lower()}{line[1:]}"


def no_reading(minutes: float) -> str:
    return f"No meat reading for {max(1, round(minutes))} min."


def no_readings(minutes: float) -> str:
    """The roast is in and no meat probe has been read: the probe, the radio or the Bluetooth bridge may be missing (#584)."""
    return f"Check meat probe, then radio or Bluetooth bridge. {no_reading(minutes)}"


def quiet_check(name: str, bluetooth: bool) -> str:
    """The command for one silent probe. A Bluetooth probe has no plug and no batteries to check: it needs power and distance,
    and only one program can hold it."""
    return f"Check {name}: power, distance, and TempPro app closed." if bluetooth else f"Check {name}: plug, distance, and batteries."


def skipped_readings(lines: list[int]) -> str:
    """Damaged lines of a cook's readings.jsonl, told when the cook is resumed."""
    if len(lines) == 1:
        return f"Skipped line {lines[0]} of readings.jsonl: damaged reading."
    if len(lines) <= 5:
        comma = "," if len(lines) > 2 else ""
        return f"Skipped lines {', '.join(map(str, lines[:-1]))}{comma} and {lines[-1]} of readings.jsonl: damaged readings."
    return f"Skipped {len(lines)} damaged readings in readings.jsonl. The first is line {lines[0]}."


def skipped_events(lines: list[int]) -> str:
    """Damaged lines of a cook's events.jsonl (#650), on its debrief and, after `CHECK_PHASE` or `MARK_IN`, when it is resumed."""
    if len(lines) == 1:
        return f"Skipped line {lines[0]} of events.jsonl: damaged entry."
    return f"Skipped {len(lines)} damaged entries in events.jsonl. The first is line {lines[0]}."


CHECK_PHASE = "Check phase and oven set point."   # what a skipped event may have changed
# The same while the cook still looks as if the roast never went in: the skipped event may be the put-in. Until it is marked
# again there is no pull alarm and the forecast is for a roast still outside the oven.
MARK_IN = "If roast is in oven, mark it in again and check oven set point."


def preheat(target_f: float) -> str:
    return f"Heat oven to {target_f:.0f} F for the sear and mark the preheat."


def pull_ask(rest: str, sear_f: float | None, heat_now: bool, heat_at: datetime | None, roasting: tuple[str, ...] = ()) -> str:
    """The question at the pull temp (#586): what Yes starts. `rest`: "30 min" or "until 4:20 PM". `sear_f`: the sear oven, None for a cook
    with no sear. The oven is the cook's to turn on: Yes marks the preheat only when `heat_now`, else it says when (`heat_at`).
    `roasting`: other roasts that may still be in that oven, which the oven alert would have named."""
    text = f"Pull roast? Rest {rest}."
    if sear_f is None:
        return text
    if heat_now:
        others = f" If {' or '.join(roasting)} is still in this oven, don't turn it up." if roasting else ""
        return f"{text} Turn oven to {sear_f:.0f} F now.{others}"
    return f"{text} Turn oven to {sear_f:.0f} F at {clock(heat_at)}."


def preheat_at(target_f: float, when: datetime | str) -> str:
    """`when`: a time, or for a step on the pages the text that stands for one (roastcmd/steps.py)."""
    return f"Heat oven to {target_f:.0f} F at {when if isinstance(when, str) else clock(when)}."


def tent_short(uncovered: bool) -> str:
    return f"{'Tent roast' if uncovered else 'Keep roast tented'} with foil"


def tent(uncovered: bool, cool: bool = False) -> str:
    """For a rest that has run past the planned one to wait for dinner. `uncovered`: how the plan rests the roast.
    `cool`: the cool-roast line comes with it and gives the reason."""
    return f"{tent_short(uncovered)} until the sear.{'' if cool else ' It cools while it waits for dinner.'}"


def cool_by(dinner: datetime | str) -> str:
    """For a wait that leaves the roast cool: the cook can choose to eat sooner. `dinner`: as `when` in `preheat_at`."""
    return f"To serve roast warmer, move dinner earlier. It will be cool by {dinner if isinstance(dinner, str) else clock(dinner)}."


def one_spot_line(one_spot: str | None) -> str:
    """Done, on a cut with two spots that did not both reach the safe temperature (VIEW_STATE `one_spot`), else ""."""
    return {"one": "Only one spot was checked.", "maybe": "Only one spot may have been checked."}.get(one_spot or "", "")


def sear_when(target: str) -> str:
    return after(f"When oven is at {target}", SEAR)


def carve_check(cut: str) -> str:
    """The check before carving, or "" for a cut with no safe temperature. Food safety: do not shorten it."""
    safe = safe_temp_f(cut)
    if safe is None:
        return ""
    return carve_check_text(safe_spot(cut), safe, two_spots(cut))


def carve_check_text(spot: str, safe_f: float, both: bool) -> str:
    return (f"Before carving, check {spot} with a thermometer you trust. "
            f"{'Both' if both else 'It'} must read {safe_f:.0f} F or higher.")


def silent_settled(name: str, last_f: float, check_f: float, check_at: datetime) -> str:
    """A meat probe that went silent cold, and the hand check in the rest that settled it (#606)."""
    return f"{name} went silent at {last_f:.0f} F. A hand check of {check_f:.0f} F at {clock(check_at)} settled it."
