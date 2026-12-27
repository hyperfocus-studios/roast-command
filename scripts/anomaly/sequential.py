"""The sequential detector as compared with the first trial's check. TEST_PLAN.md says what is frozen.

P(anomaly) is carried from reading to reading. It needs one thing of the forecast: how much a probe should rise in a minute, without
the last HELD minutes of meat readings but knowing the oven log (`known_oven.curve`)."""
from __future__ import annotations

import math

import numpy as np

SIZE = .2          # F a minute away from the expected rise: the size of an anomaly, the one thing to tune
SURE, NEW, CAP, CLIP = .9, .001, 20., math.inf      # no clip: pick_clip.py


def p_path(t, y, rise, w, size: float = SIZE, clip: float = CLIP, cap: float = CAP) -> np.ndarray:
    """P(anomaly) after each reading but the first. w: the tracker's noises, learned on normal cooks (`detector.learn`).

    `clip`: the most spreads by which one reading can move the tracker. Tried and left out: it added false alarms and caught no more sudden jumps."""
    q0, q1, s, b0, qb = w
    x, b, vx, vb, c, top = y[0], 0., s * s, b0 * b0, 0., math.log(cap)
    ok, up, dn, out = 1., 0., 0., []
    for j in range(1, len(t)):
        dt = t[j] - t[j - 1]
        r = rise[j] * dt
        x += r * (1 + b)
        vx += 2 * r * c + r * r * vb + (q0 * q0 + (q1 * rise[j]) ** 2) * dt
        c += r * vb
        vb += qb * qb * dt
        V = vx + s * s
        sd = math.sqrt(V)
        z, d = (y[j] - x) / sd, size / sd
        up, dn, ok = up + ok * NEW / 2, dn + ok * NEW / 2, ok * (1 - NEW)
        up *= math.exp(max(-top, min(top, d * z - d * d / 2)))
        dn *= math.exp(max(-top, min(top, -d * z - d * d / 2)))
        tot = ok + up + dn
        ok, up, dn = ok / tot, up / tot, dn / tot
        out.append(up + dn)
        k, kb, e = vx / V, c / V, max(-clip, min(clip, z)) * sd
        x, b = x + k * e, b + kb * e
        vx, c, vb = vx - k * vx, c - k * c, vb - kb * c
    return np.array(out)
