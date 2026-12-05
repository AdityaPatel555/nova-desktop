"""Controlled file read, create, recoverable write, and rename tools inside approved roots."""

from __future__ import annotations

import codecs
import ctypes
import ctypes.wintypes
import hashlib
import os
import secrets
import stat
import sys
from pathlib import Path

if sys.platform == "win32":
    import msvcrt

from pydantic import BaseModel, ConfigDict, Field

from nova.security.policy import (
    FILE_ATTRIBUTE_REPARSE_POINT,
    WorkspaceBoundaryError,
    fence_untrusted_content,
    is_sensitive_path,
    resolve_safe_workspace_path,
)
from nova.tools.registry import ToolDefinition, ToolExecutionContext

MAX_WRITE_BYTES = 262_144
MAX_BACKUP_READ_BYTES = 16 * 1024 * 1024
MAX_STREAM_READ_BYTES = 16 * 1024 * 1024
_READ_CHUNK_SIZE = 65_536
_TEMP_CREATE_ATTEMPTS = 8

_WIN_GENERIC_READ = 0x80000000
_WIN_GENERIC_WRITE = 0x40000000
_WIN_FILE_SHARE_READ = 0x00000001
_WIN_FILE_SHARE_WRITE = 0x00000002
_WIN_FILE_SHARE_DELETE = 0x00000004
_WIN_CREATE_NEW = 1
_WIN_OPEN_EXISTING = 3
_WIN_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_WIN_FILE_ATTRIBUTE_NORMAL = 0x00000080
_WIN_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_WIN_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_WIN_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


if sys.platform == "win32":
    class _WinByHandleFileInformation(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", ctypes.wintypes.DWORD),
            ("ftCreationTime", ctypes.wintypes.FILETIME),
            ("ftLastAccessTime", ctypes.wintypes.FILETIME),
            ("ftLastWriteTime", ctypes.wintypes.FILETIME),
            ("dwVolumeSerialNumber", ctypes.wintypes.DWORD),
            ("nFileSizeHigh", ctypes.wintypes.DWORD),
            ("nFileSizeLow", ctypes.wintypes.DWORD),
            ("nNumberOfLinks", ctypes.wintypes.DWORD),
            ("nFileIndexHigh", ctypes.wintypes.DWORD),
            ("nFileIndexLow", ctypes.wintypes.DWORD),
        ]

    _win_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _win_k32.CreateFileW.argtypes = [
        ctypes.wintypes.LPCWSTR,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.HANDLE,
    ]
    _win_k32.CreateFileW.restype = ctypes.wintypes.HANDLE
    _win_k32.GetFileInformationByHandle.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.POINTER(_WinByHandleFileInformation),
    ]
    _win_k32.GetFileInformationByHandle.restype = ctypes.wintypes.BOOL
    _win_k32.GetFinalPathNameByHandleW.argtypes = [
        ctypes.wintypes.HANDLE,
        ctypes.wintypes.LPWSTR,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
    ]
    _win_k32.GetFinalPathNameByHandleW.restype = ctypes.wintypes.DWORD
    _win_k32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
    _win_k32.CloseHandle.restype = ctypes.wintypes.BOOL


