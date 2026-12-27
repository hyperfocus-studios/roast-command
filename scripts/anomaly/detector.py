"""The sequential detector: P(anomaly) carried from reading to reading. It sees readings and issued forecasts, nothing else.

    PYTHONPATH=. py -3.14 scripts/anomaly/detector.py <cooks folder> <cache file outside the repo>

Its catch rates are too high (see RESULTS.md); known_oven.py scores them properly.

Each minute's reading is scored against where the probe should be by now, given its last readings and the rise in a forecast issued
HELD minutes ago (which cannot have learned from a fault that began since). The tracker's noises are learned on normal cooks."""
from __future__ import annotations

import math
import os
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402
from scipy.optimize import minimize  # noqa: E402

from calibration import HELD, REAL, job, show, track  # noqa: E402

SURE, NEW = .9, .001        # flag above this; chance a minute that something goes wrong
DAY = {"beef": 19, "pork": 20, "tri-tip 1": 22, "tri-tip 2": 22, "prime rib": 25}
SLIPS = {"20 F in 10 min": (20, 10), "11 F in 10 min": (11, 10), "-11 F in 10 min": (-11, 10), "5 F in 10 min": (5, 10), "10 F in 20 min": (10, 20)}


def scores(t, y, rise, w, rate: bool, out=None):
    """One-step scores. Noises: level F/sqrt(min), level as a share of the rise, reading F, rate error at the start, its wander.
    The rate error is a share of the forecast's rise."""
    q0, q1, s, b0, qb = w
    if not rate:
        b0 = qb = 0.
    x, b, vx, vb, c, z, ll = y[0], 0., s * s, b0 * b0, 0., [], 0.
    for j in range(1, len(t)):
        dt = t[j] - t[j - 1]
        r = rise[j] * dt
        x += r * (1 + b)
        vx += 2 * r * c + r * r * vb + (q0 * q0 + (q1 * rise[j]) ** 2) * dt
        c += r * vb
        vb += qb * qb * dt
        S, d = vx + s * s, y[j] - x
        z.append(d / math.sqrt(S))
        ll += .5 * (d * d / S + math.log(S))
        k, kb = vx / S, c / S
        x, b = x + k * d, b + kb * d
        vx, c, vb = vx - k * vx, c - k * c, vb - kb * c
    return np.array(z), ll


def learn(a):
    trs, rate = a
    def f(w):
        return sum(scores(*tr, np.exp(w), rate)[1] for tr in trs)
    x0 = np.log([.05, .1, .05, .2, .01] if rate else [.05, .1, .05])
    pad = lambda w: w if rate else np.append(w, [0., 0.])
    return np.exp(pad(minimize(lambda w: f(pad(w)), x0, method="Nelder-Mead", options=dict(maxfev=260, xatol=.05, fatol=1)).x))


def p_anomaly(z, d):
    """P(anomaly) after each reading: the last one is the next one's prior. An anomaly pushes the scores d to one side."""
    ok, up, dn, out = 1., 0., 0., []
    for v in z:
        up, dn, ok = up + ok * NEW / 2, dn + ok * NEW / 2, ok * (1 - NEW)
        up, dn = up * math.exp(min(50, d * v - d * d / 2)), dn * math.exp(min(50, -d * v - d * d / 2))
        s = ok + up + dn
        ok, up, dn = ok / s, up / s, dn / s
        out.append(up + dn)
    return np.array(out)


