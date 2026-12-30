"""Build web/fixtures/cookers.json, what GET /api/cookers/profiles returns, from made-up ovens, and cooker_test.json, what
GET /api/cookers/test returns in each step of an empty-oven test.

    python web/fixtures/make_cookers.py        (from the project root)

Three simulated cookers with different habits. Their logs go through the app's own code (roastcmd/cooker_runs.py), so
the format is the real one. The forecasts are invented to show the chart: they are not the app's forecasts.
"""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from roastcmd.cooker_profile import load_run  # noqa: E402
from roastcmd.cooker_runs import CookerRuns, run_data  # noqa: E402
from roastcmd.cooker_test import CookerTests  # noqa: E402
from roastcmd.cookers import CookerStore  # noqa: E402
from roastcmd.models import ProbeRole, Reading  # noqa: E402
from roastcmd.server.app import dumps  # noqa: E402
from roastcmd.store import CookStore  # noqa: E402

OUT = Path(__file__).resolve().parent / "cookers.json"
TEST_OUT = OUT.with_name("cooker_test.json")
TZ = timezone(timedelta(hours=-8))
ROOM = 70.0
# rate: F/min while heating. over: how far a change sails past the set point. swing: half a thermostat cycle.
OVENS = {
    "kitchen-oven": {"name": "Kitchen oven", "kind": "oven", "rate": 25, "over": 62, "offset": -4, "swing": 5, "tau": 42, "door": 0.32},
    "upper-oven": {"name": "Upper oven", "kind": "oven", "rate": 20, "over": 9, "offset": 3, "swing": 7, "tau": 50, "door": 0.13},
    "smoker": {"name": "Garage smoker", "kind": "smoker", "rate": 6, "over": 16, "offset": 2, "swing": 4, "tau": 95, "door": 0.2},
}