def _norm_case_path(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _has_reparse_or_symlink_lstat(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def _generate_temp_filename() -> str:
    """Return a cryptographically unpredictable temporary filename without PID or target hints."""
    return f".nova_tmp_{secrets.token_hex(16)}.tmp"


def _win_final_path_from_handle(handle: int) -> Path:
    size = 512
    for _ in range(4):
        buf = ctypes.create_unicode_buffer(size)
        n = _win_k32.GetFinalPathNameByHandleW(handle, buf, size, 0)
        if n == 0:
            raise ctypes.WinError(ctypes.get_last_error())
        if n < size:
            raw = buf.value
            if raw.startswith("\\\\?\\UNC\\"):
                raise WorkspaceBoundaryError("UNC paths via kernel handle are disallowed.")
            if raw.startswith("\\\\?\\"):
                raw = raw[4:]
            return Path(raw)
        size = n + 2
    raise WorkspaceBoundaryError("Unable to resolve final filesystem path from handle.")


def _win_handle_info(handle: int) -> _WinByHandleFileInformation:
    info = _WinByHandleFileInformation()
    if not _win_k32.GetFileInformationByHandle(handle, ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return info


def _verify_path_in_approved_roots(final_path: Path, approved_roots: tuple[Path, ...] | None) -> None:
    if approved_roots is None:
        return
    if not any(final_path.is_relative_to(r) for r in approved_roots):
        raise WorkspaceBoundaryError(f"Handle final path '{final_path}' escapes approved workspace roots.")
    if is_sensitive_path(final_path):
        raise WorkspaceBoundaryError(f"Access to sensitive path '{final_path.name}' is denied.")


def verify_directory_no_reparse(
    dir_path: Path,
    approved_roots: tuple[Path, ...] | None = None,
) -> Path:
    """Verify a directory exists cleanly without symlink or Windows NTFS reparse-point redirection."""
    if _has_reparse_or_symlink_lstat(dir_path):
        raise WorkspaceBoundaryError(f"Refusing directory symlink or reparse point at '{dir_path}'.")

    if sys.platform == "win32":
        handle = _win_k32.CreateFileW(
            str(dir_path),
            0,
            _WIN_FILE_SHARE_READ | _WIN_FILE_SHARE_WRITE | _WIN_FILE_SHARE_DELETE,
            None,
            _WIN_OPEN_EXISTING,
            _WIN_FILE_FLAG_BACKUP_SEMANTICS | _WIN_FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle is None or handle == _WIN_INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = _win_handle_info(handle)
            if info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
                raise WorkspaceBoundaryError(f"Refusing directory reparse point/junction at '{dir_path}'.")
            if not (info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_DIRECTORY):
                raise NotADirectoryError(f"Expected directory at '{dir_path}'.")
            final_dir = _win_final_path_from_handle(handle)
        finally:
            _win_k32.CloseHandle(handle)
        if _norm_case_path(final_dir) != _norm_case_path(dir_path):
            raise WorkspaceBoundaryError(f"Directory path '{dir_path}' resolved unexpectedly to '{final_dir}'.")
        _verify_path_in_approved_roots(final_dir, approved_roots)
        return final_dir

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(dir_path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode):
            raise NotADirectoryError(f"Expected directory at '{dir_path}'.")
    finally:
        os.close(fd)
    canon = Path(os.path.realpath(dir_path))
    _verify_path_in_approved_roots(canon, approved_roots)
    return canon


def _ensure_safe_parent_dirs(parent: Path, approved_roots: tuple[Path, ...]) -> Path:
    """Create and verify intermediate workspace parent directories without traversing reparse points."""
    matching_root = next((r for r in approved_roots if parent.is_relative_to(r)), None)
    if matching_root is None:
        raise WorkspaceBoundaryError(f"Parent directory '{parent}' is outside approved workspace roots.")
    verify_directory_no_reparse(matching_root, approved_roots)
    cur = matching_root
    for part in parent.relative_to(matching_root).parts:
        cur = cur / part
        if _has_reparse_or_symlink_lstat(cur):
            raise WorkspaceBoundaryError(f"Refusing reparse point/symlink at parent '{cur}'.")
        try:
            os.mkdir(cur)
        except FileExistsError:
            pass
        verify_directory_no_reparse(cur, approved_roots)
    return parent


def _ensure_safe_recovery_dir(recovery_base: Path, data_dir: Path) -> Path:
    """Create recovery backup directories safely, rejecting any symlink or reparse component."""
    anchor = recovery_base
    if recovery_base.is_relative_to(data_dir):
        cur = data_dir
        if os.path.lexists(cur):
            verify_directory_no_reparse(cur, None)
        else:
            os.makedirs(cur, exist_ok=True)
            verify_directory_no_reparse(cur, None)
        for part in recovery_base.relative_to(data_dir).parts:
            cur = cur / part
            if _has_reparse_or_symlink_lstat(cur):
                raise WorkspaceBoundaryError(f"Refusing reparse point/symlink in recovery directory '{cur}'.")
            try:
                os.mkdir(cur)
            except FileExistsError:
                pass
            verify_directory_no_reparse(cur, None)
        return cur
    if _has_reparse_or_symlink_lstat(anchor):
        raise WorkspaceBoundaryError(f"Refusing symlink/reparse point in recovery directory '{anchor}'.")
    os.makedirs(anchor, exist_ok=True)
    return verify_directory_no_reparse(anchor, None)


def _open_existing_regular_file_fd(
    path: Path,
    *,
    approved_roots: tuple[Path, ...] | None = None,
) -> tuple[int, Path]:
    """Open an existing regular file without following symlinks or Windows reparse points."""
    verify_directory_no_reparse(path.parent, approved_roots)
    if _has_reparse_or_symlink_lstat(path):
        raise WorkspaceBoundaryError(f"Refusing symlink/reparse point file at '{path}'.")

    if sys.platform == "win32":
        handle = _win_k32.CreateFileW(
            str(path),
            _WIN_GENERIC_READ,
            _WIN_FILE_SHARE_READ | _WIN_FILE_SHARE_WRITE | _WIN_FILE_SHARE_DELETE,
            None,
            _WIN_OPEN_EXISTING,
            _WIN_FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle is None or handle == _WIN_INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = _win_handle_info(handle)
            if info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT:
                raise WorkspaceBoundaryError(f"Refusing reparse point file '{path}'.")
            if info.dwFileAttributes & _WIN_FILE_ATTRIBUTE_DIRECTORY:
                raise IsADirectoryError(f"Path '{path}' is a directory, not a regular file.")
            final_path = _win_final_path_from_handle(handle)
            if _norm_case_path(final_path) != _norm_case_path(path):
                raise WorkspaceBoundaryError(f"Target '{path}' resolved unexpectedly to '{final_path}'.")
            _verify_path_in_approved_roots(final_path, approved_roots)
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except Exception:
            _win_k32.CloseHandle(handle)
            raise
        return fd, final_path

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode):
            raise IsADirectoryError(f"Path '{path}' is a directory.")
        if not stat.S_ISREG(st.st_mode):
            raise WorkspaceBoundaryError(f"Path '{path}' is not a regular file.")
        final_path = Path(os.path.realpath(path))
        _verify_path_in_approved_roots(final_path, approved_roots)
    except Exception:
        os.close(fd)
        raise
    return fd, final_path


def _open_exclusive_new_file_fd(
    path: Path,
    *,
    approved_roots: tuple[Path, ...] | None = None,
) -> tuple[int, Path]:
    """Atomically create a brand-new regular file exclusively, failing if any object exists."""
    verify_directory_no_reparse(path.parent, approved_roots)
    if _has_reparse_or_symlink_lstat(path):
        raise FileExistsError(f"Refusing exclusive creation over existing symlink/reparse point '{path}'.")

    if sys.platform == "win32":
        handle = _win_k32.CreateFileW(
            str(path),
            _WIN_GENERIC_READ | _WIN_GENERIC_WRITE,
            0,
            None,
            _WIN_CREATE_NEW,
            _WIN_FILE_ATTRIBUTE_NORMAL | _WIN_FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle is None or handle == _WIN_INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            info = _win_handle_info(handle)
            if info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | _WIN_FILE_ATTRIBUTE_DIRECTORY):
                raise WorkspaceBoundaryError(f"Exclusive handle at '{path}' had unexpected attributes.")
            final_path = _win_final_path_from_handle(handle)
            if _norm_case_path(final_path) != _norm_case_path(path):
                raise WorkspaceBoundaryError(f"Created path '{path}' redirected unexpectedly to '{final_path}'.")
            _verify_path_in_approved_roots(final_path, approved_roots)
            fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except Exception:
            _win_k32.CloseHandle(handle)
            raise
        return fd, final_path

    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(path), flags, 0o600)
    try:
        final_path = Path(os.path.realpath(path))
        _verify_path_in_approved_roots(final_path, approved_roots)
    except Exception:
        os.close(fd)
        raise
    return fd, final_path


def _read_fd_bounded(fd: int, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = os.read(fd, 65_536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"File size exceeds bounded read limit ({max_bytes} bytes).")
        chunks.append(chunk)
    return b"".join(chunks)


def _write_all_fd(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(data):
        n = os.write(fd, view[written:])
        if n <= 0:
            raise OSError("Short write while writing file handle.")
        written += n
    os.fsync(fd)


def _safe_unlink_created(path: Path) -> None:
    try:
        if (
            not _has_reparse_or_symlink_lstat(path.parent)
            and os.path.lexists(path)
            and not _has_reparse_or_symlink_lstat(path)
        ):
            path.unlink(missing_ok=True)
    except OSError:
        pass


class FileReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=512)
    start_line: int = Field(default=1, ge=1, le=50_000)
    end_line: int = Field(default=140, ge=1, le=50_000)
    max_bytes: int = Field(default=6_144, ge=256, le=32_768)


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


def _slice_utf8_clean(encoded: bytes, max_bytes: int) -> str:
    """Slice UTF-8 bytes without splitting a multibyte codepoint at max_bytes."""
    if len(encoded) <= max_bytes:
        return encoded.decode("utf-8", errors="replace")
    cut = max(0, max_bytes)
    while cut > 0 and (encoded[cut] & 0xC0) == 0x80:
        cut -= 1
    return encoded[:cut].decode("utf-8", errors="replace")


def hash_regular_file_sha256(
    path: Path,
    *,
    approved_roots: tuple[Path, ...] | None = None,
    max_bytes: int = MAX_STREAM_READ_BYTES,
) -> str:
    """Stream-hash a regular file via an explicit no-reparse handle without loading it into memory."""
    fd, _ = _open_existing_regular_file_fd(path, approved_roots=approved_roots)
    hasher = hashlib.sha256()
    total = 0
    try:
        while True:
            chunk = os.read(fd, _READ_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"File '{path.name}' exceeds maximum stream size ({max_bytes} bytes).")
            hasher.update(chunk)
    finally:
        os.close(fd)
    return hasher.hexdigest()


def file_read_handler(args: FileReadInput, ctx: ToolExecutionContext) -> FileReadOutput:
    resolved = resolve_safe_workspace_path(
        args.path, ctx.approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
    )
    fd, verified_path = _open_existing_regular_file_fd(resolved, approved_roots=ctx.approved_roots)

    hasher = hashlib.sha256()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    total_read = 0
    header_checked = False
    pending_text = ""
    total_lines = 0
    selected_lines: list[str] = []
    selected_bytes = 0
    selection_capped = False
    last_line = ""
    collect_budget = args.max_bytes + 4096

    def _consume_line(line: str) -> None:
        nonlocal total_lines, selected_bytes, selection_capped, last_line
        total_lines += 1
        last_line = line if len(line) <= collect_budget else line[:collect_budget]
        if args.start_line <= total_lines <= args.end_line and not selection_capped:
            selected_lines.append(line)
            selected_bytes += len(line.encode("utf-8", errors="replace")) + 1
            if selected_bytes > collect_budget:
                selection_capped = True

    def _drain_lines(final: bool = False) -> None:
        nonlocal pending_text
        idx = 0
        n = len(pending_text)
        line_start = 0
        while idx < n:
            ch = pending_text[idx]
            if ch == "\n":
                _consume_line(pending_text[line_start:idx])
                idx += 1
                line_start = idx
            elif ch == "\r":
                if idx + 1 < n:
                    _consume_line(pending_text[line_start:idx])
                    if pending_text[idx + 1] == "\n":
                        idx += 2
                    else:
                        idx += 1
                    line_start = idx
                elif final:
                    _consume_line(pending_text[line_start:idx])
                    idx += 1
                    line_start = idx
                else:
                    # Wait for next chunk in case \r is part of CRLF
                    break
            else:
                idx += 1
        pending_text = pending_text[line_start:]
        if final and pending_text:
            _consume_line(pending_text)
            pending_text = ""

    try:
        st = os.fstat(fd)
        if st.st_size > MAX_STREAM_READ_BYTES:
            raise ValueError(
                f"File '{verified_path.name}' ({st.st_size} bytes) exceeds maximum allowed read limit ({MAX_STREAM_READ_BYTES} bytes)."
            )

        while True:
            chunk = os.read(fd, _READ_CHUNK_SIZE)
            if not chunk:
                break
            if not header_checked:
                scan = chunk[: max(0, 8192 - total_read)]
                if b"\x00" in scan:
                    raise ValueError(f"Refusing binary file read for '{verified_path.name}'.")
                if total_read + len(chunk) >= 8192:
                    header_checked = True
            total_read += len(chunk)
            if total_read > MAX_STREAM_READ_BYTES:
                raise ValueError(
                    f"File '{verified_path.name}' grew beyond maximum allowed read limit ({MAX_STREAM_READ_BYTES} bytes)."
                )
            hasher.update(chunk)
            pending_text += decoder.decode(chunk, final=False)
            _drain_lines(final=False)

        pending_text += decoder.decode(b"", final=True)
        _drain_lines(final=True)
    finally:
        os.close(fd)

    full_hash = hasher.hexdigest()
    start = min(args.start_line, max(1, total_lines))
    end = min(max(start, args.end_line), total_lines)
    if total_lines == 0:
        selected_lines = []
    elif args.start_line > total_lines and not selected_lines:
        selected_lines = [last_line]

    joined = "\n".join(selected_lines)
    encoded = joined.encode("utf-8")
    byte_truncated = len(encoded) > args.max_bytes
    if byte_truncated:
        suffix = "\n... [truncated]"
        keep_limit = max(0, args.max_bytes - len(suffix.encode("utf-8")))
        joined = _slice_utf8_clean(encoded, keep_limit) + suffix

    truncated = (end < total_lines) or byte_truncated
    return FileReadOutput(
        path=str(verified_path),
        start_line=start,
        end_line=end,
        total_lines=total_lines,
        truncated=truncated,
        sha256=full_hash,
        content=fence_untrusted_content(verified_path.name, joined),
    )


def _atomic_write_text(
    target: Path,
    content: str,
    *,
    approved_roots: tuple[Path, ...] | None = None,
) -> tuple[bytes, str]:
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ValueError(f"Content size ({len(encoded)} bytes) exceeds {MAX_WRITE_BYTES} bytes limit.")

    if approved_roots is not None:
        _ensure_safe_parent_dirs(target.parent, approved_roots)
    else:
        os.makedirs(target.parent, exist_ok=True)
        verify_directory_no_reparse(target.parent, None)

    created_tmp_path: Path | None = None
    replaced = False
    try:
        fd: int | None = None
        for _attempt in range(_TEMP_CREATE_ATTEMPTS):
            candidate = target.with_name(_generate_temp_filename())
            try:
                fd, _final_tmp = _open_exclusive_new_file_fd(candidate, approved_roots=approved_roots)
                created_tmp_path = candidate
                break
            except FileExistsError:
                continue
        if fd is None or created_tmp_path is None:
            raise FileExistsError("Unable to create a unique temporary file cleanly.")

        try:
            _write_all_fd(fd, encoded)
        finally:
            os.close(fd)

        # Revalidate target and parent directory right before atomic replace.
        if approved_roots is not None:
            rechecked = resolve_safe_workspace_path(
                str(target), approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
            )
            if _norm_case_path(rechecked) != _norm_case_path(target):
                raise WorkspaceBoundaryError(f"Target '{target}' changed path before replacement.")
        verify_directory_no_reparse(target.parent, approved_roots)
        if _has_reparse_or_symlink_lstat(created_tmp_path):
            raise WorkspaceBoundaryError("Temporary file became a symlink/reparse point before replacement.")
        if os.path.lexists(target):
            if _has_reparse_or_symlink_lstat(target):
                raise WorkspaceBoundaryError(f"Refusing to replace symlink/reparse point at '{target}'.")
            if os.path.isdir(target):
                raise IsADirectoryError(f"Cannot overwrite directory '{target}'.")

        os.replace(created_tmp_path, target)
        replaced = True
    finally:
        if created_tmp_path is not None and not replaced:
            _safe_unlink_created(created_tmp_path)

    verify_fd, _ = _open_existing_regular_file_fd(target, approved_roots=approved_roots)
    try:
        written = _read_fd_bounded(verify_fd, MAX_WRITE_BYTES)
    finally:
        os.close(verify_fd)
    return written, hashlib.sha256(written).hexdigest()


def file_create_handler(args: FileCreateInput, ctx: ToolExecutionContext) -> FileWriteOutput:
    encoded = args.content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ValueError(f"Content size ({len(encoded)} bytes) exceeds {MAX_WRITE_BYTES} bytes limit.")

    resolved = resolve_safe_workspace_path(
        args.path, ctx.approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
    )
    _ensure_safe_parent_dirs(resolved.parent, ctx.approved_roots)

    created_by_us = False
    try:
        fd, final_path = _open_exclusive_new_file_fd(resolved, approved_roots=ctx.approved_roots)
        created_by_us = True
    except FileExistsError as exc:
        raise FileExistsError(
            f"Refusing file.create on existing path '{args.path}'; use file.write instead."
        ) from exc

    try:
        try:
            _write_all_fd(fd, encoded)
        finally:
            os.close(fd)
    except Exception:
        if created_by_us:
            _safe_unlink_created(final_path)
        raise

    verify_fd, _ = _open_existing_regular_file_fd(final_path, approved_roots=ctx.approved_roots)
    try:
        written = _read_fd_bounded(verify_fd, MAX_WRITE_BYTES)
    finally:
        os.close(verify_fd)

    return FileWriteOutput(
        path=str(final_path),
        bytes_written=len(written),
        previous_sha256=None,
        new_sha256=hashlib.sha256(written).hexdigest(),
        backup_path=None,
        verified=written == encoded,
    )


def file_write_handler(args: FileWriteInput, ctx: ToolExecutionContext) -> FileWriteOutput:
    resolved = resolve_safe_workspace_path(
        args.path, ctx.approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
    )
    prev_sha: str | None = None
    backup_path_str: str | None = None

    if _has_reparse_or_symlink_lstat(resolved):
        raise WorkspaceBoundaryError(f"Refusing file.write on symlink or reparse point '{args.path}'.")

    if os.path.lexists(resolved):
        prev_fd, verified_existing = _open_existing_regular_file_fd(
            resolved, approved_roots=ctx.approved_roots
        )
        try:
            prev_bytes = _read_fd_bounded(prev_fd, MAX_BACKUP_READ_BYTES)
        finally:
            os.close(prev_fd)
        prev_sha = hashlib.sha256(prev_bytes).hexdigest()

        recovery_base = ctx.recovery_dir or (ctx.data_dir / "recovery" / ctx.task_id)
        safe_recovery_dir = _ensure_safe_recovery_dir(recovery_base, ctx.data_dir)
        bak_path = safe_recovery_dir / f"{ctx.invocation_id}_{verified_existing.name}.bak"
        bak_fd, safe_bak = _open_exclusive_new_file_fd(bak_path, approved_roots=None)
        bak_created = True
        try:
            try:
                _write_all_fd(bak_fd, prev_bytes)
            finally:
                os.close(bak_fd)
        except Exception:
            if bak_created:
                _safe_unlink_created(safe_bak)
            raise
        backup_path_str = str(safe_bak)

    written, new_sha = _atomic_write_text(resolved, args.content, approved_roots=ctx.approved_roots)
    expected_len = len(args.content.encode("utf-8"))
    return FileWriteOutput(
        path=str(resolved),
        bytes_written=len(written),
        previous_sha256=prev_sha,
        new_sha256=new_sha,
        backup_path=backup_path_str,
        verified=os.path.lexists(resolved) and not _has_reparse_or_symlink_lstat(resolved) and len(written) == expected_len,
    )


def file_rename_handler(args: FileRenameInput, ctx: ToolExecutionContext) -> FileRenameOutput:
    src = resolve_safe_workspace_path(
        args.source_path, ctx.approved_roots, allow_nonexistent_leaf=False, allow_root_directory=False
    )
    dst = resolve_safe_workspace_path(
        args.destination_path, ctx.approved_roots, allow_nonexistent_leaf=True, allow_root_directory=False
    )

    src_fd, verified_src = _open_existing_regular_file_fd(src, approved_roots=ctx.approved_roots)
    os.close(src_fd)

    if _has_reparse_or_symlink_lstat(dst):
        raise WorkspaceBoundaryError(f"Refusing rename over symlink or reparse point '{args.destination_path}'.")
    _ensure_safe_parent_dirs(dst.parent, ctx.approved_roots)
    verify_directory_no_reparse(verified_src.parent, ctx.approved_roots)
    if _has_reparse_or_symlink_lstat(verified_src):
        raise WorkspaceBoundaryError(f"Source '{args.source_path}' became a symlink or reparse point.")
    if os.path.lexists(dst):
        raise FileExistsError(f"Destination '{args.destination_path}' already exists.")

    if sys.platform == "win32":
        os.rename(verified_src, dst)
    else:
        os.link(verified_src, dst)
        os.unlink(verified_src)

    verify_directory_no_reparse(dst.parent, ctx.approved_roots)
    return FileRenameOutput(
        source_path=str(verified_src),
        destination_path=str(dst),
        verified=os.path.lexists(dst) and not _has_reparse_or_symlink_lstat(dst) and not os.path.lexists(verified_src),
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
