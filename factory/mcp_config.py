"""MCP tool-name parsing — map Claude Code tool names to the servers they need.

Claude Code names MCP tools `mcp__<server>__<tool>`. Anything without that
shape is a built-in tool and is passed through untouched.

This module is deliberately I/O-free so the mapping can be unit-tested without
a filesystem or a running MCP server.
"""

from __future__ import annotations

from typing import Any

_MCP_PREFIX = "mcp__"


def split_tool_names(tools: list[str]) -> tuple[set[str], list[str]]:
    """Split tool names into (required MCP server names, allow-list to pass through).

    The allow-list is returned verbatim and in order — Claude Code's
    ``--allowedTools`` takes both built-in and MCP tool names.
    """
    servers: set[str] = set()
    for name in tools:
        if not name.startswith(_MCP_PREFIX):
            continue
        remainder = name[len(_MCP_PREFIX) :]
        server, sep, _tool = remainder.partition("__")
        if not sep or not server:
            continue
        servers.add(server)
    return servers, list(tools)


def select_servers(
    tools: list[str],
    available: dict[str, Any],
) -> dict[str, Any]:
    """Pick the subset of *available* MCP servers that *tools* actually needs.

    A requested server that is not in *available* is ignored rather than raised:
    a workflow may name tools the current project has not provisioned, and that
    should degrade to "the agent does not get that tool", not a crash.
    """
    required, _ = split_tool_names(tools)
    return {name: cfg for name, cfg in available.items() if name in required}
