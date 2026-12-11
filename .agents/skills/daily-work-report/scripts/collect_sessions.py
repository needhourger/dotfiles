#!/usr/bin/env python3
"""Collect local AI session topics for one day and workspace."""

import argparse
import gzip
import json
import os
import re
import sqlite3
import subprocess
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

TIMESTAMP = re.compile(r"<timestamp>\s*([^<]+?)\s*</timestamp>", re.I)
QUERY = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.I | re.S)
CONTEXT = re.compile(r"<(?:environment_context|user_instructions|system-reminder)\b[^>]*>.*?</(?:environment_context|user_instructions|system-reminder)>", re.S)
SECRET = re.compile(r"(?i)(?:api[_ -]?key|secret|token|password|authorization)\s*[:=]|\b(?:sk-|ghp_|AKIA)[\w-]{8,}|-----BEGIN .*PRIVATE KEY")


def json_lines(path):
    if path.suffix == ".zst":
        with subprocess.Popen(
            ["zstd", "-dc", "--", str(path)], stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        ) as process:
            yield from parse_lines(process.stdout)
            if process.wait():
                raise OSError("zstd decompression failed")
    else:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as stream:
            yield from parse_lines(stream)


def parse_lines(stream):
    for line in stream:
        if line.strip():
            record = json.loads(line)
            if isinstance(record, dict):
                yield record


