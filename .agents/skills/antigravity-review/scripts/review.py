#!/usr/bin/env python3
"""Prepare a Git target, run a read-only agy review via agent-delegate/scripts/git_review.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


def _load_git_review():
    shared = Path(__file__).resolve().parents[2] / "agent-delegate" / "scripts" / "git_review.py"
    spec = importlib.util.spec_from_file_location("agent_delegate_git_review", shared)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载公共审查模块: {shared}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_delegate_git_review"] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    git_review = _load_git_review()
    return git_review.run_cli(
        executor="agy",
        label="Antigravity",
        dir_prefix="antigravity-review-",
        description="Prepare a Git target, run a read-only agy review and retain the raw output.",
        default_model="gemini-4-neon",
        default_effort="high",
        effort_choices=("low", "medium", "high", "xhigh", "max"),
        argv=argv,
    )


if __name__ == "__main__":
    sys.exit(main())
