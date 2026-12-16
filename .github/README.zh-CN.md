# dotfiles

[English](./README.md) | **简体中文**

> **先打个预防针：** 这里是有一个个人的DotFile配置分享, 欢迎参考配置. 不过别指望能依靠这个配置一键还原就是了(也许我该转向NixOS) 

**Arch Linux + Hyprland**

本仓库用 Git Bare Repository（`~/.dotfiles.git`）+ `gitc` 别名在 `$HOME` 原位追踪配置文件，省去了折腾各种软链工具的麻烦。README 藏在 `.github/` 下.

---

## 本机架构与桌面生态

- **系统：** Arch Linux
- **混成器（Compositor）：** **Hyprland**（Wayland 动态平铺，`dwindle` 布局），使用新版 **Lua** 语法（`~/.config/hypr/hyprland.lua`），按功能拆成了独立模块：`monitors`、`programs`、`autostart`、`envs`、`permissions`、`windows`、`workspaces`、`keybindings`、`animations`。
- **会话与守护进程：** 由 **UWSM**（`~/.config/uwsm/env` + `env-hyprland`）接管图形会话环境变量，再配合 `systemd --user` 拉起 `waybar`、`swaync`、`hypridle`、`hyprpaper`、`hyprpolkitagent`、`wluma`，以及自己写的一个 `elephant.service`。
- **桌面全家桶拼装：**
  - **应用启动器：** `walker`（后端配 `elephant`）
  - **状态栏：** `waybar`（搭配手写的 `platform-profile.sh` 切换电源模式）
  - **通知中心：** `swaync`
  - **自动亮度：** `wluma`
  - **剪贴板历史：** `wl-paste` + `cliphist`
  - **截图与提示：** 自用 `hyprshot.sh`、`osd.sh` 脚本
  - **输入法：** `fcitx5` + **Rime**（雾凇拼音 `rime_ice`，`default.custom.yaml` 固定启用方案，带自定义模糊音并接入**万象语法模型** `wanxiang-lts-zh-hans` 参与上下文组句与调频）
  - **杂项自启：** `blueman-applet`、`udiskie`、`gnome-keyring-daemon`、`gcr-ssh-agent`
  - **Wayland Flags：** 给 Chrome、VS Code、Electron、飞书、QQ 各自配了 `*-flags.conf`，适配 Wayland 和 fcitx5。

---

## 主题配色与外观

基本全局终端软件支持 **Catppuccin** 主题, ~~猫猫万岁~~

| 层级 | 主题 / 方案 | 细节 |
| :--- | :--- | :--- |
| **Hyprland** | 蓝-粉-白 45° 渐变边框 | `rgba(5bcefaff)` → `rgba(f5a9b8ff)` → `rgba(ffffffff)`，`8px` 圆角|
| **Kitty** | `Catppuccin-Macchiato` | `JetBrainsMono NFM` 12pt，`background_opacity 0.6` 半透明，`cursor_trail 3` |
| **Zsh 语法高亮** | `Catppuccin-Macchiato` | `fast-syntax-highlighting` 自定义 `.ini` 配色 |
| **Bat & Yazi** | `Catppuccin Mocha` | `bat` 配置 + `catppuccin-mocha.yazi` 主题 |
| **Neovim** | `cyberdream.nvim` | 开启 `transparent = true`，半透明设计 |
| **GTK 2 / 3 / 4** | `Breeze` | `Adwaita` 图标、`breeze_cursors`（28px），搭配 `nwg-look` + `xsettingsd` 照顾 XWayland |
| **Qt 5 / 6** | `Kvantum` (`KvMojaveMixed#`) | 通过 `qt5ct` / `qt6ct` 统管，配合 `breeze` 图标与 `xdgdesktopportal` 文件对话框 |

---

## 软件与插件管理

### Zsh — 用 `sheldon` 管插件
告别臃肿的整套 Oh My Zsh，改用 Rust 写的声明式插件管理器 **Sheldon**（`~/.config/sheldon/plugins.toml`），启动快并从 OMZ 精准薅自己要的那几个插件：

- **主题：** `romkatv/powerlevel10k`
- **补全、高亮与手感：** `fast-syntax-highlighting`、`zsh-autocomplete`、`zsh-autosuggestions`、`zsh-history-substring-search`、`oz/safe-paste`
- **从 Oh My Zsh 精选的 16 个子插件：** `archlinux`、`sudo`、`cp`、`vscode`、`encode64`、`npm`、`node`、`kitty`、`qrcode`、`extract`、`docker`、`docker-compose`、`pip`、`z`、`golang`、`shell-proxy`
  *（注：`yarn` 插件被刻意注释掉了，因为它的 `ya` 别名会跟 Yazi 的 `ya` 命令打架。）*
- **其他独立插件：** `arzzen/calc.plugin.zsh`、`aubreypwd/zsh-plugin-download`、`wbingli/zsh-wakatime`
- **Shell 顺手工具：** `fnm`、`pnpm`、`direnv`、`bat`（默认 `--style=plain`）、`fastfetch | lolcat`

### Neovim — 用 `lazy.nvim` 管插件
配置放在 `~/.config/nvim/`，`lazy-lock.json` 锁死版本。顺便一提，在 Kitty 已经开了 `cursor_trail` 的前提下，Neovim 里还同时叠了**两个**光标特效插件——代码可以写得一般，但光标必须足够拉风。

