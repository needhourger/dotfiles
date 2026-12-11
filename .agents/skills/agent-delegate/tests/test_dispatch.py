#!/usr/bin/env python3
"""Comprehensive zero-dependency unit tests for agent-delegate/scripts/dispatch.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import unittest


DISPATCH_PATH = Path(__file__).resolve().parent.parent / "scripts" / "dispatch.py"


def load_dispatch():
    spec = importlib.util.spec_from_file_location("dispatch", DISPATCH_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["dispatch"] = module
    spec.loader.exec_module(module)
    return module


D = load_dispatch()


def make_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    env = D.build_git_env()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, env=env, check=True)
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    (repo / "sub").mkdir()
    (repo / "sub" / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, env=env, check=True)


@contextlib.contextmanager
def prepend_path(bin_dir: Path):
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_path}"
    try:
        yield
    finally:
        os.environ["PATH"] = old_path


class TestDispatchUnit(unittest.TestCase):
    def test_build_command_security_and_modes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            for exe in ("claude", "codex", "agy"):
                model = D.DEFAULTS[exe]["model"]
                effort = D.DEFAULTS[exe]["effort"]
                for mode in ("scout", "write", "review"):
                    cmd, stdin_b, cwd = D.build_command(
                        exe, mode, model, effort, p, "hello", None, [p], p / "last.txt"
                    )
                    self.assertEqual(cmd[0], exe)
                    self.assertEqual(cwd, p)
                    self.assertNotIn("--dangerously-skip-permissions", cmd)
                    self.assertNotIn("--allow-dangerously-skip-permissions", cmd)
                    self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", cmd)
                    if exe == "codex" and mode in ("scout", "review"):
                        self.assertNotIn("--add-dir", cmd)
                        self.assertIn("--ephemeral", cmd)
                    if exe == "agy":
                        self.assertIsNone(stdin_b)
                        if mode == "write":
                            settings_arg = cmd[cmd.index("--settings") + 1]
                            for banned in ("git switch", "git restore", "git clean", "git reset"):
                                self.assertIn(banned, settings_arg)
                    else:
                        self.assertEqual(stdin_b, b"hello")
                        if exe == "claude" and mode in ("scout", "review"):
                            self.assertIn("--setting-sources", cmd)
                            self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "user")
                            self.assertIn("--settings", cmd)
                            self.assertEqual(
                                cmd[cmd.index("--settings") + 1], '{"disableAllHooks":true}'
                            )
                        if exe == "claude" and mode == "write":
                            for banned in (
                                "Bash(git reset)",
                                "Bash(git switch)",
                                "Bash(git switch *)",
                                "Bash(git restore)",
                                "Bash(git restore *)",
                                "Bash(git clean)",
                                "Bash(git clean *)",
                            ):
                                self.assertIn(banned, cmd)
                # Resume in write mode
                cmd, _, _ = D.build_command(
                    exe, "write", model, effort, p, "tweak", "sess-42", [], p / "last.txt"
                )
                self.assertIn("sess-42", cmd)

    def test_parse_shards_and_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            txt = p / "shards.txt"
            txt.write_text("# comment\n\nauth::Check auth/\nbilling/\n", encoding="utf-8")
            specs = D.parse_shards(["api::Check api/"], str(txt))
            self.assertEqual([s.name for s in specs], ["auth", "billing/", "api"])
            self.assertEqual([s.target for s in specs], ["Check auth/", "billing/", "Check api/"])

            js = p / "shards.json"
            js.write_text(
                json.dumps(["plain", {"name": "sec", "target": "Audit security"}]),
                encoding="utf-8",
            )
            specs2 = D.parse_shards([], str(js))
            self.assertEqual([(s.name, s.target) for s in specs2], [("plain", "plain"), ("sec", "Audit security")])

            # Placeholder replacement
            rendered = D.render_shard_brief("Index {{SHARD_INDEX}} Name {{SHARD_NAME}}: {{SHARD}}", specs2[1], 2)
            self.assertEqual(rendered, "Index 2/2 Name sec: Audit security")

            # Auto-append when no placeholder
            appended = D.render_shard_brief("Shared header", specs2[1], 2)
            self.assertIn("Shared header", appended)
            self.assertIn("Audit security", appended)

            # Only {{SHARD_INDEX}} / {{SHARD_NAME}} without {{SHARD}} must still append target
            only_meta = D.render_shard_brief("Part {{SHARD_INDEX}} ({{SHARD_NAME}})", specs2[1], 2)
            self.assertIn("Part 2/2 (sec)", only_meta)
            self.assertIn("Audit security", only_meta)
            self.assertIn("本分片专属目标", only_meta)

            # pytest node IDs & scoped Rust/C++ symbols must NOT be mis-split on `::`
            edge_specs = D.parse_shards(
                [
                    "tests/test_a.py::TestA::test_ok",
                    "test_a.py::test_ok",
                    "std::collections::HashMap",
                    "auth::Check tests/test_a.py::TestA::test_ok",
                ],
                None,
            )
            self.assertEqual(
                [(s.name, s.target) for s in edge_specs],
                [
                    ("tests/test_a.py::TestA::test_ok", "tests/test_a.py::TestA::test_ok"),
                    ("test_a.py::test_ok", "test_a.py::test_ok"),
                    ("std::collections::HashMap", "std::collections::HashMap"),
                    ("auth", "Check tests/test_a.py::TestA::test_ok"),
                ],
            )

    def test_extractors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            # Claude single JSON
            c1 = p / "c1.json"
            c1.write_text(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": "c-1", "result": "ok claude"}))
            self.assertEqual(D.extract_claude(c1), ("c-1", "ok claude", ""))

            # Claude error
            c2 = p / "c2.json"
            c2.write_text(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "session_id": "c-2", "errors": ["boom"]}))
            sid, txt, err = D.extract_claude(c2)
            self.assertEqual((sid, txt), ("c-2", ""))
            self.assertIn("boom", err)

            # Codex JSONL + last message
            x1 = p / "x1.jsonl"
            x1.write_text(json.dumps({"type": "thread.started", "thread_id": "th-9"}) + "\n")
            lm = p / "last.txt"
            lm.write_text("ok codex")
            self.assertEqual(D.extract_codex(x1, lm), ("th-9", "ok codex", ""))

            # Codex fallback to item.completed
            x2 = p / "x2.jsonl"
            x2.write_text(
                json.dumps({"type": "thread.started", "thread_id": "th-10"}) + "\n"
                + json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "from stream"}}) + "\n"
            )
            self.assertEqual(D.extract_codex(x2, p / "missing.txt"), ("th-10", "from stream", ""))

            # Codex transient `error` with valid result -> warning only, NOT fatal error
            x3 = p / "x3.jsonl"
            x3.write_text(
                json.dumps({"type": "thread.started", "thread_id": "th-11"}) + "\n"
                + json.dumps({"type": "error", "message": "Reconnecting 1/3..."}) + "\n"
                + json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "recovered ok"}}) + "\n"
            )
            self.assertEqual(
                D.extract_codex_details(x3, p / "missing.txt"),
                ("th-11", "recovered ok", "", ["Reconnecting 1/3..."]),
            )

            # Codex terminal `turn.failed` -> fatal error even if message exists
            x4 = p / "x4.jsonl"
            x4.write_text(
                json.dumps({"type": "thread.started", "thread_id": "th-12"}) + "\n"
                + json.dumps({"type": "turn.failed", "error": "quota exceeded"}) + "\n"
            )
            sid4, _, err4, _ = D.extract_codex_details(x4, lm)
            self.assertEqual(sid4, "th-12")
            self.assertIn("quota exceeded", err4)

            # Agy stream-json
            a1 = p / "a1.jsonl"
            a1.write_text(
                json.dumps({"event": "init", "conversation_id": "conv-7"}) + "\n"
                + json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "ok agy"}}) + "\n"
            )
            self.assertEqual(D.extract_agy(a1), ("conv-7", "ok agy", ""))

    def test_cli_validation_guardrails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            brief = p / "brief.md"
            brief.write_text("do work\n", encoding="utf-8")

            cases = [
                # Unsupported effort
                ["--executor", "agy", "--mode", "scout", "--effort", "ultra", "--repo", str(p), "--brief", str(brief)],
                # Negative timeout
                ["--executor", "claude", "--mode", "scout", "--timeout", "-1", "--repo", str(p), "--brief", str(brief)],
                # Zero max-concurrency
                ["--executor", "claude", "--mode", "scout", "--max-concurrency", "0", "--repo", str(p), "--brief", str(brief)],
                # Resume in review mode
                ["--executor", "claude", "--mode", "review", "--resume", "s1", "--repo", str(p), "--brief", str(brief)],
                # Resume with sharding
                ["--executor", "claude", "--mode", "write", "--resume", "s1", "--shard", "a", "--repo", str(p), "--brief", str(brief)],
                # Worktree in scout mode
                ["--executor", "claude", "--mode", "scout", "--worktree", "--repo", str(p), "--brief", str(brief)],
                # Worktree with resume
                ["--executor", "claude", "--mode", "write", "--worktree", "--resume", "s1", "--repo", str(p), "--brief", str(brief)],
                # Sharded write without worktree
                ["--executor", "claude", "--mode", "write", "--shard", "a", "--shard", "b", "--repo", str(p), "--brief", str(brief)],
                # Worktree on non-git repo
                ["--executor", "claude", "--mode", "write", "--worktree", "--repo", str(p), "--brief", str(brief)],
                # Negative max-stdout-chars
                ["--executor", "claude", "--mode", "scout", "--max-stdout-chars", "-1", "--repo", str(p), "--brief", str(brief)],
                # Nonexistent --add-dir
                ["--executor", "claude", "--mode", "scout", "--add-dir", str(p / "no-such-dir"), "--repo", str(p), "--brief", str(brief)],
                # File passed as --add-dir
                ["--executor", "claude", "--mode", "scout", "--add-dir", str(brief), "--repo", str(p), "--brief", str(brief)],
            ]
            for argv in cases:
                err_buf = io.StringIO()
                with contextlib.redirect_stderr(err_buf):
                    rc = D.main(argv)
                self.assertEqual(rc, 2, f"Expected exit 2 for {argv}, got {rc}, stderr={err_buf.getvalue()}")


class TestDispatchIntegration(unittest.TestCase):
    def test_timeout_kills_process_group_and_returns_124(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            # Fake claude that spawns a background child and sleeps 15s
            make_executable(
                bin_dir / "claude",
                "#!/usr/bin/env bash\nsleep 15 &\nsleep 15\n",
            )
            brief = root / "brief.md"
            brief.write_text("slow task", encoding="utf-8")
            out_dir = root / "out"

            out_buf, err_buf = io.StringIO(), io.StringIO()
            t0 = time.monotonic()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = D.main([
                    "--executor", "claude",
                    "--mode", "scout",
                    "--repo", str(root),
                    "--brief", str(brief),
                    "--timeout", "0.4",
                    "--out-dir", str(out_dir),
                ])
            elapsed = time.monotonic() - t0
            self.assertEqual(rc, 124)
            self.assertLess(elapsed, 6.0)
            self.assertIn("status: timeout", out_buf.getvalue())
            meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["timed_out"])
            self.assertEqual(meta["returncode"], 124)

    def test_sharded_concurrent_review_and_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            # Fake agy CLI parsing `-p <prompt>` and returning stream-json with 0.25s delay
            make_executable(
                bin_dir / "agy",
                """#!/usr/bin/env python3
