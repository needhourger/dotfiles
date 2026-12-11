# 通用多 Agent 调度 Brief 与契约板模板

每次调度前将对应模板写入临时/scratch 文件（如 `<scratch_dir>/<task>-brief.md`），通过 `scripts/dispatch.py --brief <file>` 传给目标执行器（`claude` / `codex` / `agy`）。

> 并发分片提示：使用 `--shard` / `--shards-file` 时，模板中的 `{{SHARD}}`、`{{SHARD_NAME}}`、`{{SHARD_INDEX}}` 会自动替换；未写占位符时脚本会自动在末尾追加分片专属目标。

---

## 模板 1：只读调研 Brief（`--mode scout`，支持单次与 `--shard` 并发分片）

```markdown
# 只读调研：<任务标题>

## 仓库与调研分片
- 目标仓库：`<target_repo>`
- 共享契约板（只读，如有）：`<board_md_path>`
- 本次调研目标（分片 `{{SHARD_INDEX}}`）：`{{SHARD}}`

## 约束与负向边界（禁止修改文件、禁止嵌套委派、禁止无关发散）
- **只读源码与 diff**：仅读取本次目标涉及的源码与 git diff，**严禁**扫描压缩包、图片、设计稿原件（如 `figma/`、`*.zip`、`*.png`）或无关二进制/外部目录。
- **聚焦目标**：不要尝试调用内部 subagent/collab 工具；遵守根目录 `AGENTS.md` / `CLAUDE.md`，不要粘贴大段源码。
- 输出要求（若无特殊展开要求，控制在 400 字以内精炼报告）：
1. **现状定位**：关键文件路径与精确行号（`path:line`）及核心数据流/调用链。
2. **推荐改动方案**：涉及文件、每处改动要点及建议的文件所有权边界。
3. **风险与未决歧义**：潜在回归点、需提前拍板的契约缺口。
4. **建议可机检 Done 命令**：最直接可验证改动的测试/类型检查/lint 命令。
```

---

## 模板 2：编码实施 Brief（`--mode write`，含所有权 + 可机检 Done + 阻塞自停）

```markdown
# 实施工单：<WP-ID / 任务标题>

## 1. 上下文与权威契约
- 目标工作目录（唯一允许写入目录）：`<target_repo_or_worktree>`
- 共享契约板（只读，严禁修改，多工单时填写）：`<board_md_path>`
- 动工前先阅读仓库根目录的 `AGENTS.md` / `CLAUDE.md`（若存在）并严格遵守。

## 2. 独占文件所有权（File Ownership）
- **独占可写路径（Owned Paths，仅允许修改/新增这些路径）**：
  - `<path_or_dir_1>`
  - `<path_or_dir_2>`
- **只读参考路径（Read-Only，可查阅但严禁修改）**：
  - `<shared_types_or_contract_paths>`
- **明确禁区（Out of Scope，归属其他工单或严禁触碰）**：
  - `<other_wp_paths / lockfiles / unrelated_modules>`

## 3. 本工单实现要求
1. <具体实现项 1：目标文件、接口契约、预期行为>
2. <具体实现项 2>
3. <必须补齐或更新的自动化测试>

## 4. 可机检 Done 标准（Machine-Checkable DoD）
全部满足且以下命令真实退出码均为 `0` 方可标记 `completed`（修改后请自行跑通，若失败请自行定位修复直到全绿再退出）：
- `<command 1: 如 uv run pytest -q tests/test_xxx.py>`
- `<command 2: 如 pnpm typecheck / lint>`
- 产物断言：<例如新增 API 路径、导出符号或特定用例数>

## 5. 阻塞自停协议（Stop-on-Block，严禁猜测硬改）
遇到以下任一情况，**立即停止编码，严禁猜测实现或越界修改**，直接汇报 `status: blocked`：
1. 实现需要修改 **Owned Paths 之外** 的文件（如公共契约、锁文件、数据库迁移或其他工单文件）；
2. 需求或 `board.md` 中存在**未定义或互相矛盾**的字段、错误码或行为约定；
3. 依赖的前置产出缺失，或受外部环境限制无法执行 Done 验收命令。

## 6. 硬性红线
- **严禁执行** `git commit`、`git push`、`git reset`、`git checkout`、`git switch`、`git restore`、`git clean` 或切换分支。
- **严禁修改**目标工作目录及 Owned Paths 以外的任何文件。
- **严禁嵌套委派**：不要再调用其他外部 Agent CLI（`claude`/`codex`/`agy`），请在当前会话内亲自完成。
- **工具链与锁文件红线**：遵守本机 `uv` / `fnm` / `pnpm` 规则；未经明确允许严禁新增 `uv.lock` 或改写既有锁文件。

## 7. 最终汇报格式（保持极简）
任务结束时仅返回以下结构，不要粘贴冗长日志：
- **状态**：`completed` / `partial` / `blocked`
- **变更文件**：逐行 `- path (created|modified|deleted): 一句话说明`
- **核心改动**：3–6 条精炼要点
- **实测 Done 命令与结果**：逐条列出真实执行过的命令与退出结果（严禁编造）
- **阻塞点与所需决策**（仅 `blocked`/`partial` 时填写，否则写“无”）：精确说明缺什么契约或需越界动哪个文件
```

---

## 模板 3：定点修复 / 配额故障接力 Brief（`--mode write`，新会话）

