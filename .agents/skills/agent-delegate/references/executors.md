# 执行器 CLI 参考手册（Claude Code / Codex / Antigravity）

优先使用 [../scripts/dispatch.py](../scripts/dispatch.py) 统一调度（内置按模式自适应默认 `effort`、`--shard` 并发分片、可选 `--timeout` 熔断、失败 `stderr` 透传、`--max-stdout-chars` / `--summary-only` 防上下文膨胀与 `--worktree` 隔离写）。本文件记录参数矩阵、完整示例、关键注意事项及无脚本时的原生回退命令。

---

## 一、模型与按模式自适应思考强度速查

| 执行器 | 默认模型 | `scout` 默认 | `review` 默认 | `write` 默认 | 支持 effort | 查询 / 传递方式 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `claude` | `claude-opus-5-5`（别名 `opus`） | `high` | `high` | `xhigh` | `low`, `medium`, `high`, `xhigh`, `max` | `--model` + `--effort`（支持别名如 `sonnet`） |
| `codex` | `gpt-6.2-astra` | `high` | `high` | `xhigh` | `low`, `medium`, `high`, `xhigh`, `max`, `ultra` | `-m` + `-c model_reasoning_effort="<effort>"` |
| `agy` | `gemini-4-neon` | `medium` | `high` | `high` | `low`, `medium`, `high`, `xhigh`, `max` | 运行 `agy models` 查询；通过 `--model` + `--effort` |

> **显式说明规范**：主控可根据任务复杂度手动传 `--effort` 覆盖上表默认值（例如简单文件定位降为 `medium`，复杂架构审查升为 `xhigh`），但**每次调度前须在回复中显式说明最终使用的执行器、模型、`effort`（及选档理由）与超时策略**。

---

## 二、`dispatch.py` 完整调用示例


示例中的 `/path/to/home` 代表当前用户的家目录。执行前先确认实际路径，直接把完整的绝对路径写入命令，保留宿主审批前缀匹配。

```bash
# 1) 多模块并发只读调研（按模式自适应 effort，默认不设硬超时，stdout 自动截断保上下文）
/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py \
  --executor agy --mode scout --repo /path/to/repo --brief /path/to/scout-brief.md \
  --shard "auth::梳理 src/auth 鉴权链与测试" \
  --shard "billing::梳理 src/billing 计费入口与依赖" \
  --shard "api::梳理路由注册与公共中间件"

# 2) 单工单编码实施（write 模式默认 xhigh，默认不设硬超时；续跑加 --resume <SESSION_ID>）
/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py \
  --executor codex --mode write --repo /path/to/repo --brief /path/to/wp01-brief.md

# 3) 同仓隔离并行写（--worktree：每个分片独占独立 git worktree 与分支，严禁重叠所有权）
/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py \
  --executor claude --mode write --worktree --repo /path/to/repo --add-dir /path/to/scratch \
  --brief /path/to/shared-wp-brief.md \
  --shard "wp01::Owned: src/auth/**; 实现 token 刷新并跑通 pytest tests/test_auth.py" \
  --shard "wp02::Owned: src/billing/**; 实现配额校验并跑通 pytest tests/test_billing.py"

# 4) 多视角独立审查（review 模式默认 high；如需强超时保护可显式附 --timeout <秒>）
/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py \
  --executor claude --mode review --summary-only --repo /path/to/repo --add-dir /path/to/diff-dir \
  --brief /path/to/review-brief.md \
  --shard "contract::契约一致性与向后兼容" \
  --shard "security::安全、权限隔离与输入校验" \
  --shard "edges::边界条件、异常路径与并发状态"
```

---

## 三、`dispatch.py` 关键行为、边界与退出码

