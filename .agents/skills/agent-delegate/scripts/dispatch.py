#!/usr/bin/env -S uv run --no-project
"""Unified, zero-dependency dispatcher for delegating work to claude / codex / agy CLI.

Supports:
- Single execution or concurrent sharded execution (--shard / --shards-file)
- Hard wall-clock timeout with process-group termination (--timeout)
- Isolated git worktree execution for parallel same-repo writes (--worktree)
- Bounded stdout rendering (--max-stdout-chars / --summary-only) to protect orchestrator context
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any


DEFAULTS: dict[str, dict[str, Any]] = {
    "claude": {
        "model": "claude-opus-5-5",
        "effort": "xhigh",
        "mode_efforts": {"scout": "high", "review": "high", "write": "xhigh"},
        "efforts": ("low", "medium", "high", "xhigh", "max"),
    },
    "codex": {
        "model": "gpt-6.2-astra",
        "effort": "xhigh",
        "mode_efforts": {"scout": "high", "review": "high", "write": "xhigh"},
        "efforts": ("low", "medium", "high", "xhigh", "max", "ultra"),
    },
    "agy": {
        "model": "gemini-4-neon",
        "effort": "high",
        "mode_efforts": {"scout": "medium", "review": "high", "write": "high"},
        "efforts": ("low", "medium", "high", "xhigh", "max"),
    },
}


def resolve_default_effort(executor: str, mode: str) -> str:
    defaults = DEFAULTS[executor]
    mode_efforts = defaults.get("mode_efforts")
    if isinstance(mode_efforts, dict) and mode in mode_efforts:
        return str(mode_efforts[mode])
    return str(defaults["effort"])

GIT_ENV_STRIP = (
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)

CLAUDE_READ_TOOLS = "Read,Glob,Grep"
CLAUDE_WRITE_DISALLOWED = (
    "Bash(git commit)",
    "Bash(git commit *)",
    "Bash(git push)",
    "Bash(git push *)",
    "Bash(git reset)",
    "Bash(git reset *)",
    "Bash(git checkout)",
    "Bash(git checkout *)",
    "Bash(git switch)",
    "Bash(git switch *)",
    "Bash(git restore)",
    "Bash(git restore *)",
    "Bash(git clean)",
    "Bash(git clean *)",
)

AGY_READONLY_SETTINGS = {
    "permissions": {
        "deny": [
            "write_file(*)",
            "command(*)",
            "mcp(*)",
            "read_url(*)",
            "execute_url(*)",
        ]
    }
}

AGY_WRITE_SETTINGS = {
    "permissions": {
        "deny": [
            "command(git commit)",
            "command(git push)",
            "command(git reset)",
            "command(git checkout)",
            "command(git switch)",
            "command(git restore)",
            "command(git clean)",
            r"command(regex:.*\bgit\s+(commit|push|reset|checkout|switch|restore|clean)\b.*)",
        ]
    }
}

TIMEOUT_EXIT_CODE = 124
DEFAULT_MAX_STDOUT_CHARS = 2500


@dataclass(frozen=True)
class ShardSpec:
    index: int
    shard_id: str
    name: str
    target: str


@dataclass(frozen=True)
class WorktreeInfo:
    git_root: Path
    worktree_path: Path
    work_cwd: Path
    branch: str
    base_commit: str


@dataclass
class RunResult:
    shard_id: str
    name: str
    target: str
    executor: str
    model: str
    effort: str
    mode: str
    repo: str
    brief: str
    resume: str
    session_id: str
    returncode: int
    ok: bool
    timed_out: bool
    status: str
    duration_sec: float
    error: str
    text: str
    output_dir: str
    raw_log: str
    stderr_log: str
    result_file: str = ""
    warnings: list[str] = field(default_factory=list)
    worktree_path: str = ""
    worktree_branch: str = ""
    worktree_base_commit: str = ""


def build_git_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in GIT_ENV_STRIP:
        env.pop(name, None)
    return env


def build_env() -> dict[str, str]:
    env = build_git_env()
    depth_raw = env.get("AGENT_DELEGATE_DEPTH", "0")
    try:
        depth = int(depth_raw)
    except ValueError:
        depth = 0
    env["AGENT_DELEGATE_DEPTH"] = str(depth + 1)
    return env


def slugify(text: str, max_len: int = 24) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip()).strip("-").lower()
    if not slug:
        return "item"
    return slug[:max_len].rstrip("-") or "item"


def parse_shards(raw_shards: list[str], shards_file: str | None) -> list[ShardSpec]:
    items: list[tuple[str, str]] = []

    def add_raw(entry: str) -> None:
        cleaned = entry.strip()
        if not cleaned:
            return
        if "::" in cleaned:
            name_part, target_part = cleaned.split("::", 1)
            left = name_part.strip()
            right = target_part.strip()
            looks_like_scoped_symbol = (cleaned.count("::") >= 2) and not any(
                ch.isspace() for ch in cleaned
            )
            if (
                left
                and right
                and "/" not in left
                and "." not in left
                and not looks_like_scoped_symbol
            ):
                items.append((left, right))
                return
        items.append((cleaned, cleaned))

    if shards_file:
        sf_path = Path(shards_file).expanduser().resolve()
        if not sf_path.is_file():
            raise ValueError(f"--shards-file 文件不存在: {sf_path}")
        content = sf_path.read_text(encoding="utf-8").strip()
        if content.startswith("["):
            try:
                loaded = json.loads(content)
            except json.JSONDecodeError as exc:
                raise ValueError(f"--shards-file JSON 解析失败: {exc}") from exc
            if not isinstance(loaded, list):
                raise ValueError("--shards-file JSON 顶层必须是数组")
            for elem in loaded:
                if isinstance(elem, str):
                    add_raw(elem)
                elif isinstance(elem, dict):
                    target = str(elem.get("target", "")).strip()
                    name = str(elem.get("name", "")).strip() or target
                    if target:
                        items.append((name, target))
                else:
                    raise ValueError(f"--shards-file 包含不支持的条目类型: {type(elem).__name__}")
        else:
            for line in content.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                add_raw(stripped)

    for raw in raw_shards:
        add_raw(raw)

    specs: list[ShardSpec] = []
    for idx, (name, target) in enumerate(items, start=1):
        shard_id = f"shard-{idx:02d}-{slugify(name)}"
        specs.append(ShardSpec(index=idx, shard_id=shard_id, name=name, target=target))
    return specs


def render_shard_brief(template: str, shard: ShardSpec, total: int) -> str:
    has_target_placeholder = "{{SHARD}}" in template
    rendered = template
    rendered = rendered.replace("{{SHARD}}", shard.target)
    rendered = rendered.replace("{{SHARD_NAME}}", shard.name)
    rendered = rendered.replace("{{SHARD_INDEX}}", f"{shard.index}/{total}")
    if not has_target_placeholder:
        rendered = (
            rendered.rstrip()
            + f"\n\n---\n## 本分片专属目标（Shard {shard.index}/{total}: {shard.name}）\n"
            + f"{shard.target}\n"
        )
    return rendered


def prepend_worktree_header(brief_text: str, wt: WorktreeInfo) -> str:
    header = (
        "[Runtime Isolation - Git Worktree]\n"
        f"- 当前隔离工作目录（唯一允许写入目录）：`{wt.work_cwd}`\n"
        f"- Worktree 根目录：`{wt.worktree_path}`（分支：`{wt.branch}`，基线：`{wt.base_commit}`）\n"
        "- 请仅在当前隔离工作目录内修改与运行测试，严禁修改原仓库目录，严禁执行 git commit / push / reset / checkout / switch / restore / clean。\n\n"
    )
    return header + brief_text


def run_git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), *args],
        env=build_git_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise ValueError(f"git {' '.join(args)} 失败: {detail}")
    return proc.stdout.strip()


def resolve_git_repo(repo: Path, base_ref: str) -> tuple[Path, Path, str]:
    git_root = Path(run_git(repo, "rev-parse", "--show-toplevel")).resolve()
    try:
        rel_subdir = repo.resolve().relative_to(git_root)
    except ValueError:
        rel_subdir = Path(".")
    base_commit = run_git(
        git_root, "rev-parse", "--verify", "--end-of-options", f"{base_ref}^{{commit}}"
    )
    return git_root, rel_subdir, base_commit


def create_worktree(
    git_root: Path,
    rel_subdir: Path,
    base_commit: str,
    wt_path: Path,
    branch_name: str,
) -> WorktreeInfo:
    if wt_path.exists() or wt_path.is_symlink():
        if not wt_path.is_dir():
            raise ValueError(f"worktree 目标路径已存在且不是目录: {wt_path}")
        if any(wt_path.iterdir()):
            raise ValueError(f"worktree 目标目录已存在且非空: {wt_path}")
    wt_path.parent.mkdir(parents=True, exist_ok=True)
    run_git(git_root, "worktree", "add", "-b", branch_name, str(wt_path), base_commit)
    work_cwd = (wt_path / rel_subdir).resolve() if str(rel_subdir) != "." else wt_path.resolve()
    return WorktreeInfo(
        git_root=git_root,
        worktree_path=wt_path.resolve(),
        work_cwd=work_cwd,
        branch=branch_name,
        base_commit=base_commit,
    )


def parse_json_lines(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
    except json.JSONDecodeError:
        pass
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                events.append(obj)
        except json.JSONDecodeError:
            continue
    return events


def extract_claude(raw_path: Path) -> tuple[str, str, str]:
    events = parse_json_lines(raw_path)
    session_id = ""
    result_event: dict[str, Any] | None = None
    for event in events:
        if not session_id and isinstance(event.get("session_id"), str):
            session_id = event["session_id"]
        if event.get("type") == "result":
            result_event = event
    if result_event is None:
        return session_id, "", "Claude Code 输出中缺少 result 事件"
    if isinstance(result_event.get("session_id"), str) and result_event["session_id"]:
        session_id = result_event["session_id"]
    errors = result_event.get("errors")
    if result_event.get("is_error") or (
        result_event.get("subtype") and result_event.get("subtype") != "success"
    ):
        detail = errors or result_event.get("result") or result_event.get("subtype")
        return session_id, "", f"Claude Code 返回错误: {detail}"
    stop_reason = result_event.get("stop_reason")
    if stop_reason in ("max_tokens", "refusal", "model_context_window_exceeded"):
        return session_id, "", f"Claude Code 提前终止: {stop_reason}"
    text = result_event.get("result")
    if not isinstance(text, str) or not text.strip():
        return session_id, "", "Claude Code 最终回复为空"
    return session_id, text.strip(), ""


def extract_codex_details(raw_path: Path, last_msg_path: Path) -> tuple[str, str, str, list[str]]:
    events = parse_json_lines(raw_path)
    session_id = ""
    fatal_msgs: list[str] = []
    transient_msgs: list[str] = []
    fallback_texts: list[str] = []
    for event in events:
        if not session_id:
            for key in ("thread_id", "session_id"):
                val = event.get(key)
                if isinstance(val, str) and val:
                    session_id = val
                    break
        etype = event.get("type")
        if etype == "turn.failed":
            msg = event.get("message") or event.get("error") or str(event)
            fatal_msgs.append(str(msg))
        elif etype == "error":
            msg = event.get("message") or event.get("error") or str(event)
            transient_msgs.append(str(msg))
        elif etype == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                txt = item.get("text")
                if isinstance(txt, str) and txt.strip():
                    fallback_texts.append(txt.strip())

    text = ""
    if last_msg_path.exists():
        text = last_msg_path.read_text(encoding="utf-8", errors="replace").strip()
    if not text and fallback_texts:
        text = fallback_texts[-1]

    if fatal_msgs:
        return session_id, text, "; ".join(fatal_msgs), transient_msgs
    if not text:
        if transient_msgs:
            return session_id, "", "; ".join(transient_msgs), transient_msgs
        return session_id, "", "Codex 最终回复为空", transient_msgs
    # Valid text and no turn.failed: treat ordinary `error` events as non-fatal warnings.
    return session_id, text, "", transient_msgs


def extract_codex(raw_path: Path, last_msg_path: Path) -> tuple[str, str, str]:
    session_id, text, err, _ = extract_codex_details(raw_path, last_msg_path)
    return session_id, text, err


def extract_agy(raw_path: Path) -> tuple[str, str, str]:
    events = parse_json_lines(raw_path)
    session_id = ""
    result_event: dict[str, Any] | None = None
    for event in events:
        if not session_id:
            for key in ("conversation_id", "session_id", "conversationId"):
                val = event.get(key)
                if isinstance(val, str) and val:
                    session_id = val
                    break
            if not session_id:
                for sub_key in ("init", "metadata", "result"):
                    sub = event.get(sub_key)
                    if isinstance(sub, dict):
                        for key in ("conversation_id", "session_id", "conversationId"):
                            val = sub.get(key)
                            if isinstance(val, str) and val:
                                session_id = val
                                break
        if event.get("event") == "result" or event.get("type") == "result":
            result_event = event

    if result_event is None:
        return session_id, "", "Antigravity CLI 输出中缺少 result 事件"

    payload = result_event.get("result")
    if isinstance(payload, dict):
        status = payload.get("status")
        err = payload.get("error")
        resp = payload.get("response") or payload.get("text") or ""
        if status and status != "SUCCESS":
            return session_id, "", str(err or f"agy 返回状态 {status}")
        if err:
            return session_id, "", str(err)
        if not isinstance(resp, str) or not resp.strip():
            return session_id, "", "Antigravity CLI 最终回复为空"
        return session_id, resp.strip(), ""

    if isinstance(payload, str) and payload.strip():
        return session_id, payload.strip(), ""
    return session_id, "", "Antigravity CLI 无法解析 result 字段"


def build_command(
    executor: str,
    mode: str,
    model: str,
    effort: str,
    repo: Path,
    brief_text: str,
    resume: str | None,
    add_dirs: list[Path],
    last_msg_path: Path,
) -> tuple[list[str], bytes | None, Path]:
    readonly = mode in ("scout", "review")

    if executor == "claude":
        if readonly:
            cmd = [
                "claude",
                "--print",
                "--verbose",
                "--output-format",
                "stream-json",
                "--model",
                model,
                "--effort",
                effort,
                "--no-session-persistence",
                "--tools",
                CLAUDE_READ_TOOLS,
                "--allowedTools",
                CLAUDE_READ_TOOLS,
                "--permission-mode",
                "dontAsk",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--setting-sources",
                "user",
                "--settings",
                '{"disableAllHooks":true}',
            ]
            for d in add_dirs:
                cmd.extend(["--add-dir", str(d)])
            return cmd, brief_text.encode("utf-8"), repo

        cmd = ["claude", "-p"]
        if resume:
            cmd.extend(["--resume", resume])
        cmd.extend(
            [
                "--model",
                model,
                "--effort",
                effort,
                "--permission-mode",
                "auto",
                "--disallowedTools",
                *CLAUDE_WRITE_DISALLOWED,
                "--output-format",
                "json",
            ]
        )
        for d in add_dirs:
            cmd.extend(["--add-dir", str(d)])
        return cmd, brief_text.encode("utf-8"), repo

    if executor == "codex":
        effort_cfg = f'model_reasoning_effort="{effort}"'
        approval_cfg = 'approval_policy="never"'
        if resume:
            cmd = [
                "codex",
                "exec",
                "resume",
                "-m",
                model,
                "-c",
                effort_cfg,
                "-c",
                approval_cfg,
                "--disable",
                "multi_agent",
                "--json",
                "-o",
                str(last_msg_path),
                resume,
                "-",
            ]
            return cmd, brief_text.encode("utf-8"), repo

        cmd = [
            "codex",
            "exec",
            "-C",
            str(repo),
            "-s",
            "read-only" if readonly else "workspace-write",
            "-m",
            model,
            "-c",
            effort_cfg,
            "-c",
            approval_cfg,
            "--disable",
            "multi_agent",
            "--json",
            "-o",
            str(last_msg_path),
        ]
        if readonly:
            cmd.extend(["--ephemeral", "--skip-git-repo-check"])
        else:
            for d in add_dirs:
                cmd.extend(["--add-dir", str(d)])
        cmd.append("-")
        return cmd, brief_text.encode("utf-8"), repo

    if executor == "agy":
        settings = AGY_READONLY_SETTINGS if readonly else AGY_WRITE_SETTINGS
        cmd = [
            "agy",
            "--model",
            model,
            "--effort",
            effort,
            "--mode",
            "plan" if readonly else "auto",
            "--sandbox",
            "--output-format",
            "stream-json",
            "--settings",
            json.dumps(settings, ensure_ascii=False),
        ]
        if readonly:
            cmd.append("--disable-slash-commands")
        if resume:
            cmd.extend(["--conversation", resume])
        for d in add_dirs:
            cmd.extend(["--add-dir", str(d)])
        cmd.extend(["-p", brief_text])
        return cmd, None, repo

    raise ValueError(f"不支持的执行器: {executor}")


def terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def run_process(
    cmd: list[str],
    cwd: Path,
    stdin_bytes: bytes | None,
    raw_path: Path,
    stderr_path: Path,
    timeout: float,
) -> tuple[int, bool]:
    effective_timeout = timeout if timeout > 0 else None
    with raw_path.open("wb") as stdout_f, stderr_path.open("wb") as stderr_f:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=build_env(),
            stdin=subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
            stdout=stdout_f,
            stderr=stderr_f,
            start_new_session=(os.name == "posix"),
        )
        try:
            proc.communicate(input=stdin_bytes, timeout=effective_timeout)
            return proc.returncode, False
        except subprocess.TimeoutExpired:
            terminate_process_group(proc)
            try:
                proc.communicate(timeout=2)
            except Exception:
                pass
            return TIMEOUT_EXIT_CODE, True


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
GENERIC_EMPTY_ERRORS = frozenset(
    {
        "Codex 最终回复为空",
        "Claude Code 输出中缺少 result 事件",
        "Claude Code 最终回复为空",
        "Antigravity CLI 输出中缺少 result 事件",
        "Antigravity CLI 最终回复为空",
    }
)
STDERR_NOISE_PREFIXES = (
    "WARNING: proceeding, even though we could not create PATH aliases:",
    "WARNING: This thread is configured to ask a human for approval.",
    "- To review requests yourself,",
    "- To change the thread's saved reviewer,",
    "- To disable approval prompts",
)


def extract_stderr_hint(stderr_path: Path, max_len: int = 240) -> str:
    if not stderr_path.exists():
        return ""
    raw = stderr_path.read_text(encoding="utf-8", errors="replace")
    cleaned_lines: list[str] = []
    for line in raw.splitlines():
        text = ANSI_ESCAPE_RE.sub("", line).strip()
        if not text:
            continue
        cleaned_lines.append(text)
    if not cleaned_lines:
        return ""
    meaningful = [
        line
        for line in cleaned_lines
        if not any(line.startswith(prefix) for prefix in STDERR_NOISE_PREFIXES)
    ]
    chosen = meaningful[-1] if meaningful else cleaned_lines[-1]
    chosen = re.sub(r"\s+", " ", chosen).strip()
    if len(chosen) > max_len:
        chosen = chosen[: max_len - 1] + "…"
    return chosen


def execute_single(
    *,
    executor: str,
    mode: str,
    model: str,
    effort: str,
    work_repo: Path,
    brief_text: str,
    brief_source: Path,
    resume: str | None,
    add_dirs: list[Path],
    out_dir: Path,
    timeout: float,
    shard: ShardSpec | None = None,
    worktree: WorktreeInfo | None = None,
) -> RunResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "raw.jsonl"
    stderr_path = out_dir / "stderr.log"
    last_msg_path = out_dir / "last_message.txt"
    result_path = out_dir / "result.txt"
    meta_path = out_dir / "meta.json"

    final_brief = prepend_worktree_header(brief_text, worktree) if worktree else brief_text
    rendered_brief_path = out_dir / "brief.md"
    rendered_brief_path.write_text(final_brief, encoding="utf-8")

    cmd, stdin_bytes, cwd = build_command(
        executor=executor,
        mode=mode,
        model=model,
        effort=effort,
        repo=work_repo,
        brief_text=final_brief,
        resume=resume,
        add_dirs=add_dirs,
        last_msg_path=last_msg_path,
    )

    started = time.monotonic()
    timed_out = False
    not_found_err = ""
    try:
        returncode, timed_out = run_process(
            cmd=cmd,
            cwd=cwd,
            stdin_bytes=stdin_bytes,
            raw_path=raw_path,
            stderr_path=stderr_path,
            timeout=timeout,
        )
    except FileNotFoundError:
        returncode = 127
        not_found_err = f"未找到可执行命令 `{cmd[0]}`，请确认已安装并在 PATH 中。"
    duration_sec = round(time.monotonic() - started, 2)

    warnings: list[str] = []
    if not_found_err:
        session_id, text, err = "", "", not_found_err
    else:
        if executor == "claude":
            session_id, text, err = extract_claude(raw_path)
        elif executor == "codex":
            session_id, text, err, warnings = extract_codex_details(raw_path, last_msg_path)
        else:
            session_id, text, err = extract_agy(raw_path)

    if timed_out:
        err = f"执行超时（超过 {timeout:g}s 已终止）"
    else:
        if returncode != 0 and not err and warnings:
            err = "; ".join(warnings)
        if not not_found_err and (returncode != 0 or not text) and (not err or err in GENERIC_EMPTY_ERRORS):
            stderr_hint = extract_stderr_hint(stderr_path)
            if stderr_hint:
                err = f"{err} (stderr: {stderr_hint})" if err else f"进程退出码 {returncode} (stderr: {stderr_hint})"

    if text:
        result_path.write_text(text + "\n", encoding="utf-8")

    ok = (not timed_out) and (returncode == 0) and bool(text) and (not err)
    status = "ok" if ok else ("timeout" if timed_out else "failed")

    res = RunResult(
        shard_id=shard.shard_id if shard else "main",
        name=shard.name if shard else "main",
        target=shard.target if shard else "",
        executor=executor,
        model=model,
        effort=effort,
        mode=mode,
        repo=str(work_repo),
        brief=str(brief_source),
        resume=resume or "",
        session_id=session_id,
        returncode=returncode,
        ok=ok,
        timed_out=timed_out,
        status=status,
        duration_sec=duration_sec,
        error=err if not ok else "",
        text=text,
        output_dir=str(out_dir),
        raw_log=str(raw_path),
        stderr_log=str(stderr_path),
        result_file=str(result_path),
        warnings=warnings,
        worktree_path=str(worktree.worktree_path) if worktree else "",
        worktree_branch=worktree.branch if worktree else "",
        worktree_base_commit=worktree.base_commit if worktree else "",
    )

    meta_payload = asdict(res)
    meta_payload.pop("text", None)
    meta_path.write_text(
        json.dumps(meta_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return res


def one_line_preview(text: str, max_len: int = 80) -> str:
    for line in text.splitlines():
        cleaned = line.strip().lstrip("#-* ").strip()
        if cleaned:
            cleaned = cleaned.replace("|", "\\|")
            return cleaned if len(cleaned) <= max_len else cleaned[: max_len - 1] + "…"
    return "-"


def truncate_shard_text(text: str, max_chars: int, result_file: str) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rstrip()
    return (
        f"{clipped}\n\n"
        f"... [已截断至 {max_chars} 字符，原文共 {len(text)} 字符；完整结果见 `{result_file}`]"
    )


def format_sharded_summary(
    *,
    executor: str,
    model: str,
    effort: str,
    mode: str,
    out_dir: Path,
    results: list[RunResult],
    max_stdout_chars: int = 0,
    summary_only: bool = False,
) -> str:
    ok_count = sum(1 for r in results if r.ok)
    timeout_count = sum(1 for r in results if r.timed_out)
    failed_count = len(results) - ok_count - timeout_count

    lines = [
        f"executor: {executor}",
        f"model: {model}",
        f"effort: {effort}",
        f"mode: {mode}",
        f"shards: {len(results)} (ok={ok_count}, failed={failed_count}, timeout={timeout_count})",
        f"output_dir: {out_dir}",
        f"summary_json: {out_dir / 'summary.json'}",
        f"summary_md: {out_dir / 'summary.md'}",
        "",
        "| Shard | Status | Duration | Session | Worktree / Branch | Summary / Error |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in results:
        wt_col = f"`{r.worktree_path}` (`{r.worktree_branch}`)" if r.worktree_path else "-"
        note = r.error.replace("|", "\\|") if not r.ok else one_line_preview(r.text)
        sid = r.session_id or "-"
        safe_name = r.name.replace("|", "\\|")
        lines.append(
            f"| `{r.shard_id}` ({safe_name}) | {r.status} | {r.duration_sec}s | `{sid}` | {wt_col} | {note} |"
        )

    if summary_only:
        return "\n".join(lines)

    lines.append("")
    lines.append("--- SHARD RESULTS ---")
    for r in results:
        lines.append("")
        lines.append(f"### [{r.shard_id}] {r.name} ({r.status}, {r.duration_sec}s)")
        if r.worktree_path:
            lines.append(f"- worktree: `{r.worktree_path}` (branch: `{r.worktree_branch}`)")
        if r.warnings:
            lines.append(f"- warnings: {'; '.join(r.warnings)}")
        if not r.ok:
            lines.append(f"- error: {r.error or f'退出码 {r.returncode}'}")
            lines.append(f"- logs: `{r.raw_log}` | `{r.stderr_log}`")
        if r.text:
            result_ref = r.result_file or str(Path(r.output_dir) / "result.txt")
            lines.append(truncate_shard_text(r.text, max_stdout_chars, result_ref))
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Unified dispatcher for delegating tasks to claude / codex / agy CLI."
    )
    parser.add_argument(
        "--executor",
        required=True,
        choices=tuple(DEFAULTS.keys()),
        help="目标执行器 CLI: claude | codex | agy",
    )
    parser.add_argument(
        "--mode",
        required=True,
        choices=("scout", "write", "review"),
        help="执行模式: scout(只读调研) | write(受限写实施) | review(全新只读审查)",
    )
    parser.add_argument("--repo", required=True, help="目标仓库根目录")
    parser.add_argument("--brief", required=True, help="任务 Brief 文件路径（UTF-8）")
    parser.add_argument("--model", help="覆盖默认模型名")
    parser.add_argument(
        "--effort",
        help="覆盖按模式自适应的默认思考强度（默认 scout/review 偏轻、write 偏深）",
    )
    parser.add_argument("--resume", help="续跑上次会话 ID（仅允许单次 write 模式）")
    parser.add_argument(
        "--add-dir",
        action="append",
        default=[],
        help="附加目录（可重复；启动前校验存在且为目录；codex 只读/resume 模式不传递）",
    )
    parser.add_argument("--out-dir", help="原始日志与汇总输出目录（默认自动创建临时目录）")
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="可选：单个执行单元的超时熔断秒数（默认 0 不设硬超时，以执行器明确失败退出为准；超时以 124 退出）",
    )
    parser.add_argument(
        "--shard",
        action="append",
        default=[],
        help="并发分片目标（可重复；支持 '名称::目标' 语法，会注入 Brief 的 {{SHARD}} 或自动追加）",
    )
    parser.add_argument(
        "--shards-file",
        help="分片清单文件（逐行文本忽略空行与 # 注释，或 JSON 数组）",
    )
    parser.add_argument(
        "--max-concurrency",
        type=int,
        default=4,
        help="分片模式最大并发数（默认 4）",
    )
    parser.add_argument(
        "--max-stdout-chars",
        type=int,
        default=DEFAULT_MAX_STDOUT_CHARS,
        help=f"分片模式下 stdout 每分片最大输出字符数（默认 {DEFAULT_MAX_STDOUT_CHARS}，0 表示不截断；summary.md 始终保留全文）",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="分片模式下 stdout 仅打印头部与汇总总表（完整正文见 summary.md 与各分片 result.txt）",
    )
    parser.add_argument(
        "--worktree",
        action="store_true",
        help="仅限 write 模式：为本次写任务（或每个分片）创建独立 git worktree 隔离执行",
    )
    parser.add_argument(
        "--worktree-base",
        default="HEAD",
        help="--worktree 的基线引用（默认 HEAD）",
    )
    parser.add_argument(
        "--worktree-dir",
        help="--worktree 存放根目录（默认放在 --out-dir 下）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    defaults = DEFAULTS[args.executor]
    model = args.model or defaults["model"]
    effort = args.effort or resolve_default_effort(args.executor, args.mode)
    if effort not in defaults["efforts"]:
        print(
            f"错误: {args.executor} 不支持 --effort {effort}（可选: {', '.join(defaults['efforts'])}）",
            file=sys.stderr,
        )
        return 2

    if args.timeout < 0:
        print("错误: --timeout 不能为负数", file=sys.stderr)
        return 2

    if args.max_concurrency < 1:
        print("错误: --max-concurrency 必须 >= 1", file=sys.stderr)
        return 2

    if args.max_stdout_chars < 0:
        print("错误: --max-stdout-chars 不能为负数", file=sys.stderr)
        return 2

    try:
        shards = parse_shards(args.shard, args.shards_file)
    except ValueError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    if args.shards_file and not shards:
        print("错误: --shards-file 未解析出任何有效分片", file=sys.stderr)
        return 2

    if args.resume and args.mode != "write":
        print(
            f"错误: --mode {args.mode} 禁止使用 --resume（调研与独立审查必须使用全新上下文）",
            file=sys.stderr,
        )
        return 2

    if args.resume and shards:
        print("错误: 分片模式禁止使用 --resume", file=sys.stderr)
        return 2

    if args.worktree and args.mode != "write":
        print("错误: --worktree 仅限 --mode write 使用", file=sys.stderr)
        return 2

    if args.worktree and args.resume:
        print(
            "错误: 续跑已有 worktree 会话请直接传 --repo <worktree_path> --resume <SESSION_ID>，不要重复传 --worktree",
            file=sys.stderr,
        )
        return 2

    if shards and args.mode == "write" and not args.worktree:
        print(
            "错误: write 模式下禁止无隔离并发分片；如需同仓并发写，请同时传入 --worktree",
            file=sys.stderr,
        )
        return 2

    repo = Path(args.repo).expanduser().resolve()
    if not repo.is_dir():
        print(f"错误: --repo 目录不存在: {repo}", file=sys.stderr)
        return 2

    brief_path = Path(args.brief).expanduser().resolve()
    if not brief_path.is_file():
        print(f"错误: --brief 文件不存在: {brief_path}", file=sys.stderr)
        return 2
    brief_text = brief_path.read_text(encoding="utf-8")
    if not brief_text.strip():
        print(f"错误: --brief 文件为空: {brief_path}", file=sys.stderr)
        return 2

    add_dirs: list[Path] = []
    for raw_dir in args.add_dir:
        resolved_dir = Path(raw_dir).expanduser().resolve()
        if not resolved_dir.is_dir():
            print(f"错误: --add-dir 目录不存在或不是目录: {resolved_dir}", file=sys.stderr)
            return 2
        add_dirs.append(resolved_dir)

    if args.executor == "codex" and add_dirs and (args.mode in ("scout", "review") or args.resume):
        print(
            "警告: codex 在只读模式或 resume 模式下不传递 --add-dir（codex --add-dir 为可写授权）；请确保所需材料已位于目标仓库或在 Brief 中内联关键路径。",
            file=sys.stderr,
        )

    git_info: tuple[Path, Path, str] | None = None
    if args.worktree:
        try:
            git_info = resolve_git_repo(repo, args.worktree_base)
        except ValueError as exc:
            print(f"错误: 初始化 --worktree 失败: {exc}", file=sys.stderr)
            return 2

    if args.out_dir:
        out_dir = Path(args.out_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = Path(tempfile.mkdtemp(prefix=f"agent-delegate-{args.executor}-"))

    run_tag = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"

    # --- Single execution mode ---
    if not shards:
        if "{{SHARD}}" in brief_text:
            print(
                "警告: 单次模式下检测到 Brief 残留字面 {{SHARD}} 占位符，请确认是否遗漏了 --shard / --shards-file。",
                file=sys.stderr,
            )

        worktree: WorktreeInfo | None = None
        work_repo = repo
        if args.worktree and git_info is not None:
            git_root, rel_subdir, base_commit = git_info
            wt_path = (
                Path(args.worktree_dir).expanduser().resolve()
                if args.worktree_dir
                else (out_dir / "worktree")
            )
            branch_name = f"delegate/{run_tag}"
            try:
                worktree = create_worktree(git_root, rel_subdir, base_commit, wt_path, branch_name)
                work_repo = worktree.work_cwd
            except ValueError as exc:
                print(f"错误: 创建 git worktree 失败: {exc}", file=sys.stderr)
                return 1

        res = execute_single(
            executor=args.executor,
            mode=args.mode,
            model=model,
            effort=effort,
            work_repo=work_repo,
            brief_text=brief_text,
            brief_source=brief_path,
            resume=args.resume,
            add_dirs=add_dirs,
            out_dir=out_dir,
            timeout=args.timeout,
            worktree=worktree,
        )

        print(f"executor: {res.executor}")
        print(f"model: {res.model}")
        print(f"effort: {res.effort}")
        print(f"mode: {res.mode}")
        print(f"session_id: {res.session_id}")
        print(f"duration: {res.duration_sec}s")
        print(f"output_dir: {res.output_dir}")
        if res.worktree_path:
            print(f"worktree_path: {res.worktree_path}")
            print(f"worktree_branch: {res.worktree_branch}")
            print(f"worktree_base: {res.worktree_base_commit}")
        print(f"status: {res.status}")
        if res.warnings:
            print(f"warning: {'; '.join(res.warnings)}", file=sys.stderr)

        if not res.ok:
            reason = res.error or f"进程退出码 {res.returncode}"
            print(f"error: {reason}", file=sys.stderr)
            print(f"raw_log: {res.raw_log}", file=sys.stderr)
            print(f"stderr_log: {res.stderr_log}", file=sys.stderr)
            if res.text:
                print("--- PARTIAL RESULT ---")
                print(res.text)
            if res.timed_out:
                return TIMEOUT_EXIT_CODE
            return res.returncode if res.returncode != 0 else 1

        print("--- RESULT ---")
        print(res.text)
        return 0

    # --- Concurrent sharded execution mode ---
    shard_worktrees: dict[str, WorktreeInfo | None] = {}
    if args.worktree and git_info is not None:
        git_root, rel_subdir, base_commit = git_info
        wt_root = (
            Path(args.worktree_dir).expanduser().resolve()
            if args.worktree_dir
            else (out_dir / "worktrees")
        )
        wt_root.mkdir(parents=True, exist_ok=True)
        # Create all worktrees sequentially first to avoid concurrent .git lock contention.
        created_worktrees: list[WorktreeInfo] = []
        for shard in shards:
            wt_path = wt_root / shard.shard_id
            branch_name = f"delegate/{run_tag}-{shard.shard_id}"
            try:
                wt = create_worktree(git_root, rel_subdir, base_commit, wt_path, branch_name)
                shard_worktrees[shard.shard_id] = wt
                created_worktrees.append(wt)
            except ValueError as exc:
                for prev in reversed(created_worktrees):
                    try:
                        run_git(
                            prev.git_root, "worktree", "remove", "--force", str(prev.worktree_path)
                        )
                        run_git(prev.git_root, "branch", "-D", prev.branch)
                    except ValueError:
                        pass
                print(f"错误: 为 {shard.shard_id} 创建 git worktree 失败: {exc}", file=sys.stderr)
                return 1
    else:
        for shard in shards:
            shard_worktrees[shard.shard_id] = None

    results_by_index: dict[int, RunResult] = {}
    workers = min(args.max_concurrency, len(shards))

    def _run_shard(shard: ShardSpec) -> RunResult:
        wt = shard_worktrees[shard.shard_id]
        rendered = render_shard_brief(brief_text, shard, len(shards))
        return execute_single(
            executor=args.executor,
            mode=args.mode,
            model=model,
            effort=effort,
            work_repo=wt.work_cwd if wt else repo,
            brief_text=rendered,
            brief_source=brief_path,
            resume=None,
            add_dirs=add_dirs,
            out_dir=out_dir / "shards" / shard.shard_id,
            timeout=args.timeout,
            shard=shard,
            worktree=wt,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {pool.submit(_run_shard, s): s for s in shards}
        for future in as_completed(future_map):
            shard = future_map[future]
            try:
                results_by_index[shard.index] = future.result()
            except Exception as exc:
                wt = shard_worktrees[shard.shard_id]
                shard_out = out_dir / "shards" / shard.shard_id
                results_by_index[shard.index] = RunResult(
                    shard_id=shard.shard_id,
                    name=shard.name,
                    target=shard.target,
                    executor=args.executor,
                    model=model,
                    effort=effort,
                    mode=args.mode,
                    repo=str(wt.work_cwd if wt else repo),
                    brief=str(brief_path),
                    resume="",
                    session_id="",
                    returncode=1,
                    ok=False,
                    timed_out=False,
                    status="failed",
                    duration_sec=0.0,
                    error=f"分片执行器异常: {type(exc).__name__}: {exc}",
                    text="",
                    output_dir=str(shard_out),
                    raw_log=str(shard_out / "raw.jsonl"),
                    stderr_log=str(shard_out / "stderr.log"),
                    result_file=str(shard_out / "result.txt"),
                    worktree_path=str(wt.worktree_path) if wt else "",
                    worktree_branch=wt.branch if wt else "",
                    worktree_base_commit=wt.base_commit if wt else "",
                )

    ordered_results = [results_by_index[s.index] for s in shards]

    summary_json_payload = {
        "executor": args.executor,
        "model": model,
        "effort": effort,
        "mode": args.mode,
        "total": len(ordered_results),
        "succeeded": sum(1 for r in ordered_results if r.ok),
        "failed": sum(1 for r in ordered_results if not r.ok and not r.timed_out),
        "timed_out": sum(1 for r in ordered_results if r.timed_out),
        "output_dir": str(out_dir),
        "shards": [asdict(r) for r in ordered_results],
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary_json_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Full untruncated report always persisted to summary.md
    full_summary_md = format_sharded_summary(
        executor=args.executor,
        model=model,
        effort=effort,
        mode=args.mode,
        out_dir=out_dir,
        results=ordered_results,
        max_stdout_chars=0,
        summary_only=False,
    )
    (out_dir / "summary.md").write_text(full_summary_md + "\n", encoding="utf-8")

    # Bounded output printed to stdout to protect orchestrator context
    stdout_summary = format_sharded_summary(
        executor=args.executor,
        model=model,
        effort=effort,
        mode=args.mode,
        out_dir=out_dir,
        results=ordered_results,
        max_stdout_chars=args.max_stdout_chars,
        summary_only=args.summary_only,
    )
    print(stdout_summary)

    failed_results = [r for r in ordered_results if not r.ok]
    if not failed_results:
        return 0
    if all(r.timed_out for r in failed_results):
        return TIMEOUT_EXIT_CODE
    return 1


if __name__ == "__main__":
    sys.exit(main())
