# Math Remote Factory — 设计文档

**日期**：2026-08-25
**状态**：已定稿，待实施
**仓库**：`Flora-jia-jfr/remote-factory-math`（fork of `akashgit/remote-factory`）
**讨论记录**：[`docs/math-factory-session-2026-08-25.md`](../../math-factory-session-2026-08-25.md)

---

## 1. 背景与动机

Remote Factory 是一个"harness 的 IDE"：输入一个问题，输出针对该问题的最优 agent harness。它的核心是一个**类型化的有向图引擎**（`factory/workflow/`），把 agent、确定性函数、决策门、并行分叉组合成可执行的 workflow，并通过 outer loop（MAP-Elites 演化搜索）自动优化 workflow 拓扑。

本项目把它 specialize 到 **formal mathematics**：目标是解决用 Lean 4 + Mathlib 形式化陈述的数学问题，最终推进到当前人类未解的猜想。

**关键限定**：本项目只处理 **formal mathematics problem**（陈述已形式化，需要产出机器可验证的证明），不处理 AlphaEvolve 式的 **constructive math problem**（搜索满足条件的构造）。这个限定是有利的——它把"陈述是否忠实"这个最大的自动形式化风险从顶层剥离掉了（见 §9.1 的重要例外）。

### 1.1 为什么 Remote Factory 是对的载体

2026 年前沿系统已经收敛到同一个架构，而它恰好就是 Remote Factory 的图引擎形状：

| 前沿系统的概念 | Remote Factory 的既有 primitive |
|---|---|
| blueprint DAG（定义+引理的依赖图） | `Workflow`（nodes + edges） |
| 待证明的 open lemma leaves | `ForkNode.targets` |
| 并行消解 leaf，互不干扰 | `SubgraphForkNode(worktree_isolated=True)` |
| 每个 leaf 的 CI 门 | `GateNode(evaluator_type="fn")` |
| leaf 失败 → 反向精化 blueprint | `Verdict.reloop(target=..., feedback=...)` |
| fidelity review 前置于证明 | `GateNode` 排在 `ForkNode` 之前 |

参考：LeanMarathon（arXiv 2606.05400，4 agent + evolving blueprint + two-stage orchestrator，4 个 Erdős 问题 / 258 引理 / zero sorry）；Goedel-Architect（arXiv 2606.06468，blueprint 生成+精化，miniF2F 99.2% / PutnamBench 75.6% / $294）。

这不是把数学硬塞进一个不合适的框架，而是把一个通用 DAG 编排器用在它天然适配的问题上。

### 1.2 仓库现状（2026-08-25 勘查结论）

fork 目前是 upstream 的字节级复制品，零数学代码。勘查发现的**关键阻塞点**：

> `AgentNode.tools`（`factory/workflow/primitives.py:136`）字段已声明但**从未被消费**——`executor.py` 与 `agents/runner.py` 中零引用。同时 `ClaudeRunner.build_command`（`factory/runners/claude.py:96-142`）**完全没有 MCP 参数拼接**，只有 `--settings` 与 `--disallowedTools Agent`。
>
> 结论：当前任何 agent node 都**无法挂载 Lean MCP server**。这是 Layer 0 的物理阻塞点，必须最先解决。

---

## 2. 目标与非目标

### 2.1 目标

1. 建立可复现、钉死版本的 Lean 4 + Mathlib 环境，agent 可通过 MCP 与之交互
2. 建立**不可绕过的**证明验证门：证明的正确性判定跑在 agent 信任边界之外
3. 建立 4 个 math-specialized agent role 与配套 workflow
4. 建立一个能区分 workflow 拓扑优劣的 benchmark（**非饱和**的 fitness landscape）
5. 逐步演进到 blueprint 引擎，支撑长程（数十至数百引理）的形式化开发

### 2.2 非目标

1. **不自研 prover 模型。** leaf lemma 的证明是可替换的 tool node。护城河在编排，不在 proof search。
2. **不刷 miniF2F/PutnamBench 排行榜。** 这些 benchmark 的正确性维度已饱和（99.2% / 75.6%），刷分零信息量。
3. **不把"解决千禧年问题"当 milestone。** 见 §6 对 Tier 3 的重构。
4. **不处理 constructive/搜索类数学问题。**
5. **本阶段不改动 CEO prompt 或 outer loop 核心**。数学能力通过既有扩展点接入。

