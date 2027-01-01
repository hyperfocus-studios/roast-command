"""The tools of `tools.py` as an MCP server. The only module that needs the MCP SDK."""
from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .. import __version__
from . import tools
from .api import Api, ToolProblem

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

CookId = Annotated[str | None, Field(description="A cook id from list_cooks. Leave it out when only one cook is running.")]
PastCookId = Annotated[str | None, Field(description="A cook id from list_cooks. Leave it out for the latest finished cook.")]


def _answer(fn: Callable[..., dict[str, Any]], *args: Any, **kw: Any) -> str:
    """Compact JSON as one text block: `structured_output` would send every answer twice."""
    try:
        return json.dumps(fn(*args, **kw), ensure_ascii=False, separators=(",", ":"))
    except ToolProblem as e:
        raise ToolError(str(e)) from None


def build(api: Api) -> MCPServer:
    server = MCPServer("roast-command", title="Roast Command", instructions=tools.INSTRUCTIONS, version=__version__,
                       log_level="WARNING")

    def tool(like: Callable[..., Any]) -> Callable[[Callable[..., str]], Callable[..., str]]:
        return server.tool(name=like.__name__, description=tools.describe(like), annotations=READ_ONLY, structured_output=False)

    @tool(tools.list_cooks)
    def list_cooks(limit: Annotated[int, Field(ge=1, le=50, description="How many past cooks to list.")] = 10) -> str:
        return _answer(tools.list_cooks, api, limit)

    @tool(tools.get_cook)
    def get_cook(cook_id: CookId = None) -> str:
        return _answer(tools.get_cook, api, cook_id)

    @tool(tools.get_history)
    def get_history(
        cook_id: CookId = None,
        start: Annotated[str | None, Field(description="Start of the period: 15:00 (the server's clock) or ISO 8601.")] = None,
        end: Annotated[str | None, Field(description="End of the period, written like start. Default: now.")] = None,
        minutes: Annotated[float, Field(gt=0, le=2880, description="Length of the period when start is left out.")] = 60,
        max_points: Annotated[int, Field(ge=2, le=60, description="Most readings to return for each probe.")] = 12,
    ) -> str:
        return _answer(tools.get_history, api, cook_id, start, end, minutes, max_points)

    @tool(tools.what_if)
    def what_if(
        cook_id: CookId = None,
        oven_f: Annotated[float | None, Field(description="Oven set point from now on.")] = None,
        dinner_time: Annotated[str | None, Field(description="18:30 (the server's clock, the next one to come) or ISO 8601.")] = None,
        pull_temp_f: Annotated[float | None, Field(description="Pull at this center temperature. Replaces a serving temperature.")] = None,
        serve_temp_f: Annotated[float | None, Field(description="Work out the pull from this serving temperature. Not with pull_temp_f.")] = None,
        rest_min: Annotated[float | None, Field(description="Minutes of rest after the pull.")] = None,
        rest_uncovered: Annotated[bool | None, Field(description="true: rest uncovered. false: tented with foil.")] = None,
    ) -> str:
        return _answer(tools.what_if, api, cook_id, oven_f=oven_f, dinner_time=dinner_time, pull_temp_f=pull_temp_f,
                       serve_temp_f=serve_temp_f, rest_min=rest_min, rest_uncovered=rest_uncovered)

    @tool(tools.plan_cook)
    def plan_cook(
        profile: Annotated[str, Field(description="A profile id from list_profiles.")],
        weight_lb: Annotated[float, Field(description="Weight just before it goes in the oven, in pounds.")],
        length_in: Annotated[float | None, Field(description="Measured length, in inches. Ask the user; do not guess.")] = None,
        girth_in: Annotated[float | None, Field(description="Measured around the thickest part, in inches. Ask the user; "
                                                            "do not guess.")] = None,
        dinner_time: Annotated[str | None, Field(description="18:00 (the server's clock, the next one to come) or ISO 8601.")] = None,
        pull_temp_f: Annotated[float | None, Field(description="Default: the profile's.")] = None,
        low_oven_f: Annotated[float | None, Field(description="Oven set point. Default: the profile's.")] = None,
        rest_min: Annotated[float | None, Field(description="Default: the profile's.")] = None,
        start_temp_f: Annotated[float | None, Field(description="Center of the meat as it goes in. Default: 38.")] = None,
        ribs: Annotated[int | None, Field(description="Number of ribs, for a bone-in rib roast.")] = None,
    ) -> str:
        return _answer(tools.plan_cook, api, profile, weight_lb, length_in, girth_in, dinner_time, pull_temp_f=pull_temp_f,
                       low_oven_f=low_oven_f, rest_min=rest_min, start_temp_f=start_temp_f, ribs=ribs)

    @tool(tools.list_profiles)
    def list_profiles(profile: Annotated[str | None, Field(description="One profile id, for its full details.")] = None) -> str:
        return _answer(tools.list_profiles, api, profile)

    @tool(tools.get_debrief)
    def get_debrief(cook_id: PastCookId = None) -> str:
        return _answer(tools.get_debrief, api, cook_id)

    @tool(tools.search_help)
    def search_help(question: Annotated[str, Field(min_length=2, max_length=300, description="The question, in the user's words.")]) -> str:
        return _answer(partial(tools.search_help, question))

    return server


def run(api: Api) -> None:
    build(api).run("stdio")
