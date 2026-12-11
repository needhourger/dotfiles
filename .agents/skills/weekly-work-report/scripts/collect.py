"""Collect evidence for a weekly report. Output JSON Lines, diagnostics on stderr."""

import argparse
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
import gzip
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def emit(**record):
    print(json.dumps(record, ensure_ascii=False))


def window(now, zone, week=None, start=None, end=None):
    today = now.astimezone(zone).date()
    if start is None:
        monday = today - timedelta(days=today.weekday())
        start = monday if week == "this" else monday - timedelta(days=7)
        end = today if week == "this" else monday - timedelta(days=1)
    if end < start or start > today:
        raise ValueError("日期范围无效，起始日应早于或等于结束日和今天")
    end = min(end, today)
    lower = datetime.combine(start, time.min, zone).astimezone(zone)
    upper = datetime.combine(end + timedelta(days=1), time.min, zone).astimezone(zone)
    return start, end, lower, min(now, upper)


def repositories(root):
    def walk_error(error):
        print(error, file=sys.stderr)

    for base, dirs, files in os.walk(root, onerror=walk_error):
        path = Path(base)
        if "HEAD" in files and {"objects", "refs"}.issubset(dirs):
            dirs.clear()  # Bare repository, no project directories inside.
            yield path
        elif ".git" in files or ".git" in dirs:
            if ".git" in dirs:
                dirs.remove(".git")
                if not (path / ".git/HEAD").is_file():
                    continue
            yield path


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args], stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", check=check,
    )


def collect_git(root, lower, upper):
    seen = set()
    for repo in repositories(root):
        try:
            identity = git(repo, "config", "--get", "user.email", check=False)
            email = identity.stdout.strip()
            if not email:
                print(f"{repo}: 无法确定本仓库的本人邮箱，已跳过", file=sys.stderr)
                continue
            contact = git(repo, "check-mailmap", f"<{email}>").stdout.strip()
            emails = {email.casefold(), contact.rsplit("<", 1)[-1].rstrip(">").casefold()}
            refs = ["--branches", "--remotes", "--tags"]
            if git(repo, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode == 0:
                refs.append("HEAD")  # Also cover detached worktrees.
            result = git(repo, "log", "--no-patch", "--no-show-signature",
                         f"--since-as-filter=@{int(lower.timestamp())}",
                         f"--until=@{math.ceil(upper.timestamp()) - 1}",
                         "--format=%H%x00%ae%x00%aE%x00%s", *refs, "--")
            for line in result.stdout.split("\n"):
                if not line:
                    continue
                sha, raw, canonical, subject = line.split("\0", 3)
                if sha not in seen and emails.intersection((raw.casefold(), canonical.casefold())):
                    seen.add(sha)
                    emit(repo=str(repo.relative_to(root)), commit=sha, subject=subject)
        except (subprocess.CalledProcessError, OSError) as error:
            print(f"{repo}: {getattr(error, 'stderr', '') or error}", file=sys.stderr)


@contextmanager
def transcript(path):
    if path.suffix == ".zst":
        with subprocess.Popen(["zstd", "-dc", "--", str(path)], stdout=subprocess.PIPE) as proc:
            yield proc.stdout
            if proc.wait():
                raise OSError("zstd decompression failed")
    else:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as stream:
            yield stream


def conversation_text(row):
    data = row.get("payload") or {}
    if row.get("type") == "response_item" and data.get("type") == "message":
        role = data.get("role")
        if role in {"user", "assistant"}:
            parts = [p["text"] for p in data.get("content", []) if isinstance(p, dict)
                     and p.get("type") in {"input_text", "output_text", "text"} and p.get("text")]
            return role, "\n".join(parts)
    if row.get("type") == "event_msg":
        kind = data.get("type")
        if kind in {"user_message", "agent_message"}:
            return ("user" if kind == "user_message" else "assistant"), data.get("message")
        if kind == "task_complete":
            return "assistant", data.get("last_agent_message")
    return None, None


def collect_codex(home, lower, upper):
    seen = set()
    found_file = False
    for directory in ("sessions", "archived_sessions"):
        for path in sorted((home / directory).rglob("rollout-*.jsonl*")):
            if not path.name.endswith((".jsonl", ".jsonl.gz", ".jsonl.zst")):
                continue
            found_file = True
            sid = path.name.split(".jsonl")[0]
            project = None
            bad_rows = 0
            try:
                with transcript(path) as stream:
                    for line in stream:
                        try:
                            row = json.loads(line)
                            if not isinstance(row, dict):
                                raise ValueError("expected an object")
                            data = row.get("payload") or {}
                            if row.get("type") == "session_meta":
                                sid = data.get("id") or sid
                                project = data.get("cwd")
                                continue
                            if row.get("type") == "turn_context":
                                project = data.get("cwd") or project
                                continue
                            role, body = conversation_text(row)
                            if not body:
                                continue
                            stamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                            if stamp.tzinfo is None:
                                raise ValueError("timestamp without timezone")
                            if not lower <= stamp < upper:
                                continue
                            if body.lstrip().startswith(("# AGENTS.md instructions", "<environment_context>",
                                                        "<permissions instructions>", "<subagent_notification>")):
                                continue
                            body = re.sub(r"```.*?(?:```|$)", " ", body, flags=re.S)
                            body = " ".join(body.split())
                            key = (sid, stamp.astimezone(lower.tzinfo).date(), role, body)
                            if body and key not in seen:
                                seen.add(key)
                                emit(session=sid, project=project, at=stamp.isoformat(), role=role,
                                     excerpt=body[:900], truncated=len(body) > 900)
                        except (KeyError, TypeError, ValueError, AttributeError):
                            bad_rows += 1
            except (OSError, EOFError) as error:
                print(f"{path}: {error}", file=sys.stderr)
            if bad_rows:
                print(f"{path}: {bad_rows} 条记录无法解析或定时", file=sys.stderr)
    if not found_file:
        print("未找到本地 Codex 会话记录，请使用当前工具的历史接口", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=("git", "codex"))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--timezone", help="IANA 时区，默认系统本地时区")
    parser.add_argument("--week", choices=("last", "this"))
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    args = parser.parse_args()
    if bool(args.start) != bool(args.end) or (args.week and args.start):
        parser.error("指定 --week，或同时指定 --start 和 --end")
    try:
        zone = ZoneInfo(args.timezone) if args.timezone else None
        start, end, lower, upper = window(datetime.now().astimezone(), zone, args.week,
                                          args.start, args.end)
    except (ValueError, ZoneInfoNotFoundError) as error:
        parser.error(str(error))
    emit(start_date=str(start), end_date=str(end), since=lower.isoformat(),
         before=upper.astimezone(zone).isoformat())
    if args.source == "git":
        if not args.root.is_dir():
            parser.error("项目目录不存在")
        collect_git(args.root.resolve(), lower, upper)
    else:
        collect_codex(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"), lower, upper)


if __name__ == "__main__":
    main()