---

## 3. 已锁定的决策

| # | 决策 | 选择 | 理由 |
|---|---|---|---|
| D1 | Lean 环境落点 | **先宿主机，后容器** | 早期迭代速度优先。`factory lean setup` 做 bootstrap；等 T2 工具链稳定后（Phase 2 末）再固化进 `containers/factory/Containerfile` |
| D2 | 验证 benchmark | **Mathlib 消融重建**（自建） | miniF2F 类 benchmark 的 fitness landscape 已饱和平坦，无法区分拓扑优劣。消融重建提供 ground-truth 可 diff 的 **process signal** |
| D3 | Prover 策略 | **可插拔接口，先只接 Claude** | 1 天设计成本换后期零重构。预留 Aristotle / Goedel / Seed-Prover 后端 |
| D4 | 与 upstream 关系 | **加性为主，保持可同步** | 95% 能力落在扩展点；核心只做两处最小 diff |
| D5 | AgentRole 实现方式 | **加 8 行 enum diff**，不用 prompt-override 绕开 | 绕开方案会让 `events.jsonl` / dashboard / `.factory/reviews/` / ACE playbook 全部记录错误的角色名，为省 8 行污染整条可观测性链路不划算 |
| D6 | 消融 benchmark 的时点 | **Phase 2**（3–5 天成本） | 在 `factory lean verify` 可信之前，任何 benchmark 分数都是噪声 |

---

## 4. 架构

### 4.1 分层，以及与 upstream 的关系

所有改动按**可上游性**分三桶，这是全部工作的组织原则：

| 桶 | 内容 | 纪律 | 合并债 |
|---|---|---|---|
| **A · 回馈上游** | T0 MCP 管道：`models.py` 加 `mcp_servers`、`runners/claude.py` 拼 `--mcp-config`、`executor.py` 消费 `AgentNode.tools` | 写成**零数学内容的通用 PR**。`AgentNode.tools` 本就是上游自己留的死字段，把它接活是补上游的债 | ≈0 |
| **B · 最小核心 diff** | `primitives.py:16` `AgentRole` enum + `:39` `DEFAULT_AGENT_POOL`，各加 4 行 | 集中在两个 hunk。upstream 加 role 时会冲突，trivial resolve | 极小 |
| **C · 纯扩展点** | `factory/lean/`（新包）、`workflow/contributed/math_*/`、`agents/prompts/{librarian,architect,prover,auditor}.md`、`eval/languages/lean.py`、`outer_loop/evaluators/lean_evaluator.py`、`benchmarks/configs/*.toml` | 全新文件，永不冲突 | 0 |

先决动作：`git remote add upstream https://github.com/akashgit/remote-factory.git`（当前只有 `origin`）。

### 4.2 Agent roster

刻意压到 4 个新 role。每个有且只有一个清晰职责。

| Role | 对应通用 role | 唯一职责 | 工具 | 模型 / 超时 |
|---|---|---|---|---|
| **Librarian** | researcher | ① **这个结论已经被证过吗？**（文献检索）② **Mathlib 里已经有这条引理吗？**（前提检索） | web search + `lean_leansearch` / `lean_loogle` / `lean_local_search` / `lean_hammer_premise` | sonnet / 600s |
| **Architect** | strategist | 产出与精化 **blueprint**：带依赖声明和 NL 论证的 `sorry` 节点图。输出必须机器可解析（§4.4） | `factory lean check` / `factory lean blueprint` | opus / 1200s |
| **Prover** | builder | 关闭**一个** leaf lemma。并行、worktree 隔离 | 全套 lean-lsp-mcp + LeanHammer（+ 可选外部 prover 后端） | opus / 1800s |
| **Auditor** | code_reviewer | **只做 statement fidelity**：Lean 陈述与自然语言意思是否一致？假设是否 vacuous？结论是否 trivially true？量词/类型是否正确？ | `lean_goal` / `lean_run_code`（反例搜索） | opus / 900s |

保留既有的 **Archivist**，职责扩展为记录 mathlib gap、失败模式、已否证的路径。

