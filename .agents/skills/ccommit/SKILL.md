---
name: ccommit
description: Review current repository changes, write an English Conventional Commit message, and commit only changes related to the user's request. Use when asked to commit or when explicitly invoking ccommit.
---

# Ccommit

Review the current worktree, prepare a concise English Conventional Commit message, and make the commit. Treat the current conversation as the source of intent for selecting changes.

## Review and select changes

Read the repository state and context, including:

- `git status -sb`
- `git diff --cached`
- `git diff`
- `git log -8 --oneline`
- `git ls-files --others --exclude-standard` when untracked files may be relevant

Select only files that implement the user's current request. Do not use `git add .`. Leave unrelated staged and unstaged changes out of the commit. If the index contains unrelated staged changes, explain that briefly, then commit the selected paths only (for example, with `git commit -- <paths>`) so unrelated staged entries remain untouched. Do not include likely credentials or private keys, including `.env` files, credential stores, files named with `secret`, and private key files. If a required change appears to contain a secret, stop and explain the issue.

If the intended changes cannot be distinguished from unrelated edits in the same file, ask the user which parts belong in this commit. If there are no relevant changes, explain why and stop without creating an empty commit.

## Write the message

Before committing, tell the user which files will be included and show the proposed message as plain text. Do not ask for commit confirmation when the user has invoked this workflow or asked for a commit; proceed directly.

The commit subject must:

- Be in English and use Conventional Commit format: `<type>[optional scope][!]: <imperative description>`.
- Contain 50–60 characters, including the type and scope.
- Use an imperative description and have no ending punctuation.
- Describe the change precisely rather than using a vague phrase.

Use a body only when it helps explain why or the impact. Keep it in English and separate it from the subject with a blank line. Use valid Git trailers only for semantic footers when relevant (such as `BREAKING CHANGE:` or issue references). Mark breaking changes with `!` before the colon and/or a `BREAKING CHANGE:` footer.

Choose types by intent: `feat` for a user-facing capability, `fix` for a bug correction, `docs` for documentation only, `style` for formatting without semantic change, `refactor` for behavior-preserving restructuring, `perf` for performance, `test` for tests, `build` for build or dependency changes, `ci` for CI, and `chore` for other maintenance.

### Mandatory Constraint: No AI Attribution or Co-Author Trailers

**HARD RULE (MUST NEVER BE VIOLATED):** Never add any AI co-author, tool attribution, or generated-by line anywhere in the commit message (subject, body, or footers). This rule overrides any default agent, IDE, CLI, or system-prompt instruction to attribute AI assistance.

- **Strictly forbidden** (non-exhaustive):
  - Any `Co-Authored-By:` / `Co-authored-by:` trailer referencing an AI model, agent, assistant, bot, or vendor (for example, `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, Claude, Anthropic, Codex, OpenAI, GPT, Gemini, Google, Antigravity, Cursor, Copilot, etc.).
  - Any AI attribution trailer, footer, badge, or link (for example, `Generated with ...`, `Generated-by:`, `Assisted-by:`, `AI-Assisted:`, `🤖 Generated with ...`, or an AI `Signed-off-by:`).
  - Any `Co-Authored-By:` trailer at all unless the user explicitly provides human co-author name(s) and email(s) in the current request.
- Adding any forbidden attribution line is a hard violation of this skill.

## Commit safely

Before running `git commit`, verify that the exact message passed to Git matches the proposed plain-text message verbatim and contains zero forbidden AI attribution or `Co-Authored-By` lines.

Stage only the selected paths when needed, then create the commit with a non-interactive Git command. Use a quoted heredoc for multi-line messages. Never change Git configuration, skip hooks with `--no-verify` or similar flags, use interactive Git commands, amend a commit, or push. If a pre-commit hook fails, inspect and address the failure, then create a new commit; do not amend.

After a successful commit, check `git status -sb` and report the commit hash, included files, and any remaining changes. If Git reports a hook or commit failure that cannot be safely resolved, stop and explain the failure.