def timestamp(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        pass
    value, _, suffix = value.partition(" (")
    offset = re.fullmatch(r"UTC([+-])(\d{1,2})(?::(\d{2}))?\)", suffix)
    zone = None
    if offset:
        delta = timedelta(hours=int(offset[2]), minutes=int(offset[3] or 0))
        zone = timezone(delta if offset[1] == "+" else -delta)
    for fmt in ("%A, %b %d, %Y, %I:%M %p", "%b %d, %Y, %I:%M %p", "%B %d, %Y, %I:%M %p"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=zone)
        except ValueError:
            continue
    return None


def message_text(message):
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    return "\n".join(part["text"] for part in content if isinstance(part, dict)
                     and part.get("type") in {"text", "input_text"}
                     and isinstance(part.get("text"), str))


def topic(text):
    text = CONTEXT.sub("", text)
    if "<INSTRUCTIONS>" in text or "AGENTS.md instructions" in text:
        return ""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = " ".join(text.split())
    if not text or SECRET.search(text):
        return ""
    return text if len(text) <= 120 else text[:119].rstrip() + "…"


def cursor_records(path, project):
    last_stamp = None
    for row in json_lines(path):
        text = message_text(row.get("message", {}))
        embedded = TIMESTAMP.search(text)
        if embedded:
            last_stamp = embedded[1]
        stamp = row.get("timestamp") or last_stamp
        cwd = row.get("cwd") or row.get("message", {}).get("cwd") or project
        if row.get("role") == "user":
            queries = QUERY.findall(text)
            if not queries:
                queries = [TIMESTAMP.sub("", text)]
            for query in queries:
                yield path.stem, cwd, stamp, query
        elif row.get("role") in {"assistant", "tool"}:
            yield path.stem, cwd, row.get("timestamp") or (embedded[1] if embedded else None), ""


def codex_records(path):
    cwd = None
    sid = path.name.split(".jsonl")[0]
    for row in json_lines(path):
        payload = row.get("payload", {})
        kind = row.get("type")
        if kind == "session_meta":
            if payload.get("parent_thread_id"):
                return
            sid = payload.get("id") or sid
            cwd = payload.get("cwd")
        elif kind == "turn_context":
            cwd = payload.get("cwd") or cwd
        elif kind == "response_item" and payload.get("role") == "user":
            yield sid, cwd, row.get("timestamp"), message_text(payload)
        elif kind == "event_msg" and payload.get("type") == "user_message":
            yield sid, cwd, row.get("timestamp"), payload.get("message", "")
        elif kind == "response_item" or (kind == "event_msg" and payload.get("type") in {"agent_message", "task_complete", "exec_command_begin", "exec_command_end"}):
            yield sid, cwd, row.get("timestamp"), ""


def claude_records(path):
    for row in json_lines(path):
        if row.get("type") == "user" and not row.get("isSidechain") and not row.get("isMeta"):
            yield row.get("sessionId") or path.stem, row.get("cwd"), row.get("timestamp"), message_text(row.get("message", {}))
        elif row.get("type") == "assistant" and not row.get("isSidechain"):
            yield row.get("sessionId") or path.stem, row.get("cwd"), row.get("timestamp"), ""


def antigravity_records(path):
    if path.suffix == ".jsonl":
        for row in json_lines(path):
            yield "prompt-history", row.get("workspace"), row.get("timestamp"), row.get("display", "")
        return
    # A read-only SQLite connection may still try to create WAL sidecar files.
    # Read an immutable snapshot only when the database has no pending WAL.
    if path.with_name(path.name + "-wal").exists():
        raise OSError("Antigravity summary has a live WAL")
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        rows = db.execute("""
            SELECT conversation_id, title, workspace_uris, last_user_input_time
            FROM conversation_summaries WHERE parent_conversation_id = ''
        """)
        for sid, title, uris, stamp in rows:
            for uri in json.loads(uris):
                yield sid, uri, stamp, title


def workspace(value, root):
    if not isinstance(value, str):
        return None
    if value.startswith("file://"):
        uri = urlsplit(value)
        if uri.netloc not in {"", "localhost"}:
            return None
        value = unquote(uri.path)
    path = Path(value)
    if path.is_absolute():
        path = path.resolve()
        if path.is_relative_to(root):
            return str(path.relative_to(root))
    return None


def collect(name, inputs, reader, root, day, zone):
    sessions = defaultdict(dict)
    issues = set()
    for path, cursor_project in inputs:
        try:
            records = reader(path, cursor_project) if cursor_project is not None else reader(path)
            for sid, cwd, raw_stamp, query in records:
                project = workspace(cwd, root)
                if project is None and name == "Cursor":
                    issues.add("unverified_workspace")
                if project is None:
                    continue
                stamp = timestamp(raw_stamp)
                if stamp is None:
                    issues.add("undated_records")
                    continue
                if stamp.tzinfo and stamp.year > 1:
                    stamp = stamp.astimezone(zone)
                if stamp.date() == day:
                    topics = sessions[sid, project]
                    if isinstance(query, str) and (label := topic(query)):
                        topics[label] = None
        except (OSError, ValueError, sqlite3.Error, TypeError, AttributeError) as error:
            issues.add(type(error).__name__)
    failures = issues - {"undated_records"}
    status = ("partial" if sessions or not failures else "unreadable") if issues else (
        "matched" if sessions else "no_matches" if inputs else "no_local_records"
    )
    print(json.dumps({"source": name, "status": status, "issues": sorted(issues)}, ensure_ascii=False))
    for (sid, project), topics in sorted(sessions.items()):
        print(json.dumps({"source": name, "session": sid, "project": project,
                          "topics": list(topics)}, ensure_ascii=False))


def files(directory, pattern):
    return [(path, None) for path in sorted(directory.glob(pattern)) if path.is_file()]


def cursor_files(directory, root):
    slug = str(root).lstrip("/").replace("/", "-")
    result = []
    for project in sorted(directory.iterdir()) if directory.is_dir() else []:
        if project.name != slug and not project.name.startswith(slug + "-"):
            continue
        transcripts = project / "agent-transcripts"
        main_files = sorted(transcripts.glob("*.jsonl"))
        for folder in sorted(transcripts.glob("*/")):
            primary = folder / f"{folder.name}.jsonl"
            if primary.is_file():
                main_files.append(primary)
            elif fallback := sorted(folder.glob("*.jsonl")):
                main_files.append(fallback[0])
        result.extend((path, str(root) if project.name == slug else "") for path in main_files)
    return result


def main():
    home = Path.home()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--timezone", default=os.environ.get("TZ"))
    parser.add_argument("--projects-root", type=Path, default=home / ".cursor/projects")
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME", home / ".codex")))
    parser.add_argument("--claude-home", type=Path, default=Path(os.environ.get("CLAUDE_CONFIG_DIR", home / ".claude")))
    parser.add_argument("--antigravity-home", type=Path, default=home / ".gemini/antigravity-cli")
    args = parser.parse_args()
    zone = ZoneInfo(args.timezone) if args.timezone else None
    day = args.date or datetime.now(zone).date()
    root = Path(args.root).resolve()

    sources = (
        ("Cursor", lambda: cursor_files(args.projects_root.expanduser(), root), cursor_records),
        ("Codex", lambda: files(args.codex_home.expanduser() / "sessions", "**/rollout-*.jsonl*")
         + files(args.codex_home.expanduser() / "archived_sessions", "**/rollout-*.jsonl*"), codex_records),
        ("Claude Code", lambda: files(args.claude_home.expanduser() / "projects", "*/*.jsonl"), claude_records),
        ("Antigravity", lambda: files(args.antigravity_home.expanduser(), "history.jsonl")
         + files(args.antigravity_home.expanduser(), "conversation_summaries.db"), antigravity_records),
    )
    for name, locate, reader in sources:
        try:
            collect(name, locate(), reader, root, day, zone)
        except OSError as error:
            print(json.dumps({"source": name, "status": "unreadable", "issues": [type(error).__name__]}))


if __name__ == "__main__":
    main()
