# math-prove

单定理 Lean 4 证明管线。Phase 0 的端到端交付物。

## 图

```
librarian ──► prover ──► gate_verify ──PROCEED──► archive
                 ▲            │
                 └──RELOOP────┘  (max 3)
```

| 节点 | 类型 | 职责 |
|---|---|---|
| `librarian` | AgentNode(LIBRARIAN) | 先验工作检索 + Mathlib 前提检索 |
| `prover` | AgentNode(PROVER) | 关闭目标定理 |
| `gate_verify` | GateNode(**fn**) | 调 `factory lean verify`——确定性，agent 无法绕过 |
| `archive` | FnNode | 落盘验证结论 |

## 为什么 gate 必须是 fn 而不是 agent

因为 prover 不能给自己的证明打分。`factory lean verify` 检查五条：无 sorry、
公理 ⊆ `{propext, Quot.sound, Classical.choice}`、无 `native_decide`、无 unsafe、
类型与目标陈述匹配。这五条里前三条由 `#print axioms` 一次覆盖。

**已知限制**：`gate_verify` 调用 `factory lean verify` 时没有传 `--expected-type`，
所以返回结果里 `checked_type=False`——它只证明这个证明是*可靠的*（无 sorry、公理干净、
无 native_decide），不证明它证明的是*目标陈述本身*。一个悄悄弱化目标命题的 prover 能
通过这道 gate。prover 的 prompt 明令禁止修改目标陈述，但本阶段没有机制强制这一点。把
期望的目标类型接入图中是后续阶段的工作。

## 用法

```bash
factory lean setup /path/to/project
# 把目标定理写进 /path/to/project/lean/FactoryMath/Target.lean，
# 声明名必须是 factory_target
factory workflow run math-prove --project /path/to/project
```

## 前置条件

- `factory lean setup` 已跑过（生成 `.factory/mcp.json` 与钉死版本的 Lean 项目）
- `uvx` 可用（lean-lsp-mcp 由它拉起）
