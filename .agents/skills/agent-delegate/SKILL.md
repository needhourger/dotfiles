---
name: agent-delegate
description: 按 effort 调 claude/codex/agy 调研编码审查省量提质。纯审：claude-code-review/antigravity-review。
---

# 通用多 Agent 省量高质协作协议（A 调度 B）

核心定位：**当前主控（Agent A）只做低消耗、高杠杆的定标、维护契约板、派单、确定性验收、合并落地与收口；目标 CLI（Agent B：`claude` / `codex` / `agy`）按指定模型与 `--effort` 承担调研、编码、自测自愈闭环与独立审查。** 支持任意 A/B 组合与异构互补。

**反模式红线**：严禁自由群聊（B 之间互发消息讨论）、严禁套娃委派（B 反向调 C，Codex 已默认 `--disable multi_agent`）、严禁常驻轮询监控进程（一律由单次 `dispatch.py` 后台执行并等待其正常结束或明确报错退出）。

## 一、角色边界与 A 侧省量铁律

| 职责 | Agent A（轻量调度与验收官） | Agent B（重活执行器：`claude`/`codex`/`agy`） |
| :--- | :--- | :--- |
| 上下文与探索 | 维护只读 **`board.md`**；1 次 `--shard` 并发调研收总表，**禁替 B 通读源码** | 只读引用 `board.md`；并行通读指定模块定位根因 |
| 编码与自愈 | 划定**独占文件所有权**与**可机检 Done**；不介入试错，异常时接力 | 在独占边界内编码自测到全绿；缺契约/需越界**立即报 `blocked` 自停** |
| 验收与版本 | 轻验收 + 抽检高风险 Diff + 掌控 worktree 落地清理与 `git commit` | 全新只读审查/验真；严禁破坏性 Git 操作 |

**省量与防踩坑硬规则**：
1. **契约板去重**：多工单（≥2 WP）将目标、锁定契约、所有权表与前置产出写入 `<scratch_dir>/board.md`，各 Brief 仅一行引用。
2. **按规模与正交度分片（避免过度冷启动）**：仅在总量较大且上下文高度正交时使用 `--shard`（如多视角独立审查、大仓库互不依赖子模块）；中小规模增量任务或高度共享同一后端上下文的文件组优先**单次或 1–2 片**，避免冷启动重复读公共上下文；stdout 默认每分片截断至 `--max-stdout-chars 2500`（支持 `--summary-only`），全文保存在 `summary.md` 与各分片 `result.txt`。
3. **默认不设硬超时，以明确失败为准**：后台等待外部 CLI 几乎零主控 token 消耗，因此默认 `--timeout 0`（不设总时长强杀），等待外部 Agent 自然完成或因严重错误（API 异常、非零退出、`turn.failed` 等）退出；仅当用户或特定流程显式要求上限时才传 `--timeout`。
4. **自适应 `effort` 必须显式说明**：`dispatch.py` 按 `--mode` 自动选择默认思考强度，主控也可结合任务复杂度微调 `--effort`；**每次派单时必须在回复中显式说明生效的 `执行器 / 模型 / effort（及选档理由）/ 超时策略`**，便于用户随时覆盖。
5. **验收只取信号**：本地验真用 `git status --short`、`git diff --stat`、`pytest -q --tb=short`，全绿时不拉全文日志。
6. **续跑与新会话分离**：同工单微调用 `--resume <SESSION_ID>`；独立 Review、Review 修复与故障接力必须**新开无历史会话**。

## 二、统一调度入口（[scripts/dispatch.py](./scripts/dispatch.py)）

- **按模式自适应默认参数**（可按次覆盖 `--model` / `--effort`，完整参数矩阵与原生命令回退见 [references/executors.md](./references/executors.md)）：
  - `claude`（`claude-opus-5-5`）：`scout` `high` / `review` `high` / `write` `xhigh`
  - `codex`（`gpt-6.2-astra`）：`scout` `high` / `review` `high` / `write` `xhigh`（自动附带 `-c approval_policy="never"` 与 `--disable multi_agent`，只读模式另附 `--skip-git-repo-check`）
  - `agy`（`gemini-4-neon`）：`scout` `medium` / `review` `high` / `write` `high`
- **常用调用示例**（模板见 [references/brief-templates.md](./references/brief-templates.md)，更多并发与 worktree 示例见 [references/executors.md](./references/executors.md)）：


示例中的 `/path/to/home` 代表当前用户的家目录。执行前先确认实际路径，直接把完整的绝对路径写入命令，保留宿主审批前缀匹配。

```bash
# 1) 单工单编码实施（自带自测自愈，默认不设硬超时；同仓隔离并行加 --worktree）
/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py \
  --executor codex --mode write --repo /path/to/repo --brief /path/to/wp01-brief.md

# 2) 并发分片（多模块 scout 或多视角 review，按模式自适应 effort，1 次调用输出汇总表；可用 --summary-only 进一步省量）
/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py \
  --executor claude --mode review --repo /path/to/repo --add-dir /path/to/diff-dir \
  --brief /path/to/review-brief.md \
  --shard "contract::契约一致性" --shard "security::安全与权限" --shard "edges::边界与并发"
```

