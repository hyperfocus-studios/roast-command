"""Past cooks for the demo (`--demo --history`): a year of simulated cooks, so Past cooks, the Record and the
Notifications page have something to show.

Every reading is simulated (`demo.demo_timeline`, source "sim"). The forecasts, alerts and debriefs are what the app's
own session and engine make of them, not made-up numbers. The dates are worked out from today, so the
streak and this month's awards are current whenever the demo is run. A live server never counts simulated cooks.

`COOKS` holds one cook short of the rank of Lieutenant, so the demo's own cook earns it when it finishes.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from itertools import repeat
from pathlib import Path

from .. import awards, debrief, notices
from ..engine import CookEngine
from ..models import Phase, PhaseEvent, Reading
from ..session import CookSession
from ..store import CookStore
from .demo import demo_timeline

READING_EVERY = timedelta(seconds=55)      # one a minute from each probe is plenty for the charts, and quick to read back
FORECAST_EVERY = timedelta(minutes=4)
FORECAST_EVERY_NEAR = timedelta(minutes=1)  # close to the pull, so the warnings and the alarm come on time
NEAR = timedelta(minutes=20)
SEED = 100


@dataclass(frozen=True)
class PastCook:
    when: int | str            # days ago, or the id of the holiday in awards.SEASONAL
    dinner: time               # the dinner time that was set
    label: str
    profile: str
    size: int                  # the simulator's rib count, about 2.3 lb each; the size of a boneless roast too
    missed_min: float = 0.0    # dinner time to dinner, + is late
    pull_late_min: float = 3.0  # from the pull temperature to the pull
    note: str = ""
    finished: bool = True


COOKS = (
    PastCook("new-years-table", time(17, 30), "New Year's Day", "prime-rib-cold-start", 3, 4, 3, "Went by the probe, not the clock."),
    PastCook("valentines-table", time(19), "Valentine's dinner", "prime-rib-cold-start", 2, -6, 2, "Small roast, ready before dinner time."),
    PastCook("easter-table", time(16), "Easter dinner", "pork-rib-roast", 3, -3, 3, "Rack of pork instead of ham. Rested the full 30 minutes."),
    PastCook("mothers-day-table", time(18), "Mother's Day", "top-loin-low-slow", 2, 8, 2, "Leaner than rib. Sliced it thin."),
    PastCook("memorial-day-table", time(18, 30), "Memorial Day tri-tip", "tri-tip", 1, -15, 2, "Cut across the grain, and the grain changes direction."),
    PastCook("fathers-day-table", time(18), "Father's Day", "prime-rib-cold-start", 4, 2, 4, "Four ribs, with leftovers for sandwiches."),
    PastCook("independence-day-table", time(18, 30), "Fourth of July", "tri-tip", 1, -9, 2),
    PastCook("labor-day-table", time(18), "Labor Day pork", "pork-loin", 2, -4, 3, "Tied it at even gaps. Juicy to the ends."),
    PastCook("thanksgiving-table", time(16), "Thanksgiving", "prime-rib-cold-start", 5, -8, 3, "Ready a little early, which was welcome."),
    PastCook("christmas-table", time(17), "Christmas dinner", "prime-rib-cold-start", 5, 6, 3, "Medium-rare from edge to edge."),
    PastCook(240, time(18), "First chicken", "roast-chicken", 2, 12, 3),
    PastCook(150, time(18, 30), "Crisp chicken", "roast-chicken", 2, 1, 4, "Dried the skin overnight in the fridge. Much crisper."),
    PastCook(118, time(18), "Missed the alarm", "top-loin-low-slow", 2, 4, 25, "Missed the alarm and pulled it late. The ends were gray."),
    PastCook(110, time(18, 30), "Weeknight pork", "pork-loin", 2, finished=False),      # never marked done, so not counted
    PastCook(85, time(18, 30), "Roast chicken", "roast-chicken", 2, -6, 2),
    PastCook(60, time(18), "Low and slow test", "prime-rib-preheated", 3, 12, 3, "Trying the 200 F method. More even from edge to edge."),
    PastCook(48, time(19), "Tri-tip", "tri-tip", 1, -3, 2),
    PastCook(41, time(18), "Pork rack", "pork-rib-roast", 2, 8, 3, "Put the second probe near the thin end."),
    PastCook(34, time(18, 30), "Chicken and gravy", "roast-chicken", 2, 2, 3, "Used the drippings for gravy."),
    PastCook(27, time(18), "Pork loin", "pork-loin", 2, -9, 2),
    PastCook(20, time(18), "Tri-tip night", "tri-tip", 1, -4, 3, "Salted the night before. Do that again."),
    PastCook(13, time(17), "Party prime rib", "prime-rib-preheated", 4, 18, 3, "Two roasts at once, one in each oven."),
    PastCook(13, time(18), "Party top loin", "top-loin-low-slow", 2, 1, 2, "The smaller roast, for the late arrivals."),
    PastCook(6, time(18), "Rack for six", "pork-rib-roast", 3, -6, 3, "Pulled right on the alarm."),
    PastCook(2, time(18, 30), "Quick tri-tip", "tri-tip", 1, 4, 2, "Good crust from the hot sear."),
)


def cook_day(cook: PastCook, today: date) -> date:
    """The day of the cook: always before today, and for a holiday the latest one that has passed."""
    if isinstance(cook.when, int):
        return today - timedelta(days=cook.when)
    window = next(s.window for s in awards.SEASONAL if s.id == cook.when)
    # The last day of each holiday's dates is the one people cook on, but July's run to the 5th.
    back = timedelta(days=1 if cook.when == "independence-day-table" else 0)
    return next(d for y in (today.year, today.year - 1) if (d := window(y)[1] - back) < today)


class _Clock:
    def __init__(self, t: datetime):
        self.t = t

    def now(self) -> datetime:
        return self.t


def _timeline(cook: PastCook, seed: int, today: date):
    """(roast, plan, items) from the simulator, moved so that dinner is done `missed_min` after the dinner time."""
    dinner = datetime.combine(cook_day(cook, today), cook.dinner).astimezone()
    roast, plan, items = demo_timeline(seed, dinner, cook.profile, cook.size, pull_late_min=cook.pull_late_min)
    done = next(t for t, x in items if isinstance(x, PhaseEvent) and x.phase == Phase.DONE)
    move = dinner + timedelta(minutes=cook.missed_min) - done
    plan.dinner_time = dinner
    out = [(t + move, replace(x, t=t + move)) for t, x in items
           if cook.finished or not (isinstance(x, PhaseEvent) and x.phase == Phase.DONE)]
    return roast, plan, out


def build(root: str | Path, index: int, today: date) -> str:
    """Run one past cook from start to finish into the store at `root`. Returns its cook id."""
    from .app import cook_name

    cook = COOKS[index]
    store = CookStore(root)
    roast, plan, items = _timeline(cook, SEED + index, today)
    clock = _Clock(items[0][0])
    cid = store.create(roast, plan, clock.t, cook.label.replace("'", ""))
    s = CookSession(store, cid, CookEngine(roast, plan), clock=clock)
    name = cook_name(s)

    def keep(ev: dict) -> None:
        if ev["type"] == "notice":
            notices.record(store, {**ev, "id": f"{cid}/{ev['id']}", "cook_id": cid, "cook_name": name})
    s.add_listener(keep)

    kept: dict[str, datetime] = {}
    i, next_forecast = 0, clock.t
    while i < len(items):
        while i < len(items) and items[i][0] <= clock.t:
            t, x = items[i]
            i += 1
            if not isinstance(x, Reading):
                s.add_event(x.phase, x.t, x.oven_setpoint_f, x.note)
            elif x.probe_id not in kept or t - kept[x.probe_id] >= READING_EVERY:
                kept[x.probe_id] = t
                s.ingest_reading(x)
        phase = s.eng.phase_at(clock.t)
        s.check_steps(clock.t)
        if phase != Phase.DONE and clock.t >= next_forecast:
            p = s.predict(clock.t)
            near = phase == Phase.LOW_ROAST and p.pull_time is not None and p.pull_time - clock.t < NEAR
            next_forecast = clock.t + (FORECAST_EVERY_NEAR if near else FORECAST_EVERY)
        clock.t += timedelta(minutes=1)
    if cook.note:
        debrief.write_notes(store.path(cid), cook.note)
    return cid


def add_history(store: CookStore, today: date | None = None, say: Callable[[str], None] = print) -> list[str]:
    """Fill an empty store with `COOKS`. ValueError if it already holds cooks: made-up ones must not mix with others."""
    if store.list_cooks():
        raise ValueError(f"--history needs a cooks folder with no cooks in it, and {store.root} has some. "
                         "Leave out --history to use those, or give an empty folder")
    today = today or date.today()
    say(f"  making {len(COOKS)} simulated past cooks...")
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        return list(pool.map(build, repeat(str(store.root)), range(len(COOKS)), repeat(today)))