- **原地可执行入口与前缀匹配规范**：`dispatch.py` 具备可执行权限并内置 `#!/usr/bin/env -S uv run --no-project`，调用时直接写绝对路径 `/path/to/home/.agents/skills/agent-delegate/scripts/dispatch.py ...`，不外包 `uv run` / `python3`、不使用 `$HOME` 或命令替换；若带引号的 `--shard` 文本导致宿主权限降级为精确匹配，可改用 `--shards-file <path>` 保持命令行纯字面参数。
- **`--timeout <秒>`（可选，默认 `0` 不限）**：默认不设总时长强杀，等待外部 Agent 正常结束或明确报错退出；仅在显式传入正数时按 POSIX 进程组终止超时子进程并以 **`124`** 退出。
- **失败 `stderr` 透传**：当外部执行器非零退出或未产出有效正文时，`dispatch.py` 自动从 `stderr.log` 提取过滤噪音后的末行关键错误，直接附在 `error` 字段与汇总表 `Summary / Error` 列，无需先翻日志文件定位。
- **`--shard` / `--shards-file` 与防膨胀**：
  - 仅在工作量较大且各分片上下文高度正交时拆片；中小规模或共享同一批后端代码核查的任务优先单次或 1–2 片，避免重复冷启动与木桶拖尾。
  - 支持重复 `--shard "名称::目标"`（仅当 `::` 左侧不含 `/` 与 `.` 且非多段无空格符号如 `std::collections::HashMap` 时拆分，避免误切 pytest 节点 ID 如 `tests/test_a.py::TestA::test_ok`）以及逐行/JSON 数组文件 `--shards-file`。
  - Brief 仅在包含字面 `{{SHARD}}` 时跳过末尾自动追加（防止只写 `{{SHARD_INDEX}}` 漏传分片目标）；单次模式若残留 `{{SHARD}}` 会向 stderr 告警。
  - stdout 默认每分片截断至 `--max-stdout-chars 2500`（`0` 不截断），或用 `--summary-only` 仅打印总表；`summary.md` 与各分片 `result.txt` 始终保存完整全文。
  - `write` 模式下必须同时传 `--worktree` 才允许并发分片，否则以退出码 `2` 拒绝。
- **`--worktree` 关键约束**：
  - 仅限 `--mode write`，禁止与 `--resume` 混用（续跑已有 worktree 直接传 `--repo <worktree_path> --resume <SESSION_ID>`）。
  - **基于 `--worktree-base`（默认 `HEAD`）创建**：**主仓未提交改动不会自动带入新 worktree**；依赖前置未提交改动的 WP 须串行执行或先在主仓做临时提交再开 worktree。
  - 脚本不会自动删除 worktree，必须先验收合并（Land）再手动清理；若分片建树中途遇路径冲突会回滚已建的空 worktree 与临时分支。
- **`--add-dir` 与 Codex 非交互加固**：
  - 启动前会校验所有 `--add-dir` 均存在且为目录（否则退出码 `2`）。
  - **写模式下 `--add-dir` 对外部 CLI 实际具备可读写权限**（`claude`/`codex`/`agy` 均如此），`board.md` 的只读要求依赖 Brief 契约，主控轻验收时须核查其未被修改。
  - `codex` 全模式自动附带 `-c approval_policy="never"`（消除非交互审批警告）与 `--disable multi_agent`（禁止内部尝试 spawn `collab` 子代理导致无 rollout 错及套娃）；只读模式（`scout`/`review`）不传递 `--add-dir`（因 `codex --add-dir` 授予可写权限），但自动附带 `--ephemeral --skip-git-repo-check`，因此可直接把多仓父目录作为 `--repo` 做跨仓只读调研，或将关键摘要内联进 Brief。
- **Codex 非致命 `error` 事件**：`dispatch.py` 区分终态 `turn.failed` 与普通 `error`（如重连提示）；当退出码为 `0`、无 `turn.failed` 且产出有效最终回复时，普通 `error` 仅记录为 `warnings` 而不误判失败。

---

## 四、Worktree 合并落地（Land）与清理常用命令

```bash
# 1) 在隔离 worktree 内检查改动与越界情况（默认沙箱）
git -C <worktree_path> status --short
git -C <worktree_path> diff --stat

# 2) 方式 A（多 worktree 连续落地主仓默认推荐）：patch 落地到主工作区（含新增未跟踪文件时先 add -N）
git -C <worktree_path> add -N .
git -C <worktree_path> diff --binary HEAD > /tmp/wp.patch
git -C <main_repo> apply --check /tmp/wp.patch && git -C <main_repo> apply /tmp/wp.patch

# 3) 方式 B（仅适合主仓干净时单次合入，不建议多 worktree 连续使用以防暂存区冲突）：
git -C <worktree_path> add -A && git -C <worktree_path> commit -m "wip: land worktree"
git -C <main_repo> merge --squash <worktree_branch>

# 4) 主仓集成回归通过后，清理 worktree 与临时分支（严禁在落地验收前执行）
git -C <main_repo> worktree remove --force <worktree_path>
git -C <main_repo> branch -D <worktree_branch>
```

