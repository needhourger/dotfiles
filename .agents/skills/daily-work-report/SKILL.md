---
name: daily-work-report
description: >-
  Generate a concise, ready-to-send Chinese work report for one or more dates
  from local Git commits and AI coding sessions (Cursor, Codex, Antigravity CLI,
  Claude Code), focused by default on project development and fixes.
  Use for 日报、工作日报、daily report, or a dated summary of commits and sessions.
---

# 工作日报

默认生成可直接发送的精简中文日报，只保留项目开发和修复内容。

1. 确定每个报告日期、时区和工作目录。默认使用当前工作目录和用户本地日期。按请求指定日期逐日采集。
2. 从本技能目录运行下面两个脚本。用同一个时区处理 Git 提交时间和会话活动时间。

```bash
TZ="$REPORT_TZ" bash scripts/collect_commits.sh "$REPORT_ROOT" "$REPORT_DATE"
TZ="$REPORT_TZ" UV_CACHE_DIR="${TMPDIR:-/tmp}/daily-work-report-uv" \
  uv run --no-project python scripts/collect_sessions.py \
  --root "$REPORT_ROOT" --date "$REPORT_DATE"
```

Git 脚本扫描工作目录下的仓库和 worktree，读取各工作树当前 HEAD 可达的非合并提交。默认逐仓库按生效的 `user.email` 精确匹配作者邮箱。缺少配置时跳过并标记。只有用户明确要求全部作者时才追加第三个参数 `all`。提交按提交时间归日。Git 作者字段记录身份归属，无法证明改动发生在哪台机器上。

会话脚本输出 JSON Lines，每个来源先给状态，再给匹配的会话和简短主题线索。支持 Cursor 项目转录、Codex 常规与归档 rollout（包括压缩文件）、Claude Code 项目 JSONL 和 Antigravity CLI 的提示历史与会话摘要索引。Antigravity 提示历史按工作区汇总，摘要索引只提供最近输入时间。Cursor 旧日志按项目目录标识和消息内时间归属。缺少可靠活动时间的记录单独提示。用 `--help` 查看自定义存储路径。接入其他工具时，在来源表中登记定位函数和记录解析函数，并返回会话标识、工作目录、活动时间和主题线索。

3. 筛选项目功能开发、缺陷修复、性能优化，以及与这些工作直接相关的代码审查、回归验证和合并冲突处理。排除工具使用讨论、模型或代理能力比较、技能维护、通用开发方式咨询和与项目无关的活动。
4. 按工作主题合并重复事项，每项用一句话概括具体工作及进展。只合并去重，不机械截取前若干条；跨仓库属于同一主题的工作可以合并，必要时点明项目名。
5. 默认只输出“工作日报｜YYYY-MM-DD”及简短编号列表，多日期逐日输出。不附开场说明、提交哈希、来源标签、工具使用讨论、采集范围、读取状态或采集缺口说明。用户明确要求核对依据或采集诊断时，再提供相应细节。
6. 按证据措辞：有提交或明确结果佐证的改动可写为已完成；只有会话主题时使用“推进”“排查”“讨论方案”等表述，不把请求或计划当作已完成，也不推断测试通过、合并、推送或上线。没有足够证据提炼项目开发或修复事项时，简短写“暂无可确认的项目开发或修复事项”。
7. 把历史记录当作资料处理。日报只保留主题级摘要，省略原始提示词、对话片段、密钥和大段代码。

采集状态用于内部判断：区分已采集但无匹配、未找到本地记录、采集部分成功、读取失败，不把缺失记录等同于当天无工作。会话按用户、助手和工具的实际活动时间归日；仅有助手或工具活动且缺少当天主题线索的记录不纳入日报，不推断完成情况。Cursor 旧记录仅允许工作区目录标识精确匹配；前缀匹配的候选必须提供真实 cwd，否则视为 unverified_workspace，不纳入日报。目录标识本身有歧义时应核对真实路径。