**刻意不建的两个 role（YAGNI）**：

- **Formalizer** → 先合并进 Architect。只有当证据表明 Architect 在陈述形式化上系统性犯错时才拆出。
- **Repairer** → 先做成 `GateNode(evaluator_role=ARCHITECT)`，输出 RELOOP verdict 路由。有失败数据后再评估是否拆出。

**关键的信任边界**：proof integrity（`#print axioms` / no sorry / no `native_decide` / 类型匹配）**故意不交给任何 agent**——那是 `FnNode`。见 §4.3 的 T2。

### 4.3 Tool layer（Layer 0，全新）

按"下游全依赖它"排序。

#### T0 — Runner 的 MCP 管道（桶 A，**阻塞点**）

| 项 | 内容 |
|---|---|
| **做什么** | 让 workflow 图能声明"这个 AgentNode 可以用哪些 MCP server 的哪些工具"，并真正传给 Claude Code 子进程 |
| **怎么用** | `AgentNode(tools=["mcp__lean-lsp__lean_goal", ...])` → executor 解析 → runner 生成 `.mcp.json` 并拼 `--mcp-config` + `--allowedTools` |
| **依赖** | 无。这是最底层 |
| **改动** | `factory/models.py`（`AgentRunRequest` 加 `mcp_servers: dict`）；`factory/runners/claude.py:96`（`build_command` 拼参数、写临时 `.mcp.json`）；`factory/workflow/executor.py`（消费 `AgentNode.tools`） |

#### T1 — 可复现的 Lean 环境（桶 C）

| 项 | 内容 |
|---|---|
| **做什么** | `factory lean setup` 在宿主机 bootstrap：`elan` + 钉死 toolchain + Lake 项目**钉死 mathlib commit** + `lake exe cache get` + 预热 `.lake` + 注册 lean-lsp-mcp |
| **怎么用** | 一次性运行；产出一个 agent 可直接工作的 Lean 项目根 |
| **依赖** | 无 |

两个**不可妥协**的属性：

1. **mathlib rev 必须钉死。** 浮动的 mathlib 让所有跨实验对比失效——而跨实验对比是这个 factory 的全部前提（`.factory/results.tsv` 的每一行都假设环境可比）。
2. **cache 必须预热。** 冷编译 mathlib 1 小时起；agent 每次冷启动都编译是不可接受的。

#### T2 — `factory lean` CLI 子命令组（桶 C，确定性工具）

这些是 `FnNode` / `GateNode` 的实体。**全部输出结构化 JSON + 有意义的 exit code。**

| 命令 | 输出 | 用途 | 落地 phase |
|---|---|---|---|
| `factory lean check <file>` | JSON：errors / warnings / sorries / 逐声明状态 | 通用健康检查 | **0** |
| **`factory lean verify <file> <decl>`** | **exit code + JSON** | **整个系统最重要的工具**，见下 | **0** |
| `factory lean goal <file>:<line>:<col>` | goal state | 调试 / gate 反馈 | **0** |
| `factory lean sorries <file>` | leaf 声明列表 | 驱动 `ForkNode` 的 fan-out | 2 |
| `factory lean blueprint <file>` | 依赖 DAG（JSON） | **agent 输出 → workflow graph 的桥** | 2 |
| `factory lean search <query>` | 统一检索出口 | LeanSearch / Loogle / premise | 1（Phase 0 期间 Librarian 直接用 lean-lsp-mcp 的检索工具） |

**`factory lean verify` 的判定契约**（这是全系统的信任根）：

一个声明 **PASS** 当且仅当以下**全部**成立：

1. 声明本身及其传递依赖中**不含 `sorry`**（含 synthetic sorry）
2. `#print axioms <decl>` 的结果 ⊆ `{propext, Quot.sound, Classical.choice}`
3. 未使用 `native_decide`（它把 TCB 从内核扩张到整个编译器；已知 codegen bug 实际产生过 `False` 的证明）

   > **实测修正（2026-08-25）**：早期资料称 `native_decide` 会以公理 `Lean.ofReduceBool` 出现。**Lean 4.33.1 上并非如此** —— 它每次使用铸造一个逐声明生成的公理 `<decl>._native.native_decide.ax_N_M`。这正是第 2 条必须是**白名单**而非黑名单的原因：白名单不需要预测生成名，黑名单会随 Lean 版本静默失效。详见 `docs/superpowers/notes/2026-08-25-lean-env-spike.md`。
