"""Does a reading's place in the forecast's distribution behave as it should on normal cooks?

    PYTHONPATH=. py -3.14 scripts/anomaly/calibration.py <cooks folder>

If it does, 10% of readings are above the 90th percentile and 10% below the 10th, and one reading's place says nothing about the
next one's. Two scores: the forecast as issued, and the detector's own one-step score, which first takes out how far the probe
has been running from the forecast (a local level, whose two noises are learned from the tuning cooks only)."""
from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402
from scipy.optimize import minimize  # noqa: E402
from scipy.stats import norm  # noqa: E402

from issued import all_issued  # noqa: E402  (also puts probe_trust on the path)
from cooks import REAL, real_cook, sim2d_cook, sim3d_cook  # noqa: E402

from roastcmd.models import ProbeRole  # noqa: E402

REAL["prime rib"] = "20261225-0923"
WARM_F, HELD = 10.0, 15
Z90 = norm.ppf(.9)


def job(a):
    kind, x = a
    c = real_cook(Path(x[0]), x[1]) if kind == "real" else sim3d_cook(x) if kind == "3D" else sim2d_cook(*x)
    ids = c.meat_ids()
    rs = {p: [(c.minute(r.t), r.temp_f) for r in c.readings if r.role == ProbeRole.MEAT and r.probe_id == p
              and 0 <= c.minute(r.t) <= c.pull] for p in ids}
    return kind, c.name, c.pull, ids, rs, all_issued(c, ids)


def track(data, step: float, held: int):
    """For each probe: (times, reading minus forecast, spread, forecast minute), one per `step` minutes; each reading is
    compared with the newest forecast at least `held` minutes old."""
    _, name, pull, ids, rs, fs = data
    for i, p in enumerate(ids):
        t, y = np.array(rs[p]).T
        k = np.floor(t / step).astype(int)
        u, inv, n = np.unique(k, return_inverse=True, return_counts=True)
        t, y = np.bincount(inv, t) / n, np.bincount(inv, y) / n
        out = []
        for a, b in zip(t, y):
            m = int(np.floor(a)) - held
            f = fs.get(m)
            seen = y[t <= m]
            if f is None or len(seen) < 2 or np.ptp(seen) < WARM_F:
                continue
            g = np.arange(m, m + f.mid.shape[1])
            prev = a - step
            out.append((a, b - np.interp(a, g, f.mid[i]), np.interp(a, g, f.sd[i]),
                        np.interp(a, g, f.mid[i]) - np.interp(prev, g, f.mid[i]), b))
        if len(out) > 20:
            yield name, p, np.array(out)


def level(tr: np.ndarray, w) -> np.ndarray:
    """One-step scores. The probe is expected to rise by what the forecast says it will, from where the tracked level is."""
    q, s = np.exp(w)
    x, v, z = tr[0, 4], s * s, []
    for j in range(1, len(tr)):
        dt = tr[j, 0] - tr[j - 1, 0]
        x, v = x + tr[j, 3] * dt / max(1e-9, STEP), v + q * q * dt
        S = v + s * s
        d = tr[j, 4] - x
        z.append(d / np.sqrt(S))
        x, v = x + v / S * d, v * s * s / S
    return np.array(z)


def nll(w, trs):
    q, s = np.exp(w)
    tot = 0.
    for tr in trs:
        v = s * s
        z = level(tr, w)
        S = []
        for j in range(1, len(tr)):
            v += q * q * (tr[j, 0] - tr[j - 1, 0])
            S.append(v + s * s)
            v = v * s * s / S[-1]
        tot += .5 * (z @ z + np.log(S).sum())
    return tot


def longest(b):
    best = n = 0
    for x in b:
        n = n + 1 if x else 0
        best = max(best, n)
    return best


def show(label, zs):
    z = np.concatenate(zs)
    r = np.mean([np.corrcoef(a[:-1], a[1:])[0, 1] for a in zs])
    r5 = np.mean([np.corrcoef(a[:-5], a[5:])[0, 1] for a in zs])
    after = np.concatenate([a[1:][a[:-1] > Z90] for a in zs])
    run = [max(longest(a > Z90), longest(a < -Z90)) for a in zs]
    print(f"  {label:<22} n {len(z):6d}  >P90 {np.mean(z > Z90):4.0%}  <P10 {np.mean(z < -Z90):4.0%}  sd {z.std():5.2f}  "
          f"P90 after a P90 {np.mean(after > Z90) if len(after) else 0:4.0%}  corr next {r:5.2f}, 5 on {r5:5.2f}  "
          f"longest tail run: median {np.median(run):.0f}, most {max(run)}")


if __name__ == "__main__":
    root = sys.argv[1]
    tune = [("3D", s) for s in range(100, 130)] + [("2D", (s, o, 120.)) for s, o in zip(range(500, 515), [225., 250., 275.] * 5)]
    test = [("3D", s) for s in range(4000, 4040)] + [("2D", (s, o, 120.)) for s, o in zip(range(9000, 9020), [225., 250., 275., 300.] * 5)]
    real = [("real", (root, n)) for n in REAL]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 4) - 4)) as ex:
        got = list(ex.map(job, tune + test + real))
    A, B, R = got[:len(tune)], got[len(tune):len(tune) + len(test)], got[len(tune) + len(test):]
    G = {"simulated 2D": [d for d in B if d[0] == "2D"], "simulated 3D": [d for d in B if d[0] == "3D"], "real": R}
    print("real cooks:", [(d[1], d[2], d[3]) for d in R])
    for held in (1, HELD):
        print(f"\nAs issued, {held} min ahead, one-minute means")
        for g, ds in G.items():
            show(g, [tr[:, 1] / np.maximum(tr[:, 2], .01) for d in ds for *_, tr in track(d, 1., held)])
    for STEP in (1., .2):
        for held in (1, HELD):
            T = [tr for d in A for *_, tr in track(d, STEP, held)]
            w = minimize(nll, np.log([.1, .1]), args=(T,), method="Nelder-Mead", options=dict(xatol=.02, fatol=1)).x
            print(f"\nDetector's one-step score, step {STEP * 60:.0f} s, forecast {held} min old; level noise {np.exp(w[0]):.3f}, reading noise {np.exp(w[1]):.3f} F")
            for g, ds in G.items():
                zz = [(n, p, level(tr, w)) for d in ds for n, p, tr in track(d, STEP, held)]
                show(g, [z for *_, z in zz])
                if g == "real":
                    for n, p, z in zz:
                        show("  " + n + " " + p[-8:], [z])
