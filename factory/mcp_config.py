"""MCP tool-name parsing — map Claude Code tool names to the servers they need.

Claude Code names MCP tools `mcp__<server>__<tool>`. Anything without that
shape is a built-in tool and is passed through untouched.

This module is deliberately I/O-free so the mapping can be unit-tested without
a filesystem or a running MCP server.

Where the enforcement actually is
---------------------------------

A node's `tools` list is NOT a capability restriction, and reading it as one is
the mistake this note exists to prevent.

`--allowedTools` is a permission ALLOW-LIST: it pre-approves tool calls so they
run without prompting. It does not remove anything. And the factory passes
`--dangerously-skip-permissions` anyway (`factory/runners/claude.py`), which
approves everything regardless — so on the current invocation path
`--allowedTools` changes nothing at all about what an agent can do. An agent
whose `tools` lists only `Read` still has `Bash`, `Edit` and `Write`.

What `tools` DOES enforce is which MCP *servers* get mounted. `select_servers`
narrows the `--mcp-config` table to the servers the node named, and the runner
passes `--strict-mcp-config`, so a server nobody asked for is not reachable —
including the ones in the user's global MCP config. That is a real boundary,
and it is server-granular, not tool-granular: naming one tool from a server
mounts the whole server.

So: `tools` is (a) an enforced choice of MCP servers and (b) a declaration of
intent about everything else, reinforced only by the agent's prompt. Nodes are
written listing the tools they mean to use because the workflow graph is meant
to read as an honest description of the pipeline — not because the runtime will
hold an agent to it.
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