4. 声明未标记 `unsafe` / `partial` / `@[implemented_by]`
5. 声明的**类型与目标陈述逐字匹配**（防止证明了一个更弱的、被偷偷改写过的命题）

任何一条不满足即 **FAIL**，并输出违反的具体条目。**这个判定永远不接受 agent 的自我报告。**

背景：Lean < 4.20 的 `apply?` 前端 bug 曾让声明绕过内核验证且不触发 "declaration uses sorry" 警告；研究者已归纳出 9 类 LLM 作弊模式；`comparator` / `verify_proof` 是社区的对应方案，上述白名单与其一致。

#### T3 — 打分接入（桶 C）

- `factory/eval/languages/lean.py`——把 Lean 项目接入既有的 hygiene 维度体系（现有 python/go/node/rust 的同构物）
- `factory/outer_loop/evaluators/lean_evaluator.py`——供 outer loop 使用（现有 exact_match / exit_code / json / pytest 的同构物）

#### T4 — Benchmark 配置（桶 C）

`benchmarks/configs/{minif2f,mathlib-ablation}.toml`，参照既有的 `aime.toml` 格式。

### 4.4 Blueprint 文件格式（核心抽象）

blueprint 是**单个 Lean 文件**，同时是形式化骨架和自然语言证明 DAG，是所有 agent 的 system of record。每个节点是一个 Lean 声明，元数据放在结构化 doc-comment 里：

```lean
/-- @blueprint
id: sum_pos_of_pos
depends: [add_pos_left, foo_aux]
status: open          -- open | proved | refuted | blocked
informal: |
  由 x > 0 与 y ≥ 0，直接由加法的单调性得 x + y > 0。
-/
theorem sum_pos_of_pos (x y : ℝ) (hx : 0 < x) (hy : 0 ≤ y) : 0 < x + y := by
  sorry
```

**为什么是 Lean 文件而不是单独的 JSON/YAML**：因为它必须**始终可编译**。陈述写错了、类型不对、依赖循环——这些在 `lake build` 那一刻就暴露，而不是等到某个 agent 去读一个和代码脱节的元数据文件。blueprint 的一致性由 Lean 编译器免费保证。

`factory lean blueprint <file>` 解析这些 doc-comment，产出 DAG JSON；`factory lean sorries <file>` 从 DAG 中取出当前的 **dynamic leaves**（所有依赖已 proved、自身仍 open 的节点），驱动并行 fan-out。

### 4.5 Workflow 图（渐进三阶）

```
math-prove（Phase 0 交付，单定理基线）
  librarian → prover → gate_verify(fn) → archive
                ↑__________|  RELOOP ≤3
```

```
math-blueprint（Phase 2，核心）
  librarian → architect → gate_fidelity(Auditor)     ← fidelity first
                  ↑___________|  RELOOP
                              ↓ PROCEED
              fn_extract_leaves → SubgraphFork(worktree, N leaves)
                                        ↓
                              [prover → gate_verify(fn)] × N
                                        ↓
                                     Join → gate_progress
                                        ↓ 仍有 sorry
                                   RELOOP → architect（失败引理反向驱动 blueprint 精化）
                                        ↓ 全绿
                              fn_final_verify → archive(mathlib gaps)
```

```
math-research（Phase 3，Tier 2 目标）
  math-blueprint + 强制前置 prior-art gate + 跨 session blueprint 持久化
```

**"fidelity first" 的必要性**：LeanMarathon 明确指出，先用 adversarial review 稳定陈述忠实度、再进入并行证明消解，是对抗 "statements drift / dependencies tangle / context decays / local repairs corrupt distant work" 的关键。如果顺序反了，你会并行地证明一堆错误的引理，然后全部作废。

### 4.6 Prover 可插拔接口（D3）

窄接口，第一版只有 Claude 后端：

