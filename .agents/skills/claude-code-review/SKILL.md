---
name: claude-code-review
description: 当用户要求用 Claude Code 交叉审查 Git 工作树、分支差异或指定提交时使用。可分别指定模型和思考强度，默认 Opus 5.5 和 xhigh，由当前助手复核 Claude 的发现。
---

# Claude Code 交叉审查

从目标仓库运行脚本（底层复用 `agent-delegate/scripts/git_review.py` 与 `dispatch.py --mode review`），启动独立的 Claude Code 只读会话。将用户指定的模型、思考强度和关注点分别传给 `--model`、`--effort` 和 `--instructions`；超大改动可附加 `--timeout`（超时以 `124` 退出）及重复 `--shard "视角名::说明"` 并发多视角拆审。模型接受 Claude Code 支持的 ID 或别名，默认 `claude-opus-5-5`；思考强度可选 `low`、`medium`、`high`、`xhigh`、`max`，默认 `xhigh`，两项可独立覆盖。

```sh
uv run --no-project "$HOME/.agents/skills/claude-code-review/scripts/review.py" --repo .
uv run --no-project "$HOME/.agents/skills/claude-code-review/scripts/review.py" --repo . --base main --model sonnet --effort high --timeout 300
uv run --no-project "$HOME/.agents/skills/claude-code-review/scripts/review.py" --repo . --commit HEAD~2 --instructions '重点检查旧格式的兼容性'
uv run --no-project "$HOME/.agents/skills/claude-code-review/scripts/review.py" --repo . --base main --timeout 300 --shard "security::安全与权限" --shard "edges::边界与并发"
```

核对脚本回显的审查目标、模型和思考强度。

- 默认分别审查暂存、未暂存改动和未忽略的新文件。同一文件有两层改动时，按对应补丁定位。
- `--base` 审查比较引用与 HEAD 的合并基点到当前工作树的 Git 差异。优先选本地分支，上游领先时选上游，本地分支缺失时尝试其配置的上游。
- `--commit` 在临时检出的源码版本上审查相对第一父提交的差异，根提交与空树比较。

目标差异为空时直接告知用户。其余情况等待进程结束：脚本已自动提取干净的审查结论输出到标准输出，同时在回显的临时目录保留 `diffs/`、`brief.md` 及原始输出（单次模式：`raw.jsonl`、`stderr.log`、`result.txt`、`meta.json`；分片模式：`summary.md`、`summary.json` 与 `shards/`）。

## 复核与报告

使用对应版本的差异、源码、调用点或测试，逐条核实 Claude 报告的问题是否由本次改动引入、何时触发、影响什么。暂存文件可用 `git show :路径` 读取，历史提交用 `git show 提交:路径`。合并重复根因，只报告核实成立的 Claude 发现。

按严重度从 `P0` 至 `P3` 排序输出，每项以 `[P1] 祈使句标题 — path/to/file:line` 开头，行号落在对应差异上，随后用一小段说明触发条件和影响。最后简述总体评价及重要测试缺口。完整审查且复核后没有成立的发现时写 `No findings.`。

进程失败、超时（`124`）、最终回复为空、只给出计划或未覆盖目标时，报告“审查未完成”，说明原因、未覆盖范围及原始输出路径。已有部分结果时可列出其中核实的发现。如宿主沙箱阻止 Claude Code 联网或访问其运行目录，按宿主权限流程重试。模型或档位不可用时报告实际错误，保留用户指定的参数。
