"""The detector again, asking the forecast a slightly different question: "without the meat readings of the last HELD minutes, but
knowing what the oven did, how much should this probe rise in this minute?" Compared with using a forecast saved HELD minutes ago.

    PYTHONPATH=. py -3.14 scripts/anomaly/known_oven.py <cooks folder> <cache file outside the repo>

The size of an anomaly is one number here, in F a minute away from the expected rise. One reading can raise the odds at most CAP
times. A slip counts as caught only if it is flagged before the same cook is flagged without it."""
from __future__ import annotations

import math
import os
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

from calibration import HELD, REAL, WARM_F, show  # noqa: E402
from detector import DAY, NEW, SLIPS, SURE, learn, scores  # noqa: E402
from cooks import real_cook, sim2d_cook, sim3d_cook  # noqa: E402

from roastcmd.engine import CookEngine  # noqa: E402
from roastcmd.fit import NFIX, RHO_MAX  # noqa: E402
from roastcmd.models import ProbeRole  # noqa: E402
from roastcmd.physics import c2f, temp_at  # noqa: E402

SIZES, CAP = (.1, .2, .3, .5), 20.


def curve(c, ids, m, known: int):
    """Middle forecast per probe, each minute, from meat readings up to m - HELD and the oven log up to `known`."""
    cut = c.at(m - HELD)
    e = CookEngine(c.roast, c.plan)
    e.events = [x for x in c.events if x.t <= c.at(known)]
    e.readings = [r for r in c.readings if r.t <= (cut if r.role == ProbeRole.MEAT else c.at(known))]
    fc = e._build(c.at(known))
    if any(p not in fc.fit.probe_ids for p in ids):
        return None
    fc.air_c = fc.air_c[:m + 3]
    th = fc.fit.theta
    fld = e._simulate(fc, th)[1]
    return [c2f(temp_at(fld, float(np.clip(th[NFIX + fc.fit.probe_ids.index(p)], 0, RHO_MAX)))) for p in ids]


def job(a):
    """Per probe: (minute, mean reading, rise expected knowing the oven, rise expected by the saved forecast)."""
    kind, x = a
    c = real_cook(Path(x[0]), x[1]) if kind == "real" else sim3d_cook(x) if kind == "3D" else sim2d_cook(*x)
    ids, out = c.meat_ids(), []
    rs = {p: np.array([(c.minute(r.t), r.temp_f) for r in c.readings if r.role == ProbeRole.MEAT and r.probe_id == p
                       and 0 <= c.minute(r.t) <= c.pull]).T for p in ids}
    rows = {p: [] for p in ids}
    for m in range(HELD + 20, c.pull):
        use = [p for p in ids if np.ptp(np.append(rs[p][1][0], rs[p][1][rs[p][0] <= m - HELD])) >= WARM_F
               and ((rs[p][0] >= m) & (rs[p][0] < m + 1)).any()]
        if not use:
            continue
        now, old = curve(c, ids, m, m), curve(c, ids, m, m - HELD)
        if now is None or old is None:
            continue
        for p in use:
            k = (rs[p][0] >= m) & (rs[p][0] < m + 1)
            t, i, g = rs[p][0][k].mean(), ids.index(p), np.arange(m + 2)
            rise = [np.interp(t, g, f[i][:m + 2]) - np.interp(t - 1, g, f[i][:m + 2]) for f in (now, old)]
            rows[p].append((t, rs[p][1][k].mean(), *rise))
    for p in ids:
        if len(rows[p]) > 20:
            out.append((kind, c.name, p, np.array(rows[p]).T))
    return out


def run(t, y, rise, w, size):
    """P(anomaly) after each minute, for one size in F a minute."""
    z, S = scores_s(t, y, rise, w)
    ok, up, dn, out = 1., 0., 0., []
    top = math.log(CAP)
    for v, s in zip(z, S):
        d = size / s
        up, dn, ok = up + ok * NEW / 2, dn + ok * NEW / 2, ok * (1 - NEW)
        up, dn = up * math.exp(max(-top, min(top, d * v - d * d / 2))), dn * math.exp(max(-top, min(top, -d * v - d * d / 2)))
        tot = ok + up + dn
        ok, up, dn = ok / tot, up / tot, dn / tot
        out.append(up + dn)
    return np.array(out)


