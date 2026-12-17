#!/usr/bin/env python3
"""Antigravity Stop hook: guaranteed desktop notification and sound alert."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

AGENTS_DIR = Path(__file__).resolve().parent.parent
SOUNDS_DIR = AGENTS_DIR / "sounds"
DONE_DIR = SOUNDS_DIR / "done"
ERROR_DIR = SOUNDS_DIR / "error"

FALLBACK_DONE = Path("/usr/share/sounds/freedesktop/stereo/complete.oga")
FALLBACK_ERROR = Path("/usr/share/sounds/freedesktop/stereo/dialog-warning.oga")

AUDIO_EXTENSIONS = {
    ".wav",
    ".ogg",
    ".oga",
    ".mp3",
    ".flac",
    ".m4a",
    ".opus",
    ".aiff",
    ".aac",
    ".webm",
}
SNDFILE_EXTENSIONS = {".wav", ".ogg", ".oga", ".flac", ".aiff"}

ERROR_REASONS = {
    "ERROR",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
    "TERMINAL_CUSTOM_HOOK",
}

REASON_LABELS = {
    "ERROR": "执行出错",
    "MAX_INVOCATIONS": "达到最大调用次数",
    "MAX_FORCED_INVOCATIONS": "达到最大续跑次数",
    "MAX_TOKEN_BUDGET_EXCEEDED": "超出 Token 预算",
    "TERMINAL_CUSTOM_HOOK": "被自定义 Hook 终止",
}


def pick_sound(is_error: bool) -> Path | None:
    search_dirs = [ERROR_DIR, DONE_DIR] if is_error else [DONE_DIR]
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        candidates = [
            p
            for p in directory.iterdir()
            if p.is_file()
            and not p.name.startswith(".")
            and p.suffix.lower() in AUDIO_EXTENSIONS
        ]
        if candidates:
            return random.choice(candidates)

    fallbacks = (
        [FALLBACK_ERROR, FALLBACK_DONE] if is_error else [FALLBACK_DONE]
    )
    for fallback in fallbacks:
        if fallback.is_file():
            return fallback
    return None


def build_audio_cmd(sound_path: Path) -> list[str] | None:
    ext = sound_path.suffix.lower()
    if ext in SNDFILE_EXTENSIONS:
        for player in ("pw-play", "paplay"):
            binary = shutil.which(player)
            if binary:
                return [binary, str(sound_path)]

    mpv = shutil.which("mpv")
    if mpv:
        return [mpv, "--no-video", "--really-quiet", "--no-terminal", str(sound_path)]

    ffplay = shutil.which("ffplay")
    if ffplay:
        return [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", str(sound_path)]

    for player in ("pw-play", "paplay"):
        binary = shutil.which(player)
        if binary:
            return [binary, str(sound_path)]

    return None


def play_sound_async(sound_path: Path | None) -> None:
    if sound_path is None:
        return
    cmd = build_audio_cmd(sound_path)
    if not cmd:
        return
    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )


def send_notification(title: str, body: str, is_error: bool) -> None:
    notify_send = shutil.which("notify-send")
    if not notify_send:
        return
    icon = "dialog-warning" if is_error else "dialog-information"
    subprocess.run(
        [
            notify_send,
            "--app-name=Antigravity",
            "--urgency=normal",
            f"--icon={icon}",
            title,
            body,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        timeout=3,
        check=False,
    )


def format_workspace_name(payload: dict) -> str:
    paths = payload.get("workspacePaths")
    if isinstance(paths, list) and paths:
        first = str(paths[0]).strip()
        if first:
            return Path(first).name or first
    cwd = str(payload.get("cwd") or "").strip()
    if cwd:
        return Path(cwd).name or cwd
    return ""


def summarize_input(text: str, limit: int = 80) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


def is_subagent_payload(payload: dict) -> bool:
    conv_id = str(payload.get("conversationId") or "").strip()
    root_id = str(payload.get("rootConversationId") or "").strip()
    return bool(root_id and conv_id and root_id != conv_id)


def is_waiting_for_background(payload: dict, is_error: bool) -> bool:
    if is_error:
        return False
    if "fullyIdle" in payload:
        return payload.get("fullyIdle") is not True
    # Proto3 protojson may omit default false values on real AGY payloads.
    if "hookEventName" in payload or "conversationId" in payload:
        return True
    return False


def main() -> None:
    raw = sys.stdin.read()
    payload: dict = {}
    if raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            pass

    reason = str(payload.get("terminationReason") or "").upper()
    if reason == "USER_CANCELED":
        return

    if is_subagent_payload(payload):
        return

    is_error = reason in ERROR_REASONS or bool(payload.get("error"))
    if is_waiting_for_background(payload, is_error):
        return

    ws_name = format_workspace_name(payload)

    base_title = "Antigravity 异常停止" if is_error else "Antigravity 已完成"
    title = f"{base_title} · {ws_name}" if ws_name else base_title

    error_msg = str(payload.get("error") or "").strip()
    last_input = str(payload.get("lastUserInput") or "").strip()

    if is_error:
        reason_label = REASON_LABELS.get(reason, reason or "执行异常")
        detail = summarize_input(error_msg) if error_msg else summarize_input(last_input)
        body = f"{reason_label}：{detail}" if detail else reason_label
    else:
        body = summarize_input(last_input) if last_input else "本轮任务已完成"

    send_notification(title, body, is_error)
    play_sound_async(pick_sound(is_error))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    finally:
        # Must emit valid StopHookResult JSON on stdout and allow stopping.
        sys.stdout.write(json.dumps({"decision": "stop"}) + "\n")
        sys.stdout.flush()
