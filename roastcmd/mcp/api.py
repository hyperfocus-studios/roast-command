"""The Roast Command server, as the tools see it: GET requests that return JSON, and nothing else."""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

DEFAULT_URL = "http://127.0.0.1:8433"
TIMEOUT_S = 60.0                 # a plan or a busy cook can take a while
MAX_BYTES = 64 * 1024 * 1024     # a day of readings is a few MB


class ToolProblem(Exception):
    """Something the agent can tell its user or fix itself, in plain words. Never a traceback."""


# A Windows or network path (folder names may have spaces), a quoted path, a path from / or ~/. It cuts too much rather than
# too little: a path can hold a person's name.
_PATH = re.compile(r"""(?:\b[A-Za-z]:[\\/]+|\\\\+)(?:[^\\/\n:*?"<>|]+[\\/]+)*(?:[^\\/\n:*?"<>|']*?\.\w{1,8}\b|[^\s\\/:*?"<>|']*)
                       |'~?/[^'\n]+'
                       |(?<![\w/.])~?/(?=[\w.])(?:[^/\n:'"]+/)+(?:[^/\n:'"]*?\.\w{1,8}\b|[^\s/:'"]*)""", re.VERBOSE)
_IDS = re.compile(r"""\b([Ii]ds)\b[\s=:#]*['"]?\d\w*['"]?(?:(?:\s*,\s*(?:and\s+)?|\s+(?:and|or)\s+)['"]?\d\w*['"]?)*
                      |\b([Ii]d)\b[\s=:#]*['"]?\d\w*['"]?""", re.VERBOSE)


def app_text(text: Any) -> str:
    """The app's own words, without file paths or radio ids (a new transmitter may be a neighbor's)."""
    text = _PATH.sub("[a file]", str(text or ""))
    return _IDS.sub(lambda m: f"{m[1] or m[2]} [hidden]", text)


def base_url(text: str) -> str:
    """Scheme, host and port only. A pasted control link loses its key here, so it can't be sent or shown."""
    text = text.strip()
    try:
        u = urlsplit(text if "://" in text else f"http://{text}")
        host, port = u.hostname, u.port
    except ValueError:
        host = None
    if not host or u.scheme not in ("http", "https"):
        raise ValueError("the server address must look like http://192.168.1.23:8433")
    host = f"[{host}]" if ":" in host else host
    return f"{u.scheme}://{host}" + (f":{port}" if port else "")


class Api:
    def __init__(self, url: str = DEFAULT_URL, timeout_s: float = TIMEOUT_S):
        self.url, self.timeout_s = base_url(url), timeout_s
        self._opener = build_opener(ProxyHandler({}))   # the server is on this machine or this network, not behind a proxy

    def get(self, *path: str, **query: Any) -> dict[str, Any]:
        """GET /api/<path>. ToolProblem when there is no usable answer."""
        for p in path:   # a cook id comes from the agent: it must stay one part of the path
            if not p or p.strip(".") == "" or "/" in p or "\\" in p:
                raise ToolProblem(f"{p!r} is not a cook id. list_cooks has the ids.")
        url = f"{self.url}/api/" + "/".join(quote(p, safe="") for p in path)
        query = {k: v for k, v in query.items() if v is not None}
        if query:
            url += "?" + urlencode(query)
        try:
            with self._opener.open(Request(url, method="GET"), timeout=self.timeout_s) as r:
                raw = r.read(MAX_BYTES + 1)
        except HTTPError as e:
            with e:
                raise ToolProblem(self._refusal(e.code, e.read(10_000))) from None
        except TimeoutError:
            raise ToolProblem(f"Roast Command at {self.url} did not answer within {self.timeout_s:.0f} s. Try again.") from None
        except (URLError, OSError) as e:
            if isinstance(getattr(e, "reason", None), TimeoutError):
                raise ToolProblem(f"Roast Command at {self.url} did not answer within {self.timeout_s:.0f} s. Try again.") from None
            raise ToolProblem(f"Roast Command does not answer at {self.url}. Start it, or check the address given to "
                              "`python -m roastcmd.mcp` (--url or ROAST_URL).") from None
        except Exception:   # not HTTP at all, e.g. another program on that port
            raise ToolProblem(self._stranger()) from None
        if len(raw) > MAX_BYTES:
            raise ToolProblem("The answer from Roast Command is too large to read.")
        try:
            out = json.loads(raw)
        except ValueError:
            out = None
        if not isinstance(out, dict):
            raise ToolProblem(self._stranger())
        return out

    def _stranger(self) -> str:
        return f"Something answers at {self.url}, but it is not Roast Command. Check the address."

    def _refusal(self, code: int, raw: bytes) -> str:
        if code == 421:   # guard.py
            return (f"Roast Command does not answer to the name in {self.url}. Use its IP address, or start the server "
                    "with --allow-host and that name.")
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        message = body.get("message") if isinstance(body, dict) else None
        if isinstance(message, str) and message:
            return app_text(message)
        if code == 404:
            return "This Roast Command server does not have that. It may be an older version: update it."
        return f"Roast Command answered with an error ({code}). The server's window has the details."
