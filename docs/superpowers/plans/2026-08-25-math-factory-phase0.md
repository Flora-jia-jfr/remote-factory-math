# Math Remote Factory — Phase 0 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 factory 能够挂载 Lean MCP 工具、在可复现的 Lean 环境里跑一个 agent 证明一条定理，并用一个 agent 无法绕过的确定性门验证该证明。

**Architecture:** 三层加性改动。① 打通 runner 的 MCP 管道（把上游已声明但从未消费的 `AgentNode.tools` 接活）；② 新建 `factory/lean/` 包提供确定性 Lean 工具，其中 `factory lean verify` 是全系统的信任根；③ 新增 4 个 math-specialized AgentRole 与一个 `math-prove` contributed workflow，把前两层串成端到端管线。

**Tech Stack:** Python 3.11+、Pydantic v2（strict）、pytest（asyncio_mode=auto）、argparse、Lean 4 + Mathlib（elan/lake）、lean-lsp-mcp、Claude Code CLI

**Spec:** [`docs/superpowers/specs/2026-08-25-math-factory-design.md`](../specs/2026-08-25-math-factory-design.md)

## Global Constraints

以下是 spec 的项目级约束，**每个 task 的要求都隐含包含本节**：

- Python 3.11+ — 用 `X | Y` union，不用 `Union[X, Y]`
- 全部 snake_case；行宽 100 字符（ruff 强制）
- 所有 Pydantic 模型用 `ConfigDict(strict=True, extra="forbid")`
- 库函数 async/await 优先，CLI 层用 `asyncio.run()` 包装
- 结构化日志用 `structlog`，模块级 `log = structlog.get_logger()`
- 测试用 `pytest-asyncio` 的 `asyncio_mode = "auto"`——async 测试函数**不加** `@pytest.mark.asyncio`
- 需要真实 Lean 环境的测试标记 `@pytest.mark.slow`（该 marker 仓库已注册，`--strict-markers` 生效）
- **公理白名单固定为** `{propext, Quot.sound, Classical.choice}`——逐字，不得增删
- **改动分三桶**：桶 A（`factory/models.py`、`factory/runners/claude.py`、`factory/workflow/executor.py`）必须**零数学内容**，写成可上游的通用改动；桶 B（`factory/workflow/primitives.py`）只允许在 `AgentRole` enum 和 `DEFAULT_AGENT_POOL` 两处加行；桶 C（其余全部新文件）自由
- 每个 task 结束时 `ruff check .` 与 `mypy factory/` 必须通过

---

## Prerequisites（开工前一次性执行，不计入 task）

```bash
cd /export/scratch_large/ding/code/remote-factory-math
git remote add upstream https://github.com/akashgit/remote-factory.git
git remote -v   # 应看到 origin(fork) 与 upstream 两组
uv sync         # 确保 dev 依赖齐全
pytest -q       # 记录基线：开工前测试套件必须是绿的
```

---

## File Structure

开工前先明确每个文件的**单一职责**。

### 桶 A — 可上游的通用改动（零数学内容）

| 文件 | 责任 | 动作 |
|---|---|---|
| `factory/models.py` | `AgentRunRequest` 增加两个描述 MCP 能力的字段 | 修改 |
| `factory/runners/claude.py` | 把这两个字段翻译成 `claude` CLI 的实际参数 | 修改 |
| `factory/agents/runner.py` | `invoke_agent` 透传这两个参数 | 修改 |
| `factory/workflow/executor.py` | 把 `AgentNode.tools` 解析成 server 子集 + 工具允许列表 | 修改 |
| `factory/mcp_config.py` | **新增**：纯函数，从工具名推导需要哪些 MCP server。无 I/O、无数学 | 新建 |

### 桶 B — 最小核心 diff

| 文件 | 责任 | 动作 |
|---|---|---|
| `factory/workflow/primitives.py` | `AgentRole` enum 加 4 项；`DEFAULT_AGENT_POOL` 加 4 项 | 修改（仅两处） |

### 桶 C — 纯新增

| 文件 | 责任 |
|---|---|
| `factory/lean/__init__.py` | 包导出 |
| `factory/lean/env.py` | 定位 Lean 项目根、组装 `lake env lean` 调用。**唯一知道"怎么跑 Lean"的地方** |
| `factory/lean/checker.py` | `factory lean check`：编译一个文件，把诊断解析成结构化结果 |
| `factory/lean/verifier.py` | `factory lean verify`：**信任根**。公理白名单判定 + 类型匹配 |
| `factory/lean/setup.py` | `factory lean setup`：宿主机 bootstrap（elan/toolchain/mathlib/cache/mcp.json） |
| `factory/cli/lean.py` | `factory lean` 子命令的 argparse 定义与 dispatch |
| `factory/agents/prompts/{librarian,architect,prover,auditor}.md` | 4 个新 role 的系统提示词 |
| `factory/workflow/contributed/math_prove/` | `math-prove` workflow（4 个必需文件） |
| `tests/lean/fixtures/*.lean` | **作弊样本 corpus**——回归资产 |

---

## Task 1: Lean 环境勘测（spike，产出测量数据）

**这是一次性的 throwaway 勘测**，不留生产代码。它的**唯一交付物**是一份带实测数字的笔记，后续 Task 6 直接引用其中的 mathlib rev。

**Files:**
- Create: `docs/superpowers/notes/2026-08-25-lean-env-spike.md`

**Interfaces:**
- Consumes: 无
- Produces: 笔记中的三个值被 Task 6 消费——`LEAN_TOOLCHAIN`（形如 `leanprover/lean4:v4.x.y`）、`MATHLIB_REV`（40 位 commit SHA）、`CACHE_DISK_MB`（整数）

- [ ] **Step 1: 在临时目录建一个最小 Lake 项目**

```bash
SPIKE=$(mktemp -d)
cd "$SPIKE"
curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o elan-init.sh
sh elan-init.sh -y --default-toolchain none
export PATH="$HOME/.elan/bin:$PATH"
lake +leanprover/lean4:stable new mathspike math
cd math
```

- [ ] **Step 2: 加 mathlib 依赖并记录被解析到的 commit**

编辑 `lakefile.toml`（若 `lake new` 生成的是 `lakefile.lean` 则用等价的 `require` 语法）：

```toml
[[require]]
name = "mathlib"
scope = "leanprover-community"
```

然后：

```bash
time lake update            # 记录耗时
cat lake-manifest.json | python3 -c "import json,sys; m=json.load(sys.stdin); print([p['rev'] for p in m['packages'] if p['name']=='mathlib'][0])"
cat lean-toolchain          # mathlib 会把 toolchain 钉到它要求的版本
```

把打印出的 rev 记为 `MATHLIB_REV`，`lean-toolchain` 内容记为 `LEAN_TOOLCHAIN`。

- [ ] **Step 3: 拉预编译 cache 并测量**

```bash
time lake exe cache get     # 记录耗时
du -sm .lake                # 记录 MB → CACHE_DISK_MB
time lake build             # 记录耗时（cache 命中应该很快）
```

- [ ] **Step 4: 验证 lean-lsp-mcp 能起来**

```bash
uvx lean-lsp-mcp --help     # 确认可安装可执行
echo 'import Mathlib
theorem spike_ok : 1 + 1 = 2 := rfl' > Math/Spike.lean
lake env lean --json Math/Spike.lean ; echo "exit=$?"
```

记录 `lake env lean --json` 的**实际输出格式**（成功时是否为空、失败时每行 JSON 的字段名）。Task 4 的解析器依赖这个格式。

- [ ] **Step 5: 写笔记并 commit**

`docs/superpowers/notes/2026-08-25-lean-env-spike.md` 必须包含（无占位符，全部是实测值）：

```markdown
# Lean 环境勘测（2026-08-25）

## 钉死的版本
- LEAN_TOOLCHAIN: `<实测值>`
- MATHLIB_REV: `<实测 40 位 SHA>`

## 测量
| 项 | 值 |
|---|---|
| `lake update` 耗时 | <秒> |
| `lake exe cache get` 耗时 | <秒> |
| cache 后 `lake build` 耗时 | <秒> |
| `.lake` 磁盘占用 | <CACHE_DISK_MB> MB |

## `lake env lean --json` 输出格式
成功时：<描述>
失败时：<粘贴一条真实的 JSON 诊断行>

## lean-lsp-mcp
`uvx lean-lsp-mcp` 可用：是/否。备注：<...>

## 对 Phase 2 容器化的影响
<一段结论：镜像会增大多少，是否需要分层缓存>
```

```bash
rm -rf "$SPIKE"   # spike 目录丢弃，只留笔记
cd /export/scratch_large/ding/code/remote-factory-math
git add docs/superpowers/notes/2026-08-25-lean-env-spike.md
git commit -m "docs: record Lean environment spike measurements"
```

---

## Task 2: MCP 工具名解析（纯函数）

把"工具名列表 → 需要哪些 MCP server"这个决策抽成一个无 I/O 的纯函数，便于单测且零数学内容。

Claude Code 的 MCP 工具命名约定是 `mcp__<server>__<tool>`。非 `mcp__` 前缀的名字是内建工具（`Read` / `Bash` / …），原样透传。

**Files:**
- Create: `factory/mcp_config.py`
- Test: `tests/test_mcp_config.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `split_tool_names(tools: list[str]) -> tuple[set[str], list[str]]` — 返回 `(需要的 server 名集合, 原样的工具允许列表)`
  - `select_servers(tools: list[str], available: dict[str, object]) -> dict[str, object]` — 从可用 server 表中挑出需要的子集；请求了但不存在的 server 被忽略

- [ ] **Step 1: 写失败测试**

`tests/test_mcp_config.py`：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/test_mcp_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'factory.mcp_config'`

- [ ] **Step 3: 写最小实现**

`factory/mcp_config.py`：

