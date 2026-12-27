"""Chooses the clip on cooks already seen, before the freeze: false alarms, and sudden and slow slips caught within 15 minutes.

    PYTHONPATH=. py -3.14 scripts/anomaly/pick_clip.py <cache file of known_oven.py>"""
import pickle
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from detector import DAY, learn
from sequential import SURE, p_path

SLIPS = {"5 F at once": (5, .01), "10 F at once": (10, .01), "-10 F at once": (-10, .01), "11 F in 10": (11, 10), "5 F in 10": (5, 10), "10 F in 20": (10, 20), "stuck": (0, 0)}


def judge(a):
    g, n, (t, y, r), w, clip, cap = a
    first = lambda yy, k: next((float(m) for m, p in zip(t[k][1:], p_path(t[k], yy[k], r[k], w, clip=clip, cap=cap)) if p > SURE), np.inf)
    flag, got = first(y, t > 0), {}
    for lab, (f, dur) in SLIPS.items():
        for st in np.arange(t[0] + 10, t[-1] - 15, 15):
            if flag > st:
                y2 = y + f * np.clip((t - st) / dur, 0, 1) if dur else np.where(t > st, np.interp(st, t, y), y)
                h = first(y2, t <= st + 15)
                got.setdefault(lab, []).append(h < flag)
    return g, n, clip, cap, flag, got


if __name__ == "__main__":
    got = pickle.load(open(sys.argv[1], "rb"))
    xs = [x for d in got[45:] for x in d]
    R = [x for x in xs if x[0] == "real"]
    tr = lambda x: (x[3][0], x[3][1], x[3][2])
    with ProcessPoolExecutor(10) as ex:
        days = sorted(set(DAY.values()))
        W = dict(zip([*days, None], ex.map(learn, [([tr(x) for x in R if DAY[x[1]] != d], True) for d in [*days, None]])))
        V = [(1e9, 20.), (1e9, 1e9), (3., 20.), (3., 1e9), (2., 20.)]
        res = list(ex.map(judge, [(x[0], x[1], tr(x), W[DAY[x[1]] if x[0] == "real" else None], *v) for v in V for x in xs], chunksize=4))
    print("noises from all real roasts", np.round(W[None], 3))
    for v in V:
        for g in ("real", "2D", "3D"):
            rs = [r for r in res if r[2:4] == v and r[0] == g]
            fa = {r[1] for r in rs if r[4] < np.inf}
            print(f"clip {v[0]:.0f} cap {v[1]:.0f} {g:5} false alarms {len(fa)} of {len({r[1] for r in rs})}", sorted(fa) if g == "real" else "", "|",
                  "; ".join(f"{k} {100 * np.mean(sum((r[5].get(k, []) for r in rs), [])):.0f}%" for k in SLIPS))
