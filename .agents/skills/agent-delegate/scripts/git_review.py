#!/usr/bin/env python3
"""Shared Git diff preparation and read-only review runner backed by dispatch.py.

Used by thin review skill entrypoints (claude-code-review, antigravity-review, etc.)
to eliminate duplicated Git preparation, base/commit resolution, detached checkout,
and CLI invocation logic while retaining raw logs and full CLI compatibility.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Sequence


DIFF_FLAGS = ("--no-ext-diff", "--no-textconv", "--no-color", "--submodule=short")

GIT_ENV_STRIP = (
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _load_dispatch():
    dispatch_path = Path(__file__).resolve().parent / "dispatch.py"
    spec = importlib.util.spec_from_file_location("agent_delegate_dispatch", dispatch_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载调度模块: {dispatch_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_delegate_dispatch"] = module
    spec.loader.exec_module(module)
    return module


def clean_git_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in GIT_ENV_STRIP:
        env.pop(name, None)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def git(repo: str | Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), *args],
        env=clean_git_env(),
        check=True,
        stdout=subprocess.PIPE,
    ).stdout


def revision(repo: str | Path, ref: str) -> str | None:
    result = subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "-C",
            str(repo),
            "rev-parse",
            "--verify",
            "--quiet",
            "--end-of-options",
            f"{ref}^{{commit}}",
        ],
        env=clean_git_env(),
        stdout=subprocess.PIPE,
    )
    if result.returncode == 1:
        return None
    result.check_returncode()
    return result.stdout.decode().strip()


def resolve_base(repo: str | Path, name: str) -> tuple[str, str, str]:
    local = revision(repo, name)
    branch = name.removeprefix("refs/heads/")
    upstream_ref = f"{branch}@{{upstream}}"
    upstream = revision(repo, upstream_ref)
    if not (local or upstream):
        raise ValueError(f"无法解析基线分支及其上游：{name}")
    comparison_ref, comparison = (name, local) if local else (upstream_ref, upstream)
    assert comparison is not None
    if local and upstream and local != upstream:
        ancestry = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(repo), "merge-base", "--is-ancestor", local, upstream],
            env=clean_git_env(),
        )
        if ancestry.returncode == 0:
            comparison_ref, comparison = upstream_ref, upstream
        elif ancestry.returncode != 1:
            ancestry.check_returncode()
    merge_base = git(repo, "merge-base", "HEAD", comparison).decode().strip()
    return comparison_ref, comparison, merge_base


def write_patch(repo: str | Path, destination: Path, *args: str) -> None:
    with destination.open("wb") as output:
        subprocess.run(
            ["git", "--no-optional-locks", "-C", str(repo), *args],
            env=clean_git_env(),
            stdout=output,
            check=True,
        )


def write_paths(repo: str | Path, destination: Path, *ls_options: str) -> None:
    files = git(repo, "ls-files", "-z", *ls_options).split(b"\0")
    with destination.open("w", encoding="utf-8", errors="backslashreplace") as manifest:
        for path in files:
            if path:
                print(json.dumps(os.fsdecode(path), ensure_ascii=False), file=manifest)


def prepare(
    *,
    repo: Path,
    evidence: Path,
    scratch: Path,
    base: str | None = None,
    commit: str | None = None,
) -> tuple[Path, str]:
    if commit:
        sha = revision(repo, commit)
        if not sha:
            raise ValueError(f"无法解析指定提交：{commit}")
        parents = git(repo, "rev-list", "--parents", "-n", "1", sha).split()
        if len(parents) > 1:
            parent = parents[1].decode()
            diff_args = ("diff", *DIFF_FLAGS, parent, sha, "--")
        else:
            parent = "空树"
            diff_args = ("diff-tree", "--root", "-r", "-p", "--no-commit-id", *DIFF_FLAGS, sha, "--")
        write_patch(repo, evidence / "commit.diff", *diff_args)
        tree = scratch / "tree"
        git(repo, "clone", "-q", "--shared", "--no-checkout", "--", str(repo), str(tree))
        git(tree, "-c", "core.hooksPath=/dev/null", "checkout", "-q", "--detach", sha)
        return tree, f"仅审查提交 {sha} 相对 {parent} 的差异。"

    if base:
        ref, tip, merge_base = resolve_base(repo, base)
        write_patch(repo, evidence / "base.diff", "diff", *DIFF_FLAGS, merge_base, "--")
        return repo, f"比较基线为 {ref} ({tip})。审查从合并基点 {merge_base} 到当前工作树的改动。"

    write_patch(repo, evidence / "staged.diff", "diff", "--cached", *DIFF_FLAGS, "--")
    write_patch(repo, evidence / "unstaged.diff", "diff", *DIFF_FLAGS, "--")
    write_paths(repo, evidence / "untracked.jsonl", "--others", "--exclude-standard")
    return repo, "仅审查暂存、未暂存改动及未忽略的新文件。两份补丁分别记录索引与工作树的改动。"


def build_review_prompt(
    *,
    target: str,
    tree: Path,
    materials: list[Path],
    instructions: str | None,
    sharded: bool,
) -> str:
    non_empty = [str(p) for p in materials if p.stat().st_size]
    lines = [
        "请只读独立审查以下 Git 改动并返回审查结果（严禁修改任何文件，严禁嵌套调用其他外部 CLI）。",
        f"目标：{target}",
        f"源码目录：{tree}",
        "差异材料：",
        *non_empty,
        "",
        "审查要求：",
        "- 通读全部差异，结合源码目录中的真实实现、调用点与测试核查本次引入的具体缺陷。",
        "- 如有 untracked.jsonl，逐行按 JSON 字符串解码并读取源码目录下的对应新文件。",
        "- 按 P0 至 P3 严重度报告确凿缺陷，给出仓库相对路径、对应差异行号、触发条件及影响。",
        "- 审查完整且没有确凿问题时返回 `No findings.`；未能完成时说明原因和未覆盖范围。",
    ]
    if instructions:
        lines.append(f"\n用户关注点：{instructions}")
    if sharded:
        lines.extend(
            [
                "",
                "## 本分片专项审查视角（Shard {{SHARD_INDEX}}: {{SHARD_NAME}}）",
                "{{SHARD}}",
            ]
        )
    return "\n".join(lines) + "\n"


def build_parser(
    *,
    description: str,
    label: str,
    default_model: str,
    default_effort: str,
    effort_choices: Sequence[str],
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--repo", default=".", help="目标仓库或其子目录")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--base", help="比较基线分支")
    target.add_argument("--commit", help="审查指定提交")
    parser.add_argument("--instructions", help="附加审查范围、关注点或报告语言")
    parser.add_argument(
        "--model",
        default=default_model,
        help=f"{label} 模型 ID 或别名（默认 %(default)s）",
    )
    parser.add_argument(
        "--effort",
        choices=tuple(effort_choices),
        default=default_effort,
        help=f"{label} 思考强度（默认 %(default)s）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="单次审查超时熔断秒数（0 表示不限，超时退出码 124）",
    )
    parser.add_argument(
        "--shard",
        action="append",
        default=[],
        help="可选大 Diff 多视角并发分片（可重复，支持 '视角名::说明' 语法）",
    )
    parser.add_argument("--shards-file", help="可选分片清单文件（逐行文本或 JSON 数组）")
    parser.add_argument("--max-concurrency", type=int, default=4, help="分片模式最大并发数（默认 4）")
    parser.add_argument(
        "--max-stdout-chars",
        type=int,
        default=None,
        help="分片模式 stdout 每分片最大输出字符数（默认沿用 dispatch.py 2500，0 不截断）",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="分片模式 stdout 仅打印汇总总表（完整内容见 summary.md 与各分片 result.txt）",
    )
    return parser


def run_review(
    args: argparse.Namespace,
    *,
    executor: str,
    label: str,
    dir_prefix: str,
    dispatch_module=None,
) -> int:
    repo = Path(os.fsdecode(git(args.repo, "rev-parse", "--show-toplevel")).removesuffix("\n"))
    output = Path(tempfile.mkdtemp(prefix=dir_prefix))
    print(f"本次审查目录：{output}", flush=True)
    evidence = output / "diffs"
    evidence.mkdir()

    sharded = bool(args.shard or args.shards_file)

    with tempfile.TemporaryDirectory(dir=output, prefix="checkout-") as temp:
        tree, target = prepare(
            repo=repo,
            evidence=evidence,
            scratch=Path(temp),
            base=args.base,
            commit=args.commit,
        )
        print(target, flush=True)
        materials = sorted(evidence.iterdir())
        if not any(path.stat().st_size for path in materials):
            print("目标差异为空，无需启动审查。", flush=True)
            return 0
        print(f"{label} 模型：{args.model}，思考强度：{args.effort}", flush=True)

        brief_text = build_review_prompt(
            target=target,
            tree=tree,
            materials=materials,
            instructions=args.instructions,
            sharded=sharded,
        )
        brief_path = output / "brief.md"
        brief_path.write_text(brief_text, encoding="utf-8")

        dispatch_argv = [
            "--executor",
            executor,
            "--mode",
            "review",
            "--model",
            args.model,
            "--effort",
            args.effort,
            "--repo",
            str(tree),
            "--add-dir",
            str(evidence),
            "--brief",
            str(brief_path),
            "--out-dir",
            str(output),
            "--timeout",
            str(args.timeout),
        ]
        if sharded:
            dispatch_argv.extend(["--max-concurrency", str(args.max_concurrency)])
            if args.max_stdout_chars is not None:
                dispatch_argv.extend(["--max-stdout-chars", str(args.max_stdout_chars)])
            if args.summary_only:
                dispatch_argv.append("--summary-only")
            if args.shards_file:
                dispatch_argv.extend(["--shards-file", args.shards_file])
            for shard in args.shard:
                dispatch_argv.extend(["--shard", shard])

        mod = dispatch_module if dispatch_module is not None else _load_dispatch()
        return mod.main(dispatch_argv)


def run_cli(
    *,
    executor: str,
    label: str,
    dir_prefix: str,
    description: str,
    default_model: str,
    default_effort: str,
    effort_choices: Sequence[str] = ("low", "medium", "high", "xhigh", "max"),
    argv: list[str] | None = None,
    dispatch_module=None,
) -> int:
    parser = build_parser(
        description=description,
        label=label,
        default_model=default_model,
        default_effort=default_effort,
        effort_choices=effort_choices,
    )
    args = parser.parse_args(argv)
    for name in GIT_ENV_STRIP:
        os.environ.pop(name, None)
    try:
        return run_review(
            args,
            executor=executor,
            label=label,
            dir_prefix=dir_prefix,
            dispatch_module=dispatch_module,
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"{label} 审查未完成：{error}", file=sys.stderr)
        return 1
