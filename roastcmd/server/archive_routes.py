"""HTTP routes to download one cook or several as a zip and import one (roastcmd/archive.py does the work)."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import IO

from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask

from ..archive import (MAX_BUNDLE_COOKS, MAX_ZIP, MB, ArchiveError, Bundle, TooLarge, bundle_name, export_cook, export_cooks,
                       export_name, import_cook)

EXPORT_BODY_MAX = 256 * 1024   # bytes: room for MAX_BUNDLE_COOKS ids


def _chunks(f: IO[bytes]) -> Iterator[bytes]:
    while block := f.read(MB):
        yield block


def add_archive_routes(app: FastAPI, hub, may_control: Callable[[Request], bool],
                       j: Callable[..., Response]) -> None:
    """`may_control` is the control key check and `j` the JSON response, both from create_app."""

    def fail(e: Exception) -> Response:
        status = (404 if isinstance(e, FileNotFoundError) else 413 if isinstance(e, TooLarge) else
                  400 if isinstance(e, ArchiveError) else 500)
        return j({"ok": False, "message": str(e)}, status)

    def export(cook_id: str, raw: bool, names: bool) -> bytes:
        s = hub.find(cook_id)  # a live cook is copied under its own session's lock
        return export_cook(hub.store, cook_id, raw=raw, with_names=names, lock=s.lock if s is not None else None)

    @app.get("/api/cooks/{cook_id}/export")
    async def get_export(request: Request, cook_id: str):
        if not may_control(request):
            return j({"ok": False, "message": "control key required"}, 403)
        raw = request.query_params.get("raw", "").lower() in ("1", "true", "yes")
        want = request.query_params.get("names", "1").lower()   # ?names=0 leaves the crew out; a word we don't know is not a yes
        if want not in ("1", "true", "yes", "0", "false", "no"):
            return j({"ok": False, "message": "names must be 1 or 0"}, 400)
        names = want in ("1", "true", "yes")
        try:
            data = await asyncio.to_thread(export, cook_id, raw, names)
        except (ArchiveError, OSError) as e:
            return fail(e)
        return Response(data, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{export_name(cook_id)}"', "Cache-Control": "no-store"})

    def export_several(cook_ids: list[str], now: datetime) -> Bundle:
        def lock_for(cook_id: str):
            s = hub.find(cook_id)
            return s.lock if s is not None else None
        return export_cooks(hub.store, cook_ids, now=now, lock_for=lock_for, with_names=False)

    @app.post("/api/cooks/export")
    async def post_export(request: Request):
        """Several cooks for sharing: never the crew's names or the raw radio log, so there is no option to ask for them."""
        if not may_control(request):
            return j({"ok": False, "message": "control key required"}, 403)
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > EXPORT_BODY_MAX:
                return j({"ok": False, "message": f"choose at most {MAX_BUNDLE_COOKS:,} cooks"}, 413)
        try:
            body = json.loads(raw)
            ids = body.get("cook_ids") if isinstance(body, dict) else None
        except (ValueError, RecursionError):
            ids = None
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            return j({"ok": False, "message": "cook_ids must be a list of one or more cook ids"}, 400)
        if len(ids) > MAX_BUNDLE_COOKS:
            return j({"ok": False, "message": f"choose at most {MAX_BUNDLE_COOKS:,} cooks"}, 413)
        now = datetime.now().astimezone()
        try:
            b = await asyncio.to_thread(export_several, ids, now)
        except (ArchiveError, OSError) as e:
            return fail(e)
        # Places in the request's list, not ids: a folder renamed by hand can have a name that a header can't hold.
        skipped = ",".join(str(ids.index(cid)) for cid, _ in b.skipped)
        return StreamingResponse(_chunks(b.file), media_type="application/zip", background=BackgroundTask(b.file.close), headers={
            "Content-Disposition": f'attachment; filename="{bundle_name(now)}"', "Cache-Control": "no-store",
            "X-Roast-Skipped": skipped})

    @app.post("/api/cooks/import")
    async def post_import(request: Request):
        if not may_control(request):
            return j({"ok": False, "message": "control key required"}, 403)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_ZIP:
                return fail(TooLarge(f"the zip is larger than {MAX_ZIP // MB} MB"))
        try:
            done = await asyncio.to_thread(import_cook, hub.store, bytes(body))
        except (ArchiveError, OSError) as e:
            return fail(e)
        return j({"ok": True, "message": done.message, "cook_id": done.cook_id, "original_id": done.original_id})
