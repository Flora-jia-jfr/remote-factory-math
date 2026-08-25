"""Tests for the math-prove contributed workflow."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path

import pytest

from factory.models import ProjectState
from factory.workflow.contributed.math_prove import meta, workflow
from factory.workflow.definitions import register_all
from factory.workflow.executor import WorkflowExecutor
from factory.workflow.primitives import (
    AgentNode,
    AgentRole,
    FnNode,
    GateNode,
    VerdictType,
    Workflow,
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


# ── Behavioral: is RELOOP actually reachable? ──────────────────────
#
# `factory lean verify` exits 1 on a rejected proof, and WorkflowExecutor
# ._run_shell raises RuntimeError on ANY non-zero exit — a naked invocation
# of the CLI as the gate command would halt on the very first rejected
# proof, never reaching _parse_fn_verdict, and RELOOP would be unreachable
# even though it exists as a graph edge. These tests stub `factory` on PATH
# and drive the *real* command string through the *real* production parsing
# path (WorkflowExecutor._evaluate_gate / ._run_fn), not a hand reimplementation
# of it, so a regression in either the shell wrapper or the executor's
# parsing would be caught here.


def _install_stub_factory(
    bin_dir: Path, stdout: str, exit_code: int, *, counter_file: Path | None = None,
) -> None:
    """A fake `factory` on PATH that always answers `lean verify` the same way.

    Uses a quoted heredoc so the JSON payload's own double quotes need no
    shell escaping, and (optionally) appends one byte to *counter_file* per
    invocation so a test can prove the real binary was called N times.
    """
    lines = ["#!/bin/sh"]
    if counter_file is not None:
        lines.append(f"printf x >> {shlex.quote(str(counter_file))}")
    lines.append("cat <<'STUB_EOF'")
    lines.append(stdout)
    lines.append("STUB_EOF")
    lines.append(f"exit {exit_code}")
    stub = bin_dir / "factory"
    stub.write_text("\n".join(lines) + "\n")
    stub.chmod(0o755)


def _gate_node(wf: Workflow) -> GateNode:
    """Narrow `wf.nodes["gate_verify"]` from the NodeType union to GateNode."""
    node = wf.nodes["gate_verify"]
    assert isinstance(node, GateNode)
    return node


def _gate_command(wf: Workflow) -> str:
    node = _gate_node(wf)
    assert node.evaluator_command is not None
    return node.evaluator_command


_PASS_JSON = json.dumps(
    {
        "passed": True,
        "declaration": "factory_target",
        "axioms": [],
        "violations": [],
        "checked_type": False,
    }
)

_REJECT_JSON = json.dumps(
    {
        "passed": False,
        "declaration": "factory_target",
        "axioms": ["propext"],
        "violations": [
            "non-whitelisted axiom 'sorryAx'",
            "declaration 'factory_target' uses forbidden modifier 'unsafe'",
        ],
        "checked_type": False,
    }
)


class TestMathProveGateCommandBehavior:
    """Runs the composed evaluator_command as a raw subprocess (the same way
    WorkflowExecutor._run_shell does) and checks exit code + first stdout line
    directly, per the three outcomes _parse_fn_verdict distinguishes."""

    def _run(self, tmp_path: Path, stdout: str, exit_code: int) -> subprocess.CompletedProcess[str]:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        _install_stub_factory(bin_dir, stdout, exit_code)
        cmd = _gate_command(workflow()).replace(
            "{project_path}", shlex.quote(str(tmp_path)),
        )
        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
        return subprocess.run(
            cmd, shell=True, cwd=tmp_path, env=env,
            capture_output=True, text=True, timeout=15,
        )

    def test_pass_exits_zero_with_pass_prefix(self, tmp_path: Path) -> None:
        result = self._run(tmp_path, _PASS_JSON, 0)
        assert result.returncode == 0
        assert result.stdout.splitlines()[0] == "pass: proof verified"

    def test_rejected_proof_exits_zero_with_reloop_prefix(self, tmp_path: Path) -> None:
        result = self._run(tmp_path, _REJECT_JSON, 1)
        assert result.returncode == 0
        first_line = result.stdout.splitlines()[0]
        assert first_line.startswith("reloop: ")
        assert "sorryAx" in first_line

    def test_could_not_run_exits_zero_with_fail_prefix(self, tmp_path: Path) -> None:
        # Empty stdout + a stderr message is what an uncaught SystemExit
        # ("no Lake project found") or the CLI's generic `Error: ...` handler
        # both produce — verify never reached a verdict.
        result = self._run(tmp_path, "", 1)
        assert result.returncode == 0
        assert result.stdout.splitlines()[0].startswith("fail: ")

    def test_gate_writes_canonical_verdict_json(self, tmp_path: Path) -> None:
        self._run(tmp_path, _PASS_JSON, 0)
        verdict_path = tmp_path / ".factory/archive/experiments/math-prove-verdict.json"
        assert verdict_path.is_file()
        assert json.loads(verdict_path.read_text()) == json.loads(_PASS_JSON)


class TestMathProveGateProducesRealVerdict:
    """Same stubbing, but driven through WorkflowExecutor._evaluate_gate
    itself — the actual code path `factory workflow run` uses. A RELOOP
    Verdict can only come out of _parse_fn_verdict, which can only be
    reached if _run_shell did NOT raise on the command's exit code, so this
    is a strictly stronger check than "the command exits 0 and prints the
    right prefix": it proves the whole chain, including edge resolution via
    _next_conditional to the real RELOOP-target node in this graph."""

    def _verdict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stdout: str, exit_code: int,
    ) -> tuple[Workflow, WorkflowExecutor]:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        _install_stub_factory(bin_dir, stdout, exit_code)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
        wf = workflow()
        executor = WorkflowExecutor(wf, tmp_path)
        return wf, executor

    async def test_rejected_proof_reloops_to_prover_with_feedback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        wf, executor = self._verdict(tmp_path, monkeypatch, _REJECT_JSON, 1)
        verdict = await executor._evaluate_gate(_gate_node(wf))
        assert verdict.type == VerdictType.RELOOP
        assert verdict.target == "prover"
        assert verdict.feedback is not None
        assert "sorryAx" in verdict.feedback

    async def test_passing_proof_proceeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        wf, executor = self._verdict(tmp_path, monkeypatch, _PASS_JSON, 0)
        verdict = await executor._evaluate_gate(_gate_node(wf))
        assert verdict.type == VerdictType.PROCEED

    async def test_could_not_run_halts_not_reloops(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        wf, executor = self._verdict(tmp_path, monkeypatch, "", 1)
        verdict = await executor._evaluate_gate(_gate_node(wf))
        assert verdict.type == VerdictType.HALT


class TestMathProveArchiveReusesGateOutput:
    """archive must not re-run `factory lean verify` — gate_verify already
    paid for a `lake build` plus 2-3 Lean invocations moments earlier."""

    async def test_archive_does_not_reinvoke_verify(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        counter_file = tmp_path / "calls"
        _install_stub_factory(bin_dir, _PASS_JSON, 0, counter_file=counter_file)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

        wf = workflow()
        executor = WorkflowExecutor(wf, tmp_path)

        verdict = await executor._evaluate_gate(_gate_node(wf))
        assert verdict.type == VerdictType.PROCEED

        archive_output = await executor._run_node(wf.nodes["archive"])
        assert "archived" in archive_output.lower()

        # The stub was invoked exactly once — by gate_verify. archive read the
        # file gate_verify already wrote instead of calling `factory` again.
        assert counter_file.read_text() == "x"


class TestMathProveExecutionReachesArchive:
    """Regression test for a Critical bug introduced and then reverted in this
    file's history: gate_verify.writes and archive.reads were briefly declared
    to model "archive consumes the verdict JSON gate_verify wrote" — which
    passes validate_graph()'s purely-static check — but
    WorkflowExecutor._execute_gate (executor.py) never merges a GateNode's
    `.writes` into `completed_files` on ANY branch (PROCEED, RELOOP, or HALT),
    unlike every other node type. No GateNode anywhere in this codebase has
    ever set `.writes`, for that reason. With archive.reads declared,
    _wait_for_reads would find that dependency permanently missing and block
    for its full 60s timeout before halting — turning every successful proof
    run into a silent timeout, with the verdict already sitting correctly on
    disk the whole time.

    This drives the real dispatch entry point, _execute_from — the same
    method WorkflowExecutor.execute() calls internally — starting at
    gate_verify, so it actually passes through _wait_for_reads for both
    gate_verify and archive, unlike TestMathProveArchiveReusesGateOutput
    above (which calls _evaluate_gate/_run_node directly and would not have
    caught this).

    This test FAILS if gate_verify.writes / archive.reads are reinstated:
    archive.reads would then be non-empty and permanently unsatisfied (nothing
    ever adds that path to completed_files), so _execute_from("archive") would
    time out after 60s and halt — flipping `result.halted` to True and leaving
    "archive" out of `result.node_outputs`. Confirmed by code inspection of
    _wait_for_reads's loop condition (node.reads - self.completed_files) and
    by running _wait_for_reads standalone with asyncio.sleep patched to a
    no-op, which still hits the timeout branch and sets `result.halted = True`
    — see the fix report for that run's output. The full 60s path is
    intentionally not reproduced in this suite; asserting the fixed,
    non-halted behavior is what a passing run of this test means."""

    async def test_passing_gate_reaches_archive_without_halting(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        _install_stub_factory(bin_dir, _PASS_JSON, 0)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

        wf = workflow()
        executor = WorkflowExecutor(wf, tmp_path)
        # Seed completed_files as if librarian and prover already ran, so
        # gate_verify's own (unrelated) reads dependency is satisfied and this
        # test can isolate the gate_verify -> archive transition without also
        # stubbing the agent-backed nodes upstream of it.
        executor.completed_files |= {
            ".factory/reviews/librarian-latest.md",
            "lean/FactoryMath/Target.lean",
        }

        await executor._execute_from("gate_verify")

        assert executor.result.halted is False, executor.result.halt_reason
        assert "archive" in executor.result.node_outputs
        assert executor.result.nodes_executed == 2  # gate_verify, then archive
