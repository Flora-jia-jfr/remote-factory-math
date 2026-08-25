"""Tests for MCP plumbing in ClaudeRunner.build_command."""

from __future__ import annotations

import json
from pathlib import Path

from factory.models import AgentRunRequest
from factory.runners.claude import ClaudeRunner


def _request(**kwargs: object) -> AgentRunRequest:
    base: dict[str, object] = {
        "prompt": "system prompt",
        "task": "do the thing",
        "cwd": Path("/tmp"),
    }
    base.update(kwargs)
    return AgentRunRequest(**base)  # type: ignore[arg-type]


class TestBuildCommandMcp:
    def test_no_mcp_by_default(self) -> None:
        cmd, _env, temps = ClaudeRunner().build_command(_request())
        assert "--mcp-config" not in cmd
        assert "--allowedTools" not in cmd
        for path in temps:
            path.unlink(missing_ok=True)

    def test_mcp_config_flag_added(self) -> None:
        req = _request(
            mcp_servers={"search-server": {"command": "run-server", "args": ["search-mcp"]}}
        )
        cmd, _env, temps = ClaudeRunner().build_command(req)
        assert "--mcp-config" in cmd
        assert "--strict-mcp-config" in cmd
        for path in temps:
            path.unlink(missing_ok=True)

    def test_mcp_config_file_contents(self) -> None:
        servers = {"search-server": {"command": "run-server", "args": ["search-mcp"]}}
        req = _request(mcp_servers=servers)
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--mcp-config")
        written = json.loads(Path(cmd[idx + 1]).read_text())
        assert written == {"mcpServers": servers}
        for path in temps:
            path.unlink(missing_ok=True)

    def test_mcp_file_is_returned_for_cleanup(self) -> None:
        req = _request(mcp_servers={"search-server": {"command": "run-server"}})
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--mcp-config")
        assert Path(cmd[idx + 1]) in temps
        for path in temps:
            path.unlink(missing_ok=True)

    def test_allowed_tools_expanded_as_separate_argv(self) -> None:
        req = _request(allowed_tools=["Read", "mcp__search-server__query"])
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--allowedTools")
        assert cmd[idx + 1] == "Read"
        assert cmd[idx + 2] == "mcp__search-server__query"
        for path in temps:
            path.unlink(missing_ok=True)

    def test_disallowed_agent_still_present(self) -> None:
        """MCP plumbing must not disturb the existing Agent lockout."""
        req = _request(mcp_servers={"search-server": {"command": "run-server"}})
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--disallowedTools")
        assert cmd[idx + 1] == "Agent"
        for path in temps:
            path.unlink(missing_ok=True)