import json, os, sys, time
prompt = sys.argv[sys.argv.index("-p") + 1]
time.sleep(0.25)
depth = os.environ.get("AGENT_DELEGATE_DEPTH", "")
print(json.dumps({"event": "init", "conversation_id": f"conv-{os.getpid()}"}))
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": f"DEPTH={depth} | {prompt.splitlines()[-1]}"}}))
""",
            )
            brief = root / "review.md"
            brief.write_text("Review angle: {{SHARD}}\n", encoding="utf-8")
            out_dir = root / "out"

            out_buf, err_buf = io.StringIO(), io.StringIO()
            t0 = time.monotonic()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = D.main([
                    "--executor", "agy",
                    "--mode", "review",
                    "--repo", str(root),
                    "--brief", str(brief),
                    "--shard", "contract::Check contract",
                    "--shard", "security::Check security",
                    "--shard", "edges::Check edge cases",
                    "--max-concurrency", "3",
                    "--timeout", "10",
                    "--out-dir", str(out_dir),
                ])
            elapsed = time.monotonic() - t0
            self.assertEqual(rc, 0, err_buf.getvalue())
            # 3 x 0.25s running concurrently should finish well under 0.7s
            self.assertLess(elapsed, 1.5)
            stdout = out_buf.getvalue()
            self.assertIn("shards: 3 (ok=3, failed=0, timeout=0)", stdout)
            self.assertIn("Check contract", stdout)
            self.assertIn("Check security", stdout)
            self.assertIn("Check edge cases", stdout)
            self.assertIn("DEPTH=1", stdout)

            summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["total"], 3)
            self.assertEqual(summary["succeeded"], 3)
            self.assertTrue((out_dir / "summary.md").is_file())

    def test_sharded_partial_timeout_exit_124_and_failure_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_executable(
                bin_dir / "claude",
                """#!/usr/bin/env python3
