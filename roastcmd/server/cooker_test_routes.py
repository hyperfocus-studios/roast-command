"""The guided empty-oven test over HTTP (docs/SERVER.md "Empty-oven test"): one GET to show it, one POST to act on it."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request

from ..cookers import NoCooker
from ..cooker_test import TestBusy
from ..models import Phase, ProbeRole
from .guard import read_json


def cook_with(hub: Any, probe_id: str) -> str | None:
    """The name of a cook that is running and holds this probe."""
    with hub._mx:
        slots = [hub.slots[c] for c in hub.assignments.holders(probe_id) if c in hub.slots]
    return next((s.name for s in slots if s.session.eng.phase_at(hub.now()) != Phase.DONE), None)


def probe_view(hub: Any, probe_id: str) -> dict[str, Any]:
    label = hub.radio.labels().get(probe_id, "") if hub.radio else ""
    return {"probe_label": label, "cook": cook_with(hub, probe_id), "radio": bool(hub.radio and hub.radio.running)}


def act(hub: Any, cooker_id: str, body: dict[str, Any]) -> str:
    tests, test, step, now = hub.cooker_tests, body.get("test"), body.get("step"), hub.now()
    match body.get("do"):
        case "start":
            pid = body.get("probe_id")
            if hub.radio is None or not hub.radio.running:
                raise ValueError("the radio is off")
            if not isinstance(pid, str) or hub.radio.roles().get(pid) != ProbeRole.AMBIENT.value:
                raise ValueError("pick an oven probe")
            if (cook := cook_with(hub, pid)) is not None:
                raise TestBusy(f"this probe is in use by {cook}. Pick another, or wait until that cook is done")
            with hub._mx:   # so the cooker cannot be deleted in between
                return tests.start(cooker_id, hub.radio_last.get(pid), body.get("setpoint_f"), now)
        case "mark":
            return tests.mark(cooker_id, test, step, now, body.get("ago_min", 0))
        case "skip":
            return tests.mark(cooker_id, test, step, now, skip=True)
        case "undo":
            return tests.undo(cooker_id, test, step)
        case "cancel":
            return tests.cancel(cooker_id, test)
        case "save":
            return tests.save(cooker_id, test)
    raise ValueError("do must be start, mark, skip, undo, cancel or save")


def add_cooker_test_routes(app: FastAPI, hub: Any, has_key: Callable[[Request], bool], reply: Callable[..., Any]) -> None:
    def show() -> dict[str, Any]:
        return hub.cooker_tests.view(hub.now(), lambda pid: probe_view(hub, pid))

    @app.get("/api/cookers/test")
    async def get_cooker_test():
        return reply(await asyncio.to_thread(show))

    @app.post("/api/cookers/{cooker_id}/test")
    async def post_cooker_test(cooker_id: str, request: Request):
        """Every answer has the test as it is now, so a page that was behind another screen catches up."""
        if not has_key(request):
            return reply({"ok": False, "message": "control key required"}, 403)
        body = await read_json(request)
        code = 200
        try:
            message = await asyncio.to_thread(act, hub, cooker_id, body)
        except NoCooker:
            code, message = 404, "there is no such cooker"
        except ValueError as e:       # written for the page
            code, message = 409 if isinstance(e, TestBusy) else 400, str(e)
        except OSError as e:
            code, message = 500, f"the change could not be saved: {e.strerror}"
        return reply({"ok": code == 200, "message": message, **await asyncio.to_thread(show)}, code)
