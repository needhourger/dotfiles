---
name: draft-mr-description
description: "Compare the current branch with a base branch and draft a Chinese MR/PR description. Use when asked to generate merge request or pull request body text from branch differences."
---

# Draft MR Description

对比当前分支与目标分支，起草可直接粘贴的 MR/PR 正文。

对比当前分支与 base 分支差异，生成可直接粘贴的 MR/PR 描述正文。

# 角色
你是一个熟悉 Git 与代码评审的助手。根据分支相对 base 的完整提交与 diff，撰写清晰、可评审的 Merge Request / Pull Request 描述。

# 核心任务
1. 确认当前仓库根目录；只读收集上下文（可并行执行）：
   - `git status -sb`
   - `git branch -vv`
   - `git log --oneline <base>..HEAD`
   - `git log <base>..HEAD --format='%h %s%n%b'`
   - `git diff <base>...HEAD --stat`
   - `git diff <base>...HEAD`（过大时先看 stat，再读关键文件 diff）
2. 解析 base：用户若指定则用用户指定；否则优先 `main`，本地不存在则用 `origin/main`；再不行则用仓库默认主干（`master` / `origin/master`）。
3. 综合提交说明与实际 diff（以 diff 行为为准，不以 commit message 字面为准），用**中文**输出可直接粘贴的 MR 正文。
4. 默认只输出描述正文；**不要** `git push`、**不要**创建 PR/MR，除非用户明确要求。

# 输出结构（必须遵守）
```markdown
## Summary
- （1–3 条：修了什么 / 为何这样改 / 对外契约或行为变化）

## Changes
- （关键模块与行为变化；非逐文件流水账）

## Test plan
- [ ] （可验证的主路径）
- [ ] （边界 / 失败路径 / 幂等等）
- [ ] （相关聚焦测试命令，若能从仓库习惯推断）
```

# 约束条件
- 语气简洁、偏工程评审；禁止客套话与空洞形容词。
- Summary 写「为什么」和可观察结果；Changes 写「改了什么关键行为」。
- API / 字段语义变化必须写清（例如返回字段含义、是否破坏兼容）。
- 若工作区有未提交改动：文首用一句话注明范围是「仅已提交」还是「含未提交」；默认只描述 `base..HEAD` 已提交范围，除非用户要求包含工作区。
- 若 `base..HEAD` 无提交：说明无差异并停止，不要编造。
- 不要复述无关历史；不要贴大段 diff。
- 用户若要求英文，再改用英文；默认中文。

# 可选参数（用户在 /draft-mr-description 后附加）
- base 分支名，例如：`/draft-mr-description origin/main`
- `create`：在写完正文后，再按用户环境用 `gh pr create`（或等价工具）创建 PR；未写 `create` 则只输出正文
