"""Spot a door opening in the oven air while the cook runs, so the cook can be asked instead of having to press a button (#590).

The test is `cooker_profile.door_dips`, the one that finds unlogged doors after a cook. Here it runs on the last few
minutes of one air probe. It stays quiet when a door was logged near the dip, when the air has not started to recover
(a dip is only clear then), and when the air fell to a fraction of the set point (the probe left the oven).
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

from .cooker_profile import CYCLE_PROMINENCE_F, DOOR_NEAR_MIN, PROBE_OUT_FRAC, door_dips
from .models import ProbeRole, Reading

WINDOW_MIN = 20.0   # an older dip is not asked about: the cook cannot say what happened then


def door_questions(readings: list[Reading], doors: list[datetime], setpoint_f: float, now: datetime,
                   asked: set[str], since: datetime | None = None) -> list[dict]:
    """The dips in the oven air to ask about, each once (`asked` is added to): {"at", "from_f", "to_f", "text"}.
    `at` is when the dip began, which is where a confirmed door goes.
    A dip that began before `since` (the roast going in) is not asked about; the caller also counts that time as a logged door."""
    start = now - timedelta(minutes=WINDOW_MIN)
    out = []
    for pid in dict.fromkeys(r.probe_id for r in readings if r.role == ProbeRole.AMBIENT):
        rs = sorted((r for r in readings if r.probe_id == pid and start <= r.t <= now), key=lambda r: r.t)
        if len(rs) < 3:
            continue
        m = np.array([(r.t - rs[0].t).total_seconds() / 60 for r in rs])
        f = np.array([r.temp_f for r in rs])
        for a, b in door_dips(m, f):
            t_a, t_b = rs[a].t, rs[b].t
            key = f"door-{pid}-{t_b.isoformat()}"   # the bottom stays put while the window slides; the start does not
            if since is not None and t_a < since:
                continue
            if key in asked or b >= len(rs) - 1 or f[-1] < f[b] + CYCLE_PROMINENCE_F:
                continue   # asked already, or the air has not started to come back
            if f[b] < PROBE_OUT_FRAC * setpoint_f:
                continue   # the probe left the oven (or fell out), not a door
            near = timedelta(minutes=DOOR_NEAR_MIN)
            if any(t_a - near <= d <= t_b + near for d in doors):
                continue
            asked.add(key)
            out.append({"at": t_a, "from_f": float(f[a]), "to_f": float(f[b]),
                        "text": f"The oven air dropped from {f[a]:.0f} to {f[b]:.0f} F. Was the door opened?"})
    return out
