"""Tests for AgentNode.tools → MCP server selection in the executor."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from factory.workflow.executor import WorkflowExecutor
from factory.workflow.primitives import AgentNode, AgentRole, Workflow


def _wf(tools: list[str]) -> Workflow:
    return Workflow(
        name="t",
        nodes={
            "a": AgentNode(id="a", role=AgentRole.BUILDER, prompt_template="go", tools=tools),
        },
        edges=[],
        start_node="a",
    )


class TestLoadMcpServers:
    def test_missing_file_yields_empty(self, tmp_project: Path) -> None:
        ex = WorkflowExecutor(_wf([]), tmp_project)
        assert ex._load_mcp_servers() == {}

    def test_malformed_json_yields_empty(self, tmp_project: Path) -> None:
        path = tmp_project / ".factory" / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json")
        ex = WorkflowExecutor(_wf([]), tmp_project)
        assert ex._load_mcp_servers() == {}

    @pytest.mark.parametrize("body", ["[]", "42", '"x"', "null", "true"])
    def test_valid_but_non_object_json_yields_empty(
        self, tmp_project: Path, body: str
    ) -> None:
        """These parse fine and then have no `.get`.

        The AttributeError landed OUTSIDE the try/except, so it propagated out
        of a function whose docstring promises absent-or-malformed degrades to
        "no MCP tools". `isinstance` on `servers` guards the wrong variable.
        """
        path = tmp_project / ".factory" / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        ex = WorkflowExecutor(_wf([]), tmp_project)
        assert ex._load_mcp_servers() == {}

    def test_reads_mcp_servers_key(self, tmp_project: Path) -> None:
        path = tmp_project / ".factory" / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"mcpServers": {"search-server": {"command": "run-server"}}}))
        ex = WorkflowExecutor(_wf([]), tmp_project)
        assert ex._load_mcp_servers() == {"search-server": {"command": "run-server"}}


class TestAgentNodeToolsArePassed:
    async def test_tools_reach_invoke_agent(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = tmp_project / ".factory" / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "search-server": {"command": "run-server"},
                        "other": {"command": "x"},
                    }
                }
            )
        )
        captured: dict[str, Any] = {}

        async def fake_invoke(role: str, task: str, project: Path, **kw: Any) -> tuple[str, int]:
            captured.update(kw)
            return "ok", 0

        monkeypatch.setattr("factory.agents.runner.invoke_agent", fake_invoke)

        node = AgentNode(
            id="a",
            role=AgentRole.BUILDER,
            prompt_template="go",
            tools=["Read", "mcp__search-server__query"],
        )
        ex = WorkflowExecutor(_wf(node.tools), tmp_project)
        await ex._run_agent(node)

        assert captured["allowed_tools"] == ["Read", "mcp__search-server__query"]
        assert captured["mcp_servers"] == {"search-server": {"command": "run-server"}}

    async def test_empty_tools_passes_nothing(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, Any] = {}

        async def fake_invoke(role: str, task: str, project: Path, **kw: Any) -> tuple[str, int]:
            captured.update(kw)
            return "ok", 0

        monkeypatch.setattr("factory.agents.runner.invoke_agent", fake_invoke)

        node = AgentNode(id="a", role=AgentRole.BUILDER, prompt_template="go")
        ex = WorkflowExecutor(_wf([]), tmp_project)
        await ex._run_agent(node)

        assert captured["allowed_tools"] == []
        assert captured["mcp_servers"] == {}