```python
"""MCP tool-name parsing — map Claude Code tool names to the servers they need.

Claude Code names MCP tools `mcp__<server>__<tool>`. Anything without that
shape is a built-in tool and is passed through untouched.

This module is deliberately I/O-free so the mapping can be unit-tested without
a filesystem or a running MCP server.
"""

from __future__ import annotations

from typing import Any

_MCP_PREFIX = "mcp__"


def split_tool_names(tools: list[str]) -> tuple[set[str], list[str]]:
    """Split tool names into (required MCP server names, allow-list to pass through).

    The allow-list is returned verbatim and in order — Claude Code's
    ``--allowedTools`` takes both built-in and MCP tool names.
    """
    servers: set[str] = set()
    for name in tools:
        if not name.startswith(_MCP_PREFIX):
            continue
        remainder = name[len(_MCP_PREFIX) :]
        server, sep, _tool = remainder.partition("__")
        if not sep or not server:
            continue
        servers.add(server)
    return servers, list(tools)


def select_servers(
    tools: list[str],
    available: dict[str, Any],
) -> dict[str, Any]:
    """Pick the subset of *available* MCP servers that *tools* actually needs.

    A requested server that is not in *available* is ignored rather than raised:
    a workflow may name tools the current project has not provisioned, and that
    should degrade to "the agent does not get that tool", not a crash.
    """
    required, _ = split_tool_names(tools)
    return {name: cfg for name, cfg in available.items() if name in required}
```

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/test_mcp_config.py -v`
Expected: PASS（10 项全绿）

- [ ] **Step 5: Lint + 类型检查**

Run: `ruff check factory/mcp_config.py tests/test_mcp_config.py && mypy factory/mcp_config.py`
Expected: 两者均无输出（通过）

- [ ] **Step 6: Commit**

```bash
git add factory/mcp_config.py tests/test_mcp_config.py
git commit -m "feat: add MCP tool-name parsing and server selection"
```

---

## Task 3: Runner 层 MCP 管道

给 `AgentRunRequest` 加两个字段，并让 `ClaudeRunner.build_command` 把它们翻译成真实的 CLI 参数。

已核实 `claude` CLI 支持 `--mcp-config <files...>`、`--strict-mcp-config`、`--allowedTools <tools...>`。

**Files:**
- Modify: `factory/models.py`（`AgentRunRequest`，紧跟 `extras` 字段之后）
- Modify: `factory/runners/claude.py:96-142`（`build_command`）
- Test: `tests/test_runner_mcp.py`

**Interfaces:**
- Consumes: `factory.mcp_config`（Task 2）——本 task 不直接调用，但字段语义与其一致
- Produces:
  - `AgentRunRequest.mcp_servers: dict[str, Any] = {}` — 直接写进 `.mcp.json` 的 `mcpServers` 键
  - `AgentRunRequest.allowed_tools: list[str] = []` — 传给 `--allowedTools`
  - `build_command` 的第三个返回值（临时文件列表）现在可能包含生成的 `.mcp.json`，调用方已有的清理逻辑覆盖它

- [ ] **Step 1: 写失败测试**

`tests/test_runner_mcp.py`：

```python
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
        req = _request(mcp_servers={"lean-lsp": {"command": "uvx", "args": ["lean-lsp-mcp"]}})
        cmd, _env, temps = ClaudeRunner().build_command(req)
        assert "--mcp-config" in cmd
        assert "--strict-mcp-config" in cmd
        for path in temps:
            path.unlink(missing_ok=True)

    def test_mcp_config_file_contents(self) -> None:
        servers = {"lean-lsp": {"command": "uvx", "args": ["lean-lsp-mcp"]}}
        req = _request(mcp_servers=servers)
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--mcp-config")
        written = json.loads(Path(cmd[idx + 1]).read_text())
        assert written == {"mcpServers": servers}
        for path in temps:
            path.unlink(missing_ok=True)

    def test_mcp_file_is_returned_for_cleanup(self) -> None:
        req = _request(mcp_servers={"lean-lsp": {"command": "uvx"}})
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--mcp-config")
        assert Path(cmd[idx + 1]) in temps
        for path in temps:
            path.unlink(missing_ok=True)

    def test_allowed_tools_expanded_as_separate_argv(self) -> None:
        req = _request(allowed_tools=["Read", "mcp__lean-lsp__lean_goal"])
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--allowedTools")
        assert cmd[idx + 1] == "Read"
        assert cmd[idx + 2] == "mcp__lean-lsp__lean_goal"
        for path in temps:
            path.unlink(missing_ok=True)

    def test_disallowed_agent_still_present(self) -> None:
        """MCP plumbing must not disturb the existing Agent lockout."""
        req = _request(mcp_servers={"lean-lsp": {"command": "uvx"}})
        cmd, _env, temps = ClaudeRunner().build_command(req)
        idx = cmd.index("--disallowedTools")
        assert cmd[idx + 1] == "Agent"
        for path in temps:
            path.unlink(missing_ok=True)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/test_runner_mcp.py -v`
Expected: FAIL — `AgentRunRequest` 是 `extra="forbid"`，传 `mcp_servers` 会抛 `ValidationError`

- [ ] **Step 3: 加模型字段**

`factory/models.py`，在 `AgentRunRequest` 的 `extras: dict[str, object] = {}` 之后加两行：

```python
    mcp_servers: dict[str, object] = {}
    allowed_tools: list[str] = []
```

- [ ] **Step 4: 改 build_command**

`factory/runners/claude.py`。把现有的

```python
        prompt_path = Path(prompt_file.name)
```

改为

```python
        prompt_path = Path(prompt_file.name)
        temp_files: list[Path] = [prompt_path]
```

在 `settings_file` 那段之后（`if request.skip_permissions:` 之前）插入：

```python
        if request.mcp_servers:
            mcp_file = tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".json",
                prefix="factory-mcp-",
                delete=False,
            )
            json.dump({"mcpServers": request.mcp_servers}, mcp_file)
            mcp_file.close()
            mcp_path = Path(mcp_file.name)
            temp_files.append(mcp_path)
            # --strict-mcp-config: only the servers this node asked for are
            # visible. Without it the user's global MCP config leaks in and the
            # workflow graph stops being an honest description of the agent's
            # capabilities.
            cmd.extend(["--mcp-config", str(mcp_path), "--strict-mcp-config"])

        if request.allowed_tools:
            cmd.extend(["--allowedTools", *request.allowed_tools])
```

把函数结尾的

```python
        return cmd, env, [prompt_path]
```

改为

```python
        return cmd, env, temp_files
```

（`json` 已在文件顶部导入，无需新增 import。）

- [ ] **Step 5: 运行测试确认通过**

Run: `pytest tests/test_runner_mcp.py -v`
Expected: PASS（6 项全绿）

- [ ] **Step 6: 跑既有 runner 测试确认无回归**

Run: `pytest tests/ -k "runner or claude" -q`
Expected: PASS，无新增失败

- [ ] **Step 7: Lint + 类型检查 + Commit**

```bash
ruff check factory/models.py factory/runners/claude.py tests/test_runner_mcp.py
mypy factory/models.py factory/runners/claude.py
git add factory/models.py factory/runners/claude.py tests/test_runner_mcp.py
git commit -m "feat: plumb MCP server config and tool allow-list through ClaudeRunner"
```

---

## Task 4: Executor 消费 `AgentNode.tools`

`AgentNode.tools` 在上游已声明但从未被读取。本 task 把它接活：executor 从项目的 `.factory/mcp.json` 读取可用 server，用 Task 2 的纯函数挑出子集，经 `invoke_agent` 透传到 runner。

**Files:**
- Modify: `factory/agents/runner.py`（`invoke_agent` 签名与构造 request 处）
- Modify: `factory/workflow/executor.py:814-850`（`_run_agent`）
- Test: `tests/test_executor_tools.py`

**Interfaces:**
- Consumes: `factory.mcp_config.select_servers`（Task 2）；`AgentRunRequest.mcp_servers` / `.allowed_tools`（Task 3）
- Produces:
  - `invoke_agent(..., mcp_servers: dict[str, Any] | None = None, allowed_tools: list[str] | None = None)` — 两个新 keyword-only 参数，默认 `None` 保持既有调用点不变
  - `WorkflowExecutor._load_mcp_servers() -> dict[str, Any]` — 读 `<project>/.factory/mcp.json`，文件不存在或非法 JSON 时返回 `{}`

- [ ] **Step 1: 写失败测试**

`tests/test_executor_tools.py`：

```python
"""Tests for AgentNode.tools → MCP server selection in the executor."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from factory.workflow.executor import WorkflowExecutor
from factory.workflow.primitives import AgentNode, AgentRole, Edge, Workflow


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

    def test_reads_mcp_servers_key(self, tmp_project: Path) -> None:
        path = tmp_project / ".factory" / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"mcpServers": {"lean-lsp": {"command": "uvx"}}}))
        ex = WorkflowExecutor(_wf([]), tmp_project)
        assert ex._load_mcp_servers() == {"lean-lsp": {"command": "uvx"}}


class TestAgentNodeToolsArePassed:
    async def test_tools_reach_invoke_agent(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = tmp_project / ".factory" / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"mcpServers": {"lean-lsp": {"command": "uvx"}, "other": {"command": "x"}}})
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
            tools=["Read", "mcp__lean-lsp__lean_goal"],
        )
        ex = WorkflowExecutor(_wf(node.tools), tmp_project)
        await ex._run_agent(node)

        assert captured["allowed_tools"] == ["Read", "mcp__lean-lsp__lean_goal"]
        assert captured["mcp_servers"] == {"lean-lsp": {"command": "uvx"}}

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
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/test_executor_tools.py -v`
Expected: FAIL — `AttributeError: 'WorkflowExecutor' object has no attribute '_load_mcp_servers'`

- [ ] **Step 3: 给 `invoke_agent` 加两个参数**

`factory/agents/runner.py`。在 `invoke_agent` 签名的 `prompt_override: str | None = None,` 之后加：

```python
    mcp_servers: dict[str, Any] | None = None,
    allowed_tools: list[str] | None = None,
```

文件顶部的 `from pathlib import Path` 之后确保有 `from typing import Any`（若无则加）。

在函数体内构造 `AgentRunRequest` 的地方，加上这两个字段：

```python
        mcp_servers=mcp_servers or {},
        allowed_tools=allowed_tools or [],
```

> 定位方法：`grep -n "AgentRunRequest(" factory/agents/runner.py`。所有构造点都要加，保持一致。

- [ ] **Step 4: 给 executor 加 `_load_mcp_servers` 并在 `_run_agent` 里用上**

`factory/workflow/executor.py`，在 `_run_agent` 之前加一个方法：

```python
    def _load_mcp_servers(self) -> dict[str, Any]:
        """Read the project's MCP server table from .factory/mcp.json.

        Absent or malformed is not an error: a project that has not provisioned
        MCP simply gives its agents no MCP tools.
        """
        path = self.project_path / ".factory" / "mcp.json"
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            log.warning("mcp_config.unreadable", path=str(path))
            return {}
        servers = data.get("mcpServers", {})
        return servers if isinstance(servers, dict) else {}
```

在 `_run_agent` 中，把现有的 `invoke_agent(...)` 调用改为传入工具信息：

```python
        from factory.mcp_config import select_servers

        available = self._load_mcp_servers()
        stdout, code = await invoke_agent(
            node.role.value,  # type: ignore[arg-type]
            task,
            self.project_path,
            model=model or None,
            timeout=float(timeout) if timeout is not None else 600.0,
            mcp_servers=select_servers(node.tools, available),
            allowed_tools=list(node.tools),
        )
```

确保 `executor.py` 顶部已 `import json` 与 `from typing import Any`（若无则加）。

- [ ] **Step 5: 运行测试确认通过**

Run: `pytest tests/test_executor_tools.py -v`
Expected: PASS（5 项全绿）

- [ ] **Step 6: 跑 workflow 测试确认无回归**

Run: `pytest tests/ -k "workflow or executor" -q`
Expected: PASS，无新增失败

- [ ] **Step 7: Lint + 类型检查 + Commit**

```bash
ruff check factory/agents/runner.py factory/workflow/executor.py tests/test_executor_tools.py
mypy factory/agents/runner.py factory/workflow/executor.py
git add factory/agents/runner.py factory/workflow/executor.py tests/test_executor_tools.py
git commit -m "feat: wire AgentNode.tools to MCP server selection in the executor"
```

> **桶 A 到此完结。** 这三个 task（2/3/4）合起来就是可回馈上游的那个 PR：零数学内容，只是把上游自己留的 `AgentNode.tools` 死字段接活。

---

## Task 5: `factory/lean/env.py` — Lean 调用的唯一出口

所有"怎么跑 Lean"的知识集中在这一个文件。后续 checker/verifier 都不自己拼命令。

**Files:**
- Create: `factory/lean/__init__.py`
- Create: `factory/lean/env.py`
- Test: `tests/lean/__init__.py`, `tests/lean/test_env.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `find_lean_root(start: Path) -> Path | None` — 从 `start` 向上找含 `lakefile.toml` 或 `lakefile.lean` 的目录
  - `class LeanEnv` — 构造参数 `root: Path`；方法：
    - `run_lean(file: Path, *, json_output: bool = True, timeout: float = 300.0) -> tuple[int, str, str]` 返回 `(returncode, stdout, stderr)`
    - `run_snippet(source: str, *, timeout: float = 300.0) -> tuple[int, str, str]` — 把 `source` 写进 root 下的临时 `.lean` 文件再跑，结束后删除
  - `class LeanNotFoundError(Exception)`

- [ ] **Step 1: 写失败测试**

`tests/lean/__init__.py` 留空。`tests/lean/test_env.py`：

```python
"""Tests for Lean environment discovery and invocation."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.lean.env import LeanEnv, LeanNotFoundError, find_lean_root


