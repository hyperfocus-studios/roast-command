"""Past cooks: the list, a cook's debrief, its notes, and the timed notes in its log (docs/VIEW_STATE.md, "Past cooks")."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import Response

from .. import debrief, timed_notes
from ..archive import is_imported

class MissingFile(ValueError):
    """A file of the cook is gone. The message holds a bare file name, so it is safe to show."""


log = logging.getLogger(__name__)
BODY_MAX = 64 * 1024  # bytes: room for the longest note, whatever characters it uses


def data_folder(hub: Any, cook_count: int) -> dict[str, Any]:
    """Which folder the cooks are read from, and whether it looks new (#591): no cooks and no saved cookers.

    `new` is only for a live server on a folder that lasts: a demo, a replay, or a simulated radio without `--data`
    uses a temp folder, which is empty on every start. A cookers folder that cannot be read counts as not new."""
    from .launch import in_container
    try:
        cookers = len(hub.cookers.list())
    except OSError:
        cookers = None
    return {"path": str(hub.store.root.resolve()), "cooks": cook_count, "cookers": cookers or 0,
            "container": in_container(),
            "new": hub.mode == "live" and not hub.temp_data and cook_count == 0 and cookers == 0}


def add_debrief_routes(app: FastAPI, hub: Any, can_control: Callable[[Request], bool],
                       reply: Callable[..., Response]) -> None:
    """`hub` is the app's Hub, `can_control` checks a request's control key, `reply(obj, status)` is JSON."""

    def check_id(cook_id: str) -> None:
        # Only a name that is in the cooks folder: "..", a drive or a backslash never reach the disk.
        if cook_id not in hub.store.list_cooks():
            raise FileNotFoundError(f"no cook {cook_id!r}")

    def load(cook_id: str) -> dict[str, Any]:
        check_id(cook_id)
        try:
            return debrief.debrief(hub.store, cook_id)
        except FileNotFoundError as e:   # the cook is there, a file in it is not: as damaged as a bad one
            raise MissingFile(f"{Path(e.filename or '').name or 'a file'} is missing") from None

    def save(cook_id: str, text: Any) -> str:
        check_id(cook_id)
        return debrief.write_notes(hub.store.path(cook_id), text)

    def save_timed(cook_id: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        check_id(cook_id)
        now = max(datetime.now().astimezone(), hub.clock.now())   # a demo's clock runs ahead
        return timed_notes.save(hub.store.path(cook_id), body.get("note"), body.get("was"), now)

    def delete_timed(cook_id: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        check_id(cook_id)
        return timed_notes.delete(hub.store.path(cook_id), body.get("id"), body.get("was"))

    def read_timed(cook_id: str) -> list[dict[str, Any]]:
        return timed_notes.read(hub.store.path(cook_id))

    async def change_timed(cook_id: str, request: Request, change: Callable[..., list[dict[str, Any]]], done: str) -> Response:
        if not can_control(request):
            return reply({"ok": False, "message": "control key required"}, 403)
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > BODY_MAX:
                return reply({"ok": False, "message": f"a note can be at most {timed_notes.MAX_TEXT:,} characters"}, 413)
        try:
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError("expected a JSON object")
            try:
                notes = await asyncio.to_thread(change, cook_id, body)
            except timed_notes.Conflict as e:   # with the notes as they are now, so the page can show them
                notes = await asyncio.to_thread(read_timed, cook_id)
                return reply({"ok": False, "message": str(e), "timed_notes": debrief.log_notes(notes)}, 409)
        except FileNotFoundError:
            return reply({"ok": False, "message": f"no cook {cook_id!r}"}, 404)
        except (ValueError, RecursionError) as e:
            return reply({"ok": False, "message": str(e)}, 400)
        except OSError as e:
            return reply({"ok": False, "message": f"the note could not be saved: {e.strerror}"}, 500)
        return reply({"ok": True, "message": done, "timed_notes": debrief.log_notes(notes)})

    def list_all() -> list[dict[str, Any]]:
        return [{**c, "imported": is_imported(hub.store, c["id"])} for c in debrief.list_cooks(hub.store)]

    @app.get("/api/cooks")
    async def get_cooks(request: Request):
        try:
            cooks = await asyncio.to_thread(list_all)
            control = can_control(request)
            body: dict[str, Any] = {"cooks": cooks, "can_control": control}
            if control:   # a path can hold a person's name: not for a view-only link
                body["data_folder"] = await asyncio.to_thread(data_folder, hub, len(cooks))
            return reply(body)
        except OSError as e:
            return reply({"ok": False, "message": f"the cooks folder could not be read: {e.strerror}"}, 500)

    @app.get("/api/cooks/{cook_id}/debrief")
    async def get_debrief(cook_id: str, request: Request):
        try:
            d = await asyncio.to_thread(load, cook_id)
        except FileNotFoundError:
            return reply({"ok": False, "message": f"no cook {cook_id!r}"}, 404)
        except MissingFile as e:
            return reply({"ok": False, "message": f"this cook's files could not be read ({e})"}, 400)
        except Exception:  # its files are there but hold something that does not load
            log.exception("debrief of %s failed", cook_id)  # details stay in the server log, not in the reply
            return reply({"ok": False, "message": "this cook's files could not be read; see the server window for details"}, 400)
        control = can_control(request)
        if control:   # only the form uses them; and `debrief()` runs for every cook in the Record, which must not read every roast.json
            d["crew_names"] = await asyncio.to_thread(debrief.crew_names, hub.store)
        return reply({**d, "can_control": control})

    @app.post("/api/cooks/{cook_id}/notes")
    async def post_notes(cook_id: str, request: Request):
        if not can_control(request):
            return reply({"ok": False, "message": "control key required"}, 403)
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > BODY_MAX:
                return reply({"ok": False, "message": f"notes can be at most {debrief.NOTES_MAX:,} characters"}, 413)
        try:
            body = json.loads(raw)
            text = await asyncio.to_thread(save, cook_id, body.get("text") if isinstance(body, dict) else None)
        except FileNotFoundError:
            return reply({"ok": False, "message": f"no cook {cook_id!r}"}, 404)
        except (ValueError, RecursionError) as e:
            return reply({"ok": False, "message": str(e)}, 400)
        except OSError as e:
            return reply({"ok": False, "message": f"notes could not be saved: {e.strerror}"}, 500)
        return reply({"ok": True, "message": "notes saved", "notes": text})

    @app.post("/api/cooks/{cook_id}/crew")
    async def post_crew(cook_id: str, request: Request):
        """Say who was on a finished cook (#221): `{crew: [{name}]}` replaces the list; `[]` clears it."""
        if not can_control(request):
            return reply({"ok": False, "message": "control key required"}, 403)
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > 8192:
                return reply({"ok": False, "message": "that is too much for a crew list"}, 413)
        try:
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError("expected a JSON object")
            crew = await asyncio.to_thread(hub.set_crew, cook_id, body.get("crew"))
        except (ValueError, RecursionError) as e:
            return reply({"ok": False, "message": str(e)}, 409 if type(e).__name__ == "CookBusy" else 400)
        except OSError as e:
            return reply({"ok": False, "message": f"the crew could not be saved: {e.strerror}"}, 500)
        return reply({"ok": True, "message": "crew saved", "crew": [{"name": m.name} for m in crew],
                      "crew_names": await asyncio.to_thread(debrief.crew_names, hub.store)})

    @app.post("/api/cooks/{cook_id}/timed_notes")
    async def post_timed_note(cook_id: str, request: Request):
        return await change_timed(cook_id, request, save_timed, "note saved")

    @app.post("/api/cooks/{cook_id}/timed_notes/delete")
    async def post_timed_note_delete(cook_id: str, request: Request):
        return await change_timed(cook_id, request, delete_timed, "note deleted")