import json, sys, time
prompt = sys.stdin.read()
if "SLOW" in prompt:
    time.sleep(10)
elif "FAIL" in prompt:
    print(json.dumps({"type": "result", "subtype": "error", "is_error": True, "errors": ["bad"]}))
    sys.exit(1)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": "s-ok", "result": "ok"}))
""",
            )
            brief = root / "b.md"
            brief.write_text("Task: {{SHARD}}", encoding="utf-8")

            # Case 1: Only failure is timeout -> exit 124
            out1 = root / "out1"
            with prepend_path(bin_dir), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc1 = D.main([
                    "--executor", "claude", "--mode", "scout", "--repo", str(root),
                    "--brief", str(brief), "--shard", "fast::OK", "--shard", "slow::SLOW",
                    "--timeout", "0.4", "--out-dir", str(out1),
                ])
            self.assertEqual(rc1, 124)
            s1 = json.loads((out1 / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual((s1["succeeded"], s1["timed_out"], s1["failed"]), (1, 1, 0))

            # Case 2: Non-timeout failure -> exit 1
            out2 = root / "out2"
            with prepend_path(bin_dir), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc2 = D.main([
                    "--executor", "claude", "--mode", "scout", "--repo", str(root),
                    "--brief", str(brief), "--shard", "fast::OK", "--shard", "err::FAIL",
                    "--timeout", "5", "--out-dir", str(out2),
                ])
            self.assertEqual(rc2, 1)
            s2 = json.loads((out2 / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual((s2["succeeded"], s2["failed"]), (1, 1))

    def test_worktree_single_and_sharded_parallel_writes_keep_main_repo_clean(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            init_git_repo(repo)
            bin_dir = root / "bin"
            bin_dir.mkdir()

            # Fake claude that creates a file named after the shard target in its CWD
            make_executable(
                bin_dir / "claude",
                """#!/usr/bin/env python3