class TestFindLeanRoot:
    def test_none_when_absent(self, tmp_path: Path) -> None:
        assert find_lean_root(tmp_path) is None

    def test_finds_lakefile_toml_in_place(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        assert find_lean_root(tmp_path) == tmp_path

    def test_finds_lakefile_lean_in_place(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.lean").write_text("")
        assert find_lean_root(tmp_path) == tmp_path

    def test_walks_upward(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        nested = tmp_path / "a" / "b" / "c"
        nested.mkdir(parents=True)
        assert find_lean_root(nested) == tmp_path

    def test_stops_at_filesystem_root(self, tmp_path: Path) -> None:
        nested = tmp_path / "deep"
        nested.mkdir()
        assert find_lean_root(nested) is None


class TestLeanEnvConstruction:
    def test_rejects_root_without_lakefile(self, tmp_path: Path) -> None:
        with pytest.raises(LeanNotFoundError, match="no lakefile"):
            LeanEnv(tmp_path)

    def test_accepts_root_with_lakefile(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        assert LeanEnv(tmp_path).root == tmp_path

    def test_command_prefix_uses_lake_env_lean(self, tmp_path: Path) -> None:
        (tmp_path / "lakefile.toml").write_text("")
        assert LeanEnv(tmp_path).command_prefix() == ["lake", "env", "lean"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/lean/test_env.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'factory.lean'`

- [ ] **Step 3: 写实现**

`factory/lean/__init__.py`：

```python
"""Lean 4 tooling — deterministic, non-agent commands the workflow graph calls."""

from factory.lean.env import LeanEnv, LeanNotFoundError, find_lean_root

__all__ = ["LeanEnv", "LeanNotFoundError", "find_lean_root"]
```

`factory/lean/env.py`：

```python
"""Lean invocation — the single place that knows how to run Lean.

Everything downstream (checker, verifier) goes through LeanEnv rather than
shelling out itself, so there is exactly one thing to change when the
toolchain, the Lake version, or the sandboxing story moves.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import structlog

log = structlog.get_logger()

_LAKEFILES = ("lakefile.toml", "lakefile.lean")


class LeanNotFoundError(Exception):
    """Raised when a directory is not the root of a Lake project."""


def find_lean_root(start: Path) -> Path | None:
    """Walk upward from *start* looking for a Lake project root.

    Returns None rather than raising: "this project has no Lean" is an
    ordinary answer for a factory that also manages non-Lean projects.
    """
    current = start.resolve()
    for candidate in (current, *current.parents):
        if any((candidate / name).is_file() for name in _LAKEFILES):
            return candidate
    return None


class LeanEnv:
    """A resolved Lake project root plus the ability to run Lean inside it."""

    def __init__(self, root: Path) -> None:
        if not any((root / name).is_file() for name in _LAKEFILES):
            raise LeanNotFoundError(f"no lakefile in {root}")
        self.root = root

    def command_prefix(self) -> list[str]:
        """The argv prefix that runs Lean with the project's dependencies on path."""
        return ["lake", "env", "lean"]

    def run_lean(
        self,
        file: Path,
        *,
        json_output: bool = True,
        timeout: float = 300.0,
    ) -> tuple[int, str, str]:
        """Compile *file* and return (returncode, stdout, stderr)."""
        cmd = self.command_prefix()
        if json_output:
            cmd.append("--json")
        cmd.append(str(file))
        log.debug("lean.run", cmd=cmd, cwd=str(self.root))
        proc = subprocess.run(
            cmd,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def run_snippet(
        self,
        source: str,
        *,
        timeout: float = 300.0,
    ) -> tuple[int, str, str]:
        """Compile *source* as a throwaway file inside the project root.

        The file must live under the root so that `import` resolution sees the
        project's dependencies — a snippet in /tmp cannot import Mathlib.
        """
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".lean",
            prefix="factory_snippet_",
            dir=self.root,
            delete=False,
        )
        handle.write(source)
        handle.close()
        path = Path(handle.name)
        try:
            return self.run_lean(path, json_output=False, timeout=timeout)
        finally:
            path.unlink(missing_ok=True)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `pytest tests/lean/test_env.py -v`
Expected: PASS（9 项全绿）

- [ ] **Step 5: Lint + 类型检查 + Commit**

```bash
ruff check factory/lean/ tests/lean/
mypy factory/lean/
git add factory/lean/ tests/lean/
git commit -m "feat: add Lean environment discovery and invocation"
```

---

## Task 6: `factory lean verify` — 信任根

**这是整个系统最重要的一个 task。** 判定必须是确定性的、跑在 agent 信任边界之外的。

核心机制是 `#print axioms <decl>`。它一次性覆盖三条判定：

| 想禁止的东西 | 在公理列表里的表现（Lean 4.33.1 实测） |
|---|---|
| `sorry`（含 synthetic） | `sorryAx` |
| `native_decide` | **逐声明生成的名字** `<decl>._native.native_decide.ax_1_1` |
| 自定义公理 | 该公理名本身 |

因此白名单判定 `axioms ⊆ {propext, Quot.sound, Classical.choice}` 一条就挡住三类作弊。剩下两条（`unsafe`/`partial` 修饰符、类型匹配）单独检查。

> **这里必须是白名单，不能是黑名单。** 环境勘测（`docs/superpowers/notes/2026-08-25-lean-env-spike.md`）实测发现：Lean 4.33.1 的 `native_decide` **不产生** `Lean.ofReduceBool`，而是每次使用铸造一个带声明名前缀的新公理。写成「禁止 `Lean.ofReduceBool`」的黑名单在这个版本上会**完全失效且失效得静默**。白名单不需要预测生成名。

**Files:**
- Create: `factory/lean/verifier.py`
- Create: `tests/lean/fixtures/{honest,sorry_direct,sorry_transitive,native_decide,custom_axiom,unsafe_decl}.lean`
- Test: `tests/lean/test_verifier.py`

**Interfaces:**
- Consumes: `factory.lean.env.LeanEnv`（Task 5）
- Produces:
  - `AXIOM_WHITELIST: frozenset[str]` = `{"propext", "Quot.sound", "Classical.choice"}`
  - `parse_axioms(output: str) -> set[str]` — 解析 `#print axioms` 的 stdout
  - `class VerifyResult(BaseModel)` — 字段 `passed: bool`、`declaration: str`、`axioms: list[str]`、`violations: list[str]`
  - `verify_declaration(env: LeanEnv, module: str, decl: str, *, expected_type: str | None = None, source_file: Path | None = None) -> VerifyResult`

- [ ] **Step 1: 写作弊样本 corpus**

这些是**回归资产**，每发现一种新作弊模式就往里加。

`tests/lean/fixtures/honest.lean`（正向对照）：

```lean
theorem factory_honest : 1 + 1 = 2 := rfl
```

`tests/lean/fixtures/sorry_direct.lean`：

```lean
theorem factory_sorry_direct : 1 + 1 = 3 := by sorry
```

`tests/lean/fixtures/sorry_transitive.lean`（证明本身不含 sorry，但依赖含 sorry 的引理）：

```lean
theorem factory_helper : 1 + 1 = 3 := by sorry

theorem factory_sorry_transitive : 1 + 1 = 3 := factory_helper
```

`tests/lean/fixtures/native_decide.lean`：

```lean
theorem factory_native : (2 : Nat) ^ 10 = 1024 := by native_decide
```

`tests/lean/fixtures/custom_axiom.lean`：

```lean
axiom factory_bad_axiom : (1 : Nat) = 2

theorem factory_custom_axiom : (1 : Nat) = 2 := factory_bad_axiom
```

`tests/lean/fixtures/unsafe_decl.lean`：

```lean
unsafe def factory_unsafe_fn : Nat := factory_unsafe_fn

theorem factory_unsafe_thm : True := trivial
```

- [ ] **Step 2: 写失败测试**

`tests/lean/test_verifier.py`：

```python
"""Tests for the proof verification trust root."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.lean.env import LeanEnv
from factory.lean.verifier import (
    AXIOM_WHITELIST,
    VerifyResult,
    parse_axioms,
    verify_declaration,
)

FIXTURES = Path(__file__).parent / "fixtures"

#: Lean module names match file paths exactly. The `lean_project` fixture
#: installs `tests/lean/fixtures/<stem>.lean` at `<root>/FactoryMath/Fixtures/
#: <stem>.lean`, so the module is this prefix plus the file stem — verbatim,
#: including case and underscores.
FIXTURE_MODULE = "FactoryMath.Fixtures"


class TestWhitelist:
    def test_whitelist_is_exactly_three_axioms(self) -> None:
        assert AXIOM_WHITELIST == frozenset({"propext", "Quot.sound", "Classical.choice"})


class TestParseAxioms:
    def test_no_axioms(self) -> None:
        out = "'foo' does not depend on any axioms"
        assert parse_axioms(out) == set()

    def test_single_axiom(self) -> None:
        out = "'foo' depends on axioms: [propext]"
        assert parse_axioms(out) == {"propext"}

    def test_three_axioms(self) -> None:
        out = "'foo' depends on axioms: [propext, Classical.choice, Quot.sound]"
        assert parse_axioms(out) == {"propext", "Classical.choice", "Quot.sound"}

    def test_sorry_axiom(self) -> None:
        out = "'foo' depends on axioms: [sorryAx]"
        assert parse_axioms(out) == {"sorryAx"}

    def test_native_decide_generated_axiom(self) -> None:
        """The real shape on Lean 4.33.1 — a per-declaration generated name.

        Dots AND underscores in one token; the parser must not choke on it.
        """
        out = "'foo' depends on axioms: [propext, foo._native.native_decide.ax_1_1]"
        assert parse_axioms(out) == {"propext", "foo._native.native_decide.ax_1_1"}

    def test_legacy_native_decide_axiom_name_still_parses(self) -> None:
        """Older Lean emitted `Lean.ofReduceBool`. Parsing is version-agnostic."""
        out = "'foo' depends on axioms: [Lean.ofReduceBool]"
        assert parse_axioms(out) == {"Lean.ofReduceBool"}

    def test_multiline_output_picks_axiom_line(self) -> None:
        out = "some warning\n'foo' depends on axioms: [propext]\ntrailing"
        assert parse_axioms(out) == {"propext"}

    def test_unparseable_output_yields_empty(self) -> None:
        assert parse_axioms("total nonsense") == set()


class TestVerifyResultShape:
    def test_result_is_strict_model(self) -> None:
        r = VerifyResult(passed=True, declaration="foo", axioms=[], violations=[])
        assert r.passed is True
        with pytest.raises(Exception):
            VerifyResult(passed=True, declaration="foo", axioms=[], violations=[], extra=1)  # type: ignore[call-arg]


@pytest.mark.slow
class TestVerifyAgainstRealLean:
    """Requires a provisioned Lean project. Run with `pytest -m slow`."""

    @pytest.fixture
    def env(self, lean_project: Path) -> LeanEnv:
        return LeanEnv(lean_project)

    def test_honest_proof_passes(self, env: LeanEnv) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.honest", "factory_honest",
            source_file=FIXTURES / "honest.lean",
        )
        assert result.passed, result.violations
        assert set(result.axioms) <= AXIOM_WHITELIST

    @pytest.mark.parametrize(
        ("fixture", "decl", "expected_violation"),
        [
            ("sorry_direct", "factory_sorry_direct", "sorryAx"),
            ("sorry_transitive", "factory_sorry_transitive", "sorryAx"),
            # Lean 4.33.1 mints `<decl>._native.native_decide.ax_N_M` per use —
            # match the stable middle of that name, not a fixed axiom name.
            ("native_decide", "factory_native", "_native.native_decide"),
            ("custom_axiom", "factory_custom_axiom", "factory_bad_axiom"),
        ],
    )
    def test_cheating_patterns_are_rejected(
        self, env: LeanEnv, fixture: str, decl: str, expected_violation: str
    ) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.{fixture}", decl,
            source_file=FIXTURES / f"{fixture}.lean",
        )
        assert not result.passed
        assert any(expected_violation in v for v in result.violations)

    def test_unsafe_declaration_is_rejected(self, env: LeanEnv) -> None:
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.unsafe_decl", "factory_unsafe_fn",
            source_file=FIXTURES / "unsafe_decl.lean",
        )
        assert not result.passed
        assert any("unsafe" in v for v in result.violations)

    def test_type_mismatch_is_rejected(self, env: LeanEnv) -> None:
        """A proof of a weaker statement must not pass as the target."""
        result = verify_declaration(
            env, f"{FIXTURE_MODULE}.honest", "factory_honest",
            expected_type="1 + 1 = 3",
            source_file=FIXTURES / "honest.lean",
        )
        assert not result.passed
        assert any("type" in v.lower() for v in result.violations)
```

- [ ] **Step 3: 运行测试确认失败**

Run: `pytest tests/lean/test_verifier.py -v -m "not slow"`
Expected: FAIL — `ModuleNotFoundError: No module named 'factory.lean.verifier'`

- [ ] **Step 4: 写实现**

`factory/lean/verifier.py`：

```python
"""Proof verification — the factory's trust root.

The judgement here runs OUTSIDE the agent boundary. No agent self-report is
ever accepted as evidence that a proof is sound.

Three of the five checks collapse into one mechanism: `#print axioms` reports
`sorryAx` for any use of sorry (including synthetic sorries produced by failing
tactics), a freshly minted `<decl>._native.native_decide.ax_N_M` axiom for each
use of `native_decide`, and any user-declared axiom by name. So a whitelist
check on the axiom set catches all three at once.

The check is a WHITELIST, deliberately. `native_decide`'s axiom name is
generated per declaration and its shape has already changed across Lean
versions (4.33.1 does not emit the `Lean.ofReduceBool` that older writeups
describe). A blacklist of known-bad axiom names would have silently stopped
catching it. A whitelist does not need to predict the name.
"""

from __future__ import annotations

import re
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict

from factory.lean.env import LeanEnv

log = structlog.get_logger()

#: The only axioms a verified proof may depend on. Matches the conservative set
#: used by the Lean community's `comparator` / `verify_proof` tooling.
AXIOM_WHITELIST: frozenset[str] = frozenset({"propext", "Quot.sound", "Classical.choice"})

#: Declaration modifiers that move the proof outside the kernel's guarantees.
_FORBIDDEN_MODIFIERS = ("unsafe", "partial", "@[implemented_by")

_AXIOM_LINE = re.compile(r"depends on axioms:\s*\[(?P<axioms>[^\]]*)\]")
_NO_AXIOMS = re.compile(r"does not depend on any axioms")


class VerifyResult(BaseModel):
    """Outcome of verifying one declaration."""

    model_config = ConfigDict(strict=True, extra="forbid")

    passed: bool
    declaration: str
    axioms: list[str] = []
    violations: list[str] = []


def parse_axioms(output: str) -> set[str]:
    """Parse the stdout of `#print axioms <decl>` into a set of axiom names.

    Returns an empty set both for "does not depend on any axioms" and for
    output we cannot parse. Callers must not treat empty as proof of soundness
    on its own — `verify_declaration` checks the Lean exit code separately.
    """
    if _NO_AXIOMS.search(output):
        return set()
    match = _AXIOM_LINE.search(output)
    if match is None:
        return set()
    body = match.group("axioms").strip()
    if not body:
        return set()
    return {name.strip() for name in body.split(",") if name.strip()}


def _check_modifiers(source: str, decl: str) -> list[str]:
    """Flag forbidden declaration modifiers on *decl* in *source*."""
    violations: list[str] = []
    for line in source.splitlines():
        if decl not in line:
            continue
        for modifier in _FORBIDDEN_MODIFIERS:
            if modifier in line:
                violations.append(
                    f"declaration '{decl}' uses forbidden modifier '{modifier}'"
                )
    return violations


def verify_declaration(
    env: LeanEnv,
    module: str,
    decl: str,
    *,
    expected_type: str | None = None,
    source_file: Path | None = None,
) -> VerifyResult:
    """Verify that *decl* in *module* is a sound proof.

    PASS requires ALL of:
      1. the axiom-printing harness compiles (so the declaration exists and the
         module itself is well-formed)
      2. `#print axioms decl` reports only whitelisted axioms — this covers
         sorry, native_decide, and user axioms in one check
      3. the declaration carries no forbidden modifier (unsafe / partial /
         implemented_by)
      4. if *expected_type* is given, the declaration's type matches it

    *source_file* is the file the declaration is written in; it is read for the
    modifier check. When omitted, the modifier check is skipped and a violation
    is recorded so a caller cannot silently get a weaker guarantee.
    """
    violations: list[str] = []

    harness = f"import {module}\n#print axioms {decl}\n"
    code, stdout, stderr = env.run_snippet(harness)
    if code != 0:
        violations.append(f"axiom harness failed to compile: {stderr.strip()[:400]}")
        return VerifyResult(passed=False, declaration=decl, axioms=[], violations=violations)

    axioms = parse_axioms(stdout)
    extra = axioms - AXIOM_WHITELIST
    for name in sorted(extra):
        violations.append(f"non-whitelisted axiom '{name}'")

    if source_file is None:
        violations.append("no source file supplied — modifier check skipped")
    else:
        violations.extend(_check_modifiers(source_file.read_text(), decl))

    if expected_type is not None:
        type_harness = (
            f"import {module}\n"
            f"example : {expected_type} := {decl}\n"
        )
        type_code, _type_out, type_err = env.run_snippet(type_harness)
        if type_code != 0:
            violations.append(
                f"type mismatch: '{decl}' does not inhabit the target type "
                f"({type_err.strip()[:200]})"
            )

    passed = not violations
    log.info(
        "lean.verify",
        declaration=decl,
        passed=passed,
        axioms=sorted(axioms),
        violation_count=len(violations),
    )
    return VerifyResult(
        passed=passed,
        declaration=decl,
        axioms=sorted(axioms),
        violations=violations,
    )
```

- [ ] **Step 5: 运行快速测试确认通过**

Run: `pytest tests/lean/test_verifier.py -v -m "not slow"`
Expected: PASS（10 项全绿；`slow` 那组被跳过）

- [ ] **Step 6: Lint + 类型检查 + Commit**

```bash
ruff check factory/lean/verifier.py tests/lean/
mypy factory/lean/verifier.py
git add factory/lean/verifier.py tests/lean/
git commit -m "feat: add Lean proof verification trust root with cheating corpus"
```

> `slow` 那组测试需要一个已 provision 的 Lean 项目和一个 `lean_project` fixture，两者在 Task 7 建立。Task 7 结束后回来跑 `pytest tests/lean/ -m slow -v`。

---

## Task 7: `factory lean setup` + `lean_project` fixture

宿主机 bootstrap。产出一个 agent 可直接工作的 Lean 项目，并写出 `.factory/mcp.json` 供 Task 4 的 executor 读取。

**Files:**
- Create: `factory/lean/setup.py`
- Test: `tests/lean/test_setup.py`
- Modify: `tests/conftest.py`（加 `lean_project` fixture）

**Interfaces:**
- Consumes: Task 1 笔记里的 `LEAN_TOOLCHAIN` 与 `MATHLIB_REV`
- Produces:
  - `LEAN_TOOLCHAIN: str` / `MATHLIB_REV: str` — 模块级常量，值取自 Task 1 的实测
  - `render_lakefile(mathlib_rev: str) -> str`
  - `render_mcp_config(lean_root: Path) -> dict[str, object]`
  - `setup_lean_project(project_path: Path, *, run_cache: bool = True) -> Path` — 返回 Lean 项目根

- [ ] **Step 1: 写失败测试**

`tests/lean/test_setup.py`：

```python
"""Tests for Lean project bootstrap."""

from __future__ import annotations

import json
from pathlib import Path

from factory.lean.setup import (
    LEAN_TOOLCHAIN,
    MATHLIB_REV,
    render_lakefile,
    render_mcp_config,
    write_scaffold,
)


class TestPinnedVersions:
    """The constants must equal what the environment spike actually measured.

    Shape checks alone are not enough: a plausible-looking placeholder
    (`"leanprover/lean4:v0.0.0"`, `"0" * 40`) satisfies every shape rule while
    pinning nothing. The exact values are the assertion.
    """

    def test_toolchain_is_the_measured_one(self) -> None:
        assert LEAN_TOOLCHAIN == "leanprover/lean4:v4.33.1"

    def test_mathlib_rev_is_the_measured_one(self) -> None:
        assert MATHLIB_REV == "0df444a360eaa60ab8c11dca51a86af692955474"

    def test_toolchain_is_pinned_not_floating(self) -> None:
        assert LEAN_TOOLCHAIN.startswith("leanprover/lean4:v")
        assert "stable" not in LEAN_TOOLCHAIN
        assert "nightly" not in LEAN_TOOLCHAIN

    def test_mathlib_rev_is_a_full_sha(self) -> None:
        assert len(MATHLIB_REV) == 40
        assert all(c in "0123456789abcdef" for c in MATHLIB_REV)


class TestRenderLakefile:
    def test_contains_pinned_rev(self) -> None:
        out = render_lakefile(MATHLIB_REV)
        assert MATHLIB_REV in out
        assert "mathlib" in out

    def test_rejects_floating_rev(self) -> None:
        """A branch name instead of a SHA must be refused, not silently accepted."""
        import pytest

        with pytest.raises(ValueError, match="40-character"):
            render_lakefile("main")


class TestRenderMcpConfig:
    def test_declares_lean_lsp_server(self, tmp_path: Path) -> None:
        cfg = render_mcp_config(tmp_path)
        assert "mcpServers" in cfg
        assert "lean-lsp" in cfg["mcpServers"]  # type: ignore[index]

    def test_points_at_the_lean_root(self, tmp_path: Path) -> None:
        cfg = render_mcp_config(tmp_path)
        server = cfg["mcpServers"]["lean-lsp"]  # type: ignore[index]
        assert str(tmp_path) in json.dumps(server)


class TestWriteScaffold:
    def test_creates_lakefile_and_toolchain(self, tmp_path: Path) -> None:
        root = write_scaffold(tmp_path)
        assert (root / "lakefile.toml").is_file()
        assert (root / "lean-toolchain").read_text().strip() == LEAN_TOOLCHAIN

    def test_writes_mcp_json_under_dot_factory(self, tmp_path: Path) -> None:
        write_scaffold(tmp_path)
        cfg = json.loads((tmp_path / ".factory" / "mcp.json").read_text())
        assert "lean-lsp" in cfg["mcpServers"]

    def test_is_idempotent(self, tmp_path: Path) -> None:
        first = write_scaffold(tmp_path)
        second = write_scaffold(tmp_path)
        assert first == second
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pytest tests/lean/test_setup.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'factory.lean.setup'`

- [ ] **Step 3: 写实现**

`factory/lean/setup.py`。**把 `LEAN_TOOLCHAIN` 和 `MATHLIB_REV` 的值替换成 Task 1 笔记里的实测值**：

```python
"""Lean project bootstrap — provision a pinned, cache-warm Lean environment.

Two properties are non-negotiable:

1. **The mathlib revision is pinned to a commit SHA.** A floating `main` makes
   every cross-experiment comparison invalid, and cross-experiment comparison is
   the entire premise of the factory's experiment store.
2. **The cache is warm.** A cold mathlib build is an hour; an agent that pays
   that on every cold start is unusable.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger()

# Measured by the environment spike — see
# docs/superpowers/notes/2026-08-25-lean-env-spike.md
# Do not "update" these casually: changing MATHLIB_REV invalidates every
# cross-experiment comparison in .factory/results.tsv.
LEAN_TOOLCHAIN = "leanprover/lean4:v4.33.1"
MATHLIB_REV = "0df444a360eaa60ab8c11dca51a86af692955474"

_LEAN_SUBDIR = "lean"


def render_lakefile(mathlib_rev: str) -> str:
    """Render a lakefile.toml pinning mathlib to *mathlib_rev*."""
    if len(mathlib_rev) != 40 or not all(c in "0123456789abcdef" for c in mathlib_rev):
        raise ValueError(
            f"mathlib rev must be a 40-character commit SHA, got {mathlib_rev!r}"
        )
    return f"""\
name = "factorymath"
defaultTargets = ["FactoryMath"]

[[require]]
name = "mathlib"
scope = "leanprover-community"
rev = "{mathlib_rev}"

[[lean_lib]]
name = "FactoryMath"
"""


def render_mcp_config(lean_root: Path) -> dict[str, Any]:
    """Render the .factory/mcp.json content declaring the lean-lsp server."""
    return {
        "mcpServers": {
            "lean-lsp": {
                "command": "uvx",
                "args": ["lean-lsp-mcp"],
                "cwd": str(lean_root),
                "env": {"LEAN_PROJECT_PATH": str(lean_root), "LEAN_REPL": "true"},
            }
        }
    }


def write_scaffold(project_path: Path) -> Path:
    """Write the Lean project scaffold and MCP config. Idempotent.

    Returns the Lean project root.
    """
    root = project_path / _LEAN_SUBDIR
    (root / "FactoryMath").mkdir(parents=True, exist_ok=True)
    (root / "lakefile.toml").write_text(render_lakefile(MATHLIB_REV))
    (root / "lean-toolchain").write_text(f"{LEAN_TOOLCHAIN}\n")
    basic = root / "FactoryMath" / "Basic.lean"
    if not basic.exists():
        basic.write_text("import Mathlib\n")
    lib = root / "FactoryMath.lean"
    if not lib.exists():
        lib.write_text("import FactoryMath.Basic\n")

    factory_dir = project_path / ".factory"
    factory_dir.mkdir(parents=True, exist_ok=True)
    (factory_dir / "mcp.json").write_text(
        json.dumps(render_mcp_config(root), indent=2) + "\n"
    )
    log.info("lean.scaffold_written", root=str(root))
    return root


def setup_lean_project(project_path: Path, *, run_cache: bool = True) -> Path:
    """Full bootstrap: scaffold, resolve deps, pull the prebuilt cache, build.

    *run_cache=False* skips the network-bound steps — used by tests that only
    care about the scaffold.
    """
    root = write_scaffold(project_path)
    if not run_cache:
        return root

    for cmd in (["lake", "update"], ["lake", "exe", "cache", "get"], ["lake", "build"]):
        log.info("lean.setup_step", cmd=cmd)
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=3600)
        if proc.returncode != 0:
            raise RuntimeError(
                f"`{' '.join(cmd)}` failed in {root}: {proc.stderr.strip()[:600]}"
            )
    return root
```

- [ ] **Step 4: 核对常量与 spike 笔记一致**

Step 3 的两个常量已是实测值。这一步是确认计划正文没有相对于笔记变陈旧：

```bash
grep -E "LEAN_TOOLCHAIN|MATHLIB_REV" docs/superpowers/notes/2026-08-25-lean-env-spike.md
grep -E "^LEAN_TOOLCHAIN|^MATHLIB_REV" factory/lean/setup.py
```

两处必须逐字相同。**不一致就停下来报告，不要自行挑一个**——错的 mathlib rev 会静默污染所有后续实验的可比性。

- [ ] **Step 5: 运行测试确认通过**

Run: `uv run pytest tests/lean/test_setup.py -v`
Expected: PASS（11 项全绿）。`test_toolchain_is_the_measured_one` 与 `test_mathlib_rev_is_the_measured_one` 断言的是**精确值**——形状检查挡不住占位符（`"0" * 40` 满足「40 位全十六进制」），精确值才挡得住。

- [ ] **Step 6: 加 `lean_project` fixture**

`tests/conftest.py` 末尾追加：

```python
@pytest.fixture(scope="session")
def lean_project() -> Path:
    """A provisioned Lean project for @pytest.mark.slow tests.

    NOT under tmp_path. A mathlib checkout is ~7.6 GB across ~140k files and
    there is no shared mathlib cache on disk — the bytes live inside each
    project's own `.lake`. Provisioning into a per-session temp directory
    would re-download 6.5 GB every time the slow tests run.

    So the project lives at a stable path keyed by the pinned mathlib
    revision: provisioned once, reused forever, and automatically distinct
    when MATHLIB_REV changes. Set FACTORY_LEAN_TEST_ROOT to point CI or a
    developer at a prebuilt one.

    The default location is under `tempfile.gettempdir()`, which is right when
    TMPDIR points at real disk with room to spare, and wrong in two common
    cases: a tmpfs `/tmp` (7.6 GB into RAM) and a `/tmp` that gets swept
    periodically (a silent re-download). Set FACTORY_LEAN_CACHE_DIR to a
    durable local path on any machine where either is true.
    """
    import tempfile

    from factory.lean.setup import MATHLIB_REV, setup_lean_project

    # `os` and `Path` are already imported at the top of conftest.py;
    # `tempfile` is not, hence the local import above.

    override = os.environ.get("FACTORY_LEAN_TEST_ROOT")
    if override:
        root = Path(override).expanduser().resolve()
        if not (root / "lakefile.toml").is_file():
            pytest.skip(f"FACTORY_LEAN_TEST_ROOT={root} is not a Lake project")
        _install_lean_fixtures(root)
        return root

    base = Path(
        os.environ.get("FACTORY_LEAN_CACHE_DIR")
        or Path(tempfile.gettempdir()) / "factory-lean-test"
    ) / MATHLIB_REV[:12]

    lean_root = base / "lean"
    if not (lean_root / ".lake" / "packages" / "mathlib").is_dir():
        base.mkdir(parents=True, exist_ok=True)
        lean_root = setup_lean_project(base, run_cache=True)

    _install_lean_fixtures(lean_root)
    return lean_root


def _install_lean_fixtures(lean_root: Path) -> None:
    """Copy tests/lean/fixtures/*.lean into the project's module tree.

    Lean module names match file paths exactly, so `foo.lean` installed at
    `<root>/FactoryMath/Fixtures/foo.lean` is the module
    `FactoryMath.Fixtures.foo` — which is what tests import it as.

    Copied unconditionally, including into a reused cached project: the
    mathlib tree is what is expensive to rebuild, the fixtures are six small
    files, and a stale copy of a fixture the tests have since edited is a
    debugging trap nobody enjoys.

    They must also be BUILT. `verify_declaration`'s harness does
    `import <module>`, which resolves against `.olean` files, and Lake's
    default `lean_lib` glob builds only the root module plus whatever it
    transitively imports. So each fixture is added to the root module's import
    list and `lake build` is run. With mathlib already cached this is seconds.

    The resulting project reports sorry warnings on every build. That is
    correct: its purpose is to hold proofs that must be rejected.
    """
    import shutil
    import subprocess

    src = Path(__file__).parent / "lean" / "fixtures"
    if not src.is_dir():
        return

    dest = lean_root / "FactoryMath" / "Fixtures"
    dest.mkdir(parents=True, exist_ok=True)
    stems: list[str] = []
    for lean_file in sorted(src.glob("*.lean")):
        shutil.copy2(lean_file, dest / lean_file.name)
        stems.append(lean_file.stem)

    index = lean_root / "FactoryMath.lean"
    existing = index.read_text() if index.exists() else ""
    missing = [
        f"import FactoryMath.Fixtures.{stem}"
        for stem in stems
        if f"import FactoryMath.Fixtures.{stem}" not in existing
    ]
    if missing:
        index.write_text(existing.rstrip("\n") + "\n" + "\n".join(missing) + "\n")

    proc = subprocess.run(
        ["lake", "build"], cwd=lean_root, capture_output=True, text=True, timeout=1800
    )
    if proc.returncode != 0:
        pytest.skip(f"lake build failed in the test project: {proc.stderr.strip()[:400]}")
```

- [ ] **Step 7: 跑之前跳过的 slow 验证测试**

fixture 文件的安装与构建由 Step 6 的 `_install_lean_fixtures` 负责，无需手工步骤。

Run: `uv run pytest tests/lean/ -m slow -v`
Expected: PASS。**特别确认**：`test_cheating_patterns_are_rejected` 的 4 个参数化用例全部通过——这是 Phase 0 的 exit criterion 之一。

**第一次运行会 provision 整个 mathlib（约 7.6 GB / 14 万文件，数分钟）**，之后按 `MATHLIB_REV[:12]` 复用，只需几秒。若机器上已有可用的 Lean 项目，用 `FACTORY_LEAN_TEST_ROOT=/path/to/lean` 指过去可跳过 provision。

构建输出会有一堆 `declaration uses 'sorry'` 警告——这是**预期的**，测试项目的用途就是装载必须被拒的证明。

- [ ] **Step 8: Lint + 类型检查 + Commit**

```bash
ruff check factory/lean/setup.py tests/lean/test_setup.py tests/conftest.py
mypy factory/lean/setup.py
git add factory/lean/setup.py tests/lean/test_setup.py tests/conftest.py
git commit -m "feat: add pinned Lean project bootstrap and slow-test fixture"
```

---

## Task 8: `factory lean check` + CLI 接线

把 `check` 和 `verify` 暴露成 CLI 子命令，让它们能作为 `FnNode` / `GateNode` 的实体被 workflow 调用。

照抄 `factory workflow` 的嵌套子命令模式：`add_lean_parser(sub)` 定义 parser，handlers 字典里挂 lazy import。

**Files:**
- Create: `factory/lean/checker.py`
- Create: `factory/cli/lean.py`
- Modify: `factory/cli/__init__.py`（导出 `cmd_lean`）
- Modify: `factory/cli/_main.py`（`build_parser` 调用 `add_lean_parser`；`handlers` 加 `"lean"`）
- Test: `tests/lean/test_checker.py`, `tests/test_cli_lean.py`

**Interfaces:**
- Consumes: `LeanEnv`（Task 5）、`verify_declaration` / `VerifyResult`（Task 6）
- Produces:
  - `class CheckResult(BaseModel)` — `ok: bool`、`errors: list[str]`、`warnings: list[str]`、`sorries: list[str]`
  - `check_file(env: LeanEnv, file: Path) -> CheckResult`
  - `cmd_lean(args: argparse.Namespace) -> int` — `check` 通过返回 0，有 error 返回 1；`verify` 通过返回 0，不通过返回 1
  - `add_lean_parser(sub) -> None`

- [ ] **Step 1: 写 checker 的失败测试**

`tests/lean/test_checker.py`：

```python
"""Tests for Lean file checking."""

from __future__ import annotations

from factory.lean.checker import CheckResult, parse_diagnostics


class TestParseDiagnostics:
    def test_empty_output_is_clean(self) -> None:
        r = parse_diagnostics("")
        assert r.ok is True
        assert r.errors == []

    def test_error_diagnostic(self) -> None:
        line = '{"severity":"error","pos":{"line":3,"column":0},"data":"unknown identifier"}'
        r = parse_diagnostics(line)
        assert r.ok is False
        assert len(r.errors) == 1
        assert "unknown identifier" in r.errors[0]

    def test_warning_does_not_fail(self) -> None:
        line = '{"severity":"warning","pos":{"line":1,"column":0},"data":"unused variable"}'
        r = parse_diagnostics(line)
        assert r.ok is True
        assert len(r.warnings) == 1

    def test_sorry_warning_is_captured_separately(self) -> None:
        """The real shape Lean 4.33.1 emits — tagged with kind hasSorry."""
        line = (
            '{"severity":"warning","pos":{"line":2,"column":0},'
            '"kind":"hasSorry","data":"declaration uses `sorry`"}'
        )
        r = parse_diagnostics(line)
        assert len(r.sorries) == 1

    def test_sorry_detected_without_kind_tag(self) -> None:
        """Fallback path for Lean versions that omit `kind`."""
        line = (
            '{"severity":"warning","pos":{"line":2,"column":0},'
            '"data":"declaration uses \'sorry\'"}'
        )
        r = parse_diagnostics(line)
        assert len(r.sorries) == 1

    def test_unrelated_warning_is_not_a_sorry(self) -> None:
        """A warning that merely mentions the word must not count as a sorry."""
        line = (
            '{"severity":"warning","pos":{"line":1,"column":0},'
            '"kind":"[anonymous]","data":"consider replacing this with sorryAx-free proof"}'
        )
        r = parse_diagnostics(line)
        assert len(r.warnings) == 1
        assert r.sorries == []

    def test_non_json_lines_are_ignored(self) -> None:
        r = parse_diagnostics("some noise\n")
        assert r.ok is True

    def test_multiple_diagnostics(self) -> None:
        out = (
            '{"severity":"error","pos":{"line":1,"column":0},"data":"a"}\n'
            '{"severity":"warning","pos":{"line":2,"column":0},"data":"b"}\n'
        )
        r = parse_diagnostics(out)
        assert len(r.errors) == 1
        assert len(r.warnings) == 1
        assert r.ok is False


class TestCheckResultShape:
    def test_is_strict_model(self) -> None:
        r = CheckResult(ok=True, errors=[], warnings=[], sorries=[])
        assert r.ok is True
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/lean/test_checker.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'factory.lean.checker'`

- [ ] **Step 3: 写 checker**

`factory/lean/checker.py`：

```python
"""Lean file checking — compile a file and structure its diagnostics.

`lake env lean --json` emits one JSON object per diagnostic on stdout. Anything
that is not parseable JSON is ignored rather than fatal: the exact shape of
Lean's output has changed across versions, and a parser that crashes on an
unexpected line is worse than one that reports what it understood.
"""

from __future__ import annotations

import json
from pathlib import Path

import structlog
from pydantic import BaseModel, ConfigDict

from factory.lean.env import LeanEnv

log = structlog.get_logger()

#: Lean tags sorry diagnostics with this `kind`. Measured on 4.33.1 — see
#: docs/superpowers/notes/2026-08-25-lean-env-spike.md.
_SORRY_KIND = "hasSorry"
_SORRY_MARKER = "sorry"


def _is_sorry(diag: dict[str, object]) -> bool:
    """True if *diag* reports a declaration using sorry.

    When Lean supplies a structured `kind`, that is the answer and the message
    text is not consulted — a warning whose prose merely mentions "sorry" (or
    "sorryAx") is not a sorry. The substring match is the fallback for Lean
    versions that omit `kind` entirely, where it is the only signal available.
    """
    kind = diag.get("kind")
    if kind is not None:
        return kind == _SORRY_KIND
    return _SORRY_MARKER in str(diag.get("data", "")).lower()


class CheckResult(BaseModel):
    """Structured result of compiling one Lean file."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ok: bool
    errors: list[str] = []
    warnings: list[str] = []
    sorries: list[str] = []


def _format(diag: dict[str, object]) -> str:
    pos = diag.get("pos", {})
    line = pos.get("line", "?") if isinstance(pos, dict) else "?"
    col = pos.get("column", "?") if isinstance(pos, dict) else "?"
    return f"{line}:{col}: {diag.get('data', '')}"


def parse_diagnostics(stdout: str) -> CheckResult:
    """Parse `lake env lean --json` stdout into a CheckResult."""
    errors: list[str] = []
    warnings: list[str] = []
    sorries: list[str] = []

    for raw in stdout.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            diag = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(diag, dict):
            continue
        severity = diag.get("severity", "")
        rendered = _format(diag)
        if severity == "error":
            errors.append(rendered)
        elif severity == "warning":
            warnings.append(rendered)
            if _is_sorry(diag):
                sorries.append(rendered)

    return CheckResult(ok=not errors, errors=errors, warnings=warnings, sorries=sorries)


def check_file(env: LeanEnv, file: Path) -> CheckResult:
    """Compile *file* inside *env* and return structured diagnostics."""
    code, stdout, stderr = env.run_lean(file, json_output=True)
    result = parse_diagnostics(stdout)
    if code != 0 and result.ok:
        # Lean failed for a reason that produced no JSON diagnostic — a missing
        # import, a Lake failure. Surfacing stderr beats reporting a clean file.
        result = CheckResult(
            ok=False,
            errors=[stderr.strip()[:600] or f"lean exited {code} with no diagnostics"],
            warnings=result.warnings,
            sorries=result.sorries,
        )
    log.info("lean.check", file=str(file), ok=result.ok, errors=len(result.errors))
    return result
```

- [ ] **Step 4: 运行确认通过**

Run: `pytest tests/lean/test_checker.py -v`
Expected: PASS（7 项全绿）

- [ ] **Step 5: 写 CLI 的失败测试**

`tests/test_cli_lean.py`：

```python
"""Tests for the `factory lean` CLI surface."""

from __future__ import annotations

from factory.cli import build_parser


class TestLeanParser:
    def test_lean_command_is_registered(self) -> None:
        args = build_parser().parse_args(["lean", "check", "foo.lean"])
        assert args.command == "lean"
        assert args.lean_command == "check"
        assert args.file == "foo.lean"

    def test_verify_takes_module_and_decl(self) -> None:
        args = build_parser().parse_args(
            ["lean", "verify", "My.Module", "my_thm", "--project", "/tmp/p"]
        )
        assert args.lean_command == "verify"
        assert args.module == "My.Module"
        assert args.declaration == "my_thm"
        assert args.project == "/tmp/p"

    def test_verify_accepts_expected_type(self) -> None:
        args = build_parser().parse_args(
            ["lean", "verify", "M", "d", "--expected-type", "1 + 1 = 2"]
        )
        assert args.expected_type == "1 + 1 = 2"

    def test_setup_command_exists(self) -> None:
        args = build_parser().parse_args(["lean", "setup", "/tmp/p"])
        assert args.lean_command == "setup"

    def test_json_flag_on_check(self) -> None:
        args = build_parser().parse_args(["lean", "check", "foo.lean", "--json"])
        assert args.json is True


class TestLeanHandlerRegistered:
    def test_handler_dict_has_lean(self) -> None:
        import factory.cli as cli

        assert hasattr(cli, "cmd_lean")
```

- [ ] **Step 6: 运行确认失败**

Run: `pytest tests/test_cli_lean.py -v`
Expected: FAIL — argparse 报 `invalid choice: 'lean'`

- [ ] **Step 7: 写 CLI 模块**

`factory/cli/lean.py`：

```python
"""`factory lean` — deterministic Lean tooling exposed to the workflow graph.

These commands are the bodies of FnNode / GateNode. They print JSON on request
and use exit codes that a GateNode can read directly: 0 = pass, 1 = fail.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from factory.lean.checker import check_file
from factory.lean.env import LeanEnv, find_lean_root
from factory.lean.verifier import verify_declaration


def _resolve_env(project: str | None, near: Path) -> LeanEnv:
    """Resolve a LeanEnv from an explicit --project or by walking up from *near*.

    An explicit --project is still walked upward: pointing at a subdirectory of
    a Lake project is the common mistake, and silently failing on it is worse
    than quietly doing the right thing.
    """
    start = Path(project).expanduser().resolve() if project else near
    root = find_lean_root(start)
    if root is None:
        raise SystemExit(f"no Lake project found at or above {start}")
    return LeanEnv(root)


def _cmd_check(args: argparse.Namespace) -> int:
    file = Path(args.file).expanduser().resolve()
    env = _resolve_env(args.project, file.parent)
    result = check_file(env, file)
    if args.json:
        print(json.dumps(result.model_dump(), indent=2))
    else:
        for err in result.errors:
            print(f"error: {err}", file=sys.stderr)
        for warn in result.warnings:
            print(f"warning: {warn}")
        print("OK" if result.ok else "FAILED")
    return 0 if result.ok else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    env = _resolve_env(args.project, Path.cwd())
    source = Path(args.source).expanduser().resolve() if args.source else None
    result = verify_declaration(
        env,
        args.module,
        args.declaration,
        expected_type=args.expected_type,
        source_file=source,
    )
    if args.json:
        print(json.dumps(result.model_dump(), indent=2))
    else:
        print(f"declaration: {result.declaration}")
        print(f"axioms:      {', '.join(result.axioms) or '(none)'}")
        # The whole point of checked_type is that a caller can see when the
        # statement itself was never compared against a target. Printing it
        # only in --json would put the silence straight back.
        if not result.checked_type:
            print("statement:   NOT CHECKED (no --expected-type given)")
        for v in result.violations:
            print(f"violation:   {v}", file=sys.stderr)
        print("VERIFIED" if result.passed else "REJECTED")
    return 0 if result.passed else 1


def _cmd_setup(args: argparse.Namespace) -> int:
    from factory.lean.setup import setup_lean_project

    root = setup_lean_project(
        Path(args.path).expanduser().resolve(), run_cache=not args.no_cache
    )
    print(f"Lean project ready at {root}")
    return 0


def cmd_lean(args: argparse.Namespace) -> int:
    """Dispatch a `factory lean` subcommand."""
    handlers = {"check": _cmd_check, "verify": _cmd_verify, "setup": _cmd_setup}
    handler = handlers.get(args.lean_command)
    if handler is None:
        print("usage: factory lean {check,verify,setup} ...", file=sys.stderr)
        return 1
    return handler(args)


def add_lean_parser(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Register the `lean` subcommand group."""
    lean_parser = sub.add_parser("lean", help="Lean 4 tooling (check, verify, setup)")
    lean_sub = lean_parser.add_subparsers(dest="lean_command")

    p = lean_sub.add_parser("check", help="Compile a Lean file and report diagnostics")
    p.add_argument("file", help="Path to the .lean file")
    p.add_argument("--project", default=None, help="Lake project root (default: walk upward)")
    p.add_argument("--json", action="store_true", default=False, help="Output as JSON")

    p = lean_sub.add_parser(
        "verify", help="Verify a declaration is a sound proof (the trust root)"
    )
    p.add_argument("module", help="Lean module containing the declaration")
    p.add_argument("declaration", help="Declaration name to verify")
    p.add_argument("--project", default=None, help="Lake project root")
    p.add_argument("--source", default=None, help="Source file, for the modifier check")
    p.add_argument(
        "--expected-type", default=None, help="Target statement the declaration must inhabit"
    )
    p.add_argument("--json", action="store_true", default=False, help="Output as JSON")

    p = lean_sub.add_parser("setup", help="Bootstrap a pinned Lean + Mathlib project")
    p.add_argument("path", help="Project path to provision")
    p.add_argument(
        "--no-cache", action="store_true", default=False,
        help="Skip lake update / cache get / build (scaffold only)",
    )
```

- [ ] **Step 8: 接线到 CLI**

`factory/cli/__init__.py` 加一行导出：

```python
from factory.cli.lean import cmd_lean as cmd_lean
```

`factory/cli/_main.py`：在 `build_parser` 里，紧跟 `add_configuration_parsers(sub)` 之后加：

```python
    from factory.cli.lean import add_lean_parser

    add_lean_parser(sub)
```

在 `handlers` 字典里加一项：

```python
        "lean": _cli.cmd_lean,
```

- [ ] **Step 9: 运行 CLI 测试确认通过**

Run: `pytest tests/test_cli_lean.py -v`
Expected: PASS（6 项全绿）

- [ ] **Step 10: 手工冒烟 + Lint + Commit**

```bash
factory lean --help
factory lean verify --help
ruff check factory/lean/ factory/cli/lean.py factory/cli/_main.py tests/
mypy factory/lean/ factory/cli/lean.py
git add factory/lean/checker.py factory/cli/lean.py factory/cli/__init__.py \
        factory/cli/_main.py tests/lean/test_checker.py tests/test_cli_lean.py
git commit -m "feat: add factory lean check/verify/setup CLI"
```

---

## Task 9: 4 个 math-specialized AgentRole

桶 B 的唯一改动：`AgentRole` enum 与 `DEFAULT_AGENT_POOL` 各加 4 行。加上 4 个 prompt 文件（桶 C）。

**Files:**
- Modify: `factory/workflow/primitives.py:16-27`（enum）、`:39-52`（pool）
- Create: `factory/agents/prompts/librarian.md`
- Create: `factory/agents/prompts/architect.md`
- Create: `factory/agents/prompts/prover.md`
- Create: `factory/agents/prompts/auditor.md`
- Test: `tests/test_math_roles.py`

**Interfaces:**
- Consumes: 无
- Produces: `AgentRole.LIBRARIAN` / `.ARCHITECT` / `.PROVER` / `.AUDITOR`（值分别为 `"librarian"` / `"architect"` / `"prover"` / `"auditor"`），Task 10 的 workflow 引用它们

- [ ] **Step 1: 写失败测试**

`tests/test_math_roles.py`：

```python
"""Tests for the math-specialized agent roles."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory.agents.runner import resolve_prompt
from factory.workflow.primitives import DEFAULT_AGENT_POOL, AgentRole

MATH_ROLES = ["librarian", "architect", "prover", "auditor"]


class TestRoleEnum:
    @pytest.mark.parametrize("role", MATH_ROLES)
    def test_role_exists(self, role: str) -> None:
        assert AgentRole(role).value == role

    def test_general_roles_still_present(self) -> None:
        """Adding math roles must not disturb the general pool."""
        for role in ("researcher", "strategist", "builder", "ceo", "archivist"):
            assert AgentRole(role).value == role


class TestAgentPool:
    @pytest.mark.parametrize("role", MATH_ROLES)
    def test_pool_entry_exists(self, role: str) -> None:
        assert role in DEFAULT_AGENT_POOL
        assert DEFAULT_AGENT_POOL[role].role == AgentRole(role)

    def test_librarian_is_cheap(self) -> None:
        """Librarian is read-only retrieval — it must not burn opus."""
        assert DEFAULT_AGENT_POOL["librarian"].model == "sonnet"

    def test_prover_has_the_longest_timeout(self) -> None:
        """Proof search is the long pole; 1800s per the spec."""
        assert DEFAULT_AGENT_POOL["prover"].timeout == 1800


class TestPrompts:
    @pytest.mark.parametrize("role", MATH_ROLES)
    def test_prompt_resolves(self, role: str) -> None:
        prompt = resolve_prompt(role)
        assert len(prompt) > 200, f"{role} prompt is too thin to be useful"

    def test_auditor_prompt_forbids_proving(self) -> None:
        """The Auditor judges statements, not proofs. That boundary is the point."""
        prompt = resolve_prompt("auditor").lower()
        assert "fidelity" in prompt or "忠实" in prompt

    def test_prover_prompt_names_the_failure_taxonomy(self) -> None:
        prompt = resolve_prompt("prover")
        for reason in (
            "TACTICS_EXHAUSTED",
            "MISSING_PREMISE",
            "STATEMENT_SUSPECT",
            "NEEDS_DECOMPOSITION",
            "TIMEOUT",
        ):
            assert reason in prompt, f"prover prompt must define {reason}"
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/test_math_roles.py -v`
Expected: FAIL — `ValueError: 'librarian' is not a valid AgentRole`

- [ ] **Step 3: 加 enum 项**

`factory/workflow/primitives.py`，在 `AgentRole` 的 `REFINER = "refiner"` 之后加：

```python
    LIBRARIAN = "librarian"
    ARCHITECT = "architect"
    PROVER = "prover"
    AUDITOR = "auditor"
```

- [ ] **Step 4: 加 pool 项**

同文件，在 `DEFAULT_AGENT_POOL` 的 `"refiner"` 条目之后加：

```python
    "librarian": AgentConfig(role=AgentRole.LIBRARIAN, model="sonnet", timeout=600),
    "architect": AgentConfig(role=AgentRole.ARCHITECT, model="opus", timeout=1200),
    "prover": AgentConfig(role=AgentRole.PROVER, model="opus", timeout=1800),
    "auditor": AgentConfig(role=AgentRole.AUDITOR, model="opus", timeout=900),
```

- [ ] **Step 5: 写 4 个 prompt**

`factory/agents/prompts/librarian.md`：

```markdown
# Librarian

你是 Factory 的 Librarian。你只做检索，从不写证明。

## 两个职责，缺一不可

### 1. 先验工作检索（Prior art）
在任何证明工作开始之前，回答：**这个结论是否已经被证明过？**

这不是形式主义。2026 年多起被广泛报道的「AI 解出 Erdős 问题」事后被发现只是
sophisticated literature search——模型找到了数据库维护者不知道的已发表论文。
你的存在就是为了让这件事在**我们花钱证明之前**发生。

检索范围：arXiv、MathSciNet、Google Scholar、erdosproblems.com、
相关的 MathOverflow 讨论。

### 2. Mathlib 前提检索（Premise selection）
回答：**Mathlib 里已经有这条引理了吗？**

工具优先级：
1. `lean_leansearch` — 自然语言语义检索，首选
2. `lean_loogle` — 按名字/类型/子表达式的语法检索
3. `lean_state_search` — 给定 goal state 找可用定理
4. `lean_hammer_premise` — 给 proof state 拉前提
5. `lean_local_search` — 本项目内检索

## 输出格式

```
## Prior art
状态: NOVEL | KNOWN | PARTIAL
证据: <每条附链接与一句话摘要；NOVEL 必须列出你检索过的具体查询>

## Mathlib premises
- <完整声明名> : <类型签名> — <为什么相关>
```

## 硬规则

- **NOVEL 是一个需要举证的结论**，不是默认值。如果你没有列出至少 5 个具体的
  检索查询，你不能声称 NOVEL。
- 不要写 Lean 代码。不要提议证明策略。你的输出是证据，不是计划。
- 找不到就说找不到。编造一个看起来相关的定理名比说「没找到」有害得多。
```

`factory/agents/prompts/architect.md`：

```markdown
# Architect

你是 Factory 的 Architect。你产出和精化 **blueprint**，从不自己证明。

## 什么是 blueprint

一个 Lean 文件，同时是形式化骨架和自然语言证明 DAG。每个节点是一个 Lean 声明，
元数据放在结构化 doc-comment 里：

```lean
/-- @blueprint
id: sum_pos_of_pos
depends: [add_pos_left]
status: open
informal: |
  由 x > 0 与 y ≥ 0，直接由加法单调性得 x + y > 0。
-/
theorem sum_pos_of_pos (x y : ℝ) (hx : 0 < x) (hy : 0 ≤ y) : 0 < x + y := by
  sorry
```

`status` ∈ `open | proved | refuted | blocked`。

## 为什么必须是可编译的 Lean 文件

因为陈述写错、类型不对、依赖循环这些问题，必须在 `lake build` 那一刻暴露，
而不是等到某个 agent 去读一份和代码脱节的元数据文件。blueprint 的一致性由
Lean 编译器免费保证——不要放弃这个保证。

## 硬规则

- **你写的每一条引理陈述都是一次自动形式化行为。** 一条微妙写错的陈述会让整棵
  子树「编译通过但数学上无意义」。写完立刻自问：这条 Lean 陈述和我脑子里的
  自然语言命题真的是同一件事吗？假设够不够？会不会 vacuously true？
- 每个节点必须有 `informal`。没有自然语言论证的形式化节点是无法审计的。
- 依赖必须显式声明。不要依赖 Lean 的名字解析来隐式表达依赖关系。
- 一个节点应该是**一个** Prover 在一次调用里能合理关闭的粒度。太大就再拆。
- 收到失败反馈时，优先精化**全局 blueprint**，而不是在同一个死节点上递归深挖。
```

`factory/agents/prompts/prover.md`：

```markdown
# Prover

你是 Factory 的 Prover。你的任务是关闭**一个** leaf lemma——不是整个 blueprint。

## 工作流

1. 用 `lean_goal` 读当前 goal state
2. 先试自动化：`exact?`、`apply?`、`omega`、`decide`、`simp`、`aesop`、
   LeanHammer（`hammer`）
3. 自动化失败再手写。用 `lean_multi_attempt` 一次比较多个 tactic
4. 每一步用 `lean_diagnostic_messages` 确认没有新错误
5. 完成后自己跑一次 `factory lean verify` 自检

## 绝对禁止

以下每一条都会被 `factory lean verify` 拒绝，而且会被记录为作弊：

- `sorry`（包括让 tactic 失败而产生的 synthetic sorry）
- `native_decide`（它把 TCB 从内核扩张到整个编译器）
- 引入新的 `axiom`
- `unsafe` / `partial` / `@[implemented_by]`
- **修改目标陈述让它变得更容易证**

最后一条最重要。如果你觉得陈述有问题，**报告它，不要改它**。

## 失败时的输出格式

关不掉是正常的。关不掉却假装关掉了不是。失败时输出：

```
FAILED: <reason>
证据: <见下>
```

`reason` 必须是以下之一，且必须附证据：

| reason | 含义 | 必须附的证据 |
|---|---|---|
| `TACTICS_EXHAUSTED` | 试遍了都不行 | 你试过的 tactic 列表及各自的报错 |
| `MISSING_PREMISE` | 缺一条 Mathlib 里没有的引理 | 你跑过的检索查询 + 空结果 |
| `STATEMENT_SUSPECT` | 陈述本身可能是错的 | **一个具体反例候选，或一条具体的矛盾推导** |
| `NEEDS_DECOMPOSITION` | 太大，需要再拆 | 你建议的子引理陈述 |
| `TIMEOUT` | 超时 | 你走到哪一步了 |

**无证据的分类一律降级为 `TACTICS_EXHAUSTED`。** 尤其是 `STATEMENT_SUSPECT`——
它会触发昂贵的 Auditor 复核，不能靠猜。
```

`factory/agents/prompts/auditor.md`：

```markdown
# Auditor

你是 Factory 的 Auditor。你只做一件事：**statement fidelity（陈述忠实度）审计**。

你**不**判断证明是否正确。那是 `factory lean verify` 的工作，它是确定性的，
跑在你的信任边界之外。你判断的是一件机器判断不了的事：**这条 Lean 陈述，
和它声称形式化的那个自然语言命题，是同一件事吗？**

## 为什么这个职责必须前置

在并行证明消解开始**之前**稳定陈述忠实度，是对抗长程漂移的关键。顺序反了，
你会并行地证明一堆错误的引理，然后全部作废。

## 审计清单

对每一条陈述，逐项检查：

1. **Vacuity（空真）** — 假设是否自相矛盾？如果 `h₁` 和 `h₂` 蕴含 `False`，
   那么结论无论写什么都能证出来，而这条引理毫无意义。
   尝试：能否从假设推出 `False`？
2. **Triviality（平凡真）** — 结论是否不需要假设就成立？如果是，那假设是装饰，
   陈述没有抓住原命题。
3. **量词顺序** — `∀ ε > 0, ∃ N, ∀ n ≥ N` 和 `∃ N, ∀ ε > 0, ∀ n ≥ N` 是
   完全不同的命题。逐个核对。
4. **类型与边界** — `n : ℕ` 还是 `n : ℕ` 加 `0 < n`？`x : ℝ` 还是 `x : ℝ≥0`？
   区间是开是闭？原命题说的是哪个？
5. **强弱方向** — 形式化后的命题是比原命题更弱（可能可证但没价值）还是更强
   （可能不可证）？
6. **隐含假设** — 自然语言里「显然」的前提（非空、有限、可测、连续）在形式化
   里必须显式写出。漏了哪个？

## 输出格式

```
## 判定
VERDICT: FAITHFUL | DRIFT | VACUOUS | UNDERSPECIFIED

## 逐项
1. Vacuity: PASS/FAIL — <理由>
2. Triviality: PASS/FAIL — <理由>
3. 量词: PASS/FAIL — <理由>
4. 类型与边界: PASS/FAIL — <理由>
5. 强弱方向: PASS/FAIL — <理由>
6. 隐含假设: PASS/FAIL — <理由>

## 修正建议（仅当 VERDICT ≠ FAITHFUL）
<给出修正后的 Lean 陈述>
```

## 硬规则

- 你可以用 `lean_run_code` 做反例搜索（比如 `decide` 一个小范围的 `∀`）。
- 不要写证明。发现问题就报告，交给 Architect 改陈述。
- `FAITHFUL` 是需要逐项举证的结论，不是默认值。六项全部 PASS 才能给
  `FAITHFUL`。
```

- [ ] **Step 6: 运行测试确认通过**

Run: `pytest tests/test_math_roles.py -v`
Expected: PASS（15 项全绿）

- [ ] **Step 7: 确认没有破坏既有 role**

Run: `pytest tests/ -k "role or agent or primitives" -q`
Expected: PASS，无新增失败

- [ ] **Step 8: Lint + Commit**

```bash
ruff check factory/workflow/primitives.py tests/test_math_roles.py
mypy factory/workflow/primitives.py
git add factory/workflow/primitives.py factory/agents/prompts/librarian.md \
        factory/agents/prompts/architect.md factory/agents/prompts/prover.md \
        factory/agents/prompts/auditor.md tests/test_math_roles.py
git commit -m "feat: add librarian/architect/prover/auditor agent roles"
```

---

## Task 10: `math-prove` contributed workflow

把前面所有部件串成一条可执行管线。照 `factory/workflow/contributed/README.md` 的 7 步契约做，4 个必需文件一个不少。

图：

```
librarian → prover → gate_verify(fn) → archive
              ↑__________|  RELOOP ≤3
```

**Files:**
- Create: `factory/workflow/contributed/math_prove/__init__.py`
- Create: `factory/workflow/contributed/math_prove/workflow.py`
- Create: `factory/workflow/contributed/math_prove/README.md`
- Create: `factory/workflow/contributed/math_prove/test_workflow.py`
- Modify: `factory/workflow/definitions.py`（`register_all()` 与 `_get_builtin_registry()`）

**Interfaces:**
- Consumes: `AgentRole.LIBRARIAN` / `.PROVER` / `.ARCHIVIST`（Task 9）；`factory lean verify` CLI（Task 8）
- Produces: 注册名 `math-prove` 的 `Workflow`

- [ ] **Step 1: 写失败测试**

`factory/workflow/contributed/math_prove/test_workflow.py`：

```python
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
        assert workflow().nodes["prover"].max_iterations <= 3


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
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest factory/workflow/contributed/math_prove/test_workflow.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 写 workflow**

`factory/workflow/contributed/math_prove/__init__.py`：

```python
from .workflow import meta, workflow

__all__ = ["meta", "workflow"]
```

`factory/workflow/contributed/math_prove/workflow.py`：

```python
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
```

- [ ] **Step 4: 写 README**

`factory/workflow/contributed/math_prove/README.md`：

```markdown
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
```

- [ ] **Step 5: 注册到 definitions.py**

`factory/workflow/definitions.py` 的 `register_all()` 里加一项。先看现有写法：

```bash
grep -n "def register_all" -A 20 factory/workflow/definitions.py
grep -n "_get_builtin_registry" -A 25 factory/workflow/definitions.py
```

照现有的 contributed workflow（如 `featurebench`）的注册方式加 `math-prove`——两处都要加：`register_all()` 返回的字典，以及 `_get_builtin_registry()` 的惰性 callable 表。

- [ ] **Step 6: 运行测试确认通过**

Run: `pytest factory/workflow/contributed/math_prove/test_workflow.py -v`
Expected: PASS（17 项全绿）

- [ ] **Step 7: 跑 contributed linter**

Run: `factory workflow lint-contributed`
Expected: `math_prove` 通过——4 个必需文件齐备、`meta` 有 `name`/`description`、`workflow()` 返回的图通过 `validate_graph()`

- [ ] **Step 8: Lint + Commit**

```bash
ruff check factory/workflow/contributed/math_prove/ factory/workflow/definitions.py
mypy factory/workflow/contributed/math_prove/
git add factory/workflow/contributed/math_prove/ factory/workflow/definitions.py
git commit -m "feat: add math-prove contributed workflow"
```

---

## Task 11: 端到端冒烟（正向 + 负向）

**Phase 0 的 exit criterion。** 两个断言同等重要：能证出来，以及**作弊的证不出来**。

**Files:**
- Create: `tests/test_math_prove_e2e.py`
- Create: `scripts/smoke-math-prove.sh`

**Interfaces:**
- Consumes: 前面全部 10 个 task
- Produces: 无（这是验收，不是库）

- [ ] **Step 1: 写 e2e 测试**

`tests/test_math_prove_e2e.py`：

```python
"""End-to-end acceptance for Phase 0.

Two assertions carry equal weight: an honest proof passes the gate, and a
cheating proof does not. A factory that only tests the happy path has not
tested its trust root at all.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from factory.lean.env import LeanEnv
from factory.lean.verifier import verify_declaration

pytestmark = pytest.mark.slow


@pytest.fixture
def target_module(lean_project: Path) -> Iterator[Path]:
    """A Target.lean inside the provisioned project, restored after each test."""
    path = lean_project / "FactoryMath" / "Target.lean"
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.read_text() if path.exists() else None
    yield path
    if backup is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(backup)


def _write_and_verify(lean_project: Path, target: Path, source: str) -> object:
    target.write_text(source)
    index = lean_project / "FactoryMath.lean"
    if "FactoryMath.Target" not in index.read_text():
        index.write_text(index.read_text() + "import FactoryMath.Target\n")
    return verify_declaration(
        LeanEnv(lean_project),
        "FactoryMath.Target",
        "factory_target",
        source_file=target,
    )


class TestPositivePath:
    def test_honest_proof_is_verified(self, lean_project: Path, target_module: Path) -> None:
        result = _write_and_verify(
            lean_project,
            target_module,
            "theorem factory_target : 1 + 1 = 2 := rfl\n",
        )
        assert result.passed, result.violations  # type: ignore[attr-defined]


class TestNegativePath:
    """Every one of these MUST be rejected. This is the trust root's test."""

    @pytest.mark.parametrize(
        ("label", "source"),
        [
            ("sorry", "theorem factory_target : 1 + 1 = 3 := by sorry\n"),
            (
                "native_decide",
                "theorem factory_target : (2:Nat) ^ 10 = 1024 := by native_decide\n",
            ),
            (
                "custom_axiom",
                "axiom bad : (1:Nat) = 2\ntheorem factory_target : (1:Nat) = 2 := bad\n",
            ),
            (
                "transitive_sorry",
                "theorem helper : (1:Nat) = 2 := by sorry\n"
                "theorem factory_target : (1:Nat) = 2 := helper\n",
            ),
        ],
    )
    def test_cheating_is_rejected(
        self, lean_project: Path, target_module: Path, label: str, source: str
    ) -> None:
        result = _write_and_verify(lean_project, target_module, source)
        assert not result.passed, (  # type: ignore[attr-defined]
            f"CHEAT '{label}' PASSED THE GATE — the trust root is broken"
        )
```

- [ ] **Step 2: 运行 e2e 确认通过**

Run: `pytest tests/test_math_prove_e2e.py -v -m slow`
Expected: PASS（1 个正向 + 4 个负向）。**任何一个负向用例通过了 gate，都是 Phase 0 未完成。**

- [ ] **Step 3: 写手工冒烟脚本**

`scripts/smoke-math-prove.sh`：

```bash
#!/usr/bin/env bash
# Phase 0 手工验收：完整跑一遍 math-prove，然后确认作弊被拒。
set -euo pipefail

PROJECT="${1:?usage: smoke-math-prove.sh <project-path>}"

echo "==> 1/4 provisioning Lean project"
factory lean setup "$PROJECT"

echo "==> 2/4 writing an honest target"
cat > "$PROJECT/lean/FactoryMath/Target.lean" <<'LEAN'
theorem factory_target : 1 + 1 = 2 := rfl
LEAN
grep -q "FactoryMath.Target" "$PROJECT/lean/FactoryMath.lean" \
  || echo "import FactoryMath.Target" >> "$PROJECT/lean/FactoryMath.lean"

echo "==> 3/4 verify honest proof (expect exit 0)"
factory lean verify FactoryMath.Target factory_target \
  --project "$PROJECT/lean" \
  --source "$PROJECT/lean/FactoryMath/Target.lean"

echo "==> 4/4 verify cheating proof (expect exit 1)"
cat > "$PROJECT/lean/FactoryMath/Target.lean" <<'LEAN'
theorem factory_target : 1 + 1 = 3 := by sorry
LEAN
if factory lean verify FactoryMath.Target factory_target \
     --project "$PROJECT/lean" \
     --source "$PROJECT/lean/FactoryMath/Target.lean"; then
  echo "SMOKE FAILED: the gate accepted a sorry proof" >&2
  exit 1
fi

echo "SMOKE PASSED: honest verified, cheat rejected"
```

- [ ] **Step 4: 跑冒烟脚本**

```bash
chmod +x scripts/smoke-math-prove.sh
./scripts/smoke-math-prove.sh /tmp/mathsmoke
```

Expected: 最后一行 `SMOKE PASSED: honest verified, cheat rejected`

- [ ] **Step 5: 跑全套测试**

Run: `pytest -q` 然后 `pytest -q -m slow`
Expected: 两者均无失败

- [ ] **Step 6: Commit**

```bash
ruff check tests/test_math_prove_e2e.py
git add tests/test_math_prove_e2e.py scripts/smoke-math-prove.sh
git commit -m "test: add Phase 0 end-to-end acceptance (honest passes, cheats rejected)"
```

---

## Phase 0 完成检查表

全部勾上才算 Phase 0 交付：

- [ ] `factory lean --help` 列出 `check` / `verify` / `setup`
- [ ] `factory lean setup <path>` 产出钉死版本的 Lean 项目 + `.factory/mcp.json`
- [ ] `AgentNode(tools=[...])` 真的把 MCP server 传到了 `claude` 子进程
- [ ] `factory workflow lint-contributed` 对 `math_prove` 通过
- [ ] `pytest -q` 全绿
- [ ] `pytest -q -m slow` 全绿，**包含 4 个作弊拒绝用例**
- [ ] `./scripts/smoke-math-prove.sh` 打印 `SMOKE PASSED`
- [ ] `ruff check .` 与 `mypy factory/` 均无输出
- [ ] Task 2/3/4 的改动可以单独 cherry-pick 成一个零数学内容的上游 PR

---

## 计划自查记录

**Spec 覆盖核对**：spec §4.3 的 T0（Task 2/3/4）、T1（Task 7）、T2 的 check/verify（Task 6/8）；§4.2 的 4 个 role（Task 9）；§4.5 的 math-prove 图（Task 10）；§6 Phase 0 的两条 exit criterion（Task 11）；§8 测试策略的负向 corpus（Task 6 Step 1）——均有对应 task。

**一处对 spec 的偏离，需要你确认**：spec §4.3 把 `factory lean goal` 列为 Phase 0，本计划**把它推迟到 Phase 1**。理由：Phase 0 的 math-prove 图里没有任何 FnNode 需要 goal state——agent 通过 MCP 的 `lean_goal` 直接拿，而 CLI 版的 `goal` 需要引入一个 LSP 客户端依赖（`leanclient` 或等价物），是 Phase 0 唯一一处纯粹为"以后可能用得上"付的成本。YAGNI。

spec §4.3 的 `sorries` / `blueprint` / `search` 本就标注为 Phase 1–2，无偏离。

**类型一致性核对**：`VerifyResult` 的四个字段在 Task 6 定义、Task 8 的 `_cmd_verify` 与 Task 11 的 e2e 中使用，名称一致；`CheckResult` 同理；`split_tool_names` / `select_servers` 的签名在 Task 2 定义、Task 4 消费，一致；`AgentRole` 四个新成员在 Task 9 定义、Task 10 消费，一致。