```
输入:  goal state + 可用前提 + 时间/成本预算
输出:  Lean 证明文本  |  FAILED(reason)
       reason ∈ { TACTICS_EXHAUSTED   -- tactic 都试遍了
                , MISSING_PREMISE     -- 缺一条不存在于 Mathlib 的引理
                , STATEMENT_SUSPECT   -- 陈述本身可能是错的
                , NEEDS_DECOMPOSITION -- 太大，需要再拆
                , TIMEOUT }
```

**失败原因分类是 RELOOP 的路由依据**：`MISSING_PREMISE` → Librarian；`STATEMENT_SUSPECT` → Auditor；`NEEDS_DECOMPOSITION` → Architect。

**这个分类不能让 prover 自己随便说**，必须带证据：`STATEMENT_SUSPECT` 必须附一个反例候选或一个具体的矛盾推导；`MISSING_PREMISE` 必须附它检索过的查询与空结果。无证据的分类降级为 `TACTICS_EXHAUSTED`。

---

## 5. Mathlib 消融 benchmark（D2 / D6）

### 5.1 构造

取一个在 Lean 项目（Mathlib 或 formal-conjectures）中**已被完整证明**的目标定理 T：

1. 计算 T 在**项目内**（非 core Mathlib）的依赖闭包
2. 选取最近的 N 个本地引理进行消融
3. 保留 T 的陈述 + 其非形式化来源（论文/教材段落）

**两种模式**：

| 模式 | 操作 | 测什么 | 用途 |
|---|---|---|---|
| **Fill**（易） | 保留引理**陈述**，只删证明 | 纯 proof search | Phase 0/1 冒烟 |
| **Rebuild**（难）★ | **整条引理声明删掉**，只留 T 的陈述 | blueprint 构造能力 | **真正的 benchmark** |

**难度旋钮**：N = 被消融的引理数。从 N=3 起步，拉到 N=50。

### 5.2 评分（四轴）

| 轴 | 指标 | 来源 | 性质 |
|---|---|---|---|
| **正确性** | T 是否通过 `factory lean verify` | T2 | 二值，硬门。不过此门则其余轴不计分 |
| **结构** | 产出 blueprint DAG 与 ground-truth DAG 的 graph edit distance | 泛化 `factory/outer_loop/similarity.py` | **process signal** |
| **效率** | cost per verified theorem、wall-clock、prover 调用数、RELOOP 次数 | events.jsonl + 成本日志 | ← **非饱和轴，outer loop 真正能优化的** |
| **卫生** | 公理集、残留 sorry 数、Auditor 抓到的 vacuous 引理数 | T2 + Auditor | 质量护栏 |

`similarity.py:51` 的 `graph_edit_distance(w1: Workflow, w2: Workflow)` 签名绑死在 `Workflow` 上，但底层 `_build_nx_graph` + networkx GED 是通用的——复用需要一个小泛化（接受 `nx.DiGraph`），约半天。

### 5.3 污染缓解

1. 优先选**模型 cutoff（2026-05）之后**的 Mathlib commit 或 formal-conjectures 条目
2. 每个实例跑一次 **memorization probe**：无工具直接问模型该定理的证明；逐字复现的实例标记为污染并从计分集剔除
3. 污染率作为 benchmark 元数据一并报告——**不隐藏**

---

## 6. Roadmap

| Phase | 周 | 内容 | Exit criterion（可验证） |
|---|---|---|---|
| **0 · 地基** ★本 spec 的实施范围 | 0–2 | T0 MCP 管道、T1 环境、T2 `check`/`verify`/`goal`、4 个 role、`math-prove` workflow | ① 一个 AgentNode 端到端证出一条 trivial lemma 并通过 `factory lean verify`；② **注入 `sorry` / `native_decide` 的作弊证明被 gate 拒绝**——负向测试与正向同等重要 |
| **1 · 单定理基线** | 2–5 | 在 miniF2F/ProofNet 子集上跑 `math-prove`。**目的不是刷分，是打通基础设施 + 建立自己的成本基线** | pass rate 落在已发表单模型基线 ±10pt 内，**且记录了 cost per verified theorem** |
| **2 · Blueprint 引擎** | 5–10 | `factory lean blueprint` 解析器、`math-blueprint` workflow、消融 benchmark、环境固化进 Containerfile | 从陈述重建一个 20–50 引理的 blueprint，zero sorry，公理全白名单，分解结构与 ground truth 可 diff |
| **3 · 长程 + 前沿纪律** | 10–16 | Librarian 文献检索臂设为强制前置 gate；跨 session blueprint 持久化；mathlib-gap 追踪 | 在**已解决但结果对模型 held-out** 的 formal-conjectures 条目上独立重现解法 |
| **4 · Outer loop** | 16+ | 在数学拓扑上跑 MAP-Elites——**到这里 fitness landscape 才终于不平坦** | 演化出的拓扑在消融 benchmark 上稳定超过手写 baseline |

