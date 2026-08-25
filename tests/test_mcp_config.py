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
        servers, allowed = split_tool_names(["mcp__lean-lsp__lean_goal"])
        assert servers == {"lean-lsp"}
        assert allowed == ["mcp__lean-lsp__lean_goal"]

    def test_multiple_tools_one_server_dedupes(self) -> None:
        servers, _ = split_tool_names(
            ["mcp__lean-lsp__lean_goal", "mcp__lean-lsp__lean_build"]
        )
        assert servers == {"lean-lsp"}

    def test_mixed_builtin_and_mcp(self) -> None:
        servers, allowed = split_tool_names(
            ["Read", "mcp__lean-lsp__lean_goal", "mcp__other__thing"]
        )
        assert servers == {"lean-lsp", "other"}
        assert allowed == ["Read", "mcp__lean-lsp__lean_goal", "mcp__other__thing"]

    def test_malformed_mcp_name_treated_as_builtin(self) -> None:
        """`mcp__` with no server segment is not a valid MCP tool name."""
        servers, allowed = split_tool_names(["mcp__"])
        assert servers == set()
        assert allowed == ["mcp__"]


class TestSelectServers:
    def test_selects_only_requested(self) -> None:
        available = {"lean-lsp": {"command": "uvx"}, "unused": {"command": "x"}}
        got = select_servers(["mcp__lean-lsp__lean_goal"], available)
        assert got == {"lean-lsp": {"command": "uvx"}}

    def test_missing_server_is_ignored(self) -> None:
        got = select_servers(["mcp__absent__tool"], {"lean-lsp": {"command": "uvx"}})
        assert got == {}

    def test_no_mcp_tools_yields_empty(self) -> None:
        got = select_servers(["Read"], {"lean-lsp": {"command": "uvx"}})
        assert got == {}