```markdown
# 定点修复 / 接力收尾：<WP-ID / 任务标题>

## 1. 上下文与现有进度
- 目标工作目录（唯一允许写入目录）：`<target_repo_or_worktree>`
- 共享契约板（只读，如有）：`<board_md_path>`
- 场景说明：<独立 Review 复核定点修复 | 前序执行器配额/超时中止，基于工作区已有改动接力收尾>
- **已保留的现有改动（勿推倒重来，检查后在其基础上推进）**：
  - `<file_1>: <已完成内容简述>`

## 2. 独占文件所有权（File Ownership）
- **仅允许修改**：`<owned_paths>`
- **明确不改项（已判定误报、延后或非本工单范围）**：`<explicit_do_not_touch>`

## 3. 本次待完成 / 需修复清单
1. **[<编号>] <标题>**（`<file:line>`）
   - 根因/目标：<简述>
   - 预期修法与必补测试：<具体要求>

## 4. 可机检 Done 标准与阻塞自停
- 必须自行跑通以下回归命令直到退出码均为 `0`：
  - `<targeted test command>`
  - `<regression command>`
- 若发现需要修改 Owned Paths 以外的文件或存在契约冲突，**立即停下报 `status: blocked`**，禁止猜测硬改。
- 严禁 `git commit` / `git push` / `git reset` / `git checkout` / `git switch` / `git restore` / `git clean`；严禁污染锁文件；严禁嵌套委派。
- 按极简格式汇报：状态、变更文件、修复/收尾要点、实测命令结果、阻塞点/遗留风险。
```

---

## 模板 4：全新只读独立审查 Brief（`--mode review`，支持单视角与 `--shard` 多视角并发）

```markdown
# 独立只读代码审查：<任务标题>

## 审查范围与视角
- 目标仓库：`<target_repo>`
- 共享契约板（只读，如有）：`<board_md_path>`
- 原始需求简述：<2-4 句话说明本次改动目标与核心约束>
- 待审材料：请只读检查未提交改动快照 `<diff_bundle_path>`（并结合仓库源码核实调用方、边界与测试）。
- **本分片专属审查视角（`{{SHARD_INDEX}}`）**：`{{SHARD}}`

## 审查原则（聚焦确凿缺陷，禁止无关发散与嵌套委派）
请严格聚焦本分片分配的审查视角，仅查阅待审 diff 及直接关联源码/测试（严禁扫描无关压缩包、图片或二进制资源，严禁嵌套调用其他 Agent），核实确凿代码证据（逻辑/边界/异常路径、并发与状态一致性、安全与权限、契约偏差、测试缺口）。

## 输出格式
仅报告有确凿代码证据的问题，按 `P0 / P1 / P2 / P3` 排序：
- `[P1] 标题 — path/to/file:line`：触发条件、影响与最小修复建议。
- 末尾附 1–2 句总体评价与测试缺口；本视角完整审查且无确凿缺陷时直接写 `No findings.`。
```

---

## 模板 5：轻量独立 Verifier Brief（可选，`--mode review`，只读契约与测试质量核验）

```markdown
# 独立验收核查（Verifier）：<任务标题>

## 核验范围
- 目标仓库：`<target_repo>`
- 共享契约板（只读）：`<board_md_path>`
- 变更快照（只读）：`<diff_bundle_path>`
- 主控已跑通的命令与退出码摘要：<列出 A 已执行的命令与结果>

## 核验清单（只读，禁止改文件、禁止嵌套委派）
请对照 `board.md` 与实际 Diff/源码逐项核验：
1. **契约与范围**：是否完整落实锁定契约？有无越界修改非 Owned Paths？
2. **测试真实性**：新增/修改的测试是否真正覆盖核心逻辑与失败边界（无空壳断言、无跳过/硬编码通过）？
3. **隐蔽回归**：是否存在未覆盖的调用方破坏、配置/锁文件污染或向后兼容问题？

## 输出格式（不超过 250 字）
- **VERDICT**：`PASS` 或 `FAIL`
- **核验要点**：3–5 条精简结论（附 `path:line` 证据）
- **阻断项**（仅 `FAIL` 时列出，按 P0/P1 排序）：具体文件位置与最小修复方向
```

---

## 模板 6：共享契约板 `board.md`（仅 Agent A 维护，所有 B 只读）

```markdown
# 共享契约板：<项目 / 需求标题>

> 本文件由主控 Agent A 独占维护，所有执行器 B 仅可只读引用，严禁修改。

## 1. 全局目标与非目标
- 目标：<1-3 句>
- 非目标：<明确不做>

## 2. 已锁定契约（严禁执行器自行变更）
- 接口/数据结构：<精确路径、字段、错误码>
- 工程红线：<工具链、迁移、兼容性约定>

## 3. 工单与独占文件所有权表
| WP | 负责执行器 | Owned Paths（独占可写） | 可机检 Done 命令 | 状态 | Worktree / 分支 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| WP-01 | codex/xhigh | `src/auth/**`, `tests/test_auth.py` | `pytest -q tests/test_auth.py` | pending | - |
| WP-02 | claude/xhigh | `src/billing/**`, `tests/test_billing.py` | `pytest -q tests/test_billing.py` | pending | - |

## 4. 前置产出与已拍板决策
- <WP-01 完成后由 A 补写 2-3 行关键导出/接口摘要，供下游只读引用>
```