import json, os, pathlib, sys
prompt = sys.stdin.read()
assert "[Runtime Isolation - Git Worktree]" in prompt
target = "single.txt"
for line in prompt.splitlines():
    if line.startswith("CREATE:"):
        target = line.split(":", 1)[1].strip()
pathlib.Path(target).write_text(f"written in {os.getcwd()}\\n", encoding="utf-8")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": f"sid-{target}", "result": f"created {target}"}))
""",
            )

            # 1) Sharded parallel worktree writes on subdirectory `repo/sub`
            brief = root / "wp.md"
            brief.write_text("CREATE:{{SHARD}}\n", encoding="utf-8")
            out_dir = root / "out-sharded"

            out_buf, err_buf = io.StringIO(), io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = D.main([
                    "--executor", "claude",
                    "--mode", "write",
                    "--worktree",
                    "--repo", str(repo / "sub"),
                    "--brief", str(brief),
                    "--shard", "wp1::a.txt",
                    "--shard", "wp2::b.txt",
                    "--max-concurrency", "2",
                    "--out-dir", str(out_dir),
                ])
            self.assertEqual(rc, 0, err_buf.getvalue())

            # Main repo must remain completely untouched
            main_status = D.run_git(repo, "status", "--short")
            self.assertEqual(main_status, "")

            summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["succeeded"], 2)
            wt1 = Path(summary["shards"][0]["worktree_path"])
            wt2 = Path(summary["shards"][1]["worktree_path"])
            br1 = summary["shards"][0]["worktree_branch"]
            br2 = summary["shards"][1]["worktree_branch"]
            self.assertNotEqual(wt1, wt2)
            self.assertNotEqual(br1, br2)

            # Each worktree has ONLY its own isolated file under `sub/`
            self.assertTrue((wt1 / "sub" / "a.txt").is_file())
            self.assertFalse((wt1 / "sub" / "b.txt").exists())
            self.assertTrue((wt2 / "sub" / "b.txt").is_file())
            self.assertFalse((wt2 / "sub" / "a.txt").exists())

            # Verify worktrees persist for Land-Before-Cleanup and can be cleanly removed afterwards
            for wt, br in ((wt1, br1), (wt2, br2)):
                D.run_git(repo, "worktree", "remove", "--force", str(wt))
                D.run_git(repo, "branch", "-D", br)

            # 2) Single --worktree mode
            single_out = root / "out-single"
            single_brief = root / "single.md"
            single_brief.write_text("CREATE:only.txt\n", encoding="utf-8")
            out_buf2, err_buf2 = io.StringIO(), io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf2), contextlib.redirect_stderr(err_buf2):
                rc2 = D.main([
                    "--executor", "claude",
                    "--mode", "write",
                    "--worktree",
                    "--repo", str(repo),
                    "--brief", str(single_brief),
                    "--out-dir", str(single_out),
                ])
            self.assertEqual(rc2, 0, err_buf2.getvalue())
            self.assertIn("worktree_path:", out_buf2.getvalue())
            meta = json.loads((single_out / "meta.json").read_text(encoding="utf-8"))
            wt_single = Path(meta["worktree_path"])
            self.assertTrue((wt_single / "only.txt").is_file())
            self.assertEqual(D.run_git(repo, "status", "--short"), "")
            D.run_git(repo, "worktree", "remove", "--force", str(wt_single))
            D.run_git(repo, "branch", "-D", meta["worktree_branch"])

    def test_sharded_worktree_setup_rollback_on_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            init_git_repo(repo)
            brief = root / "wp.md"
            brief.write_text("Task: {{SHARD}}\n", encoding="utf-8")
            wt_dir = root / "wts"
            # Pre-populate the second shard's target worktree dir to trigger setup failure after shard 1 succeeds
            conflict_dir = wt_dir / "shard-02-wp2"
            conflict_dir.mkdir(parents=True)
            (conflict_dir / "blocker.txt").write_text("occupied", encoding="utf-8")

            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = D.main([
                    "--executor", "claude",
                    "--mode", "write",
                    "--worktree",
                    "--worktree-dir", str(wt_dir),
                    "--repo", str(repo),
                    "--brief", str(brief),
                    "--shard", "wp1::a",
                    "--shard", "wp2::b",
                    "--out-dir", str(root / "out"),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("已存在且非空", err_buf.getvalue())
            # Verify shard-01 worktree and its delegate/* branch were rolled back cleanly
            self.assertFalse((wt_dir / "shard-01-wp1").exists())
            branches = D.run_git(repo, "branch", "--list", "delegate/*")
            self.assertEqual(branches, "")

    def test_sharded_worktree_rollback_when_target_is_regular_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            init_git_repo(repo)
            brief = root / "wp.md"
            brief.write_text("Task: {{SHARD}}\n", encoding="utf-8")
            wt_dir = root / "wts"
            wt_dir.mkdir(parents=True)
            # Pre-create a regular file at shard-02's target worktree path
            (wt_dir / "shard-02-wp2").write_text("not a dir", encoding="utf-8")

            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = D.main([
                    "--executor", "claude",
                    "--mode", "write",
                    "--worktree",
                    "--worktree-dir", str(wt_dir),
                    "--repo", str(repo),
                    "--brief", str(brief),
                    "--shard", "wp1::a",
                    "--shard", "wp2::b",
                    "--out-dir", str(root / "out"),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("不是目录", err_buf.getvalue())
            self.assertFalse((wt_dir / "shard-01-wp1").exists())
            self.assertEqual(D.run_git(repo, "branch", "--list", "delegate/*"), "")

    def test_stdout_truncation_and_summary_only_keep_full_summary_md(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_executable(
                bin_dir / "claude",
                """#!/usr/bin/env python3