def judge(a):
    """(group, cook, {d: false alarm?}, {(d, slip): (caught, tried)}) for one probe's trace."""
    group, name, tr, w, rate = a
    t, y, rise = tr
    z = scores(t, y, rise, w, rate)[0]
    first = {}
    for d in (1., 1.5, 2., 3.):
        hit = np.flatnonzero(p_anomaly(z, d) > SURE)
        first[d] = float(t[1:][hit[0]]) if len(hit) else None
    got = {}
    for lab, (size, dur) in {**SLIPS, "stuck": (None, 0)}.items():
        for st in np.arange(t[0] + 10, t[-1] - 15, 15):
            if size is None:
                y2 = np.where(t > st, np.interp(st, t, y), y)
                if np.interp(st + 15, t, y) - np.interp(st, t, y) < 3:
                    continue        # too small to matter
            else:
                y2 = y + size * np.clip((t - st) / dur, 0, 1)
            keep = t <= st + 15
            z2 = scores(t[keep], y2[keep], rise[keep], w, rate)[0]
            for d in first:
                if first[d] is not None and first[d] <= st:
                    continue        # already flagged
                c, n = got.get((d, lab), (0, 0))
                got[d, lab] = c + bool((p_anomaly(z2, d)[t[keep][1:] > st] > SURE).any()), n + 1
    return group, name, first, got


def traces(data):
    return [(n, p, (tr[:, 0], tr[:, 4], tr[:, 3])) for n, p, tr in track(data, 1., HELD)]


def main():
    root, cache = sys.argv[1], Path(sys.argv[2])
    tune = [("3D", s) for s in range(100, 130)] + [("2D", (s, o, 120.)) for s, o in zip(range(500, 515), [225., 250., 275.] * 5)]
    test = [("3D", s) for s in range(4000, 4040)] + [("2D", (s, o, 120.)) for s, o in zip(range(9000, 9020), [225., 250., 275., 300.] * 5)]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 4) - 4)) as ex:
        if not cache.exists():
            cache.write_bytes(pickle.dumps(list(ex.map(job, tune + test + [("real", (root, n)) for n in REAL]))))
        got = pickle.loads(cache.read_bytes())
        A, B, R = got[:len(tune)], got[len(tune):-len(REAL)], got[-len(REAL):]
        T = [tr for d in A for *_, tr in traces(d)]
        real = [x for d in R for x in traces(d)]
        days = sorted(set(DAY.values()))
        jobs = [(T, r) for r in (False, True)] + [([tr for n, _, tr in real if DAY[n] != d], r) for r in (False, True) for d in days]
        W = list(ex.map(learn, jobs))
        for r in (False, True):
            sim_w, day_w = W[int(r)], dict(zip(days, W[2 + r * len(days):]))
            print(f"\n=== tracks the level{' and the rate error' if r else ' only'}; noises from simulated cooks {np.round(sim_w, 3)}")
            for d in days:
                print(f"    from real cooks but day {d}: {np.round(day_w[d], 3)}")
            sets = {g: [(n, p, tr, sim_w) for d in B if d[0] == g[-2:] for n, p, tr in traces(d)] for g in ("simulated 2D", "simulated 3D")}
            sets["real, sim noises"] = [(n, p, tr, sim_w) for n, p, tr in real]
            sets["real, other days"] = [(n, p, tr, day_w[DAY[n]]) for n, p, tr in real]
            for g, xs in sets.items():
                show(g, [scores(*tr, w, r)[0] for *_, tr, w in xs])
                if g.startswith("real, o"):
                    for n, p, tr, w in xs:
                        show("  " + n + " " + p[-2:], [scores(*tr, w, r)[0]])
            res = list(ex.map(judge, [(g, n, tr, w, r) for g, xs in sets.items() for n, _, tr, w in xs]))
            for g in sets:
                rs = [x for x in res if x[0] == g]
                cooks = {x[1] for x in rs}
                for d in (1., 1.5, 2., 3.):
                    fa = {x[1]: round(x[2][d]) for x in rs if x[2][d] is not None}
                    c = {}
                    for x in rs:
                        for (dd, lab), (k, n) in x[3].items():
                            if dd == d:
                                a, b = c.get(lab, (0, 0))
                                c[lab] = a + k, b + n
                    print(f"  {g:<17} push {d}: false alarms {len(fa)} of {len(cooks)}" + (f" {fa}" if g[0] == "r" else "")
                          + " | caught in 15 min: " + ", ".join(f"{k} {a}/{b}" for k, (a, b) in c.items()))


if __name__ == "__main__":
    main()
