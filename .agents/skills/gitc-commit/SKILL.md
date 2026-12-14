---
name: gitc-commit
description: Inspect and commit dotfiles in the user's bare repository (~/.dotfiles.git / gitc), confirming exact tracked and newly added files with the user before delegating commit formatting and execution to ccommit. Use when asked to use gitc, commit dotfiles, or 用 gitc 提交配置文件 (~ / ~/.config).
---

# Gitc Commit (Dotfiles Bare Repository)

Manage commits in the user's bare dotfiles repository (`~/.dotfiles.git`) while delegating commit message formatting, secret checks, and safety rules to [the ccommit skill](../ccommit/SKILL.md).

## Prerequisite: Read `ccommit` (with Overrides)
Before drafting a message or committing, read and follow all formatting and safety rules in [the ccommit skill](../ccommit/SKILL.md):
- English Conventional Commit format (`<type>[optional scope][!]: <imperative description>`)
- Secret/credential exclusion checks
- **Hard ban** on any AI attribution, tool attribution, or `Co-Authored-By` trailers
- Non-interactive commit execution (using a quoted heredoc for multi-line messages; no `--no-verify`, no `--amend`, no `push`)

**Overrides over `ccommit` (this skill takes precedence):**
1. **Confirmation gate overrides direct commit**: Unlike `ccommit` (which proceeds directly when invoked), you **must** confirm the exact file list with the user before staging new files, drafting the final commit, or committing.
2. **No whole-`$HOME` untracked scans**: `~/.dotfiles.git/config` sets `status.showUntrackedFiles = no`. **Never** run `ls-files --others`, `status -uall`, `add .`, or `add -A` against `$HOME` (it will scan the entire home directory).

## Command Invocation
`gitc` is an interactive zsh alias in `~/.zshrc` and is **not** available in non-interactive agent shells. Always invoke Git with `-C "$HOME"` so relative paths work regardless of the current workspace directory:

```bash
git -C "$HOME" --git-dir="$HOME/.dotfiles.git/" --work-tree="$HOME" <subcommand>
```

Notes:
- Do not run `git -C ~/.config/...` (subdirectories do not contain `.git`).
- Accessing `~/.dotfiles.git/` or `~/.config/` from a workspace-restricted sandbox may require `BypassSandbox: true`.
- To check whether a specific candidate file is already tracked, use `ls-files --error-unmatch -- <exact-path>`.

## Workflow

### 1. Inspect Current Repository State
Using the explicit bare-repo command above, inspect:
- `status -sb` (modified/deleted tracked files and any already-staged entries)
- `diff --cached`
- `diff`
- `log -8 --oneline`

Also check the current conversation context for any newly created or edited config files under `~` / `~/.config`, and verify with `ls-files --error-unmatch -- <exact-path>` whether they are untracked.

### 2. Confirm Files with the User (Mandatory Gate)
Do not add new files or run `commit` yet. Present a concise summary to the user:
- **Tracked modified/deleted/staged files**: group into request-related vs. unrelated changes. Explicitly call out:
  - any unrelated files already staged in the index;
  - any file with partial staging (`MM` in `status -sb`), asking whether to commit all changes in that file or only the staged portion.
- **Candidate new untracked files** from the current conversation, and ask whether any additional new config files should be explicitly tracked.

If there are no tracked changes and the user has no new files to track, explain that and stop without creating an empty commit. Otherwise, wait for the user's explicit confirmation of the **exact file list**.

### 3. Inspect New Files, Check Secrets, and Commit
Once the user confirms the exact file list:
1. **Use exact file paths for new files**: Never blindly `add` an entire directory (which risks pulling in caches, backups, or secrets); enumerate individual files instead.
2. **Read every newly tracked file before staging**: Untracked files do not appear in `diff` or `diff --cached`. Read their contents first so you can accurately summarize them and check for secrets.
3. **Secret check**: Check all confirmed tracked diffs and newly read files for credentials, tokens, `.env` files, or private keys. If any secret is found, stop and explain.
4. **Stage and commit safely**:
   - **If unrelated staged files exist and should stay excluded**: stage only newly tracked confirmed files with `add -- <new-files>` (do not needlessly `add` tracked modifications), then commit all confirmed paths via `commit -F - -- <all-confirmed-paths>` with a quoted heredoc. (Note: `commit -- <paths>` commits the working-tree version of those paths; if a confirmed `MM` file should keep unstaged hunks out, ask before altering the index.)
   - **If no unrelated staged files exist**: stage the confirmed paths with `add -- <confirmed-paths>` (skipping `add` on any `MM` file where the user wants only staged hunks committed), then commit with `commit -F -` and a quoted heredoc.
   - Before running `commit`, show the exact plain-text commit message to the user and verify it matches `ccommit` rules verbatim (zero AI attribution / `Co-Authored-By` lines).
5. **Verify**: Run `status -sb` and report the commit hash, included files, and any remaining uncommitted changes.
