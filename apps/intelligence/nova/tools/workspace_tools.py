"""Safe workspace inspection tools bound to approved canonical roots."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    WorkspaceBoundaryError,
    fence_untrusted_content,
    is_sensitive_path,
    redact_secrets,
    resolve_safe_workspace_path,
)
from nova.tools.file_tools import _open_existing_regular_file_fd, _read_fd_bounded
from nova.tools.registry import ToolDefinition, ToolExecutionContext

SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "target", "__pycache__", "dist"})


class ListFilesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subpath: str = Field(default=".", max_length=512)
    max_entries: int = Field(default=80, ge=1, le=200)
    include_hidden: bool = False


class FileEntry(BaseModel):
    path: str
    kind: str
    size_bytes: int


class ListFilesOutput(BaseModel):
    root: str
    subpath: str
    entries: list[FileEntry]
    total_listed: int
    truncated: bool


class SearchFilesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=128)
    subpath: str = Field(default=".", max_length=512)
    file_glob: str = Field(default="*", max_length=64)
    search_content: bool = True
    max_results: int = Field(default=25, ge=1, le=50)


class SearchMatch(BaseModel):
    path: str
    match_type: str
    line_number: int | None = None
    snippet: str | None = None


class SearchFilesOutput(BaseModel):
    query: str
    matches: list[SearchMatch]
    fenced_snippets: str


class FileMetadataInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=512)


class FileMetadataOutput(BaseModel):
    path: str
    exists: bool
    kind: str
    size_bytes: int
    modified_at: str
    sha256: str | None = None
    line_count: int | None = None


def _rel_display(path: Path, roots: tuple[Path, ...]) -> str:
    for root in roots:
        if path.is_relative_to(root):
            return str(path.relative_to(root)).replace("\\", "/") or "."
    return path.name


def _walk_safe_files(
    target_dir: Path,
    approved_roots: tuple[Path, ...],
    *,
    include_hidden: bool = False,
):
    for current, dirs, files in os.walk(target_dir, topdown=True, followlinks=False):
        if not Path(current).exists():
            continue
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d in SKIP_DIRS:
                continue
            if not include_hidden and d.startswith("."):
                continue
            cand = Path(current) / d
            try:
                resolve_safe_workspace_path(str(cand), approved_roots, allow_nonexistent_leaf=False)
                kept_dirs.append(d)
            except WorkspaceBoundaryError:
                continue
        dirs[:] = kept_dirs
        for f in sorted(files):
            if not include_hidden and f.startswith("."):
                continue
            cand = Path(current) / f
            try:
                resolved = resolve_safe_workspace_path(
                    str(cand), approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
                )
                yield resolved
            except WorkspaceBoundaryError:
                continue


def list_files_handler(args: ListFilesInput, ctx: ToolExecutionContext) -> ListFilesOutput:
    target = resolve_safe_workspace_path(args.subpath, ctx.approved_roots, allow_nonexistent_leaf=False)
    if not target.is_dir():
        raise WorkspaceBoundaryError(f"Target '{args.subpath}' is not a directory.")

    entries: list[FileEntry] = []
    truncated = False

    for child_dir_root, dirs, files in os.walk(target, topdown=True, followlinks=False):
        safe_dirs: list[str] = []
        for d in sorted(dirs):
            if d in SKIP_DIRS or (not args.include_hidden and d.startswith(".")):
                continue
            d_path = Path(child_dir_root) / d
            if is_sensitive_path(d_path):
                continue
            try:
                resolved_d = resolve_safe_workspace_path(str(d_path), ctx.approved_roots, allow_nonexistent_leaf=False)
            except WorkspaceBoundaryError:
                continue
            safe_dirs.append(d)
            entries.append(FileEntry(path=_rel_display(resolved_d, ctx.approved_roots) + "/", kind="dir", size_bytes=0))
            if len(entries) >= args.max_entries:
                truncated = True
                break
        dirs[:] = safe_dirs
        if truncated:
            break

        for f in sorted(files):
            if not args.include_hidden and f.startswith("."):
                continue
            f_path = Path(child_dir_root) / f
            try:
                resolved_f = resolve_safe_workspace_path(
                    str(f_path), ctx.approved_roots, allow_root_directory=False
                )
                st = resolved_f.stat()
            except (WorkspaceBoundaryError, OSError):
                continue
            entries.append(FileEntry(path=_rel_display(resolved_f, ctx.approved_roots), kind="file", size_bytes=st.st_size))
            if len(entries) >= args.max_entries:
                truncated = True
                break
        if truncated:
            break

    return ListFilesOutput(
        root=_rel_display(target, ctx.approved_roots),
        subpath=args.subpath,
        entries=entries,
        total_listed=len(entries),
        truncated=truncated,
    )


def search_files_handler(args: SearchFilesInput, ctx: ToolExecutionContext) -> SearchFilesOutput:
    target = resolve_safe_workspace_path(args.subpath, ctx.approved_roots, allow_nonexistent_leaf=False)
    if not target.is_dir():
        raise WorkspaceBoundaryError(f"Search directory '{args.subpath}' does not exist.")

    q_lower = args.query.lower()
    matches: list[SearchMatch] = []
    snippet_lines: list[str] = []

    for fpath in _walk_safe_files(target, ctx.approved_roots):
        if ctx.cancel_token.cancelled or len(matches) >= args.max_results:
            break
        rel = _rel_display(fpath, ctx.approved_roots)
        if not fnmatch.fnmatch(fpath.name, args.file_glob) and not fnmatch.fnmatch(rel, args.file_glob):
            continue

        if q_lower in rel.lower():
            matches.append(SearchMatch(path=rel, match_type="filename"))
            snippet_lines.append(f"[file] {rel}")
            if len(matches) >= args.max_results:
                break

        if args.search_content:
            try:
                if fpath.stat().st_size > 262_144:
                    continue
                fd, _ = _open_existing_regular_file_fd(fpath, approved_roots=ctx.approved_roots)
                try:
                    raw = _read_fd_bounded(fd, 262_144)
                finally:
                    os.close(fd)
            except (OSError, ValueError, WorkspaceBoundaryError):
                continue
            if b"\x00" in raw[:4096]:
                continue
            text = raw.decode("utf-8", errors="replace")
            for idx, line in enumerate(text.splitlines(), start=1):
                if q_lower in line.lower():
                    clean_line = redact_secrets(line.strip())[:200]
                    matches.append(
                        SearchMatch(
                            path=rel,
                            match_type="content",
                            line_number=idx,
                            snippet=clean_line,
                        )
                    )
                    snippet_lines.append(f"{rel}:{idx}: {clean_line}")
                    break

    return SearchFilesOutput(
        query=args.query,
        matches=matches,
        fenced_snippets=fence_untrusted_content("workspace.search_files", "\n".join(snippet_lines)),
    )


def get_file_metadata_handler(args: FileMetadataInput, ctx: ToolExecutionContext) -> FileMetadataOutput:
    resolved = resolve_safe_workspace_path(args.path, ctx.approved_roots, allow_nonexistent_leaf=False)
    st = resolved.stat()
    kind = "dir" if resolved.is_dir() else "file"
    sha: str | None = None
    line_count: int | None = None
    if kind == "file" and st.st_size <= 2_097_152:
        fd, _ = _open_existing_regular_file_fd(resolved, approved_roots=ctx.approved_roots)
        try:
            raw = _read_fd_bounded(fd, 2_097_152)
        finally:
            os.close(fd)
        sha = hashlib.sha256(raw).hexdigest()
        if b"\x00" not in raw[:4096]:
            line_count = len(raw.decode("utf-8", errors="replace").splitlines())

    return FileMetadataOutput(
        path=_rel_display(resolved, ctx.approved_roots),
        exists=True,
        kind=kind,
        size_bytes=st.st_size,
        modified_at=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        sha256=sha,
        line_count=line_count,
    )


def build_workspace_tools() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="workspace.list_files",
            description="List files and subdirectories inside an approved workspace root.",
            input_model=ListFilesInput,
            output_model=ListFilesOutput,
            permission_category="read_only",
            risk_level="low",
            handler=list_files_handler,
            timeout_sec=10.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.subpath,
        ),
        ToolDefinition(
            name="workspace.search_files",
            description="Search filenames and small UTF-8 text files inside approved workspace directories.",
            input_model=SearchFilesInput,
            output_model=SearchFilesOutput,
            permission_category="read_only",
            risk_level="low",
            handler=search_files_handler,
            timeout_sec=15.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.subpath,
        ),
        ToolDefinition(
            name="workspace.get_file_metadata",
            description="Inspect size, modified timestamp, SHA-256 checksum, and line count of an approved path.",
            input_model=FileMetadataInput,
            output_model=FileMetadataOutput,
            permission_category="read_only",
            risk_level="low",
            handler=get_file_metadata_handler,
            timeout_sec=5.0,
            idempotent=True,
            reversible=True,
            target_extractor=lambda a: a.path,
        ),
    ]
