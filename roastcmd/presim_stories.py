"""What the cooking stories (scenarios/stories/) do to a practice cook (presim.py).

A story is about somebody else's roast. A practice cook keeps the user's roast and plan and borrows only what goes wrong.
The stories know nothing about the app, so the translation lives here, not in scenarios/. Times are shares of the
expected roast time, so that an outage two fifths into Ruth's roast lands two fifths into any other.

A new story goes in TWISTS or in NOT_COOKED: a test fails until it does.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

STORY_DIR = Path(__file__).resolve().parent.parent / "scenarios" / "stories"


@dataclass(frozen=True)
class Twist:
    yours: str                                  # what it means for the user's roast, shown with the story
    trouble: str = ""                           # the same in a few words, for lists
    oven_off_f: float | None = None             # oven air against the dial, in place of the usual small error
    starts_late_min: float = 0.0
    heat_out: tuple[float, float, float] | None = None   # (share, minutes the power is out, minutes more until noticed)
    turned_up: tuple[float, float] | None = None         # (share, degrees) somebody turns the oven up
    ajar: tuple[float, float] | None = None     # (share, minutes) the oven door is not quite shut
    dinner: tuple[tuple[float, float], ...] = ()         # (share, minutes later than first planned)
    slip: tuple[float, float] | None = None     # (degrees below the pull when the probe slips, degrees it then adds)
    doubts_slip: bool = False                   # somebody checks it with a second thermometer even if the app's advice is missed
    probe_dies: float | None = None             # share
    away: tuple[float, float] | None = None     # (share, share): nobody can change the oven between these
    hears_late_min: float = 0.0                 # the roast stays in this long after it is due, whatever the response
    looks_late_min: float = 0.0                 # the same, but only if the alarm is missed


TWISTS: dict[str, Twist] = {
    "163-the-late-guests": Twist("Two thirds of the way through, dinner moves 45 min later.",
                                 "Dinner 45 min later", dinner=((0.66, 45),)),
    "168-suspicious-reading": Twist(
        "Close to the end your meat probe slips and suddenly reads 31°F too high. If you miss the app's warning, you pull "
        "too early.", "Meat probe slips", slip=(22, 31)),
    "176-lights-out": Twist(
        "The power goes out for 45 min, two fifths of the way through. After that the oven stays off until somebody "
        "notices, up to 25 min later.", "Power cut", heat_out=(0.42, 45, 25)),
    "177-the-handoff": Twist(
        "Your meat probe's battery dies near the end. You check with another thermometer, or go by the clock if you miss "
        "the app's warning.", "Meat probe dies", probe_dies=0.8),
    "178-the-dinner-that-kept-moving": Twist(
        "Dinner moves three times: 30 min earlier, then an hour later than first planned, then back to 30 min later.",
        "Dinner moves three times", dinner=((0.45, -30), (0.85, 60), (0.98, 30))),
    "171-the-old-hand": Twist("Your oven runs 40°F cooler than its set point, and nobody knows.",
                              "Oven 40°F too cool", oven_off_f=-40),
    "166-too-fast": Twist("Your oven runs 35°F hotter than its set point.", "Oven 35°F too hot", oven_off_f=35),
    "172-too-late-to-fix": Twist(
        "You are on a long call when the roast is ready. If you miss the alarm, you pull it 20 min late.",
        "Alarm during a long call", looks_late_min=20),
    "173-the-beep-nobody-heard": Twist("The alarm sounds and nobody hears it. The roast stays in 15 min too long.",
                                       "Alarm nobody hears", hears_late_min=15),
    "174-the-recital": Twist(
        "You are out for most of the roast. Somebody at home can pull it, but nobody changes the oven.",
        "Nobody home to change the oven", away=(0.08, 1.0)),
    "175-two-on-the-grill": Twist("The heat dies a quarter of the way through and is out for 20 min.",
                                  "Heat out for 20 min", heat_out=(0.28, 20, 0)),
    "180-the-first-turkey": Twist(
        "It goes in 30 min late, the oven door is left open an inch for 45 min, and near the end somebody moves the meat "
        "probe to a spot that reads 19°F too high. You check that with a second thermometer.",
        "Late start and an open door", starts_late_min=30, ajar=(0.3, 45), slip=(16, 19), doubts_slip=True),
    "late-then-early": Twist(
        "Halfway through, somebody turns the oven up 75°F because the roast looks slow. It stays there unless you follow "
        "the app's advice.", "Oven turned up 75°F", turned_up=(0.49, 75)),
    "169-ordinary-sunday": Twist("Nothing goes wrong.", "Nothing goes wrong"),
}
# Stories that can be read but not cooked yet
NOT_COOKED = {
    "165-the-roast-that-stopped-cooking": "A smoker stall. Practice cooks can't simulate one yet.",
    "167-two-roasts-one-oven": "Two roasts in one oven. A practice cook has one.",
    "170-ice-in-the-middle": "A frozen middle. Practice cooks can't simulate thawing yet.",
    "179-brisket-for-forty": "An overnight smoker cook with a stall. Practice cooks can't simulate a stall yet.",
    "catching-up-too-hard": "It goes wrong in the rest, and a practice cook ends at the pull.",
    "the-number-that-wouldnt-climb": "It goes wrong in the sear, and a practice cook ends at the pull.",
    "the-wrong-oven": "It goes wrong in the sear, and a practice cook ends at the pull.",
}


def _parse(text: str) -> dict:
    """Title, fields and sections of a story file (its format: scenarios/WRITING.md)."""
    parts = re.split(r"^## (.+)$", text.replace("\r\n", "\n"), flags=re.M)
    sections = {parts[i].strip(): [p.strip() for p in parts[i + 1].strip().split("\n\n") if p.strip()]
                for i in range(1, len(parts), 2)}
    return {"title": re.search(r"^# Scenario: (.+)$", parts[0], re.M).group(1).strip(),
            "fields": dict(re.findall(r"^- \*\*(.+?):\*\* (.+)$", parts[0], re.M)),
            "story": sections["Story"], "good_outcome": sections["Good outcome"],
            "behind": sections.get("Behind the scenes", [])}


@lru_cache(maxsize=1)
def stories() -> list[dict]:
    """The stories in the order they are cooked, then the ones that can't be. Empty without the scenarios folder."""
    out = []
    for sid in (*TWISTS, *NOT_COOKED):
        f = STORY_DIR / f"{sid}.md"
        if f.exists():
            t = TWISTS.get(sid)
            out.append({"id": sid, **_parse(f.read_text(encoding="utf-8")), "yours": t.yours if t else None, "trouble": t.trouble if t else None,
                        "not_cooked": NOT_COOKED.get(sid)})
    return out
