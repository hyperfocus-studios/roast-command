"""The sequential detector against the first trial's check, on the first trial's faults. TEST_PLAN.md is the plan.

    PYTHONPATH=. py -3.14 scripts/anomaly/compare.py <cooks folder> freeze                   # noises, from the real roasts as they were
    PYTHONPATH=. py -3.14 scripts/anomaly/compare.py <cooks folder> run --seeds 400 --out a.json
    PYTHONPATH=. py -3.14 scripts/anomaly/compare.py pool a.json b.json"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import numpy as np

import issued  # noqa: F401  (puts probe_trust on the path)
from calibration import HELD, REAL, WARM_F
from cooks import DAY, Cook, no_oven_probe, real_cook
from detector import learn
from faults import cases, oven_unlogged
from known_oven import curve
from sequential import SURE, p_path
from trial import N_2D, N_3D, SEEDS_2D, SEEDS_3D
from tuning import Case, _sim, caught, clean, first_over, flags, from_then, frozen, judge, pmap, slip, width_for

from roastcmd.models import ProbeRole
from roastcmd.spikes import drop_spikes

DAY["prime rib"] = 25
NOISES = Path(__file__).with_name("frozen.json")
FAULTS, WAYS = ("stuck", "swapped", "oven", "put back"), ("today", "drift", "bayes", "seq")
KINDS = ("oven", "no oven", "lost")


def rows(c: Cook, ids: list[str], first: int, last: int) -> dict[str, dict[int, tuple]]:
    """{probe: {minute: (time, mean reading, expected rise)}}"""
    rs = {p: np.array([(c.minute(r.t), r.temp_f) for r in c.readings if r.role == ProbeRole.MEAT and r.probe_id == p
                       and 0 <= c.minute(r.t) <= last]).reshape(-1, 2).T for p in ids}
    out = {p: {} for p in ids}
    for m in range(max(first, HELD + 20), last):
        use = []
        for p in ids:
            t, y = rs[p]
            old, k = y[t <= m - HELD], (t >= m) & (t < m + 1)
            if len(old) and np.ptp(old) >= WARM_F and k.any():
                use.append((p, t[k].mean(), y[k].mean()))
        f = curve(c, ids, m, m) if use else None
        if f is None:
            continue
        g = np.arange(m + 2)
        for p, t, y in use:
            v = f[ids.index(p)][:m + 2]
            out[p][m] = float(t), float(y), float(np.interp(t, g, v) - np.interp(t - 1, g, v))
    return out


def first_flag(R: dict, w, last: int) -> int | None:
    """The first minute at which any probe is flagged. A minute's mean is known when the minute is over, as in the first check."""
    hits = []
    for q in R.values():
        ms = [m for m in sorted(q) if m < last]
        if len(ms) > 1:
            p = p_path(*np.array([q[m] for m in ms]).T, w)
            hits += [ms[i + 1] + 1 for i in np.flatnonzero(p > SURE)[:1]]
    return min(hits, default=None)


def noise_for(c: Cook, N: dict):
    day = DAY[c.name.split(" (")[0]] if c.group == "real" else None
    return N[f"{day} {any(r.role == ProbeRole.AMBIENT for r in c.readings)}"]


def width(c: Cook, W: dict):
    if c.name.startswith("prime rib"):      # the first check never saw it, so its settings from all its roasts apply
        return W[None, "(no oven" not in c.name]
    return width_for(c, W)


def build(a):
    kind, x, N, W = a
    if kind == "real":
        root, n, oven = x
        c = real_cook(Path(root), n)
        k = clean(c if oven else no_oven_probe(c))
    else:
        k = _sim((kind, *x))
        if k is None:
            return None
    k = flags((k, width(k.cook, W)))
    R = rows(k.cook, k.ids, 0, k.cook.pull)
    return k, R, first_flag(R, noise_for(k.cook, N), k.cook.pull) if N else None


def make(a) -> list[Case]:
    c, seed = a
    if c.name == "prime rib (no oven probe)":
        return [oven_unlogged(c, 126)]
    out = cases(c, seed)
    if any(r.role == ProbeRole.AMBIENT for r in c.readings) and c.pull > 90:       # slips: reported apart, both methods were tuned on them
        rng = np.random.default_rng([seed, 31])
        for size, dur in ((11., 10), (-11., 10), (10., 20)):
            s = int(rng.integers(45, c.pull - 30))
            case = slip(c, str(rng.choice(c.meat_ids())), s, dur, size)
            out.append(replace(case, fault=f"slip {size:+.0f} F in {dur}", deadline=min(c.pull, s + 15)))
    return out


def score(a) -> dict:
    (k, R, flag), case, N, Z = a
    out = judge(k, case, width(k.cook, Z["widths"]), Z["drift"], True)
    c = replace(case.cook or k.cook, readings=drop_spikes(case.readings))
    # until HELD minutes after a wrong reading the forecast is the same; the readings are not, so all minutes from the start are redone
    new = rows(c, k.ids, case.start - 1, case.deadline)
    both = {p: {m: v for m, v in R[p].items() if m < case.start - 1} | new[p] for p in k.ids}
    got = first_flag(both, noise_for(k.cook, N), case.deadline)
    out["seq"] = caught(from_then(got, case.deadline), from_then(flag, case.deadline), case.start, case.deadline)
    out["matters"] = abs(out["by_f"]) >= 40 if out["group"] == "real" and out["fault"] == "oven" else out["off"] > 3
    return out


