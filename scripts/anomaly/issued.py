"""What the forecast has to give the detector, and nothing more: for each meat probe, a middle and a spread for each of the
next minutes, stamped with the minute it was issued. Taken from the engine's own ensemble; the engine is not changed."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "probe_trust"))
from cooks import Cook  # noqa: E402

from roastcmd.engine import ENSEMBLE, CookEngine  # noqa: E402
from roastcmd.fit import NFIX, RHO_MAX  # noqa: E402
from roastcmd.physics import c2f, temp_at  # noqa: E402

AHEAD = 20          # minutes
FIRST = 20          # the first forecast, minutes after the roast went in


@dataclass
class Issued:
    at: int             # minute it was made: it has seen every reading up to then and none after
    mid: np.ndarray     # (probes, AHEAD + 1) F, at minutes at, at + 1, ...
    sd: np.ndarray


def issue(c: Cook, ids: list[str], m: int) -> Issued | None:
    e = CookEngine(c.roast, c.plan)
    e.events = [x for x in c.events if x.t <= c.at(m)]
    e.readings = [r for r in c.readings if r.t <= c.at(m)]
    fc = e._build(c.at(m))
    if any(p not in fc.fit.probe_ids for p in ids):
        return None
    fc.air_c = fc.air_c[:m + AHEAD + 2]
    cols = [NFIX + fc.fit.probe_ids.index(p) for p in ids]
    runs = []
    for th in fc.fit.samples(ENSEMBLE):
        fld = e._simulate(fc, th)[1]
        runs.append([c2f(temp_at(fld, float(np.clip(th[j], 0, RHO_MAX))))[m:m + AHEAD + 1] for j in cols])
    runs = np.array(runs)
    return Issued(m, np.median(runs, 0), runs.std(0, ddof=1))


def all_issued(c: Cook, ids: list[str]) -> dict[int, Issued]:
    out = {m: issue(c, ids, m) for m in range(FIRST, c.pull)}
    return {m: f for m, f in out.items() if f is not None}
