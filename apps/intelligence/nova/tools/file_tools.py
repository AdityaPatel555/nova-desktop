"""Controlled file read, create, recoverable write, and rename tools inside approved roots."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    WorkspaceBoundaryError,
    fence_untrusted_content,
    resolve_safe_workspace_path,
)
from nova.tools.registry import ToolDefinition, ToolExecutionContext

MAX_WRITE_BYTES = 262_144


class FileReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=512)
    start_line: int = Field(default=1, ge=1, le=50_000)
    end_line: int = Field(default=250, ge=1, le=50_000)
    max_bytes: int = Field(default=24_576, ge=256, le=65_536)


class FileReadOutput(BaseModel):
    path: str
    start_line: int
    end_line: int
    total_lines: int
    truncated: bool
    sha256: str
    content: str


class FileCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=512)
    content: str = Field(max_length=MAX_WRITE_BYTES)


class FileWriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=512)
    content: str = Field(max_length=MAX_WRITE_BYTES)


class FileWriteOutput(BaseModel):
    path: str
    bytes_written: int
    previous_sha256: str | None = None
    new_sha256: str
    backup_path: str | None = None
    verified: bool


class FileRenameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_path: str = Field(min_length=1, max_length=512)
    destination_path: str = Field(min_length=1, max_length=512)


class FileRenameOutput(BaseModel):
    source_path: str
    destination_path: str
    verified: bool


def file_read_handler(args: FileReadInput, ctx: ToolExecutionContext) -> FileReadOutput:
    resolved = resolve_safe_workspace_path(
        args.path, ctx.approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
    )
    if not resolved.exists() or not resolved.is_file():
        raise FileNotFoundError(f"File '{args.path}' does not exist.")
    raw = resolved.read_bytes()
    if b"\x00" in raw[:8192]:
        raise ValueError(f"Refusing binary file read for '{resolved.name}'.")

    full_hash = hashlib.sha256(raw).hexdigest()
    all_lines = raw.decode("utf-8", errors="replace").splitlines()
    total_lines = len(all_lines)
    start = min(args.start_line, max(1, total_lines))
    end = min(max(start, args.end_line), total_lines)
    selected = all_lines[start - 1 : end] if total_lines > 0 else []

    joined = "\n".join(selected)
    encoded = joined.encode("utf-8")
    truncated = end < total_lines or len(encoded) > args.max_bytes
    if len(encoded) > args.max_bytes:
        joined = encoded[: args.max_bytes].decode("utf-8", errors="ignore") + "\n... [truncated]"

    return FileReadOutput(
        path=str(resolved),
        start_line=start,
        end_line=end,
        total_lines=total_lines,
        truncated=truncated,
        sha256=full_hash,
        content=fence_untrusted_content(resolved.name, joined),
    )


def _atomic_write_text(target: Path, content: str) -> tuple[bytes, str]:
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ValueError(f"Content size ({len(encoded)} bytes) exceeds {MAX_WRITE_BYTES} bytes limit.")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".nova_tmp_{os.getpid()}_{target.name}")
    try:
        tmp_path.write_bytes(encoded)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    written = target.read_bytes()
    return written, hashlib.sha256(written).hexdigest()


def file_create_handler(args: FileCreateInput, ctx: ToolExecutionContext) -> FileWriteOutput:
    resolved = resolve_safe_workspace_path(
        args.path, ctx.approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
    )
    if resolved.exists():
        raise FileExistsError(f"Refusing file.create on existing file '{args.path}'; use file.write instead.")
    written, digest = _atomic_write_text(resolved, args.content)
    return FileWriteOutput(
        path=str(resolved),
        bytes_written=len(written),
        previous_sha256=None,
        new_sha256=digest,
        backup_path=None,
        verified=True,
    )


def file_write_handler(args: FileWriteInput, ctx: ToolExecutionContext) -> FileWriteOutput:
    resolved = resolve_safe_workspace_path(
        args.path, ctx.approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
    )
    prev_sha: str | None = None
    backup_path_str: str | None = None
    if resolved.exists():
        if resolved.is_dir():
            raise IsADirectoryError(f"Cannot overwrite directory '{args.path}'.")
        prev_bytes = resolved.read_bytes()
        prev_sha = hashlib.sha256(prev_bytes).hexdigest()
        recovery_base = ctx.recovery_dir or (ctx.data_dir / "recovery" / ctx.task_id)
        recovery_base.mkdir(parents=True, exist_ok=True)
        bak_path = recovery_base / f"{ctx.invocation_id}_{resolved.name}.bak"
        bak_path.write_bytes(prev_bytes)
        backup_path_str = str(bak_path)

    written, new_sha = _atomic_write_text(resolved, args.content)
    return FileWriteOutput(
        path=str(resolved),
        bytes_written=len(written),
        previous_sha256=prev_sha,
        new_sha256=new_sha,
        backup_path=backup_path_str,
        verified=resolved.exists() and len(written) == len(args.content.encode("utf-8")),
    )


def file_rename_handler(args: FileRenameInput, ctx: ToolExecutionContext) -> FileRenameOutput:
    src = resolve_safe_workspace_path(
        args.source_path, ctx.approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
    )
    dst = resolve_safe_workspace_path(
        args.destination_path, ctx.approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
    )
    if not src.exists():
        raise FileNotFoundError(f"Source '{args.source_path}' does not exist.")
    if dst.exists():
        raise FileExistsError(f"Destination '{args.destination_path}' already exists.")
    if src.parent != dst.parent:
        dst.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dst)
    return FileRenameOutput(
        source_path=str(src),
        destination_path=str(dst),
        verified=dst.exists() and not src.exists(),
    )


def build_file_tools() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="file.read",
            description="Read UTF-8 text lines from an approved workspace file.",
            input_model=FileReadInput,
            output_model=FileReadOutput,
            permission_category="read_only",
            risk_level="low",
            handler=file_read_handler,
            timeout_sec=5.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
        ToolDefinition(
            name="file.create",
            description="Create a new UTF-8 file inside an approved workspace without overwriting existing files.",
            input_model=FileCreateInput,
            output_model=FileWriteOutput,
            permission_category="reversible_write",
            risk_level="low",
            handler=file_create_handler,
            timeout_sec=5.0,
            idempotent=False,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
        ToolDefinition(
            name="file.write",
            description="Write UTF-8 text to an approved workspace file with automatic recovery backup before overwrite.",
            input_model=FileWriteInput,
            output_model=FileWriteOutput,
            permission_category="reversible_write",
            risk_level="medium",
            handler=file_write_handler,
            timeout_sec=5.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
            requires_explicit_approval=True,
        ),
        ToolDefinition(
            name="file.rename",
            description="Rename or move a file safely inside approved workspace boundaries without overwriting targets.",
            input_model=FileRenameInput,
            output_model=FileRenameOutput,
            permission_category="reversible_write",
            risk_level="medium",
            handler=file_rename_handler,
            timeout_sec=5.0,
            idempotent=False,
            reversible=True,
            target_extractor=lambda a: f"{a.source_path} -> {a.destination_path}",
            requires_explicit_approval=True,
        ),
    ]