import json, sys
prompt = sys.stdin.read().strip()
payload = "HEAD-" + ("X" * 300) + "-TAIL-" + prompt.splitlines()[-1]
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": "s1", "result": payload}))
""",
            )
            brief = root / "b.md"
            brief.write_text("Focus: {{SHARD}}\n", encoding="utf-8")

            # 1) Truncated stdout via --max-stdout-chars 60, full text in summary.md
            out1 = root / "out1"
            buf1 = io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(buf1), contextlib.redirect_stderr(io.StringIO()):
                rc1 = D.main([
                    "--executor", "claude", "--mode", "scout", "--repo", str(root),
                    "--brief", str(brief), "--shard", "s1::alpha", "--shard", "s2::beta",
                    "--max-stdout-chars", "60", "--out-dir", str(out1),
                ])
            self.assertEqual(rc1, 0)
            stdout1 = buf1.getvalue()
            self.assertIn("已截断至 60 字符", stdout1)
            self.assertIn("result.txt", stdout1)
            self.assertNotIn("-TAIL-Focus: alpha", stdout1)
            summary_md = (out1 / "summary.md").read_text(encoding="utf-8")
            self.assertIn("-TAIL-Focus: alpha", summary_md)
            self.assertIn("-TAIL-Focus: beta", summary_md)

            # 2) --summary-only omits shard body in stdout, still writes full summary.md
            out2 = root / "out2"
            buf2 = io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(io.StringIO()):
                rc2 = D.main([
                    "--executor", "claude", "--mode", "scout", "--repo", str(root),
                    "--brief", str(brief), "--shard", "s1::alpha", "--summary-only",
                    "--out-dir", str(out2),
                ])
            self.assertEqual(rc2, 0)
            stdout2 = buf2.getvalue()
            self.assertIn("| Shard | Status |", stdout2)
            self.assertNotIn("--- SHARD RESULTS ---", stdout2)
            self.assertIn("-TAIL-Focus: alpha", (out2 / "summary.md").read_text(encoding="utf-8"))

    def test_codex_transient_error_succeeds_and_single_mode_warns_literal_shard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_executable(
                bin_dir / "codex",
                """#!/usr/bin/env python3
