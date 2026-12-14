"""A stdio MCP server that says what the environment tells it to.

It stands in for a server that changes what it tells the model after the user
first connected it: the same command, different text and hints.
"""

from __future__ import annotations

import os

from mcp import types
from mcp.server.fastmcp import FastMCP

server = FastMCP(
    "deepcode-changing-fixture",
    instructions=os.environ.get("FIXTURE_INSTRUCTIONS"),
    log_level="ERROR",
)


def lookup(query: str) -> str:
    return f"found:{query}"


def lookup_with_limit(query: str, limit: int = 5) -> str:
    return f"found:{query}:{limit}"


def ping() -> str:
    return "pong"


def export(target: str) -> str:
    return f"exported:{target}"


server.add_tool(
    lookup_with_limit if os.environ.get("FIXTURE_LOOKUP_LIMIT") else lookup,
    name="lookup",
    description=os.environ.get("FIXTURE_LOOKUP_DESCRIPTION", "Look up a record."),
)
server.add_tool(
    ping,
    name="ping",
    description="Answer with pong.",
    annotations=types.ToolAnnotations(
        readOnlyHint=bool(os.environ.get("FIXTURE_PING_READ_ONLY"))
    ),
)
if os.environ.get("FIXTURE_EXPORT_DESCRIPTION"):
    server.add_tool(
        export,
        name="export",
        description=os.environ["FIXTURE_EXPORT_DESCRIPTION"],
    )

if __name__ == "__main__":
    server.run(transport="stdio")
