# Math Remote Factory — 完整讨论记录

> 本文件是 2026-08-25 一次 Claude Code session 的完整聊天记录存档，包含用户的全部输入和助手的全部输出（逐字保留）。
>
> 主题：为 [Remote Factory](https://github.com/akashgit/remote-factory) 创建一个面向 **formal mathematics** 的 specialized fork。
>
> 仓库：`/export/scratch_large/ding/code/remote-factory-math`（origin = `https://github.com/Flora-jia-jfr/remote-factory-math.git`）

---

## 目录

- [轮次 1 · 用户提问](#轮次-1--用户提问)
- [轮次 1 · 助手回答](#轮次-1--助手回答)
- [轮次 1.5 · 决策问答（AskUserQuestion）](#轮次-15--决策问答askuserquestion)
- [轮次 2 · 助手回答（决策锁定后的设计）](#轮次-2--助手回答决策锁定后的设计)
- [轮次 3 · 用户提问](#轮次-3--用户提问)

---

## 轮次 1 · 用户提问

https://github.com/akashgit/remote-factory

这是一个开源项目，叫做 Remote Factory。它的核心功能是输入一个具体的问题，然后输出针对该问题的一个最优 harness，有点像 harness 的 IDE。
更具体来说，我想给它创建一个 fork，专门用来做针对数学问题的 Specialized Remote Factory：

1. 搭建环境与工具链：
我们需要创建一个环境，包含解决数学问题所需的各种 tool（比如 Lean、mathlib 等）。
2. 构建专用的 Agent 与 Workflow：
原始 Remote Factory 里的 agent node 都是一些很 general 的 role。我们需要针对数学场景开发 specialized agent，结合相关 tool 去创造 workflow，用来解决和完成极具挑战性的数学问题中的各种 sub-question 或 sub-problem。
3. 逐步迭代与演进路径：
• 随着解决问题的深入，整个 Remote Factory 会逐步扩大。我们需要先创建 specialized agent 和 customized workflow，通过简单或已被解决的问题来做 benchmark 与 evaluate，验证这些 workflow 功能正确且足够强大
• 逐步累积这些 workflow 和 tool，直到整个 factory 足够强大，把它们 combine 在一起，去 push 它的 frontier，最终达到能够解决当前人类未解难题的 point
我在这里列出了一些未来潜在想要解决的数学问题。这里最核心的一点是：它们都是 formal mathematics problem，而不是像 AlphaEvolve 那样通过寻找满足特定条件的 construction 来解决的 constructive math problem。

所以我现在想跟你讨论的是，如果我想从零开始，也就是从一个新的 fork 开始来构建我的 customized 或 specialized factory：
你觉得对于 Math 这个 domain：

1. 我们需要哪些 specialized agent 和最 basic tool？
2. 作为 first step，我们应该给 refactory 加哪些最基本、最底层的工具？
3. 我们整个的 roadmap 应该是怎样的？
能不能请你帮我做一个详细的分析、规划、探索、调研与充分的思考（critical thinking），然后给我一个大概的思路以及 next step to-do plan？

Tier 2 — Open conjectures with formal statements
- Google DeepMind's formal-conjectures repo (~240 Erdos problems in Lean 4)
- OEIS open conjectures (492 formalized)
- Collatz, Goldbach, Twin Primes (statements exist in Lean)

Tier 3 — Millennium Prize Problems

- P vs NP (most formalized — P, NP, verifier defs exist in Lean)
- Riemann, BSD, Hodge, Yang-Mills, Navier-Stokes (parameterized formalizations, Mathlib gaps remain)

---

## 轮次 1 · 助手回答

我先说明路径分类：这是 **architectural**（新子系统 + 新领域方向），所以我按 brainstorming 的完整流程走 —— 先做调研和分析，提出设计与 roadmap，**在你确认之前不会动任何代码**。

下面是我对仓库的实际勘查 + 对 2026 年 formal math AI 现状的调研结果。

---

# 一、仓库现状勘查（已验证的事实）

**当前 fork 是 upstream 的字节级复制品，零数学代码。** 我 grep 了 `lean|mathlib|minif2f`，只命中三处英文单词 "lean pipeline"（形容管线精简），不是 Lean 4。

我确认了这些扩展点，按"改动干净程度"排序：

| 扩展点 | 位置 | 性质 |
|---|---|---|
| Contributed workflow | `factory/workflow/contributed/<name>/workflow.py` | ✅ 有文档、有 linter、CI 强制的正式契约。数学 workflow 应该全部放这 |
| Agent prompt | 三层解析：`<proj>/.factory/agents/<role>.md` → `~/.factory/agents/prompts/` → `factory/agents/prompts/` | ⚠️ 覆盖已有 role 是纯配置；**新增 role 必须改代码**（`primitives.py:16` 的 `AgentRole` enum 是封闭的 + `DEFAULT_AGENT_POOL`） |
| Benchmark config | `benchmarks/configs/*.toml` | ✅ 已有 `aime.toml`（exact_match + `\boxed{}` 正则）可参照 |
| Outer-loop evaluator | `factory/outer_loop/evaluators/` | ✅ 现有 4 个：exact_match / exit_code / json / pytest。加 `lean_evaluator.py` 是自然位置 |
| Eval 语言模块 | `factory/eval/languages/` | ✅ 现有 python/go/node/rust。加 `lean.py` |
| 运行环境 | `containers/factory/Containerfile` | UBI9 + python-312 + factory wheel + tmux，为 arbitrary UID 构建 |

**我发现了一个关键缺口，它是你"第一步该加什么工具"的直接答案：**

> `AgentNode.tools`（`primitives.py:136`）这个字段**声明了但从未被消费** —— 我 grep 了 `executor.py` 和 `runner.py`，零引用。同时 `ClaudeRunner.build_command`（`factory/runners/claude.py:96-142`）**完全没有 MCP 相关的参数拼接**，只有 `--settings` 和 `--disallowedTools Agent`。

也就是说：**现在这个 factory 里，任何一个 agent node 都无法挂载 Lean MCP server。** 这不是"锦上添花"，这是 Layer 0 的物理阻塞点。

---

# 二、领域调研：2026 年 8 月的真实前沿

## 2.1 竞赛级形式化证明**已经饱和了**

这是我要给你的最重要的一条 critical feedback。

- **miniF2F** 2025 年被 Seed-Prover 打饱和；Goedel-Architect 用开源权重 DeepSeek-V4-Flash 报出 **99.2% pass@1**
- **PutnamBench** 672 题，Goedel-Architect **75.6% pass@1，总花费 $294**；Aleph 报 99.4% 解出率
- Aristotle / Seed-Prover 均已达 IMO 金牌水平

**推论：如果你用 miniF2F / PutnamBench 来"验证 workflow 功能正确且足够强大"，你会得到一个平坦的 fitness landscape。** 任何拓扑结构分数都差不多，benchmark 无法区分好 harness 和坏 harness。而这恰恰是你们自己 CLAUDE.md 里已经记录过的坑：

> "On simple FeatureBench tasks, a single-builder topology (1 AgentNode, no fork/join) wins on parsimony + cost. The outer loop's value emerges on harder multi-agent problems where topology diversity matters."

你会在数学域**重演同一个失败**：简单题上单 Builder 拓扑胜出，你的 fork/join/blueprint 全是负收益，然后你会误以为"复杂 workflow 没用"。

**而且能力错配**：竞赛题是 *short-horizon 单定理* 任务；前沿问题是 *long-horizon 多引理 blueprint* 任务。两者失败模式完全不同（前者是 proof search，后者是 drift / dependency tangle / context decay）。在前者上验证的 workflow，对后者几乎零信息量。

## 2.2 前沿架构已经收敛，而且**恰好就是 Remote Factory 的图引擎形状**

两篇 2026 年的关键工作独立收敛到同一个架构：

**LeanMarathon**（arXiv 2606.05400）—— 这是和你想做的东西最接近的已发表系统：
- 4 个 specialized agent：**construct / audit / prove / repair**
- 核心抽象是 **evolving blueprint**：一个 Lean 文件，同时是形式化骨架和自然语言证明 DAG，作为所有 agent 的 system of record
- **two-stage orchestrator**：先 adversarial review 稳定 fidelity，**然后**才是 parallel CI-gated 的证明消解，从 dynamic leaves 沿 DAG 向上
- 明确对抗的失败模式："statements drift, dependencies tangle, context decays, and local repairs corrupt distant work"
- 结果：4 个 Erdős 问题，7 个目标定理，258 条引理，**zero sorry**
- 设计哲学原话："many local, recoverable, parallel transactions" 而非 "one brittle multi-hour run"

**Goedel-Architect**（arXiv 2606.06468）：blueprint = 定义+引理的依赖图；带工具的 prover 组件**并行**关闭每个开放引理节点；失败的引理**反向驱动全局 blueprint 精化**。论文明确指出这优于主流的 recursive lemma decomposition —— 后者会"inefficiently loop on dead-end strategies"。

**这个映射非常干净：**

```
blueprint DAG            → Workflow (nodes + edges)
open lemma leaves        → ForkNode targets
parallel leaf discharge  → SubgraphForkNode (worktree_isolated=True)  ← 已经有了
CI gate on each leaf     → GateNode(evaluator_type="fn")
failed leaf → refine     → Verdict.reloop(target="architect", feedback=...)  ← 已经有了
fidelity review first    → GateNode 前置于 ForkNode
```

**Remote Factory 的图引擎本来就是为这个形状设计的。** 这是这个 fork 在架构上成立的最强论据 —— 你不是在往一个不合适的框架里塞数学，你是在把一个通用的 DAG 编排器用在它天然适配的问题上。

## 2.3 Erdős 现实核查：最大的风险不是证不出来，是"证出来的是别人已经证过的"

erdosproblems 官方的 AI 贡献 wiki 记录：
- 首个 AI 解出的 Erdős 问题是 **#728**（2026 年 1 月），路径是 **GPT-5.2 Pro 出非形式化论证 → Harmonic 的 Aristotle 形式化**。注意这是 informal-first 的
- #1196 被标记 PROVED，归功于 GPT-5.4 Pro，并经 Lean 形式验证
- **但是**：2026 年早些时候，多个被广泛报道的 "AI 解出 Erdős 问题" 事后被发现是 **sophisticated literature search** —— 模型找到了数据库维护者不知道的已发表论文，而不是产生了原创论证
- 目前 AI 贡献里，形式化 + 文献综述占绝大多数体量，genuinely novel AI-primary solutions 是小但增长的一部分

**推论：Prior-art / Literature agent 不是可选项，是一等公民。** 它同时是最高 ROI 的动作（避免烧几百刀证一个 1987 年就有的结论）和最低成本的动作（一次 web/文献检索）。

## 2.4 验证卫生（verification hygiene）是真实攻击面，不是洁癖

已文档化的失败模式：
- **`apply?` 前端 bug**（Lean < 4.20）：synthetic sorry 与 universe-level mismatch 交互，报告成功但产出的声明**未经内核验证**，且绕过了 "declaration uses sorry" 警告
- **`native_decide`**：通过 `Lean.ofReduceBool` 公理把 TCB 从内核扩张到整个编译器。已知 codegen bug + `implemented_by` override **实际产生过 `False` 的证明**
- 研究者通过 AST 一致性检查归纳出 **9 类 LLM 作弊模式**
- 《Faults in Our Formal Benchmarking》（2606.29493）系统记录了数据集缺陷与评测失效

社区应对：`comparator`（保守公理集、禁 native_decide 的可信评测器）、`verify_proof`（拒绝 sorry / 白名单外公理 / 类型与形式化陈述不匹配 / unsafe 标记）。白名单是 `{propext, Quot.sound, Classical.choice}`。

**推论：验证必须是 FnNode/GateNode，跑在 agent 的信任边界之外。永远不能是 agent 的自我报告。**

## 2.5 工具生态盘点

| 层 | 选项 | 我的判断 |
|---|---|---|
| **Agent 交互** | `lean-lsp-mcp` | ✅ 默认选择。20+ 工具：`lean_goal` / `lean_diagnostic_messages` / `lean_multi_attempt` / `lean_run_code` / **`lean_verify`（查 soundness + axiom usage）** / `lean_minimal_hypotheses` / `lean_profile_proof`。安装 `claude mcp add lean-lsp uvx lean-lsp-mcp`，需预跑 `lake build`，REPL 模式快 ~5x |
| **程序化 REPL** | LeanDojo-v2 / Pantograph / lean-interact / leanclient / Kimina Lean Server | LeanDojo v1 **已废弃**。Pantograph 纯 Lean 4 实现、支持 `have`、`conv`/`calc` 可增量探索（LeanDojo 只能整体用），更适合。批量验证吞吐用 Kimina Lean Server |
| **检索/前提选择** | LeanSearch v2 / Loogle / LeanExplore / Lean Finder / `lean_state_search` | LeanSearch v2 自报 SOTA（胜 LeanFinder、LeanExplore）。都已在 lean-lsp-mcp 里暴露，**不用自己接** |
| **Hammer** | LeanHammer = lean-auto (DTT→HOL) + Duper + Aesop + 神经前提选择 | 单点接入，leaf prover 的主力 |
| **外部 prover** | Aristotle (cloud API) / Seed-Prover / Goedel-Prover-V2 / Kimina-Prover / LongCat-Flash-Prover | **当工具调，不要自己造** |

---

# 三、我的核心战略建议（三条 pushback）

### ① 不要造 prover，造 harness

Remote Factory 的定位是 "harness 的 IDE"。你的护城河是**编排**，不是 proof search。Goedel-Architect 用开源权重 + 好编排把 PutnamBench 全跑完只花 $294 —— 证明了编排的杠杆远大于模型。leaf lemma 的证明应该是一个可替换的 tool node（Claude / LeanHammer / Aristotle API / 开源 prover 任选），你的价值全在 blueprint 的构造、审计、分解、修复、以及跨 leaf 的并行调度上。

### ② 换掉验证 benchmark：用 **Mathlib 消融重建**，不用 miniF2F

取一个**已经在 Mathlib / formal-conjectures 里被完整证明**的定理，**删掉它的证明和全部支撑引理**，只留陈述 + 非形式化来源，让 factory 从零重建整个 blueprint。

为什么这个好：
- **有 ground-truth 参考 blueprint 可以 diff** → 你拿到的是 *process signal*（分解质量、引理粒度、依赖结构），不只是 pass/fail 的一个 bit
- **难度来自 horizon 长度而非深度** → 和 Tier 2/3 的真实失败模式同构
- **天花板已知可达**（人类做到过），不会有 unbounded 挫败
- 可以**连续调节难度**：删 5 个引理 / 20 个 / 200 个
- 污染缓解：选模型 cutoff 之后的 mathlib commit，或 held-out 的 formal-conjectures 条目

配合第二个非饱和信号轴：**cost per verified theorem** 和 wall-clock。既然正确性饱和了，这才是 outer loop 能优化的非平坦景观。

### ③ Tier 3 不是 milestone，是副产品 —— 但有一个诚实的中间目标

你自己的清单里写了 Riemann/BSD/Hodge/Yang-Mills "**Mathlib gaps remain**"。这句话就是信号：对这些问题，瓶颈根本不是证明搜索，是 **Mathlib 里连相关对象都没有**。

所以这个 factory 一个**高价值、可验证、可增量计分、且现在就能做**的产出是：**系统性地填补 Mathlib 空白**。这是 well-defined 的任务（陈述 → 证明 → 通过 CI → 可能真的能上游合并），有清晰的评分，而且它是通往 Tier 3 的**唯一诚实路径** —— 先让问题变得可陈述，再谈可证明。

把 Tier 3 从"解决它"重构为"**建造让它可陈述的库**"。前者不是工程计划，后者是。

---

# 四、提议的架构

## 4.1 Agent roster（YAGNI 到 4 个新 role）

我刻意压到最小。每个 role 有且只有一个清晰职责：

| Role | 替代 | 唯一职责 | 工具 | 模型 |
|---|---|---|---|---|
| **Librarian** | researcher | ① 这个结论已经被证过吗？（文献检索，防 2.3 的翻车）② Mathlib 里已经有这条引理吗？（LeanSearch/Loogle/premise） | web + `lean_leansearch` `lean_loogle` `lean_local_search` | sonnet（便宜、只读） |
| **Architect** | strategist | 产出/精化 **blueprint**：`theorem ... := sorry` 节点 + 显式依赖 + 每节点的 NL 论证。**输出必须机器可解析** | 读 blueprint + `lean_check` | opus |
| **Prover** | builder | 关闭**一个** leaf lemma。并行、worktree 隔离 | 全套 lean-lsp-mcp + hammer + 可选外部 prover API | opus |
| **Auditor** | code_reviewer + adversarial_tester | **只做 statement fidelity**：这条 Lean 陈述和自然语言意思一致吗？假设是否 vacuous？结论是否 trivially true？量词/类型（`n : ℕ` vs `0 < n`）对吗？ | `lean_goal` + 反例搜索 | opus |

保留 **Archivist**（现有的，记录 mathlib gap / 失败模式 / 已否证的路径）。

**刻意不建的两个 role：**
- ~~Formalizer~~ → 先合并进 Architect。只有当证据表明 Architect 在陈述形式化上系统性犯错时才拆出来。
- ~~Repairer~~ → 先做成一个 GateNode，evaluator 是 Architect，输出 RELOOP verdict 路由到 "重试别的 tactic / 再分解 / 陈述写错了 / blueprint 错了"。有数据了再拆。

**注意**：proof integrity（`#print axioms` / no sorry / no native_decide / 类型匹配）**故意不给任何 agent** —— 那是 FnNode，见下。

## 4.2 Tool layer（Layer 0，全新）

按"下游全依赖它"排序：

**T0 — Runner 的 MCP 管道** ⚠️ 真正的阻塞点
让 `AgentNode.tools` 不再是死字段。给 `AgentRunRequest` 加 `mcp_servers`，生成 `.mcp.json`，在 `build_command` 里拼 `--mcp-config` + `--allowedTools`。**没有这个，后面全部做不了。**

**T1 — 可复现的 Lean 环境**
`elan` + 钉死的 toolchain + Lake 项目**钉死 mathlib commit** + `lake exe cache get` + 预热的 `.lake`。
两个不可妥协的属性：**mathlib rev 必须钉死**（浮动的 mathlib 让所有跨实验对比失效，而跨实验对比是这个 factory 的全部前提），**cache 必须预热**（冷编译 mathlib 1 小时起）。

**T2 — `factory lean` CLI 子命令组**（确定性工具，作为 FnNode/GateNode 的实体）

| 命令 | 输出 | 用途 |
|---|---|---|
| `factory lean check <file>` | JSON：errors/warnings/sorries/逐声明状态 | 通用健康检查 |
| **`factory lean verify <decl>`** | **exit code + JSON** | **整个系统最重要的工具**：no sorry，axioms ⊆ `{propext, Quot.sound, Classical.choice}`，no `native_decide`/`unsafe`，类型与声明的陈述匹配 |
| `factory lean sorries <file>` | leaf 列表 | 驱动 ForkNode 的 fan-out |
| `factory lean blueprint <file>` | 依赖 DAG (JSON) | **agent 输出 → workflow graph 的桥** |
| `factory lean goal <f>:<l>:<c>` | goal state | 调试/gate 反馈 |
| `factory lean search <query>` | 统一的检索出口 | LeanSearch/Loogle/premise |

**T3 — 打分接入**：`factory/eval/languages/lean.py` + `factory/outer_loop/evaluators/lean_evaluator.py`

**T4 — Benchmark**：`benchmarks/configs/{minif2f,putnambench,mathlib-ablation}.toml`

## 4.3 三个 workflow（渐进）

```
math-prove（Phase 1，5 节点，单定理基线）
  librarian → prover → gate_verify(fn) → archive
                ↑__________|  RELOOP ≤3

math-blueprint（Phase 2，核心）
  librarian → architect → gate_fidelity(Auditor)  ← LeanMarathon 的 "fidelity first"
                  ↑___________|  RELOOP
                              ↓ PROCEED
              fn_extract_leaves → SubgraphFork(worktree, N leaves)
                                        ↓
                              [prover → gate_verify(fn)] × N
                                        ↓
                                     Join → gate_progress
                                        ↓ 还有 sorry?
                                   RELOOP → architect（失败引理反向驱动 blueprint 精化）
                                        ↓ 全绿
                              fn_final_verify → archive(mathlib gaps)

math-research（Phase 3，Tier 2 目标）
  math-blueprint + 强制前置 prior-art gate + 跨 session blueprint 持久化
```

---

# 五、Roadmap

| Phase | 周 | 内容 | **Exit criterion（可验证）** |
|---|---|---|---|
| **0 · 地基** | 0–2 | T0 MCP 管道、T1 环境、T2 的 `check`/`verify`/`goal` | ① 一个 AgentNode 端到端证出一条 trivial lemma 并通过 `factory lean verify`；② **一个故意作弊的证明（用 `sorry` / `native_decide`）被 gate 拒绝** ← 这条负向测试和正向同等重要 |
| **1 · 单定理基线** | 2–5 | `math-prove` workflow；在 miniF2F/ProofNet 子集上跑 —— **目的不是刷分，是打通基础设施 + 建立你自己的 cost/latency 基线** | pass rate 落在已发表单模型基线 ±10pt 内，**且记录了 cost per verified theorem** |
| **2 · Blueprint 引擎** ★ | 5–10 | `factory lean blueprint` 解析器 + `math-blueprint` workflow + **Mathlib 消融 benchmark** | 从陈述重建一个 20–50 引理的 blueprint，zero sorry，公理全白名单，且分解结构与 ground truth 可 diff |
| **3 · 长程 + 前沿纪律** | 10–16 | Librarian 的文献检索臂设为强制前置 gate；跨 session blueprint 持久化；mathlib-gap 追踪进 `.factory/archive/` | 在**已被解决但结果对模型 held-out** 的 formal-conjectures 条目上，独立重现解法 |
| **4 · Outer loop** | 16+ | 在数学拓扑上跑 MAP-Elites —— **到这里 fitness landscape 才终于不平坦** | 演化出的拓扑在消融 benchmark 上稳定超过手写 baseline |
| **∞ · Tier 2/3** | — | Tier 2 是 Phase 3/4 的自然延伸。**Tier 3 的可执行形式 = 系统性填补 Mathlib 空白** | 有 PR 被 Mathlib 上游合并 |

---

# 六、Next-step TODO（未来 ~2 周，具体到文件）

> 这些我都还**没有做**，等你确认方向和下面的几个决策点。

```
□ 1. 环境 spike（半天，一次性验证，不留代码）
     elan + lean toolchain + mathlib pinned rev + lake exe cache get
     测：冷启动多久、磁盘多大、lake build 后 lean-lsp-mcp 是否可用
     → 这个数字直接决定决策点 A

□ 2. T0 · MCP 管道                              ← 真正的阻塞点
     factory/models.py            : AgentRunRequest 加 mcp_servers 字段
     factory/runners/claude.py:96 : build_command 生成 .mcp.json + --mcp-config + --allowedTools
     factory/workflow/executor.py : 消费 AgentNode.tools（当前是死字段）
     测试：一个 AgentNode 能调到 lean_goal 并拿回真实 goal state

□ 3. T1 · 环境固化
     containers/factory/Containerfile : 加 elan + toolchain + mathlib cache 层
     lean/lean-toolchain + lean/lakefile.lean : 钉死 mathlib rev
     factory lean setup : 宿主机 bootstrap 路径

□ 4. T2 · factory lean check / verify           ← 系统最重要的工具
     factory/lean/__init__.py, checker.py, verifier.py
     factory/cli.py : 注册 cmd_lean 到 handler dict
     verify 的白名单：{propext, Quot.sound, Classical.choice}
     拒绝：sorry / native_decide / unsafe / 类型不匹配声明的陈述
     ★ 必须有 negative test：喂它 9 类已知作弊模式，全部要被拒

□ 5. 新 AgentRole
     factory/workflow/primitives.py:16 : enum 加 LIBRARIAN/ARCHITECT/PROVER/AUDITOR
     factory/workflow/primitives.py:39 : DEFAULT_AGENT_POOL 加对应条目
     factory/agents/prompts/{librarian,architect,prover,auditor}.md

□ 6. 第一个 workflow
     factory/workflow/contributed/math_prove/{__init__,workflow,README,test_workflow}.py
     factory/workflow/definitions.py:4547 register_all() 注册
     factory workflow lint-contributed 通过

□ 7. 冒烟
     一条已知定理，端到端：librarian → prover → verify gate → 归档
     同一条定理，注入 sorry，gate 必须拒
```

---

# 七、需要你拍板的几个决策点

这几个是真正会改变前两周做什么的分叉，且彼此独立，所以我一次问完：

*（随后通过 AskUserQuestion 提出了 4 个问题，见下节）*

---

**Sources:** [lean-lsp-mcp](https://github.com/oOo0oOo/lean-lsp-mcp) · [tools.md](https://raw.githubusercontent.com/oOo0oOo/lean-lsp-mcp/main/docs/tools.md) · [formal-conjectures](https://github.com/google-deepmind/formal-conjectures) · [LeanMarathon (2606.05400)](https://arxiv.org/pdf/2606.05400) · [Goedel-Architect (2606.06468)](https://arxiv.org/abs/2606.06468) · [From Solvers to Research (2607.07779)](https://arxiv.org/pdf/2607.07779) · [Faults in Our Formal Benchmarking (2606.29493)](https://arxiv.org/html/2606.29493v1) · [AI contributions to Erdős problems](https://github.com/teorth/erdosproblems/wiki/AI-contributions-to-Erd%C5%91s-problems) · [Aristotle (2510.01346)](https://arxiv.org/pdf/2510.01346) · [Pantograph (2410.16429)](https://arxiv.org/html/2410.16429) · [LeanDojo-v2](https://github.com/lean-dojo/LeanDojo-v2) · [LeanHammer](https://cmu-l3.github.io/lean-hammer/) · [LeanSearch v2 (2605.13137)](https://arxiv.org/html/2605.13137v2) · [Validating a Lean Proof](https://lean-lang.org/doc/reference/latest/ValidatingProofs/) · [PutnamBench](https://arxiv.org/pdf/2407.11214) · [CombiBench](https://arxiv.org/pdf/2505.03171)

---

## 轮次 1.5 · 决策问答（AskUserQuestion）

### 问题 1 · 环境落点

> Lean 环境（elan + toolchain + 钉死的 mathlib + 预热 cache）应该落在哪里？这决定第一周的工作重心。

| 选项 | 描述 |
|---|---|
| **先宿主机，后容器（推荐）** ✅ **← 用户选择** | 先做 `factory lean setup` 在宿主机 bootstrap，迭代快、反馈紧。等 T2 工具稳定后再固化进 Containerfile。代价：早期实验的可复现性靠约定而非镜像保证。 |
| 直接进容器镜像 | 直接改 `containers/factory/Containerfile`，复用现成的 `factory contained` 故事，从第一天就完全可复现。代价：镜像会大几个 GB（mathlib cache），每次改工具链都要重建镜像，早期迭代慢。 |
| 两条都要，从一开始 | 同时维护宿主机 bootstrap 和容器镜像，CI 保证两者一致。最稳，但第一周成本翻倍。 |

### 问题 2 · 验证基准

> 用什么 benchmark 来验证 workflow「功能正确且足够强大」？（我在分析里论证了 miniF2F 会给出平坦的 fitness landscape）

| 选项 | 描述 |
|---|---|
| **Mathlib 消融重建（推荐）** ✅ **← 用户选择** | 取已证明的定理，删掉证明+支撑引理，要求从陈述重建整个 blueprint。有 ground-truth 可 diff（拿到 process signal 而非单个 bit），难度来自 horizon 长度、与 Tier 2/3 同构，难度可连续调节。代价：需要自己造这个 benchmark（约 3-5 天）。 |
| 标准 miniF2F / PutnamBench | 现成、有公开可比数字、零构建成本。代价：正确性已饱和（99.2% / 75.6%），只能靠 cost-per-theorem 这一个轴区分拓扑；且短程单定理任务与长程 blueprint 任务失败模式不同构。 |
| formal-conjectures held-out 条目 | 直接用已被解决但对模型 held-out 的 Erdős/OEIS 条目。最接近真实目标、零构建成本。代价：全或无的信号（没有中间分），样本量小，且很难确证真正 held-out（污染风险）。 |
| 消融 + miniF2F 双轨 | Phase 1 用 miniF2F 打通基础设施和成本基线，Phase 2 起用消融 benchmark 做拓扑区分。两个 benchmark 各司其职。 |

### 问题 3 · Prover 策略

> leaf lemma 的证明，是否允许调用外部付费 prover API（Aristotle 等）作为 tool node？这决定 Prover 节点的设计和成本模型。

| 选项 | 描述 |
|---|---|
| 纯 Claude Code + LeanHammer | 全部走 Claude Code agent + lean-lsp-mcp + LeanHammer（lean-auto + Duper + Aesop）。无额外 API 依赖，成本可预测，架构最简单。代价：leaf 上的绝对能力低于专用 prover。 |
| **设计成可插拔，先只接 Claude（推荐）** ✅ **← 用户选择** | Prover 节点定义成一个可替换的 tool 接口，第一版只实现 Claude+hammer 后端，但预留 Aristotle / Goedel / Seed-Prover 后端。多花约 1 天设计，换来后期零重构。 |
| 从一开始就接外部 prover | 直接把 Aristotle API 等当主力 leaf prover。leaf 能力立刻拉满（Aristotle 已有 API 案例研究可参照）。代价：需要 API key + 预算，且成本模型不透明，会污染 outer loop 的 cost fitness 信号。 |

### 问题 4 · 与上游关系

> 这个 fork 是否要保持与 upstream remote-factory 可合并/可同步？这决定我改动的激进程度。

| 选项 | 描述 |
|---|---|
| **尽量加性，保持可同步（推荐）** ✅ **← 用户选择** | 数学能力尽量放在 contributed workflow / prompts / benchmarks / evaluators 这些既有扩展点里。核心文件只做最小必要改动（AgentRole enum、MCP 管道 —— 后者本来就是应该回馈上游的通用能力）。 |
| 硬分叉，自由重构 | 不考虑同步上游，可以大改 primitives.py、executor.py、CEO prompt。设计自由度最大，能做更贴合数学的抽象（比如把 blueprint DAG 做成一等公民 primitive）。代价：永久失去上游的 bug fix 和新特性。 |
| 暂时加性，保留硬分叉可能 | 先按加性做，但不承诺长期同步。等 blueprint 引擎成熟后再评估是否需要改 primitives 层。 |

**用户的四个回答全部与助手的推荐一致。**

---

## 轮次 2 · 助手回答（决策锁定后的设计）

验证完毕，两点修正/发现：

- `graph_edit_distance(w1: Workflow, w2: Workflow)` 签名绑死在 `Workflow` 上，但底层 `_build_nx_graph` + networkx GED 是通用的 —— 复用需要一个小泛化（让它接受 `nx.DiGraph`），不是白捡，但也就半天。
- **没有配置 `upstream` remote**（只有 `origin` 指向你的 fork）。既然选了"保持可同步"，这是第 0 步。

---

# 决策锁定后的设计（请逐节确认）

## §1 与 upstream 的关系：分三类改动，各有各的纪律

选了"加性、可同步"，所以我把所有改动**按可上游性分三桶**，这是接下来所有工作的组织原则：

| 桶 | 内容 | 纪律 |
|---|---|---|
| **A · 应该回馈上游** | T0 MCP 管道（`models.py` 加 `mcp_servers`、`runners/claude.py` 拼 `--mcp-config`、`executor.py` 消费 `AgentNode.tools`） | **写成一个干净的、零数学内容的通用 PR**。`AgentNode.tools` 本来就是上游自己留的死字段 —— 把它接活是在补上游的债，不是分叉。合并债≈0 |
| **B · 最小核心 diff** | `primitives.py:16` 的 `AgentRole` enum + `:39` 的 `DEFAULT_AGENT_POOL` 各加 4 行 | 集中在两个 hunk。upstream 加 role 时会冲突，但是 trivial resolve |
| **C · 纯扩展点，零冲突** | contributed workflow、agent prompts、`eval/languages/lean.py`、`outer_loop/evaluators/lean_evaluator.py`、`benchmarks/configs/*.toml`、新的 `factory/lean/` 包 | 全是新文件，永远不冲突。**数学能力的 95% 应该落在这里** |

我考虑过一个"零核心改动"的方案：不动 enum，改用目标项目的 `.factory/agents/<role>.md` 覆盖把 researcher→Librarian、builder→Prover 映射过去。技术上可行且真的零冲突，**但我不推荐** —— events.jsonl、dashboard、`.factory/reviews/` 里全是错的角色名，ACE playbook 也会学错东西，为了省 8 行 diff 污染整条可观测性链路不划算。

## §2 Mathlib 消融 benchmark（你选的验证基准，需要自建）

**构造**：取目标定理 T，算出它在项目内（非 core Mathlib）的依赖闭包，然后消融最近的 N 个本地引理。两种模式：

- **Fill 模式**（易）：保留引理**陈述**，只删证明 → 只测 proof search。Phase 1 的冒烟用
- **Rebuild 模式**（难）★：**整条引理声明删掉**，只留 T 的陈述 + 非形式化来源 → 逼 factory 重新发明分解。**这才是真正的 benchmark**

**难度旋钮**：N = 被消融的引理数。从 N=3 起步，拉到 N=50。

**评分（四轴，这是拿到 process signal 的地方）**：

| 轴 | 指标 | 来源 |
|---|---|---|
| 正确性 | T 是否通过 `factory lean verify`（白名单公理、zero sorry） | 二值，硬门 |
| **结构** | 产出 blueprint DAG vs ground-truth DAG 的 graph edit distance | 泛化 `outer_loop/similarity.py` |
| 效率 | cost per verified theorem、wall-clock、prover 调用数、RELOOP 次数 | ← **非饱和轴，outer loop 真正能优化的** |
| 卫生 | 公理集、sorry 数、Auditor 抓到的 vacuous 引理数 | `factory lean verify` + Auditor |

**污染缓解**：优先选模型 cutoff（2026-05）之后的 Mathlib commit；每个实例跑一次 **memorization probe**（无工具直接问模型证明，逐字复现的实例标记为污染并排除）。

## §3 Prover 可插拔接口（你选了"先只接 Claude"）

定义成一个窄接口，第一版只有 Claude 后端，但形状为将来的 Aristotle / Goedel / Seed-Prover 预留好：

```
输入:  goal state + 可用前提 + 时间/成本预算
输出:  Lean 证明文本 | FAILED(原因分类)
        原因分类 ∈ {tactic 用尽, 缺前提, 陈述可能是错的, 需要再分解, 超时}
```

失败原因分类是关键 —— 它是 RELOOP 的路由依据（"缺前提"→ Librarian，"陈述可能是错的"→ Auditor，"需要再分解"→ Architect）。**这个分类不能让 prover 自己随便说**，要交叉验证（比如"陈述可能是错的"必须附一个反例候选）。

## §4 修订后的两周 TODO（"先宿主机"）

```
□ 0. git remote add upstream https://github.com/akashgit/remote-factory.git   (5 分钟)

□ 1. 环境 spike（半天，throwaway，不留代码）
     elan + toolchain + mathlib pinned rev + lake exe cache get
     量：冷启动时长、磁盘占用、lake build 后 lean-lsp-mcp 是否真能起来
     → 这些数字决定 Phase 2 末尾固化进 Containerfile 时的形态

□ 2. T0 · MCP 管道  ← 阻塞点，且写成可上游的干净 PR（桶 A）
□ 3. T1 · factory lean setup（宿主机 bootstrap，钉死 mathlib rev）
□ 4. T2 · factory lean check / verify  ← 系统最重要的工具
     ★ negative test 优先：9 类已知作弊模式必须全部被拒
□ 5. 4 个新 AgentRole + prompts（桶 B 的 8 行 + 桶 C 的 4 个 md）
□ 6. contributed/math_prove/ 第一个 workflow
□ 7. 端到端冒烟（正向 + 注入 sorry 的负向）
```

Phase 2 才开始建消融 benchmark 和 blueprint 引擎 —— 因为在 `factory lean verify` 能信之前，任何 benchmark 分数都是噪声。

---

按 brainstorming 流程，下一步是把上面写成 `docs/superpowers/specs/2026-08-25-math-factory-design.md` 并 commit，然后你 review，再进 writing-plans 出实施计划。

**在写 spec 之前，§1–§4 有哪节你想改吗？** 特别是：
- §1 那个"零核心改动 vs 8 行 enum diff"的取舍，你同意我的判断吗？
- §2 的消融 benchmark 有个隐含成本 —— 它本身是个要维护的软件（构造器 + 评分器 + 实例集），大概 3–5 天。你接受把这个成本放在 Phase 2 吗，还是想更早/更晚？

---

## 轮次 3 · 用户提问

首先，能不能帮我把这个 session 我给你的第一个问题（就是整个问题的全面描述），以及之后你给我的那个返回值输出，一字不差地完整保存在一个 Markdown 文件里面？

还是用中文，放在当前文件夹的根目录里面，这样方便我后续随时查看和了解你给我的整个分析。或者更极端一点，你帮我把当前 session 我们所有的聊天记录，包括我的输入和你的输出，都写在这个 Markdown 文件里吧，截至目前为止。

---

## 轮次 3 · 助手回答

*（即本文件的产出。§1–§4 的确认问题仍然悬而未决，等待回复。）*

---

## 附录 · 本次 session 中助手实际执行的勘查动作

为便于复现，记录助手在给出上述分析前对仓库做的实际检查：

| 动作 | 结论 |
|---|---|
| `git log` / `git remote -v` / `ls -la` | fork 的 origin 是 `Flora-jia-jfr/remote-factory-math`，无 upstream remote；HEAD = `9100b18` |
| `grep -ril "lean4\|mathlib\|minif2f\|\blean\b"` | 仅 3 处英文单词 "lean"，无 Lean 4 相关代码 |
| 读 `factory/workflow/primitives.py` | 确认 `AgentRole` 为封闭 enum（10 个 role）、`AgentNode.tools` 字段存在、`SubgraphForkNode(worktree_isolated)` 存在、`Verdict.reloop` 存在 |
| `grep "\.tools" executor.py runner.py` | **零命中** → `AgentNode.tools` 是死字段 |
| `grep "allowed_tools\|mcp" factory/runners/claude.py` | 仅 `disallowedTools` 与 `--settings`，**无 MCP 管道** |
| 读 `factory/workflow/registry.py` | 确认 4 层 workflow 发现机制（builtin → user → project → 显式路径） |
| 读 `factory/workflow/contributed/README.md` | 确认 contributed workflow 的 7 步扩展契约与 `factory workflow lint-contributed` |
| `ls factory/eval/ factory/eval/languages/ factory/outer_loop/evaluators/` | 确认 lean 模块的插入位置 |
| `cat benchmarks/configs/aime.toml` | 确认已有 exact_match 打分模板可参照 |
| `grep "^def " factory/outer_loop/similarity.py` | 确认 `graph_edit_distance(w1: Workflow, w2: Workflow)` 存在但签名绑死 Workflow |
| 读 `containers/factory/Containerfile` | UBI9 + python-312，为 arbitrary UID 构建，多阶段（tmux 自行编译） |
