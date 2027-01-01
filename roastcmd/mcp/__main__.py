"""`python -m roastcmd.mcp [--url http://192.168.1.23:8433]`: started by an AI agent, not by hand (docs/MCP.md).

The agent talks to it over stdin and stdout, so everything meant for people goes to stderr.
"""
from __future__ import annotations

import argparse
import os
import sys

from .api import DEFAULT_URL, Api

MISSING = ("The MCP SDK is not installed for this Python, or it is another version. "
           "Run: python -m pip install -r requirements-mcp.txt")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m roastcmd.mcp",
                                 description="Read-only tools about your cooks for an AI agent (MCP over stdin and stdout). "
                                             "Your agent starts this program: see docs/MCP.md.")
    ap.add_argument("--url", default=os.environ.get("ROAST_URL") or DEFAULT_URL,
                    help=f"the Roast Command server (default {DEFAULT_URL}, or ROAST_URL)")
    a = ap.parse_args(argv)
    try:
        api = Api(a.url)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    if "key=" in a.url:
        print("The control key in the address was dropped: these tools only read.", file=sys.stderr)
    try:
        from .sdk import run
    except ImportError:
        print(MISSING, file=sys.stderr)
        return 1
    try:
        run(api)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