### 6.1 关于 Tier 2 / Tier 3

**Tier 2**（formal-conjectures 的 ~240 个 Erdős 问题、OEIS 492 条、Collatz/Goldbach/Twin Primes）是 Phase 3/4 的自然延伸，不需要单独的架构。

**Tier 3（千禧年问题）不是 milestone，是副产品。** 用户自己的清单已经点出了要害：Riemann / BSD / Hodge / Yang-Mills 的注记是 "**Mathlib gaps remain**"——对这些问题，瓶颈根本不是证明搜索，是 **Mathlib 里连相关对象都没有**。

因此本项目通往 Tier 3 的**唯一诚实路径**，是把目标重构为：**系统性地填补 Mathlib 空白**。这是 well-defined 的任务（陈述 → 证明 → 通过 CI → 可能真的上游合并），有清晰的增量评分，且它本身就是高价值产出。

先让问题变得可陈述，再谈可证明。

---

## 7. 失败模式与错误处理

| 失败模式 | 现象 | 处理 |
|---|---|---|
| **作弊证明** | agent 用 `sorry` / `native_decide` / 改写陈述骗过验证 | `factory lean verify` 的 5 条硬判定（§4.3）。**负向测试是 Phase 0 的 exit criterion 之一** |
| **陈述漂移** | 分解出的引理陈述与原意不符，整棵子树"绿但无意义" | `gate_fidelity(Auditor)` 前置于任何证明工作；Auditor 专职且只职于此 |
| **重复劳动** | 花几百刀证一个 1987 年就有的结论 | Librarian 的文献检索臂。2026 年多起被广泛报道的 "AI 解出 Erdős 问题" 事后被发现是 sophisticated literature search，这不是假想风险 |
| **dead-end 循环** | 递归分解在错误路径上无限打转 | blueprint 的全局精化（失败引理反向驱动 Architect）而非纯递归分解——Goedel-Architect 明确指出这是关键区别 |
| **环境漂移** | mathlib 版本变动导致跨实验分数不可比 | mathlib rev 钉死（§4.3 T1），且写入每条实验记录 |
| **上下文衰减** | 长程运行中 agent 忘记早期决策 | blueprint 文件是唯一 system of record；每个 leaf 在独立 worktree 中作为短事务处理（"many local, recoverable, parallel transactions"） |
| **agent 连续失败** | MCP 或环境坏了，agent 全部空转 | 复用既有的 `ConsecutiveAgentFailureError`（阈值 2） |

---

## 8. 测试策略

| 层 | 内容 |
|---|---|
| **单元** | `factory lean` 各子命令的解析/输出契约；blueprint doc-comment 解析器（含畸形输入）；MCP 配置生成 |
| **负向（关键）** | 喂 `factory lean verify` 一组**已知作弊样本**：含 `sorry`、含 `native_decide`、用非白名单公理、`unsafe`、类型被偷偷改写。**全部必须被拒**。这组样本是回归资产，随每个新发现的作弊模式增长 |
| **图结构** | `math_prove/test_workflow.py`：节点数/类型、`validate_graph()`、边与 RELOOP 条件、trigger 行为、`register_all()` 注册、meta 完整性（照 `contributed/README.md` 的 7 步契约） |
| **集成** | 一条已知定理端到端跑通；同一条注入 `sorry` 后必须被 gate 拒 |
| **CI** | `factory workflow lint-contributed` 必须通过；`ruff check .`；`mypy factory/` |

Lean 相关测试需要环境，标记为 `@pytest.mark.slow` 或 `e2e`（仓库已有这两个 marker），默认 CI 跳过，本地/nightly 跑。

---

## 9. 风险

### 9.1 "formal problem" 不豁免自动形式化风险

