# Lean 环境勘测（2026-08-25）

Task 1 的交付物。一次性 spike，代码已丢弃，只留测量结果。

跑在 `/export/scratch_large/ding/tmp/lean-spike`（本地 NVMe），**不是** NFS home ——
理由见下面的「文件数」一行。

## 钉死的版本

- `LEAN_TOOLCHAIN`: `leanprover/lean4:v4.33.1`
- `MATHLIB_REV`: `0df444a360eaa60ab8c11dca51a86af692955474`

工具版本：`elan 4.2.3 (b6cec7e10 2026-06-08)`，`Lake 5.0.0-src+819816b (Lean 4.33.1)`。

注意 toolchain 不是我选的：`lake new <name> math` 加 `lake update` 之后，mathlib 把
`lean-toolchain` 钉到它自己要求的版本。这是对的行为，照抄即可。

## 测量

| 项 | 值 |
|---|---|
| `lake update` | 8 秒 |
| `lake exe cache get` | 6 秒 |
| cache 后 `lake build` | 2 秒 |
| `.lake` 磁盘占用 | **7653 MB** |
| `.lake` 文件数 | **140,584** |

**这三个秒数具有误导性，不要拿去做容量规划。** `lake new <name> math` 会在
post-update hook 里就把 mathlib 的预编译 cache 拉下来并解压（日志：`Already
decompressed 8690 file(s)`），所以后面 `lake update` / `cache get` / `build` 三步测到的
都是**热态**。真正的冷启动成本落在未被单独计时的 `lake new` 那一步里。整个 spike
从零到完成约 10 分钟，其中绝大部分是 toolchain 下载（~970 MB）加 mathlib cache 下载。

**140,584 个文件是这次勘测最重要的一个数字。** 它决定两件事：

1. Lean 项目**不能放 NFS home**。这台机器的 `~` 是 NFS（`cse-fs-home-04`），十四万个
   小文件的 stat 风暴会让 `lake build` 和 LSP 慢到不可用。`factory lean setup` 默认应
   落在本地盘，或至少在文档里写明这一点。
2. Phase 2 容器化时，7.6 GB / 14 万文件**不应该烤进镜像层**。烤进去会让镜像推拉都变成
   分钟级。应该走 volume 挂载 + 首次运行时 `cache get`，或者单独一个 cache 镜像层按
   mathlib rev 打标签。

## `lake env lean --json` 输出格式

Task 8 的 `parse_diagnostics` 依赖这个格式。实测：

**成功**：`exit=0`，**stdout 为空**（0 字节）。

**错误**：`exit=1`，每行一个 JSON 对象：

```json
{"caption":"","data":"Type mismatch\n  rfl\nhas type\n  ?m.16 = ?m.16\nbut is expected to have type\n  1 + 1 = 3","endPos":{"column":36,"line":2},"fileName":"Mathspike/SpikeBad.lean","isSilent":false,"keepFullRange":false,"kind":"[anonymous]","pos":{"column":0,"line":2},"severity":"error"}
```

**sorry 警告**：

```json
{"caption":"","data":"declaration uses `sorry`","endPos":{"column":19,"line":2},"fileName":"Mathspike/SpikeSorry.lean","isSilent":false,"keepFullRange":false,"kind":"hasSorry","pos":{"column":8,"line":2},"severity":"warning"}
```

字段 `severity` / `data` / `pos.{line,column}` 与计划里 `parse_diagnostics` 的设计吻合。

**一处可改进**：sorry 诊断带 `"kind":"hasSorry"`，比「`data` 里含子串 `sorry`」精确得多
（后者会误命中任何碰巧提到 sorry 的警告文本）。计划已据此更新为优先用 `kind`，子串作
兜底。

## `#print axioms` 的真实输出 —— 本次勘测最重要的发现

Task 6 的验证器**全部机制**建立在这个输出上，所以先证实再写代码：

```
'ax_clean'       does not depend on any axioms
'ax_sorry'       depends on axioms: [sorryAx]
'ax_native'      depends on axioms: [propext, ax_native._native.native_decide.ax_1_1]
'ax_uses_custom' depends on axioms: [ax_custom]
'Nat.add_comm'   does not depend on any axioms
```

### 发现：`native_decide` 不产生 `Lean.ofReduceBool`

计划与 spec 原本都写着 `native_decide` 会以 `Lean.ofReduceBool` / `Lean.ofReduceNat`
的形式出现在公理列表里。**在 Lean 4.33.1 上这是错的。** 实际产生的是一个
**逐声明生成的公理名**：

```
<declaration>._native.native_decide.ax_1_1
```

即 `native_decide` 每用一次就铸造一个新公理，名字里带着使用它的那条声明。

**机制依然成立，而且这恰恰证明了白名单设计是对的。** 验证器只放行
`{propext, Quot.sound, Classical.choice}` 三个名字，任何未知名字一律拒——所以它不需要
预测生成名就能挡住 `native_decide`。换成黑名单（「禁止 `Lean.ofReduceBool`」）会在这个
Lean 版本上**完全失效**，而且失效得静默。

已据此修正：
- `verifier.py` 的文档字符串（不再声称 `Lean.ofReduceBool`）
- Task 6 的 `test_cheating_patterns_are_rejected`，`native_decide` 一行的期望违规串从
  `"Lean.ofReduceBool"` 改为 `"_native.native_decide"`
- spec §4.3 的对应表格
- 保留一个以 `Lean.ofReduceBool` 为输入的**纯解析**测试（解析器仍应能解析这种名字），
  并新增一个针对生成名形态（含 `.` 与 `_`）的解析测试

### 其他确认

- `rfl` 证明的定理：**零公理**（连 `propext` 都没有）
- sorry：`sorryAx`，与设计一致
- 自定义 `axiom`：按名字出现，与设计一致
- 含 sorry 的模块被 import 时会冒 `warning: declaration uses \`sorry\``，但
  `#print axioms` 的 harness 仍能正常工作

## lean-lsp-mcp

`uvx lean-lsp-mcp` 可用（43 个包，39ms 装完，exit 0）。相关 flag：

```
--lean-project-path LEAN_PROJECT_PATH
--repl / --repl-timeout          # REPL 模式，据文档快约 5x
--loogle-local / --loogle-cache-dir
--disable-tools DISABLE_TOOLS
--transport {stdio,streamable-http,sse}
```

`--lean-project-path` 存在，所以 Task 7 的 `render_mcp_config` 用 `cwd` +
`LEAN_PROJECT_PATH` 环境变量是可行的；也可以改用这个显式 flag，二选一即可。

## 对后续 phase 的结论

1. **Phase 0**：`factory lean setup` 默认落地路径要避开 NFS，或至少警告。
2. **Phase 2 容器化**：7.6 GB / 14 万文件不进镜像层，走 volume + 按 mathlib rev 打标签的
   cache。镜像里只装 elan + toolchain（~970 MB），mathlib cache 运行时拉。
3. **验证器设计已被实测证实**：白名单优于黑名单，且这个优势是可观测的（本次就撞上了
   一个会让黑名单静默失效的版本差异）。
