"""Tests for the math-prove contributed workflow."""

from __future__ import annotations

from factory.models import ProjectState
from factory.workflow.contributed.math_prove import meta, workflow
from factory.workflow.definitions import register_all
from factory.workflow.primitives import (
    AgentNode,
    AgentRole,
    FnNode,
    GateNode,
    VerdictType,
)


class TestMathProveWorkflow:
    def test_workflow_name(self) -> None:
        assert workflow().name == "math-prove"

    def test_node_count(self) -> None:
        wf = workflow()
        assert set(wf.nodes.keys()) == {"librarian", "prover", "gate_verify", "archive"}

    def test_start_node(self) -> None:
        assert workflow().start_node == "librarian"

    def test_graph_validates(self) -> None:
        issues = workflow().validate_graph()
        assert issues == [], f"validation issues: {issues}"

    def test_librarian_is_agent_with_search_tools(self) -> None:
        node = workflow().nodes["librarian"]
        assert isinstance(node, AgentNode)
        assert node.role == AgentRole.LIBRARIAN
        assert "mcp__lean-lsp__lean_leansearch" in node.tools

    def test_prover_is_agent_with_lean_tools(self) -> None:
        node = workflow().nodes["prover"]
        assert isinstance(node, AgentNode)
        assert node.role == AgentRole.PROVER
        assert "mcp__lean-lsp__lean_goal" in node.tools
        assert "mcp__lean-lsp__lean_diagnostic_messages" in node.tools

    def test_gate_is_deterministic_not_agent(self) -> None:
        """The trust root must be an fn gate. An agent gate would let the
        prover grade its own homework."""
        node = workflow().nodes["gate_verify"]
        assert isinstance(node, GateNode)
        assert node.evaluator_type == "fn"
        assert node.evaluator_role is None
        assert "factory lean verify" in (node.evaluator_command or "")

    def test_archive_is_fn(self) -> None:
        assert isinstance(workflow().nodes["archive"], FnNode)


class TestMathProveEdges:
    def test_edge_count(self) -> None:
        assert len(workflow().edges) == 4

    def test_reloop_edge_targets_prover(self) -> None:
        wf = workflow()
        reloop = [e for e in wf.edges if e.condition == VerdictType.RELOOP]
        assert len(reloop) == 1
        assert reloop[0].source == "gate_verify"
        assert reloop[0].target == "prover"

    def test_proceed_edge_reaches_archive(self) -> None:
        wf = workflow()
        proceed = [
            e for e in wf.edges
            if e.source == "gate_verify" and e.condition == VerdictType.PROCEED
        ]
        assert len(proceed) == 1
        assert proceed[0].target == "archive"

    def test_prover_max_iterations_is_bounded(self) -> None:
        node = workflow().nodes["prover"]
        assert isinstance(node, AgentNode)
        assert node.max_iterations <= 3


class TestMathProveTerminal:
    def test_is_terminal(self) -> None:
        assert workflow().terminal is True


class TestMathProveTrigger:
    def test_triggers_on_math_prove_mode(self) -> None:
        wf = workflow()
        assert wf.trigger is not None
        assert wf.trigger(ProjectState.HAS_FACTORY, {"mode": "math-prove"}) is True

    def test_rejects_other_modes(self) -> None:
        wf = workflow()
        assert wf.trigger is not None
        assert wf.trigger(ProjectState.HAS_FACTORY, {"mode": "improve"}) is False


class TestMathProveRegistration:
    def test_registered(self) -> None:
        assert "math-prove" in register_all()

    def test_registered_graph_validates(self) -> None:
        assert register_all()["math-prove"].validate_graph() == []


class TestMathProveMeta:
    def test_meta_has_required_keys(self) -> None:
        assert meta["name"] == "math-prove"
        assert meta["description"]