def freeze(root: str) -> None:
    ks = pmap(build, [("real", (root, n, o), None, frozen()["widths"]) for n in REAL for o in (True, False)])
    jobs, keys = [], []
    for o in (True, False):
        for d in [*sorted(set(DAY.values())), None]:
            keys.append(f"{d} {o}")
            jobs.append(([tuple(np.array([q[m] for m in sorted(q)]).T) for k, R, _ in ks for q in R.values()
                          if ("(no oven" not in k.cook.name) == o and DAY[k.cook.name.split(" (")[0]] != d and len(q) > 20], True))
    NOISES.write_text(json.dumps({k: [round(float(v), 4) for v in w] for k, w in zip(keys, pmap(learn, jobs))}, indent=1) + "\n", encoding="utf-8")
    print(NOISES.read_text())


def run(root: str, shift: int, out: str) -> None:
    N, Z = json.loads(NOISES.read_text(encoding="utf-8")), frozen()
    jobs = [("real", (root, n, o), N, Z["widths"]) for o in (True, False) for n in REAL]
    jobs += [("2D", (SEEDS_2D + shift + i, h), N, Z["widths"]) for i in range(N_2D) for h in KINDS]
    jobs += [("3D", (SEEDS_3D + shift + i, h), N, Z["widths"]) for i in range(N_3D) for h in KINDS]
    ks = [k for k in pmap(build, jobs) if k]
    H = Z["drift"]
    from check import drift_path
    from tuning import DRIFT_K
    normal = [dict(cook=k.cook.name, group=k.cook.group, seq=flag, bayes=k.flag,
                   drift=first_over({m: (max(0, v[0] - H[0], v[1] - H[1]),) for m, v in drift_path(k.y, k.fs, k.cook.pull, DRIFT_K).items()}, 0))
              for k, _, flag in ks]
    use = [k for k in ks if "(lost" not in k[0].cook.name]
    seed = lambda c, i: i if c.group == "real" else int(c.name.split(" (")[0].split()[-1].split("/")[-1])
    made = pmap(make, [(k[0].cook, seed(k[0].cook, i)) for i, k in enumerate(use)])
    scored = pmap(score, [(k, c, N, Z) for k, cs in zip(use, made) for c in cs])
    Path(out).write_text(json.dumps(dict(normal=normal, rows=scored), default=float), encoding="utf-8")
    pool([out])


def pool(files: list[str]) -> None:
    D = [json.loads(Path(f).read_text(encoding="utf-8")) for f in files]
    keep = lambda part: [r for i, d in enumerate(D) for r in d[part] if i == 0 or r["group"] != "real"]
    print("False alarms before the pull")
    by = defaultdict(list)
    for r in keep("normal"):
        by[("real" if r["group"] == "real" else "simulated") + (" (" + r["cook"].split("(")[1] if "(" in r["cook"] else " as logged")].append(r)
    for g, v in sorted(by.items()):
        print(f"  {g:28}", "  ".join(f"{w} {sum(r[w] is not None for r in v)}/{len(v)}" for w in ("drift", "bayes", "seq")),
              {w: {r["cook"].split(" (")[0]: r[w] for r in v if r[w] is not None} for w in ("bayes", "seq")} if g.startswith("real") else "")
    rs = [r for r in keep("rows") if r["matters"]]
    rate = lambda v, w: 100 * float(np.mean([r[w] is not None for r in v])) if v else float("nan")
    for g in ("all", "real", "simulated"):
        print(f"Caught, {g}")
        v = [r for r in rs if g == "all" or (r["group"] == "real") == (g == "real")]
        for f in [*FAULTS, *sorted({r["fault"] for r in rs} - set(FAULTS))]:
            x = [r for r in v if r["fault"] == f]
            late = lambda w: np.median([r[w] - r["start"] for r in x if r[w] is not None] or [np.nan])
            print(f"  {f:18} n={len(x):<4}", "  ".join(f"{w} {rate(x, w):3.0f}% ({late(w):.0f} min)" for w in WAYS))
        print("  mean of the four  ", {w: round(float(np.mean([rate([r for r in v if r["fault"] == f], w) for f in FAULTS])), 1) for w in WAYS})
    cooks = defaultdict(list)
    for r in rs:
        cooks[r["cook"].split(" (")[0]].append(r)
    rng, names, diff = np.random.default_rng(1), sorted(cooks), []
    for _ in range(1000):
        s = [r for c in rng.choice(names, len(names)) for r in cooks[c]]
        diff.append(np.mean([rate([r for r in s if r["fault"] == f], "seq") - rate([r for r in s if r["fault"] == f], "bayes") for f in FAULTS]))
    print(f"sequential minus first check, mean of the four: 95% range {np.percentile(diff, 2.5):+.1f} to {np.percentile(diff, 97.5):+.1f} points")


if __name__ == "__main__":
    t0 = time.time()
    if sys.argv[1] == "pool":
        pool(sys.argv[2:])
    elif sys.argv[2] == "freeze":
        freeze(sys.argv[1])
    else:
        run(sys.argv[1], int(sys.argv[sys.argv.index("--seeds") + 1]), sys.argv[sys.argv.index("--out") + 1])
    print(f"{time.time() - t0:.0f} s")
