"""Generate debrief.json: the past cooks page without a server.

    python web/fixtures/make_debrief_fixture.py

Every cook in it is simulated (roastcmd.sim, through the demo's timeline). Never build it from a real cook.
The first three cooks are a finished one, one that a power cut stopped in the oven, with a half-written event that its
`problems` name, and one that was only set up. Four more are the cooks the Record page's personal records link to (RECORD_COOKS).
Their alerts are samples, not raised by the simulation. They come from notices.json, which the Notifications page
reads, so that both pages list the same ones: change an alert there, then run this again.
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from roastcmd.archive import IMPORTED, is_imported  # noqa: E402
from roastcmd.debrief import crew_names, debrief, list_cooks, write_notes  # noqa: E402
from roastcmd.engine import CookEngine  # noqa: E402
from roastcmd.models import CrewMember, Phase, PhaseEvent, ProbeRole, Reading  # noqa: E402
from roastcmd.server.app import jsonable  # noqa: E402
from roastcmd.server.demo import demo_timeline  # noqa: E402
from roastcmd.server.replay_check import StepClock  # noqa: E402
from roastcmd.session import CookSession  # noqa: E402
from roastcmd.store import CookStore  # noqa: E402
from roastcmd import notices, timed_notes  # noqa: E402

TZ = timezone(timedelta(hours=-8))
PREDICT_EVERY = timedelta(minutes=5)
# The four cooks the Record fixture (awards.json, "records") links to, with the ids it uses. The links open this page,
# so the cooks must be here, and their weight, rest and forecast error must match the records (#385).
# (seed, start, label, extra demo_timeline arguments)
RECORD_COOKS = [(123, datetime(2026, 9, 5, 4, 0, tzinfo=TZ), "prime_rib-6", {"ribs": 5}),         # 12 lb
                (22, datetime(2026, 11, 26, 11, 0, tzinfo=TZ), "prime_rib-10", {"rest_min": 40.0}),   # 40 min rest
                (24, datetime(2026, 12, 5, 9, 0, tzinfo=TZ), "prime_rib-11", {}),
                (23, datetime(2026, 12, 12, 10, 0, tzinfo=TZ), "prime_rib-12", {})]   # forecast 0.6 min early


def record(store: CookStore, seed: int, start: datetime, label: str, until: datetime | None = None,
           silent: tuple[datetime, datetime] | None = None, extra: tuple = (), plans: tuple = (),
           **timeline) -> str:
    """Play a simulated cook through a CookSession, predicting every 5 minutes as the server would.
    `plans` holds (time, change) for what the cook changes in the plan: change(session)."""
    roast, plan, items = demo_timeline(seed, start, **timeline)
    clock = StepClock(start)
    s = CookSession(store, store.create(roast, plan, start, label), CookEngine(roast, plan), clock=clock)
    due = start
    for t, it in sorted([*items, *((x.t, x) for x in extra), *plans], key=lambda x: x[0]):
        if until and t > until:
            break
        while due <= t and s.eng.phase_start(Phase.DONE) is None:
            s.predict(due)
            due += PREDICT_EVERY
        clock.t = t
        if callable(it):
            it(s)
        elif isinstance(it, PhaseEvent):
            s.add_event(it.phase, it.t, it.oven_setpoint_f, it.note)
            s.predict(t)
        elif not (silent and it.probe_id == "tp08s-2" and silent[0] < t < silent[1]):
            s.ingest_reading(replace(it, source=it.source if it.source == "manual" else "rtl_433"))
    return s.cid


def keep_alerts(store: CookStore) -> None:
    """Save the sample alerts of these cooks in their folders, oldest first, as the server would."""
    samples = json.loads(Path(__file__).with_name("notices.json").read_text(encoding="utf-8"))["cooks"]
    cooks = set(store.list_cooks())
    for n in sorted((n for n in samples if n["cook_id"] in cooks), key=lambda n: datetime.fromisoformat(n["t"])):
        if not notices.record(store, n):
            raise ValueError(f"alert {n['id']} in notices.json was not kept")


def build() -> dict:
    """What debrief.json holds."""
    with tempfile.TemporaryDirectory() as tmp:
        store = CookStore(tmp)
        day = datetime(2026, 11, 26, 14, 10, tzinfo=TZ)
        drop = day + timedelta(minutes=95)
        cid = record(store, 7, day, "simulated-roast", silent=(drop, drop + timedelta(minutes=9)), extra=(
            PhaseEvent(day + timedelta(minutes=70), Phase.LOW_ROAST, note="door"),
            Reading(day + timedelta(minutes=71), "manual-ambient-1", ProbeRole.AMBIENT, 262.0, "manual")), plans=(
            (day + timedelta(minutes=110), lambda s: s.set_dinner(s.eng.plan.dinner_time + timedelta(minutes=30))),
            (day + timedelta(minutes=111), lambda s: s.set_rest_min(40))))
        store.save_crew(cid, (CrewMember("Sam"), CrewMember("Alex")))
        write_notes(store.path(cid), "Simulated cook.\nOven runs hot: try 240 next time.")
        timed_notes.save(store.path(cid), {"id": "n-5f1c2a9b7d3e4f60a1b2c3d4", "t": "2026-11-26T16:10:00-08:00", "text": "Added a cup of water to the pan."},
                         None, day + timedelta(days=1))
        stop = record(store, 11, day - timedelta(days=12), "simulated-stop", until=day - timedelta(days=12) + timedelta(minutes=80))
        with open(store.path(stop) / "events.jsonl", "ab") as f:   # a power cut stopped it halfway through a line (#650)
            f.write(b'{"t": "2026-11-14T15:30:00-08:00", "phase": "low_ro')
        roast, plan, _ = demo_timeline(3, day - timedelta(days=30))
        store.create(roast, plan, day - timedelta(days=30))
        for seed, when, label, changes in RECORD_COOKS:
            record(store, seed, when, label, **changes)
        keep_alerts(store)
        first = store.list_cooks()[0]   # the oldest came from someone else
        (store.path(first) / IMPORTED).write_text("{}", encoding="utf-8")
        return {"_comment": "Generated by make_debrief_fixture.py from simulated cooks. "
                            "cooks, can_control, data_folder = GET /api/cooks, debriefs = GET /api/cooks/<id>/debrief by id.",
                **jsonable({"cooks": [{**c, "imported": is_imported(store, c["id"])} for c in list_cooks(store)],
                            "can_control": True,
                            "data_folder": {"path": "/home/cook/roast-command/data/cooks", "cooks": len(store.list_cooks()),
                                            "cookers": 2, "container": False, "new": False},
                            "debriefs": {
                    c: {**debrief(store, c), "crew_names": crew_names(store), "can_control": True} for c in reversed(store.list_cooks())}})}


def main() -> None:
    out = build()
    path = Path(__file__).with_name("debrief.json")
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(path, path.stat().st_size, [(c["id"], c["error_min"]) for c in out["cooks"]])


if __name__ == "__main__":
    main()
