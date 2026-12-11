#!/usr/bin/env python3
"""Zero-dependency unit & integration tests for git_review.py and both review wrappers."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


SKILLS_ROOT = Path(__file__).resolve().parents[2]
GIT_REVIEW_PATH = SKILLS_ROOT / "agent-delegate" / "scripts" / "git_review.py"
CLAUDE_REVIEW_PATH = SKILLS_ROOT / "claude-code-review" / "scripts" / "review.py"
AGY_REVIEW_PATH = SKILLS_ROOT / "antigravity-review" / "scripts" / "review.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


GR = load_module("test_git_review_mod", GIT_REVIEW_PATH)
CLAUDE_REVIEW = load_module("test_claude_review_mod", CLAUDE_REVIEW_PATH)
AGY_REVIEW = load_module("test_agy_review_mod", AGY_REVIEW_PATH)


def make_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def git_run(cwd: Path, *args: str) -> str:
    env = GR.clean_git_env()
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc.stdout.strip()


def init_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    git_run(repo, "init", "-q", "-b", "main")
    git_run(repo, "config", "user.email", "test@example.com")
    git_run(repo, "config", "user.name", "Test User")
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    git_run(repo, "add", ".")
    git_run(repo, "commit", "-q", "-m", "root commit")
    return git_run(repo, "rev-parse", "HEAD")


@contextlib.contextmanager
def prepend_path(bin_dir: Path):
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_path}"
    try:
        yield
    finally:
        os.environ["PATH"] = old_path


def extract_review_dir(stdout: str) -> Path:
    m = re.search(r"本次审查目录：(.+)", stdout)
    assert m, f"Missing review dir in stdout:\n{stdout}"
    return Path(m.group(1).strip())


class TestGitReview(unittest.TestCase):
    def setUp(self) -> None:
        self._cleanup_dirs: list[Path] = []

    def tearDown(self) -> None:
        for d in self._cleanup_dirs:
            shutil.rmtree(d, ignore_errors=True)

    def test_empty_diff_short_circuits_without_invoking_cli(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            init_repo(repo)
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = CLAUDE_REVIEW.main(["--repo", str(repo)])
            self.assertEqual(rc, 0, err_buf.getvalue())
            stdout = out_buf.getvalue()
            self._cleanup_dirs.append(extract_review_dir(stdout))
            self.assertIn("目标差异为空", stdout)

    def test_claude_wrapper_staged_unstaged_untracked_and_git_env_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            init_repo(repo)
            # Create staged, unstaged, and untracked changes
            (repo / "app.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf-8")
            git_run(repo, "add", "app.py")
            (repo / "app.py").write_text("def add(a, b):\n    return a + b + 2\n", encoding="utf-8")
            (repo / "new_file.py").write_text("x = 42\n", encoding="utf-8")

            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_executable(
                bin_dir / "claude",
                """#!/usr/bin/env python3
import json, sys
prompt = sys.stdin.read()
model = sys.argv[sys.argv.index("--model") + 1]
effort = sys.argv[sys.argv.index("--effort") + 1]
assert "staged.diff" in prompt and "unstaged.diff" in prompt and "untracked.jsonl" in prompt
assert "重点查边界" in prompt
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": "c-rev", "result": f"No findings. ({model}/{effort})"}))
""",
            )

            out_buf, err_buf = io.StringIO(), io.StringIO()
            old_git_dir = os.environ.get("GIT_DIR")
            os.environ["GIT_DIR"] = "/nonexistent/bogus.git"
            try:
                with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    rc = CLAUDE_REVIEW.main([
                        "--repo", str(repo),
                        "--instructions", "重点查边界",
                    ])
            finally:
                if old_git_dir is None:
                    os.environ.pop("GIT_DIR", None)
                else:
                    os.environ["GIT_DIR"] = old_git_dir

            self.assertEqual(rc, 0, err_buf.getvalue())
            stdout = out_buf.getvalue()
            rev_dir = extract_review_dir(stdout)
            self._cleanup_dirs.append(rev_dir)
            self.assertIn("No findings. (claude-opus-5-5/xhigh)", stdout)
            self.assertTrue((rev_dir / "diffs" / "staged.diff").stat().st_size > 0)
            self.assertTrue((rev_dir / "diffs" / "unstaged.diff").stat().st_size > 0)
            untracked = (rev_dir / "diffs" / "untracked.jsonl").read_text(encoding="utf-8")
            self.assertIn('"new_file.py"', untracked)
            self.assertTrue((rev_dir / "raw.jsonl").is_file())
            self.assertTrue((rev_dir / "result.txt").is_file())

    def test_base_prefers_ahead_upstream_and_commit_cleans_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            origin = root / "origin.git"
            git_run(root, "init", "-q", "--bare", "-b", "main", str(origin))

            work = root / "work"
            root_sha = init_repo(work)
            git_run(work, "remote", "add", "origin", str(origin))
            git_run(work, "push", "-q", "-u", "origin", "main")

            # Push a newer commit to origin/main from a second clone so origin/main is ahead of local main
            other = root / "other"
            git_run(root, "clone", "-q", str(origin), str(other))
            git_run(other, "config", "user.email", "test@example.com")
            git_run(other, "config", "user.name", "Test User")
            (other / "upstream.txt").write_text("from upstream\n", encoding="utf-8")
            git_run(other, "add", ".")
            git_run(other, "commit", "-q", "-m", "upstream advance")
            git_run(other, "push", "-q", "origin", "main")

            # Fetch in work (origin/main advances, local main stays behind) and create feature branch
            git_run(work, "fetch", "-q", "origin")
            git_run(work, "checkout", "-q", "-b", "feat", "origin/main")
            (work / "feat.py").write_text("feat = True\n", encoding="utf-8")
            git_run(work, "add", ".")
            git_run(work, "commit", "-q", "-m", "feature commit")
            feat_sha = git_run(work, "rev-parse", "HEAD")

            ref, _, _ = GR.resolve_base(work, "main")
            self.assertEqual(ref, "main@{upstream}")

            # Verify --commit on normal commit & root commit via agy wrapper
            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_executable(
                bin_dir / "agy",
                """#!/usr/bin/env python3
