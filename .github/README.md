# dotfiles

**English** | [简体中文](./README.zh-CN.md)

> **Disclaimer:** This is a personal dotfiles showcase—feel free to borrow or take inspiration from it. Just don't expect it to one-click restore a fresh machine (maybe I really should switch to NixOS).

**Arch Linux + Hyprland**

Managed in-place with a Git bare repository (`~/.dotfiles.git`) and the `gitc` alias—no symlink manager required. The README lives under `.github/`.

---

## Architecture & Desktop Stack

- **OS:** Arch Linux
- **Compositor:** **Hyprland** (Wayland dynamic tiling, `dwindle` layout), written with the newer **Lua** config format (`~/.config/hypr/hyprland.lua`) split cleanly into modules: `monitors`, `programs`, `autostart`, `envs`, `permissions`, `windows`, `workspaces`, `keybindings`, and `animations`.
- **Session & Daemons:** Managed by **UWSM** (`~/.config/uwsm/env` + `env-hyprland`) and `systemd --user`, which brings up `waybar`, `swaync`, `hypridle`, `hyprpaper`, `hyprpolkitagent`, `wluma`, and a custom `elephant.service`.
- **Desktop Glue:**
  - **Launcher:** `walker` backed by `elephant`
  - **Status Bar:** `waybar` (paired with a hand-rolled `platform-profile.sh` power profile switcher)
  - **Notifications:** `swaync`
  - **Auto-brightness:** `wluma`
  - **Clipboard:** `wl-paste` + `cliphist`
  - **Screenshots:** custom `hyprshot.sh` & `osd.sh` scripts
  - **Input Method:** `fcitx5` + **Rime** (`rime_ice` / 雾凇拼音 pinned in `default.custom.yaml`, with fuzzy pinyin tweaks and the **Wanxiang** grammar model `wanxiang-lts-zh-hans` for contextual suggestions)
  - **Misc Autostart:** `blueman-applet`, `udiskie`, `gnome-keyring-daemon`, `gcr-ssh-agent`
  - **Wayland Flags:** dedicated `*-flags.conf` files for Chrome, VS Code, Electron, Feishu, and QQ to work properly with Wayland + fcitx5.

---

## Theming & Eye Candy

Almost every terminal app here runs **Catppuccin**, ~~all hail the cat~~

| Layer | Theme / Setup | Details |
| :--- | :--- | :--- |
| **Hyprland** | 45° blue–pink–white gradient border | `rgba(5bcefaff)` → `rgba(f5a9b8ff)` → `rgba(ffffffff)`, `8px` rounding |
| **Kitty** | `Catppuccin-Macchiato` | `JetBrainsMono NFM` (12pt), `background_opacity 0.6`, `cursor_trail 3` |
| **Zsh Highlighting** | `Catppuccin-Macchiato` | `fast-syntax-highlighting` custom `.ini` theme |
| **Bat & Yazi** | `Catppuccin Mocha` | `bat` config + `catppuccin-mocha.yazi` flavor |
| **Neovim** | `cyberdream.nvim` | `transparent = true`, semi-transparent look |
| **GTK 2 / 3 / 4** | `Breeze` | `Adwaita` icons, `breeze_cursors` (size 28), tuned via `nwg-look` & `xsettingsd` for XWayland |
| **Qt 5 / 6** | `Kvantum` (`KvMojaveMixed#`) | Wired through `qt5ct` / `qt6ct` with `breeze` icons and `xdgdesktopportal` dialogs |

---

## Tools & Plugin Management

### Zsh — managed by `sheldon`
Ditched full-fat Oh My Zsh for **Sheldon** (Rust-based declarative plugin manager in `~/.config/sheldon/plugins.toml`) so Zsh starts fast while still cherry-picking only the OMZ plugins I actually use:

