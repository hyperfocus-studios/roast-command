"""Practice cooks for the setup page: `POST /api/practice_cooks` and `GET /api/stories` (docs/SERVER.md, "Practice cooks").

The simulation is roastcmd/presim.py. This decides who may start a run and when. A real cook always comes first: no run
starts while any cook is active, and one that is going stops as soon as a cook starts. Nothing is saved.
"""
from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

from .. import planner, presim, presim_stories, profiles
from ..engine import unsafe_pull_note
from ..limits import check_cook
from ..models import CookPlan, Phase, Roast
from ..store import roast_from_dict
from .guard import read_json

BUSY_COOK = "Finish or close the current cook first. Practice cooks are off so they can't slow it"
CHECK_EVERY_S = 0.25        # how soon a run notices that a cook has started
STOPPING = "the server is stopping"
WAIT_FOR_SLOT_S = 3.0       # a run the page has just left needs a moment to end


def cook_active(hub: Any) -> bool:
    return any(s.eng.phase_at(s.now()) != Phase.DONE for s in hub.sessions)


def practice_run(roast: Roast, plan: CookPlan, n: Any, with_stories: Any, now: datetime) -> tuple[dict[str, Any], presim.Run]:
    """(the plan the cooks share, for the page; the run, not started). ValueError for a plan that can't be practiced."""
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= presim.MAX_COOKS:
        raise ValueError(f"n must be a whole number from 1 to {presim.MAX_COOKS}")
    if not isinstance(with_stories, bool):
        raise ValueError("stories must be true or false")
    presim.check(roast, plan, with_stories)
    put = planner.put_in_time(roast, plan)
    late = bool(put and put["put_in_at"] < now)
    if plan.dinner_time is not None and plan.dinner_time - now > timedelta(days=2):
        raise ValueError("Dinner must be within two days")
    t_in = put["put_in_at"] if put and not late else now
    unsafe = unsafe_pull_note(roast.cut, plan.pull_temp_f)
    # an earlier start can't be before now
    room = 0 if put is None or late else int((t_in - now).total_seconds() // 60)
    head = {"n": n, "can_start_earlier_min": room, "t_in": t_in.isoformat(), "starts_now": late,
            "dinner": plan.dinner_time and plan.dinner_time.isoformat(), "post_pull_min": planner.post_pull_minutes(plan),
            "pull_temp_f": plan.pull_temp_f, "safe_temp_f": profiles.safe_temp_f(roast.cut), "notes": [unsafe] if unsafe else []}
    return head, presim.Run(roast, plan, t_in, n, with_stories)


class Practice:
    """The one run the server allows at a time. A `finish` for every `take` that gave the slot. It is free again only once
    the run's processes have ended, so there are never more than presim.MAX_WORKERS of them."""

    def __init__(self) -> None:
        self._slot = threading.Lock()
        self._run: presim.Run | None = None
        self.stopped = False        # the server is ending

    async def take(self) -> bool:
        for _ in range(round(WAIT_FOR_SLOT_S / 0.1)):
            if self.stopped:
                return False
            if self._slot.acquire(blocking=False):
                return True
            await asyncio.sleep(0.1)
        return False

    def start(self, run: presim.Run) -> None:
        self._run = run
        if self.stopped:
            run.close()
        run.start()

    def finish(self, run: presim.Run) -> None:
        run.close()
        self._run = None
        self._slot.release()

    def stop(self) -> None:
        """The server is ending: close the run, and its stream ends itself (`launch.make_server`)."""
        self.stopped = True
        if (run := self._run) is not None:
            run.close()


def add_practice_routes(app: FastAPI, hub: Any, has_key: Callable[[Request], bool], reply: Callable[..., Any],
                        plan_from_body: Callable[[dict, datetime], CookPlan]) -> Practice:
    practice = Practice()

    @app.get("/api/stories")
    async def get_stories():
        return reply(await asyncio.to_thread(presim_stories.stories))

    @app.post("/api/practice_cooks")
    async def post_practice_cooks(request: Request):
        if not has_key(request):
            return reply({"ok": False, "message": "control key required"}, 403)
        body = await read_json(request)
        if cook_active(hub):
            return reply({"ok": False, "message": BUSY_COOK}, 409)

        def prepare() -> tuple[dict[str, Any], presim.Run]:
            now = hub.now()
            plan = plan_from_body({k: v for k, v in (body.get("plan") or {}).items() if k != "cookers"}, now)
            p = profiles.get_profile(plan.profile)      # the same defaults and limits as POST /api/cook
            roast = roast_from_dict({"cut": p.cut, "bone_in": p.bone_in, **(body.get("roast") or {})})
            profiles.check_cut(roast.cut)
            check_cook(roast, plan)
            return practice_run(roast, plan, body.get("n", 42), body.get("stories", False), now)
        try:
            head, run = await asyncio.to_thread(prepare)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as e:
            return reply({"ok": False, "message": str(e)}, 400)

        async def lines():      # the slot is taken in here: a stream that is never read must not keep it
            if not await practice.take():
                why = STOPPING if practice.stopped else "Practice cooks are running on another screen. Try again when they finish"
                yield json.dumps({"error": why}) + "\n"
                return
            cooks: list[asyncio.Future] = []
            try:
                if cook_active(hub):    # it started while this waited
                    yield json.dumps({"error": BUSY_COOK}) + "\n"
                    return
                yield json.dumps(head) + "\n"
                await asyncio.to_thread(practice.start, run)
                earlier, batch = 0, run.futures
                while True:             # the plan as it is, then once more with the earlier start that it suggests
                    now_running = [asyncio.wrap_future(f) for f in batch]
                    cooks += now_running
                    left, results = set(now_running), []
                    while left:
                        done, left = await asyncio.wait(left, timeout=CHECK_EVERY_S, return_when=asyncio.FIRST_COMPLETED)
                        if practice.stopped or cook_active(hub):
                            yield json.dumps({"error": STOPPING if practice.stopped else "a cook started"}) + "\n"
                            return
                        for f in done:
                            results.append(f.result())
                            if not earlier:
                                yield json.dumps(results[-1]) + "\n"
                    if earlier:
                        yield json.dumps({"earlier_min": earlier, "on_time": sum(map(presim.on_time, results))}) + "\n"
                        return
                    want = presim.start_earlier(results)
                    earlier = min(want or 0, head["can_start_earlier_min"] // 5 * 5)
                    if not earlier:
                        return
                    batch = run.again(earlier)
            except Exception as e:      # the status line has gone out already, so the page is told in the stream
                yield json.dumps({"error": str(e) or type(e).__name__}) + "\n"
            finally:
                for f in cooks:         # nobody will ask for the rest: without this asyncio logs each as an error
                    if not f.cancel() and not f.cancelled():
                        f.exception()
                # also when the page went away. In its own thread, because this may be a canceled task that can't wait
                threading.Thread(target=practice.finish, args=(run,)).start()
        return StreamingResponse(lines(), media_type="application/x-ndjson")
    return practice