---

## 五、各执行器原生命令参考（无脚本回退用）

### 1. Claude Code CLI (`claude`)

- **只读调研 / 独立审查**：
  ```bash
  cd <target_repo> && claude --print --verbose --output-format stream-json \
    --model claude-opus-5-5 --effort xhigh --no-session-persistence \
    --tools "Read,Glob,Grep" --allowedTools "Read,Glob,Grep" \
    --permission-mode dontAsk --strict-mcp-config --disable-slash-commands \
    --setting-sources user --settings '{"disableAllHooks":true}' \
    < <brief.md> > <raw.jsonl>
  ```
- **受限写实施**（续跑加 `--resume <SESSION_ID>`）：
  ```bash
  cd <target_repo> && claude -p --model claude-opus-5-5 --effort xhigh \
    --permission-mode auto \
    --disallowedTools "Bash(git commit)" "Bash(git commit *)" "Bash(git push)" "Bash(git push *)" "Bash(git reset)" "Bash(git reset *)" "Bash(git checkout)" "Bash(git checkout *)" "Bash(git switch)" "Bash(git switch *)" "Bash(git restore)" "Bash(git restore *)" "Bash(git clean)" "Bash(git clean *)" \
    --output-format json < <brief.md> > <raw.json>
  ```

### 2. Codex CLI (`codex`)

- **只读调研 / 独立审查**：
  ```bash
  codex exec -C <target_repo> -s read-only --ephemeral --skip-git-repo-check \
    -m gpt-6.2-astra -c model_reasoning_effort="high" -c approval_policy="never" \
    --disable multi_agent --json -o <last_message.txt> - < <brief.md> > <raw.jsonl>
  ```
- **受限写实施**：
  ```bash
  codex exec -C <target_repo> -s workspace-write \
    -m gpt-6.2-astra -c model_reasoning_effort="xhigh" -c approval_policy="never" \
    --disable multi_agent --json -o <last_message.txt> - < <brief.md> > <raw.jsonl>
  ```
- **续跑写会话**（注意：`codex exec resume` 不接受 `-C` / `-s` / `--add-dir`，须在目标仓库目录执行）：
  ```bash
  cd <target_repo> && codex exec resume \
    -m gpt-6.2-astra -c model_reasoning_effort="xhigh" -c approval_policy="never" \
    --disable multi_agent --json -o <last_message.txt> <SESSION_ID> - < <fix-brief.md> > <raw.jsonl>
  ```

### 3. Antigravity CLI (`agy`)

- **只读调研 / 独立审查**：
  ```bash
  cd <target_repo> && agy --model gemini-4-neon --effort high \
    --mode plan --sandbox --disable-slash-commands --output-format stream-json \
    --settings '{"permissions":{"deny":["write_file(*)","command(*)","mcp(*)","read_url(*)","execute_url(*)"]}}' \
    -p "<brief_text>" > <raw.jsonl>
  ```
- **受限写实施**（续跑加 `--conversation <CONVERSATION_ID>`）：
  ```bash
  cd <target_repo> && agy --model gemini-4-neon --effort high \
    --mode auto --sandbox --output-format stream-json \
    --settings '{"permissions":{"deny":["command(git commit)","command(git push)","command(git reset)","command(git checkout)","command(git switch)","command(git restore)","command(git clean)","command(regex:.*\\bgit\\s+(commit|push|reset|checkout|switch|restore|clean)\\b.*)"]}}' \
    -p "<brief_text>" > <raw.jsonl>
  ```
- **提取 `agy` 结果**：
  ```bash
  jq -r 'select(.event == "result") | .result | (.error // empty), .response' <raw.jsonl>
  ```
