"""Read-only Git repository inspection tools (`git.status`, `git.diff`, `git.log`)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import fence_untrusted_content, resolve_safe_workspace_path
from nova.tools.registry import ToolDefinition, ToolExecutionContext


class GitPathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", max_length=512)


class GitDiffInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", max_length=512)
    staged: bool = False


class GitLogInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", max_length=512)
    limit: int = Field(default=10, ge=1, le=30)


class GitCommandOutput(BaseModel):
    repo_path: str
    command: str
    output: str


def _resolve_repo_dir(raw_path: str, ctx: ToolExecutionContext) -> Path:
    resolved = resolve_safe_workspace_path(raw_path, ctx.approved_roots, allow_nonexistent_leaf=False)
    return resolved if resolved.is_dir() else resolved.parent


def _run_git(repo_dir: Path, args: list[str], timeout_sec: float = 8.0) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_sec,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"git exited with code {proc.returncode}")
    return proc.stdout


def git_status_handler(args: GitPathInput, ctx: ToolExecutionContext) -> GitCommandOutput:
    repo_dir = _resolve_repo_dir(args.path, ctx)
    out = _run_git(repo_dir, ["status", "--short", "--branch"])
    return GitCommandOutput(
        repo_path=str(repo_dir),
        command="git status --short --branch",
        output=fence_untrusted_content("git.status", out.strip() or "(clean)"),
    )


def git_diff_handler(args: GitDiffInput, ctx: ToolExecutionContext) -> GitCommandOutput:
    repo_dir = _resolve_repo_dir(args.path, ctx)
    diff_args = ["diff", "--cached" if args.staged else "--no-ext-diff", "--stat"]
    if args.staged:
        stat_out = _run_git(repo_dir, ["diff", "--cached", "--stat"])
        patch_out = _run_git(repo_dir, ["diff", "--cached", "--no-ext-diff"])
    else:
        stat_out = _run_git(repo_dir, ["diff", "--stat"])
        patch_out = _run_git(repo_dir, ["diff", "--no-ext-diff"])
    combined = (stat_out + "\n" + patch_out[:12000]).strip() or "(no changes)"
    return GitCommandOutput(
        repo_path=str(repo_dir),
        command="git " + " ".join(diff_args),
        output=fence_untrusted_content("git.diff", combined),
    )


def git_log_handler(args: GitLogInput, ctx: ToolExecutionContext) -> GitCommandOutput:
    repo_dir = _resolve_repo_dir(args.path, ctx)
    out = _run_git(repo_dir, ["log", f"-n{args.limit}", "--oneline", "--decorate"])
    return GitCommandOutput(
        repo_path=str(repo_dir),
        command=f"git log -n{args.limit} --oneline --decorate",
        output=fence_untrusted_content("git.log", out.strip()),
    )


def build_git_tools() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="git.status",
            description="Inspect Git working tree status inside an approved workspace repository.",
            input_model=GitPathInput,
            output_model=GitCommandOutput,
            permission_category="read_only",
            risk_level="low",
            handler=git_status_handler,
            timeout_sec=10.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
        ToolDefinition(
            name="git.diff",
            description="Inspect Git diff statistics and bounded patch inside an approved workspace repository.",
            input_model=GitDiffInput,
            output_model=GitCommandOutput,
            permission_category="read_only",
            risk_level="low",
            handler=git_diff_handler,
            timeout_sec=10.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
        ToolDefinition(
            name="git.log",
            description="Inspect recent Git commit history inside an approved workspace repository.",
            input_model=GitLogInput,
            output_model=GitCommandOutput,
            permission_category="read_only",
            risk_level="low",
            handler=git_log_handler,
            timeout_sec=10.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
    ]
