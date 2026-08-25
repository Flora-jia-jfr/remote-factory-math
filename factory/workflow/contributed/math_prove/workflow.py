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

# `factory lean verify` exits 1 on a REJECTED proof — its own documented
# contract (factory/cli/lean.py). But WorkflowExecutor._run_shell raises
# RuntimeError on ANY non-zero exit, and _evaluate_gate turns that straight
# into Verdict.halt() without ever consulting _parse_fn_verdict. Run the
# verifier unwrapped and RELOOP is dead: the first rejected proof halts the
# whole workflow instead of looping the prover.
#
# So gate_verify's evaluator_command always exits 0 and classifies the result
# into exactly one of the three first-line shapes _parse_fn_verdict understands:
#   pass: ...    — verify ran, proof accepted
#   reloop: ...  — verify ran, proof REJECTED. Single line only:
#                  _parse_fn_verdict takes feedback from the text after the
#                  first ':' on the first line, nothing past it.
#   fail: ...    — verify could not run at all (lake missing, a crash, a
#                  timeout). This is "we could not tell", not "the proof is
#                  wrong" — it halts rather than sending the prover to retry
#                  against a broken tool.
#
# The two are told apart by whether --json produced parseable JSON with a
# "passed" key: verify only emits that once it actually reached a verdict.
# When the command breaks first, main()'s catch-all prints an "Error: ..."
# line instead (or, for a missing Lake project, an uncaught SystemExit) and
# stdout stays empty — so json.load raises and the classifier falls to
# `fail:`. This also doubles as archive's data source: the --json output is
# written straight to the canonical archive path so archive can reuse it
# instead of re-verifying.
_VERIFY_CLASSIFY_PY = (
    "import json\n"
    "try:\n"
    "    with open('.factory/archive/experiments/math-prove-verdict.json') as f:\n"
    "        data = json.load(f)\n"
    "except Exception:\n"
    "    data = None\n"
    "if isinstance(data, dict) and 'passed' in data:\n"
    "    if data['passed']:\n"
    "        print('pass: proof verified')\n"
    "    else:\n"
    "        v = data.get('violations') or []\n"
    "        msg = '; '.join(str(x) for x in v) or 'verification rejected the proof'\n"
    "        print('reloop: ' + msg.replace(chr(10), ' ')[:300])\n"
    "else:\n"
    "    print('fail: lean verify produced no parseable result "
    "(see math-prove-verdict.stderr)')\n"
)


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
        # This has NO effect on a headless run, and the 3 below is right only
        # by coincidence. WorkflowExecutor._execute_gate bounds RELOOP by
        # `verdict.max_iterations`, and the verdict comes from
        # _parse_fn_verdict, which calls `Verdict.reloop(target, feedback)`
        # without a max — so the real bound is always Verdict's own default,
        # which happens to also be 3. Setting this to 1 would silently change
        # nothing. AgentNode.max_iterations is read in exactly one place:
        # skill_export._resolve_max_iterations, which renders it into the
        # interactive SKILL.md for the CEO to follow by hand. So it is worth
        # stating — it is the documented iteration budget — but the headless
        # executor is not the thing enforcing it.
        max_iterations=3,
    )

    nodes["gate_verify"] = GateNode(
        id="gate_verify",
        evaluator_type="fn",
        evaluator_command=(
            "mkdir -p {project_path}/.factory/archive/experiments && "
            "cd {project_path} && "
            "factory lean verify FactoryMath.Target factory_target "
            "--project lean --source lean/FactoryMath/Target.lean --json "
            "> .factory/archive/experiments/math-prove-verdict.json "
            "2> .factory/archive/experiments/math-prove-verdict.stderr ; "
            'python3 -c "\n' + _VERIFY_CLASSIFY_PY + '"'
        ),
        gate_prompt="",
        reads={"lean/FactoryMath/Target.lean"},
        # NOT writes={".factory/archive/experiments/math-prove-verdict.json"}: the
        # gate DOES write that file as a side effect of its command (see
        # _VERIFY_CLASSIFY_PY above), but WorkflowExecutor._execute_gate never
        # merges a GateNode's `.writes` into `completed_files` on any branch
        # (unlike every other node type) — declaring it here would make
        # `archive.reads` below wait on a dependency the executor can never
        # satisfy, hanging for _wait_for_reads's full 60s timeout and then
        # halting. The edge `gate_verify --PROCEED--> archive` already
        # guarantees ordering; nothing here needs to also model it as a
        # tracked data dependency.
    )

    nodes["archive"] = FnNode(
        id="archive",
        command=(
            # gate_verify already ran `lake build` plus 2-3 Lean invocations and
            # wrote the verdict JSON to the canonical path above — recomputing it
            # here would re-pay that cost for no new information. This step only
            # confirms the artifact landed where the rest of the system expects it.
            "test -s {project_path}/.factory/archive/experiments/math-prove-verdict.json "
            "&& echo 'math-prove verdict archived: "
            ".factory/archive/experiments/math-prove-verdict.json'"
        ),
        # NOT reads={".factory/archive/experiments/math-prove-verdict.json"}: see
        # the comment on gate_verify above — that file is never registered in
        # completed_files, so declaring it as a read here would deadlock this
        # node behind _wait_for_reads instead of letting it run.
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