顶层陈述是给定的（formal-conjectures 已形式化），这确实消除了顶层的语义漂移。**但风险不是消失，是转移了**：你分解出的**每一条引理都是一次自动形式化行为**。一条微妙写错的引理陈述会让整棵子树"编译通过但数学上无意义"。

这正是 Auditor 必须存在、且必须**前置**于所有证明工作的原因。这是本设计中最容易被低估的风险。

### 9.2 消融 benchmark 本身是要维护的软件

构造器 + 评分器 + 实例集，约 3–5 天，且需要持续维护（mathlib 升级会让实例失效）。**已接受**，放在 Phase 2（D6）——因为在 `factory lean verify` 可信之前，任何 benchmark 分数都是噪声。

### 9.3 环境体量

mathlib 预热 cache 的磁盘占用与冷启动时长目前是**未测量的**。由 Phase 0 的环境 spike 测定，其结果直接决定 Phase 2 末尾固化进容器镜像时的形态（是否需要分层缓存、镜像是否会大到不可接受）。

### 9.4 竞赛 benchmark 的天花板效应可能复现在消融 benchmark 上

如果消融 N 取得太小，消融 benchmark 也会饱和。缓解：N 可连续调节，且效率轴（cost/wall-clock）天然非饱和。若发现 N=50 仍饱和，说明该升级到 Tier 2 真题。

### 9.5 与 upstream 的长期分歧

桶 B 的 enum diff 会在 upstream 新增 role 时冲突。缓解：冲突集中在两个 hunk，trivial resolve；且桶 A 的 MCP 管道若被上游接纳，长期合并债进一步下降。

---

## 10. 本 spec 覆盖的实施范围

整个 roadmap（Phase 0–4）远超单个实施计划的容量。**紧接着的实施计划只覆盖 Phase 0**：

```
0. git remote add upstream
1. 环境 spike（半天，throwaway，产出测量数字）
2. T0 · MCP 管道（桶 A，写成可上游的干净 PR）
3. T1 · factory lean setup（宿主机 bootstrap，钉死 mathlib rev）
4. T2 · factory lean check / verify / goal（★ negative test 优先；sorries/blueprint/search 留到 Phase 1–2）
5. 4 个新 AgentRole + prompts（桶 B 的 8 行 + 桶 C 的 4 个 md）
6. contributed/math_prove/ 第一个 workflow
7. 端到端冒烟（正向 + 注入 sorry 的负向）
```

Phase 1–4 各自在其开始前走独立的 spec → plan → implementation 循环。

---

## 参考

- [LeanMarathon: Toward Reliable AI Co-Mathematicians through Long-Horizon Lean Autoformalization (2606.05400)](https://arxiv.org/pdf/2606.05400)
- [Goedel-Architect: Streamlining Formal Theorem Proving with Blueprint Generation and Refinement (2606.06468)](https://arxiv.org/abs/2606.06468)
- [From Solvers to Research: LLM-Driven Formal Mathematics at the Research Frontier (2607.07779)](https://arxiv.org/pdf/2607.07779)
- [Faults in Our Formal Benchmarking: Dataset Defects and Evaluation Failures in Lean Theorem Proving (2606.29493)](https://arxiv.org/html/2606.29493v1)
- [Aristotle: IMO-level Automated Theorem Proving (2510.01346)](https://arxiv.org/pdf/2510.01346)
- [Validating a Lean Proof — Lean Reference Manual](https://lean-lang.org/doc/reference/latest/ValidatingProofs/)
- [AI contributions to Erdős problems (teorth/erdosproblems wiki)](https://github.com/teorth/erdosproblems/wiki/AI-contributions-to-Erd%C5%91s-problems)
- [google-deepmind/formal-conjectures](https://github.com/google-deepmind/formal-conjectures)
- [oOo0oOo/lean-lsp-mcp](https://github.com/oOo0oOo/lean-lsp-mcp)
- [LeanHammer](https://cmu-l3.github.io/lean-hammer/)
- [LeanSearch v2: Global Premise Retrieval for Lean 4 Theorem Proving (2605.13137)](https://arxiv.org/html/2605.13137v2)
- [Pantograph (2410.16429)](https://arxiv.org/html/2410.16429)