- **配色：** `scottmckendry/cyberdream.nvim`（透明背景）
- **补全 / LSP：** `neoclide/coc.nvim`（老味道）
- **光标特效双持：** `gen740/SmoothCursor.nvim`（`fancy = true`）+ `sphamba/smear-cursor.nvim`
- **界面与效率：** `nvim-lualine/lualine.nvim`、`ghillb/cybu.nvim`（buffer 切换弹窗）、`lukas-reineke/indent-blankline.nvim`、`luukvbaal/statuscol.nvim`、`mvllow/modes.nvim`、`wakatime/vim-wakatime`

### Yazi — 用 `ya pkg` 管主题/插件
由 `~/.config/yazi/package.toml`、`theme.toml` 和 `yazi.toml` 管理：
- **Flavor：** `yazi-rs/flavors:catppuccin-mocha`
- **打开器：** `image/*` 交给 `imv` 打开（配合 Hyprland `windows.lua` 中的居中浮窗规则）
- **Plugins：** ~~还没研究过有什么插件, 不知道有什么值得推荐~~

### AI Agent
- **共享全局规则：** `~/.agents/AGENTS.md` 是唯一源文件，用软链接同步给所有AI工具:
  - `~/.claude/CLAUDE.md`（Claude Code）
  - `~/.codex/AGENTS.md`（Codex）
  - `~/.gemini/GEMINI.md`（Gemini / Antigravity）
  - `~/.config/opencode/AGENTS.md`（OpenCode）
- **全局自定义 Skills（`~/.agents/skills/`，共 10 个）：**
  - `agent-delegate`：按任务复杂度调度 Claude / Codex / Antigravity CLI 分工完成调研、编码与审查，省额度提质量
  - `antigravity-review`：调用 Google Antigravity CLI 交叉审查未提交改动、指定提交或分支差异
  - `ccommit`：审查当前仓库改动，生成英文 Conventional Commit 信息（严禁 AI 署名与 `Co-Authored-By` 尾部）并仅提交与当前需求相关的变更
  - `claude-chrome-browse`：拉起带调试端口的独立真实 Chrome 窗口，用于看渲染、截图、跑 JS 或在需登录页面操作
  - `claude-code-review`：调用 Claude Code 交叉审查 Git 工作树、分支差异或指定提交
  - `daily-work-report`：汇总本地 Git 提交与各 AI 编程工具会话记录，生成简洁的中文工作日报
  - `draft-mr-description`：对比当前分支与基准分支差异，自动起草中文 MR/PR 描述
  - `fix-loop`：通用问题走查与缺陷修复闭环流程，全程通过 `agent-delegate` 委派调研、编码与干净上下文交叉审查，设四道强制人工门禁，放行后分仓 `ccommit` 并回写追踪状态
  - `gitc-commit`：本机 `~/.dotfiles.git`（`gitc`）专属提交流程，先与用户确认精确的改动与新增文件清单，再按 `ccommit` 规范格式化并安全提交
  - `weekly-work-report`：汇总各仓库本人提交与跨项目 AI 对话，生成每周晨会用的简短中文周报
- **生命周期 Hook 与完成提醒：**
  - `~/.gemini/config/hooks.json` 挂载 Antigravity `Stop` Hook，指向 `~/.agents/hooks/notify-on-stop.py`
  - 每轮任务正常完成或异常停止时必弹 `notify-send` 桌面通知，并异步播放 `~/.agents/sounds/` 下 `done/` 与 `error/` 的自定义 WAV 音效（支持多文件随机轮播、目录为空时回退系统音效，手动取消自动跳过）

---

## 日常维护（`gitc`）

`~/.zshrc` 中的别名：
```zsh
alias gitc='/usr/bin/git --git-dir=$HOME/.dotfiles.git/ --work-tree=$HOME'
```

常用几条命令：
```bash
gitc status                  # 看已追踪文件的改动
gitc diff                    # 看具体 diff
gitc add ~/.config/<app>     # 纳入新配置文件/目录
gitc add -u                  # 暂存已有追踪文件的修改与删除
gitc commit -m "feat: ..."   # 提交
gitc push                    # 推到 origin/main
gitc rm --cached <file>      # 取消追踪但保留本地文件
```

*（在 AI 对话中也可直接调用 `gitc-commit` skill，按清单确认后自动规范提交。）*

---

## 参考备忘：换机时怎么接上这个仓库

还是那句话，当作参考备忘录看就行，别当成全自动装机脚本。

### 1. Bare 克隆与基础配置
```bash
alias gitc='/usr/bin/git --git-dir=$HOME/.dotfiles.git/ --work-tree=$HOME'

git clone --bare git@github.com:needhourger/dotfiles.git "$HOME/.dotfiles.git"

gitc config --local status.showUntrackedFiles no
gitc config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*"
echo ".dotfiles.git/" >> "$HOME/.dotfiles.git/info/exclude"

gitc fetch origin
gitc branch --set-upstream-to=origin/main main
```

### 2. 直接检出 vs 承袭新机本地配置

- **空机器，直接把仓库里的配置拉出来用：**
  ```bash
  gitc checkout
  ```
  *（如果本地已有默认文件冲突，先挪到 `~/.dotfiles-backup` 备份再检出。）*

- **新机器已经自己配了一套全新的，想保留旧 commit 历史并把新配置叠上去推远端：**
  > ⚠️ 千万别手滑跑 `gitc checkout -f` 或 `gitc reset --hard`，否则新配的东西直接没了。
  ```bash
  # 只重建索引对齐远端 HEAD，绝不动磁盘上的本地文件
  gitc reset

  # 核对差异后按需暂存、提交并推送
  gitc status
  gitc add -u
  gitc add <新增需要追踪的配置路径>
  gitc commit -m "chore: sync dotfiles from new machine"
  gitc push
  ```
