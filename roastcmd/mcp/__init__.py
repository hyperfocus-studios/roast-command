"""Read-only tools for an AI agent (MCP, #378): `python -m roastcmd.mcp`. How to connect one: docs/MCP.md.

* `tools.py`: what each tool answers. Plain functions, no MCP SDK needed.
* `api.py`: the HTTP side. It can only send GET requests, and never a control key.
* `helptext.py`: the search over the FAQ and the setup docs.
* `sdk.py`: the only module that imports the MCP SDK (`requirements-mcp.txt`).

This package is `roastcmd.mcp`; the SDK is the top-level `mcp`. Do not run a file in here as a script or put the
`roastcmd` folder itself on the path: `import mcp` would then find this package instead of the SDK.
"""