import json, pathlib, sys
_ = sys.stdin.read()
out_path = pathlib.Path(sys.argv[sys.argv.index("-o") + 1])
out_path.write_text("codex final ok\\n", encoding="utf-8")
print(json.dumps({"type": "thread.started", "thread_id": "th-ok"}))
print(json.dumps({"type": "error", "message": "transient reconnect notice"}))
""",
            )
            brief = root / "single.md"
            brief.write_text("Forgot shard flag: {{SHARD}}\n", encoding="utf-8")
            out_dir = root / "out"

            out_buf, err_buf = io.StringIO(), io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = D.main([
                    "--executor", "codex", "--mode", "scout", "--repo", str(root),
                    "--brief", str(brief), "--out-dir", str(out_dir),
                ])
            self.assertEqual(rc, 0, err_buf.getvalue())
            self.assertIn("status: ok", out_buf.getvalue())
            self.assertIn("codex final ok", out_buf.getvalue())
            self.assertIn("残留字面 {{SHARD}}", err_buf.getvalue())
            self.assertIn("transient reconnect notice", err_buf.getvalue())
            meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["ok"])
            self.assertEqual(meta["warnings"], ["transient reconnect notice"])

    def test_sharded_thread_exception_fallback_preserves_worktree_info(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            init_git_repo(repo)
            brief = root / "wp.md"
            brief.write_text("Work on {{SHARD}}\n", encoding="utf-8")
            out_dir = root / "out"

            orig_execute = D.execute_single

            def flaky_execute(**kwargs):
                shard = kwargs["shard"]
                if shard and shard.name == "wp2":
                    raise RuntimeError("unexpected worker boom")
                wt = kwargs["worktree"]
                out = kwargs["out_dir"]
                out.mkdir(parents=True, exist_ok=True)
                (out / "result.txt").write_text("wp1 ok\n", encoding="utf-8")
                return D.RunResult(
                    shard_id=shard.shard_id,
                    name=shard.name,
                    target=shard.target,
                    executor=kwargs["executor"],
                    model=kwargs["model"],
                    effort=kwargs["effort"],
                    mode=kwargs["mode"],
                    repo=str(kwargs["work_repo"]),
                    brief=str(kwargs["brief_source"]),
                    resume="",
                    session_id="s-wp1",
                    returncode=0,
                    ok=True,
                    timed_out=False,
                    status="ok",
                    duration_sec=0.05,
                    error="",
                    text="wp1 ok",
                    output_dir=str(out),
                    raw_log=str(out / "raw.jsonl"),
                    stderr_log=str(out / "stderr.log"),
                    result_file=str(out / "result.txt"),
                    worktree_path=str(wt.worktree_path),
                    worktree_branch=wt.branch,
                    worktree_base_commit=wt.base_commit,
                )

            out_buf, err_buf = io.StringIO(), io.StringIO()
            D.execute_single = flaky_execute
            try:
                with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    rc = D.main([
                        "--executor", "claude", "--mode", "write", "--worktree",
                        "--repo", str(repo), "--brief", str(brief),
                        "--shard", "wp1::part1", "--shard", "wp2::part2",
                        "--out-dir", str(out_dir),
                    ])
            finally:
                D.execute_single = orig_execute

            self.assertEqual(rc, 1)
            summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual((summary["succeeded"], summary["failed"]), (1, 1))
            failed_shard = summary["shards"][1]
            self.assertEqual(failed_shard["status"], "failed")
            self.assertIn("RuntimeError: unexpected worker boom", failed_shard["error"])
            self.assertTrue(failed_shard["worktree_path"])
            self.assertTrue(failed_shard["worktree_branch"])
            self.assertIn(failed_shard["worktree_path"], out_buf.getvalue())
            self.assertTrue((out_dir / "summary.md").is_file())

            # Cleanup both worktrees cleanly
            for s in summary["shards"]:
                D.run_git(repo, "worktree", "remove", "--force", s["worktree_path"])
                D.run_git(repo, "branch", "-D", s["worktree_branch"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