def air(oven: dict, steps: list[tuple], minutes: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """One reading every 12 s. ``steps`` are (minute, kind, set point)."""
    rng, dt = np.random.default_rng(seed), 0.02
    n = int(minutes / dt)
    f, t, sp, heat, boost, todo = np.empty(n), ROOM, None, False, False, list(steps)
    over = oven["over"]
    for i in range(n):
        while todo and todo[0][0] <= i * dt:
            _, kind, new = todo.pop(0)
            if kind in ("door", "load") and t > 150:
                t -= oven["door"] * (t - ROOM)
            if kind == "off":
                sp, heat, boost = None, False, False
            elif kind in ("setpoint", "load"):
                sp, heat, boost, over = new, True, True, oven["over"] * rng.uniform(0.8, 1.2)
        if sp is not None:
            if boost:
                heat = t < sp + over
                boost = heat
            elif t >= sp + oven["offset"] + oven["swing"]:
                heat = False
            elif t <= sp + oven["offset"] - oven["swing"]:
                heat = True
        t += oven["rate"] * dt if heat else -(t - ROOM) * dt / oven["tau"]
        f[i] = t
    return np.arange(0, minutes, dt)[:n:10], f[::10] + rng.normal(0, 0.4, len(f[::10]))


def write_cook(store: CookStore, cid: str, oven_id: str, steps: list[tuple], minutes: float, seed: int) -> None:
    t0 = datetime.strptime(cid[:13], "%Y%m%d-%H%M").replace(tzinfo=TZ)
    m, f = air(OVENS[oven_id], steps, minutes, seed)
    folder = store.path(cid)
    folder.mkdir(parents=True)
    cold = steps[0][1] == "load"
    (folder / "plan.json").write_text(json.dumps({"cold_start": cold, "cookers": {"low_roast": oven_id}}), encoding="utf-8")
    (folder / "roast.json").write_text("{}", encoding="utf-8")
    (folder / "readings.jsonl").write_text("".join(json.dumps(
        {"t": (t0 + timedelta(minutes=float(a))).isoformat(), "probe_id": "oven", "role": "ambient", "temp_f": round(float(b), 1)}) + "\n"
        for a, b in zip(m, f)), encoding="utf-8")
    note = {"load": "", "setpoint": "setpoint", "door": "door"}
    (folder / "events.jsonl").write_text("".join(json.dumps(
        {"t": (t0 + timedelta(minutes=a)).isoformat(), "phase": "low_roast", "oven_setpoint_f": sp, "note": note[k]}) + "\n"
        for a, k, sp in steps), encoding="utf-8")


def empty_run(folder: Path, oven_id: str, day: str, name: str, steps: list[tuple], minutes: float, seed: int) -> dict:
    t0 = datetime.fromisoformat(day).replace(hour=9, tzinfo=TZ)
    m, f = air(OVENS[oven_id], steps, minutes, seed)
    log = folder / f"{oven_id}-{day}.jsonl"
    log.write_text("".join(json.dumps({"t": (t0 + timedelta(minutes=float(a))).isoformat(), "role": "ambient", "temp_f": round(float(b), 1)}) + "\n"
                           for a, b in zip(m, f)), encoding="utf-8")
    log.with_suffix(".events.jsonl").write_text("".join(json.dumps(
        {"t": (t0 + timedelta(minutes=a)).isoformat(), "kind": k, "setpoint_f": sp, "text": k}) + "\n" for a, k, sp in steps), encoding="utf-8")
    return run_data(load_run(log), f"{oven_id}-{day}", name)


def forecast(run: dict, good: float, plain: float, seed: int) -> dict:
    """Made up: the measured air, missed by a smooth error of the size asked for."""
    rng = np.random.default_rng(seed)
    m, f = np.array(run["air"]).T
    start = next(c["at_min"] for c in run["commands"] if c["kind"] in ("load", "setpoint"))
    end = next((c["at_min"] for c in run["commands"] if c["kind"] == "off"), float(m[-1]))
    points = []
    for now in np.arange(start + 10, end - 15, 10):
        t = np.arange(now + 0.4, min(now + 60, end), 2.0)
        real = np.interp(t, m, f)
        wave = np.sin((t - now) / 18 + rng.uniform(0, 6))
        a, b = real + good * wave * 1.4, real - plain * np.abs(wave) * 1.3 * rng.choice((1, 1, -0.6))
        miss = [round(float(np.sqrt(np.mean((x - real) ** 2))), 1) for x in (a, b)]
        points.append({"now_min": round(float(now), 1), "t_min": np.round(t, 1).tolist(), "with_f": np.round(a).tolist(),
                       "without_f": np.round(b).tolist(), "with_err_f": miss[0], "without_err_f": miss[1]})
    return {"run": run["id"], "start_min": start, "end_min": end, "points": points,
            **{k: round(float(np.mean([p[e] for p in points])), 1) for k, e in (("with_f", "with_err_f"), ("without_f", "without_err_f"))}}


def test_states(cookers: CookerStore, oven_id: str) -> dict:
    """The view of a test while it waits for each step, by that step, and with the signal or the radio gone."""
    t0, probe = datetime(2026, 11, 28, 9, 0, tzinfo=TZ), {"probe_label": "Oven air", "cook": None, "radio": True}
    marks = [("on", 1, 3), ("preheated", 17, 11), ("door", 63, 30), ("door_closed", 64, 63.4), ("off", 79, 72), ("save", 112, 95)]   # when it is marked, when it is shown
    m, f = air(OVENS[oven_id], [(1, "setpoint", 350), (63, "door", 350), (79, "off", None)], 112, 8)
    tests, out, last = CookerTests(cookers), {}, 0.0
    tests.start(oven_id, Reading(t0, "tp07s-1", ProbeRole.AMBIENT, 70.2, "sim"), 350, t0)
    tid = tests._test.id

    def feed(until: float) -> None:
        nonlocal last
        for a, b in zip(m, f):
            if last < a <= until:
                tests.feed(Reading(t0 + timedelta(minutes=float(a)), "tp07s-1", ProbeRole.AMBIENT, round(float(b), 1), "sim"))
        last = until
    for step, done, shown in marks:
        shown = min(shown, done)
        feed(shown)
        out[step] = tests.view(t0 + timedelta(minutes=shown), lambda _: probe)
        if step == "door":
            out["quiet"] = tests.view(t0 + timedelta(minutes=shown + 4), lambda _: probe)
            out["radio_off"] = tests.view(t0 + timedelta(minutes=shown + 4), lambda _: {**probe, "radio": False})
            out["in_cook"] = tests.view(t0 + timedelta(minutes=shown), lambda _: {**probe, "cook": "Prime rib"})
        feed(done)
        if step == "off":
            tests.mark(oven_id, tid, step, t0 + timedelta(minutes=done), skip=True)
            out["skipped"] = tests.view(t0 + timedelta(minutes=done), lambda _: probe)
            tests.undo(oven_id, tid, step)
        if step != "save":
            tests.mark(oven_id, tid, step, t0 + timedelta(minutes=done))
    return json.loads(dumps(out))


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        store, cookers = CookStore(data / "cooks"), CookerStore(data / "cookers")
        for cid, o in OVENS.items():
            (cookers.root / cid).mkdir(parents=True)
            (cookers.root / cid / "cooker.json").write_text(json.dumps({"name": o["name"], "kind": o["kind"]}), encoding="utf-8")
        write_cook(store, "20261003-1510-prime-rib", "kitchen-oven", [(1, "load", 225), (95, "setpoint", 250), (170, "door", 250)], 230, 1)
        write_cook(store, "20261017-1430-pork-loin", "kitchen-oven", [(1, "setpoint", 350), (32, "load", 350), (75, "setpoint", 325)], 130, 2)
        write_cook(store, "20261107-1600-top-loin", "kitchen-oven", [(1, "load", 200), (60, "setpoint", 225), (120, "setpoint", 210)], 190, 3)
        write_cook(store, "20261010-0800-pork-shoulder", "smoker", [(1, "load", 225), (160, "door", 225), (240, "setpoint", 250)], 340, 4)
        write_cook(store, "20261114-0730-brisket", "smoker", [(1, "load", 225), (180, "setpoint", 275)], 380, 5)
        test = [(0.5, "setpoint", 225), (25, "setpoint", 350), (62, "setpoint", 325), (100, "setpoint", 375), (130, "door", 375), (145, "off", None)]
        kitchen = empty_run(data, "kitchen-oven", "2026-10-24", "Empty oven, Oct 24", test, 185, 6)
        upper = empty_run(data, "upper-oven", "2026-10-24", "Empty oven, Oct 24", test, 185, 7)
        runs = CookerRuns(store, cookers)
        measured = {r["id"]: r for c in runs.catalog()["cookers"] for r in c["runs"]}
        cooks = [measured[k] for k in ("20261003-1510-prime-rib", "20261017-1430-pork-loin", "20261107-1600-top-loin")]
        for cid, extra, scored, sizes in (("kitchen-oven", [kitchen], [*cooks, kitchen], (9, 24)), ("upper-oven", [upper], [upper], (14, 11))):
            (cookers.root / cid / "profile.json").write_text(json.dumps(
                {"runs": extra, "forecast": [forecast(r, *sizes, seed=i) for i, r in enumerate(scored)]}), encoding="utf-8")
        got = runs.catalog()
        states = test_states(cookers, "kitchen-oven")
    TEST_OUT.write_text(json.dumps(states, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    OUT.write_text(json.dumps(got, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    for c in got["cookers"]:
        print(c["name"], c["status"], [(r["name"], len(r["changes"]), len(r["holds"]), len(r["doors"]), len(r["cooldowns"])) for r in c["runs"]],
              [(t["with_f"], t["without_f"]) for t in c["forecast"]])


if __name__ == "__main__":
    main()
