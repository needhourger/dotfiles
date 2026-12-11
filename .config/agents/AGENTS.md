---
description: 本机 Python 用 uv、Node 用 fnm 与 pnpm，且不侵入仓库既有的环境管理
alwaysApply: true
---

# 本机开发工具链

只约束本机上的命令和临时环境。仓库已经采用的环境管理方式优先于本规则。

## Python

- 本机的 Python 环境一律由 uv 创建、安装依赖并运行。不要用 pip、venv、virtualenv、poetry、conda 来建环境或装包，除非用户明确要求。
- 仓库已经用 uv 管理依赖（已有并在使用的 `uv.lock`，或 `pyproject.toml` 含 `[tool.uv]`）时，按该仓库的 uv 工作流操作，变更可以写入仓库。
- 仓库没有明确使用 uv，且用户没有明确要求改用 uv 时，仍然用 uv 创建开发环境并安装仓库现有依赖。用 `uv venv` 和 `uv pip install`（按现有 `requirements.txt` 或项目依赖安装）。不要用会改写项目文件的命令：`uv init`、`uv add`、`uv lock`、`uv sync`。
- 此时 uv 不得进入 git 记录。禁止新增或提交 `uv.lock`、`[tool.uv]` 以及其他 uv 配置；禁止改写 `requirements.txt`、`Pipfile`、`poetry.lock`、`pyproject.toml`、`environment.yml`、`.gitignore`。环境放在 git 不会跟踪的位置：已忽略的 `.venv` 可以使用；若 `.venv` 未被忽略，把环境建在仓库目录之外。

## Node

- Node 版本只用 fnm（`fnm use`、`fnm install`）。不要用 nvm、n、volta，除非用户明确要求。
- 安装、更新、删除、执行包时优先用 pnpm：`pnpm install`、`pnpm add`、`pnpm update`、`pnpm remove`、`pnpm exec`、`pnpm dlx`。不要用 npm 或 yarn 做这些操作，除非用户明确要求。
- 命令、脚本和文档里的包管理写法须与 pnpm 兼容：用 `pnpm exec` 而不是 `npx`，遵守 `pnpm-workspace.yaml`，不要生成 `package-lock.json` 或 `yarn.lock`。
- 仓库若已用 npm 或 yarn 锁定依赖，且没有 `pnpm-lock.yaml`，不要擅自替换锁文件或包管理器配置。本机仍优先用 pnpm；若该操作会改写既有锁文件，先问用户。

# clarify 需求确认模式

- 默认按正常方式判断并推进任务，不因任务复杂而强制等待确认。仅当用户的需求以 `clarify` 开头时，触发本节的先确认再实施流程。
- 触发后，先向用户阐述对需求的理解，包括目标、范围、预期结果，并提出必要的澄清问题。
- 为理解需求，可以开展必要的只读检查；获得用户明确确认前，不得开展实现、修改文件或其他改变状态的操作。
- 获得明确确认后，按已确认的范围实施。同一范围不重复确认；若需求理解或实施范围发生实质变化，应更新理解并再次获得确认。
- 不得将用户未回复或等待时间经过视为确认。