import json, os, pathlib, sys
prompt = sys.argv[sys.argv.index("-p") + 1]
model = sys.argv[sys.argv.index("--model") + 1]
effort = sys.argv[sys.argv.index("--effort") + 1]
assert pathlib.Path("app.py").is_file()
print(json.dumps({"event": "init", "conversation_id": "conv-1"}))
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": f"AGY OK {model}/{effort} cwd={os.getcwd()}"}}))
""",
            )

            for target_sha in (feat_sha, root_sha):
                out_buf, err_buf = io.StringIO(), io.StringIO()
                with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    rc = AGY_REVIEW.main(["--repo", str(work), "--commit", target_sha])
                self.assertEqual(rc, 0, err_buf.getvalue())
                stdout = out_buf.getvalue()
                rev_dir = extract_review_dir(stdout)
                self._cleanup_dirs.append(rev_dir)
                self.assertIn("AGY OK gemini-4-neon/high", stdout)
                self.assertTrue((rev_dir / "diffs" / "commit.diff").stat().st_size > 0)
                # Temporary detached checkout directory must be cleaned up
                self.assertEqual(list(rev_dir.glob("checkout-*")), [])

    def test_wrappers_support_timeout_and_sharded_multi_angle_review(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"
            init_repo(repo)
            (repo / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_executable(
                bin_dir / "agy",
                """#!/usr/bin/env python3
import json, sys, time
prompt = sys.argv[sys.argv.index("-p") + 1]
if "TIMEOUT_ME" in prompt:
    time.sleep(10)
model = sys.argv[sys.argv.index("--model") + 1]
effort = sys.argv[sys.argv.index("--effort") + 1]
angle_line = [l for l in prompt.splitlines() if "ANGLE_" in l][-1]
print(json.dumps({"event": "init", "conversation_id": "c-shard"}))
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": f"{model}/{effort}: {angle_line}"}}))
""",
            )

            # 1) Sharded multi-angle review via antigravity-review wrapper
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = AGY_REVIEW.main([
                    "--repo", str(repo),
                    "--model", "gemini-4-carbon",
                    "--effort", "medium",
                    "--timeout", "10",
                    "--shard", "sec::ANGLE_SECURITY",
                    "--shard", "edge::ANGLE_EDGES",
                ])
            self.assertEqual(rc, 0, err_buf.getvalue())
            stdout = out_buf.getvalue()
            rev_dir = extract_review_dir(stdout)
            self._cleanup_dirs.append(rev_dir)
            self.assertIn("shards: 2 (ok=2, failed=0, timeout=0)", stdout)
            self.assertIn("gemini-4-carbon/medium: ANGLE_SECURITY", stdout)
            self.assertIn("gemini-4-carbon/medium: ANGLE_EDGES", stdout)
            self.assertTrue((rev_dir / "summary.json").is_file())
            self.assertTrue((rev_dir / "summary.md").is_file())

            # 2) Timeout pass-through returns 124
            out_buf2, err_buf2 = io.StringIO(), io.StringIO()
            with prepend_path(bin_dir), contextlib.redirect_stdout(out_buf2), contextlib.redirect_stderr(err_buf2):
                rc2 = AGY_REVIEW.main([
                    "--repo", str(repo),
                    "--instructions", "TIMEOUT_ME",
                    "--timeout", "0.4",
                ])
            self.assertEqual(rc2, 124)
            self._cleanup_dirs.append(extract_review_dir(out_buf2.getvalue()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
