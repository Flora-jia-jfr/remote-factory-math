"""Tests for MCP tool-name parsing and server selection."""

from __future__ import annotations

from factory.mcp_config import select_servers, split_tool_names


class TestSplitToolNames:
    def test_empty(self) -> None:
        assert split_tool_names([]) == (set(), [])

    def test_builtin_tools_pass_through(self) -> None:
        servers, allowed = split_tool_names(["Read", "Bash"])
        assert servers == set()
        assert allowed == ["Read", "Bash"]

    def test_mcp_tool_yields_server_name(self) -> None:
        servers, allowed = split_tool_names(["mcp__search-server__query"])
        assert servers == {"search-server"}
        assert allowed == ["mcp__search-server__query"]

    def test_multiple_tools_one_server_dedupes(self) -> None:
        servers, _ = split_tool_names(
            ["mcp__search-server__query", "mcp__search-server__index"]
        )
        assert servers == {"search-server"}

    def test_mixed_builtin_and_mcp(self) -> None:
        servers, allowed = split_tool_names(
            ["Read", "mcp__search-server__query", "mcp__other__thing"]
        )
        assert servers == {"search-server", "other"}
        assert allowed == ["Read", "mcp__search-server__query", "mcp__other__thing"]

    def test_malformed_mcp_name_treated_as_builtin(self) -> None:
        """`mcp__` with no server segment is not a valid MCP tool name."""
        servers, allowed = split_tool_names(["mcp__"])
        assert servers == set()
        assert allowed == ["mcp__"]


class TestSelectServers:
    def test_selects_only_requested(self) -> None:
        available = {"search-server": {"command": "uvx"}, "unused": {"command": "x"}}
        got = select_servers(["mcp__search-server__query"], available)
        assert got == {"search-server": {"command": "uvx"}}

    def test_missing_server_is_ignored(self) -> None:
        got = select_servers(["mcp__absent__tool"], {"search-server": {"command": "uvx"}})
        assert got == {}

    def test_no_mcp_tools_yields_empty(self) -> None:
        got = select_servers(["Read"], {"search-server": {"command": "uvx"}})
        assert got == {}
