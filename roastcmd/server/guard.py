"""Request checks that keep a page on another site from driving the server (docs/SERVER.md, "URLs and the control key").

* Host: DNS rebinding makes a hostile page reach this server under its own name, so only IP addresses, plain
  local names and names the owner lists are served.
* Origin: a browser sends it on a WebSocket and on a cross-site POST; it must name this server.
* A refusal is logged once per name or origin: the page itself can only say that it is reconnecting.
* Two response headers, and a cap on request bodies (`read_json`).
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal")
REFUSED_MAX = 100     # different refused names and origins that are logged, so a stranger cannot fill the log or memory
BODY_MAX = 256 * 1024  # bytes. The biggest real body (a cook with several probes) is a few KB.
# same-origin: nothing goes to another site, so the key in a control URL stays here. Not no-referrer: with it Firefox and
# WebKit send "Origin: null" on a same-origin POST made with mode "same-origin", which `origin_ok` refuses.
HEADERS = ((b"referrer-policy", b"same-origin"), (b"x-content-type-options", b"nosniff"))

FOREIGN_ORIGIN = "Roast Command: this request came from another site, so it was refused."


def hostname_of(host: str) -> str:
    """`Host` header value without the port, lower case, no trailing dot. Brackets stay off an IPv6 address."""
    h = host.strip().lower()
    if h.startswith("["):
        h = h[1:].split("]", 1)[0]
    elif h.count(":") == 1:
        h = h.split(":", 1)[0]
    return h.rstrip(".")


def parse_allowed(*values: str | None) -> list[str]:
    """Names from `--allow-host` and `ROAST_ALLOWED_HOSTS`: comma separated, blanks ignored."""
    return [n for v in values for n in (hostname_of(x) for x in (v or "").split(",")) if n]


def allowed_from_env() -> list[str]:
    return parse_allowed(os.environ.get("ROAST_ALLOWED_HOSTS"))


def host_allowed(host: str | None, extra: list[str] | tuple[str, ...] = ()) -> bool:
    name = hostname_of(host or "")
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    if name == "localhost" or "." not in name or name.endswith(LOCAL_SUFFIXES):
        return True
    for e in extra:
        e = hostname_of(e)
        if e.startswith("*."):
            if name.endswith(e[1:]) and len(name) > len(e) - 1:
                return True
        elif name == e:
            return True
    return False


def origin_ok(origin: str | None, host: str | None) -> bool:
    """No Origin (curl, same-origin GET) passes. One that is there must be this server's own address."""
    if origin is None:
        return True
    return origin != "null" and urlsplit(origin).netloc.lower() == (host or "").strip().lower()


def rejection_text(host: str) -> str:
    return (f"Roast Command does not answer to the name {host!r}. Open it by its IP address or local name, or, "
            "if this is your own address (a reverse proxy, a domain), start the server with "
            f"--allow-host {hostname_of(host)} (or set ROAST_ALLOWED_HOSTS={hostname_of(host)}).\n")


class Guard:
    """ASGI middleware: Host check, Origin check, response headers. HTTP and WebSocket."""

    def __init__(self, app, allow_hosts: list[str] | tuple[str, ...] = ()):
        self.app = app
        self.allow = list(allow_hosts)
        self.refused: set[tuple[str, str]] = set()

    def _log_refusal(self, what: str, value: str, why: str) -> None:
        """One warning per refused name or origin. `value` comes from outside: cut short, and %r keeps it on one line."""
        value = value[:200]
        if (what, value) in self.refused or len(self.refused) >= REFUSED_MAX:
            return
        self.refused.add((what, value))
        log.warning("refused a request %s %r: %s", what, value, why)
        if len(self.refused) == REFUSED_MAX:
            log.warning("%d different names and origins were refused; more are not logged until the server restarts", REFUSED_MAX)

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        h = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = h.get("host")
        status, body, media = 0, b"", b""
        if not host_allowed(host, self.allow):
            status, body, media = 421, rejection_text(host or "").encode(), b"text/plain; charset=utf-8"
            self._log_refusal("for the name", hostname_of(host or ""),
                              "if this is your own address, start the server with --allow-host and that name")
        elif (kind == "websocket" or scope["method"] in ("POST", "PUT", "PATCH", "DELETE")) \
                and not origin_ok(h.get("origin"), host):
            status, media = 403, b"application/json"
            body = json.dumps({"ok": False, "message": FOREIGN_ORIGIN}).encode()
            self._log_refusal("from the origin", (h.get("origin") or "").lower(),
                              "it is not the address the server was asked for. A page on another site was refused, or a proxy "
                              "changes the Host header (docs/SERVER.md, \"What the server refuses\")")
        if status:
            if kind == "websocket":
                await receive()  # the connect message
                return await send({"type": "websocket.close", "code": 1008})
            await send({"type": "http.response.start", "status": status, "headers": [
                (b"content-type", media), (b"content-length", str(len(body)).encode()), *HEADERS]})
            return await send({"type": "http.response.body", "body": body})

        async def send_with_headers(msg):
            if msg["type"] == "http.response.start":
                have = {k.lower() for k, _ in msg.get("headers", [])}
                msg = {**msg, "headers": [*msg.get("headers", []), *(x for x in HEADERS if x[0] not in have)]}
            await send(msg)

        await self.app(scope, receive, send_with_headers if kind == "http" else send)


class BodyTooLarge(Exception):
    pass


async def read_json(request, limit: int = BODY_MAX) -> dict:
    """The JSON object in the body; {} when it is missing or not an object. BodyTooLarge past `limit` bytes."""
    try:
        if int(request.headers.get("content-length") or 0) > limit:
            raise BodyTooLarge
    except ValueError:
        pass
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > limit:
            raise BodyTooLarge
    try:
        b = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return b if isinstance(b, dict) else {}