- **安全与沙箱边界**：
  - 严禁传入 `--dangerously-skip-permissions`、`--allow-dangerously-skip-permissions`、`--permission-mode bypassPermissions`、`--dangerously-bypass-approvals-and-sandbox`；写模式禁止 `git commit/push/reset/checkout/switch/restore/clean`。
  - **固定前缀与宿主沙箱拆分**：一律直接调用可执行绝对路径 `/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py ...`（脚本已内置 `#!/usr/bin/env -S uv run --no-project`），不要外包 `uv run` / `python3`、不要使用 `$HOME` 变量展开或命令替换，以便命中宿主前缀白名单；仅 `dispatch.py` 命令本身单独申请放行/联网权限，所有本地 `git` 核查、落地、清理与测试拆回默认沙箱，严禁拼接在同一命令链。
  - **写模式 `--add-dir` 权限提示**：写模式传 `--add-dir` 对外部 CLI 实际具备**可读写权限**，`board.md` 只读依赖 Brief 契约约束，主控轻验收时须顺带核查 `board.md` 未被改动。

## 三、核心编排闭环

### Step 1：定标、建契约板与分诊（Agent A + 用户）
1. 对齐需求、验收标准与执行器/模型；按任务复杂度自适应选定 `effort` 并在派单时**显式告知用户选档理由与超时策略**；大型正交任务可用 `--mode scout --shard` 并发调研，中小增量任务优先单次或 1–2 片。
2. 多工单必建 `<scratch_dir>/board.md`（仅 A 维护，所有 B 只读；`codex` 只读模式不传 `--add-dir`，但已自动开启 `--skip-git-repo-check`，可直接以包含多仓与参考目录的父目录作 `--repo` 或在 Brief 中内联关键段落）。

### Step 2：契约化派单、隔离并行与阻塞自停（Agent B）
1. 每份写 Brief 明确三要素：**独占文件所有权（Owned Paths）**、**可机检 Done 命令**、**阻塞自停协议**。
2. 同仓并行写必须满足“所有权零重叠 + `--worktree`”。注意：`--worktree` 基于 `--worktree-base`（默认 `HEAD`），**主仓未提交改动不会自动带入新 worktree**，有前置未提交依赖的 WP 须串行或先在主仓做临时提交。
3. 收到 `status: blocked`（契约缺失/冲突或需越界修改）时，A 先与用户拍板并更新 `board.md` 后重派，禁止 B 猜测硬改。

### Step 3：配额/错误/故障无缝接力（B1 → B2 Relay）
若 B1 遇限额、网络/API 严重报错、非零异常退出、显式 `--timeout` 熔断（`124`）或连续 2 轮自愈失败：
1. **保留现场**：严禁 `git reset` 丢弃已有合法改动；
2. **轻量盘点**：A 跑 `git status --short` / `git diff --stat`（必要时查日志与局部 diff）确认已完成与剩余项；
3. **异构接力**：用模板 3 写清“保留已有改动 + 剩余待办 + Done 命令”，换另一执行器/模型 B2 以全新 `write` 会话在同一目录（或同一 worktree：传 `--repo <worktree_path>` 且不重复传 `--worktree`）收尾。

### Step 4：Worktree 先验收合并（Land），再清理（Cleanup）
1. **隔离验收**：A 在各 `worktree_path` 核查 `git status --short` / `git diff --stat`（无越界）并独立跑通 Done 命令。
2. **合并落地**：多 worktree 连续落地主仓**默认推荐方式 A**（`git diff --binary HEAD` + `git apply`）；方式 B（`merge --squash`）仅适合主仓干净时单次合入（命令见 [references/executors.md](./references/executors.md)）。
3. **集成验证与清理**：全部合入主仓并跑通集成回归后，再执行 `git worktree remove --force` 与 `git branch -D`；**严禁落地验证前删 worktree**。

### Step 5：轻验收 + 独立审查 / 可选 Verifier + 精炼收口
1. **A 必做轻验收（默认沙箱）**：核查 `git status --short`、`git diff --stat`（无越界、无意外锁文件/`uv.lock`、`board.md` 未被篡改、无私自提交），独立重跑核心测试并抽读高风险 Diff。
2. **多视角独立 Review（中高风险必做）**：用 `--mode review --shard` 异构并发审（禁 `--resume`）；真问题新开 `write` 会话按模板 3 定点修复并复验。
3. **可选轻量 Verifier**：并行合入或高风险改动后，可按模板 5 派低/中成本全新只读会话对照 `board.md` 核验契约与测试真实性，返回 `PASS/FAIL`。
4. **精炼收口**：汇报执行器/模型/effort、改动摘要、实测结果与剩余风险；默认保持未提交待用户确认。