def scores_s(t, y, rise, w):
    """The scores, and the spread each was divided by."""
    z = scores(t, y, rise, w, True)[0]
    # the spread does not depend on the readings: a unit push in one of them shows it
    q0, q1, s, b0, qb = w
    vx, vb, c, S = s * s, b0 * b0, 0., []
    for j in range(1, len(t)):
        dt = t[j] - t[j - 1]
        r = rise[j] * dt
        vx += 2 * r * c + r * r * vb + (q0 * q0 + (q1 * rise[j]) ** 2) * dt
        c += r * vb
        vb += qb * qb * dt
        V = vx + s * s
        S.append(math.sqrt(V))
        k, kb = vx / V, c / V
        vx, c, vb = vx - k * vx, c - k * c, vb - kb * c
    return z, S


def judge(a):
    group, name, (t, y, rise), w = a
    res = {}
    for size in SIZES:
        hit = np.flatnonzero(run(t, y, rise, w, size) > SURE)
        flag = float(t[1:][hit[0]]) if len(hit) else math.inf
        got = {}
        for lab, (f, dur) in {**SLIPS, "stuck": (None, 0)}.items():
            k = n = 0
            wait = []
            for st in np.arange(t[0] + 10, t[-1] - 15, 15):
                if flag <= st:
                    continue
                if f is None:
                    if np.interp(st + 15, t, y) - np.interp(st, t, y) < 3:
                        continue
                    y2 = np.where(t > st, np.interp(st, t, y), y)
                else:
                    y2 = y + f * np.clip((t - st) / dur, 0, 1)
                keep = t <= st + 15
                h = np.flatnonzero(run(t[keep], y2[keep], rise[keep], w, size) > SURE)
                n += 1
                if len(h) and t[1:][h[0]] < flag:
                    k += 1
                    wait.append(float(t[1:][h[0]] - st))
            got[lab] = k, n, wait
        res[size] = flag, got
    return group, name, res


def main():
    root, cache = sys.argv[1], Path(sys.argv[2])
    tune = [("3D", s) for s in range(100, 130)] + [("2D", (s, o, 120.)) for s, o in zip(range(500, 515), [225., 250., 275.] * 5)]
    test = [("3D", s) for s in range(4000, 4040)] + [("2D", (s, o, 120.)) for s, o in zip(range(9000, 9020), [225., 250., 275., 300.] * 5)]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 4) - 4)) as ex:
        if not cache.exists():
            cache.write_bytes(pickle.dumps(list(ex.map(job, tune + test + [("real", (root, n)) for n in REAL]))))
        got = pickle.loads(cache.read_bytes())
        A, B, R = ([x for d in part for x in d] for part in (got[:len(tune)], got[len(tune):-len(REAL)], got[-len(REAL):]))
        pick = lambda tr, col: (tr[0], tr[1], tr[col])
        days = sorted(set(DAY.values()))
        jobs = [([pick(x[3], col) for x in A], True) for col in (2, 3)]
        jobs += [([pick(x[3], col) for x in R if DAY[x[1]] != d], True) for col in (2, 3) for d in days]
        W = list(ex.map(learn, jobs))
        for i, title in enumerate(("oven log up to now", "forecast saved 15 min ago")):
            col, day_w = 2 + i, dict(zip(days, W[2 + i * len(days):]))
            sets = {g: [(x[1], x[2], pick(x[3], col), W[i]) for x in B if x[0] == g] for g in ("2D", "3D")}
            sets["real"] = [(x[1], x[2], pick(x[3], col), day_w[DAY[x[1]]]) for x in R]
            print(f"\n=== {title}. Real cooks: noises from the other days")
            for g, xs in sets.items():
                show(g, [scores(*tr, w, True)[0] for *_, tr, w in xs])
            for n, p, tr, w in sets["real"]:
                show("  " + n + " " + p[-2:], [scores(*tr, w, True)[0]])
            res = list(ex.map(judge, [(g, n, tr, w) for g, xs in sets.items() for n, _, tr, w in xs]))
            for g in sets:
                rs = [x for x in res if x[0] == g]
                for size in SIZES:
                    fa = {}
                    for _, n, r in rs:
                        if r[size][0] < math.inf:
                            fa[n] = min(fa.get(n, 999), round(r[size][0]))
                    line = []
                    for lab in [*SLIPS, "stuck"]:
                        k, n, wt = (sum((r[size][1][lab][j] for *_, r in rs), [] if j == 2 else 0) for j in range(3))
                        line.append(f"{lab} {k}/{n}" + (f" in {np.median(wt):.0f}" if wt else ""))
                    print(f"  {g:<5} size {size} F/min: false alarms {len(fa)} of {len({x[1] for x in rs})}" + (f" {fa}" if g == "real" else "")
                          + " | " + "; ".join(line))


if __name__ == "__main__":
    main()
