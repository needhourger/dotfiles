---
name: antigravity-review
description: 当用户指定用 Google Antigravity 审查未提交改动、指定提交或分支差异时使用。模型和思考强度可分别指定，默认 Gemini 4 Neon 和 high。保留 agy 原始输出，由当前助手复核并按严重度报告。
---

# Antigravity 代码审查

从目标仓库运行脚本（底层复用 `agent-delegate/scripts/git_review.py` 与 `dispatch.py --mode review`）。每次启动新的 `agy -p` 只读会话，默认传入 `--model gemini-4-neon --effort high`。将用户指定的模型和思考强度分别传给 `--model`、`--effort`，两项可独立覆盖；超大改动可附加 `--timeout`（超时以 `124` 退出）及重复 `--shard "视角名::说明"` 并发多视角拆审。

用 `agy models` 查询当前账号可用的模型和档位。例如，列表中的 `gemini-4-neon-xhigh` 对应 `--model gemini-4-neon --effort xhigh`。CLI 识别 `low`、`medium`、`high`、`xhigh`、`max`，每个模型支持的档位以实际列表为准。

```sh
uv run --no-project "$HOME/.agents/skills/antigravity-review/scripts/review.py" --repo .
uv run --no-project "$HOME/.agents/skills/antigravity-review/scripts/review.py" --repo . --effort xhigh --timeout 300
uv run --no-project "$HOME/.agents/skills/antigravity-review/scripts/review.py" --repo . --base main --model gemini-4-carbon --effort medium
uv run --no-project "$HOME/.agents/skills/antigravity-review/scripts/review.py" --repo . --commit HEAD~2 --instructions '重点检查旧格式的兼容性'
uv run --no-project "$HOME/.agents/skills/antigravity-review/scripts/review.py" --repo . --base main --timeout 300 --shard "security::安全与权限" --shard "edges::边界与并发"
```

核对脚本回显的目标、模型和思考强度。默认审查暂存、未暂存改动及未忽略的新文件。`--base` 在本地基线分支与其配置的上游间选取比较引用：上游领先时取上游，本地分支缺失时尝试其上游。审查范围从该引用与 HEAD 的合并基点到当前工作树。`--commit` 临时检出指定提交，与第一父提交比较，根提交与空树比较。目标差异为空时直接告知用户。

等待进程结束：脚本已自动提取干净的审查结论输出到标准输出，同时在回显的临时目录保留 `diffs/`、`brief.md` 及原始输出（单次模式：`raw.jsonl`、`stderr.log`、`result.txt`、`meta.json`；分片模式：`summary.md`、`summary.json` 与 `shards/`）。

## 复核与输出

由当前助手通读 agy 的报告，逐条用对应版本的差异、源码、调用点或测试核实问题是否由改动引入、能否触发以及具体影响。暂存内容按索引版本定位，历史提交按指定提交定位。合并重复根因，只列出已核实的 agy 发现。

先按 `P0` 至 `P3` 排列发现，每项以 `[P1] 祈使句标题 — path/to/file:line` 开头，紧跟一小段说明触发条件和影响，行号落在对应差异上。末尾简述总体评价及重要测试缺口。完整审查并经复核后没有成立的发现时写 `No findings.`。

进程失败、超时（`124`）、回复为空、只给出计划或未覆盖目标时，报告“审查未完成”，附具体原因与原始输出路径。若已有部分结果，可列出其中核实的发现。如宿主沙箱阻止 agy 联网或写入自身会话目录，按宿主权限流程重试。