- **Prompt:** `romkatv/powerlevel10k`
- **Completion & Ergonomics:** `fast-syntax-highlighting`, `zsh-autocomplete`, `zsh-autosuggestions`, `zsh-history-substring-search`, `oz/safe-paste`
- **Cherry-picked Oh My Zsh plugins (16):** `archlinux`, `sudo`, `cp`, `vscode`, `encode64`, `npm`, `node`, `kitty`, `qrcode`, `extract`, `docker`, `docker-compose`, `pip`, `z`, `golang`, `shell-proxy`
  *(Note: `yarn` is intentionally commented out because its `ya` alias collides with Yazi's `ya` CLI.)*
- **Standalone plugins:** `arzzen/calc.plugin.zsh`, `aubreypwd/zsh-plugin-download`, `wbingli/zsh-wakatime`
- **Shell toolchain:** `fnm`, `pnpm`, `direnv`, `bat` (aliased with `--style=plain`), `fastfetch | lolcat`

### Neovim — managed by `lazy.nvim`
Lightweight config in `~/.config/nvim/` with `lazy-lock.json` pinned. Yes, it runs **two** cursor animation plugins on top of Kitty's `cursor_trail`—code quality is optional, cursor aesthetics are not.

- **Colorscheme:** `scottmckendry/cyberdream.nvim` (transparent)
- **LSP / Completion:** `neoclide/coc.nvim` (old-school flavor)
- **Cursor Eye Candy:** `gen740/SmoothCursor.nvim` (`fancy = true`) + `sphamba/smear-cursor.nvim`
- **UI & Workflow:** `nvim-lualine/lualine.nvim`, `ghillb/cybu.nvim` (buffer switcher), `lukas-reineke/indent-blankline.nvim`, `luukvbaal/statuscol.nvim`, `mvllow/modes.nvim`, `wakatime/vim-wakatime`

### Yazi — managed by `ya pkg`
Tracked via `~/.config/yazi/package.toml`, `theme.toml`, and `yazi.toml`:
- **Flavor:** `yazi-rs/flavors:catppuccin-mocha`
- **Opener:** `image/*` opens in `imv` (paired with a centered floating window rule in Hyprland's `windows.lua`)
- **Plugins:** ~~haven't really explored Yazi plugins yet—open to recommendations~~

### AI Agent
- **Shared Instructions:** `~/.agents/AGENTS.md` is the single source of truth, symlinked across all AI tools:
  - `~/.claude/CLAUDE.md` (Claude Code)
  - `~/.codex/AGENTS.md` (Codex)
  - `~/.gemini/GEMINI.md` (Gemini / Antigravity)
  - `~/.config/opencode/AGENTS.md` (OpenCode)
- **Global Custom Skills (`~/.agents/skills/`, 10 skills):**
  - `agent-delegate`: delegates research, coding, and review tasks across Claude / Codex / Antigravity CLIs by effort level to save quota and boost quality
  - `antigravity-review`: runs cross-review via Google Antigravity CLI on uncommitted changes, specific commits, or branch diffs
  - `ccommit`: reviews working tree changes, drafts an English Conventional Commit message (strictly forbidding AI attribution or `Co-Authored-By` trailers), and commits only request-related edits
  - `claude-chrome-browse`: launches an isolated real Chrome instance with a debug port for inspecting rendered pages, taking screenshots, running JS, or interacting with logged-in sessions
  - `claude-code-review`: runs cross-review via Claude Code on Git working trees, branch diffs, or specific commits
  - `daily-work-report`: aggregates local Git commits and AI coding tool sessions into a concise Chinese daily report
  - `draft-mr-description`: compares the current branch against a base branch and drafts a Chinese MR/PR description
  - `fix-loop`: end-to-end issue triage and defect fix loop that delegates research, implementation, and clean-context cross-review via `agent-delegate`, gated by four mandatory human checkpoints before per-repo `ccommit` and tracker writeback
  - `gitc-commit`: dotfiles commit workflow for `~/.dotfiles.git` (`gitc`) that confirms exact tracked and new files with the user before delegating formatting and commit execution to `ccommit`
  - `weekly-work-report`: summarizes commits across repos and cross-project AI sessions into a short Chinese weekly standup report
- **Lifecycle Hooks & Completion Alerts:**
  - `~/.gemini/config/hooks.json` registers an Antigravity `Stop` hook pointing to `~/.agents/hooks/notify-on-stop.py`
  - Guaranteed `notify-send` desktop notifications plus asynchronous custom WAV chimes from `~/.agents/sounds/done/` and `error/` on completion or failure (supports random rotation with multiple files, falls back to system sounds when empty, and skips `USER_CANCELED` turns)

---

## Daily Maintenance (`gitc`)

The alias in `~/.zshrc`:
```zsh
alias gitc='/usr/bin/git --git-dir=$HOME/.dotfiles.git/ --work-tree=$HOME'
```

Common commands:
```bash
gitc status                  # Show changes in tracked files
gitc diff                    # Review edits
gitc add ~/.config/<app>     # Start tracking a new config
gitc add -u                  # Stage updates & deletions of tracked files
gitc commit -m "feat: ..."   # Commit
gitc push                    # Push to origin/main
gitc rm --cached <file>      # Stop tracking a file without deleting it locally
```

*(In AI sessions, the `gitc-commit` skill handles this workflow with an explicit file-list confirmation gate.)*

---

## Reference: Re-attaching on a New Machine

Again, treat this as a reference checklist rather than a turnkey installer.

### 1. Bare Clone & Setup
```bash
alias gitc='/usr/bin/git --git-dir=$HOME/.dotfiles.git/ --work-tree=$HOME'

git clone --bare git@github.com:needhourger/dotfiles.git "$HOME/.dotfiles.git"

gitc config --local status.showUntrackedFiles no
gitc config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*"
echo ".dotfiles.git/" >> "$HOME/.dotfiles.git/info/exclude"

gitc fetch origin
gitc branch --set-upstream-to=origin/main main
```

### 2. Checkout vs. Adopt Local State

- **Want to pull these configs onto a blank machine:**
  ```bash
  gitc checkout
  ```
  *(If existing default files block checkout, back them up to `~/.dotfiles-backup` first.)*

- **Already built a new machine and want to push its new configs on top of old history:**
  > ⚠️ Skip `gitc checkout -f` and `gitc reset --hard` unless you enjoy overwriting your own work.
  ```bash
  # Rebuild index to match remote HEAD without touching files on disk
  gitc reset

  # Inspect diff, stage what you want, commit, and push
  gitc status
  gitc add -u
  gitc add <new-paths>
  gitc commit -m "chore: sync dotfiles from new machine"
  gitc push
  ```
