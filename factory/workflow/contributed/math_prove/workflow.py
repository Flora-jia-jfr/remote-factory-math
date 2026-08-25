"""math-prove — single-theorem Lean proving pipeline.

4 nodes: librarian → prover → gate_verify → archive, with RELOOP from the gate
back to the prover (max 3 iterations).

The gate is an FnNode calling `factory lean verify`, NOT an agent. That is the
whole point: the prover must not be able to grade its own proof. See
docs/superpowers/specs/2026-08-25-math-factory-design.md §4.3.
"""

from typing import Any

from factory.models import ProjectState
from factory.workflow.primitives import (
    AgentNode,
    AgentRole,
    Edge,
    FnNode,
    GateNode,
    VerdictType,
    Workflow,
)

meta = {
    "name": "math-prove",
    "description": (
        "Single-theorem Lean 4 proving pipeline — prior-art and premise search, "
        "then proof search, then a deterministic verification gate that rejects "
        "sorry, native_decide, non-whitelisted axioms, and type mismatch."
    ),
}

_LEAN_SEARCH_TOOLS = [
    "mcp__lean-lsp__lean_leansearch",
    "mcp__lean-lsp__lean_loogle",
    "mcp__lean-lsp__lean_local_search",
    "mcp__lean-lsp__lean_hammer_premise",
    "WebSearch",
    "Read",
]

_LEAN_PROVE_TOOLS = [
    "mcp__lean-lsp__lean_goal",
    "mcp__lean-lsp__lean_diagnostic_messages",
    "mcp__lean-lsp__lean_multi_attempt",
    "mcp__lean-lsp__lean_run_code",
    "mcp__lean-lsp__lean_hammer_premise",
    "mcp__lean-lsp__lean_build",
    "Read",
    "Edit",
    "Bash",
]


def _trigger(state: ProjectState, context: dict[str, Any]) -> bool:
    return context.get("mode") == "math-prove"


def workflow() -> Workflow:
    """Build the math-prove workflow."""
    nodes: dict[str, Any] = {}

    nodes["librarian"] = AgentNode(
        id="librarian",
        role=AgentRole.LIBRARIAN,
        prompt_template=(
            "目标定理在 {project_path}/lean/FactoryMath/Target.lean。\n"
            "1. 先验工作检索：这个结论是否已经被证明过？列出你跑过的具体查询。\n"
            "2. Mathlib 前提检索：列出可能用得上的已有引理及其类型签名。\n"
            "把结论写到 {project_path}/.factory/reviews/librarian-latest.md。"
        ),
        tools=_LEAN_SEARCH_TOOLS,
        writes={".factory/reviews/librarian-latest.md"},
    )

    nodes["prover"] = AgentNode(
        id="prover",
        role=AgentRole.PROVER,
        prompt_template=(
            "关闭 {project_path}/lean/FactoryMath/Target.lean 里的目标定理。\n"
            "先读 {project_path}/.factory/reviews/librarian-latest.md 里的前提检索结果。\n"
            "禁止 sorry / native_decide / 新 axiom / unsafe / 修改目标陈述。\n"
            "关不掉就按 prompt 里的失败分类表输出 FAILED，并附证据。"
        ),
        tools=_LEAN_PROVE_TOOLS,
        reads={".factory/reviews/librarian-latest.md"},
        writes={"lean/FactoryMath/Target.lean"},
        max_iterations=3,
    )

    nodes["gate_verify"] = GateNode(
        id="gate_verify",
        evaluator_type="fn",
        evaluator_command=(
            "factory lean verify FactoryMath.Target factory_target "
            "--project {project_path}/lean "
            "--source {project_path}/lean/FactoryMath/Target.lean "
            "--json"
        ),
        gate_prompt="",
        reads={"lean/FactoryMath/Target.lean"},
    )

    nodes["archive"] = FnNode(
        id="archive",
        command=(
            "mkdir -p {project_path}/.factory/archive/experiments && "
            "factory lean verify FactoryMath.Target factory_target "
            "--project {project_path}/lean "
            "--source {project_path}/lean/FactoryMath/Target.lean --json "
            "> {project_path}/.factory/archive/experiments/math-prove-verdict.json"
        ),
        writes={".factory/archive/experiments/math-prove-verdict.json"},
    )

    edges = [
        Edge(source="librarian", target="prover"),
        Edge(source="prover", target="gate_verify"),
        Edge(source="gate_verify", target="archive", condition=VerdictType.PROCEED),
        Edge(source="gate_verify", target="prover", condition=VerdictType.RELOOP),
    ]

    return Workflow(
        name="math-prove",
        nodes=nodes,
        edges=edges,
        start_node="librarian",
        terminal=True,
        trigger=_trigger,
    )
