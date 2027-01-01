"""Helpers for running the live server unattended on Windows: keep the PC awake, notice a
server that is already running, find an unfinished cook, open the browser."""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import sys
import threading
import time
import socket
import webbrowser
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from ..archive import own_cooks
from ..models import Phase
from ..store import CookStore
from .guard import hostname_of

log = logging.getLogger(__name__)

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2


def _set_execution_state(flags: int) -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    fn = ctypes.windll.kernel32.SetThreadExecutionState
    fn.argtypes, fn.restype = [ctypes.c_uint], ctypes.c_uint
    return fn(flags) != 0


@contextmanager
def keep_awake():
    """Block idle sleep and display-off while active. Yields True if Windows accepted it.

    The request belongs to the calling thread, so hold it on one that lives as long as the
    server does. Windows drops it if the process dies. It does not stop a manual sleep.
    """
    ok = _set_execution_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
    try:
        yield ok
    finally:
        if ok:
            _set_execution_state(ES_CONTINUOUS)


def make_server(app, host: str, port: int):
    """The web server for `create_app`. When it is told to stop, uvicorn first waits for every open response, and only
    then runs the app's own shutdown. Simulations stream for seconds, so they are ended before that wait.

    The app's shutdown ends the radio process, so it runs whatever goes wrong before it. uvicorn alone skips it when one
    connection fails to close (#620) and after a second Ctrl+C (`force_exit`)."""
    import uvicorn

    def close(connection, shutdown) -> None:
        try:
            shutdown()
        except Exception:   # such as a WebSocket that is already closing: the others must still be closed
            log.warning("a connection could not be closed normally, so it was cut off", exc_info=True)
            connection.transport.abort()    # else uvicorn could wait for it with no limit

    class Server(uvicorn.Server):
        async def shutdown(self, sockets=None) -> None:
            try:
                await asyncio.to_thread(app.state.simulations.stop)
                for c in self.server_state.connections:     # uvicorn calls each one's `shutdown`, and catches nothing
                    c.shutdown = partial(close, c, c.shutdown)
                await super().shutdown(sockets)
            finally:
                if not self.lifespan.shutdown_event.is_set():   # set once the app's shutdown has ended
                    await self.lifespan.shutdown()
    return Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))


def serve(app, host: str, port: int) -> None:
    """Run it until it is stopped, as `uvicorn.run` does."""
    server = make_server(app, host, port)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if not server.started:
        raise SystemExit(3)


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def unfinished_cook(store: CookStore, now: datetime | None = None, max_age_h: float = 24) -> str | None:
    """The most recent cook recorded here, if it went in the oven in the last day and never reached `done`."""
    cooks = own_cooks(store)
    if not cooks:
        return None
    try:
        events = store.load(cooks[-1])[3]
    except (OSError, ValueError, KeyError):
        return None
    if not events or any(e.phase == Phase.DONE for e in events):
        return None
    now = now or datetime.now().astimezone()
    return cooks[-1] if now - min(e.t for e in events) <= timedelta(hours=max_age_h) else None


def unfinished_cooks(store: CookStore, now: datetime | None = None, max_age_h: float = 24) -> list[str]:
    """Every cook recorded here that went in the oven in the last day and never reached `done`, oldest first."""
    now = now or datetime.now().astimezone()
    out = []
    for cid in own_cooks(store):
        try:
            # skip reading old cooks: the events of one not written to for a day are older still
            if (store.path(cid) / "events.jsonl").stat().st_mtime < now.timestamp() - max_age_h * 3600:
                continue
            events = store.load(cid)[3]
            if not events and store.bad_events(cid):   # its only event, "in the oven", was cut short (#650): still offer it
                out.append(cid)
                continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if events and not any(e.phase == Phase.DONE for e in events) and \
                now - min(e.t for e in events) <= timedelta(hours=max_age_h):
            out.append(cid)
    return out


def open_when_ready(url: str, port: int, timeout_s: float = 20) -> None:
    def wait() -> None:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            if port_in_use(port):
                webbrowser.open(url)
                return
            time.sleep(0.25)
    threading.Thread(target=wait, daemon=True, name="open-browser").start()


def in_container() -> bool:
    """True inside the project's Docker image (it sets ROAST_IN_CONTAINER) or any Docker container."""
    return bool(os.environ.get("ROAST_IN_CONTAINER")) or Path("/.dockerenv").exists()


def bind_names(bind_host: str) -> list[str]:
    """The name given to `--host`, for the Host check: the printed links use it, so the server must answer to it.

    An address needs no entry (every IP address is allowed), and a wildcard or a list is never taken from here:
    only `--allow-host` and `ROAST_ALLOWED_HOSTS` may allow more than one name."""
    name = hostname_of(bind_host)
    if not name or "*" in name or "," in name:
        return []
    try:
        ipaddress.ip_address(name)
        return []
    except ValueError:
        return [name]


def base_url(bind_host: str, port: int, lan: str, container: bool, public: str = "") -> str:
    """The address printed as the view and control links.

    `public` (ROAST_PUBLIC_URL) wins. Inside a container the LAN address is the container's own on a Docker network,
    which no phone can reach, so print a placeholder to fill in with the host's address instead of a wrong link.
    """
    if public.strip():
        return public.strip().rstrip("/") + "/"
    if container and bind_host in ("0.0.0.0", "::"):
        return f"http://<this machine's address>:{port}/"
    host = lan if bind_host in ("0.0.0.0", "::") else bind_host
    return f"http://{host}:{port}/"
